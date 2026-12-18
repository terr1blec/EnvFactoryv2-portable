"""PatchLint - the style-review gate of Halcyon Systems' CodePatchBench.

The style reviewer (`style.reviewer`) owns lint policy `lint-policy-v3` and the
revision-bound findings reviews that the change author corrects against and the
release manager cites as lint evidence.  PatchLint never edits code, never runs
Python and never approves merges.
"""

from __future__ import annotations

import re
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

TICKET_ID = "CHG-2041"
DEFAULT_POLICY_ID = "lint-policy-v3"
SERVICE = "halcyon/pricing-core"
POLICY_UPDATED_AT = "2026-07-20T14:00:00Z"
POLICY_FINGERPRINT = "4b1d7c09a2e83f56"
REVIEWER = "style.reviewer"
OPENING_CLOCK = "2026-07-20T14:00:00+00:00"

REVIEW_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,63}\Z")
DIGEST_RE = re.compile(r"^[0-9a-f]{40}\Z")
CONTENT_SHA_RE = re.compile(r"^[0-9a-f]{16}\Z")

MAX_PAGE_LINES = 200
MAX_FINDINGS_PAGE = 50
MAX_SCOPE_ENTRIES = 20

BARE_IMPORT_RE = re.compile(r"^(?P<indent>[ \t]*)import[ \t]+(?P<rest>.*)$")
FROM_IMPORT_RE = re.compile(
    r"^(?P<indent>[ \t]*)from[ \t]+(?P<module>[.\w]+)[ \t]+import[ \t]+(?P<rest>.*)$"
)
NAME_RE = re.compile(r"^[A-Za-z_]\w*\Z")


class LintRule(BaseModel):
    """One entry of the closed rule catalogue."""

    rule: Literal["E501", "F401"] = Field(description="Rule code from the closed catalogue.")
    severity: Literal["error", "warning", "info"] = Field(description="Severity of the rule.")
    waivable: bool = Field(description="Whether a finding of this rule may be waived.")
    description: str = Field(description="Short human description of the rule.")


class LintPolicy(BaseModel):
    """The in-force style rule catalogue and line-length threshold."""

    policy_id: str = Field(description="Fixed join value lint-policy-v3.")
    service: str = Field(description="Repository the policy applies to.")
    status: Literal["active", "superseded"] = Field(description="Lifecycle state of the policy.")
    max_line_length: int = Field(ge=1, description="Maximum line length in characters.")
    rules: List[LintRule] = Field(default_factory=list, description="Closed rule catalogue.")
    policy_fingerprint: str = Field(description="16-hex fingerprint of the policy text.")
    updated_at: str = Field(description="ISO-8601 UTC timestamp of the policy text.")


class PolicySnapshot(BaseModel):
    """The slice of the policy a review was judged under."""

    policy_id: str = Field(description="Policy the snapshot was taken from.")
    max_line_length: int = Field(ge=1, description="Line limit copied at open.")
    rules: List[LintRule] = Field(default_factory=list, description="Rule catalogue copied at open.")
    policy_fingerprint: str = Field(description="Fingerprint copied at open.")


class LintFinding(BaseModel):
    """A single E501/F401 defect derived from imported text."""

    ordinal: int = Field(ge=1, description="1-based position in the review's finding order.")
    file: str = Field(description="Scope path the finding cites.")
    line: int = Field(ge=1, description="1-based line number in the imported file text.")
    rule: Literal["E501", "F401"] = Field(description="Rule code.")
    severity: Literal["error", "warning", "info"] = Field(description="Severity under the stored policy.")
    message: str = Field(description="Human-readable citation.")
    disposition: Literal["open", "waived", "fixed"] = Field(description="Disposition of the finding.")


class LintCounts(BaseModel):
    """Integer counters derived from a review's findings."""

    findings_total: int = Field(default=0, ge=0, description="Total findings recorded.")
    errors: int = Field(default=0, ge=0, description="Findings with severity error.")
    warnings: int = Field(default=0, ge=0, description="Findings with severity warning.")
    info: int = Field(default=0, ge=0, description="Findings with severity info.")
    open: int = Field(default=0, ge=0, description="Findings still open.")
    waived: int = Field(default=0, ge=0, description="Findings waived.")
    fixed: int = Field(default=0, ge=0, description="Findings marked fixed.")


class LintReview(BaseModel):
    """The revision-bound style review record."""

    review_id: str = Field(description="Operator-supplied review id.")
    ticket_id: Literal["CHG-2041"] = Field(description="Task ticket the review belongs to.")
    revision_label: Optional[str] = Field(default=None, description="Opaque producer label, verbatim.")
    revision_digest: str = Field(description="40-hex digest of the judged revision.")
    policy_id: str = Field(description="Policy the review was opened under.")
    policy_snapshot: PolicySnapshot = Field(description="Policy slice captured at open.")
    scope: List[str] = Field(default_factory=list, description="Importable repository-relative paths.")
    status: Literal["draft", "finalized"] = Field(default="draft", description="Lifecycle state.")
    verdict: Optional[Literal["clean", "open_findings"]] = Field(default=None, description="Issued verdict.")
    items: List[LintFinding] = Field(default_factory=list, description="Findings in ordinal order.")
    counts: LintCounts = Field(default_factory=LintCounts, description="Derived counters.")
    created_at: str = Field(description="ISO-8601 UTC timestamp of creation.")
    finalized_at: Optional[str] = Field(default=None, description="ISO-8601 UTC timestamp of verdict.")
    reviewer: str = Field(default=REVIEWER, description="Fixed operator identity.")


class PageLine(BaseModel):
    """One numbered line of an imported snapshot page."""

    line_no: int = Field(ge=1, description="1-based absolute line number.")
    text: str = Field(description="Line text without newline characters.")


