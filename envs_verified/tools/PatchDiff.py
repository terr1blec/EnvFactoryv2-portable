"""PatchDiff - change-author store for Halcyon Systems' CodePatchBench.

PatchDiff owns ticket CHG-2041, the bounded unified-diff proposals for
``halcyon/pricing-core``, revision labels and attested content identity, scope
notes against ``inv-2041-v1``, and the lint / test review evidence handed back
by the reviewers. It never applies a patch, parses Python, runs tests, computes
coverage, assigns a lint or test verdict, or approves a merge.
"""

from __future__ import annotations

import difflib
import hashlib
import re
from datetime import datetime, timedelta
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Shared CodePatchBench facts
# ---------------------------------------------------------------------------

TICKET_ID = "CHG-2041"
BASE_LABEL = "8e5a2f0"
BASE_DIGEST = "8e5a2f0c1d7b4a6f9e3c2d8b1f0a7c6e5d4b3a21"
INVENTORY_ID = "inv-2041-v1"
OPENING_TIME = "2026-07-20T14:00:00+00:00"
MERGE_WINDOW_ENDS_AT = "2026-07-21T18:00:00Z"
RELEASE_TRAIN = "2026.07.22"
REPO = "halcyon/pricing-core"
BRANCH = "main"
OWNER = "change.author"
PROPOSAL_PATH_A = "proposals/CHG-2041.patch"
REVISION_A = "r-2041-a"
DIFF_SHA256_A = "9a0c4e7b1d2f8365a0c9e4b7d1f2a8365c0e9b7d4a1f2c6e8b0d3a5f7c9e1b42"
OPENING_SCOPE_NOTE = (
    "CHG-2041 candidate r-2041-a rejects a negative discount_rate and any rate "
    "above 1.0 at quote time in pricing/discounts.py, and deepens the boundary "
    "assertions in tests/test_discounts.py. No pytest node is added or removed, "
    "so the required inventory inv-2041-v1 stays exactly as QA published it."
)
MAX_DIFF_LINES = 400
MAX_DIFF_CHARS = 40000
MAX_SCOPE_PATHS = 20

_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_DIFF_GIT = re.compile(r"^diff --git a/(\S+) b/(\S+)$")
_DIFF_OLD = re.compile(r"^--- (?:a/)?(\S+)")
_DEF_TEST = re.compile(r"^\s*(?:async\s+)?def\s+(test_[A-Za-z0-9_]*)\s*\(")

# ---------------------------------------------------------------------------
# Opening proposal text (candidate r-2041-a): base vs. proposing revision
# ---------------------------------------------------------------------------

_BASE_DISCOUNTS = r'''"""Discount helpers for the halcyon pricing core."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable

from pricing.errors import QuoteError


MIN_RATE = Decimal("0.0")
MAX_RATE = Decimal("1.0")


@dataclass(frozen=True)
class Discount:
    """A percentage discount applied to a quote subtotal."""

    rate: Decimal

    def as_fraction(self) -> Decimal:
        return self.rate


def apply_discount(subtotal_cents: int, rate: Decimal) -> int:
    """Apply a decimal discount rate to an integer-cent subtotal."""
    if subtotal_cents < 0:
        raise QuoteError("subtotal must not be negative")
    if rate < MIN_RATE:
        return subtotal_cents
    if rate > MAX_RATE:
        return subtotal_cents
    fraction = Decimal("1") - rate
    return int(round(Decimal(subtotal_cents) * fraction))


def iter_discounts(rates: Iterable[Decimal]) -> Iterable[Decimal]:
    """Yield each discount rate in order."""
    for rate in rates:
        yield rate
'''

_NEW_DISCOUNTS = r'''"""Discount helpers for the halcyon pricing core."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable

import decimal

from pricing.errors import QuoteError


MIN_RATE = Decimal("0.0")
MAX_RATE = Decimal("1.0")


@dataclass(frozen=True)
class Discount:
    """A percentage discount applied to a quote subtotal."""

    rate: Decimal

    def as_fraction(self) -> Decimal:
        return self.rate


def apply_discount(subtotal_cents: int, rate: Decimal) -> int:
    """Apply a decimal discount rate to an integer-cent subtotal."""
    if subtotal_cents < 0:
        raise QuoteError("subtotal must not be negative")
    if rate < MIN_RATE or rate > MAX_RATE:
        raise QuoteError("discount_rate must be within the accepted range")
    fraction = Decimal("1") - rate
    return int(round(Decimal(subtotal_cents) * fraction))


def iter_discounts(rates: Iterable[Decimal]) -> Iterable[Decimal]:
    """Yield each discount rate in order."""
    for rate in rates:
        if rate < MIN_RATE or rate > MAX_RATE:
            raise QuoteError(f"discount rate {rate} is outside the accepted range 0.0..1.0")
        yield rate
'''

_BASE_TESTS = r'''"""Tests for the discount helpers used by the quote service."""

from decimal import Decimal

import pytest

from pricing.discounts import apply_discount


@pytest.mark.parametrize("cents,expected", [(1000, 850), (0, 0), (2000, 1700)])
def test_flat_discount(cents: int, expected: int) -> None:
    """A fifteen percent discount scales a subtotal and rounds to cents."""
    assert apply_discount(cents, Decimal("0.15")) == expected


def test_negative_rate_rejected() -> None:
    """A negative discount rate is refused instead of silently ignored."""
    assert apply_discount(1000, Decimal("0")) == 1000


def test_rate_above_one_rejected() -> None:
    """A discount rate above one is refused instead of silently ignored."""
    assert apply_discount(1000, Decimal("0.5")) == 500
'''

_NEW_TESTS = r'''"""Tests for the discount helpers used by the quote service."""

from decimal import Decimal

import pytest

from pricing.discounts import apply_discount
from pricing.errors import QuoteError


@pytest.mark.parametrize("cents,expected", [(1000, 850), (0, 0), (2000, 1700)])
def test_flat_discount(cents: int, expected: int) -> None:
    """A fifteen percent discount scales a subtotal and rounds to cents."""
    assert apply_discount(cents, Decimal("0.15")) == expected
    assert apply_discount(2500, Decimal("0")) == 2500
    assert apply_discount(1000, Decimal("1")) == 0
    assert apply_discount(999, Decimal("0.15")) == 849
    assert apply_discount(0, Decimal("0.15")) == 0


def test_negative_rate_rejected() -> None:
    """A negative discount rate is refused instead of silently ignored."""
    assert apply_discount(1000, Decimal("0")) == 1000
    with pytest.raises(QuoteError) as raised:
        apply_discount(1200, Decimal("-0.01"))
    assert "discount_rate" in str(raised.value)
    with pytest.raises(QuoteError):
        apply_discount(1300, Decimal("-1"))
    with pytest.raises(QuoteError):
        apply_discount(0, Decimal("-0.5"))


def test_rate_above_one_rejected() -> None:
    """A discount rate above one is refused instead of silently ignored."""
    assert apply_discount(1000, Decimal("0.5")) == 500
    with pytest.raises(QuoteError):
        apply_discount(1100, Decimal("1.01"))
    with pytest.raises(QuoteError):
        apply_discount(1400, Decimal("2"))
    assert apply_discount(1000, Decimal("0.9999")) == 0
    assert apply_discount(10000, Decimal("0.5")) == 5000
    assert apply_discount(1, Decimal("0.5")) == 0
    assert apply_discount(3, Decimal("0.5")) == 2
'''


def _file_patch(path: str, old_text: str, new_text: str) -> str:
    """Render one real unified-diff file section for ``path``."""
    body = list(
        difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile="a/%s" % path,
            tofile="b/%s" % path,
            n=3,
        )
    )
    head = "diff --git a/%s b/%s\nindex 4d3e2f1..8a7b6c5 100644\n" % (path, path)
    return head + "".join(body)


SEED_DIFF_A = _file_patch("pricing/discounts.py", _BASE_DISCOUNTS, _NEW_DISCOUNTS) + _file_patch(
    "tests/test_discounts.py", _BASE_TESTS, _NEW_TESTS
)


