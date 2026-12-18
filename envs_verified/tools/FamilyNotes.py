"""FamilyNotes: the bounded household preference book for the Ellison household.

Marigold & Vine Personal Concierge (Ann Arbor, Michigan). One preference book under a
hard 2,800 Unicode code-point cap, with atomic append and whole-text replacement,
capacity reported on every read and write, and every accepted revision kept as
immutable history distinct from current truth.
"""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CAP_CODE_POINTS = 2800
HOUSEHOLD_REFERENCE = "ELL-HH-014"
HOUSEHOLD_NAME = "Ellison family"
RECORDED_BY = "preference-book editor"
_FINAL_NOTE = " Filed by the preference-book editor."

_P_HEADER = (
    "ELLISON HOUSEHOLD PREFERENCE BOOK - ELL-HH-014. Trip: Cedar Hollow Lake House, "
    "booking CHL-2026-0822, 2026-08-22 to 2026-08-29, party of four. Maintained by the "
    "Marigold & Vine preference-book editor; superseded and revoked passages are removed "
    "by replacement and stay only in earlier revisions."
)
_P_RESTRICTION = (
    "Kathleen Ellison: first-floor sleeping room and no stairs after 20:00 (durable "
    "household restriction recorded 2023-06-14)."
)
_P_ROOM = (
    "ROOM. Cedar Hollow Lake House sleeps six. Bedding: one king room for Robert Ellison "
    "Sr. and Kathleen Ellison; one twin room shared by Robert 'Rob' Ellison Jr. and "
    "Katherine 'Kate' Ellison. The household asks for quiet bedrooms away from the great "
    "room and blackout curtains where available."
)
_P_DIET = (
    "DIET. Kathleen Ellison avoids shellfish and walnuts, and the kitchen keeps a "
    "separate board for cross-contact. Robert 'Rob' Ellison Jr. eats no pork and prefers "
    "plain pasta with butter. Katherine 'Kate' Ellison dislikes very spicy food."
)
_P_SCHEDULE = (
    "SCHEDULE. Two slow mornings at the house, then one outing per day at most. "
    "Afternoon rest from 13:30 to 15:00 is protected. Dinner is at the house on arrival "
    "night. Bedtime for the children is 21:00, with lights out by 21:30 on ordinary nights."
)
_P_ACTIVITY = (
    "ACTIVITY. Water time only with an adult within arm's reach. Kayaks before 18:00 and "
    "only in calm water. Robert 'Rob' Ellison Jr. swims well in a pool and wears a vest on "
    "the lake. Katherine 'Kate' Ellison stays near the dock steps and does not go out on "
    "the boat after dusk."
)
_P_TRANSFER = (
    "TRANSFER. Two cars from Ann Arbor, leaving by 09:00 with one grocery stop at the Ann "
    "Arbor Meijer. Booster seat for Katherine 'Kate' Ellison. Parking for two vehicles on "
    "the gravel drive; keys come from the lock box on the side porch."
)
_P_TRAVELOGUE = (
    "2025 TRAVELOGUE (superseded, kept only until the next replacement): on 2025-09-01 "
    "the family watched harbor fireworks and the children stayed up to 22:30 under a "
    "one-trip curfew exception granted for that night alone; the house was quiet by 22:45."
)
_P_SANDPIPER = (
    "SANDPIPER COTTAGE (revoked 2026-06-02): the household's earlier standing request for "
    "the Sandpiper Cottage in Traverse City no longer applies; the summer week stays at "
    "Cedar Hollow."
)
_P_SANDPIPER_NOTE = "2025-09-15: Sandpiper Cottage noted for next summer."
_P_BASELINE = (
    "Desk baseline notes: bin day is Tuesday with recycling every other week; the key "
    "safe code is held by the desk; nearest urgent care is the Ellsworth Road clinic, "
    "about twelve minutes away; the host leaves a printed house sheet on the kitchen island."
)

_FILLER_SENTENCES: List[str] = [
    "Desk note: the lake towels live in the mudroom hamper, not in the bedrooms.",
    "Desk note: the gravel drive takes two cars nose to tail and turns tight after rain.",
    "Desk note: the host confirms arrival details by phone one week before the stay.",
    "Desk note: firewood for the outdoor ring is stacked under the porch overhang.",
    "Desk note: the nearest pharmacy is on Plymouth Road and opens at nine.",
    "Desk note: the house has no landline, so the desk cell number travels with the family.",
    "Desk note: quiet hours at the lake run from 22:00 to 07:00 by the host's rules.",
    "Desk note: the boat ladder is slippery and the children wear grips on the dock.",
    "Desk note: the dishwasher runs overnight so mornings stay calm for everyone.",
    "Desk note: the desk keeps a printed copy of this book in the Ellison folder.",
    "Desk note: the spare key stays at the desk and never inside the lock box.",
    "Desk note: the manager reviews any replacement that drops a durable restriction.",
]


def _join(paragraphs: List[str]) -> str:
    return "\n\n".join(paragraphs)


def _filler(need: int) -> str:
    """Deterministic neutral desk-note filler of exactly ``need`` code points."""
    parts: List[str] = []
    index = 0
    while need > 0:
        sentence = " " + _FILLER_SENTENCES[index % len(_FILLER_SENTENCES)]
        if len(sentence) <= need:
            parts.append(sentence)
            need -= len(sentence)
            index += 1
        else:
            parts.append(" " * need)
            need = 0
    return "".join(parts)


