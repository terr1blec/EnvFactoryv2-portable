"""USPTO Trademark Center Docket.

A deterministic federal trademark filing-and-prosecution workspace that reproduces,
end to end, the post-January-18-2025 USPTO Trademark Center base application, the
tmsearch.uspto.gov Trademark Search API, and the TSDR Status & Document Retrieval
API. One applicant can clear a mark against a seeded register, build and pay for a
base application, receive an 8-digit serial number, track TSDR status and
prosecution history, respond to office actions, and convert an intent-to-use
application to use-based through an amendment to allege use or a statement of use.

All state lives in ``self.config`` (a Pydantic v2 model). No randomness, no wall
clock, and no hash-order-dependent iteration is used: every identifier, date, fee,
and prosecution event is derived deterministically from the stored state.
"""

import re
from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

CLOCK_STEP_DAYS = 15

STATUS_TEXT = {
    602: "Abandoned - Failure to Respond",
    606: "Abandoned - No Statement of Use filed",
    612: "Petition to Revive - Received",
    616: "Revived - Awaiting Further Action",
    630: "New application will be assigned to an examining attorney approximately 3 months after filing date.",
    638: "New Application - Assigned to an Examiner",
    641: "Non-Final Action - Mailed",
    645: "Final Refusal - Mailed",
    646: "Examiner's Amendment Counted - Not Mailed",
    647: "Examiner's Amendment - Mailed",
    661: "Response after Non-Final Action - Entered",
    663: "Response after Final Rejection - Entered",
    680: "Approved for Publication",
    686: "Published for Opposition",
    688: "Notice of Allowance - Issued",
    700: "Registered",
    744: "Statement of Use - Filed",
    800: "Renewed",
    900: "Expired",
}

ENTITY_LABELS = {
    "individual": "Individual",
    "sole_proprietorship": "Sole Proprietorship",
    "partnership": "Partnership",
    "limited_liability_company": "Limited Liability Company",
    "corporation": "Corporation",
    "joint_venture": "Joint Venture",
    "trust": "Trust",
    "other_juristic": "Other Juristic Entity",
}

RELATED_CLASSES = {
    9: {9, 42},
    16: {16, 35},
    21: {21, 35},
    25: {25, 35},
    35: {9, 16, 21, 25, 35, 41, 42, 44},
    41: {35, 41},
    42: {9, 35, 42},
    44: {35, 44},
}

ORDINALS = {1: "FIRST", 2: "SECOND", 3: "THIRD", 4: "FOURTH", 5: "FIFTH"}

# --------------------------------------------------------------------------- #
# Seed data
# --------------------------------------------------------------------------- #

SEED_REGISTER = [
    {
        "serial_number": "97452113",
        "registration_id": None,
        "wordmark": "MORIYA",
        "mark_type": "TRADEMARK",
        "status": "Pending",
        "filed_date": "2022-05-11T00:00:00",
        "owner_name": "Moriya Ceramics, LLC (LIMITED LIABILITY COMPANY; USA)",
        "international_class": ["IC 021"],
        "goods_and_services": ["IC 021: [ Drinkware; mugs ]"],
    },
    {
        "serial_number": "78406612",
        "registration_id": "4366276",
        "wordmark": "MORIYA",
        "mark_type": "TRADEMARK",
        "status": "Registered",
        "filed_date": "2004-05-11T00:00:00",
        "owner_name": "Moriya Ceramics, LLC (LIMITED LIABILITY COMPANY; USA)",
        "international_class": ["IC 021"],
        "goods_and_services": ["IC 021: [ Drinkware ]"],
    },
    {
        "serial_number": "97161824",
        "registration_id": None,
        "wordmark": "MORIA",
        "mark_type": "TRADEMARK",
        "status": "Pending",
        "filed_date": "2022-04-20T00:00:00",
        "owner_name": "Moria Consulting LLC (LIMITED LIABILITY COMPANY; USA)",
        "international_class": ["IC 041"],
        "goods_and_services": ["IC 041: [ Education services, namely, providing classes in the field of art ]"],
    },
    {
        "serial_number": "87139456",
        "registration_id": "5213456",
        "wordmark": "BURBANK CLAY",
        "mark_type": "TRADEMARK",
        "status": "Registered",
        "filed_date": "2016-09-02T00:00:00",
        "owner_name": "Burbank Clay Works Inc. (CORPORATION; USA)",
        "international_class": ["IC 021"],
        "goods_and_services": ["IC 021: [ Ceramic mugs; pottery ]"],
    },
    {
        "serial_number": "90887766",
        "registration_id": None,
        "wordmark": "MORIYA STUDIO",
        "mark_type": "TRADEMARK",
        "status": "Pending",
        "filed_date": "2021-01-15T00:00:00",
        "owner_name": "Studio Moriya LLC (LIMITED LIABILITY COMPANY; USA)",
        "international_class": ["IC 041"],
        "goods_and_services": ["IC 041: [ Education services, namely, providing classes in the field of pottery ]"],
    },
    {
        "serial_number": "75612345",
        "registration_id": "2561234",
        "wordmark": "CLOUDMUG",
        "mark_type": "TRADEMARK",
        "status": "Registered",
        "filed_date": "1999-06-01T00:00:00",
        "owner_name": "Cloudmug, Inc. (CORPORATION; USA)",
        "international_class": ["IC 009"],
        "goods_and_services": ["IC 009: [ Downloadable software ]"],
    },
]

SEED_ID_MANUAL = [
    {"id": "idm-9-1", "class_number": 9, "entry": "Downloadable computer application software for {specify, e.g., mobile phones, handheld computers, etc.}", "status": "A", "tm5": True, "note": "Fill-in required"},
    {"id": "idm-9-2", "class_number": 9, "entry": "Downloadable software, namely, mobile application software for {specify, e.g., booking of appointments, social networking}", "status": "A", "tm5": True, "note": "Fill-in required"},
    {"id": "idm-16-1", "class_number": 16, "entry": "Printed matter, namely, books in the field of {indicate subject matter}", "status": "A", "tm5": True, "note": "Fill-in required"},
    {"id": "idm-16-2", "class_number": 16, "entry": "Printed periodicals in the field of {indicate subject matter}", "status": "A", "tm5": True, "note": "Fill-in required"},
    {"id": "idm-21-1", "class_number": 21, "entry": "Drinkware", "status": "A", "tm5": True, "note": ""},
    {"id": "idm-21-2", "class_number": 21, "entry": "Mugs", "status": "A", "tm5": True, "note": ""},
    {"id": "idm-25-1", "class_number": 25, "entry": "Shirts", "status": "A", "tm5": True, "note": ""},
    {"id": "idm-25-2", "class_number": 25, "entry": "Hats", "status": "A", "tm5": True, "note": ""},
    {"id": "idm-25-3", "class_number": 25, "entry": "Clothing, namely, t-shirts, sweatshirts, jackets", "status": "X", "tm5": True, "note": "Example entry"},
    {"id": "idm-35-1", "class_number": 35, "entry": "Retail store services featuring {indicate type of goods}", "status": "A", "tm5": True, "note": "Fill-in required"},
    {"id": "idm-35-2", "class_number": 35, "entry": "On-line retail store services featuring {indicate type of goods}", "status": "A", "tm5": True, "note": "Fill-in required"},
    {"id": "idm-41-1", "class_number": 41, "entry": "Education services, namely, providing live and on-line classes in the field of {specify, e.g., art, music, pottery, computer programming}", "status": "A", "tm5": True, "note": "Fill-in required"},
    {"id": "idm-41-2", "class_number": 41, "entry": "Entertainment services in the nature of live musical performances", "status": "A", "tm5": True, "note": ""},
    {"id": "idm-41-3", "class_number": 41, "entry": "Arranging and conducting educational conferences", "status": "A", "tm5": True, "note": ""},
    {"id": "idm-42-1", "class_number": 42, "entry": "Software as a service (SAAS) services featuring software for {specify, e.g., project management, customer relationship management}", "status": "A", "tm5": True, "note": "Fill-in required"},
    {"id": "idm-44-1", "class_number": 44, "entry": "Medical services", "status": "A", "tm5": True, "note": "Broader entry acceptable"},
    {"id": "idm-44-2", "class_number": 44, "entry": "Nursing services in the field of {specify, e.g., pediatrics, geriatrics, etc.}", "status": "A", "tm5": True, "note": "Fill-in required"},
]

# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #


class ColorClaim(BaseModel):
    """Color claim attached to a mark that uses color as a feature."""

    statement: str = Field(default="", description="Statement explaining where the color(s) appear.")
    colors: List[str] = Field(default=[], description="Named colors claimed as a feature of the mark.")


class Owner(BaseModel):
    """Trademark owner whose identity, legal entity, domicile, and email satisfy base-application requirements."""

    owner_id: str = Field(default="", description="Unique owner identifier.")
    name: str = Field(default="", description="Full legal name of the individual or entity; required for filing.")
    legal_entity_type: str = Field(default="", description="One of individual, sole_proprietorship, partnership, limited_liability_company, corporation, joint_venture, trust, other_juristic.")
    citizenship: str = Field(default="", description="Citizenship of an individual applicant; required for filing.")
    state_of_organization: Optional[str] = Field(default=None, description="State or country of organization for juristic applicants.")
    domicile_address: Optional[Dict[str, str]] = Field(default=None, description="Street, city, state, and postal code of the owner's domicile.")
    email: str = Field(default="", description="Required correspondence email.")
    attorney: Optional[Dict[str, str]] = Field(default=None, description="Attorney name, postal address, email, and bar information; required for foreign-domiciled owners.")


class Mark(BaseModel):
    """The subject trademark that is searched against the seeded register and ultimately registered."""

    mark_id: str = Field(default="", description="Unique mark identifier.")
    mark_type: str = Field(default="", description="standard_character or design.")
    wordmark_text: Optional[str] = Field(default=None, description="Word mark in the USPTO standard character set; required for standard_character marks.")
    mark_image: Optional[str] = Field(default=None, description="Digitized image URL; required for design marks.")
    description: Optional[str] = Field(default=None, description="Description of the mark; required when the mark is not in standard characters.")
    color_claim: Optional[ColorClaim] = Field(default=None, description="Color claim when colors are a feature of the mark.")
    translation: Optional[str] = Field(default=None, description="English translation of non-English wording.")
    transliteration: Optional[str] = Field(default=None, description="Transliteration of non-Latin characters.")


class DeadlineItem(BaseModel):
    """One deadline shown on the deterministic docket advisory."""

    type: str = Field(default="", description="Deadline type, e.g. office_action_response or statement_of_use.")
    document_id: Optional[str] = Field(default=None, description="Document driving the deadline, when applicable.")
    due: Optional[str] = Field(default=None, description="Due date (YYYY-MM-DD).")
    extended_due: Optional[str] = Field(default=None, description="Extended due date when an extension is available or granted.")


class Docket(BaseModel):
    """Computed deadlines kept on the Application for TSDR-style docket display."""

    response_due_date: Optional[str] = Field(default=None, description="Next office-action response due date.")
    sou_due_date: Optional[str] = Field(default=None, description="Statement-of-use due date.")
    abandonment_warning_date: Optional[str] = Field(default=None, description="Date after which abandonment may occur.")
    deadlines: List[DeadlineItem] = Field(default=[], description="Deadline items produced by get_docket.")


