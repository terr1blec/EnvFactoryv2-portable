"""FormulaBook - Harborline Mutual's live reserve workbook service for workbook Q2R26.

The model steward's single mutable workbook head, immutable digest-bound revisions,
a real formula parser/evaluator with dependency tracking and cycle detection, two
approved edit sets, bounded range pages, revision diffs and fresh verification receipts.
"""

import hashlib
import math
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

WORKBOOK_ID = "Q2R26"
WORKBOOK_TITLE = "Q2-2026 Reserve Roll"
OPENING_REVISION = "R1042"
OPENING_DIGEST = (
    "sha256:5b7a1c9e4d2f8076a3c6e1b9f0d4a7c2e8b5f3a1c6d9e2b7f4a8c0d1e5b9f2a7"
)
ACTOR_ID = "HML-STEWARD-01"
APPROVAL_ID = "CHG-8841"
OPENING_ISSUED_AT = "2026-06-30T21:00:00Z"
OPENING_TIME = "2026-07-20T14:00:00+00:00"

SHEET_LAYOUT = [
    ("Inputs", 96, "A1:C97"),
    ("Rates", 128, "A1:C129"),
    ("Reserve", 1000, "A1:H1001"),
    ("Summary", 24, "A1:F25"),
]
SHEET_NAMES = frozenset(name for name, _count, _used in SHEET_LAYOUT)
DATA_ROW_COUNT = sum(count for _name, count, _used in SHEET_LAYOUT)

_NUM = "NUMBER"
_TEXT = "TEXT"
_ERR = "ERROR"
_EMPTY = "EMPTY"

ERROR_CODES = ("#REF!", "CYCLE", "STALE_CACHE", "OK")
MAX_PAGE_LIMIT = 200
MAX_VERIFY_CELLS = 200

# ---------------------------------------------------------------------------
# Pydantic state models
# ---------------------------------------------------------------------------


class SheetRecord(BaseModel):
    name: str = Field(description="Materialized sheet name.")
    data_row_count: int = Field(description="Data rows below the header row.")
    used_range: str = Field(description="A1 used range including the header row.")


class CellRecord(BaseModel):
    sheet: str = Field(description="Owning materialized sheet name.")
    cell: str = Field(description="A1 coordinate within the sheet.")
    kind: Literal["CONSTANT", "FORMULA"] = "CONSTANT"
    formula: Optional[str] = None
    cached_number: Optional[float] = None
    cached_text: Optional[str] = None
    cached_type: Literal["NUMBER", "TEXT", "ERROR"] = "NUMBER"
    error_code: Literal["#REF!", "CYCLE", "STALE_CACHE", "OK"] = "OK"
    value_digest: str = ""
    calc_round: int = 0


class RevisionRecord(BaseModel):
    revision: str
    revision_digest: str
    base_revision: Optional[str] = None
    base_digest: Optional[str] = None
    edit_set_id: Optional[str] = None
    approval_id: Optional[str] = None
    actor_id: Optional[str] = None
    issued_at: str
    calculation_status: Literal["COMPLETE", "PARTIAL"] = "COMPLETE"
    receipt_id: Optional[str] = None


class EditSetChange(BaseModel):
    sheet: str
    cell: str
    before: Union[float, str]
    after: Union[float, str]


class EditSetRecord(BaseModel):
    edit_set_id: str
    approval_id: str
    requires_base_revision: str
    changes: List[EditSetChange] = Field(default_factory=list)
    applied_in_revision: Optional[str] = None


class ReceiptCellChange(BaseModel):
    sheet: str
    cell: str
    before: Union[float, str]
    after: Union[float, str]


class ErrorCell(BaseModel):
    sheet: str
    cell: str
    error_code: Literal["#REF!", "CYCLE", "STALE_CACHE", "OK"]


class DeferredCell(BaseModel):
    sheet: str
    cell: str


class CalculationSummary(BaseModel):
    status: Literal["COMPLETE", "PARTIAL"] = "COMPLETE"
    cells_evaluated: int = 0
    cells_deferred: List[DeferredCell] = Field(default_factory=list)


class VerifiedCell(BaseModel):
    sheet: str
    cell: str
    value_type: Literal["NUMBER", "TEXT", "ERROR"] = "NUMBER"
    value: Optional[float] = None
    value_text: Optional[str] = None
    error_code: Literal["#REF!", "CYCLE", "STALE_CACHE", "OK"] = "OK"
    checked_at: str = ""


class UnaffectedCell(BaseModel):
    sheet: str
    cell: str
    value_type: Literal["NUMBER", "TEXT", "ERROR"] = "NUMBER"
    value: Optional[float] = None
    value_text: Optional[str] = None
    error_code: Literal["#REF!", "CYCLE", "STALE_CACHE", "OK"] = "OK"
    matches_opening: bool = True
    checked_at: str = ""


class ReceiptRecord(BaseModel):
    receipt_id: str
    receipt_type: Literal["EDIT", "VERIFICATION"] = "EDIT"
    revision: str
    revision_digest: str
    base_revision: Optional[str] = None
    base_digest: Optional[str] = None
    edit_set_id: Optional[str] = None
    approval_id: Optional[str] = None
    actor_id: Optional[str] = None
    changed_cells: List[ReceiptCellChange] = Field(default_factory=list)
    error_cells: List[ErrorCell] = Field(default_factory=list)
    calculation: Optional[CalculationSummary] = None
    truncated: bool = False
    next_offset: Optional[int] = None
    issued_at: Optional[str] = None
    observed_at: Optional[str] = None
    target_range: Optional[str] = None
    verification_mode: Optional[Literal["FRESH"]] = None
    verified_cells: List[VerifiedCell] = Field(default_factory=list)
    unaffected_cells: List[UnaffectedCell] = Field(default_factory=list)
    error_count: Optional[int] = None
    recorded_error_count: Optional[int] = None
    recorded_error_cells: List[ErrorCell] = Field(default_factory=list)
    checked_at: Optional[str] = None


# ---------------------------------------------------------------------------
# A1 helpers
# ---------------------------------------------------------------------------

_CELL_RE = re.compile(r"^([A-Za-z]{1,3})(\d+)$")
_RANGE_RE = re.compile(
    r"^(?P<sheet>[A-Za-z_][A-Za-z0-9_]*)!"
    r"(?P<c1>\$?[A-Za-z]{1,3}\$?\d+)"
    r"(?::(?P<c2>\$?[A-Za-z]{1,3}\$?\d+))?$"
)
_REF_RE = re.compile(
    r"(?:(?P<sheet>[A-Za-z_][A-Za-z0-9_]*)!)?"
    r"(?P<c1>\$?[A-Za-z]{1,3}\$?\d+)"
    r"(?::(?P<c2>\$?[A-Za-z]{1,3}\$?\d+))?"
)


def _norm_cell(cell):
    return str(cell).replace("$", "").upper()


def _parse_a1(cell):
    match = _CELL_RE.match(_norm_cell(cell))
    if not match:
        raise ValueError("invalid A1 coordinate %r" % (cell,))
    letters, row = match.group(1), int(match.group(2))
    col = 0
    for ch in letters.upper():
        col = col * 26 + (ord(ch) - 64)
    if row < 1 or col < 1:
        raise ValueError("invalid A1 coordinate %r" % (cell,))
    return col, row


def _col_letters(idx):
    out = ""
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        out = chr(65 + rem) + out
    return out


def _sort_key(sheet, cell):
    col, row = _parse_a1(cell)
    return (sheet, row, col)


def _key_sort_key(key):
    sheet, cell = key.split("!", 1)
    return _sort_key(sheet, cell)


def _err(code, message, field=None):
    body = {"code": code, "message": message}
    if field:
        body["field"] = field
    return {"error": body}


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _dec(value):
    if value is None:
        return Decimal(0)
    return Decimal(repr(float(value)))


# ---------------------------------------------------------------------------
# Formula parser (closed grammar)
# ---------------------------------------------------------------------------


class FormulaError(ValueError):
    pass


_AST_CACHE = {}


def _tokenize(src):
    tokens = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        if ch.isspace():
            i += 1
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and src[i + 1].isdigit()):
            j = i
            while j < n and (src[j].isdigit() or src[j] == "."):
                j += 1
            tokens.append(("num", src[i:j]))
            i = j
            continue
        if ch.isalpha() or ch == "$":
            match = _REF_RE.match(src, i)
            if match:
                tokens.append(
                    ("ref", (match.group("sheet"), match.group("c1"), match.group("c2")))
                )
                i = match.end()
                continue
            if ch.isalpha():
                j = i
                while j < n and (src[j].isalnum() or src[j] == "_"):
                    j += 1
                word = src[i:j]
                k = j
                while k < n and src[k].isspace():
                    k += 1
                if k < n and src[k] == "(":
                    tokens.append(("func", word.upper()))
                    i = k + 1
                    continue
            raise FormulaError("unexpected token at position %d" % i)
        if ch in "+-*/(),":
            tokens.append(("op", ch))
            i += 1
            continue
        raise FormulaError("unexpected character %r" % ch)
    return tokens


