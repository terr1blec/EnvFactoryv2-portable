"""RivertonBallotProcessing: Millbrook County signature-verification and ballot-acceptance console.

Imports versioned voter-envelope rosters and return-envelope scans, verifies signatures
against the roster specimen, manages cure notices and cure resolutions, accepts or rejects
returned envelopes, and exports versioned accepted ballot batches to the canvass board.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


ELECTION_ID = "ELE-2026-11"
JURISDICTION_ID = "JUR-MC-01"
CURE_DEADLINE_ISO = "2026-11-10"
ENTRY_KEYS = ("voter_id", "envelope_id", "style_code", "signature_reference")
NOTICE_REASONS = ("SIGNATURE_MISMATCH", "MISSING_SIGNATURE", "ENVELOPE_DEFECT", "ID_MISMATCH")
SIGNATURE_REASONS = ("SIGNATURE_MISMATCH", "MISSING_SIGNATURE")
PHYSICAL_REASONS = ("ENVELOPE_DEFECT", "ID_MISMATCH")


# ---------------------------------------------------------------------------
# deterministic helpers (no wall clock, no RNG, no builtin hash)
# ---------------------------------------------------------------------------

def _parse_utc(value):
    """Parse an ISO 8601 instant that carries a UTC offset; return an aware UTC datetime."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _parse_date(value):
    """Parse a plain calendar date (YYYY-MM-DD)."""
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset, weeks=n - 1)


def _pacific_offset_hours(moment: datetime) -> int:
    year = moment.year
    dst_start = datetime(year, 3, _nth_sunday(year, 3, 2).day, 10, 0, tzinfo=timezone.utc)
    dst_end = datetime(year, 11, _nth_sunday(year, 11, 1).day, 9, 0, tzinfo=timezone.utc)
    if dst_start <= moment < dst_end:
        return -7
    return -8


def _to_pacific(moment: datetime) -> datetime:
    return moment.astimezone(timezone(timedelta(hours=_pacific_offset_hours(moment))))


def _pacific_date(moment: datetime) -> date:
    return _to_pacific(moment).date()


def _pacific_midnight_utc(day: date) -> datetime:
    for offset in (-7, -8):
        candidate = datetime(day.year, day.month, day.day, 0, 0,
                             tzinfo=timezone(timedelta(hours=offset))).astimezone(timezone.utc)
        localized = _to_pacific(candidate)
        if localized.date() == day and localized.hour == 0 and localized.minute == 0:
            return candidate
    return datetime(day.year, day.month, day.day, 8, 0, tzinfo=timezone.utc)


def _is_pos_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _is_nonneg_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _vkey(identity: str, version: int) -> str:
    return "%s#%s" % (identity, version)


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------

class BallotStyle(BaseModel):
    style_code: Literal["BS-NORTH", "BS-SOUTH", "BS-AT-LARGE"] = Field(
        description="Ballot style code shared across the county election network.")
    name: str = Field(description="Ballot style display name, such as North District.")
    authorized_quantity: int = Field(
        ge=0, description="Number of ballots authorized for this style by production order BPO-2026-0001.")


class ElectionCalendar(BaseModel):
    election_id: str = Field(default=ELECTION_ID, description="Election identifier ELE-2026-11.")
    jurisdiction_id: str = Field(default=JURISDICTION_ID, description="Jurisdiction identifier JUR-MC-01.")
    election_name: str = Field(default="2026 Millbrook Municipal General Election",
                               description="Full election name.")
    election_day: str = Field(default="2026-11-03", description="Election day in America/Los_Angeles.")
    receipt_cutoff_utc: str = Field(default="2026-11-04T04:00:00Z",
                                    description="20:00 America/Los_Angeles election-day receipt cutoff as a UTC instant.")
    mail_receipt_extension_end: str = Field(
        default=CURE_DEADLINE_ISO,
        description="Last Pacific calendar date for USPS receipt under the seven-day extension.")
    cure_deadline: str = Field(default=CURE_DEADLINE_ISO, description="Fixed cure deadline in Pacific calendar dates.")
    certification_target: str = Field(default="2026-11-24",
                                      description="Certification target date, retained for reference only.")
    challenge_public_release_date: str = Field(
        default="2026-11-18", description="First Pacific date challenged-voter identity may be released publicly.")
    ballot_styles: List[BallotStyle] = Field(
        default_factory=lambda: [
            BallotStyle(style_code="BS-NORTH", name="North District", authorized_quantity=4120),
            BallotStyle(style_code="BS-SOUTH", name="South District", authorized_quantity=3220),
            BallotStyle(style_code="BS-AT-LARGE", name="At-Large", authorized_quantity=1000),
        ],
        description="Ballot styles and their authorized production quantities.")


class AuthorizedVerifier(BaseModel):
    verifier_id: str = Field(description="Authorized verifier identifier, such as RV-SUP-01.")
    name: str = Field(description="Verifier name.")
    authorized: bool = Field(description="True when the verifier may compare ballot signatures.")


class RosterEntry(BaseModel):
    voter_id: str = Field(description="Voter identifier carried on the wire, such as V-MC-0001842.")
    envelope_id: str = Field(description="Return envelope serial carried on the wire, such as MC-0001842.")
    style_code: str = Field(description="Ballot style code issued to the voter.")
    signature_reference: str = Field(description="Opaque signature hash specimen; never a signature image.")


class VoterEnvelopeRoster(BaseModel):
    roster_id: str = Field(description="Producer roster identifier, such as VER-2026-0001.")
    roster_version: int = Field(ge=1, description="Positive integer version; the highest received version is current.")
    election_id: str = Field(description="Election identifier; ELE-2026-11.")
    issued_at: str = Field(description="ISO 8601 UTC issuance instant supplied by the producer.")
    entries: List[RosterEntry] = Field(description="One entry per issued envelope in this roster version.")
    entry_count: int = Field(ge=0, description="Number of entries; must equal the length of entries.")
    status: Literal["ISSUED"] = Field(description="Roster status; ISSUED.")


class ReturnEnvelopeScan(BaseModel):
    scan_id: str = Field(description="Producer scan identifier, such as RES-2026-0001.")
    scan_version: int = Field(ge=1, description="Positive integer version; highest is current before terminal.")
    envelope_id: str = Field(description="Return envelope serial, such as MC-0001842.")
    election_id: str = Field(description="Election identifier; ELE-2026-11.")
    received_at: str = Field(description="ISO 8601 UTC receipt instant.")
    return_channel: Literal["USPS", "DROP_BOX"] = Field(description="USPS or DROP_BOX.")
    return_status: Literal["RETURNED", "UNDELIVERABLE"] = Field(
        description="RETURNED for a ballot envelope in hand, UNDELIVERABLE for a postal exception.")
    postmark_date: Optional[str] = Field(
        default=None, description="Pacific calendar date of the postal indicator; null when illegible or not applicable.")
    status: Literal["ACTIVE"] = Field(description="Scan status; ACTIVE.")


class EnvelopeProcessingCase(BaseModel):
    envelope_id: str = Field(description="Envelope serial sourced from the roster or a scan.")
    election_id: str = Field(default=ELECTION_ID, description="Election identifier; ELE-2026-11.")
    voter_id: Optional[str] = Field(default=None,
                                    description="Current roster voter_id, or null when the envelope is unmatched.")
    style_code: Optional[Literal["BS-NORTH", "BS-SOUTH", "BS-AT-LARGE"]] = Field(
        default=None, description="Current roster ballot style, or null when unmatched.")
    roster_id: Optional[str] = Field(default=None, description="Roster supplying the current entry, or null.")
    roster_version: Optional[int] = Field(default=None, description="Version supplying the current entry, or null.")
    signature_reference: Optional[str] = Field(default=None, description="Current roster signature hash, or null.")
    current_scan_id: Optional[str] = Field(default=None, description="Current scan identifier, or null.")
    current_scan_version: Optional[int] = Field(default=None, description="Current scan version, or null.")
    current_scan_status: Optional[Literal["RETURNED", "UNDELIVERABLE"]] = Field(
        default=None, description="RETURNED or UNDELIVERABLE for the current scan, or null when no scan is current.")
    verification_result: Literal["NOT_VERIFIED", "VERIFIED", "SIGNATURE_MISMATCH",
                                 "MISSING_SIGNATURE", "NOT_ON_ROSTER"] = Field(
        default="NOT_VERIFIED", description="Current signature-verification outcome for this envelope.")
    verification_id: Optional[str] = Field(default=None, description="Identifier of the current verification record.")
    verification_version: Optional[int] = Field(default=None,
                                                description="Version of the current verification record.")
    challenge_reason: Optional[Literal["SIGNATURE_MISMATCH", "MISSING_SIGNATURE",
                                       "ENVELOPE_DEFECT", "ID_MISMATCH"]] = Field(
        default=None, description="Active challenge reason, or null when the envelope carries no challenge.")
    current_cure_notice_id: Optional[str] = Field(default=None,
                                                  description="Highest exported cure notice identifier, or null.")
    current_cure_notice_version: Optional[int] = Field(default=None,
                                                       description="Version of the current exported cure notice.")
    current_cure_notice_status: Optional[Literal["OPEN", "CURED", "NOT_CURED", "WITHDRAWN"]] = Field(
        default=None, description="Status of the current exported cure notice, or null.")
    effective_resolution_id: Optional[str] = Field(default=None, description="Governing resolution_id, or null.")
    effective_resolution_version: Optional[int] = Field(default=None,
                                                        description="Governing resolution_version, or null.")
    case_status: Literal["OPEN", "UNDELIVERABLE", "CURED", "ACCEPTED", "REJECTED"] = Field(
        default="OPEN", description="Local case state; ACCEPTED and REJECTED are terminal.")
    accepted_at: Optional[str] = Field(default=None, description="ISO 8601 UTC acceptance instant, or null.")
    rejected_at: Optional[str] = Field(default=None, description="ISO 8601 UTC rejection instant, or null.")
    rejection_reason: Optional[Literal["NOT_ON_ROSTER", "UNDELIVERABLE", "LATE_RECEIPT",
                                       "DUPLICATE_VOTER", "NOT_CURED"]] = Field(
        default=None, description="Evidence-based rejection reason, or null.")
    batch_id: Optional[str] = Field(default=None, description="Current non-VOID batch containing this envelope, or null.")
    batch_version: Optional[int] = Field(default=None, description="Current batch version, or null.")


class SignatureVerification(BaseModel):
    verification_id: str = Field(description="Local identifier of the verification record, such as SIGV-2026-0001.")
    verification_version: int = Field(ge=1, description="Version per envelope; the highest is current.")
    envelope_id: str = Field(description="Envelope serial compared.")
    roster_id: str = Field(description="Roster identifier used for the comparison.")
    roster_version: int = Field(ge=1, description="Roster version used for the comparison.")
    roster_signature_reference: str = Field(description="Roster signature hash used as the specimen.")
    presented_signature_reference: Optional[str] = Field(
        default=None, description="Opaque returned-envelope signature hash, or null when no signature was present.")
    result: Literal["VERIFIED", "SIGNATURE_MISMATCH", "MISSING_SIGNATURE"] = Field(
        description="Comparison outcome.")
    verifier_id: str = Field(description="Identifier of the authorized verifier who compared the signature.")
    verified_at: str = Field(description="ISO 8601 UTC instant the comparison was recorded.")


class CureNotice(BaseModel):
    cure_id: str = Field(description="Cure notice identifier, such as CURE-2026-0007.")
    cure_version: int = Field(ge=1, description="Positive integer; the highest exported version is current.")
    election_id: str = Field(description="Election identifier; ELE-2026-11.")
    voter_id: str = Field(description="Voter whose envelope is challenged.")
    envelope_id: str = Field(description="Challenged envelope serial.")
    notice_reason: Literal["SIGNATURE_MISMATCH", "MISSING_SIGNATURE", "ENVELOPE_DEFECT", "ID_MISMATCH"] = Field(
        description="Closed challenge reason carried on the notice.")
    notice_date: str = Field(description="Pacific calendar date of the notice.")
    cure_deadline: str = Field(description="Fixed cure deadline in Pacific calendar dates; 2026-11-10.")
    status: Literal["OPEN", "CURED", "NOT_CURED", "WITHDRAWN"] = Field(
        description="Notice status driven by cure resolutions and withdrawals.")
    export_state: Literal["DRAFT", "EXPORTED"] = Field(
        description="DRAFT notices are invisible to WillowVoterCure until exported.")


class CureResolution(BaseModel):
    resolution_id: str = Field(description="Producer resolution identifier, such as CR-2026-0007.")
    resolution_version: int = Field(ge=1, description="Positive integer; the highest per resolution_id is current.")
    cure_id: str = Field(description="Cure notice identifier answered by this resolution.")
    cure_version: int = Field(ge=1, description="Exact cure notice version answered by this resolution.")
    envelope_id: str = Field(description="Envelope the resolution concerns.")
    outcome: Literal["CURED", "NOT_CURED", "WITHDRAWN"] = Field(description="Cure desk outcome.")
    affidavit_received_at: str = Field(description="ISO 8601 UTC instant the cure affidavit was received.")
    status: Literal["FINAL"] = Field(description="Resolution status; FINAL.")


class StyleCount(BaseModel):
    style_code: Literal["BS-NORTH", "BS-SOUTH", "BS-AT-LARGE"] = Field(description="Ballot style code.")
    count: int = Field(ge=0, description="Non-negative integer count of accepted envelopes of that style.")


