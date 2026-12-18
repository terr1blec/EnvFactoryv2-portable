"""AdvisorTags -- synonym and taxonomy desk of WealthAdvisorMemo at Fernwell Partners.

Maps the wording clients and advisors actually use ("nicotine", "loan against", "rainy day
reserve") to canonical tags, and indexes the records those tags point at -- restriction
entries owned by AdvisorLimits, revisions owned by AdvisorDigest and sessions owned by
AdvisorSessions. Pointers carry wording, dates, an owner pointer and the owner's reported
status; they never carry a limit value, unit, holding, verdict or capacity count.
"""

import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - depends on tzdata being present
    from zoneinfo import ZoneInfo

    _LOCAL_ZONE = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover
    _LOCAL_ZONE = timezone(timedelta(hours=-7))

OPENING_TIME = "2026-07-20T15:00:00+00:00"
OKONKWO_HOUSEHOLD = "hh.okonkwo"

DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]
DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CURSOR_RE = re.compile(r"^off(\d+)$")
_TRAILING = ".,;:!?\"'’)]}»…"
_LEADING = "(\"'‘[«<{"
_STATUSES = ("active", "exception", "revoked", "superseded")
_OWNER_SYSTEMS = ("AdvisorLimits", "AdvisorDigest", "AdvisorSessions")
_MATCH_TYPES = ("equivalent", "one_way", "abbreviation")
_MAX_SPAN = 5
_ING_NON_VERBS = (
    "nothing",
    "something",
    "anything",
    "everything",
    "morning",
    "evening",
    "during",
    "spring",
    "string",
    "ceiling",
)