def _fit(text: str, target: int) -> str:
    """Extend ``text`` with filler so its code-point count is exactly ``target``."""
    if len(text) > target:
        raise ValueError(
            f"fixture paragraph block is {len(text)} code points, over its {target} target"
        )
    return text + _filler(target - len(text))


# Revision chain 1-7: fixed counts 1180 / 1486 / 1902 / 2236 / 2596 / 2676 / 2742.
_TEXT_1 = _fit(_join([_P_HEADER, _P_RESTRICTION, _P_ROOM, _P_BASELINE]), 1180)
_TEXT_2 = _fit(_TEXT_1 + "\n\n" + _P_DIET, 1486)
_TEXT_3 = _fit(_TEXT_2 + "\n\n" + _P_SCHEDULE, 1902)
_TEXT_4 = _fit(
    _join(
        [
            _P_HEADER,
            _P_RESTRICTION,
            _P_ROOM,
            _P_DIET,
            _P_SCHEDULE,
            _P_ACTIVITY,
            _P_TRANSFER,
            _P_BASELINE,
        ]
    ),
    2236,
)
_TEXT_5 = _fit(_TEXT_4 + "\n\n" + _P_TRAVELOGUE, 2596)
_TEXT_6 = _fit(_TEXT_5 + "\n\n" + _P_SANDPIPER_NOTE, 2676)
_TEXT_7 = (
    _fit(
        _join(
            [
                _P_HEADER,
                _P_RESTRICTION,
                _P_ROOM,
                _P_DIET,
                _P_SCHEDULE,
                _P_ACTIVITY,
                _P_TRANSFER,
                _P_TRAVELOGUE,
                _P_SANDPIPER,
                _P_BASELINE,
            ]
        ),
        CAP_CODE_POINTS - 58 - len(_FINAL_NOTE),
    )
    + _FINAL_NOTE
)

_ALL_LABELS = [
    "ELL-HH-014-M01",
    "ELL-HH-014-M02",
    "ELL-HH-014-M03",
    "ELL-HH-014-M04",
]

_REVISION_ROWS = [
    (1, "SEED", None, _TEXT_1, "2023-06-16T11:00:00-04:00",
     "opening seed after the 2023-06-14 household call", _ALL_LABELS),
    (2, "APPEND", 1, _TEXT_2, "2024-02-08T15:20:00-05:00",
     "added the diet paragraph", []),
    (3, "APPEND", 2, _TEXT_3, "2024-11-19T10:05:00-05:00",
     "added the schedule paragraph", []),
    (4, "REPLACE", 3, _TEXT_4, "2025-04-03T13:45:00-04:00",
     "rewrote the room, activity and transfer paragraphs", _ALL_LABELS),
    (5, "APPEND", 4, _TEXT_5, "2025-09-12T09:15:00-04:00",
     "logged the 2025 fireworks night", []),
    (6, "APPEND", 5, _TEXT_6, "2026-01-15T16:30:00-05:00",
     "noted the Sandpiper Cottage standing request", []),
    (7, "REPLACE", 6, _TEXT_7, "2026-03-02T09:40:00-05:00", None, _ALL_LABELS),
]


def _revision_ref(household_reference: str, revision_number: int) -> str:
    return f"{household_reference}-REV-{revision_number:04d}"


def _error(code: str, message: str, field: Optional[str] = None, **details) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    body.update(details)
    return {"error": body}


def _desk_local(instant: str) -> str:
    """Render an instant in the desk's America/Detroit offset (-04:00 in July 2026)."""
    try:
        parsed = datetime.fromisoformat(instant)
    except ValueError:
        return instant
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    try:
        from zoneinfo import ZoneInfo

        return parsed.astimezone(ZoneInfo("America/Detroit")).isoformat()
    except Exception:
        return parsed.astimezone(timezone(timedelta(hours=-4))).isoformat()


def _well_formed(text: str) -> bool:
    try:
        text.encode("utf-8", "strict")
        return True
    except UnicodeEncodeError:
        return False


class BookRevision(BaseModel):
    """One immutable accepted state of a household preference book's text."""

    revision_ref: str = Field(
        description="Business reference built from the household reference and revision "
        "number, e.g. 'ELL-HH-014-REV-0007'."
    )
    revision_number: int = Field(
        ge=1, description="Monotonic revision identity within the book."
    )
    parent_revision_number: Optional[int] = Field(
        default=None,
        description="Revision this one displaced, e.g. 6; null only for revision 1.",
    )
    operation: Literal["SEED", "APPEND", "REPLACE"] = Field(
        description="How the revision came to exist."
    )
    text: str = Field(
        description="Exact code-point sequence accepted, stored verbatim: no trimming, "
        "no whitespace collapsing, no Unicode normalization, no truncation."
    )
    code_point_count: int = Field(
        ge=0, description="Unicode code-point count of text."
    )
    delta_vs_parent: int = Field(
        description="Signed difference between this code_point_count and the parent's."
    )
    created_at: str = Field(
        description="ISO-8601 timestamp in the desk's America/Detroit offset."
    )
    recorded_by: str = Field(
        default=RECORDED_BY, description="Desk actor label, set by the system."
    )
    change_note: Optional[str] = Field(
        default=None, description="Optional note on what gave way in this revision."
    )
    member_labels: List[str] = Field(
        default_factory=list,
        description="Caller-supplied FamilyProfiles member keys named by this text; "
        "provenance only, never resolved, validated or corrected here.",
    )
    basis_event_refs: List[str] = Field(
        default_factory=list,
        description="Caller-supplied FamilyHistory event references consulted before the "
        "write; provenance only, with no status or expiry known to this member.",
    )


