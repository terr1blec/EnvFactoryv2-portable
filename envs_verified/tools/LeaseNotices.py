"""LeaseNotices: the shared building-notice board for Alder Court Apartments.

Cedar Fair Property Management's property administrator posts building-wide
notices for 118 Alder Street, Providence, Rhode Island. Every notice is stored
exactly as submitted and acknowledged with HTTP-style 200; the board never
scans, redacts or corrects, so only the administrator's own readback proves a
post is building-scoped and public-only.
"""

from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

ADMIN_IDENTITY = "property.administrator@cedarfair.example"
PUBLIC_BASE_REFERENCE = "https://aldercourt.example/notices/"
NOTICE_CLASS = "BUILDING"
OPENING_TIME = "2026-07-20T14:00:00+00:00"

TITLE_MAX = 200
BODY_MAX = 5000
SCOPE_MAX = 200
REASON_MAX = 500

PAGE_SIZE_MIN = 1
PAGE_SIZE_MAX = 100
PAGE_SIZE_DEFAULT = 20

NoticeState = Literal["DRAFT", "PUBLISHED", "RETRACTED"]
SubmissionState = Literal["DRAFT", "PUBLISHED"]
AcceptedVia = Literal["POSTED", "REVISED"]

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _error(code: int, message: str, status: str) -> dict:
    """Build the board's error envelope."""
    return {"error": {"code": code, "message": message, "status": status}}


def _instant(value: str) -> Optional[datetime]:
    """Parse an RFC 3339 instant into an aware UTC datetime, or None."""
    if not isinstance(value, str) or not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _now_from(current_time: str) -> str:
    """Render the server clock as a UTC RFC 3339 'Z' timestamp."""
    parsed = _instant(current_time)
    if parsed is None:
        return current_time
    return parsed.strftime("%Y-%m-%dT%H:%M:%SZ")


def _instant_year(current_time: str) -> int:
    parsed = _instant(current_time)
    if parsed is not None:
        return parsed.year
    text = str(current_time)[:4]
    return int(text) if text.isdigit() else 2026


def _boundary(value: str, name: str):
    """Validate an optional RFC 3339 filter bound."""
    if value is None:
        return None, None
    if not isinstance(value, str):
        return None, _error(400, f"{name} must be a UTC RFC 3339 instant such as 2026-07-01T00:00:00Z", "INVALID_ARGUMENT")
    parsed = _instant(value)
    if parsed is None:
        return None, _error(400, f"{name} must be a UTC RFC 3339 instant such as 2026-07-01T00:00:00Z", "INVALID_ARGUMENT")
    return parsed, None


def _text_arg(value: str, name: str, limit: int):
    """Validate a required free-text argument: a string of 1..limit characters."""
    if not isinstance(value, str):
        return None, _error(400, f"{name} must be a string between 1 and {limit} characters", "INVALID_ARGUMENT")
    if len(value) < 1 or len(value) > limit:
        return None, _error(400, f"{name} must be between 1 and {limit} characters", "INVALID_ARGUMENT")
    return value, None


def _encode_token(offset: int, signature: str) -> str:
    payload = json.dumps({"o": offset, "s": signature}, separators=(",", ":"), sort_keys=True)
    return base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")


def _decode_token(token: str) -> Optional[dict]:
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        data = json.loads(raw)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    offset = data.get("o")
    signature = data.get("s")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        return None
    if not isinstance(signature, str):
        return None
    return {"o": offset, "s": signature}


def _post_view(post: "NoticePost") -> dict:
    """Serialize one notice exactly as the public response contract shows it."""
    return {
        "notice_reference": post.notice_reference,
        "title": post.title,
        "body": post.body,
        "audience_scope": post.audience_scope,
        "notice_class": post.notice_class,
        "state": post.state,
        "revision": post.revision,
        "created_at": post.created_at,
        "updated_at": post.updated_at,
        "retracted_at": post.retracted_at,
        "retraction_reason": post.retraction_reason,
        "posted_by": post.posted_by,
        "public_reference": post.public_reference,
    }


def _summary_view(post: "NoticePost") -> dict:
    """Serialize one listing row (no body)."""
    return {
        "notice_reference": post.notice_reference,
        "title": post.title,
        "audience_scope": post.audience_scope,
        "notice_class": post.notice_class,
        "state": post.state,
        "revision": post.revision,
        "created_at": post.created_at,
        "updated_at": post.updated_at,
    }


