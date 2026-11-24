"""HollisCanvassBoard.

The Millbrook County canvassing board clerk's console for the 2026 Millbrook Municipal
General Election (ELE-2026-11). It imports versioned provisional ballot referrals from the
Millbrook Election Office and versioned accepted ballot batches from Riverton Ballot
Processing, records provisional eligibility decisions against the exact referral version,
derives the canvass tally, and exports versioned canvass certifications back to the
election office. It never processes returned envelopes or cure signatures.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

ELECTION_ID = "ELE-2026-11"
JURISDICTION_ID = "JUR-MC-01"

# Election Day in America/Los_Angeles as declared by the shared contract (inclusive bounds).
ELECTION_DAY_START_UTC = "2026-11-03T07:00:00Z"
ELECTION_DAY_END_UTC = "2026-11-04T04:00:00Z"
# Local sanity bound for accepted_at: mail-window start 2026-10-05 in America/Los_Angeles.
MAIL_WINDOW_START_UTC = "2026-10-05T07:00:00Z"

STYLE_ORDER = ("BS-NORTH", "BS-SOUTH", "BS-AT-LARGE")
REASON_CODES = (
    "ADDRESS_CONFIRMATION",
    "ELIGIBILITY_CHALLENGE",
    "MISSING_ID",
    "WRONG_PRECINCT",
)
DECISIONS = ("COUNTED", "REJECTED")
VERSION_REASONS = ("RECOUNT", "COURT_ORDER", "BATCH_CORRECTION", "REFERRAL_CORRECTION")

BallotStyleCode = Literal["BS-NORTH", "BS-SOUTH", "BS-AT-LARGE"]
BatchStatus = Literal["ACCEPTED", "VOID"]
ReferralStatus = Literal["OPEN", "CANCELED"]
CertificationStatus = Literal["CERTIFIED"]
ReasonCode = Literal[
    "ADDRESS_CONFIRMATION", "ELIGIBILITY_CHALLENGE", "MISSING_ID", "WRONG_PRECINCT"
]
ProvisionalOutcome = Literal["COUNTED", "REJECTED"]
VersionReason = Literal["RECOUNT", "COURT_ORDER", "BATCH_CORRECTION", "REFERRAL_CORRECTION"]


# ---------------------------------------------------------------------------
# Small pure helpers
# ---------------------------------------------------------------------------
def _err(code: str, message: str, field: str) -> dict:
    """Build the native error envelope."""
    return {"error": {"code": code, "message": message, "field": field}}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_utc(value) -> Optional[datetime]:
    """Parse an ISO 8601 UTC timestamp into an aware UTC datetime."""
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


def _parse_iso_date(value) -> Optional[date]:
    """Parse a strict YYYY-MM-DD calendar date."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        return None
    if not (text[:4].isdigit() and text[5:7].isdigit() and text[8:].isdigit()):
        return None
    try:
        return date(int(text[:4]), int(text[5:7]), int(text[8:]))
    except ValueError:
        return None


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (n - 1))


def _pacific_offset_hours(dt_utc: datetime) -> int:
    """US Pacific offset (UTC-7 DST / UTC-8 standard) for an aware UTC instant."""
    year = dt_utc.year
    start_local = datetime.combine(_nth_sunday(year, 3, 2), time(2, 0))
    end_local = datetime.combine(_nth_sunday(year, 11, 1), time(2, 0))
    start_utc = start_local.replace(tzinfo=timezone.utc) + timedelta(hours=8)
    end_utc = end_local.replace(tzinfo=timezone.utc) + timedelta(hours=7)
    if start_utc <= dt_utc < end_utc:
        return -7
    return -8


def _pacific_date(dt_utc: datetime) -> date:
    return (dt_utc + timedelta(hours=_pacific_offset_hours(dt_utc))).date()


def _ref_key(referral_id: str, version: int) -> str:
    return f"{referral_id}#{version}"


def _batch_key(batch_id: str, version: int) -> str:
    return f"{batch_id}#{version}"


def _cert_key(certification_id: str, version: int) -> str:
    return f"{certification_id}#{version}"


def _dec_key(referral_id: str, version: int, sequence: int) -> str:
    return f"{referral_id}#{version}#{sequence}"


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class ElectionCalendar(BaseModel):
    jurisdiction_id: str = Field(
        default=JURISDICTION_ID, description="Millbrook County jurisdiction code."
    )
    jurisdiction_name: str = Field(
        default="Millbrook County, Oregon", description="Jurisdiction display name."
    )
    election_id: str = Field(
        default=ELECTION_ID, description="Election code ELE-2026-11."
    )
    election_name: str = Field(
        default="2026 Millbrook Municipal General Election",
        description="Election display name.",
    )
    election_day: str = Field(
        default="2026-11-03",
        description="Election day in America/Los_Angeles, YYYY-MM-DD.",
    )
    time_zone: str = Field(
        default="America/Los_Angeles",
        description="IANA time zone used for every calendar date and deadline.",
    )
    election_day_deadline_utc: str = Field(
        default=ELECTION_DAY_END_UTC,
        description="8 p.m. Pacific on election day expressed in ISO 8601 UTC.",
    )
    challenge_deadline: str = Field(
        default="2026-11-17",
        description="14th calendar day after the election; ELIGIBILITY_CHALLENGE may only be COUNTED on or before this Pacific date.",
    )
    certification_target: str = Field(
        default="2026-11-24",
        description="County certification target date in America/Los_Angeles (advisory).",
    )
    abstract_outer_limit: str = Field(
        default="2026-11-30",
        description="27th day after the election; statutory outer limit for delivering abstracts.",
    )


class BallotStyle(BaseModel):
    style_code: BallotStyleCode = Field(
        default="BS-NORTH", description="Ballot style code: BS-NORTH, BS-SOUTH or BS-AT-LARGE."
    )
    style_name: str = Field(
        default="North District", description="Ballot style display name."
    )


def _default_styles() -> Dict[str, BallotStyle]:
    return {
        "BS-NORTH": BallotStyle(style_code="BS-NORTH", style_name="North District"),
        "BS-SOUTH": BallotStyle(style_code="BS-SOUTH", style_name="South District"),
        "BS-AT-LARGE": BallotStyle(style_code="BS-AT-LARGE", style_name="At-Large"),
    }


class StyleCount(BaseModel):
    style_code: BallotStyleCode = Field(
        ..., description="Ballot style code carried in the accepted-batch wire."
    )
    count: int = Field(
        default=0, ge=0, description="Integer ballots of that style; counts sum to ballot_count."
    )


class AcceptedBallotBatch(BaseModel):
    batch_id: str = Field(..., description="Accepted batch business identifier, received verbatim.")
    batch_version: int = Field(
        ..., ge=1, description="Positive replacement version; highest version per batch_id is current."
    )
    election_id: str = Field(default=ELECTION_ID, description="Election code; must be ELE-2026-11.")
    accepted_at: str = Field(
        ..., description="ISO 8601 UTC acceptance timestamp received verbatim."
    )
    ballot_count: int = Field(
        ..., ge=0, description="Integer ballots in the batch; equals the sum of style_counts."
    )
    first_envelope_id: str = Field(
        ..., description="First envelope serial in the batch, retained verbatim."
    )
    last_envelope_id: str = Field(
        ..., description="Last envelope serial in the batch, retained verbatim."
    )
    style_counts: List[StyleCount] = Field(
        default_factory=list, description="Per-style ballot counts carried in the wire."
    )
    status: BatchStatus = Field(
        ..., description="ACCEPTED or VOID; only a current ACCEPTED version contributes to the canvass."
    )


