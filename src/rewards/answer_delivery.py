"""Host grading of requested answer facts in an attempt's final reply.

A bound grader may carry a host-frozen delivery contract: rows of facts the user explicitly asked
to be told, copied from literal expected rows of existing assertions. New authoring uses IDs, amounts and unit-bearing quantities; legacy status,
reason, instant and bare-number contracts remain enforced, never silently dropped. The generated
observer never sees the reply; this module alone compares it.

A row's facts are read near its key, never from another row's text:
- A line holding one row key: that line. When the line is a list item holding only the key, the
  more indented lines below it also count, up to a blank line or another row's key.
- A line holding several row keys: the sentence, semicolon clause or comma clause holding only that
  key, with facts before or after it. A field that clause leaves unstated is read from the key up
  to the next key on the line.
Every mention of a row must agree, and a scope stating two values for one field fails.
Amounts need a currency mark on the value or, inside a markdown table, on the column header.
Instants need a date, a time and a zone. Anything else is unsupported and fails, never guessed.
"""
from __future__ import annotations

import datetime as _dt
import math
import re
from decimal import Decimal


SCALAR_TYPES = ("id", "status", "instant", "number", "reason")
_UNIT_RE = re.compile(r"^(?:%|pct|percent|[A-Za-z][A-Za-z0-9_/%-]{0,15})$")
CURRENCY_CODES = frozenset({
    "USD", "EUR", "GBP", "JPY", "CAD", "AUD", "NZD", "CHF", "CNY", "HKD", "SGD",
    "INR", "MXN", "BRL", "KRW", "SEK", "NOK", "DKK", "ZAR",
})
_SYMBOLS = {"US$": "USD", "CA$": "CAD", "C$": "CAD", "AU$": "AUD", "A$": "AUD", "NZ$": "NZD",
            "HK$": "HKD", "S$": "SGD", "$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY"}


def field_type(text: object) -> tuple[str, str | None]:
    """("id"|"status"|"instant"|"number"|"reason", unit|None) or ("amount", currency)."""
    if text in SCALAR_TYPES:
        return text, None
    if isinstance(text, str) and text.startswith("amount:") and text[len("amount:"):] in CURRENCY_CODES:
        return "amount", text[len("amount:"):]
    if isinstance(text, str) and text.startswith("number:"):
        unit = text[len("number:"):].strip()
        if unit and _UNIT_RE.fullmatch(unit):
            norm = "%" if unit.casefold() in ("%", "pct", "percent") else unit.casefold()
            return "number", norm
    raise ValueError(
        f"answer fact type {text!r} must be one of {list(SCALAR_TYPES)}, number:<unit>, or amount:<code> with code in "
        f"{sorted(CURRENCY_CODES)}"
    )


def expected_instant(value: object) -> _dt.datetime | None:
    """An aware UTC instant from an ISO datetime string with an explicit zone, else None."""
    if not isinstance(value, str):
        return None
    try:
        parsed = _dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(_dt.timezone.utc) if parsed.tzinfo is not None else None


def expected_value_problem(kind: str, value: object) -> str | None:
    """Why a frozen expected value cannot be delivered as this type, or None."""
    if kind in ("amount", "number"):
        if type(value) not in (int, float) or not math.isfinite(value):
            return f"a {kind} must be a finite number"
    elif kind == "instant":
        if expected_instant(value) is None:
            return "an instant must be an ISO datetime with an explicit zone or offset"
    elif kind == "reason":
        if isinstance(value, list):
            if not value or not all(isinstance(item, str) and item.strip() for item in value):
                return "a reason list must contain nonempty text phrases"
        elif not isinstance(value, str) or not value.strip():
            return "a reason must be nonempty text or a list of nonempty text phrases"
    elif type(value) is int and kind == "id":
        return None
    elif not isinstance(value, str) or not value.strip():
        return f"a {kind} must be nonempty text"
    return None


def contract_from_bindings(bindings: dict) -> list[dict]:
    """The host-frozen delivery contract of {check_id: binding}; [] when no binding asks for facts."""
    contract = []
    for check_id, binding in bindings.items():
        assertions = {item["id"]: item for item in binding.get("assertions", [])}
        for fact in binding.get("answer_facts") or ():
            fields = dict(fact["fields"])
            contract.append({
                "check": check_id, "assertion": fact["assertion"], "quote": fact["quote"],
                "key": fact["key"], "fields": fields,
                "expected": [{name: row[name] for name in fields} for row in assertions[fact["assertion"]]["expected"]],
            })
    return contract


