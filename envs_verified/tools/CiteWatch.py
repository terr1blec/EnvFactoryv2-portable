"""CiteWatch — the legal editor's currency register for Clearwater Community Legal Clinic.

Simulator-local adaptation: no vendor endpoint is reproduced. Every JSON envelope,
identifier format and notice record here is this simulator's own design, grounded in
Florida primary-law citation practice and citator-style treatment vocabularies.
"""

from __future__ import annotations

from datetime import date, datetime, timezone, timedelta
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

CLINIC_TZ_OFFSET = timedelta(hours=-4)  # America/New_York, EDT, on 2026-07-20

NOTICE_KINDS = ["amendment", "repeal", "overruling", "receding"]
RELIANCE_EFFECTS = [
    "supersedes_version",
    "removes_authority",
    "overrules_precedent",
    "qualifies_reliance",
]
STANDING_CODES = [
    "clear",
    "change_pending",
    "superseded",
    "repealed",
    "overruled",
    "qualified",
    "untracked",
]
WITHDRAWAL_REASON_CODES = [
    "published_in_error",
    "wrong_source_version_keyed",
    "authority_citation_incorrect",
    "duplicate_notice",
]
RETIREMENT_REASON_CODES = [
    "superseded_in_corpus",
    "wrongly_tracked",
    "source_removed_from_index",
]
SOURCE_KINDS = ["statute", "regulation", "court_rule", "case_digest"]
JURISDICTIONS = ["FL", "US-federal"]

KIND_TO_EFFECT: Dict[str, str] = {
    "amendment": "supersedes_version",
    "repeal": "removes_authority",
    "overruling": "overrules_precedent",
    "receding": "qualifies_reliance",
}
EFFECT_TO_STANDING: Dict[str, str] = {
    "supersedes_version": "superseded",
    "removes_authority": "repealed",
    "overrules_precedent": "overruled",
    "qualifies_reliance": "qualified",
}
LAPSE_EFFECTS = {"supersedes_version", "removes_authority", "overrules_precedent"}

NoticeKind = Literal["amendment", "repeal", "overruling", "receding"]
RelianceEffect = Literal[
    "supersedes_version", "removes_authority", "overrules_precedent", "qualifies_reliance"
]
StandingCode = Literal[
    "clear", "change_pending", "superseded", "repealed", "overruled", "qualified", "untracked"
]
WithdrawalReasonCode = Literal[
    "published_in_error",
    "wrong_source_version_keyed",
    "authority_citation_incorrect",
    "duplicate_notice",
]
RetirementReasonCode = Literal[
    "superseded_in_corpus", "wrongly_tracked", "source_removed_from_index"
]
SourceKind = Literal["statute", "regulation", "court_rule", "case_digest"]
Jurisdiction = Literal["FL", "US-federal"]
TrackingStatus = Literal["tracked", "retired"]
NoticeStatus = Literal["draft", "published", "withdrawn", "discarded"]
EventType = Literal[
    "tracked",
    "reinstated",
    "retired",
    "draft_created",
    "draft_updated",
    "draft_discarded",
    "published",
    "corrected",
    "withdrawn",
]
DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]


# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #


class TrackedSourceVersion(BaseModel):
    source_identifier: str = Field(description="Shared source identifier minted by StatuteShelf.")
    version_number: int = Field(ge=1, description="Shared version number of the watched source.")
    official_citation: str = Field(description="Official citation as peers print it.")
    source_kind: SourceKind = Field(description="Closed corpus vocabulary.")
    jurisdiction: Jurisdiction = Field(description="Closed corpus vocabulary.")
    edition_label: str = Field(description="Edition the watched version belongs to.")
    version_effective_date: DateStr = Field(description="Local date the watched version took effect.")
    tracked_on: DateStr = Field(description="Clinic business date the watch entry was added.")
    tracking_status: TrackingStatus = Field(default="tracked")
    retirement_reason_code: Optional[RetirementReasonCode] = Field(default=None)
    retired_at: Optional[DateTimeStr] = Field(default=None)
    retired_business_date: Optional[DateStr] = Field(default=None)


class NoticeRevision(BaseModel):
    revision_number: int = Field(ge=1)
    correction_reason: Optional[str] = Field(default=None)
    changed_fields: Dict[str, Optional[Union[str, int]]] = Field(default_factory=dict)
    recorded_at: DateTimeStr
    recorded_business_date: DateStr


class WithdrawalRecord(BaseModel):
    withdrawn_at: DateTimeStr
    withdrawn_business_date: DateStr
    withdrawal_reason_code: WithdrawalReasonCode
    withdrawal_note: str


class CurrencyNotice(BaseModel):
    draft_id: str
    notice_reference: Optional[str] = Field(default=None)
    status: NoticeStatus = Field(default="draft")
    source_identifier: str
    version_number: int = Field(ge=1)
    notice_kind: NoticeKind
    reliance_effect: RelianceEffect
    effective_date: DateStr
    authority_citation: str
    affected_anchor_path: Optional[str] = Field(default=None)
    headline: str
    effect_statement: str
    limitation_statement: Optional[str] = Field(default=None)
    successor_version_number: Optional[int] = Field(default=None)
    current_revision_number: int = Field(default=0, ge=0)
    published_at: Optional[DateTimeStr] = Field(default=None)
    published_business_date: Optional[DateStr] = Field(default=None)
    withdrawal: Optional[WithdrawalRecord] = Field(default=None)
    discard_reason: Optional[str] = Field(default=None)
    discarded_at: Optional[DateTimeStr] = Field(default=None)
    discarded_business_date: Optional[DateStr] = Field(default=None)
    revisions: List[NoticeRevision] = Field(default_factory=list)


class NoticeEvent(BaseModel):
    event_type: EventType
    occurred_at: DateTimeStr
    business_date: DateStr
    notice_reference: Optional[str] = Field(default=None)
    draft_id: Optional[str] = Field(default=None)
    source_identifier: str
    version_number: int = Field(ge=1)
    detail: str


class MainModel(BaseModel):
    current_time: DateTimeStr = Field(default="2026-07-20T14:00:00+00:00")
    notice_seq: int = Field(default=0, ge=0)
    draft_seq: int = Field(default=0, ge=0)
    tracked_versions: Dict[str, TrackedSourceVersion] = Field(default_factory=dict)
    notices: Dict[str, CurrencyNotice] = Field(default_factory=dict)
    notice_events: List[NoticeEvent] = Field(default_factory=list)


DATABASE_SCHEMA = [
    TrackedSourceVersion,
    NoticeRevision,
    WithdrawalRecord,
    CurrencyNotice,
    NoticeEvent,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/tracked_versions",
        "/notices",
        "/notice_events",
    ],
    "advance": [],
    "protected": [
        "/notice_seq",
        "/draft_seq",
        "/notices/*/notice_reference",
        "/notices/*/status",
        "/notices/*/current_revision_number",
        "/notices/*/published_at",
        "/notices/*/published_business_date",
        "/notices/*/revisions",
        "/notices/*/withdrawal",
        "/notices/*/notice_kind",
        "/notices/*/reliance_effect",
        "/notices/*/source_identifier",
        "/notices/*/version_number",
        "/notice_events",
    ],
    "collections": {},
}


# --------------------------------------------------------------------------- #
# Fixtures — the ten watch entries the clinic's index holds at 10:00 Monday.
# All at version 1, tracked 2026-07-13, with no notices.
# --------------------------------------------------------------------------- #

_OPENING_VERSIONS = [
    ("FL-STAT-83.56", "Fla. Stat. § 83.56", "statute", "FL", "2025 Florida Statutes", "2025-07-01"),
    ("FL-STAT-83.57", "Fla. Stat. § 83.57", "statute", "FL", "2025 Florida Statutes", "2025-07-01"),
    ("FL-STAT-83.59", "Fla. Stat. § 83.59", "statute", "FL", "2025 Florida Statutes", "2025-07-01"),
    ("FL-STAT-83.60", "Fla. Stat. § 83.60", "statute", "FL", "2025 Florida Statutes", "2025-07-01"),
    ("FL-STAT-83.49", "Fla. Stat. § 83.49", "statute", "FL", "2025 Florida Statutes", "2025-07-01"),
    ("FL-STAT-683.01", "Fla. Stat. § 683.01", "statute", "FL", "2025 Florida Statutes", "2025-07-01"),
    ("FL-RJA-2.514", "Fla. R. Jud. Admin. 2.514", "court_rule", "FL", "2025 Florida Rules of Judicial Administration", "2025-01-01"),
    ("FL-RCP-1.090", "Fla. R. Civ. P. 1.090", "court_rule", "FL", "2025 Florida Rules of Civil Procedure", "2025-01-01"),
    ("US-CFR-982.310", "24 C.F.R. § 982.310", "regulation", "US-federal", "2025 edition", "2025-04-01"),
    ("US-SCT-535-125", "HUD v. Rucker, 535 U.S. 125 (2002)", "case_digest", "US-federal", "2002 bound volume", "2002-03-26"),
]