class ProvisionalBallotReferral(BaseModel):
    referral_id: str = Field(..., description="Referral business identifier, received verbatim.")
    referral_version: int = Field(
        ..., ge=1, description="Positive replacement version; highest version per referral_id is current."
    )
    election_id: str = Field(default=ELECTION_ID, description="Election code; must be ELE-2026-11.")
    provisional_ballot_id: str = Field(
        ..., description="Provisional ballot identifier carried in the wire."
    )
    voter_id: str = Field(..., description="Voter identifier carried in the wire.")
    reason_code: ReasonCode = Field(
        ..., description="ADDRESS_CONFIRMATION, ELIGIBILITY_CHALLENGE, MISSING_ID or WRONG_PRECINCT."
    )
    voted_at: str = Field(
        ..., description="ISO 8601 UTC time the provisional ballot was voted."
    )
    referral_date: str = Field(
        ..., description="Pacific calendar date of the referral, YYYY-MM-DD."
    )
    status: ReferralStatus = Field(
        ..., description="OPEN or CANCELED; only a current OPEN version may receive a decision."
    )


class ProvisionalDecision(BaseModel):
    referral_id: str = Field(..., description="Referral identifier this decision is bound to.")
    referral_version: int = Field(
        ..., ge=1, description="Exact referral version this decision authorizes."
    )
    decision_sequence: int = Field(
        ..., ge=1, description="1, then 2, 3, ... for corrections on the same referral version."
    )
    decision: ProvisionalOutcome = Field(..., description="COUNTED or REJECTED.")
    decided_at: str = Field(..., description="ISO 8601 UTC time the board reached the decision.")
    basis: str = Field(..., description="Evidence citation recorded by the board.")


class CertificationDecision(BaseModel):
    referral_id: str = Field(..., description="Referral identifier cited in the certification wire.")
    referral_version: int = Field(..., ge=1, description="Referral version cited in the wire.")
    decision: ProvisionalOutcome = Field(..., description="COUNTED or REJECTED.")


class BatchVersionRef(BaseModel):
    batch_id: str = Field(..., description="Accepted batch identifier supplying certified ballots.")
    batch_version: int = Field(..., ge=1, description="Exact batch version that supplied the count.")


class CanvassCertification(BaseModel):
    certification_id: str = Field(..., description="Certification business identifier.")
    certification_version: int = Field(
        ..., ge=1, description="1, 2, 3, ...; highest version per certification_id is current."
    )
    election_id: str = Field(default=ELECTION_ID, description="Election code ELE-2026-11.")
    certified_at: str = Field(
        ..., description="ISO 8601 UTC certification timestamp supplied by the clerk, preserved exactly."
    )
    accepted_ballot_batches: List[str] = Field(
        default_factory=list, description="Sorted batch_id strings included at export time."
    )
    provisional_decisions: List[CertificationDecision] = Field(
        default_factory=list,
        description="Referral version decisions cited in the certification wire.",
    )
    total_ballots_counted: int = Field(
        ..., ge=0, description="Derived total: included batch ballots plus COUNTED provisional decisions."
    )
    status: CertificationStatus = Field(
        default="CERTIFIED", description="CERTIFIED for every exported version."
    )
    version_reason: Optional[VersionReason] = Field(
        default=None, description="Local audit reason for versions after 1; null for version 1."
    )
    supersedes_certification_version: Optional[int] = Field(
        default=None, description="Local audit: previous highest version superseded, or null."
    )
    source_batch_versions: List[BatchVersionRef] = Field(
        default_factory=list,
        description="Local audit: exact batch versions that supplied the certified batch list.",
    )


class Database(BaseModel):
    current_time: str = Field(
        default="2026-09-14T16:00:00+00:00",
        description="Current instant in ISO 8601 UTC; advanced by the runtime, read by every tool.",
    )
    calendars: Dict[str, ElectionCalendar] = Field(
        default_factory=lambda: {ELECTION_ID: ElectionCalendar()},
        description="Jurisdiction and election calendar reference rows keyed by election_id.",
    )
    ballot_styles: Dict[str, BallotStyle] = Field(
        default_factory=_default_styles,
        description="Closed ballot-style catalogue keyed by style_code.",
    )
    accepted_ballot_batches: Dict[str, AcceptedBallotBatch] = Field(
        default_factory=dict,
        description="Received accepted-ballot batch versions keyed by batch_id#batch_version.",
    )
    provisional_ballot_referrals: Dict[str, ProvisionalBallotReferral] = Field(
        default_factory=dict,
        description="Received provisional referral versions keyed by referral_id#referral_version.",
    )
    provisional_decisions: Dict[str, ProvisionalDecision] = Field(
        default_factory=dict,
        description="Board decisions keyed by referral_id#referral_version#decision_sequence.",
    )
    canvass_certifications: Dict[str, CanvassCertification] = Field(
        default_factory=dict,
        description="Exported certification versions keyed by certification_id#certification_version.",
    )


DATABASE_SCHEMA = [
    ElectionCalendar,
    BallotStyle,
    StyleCount,
    AcceptedBallotBatch,
    ProvisionalBallotReferral,
    ProvisionalDecision,
    CertificationDecision,
    BatchVersionRef,
    CanvassCertification,
    Database,
]