class Application(BaseModel):
    """The docket record; serial_number is the key into TM Search, TSDR, and the prosecution engine."""

    application_id: str = Field(default="", description="Unique draft identifier.")
    serial_number: Optional[str] = Field(default=None, description="8-digit serial number assigned at filing.")
    registration_number: Optional[str] = Field(default=None, description="7-digit registration number assigned at registration.")
    status: str = Field(default="draft", description="Lifecycle status: draft, filed, registered, or abandoned.")
    status_code: Optional[int] = Field(default=None, description="Current TRAM status code.")
    status_description: Optional[str] = Field(default=None, description="TSDR status text.")
    status_date: Optional[str] = Field(default=None, description="Date the current status was last updated.")
    filing_date: Optional[str] = Field(default=None, description="Date the application was filed.")
    mark_id: str = Field(default="", description="Foreign key to the Mark.")
    owner_id: str = Field(default="", description="Foreign key to the Owner.")
    filing_basis: str = Field(default="", description="section_1a or section_1b.")
    first_use_anywhere_date: Optional[str] = Field(default=None, description="First-use-anywhere date; required for Section 1(a).")
    first_use_in_commerce_date: Optional[str] = Field(default=None, description="First-use-in-commerce date; required for Section 1(a).")
    published_for_opposition_date: Optional[str] = Field(default=None, description="TMOG publication date.")
    notice_of_allowance_date: Optional[str] = Field(default=None, description="Notice of Allowance issue date for Section 1(b).")
    law_office: Optional[str] = Field(default=None, description="Assigned law office.")
    examining_attorney: Optional[str] = Field(default=None, description="Examining attorney employee name.")
    correspondence_address: Optional[Dict[str, str]] = Field(default=None, description="Attorney or owner correspondence address.")
    docket: Optional[Docket] = Field(default=None, description="Computed deadlines; produced by get_docket.")
    # Internal deterministic prosecution state.
    prosecution_path: str = Field(default="", description="Seeded decision path: first_oa_then_approve, first_final_then_approve, or clean_approval.")
    aau_filed_date: Optional[str] = Field(default=None, description="Date an amendment to allege use was filed.")
    sou_filed_date: Optional[str] = Field(default=None, description="Date a statement of use was filed.")
    sou_extension_count: int = Field(default=0, ge=0, description="Number of statement-of-use extensions granted.")
    sou_due_date: Optional[str] = Field(default=None, description="Statement-of-use due date.")
    verify_statement: bool = Field(default=False, description="Whether the verified statement was signed.")
    verify_statement_date: Optional[str] = Field(default=None, description="Date the verified statement was signed.")


class GoodsServicesEntry(BaseModel):
    """One Nice class plus its identification; the unit on which per-class fees and Section 2(d) analysis are based."""

    gs_id: str = Field(default="", description="Unique goods/services entry identifier.")
    application_id: str = Field(default="", description="Foreign key to the Application.")
    class_number: int = Field(default=0, ge=0, le=45, description="Nice class 1-45.")
    identification: str = Field(default="", description="Final identification text.")
    source: str = Field(default="id_manual", description="id_manual or free_form; free_form triggers the $200/class fee.")
    character_count: int = Field(default=0, ge=0, description="Character count including punctuation and spaces.")
    status: str = Field(default="active", description="active or deleted.")


class Specimen(BaseModel):
    """Proof of use for Section 1(a) and for amendments to allege use or statements of use."""

    specimen_id: str = Field(default="", description="Unique specimen identifier.")
    application_id: str = Field(default="", description="Foreign key to the Application.")
    class_number: int = Field(default=0, ge=0, description="Nice class the specimen supports.")
    specimen_type: str = Field(default="", description="e.g. webpage_screenshot, product_photo, label, or packaging.")
    file_name: str = Field(default="", description="Uploaded file name.")
    description: str = Field(default="", description="How the specimen shows the mark on or in connection with the goods/services.")
    status: str = Field(default="submitted", description="submitted, accepted, or refused.")


class OfficeAction(BaseModel):
    """An examining attorney letter requiring a response within 3 months, extendable once by 3 months."""

    office_action_id: str = Field(default="", description="Unique office action identifier.")
    serial_number: str = Field(default="", description="Foreign key to the Application serial number.")
    document_id: str = Field(default="", description="TSDR document identifier used by get_document.")
    action_type: str = Field(default="", description="non_final, final, examiner_amendment, or suspension.")
    mailed_date: str = Field(default="", description="Issue date; starts the 3-month response clock.")
    response_due_date: str = Field(default="", description="mailed_date plus 3 months, or plus 6 months after a paid extension.")
    refusals: List[str] = Field(default=[], description="Seeded refusals and requirements.")
    status: str = Field(default="awaiting_response", description="awaiting_response, responded, extension_granted, or superseded.")
    response_text: Optional[str] = Field(default=None, description="Applicant response text stored in the file wrapper.")
    response_date: Optional[str] = Field(default=None, description="Date the applicant responded.")
    extension_granted: bool = Field(default=False, description="Whether the paid 3-month response extension was granted.")


class ProsecutionEvent(BaseModel):
    """One entry in the TSDR Prosecution History timeline."""

    event_id: str = Field(default="", description="Unique event identifier.")
    serial_number: str = Field(default="", description="Foreign key to the Application serial number.")
    code: int = Field(default=0, description="TRAM status code of the event.")
    date: str = Field(default="", description="Date of the event.")
    description: str = Field(default="", description="Event description.")
    proceeding_number: Optional[str] = Field(default=None, description="TTAB proceeding number when applicable.")


class FeeLine(BaseModel):
    """One line of a FeePayment."""

    fee_type: str = Field(default="", description="Fee type, e.g. base_application_fee.")
    per_class_amount: Optional[float] = Field(default=None, description="Per-class amount of the fee.")
    class_number: Optional[int] = Field(default=None, description="Nice class the fee applies to.")
    quantity: Optional[int] = Field(default=None, description="Number of units charged.")
    amount: float = Field(default=0.0, description="Line amount.")


class FeePayment(BaseModel):
    """Fee accounting according to the official USPTO fee schedule; no refunds after filing."""

    payment_id: str = Field(default="", description="Unique payment identifier.")
    application_id: str = Field(default="", description="Foreign key to the Application.")
    total_amount: float = Field(default=0.0, description="Sum of the fee lines.")
    lines: List[FeeLine] = Field(default=[], description="Fee lines.")
    method: str = Field(default="", description="credit_card, debit_card, or deposit_account.")
    paid_at: str = Field(default="", description="Payment timestamp.")
    confirmation_number: str = Field(default="", description="USPTO filing confirmation number returned at filing.")


class RegisterRecord(BaseModel):
    """A seeded registered or pending mark in the trademark register used by clearance search."""

    serial_number: str = Field(default="", description="8-digit serial number of the register record.")
    registration_id: Optional[str] = Field(default=None, description="7-digit registration number.")
    wordmark: str = Field(default="", description="Word mark text searched for clearance.")
    mark_type: str = Field(default="TRADEMARK", description="Mark type, e.g. TRADEMARK.")
    status: str = Field(default="Pending", description="Pending or registered status.")
    filed_date: str = Field(default="", description="Filing date of the record.")
    owner_name: str = Field(default="", description="Record owner display name.")
    international_class: List[str] = Field(default=[], description="Nice classes, e.g. ['IC 021'].")
    goods_and_services: List[str] = Field(default=[], description="Goods and services identification text.")


class IdManualEntry(BaseModel):
    """One acceptable identification entry from the Trademark ID Manual."""

    id: str = Field(default="", description="Entry identifier.")
    class_number: int = Field(default=0, ge=0, le=45, description="Nice class.")
    entry: str = Field(default="", description="Identification text in the official ID Manual format.")
    status: str = Field(default="A", description="A, M, or X entry status.")
    tm5: bool = Field(default=True, description="Whether the entry is TM5-accepted.")
    note: str = Field(default="", description="Guidance note, e.g. Fill-in required.")


class ScriptEvent(BaseModel):
    """A planned TRAM event inside a ProsecutionScript."""

    code: int = Field(default=0, description="TRAM status code.")
    description: str = Field(default="", description="Event description.")
    offset_days: int = Field(default=0, ge=0, description="Offset in days from the anchor.")
    relative_to: str = Field(default="filing", description="Anchor: filing, response1, or response2.")
    kind: str = Field(default="event", description="event, office_action, approval, publication, noa, or register.")


class ProsecutionScript(BaseModel):
    """Deterministic seeded examination path per application; read-only after filing."""

    application_id: str = Field(default="", description="Application this script governs.")
    path: str = Field(default="", description="Seeded decision path.")
    event_schedule: List[ScriptEvent] = Field(default=[], description="Ordered TRAM events with simulated offsets.")
    specimen_rulings: List[Dict[str, str]] = Field(default=[], description="Seeded accepted/refused verdicts for submitted specimens.")


class SimulationClock(BaseModel):
    """Simulated current time used for deadlines and status computation."""

    now: str = Field(default="2026-07-20", description="Current simulated date (YYYY-MM-DD).")


class USPTOTrademarkCenterState(BaseModel):
    """Top-level scenario model holding the complete trademark docket state."""

    current_time: str = Field(default="2026-07-20", description="Simulated current date (YYYY-MM-DD); advances by a fixed step on each mutating call.")
    owners: Dict[str, Owner] = Field(default={}, description="Owners keyed by owner_id.")
    marks: Dict[str, Mark] = Field(default={}, description="Marks keyed by mark_id.")
    applications: Dict[str, Application] = Field(default={}, description="Applications keyed by application_id.")
    goods_services: Dict[str, GoodsServicesEntry] = Field(default={}, description="Goods/services entries keyed by gs_id.")
    specimens: Dict[str, Specimen] = Field(default={}, description="Specimens keyed by specimen_id.")
    office_actions: Dict[str, OfficeAction] = Field(default={}, description="Office actions keyed by office_action_id.")
    prosecution_events: Dict[str, ProsecutionEvent] = Field(default={}, description="Prosecution events keyed by event_id.")
    fee_payments: Dict[str, FeePayment] = Field(default={}, description="Fee payments keyed by payment_id.")
    register: Dict[str, RegisterRecord] = Field(
        default_factory=lambda: {r["serial_number"]: RegisterRecord(**r) for r in SEED_REGISTER},
        description="Seeded trademark register keyed by serial number.",
    )
    id_manual: List[IdManualEntry] = Field(
        default_factory=lambda: [IdManualEntry(**r) for r in SEED_ID_MANUAL],
        description="Seeded ID Manual entries.",
    )
    scripts: Dict[str, ProsecutionScript] = Field(default={}, description="Prosecution scripts keyed by application_id.")
    counters: Dict[str, int] = Field(
        default_factory=lambda: {
            "next_owner": 1,
            "next_mark": 1,
            "next_application": 1,
            "next_gs": 1,
            "next_specimen": 1,
            "next_event": 1,
            "next_payment": 1,
            "next_serial": 98001345,
            "next_confirmation": 1779403345,
            "next_registration": 5000001,
            "application_counter": 0,
        },
        description="Deterministic counters used to derive identifiers.",
    )


DATABASE_SCHEMA = [
    ColorClaim,
    Owner,
    Mark,
    DeadlineItem,
    Docket,
    Application,
    GoodsServicesEntry,
    Specimen,
    OfficeAction,
    ProsecutionEvent,
    FeeLine,
    FeePayment,
    RegisterRecord,
    IdManualEntry,
    ScriptEvent,
    ProsecutionScript,
    SimulationClock,
    USPTOTrademarkCenterState,
]

# --------------------------------------------------------------------------- #
# Environment class
# --------------------------------------------------------------------------- #


