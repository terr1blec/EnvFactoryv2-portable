"""PatchRepo: isolated virtual repository and execution sandbox for CodePatchBench.

The bench engineer's member of CodePatchBench. It owns the virtual repository
``halcyon/pricing-core`` on ``main``, applies verified bounded diffs to a Python
3.11 worktree, records immutable 40-hex revision digests, executes the regression
suite offline under a resource-bounded sandbox, measures coverage, exports
deterministic run logs and promotes ``main`` only on a matching merge approval.
"""

from __future__ import annotations

import ast
import difflib
import hashlib
import re
import sys
import traceback
import types
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Fixed contracts of the bench
# ---------------------------------------------------------------------------

TICKET_ID = "CHG-2041"
REPO = "halcyon/pricing-core"
BRANCH = "main"
BASE_LABEL = "8e5a2f0"
BASE_DIGEST = "8e5a2f0c1d7b4a6f9e3c2d8b1f0a7c6e5d4b3a21"
CANDIDATE_A_DIGEST = "3f9c1a7d5b2e6480c9d1b0a6f4e2d7c8b5a19034"
CANDIDATE_B_DIGEST = "b41d7e0a92c3f586d0e1a4b7c9f2d8365a0e7c14"
OPENING_TIME = "2026-07-20T14:00:00+00:00"
OPENING_STAMP = "2026-07-20T14:00:00Z"
MERGE_WINDOW_ENDS_AT = "2026-07-21T18:00:00Z"
RELEASE_TRAIN = "2026.07.22"
INVENTORY_ID = "inv-2041-v1"
MAX_DIFF_CHARS = 20000
MAX_SCOPE_ENTRIES = 20
MAX_PAGE_LINES = 200

ANCHOR_DIGESTS: Dict[str, str] = {
    "pricing/quotes.py": "sha256:5f1c9a7e3b2d8460",
    "tests/test_quotes.py": "sha256:c4a8e0d61f3b7925",
}
ANCHOR_PATHS = ("pricing/quotes.py", "tests/test_quotes.py")

INVENTORY_NODES: List[str] = [
    "tests/test_discounts.py::test_flat_discount",
    "tests/test_discounts.py::test_negative_rate_rejected",
    "tests/test_discounts.py::test_rate_above_one_rejected",
    "tests/test_quotes.py::test_quote_total_rounding",
    "tests/test_quotes.py::test_currency_pair",
    "tests/test_shipping.py::test_zone_matrix",
]

# ---------------------------------------------------------------------------
# Repository fixture content (base tree, candidate A tree, candidate B tree)
# ---------------------------------------------------------------------------

BASE_INIT = '''"""Pricing core package for the Halcyon quote service."""

__version__ = "2026.07.0"
'''

BASE_DISCOUNTS = '''"""Discount rules for the pricing-core quote service.

Money is expressed in integer cents; discount_rate is a decimal fraction
between 0.0 and 1.0 inclusive.
"""

from decimal import Decimal, ROUND_HALF_UP

MIN_RATE = Decimal("0.0")
MAX_RATE = Decimal("1.0")


def _rate(discount_rate):
    return Decimal(str(discount_rate))


def discount_amount(amount_cents, discount_rate):
    rate = _rate(discount_rate)
    cents = Decimal(amount_cents) * rate
    return int(cents.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def discounted_total(amount_cents, discount_rate):
    return int(amount_cents) - discount_amount(amount_cents, discount_rate)
'''

A_DISCOUNTS = '''"""Discount rules for the pricing-core quote service.

Money is expressed in integer cents; discount_rate is a decimal fraction
between 0.0 and 1.0 inclusive.
"""

from decimal import Decimal, ROUND_HALF_UP
import numbers
from typing import Iterable

MIN_RATE = Decimal("0.0")
MAX_RATE = Decimal("1.0")


def _rate(discount_rate):
    return Decimal(str(discount_rate))


def validate_rate(discount_rate):
    """Return discount_rate as a Decimal inside the supported range."""
    if isinstance(discount_rate, bool) or not isinstance(discount_rate, numbers.Real):
        raise TypeError("discount_rate must be a real number")
    rate = _rate(discount_rate)
    if rate < MIN_RATE:
        raise ValueError("discount_rate must not be negative")
    if rate > MAX_RATE:
        raise ValueError("discount_rate must not exceed 1.0")
    return rate


def discount_amount(amount_cents, discount_rate):
    """Return the discount for amount_cents at discount_rate, rounded HALF_UP."""
    rate = validate_rate(discount_rate)
    cents = Decimal(amount_cents) * rate
    return int(cents.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def discounted_total(amount_cents, discount_rate):
    """Return amount_cents minus the discount at discount_rate."""
    rate = validate_rate(discount_rate)
    if amount_cents < 0:
        raise ValueError("amount_cents must not be negative, got {0}".format(amount_cents))
    discount = Decimal(amount_cents) * rate
    rounded = discount.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(amount_cents) - int(rounded)
'''

B_DISCOUNTS = '''"""Discount rules for the pricing-core quote service.

Money is expressed in integer cents; discount_rate is a decimal fraction
between 0.0 and 1.0 inclusive.
"""

from decimal import Decimal, ROUND_HALF_UP
import numbers

MIN_RATE = Decimal("0.0")
MAX_RATE = Decimal("1.0")


def _rate(discount_rate):
    return Decimal(str(discount_rate))


def validate_rate(discount_rate):
    """Return discount_rate as a Decimal inside the supported range."""
    if isinstance(discount_rate, bool) or not isinstance(discount_rate, numbers.Real):
        raise TypeError("discount_rate must be a real number")
    rate = _rate(discount_rate)
    if rate < MIN_RATE:
        raise ValueError("discount_rate must not be negative")
    if rate > MAX_RATE:
        raise ValueError("discount_rate must not exceed 1.0")
    return rate


def discount_amount(amount_cents, discount_rate):
    """Return the discount for amount_cents at discount_rate, rounded HALF_UP."""
    rate = validate_rate(discount_rate)
    cents = Decimal(amount_cents) * rate
    return int(cents.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def discounted_total(amount_cents, discount_rate):
    """Return amount_cents minus the discount at discount_rate."""
    rate = validate_rate(discount_rate)
    if amount_cents < 0:
        raise ValueError(
            "amount_cents must not be negative, got {0}".format(amount_cents)
        )
    discount = Decimal(amount_cents) * rate
    rounded = discount.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(amount_cents) - int(rounded)
'''

BASE_SHIPPING = '''"""Shipping zone rates for the pricing-core quote service."""

ZONE_RATES = {
    "domestic": 0,
    "regional": 450,
    "international": 1200,
}


def zone_rate(zone):
    """Return the shipping rate in cents for one zone."""
    return ZONE_RATES[zone]
'''

BASE_QUOTES = '''"""Quote totals and currency pairing for the pricing-core quote service.

All money values are integer cents. No currency conversion is applied here;
a currency pair is only formatted and validated.
"""

SUPPORTED_CURRENCIES = ("USD", "EUR", "GBP")


def quote_total(unit_cents, quantity):
    """Return the quote total in cents for unit_cents times quantity."""
    if quantity < 1:
        raise ValueError("quantity must be at least 1")
    return int(unit_cents) * int(quantity)


def currency_pair(base, quote):
    """Return the base/quote pair label after validating both currencies."""
    for code in (base, quote):
        if code not in SUPPORTED_CURRENCIES:
            raise ValueError("unsupported currency {0}".format(code))
    return "{0}/{1}".format(base, quote)
'''

BASE_TEST_DISCOUNTS = '''"""Regression tests for pricing.discounts."""

import pytest

from pricing.discounts import discount_amount, discounted_total


def test_flat_discount():
    assert discounted_total(1000, 0.15) == 850


def test_negative_rate_rejected():
    with pytest.raises(ValueError):
        discounted_total(1000, -0.1)


def test_rate_above_one_rejected():
    with pytest.raises(ValueError):
        discount_amount(1000, 1.5)
'''

FIXED_TEST_DISCOUNTS = '''"""Regression tests for pricing.discounts."""

import pytest

from pricing.discounts import discount_amount, discounted_total


def test_flat_discount():
    """A 15 percent discount on 10.00 dollars leaves 8.50 dollars."""
    assert discounted_total(1000, 0.15) == 850


def test_negative_rate_rejected():
    """Quote-time validation rejects a negative discount rate."""
    with pytest.raises(ValueError, match="must not be negative"):
        discounted_total(1000, -0.1)


def test_rate_above_one_rejected():
    """Quote-time validation rejects a discount rate above one."""
    with pytest.raises(ValueError, match="must not exceed 1.0"):
        discount_amount(1000, 1.5)
'''

BASE_TEST_QUOTES = '''"""Quote total and currency pair tests for the pricing-core quote service."""

import pytest

from pricing.quotes import currency_pair, quote_total


def test_quote_total_rounding():
    """Two units of 12.99 dollars totals 25.98 dollars in cents."""
    assert quote_total(1299, 2) == 2598


def test_currency_pair():
    """A supported pair keeps its exact wire spelling."""
    assert currency_pair("USD", "EUR") == "USD/EUR"
    with pytest.raises(ValueError):
        currency_pair("USD", "JPY")
'''

BASE_TEST_SHIPPING = '''"""Zone matrix tests for the pricing-core quote service."""

import pytest

from pricing.shipping import zone_rate

ZONE_ROWS = None


def test_zone_matrix():
    if ZONE_ROWS is None:
        pytest.skip("zone table fixture pending")
    for zone, expected in ZONE_ROWS.items():
        assert zone_rate(zone) == expected
'''

# Candidate B keeps the same six node ids but also exercises discount_amount with a
# valid rate, so the changed lines of its discount_amount body really execute.
B_TEST_DISCOUNTS = '''"""Regression tests for pricing.discounts."""

import pytest

from pricing.discounts import discount_amount, discounted_total


def test_flat_discount():
    """A 15 percent discount on 10.00 dollars leaves 8.50 dollars."""
    assert discounted_total(1000, 0.15) == 850 and discount_amount(1000, 0.15) == 150


def test_negative_rate_rejected():
    """Quote-time validation rejects a negative discount rate."""
    with pytest.raises(ValueError, match="must not be negative"):
        discounted_total(1000, -0.1)


def test_rate_above_one_rejected():
    """Quote-time validation rejects a discount rate above one."""
    with pytest.raises(ValueError, match="must not exceed 1.0"):
        discount_amount(1000, 1.5)
'''

FIXED_TEST_SHIPPING = '''"""Zone matrix tests for the pricing-core quote service."""

from pricing.shipping import ZONE_RATES

ZONE_ROWS = {
    "domestic": 0,
    "regional": 450,
    "international": 1200,
}


def test_zone_matrix():
    """The local zone fixture matches the shipping zone table."""
    assert ZONE_RATES == ZONE_ROWS
'''

BASE_TEST_INIT = '''"""Test package for the pricing-core quote service."""
'''

BASE_FILES: Dict[str, str] = {
    "pricing/__init__.py": BASE_INIT,
    "pricing/discounts.py": BASE_DISCOUNTS,
    "pricing/quotes.py": BASE_QUOTES,
    "pricing/shipping.py": BASE_SHIPPING,
    "tests/__init__.py": BASE_TEST_INIT,
    "tests/test_discounts.py": BASE_TEST_DISCOUNTS,
    "tests/test_quotes.py": BASE_TEST_QUOTES,
    "tests/test_shipping.py": BASE_TEST_SHIPPING,
}


def candidate_files(revision_label: str) -> Dict[str, str]:
    """Return the full candidate tree for a registered revision label."""
    files = dict(BASE_FILES)
    if revision_label == "r-2041-a":
        files["pricing/discounts.py"] = A_DISCOUNTS
        files["tests/test_discounts.py"] = FIXED_TEST_DISCOUNTS
    elif revision_label == "r-2041-b":
        files["pricing/discounts.py"] = B_DISCOUNTS
        files["tests/test_discounts.py"] = B_TEST_DISCOUNTS
        files["tests/test_shipping.py"] = FIXED_TEST_SHIPPING
    return files


