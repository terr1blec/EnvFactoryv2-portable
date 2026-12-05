"""CalcDesk - the analyst's calculation desk at Bellwether Data Workshop."""

from __future__ import annotations

from decimal import (
    Decimal,
    DivisionByZero,
    InvalidOperation,
    Overflow,
    ROUND_CEILING,
    ROUND_FLOOR,
    ROUND_HALF_UP,
    localcontext,
)
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Closed reference catalogs (static, never mutated)
# ---------------------------------------------------------------------------

UNIT_CATALOG: Dict[str, Dict[str, str]] = {
    "MINUTE": {
        "unit_code": "MINUTE",
        "symbol": "min",
        "quantity": "time",
        "to_base_factor": "1",
        "base_unit_code": "MINUTE",
        "label": "minute (time)",
    },
    "HOUR": {
        "unit_code": "HOUR",
        "symbol": "h",
        "quantity": "time",
        "to_base_factor": "60",
        "base_unit_code": "MINUTE",
        "label": "hour (time)",
    },
    "POUND": {
        "unit_code": "POUND",
        "symbol": "lb",
        "quantity": "mass",
        "to_base_factor": "0.45359237",
        "base_unit_code": "KILOGRAM",
        "label": "pound (mass)",
    },
    "KILOGRAM": {
        "unit_code": "KILOGRAM",
        "symbol": "kg",
        "quantity": "mass",
        "to_base_factor": "1",
        "base_unit_code": "KILOGRAM",
        "label": "kilogram (mass)",
    },
    "MILE": {
        "unit_code": "MILE",
        "symbol": "mi",
        "quantity": "length",
        "to_base_factor": "1.609344",
        "base_unit_code": "KILOMETRE",
        "label": "mile (length)",
    },
    "KILOMETRE": {
        "unit_code": "KILOMETRE",
        "symbol": "km",
        "quantity": "length",
        "to_base_factor": "1",
        "base_unit_code": "KILOMETRE",
        "label": "kilometre (length)",
    },
}

QUANTITIES: List[str] = ["time", "mass", "length"]

STATISTIC_CATALOG: List[Dict[str, Union[str, bool]]] = [
    {
        "statistic_code": "count",
        "unit_behavior": "DIMENSIONLESS",
        "requires_weights": False,
        "requires_percentiles": False,
        "definition": "number of values used; blank or null inputs are refused, not skipped",
    },
    {
        "statistic_code": "sum",
        "unit_behavior": "SOURCE_UNIT",
        "requires_weights": False,
        "requires_percentiles": False,
        "definition": "sum of the unrounded decimal values",
    },
    {
        "statistic_code": "mean",
        "unit_behavior": "SOURCE_UNIT",
        "requires_weights": False,
        "requires_percentiles": False,
        "definition": "sum(values)/count(values)",
    },
    {
        "statistic_code": "weighted_mean",
        "unit_behavior": "SOURCE_UNIT",
        "requires_weights": True,
        "requires_percentiles": False,
        "definition": "sum(w*x)/sum(w) over unrounded decimal values; weights non-negative, at least one positive",
    },
    {
        "statistic_code": "median",
        "unit_behavior": "SOURCE_UNIT",
        "requires_weights": False,
        "requires_percentiles": False,
        "definition": "middle value of the ascending list for odd n; arithmetic mean of the two middle values for even n",
    },
    {
        "statistic_code": "min",
        "unit_behavior": "SOURCE_UNIT",
        "requires_weights": False,
        "requires_percentiles": False,
        "definition": "smallest value",
    },
    {
        "statistic_code": "max",
        "unit_behavior": "SOURCE_UNIT",
        "requires_weights": False,
        "requires_percentiles": False,
        "definition": "largest value",
    },
    {
        "statistic_code": "percentile",
        "unit_behavior": "SOURCE_UNIT",
        "requires_weights": False,
        "requires_percentiles": True,
        "definition": "one p<percentile> row per requested percentile using method_code",
    },
]

PERCENTILE_METHODS: List[Dict[str, str]] = [
    {
        "method_code": "NEAREST_RANK",
        "definition": "rank = ceil((p/100)*n) in the ascending 1-based list, p in (0,100]",
        "reference": "NIST/SEMATECH e-Handbook of Statistical Methods 1.3.5.6",
        "consequence_note": (
            "returns the maximum when ceil((p/100)*n) = n, so P90 is the maximum for n < 10; "
            "P50 differs from median for even n"
        ),
    },
    {
        "method_code": "LINEAR_TYPE7",
        "definition": "h = (n-1)*p/100 + 1, linearly interpolated between floor(h) and ceil(h)",
        "reference": "Hyndman and Fan (1996), The American Statistician 50(4):361-365, type 7",
        "consequence_note": (
            "matches Excel PERCENTILE.INC and NumPy's default linear interpolation; "
            "P50 equals the median for every n"
        ),
    },
]

DEFAULT_DISPLAY_PRECISION = 6
COUNT_UNIT = {"unit_code": "COUNT", "symbol": "count"}
EXPRESSION_UNIT = {"unit_code": "DIMENSIONLESS", "symbol": "1"}

MAX_ABS_ADJUSTED_EXPONENT = 1000
DEFAULT_STATISTICS = ["count", "sum", "mean", "median", "min", "max"]
ALL_STATISTICS = [
    "count",
    "sum",
    "mean",
    "weighted_mean",
    "median",
    "min",
    "max",
    "percentile",
]
MAX_DECIMAL_PLACES = 12


# ---------------------------------------------------------------------------
# Pydantic v2 state models
# ---------------------------------------------------------------------------


class UnitDefinition(BaseModel):
    unit_code: str
    symbol: str
    quantity: str
    to_base_factor: str
    base_unit_code: str
    label: str


class StatisticDefinition(BaseModel):
    statistic_code: str
    unit_behavior: str
    requires_weights: bool
    requires_percentiles: bool
    definition: str


class PercentileMethod(BaseModel):
    method_code: str
    definition: str
    reference: str
    consequence_note: str


class PolicyRevision(BaseModel):
    revision: int
    dwell_capture_unit: str
    dwell_reporting_unit: str
    weight_unit: str
    distance_unit: str
    correction_reason: Optional[str] = None
    recorded_at: str
    updated_at: str


class CaseUnitPolicy(BaseModel):
    case_reference: str
    client_name: str
    dwell_capture_unit: str
    dwell_reporting_unit: str
    weight_unit: str
    distance_unit: str
    revision: int
    correction_reason: Optional[str] = None
    recorded_at: str
    updated_at: str
    history: List[PolicyRevision] = Field(default_factory=list)


class CalculationResult(BaseModel):
    result_label: str
    value: str
    unit_code: str
    unit_symbol: str
    display_value: str
    percentile: Optional[float] = None
    method_code: Optional[str] = None
    consequence_note: Optional[str] = None


class Calculation(BaseModel):
    calculation_reference: str
    case_reference: str
    calculation_kind: str
    title: str
    group_label: Optional[str] = None
    group_label_blank: bool = False
    status: str = "ACTIVE"
    supersedes_calculation_reference: Optional[str] = None
    superseded_by_calculation_reference: Optional[str] = None
    supersession_reason: Optional[str] = None
    void_reason: Optional[str] = None
    source_reference: Optional[str] = None
    policy_revision: int
    display_precision: int = DEFAULT_DISPLAY_PRECISION
    expression: Optional[str] = None
    values: Optional[List[str]] = None
    weights: Optional[List[str]] = None
    source_unit_code: Optional[str] = None
    target_unit_code: Optional[str] = None
    value_count: int = 0
    used_count: int = 0
    method_code: Optional[str] = None
    percentiles_requested: List[float] = Field(default_factory=list)
    results: List[CalculationResult] = Field(default_factory=list)
    created_at: str
    local_time: str


def _default_units() -> Dict[str, UnitDefinition]:
    return {code: UnitDefinition(**row) for code, row in UNIT_CATALOG.items()}


def _default_statistics() -> Dict[str, StatisticDefinition]:
    return {row["statistic_code"]: StatisticDefinition(**row) for row in STATISTIC_CATALOG}


def _default_methods() -> Dict[str, PercentileMethod]:
    return {row["method_code"]: PercentileMethod(**row) for row in PERCENTILE_METHODS}


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    calculation_sequence: int = 0
    units: Dict[str, UnitDefinition] = Field(default_factory=_default_units)
    statistics: Dict[str, StatisticDefinition] = Field(default_factory=_default_statistics)
    percentile_methods: Dict[str, PercentileMethod] = Field(default_factory=_default_methods)
    case_unit_policies: Dict[str, CaseUnitPolicy] = Field(default_factory=dict)
    calculations: Dict[str, Calculation] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    UnitDefinition,
    StatisticDefinition,
    PercentileMethod,
    PolicyRevision,
    CaseUnitPolicy,
    CalculationResult,
    Calculation,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": ["/case_unit_policies"],
    "advance": [],
    "protected": [
        "/calculations",
        "/current_time",
        "/calculation_sequence",
        "/units",
        "/statistics",
        "/percentile_methods",
    ],
    "collections": {
        "/case_unit_policies": {"key": "case_reference"},
        "/calculations": {
            "key": "calculation_reference",
            "counter": "/calculation_sequence",
            "counter_prefix": "CAL-",
            "counter_base": 10,
            "counter_offset": 0,
        },
    },
}


# ---------------------------------------------------------------------------
# Refusal envelope helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


def _refuse(code: str, message: str, field: Optional[str] = None) -> _Refusal:
    return _Refusal(code, message, field)


# ---------------------------------------------------------------------------
# Decimal / formatting helpers
# ---------------------------------------------------------------------------


def _is_blank(value: Optional[str]) -> bool:
    return value is None or value.strip() == ""