AUTHORING_POLICY = {
    "seed": [
        "/accepted_ballot_batches",
        "/provisional_ballot_referrals",
    ],
    "advance": [],
    "protected": [
        "/provisional_decisions",
        "/canvass_certifications",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for authored state. Pure: never mutates its inputs."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("authoring payloads must be objects")

    b_batches = before.get("accepted_ballot_batches") or {}
    a_batches = after.get("accepted_ballot_batches") or {}
    b_refs = before.get("provisional_ballot_referrals") or {}
    a_refs = after.get("provisional_ballot_referrals") or {}
    a_decisions = after.get("provisional_decisions") or {}
    a_certs = after.get("canvass_certifications") or {}

    if mode != "seed":
        for key, row in b_batches.items():
            if key not in a_batches:
                raise ValueError(
                    f"accepted batch {key} would be removed; received records are immutable"
                )
            if a_batches[key] != row:
                raise ValueError(
                    f"accepted batch {key} would be edited; import a corrected higher batch_version instead"
                )
        for key, row in b_refs.items():
            if key not in a_refs:
                raise ValueError(
                    f"referral {key} would be removed; received records are immutable"
                )
            if a_refs[key] != row:
                raise ValueError(
                    f"referral {key} would be edited; import a corrected higher referral_version instead"
                )

    for key, batch in a_batches.items():
        counts = batch.get("style_counts") or []
        total = 0
        for item in counts:
            value = item.get("count")
            if not isinstance(value, int) or value < 0:
                raise ValueError(
                    f"accepted batch {key} style_counts entry {item.get('style_code')} has count {value}; counts must be non-negative integers"
                )
            total += value
        if total != batch.get("ballot_count"):
            raise ValueError(
                f"accepted batch {key} style_counts sum to {total} but ballot_count is {batch.get('ballot_count')}; supply counts that sum to ballot_count"
            )

    for key, decision in a_decisions.items():
        rid = decision.get("referral_id")
        ver = decision.get("referral_version")
        if _ref_key(rid, ver) not in a_refs:
            raise ValueError(
                f"decision {key} cites referral {rid} version {ver}, which is not held; import that referral version first"
            )

    for key, cert in a_certs.items():
        source = {
            ref.get("batch_id"): ref.get("batch_version")
            for ref in (cert.get("source_batch_versions") or [])
        }
        batch_total = 0
        for batch_id in cert.get("accepted_ballot_batches") or []:
            version = source.get(batch_id)
            if version is None:
                candidates = [
                    int(k.split("#")[-1])
                    for k in a_batches
                    if k.split("#")[0] == batch_id
                ]
                version = max(candidates) if candidates else None
            row = a_batches.get(_batch_key(batch_id, version)) if version is not None else None
            if row is None:
                raise ValueError(
                    f"certification {key} cites accepted batch {batch_id} version {version}, which is not held; cite a received batch version"
                )
            if row.get("status") != "ACCEPTED":
                raise ValueError(
                    f"certification {key} cites accepted batch {batch_id} version {version} with status {row.get('status')}; only ACCEPTED batches contribute ballots"
                )
            batch_total += int(row.get("ballot_count") or 0)
        counted = sum(
            1
            for d in (cert.get("provisional_decisions") or [])
            if d.get("decision") == "COUNTED"
        )
        expected = batch_total + counted
        if cert.get("total_ballots_counted") != expected:
            raise ValueError(
                f"certification {key} total_ballots_counted {cert.get('total_ballots_counted')} does not equal the derived total {expected} ({batch_total} batch ballots plus {counted} counted provisional ballots)"
            )
        for d in cert.get("provisional_decisions") or []:
            if _ref_key(d.get("referral_id"), d.get("referral_version")) not in a_refs:
                raise ValueError(
                    f"certification {key} cites referral {d.get('referral_id')} version {d.get('referral_version')}, which is not held"
                )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class HollisCanvassBoard:
    """Canvassing board clerk's console for ELE-2026-11."""

    def __init__(self, config: dict):
        self.config = Database(**config)

    # -- internal helpers ---------------------------------------------------
    def _now(self) -> Optional[datetime]:
        return _parse_utc(self.config.current_time)

    def _calendar(self) -> Optional[ElectionCalendar]:
        return self.config.calendars.get(ELECTION_ID)

    def _challenge_deadline(self) -> Optional[date]:
        calendar = self._calendar()
        if calendar is None:
            return None
        return _parse_iso_date(calendar.challenge_deadline)

    def _current_batch_versions(self) -> Dict[str, int]:
        current: Dict[str, int] = {}
        for row in self.config.accepted_ballot_batches.values():
            best = current.get(row.batch_id)
            if best is None or row.batch_version > best:
                current[row.batch_id] = row.batch_version
        return current

    def _current_referral_versions(self) -> Dict[str, int]:
        current: Dict[str, int] = {}
        for row in self.config.provisional_ballot_referrals.values():
            best = current.get(row.referral_id)
            if best is None or row.referral_version > best:
                current[row.referral_id] = row.referral_version
        return current

    def _decisions_for(self, referral_id: str, referral_version: int) -> List[ProvisionalDecision]:
        rows = [
            d
            for d in self.config.provisional_decisions.values()
            if d.referral_id == referral_id and d.referral_version == referral_version
        ]
        rows.sort(key=lambda d: d.decision_sequence)
        return rows

    def _active_decision(self, referral_id: str, referral_version: int) -> Optional[ProvisionalDecision]:
        rows = self._decisions_for(referral_id, referral_version)
        return rows[-1] if rows else None

    def _certification_cites(self, referral_id: str, referral_version: int) -> bool:
        for cert in self.config.canvass_certifications.values():
            for decision in cert.provisional_decisions:
                if (
                    decision.referral_id == referral_id
                    and decision.referral_version == referral_version
                ):
                    return True
        return False

    def _certifications_for(self, certification_id: str) -> List[CanvassCertification]:
        rows = [
            c
            for c in self.config.canvass_certifications.values()
            if c.certification_id == certification_id
        ]
        rows.sort(key=lambda c: c.certification_version)
        return rows

    def _validate_decision_body(self, referral, decision, decided_at, basis) -> Optional[dict]:
        if decision not in DECISIONS:
            return _err("INVALID_DECISION", "decision must be COUNTED or REJECTED", "decision")
        if not isinstance(basis, str) or not basis.strip():
            return _err(
                "INVALID_BASIS",
                "basis must be a non-empty evidence citation; a COUNTED decision must record the valid-registration and proper-cast finding",
                "basis",
            )
        decided_dt = _parse_utc(decided_at)
        if decided_dt is None:
            return _err(
                "INVALID_TIMESTAMP",
                "decided_at must be an ISO 8601 UTC timestamp",
                "decided_at",
            )
        voted_dt = _parse_utc(referral.voted_at)
        if voted_dt is None or decided_dt < voted_dt:
            return _err(
                "DECISION_BEFORE_VOTE",
                f"decided_at must be on or after the referral's voted_at {referral.voted_at}",
                "decided_at",
            )
        referral_date = _parse_iso_date(referral.referral_date)
        if referral_date is None or _pacific_date(decided_dt) < referral_date:
            return _err(
                "DECISION_BEFORE_REFERRAL",
                f"decided_at's America/Los_Angeles date must be on or after referral_date {referral.referral_date}",
                "decided_at",
            )
        now = self._now()
        if now is None or decided_dt > now:
            return _err(
                "FUTURE_DECISION",
                f"decided_at must not be after current_time {self.config.current_time}",
                "decided_at",
            )
        if decision == "COUNTED" and referral.reason_code == "ELIGIBILITY_CHALLENGE":
            deadline = self._challenge_deadline()
            if deadline is not None and _pacific_date(decided_dt) > deadline:
                return _err(
                    "CHALLENGE_DEADLINE_PASSED",
                    f"An ELIGIBILITY_CHALLENGE may be COUNTED only on or before {deadline.isoformat()} in America/Los_Angeles; record REJECTED after that date",
                    "decision",
                )
        return None

    def _derive(self) -> dict:
        """Single derivation of the canvass used by both the tally read and the export."""
        batches = list(self.config.accepted_ballot_batches.values())
        current_batches: Dict[str, AcceptedBallotBatch] = {}
        for row in batches:
            best = current_batches.get(row.batch_id)
            if best is None or row.batch_version > best.batch_version:
                current_batches[row.batch_id] = row
        superseded = [
            row
            for row in batches
            if row.batch_version < current_batches[row.batch_id].batch_version
        ]
        superseded.sort(key=lambda r: (r.batch_id, r.batch_version))
        included = sorted(
            [r for r in current_batches.values() if r.status == "ACCEPTED"],
            key=lambda r: r.batch_id,
        )
        excluded = sorted(
            [r for r in current_batches.values() if r.status != "ACCEPTED"],
            key=lambda r: r.batch_id,
        )

        current_refs: Dict[str, ProvisionalBallotReferral] = {}
        for row in self.config.provisional_ballot_referrals.values():
            best = current_refs.get(row.referral_id)
            if best is None or row.referral_version > best.referral_version:
                current_refs[row.referral_id] = row
        open_refs = sorted(
            [r for r in current_refs.values() if r.status == "OPEN"], key=lambda r: r.referral_id
        )
        decided: List[tuple] = []
        undecided: List[ProvisionalBallotReferral] = []
        for referral in open_refs:
            active = self._active_decision(referral.referral_id, referral.referral_version)
            if active is None:
                undecided.append(referral)
            else:
                decided.append((active, referral))

        style_totals = {code: 0 for code in STYLE_ORDER}
        for row in included:
            for entry in row.style_counts:
                style_totals[entry.style_code] = style_totals.get(entry.style_code, 0) + entry.count

        batch_total = sum(row.ballot_count for row in included)
        counted = sum(1 for decision, _ in decided if decision.decision == "COUNTED")

        return {
            "included": included,
            "excluded": excluded,
            "superseded": superseded,
            "decisions": decided,
            "undecided": undecided,
            "style_totals": style_totals,
            "batch_total": batch_total,
            "counted": counted,
            "total": batch_total + counted,
        }

    def _derived_wire(self) -> tuple:
        derived = self._derive()
        batch_ids = [row.batch_id for row in derived["included"]]
        decisions = [
            {
                "referral_id": decision.referral_id,
                "referral_version": decision.referral_version,
                "decision": decision.decision,
            }
            for decision, _ in derived["decisions"]
        ]
        return batch_ids, decisions, derived["total"]

    # -- inbound handoffs ---------------------------------------------------
    @tool
    def import_provisional_ballot_referral(
        self,
        referral_id: str,
        referral_version: int,
        election_id: str,
        provisional_ballot_id: str,
        voter_id: str,
        reason_code: Literal[
            "ADDRESS_CONFIRMATION", "ELIGIBILITY_CHALLENGE", "MISSING_ID", "WRONG_PRECINCT"
        ],
        voted_at: str,
        referral_date: str,
        status: Literal["OPEN", "CANCELED"],
    ) -> dict:
        """Receive and store verbatim a versioned provisional ballot referral from Millbrook Election Office.

        The stored record is the subject of record_provisional_decision. The highest
        referral_version per referral_id becomes current; every received version stays readable.

        Args:
            referral_id: Referral business identifier carried in the wire.
            referral_version: Positive replacement version; the highest becomes current.
            election_id: Must be ELE-2026-11.
            provisional_ballot_id: Provisional ballot identifier carried in the wire.
            voter_id: Voter identifier carried in the wire.
            reason_code: ADDRESS_CONFIRMATION, ELIGIBILITY_CHALLENGE, MISSING_ID or WRONG_PRECINCT.
            voted_at: ISO 8601 UTC voting time on Election Day Pacific, not after current_time.
            referral_date: Pacific calendar date YYYY-MM-DD, on or after voted_at's Pacific date and not after today.
            status: OPEN or CANCELED.

        Returns:
            The stored wire fields plus is_current. On refusal an error object with code, message and field.
        """
        for field_name, value in (
            ("referral_id", referral_id),
            ("provisional_ballot_id", provisional_ballot_id),
            ("voter_id", voter_id),
        ):
            if not isinstance(value, str) or not value.strip():
                return _err("INVALID_FIELD", f"{field_name} must be a non-empty string", field_name)
        if not _is_int(referral_version) or referral_version < 1:
            return _err(
                "INVALID_VERSION", "referral_version must be a positive integer", "referral_version"
            )
        if election_id != ELECTION_ID or self._calendar() is None:
            return _err("INVALID_ELECTION", "election_id must be ELE-2026-11", "election_id")
        if reason_code not in REASON_CODES:
            return _err(
                "INVALID_REASON_CODE",
                "reason_code must be ADDRESS_CONFIRMATION, ELIGIBILITY_CHALLENGE, MISSING_ID or WRONG_PRECINCT",
                "reason_code",
            )
        if status not in ("OPEN", "CANCELED"):
            return _err("INVALID_STATUS", "status must be OPEN or CANCELED", "status")

        voted_dt = _parse_utc(voted_at)
        if voted_dt is None:
            return _err("INVALID_TIMESTAMP", "voted_at must be an ISO 8601 UTC timestamp", "voted_at")
        earliest = _parse_utc(ELECTION_DAY_START_UTC)
        latest = _parse_utc(ELECTION_DAY_END_UTC)
        if voted_dt < earliest or voted_dt > latest:
            return _err(
                "VOTE_OUTSIDE_ELECTION_DAY",
                f"voted_at must fall within Election Day in America/Los_Angeles ({ELECTION_DAY_START_UTC} through {ELECTION_DAY_END_UTC})",
                "voted_at",
            )
        now = self._now()
        if now is None or voted_dt > now:
            return _err(
                "FUTURE_VOTE",
                f"voted_at must not be after current_time {self.config.current_time}",
                "voted_at",
            )
        referral_day = _parse_iso_date(referral_date)
        if referral_day is None:
            return _err(
                "INVALID_DATE", "referral_date must be a YYYY-MM-DD calendar date", "referral_date"
            )
        if referral_day < _pacific_date(voted_dt):
            return _err(
                "INVALID_REFERRAL_DATE",
                f"referral_date must be on or after the America/Los_Angeles date of voted_at ({_pacific_date(voted_dt).isoformat()})",
                "referral_date",
            )
        if now is not None and referral_day > _pacific_date(now):
            return _err(
                "INVALID_REFERRAL_DATE",
                f"referral_date must not be after the current America/Los_Angeles date ({_pacific_date(now).isoformat()})",
                "referral_date",
            )

        key = _ref_key(referral_id, referral_version)
        existing = self.config.provisional_ballot_referrals.get(key)
        if existing is not None:
            identical = (
                existing.election_id == election_id
                and existing.provisional_ballot_id == provisional_ballot_id
                and existing.voter_id == voter_id
                and existing.reason_code == reason_code
                and existing.voted_at == voted_at
                and existing.referral_date == referral_date
                and existing.status == status
            )
            if identical:
                return _err(
                    "DUPLICATE_IMPORT",
                    f"Referral {referral_id} version {referral_version} is already held with identical values",
                    "referral_version",
                )
            return _err(
                "CONFLICTING_VERSION",
                f"Referral {referral_id} version {referral_version} is already held with different values; the producer must issue a higher referral_version",
                "referral_version",
            )

        try:
            row = ProvisionalBallotReferral(
                referral_id=referral_id,
                referral_version=referral_version,
                election_id=election_id,
                provisional_ballot_id=provisional_ballot_id,
                voter_id=voter_id,
                reason_code=reason_code,
                voted_at=voted_at,
                referral_date=referral_date,
                status=status,
            )
        except ValidationError as exc:
            return _err("INVALID_RECORD", f"referral rejected: {exc.errors()[0]['msg']}", "record")

        self.config.provisional_ballot_referrals[key] = row
        return {
            "referral_id": row.referral_id,
            "referral_version": row.referral_version,
            "election_id": row.election_id,
            "provisional_ballot_id": row.provisional_ballot_id,
            "voter_id": row.voter_id,
            "reason_code": row.reason_code,
            "voted_at": row.voted_at,
            "referral_date": row.referral_date,
            "status": row.status,
            "is_current": self._current_referral_versions().get(row.referral_id) == row.referral_version,
        }

    @tool
    def import_accepted_ballot_batch(
        self,
        batch_id: str,
        batch_version: int,
        election_id: str,
        accepted_at: str,
        ballot_count: int,
        first_envelope_id: str,
        last_envelope_id: str,
        style_counts: List[dict],
        status: Literal["ACCEPTED", "VOID"],
    ) -> dict:
        """Receive and store verbatim a versioned accepted ballot batch from Riverton Ballot Processing.

        The highest batch_version per batch_id becomes current; only a current ACCEPTED version
        supplies ballots to the canvass.

        Args:
            batch_id: Accepted batch business identifier carried in the wire.
            batch_version: Positive replacement version; the highest becomes current.
            election_id: Must be ELE-2026-11.
            accepted_at: ISO 8601 UTC acceptance time, not before the mail-window start and not after current_time.
            ballot_count: Integer ballot count; must equal the sum of style_counts counts.
            first_envelope_id: First envelope serial in the batch, retained verbatim.
            last_envelope_id: Last envelope serial in the batch, retained verbatim.
            style_counts: List of objects with keys style_code (BS-NORTH, BS-SOUTH or BS-AT-LARGE) and count (integer >= 0).
            status: ACCEPTED or VOID.

        Returns:
            The stored wire fields plus is_current. On refusal an error object with code, message and field.
        """
        for field_name, value in (
            ("batch_id", batch_id),
            ("first_envelope_id", first_envelope_id),
            ("last_envelope_id", last_envelope_id),
        ):
            if not isinstance(value, str) or not value.strip():
                return _err("INVALID_FIELD", f"{field_name} must be a non-empty string", field_name)
        if not _is_int(batch_version) or batch_version < 1:
            return _err("INVALID_VERSION", "batch_version must be a positive integer", "batch_version")
        if election_id != ELECTION_ID or self._calendar() is None:
            return _err("INVALID_ELECTION", "election_id must be ELE-2026-11", "election_id")
        if not _is_int(ballot_count) or ballot_count < 0:
            return _err(
                "INVALID_BALLOT_COUNT",
                "ballot_count must be a non-negative integer",
                "ballot_count",
            )
        if status not in ("ACCEPTED", "VOID"):
            return _err("INVALID_STATUS", "status must be ACCEPTED or VOID", "status")

        if not isinstance(style_counts, list):
            return _err(
                "INVALID_STYLE_COUNTS",
                "style_counts must be a list of objects with style_code and count",
                "style_counts",
            )
        parsed_counts: List[StyleCount] = []
        seen_styles: List[str] = []
        total = 0
        for item in style_counts:
            if not isinstance(item, dict):
                return _err(
                    "INVALID_STYLE_COUNTS",
                    "each style_counts entry must be an object with style_code and count",
                    "style_counts",
                )
            extra = set(item.keys()) - {"style_code", "count"}
            if extra:
                return _err(
                    "INVALID_STYLE_COUNTS",
                    f"style_counts entries accept only style_code and count; unexpected keys {sorted(extra)}",
                    "style_counts",
                )
            style_code = item.get("style_code")
            count = item.get("count")
            if style_code not in STYLE_ORDER:
                return _err(
                    "INVALID_STYLE_CODE",
                    f"style_code must be one of {', '.join(STYLE_ORDER)}",
                    "style_counts",
                )
            if style_code in seen_styles:
                return _err(
                    "INVALID_STYLE_COUNTS",
                    f"style_code {style_code} appears more than once in style_counts",
                    "style_counts",
                )
            if not _is_int(count) or count < 0:
                return _err(
                    "INVALID_STYLE_COUNTS",
                    f"count for style {style_code} must be a non-negative integer",
                    "style_counts",
                )
            seen_styles.append(style_code)
            total += count
            parsed_counts.append(StyleCount(style_code=style_code, count=count))
        if total != ballot_count:
            return _err(
                "STYLE_COUNT_MISMATCH",
                f"style_counts sum to {total} but ballot_count is {ballot_count}; supply counts that sum to ballot_count",
                "style_counts",
            )

        accepted_dt = _parse_utc(accepted_at)
        if accepted_dt is None:
            return _err(
                "INVALID_TIMESTAMP", "accepted_at must be an ISO 8601 UTC timestamp", "accepted_at"
            )
        if accepted_dt < _parse_utc(MAIL_WINDOW_START_UTC):
            return _err(
                "ACCEPTED_BEFORE_MAIL_WINDOW",
                f"accepted_at must not be before {MAIL_WINDOW_START_UTC} (mail-window start 2026-10-05 in America/Los_Angeles)",
                "accepted_at",
            )
        now = self._now()
        if now is None or accepted_dt > now:
            return _err(
                "FUTURE_ACCEPTANCE",
                f"accepted_at must not be after current_time {self.config.current_time}",
                "accepted_at",
            )

        key = _batch_key(batch_id, batch_version)
        existing = self.config.accepted_ballot_batches.get(key)
        if existing is not None:
            identical = (
                existing.election_id == election_id
                and existing.accepted_at == accepted_at
                and existing.ballot_count == ballot_count
                and existing.first_envelope_id == first_envelope_id
                and existing.last_envelope_id == last_envelope_id
                and existing.status == status
                and [
                    {"style_code": s.style_code, "count": s.count} for s in existing.style_counts
                ]
                == [
                    {"style_code": s.style_code, "count": s.count} for s in parsed_counts
                ]
            )
            if identical:
                return _err(
                    "DUPLICATE_IMPORT",
                    f"Accepted batch {batch_id} version {batch_version} is already held with identical values",
                    "batch_version",
                )
            return _err(
                "CONFLICTING_VERSION",
                f"Accepted batch {batch_id} version {batch_version} is already held with different values; the producer must issue a higher batch_version",
                "batch_version",
            )

        try:
            row = AcceptedBallotBatch(
                batch_id=batch_id,
                batch_version=batch_version,
                election_id=election_id,
                accepted_at=accepted_at,
                ballot_count=ballot_count,
                first_envelope_id=first_envelope_id,
                last_envelope_id=last_envelope_id,
                style_counts=parsed_counts,
                status=status,
            )
        except ValidationError as exc:
            return _err("INVALID_RECORD", f"batch rejected: {exc.errors()[0]['msg']}", "record")

        self.config.accepted_ballot_batches[key] = row
        return {
            "batch_id": row.batch_id,
            "batch_version": row.batch_version,
            "election_id": row.election_id,
            "accepted_at": row.accepted_at,
            "ballot_count": row.ballot_count,
            "first_envelope_id": row.first_envelope_id,
            "last_envelope_id": row.last_envelope_id,
            "style_counts": [
                {"style_code": s.style_code, "count": s.count} for s in row.style_counts
            ],
            "status": row.status,
            "is_current": self._current_batch_versions().get(row.batch_id) == row.batch_version,
        }

    # -- readback -----------------------------------------------------------
    @tool
    def list_provisional_ballot_referrals(
        self,
        referral_id: Optional[str] = None,
        provisional_ballot_id: Optional[str] = None,
        voter_id: Optional[str] = None,
        status: Optional[Literal["OPEN", "CANCELED"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received provisional ballot referral versions with their full decision history.

        Read-only. Every stored wire field is repeated verbatim; a voter can learn from an item
        whether the provisional ballot was counted and on what basis.

        Args:
            referral_id: Optional exact referral_id filter.
            provisional_ballot_id: Optional exact provisional_ballot_id filter.
            voter_id: Optional exact voter_id filter.
            status: Optional referral status filter: OPEN or CANCELED.
            current_only: When true, return only the highest referral_version per referral_id.
            limit: Page size from 1 to 200; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            Object with items (wire fields, is_current, decisions ordered by decision_sequence), total, limit and offset.
        """
        if status is not None and status not in ("OPEN", "CANCELED"):
            return _err("INVALID_FILTER", "status must be OPEN or CANCELED", "status")
        if current_only is None:
            current_only = False
        if not isinstance(current_only, bool):
            return _err("INVALID_FILTER", "current_only must be a boolean", "current_only")
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _err("INVALID_PAGINATION", "limit must be between 1 and 200", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("INVALID_PAGINATION", "offset must be greater than or equal to 0", "offset")

        current_versions = self._current_referral_versions()
        rows = [
            row
            for row in self.config.provisional_ballot_referrals.values()
            if (referral_id is None or row.referral_id == referral_id)
            and (provisional_ballot_id is None or row.provisional_ballot_id == provisional_ballot_id)
            and (voter_id is None or row.voter_id == voter_id)
            and (status is None or row.status == status)
        ]
        if current_only:
            rows = [r for r in rows if current_versions.get(r.referral_id) == r.referral_version]
        rows.sort(key=lambda r: (r.referral_id, r.referral_version))

        items = []
        for row in rows:
            decisions = self._decisions_for(row.referral_id, row.referral_version)
            active_sequence = decisions[-1].decision_sequence if decisions else None
            items.append(
                {
                    "referral_id": row.referral_id,
                    "referral_version": row.referral_version,
                    "election_id": row.election_id,
                    "provisional_ballot_id": row.provisional_ballot_id,
                    "voter_id": row.voter_id,
                    "reason_code": row.reason_code,
                    "voted_at": row.voted_at,
                    "referral_date": row.referral_date,
                    "status": row.status,
                    "is_current": current_versions.get(row.referral_id) == row.referral_version,
                    "decisions": [
                        {
                            "decision_sequence": d.decision_sequence,
                            "decision": d.decision,
                            "decided_at": d.decided_at,
                            "basis": d.basis,
                            "is_current": d.decision_sequence == active_sequence,
                        }
                        for d in decisions
                    ],
                }
            )
        return {
            "items": items[offset: offset + limit],
            "total": len(items),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def list_accepted_ballot_batches(
        self,
        batch_id: Optional[str] = None,
        status: Optional[Literal["ACCEPTED", "VOID"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received accepted ballot batch versions with their currentness.

        Read-only. Every stored wire field, including style_counts, is repeated verbatim so the
        clerk can confirm which batches are available for the canvass.

        Args:
            batch_id: Optional exact batch_id filter.
            status: Optional batch status filter: ACCEPTED or VOID.
            current_only: When true, return only the highest batch_version per batch_id.
            limit: Page size from 1 to 200; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            Object with items (wire fields plus is_current), total, limit and offset.
        """
        if status is not None and status not in ("ACCEPTED", "VOID"):
            return _err("INVALID_FILTER", "status must be ACCEPTED or VOID", "status")
        if current_only is None:
            current_only = False
        if not isinstance(current_only, bool):
            return _err("INVALID_FILTER", "current_only must be a boolean", "current_only")
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _err("INVALID_PAGINATION", "limit must be between 1 and 200", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("INVALID_PAGINATION", "offset must be greater than or equal to 0", "offset")

        current_versions = self._current_batch_versions()
        rows = [
            row
            for row in self.config.accepted_ballot_batches.values()
            if (batch_id is None or row.batch_id == batch_id)
            and (status is None or row.status == status)
        ]
        if current_only:
            rows = [r for r in rows if current_versions.get(r.batch_id) == r.batch_version]
        rows.sort(key=lambda r: (r.batch_id, r.batch_version))

        items = [
            {
                "batch_id": row.batch_id,
                "batch_version": row.batch_version,
                "election_id": row.election_id,
                "accepted_at": row.accepted_at,
                "ballot_count": row.ballot_count,
                "first_envelope_id": row.first_envelope_id,
                "last_envelope_id": row.last_envelope_id,
                "style_counts": [
                    {"style_code": s.style_code, "count": s.count} for s in row.style_counts
                ],
                "status": row.status,
                "is_current": current_versions.get(row.batch_id) == row.batch_version,
            }
            for row in rows
        ]
        return {
            "items": items[offset: offset + limit],
            "total": len(items),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def list_canvass_certifications(
        self,
        certification_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every exported canvass certification version with currentness, supersession and staleness.

        Read-only. is_stale is true when a new export would derive different batch, decision or
        total values from the current evidence, so the terminal record is unambiguous.

        Args:
            certification_id: Optional exact certification_id filter.
            current_only: When true, return only the highest certification_version per certification_id.
            limit: Page size from 1 to 200; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            Object with items (wire fields plus is_current, is_stale, version_reason, supersedes_certification_version, source_batch_versions), total, limit and offset.
        """
        if current_only is None:
            current_only = False
        if not isinstance(current_only, bool):
            return _err("INVALID_FILTER", "current_only must be a boolean", "current_only")
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _err("INVALID_PAGINATION", "limit must be between 1 and 200", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("INVALID_PAGINATION", "offset must be greater than or equal to 0", "offset")

        current_versions: Dict[str, int] = {}
        for row in self.config.canvass_certifications.values():
            best = current_versions.get(row.certification_id)
            if best is None or row.certification_version > best:
                current_versions[row.certification_id] = row.certification_version

        rows = [
            row
            for row in self.config.canvass_certifications.values()
            if certification_id is None or row.certification_id == certification_id
        ]
        if current_only:
            rows = [
                r
                for r in rows
                if current_versions.get(r.certification_id) == r.certification_version
            ]
        rows.sort(key=lambda r: (r.certification_id, r.certification_version))

        current_batches, current_decisions, current_total = self._derived_wire()
        items = []
        for row in rows:
            stored_decisions = [
                {
                    "referral_id": d.referral_id,
                    "referral_version": d.referral_version,
                    "decision": d.decision,
                }
                for d in row.provisional_decisions
            ]
            stale = (
                row.accepted_ballot_batches != current_batches
                or stored_decisions != current_decisions
                or row.total_ballots_counted != current_total
            )
            items.append(
                {
                    "certification_id": row.certification_id,
                    "certification_version": row.certification_version,
                    "election_id": row.election_id,
                    "certified_at": row.certified_at,
                    "accepted_ballot_batches": list(row.accepted_ballot_batches),
                    "provisional_decisions": stored_decisions,
                    "total_ballots_counted": row.total_ballots_counted,
                    "status": row.status,
                    "is_current": current_versions.get(row.certification_id)
                    == row.certification_version,
                    "is_stale": stale,
                    "version_reason": row.version_reason,
                    "supersedes_certification_version": row.supersedes_certification_version,
                    "source_batch_versions": [
                        {"batch_id": s.batch_id, "batch_version": s.batch_version}
                        for s in row.source_batch_versions
                    ],
                }
            )
        return {
            "items": items[offset: offset + limit],
            "total": len(items),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_canvass_tally(self, election_id: str) -> dict:
        """Derive the read-only canvass tally from current batches and active provisional decisions.

        Shows included and excluded batches, per-style subtotals (batches only; provisional
        ballots carry no style), COUNTED provisional decisions, undecided current referrals that
        block export, and the Pacific deadline checks.

        Args:
            election_id: Must be ELE-2026-11.

        Returns:
            Object with calendar reference, total_ballots_counted, its batch and provisional components, style_subtotals, included/excluded/superseded batches, undecided referral ids and deadline_checks.
        """
        if election_id != ELECTION_ID or self._calendar() is None:
            return _err("INVALID_ELECTION", "election_id must be ELE-2026-11", "election_id")
        calendar = self._calendar()
        derived = self._derive()
        now = self._now()
        now_pacific = _pacific_date(now) if now is not None else None
        challenge_date = _parse_iso_date(calendar.challenge_deadline)
        outer_date = _parse_iso_date(calendar.abstract_outer_limit)

        style_subtotals = []
        ordered_codes = [c for c in STYLE_ORDER if c in self.config.ballot_styles]
        ordered_codes += sorted(set(self.config.ballot_styles) - set(STYLE_ORDER))
        for code in ordered_codes:
            style_subtotals.append(
                {
                    "style_code": code,
                    "style_name": self.config.ballot_styles[code].style_name,
                    "count": derived["style_totals"].get(code, 0),
                }
            )

        return {
            "election_id": calendar.election_id,
            "calendar": {
                "jurisdiction_id": calendar.jurisdiction_id,
                "jurisdiction_name": calendar.jurisdiction_name,
                "election_name": calendar.election_name,
                "election_day": calendar.election_day,
                "time_zone": calendar.time_zone,
                "election_day_deadline_utc": calendar.election_day_deadline_utc,
                "challenge_deadline": calendar.challenge_deadline,
                "certification_target": calendar.certification_target,
                "abstract_outer_limit": calendar.abstract_outer_limit,
            },
            "total_ballots_counted": derived["total"],
            "batch_ballot_count": derived["batch_total"],
            "counted_provisional_count": derived["counted"],
            "style_subtotals": style_subtotals,
            "included_batch_ids": [row.batch_id for row in derived["included"]],
            "excluded_batch_ids": [
                {
                    "batch_id": row.batch_id,
                    "batch_version": row.batch_version,
                    "status": row.status,
                    "reason": "current version is not ACCEPTED; it contributes no ballots",
                }
                for row in derived["excluded"]
            ],
            "superseded_batch_versions": [
                {"batch_id": row.batch_id, "batch_version": row.batch_version}
                for row in derived["superseded"]
            ],
            "undecided_referral_ids": [row.referral_id for row in derived["undecided"]],
            "counted_provisional_decisions": [
                {
                    "referral_id": decision.referral_id,
                    "referral_version": decision.referral_version,
                    "decision": decision.decision,
                    "decided_at": decision.decided_at,
                    "basis": decision.basis,
                }
                for decision, _ in derived["decisions"]
                if decision.decision == "COUNTED"
            ],
            "deadline_checks": {
                "challenge_deadline_passed": bool(
                    now_pacific is not None and challenge_date is not None and now_pacific > challenge_date
                ),
                "abstract_outer_limit_passed": bool(
                    now_pacific is not None and outer_date is not None and now_pacific > outer_date
                ),
            },
        }

    # -- adjudication -------------------------------------------------------
    @tool
    def record_provisional_decision(
        self,
        referral_id: str,
        referral_version: int,
        decision: Literal["COUNTED", "REJECTED"],
        decided_at: str,
        basis: str,
    ) -> dict:
        """Record the board's adjudication of a current OPEN provisional ballot referral version.

        The referral version must be the highest received one, still OPEN, and not yet cited in an
        exported certification. decided_at must be on or after voted_at, not earlier than
        referral_date in Pacific terms, and not after current_time. An ELIGIBILITY_CHALLENGE may be
        COUNTED only on or before 2026-11-17 in America/Los_Angeles; use correct_provisional_decision
        to replace an existing decision.

        Args:
            referral_id: Referral identifier from list_provisional_ballot_referrals or the import response.
            referral_version: Exact current referral version being decided.
            decision: COUNTED or REJECTED.
            decided_at: ISO 8601 UTC decision time, not before voted_at and not after current_time.
            basis: Required evidence citation; for COUNTED it records the valid-registration and proper-cast finding.

        Returns:
            The new decision record with its decision_sequence and is_current true. On refusal an error object with code, message and field.
        """
        if not isinstance(referral_id, str) or not referral_id.strip():
            return _err("INVALID_FIELD", "referral_id must be a non-empty string", "referral_id")
        if not _is_int(referral_version) or referral_version < 1:
            return _err(
                "INVALID_VERSION", "referral_version must be a positive integer", "referral_version"
            )
        row = self.config.provisional_ballot_referrals.get(_ref_key(referral_id, referral_version))
        if row is None:
            return _err(
                "REFERRAL_NOT_FOUND",
                f"Referral {referral_id} version {referral_version} has not been received",
                "referral_id",
            )
        if self._current_referral_versions().get(referral_id) != referral_version:
            return _err(
                "REFERRAL_NOT_CURRENT",
                f"Referral {referral_id} version {referral_version} is not the current version; decide the highest received version",
                "referral_version",
            )
        if row.status != "OPEN":
            return _err(
                "REFERRAL_NOT_OPEN",
                f"Referral {referral_id} version {referral_version} has status {row.status}; only OPEN referrals can be decided",
                "status",
            )
        if self._certification_cites(referral_id, referral_version):
            return _err(
                "ALREADY_CERTIFIED",
                f"Referral {referral_id} version {referral_version} is cited in an exported certification and cannot be decided again",
                "referral_version",
            )
        existing = self._decisions_for(referral_id, referral_version)
        if existing:
            return _err(
                "DECISION_EXISTS",
                f"Referral {referral_id} version {referral_version} already has decision sequence {existing[-1].decision_sequence}; use correct_provisional_decision to supersede it",
                "referral_version",
            )
        problem = self._validate_decision_body(row, decision, decided_at, basis)
        if problem is not None:
            return problem

        sequence = (existing[-1].decision_sequence if existing else 0) + 1
        record = ProvisionalDecision(
            referral_id=referral_id,
            referral_version=referral_version,
            decision_sequence=sequence,
            decision=decision,
            decided_at=decided_at,
            basis=basis,
        )
        self.config.provisional_decisions[
            _dec_key(referral_id, referral_version, sequence)
        ] = record
        return {
            "referral_id": record.referral_id,
            "referral_version": record.referral_version,
            "decision_sequence": record.decision_sequence,
            "decision": record.decision,
            "decided_at": record.decided_at,
            "basis": record.basis,
            "is_current": True,
        }

    @tool
    def correct_provisional_decision(
        self,
        referral_id: str,
        referral_version: int,
        decision: Literal["COUNTED", "REJECTED"],
        decided_at: str,
        basis: str,
    ) -> dict:
        """Replace a mistaken active provisional decision on the same current referral version.

        Allowed only before any exported certification cites that referral version; the prior
        decision sequence is preserved and a new sequence becomes active.

        Args:
            referral_id: Referral identifier from list_provisional_ballot_referrals.
            referral_version: Exact current referral version whose active decision is being corrected.
            decision: Replacement decision: COUNTED or REJECTED.
            decided_at: ISO 8601 UTC replacement decision time, not before voted_at and not after current_time.
            basis: Required replacement evidence citation; for COUNTED it records the valid-registration and proper-cast finding.

        Returns:
            The new decision record plus superseded_decision_sequence. On refusal an error object with code, message and field.
        """
        if not isinstance(referral_id, str) or not referral_id.strip():
            return _err("INVALID_FIELD", "referral_id must be a non-empty string", "referral_id")
        if not _is_int(referral_version) or referral_version < 1:
            return _err(
                "INVALID_VERSION", "referral_version must be a positive integer", "referral_version"
            )
        row = self.config.provisional_ballot_referrals.get(_ref_key(referral_id, referral_version))
        if row is None:
            return _err(
                "REFERRAL_NOT_FOUND",
                f"Referral {referral_id} version {referral_version} has not been received",
                "referral_id",
            )
        if self._current_referral_versions().get(referral_id) != referral_version:
            return _err(
                "REFERRAL_NOT_CURRENT",
                f"Referral {referral_id} version {referral_version} is not the current version; record a decision on the highest received version",
                "referral_version",
            )
        if row.status != "OPEN":
            return _err(
                "REFERRAL_NOT_OPEN",
                f"Referral {referral_id} version {referral_version} has status {row.status}; only OPEN referrals can be decided",
                "status",
            )
        if self._certification_cites(referral_id, referral_version):
            return _err(
                "ALREADY_CERTIFIED",
                f"Referral {referral_id} version {referral_version} is cited in an exported certification and cannot be corrected",
                "referral_version",
            )
        existing = self._decisions_for(referral_id, referral_version)
        if not existing:
            return _err(
                "NO_ACTIVE_DECISION",
                f"Referral {referral_id} version {referral_version} has no decision to correct; use record_provisional_decision",
                "referral_version",
            )
        problem = self._validate_decision_body(row, decision, decided_at, basis)
        if problem is not None:
            return problem

        superseded = existing[-1].decision_sequence
        sequence = superseded + 1
        record = ProvisionalDecision(
            referral_id=referral_id,
            referral_version=referral_version,
            decision_sequence=sequence,
            decision=decision,
            decided_at=decided_at,
            basis=basis,
        )
        self.config.provisional_decisions[
            _dec_key(referral_id, referral_version, sequence)
        ] = record
        return {
            "referral_id": record.referral_id,
            "referral_version": record.referral_version,
            "decision_sequence": record.decision_sequence,
            "decision": record.decision,
            "decided_at": record.decided_at,
            "basis": record.basis,
            "is_current": True,
            "superseded_decision_sequence": superseded,
        }

    # -- outbound handoff ---------------------------------------------------
    @tool
    def export_canvass_certification(
        self,
        certification_id: str,
        election_id: str,
        certified_at: str,
        version_reason: Optional[
            Literal["RECOUNT", "COURT_ORDER", "BATCH_CORRECTION", "REFERRAL_CORRECTION"]
        ] = None,
    ) -> dict:
        """Export the versioned canvass certification wire to Millbrook Election Office.

        Derives the batch list, provisional decisions and total from current evidence. Refuses when
        no current ACCEPTED batch is held, when a current OPEN referral is undecided, when
        certified_at precedes the Election Day Pacific deadline or the latest cited accepted_at or
        decided_at, or when a new version would repeat the current version's derived values.

        Args:
            certification_id: Certification business identifier; use CERT-2026-11 for the named election.
            election_id: Must be ELE-2026-11.
            certified_at: ISO 8601 UTC certification time, not after current_time and not before 2026-11-04T04:00:00Z.
            version_reason: RECOUNT, COURT_ORDER, BATCH_CORRECTION or REFERRAL_CORRECTION; required for versions after 1, omit for version 1.

        Returns:
            The eight certification wire keys: certification_id, certification_version, election_id, certified_at, accepted_ballot_batches, provisional_decisions, total_ballots_counted and status. On refusal an error object with code, message and field.
        """
        if not isinstance(certification_id, str) or not certification_id.strip():
            return _err(
                "INVALID_FIELD", "certification_id must be a non-empty string", "certification_id"
            )
        if election_id != ELECTION_ID or self._calendar() is None:
            return _err("INVALID_ELECTION", "election_id must be ELE-2026-11", "election_id")
        certified_dt = _parse_utc(certified_at)
        if certified_dt is None:
            return _err(
                "INVALID_TIMESTAMP", "certified_at must be an ISO 8601 UTC timestamp", "certified_at"
            )
        now = self._now()
        if now is None or certified_dt > now:
            return _err(
                "FUTURE_CERTIFICATION",
                f"certified_at must not be after current_time {self.config.current_time}",
                "certified_at",
            )
        calendar = self._calendar()
        election_deadline = _parse_utc(calendar.election_day_deadline_utc)
        if election_deadline is None or certified_dt < election_deadline:
            return _err(
                "CERTIFICATION_TOO_EARLY",
                f"certified_at must be on or after {calendar.election_day_deadline_utc} (8 p.m. America/Los_Angeles on election day)",
                "certified_at",
            )

        derived = self._derive()
        if not derived["included"]:
            return _err(
                "NO_ACCEPTED_BATCHES",
                "No current ACCEPTED ballot batch has been received; import an accepted batch before certifying",
                "accepted_ballot_batches",
            )
        if derived["undecided"]:
            referral = derived["undecided"][0]
            return _err(
                "UNDECIDED_REFERRAL",
                f"Current OPEN referral {referral.referral_id} version {referral.referral_version} has no active decision",
                "provisional_decisions",
            )
        for batch in derived["included"]:
            accepted_dt = _parse_utc(batch.accepted_at)
            if accepted_dt is not None and certified_dt < accepted_dt:
                return _err(
                    "CERTIFICATION_TOO_EARLY",
                    f"certified_at must not be earlier than accepted_at {batch.accepted_at} of included batch {batch.batch_id}",
                    "certified_at",
                )
        deadline = self._challenge_deadline()
        for decision, referral in derived["decisions"]:
            decided_dt = _parse_utc(decision.decided_at)
            if decided_dt is not None and certified_dt < decided_dt:
                return _err(
                    "CERTIFICATION_TOO_EARLY",
                    f"certified_at must not be earlier than decided_at {decision.decided_at} of referral {decision.referral_id} version {decision.referral_version}",
                    "certified_at",
                )
            if (
                decision.decision == "COUNTED"
                and referral.reason_code == "ELIGIBILITY_CHALLENGE"
                and deadline is not None
                and decided_dt is not None
                and _pacific_date(decided_dt) > deadline
            ):
                return _err(
                    "CHALLENGE_DEADLINE_VIOLATION",
                    f"Referral {decision.referral_id} version {decision.referral_version} is COUNTED after the {deadline.isoformat()} America/Los_Angeles challenge deadline; correct the decision to REJECTED first",
                    "provisional_decisions",
                )

        existing = self._certifications_for(certification_id)
        next_version = (existing[-1].certification_version if existing else 0) + 1
        previous_version: Optional[int] = None
        if next_version == 1:
            if version_reason is not None:
                return _err(
                    "INVALID_VERSION_REASON",
                    "version_reason must be omitted when creating certification version 1",
                    "version_reason",
                )
        else:
            if version_reason not in VERSION_REASONS:
                return _err(
                    "MISSING_VERSION_REASON",
                    f"version_reason is required for certification versions after 1 and must be one of {', '.join(VERSION_REASONS)}",
                    "version_reason",
                )
            current = existing[-1]
            current_dt = _parse_utc(current.certified_at)
            if current_dt is not None and certified_dt <= current_dt:
                return _err(
                    "CERTIFICATION_TIME_NOT_ADVANCING",
                    f"certified_at must be later than the current version's certified_at {current.certified_at}",
                    "certified_at",
                )
            stored_decisions = [
                {
                    "referral_id": d.referral_id,
                    "referral_version": d.referral_version,
                    "decision": d.decision,
                }
                for d in current.provisional_decisions
            ]
            batch_ids = [row.batch_id for row in derived["included"]]
            new_decisions = [
                {
                    "referral_id": decision.referral_id,
                    "referral_version": decision.referral_version,
                    "decision": decision.decision,
                }
                for decision, _ in derived["decisions"]
            ]
            if (
                current.accepted_ballot_batches == batch_ids
                and stored_decisions == new_decisions
                and current.total_ballots_counted == derived["total"]
            ):
                return _err(
                    "DUPLICATE_CERTIFICATION",
                    f"Certification {certification_id} version {current.certification_version} already carries these batch, decision and total values; a new version requires corrected evidence",
                    "certification_id",
                )
            previous_version = current.certification_version

        batch_ids = [row.batch_id for row in derived["included"]]
        wire_decisions = [
            CertificationDecision(
                referral_id=decision.referral_id,
                referral_version=decision.referral_version,
                decision=decision.decision,
            )
            for decision, _ in derived["decisions"]
        ]
        try:
            record = CanvassCertification(
                certification_id=certification_id,
                certification_version=next_version,
                election_id=election_id,
                certified_at=certified_at,
                accepted_ballot_batches=batch_ids,
                provisional_decisions=wire_decisions,
                total_ballots_counted=derived["total"],
                status="CERTIFIED",
                version_reason=version_reason,
                supersedes_certification_version=previous_version,
                source_batch_versions=[
                    BatchVersionRef(batch_id=row.batch_id, batch_version=row.batch_version)
                    for row in derived["included"]
                ],
            )
        except ValidationError as exc:
            return _err(
                "INVALID_CERTIFICATION",
                f"certification rejected: {exc.errors()[0]['msg']}",
                "record",
            )

        self.config.canvass_certifications[
            _cert_key(certification_id, next_version)
        ] = record
        return {
            "certification_id": record.certification_id,
            "certification_version": record.certification_version,
            "election_id": record.election_id,
            "certified_at": record.certified_at,
            "accepted_ballot_batches": list(record.accepted_ballot_batches),
            "provisional_decisions": [
                {
                    "referral_id": d.referral_id,
                    "referral_version": d.referral_version,
                    "decision": d.decision,
                }
                for d in record.provisional_decisions
            ],
            "total_ballots_counted": record.total_ballots_counted,
            "status": record.status,
        }


TOOL_CLASS = HollisCanvassBoard