def _parse_formula(text):
    src = str(text).strip()
    if not src.startswith("="):
        raise FormulaError("formula must start with '='")
    tokens = _tokenize(src[1:])
    pos = [0]

    def peek():
        if pos[0] < len(tokens):
            return tokens[pos[0]]
        return (None, None)

    def advance():
        tok = peek()
        pos[0] += 1
        return tok

    def parse_expr():
        node = parse_term()
        while peek()[0] == "op" and peek()[1] in ("+", "-"):
            op = advance()[1]
            node = ("bin", op, node, parse_term())
        return node

    def parse_term():
        node = parse_unary()
        while peek()[0] == "op" and peek()[1] in ("*", "/"):
            op = advance()[1]
            node = ("bin", op, node, parse_unary())
        return node

    def parse_unary():
        if peek()[0] == "op" and peek()[1] == "-":
            advance()
            return ("neg", parse_unary())
        if peek()[0] == "op" and peek()[1] == "+":
            advance()
            return parse_unary()
        return parse_primary()

    def parse_primary():
        kind, val = peek()
        if kind == "num":
            advance()
            return ("num", Decimal(val))
        if kind == "ref":
            advance()
            sheet, c1, c2 = val
            if c2 is not None:
                return ("range", sheet, c1, c2)
            return ("ref", sheet, c1)
        if kind == "func":
            advance()
            name = val
            if name not in ("ROUND", "SUM"):
                raise FormulaError("unsupported function %s" % name)
            if peek() == ("op", ")"):
                raise FormulaError("empty argument list for %s" % name)
            args = []
            while True:
                args.append(parse_expr())
                if peek() == ("op", ","):
                    advance()
                    continue
                break
            if peek() != ("op", ")"):
                raise FormulaError("expected ')' after arguments")
            advance()
            if name == "ROUND" and len(args) != 2:
                raise FormulaError("ROUND takes exactly two arguments")
            return ("func", name, tuple(args))
        if kind == "op" and val == "(":
            advance()
            node = parse_expr()
            if peek() != ("op", ")"):
                raise FormulaError("expected ')'")
            advance()
            return node
        raise FormulaError("unexpected end of formula")

    node = parse_expr()
    if pos[0] != len(tokens):
        raise FormulaError("unexpected trailing tokens")
    return node


def _get_ast(formula):
    cached = _AST_CACHE.get(formula)
    if cached is not None:
        return cached
    ast = _parse_formula(formula)
    _AST_CACHE[formula] = ast
    return ast


def _expand_range(sheet, c1, c2):
    col1, row1 = _parse_a1(c1)
    col2, row2 = _parse_a1(c2)
    r_lo, r_hi = sorted((row1, row2))
    c_lo, c_hi = sorted((col1, col2))
    if (r_hi - r_lo + 1) * (c_hi - c_lo + 1) > 100000:
        raise FormulaError("range too large")
    out = []
    for r in range(r_lo, r_hi + 1):
        for c in range(c_lo, c_hi + 1):
            out.append("%s!%s%d" % (sheet, _col_letters(c), r))
    return out


def _collect_refs(node, default_sheet, out, seen):
    kind = node[0]
    if kind == "ref":
        sheet = node[1] or default_sheet
        key = "%s!%s" % (sheet, _norm_cell(node[2]))
        if key not in seen:
            seen.add(key)
            out.append(key)
    elif kind == "range":
        sheet = node[1] or default_sheet
        for key in _expand_range(sheet, node[2], node[3]):
            if key not in seen:
                seen.add(key)
                out.append(key)
    elif kind == "neg":
        _collect_refs(node[1], default_sheet, out, seen)
    elif kind == "bin":
        _collect_refs(node[2], default_sheet, out, seen)
        _collect_refs(node[3], default_sheet, out, seen)
    elif kind == "func":
        for arg in node[2]:
            _collect_refs(arg, default_sheet, out, seen)


# ---------------------------------------------------------------------------
# Evaluator
# ---------------------------------------------------------------------------


def _eval_node(node, default_sheet, cells, resolve, stack):
    kind = node[0]
    if kind == "num":
        return (_NUM, node[1], "OK")
    if kind == "ref":
        sheet = node[1] or default_sheet
        return resolve("%s!%s" % (sheet, _norm_cell(node[2])), stack)
    if kind == "range":
        return (_ERR, None, "#REF!")
    if kind == "neg":
        val = _eval_node(node[1], default_sheet, cells, resolve, stack)
        if val[0] == _ERR:
            return val
        if val[0] == _EMPTY:
            return (_NUM, Decimal(0), "OK")
        if val[0] != _NUM:
            return (_ERR, None, "#REF!")
        return (_NUM, -val[1], "OK")
    if kind == "bin":
        left = _eval_node(node[2], default_sheet, cells, resolve, stack)
        if left[0] == _ERR:
            return left
        right = _eval_node(node[3], default_sheet, cells, resolve, stack)
        if right[0] == _ERR:
            return right
        if left[0] == _TEXT or right[0] == _TEXT:
            return (_ERR, None, "#REF!")
        lv = Decimal(0) if left[0] == _EMPTY else left[1]
        rv = Decimal(0) if right[0] == _EMPTY else right[1]
        op = node[1]
        if op == "+":
            return (_NUM, lv + rv, "OK")
        if op == "-":
            return (_NUM, lv - rv, "OK")
        if op == "*":
            return (_NUM, lv * rv, "OK")
        if rv == 0:
            return (_ERR, None, "#REF!")
        return (_NUM, lv / rv, "OK")
    if kind == "func":
        name = node[1]
        args = node[2]
        if name == "SUM":
            total = Decimal(0)
            for arg in args:
                if arg[0] == "range":
                    sheet = arg[1] or default_sheet
                    try:
                        keys = _expand_range(sheet, arg[2], arg[3])
                    except (FormulaError, ValueError):
                        return (_ERR, None, "#REF!")
                    for key in keys:
                        val = resolve(key, stack)
                        if val[0] == _ERR:
                            return val
                        if val[0] == _NUM:
                            total += val[1]
                else:
                    val = _eval_node(arg, default_sheet, cells, resolve, stack)
                    if val[0] == _ERR:
                        return val
                    if val[0] == _NUM:
                        total += val[1]
            return (_NUM, total, "OK")
        val = _eval_node(args[0], default_sheet, cells, resolve, stack)
        if val[0] == _ERR:
            return val
        digs = _eval_node(args[1], default_sheet, cells, resolve, stack)
        if digs[0] == _ERR:
            return digs
        if val[0] != _NUM or digs[0] != _NUM:
            return (_ERR, None, "#REF!")
        try:
            quantum = Decimal(1).scaleb(-int(digs[1]))
            return (_NUM, val[1].quantize(quantum, rounding=ROUND_HALF_UP), "OK")
        except (InvalidOperation, ValueError):
            return (_ERR, None, "#REF!")
    return (_ERR, None, "#REF!")


def _evaluate_revision(cells, sheet_names):
    """Freshly evaluate every populated cell from formulas and constants."""
    memo = {}
    cycles = set()

    def resolve(key, stack):
        sheet = key.split("!", 1)[0]
        if sheet not in sheet_names:
            return (_ERR, None, "#REF!")
        if key in memo:
            return memo[key]
        if key in stack:
            idx = len(stack) - 1 - stack[::-1].index(key)
            for member in stack[idx:]:
                cycles.add(member)
            return (_NUM, Decimal(0), "CYCLE")
        rec = cells.get(key)
        if rec is None:
            memo[key] = (_EMPTY, None, "OK")
            return memo[key]
        if rec.kind == "CONSTANT":
            if rec.cached_type == "TEXT":
                res = (_TEXT, rec.cached_text or "", "OK")
            elif rec.cached_type == "ERROR":
                res = (_ERR, None, rec.error_code)
            else:
                res = (_NUM, _dec(rec.cached_number), "OK")
            memo[key] = res
            return res
        try:
            ast = _get_ast(rec.formula or "")
        except FormulaError:
            memo[key] = (_ERR, None, "#REF!")
            return memo[key]
        stack.append(key)
        try:
            res = _eval_node(ast, rec.sheet, cells, resolve, stack)
        finally:
            stack.pop()
        if key in cycles:
            res = (_NUM, Decimal(0), "CYCLE")
        memo[key] = res
        return res

    for key in list(cells.keys()):
        resolve(key, [])
    return memo


def _build_graph(cells, sheet_names):
    precedents = {}
    dependents = {}
    for key, rec in cells.items():
        if rec.kind != "FORMULA" or not rec.formula:
            continue
        try:
            ast = _get_ast(rec.formula)
        except FormulaError:
            precedents[key] = []
            continue
        out = []
        seen = set()
        _collect_refs(ast, rec.sheet, out, seen)
        precedents[key] = out
        for ref in out:
            dependents.setdefault(ref, []).append(key)
    for ref in dependents:
        dependents[ref] = sorted(set(dependents[ref]), key=_key_sort_key)
    return precedents, dependents