class SnapshotPage(BaseModel):
    """One bounded page of producer file text imported into a review."""

    page_id: str = Field(description="Deterministic key of the page.")
    review_id: str = Field(description="Review the page was imported into.")
    revision_digest: str = Field(description="40-hex digest carried by the producer page.")
    path: str = Field(description="Repository-relative path of the page.")
    offset: int = Field(ge=0, description="0-based line offset of the first line.")
    limit: int = Field(ge=1, le=MAX_PAGE_LINES, description="Declared page size in lines.")
    content_sha256: str = Field(description="16-hex whole-file content digest.")
    items: List[PageLine] = Field(default_factory=list, description="Lines of the page.")
    next_offset: Optional[int] = Field(default=None, description="Offset of the next page, or null.")
    truncated: bool = Field(default=False, description="True when more lines follow.")
    seq: int = Field(ge=1, description="Import order of the page within its review.")
    imported_at: str = Field(description="ISO-8601 UTC timestamp of acceptance.")


class PathCoverage(BaseModel):
    """Per-path import progress that enforces the completeness gate."""

    coverage_id: str = Field(description="Deterministic key of the coverage row.")
    review_id: str = Field(description="Review the coverage belongs to.")
    path: str = Field(description="Scope path being tracked.")
    lines_imported: int = Field(default=0, ge=0, description="Lines accepted so far.")
    complete: bool = Field(default=False, description="True after a page with truncated=false.")
    content_sha256: Optional[str] = Field(default=None, description="Pinned content digest.")
    expected_next_offset: Optional[int] = Field(default=0, description="Offset the next page must carry.")


def _default_policies() -> Dict[str, LintPolicy]:
    """The single in-force policy shipped with the bench."""
    return {
        DEFAULT_POLICY_ID: LintPolicy(
            policy_id=DEFAULT_POLICY_ID,
            service=SERVICE,
            status="active",
            max_line_length=88,
            rules=[
                LintRule(
                    rule="E501",
                    severity="error",
                    waivable=False,
                    description="line longer than max_line_length",
                ),
                LintRule(
                    rule="F401",
                    severity="error",
                    waivable=False,
                    description="imported name never used",
                ),
            ],
            policy_fingerprint=POLICY_FINGERPRINT,
            updated_at=POLICY_UPDATED_AT,
        )
    }


# ---------------------------------------------------------------------------
# Constrained E501 / F401 evaluation
# ---------------------------------------------------------------------------


def _int_arg(value: object) -> Optional[int]:
    """Return the value when it is exactly a JSON integer, else None."""
    if type(value) is int:
        return value  # type: ignore[return-value]
    return None


def _err(code: str, message: str, field: str) -> dict:
    """Build the native refusal envelope."""
    return {"error": {"code": code, "message": message, "field": field}}


def _needs_more(buf: str) -> bool:
    """True when an import statement's brackets are still open."""
    return buf.count("(") > buf.count(")") or buf.count("[") > buf.count("]")


def _split_bindings(rest: str, kind: str) -> List[str]:
    """Extract the binding names an import statement creates, in source order."""
    rest = rest.split("#")[0].strip()
    if rest.startswith("("):
        rest = rest[1:]
    if rest.endswith(")"):
        rest = rest[:-1]
    names: List[str] = []
    for part in rest.split(","):
        part = part.strip()
        if not part or part == "*":
            continue
        if " as " in part:
            name = part.split(" as ")[-1].strip()
        elif kind == "bare":
            name = part.split(".")[0].strip()
        else:
            name = part
        if NAME_RE.match(name):
            names.append(name)
    return names


def _parse_import(lines: List[str], index: int):
    """Parse one import statement starting at index, folding continuation lines."""
    line = lines[index]
    from_match = FROM_IMPORT_RE.match(line)
    bare_match = BARE_IMPORT_RE.match(line) if from_match is None else None
    if from_match is None and bare_match is None:
        return None
    kind = "from" if from_match is not None else "bare"
    buf = line
    end = index
    while _needs_more(buf) and end + 1 < len(lines):
        end += 1
        buf = buf + " " + lines[end].strip()
    if kind == "from":
        folded = FROM_IMPORT_RE.match(buf)
        rest = folded.group("rest") if folded else ""
    else:
        folded = BARE_IMPORT_RE.match(buf)
        rest = folded.group("rest") if folded else ""
    bindings = _split_bindings(rest, kind)
    deduped = list(dict.fromkeys(bindings))
    return deduped, end


def _unused_imports(lines: List[str]) -> List[tuple]:
    """Yield (line_no, [unused names]) for every import statement in the file."""
    statements = []
    index = 0
    total = len(lines)
    while index < total:
        parsed = _parse_import(lines, index)
        if parsed is None:
            index += 1
            continue
        bindings, end = parsed
        statements.append((index, end, bindings))
        index = end + 1
    if not statements:
        return []
    consumed = []
    for start, end, _bindings in statements:
        consumed.append((start, end))
    usage = "\n".join(
        line
        for position, line in enumerate(lines)
        if not any(start <= position <= end for start, end in consumed)
    )
    results = []
    for start, _end, bindings in statements:
        unused = [
            name
            for name in bindings
            if re.search(r"\b" + re.escape(name) + r"\b", usage) is None
        ]
        if unused:
            results.append((start + 1, unused))
    return results


