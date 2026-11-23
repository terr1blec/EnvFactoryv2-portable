"""ReviewGate: the code reviewer's console for the Trellis repository at Arborline Software.

A reviewer records a review request per pull request and head revision, comments on the
changed files at that revision, and submits one approve / request-changes / comment
verdict bound to that exact commit. Later commits reset coverage and an author can
never approve their own change.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

REPOSITORY = "arborline/trellis"
TIME_ZONE = "America/Detroit"
SIGNED_IN_REVIEWER = "nadia.rehman"

REVIEW_STATES = ["PENDING", "COMMENTED", "APPROVED", "CHANGES_REQUESTED", "DISMISSED"]
VERDICT_EVENTS = ["APPROVE", "REQUEST_CHANGES", "COMMENT"]
COMMENT_SIDES = ["LEFT", "RIGHT"]
DISMISSAL_REASON_CODES = [
    "mistaken_verdict",
    "scope_changed",
    "reviewer_recusal",
    "revision_superseded",
]
REQUEST_STATES = ["awaiting_review", "in_review", "review_submitted", "closed"]
EVENT_NAMES = [
    "request_recorded",
    "request_corrected",
    "revision_appended",
    "verdict_reset",
    "comment_added",
    "comment_updated",
    "comment_withdrawn",
    "verdict_submitted",
    "review_body_updated",
    "review_dismissed",
    "request_closed",
]

_HEX = "0123456789abcdef"


def _valid_sha(value: object) -> bool:
    """True only for a 40-character lowercase hexadecimal commit SHA."""
    if not isinstance(value, str) or len(value) != 40:
        return False
    return all(ch in _HEX for ch in value)


def _parse_instant(text: str) -> datetime:
    """Parse an ISO-8601 instant from the state clock."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("current_time is not an ISO-8601 instant")
    raw = text.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _nth_sunday_utc(year: int, month: int, n: int, hour: int) -> datetime:
    first = date(year, month, 1)
    day = 1 + ((6 - first.weekday()) % 7) + 7 * (n - 1)
    return datetime(year, month, day, hour, tzinfo=timezone.utc)


def _detroit_offset_hours(instant: datetime) -> int:
    """US eastern offset for the instant: EDT (UTC-4) or EST (UTC-5)."""
    utc = instant.astimezone(timezone.utc)
    start = _nth_sunday_utc(utc.year, 3, 2, 7)  # 02:00 EST
    end = _nth_sunday_utc(utc.year, 11, 1, 6)  # 02:00 EDT
    return -4 if start <= utc < end else -5


class Reviewer(BaseModel):
    """A roster account that may author or review a Trellis pull request."""

    login: str = Field(description="Lowercase account login, unique across the roster.")
    display_name: str = Field(description="Human-readable name shown alongside the login.")
    team: str = Field(description="Arborline team the account belongs to.")
    can_submit_verdicts: bool = Field(
        description="Whether the account may be named as a requested reviewer."
    )


class Dismissal(BaseModel):
    """Recorded dismissal of one submitted review."""

    message: str = Field(description="Free-text explanation supplied by the reviewer.")
    reason_code: Literal[
        "mistaken_verdict", "scope_changed", "reviewer_recusal", "revision_superseded"
    ] = Field(description="Closed dismissal reason code.")
    dismissed_by: str = Field(description="Login that dismissed the review.")
    dismissed_at: str = Field(description="Server-set dismissal timestamp.")


class ReviewRequest(BaseModel):
    """The reviewer's queue record for one pull request and head revision."""

    review_request_id: int = Field(description="Local identifier assigned in creation order.")
    repository: str = Field(default=REPOSITORY, description="Always arborline/trellis.")
    pull_request_number: int = Field(description="Pull request number from RepoBench.")
    title: str = Field(description="Pull-request title copied from the upstream readback.")
    author: str = Field(description="Login of the pull-request author.")
    issue_reference: str = Field(description="IssueDesk reference, normalized with a leading #.")
    documentation_version: str = Field(description="DocsLibrary version the change was written against.")
    requested_reviewer: str = Field(description="Roster login the review was requested from.")
    base_revision: str = Field(description="40-character lowercase base commit SHA.")
    current_head_revision: str = Field(description="40-character lowercase head commit SHA.")
    changed_paths: List[str] = Field(description="Changed paths at the current head revision.")
    state: Literal["awaiting_review", "in_review", "review_submitted", "closed"] = Field(
        description="Lifecycle state of the review request."
    )
    recorded_at: str = Field(description="Server-set creation timestamp.")
    recorded_by: str = Field(description="Login of the operator who recorded the request.")
    close_reason: Optional[str] = Field(default=None, description="Why the request was closed.")
    closed_at: Optional[str] = Field(default=None, description="Server-set close timestamp.")
    closed_by: Optional[str] = Field(default=None, description="Login that closed the request.")


class PullRequestRevision(BaseModel):
    """Immutable history of one head revision that passed through a review request."""

    review_request_id: int = Field(description="Request the revision belongs to.")
    revision: str = Field(description="40-character lowercase head commit SHA.")
    previous_head_revision: Optional[str] = Field(
        default=None, description="The head this revision replaced, null for the first revision."
    )
    changed_paths: List[str] = Field(description="Paths carried by this revision.")
    note: Optional[str] = Field(default=None, description="Optional maintainer note for the push.")
    recorded_at: str = Field(description="Server-set timestamp.")
    recorded_by: str = Field(description="Login of the operator who recorded the revision.")


class Review(BaseModel):
    """A submitted verdict bound to exactly one commit SHA."""

    id: int = Field(description="Review identifier, distinct from the pull-request number.")
    review_request_id: int = Field(description="Request the review was submitted against.")
    pull_request_number: int = Field(description="Pull request the review covers.")
    reviewer: str = Field(description="Login that submitted the review.")
    commit_id: str = Field(description="40-character SHA of the head revision reviewed.")
    state: Literal["APPROVED", "CHANGES_REQUESTED", "COMMENTED", "DISMISSED"] = Field(
        description="Review state."
    )
    body: Optional[str] = Field(default=None, description="Review text.")
    submitted_at: str = Field(description="Server-set submission timestamp.")
    author_association: str = Field(default="MEMBER", description="Reviewer relationship to the repo.")
    comment_ids: List[int] = Field(default_factory=list, description="Inline comment identifiers.")
    dismissal: Optional[Dismissal] = Field(default=None, description="Dismissal record, null until dismissed.")


class ReviewComment(BaseModel):
    """A line-anchored remark on a changed file at a specific revision."""

    id: int = Field(description="Comment identifier, never reused.")
    review_request_id: int = Field(description="Request the comment belongs to.")
    review_id: Optional[int] = Field(default=None, description="Owning review, null when standalone.")
    path: str = Field(description="Changed file path at commit_id.")
    line: int = Field(description="Line number in the file at commit_id, 1 or greater.")
    side: Literal["LEFT", "RIGHT"] = Field(description="Diff side of the line.")
    start_line: Optional[int] = Field(default=None, description="First line of a multi-line remark.")
    start_side: Optional[Literal["LEFT", "RIGHT"]] = Field(
        default=None, description="Side of start_line."
    )
    body: str = Field(description="Comment text.")
    commit_id: str = Field(description="40-character SHA the comment is anchored to.")
    in_reply_to_id: Optional[int] = Field(default=None, description="Earlier comment this replies to.")
    state: Literal["active", "withdrawn"] = Field(default="active", description="Comment state.")
    withdrawn_reason: Optional[str] = Field(default=None, description="Reason supplied at withdrawal.")
    created_at: str = Field(description="Server-set creation timestamp.")
    updated_at: str = Field(description="Server-set timestamp of the last edit or withdrawal.")


class ReviewEvent(BaseModel):
    """Append-only audit trail entry for one review request."""

    review_request_id: int = Field(description="Request the event belongs to.")
    event: str = Field(description="Event name.")
    at: str = Field(description="Server-set timestamp.")
    actor: str = Field(description="Login that performed the change.")
    reason: Optional[str] = Field(default=None, description="Reason supplied with the change.")
    previous_values: Dict[str, str] = Field(default_factory=dict, description="Values before the change.")
    new_values: Dict[str, str] = Field(default_factory=dict, description="Values after the change.")


