"""CareDigest: the capped follow-up summary console at Ridgeway Community Clinic.

One fictional document (Nora Whitfield, spring 2026 follow-up) made of addressable
text blocks in an ``active`` section (current truth) and a ``history`` section
(dated statements about earlier changes).  The whole body is capped at 2,500
Unicode code points and every write is accepted or refused as a single unit.
"""

from datetime import date, datetime
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator

from src.utils.decorator import tool

CHARACTER_LIMIT = 2500
UNSET_METADATA = "__retain_current__"
DUPLICATE_MIN_LENGTH = 40

FACT_STATES = ("Active", "Amended", "Withdrawn")
FOLLOW_UP_OUTCOMES = ("Completed", "Rescheduled", "Not attended")
LINE_STATUSES = ("Continued", "Amended", "Withdrawn")


def _bad_date(value: str) -> None:
    raise ValueError(
        f"{value!r} is not a zero-padded ISO calendar date in the form YYYY-MM-DD"
    )


def parse_iso_date(value: str) -> date:
    """Parse an ISO calendar date and require it to serialize back exactly."""
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        _bad_date(value)
    return parsed


def clinic_date_of(instant: str, time_zone: str) -> date:
    """Return the clinic calendar date of an ISO instant in the clinic time zone."""
    parsed = datetime.fromisoformat(instant)
    try:
        from zoneinfo import ZoneInfo

        parsed = parsed.astimezone(ZoneInfo(time_zone))
    except Exception:  # pragma: no cover - only when tz data is unavailable
        pass
    return parsed.date()


def _refusal(code: str, message: str, field: Optional[str] = None, details: Optional[dict] = None) -> dict:
    error: dict = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    if details is not None:
        error["details"] = details
    return {"success": False, "error": error}


def _normalize_text(value: str) -> str:
    return " ".join(value.split()).lower()


