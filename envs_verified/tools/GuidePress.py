"""GuidePress: CityMuseum's public-guide publication console.

CityMuseum's digital publications coordinator records the numbered guide versions the
exhibition editor issued in ExhibitionDesk, stages and publishes numbered visitor-guide
versions on the public exhibition page for *Working Water: Port Agnes Harbor Trades*,
supersedes or withdraws them with coded reasons, and serves the public guide page and
public revision history.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Constants / closed vocabularies
# --------------------------------------------------------------------------------------

ACTOR = "publications.coordinator@citymuseum.portagnes.mn.us"

PUBLICATION_STATUS = ["published", "superseded", "withdrawn"]
GUIDE_VERSION_STATUS = ["issued", "withdrawn"]
PAGE_STATES = ["current", "superseded", "withdrawn", "unpublished"]
EVENT_TYPES = [
    "guide_version_recorded",
    "guide_version_corrected",
    "guide_version_notice_recorded",
    "draft_created",
    "draft_updated",
    "draft_discarded",
    "published",
    "superseded",
    "withdrawn",
]

WITHDRAWAL_REASONS: List[Dict[str, str]] = [
    {"code": "attribution_corrected", "label": "Object attribution corrected"},
    {
        "code": "object_removed_from_selection",
        "label": "Object removed from the approved selection",
    },
    {"code": "loan_standing_lapsed", "label": "Loan standing lapsed"},
    {"code": "factual_error", "label": "Factual error in the guide"},
    {"code": "editorial_correction", "label": "Editorial correction"},
    {"code": "publication_mistake", "label": "Published in error"},
]
REASON_LABELS = {r["code"]: r["label"] for r in WITHDRAWAL_REASONS}


# --------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------


def _parse_instant(value: str) -> Optional[datetime]:
    """Parse an ISO-8601 instant into an aware UTC datetime, or None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_date(instant: str, tz_name: str) -> Optional[str]:
    """America/Chicago calendar date of a UTC instant (CDT, UTC-5)."""
    parsed = _parse_instant(instant)
    if parsed is None:
        return None
    # America/Chicago is UTC-5 (CDT) on the shared opening facts; derive offsets from
    # a small DST rule so the calendar date stays correct year round.
    return _chicago_date(parsed)


def _chicago_date(dt: datetime) -> str:
    """Calendar date in America/Chicago for an aware UTC datetime."""
    year = dt.year
    # US DST: second Sunday of March to first Sunday of November.
    start = _nth_sunday(year, 3, 2)
    end = _nth_sunday(year, 11, 1)
    utc_naive = dt.astimezone(timezone.utc).replace(tzinfo=None)
    offset = -5 if start <= utc_naive < end else -6
    local = utc_naive.replace(tzinfo=timezone.utc).astimezone(
        timezone(__import__("datetime").timedelta(hours=offset))
    )
    return local.strftime("%Y-%m-%d")


def _nth_sunday(year: int, month: int, n: int) -> datetime:
    first = datetime(year, month, 1)
    # weekday(): Monday=0 ... Sunday=6
    first_sunday = 1 + (6 - first.weekday()) % 7
    day = first_sunday + 7 * (n - 1)
    # DST change happens at 02:00 local (08:00 UTC during CST transition window).
    return datetime(year, month, day, 8, 0, 0)


def _error(code: str, message: str, field: Optional[str] = None, status: int = 400) -> dict:
    err: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        err["field"] = field
    err["status"] = status
    return {"success": False, "error": err}


# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------


class ObjectLabel(BaseModel):
    object_number: str = Field(description="CollectionIndex stable object identifier, carried verbatim.")
    label_title: str = Field(description="Label title as issued by the editor.")
    attribution_text: str = Field(description="Attribution wording as issued; never corrected locally.")
    credit_line: Optional[str] = Field(default=None, description="Optional credit line.")


class GuideSection(BaseModel):
    heading: str = Field(description="Section heading.")
    body: str = Field(description="Section body text.")


class ExhibitionPage(BaseModel):
    page_key: str = Field(description="Stable public slug of the page.")
    exhibition_title: str = Field(description="Public exhibition title.")
    gallery: str = Field(description="Gallery name.")
    public_path: str = Field(description="Public URL path of the exhibition guide page.")
    opens_on: str = Field(description="Opening calendar date in the page timezone.")
    closes_on: str = Field(description="Closing calendar date in the page timezone.")
    open_hours: str = Field(description="Public opening hours text.")
    timezone: str = Field(description="IANA timezone of all public dates and hours.")
    guide_freeze_on: str = Field(description="Guide freeze calendar date; audit signal only.")
    current_publication_version: Optional[int] = Field(
        default=None,
        description="Highest allocated publication version, the page concurrency token.",
    )
    published_publication_version: Optional[int] = Field(
        default=None, description="Publication version currently in status published."
    )


def _opening_pages() -> Dict[str, ExhibitionPage]:
    """The single public exhibition page that exists at open, with no publication yet."""
    return {
        "working-water": ExhibitionPage(
            page_key="working-water",
            exhibition_title="Working Water: Port Agnes Harbor Trades",
            gallery="River Gallery",
            public_path="/exhibitions/working-water/guide",
            opens_on="2026-10-03",
            closes_on="2027-01-10",
            open_hours="Tuesday-Sunday 10:00-17:00 America/Chicago",
            timezone="America/Chicago",
            guide_freeze_on="2026-09-18",
            current_publication_version=None,
            published_publication_version=None,
        )
    }


class GuideVersionRecord(BaseModel):
    guide_version_id: str = Field(description="GuidePress identifier gv_NNNN.")
    page_key: str = Field(description="Page the guide version belongs to.")
    guide_version_number: int = Field(ge=1, description="Editor's guide version number, unique per page.")
    guide_reference: str = Field(description="Opaque editor reference.")
    selection_version_number: int = Field(ge=1, description="Approved selection version number carried.")
    revision_note: str = Field(description="Editor's revision note.")
    issued_at: str = Field(description="UTC ISO-8601 instant the editor issued the guide version.")
    labels: List[ObjectLabel] = Field(default_factory=list, description="Ordered object labels.")
    sections: List[GuideSection] = Field(default_factory=list, description="Ordered guide sections.")
    guide_status: Literal["issued", "withdrawn"] = Field(default="issued", description="issued | withdrawn.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant of the editor's withdrawal notice.")
    withdrawal_note: Optional[str] = Field(default=None, description="Note recorded with the editor's notice.")


class PublicationDraft(BaseModel):
    draft_id: str = Field(description="GuidePress identifier dr_NNNN.")
    page_key: str = Field(description="Page the draft will publish to.")
    guide_version_id: str = Field(description="Guide version the draft would publish.")
    revision_note: Optional[str] = Field(default=None, description="Public revision note override, or null.")
    created_at: str = Field(description="UTC instant the draft was staged.")
    updated_at: str = Field(description="UTC instant of the last update.")


class PublicationVersion(BaseModel):
    publication_version: int = Field(ge=1, description="Sequential per page from 1.")
    page_key: str = Field(description="Page this publication version belongs to.")
    guide_version_id: str = Field(description="Guide version whose content this version published.")
    guide_version_number: int = Field(ge=1, description="Editor's guide version number at publication time.")
    selection_version_number: int = Field(ge=1, description="Approved selection version carried.")
    status: Literal["published", "superseded", "withdrawn"] = Field(description="Publication status.")
    published_at: str = Field(description="UTC instant of publication.")
    published_by: str = Field(description="Internal staff actor.")
    revision_note: str = Field(description="Public revision note.")
    supersedes_publication_version: Optional[int] = Field(
        default=None, description="Publication version this one replaced."
    )
    superseded_by: Optional[int] = Field(default=None, description="Publication version that replaced this one.")
    superseded_at: Optional[str] = Field(default=None, description="UTC instant superseded.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant of withdrawal.")
    withdrawal_reason_code: Optional[str] = Field(default=None, description="Catalog reason code.")
    withdrawal_note: Optional[str] = Field(default=None, description="Public withdrawal note.")
    content_digest: str = Field(description="SHA-256 hex of the public payload served for this version.")
    late_after_freeze: bool = Field(default=False, description="Published after the guide freeze date.")
    attention_reason: Optional[str] = Field(
        default=None, description="Set when the backing guide version was withdrawn while current."
    )