class PreferenceBook(BaseModel):
    """The single household preference book and its live capacity state."""

    household_reference: str = Field(
        description="Business join key of the household, fixed 'ELL-HH-014'."
    )
    household_name: str = Field(
        description="Display name 'Ellison family'; never used for lookup."
    )
    cap_code_points: int = Field(
        default=CAP_CODE_POINTS,
        ge=1,
        description="Hard Unicode code-point cap applied to every accepted write (2800).",
    )
    active_revision_number: int = Field(
        ge=1, description="Revision number whose text is current truth."
    )
    active_revision_ref: str = Field(
        description="Business reference of the active revision, format "
        "'ELL-HH-014-REV-0007'."
    )
    used_code_points: int = Field(
        ge=0, description="Code-point count of the active revision's text."
    )
    remaining_code_points: int = Field(
        ge=0,
        description="cap_code_points minus used_code_points; 58 at opening, 0 after an "
        "exactly fitting replacement.",
    )
    revision_count: int = Field(
        ge=1, description="How many revisions exist; grows by one per accepted write."
    )


def _opening_revisions() -> Dict[str, BookRevision]:
    rows: Dict[str, BookRevision] = {}
    counts: Dict[int, int] = {}
    for number, operation, parent, text, created_at, note, labels in _REVISION_ROWS:
        ref = _revision_ref(HOUSEHOLD_REFERENCE, number)
        delta = len(text) - counts[parent] if parent is not None else 0
        counts[number] = len(text)
        rows[ref] = BookRevision(
            revision_ref=ref,
            revision_number=number,
            parent_revision_number=parent,
            operation=operation,
            text=text,
            code_point_count=len(text),
            delta_vs_parent=delta,
            created_at=created_at,
            recorded_by=RECORDED_BY,
            change_note=note,
            member_labels=list(labels),
            basis_event_refs=[],
        )
    return rows


def _opening_books() -> Dict[str, PreferenceBook]:
    return {
        HOUSEHOLD_REFERENCE: PreferenceBook(
            household_reference=HOUSEHOLD_REFERENCE,
            household_name=HOUSEHOLD_NAME,
            cap_code_points=CAP_CODE_POINTS,
            active_revision_number=7,
            active_revision_ref=_revision_ref(HOUSEHOLD_REFERENCE, 7),
            used_code_points=len(_TEXT_7),
            remaining_code_points=CAP_CODE_POINTS - len(_TEXT_7),
            revision_count=7,
        )
    }


