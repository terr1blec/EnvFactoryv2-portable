"""NotebookDigest.

The capped, revisioned project journal of the Halcyon Coatings Lab Amberline notebook
(project PRJ-AMBER). One active free-text note under a hard 2,500-Unicode-code-point
limit, immutable numbered revisions kept apart from the current truth, atomic
rejection of any write that would overflow, and used/remaining capacity reported on
every read and every accepted write.
"""

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CHARACTER_LIMIT = 2500
JOURNAL_ID = "JNL-PRJ-AMBER"
PROJECT_REF = "PRJ-AMBER"
PROJECT_NAME = "Amberline color-swatch family"
OPENING_REVISION = 14
OPENING_CHARACTER_COUNT = 2441
OPENING_ACCEPTED_AT = "2026-07-17T16:45:00Z"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
REVISION_NOTE_LIMIT = 200
HISTORY_LIMIT_MAX = 50

# ---------------------------------------------------------------------------
# Opening fixture prose (March-April narrative about the abandoned line)
# ---------------------------------------------------------------------------

_SEED_PARAGRAPHS: List[str] = [
    (
        "Amberline project journal JNL-PRJ-AMBER, project PRJ-AMBER, Amberline "
        "color-swatch family. Halcyon Coatings Lab, 214 Sycamore Street, Bloomington, "
        "Indiana, USA. Coverage 2026-03-02 through 2026-07-17; opened 2026-07-20 at "
        "10:00 America/Indiana/Indianapolis (EDT, UTC-4)."
    ),
    (
        "2026-03-02 TRL-2603-A. First drawdown of FORM-AMBER-A at 21.0 percent by mass "
        "pigment load and 1.6 parts per hundred resin dispersant, cured 30 minutes at "
        "150 degrees Celsius. Gloss 60 read 58 gloss units on the Amberline 04 panel "
        "(#C9822E). Orange peel was visible along the sealed edge; a second panel was "
        "logged before the oven had fully stabilized."
    ),
    (
        "2026-03-19 TRL-2603-A recheck. FORM-AMBER-A repeated at the same load. Panels "
        "two and three drifted darker than the Amberline 04 reference card (#C9822E) "
        "and the mill base settled overnight, so the March sequence was paused pending "
        "a reformulation decision from the formulation desk."
    ),
    (
        "2026-04-19 TRL-2604-B. FORM-AMBER-A and the Amberline 04 swatch (#C9822E) are "
        "retired at this point in the record. The abandonment decision belongs to the "
        "formulation desk and is not judged here; this journal only notes that the "
        "March prose about FORM-AMBER-A is no longer the current story. Orange peel "
        "returned on the replacement draw."
    ),
    (
        "2026-04-22 FORM-AMBER-B baseline adopted after the changeover week, with trial "
        "TRL-2604-B panels re-read against the Amberline 05 card (#C77F2A) for "
        "continuity. The values now in force are read from the formulation desk and "
        "are deliberately not restated in this narrative."
    ),
    (
        "2026-06-11 TRL-2606-C. Cracking appeared on the baked panels after a 145 "
        "degree Celsius cure. The failure was logged with dated photographic evidence "
        "and the cure window was tightened for the June bake. Mistgrey 12 (#9AA6A0) "
        "control panels stayed intact, so the clearcoat was cleared."
    ),
    (
        "2026-07-17 TRL-2607-D. Close-out trial of the current baseline: gloss "
        "retained, no cracking, no blush after 24 hours of humidity. Olive Drift 03 "
        "(#7E8C4A) and Amberline 05 (#C77F2A) swatches were filed for the review "
        "packet. This narrative is the material the 2026-07-22 review asks to have "
        "compressed."
    ),
]

