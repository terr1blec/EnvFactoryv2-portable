"""MillbrookElectionOffice: county Clerk/Registrar of Voters desk for ELE-2026-11.

Owns voter registration and ballot-style assignment, the election calendar, envelope
serial assignment, versioned ballot production orders, versioned voter-envelope
rosters, provisional ballot records/referrals, and the receipt of the ballot press's
mailing manifests and the canvass board's certifications.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

ELECTION_ID = "ELE-2026-11"
JURISDICTION_ID = "JUR-MC-01"
STYLE_CODES: List[str] = ["BS-NORTH", "BS-SOUTH", "BS-AT-LARGE"]
REASON_CODES: List[str] = [
    "ADDRESS_CONFIRMATION",
    "ELIGIBILITY_CHALLENGE",
    "MISSING_ID",
    "WRONG_PRECINCT",
]
DECISIONS: List[str] = ["COUNTED", "REJECTED"]
LA_TZ = ZoneInfo("America/Los_Angeles")
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"

StyleCode = Literal["BS-NORTH", "BS-SOUTH", "BS-AT-LARGE"]
RegistrationStatus = Literal["ACTIVE", "INACTIVE"]
OrderStatus = Literal["DRAFT", "ISSUED", "SUPERSEDED", "CANCELED"]
RosterStatus = Literal["ISSUED", "SUPERSEDED"]
ProvisionalStatus = Literal["OPEN", "VOID", "CLOSED"]
ReferralStatus = Literal["OPEN", "SUPERSEDED", "WITHDRAWN", "CLOSED"]
ReasonCode = Literal[
    "ADDRESS_CONFIRMATION",
    "ELIGIBILITY_CHALLENGE",
    "MISSING_ID",
    "WRONG_PRECINCT",
]
Decision = Literal["COUNTED", "REJECTED"]


# ---------------------------------------------------------------------------
# Reference records
# ---------------------------------------------------------------------------


class ElectionCalendar(BaseModel):
    election_id: str = Field(
        default=ELECTION_ID, description="Election business key, always ELE-2026-11."
    )
    jurisdiction_id: str = Field(
        default=JURISDICTION_ID,
        description="Owning jurisdiction, always JUR-MC-01; copied onto every exported production order.",
    )
    election_name: str = Field(
        default="2026 Millbrook Municipal General Election",
        description="Official election name.",
    )
    election_day: str = Field(
        default="2026-11-03",
        pattern=DATE_PATTERN,
        description="America/Los_Angeles election date; no provisional ballot may be voted after it.",
    )
    registration_cutoff: str = Field(
        default="2026-10-13",
        pattern=DATE_PATTERN,
        description="America/Los_Angeles registration snapshot date the roster scope is described against.",
    )
    production_due_date: str = Field(
        default="2026-09-25",
        pattern=DATE_PATTERN,
        description="Press production deadline carried on every order.",
    )
    mail_window_start: str = Field(
        default="2026-10-05",
        pattern=DATE_PATTERN,
        description="First day of the county mail window carried on every order.",
    )
    mail_window_end: str = Field(
        default="2026-10-09",
        pattern=DATE_PATTERN,
        description="Last day of the county mail window carried on every order.",
    )
    cure_deadline: str = Field(
        default="2026-11-10",
        pattern=DATE_PATTERN,
        description="Calendar reference only; this desk never computes or enforces cure timing.",
    )
    certification_target: str = Field(
        default="2026-11-24",
        pattern=DATE_PATTERN,
        description="Target date for receiving the canvass certification.",
    )


class BallotStyleReference(BaseModel):
    style_code: StyleCode = Field(
        default="BS-NORTH", description="BS-NORTH, BS-SOUTH or BS-AT-LARGE."
    )
    display_name: str = Field(default="North District", description="Human readable style name.")
    scope: Literal["district", "county"] = Field(
        default="district", description="district for BS-NORTH/BS-SOUTH, county for BS-AT-LARGE."
    )
    precinct_codes: List[str] = Field(
        default_factory=lambda: ["NOR-01", "NOR-02", "NOR-03"],
        description="Precincts mapped to this style; drives ballot-style derivation.",
    )
    active_elector_count: int = Field(
        default=4120, ge=0, description="Active electors on the registration cutoff snapshot."
    )
    serial_range_start: str = Field(
        default="MC-0000001", description="First return-envelope serial of this style's block."
    )
    serial_range_end: str = Field(
        default="MC-0004120", description="Last return-envelope serial of this style's block."
    )


class VoterRegistration(BaseModel):
    voter_id: str = Field(
        default="", description="County voter key, e.g. V-MC-0001842; unique and immutable once created."
    )
    full_name: str = Field(default="", description="Elector name; local field, never wired.")
    residence_address: str = Field(
        default="", description="Elector residence address; local field, never wired."
    )
    precinct_id: str = Field(
        default="", description="Precinct of registration; changing it re-derives style_code."
    )
    style_code: StyleCode = Field(
        default="BS-NORTH", description="Ballot style derived from precinct_id at write time."
    )
    registration_status: RegistrationStatus = Field(
        default="ACTIVE", description="ACTIVE or INACTIVE; only ACTIVE electors can be rostered."
    )
    signature_reference: str = Field(
        default="",
        description="Opaque signature hash; the only signature artefact that leaves the office.",
    )


class EnvelopeSerialLedger(BaseModel):
    envelope_id: str = Field(
        default="", description="Serial in MC- plus seven digits, drawn from the style block; never reused."
    )
    election_id: str = Field(default=ELECTION_ID, description="Election the serial belongs to.")
    voter_id: str = Field(default="", description="Elector the serial was assigned to.")
    style_code: StyleCode = Field(
        default="BS-NORTH", description="Style block the serial came from."
    )
    roster_id: str = Field(default="", description="Roster that first carried the serial.")
    roster_version: int = Field(
        default=1, ge=1, description="Roster version that first carried the serial."
    )
    assigned_at: str = Field(default="", description="ISO 8601 UTC timestamp of allocation.")
    superseded_by: Optional[str] = Field(
        default=None,
        description="Replacement envelope_id when the elector's style changed; absent while current.",
    )


class BallotStyleQuantity(BaseModel):
    style_code: StyleCode = Field(
        default="BS-NORTH", description="Ballot style code ordered: BS-NORTH, BS-SOUTH or BS-AT-LARGE."
    )
    quantity: int = Field(
        default=1, ge=1, description="Ballots ordered for this style; positive integer."
    )


class BallotProductionOrder(BaseModel):
    order_id: str = Field(
        default="", description="Order identity, e.g. BPO-2026-0001; a replacement after mailing uses a new order_id."
    )
    order_version: int = Field(
        default=1, ge=1, description="Version from 1; the highest version is current and lower versions become SUPERSEDED."
    )
    election_id: str = Field(default=ELECTION_ID, description="ELE-2026-11, derived from the calendar.")
    jurisdiction_id: str = Field(
        default=JURISDICTION_ID, description="JUR-MC-01, derived from the calendar."
    )
    ballot_styles: List[BallotStyleQuantity] = Field(
        default_factory=list, description="Per-style quantities; no duplicate style_code."
    )
    total_ballots: int = Field(
        default=0, ge=0, description="Derived as the sum of ballot_styles[].quantity."
    )
    mail_window_start: str = Field(
        default="2026-10-05", pattern=DATE_PATTERN, description="YYYY-MM-DD mail window start."
    )
    mail_window_end: str = Field(
        default="2026-10-09", pattern=DATE_PATTERN, description="YYYY-MM-DD mail window end."
    )
    production_due_date: str = Field(
        default="2026-09-25", pattern=DATE_PATTERN, description="YYYY-MM-DD press deadline."
    )
    status: OrderStatus = Field(
        default="DRAFT", description="DRAFT, ISSUED, SUPERSEDED or CANCELED."
    )
    issued_at: Optional[str] = Field(
        default=None, description="Local ISO 8601 UTC timestamp set when the version was exported."
    )
    mailed: bool = Field(
        default=False,
        description="Set true when a MAILED mailing manifest citing this order version is imported.",
    )


class RosterEntry(BaseModel):
    voter_id: str = Field(default="", description="Elector issued a ballot.")
    envelope_id: str = Field(default="", description="Return-envelope serial assigned to the elector.")
    style_code: StyleCode = Field(default="BS-NORTH", description="Ballot style of the entry.")
    signature_reference: str = Field(
        default="", description="Opaque signature hash released on the roster wire."
    )


class VoterEnvelopeRoster(BaseModel):
    roster_id: str = Field(default="", description="Roster identity, e.g. VER-2026-0001; one roster_id per style.")
    roster_version: int = Field(
        default=1, ge=1, description="Version from 1; the processing centre uses the highest received version."
    )
    election_id: str = Field(default=ELECTION_ID, description="ELE-2026-11.")
    issued_at: str = Field(default="", description="ISO 8601 UTC issuance timestamp supplied by the clerk.")
    entries: List[RosterEntry] = Field(
        default_factory=list, description="Elector, serial, style and opaque signature hash rows."
    )
    entry_count: int = Field(
        default=0, ge=0, description="Derived as the number of entries; never caller-supplied."
    )
    status: RosterStatus = Field(
        default="ISSUED", description="ISSUED on export, SUPERSEDED once a higher version of the same roster_id exists."
    )


class ProvisionalBallot(BaseModel):
    provisional_ballot_id: str = Field(
        default="", description="Business key, e.g. PB-2026-0002; unique and never reissued."
    )
    election_id: str = Field(default=ELECTION_ID, description="ELE-2026-11.")
    voter_id: str = Field(default="", description="Claimed voter key; need not match a registration record.")
    reason_code: ReasonCode = Field(
        default="ADDRESS_CONFIRMATION",
        description="ADDRESS_CONFIRMATION, ELIGIBILITY_CHALLENGE, MISSING_ID or WRONG_PRECINCT.",
    )
    style_code: StyleCode = Field(
        default="BS-NORTH", description="Ballot style the provisional ballot was issued in."
    )
    voted_at: str = Field(default="", description="ISO 8601 UTC voting timestamp.")
    voted_location: str = Field(default="", description="Voting location within Millbrook County.")
    status: ProvisionalStatus = Field(
        default="OPEN", description="OPEN, VOID or CLOSED (CLOSED only through an imported certification)."
    )


class ProvisionalBallotReferral(BaseModel):
    referral_id: str = Field(default="", description="Business key, e.g. PBR-2026-0002.")
    referral_version: int = Field(
        default=1, ge=1, description="Version from 1; the board uses the highest version."
    )
    election_id: str = Field(default=ELECTION_ID, description="ELE-2026-11.")
    provisional_ballot_id: str = Field(default="", description="The provisional ballot referred.")
    voter_id: str = Field(default="", description="Claimed voter key, copied from the provisional ballot.")
    reason_code: ReasonCode = Field(
        default="ADDRESS_CONFIRMATION", description="Copied from the provisional ballot record."
    )
    voted_at: str = Field(default="", description="Copied from the provisional ballot record.")
    referral_date: str = Field(
        default="", pattern=DATE_PATTERN, description="America/Los_Angeles referral date YYYY-MM-DD."
    )
    status: ReferralStatus = Field(
        default="OPEN", description="OPEN, SUPERSEDED, WITHDRAWN or CLOSED."
    )
    decision: Optional[Decision] = Field(
        default=None, description="COUNTED or REJECTED; absent until an imported certification names this referral."
    )


class MailingManifest(BaseModel):
    manifest_id: str = Field(default="", description="Press manifest identity, e.g. MM-2026-0001.")
    manifest_version: int = Field(
        default=1, ge=1, description="Version from 1; a correction increments it."
    )
    order_id: str = Field(default="", description="Order the manifest mails.")
    order_version: int = Field(default=1, ge=1, description="Order version mailed; must be the current ISSUED version.")
    job_id: str = Field(default="", description="Press job identifier, held verbatim.")
    mailed_at: str = Field(default="", description="ISO 8601 UTC mail timestamp from the press.")
    envelope_serial_start: str = Field(default="", description="First serial in the mailed range.")
    envelope_serial_end: str = Field(default="", description="Last serial in the mailed range.")
    ballots_mailed: int = Field(default=0, ge=0, description="Integer ballots mailed by the press.")
    spoiled_ballots: int = Field(default=0, ge=0, description="Integer spoiled ballots reported by the press.")
    status: Literal["MAILED"] = Field(default="MAILED", description="MAILED; the only accepted value.")


class ProvisionalDecision(BaseModel):
    referral_id: str = Field(default="", description="Referral the board decided.")
    referral_version: int = Field(default=1, ge=1, description="Exact referral version decided.")
    decision: Decision = Field(default="COUNTED", description="COUNTED or REJECTED.")


class CanvassCertification(BaseModel):
    certification_id: str = Field(default="", description="Certification identity, e.g. CERT-2026-11.")
    certification_version: int = Field(
        default=1, ge=1, description="Version from 1; the highest version is current."
    )
    election_id: str = Field(default=ELECTION_ID, description="Must be ELE-2026-11.")
    certified_at: str = Field(default="", description="ISO 8601 UTC certification timestamp.")
    accepted_ballot_batches: List[str] = Field(
        default_factory=list,
        description="Batch id strings from Riverton; stored verbatim and never validated locally.",
    )
    provisional_decisions: List[ProvisionalDecision] = Field(
        default_factory=list, description="Decisions bound to an exact referral_id and referral_version."
    )
    total_ballots_counted: int = Field(
        default=0, ge=0, description="Board-owned counted total; stored verbatim."
    )
    status: Literal["CERTIFIED"] = Field(default="CERTIFIED", description="CERTIFIED; the only accepted value.")


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------


def _opening_elections() -> Dict[str, ElectionCalendar]:
    return {ELECTION_ID: ElectionCalendar()}


def _opening_ballot_styles() -> Dict[str, BallotStyleReference]:
    rows = [
        BallotStyleReference(
            style_code="BS-NORTH",
            display_name="North District",
            scope="district",
            precinct_codes=["NOR-01", "NOR-02", "NOR-03"],
            active_elector_count=4120,
            serial_range_start="MC-0000001",
            serial_range_end="MC-0004120",
        ),
        BallotStyleReference(
            style_code="BS-SOUTH",
            display_name="South District",
            scope="district",
            precinct_codes=["SOU-01", "SOU-02", "SOU-03"],
            active_elector_count=3220,
            serial_range_start="MC-0004121",
            serial_range_end="MC-0007340",
        ),
        BallotStyleReference(
            style_code="BS-AT-LARGE",
            display_name="At-Large",
            scope="county",
            precinct_codes=["ATL-01", "ATL-02"],
            active_elector_count=1000,
            serial_range_start="MC-0007341",
            serial_range_end="MC-0008340",
        ),
    ]
    return {row.style_code: row for row in rows}


def _opening_voter_registrations() -> Dict[str, VoterRegistration]:
    rows = [
        VoterRegistration(
            voter_id="V-MC-0000117",
            full_name="Priya Raman",
            residence_address="410 Southgate Rd, Millbrook, OR",
            precinct_id="SOU-02",
            style_code="BS-SOUTH",
            registration_status="ACTIVE",
            signature_reference="SIG-HASH-4c17b0",
        ),
        VoterRegistration(
            voter_id="V-MC-0000332",
            full_name="Ines Duarte",
            residence_address="27 Juniper Way, Millbrook, OR",
            precinct_id="NOR-03",
            style_code="BS-NORTH",
            registration_status="ACTIVE",
            signature_reference="SIG-HASH-9ad312",
        ),
        VoterRegistration(
            voter_id="V-MC-0000455",
            full_name="Gareth Lindqvist",
            residence_address="930 Mill Creek Dr, Millbrook, OR",
            precinct_id="SOU-01",
            style_code="BS-SOUTH",
            registration_status="ACTIVE",
            signature_reference="SIG-HASH-10be44",
        ),
        VoterRegistration(
            voter_id="V-MC-0000508",
            full_name="Hollis Trent",
            residence_address="5 Beacon Ct, Millbrook, OR",
            precinct_id="NOR-02",
            style_code="BS-NORTH",
            registration_status="INACTIVE",
            signature_reference="SIG-HASH-66c0a1",
        ),
        VoterRegistration(
            voter_id="V-MC-0001842",
            full_name="Dana Whitfield",
            residence_address="1420 Alder St, Millbrook, OR",
            precinct_id="NOR-01",
            style_code="BS-NORTH",
            registration_status="ACTIVE",
            signature_reference="SIG-HASH-7f3a9c",
        ),
        VoterRegistration(
            voter_id="V-MC-0009911",
            full_name="Owen Marchetti",
            residence_address="88 Third Ave, Millbrook, OR",
            precinct_id="ATL-01",
            style_code="BS-AT-LARGE",
            registration_status="ACTIVE",
            signature_reference="SIG-HASH-2b81de",
        ),
    ]
    return {row.voter_id: row for row in rows}


def _opening_production_orders() -> Dict[str, BallotProductionOrder]:
    order = BallotProductionOrder(
        order_id="BPO-2026-0001",
        order_version=1,
        election_id=ELECTION_ID,
        jurisdiction_id=JURISDICTION_ID,
        ballot_styles=[
            BallotStyleQuantity(style_code="BS-NORTH", quantity=4120),
            BallotStyleQuantity(style_code="BS-SOUTH", quantity=3220),
            BallotStyleQuantity(style_code="BS-AT-LARGE", quantity=1000),
        ],
        total_ballots=8340,
        mail_window_start="2026-10-05",
        mail_window_end="2026-10-09",
        production_due_date="2026-09-25",
        status="DRAFT",
        issued_at=None,
        mailed=False,
    )
    return {f"{order.order_id}#{order.order_version}": order}


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------


class MillbrookElectionOfficeState(BaseModel):
    current_time: str = Field(
        default="2026-09-14T16:00:00+00:00",
        description="Environment clock, ISO 8601 UTC; the only 'now' this desk reads.",
    )
    elections: Dict[str, ElectionCalendar] = Field(
        default_factory=_opening_elections, description="Election calendar reference rows keyed by election_id."
    )
    ballot_styles: Dict[str, BallotStyleReference] = Field(
        default_factory=_opening_ballot_styles, description="Ballot style reference rows keyed by style_code."
    )
    voter_registrations: Dict[str, VoterRegistration] = Field(
        default_factory=_opening_voter_registrations, description="County voter file keyed by voter_id."
    )
    envelope_serials: Dict[str, EnvelopeSerialLedger] = Field(
        default_factory=dict, description="Envelope serial ledger rows keyed by envelope_id."
    )
    production_orders: Dict[str, BallotProductionOrder] = Field(
        default_factory=_opening_production_orders,
        description="Ballot production order versions keyed as '<order_id>#<order_version>'.",
    )
    voter_envelope_rosters: Dict[str, VoterEnvelopeRoster] = Field(
        default_factory=dict,
        description="Voter-envelope roster versions keyed as '<roster_id>#<roster_version>'.",
    )
    provisional_ballots: Dict[str, ProvisionalBallot] = Field(
        default_factory=dict, description="Provisional ballot records keyed by provisional_ballot_id."
    )
    provisional_referrals: Dict[str, ProvisionalBallotReferral] = Field(
        default_factory=dict,
        description="Provisional referral versions keyed as '<referral_id>#<referral_version>'.",
    )
    mailing_manifests: Dict[str, MailingManifest] = Field(
        default_factory=dict,
        description="Received press mailing manifest versions keyed as '<manifest_id>#<manifest_version>'.",
    )
    canvass_certifications: Dict[str, CanvassCertification] = Field(
        default_factory=dict,
        description="Received canvass certification versions keyed as '<certification_id>#<certification_version>'.",
    )


DATABASE_SCHEMA = [
    ElectionCalendar,
    BallotStyleReference,
    VoterRegistration,
    EnvelopeSerialLedger,
    BallotStyleQuantity,
    BallotProductionOrder,
    RosterEntry,
    VoterEnvelopeRoster,
    ProvisionalBallot,
    ProvisionalBallotReferral,
    MailingManifest,
    ProvisionalDecision,
    CanvassCertification,
    MillbrookElectionOfficeState,
]


# ---------------------------------------------------------------------------
# Authoring policy and domain invariants for Seed / Advance
# ---------------------------------------------------------------------------


AUTHORING_POLICY = {
    "seed": [
        "/elections",
        "/ballot_styles",
        "/voter_registrations",
        "/envelope_serials",
    ],
    "advance": [
        "/mailing_manifests",
        "/canvass_certifications",
    ],
    "protected": [
        "/elections/*/election_id",
        "/ballot_styles/*/style_code",
        "/voter_registrations/*/voter_id",
        "/envelope_serials/*/envelope_id",
    ],
    "collections": {
        "/voter_registrations": {"key": "voter_id"},
        "/envelope_serials": {"key": "envelope_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the links and derived copies Seed/Advance could break. Never mutates inputs."""
    styles = after.get("ballot_styles") or {}
    precinct_map: Dict[str, str] = {}
    for code in sorted(styles):
        style = styles[code] or {}
        for precinct in style.get("precinct_codes") or []:
            precinct_map[precinct] = style.get("style_code")

    registrations = after.get("voter_registrations") or {}
    for voter_id in sorted(registrations):
        registration = registrations[voter_id] or {}
        precinct = registration.get("precinct_id")
        expected = precinct_map.get(precinct)
        if expected is None:
            raise ValueError(
                f"voter_registrations[{voter_id}].precinct_id {precinct!r} is not a reference precinct; "
                f"use one of {sorted(precinct_map)}"
            )
        if registration.get("style_code") != expected:
            raise ValueError(
                f"voter_registrations[{voter_id}].style_code {registration.get('style_code')!r} does not "
                f"match precinct {precinct!r}; store {expected!r}"
            )

    serials = after.get("envelope_serials") or {}
    live: Dict[str, str] = {}
    for envelope_id in sorted(serials):
        row = serials[envelope_id] or {}
        voter_id = row.get("voter_id")
        if voter_id not in registrations:
            raise ValueError(
                f"envelope_serials[{envelope_id}].voter_id {voter_id!r} has no voter registration; "
                f"add the registration first"
            )
        if row.get("style_code") not in styles:
            raise ValueError(
                f"envelope_serials[{envelope_id}].style_code {row.get('style_code')!r} is not a reference "
                f"ballot style; use one of {sorted(styles)}"
            )
        superseded_by = row.get("superseded_by")
        if superseded_by is None:
            if voter_id in live:
                raise ValueError(
                    f"voter_registrations[{voter_id}] holds two live envelope serials "
                    f"{live[voter_id]!r} and {envelope_id!r}; set superseded_by on the replaced serial"
                )
            live[voter_id] = envelope_id
        elif superseded_by not in serials:
            raise ValueError(
                f"envelope_serials[{envelope_id}].superseded_by {superseded_by!r} is not a held serial"
            )

    for key in sorted(after.get("production_orders") or {}):
        order = after["production_orders"][key] or {}
        expected_total = sum(int(item.get("quantity") or 0) for item in order.get("ballot_styles") or [])
        if order.get("total_ballots") != expected_total:
            raise ValueError(
                f"production_orders[{key}].total_ballots {order.get('total_ballots')!r} must equal the sum of "
                f"ballot_styles quantities ({expected_total})"
            )

    for key in sorted(after.get("voter_envelope_rosters") or {}):
        roster = after["voter_envelope_rosters"][key] or {}
        entries = roster.get("entries") or []
        if roster.get("entry_count") != len(entries):
            raise ValueError(
                f"voter_envelope_rosters[{key}].entry_count {roster.get('entry_count')!r} must equal the "
                f"number of entries ({len(entries)})"
            )
        for entry in entries:
            envelope_id = entry.get("envelope_id")
            if envelope_id not in serials:
                raise ValueError(
                    f"voter_envelope_rosters[{key}] entry {entry.get('voter_id')!r} cites envelope_id "
                    f"{envelope_id!r}, which is not in the serial ledger"
                )

    ballots = after.get("provisional_ballots") or {}
    for key in sorted(after.get("provisional_referrals") or {}):
        referral = after["provisional_referrals"][key] or {}
        ballot_id = referral.get("provisional_ballot_id")
        if ballot_id not in ballots:
            raise ValueError(
                f"provisional_referrals[{key}].provisional_ballot_id {ballot_id!r} has no provisional "
                f"ballot record; record the ballot first"
            )
        status = referral.get("status")
        decision = referral.get("decision")
        if status == "CLOSED" and decision not in DECISIONS:
            raise ValueError(
                f"provisional_referrals[{key}] is CLOSED but carries decision {decision!r}; "
                f"use one of {DECISIONS}"
            )
        if decision is not None and status != "CLOSED":
            raise ValueError(
                f"provisional_referrals[{key}] carries decision {decision!r} but status {status!r}; "
                f"a decided referral must be CLOSED"
            )

    identity = {
        "voter_registrations": ("voter_id",),
        "envelope_serials": ("envelope_id",),
        "production_orders": ("order_id", "order_version"),
        "voter_envelope_rosters": ("roster_id", "roster_version"),
        "provisional_ballots": ("provisional_ballot_id",),
        "provisional_referrals": ("referral_id", "referral_version"),
        "mailing_manifests": ("manifest_id", "manifest_version"),
        "canvass_certifications": ("certification_id", "certification_version"),
    }
    for collection, fields in identity.items():
        old_rows = before.get(collection) or {}
        new_rows = after.get(collection) or {}
        for key in sorted(new_rows):
            old_row = old_rows.get(key)
            if old_row is None:
                continue
            for field in fields:
                if (old_row or {}).get(field) != (new_rows[key] or {}).get(field):
                    raise ValueError(
                        f"{collection}[{key}].{field} is committed identity and cannot be rewritten"
                    )

    for collection in ("mailing_manifests", "canvass_certifications"):
        old_rows = before.get(collection) or {}
        for key in sorted(after.get(collection) or {}):
            old_row = old_rows.get(key)
            if old_row is not None and old_row != after[collection][key]:
                raise ValueError(
                    f"{collection}[{key}] is a received wire record and must be held verbatim"
                )


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