class AcceptedBallotBatch(BaseModel):
    batch_id: str = Field(description="Batch identifier, such as ABB-2026-0003.")
    batch_version: int = Field(ge=1, description="Positive integer; the highest exported version is current.")
    election_id: str = Field(description="Election identifier; ELE-2026-11.")
    accepted_at: str = Field(description="Latest member envelope acceptance instant, ISO 8601 UTC.")
    ballot_count: int = Field(ge=0, description="Non-negative integer count of member envelopes.")
    first_envelope_id: str = Field(description="Lowest member envelope serial.")
    last_envelope_id: str = Field(description="Highest member envelope serial.")
    style_counts: List[StyleCount] = Field(description="Per-style member totals, sorted by style_code.")
    status: Literal["ACCEPTED", "VOID"] = Field(description="ACCEPTED or VOID.")
    export_state: Literal["DRAFT", "EXPORTED"] = Field(
        description="DRAFT batches are invisible to the canvass board until exported.")
    member_envelope_ids: List[str] = Field(
        description="Local member envelope serials retained for correction; not a wire field.")


def _default_verifiers() -> Dict[str, AuthorizedVerifier]:
    return {
        "RV-SUP-01": AuthorizedVerifier(
            verifier_id="RV-SUP-01",
            name="Riverton processing supervisor",
            authorized=True),
    }


class RivertonBallotProcessingState(BaseModel):
    current_time: str = Field(default="2026-09-14T16:00:00+00:00",
                              description="Current instant in state, ISO 8601; advanced by the runtime only.")
    election_calendar: ElectionCalendar = Field(default_factory=ElectionCalendar,
                                                description="Fixed election, ballot-style and deadline reference.")
    authorized_verifiers: Dict[str, AuthorizedVerifier] = Field(
        default_factory=_default_verifiers, description="Staff authorized to compare ballot signatures.")
    rosters: Dict[str, VoterEnvelopeRoster] = Field(
        default_factory=dict, description="Received voter-envelope roster versions keyed by roster_id#version.")
    scans: Dict[str, ReturnEnvelopeScan] = Field(
        default_factory=dict, description="Received return-envelope scan versions keyed by scan_id#version.")
    cases: Dict[str, EnvelopeProcessingCase] = Field(
        default_factory=dict, description="Envelope processing cases keyed by envelope_id.")
    verifications: Dict[str, SignatureVerification] = Field(
        default_factory=dict, description="Signature verification records keyed by verification_id.")
    cure_notices: Dict[str, CureNotice] = Field(
        default_factory=dict, description="Cure notice versions keyed by cure_id#version.")
    cure_resolutions: Dict[str, CureResolution] = Field(
        default_factory=dict, description="Received cure resolution versions keyed by resolution_id#version.")
    batches: Dict[str, AcceptedBallotBatch] = Field(
        default_factory=dict, description="Accepted ballot batch versions keyed by batch_id#version.")
    cure_seq: int = Field(default=0, ge=0, description="Last cure notice identifier sequence issued.")
    verification_seq: int = Field(default=0, ge=0, description="Last signature verification identifier sequence issued.")
    batch_seq: int = Field(default=0, ge=0, description="Last accepted ballot batch identifier sequence issued.")


# ---------------------------------------------------------------------------
# serializers
# ---------------------------------------------------------------------------

def _roster_dump(r: VoterEnvelopeRoster) -> dict:
    return {
        "roster_id": r.roster_id,
        "roster_version": r.roster_version,
        "election_id": r.election_id,
        "issued_at": r.issued_at,
        "entries": [
            {
                "voter_id": e.voter_id,
                "envelope_id": e.envelope_id,
                "style_code": e.style_code,
                "signature_reference": e.signature_reference,
            }
            for e in r.entries
        ],
        "entry_count": r.entry_count,
        "status": r.status,
    }


def _scan_dump(s: ReturnEnvelopeScan) -> dict:
    record = {
        "scan_id": s.scan_id,
        "scan_version": s.scan_version,
        "envelope_id": s.envelope_id,
        "election_id": s.election_id,
        "received_at": s.received_at,
        "return_channel": s.return_channel,
        "return_status": s.return_status,
        "status": s.status,
    }
    if s.postmark_date is not None:
        record["postmark_date"] = s.postmark_date
    return record


def _verification_dump(v: SignatureVerification) -> dict:
    return {
        "verification_id": v.verification_id,
        "verification_version": v.verification_version,
        "envelope_id": v.envelope_id,
        "roster_id": v.roster_id,
        "roster_version": v.roster_version,
        "roster_signature_reference": v.roster_signature_reference,
        "presented_signature_reference": v.presented_signature_reference,
        "result": v.result,
        "verifier_id": v.verifier_id,
        "verified_at": v.verified_at,
    }


def _notice_dump(n: CureNotice) -> dict:
    return {
        "cure_id": n.cure_id,
        "cure_version": n.cure_version,
        "election_id": n.election_id,
        "voter_id": n.voter_id,
        "envelope_id": n.envelope_id,
        "notice_reason": n.notice_reason,
        "notice_date": n.notice_date,
        "cure_deadline": n.cure_deadline,
        "status": n.status,
        "export_state": n.export_state,
    }


def _notice_wire(n: CureNotice) -> dict:
    record = _notice_dump(n)
    record.pop("export_state", None)
    return record


def _resolution_dump(r: CureResolution) -> dict:
    return {
        "resolution_id": r.resolution_id,
        "resolution_version": r.resolution_version,
        "cure_id": r.cure_id,
        "cure_version": r.cure_version,
        "envelope_id": r.envelope_id,
        "outcome": r.outcome,
        "affidavit_received_at": r.affidavit_received_at,
        "status": r.status,
    }


def _batch_dump(b: AcceptedBallotBatch) -> dict:
    return {
        "batch_id": b.batch_id,
        "batch_version": b.batch_version,
        "election_id": b.election_id,
        "accepted_at": b.accepted_at,
        "ballot_count": b.ballot_count,
        "first_envelope_id": b.first_envelope_id,
        "last_envelope_id": b.last_envelope_id,
        "style_counts": [{"style_code": s.style_code, "count": s.count} for s in b.style_counts],
        "status": b.status,
        "export_state": b.export_state,
        "member_envelope_ids": list(b.member_envelope_ids),
    }


def _batch_wire(b: AcceptedBallotBatch) -> dict:
    record = _batch_dump(b)
    record.pop("export_state", None)
    record.pop("member_envelope_ids", None)
    return record


def _case_summary(case: EnvelopeProcessingCase) -> dict:
    return {
        "envelope_id": case.envelope_id,
        "election_id": case.election_id,
        "case_status": case.case_status,
        "voter_id": case.voter_id,
        "style_code": case.style_code,
        "verification_result": case.verification_result,
        "challenge_reason": case.challenge_reason,
        "current_scan_status": case.current_scan_status,
        "current_cure_notice_id": case.current_cure_notice_id,
        "current_cure_notice_version": case.current_cure_notice_version,
        "current_cure_notice_status": case.current_cure_notice_status,
        "effective_resolution_id": case.effective_resolution_id,
        "effective_resolution_version": case.effective_resolution_version,
        "batch_id": case.batch_id,
        "batch_version": case.batch_version,
        "accepted_at": case.accepted_at,
        "rejected_at": case.rejected_at,
        "rejection_reason": case.rejection_reason,
    }


def _case_public(case: EnvelopeProcessingCase) -> dict:
    record = _case_summary(case)
    record.update({
        "roster_id": case.roster_id,
        "roster_version": case.roster_version,
        "signature_reference": case.signature_reference,
        "current_scan_id": case.current_scan_id,
        "current_scan_version": case.current_scan_version,
        "verification_id": case.verification_id,
        "verification_version": case.verification_version,
    })
    return record


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------

