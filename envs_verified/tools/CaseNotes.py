"""CaseNotes — dated case-note record and semantic search for Millbrook Community Advice."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Closed catalogues
# ---------------------------------------------------------------------------

TOPIC_CATALOG: List[dict] = [
    {
        "code": "HOUSING_REPAIR",
        "label": "Housing — repairs and conditions",
        "match_aliases": [
            "repair", "repairs", "disrepair", "damp", "mould", "leak",
            "landlord", "escalation", "complaint",
        ],
    },
    {
        "code": "HOUSING_EVICTION",
        "label": "Housing — possession and eviction",
        "match_aliases": [
            "eviction", "notice", "section 21", "possession", "arrears notice",
            "homeless",
        ],
    },
    {
        "code": "DEBT",
        "label": "Debt and money advice",
        "match_aliases": [
            "debt", "creditor", "bailiff", "ccj", "repayment", "insolvency",
        ],
    },
    {
        "code": "BENEFITS",
        "label": "Benefits and welfare rights",
        "match_aliases": [
            "benefits", "universal credit", "pip", "sanction",
            "mandatory reconsideration", "appeal",
        ],
    },
    {
        "code": "EMPLOYMENT",
        "label": "Employment",
        "match_aliases": [
            "dismissal", "redundancy", "wages", "employer", "tribunal", "contract",
        ],
    },
    {
        "code": "CONSUMER",
        "label": "Consumer and contracts",
        "match_aliases": [
            "refund", "faulty", "trader", "guarantee", "cancellation",
        ],
    },
    {
        "code": "IMMIGRATION",
        "label": "Immigration and asylum",
        "match_aliases": [
            "visa", "asylum", "immigration", "home office", "leave to remain",
        ],
    },
    {
        "code": "FAMILY",
        "label": "Family and relationships",
        "match_aliases": [
            "contact", "custody", "domestic abuse", "separation",
        ],
    },
    {
        "code": "UTILITIES",
        "label": "Utilities and energy",
        "match_aliases": [
            "energy", "water", "supplier", "meter", "fuel",
        ],
    },
    {
        "code": "OTHER",
        "label": "Other",
        "match_aliases": [],
    },
]

TOPIC_CODES: List[str] = [entry["code"] for entry in TOPIC_CATALOG]
TOPIC_LABEL: Dict[str, str] = {e["code"]: e["label"] for e in TOPIC_CATALOG}
TOPIC_ALIASES: Dict[str, List[str]] = {e["code"]: e["match_aliases"] for e in TOPIC_CATALOG}

CHANNELS: List[str] = ["PHONE", "IN_PERSON", "LETTER", "EMAIL", "WEB_FORM"]
STAFF_ROLES: List[str] = ["PAID_ADVISER", "VOLUNTEER_ADVISER", "SHIFT_LEAD"]
NOTE_STATUSES: List[str] = ["draft", "filed", "void"]
CHANGE_TYPES: List[str] = ["filed", "amended", "date_corrected", "reassigned", "voided"]
ORDER_OPTIONS: List[str] = ["relevance", "note_date_desc"]
EXAMPLE_SEARCH_PHRASES: List[str] = [
    "housing repair escalation",
    "damp in bathroom",
    "bailiff letter about arrears",
]

# Signed-in operator for this single-adviser member.
SIGNED_IN_STAFF: dict = {
    "staff_id": "ST-014",
    "display_name": "Aisha Bello",
    "role": "PAID_ADVISER",
}
VOLUNTEER_STAFF: dict = {
    "staff_id": "ST-021",
    "display_name": "Tom Reilly",
    "role": "VOLUNTEER_ADVISER",
}

LONDON_ZONE = ZoneInfo("Europe/London")

STOPWORDS = [
    "a", "an", "and", "about", "the", "of", "to", "for", "in", "on", "with",
    "is", "was", "were", "has", "have", "had", "caller", "rang", "call", "re",
]

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class StaffRef(BaseModel):
    staff_id: str
    display_name: str
    role: Literal["PAID_ADVISER", "VOLUNTEER_ADVISER", "SHIFT_LEAD"]


class RevisionSnapshot(BaseModel):
    headline: str = ""
    body: str = ""
    topic_codes: List[str] = Field(default_factory=list)
    note_date: str
    person_reference: str
    household_reference: str
    referral_reference: Optional[str] = None


class CaseNote(BaseModel):
    note_id: str
    status: Literal["draft", "filed", "void"] = "draft"
    person_reference: str
    household_reference: str
    referral_reference: Optional[str] = None
    note_date: str
    recorded_at: Optional[str] = None
    late_entry: Optional[bool] = None
    author: StaffRef
    channel: Optional[Literal["PHONE", "IN_PERSON", "LETTER", "EMAIL", "WEB_FORM"]] = None
    topic_codes: List[str] = Field(default_factory=list)
    headline: str = ""
    body: str = ""
    consent_confirmed: bool = False
    source_reference: Optional[str] = None
    revision_number: int = 0
    created_at: str
    updated_at: str
    voided_at: Optional[str] = None
    voided_by: Optional[StaffRef] = None
    void_reason: Optional[str] = None


class NoteRevision(BaseModel):
    revision_id: str
    note_id: str
    revision_number: int
    change_type: Literal["filed", "amended", "date_corrected", "reassigned", "voided"]
    reason: Optional[str] = None
    changed_by: StaffRef
    changed_at: str
    snapshot: RevisionSnapshot


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    note_seq: int = 5
    revision_seq: int = 4
    notes: Dict[str, CaseNote] = Field(default_factory=dict)
    revisions: Dict[str, NoteRevision] = Field(default_factory=dict)


AUTHORING_POLICY = {
    "seed": [
        "/notes",
        "/revisions",
    ],
    "advance": [],
    "protected": [
        "/notes/*/note_id",
        "/revisions/*/revision_id",
        "/revisions/*/note_id",
    ],
    "collections": {
        "/notes": {"key": "note_id", "counter": "/note_seq"},
        "/revisions": {"key": "revision_id", "counter": "/revision_seq"},
    },
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now(cfg: MainModel) -> datetime:
    return datetime.fromisoformat(cfg.current_time)


def _london(dt: datetime) -> datetime:
    """Render an instant with the Europe/London offset in force at that instant."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(LONDON_ZONE)


def _stamp(cfg: MainModel) -> str:
    return _london(_now(cfg)).isoformat()


def _london_today(cfg: MainModel) -> date:
    return _london(_now(cfg)).date()


def _parse_date(value: str) -> date:
    """Strict YYYY-MM-DD calendar date; unpadded or ISO-week input is rejected."""
    if not isinstance(value, str):
        raise ValueError("date_must_be_string")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError("date_must_be_string")
    if parsed.isoformat() != value:
        raise ValueError("date_must_be_string")
    return parsed


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"success": False, "error": {"code": code, "message": message, "field": field}}


def _late(recorded_at: str, note_date: str) -> bool:
    rec_local = _london(datetime.fromisoformat(recorded_at))
    return rec_local.date() > _parse_date(note_date)


def _staff_ref(data: dict) -> StaffRef:
    return StaffRef(**data)