def contract_problems(contract: list[dict]) -> list[str]:
    """Pairs of requested facts a reply cannot tell apart because they share a type and a row."""
    slots = []
    for entry in contract:
        rows = None if entry["key"] is None else {_canonical("id", row[entry["key"]]) for row in entry["expected"]}
        for name, text in entry["fields"].items():
            kind = field_type(text)
            values = set()
            for row in entry["expected"]:
                raw_val = row[name]
                if kind[0] == "reason" and isinstance(raw_val, list):
                    values.update(_canonical(kind[0], item) for item in raw_val)
                else:
                    values.add(_canonical(kind[0], raw_val))
            slots.append((f"{entry['check']}/{entry['assertion']}.{name}", rows, kind, values, name == entry["key"]))
    problems = []
    for entry in contract:
        for name, text in entry["fields"].items():
            kind = field_type(text)
            if kind[0] != "reason" or len(entry["expected"]) < 2:
                continue
            row_sets = [
                {_canonical("reason", item) for item in (row[name] if isinstance(row[name], list) else [row[name]])}
                for row in entry["expected"]
            ]
            for i, set_a in enumerate(row_sets):
                for set_b in row_sets[i + 1:]:
                    if set_a != set_b and (set_a & set_b):
                        problems.append(
                            f"answer_facts {entry['check']}/{entry['assertion']}.{name} has partially overlapping "
                            f"reason synonym sets {sorted(set_a)} vs {sorted(set_b)}; distinct rows must use disjoint "
                            "reason vocabularies or identical canonical sets."
                        )
                        break
                else:
                    continue
                break
    for index, (label, rows, kind, values, is_key) in enumerate(slots):
        for other, other_rows, other_kind, other_values, other_is_key in slots[index + 1:]:
            if rows is not None and other_rows is not None and not rows & other_rows:
                continue
            if kind[0] == "id":
                shared = other_kind[0] == "id" and not (is_key and other_is_key) and values & other_values
                if shared:
                    problems.append(
                        f"answer_facts {label} and {other} are identifiers sharing values {sorted(shared)[:3]}, so "
                        "a reply cannot show which is which; use independently scoped facts or reject unsupported "
                        "delivery without dropping a requested field.")
            elif kind == other_kind:
                scope = ("every row, since a null key reads the whole reply" if None in (rows, other_rows)
                         else "the same rows")
                problems.append(
                    f"answer_facts {label} and {other} both type {':'.join(filter(None, kind))} for {scope}, so a "
                    "reply cannot show which value is which; use independently scoped facts or reject unsupported "
                    "delivery without dropping a requested field.")
    return problems


def evaluate_delivery(contract: list[dict], reply: str | None) -> dict:
    """{"passed", "evidence"}: every frozen row's requested facts are stated in the reply."""
    text = _normalize(reply or "")
    missing = []
    total_rows = 0
    for entry in contract:
        for index, row in enumerate(entry["expected"]):
            total_rows += 1
            absent = _row_missing(text, entry, row, contract=contract)
            if absent:
                missing.append({
                    "check": entry["check"], "assertion": entry["assertion"],
                    "row": row[entry["key"]] if entry["key"] else index, "fields": absent,
                })
    return {
        "passed": not missing,
        "evidence": {
            "missing": missing[:20],
            "missing_count": len(missing),
            "matched_rows": total_rows - len(missing),
            "total_rows": total_rows,
            "reply_chars": len(text),
        },
    }


_CODE_SPAN = re.compile(r"(?<!`)(`{1,3})(?!`)([^`\n]+?)\1(?!`)")
_EMPHASIS = re.compile(r"(?<![\w*])(\*{1,3})(?![\s*])([^\n]+?)(?<![\s*])\1(?![\w*])")


def _normalize(text: str) -> str:
    text = (text.replace("\u2212", "-").replace("\u00a0", " ").replace("\u202f", " ")
            .replace("\u2009", " ").replace("\r\n", "\n").replace("\r", "\n"))
    return _EMPHASIS.sub(r"\2", _CODE_SPAN.sub(r"\2", text))


def _canonical(kind: str, value) -> str:
    text = str(value).strip().casefold()
    return " ".join(re.split(r"[\s_\-]+", text)) if kind in ("status", "reason") else text


_BEFORE = r"(?<![A-Za-z0-9])(?<![A-Za-z0-9][-_./])"
_AFTER = r"(?![A-Za-z0-9])(?![-_./][A-Za-z0-9])"


def _token_pattern(kind: str, value) -> re.Pattern:
    text = str(value).strip()
    separator = r"[\s_\-]+" if kind in ("status", "reason") else r"\s+"
    parts = re.split(r"[\s_\-]+" if kind in ("status", "reason") else r"\s+", text)
    return re.compile(_BEFORE + separator.join(re.escape(part) for part in parts) + _AFTER, re.IGNORECASE)


def _spans(kind: str, value, text: str) -> list[tuple[int, int]]:
    spans = [match.span() for match in _token_pattern(kind, value).finditer(text)]
    if kind != "id" or re.search(r"[^\W\d_]", str(value)):
        return spans
    marked = [match.span("number") for match in _AMOUNT.finditer(text) if match["before"] or match["after"]]
    return [(start, end) for start, end in spans if not any(a < end and start < b for a, b in marked)]


_ZONE_OFFSETS = {"Z": 0, "UTC": 0, "GMT": 0, "EDT": -4, "EST": -5, "CDT": -5, "CST": -6,
                 "MDT": -6, "MST": -7, "PDT": -7, "PST": -8}
_ZONE = (r"(?P<zone>(?:UTC|GMT)\s*[+-]\d{1,2}(?::?\d{2})?|[+-]\d{2}:?\d{2}|Z|UTC|GMT|"
         r"EDT|EST|CDT|CST|MDT|MST|PDT|PST)(?![A-Za-z0-9])")
_TIME = (r"(?P<hour>\d{1,2}):(?P<minute>\d{2})(?::(?P<second>\d{2})(?:\.(?P<fraction>\d{1,6}))?)?"
         r"(?:\s*(?P<meridiem>[AaPp])\.?[Mm]\.?)?")
_MONTHS = {name: index for index, names in enumerate((
    ("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"), ("may",),
    ("jun", "june"), ("jul", "july"), ("aug", "august"), ("sep", "sept", "september"),
    ("oct", "october"), ("nov", "november"), ("dec", "december")), 1) for name in names}
