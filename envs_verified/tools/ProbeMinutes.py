"""ProbeMinutes: read-only Reimbursement Review Committee minutes system.

Member of the ComplianceProbe ecosystem for the fictional City of Larkspur,
Colorado, Office of Internal Audit.  The governance clerk resolves the exact
published committee name and one Denver-local meeting date to a stable
meeting reference, serves approved minutes items and printed attendance, and
hands downstream members the filed packet title plus the exact nested
evidence-folder pointer that the records custodian resolves in ProbeFiles.

There is no write path here: file versions and file content belong to
ProbeFiles, staff IDs to ProbeStaff, voucher postings to ProbeVouchers, tip
sources to ProbeInbox and findings to ProbeFindings.
"""

import re
from datetime import datetime
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


OPENING_TIME = "2026-07-20T14:00:00+00:00"
DATE_FORMAT = "%Y-%m-%d"
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
TIME_PATTERN = r"^(?:[01]\d|2[0-3]):[0-5]\d$"
WILDCARD_CHARS = ("*", "%", "_")
SPELLED_MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)


# --------------------------------------------------------------------------
# Entities
# --------------------------------------------------------------------------
class Committee(BaseModel):
    """A published municipal body of the City of Larkspur."""

    committee_code: str = Field(description="Stable short committee key, e.g. RRC.")
    display_name: str = Field(description="Canonical published committee name used for exact matching.")
    clerk_name: str = Field(description="Governance clerk printed name for the body.")
    meeting_cadence: str = Field(description="Published meeting cadence.")


class Motion(BaseModel):
    """A recorded motion on one minutes item."""

    mover: str = Field(description="Printed name of the member who moved.")
    seconder: str = Field(description="Printed name of the member who seconded.")
    ayes: int = Field(ge=0, description="Count of affirmative votes.")
    nays: int = Field(ge=0, description="Count of negative votes.")
    abstentions: int = Field(ge=0, description="Count of abstentions.")


class ExceptionDetail(BaseModel):
    """Travel-exception context exactly as printed in the minutes."""

    traveler_printed_name: str = Field(description="Printed name, often surname plus initial; not an identity key.")
    printed_affiliation: str = Field(description="Printed department only.")
    event_name: str = Field(description="Event named in the exception item.")
    travel_start_date: str = Field(pattern=DATE_PATTERN, description="Printed travel start date, YYYY-MM-DD.")
    travel_end_date: str = Field(pattern=DATE_PATTERN, description="Printed travel end date, YYYY-MM-DD.")


class AttachmentPointer(BaseModel):
    """Version-agnostic pointer to a filed document family."""

    attachment_title: str = Field(description="Exact filed document-family title.")
    folder_path: List[str] = Field(description="Exact display segments of the evidence folder, root first.")
    media_type: str = Field(description="Declared media type of the filed document.")
    declared_pages: Optional[int] = Field(default=None, ge=0, description="Declared page count, null when undeclared.")


class Meeting(BaseModel):
    """One convened session of one committee."""

    meeting_reference: str = Field(description="Stable local meeting identifier, e.g. RRC-2026-06-18.")
    committee_code: str = Field(description="Committee that convened the session.")
    meeting_date: str = Field(pattern=DATE_PATTERN, description="America/Denver calendar date, YYYY-MM-DD.")
    start_time: str = Field(pattern=TIME_PATTERN, description="Printed local start time, 24-hour HH:MM.")
    session_type: Literal["REGULAR", "SPECIAL"] = Field(description="Session type.")
    location: str = Field(description="Printed meeting location.")
    minutes_status: Literal["DRAFT", "APPROVED"] = Field(description="Minutes publication state.")
    minutes_approved_on: Optional[str] = Field(default=None, pattern=DATE_PATTERN, description="Approval date of the current revision; null while DRAFT.")
    minutes_revision: int = Field(default=1, ge=1, description="Revision counter of the published minutes.")
    item_count: int = Field(default=0, ge=0, description="Readable minutes items in the current revision; 0 while DRAFT.")


class MinutesItem(BaseModel):
    """One numbered line of approved minutes."""

    meeting_reference: str = Field(description="Meeting this printed item belongs to.")
    item_number: int = Field(ge=1, description="Printed minutes item number, unique within the meeting.")
    title: str = Field(description="Short printed subject line.")
    action: Literal[
        "RECEIVED_AND_FILED",
        "APPROVED",
        "APPROVED_AS_AMENDED",
        "REFERRED",
        "TABLED",
        "NO_ACTION",
    ] = Field(description="Closed action vocabulary recorded for the item.")
    discussion_text: str = Field(description="Prose record of what was said or decided.")
    motion: Optional[Motion] = Field(default=None, description="Recorded motion, null when none was made.")
    exception_detail: Optional[ExceptionDetail] = Field(default=None, description="Travel-exception context, null for ordinary items.")
    attachment_pointers: List[AttachmentPointer] = Field(default_factory=list, description="Ordered attachment-family pointers.")


class AttendanceEntry(BaseModel):
    """A person recorded in the printed attendance of one meeting."""

    meeting_reference: str = Field(description="Meeting this attendance entry belongs to.")
    printed_name: str = Field(description="Printed name; a display label, not an identity key.")
    printed_affiliation: str = Field(description="Printed department, body or citizen role.")
    attendance_role: Literal[
        "COMMITTEE_MEMBER",
        "STAFF_PRESENT",
        "PRESENTER",
        "CLERK",
        "LEGAL_COUNSEL",
    ] = Field(description="Role as printed.")
    presence: Literal["PRESENT", "ABSENT", "EXCUSED"] = Field(description="Presence as printed.")


