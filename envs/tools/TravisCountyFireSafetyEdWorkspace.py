"""Travis County Fire Marshal's Office public-education planning workspace.

The environment reproduces the Community (Public) Education Section of the
Travis County Fire Marshal's Office: draft Fire Prevention Week / wildfire
preparedness campaign materials as WordPress-style posts, take in outreach
requests and youth fire intervention referrals, coordinate school and community
partners, and schedule program sessions and public events on a shared
America/Chicago calendar.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2 models)
# ---------------------------------------------------------------------------

class WpTitle(BaseModel):
    """WordPress-style title object with raw and rendered values."""
    raw: str = Field(default="", description="Raw title text")
    rendered: str = Field(default="", description="Rendered title text")


class WpContentBlock(BaseModel):
    """WordPress-style content/excerpt object."""
    raw: str = Field(default="", description="Raw content text")
    rendered: str = Field(default="", description="Rendered content text")
    protected: bool = Field(default=False, description="Whether the content is protected")


class AssetRevision(BaseModel):
    """A revision snapshot appended on each asset update."""
    id: int = Field(..., ge=0, description="Revision id")
    modified: str = Field(..., description="Modified timestamp (local)")
    modified_gmt: str = Field(..., description="Modified timestamp (UTC)")
    author: str = Field(..., description="Author staff id")
    title_raw: str = Field(default="", description="Title at revision time")
    content_preview: str = Field(default="", description="Content preview at revision time")


class Campaign(BaseModel):
    """A seasonal outreach effort with theme, dates, audiences, and status."""
    campaign_id: str = Field(..., description="Unique primary key, e.g. cmp-2026-fpw")
    name: str = Field(..., description="Display name, e.g. Fire Prevention Week 2026")
    campaign_type: str = Field(..., description="fire_prevention_week | wildfire_preparedness | year_round_safety")
    theme: str = Field(..., description="NFPA campaign theme text")
    fpw_year: Optional[int] = Field(default=None, ge=0, description="FPW year for fire_prevention_week campaigns")
    start_date: str = Field(..., description="YYYY-MM-DD start of the campaign window")
    end_date: str = Field(..., description="YYYY-MM-DD end of the campaign window")
    key_messages: List[str] = Field(default=[], description="Campaign talking points")
    target_audiences: List[str] = Field(default=[], description="Target audience labels")
    status: str = Field(default="planning", description="planning | active | complete (derived from dates)")
    created_at: str = Field(..., description="ISO creation timestamp")
    updated_at: str = Field(..., description="ISO last-updated timestamp")


class Asset(BaseModel):
    """A drafted campaign/outreach material (WordPress REST API post resource)."""
    asset_id: int = Field(..., ge=0, description="Server-assigned WordPress post id")
    campaign_id: str = Field(..., description="Foreign key to Campaign")
    asset_type: str = Field(..., description="press_release | proclamation | event_flyer | social_post | tip_sheet | lesson_plan | family_activity | coloring_sheet")
    title: WpTitle = Field(default_factory=WpTitle, description="WordPress title object")
    content: WpContentBlock = Field(default_factory=WpContentBlock, description="WordPress content object")
    excerpt: WpContentBlock = Field(default_factory=WpContentBlock, description="WordPress excerpt object")
    slug: str = Field(default="", description="URL slug")
    status: str = Field(default="draft", description="WordPress post status: draft | pending | publish | trash")
    type: str = Field(default="post", description="WordPress type")
    author: str = Field(default="", description="Author staff id")
    categories: List[str] = Field(default=[], description="Taxonomy categories")
    tags: List[str] = Field(default=[], description="Tags")
    link: str = Field(default="", description="Public URL built from slug")
    date: str = Field(default="", description="ISO creation datetime (local)")
    date_gmt: str = Field(default="", description="ISO creation datetime (UTC)")
    modified: str = Field(default="", description="ISO last-modified datetime (local)")
    modified_gmt: str = Field(default="", description="ISO last-modified datetime (UTC)")
    revisions: List[AssetRevision] = Field(default=[], description="Revision snapshots, newest first")


class Partner(BaseModel):
    """A school or community partner the education section coordinates with."""
    partner_id: str = Field(..., description="Unique primary key")
    name: str = Field(..., description="Organization display name")
    partner_type: str = Field(..., description="school_district | school | library | senior_center | community_organization | homeowners_association | faith_organization | emergency_services_district | government")
    contact_name: str = Field(default="", description="Primary contact person")
    contact_email: str = Field(default="", description="Primary contact email")
    contact_phone: str = Field(default="", description="Primary contact phone")
    address: str = Field(default="", description="Street address of the site")
    city: str = Field(default="Austin", description="Travis County city")
    esd_id: Optional[str] = Field(default=None, description="Nullable FK to EmergencyServiceDistrict")
    audience_served: str = Field(default="", description="Audience description")
    status: str = Field(default="active", description="active | inactive | pending")
    notes: Optional[str] = Field(default=None, description="Free-form notes")


class OfficeContact(BaseModel):
    """Echoed office contact block on outreach request records."""
    phone: str = Field(..., description="Office phone")
    email: str = Field(..., description="Office email")
    address: str = Field(..., description="Office street address")


class OutreachRequest(BaseModel):
    """An inbound request for public education, partnership tabling, or SIZE evaluation."""
    request_id: str = Field(..., description="Unique primary key, e.g. OER-2026-0012")
    request_type: str = Field(..., description="public_education | partnership_tabling | size_evaluation | general")
    requester_name: str = Field(..., description="Requester contact name")
    requester_email: str = Field(..., description="Requester email")
    requester_phone: str = Field(default="", description="Requester phone")
    organization: str = Field(default="", description="Requester's organization")
    partner_id: Optional[str] = Field(default=None, description="Nullable FK to Partner")
    program_id: Optional[str] = Field(default=None, description="Nullable FK to Program catalog")
    event_details: Optional[str] = Field(default=None, description="Event details for partnership tabling")
    preferred_dates: List[str] = Field(default=[], description="Requested dates as YYYY-MM-DD")
    estimated_audience: int = Field(default=0, ge=0, description="Estimated audience size")
    size_evaluation_address: Optional[str] = Field(default=None, description="Property address required for size_evaluation")
    status: str = Field(default="received", description="received | under_review | approved | declined | scheduled | delivered")
    received_at: str = Field(..., description="ISO intake timestamp")
    response_due_at: str = Field(..., description="received_at plus 5 business days")
    decided_at: Optional[str] = Field(default=None, description="ISO timestamp set on approve/decline")
    office_hours: str = Field(default="Monday - Friday 8:00 am - 4:00 pm", description="Echoed office hours")
    office_contact: OfficeContact = Field(..., description="Echoed office contact block")
    notes: Optional[str] = Field(default=None, description="Free-form notes")


class YouthReferral(BaseModel):
    """A referral into the Youth Fire Intervention Program (ages 5-17)."""
    referral_id: str = Field(..., description="Unique primary key, e.g. YFP-2026-003")
    youth_name: str = Field(..., description="Youth name; may be initials")
    youth_age: int = Field(..., ge=0, description="Must be between 5 and 17 inclusive")
    guardian_name: str = Field(default="", description="Guardian name")
    guardian_phone: str = Field(default="", description="Guardian phone")
    guardian_email: Optional[str] = Field(default=None, description="Guardian email")
    referral_source: str = Field(..., description="fire_service | school | parent_guardian | foster_group_home | law_enforcement_security | court")
    incident_description: str = Field(default="", description="Circumstances of the fire-setting behavior")
    risk_level: str = Field(default="moderate", description="low | moderate | high")
    topics: List[str] = Field(default=[], description="Program topics to cover")
    status: str = Field(default="received", description="received | contacted | session_scheduled | completed | closed")
    assigned_staff: Optional[str] = Field(default=None, description="Nullable FK to StaffMember")
    notes: Optional[str] = Field(default=None, description="Free-form notes")


class ProgramSession(BaseModel):
    """A scheduled delivery of a county workshop/presentation/service."""
    session_id: str = Field(..., description="Unique primary key, e.g. SES-2026-0041")
    program_id: str = Field(..., description="FK to Program catalog")
    request_id: Optional[str] = Field(default=None, description="Nullable FK to OutreachRequest")
    partner_id: str = Field(..., description="FK to Partner")
    presenter: str = Field(..., description="FK to StaffMember")
    location: str = Field(default="", description="Venue or address for delivery")
    start_at: str = Field(..., description="ISO datetime in America/Chicago")
    end_at: str = Field(..., description="ISO datetime in America/Chicago")
    format: str = Field(..., description="presentation | workshop")
    attendees_reached: int = Field(default=0, ge=0, description="Set on completion")
    materials_distributed: int = Field(default=0, ge=0, description="Set on completion")
    status: str = Field(default="scheduled", description="scheduled | in_progress | completed | cancelled")
    notes: Optional[str] = Field(default=None, description="Free-form notes")


class CalendarTime(BaseModel):
    """Google Calendar start/end time object."""
    dateTime: str = Field(..., description="ISO datetime with offset")
    timeZone: str = Field(default="America/Chicago", description="Calendar timezone")


class CalendarPerson(BaseModel):
    """Google Calendar creator/organizer object."""
    id: Optional[str] = Field(default=None, description="Calendar person id")
    email: str = Field(..., description="Email address")
    displayName: str = Field(default="", description="Display name")
    self: bool = Field(default=False, description="Whether the person is the calendar owner")


class CalendarAttendee(BaseModel):
    """Google Calendar attendee object."""
    id: Optional[str] = Field(default=None, description="Attendee id")
    email: str = Field(..., description="Attendee email")
    displayName: str = Field(default="", description="Attendee display name")
    responseStatus: str = Field(default="needsAction", description="needsAction | accepted | declined | tentative")
    optional: bool = Field(default=False, description="Whether attendance is optional")
    resource: bool = Field(default=False, description="Whether the attendee is a resource")


class ReminderOverride(BaseModel):
    """A single reminder override."""
    method: str = Field(default="popup", description="Reminder method")
    minutes: int = Field(default=30, ge=0, description="Minutes before the event")


class Reminders(BaseModel):
    """Google Calendar reminders object."""
    useDefault: bool = Field(default=True, description="Use calendar default reminders")
    overrides: List[ReminderOverride] = Field(default=[], description="Reminder overrides")


class ExtendedProperties(BaseModel):
    """Google Calendar extended properties carrying Travis County metadata."""
    private: Dict[str, str] = Field(default={}, description="Private key/value properties")
    shared: Dict[str, str] = Field(default={}, description="Shared key/value properties")


class PublicEvent(BaseModel):
    """An open-house/demo event on the education calendar (Google Calendar events resource)."""
    kind: str = Field(default="calendar#event", description="Always calendar#event")
    etag: str = Field(..., description="Server etag")
    event_id: str = Field(..., description="Unique primary key; returned as id in the API envelope")
    status: str = Field(default="confirmed", description="confirmed | tentative | cancelled")
    htmlLink: str = Field(..., description="Calendar UI link")
    created: str = Field(..., description="RFC3339 creation datetime")
    updated: str = Field(..., description="RFC3339 last-modification datetime")
    summary: str = Field(..., description="Event title")
    description: Optional[str] = Field(default=None, description="Event description")
    location: Optional[str] = Field(default=None, description="Event location")
    event_type: str = Field(..., description="open_house | school_visit | community_tabling | demo_day")
    start: CalendarTime = Field(..., description="Start time object")
    end: CalendarTime = Field(..., description="End time object")
    transparency: str = Field(default="opaque", description="opaque | transparent")
    visibility: str = Field(default="public", description="default | public | private")
    creator: CalendarPerson = Field(..., description="Creator object")
    organizer: CalendarPerson = Field(..., description="Organizer object")
    attendees: List[CalendarAttendee] = Field(default=[], description="Attendee objects")
    reminders: Reminders = Field(default_factory=Reminders, description="Reminders object")
    eventType: str = Field(default="default", description="Google Calendar eventType value")
    extendedProperties: ExtendedProperties = Field(..., description="Extended properties")
    session_id: Optional[str] = Field(default=None, description="Nullable FK to ProgramSession")


class StaffMember(BaseModel):
    """Education-section staff with approval capabilities and office hours."""
    staff_id: str = Field(..., description="Unique primary key, e.g. STF-02")
    name: str = Field(..., description="Display name")
    title: str = Field(..., description="education_coordinator | public_information_officer | fire_inspector | community_outreach_specialist | wildland_fire_mitigation_specialist")
    email: str = Field(..., description="Office email")
    capabilities: List[str] = Field(default=[], description="Capabilities such as intake, schedule, present, size_evaluation, approve_assets")
    office_hours: str = Field(default="Monday - Friday 8:00 am - 4:00 pm", description="Office hours")


class ActivityLog(BaseModel):
    """Append-only audit trail entry."""
    id: str = Field(..., description="Unique primary key")
    entity_type: str = Field(..., description="Entity type, e.g. asset, request, event")
    entity_id: str = Field(..., description="ID of the affected entity")
    event: str = Field(..., description="Event name")
    at: str = Field(..., description="ISO timestamp")
    detail: Optional[str] = Field(default=None, description="Optional detail")


class Program(BaseModel):
    """A county program catalog entry."""
    program_id: str = Field(..., description="Program catalog key")
    name: str = Field(..., description="Program display name")
    format: str = Field(..., description="presentation | workshop | service")
    duration_min: int = Field(..., ge=0, description="Scheduled duration in minutes")
    description: str = Field(default="", description="Program description")


class EmergencyServiceDistrict(BaseModel):
    """A Travis County Emergency Services District."""
    esd_id: str = Field(..., description="ESD catalog key")
    name: str = Field(..., description="ESD name")
    phone: str = Field(..., description="ESD phone")
    city: str = Field(..., description="Primary city served")


# ---------------------------------------------------------------------------
# Reference data (lookup tables)
# ---------------------------------------------------------------------------

PROGRAM_ROWS = [
    ("prg-home-hardening", "Home Hardening", "workshop", 90, "Step-by-step guidance on strengthening structures and managing vegetation: roof and gutters, vents, siding, porch and deck, and the immediate 0-5 foot zone."),
    ("prg-emergency-preparedness", "Emergency Preparedness", "workshop", 90, "Emergency action plan, household preparedness, and practicing strategies."),
    ("prg-wildfire-101", "Wildfire 101", "presentation", 60, "Fuels, fire behavior, structure ignition, and vocabulary."),
    ("prg-firewise-usa", "Firewise USA® Program", "presentation", 60, "Neighborhood wildfire risk reduction steps."),
    ("prg-size-evaluation", "SIZE (Structure Ignition Zone Evaluation)", "service", 60, "On-property wildfire risk assessment with recommendations."),
    ("prg-youth-fire-intervention", "Youth Fire Intervention Program", "service", 60, "One-on-one intervention for youths 5-17: Fire Dynamics; Fire Safety and Prevention; Legal Consequences; Decision Making; Peer Influence."),
    ("prg-smoke-alarm-demo", "Smoke Alarm & Home Escape Demo", "presentation", 45, "Smoke alarm testing, placement, and home escape planning."),
    ("prg-community-preparedness-series", "Community Emergency Preparedness Series", "workshop", 120, "Three two-hour sessions: services overview, home risk assessment, Take 10 CPR, Stop the Bleed, fire extinguisher training, sheltering in place, and evacuation tabletop."),
]
PROGRAMS: Dict[str, Program] = {r[0]: Program(program_id=r[0], name=r[1], format=r[2], duration_min=r[3], description=r[4]) for r in PROGRAM_ROWS}

ESD_ROWS = [
    ("esd-1", "Lago Vista", "(512) 267-3586", "Lago Vista"),
    ("esd-2", "Pflugerville", "(512) 251-2801", "Pflugerville"),
    ("esd-3", "Oak Hill", "(512) 288-5534", "Oak Hill"),
    ("esd-4", "Travis County Fire Control", "(512) 836-7566", "Austin"),
    ("esd-5", "Manchaca", "(512) 282-7057", "Manchaca"),
    ("esd-6", "Lake Travis Fire and Rescue", "(512) 266-2533", "Lakeway"),
    ("esd-8", "Pedernales", "(512) 264-1476", "Spicewood"),
    ("esd-9", "West Lake", "(512) 539-3400", "West Lake Hills"),
    ("esd-10", "CE-Bar", "(512) 263-7390", "Dripping Springs"),
    ("esd-11", "Travis County Fire Rescue", "(512) 243-3477", "Del Valle"),
    ("esd-12", "Manor", "(512) 272-4995", "Manor"),
    ("esd-14", "Volente", "(512) 258-1114", "Volente"),
]
ESDS: Dict[str, EmergencyServiceDistrict] = {
    r[0]: EmergencyServiceDistrict(esd_id=r[0], name=r[1], phone=r[2], city=r[3]) for r in ESD_ROWS
}

FPW_TOOLKIT_RESOURCES = [
    "Printable Toolkit", "Digital & Social Media Toolkit",
    "Sample press release template", "Sample proclamation template",
    "Customizable event flyer", "Social media graphics and sample posts",
    "Fire Prevention Week tip sheet", "Family activity sheet",
    "Lesson plans", "Coloring sheet",
]

FPW_2026_KEY_MESSAGES = [
    "Use the cord and charger that came with your device or one approved by the manufacturer.",
    "Charge on a hard, flat surface like a table, desk, or bare floor.",
    "Unplug your device when it is fully charged.",
    "Charge large items like e-bikes, scooters, and power tools outside when possible. Do not block exits when charging.",
    "Stop using your device if it feels very hot, starts to swell, smells strange, leaks, smokes, or makes popping or hissing sounds.",
    "When on a plane, keep devices where you can see them while charging.",
]


def _fpw_dates_str(year: int) -> str:
    """Compute the Sunday-Saturday Fire Prevention Week dates containing Oct 9."""
    oct9 = date(year, 10, 9)
    sunday = oct9 - timedelta(days=oct9.weekday() + 1)
    saturday = sunday + timedelta(days=6)
    return f"{sunday.strftime('%B')} {sunday.day}-{saturday.day}, {year}"


_FPW_THEME_TEXTS = {
    2015: "Hear the Beep Where You Sleep",
    2016: "Don't Wait — Check the Date! Replace Smoke Alarms Every 10 Years",
    2017: "Every Second Counts: Plan 2 Ways Out",
    2018: "Look. Listen. Learn.",
    2019: "Not Every Hero Wears a Cape. Plan and Practice Your Escape!",
    2020: "Serve Up Fire Safety in the Kitchen",
    2021: "Learn the Sounds of Fire Safety",
    2022: "Fire Won't Wait, Plan Your Escape",
    2023: "Cooking Safety Starts with YOU. Pay Attention to Fire Prevention",
    2024: "Smoke Alarms: Make Them Work for You!",
    2025: "Charge into Fire Safety™: Lithium-Ion Batteries in the Home",
    2026: "Charge Into Fire Safety™. Safe Charging Is a Superpower",
}

FPW_THEMES: Dict[int, dict] = {}
for _year, _theme in _FPW_THEME_TEXTS.items():
    if _year == 2026:
        FPW_THEMES[_year] = {
            "year": 2026,
            "dates": "October 4-10, 2026",
            "theme": _theme,
            "focus": "Everyday charging habits that can help reduce the risk of lithium-ion battery fires and keep homes and communities safer. Plug in. Power up. Stay safe.",
            "key_messages": list(FPW_2026_KEY_MESSAGES),
            "toolkit_resources": list(FPW_TOOLKIT_RESOURCES),
        }
    else:
        FPW_THEMES[_year] = {
            "year": _year,
            "dates": "October 5-11, 2025" if _year == 2025 else _fpw_dates_str(_year),
            "theme": _theme,
            "focus": f"The NFPA national Fire Prevention Week theme for {_year}.",
            "key_messages": [],
            "toolkit_resources": list(FPW_TOOLKIT_RESOURCES),
        }

ASSET_TEMPLATES: Dict[str, dict] = {
    "press_release": {
        "asset_type": "press_release",
        "name": "Sample press release template",
        "suggested_categories": ["public-education", "fire-prevention-week"],
        "suggested_tags": ["lithium-ion-batteries", "safe-charging"],
        "body_skeleton": "AUSTIN, Texas — The Travis County Fire Marshal's Office announces its Fire Prevention Week public education campaign.",
    },
    "proclamation": {
        "asset_type": "proclamation",
        "name": "Sample proclamation template",
        "suggested_categories": ["public-education"],
        "suggested_tags": ["proclamation", "fire-prevention-week"],
        "body_skeleton": "WHEREAS, the week of October 4-10, 2026 is recognized as Fire Prevention Week…",
    },
    "event_flyer": {
        "asset_type": "event_flyer",
        "name": "Customizable event flyer",
        "suggested_categories": ["events"],
        "suggested_tags": ["open-house", "fire-prevention-week"],
        "body_skeleton": "Join the Travis County Fire Marshal's Office for a free community open house.",
    },
    "social_post": {
        "asset_type": "social_post",
        "name": "Social media graphics and sample posts",
        "suggested_categories": ["social-media"],
        "suggested_tags": ["fire-prevention-week", "safe-charging"],
        "body_skeleton": "Charge into fire safety! #FirePreventionWeek",
    },
    "tip_sheet": {
        "asset_type": "tip_sheet",
        "name": "Fire Prevention Week tip sheet",
        "suggested_categories": ["safety-tips"],
        "suggested_tags": ["fire-prevention-week", "safe-charging"],
        "body_skeleton": "Top tips to stay fire safe during Fire Prevention Week.",
    },
    "lesson_plan": {
        "asset_type": "lesson_plan",
        "name": "Adult/classroom lesson plan (30-min)",
        "suggested_categories": ["schools"],
        "suggested_tags": ["lesson-plan", "schools"],
        "body_skeleton": "30-minute classroom lesson on fire safety and safe charging.",
    },
    "family_activity": {
        "asset_type": "family_activity",
        "name": "Family activity sheet",
        "suggested_categories": ["families"],
        "suggested_tags": ["family-activity"],
        "body_skeleton": "Families: practice your home escape plan and check your smoke alarms.",
    },
    "coloring_sheet": {
        "asset_type": "coloring_sheet",
        "name": "Kids coloring sheet",
        "suggested_categories": ["schools", "families"],
        "suggested_tags": ["coloring-sheet"],
        "body_skeleton": "Color and learn: smoke alarms save lives.",
    },
}

HOLIDAY_ROWS = [
    ("hol-2026-thanksgiving", "Thanksgiving Day", "2026-11-26"),
    ("hol-2026-thanksgiving-friday", "Thanksgiving Friday", "2026-11-27"),
    ("hol-2026-christmas", "Christmas Day", "2026-12-25"),
    ("hol-2027-new-years", "New Year's Day", "2027-01-01"),
    ("hol-2027-mlk", "MLK Day", "2027-01-18"),
    ("hol-2027-presidents", "Presidents' Day", "2027-02-15"),
    ("hol-2027-memorial", "Memorial Day", "2027-05-31"),
    ("hol-2027-juneteenth", "Juneteenth (observed)", "2027-06-19"),
    ("hol-2027-independence", "Independence Day (observed)", "2027-07-05"),
    ("hol-2027-labor", "Labor Day", "2027-09-06"),
]
HOLIDAYS_BY_DATE: Dict[str, str] = {r[2]: r[1] for r in HOLIDAY_ROWS}

REFERRAL_SOURCES = ("fire_service", "school", "parent_guardian", "foster_group_home", "law_enforcement_security", "court")
PARTNER_TYPES = ("school_district", "school", "library", "senior_center", "community_organization", "homeowners_association", "faith_organization", "emergency_services_district", "government")

_PARTNER_ROWS = [
    # School districts
    ("ptr-austin-isd", "Austin ISD", "school_district", "AISD Public Information", "publicinfo@austinisd.org", "(512) 414-1700", "4000 S I-35 Frontage Rd, Austin, TX 78704", "Austin", None, "K-12 students"),
    ("ptr-round-rock-isd", "Round Rock ISD", "school_district", "RRISD Communications", "communications@roundrockisd.org", "(512) 464-5000", "1311 Round Rock Ave, Round Rock, TX 78681", "Round Rock", None, "K-12 students"),
    ("ptr-leander-isd", "Leander ISD", "school_district", "LISD Communications", "communications@leanderisd.org", "(512) 570-0000", "204 W South St, Leander, TX 78641", "Leander", None, "K-12 students"),
    ("ptr-pflugerville-isd", "Pflugerville ISD", "school_district", "PfISD Communications", "communications@pfisd.net", "(512) 594-0000", "1401 W Pecan St, Pflugerville, TX 78660", "Pflugerville", "esd-2", "K-12 students"),
    ("ptr-manor-isd", "Manor ISD", "school_district", "MISD Communications", "communications@manorisd.net", "(512) 278-4000", "10335 US-290, Manor, TX 78653", "Manor", "esd-12", "K-12 students"),
    ("ptr-del-valle-isd", "Del Valle ISD", "school_district", "DVISD Communications", "communications@dvisd.net", "(512) 386-3000", "5301 Ross Rd, Del Valle, TX 78617", "Del Valle", None, "K-12 students"),
    ("ptr-lake-travis-isd", "Lake Travis ISD", "school_district", "LTISD Communications", "communications@ltisdschools.org", "(512) 533-6000", "3322 Ranch Rd 620 S, Austin, TX 78738", "Austin", "esd-6", "K-12 students"),
    ("ptr-eanes-isd", "Eanes ISD", "school_district", "Eanes ISD Communications", "communications@eanesisd.net", "(512) 732-9000", "601 Camp Craft Rd, Austin, TX 78746", "Austin", "esd-9", "K-12 students"),
    ("ptr-dripping-springs-isd", "Dripping Springs ISD", "school_district", "DSISD Communications", "communications@dsisdtx.us", "(512) 858-3000", "510 W Mercer St, Dripping Springs, TX 78620", "Dripping Springs", None, "K-12 students"),
    ("ptr-lago-vista-isd", "Lago Vista ISD", "school_district", "Maria Gonzalez", "mgonzalez@lagovista.tx.schools", "(512) 555-0148", "8033 Bar K Ranch Rd, Lago Vista, TX 78645", "Lago Vista", "esd-1", "K-5 students"),
    ("ptr-coupland-isd", "Coupland ISD", "school_district", "Coupland ISD", "info@couplandisd.org", "(512) 856-2222", "300 School St, Coupland, TX 78615", "Coupland", None, "K-12 students"),
    # Community partners
    ("ptr-lago-vista-library", "Lago Vista Public Library", "library", "Lago Vista Library", "partnerships@lagovista.lib.tx.us", "(512) 267-3868", "205 E Creekview Dr, Lago Vista, TX 78645", "Lago Vista", "esd-1", "all ages"),
    ("ptr-lake-travis-community-library", "Lake Travis Community Library", "library", "Lake Travis Library", "info@laketravislibrary.org", "(512) 263-2885", "1938 Lohmans Crossing Rd, Austin, TX 78734", "Austin", "esd-6", "all ages"),
    ("ptr-westbank-library", "Westbank Community Library District", "library", "Westbank Library", "info@westbanklibrary.com", "(512) 899-3010", "1309 Westbank Dr, Austin, TX 78746", "Austin", "esd-9", "all ages"),
    ("ptr-lakeway-activity-center", "Lakeway Activity Center", "senior_center", "LAC Front Desk", "activities@lakeway-tx.gov", "(512) 261-1010", "105 Cross Creek St, Lakeway, TX 78734", "Lakeway", "esd-6", "residents 55+"),
    ("ptr-steiner-ranch-poa", "Steiner Ranch POA", "homeowners_association", "Steiner Ranch POA", "office@steinerranchpoa.org", "(512) 266-5445", "5416 Steiner Ranch Blvd, Austin, TX 78732", "Austin", "esd-6", "homeowners"),
    ("ptr-apache-shores-poa", "Apache Shores POA", "homeowners_association", "Apache Shores POA", "office@apacheshorespoa.org", "(512) 263-0904", "15401 Apache Shores Dr, Austin, TX 78734", "Austin", "esd-6", "homeowners"),
    ("ptr-red-cross-cstx", "American Red Cross Central & South Texas", "community_organization", "Shelley Wong", "cstx.community@redcross.org", "(512) 928-4271", "2218 S IH-35 Frontage Rd, Austin, TX 78741", "Austin", None, "all ages"),
    ("ptr-safe-kids-cstx", "Safe Kids Central Texas (Dell Children's)", "community_organization", "Safe Kids Coordinator", "safekids@dellchildrens.net", "(512) 324-0000", "4900 Mueller Blvd, Austin, TX 78723", "Austin", None, "families"),
    ("ptr-tamfs", "Texas A&M Forest Service", "government", "TFS Prevention", "prevention@tfs.tamu.edu", "(979) 458-6600", "200 Technology Way, College Station, TX 77845", "College Station", None, "landowners"),
    ("ptr-wildflower-center", "Lady Bird Johnson Wildflower Center", "community_organization", "Education Team", "education@wildflower.org", "(512) 232-0100", "4801 La Crosse Ave, Austin, TX 78739", "Austin", None, "landowners"),
    ("ptr-esd1-cert", "Travis County ESD 1 CERT", "community_organization", "CERT Coordinator", "info@tcesd1.org", "(512) 267-3586", "20624 FM 1431, Lago Vista, TX 78645", "Lago Vista", "esd-1", "residents"),
    ("ptr-capital-rotary", "Rotary Club of Austin", "faith_organization", "Rotary Austin", "programs@austinrotary.org", "(512) 480-0400", "300 W 6th St, Austin, TX 78701", "Austin", None, "community members"),
]


def _build_seed_partners() -> Dict[str, Partner]:
    return {
        r[0]: Partner(
            partner_id=r[0], name=r[1], partner_type=r[2], contact_name=r[3],
            contact_email=r[4], contact_phone=r[5], address=r[6], city=r[7],
            esd_id=r[8], audience_served=r[9], status="active", notes=None,
        )
        for r in _PARTNER_ROWS
    }


def _build_seed_staff() -> Dict[str, StaffMember]:
    rows = [
        ("STF-01", "K. Okafor", "education_coordinator", ["intake", "schedule"]),
        ("STF-02", "M. Delgado", "public_information_officer", ["approve_assets"]),
        ("STF-03", "S. Whitfield", "community_outreach_specialist", ["intake", "schedule"]),
        ("STF-04", "A. Chen", "fire_inspector", ["present"]),
        ("STF-05", "J. Rivers", "fire_inspector", ["present"]),
        ("STF-06", "R. Patel", "wildland_fire_mitigation_specialist", ["present", "size_evaluation"]),
    ]
    return {
        r[0]: StaffMember(
            staff_id=r[0], name=r[1], title=r[2],
            email=f"{r[0].lower()}@traviscountytx.gov",
            capabilities=list(r[3]),
            office_hours="Monday - Friday 8:00 am - 4:00 pm",
        )
        for r in rows
    }


class TravisCountyFireSafetyEdState(BaseModel):
    """Top-level state model holding the full workspace state."""
    current_time: str = Field(default="2026-07-15T10:00:00-05:00", description="Seeded now (America/Chicago)")
    campaigns: Dict[str, Campaign] = Field(default={}, description="Campaigns keyed by campaign_id")
    assets: Dict[int, Asset] = Field(default={}, description="Assets keyed by asset_id")
    partners: Dict[str, Partner] = Field(default_factory=_build_seed_partners, description="Partners keyed by partner_id")
    outreach_requests: Dict[str, OutreachRequest] = Field(default={}, description="Outreach requests keyed by request_id")
    youth_referrals: Dict[str, YouthReferral] = Field(default={}, description="Youth referrals keyed by referral_id")
    program_sessions: Dict[str, ProgramSession] = Field(default={}, description="Program sessions keyed by session_id")
    public_events: Dict[str, PublicEvent] = Field(default={}, description="Public events keyed by event_id")
    staff_members: Dict[str, StaffMember] = Field(default_factory=_build_seed_staff, description="Staff roster keyed by staff_id")
    activity_log: List[ActivityLog] = Field(default=[], description="Append-only audit trail")
    next_asset_id: int = Field(default=127, ge=1, description="Next WordPress post id")
    next_request_seq: int = Field(default=1, ge=1, description="Next outreach request sequence")
    next_session_seq: int = Field(default=1, ge=1, description="Next program session sequence")
    next_referral_seq: int = Field(default=1, ge=1, description="Next youth referral sequence")
    next_event_seq: int = Field(default=1, ge=1, description="Next public event sequence")
    next_revision_id: int = Field(default=1, ge=1, description="Next asset revision id")
    next_log_id: int = Field(default=1, ge=1, description="Next activity log id")


DATABASE_SCHEMA = [
    WpTitle, WpContentBlock, AssetRevision, Campaign, Asset, Partner, OfficeContact,
    OutreachRequest, YouthReferral, ProgramSession, CalendarTime, CalendarPerson,
    CalendarAttendee, ReminderOverride, Reminders, ExtendedProperties, PublicEvent,
    StaffMember, ActivityLog, Program, EmergencyServiceDistrict, TravisCountyFireSafetyEdState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class TravisCountyFireSafetyEdWorkspace:
    """A Travis County Fire Marshal's Office public-education planning workspace."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = TravisCountyFireSafetyEdState(**config)

    # -- helpers ------------------------------------------------------------

    def _refusal(self, code: str, message: str) -> dict:
        return {"error": {"code": code, "message": message}}

    def _now(self) -> str:
        return self.config.current_time

    def _current_date(self) -> date:
        return datetime.fromisoformat(self.config.current_time).date()

    def _log(self, entity_type: str, entity_id: str, event: str, detail: Optional[str] = None) -> ActivityLog:
        log_id = self.config.next_log_id
        self.config.next_log_id += 1
        entry = ActivityLog(
            id=f"log-{log_id:04d}",
            entity_type=entity_type,
            entity_id=entity_id,
            event=event,
            at=self.config.current_time,
            detail=detail,
        )
        self.config.activity_log.append(entry)
        return entry

    def _campaign_status(self, campaign: Campaign) -> str:
        today = self._current_date()
        start = datetime.strptime(campaign.start_date, "%Y-%m-%d").date()
        end = datetime.strptime(campaign.end_date, "%Y-%m-%d").date()
        if today < start:
            return "planning"
        if today > end:
            return "complete"
        return "active"

    def _slugify(self, value: str) -> str:
        value = value.lower()
        value = re.sub(r"[^a-z0-9]+", "-", value)
        return value.strip("-")

    def _humanize_title(self, title: str) -> str:
        return " ".join(word.capitalize() for word in title.split("_"))

    def _add_business_days(self, dt: datetime, days: int) -> datetime:
        result = dt
        added = 0
        while added < days:
            result = result + timedelta(days=1)
            if result.weekday() < 5:
                added += 1
        return result

    def _is_holiday(self, d: date) -> bool:
        return d.isoformat() in HOLIDAYS_BY_DATE

    def _office_hours_ok(self, start_dt: datetime, end_dt: datetime) -> bool:
        if start_dt >= end_dt:
            return False
        if start_dt.date() != end_dt.date():
            return False
        if start_dt.weekday() >= 5 or end_dt.weekday() >= 5:
            return False
        if self._is_holiday(start_dt.date()):
            return False
        if start_dt.time() < time(8, 0) or end_dt.time() > time(16, 0):
            return False
        return True

    def _overlaps(self, s1: datetime, e1: datetime, s2: datetime, e2: datetime) -> bool:
        return s1 < e2 and s2 < e1

    def _staff_busy_blocks(self, staff_id: str, tmin: datetime, tmax: datetime) -> List[dict]:
        blocks = []
        for s in self.config.program_sessions.values():
            if s.presenter != staff_id:
                continue
            if s.status not in ("scheduled", "in_progress"):
                continue
            sdt = datetime.fromisoformat(s.start_at)
            edt = datetime.fromisoformat(s.end_at)
            if self._overlaps(tmin, tmax, sdt, edt):
                blocks.append({"start": s.start_at, "end": s.end_at})
        blocks.sort(key=lambda b: b["start"])
        return blocks

    def _next_campaign_id(self, campaign_type: str, start_date: str) -> str:
        year = start_date[:4]
        suffix = {"fire_prevention_week": "fpw", "wildfire_preparedness": "wildfire", "year_round_safety": "yrs"}[campaign_type]
        base = f"cmp-{year}-{suffix}"
        candidate = base
        n = 2
        while candidate in self.config.campaigns:
            candidate = f"{base}-{n}"
            n += 1
        return candidate

    def _next_request_id(self) -> str:
        year = self._current_date().year
        seq = self.config.next_request_seq
        self.config.next_request_seq += 1
        return f"OER-{year}-{seq:04d}"

    def _next_session_id(self) -> str:
        year = self._current_date().year
        seq = self.config.next_session_seq
        self.config.next_session_seq += 1
        return f"SES-{year}-{seq:04d}"

    def _next_referral_id(self) -> str:
        year = self._current_date().year
        seq = self.config.next_referral_seq
        self.config.next_referral_seq += 1
        return f"YFP-{year}-{seq:03d}"

    def _next_event_id(self) -> str:
        seq = self.config.next_event_seq
        self.config.next_event_seq += 1
        x = (seq * 1103515245 + 12345) % 2147483648
        chars = "0123456789abcdefghijklmnopqrstuvwxyz"
        out = []
        for _ in range(10):
            x = (x * 1103515245 + 12345) % 2147483648
            out.append(chars[x % 36])
        return "evt_" + "".join(out)

    def _event_etag(self, event_id: str) -> str:
        total = sum((i + 1) * ord(ch) for i, ch in enumerate(event_id))
        num = (3100000000000000 + total * 977) % 10**16
        return f'"{num}"'

    def _fmt_local(self, dt: datetime) -> str:
        return dt.replace(tzinfo=None).strftime("%Y-%m-%dT%H:%M:%S")

    def _fmt_gmt(self, dt: datetime) -> str:
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")

    def _fmt_utc_ms(self, dt: datetime) -> str:
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    def _render_preview(self, raw: str) -> str:
        if raw.startswith("<p>") and raw.endswith("</p>"):
            inner = raw[3:-4]
            if len(inner) > 140:
                inner = inner[:137] + "..."
            return "<p>" + inner + "</p>"
        return raw

    def _default_asset_title(self, template: dict, campaign: Campaign, year: int) -> str:
        t = template["asset_type"]
        if t == "press_release":
            if campaign.campaign_type == "fire_prevention_week":
                return "Travis County Fire Marshal's Office Urges Residents to 'Charge Into Fire Safety' This Fire Prevention Week"
            return f"Travis County Fire Marshal's Office Announces {campaign.name}"
        if t == "proclamation":
            if campaign.campaign_type == "fire_prevention_week":
                return f"Proclamation Recognizing Fire Prevention Week {year}"
            return f"Proclamation for {campaign.name}"
        if t == "event_flyer":
            if campaign.campaign_type == "fire_prevention_week":
                return f"Fire Prevention Week {year} Open House Flyer"
            return f"{campaign.name} Event Flyer"
        if t == "social_post":
            if campaign.campaign_type == "fire_prevention_week":
                return f"Social Post — Fire Prevention Week {year}"
            return f"{campaign.name} Social Post"
        if t == "tip_sheet":
            if campaign.campaign_type == "fire_prevention_week":
                return f"Fire Prevention Week {year} Tip Sheet"
            return f"{campaign.name} Tip Sheet"
        if t == "lesson_plan":
            if campaign.campaign_type == "fire_prevention_week":
                return f"Fire Prevention Week {year} Lesson Plan"
            return f"{campaign.name} Lesson Plan"
        if t == "family_activity":
            if campaign.campaign_type == "fire_prevention_week":
                return f"Fire Prevention Week {year} Family Activity Sheet"
            return f"{campaign.name} Family Activity Sheet"
        if t == "coloring_sheet":
            if campaign.campaign_type == "fire_prevention_week":
                return f"Fire Prevention Week {year} Coloring Sheet"
            return f"{campaign.name} Coloring Sheet"
        return f"{campaign.name} {template['name']}"

    def _render_asset_content(self, template: dict, campaign: Campaign, year: int, key_msgs: List[str]) -> str:
        t = template["asset_type"]
        theme = campaign.theme
        if campaign.campaign_type == "fire_prevention_week":
            dates = f"Fire Prevention Week is October 4-10, {year}"
        else:
            dates = campaign.name
        k1 = key_msgs[0] if key_msgs else "Use the cord and charger that came with your device"
        k2 = key_msgs[1] if len(key_msgs) > 1 else "charge on a hard, flat surface"
        k3 = key_msgs[2] if len(key_msgs) > 2 else "unplug when fully charged"
        if t == "press_release":
            return (f"<p>AUSTIN, Texas — The Travis County Fire Marshal's Office reminds residents that {dates}, "
                    f"and this year's theme is '{theme}.' {k1}, {k2}, and {k3}.</p>")
        if t == "proclamation":
            return (f"<p>WHEREAS, the week of October 4-10, {year} is recognized as Fire Prevention Week; and "
                    f"WHEREAS, the Travis County Fire Marshal's Office is committed to public fire safety education "
                    f"with the theme '{theme}'; now, therefore, the Travis County Commissioners Court proclaims "
                    f"Fire Prevention Week {year} in Travis County.</p>")
        if t == "event_flyer":
            return (f"<p>Join the Travis County Fire Marshal's Office for a free community open house during "
                    f"Fire Prevention Week {year}. Theme: '{theme}'. Activities for all ages, smoke alarm demos, "
                    f"and fire extinguisher training.</p>")
        if t == "social_post":
            msg = key_msgs[0] if key_msgs else "Charge on a hard, flat surface and unplug when fully charged."
            return f"<p>Charge into fire safety! {theme} {msg} #FirePreventionWeek</p>"
        if t == "tip_sheet":
            tips = "; ".join(key_msgs) if key_msgs else "Charge on a hard, flat surface; unplug when fully charged; keep devices away from exits."
            return f"<p>Top Fire Prevention Week {year} tips: {tips}.</p>"
        if t == "lesson_plan":
            return f"<p>30-minute classroom lesson on {theme}. Objectives: students identify safe charging habits and practice a home escape plan.</p>"
        if t == "family_activity":
            return f"<p>Families: draw your home escape plan, check your smoke alarms, and talk about {theme}.</p>"
        if t == "coloring_sheet":
            return f"<p>Color the fire safety scene and learn: smoke alarms save lives. {theme}</p>"
        return f"<p>{template['body_skeleton']}</p>"

    def _default_asset_slug(self, template: dict, campaign: Campaign, year: int) -> str:
        t = template["asset_type"]
        if t == "press_release":
            if campaign.campaign_type == "fire_prevention_week":
                return f"travis-county-fire-marshal-announces-fire-prevention-week-{year}"
            return f"travis-county-fire-marshal-announces-{self._slugify(campaign.name)}"
        if t == "proclamation":
            if campaign.campaign_type == "fire_prevention_week":
                return f"proclamation-fire-prevention-week-{year}"
            return f"proclamation-{self._slugify(campaign.name)}"
        if t == "event_flyer":
            if campaign.campaign_type == "fire_prevention_week":
                return f"fire-prevention-week-{year}-open-house-flyer"
            return f"{self._slugify(campaign.name)}-event-flyer"
        if t == "social_post":
            if campaign.campaign_type == "fire_prevention_week":
                return f"social-post-fire-prevention-week-{year}"
            return f"{self._slugify(campaign.name)}-social-post"
        if t == "tip_sheet":
            if campaign.campaign_type == "fire_prevention_week":
                return f"fire-prevention-week-{year}-tip-sheet"
            return f"{self._slugify(campaign.name)}-tip-sheet"
        if t == "lesson_plan":
            if campaign.campaign_type == "fire_prevention_week":
                return f"fire-prevention-week-{year}-lesson-plan"
            return f"{self._slugify(campaign.name)}-lesson-plan"
        if t == "family_activity":
            if campaign.campaign_type == "fire_prevention_week":
                return f"fire-prevention-week-{year}-family-activity"
            return f"{self._slugify(campaign.name)}-family-activity"
        if t == "coloring_sheet":
            if campaign.campaign_type == "fire_prevention_week":
                return f"fire-prevention-week-{year}-coloring-sheet"
            return f"{self._slugify(campaign.name)}-coloring-sheet"
        return f"{self._slugify(campaign.name)}-asset"

    def _person_out(self, p: CalendarPerson) -> dict:
        d = {"email": p.email, "displayName": p.displayName, "self": p.self}
        if p.id is not None:
            d["id"] = p.id
        return d

    def _attendee_out(self, a: CalendarAttendee) -> dict:
        d = {"email": a.email, "displayName": a.displayName, "responseStatus": a.responseStatus}
        if a.id is not None:
            d["id"] = a.id
        if a.optional:
            d["optional"] = True
        if a.resource:
            d["resource"] = True
        return d

    def _event_out(self, ev: PublicEvent) -> dict:
        return {
            "kind": ev.kind,
            "etag": ev.etag,
            "id": ev.event_id,
            "status": ev.status,
            "htmlLink": ev.htmlLink,
            "created": ev.created,
            "updated": ev.updated,
            "summary": ev.summary,
            "description": ev.description,
            "location": ev.location,
            "creator": self._person_out(ev.creator),
            "organizer": self._person_out(ev.organizer),
            "start": ev.start.model_dump(),
            "end": ev.end.model_dump(),
            "transparency": ev.transparency,
            "visibility": ev.visibility,
            "attendees": [self._attendee_out(a) for a in ev.attendees],
            "reminders": ev.reminders.model_dump(),
            "eventType": ev.eventType,
            "extendedProperties": ev.extendedProperties.model_dump(),
        }

    # -- campaigns & assets -------------------------------------------------

    @tool
    def list_campaigns(self, status: Optional[str] = None) -> dict:
        """List campaigns with their derived lifecycle status.

        Args:
            status: Optional filter by derived status (planning, active, complete).

        Returns:
            Dictionary with a sorted campaigns list.
        """
        campaigns = []
        for c in self.config.campaigns.values():
            s = self._campaign_status(c)
            if status is not None and s != status:
                continue
            campaigns.append({
                "campaign_id": c.campaign_id,
                "name": c.name,
                "campaign_type": c.campaign_type,
                "theme": c.theme,
                "start_date": c.start_date,
                "end_date": c.end_date,
                "status": s,
            })
        campaigns.sort(key=lambda x: x["campaign_id"])
        return {"campaigns": campaigns}

    @tool
    def get_campaign(self, campaign_id: str) -> dict:
        """Get a campaign with derived status and linked asset counts.

        Args:
            campaign_id: Campaign primary key.

        Returns:
            Dictionary with the campaign and its asset_counts.
        """
        campaign = self.config.campaigns.get(campaign_id)
        if campaign is None:
            return self._refusal("CampaignNotFound", "Campaign does not exist")
        asset_counts = {"draft": 0, "pending": 0, "publish": 0, "trash": 0}
        for a in self.config.assets.values():
            if a.campaign_id == campaign_id and a.status in asset_counts:
                asset_counts[a.status] += 1
        out = campaign.model_dump()
        out["status"] = self._campaign_status(campaign)
        out["asset_counts"] = asset_counts
        return out

    @tool
    def create_campaign(self, name: str, campaign_type: str, theme: str, start_date: str, end_date: str,
                        key_messages: Optional[List[str]] = None, target_audiences: Optional[List[str]] = None) -> dict:
        """Create a campaign with derived status planning.

        Args:
            name: Campaign display name.
            campaign_type: fire_prevention_week | wildfire_preparedness | year_round_safety.
            theme: NFPA campaign theme text.
            start_date: YYYY-MM-DD start of campaign window.
            end_date: YYYY-MM-DD end of campaign window.
            key_messages: Optional talking points.
            target_audiences: Optional audience labels.

        Returns:
            Dictionary with the created campaign.
        """
        if not theme or not theme.strip():
            return self._refusal("ValidationError", "end_date must be after start_date and theme is required")
        if campaign_type not in ("fire_prevention_week", "wildfire_preparedness", "year_round_safety"):
            return self._refusal("ValidationError", "end_date must be after start_date and theme is required")
        try:
            s = datetime.strptime(start_date, "%Y-%m-%d").date()
            e = datetime.strptime(end_date, "%Y-%m-%d").date()
        except ValueError:
            return self._refusal("ValidationError", "end_date must be after start_date and theme is required")
        if e <= s:
            return self._refusal("ValidationError", "end_date must be after start_date and theme is required")
        campaign_id = self._next_campaign_id(campaign_type, start_date)
        fpw_year = int(start_date[:4]) if campaign_type == "fire_prevention_week" else None
        now = self._now()
        campaign = Campaign(
            campaign_id=campaign_id,
            name=name,
            campaign_type=campaign_type,
            theme=theme,
            fpw_year=fpw_year,
            start_date=start_date,
            end_date=end_date,
            key_messages=list(key_messages or []),
            target_audiences=list(target_audiences or []),
            status="planning",
            created_at=now,
            updated_at=now,
        )
        self.config.campaigns[campaign_id] = campaign
        self._log("campaign", campaign_id, "campaign_created")
        derived_status = self._campaign_status(campaign)
        campaign.status = derived_status
        out = campaign.model_dump()
        out["status"] = derived_status
        return out

    @tool
    def get_fire_prevention_week_theme(self, year: int = 2026) -> dict:
        """Look up the NFPA Fire Prevention Week theme block for a year.

        Args:
            year: Fire Prevention Week year in the NFPA catalog.

        Returns:
            Dictionary with year, dates, theme, focus, key_messages, and toolkit_resources.
        """
        if year not in FPW_THEMES:
            return self._refusal("ThemeNotFound", "No Fire Prevention Week theme for that year")
        return FPW_THEMES[year]

    @tool
    def list_asset_templates(self, asset_type: Optional[str] = None) -> dict:
        """List NFPA FPW toolkit asset templates.

        Args:
            asset_type: Optional template type filter.

        Returns:
            Dictionary with a templates list.
        """
        if asset_type is not None and asset_type not in ASSET_TEMPLATES:
            return self._refusal("ValidationError", "Unknown asset_type")
        templates = []
        for t in ASSET_TEMPLATES.values():
            if asset_type is not None and t["asset_type"] != asset_type:
                continue
            templates.append({
                "asset_type": t["asset_type"],
                "name": t["name"],
                "suggested_categories": list(t["suggested_categories"]),
                "body_skeleton": t["body_skeleton"],
            })
        templates.sort(key=lambda x: x["asset_type"])
        return {"templates": templates}

    @tool
    def create_asset(self, campaign_id: str, asset_type: str, title: Optional[str] = None,
                     content: Optional[str] = None, categories: Optional[List[str]] = None,
                     tags: Optional[List[str]] = None) -> dict:
        """Create a WordPress-style draft asset for an existing campaign.

        Args:
            campaign_id: Target campaign.
            asset_type: Asset type from the FPW toolkit.
            title: Optional post title; defaults to the template title.
            content: Optional HTML content; defaults to the rendered template body.
            categories: Optional category slugs.
            tags: Optional tag slugs.

        Returns:
            Dictionary with the created asset.
        """
        campaign = self.config.campaigns.get(campaign_id)
        if campaign is None:
            return self._refusal("CampaignNotFound", "Campaign does not exist")
        if asset_type not in ASSET_TEMPLATES:
            return self._refusal("UnknownAssetType", "Unknown asset type")
        template = ASSET_TEMPLATES[asset_type]
        dt = datetime.fromisoformat(self._now())
        year = campaign.fpw_year or dt.year
        key_msgs = list(campaign.key_messages or [])
        if not key_msgs and campaign.campaign_type == "fire_prevention_week" and campaign.fpw_year and campaign.fpw_year in FPW_THEMES:
            key_msgs = list(FPW_THEMES[campaign.fpw_year].get("key_messages", []))
        final_title = title if title is not None else self._default_asset_title(template, campaign, year)
        final_content = content if content is not None else self._render_asset_content(template, campaign, year, key_msgs)
        final_categories = list(categories) if categories is not None else list(template["suggested_categories"])
        final_tags = list(tags) if tags is not None else list(template.get("suggested_tags", []))
        if title is not None:
            slug = self._slugify(title)
        else:
            slug = self._default_asset_slug(template, campaign, year)
        asset_id = self.config.next_asset_id
        self.config.next_asset_id += 1
        asset = Asset(
            asset_id=asset_id,
            campaign_id=campaign_id,
            asset_type=asset_type,
            title=WpTitle(raw=final_title, rendered=final_title),
            content=WpContentBlock(raw=final_content, rendered=self._render_preview(final_content), protected=False),
            excerpt=WpContentBlock(raw="", rendered="", protected=False),
            slug=slug,
            status="draft",
            type="post",
            author="STF-01",
            categories=final_categories,
            tags=final_tags,
            link=f"https://traviscountytx.gov/fire-marshal/prevention/news/{slug}",
            date=self._fmt_local(dt),
            date_gmt=self._fmt_gmt(dt),
            modified=self._fmt_local(dt),
            modified_gmt=self._fmt_gmt(dt),
            revisions=[],
        )
        self.config.assets[asset_id] = asset
        self._log("asset", str(asset_id), "asset_created")
        out = asset.model_dump()
        out["revisions"] = {"count": 0}
        return out

    @tool
    def get_asset(self, asset_id: int) -> dict:
        """Retrieve a full asset including its revisions.

        Args:
            asset_id: Asset post ID.

        Returns:
            Dictionary with the full asset.
        """
        asset = self.config.assets.get(asset_id)
        if asset is None:
            return self._refusal("AssetNotFound", "Asset does not exist")
        return asset.model_dump()

    @tool
    def update_asset(self, asset_id: int, title: Optional[str] = None, content: Optional[str] = None,
                     excerpt: Optional[str] = None, slug: Optional[str] = None,
                     categories: Optional[List[str]] = None, tags: Optional[List[str]] = None) -> dict:
        """Update a draft or pending asset and append a revision snapshot.

        Args:
            asset_id: Asset post ID.
            title: Optional new title.
            content: Optional new content.
            excerpt: Optional new excerpt.
            slug: Optional new slug.
            categories: Optional replacement categories.
            tags: Optional replacement tags.

        Returns:
            Dictionary with the updated asset.
        """
        asset = self.config.assets.get(asset_id)
        if asset is None:
            return self._refusal("AssetNotFound", "Asset does not exist")
        if asset.status not in ("draft", "pending"):
            return self._refusal("NotEditable", "Publish or trash assets cannot be edited")
        dt = datetime.fromisoformat(self._now())
        local = self._fmt_local(dt)
        gmt = self._fmt_gmt(dt)
        prev_title = asset.title.raw
        prev_content = asset.content.raw
        if title is not None:
            asset.title = WpTitle(raw=title, rendered=title)
            if slug is None:
                asset.slug = self._slugify(title)
        if content is not None:
            asset.content = WpContentBlock(raw=content, rendered=self._render_preview(content), protected=False)
        if excerpt is not None:
            asset.excerpt = WpContentBlock(raw=excerpt, rendered=excerpt, protected=False)
        if slug is not None:
            asset.slug = slug
        if categories is not None:
            asset.categories = list(categories)
        if tags is not None:
            asset.tags = list(tags)
        revision = AssetRevision(
            id=self.config.next_revision_id,
            modified=local,
            modified_gmt=gmt,
            author=asset.author,
            title_raw=prev_title,
            content_preview=prev_content[:120],
        )
        self.config.next_revision_id += 1
        asset.revisions.insert(0, revision)
        asset.modified = local
        asset.modified_gmt = gmt
        asset.link = f"https://traviscountytx.gov/fire-marshal/prevention/news/{asset.slug}"
        self._log("asset", str(asset_id), "asset_updated")
        return asset.model_dump()

    @tool
    def submit_asset(self, asset_id: int) -> dict:
        """Transition an asset from draft to pending review.

        Args:
            asset_id: Asset post ID.

        Returns:
            Dictionary with asset id and new status.
        """
        asset = self.config.assets.get(asset_id)
        if asset is None:
            return self._refusal("AssetNotFound", "Asset does not exist")
        if asset.status != "draft":
            return self._refusal("InvalidAssetState", "Only draft assets can be submitted")
        asset.status = "pending"
        self._log("asset", str(asset_id), "asset_submitted")
        return {"asset_id": asset_id, "status": "pending"}

    @tool
    def approve_asset(self, asset_id: int, reviewer: str) -> dict:
        """Approve a pending asset; requires a reviewer with approve_assets capability.

        Args:
            asset_id: Asset post ID.
            reviewer: StaffMember reviewer ID.

        Returns:
            Dictionary with asset id, new status, link, and approver info.
        """
        asset = self.config.assets.get(asset_id)
        if asset is None:
            return self._refusal("AssetNotFound", "Asset does not exist")
        if asset.status != "pending":
            return self._refusal("NotPending", "Only pending assets can be approved")
        staff = self.config.staff_members.get(reviewer)
        if staff is None or "approve_assets" not in staff.capabilities:
            return self._refusal("PioApprovalRequired", "Only the Public Information Officer can approve assets")
        asset.status = "publish"
        self._log("asset", str(asset_id), "asset_approved", detail=reviewer)
        return {
            "asset_id": asset_id,
            "status": "publish",
            "link": asset.link,
            "approved_by": {"staff_id": staff.staff_id, "title": self._humanize_title(staff.title)},
        }

    @tool
    def reject_asset(self, asset_id: int, comment: Optional[str] = None) -> dict:
        """Reject a pending asset back to draft.

        Args:
            asset_id: Asset post ID.
            comment: Optional rejection comment.

        Returns:
            Dictionary with asset id and new status.
        """
        asset = self.config.assets.get(asset_id)
        if asset is None:
            return self._refusal("AssetNotFound", "Asset does not exist")
        if asset.status != "pending":
            return self._refusal("NotPending", "Only pending assets can be rejected")
        asset.status = "draft"
        self._log("asset", str(asset_id), "asset_rejected", detail=comment)
        return {"asset_id": asset_id, "status": "draft"}

    @tool
    def list_assets(self, campaign_id: Optional[str] = None, asset_type: Optional[str] = None,
                    status: Optional[str] = None) -> dict:
        """List assets, newest first, filtered by campaign, type, and status.

        Args:
            campaign_id: Optional campaign filter.
            asset_type: Optional asset type filter.
            status: Optional status filter.

        Returns:
            Dictionary with an assets list.
        """
        if campaign_id is not None and campaign_id not in self.config.campaigns:
            return self._refusal("CampaignNotFound", "Campaign does not exist")
        assets = []
        for a in self.config.assets.values():
            if campaign_id is not None and a.campaign_id != campaign_id:
                continue
            if asset_type is not None and a.asset_type != asset_type:
                continue
            if status is not None and a.status != status:
                continue
            assets.append({"asset_id": a.asset_id, "campaign_id": a.campaign_id, "asset_type": a.asset_type, "status": a.status})
        assets.sort(key=lambda x: x["asset_id"], reverse=True)
        return {"assets": assets}

    @tool
    def get_asset_revisions(self, asset_id: int) -> dict:
        """Retrieve the revision list for an asset.

        Args:
            asset_id: Asset post ID.

        Returns:
            Dictionary with the asset id and its revisions.
        """
        asset = self.config.assets.get(asset_id)
        if asset is None:
            return self._refusal("AssetNotFound", "Asset does not exist")
        return {"asset_id": asset_id, "revisions": [r.model_dump() for r in asset.revisions]}

    # -- partners -----------------------------------------------------------

    @tool
    def list_partners(self, partner_type: Optional[str] = None, status: Optional[str] = None) -> dict:
        """List partners filtered by type and status.

        Args:
            partner_type: Optional partner type filter.
            status: Optional status filter.

        Returns:
            Dictionary with a partners list.
        """
        partners = []
        for p in self.config.partners.values():
            if partner_type is not None and p.partner_type != partner_type:
                continue
            if status is not None and p.status != status:
                continue
            partners.append({"partner_id": p.partner_id, "name": p.name, "partner_type": p.partner_type, "status": p.status})
        partners.sort(key=lambda x: x["partner_id"])
        return {"partners": partners}

    @tool
    def get_partner(self, partner_id: str) -> dict:
        """Get a partner.

        Args:
            partner_id: Partner primary key.

        Returns:
            Dictionary with the partner.
        """
        partner = self.config.partners.get(partner_id)
        if partner is None:
            return self._refusal("PartnerNotFound", "Partner does not exist")
        return partner.model_dump()

    @tool
    def create_partner(self, name: str, partner_type: str, contact_name: str, contact_email: str,
                       contact_phone: Optional[str] = None, address: Optional[str] = None,
                       city: Optional[str] = None, esd_id: Optional[str] = None,
                       audience_served: Optional[str] = None) -> dict:
        """Create a new active partner.

        Args:
            name: Organization name.
            partner_type: Enum partner type.
            contact_name: Primary contact name.
            contact_email: Primary contact email.
            contact_phone: Optional contact phone.
            address: Optional street address.
            city: Optional city (default Austin).
            esd_id: Optional ESD jurisdiction id.
            audience_served: Optional audience description.

        Returns:
            Dictionary with the created partner.
        """
        if esd_id is not None and esd_id not in ESDS:
            return self._refusal("EsdNotFound", "Unknown Emergency Services District")
        if not name or not partner_type or not contact_name or not contact_email:
            return self._refusal("ValidationError", "name, partner_type, contact_name, and contact_email are required")
        if partner_type not in PARTNER_TYPES:
            return self._refusal("ValidationError", "Unknown partner_type")
        base = "ptr-" + self._slugify(name)
        partner_id = base
        n = 2
        while partner_id in self.config.partners:
            partner_id = f"{base}-{n}"
            n += 1
        partner = Partner(
            partner_id=partner_id,
            name=name,
            partner_type=partner_type,
            contact_name=contact_name,
            contact_email=contact_email,
            contact_phone=contact_phone or "",
            address=address or "",
            city=city or "Austin",
            esd_id=esd_id,
            audience_served=audience_served or "",
            status="active",
            notes=None,
        )
        self.config.partners[partner_id] = partner
        self._log("partner", partner_id, "partner_created")
        return {"partner_id": partner_id, "name": name, "partner_type": partner_type, "status": "active"}

    @tool
    def update_partner(self, partner_id: str, contact_name: Optional[str] = None, contact_email: Optional[str] = None,
                       contact_phone: Optional[str] = None, address: Optional[str] = None, city: Optional[str] = None,
                       esd_id: Optional[str] = None, audience_served: Optional[str] = None,
                       status: Optional[str] = None, notes: Optional[str] = None) -> dict:
        """Update partner fields.

        Args:
            partner_id: Partner to update.
            contact_name: Optional new contact name.
            contact_email: Optional new contact email.
            contact_phone: Optional new contact phone.
            address: Optional new address.
            city: Optional new city.
            esd_id: Optional new ESD id.
            audience_served: Optional new audience description.
            status: Optional new status.
            notes: Optional new notes.

        Returns:
            Dictionary with the updated partner.
        """
        partner = self.config.partners.get(partner_id)
        if partner is None:
            return self._refusal("PartnerNotFound", "Partner does not exist")
        if esd_id is not None and esd_id not in ESDS:
            return self._refusal("EsdNotFound", "Unknown Emergency Services District")
        if contact_name is not None:
            partner.contact_name = contact_name
        if contact_email is not None:
            partner.contact_email = contact_email
        if contact_phone is not None:
            partner.contact_phone = contact_phone
        if address is not None:
            partner.address = address
        if city is not None:
            partner.city = city
        if esd_id is not None:
            partner.esd_id = esd_id
        if audience_served is not None:
            partner.audience_served = audience_served
        if status is not None:
            partner.status = status
        if notes is not None:
            partner.notes = notes
        self._log("partner", partner_id, "partner_updated")
        return partner.model_dump()

    # -- staff ---------------------------------------------------------------

    @tool
    def list_staff_members(self, capability: Optional[str] = None) -> dict:
        """List education-section staff, optionally filtered by capability.

        Args:
            capability: Optional capability filter, e.g. approve_assets, schedule.

        Returns:
            Dictionary with a staff list.
        """
        staff = []
        for s in self.config.staff_members.values():
            if capability is not None and capability not in s.capabilities:
                continue
            staff.append({
                "staff_id": s.staff_id,
                "name": s.name,
                "title": self._humanize_title(s.title),
                "email": s.email,
                "capabilities": list(s.capabilities),
                "office_hours": s.office_hours,
            })
        staff.sort(key=lambda x: x["staff_id"])
        return {"staff": staff}

    @tool
    def get_staff_member(self, staff_id: str) -> dict:
        """Get a single education-section staff member.

        Args:
            staff_id: StaffMember primary key.

        Returns:
            Dictionary with the staff member.
        """
        s = self.config.staff_members.get(staff_id)
        if s is None:
            return self._refusal("StaffNotFound", "Staff member does not exist")
        return {
            "staff_id": s.staff_id,
            "name": s.name,
            "title": self._humanize_title(s.title),
            "email": s.email,
            "capabilities": list(s.capabilities),
            "office_hours": s.office_hours,
        }

    # -- requests & referrals ------------------------------------------------

    @tool
    def create_outreach_request(self, request_type: str, requester_name: str, requester_email: str,
                                requester_phone: Optional[str] = None, organization: Optional[str] = None,
                                partner_id: Optional[str] = None, program_id: Optional[str] = None,
                                event_details: Optional[str] = None, preferred_dates: Optional[List[str]] = None,
                                estimated_audience: int = 0, size_evaluation_address: Optional[str] = None) -> dict:
        """Create an inbound outreach request with status received.

        Args:
            request_type: public_education | partnership_tabling | size_evaluation | general.
            requester_name: Requester name.
            requester_email: Requester email.
            requester_phone: Optional requester phone.
            organization: Optional requester organization.
            partner_id: Optional related Partner.
            program_id: Optional Program catalog id (required for public_education).
            event_details: Optional event details for tabling.
            preferred_dates: Optional future preferred dates.
            estimated_audience: Estimated audience size.
            size_evaluation_address: Optional property address (required for size_evaluation).

        Returns:
            Dictionary with the created request.
        """
        if request_type not in ("public_education", "partnership_tabling", "size_evaluation", "general"):
            return self._refusal("ValidationError", "Unknown request_type")
        if request_type == "public_education" and not program_id:
            return self._refusal("ProgramRequired", "public_education requests require a program_id")
        if request_type == "size_evaluation" and not size_evaluation_address:
            return self._refusal("SizeAddressRequired", "size_evaluation requests require a size_evaluation_address")
        if program_id is not None and program_id not in PROGRAMS:
            return self._refusal("ProgramNotFound", "Program does not exist")
        if partner_id is not None and partner_id not in self.config.partners:
            return self._refusal("PartnerNotFound", "Partner does not exist")
        today = self._current_date()
        for d in (preferred_dates or []):
            try:
                pd = datetime.strptime(d, "%Y-%m-%d").date()
            except ValueError:
                return self._refusal("ValidationError", "Invalid preferred date")
            if pd <= today:
                return self._refusal("PastPreferredDate", "preferred_dates must be in the future")
        now = self._now()
        dt = datetime.fromisoformat(now)
        request_id = self._next_request_id()
        response_due = self._add_business_days(dt, 5)
        req = OutreachRequest(
            request_id=request_id,
            request_type=request_type,
            requester_name=requester_name,
            requester_email=requester_email,
            requester_phone=requester_phone or "",
            organization=organization or "",
            partner_id=partner_id,
            program_id=program_id,
            event_details=event_details,
            preferred_dates=list(preferred_dates or []),
            estimated_audience=estimated_audience or 0,
            size_evaluation_address=size_evaluation_address,
            status="received",
            received_at=now,
            response_due_at=response_due.isoformat(),
            decided_at=None,
            office_hours="Monday - Friday 8:00 am - 4:00 pm",
            office_contact=OfficeContact(
                phone="(512) 854-4621",
                email="fire.marshal@traviscountytx.gov",
                address="700 Lavaca Street, Suite 1101, Austin, TX 78701",
            ),
            notes=None,
        )
        self.config.outreach_requests[request_id] = req
        self._log("request", request_id, "request_received")
        return req.model_dump()

    @tool
    def get_outreach_request(self, request_id: str) -> dict:
        """Get an outreach request.

        Args:
            request_id: Outreach request ID.

        Returns:
            Dictionary with the request.
        """
        req = self.config.outreach_requests.get(request_id)
        if req is None:
            return self._refusal("RequestNotFound", "Request does not exist")
        return req.model_dump()

    @tool
    def list_outreach_requests(self, status: Optional[str] = None, request_type: Optional[str] = None) -> dict:
        """List outreach requests filtered by status and type.

        Args:
            status: Optional status filter.
            request_type: Optional request type filter.

        Returns:
            Dictionary with a requests list.
        """
        requests = []
        for r in self.config.outreach_requests.values():
            if status is not None and r.status != status:
                continue
            if request_type is not None and r.request_type != request_type:
                continue
            requests.append({"request_id": r.request_id, "request_type": r.request_type, "status": r.status, "response_due_at": r.response_due_at})
        requests.sort(key=lambda x: x["request_id"])
        return {"requests": requests}

    @tool
    def review_outreach_request(self, request_id: str, decision: str, notes: Optional[str] = None) -> dict:
        """Decide a received or under_review outreach request.

        Args:
            request_id: Outreach request ID.
            decision: approve or decline.
            notes: Optional decision notes.

        Returns:
            Dictionary with request id, new status, and decided_at.
        """
        req = self.config.outreach_requests.get(request_id)
        if req is None:
            return self._refusal("RequestNotFound", "Request does not exist")
        if req.status not in ("received", "under_review"):
            return self._refusal("AlreadyDecided", "Request has already been decided")
        if decision not in ("approve", "decline"):
            return self._refusal("ValidationError", "decision must be approve or decline")
        req.status = "approved" if decision == "approve" else "declined"
        req.decided_at = self._now()
        if notes is not None:
            req.notes = notes
        self._log("request", request_id, "request_approved" if decision == "approve" else "request_declined", detail=notes)
        return {"request_id": request_id, "status": req.status, "decided_at": req.decided_at}

    @tool
    def create_youth_referral(self, youth_name: str, youth_age: int, guardian_name: str, guardian_phone: str,
                              guardian_email: Optional[str] = None, referral_source: Optional[str] = None,
                              incident_description: Optional[str] = None, topics: Optional[List[str]] = None,
                              risk_level: Optional[str] = None) -> dict:
        """Create a Youth Fire Intervention Program referral with status received.

        Args:
            youth_name: Youth name or initials.
            youth_age: Age, must be 5-17.
            guardian_name: Guardian name.
            guardian_phone: Guardian phone.
            guardian_email: Optional guardian email.
            referral_source: One accepted referral source.
            incident_description: Circumstances of the behavior.
            topics: Optional program topics.
            risk_level: Optional low | moderate | high.

        Returns:
            Dictionary with the created referral.
        """
        if not (5 <= youth_age <= 17):
            return self._refusal("AgeOutOfRange", "Youth must be 5-17 years old")
        if referral_source not in REFERRAL_SOURCES:
            return self._refusal("InvalidReferralSource", "Referral source is not accepted")
        if risk_level is not None and risk_level not in ("low", "moderate", "high"):
            return self._refusal("ValidationError", "Unknown risk_level")
        referral_id = self._next_referral_id()
        ref = YouthReferral(
            referral_id=referral_id,
            youth_name=youth_name,
            youth_age=youth_age,
            guardian_name=guardian_name,
            guardian_phone=guardian_phone,
            guardian_email=guardian_email,
            referral_source=referral_source,
            incident_description=incident_description or "",
            risk_level=risk_level or "moderate",
            topics=list(topics or []),
            status="received",
            assigned_staff=None,
            notes=None,
        )
        self.config.youth_referrals[referral_id] = ref
        self._log("referral", referral_id, "referral_received")
        return {"referral_id": referral_id, "youth_name": youth_name, "youth_age": youth_age, "referral_source": referral_source, "status": "received"}

    @tool
    def get_youth_referral(self, referral_id: str) -> dict:
        """Get a youth referral.

        Args:
            referral_id: Youth referral ID.

        Returns:
            Dictionary with the referral.
        """
        ref = self.config.youth_referrals.get(referral_id)
        if ref is None:
            return self._refusal("ReferralNotFound", "Referral does not exist")
        return ref.model_dump()

    @tool
    def list_youth_referrals(self, status: Optional[str] = None, referral_source: Optional[str] = None) -> dict:
        """List youth referrals filtered by status and source.

        Args:
            status: Optional status filter.
            referral_source: Optional referral source filter.

        Returns:
            Dictionary with a referrals list.
        """
        referrals = []
        for r in self.config.youth_referrals.values():
            if status is not None and r.status != status:
                continue
            if referral_source is not None and r.referral_source != referral_source:
                continue
            referrals.append({"referral_id": r.referral_id, "youth_name": r.youth_name, "youth_age": r.youth_age, "status": r.status})
        referrals.sort(key=lambda x: x["referral_id"])
        return {"referrals": referrals}

    @tool
    def update_youth_referral_status(self, referral_id: str, status: str, notes: Optional[str] = None) -> dict:
        """Move a youth referral through its lifecycle.

        Args:
            referral_id: Youth referral ID.
            status: contacted | session_scheduled | completed | closed.
            notes: Optional transition notes.

        Returns:
            Dictionary with referral id and new status.
        """
        ref = self.config.youth_referrals.get(referral_id)
        if ref is None:
            return self._refusal("ReferralNotFound", "Referral does not exist")
        if ref.status in ("completed", "closed"):
            return self._refusal("InvalidTransition", "Transition is not allowed")
        allowed = status == "closed" or (ref.status, status) in (
            ("received", "contacted"),
            ("contacted", "session_scheduled"),
            ("session_scheduled", "completed"),
        )
        if not allowed:
            return self._refusal("InvalidTransition", "Transition is not allowed")
        ref.status = status
        if notes is not None:
            ref.notes = notes
        self._log("referral", referral_id, "referral_status_updated", detail=status)
        return {"referral_id": referral_id, "status": status}

    # -- scheduling & delivery ----------------------------------------------

    @tool
    def list_program_catalog(self, format: Optional[str] = None) -> dict:
        """List the county program catalog, optionally filtered by format.

        Args:
            format: Optional presentation | workshop | service filter.

        Returns:
            Dictionary with a programs list.
        """
        programs = []
        for p in PROGRAMS.values():
            if format is not None and p.format != format:
                continue
            programs.append(p.model_dump())
        programs.sort(key=lambda x: x["program_id"])
        return {"programs": programs}

    @tool
    def schedule_program_session(self, program_id: str, partner_id: str, presenter: str,
                                 start_at: str, end_at: str, request_id: Optional[str] = None,
                                 location: Optional[str] = None, format: Optional[str] = None) -> dict:
        """Schedule a program session.

        Args:
            program_id: Program catalog id.
            partner_id: Partner site.
            presenter: StaffMember presenter.
            start_at: ISO start in America/Chicago.
            end_at: ISO end in America/Chicago.
            request_id: Optional approved outreach request.
            location: Optional venue/address.
            format: Optional presentation or workshop.

        Returns:
            Dictionary with the created session.
        """
        if program_id not in PROGRAMS:
            return self._refusal("ProgramNotFound", "Program does not exist")
        partner = self.config.partners.get(partner_id)
        if partner is None:
            return self._refusal("PartnerNotFound", "Partner does not exist")
        staff = self.config.staff_members.get(presenter)
        if staff is None:
            return self._refusal("StaffNotFound", "Presenter does not exist")
        try:
            sdt = datetime.fromisoformat(start_at)
            edt = datetime.fromisoformat(end_at)
        except ValueError:
            return self._refusal("InvalidTimeRange", "Invalid start_at or end_at")
        if edt <= sdt:
            return self._refusal("InvalidTimeRange", "end_at must be after start_at")
        if not self._office_hours_ok(sdt, edt):
            if self._is_holiday(sdt.date()) or self._is_holiday(edt.date()):
                return self._refusal("HolidayNotAllowed", "Sessions cannot be scheduled on county holidays")
            return self._refusal("OutsideOfficeHours", "Sessions must be within Monday-Friday 8:00 am - 4:00 pm")
        if request_id is not None:
            req = self.config.outreach_requests.get(request_id)
            if req is None:
                return self._refusal("RequestNotFound", "Request does not exist")
            if req.status != "approved":
                return self._refusal("RequestNotApproved", "Linked request must be approved before scheduling")
        for s in self.config.program_sessions.values():
            if s.presenter != presenter:
                continue
            if s.status not in ("scheduled", "in_progress"):
                continue
            if self._overlaps(sdt, edt, datetime.fromisoformat(s.start_at), datetime.fromisoformat(s.end_at)):
                return self._refusal("PresenterBusy", "Presenter has a conflicting calendar slot")
        session_id = self._next_session_id()
        program = PROGRAMS[program_id]
        fmt = format or (program.format if program.format in ("presentation", "workshop") else "workshop")
        loc = location or (partner.address if partner.address else f"{partner.name}, {partner.city}")
        session = ProgramSession(
            session_id=session_id,
            program_id=program_id,
            request_id=request_id,
            partner_id=partner_id,
            presenter=presenter,
            location=loc,
            start_at=start_at,
            end_at=end_at,
            format=fmt,
            attendees_reached=0,
            materials_distributed=0,
            status="scheduled",
            notes=None,
        )
        self.config.program_sessions[session_id] = session
        if request_id is not None:
            req.status = "scheduled"
        self._log("session", session_id, "session_scheduled")
        return {
            "session_id": session_id,
            "program": {"program_id": program.program_id, "name": program.name, "format": program.format, "duration_min": program.duration_min},
            "request_id": request_id,
            "partner": {"partner_id": partner.partner_id, "name": partner.name},
            "presenter": {"staff_id": staff.staff_id, "name": staff.name, "title": self._humanize_title(staff.title)},
            "location": loc,
            "start_at": start_at,
            "end_at": end_at,
            "format": fmt,
            "attendees_reached": 0,
            "materials_distributed": 0,
            "status": "scheduled",
        }

    @tool
    def get_program_session(self, session_id: str) -> dict:
        """Get a program session.

        Args:
            session_id: Session ID.

        Returns:
            Dictionary with the session.
        """
        session = self.config.program_sessions.get(session_id)
        if session is None:
            return self._refusal("SessionNotFound", "Session does not exist")
        return session.model_dump()

    @tool
    def list_program_sessions(self, status: Optional[str] = None, program_id: Optional[str] = None,
                              partner_id: Optional[str] = None) -> dict:
        """List program sessions filtered by status, program, and partner.

        Args:
            status: Optional status filter.
            program_id: Optional program filter.
            partner_id: Optional partner filter.

        Returns:
            Dictionary with a sessions list.
        """
        sessions = []
        for s in self.config.program_sessions.values():
            if status is not None and s.status != status:
                continue
            if program_id is not None and s.program_id != program_id:
                continue
            if partner_id is not None and s.partner_id != partner_id:
                continue
            sessions.append({
                "session_id": s.session_id,
                "program_id": s.program_id,
                "partner_id": s.partner_id,
                "presenter": s.presenter,
                "start_at": s.start_at,
                "end_at": s.end_at,
                "format": s.format,
                "status": s.status,
            })
        sessions.sort(key=lambda x: x["session_id"])
        return {"sessions": sessions}

    @tool
    def complete_program_session(self, session_id: str, attendees_reached: int, materials_distributed: int) -> dict:
        """Complete a scheduled program session and record metrics.

        Args:
            session_id: Session to complete.
            attendees_reached: Number of attendees reached.
            materials_distributed: Number of materials distributed.

        Returns:
            Dictionary with session id, status, metrics, and linked request status.
        """
        session = self.config.program_sessions.get(session_id)
        if session is None:
            return self._refusal("SessionNotFound", "Session does not exist")
        if session.status != "scheduled":
            return self._refusal("NotScheduled", "Only scheduled sessions can be completed")
        if attendees_reached < 0 or materials_distributed < 0:
            return self._refusal("ValidationError", "Metrics must be non-negative")
        session.status = "completed"
        session.attendees_reached = attendees_reached
        session.materials_distributed = materials_distributed
        linked_status = None
        if session.request_id:
            req = self.config.outreach_requests.get(session.request_id)
            if req is not None:
                req.status = "delivered"
                linked_status = "delivered"
        self._log("session", session_id, "session_completed", detail=str(attendees_reached))
        return {
            "session_id": session_id,
            "status": "completed",
            "attendees_reached": attendees_reached,
            "materials_distributed": materials_distributed,
            "linked_request_status": linked_status,
        }

    @tool
    def create_public_event(self, summary: str, event_type: str, start_dateTime: str, end_dateTime: str,
                            timeZone: str = "America/Chicago", description: Optional[str] = None,
                            location: Optional[str] = None, attendees: Optional[List[dict]] = None,
                            session_id: Optional[str] = None, campaign_id: Optional[str] = None) -> dict:
        """Create a confirmed Google-Calendar-style public event.

        Args:
            summary: Event title.
            event_type: open_house | school_visit | community_tabling | demo_day.
            start_dateTime: ISO start datetime.
            end_dateTime: ISO end datetime.
            timeZone: Calendar timezone.
            description: Optional event description.
            location: Optional event location.
            attendees: Optional initial attendee email/displayName objects.
            session_id: Optional linked ProgramSession.
            campaign_id: Optional linked Campaign.

        Returns:
            Dictionary with the created event in Google Calendar shape.
        """
        if event_type not in ("open_house", "school_visit", "community_tabling", "demo_day"):
            return self._refusal("ValidationError", "Unknown event_type")
        try:
            sdt = datetime.fromisoformat(start_dateTime)
            edt = datetime.fromisoformat(end_dateTime)
        except ValueError:
            return self._refusal("InvalidTimeRange", "Invalid start or end datetime")
        if edt <= sdt:
            return self._refusal("InvalidTimeRange", "end must be after start")
        if self._is_holiday(sdt.date()) or self._is_holiday(edt.date()):
            return self._refusal("HolidayNotAllowed", "Events cannot be scheduled on county holidays")
        if campaign_id is not None:
            campaign = self.config.campaigns.get(campaign_id)
            if campaign is None:
                return self._refusal("CampaignNotFound", "Campaign does not exist")
            cstart = datetime.strptime(campaign.start_date, "%Y-%m-%d").date()
            cend = datetime.strptime(campaign.end_date, "%Y-%m-%d").date()
            if not (cstart <= sdt.date() <= cend and cstart <= edt.date() <= cend):
                return self._refusal("OutsideCampaignWindow", "Event is outside the campaign window")
        if session_id is not None:
            session = self.config.program_sessions.get(session_id)
            if session is None:
                return self._refusal("SessionNotFound", "Session does not exist")
            for ev in self.config.public_events.values():
                if ev.session_id == session_id and ev.status != "cancelled":
                    return self._refusal("SessionAlreadyLinked", "Session is already linked to another event")
        if location:
            for ev in self.config.public_events.values():
                if ev.status != "confirmed":
                    continue
                if ev.location != location:
                    continue
                if self._overlaps(sdt, edt, datetime.fromisoformat(ev.start.dateTime), datetime.fromisoformat(ev.end.dateTime)):
                    return self._refusal("EventConflict", "Overlaps with a confirmed event at the same location")
        event_id = self._next_event_id()
        now_ms = self._fmt_utc_ms(datetime.fromisoformat(self._now()))
        ext_private = {"tcEventType": event_type}
        if campaign_id:
            ext_private["campaignId"] = campaign_id
        if session_id:
            ext_private["sessionId"] = session_id
        event = PublicEvent(
            kind="calendar#event",
            etag=self._event_etag(event_id),
            event_id=event_id,
            status="confirmed",
            htmlLink=f"https://www.google.com/calendar/event?eid={event_id}",
            created=now_ms,
            updated=now_ms,
            summary=summary,
            description=description,
            location=location,
            event_type=event_type,
            start=CalendarTime(dateTime=start_dateTime, timeZone=timeZone),
            end=CalendarTime(dateTime=end_dateTime, timeZone=timeZone),
            transparency="opaque",
            visibility="public",
            creator=CalendarPerson(email="education@traviscountytx.gov", displayName="Travis County Fire Marshal Education Section", self=True),
            organizer=CalendarPerson(email="education@traviscountytx.gov", displayName="Travis County Fire Marshal Education Section", self=True),
            attendees=[
                CalendarAttendee(email=a.get("email", ""), displayName=a.get("displayName", ""), responseStatus="needsAction")
                for a in (attendees or [])
            ],
            reminders=Reminders(useDefault=True, overrides=[]),
            eventType="default",
            extendedProperties=ExtendedProperties(private=ext_private, shared={}),
            session_id=session_id,
        )
        self.config.public_events[event_id] = event
        self._log("event", event_id, "event_created")
        return self._event_out(event)

    @tool
    def get_public_event(self, event_id: str) -> dict:
        """Get a public event in Google Calendar shape.

        Args:
            event_id: Event ID.

        Returns:
            Dictionary with the event.
        """
        ev = self.config.public_events.get(event_id)
        if ev is None:
            return self._refusal("EventNotFound", "Event does not exist")
        return self._event_out(ev)

    @tool
    def list_public_events(self, status: Optional[str] = None, event_type: Optional[str] = None) -> dict:
        """List public events ordered by start, filtered by status and type.

        Args:
            status: Optional status filter.
            event_type: Optional event type filter.

        Returns:
            Dictionary with an events list.
        """
        events = []
        for ev in self.config.public_events.values():
            if status is not None and ev.status != status:
                continue
            if event_type is not None and ev.event_type != event_type:
                continue
            events.append(self._event_out(ev))
        events.sort(key=lambda e: e["start"]["dateTime"])
        return {"events": events}

    @tool
    def update_public_event(self, event_id: str, summary: Optional[str] = None, description: Optional[str] = None,
                            location: Optional[str] = None, start_dateTime: Optional[str] = None,
                            end_dateTime: Optional[str] = None, timeZone: str = "America/Chicago") -> dict:
        """Update a public event, revalidating holiday and time-range rules.

        Args:
            event_id: Event ID.
            summary: Optional new title.
            description: Optional new description.
            location: Optional new location.
            start_dateTime: Optional new ISO start.
            end_dateTime: Optional new ISO end.
            timeZone: Timezone for rescheduled dates.

        Returns:
            Dictionary with event id, status, summary, and updated timestamp.
        """
        ev = self.config.public_events.get(event_id)
        if ev is None:
            return self._refusal("EventNotFound", "Event does not exist")
        new_start = ev.start.dateTime if start_dateTime is None else start_dateTime
        new_end = ev.end.dateTime if end_dateTime is None else end_dateTime
        try:
            sdt = datetime.fromisoformat(new_start)
            edt = datetime.fromisoformat(new_end)
        except ValueError:
            return self._refusal("InvalidTimeRange", "Invalid start or end datetime")
        if edt <= sdt:
            return self._refusal("InvalidTimeRange", "end must be after start")
        if self._is_holiday(sdt.date()) or self._is_holiday(edt.date()):
            return self._refusal("HolidayNotAllowed", "Events cannot be scheduled on county holidays")
        if summary is not None:
            ev.summary = summary
        if description is not None:
            ev.description = description
        if location is not None:
            ev.location = location
        if start_dateTime is not None:
            ev.start = CalendarTime(dateTime=start_dateTime, timeZone=timeZone)
        if end_dateTime is not None:
            ev.end = CalendarTime(dateTime=end_dateTime, timeZone=timeZone)
        ev.updated = self._fmt_utc_ms(datetime.fromisoformat(self._now()))
        self._log("event", event_id, "event_updated")
        return {"id": ev.event_id, "status": ev.status, "summary": ev.summary, "updated": ev.updated}

    @tool
    def cancel_public_event(self, event_id: str) -> dict:
        """Cancel a confirmed or tentative public event.

        Args:
            event_id: Event ID.

        Returns:
            Dictionary with event id and new status.
        """
        ev = self.config.public_events.get(event_id)
        if ev is None:
            return self._refusal("EventNotFound", "Event does not exist")
        if ev.status == "cancelled":
            return self._refusal("AlreadyCancelled", "Event is already cancelled")
        ev.status = "cancelled"
        ev.updated = self._fmt_utc_ms(datetime.fromisoformat(self._now()))
        self._log("event", event_id, "event_cancelled")
        return {"id": ev.event_id, "status": "cancelled"}

    @tool
    def check_availability(self, calendar_ids: List[str], time_min: str, time_max: str) -> dict:
        """Return Google free/busy data for calendar ids over a time range.

        Args:
            calendar_ids: Calendar ids, e.g. staff/stf-04.
            time_min: ISO range start.
            time_max: ISO range end.

        Returns:
            Dictionary with a calendar#freeBusy response.
        """
        try:
            tmin = datetime.fromisoformat(time_min)
            tmax = datetime.fromisoformat(time_max)
        except ValueError:
            return self._refusal("InvalidTimeRange", "Invalid time range")
        if tmax <= tmin:
            return self._refusal("InvalidTimeRange", "time_min must be before time_max")
        calendars = {}
        for cid in calendar_ids:
            key = cid if "@" in cid else f"{cid}@traviscountytx.gov"
            busy = []
            if cid.startswith("staff/"):
                staff_id = cid.split("/", 1)[1].upper()
                busy = self._staff_busy_blocks(staff_id, tmin, tmax)
            calendars[key] = {"busy": busy}
        return {
            "kind": "calendar#freeBusy",
            "timeMin": time_min,
            "timeMax": time_max,
            "calendars": calendars,
        }

    @tool
    def invite_partner(self, event_id: str, partner_id: str, optional: bool = False) -> dict:
        """Invite a partner as an attendee of a public event.

        Args:
            event_id: Event ID.
            partner_id: Partner to invite.
            optional: Whether the attendee is optional.

        Returns:
            Dictionary with event id and updated attendees.
        """
        ev = self.config.public_events.get(event_id)
        if ev is None:
            return self._refusal("EventNotFound", "Event does not exist")
        partner = self.config.partners.get(partner_id)
        if partner is None:
            return self._refusal("PartnerNotFound", "Partner does not exist")
        email = partner.contact_email
        if any(a.email == email for a in ev.attendees):
            return self._refusal("AlreadyInvited", "Partner is already invited")
        ev.attendees.append(CalendarAttendee(email=email, displayName=partner.name, responseStatus="needsAction", optional=optional, resource=False))
        ev.updated = self._fmt_utc_ms(datetime.fromisoformat(self._now()))
        self._log("event", event_id, "partner_invited", detail=partner_id)
        return {"id": ev.event_id, "attendees": [self._attendee_out(a) for a in ev.attendees]}

    @tool
    def get_outreach_dashboard(self) -> dict:
        """Return the aggregate outreach dashboard.

        Returns:
            Dictionary with lifecycle counts, next event, people reached, and office info.
        """
        campaigns = {"planning": 0, "active": 0, "complete": 0}
        for c in self.config.campaigns.values():
            campaigns[self._campaign_status(c)] += 1
        assets = {"draft": 0, "pending": 0, "publish": 0, "trash": 0}
        for a in self.config.assets.values():
            if a.status in assets:
                assets[a.status] += 1
        requests = {"received": 0, "under_review": 0, "approved": 0, "declined": 0, "scheduled": 0, "delivered": 0}
        for r in self.config.outreach_requests.values():
            if r.status in requests:
                requests[r.status] += 1
        referrals = {"received": 0, "contacted": 0, "session_scheduled": 0, "completed": 0, "closed": 0}
        for r in self.config.youth_referrals.values():
            if r.status in referrals:
                referrals[r.status] += 1
        sessions = {"scheduled": 0, "in_progress": 0, "completed": 0, "cancelled": 0}
        for s in self.config.program_sessions.values():
            if s.status in sessions:
                sessions[s.status] += 1
        events = {"confirmed": 0, "tentative": 0, "cancelled": 0}
        for e in self.config.public_events.values():
            if e.status in events:
                events[e.status] += 1
        now = datetime.fromisoformat(self._now())
        upcoming = [
            e for e in self.config.public_events.values()
            if e.status in ("confirmed", "tentative") and datetime.fromisoformat(e.start.dateTime) >= now
        ]
        upcoming.sort(key=lambda e: e.start.dateTime)
        next_event = None
        if upcoming:
            n = upcoming[0]
            next_event = {"event_id": n.event_id, "summary": n.summary, "start": n.start.model_dump()}
        people_reached = sum(s.attendees_reached for s in self.config.program_sessions.values() if s.status == "completed")
        return {
            "campaigns": campaigns,
            "assets": assets,
            "requests": requests,
            "referrals": referrals,
            "sessions": sessions,
            "events": events,
            "next_event": next_event,
            "people_reached_ytd": people_reached,
            "office": {
                "phone": "(512) 854-4621",
                "email": "fire.marshal@traviscountytx.gov",
                "address": "700 Lavaca Street, Suite 1101, Austin, TX 78701",
                "hours": "Monday - Friday 8:00 am - 4:00 pm",
            },
        }


TOOL_CLASS = TravisCountyFireSafetyEdWorkspace
