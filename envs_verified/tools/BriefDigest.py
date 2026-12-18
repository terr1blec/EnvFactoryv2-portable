"""BriefDigest - bounded case-brief editor for Penrose Arbitration Services.

Serves exactly one case, ARB-2026-014.  The member holds one active brief body
under a hard cap of 3,000 Unicode code points, reports used and remaining
capacity on every read and every accepted write, refuses any over-cap candidate
in full (no truncation, no partial update), and keeps every accepted revision as
immutable history distinct from current truth.  Capacity is counted on the
complete resulting text as Unicode scalar values: no NFC/NFD normalization, no
trimming, newlines preserved, stored exactly as submitted.
"""

from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

CASE_KEY = "ARB-2026-014"
CAP_CODE_POINTS = 3000
OPERATOR = "Noor Haddad"
OPENING_REVISION = 1
OPENING_ACCEPTED_AT = "2026-07-16T19:40:00Z"
OPENING_USED_CODE_POINTS = 2884
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"

# ---------------------------------------------------------------------------
# Opening fixture: the 2026-07-16 accepted brief, exactly 2884 code points.
# Plain English prose; presents W-04's backup-alarm statement as corroboration,
# carries W-03's pre-amendment signal wording dated 2026-06-10, keeps the four
# 2026-05-28 timeline anchors, and states H-1 and H-2.  It mentions no filing
# later than 2026-07-16.
# ---------------------------------------------------------------------------

_OPENING_PARAGRAPHS: List[str] = [
    (
        "Brief for grievance ARB-2026-014: Tessa Marlowe, track-equipment operator at "
        "Hollis Yard, against Tidewater Transit Authority, filed by Local 218. The "
        "grievance challenges the discipline issued on 2026-06-03 for the yard movement "
        "of 2026-05-28. Case manager: Noor Haddad, Penrose Arbitration Services, 400 "
        "Byrd Street, Richmond, Virginia."
    ),
    (
        "Critical timeline for 2026-05-28. At 14:05 the shift handover at Hollis Yard "
        "took place and Marlowe (W-01) received the yard radio and the movement "
        "authority from the outgoing operator. At 14:12 Marlowe moved locomotive set "
        "214 from track 6 to track 9 under hand signals from the yard crew. At 14:20 "
        "yard supervisor Renata Silvestri (W-03) contacted Marlowe by radio about the "
        "movement. At 14:35 the yard stopped work after the movement was reported to "
        "the dispatcher. These four anchors are the spine of this brief."
    ),
    (
        "Witness testimony. W-01 (Tessa Marlowe) places the movement instruction at "
        "the 14:05 handover. W-02 (Darnell Pike), the yard dispatcher, reports that "
        "the handover and the 14:12 movement call were logged on channel two. W-03 "
        "(Renata Silvestri), in her statement of 2026-06-10, describes a steady amber "
        "signal at 14:12 and contact with the operator at 14:20. W-04 (Bev Osei, "
        "contract cleaner) states that the backup alarm on unit 214 was sounding as "
        "it reversed at about 14:12. Her statement is cited as corroboration of the "
        "operator's account of the start time."
    ),
    (
        "Exhibits cited. E-02, Notice of discipline to T. Marlowe (2026-06-03, DISCIPLINE). "
        "E-04, Yard operating rule on movement clearance (2026-05-15, POLICY). "
        "E-07, Dispatcher shift roster (2026-05-28, RECORDING). E-09, Yard bulletin "
        "2026-04 on radio check-in (2026-04-02, POLICY, SAFETY). The rule and bulletin are "
        "background authorities predating the core window."
    ),
    (
        "Procedural background. Local 218 contests the discipline. The arbitration docket "
        "opened on 2026-06-05. The preliminary hearing H-1 was held on 2026-07-08 at "
        "10:00 EDT before arbitrator D. Okonkwo. The evidentiary hearing H-2 is calendared "
        "for 2026-07-22 at 09:30 EDT. The core window runs from 2026-05-28 through "
        "2026-06-30 and the filing window runs from 2026-07-13 through 2026-07-20."
    ),
    (
        "Administrative notes. The clerk confirmed that the hearing room, the "
        "interpreter request and the transcript order for H-2 are in place. Filing fee "
        "and transcript deposit receipts are held in the case index and are "
        "informational only."
    ),
]

