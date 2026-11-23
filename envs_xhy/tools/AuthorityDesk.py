"""AuthorityDesk - the supervising attorney's verification desk at the Clearwater Community Legal Clinic."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import AfterValidator, BaseModel, Field

from src.utils.decorator import tool

try:  # zoneinfo needs system tzdata; fall back to the US Eastern DST rule below
    from zoneinfo import ZoneInfo

    _EASTERN: Optional[ZoneInfo] = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _EASTERN = None

CLINIC_TIME_ZONE = "America/New_York"
CLINIC_HOURS = "09:00-17:00 local, Monday-Friday"
INITIAL_TIME = "2026-07-20T14:00:00+00:00"

VERIFICATION_STATUSES = ["current", "lapsed", "withdrawn"]
OUTCOMES = ["verified", "verified_with_limitation"]
RETURN_REASON_CODES = [
    "note_superseded",
    "note_withdrawn",
    "superseded_source",
    "notice_removes_reliance",
    "standing_untracked",
    "note_matter_mismatch",
    "anchor_not_covered",
    "proposition_not_supported",
    "duplicate_verification",
    "verified_date_infeasible",
]
LAPSE_REASON_CODES = ["notice_amended", "notice_repealed", "notice_overruled", "notice_receded"]
WITHDRAWAL_REASON_CODES = [
    "recorded_in_error",
    "wrong_note",
    "wrong_matter",
    "wrong_verified_date",
    "limitation_missing",
]
NOTICE_KINDS = ["amended", "repealed", "overruled", "receded_from"]
RELIANCE_EFFECTS = ["permitted", "permitted_with_qualification", "not_permitted"]
NOTE_STATUSES = ["current", "superseded", "withdrawn"]
STANDING_LABELS = ["permitted", "permitted_with_qualification", "not_permitted", "untracked"]
REVIEW_STATES = ["unverified", "returned", "verified", "note_not_current"]
NOTICE_STATUS_VALUES = ["published", "withdrawn"]

NoteStatus = Literal["current", "superseded", "withdrawn"]
StandingLabel = Literal["permitted", "permitted_with_qualification", "not_permitted", "untracked"]
NoticeKind = Literal["amended", "repealed", "overruled", "receded_from"]
RelianceEffect = Literal["permitted", "permitted_with_qualification", "not_permitted"]
NoticeStatus = Literal["published", "withdrawn"]
VerificationStatus = Literal["current", "lapsed", "withdrawn"]
Outcome = Literal["verified", "verified_with_limitation"]
LapseReasonCode = Literal["notice_amended", "notice_repealed", "notice_overruled", "notice_receded"]
WithdrawalReasonCode = Literal[
    "recorded_in_error",
    "wrong_note",
    "wrong_matter",
    "wrong_verified_date",
    "limitation_missing",
]
ReturnReasonCode = Literal[
    "note_superseded",
    "note_withdrawn",
    "superseded_source",
    "notice_removes_reliance",
    "standing_untracked",
    "note_matter_mismatch",
    "anchor_not_covered",
    "proposition_not_supported",
    "duplicate_verification",
    "verified_date_infeasible",
]

_LAPSE_CODE_BY_KIND: Dict[str, str] = {
    "amended": "notice_amended",
    "repealed": "notice_repealed",
    "overruled": "notice_overruled",
    "receded_from": "notice_receded",
}


def _check_calendar_date(value: str) -> str:
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("must be a YYYY-MM-DD calendar date")
    return value


DateStr = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$"), AfterValidator(_check_calendar_date)]
InstantStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


# --------------------------------------------------------------------------- helpers


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, str] = {"code": code, "message": message}
    if field:
        error["field"] = field
    return {"success": False, "error": error}


def _require_date(value: str) -> str:
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("must be a YYYY-MM-DD calendar date")
    if parsed.isoformat() != value:
        raise ValueError("must be a YYYY-MM-DD calendar date")
    return value


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    delta = (6 - first.weekday()) % 7
    return first + timedelta(days=delta + 7 * (n - 1))


def _eastern_offset_hours(moment_utc: datetime) -> int:
    year = moment_utc.year
    start = datetime.combine(_nth_sunday(year, 3, 2), time(7, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(year, 11, 1), time(6, 0), tzinfo=timezone.utc)
    return -4 if start <= moment_utc < end else -5


def _to_local(instant: str) -> datetime:
    moment = datetime.fromisoformat(instant.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    if _EASTERN is not None:
        return moment.astimezone(_EASTERN)
    utc_moment = moment.astimezone(timezone.utc)
    return utc_moment.astimezone(timezone(timedelta(hours=_eastern_offset_hours(utc_moment))))


def _business_date(instant: str) -> str:
    return _to_local(instant).date().isoformat()


def _segments(path: Optional[str]) -> List[str]:
    return [part for part in (path or "").split("/") if part]


def _covers(notice_anchor: Optional[str], anchor_path: Optional[str]) -> bool:
    """True when a notice anchor equals or is a prefix of the anchor being judged."""
    if not _segments(notice_anchor):
        return True
    if not _segments(anchor_path):
        return True
    notice_parts = _segments(notice_anchor)
    anchor_parts = _segments(anchor_path)
    return len(notice_parts) <= len(anchor_parts) and anchor_parts[: len(notice_parts)] == notice_parts


# --------------------------------------------------------------------------- models


class MirroredSourceNote(BaseModel):
    """AuthorityDesk's mirror of one StatuteShelf source note handed over for verification."""

    note_reference: str = Field(description="StatuteShelf source-note reference.")
    matter_reference: str = Field(description="Clinic matter reference exactly as the librarian keyed it.")
    source_identifier: str = Field(description="Peer source identifier, e.g. 'Fla. Stat. § 83.57'.")
    version_number: int = Field(ge=1, description="Source version the note is keyed to.")
    anchor_path: str = Field(description="Slash-delimited anchor, most general first.")
    proposition: str = Field(description="The proposition the anchor is said to support.")
    note_date: DateStr = Field(description="Clinic business date the librarian saved the note.")
    standing_observed: StandingLabel = Field(description="CiteWatch standing the librarian read before saving.")
    notice_reference: Optional[str] = Field(default=None, description="Notice named by that standing read, or null.")
    notice_effective_date: Optional[DateStr] = Field(default=None, description="Effective date of that notice, or null.")
    status: NoteStatus = Field(description="Peer note status.")
    superseded_by_note_reference: Optional[str] = Field(default=None, description="Fresh note replacing this one, or null.")
    replaces_note_reference: Optional[str] = Field(default=None, description="Earlier note this one replaces, or null.")
    withdrawn_reason: Optional[str] = Field(default=None, description="Peer-stated withdrawal reason, or null.")
    mirrored_at: InstantStr = Field(description="Instant this mirror was last written from the peer record.")


class MirroredCurrencyNotice(BaseModel):
    """AuthorityDesk's mirror of one CiteWatch currency notice, keyed to one exact source version."""

    notice_reference: str = Field(description="CiteWatch notice reference.")
    current_revision_number: int = Field(ge=1, description="Peer revision of the notice.")
    source_identifier: str = Field(description="Source the notice is keyed to.")
    version_number: int = Field(ge=1, description="Exact source version the notice is keyed to.")
    notice_kind: NoticeKind = Field(description="CiteWatch notice kind.")
    reliance_effect: RelianceEffect = Field(description="Mirrored CiteWatch reliance effect label.")
    effective_date: DateStr = Field(description="Local calendar date the effect takes hold.")
    affected_anchor_path: Optional[str] = Field(default=None, description="Anchor the notice is scoped to, or null for the whole version.")
    successor_version_number: Optional[int] = Field(default=None, description="Version the notice points to, or null.")
    authority_citation: Optional[str] = Field(default=None, description="Peer citation text for the notice.")
    notice_status: NoticeStatus = Field(description="published or withdrawn.")
    mirrored_at: InstantStr = Field(description="Instant this mirror was last written from the peer record.")


class Verification(BaseModel):
    """The attorney's per-matter judgment on exactly one note at one business date."""

    verification_reference: str = Field(description="AuthorityDesk-minted reference, VRF-YYYY-NNNN.")
    matter_reference: str = Field(description="Clinic matter this judgment belongs to.")
    note_reference: str = Field(description="Mirrored note this judgment rests on.")
    source_identifier: str = Field(description="Copied from the note at record time.")
    version_number: int = Field(ge=1, description="Copied from the note at record time.")
    anchor_path: str = Field(description="Copied from the note at record time.")
    proposition: str = Field(description="Copied from the note at record time.")
    verified_as_of_date: DateStr = Field(description="Clinic business date the reliance judgment is made as of.")
    outcome: Outcome = Field(description="verified or verified_with_limitation.")
    limitation_statement: Optional[str] = Field(default=None, description="Attorney's limitation wording, or null.")
    governing_notice_reference: Optional[str] = Field(default=None, description="Notice the standing read named, or null.")
    status: VerificationStatus = Field(description="current, lapsed or withdrawn.")
    lapse_notice_reference: Optional[str] = Field(default=None, description="Notice that caused the lapse, or null.")
    lapse_effective_date: Optional[DateStr] = Field(default=None, description="Effective date of the lapsed notice, or null.")
    lapse_reason_code: Optional[LapseReasonCode] = Field(default=None, description="Reason code mapped from the notice kind.")
    lapsed_business_date: Optional[DateStr] = Field(default=None, description="Business date the lapse was applied, or null.")
    restored_business_date: Optional[DateStr] = Field(default=None, description="Business date of a restore, or null.")
    replaces_verification_reference: Optional[str] = Field(default=None, description="Predecessor this judgment supersedes, or null.")
    withdrawal_reason_code: Optional[WithdrawalReasonCode] = Field(default=None, description="Set only by withdraw_verification.")
    withdrawal_note: Optional[str] = Field(default=None, description="Attorney's stated reason for withdrawal, or null.")
    withdrawn_business_date: Optional[DateStr] = Field(default=None, description="Business date of withdrawal, or null.")
    revision_number: int = Field(default=1, ge=1, description="1 when recorded, incremented by each correction.")
    recorded_at: InstantStr = Field(description="Instant the verification was minted.")


class VerificationCorrection(BaseModel):
    """Append-only numbered revision of a verification's date, outcome or limitation."""

    verification_reference: str = Field(description="The verification this revision belongs to.")
    revision_number: int = Field(ge=2, description="Resulting revision number of the verification.")
    verified_as_of_date: DateStr = Field(description="Verified-as-of date in force after this revision.")
    outcome: Outcome = Field(description="Outcome in force after this revision.")
    limitation_statement: Optional[str] = Field(default=None, description="Limitation wording in force, or null.")
    correction_reason: str = Field(description="Attorney's stated reason for the correction.")
    recorded_at: InstantStr = Field(description="Instant the revision was appended.")