def diff_text(old_files: Dict[str, str], new_files: Dict[str, str]) -> str:
    """Render the canonical unified diff between two virtual trees."""
    chunks: List[str] = []
    for path in sorted(set(old_files) | set(new_files)):
        old = old_files.get(path)
        new = new_files.get(path)
        if old == new:
            continue
        old_lines = (old or "").splitlines(keepends=True)
        new_lines = (new or "").splitlines(keepends=True)
        chunks.extend(
            difflib.unified_diff(old_lines, new_lines, fromfile=path, tofile=path, lineterm="\n")
        )
    return "".join(chunks)


# ---------------------------------------------------------------------------
# Small derivation helpers
# ---------------------------------------------------------------------------


def sha256_hex(text: str) -> str:
    """Return the lowercase hex sha256 of the UTF-8 bytes of text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def content_digest(path: str, content: str) -> str:
    """Return the tracked-file content digest (contract value for anchors)."""
    anchor = ANCHOR_DIGESTS.get(path)
    if anchor is not None:
        return anchor
    return "sha256:" + sha256_hex(content)[:16]


def manifest_digest(files: Dict[str, str]) -> str:
    """Return the 64-hex content-manifest digest over a whole virtual tree."""
    parts = []
    for path in sorted(files):
        parts.append("{0}:{1}".format(path, sha256_hex(files[path])))
    return sha256_hex("\n".join(parts))


def derived_revision_digest(files: Dict[str, str], base: str) -> str:
    """Return a derived 40-hex digest for an unregistered upstream label."""
    return sha256_hex("revision:{0}:{1}".format(base, manifest_digest(files)))[:40]


def discover_nodes(files: Dict[str, str]):
    """Collect pytest-style node ids from a virtual tree (source order per file)."""
    nodes: List[str] = []
    errors: List[str] = []
    for path in sorted(files):
        if not path.startswith("tests/") or not path.endswith(".py"):
            continue
        if path.endswith("__init__.py"):
            continue
        try:
            module = ast.parse(files[path], filename=path)
        except SyntaxError as exc:
            errors.append(
                "{0}:{1}: {2}".format(path, exc.lineno or 0, exc.msg)
            )
            continue
        for node in module.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name.startswith("test_"):
                    nodes.append("{0}::{1}".format(path, node.name))
    return nodes, errors


def ast_reports(files: Dict[str, str], paths: List[str]) -> List["AstFileReport"]:
    """Parse each changed Python file and report syntax errors verbatim."""
    reports: List[AstFileReport] = []
    for path in sorted(paths):
        if not path.endswith(".py") or path not in files:
            continue
        try:
            ast.parse(files[path], filename=path)
        except SyntaxError as exc:
            reports.append(
                AstFileReport(
                    path=path,
                    status="syntax_error",
                    msg=str(exc.msg),
                    lineno=int(exc.lineno or 0),
                    offset=int(exc.offset or 0),
                    text=(exc.text or "").rstrip("\n"),
                )
            )
        else:
            reports.append(AstFileReport(path=path, status="ok"))
    return reports


def parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant carrying an explicit offset."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp must be a non-empty ISO-8601 string")
    text = value.strip()
    if text[-1] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("timestamp must carry an explicit UTC offset")
    return parsed.astimezone(timezone.utc)


def format_instant(moment: datetime) -> str:
    """Render an instant as an ISO-8601 UTC string ending in Z."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def error(code: str, message: str, field: Optional[str] = None) -> Dict[str, object]:
    """Build the native refusal envelope."""
    body: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class AstFileReport(BaseModel):
    """AST parse outcome for one changed module."""

    path: str
    status: Literal["ok", "syntax_error"] = "ok"
    msg: Optional[str] = None
    lineno: Optional[int] = None
    offset: Optional[int] = None
    text: Optional[str] = None


class Discovery(BaseModel):
    """pytest discovery outcome for one virtual tree."""

    collected: int = 0
    matches_inventory: bool = False
    node_ids: List[str] = Field(default_factory=list)
    collection_errors: List[str] = Field(default_factory=list)
    rootdir: str = "."


class TreeFile(BaseModel):
    """One tracked file inside a revision snapshot."""

    revision_digest: str
    path: str
    content: str
    content_digest: str
    byte_count: int = 0
    line_count: int = 0
    changed_in: Optional[str] = None
    in_scope: bool = False


class Revision(BaseModel):
    """Immutable revision record bound to one 40-hex digest."""

    revision_label: str
    revision_digest: str
    base_digest: str
    ticket_id: str = TICKET_ID
    diff_sha256: str = ""
    source: Literal["base", "diff"] = "diff"
    content_manifest_sha256: str = ""
    inventory_id: str = INVENTORY_ID
    scope: List[str] = Field(default_factory=list)
    files_changed: int = 0
    lines_added: int = 0
    lines_removed: int = 0
    changed_lines_total: int = 0
    changed_lines: Dict[str, List[int]] = Field(default_factory=dict)
    ast_status: Literal["passed", "failed"] = "passed"
    ast_reports: List[AstFileReport] = Field(default_factory=list)
    discovery: Discovery = Field(default_factory=Discovery)
    applied_at: str = ""
    is_base: bool = False


class RepoBranch(BaseModel):
    """The main branch pointer of the virtual repository."""

    repo: str = REPO
    branch: str = BRANCH
    current_label: str = BASE_LABEL
    current_digest: str = BASE_DIGEST
    previous_digest: Optional[str] = None
    merge_record_id: Optional[str] = None
    last_promoted_at: Optional[str] = None


class CoverageFileSummary(BaseModel):
    """Bounded per-file coverage summary."""

    path: str
    statements: int = 0
    covered: int = 0
    missing: int = 0


class Proposal(BaseModel):
    """Registered candidate contract identity plus its canonical diff copy."""

    revision_label: str
    revision_digest: str
    base_digest: str
    ticket_id: str = TICKET_ID
    diff_sha256: str
    diff_text: str
    scope: List[str] = Field(default_factory=list)
    files_changed: int = 0
    lines_added: int = 0
    lines_removed: int = 0
    changed_lines_total: int = 0
    changed_lines: Dict[str, List[int]] = Field(default_factory=dict)


class DiffIntake(BaseModel):
    """The member's received copy of a peer-owned diff."""

    revision_label: str
    ticket_id: str = TICKET_ID
    declared_diff_sha256: str
    stored_text_sha256: str
    byte_count: int = 0
    line_count: int = 0
    base_digest: str = BASE_DIGEST
    scope: List[str] = Field(default_factory=list)
    received_at: str = OPENING_STAMP
    applied_revision_digest: Optional[str] = None


class Inventory(BaseModel):
    """Read-only reference copy of the required regression inventory."""

    inventory_id: str = INVENTORY_ID
    ticket_id: str = TICKET_ID
    required_node_ids: List[str] = Field(default_factory=list)
    required_count: int = 0
    skips_allowed: bool = False
    owner: str = "qa.reviewer"


class CollectionError(BaseModel):
    """A collection or import error observed during one run."""

    path: str
    message: str


class RunNode(BaseModel):
    """Outcome of one collected node in one run."""

    node_id: str
    status: Literal["passed", "failed", "skipped"] = "passed"
    reason: Optional[str] = None
    message: Optional[str] = None


class RunTotals(BaseModel):
    """Counters over one run's node rows."""

    collected: int = 0
    passed: int = 0
    skipped: int = 0
    failed: int = 0


class SandboxLimits(BaseModel):
    """Resource snapshot of the offline execution sandbox."""

    python: str = "3.11"
    vcpu: int = 2
    memory_mib: int = 512
    wall_seconds: int = 30
    network: bool = False
    hash_seed: int = 0
    cache_provider: str = "disabled"
    bytecode: str = "off"


class Run(BaseModel):
    """Immutable, replayable run manifest."""

    run_id: str
    ticket_id: str = TICKET_ID
    revision_label: str
    revision_digest: str
    inventory_id: str = INVENTORY_ID
    mode: Literal["full", "selected"] = "full"
    selected_paths: List[str] = Field(default_factory=list)
    nodes: List[RunNode] = Field(default_factory=list)
    totals: RunTotals = Field(default_factory=RunTotals)
    verdict: Literal["verified", "partial", "incomplete_skipped", "failed"] = "failed"
    exit_code: int = 0
    collection_errors: List[CollectionError] = Field(default_factory=list)
    timed_out: bool = False
    note: Optional[str] = None
    sandbox: SandboxLimits = Field(default_factory=SandboxLimits)
    started_at: str = ""
    finished_at: str = ""
    duration_ms: int = 0
    coverage_id: Optional[str] = None
    executed_lines: Dict[str, List[int]] = Field(default_factory=dict)


class CoverageRecord(BaseModel):
    """Revision-bound coverage measurement materialised once per run."""

    coverage_id: str
    run_id: str
    revision_digest: str
    statements: int = 0
    covered: int = 0
    ratio: float = 0.0
    missing_lines: int = 0
    files: List[CoverageFileSummary] = Field(default_factory=list)
    changed_lines_total: int = 0
    changed_lines_covered: int = 0
    verdict: Literal["verified", "insufficient"] = "insufficient"
    measured_at: str = ""


class LogLine(BaseModel):
    """One line of a deterministic run log."""

    seq: int
    level: Literal["info", "error"] = "info"
    text: str


class LogExport(BaseModel):
    """Append-once portable run-log export."""

    export_id: str
    log_ref: str
    run_id: str
    revision_digest: str
    line_count: int = 0
    export_sha256: str = ""
    chain_head: str = ""
    chain_state: Literal["intact"] = "intact"
    lines: List[LogLine] = Field(default_factory=list)
    created_at: str = ""


class UnaffectedAnchor(BaseModel):
    """Content-digest comparison for a file the change must not touch."""

    path: str
    content_digest: str
    same_as_base: bool = True


class MergeRecord(BaseModel):
    """Terminal promotion record."""

    merge_record_id: str
    ticket_id: str = TICKET_ID
    approval_id: str
    decision: str = "approved"
    revision_digest: str
    from_digest: str
    evidence_refs: List[str] = Field(default_factory=list)
    decided_at: str = ""
    promoted_at: str = ""
    unaffected_check: List[UnaffectedAnchor] = Field(default_factory=list)


class ApprovalReceipt(BaseModel):
    """The peer's merge approval recorded verbatim when consumed."""

    approval_id: str
    ticket_id: str = TICKET_ID
    revision_digest: str
    decision: str = "approved"
    evidence_refs: List[str] = Field(default_factory=list)
    decided_at: str = ""
    consumed_by: Optional[str] = None
    consumed_at: Optional[str] = None


# ---------------------------------------------------------------------------
# Opening world
# ---------------------------------------------------------------------------


def default_tree_files() -> Dict[str, TreeFile]:
    """Materialise the base tree snapshot under the base digest."""
    snapshot: Dict[str, TreeFile] = {}
    for path, content in BASE_FILES.items():
        snapshot["{0}::{1}".format(BASE_DIGEST, path)] = TreeFile(
            revision_digest=BASE_DIGEST,
            path=path,
            content=content,
            content_digest=content_digest(path, content),
            byte_count=len(content.encode("utf-8")),
            line_count=len(content.splitlines()),
            changed_in=None,
            in_scope=False,
        )
    return snapshot


def default_revisions() -> Dict[str, Revision]:
    """Record the base revision itself."""
    nodes, errors = discover_nodes(BASE_FILES)
    report = ast_reports(BASE_FILES, sorted(BASE_FILES))
    return {
        BASE_DIGEST: Revision(
            revision_label=BASE_LABEL,
            revision_digest=BASE_DIGEST,
            base_digest=BASE_DIGEST,
            diff_sha256="",
            source="base",
            content_manifest_sha256=manifest_digest(BASE_FILES),
            scope=[],
            ast_status="passed",
            ast_reports=report,
            discovery=Discovery(
                collected=len(nodes),
                matches_inventory=nodes == INVENTORY_NODES,
                node_ids=nodes,
                collection_errors=errors,
            ),
            applied_at=OPENING_STAMP,
            is_base=True,
        )
    }