def _evaluate_lines(
    path: str,
    lines: List[str],
    max_line_length: int,
    severities: Dict[str, str],
) -> List[dict]:
    """Run the constrained rule subset over one file's ordered line texts."""
    found: List[dict] = []
    if "E501" in severities:
        for position, text in enumerate(lines):
            if len(text) > max_line_length:
                found.append(
                    {
                        "file": path,
                        "line": position + 1,
                        "rule": "E501",
                        "severity": severities["E501"],
                        "message": "line too long (%d > %d characters)" % (len(text), max_line_length),
                        "tie": 0,
                    }
                )
    if "F401" in severities:
        for line_no, names in _unused_imports(lines):
            for order, name in enumerate(names):
                found.append(
                    {
                        "file": path,
                        "line": line_no,
                        "rule": "F401",
                        "severity": severities["F401"],
                        "message": "'%s' imported but unused" % name,
                        "tie": order,
                    }
                )
    return found


def _counts_from_findings(findings: List[dict]) -> dict:
    """Derive the seven counters from an ordered finding list."""
    counts = {
        "findings_total": len(findings),
        "errors": 0,
        "warnings": 0,
        "info": 0,
        "open": 0,
        "waived": 0,
        "fixed": 0,
    }
    for finding in findings:
        severity = finding["severity"]
        if severity == "error":
            counts["errors"] += 1
        elif severity == "warning":
            counts["warnings"] += 1
        else:
            counts["info"] += 1
        disposition = finding.get("disposition", "open")
        counts[disposition] += 1
    return counts


def _coverage_key(review_id: str, path: str) -> str:
    return "%s::%s" % (review_id, path)


def _page_key(review_id: str, path: str, offset: int) -> str:
    return "%s::%s::%d" % (review_id, path, offset)


class MainModel(BaseModel):
    """Complete PatchLint state."""

    current_time: str = Field(default=OPENING_CLOCK, description="Bench clock, ISO-8601 UTC.")
    policies: Dict[str, LintPolicy] = Field(
        default_factory=_default_policies, description="In-force lint policies keyed by policy id."
    )
    reviews: Dict[str, LintReview] = Field(default_factory=dict, description="Lint reviews keyed by review id.")
    pages: Dict[str, SnapshotPage] = Field(default_factory=dict, description="Imported snapshot pages keyed by page id.")
    coverage: Dict[str, PathCoverage] = Field(
        default_factory=dict, description="Per-path import progress keyed by review id and path."
    )


AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/policies",
        "/reviews/*/items",
        "/pages",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance writes; names the offending record and field."""
    before_reviews = before.get("reviews") or {}
    after_reviews = after.get("reviews") or {}
    for policy_id, policy in (after.get("policies") or {}).items():
        if policy.get("policy_id") != policy_id:
            raise ValueError(
                "policy %s must store policy_id %s in field policy_id, not %r"
                % (policy_id, policy_id, policy.get("policy_id"))
            )
        if int(policy.get("max_line_length") or 0) < 1:
            raise ValueError("policy %s field max_line_length must be >= 1" % policy_id)
        if not policy.get("rules"):
            raise ValueError("policy %s field rules must keep the closed rule catalogue" % policy_id)
        old_policy = (before.get("policies") or {}).get(policy_id)
        if old_policy is not None and old_policy.get("policy_fingerprint") != policy.get("policy_fingerprint"):
            raise ValueError(
                "policy %s field policy_fingerprint is immutable (%s); ship a new policy_id instead"
                % (policy_id, old_policy.get("policy_fingerprint"))
            )
    for review_id, old in before_reviews.items():
        new = after_reviews.get(review_id)
        if new is None:
            raise ValueError("review %s cannot be removed by %s" % (review_id, mode))
        for field in ("ticket_id", "revision_digest", "policy_id", "created_at", "review_id"):
            if old.get(field) != new.get(field):
                raise ValueError(
                    "review %s field %s is immutable (%r); open a new review id instead"
                    % (review_id, field, old.get(field))
                )
        if old.get("status") == "finalized":
            for field in ("status", "verdict", "items", "counts", "finalized_at", "scope"):
                if old.get(field) != new.get(field):
                    raise ValueError(
                        "finalized review %s field %s is permanent evidence and cannot change" % (review_id, field)
                    )
    for page_id, old in (before.get("pages") or {}).items():
        new = (after.get("pages") or {}).get(page_id)
        if new != old:
            raise ValueError(
                "page %s is append-only evidence; it cannot be edited or deleted by %s" % (page_id, mode)
            )
    for coverage_id, row in (after.get("coverage") or {}).items():
        review = after_reviews.get(row.get("review_id"))
        if review is None:
            raise ValueError("coverage %s references unknown review %r" % (coverage_id, row.get("review_id")))
        if row.get("path") not in (review.get("scope") or []):
            raise ValueError(
                "coverage %s path %r is not in the scope of review %s"
                % (coverage_id, row.get("path"), row.get("review_id"))
            )
        if row.get("complete"):
            if row.get("expected_next_offset") is not None:
                raise ValueError(
                    "coverage %s path %r is complete so expected_next_offset must be null"
                    % (coverage_id, row.get("path"))
                )
        elif row.get("expected_next_offset") != row.get("lines_imported"):
            raise ValueError(
                "coverage %s path %r expected_next_offset must equal lines_imported (%r)"
                % (coverage_id, row.get("path"), row.get("lines_imported"))
            )


DATABASE_SCHEMA = [
    LintRule,
    LintPolicy,
    PolicySnapshot,
    LintFinding,
    LintCounts,
    LintReview,
    PageLine,
    SnapshotPage,
    PathCoverage,
    MainModel,
]


class PatchLint:
    """Style-review gate of CodePatchBench."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- helpers ---------------------------------------------------------

    def _review(self, review_id: object) -> Optional[LintReview]:
        if not isinstance(review_id, str):
            return None
        return self.config.reviews.get(review_id)

    def _finding_payload(self, finding: LintFinding) -> dict:
        return {
            "file": finding.file,
            "line": finding.line,
            "rule": finding.rule,
            "severity": finding.severity,
            "message": finding.message,
            "disposition": finding.disposition,
        }

    def _review_payload(self, review: LintReview) -> dict:
        return {
            "review_id": review.review_id,
            "ticket_id": review.ticket_id,
            "revision_label": review.revision_label,
            "revision_digest": review.revision_digest,
            "policy_id": review.policy_id,
            "policy_fingerprint": review.policy_snapshot.policy_fingerprint,
            "max_line_length": review.policy_snapshot.max_line_length,
            "scope": list(review.scope),
            "status": review.status,
            "verdict": review.verdict,
            "items": [self._finding_payload(item) for item in review.items],
            "counts": review.counts.model_dump(),
            "created_at": review.created_at,
            "finalized_at": review.finalized_at,
            "reviewer": review.reviewer,
        }

    def _coverage_rows(self, review: LintReview) -> List[PathCoverage]:
        rows = []
        for path in review.scope:
            row = self.config.coverage.get(_coverage_key(review.review_id, path))
            if row is not None:
                rows.append(row)
        return rows

    def _coverage_payload(self, row: PathCoverage) -> dict:
        return {
            "path": row.path,
            "lines_imported": row.lines_imported,
            "complete": row.complete,
            "content_sha256": row.content_sha256,
            "expected_next_offset": row.expected_next_offset,
        }

    def _imported_lines(self, review_id: str, scope: List[str]) -> Dict[str, List[str]]:
        pages_by_path: Dict[str, List[SnapshotPage]] = {}
        for page in self.config.pages.values():
            if page.review_id == review_id:
                pages_by_path.setdefault(page.path, []).append(page)
        lines_by_path: Dict[str, List[str]] = {}
        for path in scope:
            texts: List[str] = []
            for page in sorted(pages_by_path.get(path, []), key=lambda p: p.offset):
                texts.extend(line.text for line in page.items)
            lines_by_path[path] = texts
        return lines_by_path

    def _evaluate_review(self, review: LintReview) -> List[dict]:
        lines_by_path = self._imported_lines(review.review_id, review.scope)
        snapshot = review.policy_snapshot
        severities = {rule.rule: rule.severity for rule in snapshot.rules}
        raw: List[dict] = []
        for path in review.scope:
            raw.extend(_evaluate_lines(path, lines_by_path.get(path, []), snapshot.max_line_length, severities))
        raw.sort(key=lambda item: (item["file"], item["line"], item["rule"], item["tie"]))
        findings = []
        for position, item in enumerate(raw, start=1):
            findings.append(
                {
                    "ordinal": position,
                    "file": item["file"],
                    "line": item["line"],
                    "rule": item["rule"],
                    "severity": item["severity"],
                    "message": item["message"],
                    "disposition": "open",
                }
            )
        return findings

    # -- tools -----------------------------------------------------------

    @tool
    def read_lint_policy(self, policy_id: str = DEFAULT_POLICY_ID) -> dict:
        """Read the in-force lint policy and its rule catalogue.

        Use this before opening a review to learn the line-length threshold, the closed
        set of rule codes with their severities and whether each rule may be waived, and
        to capture the fingerprint the review stores and later re-checks.

        Args:
            policy_id: Policy to read; only the shipped in-force policy `lint-policy-v3`
                exists, and it is used when the argument is omitted.

        Returns:
            The policy record with policy_id, service, status, max_line_length, rules,
            policy_fingerprint and updated_at; nothing is written.
        """
        if not isinstance(policy_id, str):
            return _err("invalid_policy_id", "policy_id must be a string", "policy_id")
        policy = self.config.policies.get(policy_id)
        if policy is None or policy.status != "active":
            return _err("policy_not_found", "no in-force lint policy with id %s" % policy_id, "policy_id")
        return {
            "policy_id": policy.policy_id,
            "service": policy.service,
            "status": policy.status,
            "max_line_length": policy.max_line_length,
            "rules": [rule.model_dump() for rule in policy.rules],
            "policy_fingerprint": policy.policy_fingerprint,
            "updated_at": policy.updated_at,
        }

    @tool
    def open_lint_review(
        self,
        review_id: str,
        ticket_id: str,
        revision_digest: str,
        policy_id: str,
        scope: List[str],
        revision_label: Optional[str] = None,
    ) -> dict:
        """Open a draft lint review bound to one revision digest, policy and file scope.

        Copies the line limit, rule catalogue and fingerprint into the review so later
        policy text cannot silently re-judge it, and creates one coverage row per scope
        path. Pages must then be imported from PatchRepo's bounded file-page readback
        until every scoped path reaches EOF before a verdict can be issued.

        Args:
            review_id: Operator-chosen id matching ^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$, for
                example `lint-2041-a`; the same string is the lint_ref peers cite.
            ticket_id: Task ticket; only `CHG-2041` is accepted.
            revision_digest: 40-hex lowercase digest of the judged revision, copied from
                PatchRepo's revision readback, e.g. `b41d7e0a92c3f586d0e1a4b7c9f2d8365a0e7c14`.
            policy_id: Policy to judge under; only `lint-policy-v3` is in force.
            scope: 1-20 repository-relative file paths copied from PatchRepo's revision
                scope; whitespace is stripped, duplicates dropped keeping first order.
            revision_label: Optional opaque producer label such as `r-2041-a`, recorded
                verbatim and never used for matching.

        Returns:
            `created` (false on an identical replay), `review` with status `draft` and
            verdict null, and `coverage` rows at offset 0 not yet complete.
        """
        if not isinstance(review_id, str) or REVIEW_ID_RE.match(review_id) is None:
            return _err(
                "invalid_review_id",
                "review_id must match ^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$",
                "review_id",
            )
        if not isinstance(ticket_id, str) or ticket_id != TICKET_ID:
            return _err("ticket_not_found", "no task ticket with id %r; only %s is accepted" % (ticket_id, TICKET_ID), "ticket_id")
        if not isinstance(revision_digest, str) or DIGEST_RE.match(revision_digest) is None:
            return _err(
                "invalid_digest",
                "revision_digest must be 40 lowercase hex characters",
                "revision_digest",
            )
        if not isinstance(policy_id, str):
            return _err("invalid_policy_id", "policy_id must be a string", "policy_id")
        policy = self.config.policies.get(policy_id)
        if policy is None or policy.status != "active":
            return _err("policy_not_found", "no in-force lint policy with id %s" % policy_id, "policy_id")
        if revision_label is not None and not isinstance(revision_label, str):
            return _err("invalid_revision_label", "revision_label must be a string or null", "revision_label")
        if not isinstance(scope, list) or not scope:
            return _err("invalid_scope", "scope must be a non-empty list of repository-relative paths", "scope")
        if len(scope) > MAX_SCOPE_ENTRIES:
            return _err("invalid_scope", "scope may hold at most %d paths" % MAX_SCOPE_ENTRIES, "scope")
        normalised: List[str] = []
        for entry in scope:
            if not isinstance(entry, str):
                return _err("invalid_scope", "every scope entry must be a string", "scope")
            path = entry.strip()
            if not path:
                return _err("invalid_scope", "scope entries must not be empty or blank", "scope")
            if path.startswith("/") or path.startswith("~"):
                return _err("invalid_scope", "scope path %s must be repository-relative" % path, "scope")
            if ".." in path.split("/"):
                return _err("invalid_scope", "scope path %s must not contain a '..' segment" % path, "scope")
            if path not in normalised:
                normalised.append(path)

        existing = self.config.reviews.get(review_id)
        if existing is not None:
            same = (
                existing.ticket_id == ticket_id
                and existing.revision_digest == revision_digest
                and existing.policy_id == policy_id
                and list(existing.scope) == normalised
                and existing.revision_label == revision_label
            )
            if not same:
                return _err(
                    "duplicate_conflict",
                    "review id %s already exists with digest %s; a differing ticket, digest, policy, scope or label cannot reuse it"
                    % (review_id, existing.revision_digest),
                    "review_id",
                )
            return {
                "created": False,
                "review": self._review_payload(existing),
                "coverage": [self._coverage_payload(row) for row in self._coverage_rows(existing)],
            }

        snapshot = PolicySnapshot(
            policy_id=policy.policy_id,
            max_line_length=policy.max_line_length,
            rules=[rule.model_copy() for rule in policy.rules],
            policy_fingerprint=policy.policy_fingerprint,
        )
        review = LintReview(
            review_id=review_id,
            ticket_id=ticket_id,
            revision_label=revision_label,
            revision_digest=revision_digest,
            policy_id=policy_id,
            policy_snapshot=snapshot,
            scope=normalised,
            status="draft",
            verdict=None,
            items=[],
            counts=LintCounts(),
            created_at=self.config.current_time,
            finalized_at=None,
            reviewer=REVIEWER,
        )
        rows = [
            PathCoverage(
                coverage_id=_coverage_key(review_id, path),
                review_id=review_id,
                path=path,
                lines_imported=0,
                complete=False,
                content_sha256=None,
                expected_next_offset=0,
            )
            for path in normalised
        ]
        self.config.reviews[review_id] = review
        for row in rows:
            self.config.coverage[row.coverage_id] = row
        return {
            "created": True,
            "review": self._review_payload(review),
            "coverage": [self._coverage_payload(row) for row in rows],
        }

    @tool
    def import_snapshot_page(
        self,
        review_id: str,
        revision_digest: str,
        path: str,
        offset: int,
        limit: int,
        content_sha256: str,
        items: List[Dict[str, Union[str, int]]],
        next_offset: Optional[int],
        truncated: bool,
    ) -> dict:
        """Import one bounded file page, exactly as PatchRepo's page readback returns it.

        The page must carry the review's own digest and a scope path, continue the path's
        offset sequence from 0 and pin the same whole-file content digest as every earlier
        page of that path; otherwise nothing is stored. An identical retry answers
        `imported=false` without duplicating lines. Repeat page by page until each scoped
        path reports `complete` before finalizing.

        Args:
            review_id: Draft review receiving the page, from `open_lint_review`.
            revision_digest: 40-hex digest carried by the producer page; must equal the
                review's digest.
            path: Repository-relative path of the page, one of the review's scope paths.
            offset: 0-based line offset of the page's first line; the first page is 0 and
                each later page equals the previous page's next_offset.
            limit: Declared page size in lines, 1-200.
            content_sha256: 16-hex lowercase whole-file content digest reported by
                PatchRepo for this path; pinned at the first page of the path.
            items: Page lines as objects `{\"line_no\": int, \"text\": str}` where line_no
                equals offset plus the item index plus 1 and text carries no newline.
            next_offset: offset plus the item count when `truncated` is true, otherwise null.
            truncated: True when the producer reported more lines after this page.

        Returns:
            `imported`, plus path, offset, limit, lines_imported, complete,
            content_sha256 and expected_next_offset for the updated coverage row.
        """
        review = self._review(review_id)
        if review is None:
            return _err("review_not_found", "no lint review with id %r" % (review_id,), "review_id")
        if review.status != "draft":
            return _err(
                "review_finalized",
                "review %s is finalized and accepts no more evidence" % review.review_id,
                "review_id",
            )
        if not isinstance(revision_digest, str) or revision_digest != review.revision_digest:
            return _err(
                "digest_mismatch",
                "page digest %r does not match review %s at %s"
                % (revision_digest, review.review_id, review.revision_digest),
                "revision_digest",
            )
        norm_path = path.strip() if isinstance(path, str) else None
        if norm_path is None or norm_path not in review.scope:
            return _err(
                "scope_violation",
                "path %r is not in the scope of review %s" % (path, review.review_id),
                "path",
            )
        limit_value = _int_arg(limit)
        if limit_value is None or limit_value < 1 or limit_value > MAX_PAGE_LINES:
            return _err(
                "invalid_limit",
                "limit must be an integer between 1 and %d" % MAX_PAGE_LINES,
                "limit",
            )
        if not isinstance(content_sha256, str) or CONTENT_SHA_RE.match(content_sha256) is None:
            return _err(
                "invalid_content_digest",
                "content_sha256 must be 16 lowercase hex characters",
                "content_sha256",
            )
        if not isinstance(items, list):
            return _err("invalid_page_shape", "items must be a list of {line_no, text} objects", "items")
        if len(items) > limit_value or len(items) > MAX_PAGE_LINES:
            return _err(
                "page_limit_exceeded",
                "page carries %d lines but limit is %d (maximum %d)"
                % (len(items), limit_value, MAX_PAGE_LINES),
                "items",
            )
        offset_value = _int_arg(offset)
        if offset_value is None:
            return _err("invalid_page_shape", "offset must be an integer", "offset")
        if type(truncated) is not bool:
            return _err("invalid_page_shape", "truncated must be a boolean", "truncated")
        if next_offset is not None and _int_arg(next_offset) is None:
            return _err("invalid_page_shape", "next_offset must be an integer or null", "next_offset")
        expected_next = offset_value + len(items)
        if truncated:
            if next_offset is None or _int_arg(next_offset) != expected_next:
                return _err(
                    "invalid_page_shape",
                    "truncated=true requires next_offset %d (offset plus %d lines)"
                    % (expected_next, len(items)),
                    "next_offset",
                )
        elif next_offset is not None:
            return _err(
                "invalid_page_shape",
                "truncated=false requires next_offset null",
                "next_offset",
            )
        parsed_lines: List[PageLine] = []
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                return _err(
                    "invalid_page_shape",
                    "items[%d] must be an object with line_no and text" % index,
                    "items",
                )
            line_no = _int_arg(item.get("line_no"))
            text = item.get("text")
            if line_no is None or not isinstance(text, str):
                return _err(
                    "invalid_page_shape",
                    "items[%d] needs an integer line_no and a string text" % index,
                    "items",
                )
            if line_no != offset_value + index + 1:
                return _err(
                    "invalid_page_shape",
                    "items[%d] line_no %d must equal offset %d plus index plus 1 (%d)"
                    % (index, line_no, offset_value, offset_value + index + 1),
                    "items",
                )
            if "\n" in text or "\r" in text:
                return _err(
                    "invalid_page_shape",
                    "items[%d] text must not contain newline characters" % index,
                    "items",
                )
            parsed_lines.append(PageLine(line_no=line_no, text=text))

        coverage = self.config.coverage.get(_coverage_key(review.review_id, norm_path))
        if coverage is None:
            return _err(
                "scope_violation",
                "path %s has no coverage row in review %s" % (norm_path, review.review_id),
                "path",
            )
        if coverage.content_sha256 is not None and coverage.content_sha256 != content_sha256:
            return _err(
                "content_conflict",
                "path %s of review %s is pinned to content_sha256 %s, not %s"
                % (norm_path, review.review_id, coverage.content_sha256, content_sha256),
                "content_sha256",
            )
        page_id = _page_key(review.review_id, norm_path, offset_value)
        existing_page = self.config.pages.get(page_id)
        if existing_page is not None:
            identical = (
                existing_page.content_sha256 == content_sha256
                and existing_page.truncated == truncated
                and existing_page.next_offset == next_offset
                and existing_page.items == parsed_lines
            )
            if identical:
                return {
                    "imported": False,
                    "review_id": review.review_id,
                    "revision_digest": review.revision_digest,
                    "path": norm_path,
                    "offset": offset_value,
                    "limit": limit_value,
                    "lines_imported": coverage.lines_imported,
                    "complete": coverage.complete,
                    "content_sha256": coverage.content_sha256,
                    "expected_next_offset": coverage.expected_next_offset,
                }
            return _err(
                "content_conflict",
                "page %s of review %s at offset %d is already stored with different text, digest or truncation"
                % (norm_path, review.review_id, offset_value),
                "offset",
            )
        if coverage.complete:
            return _err(
                "page_sequence_mismatch",
                "path %s of review %s is already imported to EOF" % (norm_path, review.review_id),
                "offset",
            )
        if offset_value != coverage.expected_next_offset:
            return _err(
                "page_sequence_mismatch",
                "path %s of review %s expects offset %d, got %d"
                % (norm_path, review.review_id, coverage.expected_next_offset, offset_value),
                "offset",
            )

        seq = sum(1 for page in self.config.pages.values() if page.review_id == review.review_id) + 1
        page = SnapshotPage(
            page_id=page_id,
            review_id=review.review_id,
            revision_digest=review.revision_digest,
            path=norm_path,
            offset=offset_value,
            limit=limit_value,
            content_sha256=content_sha256,
            items=parsed_lines,
            next_offset=None if next_offset is None else _int_arg(next_offset),
            truncated=truncated,
            seq=seq,
            imported_at=self.config.current_time,
        )
        updated = coverage.model_copy(
            update={
                "lines_imported": coverage.lines_imported + len(parsed_lines),
                "complete": not truncated,
                "content_sha256": coverage.content_sha256 or content_sha256,
                "expected_next_offset": None if truncated is False else page.next_offset,
            }
        )
        self.config.pages[page_id] = page
        self.config.coverage[coverage.coverage_id] = updated
        return {
            "imported": True,
            "review_id": review.review_id,
            "revision_digest": review.revision_digest,
            "path": norm_path,
            "offset": offset_value,
            "limit": limit_value,
            "lines_imported": updated.lines_imported,
            "complete": updated.complete,
            "content_sha256": updated.content_sha256,
            "expected_next_offset": updated.expected_next_offset,
        }

    @tool
    def finalize_lint_review(self, review_id: str) -> dict:
        """Issue a review's verdict by evaluating E501 and F401 over the fully imported text.

        Every scope path must already be imported contiguously to a page with
        `truncated=false`; otherwise the call refuses with `incomplete_snapshot` naming
        each unfinished path and the offset it expects, so a partially read file can never
        become `clean`. On success the stored policy snapshot is applied, findings are
        ordered by (file, line, rule) with 1-based ordinals and the verdict becomes
        `open_findings` when any open error remains, else `clean`. The review, its findings
        and its verdict are immutable afterwards.

        Args:
            review_id: Draft review created by `open_lint_review` and fully imported
                through `import_snapshot_page`.

        Returns:
            `review` (status finalized, verdict, items, counts, timestamps) and `recheck`
            with match, stored_counts, recomputed_counts and policy_drift.
        """
        review = self._review(review_id)
        if review is None:
            return _err("review_not_found", "no lint review with id %r" % (review_id,), "review_id")
        if review.status != "draft":
            return _err(
                "review_finalized",
                "review %s is already finalized with verdict %s" % (review.review_id, review.verdict),
                "review_id",
            )
        unfinished = [row for row in self._coverage_rows(review) if not row.complete]
        if unfinished:
            parts = ", ".join(
                "%s expects offset %s" % (row.path, 0 if row.expected_next_offset is None else row.expected_next_offset)
                for row in unfinished
            )
            return _err("incomplete_snapshot", "cannot finalize: %s" % parts, "review_id")

        derived = self._evaluate_review(review)
        findings = [LintFinding(**item) for item in derived]
        counts = LintCounts(**_counts_from_findings(derived))
        open_errors = sum(1 for item in findings if item.severity == "error" and item.disposition == "open")
        verdict = "open_findings" if open_errors else "clean"
        finalized = review.model_copy(
            update={
                "status": "finalized",
                "verdict": verdict,
                "items": findings,
                "counts": counts,
                "finalized_at": self.config.current_time,
            }
        )
        self.config.reviews[review.review_id] = finalized
        return {"review": self._review_payload(finalized), "recheck": self._recheck(finalized)}

    def _recheck(self, review: LintReview) -> Optional[dict]:
        if review.status != "finalized":
            return None
        recomputed = self._evaluate_review(review)
        recomputed_counts = _counts_from_findings(recomputed)
        stored = [self._finding_payload(item) for item in review.items]
        recomputed_public = [
            {
                "file": item["file"],
                "line": item["line"],
                "rule": item["rule"],
                "severity": item["severity"],
                "message": item["message"],
                "disposition": item["disposition"],
            }
            for item in recomputed
        ]
        match = stored == recomputed_public and review.counts.model_dump() == recomputed_counts
        active = self.config.policies.get(review.policy_id)
        drift = active is None or active.policy_fingerprint != review.policy_snapshot.policy_fingerprint
        return {
            "match": match,
            "stored_counts": review.counts.model_dump(),
            "recomputed_counts": recomputed_counts,
            "policy_drift": drift,
        }

    @tool
    def get_lint_review(self, review_id: str) -> dict:
        """Read one review back with its per-path coverage and an independent recheck.

        Safe to call repeatedly: nothing is re-finalized, re-imported or advanced. For a
        finalized review the recheck recomputes E501 and F401 from the stored pages under
        the stored policy snapshot, so a `clean` verdict is confirmed by an independent
        recomputation rather than by its own verdict field.

        Args:
            review_id: Review to read, for example `lint-2041-a` or `lint-2041-b`.

        Returns:
            `review` (ticket, label, digest, policy fingerprint and line limit, scope,
            status, verdict, items, counts, timestamps), `coverage` per scope path and
            `recheck` with match, stored_counts, recomputed_counts and policy_drift.
        """
        review = self._review(review_id)
        if review is None:
            return _err("review_not_found", "no lint review with id %r" % (review_id,), "review_id")
        return {
            "review": self._review_payload(review),
            "coverage": [self._coverage_payload(row) for row in self._coverage_rows(review)],
            "recheck": self._recheck(review),
        }

    @tool
    def list_lint_findings(
        self,
        review_id: str,
        offset: int = 0,
        limit: int = MAX_FINDINGS_PAGE,
        rule: Optional[str] = None,
        disposition: Optional[str] = None,
    ) -> dict:
        """Page the findings of a finalized review in ordinal order.

        Lets the change author fix exactly the cited file, line and rule, and lets the
        release manager see why a review is not clean, without loading a whole finding set.
        A clean review or an offset equal to the total returns an ordinary empty page.

        Args:
            review_id: Finalized review whose findings are listed; a draft is refused
                with `review_not_finalized`.
            offset: 0-based index into the filtered list, default 0; may equal the total.
            limit: Page size in findings, 1-50, default 50.
            rule: Optional rule filter, one of `E501` or `F401`.
            disposition: Optional disposition filter, one of `open`, `waived` or `fixed`.

        Returns:
            `items` with ordinal, file, line, rule, severity, message and disposition,
            plus total, next_offset (int or null) and truncated.
        """
        review = self._review(review_id)
        if review is None:
            return _err("review_not_found", "no lint review with id %r" % (review_id,), "review_id")
        if review.status != "finalized":
            return _err(
                "review_not_finalized",
                "review %s is still a draft and records no findings" % review.review_id,
                "review_id",
            )
        if rule is not None and rule not in ("E501", "F401"):
            return _err("invalid_rule", "rule must be E501 or F401", "rule")
        if disposition is not None and disposition not in ("open", "waived", "fixed"):
            return _err(
                "invalid_disposition",
                "disposition must be open, waived or fixed",
                "disposition",
            )
        limit_value = _int_arg(limit)
        if limit_value is None or limit_value < 1 or limit_value > MAX_FINDINGS_PAGE:
            return _err("invalid_limit", "limit must be an integer between 1 and %d" % MAX_FINDINGS_PAGE, "limit")
        offset_value = _int_arg(offset)
        if offset_value is None:
            return _err("invalid_offset", "offset must be an integer", "offset")
        filtered = [
            item
            for item in review.items
            if (rule is None or item.rule == rule) and (disposition is None or item.disposition == disposition)
        ]
        total = len(filtered)
        if offset_value < 0 or offset_value > total:
            return _err(
                "offset_out_of_range",
                "offset must be between 0 and %d for review %s" % (total, review.review_id),
                "offset",
            )
        window = filtered[offset_value : offset_value + limit_value]
        items = []
        for finding in window:
            payload = self._finding_payload(finding)
            payload = {"ordinal": finding.ordinal, **payload}
            items.append(payload)
        consumed = offset_value + len(window)
        next_offset = consumed if consumed < total else None
        return {
            "review_id": review.review_id,
            "items": items,
            "total": total,
            "next_offset": next_offset,
            "truncated": next_offset is not None,
        }

    @tool
    def read_snapshot_page(self, review_id: str, path: str, offset: int = 0, limit: int = MAX_PAGE_LINES) -> dict:
        """Read numbered lines of a file page already imported into a review.

        Reproduces a finding's citation from PatchLint's own store, without re-importing
        or trusting the producer's original page. Works for draft and finalized reviews,
        never mutates, and returns an ordinary empty page when offset equals the number of
        imported lines.

        Args:
            review_id: Review whose stored page is read, draft or finalized.
            path: Repository-relative path that is one of the review's scope paths, for
                example `pricing/discounts.py`.
            offset: 0-based offset into the lines imported so far for this path, default 0.
            limit: Page size in lines, 1-200, default 200.

        Returns:
            `items` of line_no and text, plus path, offset, limit, content_sha256,
            next_offset, truncated, lines_imported and complete for the path.
        """
        review = self._review(review_id)
        if review is None:
            return _err("review_not_found", "no lint review with id %r" % (review_id,), "review_id")
        norm_path = path.strip() if isinstance(path, str) else None
        if norm_path is None or norm_path not in review.scope:
            return _err(
                "scope_violation",
                "path %r is not in the scope of review %s" % (path, review.review_id),
                "path",
            )
        limit_value = _int_arg(limit)
        if limit_value is None or limit_value < 1 or limit_value > MAX_PAGE_LINES:
            return _err("invalid_limit", "limit must be an integer between 1 and %d" % MAX_PAGE_LINES, "limit")
        offset_value = _int_arg(offset)
        if offset_value is None:
            return _err("invalid_offset", "offset must be an integer", "offset")
        coverage = self.config.coverage.get(_coverage_key(review.review_id, norm_path))
        imported = coverage.lines_imported if coverage is not None else 0
        if offset_value < 0 or offset_value > imported:
            return _err(
                "offset_out_of_range",
                "offset must be between 0 and %d for path %s of review %s"
                % (imported, norm_path, review.review_id),
                "offset",
            )
        texts = self._imported_lines(review.review_id, [norm_path]).get(norm_path, [])
        window = texts[offset_value : offset_value + limit_value]
        items = [
            {"line_no": offset_value + index + 1, "text": text}
            for index, text in enumerate(window)
        ]
        consumed = offset_value + len(window)
        next_offset = consumed if consumed < imported else None
        return {
            "review_id": review.review_id,
            "revision_digest": review.revision_digest,
            "path": norm_path,
            "offset": offset_value,
            "limit": limit_value,
            "content_sha256": coverage.content_sha256 if coverage is not None else None,
            "items": items,
            "next_offset": next_offset,
            "truncated": next_offset is not None,
            "lines_imported": imported,
            "complete": coverage.complete if coverage is not None else False,
        }

    @tool
    def discard_lint_review(self, review_id: str) -> dict:
        """Delete a mistaken draft review so the reviewer can re-open it correctly.

        Removes the review record, every imported page and every coverage row and frees the
        review_id for `open_lint_review`. A finalized review is refused because its verdict,
        findings and the pages behind them are permanent evidence peers still read.

        Args:
            review_id: Draft review to remove; any finalized review id is refused.

        Returns:
            `review_id`, `discarded` true and `pages_removed`, the number of snapshot pages
            deleted with the draft.
        """
        review = self._review(review_id)
        if review is None:
            return _err("review_not_found", "no lint review with id %r" % (review_id,), "review_id")
        if review.status != "draft":
            return _err(
                "review_finalized",
                "review %s is finalized and its findings are permanent evidence" % review.review_id,
                "review_id",
            )
        page_ids = [page_id for page_id, page in self.config.pages.items() if page.review_id == review.review_id]
        coverage_ids = [
            coverage_id for coverage_id, row in self.config.coverage.items() if row.review_id == review.review_id
        ]
        for page_id in page_ids:
            del self.config.pages[page_id]
        for coverage_id in coverage_ids:
            del self.config.coverage[coverage_id]
        del self.config.reviews[review.review_id]
        return {"review_id": review.review_id, "discarded": True, "pages_removed": len(page_ids)}


TOOL_CLASS = PatchLint