_MONTH = r"(?P<month>" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?"
_JOIN = r"(?:[T ]|,?\s+(?:at\s+)?)"
_TAIL = _TIME + r"(?:\s*\(?" + _ZONE + r"\)?)?"
_INSTANT_PATTERNS = [re.compile(pattern, re.IGNORECASE) for pattern in (
    r"(?<!\d)(?P<year>\d{4})-(?P<mon>\d{2})-(?P<day>\d{2})" + _JOIN + _TAIL,
    r"(?<![A-Za-z])" + _MONTH + r"\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<year>\d{4})" + _JOIN + _TAIL,
    r"(?<!\d)(?P<day>\d{1,2})\s+" + _MONTH + r",?\s+(?P<year>\d{4})" + _JOIN + _TAIL,
)]


def _instant(match: re.Match) -> _dt.datetime | None:
    parts = match.groupdict()
    zone = (parts.get("zone") or "").upper().replace(" ", "")
    if not zone:
        return None
    if zone in _ZONE_OFFSETS:
        offset = _dt.timedelta(hours=_ZONE_OFFSETS[zone])
    else:
        signed = re.fullmatch(r"(?:UTC|GMT)?([+-])(\d{1,2}):?(\d{2})?", zone)
        if not signed:
            return None
        offset = (1 if signed[1] == "+" else -1) * _dt.timedelta(hours=int(signed[2]), minutes=int(signed[3] or 0))
    hour = int(parts["hour"])
    if parts.get("meridiem"):
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if parts["meridiem"].lower() == "p" else 0)
    month = int(parts["mon"]) if parts.get("mon") else _MONTHS[parts["month"].lower()]
    try:
        value = _dt.datetime(int(parts["year"]), month, int(parts["day"]), hour, int(parts["minute"]),
                             int(parts["second"] or 0), int((parts["fraction"] or "0").ljust(6, "0")),
                             tzinfo=_dt.timezone(offset))
    except ValueError:
        return None
    return value.astimezone(_dt.timezone.utc)


def _instants(text: str) -> list[tuple[int, int, _dt.datetime | None]]:
    found = []
    for pattern in _INSTANT_PATTERNS:
        for match in pattern.finditer(text):
            if not any(start < match.end() and match.start() < end for start, end, _ in found):
                found.append((match.start(), match.end(), _instant(match)))
    return found


_CURRENCY = ("(?:" + "|".join(re.escape(symbol) for symbol in sorted(_SYMBOLS, key=len, reverse=True))
             + "|(?<![A-Za-z])(?i:" + "|".join(sorted(CURRENCY_CODES)) + r")(?![A-Za-z]))")
_NUMBER = r"(?P<number>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?!\d|[.,]\d)"
_AMOUNT = re.compile(
    r"(?<![\w.,$€£¥\-])(?P<sign>-)?(?:(?P<before>" + _CURRENCY + r")\s?(?P<inner>-)?)?(?<![\d.,])"
    + _NUMBER + r"(?:\s?(?P<after>" + _CURRENCY + r"))?"
)


def _currency(mark: str | None) -> str | None:
    if not mark:
        return None
    return _SYMBOLS.get(mark) or mark.upper()


def _amounts(text: str) -> list[tuple[str, Decimal | None]]:
    found = []
    for match in _AMOUNT.finditer(text):
        before, after = _currency(match["before"]), _currency(match["after"])
        if (before and after and before != after) or (match["sign"] and match["inner"]):
            continue
        currency = before or after
        if currency is None:
            continue
        value = Decimal(match["number"].replace(",", ""))
        if text[:match.start()].rstrip().endswith("(") and text[match.end():].lstrip().startswith(")"):
            value = None
        elif match["sign"] or match["inner"]:
            value = -value
        found.append((currency, value))
    return found


_MARK = re.compile(r"(?<![A-Za-z])" + _CURRENCY)


def _mentions_currency(text: str, currency: str) -> bool:
    return {_currency(match.group()) for match in _MARK.finditer(text)} == {currency}


_BARE_CELL = re.compile(r"\s*(?P<sign>-)?(?P<number>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*")


def _table_decimals(lines: list[str], index: int, matches_header) -> list[Decimal]:
    def cells(line):
        return [cell.strip() for cell in line.strip().strip("|").split("|")]

    row = lines[index]
    if "|" not in row:
        return []
    top = index
    while top > 0 and "|" in lines[top - 1]:
        top -= 1
    header = cells(lines[top])
    values = cells(row)
    if top == index or len(header) != len(values):
        return []
    out = []
    for name, cell in zip(header, values):
        bare = _BARE_CELL.fullmatch(cell)
        if bare and matches_header(name):
            value = Decimal(bare["number"].replace(",", ""))
            out.append(-value if bare["sign"] else value)
    return out


def _table_amounts(lines: list[str], index: int, currency: str) -> list[Decimal]:
    return _table_decimals(lines, index, lambda name: _mentions_currency(name, currency))