def _opening_config() -> dict:
    tracked: Dict[str, TrackedSourceVersion] = {}
    for ident, citation, kind, juris, edition, veff in _OPENING_VERSIONS:
        entry = TrackedSourceVersion(
            source_identifier=ident,
            version_number=1,
            official_citation=citation,
            source_kind=kind,
            jurisdiction=juris,
            edition_label=edition,
            version_effective_date=veff,
            tracked_on="2026-07-13",
            tracking_status="tracked",
        )
        tracked[f"{ident}|1"] = entry
    return {
        "current_time": "2026-07-20T14:00:00+00:00",
        "notice_seq": 0,
        "draft_seq": 0,
        "tracked_versions": {k: v.model_dump() for k, v in tracked.items()},
        "notices": {},
        "notice_events": [],
    }


# --------------------------------------------------------------------------- #
# Date / clock helpers
# --------------------------------------------------------------------------- #


def _parse_date(value: str, field_name: str) -> str:
    """Strict YYYY-MM-DD parsing; the parsed date must round-trip exactly."""
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a YYYY-MM-DD string.")
    text = value
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise ValueError(f"{field_name} must be a calendar date in YYYY-MM-DD form.")
    try:
        parsed = date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{field_name} is not a valid calendar date: {exc}") from exc
    if parsed.isoformat() != text:
        raise ValueError(f"{field_name} must be a calendar date in YYYY-MM-DD form.")
    return text


def _business_date(current_time: str) -> str:
    """America/New_York local calendar date of a UTC instant."""
    instant = datetime.fromisoformat(current_time)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    return (instant.astimezone(timezone(CLINIC_TZ_OFFSET))).date().isoformat()


def _vkey(source_identifier: str, version_number: int) -> str:
    return f"{source_identifier}|{version_number}"