class PublicationEvent(BaseModel):
    event_id: str = Field(description="Opaque identifier ev_NNNN in append order.")
    at: str = Field(description="UTC ISO-8601 instant of the event.")
    actor: str = Field(description="Signed-in publications coordinator.")
    type: Literal[
        "guide_version_recorded",
        "guide_version_corrected",
        "guide_version_notice_recorded",
        "draft_created",
        "draft_updated",
        "draft_discarded",
        "published",
        "superseded",
        "withdrawn",
    ] = Field(description="Event type.")
    page_key: str = Field(description="Page the event concerns.")
    guide_version_id: Optional[str] = Field(default=None, description="Guide version the event concerns.")
    publication_version: Optional[int] = Field(default=None, description="Publication version the event concerns.")
    late: bool = Field(default=False, description="True on published events after the guide freeze date.")
    note: str = Field(description="Short machine-written description.")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Operator clock, UTC.")
    pages: Dict[str, ExhibitionPage] = Field(
        default_factory=_opening_pages,
        description="Exhibition pages by page_key; the working-water page exists at open.",
    )
    guide_versions: Dict[str, GuideVersionRecord] = Field(
        default_factory=dict, description="Guide version records by guide_version_id."
    )
    drafts: Dict[str, PublicationDraft] = Field(default_factory=dict, description="Open drafts by draft_id.")
    publications: Dict[str, PublicationVersion] = Field(
        default_factory=dict, description="Publication versions by 'page_key:version'."
    )
    events: List[PublicationEvent] = Field(default_factory=list, description="Append-only audit trail.")
    guide_version_seq: int = Field(default=0, description="Guide version id counter.")
    draft_seq: int = Field(default=0, description="Draft id counter.")
    event_seq: int = Field(default=0, description="Event id counter.")