_KEY_ONLY_ITEM = re.compile(r"\s*(?:[-*+\u2022]|\d+[.)])\s+[\s:]*")
_ATX_HEADING = re.compile(r"^\s*#{1,6}\s+(?:(?:\d+[.)])\s+)?")
_LIST_ITEM = re.compile(r"^\s*(?:[-*+\u2022]|\d+[.)])\s+")
_CORRECTION_START = re.compile(r"^\s*(?:[-*+\u2022]\s+)?(?:correction|actually|updated|revised|wait)\s*[:\-]", re.IGNORECASE)
_STRONG_BREAK = re.compile(r";|[.!?](?=\s|$)")
_SENTENCE_BREAK = re.compile(r"[.!?](?=\s|$)")
_WEAK_BREAK = re.compile(r",(?!\d)")
_GENERIC_LABEL_WORDS = frozenset({
    "total", "amount", "value", "usd", "eur", "gbp", "jpy", "cad", "aud", "chf", "cny",
    "bytes", "byte", "count", "number", "num", "sum", "net", "gross", "final", "exact",
    "current", "figure", "pct", "percent",
})
_NEUTRAL_ANSWER_LABELS = frozenset({
    "answer", "result", "output", "summary", "figure", "response", "reply", "value", "total", "amount",
})
_LIMIT_MODIFIERS = (
    r"(?:(?:per[- ]entry|delegated|approval|daily|monthly|annual|single|spending|"
    r"policy|entry|account|hard|soft|max|maximum|credit|budget|entry)\s+){0,3}"
)
_FOREIGN_METRIC_RULES: tuple[tuple[frozenset[str], re.Pattern], ...] = (
    # "cash applied $0.00" / "cash applied: $0.00" when target field is not cash_applied/applied
    (
        frozenset({"applied", "cash"}),
        re.compile(
            r"(?<!\w)cash\s+applied\s*(?::|=|is|of|at)?\s*"
            r"(?P<val>(?:(?:" + _CURRENCY + r")\s*-?|-?(?:" + _CURRENCY + r")?\s*)" + _NUMBER
            + r"(?:\s*(?:" + _CURRENCY + r"))?)",
            re.IGNORECASE,
        ),
    ),
    # "$10,000.00 per-entry delegated limit" / "$5,000 limit" (never comparisons like "$190 below the limit")
    (
        frozenset({"limit", "cap", "threshold", "delegated", "ceiling"}),
        re.compile(
            r"(?P<val>(?:(?:" + _CURRENCY + r")\s*-?|-?)" + _NUMBER + r"(?:\s*(?:" + _CURRENCY + r"))?)"
            r"\s+" + _LIMIT_MODIFIERS + r"(?:limit|cap|ceiling|threshold)(?![A-Za-z])",
            re.IGNORECASE,
        ),
    ),
    (
        frozenset({"limit", "cap", "threshold", "delegated", "ceiling"}),
        re.compile(
            r"(?<!\w)(?:limit|cap|ceiling|threshold)\s*(?:of|:|=|is)\s*"
            r"(?P<val>(?:(?:" + _CURRENCY + r")\s*-?|-?)" + _NUMBER + r"(?:\s*(?:" + _CURRENCY + r"))?)",
            re.IGNORECASE,
        ),
    ),
    # "aging total: $5,000" / "aging ... at $199,430.00" when target is not aging
    (
        frozenset({"aging"}),
        re.compile(
            r"(?<!\w)aging(?:\s+(?:total|balance|amount|figure))?\s*(?::|=|is|at|of)\s*"
            r"(?P<val>(?:(?:" + _CURRENCY + r")\s*-?|-?)" + _NUMBER + r"(?:\s*(?:" + _CURRENCY + r"))?)",
            re.IGNORECASE,
        ),
    ),
)
_NEGATED = re.compile(r"(?:\bnot|\bno longer|\bnever|n't|\bnon)[\s-]+"
                      r"(?:(?:yet|currently|still|been|be|marked|set to)\s+)?$", re.IGNORECASE)
_REASON_NEGATED = re.compile(
    r"(?:\bnot\b|\bno longer\b|\bnever\b|n't\b|\bnon[\s-]|"
    r"\bruled\s+out\b|\bnothing\s+to\s+do\s+with\b|\bno\s+(?:evidence|sign|indication)\s+of\b|"
    r"\b(?:could|can|did|was|were)\s+not\s+(?:confirm|find|verify|flag|attribute)\b|"
    r"\bunable\s+to\s+confirm\b|\bwithout\b|\bexcluding\b|\bexcept\b)"
    r"(?:[^.;!?\n]{0,40})$",
    re.IGNORECASE,
)


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _row_keys(text: str, entry: dict, contract: list[dict] | None = None) -> list[tuple[int, int, str]]:
    key = entry["key"]
    own_values = {_canonical("id", row[key]) for row in entry["expected"]}
    found = {(start, end, _canonical("id", row[key]))
             for row in entry["expected"] for start, end in _spans("id", row[key], text)}
    for row in entry["expected"]:
        value = str(row[key])
        if re.search(r"[A-Za-z]", value) and re.search(r"\d", value):
            pattern = "".join(r"\d+" if part.isdigit() else re.escape(part)
                              for part in re.split(r"(\d+)", value))
            for match in re.finditer(_BEFORE + pattern + _AFTER, text, re.IGNORECASE):
                found.add((*match.span(), _canonical("id", match.group())))
    own_spans = {(s, e) for s, e, _ in found}
    if contract:
        for other_entry in contract:
            other_key = other_entry.get("key")
            if not other_key or other_entry is entry:
                continue
            for other_row in other_entry.get("expected") or ():
                oval = other_row.get(other_key)
                if oval is None:
                    continue
                canon = _canonical("id", oval)
                if canon in own_values:
                    continue
                for start, end in _spans("id", oval, text):
                    if (start, end) not in own_spans:
                        found.add((start, end, f"__other__:{canon}"))
    return sorted(found)


def _row_missing(text: str, entry: dict, row: dict, contract: list[dict] | None = None) -> list[str]:
    return list(_missing_decisions(text, entry, row, contract=contract))