class TextBlock(BaseModel):
    """One addressable unit of summary text."""

    block_id: str = Field(description="Opaque local block identifier, stable for the life of the block.")
    section: Literal["active", "history"] = Field(
        description="active for current truth, history for dated change statements."
    )
    order: int = Field(ge=1, description="Display sequence within its section; gaps are allowed after removal.")
    text: str = Field(
        min_length=1,
        description="Exact stored text with no system-added separators, formatting or timestamps.",
    )
    subject_key_label: Optional[str] = Field(
        default=None,
        description="Optional open key label (for example amlodipine) used only for conformance matching.",
    )
    effective_date: Optional[str] = Field(
        default=None,
        description="Optional ISO calendar date YYYY-MM-DD for the dated statement; null when no single date applies.",
    )

    @field_validator("text")
    @classmethod
    def _text_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError(
                "block text must keep at least one non-whitespace character; accepted values are "
                "any verbatim transcription that is not empty or whitespace-only"
            )
        return value

    @field_validator("subject_key_label")
    @classmethod
    def _label_not_blank(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not value.strip():
            raise ValueError(
                "subject_key_label must be non-blank when present; accepted values are an open key "
                "label such as amlodipine or null for an unlabeled block"
            )
        return value

    @field_validator("effective_date")
    @classmethod
    def _date_shape(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        parse_iso_date(value)
        return value


_OPENING_BLOCKS: List[dict] = [
    {
        "block_id": "blk_act_metformin",
        "section": "active",
        "order": 1,
        "text": "Metformin 500 mg twice daily with meals; unchanged since 2026-03-01.",
        "subject_key_label": "metformin",
        "effective_date": "2026-03-01",
    },
    {
        "block_id": "blk_act_amlodipine",
        "section": "active",
        "order": 2,
        "text": "Amlodipine 5 mg daily as of the May visit.",
        "subject_key_label": "amlodipine",
        "effective_date": "2026-05-06",
    },
    {
        "block_id": "blk_act_omeprazole",
        "section": "active",
        "order": 3,
        "text": "Omeprazole 20 mg daily (May list).",
        "subject_key_label": "omeprazole",
        "effective_date": "2026-05-06",
    },
    {
        "block_id": "blk_act_penicillin",
        "section": "active",
        "order": 4,
        "text": "Penicillin allergy: rash; note reworded 2026-07-08.",
        "subject_key_label": "penicillin allergy",
        "effective_date": "2026-07-08",
    },
    {
        "block_id": "blk_act_fu_0408",
        "section": "active",
        "order": 5,
        "text": "2026-04-08 follow-up Completed.",
        "subject_key_label": None,
        "effective_date": "2026-04-08",
    },
    {
        "block_id": "blk_act_fu_0506",
        "section": "active",
        "order": 6,
        "text": "2026-05-06 follow-up Completed.",
        "subject_key_label": None,
        "effective_date": "2026-05-06",
    },
    {
        "block_id": "blk_act_fu_0610",
        "section": "active",
        "order": 7,
        "text": "2026-06-10 follow-up: outcome pending reconciliation.",
        "subject_key_label": None,
        "effective_date": "2026-06-10",
    },
    {
        "block_id": "blk_act_plan_dup",
        "section": "active",
        "order": 8,
        "text": "Follow-up plan reviewed with patient at every visit.",
        "subject_key_label": None,
        "effective_date": None,
    },
    {
        "block_id": "blk_hist_para_a",
        "section": "history",
        "order": 1,
        "text": "May clinical note: patient tolerated the prior medication list; the May summary retained the original 5 mg daily amlodipine entry unchanged.",
        "subject_key_label": None,
        "effective_date": "2026-05-06",
    },
    {
        "block_id": "blk_hist_para_b",
        "section": "history",
        "order": 2,
        "text": "May clinical note: patient tolerated the prior medication list; the May summary retained the original 5 mg daily amlodipine entry unchanged.",
        "subject_key_label": None,
        "effective_date": "2026-05-06",
    },
    {
        "block_id": "blk_hist_plan_dup",
        "section": "history",
        "order": 3,
        "text": "Follow-up plan reviewed with patient at every visit.",
        "subject_key_label": None,
        "effective_date": None,
    },
    {
        "block_id": "blk_hist_apr",
        "section": "history",
        "order": 4,
        "text": "April 8 follow-up note: Nora Whitfield attended the spring follow-up visit at Ridgeway Community Clinic. The medication list reviewed that day included metformin, amlodipine 5 mg daily, and omeprazole. No allergy changes were recorded. The follow-up outcome was Completed, and the prescription lines for April were reconciled during the same visit.",
        "subject_key_label": None,
        "effective_date": "2026-04-08",
    },
    {
        "block_id": "blk_hist_may",
        "section": "history",
        "order": 5,
        "text": "May 6 follow-up note: The May visit confirmed the same medication list and allergy entries. Amlodipine remained at 5 mg daily, and omeprazole remained listed at that time. The follow-up outcome was Completed. The May reconciliation was completed and should remain unchanged.",
        "subject_key_label": None,
        "effective_date": "2026-05-06",
    },
    {
        "block_id": "blk_hist_jun",
        "section": "history",
        "order": 6,
        "text": "June 10 follow-up note: The June visit printout still displayed amlodipine 5 mg daily. The clinical data steward later amended the keyed value to 10 mg per day effective 2026-06-10. The June follow-up outcome remained pending reconciliation, and the stale printout was flagged rather than edited in this summary.",
        "subject_key_label": None,
        "effective_date": "2026-06-10",
    },
    {
        "block_id": "blk_hist_jul",
        "section": "history",
        "order": 7,
        "text": "Working note: The May visit reviewed the prior medication list and allergy entries. The June printout still remained in the record as a stale source while the current keyed facts supplied the operative values. The May prescription lines were reconciled and the May follow-up outcome was Completed. July is not reconciled.",
        "subject_key_label": None,
        "effective_date": None,
    },
    {
        "block_id": "blk_hist_admin",
        "section": "history",
        "order": 8,
        "text": "Administrative note: The summary was maintained by the clinic records coordinator for the spring 2026 follow-up episode. Earlier values remain readable in CareFacts history. No medical advice is included in this record.",
        "subject_key_label": None,
        "effective_date": None,
    },
    {
        "block_id": "blk_hist_close",
        "section": "history",
        "order": 9,
        "text": "Episode close-out: The spring 2026 follow-up episode covered visits from 2026-03-01 through 2026-07-15. The coordinator aligned this summary with keyed facts and reconciled lines. All entries are fictional transcriptions; no medical advice is included. The saved summary transcribes supplied records.",
        "subject_key_label": None,
        "effective_date": "2026-07-15",
    },
]


def _opening_blocks() -> Dict[str, TextBlock]:
    return {item["block_id"]: TextBlock(**item) for item in _OPENING_BLOCKS}


def _allocate_block_id(blocks: Dict[str, TextBlock], revision: int, order: int) -> str:
    base = f"blk_{revision}_{order}"
    candidate = base
    suffix = 2
    while candidate in blocks:
        candidate = f"{base}_{suffix}"
        suffix += 1
    return candidate


class CareDigestState(BaseModel):
    """Complete CareDigest state: the single capped summary document and its blocks."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="ISO-8601 instant the console is working at; owned by the runtime.",
    )
    time_zone: str = Field(
        default="America/Los_Angeles",
        description="Clinic time zone used to decide whether a written effective date is still in the future.",
    )
    document_id: str = Field(
        default="sum_whitfield_spring2026",
        description="Stable local identifier of the single Whitfield spring 2026 summary document.",
    )
    patient_display_name: str = Field(
        default="Nora Whitfield", description="Fixed chart identity echoed on every read and check."
    )
    episode_label: str = Field(
        default="spring 2026 follow-up", description="Fixed episode label for the chart identity."
    )
    episode_start: str = Field(
        default="2026-03-01", description="Fixed episode start date in ISO calendar form."
    )
    episode_end: str = Field(
        default="2026-07-15", description="Fixed episode end date in ISO calendar form."
    )
    clinic: str = Field(
        default="Ridgeway Community Clinic", description="Fixed clinic name; Portland, Oregon, USA."
    )
    character_limit: Literal[2500] = Field(
        default=CHARACTER_LIMIT,
        description="Fixed hard cap of 2,500 Unicode code points; not operator-settable.",
    )
    revision: int = Field(
        default=7,
        ge=0,
        description="Monotonic document revision; incremented exactly once by each accepted write.",
    )
    last_written_at: str = Field(
        default="2026-07-08T17:30:00+00:00",
        description="ISO-8601 instant of the last accepted write.",
    )
    last_written_by_role: str = Field(
        default="clinic records coordinator",
        description="Fixed display value of the writing role; not a permission selector.",
    )
    blocks: Dict[str, TextBlock] = Field(
        default_factory=_opening_blocks,
        description="All summary blocks keyed by block_id, active and history together.",
    )

    @field_validator("current_time")
    @classmethod
    def _instant_shape(cls, value: str) -> str:
        datetime.fromisoformat(value)
        return value

    @field_validator("episode_start", "episode_end", "last_written_at")
    @classmethod
    def _date_or_instant_shape(cls, value: str) -> str:
        try:
            parse_iso_date(value)
        except ValueError:
            datetime.fromisoformat(value)
        return value


DATABASE_SCHEMA = [TextBlock, CareDigestState]


AUTHORING_POLICY = {
    "seed": ["/blocks"],
    "advance": [],
    "protected": [
        "/current_time",
        "/time_zone",
        "/document_id",
        "/patient_display_name",
        "/episode_label",
        "/episode_start",
        "/episode_end",
        "/clinic",
        "/character_limit",
        "/revision",
        "/last_written_at",
        "/last_written_by_role",
        "/blocks/*/block_id",
    ],
    "collections": {"/blocks": {"key": "block_id"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants the WorldAuthor cannot check on its own."""
    if after.get("character_limit") != CHARACTER_LIMIT:
        raise ValueError(
            f"character_limit must stay {CHARACTER_LIMIT}; accepted value is {CHARACTER_LIMIT}, "
            f"got {after.get('character_limit')!r}."
        )
    for field in (
        "document_id",
        "patient_display_name",
        "episode_label",
        "episode_start",
        "episode_end",
        "clinic",
        "last_written_by_role",
    ):
        if before.get(field) != after.get(field):
            raise ValueError(
                f"{field} is fixed case identity; accepted value is {before.get(field)!r}, "
                f"got {after.get(field)!r}."
            )
    blocks = after.get("blocks")
    if not isinstance(blocks, dict):
        raise ValueError("blocks must be an object keyed by block_id.")
    instant = str(after.get("current_time") or "2026-07-20T14:00:00+00:00")
    zone = str(after.get("time_zone") or "America/Los_Angeles")
    today = clinic_date_of(instant, zone)
    total = 0
    for key, block in blocks.items():
        if not isinstance(block, dict):
            raise ValueError(f"Block {key!r} must be an object with section, order and text.")
        if block.get("block_id") != key:
            raise ValueError(
                f"Block {key!r}: block_id {block.get('block_id')!r} must equal its dictionary key {key!r}."
            )
        section = block.get("section")
        if section not in ("active", "history"):
            raise ValueError(
                f"Block {key!r}: section {section!r} is not valid; accepted values are active or history."
            )
        text = block.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError(
                f"Block {key!r}: text must be a non-blank string; accepted values are any verbatim "
                f"transcription with at least one non-whitespace character."
            )
        total += len(text)
        order = block.get("order")
        if not isinstance(order, int) or isinstance(order, bool) or order < 1:
            raise ValueError(
                f"Block {key!r}: order must be a positive integer; accepted values are integers of 1 or more, "
                f"got {order!r}."
            )
        label = block.get("subject_key_label")
        if label is not None and (not isinstance(label, str) or not label.strip()):
            raise ValueError(
                f"Block {key!r}: subject_key_label must be a non-blank string or null; got {label!r}."
            )
        effective = block.get("effective_date")
        if effective is not None:
            if not isinstance(effective, str):
                raise ValueError(
                    f"Block {key!r}: effective_date must be an ISO date string or null; got {effective!r}."
                )
            try:
                parsed = parse_iso_date(effective)
            except ValueError:
                raise ValueError(
                    f"Block {key!r}: effective_date {effective!r} must be a zero-padded ISO calendar date "
                    f"YYYY-MM-DD."
                ) from None
            if parsed > today:
                raise ValueError(
                    f"Block {key!r}: effective_date {effective} is later than the clinic date "
                    f"{today.isoformat()}; accepted values are dates on or before {today.isoformat()}."
                )
    if total > CHARACTER_LIMIT:
        raise ValueError(
            f"Block texts total {total} Unicode code points; the cap is {CHARACTER_LIMIT}. Remove or shorten "
            f"blocks so the total is at most {CHARACTER_LIMIT}."
        )


def _validated_keyed_facts(keyed_facts: object):
    """Validate an operator-supplied CareFacts snapshot without storing it."""
    if not isinstance(keyed_facts, list):
        return None, _refusal(
            "invalid_keyed_facts",
            "keyed_facts must be an array of keyed fact objects. Nothing was changed.",
            "keyed_facts",
        )
    facts: List[dict] = []
    for index, item in enumerate(keyed_facts):
        if not isinstance(item, dict):
            return None, _refusal(
                "invalid_keyed_facts",
                f"keyed_facts[{index}] must be an object with key_label, value_text, state and effective_date. "
                "Nothing was changed.",
                "keyed_facts",
            )
        label = item.get("key_label")
        if not isinstance(label, str) or not label.strip():
            return None, _refusal(
                "invalid_keyed_facts",
                f"keyed_facts[{index}].key_label must be a non-blank string. Nothing was changed.",
                "keyed_facts",
            )
        value_text = item.get("value_text")
        if not isinstance(value_text, str):
            return None, _refusal(
                "invalid_keyed_facts",
                f"keyed_facts[{index}].value_text must be a string such as 10 mg daily. Nothing was changed.",
                "keyed_facts",
            )
        state = item.get("state")
        if not isinstance(state, str) or state not in FACT_STATES:
            return None, _refusal(
                "invalid_keyed_facts",
                f"keyed_facts[{index}].state must be Active, Amended or Withdrawn. Nothing was changed.",
                "keyed_facts",
            )
        effective = item.get("effective_date")
        if not isinstance(effective, str):
            return None, _refusal(
                "invalid_keyed_facts",
                f"keyed_facts[{index}].effective_date must be an ISO calendar date YYYY-MM-DD. Nothing was changed.",
                "keyed_facts",
            )
        try:
            parse_iso_date(effective)
        except ValueError:
            return None, _refusal(
                "invalid_keyed_facts",
                f"keyed_facts[{index}].effective_date {effective!r} must be a zero-padded ISO calendar date "
                "YYYY-MM-DD. Nothing was changed.",
                "keyed_facts",
            )
        superseded_value = item.get("superseded_value_text")
        if superseded_value is not None and not isinstance(superseded_value, str):
            return None, _refusal(
                "invalid_keyed_facts",
                f"keyed_facts[{index}].superseded_value_text must be a string or null. Nothing was changed.",
                "keyed_facts",
            )
        superseded_effective = item.get("superseded_effective_date")
        if superseded_effective is not None:
            if not isinstance(superseded_effective, str):
                return None, _refusal(
                    "invalid_keyed_facts",
                    f"keyed_facts[{index}].superseded_effective_date must be an ISO date string or null. "
                    "Nothing was changed.",
                    "keyed_facts",
                )
            try:
                parse_iso_date(superseded_effective)
            except ValueError:
                return None, _refusal(
                    "invalid_keyed_facts",
                    f"keyed_facts[{index}].superseded_effective_date {superseded_effective!r} must be a "
                    "zero-padded ISO calendar date YYYY-MM-DD. Nothing was changed.",
                    "keyed_facts",
                )
        facts.append(
            {
                "key_label": label,
                "value_text": value_text,
                "state": state,
                "effective_date": effective,
            }
        )
    return facts, None


def _validated_reconciliation_lines(lines: object):
    """Validate an optional operator-supplied CareFollowup handover."""
    if lines is None:
        return [], None
    if not isinstance(lines, list):
        return None, _refusal(
            "invalid_reconciliation_lines",
            "reconciliation_lines must be an array of reconciliation line objects or omitted. "
            "Nothing was changed.",
            "reconciliation_lines",
        )
    parsed: List[dict] = []
    for index, item in enumerate(lines):
        if not isinstance(item, dict):
            return None, _refusal(
                "invalid_reconciliation_lines",
                f"reconciliation_lines[{index}] must be an object with visit_date, source_month and "
                "follow_up_outcome. Nothing was changed.",
                "reconciliation_lines",
            )
        visit_date = item.get("visit_date")
        if not isinstance(visit_date, str):
            return None, _refusal(
                "invalid_reconciliation_lines",
                f"reconciliation_lines[{index}].visit_date must be an ISO calendar date YYYY-MM-DD. "
                "Nothing was changed.",
                "reconciliation_lines",
            )
        try:
            parse_iso_date(visit_date)
        except ValueError:
            return None, _refusal(
                "invalid_reconciliation_lines",
                f"reconciliation_lines[{index}].visit_date {visit_date!r} must be a zero-padded ISO calendar "
                "date YYYY-MM-DD. Nothing was changed.",
                "reconciliation_lines",
            )
        source_month = item.get("source_month")
        if not isinstance(source_month, str) or not source_month.strip():
            return None, _refusal(
                "invalid_reconciliation_lines",
                f"reconciliation_lines[{index}].source_month must be a non-blank string such as 2026-06. "
                "Nothing was changed.",
                "reconciliation_lines",
            )
        outcome = item.get("follow_up_outcome")
        if not isinstance(outcome, str) or outcome not in FOLLOW_UP_OUTCOMES:
            return None, _refusal(
                "invalid_reconciliation_lines",
                f"reconciliation_lines[{index}].follow_up_outcome must be Completed, Rescheduled or Not attended. "
                "Nothing was changed.",
                "reconciliation_lines",
            )
        line_status = item.get("prescription_line_status")
        if line_status is not None:
            if not isinstance(line_status, str) or line_status not in LINE_STATUSES:
                return None, _refusal(
                    "invalid_reconciliation_lines",
                    f"reconciliation_lines[{index}].prescription_line_status must be Continued, Amended, "
                    "Withdrawn or null. Nothing was changed.",
                    "reconciliation_lines",
                )
        effective = item.get("effective_date")
        if effective is not None:
            if not isinstance(effective, str):
                return None, _refusal(
                    "invalid_reconciliation_lines",
                    f"reconciliation_lines[{index}].effective_date must be an ISO date string or null. "
                    "Nothing was changed.",
                    "reconciliation_lines",
                )
            try:
                parse_iso_date(effective)
            except ValueError:
                return None, _refusal(
                    "invalid_reconciliation_lines",
                    f"reconciliation_lines[{index}].effective_date {effective!r} must be a zero-padded ISO "
                    "calendar date YYYY-MM-DD. Nothing was changed.",
                    "reconciliation_lines",
                )
        flag = item.get("flag")
        if flag is not None and not isinstance(flag, str):
            return None, _refusal(
                "invalid_reconciliation_lines",
                f"reconciliation_lines[{index}].flag must be a string or null. Nothing was changed.",
                "reconciliation_lines",
            )
        parsed.append(
            {
                "visit_date": visit_date,
                "source_month": source_month,
                "follow_up_outcome": outcome,
                "prescription_line_status": line_status,
                "effective_date": effective,
                "flag": flag,
            }
        )
    return parsed, None


class CareDigest:
    """CareDigest console for Nora Whitfield's capped spring 2026 follow-up summary."""

    def __init__(self, config: dict):
        self.config = CareDigestState(**config)

    # ------------------------------------------------------------------ helpers
    def _used(self) -> int:
        return sum(len(block.text) for block in self.config.blocks.values())

    def _capacity(self) -> dict:
        used = self._used()
        return {
            "character_limit": self.config.character_limit,
            "used_characters": used,
            "remaining_characters": self.config.character_limit - used,
        }

    def _sorted_block_list(self, blocks: Dict[str, TextBlock]) -> List[TextBlock]:
        return sorted(
            blocks.values(),
            key=lambda block: (0 if block.section == "active" else 1, block.order, block.block_id),
        )

    def _block_view(self, block: TextBlock) -> dict:
        return {
            "block_id": block.block_id,
            "section": block.section,
            "order": block.order,
            "text": block.text,
            "length_characters": len(block.text),
            "subject_key_label": block.subject_key_label,
            "effective_date": block.effective_date,
        }

    def _document_view(self) -> dict:
        return {
            "document_id": self.config.document_id,
            "patient_display_name": self.config.patient_display_name,
            "episode_label": self.config.episode_label,
            "episode_start": self.config.episode_start,
            "episode_end": self.config.episode_end,
            "clinic": self.config.clinic,
            "character_limit": self.config.character_limit,
            "revision": self.config.revision,
            "last_written_at": self.config.last_written_at,
            "last_written_by_role": self.config.last_written_by_role,
            "capacity": self._capacity(),
            "blocks": [self._block_view(block) for block in self._sorted_block_list(self.config.blocks)],
        }

    def _revision_refusal(self, expected_revision: object) -> Optional[dict]:
        if not isinstance(expected_revision, int) or isinstance(expected_revision, bool):
            return _refusal(
                "invalid_revision",
                "expected_revision must be the integer revision returned by read_summary; nothing was saved.",
                "expected_revision",
            )
        if expected_revision != self.config.revision:
            return _refusal(
                "revision_conflict",
                f"Expected revision {expected_revision} but the document is at revision {self.config.revision}; "
                f"re-read the summary and resubmit. Nothing was saved.",
                "expected_revision",
            )
        return None

    def _label_refusal(self, label: object) -> Optional[dict]:
        if label is None:
            return None
        if not isinstance(label, str) or not label.strip():
            return _refusal(
                "invalid_key_label",
                "subject_key_label must be a non-blank open key label such as amlodipine, or null; "
                "nothing was saved.",
                "subject_key_label",
            )
        return None

    def _effective_date_refusal(self, value: object):
        if value is None:
            return None, None
        if not isinstance(value, str):
            return None, _refusal(
                "invalid_effective_date",
                "effective_date must be an ISO calendar date string YYYY-MM-DD, or null; nothing was saved.",
                "effective_date",
            )
        try:
            parsed = parse_iso_date(value)
        except ValueError:
            return None, _refusal(
                "invalid_effective_date",
                f"effective_date {value!r} is not a zero-padded ISO calendar date YYYY-MM-DD; nothing was saved.",
                "effective_date",
            )
        today = clinic_date_of(self.config.current_time, self.config.time_zone)
        if parsed > today:
            return None, _refusal(
                "future_effective_date",
                f"effective_date {value} is later than the clinic date {today.isoformat()}; a written date cannot "
                f"describe a change that has not happened. Nothing was saved.",
                "effective_date",
            )
        return value, None

    def _too_long(self, candidate_used: int) -> dict:
        details = self._capacity()
        details["candidate_characters"] = candidate_used
        return _refusal(
            "too_long",
            f"Candidate summary body is {candidate_used} characters; the {self.config.character_limit}-character "
            f"limit is exceeded. Nothing was saved.",
            "text",
            details,
        )

    def _install(self, candidate: CareDigestState) -> Optional[dict]:
        try:
            self.config = CareDigestState.model_validate(candidate.model_dump())
        except ValidationError as exc:
            first = exc.errors()[0]
            return _refusal(
                "invalid_state",
                f"The resulting summary state was not valid: {first.get('msg', 'validation failed')}. "
                "Nothing was saved.",
            )
        return None

    # -------------------------------------------------------------------- reads
    @tool
    def read_summary(self) -> dict:
        """Read the whole Whitfield spring 2026 follow-up summary from this console alone.

        Works cold, with no prior conversation: it echoes the fixed case identity, the
        revision, the capacity report and every active and history block in display order.
        It never consults CareFacts or CareFollowup and changes nothing.

        Returns:
            {"success": true, "document": {document_id, patient_display_name, episode_label, episode_start,
            episode_end, clinic, character_limit, revision, last_written_at, last_written_by_role, capacity
            {character_limit, used_characters, remaining_characters}, blocks [...]}} where each block carries
            block_id, section, order, text, length_characters, subject_key_label and effective_date.
        """
        if not self.config.document_id:
            return _refusal(
                "not_found",
                "The Whitfield spring 2026 summary document is not available.",
                "document_id",
            )
        return {"success": True, "document": self._document_view()}

    # ------------------------------------------------------------------- writes
    @tool
    def append_block(
        self,
        section: Literal["active", "history"],
        text: str,
        expected_revision: int,
        subject_key_label: Optional[str] = None,
        effective_date: Optional[str] = None,
    ) -> dict:
        """Append one text block to the active or history section of the summary.

        The write is atomic: the whole stored body is measured after the change, and a
        candidate above 2,500 Unicode code points (counted as characters, not bytes) is
        refused with nothing saved. The block is stored verbatim with no added separators.

        Args:
            section: "active" for current truth (allergies, medications, follow-up narrative) or
                "history" for dated change statements.
            text: Exact block text to append; must contain at least one non-whitespace character.
            expected_revision: Integer revision returned by read_summary; a mismatch is refused as
                a revision conflict and nothing is saved.
            subject_key_label: Optional open key label such as amlodipine, used only for conformance
                matching; omit or null for unlabeled narrative.
            effective_date: Optional ISO calendar date YYYY-MM-DD, not later than the current clinic
                date in America/Los_Angeles; omit or null when no single date applies.

        Returns:
            {"success": true, "document_id", "revision", "capacity" {character_limit, used_characters,
            remaining_characters}, "written_block" {block_id, section, order, text, length_characters,
            subject_key_label, effective_date}}. Refusals return "success": false with error details
            including the rejected candidate size.
        """
        if not isinstance(section, str) or section not in ("active", "history"):
            return _refusal("invalid_section", 'section must be "active" or "history"; nothing was saved.', "section")
        if not isinstance(text, str):
            return _refusal("invalid_text", "text must be a string carrying the block transcription; nothing was saved.", "text")
        if not text.strip():
            return _refusal(
                "empty_text",
                "text must contain at least one non-whitespace character; nothing was saved.",
                "text",
            )
        revision_error = self._revision_refusal(expected_revision)
        if revision_error is not None:
            return revision_error
        label_error = self._label_refusal(subject_key_label)
        if label_error is not None:
            return label_error
        date_value, date_error = self._effective_date_refusal(effective_date)
        if date_error is not None:
            return date_error
        candidate_used = self._used() + len(text)
        if candidate_used > self.config.character_limit:
            return self._too_long(candidate_used)
        candidate = self.config.model_copy(deep=True)
        order = max(
            (block.order for block in candidate.blocks.values() if block.section == section),
            default=0,
        ) + 1
        new_revision = candidate.revision + 1
        block_id = _allocate_block_id(candidate.blocks, new_revision, order)
        candidate.blocks[block_id] = TextBlock(
            block_id=block_id,
            section=section,
            order=order,
            text=text,
            subject_key_label=subject_key_label,
            effective_date=date_value,
        )
        candidate.revision = new_revision
        candidate.last_written_at = candidate.current_time
        install_error = self._install(candidate)
        if install_error is not None:
            return install_error
        return {
            "success": True,
            "document_id": self.config.document_id,
            "revision": self.config.revision,
            "capacity": self._capacity(),
            "written_block": self._block_view(self.config.blocks[block_id]),
        }

    @tool
    def replace_block(
        self,
        block_id: str,
        text: str,
        expected_revision: int,
        subject_key_label: Optional[str] = UNSET_METADATA,
        effective_date: Optional[str] = UNSET_METADATA,
    ) -> dict:
        """Replace one block's text, key label or effective date in place.

        The block keeps its block_id, section and order, so compression, dose corrections and
        amendments do not move text. The entire post-write body is measured as one unit: at most
        2,500 Unicode code points is accepted, more is refused atomically with nothing saved.

        Args:
            block_id: block_id returned by read_summary.
            text: New exact block text; must contain at least one non-whitespace character.
            expected_revision: Integer revision from read_summary; a mismatch is refused as a revision
                conflict and nothing is saved.
            subject_key_label: Omit to retain the current label, pass null to clear it, or pass a
                non-blank open key label to set it.
            effective_date: Omit to retain the current date, pass null to clear it, or pass an ISO date
                YYYY-MM-DD not later than the current clinic date in America/Los_Angeles.

        Returns:
            {"success": true, "document_id", "revision", "capacity" {character_limit, used_characters,
            remaining_characters}, "written_block" {...}}. Refusals return "success": false with the error
            code, the current capacity and the rejected candidate size.
        """
        if not isinstance(block_id, str) or not block_id.strip():
            return _refusal(
                "invalid_block_id",
                "block_id must be a non-blank block identifier from read_summary; nothing was saved.",
                "block_id",
            )
        if not isinstance(text, str):
            return _refusal("invalid_text", "text must be a string carrying the replacement transcription; nothing was saved.", "text")
        if not text.strip():
            return _refusal(
                "empty_text",
                "text must contain at least one non-whitespace character; nothing was saved.",
                "text",
            )
        revision_error = self._revision_refusal(expected_revision)
        if revision_error is not None:
            return revision_error
        existing = self.config.blocks.get(block_id)
        if existing is None:
            return _refusal(
                "block_not_found",
                f"No block with block_id {block_id} exists in this document; read_summary lists current block_ids.",
                "block_id",
            )
        if subject_key_label == UNSET_METADATA:
            new_label = existing.subject_key_label
        else:
            label_error = self._label_refusal(subject_key_label)
            if label_error is not None:
                return label_error
            new_label = subject_key_label
        if effective_date == UNSET_METADATA:
            new_date = existing.effective_date
        else:
            new_date, date_error = self._effective_date_refusal(effective_date)
            if date_error is not None:
                return date_error
        candidate_used = self._used() - len(existing.text) + len(text)
        if candidate_used > self.config.character_limit:
            return self._too_long(candidate_used)
        candidate = self.config.model_copy(deep=True)
        block = candidate.blocks[block_id]
        block.text = text
        block.subject_key_label = new_label
        block.effective_date = new_date
        candidate.revision = candidate.revision + 1
        candidate.last_written_at = candidate.current_time
        install_error = self._install(candidate)
        if install_error is not None:
            return install_error
        return {
            "success": True,
            "document_id": self.config.document_id,
            "revision": self.config.revision,
            "capacity": self._capacity(),
            "written_block": self._block_view(self.config.blocks[block_id]),
        }

    @tool
    def remove_block(self, block_id: str, expected_revision: int) -> dict:
        """Remove one block, taking a withdrawn item out of the active view or deleting a duplicate.

        Removal can only lower the body size, so it is never refused for capacity. It requires the
        current revision, increments the revision exactly once and leaves other blocks and their
        order values untouched (gaps are allowed). CareDigest never removes text on its own.

        Args:
            block_id: block_id returned by read_summary.
            expected_revision: Integer revision from read_summary; a mismatch is refused as a revision
                conflict and nothing is saved.

        Returns:
            {"success": true, "document_id", "revision", "capacity" {character_limit, used_characters,
            remaining_characters}, "removed_block" {block_id, section, order, text, length_characters,
            subject_key_label, effective_date}}. Refusals return "success": false and change nothing.
        """
        if not isinstance(block_id, str) or not block_id.strip():
            return _refusal(
                "invalid_block_id",
                "block_id must be a non-blank block identifier from read_summary; nothing was saved.",
                "block_id",
            )
        revision_error = self._revision_refusal(expected_revision)
        if revision_error is not None:
            return revision_error
        if block_id not in self.config.blocks:
            return _refusal(
                "block_not_found",
                f"No block with block_id {block_id} exists in this document; read_summary lists current block_ids.",
                "block_id",
            )
        candidate = self.config.model_copy(deep=True)
        removed = candidate.blocks.pop(block_id)
        candidate.revision = candidate.revision + 1
        candidate.last_written_at = candidate.current_time
        install_error = self._install(candidate)
        if install_error is not None:
            return install_error
        return {
            "success": True,
            "document_id": self.config.document_id,
            "revision": self.config.revision,
            "capacity": self._capacity(),
            "removed_block": self._block_view(removed),
        }

    # ---------------------------------------------------------------- conformance
    @tool
    def check_conformance(
        self,
        keyed_facts: List[Dict[str, Optional[str]]],
        reconciliation_lines: Optional[List[Dict[str, Optional[str]]]] = None,
    ) -> dict:
        """Compare the stored summary with an operator-supplied key snapshot and follow-up handover.

        Read-only: CareDigest never fetches CareFacts or CareFollowup, never persists findings and
        never changes the revision, so a stale snapshot simply yields stale findings until a fresh
        snapshot is supplied and the check is rerun. Findings are descriptive only; no advice.

        Args:
            keyed_facts: CareFacts snapshot just read by the operator. Each item has key_label,
                value_text, state (Active, Amended or Withdrawn) and effective_date (ISO date), plus
                optional superseded_value_text and superseded_effective_date. Unfamiliar labels are
                accepted because CareDigest holds no medication catalog.
            reconciliation_lines: Optional CareFollowup handover. Each item has visit_date (ISO date),
                source_month, follow_up_outcome (Completed, Rescheduled or Not attended) plus optional
                prescription_line_status (Continued, Amended or Withdrawn), effective_date and flag.
                Omit to skip follow-up coverage.

        Returns:
            {"success": true, "document" {document_id, patient_display_name, episode_label, episode_start,
            episode_end, clinic, revision, capacity}, "checked_at", "findings" [{finding_class,
            key_label, block_id, block_ids, section, active_text, supplied_value_text, supplied_state,
            effective_date, message}], "finding_counts", "follow_up_coverage",
            "follow_up_unaccounted_count"}.
        """
        facts, facts_error = _validated_keyed_facts(keyed_facts)
        if facts_error is not None:
            return facts_error
        lines, lines_error = _validated_reconciliation_lines(reconciliation_lines)
        if lines_error is not None:
            return lines_error

        ordered = self._sorted_block_list(self.config.blocks)
        active_blocks = [block for block in ordered if block.section == "active"]
        active_by_label: Dict[str, List[TextBlock]] = {}
        for block in active_blocks:
            if block.subject_key_label:
                active_by_label.setdefault(block.subject_key_label.strip().lower(), []).append(block)
        snapshot_labels: List[str] = []
        for fact in facts:
            label_key = fact["key_label"].strip().lower()
            if label_key not in snapshot_labels:
                snapshot_labels.append(label_key)

        findings: List[dict] = []
        for fact in facts:
            key = fact["key_label"].strip().lower()
            matches = active_by_label.get(key, [])
            if fact["state"] == "Withdrawn":
                for block in matches:
                    findings.append(
                        {
                            "finding_class": "withdrawn_in_active",
                            "key_label": fact["key_label"],
                            "block_id": block.block_id,
                            "block_ids": [block.block_id],
                            "section": "active",
                            "active_text": block.text,
                            "supplied_value_text": fact["value_text"],
                            "supplied_state": fact["state"],
                            "effective_date": fact["effective_date"],
                            "message": "The supplied state is Withdrawn but the item still appears in the active section.",
                        }
                    )
                continue
            if not matches:
                findings.append(
                    {
                        "finding_class": "missing",
                        "key_label": fact["key_label"],
                        "block_id": None,
                        "block_ids": [],
                        "section": "active",
                        "active_text": None,
                        "supplied_value_text": fact["value_text"],
                        "supplied_state": fact["state"],
                        "effective_date": fact["effective_date"],
                        "message": f"The supplied state is {fact['state']} but no active block carries this key label.",
                    }
                )
                continue
            supplied = fact["value_text"].lower()
            for block in matches:
                if supplied not in block.text.lower():
                    findings.append(
                        {
                            "finding_class": "outdated",
                            "key_label": fact["key_label"],
                            "block_id": block.block_id,
                            "block_ids": [block.block_id],
                            "section": "active",
                            "active_text": block.text,
                            "supplied_value_text": fact["value_text"],
                            "supplied_state": fact["state"],
                            "effective_date": fact["effective_date"],
                            "message": "The active text does not contain the supplied current value.",
                        }
                    )
        for block in active_blocks:
            if not block.subject_key_label:
                continue
            if block.subject_key_label.strip().lower() in snapshot_labels:
                continue
            findings.append(
                {
                    "finding_class": "extra",
                    "key_label": block.subject_key_label,
                    "block_id": block.block_id,
                    "block_ids": [block.block_id],
                    "section": "active",
                    "active_text": block.text,
                    "supplied_value_text": None,
                    "supplied_state": None,
                    "effective_date": block.effective_date,
                    "message": "The active block carries a key label that is absent from the supplied snapshot.",
                }
            )

        groups: List[List[TextBlock]] = []
        for section in ("active", "history"):
            section_blocks = [block for block in ordered if block.section == section]
            for index in range(len(section_blocks)):
                for other in range(index + 1, len(section_blocks)):
                    left = _normalize_text(section_blocks[index].text)
                    right = _normalize_text(section_blocks[other].text)
                    if not left or not right:
                        continue
                    similar = left == right
                    if not similar and len(left) >= DUPLICATE_MIN_LENGTH and left in right:
                        similar = True
                    if not similar and len(right) >= DUPLICATE_MIN_LENGTH and right in left:
                        similar = True
                    if not similar:
                        continue
                    joined = None
                    for group in groups:
                        if section_blocks[index] in group or section_blocks[other] in group:
                            joined = group
                            break
                    if joined is None:
                        groups.append([section_blocks[index], section_blocks[other]])
                    else:
                        for member in (section_blocks[index], section_blocks[other]):
                            if member not in joined:
                                joined.append(member)
        for group in groups:
            group_sorted = sorted(
                group, key=lambda block: (0 if block.section == "active" else 1, block.order, block.block_id)
            )
            findings.append(
                {
                    "finding_class": "duplicate",
                    "key_label": None,
                    "block_id": None,
                    "block_ids": [block.block_id for block in group_sorted],
                    "section": group_sorted[0].section,
                    "active_text": None,
                    "supplied_value_text": None,
                    "supplied_state": None,
                    "effective_date": None,
                    "message": "Blocks in the same section carry identical or contained text.",
                }
            )

        finding_counts = {"outdated": 0, "withdrawn_in_active": 0, "missing": 0, "extra": 0, "duplicate": 0}
        for finding in findings:
            finding_counts[finding["finding_class"]] += 1

        coverage: List[dict] = []
        unaccounted = 0
        for line in lines:
            matching_ids = []
            for block in active_blocks:
                haystack = block.text.lower()
                if line["visit_date"].lower() in haystack and line["follow_up_outcome"].lower() in haystack:
                    matching_ids.append(block.block_id)
            if not matching_ids:
                unaccounted += 1
            coverage.append(
                {
                    "visit_date": line["visit_date"],
                    "source_month": line["source_month"],
                    "follow_up_outcome": line["follow_up_outcome"],
                    "prescription_line_status": line["prescription_line_status"],
                    "effective_date": line["effective_date"],
                    "flag": line["flag"],
                    "accounted": bool(matching_ids),
                    "matching_block_ids": matching_ids,
                }
            )

        document = {
            "document_id": self.config.document_id,
            "patient_display_name": self.config.patient_display_name,
            "episode_label": self.config.episode_label,
            "episode_start": self.config.episode_start,
            "episode_end": self.config.episode_end,
            "clinic": self.config.clinic,
            "revision": self.config.revision,
            "capacity": self._capacity(),
        }
        return {
            "success": True,
            "document": document,
            "checked_at": self.config.current_time,
            "findings": findings,
            "finding_counts": finding_counts,
            "follow_up_coverage": coverage,
            "follow_up_unaccounted_count": unaccounted,
        }


TOOL_CLASS = CareDigest
