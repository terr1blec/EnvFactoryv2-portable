"""ClubRoster — Haywood Table's membership roster of record.

The secretary enrols members under stable person references, keeps each member's
declared dietary requirement codes, per-dinner USD budget ceiling and consented
contact channel, and issues numbered, immutable roster versions for a dinner date
that a dinner case pins for its headcount, requirement counts and per-head cap.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

REQUIREMENT_CODES: List[str] = ["vegetarian", "gluten_free", "tree_nut_allergy"]

AUTHORING_POLICY = {
    "seed": [
        "/members",
        "/dietary_requirements",
        "/budget_ceilings",
        "/contact_channels",
        "/consent_records",
        "/roster_versions",
        "/roster_version_lines",
        "/member_events",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/member_seq",
        "/requirement_seq",
        "/ceiling_seq",
        "/channel_seq",
        "/consent_seq",
        "/line_seq",
        "/event_seq",
    ],
    "collections": {
        "/members": {"key": "member_reference", "counter": "/member_seq"},
        "/dietary_requirements": {
            "key": "requirement_reference",
            "counter": "/requirement_seq",
        },
        "/budget_ceilings": {"key": "ceiling_reference", "counter": "/ceiling_seq"},
        "/contact_channels": {"key": "channel_reference", "counter": "/channel_seq"},
        "/consent_records": {
            "key": "consent_record_reference",
            "counter": "/consent_seq",
        },
        "/roster_versions": {"key": "version_reference"},
        "/roster_version_lines": {
            "key": "line_reference",
            "counter": "/line_seq",
        },
        "/member_events": {"key": "event_reference", "counter": "/event_seq"},
    },
}


def _money(value: str) -> Decimal:
    return Decimal(value)


def _fmt(amount: Decimal) -> str:
    return format(amount.quantize(Decimal("0.01")), "f")


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------


class Member(BaseModel):
    member_reference: str = Field(description="Stable identifier issued at enrolment.")
    first_name: str = Field(description="Given name.")
    last_name: str = Field(description="Family name.")
    display_name: str = Field(description="Name shown on roster lines and reads.")
    joined_on: str = Field(description="America/New_York local join date, YYYY-MM-DD.")
    membership_status: Literal["active", "inactive"] = Field(
        description="active | inactive."
    )
    membership_status_effective_at: str = Field(
        description="UTC instant the current status took effect."
    )
    membership_status_reason_code: Optional[
        Literal["dues_lapsed", "member_rejoined", "administrative_correction"]
    ] = Field(
        default=None, description="Reason for the current status; null at enrolment."
    )
    merged_into_member_reference: Optional[str] = Field(
        default=None, description="Survivor reference when this is a merged duplicate."
    )
    merged_at: Optional[str] = Field(
        default=None, description="UTC instant the duplicate was merged, or null."
    )
    enrolled_at: str = Field(description="UTC instant the member was enrolled.")


class DietaryRequirement(BaseModel):
    requirement_reference: str = Field(description="Stable row identifier, req_....")
    member_reference: str = Field(description="The member who declared the requirement.")
    requirement_code: Literal["vegetarian", "gluten_free", "tree_nut_allergy"] = Field(
        description="Roster requirement code; never a menu allergen code."
    )
    declared_on: str = Field(description="America/New_York declaration date YYYY-MM-DD.")
    source: Literal["member_self_declaration", "secretary_keyed"] = Field(
        description="How the declaration was captured."
    )
    record_status: Literal["recorded", "retracted"] = Field(
        description="recorded | retracted."
    )
    retraction_reason_code: Optional[
        Literal[
            "wrong_member",
            "wrong_code",
            "member_withdrew_declaration",
            "administrative_correction",
            "superseded_by_new_declaration",
        ]
    ] = Field(default=None, description="Reason when retracted, else null.")
    retracted_at: Optional[str] = Field(
        default=None, description="UTC instant of retraction, or null."
    )
    supersedes_requirement_reference: Optional[str] = Field(
        default=None, description="Prior live row for the same member and code, or null."
    )
    recorded_at: str = Field(description="UTC instant the row was created.")


class BudgetCeiling(BaseModel):
    ceiling_reference: str = Field(description="Stable row identifier, ceil_....")
    member_reference: str = Field(description="The member whose ceiling this is.")
    ceiling_usd: str = Field(description="USD amount with exactly two decimals.")
    effective_at: str = Field(description="UTC instant the ceiling takes effect.")
    recorded_at: str = Field(description="UTC instant the row was created.")
    reason_code: Literal["initial", "member_request", "annual_review", "correction"] = (
        Field(description="Why the ceiling was recorded.")
    )
    record_status: Literal["current", "superseded"] = Field(
        description="current | superseded."
    )
    supersedes_ceiling_reference: Optional[str] = Field(
        default=None, description="Prior current row this one replaced, or null."
    )


class ContactChannel(BaseModel):
    channel_reference: str = Field(description="Stable row identifier, ch_....")
    member_reference: str = Field(description="The member who owns this destination.")
    channel: Literal["email", "sms"] = Field(description="email | sms.")
    destination: str = Field(description="RFC 5322 addr-spec or E.164 number.")
    recorded_at: str = Field(description="UTC instant the row was created.")
    reason_code: Literal["initial", "member_update", "correction"] = Field(
        description="Why the destination was recorded."
    )
    record_status: Literal["current", "superseded"] = Field(
        description="current | superseded."
    )
    supersedes_channel_reference: Optional[str] = Field(
        default=None, description="Prior current row for the same channel, or null."
    )


class ConsentRecord(BaseModel):
    consent_record_reference: str = Field(description="Stable row identifier, con_....")
    member_reference: str = Field(description="The member the consent belongs to.")
    channel: Literal["email", "sms"] = Field(description="email | sms.")
    consented_destination: str = Field(
        description="Exact destination the consent was given for."
    )
    consent_source: Literal["member_written", "member_verbal", "member_portal"] = Field(
        description="How consent was captured."
    )
    evidence_reference: str = Field(description="Pointer to the evidence held by the club.")
    consent_recorded_at: str = Field(description="UTC instant consent was recorded.")
    record_status: Literal["granted", "withdrawn", "retracted"] = Field(
        description="granted | withdrawn | retracted."
    )
    withdrawn_at: Optional[str] = Field(
        default=None, description="UTC instant of withdrawal, or null."
    )
    withdrawn_reason_code: Optional[
        Literal["member_opt_out", "administrative_correction"]
    ] = Field(default=None, description="Reason when withdrawn, else null.")
    retracted_at: Optional[str] = Field(
        default=None, description="UTC instant of retraction, or null."
    )
    retraction_reason_code: Optional[
        Literal["wrong_member", "wrong_channel", "bad_evidence"]
    ] = Field(default=None, description="Reason when retracted, else null.")


class RosterVersion(BaseModel):
    version_reference: str = Field(description="rv_<dinner_date>-v<version_number>.")
    dinner_date: str = Field(description="America/New_York dinner date, YYYY-MM-DD.")
    version_number: int = Field(ge=1, description="1-based, monotonic per dinner date.")
    issued_at: str = Field(description="UTC instant the version was issued.")
    status: Literal["issued", "superseded", "voided"] = Field(
        description="issued | superseded | voided."
    )
    supersedes_version_reference: Optional[str] = Field(
        default=None, description="Prior issued version for the date, or null."
    )
    void_reason_code: Optional[
        Literal[
            "wrong_dinner_date",
            "wrong_attendance_set",
            "duplicate_headcount",
            "superseded_by_correction",
        ]
    ] = Field(default=None, description="Reason when voided, else null.")
    voided_at: Optional[str] = Field(
        default=None, description="UTC instant of voiding, or null."
    )
    headcount: int = Field(ge=0, description="Members snapshotted into this version.")
    requirement_counts: Dict[str, int] = Field(
        description="Member counts per requirement code."
    )
    lowest_per_head_ceiling_usd: str = Field(
        description="Minimum ceiling across the snapshot lines, USD two decimals."
    )
    note: Optional[str] = Field(default=None, description="Coordinator note, or null.")


class RosterVersionLine(BaseModel):
    line_reference: str = Field(description="Stable row identifier, line_....")
    version_reference: str = Field(description="The roster version this line belongs to.")
    member_reference: str = Field(description="The attending member's reference.")
    display_name: str = Field(description="Display name as at issue.")
    requirement_codes: List[str] = Field(
        description="Live requirement codes at issue in canonical order."
    )
    ceiling_usd: str = Field(description="Current ceiling at issue, USD two decimals.")
    membership_status_at_issue: Literal["active"] = Field(
        description="Always active, because issue refuses non-active members."
    )


class MemberEvent(BaseModel):
    event_reference: str = Field(description="Stable row identifier, evt_....")
    occurred_at: str = Field(description="UTC instant of the event.")
    actor: str = Field(description="Who performed the write.")
    subject_reference: str = Field(description="Reference of the affected record.")
    event_kind: str = Field(description="Kind of consequential write.")
    reason_code: Optional[str] = Field(default=None, description="Reason code, or null.")
    changed_fields: List[str] = Field(description="Fields the write changed.")


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="UTC instant the roster desk reads as now.",
    )
    member_seq: int = Field(default=0, description="Members issued.")
    requirement_seq: int = Field(default=0, description="Requirement rows issued.")
    ceiling_seq: int = Field(default=0, description="Ceiling rows issued.")
    channel_seq: int = Field(default=0, description="Channel rows issued.")
    consent_seq: int = Field(default=0, description="Consent rows issued.")
    line_seq: int = Field(default=0, description="Version line rows issued.")
    event_seq: int = Field(default=0, description="Audit events recorded.")
    members: Dict[str, Member] = Field(
        default_factory=dict, description="Members keyed by member_reference."
    )
    dietary_requirements: Dict[str, DietaryRequirement] = Field(
        default_factory=dict, description="Requirement rows keyed by reference."
    )
    budget_ceilings: Dict[str, BudgetCeiling] = Field(
        default_factory=dict, description="Ceiling rows keyed by reference."
    )
    contact_channels: Dict[str, ContactChannel] = Field(
        default_factory=dict, description="Channel rows keyed by reference."
    )
    consent_records: Dict[str, ConsentRecord] = Field(
        default_factory=dict, description="Consent rows keyed by reference."
    )
    roster_versions: Dict[str, RosterVersion] = Field(
        default_factory=dict, description="Roster versions keyed by reference."
    )
    roster_version_lines: Dict[str, RosterVersionLine] = Field(
        default_factory=dict, description="Snapshot lines keyed by line reference."
    )
    member_events: Dict[str, MemberEvent] = Field(
        default_factory=dict, description="Audit events keyed by reference."
    )


DATABASE_SCHEMA = [
    Member,
    DietaryRequirement,
    BudgetCeiling,
    ContactChannel,
    ConsentRecord,
    RosterVersion,
    RosterVersionLine,
    MemberEvent,
    MainModel,
]


# ---------------------------------------------------------------------------
# Opening fixtures: twelve active members for the Friday 24 July 2026 dinner.
# vegetarian x3, gluten_free x2, tree_nut_allergy x1 (one member holds both
# vegetarian and tree_nut_allergy); all ceilings >= 45.00, lowest exactly 45.00.
# ---------------------------------------------------------------------------

_OPENING_MEMBERS = [
    # (reference, first, last, display, joined_on, requirements, ceiling)
    ("mem_0001", "Ada", "Whitfield", "Ada Whitfield", "2023-04-14",
     ["vegetarian", "tree_nut_allergy"], "45.00"),
    ("mem_0002", "Dov", "Halberstam", "Dov Halberstam", "2023-06-02",
     ["gluten_free"], "48.00"),
    ("mem_0003", "Corinne", "Vasquez", "Corinne Vasquez", "2023-09-11",
     ["vegetarian"], "52.00"),
    ("mem_0004", "Marcus", "Bell", "Marcus Bell", "2024-01-19", [], "50.00"),
    ("mem_0005", "Nadia", "Okonjo", "Nadia Okonjo", "2024-03-08", [], "47.50"),
    ("mem_0006", "Greta", "Lindqvist", "Greta Lindqvist", "2024-05-24",
     ["gluten_free"], "45.00"),
    ("mem_0007", "Terrence", "Poole", "Terrence Poole", "2024-08-30", [], "60.00"),
    ("mem_0008", "Junie", "Marsh", "Junie Marsh", "2024-11-15",
     ["vegetarian"], "55.00"),
    ("mem_0009", "Wren", "Ashcombe", "Wren Ashcombe", "2025-02-07", [], "49.00"),
    ("mem_0010", "Silas", "Okafor", "Silas Okafor", "2025-04-25", [], "46.00"),
    ("mem_0011", "Priya", "Raman", "Priya Raman", "2025-09-12", [], "58.00"),
    ("mem_0012", "Hollis", "Trent", "Hollis Trent", "2026-02-20", [], "46.50"),
]

_OPENING_CHANNELS = {
    "mem_0001": ("email", "ada.whitfield@example.com"),
    "mem_0002": ("email", "dov.halberstam@example.com"),
    "mem_0003": ("sms", "+18285550143"),
    "mem_0004": ("email", "marcus.bell@example.com"),
    "mem_0005": ("email", "nadia.okonjo@example.com"),
    "mem_0006": ("sms", "+18285550199"),
    "mem_0007": ("email", "terrence.poole@example.com"),
    "mem_0008": ("email", "junie.marsh@example.com"),
    "mem_0009": ("email", "wren.ashcombe@example.com"),
    "mem_0010": ("sms", "+18285550176"),
    "mem_0011": ("email", "priya.raman@example.com"),
    "mem_0012": ("email", "hollis.trent@example.com"),
}


def _opening_state() -> dict:
    """Build the deterministic opening state described by the shared facts."""
    state: dict = {}
    base = MainModel()
    state.update(base.model_dump())

    members: Dict[str, dict] = {}
    requirements: Dict[str, dict] = {}
    ceilings: Dict[str, dict] = {}
    channels: Dict[str, dict] = {}
    consents: Dict[str, dict] = {}
    lines: Dict[str, dict] = {}
    events: Dict[str, dict] = {}

    req_seq = 0
    ceil_seq = 0
    ch_seq = 0
    con_seq = 0
    evt_seq = 0

    for index, (ref, first, last, display, joined, codes, ceiling) in enumerate(
        _OPENING_MEMBERS, start=1
    ):
        members[ref] = {
            "member_reference": ref,
            "first_name": first,
            "last_name": last,
            "display_name": display,
            "joined_on": joined,
            "membership_status": "active",
            "membership_status_effective_at": "2026-07-20T14:00:00+00:00",
            "membership_status_reason_code": None,
            "merged_into_member_reference": None,
            "merged_at": None,
            "enrolled_at": "2026-07-20T14:00:00+00:00",
        }
        for code in codes:
            req_seq += 1
            rref = "req_%04d" % req_seq
            requirements[rref] = {
                "requirement_reference": rref,
                "member_reference": ref,
                "requirement_code": code,
                "declared_on": joined,
                "source": "member_self_declaration",
                "record_status": "recorded",
                "retraction_reason_code": None,
                "retracted_at": None,
                "supersedes_requirement_reference": None,
                "recorded_at": "2026-07-20T14:00:00+00:00",
            }
        ceil_seq += 1
        cref = "ceil_%04d" % ceil_seq
        ceilings[cref] = {
            "ceiling_reference": cref,
            "member_reference": ref,
            "ceiling_usd": ceiling,
            "effective_at": "2026-07-20T14:00:00+00:00",
            "recorded_at": "2026-07-20T14:00:00+00:00",
            "reason_code": "annual_review",
            "record_status": "current",
            "supersedes_ceiling_reference": None,
        }
        channel, destination = _OPENING_CHANNELS[ref]
        ch_seq += 1
        chref = "ch_%04d" % ch_seq
        channels[chref] = {
            "channel_reference": chref,
            "member_reference": ref,
            "channel": channel,
            "destination": destination,
            "recorded_at": "2026-07-20T14:00:00+00:00",
            "reason_code": "initial",
            "record_status": "current",
            "supersedes_channel_reference": None,
        }
        con_seq += 1
        conref = "con_%04d" % con_seq
        consents[conref] = {
            "consent_record_reference": conref,
            "member_reference": ref,
            "channel": channel,
            "consented_destination": destination,
            "consent_source": "member_written",
            "evidence_reference": "signed consent form %s" % joined,
            "consent_recorded_at": "2026-07-20T14:00:00+00:00",
            "record_status": "granted",
            "withdrawn_at": None,
            "withdrawn_reason_code": None,
            "retracted_at": None,
            "retraction_reason_code": None,
        }

    # One issued roster version for the Friday 24 July 2026 dinner.
    line_seq = 0
    attending = [m[0] for m in _OPENING_MEMBERS]
    counts = {"vegetarian": 0, "gluten_free": 0, "tree_nut_allergy": 0}
    lowest = None
    for ref in attending:
        member = members[ref]
        codes = [
            r["requirement_code"]
            for r in requirements.values()
            if r["member_reference"] == ref and r["record_status"] == "recorded"
        ]
        ordered = [c for c in REQUIREMENT_CODES if c in codes]
        for code in ordered:
            counts[code] += 1
        ceiling = next(
            c["ceiling_usd"]
            for c in ceilings.values()
            if c["member_reference"] == ref and c["record_status"] == "current"
        )
        amount = _money(ceiling)
        if lowest is None or amount < lowest:
            lowest = amount
        line_seq += 1
        lref = "line_%04d" % line_seq
        lines[lref] = {
            "line_reference": lref,
            "version_reference": "rv_2026-07-24-v1",
            "member_reference": ref,
            "display_name": member["display_name"],
            "requirement_codes": ordered,
            "ceiling_usd": ceiling,
            "membership_status_at_issue": "active",
        }

    versions = {
        "rv_2026-07-24-v1": {
            "version_reference": "rv_2026-07-24-v1",
            "dinner_date": "2026-07-24",
            "version_number": 1,
            "issued_at": "2026-07-20T13:30:00+00:00",
            "status": "issued",
            "supersedes_version_reference": None,
            "void_reason_code": None,
            "voided_at": None,
            "headcount": len(attending),
            "requirement_counts": counts,
            "lowest_per_head_ceiling_usd": _fmt(lowest),
            "note": "Roster for the Friday 24 July 2026 dinner.",
        }
    }

    evt_seq += 1
    events["evt_%04d" % evt_seq] = {
        "event_reference": "evt_%04d" % evt_seq,
        "occurred_at": "2026-07-20T13:30:00+00:00",
        "actor": "membership_secretary",
        "subject_reference": "rv_2026-07-24-v1",
        "event_kind": "roster_version_issued",
        "reason_code": None,
        "changed_fields": ["status", "headcount", "requirement_counts"],
    }

    state.update(
        {
            "member_seq": len(members),
            "requirement_seq": req_seq,
            "ceiling_seq": ceil_seq,
            "channel_seq": ch_seq,
            "consent_seq": con_seq,
            "line_seq": line_seq,
            "event_seq": evt_seq,
            "members": members,
            "dietary_requirements": requirements,
            "budget_ceilings": ceilings,
            "contact_channels": channels,
            "consent_records": consents,
            "roster_versions": versions,
            "roster_version_lines": lines,
            "member_events": events,
        }
    )
    return state


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$")
_E164_RE = re.compile(r"^\+[0-9]{8,15}$")
_AMOUNT_RE = re.compile(r"^(0|[1-9][0-9]*)\.[0-9]{2}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _ny_date(instant: str) -> str:
    """America/New_York calendar date of a UTC instant, as YYYY-MM-DD."""
    from datetime import datetime, timedelta, timezone

    try:
        moment = datetime.fromisoformat(instant)
    except ValueError:
        moment = datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    try:
        from zoneinfo import ZoneInfo

        local = moment.astimezone(ZoneInfo("America/New_York"))
        return local.date().isoformat()
    except Exception:
        utc = moment.astimezone(timezone.utc)
        year = utc.year
        march = datetime(year, 3, 8, 7, tzinfo=timezone.utc)
        while march.weekday() != 6:
            march += timedelta(days=1)
        november = datetime(year, 11, 1, 6, tzinfo=timezone.utc)
        while november.weekday() != 6:
            november += timedelta(days=1)
        offset = -4 if march <= utc < november else -5
        return (utc + timedelta(hours=offset)).date().isoformat()


def _valid_date(value: str) -> bool:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return False
    from datetime import date

    try:
        parsed = date(int(value[0:4]), int(value[5:7]), int(value[8:10]))
    except ValueError:
        return False
    return parsed.isoformat() == value


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance writes."""
    members = after.get("members", {}) or {}
    for ref, member in members.items():
        if member.get("member_reference") != ref:
            raise ValueError(
                "member %s: member_reference must equal the collection key %s." % (ref, ref)
            )
        if not _valid_date(member.get("joined_on", "")):
            raise ValueError(
                "member %s: joined_on %r must be a YYYY-MM-DD calendar date."
                % (ref, member.get("joined_on"))
            )
        survivor = member.get("merged_into_member_reference")
        if survivor is not None and survivor not in members:
            raise ValueError(
                "member %s: merged_into_member_reference %r must name an existing member."
                % (ref, survivor)
            )
        if survivor == ref:
            raise ValueError("member %s: a member cannot merge into itself." % ref)

    requirements = after.get("dietary_requirements", {}) or {}
    for ref, row in requirements.items():
        if row.get("requirement_reference") != ref:
            raise ValueError(
                "requirement %s: requirement_reference must equal the collection key." % ref
            )
        if row.get("member_reference") not in members:
            raise ValueError(
                "requirement %s: member_reference %r is not a member."
                % (ref, row.get("member_reference"))
            )
        if row.get("requirement_code") not in REQUIREMENT_CODES:
            raise ValueError(
                "requirement %s: requirement_code %r must be one of %s."
                % (ref, row.get("requirement_code"), ", ".join(REQUIREMENT_CODES))
            )

    ceilings = after.get("budget_ceilings", {}) or {}
    for ref, row in ceilings.items():
        if row.get("ceiling_reference") != ref:
            raise ValueError(
                "ceiling %s: ceiling_reference must equal the collection key." % ref
            )
        if row.get("member_reference") not in members:
            raise ValueError(
                "ceiling %s: member_reference %r is not a member."
                % (ref, row.get("member_reference"))
            )
        try:
            amount = Decimal(str(row.get("ceiling_usd")))
        except (InvalidOperation, TypeError):
            raise ValueError("ceiling %s: ceiling_usd must be a USD decimal." % ref)
        if amount <= 0 or amount != amount.quantize(Decimal("0.01")):
            raise ValueError(
                "ceiling %s: ceiling_usd %r must be greater than 0.00 with two decimals."
                % (ref, row.get("ceiling_usd"))
            )

    channels = after.get("contact_channels", {}) or {}
    for ref, row in channels.items():
        if row.get("channel_reference") != ref:
            raise ValueError(
                "channel %s: channel_reference must equal the collection key." % ref
            )
        if row.get("member_reference") not in members:
            raise ValueError(
                "channel %s: member_reference %r is not a member."
                % (ref, row.get("member_reference"))
            )

    consents = after.get("consent_records", {}) or {}
    for ref, row in consents.items():
        if row.get("consent_record_reference") != ref:
            raise ValueError(
                "consent %s: consent_record_reference must equal the collection key." % ref
            )
        if row.get("member_reference") not in members:
            raise ValueError(
                "consent %s: member_reference %r is not a member."
                % (ref, row.get("member_reference"))
            )

    versions = after.get("roster_versions", {}) or {}
    issued_per_date: Dict[str, str] = {}
    for ref, row in versions.items():
        if row.get("version_reference") != ref:
            raise ValueError(
                "version %s: version_reference must equal the collection key." % ref
            )
        if not _valid_date(row.get("dinner_date", "")):
            raise ValueError(
                "version %s: dinner_date %r must be a YYYY-MM-DD calendar date."
                % (ref, row.get("dinner_date"))
            )
        if row.get("status") == "issued":
            date = row.get("dinner_date")
            if date in issued_per_date:
                raise ValueError(
                    "version %s: %s already has an issued version %s; only one issued "
                    "version per dinner date is allowed." % (ref, date, issued_per_date[date])
                )
            issued_per_date[date] = ref

    lines = after.get("roster_version_lines", {}) or {}
    for ref, row in lines.items():
        if row.get("line_reference") != ref:
            raise ValueError(
                "line %s: line_reference must equal the collection key." % ref
            )
        if row.get("version_reference") not in versions:
            raise ValueError(
                "line %s: version_reference %r is not a roster version."
                % (ref, row.get("version_reference"))
            )
        for code in row.get("requirement_codes", []) or []:
            if code not in REQUIREMENT_CODES:
                raise ValueError(
                    "line %s: requirement code %r must be one of %s."
                    % (ref, code, ", ".join(REQUIREMENT_CODES))
                )