class ToolRefusal(Exception):
    """A controlled refusal: nothing is written to state."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def refuse(code: str, message: str, field: Optional[str] = None):
    raise ToolRefusal(code, message, field)


def refusal_body(error: ToolRefusal) -> dict:
    payload = {"code": error.code, "message": error.message}
    if error.field:
        payload["field"] = error.field
    return {"error": payload}


def parse_iso_date(value, field: str) -> date:
    """Strict YYYY-MM-DD parsing; the parsed date must serialize back verbatim."""
    if not isinstance(value, str):
        refuse("invalid_date", f"{field} must be an ISO date string YYYY-MM-DD", field)
    if not _DATE_RE.match(value):
        refuse("invalid_date", f"{field} must be an ISO date in YYYY-MM-DD form, got {value!r}", field)
    try:
        parsed = date(int(value[0:4]), int(value[5:7]), int(value[8:10]))
    except ValueError:
        refuse("invalid_date", f"{field} is not a real calendar date: {value!r}", field)
    if parsed.isoformat() != value:
        refuse("invalid_date", f"{field} must be zero-padded YYYY-MM-DD, got {value!r}", field)
    return parsed


def parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        refuse("invalid_datetime", f"{field} must be an offset-aware ISO date-time string", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        refuse("invalid_datetime", f"{field} is not an ISO date-time: {value!r}", field)
    if parsed.tzinfo is None:
        refuse("invalid_datetime", f"{field} must include a UTC offset, e.g. 2026-07-21T17:40:00-07:00", field)
    return parsed


def local_date_of(instant: datetime) -> date:
    return instant.astimezone(_LOCAL_ZONE).date()


def normalize_token(token: str) -> str:
    text = unicodedata.normalize("NFC", token).casefold()
    text = text.strip(_TRAILING).lstrip(_LEADING).strip(_TRAILING)
    if not text:
        return ""
    if text.endswith("ies") and len(text) > 4:
        return text[:-3] + "y"
    if text.endswith("ing") and len(text) > 5 and text not in _ING_NON_VERBS:
        return text[:-3]
    if text.endswith("ed") and len(text) > 4:
        return text[:-2]
    if text.endswith("s") and not text.endswith("ss") and len(text) > 3:
        return text[:-1]
    return text


def phrase_tokens(text: str) -> List[Tuple[str, str]]:
    """Return (verbatim token, normalized token) pairs, dropping punctuation-only tokens."""
    normalized = unicodedata.normalize("NFC", text)
    pairs: List[Tuple[str, str]] = []
    for raw in normalized.split():
        folded = normalize_token(raw)
        if folded:
            pairs.append((raw, folded))
    return pairs


def normalized_phrase(text: str) -> str:
    return " ".join(folded for _raw, folded in phrase_tokens(text))


# --------------------------------------------------------------------------- models


class Household(BaseModel):
    household_id: str = Field(description="Peer-owned household handle, hh.okonkwo")
    label: str = Field(description="Human label used by the desk")


class CanonicalTag(BaseModel):
    tag_ref: str = Field(description="Local stable tag identifier, tag.<household>.<key>")
    household_id: str = Field(description="Household this tag is scoped to")
    canonical_key: str = Field(description="Shared restriction key or local topic label")
    kind: Literal["restriction", "commitment", "memo_topic"] = Field(description="Restriction, commitment or memo topic")
    account_scope: str = Field(description="household, each_account or a peer account_id; always carried, never widened")
    label: str = Field(description="Human label of the topic")


class SynonymTerm(BaseModel):
    term_ref: str = Field(description="Local stable identifier of the dictionary row")
    household_id: str = Field(description="Household the phrasing belongs to")
    term: str = Field(description="Phrasing exactly as heard, original casing preserved")
    normalized_term: str = Field(description="Derived normalization used for matching")
    tag_ref: str = Field(description="Canonical tag this phrasing resolves to")
    match_type: Literal["equivalent", "one_way", "abbreviation"] = Field(description="Dictionary match semantics")
    entry_hint: Optional[str] = Field(default=None, description="Free-text hint naming which entry under a shared key is meant; never a status")
    source_note: str = Field(description="Where the phrasing came from")
    state: Literal["current", "superseded"] = Field(default="current", description="Current rows match; superseded rows stay readable as history")
    supersedes_term_ref: Optional[str] = Field(default=None, description="Row this one corrected")
    superseded_by_term_ref: Optional[str] = Field(default=None, description="Row that corrected this one")


class StatusObservation(BaseModel):
    status: Literal["active", "exception", "revoked", "superseded"] = Field(description="Owner-reported status")
    observed_as_of: str = Field(description="ISO date this desk was told that status")
    note: Optional[str] = Field(default=None, description="Short note kept with the observation")
    replacement_pointer_ref: Optional[str] = Field(default=None, description="Pointer that now governs instead")


class TagIndexEntry(BaseModel):
    pointer_ref: str = Field(description="Local stable identifier of the pointer")
    household_id: str = Field(description="Household the pointer belongs to")
    tag_ref: str = Field(description="Canonical tag this pointer answers for")
    owner_system: Literal["AdvisorLimits", "AdvisorDigest", "AdvisorSessions"] = Field(description="Desk that owns the referenced record")
    owner_record_ref: str = Field(description="The owner's own handle, carried verbatim")
    source_wording: str = Field(description="Original wording as recorded by the owner; wording only, no value field")
    recorded_date: str = Field(description="ISO date the owner recorded the wording")
    session_reference: Optional[str] = Field(default=None, description="Opaque peer session handle where it was agreed")
    authorizing_reference: str = Field(description="Accepted revision, session or decision reference that justified indexing")
    owner_reported_window_end: Optional[str] = Field(default=None, description="Inclusive ISO end of an exception window; never extended here")
    state: Literal["current", "history"] = Field(default="current", description="Index placement, independent of the owner status")
    status_observations: List[StatusObservation] = Field(description="Append-only observation trail in report order")
    replacement_pointer_ref: Optional[str] = Field(default=None, description="Pointer that replaced this one")
    supersedes_pointer_ref: Optional[str] = Field(default=None, description="Pointer this one replaced")


def observation(status: str, observed_as_of: str, note: Optional[str] = None, replacement: Optional[str] = None) -> StatusObservation:
    return StatusObservation(status=status, observed_as_of=observed_as_of, note=note, replacement_pointer_ref=replacement)


def _seed_households() -> Dict[str, Household]:
    return {OKONKWO_HOUSEHOLD: Household(household_id=OKONKWO_HOUSEHOLD, label="Okonkwo household")}


def _seed_tags() -> Dict[str, CanonicalTag]:
    rows = [
        ("single_issuer_cap", "restriction", "each_account", "Single-issuer concentration cap, applied to each account separately"),
        ("sector_cap_utilities", "restriction", "household", "Utilities sector cap household-wide"),
        ("liquidity_floor", "restriction", "each_account", "Cash liquidity floor for each account"),
        ("leveraged_borrowing", "restriction", "acct.okonkwo.ira", "No borrowing against the traditional IRA"),
        ("excluded_issuers", "restriction", "household", "Excluded issuers"),
        ("trim_commitment", "commitment", "acct.okonkwo.ira", "Commitment to trim the IRA Alder Ridge position"),
    ]
    return {
        f"tag.okonkwo.{key}": CanonicalTag(
            tag_ref=f"tag.okonkwo.{key}",
            household_id=OKONKWO_HOUSEHOLD,
            canonical_key=key,
            kind=kind,
            account_scope=scope,
            label=label,
        )
        for key, kind, scope, label in rows
    }


def _seed_terms() -> Dict[str, SynonymTerm]:
    tobacco_hint = "tobacco and nicotine producers"
    northvale_hint = "Northvale Defense Systems"
    rows: List[Tuple[str, str, str, Optional[str]]] = [
        ("tobacco", "tag.okonkwo.excluded_issuers", "one_way", tobacco_hint),
        ("smoking", "tag.okonkwo.excluded_issuers", "one_way", tobacco_hint),
        ("nicotine", "tag.okonkwo.excluded_issuers", "one_way", tobacco_hint),
        ("sin stocks", "tag.okonkwo.excluded_issuers", "one_way", tobacco_hint),
        ("margin", "tag.okonkwo.leveraged_borrowing", "equivalent", None),
        ("leverage", "tag.okonkwo.leveraged_borrowing", "equivalent", None),
        ("borrow", "tag.okonkwo.leveraged_borrowing", "equivalent", None),
        ("loan against", "tag.okonkwo.leveraged_borrowing", "equivalent", None),
        ("cash cushion", "tag.okonkwo.liquidity_floor", "one_way", None),
        ("rainy day reserve", "tag.okonkwo.liquidity_floor", "one_way", None),
        ("emergency money", "tag.okonkwo.liquidity_floor", "one_way", None),
        ("concentration", "tag.okonkwo.single_issuer_cap", "one_way", None),
        ("too much in one stock", "tag.okonkwo.single_issuer_cap", "one_way", None),
        ("single stock", "tag.okonkwo.single_issuer_cap", "one_way", None),
        ("utilities", "tag.okonkwo.sector_cap_utilities", "one_way", None),
        ("power companies", "tag.okonkwo.sector_cap_utilities", "one_way", None),
        ("Northvale", "tag.okonkwo.excluded_issuers", "one_way", northvale_hint),
        ("defense names", "tag.okonkwo.excluded_issuers", "one_way", northvale_hint),
    ]
    seeded: Dict[str, SynonymTerm] = {}
    for index, (term, tag_ref, match_type, hint) in enumerate(rows, start=1):
        term_ref = f"trm.okonkwo.{index:04d}"
        seeded[term_ref] = SynonymTerm(
            term_ref=term_ref,
            household_id=OKONKWO_HOUSEHOLD,
            term=term,
            normalized_term=normalized_phrase(term),
            tag_ref=tag_ref,
            match_type=match_type,
            entry_hint=hint,
            source_note="client phrasing recorded at an earlier review call",
            state="current",
        )
    return seeded


def _seed_pointers() -> Dict[str, TagIndexEntry]:
    rows = [
        dict(
            pointer_ref="ptr.okonkwo.limits.lev.ira.20250805",
            tag_ref="tag.okonkwo.leveraged_borrowing",
            owner_system="AdvisorLimits",
            owner_record_ref="lim.okonkwo.lev.ira.20250805",
            source_wording="no borrowing against the traditional IRA",
            recorded_date="2025-08-05",
            session_reference="sess.okonkwo.2025-08-05",
            authorizing_reference="sess.okonkwo.2025-08-05",
            status_observations=[observation("active", "2025-08-05")],
        ),
        dict(
            pointer_ref="ptr.okonkwo.limits.excl.tobacco.20251112",
            tag_ref="tag.okonkwo.excluded_issuers",
            owner_system="AdvisorLimits",
            owner_record_ref="lim.okonkwo.excl.tobacco.20251112",
            source_wording="tobacco and nicotine producers excluded",
            recorded_date="2025-11-12",
            session_reference="sess.okonkwo.2025-11-12",
            authorizing_reference="sess.okonkwo.2025-11-12",
            status_observations=[observation("active", "2025-11-12")],
        ),
        dict(
            pointer_ref="ptr.okonkwo.limits.excl.northvale",
            tag_ref="tag.okonkwo.excluded_issuers",
            owner_system="AdvisorLimits",
            owner_record_ref="lim.okonkwo.excl.northvale",
            source_wording="Northvale Defense Systems excluded as an issuer",
            recorded_date="2025-11-12",
            session_reference="sess.okonkwo.2025-11-12",
            authorizing_reference="sess.okonkwo.2025-11-12",
            state="history",
            status_observations=[
                observation("active", "2025-11-12"),
                observation("revoked", "2026-07-08", "exclusion revoked by the restrictions officer"),
            ],
        ),
        dict(
            pointer_ref="ptr.okonkwo.limits.sic.20250930",
            tag_ref="tag.okonkwo.single_issuer_cap",
            owner_system="AdvisorLimits",
            owner_record_ref="lim.okonkwo.sic.20250930",
            source_wording="single-issuer cap 12% per account",
            recorded_date="2025-09-30",
            session_reference="sess.okonkwo.2025-09-30",
            authorizing_reference="sess.okonkwo.2025-09-30",
            state="history",
            status_observations=[
                observation("active", "2025-09-30"),
                observation("superseded", "2026-04-14", "replaced by the 8% cap", "ptr.okonkwo.limits.sic.20260414"),
            ],
            replacement_pointer_ref="ptr.okonkwo.limits.sic.20260414",
        ),
        dict(
            pointer_ref="ptr.okonkwo.limits.sic.20260414",
            tag_ref="tag.okonkwo.single_issuer_cap",
            owner_system="AdvisorLimits",
            owner_record_ref="lim.okonkwo.sic.20260414",
            source_wording="single-issuer cap 8% for both accounts",
            recorded_date="2026-04-14",
            session_reference="sess.okonkwo.2026-04-14",
            authorizing_reference="sess.okonkwo.2026-04-14",
            status_observations=[observation("active", "2026-04-14")],
            supersedes_pointer_ref="ptr.okonkwo.limits.sic.20250930",
        ),
        dict(
            pointer_ref="ptr.okonkwo.limits.sic.exc.20260618",
            tag_ref="tag.okonkwo.single_issuer_cap",
            owner_system="AdvisorLimits",
            owner_record_ref="lim.okonkwo.sic.exc.20260618",
            source_wording="11% single-issuer exception for the traditional IRA only",
            recorded_date="2026-06-18",
            session_reference="sess.okonkwo.2026-06-18",
            authorizing_reference="sess.okonkwo.2026-06-18",
            owner_reported_window_end="2026-09-30",
            status_observations=[observation("exception", "2026-06-18")],
        ),
        dict(
            pointer_ref="ptr.okonkwo.limits.sector.20260502",
            tag_ref="tag.okonkwo.sector_cap_utilities",
            owner_system="AdvisorLimits",
            owner_record_ref="lim.okonkwo.sector.20260502",
            source_wording="utilities sector cap 25% household-wide",
            recorded_date="2026-05-02",
            session_reference="sess.okonkwo.2026-05-02",
            authorizing_reference="sess.okonkwo.2026-05-02",
            status_observations=[observation("active", "2026-05-02")],
        ),
        dict(
            pointer_ref="ptr.okonkwo.limits.liq.20260414",
            tag_ref="tag.okonkwo.liquidity_floor",
            owner_system="AdvisorLimits",
            owner_record_ref="lim.okonkwo.liq.20260414",
            source_wording="liquidity floor 10% of each account's market value",
            recorded_date="2026-04-14",
            session_reference="sess.okonkwo.2026-04-14",
            authorizing_reference="sess.okonkwo.2026-04-14",
            status_observations=[observation("active", "2026-04-14")],
        ),
        dict(
            pointer_ref="ptr.okonkwo.digest.rev.r2.northvale",
            tag_ref="tag.okonkwo.excluded_issuers",
            owner_system="AdvisorDigest",
            owner_record_ref="rev.okonkwo.q3.r2",
            source_wording="Northvale Defense Systems remains an excluded issuer",
            recorded_date="2026-07-02",
            session_reference=None,
            authorizing_reference="rev.okonkwo.q3.r2",
            status_observations=[observation("active", "2026-07-02")],
        ),
        dict(
            pointer_ref="ptr.okonkwo.digest.rev.r2.sector",
            tag_ref="tag.okonkwo.sector_cap_utilities",
            owner_system="AdvisorDigest",
            owner_record_ref="rev.okonkwo.q3.r2",
            source_wording="utilities exposure is capped at 25% household-wide",
            recorded_date="2026-07-02",
            session_reference=None,
            authorizing_reference="rev.okonkwo.q3.r2",
            status_observations=[observation("active", "2026-07-02")],
        ),
    ]
    return {
        row["pointer_ref"]: TagIndexEntry(household_id=OKONKWO_HOUSEHOLD, **row) for row in rows
    }


class AdvisorTagsConfig(BaseModel):
    """Complete AdvisorTags state; an empty dict yields the shared opening world."""

    current_time: str = Field(default=OPENING_TIME, description="Runtime-owned clock; the local date drives as-of defaults")
    households: Dict[str, Household] = Field(default_factory=_seed_households, description="Indexed households")
    tags: Dict[str, CanonicalTag] = Field(default_factory=_seed_tags, description="Canonical tags keyed by tag_ref")
    terms: Dict[str, SynonymTerm] = Field(default_factory=_seed_terms, description="Synonym dictionary keyed by term_ref")
    pointers: Dict[str, TagIndexEntry] = Field(default_factory=_seed_pointers, description="Index pointers keyed by pointer_ref")
    term_seq: int = Field(default=18, description="Dictionary id counter")


AUTHORING_POLICY = {
    "seed": ["/households", "/tags", "/terms", "/pointers"],
    "advance": [],
    "protected": ["/current_time", "/term_seq"],
    "collections": {
        "/households": {"key": "household_id"},
        "/tags": {"key": "tag_ref"},
        "/terms": {"key": "term_ref", "counter": "/term_seq", "counter_prefix": "trm.okonkwo."},
        "/pointers": {"key": "pointer_ref"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance: links, duplicates and committed history."""
    households = after.get("households") or {}
    tags = after.get("tags") or {}
    terms = after.get("terms") or {}
    pointers = after.get("pointers") or {}

    for tag_ref in sorted(tags):
        tag = tags[tag_ref]
        if tag.get("tag_ref") != tag_ref:
            raise ValueError(f"tag {tag_ref}: tag_ref field must equal its key {tag_ref!r}, got {tag.get('tag_ref')!r}")
        if tag.get("household_id") not in households:
            raise ValueError(
                f"tag {tag_ref}: household_id {tag.get('household_id')!r} is not a declared household; declare /households/{tag.get('household_id')} or fix the tag"
            )

    current_terms: Dict[Tuple[str, str], str] = {}
    for term_ref in sorted(terms):
        term = terms[term_ref]
        if term.get("term_ref") != term_ref:
            raise ValueError(f"term {term_ref}: term_ref field must equal its key {term_ref!r}, got {term.get('term_ref')!r}")
        household_id = term.get("household_id")
        if household_id not in households:
            raise ValueError(f"term {term_ref}: household_id {household_id!r} is not a declared household")
        tag = tags.get(term.get("tag_ref"))
        if tag is None:
            raise ValueError(
                f"term {term_ref} ({term.get('term')!r}): tag_ref {term.get('tag_ref')!r} does not exist; create that tag first"
            )
        if tag.get("household_id") != household_id:
            raise ValueError(
                f"term {term_ref} ({term.get('term')!r}): tag {term.get('tag_ref')} belongs to household {tag.get('household_id')!r}, not {household_id!r}"
            )
        if not str(term.get("normalized_term") or "").strip():
            raise ValueError(f"term {term_ref}: normalized_term must not be blank")
        if term.get("state") == "current":
            key = (household_id, term.get("normalized_term"))
            if key in current_terms:
                raise ValueError(
                    f"term {term_ref} ({term.get('term')!r}) repeats the current phrasing held by {current_terms[key]}; mark one superseded"
                )
            current_terms[key] = term_ref

    identities: Dict[Tuple[str, str, str, str, str], str] = {}
    old_pointers = before.get("pointers") or {}
    for pointer_ref in sorted(pointers):
        entry = pointers[pointer_ref]
        if entry.get("pointer_ref") != pointer_ref:
            raise ValueError(f"pointer {pointer_ref}: pointer_ref field must equal its key {pointer_ref!r}")
        household_id = entry.get("household_id")
        if household_id not in households:
            raise ValueError(f"pointer {pointer_ref}: household_id {household_id!r} is not a declared household")
        tag = tags.get(entry.get("tag_ref"))
        if tag is None:
            raise ValueError(f"pointer {pointer_ref}: tag_ref {entry.get('tag_ref')!r} does not exist")
        if tag.get("household_id") != household_id:
            raise ValueError(f"pointer {pointer_ref}: tag {entry.get('tag_ref')} belongs to another household")
        observations = entry.get("status_observations") or []
        if not observations:
            raise ValueError(f"pointer {pointer_ref}: at least one status observation is required")
        recorded = entry.get("recorded_date") or ""
        previous = ""
        latest = None
        for obs in observations:
            day = obs.get("observed_as_of") or ""
            if day < recorded:
                raise ValueError(f"pointer {pointer_ref}: observation {day!r} precedes recorded_date {recorded!r}")
            if day < previous:
                raise ValueError(f"pointer {pointer_ref}: observation {day!r} is out of order after {previous!r}")
            previous = day
            latest = obs
        window_end = entry.get("owner_reported_window_end")
        if window_end and window_end < recorded:
            raise ValueError(f"pointer {pointer_ref}: owner_reported_window_end {window_end!r} precedes recorded_date {recorded!r}")
        replacement = entry.get("replacement_pointer_ref")
        if replacement and replacement not in pointers:
            raise ValueError(f"pointer {pointer_ref}: replacement_pointer_ref {replacement!r} does not exist")
        if entry.get("state") == "current" and latest and latest.get("status") in ("revoked", "superseded"):
            raise ValueError(
                f"pointer {pointer_ref}: state is current but the latest observation is {latest.get('status')!r}; move it to history"
            )
        if entry.get("state") == "current":
            identity = (
                household_id,
                entry.get("tag_ref"),
                entry.get("owner_system"),
                entry.get("owner_record_ref"),
                recorded,
            )
            if identity in identities:
                raise ValueError(
                    f"pointer {pointer_ref}: another current pointer {identities[identity]} already answers {identity}"
                )
            identities[identity] = pointer_ref
        old = old_pointers.get(pointer_ref)
        if old:
            old_observations = old.get("status_observations") or []
            if observations[: len(old_observations)] != old_observations:
                raise ValueError(
                    f"pointer {pointer_ref}: committed status observations were rewritten; append a new observation instead"
                )
            for immutable in (
                "household_id",
                "tag_ref",
                "owner_system",
                "owner_record_ref",
                "source_wording",
                "recorded_date",
                "owner_reported_window_end",
            ):
                if old.get(immutable) != entry.get(immutable):
                    raise ValueError(
                        f"pointer {pointer_ref}: {immutable} is committed history and cannot change ({old.get(immutable)!r} -> {entry.get(immutable)!r})"
                    )