def _field_anchor_tokens(name: str, entry: dict) -> set[str]:
    """Conservative semantic anchor tokens derived from the frozen field name (and assertion if generic)."""
    raw_tokens = [tok.casefold() for tok in re.split(r"[^A-Za-z0-9]+", name) if tok]
    specific = {tok for tok in raw_tokens if len(tok) >= 3 and tok not in _GENERIC_LABEL_WORDS}
    if not specific:
        for src in (entry.get("assertion") or "", entry.get("check") or ""):
            for tok in re.split(r"[^A-Za-z0-9]+", src):
                low = tok.casefold()
                if len(low) >= 4 and low not in _GENERIC_LABEL_WORDS:
                    specific.add(low)
            if specific:
                break
    return specific


def _mask_foreign_metrics(text: str, field_name: str, entry: dict) -> str:
    """Mask only typed values explicitly bound to a clearly different metric label."""
    own_tokens = {
        tok.casefold()
        for src in (field_name, entry.get("assertion") or "", entry.get("check") or "")
        for tok in re.split(r"[^A-Za-z0-9]+", src)
        if tok
    }
    chars = list(text)
    changed = False
    for skip_tokens, pattern in _FOREIGN_METRIC_RULES:
        if own_tokens & skip_tokens:
            continue
        for match in pattern.finditer(text):
            v_start, v_end = match.span("val")
            chars[v_start:v_end] = " " * (v_end - v_start)
            changed = True
    return "".join(chars) if changed else text


def _keyless_labeled_scopes(text: str, entry: dict, field_name: str, kind: str) -> list[str] | None:
    """For key=None amount/number fields, collect explicit target-labeled assignments when present.

    Neutral assignments add only a rejection gate; passing ones retain the whole-reply fallback.

    Returns:
      - list of RHS/line texts to evaluate independently (every one must agree) when target labels
        or foreign-only labels are detected;
      - None to fall back to the legacy whole-reply single-value path.
    """
    base_kind, _ = field_type(kind)
    if base_kind not in ("amount", "number"):
        return None
    anchors = _field_anchor_tokens(field_name, entry)

    lines = text.split("\n")
    target_scopes: list[str] = []
    neutral_scopes: list[str] = []
    foreign_labeled_lines = 0
    unlabeled_value_lines = 0
    active_section_matches = False

    def _label_matches_anchors(label: str) -> bool:
        words = {w.casefold() for w in re.findall(r"[A-Za-z0-9]+", label)}
        if not anchors or not words:
            return False
        # Require EVERY distinguishing anchor token to match (so "Opening balance" never matches "remaining_balance")
        for anc in anchors:
            stem = anc[:-1] if len(anc) > 4 and anc.endswith("s") else anc
            if not any(w == anc or w == stem or (len(stem) >= 4 and w.startswith(stem)) for w in words):
                return False
        return True

    def _is_neutral_label(label: str) -> bool:
        words = {w.casefold() for w in re.findall(r"[A-Za-z0-9]+", label)}
        return bool(words) and words.issubset(_NEUTRAL_ANSWER_LABELS)

    def _extract_rhs_with_corrections(rhs: str) -> str:
        # Keep full RHS up to a non-alternative clause break, UNLESS a trailing clause is a correction
        # (e.g., "Reserve: $11,300. Correction: $200" must retain both values so contradiction fails!).
        parts = re.split(r"(?:\s+[\u2014\u2013-]{1,2}\s+|,\s+which\b|;|[.!?](?=\s|$))", rhs)
        kept = [parts[0].strip()]
        for tail in parts[1:]:
            t = tail.strip()
            if t and (_CORRECTION_START.match(t) or re.match(r"^(?:or|rather|not)\b", t, re.IGNORECASE)):
                kept.append(t)
        return ". ".join(p for p in kept if p)

    assign_re = re.compile(
        r"^\s*(?:[-*+\u2022]|\d+[.)])?\s*(?:#{1,6}\s+)?(?P<label>[^:=|\n]{2,80}?)\s*(?::|=)\s*(?P<rhs>.+)$"
    )
    heading_re = re.compile(r"^\s*(?:#{1,6}\s+|(?=[A-Z]))(?P<head>[^:=|\n]{3,90})\s*$")
    sub_value_label = re.compile(r"^(?:amount|total|net\s+total|grand\s+total|figure|value|payout|payment)$", re.IGNORECASE)
    corr_foreign_subject = re.compile(
        r"^\s*(?:[-*+\u2022]\s+)?(?:correction|actually|updated|revised|wait)\s*[:\-]\s*(?P<subj>[A-Za-z][A-Za-z0-9\s\-/]{1,40}?)\s+(?:is|are|was|were|=|:)\s+",
        re.IGNORECASE,
    )

    last_assigned_was_target = False
    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped:
            active_section_matches = False
            continue

        # Handle explicit correction lines (including bulleted "- Correction: ...") bound to the metric revised
        if _CORRECTION_START.match(stripped):
            body_after = _CORRECTION_START.sub("", stripped).strip()
            subj_m = corr_foreign_subject.match(stripped)
            if _label_matches_anchors(body_after):
                target_scopes.append(body_after)
                last_assigned_was_target = True
            elif subj_m and not _label_matches_anchors(subj_m.group("subj")) and not _is_neutral_label(subj_m.group("subj")):
                # Correction explicitly names a DIFFERENT metric (e.g. "Correction: fees are $200")
                foreign_labeled_lines += 1
                last_assigned_was_target = False
            elif last_assigned_was_target:
                target_scopes.append(body_after)
            else:
                foreign_labeled_lines += 1
            continue

        # Split semicolon-separated assignments on a single line (e.g. "Fees: $200; Reserve: $11,300")
        segments = [seg.strip() for seg in raw_line.split(";") if seg.strip()] if ";" in raw_line and "|" not in raw_line else [raw_line]
        matched_any_assign = False
        for seg in segments:
            m = assign_re.match(seg)
            if not m:
                continue
            matched_any_assign = True
            label = m.group("label").strip()
            rhs = m.group("rhs").strip()
            if _label_matches_anchors(label) or (active_section_matches and sub_value_label.fullmatch(label)):
                target_scopes.append(_extract_rhs_with_corrections(rhs))
                last_assigned_was_target = True
            elif _is_neutral_label(label):
                neutral_scopes.append(rhs)
                unlabeled_value_lines += 1
                last_assigned_was_target = False
            else:
                foreign_labeled_lines += 1
                last_assigned_was_target = False
        if matched_any_assign:
            continue

        if not _LIST_ITEM.match(raw_line) and "|" not in raw_line and not _amounts(raw_line):
            hm = heading_re.match(raw_line)
            if hm:
                active_section_matches = _label_matches_anchors(hm.group("head"))
                last_assigned_was_target = False
                continue

        inline_found = False
        for seg in re.split(r";|[.!?](?=\s|$)", stripped):
            im = re.search(r"(?P<label>[A-Za-z][A-Za-z0-9\s\-/]{1,45}?)\s*(?::|=)\s*(?P<rhs>.+)", seg)
            if im and _label_matches_anchors(im.group("label")):
                target_scopes.append(_extract_rhs_with_corrections(im.group("rhs").strip()))
                last_assigned_was_target = True
                inline_found = True
        if inline_found:
            continue

        if _amounts(raw_line) or _numbers(raw_line, field_type(kind)[1]):
            unlabeled_value_lines += 1
            last_assigned_was_target = False

    if target_scopes:
        return target_scopes
    if neutral_scopes:
        # The validated keyless contract has one row. Mirror the caller's typed-value policy,
        # but never use a passing neutral RHS to discard legacy whole-reply contradictions.
        expected = entry["expected"][0][field_name]
        decisions = {_match_nearest_scope([(scope, None, None)], kind, expected, entry, field_name)
                     for scope in neutral_scopes}
        if True not in decisions or False in decisions:
            return neutral_scopes
    if not anchors:
        return None
    if foreign_labeled_lines > 0 and unlabeled_value_lines == 0:
        return []
    return None