DATABASE_SCHEMA = [
    ObjectLabel,
    GuideSection,
    ExhibitionPage,
    GuideVersionRecord,
    PublicationDraft,
    PublicationVersion,
    PublicationEvent,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/pages"],
    "advance": [],
    "protected": [
        "/publications",
        "/events",
        "/guide_versions",
        "/drafts",
        "/current_time",
        "/guide_version_seq",
        "/draft_seq",
        "/event_seq",
    ],
    "collections": {
        "/pages": {"key": "page_key"},
        "/guide_versions": {"key": "guide_version_id", "counter": "/guide_version_seq"},
        "/drafts": {"key": "draft_id", "counter": "/draft_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'")

    before_pages = before.get("pages") or {}
    after_pages = after.get("pages") or {}
    for key, page in after_pages.items():
        if key != page.get("page_key"):
            raise ValueError(
                f"page {key}: page_key must equal the collection key; got {page.get('page_key')!r}."
            )
        if key not in before_pages:
            continue
        old = before_pages[key]
        for field in (
            "exhibition_title",
            "gallery",
            "public_path",
            "opens_on",
            "closes_on",
            "open_hours",
            "timezone",
            "guide_freeze_on",
        ):
            if page.get(field) != old.get(field):
                raise ValueError(
                    f"page {key}.{field}: exhibition display facts are fixed; "
                    f"expected {old.get(field)!r}."
                )

    pubs = after.get("publications") or {}
    head: Dict[str, int] = {}
    published: Dict[str, List[int]] = {}
    for key, pub in pubs.items():
        page_key = pub.get("page_key")
        expected_key = f"{page_key}:{pub.get('publication_version')}"
        if key != expected_key:
            raise ValueError(
                f"publication {key}: row key must be 'page_key:publication_version'; expected {expected_key!r}."
            )
        if page_key not in after_pages:
            raise ValueError(
                f"publication {key}.page_key: no exhibition page {page_key!r}; "
                f"accepted pages: {sorted(after_pages)}."
            )
        head[page_key] = max(head.get(page_key, 0), pub.get("publication_version") or 0)
        if pub.get("status") == "published":
            published.setdefault(page_key, []).append(pub.get("publication_version"))
        code = pub.get("withdrawal_reason_code")
        if code is not None and code not in REASON_LABELS:
            raise ValueError(
                f"publication {key}.withdrawal_reason_code: unknown code {code!r}; "
                f"accepted codes: {sorted(REASON_LABELS)}."
            )

    for page_key, versions in published.items():
        if len(versions) > 1:
            raise ValueError(
                f"page {page_key}: at most one publication version may be published; "
                f"found {sorted(versions)}."
            )

    for key, page in after_pages.items():
        current = page.get("current_publication_version")
        if current is not None and current != head.get(key):
            raise ValueError(
                f"page {key}.current_publication_version: must equal the highest publication "
                f"version {head.get(key)}; got {current}."
            )
        published_version = page.get("published_publication_version")
        if published_version is not None:
            allowed = published.get(key, [])
            if allowed != [published_version]:
                raise ValueError(
                    f"page {key}.published_publication_version: {published_version} must be the "
                    f"single published publication version; found {sorted(allowed)}."
                )


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _page_size(value, maximum: int, default: int):
    if value is None:
        return default, None
    if not _is_int(value):
        return None, f"limit must be an integer between 1 and {maximum}."
    if value < 1 or value > maximum:
        return None, f"limit must be between 1 and {maximum}."
    return value, None


def _offset(value):
    if value is None:
        return 0, None
    if not _is_int(value):
        return None, "offset must be an integer of 0 or greater."
    if value < 0:
        return None, "offset must be an integer of 0 or greater."
    return value, None


class GuidePress:
    """GuidePress publication console and public exhibition page for CityMuseum."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------------

    def _now(self) -> str:
        parsed = _parse_instant(self.config.current_time)
        return _iso_utc(parsed) if parsed is not None else self.config.current_time

    def _page(self, page_key) -> Optional[ExhibitionPage]:
        if not isinstance(page_key, str):
            return None
        return self.config.pages.get(page_key)

    @staticmethod
    def _page_out(page: ExhibitionPage) -> dict:
        return {
            "page_key": page.page_key,
            "exhibition_title": page.exhibition_title,
            "gallery": page.gallery,
            "public_path": page.public_path,
            "opens_on": page.opens_on,
            "closes_on": page.closes_on,
            "open_hours": page.open_hours,
            "timezone": page.timezone,
            "guide_freeze_on": page.guide_freeze_on,
            "current_publication_version": page.current_publication_version,
            "published_publication_version": page.published_publication_version,
        }

    def _publication(self, page_key: str, version) -> Optional[PublicationVersion]:
        if not _is_int(version):
            return None
        return self.config.publications.get(f"{page_key}:{version}")

    def _backing(self, guide_version_id: str) -> List[int]:
        versions = [
            pub.publication_version
            for pub in self.config.publications.values()
            if pub.guide_version_id == guide_version_id
        ]
        return sorted(versions)

    def _page_state(self, record: GuideVersionRecord) -> str:
        backing = self._backing(record.guide_version_id)
        if not backing:
            return "unpublished"
        page = self.config.pages.get(record.page_key)
        current = page.published_publication_version if page else None
        if current is not None and current in backing:
            return "current"
        pubs = [self._publication(record.page_key, v) for v in backing]
        if any(p is not None and p.status == "superseded" for p in pubs):
            return "superseded"
        if all(p is not None and p.status == "withdrawn" for p in pubs):
            return "withdrawn"
        return "superseded"

    def _guide_version_out(self, record: GuideVersionRecord, full: bool = True) -> dict:
        out = {
            "guide_version_id": record.guide_version_id,
            "page_key": record.page_key,
            "guide_version_number": record.guide_version_number,
            "guide_reference": record.guide_reference,
            "selection_version_number": record.selection_version_number,
            "revision_note": record.revision_note,
            "issued_at": record.issued_at,
            "guide_status": record.guide_status,
            "withdrawn_at": self._gv_withdrawn_at(record),
            "withdrawal_note": self._gv_withdrawal_note(record),
            "backing_publication_versions": self._backing(record.guide_version_id),
            "page_state": self._page_state(record),
        }
        if full:
            out["labels"] = [label.model_dump() for label in record.labels]
            out["sections"] = [section.model_dump() for section in record.sections]
        return out

    def _gv_withdrawn_at(self, record: GuideVersionRecord) -> Optional[str]:
        return record.withdrawn_at

    def _gv_withdrawal_note(self, record: GuideVersionRecord) -> Optional[str]:
        return record.withdrawal_note

    def _publication_out(self, pub: PublicationVersion, full: bool = True) -> dict:
        out = {
            "publication_version": pub.publication_version,
            "page_key": pub.page_key,
            "guide_version_id": pub.guide_version_id,
            "guide_version_number": pub.guide_version_number,
            "selection_version_number": pub.selection_version_number,
            "status": pub.status,
            "published_at": pub.published_at,
            "revision_note": pub.revision_note,
            "supersedes_publication_version": pub.supersedes_publication_version,
            "superseded_by": pub.superseded_by,
            "superseded_at": pub.superseded_at,
            "withdrawn_at": pub.withdrawn_at,
            "withdrawal_reason_code": pub.withdrawal_reason_code,
            "withdrawal_note": pub.withdrawal_note,
            "late_after_freeze": pub.late_after_freeze,
            "attention_reason": pub.attention_reason,
        }
        if full:
            out["published_by"] = pub.published_by
            out["content_digest"] = pub.content_digest
            record = self.config.guide_versions.get(pub.guide_version_id)
            out["labels"] = [label.model_dump() for label in record.labels] if record else []
            out["sections"] = [section.model_dump() for section in record.sections] if record else []
        return out

    def _append_event(
        self,
        event_type: str,
        page_key: str,
        note: str,
        guide_version_id: Optional[str] = None,
        publication_version: Optional[int] = None,
        late: bool = False,
    ) -> str:
        taken = {event.event_id for event in self.config.events}
        while True:
            self.config.event_seq += 1
            event_id = f"ev_{self.config.event_seq:04d}"
            if event_id not in taken:
                break
        self.config.events.append(
            PublicationEvent(
                event_id=event_id,
                at=self._now(),
                actor=ACTOR,
                type=event_type,
                page_key=page_key,
                guide_version_id=guide_version_id,
                publication_version=publication_version,
                late=late,
                note=note,
            )
        )
        return event_id

    def _next_guide_version_id(self) -> str:
        while True:
            self.config.guide_version_seq += 1
            candidate = f"gv_{self.config.guide_version_seq:04d}"
            if candidate not in self.config.guide_versions:
                return candidate

    def _next_draft_id(self) -> str:
        while True:
            self.config.draft_seq += 1
            candidate = f"dr_{self.config.draft_seq:04d}"
            if candidate not in self.config.drafts:
                return candidate

    @staticmethod
    def _parse_labels(value) -> tuple:
        if not isinstance(value, list) or not value:
            return None, "labels must be a non-empty list of label objects."
        labels: List[ObjectLabel] = []
        allowed = {"object_number", "label_title", "attribution_text", "credit_line"}
        for index, item in enumerate(value):
            if not isinstance(item, dict):
                return None, f"labels[{index}] must be an object."
            extra = set(item) - allowed
            if extra:
                return None, f"labels[{index}] has unsupported keys: {sorted(extra)}."
            for field in ("object_number", "label_title", "attribution_text"):
                if not isinstance(item.get(field), str):
                    return None, f"labels[{index}].{field} must be a string."
            credit = item.get("credit_line")
            if credit is not None and not isinstance(credit, str):
                return None, f"labels[{index}].credit_line must be a string or null."
            labels.append(
                ObjectLabel(
                    object_number=item["object_number"],
                    label_title=item["label_title"],
                    attribution_text=item["attribution_text"],
                    credit_line=credit,
                )
            )
        return labels, None

    @staticmethod
    def _parse_sections(value) -> tuple:
        if not isinstance(value, list) or not value:
            return None, "sections must be a non-empty list of section objects."
        sections: List[GuideSection] = []
        allowed = {"heading", "body"}
        for index, item in enumerate(value):
            if not isinstance(item, dict):
                return None, f"sections[{index}] must be an object."
            extra = set(item) - allowed
            if extra:
                return None, f"sections[{index}] has unsupported keys: {sorted(extra)}."
            for field in ("heading", "body"):
                if not isinstance(item.get(field), str):
                    return None, f"sections[{index}].{field} must be a string."
            sections.append(GuideSection(heading=item["heading"], body=item["body"]))
        return sections, None

    def _is_late(self, page: ExhibitionPage, instant: str) -> bool:
        local = _local_date(instant, page.timezone)
        if local is None:
            return False
        return local > page.guide_freeze_on

    def _public_payload(self, page: ExhibitionPage, pub: PublicationVersion) -> dict:
        record = self.config.guide_versions.get(pub.guide_version_id)
        return {
            "page_key": page.page_key,
            "exhibition_title": page.exhibition_title,
            "gallery": page.gallery,
            "public_path": page.public_path,
            "opens_on": page.opens_on,
            "closes_on": page.closes_on,
            "open_hours": page.open_hours,
            "timezone": page.timezone,
            "publication_version": pub.publication_version,
            "guide_version_number": pub.guide_version_number,
            "selection_version_number": pub.selection_version_number,
            "revision_note": pub.revision_note,
            "published_at": pub.published_at,
            "labels": [label.model_dump() for label in record.labels] if record else [],
            "sections": [section.model_dump() for section in record.sections] if record else [],
        }

    @staticmethod
    def _digest(payload: dict) -> str:
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    # -- discovery reads ----------------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Read GuidePress reference data: the exhibition page fixture, closed vocabularies, reason codes and the operator clock.

        Returns:
            An object with current_time (UTC ISO-8601), timezone, guide_freeze_on, pages (each page's
            display facts plus its publication pointers), publication_status, guide_version_status
            and withdrawal_reason_codes (code plus the public label each renders).
        """
        pages = [self._page_out(page) for page in self.config.pages.values()]
        return {
            "success": True,
            "current_time": self.config.current_time,
            "timezone": "America/Chicago",
            "guide_freeze_on": "2026-09-18",
            "pages": pages,
            "publication_status": list(PUBLICATION_STATUS),
            "guide_version_status": list(GUIDE_VERSION_STATUS),
            "withdrawal_reason_codes": [dict(item) for item in WITHDRAWAL_REASONS],
        }

    @tool
    def get_exhibition_page(self, page_key: str) -> dict:
        """Read one exhibition page's display facts, publication pointers and any open publication draft.

        Args:
            page_key: Public page slug from get_reference_data, normally working-water.

        Returns:
            The page attributes plus current_publication_version (the concurrency token publish and
            withdraw must present), published_publication_version, guide_published, guide_freeze_passed
            and open_draft (null when none is staged).
        """
        if not isinstance(page_key, str):
            return _error("invalid_argument", "page_key must be a string.", "page_key")
        page = self._page(page_key)
        if page is None:
            return _error("not_found", f"No exhibition page with key {page_key}.", "page_key", 404)
        out = self._page_out(page)
        local = _local_date(self.config.current_time, page.timezone)
        out["guide_freeze_passed"] = bool(local is not None and local > page.guide_freeze_on)
        out["guide_published"] = page.published_publication_version is not None
        draft = None
        for candidate in self.config.drafts.values():
            if candidate.page_key == page_key:
                draft = self._draft_out(candidate)
                break
        out["open_draft"] = draft
        out["success"] = True
        return out

    def _draft_out(self, draft: PublicationDraft) -> dict:
        record = self.config.guide_versions.get(draft.guide_version_id)
        return {
            "draft_id": draft.draft_id,
            "page_key": draft.page_key,
            "guide_version_id": draft.guide_version_id,
            "guide_version_number": record.guide_version_number if record else None,
            "revision_note": draft.revision_note,
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
        }

    def _guide_version_by_number(self, page_key: str, number: int) -> Optional[GuideVersionRecord]:
        for record in self.config.guide_versions.values():
            if record.page_key == page_key and record.guide_version_number == number:
                return record
        return None

    def _validate_guide_fields(
        self,
        record: GuideVersionRecord,
        skip_id: Optional[str] = None,
    ) -> Optional[dict]:
        if not isinstance(record.guide_reference, str):
            return _error("invalid_argument", "guide_reference must be a string.", "guide_reference")
        if not isinstance(record.revision_note, str):
            return _error("invalid_argument", "revision_note must be a string.", "revision_note")
        if not _is_int(record.guide_version_number) or record.guide_version_number < 1:
            return _error(
                "invalid_argument",
                "guide_version_number must be an integer of 1 or greater.",
                "guide_version_number",
            )
        if not _is_int(record.selection_version_number) or record.selection_version_number < 1:
            return _error(
                "invalid_argument",
                "selection_version_number must be an integer of 1 or greater.",
                "selection_version_number",
            )
        if not record.labels:
            return _error("invalid_argument", "labels must contain at least one object label.", "labels")
        if not record.sections:
            return _error("invalid_argument", "sections must contain at least one guide section.", "sections")
        issued = _parse_instant(record.issued_at)
        if issued is None:
            return _error(
                "unprocessable",
                "issued_at must be an ISO-8601 UTC instant such as 2026-09-10T15:04:00Z.",
                "issued_at",
                422,
            )
        now = _parse_instant(self.config.current_time)
        if now is not None and issued > now:
            return _error(
                "unprocessable",
                f"issued_at {record.issued_at} is later than the operator clock {self._now()}.",
                "issued_at",
                422,
            )
        existing = self._guide_version_by_number(record.page_key, record.guide_version_number)
        if existing is not None and existing.guide_version_id != skip_id:
            return _error(
                "conflict",
                f"Guide version {record.guide_version_number} is already recorded for page "
                f"{record.page_key} as {existing.guide_version_id}.",
                "guide_version_number",
                409,
            )
        return None

    @tool
    def record_guide_version(
        self,
        page_key: str,
        guide_version_number: int,
        guide_reference: str,
        selection_version_number: int,
        revision_note: str,
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        labels: List[Dict[str, str]],
        sections: List[Dict[str, str]],
    ) -> dict:
        """Record the numbered guide version the exhibition editor issued, exactly as carried from ExhibitionDesk.

        The recorded version is the only content GuidePress may publish. Labels and sections are stored
        verbatim: GuidePress never resolves or corrects object, author, citation or loan references.

        Args:
            page_key: Page the issued guide version belongs to, normally working-water.
            guide_version_number: The editor's own number, 1 or greater and unique per page.
            guide_reference: Opaque editor reference such as ED-2026-014.
            selection_version_number: Number of the approved SelectionDesk selection version, 1 or greater.
            revision_note: The editor's revision note; the default public note of a publication from it.
            issued_at: UTC ISO-8601 instant the editor issued the version, not later than current_time.
            labels: Non-empty list of objects with object_number, label_title, attribution_text and
                optional credit_line.
            sections: Non-empty list of objects with heading and body.

        Returns:
            The stored guide version record with its guide_version_id, guide_status issued, empty
            backing_publication_versions, page_state and the publication_event_id of the audit entry.
        """
        if not isinstance(page_key, str):
            return _error("invalid_argument", "page_key must be a string.", "page_key")
        page = self._page(page_key)
        if page is None:
            return _error("not_found", f"No exhibition page with key {page_key}.", "page_key", 404)
        parsed_labels, label_error = self._parse_labels(labels)
        if label_error:
            return _error("invalid_argument", label_error, "labels")
        parsed_sections, section_error = self._parse_sections(sections)
        if section_error:
            return _error("invalid_argument", section_error, "sections")
        if not isinstance(guide_reference, str):
            return _error("invalid_argument", "guide_reference must be a string.", "guide_reference")
        if not isinstance(revision_note, str):
            return _error("invalid_argument", "revision_note must be a string.", "revision_note")
        if not isinstance(issued_at, str):
            return _error("invalid_argument", "issued_at must be a string.", "issued_at")
        if not _is_int(guide_version_number) or guide_version_number < 1:
            return _error(
                "invalid_argument",
                "guide_version_number must be an integer of 1 or greater.",
                "guide_version_number",
            )
        if not _is_int(selection_version_number) or selection_version_number < 1:
            return _error(
                "invalid_argument",
                "selection_version_number must be an integer of 1 or greater.",
                "selection_version_number",
            )
        candidate = GuideVersionRecord(
            guide_version_id="pending",
            page_key=page_key,
            guide_version_number=guide_version_number,
            guide_reference=guide_reference,
            selection_version_number=selection_version_number,
            revision_note=revision_note,
            issued_at=issued_at,
            labels=parsed_labels,
            sections=parsed_sections,
        )
        refusal = self._validate_guide_fields(candidate)
        if refusal is not None:
            return refusal
        candidate.guide_version_id = self._next_guide_version_id()
        self.config.guide_versions[candidate.guide_version_id] = candidate
        event_id = self._append_event(
            "guide_version_recorded",
            page_key,
            f"Recorded editor guide version {candidate.guide_version_number} "
            f"({candidate.guide_reference}) bound to selection version "
            f"{candidate.selection_version_number}.",
            guide_version_id=candidate.guide_version_id,
        )
        out = self._guide_version_out(candidate)
        out["success"] = True
        out["publication_event_id"] = event_id
        return out

    @tool
    def correct_guide_version(
        self,
        guide_version_id: str,
        guide_version_number: Optional[int] = None,
        guide_reference: Optional[str] = None,
        selection_version_number: Optional[int] = None,
        revision_note: Optional[str] = None,
        issued_at: Annotated[Optional[str], Field(json_schema_extra={"format": "date-time"})] = None,
        labels: Optional[List[Dict[str, str]]] = None,
        sections: Optional[List[Dict[str, str]]] = None,
    ) -> dict:
        """Correct a mis-keyed guide version record while it has never backed a publication version.

        Omitted fields keep their stored values. Once the record backs any publication version it can no
        longer be corrected; publish a later issued guide version as a superseding version instead.

        Args:
            guide_version_id: Guide version identifier from record_guide_version or list_guide_versions.
            guide_version_number: Corrected editor number, 1 or greater and unique per page.
            guide_reference: Corrected opaque editor reference.
            selection_version_number: Corrected approved selection version number, 1 or greater.
            revision_note: Corrected editor revision note.
            issued_at: Corrected UTC ISO-8601 issue instant, not later than current_time.
            labels: Complete replacement label list, same item shape as record_guide_version.
            sections: Complete replacement section list, same item shape as record_guide_version.

        Returns:
            The corrected guide version record with guide_status, backing_publication_versions,
            page_state and the publication_event_id of the correction event.
        """
        if not isinstance(guide_version_id, str):
            return _error("invalid_argument", "guide_version_id must be a string.", "guide_version_id")
        record = self.config.guide_versions.get(guide_version_id)
        if record is None:
            return _error(
                "not_found", f"No guide version with id {guide_version_id}.", "guide_version_id", 404
            )
        backing = self._backing(guide_version_id)
        if backing:
            return _error(
                "conflict",
                f"Guide version {guide_version_id} already backs publication version {backing[0]} "
                "and can no longer be corrected; publish a superseding guide version instead.",
                "guide_version_id",
                409,
            )
        candidate = record.model_copy(deep=True)
        if guide_version_number is not None:
            candidate.guide_version_number = (
                guide_version_number if _is_int(guide_version_number) else 0
            )
        if guide_reference is not None:
            candidate.guide_reference = guide_reference if isinstance(guide_reference, str) else None
        if selection_version_number is not None:
            candidate.selection_version_number = (
                selection_version_number if _is_int(selection_version_number) else 0
            )
        if revision_note is not None:
            candidate.revision_note = revision_note if isinstance(revision_note, str) else None
        if issued_at is not None:
            candidate.issued_at = issued_at if isinstance(issued_at, str) else None
        if labels is not None:
            parsed_labels, label_error = self._parse_labels(labels)
            if label_error:
                return _error("invalid_argument", label_error, "labels")
            candidate.labels = parsed_labels
        if sections is not None:
            parsed_sections, section_error = self._parse_sections(sections)
            if section_error:
                return _error("invalid_argument", section_error, "sections")
            candidate.sections = parsed_sections
        refusal = self._validate_guide_fields(candidate, skip_id=guide_version_id)
        if refusal is not None:
            return refusal
        self.config.guide_versions[guide_version_id] = candidate
        event_id = self._append_event(
            "guide_version_corrected",
            candidate.page_key,
            f"Corrected guide version {candidate.guide_version_number} ({candidate.guide_reference}) "
            "before publication.",
            guide_version_id=guide_version_id,
        )
        out = self._guide_version_out(candidate)
        out["success"] = True
        out["publication_event_id"] = event_id
        return out

    @tool
    def record_guide_version_notice(
        self,
        guide_version_id: str,
        notice: Literal["withdrawn"],
        withdrawn_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        note: str,
    ) -> dict:
        """Mirror the exhibition editor's withdrawal notice for a recorded guide version.

        A withdrawn guide version can never be published. When it backs the currently published
        publication version, that version is flagged for attention but the public page is not changed;
        the coordinator must then withdraw the publication version or publish a later issued guide version.

        Args:
            guide_version_id: Guide version the editor withdrew, from record_guide_version or list_guide_versions.
            notice: The editor's notice type; the only accepted value is withdrawn.
            withdrawn_at: UTC ISO-8601 instant of the editor's withdrawal, not before issued_at and not
                later than current_time.
            note: The editor's withdrawal note, carried verbatim.

        Returns:
            The guide version with guide_status withdrawn, withdrawn_at, withdrawal_note, its page_state,
            flagged_publication_version and attention_reason when a current publication was flagged, plus
            publication_event_id.
        """
        if not isinstance(guide_version_id, str):
            return _error("invalid_argument", "guide_version_id must be a string.", "guide_version_id")
        if notice != "withdrawn":
            return _error(
                "invalid_argument",
                "notice must be 'withdrawn'; it is the only notice GuidePress records.",
                "notice",
            )
        record = self.config.guide_versions.get(guide_version_id)
        if record is None:
            return _error(
                "not_found", f"No guide version with id {guide_version_id}.", "guide_version_id", 404
            )
        if record.guide_status == "withdrawn":
            return _error(
                "conflict",
                f"Guide version {guide_version_id} is already withdrawn.",
                "guide_version_id",
                409,
            )
        if not isinstance(note, str):
            return _error("invalid_argument", "note must be a string.", "note")
        at = _parse_instant(withdrawn_at) if isinstance(withdrawn_at, str) else None
        if at is None:
            return _error(
                "unprocessable",
                "withdrawn_at must be an ISO-8601 UTC instant such as 2026-09-28T16:00:00Z.",
                "withdrawn_at",
                422,
            )
        issued = _parse_instant(record.issued_at)
        now = _parse_instant(self.config.current_time)
        if issued is not None and at < issued:
            return _error(
                "unprocessable",
                f"withdrawn_at {withdrawn_at} is earlier than the guide version's issued_at "
                f"{record.issued_at}.",
                "withdrawn_at",
                422,
            )
        if now is not None and at > now:
            return _error(
                "unprocessable",
                f"withdrawn_at {withdrawn_at} is later than the operator clock {self._now()}.",
                "withdrawn_at",
                422,
            )
        candidate = record.model_copy(deep=True)
        candidate.guide_status = "withdrawn"
        candidate.withdrawn_at = _iso_utc(at)
        candidate.withdrawal_note = note
        self.config.guide_versions[guide_version_id] = candidate
        page = self.config.pages.get(candidate.page_key)
        flagged: Optional[int] = None
        attention: Optional[str] = None
        if page is not None and page.published_publication_version is not None:
            current = self._publication(candidate.page_key, page.published_publication_version)
            if current is not None and current.guide_version_id == guide_version_id:
                current.attention_reason = (
                    f"Backing guide version {guide_version_id} withdrawn by the editor on "
                    f"{candidate.withdrawn_at}."
                )
                flagged = current.publication_version
                attention = current.attention_reason
        if flagged is not None:
            summary = (
                f"Editor withdrew guide version {candidate.guide_version_number}; publication version "
                f"{flagged} flagged for attention."
            )
        else:
            summary = (
                f"Editor withdrew guide version {candidate.guide_version_number}; "
                "no publication affected."
            )
        event_id = self._append_event(
            "guide_version_notice_recorded",
            candidate.page_key,
            summary,
            guide_version_id=guide_version_id,
            publication_version=flagged,
        )
        return {
            "success": True,
            "guide_version_id": guide_version_id,
            "guide_version_number": candidate.guide_version_number,
            "guide_status": candidate.guide_status,
            "withdrawn_at": candidate.withdrawn_at,
            "withdrawal_note": candidate.withdrawal_note,
            "page_state": self._page_state(candidate),
            "flagged_publication_version": flagged,
            "attention_reason": attention,
            "publication_event_id": event_id,
        }

    @tool
    def get_guide_version(self, guide_version_id: str) -> dict:
        """Read one recorded guide version with its eligibility and page standing.

        Args:
            guide_version_id: Guide version identifier from record_guide_version or list_guide_versions.

        Returns:
            The stored record with labels and sections, guide_status, withdrawn fields,
            backing_publication_versions and the derived page_state (current, superseded, withdrawn
            or unpublished).
        """
        if not isinstance(guide_version_id, str):
            return _error("invalid_argument", "guide_version_id must be a string.", "guide_version_id")
        record = self.config.guide_versions.get(guide_version_id)
        if record is None:
            return _error(
                "not_found", f"No guide version with id {guide_version_id}.", "guide_version_id", 404
            )
        out = self._guide_version_out(record)
        out["success"] = True
        return out

    @tool
    def list_guide_versions(
        self,
        page_key: str,
        guide_status: Optional[Literal["issued", "withdrawn"]] = None,
        page_state: Optional[Literal["current", "superseded", "withdrawn", "unpublished"]] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List a page's recorded guide versions by number with their status and page standing.

        Args:
            page_key: Page whose guide versions are listed, normally working-water.
            guide_status: Optional filter, issued or withdrawn.
            page_state: Optional filter, current, superseded, withdrawn or unpublished.
            limit: Page size 1-100; defaults to 100.
            offset: Number of matching guide versions to skip; defaults to 0.

        Returns:
            An envelope with total, limit, offset and items ordered by guide_version_number ascending;
            each item omits labels and sections and carries backing_publication_versions and page_state.
        """
        if not isinstance(page_key, str):
            return _error("invalid_argument", "page_key must be a string.", "page_key")
        if self._page(page_key) is None:
            return _error("not_found", f"No exhibition page with key {page_key}.", "page_key", 404)
        if guide_status is not None and guide_status not in GUIDE_VERSION_STATUS:
            return _error(
                "invalid_argument",
                f"guide_status must be one of {GUIDE_VERSION_STATUS}.",
                "guide_status",
            )
        if page_state is not None and page_state not in PAGE_STATES:
            return _error(
                "invalid_argument", f"page_state must be one of {PAGE_STATES}.", "page_state"
            )
        size, size_error = _page_size(limit, 100, 100)
        if size_error:
            return _error("invalid_argument", size_error, "limit")
        start, start_error = _offset(offset)
        if start_error:
            return _error("invalid_argument", start_error, "offset")
        records = sorted(
            (
                record
                for record in self.config.guide_versions.values()
                if record.page_key == page_key
            ),
            key=lambda record: record.guide_version_number,
        )
        items = []
        for record in records:
            summary = self._guide_version_out(record, full=False)
            if guide_status is not None and summary["guide_status"] != guide_status:
                continue
            if page_state is not None and summary["page_state"] != page_state:
                continue
            items.append(summary)
        return {
            "success": True,
            "total": len(items),
            "limit": size,
            "offset": start,
            "items": items[start : start + size],
        }

    @tool
    def create_publication_draft(
        self,
        page_key: str,
        guide_version_id: str,
        revision_note: Optional[str] = None,
    ) -> dict:
        """Stage a publicly invisible publication intent for one issued guide version.

        At most one open draft per page. Nothing staged appears in any public projection until it is
        published and numbered.

        Args:
            page_key: Page to publish to, normally working-water.
            guide_version_id: Issued guide version the draft would publish.
            revision_note: Public-safe revision note override; omit or null to use the guide version's
                own revision_note at publish time.

        Returns:
            The draft with draft_id, page_key, guide_version_id, guide_version_number, revision_note,
            created_at, updated_at and publication_event_id.
        """
        if not isinstance(page_key, str):
            return _error("invalid_argument", "page_key must be a string.", "page_key")
        page = self._page(page_key)
        if page is None:
            return _error("not_found", f"No exhibition page with key {page_key}.", "page_key", 404)
        if not isinstance(guide_version_id, str):
            return _error("invalid_argument", "guide_version_id must be a string.", "guide_version_id")
        record = self.config.guide_versions.get(guide_version_id)
        if record is None or record.page_key != page_key:
            return _error(
                "not_found",
                f"No guide version {guide_version_id} recorded for page {page_key}.",
                "guide_version_id",
                404,
            )
        if revision_note is not None and not isinstance(revision_note, str):
            return _error("invalid_argument", "revision_note must be a string or null.", "revision_note")
        if record.guide_status != "issued":
            return _error(
                "conflict",
                f"Guide version {guide_version_id} is {record.guide_status} and cannot be staged for "
                "publication.",
                "guide_version_id",
                409,
            )
        if page.published_publication_version is not None:
            current = self._publication(page_key, page.published_publication_version)
            if current is not None and current.guide_version_id == guide_version_id:
                return _error(
                    "conflict",
                    f"Guide version {guide_version_id} already backs the currently published "
                    f"publication version {current.publication_version}.",
                    "guide_version_id",
                    409,
                )
        for existing in self.config.drafts.values():
            if existing.page_key == page_key:
                return _error(
                    "conflict",
                    f"Page {page_key} already has open draft {existing.draft_id}; update or discard it "
                    "first.",
                    "page_key",
                    409,
                )
        now = self._now()
        draft = PublicationDraft(
            draft_id=self._next_draft_id(),
            page_key=page_key,
            guide_version_id=guide_version_id,
            revision_note=revision_note,
            created_at=now,
            updated_at=now,
        )
        self.config.drafts[draft.draft_id] = draft
        event_id = self._append_event(
            "draft_created",
            page_key,
            f"Staged draft {draft.draft_id} to publish guide version {record.guide_version_number}.",
            guide_version_id=guide_version_id,
        )
        out = self._draft_out(draft)
        out["success"] = True
        out["publication_event_id"] = event_id
        return out

    @tool
    def update_publication_draft(
        self,
        draft_id: str,
        guide_version_id: Optional[str] = None,
        revision_note: Optional[str] = None,
        clear_revision_note: Optional[bool] = None,
    ) -> dict:
        """Re-target or re-note an unsent publication draft.

        Supply guide_version_id to publish a different issued guide version, revision_note to replace the
        stored public revision note, and/or clear_revision_note true to drop the stored override so the
        guide version's own note applies. Omitted arguments keep their stored values, so re-targeting
        never changes public-facing text. At least one of the three arguments must be supplied. Drafts
        never reach the public projection.

        Args:
            draft_id: Open draft from create_publication_draft or get_exhibition_page.
            guide_version_id: Issued guide version to publish instead; omit to keep the current target.
            revision_note: Replacement public revision note; omit to keep the stored override.
            clear_revision_note: True removes the stored override so the guide version's own
                revision_note applies at publish time; omit to keep the stored override.

        Returns:
            The updated draft with draft_id, page_key, guide_version_id, guide_version_number,
            revision_note, created_at, updated_at and publication_event_id.
        """
        if not isinstance(draft_id, str):
            return _error("invalid_argument", "draft_id must be a string.", "draft_id")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            return _error("not_found", f"No open draft with id {draft_id}.", "draft_id", 404)
        if clear_revision_note is not None and not isinstance(clear_revision_note, bool):
            return _error(
                "invalid_argument",
                "clear_revision_note must be true or null.",
                "clear_revision_note",
            )
        if guide_version_id is None and revision_note is None and not clear_revision_note:
            return _error(
                "invalid_argument",
                "Supply guide_version_id, revision_note and/or clear_revision_note true; none was "
                "provided.",
                "guide_version_id",
            )
        if revision_note is not None and clear_revision_note:
            return _error(
                "invalid_argument",
                "Supply revision_note or clear_revision_note true, not both.",
                "revision_note",
            )
        page = self.config.pages.get(draft.page_key)
        if page is None:
            return _error("not_found", f"No exhibition page with key {draft.page_key}.", "page_key", 404)
        candidate = draft.model_copy(deep=True)
        if guide_version_id is not None:
            if not isinstance(guide_version_id, str):
                return _error(
                    "invalid_argument", "guide_version_id must be a string.", "guide_version_id"
                )
            record = self.config.guide_versions.get(guide_version_id)
            if record is None or record.page_key != draft.page_key:
                return _error(
                    "not_found",
                    f"No guide version {guide_version_id} recorded for page {draft.page_key}.",
                    "guide_version_id",
                    404,
                )
            if record.guide_status != "issued":
                return _error(
                    "conflict",
                    f"Guide version {guide_version_id} is {record.guide_status} and cannot be staged "
                    "for publication.",
                    "guide_version_id",
                    409,
                )
            if page.published_publication_version is not None:
                current = self._publication(draft.page_key, page.published_publication_version)
                if current is not None and current.guide_version_id == guide_version_id:
                    return _error(
                        "conflict",
                        f"Guide version {guide_version_id} already backs the currently published "
                        f"publication version {current.publication_version}.",
                        "guide_version_id",
                        409,
                    )
            candidate.guide_version_id = guide_version_id
        if revision_note is not None:
            if not isinstance(revision_note, str):
                return _error(
                    "invalid_argument", "revision_note must be a string or null.", "revision_note"
                )
            candidate.revision_note = revision_note
        if clear_revision_note:
            candidate.revision_note = None
        candidate.updated_at = self._now()
        self.config.drafts[draft_id] = candidate
        event_id = self._append_event(
            "draft_updated",
            candidate.page_key,
            f"Updated draft {draft_id} to guide version {candidate.guide_version_id}.",
            guide_version_id=candidate.guide_version_id,
        )
        out = self._draft_out(candidate)
        out["success"] = True
        out["publication_event_id"] = event_id
        return out

    @tool
    def discard_publication_draft(self, draft_id: str) -> dict:
        """Abandon an unsent publication draft, leaving no public trace.

        Args:
            draft_id: Open draft from create_publication_draft or get_exhibition_page.

        Returns:
            An object with draft_id, page_key, discarded true and the publication_event_id of the audit
            entry; no publication version is allocated and no public projection changes.
        """
        if not isinstance(draft_id, str):
            return _error("invalid_argument", "draft_id must be a string.", "draft_id")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            return _error("not_found", f"No open draft with id {draft_id}.", "draft_id", 404)
        del self.config.drafts[draft_id]
        event_id = self._append_event(
            "draft_discarded",
            draft.page_key,
            f"Discarded draft {draft_id} targeting guide version {draft.guide_version_id}.",
            guide_version_id=draft.guide_version_id,
        )
        return {
            "success": True,
            "draft_id": draft_id,
            "page_key": draft.page_key,
            "discarded": True,
            "publication_event_id": event_id,
        }

    @tool
    def publish_guide_version(
        self,
        page_key: str,
        expected_current_publication_version: Optional[int],
        guide_version_id: Optional[str] = None,
        draft_id: Optional[str] = None,
        revision_note: Optional[str] = None,
    ) -> dict:
        """Publish one issued guide version as the page's next numbered visitor-guide version.

        This is the only way content reaches the public page. The previously published version is marked
        superseded in the same call; version numbers are never reused. A stale expected token, a
        withdrawn guide version, or republishing the guide version already on display is refused and
        leaves all state, including any open draft, unchanged.

        Args:
            page_key: Page to publish to, normally working-water.
            expected_current_publication_version: The page's current_publication_version from
                get_exhibition_page; null for a first publication. A stale value returns version_mismatch.
            guide_version_id: Issued guide version to publish; supply this or draft_id, not both.
            draft_id: Open draft whose guide version and note to publish; the draft is consumed on
                success.
            revision_note: Public revision note for this publication; overrides the draft's, then the
                guide version's note.

        Returns:
            The new publication version with publication_version, guide_version_number,
            selection_version_number, status, published_at, revision_note, supersession and withdrawal
            links, content_digest, late_after_freeze, page_current_publication_version and
            publication_event_ids.
        """
        if not isinstance(page_key, str):
            return _error("invalid_argument", "page_key must be a string.", "page_key")
        page = self._page(page_key)
        if page is None:
            return _error("not_found", f"No exhibition page with key {page_key}.", "page_key", 404)
        if expected_current_publication_version is not None and not _is_int(
            expected_current_publication_version
        ):
            return _error(
                "invalid_argument",
                "expected_current_publication_version must be an integer or null.",
                "expected_current_publication_version",
            )
        if (guide_version_id is None) == (draft_id is None):
            return _error(
                "invalid_argument",
                "Supply exactly one of guide_version_id or draft_id.",
                "guide_version_id" if guide_version_id is None else "draft_id",
            )
        if revision_note is not None and not isinstance(revision_note, str):
            return _error("invalid_argument", "revision_note must be a string or null.", "revision_note")
        draft: Optional[PublicationDraft] = None
        if draft_id is not None:
            if not isinstance(draft_id, str):
                return _error("invalid_argument", "draft_id must be a string.", "draft_id")
            draft = self.config.drafts.get(draft_id)
            if draft is None:
                return _error("not_found", f"No open draft with id {draft_id}.", "draft_id", 404)
            if draft.page_key != page_key:
                return _error(
                    "not_found",
                    f"Draft {draft_id} belongs to page {draft.page_key}, not {page_key}.",
                    "draft_id",
                    404,
                )
            target_id = draft.guide_version_id
        else:
            if not isinstance(guide_version_id, str):
                return _error(
                    "invalid_argument", "guide_version_id must be a string.", "guide_version_id"
                )
            target_id = guide_version_id
        record = self.config.guide_versions.get(target_id)
        if record is None or record.page_key != page_key:
            return _error(
                "not_found",
                f"No guide version {target_id} recorded for page {page_key}.",
                "guide_version_id",
                404,
            )
        if expected_current_publication_version != page.current_publication_version:
            return _error(
                "version_mismatch",
                f"Expected current publication version "
                f"{expected_current_publication_version} but the page is at "
                f"{page.current_publication_version}; re-read the page and retry.",
                "expected_current_publication_version",
                409,
            )
        if record.guide_status != "issued":
            return _error(
                "conflict",
                f"Guide version {target_id} is {record.guide_status} and cannot be published; publish a "
                "later issued guide version instead.",
                "guide_version_id",
                409,
            )
        previous: Optional[PublicationVersion] = None
        if page.published_publication_version is not None:
            previous = self._publication(page_key, page.published_publication_version)
            if previous is not None and previous.guide_version_id == target_id:
                return _error(
                    "conflict",
                    f"Guide version {target_id} already backs the currently published publication "
                    f"version {previous.publication_version}; publishing it again would change nothing.",
                    "guide_version_id",
                    409,
                )
        if revision_note is not None:
            note = revision_note
        elif draft is not None and draft.revision_note is not None:
            note = draft.revision_note
        else:
            note = record.revision_note
        head = page.current_publication_version or 0
        new_version = head + 1
        while self._publication(page_key, new_version) is not None:
            new_version += 1
        now = self._now()
        late = self._is_late(page, now)
        pub = PublicationVersion(
            publication_version=new_version,
            page_key=page_key,
            guide_version_id=target_id,
            guide_version_number=record.guide_version_number,
            selection_version_number=record.selection_version_number,
            status="published",
            published_at=now,
            published_by=ACTOR,
            revision_note=note,
            supersedes_publication_version=(
                previous.publication_version if previous is not None else None
            ),
            superseded_by=None,
            superseded_at=None,
            withdrawn_at=None,
            withdrawal_reason_code=None,
            withdrawal_note=None,
            content_digest=self._digest(
                {
                    "page_key": page.page_key,
                    "exhibition_title": page.exhibition_title,
                    "gallery": page.gallery,
                    "public_path": page.public_path,
                    "opens_on": page.opens_on,
                    "closes_on": page.closes_on,
                    "open_hours": page.open_hours,
                    "timezone": page.timezone,
                    "publication_version": new_version,
                    "guide_version_number": record.guide_version_number,
                    "selection_version_number": record.selection_version_number,
                    "revision_note": note,
                    "published_at": now,
                    "labels": [label.model_dump() for label in record.labels],
                    "sections": [section.model_dump() for section in record.sections],
                }
            ),
            late_after_freeze=late,
            attention_reason=None,
        )
        event_ids: List[str] = []
        if previous is not None:
            previous.status = "superseded"
            previous.superseded_by = new_version
            previous.superseded_at = now
        self.config.publications[f"{page_key}:{new_version}"] = pub
        page.current_publication_version = new_version
        page.published_publication_version = new_version
        if previous is not None:
            event_ids.append(
                self._append_event(
                    "superseded",
                    page_key,
                    f"Publication version {previous.publication_version} superseded by "
                    f"publication version {new_version}.",
                    guide_version_id=previous.guide_version_id,
                    publication_version=previous.publication_version,
                )
            )
        event_ids.append(
            self._append_event(
                "published",
                page_key,
                f"Published guide version {record.guide_version_number} as publication version "
                f"{new_version}" + (" after the guide freeze." if late else "."),
                guide_version_id=target_id,
                publication_version=new_version,
                late=late,
            )
        )
        if draft is not None:
            self.config.drafts.pop(draft.draft_id, None)
        out = self._publication_out(pub, full=False)
        out["content_digest"] = pub.content_digest
        out["page_current_publication_version"] = page.current_publication_version
        out["publication_event_ids"] = event_ids
        out["success"] = True
        return out

    @tool
    def withdraw_publication_version(
        self,
        page_key: str,
        publication_version: int,
        expected_current_publication_version: int,
        withdrawal_reason_code: Literal[
            "attribution_corrected",
            "object_removed_from_selection",
            "loan_standing_lapsed",
            "factual_error",
            "editorial_correction",
            "publication_mistake",
        ],
        withdrawal_note: str,
    ) -> dict:
        """Withdraw the page's current published guide version with a coded reason.

        The public page then serves a withdrawal notice with no labels, while the version stays in the
        public revision history. Withdrawal is terminal for that version: recovery is always a forward
        publication of an issued guide version as the next number.

        Args:
            page_key: Page whose current version is withdrawn, normally working-water.
            publication_version: The version to withdraw; must equal published_publication_version from
                get_exhibition_page.
            expected_current_publication_version: The page's current_publication_version from
                get_exhibition_page; a stale value returns version_mismatch.
            withdrawal_reason_code: Catalog code from get_reference_data, such as attribution_corrected
                or factual_error.
            withdrawal_note: Public-facing withdrawal note shown with the reason label.

        Returns:
            The withdrawn version with status withdrawn, withdrawn_at, withdrawal_reason_code and label,
            withdrawal_note, superseded_by, page_published_publication_version null and
            publication_event_id.
        """
        if not isinstance(page_key, str):
            return _error("invalid_argument", "page_key must be a string.", "page_key")
        page = self._page(page_key)
        if page is None:
            return _error("not_found", f"No exhibition page with key {page_key}.", "page_key", 404)
        if not _is_int(publication_version):
            return _error(
                "invalid_argument", "publication_version must be an integer.", "publication_version"
            )
        if not _is_int(expected_current_publication_version):
            return _error(
                "invalid_argument",
                "expected_current_publication_version must be an integer.",
                "expected_current_publication_version",
            )
        if withdrawal_reason_code not in REASON_LABELS:
            return _error(
                "invalid_argument",
                f"withdrawal_reason_code must be one of {sorted(REASON_LABELS)}.",
                "withdrawal_reason_code",
            )
        if not isinstance(withdrawal_note, str) or not withdrawal_note.strip():
            return _error(
                "invalid_argument",
                "withdrawal_note must be a non-empty public-facing note.",
                "withdrawal_note",
            )
        pub = self._publication(page_key, publication_version)
        if pub is None:
            return _error(
                "not_found",
                f"No publication version {publication_version} on page {page_key}.",
                "publication_version",
                404,
            )
        if expected_current_publication_version != page.current_publication_version:
            return _error(
                "version_mismatch",
                f"Expected current publication version {expected_current_publication_version} but the "
                f"page is at {page.current_publication_version}; re-read the page and retry.",
                "expected_current_publication_version",
                409,
            )
        if page.published_publication_version != pub.publication_version or pub.status != "published":
            return _error(
                "conflict",
                f"Publication version {pub.publication_version} is {pub.status}, not the page's current "
                "published version; only the current published version can be withdrawn.",
                "publication_version",
                409,
            )
        candidate = pub.model_copy(deep=True)
        candidate.status = "withdrawn"
        candidate.withdrawn_at = self._now()
        candidate.withdrawal_reason_code = withdrawal_reason_code
        candidate.withdrawal_note = withdrawal_note
        self.config.publications[f"{page_key}:{candidate.publication_version}"] = candidate
        page.published_publication_version = None
        event_id = self._append_event(
            "withdrawn",
            page_key,
            f"Withdrew publication version {candidate.publication_version} "
            f"({REASON_LABELS[withdrawal_reason_code]}).",
            guide_version_id=candidate.guide_version_id,
            publication_version=candidate.publication_version,
        )
        return {
            "success": True,
            "publication_version": candidate.publication_version,
            "page_key": page_key,
            "guide_version_number": candidate.guide_version_number,
            "status": candidate.status,
            "published_at": candidate.published_at,
            "withdrawn_at": candidate.withdrawn_at,
            "withdrawal_reason_code": candidate.withdrawal_reason_code,
            "withdrawal_reason_label": REASON_LABELS[withdrawal_reason_code],
            "withdrawal_note": candidate.withdrawal_note,
            "superseded_by": candidate.superseded_by,
            "page_published_publication_version": page.published_publication_version,
            "publication_event_id": event_id,
        }

    @tool
    def get_publication_version(self, page_key: str, publication_version: int) -> dict:
        """Read one publication version internally with its links, digest, freeze flag and attention flag.

        Args:
            page_key: Page the version belongs to, normally working-water.
            publication_version: Number from list_publication_versions or publish_guide_version.

        Returns:
            The full internal record including published_by, content_digest,
            supersedes_publication_version, superseded_by, superseded_at, withdrawal fields,
            late_after_freeze, attention_reason and the labels and sections served by that version.
        """
        if not isinstance(page_key, str):
            return _error("invalid_argument", "page_key must be a string.", "page_key")
        if self._page(page_key) is None:
            return _error("not_found", f"No exhibition page with key {page_key}.", "page_key", 404)
        if not _is_int(publication_version):
            return _error(
                "invalid_argument", "publication_version must be an integer.", "publication_version"
            )
        pub = self._publication(page_key, publication_version)
        if pub is None:
            return _error(
                "not_found",
                f"No publication version {publication_version} on page {page_key}.",
                "publication_version",
                404,
            )
        out = self._publication_out(pub)
        out["success"] = True
        return out

    @tool
    def list_publication_versions(
        self,
        page_key: str,
        status: Optional[Literal["published", "superseded", "withdrawn"]] = None,
        guide_version_id: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List the page's publication versions newest first with their statuses and supersession links.

        Args:
            page_key: Page whose versions are listed, normally working-water.
            status: Optional filter, published, superseded or withdrawn.
            guide_version_id: Optional filter to versions published from one guide version.
            limit: Page size 1-100; defaults to 100.
            offset: Number of matching versions to skip; defaults to 0.

        Returns:
            An envelope with total, limit, offset and items ordered by publication_version descending;
            each item omits labels, sections and digest.
        """
        if not isinstance(page_key, str):
            return _error("invalid_argument", "page_key must be a string.", "page_key")
        if self._page(page_key) is None:
            return _error("not_found", f"No exhibition page with key {page_key}.", "page_key", 404)
        if status is not None and status not in PUBLICATION_STATUS:
            return _error(
                "invalid_argument", f"status must be one of {PUBLICATION_STATUS}.", "status"
            )
        size, size_error = _page_size(limit, 100, 100)
        if size_error:
            return _error("invalid_argument", size_error, "limit")
        start, start_error = _offset(offset)
        if start_error:
            return _error("invalid_argument", start_error, "offset")
        rows = sorted(
            (
                pub
                for pub in self.config.publications.values()
                if pub.page_key == page_key
            ),
            key=lambda pub: pub.publication_version,
            reverse=True,
        )
        items = []
        for pub in rows:
            if status is not None and pub.status != status:
                continue
            if guide_version_id is not None and pub.guide_version_id != guide_version_id:
                continue
            items.append(self._publication_out(pub, full=False))
        return {
            "success": True,
            "total": len(items),
            "limit": size,
            "offset": start,
            "items": items[start : start + size],
        }

    @tool
    def get_public_guide(self, page_key: str) -> dict:
        """Serve the public exhibition page: the current guide's labels and sections, or an honest notice.

        Public-safe projection derived on every read. Never returns drafts, staff identities, internal
        ids, digests, attention flags or events.

        Args:
            page_key: Public page slug, normally working-water.

        Returns:
            The exhibition title, gallery, public path, dates, hours and timezone with status published
            (current_publication_version, current_guide_version_number, selection_version_number,
            revision_note, published_at, labels, sections), withdrawn (withdrawal notice and empty
            labels) or no_guide_published.
        """
        if not isinstance(page_key, str):
            return _error("invalid_argument", "page_key must be a string.", "page_key")
        page = self._page(page_key)
        if page is None:
            return _error("not_found", f"No exhibition page with key {page_key}.", "page_key", 404)
        base = {
            "success": True,
            "page_key": page.page_key,
            "exhibition_title": page.exhibition_title,
            "gallery": page.gallery,
            "public_path": page.public_path,
            "opens_on": page.opens_on,
            "closes_on": page.closes_on,
            "open_hours": page.open_hours,
            "timezone": page.timezone,
        }
        if page.published_publication_version is not None:
            pub = self._publication(page_key, page.published_publication_version)
            if pub is not None and pub.status == "published":
                record = self.config.guide_versions.get(pub.guide_version_id)
                base.update(
                    {
                        "status": "published",
                        "current_publication_version": pub.publication_version,
                        "current_guide_version_number": pub.guide_version_number,
                        "selection_version_number": pub.selection_version_number,
                        "revision_note": pub.revision_note,
                        "published_at": pub.published_at,
                        "withdrawal": None,
                        "labels": (
                            [label.model_dump() for label in record.labels] if record else []
                        ),
                        "sections": (
                            [section.model_dump() for section in record.sections] if record else []
                        ),
                    }
                )
                return base
        head = (
            self._publication(page_key, page.current_publication_version)
            if page.current_publication_version is not None
            else None
        )
        if head is not None and head.status == "withdrawn":
            base.update(
                {
                    "status": "withdrawn",
                    "current_publication_version": head.publication_version,
                    "current_guide_version_number": None,
                    "selection_version_number": None,
                    "revision_note": None,
                    "published_at": None,
                    "withdrawal": {
                        "publication_version": head.publication_version,
                        "withdrawn_at": head.withdrawn_at,
                        "reason_label": REASON_LABELS.get(head.withdrawal_reason_code or "", None),
                        "note": head.withdrawal_note,
                    },
                    "labels": [],
                    "sections": [],
                }
            )
            return base
        base.update(
            {
                "status": "no_guide_published",
                "current_publication_version": page.current_publication_version,
                "current_guide_version_number": None,
                "selection_version_number": None,
                "revision_note": None,
                "published_at": None,
                "withdrawal": None,
                "labels": [],
                "sections": [],
            }
        )
        return base

    @tool
    def get_public_revision_history(
        self,
        page_key: str,
        skip: Optional[int] = None,
        limit: Optional[int] = None,
    ) -> dict:
        """Serve the public revision history of the exhibition guide, newest first.

        Public-safe projection: every published version with its status, revision note and any
        withdrawal notice. Drafts, internal ids, digests, attention flags and events never appear.

        Args:
            page_key: Public page slug, normally working-water.
            skip: Number of newest versions to skip; defaults to 0.
            limit: Page size 1-1000; defaults to 100 and is capped at 1000.

        Returns:
            A collection envelope with total, skip, limit and items ordered by publication_version
            descending, each with publication_version, guide_version_number, selection_version_number,
            status, published_at, revision_note, superseded_by, withdrawn_at, withdrawal_reason_label
            and withdrawal_note.
        """
        if not isinstance(page_key, str):
            return _error("invalid_argument", "page_key must be a string.", "page_key")
        if self._page(page_key) is None:
            return _error("not_found", f"No exhibition page with key {page_key}.", "page_key", 404)
        size, size_error = _page_size(limit, 1000, 100)
        if size_error:
            return _error("invalid_argument", size_error, "limit")
        start, start_error = _offset(skip)
        if start_error:
            return _error("invalid_argument", start_error, "skip")
        rows = sorted(
            (
                pub
                for pub in self.config.publications.values()
                if pub.page_key == page_key
            ),
            key=lambda pub: pub.publication_version,
            reverse=True,
        )
        items = []
        for pub in rows:
            items.append(
                {
                    "publication_version": pub.publication_version,
                    "guide_version_number": pub.guide_version_number,
                    "selection_version_number": pub.selection_version_number,
                    "status": pub.status,
                    "published_at": pub.published_at,
                    "revision_note": pub.revision_note,
                    "superseded_by": pub.superseded_by,
                    "withdrawn_at": pub.withdrawn_at,
                    "withdrawal_reason_label": REASON_LABELS.get(
                        pub.withdrawal_reason_code or "", None
                    ),
                    "withdrawal_note": pub.withdrawal_note,
                }
            )
        return {
            "success": True,
            "total": len(items),
            "skip": start,
            "limit": size,
            "items": items[start : start + size],
        }

    @tool
    def list_publication_events(
        self,
        page_key: str,
        publication_version: Optional[int] = None,
        type: Optional[
            Literal[
                "guide_version_recorded",
                "guide_version_corrected",
                "guide_version_notice_recorded",
                "draft_created",
                "draft_updated",
                "draft_discarded",
                "published",
                "superseded",
                "withdrawn",
            ]
        ] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List the internal append-only audit trail for a page, oldest first.

        Internal only; never part of any public projection.

        Args:
            page_key: Page whose audit trail is listed, normally working-water.
            publication_version: Optional filter to events about one publication version.
            type: Optional filter to one event type, such as published, superseded or withdrawn.
            limit: Page size 1-200; defaults to 200.
            offset: Number of matching events to skip; defaults to 0.

        Returns:
            An envelope with total, limit, offset and items ordered by event_id ascending, each with
            event_id, at, actor, type, page_key, guide_version_id, publication_version, late and note.
        """
        if not isinstance(page_key, str):
            return _error("invalid_argument", "page_key must be a string.", "page_key")
        if self._page(page_key) is None:
            return _error("not_found", f"No exhibition page with key {page_key}.", "page_key", 404)
        if type is not None and type not in EVENT_TYPES:
            return _error("invalid_argument", f"type must be one of {EVENT_TYPES}.", "type")
        if publication_version is not None and not _is_int(publication_version):
            return _error(
                "invalid_argument", "publication_version must be an integer.", "publication_version"
            )
        size, size_error = _page_size(limit, 200, 200)
        if size_error:
            return _error("invalid_argument", size_error, "limit")
        start, start_error = _offset(offset)
        if start_error:
            return _error("invalid_argument", start_error, "offset")
        items = []
        for event in self.config.events:
            if event.page_key != page_key:
                continue
            if publication_version is not None and event.publication_version != publication_version:
                continue
            if type is not None and event.type != type:
                continue
            items.append(event.model_dump())
        return {
            "success": True,
            "total": len(items),
            "limit": size,
            "offset": start,
            "items": items[start : start + size],
        }


TOOL_CLASS = GuidePress