# Archive-log lines used only to pad the opening fixture to an exact code-point count.
_ARCHIVE_SENTENCES: List[str] = [
    "Archive note: the March soak panels were re-read under the same gloss meter and the same lamp.",
    "Bench scribe copied the oven chart by hand because the printer was out of paper that week.",
    "Swatch cards remain filed in the drawer marked Amberline, in date order, with no gaps.",
    "Two panels from the 2026-04 run were photographed again for the review packet.",
    "Milling room temperature held at 22 degrees Celsius through the whole sequence.",
    "The dispersant drum was reweighed before each draw and the weights were recorded.",
    "Operator initials appear on every bench slip, and the slips are stapled behind the panel cards.",
    "No trial was repeated on the same day, so each dated line stands for one bake.",
    "Humidity in the spray booth was logged and never left the posted band.",
    "The panel rack was photographed from the same angle at each checkpoint to keep comparisons honest.",
    "A spare set of swatch chips is kept in the fire cabinet for cross-checking later.",
    "Oven thermocouple was calibrated on 2026-05-06 and the certificate is filed with the bench book.",
    "Every gloss reading in this journal is the mean of three spots on the same panel.",
    "Line items that duplicate an earlier entry stayed in place rather than being quietly dropped.",
    "The coordinator holds the working text under the cap by compressing prose, not by dropping evidence.",
    "Anything the review chair needs beyond this text is requested from the owning desk directly.",
    "Paper copies of the March sheets were scanned into the studio archive box.",
    "Nothing in this narrative settles whether a formulation is current; that is read from its owner.",
]