class AdvisorTags:
    """Synonym dictionary and tag index for the Okonkwo household."""

    def __init__(self, config: dict):
        self.config = AdvisorTagsConfig(**config)

    # ------------------------------------------------------------------ helpers
    def today(self) -> date:
        instant = datetime.fromisoformat(self.config.current_time)
        if instant.tzinfo is None:
            instant = instant.replace(tzinfo=timezone.utc)
        return local_date_of(instant)

    def require_household(self, household_id) -> Household:
        if not isinstance(household_id, str) or not household_id.strip():
            refuse("invalid_argument", "household_id must be a non-blank string such as hh.okonkwo", "household_id")
        household = self.config.households.get(household_id)
        if household is None:
            refuse("unknown_household", f"household {household_id} is not indexed by this desk", "household_id")
        return household

    def require_tag(self, household_id: str, tag_ref) -> CanonicalTag:
        if not isinstance(tag_ref, str) or not tag_ref.strip():
            refuse("invalid_argument", "tag_ref must be a non-blank string such as tag.okonkwo.sector_cap_utilities", "tag_ref")
        tag = self.config.tags.get(tag_ref)
        if tag is None or tag.household_id != household_id:
            refuse("unknown_tag", f"tag {tag_ref} is not held for household {household_id}", "tag_ref")
        return tag

    def require_pointer(self, pointer_ref) -> TagIndexEntry:
        if not isinstance(pointer_ref, str) or not pointer_ref.strip():
            refuse("invalid_argument", "pointer_ref must be a non-blank pointer handle", "pointer_ref")
        entry = self.config.pointers.get(pointer_ref)
        if entry is None:
            refuse("unknown_pointer", f"pointer {pointer_ref} is not held by this desk", "pointer_ref")
        return entry

    def replacement_chain_reaches(self, start: str, target: str) -> bool:
        """True when following replacement links from start reaches target; a cycle guard."""
        seen: List[str] = []
        current: Optional[str] = start
        while current is not None and current not in seen:
            if current == target:
                return True
            seen.append(current)
            following = self.config.pointers.get(current)
            current = following.replacement_pointer_ref if following is not None else None
        return False

    def resolve_as_of(self, as_of_date) -> Tuple[date, bool]:
        today = self.today()
        if as_of_date is None:
            return today, False
        parsed = parse_iso_date(as_of_date, "as_of_date")
        return parsed, parsed > today

    def require_bool(self, value, field: str) -> bool:
        if not isinstance(value, bool):
            refuse("invalid_argument", f"{field} must be a JSON boolean", field)
        return value

    def require_status(self, value, field: str) -> str:
        if not isinstance(value, str) or value not in _STATUSES:
            refuse("invalid_status", f"{field} must be one of {', '.join(_STATUSES)}", field)
        return value

    def derived(self, entry: TagIndexEntry, as_of: date) -> dict:
        """What governed the requested date: latest owner observation plus inclusive window end.

        The bucket and placement are derived from the observation trail effective at
        `as_of`, never from today's stored index placement, so a later revocation or
        supersession cannot rewrite an earlier date's current truth.
        """
        as_of_text = as_of.isoformat()
        if entry.recorded_date > as_of_text:
            return {}
        latest = None
        for observed in entry.status_observations:
            if observed.observed_as_of <= as_of_text:
                if latest is None or observed.observed_as_of >= latest.observed_as_of:
                    latest = observed
        status = latest.status if latest else "unobserved"
        observed_as_of = latest.observed_as_of if latest else None
        window_end = entry.owner_reported_window_end
        window_expired = bool(window_end) and as_of_text > window_end
        is_active = status in ("active", "exception") and not window_expired
        return {
            "status": status,
            "observed_as_of": observed_as_of,
            "window_expired": window_expired,
            "bucket": "active" if is_active else "history",
            "state": "current" if is_active else "history",
        }

    def entry_row(self, entry: TagIndexEntry, derived: dict, tag: CanonicalTag) -> dict:
        return {
            "pointer_ref": entry.pointer_ref,
            "tag_ref": entry.tag_ref,
            "canonical_key": tag.canonical_key,
            "account_scope": tag.account_scope,
            "owner_system": entry.owner_system,
            "owner_record_ref": entry.owner_record_ref,
            "source_wording": entry.source_wording,
            "recorded_date": entry.recorded_date,
            "session_reference": entry.session_reference,
            "owner_reported_status": derived["status"],
            "status_observed_as_of": derived["observed_as_of"],
            "owner_reported_window_end": entry.owner_reported_window_end,
            "window_expired": derived["window_expired"],
            "state": derived["state"],
            "stored_state": entry.state,
            "replacement_pointer_ref": entry.replacement_pointer_ref,
            "bucket": derived["bucket"],
            "requires_owner_read": True,
        }

    def collect(self, tag: CanonicalTag, as_of: date, include_history: bool) -> List[dict]:
        rows = []
        for entry in self.config.pointers.values():
            if entry.household_id != tag.household_id or entry.tag_ref != tag.tag_ref:
                continue
            derived = self.derived(entry, as_of)
            if not derived:
                continue
            if derived["bucket"] == "history" and not include_history:
                continue
            rows.append(self.entry_row(entry, derived, tag))
        rows.sort(key=lambda row: row["pointer_ref"])
        rows.sort(key=lambda row: row["recorded_date"], reverse=True)
        rows.sort(key=lambda row: 0 if row["bucket"] == "active" else 1)
        return rows

    def synonym_row(self, term: SynonymTerm) -> dict:
        return {
            "term_ref": term.term_ref,
            "term": term.term,
            "match_type": term.match_type,
            "entry_hint": term.entry_hint,
            "state": term.state,
            "source_note": term.source_note,
        }

    def match_phrase(self, household_id: str, pairs: List[Tuple[str, str]]) -> List[dict]:
        folded = [pair[1] for pair in pairs]
        lookup: Dict[Tuple[str, ...], SynonymTerm] = {}
        for term in sorted(self.config.terms.values(), key=lambda row: row.term_ref):
            if term.household_id != household_id or term.state != "current":
                continue
            lookup[tuple(term.normalized_term.split())] = term
        found: List[dict] = []
        index = 0
        total = len(folded)
        while index < total:
            chosen = None
            for span in range(min(_MAX_SPAN, total - index), 0, -1):
                term = lookup.get(tuple(folded[index:index + span]))
                if term is not None:
                    chosen = (span, term)
                    break
            if chosen is None:
                index += 1
                continue
            span, term = chosen
            found.append(
                {
                    "term": term,
                    "matched_text": " ".join(pair[0] for pair in pairs[index:index + span]),
                    "span": span,
                }
            )
            index += span
        return found

    def candidates(self, household_id: str, pairs: List[Tuple[str, str]]) -> List[dict]:
        wanted = {pair[1] for pair in pairs}
        scored = []
        for term in sorted(self.config.terms.values(), key=lambda row: row.term_ref):
            if term.household_id != household_id or term.state != "current":
                continue
            tokens = {token for token in term.normalized_term.split()}
            overlap = len(tokens & wanted)
            if overlap:
                scored.append((-overlap, term.normalized_term, term.term_ref, term))
        scored.sort(key=lambda item: item[:3])
        chosen = scored[:5]
        if not chosen:
            fallback = [
                term
                for term in sorted(self.config.terms.values(), key=lambda row: row.term_ref)
                if term.household_id == household_id and term.state == "current"
            ][:3]
            chosen = [(0, term.normalized_term, term.term_ref, term) for term in fallback]
        out = []
        for _neg, _norm, _ref, term in chosen:
            tag = self.config.tags.get(term.tag_ref)
            out.append(
                {
                    "term": term.term,
                    "term_ref": term.term_ref,
                    "tag_ref": term.tag_ref,
                    "canonical_key": tag.canonical_key if tag else None,
                }
            )
        return out

    def next_term_ref(self, cfg: AdvisorTagsConfig, household_id: str) -> str:
        slug = household_id.split(".")[-1]
        number = cfg.term_seq + 1
        while f"trm.{slug}.{number:04d}" in cfg.terms:
            number += 1
        cfg.term_seq = number
        return f"trm.{slug}.{number:04d}"

    def next_pointer_ref(self, cfg: AdvisorTagsConfig, household_id: str, owner_record_ref: str) -> str:
        slug = household_id.split(".")[-1]
        core = re.sub(r"[^a-z0-9.]+", ".", owner_record_ref.casefold()).strip(".")
        base = f"ptr.{slug}.{core}" if core else f"ptr.{slug}.entry"
        candidate = base
        suffix = 2
        while candidate in cfg.pointers:
            candidate = f"{base}.{suffix}"
            suffix += 1
        return candidate

    def commit(self, cfg: AdvisorTagsConfig) -> None:
        try:
            validate_authoring(self.config.model_dump(), cfg.model_dump(), "tool")
        except ValueError as error:
            refuse("invalid_state", f"the resulting state would break a tag index invariant: {error}")
        self.config = AdvisorTagsConfig(**cfg.model_dump())

    def full_entry(self, entry: TagIndexEntry, as_of: date, projected: bool) -> dict:
        tag = self.config.tags[entry.tag_ref]
        derived = self.derived(entry, as_of)
        row = {
            "pointer_ref": entry.pointer_ref,
            "household_id": entry.household_id,
            "tag_ref": entry.tag_ref,
            "canonical_key": tag.canonical_key,
            "account_scope": tag.account_scope,
            "owner_system": entry.owner_system,
            "owner_record_ref": entry.owner_record_ref,
            "source_wording": entry.source_wording,
            "recorded_date": entry.recorded_date,
            "session_reference": entry.session_reference,
            "authorizing_reference": entry.authorizing_reference,
            "owner_reported_window_end": entry.owner_reported_window_end,
            "window_expired": derived.get("window_expired", False),
            "state": entry.state,
            "state_as_of_date": derived.get("state", "unobserved"),
            "replacement_pointer_ref": entry.replacement_pointer_ref,
            "supersedes_pointer_ref": entry.supersedes_pointer_ref,
            "status_observations": [
                {
                    "status": observed.status,
                    "observed_as_of": observed.observed_as_of,
                    "note": observed.note,
                    "replacement_pointer_ref": observed.replacement_pointer_ref,
                }
                for observed in entry.status_observations
            ],
            "owner_reported_status": derived.get("status", "unobserved"),
            "status_observed_as_of": derived.get("observed_as_of"),
            "status_as_of_date": derived.get("observed_as_of"),
            "as_of_date": as_of.isoformat(),
            "projected": projected,
            "recorded_after_as_of": not bool(derived),
            "requires_owner_read": True,
        }
        return row

    # === TOOLS ===

    @tool
    def list_tag_catalog(self, household_id: str) -> dict:
        """List every canonical tag, its known phrasings and its pointer counts for one household.

        Cold discovery: the tags, term refs, pointer counts and scopes returned here are the
        handles every other call needs. Counts use the same active/history bucket rule as the
        index reads at the current local date.

        Args:
            household_id: Indexed peer household handle, `hh.okonkwo` for the Okonkwo household.

        Returns:
            dict with `household_id`, `count` and `tags` sorted by `canonical_key`; each tag carries
            `tag_ref`, `canonical_key`, `kind`, `account_scope`, `label`, `synonyms` (current rows
            first, superseded rows kept as history), `current_entry_count`, `history_entry_count`
            and `requires_owner_read`. No value, unit, holding, verdict or capacity is returned.
        """
        try:
            household = self.require_household(household_id)
            today = self.today()
            rows = []
            for tag in sorted(self.config.tags.values(), key=lambda item: (item.canonical_key, item.tag_ref)):
                if tag.household_id != household.household_id:
                    continue
                synonyms = [
                    self.synonym_row(term)
                    for term in sorted(
                        self.config.terms.values(),
                        key=lambda item: (0 if item.state == "current" else 1, item.term_ref),
                    )
                    if term.household_id == tag.household_id and term.tag_ref == tag.tag_ref
                ]
                active_count = 0
                history_count = 0
                for entry in self.config.pointers.values():
                    if entry.household_id != tag.household_id or entry.tag_ref != tag.tag_ref:
                        continue
                    derived = self.derived(entry, today)
                    if not derived:
                        continue
                    if derived["bucket"] == "active":
                        active_count += 1
                    else:
                        history_count += 1
                rows.append(
                    {
                        "tag_ref": tag.tag_ref,
                        "canonical_key": tag.canonical_key,
                        "kind": tag.kind,
                        "account_scope": tag.account_scope,
                        "label": tag.label,
                        "synonyms": synonyms,
                        "current_entry_count": active_count,
                        "history_entry_count": history_count,
                        "requires_owner_read": True,
                    }
                )
            return {"household_id": household.household_id, "count": len(rows), "tags": rows}
        except ToolRefusal as error:
            return refusal_body(error)

    @tool
    def resolve_paraphrase(
        self,
        household_id: str,
        phrase: str,
        as_of_date: Optional[DateStr] = None,
        include_history: bool = False,
    ) -> dict:
        """Resolve the client's own words into canonical tags plus the pointers that lead to the owning desk.

        The phrase is normalised and matched against this household's current synonym dictionary;
        the matched tags are then answered from the pointer index, never by free-text search. Read
        only: nothing is stored and no status is changed.

        Args:
            household_id: Indexed peer household handle, `hh.okonkwo`.
            phrase: Wording exactly as heard, e.g. `nothing may be borrowed against the retirement account`.
            as_of_date: ISO `YYYY-MM-DD` whose truth is wanted; defaults to the current local date and a
                later date is answered with `projected` true without recording anything.
            include_history: When true also returns revoked, superseded, unobserved and window-expired
                pointers, flagged with their status, observation date and replacement pointer.

        Returns:
            dict with `phrase`, `normalized_phrase`, `as_of_date`, `projected`, `match_state`
            (`matched` or `no_match`), `matches` ranked by matched span then `canonical_key` with
            `tag_ref`, `account_scope`, `matched_terms` and `entries` (wording, dates, session
            reference, `owner_record_ref`, observed status, `requires_owner_read`), and `candidates`
            (up to five near terms, never pointers) when nothing matched. Each entry's `state` and
            `bucket` are the placement at `as_of_date` (derived from the observation trail and the
            inclusive exception window); `stored_state` is today's index placement.
        """
        try:
            household = self.require_household(household_id)
            if not isinstance(phrase, str) or not phrase.strip():
                refuse("invalid_phrase", "phrase must be a non-blank string of the words actually heard", "phrase")
            include_history = self.require_bool(include_history, "include_history")
            as_of, projected = self.resolve_as_of(as_of_date)
            pairs = phrase_tokens(phrase)
            found = self.match_phrase(household.household_id, pairs)
            if not found:
                return {
                    "household_id": household.household_id,
                    "phrase": phrase,
                    "normalized_phrase": normalized_phrase(phrase),
                    "as_of_date": as_of.isoformat(),
                    "projected": projected,
                    "include_history": include_history,
                    "match_state": "no_match",
                    "matches": [],
                    "candidates": self.candidates(household.household_id, pairs),
                }
            grouped: Dict[str, dict] = {}
            for hit in found:
                term = hit["term"]
                tag = self.config.tags[term.tag_ref]
                group = grouped.get(tag.tag_ref)
                if group is None:
                    group = {"tag": tag, "terms": [], "longest": 0}
                    grouped[tag.tag_ref] = group
                group["terms"].append(
                    {
                        "term_ref": term.term_ref,
                        "term": term.term,
                        "match_type": term.match_type,
                        "entry_hint": term.entry_hint,
                        "matched_text": hit["matched_text"],
                    }
                )
                group["longest"] = max(group["longest"], hit["span"])
            matches = []
            ordered = sorted(grouped.values(), key=lambda group: (-group["longest"], group["tag"].canonical_key, group["tag"].tag_ref))
            for group in ordered:
                tag = group["tag"]
                matches.append(
                    {
                        "tag_ref": tag.tag_ref,
                        "canonical_key": tag.canonical_key,
                        "kind": tag.kind,
                        "account_scope": tag.account_scope,
                        "label": tag.label,
                        "matched_terms": group["terms"],
                        "entries": self.collect(tag, as_of, include_history),
                        "requires_owner_read": True,
                    }
                )
            return {
                "household_id": household.household_id,
                "phrase": phrase,
                "normalized_phrase": normalized_phrase(phrase),
                "as_of_date": as_of.isoformat(),
                "projected": projected,
                "include_history": include_history,
                "match_state": "matched",
                "matches": matches,
                "candidates": [],
            }
        except ToolRefusal as error:
            return refusal_body(error)

    @tool
    def search_index(
        self,
        household_id: str,
        tag_ref: Optional[str] = None,
        canonical_key: Optional[str] = None,
        as_of_date: Optional[DateStr] = None,
        include_history: bool = False,
        limit: int = 20,
        cursor: Optional[str] = None,
    ) -> dict:
        """Retrieve the pointers held for one known tag or canonical key, active bucket first.

        This is the index backend: it reads postings for an exact tag handle, never free text and
        never with a similarity fallback, so a repeated call reproduces the same list.

        Args:
            household_id: Indexed peer household handle, `hh.okonkwo`.
            tag_ref: Tag handle from list_tag_catalog or a resolution; supply this or `canonical_key`.
            canonical_key: Shared key or local topic label, e.g. `sector_cap_utilities`; alternative to `tag_ref`.
            as_of_date: ISO `YYYY-MM-DD` whose truth is wanted; defaults to the current local date and a
                later date is answered with `projected` true without recording anything.
            include_history: When true also returns revoked, superseded, unobserved and window-expired pointers.
            limit: Page size, 1 to 100; default 20.
            cursor: Opaque `next_cursor` returned by a previous call for the same query.

        Returns:
            dict with `canonical_key`, `tag_ref`, `as_of_date`, `projected`, `active_count`,
            `history_count` (whole result, not the page), `entries` (wording, dates, session reference,
            owner pointer, observed status, replacement pointer, `requires_owner_read`) and
            `next_cursor`. Entry `state` and `bucket` are decided at `as_of_date` from the observation
            trail and the inclusive exception window, so a later supersession does not rewrite the
            requested date; `stored_state` is today's index placement.
        """
        try:
            household = self.require_household(household_id)
            if tag_ref is not None and canonical_key is not None:
                refuse("conflicting_tag_selector", "supply either tag_ref or canonical_key, not both", "canonical_key")
            if tag_ref is None and canonical_key is None:
                refuse("missing_tag_selector", "supply a tag_ref or a canonical_key to read the index", "tag_ref")
            if canonical_key is not None and (not isinstance(canonical_key, str) or not canonical_key.strip()):
                refuse("invalid_argument", "canonical_key must be a non-blank string", "canonical_key")
            if tag_ref is not None:
                tag = self.require_tag(household.household_id, tag_ref)
            else:
                matching = sorted(
                    (
                        item
                        for item in self.config.tags.values()
                        if item.household_id == household.household_id and item.canonical_key == canonical_key
                    ),
                    key=lambda item: item.tag_ref,
                )
                if not matching:
                    refuse("unknown_tag", f"no tag for canonical_key {canonical_key} is held for household {household.household_id}", "canonical_key")
                tag = matching[0]
            include_history = self.require_bool(include_history, "include_history")
            if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 100:
                refuse("invalid_limit", "limit must be an integer between 1 and 100", "limit")
            offset = 0
            if cursor is not None:
                if not isinstance(cursor, str):
                    refuse("invalid_cursor", "cursor must be the opaque next_cursor string of a previous call", "cursor")
                matched_cursor = _CURSOR_RE.match(cursor)
                if matched_cursor is None:
                    refuse("invalid_cursor", f"cursor {cursor!r} was not issued by a previous search_index call", "cursor")
                offset = int(matched_cursor.group(1))
            as_of, projected = self.resolve_as_of(as_of_date)
            rows = self.collect(tag, as_of, include_history)
            active_count = sum(1 for row in rows if row["bucket"] == "active")
            history_count = len(rows) - active_count
            page = rows[offset:offset + limit]
            next_offset = offset + limit
            return {
                "household_id": household.household_id,
                "canonical_key": tag.canonical_key,
                "tag_ref": tag.tag_ref,
                "account_scope": tag.account_scope,
                "as_of_date": as_of.isoformat(),
                "projected": projected,
                "include_history": include_history,
                "active_count": active_count,
                "history_count": history_count,
                "entries": page,
                "next_cursor": f"off{next_offset}" if next_offset < len(rows) else None,
            }
        except ToolRefusal as error:
            return refusal_body(error)

    @tool
    def get_index_entry(self, pointer_ref: str, as_of_date: Optional[DateStr] = None) -> dict:
        """Read one pointer in full, including its observation trail and replacement chain.

        Use this after a resolution to tell a live constraint from one that was revoked, superseded
        or whose exception window has closed, then follow `owner_record_ref` into the owning desk
        for the governing value.

        Args:
            pointer_ref: Pointer handle from resolve_paraphrase, search_index or a replacement pointer.
            as_of_date: ISO `YYYY-MM-DD` whose status is wanted; defaults to the current local date and
                a later date is answered with `projected` true without recording anything.

        Returns:
            dict with the full entry: `tag_ref`, `canonical_key`, `account_scope`, `owner_system`,
            `owner_record_ref`, `source_wording`, `recorded_date`, `session_reference`,
            `authorizing_reference`, `owner_reported_window_end`, `window_expired`, `state`,
            `replacement_pointer_ref`, `supersedes_pointer_ref`, `status_observations`,
            `owner_reported_status` with `status_observed_as_of`, `state_as_of_date` (the placement at
            `as_of_date`; `state` is today's stored placement) and `requires_owner_read`.
        """
        try:
            entry = self.require_pointer(pointer_ref)
            as_of, projected = self.resolve_as_of(as_of_date)
            return self.full_entry(entry, as_of, projected)
        except ToolRefusal as error:
            return refusal_body(error)

    @tool
    def add_synonym(
        self,
        household_id: str,
        term: str,
        tag_ref: str,
        match_type: Literal["equivalent", "one_way", "abbreviation"],
        source_note: str,
        entry_hint: Optional[str] = None,
        supersedes_term_ref: Optional[str] = None,
    ) -> dict:
        """Record a phrasing the client or an advisor actually used against a tag, or correct a wrong mapping.

        The stored row is what resolve_paraphrase matches on the next call. A correction keeps the old
        row readable as `superseded` with both chain links set, so at most one current row per phrasing
        ever matches. Nothing numeric, no owner status and no owner record is written here.

        Args:
            household_id: Indexed peer household handle, `hh.okonkwo`.
            term: Phrasing verbatim as heard, original casing kept, 1 to 5 whitespace-separated words,
                e.g. `borrowed against`.
            tag_ref: Target tag handle from list_tag_catalog, e.g. `tag.okonkwo.leveraged_borrowing`.
            match_type: `equivalent` (bidirectional semantics), `one_way` (caller input resolves to the
                tag only) or `abbreviation`.
            source_note: Where the phrasing came from, e.g. `client phrasing heard on the 2026-07-20 call`.
            entry_hint: Optional free-text hint naming which entry under a shared key is meant, e.g.
                `Northvale Defense Systems`; a hint, never a status.
            supersedes_term_ref: term_ref of an existing row this addition corrects; that row is kept as
                superseded history instead of being deleted.

        Returns:
            dict with `created` and the stored row: `term_ref`, `term`, `normalized_term`, `tag_ref`,
            `match_type`, `entry_hint`, `source_note`, `state`, `supersedes_term_ref` and
            `superseded_by_term_ref`. An exact repeat of an existing row returns it with `created` false.
        """
        try:
            household = self.require_household(household_id)
            tag = self.require_tag(household.household_id, tag_ref)
            if not isinstance(term, str) or not term.strip():
                refuse("invalid_term", "term must be a non-blank phrasing as heard", "term")
            tokens = phrase_tokens(term)
            if not tokens or len(tokens) > _MAX_SPAN:
                refuse("invalid_term", f"term must be 1 to {_MAX_SPAN} whitespace-separated words", "term")
            if not isinstance(match_type, str) or match_type not in _MATCH_TYPES:
                refuse("invalid_match_type", f"match_type must be one of {', '.join(_MATCH_TYPES)}", "match_type")
            if not isinstance(source_note, str) or not source_note.strip():
                refuse("missing_source_note", "source_note must state where the phrasing came from", "source_note")
            hint = None
            if entry_hint is not None:
                if not isinstance(entry_hint, str):
                    refuse("invalid_argument", "entry_hint must be a string or null", "entry_hint")
                hint = entry_hint.strip() or None
            supersede = None
            if supersedes_term_ref is not None:
                if not isinstance(supersedes_term_ref, str) or not supersedes_term_ref.strip():
                    refuse("invalid_argument", "supersedes_term_ref must be an existing term_ref or null", "supersedes_term_ref")
                target = self.config.terms.get(supersedes_term_ref)
                if target is None or target.household_id != household.household_id:
                    refuse("unknown_term", f"term {supersedes_term_ref} is not held for household {household.household_id}", "supersedes_term_ref")
                if target.state != "current":
                    refuse(
                        "invalid_supersede_target",
                        f"term {supersedes_term_ref} ({target.term!r}) is already superseded by {target.superseded_by_term_ref}",
                        "supersedes_term_ref",
                    )
                supersede = target
            normalized = normalized_phrase(term)
            current = [
                row
                for row in sorted(self.config.terms.values(), key=lambda item: item.term_ref)
                if row.household_id == household.household_id and row.state == "current" and row.normalized_term == normalized
            ]
            if supersede is None:
                for row in current:
                    if row.tag_ref == tag.tag_ref and row.match_type == match_type and (row.entry_hint or None) == hint:
                        return {
                            "created": False,
                            "term_ref": row.term_ref,
                            "household_id": row.household_id,
                            "term": row.term,
                            "normalized_term": row.normalized_term,
                            "tag_ref": row.tag_ref,
                            "match_type": row.match_type,
                            "entry_hint": row.entry_hint,
                            "source_note": row.source_note,
                            "state": row.state,
                            "supersedes_term_ref": row.supersedes_term_ref,
                            "superseded_by_term_ref": row.superseded_by_term_ref,
                        }
            survivors = [row for row in current if supersede is None or row.term_ref != supersede.term_ref]
            if survivors:
                blocker = survivors[0]
                refuse(
                    "conflicting_synonym",
                    f"term {normalized!r} is already current on {blocker.tag_ref} as {blocker.match_type}; supply supersedes_term_ref {blocker.term_ref} to correct it",
                    "term",
                )
            cfg = self.config.model_copy(deep=True)
            new_ref = self.next_term_ref(cfg, household.household_id)
            cfg.terms[new_ref] = SynonymTerm(
                term_ref=new_ref,
                household_id=household.household_id,
                term=term,
                normalized_term=normalized,
                tag_ref=tag.tag_ref,
                match_type=match_type,
                entry_hint=hint,
                source_note=source_note,
                state="current",
                supersedes_term_ref=supersede.term_ref if supersede else None,
            )
            if supersede is not None:
                cfg.terms[supersede.term_ref].state = "superseded"
                cfg.terms[supersede.term_ref].superseded_by_term_ref = new_ref
            self.commit(cfg)
            stored = cfg.terms[new_ref]
            return {
                "created": True,
                "term_ref": stored.term_ref,
                "household_id": stored.household_id,
                "term": stored.term,
                "normalized_term": stored.normalized_term,
                "tag_ref": stored.tag_ref,
                "match_type": stored.match_type,
                "entry_hint": stored.entry_hint,
                "source_note": stored.source_note,
                "state": stored.state,
                "supersedes_term_ref": stored.supersedes_term_ref,
                "superseded_by_term_ref": stored.superseded_by_term_ref,
            }
        except ToolRefusal as error:
            return refusal_body(error)

    def pointer_result(self, entry: TagIndexEntry, created: bool, replaced: Optional[dict]) -> dict:
        latest = entry.status_observations[-1]
        tag = self.config.tags[entry.tag_ref]
        return {
            "created": created,
            "pointer_ref": entry.pointer_ref,
            "household_id": entry.household_id,
            "tag_ref": entry.tag_ref,
            "canonical_key": tag.canonical_key,
            "account_scope": tag.account_scope,
            "owner_system": entry.owner_system,
            "owner_record_ref": entry.owner_record_ref,
            "source_wording": entry.source_wording,
            "recorded_date": entry.recorded_date,
            "session_reference": entry.session_reference,
            "authorizing_reference": entry.authorizing_reference,
            "owner_reported_status": latest.status,
            "status_observed_as_of": latest.observed_as_of,
            "owner_reported_window_end": entry.owner_reported_window_end,
            "state": entry.state,
            "replacement_pointer_ref": entry.replacement_pointer_ref,
            "supersedes_pointer_ref": entry.supersedes_pointer_ref,
            "status_observations": [
                {
                    "status": observed.status,
                    "observed_as_of": observed.observed_as_of,
                    "note": observed.note,
                    "replacement_pointer_ref": observed.replacement_pointer_ref,
                }
                for observed in entry.status_observations
            ],
            "replaced_pointer": replaced,
            "requires_owner_read": True,
        }

    @tool
    def index_owner_record(
        self,
        household_id: str,
        tag_ref: str,
        owner_system: Literal["AdvisorLimits", "AdvisorDigest", "AdvisorSessions"],
        owner_record_ref: str,
        source_wording: str,
        recorded_date: DateStr,
        owner_reported_status: Literal["active", "exception", "revoked", "superseded"],
        status_observed_as_of: DateStr,
        authorizing_reference: str,
        session_reference: Optional[str] = None,
        owner_reported_window_end: Optional[DateStr] = None,
        replaces_pointer_ref: Optional[str] = None,
    ) -> dict:
        """Make a record owned by another desk reachable by tag, or atomically replace a superseded pointer.

        Indexes the 2026-07-21 durable sector amendment from AdvisorLimits, session decisions and trim
        commitments from AdvisorSessions, and accepted summary wording from AdvisorDigest. Authorising
        evidence is never inferred, so a refused summary draft leaves no pointer. Supplying
        `replaces_pointer_ref` makes the swap atomic: the replacement becomes current and the old pointer
        moves to history with a superseded observation and both chain links set. No limit value, unit,
        holding, verdict or capacity count is accepted or produced.

        Args:
            household_id: Indexed peer household handle, `hh.okonkwo`.
            tag_ref: Existing tag handle the record answers for, from list_tag_catalog.
            owner_system: Owning desk: `AdvisorLimits`, `AdvisorDigest` or `AdvisorSessions`.
            owner_record_ref: The owner's own handle verbatim: an AdvisorLimits entry_id, an AdvisorDigest
                revision_id or an AdvisorSessions session handle.
            source_wording: Original wording as recorded by the owner (session decision, client phrasing or
                indexed summary sentence); free text, and no numeric value field exists on the entry.
            recorded_date: ISO `YYYY-MM-DD` the owner recorded it, e.g. `2026-07-21`; not later than the
                current local date.
            owner_reported_status: `active`, `exception`, `revoked` or `superseded` as the owner reports it.
            status_observed_as_of: ISO `YYYY-MM-DD` this desk was told that status; must not precede
                `recorded_date`.
            authorizing_reference: Accepted revision id, session reference or decision reference behind the
                record; required and never inferred.
            session_reference: Optional opaque session handle naming the meeting where it was agreed.
            owner_reported_window_end: Optional inclusive ISO date an exception ends, e.g. `2026-09-30`;
                only on `exception` entries and never extended from this desk.
            replaces_pointer_ref: pointer_ref of the current entry this record replaces; the old entry moves
                to history in the same operation.

        Returns:
            dict with `created`, the stored pointer (`pointer_ref`, `owner_record_ref`, `source_wording`,
            `recorded_date`, `session_reference`, observed status and date, `state`, both chain links,
            `status_observations`, `requires_owner_read`) and `replaced_pointer` describing the retired
            pointer, or null. An identical repeat returns the existing pointer with `created` false.
        """
        try:
            household = self.require_household(household_id)
            tag = self.require_tag(household.household_id, tag_ref)
            if not isinstance(owner_system, str) or owner_system not in _OWNER_SYSTEMS:
                refuse("invalid_owner_system", f"owner_system must be one of {', '.join(_OWNER_SYSTEMS)}", "owner_system")
            if not isinstance(owner_record_ref, str) or not owner_record_ref.strip():
                refuse("missing_owner_record_ref", "owner_record_ref must be the owner's own handle", "owner_record_ref")
            if not isinstance(source_wording, str) or not source_wording.strip():
                refuse("missing_source_wording", "source_wording must repeat the wording the owner recorded", "source_wording")
            status = self.require_status(owner_reported_status, "owner_reported_status")
            if not isinstance(authorizing_reference, str) or not authorizing_reference.strip():
                refuse(
                    "missing_authorizing_evidence",
                    "authorizing_reference must name the accepted revision, session or decision behind this record",
                    "authorizing_reference",
                )
            recorded = parse_iso_date(recorded_date, "recorded_date")
            if recorded > self.today():
                refuse("future_recorded_date", f"recorded_date {recorded.isoformat()} is later than the current local date", "recorded_date")
            observed = parse_iso_date(status_observed_as_of, "status_observed_as_of")
            if observed < recorded:
                refuse(
                    "observation_precedes_recorded_date",
                    f"status_observed_as_of {observed.isoformat()} precedes recorded_date {recorded.isoformat()}",
                    "status_observed_as_of",
                )
            session_ref = None
            if session_reference is not None:
                if not isinstance(session_reference, str) or not session_reference.strip():
                    refuse("invalid_argument", "session_reference must be a session handle or null", "session_reference")
                session_ref = session_reference
            window_end = None
            if owner_reported_window_end is not None:
                parsed_end = parse_iso_date(owner_reported_window_end, "owner_reported_window_end")
                if parsed_end < recorded:
                    refuse(
                        "invalid_window",
                        f"owner_reported_window_end {parsed_end.isoformat()} precedes recorded_date {recorded.isoformat()}",
                        "owner_reported_window_end",
                    )
                if status != "exception":
                    refuse("invalid_window", "owner_reported_window_end is only set on exception entries", "owner_reported_window_end")
                window_end = parsed_end.isoformat()
            replaces = None
            if replaces_pointer_ref is not None:
                if not isinstance(replaces_pointer_ref, str) or not replaces_pointer_ref.strip():
                    refuse("invalid_replacement_pointer", "replaces_pointer_ref must be a pointer handle or null", "replaces_pointer_ref")
                target = self.config.pointers.get(replaces_pointer_ref)
                if target is None or target.household_id != household.household_id or target.tag_ref != tag.tag_ref:
                    refuse(
                        "invalid_replacement_pointer",
                        f"pointer {replaces_pointer_ref} is not a current entry of {tag.tag_ref} in household {household.household_id}",
                        "replaces_pointer_ref",
                    )
                if target.state != "current":
                    refuse(
                        "invalid_replacement_pointer",
                        f"pointer {replaces_pointer_ref} is already in history and cannot be replaced again",
                        "replaces_pointer_ref",
                    )
                if recorded.isoformat() < target.recorded_date:
                    refuse(
                        "invalid_replacement_pointer",
                        f"replaces_pointer_ref {replaces_pointer_ref} was recorded on {target.recorded_date}, later than this record's recorded_date {recorded.isoformat()}; a replacement must not be older than the record it supersedes",
                        "replaces_pointer_ref",
                    )
                replaces = target
            recorded_text = recorded.isoformat()
            observed_text = observed.isoformat()
            identity = [
                entry
                for entry in sorted(self.config.pointers.values(), key=lambda item: item.pointer_ref)
                if entry.household_id == household.household_id
                and entry.tag_ref == tag.tag_ref
                and entry.owner_system == owner_system
                and entry.owner_record_ref == owner_record_ref
                and entry.recorded_date == recorded_text
            ]

            def payload_matches(entry: TagIndexEntry) -> bool:
                latest = entry.status_observations[-1]
                return (
                    entry.source_wording == source_wording
                    and entry.session_reference == session_ref
                    and entry.authorizing_reference == authorizing_reference
                    and entry.owner_reported_window_end == window_end
                    and latest.status == status
                    and latest.observed_as_of == observed_text
                )

            existing = identity[0] if identity else None
            if existing is not None and payload_matches(existing):
                if replaces is None or replaces.pointer_ref == existing.pointer_ref:
                    return self.pointer_result(existing, False, None)
            if existing is not None and (replaces is None or replaces.pointer_ref != existing.pointer_ref):
                refuse(
                    "immutable_pointer_conflict",
                    f"a pointer already exists for {owner_system} {owner_record_ref} on {recorded_text} with a different payload; supply replaces_pointer_ref to supersede it",
                    "owner_record_ref",
                )
            cfg = self.config.model_copy(deep=True)
            new_ref = self.next_pointer_ref(cfg, household.household_id, owner_record_ref)
            replaced_row = None
            if replaces is not None:
                retired = cfg.pointers[replaces.pointer_ref]
                retired.state = "history"
                retired.status_observations.append(
                    observation("superseded", observed_text, f"replaced by {new_ref}", new_ref)
                )
                retired.replacement_pointer_ref = new_ref
                replaced_row = {
                    "pointer_ref": retired.pointer_ref,
                    "state": retired.state,
                    "owner_reported_status": "superseded",
                    "status_observed_as_of": observed_text,
                }
            cfg.pointers[new_ref] = TagIndexEntry(
                pointer_ref=new_ref,
                household_id=household.household_id,
                tag_ref=tag.tag_ref,
                owner_system=owner_system,
                owner_record_ref=owner_record_ref,
                source_wording=source_wording,
                recorded_date=recorded_text,
                session_reference=session_ref,
                authorizing_reference=authorizing_reference,
                owner_reported_window_end=window_end,
                state="current" if status in ("active", "exception") else "history",
                status_observations=[observation(status, observed_text)],
                supersedes_pointer_ref=replaces.pointer_ref if replaces else None,
            )
            self.commit(cfg)
            return self.pointer_result(cfg.pointers[new_ref], True, replaced_row)
        except ToolRefusal as error:
            return refusal_body(error)

    @tool
    def record_owner_status(
        self,
        pointer_ref: str,
        owner_reported_status: Literal["active", "exception", "revoked", "superseded"],
        status_observed_as_of: DateStr,
        authorizing_reference: str,
        note: Optional[str] = None,
        replacement_pointer_ref: Optional[str] = None,
        clear_replacement_link: bool = False,
    ) -> dict:
        """Append the owning desk's newly reported status to one pointer, keeping the original wording.

        This is how a revocation or a supersession reaches the index: wording and earlier observations
        stay intact, the newest observation drives as-of reads, and revoked or superseded material stops
        surfacing as active. A revoked or superseded pointer that already names a replacement is never
        revived: index a fresh owner record instead. An exception window end is never set or extended here.

        Args:
            pointer_ref: Pointer whose owner reported a change, e.g. `ptr.okonkwo.limits.excl.northvale`.
            owner_reported_status: `active`, `exception`, `revoked` or `superseded` as the owner reports it.
            status_observed_as_of: ISO `YYYY-MM-DD` the owner reported it, e.g. `2026-07-08`; not in the
                future, not before the entry's `recorded_date` and not before the latest observation held.
            authorizing_reference: Recorded session or decision reference that justifies the change.
            note: Optional short note kept with the observation.
            replacement_pointer_ref: Optional pointer that now governs instead; it must be a current entry
                of the same tag recorded on or after this pointer's `recorded_date`, and the link may not
                close a replacement cycle. Both chain links are then set.
            clear_replacement_link: Set true to drop a stale `replacement_pointer_ref` and its counterpart
                backlink, keeping every observation; supply no `replacement_pointer_ref` with it.

        Returns:
            dict with `pointer_ref`, `tag_ref`, `account_scope`, `owner_system`, `owner_record_ref`,
            `source_wording`, `recorded_date`, `session_reference`, `state`, the current
            `owner_reported_status` with `status_observed_as_of`, both chain links, the full
            `status_observations` trail and `requires_owner_read`. An exact repeat writes nothing.
        """
        try:
            entry = self.require_pointer(pointer_ref)
            status = self.require_status(owner_reported_status, "owner_reported_status")
            observed = parse_iso_date(status_observed_as_of, "status_observed_as_of")
            observed_text = observed.isoformat()
            if observed > self.today():
                refuse("future_observation_date", f"status_observed_as_of {observed_text} is later than the current local date", "status_observed_as_of")
            if observed_text < entry.recorded_date:
                refuse(
                    "observation_precedes_recorded_date",
                    f"status_observed_as_of {observed_text} precedes the entry's recorded_date {entry.recorded_date}",
                    "status_observed_as_of",
                )
            latest = entry.status_observations[-1]
            if observed_text < latest.observed_as_of:
                refuse(
                    "observation_precedes_prior_observation",
                    f"status_observed_as_of {observed_text} is earlier than the latest observation held for this pointer ({latest.observed_as_of})",
                    "status_observed_as_of",
                )
            if not isinstance(authorizing_reference, str) or not authorizing_reference.strip():
                refuse(
                    "missing_authorizing_evidence",
                    "authorizing_reference must name the recorded session or decision that justifies the change",
                    "authorizing_reference",
                )
            kept_note = None
            if note is not None:
                if not isinstance(note, str):
                    refuse("invalid_argument", "note must be a short string or null", "note")
                kept_note = note.strip() or None
            clear_link = clear_replacement_link
            if not isinstance(clear_link, bool):
                refuse("invalid_argument", "clear_replacement_link must be a JSON boolean", "clear_replacement_link")
            if clear_link and replacement_pointer_ref is not None:
                refuse(
                    "conflicting_arguments",
                    "supply either replacement_pointer_ref or clear_replacement_link true, not both",
                    "replacement_pointer_ref",
                )
            replacement = None
            if clear_link:
                if entry.replacement_pointer_ref is None:
                    refuse(
                        "no_replacement_link_to_clear",
                        f"pointer {entry.pointer_ref} names no replacement_pointer_ref to clear",
                        "clear_replacement_link",
                    )
            elif replacement_pointer_ref is not None:
                if not isinstance(replacement_pointer_ref, str) or not replacement_pointer_ref.strip():
                    refuse("invalid_replacement_pointer", "replacement_pointer_ref must be a pointer handle or null", "replacement_pointer_ref")
                target = self.config.pointers.get(replacement_pointer_ref)
                if target is None or target.household_id != entry.household_id or target.tag_ref != entry.tag_ref:
                    refuse(
                        "invalid_replacement_pointer",
                        f"pointer {replacement_pointer_ref} is not an entry of {entry.tag_ref} in household {entry.household_id}",
                        "replacement_pointer_ref",
                    )
                if target.pointer_ref == entry.pointer_ref:
                    refuse("invalid_replacement_pointer", "a pointer cannot replace itself", "replacement_pointer_ref")
                if target.state != "current":
                    refuse(
                        "invalid_replacement_pointer",
                        f"pointer {replacement_pointer_ref} sits in state {target.state} and cannot govern as a replacement; name a current entry of {entry.tag_ref}",
                        "replacement_pointer_ref",
                    )
                if target.recorded_date < entry.recorded_date:
                    refuse(
                        "invalid_replacement_pointer",
                        f"pointer {replacement_pointer_ref} was recorded on {target.recorded_date}, earlier than this pointer's recorded_date {entry.recorded_date}; a replacement must not be older than the record it supersedes",
                        "replacement_pointer_ref",
                    )
                if target.supersedes_pointer_ref not in (None, entry.pointer_ref):
                    refuse(
                        "invalid_replacement_pointer",
                        f"pointer {replacement_pointer_ref} already supersedes {target.supersedes_pointer_ref}",
                        "replacement_pointer_ref",
                    )
                if self.replacement_chain_reaches(target.pointer_ref, entry.pointer_ref):
                    refuse(
                        "replacement_cycle",
                        f"linking {entry.pointer_ref} to {replacement_pointer_ref} would close a replacement cycle",
                        "replacement_pointer_ref",
                    )
                replacement = target.pointer_ref
            target_state = "current" if status in ("active", "exception") else "history"
            if replacement is not None and target_state == "current":
                refuse(
                    "invalid_replacement_pointer",
                    f"a replacement is only named when {entry.pointer_ref} is reported revoked or superseded, never when it is {status}",
                    "owner_reported_status",
                )
            if target_state == "current" and latest.status in ("revoked", "superseded") and entry.replacement_pointer_ref is not None:
                refuse(
                    "cannot_revive_replaced_pointer",
                    f"pointer {entry.pointer_ref} was reported {latest.status} on {latest.observed_as_of} and is linked to replacement {entry.replacement_pointer_ref}; index a fresh owner record instead of reviving it",
                    "owner_reported_status",
                )
            if (
                latest.status == status
                and latest.observed_as_of == observed_text
                and (latest.note or None) == kept_note
                and (latest.replacement_pointer_ref or None) == replacement
                and entry.state == target_state
                and (entry.replacement_pointer_ref or None) == replacement
                and not clear_link
            ):
                return self.pointer_result(entry, False, None)
            cfg = self.config.model_copy(deep=True)
            updated = cfg.pointers[entry.pointer_ref]
            previous_link = updated.replacement_pointer_ref
            updated.status_observations.append(observation(status, observed_text, kept_note, replacement))
            updated.state = target_state
            if clear_link:
                updated.replacement_pointer_ref = None
            elif replacement is not None:
                updated.replacement_pointer_ref = replacement
                cfg.pointers[replacement].supersedes_pointer_ref = entry.pointer_ref
            if previous_link is not None and previous_link != updated.replacement_pointer_ref:
                prior = cfg.pointers.get(previous_link)
                if prior is not None and prior.supersedes_pointer_ref == entry.pointer_ref:
                    prior.supersedes_pointer_ref = None
            self.commit(cfg)
            return self.pointer_result(cfg.pointers[entry.pointer_ref], False, None)
        except ToolRefusal as error:
            return refusal_body(error)

    @tool
    def retire_superseded_wording(
        self,
        household_id: str,
        accepted_revision_ref: str,
        accepted_at: DateTimeStr,
        retired_pointer_refs: List[str],
    ) -> dict:
        """Move AdvisorDigest pointers whose wording an accepted revision dropped into history.

        Retirement is legal only against an accepted revision, never a refused draft, and only for
        AdvisorDigest pointers of this household that are still current. The call is atomic: either
        every named pointer moves to history or nothing changes, and every other pointer is reported
        untouched so unaffected state can be checked without re-deriving it.

        Args:
            household_id: Indexed peer household handle, `hh.okonkwo`.
            accepted_revision_ref: AdvisorDigest revision_id that was accepted, e.g. `rev.okonkwo.q3.r3`.
            accepted_at: Offset-aware instant the digest steward accepted it, e.g.
                `2026-07-21T17:40:00-07:00`; its America/Los_Angeles date is the supersession date.
            retired_pointer_refs: pointer_ref strings whose wording is absent from the accepted revision;
                at least one, all this household's AdvisorDigest pointers still current.

        Returns:
            dict with `accepted_revision_ref`, `accepted_at`, `retired_count`, `retired` rows (wording
            retained, new state, superseded observation date), `untouched_count` and the sorted
            `untouched_pointer_refs` that no longer changed.
        """
        try:
            household = self.require_household(household_id)
            if not isinstance(accepted_revision_ref, str) or not accepted_revision_ref.strip():
                refuse(
                    "missing_authorizing_evidence",
                    "accepted_revision_ref must name the revision AdvisorDigest accepted; retirement is never run against a draft",
                    "accepted_revision_ref",
                )
            accepted_instant = parse_instant(accepted_at, "accepted_at")
            if accepted_instant > datetime.fromisoformat(self.config.current_time):
                refuse("future_acceptance_date", f"accepted_at {accepted_at} is later than the current time", "accepted_at")
            supersession_date = local_date_of(accepted_instant).isoformat()
            if not isinstance(retired_pointer_refs, list) or not retired_pointer_refs:
                refuse(
                    "empty_retirement_list",
                    "retired_pointer_refs must name at least one AdvisorDigest pointer; nothing is retired by omission",
                    "retired_pointer_refs",
                )
            refs: List[str] = []
            for value in retired_pointer_refs:
                if not isinstance(value, str) or not value.strip():
                    refuse("invalid_argument", "retired_pointer_refs must contain pointer handles", "retired_pointer_refs")
                if value not in refs:
                    refs.append(value)
            for ref in refs:
                entry = self.config.pointers.get(ref)
                if entry is None:
                    refuse("unknown_pointer", f"pointer {ref} is not held by this desk", "retired_pointer_refs")
                if entry.household_id != household.household_id:
                    refuse(
                        "pointer_household_mismatch",
                        f"pointer {ref} belongs to household {entry.household_id}, not {household.household_id}",
                        "retired_pointer_refs",
                    )
                if entry.owner_system != "AdvisorDigest":
                    refuse(
                        "retire_target_not_digest",
                        f"pointer {ref} is owned by {entry.owner_system} and cannot be retired as digest wording; re-status it with its owner's evidence instead",
                        "retired_pointer_refs",
                    )
                if entry.state != "current":
                    refuse(
                        "pointer_already_retired",
                        f"pointer {ref} is already in history (latest status {entry.status_observations[-1].status})",
                        "retired_pointer_refs",
                    )
                if supersession_date < entry.recorded_date:
                    refuse(
                        "acceptance_precedes_recorded_wording",
                        f"accepted_at local date {supersession_date} precedes pointer {ref} recorded_date {entry.recorded_date}",
                        "accepted_at",
                    )
            cfg = self.config.model_copy(deep=True)
            retired_rows = []
            for ref in refs:
                target = cfg.pointers[ref]
                target.state = "history"
                target.status_observations.append(
                    observation(
                        "superseded",
                        supersession_date,
                        f"superseded by accepted revision {accepted_revision_ref}",
                        None,
                    )
                )
                retired_rows.append(
                    {
                        "pointer_ref": target.pointer_ref,
                        "tag_ref": target.tag_ref,
                        "owner_system": target.owner_system,
                        "owner_record_ref": target.owner_record_ref,
                        "source_wording_retained": target.source_wording,
                        "state": target.state,
                        "owner_reported_status": "superseded",
                        "status_observed_as_of": supersession_date,
                        "replacement_pointer_ref": target.replacement_pointer_ref,
                    }
                )
            self.commit(cfg)
            untouched = sorted(
                ref
                for ref, entry in self.config.pointers.items()
                if entry.household_id == household.household_id and ref not in refs
            )
            return {
                "household_id": household.household_id,
                "accepted_revision_ref": accepted_revision_ref,
                "accepted_at": accepted_at,
                "retired_count": len(retired_rows),
                "retired": retired_rows,
                "untouched_count": len(untouched),
                "untouched_pointer_refs": untouched,
            }
        except ToolRefusal as error:
            return refusal_body(error)


DATABASE_SCHEMA = [
    Household,
    CanonicalTag,
    SynonymTerm,
    StatusObservation,
    TagIndexEntry,
    AdvisorTagsConfig,
]

TOOL_CLASS = AdvisorTags