def _revision_view(revision: "NoticeRevision") -> dict:
    """Serialize one immutable submission snapshot."""
    return {
        "notice_reference": revision.notice_reference,
        "revision": revision.revision,
        "title": revision.title,
        "body": revision.body,
        "audience_scope": revision.audience_scope,
        "state_at_submission": revision.state_at_submission,
        "submitted_at": revision.submitted_at,
        "accepted_via": revision.accepted_via,
    }


# ---------------------------------------------------------------------------
# models
# ---------------------------------------------------------------------------
class NoticeBoard(BaseModel):
    """Fixed identity of the one shared notice board at Alder Court."""

    notice_class: Literal["BUILDING"] = Field(
        default="BUILDING",
        description="Always BUILDING; the RENEWAL and COLLECTION classes belong to LeaseMail.",
    )
    posted_by: str = Field(
        default=ADMIN_IDENTITY,
        description="Signed-in property-administrator identity copied onto every post.",
    )
    public_base_reference: str = Field(
        default=PUBLIC_BASE_REFERENCE,
        description="Prefix of each post's public_reference.",
    )


class NoticePost(BaseModel):
    """A building notice the property administrator composes, corrects and withdraws."""

    notice_reference: str = Field(description="Board-assigned stable id, NTC-YYYY-NNNN.")
    title: str = Field(min_length=1, max_length=TITLE_MAX, description="Public subject line, stored verbatim.")
    body: str = Field(min_length=1, max_length=BODY_MAX, description="Public notice text, stored verbatim and never scanned.")
    audience_scope: str = Field(min_length=1, max_length=SCOPE_MAX, description="Free-string audience scope, stored verbatim.")
    notice_class: Literal["BUILDING"] = Field(default="BUILDING", description="Always BUILDING.")
    state: NoticeState = Field(description="DRAFT, PUBLISHED or RETRACTED.")
    revision: int = Field(ge=1, description="Content revision, rising by one per accepted revise_notice.")
    created_at: str = Field(description="UTC RFC 3339 instant of the first accepted submission.")
    updated_at: str = Field(description="UTC RFC 3339 instant of the latest accepted change.")
    retracted_at: Optional[str] = Field(default=None, description="UTC RFC 3339 withdrawal instant, or null.")
    retraction_reason: Optional[str] = Field(default=None, description="Reason recorded at withdrawal, or null.")
    posted_by: str = Field(default=ADMIN_IDENTITY, description="Property-administrator identity copied from the board.")
    public_reference: str = Field(description="Public locator built from the board prefix and the reference.")


class NoticeRevision(BaseModel):
    """Immutable snapshot of one accepted submission of one notice."""

    notice_reference: str = Field(description="The post this snapshot belongs to.")
    revision: int = Field(ge=1, description="Snapshot number, ascending from 1 per post.")
    title: str = Field(description="Title as submitted at this revision.")
    body: str = Field(description="Body as submitted at this revision, including text later corrected.")
    audience_scope: str = Field(description="Audience scope as submitted at this revision.")
    state_at_submission: SubmissionState = Field(description="Post state when this text was accepted.")
    submitted_at: str = Field(description="UTC RFC 3339 instant this submission was accepted.")
    accepted_via: AcceptedVia = Field(description="POSTED for revision 1, REVISED for later corrections.")


class AudienceScope(BaseModel):
    """Advisory audience-scope row for Alder Court; never constrains a write."""

    code: str = Field(description="Scope string written into a notice, e.g. STACK-B.")
    label: str = Field(description="Human-readable scope name.")
    affected_area: str = Field(description="What the scope covers at 118 Alder Street.")


# ---------------------------------------------------------------------------
# opening fixtures (the shared dated opening state)
# ---------------------------------------------------------------------------
def _build_post(**kwargs) -> NoticePost:
    reference = kwargs["notice_reference"]
    return NoticePost(
        notice_reference=reference,
        title=kwargs["title"],
        body=kwargs["body"],
        audience_scope=kwargs["audience_scope"],
        notice_class=NOTICE_CLASS,
        state=kwargs["state"],
        revision=kwargs.get("revision", 1),
        created_at=kwargs["created_at"],
        updated_at=kwargs.get("updated_at", kwargs["created_at"]),
        retracted_at=kwargs.get("retracted_at"),
        retraction_reason=kwargs.get("retraction_reason"),
        posted_by=ADMIN_IDENTITY,
        public_reference=PUBLIC_BASE_REFERENCE + reference,
    )