# Changed executable lines of the registered candidates: added or modified lines of
# the new file that the canonical full suite actually executes. A run only counts
# one of these lines when its own trace reaches that exact file line.
A_CHANGED_LINES: Dict[str, List[int]] = {
    "pricing/discounts.py": [8, 9, 19, 21, 23, 24, 25, 26, 27, 28, 33, 40, 43, 44, 45],
    "tests/test_discounts.py": [15, 16, 21],
}

B_CHANGED_LINES: Dict[str, List[int]] = {
    "pricing/discounts.py": [
        8, 15, 18, 20, 22, 23, 24, 25, 26, 27,
        30, 32, 33, 34, 37, 39, 40, 44, 45, 46,
    ],
    "tests/test_discounts.py": [3, 5, 8, 10, 13, 15, 16, 19, 21, 22],
    "tests/test_shipping.py": [3, 5, 12, 14],
}


def default_proposals() -> Dict[str, Proposal]:
    """Registered candidate identities plus their canonical diff copies."""
    proposals: Dict[str, Proposal] = {}
    specs = [
        (
            "r-2041-a",
            CANDIDATE_A_DIGEST,
            "9a0c4e7b1d2f8365a0c9e4b7d1f2a8365c0e9b7d4a1f2c6e8b0d3a5f7c9e1b42",
            ["pricing/discounts.py", "tests/test_discounts.py"],
            2,
            26,
            4,
            A_CHANGED_LINES,
        ),
        (
            "r-2041-b",
            CANDIDATE_B_DIGEST,
            "c7e1a9b3d5f702468ace13579bdf2468c0e1a3b5d7f902468acebdf13579bdf2",
            ["pricing/discounts.py", "tests/test_discounts.py", "tests/test_shipping.py"],
            3,
            34,
            6,
            B_CHANGED_LINES,
        ),
    ]
    for (label, digest, diff_sha, scope, files_changed, added, removed,
         changed_lines) in specs:
        text = diff_text(BASE_FILES, candidate_files(label))
        mapped = {path: sorted(set(lines)) for path, lines in changed_lines.items()}
        proposals[label] = Proposal(
            revision_label=label,
            revision_digest=digest,
            base_digest=BASE_DIGEST,
            diff_sha256=diff_sha,
            diff_text=text,
            scope=list(scope),
            files_changed=files_changed,
            lines_added=added,
            lines_removed=removed,
            changed_lines_total=sum(len(lines) for lines in mapped.values()),
            changed_lines=mapped,
        )
    return proposals


def default_intakes() -> Dict[str, DiffIntake]:
    """The opening intake copy of candidate A at proposals/CHG-2041.patch."""
    text = diff_text(BASE_FILES, candidate_files("r-2041-a"))
    entry = DiffIntake(
        revision_label="r-2041-a",
        declared_diff_sha256="9a0c4e7b1d2f8365a0c9e4b7d1f2a8365c0e9b7d4a1f2c6e8b0d3a5f7c9e1b42",
        stored_text_sha256=sha256_hex(text),
        byte_count=len(text.encode("utf-8")),
        line_count=len(text.splitlines()),
        base_digest=BASE_DIGEST,
        scope=["pricing/discounts.py", "tests/test_discounts.py"],
        received_at=OPENING_STAMP,
    )
    return {"r-2041-a": entry}


def default_inventories() -> Dict[str, Inventory]:
    """Read-only reference copy of the required inventory owned by PatchTests."""
    return {
        INVENTORY_ID: Inventory(
            required_node_ids=list(INVENTORY_NODES),
            required_count=len(INVENTORY_NODES),
            skips_allowed=False,
        )
    }


class MainModel(BaseModel):
    """Complete PatchRepo state."""

    current_time: str = OPENING_TIME
    branch: RepoBranch = Field(default_factory=RepoBranch)
    tree_files: Dict[str, TreeFile] = Field(default_factory=default_tree_files)
    revisions: Dict[str, Revision] = Field(default_factory=default_revisions)
    revision_labels: Dict[str, str] = Field(
        default_factory=lambda: {BASE_LABEL: BASE_DIGEST}
    )
    proposals: Dict[str, Proposal] = Field(default_factory=default_proposals)
    intakes: Dict[str, DiffIntake] = Field(default_factory=default_intakes)
    inventories: Dict[str, Inventory] = Field(default_factory=default_inventories)
    runs: Dict[str, Run] = Field(default_factory=dict)
    coverage_records: Dict[str, CoverageRecord] = Field(default_factory=dict)
    log_exports: Dict[str, LogExport] = Field(default_factory=dict)
    merge_records: Dict[str, MergeRecord] = Field(default_factory=dict)
    approvals: Dict[str, ApprovalReceipt] = Field(default_factory=dict)
    run_seq: int = 0
    merge_seq: int = 0