def _find_cycles(precedents, nodes):
    node_set = set(nodes)
    adj = {}
    for node in nodes:
        adj[node] = [p for p in precedents.get(node, []) if p in node_set]
    visited = set()
    order = []
    for start in nodes:
        if start in visited:
            continue
        visited.add(start)
        stack = [(start, 0)]
        while stack:
            cur, idx = stack[-1]
            nbrs = adj[cur]
            advanced = False
            while idx < len(nbrs):
                nxt = nbrs[idx]
                idx += 1
                if nxt not in visited:
                    visited.add(nxt)
                    stack[-1] = (cur, idx)
                    stack.append((nxt, 0))
                    advanced = True
                    break
            if not advanced:
                stack[-1] = (cur, idx)
                order.append(cur)
                stack.pop()
    reverse = {node: [] for node in nodes}
    for node in nodes:
        for prev in adj[node]:
            reverse[prev].append(node)
    comp_id = {}
    comps = []
    for start in reversed(order):
        if start in comp_id:
            continue
        cid = len(comps)
        members = []
        stack = [start]
        comp_id[start] = cid
        while stack:
            cur = stack.pop()
            members.append(cur)
            for nxt in reverse[cur]:
                if nxt not in comp_id:
                    comp_id[nxt] = cid
                    stack.append(nxt)
        comps.append(members)
    groups = []
    for members in comps:
        if len(members) > 1:
            groups.append(sorted(members, key=_key_sort_key))
        elif members and members[0] in adj.get(members[0], []):
            groups.append(members)
    groups.sort(key=lambda group: group[0])
    return groups


def _reaches(start, precedents, targets):
    seen = set()
    stack = list(precedents.get(start, []))
    while stack:
        cur = stack.pop()
        if cur in targets:
            return True
        if cur in seen:
            continue
        seen.add(cur)
        stack.extend(precedents.get(cur, []))
    return False


def _transitive_dependents(start, dependents):
    seen = set()
    stack = list(dependents.get(start, []))
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        stack.extend(dependents.get(cur, []))
    return seen


# ---------------------------------------------------------------------------
# Digests
# ---------------------------------------------------------------------------


def _cell_line(rec):
    return "|".join(
        [
            rec.sheet,
            rec.cell,
            rec.kind,
            rec.formula or "",
            "" if rec.cached_number is None else repr(float(rec.cached_number)),
            "" if rec.cached_text is None else rec.cached_text,
            rec.cached_type,
            rec.error_code,
        ]
    )


def _cell_digest_from(rec):
    return "sha256:" + hashlib.sha256(_cell_line(rec).encode("utf-8")).hexdigest()


def _revision_digest(records):
    lines = [(_sort_key(rec.sheet, rec.cell), _cell_line(rec)) for rec in records]
    lines.sort(key=lambda item: item[0])
    digest = hashlib.sha256()
    for _key, line in lines:
        digest.update(line.encode("utf-8"))
        digest.update(b"\n")
    return "sha256:" + digest.hexdigest()


def _write_value(rec, value, calc_round):
    kind, val, code = value
    if kind == _NUM:
        rec.cached_number = float(val)
        rec.cached_text = None
        rec.cached_type = "NUMBER"
    elif kind == _TEXT:
        rec.cached_number = None
        rec.cached_text = str(val)
        rec.cached_type = "TEXT"
    elif kind == _ERR:
        rec.cached_number = None
        rec.cached_text = code
        rec.cached_type = "ERROR"
    else:
        rec.cached_number = None
        rec.cached_text = None
        rec.cached_type = "NUMBER"
    rec.error_code = code
    rec.calc_round = calc_round
    rec.value_digest = _cell_digest_from(rec)


# ---------------------------------------------------------------------------
# Opening fixture construction
# ---------------------------------------------------------------------------


def _opening_cell_map():
    inner = {}

    def put_const(sheet, cell, number=None, text=None):
        inner["%s!%s" % (sheet, cell)] = CellRecord(
            sheet=sheet,
            cell=cell,
            kind="CONSTANT",
            cached_number=None if number is None else float(number),
            cached_text=text,
            cached_type="NUMBER" if number is not None else "TEXT",
            calc_round=1,
        )

    def put_formula(sheet, cell, formula):
        inner["%s!%s" % (sheet, cell)] = CellRecord(
            sheet=sheet,
            cell=cell,
            kind="FORMULA",
            formula=formula,
            cached_type="NUMBER",
            calc_round=1,
        )

    # Inputs A1:C97 (header + 96 data rows).
    put_const("Inputs", "A1", text="Input")
    put_const("Inputs", "B1", text="Unit")
    put_const("Inputs", "C1", text="Value")
    for row in range(2, 98):
        put_const("Inputs", "A%d" % row, text="INPUT-%03d" % row)
        if row == 44:
            value = 0.031
        elif row == 45:
            value = 0.029
        else:
            value = round(0.0100 + 0.0001 * (row - 2), 6)
        put_const("Inputs", "C%d" % row, number=value)

    # Rates A1:C129 (header + 128 data rows).
    put_const("Rates", "A1", text="Rate")
    put_const("Rates", "B1", text="Base")
    put_const("Rates", "C1", text="Ceded")
    repair_amounts = {
        101: 12500,
        102: 11300,
        103: 9800,
        104: 14200,
        105: 8900,
        106: 10600,
        107: 7400,
        108: 6900,
    }
    for row in range(2, 130):
        put_const("Rates", "A%d" % row, text="RATE-%03d" % row)
        base = round(0.0500 + 0.0001 * row, 6)
        ceded = round(0.0100 + 0.0001 * row, 6)
        if row == 12:
            base, ceded = 0.0725, 0.0180
        elif row == 94:
            base, ceded = 0.0625, 0.0150
        put_const("Rates", "B%d" % row, number=base)
        if row in repair_amounts:
            put_const("Rates", "C%d" % row, number=float(repair_amounts[row]))
        else:
            put_const("Rates", "C%d" % row, number=ceded)

    # Reserve A1:H1001 (header + 1,000 cross-sheet formula rows).
    headers = [
        "Policy Id",
        "Segment",
        "Status",
        "Gross Reserve",
        "Ceded Reserve",
        "Exposure",
        "Limit",
        "Note",
    ]
    for offset, label in enumerate(headers):
        put_const("Reserve", "%s1" % _col_letters(offset + 1), text=label)
    for row in range(2, 1002):
        put_const("Reserve", "F%d" % row, number=100000 + 250 * (row - 2))
        if row == 812:
            put_formula("Reserve", "D812", "=ROUND(Reserve!E812*Rates!$B$94,0)")
            put_formula("Reserve", "E812", "=ROUND(Reserve!D812*Rates!$C$94,0)")
        else:
            put_formula(
                "Reserve",
                "D%d" % row,
                "=ROUND(Inputs!$C$44*Rates!$B$12*Reserve!F%d,0)" % row,
            )
            put_formula(
                "Reserve",
                "E%d" % row,
                "=ROUND(Reserve!D%d*Rates!$C$12,0)" % row,
            )

    # Summary A1:F25 (header + canonical band F15:F20).
    summary_headers = ["Metric", "Unit", "Value", "Q1", "Q2", "Amount"]
    for offset, label in enumerate(summary_headers):
        put_const("Summary", "%s1" % _col_letters(offset + 1), text=label)
    labels = {
        15: "Gross reserve",
        16: "Ceded reserve",
        17: "Legacy total",
        18: "Net reserve",
        19: "Ceded ratio",
        20: "Materiality",
    }
    for row, label in labels.items():
        put_const("Summary", "A%d" % row, text=label)
    put_formula("Summary", "F15", "=SUM(Reserve!D2:D1001)")
    put_formula("Summary", "F16", "=SUM(Reserve!E2:E1001)")
    put_formula("Summary", "F17", "=SUM(LegacyRates!B2:B9)+Reserve!D44")
    put_formula("Summary", "F18", "=Summary!F15-Summary!F16")
    put_formula("Summary", "F19", "=ROUND(Rates!$C$12/Rates!$B$12,6)")
    put_const("Summary", "F20", number=475000)

    values = _evaluate_revision(inner, SHEET_NAMES)
    for key, rec in inner.items():
        value = values.get(key)
        if value is not None:
            _write_value(rec, value, 1)

    # Opening fixture: F18 keeps a plausible pre-edit cached value, unclassified.
    net = inner["Summary!F18"]
    net.cached_number = 496320.0
    net.cached_text = None
    net.cached_type = "NUMBER"
    net.error_code = "OK"
    net.value_digest = _cell_digest_from(net)

    return {"%s::%s" % (OPENING_REVISION, key): rec for key, rec in inner.items()}


def _default_sheets():
    return {
        name: SheetRecord(name=name, data_row_count=count, used_range=used)
        for name, count, used in SHEET_LAYOUT
    }


def _default_edit_sets():
    return {
        "ES-2026-0720-A": EditSetRecord(
            edit_set_id="ES-2026-0720-A",
            approval_id=APPROVAL_ID,
            requires_base_revision="R1042",
            changes=[
                EditSetChange(
                    sheet="Inputs", cell="C44", before=0.031, after=0.0325
                )
            ],
        ),
        "ES-2026-0720-B": EditSetRecord(
            edit_set_id="ES-2026-0720-B",
            approval_id=APPROVAL_ID,
            requires_base_revision="R1043",
            changes=[
                EditSetChange(
                    sheet="Summary",
                    cell="F17",
                    before="=SUM(LegacyRates!B2:B9)+Reserve!D44",
                    after="=SUM(Rates!$C$101:$C$108)",
                ),
                EditSetChange(
                    sheet="Reserve",
                    cell="D812",
                    before="=ROUND(Reserve!E812*Rates!$B$94,0)",
                    after="=ROUND(Reserve!F812*Rates!$B$94,0)",
                ),
            ],
        ),
    }