def _note_public(note: CaseNote) -> dict:
    return {
        "note_id": note.note_id,
        "status": note.status,
        "person_reference": note.person_reference,
        "household_reference": note.household_reference,
        "referral_reference": note.referral_reference,
        "note_date": note.note_date,
        "recorded_at": note.recorded_at,
        "late_entry": note.late_entry,
        "author": note.author.model_dump(),
        "channel": note.channel,
        "topic_codes": list(note.topic_codes),
        "headline": note.headline,
        "body": note.body,
        "consent_confirmed": note.consent_confirmed,
        "source_reference": note.source_reference,
        "revision_number": note.revision_number,
        "created_at": note.created_at,
        "updated_at": note.updated_at,
        "voided_at": note.voided_at,
        "voided_by": note.voided_by.model_dump() if note.voided_by else None,
        "void_reason": note.void_reason,
    }


def _summary(note: CaseNote) -> dict:
    return {
        "note_id": note.note_id,
        "status": note.status,
        "note_date": note.note_date,
        "recorded_at": note.recorded_at,
        "late_entry": note.late_entry,
        "headline": note.headline,
        "topic_codes": list(note.topic_codes),
        "referral_reference": note.referral_reference,
        "revision_number": note.revision_number,
        "author": {
            "staff_id": note.author.staff_id,
            "display_name": note.author.display_name,
        },
        "void_reason": note.void_reason,
    }


def _snapshot(note: CaseNote) -> RevisionSnapshot:
    return RevisionSnapshot(
        headline=note.headline,
        body=note.body,
        topic_codes=list(note.topic_codes),
        note_date=note.note_date,
        person_reference=note.person_reference,
        household_reference=note.household_reference,
        referral_reference=note.referral_reference,
    )


def _revision_public(rev: NoteRevision) -> dict:
    return {
        "revision_id": rev.revision_id,
        "note_id": rev.note_id,
        "revision_number": rev.revision_number,
        "change_type": rev.change_type,
        "reason": rev.reason,
        "changed_by": rev.changed_by.model_dump(),
        "changed_at": rev.changed_at,
        "snapshot": rev.snapshot.model_dump(),
    }


def _next_note_id(cfg: MainModel) -> str:
    seq = cfg.note_seq
    while True:
        seq += 1
        candidate = f"CN-2026-{seq:04d}"
        if candidate not in cfg.notes:
            cfg.note_seq = seq
            return candidate


def _next_revision_id(cfg: MainModel) -> str:
    seq = cfg.revision_seq
    while True:
        seq += 1
        candidate = f"RV-{seq:04d}"
        if candidate not in cfg.revisions:
            cfg.revision_seq = seq
            return candidate


def _append_revision(
    cfg: MainModel,
    note: CaseNote,
    change_type: str,
    reason: Optional[str],
    actor: StaffRef,
    at: str,
) -> NoteRevision:
    rev = NoteRevision(
        revision_id=_next_revision_id(cfg),
        note_id=note.note_id,
        revision_number=note.revision_number,
        change_type=change_type,  # type: ignore[arg-type]
        reason=reason,
        changed_by=actor,
        changed_at=at,
        snapshot=_snapshot(note),
    )
    cfg.revisions[rev.revision_id] = rev
    return rev


def _clean_text(value: str) -> str:
    return value.strip()


def _query_terms(query: str) -> List[str]:
    raw = query.lower().replace("/", " ").replace(",", " ").replace(".", " ")
    terms: List[str] = []
    for token in raw.split():
        token = token.strip(";:!?()\"'")
        if not token:
            continue
        if token in STOPWORDS:
            continue
        if token not in terms:
            terms.append(token)
    return terms


def _score_note(note: CaseNote, terms: List[str], phrase: str) -> tuple:
    """Deterministic local relevance score in [0,1] plus matched excerpt."""
    headline = note.headline.lower()
    body = note.body.lower()
    labels = " ".join(TOPIC_LABEL.get(c, "").lower() for c in note.topic_codes)
    aliases = " ".join(
        " ".join(TOPIC_ALIASES.get(c, [])) for c in note.topic_codes
    ).lower()

    if not terms:
        return 0.0, body[:240]

    hit_total = 0.0
    for term in terms:
        weight = 0.0
        if term in headline:
            weight = max(weight, 1.0)
        if term in body:
            weight = max(weight, 0.8)
        if term in aliases:
            weight = max(weight, 0.6)
        if term in labels:
            weight = max(weight, 0.5)
        hit_total += weight

    score = hit_total / float(len(terms))
    if phrase and phrase in headline:
        score = min(1.0, score + 0.1)
    elif phrase and phrase in body:
        score = min(1.0, score + 0.05)
    score = round(min(1.0, max(0.0, score)), 4)

    excerpt_source = note.body if note.body else note.headline
    low = excerpt_source.lower()
    pos = -1
    for term in terms:
        pos = low.find(term)
        if pos >= 0:
            break
    if pos < 0:
        excerpt = excerpt_source[:240]
    else:
        start = max(0, pos - 80)
        end = min(len(excerpt_source), start + 240)
        excerpt = excerpt_source[start:end]
        if start > 0:
            excerpt = "..." + excerpt
        if end < len(excerpt_source):
            excerpt = excerpt + "..."
    return score, excerpt


def _scoped_notes(cfg: MainModel, person: str, household: str) -> List[CaseNote]:
    return [
        n
        for n in cfg.notes.values()
        if n.person_reference == person and n.household_reference == household
    ]


def _check_scope(person_reference, household_reference) -> Optional[dict]:
    if not isinstance(person_reference, str) or not person_reference.strip():
        return _error(
            "reference_required",
            "Both person_reference and household_reference are required to scope "
            "a case's notes.",
            "person_reference",
        )
    if not isinstance(household_reference, str) or not household_reference.strip():
        return _error(
            "reference_required",
            "Both person_reference and household_reference are required to scope "
            "a case's notes.",
            "household_reference",
        )
    return None


def _check_date_range(date_from, date_to) -> Optional[dict]:
    for name, value in (("date_from", date_from), ("date_to", date_to)):
        if value is None:
            continue
        try:
            _parse_date(value)
        except ValueError:
            return _error(
                "invalid_date_range",
                f"{name} must be a calendar date in YYYY-MM-DD form.",
                name,
            )
    if date_from is not None and date_to is not None and date_from > date_to:
        return _error(
            "invalid_date_range", "date_from must not be later than date_to.", "date_from"
        )
    return None


def _date_key(value: str) -> int:
    try:
        return _parse_date(value).toordinal()
    except ValueError:
        return 0


def _ts_key(value: str) -> float:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return 0.0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _neg_date(value: str) -> int:
    return -_date_key(value)


def _neg_ts(value: str) -> float:
    return -_ts_key(value)


def _validate_topic_codes(codes: Optional[List[str]], *, require_one: bool) -> Optional[dict]:
    if codes is None:
        if require_one:
            return _error("topic_required", "At least one topic code is required.", "topic_codes")
        return None
    if not isinstance(codes, list):
        return _error("invalid_topic_codes", "topic_codes must be a list of codes.", "topic_codes")
    if len(codes) > 4:
        return _error("invalid_topic_codes", "At most 4 topic codes may be supplied.", "topic_codes")
    if require_one and len(codes) == 0:
        return _error("topic_required", "At least one topic code is required.", "topic_codes")
    for code in codes:
        if not isinstance(code, str) or code not in TOPIC_CODES:
            return _error(
                "unknown_topic_code",
                f"Unknown topic code {code!r}; see get_reference_data.",
                "topic_codes",
            )
    return None