class _ToolError(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def to_dict(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _need_text(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a non-empty string", field)
    return value


def _need_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _ToolError("VALIDATION_ERROR", f"{field} must be at least {minimum}", field)
    return value


def _need_str_list(value, field: str) -> List[str]:
    if not isinstance(value, list):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be an array of strings", field)
    out: List[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise _ToolError(
                "VALIDATION_ERROR", f"{field}[{index}] must be a non-empty string", f"{field}[{index}]"
            )
        out.append(item)
    return out


def _need_dict_list(value, field: str) -> List[dict]:
    if not isinstance(value, list):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be an array of objects", field)
    out: List[dict] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise _ToolError("VALIDATION_ERROR", f"{field}[{index}] must be an object", f"{field}[{index}]")
        out.append(dict(item))
    return out


def _parse_timestamp(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _ToolError(
            "VALIDATION_ERROR", f"{field} must be an ISO 8601 UTC timestamp, e.g. 2026-10-05T18:30:00Z", field
        )
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text[-1:] in ("Z", "z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        raise _ToolError(
            "VALIDATION_ERROR", f"{field} must be an ISO 8601 UTC timestamp, e.g. 2026-10-05T18:30:00Z", field
        )
    if parsed.tzinfo is None:
        raise _ToolError(
            "VALIDATION_ERROR", f"{field} must carry a UTC offset (for example a trailing Z)", field
        )
    return parsed.astimezone(timezone.utc)


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str) or len(value.strip()) != 10:
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a calendar date in YYYY-MM-DD form", field)
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a calendar date in YYYY-MM-DD form", field)


def _format_ts(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _la_date(moment: datetime) -> date:
    return moment.astimezone(LA_TZ).date()


def _order_key(order_id: str, version: int) -> str:
    return f"{order_id}#{version}"


def _roster_key(roster_id: str, version: int) -> str:
    return f"{roster_id}#{version}"


def _referral_key(referral_id: str, version: int) -> str:
    return f"{referral_id}#{version}"


def _manifest_key(manifest_id: str, version: int) -> str:
    return f"{manifest_id}#{version}"


def _certification_key(certification_id: str, version: int) -> str:
    return f"{certification_id}#{version}"


def _style_order(state: MillbrookElectionOfficeState) -> List[str]:
    known = [code for code in STYLE_CODES if code in state.ballot_styles]
    extra = sorted(code for code in state.ballot_styles if code not in STYLE_CODES)
    return known + extra


def _style_for_precinct(state: MillbrookElectionOfficeState, precinct_id: str) -> str:
    for code in _style_order(state):
        style = state.ballot_styles[code]
        if precinct_id in style.precinct_codes:
            return style.style_code
    known = sorted({p for code in _style_order(state) for p in state.ballot_styles[code].precinct_codes})
    raise _ToolError(
        "VALIDATION_ERROR",
        f"precinct_id {precinct_id!r} is not a reference precinct; use one of {known}",
        "precinct_id",
    )


def _check_style(state: MillbrookElectionOfficeState, value, field: str) -> str:
    code = _need_text(value, field)
    if code not in state.ballot_styles:
        raise _ToolError(
            "VALIDATION_ERROR",
            f"{field} {code!r} is not a ballot style of this election; use one of {_style_order(state)}",
            field,
        )
    return code


def _check_registration_status(value) -> str:
    status = _need_text(value, "registration_status")
    if status not in ("ACTIVE", "INACTIVE"):
        raise _ToolError(
            "VALIDATION_ERROR", "registration_status must be ACTIVE or INACTIVE", "registration_status"
        )
    return status


def _serial_number(value: str, field: str) -> int:
    try:
        return int(str(value).split("-")[-1])
    except (TypeError, ValueError):
        raise _ToolError("VALIDATION_ERROR", f"{field} {value!r} is not a numeric envelope serial", field)


def _voter_view(registration: VoterRegistration) -> dict:
    return {
        "voter_id": registration.voter_id,
        "full_name": registration.full_name,
        "residence_address": registration.residence_address,
        "precinct_id": registration.precinct_id,
        "style_code": registration.style_code,
        "registration_status": registration.registration_status,
        "signature_reference": registration.signature_reference,
    }


def _order_view(order: BallotProductionOrder, include_local: bool = False) -> dict:
    data = {
        "order_id": order.order_id,
        "order_version": order.order_version,
        "election_id": order.election_id,
        "jurisdiction_id": order.jurisdiction_id,
        "ballot_styles": [
            {"style_code": item.style_code, "quantity": item.quantity} for item in order.ballot_styles
        ],
        "total_ballots": order.total_ballots,
        "mail_window_start": order.mail_window_start,
        "mail_window_end": order.mail_window_end,
        "production_due_date": order.production_due_date,
        "status": order.status,
    }
    if include_local:
        if order.issued_at is not None:
            data["issued_at"] = order.issued_at
        data["mailed"] = order.mailed
    return data


def _roster_view(roster: VoterEnvelopeRoster) -> dict:
    return {
        "roster_id": roster.roster_id,
        "roster_version": roster.roster_version,
        "election_id": roster.election_id,
        "issued_at": roster.issued_at,
        "entries": [
            {
                "voter_id": entry.voter_id,
                "envelope_id": entry.envelope_id,
                "style_code": entry.style_code,
                "signature_reference": entry.signature_reference,
            }
            for entry in roster.entries
        ],
        "entry_count": roster.entry_count,
        "status": roster.status,
    }


def _provisional_view(ballot: ProvisionalBallot) -> dict:
    return {
        "provisional_ballot_id": ballot.provisional_ballot_id,
        "election_id": ballot.election_id,
        "voter_id": ballot.voter_id,
        "reason_code": ballot.reason_code,
        "style_code": ballot.style_code,
        "voted_at": ballot.voted_at,
        "voted_location": ballot.voted_location,
        "status": ballot.status,
    }


def _referral_view(referral: ProvisionalBallotReferral) -> dict:
    data = {
        "referral_id": referral.referral_id,
        "referral_version": referral.referral_version,
        "election_id": referral.election_id,
        "provisional_ballot_id": referral.provisional_ballot_id,
        "voter_id": referral.voter_id,
        "reason_code": referral.reason_code,
        "voted_at": referral.voted_at,
        "referral_date": referral.referral_date,
        "status": referral.status,
    }
    if referral.decision is not None:
        data["decision"] = referral.decision
    return data


def _manifest_view(manifest: MailingManifest) -> dict:
    return {
        "manifest_id": manifest.manifest_id,
        "manifest_version": manifest.manifest_version,
        "order_id": manifest.order_id,
        "order_version": manifest.order_version,
        "job_id": manifest.job_id,
        "mailed_at": manifest.mailed_at,
        "envelope_serial_start": manifest.envelope_serial_start,
        "envelope_serial_end": manifest.envelope_serial_end,
        "ballots_mailed": manifest.ballots_mailed,
        "spoiled_ballots": manifest.spoiled_ballots,
        "status": manifest.status,
    }


def _certification_view(certification: CanvassCertification) -> dict:
    return {
        "certification_id": certification.certification_id,
        "certification_version": certification.certification_version,
        "election_id": certification.election_id,
        "certified_at": certification.certified_at,
        "accepted_ballot_batches": list(certification.accepted_ballot_batches),
        "provisional_decisions": [
            {
                "referral_id": item.referral_id,
                "referral_version": item.referral_version,
                "decision": item.decision,
            }
            for item in certification.provisional_decisions
        ],
        "total_ballots_counted": certification.total_ballots_counted,
        "status": certification.status,
    }


def _orders_of(state: MillbrookElectionOfficeState, order_id: str) -> List[BallotProductionOrder]:
    return [row for row in state.production_orders.values() if row.order_id == order_id]


def _current_order(state: MillbrookElectionOfficeState, order_id: str) -> BallotProductionOrder:
    rows = _orders_of(state, order_id)
    if not rows:
        raise _ToolError("NOT_FOUND", f"order_id {order_id!r} is not held", "order_id")
    return max(rows, key=lambda row: row.order_version)


def _order_mailed(state: MillbrookElectionOfficeState, order: BallotProductionOrder) -> bool:
    if order.mailed:
        return True
    for key in sorted(state.mailing_manifests):
        manifest = state.mailing_manifests[key]
        if manifest.order_id == order.order_id and manifest.order_version == order.order_version:
            return True
    return False


def _build_style_quantities(state: MillbrookElectionOfficeState, raw) -> List[BallotStyleQuantity]:
    items = _need_dict_list(raw, "ballot_styles")
    if not items:
        raise _ToolError("VALIDATION_ERROR", "ballot_styles must contain at least one style", "ballot_styles")
    seen: List[str] = []
    out: List[BallotStyleQuantity] = []
    for index, item in enumerate(items):
        field = f"ballot_styles[{index}]"
        code = item.get("style_code")
        if not isinstance(code, str) or not code.strip():
            raise _ToolError(
                "VALIDATION_ERROR", f"{field}.style_code must be a string", f"{field}.style_code"
            )
        if code not in state.ballot_styles:
            raise _ToolError(
                "VALIDATION_ERROR",
                f"{field}.style_code {code!r} is not a ballot style of this election",
                f"{field}.style_code",
            )
        if code in seen:
            raise _ToolError(
                "VALIDATION_ERROR", f"{field}.style_code {code!r} appears more than once", f"{field}.style_code"
            )
        seen.append(code)
        quantity = item.get("quantity")
        if isinstance(quantity, bool) or not isinstance(quantity, int):
            raise _ToolError(
                "VALIDATION_ERROR", f"{field}.quantity must be an integer", f"{field}.quantity"
            )
        if quantity < 1:
            raise _ToolError(
                "VALIDATION_ERROR", f"{field}.quantity must be a positive integer", f"{field}.quantity"
            )
        out.append(BallotStyleQuantity(style_code=code, quantity=quantity))
    return out


def _validate_order_timeline(start: str, end: str, due: str) -> None:
    start_date = _parse_date(start, "mail_window_start")
    end_date = _parse_date(end, "mail_window_end")
    due_date = _parse_date(due, "production_due_date")
    if start_date > end_date:
        raise _ToolError(
            "VALIDATION_ERROR", "mail_window_start must not be after mail_window_end", "mail_window_start"
        )
    if due_date > start_date:
        raise _ToolError(
            "VALIDATION_ERROR", "production_due_date must not be after mail_window_start", "production_due_date"
        )


def _build_provisional_decisions(state: MillbrookElectionOfficeState, raw) -> List[ProvisionalDecision]:
    items = _need_dict_list(raw, "provisional_decisions")
    seen: List[str] = []
    out: List[ProvisionalDecision] = []
    for index, item in enumerate(items):
        field = f"provisional_decisions[{index}]"
        referral_id = item.get("referral_id")
        if not isinstance(referral_id, str) or not referral_id.strip():
            raise _ToolError(
                "VALIDATION_ERROR", f"{field}.referral_id must be a string", f"{field}.referral_id"
            )
        version = item.get("referral_version")
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise _ToolError(
                "VALIDATION_ERROR", f"{field}.referral_version must be an integer from 1", f"{field}.referral_version"
            )
        decision = item.get("decision")
        if not isinstance(decision, str) or decision not in DECISIONS:
            raise _ToolError(
                "VALIDATION_ERROR", f"{field}.decision must be COUNTED or REJECTED", f"{field}.decision"
            )
        key = _referral_key(referral_id, version)
        if key not in state.provisional_referrals:
            raise _ToolError(
                "VALIDATION_ERROR",
                f"{field} cites referral_id {referral_id!r} version {version}, which this office has not issued",
                f"{field}.referral_id",
            )
        if key in seen:
            raise _ToolError(
                "VALIDATION_ERROR",
                f"{field} repeats referral_id {referral_id!r} version {version}",
                f"{field}.referral_id",
            )
        seen.append(key)
        out.append(
            ProvisionalDecision(referral_id=referral_id, referral_version=version, decision=decision)
        )
    return out


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class MillbrookElectionOffice:
    def __init__(self, config: dict):
        self.config = MillbrookElectionOfficeState(**config)

    # -- internals ---------------------------------------------------------

    def _now(self) -> datetime:
        return _parse_timestamp(self.config.current_time, "current_time")

    def _run(self, fn, *args, **kwargs) -> dict:
        try:
            return fn(*args, **kwargs)
        except _ToolError as exc:
            return exc.to_dict()
        except ValueError as exc:
            return _error("VALIDATION_ERROR", str(exc) or "invalid value")
        except Exception as exc:  # pragma: no cover - defensive refusal, state unchanged
            return _error("VALIDATION_ERROR", str(exc) or exc.__class__.__name__)

    def _install(self, candidate: MillbrookElectionOfficeState) -> MillbrookElectionOfficeState:
        fresh = MillbrookElectionOfficeState(**candidate.model_dump())
        self.config = fresh
        return fresh

    def _effective_order(self, state: MillbrookElectionOfficeState) -> Optional[BallotProductionOrder]:
        best = None
        floor = datetime.min.replace(tzinfo=timezone.utc)
        for order in state.production_orders.values():
            if order.status != "ISSUED":
                continue
            try:
                issued = _parse_timestamp(order.issued_at or "", "issued_at")
            except _ToolError:
                issued = floor
            rank = (issued, order.order_id, order.order_version)
            if best is None or rank > best[0]:
                best = (rank, order)
        return best[1] if best is not None else None

    def _live_serial(
        self, state: MillbrookElectionOfficeState, voter_id: str
    ) -> Optional[EnvelopeSerialLedger]:
        for envelope_id in sorted(state.envelope_serials):
            row = state.envelope_serials[envelope_id]
            if row.voter_id == voter_id and row.election_id == ELECTION_ID and row.superseded_by is None:
                return row
        return None

    def _allocate_serial(self, state: MillbrookElectionOfficeState, style_code: str) -> str:
        style = state.ballot_styles[style_code]
        start = _serial_number(style.serial_range_start, "serial_range_start")
        end = _serial_number(style.serial_range_end, "serial_range_end")
        taken = set(state.envelope_serials)
        for roster in state.voter_envelope_rosters.values():
            for entry in roster.entries:
                taken.add(entry.envelope_id)
        for number in range(start, end + 1):
            candidate_id = f"MC-{number:07d}"
            if candidate_id not in taken:
                return candidate_id
        raise _ToolError(
            "VALIDATION_ERROR",
            f"no envelope serials remain in the {style_code} block {style.serial_range_start}-{style.serial_range_end}",
            "style_code",
        )

    # -- reference and registration reads ---------------------------------

    @tool
    def get_election_reference(self, election_id: str) -> dict:
        """Read the election calendar and the ballot-style reference data every order, roster and provisional record is validated against.

        Args:
            election_id: Election to read; the only reference election is ELE-2026-11.

        Returns:
            A dict with `election` (calendar dates in America/Los_Angeles) and `ballot_styles`, each style carrying precinct_codes, active_elector_count and its envelope serial block bounds.
        """
        return self._run(self._get_election_reference, election_id)

    def _get_election_reference(self, election_id) -> dict:
        eid = _need_text(election_id, "election_id")
        calendar = self.config.elections.get(eid)
        if calendar is None:
            raise _ToolError("NOT_FOUND", "election not found", "election_id")
        styles = []
        for code in _style_order(self.config):
            style = self.config.ballot_styles[code]
            styles.append(
                {
                    "style_code": style.style_code,
                    "display_name": style.display_name,
                    "scope": style.scope,
                    "precinct_codes": list(style.precinct_codes),
                    "active_elector_count": style.active_elector_count,
                    "serial_range_start": style.serial_range_start,
                    "serial_range_end": style.serial_range_end,
                }
            )
        return {
            "election": {
                "election_id": calendar.election_id,
                "jurisdiction_id": calendar.jurisdiction_id,
                "election_name": calendar.election_name,
                "election_day": calendar.election_day,
                "registration_cutoff": calendar.registration_cutoff,
                "production_due_date": calendar.production_due_date,
                "mail_window_start": calendar.mail_window_start,
                "mail_window_end": calendar.mail_window_end,
                "cure_deadline": calendar.cure_deadline,
                "certification_target": calendar.certification_target,
            },
            "ballot_styles": styles,
        }

    @tool
    def list_voter_registrations(
        self,
        style_code: Optional[Literal["BS-NORTH", "BS-SOUTH", "BS-AT-LARGE"]] = None,
        registration_status: Optional[Literal["ACTIVE", "INACTIVE"]] = None,
    ) -> dict:
        """List county voter registrations ordered by voter_id, so the clerk can see who is in roster scope before issuing a roster.

        Args:
            style_code: Optional exact style filter (BS-NORTH, BS-SOUTH or BS-AT-LARGE); omitted means all styles.
            registration_status: Optional exact status filter (ACTIVE or INACTIVE); omitted means both.

        Returns:
            A dict with `voter_registrations`, each row carrying voter_id, full_name, residence_address, precinct_id, derived style_code, registration_status and the opaque signature_reference. Pure read.
        """
        return self._run(self._list_voter_registrations, style_code, registration_status)

    def _list_voter_registrations(self, style_code, registration_status) -> dict:
        style = _check_style(self.config, style_code, "style_code") if style_code is not None else None
        status = _check_registration_status(registration_status) if registration_status is not None else None
        rows = []
        for voter_id in sorted(self.config.voter_registrations):
            registration = self.config.voter_registrations[voter_id]
            if style is not None and registration.style_code != style:
                continue
            if status is not None and registration.registration_status != status:
                continue
            rows.append(_voter_view(registration))
        return {"voter_registrations": rows}

    @tool
    def register_voter(
        self, voter_id: str, full_name: str, residence_address: str, precinct_id: str, signature_reference: str
    ) -> dict:
        """Create a county voter registration with status ACTIVE, deriving its ballot style from the precinct reference map.

        Args:
            voter_id: New county voter key, e.g. V-MC-0001842; must not already exist.
            full_name: Elector name as registered.
            residence_address: Elector residence address in Millbrook County.
            precinct_id: One of NOR-01, NOR-02, NOR-03, SOU-01, SOU-02, SOU-03, ATL-01, ATL-02; determines the ballot style.
            signature_reference: Opaque signature hash on file, e.g. SIG-HASH-7f3a9c; not a signature image.

        Returns:
            The stored registration with voter_id, full_name, residence_address, precinct_id, derived style_code, registration_status ACTIVE and signature_reference. No envelope serial is assigned here.
        """
        return self._run(
            self._register_voter, voter_id, full_name, residence_address, precinct_id, signature_reference
        )

    def _register_voter(self, voter_id, full_name, residence_address, precinct_id, signature_reference) -> dict:
        vid = _need_text(voter_id, "voter_id")
        name = _need_text(full_name, "full_name")
        address = _need_text(residence_address, "residence_address")
        precinct = _need_text(precinct_id, "precinct_id")
        signature = _need_text(signature_reference, "signature_reference")
        candidate = self.config.model_copy(deep=True)
        if vid in candidate.voter_registrations:
            raise _ToolError("DUPLICATE_RECORD", "voter_id already registered", "voter_id")
        style = _style_for_precinct(candidate, precinct)
        candidate.voter_registrations[vid] = VoterRegistration(
            voter_id=vid,
            full_name=name,
            residence_address=address,
            precinct_id=precinct,
            style_code=style,
            registration_status="ACTIVE",
            signature_reference=signature,
        )
        model = self._install(candidate)
        return _voter_view(model.voter_registrations[vid])

    @tool
    def update_voter_registration(
        self,
        voter_id: str,
        residence_address: Optional[str] = None,
        precinct_id: Optional[str] = None,
        registration_status: Optional[Literal["ACTIVE", "INACTIVE"]] = None,
        signature_reference: Optional[str] = None,
    ) -> dict:
        """Correct a registration fact (address, precinct and therefore style, status or signature hash), retaining every unsupplied field.

        Args:
            voter_id: Registration to change; must already exist.
            residence_address: Optional corrected residence address.
            precinct_id: Optional corrected precinct (NOR-01..NOR-03, SOU-01..SOU-03, ATL-01..ATL-02); re-derives style_code.
            registration_status: Optional new status, ACTIVE or INACTIVE.
            signature_reference: Optional corrected opaque signature hash.

        Returns:
            The updated registration with its re-derived style_code. Already exported roster versions are untouched; the next roster export allocates a new serial if the style moved blocks.
        """
        return self._run(
            self._update_voter_registration,
            voter_id,
            residence_address,
            precinct_id,
            registration_status,
            signature_reference,
        )

    def _update_voter_registration(
        self, voter_id, residence_address, precinct_id, registration_status, signature_reference
    ) -> dict:
        vid = _need_text(voter_id, "voter_id")
        candidate = self.config.model_copy(deep=True)
        registration = candidate.voter_registrations.get(vid)
        if registration is None:
            raise _ToolError("NOT_FOUND", f"voter_id {vid!r} is not registered", "voter_id")
        supplied = [
            name
            for name, value in (
                ("residence_address", residence_address),
                ("precinct_id", precinct_id),
                ("registration_status", registration_status),
                ("signature_reference", signature_reference),
            )
            if value is not None
        ]
        if not supplied:
            raise _ToolError(
                "VALIDATION_ERROR",
                "supply at least one of residence_address, precinct_id, registration_status or signature_reference",
                None,
            )
        if residence_address is not None:
            registration.residence_address = _need_text(residence_address, "residence_address")
        if precinct_id is not None:
            precinct = _need_text(precinct_id, "precinct_id")
            registration.style_code = _style_for_precinct(candidate, precinct)
            registration.precinct_id = precinct
        if registration_status is not None:
            registration.registration_status = _check_registration_status(registration_status)
        if signature_reference is not None:
            registration.signature_reference = _need_text(signature_reference, "signature_reference")
        model = self._install(candidate)
        return _voter_view(model.voter_registrations[vid])

    # -- ballot production orders -----------------------------------------

    @tool
    def create_ballot_production_order(
        self,
        order_id: str,
        ballot_styles: List[dict],
        mail_window_start: str,
        mail_window_end: str,
        production_due_date: str,
    ) -> dict:
        """Start a new versioned ballot production order as an unsent DRAFT, including a replacement order under a new order_id after the press has mailed an earlier order.

        Args:
            order_id: New order identity, e.g. BPO-2026-0002; must not be in active use (only a fully cancelled order_id may be reused).
            ballot_styles: Array of objects with style_code (BS-NORTH, BS-SOUTH or BS-AT-LARGE) and quantity (integer, at least 1); no duplicate style_code.
            mail_window_start: Mail window start date, YYYY-MM-DD, America/Los_Angeles.
            mail_window_end: Mail window end date, YYYY-MM-DD; not before mail_window_start.
            production_due_date: Press production deadline, YYYY-MM-DD; not after mail_window_start.

        Returns:
            The stored DRAFT with order_version, election_id, jurisdiction_id, ballot_styles, derived total_ballots, the three dates, status DRAFT and mailed false. Nothing reaches the press until export_ballot_production_order.
        """
        return self._run(
            self._create_ballot_production_order,
            order_id,
            ballot_styles,
            mail_window_start,
            mail_window_end,
            production_due_date,
        )

    def _create_ballot_production_order(
        self, order_id, ballot_styles, mail_window_start, mail_window_end, production_due_date
    ) -> dict:
        oid = _need_text(order_id, "order_id")
        candidate = self.config.model_copy(deep=True)
        styles = _build_style_quantities(candidate, ballot_styles)
        start = _need_text(mail_window_start, "mail_window_start")
        end = _need_text(mail_window_end, "mail_window_end")
        due = _need_text(production_due_date, "production_due_date")
        _validate_order_timeline(start, end, due)
        existing = _orders_of(candidate, oid)
        if existing and any(row.status != "CANCELED" for row in existing):
            raise _ToolError(
                "DUPLICATE_RECORD",
                "order_id is already in use; only a fully cancelled order_id can be reused",
                "order_id",
            )
        version = max((row.order_version for row in existing), default=0) + 1
        calendar = candidate.elections[ELECTION_ID]
        order = BallotProductionOrder(
            order_id=oid,
            order_version=version,
            election_id=calendar.election_id,
            jurisdiction_id=calendar.jurisdiction_id,
            ballot_styles=styles,
            total_ballots=sum(item.quantity for item in styles),
            mail_window_start=start,
            mail_window_end=end,
            production_due_date=due,
            status="DRAFT",
            issued_at=None,
            mailed=False,
        )
        key = _order_key(oid, version)
        candidate.production_orders[key] = order
        model = self._install(candidate)
        return _order_view(model.production_orders[key], include_local=True)

    @tool
    def update_ballot_production_order_draft(
        self,
        order_id: str,
        ballot_styles: Optional[List[dict]] = None,
        mail_window_start: Optional[str] = None,
        mail_window_end: Optional[str] = None,
        production_due_date: Optional[str] = None,
    ) -> dict:
        """Fix an unsent production order DRAFT without consuming a version, re-running every create-time validation including the derived total_ballots.

        Args:
            order_id: Order whose current highest version is still a DRAFT.
            ballot_styles: Optional replacement array of objects with style_code and quantity (integer, at least 1); no duplicate style_code.
            mail_window_start: Optional replacement mail window start, YYYY-MM-DD.
            mail_window_end: Optional replacement mail window end, YYYY-MM-DD.
            production_due_date: Optional replacement production deadline, YYYY-MM-DD; not after mail_window_start.

        Returns:
            The amended DRAFT with its recomputed total_ballots, status DRAFT and mailed state. A non-DRAFT current version is refused, and issued orders are corrected by export_ballot_production_order instead.
        """
        return self._run(
            self._update_ballot_production_order_draft,
            order_id,
            ballot_styles,
            mail_window_start,
            mail_window_end,
            production_due_date,
        )

    def _update_ballot_production_order_draft(
        self, order_id, ballot_styles, mail_window_start, mail_window_end, production_due_date
    ) -> dict:
        oid = _need_text(order_id, "order_id")
        candidate = self.config.model_copy(deep=True)
        current = _current_order(candidate, oid)
        if current.status != "DRAFT":
            raise _ToolError(
                "STATE_CONFLICT",
                f"order version {current.order_version} is {current.status}; amend a DRAFT here and correct an issued order through export_ballot_production_order",
                "order_id",
            )
        supplied = [
            name
            for name, value in (
                ("ballot_styles", ballot_styles),
                ("mail_window_start", mail_window_start),
                ("mail_window_end", mail_window_end),
                ("production_due_date", production_due_date),
            )
            if value is not None
        ]
        if not supplied:
            raise _ToolError(
                "VALIDATION_ERROR",
                "supply at least one of ballot_styles, mail_window_start, mail_window_end or production_due_date",
                None,
            )
        styles = (
            _build_style_quantities(candidate, ballot_styles)
            if ballot_styles is not None
            else list(current.ballot_styles)
        )
        start = (
            _need_text(mail_window_start, "mail_window_start")
            if mail_window_start is not None
            else current.mail_window_start
        )
        end = (
            _need_text(mail_window_end, "mail_window_end")
            if mail_window_end is not None
            else current.mail_window_end
        )
        due = (
            _need_text(production_due_date, "production_due_date")
            if production_due_date is not None
            else current.production_due_date
        )
        _validate_order_timeline(start, end, due)
        current.ballot_styles = styles
        current.total_ballots = sum(item.quantity for item in styles)
        current.mail_window_start = start
        current.mail_window_end = end
        current.production_due_date = due
        key = _order_key(oid, current.order_version)
        model = self._install(candidate)
        return _order_view(model.production_orders[key], include_local=True)

    @tool
    def discard_ballot_production_order_draft(self, order_id: str) -> dict:
        """Cancel an unsent production order DRAFT that should never reach the press, keeping the cancelled record readable and the order_id reusable.

        Args:
            order_id: Order whose current highest version is the DRAFT to cancel.

        Returns:
            The CANCELED record. A CANCELED version can never be exported; a later create_ballot_production_order for the same order_id starts at the next version.
        """
        return self._run(self._discard_ballot_production_order_draft, order_id)

    def _discard_ballot_production_order_draft(self, order_id) -> dict:
        oid = _need_text(order_id, "order_id")
        candidate = self.config.model_copy(deep=True)
        current = _current_order(candidate, oid)
        if current.status != "DRAFT":
            raise _ToolError(
                "STATE_CONFLICT",
                f"order version {current.order_version} is {current.status}; only a DRAFT version can be cancelled",
                "order_id",
            )
        current.status = "CANCELED"
        key = _order_key(oid, current.order_version)
        model = self._install(candidate)
        return _order_view(model.production_orders[key], include_local=True)

    @tool
    def export_ballot_production_order(
        self,
        order_id: str,
        ballot_styles: Optional[List[dict]] = None,
        mail_window_start: Optional[str] = None,
        mail_window_end: Optional[str] = None,
        production_due_date: Optional[str] = None,
    ) -> dict:
        """Issue a production order to Cascade Ballot Press, or re-issue it at the next version when a pre-mailing correction is needed; this is the only path that emits the production-order wire.

        Args:
            order_id: Order to issue or correct; must be held by this office.
            ballot_styles: Optional revised array of objects with style_code and quantity (integer, at least 1); only valid when correcting an already ISSUED, unmailed version.
            mail_window_start: Optional revised mail window start, YYYY-MM-DD, for a correction.
            mail_window_end: Optional revised mail window end, YYYY-MM-DD, for a correction.
            production_due_date: Optional revised production deadline, YYYY-MM-DD, for a correction.

        Returns:
            The emitted wire record: order_id, order_version, election_id, jurisdiction_id, ballot_styles, total_ballots, the three dates and status ISSUED. A correction supersedes the lower version; a mailed version must be replaced by a new order_id.
        """
        return self._run(
            self._export_ballot_production_order,
            order_id,
            ballot_styles,
            mail_window_start,
            mail_window_end,
            production_due_date,
        )

    def _export_ballot_production_order(
        self, order_id, ballot_styles, mail_window_start, mail_window_end, production_due_date
    ) -> dict:
        oid = _need_text(order_id, "order_id")
        candidate = self.config.model_copy(deep=True)
        current = _current_order(candidate, oid)
        supplied = [
            name
            for name, value in (
                ("ballot_styles", ballot_styles),
                ("mail_window_start", mail_window_start),
                ("mail_window_end", mail_window_end),
                ("production_due_date", production_due_date),
            )
            if value is not None
        ]
        if current.status == "DRAFT":
            if supplied:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "an unsent DRAFT is amended with update_ballot_production_order_draft before it is exported",
                    supplied[0],
                )
            current.status = "ISSUED"
            current.issued_at = _format_ts(self._now())
            key = _order_key(oid, current.order_version)
            model = self._install(candidate)
            return _order_view(model.production_orders[key])
        if current.status != "ISSUED":
            raise _ToolError(
                "STATE_CONFLICT",
                f"order version {current.order_version} is {current.status}; it cannot be exported",
                "order_id",
            )
        if _order_mailed(candidate, current):
            raise _ToolError(
                "STATE_CONFLICT",
                "order version was mailed; create a new order_id for replacement ballots",
                "order_id",
            )
        if not supplied:
            raise _ToolError(
                "VALIDATION_ERROR",
                "supply at least one revised field to re-issue an issued order",
                None,
            )
        styles = (
            _build_style_quantities(candidate, ballot_styles)
            if ballot_styles is not None
            else list(current.ballot_styles)
        )
        start = (
            _need_text(mail_window_start, "mail_window_start")
            if mail_window_start is not None
            else current.mail_window_start
        )
        end = (
            _need_text(mail_window_end, "mail_window_end")
            if mail_window_end is not None
            else current.mail_window_end
        )
        due = (
            _need_text(production_due_date, "production_due_date")
            if production_due_date is not None
            else current.production_due_date
        )
        _validate_order_timeline(start, end, due)
        issued_at = _format_ts(self._now())
        current.status = "SUPERSEDED"
        version = current.order_version + 1
        new_order = BallotProductionOrder(
            order_id=oid,
            order_version=version,
            election_id=current.election_id,
            jurisdiction_id=current.jurisdiction_id,
            ballot_styles=styles,
            total_ballots=sum(item.quantity for item in styles),
            mail_window_start=start,
            mail_window_end=end,
            production_due_date=due,
            status="ISSUED",
            issued_at=issued_at,
            mailed=False,
        )
        key = _order_key(oid, version)
        candidate.production_orders[key] = new_order
        model = self._install(candidate)
        return _order_view(model.production_orders[key])

    @tool
    def list_ballot_production_orders(self, order_id: Optional[str] = None) -> dict:
        """Read production orders with their full version history, ordered by order_id then order_version ascending.

        Args:
            order_id: Optional order filter; omitted returns every held order, an unknown id returns an empty list.

        Returns:
            A dict with `orders`, each version carrying order_id, order_version, election_id, jurisdiction_id, ballot_styles, total_ballots, the three dates, status, issued_at when set and the mailed flag. Pure read.
        """
        return self._run(self._list_ballot_production_orders, order_id)

    def _list_ballot_production_orders(self, order_id) -> dict:
        oid = _need_text(order_id, "order_id") if order_id is not None else None
        rows = [
            order
            for order in self.config.production_orders.values()
            if oid is None or order.order_id == oid
        ]
        rows.sort(key=lambda order: (order.order_id, order.order_version))
        return {"orders": [_order_view(order, include_local=True) for order in rows]}

    # -- voter-envelope rosters -------------------------------------------

    @tool
    def export_voter_envelope_roster(
        self,
        roster_id: str,
        style_code: Literal["BS-NORTH", "BS-SOUTH", "BS-AT-LARGE"],
        issued_at: str,
        voter_ids: Optional[List[str]] = None,
    ) -> dict:
        """Issue or re-issue the voter-envelope roster to Riverton Ballot Processing, assigning each included ACTIVE elector one serial from the style block and releasing only the opaque signature hash.

        Args:
            roster_id: Roster identity, e.g. VER-2026-0001; reuse the same id only to supersede an earlier version, one id per style.
            style_code: Style being rostered (BS-NORTH, BS-SOUTH or BS-AT-LARGE); must appear in the most recently issued production order version.
            issued_at: Issuance timestamp, ISO 8601 UTC; not later than the environment clock and not earlier than that order version's issuance.
            voter_ids: Optional list of voter_id strings to roster; omitted means every ACTIVE elector of the style. Listed electors must exist, be ACTIVE and carry the requested style.

        Returns:
            The emitted roster wire: roster_id, roster_version, election_id, issued_at, entries (voter_id, envelope_id, style_code, signature_reference), derived entry_count and status ISSUED. A higher version supersedes the lower one.
        """
        return self._run(self._export_voter_envelope_roster, roster_id, style_code, issued_at, voter_ids)

    def _export_voter_envelope_roster(self, roster_id, style_code, issued_at, voter_ids) -> dict:
        rid = _need_text(roster_id, "roster_id")
        style = _check_style(self.config, style_code, "style_code")
        issued_text = _need_text(issued_at, "issued_at")
        issued = _parse_timestamp(issued_text, "issued_at")
        now = self._now()
        if issued > now:
            raise _ToolError(
                "VALIDATION_ERROR", "issued_at is later than the environment clock", "issued_at"
            )
        candidate = self.config.model_copy(deep=True)
        effective = self._effective_order(candidate)
        if effective is None:
            raise _ToolError(
                "STATE_CONFLICT",
                "no production order version has been issued; export a ballot production order first",
                "roster_id",
            )
        if style not in [item.style_code for item in effective.ballot_styles]:
            raise _ToolError(
                "STATE_CONFLICT",
                f"style_code {style!r} does not appear in the current issued order {effective.order_id} version {effective.order_version}",
                "style_code",
            )
        order_issued = None
        try:
            order_issued = _parse_timestamp(effective.issued_at or "", "issued_at")
        except _ToolError:
            order_issued = None
        if order_issued is not None and issued < order_issued:
            raise _ToolError(
                "VALIDATION_ERROR",
                f"issued_at is earlier than the dependency order version's issuance ({effective.issued_at})",
                "issued_at",
            )
        if voter_ids is not None:
            requested = sorted(set(_need_str_list(voter_ids, "voter_ids")))
            for voter_id in requested:
                registration = candidate.voter_registrations.get(voter_id)
                if registration is None:
                    raise _ToolError(
                        "NOT_FOUND", f"voter_id {voter_id!r} is not registered", "voter_ids"
                    )
                if registration.registration_status != "ACTIVE":
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        f"voter_id {voter_id!r} is {registration.registration_status} and cannot be rostered; only ACTIVE electors are mailed a ballot",
                        "voter_ids",
                    )
                if registration.style_code != style:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        f"voter_id {voter_id!r} is assigned style {registration.style_code!r}, not {style!r}",
                        "voter_ids",
                    )
        else:
            requested = sorted(
                voter_id
                for voter_id, registration in candidate.voter_registrations.items()
                if registration.registration_status == "ACTIVE" and registration.style_code == style
            )
        if not requested:
            raise _ToolError(
                "VALIDATION_ERROR", f"no ACTIVE elector of style {style!r} is available to roster", "voter_ids"
            )
        existing = [
            roster for roster in candidate.voter_envelope_rosters.values() if roster.roster_id == rid
        ]
        for roster in existing:
            if roster.entries and roster.entries[0].style_code != style:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"roster_id {rid!r} already carries style {roster.entries[0].style_code!r}; use a different roster_id for {style!r}",
                    "roster_id",
                )
        version = max((roster.roster_version for roster in existing), default=0) + 1
        for roster in existing:
            roster.status = "SUPERSEDED"
        entries: List[RosterEntry] = []
        for voter_id in requested:
            registration = candidate.voter_registrations[voter_id]
            live = self._live_serial(candidate, voter_id)
            if live is not None and live.style_code == style:
                envelope_id = live.envelope_id
            else:
                envelope_id = self._allocate_serial(candidate, style)
                candidate.envelope_serials[envelope_id] = EnvelopeSerialLedger(
                    envelope_id=envelope_id,
                    election_id=ELECTION_ID,
                    voter_id=voter_id,
                    style_code=style,
                    roster_id=rid,
                    roster_version=version,
                    assigned_at=candidate.current_time,
                    superseded_by=None,
                )
                if live is not None:
                    live.superseded_by = envelope_id
            entries.append(
                RosterEntry(
                    voter_id=voter_id,
                    envelope_id=envelope_id,
                    style_code=style,
                    signature_reference=registration.signature_reference,
                )
            )
        roster = VoterEnvelopeRoster(
            roster_id=rid,
            roster_version=version,
            election_id=ELECTION_ID,
            issued_at=issued_text,
            entries=entries,
            entry_count=len(entries),
            status="ISSUED",
        )
        key = _roster_key(rid, version)
        candidate.voter_envelope_rosters[key] = roster
        model = self._install(candidate)
        return _roster_view(model.voter_envelope_rosters[key])

    @tool
    def list_voter_envelope_rosters(self, roster_id: Optional[str] = None) -> dict:
        """Read issued voter-envelope rosters with their entries and version state, ordered by roster_id then roster_version ascending.

        Args:
            roster_id: Optional roster filter; omitted returns every held roster version, an unknown id returns an empty list.

        Returns:
            A dict with `rosters`, each version carrying roster_id, roster_version, election_id, issued_at, entries (voter_id, envelope_id, style_code, signature_reference), entry_count and status. Pure read.
        """
        return self._run(self._list_voter_envelope_rosters, roster_id)

    def _list_voter_envelope_rosters(self, roster_id) -> dict:
        rid = _need_text(roster_id, "roster_id") if roster_id is not None else None
        rows = [
            roster
            for roster in self.config.voter_envelope_rosters.values()
            if rid is None or roster.roster_id == rid
        ]
        rows.sort(key=lambda roster: (roster.roster_id, roster.roster_version))
        return {"rosters": [_roster_view(roster) for roster in rows]}

    # -- provisional ballots and referrals --------------------------------

    @tool
    def record_provisional_ballot(
        self,
        provisional_ballot_id: str,
        voter_id: str,
        reason_code: Literal[
            "ADDRESS_CONFIRMATION", "ELIGIBILITY_CHALLENGE", "MISSING_ID", "WRONG_PRECINCT"
        ],
        style_code: Literal["BS-NORTH", "BS-SOUTH", "BS-AT-LARGE"],
        voted_at: str,
        voted_location: str,
    ) -> dict:
        """Record an in-person provisional ballot locally with status OPEN so it can be referred to the canvass board; the office records it and takes no eligibility decision.

        Args:
            provisional_ballot_id: New provisional ballot key, e.g. PB-2026-0002; never reissued.
            voter_id: Claimed voter key, e.g. V-MC-0009911; may be unknown to registration.
            reason_code: ADDRESS_CONFIRMATION, ELIGIBILITY_CHALLENGE, MISSING_ID or WRONG_PRECINCT.
            style_code: Style the provisional ballot was issued in (BS-NORTH, BS-SOUTH or BS-AT-LARGE).
            voted_at: Voting timestamp, ISO 8601 UTC, not later than the environment clock and not after election day in America/Los_Angeles.
            voted_location: Voting location within Millbrook County.

        Returns:
            The stored record with provisional_ballot_id, election_id, voter_id, reason_code, style_code, voted_at, voted_location and status OPEN. Refer it with export_provisional_ballot_referral.
        """
        return self._run(
            self._record_provisional_ballot,
            provisional_ballot_id,
            voter_id,
            reason_code,
            style_code,
            voted_at,
            voted_location,
        )

    def _record_provisional_ballot(
        self, provisional_ballot_id, voter_id, reason_code, style_code, voted_at, voted_location
    ) -> dict:
        ballot_id = _need_text(provisional_ballot_id, "provisional_ballot_id")
        vid = _need_text(voter_id, "voter_id")
        reason = _need_text(reason_code, "reason_code")
        if reason not in REASON_CODES:
            raise _ToolError(
                "VALIDATION_ERROR",
                f"reason_code {reason!r} is not valid; use one of {REASON_CODES}",
                "reason_code",
            )
        style = _check_style(self.config, style_code, "style_code")
        voted_text = _need_text(voted_at, "voted_at")
        voted = _parse_timestamp(voted_text, "voted_at")
        location = _need_text(voted_location, "voted_location")
        calendar = self.config.elections[ELECTION_ID]
        election_day = _parse_date(calendar.election_day, "election_day")
        now = self._now()
        if voted > now:
            raise _ToolError(
                "VALIDATION_ERROR", "voted_at is later than the environment clock", "voted_at"
            )
        if _la_date(voted) > election_day:
            raise _ToolError(
                "VALIDATION_ERROR",
                f"voted_at is later than election day {calendar.election_day} in America/Los_Angeles",
                "voted_at",
            )
        candidate = self.config.model_copy(deep=True)
        if ballot_id in candidate.provisional_ballots:
            raise _ToolError(
                "DUPLICATE_RECORD",
                "provisional_ballot_id already recorded; ids are never reissued",
                "provisional_ballot_id",
            )
        candidate.provisional_ballots[ballot_id] = ProvisionalBallot(
            provisional_ballot_id=ballot_id,
            election_id=ELECTION_ID,
            voter_id=vid,
            reason_code=reason,
            style_code=style,
            voted_at=voted_text,
            voted_location=location,
            status="OPEN",
        )
        model = self._install(candidate)
        return _provisional_view(model.provisional_ballots[ballot_id])

    @tool
    def void_provisional_ballot(self, provisional_ballot_id: str) -> dict:
        """Retire an OPEN provisional ballot recorded against the wrong voter, reason or time, withdrawing its still-open referrals so a fresh ballot record and referral_id can be created.

        Args:
            provisional_ballot_id: Provisional ballot to retire; must be currently OPEN.

        Returns:
            The VOID record. Every OPEN referral version of that ballot becomes WITHDRAWN and prior records stay readable; a ballot already closed by a certification cannot be voided.
        """
        return self._run(self._void_provisional_ballot, provisional_ballot_id)

    def _void_provisional_ballot(self, provisional_ballot_id) -> dict:
        ballot_id = _need_text(provisional_ballot_id, "provisional_ballot_id")
        candidate = self.config.model_copy(deep=True)
        ballot = candidate.provisional_ballots.get(ballot_id)
        if ballot is None:
            raise _ToolError(
                "NOT_FOUND", f"provisional_ballot_id {ballot_id!r} is not recorded", "provisional_ballot_id"
            )
        if ballot.status == "CLOSED":
            raise _ToolError(
                "STATE_CONFLICT",
                "provisional ballot already decided by a certification",
                "provisional_ballot_id",
            )
        if ballot.status == "VOID":
            raise _ToolError(
                "STATE_CONFLICT", "provisional ballot is already VOID", "provisional_ballot_id"
            )
        ballot.status = "VOID"
        for key in sorted(candidate.provisional_referrals):
            referral = candidate.provisional_referrals[key]
            if referral.provisional_ballot_id == ballot_id and referral.status == "OPEN":
                referral.status = "WITHDRAWN"
        model = self._install(candidate)
        return _provisional_view(model.provisional_ballots[ballot_id])

    @tool
    def export_provisional_ballot_referral(
        self, referral_id: str, provisional_ballot_id: str, referral_date: str
    ) -> dict:
        """Issue or re-issue a provisional ballot referral to the Hollis Canvass Board; voter_id, reason_code and voted_at are copied from the provisional ballot record and never caller-supplied.

        Args:
            referral_id: Referral identity, e.g. PBR-2026-0002; reuse only to supersede a still-open referral for the same provisional ballot.
            provisional_ballot_id: OPEN provisional ballot being referred.
            referral_date: Referral date, YYYY-MM-DD in America/Los_Angeles; not before the Los Angeles date of voted_at and not after today's Los Angeles date.

        Returns:
            The emitted referral wire: referral_id, referral_version, election_id, provisional_ballot_id, voter_id, reason_code, voted_at, referral_date and status OPEN. A re-export supersedes the lower version.
        """
        return self._run(
            self._export_provisional_ballot_referral, referral_id, provisional_ballot_id, referral_date
        )

    def _export_provisional_ballot_referral(self, referral_id, provisional_ballot_id, referral_date) -> dict:
        rid = _need_text(referral_id, "referral_id")
        ballot_id = _need_text(provisional_ballot_id, "provisional_ballot_id")
        referral_text = _need_text(referral_date, "referral_date")
        referral_day = _parse_date(referral_text, "referral_date")
        candidate = self.config.model_copy(deep=True)
        ballot = candidate.provisional_ballots.get(ballot_id)
        if ballot is None:
            raise _ToolError(
                "NOT_FOUND", f"provisional_ballot_id {ballot_id!r} is not recorded", "provisional_ballot_id"
            )
        if ballot.status == "VOID":
            raise _ToolError(
                "STATE_CONFLICT",
                "provisional ballot is VOID; record a new ballot and referral",
                "provisional_ballot_id",
            )
        if ballot.status == "CLOSED":
            raise _ToolError(
                "STATE_CONFLICT",
                "provisional ballot was decided by a certification; record a new ballot for any further referral",
                "provisional_ballot_id",
            )
        for key in sorted(candidate.provisional_referrals):
            referral = candidate.provisional_referrals[key]
            if referral.provisional_ballot_id == ballot_id and referral.decision is not None:
                raise _ToolError(
                    "STATE_CONFLICT",
                    "provisional ballot already received a canvass decision; record a new ballot and referral",
                    "provisional_ballot_id",
                )
        voted = _parse_timestamp(ballot.voted_at, "voted_at")
        if referral_day < _la_date(voted):
            raise _ToolError(
                "VALIDATION_ERROR",
                f"referral_date must not be earlier than the Los Angeles date of voted_at ({_la_date(voted).isoformat()})",
                "referral_date",
            )
        today = _la_date(self._now())
        if referral_day > today:
            raise _ToolError(
                "VALIDATION_ERROR",
                f"referral_date must not be later than the current Los Angeles date ({today.isoformat()})",
                "referral_date",
            )
        existing = [
            row for row in candidate.provisional_referrals.values() if row.referral_id == rid
        ]
        if existing:
            current = max(existing, key=lambda row: row.referral_version)
            if current.provisional_ballot_id != ballot_id:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"referral_id {rid!r} already refers provisional ballot {current.provisional_ballot_id!r}; use a new referral_id",
                    "referral_id",
                )
            if current.status == "CLOSED":
                raise _ToolError(
                    "STATE_CONFLICT",
                    f"referral version {current.referral_version} is CLOSED; a decided referral cannot be re-issued",
                    "referral_id",
                )
            if current.status == "WITHDRAWN":
                raise _ToolError(
                    "STATE_CONFLICT",
                    f"referral version {current.referral_version} is WITHDRAWN; use a new referral_id",
                    "referral_id",
                )
        version = max((row.referral_version for row in existing), default=0) + 1
        for row in existing:
            row.status = "SUPERSEDED"
        referral = ProvisionalBallotReferral(
            referral_id=rid,
            referral_version=version,
            election_id=ELECTION_ID,
            provisional_ballot_id=ballot_id,
            voter_id=ballot.voter_id,
            reason_code=ballot.reason_code,
            voted_at=ballot.voted_at,
            referral_date=referral_text,
            status="OPEN",
            decision=None,
        )
        key = _referral_key(rid, version)
        candidate.provisional_referrals[key] = referral
        model = self._install(candidate)
        return _referral_view(model.provisional_referrals[key])

    @tool
    def list_provisional_ballots(
        self,
        provisional_ballot_id: Optional[str] = None,
        status: Optional[Literal["OPEN", "VOID", "CLOSED"]] = None,
    ) -> dict:
        """Read provisional ballot records ordered by provisional_ballot_id, showing which are open, voided or closed by the canvass board.

        Args:
            provisional_ballot_id: Optional exact id filter.
            status: Optional status filter: OPEN, VOID or CLOSED.

        Returns:
            A dict with `provisional_ballots`, each carrying provisional_ballot_id, election_id, voter_id, reason_code, style_code, voted_at, voted_location and status. Pure read.
        """
        return self._run(self._list_provisional_ballots, provisional_ballot_id, status)

    def _list_provisional_ballots(self, provisional_ballot_id, status) -> dict:
        ballot_id = (
            _need_text(provisional_ballot_id, "provisional_ballot_id")
            if provisional_ballot_id is not None
            else None
        )
        wanted = None
        if status is not None:
            wanted = _need_text(status, "status")
            if wanted not in ("OPEN", "VOID", "CLOSED"):
                raise _ToolError(
                    "VALIDATION_ERROR", "status must be OPEN, VOID or CLOSED", "status"
                )
        rows = []
        for key in sorted(self.config.provisional_ballots):
            ballot = self.config.provisional_ballots[key]
            if ballot_id is not None and ballot.provisional_ballot_id != ballot_id:
                continue
            if wanted is not None and ballot.status != wanted:
                continue
            rows.append(_provisional_view(ballot))
        return {"provisional_ballots": rows}

    @tool
    def list_provisional_ballot_referrals(
        self,
        referral_id: Optional[str] = None,
        provisional_ballot_id: Optional[str] = None,
        status: Optional[Literal["OPEN", "SUPERSEDED", "WITHDRAWN", "CLOSED"]] = None,
    ) -> dict:
        """Read referral versions ordered by referral_id then referral_version ascending, with their status and any received canvass decision.

        Args:
            referral_id: Optional exact referral id filter.
            provisional_ballot_id: Optional exact provisional ballot filter.
            status: Optional status filter: OPEN, SUPERSEDED, WITHDRAWN or CLOSED.

        Returns:
            A dict with `referrals`, each carrying referral_id, referral_version, election_id, provisional_ballot_id, voter_id, reason_code, voted_at, referral_date, status, plus decision once a certification names it. Pure read.
        """
        return self._run(
            self._list_provisional_ballot_referrals, referral_id, provisional_ballot_id, status
        )

    def _list_provisional_ballot_referrals(self, referral_id, provisional_ballot_id, status) -> dict:
        rid = _need_text(referral_id, "referral_id") if referral_id is not None else None
        ballot_id = (
            _need_text(provisional_ballot_id, "provisional_ballot_id")
            if provisional_ballot_id is not None
            else None
        )
        wanted = None
        if status is not None:
            wanted = _need_text(status, "status")
            if wanted not in ("OPEN", "SUPERSEDED", "WITHDRAWN", "CLOSED"):
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "status must be OPEN, SUPERSEDED, WITHDRAWN or CLOSED",
                    "status",
                )
        rows = []
        for key in sorted(self.config.provisional_referrals):
            referral = self.config.provisional_referrals[key]
            if rid is not None and referral.referral_id != rid:
                continue
            if ballot_id is not None and referral.provisional_ballot_id != ballot_id:
                continue
            if wanted is not None and referral.status != wanted:
                continue
            rows.append(referral)
        rows.sort(key=lambda row: (row.referral_id, row.referral_version))
        return {"referrals": [_referral_view(row) for row in rows]}

    # -- inbound mailing manifests ----------------------------------------

    @tool
    def import_mailing_manifest(
        self,
        manifest_id: str,
        manifest_version: int,
        order_id: str,
        order_version: int,
        job_id: str,
        mailed_at: str,
        envelope_serial_start: str,
        envelope_serial_end: str,
        ballots_mailed: int,
        spoiled_ballots: int,
        status: Literal["MAILED"],
    ) -> dict:
        """Receive Cascade Ballot Press's mailing manifest verbatim, proving which order version was actually mailed and locking that version against further revision.

        Args:
            manifest_id: Press manifest identity, e.g. MM-2026-0001.
            manifest_version: Manifest version, integer from 1; a correction increments it.
            order_id: Order the manifest mails; must be held by this office.
            order_version: Order version mailed; must be the current highest ISSUED version.
            job_id: Press job identifier, held verbatim.
            mailed_at: Mail timestamp, ISO 8601 UTC, not later than the environment clock.
            envelope_serial_start: First serial of the mailed range, e.g. MC-0000001.
            envelope_serial_end: Last serial of the mailed range, e.g. MC-0008340.
            ballots_mailed: Integer ballots mailed by the press; never reconciled against the order.
            spoiled_ballots: Integer spoiled ballots reported by the press.
            status: MAILED; the only accepted value.

        Returns:
            The stored manifest with every wire key. The cited order version is marked mailed so any later change must start a new order_id; an exact duplicate version is refused with no write.
        """
        return self._run(
            self._import_mailing_manifest,
            manifest_id,
            manifest_version,
            order_id,
            order_version,
            job_id,
            mailed_at,
            envelope_serial_start,
            envelope_serial_end,
            ballots_mailed,
            spoiled_ballots,
            status,
        )

    def _import_mailing_manifest(
        self,
        manifest_id,
        manifest_version,
        order_id,
        order_version,
        job_id,
        mailed_at,
        envelope_serial_start,
        envelope_serial_end,
        ballots_mailed,
        spoiled_ballots,
        status,
    ) -> dict:
        mid = _need_text(manifest_id, "manifest_id")
        version = _need_int(manifest_version, "manifest_version", minimum=1)
        oid = _need_text(order_id, "order_id")
        over = _need_int(order_version, "order_version", minimum=1)
        job = _need_text(job_id, "job_id")
        mailed_text = _need_text(mailed_at, "mailed_at")
        mailed = _parse_timestamp(mailed_text, "mailed_at")
        serial_start = _need_text(envelope_serial_start, "envelope_serial_start")
        serial_end = _need_text(envelope_serial_end, "envelope_serial_end")
        mailed_count = _need_int(ballots_mailed, "ballots_mailed", minimum=0)
        spoiled_count = _need_int(spoiled_ballots, "spoiled_ballots", minimum=0)
        wire_status = _need_text(status, "status")
        if wire_status != "MAILED":
            raise _ToolError("VALIDATION_ERROR", "status must be MAILED", "status")
        if mailed > self._now():
            raise _ToolError(
                "VALIDATION_ERROR", "mailed_at is later than the environment clock", "mailed_at"
            )
        candidate = self.config.model_copy(deep=True)
        key = _manifest_key(mid, version)
        if key in candidate.mailing_manifests:
            raise _ToolError(
                "DUPLICATE_RECORD",
                f"manifest_id {mid!r} version {version} has already been received",
                "manifest_version",
            )
        held = _orders_of(candidate, oid)
        if not held:
            raise _ToolError("NOT_FOUND", f"order_id {oid!r} is not held by this office", "order_id")
        target = candidate.production_orders.get(_order_key(oid, over))
        if target is None:
            raise _ToolError(
                "NOT_FOUND", f"order_id {oid!r} version {over} is not held by this office", "order_version"
            )
        highest = max(row.order_version for row in held)
        if target.status != "ISSUED":
            raise _ToolError(
                "STATE_CONFLICT",
                f"order version {over} is {target.status}; only the current ISSUED version can be mailed",
                "order_version",
            )
        if over != highest:
            raise _ToolError(
                "STATE_CONFLICT",
                f"order version {over} is superseded by version {highest}; the press must use the highest version",
                "order_version",
            )
        candidate.mailing_manifests[key] = MailingManifest(
            manifest_id=mid,
            manifest_version=version,
            order_id=oid,
            order_version=over,
            job_id=job,
            mailed_at=mailed_text,
            envelope_serial_start=serial_start,
            envelope_serial_end=serial_end,
            ballots_mailed=mailed_count,
            spoiled_ballots=spoiled_count,
            status="MAILED",
        )
        target.mailed = True
        model = self._install(candidate)
        return _manifest_view(model.mailing_manifests[key])

    @tool
    def list_mailing_manifests(
        self, manifest_id: Optional[str] = None, order_id: Optional[str] = None
    ) -> dict:
        """Read received mailing manifests ordered by manifest_id then manifest_version ascending, keeping every received value.

        Args:
            manifest_id: Optional exact manifest id filter.
            order_id: Optional exact order id filter.

        Returns:
            A dict with `manifests`, each carrying manifest_id, manifest_version, order_id, order_version, job_id, mailed_at, envelope_serial_start, envelope_serial_end, ballots_mailed, spoiled_ballots and status. The highest version per manifest_id is current. Pure read.
        """
        return self._run(self._list_mailing_manifests, manifest_id, order_id)

    def _list_mailing_manifests(self, manifest_id, order_id) -> dict:
        mid = _need_text(manifest_id, "manifest_id") if manifest_id is not None else None
        oid = _need_text(order_id, "order_id") if order_id is not None else None
        rows = []
        for key in sorted(self.config.mailing_manifests):
            manifest = self.config.mailing_manifests[key]
            if mid is not None and manifest.manifest_id != mid:
                continue
            if oid is not None and manifest.order_id != oid:
                continue
            rows.append(manifest)
        rows.sort(key=lambda row: (row.manifest_id, row.manifest_version))
        return {"manifests": [_manifest_view(row) for row in rows]}

    # -- inbound canvass certifications -----------------------------------

    @tool
    def import_canvass_certification(
        self,
        certification_id: str,
        certification_version: int,
        election_id: str,
        certified_at: str,
        accepted_ballot_batches: List[str],
        provisional_decisions: List[dict],
        total_ballots_counted: int,
        status: Literal["CERTIFIED"],
    ) -> dict:
        """Receive the Hollis Canvass Board's terminal certification verbatim and apply its provisional decisions to the referral versions this office issued.

        Args:
            certification_id: Certification identity, e.g. CERT-2026-11.
            certification_version: Certification version, integer from 1; a recount or correction increments it.
            election_id: Must be ELE-2026-11.
            certified_at: Certification timestamp, ISO 8601 UTC, not later than the environment clock.
            accepted_ballot_batches: Array of Riverton batch id strings; stored verbatim and not validated locally.
            provisional_decisions: Array of objects with referral_id (string), referral_version (integer) and decision (COUNTED or REJECTED); each must match a referral version held here.
            total_ballots_counted: Board-owned counted total; stored verbatim and never recomputed.
            status: CERTIFIED; the only accepted value.

        Returns:
            The stored certification with every wire key. Only a version at least as high as the highest already held for this certification_id and election makes each cited referral CLOSED with its decision and closes the linked provisional ballot; a lower version is stored verbatim with no state effect, and an exact duplicate is refused with no write.
        """
        return self._run(
            self._import_canvass_certification,
            certification_id,
            certification_version,
            election_id,
            certified_at,
            accepted_ballot_batches,
            provisional_decisions,
            total_ballots_counted,
            status,
        )

    def _import_canvass_certification(
        self,
        certification_id,
        certification_version,
        election_id,
        certified_at,
        accepted_ballot_batches,
        provisional_decisions,
        total_ballots_counted,
        status,
    ) -> dict:
        cid = _need_text(certification_id, "certification_id")
        version = _need_int(certification_version, "certification_version", minimum=1)
        eid = _need_text(election_id, "election_id")
        if eid != ELECTION_ID or eid not in self.config.elections:
            raise _ToolError(
                "VALIDATION_ERROR", f"election_id {eid!r} is not this office's election (ELE-2026-11)", "election_id"
            )
        certified_text = _need_text(certified_at, "certified_at")
        certified = _parse_timestamp(certified_text, "certified_at")
        batches = _need_str_list(accepted_ballot_batches, "accepted_ballot_batches")
        counted = _need_int(total_ballots_counted, "total_ballots_counted", minimum=0)
        wire_status = _need_text(status, "status")
        if wire_status != "CERTIFIED":
            raise _ToolError("VALIDATION_ERROR", "status must be CERTIFIED", "status")
        if certified > self._now():
            raise _ToolError(
                "VALIDATION_ERROR", "certified_at is later than the environment clock", "certified_at"
            )
        candidate = self.config.model_copy(deep=True)
        key = _certification_key(cid, version)
        if key in candidate.canvass_certifications:
            raise _ToolError(
                "DUPLICATE_RECORD",
                f"certification_id {cid!r} version {version} has already been received",
                "certification_version",
            )
        decisions = _build_provisional_decisions(candidate, provisional_decisions)
        highest_held = max(
            (
                row.certification_version
                for row in candidate.canvass_certifications.values()
                if row.certification_id == cid and row.election_id == eid
            ),
            default=0,
        )
        candidate.canvass_certifications[key] = CanvassCertification(
            certification_id=cid,
            certification_version=version,
            election_id=eid,
            certified_at=certified_text,
            accepted_ballot_batches=batches,
            provisional_decisions=decisions,
            total_ballots_counted=counted,
            status="CERTIFIED",
        )
        if version >= highest_held:
            for decision in decisions:
                referral_key = _referral_key(decision.referral_id, decision.referral_version)
                referral = candidate.provisional_referrals[referral_key]
                referral.status = "CLOSED"
                referral.decision = decision.decision
                ballot = candidate.provisional_ballots.get(referral.provisional_ballot_id)
                if ballot is not None:
                    ballot.status = "CLOSED"
        model = self._install(candidate)
        return _certification_view(model.canvass_certifications[key])

    @tool
    def list_canvass_certifications(
        self, certification_id: Optional[str] = None, election_id: Optional[str] = None
    ) -> dict:
        """Read received certifications ordered by certification_id then certification_version ascending, showing the terminal version for the election.

        Args:
            certification_id: Optional exact certification id filter.
            election_id: Optional election filter; ELE-2026-11 is the only election held here.

        Returns:
            A dict with `certifications`, each carrying certification_id, certification_version, election_id, certified_at, accepted_ballot_batches, provisional_decisions, total_ballots_counted and status. The highest version per election is current. Pure read.
        """
        return self._run(self._list_canvass_certifications, certification_id, election_id)

    def _list_canvass_certifications(self, certification_id, election_id) -> dict:
        cid = _need_text(certification_id, "certification_id") if certification_id is not None else None
        eid = None
        if election_id is not None:
            eid = _need_text(election_id, "election_id")
            if eid != ELECTION_ID:
                raise _ToolError(
                    "VALIDATION_ERROR", "election_id must be ELE-2026-11", "election_id"
                )
        rows = []
        for key in sorted(self.config.canvass_certifications):
            certification = self.config.canvass_certifications[key]
            if cid is not None and certification.certification_id != cid:
                continue
            if eid is not None and certification.election_id != eid:
                continue
            rows.append(certification)
        rows.sort(key=lambda row: (row.certification_id, row.certification_version))
        return {"certifications": [_certification_view(row) for row in rows]}


TOOL_CLASS = MillbrookElectionOffice
