"""ExhibitionDesk — the exhibition editor's label-and-guide desk at CityMuseum, Port Agnes."""

from datetime import datetime, timedelta, timezone
import functools
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

SUPERSESSION_REASON_CODES = [
    "ATTRIBUTION_CORRECTED",
    "LOAN_STANDING_CHANGED",
    "SELECTION_VERSION_SUPERSEDED",
    "OBJECT_ADDED",
    "OBJECT_REMOVED",
    "GALLERY_SECTION_CHANGED",
    "EDITORIAL_CORRECTION",
]

WITHDRAWAL_REASON_CODES = [
    "ISSUED_IN_ERROR",
    "CITED_WRONG_SELECTION_VERSION",
    "SELECTION_RELEASE_WITHDRAWN",
    "OBJECT_NOT_ON_DISPLAY",
    "SUPERSEDED_BEFORE_PUBLICATION",
]

SELECTION_STANDING_VALUES = ["current", "superseded", "withdrawn", "evidence_stale"]
RELEASE_STATUS_VALUES = ["released", "withdrawn"]
LOAN_STANDING_VALUES = ["approved", "pending", "refused", "withdrawn"]
DRAFT_STATUS_VALUES = ["open", "issued", "discarded"]
GUIDE_VERSION_STATUS_VALUES = ["issued", "superseded", "withdrawn"]
READINESS_BLOCKER_CODES = [
    "SELECTION_NOT_CITABLE",
    "MISSING_LABEL",
    "MISSING_INTERPRETIVE_TEXT",
    "MISSING_SOURCE_LINE",
    "MISSING_SECTION",
    "MISSING_GUIDE_TITLE",
]
EVENT_TYPES = [
    "selection_version_recorded",
    "selection_standing_recorded",
    "draft_started",
    "draft_updated",
    "draft_discarded",
    "label_written",
    "label_updated",
    "section_written",
    "section_updated",
    "section_removed",
    "guide_version_issued",
    "guide_version_withdrawn",
]

OPENING_TIME_UTC = "2026-07-20T14:00:00+00:00"


# --------------------------------------------------------------------------- time helpers


def _nth_sunday(year: int, month: int, n: int) -> int:
    """Day-of-month of the n-th Sunday in a month."""
    first = datetime(year, month, 1, tzinfo=timezone.utc)
    return 1 + (6 - first.weekday()) % 7 + 7 * (n - 1)


def _is_dst(dt_utc: datetime) -> bool:
    """America/Chicago daylight saving rule (US rules, 2007 onward)."""
    year = dt_utc.year
    start = datetime(year, 3, _nth_sunday(year, 3, 2), 8, 0, tzinfo=timezone.utc)
    end = datetime(year, 11, _nth_sunday(year, 11, 1), 7, 0, tzinfo=timezone.utc)
    return start <= dt_utc < end


def _parse_iso(value: str) -> datetime:
    text = str(value).strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _to_local(dt_utc: datetime) -> datetime:
    offset = -5 if _is_dst(dt_utc) else -6
    return dt_utc.astimezone(timezone(timedelta(hours=offset)))


def _blank(value: Optional[str]) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def _as_int(value: object) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


class _DeskError(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def to_dict(self) -> Dict[str, object]:
        body: Dict[str, object] = {"code": self.code, "message": self.message}
        if self.field is not None:
            body["field"] = self.field
        return {"error": body}


# --------------------------------------------------------------------------- state models


class ExhibitionContext(BaseModel):
    exhibition_reference: Optional[str] = Field(
        default=None, description="Fixed by the first accepted selection handoff; null before it."
    )
    title: str = Field(default="Working Water: Port Agnes Harbor Trades", description="Exhibition title.")
    gallery_name: str = Field(default="River Gallery", description="Gallery printed on every guide version.")
    opens_on: str = Field(default="2026-10-03", description="Opening date printed on every guide version.")
    closes_on: str = Field(default="2027-01-10", description="Closing date printed on every guide version.")
    guide_freeze_on: str = Field(default="2026-09-18", description="Last local date expected for the printed guide.")
    timezone: str = Field(default="America/Chicago", description="Desk time zone.")
    museum_open_hours: str = Field(default="Tue-Sun 10:00-17:00", description="Reference context for guide copy.")
    next_draft_number: int = Field(default=1, description="Counter consumed by start_guide_draft.")
    next_guide_version_number: int = Field(default=1, description="Counter consumed by issue_guide_version.")


class SelectionItem(BaseModel):
    item_id: str = Field(description="SelectionDesk item identifier, copied verbatim.")
    object_number: str = Field(description="Stable museum object identifier.")
    attribution_version: int = Field(description="CollectionIndex attribution version the curator relied on.")
    display_order: int = Field(description="Curatorial ordering of the item.")
    gallery_section_code: str = Field(description="Gallery section code taken as given from upstream.")
    selection_role_code: str = Field(description="Curatorial role code taken as given from upstream.")
    label_note: Optional[str] = Field(default=None, description="Curatorial note for the label writer.")
    citation_check_reference: Optional[str] = Field(default=None, description="SourceArchive citation check.")
    library_work_id: Optional[str] = Field(default=None, description="LibraryCatalog work identifier.")
    library_author_id: Optional[str] = Field(default=None, description="LibraryCatalog author identifier.")
    library_edition_id: Optional[str] = Field(default=None, description="LibraryCatalog edition identifier.")
    loan_reference: Optional[str] = Field(default=None, description="LoanDesk loan reference.")
    loan_standing: Literal["approved", "pending", "refused", "withdrawn"] = Field(
        description="LoanDesk standing carried on the handoff; only 'approved' is accepted."
    )
    credit_line_required: bool = Field(description="True when the lender credit line is contractual.")
    object_name: str = Field(description="Object name, copied verbatim.")
    title: str = Field(description="Object title, copied verbatim.")
    maker: Optional[str] = Field(default=None, description="Maker attribution, copied verbatim.")
    attribution_qualifier: Optional[str] = Field(default=None, description="Qualifier such as 'attributed to'.")
    date_display: str = Field(description="Display date, copied verbatim.")
    place_name: Optional[str] = Field(default=None, description="Place of production.")
    culture_or_period: Optional[str] = Field(default=None, description="Culture or period.")
    production: Optional[str] = Field(default=None, description="Production statement.")
    materials_and_technique: Optional[str] = Field(default=None, description="Materials and technique.")
    dimensions: Optional[str] = Field(default=None, description="Dimensions string, never converted.")
    credit_line: Optional[str] = Field(default=None, description="Credit line, rendered verbatim.")
    rights_statement_uri: str = Field(description="RightsStatements.org URI, never assigned here.")
    ownership_basis: str = Field(description="Ownership basis, copied verbatim.")
    department_code: str = Field(description="Collection department code.")


class SelectionVersionRecord(BaseModel):
    record_key: str = Field(description="Internal key selection_reference::vN.")
    selection_reference: str = Field(description="SelectionDesk selection identifier.")
    version_number: int = Field(description="Curator's numbered selection version.")
    release_reference: str = Field(description="Release identifier minted by SelectionDesk.")
    release_status: Literal["released", "withdrawn"] = Field(description="Release state declared at handoff.")
    exhibition_reference: str = Field(description="Exhibition the release belongs to.")
    approved_at: Optional[str] = Field(default=None, description="Upstream approval instant as given.")
    rationale: Optional[str] = Field(default=None, description="Curatorial rationale from the handoff.")
    standing: Literal["current", "superseded", "withdrawn", "evidence_stale"] = Field(
        default="current", description="Only 'current' makes the version citable."
    )
    read_number: int = Field(description="Local read sequence for this selection_reference.")
    read_at: str = Field(description="When the editor recorded this read, America/Chicago with offset.")
    recorded_at: str = Field(description="Creation stamp, same instant as read_at.")
    standing_read_at: Optional[str] = Field(default=None, description="When a later standing was recorded.")
    items: List[SelectionItem] = Field(description="Frozen selection items, verbatim from the handoff.")


class ObjectLabel(BaseModel):
    label_id: str = Field(description="LBL-000N local identifier.")
    draft_reference: str = Field(description="Owning draft.")
    object_number: str = Field(description="Copied object identifier.")
    attribution_version: int = Field(description="Copied attribution version.")
    display_order: int = Field(description="Order of the label in the guide.")
    is_featured: bool = Field(default=False, description="Editorial featured flag.")
    label_heading: Optional[str] = Field(default=None, description="Optional editorial headline.")
    interpretive_text: Optional[str] = Field(default=None, description="Editorial body copy.")
    source_line: Optional[str] = Field(default=None, description="Editorial rendering of the cited source.")
    object_name: str = Field(description="Copied object name.")
    title: str = Field(description="Copied object title.")
    maker: Optional[str] = Field(default=None, description="Copied maker attribution.")
    attribution_qualifier: Optional[str] = Field(default=None, description="Copied attribution qualifier.")
    date_display: str = Field(description="Copied display date.")
    place_name: Optional[str] = Field(default=None, description="Copied place of production.")
    culture_or_period: Optional[str] = Field(default=None, description="Copied culture or period.")
    production: Optional[str] = Field(default=None, description="Copied production statement.")
    materials_and_technique: Optional[str] = Field(default=None, description="Copied materials and technique.")
    dimensions: Optional[str] = Field(default=None, description="Copied dimensions string.")
    credit_line: Optional[str] = Field(default=None, description="Copied credit line.")
    rights_statement_uri: str = Field(description="Copied rights statement URI.")
    loan_reference: Optional[str] = Field(default=None, description="Copied loan reference.")
    loan_standing: Literal["approved", "pending", "refused", "withdrawn"] = Field(
        description="Copied loan standing."
    )
    gallery_section_code: str = Field(description="Copied gallery section code.")
    selection_role_code: str = Field(description="Copied selection role code.")
    citation_check_reference: Optional[str] = Field(default=None, description="Copied citation check reference.")
    library_work_id: Optional[str] = Field(default=None, description="Copied library work identifier.")
    library_author_id: Optional[str] = Field(default=None, description="Copied library author identifier.")
    library_edition_id: Optional[str] = Field(default=None, description="Copied library edition identifier.")


class GuideSection(BaseModel):
    section_id: str = Field(description="SEC-000N local identifier.")
    draft_reference: str = Field(description="Owning draft.")
    gallery_section_code: str = Field(description="Section code taken from the bound selection items.")
    heading: str = Field(description="Editorial section heading.")
    body: str = Field(description="Editorial section narrative.")
    display_order: int = Field(description="Order of the panel.")


class GuideDraft(BaseModel):
    draft_reference: str = Field(description="DRAFT-000N local identifier.")
    exhibition_reference: str = Field(description="Copied from the bound selection version.")
    selection_reference: str = Field(description="Bound selection identifier.")
    selection_version_number: int = Field(description="Bound selection version number.")
    release_reference: str = Field(description="Release identifier of the bound selection version.")
    guide_title: Optional[str] = Field(default=None, description="Editorial front-matter title.")
    guide_subtitle: Optional[str] = Field(default=None, description="Editorial front-matter subtitle.")
    introduction: Optional[str] = Field(default=None, description="Editorial overview panel text.")
    supersedes_guide_version: Optional[int] = Field(default=None, description="Guide version this draft replaces.")
    supersession_reason_code: Optional[str] = Field(default=None, description="Reason code for the replacement.")
    status: Literal["open", "issued", "discarded"] = Field(default="open", description="Draft status.")
    created_at: str = Field(description="America/Chicago instant with offset.")
    updated_at: str = Field(description="Refreshed by every draft, label or section write.")
    issued_guide_version: Optional[int] = Field(default=None, description="Guide version issued from this draft.")


class GuideVersion(BaseModel):
    guide_version_number: int = Field(description="Monotonic guide version number, never reused.")
    exhibition_reference: str = Field(description="Copied from the bound selection version.")
    gallery_name: str = Field(description="Rendered from the exhibition context at issue.")
    opens_on: str = Field(description="Rendered from the exhibition context at issue.")
    closes_on: str = Field(description="Rendered from the exhibition context at issue.")
    guide_title: str = Field(description="Frozen front-matter title.")
    guide_subtitle: Optional[str] = Field(default=None, description="Frozen front-matter subtitle.")
    introduction: Optional[str] = Field(default=None, description="Frozen overview text.")
    selection_reference: str = Field(description="Selection the version is bound to.")
    selection_version_number: int = Field(description="Selection version the labels were written from.")
    release_reference: str = Field(description="Release active when the version was issued.")
    issued_at: str = Field(description="Issue instant, America/Chicago with offset.")
    issued_at_utc: str = Field(description="The same instant in UTC.")
    issued_after_freeze: bool = Field(description="True when the local issue date is later than the freeze date.")
    status: Literal["issued", "superseded", "withdrawn"] = Field(description="Guide version status.")
    supersedes_version: Optional[int] = Field(default=None, description="Guide version this one replaces.")
    supersession_reason_code: Optional[str] = Field(default=None, description="Reason code for the replacement.")
    superseded_by_version: Optional[int] = Field(default=None, description="Set when a later version replaces this.")
    withdrawal_reason_code: Optional[str] = Field(default=None, description="Coded retraction reason.")
    withdrawn_at: Optional[str] = Field(default=None, description="Withdrawal instant.")
    selection_standing: Literal["current", "superseded", "withdrawn", "evidence_stale"] = Field(
        description="Standing of the cited selection version as last read upstream."
    )
    label_count: int = Field(description="Number of frozen labels.")
    section_count: int = Field(description="Number of frozen sections.")
    labels: List[ObjectLabel] = Field(description="Immutable label snapshots.")
    sections: List[GuideSection] = Field(description="Immutable section snapshots.")


class GuideEvent(BaseModel):
    event_id: int = Field(description="Ascending local sequence; the audit order.")
    occurred_at: str = Field(description="Desk clock instant, America/Chicago with offset.")
    event_type: str = Field(description="What this desk did.")
    draft_reference: Optional[str] = Field(default=None, description="Draft concerned.")
    guide_version_number: Optional[int] = Field(default=None, description="Guide version concerned.")
    object_number: Optional[str] = Field(default=None, description="Object concerned for label events.")
    selection_reference: Optional[str] = Field(default=None, description="Selection the event belongs to.")
    selection_version_number: Optional[int] = Field(default=None, description="Selection version concerned.")
    detail: str = Field(description="Machine-generated summary of the change.")


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME_UTC, description="Desk clock, UTC ISO 8601.")
    exhibition: ExhibitionContext = Field(default_factory=ExhibitionContext, description="Fixed anchor.")
    selection_versions: Dict[str, SelectionVersionRecord] = Field(
        default_factory=dict, description="Recorded selection reads keyed by record_key."
    )
    guide_drafts: Dict[str, GuideDraft] = Field(default_factory=dict, description="Drafts by reference.")
    labels: Dict[str, ObjectLabel] = Field(default_factory=dict, description="Object labels by label_id.")
    sections: Dict[str, GuideSection] = Field(default_factory=dict, description="Guide sections by section_id.")
    guide_versions: Dict[str, GuideVersion] = Field(default_factory=dict, description="Issued versions by number.")
    events: List[GuideEvent] = Field(default_factory=list, description="Append-only audit trail.")
    label_seq: int = Field(default=0, description="Label identifier counter.")
    section_seq: int = Field(default=0, description="Section identifier counter.")
    event_seq: int = Field(default=0, description="Event sequence counter.")