def _validate_texts(
    headline: Optional[str], body: Optional[str], *, require: bool
) -> Optional[dict]:
    if headline is not None:
        if not isinstance(headline, str):
            return _error("invalid_headline", "headline must be a string.", "headline")
        if len(headline) > 120:
            return _error(
                "invalid_headline", "headline must be at most 120 characters.", "headline"
            )
    if body is not None:
        if not isinstance(body, str):
            return _error("invalid_body", "body must be a string.", "body")
        if len(body) < 1:
            return _error("invalid_body", "body must not be empty.", "body")
        if len(body) > 4000:
            return _error("invalid_body", "body must be at most 4000 characters.", "body")
    if require:
        if not headline:
            return _error("incomplete_note", "headline is required before filing.", "headline")
        if not body:
            return _error("incomplete_note", "body is required before filing.", "body")
    return None


def _validate_note_date(value: str, cfg: MainModel) -> Optional[dict]:
    try:
        parsed = _parse_date(value)
    except ValueError:
        return _error(
            "invalid_note_date",
            "note_date must be a calendar date in YYYY-MM-DD form.",
            "note_date",
        )
    if parsed > _london_today(cfg):
        return _error(
            "future_note_date",
            f"note_date may not be later than the current date in Europe/London "
            f"({_london_today(cfg).isoformat()}).",
            "note_date",
        )
    return None


def _validate_reason(reason: Optional[str]) -> Optional[dict]:
    if not isinstance(reason, str) or len(reason.strip()) == 0:
        return _error(
            "reason_required",
            "A reason is required for every change to a filed note.",
            "reason",
        )
    if len(reason) > 500:
        return _error("reason_required", "reason must be at most 500 characters.", "reason")
    return None


_UNSET_TEXT = "__unset__"


class _UnsetStr(str):
    """Sentinel distinguishing an omitted optional argument from an explicit null."""

    def __repr__(self) -> str:
        return "UNSET"


_UNSET = _UnsetStr(_UNSET_TEXT)


def _is_unset(value) -> bool:
    return value is _UNSET or (isinstance(value, str) and value == _UNSET_TEXT)


# ---------------------------------------------------------------------------
# Opening world
# ---------------------------------------------------------------------------