def _missing_decisions(text: str, entry: dict, row: dict, observed: dict | None = None,
                       contract: list[dict] | None = None) -> dict:
    fields = entry["fields"]
    decisions = {name: set() for name in fields}
    if entry["key"] is None:
        for name, kind in fields.items():
            values = None if observed is None else observed.setdefault(name, [])
            labeled = _keyless_labeled_scopes(text, entry, name, kind)
            if labeled is not None:
                for scope_text in labeled:
                    decisions[name].add(
                        _match_nearest_scope([(scope_text, None, None)], kind, row[name], entry, name, values)
                    )
            else:
                decisions[name].add(
                    _match_nearest_scope([(text, None, None)], kind, row[name], entry, name, values)
                )
        return {name: seen for name, seen in decisions.items() if True not in seen or False in seen}

    for scopes in _row_scopes(text, entry, row, contract=contract):
        for name, kind in fields.items():
            values = None if observed is None else observed.setdefault(name, [])
            decisions[name].add(_match_nearest_scope(scopes, kind, row[name], entry, name, values))
    return {name: seen for name, seen in decisions.items() if True not in seen or False in seen}


def _sentence_bounds(text: str, line_start: int, line_end: int, start: int, occurrences: list) -> tuple[int, int]:
    """Return sentence-ending bounds (`.` / `!` / `?`, preserving `;` within one sentence) around `start`."""
    protected = [(a + line_start, b + line_start) for a, b, _ in _instants(text[line_start:line_end])]
    protected += [match.span() for match in _AMOUNT.finditer(text, line_start, line_end)]
    protected += [(a, b) for a, b, _ in occurrences if line_start <= a < line_end]
    cuts = [match.start() for match in _SENTENCE_BREAK.finditer(text, line_start, line_end)
            if not any(a <= match.start() < b for a, b in protected)]
    low = max((cut + 1 for cut in cuts if cut < start), default=line_start)
    high = min((cut for cut in cuts if cut >= start), default=line_end)
    return low, high