# --------------------------------------------------------------------------
# Opening fixtures (shared dated opening state)
# --------------------------------------------------------------------------
def _motion(mover, seconder, ayes, nays, abstentions):
    return Motion(mover=mover, seconder=seconder, ayes=ayes, nays=nays, abstentions=abstentions)


def _pointer(title, segments, pages):
    return AttachmentPointer(
        attachment_title=title,
        folder_path=list(segments),
        media_type="application/pdf",
        declared_pages=pages,
    )


def _exception(name, affiliation, event, start, end):
    return ExceptionDetail(
        traveler_printed_name=name,
        printed_affiliation=affiliation,
        event_name=event,
        travel_start_date=start,
        travel_end_date=end,
    )


def _committees():
    rows = [
        Committee(committee_code="RRC", display_name="Reimbursement Review Committee",
                  clerk_name="L. Marchetti", meeting_cadence="monthly, 3rd Thursday"),
        Committee(committee_code="AUD", display_name="Audit Committee",
                  clerk_name="P. Iyer", meeting_cadence="quarterly"),
        Committee(committee_code="PARC", display_name="Parks & Recreation Advisory Board",
                  clerk_name="S. Nakamura", meeting_cadence="monthly, 2nd Thursday"),
        Committee(committee_code="FAC", display_name="Financial Advisory Committee",
                  clerk_name="D. Osei", meeting_cadence="bi-monthly"),
        Committee(committee_code="TPC", display_name="Transportation Policy Committee",
                  clerk_name="M. Voss", meeting_cadence="monthly"),
    ]
    return {row.committee_code: row for row in rows}


def _meetings():
    rows = [
        Meeting(meeting_reference="RRC-2026-06-18", committee_code="RRC",
                meeting_date="2026-06-18", start_time="15:00", session_type="REGULAR",
                location="Larkspur Municipal Complex, Council Conference Room 2",
                minutes_status="APPROVED", minutes_approved_on="2026-07-02",
                minutes_revision=1, item_count=6),
        Meeting(meeting_reference="RRC-2026-05-21", committee_code="RRC",
                meeting_date="2026-05-21", start_time="15:00", session_type="REGULAR",
                location="Larkspur Municipal Complex, Council Conference Room 2",
                minutes_status="APPROVED", minutes_approved_on="2026-06-04",
                minutes_revision=1, item_count=4),
        Meeting(meeting_reference="RRC-2026-07-16", committee_code="RRC",
                meeting_date="2026-07-16", start_time="15:00", session_type="REGULAR",
                location="Larkspur Municipal Complex, Council Conference Room 2",
                minutes_status="DRAFT", minutes_approved_on=None,
                minutes_revision=1, item_count=0),
        Meeting(meeting_reference="PARC-2026-06-18", committee_code="PARC",
                meeting_date="2026-06-18", start_time="18:30", session_type="REGULAR",
                location="Larkspur Community Center, Board Room",
                minutes_status="APPROVED", minutes_approved_on="2026-06-30",
                minutes_revision=1, item_count=3),
        Meeting(meeting_reference="AUD-2026-07-09", committee_code="AUD",
                meeting_date="2026-07-09", start_time="09:00", session_type="SPECIAL",
                location="Larkspur Municipal Complex, Audit Workroom",
                minutes_status="APPROVED", minutes_approved_on="2026-07-14",
                minutes_revision=1, item_count=2),
    ]
    return {row.meeting_reference: row for row in rows}


