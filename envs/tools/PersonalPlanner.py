"""
Personal Planner — a faithful reproduction of Airtable's Web API v0.

The environment owns a single pre-seeded base "Fall 2025 Plan" with five tables
(Plan Journal, Tuition & Tools, Fall Timeline, Mower Flip, Flip Line Items).
The agent discovers ids through metadata/list endpoints, reads with filters,
sorts and pagination, and writes records with typecast semantics. Formula and
rollup cells recompute automatically after every accepted write.
"""

import datetime
import decimal
import functools
import re
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Cell-value typing (Airtable cells are scalars, lists, or link objects).
# ---------------------------------------------------------------------------

CellScalar = Union[str, int, float, bool, None]
LinkDict = Dict[str, CellScalar]
CellValue = Union[
    str,
    int,
    float,
    bool,
    List[Union[CellScalar, LinkDict]],
    Dict[str, Union[CellScalar, LinkDict, List[Union[CellScalar, LinkDict]]]],
    None,
]

# ---------------------------------------------------------------------------
# Deterministic id helpers (base62-encoded counters, never hash()/random).
# ---------------------------------------------------------------------------

_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


def _encode(n: int, width: int = 14) -> str:
    if n == 0:
        s = "0"
    else:
        chars = []
        x = n
        while x:
            x, r = divmod(x, 62)
            chars.append(_ALPHABET[r])
        s = "".join(reversed(chars))
    return s.rjust(width, "0")


def _decode(s: str) -> int:
    # Left-padding uses the '0' digit, which sits at index 52 in the alphabet.
    # Strip it before decoding so padded ids/offsets round-trip to their true
    # numeric value instead of 52 * 62^k + ... .
    s = s.lstrip("0") or "0"
    n = 0
    for ch in s:
        n = n * 62 + _ALPHABET.index(ch)
    return n


def _parse_date(s):
    if not isinstance(s, str):
        return None
    try:
        return datetime.date.fromisoformat(s[:10])
    except ValueError:
        return None


def _round_half_away(n: float, d: int):
    if d == 0:
        return int(
            decimal.Decimal(str(n)).quantize(
                decimal.Decimal("1"), rounding=decimal.ROUND_HALF_UP
            )
        )
    quant = decimal.Decimal("1." + "0" * d)
    return float(
        decimal.Decimal(str(n)).quantize(quant, rounding=decimal.ROUND_HALF_UP)
    )


def _truthy_value(val) -> bool:
    """Airtable truthiness for formula / filter results."""
    if val is None:
        return False
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        return val != ""
    if isinstance(val, list):
        return len(val) > 0
    return True


def _cell_is_empty(val) -> bool:
    """Empty cells are omitted from API responses (None, '', [], false)."""
    if val is None:
        return True
    if isinstance(val, bool):
        return val is False
    if isinstance(val, str):
        return val == ""
    if isinstance(val, list):
        return len(val) == 0
    if isinstance(val, dict):
        return len(val) == 0
    return False


_MONTH_ABBR = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]


def _format_date_str(s: str) -> str:
    if not isinstance(s, str):
        return str(s)
    parts = s.split("-")
    if len(parts) == 3:
        try:
            y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
            if 1 <= m <= 12:
                return "{} {}, {}".format(_MONTH_ABBR[m - 1], d, y)
        except ValueError:
            pass
    return s


# ---------------------------------------------------------------------------
# Minimal Airtable formula engine (tokenizer -> AST -> lazy evaluator).
# ---------------------------------------------------------------------------

class _ParseError(Exception):
    pass


class _EvalError(Exception):
    pass


class _Node:
    pass


class _ValueNode(_Node):
    def __init__(self, value):
        self.value = value


class _FieldNode(_Node):
    def __init__(self, name):
        self.name = name


class _NegNode(_Node):
    def __init__(self, node):
        self.node = node


class _OpNode(_Node):
    def __init__(self, op, left, right):
        self.op = op
        self.left = left
        self.right = right


class _CallNode(_Node):
    def __init__(self, name, args):
        self.name = name
        self.args = args


_TOKEN_RE = re.compile(
    r"(?:\{[^{}]*\}|'[^']*'|\"[^\"]*\"|\d+\.\d+|\d+"
    r"|[A-Za-z_][A-Za-z0-9_]*|<=|>=|!=|<>|=|>|<|&|\+|-|\*|/|\(|\)|,)"
)


class _FormulaEvaluator:
    """Parses and evaluates an Airtable formula against one record."""

    def __init__(self, formula: str, record, today):
        self.record = record
        self.today = today
        self.tokens = self._tokenize(formula)
        self.pos = 0

    def _tokenize(self, text):
        tokens = []
        pos = 0
        n = len(text)
        while pos < n:
            ch = text[pos]
            if ch.isspace():
                pos += 1
                continue
            m = _TOKEN_RE.match(text, pos)
            if not m:
                raise _ParseError("Unexpected character at position %d" % pos)
            token = m.group(0)
            pos = m.end()
            if token.startswith("{"):
                tokens.append(("field", token[1:-1]))
            elif token.startswith("'") or token.startswith('"'):
                tokens.append(("str", token[1:-1].replace("''", "'")))
            elif token[0].isdigit():
                if "." in token:
                    tokens.append(("num", float(token)))
                else:
                    tokens.append(("num", int(token)))
            elif token[0].isalpha() or token[0] == "_":
                tokens.append(("id", token))
            else:
                tokens.append(("op", token))
        return tokens

    def _peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def _next(self):
        tok = self._peek()
        self.pos += 1
        return tok

    def _is_call(self):
        tok = self._peek()
        return tok is not None and tok[0] == "op" and tok[1] == "("

    def evaluate(self):
        node = self._parse_comparison()
        if self.pos < len(self.tokens):
            raise _ParseError("Unexpected trailing token")
        return self._eval(node)

    def _parse_comparison(self):
        left = self._parse_additive()
        while True:
            tok = self._peek()
            if tok and tok[0] == "op" and tok[1] in ("=", "!=", "<>", ">", "<", ">=", "<="):
                self._next()
                right = self._parse_additive()
                left = _OpNode(tok[1], left, right)
            else:
                break
        return left

    def _parse_additive(self):
        left = self._parse_multiplicative()
        while True:
            tok = self._peek()
            if tok and tok[0] == "op" and tok[1] in ("+", "-", "&"):
                self._next()
                right = self._parse_multiplicative()
                left = _OpNode(tok[1], left, right)
            else:
                break
        return left

    def _parse_multiplicative(self):
        left = self._parse_unary()
        while True:
            tok = self._peek()
            if tok and tok[0] == "op" and tok[1] in ("*", "/"):
                self._next()
                right = self._parse_unary()
                left = _OpNode(tok[1], left, right)
            else:
                break
        return left

    def _parse_unary(self):
        tok = self._peek()
        if tok and tok[0] == "op" and tok[1] == "-":
            self._next()
            return _NegNode(self._parse_unary())
        return self._parse_primary()

    def _parse_primary(self):
        tok = self._next()
        if tok is None:
            raise _ParseError("Unexpected end of formula")
        kind, val = tok
        if kind == "num":
            return _ValueNode(val)
        if kind == "str":
            return _ValueNode(val)
        if kind == "field":
            return _FieldNode(val)
        if kind == "id":
            if self._is_call():
                self._next()  # consume "("
                args = []
                if self._peek() and self._peek()[0] == "op" and self._peek()[1] == ")":
                    self._next()
                else:
                    while True:
                        args.append(self._parse_comparison())
                        nxt = self._next()
                        if nxt is None:
                            raise _ParseError("Expected ')'")
                        if nxt[0] == "op" and nxt[1] == ")":
                            break
                        if not (nxt[0] == "op" and nxt[1] == ","):
                            raise _ParseError("Expected ',' or ')'")
                return _CallNode(val, args)
            up = val.upper()
            if up == "TRUE":
                return _ValueNode(True)
            if up == "FALSE":
                return _ValueNode(False)
            if up == "BLANK":
                return _ValueNode(None)
            if up == "TODAY":
                return _CallNode("TODAY", [])
            raise _ParseError("Unknown identifier: " + val)
        if kind == "op" and val == "(":
            node = self._parse_comparison()
            nxt = self._next()
            if not (nxt and nxt[0] == "op" and nxt[1] == ")"):
                raise _ParseError("Expected ')'")
            return node
        raise _ParseError("Unexpected token: " + str(val))

    def _eval(self, node):
        if isinstance(node, _ValueNode):
            return node.value
        if isinstance(node, _FieldNode):
            if self.record is None:
                return None
            return self.record.fields.get(node.name)
        if isinstance(node, _NegNode):
            return -self._num(self._eval(node.node))
        if isinstance(node, _OpNode):
            return self._eval_op(node)
        if isinstance(node, _CallNode):
            return self._eval_call(node)
        raise _EvalError("Unknown node")

    def _eval_op(self, node):
        op = node.op
        left = self._eval(node.left)
        right = self._eval(node.right)
        if op == "=":
            return left == right
        if op in ("!=", "<>"):
            return left != right
        if op == ">":
            return self._cmp(left, right) > 0
        if op == "<":
            return self._cmp(left, right) < 0
        if op == ">=":
            return self._cmp(left, right) >= 0
        if op == "<=":
            return self._cmp(left, right) <= 0
        if op == "+":
            return self._num(left) + self._num(right)
        if op == "-":
            return self._num(left) - self._num(right)
        if op == "*":
            return self._num(left) * self._num(right)
        if op == "/":
            denom = self._num(right)
            if denom == 0:
                raise _EvalError("Division by zero")
            return self._num(left) / denom
        if op == "&":
            ls = "" if left is None else str(left)
            rs = "" if right is None else str(right)
            return ls + rs
        raise _EvalError("Unknown operator: " + op)

    def _eval_call(self, node):
        name = node.name.upper()
        if name == "IF":
            if len(node.args) < 2:
                raise _EvalError("IF requires at least two arguments")
            if self._truthy(self._eval(node.args[0])):
                return self._eval(node.args[1])
            return self._eval(node.args[2]) if len(node.args) > 2 else None
        vals = [self._eval(a) for a in node.args]
        if name == "AND":
            return all(self._truthy(v) for v in vals)
        if name == "OR":
            return any(self._truthy(v) for v in vals)
        if name == "NOT":
            return not self._truthy(vals[0])
        if name == "BLANK":
            return None
        if name == "TRUE":
            return True
        if name == "FALSE":
            return False
        if name == "ROUND":
            n = self._num(vals[0])
            d = int(self._num(vals[1])) if len(vals) > 1 else 0
            return _round_half_away(n, d)
        if name == "ABS":
            return abs(self._num(vals[0]))
        if name == "SUM":
            v = vals[0]
            if isinstance(v, list):
                return sum(
                    x for x in v
                    if isinstance(x, (int, float)) and not isinstance(x, bool)
                )
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return v
            return 0
        if name == "DATETIME_DIFF":
            d1 = self._to_date(vals[0])
            d2 = self._to_date(vals[1])
            unit = vals[2].lower() if len(vals) > 2 and isinstance(vals[2], str) else "days"
            delta = d1 - d2
            if unit == "days":
                return delta.days
            if unit == "weeks":
                return delta.days / 7
            if unit == "hours":
                return delta.total_seconds() / 3600
            if unit == "minutes":
                return delta.total_seconds() / 60
            if unit == "seconds":
                return delta.total_seconds()
            if unit == "months":
                return (d1.year - d2.year) * 12 + (d1.month - d2.month)
            raise _EvalError("Unsupported DATETIME_DIFF unit: " + unit)
        if name == "TODAY":
            return self.today
        if name == "IS_BEFORE":
            return self._to_date(vals[0]) < self._to_date(vals[1])
        if name == "IS_AFTER":
            return self._to_date(vals[0]) > self._to_date(vals[1])
        if name == "IS_SAME":
            return self._to_date(vals[0]) == self._to_date(vals[1])
        if name == "CONCATENATE":
            return "".join("" if v is None else str(v) for v in vals)
        if name == "MAX":
            return max(self._num(v) for v in vals)
        if name == "MIN":
            return min(self._num(v) for v in vals)
        if name == "LEN":
            return len("" if vals[0] is None else str(vals[0]))
        if name == "IFERROR":
            try:
                return vals[0]
            except Exception:
                return vals[1] if len(vals) > 1 else None
        raise _EvalError("Unsupported function: " + name)

    def _num(self, v):
        if isinstance(v, bool):
            return 1 if v else 0
        if isinstance(v, (int, float)):
            return v
        if isinstance(v, str):
            try:
                return float(v)
            except ValueError:
                raise _EvalError("Expected a number")
        raise _EvalError("Expected a number")

    def _to_date(self, v):
        if isinstance(v, datetime.date):
            return v
        if isinstance(v, str):
            try:
                return datetime.date.fromisoformat(v[:10])
            except ValueError:
                raise _EvalError("Expected a date")
        raise _EvalError("Expected a date")

    def _cmp(self, a, b):
        """Compare two values, falling back to date comparison for date-like inputs."""
        try:
            if a == b:
                return 0
            return -1 if a < b else 1
        except TypeError:
            pass
        try:
            da = a if isinstance(a, datetime.date) else self._to_date(a)
            db = b if isinstance(b, datetime.date) else self._to_date(b)
            if da == db:
                return 0
            return -1 if da < db else 1
        except Exception:
            return 0

    def _gt(self, a, b):
        return self._cmp(a, b) > 0

    def _lt(self, a, b):
        return self._cmp(a, b) < 0

    def _truthy(self, v):
        return _truthy_value(v)


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2 models).
# ---------------------------------------------------------------------------