class RivertonBallotProcessing:
    """Ballot processing supervisor's console for election ELE-2026-11 at Riverton."""

    def __init__(self, config: dict):
        self.config = RivertonBallotProcessingState(**config)

    # ---------------- internal helpers ----------------

    def _snapshot(self) -> dict:
        return self.config.model_dump()

    def _restore(self, snapshot: dict) -> None:
        self.config = RivertonBallotProcessingState(**snapshot)

    def _now(self) -> datetime:
        parsed = _parse_utc(self.config.current_time)
        if parsed is None:
            return datetime(2026, 9, 14, 16, 0, tzinfo=timezone.utc)
        return parsed

    def _calendar(self) -> ElectionCalendar:
        return self.config.election_calendar

    def _election_id(self) -> str:
        return self.config.election_calendar.election_id

    def _receipt_cutoff(self) -> datetime:
        parsed = _parse_utc(self._calendar().receipt_cutoff_utc)
        return parsed or datetime(2026, 11, 4, 4, 0, tzinfo=timezone.utc)

    def _election_day(self) -> date:
        return _parse_date(self._calendar().election_day) or date(2026, 11, 3)

    def _cure_deadline(self) -> date:
        return _parse_date(self._calendar().cure_deadline) or date(2026, 11, 10)

    def _cure_close_instant(self) -> datetime:
        return _pacific_midnight_utc(self._cure_deadline() + timedelta(days=1))

    def _mail_extension_close(self) -> datetime:
        end = _parse_date(self._calendar().mail_receipt_extension_end) or date(2026, 11, 10)
        return _pacific_midnight_utc(end + timedelta(days=1))

    def _style_codes(self) -> List[str]:
        return [s.style_code for s in self._calendar().ballot_styles]

    def _authorized_quantity(self, style_code: str) -> Optional[int]:
        for style in self._calendar().ballot_styles:
            if style.style_code == style_code:
                return style.authorized_quantity
        return None

    def _is_timely(self, scan: ReturnEnvelopeScan) -> bool:
        received = _parse_utc(scan.received_at)
        if received is None:
            return False
        cutoff = self._receipt_cutoff()
        if scan.return_channel == "DROP_BOX":
            return received <= cutoff
        if received <= cutoff:
            return True
        if scan.postmark_date is not None:
            postmark = _parse_date(scan.postmark_date)
            if postmark is None or postmark > self._election_day():
                return False
        return received < self._mail_extension_close()

    def _serial_value(self, envelope_id: str) -> Optional[int]:
        digits = ""
        for ch in reversed(envelope_id):
            if ch.isdigit():
                digits = ch + digits
            else:
                break
        if not digits:
            return None
        return int(digits)

    def _sort_envelopes(self, envelope_ids: List[str]) -> List[str]:
        values = [self._serial_value(e) for e in envelope_ids]
        if all(v is not None for v in values):
            ordered = sorted(zip(values, envelope_ids), key=lambda pair: (pair[0], pair[1]))
            return [pair[1] for pair in ordered]
        return sorted(envelope_ids)

    # --- roster currentness ---

    def _is_current_roster(self, roster: VoterEnvelopeRoster) -> bool:
        for other in self.config.rosters.values():
            if (other.roster_version, other.roster_id) > (roster.roster_version, roster.roster_id):
                return False
        return True

    # --- scans ---

    def _scans_for(self, envelope_id: str) -> List[ReturnEnvelopeScan]:
        scans = [s for s in self.config.scans.values() if s.envelope_id == envelope_id]
        return sorted(scans, key=lambda s: (s.scan_version, s.scan_id))

    def _current_scan_for(self, envelope_id: str) -> Optional[ReturnEnvelopeScan]:
        scans = self._scans_for(envelope_id)
        if not scans:
            return None
        return scans[-1]

    def _scan(self, scan_id: str, version: int) -> Optional[ReturnEnvelopeScan]:
        return self.config.scans.get(_vkey(scan_id, version))

    # --- cure notices / resolutions ---

    def _notice(self, cure_id: str, version: int) -> Optional[CureNotice]:
        return self.config.cure_notices.get(_vkey(cure_id, version))

    def _notice_versions(self, cure_id: str) -> List[CureNotice]:
        notices = [n for n in self.config.cure_notices.values() if n.cure_id == cure_id]
        return sorted(notices, key=lambda n: n.cure_version)

    def _notices_for(self, envelope_id: str) -> List[CureNotice]:
        notices = [n for n in self.config.cure_notices.values() if n.envelope_id == envelope_id]
        return sorted(notices, key=lambda n: (n.cure_id, -n.cure_version))

    def _resolution(self, resolution_id: str, version: int) -> Optional[CureResolution]:
        return self.config.cure_resolutions.get(_vkey(resolution_id, version))

    def _resolutions_for(self, envelope_id: str) -> List[CureResolution]:
        resolutions = [r for r in self.config.cure_resolutions.values() if r.envelope_id == envelope_id]
        return sorted(resolutions, key=lambda r: (r.resolution_id, -r.resolution_version))

    def _current_resolutions(self) -> Dict[str, CureResolution]:
        current: Dict[str, CureResolution] = {}
        for resolution in self.config.cure_resolutions.values():
            held = current.get(resolution.resolution_id)
            if held is None or resolution.resolution_version > held.resolution_version:
                current[resolution.resolution_id] = resolution
        return current

    def _notice_blocks(self, case: EnvelopeProcessingCase) -> bool:
        for notice in self.config.cure_notices.values():
            if notice.envelope_id == case.envelope_id and notice.export_state == "DRAFT" and notice.status == "OPEN":
                return True
        if case.current_cure_notice_id is not None:
            current = self._notice(case.current_cure_notice_id, case.current_cure_notice_version or 0)
            if current is not None and current.status in ("OPEN", "CURED", "NOT_CURED"):
                return True
        return False

    def _challenge_from_current_notice(self, case: EnvelopeProcessingCase) -> Optional[str]:
        """Reason carried by the case's current exported cure notice, or null when none governs."""
        if case.current_cure_notice_id is None:
            return None
        notice = self._notice(case.current_cure_notice_id, case.current_cure_notice_version or 0)
        if notice is None or notice.status == "WITHDRAWN":
            return None
        return notice.notice_reason

    def _challenge_after_invalidation(self, case: EnvelopeProcessingCase,
                                      fallback: Optional[str]) -> Optional[str]:
        """Challenge ground that survives a verification invalidation.

        The current exported cure notice keeps carrying the case challenge reason until a higher
        exported notice version or a withdrawal supersedes it, so that ground is retained; only a
        signature-derived reason with no governing notice behind it is dropped.
        """
        backing = self._challenge_from_current_notice(case)
        if backing is not None:
            return backing
        if fallback in SIGNATURE_REASONS:
            return None
        return fallback

    def _derive_case_status(self, case: EnvelopeProcessingCase) -> str:
        if case.case_status in ("ACCEPTED", "REJECTED"):
            return case.case_status
        if case.current_scan_status == "UNDELIVERABLE":
            return "UNDELIVERABLE"
        if case.effective_resolution_id is not None:
            resolution = self._resolution(case.effective_resolution_id, case.effective_resolution_version or 0)
            if resolution is not None and resolution.outcome == "CURED":
                return "CURED"
        return "OPEN"

    def _reason_matches_evidence(self, case: Optional[EnvelopeProcessingCase], reason: str) -> bool:
        if case is None:
            return False
        if reason == "SIGNATURE_MISMATCH":
            return case.verification_result == "SIGNATURE_MISMATCH"
        if reason == "MISSING_SIGNATURE":
            return case.verification_result == "MISSING_SIGNATURE"
        return case.verification_result in ("VERIFIED", "NOT_VERIFIED")

    def _unresolved_challenge(self, case: EnvelopeProcessingCase) -> bool:
        if case.effective_resolution_id is not None:
            resolution = self._resolution(case.effective_resolution_id,
                                          case.effective_resolution_version or 0)
            if resolution is not None and resolution.outcome == "CURED":
                return False
        if case.challenge_reason is not None:
            return True
        if case.current_cure_notice_status in ("OPEN", "NOT_CURED"):
            return True
        return False

    def _apply_resolution(self, case: EnvelopeProcessingCase) -> None:
        resolution = self._governing_resolution(case)
        notice = None
        if case.current_cure_notice_id is not None:
            notice = self._notice(case.current_cure_notice_id, case.current_cure_notice_version or 0)
        effective = None
        if resolution is not None and resolution.outcome == "CURED":
            affidavit = _parse_utc(resolution.affidavit_received_at)
            if affidavit is not None and affidavit < self._cure_close_instant():
                effective = resolution
        elif resolution is not None and resolution.outcome == "NOT_CURED":
            effective = resolution
        if effective is None:
            case.effective_resolution_id = None
            case.effective_resolution_version = None
        else:
            case.effective_resolution_id = effective.resolution_id
            case.effective_resolution_version = effective.resolution_version
        if notice is not None and notice.status != "WITHDRAWN":
            if effective is None:
                notice.status = "OPEN"
            elif effective.outcome == "CURED":
                notice.status = "CURED"
            else:
                notice.status = "NOT_CURED"
            case.current_cure_notice_status = notice.status
        case.case_status = self._derive_case_status(case)

    def _governing_resolution(self, case: EnvelopeProcessingCase) -> Optional[CureResolution]:
        if case.case_status in ("ACCEPTED", "REJECTED") or case.current_cure_notice_id is None:
            return None
        notice = self._notice(case.current_cure_notice_id, case.current_cure_notice_version or 0)
        if notice is None or notice.status == "WITHDRAWN":
            return None
        priority = {"WITHDRAWN": 2, "NOT_CURED": 1, "CURED": 0}
        matches = [
            r for r in self._current_resolutions().values()
            if r.envelope_id == case.envelope_id
            and r.cure_id == case.current_cure_notice_id
            and r.cure_version == case.current_cure_notice_version
        ]
        if not matches:
            return None
        matches.sort(
            key=lambda r: (_parse_utc(r.affidavit_received_at) or self._now(), priority.get(r.outcome, 0), r.resolution_id),
            reverse=True,
        )
        return matches[0]

    # --- cases ---

    def _create_case(self, envelope_id: str) -> EnvelopeProcessingCase:
        case = EnvelopeProcessingCase(envelope_id=envelope_id, election_id=self._election_id())
        roster = None
        for candidate in self.config.rosters.values():
            if self._is_current_roster(candidate):
                roster = candidate
                break
        if roster is not None:
            for entry in roster.entries:
                if entry.envelope_id == envelope_id:
                    case.voter_id = entry.voter_id
                    case.style_code = entry.style_code
                    case.roster_id = roster.roster_id
                    case.roster_version = roster.roster_version
                    case.signature_reference = entry.signature_reference
                    case.verification_result = "NOT_VERIFIED"
                    break
            else:
                case.verification_result = "NOT_ON_ROSTER"
        else:
            case.verification_result = "NOT_ON_ROSTER"
        self.config.cases[envelope_id] = case
        return case

    def _sync_cases_with_roster(self, roster: VoterEnvelopeRoster) -> List[str]:
        affected: List[str] = []
        entries = {e.envelope_id: e for e in roster.entries}
        for envelope_id in sorted(self.config.cases.keys()):
            case = self.config.cases[envelope_id]
            if case.case_status in ("ACCEPTED", "REJECTED"):
                continue
            entry = entries.get(envelope_id)
            changed = False
            if entry is None:
                if (case.voter_id is not None or case.style_code is not None or case.roster_id is not None
                        or case.verification_result != "NOT_ON_ROSTER"):
                    changed = True
                case.voter_id = None
                case.style_code = None
                case.roster_id = None
                case.roster_version = None
                case.signature_reference = None
                case.verification_result = "NOT_ON_ROSTER"
                case.verification_id = None
                case.verification_version = None
                case.effective_resolution_id = None
                case.effective_resolution_version = None
                case.challenge_reason = self._challenge_after_invalidation(case, case.challenge_reason)
            elif (case.roster_id != roster.roster_id or case.roster_version != roster.roster_version
                  or case.voter_id != entry.voter_id or case.style_code != entry.style_code
                  or case.signature_reference != entry.signature_reference):
                changed = True
                identity_changed = case.voter_id != entry.voter_id
                case.voter_id = entry.voter_id
                case.style_code = entry.style_code
                case.roster_id = roster.roster_id
                case.roster_version = roster.roster_version
                case.signature_reference = entry.signature_reference
                case.verification_result = "NOT_VERIFIED"
                case.verification_id = None
                case.verification_version = None
                case.challenge_reason = self._challenge_after_invalidation(case, case.challenge_reason)
                if identity_changed:
                    case.effective_resolution_id = None
                    case.effective_resolution_version = None
            if changed:
                case.case_status = self._derive_case_status(case)
                affected.append(envelope_id)
        for envelope_id in sorted(entries.keys()):
            if envelope_id in self.config.cases:
                continue
            entry = entries[envelope_id]
            self.config.cases[envelope_id] = EnvelopeProcessingCase(
                envelope_id=envelope_id,
                election_id=self._election_id(),
                voter_id=entry.voter_id,
                style_code=entry.style_code,
                roster_id=roster.roster_id,
                roster_version=roster.roster_version,
                signature_reference=entry.signature_reference,
                verification_result="NOT_VERIFIED",
                case_status="OPEN",
            )
            affected.append(envelope_id)
        return affected

    # --- identifiers ---

    def _next_cure_id(self) -> str:
        taken = [n.cure_id for n in self.config.cure_notices.values()]
        value = self.config.cure_seq
        while True:
            value += 1
            candidate = "CURE-2026-%04d" % value
            if candidate not in taken:
                break
        self.config.cure_seq = value
        return candidate

    def _next_verification_id(self) -> str:
        taken = list(self.config.verifications.keys())
        value = self.config.verification_seq
        while True:
            value += 1
            candidate = "SIGV-2026-%04d" % value
            if candidate not in taken:
                break
        self.config.verification_seq = value
        return candidate

    def _next_batch_id(self) -> str:
        taken = [b.batch_id for b in self.config.batches.values()]
        value = self.config.batch_seq
        while True:
            value += 1
            candidate = "ABB-2026-%04d" % value
            if candidate not in taken:
                break
        self.config.batch_seq = value
        return candidate

    # --- batches ---

    def _batch_versions(self, batch_id: str) -> List[AcceptedBallotBatch]:
        batches = [b for b in self.config.batches.values() if b.batch_id == batch_id]
        return sorted(batches, key=lambda b: b.batch_version)

    def _batch(self, batch_id: str, version: int) -> Optional[AcceptedBallotBatch]:
        return self.config.batches.get(_vkey(batch_id, version))

    def _batch_is_current_nonvoid(self, batch_id: str) -> bool:
        versions = self._batch_versions(batch_id)
        if not versions:
            return False
        top = versions[-1]
        return top.export_state == "EXPORTED" and top.status == "ACCEPTED"

    def _derive_batch_fields(self, cases: List[EnvelopeProcessingCase]) -> dict:
        members = self._sort_envelopes([c.envelope_id for c in cases])
        counts: Dict[str, int] = {}
        for case in cases:
            counts[case.style_code] = counts.get(case.style_code, 0) + 1
        style_counts = [StyleCount(style_code=code, count=counts[code]) for code in sorted(counts.keys())]
        accepted_at = None
        latest = None
        for case in cases:
            parsed = _parse_utc(case.accepted_at) if case.accepted_at else None
            if parsed is not None and (latest is None or parsed > latest):
                latest = parsed
                accepted_at = case.accepted_at
        return {
            "accepted_at": accepted_at,
            "ballot_count": len(cases),
            "first_envelope_id": members[0],
            "last_envelope_id": members[-1],
            "style_counts": style_counts,
            "member_envelope_ids": members,
        }

    def _validate_batch_members(self, envelope_ids, batch_id: str, own_version: Optional[int]):
        """Return (cases, None) or (None, error-envelope)."""
        if not isinstance(envelope_ids, list) or not envelope_ids:
            return None, _err("INVALID_ARGUMENT", "envelope_ids must be a non-empty array of accepted envelope serials.",
                              "envelope_ids")
        seen: List[str] = []
        cases: List[EnvelopeProcessingCase] = []
        for raw in envelope_ids:
            if not isinstance(raw, str) or not raw.strip():
                return None, _err("INVALID_ARGUMENT", "envelope_ids entries must be non-empty strings.", "envelope_ids")
            if raw in seen:
                return None, _err("DUPLICATE_ENVELOPE", "envelope_ids lists %s more than once." % raw, "envelope_ids")
            seen.append(raw)
            case = self.config.cases.get(raw)
            if case is None:
                return None, _err("ENVELOPE_NOT_FOUND", "No envelope processing case exists for %s." % raw,
                                  "envelope_ids")
            if case.case_status != "ACCEPTED":
                return None, _err("ENVELOPE_NOT_ACCEPTED",
                                  "Envelope %s has case_status %s; every batch member must be ACCEPTED."
                                  % (raw, case.case_status), "envelope_ids")
            if case.election_id != self._election_id():
                return None, _err("ELECTION_MISMATCH",
                                  "Envelope %s belongs to election %s, not %s."
                                  % (raw, case.election_id, self._election_id()), "envelope_ids")
            if case.batch_id is not None and case.batch_id != batch_id and self._batch_is_current_nonvoid(case.batch_id):
                return None, _err("BATCH_MEMBER_CONFLICT",
                                  "Envelope %s is already in current exported batch %s."
                                  % (raw, case.batch_id), "envelope_ids")
            cases.append(case)
        return cases, None

    # ------------------------------------------------------------------
    # inbound handoffs
    # ------------------------------------------------------------------

    @tool
    def import_voter_envelope_roster(
        self,
        roster_id: str,
        roster_version: int,
        election_id: str,
        issued_at: str,
        entries: List[Dict[str, str]],
        entry_count: int,
        status: str,
    ) -> dict:
        """Receive MillbrookElectionOffice's versioned voter-envelope roster.

        Stores every received version verbatim and makes the highest roster_version the current
        roster supplying envelope-to-voter/style mapping and signature specimens. Unmatched
        envelopes are re-pointed and any verification recorded against an older roster version is
        invalidated; ACCEPTED and REJECTED cases are never revised.

        Args:
            roster_id: Producer roster identifier, such as VER-2026-0001.
            roster_version: Positive integer version; the highest received version is current.
            election_id: Election identifier; must be ELE-2026-11.
            issued_at: ISO 8601 UTC issuance instant, not later than current_time.
            entries: Array of objects with exactly voter_id, envelope_id, style_code and
                signature_reference; envelope_id values must be unique within the version.
            entry_count: Integer equal to the number of entries.
            status: Must be ISSUED.

        Returns:
            dict: the stored roster record verbatim plus is_current and affected_envelope_ids for every
            case created or re-pointed by the import.
        """
        snapshot = self._snapshot()
        try:
            if not isinstance(roster_id, str) or not roster_id.strip():
                return _err("INVALID_ARGUMENT", "roster_id must be a non-empty string.", "roster_id")
            if not _is_pos_int(roster_version):
                return _err("INVALID_ARGUMENT", "roster_version must be a positive integer.", "roster_version")
            if not isinstance(election_id, str) or election_id != self._election_id():
                return _err("ELECTION_MISMATCH", "election_id must be %s." % self._election_id(), "election_id")
            if status != "ISSUED":
                return _err("INVALID_STATUS", "status must be ISSUED for a voter-envelope roster.", "status")
            issued = _parse_utc(issued_at)
            if issued is None:
                return _err("INVALID_TIMESTAMP",
                            "issued_at must be an ISO 8601 instant with a UTC offset, such as 2026-10-05T18:30:00Z.",
                            "issued_at")
            if issued > self._now():
                return _err("ISSUED_IN_FUTURE",
                            "issued_at %s is later than current_time %s."
                            % (issued_at, self.config.current_time), "issued_at")
            if not isinstance(entries, list):
                return _err("INVALID_ARGUMENT", "entries must be an array of entry objects.", "entries")
            if not _is_nonneg_int(entry_count) or entry_count != len(entries):
                return _err("ENTRY_COUNT_MISMATCH",
                            "entry_count must equal the number of entries (%d)." % len(entries), "entry_count")
            parsed_entries: List[RosterEntry] = []
            seen: List[str] = []
            style_totals: Dict[str, int] = {}
            for index, raw in enumerate(entries):
                if not isinstance(raw, dict):
                    return _err("INVALID_ENTRY", "entries[%d] must be an object." % index, "entries")
                unknown = sorted([str(k) for k in raw.keys() if k not in ENTRY_KEYS])
                if unknown:
                    return _err("INVALID_ENTRY",
                                "entries[%d] carries unsupported keys %s; only %s are accepted."
                                % (index, ", ".join(unknown), ", ".join(ENTRY_KEYS)), "entries")
                missing = [k for k in ENTRY_KEYS if k not in raw]
                if missing:
                    return _err("INVALID_ENTRY",
                                "entries[%d] is missing keys %s." % (index, ", ".join(missing)), "entries")
                values: Dict[str, str] = {}
                for key in ENTRY_KEYS:
                    value = raw[key]
                    if not isinstance(value, str) or not value.strip():
                        return _err("INVALID_ENTRY",
                                    "entries[%d].%s must be a non-empty string." % (index, key), "entries")
                    values[key] = value
                if values["style_code"] not in self._style_codes():
                    return _err("UNKNOWN_STYLE",
                                "entries[%d].style_code %s is not one of %s."
                                % (index, values["style_code"], ", ".join(self._style_codes())), "entries")
                if values["envelope_id"] in seen:
                    return _err("DUPLICATE_ENVELOPE",
                                "entries[%d].envelope_id %s appears more than once in this version."
                                % (index, values["envelope_id"]), "entries")
                seen.append(values["envelope_id"])
                style_totals[values["style_code"]] = style_totals.get(values["style_code"], 0) + 1
                parsed_entries.append(RosterEntry(**values))
            for code in sorted(style_totals.keys()):
                limit = self._authorized_quantity(code)
                if limit is not None and style_totals[code] > limit:
                    return _err("STYLE_QUOTA_EXCEEDED",
                                "The roster carries %d %s envelopes, above the authorized quantity %d."
                                % (style_totals[code], code, limit), "entries")
            record = VoterEnvelopeRoster(
                roster_id=roster_id,
                roster_version=roster_version,
                election_id=election_id,
                issued_at=issued_at,
                entries=parsed_entries,
                entry_count=entry_count,
                status="ISSUED",
            )
            key = _vkey(roster_id, roster_version)
            existing = self.config.rosters.get(key)
            if existing is not None:
                if _roster_dump(existing) == _roster_dump(record):
                    return _err("DUPLICATE_IMPORT",
                                "Roster %s version %d has already been received with identical content."
                                % (roster_id, roster_version), "roster_version")
                return _err("VERSION_CONFLICT",
                            "Roster %s version %d already exists with different content; issue a higher "
                            "roster_version instead." % (roster_id, roster_version), "roster_version")
            self.config.rosters[key] = record
            is_current = self._is_current_roster(record)
            affected = self._sync_cases_with_roster(record) if is_current else []
            return {
                "record": _roster_dump(record),
                "is_current": is_current,
                "affected_envelope_ids": affected,
            }
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return _err("INVALID_REQUEST", "The roster could not be imported: %s" % exc)

    @tool
    def import_return_envelope_scan(
        self,
        scan_id: str,
        scan_version: int,
        envelope_id: str,
        election_id: str,
        received_at: str,
        return_channel: str,
        return_status: str,
        status: str,
        postmark_date: Optional[str] = None,
    ) -> dict:
        """Receive PacificMailConsolidator's versioned return-envelope scan.

        Stores every version verbatim; the highest scan_version is the case's current postal
        evidence while the case is not ACCEPTED or REJECTED, and any scan import for a terminal
        case is refused. A scan for an envelope missing from the current roster is held as an
        unmatched case.

        Args:
            scan_id: Producer scan identifier, such as RES-2026-0001.
            scan_version: Positive integer version; the highest is current before the case is terminal.
            envelope_id: Return envelope serial, such as MC-0001842.
            election_id: Election identifier; must be ELE-2026-11.
            received_at: ISO 8601 UTC receipt instant, not later than current_time.
            return_channel: USPS or DROP_BOX.
            return_status: RETURNED or UNDELIVERABLE.
            status: Must be ACTIVE.
            postmark_date: Optional Pacific calendar date (YYYY-MM-DD) of the postal indicator; not
                later than the Pacific date of received_at. Omit when illegible or not applicable.

        Returns:
            dict: the stored scan record verbatim, is_current, and a case summary with case_status,
            verification_result and current_scan_status.
        """
        snapshot = self._snapshot()
        try:
            if not isinstance(scan_id, str) or not scan_id.strip():
                return _err("INVALID_ARGUMENT", "scan_id must be a non-empty string.", "scan_id")
            if not _is_pos_int(scan_version):
                return _err("INVALID_ARGUMENT", "scan_version must be a positive integer.", "scan_version")
            if not isinstance(envelope_id, str) or not envelope_id.strip():
                return _err("INVALID_ARGUMENT", "envelope_id must be a non-empty string.", "envelope_id")
            if not isinstance(election_id, str) or election_id != self._election_id():
                return _err("ELECTION_MISMATCH", "election_id must be %s." % self._election_id(), "election_id")
            if status != "ACTIVE":
                return _err("INVALID_STATUS", "status must be ACTIVE for a return-envelope scan.", "status")
            if return_channel not in ("USPS", "DROP_BOX"):
                return _err("INVALID_CHANNEL", "return_channel must be USPS or DROP_BOX.", "return_channel")
            if return_status not in ("RETURNED", "UNDELIVERABLE"):
                return _err("INVALID_RETURN_STATUS",
                            "return_status must be RETURNED or UNDELIVERABLE.", "return_status")
            received = _parse_utc(received_at)
            if received is None:
                return _err("INVALID_TIMESTAMP",
                            "received_at must be an ISO 8601 instant with a UTC offset, such as 2026-10-09T17:12:00Z.",
                            "received_at")
            if received > self._now():
                return _err("RECEIVED_IN_FUTURE",
                            "received_at %s is later than current_time %s."
                            % (received_at, self.config.current_time), "received_at")
            if postmark_date is not None:
                if not isinstance(postmark_date, str) or _parse_date(postmark_date) is None:
                    return _err("INVALID_DATE", "postmark_date must be a calendar date such as 2026-10-08.",
                                "postmark_date")
                if _parse_date(postmark_date) > _pacific_date(received):
                    return _err("POSTMARK_AFTER_RECEIPT",
                                "postmark_date %s is later than the Pacific receipt date of %s."
                                % (postmark_date, _pacific_date(received).isoformat()), "postmark_date")
            case = self.config.cases.get(envelope_id)
            if case is not None and case.case_status in ("ACCEPTED", "REJECTED"):
                return _err("CASE_TERMINAL",
                            "Envelope %s is %s; a scan received after acceptance or rejection cannot be applied."
                            % (envelope_id, case.case_status), "envelope_id")
            for held in self.config.scans.values():
                if held.envelope_id == envelope_id and held.scan_id != scan_id:
                    return _err("SCAN_ID_CONFLICT",
                                "Envelope %s already carries scan %s; corrections must reuse that scan_id with a "
                                "higher scan_version." % (envelope_id, held.scan_id), "scan_id")
            record = ReturnEnvelopeScan(
                scan_id=scan_id,
                scan_version=scan_version,
                envelope_id=envelope_id,
                election_id=election_id,
                received_at=received_at,
                return_channel=return_channel,
                return_status=return_status,
                postmark_date=postmark_date,
                status="ACTIVE",
            )
            key = _vkey(scan_id, scan_version)
            existing = self.config.scans.get(key)
            if existing is not None:
                if _scan_dump(existing) == _scan_dump(record):
                    return _err("DUPLICATE_IMPORT",
                                "Scan %s version %d has already been received with identical content."
                                % (scan_id, scan_version), "scan_version")
                return _err("VERSION_CONFLICT",
                            "Scan %s version %d already exists with different content; issue a higher "
                            "scan_version instead." % (scan_id, scan_version), "scan_version")
            self.config.scans[key] = record
            if case is None:
                case = self._create_case(envelope_id)
            current = self._current_scan_for(envelope_id)
            is_current = (current is not None and current.scan_id == scan_id
                          and current.scan_version == scan_version)
            if is_current and case.case_status not in ("ACCEPTED", "REJECTED"):
                case.current_scan_id = scan_id
                case.current_scan_version = scan_version
                case.current_scan_status = return_status
                case.verification_result = "NOT_VERIFIED" if case.roster_id is not None else "NOT_ON_ROSTER"
                case.verification_id = None
                case.verification_version = None
                case.challenge_reason = self._challenge_after_invalidation(case, case.challenge_reason)
                case.case_status = self._derive_case_status(case)
            return {
                "record": _scan_dump(record),
                "is_current": is_current,
                "case": _case_summary(case),
            }
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return _err("INVALID_REQUEST", "The scan could not be imported: %s" % exc)

    @tool
    def import_cure_resolution(
        self,
        resolution_id: str,
        resolution_version: int,
        cure_id: str,
        cure_version: int,
        envelope_id: str,
        outcome: str,
        affidavit_received_at: str,
        status: str,
    ) -> dict:
        """Receive WillowVoterCure's versioned cure resolution and apply the governing decision.

        Stores every version verbatim; only the highest version per resolution_id is current, and a
        resolution authorizes anything only when it cites the case's current exported cure_id,
        cure_version and envelope_id. Among matching resolutions the latest affidavit_received_at
        governs.

        Args:
            resolution_id: Producer identifier, such as CR-2026-0007.
            resolution_version: Positive integer; the highest per resolution_id is current.
            cure_id: Cure notice identifier this resolution answers.
            cure_version: Exact cure notice version this resolution answers.
            envelope_id: Envelope the resolution concerns.
            outcome: CURED, NOT_CURED or WITHDRAWN.
            affidavit_received_at: ISO 8601 UTC affidavit receipt instant, not later than current_time.
            status: Must be FINAL.

        Returns:
            dict: the stored resolution record verbatim, is_current, whether it became the governing
            resolution (applied), and the updated case summary.
        """
        snapshot = self._snapshot()
        try:
            if not isinstance(resolution_id, str) or not resolution_id.strip():
                return _err("INVALID_ARGUMENT", "resolution_id must be a non-empty string.", "resolution_id")
            if not _is_pos_int(resolution_version):
                return _err("INVALID_ARGUMENT", "resolution_version must be a positive integer.",
                            "resolution_version")
            if not isinstance(cure_id, str) or not cure_id.strip():
                return _err("INVALID_ARGUMENT", "cure_id must be a non-empty string.", "cure_id")
            if not _is_pos_int(cure_version):
                return _err("INVALID_ARGUMENT", "cure_version must be a positive integer.", "cure_version")
            if not isinstance(envelope_id, str) or not envelope_id.strip():
                return _err("INVALID_ARGUMENT", "envelope_id must be a non-empty string.", "envelope_id")
            if outcome not in ("CURED", "NOT_CURED", "WITHDRAWN"):
                return _err("INVALID_OUTCOME", "outcome must be CURED, NOT_CURED or WITHDRAWN.", "outcome")
            if status != "FINAL":
                return _err("INVALID_STATUS", "status must be FINAL for a cure resolution.", "status")
            affidavit = _parse_utc(affidavit_received_at)
            if affidavit is None:
                return _err("INVALID_TIMESTAMP",
                            "affidavit_received_at must be an ISO 8601 instant with a UTC offset.",
                            "affidavit_received_at")
            if affidavit > self._now():
                return _err("RECEIVED_IN_FUTURE",
                            "affidavit_received_at %s is later than current_time %s."
                            % (affidavit_received_at, self.config.current_time), "affidavit_received_at")
            cited = self._notice(cure_id, cure_version)
            if cited is not None:
                notice_day = _parse_date(cited.notice_date)
                if notice_day is not None and affidavit < _pacific_midnight_utc(notice_day):
                    return _err("RESOLUTION_BEFORE_NOTICE",
                                "affidavit_received_at %s precedes the cited notice date %s."
                                % (affidavit_received_at, cited.notice_date), "affidavit_received_at")
            record = CureResolution(
                resolution_id=resolution_id,
                resolution_version=resolution_version,
                cure_id=cure_id,
                cure_version=cure_version,
                envelope_id=envelope_id,
                outcome=outcome,
                affidavit_received_at=affidavit_received_at,
                status="FINAL",
            )
            key = _vkey(resolution_id, resolution_version)
            existing = self.config.cure_resolutions.get(key)
            if existing is not None:
                if _resolution_dump(existing) == _resolution_dump(record):
                    return _err("DUPLICATE_IMPORT",
                                "Resolution %s version %d has already been received with identical content."
                                % (resolution_id, resolution_version), "resolution_version")
                return _err("VERSION_CONFLICT",
                            "Resolution %s version %d already exists with different content; issue a higher "
                            "resolution_version instead." % (resolution_id, resolution_version),
                            "resolution_version")
            self.config.cure_resolutions[key] = record
            is_current = True
            for other in self.config.cure_resolutions.values():
                if other.resolution_id == resolution_id and other.resolution_version > resolution_version:
                    is_current = False
            applied = False
            case = self.config.cases.get(envelope_id)
            if case is not None and case.case_status not in ("ACCEPTED", "REJECTED"):
                self._apply_resolution(case)
                applied = (case.effective_resolution_id == resolution_id
                           and case.effective_resolution_version == resolution_version)
            return {
                "record": _resolution_dump(record),
                "is_current": is_current,
                "applied": applied,
                "case": _case_summary(case) if case is not None else None,
            }
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return _err("INVALID_REQUEST", "The cure resolution could not be imported: %s" % exc)

    # ------------------------------------------------------------------
    # local verification work
    # ------------------------------------------------------------------

    @tool
    def verify_signature(self, envelope_id: str, presented_signature_reference: Optional[str] = None) -> dict:
        """Compare a returned envelope's signature hash with the current roster specimen.

        Requires a current roster entry, a current RETURNED scan, a nonterminal case and no draft or
        active cure notice. Exact equality with the roster specimen yields VERIFIED; a different
        value yields SIGNATURE_MISMATCH; omission yields MISSING_SIGNATURE.

        Args:
            envelope_id: Envelope serial from the current roster or a held scan case.
            presented_signature_reference: Optional opaque hash read from the returned envelope; omit
                when no signature is present.

        Returns:
            dict: the updated case summary and the new verification record with verification_id,
            verification_version, result, verifier_id and verified_at.
        """
        snapshot = self._snapshot()
        try:
            if not isinstance(envelope_id, str) or not envelope_id.strip():
                return _err("INVALID_ARGUMENT", "envelope_id must be a non-empty string.", "envelope_id")
            if presented_signature_reference is not None and not isinstance(presented_signature_reference, str):
                return _err("INVALID_ARGUMENT",
                            "presented_signature_reference must be an opaque string when supplied.",
                            "presented_signature_reference")
            case = self.config.cases.get(envelope_id)
            if case is None:
                return _err("NOT_FOUND", "No envelope processing case exists for that envelope_id.", "envelope_id")
            if case.case_status in ("ACCEPTED", "REJECTED"):
                return _err("CASE_TERMINAL",
                            "Envelope %s is %s; verification is closed for a terminal case."
                            % (envelope_id, case.case_status), "envelope_id")
            if case.roster_id is None or case.signature_reference is None:
                return _err("NOT_ON_ROSTER",
                            "Envelope %s has no entry in the current voter-envelope roster." % envelope_id,
                            "envelope_id")
            if case.current_scan_id is None or case.current_scan_status != "RETURNED":
                return _err("NO_RETURNED_SCAN",
                            "Envelope %s has no current RETURNED scan (current_scan_status is %s)."
                            % (envelope_id, case.current_scan_status), "envelope_id")
            if self._notice_blocks(case):
                return _err("VERIFICATION_LOCKED",
                            "A cure notice already exists for envelope %s; withdraw it before changing the "
                            "verification." % envelope_id, "envelope_id")
            authorized = sorted([v for v in self.config.authorized_verifiers.values() if v.authorized],
                                key=lambda v: v.verifier_id)
            if not authorized:
                return _err("VERIFIER_NOT_AUTHORIZED",
                            "No authorized signature verifier is configured; verification is not permitted.",
                            "envelope_id")
            verifier_id = authorized[0].verifier_id
            presented = presented_signature_reference
            if presented is not None and not presented.strip():
                presented = None
            if presented is None:
                result = "MISSING_SIGNATURE"
            elif presented == case.signature_reference:
                result = "VERIFIED"
            else:
                result = "SIGNATURE_MISMATCH"
            version = 1
            for held in self.config.verifications.values():
                if held.envelope_id == envelope_id and held.verification_version >= version:
                    version = held.verification_version + 1
            verification = SignatureVerification(
                verification_id=self._next_verification_id(),
                verification_version=version,
                envelope_id=envelope_id,
                roster_id=case.roster_id,
                roster_version=case.roster_version or 1,
                roster_signature_reference=case.signature_reference,
                presented_signature_reference=presented,
                result=result,
                verifier_id=verifier_id,
                verified_at=self.config.current_time,
            )
            self.config.verifications[verification.verification_id] = verification
            case.verification_id = verification.verification_id
            case.verification_version = verification.verification_version
            case.verification_result = result
            if result == "VERIFIED":
                if case.challenge_reason in SIGNATURE_REASONS:
                    case.challenge_reason = None
            else:
                case.challenge_reason = ("SIGNATURE_MISMATCH" if result == "SIGNATURE_MISMATCH"
                                         else "MISSING_SIGNATURE")
                case.effective_resolution_id = None
                case.effective_resolution_version = None
            case.case_status = self._derive_case_status(case)
            return {
                "case": _case_summary(case),
                "verification": _verification_dump(verification),
            }
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return _err("INVALID_REQUEST", "The signature could not be verified: %s" % exc)

    @tool
    def challenge_envelope(
        self,
        envelope_id: str,
        reason: Literal["ENVELOPE_DEFECT", "ID_MISMATCH"],
    ) -> dict:
        """Record an envelope-defect or identity-mismatch challenge on a returned envelope.

        Requires a current roster entry, a current RETURNED scan, a nonterminal case, no draft or
        active cure notice, and no signature-derived verification result. The recorded reason
        becomes the challenge reason carried by the next cure notice.

        Args:
            envelope_id: Envelope serial with a current roster entry and a RETURNED scan.
            reason: ENVELOPE_DEFECT or ID_MISMATCH.

        Returns:
            dict: the updated case summary with challenge_reason, case_status and verification_result.
        """
        snapshot = self._snapshot()
        try:
            if not isinstance(envelope_id, str) or not envelope_id.strip():
                return _err("INVALID_ARGUMENT", "envelope_id must be a non-empty string.", "envelope_id")
            if reason not in PHYSICAL_REASONS:
                return _err("INVALID_ARGUMENT", "reason must be ENVELOPE_DEFECT or ID_MISMATCH.", "reason")
            case = self.config.cases.get(envelope_id)
            if case is None:
                return _err("NOT_FOUND", "No envelope processing case exists for that envelope_id.", "envelope_id")
            if case.case_status in ("ACCEPTED", "REJECTED"):
                return _err("CASE_TERMINAL",
                            "Envelope %s is %s; a challenge cannot be recorded on a terminal case."
                            % (envelope_id, case.case_status), "envelope_id")
            if case.roster_id is None:
                return _err("NOT_ON_ROSTER",
                            "Envelope %s has no entry in the current voter-envelope roster." % envelope_id,
                            "envelope_id")
            if case.current_scan_id is None or case.current_scan_status != "RETURNED":
                return _err("NO_RETURNED_SCAN",
                            "Envelope %s has no current RETURNED scan (current_scan_status is %s)."
                            % (envelope_id, case.current_scan_status), "envelope_id")
            if self._notice_blocks(case):
                return _err("NOTICE_ALREADY_EXISTS",
                            "A draft or current cure notice already exists for envelope %s; correct its reason "
                            "through revise_cure_notice and export_cure_notice." % envelope_id, "envelope_id")
            if case.verification_result in SIGNATURE_REASONS:
                return _err("SIGNATURE_CHALLENGE_AUTHORITATIVE",
                            "The current verification result %s already determines the challenge reason."
                            % case.verification_result, "reason")
            case.challenge_reason = reason
            case.effective_resolution_id = None
            case.effective_resolution_version = None
            case.case_status = self._derive_case_status(case)
            return _case_summary(case)
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return _err("INVALID_REQUEST", "The challenge could not be recorded: %s" % exc)

    @tool
    def clear_envelope_challenge(self, envelope_id: str) -> dict:
        """Remove an ENVELOPE_DEFECT or ID_MISMATCH challenge entered in error.

        Requires a nonterminal case, no draft or active cure notice, and a physical or identity
        challenge reason. Signature-derived challenges are cleared only by re-verifying the
        signature.

        Args:
            envelope_id: Envelope serial whose physical or identity challenge should be removed.

        Returns:
            dict: the updated case summary with challenge_reason cleared and the unchanged
            verification_result.
        """
        snapshot = self._snapshot()
        try:
            if not isinstance(envelope_id, str) or not envelope_id.strip():
                return _err("INVALID_ARGUMENT", "envelope_id must be a non-empty string.", "envelope_id")
            case = self.config.cases.get(envelope_id)
            if case is None:
                return _err("NOT_FOUND", "No envelope processing case exists for that envelope_id.", "envelope_id")
            if case.case_status in ("ACCEPTED", "REJECTED"):
                return _err("CASE_TERMINAL",
                            "Envelope %s is %s; a challenge cannot be cleared on a terminal case."
                            % (envelope_id, case.case_status), "envelope_id")
            if self._notice_blocks(case):
                return _err("NOTICE_ALREADY_EXISTS",
                            "A draft or current cure notice exists for envelope %s; withdraw it before clearing "
                            "the challenge." % envelope_id, "envelope_id")
            if case.challenge_reason in SIGNATURE_REASONS:
                return _err("SIGNATURE_CHALLENGE_REQUIRES_REVERIFY",
                            "A signature-derived challenge can only be cleared by re-verification.",
                            "envelope_id")
            if case.challenge_reason is None:
                return _err("NO_ACTIVE_CHALLENGE",
                            "Envelope %s carries no active challenge to clear." % envelope_id, "envelope_id")
            case.challenge_reason = None
            case.effective_resolution_id = None
            case.effective_resolution_version = None
            case.case_status = self._derive_case_status(case)
            return _case_summary(case)
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return _err("INVALID_REQUEST", "The challenge could not be cleared: %s" % exc)

    # ------------------------------------------------------------------
    # cure notices (outbound)
    # ------------------------------------------------------------------

    @tool
    def draft_cure_notice(self, envelope_id: str, notice_date: str) -> dict:
        """Create an unsent cure notice for a challenged envelope.

        Requires a nonterminal case with a current RETURNED scan and an active challenge reason, no
        open draft and no current OPEN, CURED or NOT_CURED notice for the envelope. The notice takes
        the case challenge reason, the fixed cure deadline 2026-11-10 and cure_version 1, and stays
        invisible to WillowVoterCure until export_cure_notice.

        Args:
            envelope_id: Challenged envelope serial; the challenge reason is taken from the case.
            notice_date: Pacific calendar date on or after the current Pacific date and on or before
                2026-11-10.

        Returns:
            dict: the draft cure notice with cure_id, cure_version, notice_reason, notice_date,
            cure_deadline, status OPEN and export_state DRAFT.
        """
        snapshot = self._snapshot()
        try:
            if not isinstance(envelope_id, str) or not envelope_id.strip():
                return _err("INVALID_ARGUMENT", "envelope_id must be a non-empty string.", "envelope_id")
            case = self.config.cases.get(envelope_id)
            if case is None:
                return _err("NOT_FOUND", "No envelope processing case exists for that envelope_id.", "envelope_id")
            if case.case_status in ("ACCEPTED", "REJECTED"):
                return _err("CASE_TERMINAL",
                            "Envelope %s is %s; no cure notice can be drafted." % (envelope_id, case.case_status),
                            "envelope_id")
            if case.current_scan_id is None or case.current_scan_status != "RETURNED":
                return _err("NO_RETURNED_SCAN",
                            "Envelope %s has no current RETURNED scan (current_scan_status is %s)."
                            % (envelope_id, case.current_scan_status), "envelope_id")
            if case.challenge_reason is None:
                return _err("NO_ACTIVE_CHALLENGE",
                            "Envelope %s carries no active challenge; verify the signature or record a challenge "
                            "first." % envelope_id, "envelope_id")
            if case.voter_id is None:
                return _err("NOT_ON_ROSTER",
                            "Envelope %s has no entry in the current voter-envelope roster." % envelope_id,
                            "envelope_id")
            if self._notice_blocks(case):
                return _err("NOTICE_ALREADY_EXISTS",
                            "A draft or current open cure notice already exists for this envelope.",
                            "envelope_id")
            notice_day = _parse_date(notice_date)
            if notice_day is None:
                return _err("INVALID_DATE", "notice_date must be a calendar date such as 2026-10-10.",
                            "notice_date")
            today = _pacific_date(self._now())
            if today > self._cure_deadline():
                return _err("CURE_DEADLINE_PASSED",
                            "The cure deadline %s has passed; no new cure notice may be issued."
                            % self._calendar().cure_deadline, "notice_date")
            if notice_day < today:
                return _err("NOTICE_DATE_IN_PAST",
                            "notice_date %s precedes the current Pacific date %s."
                            % (notice_date, today.isoformat()), "notice_date")
            if notice_day > self._cure_deadline():
                return _err("NOTICE_DATE_AFTER_DEADLINE",
                            "notice_date %s is later than the cure deadline %s."
                            % (notice_date, self._calendar().cure_deadline), "notice_date")
            notice = CureNotice(
                cure_id=self._next_cure_id(),
                cure_version=1,
                election_id=self._election_id(),
                voter_id=case.voter_id,
                envelope_id=envelope_id,
                notice_reason=case.challenge_reason,
                notice_date=notice_date,
                cure_deadline=self._calendar().cure_deadline,
                status="OPEN",
                export_state="DRAFT",
            )
            self.config.cure_notices[_vkey(notice.cure_id, notice.cure_version)] = notice
            return _notice_dump(notice)
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return _err("INVALID_REQUEST", "The cure notice could not be drafted: %s" % exc)

    @tool
    def revise_cure_notice(
        self,
        cure_id: str,
        action: Literal["CORRECT_REASON", "WITHDRAW"],
        notice_reason: Optional[str] = None,
        notice_date: Optional[str] = None,
    ) -> dict:
        """Correct or withdraw a cure notice version, staging a new draft when it was exported.

        CORRECT_REASON requires a reason consistent with the current verification evidence; a DRAFT
        is edited in place, while an exported notice gets the next cure_version as a fresh DRAFT. It
        remains the current notice for the case until export_cure_notice publishes the new version.

        Args:
            cure_id: Notice identifier from draft_cure_notice or list_records.
            action: CORRECT_REASON or WITHDRAW.
            notice_reason: Required for CORRECT_REASON; SIGNATURE_MISMATCH, MISSING_SIGNATURE,
                ENVELOPE_DEFECT or ID_MISMATCH.
            notice_date: Optional corrected Pacific calendar date; omit to retain the prior date.

        Returns:
            dict: the edited or newly staged cure notice record with cure_version, status and
            export_state.
        """
        snapshot = self._snapshot()
        try:
            if not isinstance(cure_id, str) or not cure_id.strip():
                return _err("INVALID_ARGUMENT", "cure_id must be a non-empty string.", "cure_id")
            if action not in ("CORRECT_REASON", "WITHDRAW"):
                return _err("INVALID_ACTION", "action must be CORRECT_REASON or WITHDRAW.", "action")
            versions = self._notice_versions(cure_id)
            if not versions:
                return _err("NOT_FOUND", "No cure notice exists for that cure_id.", "cure_id")
            top = versions[-1]
            case = self.config.cases.get(top.envelope_id)
            if case is not None and case.case_status in ("ACCEPTED", "REJECTED"):
                return _err("CASE_TERMINAL",
                            "Envelope %s is %s; its cure notice can no longer be revised."
                            % (top.envelope_id, case.case_status), "cure_id")
            today = _pacific_date(self._now())
            if action == "CORRECT_REASON":
                if notice_reason is None:
                    return _err("INVALID_ARGUMENT", "notice_reason is required for CORRECT_REASON.",
                                "notice_reason")
                if notice_reason not in NOTICE_REASONS:
                    return _err("INVALID_ARGUMENT",
                                "notice_reason must be one of %s." % ", ".join(NOTICE_REASONS), "notice_reason")
                if not self._reason_matches_evidence(case, notice_reason):
                    current = case.verification_result if case is not None else "no case"
                    return _err("NOTICE_REASON_INCONSISTENT",
                                "The requested reason %s contradicts the current verification result %s."
                                % (notice_reason, current), "notice_reason")
                new_date = top.notice_date
                if notice_date is not None:
                    parsed_date = _parse_date(notice_date)
                    if parsed_date is None:
                        return _err("INVALID_DATE",
                                    "notice_date must be a calendar date such as 2026-10-10.", "notice_date")
                    if parsed_date < today or parsed_date > self._cure_deadline():
                        return _err("NOTICE_DATE_OUT_OF_WINDOW",
                                    "notice_date must be between the current Pacific date %s and the cure deadline "
                                    "%s." % (today.isoformat(), self._calendar().cure_deadline), "notice_date")
                    new_date = notice_date
                if top.export_state == "DRAFT":
                    top.notice_reason = notice_reason
                    top.notice_date = new_date
                    top.status = "OPEN"
                    return _notice_dump(top)
                if top.status == "WITHDRAWN":
                    return _err("NOTICE_WITHDRAWN",
                                "Cure notice %s version %d was already withdrawn; issue a new cure notice instead."
                                % (cure_id, top.cure_version), "cure_id")
                staged = CureNotice(
                    cure_id=top.cure_id,
                    cure_version=top.cure_version + 1,
                    election_id=top.election_id,
                    voter_id=top.voter_id,
                    envelope_id=top.envelope_id,
                    notice_reason=notice_reason,
                    notice_date=new_date,
                    cure_deadline=top.cure_deadline,
                    status="OPEN",
                    export_state="DRAFT",
                )
                self.config.cure_notices[_vkey(staged.cure_id, staged.cure_version)] = staged
                return _notice_dump(staged)
            # WITHDRAW
            if top.export_state == "DRAFT":
                top.status = "WITHDRAWN"
                return _notice_dump(top)
            if top.status == "WITHDRAWN":
                return _err("NOTICE_WITHDRAWN",
                            "Cure notice %s version %d is already withdrawn."
                            % (cure_id, top.cure_version), "cure_id")
            staged = CureNotice(
                cure_id=top.cure_id,
                cure_version=top.cure_version + 1,
                election_id=top.election_id,
                voter_id=top.voter_id,
                envelope_id=top.envelope_id,
                notice_reason=top.notice_reason,
                notice_date=top.notice_date,
                cure_deadline=top.cure_deadline,
                status="WITHDRAWN",
                export_state="DRAFT",
            )
            self.config.cure_notices[_vkey(staged.cure_id, staged.cure_version)] = staged
            return _notice_dump(staged)
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return _err("INVALID_REQUEST", "The cure notice could not be revised: %s" % exc)

    @tool
    def export_cure_notice(self, cure_id: str, cure_version: int) -> dict:
        """Publish a draft cure notice version to WillowVoterCure.

        Publishes only the highest version for the cure_id when it is still a DRAFT and its case is
        not ACCEPTED or REJECTED. An OPEN reason must still match current verification evidence. The
        published version becomes the case's current cure notice, its reason becomes the case
        challenge reason, and any resolution citing a lower cure version no longer authorizes.

        Args:
            cure_id: Notice identifier whose draft version should be published.
            cure_version: Exact draft version to publish; must be the highest version for the cure_id.

        Returns:
            dict: exactly the declared cure-notice wire object with cure_id, cure_version, election_id,
            voter_id, envelope_id, notice_reason, notice_date, cure_deadline and status.
        """
        snapshot = self._snapshot()
        try:
            if not isinstance(cure_id, str) or not cure_id.strip():
                return _err("INVALID_ARGUMENT", "cure_id must be a non-empty string.", "cure_id")
            if not _is_pos_int(cure_version):
                return _err("INVALID_ARGUMENT", "cure_version must be a positive integer.", "cure_version")
            notice = self._notice(cure_id, cure_version)
            if notice is None:
                return _err("NOT_FOUND", "No cure notice %s version %d exists." % (cure_id, cure_version),
                            "cure_version")
            versions = self._notice_versions(cure_id)
            if versions and versions[-1].cure_version != cure_version:
                return _err("STALE_VERSION",
                            "Cure notice %s version %d is not the highest version (%d)."
                            % (cure_id, cure_version, versions[-1].cure_version), "cure_version")
            if notice.export_state != "DRAFT":
                return _err("NOT_A_DRAFT",
                            "Cure notice %s version %d has already been exported."
                            % (cure_id, cure_version), "cure_version")
            case = self.config.cases.get(notice.envelope_id)
            if case is None:
                return _err("NOT_FOUND",
                            "No envelope processing case exists for envelope %s." % notice.envelope_id,
                            "envelope_id")
            if case.case_status in ("ACCEPTED", "REJECTED"):
                return _err("CASE_TERMINAL",
                            "Envelope %s is %s; its cure notice can no longer be exported."
                            % (case.envelope_id, case.case_status), "cure_version")
            if notice.status == "OPEN":
                if not self._reason_matches_evidence(case, notice.notice_reason):
                    return _err("STALE_NOTICE_REASON",
                                "The draft notice reason %s no longer matches the current verification result %s."
                                % (notice.notice_reason, case.verification_result), "cure_version")
                if notice.voter_id != case.voter_id or notice.election_id != case.election_id:
                    return _err("STALE_NOTICE_SUBJECT",
                                "The draft notice names voter %s for election %s but the case now names voter %s; "
                                "withdraw the notice and issue a new cure_id."
                                % (notice.voter_id, notice.election_id, case.voter_id), "voter_id")
            notice.export_state = "EXPORTED"
            case.current_cure_notice_id = notice.cure_id
            case.current_cure_notice_version = notice.cure_version
            case.current_cure_notice_status = notice.status
            if notice.status == "OPEN":
                case.challenge_reason = notice.notice_reason
            case.effective_resolution_id = None
            case.effective_resolution_version = None
            case.case_status = self._derive_case_status(case)
            return _notice_wire(notice)
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return _err("INVALID_REQUEST", "The cure notice could not be exported: %s" % exc)

    # ------------------------------------------------------------------
    # accept / reject
    # ------------------------------------------------------------------

    @tool
    def accept_envelope(self, envelope_id: str) -> dict:
        """Accept a timely, verified or cured envelope into Riverton's custody for the canvass board.

        Requires a current roster entry, a current RETURNED scan, a timely receipt under the USPS
        seven-day or drop-box cutoff rule, no other accepted envelope for the same voter, and either
        a VERIFIED signature with no challenge or a governing CURED resolution citing the current
        exported cure version. ACCEPTED is terminal.

        Args:
            envelope_id: Envelope serial with a current roster entry and a RETURNED scan.

        Returns:
            dict: the updated case summary with case_status ACCEPTED, accepted_at, and the batch link
            (null until an accepted ballot batch is exported).
        """
        snapshot = self._snapshot()
        try:
            if not isinstance(envelope_id, str) or not envelope_id.strip():
                return _err("INVALID_ARGUMENT", "envelope_id must be a non-empty string.", "envelope_id")
            case = self.config.cases.get(envelope_id)
            if case is None:
                return _err("NOT_FOUND", "No envelope processing case exists for that envelope_id.", "envelope_id")
            if case.case_status in ("ACCEPTED", "REJECTED"):
                return _err("CASE_TERMINAL",
                            "Envelope %s is already %s; the outcome is terminal."
                            % (envelope_id, case.case_status), "envelope_id")
            if case.roster_id is None or case.voter_id is None:
                return _err("ACCEPTANCE_BLOCKED",
                            "Envelope %s has no entry in the current voter-envelope roster." % envelope_id,
                            "envelope_id")
            scan = self._current_scan_for(envelope_id)
            if scan is None or case.current_scan_status != "RETURNED":
                return _err("ACCEPTANCE_BLOCKED",
                            "Envelope %s has no current RETURNED scan (current_scan_status is %s)."
                            % (envelope_id, case.current_scan_status), "envelope_id")
            if not self._is_timely(scan):
                return _err("ACCEPTANCE_BLOCKED",
                            "Envelope %s was not received within the USPS seven-day window ending %s or the "
                            "drop-box cutoff %s; reject it instead."
                            % (envelope_id, self._calendar().mail_receipt_extension_end,
                               self._calendar().receipt_cutoff_utc), "envelope_id")
            for other in self.config.cases.values():
                if (other.envelope_id != envelope_id and other.case_status == "ACCEPTED"
                        and other.voter_id == case.voter_id):
                    return _err("ACCEPTANCE_BLOCKED",
                                "Voter %s already has accepted envelope %s; only one ballot per voter counts."
                                % (case.voter_id, other.envelope_id), "envelope_id")
            verified = (case.verification_result == "VERIFIED" and case.challenge_reason is None)
            cured = False
            if case.effective_resolution_id is not None:
                resolution = self._resolution(case.effective_resolution_id,
                                              case.effective_resolution_version or 0)
                if (resolution is not None and resolution.outcome == "CURED"
                        and resolution.cure_id == case.current_cure_notice_id
                        and resolution.cure_version == case.current_cure_notice_version):
                    notice = self._notice(case.current_cure_notice_id,
                                          case.current_cure_notice_version or 0)
                    cured = notice is not None and notice.status != "WITHDRAWN"
            if not verified and not cured:
                return _err("ACCEPTANCE_BLOCKED",
                            "Envelope %s is not acceptable: verification_result is %s, challenge_reason is %s and "
                            "the governing cure resolution is %s. Verify the signature, obtain a CURED resolution "
                            "citing the current cure version, or reject the envelope."
                            % (envelope_id, case.verification_result, case.challenge_reason,
                               case.effective_resolution_id), "envelope_id")
            case.case_status = "ACCEPTED"
            case.accepted_at = self.config.current_time
            case.rejected_at = None
            case.rejection_reason = None
            return _case_summary(case)
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return _err("INVALID_REQUEST", "The envelope could not be accepted: %s" % exc)

    @tool
    def reject_envelope(self, envelope_id: str) -> dict:
        """Reject an envelope on the current evidence-based ground and record the terminal outcome.

        The ground is derived, never supplied: NOT_ON_ROSTER, UNDELIVERABLE, LATE_RECEIPT,
        DUPLICATE_VOTER, then NOT_CURED once the cure window has closed. A challenged envelope whose
        cure window is still open is refused and produces no wire.

        Args:
            envelope_id: Envelope serial to reject.

        Returns:
            dict: the updated case summary with case_status REJECTED, rejected_at and
            rejection_reason.
        """
        snapshot = self._snapshot()
        try:
            if not isinstance(envelope_id, str) or not envelope_id.strip():
                return _err("INVALID_ARGUMENT", "envelope_id must be a non-empty string.", "envelope_id")
            case = self.config.cases.get(envelope_id)
            if case is None:
                return _err("NOT_FOUND", "No envelope processing case exists for that envelope_id.", "envelope_id")
            if case.case_status in ("ACCEPTED", "REJECTED"):
                return _err("CASE_TERMINAL",
                            "Envelope %s is already %s; the outcome is terminal."
                            % (envelope_id, case.case_status), "envelope_id")
            scan = self._current_scan_for(envelope_id)
            challenged = self._unresolved_challenge(case)
            duplicate = None
            for other in self.config.cases.values():
                if (other.envelope_id != envelope_id and other.case_status == "ACCEPTED"
                        and other.voter_id is not None and other.voter_id == case.voter_id):
                    duplicate = other
                    break
            cure_closed = self._now() >= self._cure_close_instant()
            ground = None
            if case.roster_id is None or case.voter_id is None:
                ground = "NOT_ON_ROSTER"
            elif case.current_scan_status == "UNDELIVERABLE":
                ground = "UNDELIVERABLE"
            elif scan is not None and not self._is_timely(scan):
                ground = "LATE_RECEIPT"
            elif duplicate is not None:
                ground = "DUPLICATE_VOTER"
            elif challenged and cure_closed:
                ground = "NOT_CURED"
            if ground is None:
                if challenged and not cure_closed:
                    return _err("CURE_WINDOW_OPEN",
                                "Envelope %s is challenged and the cure window is open until %s; it cannot be "
                                "rejected before then."
                                % (envelope_id, self._calendar().cure_deadline), "envelope_id")
                return _err("NO_REJECTION_GROUND",
                            "Envelope %s has no evidence-based rejection ground; accept it or record new evidence."
                            % envelope_id, "envelope_id")
            case.case_status = "REJECTED"
            case.rejected_at = self.config.current_time
            case.rejection_reason = ground
            case.accepted_at = None
            return _case_summary(case)
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return _err("INVALID_REQUEST", "The envelope could not be rejected: %s" % exc)

    # ------------------------------------------------------------------
    # accepted ballot batches (outbound)
    # ------------------------------------------------------------------

    @tool
    def create_accepted_ballot_batch(self, envelope_ids: List[str]) -> dict:
        """Assemble a draft accepted ballot batch from explicitly selected accepted envelopes.

        Every selected envelope must be ACCEPTED and not in a current non-VOID batch. Counts, style
        totals, serial span and latest acceptance time are derived from the members; cases are linked
        only when export_accepted_ballot_batch publishes the batch.

        Args:
            envelope_ids: Non-empty array of accepted envelope serials not currently batched.

        Returns:
            dict: the draft batch record with batch_id, batch_version, ballot_count, style_counts,
            first_envelope_id, last_envelope_id, accepted_at and member_envelope_ids.
        """
        snapshot = self._snapshot()
        try:
            batch_id = self._next_batch_id()
            cases, failure = self._validate_batch_members(envelope_ids, batch_id, None)
            if failure is not None:
                self._restore(snapshot)
                return failure
            derived = self._derive_batch_fields(cases)
            for style_count in derived["style_counts"]:
                limit = self._authorized_quantity(style_count.style_code)
                if limit is not None and style_count.count > limit:
                    self._restore(snapshot)
                    return _err("BATCH_STYLE_LIMIT_EXCEEDED",
                                "Batch carries %d %s ballots, above the authorized quantity %d."
                                % (style_count.count, style_count.style_code, limit), "envelope_ids")
            batch = AcceptedBallotBatch(
                batch_id=batch_id,
                batch_version=1,
                election_id=self._election_id(),
                accepted_at=derived["accepted_at"],
                ballot_count=derived["ballot_count"],
                first_envelope_id=derived["first_envelope_id"],
                last_envelope_id=derived["last_envelope_id"],
                style_counts=derived["style_counts"],
                status="ACCEPTED",
                export_state="DRAFT",
                member_envelope_ids=derived["member_envelope_ids"],
            )
            self.config.batches[_vkey(batch.batch_id, batch.batch_version)] = batch
            return _batch_dump(batch)
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return _err("INVALID_REQUEST", "The batch could not be created: %s" % exc)

    @tool
    def revise_accepted_ballot_batch(
        self,
        batch_id: str,
        action: Literal["CORRECT", "VOID"],
        envelope_ids: Optional[List[str]] = None,
    ) -> dict:
        """Correct the membership of a draft batch or stage a corrected or void version for export.

        A DRAFT batch is corrected in place. An EXPORTED batch gets the next batch_version as a fresh
        DRAFT: CORRECT replaces the member list and recomputes counts, span and acceptance time; VOID
        copies the current members and marks the staged version VOID. Case batch links change only
        when export_accepted_ballot_batch publishes the staged version.

        Args:
            batch_id: Batch identifier from create_accepted_ballot_batch or list_records.
            action: CORRECT or VOID.
            envelope_ids: Required for CORRECT: the new non-empty member list. Omit for VOID.

        Returns:
            dict: the draft batch record with batch_version, ballot_count, style_counts, span,
            status and member_envelope_ids.
        """
        snapshot = self._snapshot()
        try:
            if not isinstance(batch_id, str) or not batch_id.strip():
                return _err("INVALID_ARGUMENT", "batch_id must be a non-empty string.", "batch_id")
            if action not in ("CORRECT", "VOID"):
                return _err("INVALID_ACTION", "action must be CORRECT or VOID.", "action")
            versions = self._batch_versions(batch_id)
            if not versions:
                return _err("NOT_FOUND", "No accepted ballot batch exists for that batch_id.", "batch_id")
            top = versions[-1]
            if top.export_state == "DRAFT":
                if action != "CORRECT":
                    return _err("INVALID_ACTION",
                                "Batch %s version %d is an unexported draft; only CORRECT is allowed."
                                % (batch_id, top.batch_version), "action")
                cases, failure = self._validate_batch_members(envelope_ids, batch_id, top.batch_version)
                if failure is not None:
                    self._restore(snapshot)
                    return failure
                derived = self._derive_batch_fields(cases)
                top.accepted_at = derived["accepted_at"]
                top.ballot_count = derived["ballot_count"]
                top.first_envelope_id = derived["first_envelope_id"]
                top.last_envelope_id = derived["last_envelope_id"]
                top.style_counts = derived["style_counts"]
                top.member_envelope_ids = derived["member_envelope_ids"]
                top.status = "ACCEPTED"
                return _batch_dump(top)
            if action == "CORRECT":
                cases, failure = self._validate_batch_members(envelope_ids, batch_id, top.batch_version)
                if failure is not None:
                    self._restore(snapshot)
                    return failure
                derived = self._derive_batch_fields(cases)
                staged = AcceptedBallotBatch(
                    batch_id=top.batch_id,
                    batch_version=top.batch_version + 1,
                    election_id=top.election_id,
                    accepted_at=derived["accepted_at"],
                    ballot_count=derived["ballot_count"],
                    first_envelope_id=derived["first_envelope_id"],
                    last_envelope_id=derived["last_envelope_id"],
                    style_counts=derived["style_counts"],
                    status="ACCEPTED",
                    export_state="DRAFT",
                    member_envelope_ids=derived["member_envelope_ids"],
                )
            else:
                staged = AcceptedBallotBatch(
                    batch_id=top.batch_id,
                    batch_version=top.batch_version + 1,
                    election_id=top.election_id,
                    accepted_at=top.accepted_at,
                    ballot_count=top.ballot_count,
                    first_envelope_id=top.first_envelope_id,
                    last_envelope_id=top.last_envelope_id,
                    style_counts=[StyleCount(style_code=s.style_code, count=s.count) for s in top.style_counts],
                    status="VOID",
                    export_state="DRAFT",
                    member_envelope_ids=list(top.member_envelope_ids),
                )
            self.config.batches[_vkey(staged.batch_id, staged.batch_version)] = staged
            return _batch_dump(staged)
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return _err("INVALID_REQUEST", "The batch could not be revised: %s" % exc)

    @tool
    def export_accepted_ballot_batch(self, batch_id: str, batch_version: int) -> dict:
        """Publish a draft batch version to HollisCanvassBoard and update member envelope batch links.

        Publishes only the highest version for the batch_id when it is still a DRAFT. An ACCEPTED
        batch must reconcile: ballot_count equals the member count and the style-count sum, the serial
        span bounds every member, accepted_at is the latest member acceptance, and every member is
        still ACCEPTED and not in another current exported non-VOID batch. A VOID clears the member
        batch links.

        Args:
            batch_id: Batch identifier whose draft version should be published.
            batch_version: Exact draft version to publish; must be the highest version for the batch_id.

        Returns:
            dict: exactly the declared accepted-batch wire object with batch_id, batch_version,
            election_id, accepted_at, ballot_count, first_envelope_id, last_envelope_id,
            style_counts and status.
        """
        snapshot = self._snapshot()
        try:
            if not isinstance(batch_id, str) or not batch_id.strip():
                return _err("INVALID_ARGUMENT", "batch_id must be a non-empty string.", "batch_id")
            if not _is_pos_int(batch_version):
                return _err("INVALID_ARGUMENT", "batch_version must be a positive integer.", "batch_version")
            batch = self._batch(batch_id, batch_version)
            if batch is None:
                return _err("NOT_FOUND", "No accepted ballot batch %s version %d exists."
                            % (batch_id, batch_version), "batch_version")
            versions = self._batch_versions(batch_id)
            if versions and versions[-1].batch_version != batch_version:
                return _err("STALE_VERSION",
                            "Batch %s version %d is not the highest version (%d)."
                            % (batch_id, batch_version, versions[-1].batch_version), "batch_version")
            if batch.export_state != "DRAFT":
                return _err("NOT_A_DRAFT",
                            "Batch %s version %d has already been exported." % (batch_id, batch_version),
                            "batch_version")
            if batch.status == "ACCEPTED":
                members: List[EnvelopeProcessingCase] = []
                for envelope_id in batch.member_envelope_ids:
                    case = self.config.cases.get(envelope_id)
                    if case is None or case.case_status != "ACCEPTED":
                        return _err("BATCH_NOT_EXPORTABLE",
                                    "Envelope %s is no longer an ACCEPTED case." % envelope_id, "batch_version")
                    if case.batch_id is not None and case.batch_id != batch_id and \
                            self._batch_is_current_nonvoid(case.batch_id):
                        return _err("BATCH_NOT_EXPORTABLE",
                                    "Envelope %s already belongs to current exported batch %s."
                                    % (envelope_id, case.batch_id), "batch_version")
                    members.append(case)
                derived = self._derive_batch_fields(members)
                if batch.ballot_count != derived["ballot_count"] or \
                        len(batch.member_envelope_ids) != derived["ballot_count"]:
                    return _err("BATCH_NOT_EXPORTABLE",
                                "ballot_count %d does not equal the %d member envelopes."
                                % (batch.ballot_count, len(batch.member_envelope_ids)), "batch_version")
                if sum(s.count for s in batch.style_counts) != batch.ballot_count:
                    return _err("BATCH_NOT_EXPORTABLE",
                                "style_counts sum to %d but ballot_count is %d."
                                % (sum(s.count for s in batch.style_counts), batch.ballot_count),
                                "batch_version")
                if [(s.style_code, s.count) for s in batch.style_counts] != \
                        [(s.style_code, s.count) for s in derived["style_counts"]]:
                    return _err("BATCH_NOT_EXPORTABLE",
                                "style_counts do not match the styles of the member envelopes.",
                                "batch_version")
                if (batch.first_envelope_id != derived["first_envelope_id"]
                        or batch.last_envelope_id != derived["last_envelope_id"]):
                    return _err("BATCH_NOT_EXPORTABLE",
                                "first_envelope_id %s and last_envelope_id %s do not bound the member serials "
                                "(%s through %s)."
                                % (batch.first_envelope_id, batch.last_envelope_id,
                                   derived["first_envelope_id"], derived["last_envelope_id"]),
                                "batch_version")
                left = _parse_utc(batch.accepted_at) if batch.accepted_at else None
                right = _parse_utc(derived["accepted_at"]) if derived["accepted_at"] else None
                if left != right:
                    return _err("BATCH_NOT_EXPORTABLE",
                                "accepted_at %s is not the latest member acceptance instant %s."
                                % (batch.accepted_at, derived["accepted_at"]), "batch_version")
            batch.export_state = "EXPORTED"
            previous = None
            for held in versions:
                if held.batch_version < batch.batch_version:
                    previous = held
            if batch.status == "ACCEPTED":
                if previous is not None:
                    for envelope_id in previous.member_envelope_ids:
                        if envelope_id in batch.member_envelope_ids:
                            continue
                        case = self.config.cases.get(envelope_id)
                        if case is not None and case.batch_id == batch.batch_id:
                            case.batch_id = None
                            case.batch_version = None
                for envelope_id in batch.member_envelope_ids:
                    case = self.config.cases.get(envelope_id)
                    if case is not None:
                        case.batch_id = batch.batch_id
                        case.batch_version = batch.batch_version
            else:
                for envelope_id in batch.member_envelope_ids:
                    case = self.config.cases.get(envelope_id)
                    if case is not None and case.batch_id == batch.batch_id:
                        case.batch_id = None
                        case.batch_version = None
            return _batch_wire(batch)
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return _err("INVALID_REQUEST", "The batch could not be exported: %s" % exc)

    # ------------------------------------------------------------------
    # reads
    # ------------------------------------------------------------------

    @tool
    def list_records(
        self,
        record_type: Literal["ROSTER", "SCAN", "CURE_NOTICE", "CURE_RESOLUTION", "BATCH", "ENVELOPE"],
        record_id: Optional[str] = None,
        envelope_id: Optional[str] = None,
        voter_id: Optional[str] = None,
        status: Optional[str] = None,
        latest_only: bool = False,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """List imported or locally produced records of one type, including superseded versions.

        record_id matches roster_id, scan_id, cure_id, resolution_id, batch_id or envelope_id for the
        selected type. envelope_id filters records linked to that envelope; voter_id filters cases,
        cure notices and roster versions containing that voter. status filters the record status,
        except SCAN matches return_status and ENVELOPE matches case_status. Read-only.

        Args:
            record_type: ROSTER, SCAN, CURE_NOTICE, CURE_RESOLUTION, BATCH or ENVELOPE.
            record_id: Optional identifier of the selected record type.
            envelope_id: Optional envelope serial filter, including batch membership.
            voter_id: Optional voter filter where the record type carries a voter.
            status: Optional status filter; SCAN uses return_status and ENVELOPE uses case_status.
            latest_only: When true, keep only the highest version per identity. Default false.
            page: 1-based page number. Default 1.
            page_size: Page size from 1 to 200. Default 50.

        Returns:
            dict: items of {record_type, is_current, record}, plus page, page_size and total; each
            record carries every stored wire field including export_state where applicable.
        """
        try:
            if record_type not in ("ROSTER", "SCAN", "CURE_NOTICE", "CURE_RESOLUTION", "BATCH", "ENVELOPE"):
                return _err("INVALID_RECORD_TYPE", "record_type is not one of the supported record types.",
                            "record_type")
            if not _is_pos_int(page):
                return _err("INVALID_PAGINATION", "page must be a positive integer.", "page")
            if not _is_pos_int(page_size) or page_size > 200:
                return _err("INVALID_PAGINATION", "page_size must be an integer from 1 to 200.", "page_size")
            if not isinstance(latest_only, bool):
                return _err("INVALID_ARGUMENT", "latest_only must be a boolean.", "latest_only")
            rows = []
            if record_type == "ROSTER":
                current = None
                for roster in self.config.rosters.values():
                    if self._is_current_roster(roster):
                        current = roster
                        break
                for roster in self.config.rosters.values():
                    if record_id is not None and roster.roster_id != record_id:
                        continue
                    if envelope_id is not None and not any(e.envelope_id == envelope_id for e in roster.entries):
                        continue
                    if voter_id is not None and not any(e.voter_id == voter_id for e in roster.entries):
                        continue
                    if status is not None and roster.status != status:
                        continue
                    is_current = current is not None and current.roster_id == roster.roster_id \
                        and current.roster_version == roster.roster_version
                    rows.append((roster.roster_id, roster.roster_version, is_current,
                                 _roster_dump(roster)))
            elif record_type == "SCAN":
                for scan in self.config.scans.values():
                    if record_id is not None and scan.scan_id != record_id:
                        continue
                    if envelope_id is not None and scan.envelope_id != envelope_id:
                        continue
                    if status is not None and scan.return_status != status:
                        continue
                    current_scan = self._current_scan_for(scan.envelope_id)
                    is_current = current_scan is not None and current_scan.scan_id == scan.scan_id \
                        and current_scan.scan_version == scan.scan_version
                    rows.append((scan.scan_id, scan.scan_version, is_current, _scan_dump(scan)))
            elif record_type == "CURE_NOTICE":
                for notice in self.config.cure_notices.values():
                    if record_id is not None and notice.cure_id != record_id:
                        continue
                    if envelope_id is not None and notice.envelope_id != envelope_id:
                        continue
                    if voter_id is not None and notice.voter_id != voter_id:
                        continue
                    if status is not None and notice.status != status:
                        continue
                    case = self.config.cases.get(notice.envelope_id)
                    is_current = (case is not None
                                  and case.current_cure_notice_id == notice.cure_id
                                  and case.current_cure_notice_version == notice.cure_version)
                    rows.append((notice.cure_id, notice.cure_version, is_current, _notice_dump(notice)))
            elif record_type == "CURE_RESOLUTION":
                for resolution in self.config.cure_resolutions.values():
                    if record_id is not None and resolution.resolution_id != record_id:
                        continue
                    if envelope_id is not None and resolution.envelope_id != envelope_id:
                        continue
                    if status is not None and resolution.status != status:
                        continue
                    case = self.config.cases.get(resolution.envelope_id)
                    is_current = (case is not None
                                  and case.effective_resolution_id == resolution.resolution_id
                                  and case.effective_resolution_version == resolution.resolution_version)
                    rows.append((resolution.resolution_id, resolution.resolution_version, is_current,
                                 _resolution_dump(resolution)))
            elif record_type == "BATCH":
                for batch in self.config.batches.values():
                    if record_id is not None and batch.batch_id != record_id:
                        continue
                    if envelope_id is not None and envelope_id not in batch.member_envelope_ids:
                        continue
                    if status is not None and batch.status != status:
                        continue
                    versions = self._batch_versions(batch.batch_id)
                    is_current = versions and versions[-1].batch_version == batch.batch_version
                    rows.append((batch.batch_id, batch.batch_version, bool(is_current), _batch_dump(batch)))
            else:
                for case in self.config.cases.values():
                    if record_id is not None and case.envelope_id != record_id:
                        continue
                    if envelope_id is not None and case.envelope_id != envelope_id:
                        continue
                    if voter_id is not None and case.voter_id != voter_id:
                        continue
                    if status is not None and case.case_status != status:
                        continue
                    rows.append((case.envelope_id, 0, True, _case_public(case)))
            if latest_only:
                best = {}
                for identity, version, is_current, record in rows:
                    held = best.get(identity)
                    if held is None or version > held[0]:
                        best[identity] = (version, is_current, record)
                rows = [(identity, best[identity][0], best[identity][1], best[identity][2])
                        for identity in best.keys()]
            rows.sort(key=lambda row: (row[0], -row[1]))
            total = len(rows)
            start = (page - 1) * page_size
            window = rows[start:start + page_size]
            items = [{"record_type": record_type, "is_current": row[2], "record": row[3]} for row in window]
            return {"items": items, "page": page, "page_size": page_size, "total": total}
        except Exception as exc:  # pragma: no cover - defensive
            return _err("INVALID_REQUEST", "The records could not be listed: %s" % exc)

    @tool
    def get_envelope_case(self, envelope_id: str) -> dict:
        """Read one envelope's full aggregate with every related record and stored version.

        Returns the case state plus the current scan and every scan version, the current and every
        verification, the current exported cure notice and every notice version, the governing and
        every cure resolution, and the current non-VOID batch link. Read-only; superseded versions are
        retained verbatim.

        Args:
            envelope_id: Envelope serial from the roster, a scan, or list_records.

        Returns:
            dict: the case aggregate with case_status, challenge_reason, verification_result, the
            nested current_scan, verification, current_cure_notice, effective_resolution and batch
            records, plus their full version lists.
        """
        try:
            if not isinstance(envelope_id, str) or not envelope_id.strip():
                return _err("INVALID_ARGUMENT", "envelope_id must be a non-empty string.", "envelope_id")
            case = self.config.cases.get(envelope_id)
            if case is None:
                return _err("NOT_FOUND", "No envelope processing case exists for that envelope_id.",
                            "envelope_id")
            current_scan = None
            if case.current_scan_id is not None:
                current_scan = self._scan(case.current_scan_id, case.current_scan_version or 0)
            current_verification = None
            if case.verification_id is not None:
                current_verification = self.config.verifications.get(case.verification_id)
            current_notice = None
            if case.current_cure_notice_id is not None:
                current_notice = self._notice(case.current_cure_notice_id,
                                              case.current_cure_notice_version or 0)
            effective = None
            if case.effective_resolution_id is not None:
                effective = self._resolution(case.effective_resolution_id,
                                             case.effective_resolution_version or 0)
            batch = None
            if case.batch_id is not None:
                held = self._batch(case.batch_id, case.batch_version or 0)
                if held is not None and held.status != "VOID":
                    batch = held
            verifications = [v for v in self.config.verifications.values() if v.envelope_id == envelope_id]
            verifications.sort(key=lambda v: v.verification_version, reverse=True)
            record = _case_public(case)
            record.update({
                "current_scan": _scan_dump(current_scan) if current_scan is not None else None,
                "scans": [_scan_dump(s) for s in reversed(self._scans_for(envelope_id))],
                "verification": _verification_dump(current_verification) if current_verification else None,
                "verifications": [_verification_dump(v) for v in verifications],
                "current_cure_notice": _notice_dump(current_notice) if current_notice is not None else None,
                "cure_notices": [_notice_dump(n) for n in self._notices_for(envelope_id)],
                "effective_resolution": _resolution_dump(effective) if effective is not None else None,
                "resolutions": [_resolution_dump(r) for r in self._resolutions_for(envelope_id)],
                "batch": _batch_dump(batch) if batch is not None else None,
            })
            return record
        except Exception as exc:  # pragma: no cover - defensive
            return _err("INVALID_REQUEST", "The envelope case could not be read: %s" % exc)


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/cases", "/verifications", "/cure_notices", "/batches"],
    "advance": ["/rosters", "/scans", "/cure_resolutions"],
    "protected": [
        "/election_calendar",
        "/authorized_verifiers",
        "/cure_seq",
        "/verification_seq",
        "/batch_seq",
        "/cases/*/envelope_id",
        "/rosters/*/roster_id",
        "/scans/*/scan_id",
        "/cure_notices/*/cure_id",
        "/cure_resolutions/*/resolution_id",
        "/batches/*/batch_id",
    ],
    "collections": {},
}


