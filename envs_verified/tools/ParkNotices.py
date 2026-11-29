"""ParkNotices - the Blue Ridge foothill park ranger's dated notice and alert register.

The register issues, corrects, supersedes and withdraws site-scoped notices in five
fixed categories with inclusive local effective windows, and serves a site's current
standing (closures and advisories, separately) apart from the full issued history.
"""

from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


TIME_ZONE = "America/New_York"
ACTOR = "Park Ranger"

SiteCode = Literal["SLATE_ROCK", "TURKEY_CREEK"]
CategoryCode = Literal[
    "TRAIL_CLOSURE",
    "ROAD_CLOSURE",
    "WILDLIFE",
    "FIRE_RESTRICTION",
    "CAMPGROUND_STATUS",
]
StandingCode = Literal["scheduled", "in_effect", "expired", "superseded", "withdrawn"]
EventTypeCode = Literal["issued", "corrected", "superseded", "withdrawn"]

SITE_CODES: List[str] = ["SLATE_ROCK", "TURKEY_CREEK"]
CATEGORY_CODES: List[str] = [
    "TRAIL_CLOSURE",
    "ROAD_CLOSURE",
    "WILDLIFE",
    "FIRE_RESTRICTION",
    "CAMPGROUND_STATUS",
]
CATEGORY_LABELS: Dict[str, str] = {
    "TRAIL_CLOSURE": "Trail closure",
    "ROAD_CLOSURE": "Park road closure",
    "WILDLIFE": "Wildlife advisory",
    "FIRE_RESTRICTION": "Fire restriction",
    "CAMPGROUND_STATUS": "Campground status",
}
CATEGORY_TYPES: Dict[str, str] = {
    "TRAIL_CLOSURE": "closure",
    "ROAD_CLOSURE": "closure",
    "WILDLIFE": "advisory",
    "FIRE_RESTRICTION": "advisory",
    "CAMPGROUND_STATUS": "advisory",
}
STANDING_VALUES: List[str] = [
    "scheduled",
    "in_effect",
    "expired",
    "superseded",
    "withdrawn",
]

# Sentinel used where "omitted" and "explicit null" mean different things.
_KEEP = "KEEP_CURRENT"


# ---------------------------------------------------------------------------
# Time helpers (America/New_York, US Eastern DST rules, no wall clock)
# ---------------------------------------------------------------------------
def _nth_sunday(year: int, month: int, nth: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (nth - 1))


def _eastern_offset_hours(instant: datetime) -> int:
    start = datetime.combine(
        _nth_sunday(instant.year, 3, 2), dtime(7, 0), tzinfo=timezone.utc
    )
    end = datetime.combine(
        _nth_sunday(instant.year, 11, 1), dtime(6, 0), tzinfo=timezone.utc
    )
    if start <= instant < end:
        return -4
    return -5


def parse_instant(text) -> datetime:
    """Parse an ISO-8601 instant carrying a UTC offset into UTC."""
    if not isinstance(text, str):
        raise ValueError("instant must be an ISO-8601 string")
    raw = text.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    value = datetime.fromisoformat(raw)
    if value.tzinfo is None:
        raise ValueError("instant must include a UTC offset")
    return value.astimezone(timezone.utc)


def local_iso(instant: datetime) -> str:
    """Render an instant with the America/New_York offset."""
    offset = _eastern_offset_hours(instant)
    local = instant + timedelta(hours=offset)
    base = local.strftime("%Y-%m-%dT%H:%M:%S")
    if local.microsecond:
        base += ".%06d" % local.microsecond
    sign = "+" if offset >= 0 else "-"
    return "%s%s%02d:00" % (base, sign, abs(offset))


def local_date_of(instant: datetime) -> str:
    offset = _eastern_offset_hours(instant)
    return (instant + timedelta(hours=offset)).date().isoformat()


def parse_local_date(text) -> date:
    """Parse a strict YYYY-MM-DD local calendar date."""
    if not isinstance(text, str):
        raise ValueError("date must be a YYYY-MM-DD string")
    value = date.fromisoformat(text)
    if value.isoformat() != text:
        raise ValueError("date must be YYYY-MM-DD")
    return value


def _err(code: str, message: str, field: Optional[str] = None) -> Dict[str, str]:
    body: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


class _Refusal(Exception):
    """A refused request; carries the error envelope and changes no state."""

    def __init__(self, payload: Dict[str, str]):
        super().__init__(payload["error"]["message"])
        self.payload = payload


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class Site(BaseModel):
    site_code: SiteCode = Field(description="Peer-issued park site code.")
    display_name: str = Field(description="Public site name.")
    site_type: Literal["trailhead", "campground_day_use"] = Field(
        description="trailhead or campground_day_use."
    )
    managing_unit: str = Field(description="Managing park unit.")
    time_zone: str = Field(
        default=TIME_ZONE,
        description="Local time zone for all notice dates and times.",
    )


class Notice(BaseModel):
    notice_id: str = Field(description="Stable ranger-minted identifier PN-######.")
    current_revision: int = Field(default=1, ge=1, description="Latest revision number.")
    site_code: SiteCode = Field(description="Site the notice addresses.")
    category: CategoryCode = Field(description="One of the five alert categories.")
    title: str = Field(description="Short public-safe notice title.")
    summary: str = Field(description="One-sentence public summary.")
    detail: str = Field(description="Full notice text, preserved as supplied.")
    required_action: Optional[str] = Field(
        default=None, description="Instruction the organizer carries into outing notes."
    )
    affected_feature: str = Field(description="Descriptive locator within the site.")
    effective_from: str = Field(description="Inclusive local start date YYYY-MM-DD.")
    effective_to: Optional[str] = Field(
        default=None, description="Inclusive local end date; null means open-ended."
    )
    issued_at: str = Field(description="Issue instant with America/New_York offset.")
    issued_by: str = Field(default=ACTOR, description="Issuing authority.")
    authority_note: str = Field(description="Basis for the notice.")
    supersedes_notice_id: Optional[str] = Field(
        default=None, description="Earlier notice this record replaced."
    )
    superseded_by_notice_id: Optional[str] = Field(
        default=None, description="Replacement notice that retired this record."
    )
    superseded_at: Optional[str] = Field(
        default=None, description="Instant the supersede action was recorded."
    )
    withdrawn_at: Optional[str] = Field(
        default=None, description="Instant the notice stopped applying."
    )
    withdrawal_reason: Optional[str] = Field(
        default=None, description="Reason supplied for withdrawal."
    )