def _sha16(text: str) -> str:
    """Locally computed 16-hex content digest of a stored proposal text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------


class Ticket(BaseModel):
    """The change request CHG-2041 owned by the change author."""

    ticket_id: str = Field(description="Join key shared with every bench member.")
    title: str
    request: str
    requester_team: str
    repo: str
    branch: str
    base_label: str
    base_digest: str = Field(pattern=r"^[0-9a-f]{40}$")
    inventory_id: str = Field(description="Required pytest inventory this change targets.")
    status: Literal["review"]
    merge_window_ends_at: str
    release_train: str
    owner: str
    opened_at: str
    updated_at: str


class ReviewRef(BaseModel):
    """Pointer from a revision to one ingested review."""

    review_id: str
    kind: Literal["lint", "test"]
    verdict: str
    revision_digest: str = Field(pattern=r"^[0-9a-f]{40}$")


class Revision(BaseModel):
    """One proposed diff text with its attested identity and lifecycle."""

    ticket_id: str
    revision_label: str
    diff_path: str
    diff_text: str = Field(description="Bulk unified-diff text, served only page by page.")
    diff_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    text_sha256_16: str = Field(pattern=r"^[0-9a-f]{16}$")
    base_digest: str = Field(pattern=r"^[0-9a-f]{40}$")
    scope: List[str] = Field(default_factory=list)
    node_set_change: bool = False
    proposed_inventory_id: Optional[str] = None
    inventory_id: Optional[str] = None
    scope_note: Optional[str] = None
    addresses: List[str] = Field(default_factory=list)
    state: Literal["draft", "submitted", "superseded"] = "draft"
    authored_at: str
    submitted_at: Optional[str] = None
    superseded_by: Optional[str] = None
    revision_digest: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{40}$")
    reviews: List[ReviewRef] = Field(default_factory=list)


class LintFinding(BaseModel):
    """One lint finding exactly as PatchLint reported it."""

    file: str
    line: int = Field(ge=1)
    rule: Literal["E501", "F401"]
    severity: Literal["error", "warning", "info"]
    message: str
    disposition: Literal["open", "waived", "fixed"]


class LintReview(BaseModel):
    """A received PatchLint review; stored as received and never edited here."""

    review_id: str
    revision_label: str
    revision_digest: str = Field(pattern=r"^[0-9a-f]{40}$")
    policy_id: str
    items: List[LintFinding] = Field(default_factory=list)
    counts: Dict[str, int] = Field(default_factory=dict)
    verdict: Literal["clean", "open_findings"]
    received_at: str


class TestReview(BaseModel):
    """A received PatchTests manifest review; stored as received."""

    review_id: str
    revision_label: str
    inventory_id: str
    revision_digest: str = Field(pattern=r"^[0-9a-f]{40}$")
    required_count: int = Field(ge=0)
    observed_count: int = Field(ge=0)
    missing: List[str] = Field(default_factory=list)
    extra: List[str] = Field(default_factory=list)
    skipped: List[str] = Field(default_factory=list)
    verdict: Literal["approved", "rejected"]
    reason_code: str
    received_at: str


# ---------------------------------------------------------------------------
# Opening world
# ---------------------------------------------------------------------------


def _opening_tickets() -> Dict[str, Ticket]:
    ticket = Ticket(
        ticket_id=TICKET_ID,
        title="Reject out-of-range discount_rate at quote time",
        request=(
            "Reject a negative discount_rate and any discount_rate above 1.0 "
            "when a quote is priced; discount_rate is a decimal fraction."
        ),
        requester_team="Quote Platform",
        repo=REPO,
        branch=BRANCH,
        base_label=BASE_LABEL,
        base_digest=BASE_DIGEST,
        inventory_id=INVENTORY_ID,
        status="review",
        merge_window_ends_at=MERGE_WINDOW_ENDS_AT,
        release_train=RELEASE_TRAIN,
        owner=OWNER,
        opened_at=OPENING_TIME,
        updated_at=OPENING_TIME,
    )
    return {ticket.ticket_id: ticket}


def _opening_revisions() -> Dict[str, Revision]:
    revision = Revision(
        ticket_id=TICKET_ID,
        revision_label=REVISION_A,
        diff_path=PROPOSAL_PATH_A,
        diff_text=SEED_DIFF_A,
        diff_sha256=DIFF_SHA256_A,
        text_sha256_16=_sha16(SEED_DIFF_A),
        base_digest=BASE_DIGEST,
        scope=["pricing/discounts.py", "tests/test_discounts.py"],
        node_set_change=False,
        proposed_inventory_id=None,
        inventory_id=None,
        scope_note=OPENING_SCOPE_NOTE,
        addresses=[],
        state="draft",
        authored_at=OPENING_TIME,
        submitted_at=None,
        superseded_by=None,
        revision_digest=None,
        reviews=[],
    )
    return {revision.revision_label: revision}


class PatchDiffState(BaseModel):
    """Complete PatchDiff store; ``PatchDiffState()`` is the opening world."""

    current_time: str = OPENING_TIME
    tickets: Dict[str, Ticket] = Field(default_factory=_opening_tickets)
    revisions: Dict[str, Revision] = Field(default_factory=_opening_revisions)
    lint_reviews: Dict[str, LintReview] = Field(default_factory=dict)
    test_reviews: Dict[str, TestReview] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Authoring policy and domain invariants for Seed / Advance
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/tickets", "/revisions"],
    "advance": [],
    "protected": [
        "/tickets/*/ticket_id",
        "/revisions/*/revision_label",
        "/revisions/*/diff_path",
        "/revisions/*/diff_sha256",
        "/revisions/*/text_sha256_16",
        "/lint_reviews",
        "/test_reviews",
    ],
    "collections": {
        "/tickets": {"key": "ticket_id"},
        "/revisions": {"key": "revision_label"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that break PatchDiff's domain invariants."""
    tickets = after.get("tickets") or {}
    revisions = after.get("revisions") or {}
    lint_reviews = after.get("lint_reviews") or {}
    test_reviews = after.get("test_reviews") or {}

    for key, row in tickets.items():
        if row.get("ticket_id") != key:
            raise ValueError(
                "ticket %r: field ticket_id is %r but the record is stored under %r; "
                "use ticket_id=%r" % (key, row.get("ticket_id"), key, key)
            )
        digest = row.get("base_digest")
        if not isinstance(digest, str) or not _HEX40.match(digest):
            raise ValueError(
                "ticket %r: field base_digest is %r; use the 40-hex bench base %r"
                % (key, digest, BASE_DIGEST)
            )

    for key, row in revisions.items():
        label = row.get("revision_label")
        if label != key:
            raise ValueError(
                "revision %r: field revision_label is %r; store the record under its own label %r"
                % (key, label, label)
            )
        ticket_id = row.get("ticket_id")
        ticket = tickets.get(ticket_id)
        if ticket is None:
            raise ValueError(
                "revision %r: field ticket_id is %r; use one of %s"
                % (key, ticket_id, sorted(tickets))
            )
        if row.get("base_digest") != ticket.get("base_digest"):
            raise ValueError(
                "revision %r: field base_digest is %r; every proposal on this ticket is "
                "base-relative and must use %r"
                % (key, row.get("base_digest"), ticket.get("base_digest"))
            )
        sha = row.get("diff_sha256")
        if not isinstance(sha, str) or not _HEX64.match(sha):
            raise ValueError(
                "revision %r: field diff_sha256 is %r; use a 64-hex lowercase attestation" % (key, sha)
            )
        text = row.get("diff_text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("revision %r: field diff_text must be non-empty unified-diff text" % key)
        if row.get("text_sha256_16") != _sha16(text):
            raise ValueError(
                "revision %r: field text_sha256_16 is %r but the stored text hashes to %r; "
                "stored proposal text is immutable"
                % (key, row.get("text_sha256_16"), _sha16(text))
            )
        state = row.get("state")
        if state not in ("draft", "submitted", "superseded"):
            raise ValueError(
                "revision %r: field state is %r; use draft, submitted or superseded" % (key, state)
            )
        if state == "draft" and row.get("submitted_at") is not None:
            raise ValueError(
                "revision %r: field submitted_at must be null while state is draft" % key
            )
        if state in ("submitted", "superseded") and not row.get("submitted_at"):
            raise ValueError(
                "revision %r: field submitted_at is required once state is %r" % (key, state)
            )
        successor = row.get("superseded_by")
        if successor is not None and successor not in revisions:
            raise ValueError(
                "revision %r: field superseded_by is %r; use an existing revision label %s"
                % (key, successor, sorted(revisions))
            )

    for key, old in (before.get("revisions") or {}).items():
        new = revisions.get(key)
        if new is None:
            raise ValueError(
                "revision %r: stored proposals cannot be deleted; keep the row and set "
                "state=superseded instead" % key
            )
        for field in ("ticket_id", "diff_path", "diff_text", "diff_sha256", "text_sha256_16", "authored_at"):
            if old.get(field) != new.get(field):
                raise ValueError(
                    "revision %r: field %s is immutable (was %r); author a new revision label "
                    "instead of editing proposed text" % (key, field, old.get(field))
                )

    for name, rows in (("lint_reviews", lint_reviews), ("test_reviews", test_reviews)):
        for key, row in rows.items():
            if row.get("review_id") != key:
                raise ValueError(
                    "%s %r: field review_id is %r; store the record under its own review id"
                    % (name, key, row.get("review_id"))
                )
            revision = revisions.get(row.get("revision_label"))
            if revision is None:
                raise ValueError(
                    "%s %r: field revision_label is %r; use one of %s"
                    % (name, key, row.get("revision_label"), sorted(revisions))
                )
            if revision.get("revision_digest") != row.get("revision_digest"):
                raise ValueError(
                    "%s %r: field revision_digest is %r but revision %r is bound to %r; a "
                    "review must carry the digest its revision was bound to"
                    % (
                        name,
                        key,
                        row.get("revision_digest"),
                        revision.get("revision_label"),
                        revision.get("revision_digest"),
                    )
                )
        for key in (before.get(name) or {}):
            if key not in rows:
                raise ValueError(
                    "%s %r: received reviews are append-only and cannot be removed" % (name, key)
                )


# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------


def _err(code: str, message: str, **extra):
    body = {"success": False, "error": {"code": code, "message": message}}
    body.update(extra)
    return body


def _ok(**fields):
    body = {"success": True}
    body.update(fields)
    return body


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_str(value) -> bool:
    return isinstance(value, str)


def _stamp_and_advance(state: PatchDiffState) -> str:
    stamp = state.current_time
    try:
        moment = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        moment = datetime(2026, 7, 20, 14, 0, 0)
    state.current_time = (moment + timedelta(minutes=1)).isoformat()
    return stamp


def _parse_diff(text: str) -> dict:
    """Static facts about a bounded unified diff: paths, line counts, node delta."""
    sections = []
    problems = []
    node_change = False
    current = None
    in_hunk = False

    for raw in text.splitlines():
        if raw.startswith("diff --git "):
            match = _DIFF_GIT.match(raw)
            if match is None:
                problems.append("unparsable 'diff --git' header: %r" % raw)
                current = None
                in_hunk = False
                continue
            if match.group(1) != match.group(2):
                problems.append(
                    "renaming %s to %s is outside the bounded patch policy"
                    % (match.group(1), match.group(2))
                )
            current = {"path": match.group(1), "added": 0, "removed": 0, "hunks": 0}
            sections.append(current)
            in_hunk = False
            continue

        if not in_hunk and raw.startswith("--- "):
            old_header = _DIFF_OLD.match(raw)
            if old_header is None:
                problems.append("unparsable '---' file header: %r" % raw)
                continue
            if current is None or current["hunks"] > 0:
                current = {"path": old_header.group(1), "added": 0, "removed": 0, "hunks": 0}
                sections.append(current)
            continue

        if not in_hunk and raw.startswith("+++ "):
            continue

        if current is None:
            if raw.strip():
                problems.append("line outside any file section: %r" % raw)
            continue

        if raw.startswith("@@"):
            in_hunk = True
            current["hunks"] += 1
            continue

        if not in_hunk:
            if raw.startswith(("--- ", "+++ ", "index ", "new file mode ", "old mode ", "new mode ", "\\")):
                continue
            if raw.startswith("similarity index "):
                problems.append("rename/copy hunks are outside the bounded patch policy (%s)" % current["path"])
                continue
            if raw.startswith(("deleted file mode", "rename from ", "rename to ", "copy from ", "copy to ")):
                problems.append(
                    "deleting or renaming files is outside the bounded patch policy (%s)" % current["path"]
                )
                continue
            if raw.startswith(("GIT binary patch", "Binary files ")):
                problems.append("binary hunks are outside the bounded patch policy (%s)" % current["path"])
                continue
            if raw.startswith("Subproject commit "):
                problems.append("submodule hunks are outside the bounded patch policy (%s)" % current["path"])
                continue
            problems.append("unexpected line before the first hunk of %s: %r" % (current["path"], raw))
            continue

        if raw.startswith("Subproject commit "):
            problems.append("submodule hunks are outside the bounded patch policy (%s)" % current["path"])
            continue
        if raw.startswith("+"):
            current["added"] += 1
            if current["path"].startswith("tests/") and _DEF_TEST.match(raw[1:]):
                node_change = True
        elif raw.startswith("-"):
            current["removed"] += 1
            if current["path"].startswith("tests/") and _DEF_TEST.match(raw[1:]):
                node_change = True

    for section in sections:
        if section["hunks"] == 0:
            problems.append("file section %s carries no hunk" % section["path"])
    if not sections:
        problems.append("the text contains no file section")

    return {
        "sections": sections,
        "touched_paths": sorted({section["path"] for section in sections}),
        "files_changed": len(sections),
        "lines_added": sum(section["added"] for section in sections),
        "lines_removed": sum(section["removed"] for section in sections),
        "node_set_change": node_change,
        "problems": problems,
        "total_lines": len(text.splitlines()),
    }


def _line_kind(raw: str) -> str:
    if raw.startswith(
        (
            "diff --git ",
            "index ",
            "--- ",
            "+++ ",
            "new file mode ",
            "old mode ",
            "new mode ",
        )
    ):
        return "header"
    if raw.startswith("@@"):
        return "hunk"
    if raw.startswith("+"):
        return "added"
    if raw.startswith("-"):
        return "removed"
    return "context"


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class PatchDiff:
    """Change-author store: ticket CHG-2041, proposals, scope notes, reviews."""

    def __init__(self, config: dict) -> None:
        self.config = PatchDiffState(**config)

    # -- internals -------------------------------------------------------
    def _commit(self, candidate: PatchDiffState) -> PatchDiffState:
        validated = PatchDiffState(**candidate.model_dump())
        self.config = validated
        return validated

    def _revision_public(self, revision: Revision) -> dict:
        facts = _parse_diff(revision.diff_text)
        computed = _sha16(revision.diff_text)
        return {
            "ticket_id": revision.ticket_id,
            "revision_label": revision.revision_label,
            "diff_path": revision.diff_path,
            "diff_sha256": revision.diff_sha256,
            "text_sha256_16": revision.text_sha256_16,
            "text_sha256_16_recomputed": computed,
            "text_integrity": "intact" if computed == revision.text_sha256_16 else "tampered",
            "base_digest": revision.base_digest,
            "scope": list(revision.scope),
            "files_changed": facts["files_changed"],
            "lines_added": facts["lines_added"],
            "lines_removed": facts["lines_removed"],
            "node_set_change": revision.node_set_change,
            "node_set_change_derived": facts["node_set_change"],
            "proposed_inventory_id": revision.proposed_inventory_id,
            "inventory_id": revision.inventory_id,
            "scope_note": revision.scope_note,
            "addresses": list(revision.addresses),
            "state": revision.state,
            "authored_at": revision.authored_at,
            "submitted_at": revision.submitted_at,
            "superseded_by": revision.superseded_by,
            "revision_digest": revision.revision_digest,
            "reviews": [
                {
                    "review_id": ref.review_id,
                    "kind": ref.kind,
                    "verdict": ref.verdict,
                    "revision_digest": ref.revision_digest,
                }
                for ref in revision.reviews
            ],
        }

    def _ticket_revisions(self, ticket_id: str) -> List[Revision]:
        rows = [rev for rev in self.config.revisions.values() if rev.ticket_id == ticket_id]
        rows.sort(key=lambda rev: (rev.authored_at, rev.revision_label))
        return rows

    # -- read tools ------------------------------------------------------
    @tool
    def get_ticket(self, ticket_id: str) -> dict:
        """Read change ticket CHG-2041 with a compact summary of its proposals.

        Read-only: no clock advance, no revision, review or state change.

        Args:
            ticket_id: Ticket join key, for this bench `CHG-2041`.

        Returns:
            The ticket record (repo, branch, base label and 40-hex base digest,
            required inventory id, status, merge-window end, release train) plus
            `revisions`, a bounded list of proposal summaries with label, state,
            attested diff sha, submission time and superseded_by, and the page
            fields `offset`, `limit`, `next_offset` and `truncated`.
        """
        if not _is_str(ticket_id) or not ticket_id.strip():
            return _err("invalid_argument", "ticket_id must be a non-empty string")
        ticket = self.config.tickets.get(ticket_id)
        if ticket is None:
            return _err("not_found", "no change ticket %r in PatchDiff" % ticket_id)

        revisions = self._ticket_revisions(ticket_id)
        summaries = []
        for revision in revisions[:50]:
            facts = _parse_diff(revision.diff_text)
            summaries.append(
                {
                    "revision_label": revision.revision_label,
                    "state": revision.state,
                    "diff_path": revision.diff_path,
                    "diff_sha256": revision.diff_sha256,
                    "files_changed": facts["files_changed"],
                    "lines_added": facts["lines_added"],
                    "lines_removed": facts["lines_removed"],
                    "node_set_change": revision.node_set_change,
                    "submitted_at": revision.submitted_at,
                    "superseded_by": revision.superseded_by,
                    "revision_digest": revision.revision_digest,
                    "review_count": len(revision.reviews),
                }
            )
        truncated = len(revisions) > 50
        return _ok(
            ticket_id=ticket.ticket_id,
            title=ticket.title,
            request=ticket.request,
            requester_team=ticket.requester_team,
            repo=ticket.repo,
            branch=ticket.branch,
            base_label=ticket.base_label,
            base_digest=ticket.base_digest,
            inventory_id=ticket.inventory_id,
            status=ticket.status,
            merge_window_ends_at=ticket.merge_window_ends_at,
            release_train=ticket.release_train,
            owner=ticket.owner,
            opened_at=ticket.opened_at,
            updated_at=ticket.updated_at,
            revision_count=len(revisions),
            revisions=summaries,
            offset=0,
            limit=50,
            next_offset=50 if truncated else None,
            truncated=truncated,
        )

    @tool
    def read_proposal(
        self,
        ticket_id: str,
        revision_label: str,
        offset: int = 0,
        limit: int = 80,
    ) -> dict:
        """Page the stored unified-diff text of one proposed revision.

        Read-only. The bulk diff never leaves the store in one piece: each call
        returns at most 200 numbered lines. Reading past the end is a valid,
        silent empty page, not an error.

        Args:
            ticket_id: Ticket join key, `CHG-2041`.
            revision_label: Revision label such as `r-2041-a` or `r-2041-b`.
            offset: Zero-based line offset into the stored text; defaults to 0.
            limit: Lines to return, clamped to 1-200; defaults to 80.

        Returns:
            `diff_path`, `diff_sha256` (64-hex attestation), recomputed
            `text_sha256_16`, `base_digest`, `total_lines`, and `items` of
            `{line_no, kind, text}` where kind is header, hunk, context, added
            or removed, plus `offset`, `limit`, `next_offset` and `truncated`.
        """
        if not _is_str(ticket_id) or not ticket_id.strip():
            return _err("invalid_argument", "ticket_id must be a non-empty string")
        if not _is_str(revision_label) or not revision_label.strip():
            return _err("invalid_argument", "revision_label must be a non-empty string")
        if not _is_int(offset) or offset < 0:
            return _err("invalid_argument", "offset must be a non-negative integer")
        if not _is_int(limit):
            return _err("invalid_argument", "limit must be an integer")
        if ticket_id not in self.config.tickets:
            return _err("not_found", "no change ticket %r in PatchDiff" % ticket_id)
        revision = self.config.revisions.get(revision_label)
        if revision is None or revision.ticket_id != ticket_id:
            return _err(
                "not_found",
                "ticket %r has no proposed revision %r" % (ticket_id, revision_label),
            )

        window = max(1, min(200, limit))
        lines = revision.diff_text.splitlines()
        total = len(lines)
        page = lines[offset : offset + window]
        items = [
            {
                "line_no": offset + index + 1,
                "kind": _line_kind(raw),
                "text": raw,
            }
            for index, raw in enumerate(page)
        ]
        next_offset = offset + len(page) if offset + len(page) < total else None
        computed = _sha16(revision.diff_text)
        return _ok(
            ticket_id=revision.ticket_id,
            revision_label=revision.revision_label,
            diff_path=revision.diff_path,
            diff_sha256=revision.diff_sha256,
            text_sha256_16=revision.text_sha256_16,
            text_sha256_16_recomputed=computed,
            text_integrity="intact" if computed == revision.text_sha256_16 else "tampered",
            base_digest=revision.base_digest,
            revision_digest=revision.revision_digest,
            state=revision.state,
            total_lines=total,
            offset=offset,
            limit=window,
            next_offset=next_offset,
            truncated=next_offset is not None,
            items=items,
        )

    # -- write tools -----------------------------------------------------
    def _handoff(self, revision: Revision) -> dict:
        """Identifier-only record the bench engineer needs to re-read the proposal."""
        return {
            "ticket_id": revision.ticket_id,
            "revision_label": revision.revision_label,
            "diff_path": revision.diff_path,
            "diff_sha256": revision.diff_sha256,
            "base_digest": revision.base_digest,
            "scope": list(revision.scope),
            "submitted_at": revision.submitted_at,
        }

    def _default_path(self, ticket_id: str, revision_label: str) -> str:
        taken = {rev.diff_path for rev in self.config.revisions.values()}
        candidate = "proposals/%s.patch" % ticket_id
        if candidate not in taken:
            return candidate
        candidate = "proposals/%s.patch" % revision_label
        if candidate not in taken:
            return candidate
        suffix = 2
        while "proposals/%s-%d.patch" % (revision_label, suffix) in taken:
            suffix += 1
        return "proposals/%s-%d.patch" % (revision_label, suffix)

    @tool
    def create_draft_revision(
        self,
        ticket_id: str,
        revision_label: str,
        diff_text: str,
        diff_sha256: str,
        diff_path: Optional[str] = None,
    ) -> dict:
        """Store a new immutable draft proposal (unified-diff text) for a ticket.

        The text is frozen on write: corrections need a new label, never an edit
        or a re-label. `diff_sha256` is the author's git-style attestation of the
        text and is recorded as given; stored bytes are additionally protected by
        a locally computed 16-hex digest. This tool does not check that the diff
        applies, does not parse Python and does not run anything.

        Args:
            ticket_id: Ticket join key, `CHG-2041`.
            revision_label: New unique label for the proposal, e.g. `r-2041-b`.
            diff_text: Unified-diff text, LF separated, at most 400 lines /
                40000 characters / 20 touched paths; no rename, delete, binary or
                submodule hunks.
            diff_sha256: 64-hex lowercase attestation of `diff_text`.
            diff_path: Optional repo-relative path for the proposal text;
                defaults to `proposals/<ticket>.patch` when that path is free.

        Returns:
            The stored revision: label, `diff_path`, `diff_sha256`,
            `text_sha256_16`, base digest, sorted `scope`, derived
            `files_changed`/`lines_added`/`lines_removed`, `node_set_change`,
            state `draft` and `authored_at`. Use the label with `submit_revision`.
        """
        if not _is_str(ticket_id) or not ticket_id.strip():
            return _err("invalid_argument", "ticket_id must be a non-empty string")
        if not _is_str(revision_label) or not revision_label.strip() or len(revision_label) > 64:
            return _err("invalid_argument", "revision_label must be a non-empty string of at most 64 characters")
        if not _is_str(diff_text):
            return _err("invalid_argument", "diff_text must be a string")
        if not _is_str(diff_sha256) or not _HEX64.match(diff_sha256):
            return _err(
                "invalid_digest",
                "diff_sha256 must be 64 lowercase hex characters, got %r" % (diff_sha256,),
            )
        if diff_path is not None and (not _is_str(diff_path) or not diff_path.strip()):
            return _err("invalid_argument", "diff_path must be a non-empty string when supplied")
        ticket = self.config.tickets.get(ticket_id)
        if ticket is None:
            return _err("not_found", "no change ticket %r in PatchDiff" % ticket_id)

        existing = self.config.revisions.get(revision_label)
        if existing is not None:
            if existing.diff_sha256 == diff_sha256 and existing.diff_text == diff_text:
                payload = self._revision_public(existing)
                payload.update(created=False, idempotent=True)
                return _ok(**payload)
            return _err(
                "label_conflict",
                "revision label %r already holds a different proposal (attested %s); stored text "
                "and labels are immutable, so use a new label"
                % (revision_label, existing.diff_sha256),
            )

        for other in self.config.revisions.values():
            if other.ticket_id != ticket_id:
                continue
            if other.diff_sha256 == diff_sha256 or other.diff_text == diff_text:
                return _err(
                    "unchanged_diff",
                    "revision %r already carries this proposal text; recovery is a new upstream "
                    "revision with different content, never a re-label" % other.revision_label,
                )

        if len(diff_text) > MAX_DIFF_CHARS:
            return _err(
                "size_exceeded",
                "diff_text is %d characters; the bounded patch policy allows at most %d"
                % (len(diff_text), MAX_DIFF_CHARS),
            )
        facts = _parse_diff(diff_text)
        if facts["total_lines"] > MAX_DIFF_LINES:
            return _err(
                "size_exceeded",
                "diff_text is %d lines; the bounded patch policy allows at most %d"
                % (facts["total_lines"], MAX_DIFF_LINES),
            )
        if len(facts["touched_paths"]) > MAX_SCOPE_PATHS:
            return _err(
                "size_exceeded",
                "the proposal touches %d paths; the bounded patch policy allows at most %d"
                % (len(facts["touched_paths"]), MAX_SCOPE_PATHS),
            )
        if facts["problems"]:
            return _err(
                "malformed_diff",
                "diff_text is not an acceptable bounded unified diff: %s"
                % "; ".join(facts["problems"][:5]),
            )

        if diff_path is None:
            path = self._default_path(ticket_id, revision_label)
        else:
            path = diff_path
            for other in self.config.revisions.values():
                if other.diff_path == path:
                    return _err(
                        "path_conflict",
                        "diff_path %r already belongs to revision %r; each proposal keeps its own path"
                        % (path, other.revision_label),
                    )

        candidate = self.config.model_copy(deep=True)
        stamp = _stamp_and_advance(candidate)
        revision = Revision(
            ticket_id=ticket_id,
            revision_label=revision_label,
            diff_path=path,
            diff_text=diff_text,
            diff_sha256=diff_sha256,
            text_sha256_16=_sha16(diff_text),
            base_digest=ticket.base_digest,
            scope=list(facts["touched_paths"]),
            node_set_change=facts["node_set_change"],
            proposed_inventory_id=None,
            inventory_id=None,
            scope_note=None,
            addresses=[],
            state="draft",
            authored_at=stamp,
            submitted_at=None,
            superseded_by=None,
            revision_digest=None,
            reviews=[],
        )
        candidate.revisions[revision_label] = revision
        candidate.tickets[ticket_id].updated_at = stamp
        validated = self._commit(candidate)
        stored = validated.revisions[revision_label]
        payload = self._revision_public(stored)
        payload.update(created=True, idempotent=False)
        return _ok(**payload)

    @tool
    def submit_revision(
        self,
        ticket_id: str,
        revision_label: str,
        diff_sha256: str,
        base_digest: str,
        scope: List[str],
        inventory_id: str,
        node_set_change: bool,
        scope_note: str,
        proposed_inventory_id: Optional[str] = None,
        addresses: Optional[List[str]] = None,
    ) -> dict:
        """Submit a draft proposal to the bench and emit the PatchRepo handoff.

        Declared values are checked against the stored text: the attested sha, the
        ticket's base digest, the exact touched-path set, the required inventory
        id and the derived node-set rule (a proposal that adds or removes a
        collected `def test_*` under `tests/` must declare a new inventory id).
        Success makes the revision `submitted`, supersedes the previously
        submitted revision, and records scope-note time. This tool cannot claim a
        base is current (PatchRepo owns that check) and cannot apply anything.

        Args:
            ticket_id: Ticket join key, `CHG-2041`.
            revision_label: Existing draft label to submit.
            diff_sha256: 64-hex attestation, which must equal the stored one.
            base_digest: 40-hex base the proposal applies to, `8e5a...` here.
            scope: Repo-relative paths the proposal touches; must equal the set
                of paths in the diff's own file headers.
            inventory_id: Required pytest inventory id, `inv-2041-v1`.
            node_set_change: True only when the proposal adds or removes a
                collected test node, and then `proposed_inventory_id` is needed.
            scope_note: English note of 1-2000 characters naming the ticket and
                the inventory id it was written against.
            proposed_inventory_id: New inventory id when the node set changes.
            addresses: Review ids this revision claims to correct, e.g.
                `lint-2041-a` and `inv-review-2041-002`.

        Returns:
            The PatchRepo handoff: `ticket_id`, `revision_label`, `diff_path`,
            `diff_sha256`, `base_digest`, `scope` and `submitted_at`, plus the
            superseded label and the inventory declarations. `already_submitted`
            is refused with the existing handoff in `existing`.
        """
        if not _is_str(ticket_id) or not ticket_id.strip():
            return _err("invalid_argument", "ticket_id must be a non-empty string")
        if not _is_str(revision_label) or not revision_label.strip():
            return _err("invalid_argument", "revision_label must be a non-empty string")
        if not _is_str(diff_sha256):
            return _err("invalid_argument", "diff_sha256 must be a string")
        if not _is_str(base_digest):
            return _err("invalid_argument", "base_digest must be a string")
        if not isinstance(scope, list) or any(not _is_str(item) for item in scope):
            return _err("invalid_argument", "scope must be a list of repo-relative path strings")
        if not _is_str(inventory_id):
            return _err("invalid_argument", "inventory_id must be a string")
        if not isinstance(node_set_change, bool):
            return _err("invalid_argument", "node_set_change must be a boolean")
        if not _is_str(scope_note):
            return _err("invalid_argument", "scope_note must be a string")
        if proposed_inventory_id is not None and not _is_str(proposed_inventory_id):
            return _err("invalid_argument", "proposed_inventory_id must be a string or null")
        if addresses is None:
            addresses = []
        if not isinstance(addresses, list) or any(not _is_str(item) for item in addresses):
            return _err("invalid_argument", "addresses must be a list of review id strings")
        addresses = sorted({item for item in addresses if item})

        ticket = self.config.tickets.get(ticket_id)
        if ticket is None:
            return _err("not_found", "no change ticket %r in PatchDiff" % ticket_id)
        revision = self.config.revisions.get(revision_label)
        if revision is None or revision.ticket_id != ticket_id:
            return _err(
                "not_found",
                "ticket %r has no proposed revision %r" % (ticket_id, revision_label),
            )

        if revision.state in ("submitted", "superseded"):
            if diff_sha256 == revision.diff_sha256:
                return _err(
                    "already_submitted",
                    "revision %r is already %s with this proposal text; nothing was written and "
                    "no new handoff was produced" % (revision_label, revision.state),
                    existing=self._handoff(revision),
                    state_changed=False,
                )
            return _err(
                "label_immutable",
                "revision %r is already %s under diff_sha256 %s; a different proposal needs a new label"
                % (revision_label, revision.state, revision.diff_sha256),
            )

        if diff_sha256 != revision.diff_sha256:
            return _err(
                "diff_digest_mismatch",
                "declared diff_sha256 %r does not match the stored attestation %s for %r"
                % (diff_sha256, revision.diff_sha256, revision_label),
            )
        if _sha16(revision.diff_text) != revision.text_sha256_16:
            return _err(
                "content_tampered",
                "stored text of %r no longer hashes to its recorded text_sha256_16 %s"
                % (revision_label, revision.text_sha256_16),
            )
        if not _HEX40.match(base_digest) or base_digest != ticket.base_digest:
            return _err(
                "base_mismatch",
                "base_digest %r is not the 40-hex base recorded on %s (%s); proposals stay "
                "base-relative and currentness is PatchRepo's check"
                % (base_digest, ticket.ticket_id, ticket.base_digest),
            )
        if inventory_id != ticket.inventory_id:
            return _err(
                "inventory_unknown",
                "inventory_id %r is not the required inventory of %s (%s)"
                % (inventory_id, ticket.ticket_id, ticket.inventory_id),
            )

        facts = _parse_diff(revision.diff_text)
        touched = set(facts["touched_paths"])
        declared = {item.strip() for item in scope if item.strip()}
        if not declared:
            return _err("empty_scope", "scope must name at least one touched path")
        if declared != touched:
            return _err(
                "scope_mismatch",
                "declared scope is missing %s and adds %s relative to the diff's own file headers %s"
                % (sorted(touched - declared), sorted(declared - touched), sorted(touched)),
            )

        for review_id in addresses:
            lint = self.config.lint_reviews.get(review_id)
            if lint is not None:
                if self.config.revisions.get(lint.revision_label) is None or (
                    self.config.revisions[lint.revision_label].ticket_id != ticket_id
                ):
                    return _err(
                        "addresses_unknown",
                        "review id %r belongs to another ticket" % review_id,
                    )
                continue
            test = self.config.test_reviews.get(review_id)
            if test is not None:
                if self.config.revisions.get(test.revision_label) is None or (
                    self.config.revisions[test.revision_label].ticket_id != ticket_id
                ):
                    return _err(
                        "addresses_unknown",
                        "review id %r belongs to another ticket" % review_id,
                    )
                continue
            return _err(
                "addresses_unknown",
                "%r is not a lint or test review this store has received" % review_id,
            )

        derived_nodes = facts["node_set_change"]
        if derived_nodes and not node_set_change:
            return _err(
                "inventory_change_undeclared",
                "this proposal adds or removes a collected test node, so node_set_change must be "
                "true and a new proposed_inventory_id is required; %s cannot absorb a new node set"
                % ticket.inventory_id,
            )
        if node_set_change and not derived_nodes:
            return _err(
                "inventory_change_unnecessary",
                "no collected `def test_*` line under tests/ is added or removed, so node_set_change "
                "must be false and proposed_inventory_id must be null; %s still applies"
                % ticket.inventory_id,
            )
        if node_set_change:
            if not proposed_inventory_id or proposed_inventory_id == ticket.inventory_id:
                return _err(
                    "inventory_change_unnecessary",
                    "a node-set change needs a new proposed_inventory_id; %r is the current "
                    "inventory, so QA must re-review a new manifest id"
                    % (ticket.inventory_id,),
                )
        elif proposed_inventory_id is not None:
            return _err(
                "inventory_change_unnecessary",
                "proposed_inventory_id must be null because the node set does not change; %s "
                "still applies" % ticket.inventory_id,
            )

        note = scope_note.strip()
        if not note or len(note) > 2000:
            return _err(
                "invalid_scope_note",
                "scope_note must be 1-2000 characters of English text naming the change",
            )
        note_warning = None
        low = note.lower()
        if ticket.ticket_id.lower() not in low or ticket.inventory_id.lower() not in low:
            note_warning = (
                "scope_note does not name %s and %s; the shared workflow expects a note written "
                "against that inventory id" % (ticket.ticket_id, ticket.inventory_id)
            )

        for review_id in addresses:
            lint = self.config.lint_reviews.get(review_id)
            if lint is not None:
                open_files = sorted({finding.file for finding in lint.items if finding.disposition == "open"})
                unaddressed = [
                    path for path in open_files if path not in touched and "tests/conftest.py" not in touched
                ]
                if unaddressed:
                    return _err(
                        "finding_not_addressed",
                        "%s still has open findings in %s; a corrective revision must touch those "
                        "files (or tests/conftest.py), not only %s"
                        % (review_id, unaddressed, sorted(touched)),
                    )
                continue
            test = self.config.test_reviews.get(review_id)
            if test is not None and test.verdict == "rejected":
                needed = sorted({node.split("::")[0] for node in test.skipped})
                unaddressed = [
                    path for path in needed if path not in touched and "tests/conftest.py" not in touched
                ]
                if unaddressed:
                    return _err(
                        "skip_not_addressed",
                        "%s still lists skipped nodes in %s; a corrective revision must touch those "
                        "files (or tests/conftest.py), not only %s"
                        % (review_id, unaddressed, sorted(touched)),
                    )

        candidate = self.config.model_copy(deep=True)
        stamp = _stamp_and_advance(candidate)
        target = candidate.revisions[revision_label]
        superseded = []
        for other in candidate.revisions.values():
            if other.ticket_id == ticket_id and other.state == "submitted" and other.revision_label != revision_label:
                other.state = "superseded"
                other.superseded_by = revision_label
                superseded.append(other.revision_label)
        target.state = "submitted"
        target.submitted_at = stamp
        target.scope = sorted(touched)
        target.scope_note = note
        target.addresses = list(addresses)
        target.inventory_id = ticket.inventory_id
        target.node_set_change = derived_nodes
        target.proposed_inventory_id = proposed_inventory_id
        candidate.tickets[ticket_id].updated_at = stamp
        validated = self._commit(candidate)
        stored = validated.revisions[revision_label]
        payload = self._handoff(stored)
        payload.update(
            inventory_id=stored.inventory_id,
            node_set_change=stored.node_set_change,
            proposed_inventory_id=stored.proposed_inventory_id,
            addresses=list(stored.addresses),
            superseded_revisions=sorted(superseded),
            revision_state=stored.state,
            scope_note_warning=note_warning,
            note="PatchRepo re-reads this proposal text and verifies the sha256 and base itself.",
        )
        return _ok(**payload)

    @tool
    def list_revisions(
        self,
        ticket_id: str,
        offset: int = 0,
        limit: int = 20,
        revision_label: Optional[str] = None,
    ) -> dict:
        """List a ticket's proposals, or read one revision in full detail.

        Read-only and bounded: at most 50 revisions per page. Static facts
        (`files_changed`, `lines_added`, `lines_removed`) are recomputed from the
        stored text on every call and never taken from a stored constant; the
        stored 16-hex digest is compared with a fresh one so tampering is visible.

        Args:
            ticket_id: Ticket join key, `CHG-2041`.
            offset: Zero-based record offset; defaults to 0.
            limit: Records per page, clamped to 1-50; defaults to 20.
            revision_label: When given, return only that revision as a single
                detailed record instead of a page.

        Returns:
            `items` (each with label, path, attested `diff_sha256`,
            `text_sha256_16`, `text_integrity`, base digest, scope, +/-
            counts, `node_set_change`, scope note, addresses, state, timestamps,
            `superseded_by`, bound `revision_digest` and its reviews) plus
            `offset`, `limit`, `next_offset` and `truncated`.
        """
        if not _is_str(ticket_id) or not ticket_id.strip():
            return _err("invalid_argument", "ticket_id must be a non-empty string")
        if not _is_int(offset) or offset < 0:
            return _err("invalid_argument", "offset must be a non-negative integer")
        if not _is_int(limit):
            return _err("invalid_argument", "limit must be an integer")
        if revision_label is not None and (not _is_str(revision_label) or not revision_label.strip()):
            return _err("invalid_argument", "revision_label must be a non-empty string or null")
        if ticket_id not in self.config.tickets:
            return _err("not_found", "no change ticket %r in PatchDiff" % ticket_id)

        revisions = self._ticket_revisions(ticket_id)
        if revision_label is not None:
            match = [rev for rev in revisions if rev.revision_label == revision_label]
            if not match:
                return _err(
                    "not_found",
                    "ticket %r has no proposed revision %r" % (ticket_id, revision_label),
                )
            return _ok(
                ticket_id=ticket_id,
                revision_count=len(revisions),
                items=[self._revision_public(match[0])],
                offset=0,
                limit=1,
                next_offset=None,
                truncated=False,
            )

        window = max(1, min(50, limit))
        page = revisions[offset : offset + window]
        next_offset = offset + len(page) if offset + len(page) < len(revisions) else None
        return _ok(
            ticket_id=ticket_id,
            revision_count=len(revisions),
            items=[self._revision_public(rev) for rev in page],
            offset=offset,
            limit=window,
            next_offset=next_offset,
            truncated=next_offset is not None,
        )

    def _review_view(self, ticket_id: str, kind: str, stored, findings_offset: int) -> dict:
        revision = self.config.revisions.get(stored.revision_label)
        base = {
            "kind": kind,
            "review_id": stored.review_id,
            "revision_label": stored.revision_label,
            "revision_digest": stored.revision_digest,
            "verdict": stored.verdict,
            "received_at": stored.received_at,
            "bound_revision_digest": revision.revision_digest if revision is not None else None,
            "revision_state": revision.state if revision is not None else None,
            "revision_superseded_by": revision.superseded_by if revision is not None else None,
        }
        if kind == "lint":
            page = stored.items[findings_offset : findings_offset + 50]
            next_offset = (
                findings_offset + len(page) if findings_offset + len(page) < len(stored.items) else None
            )
            base.update(
                policy_id=stored.policy_id,
                counts=dict(stored.counts),
                open_count=sum(1 for item in stored.items if item.disposition == "open"),
                findings_total=len(stored.items),
                findings_offset=findings_offset,
                findings_limit=50,
                findings_next_offset=next_offset,
                findings_truncated=next_offset is not None,
                findings=[
                    {
                        "file": item.file,
                        "line": item.line,
                        "rule": item.rule,
                        "severity": item.severity,
                        "message": item.message,
                        "disposition": item.disposition,
                    }
                    for item in page
                ],
            )
        else:
            base.update(
                inventory_id=stored.inventory_id,
                reason_code=stored.reason_code,
                required_count=stored.required_count,
                observed_count=stored.observed_count,
                missing=list(stored.missing[:50]),
                extra=list(stored.extra[:50]),
                skipped=list(stored.skipped[:50]),
                lists_truncated=any(
                    len(rows) > 50 for rows in (stored.missing, stored.extra, stored.skipped)
                ),
            )
        return base

    @tool
    def list_reviews(
        self,
        ticket_id: str,
        revision_label: Optional[str] = None,
        review_id: Optional[str] = None,
        offset: int = 0,
        limit: int = 20,
        findings_offset: int = 0,
    ) -> dict:
        """Read the received lint and test reviews of a ticket, bounded per page.

        Read-only. Reviews are stored exactly as PatchLint and PatchTests sent them;
        no PatchDiff tool can change a disposition, a verdict or a node list.
        A clean lint review and an approved test review at the same bound digest
        are evidence, not merge authorization. An empty result (no reviews yet, or
        a clean review with no findings) is a valid page, not an error.

        Args:
            ticket_id: Ticket join key, `CHG-2041`.
            revision_label: Optional filter on the reviewed revision label.
            review_id: Optional filter on one review id.
            offset: Zero-based review offset; defaults to 0.
            limit: Reviews per page, clamped to 1-50; defaults to 20.
            findings_offset: Zero-based offset into a lint review's findings page;
                each findings page holds at most 50 records.

        Returns:
            `items` of review records (lint ones with a bounded `findings` page plus
            `findings_next_offset`/`findings_truncated`, test ones with bounded
            `missing`/`extra`/`skipped` lists), the page fields `offset`, `limit`,
            `next_offset`, `truncated`, and `latest_revision` with the evidence
            state of the newest submitted proposal.
        """
        if not _is_str(ticket_id) or not ticket_id.strip():
            return _err("invalid_argument", "ticket_id must be a non-empty string")
        if not _is_int(offset) or offset < 0:
            return _err("invalid_argument", "offset must be a non-negative integer")
        if not _is_int(limit):
            return _err("invalid_argument", "limit must be an integer")
        if not _is_int(findings_offset) or findings_offset < 0:
            return _err("invalid_argument", "findings_offset must be a non-negative integer")
        if revision_label is not None and (not _is_str(revision_label) or not revision_label.strip()):
            return _err("invalid_argument", "revision_label must be a non-empty string or null")
        if review_id is not None and (not _is_str(review_id) or not review_id.strip()):
            return _err("invalid_argument", "review_id must be a non-empty string or null")
        if ticket_id not in self.config.tickets:
            return _err("not_found", "no change ticket %r in PatchDiff" % ticket_id)

        revisions = {rev.revision_label: rev for rev in self._ticket_revisions(ticket_id)}
        rows = []
        for kind, table in (("lint", self.config.lint_reviews), ("test", self.config.test_reviews)):
            for stored in table.values():
                if stored.revision_label not in revisions:
                    continue
                if revision_label is not None and stored.revision_label != revision_label:
                    continue
                if review_id is not None and stored.review_id != review_id:
                    continue
                rows.append((stored.received_at, stored.review_id, kind, stored))
        rows.sort(key=lambda row: (row[0], row[1], row[2]))

        window = max(1, min(50, limit))
        page = rows[offset : offset + window]
        next_offset = offset + len(page) if offset + len(page) < len(rows) else None

        latest = [rev for rev in revisions.values() if rev.state == "submitted"]
        latest.sort(key=lambda rev: (rev.submitted_at or "", rev.revision_label))
        latest_payload = None
        if latest:
            current = latest[-1]
            clean_lint = [
                stored.review_id
                for stored in self.config.lint_reviews.values()
                if stored.revision_label == current.revision_label
                and stored.revision_digest == current.revision_digest
                and stored.verdict == "clean"
            ]
            approved_test = [
                stored.review_id
                for stored in self.config.test_reviews.values()
                if stored.revision_label == current.revision_label
                and stored.revision_digest == current.revision_digest
                and stored.verdict == "approved"
            ]
            latest_payload = {
                "revision_label": current.revision_label,
                "revision_digest": current.revision_digest,
                "state": current.state,
                "scope": list(current.scope),
                "clean_lint_review": sorted(clean_lint)[0] if clean_lint else None,
                "approved_test_review": sorted(approved_test)[0] if approved_test else None,
                "reviews_agree": bool(clean_lint and approved_test),
                "caveat": (
                    "PatchDiff stores review evidence only; it cannot prove PatchLint scanned "
                    "every scope path, and merge authorization rests with PatchMerge's five "
                    "references for this digest."
                ),
            }

        return _ok(
            ticket_id=ticket_id,
            review_count=len(rows),
            items=[self._review_view(ticket_id, kind, stored, findings_offset) for _, _, kind, stored in page],
            offset=offset,
            limit=window,
            next_offset=next_offset,
            truncated=next_offset is not None,
            latest_revision=latest_payload,
        )

    # -- ingest tools ----------------------------------------------------
    def _resolve_review_target(self, revision_digest: str):
        """Find the submitted revision a review belongs to, and bind it."""
        submitted = [
            rev
            for rev in self.config.revisions.values()
            if rev.state in ("submitted", "superseded")
        ]
        if not submitted:
            return None, "not_found"
        key = lambda rev: (rev.submitted_at or "", rev.revision_label)
        bound = sorted([rev for rev in submitted if rev.revision_digest == revision_digest], key=key)
        if bound:
            return bound[0], None
        unbound = sorted([rev for rev in submitted if rev.revision_digest is None], key=key)
        if unbound:
            return unbound[-1], None
        return None, "digest_conflict"

    @tool
    def ingest_lint_review(
        self,
        review_id: str,
        revision_digest: str,
        policy_id: str,
        items: List[Dict[str, Union[str, int]]],
        counts: Dict[str, int],
        verdict: Literal["clean", "open_findings"],
    ) -> dict:
        """Record one PatchLint review exactly as the style reviewer sent it.

        The review is stored immutably: PatchDiff has no tool that edits a
        disposition, a rule, a verdict or a finding, so recovery from an open
        finding is a new revision, never a mutation of the evidence. The first
        review ingested for a submitted revision binds its 40-hex revision digest;
        a later review for a different digest is refused, and evidence bound to a
        superseded revision stays readable but never credits the newer one.

        Args:
            review_id: Review id from PatchLint, e.g. `lint-2041-a`.
            revision_digest: 40-hex digest PatchLint reviewed, e.g. `3f9c...`.
            policy_id: Lint policy id that was applied, e.g. `lint-policy-v3`.
            items: Findings, each `{file, line, rule, severity, message,
                disposition}` with rule `E501` or `F401`, severity `error`,
                `warning` or `info`, and disposition `open`, `waived` or `fixed`;
                at most 200 per review.
            counts: Object of non-negative integer counts, e.g. `{error: 2}`.
            verdict: `clean` or `open_findings`; it must agree with the findings.

        Returns:
            `review_id`, the bound `revision_label` and `revision_digest`, policy
            id, verdict, stored counts, `open_count` and `received_at`. Refusals
            include `duplicate_review`, `duplicate_conflict`, `digest_conflict`,
            `invalid_digest` and `inconsistent_review`.
        """
        if not _is_str(review_id) or not review_id.strip():
            return _err("invalid_argument", "review_id must be a non-empty string")
        if not _is_str(revision_digest) or not _HEX40.match(revision_digest):
            return _err(
                "invalid_digest",
                "revision_digest must be 40 lowercase hex characters, got %r" % (revision_digest,),
            )
        if not _is_str(policy_id) or not policy_id.strip():
            return _err("invalid_argument", "policy_id must be a non-empty string")
        if verdict not in ("clean", "open_findings"):
            return _err(
                "invalid_argument",
                "verdict must be clean or open_findings, got %r" % (verdict,),
            )
        if not isinstance(items, list):
            return _err("invalid_argument", "items must be a list of finding objects")
        if len(items) > 200:
            return _err(
                "too_many_items",
                "this review carries %d findings; a bounded review holds at most 200" % len(items),
            )
        normalized = []
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                return _err("invalid_argument", "items[%d] must be an object" % index)
            finding_file = item.get("file")
            finding_line = item.get("line")
            rule = item.get("rule")
            severity = item.get("severity")
            message = item.get("message")
            disposition = item.get("disposition")
            if not _is_str(finding_file) or not finding_file.strip():
                return _err("invalid_argument", "items[%d].file must be a non-empty string" % index)
            if not _is_int(finding_line) or finding_line < 1:
                return _err("invalid_argument", "items[%d].line must be a positive integer" % index)
            if rule not in ("E501", "F401"):
                return _err("invalid_argument", "items[%d].rule must be E501 or F401" % index)
            if severity not in ("error", "warning", "info"):
                return _err(
                    "invalid_argument",
                    "items[%d].severity must be error, warning or info" % index,
                )
            if not _is_str(message):
                return _err("invalid_argument", "items[%d].message must be a string" % index)
            if disposition not in ("open", "waived", "fixed"):
                return _err(
                    "invalid_argument",
                    "items[%d].disposition must be open, waived or fixed" % index,
                )
            normalized.append(
                {
                    "file": finding_file,
                    "line": finding_line,
                    "rule": rule,
                    "severity": severity,
                    "message": message,
                    "disposition": disposition,
                }
            )
        if not isinstance(counts, dict):
            return _err("invalid_argument", "counts must be an object of integer counts")
        clean_counts = {}
        for key, value in counts.items():
            if not _is_str(key) or not key.strip():
                return _err("invalid_argument", "counts keys must be non-empty strings")
            if not _is_int(value) or value < 0:
                return _err(
                    "invalid_argument",
                    "counts[%r] must be a non-negative integer, got %r" % (key, value),
                )
            clean_counts[key] = value

        incoming = {
            "review_id": review_id,
            "revision_digest": revision_digest,
            "policy_id": policy_id,
            "items": normalized,
            "counts": clean_counts,
            "verdict": verdict,
        }
        existing = self.config.lint_reviews.get(review_id)
        if existing is not None:
            current = {
                "review_id": existing.review_id,
                "revision_digest": existing.revision_digest,
                "policy_id": existing.policy_id,
                "items": [item.model_dump() for item in existing.items],
                "counts": dict(existing.counts),
                "verdict": existing.verdict,
            }
            if current == incoming:
                return _err(
                    "duplicate_review",
                    "lint review %r is already stored with identical content; nothing was written"
                    % review_id,
                )
            return _err(
                "duplicate_conflict",
                "lint review %r is already stored with different content; received reviews are "
                "immutable" % review_id,
            )
        if review_id in self.config.test_reviews:
            return _err(
                "duplicate_conflict",
                "review id %r is already used by a stored test review" % review_id,
            )

        open_items = [item for item in normalized if item["disposition"] == "open"]
        if verdict == "clean" and open_items:
            return _err(
                "inconsistent_review",
                "verdict clean cannot carry open findings (%d open, first at %s:%d)"
                % (len(open_items), open_items[0]["file"], open_items[0]["line"]),
            )
        if verdict == "open_findings" and not open_items:
            return _err(
                "inconsistent_review",
                "verdict open_findings needs at least one finding with disposition open",
            )

        target, failure = self._resolve_review_target(revision_digest)
        if target is None:
            if failure == "digest_conflict":
                return _err(
                    "digest_conflict",
                    "every submitted revision is already bound to a different digest; %r credits "
                    "nothing" % revision_digest,
                )
            return _err(
                "not_found",
                "no submitted revision can carry %r; submit the proposal before its reviews arrive"
                % revision_digest,
            )

        candidate = self.config.model_copy(deep=True)
        stamp = _stamp_and_advance(candidate)
        stored_target = candidate.revisions[target.revision_label]
        bound_now = stored_target.revision_digest is None
        if bound_now:
            stored_target.revision_digest = revision_digest
        stored_target.reviews.append(
            ReviewRef(
                review_id=review_id,
                kind="lint",
                verdict=verdict,
                revision_digest=revision_digest,
            )
        )
        review = LintReview(
            review_id=review_id,
            revision_label=stored_target.revision_label,
            revision_digest=revision_digest,
            policy_id=policy_id,
            items=normalized,
            counts=clean_counts,
            verdict=verdict,
            received_at=stamp,
        )
        candidate.lint_reviews[review_id] = review
        candidate.tickets[stored_target.ticket_id].updated_at = stamp
        validated = self._commit(candidate)
        return _ok(
            review_id=review_id,
            ticket_id=validated.revisions[stored_target.revision_label].ticket_id,
            revision_label=stored_target.revision_label,
            revision_digest=revision_digest,
            policy_id=policy_id,
            verdict=verdict,
            counts=dict(clean_counts),
            open_count=len(open_items),
            findings_total=len(normalized),
            bound_now=bound_now,
            received_at=stamp,
            disposition_note="Dispositions belong to PatchLint; PatchDiff only stores them.",
        )

    @tool
    def ingest_test_review(
        self,
        review_id: str,
        inventory_id: str,
        revision_digest: str,
        required_count: int,
        observed_count: int,
        missing: List[str],
        extra: List[str],
        skipped: List[str],
        verdict: Literal["approved", "rejected"],
        reason_code: str,
    ) -> dict:
        """Record one PatchTests manifest review exactly as QA sent it.

        The review is stored immutably and is valid only for its own revision
        digest and inventory id. A review against an inventory the revision was
        not submitted under is stale and refused; an `approved` verdict that still
        names skipped or missing nodes, or whose observed count differs from the
        required count, is inconsistent and refused. PatchDiff never runs a test
        and never overrides QA.

        Args:
            review_id: Review id from PatchTests, e.g. `inv-review-2041-002`.
            inventory_id: Required inventory the manifest was scored against,
                e.g. `inv-2041-v1`.
            revision_digest: 40-hex digest the run was bound to, e.g. `b41d...`.
            required_count: Required node count of the inventory (6 here).
            observed_count: Node count actually present in the imported manifest.
            missing: Required node ids absent from the manifest.
            extra: Collected node ids outside the required inventory.
            skipped: Required node ids that were reported `skipped`.
            verdict: `approved` or `rejected`.
            reason_code: Machine-readable reason, e.g. `required_case_skipped`.

        Returns:
            `review_id`, `inventory_id`, the bound `revision_label` and digest,
            verdict, reason code, required and observed counts and the stored
            missing/extra/skipped lists. Refusals include `stale_review`,
            `inconsistent_review`, `duplicate_review`, `digest_conflict`.
        """
        if not _is_str(review_id) or not review_id.strip():
            return _err("invalid_argument", "review_id must be a non-empty string")
        if not _is_str(inventory_id) or not inventory_id.strip():
            return _err("invalid_argument", "inventory_id must be a non-empty string")
        if not _is_str(revision_digest) or not _HEX40.match(revision_digest):
            return _err(
                "invalid_digest",
                "revision_digest must be 40 lowercase hex characters, got %r" % (revision_digest,),
            )
        if not _is_int(required_count) or required_count < 0:
            return _err("invalid_argument", "required_count must be a non-negative integer")
        if not _is_int(observed_count) or observed_count < 0:
            return _err("invalid_argument", "observed_count must be a non-negative integer")
        for name, value in (("missing", missing), ("extra", extra), ("skipped", skipped)):
            if not isinstance(value, list) or any(not _is_str(node) for node in value):
                return _err("invalid_argument", "%s must be a list of node id strings" % name)
        if verdict not in ("approved", "rejected"):
            return _err("invalid_argument", "verdict must be approved or rejected, got %r" % (verdict,))
        if not _is_str(reason_code) or not reason_code.strip():
            return _err("invalid_argument", "reason_code must be a non-empty string")

        incoming = {
            "review_id": review_id,
            "inventory_id": inventory_id,
            "revision_digest": revision_digest,
            "required_count": required_count,
            "observed_count": observed_count,
            "missing": list(missing),
            "extra": list(extra),
            "skipped": list(skipped),
            "verdict": verdict,
            "reason_code": reason_code,
        }
        existing = self.config.test_reviews.get(review_id)
        if existing is not None:
            current = {
                "review_id": existing.review_id,
                "inventory_id": existing.inventory_id,
                "revision_digest": existing.revision_digest,
                "required_count": existing.required_count,
                "observed_count": existing.observed_count,
                "missing": list(existing.missing),
                "extra": list(existing.extra),
                "skipped": list(existing.skipped),
                "verdict": existing.verdict,
                "reason_code": existing.reason_code,
            }
            if current == incoming:
                return _err(
                    "duplicate_review",
                    "test review %r is already stored with identical content; nothing was written"
                    % review_id,
                )
            return _err(
                "duplicate_conflict",
                "test review %r is already stored with different content; received reviews are "
                "immutable" % review_id,
            )
        if review_id in self.config.lint_reviews:
            return _err(
                "duplicate_conflict",
                "review id %r is already used by a stored lint review" % review_id,
            )

        if verdict == "approved":
            blockers = []
            if skipped:
                blockers.append("skipped nodes %s" % list(skipped[:5]))
            if missing:
                blockers.append("missing nodes %s" % list(missing[:5]))
            if observed_count != required_count:
                blockers.append(
                    "observed_count %d differs from required_count %d"
                    % (observed_count, required_count)
                )
            if blockers:
                return _err(
                    "inconsistent_review",
                    "an approved review cannot carry %s" % "; ".join(blockers),
                )

        target, failure = self._resolve_review_target(revision_digest)
        if target is None:
            if failure == "digest_conflict":
                return _err(
                    "digest_conflict",
                    "every submitted revision is already bound to a different digest; %r credits "
                    "nothing" % revision_digest,
                )
            return _err(
                "not_found",
                "no submitted revision can carry %r; submit the proposal before its reviews arrive"
                % revision_digest,
            )
        expected_inventory = target.inventory_id or self.config.tickets[target.ticket_id].inventory_id
        if inventory_id != expected_inventory:
            return _err(
                "stale_review",
                "revision %r was submitted against inventory %r, not %r; a review of another "
                "inventory cannot credit this revision"
                % (target.revision_label, expected_inventory, inventory_id),
            )

        candidate = self.config.model_copy(deep=True)
        stamp = _stamp_and_advance(candidate)
        stored_target = candidate.revisions[target.revision_label]
        bound_now = stored_target.revision_digest is None
        if bound_now:
            stored_target.revision_digest = revision_digest
        stored_target.reviews.append(
            ReviewRef(
                review_id=review_id,
                kind="test",
                verdict=verdict,
                revision_digest=revision_digest,
            )
        )
        review = TestReview(
            review_id=review_id,
            revision_label=stored_target.revision_label,
            inventory_id=inventory_id,
            revision_digest=revision_digest,
            required_count=required_count,
            observed_count=observed_count,
            missing=list(missing),
            extra=list(extra),
            skipped=list(skipped),
            verdict=verdict,
            reason_code=reason_code,
            received_at=stamp,
        )
        candidate.test_reviews[review_id] = review
        candidate.tickets[stored_target.ticket_id].updated_at = stamp
        validated = self._commit(candidate)
        return _ok(
            review_id=review_id,
            ticket_id=validated.revisions[stored_target.revision_label].ticket_id,
            revision_label=stored_target.revision_label,
            revision_digest=revision_digest,
            inventory_id=inventory_id,
            verdict=verdict,
            reason_code=reason_code,
            required_count=required_count,
            observed_count=observed_count,
            missing=list(missing),
            extra=list(extra),
            skipped=list(skipped),
            bound_now=bound_now,
            received_at=stamp,
        )


DATABASE_SCHEMA = [
    Ticket,
    ReviewRef,
    Revision,
    LintFinding,
    LintReview,
    TestReview,
    PatchDiffState,
]

TOOL_CLASS = PatchDiff