def _row_scopes(text: str, entry: dict, row: dict, contract: list[dict] | None = None):
    """Yield ordered fallback scopes for each mention of this row."""
    key = entry["key"]
    occurrences = _row_keys(text, entry, contract=contract)
    lines = text.split("\n")
    starts = [0]
    for line in lines[:-1]:
        starts.append(starts[-1] + len(line) + 1)
    for start, end, value in occurrences:
        if value != _canonical("id", row[key]):
            continue
        number = max(index for index, offset in enumerate(starts) if offset <= start)
        line_start, line = starts[number], lines[number]
        line_end = line_start + len(line)
        keys = [item[0] for item in occurrences if line_start <= item[0] < line_end]
        others = [item[0] for item in occurrences if line_start <= item[0] < line_end and item[2] != value]
        if others:
            low, high = _clause(text, line_start, line_end, start, others, occurrences)
            following = [other for other in others if other > start]
            _, sent_high = _sentence_bounds(text, line_start, line_end, start, occurrences)
            trailing = text[sent_high + 1:line_end].strip() if sent_high < line_end else ""
            sentence_cap = line_end if _CORRECTION_START.match(trailing) else sent_high
            if following:
                after, _ = _clause(text, line_start, line_end, min(following),
                                   [position for position in keys if position != min(following)], occurrences)
                stop = min(after if after > start else min(following), sentence_cap)
            else:
                stop = sentence_cap
            scopes = [(text[low:high], None, None), (text[start:stop], None, None)]
        else:
            # ATX Markdown heading with a single row key binds its contiguous following list body
            if _ATX_HEADING.match(line) and len(keys) == 1:
                heading_clean = _ATX_HEADING.sub("", line).strip()
                body_lines: list[str] = []
                for later in range(number + 1, len(lines)):
                    candidate = lines[later]
                    if (not candidate.strip() or _ATX_HEADING.match(candidate)
                            or any(starts[later] <= item[0] < starts[later] + len(candidate) for item in occurrences)):
                        break
                    if _LIST_ITEM.match(candidate) or (body_lines and _indent(candidate) > 0):
                        body_lines.append(candidate)
                    else:
                        break
                combined = "\n".join([heading_clean, *body_lines]) if body_lines else heading_clean
                scopes = [(combined, None, None)]
            else:
                # Preserve full single-key line so same-row facts ("R-1 is open. Its balance is $190.")
                # and same-row contradictions ("R-1: $190. The actual balance is $170.") both stay intact;
                # explicitly foreign-labeled metrics (cash applied / limit / aging total) are masked by _mask_foreign_metrics.
                scopes = [(line, lines, number)]
                if _KEY_ONLY_ITEM.fullmatch(line[:start - line_start] + line[end - line_start:]):
                    continuation = []
                    for later in range(number + 1, len(lines)):
                        candidate = lines[later]
                        if (not candidate.strip() or _indent(candidate) <= _indent(line)
                                or any(starts[later] <= item[0] < starts[later] + len(candidate) for item in occurrences)):
                            break
                        continuation.append(candidate)
                    if continuation:
                        scopes.append(("\n".join(continuation), None, None))
        yield scopes


def _keyless_amount_equation_conflicts(text: str, entry: dict, name: str, expected) -> list[str]:
    """Enrich an already missing keyless amount, never supply an alternative passing scope."""
    kind = entry["fields"][name]
    base_kind, currency = field_type(kind)
    if base_kind != "amount":
        return []
    for clause in re.split(r"[\n;]", text):
        if clause.count("=") != 1 or "|" in clause:
            continue
        left, right = clause.split("=", 1)
        if ":" in left or not all(any(code == currency for code, _ in _amounts(side)) for side in (left, right)):
            continue
        # Only an explicit frozen field label beside the result identifies this equation.
        # A foreign assignment, substring, metadata anchor or inferred arithmetic result does not.
        label = _AMOUNT.sub(lambda m: " " if m["before"] or m["after"] else m.group(), right).strip(" \t:.")
        if _canonical("reason", label) != _canonical("reason", name):
            continue
        observed = []
        if _match_nearest_scope([(clause, None, None)], kind, expected, entry, name, observed) is False and observed:
            return observed
    return []


def diagnose_delivery_missing(contract: list[dict], reply: str | None, *, limit: int = 10) -> list[dict]:
    """Explain missing fields without changing the host's delivery verdict or evidence."""
    if limit <= 0:
        return []
    text = _normalize(reply or "")
    diagnostics = []
    for entry in contract:
        key = entry["key"]
        for index, row in enumerate(entry["expected"]):
            observed = {}
            for name, decisions in _missing_decisions(text, entry, row, observed, contract=contract).items():
                if key is None and not decisions:
                    conflicts = _keyless_amount_equation_conflicts(text, entry, name, row[name])
                    if conflicts:
                        decisions = {False}
                        observed[name] = conflicts
                if not decisions:
                    reason = "missing_or_untyped_value_in_scope" if key is None else "row_key_not_found"
                elif False in decisions:
                    reason = "competing_or_wrong_values_in_scope"
                else:
                    reason = "missing_or_untyped_value_in_scope"
                diagnostics.append({
                    "check": entry["check"], "assertion": entry["assertion"], "row": row[key] if key else index,
                    "key_field": key, "field": name, "type": entry["fields"][name],
                    "expected": row[name], "reason": reason,
                    **({"observed": observed[name]} if False in decisions else {}),
                })
                if len(diagnostics) >= limit:
                    return diagnostics
    return diagnostics


def _clause(text: str, low: int, high: int, start: int, others: list[int], occurrences: list) -> tuple[int, int]:
    protected = [(a + low, b + low) for a, b, _ in _instants(text[low:high])]
    protected += [match.span() for match in _AMOUNT.finditer(text, low, high)]
    protected += [(a, b) for a, b, _ in occurrences if low <= a < high]
    for separator in (_STRONG_BREAK, _WEAK_BREAK):
        cuts = [match.start() for match in separator.finditer(text, low, high)
                if not any(a <= match.start() < b for a, b in protected)]
        low = max((cut + 1 for cut in cuts if cut < start), default=low)
        high = min((cut for cut in cuts if cut >= start), default=high)
        if not any(low <= other < high for other in others):
            return low, high
    following = [other for other in others if start < other < high]
    return start, min(following, default=high)


_SIGNED_NUMBER = re.compile(
    r"(?<![\w.,$€£¥])(?:\((?P<pnum>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\)|"
    r"(?P<sign>-)?(?P<number>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?))"
    r"(?!\d|[.,]\d|[eE][+-]?\d)"
)


def _unit_pattern(unit: str) -> str:
    if unit == "%":
        return r"(?:%|pct(?![A-Za-z])|percent(?![A-Za-z]))"
    stem = unit[:-1] if len(unit) > 2 and unit.endswith("s") else unit
    return r"(?:" + re.escape(unit) + r"|" + re.escape(stem) + r"s?)(?![A-Za-z])"