def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _require_int(value, field_name: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an integer.")
    if minimum is not None and value < minimum:
        raise ValueError(f"{field_name} must be at least {minimum}.")
    return value


def _require_text(value, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string.")
    if not value.strip():
        raise ValueError(f"{field_name} must not be blank.")
    return value


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class CiteWatch:
    """The legal editor's currency register."""

    def __init__(self, config: dict):
        if not config:
            config = _opening_config()
        self.config = MainModel(**config)

    # -- internal helpers -------------------------------------------------- #

    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> str:
        return _business_date(self.config.current_time)

    def _version(self, source_identifier: str, version_number: int) -> Optional[TrackedSourceVersion]:
        return self.config.tracked_versions.get(_vkey(source_identifier, version_number))

    def _event(
        self,
        event_type: str,
        source_identifier: str,
        version_number: int,
        detail: str,
        notice_reference: Optional[str] = None,
        draft_id: Optional[str] = None,
    ) -> None:
        self.config.notice_events.append(
            NoticeEvent(
                event_type=event_type,
                occurred_at=self._now(),
                business_date=self._today(),
                notice_reference=notice_reference,
                draft_id=draft_id,
                source_identifier=source_identifier,
                version_number=version_number,
                detail=detail,
            )
        )

    def _active_notices(self, source_identifier: str, version_number: int) -> List[CurrencyNotice]:
        """Published, non-withdrawn notices on the version."""
        rows = [
            n
            for n in self.config.notices.values()
            if n.source_identifier == source_identifier
            and n.version_number == version_number
            and n.status == "published"
            and n.withdrawal is None
        ]
        return rows

    def _standing(self, source_identifier: str, version_number: int, as_of: str) -> dict:
        """Compute standing for one exact source version at a local calendar date."""
        entry = self._version(source_identifier, version_number)
        active = self._active_notices(source_identifier, version_number)

        if entry is None:
            return {
                "source_identifier": source_identifier,
                "version_number": version_number,
                "as_of_date": as_of,
                "standing_code": "untracked",
                "reliance_permitted": True,
                "reliance_note": (
                    "This source version is not on the clinic's currency watch list. "
                    "Reliance is not prohibited by CiteWatch, but this is not an assurance "
                    "of currency; ask the legal editor to track the version."
                ),
                "tracked": False,
                "tracking_status": None,
                "governing_notice": None,
                "pending_notices": [],
                "notice_count": 0,
            }

        in_force = [n for n in active if n.effective_date <= as_of]
        pending = [n for n in active if n.effective_date > as_of]
        in_force.sort(
            key=lambda n: (n.effective_date, n.published_at or "", n.current_revision_number),
            reverse=True,
        )
        pending.sort(key=lambda n: (n.effective_date, n.notice_reference or ""))

        base = {
            "source_identifier": source_identifier,
            "version_number": version_number,
            "as_of_date": as_of,
            "tracked": True,
            "tracking_status": entry.tracking_status,
            "pending_notices": [self._pending_row(n) for n in pending],
            "notice_count": len(active),
        }

        if in_force:
            gov = in_force[0]
            code = EFFECT_TO_STANDING[gov.reliance_effect]
            permitted = gov.reliance_effect not in LAPSE_EFFECTS
            if gov.reliance_effect == "qualifies_reliance":
                note = (
                    f"Reliance on version {version_number} is permitted as of {as_of} only for the "
                    f"limited proposition stated in notice {gov.notice_reference} "
                    f"(effective {gov.effective_date}): {gov.limitation_statement}"
                )
            else:
                note = (
                    f"Reliance on version {version_number} is not permitted as of {as_of}; notice "
                    f"{gov.notice_reference} ({gov.notice_kind}) takes effect {gov.effective_date}."
                )
            base.update(
                {
                    "standing_code": code,
                    "reliance_permitted": permitted,
                    "reliance_note": note,
                    "governing_notice": self._governing_row(gov),
                }
            )
            return base

        if pending:
            first = pending[0]
            base.update(
                {
                    "standing_code": "change_pending",
                    "reliance_permitted": True,
                    "reliance_note": (
                        f"Reliance on version {version_number} is permitted as of {as_of}, but notice "
                        f"{first.notice_reference} takes effect {first.effective_date}."
                    ),
                    "governing_notice": None,
                }
            )
            return base

        base.update(
            {
                "standing_code": "clear",
                "reliance_permitted": True,
                "reliance_note": (
                    f"Version {version_number} is under currency watch and carries no notice "
                    f"effective as of {as_of}."
                ),
                "governing_notice": None,
            }
        )
        return base

    @staticmethod
    def _governing_row(n: CurrencyNotice) -> dict:
        return {
            "notice_reference": n.notice_reference,
            "notice_kind": n.notice_kind,
            "reliance_effect": n.reliance_effect,
            "effective_date": n.effective_date,
            "headline": n.headline,
            "effect_statement": n.effect_statement,
            "limitation_statement": n.limitation_statement,
            "successor_version_number": n.successor_version_number,
            "current_revision_number": n.current_revision_number,
        }

    @staticmethod
    def _pending_row(n: CurrencyNotice) -> dict:
        return {
            "notice_reference": n.notice_reference,
            "notice_kind": n.notice_kind,
            "reliance_effect": n.reliance_effect,
            "effective_date": n.effective_date,
            "headline": n.headline,
            "effect_statement": n.effect_statement,
            "limitation_statement": n.limitation_statement,
            "current_revision_number": n.current_revision_number,
        }

    @staticmethod
    def _notice_summary(n: CurrencyNotice) -> dict:
        return {
            "notice_reference": n.notice_reference,
            "draft_id": n.draft_id,
            "source_identifier": n.source_identifier,
            "version_number": n.version_number,
            "notice_kind": n.notice_kind,
            "reliance_effect": n.reliance_effect,
            "effective_date": n.effective_date,
            "status": n.status,
            "current_revision_number": n.current_revision_number,
            "published_business_date": n.published_business_date,
            "headline": n.headline,
        }

    @staticmethod
    def _notice_public(n: CurrencyNotice) -> dict:
        return {
            "notice_reference": n.notice_reference,
            "draft_id": n.draft_id,
            "status": n.status,
            "source_identifier": n.source_identifier,
            "version_number": n.version_number,
            "notice_kind": n.notice_kind,
            "reliance_effect": n.reliance_effect,
            "effective_date": n.effective_date,
            "authority_citation": n.authority_citation,
            "affected_anchor_path": n.affected_anchor_path,
            "headline": n.headline,
            "effect_statement": n.effect_statement,
            "limitation_statement": n.limitation_statement,
            "successor_version_number": n.successor_version_number,
            "current_revision_number": n.current_revision_number,
            "published_at": n.published_at,
            "published_business_date": n.published_business_date,
            "withdrawal": n.withdrawal.model_dump() if n.withdrawal else None,
        }

    @staticmethod
    def _revision_public(r: NoticeRevision) -> dict:
        return {
            "revision_number": r.revision_number,
            "correction_reason": r.correction_reason,
            "changed_fields": dict(r.changed_fields),
            "recorded_at": r.recorded_at,
            "recorded_business_date": r.recorded_business_date,
        }

    @staticmethod
    def _event_public(e: NoticeEvent) -> dict:
        return {
            "event_type": e.event_type,
            "occurred_at": e.occurred_at,
            "business_date": e.business_date,
            "notice_reference": e.notice_reference,
            "draft_id": e.draft_id,
            "source_identifier": e.source_identifier,
            "version_number": e.version_number,
            "detail": e.detail,
        }

    def _notice_by_draft(self, draft_id: str) -> Optional[CurrencyNotice]:
        for n in self.config.notices.values():
            if n.draft_id == draft_id:
                return n
        return None

    def _notice_by_reference(self, notice_reference: str) -> Optional[CurrencyNotice]:
        for n in self.config.notices.values():
            if n.notice_reference == notice_reference:
                return n
        return None

    def _check_publishable(self, n: CurrencyNotice) -> Optional[dict]:
        """Eligibility checks shared by create, update and publish."""
        entry = self._version(n.source_identifier, n.version_number)
        if entry is None:
            return _refusal(
                "version_not_tracked",
                "That source version has no watch entry; track it before flagging it.",
                "source_identifier",
            )
        if entry.tracking_status == "retired":
            return _refusal(
                "version_retired",
                "That source version is retired; reinstate it before flagging it.",
                "source_identifier",
            )
        if n.effective_date < entry.version_effective_date:
            return _refusal(
                "effective_date_before_version",
                (
                    f"effective_date {n.effective_date} precedes the watched version's own effective "
                    f"date {entry.version_effective_date}; such a change targets a different version."
                ),
                "effective_date",
            )
        if n.notice_kind == "receding" and not (n.limitation_statement or "").strip():
            return _refusal(
                "limitation_required",
                "A receding notice must state the limited proposition reliance is confined to.",
                "limitation_statement",
            )
        if n.successor_version_number is not None and n.successor_version_number <= n.version_number:
            return _refusal(
                "successor_version_invalid",
                (
                    f"successor_version_number must exceed version_number {n.version_number}; "
                    "CiteWatch never mints version numbers."
                ),
                "successor_version_number",
            )
        for other in self._blocking_notices(n.source_identifier, n.version_number, n.draft_id):
            if other.notice_kind == n.notice_kind:
                return _refusal(
                    "duplicate_active_notice",
                    f"A draft or published {n.notice_kind} already rests on this source version.",
                    "notice_kind",
                )
        return None

    def _blocking_notices(
        self, source_identifier: str, version_number: int, own_draft_id: Optional[str]
    ) -> List[CurrencyNotice]:
        """Drafts and published non-withdrawn notices that can block a duplicate flag."""
        rows: List[CurrencyNotice] = []
        for n in self.config.notices.values():
            if n.source_identifier != source_identifier or n.version_number != version_number:
                continue
            if n.draft_id == own_draft_id:
                continue
            if n.status == "draft" or (n.status == "published" and n.withdrawal is None):
                rows.append(n)
        return rows

    # -- tools: reference data and discovery -------------------------------- #

    @tool
    def get_reference_data(self) -> dict:
        """Return the register's closed catalogs, identifier formats and clinic clock.

        Returns the current instant with its America/New_York business date and offset, the
        clinic business hours, every closed catalog (notice kinds with the reliance effect,
        standing code and reliance flag each produces when in force, standing codes,
        withdrawal and retirement reason codes, source kinds, jurisdictions) and the notice
        reference and draft identifier formats. Read-only; use it before drafting so no code
        value is guessed.
        """
        return {
            "current_time": self.config.current_time,
            "current_business_date": self._today(),
            "time_zone": "America/New_York",
            "utc_offset": "-04:00",
            "business_hours": {
                "opens": "09:00",
                "closes": "17:00",
                "weekdays": [
                    "Monday",
                    "Tuesday",
                    "Wednesday",
                    "Thursday",
                    "Friday",
                ],
            },
            "notice_kind": list(NOTICE_KINDS),
            "reliance_effect": list(RELIANCE_EFFECTS),
            "reliance_effect_map": [
                {
                    "notice_kind": kind,
                    "reliance_effect": effect,
                    "standing_code": EFFECT_TO_STANDING[effect],
                    "reliance_permitted_when_in_force": effect not in LAPSE_EFFECTS,
                }
                for kind, effect in KIND_TO_EFFECT.items()
            ],
            "standing_code": list(STANDING_CODES),
            "withdrawal_reason_code": list(WITHDRAWAL_REASON_CODES),
            "retirement_reason_code": list(RETIREMENT_REASON_CODES),
            "source_kind": list(SOURCE_KINDS),
            "jurisdiction": list(JURISDICTIONS),
            "notice_reference_format": "CW-YYYY-NNNN",
            "draft_id_format": "CWD-YYYY-NNNN",
            "tracking_status": ["tracked", "retired"],
            "notice_status": ["draft", "published", "withdrawn", "discarded"],
        }

    @tool
    def search_tracked_versions(
        self,
        query: Optional[str] = None,
        source_kind: Optional[SourceKind] = None,
        jurisdiction: Optional[Jurisdiction] = None,
        tracking_status: Optional[TrackingStatus] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Search the currency watch list for the source version to flag.

        Args:
            query: Case-insensitive substring of official_citation or source_identifier; omit for all.
            source_kind: Exact kind (statute, regulation, court_rule, case_digest); omit for any.
            jurisdiction: Exact jurisdiction (FL, US-federal); omit for any.
            tracking_status: Exact status (tracked, retired); omit for both.
            limit: Page size 1-100; defaults to 20.
            offset: Zero-based rows to skip; defaults to 0.

        Returns tracked_versions rows (identity, edition, version effective date, tracked_on,
        tracking status, open published notice count and the standing code at the current
        business date) with total before paging, limit and offset. Read-only.
        """
        try:
            page_size = 20 if limit is None else _require_int(limit, "limit", 1)
            start = 0 if offset is None else _require_int(offset, "offset", 0)
            if page_size > 100:
                raise ValueError("limit must be at most 100.")
            if query is not None and not isinstance(query, str):
                raise ValueError("query must be a string.")
            if source_kind is not None and source_kind not in SOURCE_KINDS:
                raise ValueError(f"source_kind must be one of {SOURCE_KINDS}.")
            if jurisdiction is not None and jurisdiction not in JURISDICTIONS:
                raise ValueError(f"jurisdiction must be one of {JURISDICTIONS}.")
            if tracking_status is not None and tracking_status not in ("tracked", "retired"):
                raise ValueError("tracking_status must be tracked or retired.")
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))

        needle = (query or "").lower()
        today = self._today()
        rows: List[TrackedSourceVersion] = []
        for entry in self.config.tracked_versions.values():
            if needle and needle not in entry.official_citation.lower() and needle not in entry.source_identifier.lower():
                continue
            if source_kind is not None and entry.source_kind != source_kind:
                continue
            if jurisdiction is not None and entry.jurisdiction != jurisdiction:
                continue
            if tracking_status is not None and entry.tracking_status != tracking_status:
                continue
            rows.append(entry)
        rows.sort(key=lambda e: (e.source_identifier, e.version_number))
        total = len(rows)
        page = rows[start : start + page_size]
        out = []
        for entry in page:
            open_count = len(
                self._active_notices(entry.source_identifier, entry.version_number)
            )
            standing = self._standing(entry.source_identifier, entry.version_number, today)
            out.append(
                {
                    "source_identifier": entry.source_identifier,
                    "version_number": entry.version_number,
                    "official_citation": entry.official_citation,
                    "source_kind": entry.source_kind,
                    "jurisdiction": entry.jurisdiction,
                    "edition_label": entry.edition_label,
                    "version_effective_date": entry.version_effective_date,
                    "tracked_on": entry.tracked_on,
                    "tracking_status": entry.tracking_status,
                    "open_notice_count": open_count,
                    "standing_code": standing["standing_code"],
                }
            )
        return {
            "tracked_versions": out,
            "total": total,
            "limit": page_size,
            "offset": start,
        }

    @tool
    def get_tracked_version(
        self,
        source_identifier: str,
        version_number: int,
        as_of_date: Optional[str] = None,
    ) -> dict:
        """Open one watch entry in full, with its standing and its published and withdrawn notices.

        Args:
            source_identifier: Shared source identifier minted by the clinic's index, e.g.
                FL-STAT-83.57; matched exactly and case-sensitively.
            version_number: Shared version number of that source, 1 or greater.
            as_of_date: Local calendar date (YYYY-MM-DD) to compute standing for; defaults to the
                current clinic business date, and a date after it is refused.

        Returns the watch entry (identity, edition, version effective date, tracked_on, tracking
        status, retirement record), its standing at the as-of date and its published and withdrawn
        notices newest effective date first. Drafts are excluded; read them with list_notices.
        """
        try:
            version = _require_int(version_number, "version_number", 1)
            as_of = self._resolve_as_of(as_of_date)
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))
        if as_of is None:
            return _refusal(
                "as_of_date_in_future",
                "Standing cannot be read for a date after the current clinic business date.",
                "as_of_date",
            )
        entry = self._version(source_identifier, version)
        if entry is None:
            return _refusal(
                "version_not_tracked",
                "No watch entry exists for that source identifier and version number.",
                "source_identifier",
            )
        notices = [
            n
            for n in self.config.notices.values()
            if n.source_identifier == source_identifier
            and n.version_number == version
            and n.status in ("published", "withdrawn")
        ]
        notices.sort(
            key=lambda n: (n.effective_date, n.published_at or ""), reverse=True
        )
        retirement = None
        if entry.tracking_status == "retired":
            retirement = {
                "retirement_reason_code": entry.retirement_reason_code,
                "retired_at": entry.retired_at,
                "retired_business_date": entry.retired_business_date,
            }
        return {
            "source_identifier": entry.source_identifier,
            "version_number": entry.version_number,
            "official_citation": entry.official_citation,
            "source_kind": entry.source_kind,
            "jurisdiction": entry.jurisdiction,
            "edition_label": entry.edition_label,
            "version_effective_date": entry.version_effective_date,
            "tracked_on": entry.tracked_on,
            "tracking_status": entry.tracking_status,
            "retirement": retirement,
            "standing": self._standing(source_identifier, version, as_of),
            "notices": [self._notice_summary(n) for n in notices],
        }

    def _resolve_as_of(self, as_of_date: Optional[str]) -> Optional[str]:
        """Validate as_of_date; returns None when it lies after the clinic business date."""
        today = self._today()
        if as_of_date is None:
            return today
        parsed = _parse_date(as_of_date, "as_of_date")
        if parsed > today:
            return None
        return parsed

    @tool
    def get_source_standing(
        self,
        source_identifier: str,
        version_number: int,
        as_of_date: Optional[str] = None,
    ) -> dict:
        """Report whether reliance on one exact source version is still permitted today.

        Args:
            source_identifier: The shared source identifier a note, verification or computation
                cites, e.g. FL-STAT-83.57; matched exactly.
            version_number: The exact source version relied on, 1 or greater; a notice on another
                version never governs it.
            as_of_date: Local calendar date (YYYY-MM-DD) to evaluate effective dates against;
                defaults to the current clinic business date, and a later date is refused.

        Returns the as-of date used, the standing code, the reliance flag and note, the governing
        notice (reference, kind, reliance effect, effective date, effect statement, limitation and
        successor version) or null, and any future-effective pending notices separately.
        """
        try:
            version = _require_int(version_number, "version_number", 1)
            as_of = self._resolve_as_of(as_of_date)
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))
        if as_of is None:
            return _refusal(
                "as_of_date_in_future",
                "Standing cannot be read for a date after the current clinic business date.",
                "as_of_date",
            )
        return self._standing(source_identifier, version, as_of)

    @tool
    def get_notice(self, notice_reference: str) -> dict:
        """Read one published or withdrawn notice in full by the reference a peer was given.

        Args:
            notice_reference: The CW-YYYY-NNNN reference minted at publication, e.g.
                CW-2026-0001; a draft identifier is not accepted.

        Returns the notice's version identity, kind, derived reliance effect, effective date,
        authority citation, descriptive anchor, headline, effect and limitation statements,
        successor version, status, current revision number, publication stamp, withdrawal record
        when withdrawn, whether it governs standing now, its immutable revisions oldest first and
        its event trail newest first.
        """
        notice = self._notice_by_reference(notice_reference)
        if notice is None:
            return _refusal(
                "notice_not_found",
                "No published or withdrawn notice has that reference.",
                "notice_reference",
            )
        entry = self._version(notice.source_identifier, notice.version_number)
        today = self._today()
        standing = self._standing(notice.source_identifier, notice.version_number, today)
        governing = standing["governing_notice"]
        governs = bool(
            governing and governing.get("notice_reference") == notice.notice_reference
        )
        events = [
            e
            for e in self.config.notice_events
            if e.notice_reference == notice.notice_reference
            or e.draft_id == notice.draft_id
        ]
        events.sort(key=lambda e: e.occurred_at, reverse=True)
        out = self._notice_public(notice)
        out.update(
            {
                "official_citation": entry.official_citation if entry else None,
                "source_kind": entry.source_kind if entry else None,
                "jurisdiction": entry.jurisdiction if entry else None,
                "governs_now": {
                    "as_of_date": today,
                    "governs": governs,
                    "standing_code": standing["standing_code"],
                    "reliance_permitted": standing["reliance_permitted"],
                },
                "revisions": [self._revision_public(r) for r in notice.revisions],
                "events": [self._event_public(e) for e in events],
            }
        )
        return out

    @tool
    def list_notices(
        self,
        source_identifier: Optional[str] = None,
        version_number: Optional[int] = None,
        notice_kind: Optional[NoticeKind] = None,
        status: Optional[NoticeStatus] = None,
        reliance_effect: Optional[RelianceEffect] = None,
        effective_date_from: Optional[str] = None,
        effective_date_to: Optional[str] = None,
        published_date_from: Optional[str] = None,
        published_date_to: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Sweep notices by version, kind, status and effective or publication date range.

        Args:
            source_identifier: Exact shared source identifier; omit for any.
            version_number: Exact source version number; omit for any.
            notice_kind: Exact kind (amendment, repeal, overruling, receding); omit for any.
            status: Exact status (draft, published, withdrawn, discarded); omit for any.
            reliance_effect: Exact effect (supersedes_version, removes_authority,
                overrules_precedent, qualifies_reliance); omit for any.
            effective_date_from: Inclusive lower bound (YYYY-MM-DD) on effective_date.
            effective_date_to: Inclusive upper bound (YYYY-MM-DD) on effective_date.
            published_date_from: Inclusive lower bound (YYYY-MM-DD) on published_business_date.
            published_date_to: Inclusive upper bound (YYYY-MM-DD) on published_business_date.
            limit: Page size 1-100; defaults to 20.
            offset: Zero-based rows to skip; defaults to 0.

        Returns notice summaries (reference, draft identifier, version identity, kind, effect,
        effective date, status, revision number, publication business date, headline) ordered by
        effective date then publication descending with unpublished drafts last, plus total before
        paging, limit and offset. Read-only.
        """
        try:
            page_size = 20 if limit is None else _require_int(limit, "limit", 1)
            start = 0 if offset is None else _require_int(offset, "offset", 0)
            if page_size > 100:
                raise ValueError("limit must be at most 100.")
            version = None
            if version_number is not None:
                version = _require_int(version_number, "version_number", 1)
            if notice_kind is not None and notice_kind not in NOTICE_KINDS:
                raise ValueError(f"notice_kind must be one of {NOTICE_KINDS}.")
            if status is not None and status not in ("draft", "published", "withdrawn", "discarded"):
                raise ValueError("status must be draft, published, withdrawn or discarded.")
            if reliance_effect is not None and reliance_effect not in RELIANCE_EFFECTS:
                raise ValueError(f"reliance_effect must be one of {RELIANCE_EFFECTS}.")
            lo = (
                None
                if effective_date_from is None
                else _parse_date(effective_date_from, "effective_date_from")
            )
            hi = (
                None
                if effective_date_to is None
                else _parse_date(effective_date_to, "effective_date_to")
            )
            plo = (
                None
                if published_date_from is None
                else _parse_date(published_date_from, "published_date_from")
            )
            phi = (
                None
                if published_date_to is None
                else _parse_date(published_date_to, "published_date_to")
            )
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))

        rows: List[CurrencyNotice] = []
        for n in self.config.notices.values():
            if source_identifier is not None and n.source_identifier != source_identifier:
                continue
            if version is not None and n.version_number != version:
                continue
            if notice_kind is not None and n.notice_kind != notice_kind:
                continue
            if status is not None and n.status != status:
                continue
            if reliance_effect is not None and n.reliance_effect != reliance_effect:
                continue
            if lo is not None and n.effective_date < lo:
                continue
            if hi is not None and n.effective_date > hi:
                continue
            if plo is not None and (n.published_business_date or "") < plo:
                continue
            if phi is not None and (n.published_business_date or "") > phi:
                continue
            rows.append(n)

        published_rows = [n for n in rows if n.published_at]
        draft_rows = [n for n in rows if not n.published_at]
        published_rows.sort(key=lambda n: (n.effective_date, n.published_at or ""), reverse=True)
        draft_rows.sort(key=lambda n: (n.effective_date, n.draft_id), reverse=True)
        ordered = published_rows + draft_rows
        total = len(ordered)
        page = ordered[start : start + page_size]
        return {
            "notices": [self._notice_summary(n) for n in page],
            "total": total,
            "limit": page_size,
            "offset": start,
        }

    @tool
    def list_notice_events(
        self,
        notice_reference: Optional[str] = None,
        source_identifier: Optional[str] = None,
        version_number: Optional[int] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Read the append-only register trail: when a version was tracked, flagged, corrected or withdrawn.

        Args:
            notice_reference: Exact CW-YYYY-NNNN reference to trail; omit for any.
            source_identifier: Exact shared source identifier; omit for any.
            version_number: Exact source version number; omit for any.
            from_date: Inclusive lower bound (YYYY-MM-DD) on the event business date.
            to_date: Inclusive upper bound (YYYY-MM-DD) on the event business date.
            limit: Page size 1-100; defaults to 50.
            offset: Zero-based rows to skip; defaults to 0.

        Returns events newest first, each with event type, instant, business date, notice reference,
        draft identifier, source version and detail, plus total before paging, limit and offset.
        Read-only.
        """
        try:
            page_size = 50 if limit is None else _require_int(limit, "limit", 1)
            start = 0 if offset is None else _require_int(offset, "offset", 0)
            if page_size > 100:
                raise ValueError("limit must be at most 100.")
            version = None
            if version_number is not None:
                version = _require_int(version_number, "version_number", 1)
            lo = None if from_date is None else _parse_date(from_date, "from_date")
            hi = None if to_date is None else _parse_date(to_date, "to_date")
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))

        rows: List[NoticeEvent] = []
        for e in self.config.notice_events:
            if notice_reference is not None and e.notice_reference != notice_reference:
                continue
            if source_identifier is not None and e.source_identifier != source_identifier:
                continue
            if version is not None and e.version_number != version:
                continue
            if lo is not None and e.business_date < lo:
                continue
            if hi is not None and e.business_date > hi:
                continue
            rows.append(e)
        rows.sort(key=lambda e: (e.occurred_at, e.event_type), reverse=True)
        total = len(rows)
        page = rows[start : start + page_size]
        return {
            "events": [self._event_public(e) for e in page],
            "total": total,
            "limit": page_size,
            "offset": start,
        }

    # -- tools: watch list writes ------------------------------------------- #

    @tool
    def track_source_version(
        self,
        source_identifier: str,
        version_number: int,
        official_citation: str,
        source_kind: SourceKind,
        jurisdiction: Jurisdiction,
        edition_label: str,
        version_effective_date: str,
    ) -> dict:
        """Add the watch entry that makes one source version flaggable.

        Args:
            source_identifier: The shared source identifier minted by the clinic's index, e.g.
                FL-STAT-83.57; stored exactly and never altered afterwards.
            version_number: The shared version number of that source, 1 or greater; unique
                together with source_identifier.
            official_citation: Official citation as peers print it, e.g. Fla. Stat. § 83.57.
            source_kind: One of statute, regulation, court_rule, case_digest.
            jurisdiction: One of FL, US-federal.
            edition_label: Edition the version belongs to, e.g. 2025 Florida Statutes.
            version_effective_date: Local calendar date (YYYY-MM-DD) the watched version itself
                took effect; every notice on it must carry an effective date on or after this.

        Returns the new watch entry with tracked_on stamped from the clinic business date, tracking
        status tracked, no retirement and a notice count of 0. Refuses a version already tracked or
        retired; a retired entry is revived only by reinstate_tracked_version.
        """
        try:
            version = _require_int(version_number, "version_number", 1)
            _require_text(source_identifier, "source_identifier")
            citation = _require_text(official_citation, "official_citation")
            edition = _require_text(edition_label, "edition_label")
            if source_kind not in SOURCE_KINDS:
                raise ValueError(f"source_kind must be one of {SOURCE_KINDS}.")
            if jurisdiction not in JURISDICTIONS:
                raise ValueError(f"jurisdiction must be one of {JURISDICTIONS}.")
            veff = _parse_date(version_effective_date, "version_effective_date")
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))

        key = _vkey(source_identifier, version)
        if key in self.config.tracked_versions:
            return _refusal(
                "version_already_tracked",
                "That source identifier and version already has a watch entry, tracked or retired.",
                "source_identifier",
            )

        entry = TrackedSourceVersion(
            source_identifier=source_identifier,
            version_number=version,
            official_citation=citation,
            source_kind=source_kind,
            jurisdiction=jurisdiction,
            edition_label=edition,
            version_effective_date=veff,
            tracked_on=self._today(),
            tracking_status="tracked",
        )
        candidate = self.config.model_dump()
        candidate["tracked_versions"][key] = entry.model_dump()
        try:
            self.config = MainModel(**candidate)
        except ValueError as exc:
            return _refusal("invalid_state", str(exc))
        self._event(
            "tracked",
            source_identifier,
            version,
            f"version {version} of {citation} added to currency watch",
        )
        return {
            "source_identifier": entry.source_identifier,
            "version_number": entry.version_number,
            "official_citation": entry.official_citation,
            "source_kind": entry.source_kind,
            "jurisdiction": entry.jurisdiction,
            "edition_label": entry.edition_label,
            "version_effective_date": entry.version_effective_date,
            "tracked_on": entry.tracked_on,
            "tracking_status": entry.tracking_status,
            "retirement": None,
            "notice_count": 0,
        }

    @tool
    def retire_tracked_version(
        self,
        source_identifier: str,
        version_number: int,
        retirement_reason_code: RetirementReasonCode,
    ) -> dict:
        """Stop watching a source version while keeping its notices and history readable.

        Args:
            source_identifier: The shared source identifier of the watch entry.
            version_number: The version number of that watch entry, 1 or greater.
            retirement_reason_code: One of superseded_in_corpus, wrongly_tracked,
                source_removed_from_index.

        Returns the watch entry with its retirement record and the notices that remain readable on
        it. Refuses an unknown or already retired entry, and refuses while any published
        non-withdrawn notice rests on the version (open_notice_exists) — withdraw those first.
        """
        try:
            version = _require_int(version_number, "version_number", 1)
            if retirement_reason_code not in RETIREMENT_REASON_CODES:
                raise ValueError(f"retirement_reason_code must be one of {RETIREMENT_REASON_CODES}.")
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))

        entry = self._version(source_identifier, version)
        if entry is None:
            return _refusal(
                "version_not_tracked",
                "No watch entry exists for that source identifier and version number.",
                "source_identifier",
            )
        if entry.tracking_status == "retired":
            return _refusal(
                "version_already_retired",
                "That watch entry is already retired.",
                "tracking_status",
            )
        if self._active_notices(source_identifier, version):
            return _refusal(
                "open_notice_exists",
                "A published non-withdrawn notice rests on this version; withdraw it first.",
                "source_identifier",
            )

        candidate = self.config.model_dump()
        row = candidate["tracked_versions"][_vkey(source_identifier, version)]
        row["tracking_status"] = "retired"
        row["retirement_reason_code"] = retirement_reason_code
        row["retired_at"] = self._now()
        row["retired_business_date"] = self._today()
        try:
            self.config = MainModel(**candidate)
        except ValueError as exc:
            return _refusal("invalid_state", str(exc))
        self._event(
            "retired",
            source_identifier,
            version,
            f"version {version} retired for {retirement_reason_code}",
        )
        notices = [
            n
            for n in self.config.notices.values()
            if n.source_identifier == source_identifier
            and n.version_number == version
            and n.status in ("published", "withdrawn")
        ]
        notices.sort(key=lambda n: (n.effective_date, n.published_at or ""), reverse=True)
        updated = self._version(source_identifier, version)
        return {
            "source_identifier": updated.source_identifier,
            "version_number": updated.version_number,
            "tracking_status": updated.tracking_status,
            "retirement": {
                "retirement_reason_code": updated.retirement_reason_code,
                "retired_at": updated.retired_at,
                "retired_business_date": updated.retired_business_date,
            },
            "notices": [
                {
                    "notice_reference": n.notice_reference,
                    "status": n.status,
                    "notice_kind": n.notice_kind,
                    "effective_date": n.effective_date,
                }
                for n in notices
            ],
        }

    @tool
    def reinstate_tracked_version(self, source_identifier: str, version_number: int) -> dict:
        """Return a retired watch entry to tracked without reviving any withdrawn notice.

        Args:
            source_identifier: The shared source identifier of the retired watch entry.
            version_number: The version number of that watch entry, 1 or greater.

        Returns the watch entry with tracking status tracked, no retirement record and its standing
        at the current clinic business date; withdrawn notices stay withdrawn and govern nothing.
        Refuses an unknown entry or one that is already tracked.
        """
        try:
            version = _require_int(version_number, "version_number", 1)
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))
        entry = self._version(source_identifier, version)
        if entry is None:
            return _refusal(
                "version_not_tracked",
                "No watch entry exists for that source identifier and version number.",
                "source_identifier",
            )
        if entry.tracking_status == "tracked":
            return _refusal(
                "version_not_retired",
                "That watch entry is already tracked.",
                "tracking_status",
            )
        candidate = self.config.model_dump()
        row = candidate["tracked_versions"][_vkey(source_identifier, version)]
        row["tracking_status"] = "tracked"
        row["retirement_reason_code"] = None
        row["retired_at"] = None
        row["retired_business_date"] = None
        try:
            self.config = MainModel(**candidate)
        except ValueError as exc:
            return _refusal("invalid_state", str(exc))
        self._event(
            "reinstated",
            source_identifier,
            version,
            f"version {version} returned to currency watch",
        )
        return {
            "source_identifier": source_identifier,
            "version_number": version,
            "tracking_status": "tracked",
            "retirement": None,
            "standing": self._standing(source_identifier, version, self._today()),
        }

    # -- tools: notice drafting --------------------------------------------- #

    @tool
    def create_notice_draft(
        self,
        source_identifier: str,
        version_number: int,
        notice_kind: NoticeKind,
        effective_date: str,
        authority_citation: str,
        headline: str,
        effect_statement: str,
        limitation_statement: Optional[str] = None,
        affected_anchor_path: Optional[str] = None,
        successor_version_number: Optional[int] = None,
    ) -> dict:
        """Start a currency notice against one watched source version; invisible to peers until published.

        Args:
            source_identifier: The shared identifier of the watched version being flagged.
            version_number: The version number being flagged; the notice stays bound to it for life.
            notice_kind: One of amendment, repeal, overruling, receding; it determines
                reliance_effect (supersedes_version, removes_authority, overrules_precedent,
                qualifies_reliance) and is never supplied by the caller.
            effective_date: Local calendar date (YYYY-MM-DD) the change takes effect; may be past
                (late noticing, in force at once) or future (pending), but not before the watched
                version's own effective date.
            authority_citation: The amending, repealing or overruling authority in official form,
                e.g. s. 3, ch. 2026-142, Laws of Fla.
            headline: Short human title of the change.
            effect_statement: What the notice does to reliance; where the change alters a
                computation input it must say so and name the successor version.
            limitation_statement: The limited proposition reliance is confined to; required for
                receding and stored null for other kinds.
            affected_anchor_path: Optional descriptive scope such as 83.57(3); descriptive only,
                because the reliance effect stays version-wide.
            successor_version_number: Optional peer-supplied version number of the amended version;
                must exceed version_number and is never minted here.

        Returns the draft with its draft identifier (CWD-YYYY-NNNN), derived reliance effect, status
        draft, revision number 0 and no notice reference. Refuses an untracked or retired version, an
        early effective date, a receding notice without a limitation, an invalid successor version
        and a second active notice of the same kind on the version.
        """
        try:
            version = _require_int(version_number, "version_number", 1)
            if notice_kind not in NOTICE_KINDS:
                raise ValueError(f"notice_kind must be one of {NOTICE_KINDS}.")
            eff = _parse_date(effective_date, "effective_date")
            authority = _require_text(authority_citation, "authority_citation")
            title = _require_text(headline, "headline")
            statement = _require_text(effect_statement, "effect_statement")
            limitation: Optional[str] = None
            if limitation_statement is not None:
                if not isinstance(limitation_statement, str):
                    raise ValueError("limitation_statement must be a string.")
                limitation = limitation_statement
            anchor: Optional[str] = None
            if affected_anchor_path is not None:
                if not isinstance(affected_anchor_path, str):
                    raise ValueError("affected_anchor_path must be a string.")
                anchor = affected_anchor_path
            successor: Optional[int] = None
            if successor_version_number is not None:
                successor = _require_int(successor_version_number, "successor_version_number", 1)
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))

        entry = self._version(source_identifier, version)
        if entry is None:
            return _refusal(
                "version_not_tracked",
                "That source version has no watch entry; track it before flagging it.",
                "source_identifier",
            )
        if entry.tracking_status == "retired":
            return _refusal(
                "version_retired",
                "That source version is retired; reinstate it before flagging it.",
                "source_identifier",
            )
        if limitation is not None and notice_kind != "receding":
            limitation = None

        draft = CurrencyNotice(
            draft_id="PENDING",
            status="draft",
            source_identifier=source_identifier,
            version_number=version,
            notice_kind=notice_kind,
            reliance_effect=KIND_TO_EFFECT[notice_kind],
            effective_date=eff,
            authority_citation=authority,
            affected_anchor_path=anchor,
            headline=title,
            effect_statement=statement,
            limitation_statement=limitation,
            successor_version_number=successor,
            current_revision_number=0,
        )
        refusal = self._check_publishable(draft)
        if refusal is not None:
            return refusal

        candidate = self.config.model_dump()
        seq = self.config.draft_seq + 1
        draft_id = f"CWD-{self._today()[:4]}-{seq:04d}"
        taken = {n.draft_id for n in self.config.notices.values()}
        while draft_id in taken:
            seq += 1
            draft_id = f"CWD-{self._today()[:4]}-{seq:04d}"
        draft.draft_id = draft_id
        candidate["draft_seq"] = seq
        candidate["notices"][draft_id] = draft.model_dump()
        try:
            self.config = MainModel(**candidate)
        except ValueError as exc:
            return _refusal("invalid_state", str(exc))
        self._event(
            "draft_created",
            source_identifier,
            version,
            f"{notice_kind} draft created with effective date {eff}",
            draft_id=draft_id,
        )
        out = self._notice_public(self.config.notices[draft_id])
        return out

    @tool
    def update_notice_draft(
        self,
        draft_id: str,
        effective_date: Optional[str] = None,
        authority_citation: Optional[str] = None,
        affected_anchor_path: Optional[str] = None,
        headline: Optional[str] = None,
        effect_statement: Optional[str] = None,
        limitation_statement: Optional[str] = None,
        successor_version_number: Optional[int] = None,
    ) -> dict:
        """Fix a notice draft before anyone can cite it; published notices need correct_notice.

        Args:
            draft_id: The CWD-YYYY-NNNN identifier returned by create_notice_draft or listed with
                list_notices status=draft.
            effective_date: Replacement local calendar date (YYYY-MM-DD) the change takes effect;
                not before the watched version's own effective date.
            authority_citation: Replacement authority citation in official form.
            affected_anchor_path: Replacement descriptive anchor scope.
            headline: Replacement short title.
            effect_statement: Replacement statement of the effect on reliance.
            limitation_statement: Replacement limitation; must stay non-empty for a receding notice.
            successor_version_number: Replacement successor version number, greater than the
                watched version number.

        Returns the updated draft with the fields actually changed. Refuses a published notice
        (notice_already_published), a withdrawn or discarded one, an empty change, an effective date
        before the version effective date and an invalid successor version. Kind, source identifier
        and version are immutable. Editing a draft never creates or publishes a notice, so an
        already existing draft or published notice of the same notice_kind on the same source
        version does not block the edit; duplicate_active_notice is re-checked at publish_notice.
        """
        notice = self._notice_by_draft(draft_id)
        if notice is None:
            return _refusal(
                "draft_not_found",
                "No notice has that draft identifier.",
                "draft_id",
            )
        if notice.status == "published":
            return _refusal(
                "notice_already_published",
                "That notice is published; use correct_notice to append a revision.",
                "draft_id",
            )
        if notice.status in ("withdrawn", "discarded"):
            return _refusal(
                "notice_not_publishable",
                "That notice is no longer a draft and cannot be updated.",
                "draft_id",
            )
        try:
            changes: Dict[str, Optional[Union[str, int]]] = {}
            if effective_date is not None:
                changes["effective_date"] = _parse_date(effective_date, "effective_date")
            if authority_citation is not None:
                changes["authority_citation"] = _require_text(
                    authority_citation, "authority_citation"
                )
            if affected_anchor_path is not None:
                if not isinstance(affected_anchor_path, str):
                    raise ValueError("affected_anchor_path must be a string.")
                changes["affected_anchor_path"] = affected_anchor_path
            if headline is not None:
                changes["headline"] = _require_text(headline, "headline")
            if effect_statement is not None:
                changes["effect_statement"] = _require_text(effect_statement, "effect_statement")
            if limitation_statement is not None:
                changes["limitation_statement"] = _require_text(
                    limitation_statement, "limitation_statement"
                )
            if successor_version_number is not None:
                changes["successor_version_number"] = _require_int(
                    successor_version_number, "successor_version_number", 1
                )
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))
        if not changes:
            return _refusal(
                "empty_change",
                "Supply at least one field to change on the draft.",
                "draft_id",
            )

        candidate = self.config.model_dump()
        row = candidate["notices"][draft_id]
        applied: Dict[str, Optional[Union[str, int]]] = {}
        for name, value in changes.items():
            if row.get(name) != value:
                row[name] = value
                applied[name] = value
        if not applied:
            return _refusal(
                "empty_change",
                "Those values already match the stored draft; nothing was changed.",
                "draft_id",
            )
        try:
            updated = CurrencyNotice(**row)
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))
        # A draft edit never creates or publishes a notice, so only the draft's own field
        # invariants are enforced here. Publication-time eligibility (tracked/retired version,
        # duplicate_active_notice) is re-run by publish_notice.
        entry = self._version(updated.source_identifier, updated.version_number)
        if entry is not None and updated.effective_date < entry.version_effective_date:
            return _refusal(
                "effective_date_before_version",
                (
                    f"effective_date {updated.effective_date} precedes the watched version's own "
                    f"effective date {entry.version_effective_date}; such a change targets a "
                    "different version."
                ),
                "effective_date",
            )
        if updated.notice_kind == "receding" and not (
            updated.limitation_statement or ""
        ).strip():
            return _refusal(
                "limitation_required",
                "A receding notice must state the limited proposition reliance is confined to.",
                "limitation_statement",
            )
        if (
            updated.successor_version_number is not None
            and updated.successor_version_number <= updated.version_number
        ):
            return _refusal(
                "successor_version_invalid",
                (
                    f"successor_version_number must exceed version_number "
                    f"{updated.version_number}; CiteWatch never mints version numbers."
                ),
                "successor_version_number",
            )
        try:
            self.config = MainModel(**candidate)
        except ValueError as exc:
            return _refusal("invalid_state", str(exc))
        self._event(
            "draft_updated",
            updated.source_identifier,
            updated.version_number,
            "draft updated: " + ", ".join(sorted(applied)),
            draft_id=draft_id,
        )
        out = self._notice_public(self.config.notices[draft_id])
        out["changed_fields"] = applied
        return out

    @tool
    def discard_notice_draft(self, draft_id: str, discard_reason: str) -> dict:
        """Terminally abandon a draft so it can never be published or cited.

        Args:
            draft_id: The CWD-YYYY-NNNN identifier of the draft to abandon.
            discard_reason: Short reason kept with the discarded draft for the editor's worklist.

        Returns the discarded draft summary with its reason and stamps; it keeps no notice
        reference and never affects standing. Refuses a published notice (withdraw it instead),
        an already discarded draft, and a withdrawn notice.
        """
        notice = self._notice_by_draft(draft_id)
        if notice is None:
            return _refusal(
                "draft_not_found",
                "No notice has that draft identifier.",
                "draft_id",
            )
        if notice.status == "published":
            return _refusal(
                "notice_already_published",
                "That notice is published; use withdraw_notice instead of discarding it.",
                "draft_id",
            )
        if notice.status == "discarded":
            return _refusal(
                "draft_already_discarded",
                "That draft is already discarded.",
                "draft_id",
            )
        if notice.status == "withdrawn":
            return _refusal(
                "notice_not_publishable",
                "That notice is withdrawn and cannot be discarded.",
                "draft_id",
            )
        try:
            reason = _require_text(discard_reason, "discard_reason")
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))

        candidate = self.config.model_dump()
        row = candidate["notices"][draft_id]
        row["status"] = "discarded"
        row["discard_reason"] = reason
        row["discarded_at"] = self._now()
        row["discarded_business_date"] = self._today()
        try:
            self.config = MainModel(**candidate)
        except ValueError as exc:
            return _refusal("invalid_state", str(exc))
        self._event(
            "draft_discarded",
            notice.source_identifier,
            notice.version_number,
            f"draft discarded: {reason}",
            draft_id=draft_id,
        )
        stored = self.config.notices[draft_id]
        return {
            "draft_id": stored.draft_id,
            "status": stored.status,
            "notice_reference": None,
            "source_identifier": stored.source_identifier,
            "version_number": stored.version_number,
            "notice_kind": stored.notice_kind,
            "discard_reason": stored.discard_reason,
            "discarded_at": stored.discarded_at,
            "discarded_business_date": stored.discarded_business_date,
        }

    # -- tools: publication, correction, withdrawal -------------------------- #

    @tool
    def publish_notice(self, draft_id: str) -> dict:
        """Publish an eligible draft: mint the notice reference peers cite and start counting toward standing.

        Args:
            draft_id: The CWD-YYYY-NNNN identifier of the draft to publish.

        Returns the published notice with its CW-YYYY-NNNN reference, revision 1, the publication
        instant and clinic business date stamped from the clock, and the standing the version now
        carries at the current business date. Every draft eligibility check is re-run here, so a
        retired version, a duplicate active notice of the same kind or an effective date before the
        version effective date is refused at this point too.
        """
        notice = self._notice_by_draft(draft_id)
        if notice is None:
            return _refusal(
                "draft_not_found",
                "No notice has that draft identifier.",
                "draft_id",
            )
        if notice.status == "published":
            return _refusal(
                "notice_already_published",
                "That draft is already published.",
                "draft_id",
            )
        if notice.status in ("withdrawn", "discarded"):
            return _refusal(
                "notice_not_publishable",
                "That draft is withdrawn or discarded and can never be published.",
                "draft_id",
            )
        refusal = self._check_publishable(notice)
        if refusal is not None:
            return refusal

        candidate = self.config.model_dump()
        seq = self.config.notice_seq
        taken = {
            n.notice_reference for n in self.config.notices.values() if n.notice_reference
        }
        year = self._today()[:4]
        seq += 1
        reference = f"CW-{year}-{seq:04d}"
        while reference in taken:
            seq += 1
            reference = f"CW-{year}-{seq:04d}"
        candidate["notice_seq"] = seq

        row = candidate["notices"][draft_id]
        now = self._now()
        today = self._today()
        row["notice_reference"] = reference
        row["status"] = "published"
        row["current_revision_number"] = 1
        row["published_at"] = now
        row["published_business_date"] = today
        row["revisions"] = [
            NoticeRevision(
                revision_number=1,
                correction_reason=None,
                changed_fields={
                    "notice_kind": row["notice_kind"],
                    "reliance_effect": row["reliance_effect"],
                    "effective_date": row["effective_date"],
                    "authority_citation": row["authority_citation"],
                    "affected_anchor_path": row["affected_anchor_path"],
                    "headline": row["headline"],
                    "effect_statement": row["effect_statement"],
                    "limitation_statement": row["limitation_statement"],
                    "successor_version_number": row["successor_version_number"],
                },
                recorded_at=now,
                recorded_business_date=today,
            ).model_dump()
        ]
        try:
            self.config = MainModel(**candidate)
        except ValueError as exc:
            return _refusal("invalid_state", str(exc))
        self._event(
            "published",
            notice.source_identifier,
            notice.version_number,
            f"notice published as {reference}; revision 1 written",
            notice_reference=reference,
            draft_id=draft_id,
        )
        stored = self.config.notices[draft_id]
        standing = self._standing(
            stored.source_identifier, stored.version_number, today
        )
        out = self._notice_public(stored)
        out["standing_effect"] = {
            "as_of_date": today,
            "standing_code": standing["standing_code"],
            "reliance_permitted": standing["reliance_permitted"],
        }
        return out

    @tool
    def correct_notice(
        self,
        notice_reference: str,
        correction_reason: str,
        effective_date: Optional[str] = None,
        authority_citation: Optional[str] = None,
        affected_anchor_path: Optional[str] = None,
        headline: Optional[str] = None,
        effect_statement: Optional[str] = None,
        limitation_statement: Optional[str] = None,
        successor_version_number: Optional[int] = None,
    ) -> dict:
        """Append an immutable numbered revision repairing a published notice.

        Args:
            notice_reference: The CW-YYYY-NNNN reference of the published notice to correct.
            correction_reason: Required explanation recorded with the new revision.
            effective_date: Corrected local calendar date (YYYY-MM-DD) the change takes effect; not
                before the watched version's own effective date.
            authority_citation: Corrected authority citation in official form.
            affected_anchor_path: Corrected descriptive anchor scope.
            headline: Corrected short title.
            effect_statement: Corrected statement of the effect on reliance.
            limitation_statement: Corrected limitation; must stay non-empty for a receding notice.
            successor_version_number: Corrected successor version number, greater than the watched
                version number.

        Returns the notice with its new revision number, the changed fields, the untouched
        publication stamp and the recomputed standing effect at the current business date. Refuses
        a draft, a withdrawn notice, an empty change, an early effective date and any attempt to
        change the kind, reliance effect, source identifier or version.
        """
        notice = self._notice_by_reference(notice_reference)
        if notice is None:
            return _refusal(
                "notice_not_found",
                "No published or withdrawn notice has that reference.",
                "notice_reference",
            )
        if notice.status == "draft":
            return _refusal(
                "draft_use_update",
                "That notice is still a draft; use update_notice_draft.",
                "notice_reference",
            )
        if notice.status == "withdrawn":
            return _refusal(
                "notice_not_publishable",
                "That notice is withdrawn; corrections apply only to published notices.",
                "notice_reference",
            )
        try:
            reason = _require_text(correction_reason, "correction_reason")
            changes: Dict[str, Optional[Union[str, int]]] = {}
            if effective_date is not None:
                changes["effective_date"] = _parse_date(effective_date, "effective_date")
            if authority_citation is not None:
                changes["authority_citation"] = _require_text(
                    authority_citation, "authority_citation"
                )
            if affected_anchor_path is not None:
                if not isinstance(affected_anchor_path, str):
                    raise ValueError("affected_anchor_path must be a string.")
                changes["affected_anchor_path"] = affected_anchor_path
            if headline is not None:
                changes["headline"] = _require_text(headline, "headline")
            if effect_statement is not None:
                changes["effect_statement"] = _require_text(effect_statement, "effect_statement")
            if limitation_statement is not None:
                changes["limitation_statement"] = _require_text(
                    limitation_statement, "limitation_statement"
                )
            if successor_version_number is not None:
                changes["successor_version_number"] = _require_int(
                    successor_version_number, "successor_version_number", 1
                )
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))
        if not changes:
            return _refusal(
                "empty_change",
                "Supply at least one field to correct.",
                "notice_reference",
            )

        candidate = self.config.model_dump()
        row = candidate["notices"][notice.draft_id]
        applied: Dict[str, Optional[Union[str, int]]] = {}
        for name, value in changes.items():
            if row.get(name) != value:
                row[name] = value
                applied[name] = value
        if not applied:
            return _refusal(
                "empty_change",
                "Those values already match the published notice; nothing was changed.",
                "notice_reference",
            )
        try:
            updated = CurrencyNotice(**row)
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))
        entry = self._version(updated.source_identifier, updated.version_number)
        if entry is None:
            return _refusal(
                "version_not_tracked",
                "The watched version for that notice no longer exists.",
                "notice_reference",
            )
        if updated.effective_date < entry.version_effective_date:
            return _refusal(
                "effective_date_before_version",
                (
                    f"effective_date {updated.effective_date} precedes the watched version's own "
                    f"effective date {entry.version_effective_date}."
                ),
                "effective_date",
            )
        if updated.notice_kind == "receding" and not (
            updated.limitation_statement or ""
        ).strip():
            return _refusal(
                "limitation_required",
                "A receding notice must state the limited proposition reliance is confined to.",
                "limitation_statement",
            )
        if (
            updated.successor_version_number is not None
            and updated.successor_version_number <= updated.version_number
        ):
            return _refusal(
                "successor_version_invalid",
                f"successor_version_number must exceed version_number {updated.version_number}.",
                "successor_version_number",
            )

        revision_number = updated.current_revision_number + 1
        now = self._now()
        today = self._today()
        row["current_revision_number"] = revision_number
        row["revisions"] = list(row["revisions"]) + [
            NoticeRevision(
                revision_number=revision_number,
                correction_reason=reason,
                changed_fields=applied,
                recorded_at=now,
                recorded_business_date=today,
            ).model_dump()
        ]
        try:
            self.config = MainModel(**candidate)
        except ValueError as exc:
            return _refusal("invalid_state", str(exc))
        self._event(
            "corrected",
            updated.source_identifier,
            updated.version_number,
            f"revision {revision_number} corrected " + ", ".join(sorted(applied)),
            notice_reference=notice_reference,
            draft_id=updated.draft_id,
        )
        stored = self.config.notices[updated.draft_id]
        standing = self._standing(
            stored.source_identifier, stored.version_number, today
        )
        out = self._notice_public(stored)
        out["changed_fields"] = applied
        out["revisions"] = [self._revision_public(r) for r in stored.revisions]
        out["standing_effect"] = {
            "as_of_date": today,
            "standing_code": standing["standing_code"],
            "reliance_permitted": standing["reliance_permitted"],
        }
        return out

    @tool
    def withdraw_notice(
        self,
        notice_reference: str,
        withdrawal_reason_code: WithdrawalReasonCode,
        withdrawal_note: str,
    ) -> dict:
        """Withdraw a published notice so it stops governing standing at once, keeping it readable.

        Args:
            notice_reference: The CW-YYYY-NNNN reference of the published notice to withdraw.
            withdrawal_reason_code: One of published_in_error, wrong_source_version_keyed,
                authority_citation_incorrect, duplicate_notice.
            withdrawal_note: Short factual explanation kept with the withdrawal record.

        Returns the withdrawn notice with its withdrawal record and the version's resulting standing
        (clear, or change_pending when another future-effective notice remains). Terminal: the
        notice's revisions and withdrawal stay readable but it never governs again. Refuses a draft
        (discard it instead) and an already withdrawn notice.
        """
        notice = self._notice_by_reference(notice_reference)
        if notice is None:
            return _refusal(
                "notice_not_found",
                "No published or withdrawn notice has that reference.",
                "notice_reference",
            )
        if notice.status == "draft":
            return _refusal(
                "draft_use_discard",
                "That notice is a draft; use discard_notice_draft.",
                "notice_reference",
            )
        if notice.status == "withdrawn":
            return _refusal(
                "notice_already_withdrawn",
                "That notice is already withdrawn.",
                "notice_reference",
            )
        if notice.status == "discarded":
            return _refusal(
                "notice_not_publishable",
                "That notice was discarded and never published.",
                "notice_reference",
            )
        try:
            if withdrawal_reason_code not in WITHDRAWAL_REASON_CODES:
                raise ValueError(
                    f"withdrawal_reason_code must be one of {WITHDRAWAL_REASON_CODES}."
                )
            note = _require_text(withdrawal_note, "withdrawal_note")
        except ValueError as exc:
            return _refusal("invalid_argument", str(exc))

        candidate = self.config.model_dump()
        row = candidate["notices"][notice.draft_id]
        now = self._now()
        today = self._today()
        row["status"] = "withdrawn"
        row["withdrawal"] = WithdrawalRecord(
            withdrawn_at=now,
            withdrawn_business_date=today,
            withdrawal_reason_code=withdrawal_reason_code,
            withdrawal_note=note,
        ).model_dump()
        try:
            self.config = MainModel(**candidate)
        except ValueError as exc:
            return _refusal("invalid_state", str(exc))
        self._event(
            "withdrawn",
            notice.source_identifier,
            notice.version_number,
            f"notice withdrawn for {withdrawal_reason_code}",
            notice_reference=notice_reference,
            draft_id=notice.draft_id,
        )
        stored = self.config.notices[notice.draft_id]
        standing = self._standing(
            stored.source_identifier, stored.version_number, today
        )
        return {
            "notice_reference": stored.notice_reference,
            "status": stored.status,
            "source_identifier": stored.source_identifier,
            "version_number": stored.version_number,
            "notice_kind": stored.notice_kind,
            "reliance_effect": stored.reliance_effect,
            "effective_date": stored.effective_date,
            "current_revision_number": stored.current_revision_number,
            "withdrawal": stored.withdrawal.model_dump() if stored.withdrawal else None,
            "resulting_standing": {
                "as_of_date": standing["as_of_date"],
                "standing_code": standing["standing_code"],
                "reliance_permitted": standing["reliance_permitted"],
                "governing_notice": standing["governing_notice"],
                "pending_notices": standing["pending_notices"],
            },
        }


# --------------------------------------------------------------------------- #
# Authoring hook
# --------------------------------------------------------------------------- #


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authoring edits that would break the register's own invariants."""
    before_model = MainModel(**before) if before else MainModel(**_opening_config())
    after_model = MainModel(**after)

    for key, row in after_model.tracked_versions.items():
        if key != _vkey(row.source_identifier, row.version_number):
            raise ValueError(
                f"tracked_versions['{key}']: the key must equal "
                f"'{_vkey(row.source_identifier, row.version_number)}'."
            )
        old = before_model.tracked_versions.get(key)
        if old is None:
            continue
        for field_name in (
            "source_identifier",
            "version_number",
            "official_citation",
            "source_kind",
            "jurisdiction",
            "edition_label",
            "version_effective_date",
            "tracked_on",
        ):
            if getattr(old, field_name) != getattr(row, field_name):
                raise ValueError(
                    f"tracked_versions['{key}'].{field_name} is immutable; "
                    f"'{getattr(old, field_name)}' would be replaced by "
                    f"'{getattr(row, field_name)}'."
                )

    for draft_id, notice in after_model.notices.items():
        if notice.draft_id != draft_id:
            raise ValueError(
                f"notices['{draft_id}']: draft_id must equal the collection key; "
                f"'{notice.draft_id}' is not accepted."
            )
        old = before_model.notices.get(draft_id)
        if old is None:
            continue
        for field_name in (
            "source_identifier",
            "version_number",
            "notice_kind",
            "reliance_effect",
            "published_at",
            "published_business_date",
        ):
            if getattr(old, field_name) != getattr(notice, field_name):
                raise ValueError(
                    f"notices['{draft_id}'].{field_name} is immutable once recorded; "
                    f"'{getattr(old, field_name)}' would be replaced by "
                    f"'{getattr(notice, field_name)}'."
                )
        if old.notice_reference is not None and notice.notice_reference != old.notice_reference:
            raise ValueError(
                f"notices['{draft_id}'].notice_reference is minted at publication and immutable; "
                f"'{old.notice_reference}' would be replaced by '{notice.notice_reference}'."
            )
        if old.withdrawal is not None and notice.withdrawal is None:
            raise ValueError(
                f"notices['{draft_id}'].withdrawal is terminal; a withdrawal cannot be erased."
            )
        if old.status in ("withdrawn", "discarded") and notice.status != old.status:
            raise ValueError(
                f"notices['{draft_id}'].status is terminal at '{old.status}'; "
                f"'{notice.status}' is not accepted."
            )
        if len(notice.revisions) < len(old.revisions):
            raise ValueError(
                f"notices['{draft_id}'].revisions is append-only; "
                f"{len(old.revisions)} recorded revisions cannot shrink to {len(notice.revisions)}."
            )
        for prior, current in zip(old.revisions, notice.revisions):
            if prior.model_dump() != current.model_dump():
                raise ValueError(
                    f"notices['{draft_id}'].revisions[{prior.revision_number}] is immutable; "
                    "published revisions cannot be rewritten."
                )
        if notice.current_revision_number != len(notice.revisions):
            raise ValueError(
                f"notices['{draft_id}'].current_revision_number must equal the number of revisions "
                f"({len(notice.revisions)}), not {notice.current_revision_number}."
            )
        entry = after_model.tracked_versions.get(
            _vkey(notice.source_identifier, notice.version_number)
        )
        if notice.status in ("published", "withdrawn"):
            if entry is None:
                raise ValueError(
                    f"notices['{draft_id}'] binds {notice.source_identifier} version "
                    f"{notice.version_number}, which has no watch entry."
                )
            if notice.effective_date < entry.version_effective_date:
                raise ValueError(
                    f"notices['{draft_id}'].effective_date {notice.effective_date} precedes the "
                    f"watched version effective date {entry.version_effective_date}."
                )

    if len(after_model.notice_events) < len(before_model.notice_events):
        raise ValueError("notice_events is append-only; events cannot be removed.")
    for prior, current in zip(before_model.notice_events, after_model.notice_events):
        if prior.model_dump() != current.model_dump():
            raise ValueError("notice_events is append-only; recorded events cannot be rewritten.")


TOOL_CLASS = CiteWatch