def _default_revisions():
    return {
        OPENING_REVISION: RevisionRecord(
            revision=OPENING_REVISION,
            revision_digest=OPENING_DIGEST,
            base_revision=None,
            base_digest=None,
            edit_set_id=None,
            approval_id=None,
            actor_id=None,
            issued_at=OPENING_ISSUED_AT,
            calculation_status="COMPLETE",
            receipt_id=None,
        )
    }


def _default_cells():
    return _opening_cell_map()


class MainModel(BaseModel):
    workbook_id: str = WORKBOOK_ID
    title: str = WORKBOOK_TITLE
    current_revision: str = OPENING_REVISION
    current_digest: str = OPENING_DIGEST
    calculation_mode: Literal["AUTOMATIC", "MANUAL"] = "AUTOMATIC"
    iterative_calculation: bool = False
    data_row_count: int = DATA_ROW_COUNT
    actor_id: str = ACTOR_ID
    approval_id: str = APPROVAL_ID
    current_time: str = OPENING_TIME
    sheets: Dict[str, SheetRecord] = Field(default_factory=_default_sheets)
    edit_sets: Dict[str, EditSetRecord] = Field(default_factory=_default_edit_sets)
    revisions: Dict[str, RevisionRecord] = Field(default_factory=_default_revisions)
    cells: Dict[str, CellRecord] = Field(default_factory=_default_cells)
    receipts: Dict[str, ReceiptRecord] = Field(default_factory=dict)