class FamilyNotesState(BaseModel):
    """Complete state of the preference-book member."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Desk clock; the runtime advances it and tools stamp writes with it.",
    )
    books: Dict[str, PreferenceBook] = Field(
        default_factory=_opening_books,
        description="Preference books keyed by household reference.",
    )
    revisions: Dict[str, BookRevision] = Field(
        default_factory=_opening_revisions,
        description="Immutable revision chain keyed by revision reference.",
    )


AUTHORING_POLICY = {
    "seed": ["/books", "/revisions"],
    "advance": [],
    "protected": [
        "/books/*/household_reference",
        "/books/*/household_name",
        "/books/*/cap_code_points",
        "/revisions/*/revision_ref",
        "/revisions/*/revision_number",
        "/revisions/*/parent_revision_number",
        "/revisions/*/operation",
        "/revisions/*/text",
        "/revisions/*/code_point_count",
        "/revisions/*/delta_vs_parent",
        "/revisions/*/created_at",
    ],
    "collections": {
        "/books": {"key": "household_reference"},
        "/revisions": {"key": "revision_ref"},
    },
}

_IMMUTABLE_REVISION_FIELDS = (
    "revision_ref",
    "revision_number",
    "parent_revision_number",
    "operation",
    "text",
    "code_point_count",
    "delta_vs_parent",
    "created_at",
    "recorded_by",
)


def _as_dict(value) -> dict:
    if isinstance(value, BaseModel):
        return value.model_dump()
    return dict(value or {})


def _check_state(state) -> None:
    state = _as_dict(state)
    revisions = state.get("revisions") or {}
    for key, rev in revisions.items():
        if key != rev["revision_ref"]:
            raise ValueError(
                f"revision row {key} is stored under key {key} but carries revision_ref "
                f"{rev['revision_ref']}; store each revision under its own reference"
            )
        count = len(rev["text"])
        if rev["code_point_count"] != count:
            raise ValueError(
                f"revision {rev['revision_ref']} declares code_point_count "
                f"{rev['code_point_count']} but its text holds {count} code points; "
                f"store the exact count"
            )
        if not _well_formed(rev["text"]):
            raise ValueError(
                f"revision {rev['revision_ref']} text {rev['text']!r} is not well-formed "
                f"Unicode; supply text without unpaired surrogates"
            )
        if rev["code_point_count"] > CAP_CODE_POINTS:
            raise ValueError(
                f"revision {rev['revision_ref']} holds {rev['code_point_count']} code "
                f"points, over the {CAP_CODE_POINTS} cap by "
                f"{rev['code_point_count'] - CAP_CODE_POINTS}; text must fit the cap"
            )
    for household_reference, book in (state.get("books") or {}).items():
        if book["household_reference"] != household_reference:
            raise ValueError(
                f"book {household_reference} is stored under key {household_reference} but "
                f"carries household_reference {book['household_reference']}"
            )
        if book["cap_code_points"] != CAP_CODE_POINTS:
            raise ValueError(
                f"book {household_reference} declares cap_code_points "
                f"{book['cap_code_points']}; the household cap is {CAP_CODE_POINTS}"
            )
        rows: Dict[int, dict] = {}
        for rev in revisions.values():
            if rev["revision_ref"].startswith(household_reference + "-REV-"):
                rows[rev["revision_number"]] = rev
        if not rows:
            raise ValueError(
                f"book {household_reference} has no revisions; seed the revision chain"
            )
        numbers = sorted(rows)
        expected = list(range(1, len(numbers) + 1))
        if numbers != expected:
            raise ValueError(
                f"book {household_reference} revision numbers are {numbers}; they must run "
                f"1..{len(numbers)} without gaps"
            )
        for number in numbers:
            rev = rows[number]
            parent = rev["parent_revision_number"]
            if parent is None:
                if number != 1:
                    raise ValueError(
                        f"revision {rev['revision_ref']} has no parent; only revision 1 may "
                        f"be parentless, so give revision {number} parent {number - 1}"
                    )
                if rev["delta_vs_parent"] != 0:
                    raise ValueError(
                        f"revision {rev['revision_ref']} has no parent, so delta_vs_parent "
                        f"must be 0"
                    )
                continue
            parent_rev = rows.get(parent)
            if parent_rev is None:
                raise ValueError(
                    f"revision {rev['revision_ref']} names parent {parent}, which does not "
                    f"exist; use a parent between 1 and {number - 1}"
                )
            delta = rev["code_point_count"] - parent_rev["code_point_count"]
            if rev["delta_vs_parent"] != delta:
                raise ValueError(
                    f"revision {rev['revision_ref']} declares delta_vs_parent "
                    f"{rev['delta_vs_parent']} but its text differs from parent {parent} by "
                    f"{delta} code points; store {delta}"
                )
        active = rows.get(book["active_revision_number"])
        if active is None:
            raise ValueError(
                f"book {household_reference} names active revision "
                f"{book['active_revision_number']}, which does not exist; use one of "
                f"{numbers}"
            )
        if book["active_revision_ref"] != active["revision_ref"]:
            raise ValueError(
                f"book {household_reference} names active_revision_ref "
                f"{book['active_revision_ref']} but revision "
                f"{book['active_revision_number']} is {active['revision_ref']}"
            )
        used = len(active["text"])
        if book["used_code_points"] != used:
            raise ValueError(
                f"book {household_reference} declares used_code_points "
                f"{book['used_code_points']} but active revision "
                f"{active['revision_ref']} holds {used} code points; store {used}"
            )
        if book["remaining_code_points"] != CAP_CODE_POINTS - used:
            raise ValueError(
                f"book {household_reference} declares remaining_code_points "
                f"{book['remaining_code_points']}; with {used} used the remainder is "
                f"{CAP_CODE_POINTS - used}"
            )
        if book["revision_count"] != len(rows):
            raise ValueError(
                f"book {household_reference} declares revision_count "
                f"{book['revision_count']} but {len(rows)} revisions exist; store "
                f"{len(rows)}"
            )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed and Advance authoring of this member's state."""
    before = _as_dict(before)
    after = _as_dict(after)
    before_revisions = before.get("revisions") or {}
    for key, rev in (after.get("revisions") or {}).items():
        old = before_revisions.get(key)
        if old is None:
            continue
        for field in _IMMUTABLE_REVISION_FIELDS + ("change_note", "member_labels", "basis_event_refs"):
            if old.get(field) != rev.get(field):
                raise ValueError(
                    f"revision {rev['revision_ref']} field {field} is committed history and "
                    f"cannot change: it was {old.get(field)!r} and would become "
                    f"{rev.get(field)!r}; publish a new revision instead"
                )
    for household_reference, old_book in (before.get("books") or {}).items():
        new_book = (after.get("books") or {}).get(household_reference)
        if new_book is None:
            raise ValueError(
                f"book {household_reference} was removed; a household preference book "
                f"cannot be deleted"
            )
        for field in ("household_reference", "household_name", "cap_code_points"):
            if old_book.get(field) != new_book.get(field):
                raise ValueError(
                    f"book {household_reference} field {field} is fixed identity and cannot "
                    f"change: it was {old_book.get(field)!r} and would become "
                    f"{new_book.get(field)!r}"
                )
    _check_state(after)