def _sha256(value: str) -> str:
    """Lowercase hex SHA-256 of the UTF-8 bytes of ``value``."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _occurrences(haystack: str, needle: str) -> List[int]:
    """Non-overlapping 0-based start offsets of ``needle`` inside ``haystack``."""
    positions: List[int] = []
    if not needle:
        return positions
    start = 0
    while True:
        found = haystack.find(needle, start)
        if found < 0:
            break
        positions.append(found)
        start = found + len(needle)
    return positions


def _fill_pad(target: int) -> str:
    """Deterministic fallback filler of exactly ``target`` code points."""
    if target <= 0:
        return ""
    out = ""
    index = 0
    while True:
        candidate = _ARCHIVE_SENTENCES[index % len(_ARCHIVE_SENTENCES)]
        addition = candidate if not out else " " + candidate
        if len(out) + len(addition) > target:
            break
        out += addition
        index += 1
    if len(out) < target:
        out += " " * (target - len(out))
    return out


def _compose_sentences(target: int) -> str:
    """Return whole archive sentences joined by single spaces, exactly ``target`` long."""
    if target <= 0:
        return ""
    need = target + 1  # each sentence costs len + 1 for its joining space
    items: List[str] = []
    for sentence in _ARCHIVE_SENTENCES:
        items.extend([sentence] * 4)
    reach: Dict[int, Optional[tuple]] = {0: None}
    for index, sentence in enumerate(items):
        cost = len(sentence) + 1
        additions: Dict[int, tuple] = {}
        for total in list(reach.keys()):
            nxt = total + cost
            if nxt <= need and nxt not in reach and nxt not in additions:
                additions[nxt] = (total, index)
        reach.update(additions)
    if need not in reach:
        return _fill_pad(target)
    chosen: List[str] = []
    cursor = need
    while cursor:
        previous, index = reach[cursor]
        chosen.append(items[index])
        cursor = previous
    joined = " ".join(reversed(chosen))
    if len(joined) != target:
        return _fill_pad(target)
    return joined


def _build_seed_text() -> str:
    """Compose the opening revision-14 text at exactly 2,441 Unicode code points."""
    target = OPENING_CHARACTER_COUNT
    paragraphs = list(_SEED_PARAGRAPHS)
    base = "\n".join(paragraphs)
    while len(base) + 1 > target and len(paragraphs) > 1:
        paragraphs.pop()
        base = "\n".join(paragraphs)
    if len(base) + 1 > target:
        return base[:target]
    room = target - len(base) - 1
    if room == 0:
        return base + "\n"
    return base + "\n" + _compose_sentences(room)


_SEED_TEXT = _build_seed_text()
_SEED_SHA = _sha256(_SEED_TEXT)


def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant, accepting a trailing ``Z``."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _next_accepted_at(previous: str, now: str) -> str:
    """Acceptance instant that is at least ``now`` and strictly after ``previous``."""
    now_dt = _parse_instant(now)
    try:
        previous_dt = _parse_instant(previous)
    except (TypeError, ValueError):
        return now_dt.isoformat()
    if now_dt > previous_dt:
        return now_dt.isoformat()
    return (previous_dt + timedelta(seconds=1)).isoformat()


def _error(code: str, message: str, field: Optional[str] = None, **extra) -> dict:
    """Refusal envelope understood by the host (top-level ``error`` key)."""
    body: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    body.update(extra)
    return {"success": False, "error": body}


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class JournalRevision(BaseModel):
    """One immutable, readable snapshot in the retained revision chain."""

    revision_number: int = Field(description="Monotonic identity, always previous active + 1.")
    text: str = Field(description="Exact accepted text, unchanged forever.")
    character_count: int = Field(ge=0, description="len(text) in Unicode code points, never above 2500.")
    content_sha256: str = Field(description="Lowercase hex SHA-256 of the UTF-8 bytes of text.")
    accepted_at: str = Field(description="ISO-8601 instant of acceptance; strictly later than the previous revision.")
    operation: Literal["SEED", "REPLACE", "APPEND", "REMOVE_BLOCK"] = Field(
        description="Provenance of the write that created this revision."
    )
    revision_note: Optional[str] = Field(
        default=None, description="Optional operator reason of at most 200 code points; never counted against the cap."
    )
    state: Literal["ACTIVE", "SUPERSEDED"] = Field(
        description="ACTIVE for exactly one revision (current truth); SUPERSEDED for earlier ones."
    )


def _seed_revision() -> JournalRevision:
    """Revision 14, the retained opening snapshot."""
    return JournalRevision(
        revision_number=OPENING_REVISION,
        text=_SEED_TEXT,
        character_count=len(_SEED_TEXT),
        content_sha256=_SEED_SHA,
        accepted_at=OPENING_ACCEPTED_AT,
        operation="SEED",
        revision_note=None,
        state="ACTIVE",
    )


class Journal(BaseModel):
    """The single capped journal record for PRJ-AMBER."""

    journal_id: str = Field(default=JOURNAL_ID, description="Stable identifier JNL-PRJ-AMBER.")
    project_ref: str = Field(default=PROJECT_REF, description="Project identifier PRJ-AMBER; identification only.")
    project_name: str = Field(default=PROJECT_NAME, description="Amberline color-swatch family.")
    character_limit: int = Field(default=CHARACTER_LIMIT, ge=1, description="Immutable 2500-code-point cap.")
    active_revision_number: int = Field(default=OPENING_REVISION, ge=1, description="Revision number of the ACTIVE note.")
    active_text: str = Field(default=_SEED_TEXT, description="Exact text of the active revision.")
    content_sha256: str = Field(default=_SEED_SHA, description="SHA-256 of the active text.")
    updated_at: str = Field(default=OPENING_ACCEPTED_AT, description="Acceptance instant of the active revision.")


class MainModel(BaseModel):
    """Complete NotebookDigest state; an empty dict yields a valid opening world."""

    current_time: str = Field(default=OPENING_INSTANT, description="Environment clock, ISO-8601 with offset.")
    journal: Journal = Field(default_factory=Journal, description="The single capped journal.")
    revisions: Dict[str, JournalRevision] = Field(
        default_factory=lambda: {str(OPENING_REVISION): _seed_revision()},
        description="Immutable revision chain keyed by revision number as text.",
    )


AUTHORING_POLICY = {
    "seed": [
        "/journal/active_revision_number",
        "/journal/active_text",
        "/journal/content_sha256",
        "/journal/updated_at",
        "/revisions",
    ],
    "advance": [],
    "protected": [
        "/journal/journal_id",
        "/journal/project_ref",
        "/journal/project_name",
        "/journal/character_limit",
        "/revisions/*/revision_number",
        "/revisions/*/accepted_at",
        "/revisions/*/operation",
    ],
    "collections": {"/revisions": {"key": "revision_number"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host's path permissions cannot express."""
    journal = after.get("journal") or {}
    revisions = after.get("revisions") or {}
    limit = journal.get("character_limit")
    if not isinstance(limit, int) or limit < 1:
        raise ValueError("journal.character_limit must be a positive integer; 2500 is the fixed cap.")
    active_number = journal.get("active_revision_number")
    if not isinstance(active_number, int):
        raise ValueError("journal.active_revision_number must be an integer revision number.")
    active_key = str(active_number)
    if active_key not in revisions:
        raise ValueError(
            f"journal.active_revision_number {active_number} has no revisions['{active_key}'] row; "
            f"add that revision or point the journal at an existing revision number"
        )
    active = revisions[active_key]
    if active.get("state") != "ACTIVE":
        raise ValueError(f"revisions['{active_key}'].state must be 'ACTIVE' because the journal points at it")
    if journal.get("active_text") != active.get("text"):
        raise ValueError(
            f"journal.active_text must equal revisions['{active_key}'].text; "
            f"copy the active revision text instead of keeping a second version"
        )
    if journal.get("content_sha256") != active.get("content_sha256"):
        raise ValueError(
            f"journal.content_sha256 must equal revisions['{active_key}'].content_sha256 "
            f"({active.get('content_sha256')})"
        )
    for key, row in revisions.items():
        text = row.get("text")
        if not isinstance(text, str):
            raise ValueError(f"revisions['{key}'].text must be a string")
        if row.get("character_count") != len(text):
            raise ValueError(
                f"revisions['{key}'].character_count must be {len(text)} code points, "
                f"not {row.get('character_count')}"
            )
        if len(text) > limit:
            raise ValueError(f"revisions['{key}'].text is {len(text)} code points, above the {limit} limit")
        if row.get("content_sha256") != _sha256(text):
            raise ValueError(f"revisions['{key}'].content_sha256 must be the SHA-256 of its own text")
        if key != active_key and row.get("state") != "SUPERSEDED":
            raise ValueError(
                f"revisions['{key}'].state must be 'SUPERSEDED'; only revision {active_number} may be ACTIVE"
            )
        if row.get("state") == "SUPERSEDED" and int(row.get("revision_number", 0)) >= active_number:
            raise ValueError(
                f"revisions['{key}'].revision_number {row.get('revision_number')} cannot be SUPERSEDED "
                f"while revision {active_number} is ACTIVE"
            )
    previous_rows = (before.get("revisions") or {})
    for key, old in previous_rows.items():
        new = revisions.get(key)
        if new is None:
            raise ValueError(f"revisions['{key}'] was removed; accepted revisions are immutable history")
        for field in ("revision_number", "text", "character_count", "content_sha256", "accepted_at", "operation"):
            if new.get(field) != old.get(field):
                raise ValueError(
                    f"revisions['{key}'].{field} cannot change from {old.get(field)!r} to {new.get(field)!r}; "
                    f"accept a new revision instead of rewriting history"
                )
        if old.get("state") == "SUPERSEDED" and new.get("state") != "SUPERSEDED":
            raise ValueError(f"revisions['{key}'].state cannot return to '{new.get('state')}' once superseded")