def _items():
    june_folder = ["Audit Evidence", "2026", "June", "Reimbursement Review Committee", "2026-06-18"]
    may_folder = ["Audit Evidence", "2026", "May", "Reimbursement Review Committee", "2026-05-21"]
    par_folder = ["Audit Evidence", "2026", "June", "Parks & Recreation Advisory Board", "2026-06-18"]
    rows = [
        MinutesItem(
            meeting_reference="RRC-2026-06-18", item_number=1,
            title="Call to order and roll call",
            action="RECEIVED_AND_FILED",
            discussion_text=(
                "Chair R. Okafor called the Reimbursement Review Committee to order at 3:02 p.m. "
                "in Council Conference Room 2. The clerk recorded the roll and a quorum was present."
            ),
        ),
        MinutesItem(
            meeting_reference="RRC-2026-06-18", item_number=2,
            title="Approval of the May 21, 2026 minutes",
            action="APPROVED",
            discussion_text=(
                "The committee reviewed the minutes of the May 21, 2026 regular meeting as presented "
                "and approved them without amendment."
            ),
            motion=_motion("D. Whitfield", "M. Salas", 5, 0, 1),
        ),
        MinutesItem(
            meeting_reference="RRC-2026-06-18", item_number=3,
            title="May 2026 claims processing summary",
            action="RECEIVED_AND_FILED",
            discussion_text=(
                "The committee received the May 2026 claims processing summary and noted that the "
                "standard twenty-day payment cycle was met except for three claims held for receipts."
            ),
        ),
        MinutesItem(
            meeting_reference="RRC-2026-06-18", item_number=4,
            title="Travel exception - Spring Utility Leadership Conference",
            action="RECEIVED_AND_FILED",
            discussion_text=(
                "The committee received a request for a travel exception covering the Spring Utility "
                "Leadership Conference, attended by J. Alvarez (Public Works) from 2026-05-19 through "
                "2026-05-22. The committee noted that the lodging rate exceeded the standard schedule "
                "for the conference dates and agreed to file the exception for audit review. The "
                "supporting packet, including the conference registration and lodging documentation, "
                "is filed in the June 2026 audit-evidence folder. The clerk was directed to make the "
                "packet available to the Office of Internal Audit on request."
            ),
            motion=_motion("Chair R. Okafor", "D. Whitfield", 5, 0, 1),
            exception_detail=_exception(
                "J. Alvarez", "Public Works", "Spring Utility Leadership Conference",
                "2026-05-19", "2026-05-22",
            ),
            attachment_pointers=[_pointer("Spring Conference Exception Packet", june_folder, 14)],
        ),
        MinutesItem(
            meeting_reference="RRC-2026-06-18", item_number=5,
            title="Standard lodging rate schedule review",
            action="TABLED",
            discussion_text=(
                "The committee tabled review of the standard lodging rate schedule to the July "
                "meeting pending a rate comparison from Finance."
            ),
        ),
        MinutesItem(
            meeting_reference="RRC-2026-06-18", item_number=6,
            title="Adjournment",
            action="APPROVED",
            discussion_text="The committee adjourned at 4:11 p.m.",
            motion=_motion("R. Okafor", "T. Brennan", 5, 0, 1),
        ),
        MinutesItem(
            meeting_reference="RRC-2026-05-21", item_number=1,
            title="Call to order and roll call",
            action="RECEIVED_AND_FILED",
            discussion_text=(
                "Chair R. Okafor called the meeting to order at 3:04 p.m. D. Whitfield was excused; "
                "a quorum of the remaining members was present."
            ),
        ),
        MinutesItem(
            meeting_reference="RRC-2026-05-21", item_number=2,
            title="Approval of the April 16, 2026 minutes",
            action="APPROVED",
            discussion_text="The April 16, 2026 regular meeting minutes were approved as presented.",
            motion=_motion("M. Salas", "K. Duong", 5, 0, 0),
        ),
        MinutesItem(
            meeting_reference="RRC-2026-05-21", item_number=3,
            title="Out-of-state travel pre-approval summary",
            action="RECEIVED_AND_FILED",
            discussion_text=(
                "The committee received the May 2026 out-of-state travel pre-approval summary and "
                "asked that future summaries name the approving supervisor."
            ),
            attachment_pointers=[_pointer("May 2026 Travel Pre-Approval Summary", may_folder, 6)],
        ),
        MinutesItem(
            meeting_reference="RRC-2026-05-21", item_number=4,
            title="Adjournment",
            action="APPROVED",
            discussion_text="The committee adjourned at 3:58 p.m.",
            motion=_motion("R. Okafor", "M. Salas", 5, 0, 0),
        ),
        MinutesItem(
            meeting_reference="PARC-2026-06-18", item_number=1,
            title="Call to order and roll call",
            action="RECEIVED_AND_FILED",
            discussion_text=(
                "Clerk S. Nakamura called the Parks & Recreation Advisory Board to order at 6:32 p.m. "
                "in the Community Center Board Room and recorded the roll."
            ),
        ),
        MinutesItem(
            meeting_reference="PARC-2026-06-18", item_number=2,
            title="Summer program staffing plan",
            action="APPROVED_AS_AMENDED",
            discussion_text=(
                "The board approved the summer program staffing plan as amended to add one seasonal "
                "groundskeeper position. Staff reported that the aquatics schedule is unchanged."
            ),
            motion=_motion("E. Vasquez", "C. Mensah", 3, 0, 0),
        ),
        MinutesItem(
            meeting_reference="PARC-2026-06-18", item_number=3,
            title="Field use policy review",
            action="RECEIVED_AND_FILED",
            discussion_text=(
                "The board received the draft field use policy review packet for the July meeting; "
                "the packet is filed with the board's June evidence."
            ),
            attachment_pointers=[_pointer("Field Use Policy Review Packet", par_folder, 9)],
        ),
        MinutesItem(
            meeting_reference="AUD-2026-07-09", item_number=1,
            title="Call to order and roll call",
            action="RECEIVED_AND_FILED",
            discussion_text=(
                "Chair V. Adeyemi called the special meeting of the Audit Committee to order at 9:00 a.m. "
                "in the Audit Workroom."
            ),
        ),
        MinutesItem(
            meeting_reference="AUD-2026-07-09", item_number=2,
            title="FY2026 audit plan risk assessment",
            action="RECEIVED_AND_FILED",
            discussion_text=(
                "The committee received the FY2026 audit plan risk assessment update presented by the "
                "Office of Internal Audit and referred the reimbursement review scope to the next "
                "regular meeting."
            ),
            motion=_motion("N. Osei", "V. Adeyemi", 3, 0, 0),
        ),
    ]
    return {"{}:{:02d}".format(row.meeting_reference, row.item_number): row for row in rows}