def _parse_decimal(raw: Union[int, float, str, None], field: str, index: Optional[int] = None) -> Decimal:
    """Parse a supplied value into a Decimal, refusing nulls, blanks and non-numerics."""
    where = f"{field}[{index}]" if index is not None else field
    if raw is None:
        raise _refuse(
            "NULL_VALUE",
            f"{where} is null or blank; blank inputs are refused rather than skipped because "
            "dropping a row changes the count.",
            field,
        )
    if isinstance(raw, bool):
        raise _refuse("INVALID_VALUE", f"{where} must be a number or decimal literal, not a boolean.", field)
    if isinstance(raw, int):
        parsed = Decimal(raw)
    elif isinstance(raw, float):
        if raw != raw or raw in (float("inf"), float("-inf")):
            raise _refuse("NON_FINITE_VALUE", f"{where} is not a finite number.", field)
        parsed = Decimal(repr(raw))
    elif isinstance(raw, str):
        text = raw.strip()
        if text == "":
            raise _refuse(
                "NULL_VALUE",
                f"{where} is null or blank; blank inputs are refused rather than skipped because "
                "dropping a row changes the count.",
                field,
            )
        try:
            parsed = Decimal(text)
        except (ArithmeticError, ValueError):
            raise _refuse("INVALID_VALUE", f"{where} is not a decimal number: {raw!r}.", field)
    else:
        raise _refuse(
            "INVALID_VALUE", f"{where} must be a number or an exact decimal literal string.", field
        )
    if not parsed.is_finite():
        raise _refuse("NON_FINITE_VALUE", f"{where} is not a finite number.", field)
    if abs(parsed.adjusted()) > MAX_ABS_ADJUSTED_EXPONENT:
        raise _refuse(
            "NON_FINITE_VALUE",
            f"{where} is outside the representable decimal range for a business figure.",
            field,
        )
    return parsed


def _check_finite(value: Decimal, field: Optional[str] = None) -> Decimal:
    """Refuse a non-finite or wildly out-of-range figure instead of returning it."""
    if not value.is_finite():
        raise _refuse(
            "NON_FINITE_RESULT",
            "The computation produced a non-finite figure; Infinity and NaN are never returned "
            "as business figures.",
            field,
        )
    if abs(value.adjusted()) > MAX_ABS_ADJUSTED_EXPONENT:
        raise _refuse(
            "NON_FINITE_RESULT",
            f"The figure overflows the representable decimal range (exponent {value.adjusted()}); "
            "check the magnitudes of the inputs.",
            field,
        )
    return value


def _dec_str(value: Decimal, field: Optional[str] = None) -> str:
    """Exact decimal literal string without exponent notation."""
    _check_finite(value, field)
    if value == 0:
        return "0"
    try:
        text = format(value.normalize(), "f")
    except ArithmeticError:
        text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _round_display(value: Decimal, precision: int, field: Optional[str] = None) -> str:
    _check_finite(value, field)
    with localcontext() as ctx:
        ctx.prec = max(
            28,
            len(value.as_tuple().digits) + precision + 4,
            value.adjusted() + precision + 4,
        )
        try:
            if precision <= 0:
                return str(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))
            quantum = Decimal(1).scaleb(-precision)
            return str(value.quantize(quantum, rounding=ROUND_HALF_UP))
        except ArithmeticError as exc:
            raise _refuse(
                "NON_FINITE_RESULT",
                f"The figure cannot be rounded for display: {exc}.",
                field,
            )


def _check_precision(display_precision: Optional[int]) -> int:
    if display_precision is None:
        return DEFAULT_DISPLAY_PRECISION
    if isinstance(display_precision, bool) or not isinstance(display_precision, int):
        raise _refuse(
            "INVALID_DISPLAY_PRECISION",
            "display_precision must be an integer between 0 and 12.",
            "display_precision",
        )
    if display_precision < 0 or display_precision > MAX_DECIMAL_PLACES:
        raise _refuse(
            "INVALID_DISPLAY_PRECISION",
            f"display_precision must be between 0 and {MAX_DECIMAL_PLACES}; got {display_precision}.",
            "display_precision",
        )
    return display_precision


def _unit(unit_code: Optional[str], field: str = "unit_code") -> UnitDefinition:
    if not isinstance(unit_code, str) or _is_blank(unit_code):
        raise _refuse("MISSING_UNIT", f"{field} is required and must be a catalog unit code.", field)
    definition = UNIT_CATALOG.get(unit_code.strip())
    if definition is None:
        raise _refuse(
            "UNKNOWN_UNIT",
            f"{field} {unit_code!r} is not in the unit catalog; use list_units to see the codes.",
            field,
        )
    return UnitDefinition(**definition)


def _conversion_factor(source: UnitDefinition, target: UnitDefinition) -> Decimal:
    if source.quantity != target.quantity:
        raise _refuse(
            "INCOMPATIBLE_QUANTITIES",
            f"{source.unit_code} is a {source.quantity} unit and {target.unit_code} is a "
            f"{target.quantity} unit; they cannot be converted.",
            "target_unit_code",
        )
    with localcontext() as ctx:
        ctx.prec = 28
        return Decimal(source.to_base_factor) / Decimal(target.to_base_factor)


def _scale(value: Decimal, source: UnitDefinition, target: UnitDefinition) -> Decimal:
    """Scale one exact decimal by the catalog factor ratio in a single 28-digit operation.

    Multiplying and dividing in one expression keeps exact ratios exact (3000 MINUTE is
    exactly 50 HOUR); pre-rounding the factor first would lose a digit in the last place.
    """
    if source.unit_code == target.unit_code:
        return _check_finite(value)
    with localcontext() as ctx:
        ctx.prec = 28
        result = value * Decimal(source.to_base_factor) / Decimal(target.to_base_factor)
    return _check_finite(result)


def _utc_now(state: MainModel) -> str:
    return state.current_time


def _local_time(utc_text: str) -> str:
    """Render an ISO-8601 UTC instant in America/Chicago (CDT, UTC-5)."""
    from datetime import datetime, timedelta, timezone

    text = utc_text.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        instant = datetime.fromisoformat(text)
    except ValueError:
        return utc_text
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    chicago = timezone(timedelta(hours=-5), "CDT")
    return instant.astimezone(chicago).isoformat()


def _next_reference(state: MainModel) -> str:
    used = set(state.calculations.keys())
    candidate = state.calculation_sequence
    while True:
        candidate += 1
        reference = f"CAL-{candidate:04d}"
        if reference not in used:
            return reference


def _taken_references(state: MainModel) -> set:
    return set(state.calculations.keys())


# ---------------------------------------------------------------------------
# Arithmetic expression tokenizer and recursive-descent parser
# ---------------------------------------------------------------------------


def _tokenize(expression: str) -> tuple:
    tokens: List[tuple] = []
    operands = 0
    index = 0
    length = len(expression)
    while index < length:
        char = expression[index]
        if char in " \t\r\n":
            index += 1
            continue
        if char.isdigit() or char == ".":
            start = index
            seen_dot = False
            while index < length and (expression[index].isdigit() or expression[index] == "."):
                if expression[index] == ".":
                    if seen_dot:
                        raise _refuse(
                            "INVALID_EXPRESSION",
                            f"Malformed number at position {start + 1}: more than one decimal point.",
                            "expression",
                        )
                    seen_dot = True
                index += 1
            if index < length and expression[index] in "eE":
                probe = index + 1
                if probe < length and expression[probe] in "+-":
                    probe += 1
                if probe < length and expression[probe].isdigit():
                    while probe < length and expression[probe].isdigit():
                        probe += 1
                    index = probe
            text = expression[start:index]
            try:
                value = Decimal(text)
            except (ArithmeticError, ValueError):
                raise _refuse(
                    "INVALID_EXPRESSION",
                    f"Malformed number {text!r} at position {start + 1}.",
                    "expression",
                )
            if not value.is_finite():
                raise _refuse(
                    "INVALID_EXPRESSION",
                    f"Literal {text!r} at position {start + 1} is not finite.",
                    "expression",
                )
            tokens.append(("NUM", text, start, value))
            operands += 1
            continue
        if char == "*":
            if index + 1 < length and expression[index + 1] == "*":
                tokens.append(("OP", "**", index, None))
                index += 2
                continue
            tokens.append(("OP", "*", index, None))
            index += 1
            continue
        if char in "+-/":
            tokens.append(("OP", char, index, None))
            index += 1
            continue
        if char == "(":
            tokens.append(("LP", "(", index, None))
            index += 1
            continue
        if char == ")":
            tokens.append(("RP", ")", index, None))
            index += 1
            continue
        raise _refuse(
            "INVALID_EXPRESSION",
            f"Unsupported character {char!r} at position {index + 1}; only decimal literals, "
            "+ - * / ** and parentheses are accepted.",
            "expression",
        )
    if not tokens:
        raise _refuse(
            "INVALID_EXPRESSION",
            "expression is empty; supply arithmetic over decimal literals.",
            "expression",
        )
    return tokens, operands