class USPTOTrademarkCenterDocket:
    """USPTO Trademark Center Docket — trademark clearance, filing, and prosecution."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = USPTOTrademarkCenterState(**config)

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #

    @staticmethod
    def _parse_date(value: str) -> date:
        return date.fromisoformat(str(value)[:10])

    @staticmethod
    def _fmt(value: date) -> str:
        return value.isoformat()

    def _add_days(self, value: Optional[str], days: int) -> Optional[str]:
        if not value:
            return value
        return self._fmt(self._parse_date(value) + timedelta(days=days))

    def _add_months(self, value: Optional[str], months: int) -> Optional[str]:
        if not value:
            return value
        d = self._parse_date(value)
        idx = d.year * 12 + (d.month - 1) + months
        year = idx // 12
        month = idx % 12 + 1
        if month == 2:
            dim = 29 if (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)) else 28
        elif month in (4, 6, 9, 11):
            dim = 30
        else:
            dim = 31
        return date(year, month, min(d.day, dim)).isoformat()

    def _days_between(self, a: str, b: str) -> int:
        return (self._parse_date(b) - self._parse_date(a)).days

    def _advance_clock(self) -> None:
        self.config.current_time = self._add_days(self.config.current_time, CLOCK_STEP_DAYS)

    def _next_id(self, key: str) -> int:
        n = int(self.config.counters.get(key, 1))
        self.config.counters[key] = n + 1
        return n

    def _find_app_by_serial(self, serial_number: str) -> Optional[Application]:
        for app in self.config.applications.values():
            if app.serial_number == serial_number:
                return app
        return None

    def _all_gs(self, app: Application) -> List[GoodsServicesEntry]:
        return [gs for gs in self.config.goods_services.values() if gs.application_id == app.application_id]

    def _active_gs(self, app: Application) -> List[GoodsServicesEntry]:
        return [gs for gs in self._all_gs(app) if gs.status == "active"]

    def _app_specimens(self, app: Application) -> List[Specimen]:
        return [s for s in self.config.specimens.values() if s.application_id == app.application_id]

    def _specimens_for_class(self, application_id: str, class_number: int) -> List[Specimen]:
        return [
            s
            for s in self.config.specimens.values()
            if s.application_id == application_id and s.class_number == class_number and s.status in ("submitted", "accepted")
        ]

    @staticmethod
    def _normalize(value: str) -> str:
        return "".join(ch for ch in value.upper() if ch.isalnum())

    @staticmethod
    def _levenshtein(a: str, b: str) -> int:
        if a == b:
            return 0
        if not a:
            return len(b)
        if not b:
            return len(a)
        prev = list(range(len(b) + 1))
        for i, ca in enumerate(a, 1):
            cur = [i]
            for j, cb in enumerate(b, 1):
                cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
            prev = cur
        return prev[-1]

    def _similar(self, a: str, b: str) -> bool:
        na, nb = self._normalize(a), self._normalize(b)
        if not na or not nb:
            return False
        if na == nb:
            return True
        if na in nb or nb in na:
            return True
        return self._levenshtein(na, nb) <= 2

    @staticmethod
    def _parse_classes(international_class: List[str]) -> List[int]:
        out = []
        for item in international_class:
            digits = "".join(ch for ch in item if ch.isdigit())
            if digits:
                out.append(int(digits))
        return out

    def _related_class(self, cls: int, rec_classes: List[int]) -> bool:
        for rc in rec_classes:
            if cls == rc:
                return True
            if cls in RELATED_CLASSES.get(rc, set()):
                return True
            if rc in RELATED_CLASSES.get(cls, set()):
                return True
        return False

    def _clearance_verdict(self, app: Application) -> tuple:
        mark = self.config.marks[app.mark_id]
        wordmark = (mark.wordmark_text or "").strip()
        classes = sorted({gs.class_number for gs in self._active_gs(app)})
        verdict = "green"
        conflicts = []
        seen = set()
        for rec in sorted(self.config.register.values(), key=lambda r: r.serial_number):
            rec_word = (rec.wordmark or "").strip()
            rec_classes = self._parse_classes(rec.international_class)
            if not wordmark or not rec_word:
                continue
            identical = self._normalize(wordmark) == self._normalize(rec_word)
            similar = self._similar(wordmark, rec_word)
            for cls in classes:
                if identical and cls in rec_classes:
                    verdict = "red"
                    if rec.serial_number not in seen:
                        seen.add(rec.serial_number)
                        conflicts.append(
                            {
                                "serial_number": rec.serial_number,
                                "wordmark": rec.wordmark,
                                "class_number": cls,
                                "status": rec.status,
                                "rationale": "Identical wordmark in the same Nice class",
                            }
                        )
                    break
            for cls in classes:
                if verdict == "red":
                    break
                if similar and cls in rec_classes:
                    verdict = "yellow"
                    if rec.serial_number not in seen:
                        seen.add(rec.serial_number)
                        conflicts.append(
                            {
                                "serial_number": rec.serial_number,
                                "wordmark": rec.wordmark,
                                "class_number": cls,
                                "status": rec.status,
                                "rationale": "Similar wordmark in the same Nice class",
                            }
                        )
                    break
                if identical and self._related_class(cls, rec_classes):
                    verdict = "yellow"
                    if rec.serial_number not in seen:
                        seen.add(rec.serial_number)
                        conflicts.append(
                            {
                                "serial_number": rec.serial_number,
                                "wordmark": rec.wordmark,
                                "class_number": cls,
                                "status": rec.status,
                                "rationale": "Identical mark in a related Nice class",
                            }
                        )
                    break
        conflicts.sort(key=lambda c: (c["serial_number"], c["class_number"]))
        return verdict, conflicts

    @staticmethod
    def _specimen_verdict(specimen: Specimen) -> str:
        text = f"{specimen.file_name} {specimen.description}".lower()
        if any(k in text for k in ("mockup", "superimposed", "digitally", "digital")):
            return "refused"
        return "accepted"

    def _oa_refusals(self, app: Application, index: int) -> List[str]:
        _verdict, conflicts = self._clearance_verdict(app)
        refusals = []
        if index == 1:
            if conflicts:
                c = conflicts[0]
                prefix = "Registration No. " if c.get("registration_id") else "Serial No. "
                cite = c.get("registration_id") or c.get("serial_number")
                refusals.append(
                    f"Section 2(d) Likelihood of Confusion citing {prefix}{cite} for the mark {c['wordmark']} in class {c['class_number']}"
                )
            refused = [s for s in self._app_specimens(app) if self._specimen_verdict(s) == "refused"]
            if refused:
                refusals.append("Specimen does not show the mark as used in commerce")
            for gs in sorted(self._active_gs(app), key=lambda g: g.class_number):
                if "{" in gs.identification or not gs.identification.strip():
                    refusals.append("Identification indefinite")
                    break
            if not refusals:
                refusals.append("Identification indefinite")
        else:
            refusals.append("Final refusal of all outstanding refusals")
        return refusals

    def _stored_oa(self, app: Application, document_id: str) -> Optional[OfficeAction]:
        for oa in self.config.office_actions.values():
            if oa.serial_number == app.serial_number and oa.document_id == document_id:
                return oa
        return None

    def _oa_dict(self, app: Application, index: int, action_type: str, mailed: str, refusals: List[str]) -> dict:
        return {
            "office_action_id": f"oa_{app.serial_number}_{index}",
            "serial_number": app.serial_number or "",
            "document_id": f"doc-oa-{index}",
            "action_type": action_type,
            "mailed_date": mailed,
            "response_due_date": self._add_months(mailed, 3) or "",
            "refusals": refusals,
            "status": "awaiting_response",
            "response_text": None,
            "response_date": None,
            "extension_granted": False,
        }

    def _overlay_oa(self, app: Application, oa_dict: dict) -> dict:
        stored = self._stored_oa(app, oa_dict["document_id"])
        if stored is None:
            return oa_dict
        merged = dict(oa_dict)
        merged["status"] = stored.status
        merged["response_text"] = stored.response_text
        merged["response_date"] = stored.response_date
        merged["extension_granted"] = stored.extension_granted
        merged["response_due_date"] = stored.response_due_date
        return merged

    def _oa_plan(self, app: Application) -> List[dict]:
        if app.prosecution_path not in ("first_oa_then_approve", "first_final_then_approve"):
            return []
        filing = app.filing_date or self.config.current_time
        oas = []
        oa1_mailed = self._add_days(filing, 108)
        oa1 = self._oa_dict(app, 1, "non_final", oa1_mailed, self._oa_refusals(app, 1))
        oa1 = self._overlay_oa(app, oa1)
        oas.append(oa1)
        if oa1["status"] == "responded" and oa1["response_date"] and app.prosecution_path == "first_final_then_approve":
            oa2_mailed = self._add_days(oa1["response_date"], 45)
            oa2 = self._oa_dict(app, 2, "final", oa2_mailed, self._oa_refusals(app, 2))
            oa2 = self._overlay_oa(app, oa2)
            oas.append(oa2)
        return oas

    def _find_oa_by_doc(self, app: Application, document_id: str) -> Optional[dict]:
        for oa in self._oa_plan(app):
            if oa["document_id"] == document_id:
                return oa
        return None

    def _approval_dates(self, app: Application, planned_approval: str) -> tuple:
        if app.aau_filed_date:
            approval = max(planned_approval, self._add_days(app.aau_filed_date, 30))
        else:
            approval = planned_approval
        return approval, self._add_days(approval, 30)

    def _derive(self, app: Application) -> dict:
        """Deterministically compute events, OAs, documents, and current status."""
        if app.status == "draft" or not app.filing_date:
            return {
                "events": [],
                "oas": [],
                "documents": [],
                "status_code": None,
                "status_description": None,
                "status_date": None,
                "notice_of_allowance_date": None,
                "sou_due_date": None,
                "published_for_opposition_date": None,
                "examining_attorney": None,
                "registration_number": None,
                "abandoned": False,
                "abandoned_code": None,
                "abandoned_date": None,
                "registered": False,
                "registration_date": None,
            }
        now = self.config.current_time
        filing = app.filing_date or now
        path = app.prosecution_path or "clean_approval"
        events: List[dict] = []
        oas: List[dict] = []
        docs: List[dict] = []
        out = {
            "events": events,
            "oas": oas,
            "documents": docs,
            "status_code": None,
            "status_description": None,
            "status_date": None,
            "notice_of_allowance_date": None,
            "sou_due_date": None,
            "published_for_opposition_date": None,
            "examining_attorney": None,
            "registration_number": None,
            "abandoned": False,
            "abandoned_code": None,
            "abandoned_date": None,
            "registered": False,
            "registration_date": None,
        }

        def add_event(code: int, desc: str, event_date: Optional[str]) -> None:
            if event_date and event_date <= now:
                events.append({"code": code, "description": desc, "date": event_date})

        add_event(630, "NEW APPLICATION - RECORD INITIALIZED NOT ASSIGNED TO EXAMINER", filing)
        assign_date = self._add_days(filing, 92)
        add_event(638, "NEW APPLICATION - ASSIGNED TO AN EXAMINER", assign_date)
        if assign_date and assign_date <= now:
            out["examining_attorney"] = "Linda M. Zander"

        def tail(approval_date: str, publish_date: str) -> None:
            if app.sou_filed_date:
                add_event(744, "STATEMENT OF USE - FILED", app.sou_filed_date)
                reg_date = self._add_days(app.sou_filed_date, 30)
                add_event(700, "REGISTERED", reg_date)
                if reg_date and reg_date <= now:
                    out["registered"] = True
                    out["registration_date"] = reg_date
            elif app.aau_filed_date:
                reg_date = self._add_days(publish_date, 90)
                add_event(700, "REGISTERED", reg_date)
                if reg_date and reg_date <= now:
                    out["registered"] = True
                    out["registration_date"] = reg_date
            elif app.filing_basis == "section_1a":
                reg_date = self._add_days(publish_date, 90)
                add_event(700, "REGISTERED", reg_date)
                if reg_date and reg_date <= now:
                    out["registered"] = True
                    out["registration_date"] = reg_date
            else:
                noa_date = self._add_days(publish_date, 30)
                add_event(688, "NOTICE OF ALLOWANCE - ISSUED", noa_date)
                if noa_date and noa_date <= now:
                    out["notice_of_allowance_date"] = noa_date
                    sou_due = app.sou_due_date or self._add_months(noa_date, 6)
                    out["sou_due_date"] = sou_due
                    if not app.sou_filed_date and sou_due and now > sou_due:
                        add_event(606, "ABANDONED - NO STATEMENT OF USE FILED", sou_due)
                        out["abandoned"] = True
                        out["abandoned_code"] = 606
                        out["abandoned_date"] = sou_due

        if path == "clean_approval":
            planned_approval = self._add_days(filing, 120)
            approval_date, publish_date = self._approval_dates(app, planned_approval)
            add_event(680, "APPROVED FOR PUBLICATION", approval_date)
            add_event(686, "PUBLISHED FOR OPPOSITION", publish_date)
            if publish_date and publish_date <= now:
                out["published_for_opposition_date"] = publish_date
            tail(approval_date, publish_date)
        else:
            oa_plan = self._oa_plan(app)
            for oa in oa_plan:
                if not oa["mailed_date"] or oa["mailed_date"] > now:
                    continue
                oas.append(oa)
                if oa["action_type"] == "non_final":
                    add_event(641, "NON-FINAL ACTION - MAILED", oa["mailed_date"])
                else:
                    add_event(645, "FINAL REFUSAL - MAILED", oa["mailed_date"])
                if oa["status"] == "responded" and oa["response_date"]:
                    if oa["action_type"] == "non_final":
                        add_event(661, "RESPONSE AFTER NON-FINAL ACTION - ENTERED", oa["response_date"])
                    else:
                        add_event(663, "RESPONSE AFTER FINAL REJECTION - ENTERED", oa["response_date"])
                elif oa["status"] in ("awaiting_response", "extension_granted") and oa["response_due_date"] and now > oa["response_due_date"]:
                    add_event(602, "ABANDONED - FAILURE TO RESPOND", oa["response_due_date"])
                    out["abandoned"] = True
                    out["abandoned_code"] = 602
                    out["abandoned_date"] = oa["response_due_date"]
            if oa_plan and oa_plan[-1]["status"] == "responded" and oa_plan[-1]["response_date"]:
                last = oa_plan[-1]
                planned_approval = self._add_days(last["response_date"], 45)
                approval_date, publish_date = self._approval_dates(app, planned_approval)
                add_event(680, "APPROVED FOR PUBLICATION", approval_date)
                add_event(686, "PUBLISHED FOR OPPOSITION", publish_date)
                if publish_date and publish_date <= now:
                    out["published_for_opposition_date"] = publish_date
                tail(approval_date, publish_date)

        # Documents.
        for oa in oas:
            is_non_final = oa["action_type"] == "non_final"
            docs.append(
                {
                    "document_id": oa["document_id"],
                    "type": "Office Action (Non-Final)" if is_non_final else "Office Action (Final)",
                    "title": "OFFICE ACTION (NON-FINAL)" if is_non_final else "OFFICE ACTION (FINAL)",
                    "description": (oa["refusals"] or ["Examiner action"])[0],
                    "pages": 4,
                    "date": oa["mailed_date"],
                }
            )
            if oa["status"] == "responded" and oa["response_date"]:
                docs.append(
                    {
                        "document_id": f"resp-{oa['document_id']}",
                        "type": "Response to Office Action",
                        "title": "RESPONSE TO OFFICE ACTION",
                        "description": "Applicant's response to office action",
                        "pages": 2,
                        "date": oa["response_date"],
                    }
                )
        if out["abandoned"]:
            reason = "Abandonment - No Statement of Use filed" if out["abandoned_code"] == 606 else "Abandonment - Failure to Respond"
            docs.append(
                {
                    "document_id": "doc-ab-1",
                    "type": "Notice of Abandonment",
                    "title": "NOTICE OF ABANDONMENT",
                    "description": reason,
                    "pages": 1,
                    "date": out["abandoned_date"] or now,
                }
            )
        if out["notice_of_allowance_date"]:
            docs.append(
                {
                    "document_id": "doc-noa-1",
                    "type": "Notice of Allowance",
                    "title": "NOTICE OF ALLOWANCE",
                    "description": "Notice of Allowance - Issued",
                    "pages": 2,
                    "date": out["notice_of_allowance_date"],
                }
            )
        if app.aau_filed_date:
            docs.append(
                {
                    "document_id": "doc-aau-1",
                    "type": "Amendment to Allege Use",
                    "title": "AMENDMENT TO ALLEGE USE",
                    "description": "Amendment to Allege Use - Filed",
                    "pages": 2,
                    "date": app.aau_filed_date,
                }
            )
        if app.sou_filed_date:
            docs.append(
                {
                    "document_id": "doc-sou-1",
                    "type": "Statement of Use",
                    "title": "STATEMENT OF USE",
                    "description": "Statement of Use - Filed",
                    "pages": 3,
                    "date": app.sou_filed_date,
                }
            )
        if out["registered"]:
            docs.append(
                {
                    "document_id": "doc-reg-1",
                    "type": "Registration Certificate",
                    "title": "REGISTRATION CERTIFICATE",
                    "description": "Certificate of Registration",
                    "pages": 1,
                    "date": out["registration_date"] or now,
                }
            )

        # Current status.
        if out["abandoned"]:
            out["status_code"] = out["abandoned_code"]
            out["status_description"] = STATUS_TEXT.get(out["abandoned_code"] or 602, "Abandoned")
            out["status_date"] = out["abandoned_date"] or now
        elif out["registered"]:
            out["status_code"] = 700
            out["status_description"] = STATUS_TEXT[700]
            out["status_date"] = out["registration_date"] or now
            out["registration_number"] = app.registration_number
        elif events:
            last = max(events, key=lambda e: (e["date"], e["code"]))
            out["status_code"] = last["code"]
            out["status_description"] = STATUS_TEXT.get(last["code"], last["description"])
            out["status_date"] = last["date"]
        return out

    def _event_exists(self, app: Application, code: int, event_date: str) -> bool:
        sn = app.serial_number or ""
        for ev in self.config.prosecution_events.values():
            if ev.serial_number == sn and ev.code == code and ev.date == event_date:
                return True
        return False

    def _append_event(self, app: Application, code: int, desc: str, event_date: str) -> str:
        n = self._next_id("next_event")
        eid = f"evt_{n:04d}"
        self.config.prosecution_events[eid] = ProsecutionEvent(
            event_id=eid,
            serial_number=app.serial_number or "",
            code=code,
            date=event_date,
            description=desc,
        )
        return eid

    def _abandon(self, app: Application, reason: str, event_date: str) -> None:
        if reason == "no_sou":
            code = 606
            desc = "ABANDONED - NO STATEMENT OF USE FILED"
        else:
            code = 602
            desc = "ABANDONED - FAILURE TO RESPOND"
        app.status = "abandoned"
        app.status_code = code
        app.status_description = STATUS_TEXT[code]
        app.status_date = event_date
        if not self._event_exists(app, code, event_date):
            self._append_event(app, code, desc, event_date)

    def _sync_engine(self) -> None:
        for app_id in sorted(self.config.applications.keys()):
            app = self.config.applications[app_id]
            if app.status == "draft" or not app.serial_number:
                continue
            derived = self._derive(app)
            for ev in derived["events"]:
                if not self._event_exists(app, ev["code"], ev["date"]):
                    self._append_event(app, ev["code"], ev["description"], ev["date"])
            for oa in derived["oas"]:
                oid = oa["office_action_id"]
                if oid not in self.config.office_actions:
                    self.config.office_actions[oid] = OfficeAction(**oa)
            if derived.get("notice_of_allowance_date"):
                app.notice_of_allowance_date = derived["notice_of_allowance_date"]
            if derived.get("sou_due_date"):
                app.sou_due_date = derived["sou_due_date"]
            if derived.get("published_for_opposition_date"):
                app.published_for_opposition_date = derived["published_for_opposition_date"]
            if derived.get("examining_attorney"):
                app.examining_attorney = derived["examining_attorney"]
            if derived["registered"] and not app.registration_number:
                app.registration_number = str(self._next_id("next_registration"))
            if derived["abandoned"] and app.status != "abandoned":
                app.status = "abandoned"
            if derived["registered"] and app.status != "registered":
                app.status = "registered"
            app.status_code = derived["status_code"]
            app.status_description = derived["status_description"]
            app.status_date = derived["status_date"]

    def _payment_for(self, app: Application) -> Optional[FeePayment]:
        for pay in self.config.fee_payments.values():
            if pay.application_id == app.application_id:
                return pay
        return None

    def _add_fee_line(self, app: Application, line: dict) -> None:
        pay = self._payment_for(app)
        if pay is None:
            return
        pay.lines.append(FeeLine(**line))
        pay.total_amount = round(pay.total_amount + float(line.get("amount") or 0.0), 2)

    def _missing_requirements(self, app: Application, owner: Owner) -> List[str]:
        missing = []
        if not owner.name:
            missing.append("Applicant name missing")
        if not owner.legal_entity_type:
            missing.append("Applicant legal entity type missing")
        if not owner.domicile_address:
            missing.append("Applicant domicile address missing")
        if not owner.email:
            missing.append("Applicant email missing")
        active = self._active_gs(app)
        if not active:
            missing.append("At least one class with an identification required")
        for gs in sorted(active, key=lambda g: g.class_number):
            if "{" in gs.identification or not gs.identification.strip():
                missing.append(f"Identification incomplete for class {gs.class_number}")
        if app.filing_basis == "section_1a":
            if not app.first_use_anywhere_date or not app.first_use_in_commerce_date:
                missing.append("First use dates required for Section 1(a)")
            for gs in sorted(active, key=lambda g: g.class_number):
                if not self._specimens_for_class(app.application_id, gs.class_number):
                    missing.append(f"Specimen required for Section 1(a) class {gs.class_number}")
        if not app.verify_statement:
            missing.append("Verified statement not signed")
        if app.verify_statement_date and self._days_between(app.verify_statement_date, self.config.current_time) > 365:
            missing.append("Verified statement is stale (must be filed within one year of signing)")
        if owner.citizenship and owner.citizenship.upper() not in ("US", "USA", "UNITED STATES", "UNITED STATES OF AMERICA"):
            if not owner.attorney:
                missing.append("Attorney required for owner domiciled outside the United States")
        return missing

    def _fee_lines(self, app: Application, owner: Owner) -> tuple:
        lines = []
        for gs in sorted(self._active_gs(app), key=lambda g: g.class_number):
            lines.append(
                {"fee_type": "base_application_fee", "class_number": gs.class_number, "per_class_amount": 350.0, "amount": 350.0}
            )
            if not owner.legal_entity_type or not owner.domicile_address:
                lines.append(
                    {
                        "fee_type": "insufficient_information_fee",
                        "class_number": gs.class_number,
                        "per_class_amount": 100.0,
                        "amount": 100.0,
                    }
                )
            if gs.source == "free_form" or "{" in gs.identification:
                lines.append(
                    {"fee_type": "free_form_text_fee", "class_number": gs.class_number, "per_class_amount": 200.0, "amount": 200.0}
                )
                if gs.character_count > 1000:
                    groups = (gs.character_count - 1000 + 999) // 1000
                    lines.append(
                        {
                            "fee_type": "excess_character_fee",
                            "class_number": gs.class_number,
                            "per_class_amount": 200.0,
                            "quantity": groups,
                            "amount": 200.0 * groups,
                        }
                    )
        total = round(sum(float(l["amount"]) for l in lines), 2)
        return lines, total

    @staticmethod
    def _format_address(addr: dict) -> str:
        if not addr:
            return ""
        street = addr.get("street") or addr.get("address") or addr.get("line1") or ""
        city = addr.get("city") or ""
        state = addr.get("state") or addr.get("province") or ""
        zipc = addr.get("postal_code") or addr.get("zip") or addr.get("postal") or ""
        return ", ".join(p for p in (street, city, state, zipc) if p)

    @staticmethod
    def _entity_label(value: str) -> str:
        return ENTITY_LABELS.get(value, value or "")

    @staticmethod
    def _date_only(value: str) -> str:
        return str(value)[:10] if value else ""

    @staticmethod
    def _parse_owner_name(text: str) -> dict:
        match = re.match(r"^(.*?)\s*\((.*?);\s*(.*?)\)$", text)
        if match:
            name = match.group(1).strip()
            entity = match.group(2).strip().title()
            citizenship = match.group(3).strip()
        else:
            name = text.strip()
            entity = ""
            citizenship = ""
        return {"name": name, "legal_entity_type": entity, "citizenship": citizenship}

    @staticmethod
    def _parse_gs_text(text: str) -> tuple:
        match = re.match(r"IC\s+(\d+):\s*\[\s*(.*?)\s*\]", text)
        if match:
            return int(match.group(1)), match.group(2)
        return None, text

    def _register_to_search(self, rec: RegisterRecord) -> dict:
        return {
            "id": rec.serial_number,
            "serial_number": rec.serial_number,
            "registration_id": rec.registration_id,
            "wordmark": rec.wordmark,
            "mark_type": [rec.mark_type],
            "status": rec.status,
            "filed_date": rec.filed_date,
            "owner_name": [rec.owner_name],
            "international_class": rec.international_class,
            "goods_and_services": rec.goods_and_services,
        }

    def _register_details(self, serial_number: str) -> dict:
        rec = self.config.register[serial_number]
        classes = []
        for text in rec.goods_and_services:
            cls, ident = self._parse_gs_text(text)
            if cls is not None:
                classes.append(
                    {
                        "class_number": cls,
                        "identification": ident,
                        "first_use_anywhere_date": None,
                        "first_use_in_commerce_date": None,
                    }
                )
        filed = self._date_only(rec.filed_date)
        if rec.status == "Registered":
            history = [
                {"date": filed, "code": 630, "description": "NEW APPLICATION - RECORD INITIALIZED NOT ASSIGNED TO EXAMINER"},
                {"date": filed, "code": 680, "description": "APPROVED FOR PUBLICATION"},
                {"date": filed, "code": 700, "description": "REGISTERED"},
            ]
        else:
            history = [
                {"date": filed, "code": 630, "description": "NEW APPLICATION - RECORD INITIALIZED NOT ASSIGNED TO EXAMINER"}
            ]
        return {
            "serial_number": rec.serial_number,
            "registration_id": rec.registration_id,
            "status": "Registered" if rec.status == "Registered" else "Pending",
            "status_date": filed,
            "mark_type": [rec.mark_type],
            "tm5_status": "LIVE",
            "owners": [self._parse_owner_name(rec.owner_name)],
            "classes": classes,
            "attorney": None,
            "correspondent": rec.owner_name,
            "prosecution_history": history,
        }

    def _app_details(self, app: Application) -> dict:
        derived = self._derive(app)
        owner = self.config.owners[app.owner_id]
        mark = self.config.marks[app.mark_id]
        active = sorted(self._active_gs(app), key=lambda g: g.class_number)
        address = self._format_address(owner.domicile_address or {})
        correspondent = f"{owner.name}, {address}" if owner.name and address else (owner.name or address)
        return {
            "serial_number": app.serial_number,
            "registration_id": app.registration_number,
            "status": derived["status_description"] or app.status_description,
            "status_date": derived["status_date"] or app.status_date,
            "mark_type": ["TRADEMARK"],
            "tm5_status": "LIVE" if derived["status_code"] not in (602, 606) else "DEAD",
            "owners": [
                {
                    "name": owner.name,
                    "legal_entity_type": self._entity_label(owner.legal_entity_type),
                    "citizenship": owner.citizenship,
                }
            ],
            "classes": [
                {
                    "class_number": gs.class_number,
                    "identification": gs.identification,
                    "first_use_anywhere_date": app.first_use_anywhere_date,
                    "first_use_in_commerce_date": app.first_use_in_commerce_date,
                }
                for gs in active
            ],
            "attorney": owner.attorney,
            "correspondent": correspondent,
            "prosecution_history": [
                {"date": e["date"], "code": e["code"], "description": e["description"]}
                for e in sorted(derived["events"], key=lambda e: (e["date"], e["code"]))
            ],
        }

    def _specimens_from_dict(self, spec_dict: dict, application_id: str) -> List[dict]:
        specs = []
        if not isinstance(spec_dict, dict) or not spec_dict:
            return specs
        if "class_number" in spec_dict:
            try:
                cls = int(spec_dict["class_number"])
            except (TypeError, ValueError):
                cls = None
            if cls is not None:
                specs.append(
                    {
                        "class_number": cls,
                        "specimen_type": str(spec_dict.get("specimen_type") or ""),
                        "file_name": str(spec_dict.get("file_name") or ""),
                        "description": str(spec_dict.get("description") or ""),
                    }
                )
        else:
            for key in sorted(spec_dict.keys()):
                try:
                    cls = int(key)
                except (TypeError, ValueError):
                    continue
                v = spec_dict[key]
                if isinstance(v, dict):
                    specs.append(
                        {
                            "class_number": cls,
                            "specimen_type": str(v.get("specimen_type") or ""),
                            "file_name": str(v.get("file_name") or ""),
                            "description": str(v.get("description") or ""),
                        }
                    )
        return specs

    def _document_text(self, app: Application, doc: dict) -> str:
        mark = self.config.marks[app.mark_id]
        word = mark.wordmark_text or ""
        sn = app.serial_number or ""
        doc_type = doc["type"]
        if doc_type.startswith("Office Action"):
            oa = self._find_oa_by_doc(app, doc["document_id"])
            refusals = oa["refusals"] if oa else []
            refusals_text = "\n".join(f"REFUSAL - {r}" for r in refusals)
            due = (oa or {}).get("response_due_date") or ""
            ext = self._add_months(due, 3) if due else ""
            return (
                f"UNITED STATES PATENT AND TRADEMARK OFFICE\n"
                f"SERIAL NUMBER: {sn}  MARK: {word}\n"
                f"{doc['title']} — MAILED {doc['date']}\n\n"
                f"{refusals_text}\n"
                f"Applicant must respond by {due} (three months from the mailing date), "
                f"extendable to {ext} with a paid three-month extension."
            )
        if doc_type == "Response to Office Action":
            oa_doc_id = doc["document_id"].replace("resp-", "", 1)
            oa = self._find_oa_by_doc(app, oa_doc_id)
            text = (oa or {}).get("response_text") or ""
            return (
                f"UNITED STATES PATENT AND TRADEMARK OFFICE\n"
                f"SERIAL NUMBER: {sn}  MARK: {word}\n"
                f"RESPONSE TO OFFICE ACTION — ENTERED {doc['date']}\n\n{text}"
            )
        if doc_type == "Notice of Allowance":
            return (
                f"UNITED STATES PATENT AND TRADEMARK OFFICE\n"
                f"SERIAL NUMBER: {sn}  MARK: {word}\n"
                f"NOTICE OF ALLOWANCE — ISSUED {doc['date']}\n\n"
                f"A notice of allowance has been issued. Applicant must file a Statement of Use "
                f"within 6 months of {doc['date']}."
            )
        if doc_type == "Notice of Abandonment":
            return (
                f"UNITED STATES PATENT AND TRADEMARK OFFICE\n"
                f"SERIAL NUMBER: {sn}  MARK: {word}\n"
                f"NOTICE OF ABANDONMENT — {doc['date']}\n\n"
                f"The application is abandoned because the applicant failed to take the required "
                f"action by the applicable deadline."
            )
        if doc_type == "Amendment to Allege Use":
            return (
                f"UNITED STATES PATENT AND TRADEMARK OFFICE\n"
                f"SERIAL NUMBER: {sn}  MARK: {word}\n"
                f"AMENDMENT TO ALLEGE USE — FILED {doc['date']}\n\n"
                f"Amendment to allege use under 15 U.S.C. 1051(c) filed."
            )
        if doc_type == "Statement of Use":
            return (
                f"UNITED STATES PATENT AND TRADEMARK OFFICE\n"
                f"SERIAL NUMBER: {sn}  MARK: {word}\n"
                f"STATEMENT OF USE — FILED {doc['date']}\n\n"
                f"Statement of use under 15 U.S.C. 1051(d) filed."
            )
        if doc_type == "Registration Certificate":
            return (
                f"UNITED STATES PATENT AND TRADEMARK OFFICE\n"
                f"SERIAL NUMBER: {sn}  MARK: {word}\n"
                f"REGISTRATION CERTIFICATE — ISSUED {doc['date']}\n\n"
                f"Registration No. {app.registration_number} is hereby issued."
            )
        return (
            f"UNITED STATES PATENT AND TRADEMARK OFFICE\n"
            f"SERIAL NUMBER: {sn}  MARK: {word}\n"
            f"{doc['title']} — {doc['date']}"
        )

    # ------------------------------------------------------------------ #
    # Tools
    # ------------------------------------------------------------------ #

    @tool
    def search_trademarks(self, query: str, limit: int = 10, offset: int = 0) -> dict:
        """Search the seeded trademark register for clearance.

        Numeric serial-number queries match exactly; text queries match the
        wordmark field with phrase boosting. Results are paginated.

        Args:
            query: Wordmark text or numeric serial number to search.
            limit: Maximum number of results to return.
            offset: Pagination offset.

        Returns:
            Dictionary with limit, query, total, offset, and a trademarks list.
        """
        q = (query or "").strip()
        if not q:
            return {"error": "InvalidQueryError", "message": "query must not be empty"}
        records = list(self.config.register.values())
        if q.isdigit():
            matches = [r for r in records if r.serial_number == q]
        else:
            ql = q.lower()
            scored = []
            for r in records:
                wl = (r.wordmark or "").lower()
                if ql == wl:
                    score = 0
                elif wl.startswith(ql):
                    score = 1
                elif ql in wl:
                    score = 2
                elif wl in ql:
                    score = 3
                else:
                    continue
                scored.append((score, r.filed_date, r.serial_number, r))
            scored.sort(key=lambda t: (t[0], t[1], t[2]))
            matches = [t[3] for t in scored]
        total = len(matches)
        page = matches[offset : offset + limit] if offset >= 0 else []
        return {
            "limit": limit,
            "query": query,
            "total": total,
            "offset": offset,
            "trademarks": [self._register_to_search(r) for r in page],
        }

    @tool
    def get_trademark_details(self, serial_number: str) -> dict:
        """Look up full case details by serial number.

        Args:
            serial_number: 8-digit serial number of the trademark.

        Returns:
            Dictionary with owner, classes, attorney, correspondent, status, and
            prosecution history for the mark.
        """
        if serial_number in self.config.register:
            return self._register_details(serial_number)
        app = self._find_app_by_serial(serial_number)
        if app is None:
            return {"error": "NotFoundError"}
        return self._app_details(app)

    @tool
    def search_id_manual(self, keyword: str, class_number: Optional[int] = None, entry_status: Optional[str] = None) -> dict:
        """Search the Trademark ID Manual for acceptable identifications.

        Args:
            keyword: Search keyword for the identification.
            class_number: Optional Nice class filter from 1 to 45.
            entry_status: Optional A, M, or X filter.

        Returns:
            Dictionary with a results list of matching ID Manual entries.
        """
        kw = (keyword or "").strip().lower()
        if not kw:
            return {"error": "NoResults"}
        results = []
        for entry in self.config.id_manual:
            if entry_status and entry.status != entry_status:
                continue
            if class_number is not None and entry.class_number != class_number:
                continue
            if kw not in entry.entry.lower():
                continue
            results.append(entry)
        if not results:
            return {"error": "NoResults"}
        results.sort(key=lambda e: (e.class_number, e.id))
        return {
            "results": [
                {
                    "id": e.id,
                    "class_number": e.class_number,
                    "entry": e.entry,
                    "status": e.status,
                    "tm5": e.tm5,
                    "note": e.note,
                }
                for e in results
            ]
        }

    @tool
    def get_fee_schedule(self) -> dict:
        """Return the official per-class USPTO fee schedule.

        Returns:
            Dictionary with base, additional, ITU, and revival fees.
        """
        return {
            "base_application_fee_per_class": 350,
            "additional_fees": {
                "insufficient_information_per_class": 100,
                "free_form_text_per_class": 200,
                "excess_characters_per_additional_1000": 200,
                "payment_refused_processing_fee": 50,
            },
            "itu_fees": {
                "amendment_to_allege_use_per_class": 150,
                "statement_of_use_per_class": 150,
                "extension_to_file_statement_of_use_per_class": 125,
            },
            "petition_to_revive": 250,
        }

    @tool
    def create_application(
        self,
        owner: dict,
        mark: dict,
        filing_basis: str,
        first_use_anywhere_date: Optional[str] = None,
        first_use_in_commerce_date: Optional[str] = None,
    ) -> dict:
        """Start a Trademark Center base-application draft.

        Creates the Owner, Mark, and Application in draft status. Section 1(a)
        requires both first-use dates.

        Args:
            owner: Owner details (name, legal_entity_type, citizenship, domicile_address, email, optional attorney).
            mark: Mark details (mark_type, wordmark_text, mark_image, description, color_claim, translation, transliteration).
            filing_basis: section_1a or section_1b.
            first_use_anywhere_date: Required for section_1a.
            first_use_in_commerce_date: Required for section_1a.

        Returns:
            Dictionary with the new application_id, draft status, mark, owner, and filing basis.
        """
        if not owner or not isinstance(owner, dict):
            return {"error": "MissingOwnerInfoError"}
        if not mark or not isinstance(mark, dict):
            return {"error": "MissingMarkError"}
        if filing_basis not in ("section_1a", "section_1b"):
            return {"error": "InvalidBasisError"}
        if (
            not owner.get("name")
            or not owner.get("legal_entity_type")
            or not owner.get("citizenship")
            or not owner.get("domicile_address")
            or not owner.get("email")
        ):
            return {"error": "MissingOwnerInfoError"}
        mark_type = mark.get("mark_type")
        if mark_type == "standard_character":
            if not mark.get("wordmark_text"):
                return {"error": "MissingMarkError"}
        elif mark_type == "design":
            if not mark.get("mark_image") or not mark.get("description"):
                return {"error": "MissingMarkError"}
        else:
            return {"error": "MissingMarkError"}
        if filing_basis == "section_1a":
            if not first_use_anywhere_date or not first_use_in_commerce_date:
                return {"error": "FirstUseDatesRequiredError"}

        owner_id = f"own_{self._next_id('next_owner'):03d}"
        owner_model = Owner(
            owner_id=owner_id,
            name=str(owner["name"]),
            legal_entity_type=str(owner["legal_entity_type"]),
            citizenship=str(owner.get("citizenship") or ""),
            state_of_organization=owner.get("state_of_organization"),
            domicile_address=dict(owner["domicile_address"]) if isinstance(owner["domicile_address"], dict) else None,
            email=str(owner["email"]),
            attorney=dict(owner["attorney"]) if isinstance(owner.get("attorney"), dict) else None,
        )
        self.config.owners[owner_id] = owner_model

        mark_id = f"mk_{self._next_id('next_mark'):03d}"
        mark_model = Mark(
            mark_id=mark_id,
            mark_type=mark_type,
            wordmark_text=mark.get("wordmark_text"),
            mark_image=mark.get("mark_image"),
            description=mark.get("description"),
            color_claim=ColorClaim(**mark["color_claim"]) if isinstance(mark.get("color_claim"), dict) else None,
            translation=mark.get("translation"),
            transliteration=mark.get("transliteration"),
        )
        self.config.marks[mark_id] = mark_model

        app_id = f"app_{self._next_id('next_application'):04d}"
        now = self.config.current_time
        app = Application(
            application_id=app_id,
            mark_id=mark_id,
            owner_id=owner_id,
            filing_basis=filing_basis,
            first_use_anywhere_date=first_use_anywhere_date,
            first_use_in_commerce_date=first_use_in_commerce_date,
            status="draft",
            verify_statement=True,
            verify_statement_date=now,
        )
        self.config.applications[app_id] = app
        self._advance_clock()
        self._sync_engine()
        return {
            "application_id": app_id,
            "status": "draft",
            "mark": {"mark_id": mark_id, "mark_type": mark_type, "wordmark_text": mark.get("wordmark_text")},
            "owner": {
                "owner_id": owner_id,
                "name": owner_model.name,
                "legal_entity_type": owner_model.legal_entity_type,
                "citizenship": owner_model.citizenship,
            },
            "filing_basis": filing_basis,
        }

    @tool
    def update_application(
        self,
        application_id: str,
        owner: Optional[dict] = None,
        mark: Optional[dict] = None,
        filing_basis: Optional[str] = None,
        first_use_anywhere_date: Optional[str] = None,
        first_use_in_commerce_date: Optional[str] = None,
    ) -> dict:
        """Correct owner, mark, or basis fields on a draft application.

        Args:
            application_id: Draft application to update.
            owner: Optional partial owner fields.
            mark: Optional partial mark fields.
            filing_basis: Optional section_1a or section_1b.
            first_use_anywhere_date: Optional first-use-anywhere date.
            first_use_in_commerce_date: Optional first-use-in-commerce date.

        Returns:
            Dictionary with application_id, status, and updated_fields.
        """
        if application_id not in self.config.applications:
            return {"error": "NotFoundError"}
        app = self.config.applications[application_id]
        if app.status != "draft":
            return {"error": "AlreadyFiledError"}
        if filing_basis is not None and filing_basis not in ("section_1a", "section_1b"):
            return {"error": "InvalidBasisError"}
        effective_basis = filing_basis if filing_basis is not None else app.filing_basis
        effective_fu = first_use_anywhere_date if first_use_anywhere_date is not None else app.first_use_anywhere_date
        effective_fc = first_use_in_commerce_date if first_use_in_commerce_date is not None else app.first_use_in_commerce_date
        if effective_basis == "section_1a":
            if not effective_fu or not effective_fc:
                return {"error": "FirstUseDatesRequiredError"}
            for gs in self._active_gs(app):
                if not self._specimens_for_class(app.application_id, gs.class_number):
                    return {"error": "SpecimenRequiredError"}
        updated = []
        if owner and isinstance(owner, dict):
            own = self.config.owners[app.owner_id]
            for key in ("name", "legal_entity_type", "citizenship", "state_of_organization", "email"):
                if key in owner:
                    setattr(own, key, owner[key])
                    updated.append(f"owner.{key}")
            if "domicile_address" in owner:
                own.domicile_address = dict(owner["domicile_address"]) if isinstance(owner["domicile_address"], dict) else None
                updated.append("owner.domicile_address")
            if "attorney" in owner:
                own.attorney = dict(owner["attorney"]) if isinstance(owner["attorney"], dict) else None
                updated.append("owner.attorney")
        if mark and isinstance(mark, dict):
            mk = self.config.marks[app.mark_id]
            for key in ("mark_type", "wordmark_text", "mark_image", "description", "translation", "transliteration"):
                if key in mark:
                    setattr(mk, key, mark[key])
                    updated.append(f"mark.{key}")
            if "color_claim" in mark:
                mk.color_claim = ColorClaim(**mark["color_claim"]) if isinstance(mark["color_claim"], dict) else None
                updated.append("mark.color_claim")
        if filing_basis is not None:
            app.filing_basis = filing_basis
            updated.append("filing_basis")
        if first_use_anywhere_date is not None:
            app.first_use_anywhere_date = first_use_anywhere_date
            updated.append("first_use_anywhere_date")
        if first_use_in_commerce_date is not None:
            app.first_use_in_commerce_date = first_use_in_commerce_date
            updated.append("first_use_in_commerce_date")
        self._advance_clock()
        self._sync_engine()
        return {"application_id": application_id, "status": app.status, "updated_fields": sorted(updated)}

    @tool
    def add_goods_services(
        self,
        application_id: str,
        class_number: int,
        identification: str,
        source: str = "id_manual",
        fill_in_values: Optional[dict] = None,
    ) -> dict:
        """Add one Nice class with its identification to an application.

        Fill-in values complete curly-bracket ID Manual entries; unfilled
        fill-ins are treated as ID misuse and incur the free-form fee.

        Args:
            application_id: Application to add the class to.
            class_number: Nice class 1-45.
            identification: Final identification text.
            source: id_manual or free_form.
            fill_in_values: Optional values used to complete curly-bracket fill-ins.

        Returns:
            Dictionary with the new goods/services entry details.
        """
        if application_id not in self.config.applications:
            return {"error": "NotFoundError"}
        app = self.config.applications[application_id]
        if app.status != "draft":
            return {"error": "AlreadyFiledError"}
        if not (1 <= int(class_number) <= 45):
            return {"error": "InvalidClassError"}
        if source not in ("id_manual", "free_form"):
            return {"error": "InvalidSourceError"}
        ident = (identification or "").strip()
        if not ident or len(ident) < 3:
            return {"error": "IndefiniteIdentificationError"}
        for gs in self._all_gs(app):
            if gs.class_number == int(class_number) and gs.status == "active":
                return {"error": "DuplicateClassError"}
        final_ident = ident
        if "{" in final_ident and isinstance(fill_in_values, dict) and fill_in_values:
            values = [str(v) for _, v in sorted(fill_in_values.items())]
            if values:
                def _repl(_match):
                    return values.pop(0) if values else ""

                final_ident = re.sub(r"\{[^}]*\}", _repl, final_ident)
        src = source
        if "{" in final_ident:
            src = "free_form"
        gs_id = f"gs_{self._next_id('next_gs'):03d}"
        gs = GoodsServicesEntry(
            gs_id=gs_id,
            application_id=application_id,
            class_number=int(class_number),
            identification=final_ident,
            source=src,
            character_count=len(final_ident),
            status="active",
        )
        self.config.goods_services[gs_id] = gs
        self._advance_clock()
        self._sync_engine()
        return {
            "application_id": application_id,
            "gs_id": gs_id,
            "class_number": gs.class_number,
            "identification": final_ident,
            "source": src,
            "character_count": len(final_ident),
            "status": "active",
        }

    @tool
    def remove_goods_services(self, application_id: str, gs_id: str) -> dict:
        """Delete a class entry from a draft application before filing.

        Args:
            application_id: Application containing the entry.
            gs_id: Goods/services entry to delete.

        Returns:
            Dictionary confirming the deletion.
        """
        if application_id not in self.config.applications:
            return {"error": "NotFoundError"}
        app = self.config.applications[application_id]
        if app.status != "draft":
            return {"error": "AlreadyFiledError"}
        if gs_id not in self.config.goods_services or self.config.goods_services[gs_id].application_id != application_id:
            return {"error": "NotFoundError"}
        del self.config.goods_services[gs_id]
        self._advance_clock()
        self._sync_engine()
        return {"application_id": application_id, "gs_id": gs_id, "deleted": True}

    @tool
    def set_filing_basis(
        self,
        application_id: str,
        filing_basis: str,
        first_use_anywhere_date: Optional[str] = None,
        first_use_in_commerce_date: Optional[str] = None,
    ) -> dict:
        """Set or update the filing basis and first-use dates on a draft.

        Section 1(a) requires both first-use dates and at least one specimen per
        active class; Section 1(b) requires neither.

        Args:
            application_id: Application to update.
            filing_basis: section_1a or section_1b.
            first_use_anywhere_date: Optional first-use-anywhere date.
            first_use_in_commerce_date: Optional first-use-in-commerce date.

        Returns:
            Dictionary with the updated filing basis and first-use dates.
        """
        if application_id not in self.config.applications:
            return {"error": "NotFoundError"}
        app = self.config.applications[application_id]
        if app.status != "draft":
            return {"error": "AlreadyFiledError"}
        if filing_basis not in ("section_1a", "section_1b"):
            return {"error": "InvalidBasisError"}
        if filing_basis == "section_1a":
            fu = first_use_anywhere_date if first_use_anywhere_date is not None else app.first_use_anywhere_date
            fc = first_use_in_commerce_date if first_use_in_commerce_date is not None else app.first_use_in_commerce_date
            if not fu or not fc:
                return {"error": "FirstUseDatesRequiredError"}
            for gs in self._active_gs(app):
                if not self._specimens_for_class(app.application_id, gs.class_number):
                    return {"error": "SpecimenRequiredError"}
            app.first_use_anywhere_date = fu
            app.first_use_in_commerce_date = fc
        else:
            app.first_use_anywhere_date = None
            app.first_use_in_commerce_date = None
        app.filing_basis = filing_basis
        self._advance_clock()
        self._sync_engine()
        return {
            "application_id": application_id,
            "filing_basis": app.filing_basis,
            "first_use_anywhere_date": app.first_use_anywhere_date,
            "first_use_in_commerce_date": app.first_use_in_commerce_date,
        }

    @tool
    def add_specimen(
        self,
        application_id: str,
        class_number: int,
        specimen_type: str,
        file_name: str,
        description: str,
    ) -> dict:
        """Upload proof of use for a class on a Section 1(a) draft.

        Args:
            application_id: Application to attach the specimen to.
            class_number: Active Nice class the specimen supports.
            specimen_type: webpage_screenshot, product_photo, label, packaging, or similar.
            file_name: Uploaded file name.
            description: How the specimen shows the mark on or in connection with the goods/services.

        Returns:
            Dictionary with the new specimen details.
        """
        if application_id not in self.config.applications:
            return {"error": "NotFoundError"}
        app = self.config.applications[application_id]
        if app.status != "draft":
            return {"error": "AlreadyFiledError"}
        if app.filing_basis == "section_1b":
            return {"error": "BasisNotUseError"}
        if not any(gs.class_number == int(class_number) and gs.status == "active" for gs in self._all_gs(app)):
            return {"error": "ClassNotFoundError"}
        sp_id = f"sp_{self._next_id('next_specimen'):03d}"
        sp = Specimen(
            specimen_id=sp_id,
            application_id=application_id,
            class_number=int(class_number),
            specimen_type=specimen_type,
            file_name=file_name,
            description=description,
            status="submitted",
        )
        self.config.specimens[sp_id] = sp
        self._advance_clock()
        self._sync_engine()
        return {
            "specimen_id": sp_id,
            "application_id": application_id,
            "class_number": int(class_number),
            "specimen_type": specimen_type,
            "file_name": file_name,
            "description": description,
            "status": "submitted",
        }

    @tool
    def validate_application(self, application_id: str) -> dict:
        """Pre-filing completeness check and estimated fee computation.

        Args:
            application_id: Draft application to validate.

        Returns:
            Dictionary with ready_to_file, missing_requirements, estimated_fees, and fee_notes.
        """
        if application_id not in self.config.applications:
            return {"error": "NotFoundError"}
        app = self.config.applications[application_id]
        owner = self.config.owners[app.owner_id]
        missing = self._missing_requirements(app, owner)
        lines, total = self._fee_lines(app, owner)
        return {
            "application_id": application_id,
            "ready_to_file": not missing,
            "missing_requirements": missing,
            "estimated_fees": {"lines": lines, "total": total},
            "fee_notes": "A $100 per-class additional fee is assessed when required base-application information is omitted.",
        }

    @tool
    def pay_and_file_application(self, application_id: str, payment_method: str) -> dict:
        """File the base application with payment and assign the serial number.

        Args:
            application_id: Draft application to file.
            payment_method: credit_card, debit_card, or deposit_account.

        Returns:
            Dictionary with serial number, confirmation number, filing date, status, and fees.
        """
        if application_id not in self.config.applications:
            return {"error": "NotFoundError"}
        app = self.config.applications[application_id]
        if app.status != "draft":
            return {"error": "AlreadyFiledError"}
        owner = self.config.owners[app.owner_id]
        missing = self._missing_requirements(app, owner)
        if missing:
            return {"error": "IncompleteApplicationError", "missing_requirements": missing}
        if payment_method not in ("credit_card", "debit_card", "deposit_account"):
            return {"error": "PaymentDeclinedError", "note": "A $50 processing fee applies to refused payment"}
        lines, total = self._fee_lines(app, owner)
        serial = str(self._next_id("next_serial"))
        conf = str(self._next_id("next_confirmation"))
        now = self.config.current_time
        app.serial_number = serial
        app.status = "filed"
        app.status_code = 630
        app.status_description = STATUS_TEXT[630]
        app.status_date = now
        app.filing_date = now
        app.law_office = "LAW OFFICE 113"

        counter = self._next_id("application_counter")
        paths = ["first_oa_then_approve", "first_final_then_approve", "clean_approval"]
        app.prosecution_path = paths[counter % 3]

        pay_id = f"pay_{self._next_id('next_payment'):03d}"
        fee_lines = [
            FeeLine(
                fee_type=l["fee_type"],
                per_class_amount=l.get("per_class_amount"),
                class_number=l.get("class_number"),
                quantity=l.get("quantity"),
                amount=float(l["amount"]),
            )
            for l in lines
        ]
        self.config.fee_payments[pay_id] = FeePayment(
            payment_id=pay_id,
            application_id=application_id,
            total_amount=total,
            lines=fee_lines,
            method=payment_method,
            paid_at=now,
            confirmation_number=conf,
        )
        self.config.scripts[application_id] = ProsecutionScript(
            application_id=application_id,
            path=app.prosecution_path,
            event_schedule=[],
            specimen_rulings=[],
        )
        self._append_event(app, 630, "NEW APPLICATION - RECORD INITIALIZED NOT ASSIGNED TO EXAMINER", now)
        self._advance_clock()
        self._sync_engine()
        return {
            "application_id": application_id,
            "serial_number": serial,
            "confirmation_number": conf,
            "filing_date": now,
            "status_code": 630,
            "status_description": STATUS_TEXT[630],
            "fees": {"total_amount": total, "method": payment_method, "lines": lines},
            "next_steps": "Check status in TSDR every 3-4 months; respond to any office action by its response due date.",
        }

    @tool
    def get_application_status(self, serial_number: str) -> dict:
        """Return the TSDR status-page fields for a serial number.

        Args:
            serial_number: 8-digit serial number of the application.

        Returns:
            Dictionary shaped like the TSDR Status page.
        """
        app = self._find_app_by_serial(serial_number)
        if app is None:
            return {"error": "NotFoundError"}
        derived = self._derive(app)
        owner = self.config.owners[app.owner_id]
        mark = self.config.marks[app.mark_id]
        active = sorted(self._active_gs(app), key=lambda g: g.class_number)
        address = self._format_address(owner.domicile_address or {})
        correspondent = f"{owner.name}, {address}" if owner.name and address else (owner.name or address)
        return {
            "serial_number": app.serial_number,
            "registration_number": app.registration_number,
            "word_mark": mark.wordmark_text or "",
            "status": derived["status_description"] or app.status_description,
            "status_code": derived["status_code"],
            "status_date": derived["status_date"],
            "filing_date": app.filing_date,
            "mark_drawing": "4 - STANDARD CHARACTER MARK" if mark.mark_type == "standard_character" else "2 - DESIGN MARK",
            "published_for_opposition_date": app.published_for_opposition_date,
            "attorney_of_record": (owner.attorney or {}).get("name") if owner.attorney else None,
            "law_office_assigned": app.law_office or "LAW OFFICE 113",
            "employee_name": app.examining_attorney,
            "correspondence_address": correspondent,
            "goods_and_services": [
                {
                    "class_number": gs.class_number,
                    "identification": gs.identification,
                    "first_use_anywhere_date": app.first_use_anywhere_date,
                    "first_use_in_commerce_date": app.first_use_in_commerce_date,
                }
                for gs in active
            ],
            "filing_basis": "Section 1(a) — Use in commerce" if app.filing_basis == "section_1a" else "Section 1(b) — Intent to use",
            "owner": {
                "name": owner.name,
                "address": address,
                "legal_entity_type": self._entity_label(owner.legal_entity_type),
                "citizenship": owner.citizenship,
            },
            "tm5_status": "LIVE" if derived["status_code"] not in (602, 606) else "DEAD",
        }

    @tool
    def list_prosecution_history(self, serial_number: str) -> dict:
        """Return the TSDR Prosecution History timeline for a serial number.

        Args:
            serial_number: 8-digit serial number.

        Returns:
            Dictionary with an ordered events list.
        """
        app = self._find_app_by_serial(serial_number)
        if app is None:
            return {"error": "NotFoundError"}
        derived = self._derive(app)
        events = sorted(derived["events"], key=lambda e: (e["date"], e["code"]))
        return {
            "serial_number": serial_number,
            "events": [{"date": e["date"], "code": e["code"], "description": e["description"]} for e in events],
        }

    @tool
    def list_case_documents(self, serial_number: str, document_type: Optional[str] = None) -> dict:
        """Enumerate the TSDR file-wrapper documents for a serial number.

        Args:
            serial_number: 8-digit serial number.
            document_type: Optional document type filter.

        Returns:
            Dictionary with a documents list.
        """
        app = self._find_app_by_serial(serial_number)
        if app is None:
            return {"error": "NotFoundError"}
        derived = self._derive(app)
        docs = sorted(derived["documents"], key=lambda d: (d["date"], d["document_id"]))
        if document_type:
            docs = [d for d in docs if d["type"] == document_type]
        return {"serial_number": serial_number, "documents": docs}

    @tool
    def get_document(self, serial_number: str, document_id: str) -> dict:
        """Download one file-wrapper document for a serial number.

        Args:
            serial_number: 8-digit serial number.
            document_id: TSDR document identifier.

        Returns:
            The verbatim seeded document text.
        """
        app = self._find_app_by_serial(serial_number)
        if app is None:
            return {"error": "NotFoundError"}
        derived = self._derive(app)
        for doc in derived["documents"]:
            if doc["document_id"] == document_id:
                return self._document_text(app, doc)
        if document_id.startswith("doc-oa-"):
            oa = self._find_oa_by_doc(app, document_id)
            if oa is not None and oa["mailed_date"] and oa["mailed_date"] > self.config.current_time:
                return {"error": "DocumentNotAvailableError"}
        return {"error": "NotFoundError"}

    @tool
    def respond_to_office_action(
        self,
        serial_number: str,
        document_id: str,
        response_text: str,
        amended_identification: Optional[str] = None,
        deleted_classes: Optional[list] = None,
        new_specimen: Optional[dict] = None,
    ) -> dict:
        """File a Response to Office Action.

        Args:
            serial_number: 8-digit serial number.
            document_id: Office action document to respond to.
            response_text: Applicant's response argument.
            amended_identification: Optional amended identification text.
            deleted_classes: Optional list of gs_id values to delete.
            new_specimen: Optional replacement specimen per class.

        Returns:
            Dictionary with the response status, date, and event code.
        """
        app = self._find_app_by_serial(serial_number)
        if app is None:
            return {"error": "NotFoundError"}
        oa = self._find_oa_by_doc(app, document_id)
        if oa is None:
            return {"error": "NotFoundError"}
        if oa["mailed_date"] and oa["mailed_date"] > self.config.current_time:
            return {"error": "NotAwaitingResponseError"}
        stored = self._stored_oa(app, document_id)
        status = stored.status if stored else oa["status"]
        if status not in ("awaiting_response", "extension_granted"):
            return {"error": "NotAwaitingResponseError"}
        if not response_text or not response_text.strip():
            return {"error": "EmptyResponseError"}
        now = self.config.current_time
        due = stored.response_due_date if stored else oa["response_due_date"]
        if now > due:
            self._abandon(app, "failure_to_respond", due)
            self._advance_clock()
            return {"error": "PastDeadlineError", "note": "Application abandoned with code 602"}

        if stored is None:
            stored = OfficeAction(**oa)
            self.config.office_actions[oa["office_action_id"]] = stored
        stored.status = "responded"
        stored.response_text = response_text.strip()
        stored.response_date = now

        if amended_identification is not None and amended_identification.strip():
            active = sorted(self._active_gs(app), key=lambda g: g.class_number)
            if active:
                gs = active[0]
                gs.identification = amended_identification.strip()
                gs.character_count = len(amended_identification.strip())
                if "{" in gs.identification:
                    gs.source = "free_form"
        if deleted_classes:
            for gid in deleted_classes:
                if gid in self.config.goods_services and self.config.goods_services[gid].application_id == app.application_id:
                    self.config.goods_services[gid].status = "deleted"
        if new_specimen and isinstance(new_specimen, dict):
            for s in self._specimens_from_dict(new_specimen, app.application_id):
                sp_id = f"sp_{self._next_id('next_specimen'):03d}"
                self.config.specimens[sp_id] = Specimen(
                    specimen_id=sp_id,
                    application_id=app.application_id,
                    class_number=s["class_number"],
                    specimen_type=s["specimen_type"],
                    file_name=s["file_name"],
                    description=s["description"],
                    status="submitted",
                )

        code = 663 if oa["action_type"] == "final" else 661
        desc = "RESPONSE AFTER FINAL REJECTION - ENTERED" if code == 663 else "RESPONSE AFTER NON-FINAL ACTION - ENTERED"
        self._append_event(app, code, desc, now)
        self._advance_clock()
        self._sync_engine()
        return {
            "serial_number": serial_number,
            "document_id": document_id,
            "status": "responded",
            "response_date": now,
            "event_code": code,
            "prosecution_history": [{"date": now, "code": code, "description": desc}],
        }

    @tool
    def request_response_extension(self, serial_number: str, document_id: str) -> dict:
        """Buy one additional 3 months to respond to an office action.

        Args:
            serial_number: 8-digit serial number.
            document_id: Office action document to extend.

        Returns:
            Dictionary with the extension status, new due date, and fee type.
        """
        app = self._find_app_by_serial(serial_number)
        if app is None:
            return {"error": "NotFoundError"}
        oa = self._find_oa_by_doc(app, document_id)
        if oa is None:
            return {"error": "NotFoundError"}
        if oa["mailed_date"] and oa["mailed_date"] > self.config.current_time:
            return {"error": "NotAwaitingResponseError"}
        stored = self._stored_oa(app, document_id)
        if stored is not None and stored.extension_granted:
            return {"error": "ExtensionAlreadyUsedError"}
        status = stored.status if stored else oa["status"]
        if status != "awaiting_response":
            return {"error": "NotAwaitingResponseError"}
        if stored is None:
            stored = OfficeAction(**oa)
            self.config.office_actions[oa["office_action_id"]] = stored
        stored.extension_granted = True
        stored.status = "extension_granted"
        stored.response_due_date = self._add_months(oa["mailed_date"], 6) or oa["response_due_date"]
        self._add_fee_line(app, {"fee_type": "response_extension_fee", "per_class_amount": None, "class_number": None, "quantity": 1, "amount": 0.0})
        self._advance_clock()
        self._sync_engine()
        return {
            "serial_number": serial_number,
            "document_id": document_id,
            "status": "extension_granted",
            "response_due_date": stored.response_due_date,
            "fee": {"fee_type": "response_extension_fee"},
        }

    @tool
    def file_amendment_to_allege_use(
        self,
        serial_number: str,
        specimen: dict,
        first_use_anywhere_date: str,
        first_use_in_commerce_date: str,
    ) -> dict:
        """Convert a Section 1(b) application to use-based before approval.

        Args:
            serial_number: 8-digit serial number.
            specimen: Per-class specimen details.
            first_use_anywhere_date: First-use-anywhere date.
            first_use_in_commerce_date: First-use-in-commerce date.

        Returns:
            Dictionary with the AAU event code and per-class fee.
        """
        app = self._find_app_by_serial(serial_number)
        if app is None:
            return {"error": "NotFoundError"}
        if app.filing_basis != "section_1b":
            return {"error": "BasisNotSection1bError"}
        if app.status_code is not None and app.status_code >= 680:
            return {"error": "TooLateForAAUError"}
        if not first_use_anywhere_date or not first_use_in_commerce_date:
            return {"error": "SpecimenRequiredError"}
        specs = self._specimens_from_dict(specimen, app.application_id)
        active = sorted(self._active_gs(app), key=lambda g: g.class_number)
        covered = {s["class_number"] for s in specs}
        for gs in active:
            if gs.class_number not in covered:
                return {"error": "SpecimenRequiredError"}
        for s in specs:
            sp_id = f"sp_{self._next_id('next_specimen'):03d}"
            self.config.specimens[sp_id] = Specimen(
                specimen_id=sp_id,
                application_id=app.application_id,
                class_number=s["class_number"],
                specimen_type=s["specimen_type"],
                file_name=s["file_name"],
                description=s["description"],
                status="submitted",
            )
        now = self.config.current_time
        app.filing_basis = "section_1a"
        app.first_use_anywhere_date = first_use_anywhere_date
        app.first_use_in_commerce_date = first_use_in_commerce_date
        app.aau_filed_date = now
        for gs in active:
            self._add_fee_line(
                app,
                {
                    "fee_type": "amendment_to_allege_use_fee",
                    "per_class_amount": 150.0,
                    "class_number": gs.class_number,
                    "quantity": 1,
                    "amount": 150.0,
                },
            )
        self._append_event(app, 744, "AMENDMENT TO ALLEGE USE - FILED", now)
        self._advance_clock()
        self._sync_engine()
        return {"serial_number": serial_number, "status": "filed", "event_code": 744, "fee_per_class": 150}

    @tool
    def file_statement_of_use(
        self,
        serial_number: str,
        specimen: dict,
        first_use_anywhere_date: str,
        first_use_in_commerce_date: str,
    ) -> dict:
        """Convert a Section 1(b) application to use-based after the Notice of Allowance.

        Args:
            serial_number: 8-digit serial number.
            specimen: Per-class specimen details.
            first_use_anywhere_date: First-use-anywhere date.
            first_use_in_commerce_date: First-use-in-commerce date.

        Returns:
            Dictionary with the SOU status code, description, and per-class fee.
        """
        app = self._find_app_by_serial(serial_number)
        if app is None:
            return {"error": "NotFoundError"}
        if app.status_code != 688:
            return {"error": "NoNoticeOfAllowanceError"}
        now = self.config.current_time
        sou_due = app.sou_due_date or self._add_months(app.notice_of_allowance_date or now, 6)
        if sou_due and now > sou_due:
            return {"error": "PastSouDeadlineError"}
        if not first_use_anywhere_date or not first_use_in_commerce_date:
            return {"error": "SpecimenRequiredError"}
        specs = self._specimens_from_dict(specimen, app.application_id)
        active = sorted(self._active_gs(app), key=lambda g: g.class_number)
        covered = {s["class_number"] for s in specs}
        for gs in active:
            if gs.class_number not in covered:
                return {"error": "SpecimenRequiredError"}
        for s in specs:
            sp_id = f"sp_{self._next_id('next_specimen'):03d}"
            self.config.specimens[sp_id] = Specimen(
                specimen_id=sp_id,
                application_id=app.application_id,
                class_number=s["class_number"],
                specimen_type=s["specimen_type"],
                file_name=s["file_name"],
                description=s["description"],
                status="submitted",
            )
        app.filing_basis = "section_1a"
        app.first_use_anywhere_date = first_use_anywhere_date
        app.first_use_in_commerce_date = first_use_in_commerce_date
        app.sou_filed_date = now
        for gs in active:
            self._add_fee_line(
                app,
                {
                    "fee_type": "statement_of_use_fee",
                    "per_class_amount": 150.0,
                    "class_number": gs.class_number,
                    "quantity": 1,
                    "amount": 150.0,
                },
            )
        self._append_event(app, 744, "STATEMENT OF USE - FILED", now)
        self._advance_clock()
        self._sync_engine()
        return {
            "serial_number": serial_number,
            "status_code": 744,
            "description": "STATEMENT OF USE - FILED",
            "fee_per_class": 150,
        }

    @tool
    def request_sou_extension(self, serial_number: str, extension_number: int) -> dict:
        """Extend time to file a statement of use after a Notice of Allowance.

        Args:
            serial_number: 8-digit serial number.
            extension_number: Which SOU extension is being requested, from 1 to 5.

        Returns:
            Dictionary with the extension number, new SOU due date, and fee.
        """
        app = self._find_app_by_serial(serial_number)
        if app is None:
            return {"error": "NotFoundError"}
        if app.status_code != 688:
            return {"error": "NoNoticeOfAllowanceError"}
        if extension_number < 1 or extension_number > 5 or app.sou_extension_count >= 5:
            return {"error": "ExtensionLimitError"}
        now = self.config.current_time
        current_due = app.sou_due_date or self._add_months(app.notice_of_allowance_date or now, 6)
        new_due = self._add_months(current_due, 6) or current_due
        app.sou_due_date = new_due
        app.sou_extension_count = max(app.sou_extension_count, int(extension_number))
        active = sorted(self._active_gs(app), key=lambda g: g.class_number)
        for gs in active:
            self._add_fee_line(
                app,
                {
                    "fee_type": "sou_extension_fee",
                    "per_class_amount": 125.0,
                    "class_number": gs.class_number,
                    "quantity": 1,
                    "amount": 125.0,
                },
            )
        code = 730 + (int(extension_number) - 1)
        desc = f"{ORDINALS.get(int(extension_number), str(extension_number))} EXTENSION - GRANTED"
        self._append_event(app, code, desc, now)
        self._advance_clock()
        self._sync_engine()
        return {
            "serial_number": serial_number,
            "extension_number": int(extension_number),
            "new_sou_due_date": new_due,
            "fee_per_class": 125,
        }

    @tool
    def get_docket(self, application_id: Optional[str] = None, serial_number: Optional[str] = None) -> dict:
        """Return the deterministic docket advisory: clearance, readiness, and deadlines.

        Args:
            application_id: Optional application_id; one of application_id or serial_number must be supplied.
            serial_number: Optional serial_number; one of application_id or serial_number must be supplied.

        Returns:
            Dictionary with the docket advisory.
        """
        app = None
        if application_id and application_id in self.config.applications:
            app = self.config.applications[application_id]
        elif serial_number:
            app = self._find_app_by_serial(serial_number)
        if app is None:
            return {"error": "NotFoundError"}
        derived = self._derive(app)
        verdict, conflicts = self._clearance_verdict(app)
        owner = self.config.owners[app.owner_id]
        missing = self._missing_requirements(app, owner)
        deadlines = []
        for oa in derived["oas"]:
            if oa["status"] in ("awaiting_response", "extension_granted"):
                deadlines.append(
                    {
                        "type": "office_action_response",
                        "document_id": oa["document_id"],
                        "due": oa["response_due_date"],
                        "extended_due": self._add_months(oa["mailed_date"], 6),
                    }
                )
        if app.filing_basis == "section_1b" or app.status_code == 688 or app.notice_of_allowance_date:
            deadlines.append({"type": "statement_of_use", "due": app.sou_due_date})
        else:
            deadlines.append({"type": "statement_of_use", "due": None})
        deadlines.sort(key=lambda d: (d.get("due") is None, d.get("due") or "", d["type"]))
        return {
            "docket": {
                "application_id": app.application_id,
                "serial_number": app.serial_number,
                "clearance": {"verdict": verdict, "conflicts": conflicts},
                "readiness": {"ready_to_file": not missing, "missing_requirements": missing},
                "deadlines": deadlines,
                "today": self.config.current_time,
            }
        }


TOOL_CLASS = USPTOTrademarkCenterDocket