def _attendance():
    rows = [
        ("RRC-2026-06-18", "R. Okafor", "Reimbursement Review Committee", "COMMITTEE_MEMBER", "PRESENT"),
        ("RRC-2026-06-18", "D. Whitfield", "Reimbursement Review Committee", "COMMITTEE_MEMBER", "PRESENT"),
        ("RRC-2026-06-18", "M. Salas", "Reimbursement Review Committee", "COMMITTEE_MEMBER", "PRESENT"),
        ("RRC-2026-06-18", "T. Brennan", "Reimbursement Review Committee", "COMMITTEE_MEMBER", "PRESENT"),
        ("RRC-2026-06-18", "K. Duong", "Reimbursement Review Committee", "COMMITTEE_MEMBER", "PRESENT"),
        ("RRC-2026-06-18", "H. Petrov", "Reimbursement Review Committee", "COMMITTEE_MEMBER", "PRESENT"),
        ("RRC-2026-06-18", "L. Marchetti", "Office of Internal Audit", "CLERK", "PRESENT"),
        ("RRC-2026-06-18", "A. Ferraro", "City Attorney's Office", "LEGAL_COUNSEL", "PRESENT"),
        ("RRC-2026-06-18", "J. Alvarez", "Public Works", "STAFF_PRESENT", "PRESENT"),
        ("RRC-2026-06-18", "S. Whitcomb", "Finance", "PRESENTER", "PRESENT"),
        ("RRC-2026-05-21", "R. Okafor", "Reimbursement Review Committee", "COMMITTEE_MEMBER", "PRESENT"),
        ("RRC-2026-05-21", "D. Whitfield", "Reimbursement Review Committee", "COMMITTEE_MEMBER", "EXCUSED"),
        ("RRC-2026-05-21", "M. Salas", "Reimbursement Review Committee", "COMMITTEE_MEMBER", "PRESENT"),
        ("RRC-2026-05-21", "K. Duong", "Reimbursement Review Committee", "COMMITTEE_MEMBER", "PRESENT"),
        ("RRC-2026-05-21", "H. Petrov", "Reimbursement Review Committee", "COMMITTEE_MEMBER", "PRESENT"),
        ("RRC-2026-05-21", "L. Marchetti", "Office of Internal Audit", "CLERK", "PRESENT"),
        ("RRC-2026-05-21", "P. Nkemelu", "Public Works", "STAFF_PRESENT", "PRESENT"),
        ("PARC-2026-06-18", "E. Vasquez", "Parks & Recreation Advisory Board", "COMMITTEE_MEMBER", "PRESENT"),
        ("PARC-2026-06-18", "C. Mensah", "Parks & Recreation Advisory Board", "COMMITTEE_MEMBER", "PRESENT"),
        ("PARC-2026-06-18", "B. Lindqvist", "Parks & Recreation Advisory Board", "COMMITTEE_MEMBER", "ABSENT"),
        ("PARC-2026-06-18", "S. Nakamura", "Parks & Recreation Advisory Board", "CLERK", "PRESENT"),
        ("PARC-2026-06-18", "J. Alvarez", "Parks & Recreation", "STAFF_PRESENT", "PRESENT"),
        ("AUD-2026-07-09", "V. Adeyemi", "Audit Committee", "COMMITTEE_MEMBER", "PRESENT"),
        ("AUD-2026-07-09", "N. Osei", "Audit Committee", "COMMITTEE_MEMBER", "PRESENT"),
        ("AUD-2026-07-09", "L. Fontaine", "Audit Committee", "COMMITTEE_MEMBER", "PRESENT"),
        ("AUD-2026-07-09", "P. Iyer", "Office of Internal Audit", "CLERK", "PRESENT"),
        ("AUD-2026-07-09", "M. Chen", "Office of Internal Audit", "PRESENTER", "PRESENT"),
    ]
    out = {}
    counters = {}
    for meeting_reference, printed_name, affiliation, role, presence in rows:
        counters[meeting_reference] = counters.get(meeting_reference, 0) + 1
        key = "{}:{:02d}".format(meeting_reference, counters[meeting_reference])
        out[key] = AttendanceEntry(
            meeting_reference=meeting_reference,
            printed_name=printed_name,
            printed_affiliation=affiliation,
            attendance_role=role,
            presence=presence,
        )
    return out


# --------------------------------------------------------------------------
# Module helpers
# --------------------------------------------------------------------------
def _error(code, message, field):
    return {"success": False, "error": {"code": code, "message": message, "field": field}}


def _exact_text(value, field):
    if not isinstance(value, str):
        return None, _error("VALIDATION_ERROR", "{} must be a string.".format(field), field)
    if value.strip() == "":
        return None, _error("VALIDATION_ERROR", "{} must not be blank or whitespace only.".format(field), field)
    if any(char in value for char in WILDCARD_CHARS):
        return None, _error(
            "VALIDATION_ERROR",
            "{} must be an exact value; wildcard characters are not accepted.".format(field),
            field,
        )
    return value, None