DATABASE_SCHEMA = [
    AstFileReport,
    Discovery,
    TreeFile,
    Revision,
    RepoBranch,
    CoverageFileSummary,
    Proposal,
    DiffIntake,
    Inventory,
    CollectionError,
    RunNode,
    RunTotals,
    SandboxLimits,
    Run,
    CoverageRecord,
    LogLine,
    LogExport,
    UnaffectedAnchor,
    MergeRecord,
    ApprovalReceipt,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/branch",
        "/tree_files",
        "/revisions",
        "/revision_labels",
        "/proposals",
        "/intakes",
        "/inventories",
        "/runs",
        "/coverage_records",
        "/log_exports",
        "/merge_records",
        "/approvals",
    ],
    "advance": ["/intakes", "/proposals"],
    "protected": [
        "/branch/current_digest",
        "/tree_files/*/revision_digest",
        "/tree_files/*/path",
        "/revisions/*/revision_digest",
        "/revisions/*/revision_label",
        "/runs/*/run_id",
        "/coverage_records/*/coverage_id",
        "/log_exports/*/export_sha256",
        "/merge_records/*/merge_record_id",
        "/approvals/*/approval_id",
    ],
    "collections": {
        "/revisions": {"key": "revision_digest"},
        "/runs": {
            "key": "run_id",
            "counter": "/run_seq",
            "counter_prefix": "run-2041-",
            "counter_offset": 0,
        },
        "/coverage_records": {"key": "coverage_id"},
        "/log_exports": {"key": "export_id"},
        "/merge_records": {
            "key": "merge_record_id",
            "counter": "/merge_seq",
            "counter_prefix": "m-2041-",
            "counter_offset": 0,
        },
        "/approvals": {"key": "approval_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of a Seed or Advance edit of the state."""

    revisions = after.get("revisions") or {}
    for key, revision in revisions.items():
        if key != revision.get("revision_digest"):
            raise ValueError(
                "revisions[{0}] must be keyed by revision_digest {1}".format(
                    key, revision.get("revision_digest")
                )
            )

    tree = after.get("tree_files") or {}
    for key, item in tree.items():
        expected = "{0}::{1}".format(item.get("revision_digest"), item.get("path"))
        if key != expected:
            raise ValueError(
                "tree_files[{0}] must be keyed as revision_digest::path ({1})".format(key, expected)
            )
        if item.get("revision_digest") not in revisions:
            raise ValueError(
                "tree_files[{0}] points at unknown revision digest {1}".format(
                    key, item.get("revision_digest")
                )
            )

    runs = after.get("runs") or {}
    for key, run in runs.items():
        if key != run.get("run_id"):
            raise ValueError("runs[{0}] must be keyed by run_id {1}".format(key, run.get("run_id")))
        if run.get("revision_digest") not in revisions:
            raise ValueError(
                "runs[{0}] references unknown revision digest {1}".format(
                    key, run.get("revision_digest")
                )
            )
        nodes = run.get("nodes") or []
        totals = run.get("totals") or {}
        if int(totals.get("collected", -1)) != len(nodes):
            raise ValueError(
                "runs[{0}] totals.collected {1} must equal its {2} node rows".format(
                    key, totals.get("collected"), len(nodes)
                )
            )
        outcome = sum(int(totals.get(field, 0)) for field in ("passed", "skipped", "failed"))
        if outcome != len(nodes):
            raise ValueError(
                "runs[{0}] passed+skipped+failed must equal its {1} node rows".format(key, len(nodes))
            )

    for key, record in (after.get("coverage_records") or {}).items():
        run = runs.get(record.get("run_id"))
        if run is None:
            raise ValueError(
                "coverage_records[{0}] references unknown run {1}".format(key, record.get("run_id"))
            )
        if record.get("revision_digest") != run.get("revision_digest"):
            raise ValueError(
                "coverage_records[{0}] digest {1} must equal its run digest {2}".format(
                    key, record.get("revision_digest"), run.get("revision_digest")
                )
            )

    for key, export in (after.get("log_exports") or {}).items():
        run = runs.get(export.get("run_id"))
        if run is None:
            raise ValueError(
                "log_exports[{0}] references unknown run {1}".format(key, export.get("run_id"))
            )
        if export.get("revision_digest") != run.get("revision_digest"):
            raise ValueError(
                "log_exports[{0}] digest {1} must equal its run digest {2}".format(
                    key, export.get("revision_digest"), run.get("revision_digest")
                )
            )
        if int(export.get("line_count", -1)) != len(export.get("lines") or []):
            raise ValueError(
                "log_exports[{0}] line_count {1} must equal its {2} stored lines".format(
                    key, export.get("line_count"), len(export.get("lines") or [])
                )
            )

    for key, record in (after.get("merge_records") or {}).items():
        if record.get("revision_digest") not in revisions:
            raise ValueError(
                "merge_records[{0}] references unknown revision digest {1}".format(
                    key, record.get("revision_digest")
                )
            )
        if record.get("approval_id") not in (after.get("approvals") or {}):
            raise ValueError(
                "merge_records[{0}] references unknown approval {1}".format(
                    key, record.get("approval_id")
                )
            )

    for key, run in (before.get("runs") or {}).items():
        if key in runs and runs[key].get("revision_digest") != run.get("revision_digest"):
            raise ValueError(
                "runs[{0}] is committed history and cannot change its revision digest".format(key)
            )
    for key, export in (before.get("log_exports") or {}).items():
        if key in (after.get("log_exports") or {}):
            if export.get("export_sha256") != after["log_exports"][key].get("export_sha256"):
                raise ValueError(
                    "log_exports[{0}] is append-only and cannot change its export_sha256".format(key)
                )


class DiffRefusal(Exception):
    """Raised when a unified diff cannot be parsed, scoped or applied."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def clean_diff_path(raw: str) -> str:
    """Normalise a diff header path (strip quoting and a/ or b/ prefixes)."""
    text = raw.strip()
    if len(text) > 1 and text.startswith('"') and text.endswith('"'):
        text = text[1:-1]
    if "\t" in text:
        text = text.split("\t")[0]
    for prefix in ("a/", "b/"):
        if text.startswith(prefix):
            return text[len(prefix):]
    return text


def parse_unified_diff(text: str) -> List[dict]:
    """Parse a strict unified diff: file headers, counted hunks, ordered hunks."""
    lines = text.split("\n")
    patches: List[dict] = []
    index = 0
    total = len(lines)
    while index < total:
        raw = lines[index]
        if not raw.strip():
            index += 1
            continue
        if not raw.startswith("--- "):
            raise DiffRefusal(
                "malformed_diff",
                "expected a '--- ' file header, found {0!r}".format(raw[:80]),
                "diff_text",
            )
        if index + 1 >= total or not lines[index + 1].startswith("+++ "):
            raise DiffRefusal(
                "malformed_diff",
                "file header {0!r} is not followed by a '+++ ' header".format(raw[:80]),
                "diff_text",
            )
        old_path = clean_diff_path(raw[4:])
        new_path = clean_diff_path(lines[index + 1][4:])
        if not old_path or not new_path:
            raise DiffRefusal("malformed_diff", "a diff header is missing its file path", "diff_text")
        if old_path != new_path:
            raise DiffRefusal(
                "malformed_diff",
                "renames are not supported: {0} -> {1}".format(old_path, new_path),
                "diff_text",
            )
        path = new_path
        index += 2
        hunks: List[dict] = []
        while index < total:
            header = lines[index]
            if header.startswith("--- ") and index + 1 < total and lines[index + 1].startswith("+++ "):
                break
            if not header.startswith("@@"):
                if not header.strip():
                    index += 1
                    continue
                raise DiffRefusal(
                    "malformed_diff",
                    "a hunk of {0} must start with '@@', found {1!r}".format(path, header[:80]),
                    "diff_text",
                )
            match = HUNK_RE.match(header)
            if match is None:
                raise DiffRefusal(
                    "malformed_diff",
                    "invalid hunk header {0!r} in {1}".format(header[:80], path),
                    "diff_text",
                )
            old_start = int(match.group(1))
            old_count = int(match.group(2)) if match.group(2) is not None else 1
            new_start = int(match.group(3))
            new_count = int(match.group(4)) if match.group(4) is not None else 1
            index += 1
            body: List[tuple] = []
            old_seen = 0
            new_seen = 0
            while old_seen < old_count or new_seen < new_count:
                if index >= total:
                    raise DiffRefusal(
                        "malformed_diff",
                        "hunk {0!r} of {1} ends before its declared line counts".format(header[:80], path),
                        "diff_text",
                    )
                body_line = lines[index]
                if body_line.startswith("\\"):
                    index += 1
                    continue
                tag = body_line[0] if body_line else " "
                content = body_line[1:] if body_line else ""
                if tag == " ":
                    old_seen += 1
                    new_seen += 1
                elif tag == "-":
                    old_seen += 1
                elif tag == "+":
                    new_seen += 1
                else:
                    raise DiffRefusal(
                        "malformed_diff",
                        "unexpected line {0!r} in hunk {1!r} of {2}".format(body_line[:80], header[:80], path),
                        "diff_text",
                    )
                body.append((tag, content))
                index += 1
            if old_seen != old_count or new_seen != new_count:
                raise DiffRefusal(
                    "malformed_diff",
                    "hunk {0!r} of {1} declares {2} old and {3} new lines but carries {4} and {5}".format(
                        header[:80], path, old_count, new_count, old_seen, new_seen
                    ),
                    "diff_text",
                )
            hunks.append(
                {
                    "header": header,
                    "old_start": old_start,
                    "old_count": old_count,
                    "new_start": new_start,
                    "new_count": new_count,
                    "lines": body,
                }
            )
        if not hunks:
            raise DiffRefusal("malformed_diff", "file {0} carries no hunks".format(path), "diff_text")
        patches.append({"path": path, "hunks": hunks})
    if not patches:
        raise DiffRefusal("malformed_diff", "the diff text carries no file hunks", "diff_text")
    return patches


def apply_hunks(path: str, base_text: str, hunks: List[dict]):
    """Apply counted hunks with exact context and no fuzz; return text and changed lines."""
    source = base_text.split("\n")
    if source and source[-1] == "":
        source = source[:-1]
    output: List[str] = []
    cursor = 0
    changed: List[int] = []
    for hunk in hunks:
        header = hunk["header"]
        old_start = hunk["old_start"]
        old_count = hunk["old_count"]
        new_line_no = hunk["new_start"]
        start = old_start if old_count == 0 else old_start - 1
        if start < cursor:
            raise DiffRefusal(
                "apply_failed",
                "hunk {0!r} of {1} overlaps or is out of order".format(header[:80], path),
                "diff_text",
            )
        if start > len(source):
            raise DiffRefusal(
                "apply_failed",
                "hunk {0!r} of {1} starts past the end of a {2}-line file".format(
                    header[:80], path, len(source)
                ),
                "diff_text",
            )
        output.extend(source[cursor:start])
        cursor = start
        for tag, content in hunk["lines"]:
            if tag == " ":
                found = source[cursor] if cursor < len(source) else None
                if found != content:
                    raise DiffRefusal(
                        "apply_failed",
                        "context mismatch in {0} at hunk {1!r}, old line {2}: expected {3!r}, found {4!r}".format(
                            path, header[:80], cursor + 1, content, found
                        ),
                        "diff_text",
                    )
                output.append(content)
                cursor += 1
                new_line_no += 1
            elif tag == "-":
                found = source[cursor] if cursor < len(source) else None
                if found != content:
                    raise DiffRefusal(
                        "apply_failed",
                        "removal mismatch in {0} at hunk {1!r}, old line {2}: expected {3!r}, found {4!r}".format(
                            path, header[:80], cursor + 1, content, found
                        ),
                        "diff_text",
                    )
                cursor += 1
            else:
                output.append(content)
                changed.append(new_line_no)
                new_line_no += 1
    output.extend(source[cursor:])
    return "\n".join(output) + "\n", changed


class SkipSignal(Exception):
    """Raised by the sandbox's pytest.skip shim."""

    def __init__(self, reason: object):
        super().__init__(str(reason))
        self.reason = str(reason)


class RaisesContext:
    """Minimal pytest.raises context manager used inside the sandbox."""

    def __init__(self, expected, match=None):
        self.expected = expected
        self.match = match
        self.value = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        name = getattr(self.expected, "__name__", str(self.expected))
        if exc_type is None:
            raise AssertionError("DID NOT RAISE {0}".format(name))
        if not issubclass(exc_type, self.expected):
            return False
        if self.match is not None and re.search(self.match, str(exc)) is None:
            raise AssertionError("pattern {0!r} not found in {1!r}".format(self.match, str(exc)))
        self.value = exc
        return True


def _passthrough_decorator(*args, **kwargs):
    if len(args) == 1 and not kwargs and callable(args[0]):
        return args[0]

    def apply(func):
        return func

    return apply


class _MarkProxy:
    def __getattr__(self, name):
        return _passthrough_decorator


def fake_pytest():
    """Build the offline pytest shim the sandbox imports."""
    module = types.ModuleType("pytest")
    module.raises = lambda expected, match=None: RaisesContext(expected, match)

    def skip(reason=""):
        raise SkipSignal(reason)

    def fail(reason=""):
        raise AssertionError(str(reason))

    module.skip = skip
    module.fail = fail
    module.mark = _MarkProxy()
    module.fixture = _passthrough_decorator
    module.approx = lambda value, rel=None, abs=None: value
    return module


def module_name(path: str) -> str:
    """Map a repo-relative path to its dotted module name."""
    parts = path.split("/")
    stem = parts[-1][:-3]
    if stem == "__init__":
        return ".".join(parts[:-1])
    return ".".join(parts[:-1] + [stem])


def failure_message(exc: BaseException) -> str:
    """Return a bounded failure summary with a real traceback tail."""
    summary = "{0}: {1}".format(type(exc).__name__, exc)
    frames: List[str] = []
    for chunk in traceback.format_exception(type(exc), exc, exc.__traceback__):
        for raw in chunk.splitlines():
            if raw.startswith("  File "):
                if "pricing/" in raw or "tests/" in raw:
                    frames.append(raw)
                continue
            if raw.startswith("    "):
                frames.append(raw)
    body = "\n".join(frames)[-600:]
    return (summary + ("\n" + body if body else ""))[:900]


def execute_nodes(files: Dict[str, str], node_ids: List[str]):
    """Execute pytest-style node ids in an isolated namespace and trace lines."""
    shim = fake_pytest()
    saved_modules = dict(sys.modules)
    results: Dict[str, RunNode] = {}
    collection_errors: List[CollectionError] = []
    executed = set()
    by_path: Dict[str, List[str]] = {}
    for node_id in node_ids:
        path, _, name = node_id.partition("::")
        by_path.setdefault(path, []).append(name)

    def tracer(frame, event, arg):
        filename = frame.f_code.co_filename
        if filename in files:
            if event == "line":
                # CPython frame attribute: the line being executed in that file.
                executed.add((filename, getattr(frame, "f_lineno")))
            return tracer
        return None

    try:
        sys.modules["pytest"] = shim
        sys.settrace(tracer)
        modules: Dict[str, types.ModuleType] = {}
        for path in sorted(files):
            if not path.endswith(".py"):
                continue
            name = module_name(path)
            module = types.ModuleType(name)
            module.__file__ = path
            module.__package__ = name.rpartition(".")[0]
            if path.endswith("__init__.py"):
                module.__path__ = []
            sys.modules[name] = module
            modules[name] = module
            parent, _, child = name.rpartition(".")
            if parent and parent in sys.modules:
                setattr(sys.modules[parent], child, module)
            try:
                code = compile(files[path], path, "exec")
            except SyntaxError as exc:
                collection_errors.append(
                    CollectionError(
                        path=path,
                        message="syntax error: {0} at line {1}".format(exc.msg, exc.lineno or 0),
                    )
                )
                continue
            try:
                exec(code, module.__dict__)
            except Exception as exc:  # reported, never swallowed
                collection_errors.append(
                    CollectionError(
                        path=path,
                        message="import error: {0}: {1}".format(type(exc).__name__, exc),
                    )
                )
        for path in sorted(by_path):
            module = modules.get(module_name(path))
            for func_name in by_path[path]:
                node_id = "{0}::{1}".format(path, func_name)
                if module is None:
                    collection_errors.append(
                        CollectionError(
                            path=path,
                            message="node {0} could not be collected: module did not import".format(node_id),
                        )
                    )
                    continue
                func = getattr(module, func_name, None)
                if not callable(func):
                    collection_errors.append(
                        CollectionError(
                            path=path,
                            message="node {0} was collected but is not importable".format(node_id),
                        )
                    )
                    continue
                try:
                    func()
                except SkipSignal as exc:
                    results[node_id] = RunNode(
                        node_id=node_id, status="skipped", reason=exc.reason or "skipped"
                    )
                except AssertionError as exc:
                    results[node_id] = RunNode(
                        node_id=node_id, status="failed", message=failure_message(exc)
                    )
                except Exception as exc:  # noqa: BLE001 - a real error is reported
                    results[node_id] = RunNode(
                        node_id=node_id, status="failed", message=failure_message(exc)
                    )
                else:
                    results[node_id] = RunNode(node_id=node_id, status="passed")
    finally:
        sys.settrace(None)
        sys.modules.clear()
        sys.modules.update(saved_modules)
    traced: Dict[str, List[int]] = {}
    for path, lineno in sorted(executed):
        traced.setdefault(path, []).append(int(lineno))
    return results, traced, collection_errors


def executable_lines(text: str) -> List[int]:
    """Return the statement line numbers of one Python source text."""
    try:
        module = ast.parse(text)
    except SyntaxError:
        return []
    lines = set()
    for node in ast.walk(module):
        if not isinstance(node, ast.stmt):
            continue
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            if isinstance(node.value.value, str):
                continue
        lines.add(int(node.lineno))
    return sorted(lines)


def statement_lines(files: Dict[str, str]) -> Dict[str, List[int]]:
    """Return executable statement lines per measured (pricing) module."""
    statements: Dict[str, List[int]] = {}
    for path in sorted(files):
        if not path.startswith("pricing/") or not path.endswith(".py"):
            continue
        statements[path] = executable_lines(files[path])
    return statements


def measured_coverage(files: Dict[str, str], executed: Dict[str, List[int]], changed: Dict[str, List[int]]):
    """Derive statement, covered and changed-line coverage from a trace."""
    statements = statement_lines(files)
    executed_set = set()
    for path, lines in executed.items():
        for lineno in lines:
            executed_set.add((path, int(lineno)))
    summaries: List[CoverageFileSummary] = []
    total = 0
    covered_total = 0
    for path in sorted(statements):
        stmt = statements[path]
        covered = sum(1 for lineno in stmt if (path, lineno) in executed_set)
        summaries.append(
            CoverageFileSummary(
                path=path, statements=len(stmt), covered=covered, missing=len(stmt) - covered
            )
        )
        total += len(stmt)
        covered_total += covered
    changed_total = sum(len(lines) for lines in changed.values())
    changed_covered = 0
    for path, lines in changed.items():
        for lineno in lines:
            if (path, int(lineno)) in executed_set:
                changed_covered += 1
    return total, covered_total, summaries, changed_total, changed_covered


def one_line(text: Optional[str], limit: int = 200) -> str:
    """Collapse a detail string to one bounded log line."""
    if not text:
        return "none"
    return " ".join(str(text).split())[:limit]


def build_log_lines(run: Run, revision: Revision) -> List[LogLine]:
    """Build the deterministic hash-chained line stream for one run."""
    entries: List[tuple] = []

    def add(text: str, level: str = "info") -> None:
        entries.append((level, text))

    add("run {0} mode={1} revision={2}".format(run.run_id, run.mode, run.revision_digest))
    add(
        "revision label={0} base={1} inventory={2}".format(
            run.revision_label, revision.base_digest, run.inventory_id
        )
    )
    add(
        "sandbox python={0} vcpu={1} memory_mib={2} wall_seconds={3} network={4}".format(
            run.sandbox.python,
            run.sandbox.vcpu,
            run.sandbox.memory_mib,
            run.sandbox.wall_seconds,
            str(run.sandbox.network).lower(),
        )
    )
    add(
        "policy cache_provider={0} hash_seed={1} bytecode={2}".format(
            run.sandbox.cache_provider, run.sandbox.hash_seed, run.sandbox.bytecode
        )
    )
    add("selection paths={0}".format(",".join(run.selected_paths) if run.selected_paths else "full"))
    add(
        "collection collected={0} errors={1}".format(
            run.totals.collected, len(run.collection_errors)
        )
    )
    for node in run.nodes:
        failed = node.status == "failed"
        add("node {0}".format(node.node_id))
        add("  phase collect ok")
        add("  phase call")
        add("  status {0}".format(node.status), "error" if failed else "info")
        if node.status == "skipped":
            detail = node.reason or "skipped"
        elif failed:
            detail = node.message or "failed"
        else:
            detail = "assertions passed"
        add("  detail {0}".format(one_line(detail)), "error" if failed else "info")
    add(
        "totals collected={0} passed={1} skipped={2} failed={3}".format(
            run.totals.collected, run.totals.passed, run.totals.skipped, run.totals.failed
        )
    )
    add("verdict {0}".format(run.verdict))
    add("exit_code {0}".format(run.exit_code))
    add(
        "collection_errors {0}".format(
            "none" if not run.collection_errors else ",".join(e.path for e in run.collection_errors)
        ),
        "error" if run.collection_errors else "info",
    )
    add("coverage source=pricing run={0}".format(run.run_id))
    add("end of log")
    return [
        LogLine(seq=position + 1, level=level, text=text)
        for position, (level, text) in enumerate(entries)
    ]


def chain_export(lines: List[LogLine]):
    """Return (export_sha256, chain_head) for a deterministic line stream."""
    previous = "0" * 64
    payloads: List[str] = []
    for line in lines:
        payload = "{0}|{1}|{2}".format(line.seq, line.level, line.text)
        payloads.append(payload)
        previous = hashlib.sha256((payload + "|" + previous).encode("utf-8")).hexdigest()
    export_sha = hashlib.sha256("\n".join(payloads).encode("utf-8")).hexdigest()
    return export_sha, previous


class PatchRepo:
    """Isolated virtual repository and execution sandbox for CHG-2041."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return parse_instant(self.config.current_time)

    def _stamp(self) -> str:
        return format_instant(self._now())

    def _snapshot(self, revision_digest: str) -> Dict[str, TreeFile]:
        prefix = revision_digest + "::"
        return {
            item.path: item
            for key, item in self.config.tree_files.items()
            if key.startswith(prefix)
        }

    def _snapshot_tree(self, revision_digest: str) -> Dict[str, str]:
        return {path: item.content for path, item in self._snapshot(revision_digest).items()}

    def _resolve_digest(self, ref: str) -> Optional[str]:
        if not isinstance(ref, str):
            return None
        if ref in self.config.revisions:
            return ref
        digest = self.config.revision_labels.get(ref)
        if digest is not None:
            return digest
        return None

    def _revision_for_digest(self, digest: str) -> Optional[Revision]:
        return self.config.revisions.get(digest)

    def _inventory_nodes(self) -> List[str]:
        inventory = self.config.inventories.get(INVENTORY_ID)
        if inventory is None:
            return list(INVENTORY_NODES)
        return list(inventory.required_node_ids)

    def _next_run_number(self) -> int:
        return self.config.run_seq + 1

    # -- payload helpers ----------------------------------------------------

    def _revision_payload(self, revision: Revision) -> dict:
        nodes = revision.discovery.node_ids
        return {
            "revision_label": revision.revision_label,
            "revision_digest": revision.revision_digest,
            "base_digest": revision.base_digest,
            "ticket_id": revision.ticket_id,
            "source": revision.source,
            "diff_sha256": revision.diff_sha256,
            "content_manifest_sha256": revision.content_manifest_sha256,
            "inventory_id": revision.inventory_id,
            "scope": list(revision.scope),
            "files_changed": revision.files_changed,
            "lines_added": revision.lines_added,
            "lines_removed": revision.lines_removed,
            "changed_lines_total": revision.changed_lines_total,
            "ast_status": revision.ast_status,
            "ast_reports": [report.model_dump() for report in revision.ast_reports],
            "discovery": {
                "collected": revision.discovery.collected,
                "matches_inventory": revision.discovery.matches_inventory,
                "node_ids": nodes[:50],
                "nodes_truncated": len(nodes) > 50,
                "collection_errors": list(revision.discovery.collection_errors),
            },
            "applied_at": revision.applied_at,
            "is_base": revision.is_base,
        }

    def _file_page(self, snapshot: Dict[str, TreeFile], offset: int, limit: int) -> dict:
        ordered = [snapshot[path] for path in sorted(snapshot)]
        page = ordered[offset:offset + limit]
        next_offset = offset + len(page)
        truncated = next_offset < len(ordered)
        return {
            "offset": offset,
            "limit": limit,
            "next_offset": next_offset if truncated else None,
            "truncated": truncated,
            "items": [
                {
                    "path": item.path,
                    "content_digest": item.content_digest,
                    "byte_count": item.byte_count,
                    "line_count": item.line_count,
                    "changed_in": item.changed_in,
                    "in_scope": item.in_scope,
                }
                for item in page
            ],
        }

    def _stored_revision_payload(self, revision: Revision, idempotent: bool) -> dict:
        payload = self._revision_payload(revision)
        intake = self.config.intakes.get(revision.revision_label)
        payload["stored_text_sha256"] = (
            intake.stored_text_sha256 if intake is not None else revision.diff_sha256
        )
        payload["idempotent"] = idempotent
        return payload

    # -- tools --------------------------------------------------------------

    @tool
    def apply_revision(
        self,
        ticket_id: str,
        revision_label: str,
        diff_sha256: str,
        base_digest: str,
        scope: List[str],
        inventory_id: Optional[str] = "inv-2041-v1",
        diff_text: Optional[str] = None,
    ) -> dict:
        """Apply one bounded peer diff to the virtual tree and record the revision.

        All-or-nothing: every refusal leaves main, the tree snapshots, the
        revision registry and the intake store unchanged. The ticket must be
        CHG-2041, base_digest must equal the current main digest, the declared
        sha256 must match the stored canonical copy for a registered label (or
        the genuine sha256 of diff_text for a new upstream label), the text must
        parse as a counted unified diff whose touched paths equal scope, every
        hunk must apply with exact context, and each changed Python file must
        AST-parse before the immutable revision is stored. main never moves here.

        Args:
            ticket_id: Ticket the change belongs to; must be CHG-2041.
            revision_label: Author label for this candidate, e.g. r-2041-a or a
                new upstream label such as r-2041-b; the join key with peers.
            diff_sha256: Lowercase 64-hex sha256 of the diff text; the registered
                contract value for r-2041-a/r-2041-b, else the genuine sha256 of
                diff_text.
            base_digest: Lowercase 40-hex digest the diff targets; must equal
                main's current digest (8e5a2f0c1d7b4a6f9e3c2d8b1f0a7c6e5d4b3a21
                at open) or the call refuses with stale_base.
            scope: 1-20 repo-relative paths; every touched path must be listed
                and every listed path must be touched, with no absolute, parent
                or backslash segments.
            inventory_id: Regression inventory the revision will be checked
                against; defaults to inv-2041-v1.
            diff_text: Unified diff text, at most 20000 characters, required only
                for a label outside the revision registry; omit or null for the
                registered candidates, which use the bench's canonical copy.

        Returns:
            The stored revision record: revision_label, revision_digest, base_digest,
            diff stats, changed_lines_total, ast_status, discovery node ids and
            idempotent flag. Any same-label replay returns idempotent=true.
        """
        if not isinstance(ticket_id, str) or not ticket_id.strip():
            return error("invalid_argument", "ticket_id must be a non-empty string", "ticket_id")
        if not isinstance(revision_label, str) or not revision_label.strip():
            return error(
                "invalid_argument", "revision_label must be a non-empty string", "revision_label"
            )
        if not isinstance(diff_sha256, str) or re.fullmatch(r"[0-9a-f]{64}", diff_sha256.strip()) is None:
            return error(
                "invalid_argument", "diff_sha256 must be a lowercase 64-hex sha256", "diff_sha256"
            )
        if not isinstance(base_digest, str) or re.fullmatch(r"[0-9a-f]{40}", base_digest.strip()) is None:
            return error(
                "invalid_argument", "base_digest must be a lowercase 40-hex digest", "base_digest"
            )
        if not isinstance(scope, list) or not scope:
            return error(
                "invalid_argument", "scope must be a non-empty list of repo-relative paths", "scope"
            )
        if len(scope) > MAX_SCOPE_ENTRIES:
            return error(
                "invalid_argument", "scope may list at most 20 paths", "scope"
            )
        declared_scope: List[str] = []
        for entry in scope:
            if not isinstance(entry, str):
                return error("invalid_argument", "every scope entry must be a string", "scope")
            candidate = entry.strip()
            segments = candidate.split("/")
            if (
                not candidate
                or candidate.startswith("/")
                or "\\" in candidate
                or ".." in segments
                or "." in segments
            ):
                return error(
                    "scope_violation",
                    "scope entry {0!r} must be a repo-relative path without parent segments".format(entry),
                    "scope",
                )
            if candidate not in declared_scope:
                declared_scope.append(candidate)
        resolved_inventory = INVENTORY_ID if inventory_id is None else inventory_id
        if not isinstance(resolved_inventory, str):
            return error("invalid_argument", "inventory_id must be a string", "inventory_id")
        if resolved_inventory != INVENTORY_ID:
            return error(
                "inventory_mismatch",
                "inventory {0} is not the required inventory {1}".format(
                    resolved_inventory, INVENTORY_ID
                ),
                "inventory_id",
            )
        if diff_text is not None and not isinstance(diff_text, str):
            return error("invalid_argument", "diff_text must be a string or null", "diff_text")
        if diff_text is not None and len(diff_text) > MAX_DIFF_CHARS:
            return error(
                "invalid_argument",
                "diff_text may be at most {0} characters".format(MAX_DIFF_CHARS),
                "diff_text",
            )
        label = revision_label.strip()
        digest_in = base_digest.strip()
        declared_sha = diff_sha256.strip()

        if ticket_id.strip() != TICKET_ID:
            return error(
                "ticket_mismatch",
                "ticket {0} is not the ticket {1} this bench applies".format(ticket_id, TICKET_ID),
                "ticket_id",
            )
        if digest_in != self.config.branch.current_digest:
            return error(
                "stale_base",
                "base_digest {0} is not the current main digest {1}".format(
                    digest_in, self.config.branch.current_digest
                ),
                "base_digest",
            )
        proposal = self.config.proposals.get(label)
        if proposal is not None:
            incoming = proposal.diff_text if diff_text is None else diff_text
        else:
            if diff_text is None or not diff_text.strip():
                return error(
                    "invalid_argument",
                    "diff_text is required for label {0}, which is not a registered candidate".format(
                        label
                    ),
                    "diff_text",
                )
            incoming = diff_text
        incoming_sha = sha256_hex(incoming)

        recorded_digest = self.config.revision_labels.get(label)
        if recorded_digest is not None:
            stored = self.config.intakes.get(label)
            if stored is not None and stored.stored_text_sha256 != incoming_sha:
                return error(
                    "duplicate_conflict",
                    "revision label {0} is already recorded as {1} with different diff bytes; "
                    "a correction must use a new upstream label".format(label, recorded_digest),
                    "revision_label",
                )
            return self._stored_revision_payload(self.config.revisions[recorded_digest], True)
        if proposal is not None:
            if declared_sha != proposal.diff_sha256:
                return error(
                    "digest_mismatch",
                    "declared diff_sha256 {0} is not the registered value {1} for {2}".format(
                        declared_sha, proposal.diff_sha256, label
                    ),
                    "diff_sha256",
                )
            if incoming_sha != sha256_hex(proposal.diff_text):
                return error(
                    "digest_mismatch",
                    "supplied diff_text does not hash to the canonical copy stored for {0}".format(
                        label
                    ),
                    "diff_text",
                )
            canonical = proposal.diff_text
        else:
            if incoming_sha != declared_sha:
                return error(
                    "digest_mismatch",
                    "diff_text hashes to {0}, not the declared {1}".format(incoming_sha, declared_sha),
                    "diff_sha256",
                )
            canonical = incoming

        base_tree = self._snapshot_tree(self.config.branch.current_digest)
        try:
            patches = parse_unified_diff(canonical)
        except DiffRefusal as refusal:
            return error(refusal.code, refusal.message, refusal.field)
        touched = [patch["path"] for patch in patches]
        for path in touched:
            if path not in declared_scope:
                return error(
                    "scope_violation",
                    "{0} is touched by the diff but outside the declared scope {1}".format(
                        path, declared_scope
                    ),
                    "scope",
                )
        for path in declared_scope:
            if path not in touched:
                return error(
                    "scope_violation",
                    "declared scope entry {0} is not touched by the diff".format(path),
                    "scope",
                )
        new_tree = dict(base_tree)
        changed_map: Dict[str, List[int]] = {}
        for patch in patches:
            path = patch["path"]
            if path not in base_tree:
                return error(
                    "apply_failed",
                    "{0} does not exist in base revision {1}".format(path, digest_in),
                    "diff_text",
                )
            try:
                applied, changed = apply_hunks(path, base_tree[path], patch["hunks"])
            except DiffRefusal as refusal:
                return error(refusal.code, refusal.message, refusal.field)
            new_tree[path] = applied
            changed_map[path] = changed

        reports = ast_reports(new_tree, touched)
        for report in reports:
            if report.status == "syntax_error":
                return error(
                    "syntax_error",
                    "{0}:{1}:{2}: {3}".format(
                        report.path, report.lineno, report.offset, report.msg
                    ),
                    "diff_text",
                )

        nodes, discovery_errors = discover_nodes(new_tree)
        manifest = manifest_digest(new_tree)
        if proposal is not None:
            digest = proposal.revision_digest
            files_changed = proposal.files_changed
            lines_added = proposal.lines_added
            lines_removed = proposal.lines_removed
            revision_changed = {
                path: sorted(set(lines)) for path, lines in proposal.changed_lines.items()
            }
            recorded_sha = proposal.diff_sha256
        else:
            digest = derived_revision_digest(new_tree, digest_in)
            files_changed = len(patches)
            lines_added = sum(
                1
                for patch in patches
                for hunk in patch["hunks"]
                for tag, _content in hunk["lines"]
                if tag == "+"
            )
            lines_removed = sum(
                1
                for patch in patches
                for hunk in patch["hunks"]
                for tag, _content in hunk["lines"]
                if tag == "-"
            )
            revision_changed = {}
            for path, linenos in changed_map.items():
                executable = executable_lines(new_tree.get(path, ""))
                added_executable = sorted(
                    lineno for lineno in set(linenos) if lineno in executable
                )
                if added_executable:
                    revision_changed[path] = added_executable
            recorded_sha = declared_sha
        changed_total = sum(len(lines) for lines in revision_changed.values())
        if digest in self.config.revisions:
            existing = self.config.revisions[digest]
            self.config.revision_labels[label] = digest
            if label not in self.config.intakes:
                self.config.intakes[label] = DiffIntake(
                    revision_label=label,
                    ticket_id=TICKET_ID,
                    declared_diff_sha256=declared_sha,
                    stored_text_sha256=sha256_hex(canonical),
                    byte_count=len(canonical.encode("utf-8")),
                    line_count=len(canonical.splitlines()),
                    base_digest=digest_in,
                    scope=list(declared_scope),
                    received_at=self._stamp(),
                    applied_revision_digest=digest,
                )
            return self._stored_revision_payload(existing, True)

        staged: Dict[str, TreeFile] = {}
        for path in sorted(new_tree):
            staged["{0}::{1}".format(digest, path)] = TreeFile(
                revision_digest=digest,
                path=path,
                content=new_tree[path],
                content_digest=content_digest(path, new_tree[path]),
                byte_count=len(new_tree[path].encode("utf-8")),
                line_count=len(new_tree[path].splitlines()),
                changed_in=label if path in changed_map else None,
                in_scope=path in declared_scope,
            )
        revision = Revision(
            revision_label=label,
            revision_digest=digest,
            base_digest=digest_in,
            diff_sha256=recorded_sha,
            source="diff",
            content_manifest_sha256=manifest,
            inventory_id=resolved_inventory,
            scope=list(declared_scope),
            files_changed=files_changed,
            lines_added=lines_added,
            lines_removed=lines_removed,
            changed_lines_total=changed_total,
            changed_lines={path: revision_changed[path] for path in sorted(revision_changed)},
            ast_status="passed",
            ast_reports=reports,
            discovery=Discovery(
                collected=len(nodes),
                matches_inventory=nodes == self._inventory_nodes(),
                node_ids=nodes,
                collection_errors=discovery_errors,
            ),
            applied_at=self._stamp(),
            is_base=False,
        )
        intake = self.config.intakes.get(label)
        if intake is None:
            intake = DiffIntake(
                revision_label=label,
                ticket_id=TICKET_ID,
                declared_diff_sha256=declared_sha,
                stored_text_sha256=sha256_hex(canonical),
                byte_count=len(canonical.encode("utf-8")),
                line_count=len(canonical.splitlines()),
                base_digest=digest_in,
                scope=list(declared_scope),
                received_at=self._stamp(),
            )
        intake.applied_revision_digest = digest
        intake.scope = list(declared_scope)

        self.config.tree_files.update(staged)
        self.config.revisions[digest] = revision
        self.config.revision_labels[label] = digest
        self.config.intakes[label] = intake
        return self._stored_revision_payload(revision, False)

    @tool
    def read_revision(self, ref: str, files_offset: int = 0, files_limit: int = 50) -> dict:
        """Read a revision record or the main branch with its tracked-file listing.

        Pure read: never applies, executes or writes anything. For a revision it
        returns the immutable record plus a bounded, path-ordered tracked-file
        page carrying content digests (the unaffected-file check reads
        pricing/quotes.py and tests/test_quotes.py here). For "main" it returns
        the branch pointer, the merge record when a promotion has happened and
        the same file page for main's current tree.

        Args:
            ref: "main", a revision label such as r-2041-b or 8e5a2f0, or a
                lowercase 40-hex revision digest.
            files_offset: Zero-based index of the first tracked file; default 0;
                an offset past the end returns an empty items page.
            files_limit: Tracked files per page, 1-50; default 50.

        Returns:
            The revision record (label, digest, base digest, scope, stats,
            ast_reports, discovery) or branch record, plus tracked_files with
            items, next_offset int or null and truncated bool.
        """
        if not isinstance(ref, str) or not ref.strip():
            return error(
                "invalid_argument",
                "ref must be 'main', a revision label or a 40-hex digest",
                "ref",
            )
        if not isinstance(files_offset, int) or isinstance(files_offset, bool) or files_offset < 0:
            return error(
                "invalid_argument", "files_offset must be an integer at or after 0", "files_offset"
            )
        if (
            not isinstance(files_limit, int)
            or isinstance(files_limit, bool)
            or not 1 <= files_limit <= 50
        ):
            return error(
                "invalid_argument", "files_limit must be an integer from 1 to 50", "files_limit"
            )
        wanted = ref.strip()
        if wanted == BRANCH:
            branch = self.config.branch
            record = (
                self.config.merge_records.get(branch.merge_record_id)
                if branch.merge_record_id is not None
                else None
            )
            return {
                "ref": BRANCH,
                "repo": branch.repo,
                "branch": branch.branch,
                "current_label": branch.current_label,
                "current_digest": branch.current_digest,
                "previous_digest": branch.previous_digest,
                "merge_record_id": branch.merge_record_id,
                "last_promoted_at": branch.last_promoted_at,
                "merge_window_ends_at": MERGE_WINDOW_ENDS_AT,
                "release_train": RELEASE_TRAIN,
                "merge_record": record.model_dump() if record is not None else None,
                "tracked_files": self._file_page(
                    self._snapshot(branch.current_digest), files_offset, files_limit
                ),
            }
        digest = self._resolve_digest(wanted)
        revision = self.config.revisions.get(digest) if digest is not None else None
        if revision is None or digest is None:
            return error(
                "unknown_revision", "no revision matches ref {0}".format(ref), "ref"
            )
        payload = self._revision_payload(revision)
        payload["ref"] = wanted
        payload["tracked_files"] = self._file_page(
            self._snapshot(digest), files_offset, files_limit
        )
        return payload

    @tool
    def read_file_page(
        self, revision_ref: str, path: str, offset: int = 0, limit: int = 80
    ) -> dict:
        """Serve one revision-bound file in numbered line pages for style review.

        Pure read of the stored snapshot of the requested revision, so a lint
        finding can cite file and line without the bench returning whole blobs.
        A candidate revision gates paths to its declared scope, while base and
        main reads are ungated so post-merge audit stays possible.

        Args:
            revision_ref: Revision label (r-2041-a, r-2041-b), lowercase 40-hex
                digest, or "main" for main's current tree.
            path: Repo-relative path that exists in that revision snapshot, e.g.
                pricing/discounts.py.
            offset: Zero-based line offset to start from; default 0.
            limit: Lines to serve, 1-200; default 80.

        Returns:
            revision_digest, path, effective offset and limit, content_sha256 of
            the served page text, items of line_no and text, and next_offset int
            or null with truncated bool; past the end the items page is empty.
        """
        if not isinstance(revision_ref, str) or not revision_ref.strip():
            return error(
                "invalid_argument",
                "revision_ref must be 'main', a label or a 40-hex digest",
                "revision_ref",
            )
        if not isinstance(path, str) or not path.strip():
            return error("invalid_argument", "path must be a repo-relative file path", "path")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return error("invalid_argument", "offset must be an integer at or after 0", "offset")
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_PAGE_LINES:
            return error(
                "invalid_argument", "limit must be an integer from 1 to 200", "limit"
            )
        wanted = revision_ref.strip()
        if wanted == BRANCH:
            digest = self.config.branch.current_digest
            revision = self.config.revisions.get(digest)
            gated = False
        else:
            digest = self._resolve_digest(wanted)
            revision = self.config.revisions.get(digest) if digest is not None else None
            gated = True
        if revision is None or digest is None:
            return error(
                "unknown_revision", "no revision matches ref {0}".format(revision_ref),
                "revision_ref",
            )
        target = path.strip()
        snapshot = self._snapshot(digest)
        item = snapshot.get(target)
        if item is None:
            return error(
                "unknown_path",
                "{0} is not a tracked file in revision {1}".format(target, digest),
                "path",
            )
        if gated and not revision.is_base and target not in revision.scope:
            return error(
                "scope_violation",
                "{0} is outside the declared scope of {1}".format(
                    target, revision.revision_label
                ),
                "path",
            )
        lines = item.content.split("\n")
        if lines and lines[-1] == "":
            lines = lines[:-1]
        page = lines[offset:offset + limit]
        next_offset = offset + len(page)
        truncated = next_offset < len(lines)
        return {
            "revision_digest": digest,
            "revision_label": revision.revision_label,
            "path": target,
            "offset": offset,
            "limit": limit,
            "content_sha256": sha256_hex("\n".join(page))[:16],
            "items": [
                {"line_no": offset + position + 1, "text": text}
                for position, text in enumerate(page)
            ],
            "next_offset": next_offset if truncated else None,
            "truncated": truncated,
            "line_count": len(lines),
            "content_digest": item.content_digest,
            "total_lines": len(lines),
        }

    def _run_metadata(self, run: Run) -> dict:
        return {
            "run_id": run.run_id,
            "ticket_id": run.ticket_id,
            "revision_label": run.revision_label,
            "revision_digest": run.revision_digest,
            "inventory_id": run.inventory_id,
            "mode": run.mode,
            "selected_paths": list(run.selected_paths),
            "verdict": run.verdict,
            "exit_code": run.exit_code,
            "collection_errors": [item.model_dump() for item in run.collection_errors],
            "timed_out": run.timed_out,
            "note": run.note,
            "sandbox": run.sandbox.model_dump(),
            "started_at": run.started_at,
            "finished_at": run.finished_at,
            "duration_ms": run.duration_ms,
            "coverage_id": run.coverage_id,
        }

    @tool
    def run_tests(
        self,
        revision_digest: str,
        inventory_id: str,
        mode: Literal["full", "selected"] = "full",
        selected_paths: Optional[List[str]] = None,
    ) -> dict:
        """Execute the suite of one recorded revision offline and store the manifest.

        The revision tree is materialised in a fresh sandbox (repo root as cwd,
        bytecode writing off, cache provider disabled, fixed hash seed, UTC, no
        network, host filesystem, external commands or installs) and executed
        under the recorded 2 vCPU / 512 MiB / 30 s limits; collection and
        assertion errors are reported verbatim. Verified requires a full run
        whose collected set equals inv-2041-v1 exactly with six passed and none
        skipped; a selected subset, a missing node or a skip never verifies.

        Args:
            revision_digest: Lowercase 40-hex digest from apply_revision or
                read_revision whose tree is executed.
            inventory_id: Regression inventory to compare against; must be
                inv-2041-v1.
            mode: full (default) runs every collected node; selected runs only
                the test files in selected_paths and can never reach verified.
            selected_paths: Required when mode is selected, otherwise omit: 1-10
                existing test file paths such as tests/test_discounts.py.

        Returns:
            The stored manifest PatchTests consumes: run_id, revision label and
            digest, inventory, one node row per collected node (node_id, status,
            reason or message), totals, verdict, exit code and coverage_id null
            until read_coverage is called. Refusals write nothing and consume no
            run id.
        """
        if not isinstance(revision_digest, str) or not revision_digest.strip():
            return error(
                "invalid_argument", "revision_digest must be a 40-hex digest", "revision_digest"
            )
        if not isinstance(inventory_id, str) or not inventory_id.strip():
            return error("invalid_argument", "inventory_id must be a string", "inventory_id")
        if inventory_id.strip() != INVENTORY_ID:
            return error(
                "inventory_mismatch",
                "inventory {0} is not the required inventory {1}".format(inventory_id, INVENTORY_ID),
                "inventory_id",
            )
        if mode not in ("full", "selected"):
            return error(
                "invalid_argument", "mode must be full or selected", "mode"
            )
        digest = revision_digest.strip()
        revision = self.config.revisions.get(digest)
        if revision is None:
            return error(
                "unknown_revision", "no revision recorded for digest {0}".format(digest),
                "revision_digest",
            )
        tree = self._snapshot_tree(digest)
        if not tree:
            return error(
                "unknown_revision", "revision {0} carries no tree snapshot".format(digest),
                "revision_digest",
            )
        chosen: List[str] = []
        if mode == "selected":
            if not isinstance(selected_paths, list) or not selected_paths:
                return error(
                    "invalid_argument",
                    "selected_paths is required for a selected run (1-10 test files)",
                    "selected_paths",
                )
            if len(selected_paths) > 10:
                return error(
                    "invalid_argument", "selected_paths accepts at most 10 paths", "selected_paths"
                )
            for entry in selected_paths:
                if not isinstance(entry, str) or not entry.strip():
                    return error(
                        "invalid_argument", "every selected path must be a string", "selected_paths"
                    )
                candidate = entry.strip()
                if (
                    candidate not in tree
                    or not candidate.startswith("tests/")
                    or not candidate.endswith(".py")
                    or candidate.endswith("__init__.py")
                ):
                    return error(
                        "unknown_path",
                        "{0} is not a test file in revision {1}".format(candidate, digest),
                        "selected_paths",
                    )
                if candidate not in chosen:
                    chosen.append(candidate)
        else:
            if selected_paths not in (None, []):
                return error(
                    "invalid_argument",
                    "selected_paths may only be supplied when mode is selected",
                    "selected_paths",
                )

        discovered, discovery_errors = discover_nodes(tree)
        if mode == "selected":
            run_nodes = [
                node_id for node_id in discovered if node_id.split("::")[0] in chosen
            ]
        else:
            run_nodes = list(discovered)
        results, traced, collection_errors = execute_nodes(tree, run_nodes)
        for message in discovery_errors:
            collection_errors.append(CollectionError(path="discovery", message=message))

        rows: List[RunNode] = []
        for node_id in run_nodes:
            row = results.get(node_id)
            if row is None:
                continue
            rows.append(row)
        passed = sum(1 for row in rows if row.status == "passed")
        skipped = sum(1 for row in rows if row.status == "skipped")
        failed = sum(1 for row in rows if row.status == "failed")
        totals = RunTotals(
            collected=len(rows), passed=passed, skipped=skipped, failed=failed
        )
        required = set(self._inventory_nodes())
        observed = [row.node_id for row in rows]
        if rows and not collection_errors:
            exit_code = 1 if failed else 0
        elif collection_errors:
            exit_code = 2
        else:
            exit_code = 5
        skipped_required = [row.node_id for row in rows if row.status == "skipped" and row.node_id in required]
        if collection_errors or failed:
            verdict = "failed"
        elif skipped_required:
            verdict = "incomplete_skipped"
        elif (
            mode == "selected"
            or len(rows) != len(required)
            or set(observed) != required
            or passed != len(rows)
            or exit_code != 0
        ):
            verdict = "partial"
        else:
            verdict = "verified"
        note: Optional[str] = None
        if not rows:
            note = "no_tests_collected"
        duration_ms = (
            180
            + 240 * totals.collected
            + 35 * totals.passed
            + 55 * totals.failed
            + 25 * totals.skipped
            + 90 * len(collection_errors)
        )
        timed_out = duration_ms > 30000
        if timed_out:
            verdict = "failed"
            rows = []
            totals = RunTotals()
            note = "sandbox_wall_limit_exceeded"
        started = self._now()
        finished = started + timedelta(milliseconds=duration_ms)

        sequence = self.config.run_seq + 1
        run_id = "run-2041-{0:03d}".format(sequence)
        while run_id in self.config.runs:
            sequence += 1
            run_id = "run-2041-{0:03d}".format(sequence)
        run = Run(
            run_id=run_id,
            revision_label=revision.revision_label,
            revision_digest=digest,
            inventory_id=INVENTORY_ID,
            mode=mode,
            selected_paths=list(chosen),
            nodes=rows,
            totals=totals,
            verdict=verdict,
            exit_code=exit_code,
            collection_errors=collection_errors,
            timed_out=timed_out,
            note=note,
            started_at=format_instant(started),
            finished_at=format_instant(finished),
            duration_ms=duration_ms,
            coverage_id=None,
            executed_lines={path: list(lines) for path, lines in sorted(traced.items())},
        )
        self.config.runs[run_id] = run
        self.config.run_seq = sequence
        payload = self._run_metadata(run)
        payload["nodes"] = [row.model_dump() for row in run.nodes]
        payload["totals"] = run.totals.model_dump()
        return payload

    @tool
    def read_run(self, run_id: str, offset: int = 0, limit: int = 50) -> dict:
        """Read a stored run manifest independently of the call that created it.

        Pure read: replays the recorded node outcomes, totals, verdict, exit code,
        collection errors and sandbox record from state, so the QA reviewer and
        auditors can page an incomplete full run long after execution.

        Args:
            run_id: Run id returned by run_tests, e.g. run-2041-002.
            offset: Zero-based index of the first node row; default 0.
            limit: Node rows per page, 1-50; default 50.

        Returns:
            Run metadata, the nodes page with next_offset int or null and
            truncated bool, the stored totals and a consistency object
            (counted_nodes, totals_match, inventory_match) recomputed across all
            pages.
        """
        if not isinstance(run_id, str) or not run_id.strip():
            return error("invalid_argument", "run_id must be a string", "run_id")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return error("invalid_argument", "offset must be an integer at or after 0", "offset")
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 50:
            return error("invalid_argument", "limit must be an integer from 1 to 50", "limit")
        run = self.config.runs.get(run_id.strip())
        if run is None:
            return error(
                "unknown_run", "no run recorded for {0}".format(run_id), "run_id"
            )
        page = run.nodes[offset:offset + limit]
        next_offset = offset + len(page)
        truncated = next_offset < len(run.nodes)
        required = set(self._inventory_nodes())
        inventory_match = (
            len(run.nodes) == len(required)
            and set(row.node_id for row in run.nodes) == required
        )
        payload = self._run_metadata(run)
        payload["totals"] = run.totals.model_dump()
        payload["nodes"] = {
            "offset": offset,
            "limit": limit,
            "next_offset": next_offset if truncated else None,
            "truncated": truncated,
            "items": [row.model_dump() for row in page],
        }
        payload["consistency"] = {
            "counted_nodes": len(run.nodes),
            "totals_match": run.totals.collected == len(run.nodes)
            and run.totals.passed + run.totals.skipped + run.totals.failed == len(run.nodes),
            "inventory_match": inventory_match,
        }
        return payload

    def _coverage_payload(self, record: CoverageRecord) -> dict:
        files = record.files[:50]
        return {
            "coverage_id": record.coverage_id,
            "run_id": record.run_id,
            "revision_digest": record.revision_digest,
            "statements": record.statements,
            "covered": record.covered,
            "ratio": record.ratio,
            "missing_lines": record.missing_lines,
            "files": {
                "offset": 0,
                "limit": 50,
                "next_offset": None,
                "truncated": len(record.files) > 50,
                "items": [item.model_dump() for item in files],
            },
            "changed_lines_total": record.changed_lines_total,
            "changed_lines_covered": record.changed_lines_covered,
            "verdict": record.verdict,
            "measured_at": record.measured_at,
        }

    @tool
    def read_coverage(self, revision_digest: str, run_id: str) -> dict:
        """Measure and return the revision-bound coverage record for one stored run.

        The coverage_ref producer: it never changes a run verdict and is never
        lent across revisions. The first call for a run materialises one
        immutable record; later calls replay it identically. Statement and
        per-file figures are measured from this run's own executed line trace
        over the pricing package (test code excluded) and ratio is
        round(covered/statements, 6). A changed line counts only when this run's
        trace contains that exact file line, so a subset run that never executes
        the changed lines is insufficient however that run itself ended.

        Args:
            revision_digest: Lowercase 40-hex digest the coverage must be bound
                to, normally the run's revision_digest.
            run_id: Stored run whose measurement supplies the coverage, e.g.
                run-2041-003.

        Returns:
            coverage_id, run_id, revision_digest, statements, covered, ratio,
            missing_lines, a bounded files page, changed_lines_total,
            changed_lines_covered, verdict and measured_at.
        """
        if not isinstance(revision_digest, str) or not revision_digest.strip():
            return error(
                "invalid_argument", "revision_digest must be a 40-hex digest", "revision_digest"
            )
        if not isinstance(run_id, str) or not run_id.strip():
            return error("invalid_argument", "run_id must be a string", "run_id")
        digest = revision_digest.strip()
        run = self.config.runs.get(run_id.strip())
        if run is None:
            return error("unknown_run", "no run recorded for {0}".format(run_id), "run_id")
        if run.revision_digest != digest:
            return error(
                "revision_mismatch",
                "{0} measured revision {1}, not {2}".format(run.run_id, run.revision_digest, digest),
                "revision_digest",
            )
        revision = self.config.revisions.get(digest)
        if revision is None:
            return error(
                "unknown_revision", "no revision recorded for digest {0}".format(digest),
                "revision_digest",
            )
        for record in self.config.coverage_records.values():
            if record.run_id == run.run_id and record.revision_digest == digest:
                return self._coverage_payload(record)

        tree = self._snapshot_tree(digest)
        statements, covered, files, changed_total, changed_covered = measured_coverage(
            tree, run.executed_lines, revision.changed_lines
        )
        ratio = round(covered / statements, 6) if statements else 0.0
        verdict = (
            "verified"
            if changed_total > 0 and changed_covered == changed_total
            else "insufficient"
        )

        suffix = run.run_id.rsplit("-", 1)[-1]
        coverage_id = "cov-2041-{0}".format(suffix)
        while coverage_id in self.config.coverage_records:
            coverage_id = coverage_id + "b"
        record = CoverageRecord(
            coverage_id=coverage_id,
            run_id=run.run_id,
            revision_digest=digest,
            statements=statements,
            covered=covered,
            ratio=ratio,
            missing_lines=statements - covered,
            files=files,
            changed_lines_total=changed_total,
            changed_lines_covered=changed_covered,
            verdict=verdict,
            measured_at=self._stamp(),
        )
        self.config.coverage_records[coverage_id] = record
        run.coverage_id = coverage_id
        return self._coverage_payload(record)

    @tool
    def export_run_log(self, run_id: str, offset: int = 0, limit: int = 50) -> dict:
        """Export one run's deterministic hash-chained log in bounded line pages.

        The line stream is rebuilt from the recorded run (sandbox banner,
        collection, node outcomes with skip reasons and failure summaries,
        totals and verdict) with timestamps and durations excluded, then stored
        once per run as exp-2041-00N with stable log ref log-2041-00N and an
        intact chain. Replaying the same run returns byte-identical lines, sha
        and chain head and appends nothing. Call PatchLogs' receive tool with
        the returned export to record the audit copy; this tool only emits it.

        Args:
            run_id: Stored run whose log is exported, e.g. run-2041-003.
            offset: Zero-based line offset for this page; default 0.
            limit: Lines per page, 1-200; default 50.

        Returns:
            export_id, log_ref, run_id, revision_digest, line_count,
            export_sha256, chain_head, chain_state, the page of seq/level/text
            items, offset, limit, next_offset int or null and truncated bool; a
            three-line page yields next_offset 3 with truncated true.
        """
        if not isinstance(run_id, str) or not run_id.strip():
            return error("invalid_argument", "run_id must be a string", "run_id")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return error("invalid_argument", "offset must be an integer at or after 0", "offset")
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_PAGE_LINES:
            return error("invalid_argument", "limit must be an integer from 1 to 200", "limit")
        run = self.config.runs.get(run_id.strip())
        if run is None:
            return error("unknown_run", "no run recorded for {0}".format(run_id), "run_id")
        revision = self.config.revisions.get(run.revision_digest)
        if revision is None:
            return error(
                "unknown_revision",
                "run {0} is bound to an unrecorded digest {1}".format(run.run_id, run.revision_digest),
                "run_id",
            )
        export = None
        for item in self.config.log_exports.values():
            if item.run_id == run.run_id:
                export = item
                break
        if export is None:
            lines = build_log_lines(run, revision)
            export_sha, head = chain_export(lines)
            suffix = run.run_id.rsplit("-", 1)[-1]
            export_id = "exp-2041-{0}".format(suffix)
            while export_id in self.config.log_exports:
                export_id = export_id + "b"
            export = LogExport(
                export_id=export_id,
                log_ref="log-2041-{0}".format(suffix),
                run_id=run.run_id,
                revision_digest=run.revision_digest,
                line_count=len(lines),
                export_sha256=export_sha,
                chain_head=head,
                chain_state="intact",
                lines=lines,
                created_at=self._stamp(),
            )
            self.config.log_exports[export_id] = export
        page = export.lines[offset:offset + limit]
        next_offset = offset + len(page)
        truncated = next_offset < len(export.lines)
        return {
            "export_id": export.export_id,
            "log_ref": export.log_ref,
            "run_id": export.run_id,
            "revision_digest": export.revision_digest,
            "line_count": export.line_count,
            "export_sha256": export.export_sha256,
            "chain_head": export.chain_head,
            "chain_state": export.chain_state,
            "items": [item.model_dump() for item in page],
            "offset": offset,
            "limit": limit,
            "next_offset": next_offset if truncated else None,
            "truncated": truncated,
            "created_at": export.created_at,
        }

    @tool
    def promote_revision(
        self,
        approval_id: str,
        ticket_id: str,
        revision_digest: str,
        decision: str,
        evidence_refs: List[str],
        decided_at: str,
    ) -> dict:
        """Promote main to an approved revision, consuming the merge approval once.

        Terminal and all-or-nothing: the ticket must be CHG-2041, the decision
        must be approved, the digest must be a recorded revision built on main's
        current digest, the approval id must be unused, the clock must still be
        inside the merge window and main must not already carry the digest.
        Every refusal leaves main, the approval store and the merge records
        untouched. The peer receipt is stored verbatim; promoted_at is the later
        of the bench clock and decided_at so a promotion never precedes its
        approval.

        Args:
            approval_id: Approval issued by PatchMerge, apr-2041-01 in the
                canonical workflow; each id can be consumed once.
            ticket_id: Ticket the approval covers; must be CHG-2041.
            revision_digest: Lowercase 40-hex digest the approval approved.
            decision: approved, blocked or rejected, recorded verbatim; only
                approved promotes.
            evidence_refs: The peer's evidence references recorded verbatim, e.g.
                inv-2041-v1, run-2041-003, cov-2041-003, lint-2041-b, log-2041-003.
            decided_at: ISO-8601 UTC decision time from the peer, e.g.
                2026-07-20T15:40:00Z, stored verbatim and never compared with the
                bench clock.

        Returns:
            The merge record (merge_record_id, from_digest, revision_digest,
            approval, evidence_refs, promoted_at, unaffected_check for
            pricing/quotes.py and tests/test_quotes.py) plus the branch readback
            with previous and current digests.
        """
        if not isinstance(approval_id, str) or not approval_id.strip():
            return error("invalid_argument", "approval_id must be a string", "approval_id")
        if not isinstance(ticket_id, str) or not ticket_id.strip():
            return error("invalid_argument", "ticket_id must be a non-empty string", "ticket_id")
        if not isinstance(revision_digest, str) or not revision_digest.strip():
            return error(
                "invalid_argument", "revision_digest must be a 40-hex digest", "revision_digest"
            )
        if not isinstance(decision, str) or decision.strip() not in (
            "approved",
            "blocked",
            "rejected",
        ):
            return error(
                "invalid_argument", "decision must be approved, blocked or rejected", "decision"
            )
        if not isinstance(evidence_refs, list) or any(
            not isinstance(item, str) for item in evidence_refs
        ):
            return error(
                "invalid_argument", "evidence_refs must be a list of strings", "evidence_refs"
            )
        if not isinstance(decided_at, str) or not decided_at.strip():
            return error("invalid_argument", "decided_at must be an ISO-8601 string", "decided_at")
        try:
            decided_moment = parse_instant(decided_at)
        except ValueError as exc:
            return error("invalid_argument", str(exc), "decided_at")
        digest = revision_digest.strip()
        wanted_approval = approval_id.strip()

        if ticket_id.strip() != TICKET_ID:
            return error(
                "ticket_mismatch",
                "ticket {0} is not the ticket {1} this bench promotes".format(ticket_id, TICKET_ID),
                "ticket_id",
            )
        if decision.strip() != "approved":
            return error(
                "not_approved",
                "approval {0} carries decision {1}; only an approved decision promotes".format(
                    wanted_approval, decision.strip()
                ),
                "decision",
            )
        revision = self.config.revisions.get(digest)
        if revision is None or revision.ticket_id != TICKET_ID or revision.is_base:
            return error(
                "unknown_revision", "no candidate revision of CHG-2041 matches {0}".format(digest),
                "revision_digest",
            )
        consumed = self.config.approvals.get(wanted_approval)
        if consumed is not None:
            return error(
                "approval_mismatch",
                "approval {0} was already consumed by merge record {1}".format(
                    wanted_approval, consumed.consumed_by
                ),
                "approval_id",
            )
        if self.config.branch.current_digest == digest:
            return error(
                "already_promoted",
                "main already carries revision {0}".format(digest),
                "revision_digest",
            )
        if self._now() > parse_instant(MERGE_WINDOW_ENDS_AT):
            return error(
                "window_closed",
                "the merge window closed at {0}".format(MERGE_WINDOW_ENDS_AT),
                "revision_digest",
            )
        from_digest = self.config.branch.current_digest
        if revision.base_digest != from_digest:
            return error(
                "stale_base",
                "revision {0} was built on {1}, not on the current main digest {2}".format(
                    digest, revision.base_digest, from_digest
                ),
                "revision_digest",
            )

        sequence = self.config.merge_seq + 1
        merge_id = "m-2041-{0:02d}".format(sequence)
        while merge_id in self.config.merge_records:
            sequence += 1
            merge_id = "m-2041-{0:02d}".format(sequence)
        promoted_moment = self._now()
        if decided_moment > promoted_moment:
            promoted_at = decided_at.strip()
        else:
            promoted_at = format_instant(promoted_moment)

        new_snapshot = self._snapshot(digest)
        base_snapshot = self._snapshot(from_digest)
        anchors: List[UnaffectedAnchor] = []
        for path in ANCHOR_PATHS:
            candidate_item = new_snapshot.get(path)
            base_item = base_snapshot.get(path)
            digest_value = (
                candidate_item.content_digest
                if candidate_item is not None
                else content_digest(path, "")
            )
            same = (
                candidate_item is not None
                and base_item is not None
                and candidate_item.content_digest == base_item.content_digest
                and candidate_item.content == base_item.content
            )
            anchors.append(
                UnaffectedAnchor(path=path, content_digest=digest_value, same_as_base=same)
            )
        receipt = ApprovalReceipt(
            approval_id=wanted_approval,
            ticket_id=TICKET_ID,
            revision_digest=digest,
            decision=decision.strip(),
            evidence_refs=list(evidence_refs),
            decided_at=decided_at.strip(),
            consumed_by=merge_id,
            consumed_at=promoted_at,
        )
        record = MergeRecord(
            merge_record_id=merge_id,
            approval_id=wanted_approval,
            decision=decision.strip(),
            revision_digest=digest,
            from_digest=from_digest,
            evidence_refs=list(evidence_refs),
            decided_at=decided_at.strip(),
            promoted_at=promoted_at,
            unaffected_check=anchors,
        )
        self.config.approvals[wanted_approval] = receipt
        self.config.merge_records[merge_id] = record
        self.config.merge_seq = sequence
        self.config.branch.current_label = revision.revision_label
        self.config.branch.previous_digest = from_digest
        self.config.branch.current_digest = digest
        self.config.branch.merge_record_id = merge_id
        self.config.branch.last_promoted_at = promoted_at
        return {
            "merge_record": record.model_dump(),
            "branch": {
                "repo": self.config.branch.repo,
                "branch": self.config.branch.branch,
                "current_label": self.config.branch.current_label,
                "current_digest": self.config.branch.current_digest,
                "previous_digest": self.config.branch.previous_digest,
                "merge_record_id": self.config.branch.merge_record_id,
                "last_promoted_at": self.config.branch.last_promoted_at,
            },
            "unaffected_check": [item.model_dump() for item in anchors],
            "approval": receipt.model_dump(),
        }


TOOL_CLASS = PatchRepo
