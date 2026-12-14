"""DocsLibrary: the documentation curator's versioned library-docs console for trellis-client."""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PRODUCT = "trellis-client"
OWNER = "Arborline Software"
RELEASE_LINE = "2.4"
CURATOR = "curator@arborline.example"

VERSION_STATES = ["published", "deprecated", "withdrawn"]
LIBRARY_VERSIONS = ["2.2.0", "2.3.0", "2.3.1", "2.4.0-rc.1", "2.4.0"]
REASON_CODES = [
    "replaced-api",
    "renamed-parameter",
    "semantics-change",
    "removed-in-major",
    "documentation-correction",
]
READ_PURPOSES = ["change-preparation", "review", "release-verification"]
EVENT_TYPES = [
    "draft_created",
    "draft_updated",
    "draft_discarded",
    "version_published",
    "marker_set",
    "marker_cleared",
    "version_deprecated",
    "version_withdrawn",
    "read_recorded",
    "read_invalidated",
]

TOPIC_CATALOG: List[Dict[str, object]] = [
    {"topic_key": "overview", "title": "Overview", "required_at_publication": True},
    {"topic_key": "installation", "title": "Installation", "required_at_publication": False},
    {"topic_key": "date-ranges", "title": "Date ranges", "required_at_publication": True},
    {"topic_key": "roster-export", "title": "Roster export", "required_at_publication": True},
    {"topic_key": "errors", "title": "Errors", "required_at_publication": False},
    {"topic_key": "upgrade-notes", "title": "Upgrade notes", "required_at_publication": True},
    {"topic_key": "deprecations", "title": "Deprecations", "required_at_publication": True},
]
TOPIC_KEYS = [str(t["topic_key"]) for t in TOPIC_CATALOG]
TOPIC_TITLES = {str(t["topic_key"]): str(t["title"]) for t in TOPIC_CATALOG}
REQUIRED_TOPICS = [str(t["topic_key"]) for t in TOPIC_CATALOG if t["required_at_publication"]]

SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)(?:\.(0|[1-9]\d*))?(?:\.(0|[1-9]\d*))?"
    r"(?:-((?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*))?$"
)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# --------------------------------------------------------------------------- models


class DocumentationTopic(BaseModel):
    topic_key: str = Field(description="One catalog topic key.")
    title: str = Field(description="Display title.")
    body: str = Field(default="", description="Frozen topic body.")
    digest: str = Field(default="", description="sha256:<hex> of body.")


class DocumentationTopicIndexEntry(BaseModel):
    topic_key: str = Field(description="One catalog topic key.")
    title: str = Field(description="Display title.")
    digest: str = Field(description="sha256:<hex> of the frozen body.")


class ChangeNotes(BaseModel):
    summary: str = Field(default="", description="One-line summary of the change.")
    bullets: List[str] = Field(default_factory=list, description="Bullet strings.")


class DeprecationMarker(BaseModel):
    marker_id: str = Field(description="Opaque marker id.")
    declared_in_version: str = Field(description="Version label declaring the marker.")
    topic_key: str = Field(description="Catalog topic key the element belongs to.")
    element: str = Field(description="Deprecated documented element.")
    message: str = Field(description="Non-empty deprecation message.")
    replacement: Optional[str] = Field(default=None, description="Suggested replacement element.")
    removal_target_version: str = Field(description="SemVer label when the element is removed.")
    reason_code: str = Field(description="Closed reason code.")
    state: str = Field(default="active", description="active | cleared.")
    effective_at: str = Field(description="ISO 8601 date the deprecation takes effect.")
    set_at: str = Field(description="Server-clock instant the marker was recorded.")
    cleared_at: Optional[str] = Field(default=None, description="Server-clock instant of clearing.")
    cleared_reason: Optional[str] = Field(default=None, description="Why the marker was cleared.")


class VersionDeprecation(BaseModel):
    reason: str = Field(description="Why the version is deprecated.")
    effective_at: str = Field(description="ISO 8601 date the deprecation takes effect.")
    deprecated_at: str = Field(description="Server-clock instant of the deprecation.")


class VersionWithdrawal(BaseModel):
    reason: str = Field(description="Why the version was withdrawn.")
    withdrawn_at: str = Field(description="Server-clock instant of withdrawal.")
    withdrawn_by: str = Field(description="Signed-in curator identity.")


class DocumentationVersion(BaseModel):
    version_label: str = Field(description="Citation label such as 2.4.")
    product: str = Field(default=PRODUCT, description="Always trellis-client.")
    documents_library_version: str = Field(description="Documented trellis-client release.")
    state: str = Field(default="published", description="published | deprecated | withdrawn.")
    is_current_for_line: bool = Field(default=False, description="Current for the release line.")
    published_at: str = Field(description="Server-clock instant of publication.")
    published_by: str = Field(description="Signed-in curator identity.")
    change_notes: ChangeNotes = Field(default_factory=ChangeNotes, description="Frozen change notes.")
    topics: List[DocumentationTopic] = Field(default_factory=list, description="Ordered topics.")
    content_digest: str = Field(default="", description="sha256:<hex> over ordered topics.")
    citation_token: str = Field(default="", description="Opaque citation token.")
    supersedes: Optional[str] = Field(default=None, description="Label this version replaced.")
    superseded_by: Optional[str] = Field(default=None, description="Label that replaced this one.")
    deprecation: Optional[VersionDeprecation] = Field(default=None, description="Deprecation facts.")
    withdrawal: Optional[VersionWithdrawal] = Field(default=None, description="Withdrawal facts.")


class PendingMarker(BaseModel):
    topic_key: str = Field(description="Catalog topic key.")
    element: str = Field(description="Documented element to deprecate.")
    message: str = Field(description="Non-empty deprecation message.")
    replacement: Optional[str] = Field(default=None, description="Suggested replacement element.")
    removal_target_version: str = Field(description="SemVer label when removed.")
    reason_code: str = Field(description="Closed reason code.")
    effective_at: Optional[str] = Field(default=None, description="ISO 8601 date; defaults to today.")


class DocumentationDraft(BaseModel):
    draft_id: str = Field(description="Opaque draft identifier.")
    product: str = Field(default=PRODUCT, description="Always trellis-client.")
    proposed_version_label: str = Field(description="Label the draft would publish.")
    documents_library_version: str = Field(description="Catalog release the draft documents.")
    based_on_version: Optional[str] = Field(default=None, description="Label copied as a start.")
    change_notes: ChangeNotes = Field(default_factory=ChangeNotes, description="Working change notes.")
    topics: List[DocumentationTopic] = Field(default_factory=list, description="Working topics.")
    pending_deprecation_markers: List[PendingMarker] = Field(
        default_factory=list, description="Markers attached at publication."
    )
    created_at: str = Field(description="Server-clock instant the draft was created.")
    updated_at: str = Field(description="Server-clock instant of the latest update.")


class DocumentationRead(BaseModel):
    read_id: str = Field(description="Opaque receipt id.")
    product: str = Field(default=PRODUCT, description="Always trellis-client.")
    version_label: str = Field(description="Exact label read at the time of the read.")
    topic_keys: List[str] = Field(default_factory=list, description="Topics actually read.")
    purpose: str = Field(description="Closed read purpose.")
    issue_reference: str = Field(description="Caller-supplied upstream case reference.")
    citation_token: str = Field(description="Version token captured at read time.")
    content_digest: str = Field(description="Version digest captured at read time.")
    read_at: str = Field(description="Server-clock instant of the read.")
    reader: str = Field(description="Signed-in reader identity.")
    is_stale: bool = Field(default=False, description="Version superseded or withdrawn after the read.")
    stale_reason: Optional[str] = Field(default=None, description="superseded_by: <label> | version_withdrawn.")


class DocumentationEvent(BaseModel):
    event_id: int = Field(description="Increasing sequence number.")
    event_type: str = Field(description="One recorded event type.")
    subject: str = Field(description="Version label or draft id the event concerns.")
    actor: str = Field(description="Signed-in curator identity.")
    at: str = Field(description="Server-clock instant of the event.")
    reason: Optional[str] = Field(default=None, description="Caller-supplied or derived reason.")
    previous: Optional[Dict[str, str]] = Field(default=None, description="Previous values changed.")
    current: Optional[Dict[str, str]] = Field(default=None, description="New values.")


class LibraryProduct(BaseModel):
    name: str = Field(default=PRODUCT, description="Always trellis-client.")
    owner: str = Field(default=OWNER, description="Always Arborline Software.")
    documents_release_line: str = Field(default=RELEASE_LINE, description="Release line these docs cover.")
    latest_published_at: Optional[str] = Field(default=None, description="Newest publication instant.")