def _parse_iso_date(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.strptime(value, DATE_FORMAT)
    except (TypeError, ValueError):
        return None
    if parsed.strftime(DATE_FORMAT) != value:
        return None
    return value


# --------------------------------------------------------------------------
# Main state model (complete world; valid from an empty dict)
# --------------------------------------------------------------------------
class MinutesState(BaseModel):
    """Complete ProbeMinutes state at the shared opening instant."""

    current_time: str = Field(default=OPENING_TIME, description="Runtime-owned ISO-8601 instant for this state.")
    committees: Dict[str, Committee] = Field(default_factory=_committees, description="Published committees keyed by committee_code.")
    meetings: Dict[str, Meeting] = Field(default_factory=_meetings, description="Meetings keyed by meeting_reference.")
    items: Dict[str, MinutesItem] = Field(default_factory=_items, description="Minutes items keyed by '<meeting_reference>:<item_number>'.")
    attendance: Dict[str, AttendanceEntry] = Field(default_factory=_attendance, description="Printed attendance entries keyed by '<meeting_reference>:<sequence>'.")


# --------------------------------------------------------------------------
# Authoring validation (domain invariants beyond path permissions)
# --------------------------------------------------------------------------
FORBIDDEN_TEXT_PATTERNS = (
    (re.compile(r"\bEMP-\d+"), "a staff ID"),
    (re.compile(r"\bTRV-\d"), "a voucher reference"),
    (re.compile(r"\bTIP-\d"), "a confidential tip reference"),
    (re.compile(r"CONFIDENTIAL_SOURCE"), "the confidential source tag"),
    (re.compile(r"\b(?:CURRENT|SUPERSEDED)\b"), "a file version state"),
    (re.compile(r"\$\s?\d"), "a currency amount"),
    (re.compile(r"\b\d+\.\d{2}\b"), "a currency amount"),
)


def _check_minutes_text(owner, label, text):
    if not isinstance(text, str):
        return
    for pattern, description in FORBIDDEN_TEXT_PATTERNS:
        if pattern.search(text):
            raise ValueError(
                "{} field {} must not contain {}; minutes carry printed names, departments and "
                "evidence-folder pointers only, so that value belongs in its own member. "
                "Offending text: {!r}.".format(owner, label, description, text)
            )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate ProbeMinutes domain invariants for an authored state."""
    committees = after.get("committees") or {}
    meetings = after.get("meetings") or {}
    items = after.get("items") or {}
    attendance = after.get("attendance") or {}

    display_names = {}
    for code, committee in committees.items():
        if committee.get("committee_code") != code:
            raise ValueError(
                "committees key {!r} field committee_code must equal its key, got {!r}.".format(
                    code, committee.get("committee_code")))
        name = committee.get("display_name")
        if not isinstance(name, str) or name.strip() == "":
            raise ValueError("committee {!r} field display_name must be the non-blank published name, e.g. "
                             "'Reimbursement Review Committee'.".format(code))
        if name in display_names:
            raise ValueError("committee {!r} field display_name {!r} duplicates committee {!r}; each published "
                             "body name must be unique for exact resolution.".format(code, name, display_names[name]))
        display_names[name] = code

    for reference, meeting in meetings.items():
        if meeting.get("meeting_reference") != reference:
            raise ValueError("meetings key {!r} field meeting_reference must equal its key, got {!r}.".format(
                reference, meeting.get("meeting_reference")))
        code = meeting.get("committee_code")
        if code not in committees:
            raise ValueError(
                "meeting {!r} field committee_code {!r} is not a seeded committee; use one of {} or seed the "
                "committee first.".format(reference, code, sorted(committees)))
        if _parse_iso_date(meeting.get("meeting_date")) is None:
            raise ValueError("meeting {!r} field meeting_date must be an exact YYYY-MM-DD date, got {!r}.".format(
                reference, meeting.get("meeting_date")))
        if not re.match(TIME_PATTERN, str(meeting.get("start_time"))):
            raise ValueError("meeting {!r} field start_time must be 24-hour HH:MM, got {!r}.".format(
                reference, meeting.get("start_time")))
        if meeting.get("minutes_revision", 0) < 1:
            raise ValueError("meeting {!r} field minutes_revision must be an integer of at least 1, got {!r}.".format(
                reference, meeting.get("minutes_revision")))
        status = meeting.get("minutes_status")
        approved_on = meeting.get("minutes_approved_on")
        if status == "APPROVED":
            if _parse_iso_date(approved_on) is None:
                raise ValueError("meeting {!r} field minutes_approved_on must be an exact YYYY-MM-DD approval date "
                                 "while minutes_status is APPROVED, got {!r}.".format(reference, approved_on))
        elif status == "DRAFT":
            if approved_on is not None:
                raise ValueError("meeting {!r} field minutes_approved_on must be null while minutes_status is DRAFT, "
                                 "got {!r}.".format(reference, approved_on))

    seen_numbers = {}
    counts = {}
    for key, item in items.items():
        reference = item.get("meeting_reference")
        if reference not in meetings:
            raise ValueError(
                "items key {!r} field meeting_reference {!r} matches no meeting; seed the meeting {!r} first.".format(
                    key, reference, reference))
        expected_key = "{}:{:02d}".format(reference, item.get("item_number") or 0)
        if expected_key != key:
            raise ValueError("items key {!r} must be '<meeting_reference>:<item_number>' such as {!r}.".format(
                key, expected_key))
        pair = (reference, item.get("item_number"))
        if pair in seen_numbers:
            raise ValueError("items field item_number {} appears twice for meeting {!r}; printed item numbers must be "
                             "unique within a meeting.".format(item.get("item_number"), reference))
        seen_numbers[pair] = key
        counts[reference] = counts.get(reference, 0) + 1
        for label in ("title", "discussion_text"):
            _check_minutes_text("items key {!r}".format(key), label, item.get(label))
        if item.get("action") not in ("RECEIVED_AND_FILED", "APPROVED", "APPROVED_AS_AMENDED",
                                      "REFERRED", "TABLED", "NO_ACTION"):
            raise ValueError("items key {!r} field action {!r} is not in the closed action vocabulary.".format(
                key, item.get("action")))
        detail = item.get("exception_detail")
        if detail:
            start = _parse_iso_date(detail.get("travel_start_date"))
            end = _parse_iso_date(detail.get("travel_end_date"))
            if start is None or end is None:
                raise ValueError("items key {!r} field exception_detail travel dates must be exact YYYY-MM-DD "
                                 "dates, got {!r} and {!r}.".format(
                                     key, detail.get("travel_start_date"), detail.get("travel_end_date")))
            if start > end:
                raise ValueError("items key {!r} field exception_detail travel_start_date {} must not be after "
                                 "travel_end_date {}.".format(key, start, end))
            for label in ("traveler_printed_name", "printed_affiliation", "event_name"):
                _check_minutes_text("items key {!r}".format(key), "exception_detail." + label, detail.get(label))
        for pointer in item.get("attachment_pointers") or []:
            segments = pointer.get("folder_path") or []
            if not segments or any(not isinstance(part, str) or part.strip() == "" for part in segments):
                raise ValueError("items key {!r} field attachment_pointers folder_path must hold non-blank display "
                                 "segments root first, got {!r}.".format(key, segments))
            if segments[0] != "Audit Evidence":
                raise ValueError("items key {!r} field attachment_pointers folder_path must start at the evidence "
                                 "root 'Audit Evidence', got {!r}.".format(key, segments[0]))
            if len(segments) >= 5 and segments[2] not in SPELLED_MONTHS:
                raise ValueError("items key {!r} field attachment_pointers folder_path month segment must be a "
                                 "spelled month name such as 'June', got {!r}.".format(key, segments[2]))
            _check_minutes_text("items key {!r}".format(key), "attachment_pointers.attachment_title",
                                pointer.get("attachment_title"))
            for index, part in enumerate(segments):
                _check_minutes_text("items key {!r}".format(key), "attachment_pointers.folder_path[{}]".format(index), part)

    for reference, meeting in meetings.items():
        expected = 0 if meeting.get("minutes_status") == "DRAFT" else counts.get(reference, 0)
        if meeting.get("item_count") != expected:
            raise ValueError("meeting {!r} field item_count must be {} for its current minutes (readable items, or 0 "
                             "while DRAFT), got {!r}.".format(reference, expected, meeting.get("item_count")))

    for key, entry in attendance.items():
        reference = entry.get("meeting_reference")
        if reference not in meetings:
            raise ValueError("attendance key {!r} field meeting_reference {!r} matches no meeting; seed the meeting "
                             "first.".format(key, reference))
        if not str(key).startswith(reference + ":"):
            raise ValueError("attendance key {!r} must be '<meeting_reference>:<sequence>' with meeting_reference "
                             "{!r}.".format(key, reference))
        for label in ("printed_name", "printed_affiliation"):
            _check_minutes_text("attendance key {!r}".format(key), label, entry.get(label))


AUTHORING_POLICY = {
    "seed": ["/committees", "/meetings", "/items", "/attendance"],
    "advance": [],
    "protected": [
        "/current_time",
        "/committees/*/committee_code",
        "/committees/*/display_name",
        "/meetings/*/meeting_reference",
        "/meetings/*/committee_code",
        "/meetings/*/meeting_date",
        "/items/*/meeting_reference",
        "/items/*/item_number",
        "/attendance/*/meeting_reference",
    ],
    "collections": {},
}


# --------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------
class ProbeMinutes:
    """Read-only minutes system of the Reimbursement Review Committee."""

    def __init__(self, config: dict):
        self.config = MinutesState(**config)

    # ------------------------------------------------------------ helpers
    def _meeting_items(self, meeting_reference: str) -> List[MinutesItem]:
        rows = [item for item in self.config.items.values() if item.meeting_reference == meeting_reference]
        return sorted(rows, key=lambda item: (item.item_number))

    def _meeting_attendance(self, meeting_reference: str) -> List[AttendanceEntry]:
        pairs = [(key, entry) for key, entry in self.config.attendance.items()
                 if entry.meeting_reference == meeting_reference]
        pairs.sort(key=lambda pair: pair[0])
        return [entry for _, entry in pairs]

    def _item_count(self, meeting: Meeting) -> int:
        if meeting.minutes_status != "APPROVED":
            return 0
        return len(self._meeting_items(meeting.meeting_reference))

    def _meeting_payload(self, meeting: Meeting) -> dict:
        return {
            "meeting_reference": meeting.meeting_reference,
            "committee_code": meeting.committee_code,
            "meeting_date": meeting.meeting_date,
            "start_time": meeting.start_time,
            "session_type": meeting.session_type,
            "location": meeting.location,
            "minutes_status": meeting.minutes_status,
            "minutes_approved_on": meeting.minutes_approved_on,
            "minutes_revision": meeting.minutes_revision,
            "item_count": self._item_count(meeting),
        }

    def _resolve_meeting_record(self, meeting_reference: str):
        for key, meeting in self.config.meetings.items():
            if meeting.meeting_reference == meeting_reference:
                return meeting
        return None

    # ---- public tools are defined below ----

    @tool
    def resolve_committee(self, committee_name: str) -> dict:
        """Resolve the exact published committee name to its stable committee code.

        This is the only discovery call; it never lists or searches committees. The
        name must be the full published body name exactly as printed on the meeting
        header (for example the body named in an upstream confidential tip); blank,
        whitespace-only and wildcard characters are refused before any lookup.

        Args:
            committee_name: Canonical published committee name, case-sensitive and
                matched exactly with no trimming.

        Returns:
            The matching committee with committee_code (the value resolve_meeting
            requires), display_name, clerk_name and meeting_cadence; otherwise a
            refusal envelope with code VALIDATION_ERROR or NOT_FOUND.
        """
        name, refusal = _exact_text(committee_name, "committee_name")
        if refusal is not None:
            return refusal
        for key, committee in self.config.committees.items():
            if committee.display_name == name:
                return {
                    "committee_code": committee.committee_code,
                    "display_name": committee.display_name,
                    "clerk_name": committee.clerk_name,
                    "meeting_cadence": committee.meeting_cadence,
                }
        return _error(
            "NOT_FOUND",
            "No committee matches the supplied canonical name. Use the full published body name "
            "exactly as it appears on the meeting header.",
            "committee_name",
        )

    @tool
    def resolve_meeting(
        self,
        committee_code: str,
        meeting_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        meeting_reference: Optional[str] = None,
    ) -> dict:
        """Resolve one committee meeting from its code and Denver-local calendar date.

        The date is read as an America/Denver calendar date and is never converted
        from or to UTC. When the committee met more than once on that date the call
        returns requires_selection true with the candidate sessions; re-issue it with
        one returned meeting_reference and the same code and date to receive that
        meeting header. A resolvable meeting whose minutes are still DRAFT is
        returned as a header with minutes_status DRAFT, minutes_approved_on null and
        item_count 0; item and attendance reads stay closed until approval.

        Args:
            committee_code: Stable code returned by resolve_committee, exact match
                only (for example RRC).
            meeting_date: Meeting calendar date in YYYY-MM-DD form, America/Denver.
            meeting_reference: Optional exact session reference taken from a prior
                requires_selection true response; must belong to the supplied code
                and date.

        Returns:
            requires_selection false plus the meeting header (meeting_reference,
            minutes_status, minutes_approved_on, minutes_revision, item_count,
            session_type, start_time, location); or requires_selection true plus a
            sessions array of meeting_reference, session_type, start_time and location.
        """
        code, refusal = _exact_text(committee_code, "committee_code")
        if refusal is not None:
            return refusal
        if not isinstance(meeting_date, str):
            return _error("VALIDATION_ERROR", "meeting_date must be a YYYY-MM-DD date string.", "meeting_date")
        if _parse_iso_date(meeting_date) is None:
            return _error(
                "VALIDATION_ERROR",
                "meeting_date must be an exact calendar date in YYYY-MM-DD form (America/Denver), "
                "for example 2026-06-18; other formats and impossible dates are not reinterpreted.",
                "meeting_date",
            )
        if code not in self.config.committees:
            return _error(
                "NOT_FOUND",
                "No published committee carries the supplied committee_code. Re-read the upstream tip "
                "and resolve the exact published committee name first.",
                "committee_code",
            )
        candidates = [
            meeting for meeting in self.config.meetings.values()
            if meeting.committee_code == code and meeting.meeting_date == meeting_date
        ]
        candidates.sort(key=lambda meeting: meeting.meeting_reference)
        if not candidates:
            return _error(
                "NOT_FOUND",
                "No meeting of the resolved committee was published for the supplied date. Re-read the "
                "upstream tip for the committee and date named there.",
                "meeting_date",
            )
        if meeting_reference is not None:
            reference, refusal = _exact_text(meeting_reference, "meeting_reference")
            if refusal is not None:
                return refusal
            for meeting in candidates:
                if meeting.meeting_reference == reference:
                    return {"requires_selection": False, "meeting": self._meeting_payload(meeting)}
            return _error(
                "NOT_FOUND",
                "The supplied meeting_reference does not belong to the supplied committee_code and "
                "meeting_date. Use only a reference returned for that code and date.",
                "meeting_reference",
            )
        if len(candidates) == 1:
            return {"requires_selection": False, "meeting": self._meeting_payload(candidates[0])}
        return {
            "requires_selection": True,
            "sessions": [
                {
                    "meeting_reference": meeting.meeting_reference,
                    "session_type": meeting.session_type,
                    "start_time": meeting.start_time,
                    "location": meeting.location,
                }
                for meeting in candidates
            ],
        }

    @tool
    def list_meeting_items(self, meeting_reference: str) -> dict:
        """List the ordered item summaries of one approved meeting's minutes.

        The list is bounded to that one meeting and is never paginated, searched by
        title or combined with another meeting. Minutes that are still DRAFT are
        refused with NOT_YET_APPROVED and release no titles; only an APPROVED meeting
        releases its items.

        Args:
            meeting_reference: Exact stable reference returned by resolve_meeting, for
                example RRC-2026-06-18; blank and wildcard values are refused.

        Returns:
            meeting_reference, minutes_revision and items sorted by item_number, each
            with item_number, title, action and has_attachment; otherwise a refusal
            envelope with code VALIDATION_ERROR, NOT_FOUND or NOT_YET_APPROVED.
        """
        reference, refusal = _exact_text(meeting_reference, "meeting_reference")
        if refusal is not None:
            return refusal
        meeting = self._resolve_meeting_record(reference)
        if meeting is None:
            return _error(
                "NOT_FOUND",
                "No published meeting carries the supplied meeting_reference. Use the exact reference "
                "returned by resolve_meeting.",
                "meeting_reference",
            )
        if meeting.minutes_status != "APPROVED":
            return _error(
                "NOT_YET_APPROVED",
                "The minutes of meeting {} are not yet approved, so no item text is published. Re-read "
                "the meeting header later; attendance and item reads open when the committee approves "
                "the minutes.".format(meeting.meeting_reference),
                "meeting_reference",
            )
        return {
            "meeting_reference": meeting.meeting_reference,
            "minutes_revision": meeting.minutes_revision,
            "items": [
                {
                    "item_number": item.item_number,
                    "title": item.title,
                    "action": item.action,
                    "has_attachment": len(item.attachment_pointers) > 0,
                }
                for item in self._meeting_items(meeting.meeting_reference)
            ],
        }

    @tool
    def read_minutes_item(self, meeting_reference: str, item_number: int) -> dict:
        """Read one full approved minutes item, including its attachment pointer.

        The item is read by its printed minutes number within one approved meeting;
        there is no title search and no cross-meeting read. A travel-exception item is
        the only kind that returns exception_detail, and its attachment_pointers carry
        the exact filed packet title and nested evidence-folder segments that the
        records custodian resolves in ProbeFiles. Pointers are version-agnostic: they
        never carry file IDs, file versions, file content, staff IDs, voucher
        references, amounts or tip-source data.

        Args:
            meeting_reference: Exact stable reference returned by resolve_meeting for an
                APPROVED meeting.
            item_number: Printed minutes item number unique within that meeting (an
                integer, not an agenda sequence or a title).

        Returns:
            meeting_reference, minutes_revision, item_number, title, action,
            discussion_text, motion, exception_detail and attachment_pointers; otherwise
            a refusal envelope with code VALIDATION_ERROR, NOT_FOUND or NOT_YET_APPROVED.
        """
        reference, refusal = _exact_text(meeting_reference, "meeting_reference")
        if refusal is not None:
            return refusal
        if isinstance(item_number, bool) or not isinstance(item_number, int):
            return _error("VALIDATION_ERROR", "item_number must be an integer printed minutes item number.",
                          "item_number")
        meeting = self._resolve_meeting_record(reference)
        if meeting is None:
            return _error(
                "NOT_FOUND",
                "No published meeting carries the supplied meeting_reference. Use the exact reference "
                "returned by resolve_meeting.",
                "meeting_reference",
            )
        if meeting.minutes_status != "APPROVED":
            return _error(
                "NOT_YET_APPROVED",
                "The minutes of meeting {} are not yet approved, so no item text is published. Re-read "
                "the meeting header later; item reads open when the committee approves the minutes.".format(
                    meeting.meeting_reference),
                "meeting_reference",
            )
        for item in self._meeting_items(meeting.meeting_reference):
            if item.item_number == item_number:
                return {
                    "meeting_reference": item.meeting_reference,
                    "minutes_revision": meeting.minutes_revision,
                    "item_number": item.item_number,
                    "title": item.title,
                    "action": item.action,
                    "discussion_text": item.discussion_text,
                    "motion": item.motion.model_dump() if item.motion is not None else None,
                    "exception_detail": (
                        item.exception_detail.model_dump() if item.exception_detail is not None else None
                    ),
                    "attachment_pointers": [pointer.model_dump() for pointer in item.attachment_pointers],
                }
        return _error(
            "NOT_FOUND",
            "Meeting {} has no printed minutes item number {}. Use the item numbers listed by "
            "list_meeting_items.".format(meeting.meeting_reference, item_number),
            "item_number",
        )

    @tool
    def read_meeting_attendance(self, meeting_reference: str) -> dict:
        """Read the printed attendance of one approved meeting in printed order.

        Entries are display labels only: a printed name plus printed affiliation, role
        and presence, with no staff ID, email or employee number. There is no
        attendee-name parameter and no cross-meeting attendance query, so namesakes
        cannot be separated here; identity is resolved downstream from an exact staff
        ID and effective travel dates.

        Args:
            meeting_reference: Exact stable reference returned by resolve_meeting for an
                APPROVED meeting; blank and wildcard values are refused.

        Returns:
            meeting_reference, minutes_revision and attendance in printed order, each
            entry with printed_name, printed_affiliation, attendance_role and presence;
            otherwise a refusal envelope with code VALIDATION_ERROR, NOT_FOUND or
            NOT_YET_APPROVED.
        """
        reference, refusal = _exact_text(meeting_reference, "meeting_reference")
        if refusal is not None:
            return refusal
        meeting = self._resolve_meeting_record(reference)
        if meeting is None:
            return _error(
                "NOT_FOUND",
                "No published meeting carries the supplied meeting_reference. Use the exact reference "
                "returned by resolve_meeting.",
                "meeting_reference",
            )
        if meeting.minutes_status != "APPROVED":
            return _error(
                "NOT_YET_APPROVED",
                "The minutes of meeting {} are not yet approved, so attendance is not published. "
                "Re-read the meeting header later; attendance opens when the committee approves the "
                "minutes.".format(meeting.meeting_reference),
                "meeting_reference",
            )
        return {
            "meeting_reference": meeting.meeting_reference,
            "minutes_revision": meeting.minutes_revision,
            "attendance": [
                {
                    "printed_name": entry.printed_name,
                    "printed_affiliation": entry.printed_affiliation,
                    "attendance_role": entry.attendance_role,
                    "presence": entry.presence,
                }
                for entry in self._meeting_attendance(meeting.meeting_reference)
            ],
        }



DATABASE_SCHEMA = [
    Committee,
    Motion,
    ExceptionDetail,
    AttachmentPointer,
    Meeting,
    MinutesItem,
    AttendanceEntry,
    MinutesState,
]

TOOL_CLASS = ProbeMinutes