class View(BaseModel):
    """Read-only saved view of a table."""
    id: str = Field(..., pattern=r"^viw[a-zA-Z0-9]+$", description="View identifier with viw prefix")
    name: str = Field(..., description="View display name, e.g. Grid view")
    type: str = Field(..., description="View type enum, e.g. grid")


class FieldSchema(BaseModel):
    """A typed column of a table."""
    id: str = Field(..., pattern=r"^fld[a-zA-Z0-9]+$", description="Field identifier with fld prefix")
    name: str = Field(..., description="Column name; the key used in record fields objects")
    description: Optional[str] = Field(default=None, description="Field description or null")
    type: str = Field(..., description="Airtable field type enum")
    options: Optional[Dict[str, CellValue]] = Field(default=None, description="Type-specific configuration")


class Record(BaseModel):
    """A row in a table."""
    id: str = Field(..., pattern=r"^rec[a-zA-Z0-9]+$", description="Record identifier with rec prefix")
    createdTime: str = Field(..., description="ISO 8601 creation timestamp")
    fields: Dict[str, CellValue] = Field(default={}, description="Field-name to cell-value map")


class Table(BaseModel):
    """A spreadsheet container of typed fields and records."""
    id: str = Field(..., pattern=r"^tbl[a-zA-Z0-9]+$", description="Table identifier with tbl prefix")
    name: str = Field(..., description="Display name; accepted as table_id_or_name by record tools")
    description: Optional[str] = Field(default=None, description="Table description or null")
    primaryFieldId: str = Field(..., pattern=r"^fld[a-zA-Z0-9]+$", description="ID of the primary field")
    fields: List[FieldSchema] = Field(default=[], description="Field schema objects")
    views: List[View] = Field(default=[], description="Read-only view metadata")
    records: List[Record] = Field(default=[], description="Rows of the table")


class Base(BaseModel):
    """The single authenticated Airtable base holding all planning data."""
    id: str = Field(..., pattern=r"^app[a-zA-Z0-9]+$", description="Base identifier with app prefix")
    name: str = Field(..., description="Display name of the base")
    permissionLevel: str = Field(default="create", description="Authenticated user's permission on the base")
    tables: List[Table] = Field(default=[], description="Tables in the base")


class PersonalPlannerState(BaseModel):
    """Top-level model holding the complete environment state."""
    current_time: str = Field(
        default="2025-04-20T09:30:00.000Z",
        description="Current time as an ISO-8601 string; used as createdTime for new records and TODAY() in formulas",
    )
    bases: List[Base] = Field(default=[], description="Bases owned by the authenticated user")


# ---------------------------------------------------------------------------
# Seed data construction.
# ---------------------------------------------------------------------------

class _SeedContext:
    def __init__(self):
        self._table = 0
        self._field = 0
        self._view = 0
        self._record = 0
        self._choice = 0

    def table_id(self):
        self._table += 1
        return "tbl" + _encode(self._table)

    def field_id(self):
        self._field += 1
        return "fld" + _encode(self._field)

    def view_id(self):
        self._view += 1
        return "viw" + _encode(self._view)

    def record_id(self):
        self._record += 1
        return "rec" + _encode(self._record)

    def choice_id(self):
        self._choice += 1
        return "sel" + _encode(self._choice)