DATABASE_SCHEMA = [JournalRevision, Journal, MainModel]


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class NotebookDigest:
    """Capped, revisioned project journal for PRJ-AMBER."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- helpers ---------------------------------------------------------
    def _journal(self) -> Journal:
        return self.config.journal

    def _active_revision(self) -> JournalRevision:
        return self.config.revisions[str(self.config.journal.active_revision_number)]

    def _active_text(self) -> str:
        return self.config.journal.active_text

    def _limit(self) -> int:
        return self.config.journal.character_limit

    def _capacity(self, text: str) -> Dict[str, int]:
        used = len(text)
        limit = self._limit()
        return {
            "character_limit": limit,
            "used_characters": used,
            "remaining_characters": limit - used,
        }

    def _compose_remove(self, exact_text: str, occurrence: Optional[int]):
        """Return ``(candidate_text, None)`` or ``(None, refusal)`` for a literal removal."""
        active = self._active_text()
        positions = _occurrences(active, exact_text)
        if not positions:
            return None, _error(
                "BLOCK_NOT_FOUND",
                "exact_text does not occur in the active text.",
                "exact_text",
                match_count=0,
            )
        if occurrence is None:
            if len(positions) > 1:
                return None, _error(
                    "AMBIGUOUS_BLOCK_MATCH",
                    f"exact_text occurs {len(positions)} times in the active text; "
                    f"supply occurrence or a unique span.",
                    "exact_text",
                    match_count=len(positions),
                )
            offset = positions[0]
        else:
            if occurrence > len(positions):
                return None, _error(
                    "BLOCK_NOT_FOUND",
                    f"exact_text occurs {len(positions)} time(s) in the active text; "
                    f"occurrence {occurrence} does not exist.",
                    "exact_text",
                    match_count=len(positions),
                )
            offset = positions[occurrence - 1]
        return active[:offset] + active[offset + len(exact_text):], None

    def _revision_conflict(self, expected_revision: object) -> Optional[dict]:
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int):
            return _error(
                "INVALID_ARGUMENT",
                "expected_revision must be the integer revision number last read.",
                "expected_revision",
            )
        active = self._journal().active_revision_number
        if expected_revision != active:
            return _error(
                "REVISION_CONFLICT",
                f"expected_revision {expected_revision} is not the active revision; "
                f"the journal is at revision {active}.",
                "expected_revision",
                active_revision_number=active,
            )
        return None

    @staticmethod
    def _note_problem(revision_note: object) -> Optional[dict]:
        if revision_note is None:
            return None
        if not isinstance(revision_note, str):
            return _error(
                "INVALID_ARGUMENT",
                "revision_note must be a string of at most 200 code points.",
                "revision_note",
            )
        if len(revision_note) > REVISION_NOTE_LIMIT:
            return _error(
                "INVALID_ARGUMENT",
                f"revision_note is {len(revision_note)} code points; the limit is {REVISION_NOTE_LIMIT}.",
                "revision_note",
            )
        return None

    def _write_payload(self, operation: str, previous_number: int, revision: JournalRevision) -> dict:
        limit = self._limit()
        used = revision.character_count
        return {
            "success": True,
            "journal_id": self._journal().journal_id,
            "operation": operation,
            "previous_revision_number": previous_number,
            "character_limit": limit,
            "used_characters": used,
            "remaining_characters": limit - used,
            "updated_at": revision.accepted_at,
            "revision": {
                "revision_number": revision.revision_number,
                "text": revision.text,
                "character_count": revision.character_count,
                "content_sha256": revision.content_sha256,
                "accepted_at": revision.accepted_at,
                "operation": revision.operation,
                "revision_note": revision.revision_note,
                "state": revision.state,
            },
        }

    def _install(self, operation: str, new_text: str, revision_note: Optional[str]) -> dict:
        """Create exactly one new revision at previous active + 1 and make it the truth."""
        limit = self._limit()
        if len(new_text) > limit:
            raise ValueError("refusing to install text above the character limit")
        before = self.config.model_dump()
        journal = self.config.journal
        previous_number = journal.active_revision_number
        new_number = previous_number + 1
        revisions = dict(self.config.revisions)
        previous = revisions[str(previous_number)]
        accepted_at = _next_accepted_at(previous.accepted_at, self.config.current_time)
        for key, row in list(revisions.items()):
            if row.state == "ACTIVE":
                revisions[key] = row.model_copy(update={"state": "SUPERSEDED"})
        new_revision = JournalRevision(
            revision_number=new_number,
            text=new_text,
            character_count=len(new_text),
            content_sha256=_sha256(new_text),
            accepted_at=accepted_at,
            operation=operation,
            revision_note=revision_note,
            state="ACTIVE",
        )
        revisions[str(new_number)] = new_revision
        updated_journal = journal.model_copy(
            update={
                "active_revision_number": new_number,
                "active_text": new_text,
                "content_sha256": new_revision.content_sha256,
                "updated_at": accepted_at,
            }
        )
        candidate = MainModel(
            **{
                **before,
                "journal": updated_journal.model_dump(),
                "revisions": {key: row.model_dump() for key, row in revisions.items()},
            }
        )
        validate_authoring(before, candidate.model_dump(), "advance")
        self.config = candidate
        return self._write_payload(operation, previous_number, new_revision)

    # -- tools -----------------------------------------------------------
    @tool
    def get_active_journal(self, history_limit: int = 10) -> dict:
        """Read the active JNL-PRJ-AMBER journal with its capacity and superseded history.

        Pure read: nothing is written, so an operator in a later session with no prior
        dialogue, or a reviewer pinning one exact revision, can read the current truth
        independently. Capacity is always recomputed from the stored active text.

        Args:
            history_limit: Maximum number of newest-first SUPERSEDED revision rows to
                include in the history summary; valid 1-50, defaults to 10. Each row
                carries revision_number, character_count, accepted_at, operation and
                revision_note only; fetch a row's full text with get_journal_revision.

        Returns:
            journal_id, project_ref, project_name, active_revision_number, active_text,
            character_limit, used_characters, remaining_characters, content_sha256,
            updated_at, plus history rows with history_returned and history_truncated.
        """
        if isinstance(history_limit, bool) or not isinstance(history_limit, int):
            return _error(
                "INVALID_ARGUMENT",
                "history_limit must be an integer between 1 and 50.",
                "history_limit",
            )
        if history_limit < 1 or history_limit > HISTORY_LIMIT_MAX:
            return _error(
                "INVALID_ARGUMENT",
                f"history_limit must be between 1 and {HISTORY_LIMIT_MAX}.",
                "history_limit",
            )
        journal = self._journal()
        superseded = [
            row
            for row in self.config.revisions.values()
            if row.state == "SUPERSEDED"
        ]
        superseded.sort(key=lambda row: row.revision_number, reverse=True)
        shown = superseded[:history_limit]
        history = [
            {
                "revision_number": row.revision_number,
                "character_count": row.character_count,
                "accepted_at": row.accepted_at,
                "operation": row.operation,
                "revision_note": row.revision_note,
            }
            for row in shown
        ]
        used = len(journal.active_text)
        limit = journal.character_limit
        return {
            "success": True,
            "journal_id": journal.journal_id,
            "project_ref": journal.project_ref,
            "project_name": journal.project_name,
            "active_revision_number": journal.active_revision_number,
            "active_text": journal.active_text,
            "character_limit": limit,
            "used_characters": used,
            "remaining_characters": limit - used,
            "content_sha256": journal.content_sha256,
            "updated_at": journal.updated_at,
            "history": history,
            "history_returned": len(history),
            "history_truncated": len(superseded) > len(history),
        }

    @tool
    def measure_candidate(
        self,
        mode: Literal["REPLACE", "APPEND", "REMOVE_BLOCK"],
        text: Optional[str] = None,
        exact_text: Optional[str] = None,
        occurrence: Optional[int] = None,
    ) -> dict:
        """Dry-run a candidate write and report whether the composed note fits the cap.

        Nothing is stored: no revision, no reserved capacity and no draft, so a
        measured candidate that is never written leaves the journal untouched. The
        composition and counting rules are the same ones the matching write applies.

        Args:
            mode: REPLACE (text becomes the whole body), APPEND (text is appended
                verbatim with no separator, newline, trimming or normalization) or
                REMOVE_BLOCK (exact_text is deleted literally).
            text: Candidate text for REPLACE or APPEND; unused for REMOVE_BLOCK.
            exact_text: Literal, case- and whitespace-sensitive span to delete for
                REMOVE_BLOCK.
            occurrence: 1-based literal occurrence to delete for REMOVE_BLOCK; omit to
                require a unique match.

        Returns:
            mode, active_revision_number measured against, candidate_character_count,
            character_limit, used_characters, remaining_characters of the active note,
            delta_characters, fits, and over_by (0 when it fits; exactly 2500 fits).
        """
        if mode not in ("REPLACE", "APPEND", "REMOVE_BLOCK"):
            return _error(
                "INVALID_ARGUMENT",
                "mode must be REPLACE, APPEND or REMOVE_BLOCK.",
                "mode",
            )
        active = self._active_text()
        if mode in ("REPLACE", "APPEND"):
            if text is None:
                return _error(
                    "EMPTY_INPUT",
                    f"text is required for mode {mode} and must be non-empty.",
                    "text",
                )
            if not isinstance(text, str):
                return _error("INVALID_ARGUMENT", "text must be a string.", "text")
            if text == "":
                return _error(
                    "EMPTY_INPUT",
                    f"text is required for mode {mode} and must be non-empty.",
                    "text",
                )
            candidate = text if mode == "REPLACE" else active + text
        else:
            if exact_text is None:
                return _error(
                    "EMPTY_INPUT",
                    "exact_text is required for mode REMOVE_BLOCK and must be non-empty.",
                    "exact_text",
                )
            if not isinstance(exact_text, str):
                return _error("INVALID_ARGUMENT", "exact_text must be a string.", "exact_text")
            if exact_text == "":
                return _error(
                    "EMPTY_INPUT",
                    "exact_text is required for mode REMOVE_BLOCK and must be non-empty.",
                    "exact_text",
                )
            if occurrence is not None:
                if isinstance(occurrence, bool) or not isinstance(occurrence, int):
                    return _error(
                        "INVALID_ARGUMENT",
                        "occurrence must be an integer of at least 1.",
                        "occurrence",
                    )
                if occurrence < 1:
                    return _error(
                        "INVALID_ARGUMENT",
                        "occurrence must be 1 or greater.",
                        "occurrence",
                    )
            candidate, refusal = self._compose_remove(exact_text, occurrence)
            if refusal is not None:
                return refusal
        limit = self._limit()
        used = len(active)
        candidate_count = len(candidate)
        return {
            "success": True,
            "mode": mode,
            "active_revision_number": self._journal().active_revision_number,
            "candidate_character_count": candidate_count,
            "character_limit": limit,
            "used_characters": used,
            "remaining_characters": limit - used,
            "delta_characters": candidate_count - used,
            "fits": candidate_count <= limit,
            "over_by": max(0, candidate_count - limit),
        }

    @tool
    def get_journal_revision(self, revision_number: int) -> dict:
        """Read one stored revision by number, including superseded history.

        Pure read: the returned text, count, hash and timestamp are the values accepted
        at that revision and are never recomputed from later state, so they are directly
        comparable with a previously pinned (journal_id, revision_number, content_sha256)
        identity.

        Args:
            revision_number: Revision to read, normally taken from get_active_journal's
                history summary or from a write response.

        Returns:
            journal_id, revision_number, text, character_count, content_sha256,
            accepted_at, operation, revision_note (null when omitted) and state, which is
            ACTIVE for the current revision and SUPERSEDED for every earlier one.
        """
        if isinstance(revision_number, bool) or not isinstance(revision_number, int):
            return _error(
                "INVALID_ARGUMENT",
                "revision_number must be an integer revision number.",
                "revision_number",
            )
        row = self.config.revisions.get(str(revision_number))
        if row is None:
            active = self._journal().active_revision_number
            return _error(
                "REVISION_NOT_FOUND",
                f"Revision {revision_number} is not in the retained revision chain; "
                f"the retained chain runs from revision {OPENING_REVISION} to {active}.",
                "revision_number",
            )
        return {
            "success": True,
            "journal_id": self._journal().journal_id,
            "revision_number": row.revision_number,
            "text": row.text,
            "character_count": row.character_count,
            "content_sha256": row.content_sha256,
            "accepted_at": row.accepted_at,
            "operation": row.operation,
            "revision_note": row.revision_note,
            "state": row.state,
        }

    @tool
    def append_entry(
        self,
        expected_revision: int,
        text: str,
        revision_note: Optional[str] = None,
    ) -> dict:
        """Append text verbatim to the active journal as one new immutable revision.

        The composed text is active_text + text with no implicit separator, newline,
        trimming, whitespace collapsing or Unicode normalization, so include any newline
        yourself. A composed length above 2,500 code points, or a stale expected_revision,
        is refused with no revision created, no revision number consumed and the journal
        unchanged; exactly 2,500 is accepted and leaves 0 remaining.

        Args:
            expected_revision: The active_revision_number last read from
                get_active_journal or from a write response; the write applies only if it
                is still active.
            text: Literal string appended immediately after the active text; must be
                non-empty and the composed note must stay within the cap.
            revision_note: Optional reason stored on the new revision, at most 200 code
                points; not part of the note and not counted against the cap.

        Returns:
            journal_id, operation, previous_revision_number, character_limit,
            used_characters, remaining_characters, updated_at and the full new revision
            (number, text, count, content_sha256, accepted_at, note, state).
        """
        refusal = self._revision_conflict(expected_revision)
        if refusal is not None:
            return refusal
        if text is None:
            return _error("EMPTY_INPUT", "text must be a non-empty string.", "text")
        if not isinstance(text, str):
            return _error("INVALID_ARGUMENT", "text must be a string.", "text")
        if text == "":
            return _error("EMPTY_INPUT", "text must be a non-empty string.", "text")
        refusal = self._note_problem(revision_note)
        if refusal is not None:
            return refusal
        active = self._active_text()
        limit = self._limit()
        used = len(active)
        would_be = used + len(text)
        if would_be > limit:
            return _error(
                "CHARACTER_LIMIT_EXCEEDED",
                f"Appending {len(text)} characters to {used} used characters would reach "
                f"{would_be}, exceeding the {limit}-character limit by {would_be - limit}.",
                "text",
                character_limit=limit,
                used_characters=used,
                would_be_characters=would_be,
                over_by=would_be - limit,
            )
        return self._install("APPEND", active + text, revision_note)

    @tool
    def replace_journal_text(
        self,
        expected_revision: int,
        text: str,
        revision_note: Optional[str] = None,
    ) -> dict:
        """Replace the whole active journal text as one new immutable revision.

        The previous revision flips to SUPERSEDED and stays readable with its original
        text, count, hash and timestamp via get_journal_revision. Nothing is written when
        the body exceeds 2,500 code points, is empty or missing, or when
        expected_revision is stale: no revision is created and no number is consumed.
        Exactly 2,500 is accepted with 0 remaining. There is no draft storage and no
        rewrite of an already accepted revision.

        Args:
            expected_revision: The active_revision_number last read; the replacement
                applies only if it is still active.
            text: The complete new journal body, non-empty and at most 2,500 code points;
                peer codes and parameter values are carried as opaque characters.
            revision_note: Optional reason stored on the new revision, at most 200 code
                points; not counted against the cap.

        Returns:
            journal_id, operation, previous_revision_number, character_limit,
            used_characters, remaining_characters, updated_at and the full new revision
            (number, text, count, content_sha256, accepted_at, note, state).
        """
        refusal = self._revision_conflict(expected_revision)
        if refusal is not None:
            return refusal
        if text is None:
            return _error(
                "EMPTY_INPUT",
                "text must be the non-empty complete journal body.",
                "text",
            )
        if not isinstance(text, str):
            return _error("INVALID_ARGUMENT", "text must be a string.", "text")
        if text == "":
            return _error(
                "EMPTY_INPUT",
                "text must be the non-empty complete journal body; the note may not become empty.",
                "text",
            )
        refusal = self._note_problem(revision_note)
        if refusal is not None:
            return refusal
        active = self._active_text()
        limit = self._limit()
        would_be = len(text)
        if would_be > limit:
            return _error(
                "CHARACTER_LIMIT_EXCEEDED",
                f"Replacement text is {would_be} characters, exceeding the {limit}-character "
                f"limit by {would_be - limit}.",
                "text",
                character_limit=limit,
                used_characters=len(active),
                would_be_characters=would_be,
                over_by=would_be - limit,
            )
        return self._install("REPLACE", text, revision_note)

    @tool
    def remove_journal_block(
        self,
        expected_revision: int,
        exact_text: str,
        occurrence: Optional[int] = None,
        revision_note: Optional[str] = None,
    ) -> dict:
        """Delete one literal span from the active journal as one new immutable revision.

        Matching is literal and case- and whitespace-sensitive, with no regex and no
        index addressing: only the chosen occurrence is deleted and the surrounding text
        is preserved character for character, including whitespace and newlines. Removal
        only shortens the note, so the cap cannot be exceeded. A stale expected_revision,
        a span that does not occur, an ambiguous span, or a removal that would empty the
        note is refused with the journal byte-identical and no revision created.

        Args:
            expected_revision: The active_revision_number last read; the removal applies
                only if it is still active.
            exact_text: The literal span to delete, copied from the active text;
                non-empty and matched exactly.
            occurrence: 1-based occurrence to delete when the span appears more than
                once; omit it to require a unique match.
            revision_note: Optional reason stored on the new revision, at most 200 code
                points; not counted against the cap.

        Returns:
            journal_id, operation, previous_revision_number, character_limit,
            used_characters, remaining_characters, updated_at and the full new revision
            (number, text, count, content_sha256, accepted_at, note, state).
        """
        refusal = self._revision_conflict(expected_revision)
        if refusal is not None:
            return refusal
        if exact_text is None:
            return _error("EMPTY_INPUT", "exact_text must be a non-empty literal span.", "exact_text")
        if not isinstance(exact_text, str):
            return _error("INVALID_ARGUMENT", "exact_text must be a string.", "exact_text")
        if exact_text == "":
            return _error("EMPTY_INPUT", "exact_text must be a non-empty literal span.", "exact_text")
        if occurrence is not None:
            if isinstance(occurrence, bool) or not isinstance(occurrence, int):
                return _error(
                    "INVALID_ARGUMENT",
                    "occurrence must be an integer of at least 1.",
                    "occurrence",
                )
            if occurrence < 1:
                return _error("INVALID_ARGUMENT", "occurrence must be 1 or greater.", "occurrence")
        refusal = self._note_problem(revision_note)
        if refusal is not None:
            return refusal
        candidate, refusal = self._compose_remove(exact_text, occurrence)
        if refusal is not None:
            return refusal
        if candidate == "":
            return _error(
                "EMPTY_NOTE",
                "Removing that span would leave the journal empty; the note may not become empty.",
                "exact_text",
            )
        return self._install("REMOVE_BLOCK", candidate, revision_note)


TOOL_CLASS = NotebookDigest