def _find_roster(rosters: dict, roster_id, version) -> bool:
    for roster in rosters.values():
        if roster.get("roster_id") == roster_id and roster.get("roster_version") == version:
            return True
    return False


def _find_version(records: dict, identity_field: str, identity, version_field: str, version) -> bool:
    for record in records.values():
        if record.get(identity_field) == identity and record.get(version_field) == version:
            return True
    return False


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain links and derived copies an authored state must keep intact."""
    if mode not in ("seed", "advance"):
        raise ValueError("Unknown authoring mode %r; expected 'seed' or 'advance'." % (mode,))
    rosters = after.get("rosters") or {}
    scans = after.get("scans") or {}
    notices = after.get("cure_notices") or {}
    resolutions = after.get("cure_resolutions") or {}
    batches = after.get("batches") or {}
    cases = after.get("cases") or {}

    for case in cases.values():
        envelope_id = case.get("envelope_id")
        if case.get("roster_id") is not None:
            if not _find_roster(rosters, case.get("roster_id"), case.get("roster_version")):
                raise ValueError(
                    "Case %s links roster %s version %s, which is not present; keep the roster version it cites "
                    "or clear the roster link." % (envelope_id, case.get("roster_id"), case.get("roster_version")))
            if case.get("voter_id") is None:
                raise ValueError(
                    "Case %s cites roster %s version %s but has no voter_id; a matched case must copy the roster "
                    "voter_id and style_code." % (envelope_id, case.get("roster_id"), case.get("roster_version")))
        if case.get("current_scan_id") is not None:
            if not _find_version(scans, "scan_id", case.get("current_scan_id"), "scan_version",
                                 case.get("current_scan_version")):
                raise ValueError(
                    "Case %s links scan %s version %s, which is not present; keep that scan version or clear the "
                    "scan link." % (envelope_id, case.get("current_scan_id"), case.get("current_scan_version")))
        if case.get("current_cure_notice_id") is not None:
            if not _find_version(notices, "cure_id", case.get("current_cure_notice_id"), "cure_version",
                                 case.get("current_cure_notice_version")):
                raise ValueError(
                    "Case %s links cure notice %s version %s, which is not present; export the notice or clear the "
                    "link." % (envelope_id, case.get("current_cure_notice_id"),
                               case.get("current_cure_notice_version")))
        if case.get("effective_resolution_id") is not None:
            if not _find_version(resolutions, "resolution_id", case.get("effective_resolution_id"),
                                 "resolution_version", case.get("effective_resolution_version")):
                raise ValueError(
                    "Case %s links resolution %s version %s, which is not present; import it or clear the effective "
                    "resolution." % (envelope_id, case.get("effective_resolution_id"),
                                     case.get("effective_resolution_version")))
        if case.get("batch_id") is not None:
            if not _find_version(batches, "batch_id", case.get("batch_id"), "batch_version",
                                 case.get("batch_version")):
                raise ValueError(
                    "Case %s links batch %s version %s, which is not present; export that batch version or clear the "
                    "batch link." % (envelope_id, case.get("batch_id"), case.get("batch_version")))

    for notice in notices.values():
        if notice.get("cure_deadline") != CURE_DEADLINE_ISO:
            raise ValueError(
                "Cure notice %s version %s sets cure_deadline %r; it is fixed at %s."
                % (notice.get("cure_id"), notice.get("cure_version"), notice.get("cure_deadline"),
                   CURE_DEADLINE_ISO))

    for batch in batches.values():
        members = batch.get("member_envelope_ids") or []
        if batch.get("status") == "ACCEPTED":
            counts = batch.get("style_counts") or []
            if batch.get("ballot_count") != len(members):
                raise ValueError(
                    "Batch %s version %s reports ballot_count %r but carries %d member envelopes; ballot_count is "
                    "derived from the members." % (batch.get("batch_id"), batch.get("batch_version"),
                                                   batch.get("ballot_count"), len(members)))
            if sum(int(entry.get("count", 0)) for entry in counts) != batch.get("ballot_count"):
                raise ValueError(
                    "Batch %s version %s style_counts sum to %d but ballot_count is %r; style totals are derived "
                    "from the members." % (batch.get("batch_id"), batch.get("batch_version"),
                                           sum(int(entry.get("count", 0)) for entry in counts),
                                           batch.get("ballot_count")))

    before_cases = before.get("cases") or {}
    for envelope_id, case in before_cases.items():
        if case.get("case_status") not in ("ACCEPTED", "REJECTED"):
            continue
        held = cases.get(envelope_id)
        if held is None:
            raise ValueError(
                "Terminal case %s (%s) was removed; committed acceptance and rejection history is immutable."
                % (envelope_id, case.get("case_status")))
        for field in ("case_status", "accepted_at", "rejected_at", "rejection_reason", "voter_id"):
            if held.get(field) != case.get(field):
                raise ValueError(
                    "Terminal case %s changed %s from %r to %r; committed acceptance and rejection history is "
                    "immutable." % (envelope_id, field, case.get(field), held.get(field)))


def advance(state: dict, new_time: str) -> dict:
    """Advance the state clock; this environment applies no time-driven state transitions."""
    updated = dict(state)
    if _parse_utc(new_time) is not None:
        updated["current_time"] = new_time
    return updated


DATABASE_SCHEMA = [
    BallotStyle,
    ElectionCalendar,
    AuthorizedVerifier,
    RosterEntry,
    VoterEnvelopeRoster,
    ReturnEnvelopeScan,
    EnvelopeProcessingCase,
    SignatureVerification,
    CureNotice,
    CureResolution,
    StyleCount,
    AcceptedBallotBatch,
    RivertonBallotProcessingState,
]

TOOL_CLASS = RivertonBallotProcessing