# Bare numbers survive only for frozen legacy contracts. Dates and clocks are
# distinct types, but a unit-bearing quantity may be the requested legacy value.
# Keep competing quantities ambiguous rather than guessing their metric authority.
_NUMBER_CONTEXT = re.compile(
    r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)"
    r"|(?<!\d)\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:\s*[ap]\.?m\.?)?(?!\d)",
    re.IGNORECASE,
)


def _numbers(text: str, unit: str | None) -> list[Decimal]:
    if unit is None:
        text = _NUMBER_CONTEXT.sub(lambda match: " " * len(match.group()), text)
        out = []
        for match in _SIGNED_NUMBER.finditer(text):
            if match["pnum"] is not None:
                out.append(-Decimal(match["pnum"].replace(",", "")))
            else:
                val = Decimal(match["number"].replace(",", ""))
                out.append(-val if match["sign"] else val)
        return out
    pat = re.compile(
        r"(?<![\w.,$€£¥])(?:\((?P<pnum>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\)|"
        r"(?P<sign>-)?(?P<number>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?))"
        r"(?![eE][+-]?\d)\s*" + _unit_pattern(unit),
        re.IGNORECASE,
    )
    out = []
    for match in pat.finditer(text):
        if match["pnum"] is not None:
            out.append(-Decimal(match["pnum"].replace(",", "")))
        else:
            val = Decimal(match["number"].replace(",", ""))
            out.append(-val if match["sign"] else val)
    return out


def _table_numbers(lines: list[str], index: int, unit: str) -> list[Decimal]:
    unit_re = re.compile(r"(?<![A-Za-z])" + _unit_pattern(unit), re.IGNORECASE)
    return _table_decimals(lines, index, unit_re.search)


def _decimals_equal(observed: list[Decimal], expected: Decimal) -> bool:
    if not observed:
        return False
    tol = Decimal("1e-6")
    return all(abs(val - expected) <= tol for val in observed)


def _match_nearest_scope(scopes: list[tuple], kind: str, expected, entry: dict, name: str,
                         observed: list[str] | None = None) -> bool | None:
    def record(values):
        for value in values:
            if len(observed) >= 6:
                break
            if value not in observed:
                observed.append(value)

    def decimal_text(value):
        if value is None:
            return "ambiguous"
        integer, dot, fraction = format(value, "f").partition(".")
        fraction = fraction.rstrip("0")
        return integer + dot + fraction if fraction else integer

    kind, qualifier = field_type(kind)
    for text, lines, number in scopes:
        if kind in ("id", "status"):
            vocabulary = {_canonical(kind, row[name]): row[name] for row in entry["expected"]}
            stated, negated = set(), set()
            for canonical, value in vocabulary.items():
                for start, _ in _spans(kind, value, text):
                    (negated if kind == "status" and _NEGATED.search(text, 0, start) else stated).add(canonical)
            if stated or negated:
                passed = stated == {_canonical(kind, expected)} and _canonical(kind, expected) not in negated
                if not passed and observed is not None:
                    record(sorted(stated) + [f"not {v}" for v in sorted(negated)])
                return passed
            continue
        if kind == "reason":
            expected_list = expected if isinstance(expected, list) else [expected]
            accepted = {_canonical("reason", item) for item in expected_list}
            vocabulary = {}
            for row in entry["expected"]:
                vals = row[name] if isinstance(row[name], list) else [row[name]]
                for item in vals:
                    vocabulary[_canonical("reason", item)] = item
            stated, negated = set(), set()
            for canonical, value in vocabulary.items():
                for start, _ in _spans("reason", value, text):
                    (negated if _REASON_NEGATED.search(text, 0, start) else stated).add(canonical)
            if stated or negated:
                foreign = stated - accepted
                passed = bool(stated & accepted) and not foreign and not (negated & accepted)
                if not passed and observed is not None:
                    record(sorted(stated) + [f"not {v}" for v in sorted(negated)])
                return passed
            continue
        instants = _instants(text)
        if kind == "instant":
            stated = {value for _, _, value in instants if value is not None}
            if stated:
                passed = stated == {expected_instant(expected)}
                if not passed and observed is not None:
                    record(v.isoformat() for v in sorted(stated))
                return passed
            continue
        hidden = list(text)
        spans = [(start, end) for start, end, _ in instants]
        spans += [span for row in entry["expected"] for field, other in entry["fields"].items() if other == "id"
                  for span in _spans("id", row[field], text)]
        if kind == "number":
            spans += [match.span() for match in _AMOUNT.finditer(text) if match["before"] or match["after"]]
        for start, end in spans:
            hidden[start:end] = " " * (end - start)
        masked = "".join(hidden)
        if kind in ("number", "amount"):
            masked = _mask_foreign_metrics(masked, name, entry)
        if kind == "number":
            found = _numbers(masked, qualifier)
            if not found and qualifier is not None and lines is not None:
                found = _table_numbers(lines, number, qualifier)
            if found:
                passed = _decimals_equal(found, Decimal(str(expected)))
                if not passed and observed is not None:
                    record(decimal_text(v) for v in found)
                return passed
            continue
        marked = [(code, value) for code, value in _amounts(masked) if code == qualifier]
        if marked:
            passed = {value for _, value in marked} == {Decimal(str(expected))}
            if not passed and observed is not None:
                record(f"{decimal_text(v)} {code}" for code, v in marked)
            return passed
        if lines is not None and (bare := _table_amounts(lines, number, qualifier)):
            passed = set(bare) == {Decimal(str(expected))}
            if not passed and observed is not None:
                record(f"{decimal_text(v)} {qualifier}" for v in bare)
            return passed
    return None