class ClubRoster:
    """Haywood Table's membership roster of record."""

    def __init__(self, config: dict) -> None:
        if not config:
            config = _opening_state()
        self.config = MainModel(**config)

    # -- helpers ----------------------------------------------------------
    def _reference_taken(self, candidate: str) -> bool:
        for table in (
            self.config.members,
            self.config.dietary_requirements,
            self.config.budget_ceilings,
            self.config.contact_channels,
            self.config.consent_records,
            self.config.roster_versions,
            self.config.roster_version_lines,
            self.config.member_events,
        ):
            if candidate in table:
                return True
        return False

    def _next(self, kind: str) -> str:
        field = "%s_seq" % kind
        prefixes = {
            "member": "mem_",
            "requirement": "req_",
            "ceiling": "ceil_",
            "channel": "ch_",
            "consent": "con_",
            "line": "line_",
            "event": "evt_",
        }
        while True:
            value = getattr(self.config, field) + 1
            setattr(self.config, field, value)
            candidate = "%s%0*d" % (prefixes[kind], 4, value)
            if not self._reference_taken(candidate):
                return candidate

    def _member_or_error(self, reference: str):
        member = self.config.members.get(reference)
        if member is None:
            return None, _err(
                "member_not_found",
                "No member %s exists." % reference,
                "member_reference",
            )
        return member, None

    def _editable_member(self, reference: str):
        member, error = self._member_or_error(reference)
        if error is not None:
            return None, error
        if member.merged_into_member_reference is not None:
            return None, _err(
                "member_merged",
                "%s was merged into %s and cannot be edited; edit the survivor."
                % (reference, member.merged_into_member_reference),
                "member_reference",
            )
        return member, None

    def _live_requirement_rows(self, reference: str) -> List[DietaryRequirement]:
        return [
            row
            for row in self.config.dietary_requirements.values()
            if row.member_reference == reference and row.record_status == "recorded"
        ]

    def _live_requirement_codes(self, reference: str) -> List[str]:
        codes = {row.requirement_code for row in self._live_requirement_rows(reference)}
        return [code for code in REQUIREMENT_CODES if code in codes]

    def _current_ceiling(self, reference: str) -> Optional[BudgetCeiling]:
        for row in self.config.budget_ceilings.values():
            if row.member_reference == reference and row.record_status == "current":
                return row
        return None

    def _current_channel(self, reference: str, channel: str) -> Optional[ContactChannel]:
        for row in self.config.contact_channels.values():
            if (
                row.member_reference == reference
                and row.channel == channel
                and row.record_status == "current"
            ):
                return row
        return None

    def _channel_standing(self, reference: str) -> List[dict]:
        standing: List[dict] = []
        for channel in ("email", "sms"):
            row = self._current_channel(reference, channel)
            if row is None:
                continue
            matching = [
                consent
                for consent in self.config.consent_records.values()
                if consent.member_reference == reference
                and consent.channel == channel
                and consent.consented_destination == row.destination
            ]
            if any(c.record_status == "granted" for c in matching):
                status = "consented"
            elif any(c.record_status == "withdrawn" for c in matching):
                status = "withdrawn"
            else:
                status = "no_consent"
            standing.append(
                {
                    "channel": channel,
                    "destination": row.destination,
                    "consent_standing": status,
                }
            )
        return standing

    def _reachable_channels(self, reference: str) -> List[str]:
        return [
            item["channel"]
            for item in self._channel_standing(reference)
            if item["consent_standing"] == "consented"
        ]

    def _event(
        self,
        subject: str,
        kind: str,
        reason: Optional[str],
        changed: List[str],
        actor: str = "membership_secretary",
    ) -> None:
        reference = self._next("event")
        self.config.member_events[reference] = MemberEvent(
            event_reference=reference,
            occurred_at=self.config.current_time,
            actor=actor,
            subject_reference=subject,
            event_kind=kind,
            reason_code=reason,
            changed_fields=changed,
        )

    def _member_payload(self, member: Member, expand_history: bool) -> dict:
        ref = member.member_reference
        payload: dict = {
            "member_reference": member.member_reference,
            "first_name": member.first_name,
            "last_name": member.last_name,
            "display_name": member.display_name,
            "joined_on": member.joined_on,
            "membership_status": member.membership_status,
            "membership_status_effective_at": member.membership_status_effective_at,
            "membership_status_reason_code": member.membership_status_reason_code,
            "merged_into_member_reference": member.merged_into_member_reference,
            "merged_at": member.merged_at,
        }
        survivor_summary = None
        if member.merged_into_member_reference is not None:
            survivor = self.config.members.get(member.merged_into_member_reference)
            if survivor is not None:
                survivor_summary = {
                    "member_reference": survivor.member_reference,
                    "display_name": survivor.display_name,
                    "membership_status": survivor.membership_status,
                }
        if expand_history:
            payload["survivor_summary"] = survivor_summary
            payload["live_requirement_codes"] = self._live_requirement_codes(ref)
            current = self._current_ceiling(ref)
            payload["current_ceiling_usd"] = current.ceiling_usd if current else None
            payload["dietary_requirements"] = [
                {
                    "requirement_reference": row.requirement_reference,
                    "requirement_code": row.requirement_code,
                    "declared_on": row.declared_on,
                    "source": row.source,
                    "record_status": row.record_status,
                    "retraction_reason_code": row.retraction_reason_code,
                    "retracted_at": row.retracted_at,
                    "supersedes_requirement_reference": (
                        row.supersedes_requirement_reference
                    ),
                    "recorded_at": row.recorded_at,
                }
                for row in self.config.dietary_requirements.values()
                if row.member_reference == ref
            ]
            ceilings = [
                row
                for row in self.config.budget_ceilings.values()
                if row.member_reference == ref
            ]
            ceilings.sort(key=lambda r: r.ceiling_reference, reverse=True)
            payload["budget_ceilings"] = [
                {
                    "ceiling_reference": row.ceiling_reference,
                    "ceiling_usd": row.ceiling_usd,
                    "effective_at": row.effective_at,
                    "recorded_at": row.recorded_at,
                    "reason_code": row.reason_code,
                    "record_status": row.record_status,
                    "supersedes_ceiling_reference": row.supersedes_ceiling_reference,
                }
                for row in ceilings
            ]
            payload["contact_channels"] = [
                {
                    "channel_reference": row.channel_reference,
                    "channel": row.channel,
                    "destination": row.destination,
                    "recorded_at": row.recorded_at,
                    "reason_code": row.reason_code,
                    "record_status": row.record_status,
                    "supersedes_channel_reference": row.supersedes_channel_reference,
                }
                for row in self.config.contact_channels.values()
                if row.member_reference == ref
            ]
            payload["consent_records"] = [
                {
                    "consent_record_reference": row.consent_record_reference,
                    "channel": row.channel,
                    "consented_destination": row.consented_destination,
                    "consent_source": row.consent_source,
                    "evidence_reference": row.evidence_reference,
                    "consent_recorded_at": row.consent_recorded_at,
                    "record_status": row.record_status,
                    "withdrawn_at": row.withdrawn_at,
                    "withdrawn_reason_code": row.withdrawn_reason_code,
                    "retracted_at": row.retracted_at,
                    "retraction_reason_code": row.retraction_reason_code,
                }
                for row in self.config.consent_records.values()
                if row.member_reference == ref
            ]
            payload["reachable_channels"] = self._reachable_channels(ref)
            payload["channel_standing"] = self._channel_standing(ref)
        else:
            payload["dietary_requirements"] = [
                {
                    "requirement_reference": row.requirement_reference,
                    "requirement_code": row.requirement_code,
                    "record_status": row.record_status,
                }
                for row in self.config.dietary_requirements.values()
                if row.member_reference == ref and row.record_status == "recorded"
            ]
            current = self._current_ceiling(ref)
            payload["budget_ceilings"] = (
                [
                    {
                        "ceiling_reference": current.ceiling_reference,
                        "ceiling_usd": current.ceiling_usd,
                        "record_status": current.record_status,
                    }
                ]
                if current
                else []
            )
            payload["contact_channels"] = [
                {
                    "channel_reference": row.channel_reference,
                    "channel": row.channel,
                    "destination": row.destination,
                    "record_status": row.record_status,
                    "consent_standing": next(
                        (
                            item["consent_standing"]
                            for item in self._channel_standing(ref)
                            if item["channel"] == row.channel
                        ),
                        "no_consent",
                    ),
                }
                for row in self.config.contact_channels.values()
                if row.member_reference == ref and row.record_status == "current"
            ]
            payload["consent_records"] = [
                {
                    "consent_record_reference": row.consent_record_reference,
                    "channel": row.channel,
                    "consented_destination": row.consented_destination,
                    "record_status": row.record_status,
                }
                for row in self.config.consent_records.values()
                if row.member_reference == ref
            ]
            payload["reachable_channels"] = self._reachable_channels(ref)
        return payload

    # -- member identity --------------------------------------------------

    @tool
    def enrol_member(
        self,
        first_name: str,
        last_name: str,
        display_name: Optional[str] = None,
        joined_on: Optional[str] = None,
    ) -> dict:
        """Enrols one person and issues the stable member reference a dinner case cites.

        Args:
            first_name: Given name; required and must not be blank.
            last_name: Family name; required and must not be blank.
            display_name: Name shown on roster lines; omit to use '<first_name> <last_name>'.
            joined_on: America/New_York join date, YYYY-MM-DD, not later than today's
                local date; omit for today.

        Returns:
            The new member object with membership_status active and empty requirement,
            ceiling, channel and consent collections; the member still needs a budget
            ceiling before a roster version can include them.
        """
        checks = (("first_name", first_name), ("last_name", last_name))
        for field, value in checks:
            if not isinstance(value, str) or not value.strip():
                return _err("invalid_argument", "%s must not be blank." % field, field)
        if display_name is not None:
            if not isinstance(display_name, str) or not display_name.strip():
                return _err(
                    "invalid_argument",
                    "display_name must not be blank when supplied.",
                    "display_name",
                )
            shown = display_name
        else:
            shown = "%s %s" % (first_name, last_name)
        today = _ny_date(self.config.current_time)
        if joined_on is None:
            join_date = today
        else:
            if not isinstance(joined_on, str) or not _valid_date(joined_on):
                return _err(
                    "invalid_joined_on",
                    "joined_on must be an America/New_York calendar date in YYYY-MM-DD "
                    "form, e.g. 2026-07-20.",
                    "joined_on",
                )
            if joined_on > today:
                return _err(
                    "invalid_joined_on",
                    "joined_on must be a YYYY-MM-DD date not later than %s." % today,
                    "joined_on",
                )
            join_date = joined_on

        reference = self._next("member")
        member = Member(
            member_reference=reference,
            first_name=first_name,
            last_name=last_name,
            display_name=shown,
            joined_on=join_date,
            membership_status="active",
            membership_status_effective_at=self.config.current_time,
            membership_status_reason_code=None,
            merged_into_member_reference=None,
            merged_at=None,
            enrolled_at=self.config.current_time,
        )
        self.config.members[reference] = member
        self._event(reference, "member_enrolled", None, ["membership_status"])
        return self._member_payload(member, expand_history=False)

    @tool
    def update_member_identity(
        self,
        member_reference: str,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        display_name: Optional[str] = None,
        joined_on: Optional[str] = None,
    ) -> dict:
        """Corrects a member's name or join date without touching any other fact.

        Requirements, ceilings, destinations, consent and every already-issued roster
        version keep their values; display_name is never re-derived, so send it
        explicitly to change it.

        Args:
            member_reference: Member to correct, from enrol_member, list_members or get_member.
            first_name: Corrected given name; omit to keep the current value.
            last_name: Corrected family name; omit to keep the current value.
            display_name: Corrected display name; omit to keep the current value.
            joined_on: Corrected America/New_York join date, YYYY-MM-DD, not later than
                today's local date; omit to keep it.

        Returns:
            The corrected member object with current facts plus its requirement, ceiling,
            channel and consent rows and reachable_channels.
        """
        member, error = self._editable_member(member_reference)
        if error is not None:
            return error
        updates: Dict[str, str] = {}
        for field, value in (
            ("first_name", first_name),
            ("last_name", last_name),
            ("display_name", display_name),
        ):
            if value is None:
                continue
            if not isinstance(value, str) or not value.strip():
                return _err("invalid_argument", "%s must not be blank." % field, field)
            updates[field] = value
        if joined_on is not None:
            if not isinstance(joined_on, str) or not _valid_date(joined_on):
                return _err(
                    "invalid_joined_on",
                    "joined_on must be an America/New_York calendar date in YYYY-MM-DD "
                    "form, e.g. 2026-07-20.",
                    "joined_on",
                )
            today = _ny_date(self.config.current_time)
            if joined_on > today:
                return _err(
                    "invalid_joined_on",
                    "joined_on must be a YYYY-MM-DD date not later than %s." % today,
                    "joined_on",
                )
            updates["joined_on"] = joined_on
        if not updates:
            return _err(
                "no_fields_to_update",
                "Supply at least one of first_name, last_name, display_name or joined_on.",
                "member_reference",
            )
        candidate = member.model_copy(update=updates)
        Member.model_validate(candidate.model_dump())
        for field, value in updates.items():
            setattr(member, field, value)
        self._event(
            member_reference,
            "member_identity_corrected",
            None,
            sorted(updates.keys()),
        )
        return self._member_payload(member, expand_history=False)

    @tool
    def set_membership_status(
        self,
        member_reference: str,
        membership_status: Literal["active", "inactive"],
        reason_code: Literal[
            "dues_lapsed", "member_rejoined", "administrative_correction"
        ],
    ) -> dict:
        """Sets whether a member is active or inactive for future roster versions.

        Issued versions keep their snapshotted membership status; an inactive member is
        refused by issue_roster_version until reactivated.

        Args:
            member_reference: Member whose standing changes, e.g. mem_0007.
            membership_status: New standing, active or inactive.
            reason_code: dues_lapsed, member_rejoined or administrative_correction.

        Returns:
            The member object with the new status, its effective instant and the reason.
        """
        member, error = self._editable_member(member_reference)
        if error is not None:
            return error
        allowed_status = ("active", "inactive")
        if membership_status not in allowed_status:
            return _err(
                "invalid_argument",
                "membership_status must be active or inactive.",
                "membership_status",
            )
        allowed_reason = ("dues_lapsed", "member_rejoined", "administrative_correction")
        if reason_code not in allowed_reason:
            return _err(
                "invalid_argument",
                "reason_code must be dues_lapsed, member_rejoined or "
                "administrative_correction.",
                "reason_code",
            )
        if (
            member.membership_status == membership_status
            and member.membership_status_reason_code == reason_code
        ):
            return _err(
                "status_unchanged",
                "%s is already %s with reason %s."
                % (member_reference, membership_status, reason_code),
                "membership_status",
            )
        member.membership_status = membership_status
        member.membership_status_effective_at = self.config.current_time
        member.membership_status_reason_code = reason_code
        self._event(
            member_reference,
            "membership_status_changed",
            reason_code,
            ["membership_status", "membership_status_effective_at"],
        )
        return self._member_payload(member, expand_history=False)

    @tool
    def merge_members(
        self,
        duplicate_member_reference: str,
        survivor_member_reference: str,
    ) -> dict:
        """Merges a duplicate identity into a survivor so only the survivor governs.

        The duplicate still resolves for reads; its requirement, ceiling, channel and
        consent rows stay readable but no longer govern, and an issued version that
        counted both is repaired by issuing a new version.

        Args:
            duplicate_member_reference: The duplicate that stops governing, e.g. mem_0009.
            survivor_member_reference: The member that keeps governing, e.g. mem_0003.

        Returns:
            The survivor object and the merged duplicate summary with
            merged_into_member_reference and merged_at.
        """
        if duplicate_member_reference == survivor_member_reference:
            return _err(
                "same_member",
                "duplicate_member_reference and survivor_member_reference must differ.",
                "survivor_member_reference",
            )
        duplicate, error = self._member_or_error(duplicate_member_reference)
        if error is not None:
            return error
        survivor, error = self._member_or_error(survivor_member_reference)
        if error is not None:
            return error
        if duplicate.merged_into_member_reference is not None:
            return _err(
                "member_merged",
                "%s was already merged into %s."
                % (duplicate_member_reference, duplicate.merged_into_member_reference),
                "duplicate_member_reference",
            )
        if survivor.merged_into_member_reference is not None:
            return _err(
                "member_merged",
                "%s is itself merged into %s and cannot be a survivor."
                % (survivor_member_reference, survivor.merged_into_member_reference),
                "survivor_member_reference",
            )
        duplicate.merged_into_member_reference = survivor_member_reference
        duplicate.merged_at = self.config.current_time
        self._event(
            duplicate_member_reference,
            "member_merged",
            None,
            ["merged_into_member_reference", "merged_at"],
        )
        return {
            "survivor": self._member_payload(survivor, expand_history=False),
            "merged_duplicate": self._member_payload(duplicate, expand_history=False),
        }

    @tool
    def split_member(
        self,
        merged_member_reference: str,
        reason_code: Literal["wrong_merge", "administrative_correction"],
    ) -> dict:
        """Clears a wrong merge so two identities govern separately again.

        Issued versions are never edited; a version that counted only the survivor needs
        a new issue_roster_version to include the restored member.

        Args:
            merged_member_reference: The duplicate currently carrying a redirect, e.g. mem_0009.
            reason_code: wrong_merge or administrative_correction.

        Returns:
            The restored member object and the former survivor object, each with its own
            requirement, ceiling, channel and consent rows untouched.
        """
        member, error = self._member_or_error(merged_member_reference)
        if error is not None:
            return error
        if member.merged_into_member_reference is None:
            return _err(
                "member_not_merged",
                "%s is not a merged duplicate." % merged_member_reference,
                "merged_member_reference",
            )
        allowed_reason = ("wrong_merge", "administrative_correction")
        if reason_code not in allowed_reason:
            return _err(
                "invalid_argument",
                "reason_code must be wrong_merge or administrative_correction.",
                "reason_code",
            )
        former_survivor_reference = member.merged_into_member_reference
        member.merged_into_member_reference = None
        member.merged_at = None
        self._event(
            merged_member_reference,
            "member_split",
            reason_code,
            ["merged_into_member_reference", "merged_at"],
        )
        survivor = self.config.members.get(former_survivor_reference)
        return {
            "restored_member": self._member_payload(member, expand_history=False),
            "former_survivor": (
                self._member_payload(survivor, expand_history=False)
                if survivor is not None
                else None
            ),
        }

    # -- declared requirements --------------------------------------------

    @tool
    def record_dietary_requirement(
        self,
        member_reference: str,
        requirement_code: Literal["vegetarian", "gluten_free", "tree_nut_allergy"],
        declared_on: Optional[str] = None,
        source: Literal["member_self_declaration", "secretary_keyed"] = (
            "member_self_declaration"
        ),
    ) -> dict:
        """Records one declared requirement code, replacing any prior live row for it.

        Only the roster's own codes are accepted; a menu allergen code is refused and
        nothing is stored. Other codes the member holds are untouched.

        Args:
            member_reference: Member declaring the requirement, e.g. mem_0002.
            requirement_code: vegetarian, gluten_free or tree_nut_allergy.
            declared_on: America/New_York declaration date, YYYY-MM-DD, not later than
                today's local date; omit for today.
            source: member_self_declaration (default) or secretary_keyed.

        Returns:
            The new requirement row plus member_live_requirement_codes in canonical order.
            Issued versions keep their snapshotted codes until a new version is issued.
        """
        member, error = self._editable_member(member_reference)
        if error is not None:
            return error
        if requirement_code not in REQUIREMENT_CODES:
            return _err(
                "invalid_requirement_code",
                "requirement_code must be one of vegetarian, gluten_free, "
                "tree_nut_allergy; menu allergen codes such as gluten, dairy or "
                "tree_nut are not roster codes.",
                "requirement_code",
            )
        if source not in ("member_self_declaration", "secretary_keyed"):
            return _err(
                "invalid_argument",
                "source must be member_self_declaration or secretary_keyed.",
                "source",
            )
        today = _ny_date(self.config.current_time)
        if declared_on is None:
            declaration_date = today
        else:
            if not isinstance(declared_on, str) or not _valid_date(declared_on):
                return _err(
                    "invalid_declared_on",
                    "declared_on must be an America/New_York calendar date in YYYY-MM-DD "
                    "form, e.g. 2026-07-20.",
                    "declared_on",
                )
            if declared_on > today:
                return _err(
                    "invalid_declared_on",
                    "declared_on must be a YYYY-MM-DD date not later than %s." % today,
                    "declared_on",
                )
            declaration_date = declared_on

        prior = [
            row
            for row in self._live_requirement_rows(member_reference)
            if row.requirement_code == requirement_code
        ]
        reference = self._next("requirement")
        row = DietaryRequirement(
            requirement_reference=reference,
            member_reference=member_reference,
            requirement_code=requirement_code,
            declared_on=declaration_date,
            source=source,
            record_status="recorded",
            retraction_reason_code=None,
            retracted_at=None,
            supersedes_requirement_reference=(prior[0].requirement_reference if prior else None),
            recorded_at=self.config.current_time,
        )
        for old in prior:
            old.record_status = "retracted"
            old.retraction_reason_code = "superseded_by_new_declaration"
            old.retracted_at = self.config.current_time
        self.config.dietary_requirements[reference] = row
        self._event(
            reference,
            "dietary_requirement_recorded",
            None,
            ["requirement_code", "record_status"],
        )
        payload = row.model_dump()
        payload["member_live_requirement_codes"] = self._live_requirement_codes(
            member_reference
        )
        return payload

    @tool
    def retract_dietary_requirement(
        self,
        requirement_reference: str,
        reason_code: Literal[
            "wrong_member",
            "wrong_code",
            "member_withdrew_declaration",
            "administrative_correction",
        ],
    ) -> dict:
        """Retires a requirement row recorded in error, keeping the row readable.

        Args:
            requirement_reference: The row to retract, e.g. req_0019; from get_member.
            reason_code: wrong_member, wrong_code, member_withdrew_declaration or
                administrative_correction.

        Returns:
            The retracted row plus the member's remaining member_live_requirement_codes.
            Issued versions keep their snapshotted codes.
        """
        row = self.config.dietary_requirements.get(requirement_reference)
        if row is None:
            return _err(
                "requirement_not_found",
                "No requirement row %s exists." % requirement_reference,
                "requirement_reference",
            )
        allowed_reason = (
            "wrong_member",
            "wrong_code",
            "member_withdrew_declaration",
            "administrative_correction",
        )
        if reason_code not in allowed_reason:
            return _err(
                "invalid_argument",
                "reason_code must be wrong_member, wrong_code, "
                "member_withdrew_declaration or administrative_correction.",
                "reason_code",
            )
        if row.record_status == "retracted":
            return _err(
                "requirement_already_retracted",
                "%s is already retracted." % requirement_reference,
                "requirement_reference",
            )
        row.record_status = "retracted"
        row.retraction_reason_code = reason_code
        row.retracted_at = self.config.current_time
        self._event(
            requirement_reference,
            "dietary_requirement_retracted",
            reason_code,
            ["record_status", "retraction_reason_code"],
        )
        return {
            "requirement_reference": row.requirement_reference,
            "member_reference": row.member_reference,
            "requirement_code": row.requirement_code,
            "record_status": row.record_status,
            "retraction_reason_code": row.retraction_reason_code,
            "retracted_at": row.retracted_at,
            "member_live_requirement_codes": self._live_requirement_codes(
                row.member_reference
            ),
        }

    # -- budget ceilings --------------------------------------------------

    @tool
    def record_budget_ceiling(
        self,
        member_reference: str,
        ceiling_usd: str,
        reason_code: Literal["initial", "member_request", "annual_review", "correction"],
    ) -> dict:
        """Sets a member's per-dinner USD ceiling, superseding the prior value.

        Args:
            member_reference: Member whose ceiling is being set, e.g. mem_0001.
            ceiling_usd: USD decimal string with exactly two places, greater than '0.00',
                e.g. '45.00'; a number, zero, negative or extra-decimal amount is refused.
            reason_code: initial, member_request, annual_review or correction.

        Returns:
            The new ceiling row plus member_current_ceiling_usd. Issued versions keep
            their snapshotted ceiling; a member with no current ceiling blocks issuing.
        """
        member, error = self._editable_member(member_reference)
        if error is not None:
            return error
        allowed_reason = ("initial", "member_request", "annual_review", "correction")
        if reason_code not in allowed_reason:
            return _err(
                "invalid_argument",
                "reason_code must be initial, member_request, annual_review or correction.",
                "reason_code",
            )
        amount_text = ceiling_usd if isinstance(ceiling_usd, str) else None
        if amount_text is None or not _AMOUNT_RE.match(amount_text):
            return _err(
                "invalid_amount",
                "ceiling_usd must be a USD amount with exactly two decimals greater than "
                "0.00, e.g. '45.00'.",
                "ceiling_usd",
            )
        amount = _money(amount_text)
        if amount <= 0:
            return _err(
                "invalid_amount",
                "ceiling_usd must be a USD amount with exactly two decimals greater than "
                "0.00, e.g. '45.00'.",
                "ceiling_usd",
            )
        prior = self._current_ceiling(member_reference)
        reference = self._next("ceiling")
        row = BudgetCeiling(
            ceiling_reference=reference,
            member_reference=member_reference,
            ceiling_usd=_fmt(amount),
            effective_at=self.config.current_time,
            recorded_at=self.config.current_time,
            reason_code=reason_code,
            record_status="current",
            supersedes_ceiling_reference=(prior.ceiling_reference if prior else None),
        )
        if prior is not None:
            prior.record_status = "superseded"
        self.config.budget_ceilings[reference] = row
        self._event(
            reference,
            "budget_ceiling_recorded",
            reason_code,
            ["ceiling_usd", "record_status"],
        )
        payload = row.model_dump()
        payload["member_current_ceiling_usd"] = row.ceiling_usd
        return payload

    # -- contact channels and consent -------------------------------------

    @tool
    def record_contact_channel(
        self,
        member_reference: str,
        channel: Literal["email", "sms"],
        destination: str,
        reason_code: Literal["initial", "member_update", "correction"],
    ) -> dict:
        """Sets or repairs a member's destination on one contact channel.

        Consent is not carried forward: a changed destination reads no_consent until
        record_consent is called for it.

        Args:
            member_reference: Member whose destination changes, e.g. mem_0005.
            channel: email or sms.
            destination: Email addr-spec such as 'nadia.okonjo@example.com', or an E.164
                number such as '+18285550143' for sms.
            reason_code: initial, member_update or correction.

        Returns:
            The new channel row plus member_channel_standing, giving each current
            channel's destination and consent_standing.
        """
        member, error = self._editable_member(member_reference)
        if error is not None:
            return error
        if channel not in ("email", "sms"):
            return _err(
                "invalid_argument", "channel must be email or sms.", "channel"
            )
        if reason_code not in ("initial", "member_update", "correction"):
            return _err(
                "invalid_argument",
                "reason_code must be initial, member_update or correction.",
                "reason_code",
            )
        if not isinstance(destination, str):
            return _err(
                "invalid_destination",
                "destination must be a string email addr-spec or E.164 number.",
                "destination",
            )
        if channel == "email":
            if not _EMAIL_RE.match(destination):
                return _err(
                    "invalid_destination",
                    "email destination must be an RFC 5322 addr-spec such as "
                    "nadia.okonjo@example.com.",
                    "destination",
                )
        else:
            if not _E164_RE.match(destination):
                return _err(
                    "invalid_destination",
                    "sms destination must be an E.164 number such as +18285550143.",
                    "destination",
                )
        prior = self._current_channel(member_reference, channel)
        reference = self._next("channel")
        row = ContactChannel(
            channel_reference=reference,
            member_reference=member_reference,
            channel=channel,
            destination=destination,
            recorded_at=self.config.current_time,
            reason_code=reason_code,
            record_status="current",
            supersedes_channel_reference=(prior.channel_reference if prior else None),
        )
        if prior is not None:
            prior.record_status = "superseded"
        self.config.contact_channels[reference] = row
        self._event(
            reference,
            "contact_channel_recorded",
            reason_code,
            ["channel", "destination", "record_status"],
        )
        payload = row.model_dump()
        payload["member_channel_standing"] = self._channel_standing(member_reference)
        return payload

    @tool
    def record_consent(
        self,
        member_reference: str,
        channel: Literal["email", "sms"],
        consent_source: Literal["member_written", "member_verbal", "member_portal"],
        evidence_reference: str,
    ) -> dict:
        """Records consent for one channel, bound to the member's current destination.

        The destination is copied from the member's current channel row and is never
        caller-supplied; the member needs a current destination on that channel first. An
        earlier granted row for a different destination is left granted and readable but
        stops matching the current destination.

        Args:
            member_reference: Member granting consent, e.g. mem_0005.
            channel: email or sms; consent is per channel.
            consent_source: member_written, member_verbal or member_portal.
            evidence_reference: Pointer to the evidence the club holds, e.g.
                'signed consent form 2026-05-02'.

        Returns:
            The new consent row plus member_channel_standing for each current channel.
        """
        member, error = self._editable_member(member_reference)
        if error is not None:
            return error
        if channel not in ("email", "sms"):
            return _err(
                "invalid_argument", "channel must be email or sms.", "channel"
            )
        if consent_source not in ("member_written", "member_verbal", "member_portal"):
            return _err(
                "invalid_argument",
                "consent_source must be member_written, member_verbal or member_portal.",
                "consent_source",
            )
        if not isinstance(evidence_reference, str) or not evidence_reference.strip():
            return _err(
                "invalid_argument",
                "evidence_reference must not be blank.",
                "evidence_reference",
            )
        current = self._current_channel(member_reference, channel)
        if current is None:
            return _err(
                "missing_destination",
                "%s has no current %s destination; record one with "
                "record_contact_channel first." % (member_reference, channel),
                "channel",
            )
        already = any(
            row.member_reference == member_reference
            and row.channel == channel
            and row.record_status == "granted"
            and row.consented_destination == current.destination
            for row in self.config.consent_records.values()
        )
        if already:
            return _err(
                "consent_already_recorded",
                "%s already has granted %s consent for %s."
                % (member_reference, channel, current.destination),
                "channel",
            )
        reference = self._next("consent")
        record = ConsentRecord(
            consent_record_reference=reference,
            member_reference=member_reference,
            channel=channel,
            consented_destination=current.destination,
            consent_source=consent_source,
            evidence_reference=evidence_reference,
            consent_recorded_at=self.config.current_time,
            record_status="granted",
            withdrawn_at=None,
            withdrawn_reason_code=None,
            retracted_at=None,
            retraction_reason_code=None,
        )
        self.config.consent_records[reference] = record
        self._event(
            reference,
            "consent_recorded",
            consent_source,
            ["consented_destination", "record_status"],
        )
        payload = record.model_dump()
        payload["member_channel_standing"] = self._channel_standing(member_reference)
        return payload

    @tool
    def withdraw_consent(
        self,
        member_reference: str,
        reason_code: Literal["member_opt_out", "administrative_correction"],
        channel: Optional[Literal["email", "sms"]] = None,
    ) -> dict:
        """Withdraws granted consent for one channel, or every channel when omitted.

        The withdrawal persists across later identity, ceiling, requirement or destination
        writes; only a fresh record_consent restores reachability.

        Args:
            member_reference: Member withdrawing consent, e.g. mem_0008.
            reason_code: member_opt_out or administrative_correction.
            channel: email or sms; omit to withdraw every granted channel for the member.

        Returns:
            The withdrawn rows and member_channel_standing for each current channel.
        """
        member, error = self._editable_member(member_reference)
        if error is not None:
            return error
        if reason_code not in ("member_opt_out", "administrative_correction"):
            return _err(
                "invalid_argument",
                "reason_code must be member_opt_out or administrative_correction.",
                "reason_code",
            )
        if channel is not None and channel not in ("email", "sms"):
            return _err(
                "invalid_argument", "channel must be email or sms.", "channel"
            )
        affected = [
            row
            for row in self.config.consent_records.values()
            if row.member_reference == member_reference
            and row.record_status == "granted"
            and (channel is None or row.channel == channel)
        ]
        if not affected:
            return _err(
                "no_granted_consent",
                "%s has no granted consent%s."
                % (member_reference, " on %s" % channel if channel else ""),
                "channel",
            )
        withdrawn = []
        for row in affected:
            row.record_status = "withdrawn"
            row.withdrawn_at = self.config.current_time
            row.withdrawn_reason_code = reason_code
            self._event(
                row.consent_record_reference,
                "consent_withdrawn",
                reason_code,
                ["record_status", "withdrawn_at"],
            )
            withdrawn.append(
                {
                    "consent_record_reference": row.consent_record_reference,
                    "channel": row.channel,
                    "consented_destination": row.consented_destination,
                    "record_status": row.record_status,
                    "withdrawn_at": row.withdrawn_at,
                    "withdrawn_reason_code": row.withdrawn_reason_code,
                }
            )
        return {
            "member_reference": member_reference,
            "withdrawn": withdrawn,
            "member_channel_standing": self._channel_standing(member_reference),
        }

    @tool
    def retract_consent(
        self,
        consent_record_reference: str,
        reason_code: Literal["wrong_member", "wrong_channel", "bad_evidence"],
    ) -> dict:
        """Retires a consent row that was never the member's real consent.

        Args:
            consent_record_reference: Consent row to retract, e.g. con_0011; from get_member.
            reason_code: wrong_member, wrong_channel or bad_evidence.

        Returns:
            The retracted row and member_channel_standing, which reads no_consent for that
            channel when no other granted row matches the current destination.
        """
        row = self.config.consent_records.get(consent_record_reference)
        if row is None:
            return _err(
                "consent_not_found",
                "No consent row %s exists." % consent_record_reference,
                "consent_record_reference",
            )
        if reason_code not in ("wrong_member", "wrong_channel", "bad_evidence"):
            return _err(
                "invalid_argument",
                "reason_code must be wrong_member, wrong_channel or bad_evidence.",
                "reason_code",
            )
        if row.record_status == "retracted":
            return _err(
                "consent_already_retracted",
                "%s is already retracted." % consent_record_reference,
                "consent_record_reference",
            )
        row.record_status = "retracted"
        row.retracted_at = self.config.current_time
        row.retraction_reason_code = reason_code
        self._event(
            consent_record_reference,
            "consent_retracted",
            reason_code,
            ["record_status", "retraction_reason_code"],
        )
        return {
            "consent_record_reference": row.consent_record_reference,
            "member_reference": row.member_reference,
            "channel": row.channel,
            "consented_destination": row.consented_destination,
            "record_status": row.record_status,
            "retracted_at": row.retracted_at,
            "retraction_reason_code": row.retraction_reason_code,
            "member_channel_standing": self._channel_standing(row.member_reference),
        }

    # -- roster versions --------------------------------------------------

    def _version_lines(self, version_reference: str) -> List[RosterVersionLine]:
        lines = [
            row
            for row in self.config.roster_version_lines.values()
            if row.version_reference == version_reference
        ]
        lines.sort(key=lambda r: r.member_reference)
        return lines

    def _version_payload(self, version: RosterVersion, with_lines: bool) -> dict:
        superseded_by = None
        for row in self.config.roster_versions.values():
            if row.supersedes_version_reference == version.version_reference:
                superseded_by = row.version_reference
        payload = {
            "version_reference": version.version_reference,
            "dinner_date": version.dinner_date,
            "version_number": version.version_number,
            "issued_at": version.issued_at,
            "status": version.status,
            "pinnable": version.status == "issued",
            "supersedes_version_reference": version.supersedes_version_reference,
            "superseded_by_version_reference": superseded_by,
            "void_reason_code": version.void_reason_code,
            "voided_at": version.voided_at,
            "headcount": version.headcount,
            "requirement_counts": dict(version.requirement_counts),
            "lowest_per_head_ceiling_usd": version.lowest_per_head_ceiling_usd,
            "note": version.note,
        }
        if with_lines:
            payload["lines"] = [
                {
                    "member_reference": line.member_reference,
                    "display_name": line.display_name,
                    "requirement_codes": list(line.requirement_codes),
                    "ceiling_usd": line.ceiling_usd,
                    "membership_status_at_issue": line.membership_status_at_issue,
                }
                for line in self._version_lines(version.version_reference)
            ]
        else:
            payload["line_count"] = len(self._version_lines(version.version_reference))
        return payload

    @tool
    def issue_roster_version(
        self,
        dinner_date: str,
        attending_member_references: List[str],
        note: Optional[str] = None,
    ) -> dict:
        """Issues the immutable, numbered roster snapshot a dinner case pins.

        Every reference is validated before anything is written: unknown, merged-away,
        duplicated, inactive, ceiling-less or clock-conflicted members refuse the whole
        version and leave the prior issued version untouched. The previous issued version
        for the same dinner date becomes superseded; nothing about the live members
        changes.

        Args:
            dinner_date: America/New_York dinner date, YYYY-MM-DD, e.g. '2026-07-24'.
            attending_member_references: Attending member references, e.g.
                ["mem_0001","mem_0002"]; each must be active, unmerged, unique, hold a
                current budget ceiling and have joined on or before the dinner date.
            note: Optional coordinator note stored on the version header.

        Returns:
            The new version with version_reference, status issued, headcount,
            requirement_counts, lowest_per_head_ceiling_usd and the snapshot lines.
        """
        if not isinstance(dinner_date, str) or not _valid_date(dinner_date):
            return _err(
                "invalid_argument",
                "dinner_date must be an America/New_York calendar date in YYYY-MM-DD "
                "form, e.g. 2026-07-24.",
                "dinner_date",
            )
        if not isinstance(attending_member_references, list):
            return _err(
                "invalid_argument",
                "attending_member_references must be an array of member references.",
                "attending_member_references",
            )
        if not attending_member_references:
            return _err(
                "no_attending_members",
                "attending_member_references must name at least one attending member.",
                "attending_member_references",
            )
        seen: List[str] = []
        for reference in attending_member_references:
            if not isinstance(reference, str):
                return _err(
                    "invalid_argument",
                    "Every attending member reference must be a string.",
                    "attending_member_references",
                )
            if reference in seen:
                return _err(
                    "duplicate_attending_member",
                    "%s appears more than once in attending_member_references." % reference,
                    "attending_member_references",
                )
            seen.append(reference)
        resolved: List[Member] = []
        for reference in seen:
            member = self.config.members.get(reference)
            if member is None:
                return _err(
                    "member_not_found",
                    "No member %s exists." % reference,
                    "attending_member_references",
                )
            if member.merged_into_member_reference is not None:
                return _err(
                    "member_merged",
                    "%s was merged into %s; attend the survivor instead."
                    % (reference, member.merged_into_member_reference),
                    "attending_member_references",
                )
            if member.membership_status != "active":
                return _err(
                    "member_not_active",
                    "%s is %s and cannot attend a new roster version."
                    % (reference, member.membership_status),
                    "attending_member_references",
                )
            ceiling = self._current_ceiling(reference)
            if ceiling is None:
                return _err(
                    "missing_budget_ceiling",
                    "%s has no current budget ceiling, so the per-head cap cannot be "
                    "derived." % reference,
                    "attending_member_references",
                )
            if member.joined_on > dinner_date:
                return _err(
                    "member_joined_after_dinner",
                    "%s joined on %s, after the dinner date %s."
                    % (reference, member.joined_on, dinner_date),
                    "attending_member_references",
                )
            late = [
                row
                for row in self._live_requirement_rows(reference)
                if row.declared_on > dinner_date
            ]
            late.sort(key=lambda r: r.requirement_reference)
            if late:
                return _err(
                    "requirement_declared_after_dinner",
                    "%s declares %s on %s, after the dinner date %s; retract that row "
                    "with administrative_correction and re-record it with an earlier "
                    "declared_on."
                    % (
                        reference,
                        late[0].requirement_code,
                        late[0].declared_on,
                        dinner_date,
                    ),
                    "attending_member_references",
                )
            resolved.append(member)

        counts = {code: 0 for code in REQUIREMENT_CODES}
        snapshot: List[dict] = []
        lowest: Optional[Decimal] = None
        for member in resolved:
            codes = self._live_requirement_codes(member.member_reference)
            for code in codes:
                counts[code] += 1
            ceiling = self._current_ceiling(member.member_reference)
            amount = _money(ceiling.ceiling_usd)
            if lowest is None or amount < lowest:
                lowest = amount
            snapshot.append(
                {
                    "member_reference": member.member_reference,
                    "display_name": member.display_name,
                    "requirement_codes": codes,
                    "ceiling_usd": ceiling.ceiling_usd,
                }
            )

        prior_issued: Optional[RosterVersion] = None
        highest = 0
        for row in self.config.roster_versions.values():
            if row.dinner_date != dinner_date:
                continue
            highest = max(highest, row.version_number)
            if row.status == "issued":
                prior_issued = row
        number = highest + 1
        reference = "rv_%s-v%d" % (dinner_date, number)
        version = RosterVersion(
            version_reference=reference,
            dinner_date=dinner_date,
            version_number=number,
            issued_at=self.config.current_time,
            status="issued",
            supersedes_version_reference=(
                prior_issued.version_reference if prior_issued else None
            ),
            void_reason_code=None,
            voided_at=None,
            headcount=len(snapshot),
            requirement_counts=counts,
            lowest_per_head_ceiling_usd=_fmt(lowest if lowest is not None else Decimal("0")),
            note=note,
        )
        RosterVersion.model_validate(version.model_dump())
        new_lines: List[RosterVersionLine] = []
        for entry in snapshot:
            line = RosterVersionLine(
                line_reference=self._next("line"),
                version_reference=reference,
                member_reference=entry["member_reference"],
                display_name=entry["display_name"],
                requirement_codes=entry["requirement_codes"],
                ceiling_usd=entry["ceiling_usd"],
                membership_status_at_issue="active",
            )
            new_lines.append(line)
        if prior_issued is not None:
            prior_issued.status = "superseded"
        self.config.roster_versions[reference] = version
        for line in new_lines:
            self.config.roster_version_lines[line.line_reference] = line
        self._event(
            reference,
            "roster_version_issued",
            None,
            ["status", "headcount", "requirement_counts", "lowest_per_head_ceiling_usd"],
        )
        return self._version_payload(version, with_lines=True)

    @tool
    def get_roster_version(self, version_reference: str) -> dict:
        """Reads one roster version exactly as a dinner case pinned it.

        Values come from the frozen snapshot and are never recomputed from live member
        state, so a later code or ceiling change does not alter an old version.

        Args:
            version_reference: Version to read, e.g. 'rv_2026-07-24-v1'; from
                list_roster_versions or issue_roster_version.

        Returns:
            The header and summary with pinnable, the supersession and void chain, and
            every snapshot line with member_reference, requirement_codes and ceiling_usd.
        """
        version = self.config.roster_versions.get(version_reference)
        if version is None:
            return _err(
                "roster_version_not_found",
                "No roster version %s exists." % version_reference,
                "version_reference",
            )
        return self._version_payload(version, with_lines=True)

    @tool
    def list_roster_versions(
        self,
        dinner_date: Optional[str] = None,
        status: Optional[Literal["issued", "superseded", "voided"]] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Lists roster versions newest first, filtered by dinner date and status.

        Args:
            dinner_date: America/New_York dinner date YYYY-MM-DD; omit for every date.
            status: issued, superseded or voided; omit for all statuses.
            limit: Page size 1-50; default 20.
            offset: Rows to skip for paging; default 0.

        Returns:
            total, limit, offset and versions with header, summary, line_count and
            pinnable; use get_roster_version for the per-member lines.
        """
        if dinner_date is not None:
            if not isinstance(dinner_date, str) or not _valid_date(dinner_date):
                return _err(
                    "invalid_argument",
                    "dinner_date must be an America/New_York calendar date in YYYY-MM-DD "
                    "form, e.g. 2026-07-24.",
                    "dinner_date",
                )
        if status is not None and status not in ("issued", "superseded", "voided"):
            return _err(
                "invalid_argument",
                "status must be issued, superseded or voided.",
                "status",
            )
        if not isinstance(limit, int) or isinstance(limit, bool):
            return _err("invalid_argument", "limit must be an integer.", "limit")
        if not isinstance(offset, int) or isinstance(offset, bool):
            return _err("invalid_argument", "offset must be an integer.", "offset")
        if limit < 1 or limit > 50:
            return _err(
                "invalid_argument", "limit must be between 1 and 50.", "limit"
            )
        if offset < 0:
            return _err(
                "invalid_argument", "offset must be zero or greater.", "offset"
            )
        rows = [
            row
            for row in self.config.roster_versions.values()
            if (dinner_date is None or row.dinner_date == dinner_date)
            and (status is None or row.status == status)
        ]
        rows.sort(key=lambda r: (r.dinner_date, r.version_number), reverse=True)
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "versions": [self._version_payload(row, with_lines=False) for row in page],
        }

    @tool
    def void_roster_version(
        self,
        version_reference: str,
        reason_code: Literal[
            "wrong_dinner_date",
            "wrong_attendance_set",
            "duplicate_headcount",
            "superseded_by_correction",
        ],
    ) -> dict:
        """Voids an issued version issued in error so it stays readable but unpinnable.

        Lines, headcount, counts and the lowest per-head ceiling are unchanged. Voiding
        creates no replacement and touches no downstream case; issue a new version next.

        Args:
            version_reference: Issued version to retire, e.g. 'rv_2026-07-24-v1'.
            reason_code: wrong_dinner_date, wrong_attendance_set, duplicate_headcount or
                superseded_by_correction.

        Returns:
            The voided version header with status voided, pinnable false, void_reason_code
            and voided_at.
        """
        version = self.config.roster_versions.get(version_reference)
        if version is None:
            return _err(
                "roster_version_not_found",
                "No roster version %s exists." % version_reference,
                "version_reference",
            )
        allowed_reason = (
            "wrong_dinner_date",
            "wrong_attendance_set",
            "duplicate_headcount",
            "superseded_by_correction",
        )
        if reason_code not in allowed_reason:
            return _err(
                "invalid_argument",
                "reason_code must be wrong_dinner_date, wrong_attendance_set, "
                "duplicate_headcount or superseded_by_correction.",
                "reason_code",
            )
        if version.status == "voided":
            return _err(
                "version_already_voided",
                "%s is already voided." % version_reference,
                "version_reference",
            )
        if version.status != "issued":
            return _err(
                "version_not_voidable",
                "%s is %s and cannot be voided; only an issued version may be voided."
                % (version_reference, version.status),
                "version_reference",
            )
        version.status = "voided"
        version.voided_at = self.config.current_time
        version.void_reason_code = reason_code
        self._event(
            version_reference,
            "roster_version_voided",
            reason_code,
            ["status", "void_reason_code", "voided_at"],
        )
        payload = self._version_payload(version, with_lines=False)
        payload.pop("line_count", None)
        payload.pop("note", None)
        payload.pop("supersedes_version_reference", None)
        payload.pop("superseded_by_version_reference", None)
        payload.pop("issued_at", None)
        return payload

    # -- member reads ------------------------------------------------------

    @tool
    def get_member(self, member_reference: str) -> dict:
        """Reads one member's current facts plus its full requirement, ceiling, channel
        and consent history, including a merged-away reference.

        Args:
            member_reference: Member to read, e.g. mem_0001, including merged duplicates.

        Returns:
            The member with live_requirement_codes, current_ceiling_usd, all history rows,
            reachable_channels and channel_standing; a merged duplicate also carries
            survivor_summary naming the member that now governs.
        """
        member, error = self._member_or_error(member_reference)
        if error is not None:
            return error
        return self._member_payload(member, expand_history=True)

    @tool
    def list_members(
        self,
        query: Optional[str] = None,
        membership_status: Optional[Literal["active", "inactive"]] = None,
        include_merged: bool = False,
        has_current_ceiling: Optional[bool] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """Finds members by name or standing to build an attendance set.

        Args:
            query: Case-insensitive substring over first, last or display name; omit for all.
            membership_status: active or inactive; omit for both.
            include_merged: Include merged-away duplicates; default false.
            has_current_ceiling: true only members with a current ceiling, false only those
                without; omit for both.
            limit: Page size 1-100; default 25.
            offset: Rows to skip for paging; default 0.

        Returns:
            total, limit, offset and members newest-enrolment first, each with
            live_requirement_codes, current_ceiling_usd and reachable_channels.
        """
        if membership_status is not None and membership_status not in (
            "active",
            "inactive",
        ):
            return _err(
                "invalid_argument",
                "membership_status must be active or inactive.",
                "membership_status",
            )
        if query is not None and not isinstance(query, str):
            return _err("invalid_argument", "query must be a string.", "query")
        if not isinstance(limit, int) or isinstance(limit, bool):
            return _err("invalid_argument", "limit must be an integer.", "limit")
        if not isinstance(offset, int) or isinstance(offset, bool):
            return _err("invalid_argument", "offset must be an integer.", "offset")
        if limit < 1 or limit > 100:
            return _err("invalid_argument", "limit must be between 1 and 100.", "limit")
        if offset < 0:
            return _err("invalid_argument", "offset must be zero or greater.", "offset")
        needle = query.strip().lower() if isinstance(query, str) else None
        rows: List[Member] = []
        for member in self.config.members.values():
            if member.merged_into_member_reference is not None and not include_merged:
                continue
            if membership_status is not None and (
                member.membership_status != membership_status
            ):
                continue
            if needle:
                haystack = " ".join(
                    [member.first_name, member.last_name, member.display_name]
                ).lower()
                if needle not in haystack:
                    continue
            if has_current_ceiling is not None:
                present = self._current_ceiling(member.member_reference) is not None
                if present != has_current_ceiling:
                    continue
            rows.append(member)
        rows.sort(key=lambda m: m.member_reference, reverse=True)
        total = len(rows)
        page = rows[offset : offset + limit]
        members = []
        for member in page:
            current = self._current_ceiling(member.member_reference)
            members.append(
                {
                    "member_reference": member.member_reference,
                    "display_name": member.display_name,
                    "membership_status": member.membership_status,
                    "merged_into_member_reference": (
                        member.merged_into_member_reference
                    ),
                    "live_requirement_codes": self._live_requirement_codes(
                        member.member_reference
                    ),
                    "current_ceiling_usd": current.ceiling_usd if current else None,
                    "reachable_channels": self._reachable_channels(
                        member.member_reference
                    ),
                }
            )
        return {"total": total, "limit": limit, "offset": offset, "members": members}

    @tool
    def get_reference_data(self) -> dict:
        """Returns the closed catalogs and fixed rules a caller needs before writing.

        Returns:
            The requirement codes, the out-of-scope menu allergen codes, channel and
            consent catalogs, version statuses, reason codes by operation, the USD amount
            rule, the dinner-date rule and the cap-derivation rule.
        """
        return {
            "requirement_codes": list(REQUIREMENT_CODES),
            "allergen_codes_out_of_scope": ["gluten", "dairy", "tree_nut"],
            "channels": [
                {"code": "email", "destination_format": "RFC 5322 addr-spec"},
                {
                    "code": "sms",
                    "destination_format": "ITU-T E.164, leading + and 8-15 digits",
                },
            ],
            "consent_sources": [
                "member_written",
                "member_verbal",
                "member_portal",
            ],
            "consent_standing_values": ["consented", "no_consent", "withdrawn"],
            "consent_record_statuses": ["granted", "withdrawn", "retracted"],
            "roster_version_statuses": ["issued", "superseded", "voided"],
            "reason_codes": {
                "issue": [
                    "missing_budget_ceiling",
                    "duplicate_attending_member",
                    "member_not_found",
                    "member_merged",
                    "member_not_active",
                    "no_attending_members",
                    "member_joined_after_dinner",
                    "requirement_declared_after_dinner",
                ],
                "void": [
                    "wrong_dinner_date",
                    "wrong_attendance_set",
                    "duplicate_headcount",
                    "superseded_by_correction",
                ],
                "consent_withdrawal": [
                    "member_opt_out",
                    "administrative_correction",
                ],
                "consent_retraction": [
                    "wrong_member",
                    "wrong_channel",
                    "bad_evidence",
                ],
                "clock": ["invalid_joined_on", "invalid_declared_on"],
            },
            "amount_rule": "USD decimal with exactly two places, greater than 0.00",
            "dinner_date_rule": "America/New_York calendar date, format YYYY-MM-DD",
            "cap_rule": (
                "lowest_per_head_ceiling_usd is the minimum ceiling_usd across snapshot "
                "lines, never an average or median; the party total is derived downstream"
            ),
        }


TOOL_CLASS = ClubRoster