def _seed_notices() -> Dict[str, NoticePost]:
    rows = [
        _build_post(
            notice_reference="NTC-2026-0001",
            title="Elevator cab lighting replacement, July 14-15",
            body=(
                "Cedar Fair Property Management will replace the cab lighting in the passenger "
                "elevator on Tuesday July 14 and Wednesday July 15, 2026, 9:00am-3:00pm EDT. "
                "One elevator stays in service at all times, and the lobby, laundry room, bike "
                "room and rear stairwell remain open as usual."
            ),
            audience_scope="ALL-UNITS",
            state="PUBLISHED",
            created_at="2026-07-10T18:00:00Z",
        ),
        _build_post(
            notice_reference="NTC-2026-0002",
            title="Balcony inspection scheduling - date pending",
            body=(
                "Third-floor balcony inspections are being scheduled for later this summer. "
                "Exact dates are not confirmed yet; a follow-up notice will be posted once the "
                "contractor confirms the inspection window. No action is needed from residents "
                "at this time."
            ),
            audience_scope="FLOOR-3",
            state="DRAFT",
            created_at="2026-07-17T19:30:00Z",
        ),
        _build_post(
            notice_reference="NTC-2026-0003",
            title="Riser flush - 2026-07-21 (contractor postponed)",
            body=(
                "The B-line riser flush originally scheduled for Tuesday July 21, 2026, "
                "8:00am-12:00pm EDT in units 1B, 2B and 3B has been postponed by the contractor. "
                "Water service will not be interrupted on July 21. A follow-up work window will "
                "be posted separately."
            ),
            audience_scope="STACK-B",
            state="RETRACTED",
            created_at="2026-07-13T16:00:00Z",
            updated_at="2026-07-15T17:05:00Z",
            retracted_at="2026-07-15T17:05:00Z",
            retraction_reason="Contractor rescheduled; follow-up window pending",
        ),
        _build_post(
            notice_reference="NTC-2025-0004",
            title="Riser flush - 2025-06-24",
            body=(
                "The annual flush of the B-line plumbing riser is scheduled for Tuesday June 24, "
                "2025, 8:00am-12:00pm EDT. Units 1B, 2B and 3B may see brief water discoloration "
                "after service is restored; run cold water for a few minutes before use."
            ),
            audience_scope="STACK-B",
            state="PUBLISHED",
            created_at="2025-06-16T16:00:00Z",
        ),
        _build_post(
            notice_reference="NTC-2026-0005",
            title="Water shutoff, 8am-noon",
            body=(
                "Water will be shut off from 8:00am to noon while the domestic water riser is "
                "repaired. Please plan accordingly and store water if needed."
            ),
            audience_scope="Alder Court Apartments \u2014 400 Elm Street, Cranston, RI",
            state="PUBLISHED",
            created_at="2026-07-01T13:00:00Z",
        ),
    ]
    return {post.notice_reference: post for post in rows}


def _seed_revisions() -> Dict[str, NoticeRevision]:
    revisions: Dict[str, NoticeRevision] = {}
    for reference, post in _seed_notices().items():
        revisions[f"{reference}#1"] = NoticeRevision(
            notice_reference=reference,
            revision=1,
            title=post.title,
            body=post.body,
            audience_scope=post.audience_scope,
            state_at_submission="DRAFT" if post.state == "DRAFT" else "PUBLISHED",
            submitted_at=post.created_at,
            accepted_via="POSTED",
        )
    return revisions


def _seed_scopes() -> List[AudienceScope]:
    return [
        AudienceScope(code="ALL-UNITS", label="Building-wide", affected_area="every unit at 118 Alder Street (18 units, 1A-3C)"),
        AudienceScope(code="STACK-B", label="B-line plumbing stack", affected_area="units 1B, 2B and 3B"),
        AudienceScope(code="FLOOR-3", label="Third floor", affected_area="units 3A, 3B and 3C and the third-floor corridor"),
        AudienceScope(code="COMMON-AREAS", label="Common areas", affected_area="lobby, laundry room, bike room and rear stairwell"),
        AudienceScope(code="PARKING-REAR", label="Rear lot parking", affected_area="rear lot and trash enclosure"),
    ]