class NoticeRevision(BaseModel):
    revision_key: str = Field(description="Key of the form PN-######-R#.")
    notice_id: str = Field(description="Notice this revision belongs to.")
    revision: int = Field(ge=1, description="Revision number, starting at 1.")
    site_code: SiteCode = Field(description="Site code at this revision.")
    category: CategoryCode = Field(description="Category at this revision.")
    title: str = Field(description="Title at this revision.")
    summary: str = Field(description="Summary at this revision.")
    detail: str = Field(description="Detail text at this revision.")
    required_action: Optional[str] = Field(
        default=None, description="Required action at this revision."
    )
    affected_feature: str = Field(description="Affected feature at this revision.")
    effective_from: str = Field(description="Inclusive local start date at this revision.")
    effective_to: Optional[str] = Field(
        default=None, description="Inclusive local end date; null for open-ended."
    )
    issued_at: str = Field(description="Issue instant recorded at this revision.")
    issued_by: str = Field(description="Issuing authority at this revision.")
    authority_note: str = Field(description="Authority basis at this revision.")
    recorded_at: str = Field(description="Instant this revision was recorded.")
    correction_reason: Optional[str] = Field(
        default=None, description="Reason supplied for a correction; null on revision 1."
    )


class NoticeEvent(BaseModel):
    event_id: str = Field(description="Stable event identifier EV-######.")
    notice_id: str = Field(description="Notice affected by the event.")
    event_type: EventTypeCode = Field(
        description="issued, corrected, superseded or withdrawn."
    )
    occurred_at: str = Field(description="ISO-8601 instant with America/New_York offset.")
    actor: str = Field(default=ACTOR, description="Acting authority.")
    reason: Optional[str] = Field(default=None, description="Reason for the event.")
    related_notice_id: Optional[str] = Field(
        default=None, description="Replacement notice id on a superseded event."
    )
    revision: Optional[int] = Field(
        default=None, description="Notice revision associated with the event."
    )


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------
def _seed_sites() -> Dict[str, Site]:
    rows = [
        Site(
            site_code="SLATE_ROCK",
            display_name="Slate Rock Trailhead",
            site_type="trailhead",
            managing_unit="Blue Ridge foothills unit",
            time_zone=TIME_ZONE,
        ),
        Site(
            site_code="TURKEY_CREEK",
            display_name="Turkey Creek Campground day-use area",
            site_type="campground_day_use",
            managing_unit="Blue Ridge foothills unit",
            time_zone=TIME_ZONE,
        ),
    ]
    return {row.site_code: row for row in rows}


def _seed_notices() -> Dict[str, Notice]:
    notice = Notice(
        notice_id="PN-000001",
        current_revision=1,
        site_code="TURKEY_CREEK",
        category="WILDLIFE",
        title="Bear activity in day-use area",
        summary="Black bear activity reported around the Turkey Creek day-use area.",
        detail=(
            "<p>Bear sightings near the day-use parking loop; food storage required.</p>"
        ),
        required_action="Travel in a group of four or more and store all food.",
        affected_feature="Turkey Creek day-use area",
        effective_from="2026-07-15",
        effective_to="2026-08-15",
        issued_at="2026-07-14T09:15:00-04:00",
        issued_by=ACTOR,
        authority_note="bear activity report",
    )
    return {notice.notice_id: notice}


def _seed_revisions() -> Dict[str, NoticeRevision]:
    row = NoticeRevision(
        revision_key="PN-000001-R1",
        notice_id="PN-000001",
        revision=1,
        site_code="TURKEY_CREEK",
        category="WILDLIFE",
        title="Bear activity in day-use area",
        summary="Black bear activity reported around the Turkey Creek day-use area.",
        detail=(
            "<p>Bear sightings near the day-use parking loop; food storage required.</p>"
        ),
        required_action="Travel in a group of four or more and store all food.",
        affected_feature="Turkey Creek day-use area",
        effective_from="2026-07-15",
        effective_to="2026-08-15",
        issued_at="2026-07-14T09:15:00-04:00",
        issued_by=ACTOR,
        authority_note="bear activity report",
        recorded_at="2026-07-14T09:15:00-04:00",
        correction_reason=None,
    )
    return {row.revision_key: row}


def _seed_events() -> Dict[str, NoticeEvent]:
    row = NoticeEvent(
        event_id="EV-000001",
        notice_id="PN-000001",
        event_type="issued",
        occurred_at="2026-07-14T09:15:00-04:00",
        actor=ACTOR,
        reason="bear activity report",
        related_notice_id=None,
        revision=1,
    )
    return {row.event_id: row}


class ParkNoticesState(BaseModel):
    current_time: str = Field(
        default="2026-07-20T13:00:00+00:00",
        description="Desk clock instant, ISO-8601 with offset.",
    )
    time_zone: str = Field(default=TIME_ZONE, description="Local time zone.")
    sites: Dict[str, Site] = Field(
        default_factory=_seed_sites, description="Site mirror keyed by site_code."
    )
    notices: Dict[str, Notice] = Field(
        default_factory=_seed_notices, description="Notices keyed by notice_id."
    )
    notice_revisions: Dict[str, NoticeRevision] = Field(
        default_factory=_seed_revisions,
        description="Immutable notice revisions keyed by revision_key.",
    )
    notice_events: Dict[str, NoticeEvent] = Field(
        default_factory=_seed_events, description="Append-only notice events keyed by event_id."
    )
    notice_seq: int = Field(default=1, ge=0, description="Last issued notice number.")
    event_seq: int = Field(default=1, ge=0, description="Last appended event number.")


DATABASE_SCHEMA = [Site, Notice, NoticeRevision, NoticeEvent, ParkNoticesState]