class DocsLibraryState(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current instant.")
    roster_timezone: str = Field(default="America/Detroit", description="Roster timezone used for calendar dates.")
    product: LibraryProduct = Field(default_factory=LibraryProduct, description="The documented library.")
    versions: Dict[str, DocumentationVersion] = Field(default_factory=dict, description="Published versions.")
    drafts: Dict[str, DocumentationDraft] = Field(default_factory=dict, description="Open drafts.")
    markers: Dict[str, DeprecationMarker] = Field(default_factory=dict, description="Deprecation markers.")
    reads: Dict[str, DocumentationRead] = Field(default_factory=dict, description="Read receipts.")
    events: List[DocumentationEvent] = Field(default_factory=list, description="Append-only audit trail.")
    draft_seq: int = Field(default=0, description="Draft id counter.")
    marker_seq: int = Field(default=0, description="Marker id counter.")
    read_seq: int = Field(default=0, description="Read id counter.")
    event_seq: int = Field(default=0, description="Event id counter.")


# --------------------------------------------------------------------------- fixtures

BODY_OVERVIEW_24 = (
    "trellis-client 2.4.0 is the Arborline Software client library for the Trellis volunteer "
    "shift-scheduling application. It wraps the shift and roster endpoints of Trellis."
)
BODY_INSTALL_24 = "Install with `npm install trellis-client@2.4.0` and import `createClient`."
BODY_DATERANGES_24 = (
    "`from` and `to` are ISO 8601 calendar dates in the form YYYY-MM-DD. Both endpoints are "
    "inclusive: a shift that starts on `from` or on `to` is inside the range. \"Month end\" means "
    "the last calendar day of the named month (28, 29, 30 or 31 per the Gregorian calendar). A "
    "`to` before `from` is rejected with RangeError. Dates are interpreted in the roster's "
    "configured timezone (default America/Detroit)."
)
BODY_ROSTER_24 = (
    "exportShifts({from, to, format: \"csv\"}) returns the shifts whose start falls inside the "
    "inclusive range. The CSV header row is always emitted. An empty CSV body is correct only "
    "when no shift starts within the inclusive range. A shift starting on the last day of the "
    "month is included. The older exportRoster({month}) helper is deprecated."
)
BODY_ERRORS_24 = "Invalid ranges raise RangeError; transport failures raise TrellisRequestError."
BODY_UPGRADE_24 = (
    "Replace exportRoster({month}) with exportShifts({from, to}) and pass explicit ISO 8601 "
    "calendar dates; both endpoints are inclusive."
)
BODY_DEPRECATIONS_24 = (
    "exportRoster({month}) is deprecated and will be removed in 3.0.0; use "
    "exportShifts({from, to}) with inclusive ISO 8601 calendar dates instead."
)

BODY_OVERVIEW_23 = (
    "trellis-client 2.3.0 is the Arborline Software client library for the Trellis volunteer "
    "shift-scheduling application."
)
BODY_DATERANGES_23 = (
    "The roster export takes `month` as a 1-12 integer naming the calendar month to export."
)
BODY_ROSTER_23 = (
    "exportRoster({month}) returns the shifts of one calendar month as CSV. Pass `month` as a "
    "1-12 integer."
)
BODY_UPGRADE_23 = "Upgrade from 2.2.0: pass month as an integer 1-12."

BODY_OVERVIEW_22 = "trellis-client 2.2.0 is an early Arborline Software client library release."
BODY_DATERANGES_22 = "Roster export ranges were not documented in 2.2."
BODY_ROSTER_22 = "exportRoster({month}) exports one calendar month as CSV."
BODY_UPGRADE_22 = "Initial documented release line."


def _topics(spec: List[tuple]) -> List[DocumentationTopic]:
    out: List[DocumentationTopic] = []
    for key, title, body in spec:
        out.append(DocumentationTopic(topic_key=key, title=title, body=body, digest=_digest(body)))
    return out


def _digest(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).digest().hex()


def _content_digest(topics: List[DocumentationTopic]) -> str:
    h = hashlib.sha256()
    for t in topics:
        h.update((t.topic_key + "\x1f" + t.digest + "\x1e").encode("utf-8"))
    return "sha256:" + h.digest().hex()


def _token(label: str, digest: str) -> str:
    return "tlcdoc:" + PRODUCT + "@" + label + "#" + digest


def _seed_version(
    label: str,
    library_version: str,
    state: str,
    published_at: str,
    topics: List[DocumentationTopic],
    summary: str,
    bullets: List[str],
    supersedes: Optional[str],
    superseded_by: Optional[str],
    is_current: bool,
    deprecation: Optional[VersionDeprecation] = None,
) -> DocumentationVersion:
    digest = _content_digest(topics)
    return DocumentationVersion(
        version_label=label,
        documents_library_version=library_version,
        state=state,
        is_current_for_line=is_current,
        published_at=published_at,
        published_by=CURATOR,
        change_notes=ChangeNotes(summary=summary, bullets=bullets),
        topics=topics,
        content_digest=digest,
        citation_token=_token(label, digest),
        supersedes=supersedes,
        superseded_by=superseded_by,
        deprecation=deprecation,
    )


def _opening_state() -> DocsLibraryState:
    v22 = _seed_version(
        "2.2",
        "2.2.0",
        "deprecated",
        "2026-05-11T13:05:00+00:00",
        _topics([
            ("overview", "Overview", BODY_OVERVIEW_22),
            ("date-ranges", "Date ranges", BODY_DATERANGES_22),
            ("roster-export", "Roster export", BODY_ROSTER_22),
            ("upgrade-notes", "Upgrade notes", BODY_UPGRADE_22),
            ("deprecations", "Deprecations", "No deprecated elements in 2.2."),
        ]),
        "First documented trellis-client release line.",
        ["Documents trellis-client 2.2.0."],
        None,
        "2.3",
        False,
        VersionDeprecation(
            reason="Replaced by 2.3 documentation.",
            effective_at="2026-06-08",
            deprecated_at="2026-06-08T14:20:00+00:00",
        ),
    )
    v23 = _seed_version(
        "2.3",
        "2.3.0",
        "published",
        "2026-06-08T14:20:00+00:00",
        _topics([
            ("overview", "Overview", BODY_OVERVIEW_23),
            ("date-ranges", "Date ranges", BODY_DATERANGES_23),
            ("roster-export", "Roster export", BODY_ROSTER_23),
            ("upgrade-notes", "Upgrade notes", BODY_UPGRADE_23),
            ("deprecations", "Deprecations", "No deprecated elements in 2.3."),
        ]),
        "Month-based roster export helper.",
        ["exportRoster({month}) documented with a 1-12 integer month."],
        "2.2",
        "2.4",
        False,
    )
    v24 = _seed_version(
        "2.4",
        "2.4.0",
        "published",
        "2026-07-06T15:22:41+00:00",
        _topics([
            ("overview", "Overview", BODY_OVERVIEW_24),
            ("installation", "Installation", BODY_INSTALL_24),
            ("date-ranges", "Date ranges", BODY_DATERANGES_24),
            ("roster-export", "Roster export", BODY_ROSTER_24),
            ("errors", "Errors", BODY_ERRORS_24),
            ("upgrade-notes", "Upgrade notes", BODY_UPGRADE_24),
            ("deprecations", "Deprecations", BODY_DEPRECATIONS_24),
        ]),
        "Date-range API for roster export; month-end inclusive.",
        ["exportShifts({from, to}) replaces exportRoster({month})"],
        "2.3",
        None,
        True,
    )
    marker = DeprecationMarker(
        marker_id="dmk-0001",
        declared_in_version="2.4",
        topic_key="roster-export",
        element="exportRoster({month})",
        message="Use exportShifts({from, to}); exportRoster is removed in 3.0.0.",
        replacement="exportShifts({from, to})",
        removal_target_version="3.0.0",
        reason_code="replaced-api",
        state="active",
        effective_at="2026-07-06",
        set_at="2026-07-06T15:22:41+00:00",
    )
    old_marker = DeprecationMarker(
        marker_id="dmk-0002",
        declared_in_version="2.2",
        topic_key="roster-export",
        element="exportRoster({month})",
        message="exportRoster gains a month range in 2.3.",
        replacement=None,
        removal_target_version="2.3.0",
        reason_code="semantics-change",
        state="cleared",
        effective_at="2026-06-08",
        set_at="2026-05-11T13:05:00+00:00",
        cleared_at="2026-06-08T14:20:00+00:00",
        cleared_reason="Semantics settled in 2.3.",
    )
    return DocsLibraryState(
        product=LibraryProduct(latest_published_at="2026-07-06T15:22:41+00:00"),
        versions={"2.2": v22, "2.3": v23, "2.4": v24},
        markers={"dmk-0001": marker, "dmk-0002": old_marker},
        marker_seq=2,
        events=[
            DocumentationEvent(
                event_id=1,
                event_type="version_published",
                subject="2.2",
                actor=CURATOR,
                at="2026-05-11T13:05:00+00:00",
                reason=None,
                previous=None,
                current={"state": "published"},
            ),
            DocumentationEvent(
                event_id=2,
                event_type="version_published",
                subject="2.3",
                actor=CURATOR,
                at="2026-06-08T14:20:00+00:00",
                reason=None,
                previous=None,
                current={"state": "published"},
            ),
            DocumentationEvent(
                event_id=3,
                event_type="version_published",
                subject="2.4",
                actor=CURATOR,
                at="2026-07-06T15:22:41+00:00",
                reason=None,
                previous=None,
                current={"state": "published"},
            ),
        ],
        event_seq=3,
    )


AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/product/latest_published_at",
        "/versions",
        "/markers",
        "/events",
    ],
    "advance": ["/current_time"],
    "protected": [
        "/versions/*/version_label",
        "/versions/*/published_at",
        "/versions/*/topics",
        "/versions/*/change_notes",
        "/versions/*/content_digest",
        "/versions/*/citation_token",
        "/reads",
        "/drafts",
    ],
    "collections": {
        "/versions": {"key": "version_label"},
        "/markers": {
            "key": "marker_id",
            "counter": "/marker_seq",
            "counter_prefix": "dmk-",
            "counter_offset": 0,
        },
        "/drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "draft-",
            "counter_offset": 0,
        },
        "/reads": {
            "key": "read_id",
            "counter": "/read_seq",
            "counter_prefix": "read-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the WorldAuthor must not break."""
    before_versions = before.get("versions") or {}
    after_versions = after.get("versions") or {}
    for label, old in before_versions.items():
        if label not in after_versions:
            raise ValueError(
                "versions/%s: published versions are never deleted; keep the record and withdraw it" % label
            )
        new = after_versions[label]
        for field in ("version_label", "documents_library_version", "published_at", "content_digest", "citation_token"):
            if old.get(field) != new.get(field):
                raise ValueError(
                    "versions/%s/%s: immutable after publication; was %r, would become %r. Publish a new greater label instead."
                    % (label, field, old.get(field), new.get(field))
                )
        if old.get("topics") != new.get("topics"):
            raise ValueError(
                "versions/%s/topics: topic bodies are frozen at publication; publish a new greater label instead" % label
            )
        if old.get("change_notes") != new.get("change_notes"):
            raise ValueError(
                "versions/%s/change_notes: change notes are frozen at publication; publish a new greater label instead"
                % label
            )
        if old.get("state") != new.get("state"):
            allowed = {("published", "deprecated"), ("published", "withdrawn"), ("deprecated", "withdrawn")}
            if (old.get("state"), new.get("state")) not in allowed:
                raise ValueError(
                    "versions/%s/state: only published->deprecated, published->withdrawn or deprecated->withdrawn are legal; got %r -> %r"
                    % (label, old.get("state"), new.get("state"))
                )
    current = [lbl for lbl, v in after_versions.items() if v.get("is_current_for_line")]
    if len(current) > 1:
        raise ValueError(
            "versions: at most one version may be is_current_for_line; found %s" % ", ".join(sorted(current))
        )
    for label, version in after_versions.items():
        if version.get("state") not in VERSION_STATES:
            raise ValueError(
                "versions/%s/state: %r is not one of %s" % (label, version.get("state"), ", ".join(VERSION_STATES))
            )
        if version.get("documents_library_version") not in LIBRARY_VERSIONS:
            raise ValueError(
                "versions/%s/documents_library_version: %r is not one of %s"
                % (label, version.get("documents_library_version"), ", ".join(LIBRARY_VERSIONS))
            )
        topic_keys = [t.get("topic_key") for t in version.get("topics") or []]
        for key in topic_keys:
            if key not in TOPIC_KEYS:
                raise ValueError(
                    "versions/%s/topics: %r is not a catalog topic key; accepted keys are %s"
                    % (label, key, ", ".join(TOPIC_KEYS))
                )
    after_markers = after.get("markers") or {}
    for marker_id, marker in after_markers.items():
        declared = marker.get("declared_in_version")
        if declared not in after_versions:
            raise ValueError(
                "markers/%s/declared_in_version: %r names no version; accepted labels are %s"
                % (marker_id, declared, ", ".join(sorted(after_versions)))
            )
        if marker.get("topic_key") not in TOPIC_KEYS:
            raise ValueError(
                "markers/%s/topic_key: %r is not a catalog topic key; accepted keys are %s"
                % (marker_id, marker.get("topic_key"), ", ".join(TOPIC_KEYS))
            )
        if marker.get("reason_code") not in REASON_CODES:
            raise ValueError(
                "markers/%s/reason_code: %r is not one of %s"
                % (marker_id, marker.get("reason_code"), ", ".join(REASON_CODES))
            )
    for read_id, read in (after.get("reads") or {}).items():
        if read.get("version_label") not in after_versions:
            raise ValueError(
                "reads/%s/version_label: %r names no version; receipts bind an existing published label"
                % (read_id, read.get("version_label"))
            )
        if read.get("purpose") not in READ_PURPOSES:
            raise ValueError(
                "reads/%s/purpose: %r is not one of %s" % (read_id, read.get("purpose"), ", ".join(READ_PURPOSES))
            )
    for draft_id, draft in (after.get("drafts") or {}).items():
        if draft.get("proposed_version_label") in after_versions:
            raise ValueError(
                "drafts/%s/proposed_version_label: %r is already published; choose a greater label"
                % (draft_id, draft.get("proposed_version_label"))
            )
        if draft.get("documents_library_version") not in LIBRARY_VERSIONS:
            raise ValueError(
                "drafts/%s/documents_library_version: %r is not one of %s"
                % (draft_id, draft.get("documents_library_version"), ", ".join(LIBRARY_VERSIONS))
            )


class Refusal(Exception):
    """A controlled business refusal carrying the sketch's error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _semver_key(label: object):
    if not isinstance(label, str):
        return None
    m = SEMVER_RE.match(label)
    if not m:
        return None
    major = int(m.group(1))
    minor = int(m.group(2) or 0)
    patch = int(m.group(3) or 0)
    pre = m.group(4)
    if pre is None:
        return (major, minor, patch, 1, ())
    parts = []
    for piece in pre.split("."):
        if piece.isdigit():
            parts.append((0, int(piece), ""))
        else:
            parts.append((1, 0, piece))
    return (major, minor, patch, 0, tuple(parts))


def _calendar_date(value: object) -> Optional[date]:
    if not isinstance(value, str) or not DATE_RE.match(value):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


class DocsLibrary:
    """Versioned documentation console for the trellis-client library."""

    def __init__(self, config: dict) -> None:
        base = _opening_state().model_dump()
        if config:
            base.update(config)
        self.config = DocsLibraryState(**base)

    # ------------------------------------------------------------------ helpers

    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> str:
        raw = self.config.current_time
        try:
            instant = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return raw[:10]
        try:
            return instant.astimezone(ZoneInfo(self.config.roster_timezone)).date().isoformat()
        except Exception:
            return instant.date().isoformat()

    def _text(self, value: object, field: str) -> str:
        if not isinstance(value, str):
            raise Refusal("invalid_argument", "%s must be a string." % field, field)
        return value

    def _non_empty(self, value: object, field: str) -> str:
        text = self._text(value, field)
        if text == "":
            raise Refusal("invalid_argument", "%s must be a non-empty string." % field, field)
        return text

    def _as_int(self, value: object, field: str, default: int) -> int:
        if value is None:
            return default
        if isinstance(value, bool) or not isinstance(value, int):
            raise Refusal("invalid_argument", "%s must be an integer." % field, field)
        return value

    def _as_bool(self, value: object, field: str, default: Optional[bool]) -> Optional[bool]:
        if value is None:
            return default
        if not isinstance(value, bool):
            raise Refusal("invalid_argument", "%s must be a boolean." % field, field)
        return value

    def _paginate(self, rows: List[dict], page: object, page_size: object):
        page_no = self._as_int(page, "page", 1)
        size = self._as_int(page_size, "page_size", 20)
        if page_no < 1:
            raise Refusal("invalid_page", "page must be 1 or greater.", "page")
        if size < 1 or size > 100:
            raise Refusal("invalid_page_size", "page_size must be between 1 and 100.", "page_size")
        total = len(rows)
        start = (page_no - 1) * size
        return rows[start:start + size], page_no, size, total

    def _current_label(self) -> Optional[str]:
        for label, version in self.config.versions.items():
            if version.is_current_for_line:
                return label
        return None

    def _greatest_label(self) -> Optional[str]:
        best: Optional[str] = None
        best_key = None
        for label in self.config.versions:
            key = _semver_key(label)
            if key is None:
                continue
            if best_key is None or key > best_key:
                best, best_key = label, key
        return best

    def _effective_state(self, version: DocumentationVersion) -> str:
        if version.state == "deprecated" and version.deprecation is not None:
            if version.deprecation.effective_at > self._today():
                return "published"
        return version.state

    def _version(self, label: object) -> DocumentationVersion:
        text = self._text(label, "version_label")
        version = self.config.versions.get(text)
        if version is None:
            raise Refusal(
                "version_not_found",
                "No documentation version '%s' exists for %s." % (text, PRODUCT),
                "version_label",
            )
        return version

    def _version_markers(self, label: str) -> List[DeprecationMarker]:
        rows = [m for m in self.config.markers.values() if m.declared_in_version == label]
        rows.sort(key=lambda m: m.marker_id)
        return rows

    def _markers_in_effect(self, label: str) -> List[DeprecationMarker]:
        today = self._today()
        return [m for m in self._version_markers(label) if m.state == "active" and m.effective_at <= today]

    def _marker_dict(self, marker: DeprecationMarker) -> dict:
        return {
            "marker_id": marker.marker_id,
            "declared_in_version": marker.declared_in_version,
            "topic_key": marker.topic_key,
            "element": marker.element,
            "message": marker.message,
            "replacement": marker.replacement,
            "removal_target_version": marker.removal_target_version,
            "reason_code": marker.reason_code,
            "state": marker.state,
            "effective_at": marker.effective_at,
            "set_at": marker.set_at,
            "cleared_at": marker.cleared_at,
            "cleared_reason": marker.cleared_reason,
        }

    def _version_summary(self, version: DocumentationVersion) -> dict:
        return {
            "version_label": version.version_label,
            "documents_library_version": version.documents_library_version,
            "state": self._effective_state(version),
            "is_current_for_line": version.is_current_for_line,
            "published_at": version.published_at,
            "supersedes": version.supersedes,
            "superseded_by": version.superseded_by,
            "active_deprecation_count": len(self._markers_in_effect(version.version_label)),
            "content_digest": version.content_digest,
        }

    def _version_full(self, version: DocumentationVersion) -> dict:
        deprecation = None
        if version.deprecation is not None:
            deprecation = {
                "reason": version.deprecation.reason,
                "effective_at": version.deprecation.effective_at,
                "deprecated_at": version.deprecation.deprecated_at,
            }
        withdrawal = None
        if version.withdrawal is not None:
            withdrawal = {
                "reason": version.withdrawal.reason,
                "withdrawn_at": version.withdrawal.withdrawn_at,
                "withdrawn_by": version.withdrawal.withdrawn_by,
            }
        return {
            "product": version.product,
            "version_label": version.version_label,
            "documents_library_version": version.documents_library_version,
            "state": self._effective_state(version),
            "is_current_for_line": version.is_current_for_line,
            "published_at": version.published_at,
            "published_by": version.published_by,
            "change_notes": {
                "summary": version.change_notes.summary,
                "bullets": list(version.change_notes.bullets),
            },
            "topics": [
                {"topic_key": t.topic_key, "title": t.title, "digest": t.digest} for t in version.topics
            ],
            "content_digest": version.content_digest,
            "citation_token": version.citation_token,
            "supersedes": version.supersedes,
            "superseded_by": version.superseded_by,
            "deprecation": deprecation,
            "withdrawal": withdrawal,
            "deprecation_markers": [self._marker_dict(m) for m in self._version_markers(version.version_label)],
        }

    def _staleness(self, label: str):
        version = self.config.versions.get(label)
        if version is None:
            return (False, None)
        if version.state == "withdrawn":
            return (True, "version_withdrawn")
        if version.superseded_by:
            return (True, "superseded_by: %s" % version.superseded_by)
        return (False, None)

    def _read_dict(self, receipt: DocumentationRead) -> dict:
        stale, reason = self._staleness(receipt.version_label)
        if not stale and receipt.is_stale:
            stale, reason = True, receipt.stale_reason
        return {
            "read_id": receipt.read_id,
            "version_label": receipt.version_label,
            "topic_keys": list(receipt.topic_keys),
            "purpose": receipt.purpose,
            "issue_reference": receipt.issue_reference,
            "content_digest": receipt.content_digest,
            "citation_token": receipt.citation_token,
            "read_at": receipt.read_at,
            "reader": receipt.reader,
            "is_stale": stale,
            "stale_reason": reason,
        }

    def _log(self, event_type: str, subject: str, reason: Optional[str] = None,
             previous: Optional[Dict[str, str]] = None, current: Optional[Dict[str, str]] = None) -> None:
        self.config.event_seq += 1
        self.config.events.append(
            DocumentationEvent(
                event_id=self.config.event_seq,
                event_type=event_type,
                subject=subject,
                actor=CURATOR,
                at=self._now(),
                reason=reason,
                previous=previous,
                current=current,
            )
        )

    def _allocate(self, prefix: str, counter: str, taken: Dict[str, object]) -> str:
        seq = getattr(self.config, counter)
        existing = set(taken.keys())
        while True:
            seq += 1
            candidate = "%s%d" % (prefix, seq)
            if candidate not in existing:
                setattr(self.config, counter, seq)
                return candidate

    def _check_new_label(self, label: object, skip_draft: Optional[str] = None) -> str:
        text = self._text(label, "proposed_version_label")
        if _semver_key(text) is None:
            raise Refusal(
                "invalid_label",
                "Label '%s' is not a dot-separated numeric label with an optional pre-release suffix (build metadata is not allowed)." % text,
                "proposed_version_label",
            )
        if text in self.config.versions:
            raise Refusal(
                "label_already_published",
                "Label %s is already published for %s; publish a correction under a greater label such as %s."
                % (text, PRODUCT, self._next_patch(text)),
                "proposed_version_label",
            )
        for draft_id, draft in self.config.drafts.items():
            if draft_id != skip_draft and draft.proposed_version_label == text:
                raise Refusal(
                    "label_in_use_by_draft",
                    "Label %s is already proposed by open draft %s." % (text, draft_id),
                    "proposed_version_label",
                )
        greatest = self._greatest_label()
        if greatest is not None and _semver_key(text) <= _semver_key(greatest):
            raise Refusal(
                "label_not_greater",
                "Label %s must be greater than the existing label %s; publish a correction under a new patch label such as %s."
                % (text, greatest, self._next_patch(greatest)),
                "proposed_version_label",
            )
        return text

    def _next_patch(self, label: str) -> str:
        parts = label.split("-")[0].split(".")
        while len(parts) < 3:
            parts.append("0")
        try:
            parts[2] = str(int(parts[2]) + 1)
        except ValueError:
            parts[2] = "1"
        return ".".join(parts[:3])

    # -------------------------------------------------------------- reference

    @tool
    def get_reference_data(self) -> dict:
        """Serves every closed picklist for the trellis-client documentation console.

        Returns the documented products with the derived current version label, the version states,
        the documented library versions, the topic catalog with required-at-publication flags, the
        deprecation reason codes and the read purposes. Takes no parameters and never mutates state.

        Returns:
            dict: products, version_states, documented_library_versions, topic_catalog,
            deprecation_reason_codes and read_purposes.
        """
        try:
            return {
                "products": [
                    {
                        "name": self.config.product.name,
                        "owner": self.config.product.owner,
                        "documents_release_line": self.config.product.documents_release_line,
                        "current_version_label": self._current_label(),
                        "latest_published_at": self.config.product.latest_published_at,
                    }
                ],
                "version_states": list(VERSION_STATES),
                "documented_library_versions": list(LIBRARY_VERSIONS),
                "topic_catalog": [dict(t) for t in TOPIC_CATALOG],
                "deprecation_reason_codes": list(REASON_CODES),
                "read_purposes": list(READ_PURPOSES),
            }
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_documentation_versions(
        self,
        state: Optional[Literal["published", "deprecated", "withdrawn"]] = None,
        documents_library_version: Optional[
            Literal["2.2.0", "2.3.0", "2.3.1", "2.4.0-rc.1", "2.4.0"]
        ] = None,
        has_active_deprecation: Optional[bool] = None,
        q: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Lists published trellis-client documentation versions newest-first by label precedence.

        Args:
            state: Only versions in this lifecycle state: published, deprecated or withdrawn.
            documents_library_version: Only versions documenting this trellis-client release.
            has_active_deprecation: True keeps versions with an active marker in effect; False keeps versions without one.
            q: Case-insensitive substring matched against version_label and change_notes.summary.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1-100; defaults to 20.

        Returns:
            dict: items (version_label, state, is_current_for_line, superseded_by, content_digest and more),
            page, page_size and total.
        """
        try:
            if state is not None:
                state = self._text(state, "state")
                if state not in VERSION_STATES:
                    raise Refusal(
                        "invalid_state",
                        "state must be one of %s." % ", ".join(VERSION_STATES),
                        "state",
                    )
            if documents_library_version is not None:
                documents_library_version = self._text(documents_library_version, "documents_library_version")
                if documents_library_version not in LIBRARY_VERSIONS:
                    raise Refusal(
                        "invalid_library_version",
                        "documents_library_version must be one of %s." % ", ".join(LIBRARY_VERSIONS),
                        "documents_library_version",
                    )
            active_filter = self._as_bool(has_active_deprecation, "has_active_deprecation", None)
            needle = None
            if q is not None:
                needle = self._text(q, "q").lower()
            rows: List[dict] = []
            ordered = sorted(self.config.versions.values(), key=lambda v: _semver_key(v.version_label), reverse=True)
            for version in ordered:
                summary = self._version_summary(version)
                if state is not None and summary["state"] != state and version.state != state:
                    continue
                if documents_library_version is not None and version.documents_library_version != documents_library_version:
                    continue
                if active_filter is not None:
                    has_active = summary["active_deprecation_count"] > 0
                    if has_active != active_filter:
                        continue
                if needle is not None:
                    haystack = (version.version_label + "\n" + version.change_notes.summary).lower()
                    if needle not in haystack:
                        continue
                rows.append(summary)
            items, page_no, size, total = self._paginate(rows, page, page_size)
            return {"items": items, "page": page_no, "page_size": size, "total": total}
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_documentation_version(self, version_label: str) -> dict:
        """Reads back one published trellis-client documentation version in full.

        Resolves any published, deprecated or withdrawn label and returns its change notes, ordered
        topic index with digests, content digest, citation token, supersession facts, deprecation and
        withdrawal facts and every deprecation marker. Read-only.

        Args:
            version_label: Exact label to read, e.g. "2.4".

        Returns:
            dict: the full version record including content_digest and citation_token to cite, plus
            deprecation_markers with their set and cleared facts.
        """
        try:
            version = self._version(version_label)
            return self._version_full(version)
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def read_documentation_topic(
        self,
        version_label: str,
        topic_key: str,
        historical_view: bool = False,
    ) -> dict:
        """Returns one topic body verbatim from a documentation version, with its digests and token.

        Published and deprecated versions are citable. A withdrawn version is refused unless
        historical_view is true, in which case its text is returned for audit flagged non-citable.

        Args:
            version_label: Exact label to read, e.g. "2.4".
            topic_key: One of overview, installation, date-ranges, roster-export, errors, upgrade-notes, deprecations.
            historical_view: True to read withdrawn text for audit; defaults to false.

        Returns:
            dict: body, title, topic_digest, content_digest, citation_token, version_state, citable and
            non_citable_reason.
        """
        try:
            version = self._version(version_label)
            key = self._text(topic_key, "topic_key")
            if key not in TOPIC_KEYS:
                raise Refusal(
                    "unknown_topic",
                    "Topic '%s' is not in the topic catalog; accepted keys are %s." % (key, ", ".join(TOPIC_KEYS)),
                    "topic_key",
                )
            historical = self._as_bool(historical_view, "historical_view", False)
            topic = next((t for t in version.topics if t.topic_key == key), None)
            if topic is None:
                raise Refusal(
                    "unknown_topic",
                    "Topic '%s' is not part of version %s." % (key, version.version_label),
                    "topic_key",
                )
            effective = self._effective_state(version)
            if version.state == "withdrawn":
                if not historical:
                    raise Refusal(
                        "version_withdrawn",
                        "Version %s is withdrawn; pass historical_view true to read it for audit."
                        % version.version_label,
                        "version_label",
                    )
                citable, reason = False, "version_withdrawn"
            else:
                citable, reason = True, None
            return {
                "version_label": version.version_label,
                "topic_key": topic.topic_key,
                "title": topic.title,
                "body": topic.body,
                "topic_digest": topic.digest,
                "content_digest": version.content_digest,
                "citation_token": version.citation_token,
                "version_state": effective,
                "citable": citable,
                "non_citable_reason": reason,
            }
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def check_documentation_citation(
        self,
        version_label: str,
        content_digest: Optional[str] = None,
        citation_token: Optional[str] = None,
    ) -> dict:
        """Tells whether a version label is currently citable for its release line.

        Reports citable false with a reason for a withdrawn version, a superseded version, a version
        that is not current for the line, or a digest that no longer matches. Never rewrites the
        caller's citation value.

        Args:
            version_label: Label the caller intends to cite, e.g. "2.4".
            content_digest: Optional digest observed at read time, "sha256:<hex>".
            citation_token: Optional token from a read, either "tlcdoc:trellis-client@<label>#sha256:<hex>"
                or "tcl:<label>:sha256:<hex>"; the digest embedded after "sha256:" is compared the same way.

        Returns:
            dict: version_label, state, is_current_for_line, superseded_by, citable, reasons and
            content_digest.
        """
        try:
            version = self._version(version_label)
            supplied_digest = None
            if content_digest is not None:
                supplied_digest = self._text(content_digest, "content_digest")
            if citation_token is not None:
                token = self._text(citation_token, "citation_token")
                embedded = None
                digest_index = token.find("sha256:")
                if digest_index >= 0:
                    embedded = token[digest_index:]
                elif "#" in token:
                    embedded = token.split("#", 1)[1]
                elif supplied_digest is None:
                    embedded = token
                if embedded is not None:
                    supplied_digest = embedded
            effective = self._effective_state(version)
            reasons: List[str] = []
            citable = True
            if version.state == "withdrawn":
                reasons.append("version_withdrawn")
                citable = False
            else:
                if supplied_digest is not None and supplied_digest != version.content_digest:
                    reasons.append("digest_mismatch")
                    citable = False
                if version.superseded_by:
                    reasons.append("superseded_by: %s" % version.superseded_by)
                    citable = False
                if not version.is_current_for_line:
                    reasons.append(
                        "not the current version for line %s" % self.config.product.documents_release_line
                    )
                    citable = False
                if citable and effective == "deprecated":
                    reasons.append("deprecated \u2014 still citable")
            if not reasons:
                reasons.append("current")
            return {
                "version_label": version.version_label,
                "state": effective,
                "is_current_for_line": version.is_current_for_line,
                "superseded_by": version.superseded_by,
                "citable": citable,
                "reasons": reasons,
                "content_digest": version.content_digest,
            }
        except Refusal as refusal:
            return refusal.envelope()
    # ---------------------------------------------------------------- receipts

    @tool
    def record_documentation_read(
        self,
        version_label: str,
        topic_keys: List[str],
        purpose: Literal["change-preparation", "review", "release-verification"],
        issue_reference: str,
    ) -> dict:
        """Records that the signed-in reader read named topics of one published version for a case.

        This is the citation write: the receipt captures the version label, content digest and
        citation token at read time, so the label can be carried onto a pull request. A withdrawn
        version is refused; re-reading creates a new receipt and never edits an earlier one.

        Args:
            version_label: Published or deprecated label being read, e.g. "2.4".
            topic_keys: At least one catalog topic key actually read, e.g. ["date-ranges", "roster-export"].
            purpose: One of change-preparation, review, release-verification.
            issue_reference: Caller-supplied upstream case reference such as "412"; stored verbatim.

        Returns:
            dict: read_id, version_label, topic_keys, purpose, issue_reference, content_digest,
            citation_token, read_at, reader, is_current_for_line, is_stale and stale_reason.
        """
        try:
            version = self._version(version_label)
            if version.state == "withdrawn":
                raise Refusal(
                    "version_withdrawn",
                    "Version %s is withdrawn and cannot be cited; read and cite a published version instead."
                    % version.version_label,
                    "version_label",
                )
            if not isinstance(topic_keys, list) or not topic_keys:
                raise Refusal(
                    "invalid_argument",
                    "topic_keys must be a non-empty list of catalog topic keys.",
                    "topic_keys",
                )
            keys: List[str] = []
            for raw in topic_keys:
                key = self._text(raw, "topic_keys")
                if key not in TOPIC_KEYS:
                    raise Refusal(
                        "unknown_topic",
                        "Topic '%s' is not in the topic catalog; accepted keys are %s."
                        % (key, ", ".join(TOPIC_KEYS)),
                        "topic_keys",
                    )
                if not any(t.topic_key == key for t in version.topics):
                    raise Refusal(
                        "unknown_topic",
                        "Topic '%s' is not part of version %s." % (key, version.version_label),
                        "topic_keys",
                    )
                if key not in keys:
                    keys.append(key)
            wanted = self._text(purpose, "purpose")
            if wanted not in READ_PURPOSES:
                raise Refusal(
                    "invalid_purpose",
                    "purpose must be one of %s." % ", ".join(READ_PURPOSES),
                    "purpose",
                )
            issue = self._non_empty(issue_reference, "issue_reference")
            read_id = self._allocate("read-", "read_seq", self.config.reads)
            receipt = DocumentationRead(
                read_id=read_id,
                version_label=version.version_label,
                topic_keys=keys,
                purpose=wanted,
                issue_reference=issue,
                citation_token=version.citation_token,
                content_digest=version.content_digest,
                read_at=self._now(),
                reader=CURATOR,
                is_stale=False,
                stale_reason=None,
            )
            self.config.reads[read_id] = receipt
            self._log(
                "read_recorded",
                version.version_label,
                reason="issue_reference: %s" % issue,
                previous=None,
                current={"read_id": read_id, "purpose": wanted, "content_digest": version.content_digest},
            )
            result = self._read_dict(receipt)
            result["is_current_for_line"] = version.is_current_for_line
            return result
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_documentation_reads(
        self,
        version_label: Optional[str] = None,
        purpose: Optional[Literal["change-preparation", "review", "release-verification"]] = None,
        issue_reference: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Lists recorded documentation read receipts newest-first.

        Each row shows which label was read, for which purpose and case, and whether the receipt has
        gone stale because that version was superseded or withdrawn. Read-only.

        Args:
            version_label: Only receipts for this exact label.
            purpose: Only receipts with this purpose: change-preparation, review or release-verification.
            issue_reference: Only receipts carrying this upstream case reference, e.g. "412".
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1-100; defaults to 20.

        Returns:
            dict: items (read_id, version_label, topic_keys, purpose, issue_reference, read_at, is_stale,
            stale_reason) newest-first, plus page, page_size and total.
        """
        try:
            label_filter = None
            if version_label is not None:
                label_filter = self._text(version_label, "version_label")
            purpose_filter = None
            if purpose is not None:
                purpose_filter = self._text(purpose, "purpose")
                if purpose_filter not in READ_PURPOSES:
                    raise Refusal(
                        "invalid_purpose",
                        "purpose must be one of %s." % ", ".join(READ_PURPOSES),
                        "purpose",
                    )
            issue_filter = None
            if issue_reference is not None:
                issue_filter = self._text(issue_reference, "issue_reference")
            rows = sorted(self.config.reads.values(), key=lambda r: r.read_id, reverse=True)
            items: List[dict] = []
            for receipt in rows:
                if label_filter is not None and receipt.version_label != label_filter:
                    continue
                if purpose_filter is not None and receipt.purpose != purpose_filter:
                    continue
                if issue_filter is not None and receipt.issue_reference != issue_filter:
                    continue
                items.append(self._read_dict(receipt))
            page_items, page_no, size, total = self._paginate(items, page, page_size)
            return {"items": page_items, "page": page_no, "page_size": size, "total": total}
        except Refusal as refusal:
            return refusal.envelope()

    # ------------------------------------------------------------------ drafts

    def _draft(self, draft_id: object) -> DocumentationDraft:
        text = self._text(draft_id, "draft_id")
        draft = self.config.drafts.get(text)
        if draft is None:
            raise Refusal("draft_not_found", "No open draft '%s' exists." % text, "draft_id")
        return draft

    def _draft_dict(self, draft: DocumentationDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "product": draft.product,
            "proposed_version_label": draft.proposed_version_label,
            "documents_library_version": draft.documents_library_version,
            "based_on_version": draft.based_on_version,
            "change_notes": {
                "summary": draft.change_notes.summary,
                "bullets": list(draft.change_notes.bullets),
            },
            "topics": [
                {"topic_key": t.topic_key, "title": t.title, "body": t.body} for t in draft.topics
            ],
            "pending_deprecation_markers": [
                {
                    "topic_key": m.topic_key,
                    "element": m.element,
                    "message": m.message,
                    "replacement": m.replacement,
                    "removal_target_version": m.removal_target_version,
                    "reason_code": m.reason_code,
                    "effective_at": m.effective_at,
                }
                for m in draft.pending_deprecation_markers
            ],
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
        }

    def _clean_bullets(self, bullets: object) -> List[str]:
        if bullets is None:
            return []
        if not isinstance(bullets, list):
            raise Refusal("invalid_argument", "change_notes_bullets must be a list of strings.", "change_notes_bullets")
        out: List[str] = []
        for raw in bullets:
            out.append(self._text(raw, "change_notes_bullets"))
        return out

    def _pending_marker(self, raw: object, label: str, topics: List[DocumentationTopic]) -> PendingMarker:
        if not isinstance(raw, dict):
            raise Refusal(
                "invalid_argument",
                "Each pending deprecation marker must be an object with topic_key, element, message, removal_target_version and reason_code.",
                "pending_deprecation_markers",
            )
        topic_key = self._text(raw.get("topic_key"), "pending_deprecation_markers.topic_key")
        if topic_key not in TOPIC_KEYS:
            raise Refusal(
                "unknown_topic",
                "Topic '%s' is not in the topic catalog; accepted keys are %s."
                % (topic_key, ", ".join(TOPIC_KEYS)),
                "pending_deprecation_markers.topic_key",
            )
        topic = next((t for t in topics if t.topic_key == topic_key), None)
        if topic is None:
            raise Refusal(
                "unknown_topic",
                "Topic '%s' is not present in the draft topics." % topic_key,
                "pending_deprecation_markers.topic_key",
            )
        element = self._non_empty(raw.get("element"), "pending_deprecation_markers.element")
        if element not in topic.body:
            raise Refusal(
                "element_not_documented",
                "Element '%s' does not appear in topic '%s'." % (element, topic_key),
                "pending_deprecation_markers.element",
            )
        message = self._non_empty(raw.get("message"), "pending_deprecation_markers.message")
        target = self._text(raw.get("removal_target_version"), "pending_deprecation_markers.removal_target_version")
        target_key = _semver_key(target)
        if target_key is None:
            raise Refusal(
                "invalid_semver",
                "removal_target_version '%s' is not a valid SemVer label such as 3.0.0." % target,
                "pending_deprecation_markers.removal_target_version",
            )
        if target_key <= _semver_key(label):
            raise Refusal(
                "removal_target_not_greater",
                "removal_target_version %s must be greater than the declaring label %s." % (target, label),
                "pending_deprecation_markers.removal_target_version",
            )
        reason_code = self._text(raw.get("reason_code"), "pending_deprecation_markers.reason_code")
        if reason_code not in REASON_CODES:
            raise Refusal(
                "invalid_reason_code",
                "reason_code must be one of %s." % ", ".join(REASON_CODES),
                "pending_deprecation_markers.reason_code",
            )
        replacement = raw.get("replacement")
        if replacement is not None:
            replacement = self._non_empty(replacement, "pending_deprecation_markers.replacement")
        effective = raw.get("effective_at")
        if effective is None:
            effective_at = self._today()
        else:
            effective_at = self._text(effective, "pending_deprecation_markers.effective_at")
            if _calendar_date(effective_at) is None:
                raise Refusal(
                    "invalid_date",
                    "effective_at must be an ISO 8601 calendar date in the form YYYY-MM-DD; got '%s'." % effective_at,
                    "pending_deprecation_markers.effective_at",
                )
        return PendingMarker(
            topic_key=topic_key,
            element=element,
            message=message,
            replacement=replacement,
            removal_target_version=target,
            reason_code=reason_code,
            effective_at=effective_at,
        )

    @tool
    def create_documentation_draft(
        self,
        proposed_version_label: str,
        documents_library_version: Literal["2.2.0", "2.3.0", "2.3.1", "2.4.0-rc.1", "2.4.0"],
        based_on_version: Optional[str] = None,
        change_notes_summary: Optional[str] = None,
        change_notes_bullets: Optional[List[str]] = None,
    ) -> dict:
        """Stages a new numbered trellis-client documentation version without consuming a label.

        The label must be greater by SemVer precedence than the greatest published label, must not
        duplicate a published label or another open draft, and build metadata is not allowed. With
        based_on_version the topics, change notes and active markers of that version are copied in as
        a starting point; otherwise the draft starts with the seven catalog topics and empty bodies.
        Drafts stay invisible to version lists until published.

        Args:
            proposed_version_label: Label the draft would publish, e.g. "2.4.1".
            documents_library_version: Documented trellis-client release: 2.2.0, 2.3.0, 2.3.1, 2.4.0-rc.1 or 2.4.0.
            based_on_version: Existing label to copy topics and notes from, e.g. "2.4"; omit for a blank draft.
            change_notes_summary: One-line summary of what changed; must be non-empty to publish.
            change_notes_bullets: Bullet strings for the change notes; defaults to an empty list.

        Returns:
            dict: the draft with draft_id, proposed_version_label, documents_library_version, change_notes,
            topics, pending_deprecation_markers, created_at and updated_at.
        """
        try:
            label = self._check_new_label(proposed_version_label)
            library_version = self._text(documents_library_version, "documents_library_version")
            if library_version not in LIBRARY_VERSIONS:
                raise Refusal(
                    "invalid_library_version",
                    "documents_library_version must be one of %s." % ", ".join(LIBRARY_VERSIONS),
                    "documents_library_version",
                )
            topics: List[DocumentationTopic] = []
            notes = ChangeNotes(summary="", bullets=[])
            pending: List[PendingMarker] = []
            base_label = None
            if based_on_version is not None:
                base = self._version(based_on_version)
                base_label = base.version_label
                topics = [t.model_copy(deep=True) for t in base.topics]
                notes = ChangeNotes(summary=base.change_notes.summary, bullets=list(base.change_notes.bullets))
                for marker in self._version_markers(base.version_label):
                    if marker.state != "active":
                        continue
                    pending.append(
                        PendingMarker(
                            topic_key=marker.topic_key,
                            element=marker.element,
                            message=marker.message,
                            replacement=marker.replacement,
                            removal_target_version=marker.removal_target_version,
                            reason_code=marker.reason_code,
                            effective_at=marker.effective_at,
                        )
                    )
            else:
                for spec in TOPIC_CATALOG:
                    topics.append(
                        DocumentationTopic(
                            topic_key=str(spec["topic_key"]), title=str(spec["title"]), body="", digest=""
                        )
                    )
            if change_notes_summary is not None:
                notes.summary = self._text(change_notes_summary, "change_notes_summary")
            if change_notes_bullets is not None:
                notes.bullets = self._clean_bullets(change_notes_bullets)
            draft_id = self._allocate("draft-", "draft_seq", self.config.drafts)
            now = self._now()
            draft = DocumentationDraft(
                draft_id=draft_id,
                proposed_version_label=label,
                documents_library_version=library_version,
                based_on_version=base_label,
                change_notes=notes,
                topics=topics,
                pending_deprecation_markers=pending,
                created_at=now,
                updated_at=now,
            )
            self.config.drafts[draft_id] = draft
            self._log(
                "draft_created",
                draft_id,
                reason="proposed_version_label: %s" % label,
                previous=None,
                current={"proposed_version_label": label, "documents_library_version": library_version},
            )
            return self._draft_dict(draft)
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_documentation_draft(self, draft_id: str) -> dict:
        """Reads back an open draft in full so a curator can resume authoring and check every field.

        Args:
            draft_id: Draft to read, from create_documentation_draft.

        Returns:
            dict: the draft with proposed_version_label, documents_library_version, based_on_version,
            change_notes, topics, pending_deprecation_markers, created_at and updated_at.
        """
        try:
            return self._draft_dict(self._draft(draft_id))
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def update_documentation_draft(
        self,
        draft_id: str,
        proposed_version_label: Optional[str] = None,
        documents_library_version: Optional[
            Literal["2.2.0", "2.3.0", "2.3.1", "2.4.0-rc.1", "2.4.0"]
        ] = None,
        change_notes_summary: Optional[str] = None,
        change_notes_bullets: Optional[List[str]] = None,
        topics: Optional[List[dict]] = None,
        pending_deprecation_markers: Optional[List[dict]] = None,
    ) -> dict:
        """Revises an open draft so mistakes are fixed before publication.

        Omitted fields are left unchanged. Supplied topics replace those keys and leave other topics
        untouched. A supplied pending marker list replaces the draft's pending markers. The previous
        values are recorded on a draft_updated event; published versions are never touched.

        Args:
            draft_id: Draft to revise, from create_documentation_draft.
            proposed_version_label: New label for the draft, e.g. "2.4.1".
            documents_library_version: Replacement catalog release the draft documents.
            change_notes_summary: Replacement one-line change summary.
            change_notes_bullets: Replacement bullet list.
            topics: Topics to replace, each {topic_key, title, body}; topic_key must be in the catalog.
            pending_deprecation_markers: Replacement pending markers, each {topic_key, element, message,
                replacement, removal_target_version, reason_code, effective_at}.

        Returns:
            dict: the updated draft with draft_id, proposed_version_label, documents_library_version,
            change_notes, topics, pending_deprecation_markers and updated_at.
        """
        try:
            draft = self._draft(draft_id)
            previous: Dict[str, str] = {}
            current: Dict[str, str] = {}
            new_label = draft.proposed_version_label
            if proposed_version_label is not None:
                new_label = self._check_new_label(proposed_version_label, skip_draft=draft.draft_id)
            new_library = draft.documents_library_version
            if documents_library_version is not None:
                new_library = self._text(documents_library_version, "documents_library_version")
                if new_library not in LIBRARY_VERSIONS:
                    raise Refusal(
                        "invalid_library_version",
                        "documents_library_version must be one of %s." % ", ".join(LIBRARY_VERSIONS),
                        "documents_library_version",
                    )
            new_topics = [t.model_copy(deep=True) for t in draft.topics]
            if topics is not None:
                if not isinstance(topics, list):
                    raise Refusal("invalid_argument", "topics must be a list of objects.", "topics")
                for raw in topics:
                    if not isinstance(raw, dict):
                        raise Refusal(
                            "invalid_argument",
                            "Each topic must be an object with topic_key, title and body.",
                            "topics",
                        )
                    key = self._text(raw.get("topic_key"), "topics.topic_key")
                    if key not in TOPIC_KEYS:
                        raise Refusal(
                            "unknown_topic",
                            "Topic '%s' is not in the topic catalog; accepted keys are %s."
                            % (key, ", ".join(TOPIC_KEYS)),
                            "topics",
                        )
                    title = raw.get("title")
                    if title is None:
                        title = TOPIC_TITLES[key]
                    title = self._non_empty(title, "topics.title")
                    body = raw.get("body")
                    if body is None:
                        body = ""
                    body = self._text(body, "topics.body")
                    entry = DocumentationTopic(
                        topic_key=key, title=title, body=body, digest=_digest(body)
                    )
                    replaced = False
                    for idx, existing in enumerate(new_topics):
                        if existing.topic_key == key:
                            new_topics[idx] = entry
                            replaced = True
                            break
                    if not replaced:
                        new_topics.append(entry)
            new_pending: Optional[List[PendingMarker]] = None
            if pending_deprecation_markers is not None:
                if not isinstance(pending_deprecation_markers, list):
                    raise Refusal(
                        "invalid_argument",
                        "pending_deprecation_markers must be a list of objects.",
                        "pending_deprecation_markers",
                    )
                new_pending = [
                    self._pending_marker(raw, new_label, new_topics) for raw in pending_deprecation_markers
                ]
            new_summary = draft.change_notes.summary
            if change_notes_summary is not None:
                new_summary = self._text(change_notes_summary, "change_notes_summary")
            new_bullets = list(draft.change_notes.bullets)
            if change_notes_bullets is not None:
                new_bullets = self._clean_bullets(change_notes_bullets)
            if new_label != draft.proposed_version_label:
                previous["proposed_version_label"] = draft.proposed_version_label
                current["proposed_version_label"] = new_label
            if new_library != draft.documents_library_version:
                previous["documents_library_version"] = draft.documents_library_version
                current["documents_library_version"] = new_library
            if new_summary != draft.change_notes.summary:
                previous["change_notes.summary"] = draft.change_notes.summary
                current["change_notes.summary"] = new_summary
            updated = DocumentationDraft(
                draft_id=draft.draft_id,
                product=draft.product,
                proposed_version_label=new_label,
                documents_library_version=new_library,
                based_on_version=draft.based_on_version,
                change_notes=ChangeNotes(summary=new_summary, bullets=new_bullets),
                topics=new_topics,
                pending_deprecation_markers=(
                    new_pending if new_pending is not None else draft.pending_deprecation_markers
                ),
                created_at=draft.created_at,
                updated_at=self._now(),
            )
            self.config.drafts[draft.draft_id] = updated
            self._log(
                "draft_updated",
                draft.draft_id,
                reason=None,
                previous=previous or None,
                current=current or None,
            )
            return self._draft_dict(updated)
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def discard_documentation_draft(self, draft_id: str, reason: Optional[str] = None) -> dict:
        """Throws away an open draft so no version and no label are consumed.

        The proposed label becomes available for a later correct draft. Published versions and their
        citations are never affected.

        Args:
            draft_id: Draft to discard.
            reason: Why the draft is abandoned; recorded on the draft_discarded event.

        Returns:
            dict: draft_id, discarded, proposed_version_label, label_reusable and reason.
        """
        try:
            draft = self._draft(draft_id)
            label = draft.proposed_version_label
            if reason is None:
                why = None
            else:
                why = self._text(reason, "reason")
            del self.config.drafts[draft.draft_id]
            self._log(
                "draft_discarded",
                draft.draft_id,
                reason=why,
                previous={"proposed_version_label": label},
                current=None,
            )
            return {
                "draft_id": draft.draft_id,
                "discarded": True,
                "proposed_version_label": label,
                "label_reusable": True,
                "reason": why,
            }
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def publish_documentation_version(self, draft_id: str, supersedes_previous: bool = True) -> dict:
        """Promotes an open draft to an immutable numbered version and moves the current label.

        Requires non-empty change notes, every required topic (overview, date-ranges, roster-export,
        upgrade-notes, deprecations) present with a non-empty body, valid pending markers, and a label
        still greater than the greatest published label. Publication stamps the current instant, sets
        state published and is_current_for_line, flips the previous current version, computes digests
        and removes the draft. Any refusal leaves the draft open and unchanged.

        Args:
            draft_id: Open draft to publish.
            supersedes_previous: True marks the currently current version superseded_by the new label so
                its receipts go stale; defaults to true.

        Returns:
            dict: version_label, documents_library_version, state, is_current_for_line, published_at,
            published_by, content_digest, citation_token, supersedes, superseded_by, topics and
            deprecation_markers.
        """
        try:
            draft = self._draft(draft_id)
            supersedes = self._as_bool(supersedes_previous, "supersedes_previous", True)
            label = self._check_new_label(draft.proposed_version_label, skip_draft=draft.draft_id)
            if draft.change_notes.summary == "":
                raise Refusal(
                    "empty_change_notes",
                    "change_notes.summary must be non-empty before publishing; the draft was not published.",
                    "change_notes",
                )
            if draft.documents_library_version not in LIBRARY_VERSIONS:
                raise Refusal(
                    "invalid_library_version",
                    "documents_library_version must be one of %s." % ", ".join(LIBRARY_VERSIONS),
                    "documents_library_version",
                )
            topics: List[DocumentationTopic] = []
            for required in REQUIRED_TOPICS:
                topic = next((t for t in draft.topics if t.topic_key == required), None)
                if topic is None or topic.body.strip() == "":
                    raise Refusal(
                        "required_topic_missing",
                        "Required topic '%s' is missing or empty; the draft was not published." % required,
                        "topics",
                    )
            for topic in draft.topics:
                if topic.topic_key not in TOPIC_KEYS:
                    raise Refusal(
                        "unknown_topic",
                        "Topic '%s' is not in the topic catalog." % topic.topic_key,
                        "topics",
                    )
                if topic.title.strip() == "":
                    raise Refusal(
                        "empty_topic_title",
                        "Topic '%s' needs a non-empty title before publishing." % topic.topic_key,
                        "topics",
                    )
                topics.append(
                    DocumentationTopic(
                        topic_key=topic.topic_key, title=topic.title, body=topic.body, digest=_digest(topic.body)
                    )
                )
            checked_pending = [
                self._pending_marker(m.model_dump(), label, topics) for m in draft.pending_deprecation_markers
            ]
            previous_current = self._current_label()
            now = self._now()
            content = _content_digest(topics)
            version = DocumentationVersion(
                version_label=label,
                documents_library_version=draft.documents_library_version,
                state="published",
                is_current_for_line=True,
                published_at=now,
                published_by=CURATOR,
                change_notes=ChangeNotes(
                    summary=draft.change_notes.summary, bullets=list(draft.change_notes.bullets)
                ),
                topics=topics,
                content_digest=content,
                citation_token=_token(label, content),
                supersedes=previous_current if (supersedes and previous_current) else None,
                superseded_by=None,
            )
            new_markers: List[DeprecationMarker] = []
            for pending in checked_pending:
                marker_id = self._allocate("dmk-", "marker_seq", self.config.markers)
                new_markers.append(
                    DeprecationMarker(
                        marker_id=marker_id,
                        declared_in_version=label,
                        topic_key=pending.topic_key,
                        element=pending.element,
                        message=pending.message,
                        replacement=pending.replacement,
                        removal_target_version=pending.removal_target_version,
                        reason_code=pending.reason_code,
                        state="active",
                        effective_at=pending.effective_at or self._today(),
                        set_at=now,
                    )
                )
            # ---- install
            for other_label, other in self.config.versions.items():
                if other.is_current_for_line:
                    other.is_current_for_line = False
                    if supersedes:
                        other.superseded_by = label
            self.config.versions[label] = version
            for marker in new_markers:
                self.config.markers[marker.marker_id] = marker
            del self.config.drafts[draft.draft_id]
            self.config.product.latest_published_at = now
            self._log(
                "version_published",
                label,
                reason="draft %s published" % draft.draft_id,
                previous={"current_version_label": previous_current} if previous_current else None,
                current={"state": "published", "content_digest": content},
            )
            for marker in new_markers:
                self._log(
                    "marker_set",
                    label,
                    reason=marker.message,
                    previous=None,
                    current={"marker_id": marker.marker_id, "state": "active"},
                )
            return {
                "version_label": version.version_label,
                "documents_library_version": version.documents_library_version,
                "state": version.state,
                "is_current_for_line": version.is_current_for_line,
                "published_at": version.published_at,
                "published_by": version.published_by,
                "content_digest": version.content_digest,
                "citation_token": version.citation_token,
                "supersedes": version.supersedes,
                "superseded_by": version.superseded_by,
                "topics": [
                    {"topic_key": t.topic_key, "title": t.title, "digest": t.digest} for t in version.topics
                ],
                "deprecation_markers": [self._marker_dict(m) for m in new_markers],
            }
        except Refusal as refusal:
            return refusal.envelope()

    # ----------------------------------------------------------------- markers

    @tool
    def set_deprecation_marker(
        self,
        version_label: str,
        topic_key: str,
        element: str,
        message: str,
        removal_target_version: str,
        reason_code: Literal[
            "replaced-api",
            "renamed-parameter",
            "semantics-change",
            "removed-in-major",
            "documentation-correction",
        ],
        replacement: Optional[str] = None,
        effective_at: Optional[str] = None,
    ) -> dict:
        """Attaches a deprecation notice to one element of a published version.

        The element must appear in that version's topic body, the message must be non-empty and the
        removal target must be a valid SemVer label greater than the declaring label. The marker is
        mutable metadata: topic bodies, change notes and content digest are never rewritten. A future
        effective_at is recorded now and applies only when the current instant reaches that date.

        Args:
            version_label: Published version that declares the marker, e.g. "2.4".
            topic_key: Catalog topic key containing the element, e.g. roster-export.
            element: Documented element to deprecate, e.g. "exportRoster({month})".
            message: Non-empty deprecation message shown to readers.
            removal_target_version: SemVer label when the element is removed, e.g. "3.0.0".
            reason_code: replaced-api, renamed-parameter, semantics-change, removed-in-major or documentation-correction.
            replacement: Suggested replacement element, e.g. "exportShifts({from, to})".
            effective_at: ISO 8601 calendar date the deprecation takes effect; may be future; defaults to today.

        Returns:
            dict: marker_id, declared_in_version, topic_key, element, message, replacement,
            removal_target_version, reason_code, state, effective_at, set_at, cleared_at and cleared_reason.
        """
        try:
            version = self._version(version_label)
            if version.state == "withdrawn":
                raise Refusal(
                    "version_withdrawn",
                    "Version %s is withdrawn; a marker cannot be declared on it." % version.version_label,
                    "version_label",
                )
            pending = self._pending_marker(
                {
                    "topic_key": topic_key,
                    "element": element,
                    "message": message,
                    "replacement": replacement,
                    "removal_target_version": removal_target_version,
                    "reason_code": reason_code,
                    "effective_at": effective_at,
                },
                version.version_label,
                version.topics,
            )
            marker_id = self._allocate("dmk-", "marker_seq", self.config.markers)
            marker = DeprecationMarker(
                marker_id=marker_id,
                declared_in_version=version.version_label,
                topic_key=pending.topic_key,
                element=pending.element,
                message=pending.message,
                replacement=pending.replacement,
                removal_target_version=pending.removal_target_version,
                reason_code=pending.reason_code,
                state="active",
                effective_at=pending.effective_at or self._today(),
                set_at=self._now(),
            )
            self.config.markers[marker_id] = marker
            self._log(
                "marker_set",
                version.version_label,
                reason=marker.message,
                previous=None,
                current={"marker_id": marker_id, "state": "active", "element": marker.element},
            )
            return self._marker_dict(marker)
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def clear_deprecation_marker(self, marker_id: str, reason: str) -> dict:
        """Clears an active deprecation marker with a reason, keeping the record of its existence.

        The marker is retained with its set_at, cleared_at and cleared_reason and disappears only from
        active-marker reads. Topic bodies, change notes, digests and other markers are untouched.

        Args:
            marker_id: Marker to clear, from set_deprecation_marker or get_documentation_version.
            reason: Why the deprecation is withdrawn, e.g. "Element restored in 2.4.1".

        Returns:
            dict: marker_id, declared_in_version, state, set_at, cleared_at and cleared_reason.
        """
        try:
            key = self._text(marker_id, "marker_id")
            marker = self.config.markers.get(key)
            if marker is None:
                raise Refusal("marker_not_found", "No deprecation marker '%s' exists." % key, "marker_id")
            why = self._non_empty(reason, "reason")
            if marker.state != "active":
                raise Refusal(
                    "marker_not_active",
                    "Marker '%s' is already cleared." % marker.marker_id,
                    "marker_id",
                )
            marker.state = "cleared"
            marker.cleared_at = self._now()
            marker.cleared_reason = why
            self._log(
                "marker_cleared",
                marker.declared_in_version,
                reason=why,
                previous={"state": "active"},
                current={"state": "cleared", "marker_id": marker.marker_id},
            )
            return {
                "marker_id": marker.marker_id,
                "declared_in_version": marker.declared_in_version,
                "state": marker.state,
                "set_at": marker.set_at,
                "cleared_at": marker.cleared_at,
                "cleared_reason": marker.cleared_reason,
            }
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def deprecate_documentation_version(
        self,
        version_label: str,
        reason: str,
        effective_at: Optional[str] = None,
    ) -> dict:
        """Marks a whole published version deprecated while keeping it readable and citable.

        A future effective_at is recorded now; until the current instant reaches that date the version
        still reads as effectively published. Content, digests, markers and is_current_for_line are
        unchanged and other versions are untouched.

        Args:
            version_label: Published label to deprecate, e.g. "2.3".
            reason: Why the version is deprecated, e.g. "Replaced by 2.4 date-range semantics".
            effective_at: ISO 8601 calendar date the deprecation takes effect; may be future; defaults to today.

        Returns:
            dict: version_label, state, is_current_for_line, deprecation (reason, effective_at,
            deprecated_at) and citable.
        """
        try:
            version = self._version(version_label)
            why = self._non_empty(reason, "reason")
            if version.state == "withdrawn":
                raise Refusal(
                    "invalid_state",
                    "Version %s is withdrawn and cannot be deprecated." % version.version_label,
                    "version_label",
                )
            if version.state == "deprecated":
                raise Refusal(
                    "invalid_state",
                    "Version %s is already deprecated." % version.version_label,
                    "version_label",
                )
            if effective_at is None:
                effective = self._today()
            else:
                effective = self._text(effective_at, "effective_at")
                if _calendar_date(effective) is None:
                    raise Refusal(
                        "invalid_date",
                        "effective_at must be an ISO 8601 calendar date in the form YYYY-MM-DD; got '%s'." % effective,
                        "effective_at",
                    )
            version.state = "deprecated"
            version.deprecation = VersionDeprecation(
                reason=why, effective_at=effective, deprecated_at=self._now()
            )
            self._log(
                "version_deprecated",
                version.version_label,
                reason=why,
                previous={"state": "published"},
                current={"state": "deprecated", "effective_at": effective},
            )
            return {
                "version_label": version.version_label,
                "state": version.state,
                "is_current_for_line": version.is_current_for_line,
                "deprecation": {
                    "reason": version.deprecation.reason,
                    "effective_at": version.deprecation.effective_at,
                    "deprecated_at": version.deprecation.deprecated_at,
                },
                "citable": True,
            }
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def withdraw_documentation_version(self, version_label: str, reason: str) -> dict:
        """Retracts a version published with wrong or unsafe content, keeping its text for audit.

        The version's is_current_for_line is cleared, so the product reports no current label until a
        greater label is published; no older snapshot is substituted. Every receipt naming the label
        flips to is_stale with reason version_withdrawn, while content, digests and markers are kept.

        Args:
            version_label: Label to withdraw, e.g. "2.4".
            reason: Why the content cannot be cited, e.g. "Month-end wording was wrong; supersede with 2.4.1".

        Returns:
            dict: version_label, state, is_current_for_line, withdrawal (reason, withdrawn_at,
            withdrawn_by), current_version_label, receipts_invalidated and citable.
        """
        try:
            version = self._version(version_label)
            why = self._non_empty(reason, "reason")
            if version.state == "withdrawn":
                raise Refusal(
                    "invalid_state",
                    "Version %s is already withdrawn." % version.version_label,
                    "version_label",
                )
            previous_state = version.state
            version.state = "withdrawn"
            version.is_current_for_line = False
            version.withdrawal = VersionWithdrawal(
                reason=why, withdrawn_at=self._now(), withdrawn_by=CURATOR
            )
            invalidated = 0
            for receipt in self.config.reads.values():
                if receipt.version_label != version.version_label:
                    continue
                if receipt.is_stale and receipt.stale_reason == "version_withdrawn":
                    continue
                receipt.is_stale = True
                receipt.stale_reason = "version_withdrawn"
                invalidated += 1
                self._log(
                    "read_invalidated",
                    version.version_label,
                    reason="version_withdrawn",
                    previous={"read_id": receipt.read_id, "is_stale": "false"},
                    current={"read_id": receipt.read_id, "is_stale": "true"},
                )
            self._log(
                "version_withdrawn",
                version.version_label,
                reason=why,
                previous={"state": previous_state},
                current={"state": "withdrawn"},
            )
            return {
                "version_label": version.version_label,
                "state": version.state,
                "is_current_for_line": version.is_current_for_line,
                "withdrawal": {
                    "reason": version.withdrawal.reason,
                    "withdrawn_at": version.withdrawal.withdrawn_at,
                    "withdrawn_by": version.withdrawal.withdrawn_by,
                },
                "current_version_label": self._current_label(),
                "receipts_invalidated": invalidated,
                "citable": False,
            }
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_documentation_events(
        self,
        version_label: Optional[str] = None,
        draft_id: Optional[str] = None,
        event_type: Optional[
            Literal[
                "draft_created",
                "draft_updated",
                "draft_discarded",
                "version_published",
                "marker_set",
                "marker_cleared",
                "version_deprecated",
                "version_withdrawn",
                "read_recorded",
                "read_invalidated",
            ]
        ] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Lists the append-only documentation audit trail oldest-first.

        Args:
            version_label: Only events whose subject is this version label.
            draft_id: Only events whose subject is this draft id.
            event_type: Only this event type, e.g. version_withdrawn, read_recorded, marker_cleared.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1-100; defaults to 20.

        Returns:
            dict: items (event_id, event_type, subject, actor, at, reason, previous, current) oldest-first,
            plus page, page_size and total.
        """
        try:
            subject_filter = None
            if version_label is not None:
                subject_filter = self._text(version_label, "version_label")
            if draft_id is not None:
                other = self._text(draft_id, "draft_id")
                if subject_filter is not None and subject_filter != other:
                    raise Refusal(
                        "conflicting_filter",
                        "version_label and draft_id name different subjects; pass only one.",
                        "draft_id",
                    )
                subject_filter = other
            type_filter = None
            if event_type is not None:
                type_filter = self._text(event_type, "event_type")
                if type_filter not in EVENT_TYPES:
                    raise Refusal(
                        "invalid_event_type",
                        "event_type '%s' is not a recorded event type; accepted types are %s."
                        % (type_filter, ", ".join(EVENT_TYPES)),
                        "event_type",
                    )
            rows: List[dict] = []
            for event in sorted(self.config.events, key=lambda e: e.event_id):
                if subject_filter is not None and event.subject != subject_filter:
                    continue
                if type_filter is not None and event.event_type != type_filter:
                    continue
                rows.append(
                    {
                        "event_id": event.event_id,
                        "event_type": event.event_type,
                        "subject": event.subject,
                        "actor": event.actor,
                        "at": event.at,
                        "reason": event.reason,
                        "previous": event.previous,
                        "current": event.current,
                    }
                )
            items, page_no, size, total = self._paginate(rows, page, page_size)
            return {"items": items, "page": page_no, "page_size": size, "total": total}
        except Refusal as refusal:
            return refusal.envelope()


DATABASE_SCHEMA = [
    DocumentationTopic,
    DocumentationTopicIndexEntry,
    ChangeNotes,
    DeprecationMarker,
    VersionDeprecation,
    VersionWithdrawal,
    DocumentationVersion,
    PendingMarker,
    DocumentationDraft,
    DocumentationRead,
    DocumentationEvent,
    LibraryProduct,
    DocsLibraryState,
]

TOOL_CLASS = DocsLibrary