_FILLER_SENTENCES: List[str] = [
    (
        "Copies of each docket entry are distributed to the parties and to the "
        "arbitrator, and no party has objected to the composition of the panel."
    ),
    (
        "The clerk's scheduling notes and the transcript correspondence are kept in the "
        "case index and add no fact beyond the anchors above."
    ),
    (
        "Fee and cost figures for this matter are informational only and are stated in "
        "United States dollars."
    ),
    (
        "Any further filing is entered by the clerk on the docket before it is folded "
        "into this brief."
    ),
]


def code_point_count(text: str) -> int:
    """Return the number of Unicode scalar values in ``text`` (the cap's metric)."""
    return len(text)


def _absorb_remainder(text: str, gap: int) -> str:
    """Widen existing word gaps by one space each so ``text`` reaches the target.

    The stored text keeps its closing sentence and full stop; only inter-word spacing
    grows, so the opening brief never ends mid-word and is never truncated.
    """
    if gap <= 0 or not text:
        return text
    space_positions = [index for index, character in enumerate(text) if character == " "]
    if not space_positions:
        return text
    if gap > len(space_positions):
        gap = len(space_positions)
    total = len(space_positions)
    widened = {space_positions[(step * total) // gap] for step in range(gap)}
    pieces: List[str] = []
    for index, character in enumerate(text):
        pieces.append(character)
        if index in widened:
            pieces.append(" ")
    return "".join(pieces)


def _build_opening_text() -> str:
    """Assemble the opening brief and pad it to exactly 2884 code points.

    Paragraphs are added whole or not at all, complete filler sentences are then
    appended while they fit, and any remaining code points are absorbed by widening
    word gaps. No sentence is ever cut, so the opening brief ends coherently.
    """
    target = OPENING_USED_CODE_POINTS
    paragraphs: List[str] = []
    used = 0
    for paragraph in _OPENING_PARAGRAPHS:
        addition = code_point_count(paragraph) + (2 if paragraphs else 0)
        if used + addition > target:
            break
        paragraphs.append(paragraph)
        used += addition
    text = "\n\n".join(paragraphs)

    index = 0
    while True:
        sentence = _FILLER_SENTENCES[index % len(_FILLER_SENTENCES)]
        addition = code_point_count(sentence) + 1
        if code_point_count(text) + addition > target:
            break
        text = text + " " + sentence
        index += 1

    return _absorb_remainder(text, target - code_point_count(text))


OPENING_TEXT = _build_opening_text()


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------


class CaseBrief(BaseModel):
    """The single active case brief for ARB-2026-014 (current truth only)."""

    case_key: Literal["ARB-2026-014"] = Field(
        default=CASE_KEY,
        description="Shared case key; the only case this member serves.",
    )
    cap_code_points: Literal[3000] = Field(
        default=CAP_CODE_POINTS,
        description="Hard limit in Unicode code points; never settable by any tool.",
    )
    active_revision: int = Field(
        default=OPENING_REVISION,
        ge=1,
        description="Revision number whose text is current truth.",
    )
    text: str = Field(
        default=OPENING_TEXT,
        description="Whole active brief body, stored exactly as submitted.",
    )
    last_accepted_at: str = Field(
        default=OPENING_ACCEPTED_AT,
        description="UTC instant at which the active revision was accepted.",
    )
    last_accepted_by: str = Field(
        default=OPERATOR,
        description="Display name of the operator who accepted the active revision.",
    )


class BriefRevision(BaseModel):
    """One immutable accepted snapshot of the brief."""

    revision: int = Field(ge=1, description="Strictly increasing revision number.")
    case_key: Literal["ARB-2026-014"] = Field(description="Shared case key.")
    text: str = Field(description="Full accepted text of this revision.")
    used_code_points: int = Field(ge=0, description="Code points used, as measured at acceptance.")
    remaining_code_points: int = Field(ge=0, description="Code points remaining under the cap at acceptance.")
    mode: Literal["REPLACE", "APPEND"] = Field(description="Operation that produced this revision.")
    appended_code_points: Optional[int] = Field(
        default=None,
        ge=1,
        description="Code points of the appended fragment; APPEND revisions only.",
    )
    accepted_at: str = Field(description="UTC instant at which this revision was accepted.")
    accepted_by: str = Field(description="Display name of the accepting operator.")
    predecessor_revision: Optional[int] = Field(
        default=None,
        ge=1,
        description="Revision this one superseded; null only for the opening revision.",
    )

    @model_validator(mode="after")
    def _check_capacity(self) -> "BriefRevision":
        measured = code_point_count(self.text)
        if self.used_code_points != measured:
            raise ValueError(
                f"revision {self.revision} used_code_points {self.used_code_points} "
                f"does not equal the {measured} code points of its text."
            )
        if self.remaining_code_points != CAP_CODE_POINTS - measured:
            raise ValueError(
                f"revision {self.revision} remaining_code_points "
                f"{self.remaining_code_points} must be {CAP_CODE_POINTS - measured} "
                f"for its {measured} code points."
            )
        if self.mode == "APPEND" and self.appended_code_points is None:
            raise ValueError(
                f"revision {self.revision} is APPEND and must record appended_code_points."
            )
        if self.mode == "REPLACE" and self.appended_code_points is not None:
            raise ValueError(
                f"revision {self.revision} is REPLACE and must not record appended_code_points."
            )
        return self


def _opening_revisions() -> Dict[str, BriefRevision]:
    used = code_point_count(OPENING_TEXT)
    row = BriefRevision(
        revision=OPENING_REVISION,
        case_key=CASE_KEY,
        text=OPENING_TEXT,
        used_code_points=used,
        remaining_code_points=CAP_CODE_POINTS - used,
        mode="REPLACE",
        appended_code_points=None,
        accepted_at=OPENING_ACCEPTED_AT,
        accepted_by=OPERATOR,
        predecessor_revision=None,
    )
    return {str(OPENING_REVISION): row}


class BriefDigestState(BaseModel):
    """Complete state of the member: active brief plus immutable revision history."""

    current_time: str = Field(
        default=OPENING_INSTANT,
        description="Runtime clock, ISO-8601 UTC; new revisions are stamped with it.",
    )
    case: CaseBrief = Field(
        default_factory=CaseBrief,
        description="The single active case brief.",
    )
    revisions: Dict[str, BriefRevision] = Field(
        default_factory=_opening_revisions,
        description="Immutable accepted revisions, keyed by their decimal revision number.",
    )

    @model_validator(mode="after")
    def _check_history(self) -> "BriefDigestState":
        revisions = self.revisions
        if not revisions:
            raise ValueError(
                "revisions is empty; the opening revision must always be present."
            )
        active = self.case.active_revision
        available = sorted(int(key) for key in revisions)
        if str(active) not in revisions:
            raise ValueError(
                f"case.active_revision {active} has no row in revisions; available "
                f"revision numbers are {available}."
            )
        for key, row in revisions.items():
            if key != str(row.revision):
                raise ValueError(
                    f"revisions key {key!r} does not match its revision field "
                    f"{row.revision}; store each row under its revision number."
                )
            if row.case_key != CASE_KEY:
                raise ValueError(
                    f"revision {row.revision} case_key {row.case_key!r} must be {CASE_KEY!r}."
                )
            if row.revision > 1:
                if row.predecessor_revision != row.revision - 1:
                    raise ValueError(
                        f"revision {row.revision} predecessor_revision "
                        f"{row.predecessor_revision} must be {row.revision - 1}."
                    )
                if str(row.predecessor_revision) not in revisions:
                    raise ValueError(
                        f"revision {row.revision} names a missing predecessor "
                        f"{row.predecessor_revision}; available revision numbers are {available}."
                    )
            elif row.predecessor_revision is not None:
                raise ValueError(
                    f"revision {row.revision} is the opening revision and must have "
                    "predecessor_revision null."
                )
        newest = max(available)
        if active != newest:
            raise ValueError(
                f"case.active_revision {active} must be the newest revision {newest}."
            )
        if revisions[str(active)].text != self.case.text:
            raise ValueError(
                "case.text must equal the text of the active revision "
                f"{active}; land a new revision instead of editing active text."
            )
        return self


DATABASE_SCHEMA = [CaseBrief, BriefRevision, BriefDigestState]


AUTHORING_POLICY = {
    "seed": ["/case/text", "/case/last_accepted_at", "/revisions"],
    "advance": [],
    "protected": [
        "/case/case_key",
        "/case/cap_code_points",
        "/case/active_revision",
        "/case/last_accepted_by",
        "/current_time",
        "/revisions/*/revision",
        "/revisions/*/case_key",
        "/revisions/*/accepted_at",
        "/revisions/*/accepted_by",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants of an authored state (host owns paths and clock)."""
    case = after.get("case") or {}
    revisions = after.get("revisions") or {}
    if case.get("case_key") != CASE_KEY:
        raise ValueError(
            f"case.case_key must be {CASE_KEY!r}; accepted value: {CASE_KEY!r}."
        )
    if case.get("cap_code_points") != CAP_CODE_POINTS:
        raise ValueError(
            f"case.cap_code_points must stay {CAP_CODE_POINTS}; the hard limit is not "
            "authorable."
        )
    if not revisions:
        raise ValueError(
            "revisions must contain at least the opening revision "
            f"{OPENING_REVISION}; the brief always has one accepted revision."
        )
    for key, row in revisions.items():
        if key != str(row.get("revision")):
            raise ValueError(
                f"revisions[{key!r}].revision is {row.get('revision')}; store each "
                "revision under its own revision number."
            )
        measured = code_point_count(row.get("text") or "")
        if row.get("used_code_points") != measured:
            raise ValueError(
                f"revisions[{key!r}].used_code_points is {row.get('used_code_points')} "
                f"but its text is {measured} code points; accepted value: {measured}."
            )
        if row.get("remaining_code_points") != CAP_CODE_POINTS - measured:
            raise ValueError(
                f"revisions[{key!r}].remaining_code_points is "
                f"{row.get('remaining_code_points')}; accepted value: "
                f"{CAP_CODE_POINTS - measured}."
            )
        if measured > CAP_CODE_POINTS:
            raise ValueError(
                f"revisions[{key!r}] holds {measured} code points, over the "
                f"{CAP_CODE_POINTS} cap; accepted maximum: {CAP_CODE_POINTS}."
            )
        predecessor = row.get("predecessor_revision")
        if row.get("revision") == OPENING_REVISION:
            if predecessor is not None:
                raise ValueError(
                    f"revisions[{key!r}].predecessor_revision must be null for the "
                    "opening revision."
                )
        else:
            if predecessor != row.get("revision", 0) - 1:
                raise ValueError(
                    f"revisions[{key!r}].predecessor_revision is {predecessor}; "
                    f"accepted value: {(row.get('revision') or 0) - 1}."
                )
            if str(predecessor) not in revisions:
                raise ValueError(
                    f"revisions[{key!r}].predecessor_revision {predecessor} has no row "
                    "in revisions; write the chain without gaps."
                )
    active = case.get("active_revision")
    if str(active) not in revisions:
        raise ValueError(
            f"case.active_revision {active} has no row in revisions; accepted values: "
            f"{sorted(int(k) for k in revisions)}."
        )
    if active != max(int(k) for k in revisions):
        raise ValueError(
            f"case.active_revision {active} must be the newest revision "
            f"{max(int(k) for k in revisions)}."
        )
    if revisions[str(active)].get("text") != case.get("text"):
        raise ValueError(
            f"case.text must equal revisions[{str(active)!r}].text, the active "
            "revision; correct the brief by landing a new revision."
        )
    if mode == "advance":
        if revisions != (before.get("revisions") or {}) or case.get("text") != (
            before.get("case") or {}
        ).get("text"):
            raise ValueError(
                "Advance cannot rewrite brief text or revision history; those change "
                "only through replace_brief or append_to_brief."
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class BriefDigest:
    """Bounded case-brief editor for Penrose case ARB-2026-014."""

    def __init__(self, config: dict) -> None:
        self.config = BriefDigestState(**config)

    # -- shared helpers -----------------------------------------------------

    def _active_revision(self) -> BriefRevision:
        return self.config.revisions[str(self.config.case.active_revision)]

    def _capacity(self, text: str) -> Dict[str, int]:
        used = code_point_count(text)
        return {
            "cap_code_points": CAP_CODE_POINTS,
            "used_code_points": used,
            "remaining_code_points": CAP_CODE_POINTS - used,
        }

    def _current_capacity(self) -> Dict[str, int]:
        return self._capacity(self.config.case.text)

    def _brief_payload(self) -> dict:
        case = self.config.case
        active = self._active_revision()
        payload = {
            "success": True,
            "case_key": case.case_key,
            "active_revision": case.active_revision,
            "text": case.text,
        }
        payload.update(self._capacity(case.text))
        payload.update(
            {
                "last_accepted_at": case.last_accepted_at,
                "last_accepted_by": case.last_accepted_by,
                "mode": active.mode,
                "predecessor_revision": active.predecessor_revision,
                "revision_count": len(self.config.revisions),
            }
        )
        return payload

    def _revision_metadata(self, row: BriefRevision) -> dict:
        return {
            "revision": row.revision,
            "case_key": row.case_key,
            "mode": row.mode,
            "used_code_points": row.used_code_points,
            "remaining_code_points": row.remaining_code_points,
            "appended_code_points": row.appended_code_points,
            "accepted_at": row.accepted_at,
            "accepted_by": row.accepted_by,
            "predecessor_revision": row.predecessor_revision,
            "is_active": row.revision == self.config.case.active_revision,
        }

    def _revision_snapshot(self, row: BriefRevision) -> dict:
        payload = self._revision_metadata(row)
        payload.update(
            {
                "success": True,
                "cap_code_points": CAP_CODE_POINTS,
                "text": row.text,
            }
        )
        return payload

    def _refusal(self, code: str, message: str, **details) -> dict:
        payload = {
            "success": False,
            "error": code,
            "code": code,
            "message": message,
        }
        payload.update(details)
        payload.update(self._current_capacity())
        # This member holds exactly one resource, ARB-2026-014; the value a caller
        # supplied is reported as requested_case_key and never overwrites it.
        payload.update({"case_key": CASE_KEY, "text_unchanged": True})
        return payload

    def _check_case_key(self, case_key: Optional[str]) -> None:
        if case_key is None:
            return
        if not isinstance(case_key, str):
            raise _Refused(
                "UNKNOWN_CASE",
                f"case_key must be the string {CASE_KEY!r}; nothing was written.",
                requested_case_key=case_key,
            )
        if case_key != CASE_KEY:
            raise _Refused(
                "UNKNOWN_CASE",
                f"This member serves only {CASE_KEY}; it holds no brief for "
                f"{case_key!r}. Nothing was written.",
                requested_case_key=case_key,
            )

    def _check_text(self, value, field_name: str) -> str:
        if isinstance(value, bool) or not isinstance(value, str):
            raise _Refused(
                "INVALID_TEXT",
                f"{field_name} must be a JSON string of Unicode text; nothing was "
                "written.",
            )
        if value == "":
            raise _Refused(
                "INVALID_TEXT",
                f"{field_name} must not be empty; a blank brief is refused in full and "
                "the active revision is untouched.",
            )
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise _Refused(
                "INVALID_TEXT",
                f"{field_name} contains an unpaired surrogate, which is not a Unicode "
                "scalar value and cannot be counted or stored.",
            )
        return value

    def _check_expected_revision(self, expected_revision) -> int:
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int):
            raise _Refused(
                "REVISION_CONFLICT",
                "expected_revision must be an integer revision number measured against "
                f"the active brief; the current active revision is "
                f"{self.config.case.active_revision}.",
                current_revision=self.config.case.active_revision,
            )
        if expected_revision != self.config.case.active_revision:
            raise _Refused(
                "REVISION_CONFLICT",
                f"expected_revision {expected_revision} is not the active revision; the "
                f"brief is at revision {self.config.case.active_revision}. Nothing was "
                "written: re-read the active brief and re-measure.",
                current_revision=self.config.case.active_revision,
                expected_revision=expected_revision,
            )
        return expected_revision

    def _commit(
        self,
        mode: str,
        candidate_text: str,
        appended_code_points: Optional[int],
    ) -> dict:
        case = self.config.case
        used = code_point_count(candidate_text)
        if used > CAP_CODE_POINTS:
            raise _Refused(
                "BRIEF_LIMIT_EXCEEDED",
                f"The resulting brief would hold {used} code points, over the "
                f"{CAP_CODE_POINTS} cap by {used - CAP_CODE_POINTS}; refused in full "
                "with no truncation and no partial update.",
                candidate_code_points=used,
                over_by_code_points=used - CAP_CODE_POINTS,
                current_revision=case.active_revision,
            )
        previous = case.active_revision
        new_revision = previous + 1
        row = BriefRevision(
            revision=new_revision,
            case_key=CASE_KEY,
            text=candidate_text,
            used_code_points=used,
            remaining_code_points=CAP_CODE_POINTS - used,
            mode=mode,
            appended_code_points=appended_code_points,
            accepted_at=self.config.current_time,
            accepted_by=OPERATOR,
            predecessor_revision=previous,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.case.text = candidate_text
        candidate.case.active_revision = new_revision
        candidate.case.last_accepted_at = self.config.current_time
        candidate.case.last_accepted_by = OPERATOR
        candidate.revisions[str(new_revision)] = row
        try:
            validated = BriefDigestState.model_validate(candidate.model_dump())
        except ValueError as exc:
            raise _Refused(
                "STATE_INVALID",
                f"The resulting state would be inconsistent ({exc}); nothing was written.",
                current_revision=case.active_revision,
            )
        self.config = validated
        payload = {
            "success": True,
            "case_key": CASE_KEY,
            "active_revision": new_revision,
            "revision": new_revision,
            "mode": mode,
            "superseded_revision": previous,
        }
        payload.update(self._capacity(candidate_text))
        payload.update(
            {
                "candidate_code_points": used,
                "accepted_at": self.config.case.last_accepted_at,
                "accepted_by": self.config.case.last_accepted_by,
                "text_unchanged": False,
            }
        )
        if appended_code_points is not None:
            payload["appended_code_points"] = appended_code_points
        return payload

    # -- public tools -------------------------------------------------------

    @tool
    def read_brief(self) -> dict:
        """Read the active case brief for ARB-2026-014 with exact capacity.

        Returns the whole active text exactly as stored (no normalization, no
        trimming, newlines preserved), the revision that is current truth, the hard
        cap in Unicode code points, and the used and remaining code points measured
        from that stored text. Superseded text is never returned here; use
        list_revisions and read_revision for history. This call never mutates state.

        Returns:
            A dict carrying success, case_key, active_revision, text, cap_code_points,
            used_code_points, remaining_code_points, last_accepted_at,
            last_accepted_by, mode (REPLACE or APPEND for this revision),
            predecessor_revision and revision_count.
        """
        return self._brief_payload()

    @tool
    def measure_candidate(
        self,
        mode: Literal["REPLACE", "APPEND"],
        text: str,
    ) -> dict:
        """Measure a candidate brief against the cap without writing anything.

        The same code-point metric used by replace_brief and append_to_brief is
        applied to the complete resulting text, so a rehearsed count and an accepted
        count always agree. Nothing is stored: a measured candidate leaves no trace
        and no revision.

        Args:
            mode: REPLACE measures text as the whole new brief; APPEND measures the
                active text concatenated verbatim (no separator, space or newline is
                inserted) with text.
            text: The candidate brief body or the appended fragment; any Unicode
                scalar values, counted and stored exactly as submitted.

        Returns:
            A dict with success, case_key, mode, candidate_code_points,
            projected_remaining_code_points (negative when it would overflow),
            over_by_code_points, would_accept, current_revision, and the current
            cap_code_points, used_code_points and remaining_code_points.
        """
        try:
            if mode not in ("REPLACE", "APPEND"):
                raise _Refused(
                    "INVALID_TEXT",
                    "mode must be REPLACE (measure a whole new brief) or APPEND "
                    "(measure an appended fragment); nothing was measured or written.",
                )
            fragment = self._check_text(text, "text")
            active_text = self.config.case.text
            candidate_text = fragment if mode == "REPLACE" else active_text + fragment
            used = code_point_count(candidate_text)
            payload = {
                "success": True,
                "case_key": CASE_KEY,
                "mode": mode,
                "candidate_code_points": used,
                "projected_used_code_points": used,
                "projected_remaining_code_points": CAP_CODE_POINTS - used,
                "over_by_code_points": max(0, used - CAP_CODE_POINTS),
                "would_accept": used <= CAP_CODE_POINTS,
                "current_revision": self.config.case.active_revision,
                "appended_code_points": (
                    code_point_count(fragment) if mode == "APPEND" else None
                ),
            }
            payload.update(self._current_capacity())
            return payload
        except _Refused as exc:
            return self._refusal(exc.code, exc.message, **exc.details)

    @tool
    def replace_brief(
        self,
        text: str,
        expected_revision: int,
        case_key: Optional[str] = None,
    ) -> dict:
        """Replace the whole brief in one atomic, revision-pinned write.

        The complete resulting text is measured before anything is installed. On
        success exactly one immutable revision is appended and becomes current truth;
        the superseded revision stays readable as history. Any refusal leaves the
        active revision, its text and its counts exactly as they were.

        Args:
            text: The full new brief body, any Unicode scalar values, stored exactly as
                submitted (no trimming, no normalization); empty text is refused.
            expected_revision: The active_revision value read or measured against; a
                stale value is refused rather than merged or force-applied.
            case_key: Optional case identifier; defaults to ARB-2026-014, the only case
                this member serves.

        Returns:
            On acceptance, a dict with success true, revision and active_revision (the
            new number), superseded_revision, mode, cap_code_points,
            used_code_points, remaining_code_points (0 is legal), accepted_at and
            accepted_by. On refusal, success false, a code, a message, the candidate
            count and overage where relevant, and the unchanged current counts.
        """
        try:
            self._check_case_key(case_key)
            replacement = self._check_text(text, "text")
            self._check_expected_revision(expected_revision)
            return self._commit("REPLACE", replacement, None)
        except _Refused as exc:
            return self._refusal(exc.code, exc.message, **exc.details)

    @tool
    def append_to_brief(
        self,
        append_text: str,
        expected_revision: int,
        case_key: Optional[str] = None,
    ) -> dict:
        """Append a fragment to the brief in one atomic, revision-pinned write.

        The stored result is exactly the active text followed by append_text with no
        inserted separator, space or newline, so supply any leading space or newline
        yourself; the whole result is then measured against the cap. On success one
        immutable APPEND revision is appended and becomes current truth.

        Args:
            append_text: The fragment to concatenate verbatim; any Unicode scalar
                values; empty text is refused rather than creating a no-op revision.
            expected_revision: The active_revision value read or measured against; a
                stale value is refused and changes nothing.
            case_key: Optional case identifier; defaults to ARB-2026-014, the only case
                this member serves.

        Returns:
            On acceptance, a dict with success true, revision and active_revision (the
            new number), superseded_revision, mode APPEND, appended_code_points,
            cap_code_points, used_code_points, remaining_code_points, accepted_at and
            accepted_by. On refusal, success false with a code, a message and the
            unchanged current counts.
        """
        try:
            self._check_case_key(case_key)
            fragment = self._check_text(append_text, "append_text")
            self._check_expected_revision(expected_revision)
            return self._commit(
                "APPEND",
                self.config.case.text + fragment,
                code_point_count(fragment),
            )
        except _Refused as exc:
            return self._refusal(exc.code, exc.message, **exc.details)

    @tool
    def list_revisions(
        self,
        limit: int = 10,
        before_revision: Optional[int] = None,
    ) -> dict:
        """List accepted revisions newest first, as a metadata-only history index.

        Each page holds metadata and the counts recorded at acceptance but no text
        bodies, so a reader can locate a superseded revision and then open it with
        read_revision. This call never mutates state.

        Args:
            limit: Page size, 1 to 50; defaults to 10.
            before_revision: Optional cursor; pass the next_before_revision value from
                the previous page to continue with older revisions only.

        Returns:
            A dict with success, case_key, active_revision, cap_code_points,
            used_code_points, remaining_code_points, the page of revisions (revision,
            mode, used_code_points, remaining_code_points, appended_code_points,
            accepted_at, accepted_by, predecessor_revision, is_active), count, and
            next_before_revision (null when the history is exhausted).
        """
        try:
            if isinstance(limit, bool) or not isinstance(limit, int):
                raise _Refused(
                    "INVALID_ARGUMENT",
                    "limit must be an integer page size between 1 and 50.",
                )
            if limit < 1 or limit > 50:
                raise _Refused(
                    "INVALID_ARGUMENT",
                    f"limit {limit} is outside the accepted range 1 to 50.",
                )
            if before_revision is not None:
                if isinstance(before_revision, bool) or not isinstance(
                    before_revision, int
                ):
                    raise _Refused(
                        "INVALID_ARGUMENT",
                        "before_revision must be an integer revision number or null.",
                    )
                if before_revision < 1:
                    raise _Refused(
                        "INVALID_ARGUMENT",
                        f"before_revision {before_revision} is outside the accepted "
                        "range, which starts at 1.",
                    )
            rows = sorted(
                self.config.revisions.values(),
                key=lambda row: row.revision,
                reverse=True,
            )
            if before_revision is not None:
                rows = [row for row in rows if row.revision < before_revision]
            page = rows[:limit]
            payload = {
                "success": True,
                "case_key": CASE_KEY,
                "active_revision": self.config.case.active_revision,
                "revisions": [self._revision_metadata(row) for row in page],
                "count": len(page),
                "limit": limit,
                "next_before_revision": (
                    page[-1].revision if len(rows) > len(page) and page else None
                ),
            }
            payload.update(self._current_capacity())
            return payload
        except _Refused as exc:
            return self._refusal(exc.code, exc.message, **exc.details)

    @tool
    def read_revision(self, revision: int) -> dict:
        """Read one accepted revision snapshot, including its full text.

        Use this to re-read the exact text and acceptance counts of any revision,
        including a superseded one, and to compare it with the active brief. A known
        wrong accepted text is retired by landing a further replace_brief or
        append_to_brief, never by editing or deleting history. Never mutates state.

        Args:
            revision: The revision number to open, as listed by list_revisions.

        Returns:
            A dict with success, case_key, revision, text, is_active (true only for
            the current truth), mode, appended_code_points, cap_code_points,
            used_code_points and remaining_code_points as recorded at acceptance,
            accepted_at, accepted_by and predecessor_revision.
        """
        try:
            if isinstance(revision, bool) or not isinstance(revision, int):
                raise _Refused(
                    "UNKNOWN_REVISION",
                    "revision must be an integer revision number; available revision "
                    f"numbers are {sorted(int(k) for k in self.config.revisions)}.",
                )
            row = self.config.revisions.get(str(revision))
            if row is None:
                available = sorted(int(k) for k in self.config.revisions)
                raise _Refused(
                    "UNKNOWN_REVISION",
                    f"revision {revision} does not exist; available revision numbers "
                    f"are {available[0]} through {available[-1]}.",
                    requested_revision=revision,
                    available_revisions=available,
                )
            return self._revision_snapshot(row)
        except _Refused as exc:
            return self._refusal(exc.code, exc.message, **exc.details)


class _Refused(Exception):
    """Internal carrier for a controlled refusal."""

    def __init__(self, code: str, message: str, **details) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


TOOL_CLASS = BriefDigest