AUTHORING_POLICY = {
    "seed": ["/sites", "/notices", "/notice_revisions", "/notice_events"],
    "advance": [],
    "protected": [
        "/notices/*/notice_id",
        "/notice_revisions/*/revision_key",
        "/notice_events/*/event_id",
        "/sites/*/site_code",
    ],
    "collections": {
        "/notices": {
            "key": "notice_id",
            "counter": "/notice_seq",
            "counter_prefix": "PN-",
            "counter_offset": 0,
        },
        "/notice_events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "EV-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the notice register."""
    sites = after.get("sites") or {}
    notices = after.get("notices") or {}
    revisions = after.get("notice_revisions") or {}
    events = after.get("notice_events") or {}

    for notice_id, notice in notices.items():
        if notice.get("notice_id") != notice_id:
            raise ValueError(
                "notice %s: field notice_id must equal its key %s; got %s"
                % (notice_id, notice_id, notice.get("notice_id"))
            )
        if notice.get("site_code") not in sites:
            raise ValueError(
                "notice %s: field site_code %s is not a known site; accepted values are %s"
                % (notice_id, notice.get("site_code"), ", ".join(sorted(sites)))
            )
        for link in ("supersedes_notice_id", "superseded_by_notice_id"):
            ref = notice.get(link)
            if ref is not None and ref not in notices:
                raise ValueError(
                    "notice %s: field %s points at %s, which is not an existing notice"
                    % (notice_id, link, ref)
                )
        start = notice.get("effective_from")
        end = notice.get("effective_to")
        if not start:
            raise ValueError(
                "notice %s: field effective_from must be a YYYY-MM-DD date" % notice_id
            )
        if end is not None and str(end) < str(start):
            raise ValueError(
                "notice %s: field effective_to %s is before effective_from %s"
                % (notice_id, end, start)
            )

    for key, revision in revisions.items():
        if revision.get("notice_id") not in notices:
            raise ValueError(
                "notice revision %s: field notice_id %s is not an existing notice"
                % (key, revision.get("notice_id"))
            )
    for key, event in events.items():
        if event.get("notice_id") not in notices:
            raise ValueError(
                "notice event %s: field notice_id %s is not an existing notice"
                % (key, event.get("notice_id"))
            )

    previous_revisions = before.get("notice_revisions") or {}
    for key, revision in previous_revisions.items():
        if revisions.get(key) != revision:
            raise ValueError(
                "notice revision %s: revisions are immutable and may not be edited or removed"
                % key
            )
    previous_events = before.get("notice_events") or {}
    for key, event in previous_events.items():
        if events.get(key) != event:
            raise ValueError(
                "notice event %s: events are append-only and may not be edited or removed"
                % key
            )
    for notice_id, notice in (before.get("notices") or {}).items():
        current = notices.get(notice_id)
        if current is None:
            raise ValueError(
                "notice %s: notices are never deleted; keep the record and withdraw it instead"
                % notice_id
            )
        for field_name in ("withdrawn_at", "superseded_at"):
            old_value = notice.get(field_name)
            if old_value is not None and current.get(field_name) != old_value:
                raise ValueError(
                    "notice %s: field %s is a committed retirement record and may not be changed"
                    % (notice_id, field_name)
                )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class ParkNotices:
    """The park ranger's dated notice and alert register."""

    def __init__(self, config: dict):
        self.config = ParkNoticesState(**config)

    # -- clock ------------------------------------------------------------
    def _now(self) -> datetime:
        return parse_instant(self.config.current_time)

    # -- history lookups --------------------------------------------------
    def _notice_revisions(self, notice_id: str) -> List[NoticeRevision]:
        rows = [
            row
            for row in self.config.notice_revisions.values()
            if row.notice_id == notice_id
        ]
        rows.sort(key=lambda row: row.revision)
        return rows

    def _notice_events(self, notice_id: str) -> List[NoticeEvent]:
        rows = [
            row for row in self.config.notice_events.values() if row.notice_id == notice_id
        ]
        rows.sort(key=lambda row: row.event_id)
        return rows

    # -- derived notice facts --------------------------------------------
    def _effective_through(self, notice: Notice) -> Optional[str]:
        through = notice.effective_to
        if notice.superseded_by_notice_id:
            replacement = self.config.notices.get(notice.superseded_by_notice_id)
            if replacement is not None:
                try:
                    cut = (
                        parse_local_date(replacement.effective_from) - timedelta(days=1)
                    ).isoformat()
                except (ValueError, TypeError):
                    cut = None
                if cut is not None and (through is None or cut < through):
                    through = cut
        return through

    def _retired_at(self, notice: Notice) -> Optional[str]:
        if notice.withdrawn_at is not None:
            return notice.withdrawn_at
        return notice.superseded_at

    def _standing(self, notice: Notice) -> str:
        now = self._now()
        if notice.withdrawn_at is not None:
            try:
                if now >= parse_instant(notice.withdrawn_at):
                    return "withdrawn"
            except (ValueError, TypeError):
                return "withdrawn"
        if notice.superseded_at is not None:
            try:
                if now >= parse_instant(notice.superseded_at):
                    return "superseded"
            except (ValueError, TypeError):
                return "superseded"
        today = local_date_of(now)
        if today < notice.effective_from:
            return "scheduled"
        through = self._effective_through(notice)
        if through is None or today <= through:
            return "in_effect"
        return "expired"

    def _window(self, notice: Notice):
        start = parse_local_date(notice.effective_from)
        through = self._effective_through(notice)
        end = parse_local_date(through) if through is not None else None
        return start, end

    def _withdrawn_date(self, notice: Notice) -> Optional[str]:
        """Local date the notice stopped applying, or None when it was never withdrawn."""
        if notice.withdrawn_at is None:
            return None
        try:
            return local_date_of(parse_instant(notice.withdrawn_at))
        except (ValueError, TypeError):
            # An unreadable withdrawal instant can never be treated as applicable.
            return "0000-01-01"

    def _applies_on(self, notice: Notice, target: date) -> bool:
        """True when the notice's own cut window covers target and it was not withdrawn earlier.

        A supersession is already reflected in the derived effective_through, so only the
        withdrawal instant adds an extra cut here.
        """
        start, end = self._window(notice)
        if target < start:
            return False
        if end is not None and target > end:
            return False
        withdrawn_date = self._withdrawn_date(notice)
        if withdrawn_date is not None and target.isoformat() > withdrawn_date:
            return False
        return True

    def _overlaps(
        self, notice: Notice, start: Optional[date], end: Optional[date]
    ) -> bool:
        window_start, window_end = self._window(notice)
        if end is not None and window_start > end:
            return False
        if start is not None and window_end is not None and window_end < start:
            return False
        return True

    # -- id allocation ----------------------------------------------------
    def _peek_notice_id(self) -> str:
        seq = self.config.notice_seq
        while True:
            seq += 1
            candidate = "PN-%06d" % seq
            if candidate not in self.config.notices:
                return candidate

    def _peek_event_id(self, after: int = 0) -> str:
        seq = max(self.config.event_seq, after)
        while True:
            seq += 1
            candidate = "EV-%06d" % seq
            if candidate not in self.config.notice_events:
                return candidate

    def _build_event(
        self,
        event_id: str,
        notice_id: str,
        event_type: str,
        occurred_at: str,
        reason: Optional[str],
        related_notice_id: Optional[str],
        revision: Optional[int],
    ) -> NoticeEvent:
        return NoticeEvent(
            event_id=event_id,
            notice_id=notice_id,
            event_type=event_type,  # type: ignore[arg-type]
            occurred_at=occurred_at,
            actor=ACTOR,
            reason=reason,
            related_notice_id=related_notice_id,
            revision=revision,
        )

    # -- input validation -------------------------------------------------
    def _site(self, site_code) -> Site:
        if not isinstance(site_code, str) or site_code not in self.config.sites:
            raise _Refusal(
                _err(
                    "INVALID_SITE_CODE",
                    "Unknown site_code: %s." % (site_code,),
                    "site_code",
                )
            )
        return self.config.sites[site_code]

    def _category(self, category) -> str:
        if not isinstance(category, str) or category not in CATEGORY_TYPES:
            raise _Refusal(
                _err(
                    "INVALID_CATEGORY",
                    "Unknown category: %s." % (category,),
                    "category",
                )
            )
        return category

    def _notice(self, notice_id) -> Notice:
        if not isinstance(notice_id, str) or notice_id not in self.config.notices:
            raise _Refusal(
                _err(
                    "NOTICE_NOT_FOUND",
                    "No notice with notice_id %s." % (notice_id,),
                    "notice_id",
                )
            )
        return self.config.notices[notice_id]

    def _text(self, value, field: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise _Refusal(
                _err(
                    "INVALID_FIELD",
                    "Field %s is required and must be a non-empty string." % field,
                    field,
                )
            )
        return value

    def _nullable_text(self, value, field: str) -> Optional[str]:
        if value is None:
            return None
        if not isinstance(value, str):
            raise _Refusal(
                _err(
                    "INVALID_FIELD",
                    "Field %s must be a string or null." % field,
                    field,
                )
            )
        return value

    def _date(self, value, field: str) -> str:
        try:
            parse_local_date(value)
        except (ValueError, TypeError):
            raise _Refusal(
                _err(
                    "INVALID_DATE",
                    "Field %s must be a YYYY-MM-DD local date; got %s."
                    % (field, value),
                    field,
                )
            )
        return value

    def _check_window(self, start: str, end: Optional[str]) -> None:
        if end is not None and end < start:
            raise _Refusal(
                _err(
                    "INVALID_WINDOW",
                    "effective_to %s is before effective_from %s." % (end, start),
                    "effective_to",
                )
            )

    def _recorded_instant(self, value, field: str) -> str:
        try:
            instant = parse_instant(value)
        except (ValueError, TypeError):
            raise _Refusal(
                _err(
                    "INVALID_INSTANT",
                    "Field %s must be an ISO-8601 instant with a UTC offset; got %s."
                    % (field, value),
                    field,
                )
            )
        now = self._now()
        if instant > now:
            raise _Refusal(
                _err(
                    "INSTANT_IN_FUTURE",
                    "Field %s (%s) is later than the desk clock %s."
                    % (field, local_iso(instant), local_iso(now)),
                    field,
                )
            )
        return local_iso(instant)

    # -- serializers ------------------------------------------------------
    def _revision_payload(self, revision: NoticeRevision):
        return {
            "notice_id": revision.notice_id,
            "revision": revision.revision,
            "site_code": revision.site_code,
            "category": revision.category,
            "category_type": CATEGORY_TYPES[revision.category],
            "title": revision.title,
            "summary": revision.summary,
            "detail": revision.detail,
            "required_action": revision.required_action,
            "affected_feature": revision.affected_feature,
            "effective_from": revision.effective_from,
            "effective_to": revision.effective_to,
            "issued_at": revision.issued_at,
            "issued_by": revision.issued_by,
            "authority_note": revision.authority_note,
            "recorded_at": revision.recorded_at,
            "correction_reason": revision.correction_reason,
        }

    def _event_payload(self, event: NoticeEvent):
        return {
            "event_id": event.event_id,
            "notice_id": event.notice_id,
            "event_type": event.event_type,
            "occurred_at": event.occurred_at,
            "actor": event.actor,
            "reason": event.reason,
            "related_notice_id": event.related_notice_id,
            "revision": event.revision,
        }

    def _notice_payload(self, notice: Notice):
        revisions = self._notice_revisions(notice.notice_id)
        events = self._notice_events(notice.notice_id)
        return {
            "notice_id": notice.notice_id,
            "current_revision": notice.current_revision,
            "revision_count": len(revisions),
            "site_code": notice.site_code,
            "category": notice.category,
            "category_type": CATEGORY_TYPES[notice.category],
            "title": notice.title,
            "summary": notice.summary,
            "detail": notice.detail,
            "required_action": notice.required_action,
            "affected_feature": notice.affected_feature,
            "effective_from": notice.effective_from,
            "effective_to": notice.effective_to,
            "open_ended": notice.effective_to is None,
            "effective_through": self._effective_through(notice),
            "issued_at": notice.issued_at,
            "issued_by": notice.issued_by,
            "authority_note": notice.authority_note,
            "standing": self._standing(notice),
            "supersedes_notice_id": notice.supersedes_notice_id,
            "superseded_by_notice_id": notice.superseded_by_notice_id,
            "superseded_at": notice.superseded_at,
            "withdrawn_at": notice.withdrawn_at,
            "withdrawal_reason": notice.withdrawal_reason,
            "revisions": [self._revision_payload(row) for row in revisions],
            "events": [self._event_payload(row) for row in events],
        }

    def _notice_row(self, notice: Notice):
        return {
            "notice_id": notice.notice_id,
            "current_revision": notice.current_revision,
            "revision_count": len(self._notice_revisions(notice.notice_id)),
            "site_code": notice.site_code,
            "category": notice.category,
            "category_type": CATEGORY_TYPES[notice.category],
            "title": notice.title,
            "summary": notice.summary,
            "affected_feature": notice.affected_feature,
            "effective_from": notice.effective_from,
            "effective_to": notice.effective_to,
            "effective_through": self._effective_through(notice),
            "open_ended": notice.effective_to is None,
            "issued_at": notice.issued_at,
            "standing": self._standing(notice),
            "supersedes_notice_id": notice.supersedes_notice_id,
            "superseded_by_notice_id": notice.superseded_by_notice_id,
            "superseded_at": notice.superseded_at,
            "withdrawn_at": notice.withdrawn_at,
            "withdrawal_reason": notice.withdrawal_reason,
        }

    def _standing_row(self, notice: Notice, target: date):
        return {
            "notice_id": notice.notice_id,
            "current_revision": notice.current_revision,
            "revision_count": len(self._notice_revisions(notice.notice_id)),
            "category": notice.category,
            "category_type": CATEGORY_TYPES[notice.category],
            "title": notice.title,
            "summary": notice.summary,
            "affected_feature": notice.affected_feature,
            "effective_from": notice.effective_from,
            "effective_to": notice.effective_to,
            "effective_through": self._effective_through(notice),
            "open_ended": notice.effective_to is None,
            "required_action": notice.required_action,
            "standing": self._standing(notice),
            "retired_at": self._retired_at(notice),
            "in_effect_on_target_date": self._applies_on(notice, target),
            "supersedes_notice_id": notice.supersedes_notice_id,
            "superseded_by_notice_id": notice.superseded_by_notice_id,
        }

    def _install(self, candidate: ParkNoticesState) -> Optional[Dict[str, str]]:
        try:
            checked = ParkNoticesState(**candidate.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            return _err("INVALID_NOTICE", "The notice could not be recorded: %s" % exc)
        self.config = checked
        return None

    # -- write tools ------------------------------------------------------
    @tool
    def issue_notice(
        self,
        site_code: str,
        category: str,
        title: str,
        summary: str,
        detail: str,
        affected_feature: str,
        effective_from: str,
        authority_note: str,
        required_action: Optional[str] = None,
        effective_to: Optional[str] = None,
        issued_at: Optional[str] = None,
    ) -> dict:
        """Records a new dated ranger notice for one park site and alert category.

        Args:
            site_code: SLATE_ROCK or TURKEY_CREEK, from get_reference_data.
            category: TRAIL_CLOSURE, ROAD_CLOSURE, WILDLIFE, FIRE_RESTRICTION or CAMPGROUND_STATUS.
            title: short public-safe notice title.
            summary: one-sentence public summary.
            detail: full notice text; prose or markup is preserved as supplied.
            affected_feature: descriptive locator within the site.
            effective_from: inclusive local start date, YYYY-MM-DD; a future date is accepted.
            authority_note: basis for the notice, e.g. district closure order.
            required_action: instruction the organizer carries into outing notes; null when none.
            effective_to: inclusive local end date, YYYY-MM-DD; omit or pass null for open-ended.
            issued_at: issue instant with UTC offset; defaults to the desk clock and is refused if later than it.

        Returns:
            The created notice with its revision 1 and issued event, or an error envelope.
            notice_id feeds get_notice, correct_notice, supersede_notice and withdraw_notice.
        """
        try:
            self._site(site_code)
            self._category(category)
            self._text(title, "title")
            self._text(summary, "summary")
            self._text(detail, "detail")
            self._text(affected_feature, "affected_feature")
            self._text(authority_note, "authority_note")
            action = self._nullable_text(required_action, "required_action")
            start = self._date(effective_from, "effective_from")
            end = None if effective_to is None else self._date(effective_to, "effective_to")
            self._check_window(start, end)
            if issued_at is None:
                issued_local = local_iso(self._now())
            else:
                issued_local = self._recorded_instant(issued_at, "issued_at")
        except _Refusal as refusal:
            return refusal.payload

        candidate = ParkNoticesState(**self.config.model_dump())
        notice_id = self._peek_notice_id()
        event_id = self._peek_event_id()
        notice = Notice(
            notice_id=notice_id,
            current_revision=1,
            site_code=site_code,  # type: ignore[arg-type]
            category=category,  # type: ignore[arg-type]
            title=title,
            summary=summary,
            detail=detail,
            required_action=action,
            affected_feature=affected_feature,
            effective_from=start,
            effective_to=end,
            issued_at=issued_local,
            issued_by=ACTOR,
            authority_note=authority_note,
        )
        revision = NoticeRevision(
            revision_key="%s-R1" % notice_id,
            notice_id=notice_id,
            revision=1,
            site_code=notice.site_code,
            category=notice.category,
            title=title,
            summary=summary,
            detail=detail,
            required_action=action,
            affected_feature=affected_feature,
            effective_from=start,
            effective_to=end,
            issued_at=issued_local,
            issued_by=ACTOR,
            authority_note=authority_note,
            recorded_at=issued_local,
            correction_reason=None,
        )
        event = self._build_event(
            event_id, notice_id, "issued", issued_local, authority_note, None, 1
        )
        candidate.notices[notice_id] = notice
        candidate.notice_revisions[revision.revision_key] = revision
        candidate.notice_events[event_id] = event
        candidate.notice_seq = int(notice_id.split("-")[1])
        candidate.event_seq = int(event_id.split("-")[1])
        failure = self._install(candidate)
        if failure is not None:
            return failure
        return self._notice_payload(self.config.notices[notice_id])

    @tool
    def correct_notice(
        self,
        notice_id: str,
        reason: str,
        site_code: Optional[str] = None,
        category: Optional[str] = None,
        title: Optional[str] = None,
        summary: Optional[str] = None,
        detail: Optional[str] = None,
        required_action: Optional[str] = _KEEP,
        affected_feature: Optional[str] = None,
        effective_from: Optional[str] = None,
        effective_to: Optional[str] = _KEEP,
        issued_at: Optional[str] = None,
        authority_note: Optional[str] = None,
    ) -> dict:
        """Fixes a transcription or identity error on the same notice and mints revision n+1.

        Args:
            notice_id: notice to correct, from issue_notice, list_notices or get_site_standing.
            reason: why the revision is recorded; required.
            site_code: corrected site code; omit or null to keep the current value.
            category: corrected category code; omit or null to keep the current value.
            title: corrected title; omit or null to keep the current value.
            summary: corrected summary; omit or null to keep the current value.
            detail: corrected detail text; omit or null to keep the current value.
            required_action: corrected action; null clears it, omitting it (default KEEP_CURRENT)
                keeps the current value.
            affected_feature: corrected feature locator; omit or null to keep the current value.
            effective_from: corrected inclusive start date YYYY-MM-DD; omit or null to keep.
            effective_to: corrected inclusive end date YYYY-MM-DD; null makes it open-ended,
                omitting it (default KEEP_CURRENT) keeps the current value.
            issued_at: corrected issue instant with UTC offset; omit or null to keep.
            authority_note: corrected authority basis; omit or null to keep.

        Returns:
            The notice at its new operative revision with every earlier revision and event,
            or an error envelope. A withdrawn or superseded notice cannot be corrected.
        """
        try:
            notice = self._notice(notice_id)
            reason_text = self._text(reason, "reason")
            if notice.withdrawn_at is not None:
                raise _Refusal(
                    _err(
                        "NOTICE_WITHDRAWN",
                        "Notice %s was withdrawn and cannot be corrected; issue a new notice."
                        % notice.notice_id,
                        "notice_id",
                    )
                )
            if notice.superseded_by_notice_id is not None:
                raise _Refusal(
                    _err(
                        "NOTICE_ALREADY_SUPERSEDED",
                        "Notice %s is superseded by %s and cannot be corrected; correct the replacement."
                        % (notice.notice_id, notice.superseded_by_notice_id),
                        "notice_id",
                    )
                )
            new_site = (
                notice.site_code
                if site_code is None
                else self._site(site_code).site_code
            )
            new_category = (
                notice.category if category is None else self._category(category)
            )
            new_title = notice.title if title is None else self._text(title, "title")
            new_summary = (
                notice.summary if summary is None else self._text(summary, "summary")
            )
            new_detail = notice.detail if detail is None else self._text(detail, "detail")
            new_feature = (
                notice.affected_feature
                if affected_feature is None
                else self._text(affected_feature, "affected_feature")
            )
            new_authority = (
                notice.authority_note
                if authority_note is None
                else self._text(authority_note, "authority_note")
            )
            if required_action is _KEEP:
                new_action = notice.required_action
            else:
                new_action = self._nullable_text(required_action, "required_action")
            new_from = (
                notice.effective_from
                if effective_from is None
                else self._date(effective_from, "effective_from")
            )
            if effective_to is _KEEP:
                new_to = notice.effective_to
            elif effective_to is None:
                new_to = None
            else:
                new_to = self._date(effective_to, "effective_to")
            self._check_window(new_from, new_to)
            if issued_at is None:
                new_issued = notice.issued_at
            else:
                new_issued = self._recorded_instant(issued_at, "issued_at")
        except _Refusal as refusal:
            return refusal.payload

        candidate = ParkNoticesState(**self.config.model_dump())
        recorded_at = local_iso(self._now())
        number = notice.current_revision + 1
        event_id = self._peek_event_id()
        updated = Notice(
            notice_id=notice.notice_id,
            current_revision=number,
            site_code=new_site,  # type: ignore[arg-type]
            category=new_category,  # type: ignore[arg-type]
            title=new_title,
            summary=new_summary,
            detail=new_detail,
            required_action=new_action,
            affected_feature=new_feature,
            effective_from=new_from,
            effective_to=new_to,
            issued_at=new_issued,
            issued_by=notice.issued_by,
            authority_note=new_authority,
            supersedes_notice_id=notice.supersedes_notice_id,
            superseded_by_notice_id=None,
            superseded_at=None,
            withdrawn_at=None,
            withdrawal_reason=None,
        )
        revision = NoticeRevision(
            revision_key="%s-R%d" % (notice.notice_id, number),
            notice_id=notice.notice_id,
            revision=number,
            site_code=new_site,  # type: ignore[arg-type]
            category=new_category,  # type: ignore[arg-type]
            title=new_title,
            summary=new_summary,
            detail=new_detail,
            required_action=new_action,
            affected_feature=new_feature,
            effective_from=new_from,
            effective_to=new_to,
            issued_at=new_issued,
            issued_by=notice.issued_by,
            authority_note=new_authority,
            recorded_at=recorded_at,
            correction_reason=reason_text,
        )
        event = self._build_event(
            event_id, notice.notice_id, "corrected", recorded_at, reason_text, None, number
        )
        candidate.notices[notice.notice_id] = updated
        candidate.notice_revisions[revision.revision_key] = revision
        candidate.notice_events[event_id] = event
        candidate.event_seq = int(event_id.split("-")[1])
        failure = self._install(candidate)
        if failure is not None:
            return failure
        return self._notice_payload(self.config.notices[notice.notice_id])

    @tool
    def supersede_notice(
        self,
        notice_id: str,
        reason: str,
        effective_from: str,
        effective_to: Optional[str] = None,
        site_code: Optional[str] = None,
        category: Optional[str] = None,
        title: Optional[str] = None,
        summary: Optional[str] = None,
        detail: Optional[str] = None,
        required_action: Optional[str] = _KEEP,
        affected_feature: Optional[str] = None,
        authority_note: Optional[str] = None,
    ) -> dict:
        """Retires a notice whose operative fact changed by issuing a linked replacement notice.

        Args:
            notice_id: notice being replaced, from get_notice, list_notices or get_site_standing.
            reason: why the operative fact changed; recorded on the superseded event.
            effective_from: inclusive local start date of the replacement, YYYY-MM-DD.
            effective_to: inclusive local end date of the replacement; null or omitted for open-ended.
            site_code: replacement site code; omitted copies the retired notice's site.
            category: replacement category code; omitted copies the retired notice's category.
            title: replacement title; omitted copies the retired notice's title.
            summary: replacement summary; omitted copies the retired notice's summary.
            detail: replacement detail text; omitted copies the retired notice's detail.
            required_action: replacement action; null clears it, omitting it (default
                KEEP_CURRENT) copies the retired value.
            affected_feature: replacement feature locator; omitted copies the retired value.
            authority_note: authority basis for the replacement; omitted copies the retired value.

        Returns:
            The replacement notice and the retired notice, both fully readable, or an error
            envelope. The retired notice stops applying from the day before the replacement starts.
        """
        try:
            notice = self._notice(notice_id)
            reason_text = self._text(reason, "reason")
            if notice.withdrawn_at is not None:
                raise _Refusal(
                    _err(
                        "NOTICE_WITHDRAWN",
                        "Notice %s was withdrawn and cannot be superseded; issue a new notice."
                        % notice.notice_id,
                        "notice_id",
                    )
                )
            if notice.superseded_by_notice_id is not None:
                raise _Refusal(
                    _err(
                        "NOTICE_ALREADY_SUPERSEDED",
                        "Notice %s is already superseded by %s; supersede the current replacement instead."
                        % (notice.notice_id, notice.superseded_by_notice_id),
                        "notice_id",
                    )
                )
            new_site = (
                notice.site_code
                if site_code is None
                else self._site(site_code).site_code
            )
            new_category = (
                notice.category if category is None else self._category(category)
            )
            new_title = notice.title if title is None else self._text(title, "title")
            new_summary = (
                notice.summary if summary is None else self._text(summary, "summary")
            )
            new_detail = notice.detail if detail is None else self._text(detail, "detail")
            new_feature = (
                notice.affected_feature
                if affected_feature is None
                else self._text(affected_feature, "affected_feature")
            )
            new_authority = (
                notice.authority_note
                if authority_note is None
                else self._text(authority_note, "authority_note")
            )
            if required_action is _KEEP:
                new_action = notice.required_action
            else:
                new_action = self._nullable_text(required_action, "required_action")
            start = self._date(effective_from, "effective_from")
            end = None if effective_to is None else self._date(effective_to, "effective_to")
            self._check_window(start, end)
        except _Refusal as refusal:
            return refusal.payload

        candidate = ParkNoticesState(**self.config.model_dump())
        recorded_at = local_iso(self._now())
        replacement_id = self._peek_notice_id()
        issued_event_id = self._peek_event_id()
        retired_event_id = self._peek_event_id(int(issued_event_id.split("-")[1]))
        replacement = Notice(
            notice_id=replacement_id,
            current_revision=1,
            site_code=new_site,  # type: ignore[arg-type]
            category=new_category,  # type: ignore[arg-type]
            title=new_title,
            summary=new_summary,
            detail=new_detail,
            required_action=new_action,
            affected_feature=new_feature,
            effective_from=start,
            effective_to=end,
            issued_at=recorded_at,
            issued_by=ACTOR,
            authority_note=new_authority,
            supersedes_notice_id=notice.notice_id,
        )
        revision = NoticeRevision(
            revision_key="%s-R1" % replacement_id,
            notice_id=replacement_id,
            revision=1,
            site_code=replacement.site_code,
            category=replacement.category,
            title=new_title,
            summary=new_summary,
            detail=new_detail,
            required_action=new_action,
            affected_feature=new_feature,
            effective_from=start,
            effective_to=end,
            issued_at=recorded_at,
            issued_by=ACTOR,
            authority_note=new_authority,
            recorded_at=recorded_at,
            correction_reason=None,
        )
        issued_event = self._build_event(
            issued_event_id,
            replacement_id,
            "issued",
            recorded_at,
            new_authority,
            notice.notice_id,
            1,
        )
        retired = Notice(
            notice_id=notice.notice_id,
            current_revision=notice.current_revision,
            site_code=notice.site_code,
            category=notice.category,
            title=notice.title,
            summary=notice.summary,
            detail=notice.detail,
            required_action=notice.required_action,
            affected_feature=notice.affected_feature,
            effective_from=notice.effective_from,
            effective_to=notice.effective_to,
            issued_at=notice.issued_at,
            issued_by=notice.issued_by,
            authority_note=notice.authority_note,
            supersedes_notice_id=notice.supersedes_notice_id,
            superseded_by_notice_id=replacement_id,
            superseded_at=recorded_at,
            withdrawn_at=None,
            withdrawal_reason=None,
        )
        retired_event = self._build_event(
            retired_event_id,
            notice.notice_id,
            "superseded",
            recorded_at,
            reason_text,
            replacement_id,
            None,
        )
        candidate.notices[replacement_id] = replacement
        candidate.notices[notice.notice_id] = retired
        candidate.notice_revisions[revision.revision_key] = revision
        candidate.notice_events[issued_event_id] = issued_event
        candidate.notice_events[retired_event_id] = retired_event
        candidate.notice_seq = int(replacement_id.split("-")[1])
        candidate.event_seq = int(retired_event_id.split("-")[1])
        failure = self._install(candidate)
        if failure is not None:
            return failure
        return {
            "replacement": self._notice_payload(self.config.notices[replacement_id]),
            "superseded": self._notice_payload(self.config.notices[notice.notice_id]),
        }

    @tool
    def withdraw_notice(
        self,
        notice_id: str,
        reason: str,
        withdrawn_at: Optional[str] = None,
    ) -> dict:
        """Stops a notice from applying from an instant while keeping the record readable.

        Args:
            notice_id: notice to withdraw, from get_notice, list_notices or get_site_standing.
            reason: why the notice must not apply; required.
            withdrawn_at: ISO-8601 instant with UTC offset when the notice stops applying;
                defaults to the desk clock and is refused if later than it.

        Returns:
            The withdrawn notice with its full revision and event history, or an error envelope.
            A withdrawn notice cannot be revived or corrected; issue a replacement instead.
        """
        try:
            notice = self._notice(notice_id)
            reason_text = self._text(reason, "reason")
            if notice.withdrawn_at is not None:
                raise _Refusal(
                    _err(
                        "NOTICE_ALREADY_WITHDRAWN",
                        "Notice %s is already withdrawn." % notice.notice_id,
                        "notice_id",
                    )
                )
            if notice.superseded_by_notice_id is not None:
                raise _Refusal(
                    _err(
                        "NOTICE_ALREADY_SUPERSEDED",
                        "Notice %s is superseded by %s and cannot be withdrawn."
                        % (notice.notice_id, notice.superseded_by_notice_id),
                        "notice_id",
                    )
                )
            if withdrawn_at is None:
                stopped_at = local_iso(self._now())
            else:
                stopped_at = self._recorded_instant(withdrawn_at, "withdrawn_at")
        except _Refusal as refusal:
            return refusal.payload

        candidate = ParkNoticesState(**self.config.model_dump())
        event_id = self._peek_event_id()
        updated = Notice(
            notice_id=notice.notice_id,
            current_revision=notice.current_revision,
            site_code=notice.site_code,
            category=notice.category,
            title=notice.title,
            summary=notice.summary,
            detail=notice.detail,
            required_action=notice.required_action,
            affected_feature=notice.affected_feature,
            effective_from=notice.effective_from,
            effective_to=notice.effective_to,
            issued_at=notice.issued_at,
            issued_by=notice.issued_by,
            authority_note=notice.authority_note,
            supersedes_notice_id=notice.supersedes_notice_id,
            superseded_by_notice_id=None,
            superseded_at=None,
            withdrawn_at=stopped_at,
            withdrawal_reason=reason_text,
        )
        event = self._build_event(
            event_id, notice.notice_id, "withdrawn", stopped_at, reason_text, None, None
        )
        candidate.notices[notice.notice_id] = updated
        candidate.notice_events[event_id] = event
        candidate.event_seq = int(event_id.split("-")[1])
        failure = self._install(candidate)
        if failure is not None:
            return failure
        return self._notice_payload(self.config.notices[notice.notice_id])

    # -- read tools -------------------------------------------------------
    @tool
    def get_notice(self, notice_id: str) -> dict:
        """Reads one notice with its operative revision, standing and full history.

        Args:
            notice_id: notice identifier PN-######, from issue_notice, list_notices or get_site_standing.

        Returns:
            The notice with current fields, derived standing and effective_through, supersession
            and withdrawal links, and complete ordered revisions and events arrays, or an error
            envelope when the notice_id is unknown.
        """
        try:
            notice = self._notice(notice_id)
        except _Refusal as refusal:
            return refusal.payload
        return self._notice_payload(notice)

    @tool
    def list_notices(
        self,
        site_code: Optional[str] = None,
        category: Optional[str] = None,
        window_start: Optional[str] = None,
        window_end: Optional[str] = None,
        include_inactive: bool = True,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """Serves the issued-alert history, most recently issued first, paginated.

        Args:
            site_code: SLATE_ROCK or TURKEY_CREEK; omit for both sites.
            category: one of the five category codes; omit for all categories.
            window_start: inclusive local start date YYYY-MM-DD of the overlap window.
            window_end: inclusive local end date YYYY-MM-DD of the overlap window.
            include_inactive: whether expired, superseded and withdrawn notices are listed; default true.
            limit: page size from 1 to 100; default 25.
            offset: rows to skip; default 0.

        Returns:
            total, limit, offset and data rows carrying notice_id, current_revision, category,
            effective window, standing and retirement links, or an error envelope.
        """
        try:
            if site_code is not None:
                self._site(site_code)
            if category is not None:
                self._category(category)
            start = None if window_start is None else parse_local_date(
                self._date(window_start, "window_start")
            )
            end = None if window_end is None else parse_local_date(
                self._date(window_end, "window_end")
            )
            if start is not None and end is not None and end < start:
                raise _Refusal(
                    _err(
                        "INVALID_WINDOW",
                        "window_end %s is before window_start %s."
                        % (end.isoformat(), start.isoformat()),
                        "window_end",
                    )
                )
            if not isinstance(include_inactive, bool):
                raise _Refusal(
                    _err(
                        "INVALID_FIELD",
                        "Field include_inactive must be a boolean.",
                        "include_inactive",
                    )
                )
            if isinstance(limit, bool) or not isinstance(limit, int):
                raise _Refusal(
                    _err("INVALID_LIMIT", "Field limit must be an integer.", "limit")
                )
            if limit < 1 or limit > 100:
                raise _Refusal(
                    _err(
                        "INVALID_LIMIT",
                        "Field limit must be between 1 and 100; got %d." % limit,
                        "limit",
                    )
                )
            if isinstance(offset, bool) or not isinstance(offset, int):
                raise _Refusal(
                    _err("INVALID_OFFSET", "Field offset must be an integer.", "offset")
                )
            if offset < 0:
                raise _Refusal(
                    _err(
                        "INVALID_OFFSET",
                        "Field offset must be zero or greater; got %d." % offset,
                        "offset",
                    )
                )
        except _Refusal as refusal:
            return refusal.payload

        rows = []
        for notice in self.config.notices.values():
            if site_code is not None and notice.site_code != site_code:
                continue
            if category is not None and notice.category != category:
                continue
            if (start is not None or end is not None) and not self._overlaps(
                notice, start, end
            ):
                continue
            if not include_inactive and self._standing(notice) not in (
                "scheduled",
                "in_effect",
            ):
                continue
            rows.append(notice)

        def sort_key(notice: Notice):
            issued = parse_instant(notice.issued_at)
            return (issued, notice.notice_id)

        rows.sort(key=sort_key, reverse=True)
        page = rows[offset : offset + limit]
        return {
            "total": len(rows),
            "limit": limit,
            "offset": offset,
            "data": [self._notice_row(notice) for notice in page],
        }

    @tool
    def get_site_standing(
        self,
        site_code: str,
        target_date: str,
        through_date: Optional[str] = None,
    ) -> dict:
        """Answers what was in effect at one site on a target local date, closures apart from advisories.

        Args:
            site_code: SLATE_ROCK or TURKEY_CREEK, from get_reference_data.
            target_date: local calendar date to evaluate, YYYY-MM-DD; the outing date is 2026-07-25.
            through_date: optional inclusive last date of a date window, YYYY-MM-DD; omit to
                evaluate target_date alone.

        Returns:
            site_code, site_name, target_date, through_date, as_of, closure_count,
            advisory_count, plus closures and advisories lists of the notices applying on the
            target date. Rows carry notice_id, current_revision, category, affected_feature,
            effective window, required_action, standing and in_effect_on_target_date.
        """
        try:
            site = self._site(site_code)
            target = parse_local_date(self._date(target_date, "target_date"))
            if through_date is None:
                end = None
            else:
                end = parse_local_date(self._date(through_date, "through_date"))
            if end is not None and end < target:
                raise _Refusal(
                    _err(
                        "INVALID_WINDOW",
                        "through_date %s is before target_date %s."
                        % (end.isoformat(), target.isoformat()),
                        "through_date",
                    )
                )
        except _Refusal as refusal:
            return refusal.payload

        closures = []
        advisories = []
        # A single-date read evaluates the target date as both bounds of the window.
        window_end = target if end is None else end
        for notice in self.config.notices.values():
            if notice.site_code != site.site_code:
                continue
            if not self._overlaps(notice, target, window_end):
                continue
            withdrawn_date = self._withdrawn_date(notice)
            if withdrawn_date is not None and target.isoformat() > withdrawn_date:
                continue
            row = self._standing_row(notice, target)
            if CATEGORY_TYPES[notice.category] == "closure":
                closures.append(row)
            else:
                advisories.append(row)

        def sort_key(row):
            return (row["effective_from"], row["notice_id"])

        closures.sort(key=sort_key)
        advisories.sort(key=sort_key)
        return {
            "site_code": site.site_code,
            "site_name": site.display_name,
            "target_date": target.isoformat(),
            "through_date": None if end is None else end.isoformat(),
            "as_of": local_iso(self._now()),
            "closure_count": len(closures),
            "advisory_count": len(advisories),
            "closures": closures,
            "advisories": advisories,
        }

    @tool
    def get_reference_data(self) -> dict:
        """Supplies the register's site codes, alert categories, standing vocabulary and time zone.

        Returns:
            time_zone and current_time, the sites array (site_code, display_name, site_type,
            managing_unit, time_zone), the categories array (code, label, category_type), the
            standing_values array and a units note stating this register holds local dates and
            instants only.
        """
        sites = [
            {
                "site_code": site.site_code,
                "display_name": site.display_name,
                "site_type": site.site_type,
                "managing_unit": site.managing_unit,
                "time_zone": site.time_zone,
            }
            for site in self.config.sites.values()
        ]
        sites.sort(key=lambda row: SITE_CODES.index(row["site_code"]))
        categories = [
            {
                "code": code,
                "label": CATEGORY_LABELS[code],
                "category_type": CATEGORY_TYPES[code],
            }
            for code in CATEGORY_CODES
        ]
        return {
            "time_zone": self.config.time_zone,
            "current_time": local_iso(self._now()),
            "sites": sites,
            "categories": categories,
            "standing_values": list(STANDING_VALUES),
            "units": (
                "Effective windows are inclusive local calendar dates (YYYY-MM-DD); instants "
                "are ISO-8601 with America/New_York offset. This register holds no distances, "
                "elevation, temperatures, wind or drive times."
            ),
        }


TOOL_CLASS = ParkNotices