class NoteReturn(BaseModel):
    """The stored refusal of a note, with the coded reason and the remedial action required."""

    return_reference: str = Field(description="AuthorityDesk-minted reference, RTN-YYYY-NNNN.")
    note_reference: str = Field(description="The note returned to the librarian.")
    matter_reference: str = Field(description="The matter the attorney was verifying for.")
    reason_code: ReturnReasonCode = Field(description="Closed refusal code.")
    reason: str = Field(description="Attorney's stated reason.")
    required_action: str = Field(description="What the librarian must do upstream.")
    decided_business_date: DateStr = Field(description="Business date the return was recorded.")
    decided_at: InstantStr = Field(description="Instant the return was recorded.")
    resolved_by_verification_reference: Optional[str] = Field(default=None, description="Verification that later settled the defect, or null.")
    resolved_business_date: Optional[DateStr] = Field(default=None, description="Business date of that resolution, or null.")


class VerificationEvent(BaseModel):
    """Append-only trail entry for a note, notice or verification."""

    subject_type: Literal["source_note", "currency_notice", "verification"] = Field(description="Kind of subject.")
    subject_reference: str = Field(description="The note, notice or verification reference.")
    event_type: Literal[
        "note_recorded",
        "note_rerecorded",
        "notice_recorded",
        "notice_rerecorded",
        "verification_recorded",
        "verification_corrected",
        "verification_lapsed",
        "verification_restored",
        "verification_withdrawn",
        "note_returned",
        "note_return_resolved",
    ] = Field(description="What happened.")
    business_date: DateStr = Field(description="Clinic business date of the event.")
    occurred_at: InstantStr = Field(description="Instant of the event.")
    details: Dict[str, str] = Field(default_factory=dict, description="Compact event payload.")


class AuthorityDeskState(BaseModel):
    """Complete AuthorityDesk state; an empty dict yields the opening desk."""

    current_time: InstantStr = Field(default=INITIAL_TIME, description="Desk clock instant, ISO-8601 with offset.")
    notes: Dict[str, MirroredSourceNote] = Field(default_factory=dict, description="Mirrored source notes keyed by note_reference.")
    notices: Dict[str, MirroredCurrencyNotice] = Field(default_factory=dict, description="Mirrored currency notices keyed by notice_reference.")
    verifications: Dict[str, Verification] = Field(default_factory=dict, description="Verifications keyed by verification_reference.")
    corrections: Dict[str, List[VerificationCorrection]] = Field(default_factory=dict, description="Correction revisions keyed by verification_reference.")
    returns: Dict[str, NoteReturn] = Field(default_factory=dict, description="Note returns keyed by return_reference.")
    events: Dict[str, List[VerificationEvent]] = Field(default_factory=dict, description="Event trail keyed by subject reference.")
    verification_seq: int = Field(default=0, ge=0, description="Last issued verification sequence number.")
    return_seq: int = Field(default=0, ge=0, description="Last issued return sequence number.")


# --------------------------------------------------------------------------- standing


def _baseline_note(cfg: AuthorityDeskState, source_identifier: str, version_number: int) -> Optional[MirroredSourceNote]:
    candidates = [
        note
        for note in cfg.notes.values()
        if note.source_identifier == source_identifier and note.version_number == version_number
    ]
    if not candidates:
        return None
    current = [note for note in candidates if note.status == "current"]
    pool = current or candidates
    pool.sort(key=lambda note: (note.note_date, note.mirrored_at, note.note_reference))
    return pool[-1]


def _standing(
    cfg: AuthorityDeskState,
    source_identifier: str,
    version_number: int,
    anchor_path: Optional[str],
    as_of_date: str,
) -> dict:
    """Judge reliance for one exact source version and anchor as of a clinic business date."""
    version_notices = [
        notice
        for notice in cfg.notices.values()
        if notice.source_identifier == source_identifier and notice.version_number == version_number
    ]
    published = [
        notice
        for notice in version_notices
        if notice.notice_status == "published" and _covers(notice.affected_anchor_path, anchor_path)
    ]
    in_force = sorted(
        [notice for notice in published if notice.effective_date <= as_of_date],
        key=lambda notice: (notice.effective_date, notice.notice_reference),
    )
    pending = sorted(
        [notice for notice in published if notice.effective_date > as_of_date],
        key=lambda notice: (notice.effective_date, notice.notice_reference),
    )
    baseline_note = _baseline_note(cfg, source_identifier, version_number)
    baseline = baseline_note.standing_observed if baseline_note is not None else None

    blocking = [notice for notice in in_force if notice.reliance_effect == "not_permitted"]
    qualifying = [notice for notice in in_force if notice.reliance_effect == "permitted_with_qualification"]

    tracked = True
    permitted = True
    label = "permitted"
    governing: Optional[MirroredCurrencyNotice] = None
    reason = "No published notice in force removes reliance for this version and anchor."

    if blocking:
        governing = blocking[-1]
        permitted = False
        label = "not_permitted"
        reason = (
            f"A published {governing.notice_kind} effective {governing.effective_date} removes reliance "
            f"for this anchor."
        )
    elif qualifying:
        governing = qualifying[-1]
        permitted = True
        label = "permitted_with_qualification"
        reason = (
            f"A published {governing.notice_kind} effective {governing.effective_date} permits reliance "
            f"only under the stated qualification."
        )
    elif baseline is None and not version_notices:
        tracked = False
        permitted = False
        label = "untracked"
        reason = "CiteWatch does not track this source version; reliance cannot be confirmed."
    elif baseline == "untracked":
        tracked = False
        permitted = False
        label = "untracked"
        reason = "CiteWatch reports this source version as untracked; reliance cannot be confirmed."
    elif baseline == "not_permitted":
        permitted = False
        label = "not_permitted"
        reason = "The standing recorded on the source note reports reliance is not permitted."
    elif baseline == "permitted_with_qualification":
        permitted = True
        label = "permitted_with_qualification"
        reason = "The standing recorded on the source note permits reliance only under a qualification."

    governing_reference = governing.notice_reference if governing is not None else None
    governing_kind = governing.notice_kind if governing is not None else None
    governing_effective = governing.effective_date if governing is not None else None
    successor = governing.successor_version_number if governing is not None else None
    if governing is None and baseline in ("not_permitted", "permitted_with_qualification") and baseline_note is not None:
        governing_reference = baseline_note.notice_reference
        governing_effective = baseline_note.notice_effective_date

    return {
        "source_identifier": source_identifier,
        "version_number": version_number,
        "anchor_path": anchor_path,
        "as_of_date": as_of_date,
        "tracked": tracked,
        "permitted": permitted,
        "reliance_label": label,
        "governing_notice_reference": governing_reference,
        "governing_notice_kind": governing_kind,
        "governing_effective_date": governing_effective,
        "successor_version_number": successor,
        "pending_notices": [
            {
                "notice_reference": notice.notice_reference,
                "notice_kind": notice.notice_kind,
                "reliance_effect": notice.reliance_effect,
                "effective_date": notice.effective_date,
                "affected_anchor_path": notice.affected_anchor_path,
            }
            for notice in pending
        ],
        "reason": reason,
    }


# --------------------------------------------------------------------------- events, lapses, ids


def _append_event(
    cfg: AuthorityDeskState,
    subject_type: str,
    subject_reference: str,
    event_type: str,
    business_date: str,
    occurred_at: str,
    details: Optional[Dict[str, str]] = None,
) -> None:
    cfg.events.setdefault(subject_reference, []).append(
        VerificationEvent(
            subject_type=subject_type,
            subject_reference=subject_reference,
            event_type=event_type,
            business_date=business_date,
            occurred_at=occurred_at,
            details=dict(details or {}),
        )
    )


def _verifications_in_scope(cfg: AuthorityDeskState, notice: MirroredCurrencyNotice, only_current: bool = True) -> List[Verification]:
    out: List[Verification] = []
    for verification in sorted(cfg.verifications.values(), key=lambda item: item.verification_reference):
        if only_current and verification.status != "current":
            continue
        if verification.source_identifier != notice.source_identifier:
            continue
        if verification.version_number != notice.version_number:
            continue
        if not _covers(notice.affected_anchor_path, verification.anchor_path):
            continue
        out.append(verification)
    return out


def _apply_lapses(cfg: AuthorityDeskState, notice: MirroredCurrencyNotice, business_date: str) -> List[Verification]:
    lapsed: List[Verification] = []
    if notice.notice_status != "published" or notice.reliance_effect != "not_permitted":
        return lapsed
    if notice.effective_date > business_date:
        return lapsed
    for verification in _verifications_in_scope(cfg, notice):
        verification.status = "lapsed"
        verification.lapse_notice_reference = notice.notice_reference
        verification.lapse_effective_date = notice.effective_date
        verification.lapse_reason_code = _LAPSE_CODE_BY_KIND[notice.notice_kind]
        verification.lapsed_business_date = business_date
        _append_event(
            cfg,
            "verification",
            verification.verification_reference,
            "verification_lapsed",
            business_date,
            cfg.current_time,
            {
                "notice_reference": notice.notice_reference,
                "effective_date": notice.effective_date,
                "reason_code": _LAPSE_CODE_BY_KIND[notice.notice_kind],
            },
        )
        lapsed.append(verification)
    return lapsed


def _next_verification_reference(cfg: AuthorityDeskState, business_date: str) -> str:
    year = business_date[:4]
    seq = cfg.verification_seq + 1
    while True:
        candidate = f"VRF-{year}-{seq:04d}"
        if candidate not in cfg.verifications and candidate not in cfg.events:
            break
        seq += 1
    cfg.verification_seq = seq
    return candidate


def _next_return_reference(cfg: AuthorityDeskState, business_date: str) -> str:
    year = business_date[:4]
    seq = cfg.return_seq + 1
    while True:
        candidate = f"RTN-{year}-{seq:04d}"
        if candidate not in cfg.returns and candidate not in cfg.events:
            break
        seq += 1
    cfg.return_seq = seq
    return candidate


def _open_returns_for_note(cfg: AuthorityDeskState, note_reference: str) -> List[NoteReturn]:
    rows = [
        record
        for record in cfg.returns.values()
        if record.note_reference == note_reference and record.resolved_by_verification_reference is None
    ]
    rows.sort(key=lambda record: record.return_reference)
    return rows


def _current_verification_for_note(cfg: AuthorityDeskState, note_reference: str) -> Optional[Verification]:
    rows = [
        verification
        for verification in cfg.verifications.values()
        if verification.note_reference == note_reference and verification.status == "current"
    ]
    if not rows:
        return None
    rows.sort(key=lambda verification: verification.verification_reference)
    return rows[-1]


# --------------------------------------------------------------------------- authoring policy