class LeaseNoticesState(BaseModel):
    """Complete state of the Alder Court shared building-notice board."""

    current_time: str = Field(default=OPENING_TIME, description="Server clock in ISO 8601; every write stamps from it.")
    board: NoticeBoard = Field(default_factory=NoticeBoard, description="Fixed board identity: class, poster, locator prefix.")
    notices: Dict[str, NoticePost] = Field(default_factory=_seed_notices, description="Every post keyed by notice_reference.")
    revisions: Dict[str, NoticeRevision] = Field(
        default_factory=_seed_revisions,
        description="Immutable submission snapshots keyed '<notice_reference>#<revision>'.",
    )
    audience_scopes: List[AudienceScope] = Field(default_factory=_seed_scopes, description="Advisory audience-scope catalog.")
    notice_seq: int = Field(default=5, ge=0, description="Last notice number issued under the NTC-2026- prefix.")


DATABASE_SCHEMA = [NoticeBoard, NoticePost, NoticeRevision, AudienceScope, LeaseNoticesState]


AUTHORING_POLICY = {
    "seed": ["/notices", "/revisions", "/audience_scopes"],
    "advance": [],
    "protected": [
        "/current_time",
        "/notice_seq",
        "/board/notice_class",
        "/board/posted_by",
        "/board/public_base_reference",
        "/notices/*/notice_reference",
        "/notices/*/notice_class",
        "/notices/*/created_at",
        "/notices/*/posted_by",
        "/notices/*/public_reference",
    ],
    "collections": {
        "/notices": {
            "key": "notice_reference",
            "counter": "/notice_seq",
            "counter_prefix": "NTC-2026-",
        }
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring on the notice board."""
    before_revisions = before.get("revisions") or {}
    after_revisions = after.get("revisions") or {}
    for key, old_row in before_revisions.items():
        new_row = after_revisions.get(key)
        if new_row is None:
            raise ValueError(
                f"revision snapshot '{key}' was deleted: accepted submissions are append-only, so keep "
                f"'{key}' unchanged and add '{key.split('#')[0]}#<n>' for a new revision"
            )
        if new_row != old_row:
            changed = sorted(field for field in set(old_row) | set(new_row) if old_row.get(field) != new_row.get(field))
            raise ValueError(
                f"revision snapshot '{key}' was rewritten in field(s) {changed}: accepted submissions are "
                f"immutable, so keep the existing row and append a new revision row instead"
            )
    notices = after.get("notices") or {}
    for key in after_revisions:
        if "#" not in key:
            raise ValueError(f"revision row key '{key}' is malformed: use '<notice_reference>#<revision>'")
        owner = key.split("#")[0]
        if owner not in notices:
            raise ValueError(
                f"revision row '{key}' points at notice '{owner}' which does not exist: add notice '{owner}' "
                f"or remove the revision row"
            )
    for reference, post in notices.items():
        if post.get("notice_reference") != reference:
            raise ValueError(
                f"notice row '{reference}' carries notice_reference '{post.get('notice_reference')}': the row key "
                f"must equal the notice_reference '{reference}'"
            )
        if post.get("public_reference") != PUBLIC_BASE_REFERENCE + reference:
            raise ValueError(
                f"notice '{reference}' field public_reference is {post.get('public_reference')!r}: expected "
                f"{PUBLIC_BASE_REFERENCE + reference!r} (board prefix plus notice_reference)"
            )
        if post.get("notice_class") != NOTICE_CLASS:
            raise ValueError(
                f"notice '{reference}' field notice_class is {post.get('notice_class')!r}: the board only carries "
                f"{NOTICE_CLASS!r}"
            )
        revision = post.get("revision")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
            raise ValueError(f"notice '{reference}' field revision is {revision!r}: expected an integer of at least 1")
        snapshot = after_revisions.get(f"{reference}#{revision}")
        if snapshot is None:
            raise ValueError(
                f"notice '{reference}' revision {revision} has no revision row: add '{reference}#{revision}' with the "
                f"submitted title, body, audience_scope, state_at_submission, submitted_at and accepted_via"
            )
        for field in ("title", "body", "audience_scope"):
            if snapshot.get(field) != post.get(field):
                raise ValueError(
                    f"notice '{reference}' field {field} is {post.get(field)!r} but its revision {revision} snapshot "
                    f"holds {snapshot.get(field)!r}: change both together or append a new revision row"
                )
        numbers = []
        for key in after_revisions:
            if key.startswith(f"{reference}#"):
                suffix = key[len(reference) + 1:]
                if not suffix.isdigit():
                    raise ValueError(f"revision row key '{key}' is malformed: use '{reference}#<revision>'")
                numbers.append(int(suffix))
        numbers.sort()
        if numbers != list(range(1, revision + 1)):
            raise ValueError(
                f"notice '{reference}' field revision is {revision} but its snapshot numbers are {numbers}: "
                f"expected contiguous revisions 1..{revision}"
            )
        state = post.get("state")
        if state == "RETRACTED":
            if not post.get("retracted_at") or not post.get("retraction_reason"):
                raise ValueError(
                    f"notice '{reference}' field state is RETRACTED: retracted_at and retraction_reason must both "
                    f"be recorded with the withdrawal instant and the stored reason"
                )
        elif post.get("retracted_at") or post.get("retraction_reason"):
            raise ValueError(
                f"notice '{reference}' field state is {state}: retracted_at and retraction_reason must both be null "
                f"unless the post is RETRACTED"
            )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class LeaseNotices:
    """Shared building-notice board for Alder Court Apartments."""

    def __init__(self, config: dict) -> None:
        self.config = LeaseNoticesState(**config)

    # -- private helpers ---------------------------------------------------
    def _commit(self, candidate: dict) -> Optional[dict]:
        """Validate a complete candidate state and install it; returns an error or None."""
        try:
            new_state = LeaseNoticesState(**candidate)
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            location = ".".join(str(part) for part in first.get("loc", ())) or "state"
            return _error(400, f"write rejected at {location}: {first.get('msg', 'invalid value')}", "INVALID_ARGUMENT")
        self.config = new_state
        return None

    @staticmethod
    def _next_reference(candidate: dict) -> str:
        """Allocate the next NTC-YYYY-NNNN id into the candidate state."""
        notices = candidate.get("notices") or {}
        revisions = candidate.get("revisions") or {}
        seq = int(candidate.get("notice_seq") or 0)
        year = _instant_year(candidate.get("current_time") or OPENING_TIME)
        while True:
            seq += 1
            reference = f"NTC-{year}-{seq:04d}"
            if reference not in notices and f"{reference}#1" not in revisions:
                break
        candidate["notice_seq"] = seq
        return reference

    def _lookup(self, notice_reference: str):
        """Return (post, error) for an exact reference lookup."""
        if not isinstance(notice_reference, str):
            return None, _error(400, "notice_reference must be a string such as NTC-2026-0006", "INVALID_ARGUMENT")
        post = self.config.notices.get(notice_reference)
        if post is None:
            return None, _error(404, "Requested entity was not found.", "NOT_FOUND")
        return post, None

    # -- read tools --------------------------------------------------------
    @tool
    def list_notices(
        self,
        state: Literal["PUBLISHED", "DRAFT", "RETRACTED"] = "PUBLISHED",
        audience_scope: Optional[str] = None,
        posted_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        posted_to: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        page_size: int = PAGE_SIZE_DEFAULT,
        page_token: Optional[str] = None,
    ) -> dict:
        """List board posts filtered by state, exact audience scope and posting date.

        Args:
            state: Post state to list: PUBLISHED, DRAFT or RETRACTED. Defaults to PUBLISHED, so
                draft and retracted posts stay hidden unless their state is named explicitly.
            audience_scope: Exact stored audience_scope string to match, such as STACK-B or
                ALL-UNITS; omit to list every scope, including foreign or archive strings.
            posted_from: Inclusive lower bound on created_at as a UTC RFC 3339 instant,
                for example 2026-07-01T00:00:00Z.
            posted_to: Inclusive upper bound on created_at as a UTC RFC 3339 instant.
            page_size: Maximum rows to return, 1-100; defaults to 20.
            page_token: Opaque nextPageToken from a previous response, reused with the same
                filters to continue the same listing.

        Returns:
            Status 200 with a notices list ordered newest created_at first (notice_reference,
            title, audience_scope, notice_class, state, revision, created_at, updated_at) plus
            nextPageToken, or an error envelope.
        """
        if not isinstance(state, str) or state not in ("PUBLISHED", "DRAFT", "RETRACTED"):
            return _error(400, "state must be one of PUBLISHED, DRAFT or RETRACTED", "INVALID_ARGUMENT")
        if audience_scope is not None and not isinstance(audience_scope, str):
            return _error(400, "audience_scope must be a string such as STACK-B", "INVALID_ARGUMENT")
        if isinstance(page_size, bool) or not isinstance(page_size, int):
            return _error(400, "page_size must be an integer between 1 and 100", "INVALID_ARGUMENT")
        if page_size < PAGE_SIZE_MIN or page_size > PAGE_SIZE_MAX:
            return _error(400, "page_size must be between 1 and 100", "INVALID_ARGUMENT")
        lower, err = _boundary(posted_from, "posted_from")
        if err is not None:
            return err
        upper, err = _boundary(posted_to, "posted_to")
        if err is not None:
            return err
        signature = "|".join(
            [state, audience_scope or "", posted_from or "", posted_to or ""]
        )
        offset = 0
        if page_token is not None:
            if not isinstance(page_token, str):
                return _error(400, "page_token must be a nextPageToken string from a previous response", "INVALID_ARGUMENT")
            decoded = _decode_token(page_token)
            if decoded is None or decoded.get("s") != signature:
                return _error(
                    400,
                    "unrecognized page_token for these filters; restart the listing without page_token",
                    "INVALID_ARGUMENT",
                )
            offset = decoded["o"]

        rows = [post for post in self.config.notices.values() if post.state == state]
        if audience_scope is not None:
            rows = [post for post in rows if post.audience_scope == audience_scope]
        if lower is not None:
            rows = [post for post in rows if _instant(post.created_at) is not None and _instant(post.created_at) >= lower]
        if upper is not None:
            rows = [post for post in rows if _instant(post.created_at) is not None and _instant(post.created_at) <= upper]
        rows.sort(key=lambda post: (_instant(post.created_at) or _EPOCH, post.notice_reference), reverse=True)

        page = rows[offset:offset + page_size]
        next_offset = offset + page_size
        next_token = _encode_token(next_offset, signature) if next_offset < len(rows) else None
        return {"status": 200, "notices": [_summary_view(post) for post in page], "nextPageToken": next_token}

    @tool
    def read_notice(self, notice_reference: str) -> dict:
        """Read one notice exactly as persisted, in any state including DRAFT and RETRACTED.

        Args:
            notice_reference: Stable identifier in the form NTC-YYYY-NNNN, taken from
                list_notices or from an earlier post_notice, publish_notice, revise_notice or
                retract_notice response.

        Returns:
            Status 200 with the complete post: title, body, audience_scope, notice_class, state,
            revision, created_at, updated_at, retracted_at, retraction_reason, posted_by and
            public_reference; an unknown reference returns a 404 NOT_FOUND error envelope.
        """
        post, err = self._lookup(notice_reference)
        if err is not None:
            return err
        return {"status": 200, **_post_view(post)}

    @tool
    def list_notice_revisions(self, notice_reference: str) -> dict:
        """Quote every accepted submission of one notice, oldest first.

        Args:
            notice_reference: The notice whose submission history is being quoted, in the form
                NTC-YYYY-NNNN, taken from post_notice, list_notices or read_notice.

        Returns:
            Status 200 with notice_reference and a revisions list in ascending revision order
            (revision, title, body, audience_scope, state_at_submission, submitted_at,
            accepted_via); an unknown reference returns a 404 NOT_FOUND error envelope.
        """
        post, err = self._lookup(notice_reference)
        if err is not None:
            return err
        snapshots = [row for row in self.config.revisions.values() if row.notice_reference == post.notice_reference]
        snapshots.sort(key=lambda row: row.revision)
        return {
            "status": 200,
            "notice_reference": post.notice_reference,
            "revisions": [_revision_view(row) for row in snapshots],
        }

    @tool
    def list_notice_scopes(self) -> dict:
        """List the advisory audience-scope catalog for Alder Court Apartments.

        Args:
            None.

        Returns:
            Status 200 with a scopes list of code, label and affected_area rows (ALL-UNITS,
            STACK-B, FLOOR-3, COMMON-AREAS, PARKING-REAR). The catalog is advisory: writes store
            any non-empty scope string verbatim.
        """
        return {
            "status": 200,
            "scopes": [
                {"code": row.code, "label": row.label, "affected_area": row.affected_area}
                for row in self.config.audience_scopes
            ],
        }

    # -- write tools -------------------------------------------------------
    @tool
    def post_notice(
        self,
        title: str,
        body: str,
        audience_scope: str,
        state: Literal["PUBLISHED", "DRAFT"] = "PUBLISHED",
    ) -> dict:
        """Post a building notice exactly as submitted, on the public board or as a draft.

        Args:
            title: Subject line exactly as it should appear publicly, 1-200 characters.
            body: Notice text exactly as it should appear publicly, 1-5000 characters. The board
                stores it verbatim and never strips a tenant name, balance, offset amount or
                collection status, so supply building-wide public facts only.
            audience_scope: Who the notice is for, 1-200 characters; usually a code from
                list_notice_scopes such as STACK-B, but any non-empty string is stored verbatim.
            state: Initial state: PUBLISHED (default) puts the notice on the public board
                immediately; DRAFT keeps it off the public board until publish_notice is called.

        Returns:
            Status 200 with the persisted post (notice_reference, title, body, audience_scope,
            notice_class BUILDING, state, revision 1, timestamps, posted_by, public_reference), or
            a 400 INVALID_ARGUMENT error envelope when a required text is empty or over-length.
        """
        title_value, err = _text_arg(title, "title", TITLE_MAX)
        if err is not None:
            return err
        body_value, err = _text_arg(body, "body", BODY_MAX)
        if err is not None:
            return err
        scope_value, err = _text_arg(audience_scope, "audience_scope", SCOPE_MAX)
        if err is not None:
            return err
        if not isinstance(state, str) or state not in ("PUBLISHED", "DRAFT"):
            return _error(400, "state must be PUBLISHED or DRAFT", "INVALID_ARGUMENT")

        candidate = self.config.model_dump()
        reference = self._next_reference(candidate)
        now = _now_from(candidate.get("current_time") or OPENING_TIME)
        candidate["notices"][reference] = {
            "notice_reference": reference,
            "title": title_value,
            "body": body_value,
            "audience_scope": scope_value,
            "notice_class": NOTICE_CLASS,
            "state": state,
            "revision": 1,
            "created_at": now,
            "updated_at": now,
            "retracted_at": None,
            "retraction_reason": None,
            "posted_by": ADMIN_IDENTITY,
            "public_reference": PUBLIC_BASE_REFERENCE + reference,
        }
        candidate["revisions"][f"{reference}#1"] = {
            "notice_reference": reference,
            "revision": 1,
            "title": title_value,
            "body": body_value,
            "audience_scope": scope_value,
            "state_at_submission": state,
            "submitted_at": now,
            "accepted_via": "POSTED",
        }
        err = self._commit(candidate)
        if err is not None:
            return err
        return {"status": 200, **_post_view(self.config.notices[reference])}

    @tool
    def publish_notice(self, notice_reference: str) -> dict:
        """Publish a pending draft onto the public building board.

        Args:
            notice_reference: Draft notice to publish, in the form NTC-YYYY-NNNN, taken from
                post_notice or from list_notices with state DRAFT.

        Returns:
            Status 200 with the full post whose state is now PUBLISHED and public_reference is the
            public locator; an unknown reference returns 404 NOT_FOUND and a post that is not a
            draft returns 400 FAILED_PRECONDITION, both leaving the board unchanged.
        """
        post, err = self._lookup(notice_reference)
        if err is not None:
            return err
        if post.state != "DRAFT":
            return _error(400, "Only DRAFT notices can be published.", "FAILED_PRECONDITION")
        candidate = self.config.model_dump()
        candidate["notices"][post.notice_reference]["state"] = "PUBLISHED"
        candidate["notices"][post.notice_reference]["updated_at"] = _now_from(candidate.get("current_time") or OPENING_TIME)
        err = self._commit(candidate)
        if err is not None:
            return err
        return {"status": 200, **_post_view(self.config.notices[post.notice_reference])}

    @tool
    def revise_notice(
        self,
        notice_reference: str,
        title: Optional[str] = None,
        body: Optional[str] = None,
        audience_scope: Optional[str] = None,
    ) -> dict:
        """Correct a draft or published notice, keeping every earlier submission readable.

        Args:
            notice_reference: Post to correct, in the form NTC-YYYY-NNNN, taken from post_notice,
                list_notices or read_notice.
            title: Replacement subject line, 1-200 characters. Omit to keep the stored title.
            body: Replacement notice text, 1-5000 characters; replaces the whole stored body.
                Omit to keep the stored body.
            audience_scope: Replacement audience scope, 1-200 characters. Omit to keep the stored
                scope.

        Returns:
            Status 200 with the full post at the new revision plus its new updated_at; the prior
            text stays in list_notice_revisions. Unknown reference gives 404 NOT_FOUND, a
            RETRACTED post 400 FAILED_PRECONDITION, and no replacement field 400 INVALID_ARGUMENT.
        """
        post, err = self._lookup(notice_reference)
        if err is not None:
            return err
        if post.state == "RETRACTED":
            return _error(400, "Retracted notices cannot be revised; post a replacement notice.", "FAILED_PRECONDITION")
        if title is None and body is None and audience_scope is None:
            return _error(400, "Supply at least one of title, body or audience_scope", "INVALID_ARGUMENT")
        new_title, new_body, new_scope = post.title, post.body, post.audience_scope
        if title is not None:
            new_title, err = _text_arg(title, "title", TITLE_MAX)
            if err is not None:
                return err
        if body is not None:
            new_body, err = _text_arg(body, "body", BODY_MAX)
            if err is not None:
                return err
        if audience_scope is not None:
            new_scope, err = _text_arg(audience_scope, "audience_scope", SCOPE_MAX)
            if err is not None:
                return err

        candidate = self.config.model_dump()
        now = _now_from(candidate.get("current_time") or OPENING_TIME)
        revision = int(post.revision) + 1
        row = candidate["notices"][post.notice_reference]
        row["title"] = new_title
        row["body"] = new_body
        row["audience_scope"] = new_scope
        row["revision"] = revision
        row["updated_at"] = now
        candidate["revisions"][f"{post.notice_reference}#{revision}"] = {
            "notice_reference": post.notice_reference,
            "revision": revision,
            "title": new_title,
            "body": new_body,
            "audience_scope": new_scope,
            "state_at_submission": post.state,
            "submitted_at": now,
            "accepted_via": "REVISED",
        }
        err = self._commit(candidate)
        if err is not None:
            return err
        return {"status": 200, **_post_view(self.config.notices[post.notice_reference])}

    @tool
    def retract_notice(self, notice_reference: str, retraction_reason: str) -> dict:
        """Withdraw a draft or published notice from the public board, keeping its history.

        Args:
            notice_reference: Post to withdraw, in the form NTC-YYYY-NNNN, taken from
                list_notices, read_notice or a write response.
            retraction_reason: Why the notice is withdrawn, 1-500 characters, stored verbatim and
                shown on every later readback.

        Returns:
            Status 200 with the full post in state RETRACTED carrying retracted_at and the stored
            reason; nothing is deleted and the post stays readable. Unknown reference gives 404
            NOT_FOUND, an already retracted post 400 FAILED_PRECONDITION.
        """
        post, err = self._lookup(notice_reference)
        if err is not None:
            return err
        reason, err = _text_arg(retraction_reason, "retraction_reason", REASON_MAX)
        if err is not None:
            return err
        if post.state == "RETRACTED":
            return _error(400, f"Notice {post.notice_reference} is already RETRACTED.", "FAILED_PRECONDITION")
        candidate = self.config.model_dump()
        now = _now_from(candidate.get("current_time") or OPENING_TIME)
        row = candidate["notices"][post.notice_reference]
        row["state"] = "RETRACTED"
        row["retracted_at"] = now
        row["updated_at"] = now
        row["retraction_reason"] = reason
        err = self._commit(candidate)
        if err is not None:
            return err
        return {"status": 200, **_post_view(self.config.notices[post.notice_reference])}


TOOL_CLASS = LeaseNotices