DATABASE_SCHEMA = [
    ExhibitionContext,
    SelectionItem,
    SelectionVersionRecord,
    ObjectLabel,
    GuideSection,
    GuideDraft,
    GuideVersion,
    GuideEvent,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/current_time",
        "/event_seq",
        "/label_seq",
        "/section_seq",
        "/exhibition",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits: only links and fixed anchor values."""
    ex_before = before.get("exhibition") or {}
    ex_after = after.get("exhibition") or {}
    for field_name in ("title", "gallery_name", "opens_on", "closes_on", "guide_freeze_on", "timezone", "museum_open_hours"):
        if ex_before.get(field_name) != ex_after.get(field_name):
            raise ValueError(
                f"/exhibition/{field_name} is fixed reference data and cannot be rewritten; "
                f"expected {ex_before.get(field_name)!r}, received {ex_after.get(field_name)!r}."
            )
    selections = after.get("selection_versions") or {}
    for key, record in selections.items():
        if key != record.get("record_key"):
            raise ValueError(
                f"/selection_versions/{key}/record_key must equal its dictionary key; received {record.get('record_key')!r}."
            )
        seen: List[str] = []
        for item in record.get("items") or []:
            number = item.get("object_number")
            if number in seen:
                raise ValueError(
                    f"/selection_versions/{key}/items: object_number {number!r} appears twice; "
                    "each selection item must name a distinct object."
                )
            seen.append(number)
    drafts = after.get("guide_drafts") or {}
    for ref, draft in drafts.items():
        if ref != draft.get("draft_reference"):
            raise ValueError(
                f"/guide_drafts/{ref}/draft_reference must equal its dictionary key; received {draft.get('draft_reference')!r}."
            )
        bound = f"{draft.get('selection_reference')}::v{draft.get('selection_version_number')}"
        if bound not in selections:
            raise ValueError(
                f"/guide_drafts/{ref}/selection_version_number: no recorded selection version {bound!r} exists; "
                "record the curator's released version first."
            )
    for label_id, label in (after.get("labels") or {}).items():
        if label_id != label.get("label_id"):
            raise ValueError(
                f"/labels/{label_id}/label_id must equal its dictionary key; received {label.get('label_id')!r}."
            )
        if label.get("draft_reference") not in drafts:
            raise ValueError(
                f"/labels/{label_id}/draft_reference: no draft {label.get('draft_reference')!r} exists; "
                "a label must belong to a recorded draft."
            )
    for section_id, section in (after.get("sections") or {}).items():
        if section_id != section.get("section_id"):
            raise ValueError(
                f"/sections/{section_id}/section_id must equal its dictionary key; received {section.get('section_id')!r}."
            )
        if section.get("draft_reference") not in drafts:
            raise ValueError(
                f"/sections/{section_id}/draft_reference: no draft {section.get('draft_reference')!r} exists."
            )
    for number, version in (after.get("guide_versions") or {}).items():
        if str(number) != str(version.get("guide_version_number")):
            raise ValueError(
                f"/guide_versions/{number}/guide_version_number must equal its dictionary key; "
                f"received {version.get('guide_version_number')!r}."
            )
        bound = f"{version.get('selection_reference')}::v{version.get('selection_version_number')}"
        if bound not in selections:
            raise ValueError(
                f"/guide_versions/{number}/selection_version_number: no recorded selection version {bound!r} exists."
            )
        if version.get("label_count") != len(version.get("labels") or []):
            raise ValueError(
                f"/guide_versions/{number}/label_count must equal the number of frozen labels; "
                f"received {version.get('label_count')!r} for {len(version.get('labels') or [])} labels."
            )


def advance(state: dict, new_time: str) -> dict:
    """Runtime time advance: only the desk clock moves; no time-driven state transitions here."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


JsonValue = Union[str, int, float, bool, None]

_REQUIRED_ITEM_STRINGS = [
    "item_id",
    "object_number",
    "gallery_section_code",
    "selection_role_code",
    "object_name",
    "title",
    "date_display",
    "rights_statement_uri",
    "ownership_basis",
    "department_code",
]

_OPTIONAL_ITEM_STRINGS = [
    "label_note",
    "citation_check_reference",
    "library_work_id",
    "library_author_id",
    "library_edition_id",
    "loan_reference",
    "maker",
    "attribution_qualifier",
    "place_name",
    "culture_or_period",
    "production",
    "materials_and_technique",
    "dimensions",
    "credit_line",
]


def _is_int(value: JsonValue) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


class ExhibitionDesk:
    """The exhibition editor's label-and-guide desk at CityMuseum, Port Agnes."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _now_utc(self) -> datetime:
        return _parse_iso(self.config.current_time)

    def _local_now(self) -> str:
        return _to_local(self._now_utc()).isoformat()

    def _utc_now(self) -> str:
        return self._now_utc().isoformat()

    @staticmethod
    def _sel_key(selection_reference: str, version_number: int) -> str:
        return f"{selection_reference}::v{version_number}"

    def _sel(self, selection_reference: str, version_number: int) -> SelectionVersionRecord:
        record = self.config.selection_versions.get(self._sel_key(selection_reference, version_number))
        if record is None:
            raise _DeskError(
                "SELECTION_VERSION_NOT_RECORDED",
                "No local read exists for that selection reference and version number.",
                "version_number",
            )
        return record

    @staticmethod
    def _citable(record: Optional[SelectionVersionRecord]) -> bool:
        return record is not None and record.standing == "current" and record.release_status == "released"

    def _draft(self, draft_reference: str) -> GuideDraft:
        draft = self.config.guide_drafts.get(draft_reference)
        if draft is None:
            raise _DeskError("DRAFT_NOT_FOUND", "No guide draft exists with that reference.", "draft_reference")
        return draft

    def _open_draft(self, draft_reference: str) -> GuideDraft:
        draft = self._draft(draft_reference)
        if draft.status != "open":
            raise _DeskError(
                "DRAFT_NOT_OPEN",
                f"Only an open draft may be changed; this draft is already {draft.status}.",
                "draft_reference",
            )
        return draft

    def _labels_of(self, draft_reference: str) -> List[ObjectLabel]:
        rows = [l for l in self.config.labels.values() if l.draft_reference == draft_reference]
        return sorted(rows, key=lambda l: (l.display_order, l.label_id))

    def _sections_of(self, draft_reference: str) -> List[GuideSection]:
        rows = [s for s in self.config.sections.values() if s.draft_reference == draft_reference]
        return sorted(rows, key=lambda s: (s.display_order, s.section_id))

    def _label_for_object(self, draft_reference: str, object_number: str) -> Optional[ObjectLabel]:
        for label in self.config.labels.values():
            if label.draft_reference == draft_reference and label.object_number == object_number:
                return label
        return None

    def _next_label_id(self) -> str:
        while True:
            self.config.label_seq += 1
            candidate = f"LBL-{self.config.label_seq:04d}"
            if candidate not in self.config.labels:
                return candidate

    def _next_section_id(self) -> str:
        while True:
            self.config.section_seq += 1
            candidate = f"SEC-{self.config.section_seq:04d}"
            if candidate not in self.config.sections:
                return candidate

    def _append_event(
        self,
        event_type: str,
        detail: str,
        draft_reference: Optional[str] = None,
        guide_version_number: Optional[int] = None,
        object_number: Optional[str] = None,
        selection_reference: Optional[str] = None,
        selection_version_number: Optional[int] = None,
    ) -> None:
        self.config.event_seq += 1
        self.config.events.append(
            GuideEvent(
                event_id=self.config.event_seq,
                occurred_at=self._local_now(),
                event_type=event_type,
                draft_reference=draft_reference,
                guide_version_number=guide_version_number,
                object_number=object_number,
                selection_reference=selection_reference,
                selection_version_number=selection_version_number,
                detail=detail,
            )
        )

    @staticmethod
    def _label_from_item(item: SelectionItem, draft_reference: str, label_id: str) -> ObjectLabel:
        return ObjectLabel(
            label_id=label_id,
            draft_reference=draft_reference,
            object_number=item.object_number,
            attribution_version=item.attribution_version,
            display_order=item.display_order,
            is_featured=False,
            label_heading=None,
            interpretive_text=None,
            source_line=None,
            object_name=item.object_name,
            title=item.title,
            maker=item.maker,
            attribution_qualifier=item.attribution_qualifier,
            date_display=item.date_display,
            place_name=item.place_name,
            culture_or_period=item.culture_or_period,
            production=item.production,
            materials_and_technique=item.materials_and_technique,
            dimensions=item.dimensions,
            credit_line=item.credit_line,
            rights_statement_uri=item.rights_statement_uri,
            loan_reference=item.loan_reference,
            loan_standing=item.loan_standing,
            gallery_section_code=item.gallery_section_code,
            selection_role_code=item.selection_role_code,
            citation_check_reference=item.citation_check_reference,
            library_work_id=item.library_work_id,
            library_author_id=item.library_author_id,
            library_edition_id=item.library_edition_id,
        )

    @staticmethod
    def _sorted_items(record: SelectionVersionRecord) -> List[SelectionItem]:
        return sorted(record.items, key=lambda i: (i.display_order, i.object_number))

    def _bound_guide_versions(self, selection_reference: str, version_number: int) -> List[GuideVersion]:
        rows = [
            v
            for v in self.config.guide_versions.values()
            if v.selection_reference == selection_reference and v.selection_version_number == version_number
        ]
        return sorted(rows, key=lambda v: v.guide_version_number)

    # ------------------------------------------------------------- serializers
    @staticmethod
    def _label_dict(label: ObjectLabel) -> Dict[str, JsonValue]:
        return label.model_dump()

    @staticmethod
    def _section_dict(section: GuideSection) -> Dict[str, JsonValue]:
        return section.model_dump()

    def _selection_summary(self, record: SelectionVersionRecord) -> Dict[str, JsonValue]:
        return {
            "selection_reference": record.selection_reference,
            "version_number": record.version_number,
            "release_reference": record.release_reference,
            "release_status": record.release_status,
            "exhibition_reference": record.exhibition_reference,
            "standing": record.standing,
            "citable": self._citable(record),
            "read_number": record.read_number,
            "read_at": record.read_at,
            "standing_read_at": record.standing_read_at,
            "item_count": len(record.items),
            "bound_guide_versions": [
                v.guide_version_number
                for v in self._bound_guide_versions(record.selection_reference, record.version_number)
            ],
        }

    def _selection_full(self, record: SelectionVersionRecord) -> Dict[str, JsonValue]:
        body = self._selection_summary(record)
        body["approved_at"] = record.approved_at
        body["rationale"] = record.rationale
        body["recorded_at"] = record.recorded_at
        body["items"] = [item.model_dump() for item in self._sorted_items(record)]
        codes: List[str] = []
        for item in self._sorted_items(record):
            if item.gallery_section_code not in codes:
                codes.append(item.gallery_section_code)
        body["gallery_section_codes"] = codes
        body["bound_guide_versions"] = [
            {
                "guide_version_number": v.guide_version_number,
                "status": v.status,
                "selection_standing": v.selection_standing,
            }
            for v in self._bound_guide_versions(record.selection_reference, record.version_number)
        ]
        return body

    def _draft_summary(self, draft: GuideDraft) -> Dict[str, JsonValue]:
        return {
            "draft_reference": draft.draft_reference,
            "selection_reference": draft.selection_reference,
            "selection_version_number": draft.selection_version_number,
            "release_reference": draft.release_reference,
            "guide_title": draft.guide_title,
            "supersedes_guide_version": draft.supersedes_guide_version,
            "supersession_reason_code": draft.supersession_reason_code,
            "status": draft.status,
            "label_count": len(self._labels_of(draft.draft_reference)),
            "section_count": len(self._sections_of(draft.draft_reference)),
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
            "issued_guide_version": draft.issued_guide_version,
        }

    def _version_summary(self, version: GuideVersion) -> Dict[str, JsonValue]:
        body = version.model_dump()
        body.pop("labels", None)
        body.pop("sections", None)
        return body

    @staticmethod
    def _event_dict(event: GuideEvent) -> Dict[str, JsonValue]:
        return event.model_dump()

    # -------------------------------------------------------------- validation
    def _validate_item(self, raw: JsonValue, index: int) -> SelectionItem:
        if not isinstance(raw, dict):
            raise _DeskError(
                "VALIDATION_ERROR", f"items[{index}] must be an object.", f"items[{index}]"
            )
        data: Dict[str, JsonValue] = dict(raw)
        for name in _REQUIRED_ITEM_STRINGS:
            value = data.get(name)
            if not isinstance(value, str):
                raise _DeskError(
                    "VALIDATION_ERROR",
                    f"items[{index}].{name} is required and must be a string.",
                    f"items[{index}].{name}",
                )
            if name in ("object_number", "gallery_section_code") and value.strip() == "":
                raise _DeskError(
                    "VALIDATION_ERROR",
                    f"items[{index}].{name} must not be blank.",
                    f"items[{index}].{name}",
                )
        for name in _OPTIONAL_ITEM_STRINGS:
            value = data.get(name)
            if value is not None and not isinstance(value, str):
                raise _DeskError(
                    "VALIDATION_ERROR",
                    f"items[{index}].{name} must be a string or null.",
                    f"items[{index}].{name}",
                )
        for name in ("attribution_version", "display_order"):
            value = data.get(name)
            if not _is_int(value):
                raise _DeskError(
                    "VALIDATION_ERROR",
                    f"items[{index}].{name} is required and must be an integer.",
                    f"items[{index}].{name}",
                )
        required_flag = data.get("credit_line_required")
        if not isinstance(required_flag, bool):
            raise _DeskError(
                "VALIDATION_ERROR",
                f"items[{index}].credit_line_required is required and must be a boolean.",
                f"items[{index}].credit_line_required",
            )
        loan_standing = data.get("loan_standing")
        if not isinstance(loan_standing, str) or loan_standing not in LOAN_STANDING_VALUES:
            raise _DeskError(
                "VALIDATION_ERROR",
                f"items[{index}].loan_standing must be one of {LOAN_STANDING_VALUES}.",
                f"items[{index}].loan_standing",
            )
        if loan_standing != "approved":
            raise _DeskError(
                "LOAN_STANDING_NOT_APPROVED",
                f"items[{index}] ({data.get('object_number')!r}) carries loan standing {loan_standing!r}; "
                "SelectionDesk releases only loan-cleared objects.",
                f"items[{index}].loan_standing",
            )
        if required_flag and _blank(data.get("credit_line")):
            raise _DeskError(
                "MISSING_REQUIRED_CREDIT_LINE",
                f"items[{index}] ({data.get('object_number')!r}) requires a lender credit line but carries none; "
                "the editor may not write a lender credit.",
                f"items[{index}].credit_line",
            )
        return SelectionItem(**data)

    # ---------------------------------------------------------------- tool: read
    @tool
    def get_reference_data(self) -> Dict[str, JsonValue]:
        """Return the fixed exhibition context, the desk clock and every closed code list this desk validates against.

        Returns:
            dict: current_time (UTC), local_time (America/Chicago), the exhibition block (exhibition_reference is
            null until the first selection handoff is recorded), the draft and guide-version counters, and the
            closed value lists for supersession reasons, withdrawal reasons, selection standing, release status,
            loan standing, draft status, guide-version status and readiness blocker codes.
        """
        exhibition = self.config.exhibition
        return {
            "current_time": self._utc_now(),
            "local_time": self._local_now(),
            "exhibition": {
                "exhibition_reference": exhibition.exhibition_reference,
                "title": exhibition.title,
                "gallery_name": exhibition.gallery_name,
                "opens_on": exhibition.opens_on,
                "closes_on": exhibition.closes_on,
                "guide_freeze_on": exhibition.guide_freeze_on,
                "timezone": exhibition.timezone,
                "museum_open_hours": exhibition.museum_open_hours,
            },
            "counters": {
                "next_draft_number": exhibition.next_draft_number,
                "next_guide_version_number": exhibition.next_guide_version_number,
            },
            "supersession_reason_codes": list(SUPERSESSION_REASON_CODES),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "selection_standing_values": list(SELECTION_STANDING_VALUES),
            "release_status_values": list(RELEASE_STATUS_VALUES),
            "loan_standing_values": list(LOAN_STANDING_VALUES),
            "draft_status_values": list(DRAFT_STATUS_VALUES),
            "guide_version_status_values": list(GUIDE_VERSION_STATUS_VALUES),
            "readiness_blocker_codes": list(READINESS_BLOCKER_CODES),
        }

    # ------------------------------------------------------------- tool: intake
    @tool
    def record_selection_version(
        self,
        selection_reference: str,
        version_number: int,
        release_reference: str,
        release_status: Literal["released", "withdrawn"],
        exhibition_reference: str,
        items: List[Dict[str, JsonValue]],
        approved_at: Optional[str] = None,
        rationale: Optional[str] = None,
    ) -> Dict[str, JsonValue]:
        """Record the curator's released selection version as this desk's frozen snapshot; it is the only route to object facts.

        A newly recorded release must carry a version number higher than every version already recorded for that
        selection, so an older, stale version can never displace a higher one and become the basis of a new guide.

        Args:
            selection_reference: SelectionDesk's stable selection identifier, carried by value from the handoff.
            version_number: The curator's numbered selection version (integer).
            release_reference: Release identifier SelectionDesk minted when it released this version; must not be blank.
            release_status: Producer-declared release state at handoff; 'released' or 'withdrawn' (withdrawn is refused).
            exhibition_reference: Exhibition identifier on the handoff; the first accepted handoff fixes it.
            items: At least one frozen selection item. Each requires item_id, object_number, attribution_version,
                display_order, gallery_section_code, selection_role_code, loan_standing ('approved' only),
                credit_line_required and the tombstones object_name, title, date_display, rights_statement_uri,
                ownership_basis and department_code; it may also carry label_note, citation_check_reference,
                library_work_id, library_author_id, library_edition_id, loan_reference, maker,
                attribution_qualifier, place_name, culture_or_period, production, materials_and_technique,
                dimensions and credit_line as strings or null.
            approved_at: Upstream curatorial approval instant, ISO 8601 with offset; stored as given.
            rationale: Curatorial rationale text from the handoff, kept for the editor's context.

        Returns:
            dict: the stored read (selection_reference, version_number, release_reference, standing, citable,
            read_number, read_at, item_count) with every frozen item; later reads of the same selection are
            superseded and guide versions bound to them lose citability.
        """
        if not isinstance(selection_reference, str):
            raise _DeskError("VALIDATION_ERROR", "selection_reference must be a string.", "selection_reference")
        if not isinstance(exhibition_reference, str):
            raise _DeskError("VALIDATION_ERROR", "exhibition_reference must be a string.", "exhibition_reference")
        if not _is_int(version_number):
            raise _DeskError("VALIDATION_ERROR", "version_number must be an integer.", "version_number")
        if not isinstance(release_reference, str):
            raise _DeskError("VALIDATION_ERROR", "release_reference must be a string.", "release_reference")
        if not isinstance(release_status, str) or release_status not in RELEASE_STATUS_VALUES:
            raise _DeskError(
                "VALIDATION_ERROR",
                f"release_status must be one of {RELEASE_STATUS_VALUES}.",
                "release_status",
            )
        if approved_at is not None:
            if not isinstance(approved_at, str):
                raise _DeskError("VALIDATION_ERROR", "approved_at must be a string or null.", "approved_at")
            try:
                _parse_iso(approved_at)
            except ValueError:
                raise _DeskError(
                    "VALIDATION_ERROR",
                    "approved_at must be an ISO 8601 instant with an offset, e.g. 2026-07-27T15:20:00-05:00.",
                    "approved_at",
                )
        if rationale is not None and not isinstance(rationale, str):
            raise _DeskError("VALIDATION_ERROR", "rationale must be a string or null.", "rationale")

        key = self._sel_key(selection_reference, version_number)
        if key in self.config.selection_versions:
            raise _DeskError(
                "DUPLICATE_SELECTION_VERSION",
                f"Selection {selection_reference!r} version {version_number} is already recorded on this desk.",
                "version_number",
            )
        prior_versions = [
            record.version_number
            for record in self.config.selection_versions.values()
            if record.selection_reference == selection_reference
        ]
        if prior_versions and version_number <= max(prior_versions):
            raise _DeskError(
                "SELECTION_VERSION_NOT_INCREASING",
                f"Selection {selection_reference!r} already records version {max(prior_versions)}; a newly recorded "
                f"release must carry a higher version number than every earlier read, so version {version_number} "
                "cannot become the current selection. Record the curator's later version instead.",
                "version_number",
            )
        if release_status == "withdrawn" or _blank(release_reference):
            raise _DeskError(
                "SELECTION_RELEASE_WITHDRAWN",
                "The handoff declares a withdrawn release or carries no release reference; "
                "a withdrawn release cannot be recorded or cited.",
                "release_status" if release_status == "withdrawn" else "release_reference",
            )
        fixed = self.config.exhibition.exhibition_reference
        if fixed is not None and fixed != exhibition_reference:
            raise _DeskError(
                "EXHIBITION_MISMATCH",
                f"This desk serves exhibition {fixed!r}; the handoff names {exhibition_reference!r}.",
                "exhibition_reference",
            )
        if not isinstance(items, list) or not items:
            raise _DeskError("VALIDATION_ERROR", "items must be a non-empty array.", "items")

        parsed: List[SelectionItem] = []
        seen_numbers: List[str] = []
        for index, raw in enumerate(items):
            item = self._validate_item(raw, index)
            if item.object_number in seen_numbers:
                raise _DeskError(
                    "VALIDATION_ERROR",
                    f"items[{index}].object_number {item.object_number!r} appears more than once; "
                    "each selection item must name a distinct object.",
                    f"items[{index}].object_number",
                )
            seen_numbers.append(item.object_number)
            parsed.append(item)

        read_number = 1
        for record in self.config.selection_versions.values():
            if record.selection_reference == selection_reference:
                read_number = max(read_number, record.read_number + 1)
        stamp = self._local_now()
        new_record = SelectionVersionRecord(
            record_key=key,
            selection_reference=selection_reference,
            version_number=version_number,
            release_reference=release_reference,
            release_status=release_status,
            exhibition_reference=exhibition_reference,
            approved_at=approved_at,
            rationale=rationale,
            standing="current",
            read_number=read_number,
            read_at=stamp,
            recorded_at=stamp,
            standing_read_at=None,
            items=parsed,
        )
        payload = self._selection_full(new_record)

        self.config.exhibition.exhibition_reference = exhibition_reference
        self.config.selection_versions[key] = new_record
        for record in self.config.selection_versions.values():
            if record.record_key == key:
                continue
            if record.selection_reference == selection_reference and record.standing == "current":
                record.standing = "superseded"
                record.standing_read_at = stamp
                for version in self._bound_guide_versions(record.selection_reference, record.version_number):
                    version.selection_standing = "superseded"
        self._append_event(
            "selection_version_recorded",
            f"Recorded selection {selection_reference} version {version_number} from release "
            f"{release_reference}: read {read_number}, {len(parsed)} items.",
            selection_reference=selection_reference,
            selection_version_number=version_number,
        )
        return payload

    @tool
    def list_selection_versions(
        self,
        selection_reference: Optional[str] = None,
        standing: Optional[Literal["current", "superseded", "withdrawn", "evidence_stale"]] = None,
        citable_only: bool = False,
    ) -> Dict[str, JsonValue]:
        """List the selection reads this desk holds, newest read first, so the editor can see which version is citable now.

        Args:
            selection_reference: Restrict to one selection identifier (exact match).
            standing: Restrict to one recorded standing: 'current', 'superseded', 'withdrawn' or 'evidence_stale'.
            citable_only: When true, return only reads that may bind a new draft (standing 'current' with a
                'released' release). Defaults to false.

        Returns:
            dict: selection_versions (summary rows without items: reference, version, release, standing, citable,
            read_number, read_at, item_count, bound_guide_versions) newest read first, and count. Use
            get_selection_version for the frozen item snapshot.
        """
        if selection_reference is not None and not isinstance(selection_reference, str):
            raise _DeskError("VALIDATION_ERROR", "selection_reference must be a string.", "selection_reference")
        if standing is not None and standing not in SELECTION_STANDING_VALUES:
            raise _DeskError(
                "VALIDATION_ERROR",
                f"standing must be one of {SELECTION_STANDING_VALUES}.",
                "standing",
            )
        if not isinstance(citable_only, bool):
            raise _DeskError("VALIDATION_ERROR", "citable_only must be a boolean.", "citable_only")
        rows = sorted(
            self.config.selection_versions.values(),
            key=lambda r: (r.read_number, r.selection_reference, r.version_number),
            reverse=True,
        )
        out: List[Dict[str, JsonValue]] = []
        for record in rows:
            if selection_reference is not None and record.selection_reference != selection_reference:
                continue
            if standing is not None and record.standing != standing:
                continue
            if citable_only and not self._citable(record):
                continue
            out.append(self._selection_summary(record))
        return {"selection_versions": out, "count": len(out)}

    @tool
    def get_selection_version(
        self, selection_reference: str, version_number: int
    ) -> Dict[str, JsonValue]:
        """Read back the full frozen snapshot of one recorded selection version, item by item.

        Args:
            selection_reference: Selection identifier of the recorded read.
            version_number: Version number of the recorded read.

        Returns:
            dict: the read with release_reference, release_status, standing, citable, read_at and every frozen item
            (object_number, attribution_version, gallery_section_code, loan_reference, credit_line and the label
            tombstones), plus gallery_section_codes and the guide versions bound to it with their status.
        """
        if not isinstance(selection_reference, str):
            raise _DeskError("VALIDATION_ERROR", "selection_reference must be a string.", "selection_reference")
        if not _is_int(version_number):
            raise _DeskError("VALIDATION_ERROR", "version_number must be an integer.", "version_number")
        record = self._sel(selection_reference, version_number)
        return self._selection_full(record)

    @tool
    def record_selection_standing(
        self,
        selection_reference: str,
        version_number: int,
        standing: Literal["current", "superseded", "withdrawn", "evidence_stale"],
    ) -> Dict[str, JsonValue]:
        """Record a later upstream standing for a recorded selection version, which makes bound guide versions non-citable.

        Args:
            selection_reference: Selection identifier of the recorded read whose standing changed upstream.
            version_number: Version number of that recorded read.
            standing: New upstream standing: 'superseded', 'withdrawn' or 'evidence_stale'; 'current' is refused
                because the editor may not declare a selection version good.

        Returns:
            dict: selection_reference, version_number, standing, citable, standing_read_at and
            affected_guide_versions (number, status, selection_standing) whose citability was refreshed. Only a newly
            recorded upstream version restores citability.
        """
        if not isinstance(selection_reference, str):
            raise _DeskError("VALIDATION_ERROR", "selection_reference must be a string.", "selection_reference")
        if not _is_int(version_number):
            raise _DeskError("VALIDATION_ERROR", "version_number must be an integer.", "version_number")
        if standing not in SELECTION_STANDING_VALUES:
            raise _DeskError(
                "VALIDATION_ERROR",
                f"standing must be one of {SELECTION_STANDING_VALUES}.",
                "standing",
            )
        record = self._sel(selection_reference, version_number)
        if standing == "current":
            raise _DeskError(
                "STANDING_NOT_CALLER_ASSERTABLE",
                "The editor cannot record a selection version as current; only a newly released upstream version "
                "restores citability.",
                "standing",
            )
        if record.standing == "withdrawn":
            raise _DeskError(
                "STANDING_TERMINAL",
                "That selection read is already withdrawn; its standing is terminal.",
                "standing",
            )
        if record.standing == standing:
            raise _DeskError(
                "STANDING_UNCHANGED",
                f"That selection read already records standing {standing!r}.",
                "standing",
            )
        stamp = self._local_now()
        record.standing = standing
        record.standing_read_at = stamp
        affected: List[Dict[str, JsonValue]] = []
        for version in self._bound_guide_versions(selection_reference, version_number):
            version.selection_standing = standing
            affected.append(
                {
                    "guide_version_number": version.guide_version_number,
                    "status": version.status,
                    "selection_standing": version.selection_standing,
                }
            )
        self._append_event(
            "selection_standing_recorded",
            f"Selection {selection_reference} version {version_number} standing recorded as {standing}; "
            f"{len(affected)} bound guide version(s) refreshed.",
            selection_reference=selection_reference,
            selection_version_number=version_number,
        )
        return {
            "selection_reference": record.selection_reference,
            "version_number": record.version_number,
            "standing": record.standing,
            "citable": self._citable(record),
            "standing_read_at": record.standing_read_at,
            "affected_guide_versions": affected,
        }

    @tool
    def start_guide_draft(
        self,
        selection_reference: str,
        version_number: int,
        supersedes_guide_version: Optional[int] = None,
        supersession_reason_code: Optional[str] = None,
    ) -> Dict[str, JsonValue]:
        """Open the next unsent guide draft against one currently citable recorded selection version.

        Args:
            selection_reference: Selection identifier of the recorded read to bind the draft to.
            version_number: Version number of that recorded read; the draft writes only from this snapshot.
            supersedes_guide_version: Existing issued guide version this draft will replace; omit for a first issue.
            supersession_reason_code: Reason from get_reference_data's supersession_reason_codes
                (ATTRIBUTION_CORRECTED, LOAN_STANDING_CHANGED, SELECTION_VERSION_SUPERSEDED, OBJECT_ADDED,
                OBJECT_REMOVED, GALLERY_SECTION_CHANGED, EDITORIAL_CORRECTION); required exactly when
                supersedes_guide_version is given.

        Returns:
            dict: the new draft (draft_reference, binding, front matter, status open) with its carried labels and
            sections and a carry_over summary (labels carried and dropped, items left unlabelled, sections carried
            and dropped). Tombstones are re-copied from the newly recorded selection version.
        """
        if not isinstance(selection_reference, str):
            raise _DeskError("VALIDATION_ERROR", "selection_reference must be a string.", "selection_reference")
        if not _is_int(version_number):
            raise _DeskError("VALIDATION_ERROR", "version_number must be an integer.", "version_number")
        if supersedes_guide_version is not None and not _is_int(supersedes_guide_version):
            raise _DeskError(
                "VALIDATION_ERROR", "supersedes_guide_version must be an integer or null.", "supersedes_guide_version"
            )
        if supersession_reason_code is not None and not isinstance(supersession_reason_code, str):
            raise _DeskError(
                "VALIDATION_ERROR", "supersession_reason_code must be a string or null.", "supersession_reason_code"
            )
        record = self._sel(selection_reference, version_number)
        if not self._citable(record):
            raise _DeskError(
                "SELECTION_NOT_CITABLE",
                f"The recorded selection version is not citable (standing {record.standing!r}, release "
                f"{record.release_status!r}); record the curator's newer released version first.",
                "version_number",
            )
        for draft in self.config.guide_drafts.values():
            if (
                draft.status == "open"
                and draft.selection_reference == selection_reference
                and draft.selection_version_number == version_number
            ):
                raise _DeskError(
                    "DUPLICATE_OPEN_DRAFT",
                    f"Draft {draft.draft_reference} is already open on selection {selection_reference} "
                    f"version {version_number}.",
                    "version_number",
                )
        predecessor: Optional[GuideVersion] = None
        if supersedes_guide_version is not None:
            predecessor = self.config.guide_versions.get(str(supersedes_guide_version))
            if predecessor is None:
                raise _DeskError(
                    "SUPERSEDES_TARGET_UNKNOWN",
                    f"No guide version {supersedes_guide_version} has been issued.",
                    "supersedes_guide_version",
                )
            if predecessor.status != "issued":
                raise _DeskError(
                    "SUPERSEDES_ALREADY_SUPERSEDED",
                    f"Guide version {supersedes_guide_version} is already {predecessor.status} and cannot be superseded.",
                    "supersedes_guide_version",
                )
            if _blank(supersession_reason_code) or supersession_reason_code not in SUPERSESSION_REASON_CODES:
                raise _DeskError(
                    "MISSING_SUPERSESSION_REASON",
                    "A supersession_reason_code from the reference list is required when supersedes_guide_version "
                    "is given.",
                    "supersession_reason_code",
                )
        elif not _blank(supersession_reason_code):
            raise _DeskError(
                "SUPERSESSION_TARGET_REQUIRED",
                "A supersession_reason_code requires supersedes_guide_version; omit both for a first issue.",
                "supersedes_guide_version",
            )

        while True:
            draft_number = self.config.exhibition.next_draft_number
            self.config.exhibition.next_draft_number += 1
            draft_reference = f"DRAFT-{draft_number:04d}"
            if draft_reference not in self.config.guide_drafts:
                break
        stamp = self._local_now()
        draft = GuideDraft(
            draft_reference=draft_reference,
            exhibition_reference=record.exhibition_reference,
            selection_reference=record.selection_reference,
            selection_version_number=record.version_number,
            release_reference=record.release_reference,
            guide_title=predecessor.guide_title if predecessor is not None else None,
            guide_subtitle=predecessor.guide_subtitle if predecessor is not None else None,
            introduction=predecessor.introduction if predecessor is not None else None,
            supersedes_guide_version=supersedes_guide_version,
            supersession_reason_code=supersession_reason_code if supersedes_guide_version is not None else None,
            status="open",
            created_at=stamp,
            updated_at=stamp,
            issued_guide_version=None,
        )
        items_by_object = {item.object_number: item for item in record.items}
        carried = 0
        dropped: List[str] = []
        new_labels: List[ObjectLabel] = []
        new_sections: List[GuideSection] = []
        sections_dropped: List[str] = []
        if predecessor is not None:
            for old_label in sorted(predecessor.labels, key=lambda l: (l.display_order, l.label_id)):
                item = items_by_object.get(old_label.object_number)
                if item is None:
                    dropped.append(old_label.object_number)
                    continue
                fresh = self._label_from_item(item, draft_reference, self._next_label_id())
                fresh.label_heading = old_label.label_heading
                fresh.interpretive_text = old_label.interpretive_text
                fresh.source_line = old_label.source_line
                fresh.is_featured = old_label.is_featured
                fresh.display_order = old_label.display_order
                new_labels.append(fresh)
                carried += 1
            live_codes: List[str] = []
            for item in self._sorted_items(record):
                if item.gallery_section_code not in live_codes:
                    live_codes.append(item.gallery_section_code)
            for old_section in sorted(predecessor.sections, key=lambda s: (s.display_order, s.section_id)):
                if old_section.gallery_section_code not in live_codes:
                    sections_dropped.append(old_section.gallery_section_code)
                    continue
                new_sections.append(
                    GuideSection(
                        section_id=self._next_section_id(),
                        draft_reference=draft_reference,
                        gallery_section_code=old_section.gallery_section_code,
                        heading=old_section.heading,
                        body=old_section.body,
                        display_order=old_section.display_order,
                    )
                )
        labelled = [label.object_number for label in new_labels]
        items_without_label = [item.object_number for item in self._sorted_items(record) if item.object_number not in labelled]

        self.config.guide_drafts[draft_reference] = draft
        for label in new_labels:
            self.config.labels[label.label_id] = label
        for section in new_sections:
            self.config.sections[section.section_id] = section
        if predecessor is not None:
            detail = (
                f"Opened draft {draft_reference} from guide version {predecessor.guide_version_number} "
                f"({supersession_reason_code}): {carried} label(s) carried, {len(dropped)} dropped, "
                f"{len(items_without_label)} item(s) left unlabelled."
            )
        else:
            detail = f"Opened draft {draft_reference} on selection {selection_reference} version {version_number}."
        self._append_event(
            "draft_started",
            detail,
            draft_reference=draft_reference,
            selection_reference=selection_reference,
            selection_version_number=version_number,
        )
        body = self._draft_summary(draft)
        body["labels"] = [self._label_dict(label) for label in new_labels]
        body["sections"] = [self._section_dict(section) for section in new_sections]
        body["carry_over"] = {
            "labels_carried": carried,
            "labels_dropped": dropped,
            "items_without_label": items_without_label,
            "sections_carried": len(new_sections),
            "sections_dropped": sections_dropped,
        }
        return body

    @tool
    def get_guide_draft(self, draft_reference: str) -> Dict[str, JsonValue]:
        """Read back one draft with its front matter, every label (editorial and copied tombstone fields) and every section.

        Args:
            draft_reference: Draft identifier such as DRAFT-0002, returned by start_guide_draft or list_guide_drafts.

        Returns:
            dict: the draft with its bound selection reference, version and release, the bound selection version's
            current standing and citable flag, labels and sections in display order, and items_without_label naming
            selection items that still need a label. Drafts in any status stay readable.
        """
        if not isinstance(draft_reference, str):
            raise _DeskError("VALIDATION_ERROR", "draft_reference must be a string.", "draft_reference")
        draft = self._draft(draft_reference)
        record = self.config.selection_versions.get(
            self._sel_key(draft.selection_reference, draft.selection_version_number)
        )
        labels = self._labels_of(draft.draft_reference)
        labelled = [label.object_number for label in labels]
        missing: List[str] = []
        if record is not None:
            for item in self._sorted_items(record):
                if item.object_number not in labelled:
                    missing.append(item.object_number)
        body = self._draft_summary(draft)
        body["selection_standing"] = record.standing if record is not None else None
        body["selection_citable"] = self._citable(record)
        body["guide_subtitle"] = draft.guide_subtitle
        body["introduction"] = draft.introduction
        body["labels"] = [self._label_dict(label) for label in labels]
        body["sections"] = [self._section_dict(section) for section in self._sections_of(draft.draft_reference)]
        body["items_without_label"] = missing
        return body

    @tool
    def list_guide_drafts(
        self, status: Optional[Literal["open", "issued", "discarded"]] = None
    ) -> Dict[str, JsonValue]:
        """List this desk's drafts, newest first, so the editor can find an open draft or confirm an earlier one.

        Args:
            status: Restrict to one draft status: 'open', 'issued' or 'discarded'. Omit for all.

        Returns:
            dict: drafts (summary rows with the bound selection reference and version, release, supersession link,
            status, label and section counts, timestamps and issued_guide_version) newest first, and count. Use
            get_guide_draft for the full text.
        """
        if status is not None and status not in DRAFT_STATUS_VALUES:
            raise _DeskError(
                "VALIDATION_ERROR", f"status must be one of {DRAFT_STATUS_VALUES}.", "status"
            )
        rows = sorted(
            self.config.guide_drafts.values(), key=lambda d: d.draft_reference, reverse=True
        )
        out: List[Dict[str, JsonValue]] = []
        for draft in rows:
            if status is not None and draft.status != status:
                continue
            out.append(self._draft_summary(draft))
        return {"drafts": out, "count": len(out)}

    @tool
    def update_guide_draft(
        self,
        draft_reference: str,
        guide_title: Optional[str] = None,
        guide_subtitle: Optional[str] = None,
        introduction: Optional[str] = None,
        supersedes_guide_version: Optional[int] = None,
        supersession_reason_code: Optional[str] = None,
    ) -> Dict[str, JsonValue]:
        """Correct an open draft's front matter or supersession link before issue; object facts cannot be changed here.

        Args:
            draft_reference: Draft to amend.
            guide_title: New front-matter title; non-blank text is required before issue. Omit to leave unchanged.
            guide_subtitle: New front-matter subtitle. Omit to leave unchanged.
            introduction: New front-matter overview panel text. Omit to leave unchanged.
            supersedes_guide_version: Guide version this draft replaces; supply together with
                supersession_reason_code to set or change the link, or omit both to leave the link as it stands.
            supersession_reason_code: Reason from get_reference_data's supersession_reason_codes; required exactly
                when supersedes_guide_version names a version.

        Returns:
            dict: the amended draft summary (draft_reference, front matter, supersession link, status open,
            updated_at). Refuses EMPTY_UPDATE when no field is supplied; a draft that is not open cannot be amended.
        """
        if not isinstance(draft_reference, str):
            raise _DeskError("VALIDATION_ERROR", "draft_reference must be a string.", "draft_reference")
        for name, value in (
            ("guide_title", guide_title),
            ("guide_subtitle", guide_subtitle),
            ("introduction", introduction),
        ):
            if value is not None and not isinstance(value, str):
                raise _DeskError("VALIDATION_ERROR", f"{name} must be a string or null.", name)
        if supersedes_guide_version is not None and not _is_int(supersedes_guide_version):
            raise _DeskError(
                "VALIDATION_ERROR", "supersedes_guide_version must be an integer or null.", "supersedes_guide_version"
            )
        if supersession_reason_code is not None and not isinstance(supersession_reason_code, str):
            raise _DeskError(
                "VALIDATION_ERROR", "supersession_reason_code must be a string or null.", "supersession_reason_code"
            )
        draft = self._open_draft(draft_reference)
        if (
            guide_title is None
            and guide_subtitle is None
            and introduction is None
            and supersedes_guide_version is None
            and supersession_reason_code is None
        ):
            raise _DeskError(
                "EMPTY_UPDATE", "Supply at least one front-matter field or the supersession link to change.", "draft_reference"
            )
        new_supersedes = draft.supersedes_guide_version
        new_reason = draft.supersession_reason_code
        if supersedes_guide_version is not None:
            target = self.config.guide_versions.get(str(supersedes_guide_version))
            if target is None:
                raise _DeskError(
                    "SUPERSEDES_TARGET_UNKNOWN",
                    f"No guide version {supersedes_guide_version} has been issued.",
                    "supersedes_guide_version",
                )
            if target.status != "issued":
                raise _DeskError(
                    "SUPERSEDES_ALREADY_SUPERSEDED",
                    f"Guide version {supersedes_guide_version} is already {target.status}.",
                    "supersedes_guide_version",
                )
            if _blank(supersession_reason_code) or supersession_reason_code not in SUPERSESSION_REASON_CODES:
                raise _DeskError(
                    "MISSING_SUPERSESSION_REASON",
                    "A supersession_reason_code from the reference list is required when supersedes_guide_version "
                    "is given.",
                    "supersession_reason_code",
                )
            new_supersedes = supersedes_guide_version
            new_reason = supersession_reason_code
        elif supersession_reason_code is not None:
            raise _DeskError(
                "SUPERSESSION_TARGET_REQUIRED",
                "supersession_reason_code requires supersedes_guide_version.",
                "supersedes_guide_version",
            )
        changed: List[str] = []
        if guide_title is not None:
            draft.guide_title = guide_title
            changed.append("guide_title")
        if guide_subtitle is not None:
            draft.guide_subtitle = guide_subtitle
            changed.append("guide_subtitle")
        if introduction is not None:
            draft.introduction = introduction
            changed.append("introduction")
        if new_supersedes != draft.supersedes_guide_version or new_reason != draft.supersession_reason_code:
            draft.supersedes_guide_version = new_supersedes
            draft.supersession_reason_code = new_reason
            changed.append("supersession_link")
        draft.updated_at = self._local_now()
        self._append_event(
            "draft_updated",
            f"Draft {draft_reference} front matter amended: {', '.join(changed)}.",
            draft_reference=draft_reference,
            selection_reference=draft.selection_reference,
            selection_version_number=draft.selection_version_number,
        )
        body = self._draft_summary(draft)
        body["changed_fields"] = changed
        return body

    @tool
    def write_object_label(
        self,
        draft_reference: str,
        object_number: str,
        attribution_version: int,
        interpretive_text: Optional[str] = None,
        label_heading: Optional[str] = None,
        source_line: Optional[str] = None,
        display_order: Optional[int] = None,
        is_featured: bool = False,
    ) -> Dict[str, JsonValue]:
        """Create the label for one selection item on an open draft, copying every identity, attribution and credit fact.

        Args:
            draft_reference: Open draft that will own the label.
            object_number: Object identifier as it appears in the bound selection version.
            attribution_version: Attribution version the label must match; must equal the item's value in the bound
                selection version, because a revised attribution arrives only through a new selection version.
            interpretive_text: Editorial body copy; must be non-empty before the draft can be issued.
            label_heading: Optional editorial headline above the body copy.
            source_line: Editorial rendering of the cited printed source naming work, author and edition actually
                checked; required before issue when the item cites a library work.
            display_order: Position of the label in the guide; defaults to the selection item's display_order.
            is_featured: Editorial featured flag; defaults to false.

        Returns:
            dict: the created label (label_id, object_number, attribution_version, editorial fields) with every
            copied tombstone: object name, title, maker, qualifier, date, place, production, materials, dimensions,
            credit line, rights URI, loan reference and standing, section and role codes, library and citation refs.
        """
        if not isinstance(draft_reference, str):
            raise _DeskError("VALIDATION_ERROR", "draft_reference must be a string.", "draft_reference")
        if not isinstance(object_number, str):
            raise _DeskError("VALIDATION_ERROR", "object_number must be a string.", "object_number")
        if not _is_int(attribution_version):
            raise _DeskError("VALIDATION_ERROR", "attribution_version must be an integer.", "attribution_version")
        for name, value in (
            ("interpretive_text", interpretive_text),
            ("label_heading", label_heading),
            ("source_line", source_line),
        ):
            if value is not None and not isinstance(value, str):
                raise _DeskError("VALIDATION_ERROR", f"{name} must be a string or null.", name)
        if display_order is not None and not _is_int(display_order):
            raise _DeskError("VALIDATION_ERROR", "display_order must be an integer.", "display_order")
        if not isinstance(is_featured, bool):
            raise _DeskError("VALIDATION_ERROR", "is_featured must be a boolean.", "is_featured")
        draft = self._open_draft(draft_reference)
        record = self._sel(draft.selection_reference, draft.selection_version_number)
        item: Optional[SelectionItem] = None
        for candidate in record.items:
            if candidate.object_number == object_number:
                item = candidate
                break
        if item is None:
            raise _DeskError(
                "OBJECT_NOT_IN_SELECTION",
                f"Object {object_number!r} is not an item of selection {draft.selection_reference} "
                f"version {draft.selection_version_number}.",
                "object_number",
            )
        if item.attribution_version != attribution_version:
            raise _DeskError(
                "ATTRIBUTION_VERSION_MISMATCH",
                f"The bound selection version records attribution version {item.attribution_version} for object "
                f"{object_number!r}; a revised attribution requires a new selection version, not a label edit.",
                "attribution_version",
            )
        if self._label_for_object(draft.draft_reference, object_number) is not None:
            raise _DeskError(
                "DUPLICATE_LABEL",
                f"Draft {draft.draft_reference} already carries a label for object {object_number!r}.",
                "object_number",
            )
        label = self._label_from_item(item, draft.draft_reference, self._next_label_id())
        label.interpretive_text = interpretive_text
        label.label_heading = label_heading
        label.source_line = source_line
        label.display_order = item.display_order if display_order is None else display_order
        label.is_featured = is_featured
        draft.updated_at = self._local_now()
        self.config.labels[label.label_id] = label
        self._append_event(
            "label_written",
            f"Wrote label {label.label_id} for object {object_number} (attribution version {attribution_version}).",
            draft_reference=draft.draft_reference,
            object_number=object_number,
            selection_reference=draft.selection_reference,
            selection_version_number=draft.selection_version_number,
        )
        return self._label_dict(label)

    @tool
    def update_object_label(
        self,
        label_id: str,
        label_heading: Optional[str] = None,
        interpretive_text: Optional[str] = None,
        source_line: Optional[str] = None,
        display_order: Optional[int] = None,
        is_featured: Optional[bool] = None,
    ) -> Dict[str, JsonValue]:
        """Change only the editorial fields of a label on an open draft, leaving every copied tombstone untouched.

        Args:
            label_id: Label identifier returned by write_object_label or get_guide_draft.
            label_heading: New optional headline; an explicit null clears it.
            interpretive_text: New body copy; must be non-empty before issue.
            source_line: New citation rendering; must be non-empty at issue when the item cites a library work.
            display_order: New position of the label in the guide (integer).
            is_featured: New editorial featured flag.

        Returns:
            dict: the label with its editorial fields and copied tombstones plus changed_fields. A changed maker,
            attribution version, credit line, rights URI or loan reference cannot be made here; it arrives only
            through a newly recorded selection version.
        """
        if not isinstance(label_id, str):
            raise _DeskError("VALIDATION_ERROR", "label_id must be a string.", "label_id")
        for name, value in (
            ("label_heading", label_heading),
            ("interpretive_text", interpretive_text),
            ("source_line", source_line),
        ):
            if value is not None and not isinstance(value, str):
                raise _DeskError("VALIDATION_ERROR", f"{name} must be a string or null.", name)
        if display_order is not None and not _is_int(display_order):
            raise _DeskError("VALIDATION_ERROR", "display_order must be an integer.", "display_order")
        if is_featured is not None and not isinstance(is_featured, bool):
            raise _DeskError("VALIDATION_ERROR", "is_featured must be a boolean.", "is_featured")
        label = self.config.labels.get(label_id)
        if label is None:
            raise _DeskError("LABEL_NOT_FOUND", "No label with that identifier exists on this desk.", "label_id")
        draft = self._open_draft(label.draft_reference)
        if (
            label_heading is None
            and interpretive_text is None
            and source_line is None
            and display_order is None
            and is_featured is None
        ):
            raise _DeskError("EMPTY_UPDATE", "Supply at least one editorial field to change.", "label_id")
        changed: List[str] = []
        if label_heading is not None:
            label.label_heading = label_heading
            changed.append("label_heading")
        if interpretive_text is not None:
            label.interpretive_text = interpretive_text
            changed.append("interpretive_text")
        if source_line is not None:
            label.source_line = source_line
            changed.append("source_line")
        if display_order is not None:
            label.display_order = display_order
            changed.append("display_order")
        if is_featured is not None:
            label.is_featured = is_featured
            changed.append("is_featured")
        draft.updated_at = self._local_now()
        self._append_event(
            "label_updated",
            f"Amended label {label_id} for object {label.object_number}: {', '.join(changed)}.",
            draft_reference=draft.draft_reference,
            object_number=label.object_number,
            selection_reference=draft.selection_reference,
            selection_version_number=draft.selection_version_number,
        )
        body = self._label_dict(label)
        body["changed_fields"] = changed
        return body

    @tool
    def write_guide_section(
        self,
        draft_reference: str,
        gallery_section_code: str,
        heading: str,
        body: str,
        display_order: Optional[int] = None,
    ) -> Dict[str, JsonValue]:
        """Write or replace the gallery-section panel for one section code used by the bound selection version.

        Args:
            draft_reference: Open draft that owns the section.
            gallery_section_code: Section code exactly as it appears on the bound selection items, e.g. HARBOR_WORK.
            heading: Editorial section heading; must not be blank.
            body: Editorial section narrative; must not be blank.
            display_order: Position of the panel; defaults to the code's first appearance order among the selection
                items on create, and is kept unchanged when omitted on replace.

        Returns:
            dict: the section (section_id, gallery_section_code, heading, body, display_order) and created, which is
            true for a new panel and false when the existing panel for that code was replaced.
        """
        if not isinstance(draft_reference, str):
            raise _DeskError("VALIDATION_ERROR", "draft_reference must be a string.", "draft_reference")
        if not isinstance(gallery_section_code, str):
            raise _DeskError("VALIDATION_ERROR", "gallery_section_code must be a string.", "gallery_section_code")
        if not isinstance(heading, str) or _blank(heading):
            raise _DeskError("VALIDATION_ERROR", "heading must be non-empty text.", "heading")
        if not isinstance(body, str) or _blank(body):
            raise _DeskError("VALIDATION_ERROR", "body must be non-empty text.", "body")
        if display_order is not None and not _is_int(display_order):
            raise _DeskError("VALIDATION_ERROR", "display_order must be an integer.", "display_order")
        draft = self._open_draft(draft_reference)
        record = self._sel(draft.selection_reference, draft.selection_version_number)
        first_order: Optional[int] = None
        for item in self._sorted_items(record):
            if item.gallery_section_code == gallery_section_code:
                first_order = item.display_order
                break
        if first_order is None:
            raise _DeskError(
                "SECTION_CODE_NOT_IN_SELECTION",
                f"The bound selection version uses no item in gallery section {gallery_section_code!r}.",
                "gallery_section_code",
            )
        existing: Optional[GuideSection] = None
        for section in self.config.sections.values():
            if section.draft_reference == draft.draft_reference and section.gallery_section_code == gallery_section_code:
                existing = section
                break
        if existing is None:
            section = GuideSection(
                section_id=self._next_section_id(),
                draft_reference=draft.draft_reference,
                gallery_section_code=gallery_section_code,
                heading=heading,
                body=body,
                display_order=first_order if display_order is None else display_order,
            )
            self.config.sections[section.section_id] = section
            created = True
            event_type = "section_written"
            detail = f"Wrote section {section.section_id} for {gallery_section_code}."
        else:
            existing.heading = heading
            existing.body = body
            if display_order is not None:
                existing.display_order = display_order
            section = existing
            created = False
            event_type = "section_updated"
            detail = f"Replaced section {section.section_id} for {gallery_section_code}."
        draft.updated_at = self._local_now()
        self._append_event(
            event_type,
            detail,
            draft_reference=draft.draft_reference,
            selection_reference=draft.selection_reference,
            selection_version_number=draft.selection_version_number,
        )
        body_out = self._section_dict(section)
        body_out["created"] = created
        return body_out

    @tool
    def remove_guide_section(self, draft_reference: str, section_id: str) -> Dict[str, JsonValue]:
        """Remove a section panel from an open draft, e.g. a carried-over code the newer selection version no longer uses.

        Args:
            draft_reference: Open draft that owns the section.
            section_id: Section identifier returned by write_guide_section or get_guide_draft.

        Returns:
            dict: section_id, draft_reference, gallery_section_code, removed (true) and remaining_section_codes for the
            draft. Labels are unaffected and an issued guide version's frozen sections are never touched.
        """
        if not isinstance(draft_reference, str):
            raise _DeskError("VALIDATION_ERROR", "draft_reference must be a string.", "draft_reference")
        if not isinstance(section_id, str):
            raise _DeskError("VALIDATION_ERROR", "section_id must be a string.", "section_id")
        draft = self._open_draft(draft_reference)
        section = self.config.sections.get(section_id)
        if section is None or section.draft_reference != draft.draft_reference:
            raise _DeskError(
                "SECTION_NOT_FOUND", "No section with that identifier exists on this draft.", "section_id"
            )
        code = section.gallery_section_code
        del self.config.sections[section_id]
        draft.updated_at = self._local_now()
        self._append_event(
            "section_removed",
            f"Removed section {section_id} for {code}.",
            draft_reference=draft.draft_reference,
            selection_reference=draft.selection_reference,
            selection_version_number=draft.selection_version_number,
        )
        return {
            "section_id": section_id,
            "draft_reference": draft.draft_reference,
            "gallery_section_code": code,
            "removed": True,
            "remaining_section_codes": [s.gallery_section_code for s in self._sections_of(draft.draft_reference)],
        }

    # ------------------------------------------------------------- readiness gate
    def _readiness(
        self, draft: GuideDraft
    ) -> Dict[str, JsonValue]:
        record = self.config.selection_versions.get(
            self._sel_key(draft.selection_reference, draft.selection_version_number)
        )
        blockers: List[Dict[str, JsonValue]] = []
        citable = self._citable(record)
        if not citable:
            blockers.append(
                {
                    "code": "SELECTION_NOT_CITABLE",
                    "object_number": None,
                    "gallery_section_code": None,
                    "message": "The bound selection version is not current with a released release.",
                }
            )
        items = self._sorted_items(record) if record is not None else []
        labels = self._labels_of(draft.draft_reference)
        labels_by_object = {label.object_number: label for label in labels}
        passing = 0
        item_rows: List[Dict[str, JsonValue]] = []
        for item in items:
            label = labels_by_object.get(item.object_number)
            row: Dict[str, JsonValue] = {
                "object_number": item.object_number,
                "attribution_version": item.attribution_version,
                "gallery_section_code": item.gallery_section_code,
                "label_id": label.label_id if label is not None else None,
                "attribution_matches": label is not None and label.attribution_version == item.attribution_version,
                "has_interpretive_text": label is not None and not _blank(label.interpretive_text),
                "has_source_line": label is not None
                and (item.library_work_id is None or not _blank(label.source_line)),
                "passes": False,
            }
            if label is None or label.attribution_version != item.attribution_version:
                message = (
                    "No label exists for this selection item."
                    if label is None
                    else (
                        f"Label {label.label_id} cites attribution version {label.attribution_version} but the "
                        f"selection item records {item.attribution_version}; a revised attribution requires a new "
                        "selection version."
                    )
                )
                blockers.append(
                    {
                        "code": "MISSING_LABEL",
                        "object_number": item.object_number,
                        "gallery_section_code": item.gallery_section_code,
                        "message": message,
                    }
                )
                item_rows.append(row)
                continue
            if _blank(label.interpretive_text):
                blockers.append(
                    {
                        "code": "MISSING_INTERPRETIVE_TEXT",
                        "object_number": item.object_number,
                        "gallery_section_code": item.gallery_section_code,
                        "message": "This label has no body copy.",
                    }
                )
            if item.library_work_id is not None and _blank(label.source_line):
                blockers.append(
                    {
                        "code": "MISSING_SOURCE_LINE",
                        "object_number": item.object_number,
                        "gallery_section_code": item.gallery_section_code,
                        "message": "This item cites a library work, so its label needs a source line.",
                    }
                )
            row["passes"] = bool(row["has_interpretive_text"]) and bool(row["has_source_line"])
            if row["passes"]:
                passing += 1
            item_rows.append(row)
        for label in labels:
            if record is not None and label.object_number not in [i.object_number for i in items]:
                blockers.append(
                    {
                        "code": "MISSING_LABEL",
                        "object_number": label.object_number,
                        "gallery_section_code": label.gallery_section_code,
                        "message": f"Label {label.label_id} names an object that is not in the bound selection version.",
                    }
                )
        section_codes = [s.gallery_section_code for s in self._sections_of(draft.draft_reference)]
        used: List[str] = []
        for label in labels:
            if label.gallery_section_code not in used:
                used.append(label.gallery_section_code)
        for code in used:
            if code not in section_codes:
                blockers.append(
                    {
                        "code": "MISSING_SECTION",
                        "object_number": None,
                        "gallery_section_code": code,
                        "message": "Labels use this gallery section but the draft has no section for it.",
                    }
                )
        if _blank(draft.guide_title):
            blockers.append(
                {
                    "code": "MISSING_GUIDE_TITLE",
                    "object_number": None,
                    "gallery_section_code": None,
                    "message": "The draft needs a front-matter guide title.",
                }
            )
        return {
            "ready": len(blockers) == 0,
            "blockers": blockers,
            "selection_citable": citable,
            "item_count": len(items),
            "label_count": len(labels),
            "section_count": len(section_codes),
            "labels_passing": passing,
            "items": item_rows,
        }

    @tool
    def check_guide_readiness(self, draft_reference: str) -> Dict[str, JsonValue]:
        """Dry-run the issue gate for one draft and report which coded blockers must clear before a guide version can be issued.

        Args:
            draft_reference: Draft to evaluate; drafts in any status can be re-inspected.

        Returns:
            dict: ready, selection_citable, item/label/section counts, labels_passing, per-item label coverage rows and a
            blockers array of {code, object_number, gallery_section_code, message}. Nothing is persisted or changed.
        """
        if not isinstance(draft_reference, str):
            raise _DeskError("VALIDATION_ERROR", "draft_reference must be a string.", "draft_reference")
        draft = self._draft(draft_reference)
        gate = self._readiness(draft)
        body: Dict[str, JsonValue] = {
            "draft_reference": draft.draft_reference,
            "status": draft.status,
            "ready": gate["ready"],
            "selection_reference": draft.selection_reference,
            "selection_version_number": draft.selection_version_number,
            "selection_citable": gate["selection_citable"],
            "item_count": gate["item_count"],
            "label_count": gate["label_count"],
            "section_count": gate["section_count"],
            "labels_passing": gate["labels_passing"],
            "items": gate["items"],
            "blockers": gate["blockers"],
        }
        return body

    @tool
    def discard_guide_draft(self, draft_reference: str) -> Dict[str, JsonValue]:
        """Discard an unsent draft so a mis-keyed or abandoned attempt never reaches the publications desk.

        Args:
            draft_reference: Draft to discard; it must not already be issued.

        Returns:
            dict: the draft summary with status 'discarded', its binding, abandoned supersession link, label and
            section counts and updated_at. The draft, its labels and sections stay readable but can no longer be
            amended or issued.
        """
        if not isinstance(draft_reference, str):
            raise _DeskError("VALIDATION_ERROR", "draft_reference must be a string.", "draft_reference")
        draft = self._draft(draft_reference)
        if draft.status == "issued":
            raise _DeskError(
                "DRAFT_ALREADY_ISSUED",
                f"Draft {draft_reference} already became guide version {draft.issued_guide_version}; "
                "supersede or withdraw that version instead of discarding the draft.",
                "draft_reference",
            )
        if draft.status == "discarded":
            raise _DeskError(
                "DRAFT_ALREADY_DISCARDED", f"Draft {draft_reference} is already discarded.", "draft_reference"
            )
        draft.status = "discarded"
        draft.updated_at = self._local_now()
        self._append_event(
            "draft_discarded",
            f"Discarded draft {draft_reference}; nothing was published.",
            draft_reference=draft_reference,
            selection_reference=draft.selection_reference,
            selection_version_number=draft.selection_version_number,
        )
        return self._draft_summary(draft)

    @tool
    def issue_guide_version(self, draft_reference: str) -> Dict[str, JsonValue]:
        """Run the readiness gate for real and mint the next numbered, immutable guide version bound to the exact selection release.

        Args:
            draft_reference: Open draft to issue; it must pass the gate and, when another guide version is still
                'issued', it must claim supersedes_guide_version with a reference-list reason code.

        Returns:
            dict: the issued version (guide_version_number, gallery_name, opens_on, closes_on, front matter, selection
            binding, issued_at in America/Chicago and UTC, issued_after_freeze, status) with frozen labels and
            sections, plus superseded_predecessor when an earlier version was replaced.
        """
        if not isinstance(draft_reference, str):
            raise _DeskError("VALIDATION_ERROR", "draft_reference must be a string.", "draft_reference")
        draft = self._open_draft(draft_reference)
        record = self._sel(draft.selection_reference, draft.selection_version_number)
        predecessor: Optional[GuideVersion] = None
        if draft.supersedes_guide_version is not None:
            predecessor = self.config.guide_versions.get(str(draft.supersedes_guide_version))
            if predecessor is None:
                raise _DeskError(
                    "SUPERSEDES_TARGET_UNKNOWN",
                    f"No guide version {draft.supersedes_guide_version} has been issued.",
                    "supersedes_guide_version",
                )
            if predecessor.status != "issued":
                raise _DeskError(
                    "SUPERSEDES_ALREADY_SUPERSEDED",
                    f"Guide version {predecessor.guide_version_number} is already {predecessor.status} and cannot be "
                    "superseded.",
                    "supersedes_guide_version",
                )
            if _blank(draft.supersession_reason_code) or draft.supersession_reason_code not in SUPERSESSION_REASON_CODES:
                raise _DeskError(
                    "MISSING_SUPERSESSION_REASON",
                    "A supersession_reason_code from the reference list is required when the draft claims to supersede "
                    "a guide version.",
                    "supersession_reason_code",
                )
        if not self._citable(record):
            raise _DeskError(
                "SELECTION_NOT_CITABLE",
                f"The bound selection version is not citable (standing {record.standing!r}, release "
                f"{record.release_status!r}); record the curator's newer released version and open a new draft.",
                "version_number",
            )
        for other in self.config.guide_versions.values():
            if other.status == "issued" and (
                predecessor is None or other.guide_version_number != predecessor.guide_version_number
            ):
                raise _DeskError(
                    "SUPERSESSION_REQUIRED",
                    f"Guide version {other.guide_version_number} is still issued; set supersedes_guide_version and a "
                    "supersession_reason_code on this draft so at most one version is current.",
                    "draft_reference",
                )
        gate = self._readiness(draft)
        if not gate["ready"]:
            blockers = gate["blockers"]
            first = blockers[0] if isinstance(blockers, list) and blockers else {}
            code = first.get("code") if isinstance(first, dict) else None
            raise _DeskError(
                "READINESS_FAILED",
                f"The draft does not pass the issue gate ({code}); see blockers from check_guide_readiness.",
                "draft_reference",
            )

        items_by_object = {item.object_number: item for item in record.items}
        frozen_labels: List[ObjectLabel] = []
        for label in self._labels_of(draft.draft_reference):
            item = items_by_object.get(label.object_number)
            if item is None:
                raise _DeskError(
                    "LABEL_OBJECT_NOT_IN_SELECTION",
                    f"Label {label.label_id} names object {label.object_number!r}, which is not in the bound selection "
                    "version.",
                    "draft_reference",
                )
            if item.attribution_version != label.attribution_version:
                raise _DeskError(
                    "ATTRIBUTION_VERSION_MISMATCH",
                    f"Label {label.label_id} cites attribution version {label.attribution_version} but the selection "
                    f"item records {item.attribution_version}; issue requires a new selection version.",
                    "attribution_version",
                )
            fresh = self._label_from_item(item, draft.draft_reference, label.label_id)
            fresh.display_order = label.display_order
            fresh.is_featured = label.is_featured
            fresh.label_heading = label.label_heading
            fresh.interpretive_text = label.interpretive_text
            fresh.source_line = label.source_line
            frozen_labels.append(fresh)
        frozen_sections = [
            GuideSection(**section.model_dump()) for section in self._sections_of(draft.draft_reference)
        ]

        while True:
            number = self.config.exhibition.next_guide_version_number
            self.config.exhibition.next_guide_version_number += 1
            if str(number) not in self.config.guide_versions:
                break
        now_utc = self._now_utc()
        local = _to_local(now_utc)
        exhibition = self.config.exhibition
        version = GuideVersion(
            guide_version_number=number,
            exhibition_reference=record.exhibition_reference,
            gallery_name=exhibition.gallery_name,
            opens_on=exhibition.opens_on,
            closes_on=exhibition.closes_on,
            guide_title=draft.guide_title if draft.guide_title is not None else "",
            guide_subtitle=draft.guide_subtitle,
            introduction=draft.introduction,
            selection_reference=draft.selection_reference,
            selection_version_number=draft.selection_version_number,
            release_reference=draft.release_reference,
            issued_at=local.isoformat(),
            issued_at_utc=now_utc.isoformat(),
            issued_after_freeze=local.date().isoformat() > exhibition.guide_freeze_on,
            status="issued",
            supersedes_version=draft.supersedes_guide_version,
            supersession_reason_code=draft.supersession_reason_code,
            superseded_by_version=None,
            withdrawal_reason_code=None,
            withdrawn_at=None,
            selection_standing=record.standing,
            label_count=len(frozen_labels),
            section_count=len(frozen_sections),
            labels=frozen_labels,
            sections=frozen_sections,
        )
        self.config.guide_versions[str(number)] = version
        superseded_payload: Optional[Dict[str, JsonValue]] = None
        if predecessor is not None:
            predecessor.status = "superseded"
            predecessor.superseded_by_version = number
            superseded_payload = {
                "guide_version_number": predecessor.guide_version_number,
                "status": predecessor.status,
                "superseded_by_version": predecessor.superseded_by_version,
            }
        draft.status = "issued"
        draft.issued_guide_version = number
        draft.updated_at = local.isoformat()
        if predecessor is not None:
            detail = (
                f"Issued guide version {number} from selection {draft.selection_reference} version "
                f"{draft.selection_version_number}; superseded guide version {predecessor.guide_version_number} "
                f"({draft.supersession_reason_code})."
            )
        else:
            detail = (
                f"Issued guide version {number} from selection {draft.selection_reference} version "
                f"{draft.selection_version_number}."
            )
        self._append_event(
            "guide_version_issued",
            detail,
            draft_reference=draft.draft_reference,
            guide_version_number=number,
            selection_reference=draft.selection_reference,
            selection_version_number=draft.selection_version_number,
        )
        body = version.model_dump()
        if superseded_payload is not None:
            body["superseded_predecessor"] = superseded_payload
        return body

    @tool
    def withdraw_guide_version(
        self,
        guide_version_number: int,
        reason_code: Literal[
            "ISSUED_IN_ERROR",
            "CITED_WRONG_SELECTION_VERSION",
            "SELECTION_RELEASE_WITHDRAWN",
            "OBJECT_NOT_ON_DISPLAY",
            "SUPERSEDED_BEFORE_PUBLICATION",
        ],
    ) -> Dict[str, JsonValue]:
        """Terminally retract an issued guide version with a coded reason, keeping the version and its trail readable.

        Args:
            guide_version_number: Number of the guide version to retract.
            reason_code: One of ISSUED_IN_ERROR, CITED_WRONG_SELECTION_VERSION, SELECTION_RELEASE_WITHDRAWN,
                OBJECT_NOT_ON_DISPLAY, SUPERSEDED_BEFORE_PUBLICATION.

        Returns:
            dict: the version summary with status 'withdrawn', withdrawal_reason_code, withdrawn_at, its binding and
            supersession chain, selection_standing and label/section counts. The number is never reused; the
            publications coordinator acts on the returned status.
        """
        if not _is_int(guide_version_number):
            raise _DeskError(
                "VALIDATION_ERROR", "guide_version_number must be an integer.", "guide_version_number"
            )
        version = self.config.guide_versions.get(str(guide_version_number))
        if version is None:
            raise _DeskError(
                "GUIDE_VERSION_NOT_FOUND",
                "No guide version has been issued with that number.",
                "guide_version_number",
            )
        if not isinstance(reason_code, str) or reason_code not in WITHDRAWAL_REASON_CODES:
            raise _DeskError(
                "INVALID_REASON_CODE",
                "The reason code is not one of this desk's withdrawal codes.",
                "reason_code",
            )
        if version.status == "withdrawn":
            raise _DeskError(
                "GUIDE_VERSION_ALREADY_WITHDRAWN",
                f"Guide version {guide_version_number} is already withdrawn.",
                "guide_version_number",
            )
        version.status = "withdrawn"
        version.withdrawal_reason_code = reason_code
        version.withdrawn_at = self._local_now()
        self._append_event(
            "guide_version_withdrawn",
            f"Withdrew guide version {guide_version_number} ({reason_code}).",
            guide_version_number=guide_version_number,
            selection_reference=version.selection_reference,
            selection_version_number=version.selection_version_number,
        )
        return self._version_summary(version)

    @tool
    def get_guide_version(self, guide_version_number: int) -> Dict[str, JsonValue]:
        """Read back one numbered guide version in full: labels, sections, binding and the supersession/withdrawal chain.

        Args:
            guide_version_number: Number of the guide version to read, e.g. 2.

        Returns:
            dict: the immutable version with the dates rendered at issue, its bound selection reference, version and
            release, status, supersession and withdrawal fields, selection_standing as last read upstream, and all
            frozen labels and sections. Available in every status.
        """
        if not _is_int(guide_version_number):
            raise _DeskError(
                "VALIDATION_ERROR", "guide_version_number must be an integer.", "guide_version_number"
            )
        version = self.config.guide_versions.get(str(guide_version_number))
        if version is None:
            raise _DeskError(
                "GUIDE_VERSION_NOT_FOUND",
                "No guide version has been issued with that number.",
                "guide_version_number",
            )
        return version.model_dump()

    @tool
    def list_guide_versions(
        self,
        status: Optional[Literal["issued", "superseded", "withdrawn"]] = None,
        selection_reference: Optional[str] = None,
        version_number: Optional[int] = None,
    ) -> Dict[str, JsonValue]:
        """List issued guide versions newest first, filterable by status and by the bound selection version.

        Args:
            status: Restrict to one guide version status: 'issued', 'superseded' or 'withdrawn'. Omit for all.
            selection_reference: Restrict to versions bound to this selection identifier.
            version_number: Restrict to versions bound to this selection version number (an integer); combine with
                selection_reference for an exact bound pair.

        Returns:
            dict: guide_versions (summary rows without label bodies: number, status, title, selection binding,
            selection_standing, issued_at, issued_after_freeze, supersession and withdrawal fields, label and section
            counts) newest first, and count. Use get_guide_version for the frozen text.
        """
        if status is not None and status not in GUIDE_VERSION_STATUS_VALUES:
            raise _DeskError(
                "VALIDATION_ERROR", f"status must be one of {GUIDE_VERSION_STATUS_VALUES}.", "status"
            )
        if selection_reference is not None and not isinstance(selection_reference, str):
            raise _DeskError("VALIDATION_ERROR", "selection_reference must be a string.", "selection_reference")
        if version_number is not None and not _is_int(version_number):
            raise _DeskError("VALIDATION_ERROR", "version_number must be an integer.", "version_number")
        rows = sorted(
            self.config.guide_versions.values(), key=lambda v: v.guide_version_number, reverse=True
        )
        out: List[Dict[str, JsonValue]] = []
        for version in rows:
            if status is not None and version.status != status:
                continue
            if selection_reference is not None and version.selection_reference != selection_reference:
                continue
            if version_number is not None and version.selection_version_number != version_number:
                continue
            out.append(self._version_summary(version))
        return {"guide_versions": out, "count": len(out)}

    @tool
    def list_guide_events(
        self, guide_version_number: Optional[int] = None, draft_reference: Optional[str] = None
    ) -> Dict[str, JsonValue]:
        """Return the append-only audit trail of this desk, for the whole case or one guide version or draft.

        Args:
            guide_version_number: Restrict to events concerning this guide version (an integer).
            draft_reference: Restrict to events concerning this draft, e.g. DRAFT-0001.

        Returns:
            dict: events in ascending audit order (event_id, occurred_at in America/Chicago, event_type, draft,
            guide version, object number, selection reference and version, detail) and count. Never refuses; an empty
            result is an empty list.
        """
        if guide_version_number is not None and not _is_int(guide_version_number):
            raise _DeskError(
                "VALIDATION_ERROR", "guide_version_number must be an integer.", "guide_version_number"
            )
        if draft_reference is not None and not isinstance(draft_reference, str):
            raise _DeskError("VALIDATION_ERROR", "draft_reference must be a string.", "draft_reference")
        out: List[Dict[str, JsonValue]] = []
        for event in sorted(self.config.events, key=lambda e: e.event_id):
            if guide_version_number is not None and event.guide_version_number != guide_version_number:
                continue
            if draft_reference is not None and event.draft_reference != draft_reference:
                continue
            out.append(self._event_dict(event))
        return {"events": out, "count": len(out)}


TOOL_CLASS = ExhibitionDesk


def _wrap_tool(fn):
    """Convert desk refusals into the documented error envelope without touching state."""

    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except _DeskError as exc:
            return exc.to_dict()
        except (TypeError, ValueError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc)}}

    return wrapper


for _name, _attr in list(vars(ExhibitionDesk).items()):
    if _name.startswith("_") or not callable(_attr) or isinstance(_attr, type):
        continue
    setattr(ExhibitionDesk, _name, _wrap_tool(_attr))

TOOL_CLASS = ExhibitionDesk