def _default_reviewers() -> Dict[str, Reviewer]:
    rows = [
        Reviewer(
            login="nadia.rehman",
            display_name="Nadia Rehman",
            team="Platform",
            can_submit_verdicts=True,
        ),
        Reviewer(
            login="priya.raman",
            display_name="Priya Raman",
            team="Application",
            can_submit_verdicts=True,
        ),
        Reviewer(
            login="theo.brant",
            display_name="Theo Brant",
            team="Application",
            can_submit_verdicts=True,
        ),
    ]
    return {row.login: row for row in rows}


class ReviewGateState(BaseModel):
    """Complete ReviewGate state; an empty dict yields the opening world."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Environment clock.")
    time_zone: str = Field(default=TIME_ZONE, description="Local time zone name.")
    repository: str = Field(default=REPOSITORY, description="Repository full name.")
    signed_in_reviewer: str = Field(default=SIGNED_IN_REVIEWER, description="Signed-in reviewer login.")
    reviewers: Dict[str, Reviewer] = Field(default_factory=_default_reviewers, description="Roster.")
    review_requests: Dict[str, ReviewRequest] = Field(
        default_factory=dict, description="Review requests keyed by review_request_id."
    )
    pull_request_revisions: Dict[str, PullRequestRevision] = Field(
        default_factory=dict, description="Revision history keyed by request id and revision."
    )
    reviews: Dict[str, Review] = Field(default_factory=dict, description="Reviews keyed by review id.")
    review_comments: Dict[str, ReviewComment] = Field(
        default_factory=dict, description="Review comments keyed by comment id."
    )
    review_events: Dict[str, ReviewEvent] = Field(
        default_factory=dict, description="Audit events keyed by event id."
    )
    next_review_request_id: int = Field(default=1, description="Next review request identifier.")
    next_review_id: int = Field(default=1, description="Next review identifier.")
    next_comment_id: int = Field(default=1, description="Next comment identifier.")
    next_event_id: int = Field(default=1, description="Next audit event identifier.")


AUTHORING_POLICY = {
    "seed": ["/reviewers"],
    "advance": [],
    "protected": [
        "/current_time",
        "/time_zone",
        "/repository",
        "/signed_in_reviewer",
        "/next_review_request_id",
        "/next_review_id",
        "/next_comment_id",
        "/next_event_id",
    ],
    "collections": {"/reviewers": {"key": "login"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the ReviewGate state."""
    state = ReviewGateState(**after)
    roster = state.reviewers
    if state.signed_in_reviewer not in roster:
        raise ValueError(
            f"/signed_in_reviewer {state.signed_in_reviewer!r} is not on /reviewers; "
            f"use one of {sorted(roster)}"
        )
    for key, row in roster.items():
        if key != row.login:
            raise ValueError(
                f"/reviewers/{key}/login must equal its key {key!r}; got {row.login!r}"
            )

    revisions: Dict[int, List[str]] = {}
    for key, rev in state.pull_request_revisions.items():
        if str(rev.review_request_id) not in state.review_requests:
            raise ValueError(
                f"/pull_request_revisions/{key}/review_request_id {rev.review_request_id} "
                f"has no matching /review_requests/{rev.review_request_id}"
            )
        revisions.setdefault(rev.review_request_id, []).append(rev.revision)

    for key, req in state.review_requests.items():
        if str(req.review_request_id) != key:
            raise ValueError(
                f"/review_requests/{key}/review_request_id must equal its key {key!r}; "
                f"got {req.review_request_id}"
            )
        for field in ("author", "requested_reviewer"):
            login = getattr(req, field)
            if login not in roster:
                raise ValueError(
                    f"/review_requests/{key}/{field} {login!r} is not on /reviewers; "
                    f"use one of {sorted(roster)}"
                )
        if req.author == req.requested_reviewer:
            raise ValueError(
                f"/review_requests/{key}/author must differ from requested_reviewer "
                f"{req.author!r}; name another roster login"
            )
        if req.current_head_revision not in revisions.get(req.review_request_id, []):
            raise ValueError(
                f"/review_requests/{key}/current_head_revision {req.current_head_revision!r} "
                f"has no /pull_request_revisions row for review request {req.review_request_id}; "
                f"recorded revisions are {revisions.get(req.review_request_id, [])}"
            )
        if req.base_revision == req.current_head_revision:
            raise ValueError(
                f"/review_requests/{key}/base_revision must differ from current_head_revision "
                f"{req.current_head_revision!r}"
            )

    for key, review in state.reviews.items():
        req = state.review_requests.get(str(review.review_request_id))
        if req is None:
            raise ValueError(
                f"/reviews/{key}/review_request_id {review.review_request_id} has no matching "
                f"/review_requests row"
            )
        if str(review.id) != key:
            raise ValueError(f"/reviews/{key}/id must equal its key {key!r}; got {review.id}")
        if review.reviewer != req.requested_reviewer:
            raise ValueError(
                f"/reviews/{key}/reviewer {review.reviewer!r} must equal "
                f"/review_requests/{req.review_request_id}/requested_reviewer "
                f"{req.requested_reviewer!r}"
            )
        if review.commit_id not in revisions.get(req.review_request_id, []):
            raise ValueError(
                f"/reviews/{key}/commit_id {review.commit_id!r} is not a recorded revision of "
                f"review request {req.review_request_id}; recorded revisions are "
                f"{revisions.get(req.review_request_id, [])}"
            )

    for key, comment in state.review_comments.items():
        if str(comment.id) != key:
            raise ValueError(
                f"/review_comments/{key}/id must equal its key {key!r}; got {comment.id}"
            )
        if str(comment.review_request_id) not in state.review_requests:
            raise ValueError(
                f"/review_comments/{key}/review_request_id {comment.review_request_id} has no "
                f"matching /review_requests row"
            )
        if comment.review_id is not None and str(comment.review_id) not in state.reviews:
            raise ValueError(
                f"/review_comments/{key}/review_id {comment.review_id} has no matching /reviews row"
            )

    for key, event in state.review_events.items():
        if str(event.review_request_id) not in state.review_requests:
            raise ValueError(
                f"/review_events/{key}/review_request_id {event.review_request_id} has no "
                f"matching /review_requests row"
            )