class _Parser:
    def __init__(self, tokens: List[tuple], expression: str):
        self.tokens = tokens
        self.expression = expression
        self.pos = 0

    def _peek(self) -> Optional[tuple]:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def parse(self) -> Decimal:
        value = self._expr()
        token = self._peek()
        if token is not None:
            raise _refuse(
                "INVALID_EXPRESSION",
                f"Unexpected {token[1]!r} at position {token[2] + 1}.",
                "expression",
            )
        return value

    def _expr(self) -> Decimal:
        value = self._term()
        while True:
            token = self._peek()
            if token is not None and token[0] == "OP" and token[1] in ("+", "-"):
                self.pos += 1
                right = self._term()
                value = self._apply(token[1], value, right)
            else:
                return value

    def _term(self) -> Decimal:
        value = self._unary()
        while True:
            token = self._peek()
            if token is not None and token[0] == "OP" and token[1] in ("*", "/"):
                self.pos += 1
                right = self._unary()
                value = self._apply(token[1], value, right)
            else:
                return value

    def _unary(self) -> Decimal:
        token = self._peek()
        if token is not None and token[0] == "OP" and token[1] in ("+", "-"):
            self.pos += 1
            operand = self._unary()
            return operand if token[1] == "+" else -operand
        return self._power()

    def _power(self) -> Decimal:
        base = self._primary()
        token = self._peek()
        if token is not None and token[0] == "OP" and token[1] == "**":
            self.pos += 1
            exponent = self._unary()
            return self._apply("**", base, exponent)
        return base

    def _primary(self) -> Decimal:
        token = self._peek()
        if token is None:
            raise _refuse(
                "INVALID_EXPRESSION",
                f"expression ends early at position {len(self.expression) + 1}; an operand is missing.",
                "expression",
            )
        if token[0] == "NUM":
            self.pos += 1
            return token[3]
        if token[0] == "LP":
            self.pos += 1
            value = self._expr()
            closing = self._peek()
            if closing is None or closing[0] != "RP":
                raise _refuse(
                    "INVALID_EXPRESSION",
                    f"Unbalanced '(' at position {token[2] + 1}; a closing parenthesis is missing.",
                    "expression",
                )
            self.pos += 1
            return value
        raise _refuse(
            "INVALID_EXPRESSION",
            f"Unexpected {token[1]!r} at position {token[2] + 1}; an operand is required.",
            "expression",
        )

    def _apply(self, operator: str, left: Decimal, right: Decimal) -> Decimal:
        with localcontext() as ctx:
            ctx.prec = 28
            try:
                if operator == "+":
                    return left + right
                if operator == "-":
                    return left - right
                if operator == "*":
                    return left * right
                if operator == "/":
                    if right == 0:
                        raise DivisionByZero
                    return left / right
                if right == 0:
                    return Decimal(1)
                if left == 0 and right < 0:
                    raise DivisionByZero
                if abs(left) != 1 and abs(right) > MAX_ABS_ADJUSTED_EXPONENT:
                    raise _refuse(
                        "NON_FINITE_RESULT",
                        f"The exponent {_dec_str(right)} is too large for a finite business figure.",
                        "expression",
                    )
                return left ** right
            except DivisionByZero:
                raise _refuse(
                    "DIVISION_BY_ZERO",
                    "The expression divides by zero, which is not a usable business figure.",
                    "expression",
                )
            except ArithmeticError as exc:
                raise _refuse(
                    "NON_FINITE_RESULT",
                    f"The expression cannot be evaluated to a finite figure at 28 significant "
                    f"digits: {exc}.",
                    "expression",
                )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class CalcDesk:
    """The analyst's calculation desk at Bellwether Data Workshop."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal lookups ---------------------------------------------------

    def _u(self, unit_code: Optional[str], field: str = "unit_code") -> UnitDefinition:
        if not isinstance(unit_code, str) or _is_blank(unit_code):
            raise _refuse("MISSING_UNIT", f"{field} is required and must be a catalog unit code.", field)
        definition = self.config.units.get(unit_code.strip())
        if definition is None:
            raise _refuse(
                "UNKNOWN_UNIT",
                f"{field} {unit_code!r} is not in the unit catalog; use list_units to see the codes.",
                field,
            )
        return definition

    def _policy(self, case_reference: Optional[str], field: str = "case_reference") -> CaseUnitPolicy:
        if not isinstance(case_reference, str) or _is_blank(case_reference):
            raise _refuse(
                "MISSING_CASE_REFERENCE",
                f"{field} is required: a calculation must cite the case reference issued by the brief.",
                field,
            )
        policy = self.config.case_unit_policies.get(case_reference.strip())
        if policy is None:
            raise _refuse(
                "MISSING_CASE_POLICY",
                f"No case unit policy is recorded for {case_reference!r}; record_case_unit_policy must "
                "mirror the brief's unit commitments before a figure can be cited for that case.",
                field,
            )
        return policy

    def _policy_units(self, policy: CaseUnitPolicy, quantity: str) -> tuple:
        if quantity == "time":
            return policy.dwell_capture_unit, policy.dwell_reporting_unit
        if quantity == "mass":
            return policy.weight_unit, policy.weight_unit
        return policy.distance_unit, policy.distance_unit

    def _check_case_units(
        self,
        policy: CaseUnitPolicy,
        source: UnitDefinition,
        target: UnitDefinition,
    ) -> None:
        capture, reporting = self._policy_units(policy, source.quantity)
        if source.unit_code != capture:
            raise _refuse(
                "SOURCE_UNIT_MISMATCH",
                f"Case {policy.case_reference} declares its {source.quantity} figures captured in "
                f"{capture}; {source.unit_code} contradicts the brief and cannot be saved as the "
                "citable source unit.",
                "source_unit_code",
            )
        if target.unit_code != reporting:
            raise _refuse(
                "NON_REPORTING_UNIT",
                f"Case {policy.case_reference} reports {source.quantity} figures in {reporting}; "
                f"{target.unit_code} cannot be saved as the citable figure.",
                "target_unit_code",
            )

    def _emit(self, payload: dict) -> dict:
        return payload

    # -- catalog reads ------------------------------------------------------

    @tool
    def list_units(self, quantity: Optional[str] = None) -> dict:
        """List the closed unit catalog with codes, symbols, dimensions and exact factors.

        Args:
            quantity: Optional dimension filter, one of time, mass, length; omit to list all six units.

        Returns:
            Dict with units (each carrying unit_code, symbol, quantity, exact to_base_factor as a
            decimal string, base_unit_code and label) and count. Read-only; nothing is written.
        """
        try:
            rows = [
                {
                    "unit_code": u.unit_code,
                    "symbol": u.symbol,
                    "quantity": u.quantity,
                    "to_base_factor": u.to_base_factor,
                    "base_unit_code": u.base_unit_code,
                    "label": u.label,
                }
                for u in self.config.units.values()
            ]
            if quantity is not None:
                if not isinstance(quantity, str) or quantity.strip() not in QUANTITIES:
                    raise _refuse(
                        "INVALID_QUANTITY",
                        "quantity must be one of time, mass, length.",
                        "quantity",
                    )
                wanted = quantity.strip()
                rows = [r for r in rows if r["quantity"] == wanted]
            rows.sort(key=lambda r: (QUANTITIES.index(r["quantity"]), r["unit_code"]))
            return {"success": True, "units": rows, "count": len(rows)}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_statistic_catalog(self) -> dict:
        """List the statistic codes, percentile methods and default display precision.

        Returns:
            Dict with statistics (statistic_code, unit_behavior, requires_weights,
            requires_percentiles, definition), percentile_methods (method_code, definition,
            reference, consequence_note), default_display_precision, count_unit and
            expression_unit. Read-only; nothing is written.
        """
        stats = [
            {
                "statistic_code": s.statistic_code,
                "unit_behavior": s.unit_behavior,
                "requires_weights": s.requires_weights,
                "requires_percentiles": s.requires_percentiles,
                "definition": s.definition,
            }
            for s in self.config.statistics.values()
        ]
        order = {code: i for i, code in enumerate(ALL_STATISTICS)}
        stats.sort(key=lambda r: order.get(r["statistic_code"], 99))
        methods = [
            {
                "method_code": m.method_code,
                "definition": m.definition,
                "reference": m.reference,
                "consequence_note": m.consequence_note,
            }
            for m in self.config.percentile_methods.values()
        ]
        method_order = {m["method_code"]: i for i, m in enumerate(PERCENTILE_METHODS)}
        methods.sort(key=lambda r: method_order.get(r["method_code"], 99))
        return {
            "success": True,
            "statistics": stats,
            "percentile_methods": methods,
            "default_display_precision": DEFAULT_DISPLAY_PRECISION,
            "count_unit": dict(COUNT_UNIT),
            "expression_unit": dict(EXPRESSION_UNIT),
        }

    # -- case unit policy ---------------------------------------------------

    def _policy_payload(self, policy: CaseUnitPolicy) -> dict:
        return {
            "case_reference": policy.case_reference,
            "client_name": policy.client_name,
            "dwell_capture_unit": policy.dwell_capture_unit,
            "dwell_reporting_unit": policy.dwell_reporting_unit,
            "weight_unit": policy.weight_unit,
            "distance_unit": policy.distance_unit,
            "revision": policy.revision,
            "correction_reason": policy.correction_reason,
            "recorded_at": policy.recorded_at,
            "updated_at": policy.updated_at,
            "history": [h.model_dump() for h in policy.history],
        }

    @tool
    def record_case_unit_policy(
        self,
        case_reference: str,
        client_name: str,
        dwell_capture_unit: str,
        dwell_reporting_unit: str,
        weight_unit: str,
        distance_unit: str,
        correction_reason: Optional[str] = None,
    ) -> dict:
        """Mirror the engagement brief's unit commitments for one case reference.

        The first recording creates revision 1; recording again for the same case is a correction
        that requires correction_reason, increments revision and keeps the prior commitment in
        history (newest first). Every unit code must exist in the catalog with the right dimension.

        Args:
            case_reference: Case identifier issued by the brief, e.g. HF-Q2-2026-XD; echoed verbatim.
            client_name: Client display name from the brief, e.g. Halverson Freight.
            dwell_capture_unit: Time unit code the source records dwell in, e.g. MINUTE.
            dwell_reporting_unit: Time unit code the client reads dwell in, e.g. HOUR.
            weight_unit: Mass unit code the case declares for weight, e.g. POUND.
            distance_unit: Length unit code the case declares for distance, e.g. MILE.
            correction_reason: Why an existing policy is replaced; required on a repeat recording.

        Returns:
            Dict with policy carrying the current commitments, revision, correction_reason,
            recorded_at, updated_at and the prior-revision history. Read it back with
            get_case_unit_policy before saving a calculation.
        """
        try:
            if not isinstance(case_reference, str) or _is_blank(case_reference):
                raise _refuse(
                    "MISSING_CASE_REFERENCE",
                    "case_reference is required: CalcDesk never mints a case reference.",
                    "case_reference",
                )
            key = case_reference.strip()
            if not isinstance(client_name, str) or _is_blank(client_name):
                raise _refuse("MISSING_CLIENT_NAME", "client_name is required.", "client_name")
            capture = self._u(dwell_capture_unit, "dwell_capture_unit")
            reporting = self._u(dwell_reporting_unit, "dwell_reporting_unit")
            weight = self._u(weight_unit, "weight_unit")
            distance = self._u(distance_unit, "distance_unit")
            for definition, field in (
                (capture, "dwell_capture_unit"),
                (reporting, "dwell_reporting_unit"),
            ):
                if definition.quantity != "time":
                    raise _refuse(
                        "WRONG_QUANTITY",
                        f"{field} must be a time unit; {definition.unit_code} is a "
                        f"{definition.quantity} unit.",
                        field,
                    )
            if weight.quantity != "mass":
                raise _refuse(
                    "WRONG_QUANTITY",
                    f"weight_unit must be a mass unit; {weight.unit_code} is a {weight.quantity} unit.",
                    "weight_unit",
                )
            if distance.quantity != "length":
                raise _refuse(
                    "WRONG_QUANTITY",
                    f"distance_unit must be a length unit; {distance.unit_code} is a "
                    f"{distance.quantity} unit.",
                    "distance_unit",
                )
            now = _utc_now(self.config)
            existing = self.config.case_unit_policies.get(key)
            if existing is not None:
                if not isinstance(correction_reason, str) or _is_blank(correction_reason):
                    raise _refuse(
                        "MISSING_CORRECTION_REASON",
                        f"Case {key} already has a recorded unit policy at revision {existing.revision}; "
                        "recording again is a correction and requires correction_reason.",
                        "correction_reason",
                    )
                prior = PolicyRevision(
                    revision=existing.revision,
                    dwell_capture_unit=existing.dwell_capture_unit,
                    dwell_reporting_unit=existing.dwell_reporting_unit,
                    weight_unit=existing.weight_unit,
                    distance_unit=existing.distance_unit,
                    correction_reason=existing.correction_reason,
                    recorded_at=existing.recorded_at,
                    updated_at=existing.updated_at,
                )
                policy = CaseUnitPolicy(
                    case_reference=key,
                    client_name=client_name.strip(),
                    dwell_capture_unit=capture.unit_code,
                    dwell_reporting_unit=reporting.unit_code,
                    weight_unit=weight.unit_code,
                    distance_unit=distance.unit_code,
                    revision=existing.revision + 1,
                    correction_reason=correction_reason.strip(),
                    recorded_at=existing.recorded_at,
                    updated_at=now,
                    history=[prior] + list(existing.history),
                )
            else:
                policy = CaseUnitPolicy(
                    case_reference=key,
                    client_name=client_name.strip(),
                    dwell_capture_unit=capture.unit_code,
                    dwell_reporting_unit=reporting.unit_code,
                    weight_unit=weight.unit_code,
                    distance_unit=distance.unit_code,
                    revision=1,
                    correction_reason=None,
                    recorded_at=now,
                    updated_at=now,
                    history=[],
                )
            candidate = self.config.model_copy(deep=True)
            candidate.case_unit_policies[key] = policy
            MainModel(**candidate.model_dump())
            self.config.case_unit_policies[key] = policy
            return {"success": True, "policy": self._policy_payload(policy)}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_case_unit_policy(self, case_reference: str) -> dict:
        """Read the current unit commitments, revision and timestamps for one case.

        Args:
            case_reference: Case identifier as issued by the brief and echoed at recording.

        Returns:
            Dict with policy (current commitments, revision, correction_reason, recorded_at,
            updated_at and the full history of prior commitments). Read-only; nothing is written.
        """
        try:
            if not isinstance(case_reference, str) or _is_blank(case_reference):
                raise _refuse(
                    "MISSING_CASE_POLICY",
                    "case_reference is required; no unit policy can be read for an empty reference.",
                    "case_reference",
                )
            policy = self._policy(case_reference)
            return {"success": True, "policy": self._policy_payload(policy)}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_case_unit_policies(
        self,
        client_name: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List the case references that already have a recorded unit policy.

        Args:
            client_name: Optional exact client display name filter, e.g. Halverson Freight.
            limit: Maximum rows to return, 1-100; default 20.
            offset: Rows to skip for pagination; default 0.

        Returns:
            Dict with policies (case_reference, client_name, current unit commitments, revision,
            updated_at), newest update first, plus total, limit and offset. Read-only.
        """
        try:
            if limit is None:
                size = 20
            else:
                if isinstance(limit, bool) or not isinstance(limit, int):
                    raise _refuse("INVALID_LIMIT", "limit must be an integer between 1 and 100.", "limit")
                if limit < 1 or limit > 100:
                    raise _refuse("INVALID_LIMIT", "limit must be between 1 and 100.", "limit")
                size = limit
            if offset is None:
                start = 0
            else:
                if isinstance(offset, bool) or not isinstance(offset, int):
                    raise _refuse("INVALID_OFFSET", "offset must be an integer of 0 or more.", "offset")
                if offset < 0:
                    raise _refuse("INVALID_OFFSET", "offset must be 0 or more.", "offset")
                start = offset
            if client_name is not None and not isinstance(client_name, str):
                raise _refuse("INVALID_CLIENT_NAME", "client_name must be a string.", "client_name")
            rows = [p for p in self.config.case_unit_policies.values()]
            if client_name is not None:
                rows = [p for p in rows if p.client_name == client_name]
            rows.sort(key=lambda p: (p.updated_at, p.case_reference), reverse=True)
            window = rows[start : start + size]
            return {
                "success": True,
                "policies": [
                    {
                        "case_reference": p.case_reference,
                        "client_name": p.client_name,
                        "dwell_capture_unit": p.dwell_capture_unit,
                        "dwell_reporting_unit": p.dwell_reporting_unit,
                        "weight_unit": p.weight_unit,
                        "distance_unit": p.distance_unit,
                        "revision": p.revision,
                        "updated_at": p.updated_at,
                    }
                    for p in window
                ],
                "total": len(rows),
                "limit": size,
                "offset": start,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # -- statistics ---------------------------------------------------------

    def _percentile_value(
        self,
        ordered: List[Decimal],
        percentile: Decimal,
        method_code: str,
    ) -> tuple:
        n = len(ordered)
        with localcontext() as ctx:
            ctx.prec = 28
            if method_code == "NEAREST_RANK":
                raw = percentile * Decimal(n) / Decimal(100)
                rank = int(raw.to_integral_value(rounding=ROUND_CEILING))
                rank = max(1, min(rank, n))
                notes = []
                if rank == n:
                    notes.append(
                        f"NEAREST_RANK returned the maximum because ceil({_dec_str(percentile)}/100 * n) "
                        f"= n for n = {n}."
                    )
                if percentile == 50 and n % 2 == 0:
                    notes.append(
                        f"NEAREST_RANK p50 differs from median for even n: rank ceil(0.5*{n})={rank}."
                    )
                return ordered[rank - 1], (" ".join(notes) if notes else None)
            h = (Decimal(n - 1) * percentile / Decimal(100)) + Decimal(1)
            lower = int(h.to_integral_value(rounding=ROUND_FLOOR))
            upper = int(h.to_integral_value(rounding=ROUND_CEILING))
            if lower < 1:
                lower = 1
            if upper > n:
                upper = n
            if lower == upper:
                return ordered[lower - 1], None
            low_value = ordered[lower - 1]
            high_value = ordered[upper - 1]
            value = low_value + (h - Decimal(lower)) * (high_value - low_value)
            return value, None

    def _statistics_core(
        self,
        values,
        source: UnitDefinition,
        target: UnitDefinition,
        weights,
        statistics,
        percentiles,
        method_code: Optional[str],
        display_precision: int,
    ) -> dict:
        if not isinstance(values, list) or not values:
            raise _refuse(
                "EMPTY_VALUES",
                "values must be a non-empty array of numbers or decimal literal strings.",
                "values",
            )
        parsed = [_parse_decimal(raw, "values", i) for i, raw in enumerate(values)]
        _conversion_factor(source, target)

        parsed_weights: Optional[List[Decimal]] = None
        if weights is not None:
            if not isinstance(weights, list):
                raise _refuse("INVALID_WEIGHTS", "weights must be an array of non-negative numbers.", "weights")
            parsed_weights = [_parse_decimal(raw, "weights", i) for i, raw in enumerate(weights)]
            if len(parsed_weights) != len(parsed):
                raise _refuse(
                    "WEIGHTS_LENGTH_MISMATCH",
                    f"weights has {len(parsed_weights)} entries but values has {len(parsed)}; they must "
                    "be the same length.",
                    "weights",
                )
            for index, weight in enumerate(parsed_weights):
                if weight < 0:
                    raise _refuse(
                        "NEGATIVE_WEIGHT",
                        f"weights[{index}] is {_dec_str(weight)}; weights must be non-negative.",
                        "weights",
                    )
            if not any(weight > 0 for weight in parsed_weights):
                raise _refuse(
                    "ZERO_TOTAL_WEIGHT",
                    "The weights sum to zero, so a weighted mean cannot be computed.",
                    "weights",
                )

        parsed_percentiles: List[Decimal] = []
        if percentiles is not None:
            if not isinstance(percentiles, list):
                raise _refuse(
                    "INVALID_PERCENTILES",
                    "percentiles must be an array of numbers in (0,100].",
                    "percentiles",
                )
            for index, raw in enumerate(percentiles):
                value = _parse_decimal(raw, "percentiles", index)
                if value <= 0 or value > 100:
                    raise _refuse(
                        "PERCENTILE_OUT_OF_RANGE",
                        f"percentiles[{index}] is {_dec_str(value)}; percentiles must be in (0,100].",
                        "percentiles",
                    )
                parsed_percentiles.append(value)

        resolved_method: Optional[str] = None
        if method_code is not None:
            if not isinstance(method_code, str) or method_code.strip() not in self.config.percentile_methods:
                raise _refuse(
                    "UNKNOWN_METHOD",
                    f"method_code {method_code!r} is not a percentile method; use "
                    "list_statistic_catalog to see the codes.",
                    "method_code",
                )
            resolved_method = method_code.strip()

        requested: List[str]
        if statistics is None:
            requested = list(DEFAULT_STATISTICS)
            if parsed_weights is not None:
                requested.append("weighted_mean")
            if parsed_percentiles:
                requested.append("percentile")
        else:
            if not isinstance(statistics, list) or not statistics:
                raise _refuse(
                    "INVALID_STATISTICS",
                    "statistics must be a non-empty array of catalog statistic codes.",
                    "statistics",
                )
            requested = []
            for index, code in enumerate(statistics):
                if not isinstance(code, str) or code.strip() not in ALL_STATISTICS:
                    raise _refuse(
                        "UNKNOWN_STATISTIC",
                        f"statistics[{index}] {code!r} is not a catalog statistic code; use "
                        "list_statistic_catalog to see the codes.",
                        "statistics",
                    )
                requested.append(code.strip())
        if "weighted_mean" in requested and parsed_weights is None:
            raise _refuse(
                "MISSING_WEIGHTS",
                "weighted_mean requires weights with the same length as values.",
                "weights",
            )
        if "percentile" in requested and not parsed_percentiles:
            raise _refuse(
                "MISSING_PERCENTILES",
                "percentile requires percentiles, e.g. [90].",
                "percentiles",
            )
        if "percentile" in requested and resolved_method is None:
            resolved_method = "NEAREST_RANK"
        if "percentile" not in requested:
            resolved_method = None

        ordered = sorted(parsed)
        n = len(parsed)
        rows: List[dict] = []

        def scaled(value: Decimal) -> Decimal:
            return _scale(value, source, target)

        def unit_row(label: str, value: Decimal, consequence: Optional[str] = None) -> dict:
            final = scaled(value)
            if not final.is_finite():
                raise _refuse(
                    "NON_FINITE_RESULT",
                    f"{label} is not a finite figure in {target.unit_code}; check the inputs.",
                    "values",
                )
            return {
                "result_label": label,
                "value": _dec_str(final),
                "unit_code": target.unit_code,
                "unit_symbol": target.symbol,
                "display_value": _round_display(final, display_precision),
                "percentile": None,
                "method_code": None,
                "consequence_note": consequence,
            }

        with localcontext() as ctx:
            ctx.prec = 28
            total = sum(parsed, Decimal(0))
            for code in requested:
                if code == "count":
                    rows.append(
                        {
                            "result_label": "count",
                            "value": str(n),
                            "unit_code": COUNT_UNIT["unit_code"],
                            "unit_symbol": COUNT_UNIT["symbol"],
                            "display_value": str(n),
                            "percentile": None,
                            "method_code": None,
                            "consequence_note": None,
                        }
                    )
                elif code == "sum":
                    rows.append(unit_row("sum", total))
                elif code == "mean":
                    rows.append(unit_row("mean", total / Decimal(n)))
                elif code == "weighted_mean":
                    assert parsed_weights is not None
                    weight_total = sum(parsed_weights, Decimal(0))
                    numerator = sum(
                        (w * v for w, v in zip(parsed_weights, parsed)), Decimal(0)
                    )
                    rows.append(unit_row("weighted_mean", numerator / weight_total))
                elif code == "median":
                    if n % 2 == 1:
                        rows.append(unit_row("median", ordered[n // 2]))
                    else:
                        middle = (ordered[n // 2 - 1] + ordered[n // 2]) / Decimal(2)
                        rows.append(unit_row("median", middle))
                elif code == "min":
                    rows.append(unit_row("min", ordered[0]))
                elif code == "max":
                    rows.append(unit_row("max", ordered[-1]))
                elif code == "percentile":
                    for percentile in parsed_percentiles:
                        value, note = self._percentile_value(ordered, percentile, resolved_method or "NEAREST_RANK")
                        row = unit_row(f"p{_dec_str(percentile)}", value, note)
                        row["percentile"] = float(percentile)
                        row["method_code"] = resolved_method
                        rows.append(row)

        return {
            "value_count": n,
            "used_count": n,
            "weights_used": parsed_weights is not None,
            "source_unit_code": source.unit_code,
            "target_unit_code": target.unit_code,
            "percentiles_requested": [float(p) for p in parsed_percentiles],
            "method_code": resolved_method,
            "display_precision": display_precision,
            "results": rows,
        }

    @tool
    def compute_statistics(
        self,
        values: List[Union[int, float, str]],
        source_unit_code: str,
        target_unit_code: Optional[str] = None,
        weights: Optional[List[Union[int, float, str]]] = None,
        statistics: Optional[List[str]] = None,
        percentiles: Optional[List[Union[int, float, str]]] = None,
        method_code: Optional[str] = None,
        case_reference: Optional[str] = None,
        display_precision: Optional[int] = None,
    ) -> dict:
        """Compute descriptive statistics over supplied values and label every figure with its unit.

        Figures are computed on the unrounded supplied decimals in source_unit_code; when
        target_unit_code is given each unit-bearing figure is scaled by the exact catalog factor
        ratio while count stays COUNT. Blank or null values are refused with their index.

        Args:
            values: Values to summarize, one or more; each a JSON number or exact decimal literal string.
            source_unit_code: Catalog code the values are expressed in, e.g. MINUTE.
            target_unit_code: Optional catalog code to report in, e.g. HOUR; omit to report in source.
            weights: Optional dimensionless weights with the same length as values; non-negative.
            statistics: Optional subset of count, sum, mean, weighted_mean, median, min, max, percentile.
            percentiles: Percentiles in (0,100], e.g. [90, 50]; required when percentile is requested.
            method_code: NEAREST_RANK (default) or LINEAR_TYPE7; travels on every percentile row.
            case_reference: Optional case identifier whose recorded unit policy must agree.
            display_precision: Decimal places for display_value, 0-12; default 6.

        Returns:
            Dict with value_count, used_count, weights_used, source and target units,
            percentiles_requested, method_code, display_precision and results: one row per figure
            with result_label, full-precision value, unit_code, unit_symbol, display_value,
            percentile, method_code and consequence_note.
        """
        try:
            precision = _check_precision(display_precision)
            source = self._u(source_unit_code, "source_unit_code")
            if target_unit_code is None:
                target = source
            else:
                target = self._u(target_unit_code, "target_unit_code")
            _conversion_factor(source, target)
            if case_reference is not None:
                policy = self._policy(case_reference)
                capture, _reporting = self._policy_units(policy, source.quantity)
                if source.unit_code != capture:
                    raise _refuse(
                        "SOURCE_UNIT_MISMATCH",
                        f"Case {policy.case_reference} declares its {source.quantity} figures captured "
                        f"in {capture}; {source.unit_code} contradicts the brief and is refused rather "
                        "than silently fixed.",
                        "source_unit_code",
                    )
            payload = self._statistics_core(
                values,
                source,
                target,
                weights,
                statistics,
                percentiles,
                method_code,
                precision,
            )
            response = {"success": True}
            response.update(payload)
            return response
        except _Refusal as refusal:
            return refusal.envelope()

    # -- calculation construction -------------------------------------------

    def _build_calculation(
        self,
        kind: str,
        case_reference,
        title,
        group_label,
        source_reference,
        expression,
        values,
        weights,
        source_unit_code,
        target_unit_code,
        percentiles,
        method_code,
        display_precision,
        reference: str,
        supersedes: Optional[str] = None,
        supersession_reason: Optional[str] = None,
    ) -> Calculation:
        if not isinstance(kind, str) or kind not in ("EXPRESSION", "CONVERSION", "STATISTICS"):
            raise _refuse(
                "INVALID_CALCULATION_KIND",
                "calculation_kind must be one of EXPRESSION, CONVERSION, STATISTICS.",
                "calculation_kind",
            )
        if not isinstance(title, str) or _is_blank(title):
            raise _refuse("MISSING_TITLE", "title is required for a saved calculation.", "title")
        if group_label is not None and not isinstance(group_label, str):
            raise _refuse("INVALID_GROUP_LABEL", "group_label must be a string when supplied.", "group_label")
        if source_reference is not None and not isinstance(source_reference, str):
            raise _refuse(
                "INVALID_SOURCE_REFERENCE",
                "source_reference must be an opaque string when supplied.",
                "source_reference",
            )
        policy = self._policy(case_reference)
        precision = _check_precision(display_precision)
        now = _utc_now(self.config)
        blank_label = _is_blank(group_label)

        stored_expression: Optional[str] = None
        stored_values: Optional[List[str]] = None
        stored_weights: Optional[List[str]] = None
        source_code: Optional[str] = None
        target_code: Optional[str] = None
        value_count = 0
        used_count = 0
        resolved_method: Optional[str] = None
        requested_percentiles: List[float] = []
        results: List[CalculationResult] = []

        if kind == "EXPRESSION":
            if not isinstance(expression, str) or _is_blank(expression):
                raise _refuse(
                    "MISSING_EXPRESSION",
                    "calculation_kind EXPRESSION requires expression.",
                    "expression",
                )
            value, operand_count, normalized = self._evaluate(expression)
            stored_expression = normalized
            value_count = operand_count
            used_count = operand_count
            results = [
                CalculationResult(
                    result_label="value",
                    value=_dec_str(value),
                    unit_code=EXPRESSION_UNIT["unit_code"],
                    unit_symbol=EXPRESSION_UNIT["symbol"],
                    display_value=_round_display(value, precision),
                )
            ]
        else:
            if not isinstance(source_unit_code, str) or _is_blank(source_unit_code):
                raise _refuse(
                    "MISSING_UNIT",
                    f"calculation_kind {kind} requires source_unit_code.",
                    "source_unit_code",
                )
            source = self._u(source_unit_code, "source_unit_code")
            if target_unit_code is None or (isinstance(target_unit_code, str) and _is_blank(target_unit_code)):
                if kind == "CONVERSION":
                    raise _refuse(
                        "MISSING_UNIT",
                        "calculation_kind CONVERSION requires target_unit_code.",
                        "target_unit_code",
                    )
                target = source
            else:
                target = self._u(target_unit_code, "target_unit_code")
            _conversion_factor(source, target)
            self._check_case_units(policy, source, target)
            source_code = source.unit_code
            target_code = target.unit_code
            if not isinstance(values, list) or not values:
                raise _refuse(
                    "EMPTY_VALUES",
                    f"calculation_kind {kind} requires a non-empty values array.",
                    "values",
                )
            parsed = [_parse_decimal(raw, "values", i) for i, raw in enumerate(values)]
            stored_values = [_dec_str(value) for value in parsed]
            value_count = len(parsed)
            used_count = len(parsed)
            if kind == "CONVERSION":
                for value in parsed:
                    converted = self._convert_one(source, target, value)
                    if not converted.is_finite():
                        raise _refuse(
                            "NON_FINITE_RESULT",
                            "A converted value is not finite; check the inputs.",
                            "values",
                        )
                    results.append(
                        CalculationResult(
                            result_label="converted_value",
                            value=_dec_str(converted),
                            unit_code=target.unit_code,
                            unit_symbol=target.symbol,
                            display_value=_round_display(converted, precision),
                        )
                    )
            else:
                if weights is not None and not isinstance(weights, list):
                    raise _refuse(
                        "INVALID_WEIGHTS",
                        "weights must be an array of non-negative numbers.",
                        "weights",
                    )
                payload = self._statistics_core(
                    values,
                    source,
                    target,
                    weights,
                    None,
                    percentiles,
                    method_code,
                    precision,
                )
                if weights is not None:
                    stored_weights = [
                        _dec_str(_parse_decimal(raw, "weights", i)) for i, raw in enumerate(weights)
                    ]
                resolved_method = payload["method_code"]
                requested_percentiles = list(payload["percentiles_requested"])
                value_count = payload["value_count"]
                used_count = payload["used_count"]
                results = [CalculationResult(**row) for row in payload["results"]]

        return Calculation(
            calculation_reference=reference,
            case_reference=policy.case_reference,
            calculation_kind=kind,
            title=title.strip(),
            group_label=group_label,
            group_label_blank=blank_label,
            status="ACTIVE",
            supersedes_calculation_reference=supersedes,
            superseded_by_calculation_reference=None,
            supersession_reason=supersession_reason,
            void_reason=None,
            source_reference=source_reference,
            policy_revision=policy.revision,
            display_precision=precision,
            expression=stored_expression,
            values=stored_values,
            weights=stored_weights,
            source_unit_code=source_code,
            target_unit_code=target_code,
            value_count=value_count,
            used_count=used_count,
            method_code=resolved_method,
            percentiles_requested=requested_percentiles,
            results=results,
            created_at=now,
            local_time=_local_time(now),
        )

    def _calculation_payload(self, calculation: Calculation) -> dict:
        return {
            "calculation_reference": calculation.calculation_reference,
            "case_reference": calculation.case_reference,
            "calculation_kind": calculation.calculation_kind,
            "title": calculation.title,
            "group_label": calculation.group_label,
            "group_label_blank": calculation.group_label_blank,
            "status": calculation.status,
            "supersedes_calculation_reference": calculation.supersedes_calculation_reference,
            "superseded_by_calculation_reference": calculation.superseded_by_calculation_reference,
            "supersession_reason": calculation.supersession_reason,
            "void_reason": calculation.void_reason,
            "source_reference": calculation.source_reference,
            "policy_revision": calculation.policy_revision,
            "display_precision": calculation.display_precision,
            "expression": calculation.expression,
            "values": list(calculation.values) if calculation.values is not None else None,
            "weights": list(calculation.weights) if calculation.weights is not None else None,
            "source_unit_code": calculation.source_unit_code,
            "target_unit_code": calculation.target_unit_code,
            "value_count": calculation.value_count,
            "used_count": calculation.used_count,
            "method_code": calculation.method_code,
            "percentiles_requested": list(calculation.percentiles_requested),
            "results": [row.model_dump() for row in calculation.results],
            "created_at": calculation.created_at,
            "local_time": calculation.local_time,
        }

    def _install(self, candidate: MainModel, reference: str, calculation: Calculation) -> None:
        candidate.calculations[reference] = calculation
        candidate.calculation_sequence = max(
            candidate.calculation_sequence, int(reference.split("-")[1])
        )
        MainModel(**candidate.model_dump())
        self.config = candidate

    @tool
    def save_calculation(
        self,
        case_reference: str,
        calculation_kind: str,
        title: str,
        group_label: Optional[str] = None,
        source_reference: Optional[str] = None,
        expression: Optional[str] = None,
        values: Optional[List[Union[int, float, str]]] = None,
        weights: Optional[List[Union[int, float, str]]] = None,
        source_unit_code: Optional[str] = None,
        target_unit_code: Optional[str] = None,
        percentiles: Optional[List[Union[int, float, str]]] = None,
        method_code: Optional[str] = None,
        display_precision: Optional[int] = None,
    ) -> dict:
        """Freeze one computation's inputs, unit pair, method and labeled figures as a citable record.

        The figures are recomputed from the supplied inputs in decimal arithmetic and stored frozen
        under the next CAL-nnnn reference. The case must already have a recorded unit policy: the
        source unit must equal the case's declared capture unit for that quantity and the target
        unit its declared reporting unit, so the workbook prints the case's units. A blank or
        whitespace-only group_label is stored verbatim and flagged.

        Args:
            case_reference: Case identifier issued by the brief; must already have a unit policy.
            calculation_kind: One of EXPRESSION, CONVERSION, STATISTICS.
            title: Short human title, e.g. DUL dwell hours by reason.
            group_label: Grouping label carried verbatim from the query desk; blank is flagged.
            source_reference: Opaque peer citation stored and echoed verbatim, never validated.
            expression: Arithmetic expression for kind EXPRESSION; ignored for other kinds.
            values: Values for kind CONVERSION or STATISTICS, each a number or decimal literal string.
            weights: Weights for weighted_mean in kind STATISTICS; same length as values.
            source_unit_code: Catalog unit of values for CONVERSION and STATISTICS, e.g. MINUTE.
            target_unit_code: Catalog unit to report in, e.g. HOUR.
            percentiles: Percentiles in (0,100] to compute for STATISTICS, e.g. [90].
            method_code: NEAREST_RANK (default) or LINEAR_TYPE7 for STATISTICS.
            display_precision: Decimal places for display_value, 0-12; default 6.

        Returns:
            Dict with calculation: the frozen record including calculation_reference, status ACTIVE,
            policy_revision, exact inputs, value_count and every result row with unit and display
            value. Cite the reference with get_calculation or list_calculations.
        """
        try:
            policy = self._policy(case_reference)
            reference = _next_reference(self.config)
            calculation = self._build_calculation(
                calculation_kind,
                policy.case_reference,
                title,
                group_label,
                source_reference,
                expression,
                values,
                weights,
                source_unit_code,
                target_unit_code,
                percentiles,
                method_code,
                display_precision,
                reference,
            )
            payload = self._calculation_payload(calculation)
            candidate = self.config.model_copy(deep=True)
            self._install(candidate, reference, calculation)
            return {"success": True, "calculation": payload}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def supersede_calculation(
        self,
        supersedes_calculation_reference: str,
        supersession_reason: str,
        case_reference: str,
        title: Optional[str] = None,
        group_label: Optional[str] = None,
        source_reference: Optional[str] = None,
        expression: Optional[str] = None,
        values: Optional[List[Union[int, float, str]]] = None,
        weights: Optional[List[Union[int, float, str]]] = None,
        source_unit_code: Optional[str] = None,
        target_unit_code: Optional[str] = None,
        percentiles: Optional[List[Union[int, float, str]]] = None,
        method_code: Optional[str] = None,
        display_precision: Optional[int] = None,
    ) -> dict:
        """Record a corrected re-run as the next calculation and mark the earlier one superseded.

        The target must be an ACTIVE calculation of the same case; the replacement is recomputed
        from the supplied inputs, and any input omitted here is taken from the record it replaces.
        The unit pair is always re-checked against the case's current policy revision. The earlier
        record keeps its own inputs and figures and stays readable with status SUPERSEDED.

        Args:
            supersedes_calculation_reference: The ACTIVE calculation this re-run replaces, e.g. CAL-0001.
            supersession_reason: Why the figures changed; stored on both records.
            case_reference: Case identifier; must equal the superseded record's case.
            title: Title for the replacement; omit to reuse the superseded title.
            group_label: Grouping label; omit to reuse the superseded label, blank is flagged.
            source_reference: Opaque peer citation for the corrected evidence, echoed verbatim.
            expression: Replacement expression for an EXPRESSION record.
            values: Corrected values; omit to reuse the superseded values.
            weights: Corrected weights; omit to reuse the superseded weights.
            source_unit_code: Corrected source unit code; omit to reuse the superseded one.
            target_unit_code: Corrected target unit code; omit to reuse the superseded one.
            percentiles: Corrected percentiles in (0,100]; omit to reuse the superseded ones.
            method_code: Corrected percentile method; omit to reuse the superseded one.
            display_precision: Corrected display precision 0-12; omit to reuse the superseded one.

        Returns:
            Dict with calculation (the new ACTIVE record) and superseded (the predecessor's
            reference, status SUPERSEDED, replacement reference and reason). Read the old figures
            with get_calculation.
        """
        try:
            if not isinstance(supersedes_calculation_reference, str) or _is_blank(
                supersedes_calculation_reference
            ):
                raise _refuse(
                    "MISSING_SUPERSEDES_REFERENCE",
                    "supersedes_calculation_reference is required.",
                    "supersedes_calculation_reference",
                )
            key = supersedes_calculation_reference.strip()
            previous = self.config.calculations.get(key)
            if previous is None:
                raise _refuse(
                    "CALCULATION_NOT_FOUND",
                    f"No calculation {key!r} exists; use list_calculations to find the reference.",
                    "supersedes_calculation_reference",
                )
            if previous.status != "ACTIVE":
                hint = ""
                if previous.superseded_by_calculation_reference:
                    hint = f" supersede {previous.superseded_by_calculation_reference} instead."
                raise _refuse(
                    "NOT_ACTIVE",
                    f"{key} is {previous.status} and cannot be superseded again;{hint}".strip(),
                    "supersedes_calculation_reference",
                )
            if not isinstance(supersession_reason, str) or _is_blank(supersession_reason):
                raise _refuse(
                    "MISSING_SUPERSESSION_REASON",
                    "supersession_reason is required so both records state why the figures changed.",
                    "supersession_reason",
                )
            policy = self._policy(case_reference)
            if policy.case_reference != previous.case_reference:
                raise _refuse(
                    "CASE_MISMATCH",
                    f"{key} belongs to case {previous.case_reference}; a re-run must cite that case. "
                    "A mis-keyed case is corrected by void_calculation and save_calculation.",
                    "case_reference",
                )
            kind = previous.calculation_kind
            reference = _next_reference(self.config)
            reason = supersession_reason.strip()
            merged_title = previous.title if title is None else title
            merged_label = previous.group_label if group_label is None else group_label
            merged_source_ref = previous.source_reference if source_reference is None else source_reference
            merged_expression = previous.expression if expression is None else expression
            merged_values = list(previous.values) if values is None and previous.values is not None else values
            merged_weights = list(previous.weights) if weights is None and previous.weights is not None else weights
            merged_source_unit = previous.source_unit_code if source_unit_code is None else source_unit_code
            merged_target_unit = previous.target_unit_code if target_unit_code is None else target_unit_code
            if percentiles is None:
                merged_percentiles = (
                    list(previous.percentiles_requested) if previous.percentiles_requested else None
                )
            else:
                merged_percentiles = percentiles
            merged_method = previous.method_code if method_code is None else method_code
            merged_precision = previous.display_precision if display_precision is None else display_precision
            calculation = self._build_calculation(
                kind,
                policy.case_reference,
                merged_title,
                merged_label,
                merged_source_ref,
                merged_expression,
                merged_values,
                merged_weights,
                merged_source_unit,
                merged_target_unit,
                merged_percentiles,
                merged_method,
                merged_precision,
                reference,
                supersedes=key,
                supersession_reason=reason,
            )
            payload = self._calculation_payload(calculation)
            retired_payload = {
                "calculation_reference": key,
                "status": "SUPERSEDED",
                "superseded_by_calculation_reference": reference,
                "supersession_reason": reason,
            }
            candidate = self.config.model_copy(deep=True)
            retired = candidate.calculations[key].model_copy(deep=True)
            retired.status = "SUPERSEDED"
            retired.superseded_by_calculation_reference = reference
            retired.supersession_reason = reason
            candidate.calculations[key] = retired
            self._install(candidate, reference, calculation)
            return {
                "success": True,
                "calculation": payload,
                "superseded": retired_payload,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def void_calculation(self, calculation_reference: str, void_reason: str) -> dict:
        """Retire one ACTIVE calculation with a stated reason and no replacement.

        The record keeps all inputs, figures and timestamps and stays readable, but it is no longer
        citable. Nothing is deleted and no reference is reused, so a correct calculation saved
        afterwards takes the next number.

        Args:
            calculation_reference: The ACTIVE calculation to retire, e.g. CAL-0003.
            void_reason: Why the record is unusable, e.g. saved under the wrong case reference.

        Returns:
            Dict with calculation: the full record now carrying status VOIDED and void_reason.
        """
        try:
            if not isinstance(calculation_reference, str) or _is_blank(calculation_reference):
                raise _refuse(
                    "MISSING_CALCULATION_REFERENCE",
                    "calculation_reference is required.",
                    "calculation_reference",
                )
            key = calculation_reference.strip()
            calculation = self.config.calculations.get(key)
            if calculation is None:
                raise _refuse(
                    "CALCULATION_NOT_FOUND",
                    f"No calculation {key!r} exists; use list_calculations to find the reference.",
                    "calculation_reference",
                )
            if calculation.status != "ACTIVE":
                raise _refuse(
                    "NOT_ACTIVE",
                    f"{key} is {calculation.status} and cannot be voided; only an ACTIVE calculation "
                    "can be retired this way.",
                    "calculation_reference",
                )
            if not isinstance(void_reason, str) or _is_blank(void_reason):
                raise _refuse(
                    "MISSING_VOID_REASON",
                    "void_reason is required so the retired record explains why it is unusable.",
                    "void_reason",
                )
            candidate = self.config.model_copy(deep=True)
            retired = candidate.calculations[key].model_copy(deep=True)
            retired.status = "VOIDED"
            retired.void_reason = void_reason.strip()
            candidate.calculations[key] = retired
            MainModel(**candidate.model_dump())
            self.config = candidate
            return {"success": True, "calculation": self._calculation_payload(retired)}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_calculation(self, calculation_reference: str) -> dict:
        """Read one calculation in full, including superseded and voided records.

        Args:
            calculation_reference: Calculation to read, e.g. CAL-0001.

        Returns:
            Dict with calculation: every frozen input, the unit pair, policy_revision, method,
            every result row with unit_code, unit_symbol, full-precision value and display_value,
            the blank-label flag, supersession or void links and the audit timestamps. Read-only.
        """
        try:
            if not isinstance(calculation_reference, str) or _is_blank(calculation_reference):
                raise _refuse(
                    "MISSING_CALCULATION_REFERENCE",
                    "calculation_reference is required.",
                    "calculation_reference",
                )
            key = calculation_reference.strip()
            calculation = self.config.calculations.get(key)
            if calculation is None:
                raise _refuse(
                    "CALCULATION_NOT_FOUND",
                    f"No calculation {key!r} exists; use list_calculations to find the reference.",
                    "calculation_reference",
                )
            return {"success": True, "calculation": self._calculation_payload(calculation)}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_calculations(
        self,
        case_reference: str,
        calculation_kind: Optional[str] = None,
        status: Optional[str] = None,
        group_label: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List the calculation references saved for one case, newest first.

        Filters are exact matches and optional. Rows carry the summary fields only; use
        get_calculation for a record's frozen figures.

        Args:
            case_reference: Case whose calculations to list, e.g. HF-Q2-2026-XD.
            calculation_kind: Optional filter, one of EXPRESSION, CONVERSION, STATISTICS.
            status: Optional filter, one of ACTIVE, SUPERSEDED, VOIDED.
            group_label: Optional exact group label filter; an empty string selects the blank group.
            limit: Maximum rows to return, 1-100; default 20.
            offset: Rows to skip for pagination; default 0.

        Returns:
            Dict with calculations (reference, kind, title, group_label and blank flag, status, unit
            pair, value_count, method_code, supersession links, created_at, local_time), plus total,
            limit and offset. Read-only.
        """
        try:
            if not isinstance(case_reference, str) or _is_blank(case_reference):
                raise _refuse(
                    "MISSING_CASE_REFERENCE",
                    "case_reference is required to list calculations.",
                    "case_reference",
                )
            key = case_reference.strip()
            if calculation_kind is not None:
                if (
                    not isinstance(calculation_kind, str)
                    or calculation_kind.strip() not in ("EXPRESSION", "CONVERSION", "STATISTICS")
                ):
                    raise _refuse(
                        "INVALID_CALCULATION_KIND",
                        "calculation_kind must be one of EXPRESSION, CONVERSION, STATISTICS.",
                        "calculation_kind",
                    )
            if status is not None:
                if not isinstance(status, str) or status.strip() not in ("ACTIVE", "SUPERSEDED", "VOIDED"):
                    raise _refuse(
                        "INVALID_STATUS",
                        "status must be one of ACTIVE, SUPERSEDED, VOIDED.",
                        "status",
                    )
            if group_label is not None and not isinstance(group_label, str):
                raise _refuse("INVALID_GROUP_LABEL", "group_label must be a string.", "group_label")
            if limit is None:
                size = 20
            else:
                if isinstance(limit, bool) or not isinstance(limit, int):
                    raise _refuse("INVALID_LIMIT", "limit must be an integer between 1 and 100.", "limit")
                if limit < 1 or limit > 100:
                    raise _refuse("INVALID_LIMIT", "limit must be between 1 and 100.", "limit")
                size = limit
            if offset is None:
                start = 0
            else:
                if isinstance(offset, bool) or not isinstance(offset, int):
                    raise _refuse("INVALID_OFFSET", "offset must be an integer of 0 or more.", "offset")
                if offset < 0:
                    raise _refuse("INVALID_OFFSET", "offset must be 0 or more.", "offset")
                start = offset
            rows = [c for c in self.config.calculations.values() if c.case_reference == key]
            if calculation_kind is not None:
                rows = [c for c in rows if c.calculation_kind == calculation_kind.strip()]
            if status is not None:
                rows = [c for c in rows if c.status == status.strip()]
            if group_label is not None:
                if _is_blank(group_label):
                    rows = [c for c in rows if c.group_label_blank]
                else:
                    rows = [c for c in rows if (c.group_label or "") == group_label]
            rows.sort(key=lambda c: (c.created_at, c.calculation_reference), reverse=True)
            window = rows[start : start + size]
            return {
                "success": True,
                "calculations": [
                    {
                        "calculation_reference": c.calculation_reference,
                        "calculation_kind": c.calculation_kind,
                        "title": c.title,
                        "group_label": c.group_label,
                        "group_label_blank": c.group_label_blank,
                        "status": c.status,
                        "source_unit_code": c.source_unit_code,
                        "target_unit_code": c.target_unit_code,
                        "value_count": c.value_count,
                        "method_code": c.method_code,
                        "supersedes_calculation_reference": c.supersedes_calculation_reference,
                        "superseded_by_calculation_reference": c.superseded_by_calculation_reference,
                        "created_at": c.created_at,
                        "local_time": c.local_time,
                    }
                    for c in window
                ],
                "total": len(rows),
                "limit": size,
                "offset": start,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    def _evaluate(self, expression: str) -> tuple:
        """Evaluate an arithmetic expression; return (Decimal value, operand_count, normalized)."""
        if not isinstance(expression, str) or expression.strip() == "":
            raise _refuse(
                "INVALID_EXPRESSION",
                "expression is empty; supply arithmetic over decimal literals.",
                "expression",
            )
        try:
            tokens, operand_count = _tokenize(expression)
            value = _Parser(tokens, expression).parse()
        except _Refusal:
            raise
        except ArithmeticError as exc:
            raise _refuse(
                "NON_FINITE_RESULT",
                f"The expression cannot be evaluated to a finite figure at 28 significant digits: "
                f"{exc}.",
                "expression",
            )
        _check_finite(value, "expression")
        normalized = " ".join(expression.split())
        return value, operand_count, normalized

    @tool
    def evaluate_expression(self, expression: str, display_precision: Optional[int] = None) -> dict:
        """Evaluate an arithmetic expression over decimal literals in decimal arithmetic.

        Supports decimal literals, + - * /, parentheses, unary sign and ** for exponentiation,
        evaluated at 28 significant digits. No unit conversion happens here: the result unit is
        DIMENSIONLESS and must be converted with convert_values.

        Args:
            expression: Arithmetic over decimal literals, e.g. "3000 / 60 + 10" or "-(2 + 3) ** 2".
            display_precision: Decimal places for display_value, 0-12; default 6.

        Returns:
            Dict with expression, parsed_expression, full-precision value as a decimal string,
            display_value, unit_code DIMENSIONLESS, unit_symbol 1, operand_count and
            display_precision. Read-only; nothing is written.
        """
        try:
            precision = _check_precision(display_precision)
            value, operand_count, normalized = self._evaluate(expression)
            return {
                "success": True,
                "expression": expression,
                "parsed_expression": normalized,
                "value": _dec_str(value),
                "display_value": _round_display(value, precision),
                "unit_code": EXPRESSION_UNIT["unit_code"],
                "unit_symbol": EXPRESSION_UNIT["symbol"],
                "operand_count": operand_count,
                "display_precision": precision,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # -- unit conversion ----------------------------------------------------

    def _convert_one(
        self,
        source: UnitDefinition,
        target: UnitDefinition,
        value: Decimal,
    ) -> Decimal:
        return _scale(value, source, target)

    @tool
    def convert_values(
        self,
        values: List[Union[int, float, str]],
        source_unit_code: str,
        target_unit_code: str,
        case_reference: Optional[str] = None,
        display_precision: Optional[int] = None,
    ) -> dict:
        """Convert one or more values between documented units using the exact catalog factors.

        Each value becomes value * to_base_factor(source) / to_base_factor(target) in decimal
        arithmetic, so 3000 MINUTE gives exactly 50 HOUR. When case_reference is supplied the
        source unit is checked against that case's recorded policy and a contradiction is refused.
        Use save_calculation to freeze a citable conversion.

        Args:
            values: Values to convert, one or more; each a JSON number or exact decimal literal string.
            source_unit_code: Catalog code the values are expressed in, e.g. MINUTE.
            target_unit_code: Catalog code to report in; must share the source's dimension, e.g. HOUR.
            case_reference: Optional case identifier whose recorded unit policy must agree.
            display_precision: Decimal places for display_value, 0-12; default 6.

        Returns:
            Dict with source and target unit codes and symbols, the exact factor as numerator and
            denominator decimal strings, factor_display, count and one result row per value with
            index, source_value, full-precision converted_value, display_value and the target unit.
        """
        try:
            precision = _check_precision(display_precision)
            source = self._u(source_unit_code, "source_unit_code")
            target = self._u(target_unit_code, "target_unit_code")
            if not isinstance(values, list) or not values:
                raise _refuse(
                    "EMPTY_VALUES",
                    "values must be a non-empty array of numbers or decimal literal strings.",
                    "values",
                )
            parsed = [_parse_decimal(raw, "values", i) for i, raw in enumerate(values)]
            factor = _conversion_factor(source, target)
            if case_reference is not None:
                policy = self._policy(case_reference)
                capture, _reporting = self._policy_units(policy, source.quantity)
                if source.unit_code != capture:
                    raise _refuse(
                        "SOURCE_UNIT_MISMATCH",
                        f"Case {policy.case_reference} declares its {source.quantity} figures captured "
                        f"in {capture}; {source.unit_code} contradicts the brief and is refused rather "
                        "than silently fixed.",
                        "source_unit_code",
                    )
            rows = []
            for index, value in enumerate(parsed):
                converted = self._convert_one(source, target, value)
                if not converted.is_finite():
                    raise _refuse(
                        "NON_FINITE_RESULT",
                        f"values[{index}] converts to a non-finite figure.",
                        "values",
                    )
                rows.append(
                    {
                        "index": index,
                        "source_value": _dec_str(value),
                        "converted_value": _dec_str(converted),
                        "display_value": _round_display(converted, precision),
                        "unit_code": target.unit_code,
                        "unit_symbol": target.symbol,
                    }
                )
            return {
                "success": True,
                "source_unit_code": source.unit_code,
                "source_unit_symbol": source.symbol,
                "target_unit_code": target.unit_code,
                "target_unit_symbol": target.symbol,
                "factor": {
                    "numerator": source.to_base_factor,
                    "denominator": target.to_base_factor,
                },
                "factor_display": _round_display(factor, precision),
                "count": len(rows),
                "display_precision": precision,
                "results": rows,
            }
        except _Refusal as refusal:
            return refusal.envelope()


# ---------------------------------------------------------------------------
# Authoring hook (Seed / Advance domain invariants)
# ---------------------------------------------------------------------------

_UNIT_OR_LABEL = set(UNIT_CATALOG) | {COUNT_UNIT["unit_code"], EXPRESSION_UNIT["unit_code"]}
_FROZEN_FIELDS = (
    "calculation_kind",
    "title",
    "group_label",
    "group_label_blank",
    "source_reference",
    "policy_revision",
    "display_precision",
    "expression",
    "values",
    "weights",
    "source_unit_code",
    "target_unit_code",
    "value_count",
    "used_count",
    "method_code",
    "percentiles_requested",
    "results",
    "created_at",
    "local_time",
)


def _check_policy_units(where: str, capture: str, reporting: str, weight: str, distance: str) -> None:
    for code, field, quantity in (
        (capture, "dwell_capture_unit", "time"),
        (reporting, "dwell_reporting_unit", "time"),
        (weight, "weight_unit", "mass"),
        (distance, "distance_unit", "length"),
    ):
        definition = UNIT_CATALOG.get(code)
        if definition is None:
            raise ValueError(
                f"{where}: {field} {code!r} is not a catalog unit; accepted values are "
                f"{sorted(UNIT_CATALOG)}."
            )
        if definition["quantity"] != quantity:
            raise ValueError(
                f"{where}: {field} {code!r} is a {definition['quantity']} unit; it must be a "
                f"{quantity} unit."
            )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate CalcDesk domain invariants for an authored Seed or Advance state."""
    try:
        previous = MainModel(**before)
        current = MainModel(**after)
    except Exception as exc:  # noqa: BLE001 - surface as a plain authoring error
        raise ValueError(f"state does not load as a CalcDesk database: {exc}") from exc

    for key, policy in current.case_unit_policies.items():
        where = f"case_unit_policies[{key!r}]"
        if policy.case_reference != key:
            raise ValueError(
                f"{where}: case_reference {policy.case_reference!r} must equal its collection key {key!r}."
            )
        _check_policy_units(
            where,
            policy.dwell_capture_unit,
            policy.dwell_reporting_unit,
            policy.weight_unit,
            policy.distance_unit,
        )
        if policy.revision < 1:
            raise ValueError(f"{where}: revision must be 1 or more, got {policy.revision}.")
        if len(policy.history) != policy.revision - 1:
            raise ValueError(
                f"{where}: history must hold exactly revision-1 = {policy.revision - 1} prior "
                f"commitments, got {len(policy.history)}."
            )
        if policy.revision > 1 and not (policy.correction_reason or "").strip():
            raise ValueError(
                f"{where}: revision {policy.revision} requires a non-blank correction_reason."
            )
        for entry in policy.history:
            _check_policy_units(
                f"{where}.history[revision {entry.revision}]",
                entry.dwell_capture_unit,
                entry.dwell_reporting_unit,
                entry.weight_unit,
                entry.distance_unit,
            )
        old = previous.case_unit_policies.get(key)
        if old is not None:
            if policy.recorded_at != old.recorded_at:
                raise ValueError(
                    f"{where}: recorded_at is the first recording and must stay {old.recorded_at!r}, "
                    f"got {policy.recorded_at!r}."
                )
            if policy.revision < old.revision:
                raise ValueError(
                    f"{where}: revision cannot go backwards from {old.revision} to {policy.revision}; "
                    "a corrected commitment is a new revision."
                )
            if policy.revision > old.revision and policy.history:
                newest = policy.history[0]
                if (
                    newest.revision != old.revision
                    or newest.dwell_capture_unit != old.dwell_capture_unit
                    or newest.dwell_reporting_unit != old.dwell_reporting_unit
                    or newest.weight_unit != old.weight_unit
                    or newest.distance_unit != old.distance_unit
                ):
                    raise ValueError(
                        f"{where}: history[0] must be the prior revision {old.revision} with "
                        f"units {old.dwell_capture_unit}/{old.dwell_reporting_unit}/"
                        f"{old.weight_unit}/{old.distance_unit}."
                    )

    for key, calculation in current.calculations.items():
        where = f"calculations[{key!r}]"
        if calculation.calculation_reference != key:
            raise ValueError(
                f"{where}: calculation_reference {calculation.calculation_reference!r} must equal "
                f"its collection key {key!r}."
            )
        if calculation.status not in ("ACTIVE", "SUPERSEDED", "VOIDED"):
            raise ValueError(
                f"{where}: status {calculation.status!r} must be ACTIVE, SUPERSEDED or VOIDED."
            )
        if calculation.case_reference not in current.case_unit_policies:
            raise ValueError(
                f"{where}: case_reference {calculation.case_reference!r} has no case unit policy; "
                "add that policy row or correct the case_reference."
            )
        for code, field in (
            (calculation.source_unit_code, "source_unit_code"),
            (calculation.target_unit_code, "target_unit_code"),
        ):
            if code is not None and code not in UNIT_CATALOG:
                raise ValueError(
                    f"{where}: {field} {code!r} is not a catalog unit; accepted values are "
                    f"{sorted(UNIT_CATALOG)}."
                )
        if (
            calculation.source_unit_code in UNIT_CATALOG
            and calculation.target_unit_code in UNIT_CATALOG
            and UNIT_CATALOG[calculation.source_unit_code]["quantity"]
            != UNIT_CATALOG[calculation.target_unit_code]["quantity"]
        ):
            raise ValueError(
                f"{where}: {calculation.source_unit_code} and {calculation.target_unit_code} are "
                "different quantities and cannot be the frozen unit pair."
            )
        if not calculation.results:
            raise ValueError(f"{where}: results must hold at least one labeled figure.")
        for index, row in enumerate(calculation.results):
            if row.unit_code not in _UNIT_OR_LABEL:
                raise ValueError(
                    f"{where}.results[{index}]: unit_code {row.unit_code!r} is not a catalog unit "
                    f"or the COUNT/DIMENSIONLESS label; accepted values are {sorted(_UNIT_OR_LABEL)}."
                )
        if calculation.superseded_by_calculation_reference is not None:
            successor = current.calculations.get(calculation.superseded_by_calculation_reference)
            if successor is None:
                raise ValueError(
                    f"{where}: superseded_by_calculation_reference "
                    f"{calculation.superseded_by_calculation_reference!r} names no calculation."
                )
            if successor.supersedes_calculation_reference != key:
                raise ValueError(
                    f"{where}: {successor.calculation_reference} must record "
                    f"supersedes_calculation_reference {key!r}."
                )
        if calculation.supersedes_calculation_reference is not None:
            if calculation.supersedes_calculation_reference not in current.calculations:
                raise ValueError(
                    f"{where}: supersedes_calculation_reference "
                    f"{calculation.supersedes_calculation_reference!r} names no calculation."
                )
        old = previous.calculations.get(key)
        if old is not None:
            for field in _FROZEN_FIELDS:
                if getattr(old, field) != getattr(calculation, field):
                    raise ValueError(
                        f"{where}: {field} is frozen once saved; the stored value was "
                        f"{getattr(old, field)!r} and would become {getattr(calculation, field)!r}. "
                        "Record a replacement with supersede_calculation instead."
                    )
            if old.status != "ACTIVE" and calculation.status != old.status:
                raise ValueError(
                    f"{where}: status {old.status} is terminal and cannot become "
                    f"{calculation.status!r}."
                )


TOOL_CLASS = CalcDesk