def _build_seed_base() -> Base:
    ctx = _SeedContext()

    def date_opts():
        return {
            "dateFormat": {"name": "ISO"},
            "shouldRecordTime": False,
            "timeFormat": {"name": "default"},
            "timeZone": "UTC",
        }

    def select_opts(names):
        return {"choices": [{"id": ctx.choice_id(), "name": n} for n in names]}

    def grid_view():
        return View(id=ctx.view_id(), name="Grid view", type="grid")

    # ---- Plan Journal -----------------------------------------------------
    pj_fields = [
        FieldSchema(id=ctx.field_id(), name="Title", description=None, type="singleLineText", options=None),
        FieldSchema(id=ctx.field_id(), name="Entry Date", description=None, type="date", options=date_opts()),
        FieldSchema(id=ctx.field_id(), name="Entry", description=None, type="multilineText", options=None),
        FieldSchema(id=ctx.field_id(), name="Mood", description=None, type="singleSelect", options=select_opts(["Great", "Good", "Okay", "Rough"])),
    ]
    pj_rows = [
        ("2025-01-06 — Planning kickoff", "2025-01-06", "Wrote down the fall plan: tuition, tools, timeline, and the mower flip.", "Good", "2025-01-06T14:00:00.000Z"),
        ("2025-01-13 — Savings target set", "2025-01-13", "Monthly savings target is $520 to cover out-of-pocket costs by August.", "Good", "2025-01-13T09:00:00.000Z"),
        ("2025-01-27 — FAFSA started", "2025-01-27", "FAFSA form is half done. Scholarship essays due end of February.", "Okay", "2025-01-27T09:00:00.000Z"),
        ("2025-02-10 — Scholarship essay draft", "2025-02-10", "Drafted the merit scholarship essay; asking teacher to review.", "Good", "2025-02-10T09:00:00.000Z"),
        ("2025-02-24 — Applications submitted", "2025-02-24", "FAFSA and both scholarship applications are in.", "Good", "2025-02-24T09:00:00.000Z"),
        ("2025-03-10 — Mower flip begun", "2025-03-10", "Bought the vintage mower for $120. Deck is solid; engine needs work.", "Great", "2025-03-10T09:00:00.000Z"),
        ("2025-03-17 — Waiting on awards", "2025-03-17", "Award letters should arrive in April. Timeline flag at risk until then.", "Okay", "2025-03-17T09:00:00.000Z"),
        ("2025-03-24 — Tools ordered", "2025-03-24", "Ordered hand tool set and drill from the tools budget.", "Good", "2025-03-24T09:00:00.000Z"),
        ("2025-04-01 — Flip parts ordered", "2025-04-01", "Carb kit, belt, blades, battery on order.", "Good", "2025-04-01T09:00:00.000Z"),
        ("2025-04-15 — Scholarship award letter", "2025-04-15", "Awarded $3,000 for fall tuition. Savings target cut in half.", "Great", "2025-04-15T09:00:00.000Z"),
    ]
    pj_records = [
        Record(id=ctx.record_id(), createdTime=ct, fields={
            "Title": t, "Entry Date": d, "Entry": e, "Mood": m,
        })
        for (t, d, e, m, ct) in pj_rows
    ]
    pj_table = Table(
        id=ctx.table_id(),
        name="Plan Journal",
        description="Digital plan journal for the Fall 2025 plan.",
        primaryFieldId=pj_fields[0].id,
        fields=pj_fields,
        views=[grid_view()],
        records=pj_records,
    )

    # ---- Tuition & Tools --------------------------------------------------
    tt_fields = [
        FieldSchema(id=ctx.field_id(), name="Item", description=None, type="singleLineText", options=None),
        FieldSchema(id=ctx.field_id(), name="Category", description=None, type="singleSelect", options=select_opts(["Tuition", "Fees", "Books & Supplies", "Tools", "Other"])),
        FieldSchema(id=ctx.field_id(), name="Cost", description=None, type="currency", options={"precision": 0, "symbol": "$"}),
        FieldSchema(id=ctx.field_id(), name="Scholarship Coverage", description=None, type="currency", options={"precision": 0, "symbol": "$"}),
        FieldSchema(id=ctx.field_id(), name="Out of Pocket", description=None, type="formula", options={"formula": "IF({Scholarship Coverage} = BLANK(), {Cost}, {Cost} - {Scholarship Coverage})"}),
        FieldSchema(id=ctx.field_id(), name="Monthly Savings Target", description=None, type="currency", options={"precision": 0, "symbol": "$"}),
        FieldSchema(id=ctx.field_id(), name="Due Date", description=None, type="date", options=date_opts()),
        FieldSchema(id=ctx.field_id(), name="Status", description=None, type="singleSelect", options=select_opts(["Not Started", "Saving", "Ready", "Paid"])),
        FieldSchema(id=ctx.field_id(), name="Funded", description=None, type="checkbox", options={"icon": "check", "color": "greenBright"}),
    ]
    tt_rows = [
        ("Fall tuition (12 credits)", "Tuition", 4860, 3000, 150, "2025-07-15", "Saving", False),
        ("Student fees", "Fees", 680, 0, 60, "2025-07-15", "Saving", False),
        ("Books & course materials", "Books & Supplies", 450, 0, 40, "2025-08-10", "Not Started", False),
        ("Meal plan deposit", "Fees", 250, 0, 25, "2025-08-01", "Not Started", False),
        ("Dorm move-in supplies", "Other", 200, 0, 20, "2025-08-15", "Not Started", False),
        ("Laptop (school tool)", "Tools", 1200, 500, 50, "2025-07-01", "Saving", False),
        ("Hand tool starter set", "Tools", 180, 0, 20, "2025-03-20", "Paid", True),
        ("Cordless drill + bits", "Tools", 140, 0, 15, "2025-03-25", "Paid", True),
        ("Safety gear (glasses, gloves)", "Tools", 90, 0, 10, "2025-03-15", "Paid", True),
        ("Mower flip seed capital", "Tools", 350, 0, 35, "2025-03-01", "Paid", True),
        ("Printer + ink", "Books & Supplies", 130, 0, 15, "2025-08-05", "Not Started", False),
        ("Backpack", "Other", 60, 0, 10, "2025-08-01", "Not Started", False),
        ("Calculator", "Tools", 45, 0, 10, "2025-08-05", "Not Started", False),
        ("Software licenses", "Books & Supplies", 85, 0, 10, "2025-08-10", "Not Started", False),
    ]
    tt_records = [
        Record(id=ctx.record_id(), createdTime="2025-01-06T10:00:00.000Z", fields={
            "Item": item,
            "Category": cat,
            "Cost": cost,
            "Scholarship Coverage": sch,
            "Monthly Savings Target": target,
            "Due Date": due,
            "Status": status,
            "Funded": funded,
        })
        for (item, cat, cost, sch, target, due, status, funded) in tt_rows
    ]
    tt_table = Table(
        id=ctx.table_id(),
        name="Tuition & Tools",
        description="Fall 2025 cost projections with scholarship coverage and monthly savings targets.",
        primaryFieldId=tt_fields[0].id,
        fields=tt_fields,
        views=[grid_view()],
        records=tt_records,
    )

    # ---- Fall Timeline ----------------------------------------------------
    ft_fields = [
        FieldSchema(id=ctx.field_id(), name="Milestone", description=None, type="singleLineText", options=None),
        FieldSchema(id=ctx.field_id(), name="Month", description=None, type="singleSelect", options=select_opts(["January", "February", "March", "April", "May", "June", "July", "August"])),
        FieldSchema(id=ctx.field_id(), name="Start Date", description=None, type="date", options=date_opts()),
        FieldSchema(id=ctx.field_id(), name="Due Date", description=None, type="date", options=date_opts()),
        FieldSchema(id=ctx.field_id(), name="Days Until Due", description=None, type="formula", options={"formula": "IF({Due Date}, DATETIME_DIFF({Due Date}, TODAY(), 'days'), BLANK())"}),
        FieldSchema(id=ctx.field_id(), name="Deadline Flag", description=None, type="singleSelect", options=select_opts(["On Track", "At Risk", "Missed", "Done"])),
        FieldSchema(id=ctx.field_id(), name="Notes", description=None, type="multilineText", options=None),
    ]
    ft_rows = [
        ("January — Research & plan", "January", "2025-01-01", "2025-01-31", "Done", "Programs, cost sheets, savings plan."),
        ("February — FAFSA & scholarships", "February", "2025-02-01", "2025-02-28", "Done", "FAFSA + two scholarship apps submitted."),
        ("March — Waiting on awards", "March", "2025-03-01", "2025-03-31", "At Risk", "Award letters not yet received."),
        ("April — Award letters & first flip sale", "April", "2025-04-01", "2025-04-30", "On Track", "Award confirmed $3,000; mower flip listed."),
        ("May — Register for classes", "May", "2025-05-01", "2025-05-31", "On Track", "Register when window opens; book early."),
        ("June — Summer job & savings milestone", "June", "2025-06-01", "2025-06-30", "On Track", "Savings at 50% of out-of-pocket goal."),
        ("July — Pay tuition balance", "July", "2025-07-01", "2025-07-15", "On Track", "Fall balance due before 7/15."),
        ("August — Move-in & fall start", "August", "2025-08-01", "2025-08-24", "On Track", "Classes start Aug 24; move-in 8/20."),
    ]
    ft_records = [
        Record(id=ctx.record_id(), createdTime=start + "T09:00:00.000Z", fields={
            "Milestone": milestone,
            "Month": month,
            "Start Date": start,
            "Due Date": due,
            "Deadline Flag": flag,
            "Notes": notes,
        })
        for (milestone, month, start, due, flag, notes) in ft_rows
    ]
    ft_table = Table(
        id=ctx.table_id(),
        name="Fall Timeline",
        description="January-August timeline with deadline flags for the Fall 2025 start.",
        primaryFieldId=ft_fields[0].id,
        fields=ft_fields,
        views=[grid_view()],
        records=ft_records,
    )

    # ---- Flip Line Items --------------------------------------------------
    fli_fields = [
        FieldSchema(id=ctx.field_id(), name="Item", description=None, type="singleLineText", options=None),
        FieldSchema(id=ctx.field_id(), name="Type", description=None, type="singleSelect", options=select_opts(["Part", "Labor"])),
        FieldSchema(id=ctx.field_id(), name="Parts Cost", description=None, type="currency", options={"precision": 0, "symbol": "$"}),
        FieldSchema(id=ctx.field_id(), name="Labor Hours", description=None, type="number", options={"precision": 1}),
        FieldSchema(id=ctx.field_id(), name="Labor Rate", description=None, type="currency", options={"precision": 0, "symbol": "$"}),
        FieldSchema(id=ctx.field_id(), name="Labor Cost", description=None, type="formula", options={"formula": "IF(AND({Labor Hours}, {Labor Rate}), ROUND({Labor Hours} * {Labor Rate}, 2), BLANK())"}),
        FieldSchema(id=ctx.field_id(), name="Subtotal", description=None, type="formula", options={"formula": "IF({Parts Cost} = BLANK(), {Labor Cost}, IF({Labor Cost} = BLANK(), {Parts Cost}, {Parts Cost} + {Labor Cost}))"}),
    ]
    fli_parts = [
        ("Deck belt", 18),
        ("Carburetor rebuild kit", 32),
        ("Blade set (2x 21\")", 36),
        ("Battery, 12V", 45),
        ("Air & fuel filters", 14),
        ("Spark plug", 6),
        ("Fuel lines & clamps", 12),
        ("Deck paint & primer", 28),
        ("Wheel & tire set", 40),
    ]
    fli_labor = [
        ("Disassembly & inspection", 2.5),
        ("Engine tune-up & carb rebuild", 3.0),
        ("Deck strip, sand, paint", 3.0),
        ("Reassembly & test run", 2.0),
        ("Detailing & listing photos", 1.5),
    ]
    fli_records = []
    for (name, cost) in fli_parts:
        fli_records.append(Record(id=ctx.record_id(), createdTime="2025-03-10T11:00:00.000Z", fields={
            "Item": name, "Type": "Part", "Parts Cost": cost,
        }))
    for (name, hours) in fli_labor:
        fli_records.append(Record(id=ctx.record_id(), createdTime="2025-03-10T11:00:00.000Z", fields={
            "Item": name, "Type": "Labor", "Labor Hours": hours, "Labor Rate": 20,
        }))
    fli_table = Table(
        id=ctx.table_id(),
        name="Flip Line Items",
        description="Parts and labor line items linked to the Mower Flip project.",
        primaryFieldId=fli_fields[0].id,
        fields=fli_fields,
        views=[grid_view()],
        records=fli_records,
    )

    # ---- Mower Flip -------------------------------------------------------
    parts_cost_field = fli_fields[2]
    labor_cost_field = fli_fields[5]
    mf_fields = [
        FieldSchema(id=ctx.field_id(), name="Flip Name", description=None, type="singleLineText", options=None),
        FieldSchema(id=ctx.field_id(), name="Purchase Price", description=None, type="currency", options={"precision": 0, "symbol": "$"}),
        FieldSchema(id=ctx.field_id(), name="Resale Price", description=None, type="currency", options={"precision": 0, "symbol": "$"}),
        FieldSchema(id=ctx.field_id(), name="Line Items", description=None, type="multipleRecordLinks", options={"linkedTableId": fli_table.id, "isReversed": False, "prefersSingleRecordLink": False}),
        FieldSchema(id=ctx.field_id(), name="Total Parts", description=None, type="rollup", options={"fieldIdInLinkedTable": parts_cost_field.id, "aggregation": "sum", "isReversed": False}),
        FieldSchema(id=ctx.field_id(), name="Total Labor", description=None, type="rollup", options={"fieldIdInLinkedTable": labor_cost_field.id, "aggregation": "sum", "isReversed": False}),
        FieldSchema(id=ctx.field_id(), name="Projected Profit", description=None, type="formula", options={"formula": "IF({Resale Price}, {Resale Price} - {Purchase Price} - SUM({Total Parts}) - SUM({Total Labor}), BLANK())"}),
        FieldSchema(id=ctx.field_id(), name="Margin %", description=None, type="formula", options={"formula": "IF({Resale Price}, ROUND({Projected Profit} / {Resale Price} * 100, 1), BLANK())"}),
    ]
    mf_record = Record(id=ctx.record_id(), createdTime="2025-03-10T11:00:00.000Z", fields={
        "Flip Name": "Vintage mower #1",
        "Purchase Price": 120,
        "Resale Price": 550,
        "Line Items": [{"id": li.id, "name": li.fields["Item"]} for li in fli_records],
    })
    mf_table = Table(
        id=ctx.table_id(),
        name="Mower Flip",
        description="Vintage mower flip cost model: parts, labor, and resale.",
        primaryFieldId=mf_fields[0].id,
        fields=mf_fields,
        views=[grid_view()],
        records=[mf_record],
    )

    return Base(
        id="app2Z9E7k1vQmP4xa",
        name="Fall 2025 Plan",
        permissionLevel="create",
        tables=[pj_table, tt_table, ft_table, fli_table, mf_table],
    )