class ReviewGate:
    """The code reviewer's console for arborline/trellis."""

    def __init__(self, config: dict):
        self.config = ReviewGateState(**config)

    # --------------------------------------------------------------- utilities
    def _now(self) -> str:
        try:
            instant = _parse_instant(self.config.current_time)
        except ValueError:
            return self.config.current_time
        offset = timedelta(hours=_detroit_offset_hours(instant))
        return instant.astimezone(timezone(offset)).isoformat()

    def _refuse(self, status: int, resource: str, field: str, code: str, message: str) -> dict:
        labels = {400: "Bad Request", 404: "Not Found", 422: "Unprocessable Entity"}
        return {
            "message": labels.get(status, "Error"),
            "status": status,
            "errors": [
                {
                    "resource": resource,
                    "field": field,
                    "code": code,
                    "message": message,
                }
            ],
        }

    def _bad(self, resource: str, field: str, code: str, message: str) -> dict:
        return self._refuse(422, resource, field, code, message)

    def _missing(self, resource: str, field: str, message: str) -> dict:
        return self._refuse(404, resource, field, "not_found", message)

    @staticmethod
    def _int_ok(value: Union[int, str, float, bool, None]) -> bool:
        return isinstance(value, int) and not isinstance(value, bool)

    def _roster_login(self, value: Union[str, int, None]) -> Optional[str]:
        if not isinstance(value, str) or not value.strip():
            return None
        key = value.strip().lower()
        return key if key in self.config.reviewers else None

    def _clean_paths(self, paths: Union[List[str], str, None]) -> Optional[List[str]]:
        if not isinstance(paths, list) or not paths:
            return None
        cleaned: List[str] = []
        for item in paths:
            if not isinstance(item, str) or not item.strip():
                return None
            if item not in cleaned:
                cleaned.append(item)
        return cleaned

    @staticmethod
    def _normalize_issue(value: str) -> str:
        return "#" + value.strip().lstrip("#").strip()

    @staticmethod
    def _sv(value: Union[str, int, List[str], None]) -> str:
        if value is None:
            return ""
        if isinstance(value, list):
            return ", ".join(str(item) for item in value)
        return str(value)

    def _alloc(self, counter: str, taken: List[int]) -> int:
        used = set(taken)
        value = getattr(self.config, counter)
        while value in used:
            value += 1
        setattr(self.config, counter, value + 1)
        return value

    def _next_request_id(self) -> int:
        return self._alloc(
            "next_review_request_id",
            [int(key) for key in self.config.review_requests],
        )

    def _next_review_id(self) -> int:
        return self._alloc("next_review_id", [int(key) for key in self.config.reviews])

    def _next_comment_id(self) -> int:
        return self._alloc("next_comment_id", [int(key) for key in self.config.review_comments])

    def _next_event_id(self) -> int:
        return self._alloc("next_event_id", [int(key) for key in self.config.review_events])

    def _event(
        self,
        review_request_id: int,
        event: str,
        reason: Optional[str] = None,
        previous: Optional[Dict[str, str]] = None,
        new: Optional[Dict[str, str]] = None,
    ) -> None:
        event_id = self._next_event_id()
        self.config.review_events[str(event_id)] = ReviewEvent(
            review_request_id=review_request_id,
            event=event,
            at=self._now(),
            actor=self.config.signed_in_reviewer,
            reason=reason,
            previous_values=dict(previous or {}),
            new_values=dict(new or {}),
        )

    def _request(self, review_request_id: int) -> Optional[ReviewRequest]:
        return self.config.review_requests.get(str(review_request_id))

    def _revisions_for(self, review_request_id: int) -> List[PullRequestRevision]:
        rows = [
            rev
            for rev in self.config.pull_request_revisions.values()
            if rev.review_request_id == review_request_id
        ]
        following: Dict[str, PullRequestRevision] = {}
        first: Optional[PullRequestRevision] = None
        for rev in rows:
            if rev.previous_head_revision is None:
                if first is None:
                    first = rev
            else:
                following[rev.previous_head_revision] = rev
        chain: List[PullRequestRevision] = []
        seen: List[str] = []
        current = first
        while current is not None and current.revision not in seen:
            chain.append(current)
            seen.append(current.revision)
            current = following.get(current.revision)
        for rev in sorted(rows, key=lambda row: (row.recorded_at, row.revision)):
            if rev.revision not in seen:
                chain.append(rev)
                seen.append(rev.revision)
        return chain

    def _reviews_for(self, review_request_id: int) -> List[Review]:
        rows = [
            review
            for review in self.config.reviews.values()
            if review.review_request_id == review_request_id
        ]
        return sorted(rows, key=lambda row: (row.submitted_at, row.id))

    def _comments_for(self, review_request_id: int) -> List[ReviewComment]:
        rows = [
            comment
            for comment in self.config.review_comments.values()
            if comment.review_request_id == review_request_id
        ]
        return sorted(rows, key=lambda row: row.id)

    def _revision_payload(self, rev: PullRequestRevision) -> dict:
        return {
            "revision": rev.revision,
            "review_request_id": rev.review_request_id,
            "previous_head_revision": rev.previous_head_revision,
            "changed_paths": list(rev.changed_paths),
            "note": rev.note,
            "recorded_at": rev.recorded_at,
            "recorded_by": rev.recorded_by,
        }

    def _review_payload(self, review: Review) -> dict:
        return {
            "id": review.id,
            "review_request_id": review.review_request_id,
            "pull_request_number": review.pull_request_number,
            "reviewer": review.reviewer,
            "commit_id": review.commit_id,
            "state": review.state,
            "body": review.body,
            "submitted_at": review.submitted_at,
            "author_association": review.author_association,
            "comment_ids": list(review.comment_ids),
            "dismissal": review.dismissal.model_dump() if review.dismissal else None,
        }

    def _comment_payload(self, comment: ReviewComment) -> dict:
        return {
            "id": comment.id,
            "review_request_id": comment.review_request_id,
            "review_id": comment.review_id,
            "path": comment.path,
            "line": comment.line,
            "side": comment.side,
            "start_line": comment.start_line,
            "start_side": comment.start_side,
            "body": comment.body,
            "commit_id": comment.commit_id,
            "in_reply_to_id": comment.in_reply_to_id,
            "state": comment.state,
            "withdrawn_reason": comment.withdrawn_reason,
            "created_at": comment.created_at,
            "updated_at": comment.updated_at,
        }

    def _request_core(self, req: ReviewRequest) -> dict:
        return {
            "review_request_id": req.review_request_id,
            "repository": req.repository,
            "pull_request_number": req.pull_request_number,
            "title": req.title,
            "author": req.author,
            "issue_reference": req.issue_reference,
            "documentation_version": req.documentation_version,
            "requested_reviewer": req.requested_reviewer,
            "base_revision": req.base_revision,
            "current_head_revision": req.current_head_revision,
            "changed_paths": list(req.changed_paths),
            "state": req.state,
            "recorded_at": req.recorded_at,
            "recorded_by": req.recorded_by,
            "close_reason": req.close_reason,
            "closed_at": req.closed_at,
            "closed_by": req.closed_by,
        }

    def _timeline(self, review_request_id: int) -> List[dict]:
        rows = [
            (int(key), event)
            for key, event in self.config.review_events.items()
            if event.review_request_id == review_request_id
        ]
        rows.sort(key=lambda item: item[0])
        return [
            {"event": event.event, "at": event.at, "actor": event.actor, "reason": event.reason}
            for _, event in rows
        ]

    def _standing_for(self, req: ReviewRequest) -> dict:
        at_head = [
            review
            for review in self.config.reviews.values()
            if review.review_request_id == req.review_request_id
            and review.commit_id == req.current_head_revision
        ]
        live = [review for review in at_head if review.state != "DISMISSED"]
        live.sort(key=lambda review: (review.submitted_at, review.id))
        top = live[-1] if live else None
        return {
            "pull_request_number": req.pull_request_number,
            "revision": req.current_head_revision,
            "review_request_id": req.review_request_id,
            "request_state": req.state,
            "verdict": top.state if top else None,
            "review_id": top.id if top else None,
            "reviewer": top.reviewer if top else None,
            "submitted_at": top.submitted_at if top else None,
            "covers_current_head": bool(top) and req.state != "closed",
            "superseded_by_revision": None,
            "dismissed": bool(at_head) and not live,
        }

    def _request_readback(self, req: ReviewRequest) -> dict:
        payload = self._request_core(req)
        payload["revisions"] = [
            self._revision_payload(rev) for rev in self._revisions_for(req.review_request_id)
        ]
        payload["reviews"] = [
            self._review_payload(review) for review in self._reviews_for(req.review_request_id)
        ]
        payload["comments"] = [
            self._comment_payload(comment) for comment in self._comments_for(req.review_request_id)
        ]
        payload["timeline"] = self._timeline(req.review_request_id)
        payload["standing"] = self._standing_for(req)
        return payload

    # ------------------------------------------------------------------- tools
    @tool
    def get_reference_data(self) -> dict:
        """Return the closed catalogs, reviewer roster, signed-in identity and current local time.

        Returns:
            The repository, signed_in_reviewer, current_time in America/Detroit, review_states, verdict_events, comment_sides, dismissal_reason_codes and reviewers; every later argument value comes from these catalogs.
        """
        return {
            "repository": self.config.repository,
            "signed_in_reviewer": self.config.signed_in_reviewer,
            "current_time": self._now(),
            "time_zone": self.config.time_zone,
            "review_states": list(REVIEW_STATES),
            "verdict_events": list(VERDICT_EVENTS),
            "comment_sides": list(COMMENT_SIDES),
            "dismissal_reason_codes": list(DISMISSAL_REASON_CODES),
            "reviewers": [
                {
                    "login": row.login,
                    "display_name": row.display_name,
                    "team": row.team,
                    "can_submit_verdicts": row.can_submit_verdicts,
                }
                for _, row in sorted(self.config.reviewers.items())
            ],
        }

    @tool
    def list_review_requests(
        self,
        state: Optional[
            Literal["awaiting_review", "in_review", "review_submitted", "closed"]
        ] = None,
        pull_request_number: Optional[int] = None,
        requested_reviewer: Optional[str] = None,
        head_revision: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List review requests in the reviewer's queue, newest last, with optional filters.

        Args:
            state: Keep only requests in this state: awaiting_review, in_review, review_submitted or closed.
            pull_request_number: Keep only requests for this pull request number.
            requested_reviewer: Roster login the review was requested from.
            head_revision: 40-character lowercase SHA; keeps requests whose current head is exactly this revision.
            limit: Page size from 1 to 100; defaults to 50.
            offset: Number of matching requests to skip; defaults to 0.

        Returns:
            total_count and items (review_request_id, pull_request_number, title, issue_reference, current_head_revision, state and recorded_at); items is empty when nothing matches.
        """
        resource = "ReviewRequest"
        if state is not None and state not in REQUEST_STATES:
            return self._bad(
                resource,
                "state",
                "invalid_state",
                f"state must be one of {', '.join(REQUEST_STATES)}.",
            )
        if pull_request_number is not None:
            if not self._int_ok(pull_request_number) or pull_request_number <= 0:
                return self._bad(
                    resource,
                    "pull_request_number",
                    "invalid",
                    "pull_request_number must be a positive integer.",
                )
        if requested_reviewer is not None and not isinstance(requested_reviewer, str):
            return self._bad(
                resource, "requested_reviewer", "invalid_type", "requested_reviewer must be a string."
            )
        if head_revision is not None and not _valid_sha(head_revision):
            return self._bad(
                resource,
                "head_revision",
                "invalid_revision",
                "head_revision must be 40 lowercase hexadecimal characters.",
            )
        if not self._int_ok(limit) or limit < 1 or limit > 100:
            return self._bad(resource, "limit", "invalid", "limit must be an integer from 1 to 100.")
        if not self._int_ok(offset) or offset < 0:
            return self._bad(resource, "offset", "invalid", "offset must be an integer of 0 or more.")

        rows = sorted(
            self.config.review_requests.values(), key=lambda row: row.review_request_id
        )
        if state is not None:
            rows = [row for row in rows if row.state == state]
        if pull_request_number is not None:
            rows = [row for row in rows if row.pull_request_number == pull_request_number]
        if requested_reviewer is not None:
            rows = [row for row in rows if row.requested_reviewer == requested_reviewer]
        if head_revision is not None:
            rows = [row for row in rows if row.current_head_revision == head_revision]

        page = rows[offset : offset + limit]
        return {
            "total_count": len(rows),
            "items": [
                {
                    "review_request_id": row.review_request_id,
                    "pull_request_number": row.pull_request_number,
                    "title": row.title,
                    "author": row.author,
                    "issue_reference": row.issue_reference,
                    "documentation_version": row.documentation_version,
                    "requested_reviewer": row.requested_reviewer,
                    "current_head_revision": row.current_head_revision,
                    "state": row.state,
                    "recorded_at": row.recorded_at,
                }
                for row in page
            ],
        }

    @tool
    def get_review_request(self, review_request_id: int) -> dict:
        """Read one review request in full: upstream facts, revisions, reviews, comments and standing verdict.

        Args:
            review_request_id: Identifier returned by list_review_requests or create_review_request.

        Returns:
            The request fields, revisions oldest first, reviews oldest first, all comments, the event timeline and standing (the verdict covering the current head, if any).
        """
        if not self._int_ok(review_request_id):
            return self._bad(
                "ReviewRequest",
                "review_request_id",
                "invalid_type",
                "review_request_id must be an integer.",
            )
        req = self._request(review_request_id)
        if req is None:
            return self._missing(
                "ReviewRequest",
                "review_request_id",
                "No review request with that identifier.",
            )
        return self._request_readback(req)

    @tool
    def create_review_request(
        self,
        pull_request_number: int,
        title: str,
        author: str,
        issue_reference: str,
        documentation_version: str,
        head_revision: str,
        base_revision: str,
        changed_paths: List[str],
        requested_reviewer: Optional[str] = None,
    ) -> dict:
        """Record the maintainer's pull request in the reviewer's queue, bound to one head revision.

        Args:
            pull_request_number: Pull request number as shown by RepoBench; a positive integer.
            title: Pull-request title from the RepoBench readback.
            author: Login of the pull-request author; a roster login that is not the requested reviewer.
            issue_reference: IssueDesk reference cited by the pull request, e.g. "#412" or "412"; stored with a leading "#".
            documentation_version: DocsLibrary version the change was written against, e.g. "trellis-client 2.4".
            head_revision: 40-character lowercase commit SHA of the pull request head.
            base_revision: 40-character lowercase commit SHA of the base; must differ from head_revision.
            changed_paths: Non-empty list of changed file paths at head_revision.
            requested_reviewer: Roster login to review; defaults to the signed-in reviewer nadia.rehman.

        Returns:
            The new request with its review_request_id, current_head_revision, changed_paths, state awaiting_review and recorded_at; that id is required by every later call.
        """
        resource = "ReviewRequest"
        if not self._int_ok(pull_request_number) or pull_request_number <= 0:
            return self._bad(
                resource,
                "pull_request_number",
                "invalid",
                "pull_request_number must be a positive integer.",
            )
        if not isinstance(title, str) or not title.strip():
            return self._bad(resource, "title", "invalid", "title must be a non-empty string.")
        if not isinstance(issue_reference, str) or not issue_reference.strip().strip("#").strip():
            return self._bad(
                resource,
                "issue_reference",
                "invalid",
                'issue_reference must cite an issue, e.g. "#412".',
            )
        if not isinstance(documentation_version, str) or not documentation_version.strip():
            return self._bad(
                resource,
                "documentation_version",
                "invalid",
                'documentation_version must be a non-empty string, e.g. "trellis-client 2.4".',
            )
        author_login = self._roster_login(author)
        if author_login is None:
            return self._bad(
                resource,
                "author",
                "unknown_login",
                f"author must be one of the roster logins: {', '.join(sorted(self.config.reviewers))}.",
            )
        if requested_reviewer is None:
            reviewer = self.config.signed_in_reviewer
        else:
            reviewer = self._roster_login(requested_reviewer)
            if reviewer is None:
                return self._bad(
                    resource,
                    "requested_reviewer",
                    "unknown_login",
                    f"requested_reviewer must be one of the roster logins: {', '.join(sorted(self.config.reviewers))}.",
                )
        if not self.config.reviewers[reviewer].can_submit_verdicts:
            return self._bad(
                resource,
                "requested_reviewer",
                "cannot_review",
                f"{reviewer} may not submit verdicts; choose another roster login.",
            )
        if author_login == reviewer:
            return self._bad(
                resource,
                "author",
                "custom",
                "The pull-request author can not be the requested reviewer.",
            )
        if not _valid_sha(head_revision):
            return self._bad(
                resource,
                "head_revision",
                "invalid_revision",
                "head_revision must be 40 lowercase hexadecimal characters.",
            )
        if not _valid_sha(base_revision):
            return self._bad(
                resource,
                "base_revision",
                "invalid_revision",
                "base_revision must be 40 lowercase hexadecimal characters.",
            )
        if head_revision == base_revision:
            return self._bad(
                resource,
                "base_revision",
                "revision_unchanged",
                "base_revision must differ from head_revision.",
            )
        paths = self._clean_paths(changed_paths)
        if paths is None:
            return self._bad(
                resource,
                "changed_paths",
                "invalid",
                "changed_paths must be a non-empty list of non-empty path strings.",
            )
        for existing in self.config.review_requests.values():
            if (
                existing.pull_request_number == pull_request_number
                and existing.requested_reviewer == reviewer
                and existing.state != "closed"
            ):
                return self._bad(
                    resource,
                    "pull_request_number",
                    "duplicate_request",
                    f"Review request {existing.review_request_id} already covers pull request {pull_request_number} for {reviewer}.",
                )

        now = self._now()
        request_id = self._next_request_id()
        request = ReviewRequest(
            review_request_id=request_id,
            repository=self.config.repository,
            pull_request_number=pull_request_number,
            title=title,
            author=author_login,
            issue_reference=self._normalize_issue(issue_reference),
            documentation_version=documentation_version,
            requested_reviewer=reviewer,
            base_revision=base_revision,
            current_head_revision=head_revision,
            changed_paths=list(paths),
            state="awaiting_review",
            recorded_at=now,
            recorded_by=self.config.signed_in_reviewer,
        )
        revision = PullRequestRevision(
            review_request_id=request_id,
            revision=head_revision,
            previous_head_revision=None,
            changed_paths=list(paths),
            note=None,
            recorded_at=now,
            recorded_by=self.config.signed_in_reviewer,
        )
        self.config.review_requests[str(request_id)] = request
        self.config.pull_request_revisions[f"{request_id}:{head_revision}"] = revision
        self._event(
            request_id,
            "request_recorded",
            new={
                "state": "awaiting_review",
                "current_head_revision": head_revision,
                "issue_reference": request.issue_reference,
            },
        )
        return self._request_core(request)

    @tool
    def correct_review_request(
        self,
        review_request_id: int,
        title: Optional[str] = None,
        issue_reference: Optional[str] = None,
        documentation_version: Optional[str] = None,
        base_revision: Optional[str] = None,
        changed_paths: Optional[List[str]] = None,
    ) -> dict:
        """Amend the recorded upstream facts of an open request without touching the head revision.

        Args:
            review_request_id: Request to amend, from list_review_requests or create_review_request.
            title: Corrected pull-request title; omit to keep the stored title.
            issue_reference: Corrected IssueDesk reference, e.g. "#412"; stored with a leading "#".
            documentation_version: Corrected DocsLibrary version, e.g. "trellis-client 2.4".
            base_revision: Corrected 40-character lowercase base commit SHA; must differ from the current head.
            changed_paths: Replacement non-empty list of changed paths for the current head.

        Returns:
            The full request readback (fields, revisions, reviews, comments, timeline and standing) after the correction; a verdict covering the head must be dismissed first.
        """
        resource = "ReviewRequest"
        if not self._int_ok(review_request_id):
            return self._bad(
                resource,
                "review_request_id",
                "invalid_type",
                "review_request_id must be an integer.",
            )
        req = self._request(review_request_id)
        if req is None:
            return self._missing(
                resource, "review_request_id", "No review request with that identifier."
            )
        if req.state == "closed":
            return self._bad(
                resource,
                "review_request_id",
                "closed_request",
                "A closed review request accepts no further changes.",
            )
        if req.state == "review_submitted":
            return self._bad(
                resource,
                "review_request_id",
                "verdict_standing",
                "A verdict covers the current head; dismiss the review before correcting the request.",
            )

        updates: Dict[str, Union[str, List[str]]] = {}
        if title is not None:
            if not isinstance(title, str) or not title.strip():
                return self._bad(resource, "title", "invalid", "title must be a non-empty string.")
            updates["title"] = title
        if issue_reference is not None:
            if (
                not isinstance(issue_reference, str)
                or not issue_reference.strip().strip("#").strip()
            ):
                return self._bad(
                    resource,
                    "issue_reference",
                    "invalid",
                    'issue_reference must cite an issue, e.g. "#412".',
                )
            updates["issue_reference"] = self._normalize_issue(issue_reference)
        if documentation_version is not None:
            if (
                not isinstance(documentation_version, str)
                or not documentation_version.strip()
            ):
                return self._bad(
                    resource,
                    "documentation_version",
                    "invalid",
                    'documentation_version must be a non-empty string, e.g. "trellis-client 2.4".',
                )
            updates["documentation_version"] = documentation_version
        if base_revision is not None:
            if not _valid_sha(base_revision):
                return self._bad(
                    resource,
                    "base_revision",
                    "invalid_revision",
                    "base_revision must be 40 lowercase hexadecimal characters.",
                )
            if base_revision == req.current_head_revision:
                return self._bad(
                    resource,
                    "base_revision",
                    "revision_unchanged",
                    "base_revision must differ from current_head_revision.",
                )
            updates["base_revision"] = base_revision
        if changed_paths is not None:
            paths = self._clean_paths(changed_paths)
            if paths is None:
                return self._bad(
                    resource,
                    "changed_paths",
                    "invalid",
                    "changed_paths must be a non-empty list of non-empty path strings.",
                )
            updates["changed_paths"] = paths

        if not updates:
            return self._bad(
                resource,
                "review_request_id",
                "no_changes",
                "Supply at least one of title, issue_reference, documentation_version, base_revision or changed_paths.",
            )

        previous: Dict[str, str] = {}
        new: Dict[str, str] = {}
        for field_name, value in updates.items():
            previous[field_name] = self._sv(getattr(req, field_name))
            new[field_name] = self._sv(value)
        for field_name, value in updates.items():
            setattr(req, field_name, value)
        if "changed_paths" in updates:
            key = f"{req.review_request_id}:{req.current_head_revision}"
            rev = self.config.pull_request_revisions.get(key)
            if rev is not None:
                rev.changed_paths = list(updates["changed_paths"])

        self._event(
            req.review_request_id, "request_corrected", previous=previous, new=new
        )
        return self._request_readback(req)

    @tool
    def append_pull_request_revision(
        self,
        review_request_id: int,
        revision: str,
        note: Optional[str] = None,
        changed_paths: Optional[List[str]] = None,
    ) -> dict:
        """Record a new head commit pushed to the branch, ending any verdict's coverage of the old head.

        Args:
            review_request_id: Request whose head moved.
            revision: 40-character lowercase commit SHA of the new head pushed by the maintainer.
            note: Optional note explaining the push, stored on the revision record.
            changed_paths: Changed paths for the new head; omit to inherit the previous revision's list.

        Returns:
            The new revision record, the request's state (awaiting_review), reset_review_id for the verdict that stopped covering the head, and standing for the new head.
        """
        resource = "PullRequestRevision"
        if not self._int_ok(review_request_id):
            return self._bad(
                "ReviewRequest",
                "review_request_id",
                "invalid_type",
                "review_request_id must be an integer.",
            )
        req = self._request(review_request_id)
        if req is None:
            return self._missing(
                "ReviewRequest", "review_request_id", "No review request with that identifier."
            )
        if req.state == "closed":
            return self._bad(
                "ReviewRequest",
                "review_request_id",
                "closed_request",
                "A closed review request accepts no further changes.",
            )
        if not _valid_sha(revision):
            return self._bad(
                resource,
                "revision",
                "invalid_revision",
                "revision must be 40 lowercase hexadecimal characters.",
            )
        if revision == req.current_head_revision:
            return self._bad(
                resource,
                "revision",
                "revision_unchanged",
                "That revision is already the current head.",
            )
        if revision == req.base_revision:
            return self._bad(
                resource,
                "revision",
                "revision_is_base",
                "That revision is the pull request's base revision, not a new head.",
            )
        for existing in self._revisions_for(req.review_request_id):
            if existing.revision == revision:
                return self._bad(
                    resource,
                    "revision",
                    "revision_recorded",
                    "That revision is already recorded for this review request.",
                )
        if changed_paths is not None:
            paths = self._clean_paths(changed_paths)
            if paths is None:
                return self._bad(
                    resource,
                    "changed_paths",
                    "invalid",
                    "changed_paths must be a non-empty list of non-empty path strings.",
                )
        else:
            paths = list(req.changed_paths)
        if note is not None and not isinstance(note, str):
            return self._bad(resource, "note", "invalid_type", "note must be a string.")

        old_head = req.current_head_revision
        standing_before = self._standing_for(req)
        now = self._now()
        record = PullRequestRevision(
            review_request_id=req.review_request_id,
            revision=revision,
            previous_head_revision=old_head,
            changed_paths=list(paths),
            note=note,
            recorded_at=now,
            recorded_by=self.config.signed_in_reviewer,
        )
        self.config.pull_request_revisions[
            f"{req.review_request_id}:{revision}"
        ] = record
        req.current_head_revision = revision
        req.changed_paths = list(paths)
        req.state = "awaiting_review"

        self._event(
            req.review_request_id,
            "revision_appended",
            reason=note,
            previous={"current_head_revision": old_head},
            new={"current_head_revision": revision},
        )
        reset_review_id = standing_before["review_id"]
        if reset_review_id is not None:
            self._event(
                req.review_request_id,
                "verdict_reset",
                previous={"review_id": str(reset_review_id), "revision": old_head},
                new={"revision": revision},
            )
        return {
            "review_request_id": req.review_request_id,
            "current_head_revision": req.current_head_revision,
            "state": req.state,
            "revision": self._revision_payload(record),
            "reset_review_id": reset_review_id,
            "standing": self._standing_for(req),
        }

    def _anchor_error(
        self,
        req: ReviewRequest,
        path: Union[str, int, None],
        line: Union[str, int, None],
        side: Union[str, int, None],
        start_line: Union[str, int, None],
        start_side: Union[str, int, None],
    ) -> Optional[dict]:
        resource = "PullRequestReviewComment"
        if not isinstance(path, str) or path not in req.changed_paths:
            return self._bad(
                resource,
                "path",
                "unknown_path",
                "path must be one of the changed paths at the current head revision: "
                + ", ".join(req.changed_paths)
                + ".",
            )
        if not self._int_ok(line) or line < 1:
            return self._bad(resource, "line", "invalid", "line must be an integer of 1 or greater.")
        if side not in COMMENT_SIDES:
            return self._bad(resource, "side", "invalid", "side must be LEFT or RIGHT.")
        if start_line is not None:
            if not self._int_ok(start_line) or start_line < 1:
                return self._bad(
                    resource,
                    "start_line",
                    "invalid",
                    "start_line must be an integer of 1 or greater.",
                )
            if start_line > line:
                return self._bad(
                    resource,
                    "start_line",
                    "invalid_range",
                    "start_line must not be greater than line.",
                )
            if start_side is None:
                return self._bad(
                    resource,
                    "start_side",
                    "missing",
                    "start_side is required when start_line is given.",
                )
            if start_side not in COMMENT_SIDES:
                return self._bad(
                    resource, "start_side", "invalid", "start_side must be LEFT or RIGHT."
                )
        elif start_side is not None:
            return self._bad(
                resource,
                "start_side",
                "invalid",
                "start_side requires start_line.",
            )
        return None

    def _comment_row(
        self,
        req: ReviewRequest,
        path: str,
        line: int,
        side: str,
        body: str,
        start_line: Optional[int],
        start_side: Optional[str],
        review_id: Optional[int],
        in_reply_to_id: Optional[int],
    ) -> ReviewComment:
        now = self._now()
        return ReviewComment(
            id=self._next_comment_id(),
            review_request_id=req.review_request_id,
            review_id=review_id,
            path=path,
            line=line,
            side=side,
            start_line=start_line,
            start_side=start_side,
            body=body,
            commit_id=req.current_head_revision,
            in_reply_to_id=in_reply_to_id,
            state="active",
            withdrawn_reason=None,
            created_at=now,
            updated_at=now,
        )

    @tool
    def add_review_comment(
        self,
        review_request_id: int,
        path: str,
        line: int,
        side: Literal["LEFT", "RIGHT"],
        body: str,
        start_line: Optional[int] = None,
        start_side: Optional[Literal["LEFT", "RIGHT"]] = None,
        in_reply_to_id: Optional[int] = None,
    ) -> dict:
        """Post a line-anchored comment on a changed file at the request's current head revision.

        Args:
            review_request_id: Request the comment belongs to.
            path: Changed file path; must appear in the current head's changed_paths.
            line: Line number in the file at the current head, 1 or greater.
            side: LEFT for the pre-change side, RIGHT for the post-change side.
            body: Comment text; must be non-empty.
            start_line: First line of a multi-line remark; omit for a single-line comment.
            start_side: LEFT or RIGHT; required when start_line is given.
            in_reply_to_id: Identifier of an earlier active comment in the same request this replies to.

        Returns:
            The comment with its id, commit_id, path, line, side, body, state active and created_at; the id is used by update_review_comment and withdraw_review_comment.
        """
        if not self._int_ok(review_request_id):
            return self._bad(
                "ReviewRequest",
                "review_request_id",
                "invalid_type",
                "review_request_id must be an integer.",
            )
        req = self._request(review_request_id)
        if req is None:
            return self._missing(
                "ReviewRequest", "review_request_id", "No review request with that identifier."
            )
        if req.state == "closed":
            return self._bad(
                "ReviewRequest",
                "review_request_id",
                "closed_request",
                "A closed review request accepts no further changes.",
            )
        if not isinstance(body, str) or not body.strip():
            return self._bad(
                "PullRequestReviewComment", "body", "invalid", "body must be a non-empty string."
            )
        problem = self._anchor_error(req, path, line, side, start_line, start_side)
        if problem is not None:
            return problem
        if in_reply_to_id is not None:
            if not self._int_ok(in_reply_to_id):
                return self._bad(
                    "PullRequestReviewComment",
                    "in_reply_to_id",
                    "invalid_type",
                    "in_reply_to_id must be an integer.",
                )
            target = self.config.review_comments.get(str(in_reply_to_id))
            if target is None or target.review_request_id != req.review_request_id:
                return self._bad(
                    "PullRequestReviewComment",
                    "in_reply_to_id",
                    "unknown_comment",
                    "in_reply_to_id must name a comment on this review request.",
                )
            if target.state != "active":
                return self._bad(
                    "PullRequestReviewComment",
                    "in_reply_to_id",
                    "comment_withdrawn",
                    "A withdrawn comment can not be replied to.",
                )

        comment = self._comment_row(
            req, path, line, side, body, start_line, start_side, None, in_reply_to_id
        )
        self.config.review_comments[str(comment.id)] = comment
        if req.state == "awaiting_review":
            req.state = "in_review"
        self._event(
            req.review_request_id,
            "comment_added",
            new={"comment_id": str(comment.id), "path": path, "line": str(line)},
        )
        return self._comment_payload(comment)

    @tool
    def update_review_comment(self, comment_id: int, body: str) -> dict:
        """Replace the text of an active review comment, keeping its anchor and revision unchanged.

        Args:
            comment_id: Comment identifier from add_review_comment, submit_review_verdict or get_review_request.
            body: Replacement comment text; must be non-empty.

        Returns:
            The comment with its original path, line, side, commit_id and created_at, the new body and a refreshed updated_at.
        """
        if not self._int_ok(comment_id):
            return self._bad(
                "PullRequestReviewComment",
                "comment_id",
                "invalid_type",
                "comment_id must be an integer.",
            )
        comment = self.config.review_comments.get(str(comment_id))
        if comment is None:
            return self._missing(
                "PullRequestReviewComment", "comment_id", "No review comment with that identifier."
            )
        req = self._request(comment.review_request_id)
        if req is not None and req.state == "closed":
            return self._bad(
                "ReviewRequest",
                "review_request_id",
                "closed_request",
                "A closed review request accepts no further changes.",
            )
        if comment.state == "withdrawn":
            return self._bad(
                "PullRequestReviewComment",
                "comment_id",
                "comment_withdrawn",
                "A withdrawn comment can not be edited.",
            )
        if not isinstance(body, str) or not body.strip():
            return self._bad(
                "PullRequestReviewComment", "body", "invalid", "body must be a non-empty string."
            )
        previous_body = comment.body
        comment.body = body
        comment.updated_at = self._now()
        self._event(
            comment.review_request_id,
            "comment_updated",
            previous={"comment_id": str(comment.id), "body": previous_body},
            new={"body": body},
        )
        return self._comment_payload(comment)

    @tool
    def withdraw_review_comment(self, comment_id: int, reason: str) -> dict:
        """Retire a mistaken review comment, keeping its text, anchor and reason readable.

        Args:
            comment_id: Comment identifier to retire.
            reason: Why the comment is withdrawn; must be non-empty and is shown with the comment.

        Returns:
            The comment now in state withdrawn with its withdrawn_reason, unchanged body and commit_id, and a refreshed updated_at; any submitted verdict keeps its coverage.
        """
        if not self._int_ok(comment_id):
            return self._bad(
                "PullRequestReviewComment",
                "comment_id",
                "invalid_type",
                "comment_id must be an integer.",
            )
        comment = self.config.review_comments.get(str(comment_id))
        if comment is None:
            return self._missing(
                "PullRequestReviewComment", "comment_id", "No review comment with that identifier."
            )
        req = self._request(comment.review_request_id)
        if req is not None and req.state == "closed":
            return self._bad(
                "ReviewRequest",
                "review_request_id",
                "closed_request",
                "A closed review request accepts no further changes.",
            )
        if comment.state == "withdrawn":
            return self._bad(
                "PullRequestReviewComment",
                "comment_id",
                "comment_withdrawn",
                "That comment is already withdrawn.",
            )
        if not isinstance(reason, str) or not reason.strip():
            return self._bad(
                "PullRequestReviewComment",
                "reason",
                "invalid",
                "reason must be a non-empty string.",
            )
        comment.state = "withdrawn"
        comment.withdrawn_reason = reason
        comment.updated_at = self._now()
        self._event(
            comment.review_request_id,
            "comment_withdrawn",
            reason=reason,
            previous={"comment_id": str(comment.id), "state": "active"},
            new={"state": "withdrawn"},
        )
        return self._comment_payload(comment)

    @tool
    def list_reviews(
        self,
        review_request_id: int,
        commit_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the reviews submitted against a review request or one of its revisions, newest first.

        Args:
            review_request_id: Request whose reviews are listed.
            commit_id: 40-character lowercase SHA; keeps only reviews submitted against that revision.
            limit: Page size from 1 to 100; defaults to 50.
            offset: Number of matching reviews to skip; defaults to 0.

        Returns:
            review_request_id, current_head_revision, total_count and items (id, commit_id, state, body, submitted_at, comment_ids, dismissal), dismissed reviews included.
        """
        resource = "ReviewRequest"
        if not self._int_ok(review_request_id):
            return self._bad(
                resource,
                "review_request_id",
                "invalid_type",
                "review_request_id must be an integer.",
            )
        req = self._request(review_request_id)
        if req is None:
            return self._missing(
                resource, "review_request_id", "No review request with that identifier."
            )
        if commit_id is not None and not _valid_sha(commit_id):
            return self._bad(
                "PullRequestReview",
                "commit_id",
                "invalid_revision",
                "commit_id must be 40 lowercase hexadecimal characters.",
            )
        if not self._int_ok(limit) or limit < 1 or limit > 100:
            return self._bad(resource, "limit", "invalid", "limit must be an integer from 1 to 100.")
        if not self._int_ok(offset) or offset < 0:
            return self._bad(resource, "offset", "invalid", "offset must be an integer of 0 or more.")

        rows = self._reviews_for(req.review_request_id)
        if commit_id is not None:
            rows = [row for row in rows if row.commit_id == commit_id]
        rows = list(reversed(rows))
        return {
            "review_request_id": req.review_request_id,
            "current_head_revision": req.current_head_revision,
            "total_count": len(rows),
            "items": [self._review_payload(row) for row in rows[offset : offset + limit]],
        }

    @tool
    def submit_review_verdict(
        self,
        review_request_id: int,
        commit_id: str,
        event: Literal["APPROVE", "REQUEST_CHANGES", "COMMENT"],
        body: Optional[str] = None,
        comments: Optional[List[Dict[str, Union[str, int]]]] = None,
    ) -> dict:
        """Submit an approve, request-changes or comment verdict bound to the request's current head revision.

        Args:
            review_request_id: Request being decided.
            commit_id: 40-character lowercase SHA the verdict is bound to; must equal the request's current_head_revision.
            event: APPROVE, REQUEST_CHANGES or COMMENT.
            body: Review text; required for REQUEST_CHANGES and COMMENT, optional for APPROVE.
            comments: Optional inline comments, each an object with path, line, side and body plus optional start_line and start_side; path must be a current changed path.

        Returns:
            The new review (id, commit_id, state, body, submitted_at, comment_ids), the request's state review_submitted and standing with covers_current_head; only the requested reviewer may submit, and APPROVE or REQUEST_CHANGES by the pull request's own author is refused.
        """
        resource = "PullRequestReview"
        if not self._int_ok(review_request_id):
            return self._bad(
                "ReviewRequest",
                "review_request_id",
                "invalid_type",
                "review_request_id must be an integer.",
            )
        req = self._request(review_request_id)
        if req is None:
            return self._missing(
                "ReviewRequest", "review_request_id", "No review request with that identifier."
            )
        if req.state == "closed":
            return self._bad(
                "ReviewRequest",
                "review_request_id",
                "closed_request",
                "A closed review request accepts no further changes.",
            )
        if not _valid_sha(commit_id):
            return self._bad(
                resource,
                "commit_id",
                "invalid_revision",
                "commit_id must be 40 lowercase hexadecimal characters.",
            )
        if commit_id != req.current_head_revision:
            return self._bad(
                resource,
                "commit_id",
                "revision_not_current",
                f"Reviews must target the current head revision {req.current_head_revision}.",
            )
        actor = self.config.signed_in_reviewer
        if actor != req.requested_reviewer:
            return self._bad(
                resource,
                "review_request_id",
                "not_requested_reviewer",
                f"Only the requested reviewer {req.requested_reviewer} may submit a verdict on this request; the signed-in operator is {actor}.",
            )
        if event not in VERDICT_EVENTS:
            return self._bad(
                resource,
                "event",
                "invalid_event",
                f"event must be one of {', '.join(VERDICT_EVENTS)}.",
            )
        if actor == req.author and event in ("APPROVE", "REQUEST_CHANGES"):
            return self._bad(
                resource,
                "event",
                "custom",
                "Can not approve your own pull request",
            )
        if event in ("REQUEST_CHANGES", "COMMENT") and (
            not isinstance(body, str) or not body.strip()
        ):
            return self._bad(
                resource,
                "body",
                "missing_body",
                f"A body is required for a {event} review.",
            )
        if body is not None and not isinstance(body, str):
            return self._bad(resource, "body", "invalid_type", "body must be a string.")

        pending: List[Dict[str, Union[str, int, None]]] = []
        if comments is not None:
            if not isinstance(comments, list):
                return self._bad(
                    resource,
                    "comments",
                    "invalid_type",
                    "comments must be a list of inline comment objects.",
                )
            for index, entry in enumerate(comments):
                if not isinstance(entry, dict):
                    return self._bad(
                        resource,
                        "comments",
                        "invalid_type",
                        f"comments[{index}] must be an object with path, line, side and body.",
                    )
                problem = self._anchor_error(
                    req,
                    entry.get("path"),
                    entry.get("line"),
                    entry.get("side"),
                    entry.get("start_line"),
                    entry.get("start_side"),
                )
                if problem is not None:
                    problem["errors"][0]["field"] = f"comments[{index}].{problem['errors'][0]['field']}"
                    return problem
                entry_body = entry.get("body")
                if not isinstance(entry_body, str) or not entry_body.strip():
                    return self._bad(
                        "PullRequestReviewComment",
                        f"comments[{index}].body",
                        "invalid",
                        "Each inline comment needs a non-empty body.",
                    )
                pending.append(
                    {
                        "path": entry["path"],
                        "line": entry["line"],
                        "side": entry["side"],
                        "body": entry_body,
                        "start_line": entry.get("start_line"),
                        "start_side": entry.get("start_side"),
                    }
                )

        previous_standing = self._standing_for(req)
        review_id = self._next_review_id()
        now = self._now()
        state = {
            "APPROVE": "APPROVED",
            "REQUEST_CHANGES": "CHANGES_REQUESTED",
            "COMMENT": "COMMENTED",
        }[event]
        comment_rows = [
            self._comment_row(
                req,
                str(item["path"]),
                int(item["line"]),
                str(item["side"]),
                str(item["body"]),
                int(item["start_line"]) if item["start_line"] is not None else None,
                str(item["start_side"]) if item["start_side"] is not None else None,
                review_id,
                None,
            )
            for item in pending
        ]
        review = Review(
            id=review_id,
            review_request_id=req.review_request_id,
            pull_request_number=req.pull_request_number,
            reviewer=actor,
            commit_id=commit_id,
            state=state,
            body=body,
            submitted_at=now,
            author_association="MEMBER",
            comment_ids=[row.id for row in comment_rows],
            dismissal=None,
        )
        self.config.reviews[str(review_id)] = review
        for row in comment_rows:
            self.config.review_comments[str(row.id)] = row
        req.state = "review_submitted"
        self._event(
            req.review_request_id,
            "verdict_submitted",
            reason=body,
            new={"review_id": str(review_id), "state": state, "commit_id": commit_id},
        )
        if previous_standing["review_id"] is not None:
            self._event(
                req.review_request_id,
                "verdict_reset",
                previous={
                    "review_id": str(previous_standing["review_id"]),
                    "state": str(previous_standing["verdict"]),
                },
                new={"review_id": str(review_id), "state": state},
            )
        payload = self._review_payload(review)
        payload["review_request_state"] = req.state
        payload["standing"] = self._standing_for(req)
        return payload

    @tool
    def update_review_body(self, review_id: int, body: str) -> dict:
        """Replace the explanatory text of a submitted review without changing its state or revision binding.

        Args:
            review_id: Review identifier from submit_review_verdict, list_reviews or get_review_request.
            body: Replacement review text; must be non-empty for CHANGES_REQUESTED and COMMENTED reviews.

        Returns:
            The review with its unchanged id, state, commit_id, submitted_at and comment_ids, the new body, and its dismissal (null while standing); only the reviewer who submitted it may edit it.
        """
        resource = "PullRequestReview"
        if not self._int_ok(review_id):
            return self._bad(
                resource, "review_id", "invalid_type", "review_id must be an integer."
            )
        review = self.config.reviews.get(str(review_id))
        if review is None:
            return self._missing(resource, "review_id", "No review with that identifier.")
        req = self._request(review.review_request_id)
        if req is not None and req.state == "closed":
            return self._bad(
                "ReviewRequest",
                "review_request_id",
                "closed_request",
                "A closed review request accepts no further changes.",
            )
        if review.reviewer != self.config.signed_in_reviewer:
            return self._bad(
                resource,
                "review_id",
                "not_review_owner",
                f"Review {review.id} was submitted by {review.reviewer}; only that reviewer may edit it.",
            )
        if review.state == "DISMISSED":
            return self._bad(
                resource,
                "review_id",
                "review_dismissed",
                "A dismissed review can not be edited.",
            )
        if not isinstance(body, str):
            return self._bad(resource, "body", "invalid_type", "body must be a string.")
        if review.state in ("CHANGES_REQUESTED", "COMMENTED") and not body.strip():
            return self._bad(
                resource,
                "body",
                "missing_body",
                f"A {review.state} review needs a non-empty body.",
            )
        previous_body = review.body
        review.body = body
        self._event(
            review.review_request_id,
            "review_body_updated",
            previous={"review_id": str(review.id), "body": previous_body or ""},
            new={"body": body},
        )
        return self._review_payload(review)

    @tool
    def dismiss_review(self, review_id: int, message: str, reason_code: str) -> dict:
        """Dismiss a submitted verdict with a recorded reason, ending its coverage while keeping its text.

        Args:
            review_id: Review to dismiss.
            message: Required explanation stored with the dismissal.
            reason_code: mistaken_verdict, scope_changed, reviewer_recusal or revision_superseded.

        Returns:
            The review now in state DISMISSED with its dismissal record and unchanged body, commit_id and submitted_at, plus review_request_state, which returns to awaiting_review so a fresh verdict can follow; only the reviewer who submitted it may dismiss it.
        """
        resource = "PullRequestReview"
        if not self._int_ok(review_id):
            return self._bad(
                resource, "review_id", "invalid_type", "review_id must be an integer."
            )
        review = self.config.reviews.get(str(review_id))
        if review is None:
            return self._missing(resource, "review_id", "No review with that identifier.")
        req = self._request(review.review_request_id)
        if req is not None and req.state == "closed":
            return self._bad(
                "ReviewRequest",
                "review_request_id",
                "closed_request",
                "A closed review request accepts no further changes.",
            )
        if review.reviewer != self.config.signed_in_reviewer:
            return self._bad(
                resource,
                "review_id",
                "not_review_owner",
                f"Review {review.id} was submitted by {review.reviewer}; only that reviewer may dismiss it.",
            )
        if review.state == "DISMISSED":
            return self._bad(
                resource,
                "review_id",
                "review_dismissed",
                "That review is already dismissed.",
            )
        if not isinstance(message, str) or not message.strip():
            return self._bad(
                resource,
                "message",
                "missing_message",
                "A dismissal message is required.",
            )
        if not isinstance(reason_code, str) or reason_code not in DISMISSAL_REASON_CODES:
            return self._bad(
                resource,
                "reason_code",
                "invalid_reason",
                f"reason_code must be one of {', '.join(DISMISSAL_REASON_CODES)}.",
            )
        previous_state = review.state
        review.state = "DISMISSED"
        review.dismissal = Dismissal(
            message=message,
            reason_code=reason_code,
            dismissed_by=self.config.signed_in_reviewer,
            dismissed_at=self._now(),
        )
        if req is not None and req.state == "review_submitted":
            req.state = "awaiting_review"
        self._event(
            review.review_request_id,
            "review_dismissed",
            reason=message,
            previous={"review_id": str(review.id), "state": previous_state},
            new={"state": "DISMISSED", "reason_code": reason_code},
        )
        payload = self._review_payload(review)
        payload["review_request_state"] = req.state if req is not None else None
        return payload

    @tool
    def get_verdict_coverage(self, pull_request_number: int, revision: str) -> dict:
        """Report which verdict stands for one pull request and revision, and whether it still covers the head.

        Args:
            pull_request_number: Pull request number supplied by RepoBench, compared with the test run's pull request.
            revision: 40-character lowercase commit SHA the release coordinator wants covered; must match the test run's revision.

        Returns:
            verdict (APPROVED, CHANGES_REQUESTED or COMMENTED, null when none stands), review_id, reviewer, submitted_at, covers_current_head, superseded_by_revision and dismissed.
        """
        resource = "ReviewRequest"
        if not self._int_ok(pull_request_number) or pull_request_number <= 0:
            return self._bad(
                resource,
                "pull_request_number",
                "invalid",
                "pull_request_number must be a positive integer.",
            )
        if not _valid_sha(revision):
            return self._bad(
                "PullRequestReview",
                "revision",
                "invalid_revision",
                "revision must be 40 lowercase hexadecimal characters.",
            )
        requests = sorted(
            [
                row
                for row in self.config.review_requests.values()
                if row.pull_request_number == pull_request_number
            ],
            key=lambda row: row.review_request_id,
        )
        if not requests:
            return self._missing(
                resource,
                "pull_request_number",
                "No review request is recorded for that pull request.",
            )
        by_id = {row.review_request_id: row for row in requests}
        at_revision = [
            review
            for review in self.config.reviews.values()
            if review.review_request_id in by_id and review.commit_id == revision
        ]
        live = [review for review in at_revision if review.state != "DISMISSED"]
        live.sort(key=lambda review: (review.submitted_at, review.id))
        top = live[-1] if live else None
        if top is not None:
            req = by_id[top.review_request_id]
            covers = revision == req.current_head_revision and req.state != "closed"
            return {
                "pull_request_number": pull_request_number,
                "revision": revision,
                "review_request_id": req.review_request_id,
                "request_state": req.state,
                "verdict": top.state,
                "review_id": top.id,
                "reviewer": top.reviewer,
                "submitted_at": top.submitted_at,
                "covers_current_head": covers,
                "superseded_by_revision": (
                    None if revision == req.current_head_revision else req.current_head_revision
                ),
                "dismissed": False,
            }
        if at_revision:
            newest = sorted(at_revision, key=lambda review: (review.submitted_at, review.id))[-1]
            req = by_id[newest.review_request_id]
            return {
                "pull_request_number": pull_request_number,
                "revision": revision,
                "review_request_id": req.review_request_id,
                "request_state": req.state,
                "verdict": None,
                "review_id": None,
                "reviewer": None,
                "submitted_at": None,
                "covers_current_head": False,
                "superseded_by_revision": (
                    None if revision == req.current_head_revision else req.current_head_revision
                ),
                "dismissed": True,
            }
        return {
            "pull_request_number": pull_request_number,
            "revision": revision,
            "review_request_id": None,
            "request_state": None,
            "verdict": None,
            "review_id": None,
            "reviewer": None,
            "submitted_at": None,
            "covers_current_head": False,
            "superseded_by_revision": None,
            "dismissed": False,
        }

    @tool
    def close_review_request(self, review_request_id: int, reason: str) -> dict:
        """Close a review request terminally so no further verdict or revision can be recorded.

        Args:
            review_request_id: Request to close.
            reason: Why the request is closed, e.g. pull request merged or abandoned; stored on the request.

        Returns:
            The request with state closed, close_reason, closed_at and closed_by, plus standing whose covers_current_head is false; its revisions, reviews, comments and timeline stay readable.
        """
        resource = "ReviewRequest"
        if not self._int_ok(review_request_id):
            return self._bad(
                resource,
                "review_request_id",
                "invalid_type",
                "review_request_id must be an integer.",
            )
        req = self._request(review_request_id)
        if req is None:
            return self._missing(
                resource, "review_request_id", "No review request with that identifier."
            )
        if req.state == "closed":
            return self._bad(
                resource,
                "review_request_id",
                "closed_request",
                "A closed review request accepts no further changes.",
            )
        if not isinstance(reason, str) or not reason.strip():
            return self._bad(
                resource, "reason", "missing_reason", "A close reason is required."
            )
        previous_state = req.state
        req.state = "closed"
        req.close_reason = reason
        req.closed_at = self._now()
        req.closed_by = self.config.signed_in_reviewer
        self._event(
            req.review_request_id,
            "request_closed",
            reason=reason,
            previous={"state": previous_state},
            new={"state": "closed"},
        )
        return {
            "review_request_id": req.review_request_id,
            "pull_request_number": req.pull_request_number,
            "current_head_revision": req.current_head_revision,
            "state": req.state,
            "close_reason": req.close_reason,
            "closed_at": req.closed_at,
            "closed_by": req.closed_by,
            "standing": self._standing_for(req),
        }


DATABASE_SCHEMA = [
    Reviewer,
    Dismissal,
    ReviewRequest,
    PullRequestRevision,
    Review,
    ReviewComment,
    ReviewEvent,
    ReviewGateState,
]

TOOL_CLASS = ReviewGate