AUTHORING_POLICY = {
    "seed": [
        "/notes",
        "/notices",
        "/verifications",
        "/corrections",
        "/returns",
        "/events",
    ],
    "advance": [
        "/current_time",
        "/notices",
        "/verifications",
        "/corrections",
        "/events",
    ],
    "protected": [
        "/notes/*/note_reference",
        "/notices/*/notice_reference",
        "/verifications/*/verification_reference",
        "/returns/*/return_reference",
    ],
    "collections": {
        "/notes": {"key": "note_reference"},
        "/notices": {"key": "notice_reference"},
        "/verifications": {
            "key": "verification_reference",
            "counter": "/verification_seq",
            "counter_pattern": r"^VRF-\d{4}-(\d{4})$",
            "counter_offset": 0,
        },
        "/returns": {
            "key": "return_reference",
            "counter": "/return_seq",
            "counter_pattern": r"^RTN-\d{4}-(\d{4})$",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits: links, copies and committed history."""
    notes = after.get("notes") or {}
    notices = after.get("notices") or {}
    verifications = after.get("verifications") or {}
    returns = after.get("returns") or {}
    corrections = after.get("corrections") or {}

    for key, note in notes.items():
        if key != note.get("note_reference"):
            raise ValueError(
                f"note {key}: stored under key {key} but note_reference is {note.get('note_reference')}; "
                f"store each note under its own note_reference"
            )
    for key, notice in notices.items():
        if key != notice.get("notice_reference"):
            raise ValueError(
                f"notice {key}: stored under key {key} but notice_reference is {notice.get('notice_reference')}"
            )
    for key, verification in verifications.items():
        reference = verification.get("verification_reference")
        if key != reference:
            raise ValueError(f"verification {reference}: stored under key {key} but verification_reference is {reference}")
        note = notes.get(verification.get("note_reference"))
        if note is None:
            raise ValueError(
                f"verification {reference}: note_reference {verification.get('note_reference')} is not mirrored in /notes"
            )
        for field in ("source_identifier", "version_number", "anchor_path"):
            if verification.get(field) != note.get(field):
                raise ValueError(
                    f"verification {reference}: {field} {verification.get(field)!r} must equal the mirrored note's "
                    f"{note.get(field)!r}"
                )
        if verification.get("status") == "lapsed" and any(
            verification.get(field) is None
            for field in (
                "lapse_notice_reference",
                "lapse_effective_date",
                "lapse_reason_code",
                "lapsed_business_date",
            )
        ):
            raise ValueError(
                f"verification {reference}: a lapsed verification needs lapse_notice_reference, "
                f"lapse_effective_date, lapse_reason_code and lapsed_business_date"
            )
        if verification.get("status") == "withdrawn" and any(
            verification.get(field) is None
            for field in ("withdrawal_reason_code", "withdrawn_business_date")
        ):
            raise ValueError(
                f"verification {reference}: a withdrawn verification needs withdrawal_reason_code and "
                f"withdrawn_business_date"
            )
        if verification.get("outcome") == "verified_with_limitation" and not (
            (verification.get("limitation_statement") or "").strip()
        ):
            raise ValueError(
                f"verification {reference}: outcome verified_with_limitation needs a non-empty limitation_statement"
            )
    for key, record in returns.items():
        if key != record.get("return_reference"):
            raise ValueError(f"return {key}: stored under key {key} but return_reference is {record.get('return_reference')}")
        if record.get("note_reference") not in notes:
            raise ValueError(
                f"return {key}: note_reference {record.get('note_reference')} is not mirrored in /notes"
            )
    for key, rows in corrections.items():
        if key not in verifications:
            raise ValueError(f"corrections for {key}: no verification has that verification_reference")
        numbers = [row.get("revision_number") for row in rows]
        if numbers != list(range(2, len(numbers) + 2)):
            raise ValueError(
                f"corrections for {key}: revision_number must run 2..N in order for each appended revision, got {numbers}"
            )

    for reference, previous in (before.get("verifications") or {}).items():
        current = verifications.get(reference)
        if current is None:
            raise ValueError(f"verification {reference}: committed verifications cannot be removed")
        for field in (
            "matter_reference",
            "note_reference",
            "source_identifier",
            "version_number",
            "anchor_path",
            "proposition",
            "recorded_at",
        ):
            if current.get(field) != previous.get(field):
                raise ValueError(
                    f"verification {reference}: {field} is immutable ({previous.get(field)!r} -> {current.get(field)!r})"
                )
        if previous.get("status") == "withdrawn" and current.get("status") != "withdrawn":
            raise ValueError(f"verification {reference}: a withdrawn verification is terminal and cannot change status")


def advance(state: dict, new_time: str) -> dict:
    """Apply every published, effective notice that removes reliance when the clock reaches its date."""
    cfg = AuthorityDeskState(**state)
    try:
        cfg.current_time = new_time
        today = _business_date(cfg.current_time)
    except (TypeError, ValueError):
        return state
    for notice in sorted(cfg.notices.values(), key=lambda item: (item.effective_date, item.notice_reference)):
        _apply_lapses(cfg, notice, today)
    return cfg.model_dump()


# --------------------------------------------------------------------------- environment


class AuthorityDesk:
    """The supervising attorney's verification desk for the Clearwater Community Legal Clinic."""

    def __init__(self, config: dict) -> None:
        self.config = AuthorityDeskState(**config)

    # ------------------------------------------------------------------ internals

    def _commit(self, cfg: AuthorityDeskState) -> None:
        self.config = AuthorityDeskState(**cfg.model_dump())

    def _today(self) -> str:
        return _business_date(self.config.current_time)

    # ------------------------------------------------------------------ serializers

    @staticmethod
    def _note_dict(note: MirroredSourceNote) -> dict:
        return note.model_dump()

    @staticmethod
    def _notice_dict(notice: MirroredCurrencyNotice) -> dict:
        return notice.model_dump()

    @staticmethod
    def _verification_dict(verification: Verification) -> dict:
        return verification.model_dump()

    @staticmethod
    def _return_dict(record: NoteReturn) -> dict:
        return record.model_dump()

    @staticmethod
    def _event_dict(event: VerificationEvent) -> dict:
        return event.model_dump()

    def _events_for(self, subject_reference: str) -> List[dict]:
        return [self._event_dict(row) for row in self.config.events.get(subject_reference, [])]

    def _notices_for_version(self, source_identifier: str, version_number: int) -> List[dict]:
        rows = [
            notice
            for notice in self.config.notices.values()
            if notice.source_identifier == source_identifier and notice.version_number == version_number
        ]
        rows.sort(key=lambda notice: (notice.effective_date, notice.notice_reference))
        return [self._notice_dict(notice) for notice in rows]

    def _return_rows(self, note_reference: str) -> List[dict]:
        rows = [record for record in self.config.returns.values() if record.note_reference == note_reference]
        rows.sort(key=lambda record: record.return_reference)
        return [self._return_dict(record) for record in rows]

    @staticmethod
    def _paging(page: Optional[int], page_size: Optional[int]) -> tuple:
        current = 1 if page is None else page
        if not isinstance(current, int) or isinstance(current, bool) or current < 1:
            current = 1
        size = 20 if page_size is None else page_size
        if not isinstance(size, int) or isinstance(size, bool) or size < 1:
            size = 20
        if size > 100:
            size = 100
        return current, size

    # ------------------------------------------------------------------ discovery

    @tool
    def get_reference_data(self) -> dict:
        """Reads the desk's closed vocabularies and the clinic clock.

        Returns the clinic time zone and hours, the current instant and local business date, the
        verification statuses and outcomes, the return, lapse and withdrawal reason codes, and the
        notice kinds and reliance-effect labels mirrored from CiteWatch. Never mutates state.
        """
        return {
            "success": True,
            "time_zone": CLINIC_TIME_ZONE,
            "current_time": self.config.current_time,
            "current_business_date": self._today(),
            "clinic_hours": CLINIC_HOURS,
            "verification_statuses": list(VERIFICATION_STATUSES),
            "outcomes": list(OUTCOMES),
            "return_reason_codes": list(RETURN_REASON_CODES),
            "lapse_reason_codes": list(LAPSE_REASON_CODES),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "notice_kinds": list(NOTICE_KINDS),
            "reliance_effects": list(RELIANCE_EFFECTS),
        }

    # ------------------------------------------------------------------ inbound notes

    @tool
    def record_source_note(
        self,
        note_reference: str,
        matter_reference: str,
        source_identifier: str,
        version_number: int,
        anchor_path: str,
        proposition: str,
        note_date: str,
        standing_observed: Literal[
            "permitted", "permitted_with_qualification", "not_permitted", "untracked"
        ],
        status: Literal["current", "superseded", "withdrawn"],
        notice_reference: Optional[str] = None,
        notice_effective_date: Optional[str] = None,
        superseded_by_note_reference: Optional[str] = None,
        replaces_note_reference: Optional[str] = None,
        withdrawn_reason: Optional[str] = None,
    ) -> dict:
        """Mirrors one StatuteShelf source note handed over for verification, keyed on note_reference.

        The first call creates the mirror; a later call re-records peer values for the same reference.
        source_identifier, version_number and anchor_path are immutable per note_reference, and
        matter_reference may change only while no current verification rests on the note. note_date may
        not postdate the current clinic business date.

        Args:
            note_reference: StatuteShelf source-note reference; the identity of the mirror.
            matter_reference: Clinic matter reference exactly as the librarian keyed it.
            source_identifier: StatuteShelf source identifier, e.g. "Fla. Stat. § 83.57".
            version_number: Version of that source the note is keyed to; minimum 1.
            anchor_path: Slash-delimited anchor from most general to most specific, e.g. "/83.57/2".
            proposition: The single proposition the anchor is said to support.
            note_date: Clinic business date the librarian saved the note (YYYY-MM-DD).
            standing_observed: CiteWatch standing read before saving: permitted, permitted_with_qualification, not_permitted or untracked.
            status: Peer note status: current, superseded or withdrawn.
            notice_reference: Notice the standing read named, or null.
            notice_effective_date: Effective date (YYYY-MM-DD) of that notice, or null.
            superseded_by_note_reference: Fresh note that replaces this one, or null.
            replaces_note_reference: Earlier note this one replaces, or null.
            withdrawn_reason: Peer-stated withdrawal reason, or null.

        Returns:
            {success, note, created, open_returns} where note is the mirrored record and open_returns
            lists unresolved NoteReturn records for it.
        """
        for name, value in (
            ("note_reference", note_reference),
            ("matter_reference", matter_reference),
            ("source_identifier", source_identifier),
            ("anchor_path", anchor_path),
            ("proposition", proposition),
            ("note_date", note_date),
            ("standing_observed", standing_observed),
            ("status", status),
        ):
            if not isinstance(value, str):
                return _error("invalid_argument", f"{name} must be a string.", name)
        if not isinstance(version_number, int) or isinstance(version_number, bool) or version_number < 1:
            return _error("invalid_argument", "version_number must be an integer of at least 1.", "version_number")
        if standing_observed not in STANDING_LABELS:
            return _error(
                "invalid_standing",
                "standing_observed must be one of: " + ", ".join(STANDING_LABELS) + ".",
                "standing_observed",
            )
        if status not in NOTE_STATUSES:
            return _error(
                "invalid_note_status",
                "status must be one of: " + ", ".join(NOTE_STATUSES) + ".",
                "status",
            )
        try:
            note_date = _require_date(note_date)
        except ValueError as exc:
            return _error("invalid_note_date", f"note_date {exc}.", "note_date")
        if notice_effective_date is not None:
            if not isinstance(notice_effective_date, str):
                return _error("invalid_argument", "notice_effective_date must be a string or null.", "notice_effective_date")
            try:
                notice_effective_date = _require_date(notice_effective_date)
            except ValueError as exc:
                return _error("invalid_notice_effective_date", f"notice_effective_date {exc}.", "notice_effective_date")
        for name, value in (
            ("notice_reference", notice_reference),
            ("superseded_by_note_reference", superseded_by_note_reference),
            ("replaces_note_reference", replaces_note_reference),
            ("withdrawn_reason", withdrawn_reason),
        ):
            if value is not None and not isinstance(value, str):
                return _error("invalid_argument", f"{name} must be a string or null.", name)

        today = self._today()
        if note_date > today:
            return _error(
                "note_date_in_future",
                f"note_date {note_date} postdates the current clinic business date {today}.",
                "note_date",
            )

        cfg = self.config.model_copy(deep=True)
        existing = cfg.notes.get(note_reference)
        if existing is not None:
            for field, supplied in (
                ("source_identifier", source_identifier),
                ("version_number", version_number),
                ("anchor_path", anchor_path),
            ):
                if getattr(existing, field) != supplied:
                    return _error(
                        "note_binding_locked",
                        f"{field} is immutable per note_reference; save a fresh note for a new version or anchor.",
                        field,
                    )
            if existing.matter_reference != matter_reference:
                blocking = _current_verification_for_note(cfg, note_reference)
                if blocking is not None:
                    return _error(
                        "note_binding_locked",
                        "matter_reference cannot change while a current verification rests on this note; "
                        f"withdraw verification {blocking.verification_reference} first.",
                        "matter_reference",
                    )

        note = MirroredSourceNote(
            note_reference=note_reference,
            matter_reference=matter_reference,
            source_identifier=source_identifier,
            version_number=version_number,
            anchor_path=anchor_path,
            proposition=proposition,
            note_date=note_date,
            standing_observed=standing_observed,
            notice_reference=notice_reference,
            notice_effective_date=notice_effective_date,
            status=status,
            superseded_by_note_reference=superseded_by_note_reference,
            replaces_note_reference=replaces_note_reference,
            withdrawn_reason=withdrawn_reason,
            mirrored_at=cfg.current_time,
        )
        cfg.notes[note_reference] = note
        _append_event(
            cfg,
            "source_note",
            note_reference,
            "note_rerecorded" if existing is not None else "note_recorded",
            today,
            cfg.current_time,
            {
                "matter_reference": matter_reference,
                "status": status,
                "version_number": str(version_number),
            },
        )
        self._commit(cfg)
        return {
            "success": True,
            "note": self._note_dict(note),
            "created": existing is None,
            "open_returns": [self._return_dict(row) for row in _open_returns_for_note(self.config, note_reference)],
        }

    @tool
    def get_source_note(self, note_reference: str) -> dict:
        """Opens one mirrored source note with its standing evidence, returns and verification.

        Args:
            note_reference: Source-note reference handed over by the librarian.

        Returns:
            {success, note, verification, returns, notices, events}: the mirrored note, the current
            verification on it (or null), every NoteReturn for it, the mirrored notices for its exact
            source version, and its event trail.
        """
        if not isinstance(note_reference, str):
            return _error("invalid_argument", "note_reference must be a string.", "note_reference")
        note = self.config.notes.get(note_reference)
        if note is None:
            return _error(
                "note_not_found",
                "No mirrored source note has that note_reference.",
                "note_reference",
            )
        verification = _current_verification_for_note(self.config, note_reference)
        return {
            "success": True,
            "note": self._note_dict(note),
            "verification": (
                {
                    "verification_reference": verification.verification_reference,
                    "status": verification.status,
                    "verified_as_of_date": verification.verified_as_of_date,
                    "outcome": verification.outcome,
                    "revision_number": verification.revision_number,
                }
                if verification is not None
                else None
            ),
            "returns": self._return_rows(note_reference),
            "notices": self._notices_for_version(note.source_identifier, note.version_number),
            "events": self._events_for(note_reference),
        }

    @tool
    def list_source_notes(
        self,
        matter_reference: Optional[str] = None,
        source_identifier: Optional[str] = None,
        version_number: Optional[int] = None,
        status: Optional[Literal["current", "superseded", "withdrawn"]] = None,
        review_state: Optional[Literal["unverified", "returned", "verified", "note_not_current"]] = None,
        note_date_from: Optional[str] = None,
        note_date_to: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Lists the attorney's queue of mirrored librarian notes, newest note_date first.

        All filters combine with AND; a status or review_state outside the closed vocabulary is refused
        and a filter that matches nothing yields an empty page.

        Args:
            matter_reference: Restrict to notes keyed to this clinic matter reference.
            source_identifier: Restrict to notes on this source identifier.
            version_number: Restrict to notes on this exact version.
            status: Restrict to peer note status: current, superseded or withdrawn.
            review_state: Restrict to unverified, returned, verified or note_not_current.
            note_date_from: Inclusive earliest note_date (YYYY-MM-DD).
            note_date_to: Inclusive latest note_date (YYYY-MM-DD).
            page: 1-based page, default 1.
            page_size: Rows per page, default 20, maximum 100.

        Returns:
            {notes, page, page_size, total} where each row carries note_reference, matter_reference,
            source_identifier, version_number, anchor_path, note_date, status, standing_observed,
            review_state, open_return_reference and verification_reference.
        """
        if version_number is not None and (not isinstance(version_number, int) or isinstance(version_number, bool)):
            return _error("invalid_argument", "version_number must be an integer.", "version_number")
        if status is not None and status not in NOTE_STATUSES:
            return _error(
                "invalid_note_status",
                "status must be one of: " + ", ".join(NOTE_STATUSES) + ".",
                "status",
            )
        if review_state is not None and review_state not in REVIEW_STATES:
            return _error(
                "invalid_review_state",
                "review_state must be one of: " + ", ".join(REVIEW_STATES) + ".",
                "review_state",
            )
        for name, value in (("note_date_from", note_date_from), ("note_date_to", note_date_to)):
            if value is not None:
                if not isinstance(value, str):
                    return _error("invalid_argument", f"{name} must be a string or null.", name)
                try:
                    _require_date(value)
                except ValueError as exc:
                    return _error("invalid_date", f"{name} {exc}.", name)
        current_page, size = self._paging(page, page_size)
        rows: List[dict] = []
        notes = sorted(
            self.config.notes.values(),
            key=lambda note: (note.note_date, note.note_reference),
            reverse=True,
        )
        for note in notes:
            if matter_reference is not None and note.matter_reference != matter_reference:
                continue
            if source_identifier is not None and note.source_identifier != source_identifier:
                continue
            if version_number is not None and note.version_number != version_number:
                continue
            if status is not None and note.status != status:
                continue
            if note_date_from is not None and note.note_date < note_date_from:
                continue
            if note_date_to is not None and note.note_date > note_date_to:
                continue
            open_return = _open_returns_for_note(self.config, note.note_reference)
            verification = _current_verification_for_note(self.config, note.note_reference)
            if note.status != "current":
                state = "note_not_current"
            elif verification is not None:
                state = "verified"
            elif open_return:
                state = "returned"
            else:
                state = "unverified"
            if review_state is not None and state != review_state:
                continue
            rows.append(
                {
                    "note_reference": note.note_reference,
                    "matter_reference": note.matter_reference,
                    "source_identifier": note.source_identifier,
                    "version_number": note.version_number,
                    "anchor_path": note.anchor_path,
                    "note_date": note.note_date,
                    "status": note.status,
                    "standing_observed": note.standing_observed,
                    "review_state": state,
                    "open_return_reference": open_return[-1].return_reference if open_return else None,
                    "verification_reference": verification.verification_reference if verification is not None else None,
                }
            )
        start = (current_page - 1) * size
        return {
            "success": True,
            "notes": rows[start : start + size],
            "page": current_page,
            "page_size": size,
            "total": len(rows),
        }

    # ------------------------------------------------------------------ inbound notices

    @tool
    def record_currency_notice(
        self,
        notice_reference: str,
        current_revision_number: int,
        source_identifier: str,
        version_number: int,
        notice_kind: Literal["amended", "repealed", "overruled", "receded_from"],
        reliance_effect: Literal["permitted", "permitted_with_qualification", "not_permitted"],
        effective_date: str,
        notice_status: Literal["published", "withdrawn"],
        affected_anchor_path: Optional[str] = None,
        successor_version_number: Optional[int] = None,
        authority_citation: Optional[str] = None,
    ) -> dict:
        """Mirrors one CiteWatch currency notice and lapses verifications it removes reliance from.

        A higher current_revision_number replaces the mirrored revision and recomputes standing from the
        corrected values; an equal revision changes nothing; a lower revision is refused. A published
        notice whose reliance_effect is not_permitted and whose effective_date is on or before the
        current clinic business date lapses every current verification on that exact source version and
        anchor within this call; a future effective_date is mirrored as pending and lapses nothing yet.

        Args:
            notice_reference: CiteWatch notice reference; the identity stamped on any verification it lapses.
            current_revision_number: CiteWatch revision of the notice; higher replaces the mirror, lower is refused.
            source_identifier: Source the notice is keyed to; must match the version the affected verifications cite.
            version_number: Exact source version the notice is keyed to.
            notice_kind: amended, repealed, overruled or receded_from; maps to the lapse reason code.
            reliance_effect: permitted, permitted_with_qualification or not_permitted.
            effective_date: Local calendar date the effect takes hold (YYYY-MM-DD).
            notice_status: published or withdrawn; a withdrawn notice lapses nothing.
            affected_anchor_path: Anchor the notice is scoped to, or null for the whole version.
            successor_version_number: Version the notice points to, or null; quoted in return guidance.
            authority_citation: Peer citation text for the notice, shown in readbacks.

        Returns:
            {success, notice, lapsed_verifications, pending_verification_count}: the stored notice, the
            verifications lapsed by this call, and how many current verifications still wait on a pending
            effective date.
        """
        for name, value in (
            ("notice_reference", notice_reference),
            ("source_identifier", source_identifier),
            ("notice_kind", notice_kind),
            ("reliance_effect", reliance_effect),
            ("effective_date", effective_date),
            ("notice_status", notice_status),
        ):
            if not isinstance(value, str):
                return _error("invalid_argument", f"{name} must be a string.", name)
        if not isinstance(current_revision_number, int) or isinstance(current_revision_number, bool) or current_revision_number < 1:
            return _error("invalid_argument", "current_revision_number must be an integer of at least 1.", "current_revision_number")
        if not isinstance(version_number, int) or isinstance(version_number, bool) or version_number < 1:
            return _error("invalid_argument", "version_number must be an integer of at least 1.", "version_number")
        if successor_version_number is not None and (
            not isinstance(successor_version_number, int) or isinstance(successor_version_number, bool)
        ):
            return _error("invalid_argument", "successor_version_number must be an integer or null.", "successor_version_number")
        if notice_kind not in NOTICE_KINDS:
            return _error("invalid_notice_kind", "notice_kind must be one of: " + ", ".join(NOTICE_KINDS) + ".", "notice_kind")
        if reliance_effect not in RELIANCE_EFFECTS:
            return _error(
                "invalid_reliance_effect",
                "reliance_effect must be one of: " + ", ".join(RELIANCE_EFFECTS) + ".",
                "reliance_effect",
            )
        if notice_status not in ("published", "withdrawn"):
            return _error("invalid_notice_status", "notice_status must be published or withdrawn.", "notice_status")
        try:
            effective_date = _require_date(effective_date)
        except ValueError as exc:
            return _error("invalid_effective_date", f"effective_date {exc}.", "effective_date")
        for name, value in (
            ("affected_anchor_path", affected_anchor_path),
            ("authority_citation", authority_citation),
        ):
            if value is not None and not isinstance(value, str):
                return _error("invalid_argument", f"{name} must be a string or null.", name)

        cfg = self.config.model_copy(deep=True)
        existing = cfg.notices.get(notice_reference)
        if existing is not None and current_revision_number < existing.current_revision_number:
            return _error(
                "notice_revision_conflict",
                "A stored revision of this notice is newer than the revision supplied.",
                "current_revision_number",
            )
        if existing is not None and current_revision_number == existing.current_revision_number:
            return {
                "success": True,
                "notice": self._notice_dict(existing),
                "lapsed_verifications": [],
                "pending_verification_count": self._pending_count(existing, self._today()),
            }

        today = self._today()
        notice = MirroredCurrencyNotice(
            notice_reference=notice_reference,
            current_revision_number=current_revision_number,
            source_identifier=source_identifier,
            version_number=version_number,
            notice_kind=notice_kind,
            reliance_effect=reliance_effect,
            effective_date=effective_date,
            affected_anchor_path=affected_anchor_path,
            successor_version_number=successor_version_number,
            authority_citation=authority_citation,
            notice_status=notice_status,
            mirrored_at=cfg.current_time,
        )
        cfg.notices[notice_reference] = notice
        _append_event(
            cfg,
            "currency_notice",
            notice_reference,
            "notice_rerecorded" if existing is not None else "notice_recorded",
            today,
            cfg.current_time,
            {
                "source_identifier": source_identifier,
                "version_number": str(version_number),
                "reliance_effect": reliance_effect,
                "notice_status": notice_status,
                "effective_date": effective_date,
                "current_revision_number": str(current_revision_number),
            },
        )
        lapsed = _apply_lapses(cfg, notice, today)
        self._commit(cfg)
        return {
            "success": True,
            "notice": self._notice_dict(notice),
            "lapsed_verifications": [
                {
                    "verification_reference": item.verification_reference,
                    "matter_reference": item.matter_reference,
                    "note_reference": item.note_reference,
                    "status": item.status,
                    "lapse_notice_reference": item.lapse_notice_reference,
                    "lapse_effective_date": item.lapse_effective_date,
                    "lapse_reason_code": item.lapse_reason_code,
                }
                for item in lapsed
            ],
            "pending_verification_count": self._pending_count(notice, today),
        }

    def _pending_count(self, notice: MirroredCurrencyNotice, today: str) -> int:
        if notice.notice_status != "published" or notice.reliance_effect != "not_permitted":
            return 0
        if notice.effective_date <= today:
            return 0
        return len(_verifications_in_scope(self.config, notice))

    @tool
    def list_currency_notices(
        self,
        source_identifier: Optional[str] = None,
        version_number: Optional[int] = None,
        notice_status: Optional[Literal["published", "withdrawn"]] = None,
        pending_only: Optional[bool] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Lists mirrored CiteWatch notices, newest effective_date first.

        All filters combine with AND; a notice_status outside the closed vocabulary is refused and a
        filter that matches nothing yields an empty page.

        Args:
            source_identifier: Restrict to notices for this source identifier.
            version_number: Restrict to notices for this exact version.
            notice_status: Restrict to published or withdrawn notices.
            pending_only: When true, only published notices whose effective_date is after the current clinic business date; default false.
            page: 1-based page, default 1.
            page_size: Rows per page, default 20, maximum 100.

        Returns:
            {notices, page, page_size, total} where each row is the mirrored notice plus
            affected_verification_count, the current verifications its scope covers.
        """
        if version_number is not None and (not isinstance(version_number, int) or isinstance(version_number, bool)):
            return _error("invalid_argument", "version_number must be an integer.", "version_number")
        if pending_only is not None and not isinstance(pending_only, bool):
            return _error("invalid_argument", "pending_only must be a boolean or null.", "pending_only")
        if notice_status is not None and notice_status not in NOTICE_STATUS_VALUES:
            return _error(
                "invalid_notice_status",
                "notice_status must be one of: " + ", ".join(NOTICE_STATUS_VALUES) + ".",
                "notice_status",
            )
        today = self._today()
        current_page, size = self._paging(page, page_size)
        rows: List[dict] = []
        notices = sorted(
            self.config.notices.values(),
            key=lambda notice: (notice.effective_date, notice.notice_reference),
            reverse=True,
        )
        for notice in notices:
            if source_identifier is not None and notice.source_identifier != source_identifier:
                continue
            if version_number is not None and notice.version_number != version_number:
                continue
            if notice_status is not None and notice.notice_status != notice_status:
                continue
            if pending_only:
                if notice.notice_status != "published" or notice.effective_date <= today:
                    continue
            row = self._notice_dict(notice)
            row["affected_verification_count"] = len(_verifications_in_scope(self.config, notice))
            rows.append(row)
        start = (current_page - 1) * size
        return {
            "success": True,
            "notices": rows[start : start + size],
            "page": current_page,
            "page_size": size,
            "total": len(rows),
        }

    @tool
    def get_currency_standing(
        self,
        source_identifier: str,
        version_number: int,
        anchor_path: Optional[str] = None,
        as_of_date: Optional[str] = None,
    ) -> dict:
        """Reads whether reliance is permitted for one exact source version and anchor.

        Combines the mirrored notes' standing baseline for that source and version with every mirrored
        notice, honouring anchor scope and effective_date against the as-of date. A notice with a future
        effective date is reported as pending and does not yet block reliance.

        Args:
            source_identifier: Source identifier, e.g. "Fla. Stat. § 83.57".
            version_number: Exact source version to read standing for.
            anchor_path: Anchor to test scope against; omit to read the whole version.
            as_of_date: Clinic business date to evaluate as of (YYYY-MM-DD); defaults to the current business date.

        Returns:
            {success, tracked, permitted, reliance_label, governing_notice_reference,
            governing_notice_kind, governing_effective_date, successor_version_number, pending_notices,
            reason, as_of_date} for the requested version and anchor.
        """
        if not isinstance(source_identifier, str):
            return _error("invalid_argument", "source_identifier must be a string.", "source_identifier")
        if not isinstance(version_number, int) or isinstance(version_number, bool) or version_number < 1:
            return _error("invalid_argument", "version_number must be an integer of at least 1.", "version_number")
        if anchor_path is not None and not isinstance(anchor_path, str):
            return _error("invalid_argument", "anchor_path must be a string or null.", "anchor_path")
        today = self._today()
        if as_of_date is None:
            as_of = today
        else:
            if not isinstance(as_of_date, str):
                return _error("invalid_argument", "as_of_date must be a string or null.", "as_of_date")
            try:
                as_of = _require_date(as_of_date)
            except ValueError as exc:
                return _error("invalid_as_of_date", f"as_of_date {exc}.", "as_of_date")
            if as_of > today:
                return _error(
                    "invalid_as_of_date",
                    "as_of_date may not postdate the current clinic business date.",
                    "as_of_date",
                )
        standing = _standing(self.config, source_identifier, version_number, anchor_path, as_of)
        result = {"success": True}
        result.update(standing)
        return result

    # ------------------------------------------------------------------ core lifecycle

    def _make_return(
        self,
        cfg: AuthorityDeskState,
        note: MirroredSourceNote,
        matter_reference: str,
        reason_code: str,
        reason: str,
        required_action: str,
    ) -> NoteReturn:
        today = _business_date(cfg.current_time)
        record = NoteReturn(
            return_reference=_next_return_reference(cfg, today),
            note_reference=note.note_reference,
            matter_reference=matter_reference,
            reason_code=reason_code,
            reason=reason,
            required_action=required_action,
            decided_business_date=today,
            decided_at=cfg.current_time,
        )
        cfg.returns[record.return_reference] = record
        _append_event(
            cfg,
            "source_note",
            note.note_reference,
            "note_returned",
            today,
            cfg.current_time,
            {"return_reference": record.return_reference, "reason_code": reason_code},
        )
        return record

    @tool
    def verify_source_note(
        self,
        matter_reference: str,
        note_reference: str,
        verified_as_of_date: str,
        outcome: Literal["verified", "verified_with_limitation"],
        limitation_statement: Optional[str] = None,
        replaces_verification_reference: Optional[str] = None,
    ) -> dict:
        """Records the attorney's per-matter verification of one mirrored source note.

        The note must be peer-current, keyed to the same matter, and its exact source version and anchor
        must permit reliance as of verified_as_of_date. A note that already carries a current verification
        is refused and nothing is stored. A note that fails another eligibility rule is not verified: the
        call succeeds as a completed negative outcome (result note_returned) storing a NoteReturn and
        minting no verification reference. A malformed request is refused and changes nothing.

        Args:
            matter_reference: Clinic matter the attorney is verifying for; must equal the note's matter_reference exactly.
            note_reference: The mirrored source note being judged; from list_source_notes or the librarian's handoff.
            verified_as_of_date: Clinic business date the judgment is made as of (YYYY-MM-DD); between the note_date and the current business date.
            outcome: verified or verified_with_limitation; the latter requires limitation_statement.
            limitation_statement: Attorney's wording of the limitation; required and non-empty when outcome is verified_with_limitation, otherwise null or omitted.
            replaces_verification_reference: Lapsed or withdrawn predecessor on the same matter and source this judgment supersedes, or null.

        Returns:
            {success, result, verification, return_record, resolved_return_reference}: result is
            verification_recorded with the new VRF-YYYY-NNNN, or note_returned with the stored NoteReturn.
        """
        for name, value in (("matter_reference", matter_reference), ("note_reference", note_reference)):
            if not isinstance(value, str):
                return _error("invalid_argument", f"{name} must be a string.", name)
        if not isinstance(verified_as_of_date, str):
            return _error("invalid_argument", "verified_as_of_date must be a string.", "verified_as_of_date")
        try:
            verified_as_of_date = _require_date(verified_as_of_date)
        except ValueError as exc:
            return _error("invalid_verified_as_of_date", f"verified_as_of_date {exc}.", "verified_as_of_date")
        if outcome not in OUTCOMES:
            return _error("invalid_outcome", "outcome must be one of: " + ", ".join(OUTCOMES) + ".", "outcome")
        if limitation_statement is not None and not isinstance(limitation_statement, str):
            return _error("invalid_argument", "limitation_statement must be a string or null.", "limitation_statement")
        if replaces_verification_reference is not None and not isinstance(replaces_verification_reference, str):
            return _error(
                "invalid_argument",
                "replaces_verification_reference must be a string or null.",
                "replaces_verification_reference",
            )
        if outcome == "verified_with_limitation" and not (limitation_statement or "").strip():
            return _error(
                "limitation_required",
                "outcome verified_with_limitation requires a non-empty limitation_statement.",
                "limitation_statement",
            )
        if outcome == "verified" and limitation_statement is not None:
            return _error(
                "limitation_not_allowed",
                "outcome verified takes no limitation_statement; use verified_with_limitation or omit it.",
                "limitation_statement",
            )

        note = self.config.notes.get(note_reference)
        if note is None:
            return _error(
                "note_not_found",
                "No mirrored source note has that note_reference; record the librarian's handoff first.",
                "note_reference",
            )

        cfg = self.config.model_copy(deep=True)
        today = _business_date(cfg.current_time)

        existing_current = _current_verification_for_note(cfg, note.note_reference)
        if existing_current is not None:
            return _error(
                "note_already_verified",
                f"This note already carries current verification {existing_current.verification_reference}; "
                "withdraw that verification before recording another judgment on the same note.",
                "note_reference",
            )

        def returned(code: str, reason: str, action: str) -> dict:
            record = self._make_return(cfg, note, matter_reference, code, reason, action)
            self._commit(cfg)
            return {
                "success": True,
                "result": "note_returned",
                "verification": None,
                "return_record": self._return_dict(record),
                "resolved_return_reference": None,
            }

        if verified_as_of_date > today:
            return returned(
                "verified_date_infeasible",
                f"verified_as_of_date {verified_as_of_date} postdates the current clinic business date {today}.",
                f"Present the note again with a verified_as_of_date on or before {today}.",
            )
        if verified_as_of_date < note.note_date:
            return returned(
                "verified_date_infeasible",
                f"verified_as_of_date {verified_as_of_date} precedes the note date {note.note_date}; "
                "a note cannot be verified before it was saved.",
                f"Present the note again with a verified_as_of_date on or after {note.note_date}.",
            )
        if note.status == "superseded":
            successor = note.superseded_by_note_reference
            return returned(
                "note_superseded",
                f"StatuteShelf note {note.note_reference} is superseded"
                + (f" by {successor}" if successor else "") + ".",
                f"Present the fresh note {successor} for verification." if successor else "Present the librarian's fresh note for verification.",
            )
        if note.status == "withdrawn":
            return returned(
                "note_withdrawn",
                f"StatuteShelf note {note.note_reference} was withdrawn"
                + (f": {note.withdrawn_reason}" if note.withdrawn_reason else "."),
                "Ask the librarian to save a fresh note on a source version that permits reliance.",
            )
        if note.matter_reference != matter_reference:
            return returned(
                "note_matter_mismatch",
                f"Note {note.note_reference} is keyed to matter {note.matter_reference}, not {matter_reference}; "
                "notes are never borrowed across matters.",
                f"Correct the note's matter reference to {matter_reference}, or present the note keyed to that matter.",
            )

        standing = _standing(cfg, note.source_identifier, note.version_number, note.anchor_path, verified_as_of_date)
        if not standing["tracked"]:
            return returned(
                "standing_untracked",
                f"CiteWatch does not track {note.source_identifier} version {note.version_number}; "
                "reliance cannot be confirmed for this version.",
                "Ask the legal editor to publish CiteWatch coverage for this version, then present a fresh note.",
            )
        if not standing["permitted"]:
            governing = standing.get("governing_notice_reference") or "(unnamed notice)"
            effective = standing.get("governing_effective_date") or "an unspecified date"
            successor_version = standing.get("successor_version_number")
            anchor_scoped = any(
                notice.notice_reference == standing.get("governing_notice_reference") and _segments(notice.affected_anchor_path)
                for notice in cfg.notices.values()
            )
            code = "notice_removes_reliance" if anchor_scoped else "superseded_source"
            reason = (
                f"CiteWatch notice {governing} ({standing.get('governing_notice_kind') or 'notice'}, effective {effective}) "
                f"removes reliance on {note.source_identifier} version {note.version_number} at anchor {note.anchor_path}."
            )
            if successor_version:
                action = f"Save a fresh note on version {successor_version} and present it for verification."
            else:
                action = "Save a fresh note on a source version that permits reliance and present it for verification."
            return returned(code, reason, action)

        if standing["reliance_label"] == "permitted_with_qualification" and outcome != "verified_with_limitation":
            return _error(
                "limitation_required",
                f"CiteWatch notice {standing.get('governing_notice_reference')} permits reliance only under a "
                "qualification; record outcome verified_with_limitation with the limitation_statement.",
                "outcome",
            )

        if replaces_verification_reference is not None:
            predecessor = cfg.verifications.get(replaces_verification_reference)
            if predecessor is None:
                return _error(
                    "replaces_verification_not_found",
                    "No verification has that replaces_verification_reference.",
                    "replaces_verification_reference",
                )
            if predecessor.status == "current":
                return _error(
                    "replaces_verification_not_terminal",
                    f"Verification {replaces_verification_reference} is still current; only a lapsed or withdrawn "
                    "verification can be replaced.",
                    "replaces_verification_reference",
                )
            if predecessor.matter_reference != matter_reference:
                return _error(
                    "replaces_verification_matter_mismatch",
                    f"Verification {replaces_verification_reference} belongs to matter {predecessor.matter_reference}, "
                    f"not {matter_reference}.",
                    "replaces_verification_reference",
                )
            if predecessor.source_identifier != note.source_identifier:
                return _error(
                    "replaces_verification_source_mismatch",
                    f"Verification {replaces_verification_reference} rests on {predecessor.source_identifier}, "
                    f"not {note.source_identifier}.",
                    "replaces_verification_reference",
                )

        same_authority = [
            verification
            for verification in cfg.verifications.values()
            if verification.status == "current"
            and verification.matter_reference == matter_reference
            and verification.source_identifier == note.source_identifier
            and verification.version_number == note.version_number
            and verification.anchor_path == note.anchor_path
        ]
        same_authority.sort(key=lambda verification: verification.verification_reference)
        duplicate = same_authority[-1] if same_authority else None
        if duplicate is not None:
            return returned(
                "duplicate_verification",
                f"Verification {duplicate.verification_reference} already stands current for this note and authority; "
                "a second live judgment is not recorded.",
                "Cite the existing verification, or withdraw it before recording a replacement.",
            )

        reference = _next_verification_reference(cfg, today)
        verification = Verification(
            verification_reference=reference,
            matter_reference=matter_reference,
            note_reference=note.note_reference,
            source_identifier=note.source_identifier,
            version_number=note.version_number,
            anchor_path=note.anchor_path,
            proposition=note.proposition,
            verified_as_of_date=verified_as_of_date,
            outcome=outcome,
            limitation_statement=(limitation_statement if outcome == "verified_with_limitation" else None),
            governing_notice_reference=standing.get("governing_notice_reference"),
            status="current",
            replaces_verification_reference=replaces_verification_reference,
            revision_number=1,
            recorded_at=cfg.current_time,
        )
        cfg.verifications[reference] = verification
        _append_event(
            cfg,
            "verification",
            reference,
            "verification_recorded",
            today,
            cfg.current_time,
            {
                "matter_reference": matter_reference,
                "note_reference": note.note_reference,
                "outcome": outcome,
            },
        )
        resolved_reference: Optional[str] = None
        for record in _open_returns_for_note(cfg, note.note_reference):
            record.resolved_by_verification_reference = reference
            record.resolved_business_date = today
            resolved_reference = record.return_reference
            _append_event(
                cfg,
                "source_note",
                note.note_reference,
                "note_return_resolved",
                today,
                cfg.current_time,
                {"return_reference": record.return_reference, "verification_reference": reference},
            )
        self._commit(cfg)
        return {
            "success": True,
            "result": "verification_recorded",
            "verification": self._verification_dict(verification),
            "return_record": None,
            "resolved_return_reference": resolved_reference,
        }

    @tool
    def return_source_note(
        self,
        note_reference: str,
        matter_reference: str,
        reason_code: Literal[
            "note_superseded",
            "note_withdrawn",
            "superseded_source",
            "notice_removes_reliance",
            "standing_untracked",
            "note_matter_mismatch",
            "anchor_not_covered",
            "proposition_not_supported",
            "duplicate_verification",
            "verified_date_infeasible",
        ],
        reason: str,
        required_action: str,
    ) -> dict:
        """Stores the attorney's refusal of a note with a coded reason and required remedial action.

        Mints no verification reference. A note that already carries a current verification cannot be
        returned; an open return for the same note and matter is not duplicated.

        Args:
            note_reference: The mirrored note being returned to the librarian.
            matter_reference: The clinic matter the attorney was verifying for; may differ from the note's matter_reference.
            reason_code: Closed code from get_reference_data return_reason_codes.
            reason: Attorney's stated reason; quote the governing notice reference and effective date when one applies.
            required_action: What the librarian must do upstream, e.g. save a fresh note on the successor version.

        Returns:
            {success, result, created, return_record}: result is note_returned and return_record carries the
            RTN-YYYY-NNNN reference, reason code and required action.
        """
        for name, value in (
            ("note_reference", note_reference),
            ("matter_reference", matter_reference),
            ("reason_code", reason_code),
            ("reason", reason),
            ("required_action", required_action),
        ):
            if not isinstance(value, str):
                return _error("invalid_argument", f"{name} must be a string.", name)
        if reason_code not in RETURN_REASON_CODES:
            return _error(
                "invalid_reason_code",
                "reason_code must be one of: " + ", ".join(RETURN_REASON_CODES) + ".",
                "reason_code",
            )
        note = self.config.notes.get(note_reference)
        if note is None:
            return _error(
                "note_not_found",
                "No mirrored source note has that note_reference; record the librarian's handoff first.",
                "note_reference",
            )
        existing = _current_verification_for_note(self.config, note_reference)
        if existing is not None:
            return _error(
                "note_already_verified",
                f"This note carries current verification {existing.verification_reference} and cannot be returned; "
                "withdraw it first if it is wrong.",
                "note_reference",
            )
        cfg = self.config.model_copy(deep=True)
        for record in _open_returns_for_note(cfg, note_reference):
            if record.matter_reference == matter_reference:
                self._commit(cfg)
                return {
                    "success": True,
                    "result": "note_returned",
                    "created": False,
                    "return_record": self._return_dict(record),
                }
        record = self._make_return(cfg, note, matter_reference, reason_code, reason, required_action)
        self._commit(cfg)
        return {
            "success": True,
            "result": "note_returned",
            "created": True,
            "return_record": self._return_dict(record),
        }

    # ------------------------------------------------------------------ readbacks

    @tool
    def get_verification(self, verification_reference: str, include_events: Optional[bool] = None) -> dict:
        """Reads one verification with the note it rests on and its current CiteWatch standing.

        Args:
            verification_reference: Verification reference, e.g. VRF-2026-0007.
            include_events: Include the append-only event trail; default false.

        Returns:
            {success, verification, note, standing, replaces_verification, replaced_by_verification_reference,
            corrections, events}: standing is read as of the current clinic business date, and
            replaced_by_verification_reference names the live judgment that superseded this one.
        """
        if not isinstance(verification_reference, str):
            return _error("invalid_argument", "verification_reference must be a string.", "verification_reference")
        if include_events is not None and not isinstance(include_events, bool):
            return _error("invalid_argument", "include_events must be a boolean or null.", "include_events")
        verification = self.config.verifications.get(verification_reference)
        if verification is None:
            return _error(
                "verification_not_found",
                "No verification has that verification_reference.",
                "verification_reference",
            )
        today = self._today()
        note = self.config.notes.get(verification.note_reference)
        standing = _standing(
            self.config,
            verification.source_identifier,
            verification.version_number,
            verification.anchor_path,
            today,
        )
        successors = [
            item.verification_reference
            for item in self.config.verifications.values()
            if item.replaces_verification_reference == verification.verification_reference
        ]
        successors.sort()
        predecessor = None
        if verification.replaces_verification_reference:
            earlier = self.config.verifications.get(verification.replaces_verification_reference)
            if earlier is not None:
                predecessor = {
                    "verification_reference": earlier.verification_reference,
                    "matter_reference": earlier.matter_reference,
                    "note_reference": earlier.note_reference,
                    "status": earlier.status,
                    "source_identifier": earlier.source_identifier,
                    "version_number": earlier.version_number,
                }
        return {
            "success": True,
            "verification": self._verification_dict(verification),
            "note": (
                {
                    "note_reference": note.note_reference,
                    "matter_reference": note.matter_reference,
                    "status": note.status,
                    "note_date": note.note_date,
                    "source_identifier": note.source_identifier,
                    "version_number": note.version_number,
                    "anchor_path": note.anchor_path,
                    "standing_observed": note.standing_observed,
                    "superseded_by_note_reference": note.superseded_by_note_reference,
                    "withdrawn_reason": note.withdrawn_reason,
                }
                if note is not None
                else None
            ),
            "standing": standing,
            "replaces_verification": predecessor,
            "replaced_by_verification_reference": successors[-1] if successors else None,
            "corrections": [
                row.model_dump() for row in self.config.corrections.get(verification_reference, [])
            ],
            "events": self._events_for(verification_reference) if include_events else [],
        }

    @tool
    def list_verifications(
        self,
        matter_reference: Optional[str] = None,
        status: Optional[Literal["current", "lapsed", "withdrawn"]] = None,
        source_identifier: Optional[str] = None,
        version_number: Optional[int] = None,
        verified_from: Optional[str] = None,
        verified_to: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Lists verifications by matter, status, source or verified-date range, newest first.

        Filters combine with AND; a status outside the closed vocabulary is refused and a filter that
        matches nothing yields an empty page.

        Args:
            matter_reference: Restrict to this clinic matter reference.
            status: Restrict to current, lapsed or withdrawn.
            source_identifier: Restrict to verifications on this source identifier.
            version_number: Restrict to verifications on this exact version.
            verified_from: Inclusive earliest verified_as_of_date (YYYY-MM-DD).
            verified_to: Inclusive latest verified_as_of_date (YYYY-MM-DD).
            page: 1-based page, default 1.
            page_size: Rows per page, default 20, maximum 100.

        Returns:
            {verifications, page, page_size, total} where each row carries the reference, matter, note,
            source identifier, version, anchor, verified_as_of_date, outcome, status and lapse notice.
        """
        if version_number is not None and (not isinstance(version_number, int) or isinstance(version_number, bool)):
            return _error("invalid_argument", "version_number must be an integer.", "version_number")
        if status is not None and status not in VERIFICATION_STATUSES:
            return _error(
                "invalid_verification_status",
                "status must be one of: " + ", ".join(VERIFICATION_STATUSES) + ".",
                "status",
            )
        for name, value in (("verified_from", verified_from), ("verified_to", verified_to)):
            if value is not None:
                if not isinstance(value, str):
                    return _error("invalid_argument", f"{name} must be a string or null.", name)
                try:
                    _require_date(value)
                except ValueError as exc:
                    return _error("invalid_date", f"{name} {exc}.", name)
        current_page, size = self._paging(page, page_size)
        rows: List[dict] = []
        verifications = sorted(
            self.config.verifications.values(),
            key=lambda item: (item.verified_as_of_date, item.verification_reference),
            reverse=True,
        )
        for verification in verifications:
            if matter_reference is not None and verification.matter_reference != matter_reference:
                continue
            if status is not None and verification.status != status:
                continue
            if source_identifier is not None and verification.source_identifier != source_identifier:
                continue
            if version_number is not None and verification.version_number != version_number:
                continue
            if verified_from is not None and verification.verified_as_of_date < verified_from:
                continue
            if verified_to is not None and verification.verified_as_of_date > verified_to:
                continue
            rows.append(
                {
                    "verification_reference": verification.verification_reference,
                    "matter_reference": verification.matter_reference,
                    "note_reference": verification.note_reference,
                    "source_identifier": verification.source_identifier,
                    "version_number": verification.version_number,
                    "anchor_path": verification.anchor_path,
                    "verified_as_of_date": verification.verified_as_of_date,
                    "outcome": verification.outcome,
                    "status": verification.status,
                    "lapse_notice_reference": verification.lapse_notice_reference,
                    "replaces_verification_reference": verification.replaces_verification_reference,
                }
            )
        start = (current_page - 1) * size
        return {
            "success": True,
            "verifications": rows[start : start + size],
            "page": current_page,
            "page_size": size,
            "total": len(rows),
        }

    # ------------------------------------------------------------------ correction and recovery

    @tool
    def correct_verification(
        self,
        verification_reference: str,
        correction_reason: str,
        verified_as_of_date: Optional[str] = None,
        outcome: Optional[Literal["verified", "verified_with_limitation"]] = None,
        limitation_statement: Optional[str] = None,
    ) -> dict:
        """Appends a numbered revision fixing a verification's date, outcome or limitation wording.

        The verification must be current or lapsed (a withdrawn reference is terminal). Rebinding to a
        different note, matter, source, version or anchor is not correctable: withdraw the verification
        and record a fresh one instead.

        Args:
            verification_reference: The verification being corrected.
            correction_reason: Attorney's stated reason for the correction; stored on the revision.
            verified_as_of_date: Corrected clinic business date (YYYY-MM-DD), between the note_date and the current business date; omit to keep the stored value.
            outcome: Corrected outcome: verified or verified_with_limitation; omit to keep the stored value.
            limitation_statement: Corrected limitation wording; required when the outcome becomes verified_with_limitation and must be cleared when it becomes verified.

        Returns:
            {success, verification, correction}: the verification after the revision with its bumped
            revision_number, and the appended correction row.
        """
        if not isinstance(verification_reference, str):
            return _error("invalid_argument", "verification_reference must be a string.", "verification_reference")
        if not isinstance(correction_reason, str):
            return _error("invalid_argument", "correction_reason must be a string.", "correction_reason")
        if not correction_reason.strip():
            return _error("correction_reason_required", "correction_reason must not be blank.", "correction_reason")
        verification = self.config.verifications.get(verification_reference)
        if verification is None:
            return _error(
                "verification_not_found",
                "No verification has that verification_reference.",
                "verification_reference",
            )
        if verification.status == "withdrawn":
            return _error(
                "verification_not_correctable",
                "A withdrawn verification is terminal; record a fresh verification instead.",
                "verification_reference",
            )
        if verified_as_of_date is None and outcome is None and limitation_statement is None:
            return _error(
                "nothing_to_correct",
                "Supply at least one of verified_as_of_date, outcome or limitation_statement.",
                "outcome",
            )
        if verified_as_of_date is not None and not isinstance(verified_as_of_date, str):
            return _error("invalid_argument", "verified_as_of_date must be a string or null.", "verified_as_of_date")
        if outcome is not None and outcome not in OUTCOMES:
            return _error("invalid_outcome", "outcome must be one of: " + ", ".join(OUTCOMES) + ".", "outcome")
        if limitation_statement is not None and not isinstance(limitation_statement, str):
            return _error("invalid_argument", "limitation_statement must be a string or null.", "limitation_statement")

        today = self._today()
        new_date = verification.verified_as_of_date if verified_as_of_date is None else verified_as_of_date
        if verified_as_of_date is not None:
            try:
                new_date = _require_date(verified_as_of_date)
            except ValueError as exc:
                return _error("invalid_verified_as_of_date", f"verified_as_of_date {exc}.", "verified_as_of_date")
            note = self.config.notes.get(verification.note_reference)
            earliest = note.note_date if note is not None else verification.verified_as_of_date
            if new_date > today:
                return _error(
                    "invalid_verified_as_of_date",
                    f"verified_as_of_date {new_date} postdates the current clinic business date {today}.",
                    "verified_as_of_date",
                )
            if new_date < earliest:
                return _error(
                    "invalid_verified_as_of_date",
                    f"verified_as_of_date {new_date} precedes the note date {earliest}.",
                    "verified_as_of_date",
                )
        new_outcome = verification.outcome if outcome is None else outcome
        new_limitation = verification.limitation_statement if limitation_statement is None else limitation_statement
        if new_outcome == "verified_with_limitation" and not (new_limitation or "").strip():
            return _error(
                "limitation_required",
                "outcome verified_with_limitation requires a non-empty limitation_statement.",
                "limitation_statement",
            )
        if new_outcome == "verified" and new_limitation is not None:
            return _error(
                "limitation_not_allowed",
                "outcome verified takes no limitation_statement; clear it or use verified_with_limitation.",
                "limitation_statement",
            )

        cfg = self.config.model_copy(deep=True)
        target = cfg.verifications[verification_reference]
        target.verified_as_of_date = new_date
        target.outcome = new_outcome
        target.limitation_statement = new_limitation
        target.revision_number = target.revision_number + 1
        correction = VerificationCorrection(
            verification_reference=verification_reference,
            revision_number=target.revision_number,
            verified_as_of_date=new_date,
            outcome=new_outcome,
            limitation_statement=new_limitation,
            correction_reason=correction_reason,
            recorded_at=cfg.current_time,
        )
        cfg.corrections.setdefault(verification_reference, []).append(correction)
        _append_event(
            cfg,
            "verification",
            verification_reference,
            "verification_corrected",
            today,
            cfg.current_time,
            {"revision_number": str(target.revision_number), "correction_reason": correction_reason},
        )
        self._commit(cfg)
        return {
            "success": True,
            "verification": self._verification_dict(target),
            "correction": correction.model_dump(),
        }

    @tool
    def withdraw_verification(
        self,
        verification_reference: str,
        withdrawal_reason_code: Literal[
            "recorded_in_error", "wrong_note", "wrong_matter", "wrong_verified_date", "limitation_missing"
        ],
        withdrawal_note: str,
    ) -> dict:
        """Retires a verification recorded in error as a terminal outcome.

        Sets status withdrawn with the coded reason, the attorney's note and the clinic business date. The
        record stays readable but can no longer be corrected, restored or withdrawn again; the recovery
        path is a fresh verify_source_note naming this reference as replaces_verification_reference.

        Args:
            verification_reference: The verification being retired.
            withdrawal_reason_code: recorded_in_error, wrong_note, wrong_matter, wrong_verified_date or limitation_missing.
            withdrawal_note: Attorney's stated reason, retained on the record and shown in readbacks.

        Returns:
            {success, verification}: the withdrawn verification with its reason code, note and withdrawal
            business date.
        """
        if not isinstance(verification_reference, str):
            return _error("invalid_argument", "verification_reference must be a string.", "verification_reference")
        if not isinstance(withdrawal_note, str):
            return _error("invalid_argument", "withdrawal_note must be a string.", "withdrawal_note")
        if withdrawal_reason_code not in WITHDRAWAL_REASON_CODES:
            return _error(
                "invalid_withdrawal_reason_code",
                "withdrawal_reason_code must be one of: " + ", ".join(WITHDRAWAL_REASON_CODES) + ".",
                "withdrawal_reason_code",
            )
        verification = self.config.verifications.get(verification_reference)
        if verification is None:
            return _error(
                "verification_not_found",
                "No verification has that verification_reference.",
                "verification_reference",
            )
        if verification.status == "withdrawn":
            return _error(
                "verification_already_withdrawn",
                "This verification is already withdrawn and terminal.",
                "verification_reference",
            )
        cfg = self.config.model_copy(deep=True)
        today = _business_date(cfg.current_time)
        target = cfg.verifications[verification_reference]
        target.status = "withdrawn"
        target.withdrawal_reason_code = withdrawal_reason_code
        target.withdrawal_note = withdrawal_note
        target.withdrawn_business_date = today
        _append_event(
            cfg,
            "verification",
            verification_reference,
            "verification_withdrawn",
            today,
            cfg.current_time,
            {"withdrawal_reason_code": withdrawal_reason_code},
        )
        self._commit(cfg)
        return {"success": True, "verification": self._verification_dict(target)}

    @tool
    def restore_verification(self, verification_reference: str, reason: str) -> dict:
        """Returns a lapsed verification to current when every notice that lapsed it is withdrawn.

        Requires: the verification is lapsed; every mirrored notice that lapsed it is now withdrawn; no
        other published notice effective by the current clinic business date removes reliance for its
        version and anchor; its mirrored note is still peer-current; and the standing read permits
        reliance. The original verified_as_of_date and the lapse history stay readable.

        Args:
            verification_reference: The lapsed verification to restore.
            reason: Attorney's stated reason, stored on the restoration event.

        Returns:
            {success, verification}: the restored verification, now current, with restored_business_date
            set and its lapse notice, effective date and reason code retained as history.
        """
        if not isinstance(verification_reference, str):
            return _error("invalid_argument", "verification_reference must be a string.", "verification_reference")
        if not isinstance(reason, str):
            return _error("invalid_argument", "reason must be a string.", "reason")
        verification = self.config.verifications.get(verification_reference)
        if verification is None:
            return _error(
                "verification_not_found",
                "No verification has that verification_reference.",
                "verification_reference",
            )
        if verification.status == "withdrawn":
            return _error(
                "verification_withdrawn",
                "A withdrawn verification is terminal and cannot be restored.",
                "verification_reference",
            )
        if verification.status != "lapsed":
            return _error(
                "verification_not_lapsed",
                "Only a lapsed verification can be restored.",
                "verification_reference",
            )
        today = self._today()
        lapse_notices = [
            notice
            for notice in self.config.notices.values()
            if notice.notice_reference == verification.lapse_notice_reference
        ]
        if not lapse_notices:
            return _error(
                "lapse_notice_not_mirrored",
                f"Lapse notice {verification.lapse_notice_reference} is not mirrored here; record the CiteWatch "
                "re-read before restoring.",
                "verification_reference",
            )
        standing_not_withdrawn = [
            notice.notice_reference for notice in lapse_notices if notice.notice_status != "withdrawn"
        ]
        if standing_not_withdrawn:
            return _error(
                "lapse_notice_still_stands",
                f"CiteWatch notice {standing_not_withdrawn[0]} is still published and effective; reliance is not "
                "restored.",
                "verification_reference",
            )
        standing = _standing(
            self.config,
            verification.source_identifier,
            verification.version_number,
            verification.anchor_path,
            today,
        )
        if not standing["permitted"] or not standing["tracked"]:
            governing = standing.get("governing_notice_reference")
            if governing:
                return _error(
                    "lapse_notice_still_stands",
                    f"CiteWatch notice {governing} still removes reliance for {verification.source_identifier} "
                    f"version {verification.version_number} at anchor {verification.anchor_path}.",
                    "verification_reference",
                )
            return _error(
                "reliance_not_restored",
                f"CiteWatch standing for {verification.source_identifier} version {verification.version_number} "
                "does not permit reliance, so the verification cannot be restored.",
                "verification_reference",
            )
        note = self.config.notes.get(verification.note_reference)
        if note is None or note.status != "current":
            return _error(
                "note_not_current",
                f"Mirrored note {verification.note_reference} is no longer peer-current; verify a fresh note instead.",
                "verification_reference",
            )
        cfg = self.config.model_copy(deep=True)
        target = cfg.verifications[verification_reference]
        target.status = "current"
        target.restored_business_date = today
        _append_event(
            cfg,
            "verification",
            verification_reference,
            "verification_restored",
            today,
            cfg.current_time,
            {"reason": reason, "lapse_notice_reference": verification.lapse_notice_reference or ""},
        )
        self._commit(cfg)
        return {"success": True, "verification": self._verification_dict(target)}

    # ------------------------------------------------------------------ downstream read

    @tool
    def get_matter_verification_summary(self, matter_reference: str, as_of_date: Optional[str] = None) -> dict:
        """Reads which verifications are citable for one matter, and which are excluded and why.

        A verification is citable only when its status is current, its mirrored note is still peer-current,
        its source version and anchor still permit reliance, and its verified_as_of_date is not after the
        as-of date. Returns an empty citable list rather than an error when nothing stands.

        Args:
            matter_reference: Clinic matter reference as carried on the verifications.
            as_of_date: Clinic business date to read the summary as of (YYYY-MM-DD); defaults to the current business date.

        Returns:
            {success, matter_reference, as_of_date, citable_verifications, verified_through_date,
            excluded_verifications}: verified_through_date is the earliest verified_as_of_date among the
            citable ones, null when none.
        """
        if not isinstance(matter_reference, str):
            return _error("invalid_argument", "matter_reference must be a string.", "matter_reference")
        today = self._today()
        if as_of_date is None:
            as_of = today
        else:
            if not isinstance(as_of_date, str):
                return _error("invalid_argument", "as_of_date must be a string or null.", "as_of_date")
            try:
                as_of = _require_date(as_of_date)
            except ValueError as exc:
                return _error("invalid_as_of_date", f"as_of_date {exc}.", "as_of_date")
            if as_of > today:
                return _error(
                    "invalid_as_of_date",
                    "as_of_date may not postdate the current clinic business date.",
                    "as_of_date",
                )
        citable: List[dict] = []
        excluded: List[dict] = []
        for verification in sorted(
            self.config.verifications.values(), key=lambda item: item.verification_reference
        ):
            if verification.matter_reference != matter_reference:
                continue
            note = self.config.notes.get(verification.note_reference)
            standing = _standing(
                self.config,
                verification.source_identifier,
                verification.version_number,
                verification.anchor_path,
                as_of,
            )
            citable_now = (
                verification.status == "current"
                and note is not None
                and note.status == "current"
                and standing["tracked"]
                and standing["permitted"]
                and verification.verified_as_of_date <= as_of
            )
            if citable_now:
                citable.append(
                    {
                        "verification_reference": verification.verification_reference,
                        "note_reference": verification.note_reference,
                        "source_identifier": verification.source_identifier,
                        "version_number": verification.version_number,
                        "anchor_path": verification.anchor_path,
                        "proposition": verification.proposition,
                        "verified_as_of_date": verification.verified_as_of_date,
                        "outcome": verification.outcome,
                        "limitation_statement": verification.limitation_statement,
                        "governing_notice_reference": verification.governing_notice_reference,
                    }
                )
            else:
                exclusion_reason = None
                if verification.status != "current":
                    exclusion_reason = verification.status
                elif note is None or note.status != "current":
                    exclusion_reason = "note_not_current"
                elif verification.verified_as_of_date > as_of:
                    exclusion_reason = "verified_after_as_of_date"
                elif not standing["tracked"]:
                    exclusion_reason = "standing_untracked"
                else:
                    exclusion_reason = "reliance_not_permitted"
                excluded.append(
                    {
                        "verification_reference": verification.verification_reference,
                        "note_reference": verification.note_reference,
                        "status": verification.status,
                        "exclusion_reason": exclusion_reason,
                        "lapse_notice_reference": verification.lapse_notice_reference,
                        "lapse_effective_date": verification.lapse_effective_date,
                        "lapse_reason_code": verification.lapse_reason_code,
                        "withdrawal_reason_code": verification.withdrawal_reason_code,
                    }
                )
        verified_through = None
        if citable:
            verified_through = min(row["verified_as_of_date"] for row in citable)
        return {
            "success": True,
            "matter_reference": matter_reference,
            "as_of_date": as_of,
            "citable_verifications": citable,
            "verified_through_date": verified_through,
            "excluded_verifications": excluded,
        }


DATABASE_SCHEMA = [
    MirroredSourceNote,
    MirroredCurrencyNotice,
    Verification,
    VerificationCorrection,
    NoteReturn,
    VerificationEvent,
    AuthorityDeskState,
]

TOOL_CLASS = AuthorityDesk