# ---------------------------------------------------------------------------
# Environment class.
# ---------------------------------------------------------------------------

_READ_ONLY_FIELD_TYPES = {
    "formula", "rollup", "createdTime", "lastModifiedTime", "autoNumber",
    "count", "lookup", "multipleLookupValues", "createdBy", "lastModifiedBy",
    "button", "externalSyncSource", "aiText",
}

_CREATABLE_FIELD_TYPES = {
    "singleLineText", "multilineText", "richText", "email", "url", "phoneNumber",
    "number", "percent", "currency", "singleSelect", "multipleSelects",
    "multipleRecordLinks", "date", "dateTime", "checkbox", "formula", "rollup",
}


class _ApiError(Exception):
    def __init__(self, error_type: str, message: str):
        super().__init__(message)
        self.error_type = error_type
        self.message = message


class PersonalPlanner:
    """Airtable Web API v0 over the pre-seeded 'Fall 2025 Plan' base."""

    def __init__(self, config: dict):
        self.config = PersonalPlannerState(**config)
        if not self.config.bases:
            self.config.bases = [_build_seed_base()]
            self._recompute_all()

    # ------------------------------------------------------------------ #
    # Resolution helpers
    # ------------------------------------------------------------------ #

    def _resolve_base(self, base_id):
        if not isinstance(base_id, str):
            return None
        for b in self.config.bases:
            if b.id == base_id:
                return b
        return None

    def _resolve_table(self, base, table_id_or_name):
        if base is None or not isinstance(table_id_or_name, str):
            return None
        for t in base.tables:
            if t.id == table_id_or_name or t.name == table_id_or_name:
                return t
        return None

    def _resolve_field(self, table, name_or_id):
        if table is None or not isinstance(name_or_id, str):
            return None
        for f in table.fields:
            if f.id == name_or_id or f.name == name_or_id:
                return f
        return None

    def _find_table_by_id(self, base, table_id):
        if base is None or not isinstance(table_id, str):
            return None
        for t in base.tables:
            if t.id == table_id:
                return t
        return None

    def _find_field_by_id(self, table, field_id):
        if table is None or not isinstance(field_id, str):
            return None
        for f in table.fields:
            if f.id == field_id:
                return f
        return None

    def _find_field_by_id_anywhere(self, base, field_id):
        for t in base.tables:
            f = self._find_field_by_id(t, field_id)
            if f is not None:
                return f
        return None

    def _find_record(self, table, record_id):
        if table is None or not isinstance(record_id, str):
            return None
        for r in table.records:
            if r.id == record_id:
                return r
        return None

    def _primary_field_name(self, table):
        if table is None:
            return ""
        for f in table.fields:
            if f.id == table.primaryFieldId:
                return f.name
        return table.fields[0].name if table.fields else ""

    def _decode_id(self, identifier, prefix):
        try:
            return _decode(identifier[len(prefix):])
        except Exception:
            return 0

    def _scan_max_id(self, prefix):
        best = 0
        for base in self.config.bases:
            if isinstance(base.id, str) and base.id.startswith(prefix):
                best = max(best, self._decode_id(base.id, prefix))
            for table in base.tables:
                if table.id.startswith(prefix):
                    best = max(best, self._decode_id(table.id, prefix))
                for field in table.fields:
                    if field.id.startswith(prefix):
                        best = max(best, self._decode_id(field.id, prefix))
                    opts = field.options
                    if isinstance(opts, dict):
                        choices = opts.get("choices")
                        if isinstance(choices, list):
                            for c in choices:
                                if isinstance(c, dict) and isinstance(c.get("id"), str) and c["id"].startswith(prefix):
                                    best = max(best, self._decode_id(c["id"], prefix))
                for view in table.views:
                    if view.id.startswith(prefix):
                        best = max(best, self._decode_id(view.id, prefix))
                for rec in table.records:
                    if rec.id.startswith(prefix):
                        best = max(best, self._decode_id(rec.id, prefix))
        return best

    def _next_id(self, prefix):
        """Return the next unused id for prefix, based on persisted ids only."""
        return prefix + _encode(self._scan_max_id(prefix) + 1)

    def _reserve_id(self, prefix, reservations):
        """Return a unique id for prefix, honoring ids reserved earlier in the batch."""
        best = max(reservations.get(prefix, 0), self._scan_max_id(prefix))
        next_val = best + 1
        reservations[prefix] = next_val
        return prefix + _encode(next_val)

    # ------------------------------------------------------------------ #
    # Response helpers
    # ------------------------------------------------------------------ #

    def _refusal(self, err):
        return {"error": {"type": err.error_type, "message": err.message}}

    def _permissions_refusal(self):
        return {
            "error": {
                "type": "INVALID_PERMISSIONS_OR_MODEL_NOT_FOUND",
                "message": (
                    "Invalid permissions, or the requested model was not found. "
                    "Check that both your user and your token have the required "
                    "permissions, and that the model names and/or ids are correct."
                ),
            }
        }

    def _not_found(self):
        return {"error": "NOT_FOUND"}

    def _invalid(self, message="Invalid request: parameter validation failed. Check your request data."):
        return {"error": {"type": "INVALID_REQUEST_UNKNOWN", "message": message}}

    def _field_schema(self, field):
        return {
            "id": field.id,
            "name": field.name,
            "description": field.description,
            "type": field.type,
            "options": field.options,
        }

    def _table_schema(self, table):
        return {
            "id": table.id,
            "name": table.name,
            "description": table.description,
            "primaryFieldId": table.primaryFieldId,
            "fields": [self._field_schema(f) for f in table.fields],
            "views": [{"id": v.id, "name": v.name, "type": v.type} for v in table.views],
        }

    def _format_cell(self, field, value, cell_format):
        if cell_format != "string":
            return value
        if value is None:
            return ""
        ftype = field.type
        if ftype == "checkbox":
            return "true" if value is True else "false"
        if ftype == "date":
            return _format_date_str(value) if isinstance(value, str) else str(value)
        if ftype == "dateTime":
            return value if isinstance(value, str) else str(value)
        if ftype in ("currency", "number"):
            if isinstance(value, bool):
                return "true" if value else "false"
            if isinstance(value, (int, float)):
                if ftype == "currency":
                    return "${:,.0f}".format(value)
                if float(value).is_integer():
                    return "{:,.0f}".format(value)
                return "{:,.2f}".format(value)
            return str(value)
        if ftype == "percent":
            if isinstance(value, (int, float)):
                return "{:,.1f}%".format(value)
            return str(value)
        if isinstance(value, list):
            parts = []
            for v in value:
                if isinstance(v, dict):
                    parts.append(str(v.get("name", "")))
                else:
                    parts.append(str(v))
            return ", ".join(parts)
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    def _record_to_dict(self, table, record, fields=None, return_fields_by_field_id=False, cell_format="json"):
        include = None
        if fields is not None:
            include = set()
            for fname in fields:
                f = self._resolve_field(table, fname)
                if f is None:
                    raise _ApiError("UNKNOWN_FIELD_NAME", "Unknown field name: {}".format(fname))
                include.add(f.id)
        out = {}
        for field in table.fields:
            if include is not None and field.id not in include:
                continue
            if field.name not in record.fields:
                continue
            value = record.fields[field.name]
            if _cell_is_empty(value):
                continue
            key = field.id if return_fields_by_field_id else field.name
            out[key] = self._format_cell(field, value, cell_format)
        return {"id": record.id, "createdTime": record.createdTime, "fields": out}

    def _encode_offset(self, index):
        e = _encode(index)
        return "itr" + e + "/rec" + e

    def _decode_offset(self, s):
        if not (isinstance(s, str) and s.startswith("itr") and "/rec" in s):
            raise ValueError("bad offset")
        part = s[3:].split("/rec", 1)[0]
        return _decode(part)

    def _cmp_values(self, x, y):
        if isinstance(x, bool) and isinstance(y, bool):
            return (x > y) - (x < y)
        if isinstance(x, (int, float)) and isinstance(y, (int, float)):
            return (x > y) - (x < y)
        if isinstance(x, str) and isinstance(y, str):
            return (x > y) - (x < y)
        sx, sy = str(x), str(y)
        return (sx > sy) - (sx < sy)

    def _cmp_records(self, a, b, field, direction):
        va = a.fields.get(field.name)
        vb = b.fields.get(field.name)
        if _cell_is_empty(va) and _cell_is_empty(vb):
            return 0
        if _cell_is_empty(va):
            return 1
        if _cell_is_empty(vb):
            return -1
        c = self._cmp_values(va, vb)
        return c if direction == "asc" else -c

    # ------------------------------------------------------------------ #
    # Formula / rollup engine
    # ------------------------------------------------------------------ #

    def _today(self):
        return _parse_date(self.config.current_time[:10])

    def _validate_formula_syntax(self, formula):
        ev = _FormulaEvaluator(formula, None, self._today())
        try:
            ev.evaluate()
        except _ParseError:
            raise _ApiError("INVALID_REQUEST_UNKNOWN", "Invalid formula: {}".format(formula))
        except _EvalError:
            pass

    def _evaluate_formula(self, formula, record, table):
        ev = _FormulaEvaluator(formula, record, self._today())
        val = ev.evaluate()
        if isinstance(val, datetime.date):
            return val.isoformat()
        if isinstance(val, float) and val.is_integer():
            return int(val)
        return val

    def _compute_rollup(self, base, table, record, field):
        opts = field.options if isinstance(field.options, dict) else {}
        field_id_in_linked = opts.get("fieldIdInLinkedTable")
        aggregation = opts.get("aggregation", "sum")
        linked_table = None
        source_link_field = None
        for f in table.fields:
            if f.type == "multipleRecordLinks":
                fopts = f.options if isinstance(f.options, dict) else {}
                lt = self._find_table_by_id(base, fopts.get("linkedTableId"))
                if lt is not None and self._find_field_by_id(lt, field_id_in_linked) is not None:
                    linked_table = lt
                    source_link_field = f
                    break
        if linked_table is None or source_link_field is None:
            return []
        link_values = record.fields.get(source_link_field.name)
        if not isinstance(link_values, list):
            link_values = []
        target_field = self._find_field_by_id(linked_table, field_id_in_linked)
        values = []
        for item in link_values:
            rec_id = item.get("id") if isinstance(item, dict) else item
            if not isinstance(rec_id, str):
                continue
            target_rec = self._find_record(linked_table, rec_id)
            if target_rec is None or target_field is None:
                continue
            v = target_rec.fields.get(target_field.name)
            if v is not None:
                values.append(v)
        if aggregation == "count":
            return [len(values)]
        nums = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if aggregation == "sum":
            return [sum(nums)]
        if aggregation == "max":
            return [max(nums)] if nums else []
        if aggregation == "min":
            return [min(nums)] if nums else []
        if aggregation == "avg":
            return [sum(nums) / len(nums)] if nums else []
        return values

    def _recompute_all(self):
        """Recompute rollups then formulas to a fixed point (deterministic)."""
        for _ in range(10):
            changed = False
            for base in self.config.bases:
                for table in base.tables:
                    for record in table.records:
                        for field in table.fields:
                            if field.type == "rollup":
                                new = self._compute_rollup(base, table, record, field)
                                if record.fields.get(field.name) != new:
                                    record.fields[field.name] = new
                                    changed = True
            for base in self.config.bases:
                for table in base.tables:
                    for record in table.records:
                        for field in table.fields:
                            if field.type == "formula":
                                formula = field.options.get("formula", "") if isinstance(field.options, dict) else ""
                                try:
                                    new = self._evaluate_formula(formula, record, table)
                                except (_ParseError, _EvalError):
                                    new = None
                                if record.fields.get(field.name) != new:
                                    record.fields[field.name] = new
                                    changed = True
            if not changed:
                break

    # ------------------------------------------------------------------ #
    # Field coercion / validation
    # ------------------------------------------------------------------ #

    def _field_choices(self, field):
        opts = field.options if isinstance(field.options, dict) else {}
        choices = opts.get("choices")
        if not isinstance(choices, list):
            return []
        out = []
        for c in choices:
            if isinstance(c, dict) and isinstance(c.get("name"), str):
                out.append(c["name"])
        return out

    def _add_choice(self, field, name):
        if field.options is None or not isinstance(field.options, dict):
            field.options = {"choices": []}
        choices = field.options.get("choices")
        if not isinstance(choices, list):
            choices = []
            field.options["choices"] = choices
        choices.append({"id": self._next_id("sel"), "name": name})

    def _apply_pending_choices(self, pending_choices):
        for field, name in pending_choices:
            if name not in self._field_choices(field):
                self._add_choice(field, name)

    def _coerce_value(self, base, table, field, value, typecast, pending_choices):
        ftype = field.type
        if ftype in ("singleLineText", "multilineText", "richText", "email", "url", "phoneNumber"):
            if isinstance(value, str):
                return value
            if typecast and value is not None:
                return str(value)
            raise _ApiError("INVALID_REQUEST_UNKNOWN", "Field {} requires a string value".format(field.name))
        if ftype in ("number", "currency", "percent"):
            if isinstance(value, bool):
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "Field {} requires a numeric value".format(field.name))
            if isinstance(value, (int, float)):
                return value
            if typecast and isinstance(value, str):
                stripped = value.strip()
                try:
                    if "." in stripped:
                        return float(stripped)
                    return int(stripped)
                except ValueError:
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "Field {} requires a numeric value".format(field.name))
            raise _ApiError("INVALID_REQUEST_UNKNOWN", "Field {} requires a numeric value".format(field.name))
        if ftype == "checkbox":
            if isinstance(value, bool):
                return value
            if typecast:
                if isinstance(value, str):
                    low = value.strip().lower()
                    if low in ("true", "1", "yes", "checked"):
                        return True
                    if low in ("false", "0", "no", "unchecked"):
                        return False
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    return bool(value)
            raise _ApiError("INVALID_REQUEST_UNKNOWN", "Field {} requires a boolean value".format(field.name))
        if ftype == "singleSelect":
            if not isinstance(value, str):
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "Field {} requires a string value".format(field.name))
            choices = self._field_choices(field)
            if value in choices:
                return value
            if typecast:
                pending_choices.append((field, value))
                return value
            raise _ApiError("INVALID_MULTIPLE_CHOICE_OPTIONS", "Invalid option \"{}\" for field {}".format(value, field.name))
        if ftype == "multipleSelects":
            if isinstance(value, str) and typecast:
                value = [value]
            if not isinstance(value, list):
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "Field {} requires an array of options".format(field.name))
            choices = self._field_choices(field)
            result = []
            for item in value:
                if not isinstance(item, str):
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "Field {} requires an array of strings".format(field.name))
                if item in choices:
                    result.append(item)
                elif typecast:
                    pending_choices.append((field, item))
                    result.append(item)
                else:
                    raise _ApiError("INVALID_MULTIPLE_CHOICE_OPTIONS", "Invalid option \"{}\" for field {}".format(item, field.name))
            return result
        if ftype == "date":
            if isinstance(value, str):
                if re.match(r"^\d{4}-\d{2}-\d{2}$", value):
                    return value
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "Field {} requires a date in YYYY-MM-DD format".format(field.name))
            raise _ApiError("INVALID_REQUEST_UNKNOWN", "Field {} requires a date string".format(field.name))
        if ftype == "dateTime":
            if isinstance(value, str):
                return value
            raise _ApiError("INVALID_REQUEST_UNKNOWN", "Field {} requires a date-time string".format(field.name))
        if ftype == "multipleRecordLinks":
            if isinstance(value, str):
                value = [value]
            if not isinstance(value, list):
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "Field {} requires an array of linked record ids".format(field.name))
            opts = field.options if isinstance(field.options, dict) else {}
            linked_table = self._find_table_by_id(base, opts.get("linkedTableId"))
            if linked_table is None:
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "Linked table not found for field {}".format(field.name))
            primary_name = self._primary_field_name(linked_table)
            out = []
            for item in value:
                rec_id = None
                if isinstance(item, str):
                    rec_id = item
                elif isinstance(item, dict) and isinstance(item.get("id"), str):
                    rec_id = item["id"]
                else:
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "Field {} requires linked record ids".format(field.name))
                target = self._find_record(linked_table, rec_id)
                if target is None:
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "Linked record not found: {}".format(rec_id))
                name_val = target.fields.get(primary_name)
                out.append({
                    "id": rec_id,
                    "name": name_val if isinstance(name_val, str) else (str(name_val) if name_val is not None else ""),
                })
            return out
        return value

    def _prepare_fields(self, base, table, payload, typecast, pending_choices):
        if not isinstance(payload, dict):
            raise _ApiError("INVALID_REQUEST_UNKNOWN", "fields must be an object")
        prepared = {}
        for key, value in payload.items():
            field = self._resolve_field(table, key)
            if field is None:
                raise _ApiError("UNKNOWN_FIELD_NAME", "Unknown field name: {}".format(key))
            if field.type in _READ_ONLY_FIELD_TYPES:
                raise _ApiError(
                    "INVALID_REQUEST_UNKNOWN",
                    "Not possible to write directly to a {} field: {}".format(field.type, field.name),
                )
            prepared[field.name] = self._coerce_value(base, table, field, value, typecast, pending_choices)
        return prepared

    def _apply_fields(self, record, fields):
        for key, value in fields.items():
            record.fields[key] = value

    def _create_record_in_table(self, table, fields):
        rec = Record(id=self._next_id("rec"), createdTime=self.config.current_time, fields=fields)
        table.records.append(rec)
        return rec

    def _find_upsert_match(self, table, merge_field_names, prepared):
        for rec in table.records:
            ok = True
            for name in merge_field_names:
                if name not in prepared:
                    ok = False
                    break
                if rec.fields.get(name) != prepared[name]:
                    ok = False
                    break
            if ok:
                return rec
        return None

    def _remove_record(self, base, table, rec):
        table.records = [r for r in table.records if r.id != rec.id]
        for t in base.tables:
            for r in t.records:
                for f in t.fields:
                    if f.type == "multipleRecordLinks":
                        vals = r.fields.get(f.name)
                        if isinstance(vals, list):
                            kept = [v for v in vals if (v.get("id") if isinstance(v, dict) else v) != rec.id]
                            if len(kept) != len(vals):
                                r.fields[f.name] = kept
        self._recompute_all()

    def _normalize_field_options(self, base, ftype, options, reservations=None):
        if reservations is None:
            reservations = {}
        if ftype in ("singleLineText", "multilineText", "richText", "email", "url", "phoneNumber"):
            return None
        if ftype in ("number", "currency", "percent"):
            opts = options if isinstance(options, dict) else {}
            precision = opts.get("precision", 0)
            if not isinstance(precision, int) or isinstance(precision, bool) or not (0 <= precision <= 8):
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "precision must be an integer between 0 and 8")
            result = {"precision": precision}
            if ftype == "currency":
                symbol = opts.get("symbol", "$")
                result["symbol"] = symbol if isinstance(symbol, str) else "$"
            return result
        if ftype in ("date", "dateTime"):
            return {
                "dateFormat": {"name": "ISO"},
                "shouldRecordTime": ftype == "dateTime",
                "timeFormat": {"name": "default"},
                "timeZone": "UTC",
            }
        if ftype == "checkbox":
            return {"icon": "check", "color": "greenBright"}
        if ftype in ("singleSelect", "multipleSelects"):
            opts = options if isinstance(options, dict) else {}
            raw_choices = opts.get("choices", [])
            if not isinstance(raw_choices, list):
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "choices must be an array")
            choices = []
            for c in raw_choices:
                if isinstance(c, str):
                    choices.append({"id": self._reserve_id("sel", reservations), "name": c})
                elif isinstance(c, dict) and isinstance(c.get("name"), str):
                    cid = c.get("id")
                    if not isinstance(cid, str) or not cid.startswith("sel"):
                        cid = self._reserve_id("sel", reservations)
                    choices.append({"id": cid, "name": c["name"]})
                else:
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "Each choice must be a string or an object with a name")
            return {"choices": choices}
        if ftype == "multipleRecordLinks":
            opts = options if isinstance(options, dict) else {}
            linked_table_id = opts.get("linkedTableId")
            if not isinstance(linked_table_id, str) or self._find_table_by_id(base, linked_table_id) is None:
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "linkedTableId must reference an existing table")
            return {
                "linkedTableId": linked_table_id,
                "isReversed": False,
                "prefersSingleRecordLink": False,
            }
        if ftype == "formula":
            opts = options if isinstance(options, dict) else {}
            formula = opts.get("formula")
            if not isinstance(formula, str) or not formula.strip():
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "formula options require a formula expression")
            return {"formula": formula}
        if ftype == "rollup":
            opts = options if isinstance(options, dict) else {}
            field_id_in_linked = opts.get("fieldIdInLinkedTable")
            aggregation = opts.get("aggregation", "sum")
            if not isinstance(field_id_in_linked, str) or self._find_field_by_id_anywhere(base, field_id_in_linked) is None:
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "fieldIdInLinkedTable must reference an existing field")
            if aggregation not in ("sum", "max", "min", "avg", "count"):
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "aggregation must be one of sum, max, min, avg, count")
            return {"fieldIdInLinkedTable": field_id_in_linked, "aggregation": aggregation, "isReversed": False}
        raise _ApiError("INVALID_REQUEST_UNKNOWN", "Unsupported field type: {}".format(ftype))

    def _validate_field_def(self, base, fd, reservations=None):
        if reservations is None:
            reservations = {}
        if not isinstance(fd, dict):
            raise _ApiError("INVALID_REQUEST_UNKNOWN", "Each field definition must be an object")
        name = fd.get("name")
        ftype = fd.get("type")
        if not isinstance(name, str) or not name.strip():
            raise _ApiError("INVALID_REQUEST_UNKNOWN", "Field name is required")
        if not isinstance(ftype, str) or ftype not in _CREATABLE_FIELD_TYPES:
            raise _ApiError("INVALID_REQUEST_UNKNOWN", "Unsupported field type: {}".format(ftype))
        description = fd.get("description")
        if description is not None and not isinstance(description, str):
            raise _ApiError("INVALID_REQUEST_UNKNOWN", "Field description must be a string or null")
        opts = self._normalize_field_options(base, ftype, fd.get("options"), reservations)
        return {"name": name, "type": ftype, "description": description, "options": opts}

    # ------------------------------------------------------------------ #
    # Metadata tools
    # ------------------------------------------------------------------ #

    @tool
    def list_bases(self) -> dict:
        """List the authenticated user's bases.

        Returns:
            Dictionary with a bases array containing the id, name, and
            permissionLevel of every base owned by the user.
        """
        return {
            "bases": [
                {"id": b.id, "name": b.name, "permissionLevel": b.permissionLevel}
                for b in self.config.bases
            ]
        }

    @tool
    def get_base_schema(self, base_id: str) -> dict:
        """Get the full schema of a base: tables with fields and views.

        Args:
            base_id: Base id returned by list_bases.

        Returns:
            Dictionary with a tables array; each table carries its fields
            (ids, types, options) and views.
        """
        base = self._resolve_base(base_id)
        if base is None:
            return self._permissions_refusal()
        return {"tables": [self._table_schema(t) for t in base.tables]}

    @tool
    def list_fields(self, base_id: str, table_id_or_name: str) -> dict:
        """List the fields of a table.

        Args:
            base_id: Base id from list_bases.
            table_id_or_name: Table id or display name from get_base_schema.

        Returns:
            Dictionary with a fields array of field schema objects.
        """
        base = self._resolve_base(base_id)
        if base is None:
            return self._permissions_refusal()
        table = self._resolve_table(base, table_id_or_name)
        if table is None:
            return self._permissions_refusal()
        return {"fields": [self._field_schema(f) for f in table.fields]}

    # ------------------------------------------------------------------ #
    # Record read tools
    # ------------------------------------------------------------------ #

    @tool
    def list_records(
        self,
        base_id: str,
        table_id_or_name: str,
        fields: Optional[List[str]] = None,
        filter_by_formula: Optional[str] = None,
        sort: Optional[List[Dict[str, str]]] = None,
        view: Optional[str] = None,
        page_size: int = 100,
        max_records: Optional[int] = None,
        offset: Optional[str] = None,
        cell_format: str = "json",
        time_zone: Optional[str] = None,
        user_locale: Optional[str] = None,
        return_fields_by_field_id: bool = False,
    ) -> dict:
        """List records with filtering, sorting, projection, and pagination.

        Args:
            base_id: Base id from list_bases.
            table_id_or_name: Table id or display name.
            fields: Field names to return; default returns all fields.
            filter_by_formula: Airtable formula; keeps records whose result is truthy.
            sort: List of {field, direction: asc|desc} objects.
            view: View id or name; applies the view's saved order.
            page_size: Records per page, 1-100 (default 100).
            max_records: Maximum total records to return.
            offset: Pagination cursor from a prior response.
            cell_format: json (default) or string.
            time_zone: IANA time zone (required when cell_format is string).
            user_locale: User locale (required when cell_format is string).
            return_fields_by_field_id: When true, fields keys are field ids.

        Returns:
            Dictionary with a records array and an offset when more pages exist.
        """
        try:
            base = self._resolve_base(base_id)
            if base is None:
                return self._not_found()
            table = self._resolve_table(base, table_id_or_name)
            if table is None:
                return self._not_found()

            if not isinstance(page_size, int) or isinstance(page_size, bool) or not (1 <= page_size <= 100):
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "page_size must be an integer between 1 and 100")
            if cell_format not in ("json", "string"):
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "cell_format must be 'json' or 'string'")
            if cell_format == "string" and (not isinstance(time_zone, str) or not time_zone or not isinstance(user_locale, str) or not user_locale):
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "time_zone and user_locale are required when cell_format is string")
            if max_records is not None:
                if not isinstance(max_records, int) or isinstance(max_records, bool) or max_records < 1:
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "max_records must be a positive integer")

            if fields is not None:
                if not isinstance(fields, list):
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "fields must be an array")
                for fname in fields:
                    if self._resolve_field(table, fname) is None:
                        raise _ApiError("UNKNOWN_FIELD_NAME", "Unknown field name: {}".format(fname))

            apply_sort = []
            if sort is not None:
                if not isinstance(sort, list):
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "sort must be an array")
                for s in sort:
                    if not isinstance(s, dict):
                        raise _ApiError("INVALID_REQUEST_UNKNOWN", "sort entries must be objects")
                    fname = s.get("field")
                    direction = s.get("direction")
                    if self._resolve_field(table, fname) is None:
                        raise _ApiError("UNKNOWN_FIELD_NAME", "Unknown field name: {}".format(fname))
                    if direction not in ("asc", "desc"):
                        raise _ApiError("INVALID_REQUEST_UNKNOWN", "sort direction must be 'asc' or 'desc'")
                    apply_sort.append((self._resolve_field(table, fname), direction))

            view_obj = None
            if view is not None:
                if not isinstance(view, str):
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "view must be a string")
                for v in table.views:
                    if v.id == view or v.name == view:
                        view_obj = v
                        break
                if view_obj is None:
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "Unknown view: {}".format(view))

            start = 0
            if offset is not None:
                if not isinstance(offset, str):
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "Invalid offset")
                try:
                    start = self._decode_offset(offset)
                except Exception:
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "Invalid offset")

            records = list(table.records)
            if filter_by_formula is not None:
                if not isinstance(filter_by_formula, str):
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "filter_by_formula must be a string")
                self._validate_formula_syntax(filter_by_formula)
                kept = []
                for rec in records:
                    try:
                        val = self._evaluate_formula(filter_by_formula, rec, table)
                    except (_ParseError, _EvalError):
                        val = None
                    if _truthy_value(val):
                        kept.append(rec)
                records = kept

            if view_obj is None and apply_sort:
                for field, direction in reversed(apply_sort):
                    records.sort(
                        key=functools.cmp_to_key(
                            lambda a, b, f=field, d=direction: self._cmp_records(a, b, f, d)
                        )
                    )

            total = len(records)
            if max_records is not None:
                total = min(total, max_records)
            end = min(total, start + page_size)
            page = records[start:end]
            out = [
                self._record_to_dict(
                    table,
                    rec,
                    fields=fields,
                    return_fields_by_field_id=return_fields_by_field_id,
                    cell_format=cell_format,
                )
                for rec in page
            ]
            result = {"records": out}
            if end < total:
                result["offset"] = self._encode_offset(end)
            return result
        except _ApiError as e:
            return self._refusal(e)

    @tool
    def retrieve_record(
        self,
        base_id: str,
        table_id_or_name: str,
        record_id: str,
        return_fields_by_field_id: bool = False,
    ) -> dict:
        """Retrieve a single record by id.

        Args:
            base_id: Base id from list_bases.
            table_id_or_name: Table id or display name.
            record_id: Record id from a prior list/create result.
            return_fields_by_field_id: When true, fields keys are field ids.

        Returns:
            The Record with all stored and computed fields.
        """
        try:
            base = self._resolve_base(base_id)
            if base is None:
                return self._not_found()
            table = self._resolve_table(base, table_id_or_name)
            if table is None:
                return self._not_found()
            rec = self._find_record(table, record_id)
            if rec is None:
                return self._not_found()
            return self._record_to_dict(
                table, rec, return_fields_by_field_id=return_fields_by_field_id
            )
        except _ApiError as e:
            return self._refusal(e)

    # ------------------------------------------------------------------ #
    # Record write tools
    # ------------------------------------------------------------------ #

    @tool
    def create_records(
        self,
        base_id: str,
        table_id_or_name: str,
        records: List[dict],
        typecast: bool = False,
        return_fields_by_field_id: bool = False,
    ) -> dict:
        """Create up to 10 records in a table.

        Args:
            base_id: Base id from list_bases.
            table_id_or_name: Table id or display name.
            records: List of {fields: {...}} objects; 1-10 rows.
            typecast: When true, coerce values and auto-create select choices.
            return_fields_by_field_id: When true, response field keys are field ids.

        Returns:
            Dictionary with the created records including ids and createdTime.
        """
        try:
            base = self._resolve_base(base_id)
            if base is None:
                return self._not_found()
            table = self._resolve_table(base, table_id_or_name)
            if table is None:
                return self._not_found()
            if not isinstance(records, list) or len(records) < 1 or len(records) > 10:
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "records must be an array of 1 to 10 objects")
            pending_choices = []
            prepared = []
            for r in records:
                if not isinstance(r, dict) or not isinstance(r.get("fields"), dict):
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "Each record must be an object with a fields object")
                prepared.append(self._prepare_fields(base, table, r["fields"], typecast, pending_choices))
            self._apply_pending_choices(pending_choices)
            created = [self._create_record_in_table(table, pf) for pf in prepared]
            self._recompute_all()
            return {
                "records": [
                    self._record_to_dict(table, rec, return_fields_by_field_id=return_fields_by_field_id)
                    for rec in created
                ]
            }
        except _ApiError as e:
            return self._refusal(e)

    @tool
    def update_records(
        self,
        base_id: str,
        table_id_or_name: str,
        records: List[dict],
        typecast: bool = False,
        perform_upsert: Optional[dict] = None,
        return_fields_by_field_id: bool = False,
    ) -> dict:
        """Batch-partially update up to 10 records, optionally upserting by a merge key.

        Args:
            base_id: Base id from list_bases.
            table_id_or_name: Table id or display name.
            records: List of {id, fields} objects; with perform_upsert, ids are optional.
            typecast: When true, coerce values and auto-create select choices.
            perform_upsert: Optional {fields_to_merge_on, fields_to_update} enabling upsert.
            return_fields_by_field_id: When true, response field keys are field ids.

        Returns:
            Dictionary with the updated/created records.
        """
        try:
            base = self._resolve_base(base_id)
            if base is None:
                return self._not_found()
            table = self._resolve_table(base, table_id_or_name)
            if table is None:
                return self._not_found()
            if not isinstance(records, list) or len(records) < 1 or len(records) > 10:
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "records must be an array of 1 to 10 objects")

            if perform_upsert is not None:
                if not isinstance(perform_upsert, dict):
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "perform_upsert must be an object")
                merge_keys_raw = perform_upsert.get("fields_to_merge_on")
                update_keys_raw = perform_upsert.get("fields_to_update")
                if not isinstance(merge_keys_raw, list) or not merge_keys_raw:
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "fields_to_merge_on must be a non-empty array")
                merge_fields = []
                for key in merge_keys_raw:
                    f = self._resolve_field(table, key)
                    if f is None:
                        raise _ApiError("UNKNOWN_FIELD_NAME", "Unknown field name: {}".format(key))
                    merge_fields.append(f.name)
                update_fields = None
                if update_keys_raw is not None:
                    if not isinstance(update_keys_raw, list):
                        raise _ApiError("INVALID_REQUEST_UNKNOWN", "fields_to_update must be an array")
                    update_fields = []
                    for key in update_keys_raw:
                        f = self._resolve_field(table, key)
                        if f is None:
                            raise _ApiError("UNKNOWN_FIELD_NAME", "Unknown field name: {}".format(key))
                        update_fields.append(f.name)
                pending_choices = []
                prepared_items = []
                for r in records:
                    if not isinstance(r, dict) or not isinstance(r.get("fields"), dict):
                        raise _ApiError("INVALID_REQUEST_UNKNOWN", "Each record must be an object with a fields object")
                    prepared_items.append(self._prepare_fields(base, table, r["fields"], typecast, pending_choices))
                self._apply_pending_choices(pending_choices)
                result_records = []
                for pf in prepared_items:
                    match = self._find_upsert_match(table, merge_fields, pf)
                    if match is None:
                        rec = self._create_record_in_table(table, pf)
                    else:
                        if update_fields is None:
                            apply_fields = pf
                        else:
                            apply_fields = {k: v for k, v in pf.items() if k in update_fields}
                        self._apply_fields(match, apply_fields)
                        rec = match
                    result_records.append(rec)
            else:
                pending_choices = []
                prepared_items = []
                for r in records:
                    if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not isinstance(r.get("fields"), dict):
                        raise _ApiError("INVALID_REQUEST_UNKNOWN", "Each record must have an id and a fields object")
                    rec = self._find_record(table, r["id"])
                    if rec is None:
                        return self._not_found()
                    pf = self._prepare_fields(base, table, r["fields"], typecast, pending_choices)
                    prepared_items.append((rec, pf))
                self._apply_pending_choices(pending_choices)
                result_records = []
                for rec, pf in prepared_items:
                    self._apply_fields(rec, pf)
                    result_records.append(rec)

            self._recompute_all()
            return {
                "records": [
                    self._record_to_dict(table, rec, return_fields_by_field_id=return_fields_by_field_id)
                    for rec in result_records
                ]
            }
        except _ApiError as e:
            return self._refusal(e)

    @tool
    def update_record(
        self,
        base_id: str,
        table_id_or_name: str,
        record_id: str,
        fields: dict,
        typecast: bool = False,
    ) -> dict:
        """Partially update a single record by id.

        Args:
            base_id: Base id from list_bases.
            table_id_or_name: Table id or display name.
            record_id: Record id from a prior read/create.
            fields: Field-name to value map to patch.
            typecast: When true, coerce values and auto-create select choices.

        Returns:
            The updated record with recomputed computed cells.
        """
        try:
            base = self._resolve_base(base_id)
            if base is None:
                return self._not_found()
            table = self._resolve_table(base, table_id_or_name)
            if table is None:
                return self._not_found()
            rec = self._find_record(table, record_id)
            if rec is None:
                return self._not_found()
            pending_choices = []
            pf = self._prepare_fields(base, table, fields, typecast, pending_choices)
            self._apply_pending_choices(pending_choices)
            self._apply_fields(rec, pf)
            self._recompute_all()
            return self._record_to_dict(table, rec)
        except _ApiError as e:
            return self._refusal(e)

    @tool
    def delete_record(self, base_id: str, table_id_or_name: str, record_id: str) -> dict:
        """Permanently delete one record.

        Args:
            base_id: Base id from list_bases.
            table_id_or_name: Table id or display name.
            record_id: Record id from a prior read/create.

        Returns:
            Dictionary with the deleted record id and deleted: true.
        """
        try:
            base = self._resolve_base(base_id)
            if base is None:
                return self._not_found()
            table = self._resolve_table(base, table_id_or_name)
            if table is None:
                return self._not_found()
            rec = self._find_record(table, record_id)
            if rec is None:
                return self._not_found()
            self._remove_record(base, table, rec)
            return {"id": record_id, "deleted": True}
        except _ApiError as e:
            return self._refusal(e)

    @tool
    def delete_records(self, base_id: str, table_id_or_name: str, record_ids: List[str]) -> dict:
        """Batch-delete up to 10 records.

        Args:
            base_id: Base id from list_bases.
            table_id_or_name: Table id or display name.
            record_ids: 1-10 record ids to delete.

        Returns:
            Dictionary with a records array of {id, deleted: true} objects.
        """
        try:
            base = self._resolve_base(base_id)
            if base is None:
                return self._not_found()
            table = self._resolve_table(base, table_id_or_name)
            if table is None:
                return self._not_found()
            if not isinstance(record_ids, list) or len(record_ids) < 1 or len(record_ids) > 10:
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "record_ids must be an array of 1 to 10 ids")
            recs = []
            for rid in record_ids:
                if not isinstance(rid, str):
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "record_ids must be strings")
                rec = self._find_record(table, rid)
                if rec is None:
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "Record not found: {}".format(rid))
                recs.append(rec)
            for rec in recs:
                self._remove_record(base, table, rec)
            return {"records": [{"id": rid, "deleted": True} for rid in record_ids]}
        except _ApiError as e:
            return self._refusal(e)

    # ------------------------------------------------------------------ #
    # Schema write tools
    # ------------------------------------------------------------------ #

    @tool
    def create_table(
        self,
        base_id: str,
        name: str,
        description: Optional[str] = None,
        fields: Optional[List[dict]] = None,
        records: Optional[List[dict]] = None,
    ) -> dict:
        """Create a new table with schema and optional initial rows.

        Args:
            base_id: Base id from list_bases.
            name: Display name of the new table.
            description: Optional table description.
            fields: Field definitions; the first becomes the primary field.
            records: Optional initial rows, each {fields: {...}}; 1-10 rows.

        Returns:
            The created Table schema including generated ids.
        """
        try:
            base = self._resolve_base(base_id)
            if base is None:
                return self._permissions_refusal()
            if not isinstance(name, str) or not name.strip():
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "Table name is required")
            if any(t.name == name for t in base.tables):
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "A table named {} already exists".format(name))
            if not isinstance(fields, list) or not fields:
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "fields must be a non-empty array")
            if len(fields) > 100:
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "A table may have at most 100 fields")
            if records is not None and (not isinstance(records, list) or len(records) < 1 or len(records) > 10):
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "records must be an array of 1 to 10 objects")

            reservations = {}
            validated_fields = []
            seen_names = set()
            for fd in fields:
                vf = self._validate_field_def(base, fd, reservations)
                if vf["name"] in seen_names:
                    raise _ApiError("INVALID_REQUEST_UNKNOWN", "Duplicate field name: {}".format(vf["name"]))
                seen_names.add(vf["name"])
                validated_fields.append(vf)

            new_fields = [
                FieldSchema(
                    id=self._reserve_id("fld", reservations),
                    name=vf["name"],
                    description=vf["description"],
                    type=vf["type"],
                    options=vf["options"],
                )
                for vf in validated_fields
            ]
            table = Table(
                id=self._reserve_id("tbl", reservations),
                name=name,
                description=description if isinstance(description, str) else None,
                primaryFieldId=new_fields[0].id,
                fields=new_fields,
                views=[View(id=self._reserve_id("viw", reservations), name="Grid view", type="grid")],
                records=[],
            )
            prepared = None
            pending_choices = []
            if records:
                prepared = []
                for r in records:
                    if not isinstance(r, dict) or not isinstance(r.get("fields"), dict):
                        raise _ApiError("INVALID_REQUEST_UNKNOWN", "Each record must be an object with a fields object")
                    prepared.append(self._prepare_fields(base, table, r["fields"], False, pending_choices))

            # All validation is complete; append the table (so record ids stay
            # unique) and then create the initial rows.
            base.tables.append(table)
            if prepared:
                self._apply_pending_choices(pending_choices)
                for pf in prepared:
                    self._create_record_in_table(table, pf)

            self._recompute_all()
            return self._table_schema(table)
        except _ApiError as e:
            return self._refusal(e)

    @tool
    def create_field(
        self,
        base_id: str,
        table_id_or_name: str,
        name: str,
        type: str,
        description: Optional[str] = None,
        options: Optional[dict] = None,
    ) -> dict:
        """Add a typed column to an existing table.

        Args:
            base_id: Base id from list_bases.
            table_id_or_name: Table id or display name.
            name: Name of the new field.
            type: Airtable field type enum.
            description: Optional field description.
            options: Type-specific options.

        Returns:
            The created Field schema.
        """
        try:
            base = self._resolve_base(base_id)
            if base is None:
                return self._permissions_refusal()
            table = self._resolve_table(base, table_id_or_name)
            if table is None:
                return self._permissions_refusal()
            if not isinstance(name, str) or not name.strip():
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "Field name is required")
            if not isinstance(type, str) or type not in _CREATABLE_FIELD_TYPES:
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "Unsupported field type: {}".format(type))
            if any(f.name == name for f in table.fields):
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "A field named {} already exists".format(name))
            if description is not None and not isinstance(description, str):
                raise _ApiError("INVALID_REQUEST_UNKNOWN", "Field description must be a string or null")
            reservations = {}
            opts = self._normalize_field_options(base, type, options, reservations)
            field = FieldSchema(id=self._next_id("fld"), name=name, description=description, type=type, options=opts)
            table.fields.append(field)
            self._recompute_all()
            return self._field_schema(field)
        except _ApiError as e:
            return self._refusal(e)


DATABASE_SCHEMA = [View, FieldSchema, Record, Table, Base, PersonalPlannerState]


def advance(state: dict, new_time: str) -> dict:
    """Advance the workspace clock and recompute time-dependent formulas."""
    planner = PersonalPlanner(state)
    planner.config.current_time = new_time
    planner._recompute_all()
    return planner.config.model_dump(mode="json")


TOOL_CLASS = PersonalPlanner