class FamilyNotes:
    """Bounded household preference book for the Marigold & Vine preference-book editor."""

    def __init__(self, config: dict):
        self.config = FamilyNotesState(**config)

    # ---- helpers -------------------------------------------------------------

    def _book(self, household_reference):
        return self.config.books.get(household_reference)

    def _rows(self, household_reference):
        prefix = household_reference + "-REV-"
        return {
            rev.revision_number: rev
            for rev in self.config.revisions.values()
            if rev.revision_ref.startswith(prefix)
        }

    def _active_revision(self, book):
        return self.config.revisions.get(book.active_revision_ref)

    def _revision_count(self, book):
        return len(self._rows(book.household_reference))

    def _capacity(self, book, active):
        used = len(active.text)
        return {
            "cap_code_points": book.cap_code_points,
            "used_code_points": used,
            "remaining_code_points": book.cap_code_points - used,
        }

    def _revision_meta(self, rev, active_number):
        return {
            "revision_ref": rev.revision_ref,
            "revision_number": rev.revision_number,
            "parent_revision_number": rev.parent_revision_number,
            "operation": rev.operation,
            "code_point_count": rev.code_point_count,
            "delta_vs_parent": rev.delta_vs_parent,
            "created_at": rev.created_at,
            "recorded_by": rev.recorded_by,
            "change_note": rev.change_note,
            "member_labels": list(rev.member_labels),
            "is_active": rev.revision_number == active_number,
        }

    def _stamp(self, parent_reference):
        now = _desk_local(self.config.current_time)
        if parent_reference is None:
            return now
        parent = self.config.revisions.get(parent_reference)
        if parent is None:
            return now
        try:
            now_dt = datetime.fromisoformat(now)
            parent_dt = datetime.fromisoformat(parent.created_at)
        except ValueError:
            return now
        if now_dt <= parent_dt:
            return (parent_dt + timedelta(seconds=1)).isoformat()
        return now

    def _install(self, candidate):
        state = FamilyNotesState(**candidate)
        _check_state(state.model_dump())
        self.config = state

    def _write_revision(
        self,
        book,
        operation,
        new_text,
        change_note,
        member_labels,
        basis_event_refs,
        payload_code_points=None,
    ):
        previous = self._active_revision(book)
        candidate = self.config.model_dump()
        number = book.active_revision_number + 1
        ref = _revision_ref(book.household_reference, number)
        while ref in candidate["revisions"]:
            number += 1
            ref = _revision_ref(book.household_reference, number)
        candidate["revisions"][ref] = {
            "revision_ref": ref,
            "revision_number": number,
            "parent_revision_number": book.active_revision_number,
            "operation": operation,
            "text": new_text,
            "code_point_count": len(new_text),
            "delta_vs_parent": len(new_text) - len(previous.text),
            "created_at": self._stamp(book.active_revision_ref),
            "recorded_by": RECORDED_BY,
            "change_note": change_note,
            "member_labels": list(member_labels),
            "basis_event_refs": list(basis_event_refs),
        }
        row = candidate["books"][book.household_reference]
        row["active_revision_number"] = number
        row["active_revision_ref"] = ref
        row["used_code_points"] = len(new_text)
        row["remaining_code_points"] = row["cap_code_points"] - len(new_text)
        row["revision_count"] = row["revision_count"] + 1
        self._install(candidate)
        installed_book = self.config.books[book.household_reference]
        installed_rev = self.config.revisions[ref]
        response = {
            "household_reference": installed_book.household_reference,
            "revision_ref": installed_rev.revision_ref,
            "revision_number": installed_rev.revision_number,
            "parent_revision_number": installed_rev.parent_revision_number,
            "operation": installed_rev.operation,
        }
        if payload_code_points is not None:
            response["payload_code_points"] = payload_code_points
        response.update(
            {
                "code_point_count": installed_rev.code_point_count,
                "delta_vs_parent": installed_rev.delta_vs_parent,
            }
        )
        response.update(self._capacity(installed_book, installed_rev))
        response.update(
            {
                "active_revision_number": installed_rev.revision_number,
                "created_at": installed_rev.created_at,
                "recorded_by": installed_rev.recorded_by,
                "change_note": installed_rev.change_note,
                "member_labels": list(installed_rev.member_labels),
                "basis_event_refs": list(installed_rev.basis_event_refs),
            }
        )
        return response

    def _validate_text(self, text, field):
        if not isinstance(text, str):
            return _error(
                "INVALID_ARGUMENT", f"{field} must be a string.", field
            )
        if not _well_formed(text):
            return _error(
                "INVALID_TEXT",
                f"{field} contains unpaired surrogates; submit well-formed Unicode text.",
                field,
            )
        return None

    def _validate_provenance(self, value, field):
        if value is None:
            return [], None
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            return None, _error(
                "INVALID_ARGUMENT",
                f"{field} must be a list of strings.",
                field,
            )
        return list(value), None

    @tool
    def read_active_book(self, household_reference: str) -> dict:
        """Read the household's current preference text and its exact capacity position.

        Current truth only: superseded, revoked or expired prose that a later replacement
        removed is never returned here; it stays reachable through read_revision.

        Args:
            household_reference: Household business reference, 'ELL-HH-014' for the Ellison
                family; the same value the profile and history members quote.

        Returns:
            The active revision's text verbatim with active_revision_number,
            active_revision_ref, operation, created_at, change_note, revision_count and the
            capacity reading (2,800 cap, used and remaining code points); an error object
            with code HOUSEHOLD_NOT_FOUND when no book exists for the reference.
        """
        if not isinstance(household_reference, str):
            return _error(
                "INVALID_ARGUMENT",
                "household_reference must be a string.",
                "household_reference",
            )
        book = self._book(household_reference)
        if book is None:
            return _error(
                "HOUSEHOLD_NOT_FOUND",
                f"No preference book exists for household reference {household_reference}.",
                "household_reference",
            )
        active = self._active_revision(book)
        if active is None:
            return _error(
                "HOUSEHOLD_NOT_FOUND",
                f"Household {household_reference} has no active preference revision.",
                "household_reference",
            )
        used = len(active.text)
        return {
            "household_reference": book.household_reference,
            "household_name": book.household_name,
            "cap_code_points": book.cap_code_points,
            "active_revision_number": active.revision_number,
            "active_revision_ref": active.revision_ref,
            "active_operation": active.operation,
            "active_created_at": active.created_at,
            "active_change_note": active.change_note,
            "used_code_points": used,
            "remaining_code_points": book.cap_code_points - used,
            "revision_count": self._revision_count(book),
            "text": active.text,
        }

    @tool
    def list_revisions(
        self,
        household_reference: str,
        limit: int = 20,
        before_revision_number: Optional[int] = None,
    ) -> dict:
        """List the revision chain newest first as metadata, without full text.

        Use it to prove that an older revision still exists with its original count and
        timestamp while a newer revision is active, then read one revision in full.

        Args:
            household_reference: Household business reference, 'ELL-HH-014'.
            limit: Maximum revisions to return, 1-50; defaults to 20.
            before_revision_number: Optional cursor; return only revisions numbered
                strictly below this value (for example 8 to page past the active one).

        Returns:
            total_revisions, has_more, the capacity reading and a newest-first list of
            revision metadata (reference, number, parent, operation, code_point_count,
            delta_vs_parent, created_at, recorded_by, change_note, member_labels,
            is_active); an error object when the household or limit is unusable.
        """
        if not isinstance(household_reference, str):
            return _error(
                "INVALID_ARGUMENT",
                "household_reference must be a string.",
                "household_reference",
            )
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 50:
            return _error(
                "INVALID_ARGUMENT",
                "limit must be an integer between 1 and 50.",
                "limit",
            )
        if before_revision_number is not None and (
            isinstance(before_revision_number, bool)
            or not isinstance(before_revision_number, int)
        ):
            return _error(
                "INVALID_ARGUMENT",
                "before_revision_number must be an integer or null.",
                "before_revision_number",
            )
        book = self._book(household_reference)
        if book is None:
            return _error(
                "HOUSEHOLD_NOT_FOUND",
                f"No preference book exists for household reference {household_reference}.",
                "household_reference",
            )
        active = self._active_revision(book)
        if active is None:
            return _error(
                "HOUSEHOLD_NOT_FOUND",
                f"Household {household_reference} has no active preference revision.",
                "household_reference",
            )
        rows = self._rows(book.household_reference)
        numbers = sorted(rows, reverse=True)
        if before_revision_number is not None:
            numbers = [number for number in numbers if number < before_revision_number]
        page = numbers[:limit]
        capacity = self._capacity(book, active)
        return {
            "household_reference": book.household_reference,
            "cap_code_points": capacity["cap_code_points"],
            "used_code_points": capacity["used_code_points"],
            "remaining_code_points": capacity["remaining_code_points"],
            "active_revision_number": active.revision_number,
            "total_revisions": len(rows),
            "has_more": len(numbers) > len(page),
            "revisions": [
                self._revision_meta(rows[number], active.revision_number)
                for number in page
            ],
        }

    @tool
    def read_revision(self, household_reference: str, revision_number: int) -> dict:
        """Read one named revision's exact stored text, active or historical.

        This is the recovery path for prose a replacement removed from current truth, and
        the check that a refused write left the surviving revision intact.

        Args:
            household_reference: Household business reference, 'ELL-HH-014'.
            revision_number: Revision to read, for example 7 for the opening text or a
                later number for an accepted append or replacement; discoverable from
                read_active_book or list_revisions.

        Returns:
            That revision's text verbatim with its reference, number, parent, operation,
            code_point_count, delta_vs_parent, created_at, recorded_by, change_note,
            member_labels, basis_event_refs, is_active, the active revision number and the
            book's current capacity reading; an error object on unknown household or
            revision.
        """
        if not isinstance(household_reference, str):
            return _error(
                "INVALID_ARGUMENT",
                "household_reference must be a string.",
                "household_reference",
            )
        if isinstance(revision_number, bool) or not isinstance(revision_number, int):
            return _error(
                "INVALID_ARGUMENT",
                "revision_number must be an integer.",
                "revision_number",
            )
        book = self._book(household_reference)
        if book is None:
            return _error(
                "HOUSEHOLD_NOT_FOUND",
                f"No preference book exists for household reference {household_reference}.",
                "household_reference",
            )
        rows = self._rows(book.household_reference)
        rev = rows.get(revision_number)
        if rev is None:
            available = sorted(rows)
            return _error(
                "REVISION_NOT_FOUND",
                f"Household {household_reference} has no revision {revision_number}; "
                f"available revisions are {available}.",
                "revision_number",
            )
        active = self._active_revision(book)
        active_number = active.revision_number if active is not None else book.active_revision_number
        capacity = self._capacity(book, active) if active is not None else {
            "cap_code_points": book.cap_code_points,
            "used_code_points": book.used_code_points,
            "remaining_code_points": book.remaining_code_points,
        }
        response = {
            "household_reference": book.household_reference,
            "revision_ref": rev.revision_ref,
            "revision_number": rev.revision_number,
            "parent_revision_number": rev.parent_revision_number,
            "operation": rev.operation,
            "code_point_count": rev.code_point_count,
            "delta_vs_parent": rev.delta_vs_parent,
            "created_at": rev.created_at,
            "recorded_by": rev.recorded_by,
            "change_note": rev.change_note,
            "member_labels": list(rev.member_labels),
            "basis_event_refs": list(rev.basis_event_refs),
            "is_active": rev.revision_number == active_number,
            "active_revision_number": active_number,
        }
        response.update(capacity)
        response["text"] = rev.text
        return response

    @tool
    def measure_candidate(
        self,
        household_reference: str,
        mode: Literal["APPEND", "REPLACE"],
        text: str,
    ) -> dict:
        """Dry-run a candidate payload against the cap without writing anything.

        Use it to plan selective compression: whether a rewritten book would land at
        2,799, 2,800 or 2,801 code points. It cannot accept text, creates no revision and
        no draft, and leaves the active book untouched.

        Args:
            household_reference: Household business reference, 'ELL-HH-014'.
            mode: APPEND to measure the active text plus the payload, or REPLACE to measure
                the payload alone as the whole new body; matches the write you intend.
            text: Candidate payload counted exactly as submitted; leading newlines needed
                for a paragraph break must be included, and REPLACE may be empty.

        Returns:
            based_on_revision_number, based_on_code_point_count, payload_code_points,
            candidate_code_points, the 2,800 cap with the current used and remaining
            counts, fits, over_by, remaining_if_accepted (null when it does not fit) and
            unchanged: true; an error object for an unknown household, an unknown mode or
            malformed Unicode.
        """
        if not isinstance(household_reference, str):
            return _error(
                "INVALID_ARGUMENT",
                "household_reference must be a string.",
                "household_reference",
            )
        if mode not in ("APPEND", "REPLACE"):
            return _error(
                "INVALID_ARGUMENT",
                "mode must be APPEND or REPLACE.",
                "mode",
            )
        problem = self._validate_text(text, "text")
        if problem is not None:
            return problem
        book = self._book(household_reference)
        if book is None:
            return _error(
                "HOUSEHOLD_NOT_FOUND",
                f"No preference book exists for household reference {household_reference}.",
                "household_reference",
            )
        active = self._active_revision(book)
        if active is None:
            return _error(
                "HOUSEHOLD_NOT_FOUND",
                f"Household {household_reference} has no active preference revision.",
                "household_reference",
            )
        base = active.text if mode == "APPEND" else ""
        candidate_text = base + text
        candidate_count = len(candidate_text)
        cap = book.cap_code_points
        fits = candidate_count <= cap
        capacity = self._capacity(book, active)
        return {
            "household_reference": book.household_reference,
            "mode": mode,
            "based_on_revision_number": active.revision_number,
            "based_on_code_point_count": len(active.text),
            "payload_code_points": len(text),
            "candidate_code_points": candidate_count,
            "cap_code_points": cap,
            "used_code_points": capacity["used_code_points"],
            "remaining_code_points": capacity["remaining_code_points"],
            "fits": fits,
            "over_by": 0 if fits else candidate_count - cap,
            "remaining_if_accepted": cap - candidate_count if fits else None,
            "unchanged": True,
        }

    @tool
    def append_text(
        self,
        household_reference: str,
        base_revision_number: int,
        text: str,
        change_note: Optional[str] = None,
        member_labels: Optional[List[str]] = None,
        basis_event_refs: Optional[List[str]] = None,
    ) -> dict:
        """Append a paragraph to the household's current preference text under the cap.

        The payload is concatenated verbatim: no separator is inserted, so include any
        leading newlines yourself. The write names the revision it was composed against,
        so a stale or retried append is refused as a conflict instead of applying twice.
        Overflow is refused whole: nothing is truncated and no revision is created.

        Args:
            household_reference: Household business reference, 'ELL-HH-014'.
            base_revision_number: Revision the payload was composed against, normally the
                active_revision_number from read_active_book; it must still be active.
            text: Payload appended verbatim to the end of the active text; at least one
                code point is required.
            change_note: Optional short note on what this revision adds, stored on the
                revision for later list_revisions and read_revision calls.
            member_labels: Optional FamilyProfiles member keys (e.g. ['ELL-HH-014-M02'])
                naming the people this passage mentions; provenance only, never resolved
                or validated here.
            basis_event_refs: Optional FamilyHistory event references the editor
                consulted; provenance only, with no status or expiry known here.

        Returns:
            The new revision's reference, number, parent, operation, payload_code_points,
            code_point_count, delta_vs_parent, created_at, provenance fields and the
            capacity reading (2,800 cap, used and remaining); the new text itself is read
            back with read_active_book. Errors: REVISION_CONFLICT, CAPACITY_EXCEEDED,
            EMPTY_TEXT, INVALID_TEXT, INVALID_ARGUMENT, HOUSEHOLD_NOT_FOUND.
        """
        if not isinstance(household_reference, str):
            return _error(
                "INVALID_ARGUMENT",
                "household_reference must be a string.",
                "household_reference",
            )
        if isinstance(base_revision_number, bool) or not isinstance(
            base_revision_number, int
        ):
            return _error(
                "INVALID_ARGUMENT",
                "base_revision_number must be an integer.",
                "base_revision_number",
            )
        if change_note is not None and not isinstance(change_note, str):
            return _error(
                "INVALID_ARGUMENT",
                "change_note must be a string or null.",
                "change_note",
            )
        labels, problem = self._validate_provenance(member_labels, "member_labels")
        if problem is not None:
            return problem
        basis, problem = self._validate_provenance(basis_event_refs, "basis_event_refs")
        if problem is not None:
            return problem
        problem = self._validate_text(text, "text")
        if problem is not None:
            return problem
        book = self._book(household_reference)
        if book is None:
            return _error(
                "HOUSEHOLD_NOT_FOUND",
                f"No preference book exists for household reference {household_reference}.",
                "household_reference",
            )
        active = self._active_revision(book)
        if active is None:
            return _error(
                "HOUSEHOLD_NOT_FOUND",
                f"Household {household_reference} has no active preference revision.",
                "household_reference",
            )
        capacity = self._capacity(book, active)
        if base_revision_number != active.revision_number:
            return _error(
                "REVISION_CONFLICT",
                f"Base revision {base_revision_number} is no longer active; the book is at "
                f"revision {active.revision_number}.",
                "base_revision_number",
                active_revision_number=active.revision_number,
                **capacity,
                unchanged=True,
            )
        if len(text) == 0:
            return _error(
                "EMPTY_TEXT",
                "Append payload must contain at least one code point.",
                "text",
                active_revision_number=active.revision_number,
                **capacity,
                unchanged=True,
            )
        candidate_text = active.text + text
        candidate_count = len(candidate_text)
        if candidate_count > book.cap_code_points:
            return _error(
                "CAPACITY_EXCEEDED",
                f"Candidate text is {candidate_count} code points; the cap is "
                f"{book.cap_code_points}.",
                "text",
                cap_code_points=book.cap_code_points,
                used_code_points=capacity["used_code_points"],
                remaining_code_points=capacity["remaining_code_points"],
                candidate_code_points=candidate_count,
                over_by=candidate_count - book.cap_code_points,
                active_revision_number=active.revision_number,
                unchanged=True,
            )
        return self._write_revision(
            book,
            "APPEND",
            candidate_text,
            change_note,
            labels or [],
            basis or [],
            payload_code_points=len(text),
        )

    @tool
    def replace_text(
        self,
        household_reference: str,
        base_revision_number: int,
        text: str,
        change_note: Optional[str] = None,
        member_labels: Optional[List[str]] = None,
        basis_event_refs: Optional[List[str]] = None,
    ) -> dict:
        """Replace the whole active text in one measured, cap-checked write.

        This is the only way to remove revoked or superseded prose from current truth,
        fold dated amendments in during selective compression, or repair wrong wording and
        a misattributed member label. The displaced revision stays readable by number.
        Text identical to the active text is legal and still creates a new revision, which
        is how provenance alone is corrected. A candidate of exactly 2,800 is accepted
        with 0 remaining; 2,801 is refused whole and the surviving revision is untouched.

        Args:
            household_reference: Household business reference, 'ELL-HH-014'.
            base_revision_number: Revision the new body was composed against, normally the
                active_revision_number from read_active_book; it must still be active.
            text: Complete new body of the book, counted exactly as submitted; it may be
                empty (0 code points) and must not exceed 2,800 code points.
            change_note: Optional note on what gave way and what was preserved, stored on
                the revision.
            member_labels: Optional FamilyProfiles member keys naming the people the new
                text mentions, replacing the previous revision's labels; provenance only.
            basis_event_refs: Optional FamilyHistory event references consulted before the
                rewrite; provenance only, with no status or expiry known here.

        Returns:
            The new revision's reference, number, parent, operation, code_point_count,
            delta_vs_parent, created_at, provenance fields and the capacity reading (2,800
            cap, used and remaining); read the new body back with read_active_book or
            read_revision. Errors: REVISION_CONFLICT, CAPACITY_EXCEEDED, INVALID_TEXT,
            INVALID_ARGUMENT, HOUSEHOLD_NOT_FOUND.
        """
        if not isinstance(household_reference, str):
            return _error(
                "INVALID_ARGUMENT",
                "household_reference must be a string.",
                "household_reference",
            )
        if isinstance(base_revision_number, bool) or not isinstance(
            base_revision_number, int
        ):
            return _error(
                "INVALID_ARGUMENT",
                "base_revision_number must be an integer.",
                "base_revision_number",
            )
        if change_note is not None and not isinstance(change_note, str):
            return _error(
                "INVALID_ARGUMENT",
                "change_note must be a string or null.",
                "change_note",
            )
        labels, problem = self._validate_provenance(member_labels, "member_labels")
        if problem is not None:
            return problem
        basis, problem = self._validate_provenance(basis_event_refs, "basis_event_refs")
        if problem is not None:
            return problem
        problem = self._validate_text(text, "text")
        if problem is not None:
            return problem
        book = self._book(household_reference)
        if book is None:
            return _error(
                "HOUSEHOLD_NOT_FOUND",
                f"No preference book exists for household reference {household_reference}.",
                "household_reference",
            )
        active = self._active_revision(book)
        if active is None:
            return _error(
                "HOUSEHOLD_NOT_FOUND",
                f"Household {household_reference} has no active preference revision.",
                "household_reference",
            )
        capacity = self._capacity(book, active)
        if base_revision_number != active.revision_number:
            return _error(
                "REVISION_CONFLICT",
                f"Base revision {base_revision_number} is no longer active; the book is at "
                f"revision {active.revision_number}.",
                "base_revision_number",
                active_revision_number=active.revision_number,
                **capacity,
                unchanged=True,
            )
        candidate_count = len(text)
        if candidate_count > book.cap_code_points:
            return _error(
                "CAPACITY_EXCEEDED",
                f"Candidate text is {candidate_count} code points; the cap is "
                f"{book.cap_code_points}.",
                "text",
                cap_code_points=book.cap_code_points,
                used_code_points=capacity["used_code_points"],
                remaining_code_points=capacity["remaining_code_points"],
                candidate_code_points=candidate_count,
                over_by=candidate_count - book.cap_code_points,
                active_revision_number=active.revision_number,
                unchanged=True,
            )
        return self._write_revision(
            book,
            "REPLACE",
            text,
            change_note,
            labels or [],
            basis or [],
        )



def advance(state: dict, new_time: str) -> dict:
    """Runtime time-advance hook: this member has no time-driven effects of its own."""
    updated = _as_dict(state)
    updated["current_time"] = new_time
    return updated


DATABASE_SCHEMA = [BookRevision, PreferenceBook, FamilyNotesState]

TOOL_CLASS = FamilyNotes