def _seed_state() -> dict:
    state = MainModel()

    def add(note: CaseNote, changed_at: str) -> None:
        state.notes[note.note_id] = note
        state.revision_seq += 1
        rev = NoteRevision(
            revision_id=f"RV-{state.revision_seq:04d}",
            note_id=note.note_id,
            revision_number=1,
            change_type="filed",
            reason=None,
            changed_by=note.author,
            changed_at=changed_at,
            snapshot=_snapshot(note),
        )
        state.revisions[rev.revision_id] = rev

    add(
        CaseNote(
            note_id="CN-2026-0001",
            status="filed",
            person_reference="PER-000123",
            household_reference="HH-000045",
            referral_reference="REF-000781",
            note_date="2026-05-12",
            recorded_at="2026-05-12T16:10:00+01:00",
            late_entry=False,
            author=_staff_ref(SIGNED_IN_STAFF),
            channel="PHONE",
            topic_codes=["HOUSING_REPAIR"],
            headline="Damp in bedroom and bathroom reported to landlord",
            body=(
                "Caller reported damp in the bedroom and bathroom and said the landlord had been "
                "told in April. Advised to put the repair request in writing and keep "
                "a dated record of the contact."
            ),
            consent_confirmed=True,
            source_reference="CALL-2026-0412",
            revision_number=1,
            created_at="2026-05-12T16:02:00+01:00",
            updated_at="2026-05-12T16:10:00+01:00",
        ),
        "2026-05-12T16:10:00+01:00",
    )

    add(
        CaseNote(
            note_id="CN-2026-0002",
            status="filed",
            person_reference="PER-000123",
            household_reference="HH-000045",
            referral_reference="REF-000781",
            note_date="2026-06-03",
            recorded_at="2026-06-03T11:05:00+01:00",
            late_entry=False,
            author=_staff_ref(VOLUNTEER_STAFF),
            channel="PHONE",
            topic_codes=["HOUSING_REPAIR"],
            headline="Chased landlord about bedroom damp repairs",
            body=(
                "Caller rang again about the bedroom damp and housing repairs; still no response from "
                "the landlord. Escalation to the landlord's complaints team requested "
                "and a disrepair letter drafted."
            ),
            consent_confirmed=True,
            source_reference="CALL-2026-0603",
            revision_number=1,
            created_at="2026-06-03T10:55:00+01:00",
            updated_at="2026-06-03T11:05:00+01:00",
        ),
        "2026-06-03T11:05:00+01:00",
    )

    add(
        CaseNote(
            note_id="CN-2026-0003",
            status="filed",
            person_reference="PER-000123",
            household_reference="HH-000045",
            referral_reference="REF-000745",
            note_date="2026-07-06",
            recorded_at="2026-07-08T09:30:00+01:00",
            late_entry=True,
            author=_staff_ref(SIGNED_IN_STAFF),
            channel="PHONE",
            topic_codes=["DEBT"],
            headline="Bailiff letter about water arrears",
            body=(
                "Caller brought in a bailiff letter about water arrears; advised to "
                "contact the supplier and request a repayment plan. Note written up "
                "two days after the call."
            ),
            consent_confirmed=True,
            source_reference="CALL-2026-0631",
            revision_number=1,
            created_at="2026-07-08T09:12:00+01:00",
            updated_at="2026-07-08T09:30:00+01:00",
        ),
        "2026-07-08T09:30:00+01:00",
    )

    add(
        CaseNote(
            note_id="CN-2026-0004",
            status="filed",
            person_reference="P-91077",
            household_reference="H-7712",
            referral_reference=None,
            note_date="2026-06-25",
            recorded_at="2026-06-25T14:20:00+01:00",
            late_entry=False,
            author=_staff_ref(VOLUNTEER_STAFF),
            channel="IN_PERSON",
            topic_codes=["HOUSING_REPAIR"],
            headline="Landlord repairs backlog at the flat",
            body=(
                "Different household: caller at the flat reported a landlord repairs "
                "backlog including damp and a leak in the kitchen; escalation advice "
                "given and a complaint letter template supplied."
            ),
            consent_confirmed=True,
            source_reference=None,
            revision_number=1,
            created_at="2026-06-25T14:05:00+01:00",
            updated_at="2026-06-25T14:20:00+01:00",
        ),
        "2026-06-25T14:20:00+01:00",
    )

    state.notes["CN-2026-0005"] = CaseNote(
        note_id="CN-2026-0005",
        status="draft",
        person_reference="PER-000123",
        household_reference="HH-000045",
        referral_reference="REF-000781",
        note_date="2026-07-20",
        recorded_at=None,
        late_entry=None,
        author=_staff_ref(SIGNED_IN_STAFF),
        channel="PHONE",
        topic_codes=["HOUSING_REPAIR"],
        headline="Damp follow-up",
        body="Caller chasing the damp follow-up; consent not yet confirmed.",
        consent_confirmed=False,
        source_reference=None,
        revision_number=0,
        created_at="2026-07-20T14:52:00+01:00",
        updated_at="2026-07-20T14:58:00+01:00",
    )

    state.current_time = "2026-07-20T14:00:00+00:00"
    state.note_seq = 5
    state.revision_seq = 4
    return state.model_dump()


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class CaseNotes:
    def __init__(self, config: dict):
        base = _seed_state()
        if config:
            base.update(config)
        self.config = MainModel(**base)

    # -- internal helpers ---------------------------------------------------

    @property
    def _actor(self) -> StaffRef:
        return _staff_ref(SIGNED_IN_STAFF)

    def _note(self, note_id: str) -> Optional[CaseNote]:
        return self.config.notes.get(note_id)

    def _visible(self, note: CaseNote) -> bool:
        if note.status == "draft":
            return note.author.staff_id == self._actor.staff_id
        return True

    def _clone(self) -> MainModel:
        return self.config.model_copy(deep=True)

    def _install(self, candidate: MainModel) -> None:
        MainModel(**candidate.model_dump())
        self.config = candidate

    def _apply_draft_fields(
        self,
        note: CaseNote,
        person_reference,
        household_reference,
        note_date,
        headline,
        body,
        referral_reference,
        topic_codes,
        channel,
        consent_confirmed,
        source_reference,
    ) -> Optional[dict]:
        if person_reference is not None:
            if not isinstance(person_reference, str) or not person_reference.strip():
                return _error(
                    "reference_required",
                    "person_reference must be a non-blank CaseLink person key.",
                    "person_reference",
                )
            note.person_reference = person_reference
        if household_reference is not None:
            if not isinstance(household_reference, str) or not household_reference.strip():
                return _error(
                    "reference_required",
                    "household_reference must be a non-blank CaseLink household key.",
                    "household_reference",
                )
            note.household_reference = household_reference
        if note_date is not None:
            problem = _validate_note_date(note_date, self.config)
            if problem:
                return problem
            note.note_date = note_date
        if headline is not None:
            problem = _validate_texts(headline, None, require=False)
            if problem:
                return problem
            note.headline = headline
        if body is not None:
            problem = _validate_texts(None, body, require=False)
            if problem:
                return problem
            note.body = body
        if topic_codes is not None:
            problem = _validate_topic_codes(topic_codes, require_one=False)
            if problem:
                return problem
            note.topic_codes = list(topic_codes)
        if channel is not None:
            if not isinstance(channel, str) or channel not in CHANNELS:
                return _error(
                    "unknown_channel",
                    f"channel must be one of {CHANNELS}.",
                    "channel",
                )
            note.channel = channel  # type: ignore[assignment]
        if consent_confirmed is not None:
            if not isinstance(consent_confirmed, bool):
                return _error(
                    "invalid_consent",
                    "consent_confirmed must be a boolean.",
                    "consent_confirmed",
                )
            note.consent_confirmed = consent_confirmed
        if not _is_unset(referral_reference):
            if referral_reference is not None and not isinstance(referral_reference, str):
                return _error(
                    "invalid_referral_reference",
                    "referral_reference must be a string or null.",
                    "referral_reference",
                )
            note.referral_reference = referral_reference
        if not _is_unset(source_reference):
            if source_reference is not None and not isinstance(source_reference, str):
                return _error(
                    "invalid_source_reference",
                    "source_reference must be a string or null.",
                    "source_reference",
                )
            note.source_reference = source_reference
        return None

    # -- reference data -----------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Returns the closed catalogues used to create, file and filter case notes.

        Returns:
            A dict with `topic_codes` (code, label and match aliases in catalogue
            order), `channels`, `staff_roles`, `note_statuses`, `change_types`,
            `order_options` and a short list of `example_search_phrases`. No case
            data or note identifiers are returned.
        """
        return {
            "topic_codes": [
                {
                    "code": entry["code"],
                    "label": entry["label"],
                    "match_aliases": list(entry["match_aliases"]),
                }
                for entry in TOPIC_CATALOG
            ],
            "channels": list(CHANNELS),
            "staff_roles": list(STAFF_ROLES),
            "note_statuses": list(NOTE_STATUSES),
            "change_types": list(CHANGE_TYPES),
            "order_options": list(ORDER_OPTIONS),
            "example_search_phrases": list(EXAMPLE_SEARCH_PHRASES),
        }

    # -- draft lifecycle ----------------------------------------------------

    @tool
    def create_note_draft(
        self,
        person_reference: str,
        household_reference: str,
        note_date: str,
        headline: str,
        body: str,
        referral_reference: Optional[str] = None,
        topic_codes: Optional[List[str]] = None,
        channel: Optional[str] = None,
        consent_confirmed: Optional[bool] = None,
        source_reference: Optional[str] = None,
    ) -> dict:
        """Starts a dated case note against the CaseLink person and household references.

        The new note is a draft: it is invisible to search, to case listings and to
        other advisers until it is filed. It does not change any referral status.

        Args:
            person_reference: Opaque CaseLink person key from the case coordinator;
                stored verbatim as half of the retrieval scope.
            household_reference: Opaque CaseLink household key; the other half of
                the retrieval scope.
            note_date: Europe/London calendar date of the interaction described, in
                YYYY-MM-DD form; may not be later than the current local date.
            headline: Short label, at most 120 characters; searchable once filed.
            body: Note text of 1 to 4000 characters; searchable once filed.
            referral_reference: Optional opaque CaseLink referral key labelling the
                context of the note; stored verbatim, never interpreted.
            topic_codes: Up to 4 codes from `get_reference_data`; may be empty on a
                draft but must be non-empty before filing.
            channel: One of PHONE, IN_PERSON, LETTER, EMAIL, WEB_FORM. Omitted means
                unset and it defaults to PHONE at filing.
            consent_confirmed: Attestation that the caller's consent to store case
                information was recorded on the call; must be true to file.
            source_reference: Optional free-text call handle such as CALL-2026-0712;
                stored and echoed, never used by any rule.

        Returns:
            The complete draft note, including `note_id` (needed by every later draft
            call), `status` "draft", `revision_number` 0 and null `recorded_at`,
            `late_entry` and void fields.
        """
        if not isinstance(person_reference, str) or not person_reference.strip():
            return _error(
                "reference_required",
                "person_reference must be a non-blank CaseLink person key.",
                "person_reference",
            )
        if not isinstance(household_reference, str) or not household_reference.strip():
            return _error(
                "reference_required",
                "household_reference must be a non-blank CaseLink household key.",
                "household_reference",
            )
        problem = _validate_note_date(note_date, self.config)
        if problem:
            return problem
        problem = _validate_texts(headline, body, require=True)
        if problem:
            return problem
        problem = _validate_topic_codes(topic_codes, require_one=False)
        if problem:
            return problem
        if channel is not None and (not isinstance(channel, str) or channel not in CHANNELS):
            return _error("unknown_channel", f"channel must be one of {CHANNELS}.", "channel")
        if consent_confirmed is not None and not isinstance(consent_confirmed, bool):
            return _error(
                "invalid_consent", "consent_confirmed must be a boolean.", "consent_confirmed"
            )
        if referral_reference is not None and not isinstance(referral_reference, str):
            return _error(
                "invalid_referral_reference",
                "referral_reference must be a string or null.",
                "referral_reference",
            )
        if source_reference is not None and not isinstance(source_reference, str):
            return _error(
                "invalid_source_reference",
                "source_reference must be a string or null.",
                "source_reference",
            )

        candidate = self._clone()
        stamp = _stamp(candidate)
        note = CaseNote(
            note_id=_next_note_id(candidate),
            status="draft",
            person_reference=person_reference,
            household_reference=household_reference,
            referral_reference=referral_reference,
            note_date=note_date,
            recorded_at=None,
            late_entry=None,
            author=self._actor,
            channel=channel,  # type: ignore[arg-type]
            topic_codes=list(topic_codes or []),
            headline=headline,
            body=body,
            consent_confirmed=bool(consent_confirmed),
            source_reference=source_reference,
            revision_number=0,
            created_at=stamp,
            updated_at=stamp,
        )
        candidate.notes[note.note_id] = note
        self._install(candidate)
        return _note_public(note)

    @tool
    def update_note_draft(
        self,
        note_id: str,
        headline: Optional[str] = None,
        body: Optional[str] = None,
        topic_codes: Optional[List[str]] = None,
        note_date: Optional[str] = None,
        person_reference: Optional[str] = None,
        household_reference: Optional[str] = None,
        referral_reference: Optional[str] = _UNSET,
        channel: Optional[str] = None,
        consent_confirmed: Optional[bool] = None,
        source_reference: Optional[str] = _UNSET,
    ) -> dict:
        """Edits an unfiled draft note; only the author may change it.

        Only supplied fields change, and no revision is written, so the note stays
        invisible to search and to case listings. Passing null for
        `referral_reference` or `source_reference` clears that value.

        Args:
            note_id: Draft identifier in CN-<year>-<4-digit> form.
            headline: Replacement short label, at most 120 characters.
            body: Replacement note text of 1 to 4000 characters.
            topic_codes: Replacement codes from `get_reference_data`, up to 4; an
                empty array clears them.
            note_date: Replacement interaction date in YYYY-MM-DD form; may not be
                later than the current Europe/London date.
            person_reference: Replacement CaseLink person key for a mis-keyed draft.
            household_reference: Replacement CaseLink household key.
            referral_reference: Replacement referral label, or null to clear it.
            channel: One of PHONE, IN_PERSON, LETTER, EMAIL, WEB_FORM.
            consent_confirmed: Updated attestation; must be true before filing.
            source_reference: Replacement free-text call handle, or null to clear it.

        Returns:
            The complete updated draft note, including `status` "draft",
            `revision_number` 0 and the refreshed `updated_at`.
        """
        note = self._note(note_id)
        if note is None:
            return _error("note_not_found", "No note exists with that identifier.", "note_id")
        if note.author.staff_id != self._actor.staff_id:
            return _error("not_author", "Only the author may edit this draft.", "note_id")
        if note.status != "draft":
            return _error(
                "note_not_draft",
                "Only a draft note can be edited; file a correction on the filed note instead.",
                "note_id",
            )

        candidate = self._clone()
        target = candidate.notes[note_id]
        problem = self._apply_draft_fields(
            target,
            person_reference,
            household_reference,
            note_date,
            headline,
            body,
            referral_reference,
            topic_codes,
            channel,
            consent_confirmed,
            source_reference,
        )
        if problem:
            return problem
        target.updated_at = _stamp(candidate)
        self._install(candidate)
        return _note_public(target)

    @tool
    def discard_note_draft(self, note_id: str) -> dict:
        """Deletes an unfiled draft outright, leaving no revision and no search entry.

        Use this when the caller declined consent or the note was started in error.

        Args:
            note_id: Draft identifier in CN-<year>-<4-digit> form.

        Returns:
            A dict with `note_id`, `discarded` true and `discarded_at`; the identifier
            is never reused and no tool can read the note afterwards.
        """
        note = self._note(note_id)
        if note is None:
            return _error("note_not_found", "No note exists with that identifier.", "note_id")
        if note.author.staff_id != self._actor.staff_id:
            return _error("not_author", "Only the author may discard this draft.", "note_id")
        if note.status != "draft":
            return _error(
                "note_not_draft",
                "Only a draft note can be discarded; a filed note must be voided instead.",
                "note_id",
            )
        candidate = self._clone()
        stamp = _stamp(candidate)
        del candidate.notes[note_id]
        self._install(candidate)
        return {"note_id": note_id, "discarded": True, "discarded_at": stamp}

    @tool
    def file_case_note(self, note_id: str) -> dict:
        """Promotes a draft to a filed note, making the interaction retrievable history.

        Refuses unless the author's `consent_confirmed` attestation is true, the note
        date is not in the future and the headline, body and at least one topic code
        are present. Filing sets `recorded_at` to the current Europe/London instant,
        derives `late_entry`, sets `revision_number` to 1 and writes revision 1 with
        change type "filed".

        Args:
            note_id: Draft identifier in CN-<year>-<4-digit> form.

        Returns:
            The complete filed note, including `status` "filed", `recorded_at`,
            `late_entry` and `revision_number` 1; the note then appears in
            `search_case_notes` and `list_case_notes` for its references.
        """
        note = self._note(note_id)
        if note is None:
            return _error("note_not_found", "No note exists with that identifier.", "note_id")
        if note.author.staff_id != self._actor.staff_id:
            return _error("not_author", "Only the author may file this draft.", "note_id")
        if note.status != "draft":
            return _error(
                "note_not_draft",
                "Only a draft note can be filed; use a correction tool on a filed note.",
                "note_id",
            )
        if note.consent_confirmed is not True:
            return _error(
                "consent_not_confirmed",
                "The note cannot be filed until the caller's consent to store case "
                "information is confirmed; discard the draft if consent was refused.",
                "consent_confirmed",
            )
        problem = _validate_note_date(note.note_date, self.config)
        if problem:
            return problem
        problem = _validate_texts(note.headline, note.body, require=True)
        if problem:
            return problem
        problem = _validate_topic_codes(note.topic_codes, require_one=True)
        if problem:
            return problem

        candidate = self._clone()
        target = candidate.notes[note_id]
        stamp = _stamp(candidate)
        if target.channel is None:
            target.channel = "PHONE"
        target.status = "filed"
        target.recorded_at = stamp
        target.late_entry = _late(stamp, target.note_date)
        target.revision_number = 1
        target.updated_at = stamp
        _append_revision(candidate, target, "filed", None, self._actor, stamp)
        self._install(candidate)
        return _note_public(target)

    # -- retrieval ----------------------------------------------------------

    @tool
    def search_case_notes(
        self,
        person_reference: str,
        household_reference: str,
        query: str,
        referral_reference: Optional[str] = None,
        topic_codes: Optional[List[str]] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        order_by: Literal["relevance", "note_date_desc"] = "relevance",
        limit: int = 10,
        offset: int = 0,
    ) -> dict:
        """Searches the dated case history of one person within one household.

        Ranking is local and deterministic: query terms are matched against the
        current headline, body, topic labels and topic aliases. Only filed notes whose
        current person and household references both match are considered, so drafts,
        void notes and another household's notes are never merged in. An empty result
        set is a normal success.

        Args:
            person_reference: Opaque CaseLink person key; other people are excluded.
            household_reference: Opaque CaseLink household key; other households are
                excluded even when the text matches closely.
            query: Plain-language phrase of 2 to 200 characters, such as
                "housing repair escalation".
            referral_reference: Optional referral key; when supplied only notes
                labelled with it are returned. It is never validated or interpreted.
            topic_codes: Optional topic codes from `get_reference_data`; a note
                matches when it carries any of them.
            date_from: Optional inclusive earliest note_date in YYYY-MM-DD form.
            date_to: Optional inclusive latest note_date in YYYY-MM-DD form; must not
                be earlier than date_from.
            order_by: "relevance" (default; score descending, then note_date
                descending) or "note_date_desc" for pure recency.
            limit: Maximum results, 1 to 50; defaults to 10.
            offset: Number of ranked results to skip; defaults to 0.

        Returns:
            A dict with the echoed `query`, `person_reference`,
            `household_reference`, `total`, `limit`, `offset`, `has_more` and a
            `results` list of note_id, score, note_date, excerpt and metadata.
        """
        problem = _check_scope(person_reference, household_reference)
        if problem:
            return problem
        if not isinstance(query, str) or len(query.strip()) < 2 or len(query) > 200:
            return _error(
                "query_required",
                "query must be a plain-language phrase of 2 to 200 characters.",
                "query",
            )
        problem = _validate_topic_codes(topic_codes, require_one=False)
        if problem:
            return problem
        if order_by not in ORDER_OPTIONS:
            return _error(
                "invalid_order_by",
                f"order_by must be one of {ORDER_OPTIONS}.",
                "order_by",
            )
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            return _error("invalid_limit", "limit must be an integer from 1 to 50.", "limit")
        limit = min(limit, 50)
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _error("invalid_offset", "offset must be an integer >= 0.", "offset")
        problem = _check_date_range(date_from, date_to)
        if problem:
            return problem
        if referral_reference is not None and not isinstance(referral_reference, str):
            return _error(
                "invalid_referral_reference",
                "referral_reference must be a string.",
                "referral_reference",
            )

        terms = _query_terms(query)
        phrase = query.strip().lower()
        rows = []
        for note in _scoped_notes(self.config, person_reference, household_reference):
            if note.status != "filed":
                continue
            if referral_reference is not None and note.referral_reference != referral_reference:
                continue
            if topic_codes and not any(c in note.topic_codes for c in topic_codes):
                continue
            if date_from is not None and note.note_date < date_from:
                continue
            if date_to is not None and note.note_date > date_to:
                continue
            score, excerpt = _score_note(note, terms, phrase)
            if terms and score <= 0.0:
                continue
            rows.append((note, score, excerpt))

        if order_by == "relevance":
            rows.sort(key=lambda r: (-r[1], _neg_date(r[0].note_date), r[0].note_id))
        else:
            rows.sort(key=lambda r: (_neg_date(r[0].note_date), _neg_ts(r[0].recorded_at or ""), r[0].note_id))

        total = len(rows)
        page = rows[offset : offset + limit]
        results = []
        for note, score, excerpt in page:
            results.append(
                {
                    "note_id": note.note_id,
                    "score": score,
                    "note_date": note.note_date,
                    "recorded_at": note.recorded_at,
                    "late_entry": note.late_entry,
                    "headline": note.headline,
                    "excerpt": excerpt,
                    "topic_codes": list(note.topic_codes),
                    "referral_reference": note.referral_reference,
                    "revision_number": note.revision_number,
                    "author": {
                        "staff_id": note.author.staff_id,
                        "display_name": note.author.display_name,
                    },
                    "person_reference": note.person_reference,
                    "household_reference": note.household_reference,
                }
            )
        return {
            "query": query,
            "person_reference": person_reference,
            "household_reference": household_reference,
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(page) < total,
            "results": results,
        }

    @tool
    def list_case_notes(
        self,
        person_reference: str,
        household_reference: str,
        topic_codes: Optional[List[str]] = None,
        author_staff_id: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        include_void: bool = False,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Browses the dated note history for one person within one household.

        Use this when no search phrase is available, or to read a case over at
        handover. Notes are ordered by note_date descending, then by recorded_at
        descending. Only notes whose current references match both supplied values are
        listed; drafts are never listed.

        Args:
            person_reference: Opaque CaseLink person key from the case coordinator.
            household_reference: Opaque CaseLink household key; other households are
                excluded.
            topic_codes: Optional topic codes; a note is listed when it carries any.
            author_staff_id: Optional staff identifier such as ST-014; lists only
                notes filed by that adviser.
            date_from: Optional inclusive earliest note_date in YYYY-MM-DD form.
            date_to: Optional inclusive latest note_date in YYYY-MM-DD form; must not
                be earlier than date_from.
            include_void: When true, void notes are listed alongside filed notes with
                their void reason; defaults to false.
            limit: Maximum notes, 1 to 50; defaults to 20.
            offset: Number of notes to skip; defaults to 0.

        Returns:
            A dict with `person_reference`, `household_reference`, `total`, `limit`,
            `offset`, `has_more` and a `notes` list of compact dated note rows.
        """
        problem = _check_scope(person_reference, household_reference)
        if problem:
            return problem
        problem = _validate_topic_codes(topic_codes, require_one=False)
        if problem:
            return problem
        problem = _check_date_range(date_from, date_to)
        if problem:
            return problem
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            return _error("invalid_limit", "limit must be an integer from 1 to 50.", "limit")
        limit = min(limit, 50)
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _error("invalid_offset", "offset must be an integer >= 0.", "offset")
        if not isinstance(include_void, bool):
            return _error(
                "invalid_include_void", "include_void must be a boolean.", "include_void"
            )
        if author_staff_id is not None and not isinstance(author_staff_id, str):
            return _error(
                "invalid_author", "author_staff_id must be a string.", "author_staff_id"
            )

        rows = []
        for note in _scoped_notes(self.config, person_reference, household_reference):
            if note.status == "draft":
                continue
            if note.status == "void" and not include_void:
                continue
            if topic_codes and not any(c in note.topic_codes for c in topic_codes):
                continue
            if author_staff_id is not None and note.author.staff_id != author_staff_id:
                continue
            if date_from is not None and note.note_date < date_from:
                continue
            if date_to is not None and note.note_date > date_to:
                continue
            rows.append(note)

        rows.sort(
            key=lambda n: (_neg_date(n.note_date), _neg_ts(n.recorded_at or ""), n.note_id)
        )
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "person_reference": person_reference,
            "household_reference": household_reference,
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(page) < total,
            "notes": [_summary(n) for n in page],
        }

    @tool
    def get_case_note(self, note_id: str) -> dict:
        """Reads one note in full by identifier.

        Filed and void notes are readable by any adviser; a draft is readable only by
        its author. Use this to check the current wording, date, references,
        `late_entry`, `revision_number` and any void reason before correcting the note
        or citing it in a handover.

        Args:
            note_id: Note identifier in CN-<year>-<4-digit> form, from
                `search_case_notes`, `list_case_notes` or `list_my_drafts`.

        Returns:
            The complete current note including author, channel, topic codes,
            headline, body, note_date, recorded_at, late_entry, revision_number,
            created_at, updated_at and, for a void note, voided_at, voided_by and
            void_reason.
        """
        note = self._note(note_id)
        if note is None:
            return _error("note_not_found", "No note exists with that identifier.", "note_id")
        if not self._visible(note):
            return _error(
                "not_author",
                "A draft is visible only to the adviser who created it.",
                "note_id",
            )
        return _note_public(note)

    # -- corrections --------------------------------------------------------

    def _filed_target(self, note_id: str):
        note = self._note(note_id)
        if note is None:
            return None, _error(
                "note_not_found", "No note exists with that identifier.", "note_id"
            )
        if note.author.staff_id != self._actor.staff_id:
            return None, _error(
                "not_author", "Only the author may change this note.", "note_id"
            )
        if note.status == "void":
            return None, _error(
                "note_void",
                "This note is already void; file a correct note instead.",
                "note_id",
            )
        if note.status != "filed":
            return None, _error(
                "note_not_filed_or_void",
                "Only a filed note can be corrected; edit the draft before filing it.",
                "note_id",
            )
        return note, None

    @tool
    def amend_case_note(
        self,
        note_id: str,
        reason: str,
        headline: Optional[str] = None,
        body: Optional[str] = None,
        topic_codes: Optional[List[str]] = None,
    ) -> dict:
        """Corrects the wording or topics of a filed note, keeping the old wording in history.

        Only the author may amend. The note's previous headline, body and topics remain
        readable through `list_note_revisions` and stop being what search matches
        against.

        Args:
            note_id: Filed note identifier in CN-<year>-<4-digit> form.
            reason: Why the note is being amended, 1 to 500 characters; stored on the
                new revision.
            headline: Replacement short label, at most 120 characters.
            body: Replacement note text of 1 to 4000 characters.
            topic_codes: Replacement codes from `get_reference_data`, 1 to 4.

        Returns:
            The complete updated note with the new `revision_number`, the current
            headline, body and topic codes, and the refreshed `updated_at`.
        """
        note, problem = self._filed_target(note_id)
        if problem:
            return problem
        problem = _validate_reason(reason)
        if problem:
            return problem
        problem = _validate_texts(headline, body, require=False)
        if problem:
            return problem
        if topic_codes is not None:
            problem = _validate_topic_codes(topic_codes, require_one=True)
            if problem:
                return problem

        candidate = self._clone()
        target = candidate.notes[note_id]
        if headline is not None:
            target.headline = headline
        if body is not None:
            target.body = body
        if topic_codes is not None:
            target.topic_codes = list(topic_codes)
        stamp = _stamp(candidate)
        target.revision_number += 1
        target.updated_at = stamp
        _append_revision(candidate, target, "amended", reason, self._actor, stamp)
        self._install(candidate)
        return _note_public(target)

    @tool
    def correct_note_date(self, note_id: str, note_date: str, reason: str) -> dict:
        """Corrects the interaction date of a filed note and recomputes the late-entry flag.

        Use this when the date was keyed wrongly, for example a note typed on 20 July
        describing a 14 July call. The original date stays readable in the revision
        history, and `recorded_at` never changes.

        Args:
            note_id: Filed note identifier in CN-<year>-<4-digit> form.
            note_date: Corrected Europe/London interaction date in YYYY-MM-DD form;
                may not be later than the current local date.
            reason: Why the date is being corrected, 1 to 500 characters.

        Returns:
            The complete updated note with the corrected `note_date`, the recomputed
            `late_entry`, the new `revision_number` and the unchanged `recorded_at`.
        """
        note, problem = self._filed_target(note_id)
        if problem:
            return problem
        problem = _validate_reason(reason)
        if problem:
            return problem
        problem = _validate_note_date(note_date, self.config)
        if problem:
            return problem

        candidate = self._clone()
        target = candidate.notes[note_id]
        target.note_date = note_date
        target.late_entry = _late(target.recorded_at or "", note_date)
        stamp = _stamp(candidate)
        target.revision_number += 1
        target.updated_at = stamp
        _append_revision(candidate, target, "date_corrected", reason, self._actor, stamp)
        self._install(candidate)
        return _note_public(target)

    @tool
    def reassign_case_note(
        self,
        note_id: str,
        reason: str,
        person_reference: Optional[str] = None,
        household_reference: Optional[str] = None,
        referral_reference: Optional[str] = _UNSET,
    ) -> dict:
        """Re-keys a filed note that was recorded against the wrong person or household.

        Supply at least one of `person_reference` or `household_reference`. The note
        immediately leaves the mistaken case's searches and listings and appears under
        the corrected references; the old keys stay readable in the revision history.
        CaseNotes resolves no identity itself.

        Args:
            note_id: Filed note identifier in CN-<year>-<4-digit> form.
            reason: Why the note is being re-keyed, 1 to 500 characters.
            person_reference: Corrected opaque CaseLink person key; omitted keeps the
                current value.
            household_reference: Corrected opaque CaseLink household key; omitted
                keeps the current value.
            referral_reference: Replacement referral label, or null to clear it;
                omitted keeps the current value.

        Returns:
            The complete updated note with the current references, the new
            `revision_number` and the refreshed `updated_at`.
        """
        note, problem = self._filed_target(note_id)
        if problem:
            return problem
        problem = _validate_reason(reason)
        if problem:
            return problem
        if person_reference is None and household_reference is None:
            return _error(
                "reference_required",
                "Supply a person_reference or a household_reference to re-key the note.",
                "person_reference",
            )
        if person_reference is not None and (
            not isinstance(person_reference, str) or not person_reference.strip()
        ):
            return _error(
                "reference_required",
                "person_reference must be a non-blank CaseLink person key.",
                "person_reference",
            )
        if household_reference is not None and (
            not isinstance(household_reference, str) or not household_reference.strip()
        ):
            return _error(
                "reference_required",
                "household_reference must be a non-blank CaseLink household key.",
                "household_reference",
            )
        if not _is_unset(referral_reference) and referral_reference is not None and (
            not isinstance(referral_reference, str)
        ):
            return _error(
                "invalid_referral_reference",
                "referral_reference must be a string or null.",
                "referral_reference",
            )

        candidate = self._clone()
        target = candidate.notes[note_id]
        if person_reference is not None:
            target.person_reference = person_reference
        if household_reference is not None:
            target.household_reference = household_reference
        if not _is_unset(referral_reference):
            target.referral_reference = referral_reference
        stamp = _stamp(candidate)
        target.revision_number += 1
        target.updated_at = stamp
        _append_revision(candidate, target, "reassigned", reason, self._actor, stamp)
        self._install(candidate)
        return _note_public(target)

    @tool
    def void_case_note(self, note_id: str, reason: str) -> dict:
        """Retires a filed note terminally so it stops appearing in search and listings.

        Use this for a note that must not stand, such as another caller's information or
        a note filed without consent. The note remains readable with its full history
        for audit, and there is no un-void: file a correct note instead.

        Args:
            note_id: Filed note identifier in CN-<year>-<4-digit> form.
            reason: Why the note must not stand, 1 to 500 characters; readable
                afterwards.

        Returns:
            The complete voided note with `status` "void", voided_at, voided_by,
            void_reason and the new `revision_number`.
        """
        note = self._note(note_id)
        if note is None:
            return _error("note_not_found", "No note exists with that identifier.", "note_id")
        if note.author.staff_id != self._actor.staff_id:
            return _error("not_author", "Only the author may void this note.", "note_id")
        if note.status == "void":
            return _error(
                "note_void", "This note is already void; file a correct note instead.", "note_id"
            )
        if note.status != "filed":
            return _error(
                "note_not_filed",
                "A draft cannot be voided; discard it instead.",
                "note_id",
            )
        problem = _validate_reason(reason)
        if problem:
            return problem

        candidate = self._clone()
        target = candidate.notes[note_id]
        stamp = _stamp(candidate)
        target.status = "void"
        target.voided_at = stamp
        target.voided_by = self._actor
        target.void_reason = reason
        target.revision_number += 1
        target.updated_at = stamp
        _append_revision(candidate, target, "voided", reason, self._actor, stamp)
        self._install(candidate)
        return _note_public(target)

    # -- revision history and own drafts ------------------------------------

    @tool
    def list_note_revisions(self, note_id: str) -> dict:
        """Lists every version a note has had, oldest first, with the reason for each.

        Use this to explain a correction or re-key to the caller or the next shift: the
        filed original wording, the original date and the pre-re-key references all
        remain readable here. Void notes remain fully readable.

        Args:
            note_id: Note identifier in CN-<year>-<4-digit> form.

        Returns:
            A dict with `note_id`, `current_revision_number` and a `revisions` list of
            revision_id, revision_number, change_type, reason, changed_by, changed_at
            and the snapshot of the values that became current.
        """
        note = self._note(note_id)
        if note is None:
            return _error("note_not_found", "No note exists with that identifier.", "note_id")
        if not self._visible(note):
            return _error(
                "not_author",
                "A draft is visible only to the adviser who created it.",
                "note_id",
            )
        if note.status == "draft":
            return _error(
                "note_not_filed",
                "A draft has no revisions until it is filed.",
                "note_id",
            )
        rows = [r for r in self.config.revisions.values() if r.note_id == note_id]
        rows.sort(key=lambda r: r.revision_number)
        return {
            "note_id": note_id,
            "current_revision_number": note.revision_number,
            "revisions": [_revision_public(r) for r in rows],
        }

    @tool
    def list_my_drafts(
        self,
        person_reference: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Lists the signed-in adviser's own unfiled drafts, most recently updated first.

        No other adviser's drafts are ever returned. An empty list is a normal success.

        Args:
            person_reference: Optional opaque CaseLink person key; when supplied only
                drafts keyed to that person are returned.
            limit: Maximum drafts, 1 to 50; defaults to 20.
            offset: Number of drafts to skip; defaults to 0.

        Returns:
            A dict with `total`, `limit`, `offset`, `has_more` and a `drafts` list of
            compact rows; read a full draft with `get_case_note`.
        """
        if person_reference is not None and not isinstance(person_reference, str):
            return _error(
                "reference_required",
                "person_reference must be a string when supplied.",
                "person_reference",
            )
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            return _error("invalid_limit", "limit must be an integer from 1 to 50.", "limit")
        limit = min(limit, 50)
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _error("invalid_offset", "offset must be an integer >= 0.", "offset")

        rows = []
        for note in self.config.notes.values():
            if note.status != "draft":
                continue
            if note.author.staff_id != self._actor.staff_id:
                continue
            if person_reference is not None and note.person_reference != person_reference:
                continue
            rows.append(note)
        rows.sort(key=lambda n: (_neg_ts(n.updated_at), n.note_id))
        total = len(rows)
        page = rows[offset : offset + limit]
        drafts = []
        for note in page:
            drafts.append(
                {
                    "note_id": note.note_id,
                    "person_reference": note.person_reference,
                    "household_reference": note.household_reference,
                    "note_date": note.note_date,
                    "headline": note.headline,
                    "topic_codes": list(note.topic_codes),
                    "consent_confirmed": note.consent_confirmed,
                    "created_at": note.created_at,
                    "updated_at": note.updated_at,
                }
            )
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(page) < total,
            "drafts": drafts,
        }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the CaseNotes state."""
    before_model = MainModel(**before)
    after_model = MainModel(**after)

    for note_id, note in after_model.notes.items():
        if note.note_id != note_id:
            raise ValueError(
                f"notes/{note_id}: note_id must equal the key ({note.note_id!r} given)."
            )
        if note.status == "draft":
            if note.revision_number != 0:
                raise ValueError(
                    f"notes/{note_id}/revision_number: a draft must be 0, "
                    f"got {note.revision_number}."
                )
            if note.recorded_at is not None or note.late_entry is not None:
                raise ValueError(
                    f"notes/{note_id}: a draft must have recorded_at and late_entry null."
                )
            if note.voided_at is not None or note.void_reason is not None:
                raise ValueError(f"notes/{note_id}: a draft cannot be voided.")
        elif note.status == "filed":
            if note.revision_number < 1:
                raise ValueError(
                    f"notes/{note_id}/revision_number: a filed note needs >= 1, "
                    f"got {note.revision_number}."
                )
            if note.recorded_at is None or note.late_entry is None:
                raise ValueError(
                    f"notes/{note_id}: a filed note needs recorded_at and late_entry."
                )
            if note.voided_at is not None or note.void_reason is not None:
                raise ValueError(f"notes/{note_id}: a filed note cannot carry void fields.")
        else:
            if note.voided_at is None or not note.void_reason:
                raise ValueError(
                    f"notes/{note_id}: a void note needs voided_at and void_reason."
                )
        for code in note.topic_codes:
            if code not in TOPIC_CODES:
                raise ValueError(
                    f"notes/{note_id}/topic_codes: unknown code {code!r}; "
                    f"accepted values are {TOPIC_CODES}."
                )
        try:
            _parse_date(note.note_date)
        except ValueError:
            raise ValueError(
                f"notes/{note_id}/note_date: {note.note_date!r} is not YYYY-MM-DD."
            )

    for rev_id, rev in after_model.revisions.items():
        if rev.revision_id != rev_id:
            raise ValueError(
                f"revisions/{rev_id}: revision_id must equal the key ({rev.revision_id!r})."
            )
        note = after_model.notes.get(rev.note_id)
        if note is None:
            raise ValueError(
                f"revisions/{rev_id}/note_id: no note {rev.note_id!r} exists; "
                f"add the note before its revisions."
            )
        if rev.change_type != "filed" and not rev.reason:
            raise ValueError(
                f"revisions/{rev_id}/reason: a {rev.change_type} revision needs a reason."
            )

    for note_id, note in before_model.notes.items():
        new_note = after_model.notes.get(note_id)
        if new_note is None:
            if note.status != "draft":
                raise ValueError(
                    f"notes/{note_id}: a filed or void note cannot be deleted; "
                    f"void it instead."
                )
            continue
        if note.status == "void" and new_note.status != "void":
            raise ValueError(
                f"notes/{note_id}/status: void is terminal; {note.status!r} cannot "
                f"become {new_note.status!r}."
            )
        if note.status != "draft" and new_note.revision_number < note.revision_number:
            raise ValueError(
                f"notes/{note_id}/revision_number: committed history cannot go "
                f"backwards ({note.revision_number} -> {new_note.revision_number})."
            )

    for rev_id, rev in before_model.revisions.items():
        new_rev = after_model.revisions.get(rev_id)
        if new_rev is None:
            raise ValueError(
                f"revisions/{rev_id}: revisions are append-only and cannot be removed."
            )
        if new_rev.model_dump() != rev.model_dump():
            raise ValueError(
                f"revisions/{rev_id}: committed revision history cannot be edited."
            )


DATABASE_SCHEMA = [StaffRef, RevisionSnapshot, CaseNote, NoteRevision, MainModel]
TOOL_CLASS = CaseNotes