AUTHORING_POLICY = {
    "seed": ["/sheets", "/edit_sets"],
    "advance": [],
    "protected": [
        "/workbook_id",
        "/title",
        "/current_revision",
        "/current_digest",
        "/current_time",
        "/data_row_count",
        "/calculation_mode",
        "/iterative_calculation",
        "/cells/*/sheet",
        "/cells/*/cell",
        "/revisions/*/revision_digest",
    ],
    "collections": {
        "/revisions": {"key": "revision"},
        "/receipts": {"key": "receipt_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance: inventory, revision chain and cell links."""
    if after.get("workbook_id") != WORKBOOK_ID:
        raise ValueError("workbook_id must remain Q2R26")
    sheets = after.get("sheets") or {}
    for name, count, used in SHEET_LAYOUT:
        rec = sheets.get(name)
        if not isinstance(rec, dict):
            raise ValueError("sheets/%s must stay materialized with data_row_count %d" % (name, count))
        if rec.get("data_row_count") != count or rec.get("used_range") != used:
            raise ValueError(
                "sheets/%s must keep data_row_count %d and used_range %s" % (name, count, used)
            )
    revisions = after.get("revisions") or {}
    before_revisions = before.get("revisions") or {}
    for rev_id, prev in before_revisions.items():
        cur = revisions.get(rev_id)
        if not isinstance(cur, dict):
            raise ValueError("revisions/%s is committed history and cannot be removed" % rev_id)
        if cur.get("revision_digest") != prev.get("revision_digest"):
            raise ValueError("revisions/%s/revision_digest is immutable" % rev_id)
    for rev_id, rec in revisions.items():
        base = rec.get("base_revision")
        if base:
            base_rec = revisions.get(base)
            if not isinstance(base_rec, dict):
                raise ValueError("revisions/%s/base_revision %s is not stored" % (rev_id, base))
            if rec.get("base_digest") != base_rec.get("revision_digest"):
                raise ValueError(
                    "revisions/%s/base_digest must equal the digest of %s" % (rev_id, base)
                )
    before_cells = before.get("cells") or {}
    for key, cell in (after.get("cells") or {}).items():
        if key in before_cells:
            continue
        rev = key.split("::", 1)[0]
        if rev not in revisions:
            raise ValueError("cells/%s references unknown revision %s" % (key, rev))
        if cell.get("error_code") not in ERROR_CODES:
            raise ValueError(
                "cells/%s/error_code %r is not one of %s"
                % (key, cell.get("error_code"), ", ".join(ERROR_CODES))
            )
    for receipt_id, rec in (after.get("receipts") or {}).items():
        if rec.get("revision") not in revisions:
            raise ValueError(
                "receipts/%s/revision must name a stored revision" % receipt_id
            )


class FormulaBook:
    """Harborline Mutual model steward's live Q2R26 reserve workbook service."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------

    def _inner_cells(self, revision):
        prefix = revision + "::"
        out = {}
        for key, rec in self.config.cells.items():
            if key.startswith(prefix):
                out["%s!%s" % (rec.sheet, rec.cell)] = rec
        return out

    def _check_revision(self, revision, revision_digest):
        if not isinstance(revision, str) or not revision:
            return _err("INVALID_ARGUMENT", "revision must be a non-empty string", "revision")
        if not isinstance(revision_digest, str) or not revision_digest:
            return _err(
                "STALE_EVIDENCE",
                "revision_digest is required; a revision id alone is stale evidence",
                "revision_digest",
            )
        rec = self.config.revisions.get(revision)
        if rec is None:
            return _err(
                "STALE_EVIDENCE",
                "revision %s does not exist in workbook %s" % (revision, WORKBOOK_ID),
                "revision",
            )
        if rec.revision_digest != revision_digest:
            return _err(
                "STALE_EVIDENCE",
                "revision_digest does not match the stored digest for revision %s" % revision,
                "revision_digest",
            )
        return rec

    def _page(self, items, offset, limit):
        total = len(items)
        start = min(offset, total)
        end = min(start + limit, total)
        page = items[start:end]
        truncated = end < total
        return page, total, truncated, (end if truncated else None)

    def _edit_receipt_dict(self, receipt):
        body = {
            "workbook_id": WORKBOOK_ID,
            "receipt_id": receipt.receipt_id,
            "receipt_type": receipt.receipt_type,
            "revision": receipt.revision,
            "revision_digest": receipt.revision_digest,
            "base_revision": receipt.base_revision,
            "base_digest": receipt.base_digest,
            "edit_set_id": receipt.edit_set_id,
            "approval_id": receipt.approval_id,
            "actor_id": receipt.actor_id,
            "changed_cells": [c.model_dump() for c in receipt.changed_cells],
            "error_cells": [e.model_dump() for e in receipt.error_cells],
            "calculation": receipt.calculation.model_dump() if receipt.calculation else None,
            "truncated": receipt.truncated,
            "next_offset": receipt.next_offset,
            "issued_at": receipt.issued_at,
            "observed_at": receipt.observed_at,
        }
        body["is_current"] = receipt.revision_digest == self.config.current_digest
        body["superseded_by"] = (
            None if body["is_current"] else self.config.current_revision
        )
        return body

    def _verification_receipt_dict(self, receipt):
        body = {
            "workbook_id": WORKBOOK_ID,
            "receipt_id": receipt.receipt_id,
            "receipt_type": receipt.receipt_type,
            "revision": receipt.revision,
            "revision_digest": receipt.revision_digest,
            "target_range": receipt.target_range,
            "verification_mode": receipt.verification_mode,
            "verified_cells": [c.model_dump() for c in receipt.verified_cells],
            "unaffected_cells": [c.model_dump() for c in receipt.unaffected_cells],
            "error_count": receipt.error_count,
            "recorded_error_count": receipt.recorded_error_count,
            "recorded_error_cells": [e.model_dump() for e in receipt.recorded_error_cells],
            "truncated": receipt.truncated,
            "checked_at": receipt.checked_at,
        }
        body["is_current"] = receipt.revision_digest == self.config.current_digest
        body["superseded_by"] = (
            None if body["is_current"] else self.config.current_revision
        )
        return body

    def _value_entry(self, rec, value, checked_at):
        kind, val, code = value
        if kind == _NUM:
            return {
                "sheet": rec.sheet,
                "cell": rec.cell,
                "value_type": "NUMBER",
                "value": float(val),
                "value_text": None,
                "error_code": code,
                "checked_at": checked_at,
            }
        if kind == _TEXT:
            return {
                "sheet": rec.sheet,
                "cell": rec.cell,
                "value_type": "TEXT",
                "value": None,
                "value_text": str(val),
                "error_code": code,
                "checked_at": checked_at,
            }
        return {
            "sheet": rec.sheet,
            "cell": rec.cell,
            "value_type": "ERROR",
            "value": None,
            "value_text": code,
            "error_code": code,
            "checked_at": checked_at,
        }

    # ------------------------------------------------------------------
    # public tools
    # ------------------------------------------------------------------

    @tool
    def get_workbook_status(self) -> dict:
        """Report the live head of workbook Q2R26, its digest, sheet inventory, revision chain and approved edit sets.

        Read-only: mints no revision and no receipt and returns the same answer regardless of
        earlier calls. Use current_revision and current_digest as the join values for every other
        call, and read approved_change.edit_sets to learn the declared coordinates, before values
        and prerequisite base revision of the edit set to submit.

        Returns:
            dict: workbook_id, title, current_revision, current_digest, data_row_count, calculation
            settings and status, sheets with data_row_count and used_range, revisions in creation
            order with provenance and receipts, approved_change with both edit sets, and
            current_time.
        """
        head = self.config.revisions.get(self.config.current_revision)
        revisions = []
        for rec in self.config.revisions.values():
            revisions.append(
                {
                    "revision": rec.revision,
                    "revision_digest": rec.revision_digest,
                    "base_revision": rec.base_revision,
                    "base_digest": rec.base_digest,
                    "edit_set_id": rec.edit_set_id,
                    "approval_id": rec.approval_id,
                    "actor_id": rec.actor_id,
                    "issued_at": rec.issued_at,
                    "calculation_status": rec.calculation_status,
                    "receipt_id": rec.receipt_id,
                }
            )
        edit_sets = []
        for rec in self.config.edit_sets.values():
            edit_sets.append(
                {
                    "edit_set_id": rec.edit_set_id,
                    "requires_base_revision": rec.requires_base_revision,
                    "applied_in_revision": rec.applied_in_revision,
                    "changes": [c.model_dump() for c in rec.changes],
                }
            )
        return {
            "success": True,
            "workbook_id": self.config.workbook_id,
            "title": self.config.title,
            "current_revision": self.config.current_revision,
            "current_digest": self.config.current_digest,
            "data_row_count": self.config.data_row_count,
            "calculation": {
                "mode": self.config.calculation_mode,
                "iterative_calculation": self.config.iterative_calculation,
                "status": head.calculation_status if head else "COMPLETE",
            },
            "sheets": [
                {
                    "name": sheet.name,
                    "data_row_count": sheet.data_row_count,
                    "used_range": sheet.used_range,
                }
                for sheet in self.config.sheets.values()
            ],
            "revisions": revisions,
            "approved_change": {
                "approval_id": self.config.approval_id,
                "edit_sets": edit_sets,
            },
            "current_time": self.config.current_time,
        }

    @tool
    def apply_edit_set(
        self,
        edit_set_id: str,
        approval_id: str,
        base_revision: str,
        base_digest: str,
        changes: List[Dict[str, Union[float, str]]],
    ) -> dict:
        """Apply an approved edit set to the live workbook, recalculate and mint the next revision with its edit receipt.

        Args:
            edit_set_id: ES-2026-0720-A (Inputs!C44 0.031 -> 0.0325) or ES-2026-0720-B
                (Summary!F17 and Reserve!D812 repair formulas), as advertised by get_workbook_status.
            approval_id: the covering approval; only CHG-8841 is accepted.
            base_revision: revision the set is applied on top of; must be the current head
                (R1042 for ES-A, R1043 for ES-B).
            base_digest: digest read with base_revision; a mismatch is refused as BASE_STALE.
            changes: list of {sheet, cell, before, after}; before is a number for a constant cell
                or the verbatim formula text for a formula cell, after is the approved replacement.
                Reserve!E812 must never be submitted for ES-B.

        Returns:
            dict: the stored edit receipt with receipt_id (FB-ER-1043 or FB-ER-1044), revision,
            revision_digest, base_digest, changed_cells, error_cells, calculation summary and
            timestamps. Any refusal mints no revision, no receipt and leaves the head unchanged.
        """
        if not isinstance(edit_set_id, str) or not edit_set_id:
            return _err("INVALID_ARGUMENT", "edit_set_id must be a non-empty string", "edit_set_id")
        if not isinstance(approval_id, str) or not approval_id:
            return _err("INVALID_ARGUMENT", "approval_id must be a non-empty string", "approval_id")
        if not isinstance(base_revision, str) or not base_revision:
            return _err("INVALID_ARGUMENT", "base_revision must be a non-empty string", "base_revision")
        if not isinstance(base_digest, str) or not base_digest:
            return _err("BASE_STALE", "base_digest is required alongside base_revision", "base_digest")
        if not isinstance(changes, list):
            return _err("INVALID_ARGUMENT", "changes must be a list of {sheet, cell, before, after} objects", "changes")
        normalized = []
        for index, change in enumerate(changes):
            if not isinstance(change, dict):
                return _err("INVALID_ARGUMENT", "changes[%d] must be an object" % index, "changes")
            sheet = change.get("sheet")
            cell = change.get("cell")
            if not isinstance(sheet, str) or not sheet:
                return _err("INVALID_ARGUMENT", "changes[%d].sheet must be a non-empty string" % index, "changes")
            if not isinstance(cell, str) or not cell:
                return _err("INVALID_ARGUMENT", "changes[%d].cell must be a non-empty string" % index, "changes")
            if "before" not in change or "after" not in change:
                return _err("INVALID_ARGUMENT", "changes[%d] needs both before and after" % index, "changes")
            before = change["before"]
            after = change["after"]
            if not (isinstance(before, str) or _is_number(before)):
                return _err("INVALID_ARGUMENT", "changes[%d].before must be a number or formula text" % index, "changes")
            if not (isinstance(after, str) or _is_number(after)):
                return _err("INVALID_ARGUMENT", "changes[%d].after must be a number or formula text" % index, "changes")
            normalized.append({"sheet": sheet, "cell": _norm_cell(cell), "before": before, "after": after})

        edit_set = self.config.edit_sets.get(edit_set_id)
        if edit_set is None or approval_id != APPROVAL_ID or edit_set.approval_id != APPROVAL_ID:
            return _err(
                "SET_NOT_APPROVED",
                "edit_set_id %s is not declared and approval_id %s is not the approved change; only %s covers an edit set"
                % (edit_set_id, approval_id, APPROVAL_ID),
                "approval_id",
            )
        if edit_set.applied_in_revision is not None:
            return _err(
                "ALREADY_APPLIED",
                "edit set %s was already applied in revision %s and cannot be replayed"
                % (edit_set_id, edit_set.applied_in_revision),
                "edit_set_id",
            )
        if edit_set.requires_base_revision not in self.config.revisions:
            return _err(
                "PRECONDITION_REVISION_MISSING",
                "edit set %s requires revision %s, which does not exist yet; apply the prerequisite set first"
                % (edit_set_id, edit_set.requires_base_revision),
                "base_revision",
            )
        if base_revision != self.config.current_revision or base_digest != self.config.current_digest:
            return _err(
                "BASE_STALE",
                "base_revision %s with the supplied digest is not the current head %s; re-read get_workbook_status and resubmit"
                % (base_revision, self.config.current_revision),
                "base_digest",
            )
        if base_revision != edit_set.requires_base_revision:
            return _err(
                "BASE_STALE",
                "edit set %s must be applied on top of %s, not %s"
                % (edit_set_id, edit_set.requires_base_revision, base_revision),
                "base_revision",
            )

        base_cells = self._inner_cells(self.config.current_revision)
        for change in normalized:
            if change["sheet"] not in SHEET_NAMES:
                return _err(
                    "UNKNOWN_CELL",
                    "%s!%s does not resolve: sheet %s is not materialized in workbook %s"
                    % (change["sheet"], change["cell"], change["sheet"], WORKBOOK_ID),
                    "changes",
                )
            if "%s!%s" % (change["sheet"], change["cell"]) not in base_cells:
                return _err(
                    "UNKNOWN_CELL",
                    "%s!%s has no stored content in revision %s"
                    % (change["sheet"], change["cell"], self.config.current_revision),
                    "changes",
                )
        for change in normalized:
            rec = base_cells["%s!%s" % (change["sheet"], change["cell"])]
            if rec.kind == "FORMULA":
                if not isinstance(change["before"], str) or change["before"] != rec.formula:
                    return _err(
                        "BEFORE_MISMATCH",
                        "%s!%s before must be the stored formula %r"
                        % (change["sheet"], change["cell"], rec.formula),
                        "changes",
                    )
            else:
                if not _is_number(change["before"]) or float(change["before"]) != float(rec.cached_number or 0.0):
                    return _err(
                        "BEFORE_MISMATCH",
                        "%s!%s before must be the stored value %s"
                        % (change["sheet"], change["cell"], rec.cached_number),
                        "changes",
                    )
        for change in normalized:
            if isinstance(change["after"], str):
                try:
                    _get_ast(change["after"])
                except (FormulaError, ValueError) as exc:
                    return _err(
                        "FORMULA_UNPARSEABLE",
                        "%s!%s after formula could not be parsed: %s"
                        % (change["sheet"], change["cell"], exc),
                        "changes",
                    )

        declared = edit_set.changes
        if len(normalized) != len(declared):
            return _err(
                "DECLARATION_MISMATCH",
                "edit set %s declares %d changes but %d were submitted"
                % (edit_set_id, len(declared), len(normalized)),
                "changes",
            )
        for submitted, expect in zip(normalized, declared):
            if submitted["sheet"] != expect.sheet or submitted["cell"] != _norm_cell(expect.cell):
                return _err(
                    "DECLARATION_MISMATCH",
                    "submitted coordinate %s!%s is not the declared coordinate %s!%s"
                    % (submitted["sheet"], submitted["cell"], expect.sheet, expect.cell),
                    "changes",
                )
            if isinstance(expect.after, str):
                if not isinstance(submitted["after"], str) or submitted["after"] != expect.after:
                    return _err(
                        "DECLARATION_MISMATCH",
                        "%s!%s after must be the declared formula %r"
                        % (expect.sheet, expect.cell, expect.after),
                        "changes",
                    )
            else:
                if not _is_number(submitted["after"]) or float(submitted["after"]) != float(expect.after):
                    return _err(
                        "DECLARATION_MISMATCH",
                        "%s!%s after must be the declared value %s"
                        % (expect.sheet, expect.cell, expect.after),
                        "changes",
                    )

        new_revision = "R" + str(int(self.config.current_revision[1:]) + 1)
        new_round = int(new_revision[1:]) - 1041
        prefix = self.config.current_revision + "::"
        new_cells = {}
        for key, rec in self.config.cells.items():
            if key.startswith(prefix):
                copy = rec.model_copy()
                new_cells["%s::%s!%s" % (new_revision, rec.sheet, rec.cell)] = copy
        inner = {key.split("::", 1)[1]: rec for key, rec in new_cells.items()}

        changed_cells = []
        edited_keys = []
        for change in normalized:
            key = "%s!%s" % (change["sheet"], change["cell"])
            rec = inner[key]
            before_value = rec.formula if rec.kind == "FORMULA" else rec.cached_number
            if isinstance(change["after"], str):
                rec.kind = "FORMULA"
                rec.formula = change["after"]
                rec.cached_number = None
                rec.cached_text = None
                rec.cached_type = "NUMBER"
                rec.error_code = "OK"
                after_value = change["after"]
            else:
                rec.kind = "CONSTANT"
                rec.formula = None
                rec.cached_number = float(change["after"])
                rec.cached_text = None
                rec.cached_type = "NUMBER"
                rec.error_code = "OK"
                after_value = float(change["after"])
            rec.calc_round = new_round
            rec.value_digest = _cell_digest_from(rec)
            changed_cells.append(
                {"sheet": rec.sheet, "cell": rec.cell, "before": before_value, "after": after_value}
            )
            edited_keys.append(key)

        precedents, dependents = _build_graph(inner, SHEET_NAMES)
        cycle_groups = _find_cycles(precedents, list(inner.keys()))
        cycle_members = set()
        for group in cycle_groups:
            cycle_members.update(group)

        closure = set()
        stack = list(edited_keys)
        while stack:
            current = stack.pop()
            for dependent in dependents.get(current, []):
                if dependent not in closure:
                    closure.add(dependent)
                    stack.append(dependent)
        # The invalidated closure includes the edited cells themselves, so a declared
        # formula edit is always evaluated in the same pass that mints the revision.
        closure.update(edited_keys)

        deferred = set()
        if cycle_members:
            for key in closure:
                if key in cycle_members:
                    continue
                direct = any(p in cycle_members for p in precedents.get(key, []))
                if direct:
                    continue
                if _reaches(key, precedents, cycle_members):
                    deferred.add(key)

        to_evaluate = sorted(closure - deferred, key=_key_sort_key)
        fresh = _evaluate_revision(inner, SHEET_NAMES)
        evaluated = 0
        written = set(to_evaluate) | cycle_members
        for key in sorted(written, key=_key_sort_key):
            rec = inner.get(key)
            if rec is None or rec.kind != "FORMULA":
                continue
            value = fresh.get(key)
            if value is None:
                continue
            _write_value(rec, value, new_round)
            evaluated += 1
        for key in sorted(deferred, key=_key_sort_key):
            rec = inner.get(key)
            if rec is None:
                continue
            rec.error_code = "STALE_CACHE"
            rec.value_digest = _cell_digest_from(rec)

        error_cells = [
            {"sheet": rec.sheet, "cell": rec.cell, "error_code": rec.error_code}
            for rec in sorted(inner.values(), key=lambda r: _sort_key(r.sheet, r.cell))
            if rec.error_code != "OK"
        ]
        derived_digest = _revision_digest(inner.values())
        status = "PARTIAL" if (deferred or cycle_members) else "COMPLETE"
        receipt_id = "FB-ER-%s" % new_revision[1:]
        deferred_cells = [
            {"sheet": inner[key].sheet, "cell": inner[key].cell}
            for key in sorted(deferred, key=_key_sort_key)
        ]

        revision_record = RevisionRecord(
            revision=new_revision,
            revision_digest=derived_digest,
            base_revision=self.config.current_revision,
            base_digest=self.config.current_digest,
            edit_set_id=edit_set_id,
            approval_id=APPROVAL_ID,
            actor_id=ACTOR_ID,
            issued_at=self.config.current_time,
            calculation_status=status,
            receipt_id=receipt_id,
        )
        receipt = ReceiptRecord(
            receipt_id=receipt_id,
            receipt_type="EDIT",
            revision=new_revision,
            revision_digest=derived_digest,
            base_revision=self.config.current_revision,
            base_digest=self.config.current_digest,
            edit_set_id=edit_set_id,
            approval_id=APPROVAL_ID,
            actor_id=ACTOR_ID,
            changed_cells=[ReceiptCellChange(**item) for item in changed_cells],
            error_cells=[ErrorCell(**item) for item in error_cells],
            calculation=CalculationSummary(
                status=status,
                cells_evaluated=evaluated,
                cells_deferred=[DeferredCell(**item) for item in deferred_cells],
            ),
            truncated=False,
            next_offset=None,
            issued_at=self.config.current_time,
            observed_at=self.config.current_time,
        )

        self.config.cells.update(new_cells)
        self.config.revisions[new_revision] = revision_record
        self.config.receipts[receipt_id] = receipt
        edit_set.applied_in_revision = new_revision
        self.config.current_revision = new_revision
        self.config.current_digest = derived_digest
        return self._edit_receipt_dict(receipt)

    @tool
    def list_range_cells(
        self,
        revision: str,
        revision_digest: str,
        range: str,
        page_offset: int,
        page_limit: int,
    ) -> dict:
        """Read one bounded, digest-bound page of populated cells from a sheet-qualified A1 range.

        Args:
            revision: revision to read, R1042, R1043 or R1044, as returned by get_workbook_status
                or an edit receipt.
            revision_digest: sha256 digest stored for that revision; a revision id alone, an
                unknown revision or a mismatched digest is refused as STALE_EVIDENCE.
            range: sheet-qualified A1 range on one materialized sheet, for example Inputs!C44,
                Reserve!D812:E812 or Summary!F15:F20. An absent sheet such as LegacyRates is
                refused as UNKNOWN_SHEET, never answered with an empty page.
            page_offset: zero-based index of the first populated cell to return.
            page_limit: maximum populated cells in this page, 1 to 200.

        Returns:
            dict: workbook_id, revision, revision_digest, range, page_offset, page_limit, row_count
            for the full result, truncated and next_offset, and rows of sheet, cell, kind,
            formula_present, formula, cached_value, cached_text, cached_type, error_code,
            value_digest and calc_round. A short page is never evidence that coverage is complete.
        """
        if not _is_int(page_offset) or page_offset < 0:
            return _err("INVALID_ARGUMENT", "page_offset must be an integer >= 0", "page_offset")
        if not _is_int(page_limit) or page_limit < 1 or page_limit > MAX_PAGE_LIMIT:
            return _err(
                "INVALID_ARGUMENT",
                "page_limit must be an integer between 1 and %d" % MAX_PAGE_LIMIT,
                "page_limit",
            )
        if not isinstance(range, str) or not range:
            return _err("INVALID_ARGUMENT", "range must be a sheet-qualified A1 range", "range")
        revision_record = self._check_revision(revision, revision_digest)
        if isinstance(revision_record, dict):
            return revision_record
        match = _RANGE_RE.match(range.strip())
        if not match:
            return _err(
                "INVALID_ARGUMENT",
                "range %r must be a sheet-qualified A1 range such as Reserve!D812:E812" % range,
                "range",
            )
        sheet = match.group("sheet")
        if sheet not in self.config.sheets:
            return _err(
                "UNKNOWN_SHEET",
                "sheet %s is not materialized in workbook %s (present: %s)"
                % (sheet, WORKBOOK_ID, ", ".join(sorted(self.config.sheets))),
                "range",
            )
        try:
            col1, row1 = _parse_a1(match.group("c1"))
            if match.group("c2"):
                col2, row2 = _parse_a1(match.group("c2"))
            else:
                col2, row2 = col1, row1
        except ValueError as exc:
            return _err("INVALID_ARGUMENT", str(exc), "range")
        r_lo, r_hi = sorted((row1, row2))
        c_lo, c_hi = sorted((col1, col2))
        if (r_hi - r_lo + 1) * (c_hi - c_lo + 1) > 200000:
            return _err("RANGE_TOO_LARGE", "range %s covers too many cells for one page" % range, "range")
        inner = self._inner_cells(revision)
        found = []
        row = r_lo
        while row <= r_hi:
            col = c_lo
            while col <= c_hi:
                rec = inner.get("%s!%s%d" % (sheet, _col_letters(col), row))
                if rec is not None:
                    found.append(rec)
                col += 1
            row += 1
        page, total, truncated, next_offset = self._page(found, page_offset, page_limit)
        rows = []
        for rec in page:
            rows.append(
                {
                    "sheet": rec.sheet,
                    "cell": rec.cell,
                    "kind": rec.kind,
                    "formula_present": rec.kind == "FORMULA",
                    "formula": rec.formula,
                    "cached_value": rec.cached_number,
                    "cached_text": rec.cached_text,
                    "cached_type": rec.cached_type,
                    "error_code": rec.error_code,
                    "value_digest": rec.value_digest,
                    "calc_round": rec.calc_round,
                }
            )
        return {
            "success": True,
            "workbook_id": WORKBOOK_ID,
            "revision": revision,
            "revision_digest": revision_record.revision_digest,
            "range": range,
            "page_offset": page_offset,
            "page_limit": page_limit,
            "row_count": total,
            "truncated": truncated,
            "next_offset": next_offset,
            "rows": rows,
        }

    @tool
    def get_dependency_trace(
        self,
        revision: str,
        revision_digest: str,
        sheet: str,
        cell: str,
        page_offset: int,
        page_limit: int,
    ) -> dict:
        """Trace one cell's parsed precedents, transitive dependent count and cycle group at a revision.

        Args:
            revision: revision whose parsed dependency graph is traced (R1042, R1043 or R1044).
            revision_digest: digest of that revision; a mismatch is refused as STALE_EVIDENCE.
            sheet: materialized sheet of the traced cell, for example Summary or Reserve.
            cell: A1 coordinate of the traced cell, for example F17 or D812.
            page_offset: zero-based index of the first precedent to return.
            page_limit: maximum precedents in this page, 1 to 200.

        Returns:
            dict: the cell's formula and error_code, dependent_count, reaches_cycle with the
            cycle_group members it belongs to or reads through, and a bounded precedent page with
            row_count, truncated, next_offset and per-precedent resolved, cached_type, cached_value,
            cached_text and error_code.
        """
        if not _is_int(page_offset) or page_offset < 0:
            return _err("INVALID_ARGUMENT", "page_offset must be an integer >= 0", "page_offset")
        if not _is_int(page_limit) or page_limit < 1 or page_limit > MAX_PAGE_LIMIT:
            return _err(
                "INVALID_ARGUMENT",
                "page_limit must be an integer between 1 and %d" % MAX_PAGE_LIMIT,
                "page_limit",
            )
        if not isinstance(sheet, str) or not sheet:
            return _err("INVALID_ARGUMENT", "sheet must be a non-empty string", "sheet")
        if not isinstance(cell, str) or not cell:
            return _err("INVALID_ARGUMENT", "cell must be a non-empty A1 coordinate", "cell")
        revision_record = self._check_revision(revision, revision_digest)
        if isinstance(revision_record, dict):
            return revision_record
        if sheet not in self.config.sheets:
            return _err("UNKNOWN_SHEET", "sheet %s is not materialized in workbook %s" % (sheet, WORKBOOK_ID), "sheet")
        try:
            target = "%s!%s" % (sheet, _norm_cell(cell))
            _parse_a1(target.split("!", 1)[1])
        except ValueError as exc:
            return _err("INVALID_ARGUMENT", str(exc), "cell")
        inner = self._inner_cells(revision)
        record = inner.get(target)
        if record is None:
            return _err(
                "UNKNOWN_CELL",
                "cell %s has no stored content in revision %s" % (target, revision),
                "cell",
            )
        precedents, dependents = _build_graph(inner, SHEET_NAMES)
        cycle_groups = _find_cycles(precedents, list(inner.keys()))
        cycle_group = []
        reaching = set()
        for group in cycle_groups:
            if target in group:
                cycle_group = group
                break
            stack = [target]
            seen = set()
            while stack:
                cur = stack.pop()
                if cur in seen:
                    continue
                seen.add(cur)
                for prev in precedents.get(cur, []):
                    if prev in group:
                        reaching.update(group)
                    stack.append(prev)
        if not cycle_group and reaching:
            cycle_group = sorted(reaching, key=_key_sort_key)
        refs = precedents.get(target, [])
        page, total, truncated, next_offset = self._page(refs, page_offset, page_limit)
        rows = []
        for ref in page:
            ref_sheet, ref_cell = ref.split("!", 1)
            ref_record = inner.get(ref)
            if ref_sheet not in self.config.sheets or ref_record is None:
                rows.append(
                    {
                        "sheet": ref_sheet,
                        "cell": ref_cell,
                        "resolved": False,
                        "cached_type": "ERROR",
                        "cached_value": None,
                        "cached_text": "#REF!",
                        "error_code": "#REF!",
                    }
                )
                continue
            rows.append(
                {
                    "sheet": ref_record.sheet,
                    "cell": ref_record.cell,
                    "resolved": True,
                    "cached_type": ref_record.cached_type,
                    "cached_value": ref_record.cached_number,
                    "cached_text": ref_record.cached_text,
                    "error_code": ref_record.error_code,
                }
            )
        return {
            "success": True,
            "workbook_id": WORKBOOK_ID,
            "revision": revision,
            "revision_digest": revision_record.revision_digest,
            "sheet": record.sheet,
            "cell": record.cell,
            "kind": record.kind,
            "formula": record.formula,
            "error_code": record.error_code,
            "dependent_count": len(_transitive_dependents(target, dependents)),
            "reaches_cycle": bool(cycle_group),
            "cycle_group": cycle_group,
            "page_offset": page_offset,
            "page_limit": page_limit,
            "row_count": total,
            "truncated": truncated,
            "next_offset": next_offset,
            "precedents": rows,
        }

    @tool
    def list_revision_diff(
        self, revision: str, revision_digest: str, page_offset: int, page_limit: int
    ) -> dict:
        """Page the digest-bound cell diff of one revision against its base, separating declared edits from recalculation.

        Args:
            revision: revision to diff against its base_revision, R1043 or R1044; the opening
                revision R1042 has no base and is refused as NO_BASE_REVISION.
            revision_digest: digest of that revision; a missing or mismatched digest is refused
                as STALE_EVIDENCE because a revision id alone is stale evidence.
            page_offset: zero-based index of the first diff row to return.
            page_limit: maximum diff rows in this page, 1 to 200.

        Returns:
            dict: revision provenance (base_revision, base_digest, edit_set_id, approval_id,
            actor_id, issued_at) and a bounded page with row_count, truncated, next_offset and rows
            of sheet, cell, before_digest, after_digest and change_kind FORMULA_EDIT or VALUE_RECALC.
        """
        if not _is_int(page_offset) or page_offset < 0:
            return _err("INVALID_ARGUMENT", "page_offset must be an integer >= 0", "page_offset")
        if not _is_int(page_limit) or page_limit < 1 or page_limit > MAX_PAGE_LIMIT:
            return _err(
                "INVALID_ARGUMENT",
                "page_limit must be an integer between 1 and %d" % MAX_PAGE_LIMIT,
                "page_limit",
            )
        revision_record = self._check_revision(revision, revision_digest)
        if isinstance(revision_record, dict):
            return revision_record
        if not revision_record.base_revision:
            return _err(
                "NO_BASE_REVISION",
                "revision %s has no base_revision, so there are no declared changes to diff" % revision,
                "revision",
            )
        current = self._inner_cells(revision)
        base = self._inner_cells(revision_record.base_revision)
        edit_set = self.config.edit_sets.get(revision_record.edit_set_id or "")
        declared = set()
        if edit_set is not None:
            for change in edit_set.changes:
                declared.add("%s!%s" % (change.sheet, _norm_cell(change.cell)))
        rows = []
        for key, rec in current.items():
            base_rec = base.get(key)
            before_digest = base_rec.value_digest if base_rec is not None else ""
            after_digest = rec.value_digest
            if key in declared:
                change_kind = "FORMULA_EDIT"
            elif base_rec is None or before_digest != after_digest:
                change_kind = "VALUE_RECALC"
            else:
                continue
            rows.append(
                {
                    "sheet": rec.sheet,
                    "cell": rec.cell,
                    "before_digest": before_digest,
                    "after_digest": after_digest,
                    "change_kind": change_kind,
                }
            )
        rows.sort(key=lambda item: _sort_key(item["sheet"], item["cell"]))
        page, total, truncated, next_offset = self._page(rows, page_offset, page_limit)
        return {
            "success": True,
            "workbook_id": WORKBOOK_ID,
            "revision": revision,
            "revision_digest": revision_record.revision_digest,
            "base_revision": revision_record.base_revision,
            "base_digest": revision_record.base_digest,
            "edit_set_id": revision_record.edit_set_id,
            "approval_id": revision_record.approval_id,
            "actor_id": revision_record.actor_id,
            "issued_at": revision_record.issued_at,
            "page_offset": page_offset,
            "page_limit": page_limit,
            "row_count": total,
            "truncated": truncated,
            "next_offset": next_offset,
            "rows": page,
        }

    @tool
    def verify_range_fresh(self, revision: str, revision_digest: str, target_range: str) -> dict:
        """Recompute a target band from formulas and constants, ignoring cached values, and publish a verification receipt.

        Args:
            revision: revision to verify, for example R1044; values come from that revision's own
                stored formulas and constants, never from its caches.
            revision_digest: digest of that revision; a revision id without the matching digest is
                refused as STALE_EVIDENCE.
            target_range: sheet-qualified band to verify, for example Summary!F15:F20, holding at
                most 200 populated cells; larger bands are refused as RANGE_TOO_LARGE rather than
                silently truncated.

        Returns:
            dict: the stored verification receipt with a digest-bound receipt_id (FB-VR-<suffix> for
            the first verification of a band at a digest, FB-VR-<suffix>-NN for a further distinct
            band), verification_mode FRESH, per-cell verified_cells with value_type, value, value_text
            and error_code, the unaffected_cells sentinels with matches_opening, error_count,
            recorded_error_count and recorded_error_cells. Re-running the same revision, band and
            digest returns identical values and only re-stamps checked_at. It is evidence, not a
            release, and never advances the head.
        """
        revision_record = self._check_revision(revision, revision_digest)
        if isinstance(revision_record, dict):
            return revision_record
        if not isinstance(target_range, str) or not target_range:
            return _err("INVALID_ARGUMENT", "target_range must be a sheet-qualified A1 band", "target_range")
        match = _RANGE_RE.match(target_range.strip())
        if not match:
            return _err(
                "INVALID_ARGUMENT",
                "target_range %r must be a sheet-qualified A1 band such as Summary!F15:F20" % target_range,
                "target_range",
            )
        sheet = match.group("sheet")
        if sheet not in self.config.sheets:
            return _err(
                "UNKNOWN_SHEET",
                "sheet %s is not materialized in workbook %s" % (sheet, WORKBOOK_ID),
                "target_range",
            )
        try:
            col1, row1 = _parse_a1(match.group("c1"))
            if match.group("c2"):
                col2, row2 = _parse_a1(match.group("c2"))
            else:
                col2, row2 = col1, row1
        except ValueError as exc:
            return _err("INVALID_ARGUMENT", str(exc), "target_range")
        r_lo, r_hi = sorted((row1, row2))
        c_lo, c_hi = sorted((col1, col2))
        inner = self._inner_cells(revision)
        band = []
        row = r_lo
        while row <= r_hi:
            col = c_lo
            while col <= c_hi:
                rec = inner.get("%s!%s%d" % (sheet, _col_letters(col), row))
                if rec is not None:
                    band.append(rec)
                col += 1
            row += 1
        if len(band) > MAX_VERIFY_CELLS:
            return _err(
                "RANGE_TOO_LARGE",
                "target range %s has %d populated cells; the maximum per verification is %d"
                % (target_range, len(band), MAX_VERIFY_CELLS),
                "target_range",
            )
        checked_at = self.config.current_time
        fresh = _evaluate_revision(inner, SHEET_NAMES)
        verified = []
        failures = set()
        for rec in band:
            key = "%s!%s" % (rec.sheet, rec.cell)
            value = fresh.get(key)
            if value is None:
                value = (_EMPTY, None, "OK")
            verified.append(self._value_entry(rec, value, checked_at))
            if value[0] == _ERR:
                failures.add(key)
        for key, value in fresh.items():
            if value[2] == "CYCLE":
                failures.add(key)
        if band:
            recorded = [
                rec
                for rec in sorted(inner.values(), key=lambda r: _sort_key(r.sheet, r.cell))
                if rec.error_code != "OK"
            ]
        else:
            failures = set()
            recorded = []
        opening = self._inner_cells(OPENING_REVISION)
        unaffected = []
        for sentinel_sheet, sentinel_cell in (
            ("Inputs", "C45"),
            ("Rates", "B12"),
            ("Rates", "C12"),
            ("Summary", "F20"),
        ):
            key = "%s!%s" % (sentinel_sheet, sentinel_cell)
            rec = inner.get(key)
            value = fresh.get(key)
            if rec is None or value is None:
                continue
            entry = self._value_entry(rec, value, checked_at)
            base_rec = opening.get(key)
            matches = False
            if base_rec is not None:
                if value[0] == _NUM and base_rec.cached_type == "NUMBER":
                    matches = float(value[1]) == float(base_rec.cached_number or 0.0)
                elif value[0] == _TEXT and base_rec.cached_type == "TEXT":
                    matches = str(value[1]) == str(base_rec.cached_text or "")
                elif value[0] == _ERR and base_rec.cached_type == "ERROR":
                    matches = value[2] == base_rec.error_code
            entry["matches_opening"] = matches
            unaffected.append(entry)
        # A verification receipt is keyed by (revision, target_range, revision_digest):
        # an identical rerun only re-stamps checked_at and keeps the same id, while a
        # verification of another band at the same digest mints a fresh id so earlier
        # evidence stays readable and unaltered.
        base_id = "FB-VR-%s" % revision[1:]
        existing_id = None
        for stored in self.config.receipts.values():
            if stored.receipt_type != "VERIFICATION":
                continue
            if (
                stored.revision == revision
                and stored.target_range == target_range
                and stored.revision_digest == revision_record.revision_digest
            ):
                existing_id = stored.receipt_id
                break
        if existing_id is not None:
            receipt_id = existing_id
        else:
            receipt_id = base_id
            sequence = 2
            while receipt_id in self.config.receipts:
                receipt_id = "%s-%02d" % (base_id, sequence)
                sequence += 1
        receipt = ReceiptRecord(
            receipt_id=receipt_id,
            receipt_type="VERIFICATION",
            revision=revision,
            revision_digest=revision_record.revision_digest,
            target_range=target_range,
            verification_mode="FRESH",
            verified_cells=[VerifiedCell(**item) for item in verified],
            unaffected_cells=[UnaffectedCell(**item) for item in unaffected],
            error_count=len(failures),
            recorded_error_count=len(recorded),
            recorded_error_cells=[
                ErrorCell(sheet=rec.sheet, cell=rec.cell, error_code=rec.error_code)
                for rec in recorded
            ],
            truncated=False,
            checked_at=checked_at,
        )
        self.config.receipts[receipt_id] = receipt
        return self._verification_receipt_dict(receipt)

    @tool
    def get_receipt(self, receipt_id: str) -> dict:
        """Read one stored edit or verification receipt verbatim by id, with a freshness comparison against the head.

        Args:
            receipt_id: FB-ER-1043 or FB-ER-1044 for an edit receipt, or a verification id such as
                FB-VR-1044 or FB-VR-1044-02 as returned by verify_range_fresh or list_receipts. An
                unknown id is refused as RECEIPT_NOT_FOUND.

        Returns:
            dict: the receipt body exactly as minted - edit receipts with changed_cells, error_cells,
            calculation, base_revision, base_digest, edit_set_id, approval_id, actor_id, issued_at and
            observed_at; verification receipts with target_range, verification_mode, verified_cells,
            unaffected_cells, error_count and recorded_error_cells - plus is_current against the head
            digest and superseded_by. Read-only: it never re-stamps or re-runs anything.
        """
        if not isinstance(receipt_id, str) or not receipt_id:
            return _err("INVALID_ARGUMENT", "receipt_id must be a non-empty string", "receipt_id")
        receipt = self.config.receipts.get(receipt_id)
        if receipt is None:
            return _err(
                "RECEIPT_NOT_FOUND",
                "no receipt with id %s is stored in workbook %s" % (receipt_id, WORKBOOK_ID),
                "receipt_id",
            )
        if receipt.receipt_type == "EDIT":
            return self._edit_receipt_dict(receipt)
        return self._verification_receipt_dict(receipt)

    @tool
    def list_receipts(
        self,
        page_offset: int,
        page_limit: int,
        receipt_type: Optional[Literal["EDIT", "VERIFICATION"]] = None,
    ) -> dict:
        """Page the edit and verification receipts this workbook has minted, oldest first.

        Args:
            page_offset: zero-based index of the first receipt summary to return.
            page_limit: maximum receipt summaries in this page, 1 to 200.
            receipt_type: optional filter, EDIT or VERIFICATION; omit to list both kinds.

        Returns:
            dict: page_offset, page_limit, row_count for the whole filtered result, truncated,
            next_offset and receipts summaries with receipt_id, receipt_type, revision,
            revision_digest, stamped_at and is_current. At opening the list is empty with row_count 0
            and truncated false.
        """
        if not _is_int(page_offset) or page_offset < 0:
            return _err("INVALID_ARGUMENT", "page_offset must be an integer >= 0", "page_offset")
        if not _is_int(page_limit) or page_limit < 1 or page_limit > MAX_PAGE_LIMIT:
            return _err(
                "INVALID_ARGUMENT",
                "page_limit must be an integer between 1 and %d" % MAX_PAGE_LIMIT,
                "page_limit",
            )
        if receipt_type is not None and receipt_type not in ("EDIT", "VERIFICATION"):
            return _err("INVALID_ARGUMENT", "receipt_type must be EDIT or VERIFICATION", "receipt_type")
        summaries = []
        for receipt in self.config.receipts.values():
            if receipt_type is not None and receipt.receipt_type != receipt_type:
                continue
            stamped_at = receipt.issued_at if receipt.receipt_type == "EDIT" else receipt.checked_at
            summaries.append(
                {
                    "receipt_id": receipt.receipt_id,
                    "receipt_type": receipt.receipt_type,
                    "revision": receipt.revision,
                    "revision_digest": receipt.revision_digest,
                    "stamped_at": stamped_at,
                    "is_current": receipt.revision_digest == self.config.current_digest,
                }
            )
        page, total, truncated, next_offset = self._page(summaries, page_offset, page_limit)
        return {
            "success": True,
            "workbook_id": WORKBOOK_ID,
            "page_offset": page_offset,
            "page_limit": page_limit,
            "row_count": total,
            "truncated": truncated,
            "next_offset": next_offset,
            "receipts": page,
        }


TOOL_CLASS = FormulaBook

DATABASE_SCHEMA = [
    SheetRecord,
    CellRecord,
    RevisionRecord,
    EditSetChange,
    EditSetRecord,
    ReceiptCellChange,
    ErrorCell,
    DeferredCell,
    CalculationSummary,
    VerifiedCell,
    UnaffectedCell,
    ReceiptRecord,
    MainModel,
]
