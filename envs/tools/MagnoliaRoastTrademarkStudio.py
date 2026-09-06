"""MagnoliaRoastTrademarkStudio.

A single-applicant USPTO trademark clearance, filing, prosecution, and
registration environment for the word mark MAGNOLIA ROAST.  It reproduces the
Trademark Search register, TSDR case-status and prosecution-history views, and
the Trademark Center / TEAS filing forms, with a simulated clock driving
USPTO-style 6-month, 30-day, and 36-month deadlines.

All state lives in ``self.config`` (a Pydantic v2 ``MainModel``); tools mutate
only that model so ``model_dump()`` captures the full state.
"""

import calendar
from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference constants
# ---------------------------------------------------------------------------

ALLOWED_ENTITY_TYPES = [
    "individual",
    "sole proprietorship",
    "corporation",
    "limited liability company",
    "partnership",
    "joint venture",
    "trust",
    "other",
]

ALLOWED_MARK_TYPES = ["TRADEMARK", "SERVICE MARK", "TRADEMARK AND SERVICE MARK"]
ALLOWED_BASES = ["1(a)", "1(b)"]
ALLOWED_SPECIMEN_KINDS = [
    "label", "tag", "packaging", "photograph",
    "webpage", "advertisement", "menu", "sign",
]
GOODS_SPECIMEN_KINDS = ["label", "tag", "packaging", "photograph"]
SERVICES_SPECIMEN_KINDS = ["webpage", "advertisement", "menu", "sign"]

BASE_APPLICATION_FEE = 350
CUSTOM_ID_FEE = 200
INSUFFICIENT_INFO_FEE = 100
SOU_FEE = 150
EXTENSION_FEE = 125
PETITION_FEE = 250

FEE_SCHEDULE = [
    ("Base application, per class", 350),
    ("Insufficient information, per class", 100),
    ("Free-form ID instead of ID Manual, per class", 200),
    ("Each additional 1,000 free-form characters beyond first 1,000, per class", 200),
    ("Amendment to allege use / Statement of Use, per class", 150),
    ("Extension of time to file Statement of Use, per class", 125),
    ("Petition to revive abandoned application", 250),
    ("Refused/charged-back payment processing", 50),
    ("Section 8 declaration, per class", 325),
    ("Combined Section 8 & 15, per class", 575),
    ("Combined Section 8 & 9 (renewal), per class", 650),
    ("Section 15 incontestability, per class", 250),
]

# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class Applicant(BaseModel):
    """The owner and correspondence party for an application."""

    id: str = Field(..., description="Internal applicant identifier, e.g. appl_mvega.")
    name: str = Field(..., description="Legal name, e.g. Marisol Vega.")
    legal_entity_type: str = Field(..., description="USPTO applicant entity type.")
    citizenship: str = Field(..., description="Citizenship or jurisdiction.")
    domicile_street: str = Field(..., description="Domicile street address.")
    domicile_city: str = Field(..., description="Domicile city.")
    domicile_state: str = Field(..., description="Domicile state or province.")
    domicile_zip: str = Field(..., description="Domicile postal code.")
    email: str = Field(..., description="Correspondence email.")
    phone: Optional[str] = Field(default=None, description="Optional contact phone.")


class Mark(BaseModel):
    """The literal and metadata of the mark being registered."""

    id: str = Field(..., description="Internal mark identifier, e.g. mk_magnolia_roast.")
    mark_text: str = Field(..., max_length=80, description="The mark literal, up to 80 characters.")
    mark_type: str = Field(..., description="TRADEMARK, SERVICE MARK, or TRADEMARK AND SERVICE MARK.")
    standard_character_mark: bool = Field(default=True, description="True for standard characters.")
    color_claim: Optional[str] = Field(default=None, description="Optional color claim statement.")
    translation: Optional[str] = Field(default=None, description="Non-English translation if claimed.")
    disclaimer: Optional[str] = Field(default=None, description="Disclaimed matter, e.g. ROAST.")


class GoodsServiceClass(BaseModel):
    """Per-class goods/services identification, basis, use dates, and fees."""

    id: str = Field(..., description="Internal class identifier, e.g. gsc_0001.")
    application_id: str = Field(..., description="Foreign key to TrademarkApplication.")
    class_number: int = Field(..., ge=1, le=45, description="Nice international class 1-45.")
    identification: str = Field(..., description="Goods/services identification text.")
    identification_source: str = Field(default="id_manual", description="id_manual or custom.")
    custom_fee_charged: int = Field(default=0, ge=0, description="$200 when identification_source is custom, else 0.")
    insufficient_info_fee: int = Field(default=0, ge=0, description="$100 for a one-word generic custom identification.")
    basis: str = Field(..., description="1(a) use in commerce or 1(b) intent to use.")
    first_use_anywhere_date: Optional[str] = Field(default=None, description="YYYY-MM-DD, required for 1(a).")
    first_use_in_commerce_date: Optional[str] = Field(default=None, description="YYYY-MM-DD, required for 1(a).")
    specimen_id: Optional[str] = Field(default=None, description="Foreign key to Specimen.")
    status: str = Field(default="pending", description="pending, accepted, or deleted.")


class Specimen(BaseModel):
    """The proof of use submitted for a 1(a) class or the Statement of Use."""

    id: str = Field(..., description="Internal specimen identifier, e.g. spec_0001.")
    application_id: str = Field(..., description="Foreign key to TrademarkApplication.")
    kind: str = Field(..., description="label, tag, packaging, photograph, webpage, advertisement, menu, or sign.")
    file_name: str = Field(..., description="Uploaded file name.")
    description: str = Field(..., description="What the specimen shows.")
    submitted_for: str = Field(..., description="basis_1a or statement_of_use.")
    accepted: Optional[bool] = Field(default=None, description="Examiner acceptance; nullable before examination.")
    accepted_at: Optional[str] = Field(default=None, description="YYYY-MM-DD acceptance date.")


class Refusal(BaseModel):
    """A statutory refusal within an office action."""

    section: str = Field(..., description="Statutory section, e.g. 15 U.S.C. §1052(d).")
    citation: str = Field(..., description="Cited registration or serial number.")
    grounds: str = Field(..., description="Grounds for the refusal.")


class Requirement(BaseModel):
    """An examiner requirement within an office action."""

    type: str = Field(..., description="Requirement type, e.g. identification.")
    detail: str = Field(..., description="Requirement detail.")


class OfficeAction(BaseModel):
    """Examining attorney correspondence that starts the response clock."""

    id: str = Field(..., description="Internal office action identifier, e.g. oa_0001.")
    application_id: str = Field(..., description="Foreign key to TrademarkApplication.")
    action_number: int = Field(..., ge=1, description="1, 2, ...; first action is nonfinal.")
    kind: str = Field(..., description="nonfinal or final.")
    issue_date: str = Field(..., description="YYYY-MM-DD issue date.")
    response_deadline: str = Field(..., description="Issue date plus six months.")
    refusals: List[Refusal] = Field(default_factory=list, description="List of refusals.")
    requirements: List[Requirement] = Field(default_factory=list, description="Optional examiner requirements.")
    status: str = Field(default="pending", description="pending, responded, maintained_final, or deadline_passed.")
    response_text: Optional[str] = Field(default=None, description="Applicant's response arguments.")
    responded_at: Optional[str] = Field(default=None, description="YYYY-MM-DD when the response was filed.")


class ProsecutionEvent(BaseModel):
    """Append-only docket entry recording a status transition or milestone."""

    id: str = Field(..., description="Internal event identifier, e.g. evt_0001.")
    application_id: str = Field(..., description="Foreign key to TrademarkApplication.")
    event_date: str = Field(..., description="YYYY-MM-DD event date.")
    status_code: int = Field(..., description="TRAM status code at the time of the event.")
    status_text: str = Field(..., description="Official status text at the time of the event.")
    description: str = Field(..., description="Human-readable description of the event.")


class RegisterEvent(BaseModel):
    """A prosecution-history event on a seeded register record."""

    id: str = Field(..., description="Event identifier.")
    event_date: str = Field(..., description="YYYY-MM-DD event date.")
    status_code: int = Field(..., description="TRAM status code.")
    status_text: str = Field(..., description="Status text.")
    description: str = Field(..., description="Description.")


class RegisterDocument(BaseModel):
    """Document metadata for a seeded register record."""

    document_id: str = Field(..., description="Document identifier.")
    document_type_code: str = Field(..., description="e.g. SPE, OA, NOA, REG.")
    document_type_description: str = Field(..., description="Document type description.")
    category_description: str = Field(..., description="Category description.")
    mail_room_date: str = Field(..., description="YYYY-MM-DD mail room date.")
    total_pages: int = Field(..., ge=1, description="Number of pages.")
    url: str = Field(..., description="TSDR document URL.")


class RegisterMark(BaseModel):
    """A read-only record in the simulated federal register."""

    serial_number: str = Field(..., description="8-digit USPTO serial number.")
    registration_number: Optional[str] = Field(default=None, description="7-digit registration number, or null.")
    wordmark: str = Field(..., description="Mark literal.")
    mark_type: List[str] = Field(default_factory=list, description="TRADEMARK and/or SERVICE MARK.")
    live_dead: str = Field(..., description="LIVE or DEAD.")
    tm5_status: str = Field(..., description="TM5 Common Status Descriptor.")
    status_code: int = Field(..., description="TRAM status code.")
    status_text: str = Field(..., description="Status line text.")
    filing_date: str = Field(..., description="YYYY-MM-DD filing date.")
    registration_date: Optional[str] = Field(default=None, description="YYYY-MM-DD registration date.")
    owner_name: str = Field(..., description="Owner name.")
    owner_entity_type: Optional[str] = Field(default=None, description="Optional owner entity type.")
    classes: List[int] = Field(default_factory=list, description="International class numbers.")
    class_identifications: Dict[int, str] = Field(default_factory=dict, description="Per-class identifications.")
    goods_and_services: List[str] = Field(default_factory=list, description="Per-class identification strings.")
    status_date: Optional[str] = Field(default=None, description="YYYY-MM-DD status date.")
    attorney: Optional[str] = Field(default=None, description="Attorney of record.")
    correspondent_email: Optional[str] = Field(default=None, description="Correspondence email.")
    filing_bases: List[str] = Field(default_factory=list, description="Filing bases.")
    standard_character_mark: bool = Field(default=True, description="True for standard characters.")
    events: List[RegisterEvent] = Field(default_factory=list, description="Prosecution history events.")
    documents: List[RegisterDocument] = Field(default_factory=list, description="Document metadata.")


class IDManualEntry(BaseModel):
    """A reference row from the USPTO Trademark ID Manual."""

    id: str = Field(..., description="Internal entry identifier, e.g. idm_coffee.")
    class_number: int = Field(..., ge=1, le=45, description="Nice international class 1-45.")
    identification: str = Field(..., description="Pre-approved identification text.")
    source: str = Field(default="Trademark ID Manual", description="Provenance.")


class TrademarkApplication(BaseModel):
    """The central case record whose status line, phases, deadlines, and events reproduce prosecution."""

    id: str = Field(..., description="Internal case identifier, e.g. app_0001.")
    serial_number: Optional[str] = Field(default=None, description="8-digit USPTO serial number, null while draft.")
    applicant_id: str = Field(..., description="Foreign key to Applicant.")
    mark_id: str = Field(..., description="Foreign key to Mark.")
    filing_basis: List[str] = Field(default_factory=list, description="Filing bases used, subset of 1(a) and 1(b).")
    phase: str = Field(default="draft", description="Environment-internal progress marker.")
    status_code: Optional[int] = Field(default=None, description="Official USPTO status code, e.g. 630, 641, 700.")
    status_text: str = Field(default="Draft", description="Official status line text mirroring status_code.")
    tm5_status: Optional[str] = Field(default=None, description="TM5 Common Status Descriptor.")
    live_dead: Optional[str] = Field(default=None, description="LIVE or DEAD indicator.")
    filing_date: Optional[str] = Field(default=None, description="YYYY-MM-DD filing date, set on submission.")
    status_date: str = Field(..., description="YYYY-MM-DD date of the current status.")
    publication_date: Optional[str] = Field(default=None, description="YYYY-MM-DD Official Gazette publication date.")
    notice_of_allowance_date: Optional[str] = Field(default=None, description="YYYY-MM-DD Notice of Allowance date.")
    registration_number: Optional[str] = Field(default=None, description="7-digit registration number assigned at registration.")
    registration_date: Optional[str] = Field(default=None, description="YYYY-MM-DD registration issue date.")
    attorney_name: str = Field(default="Pro se", description="Attorney of record.")
    classes: List[GoodsServiceClass] = Field(default_factory=list, description="GoodsServiceClass records for the application.")
    total_fees_paid: int = Field(default=0, ge=0, description="Cumulative fees charged to the application.")
    events: List[ProsecutionEvent] = Field(default_factory=list, description="Append-only ProsecutionEvent history.")
    created_at: str = Field(..., description="ISO timestamp of draft creation.")
    office_action_ids: List[str] = Field(default_factory=list, description="Office action ids issued on this application.")
    abandoned_reason: Optional[str] = Field(default=None, description="Cause of abandonment, if dead.")
    extension_count: int = Field(default=0, ge=0, description="Number of SOU extensions granted.")
    sou_deadline: Optional[str] = Field(default=None, description="YYYY-MM-DD Statement of Use deadline.")
    approval_date: Optional[str] = Field(default=None, description="YYYY-MM-DD scheduled approval for publication.")
    opposition_end_date: Optional[str] = Field(default=None, description="YYYY-MM-DD end of the opposition window.")
    registration_pending_date: Optional[str] = Field(default=None, description="YYYY-MM-DD scheduled registration date.")


# ---------------------------------------------------------------------------
# Seed data builders
# ---------------------------------------------------------------------------


def _default_register_events(filing_date: str, status_code: int, status_text: str, status_date: str) -> List[RegisterEvent]:
    """Deterministic two-event docket for a seeded register mark."""
    return [
        RegisterEvent(
            id="evt_0001",
            event_date=filing_date,
            status_code=630,
            status_text="New Application-Record initialized",
            description="New application record initialized.",
        ),
        RegisterEvent(
            id="evt_0002",
            event_date=status_date,
            status_code=status_code,
            status_text=status_text,
            description=f"{status_text}.",
        ),
    ]


def _default_register_docs(serial: str, filing_date: str, registration_date: Optional[str] = None) -> List[RegisterDocument]:
    """Deterministic document metadata for a seeded register mark."""
    docs: List[RegisterDocument] = []
    if registration_date is not None:
        docs.append(
            RegisterDocument(
                document_id="doc_001",
                document_type_code="REG",
                document_type_description="Registration certificate",
                category_description="Registration",
                mail_room_date=registration_date,
                total_pages=2,
                url=f"https://tsdrapi.uspto.gov/ts/cd/casedocs/sn{serial}/doc_001",
            )
        )
    oa_date = (date.fromisoformat(filing_date) + timedelta(days=60)).isoformat()
    docs.append(
        RegisterDocument(
            document_id="doc_002",
            document_type_code="OA",
            document_type_description="Office action",
            category_description="Office action",
            mail_room_date=oa_date,
            total_pages=3,
            url=f"https://tsdrapi.uspto.gov/ts/cd/casedocs/sn{serial}/doc_002",
        )
    )
    return docs


def _build_register_mark(**kw) -> RegisterMark:
    """Build a RegisterMark, deriving goods_and_services from class identifications."""
    classes = kw["classes"]
    idents = kw["class_identifications"]
    status_code = kw["status_code"]
    live_dead = kw["live_dead"]
    goods: List[str] = []
    for cn in sorted(classes):
        if status_code == 700:
            prefix = "REGISTERED"
        elif live_dead == "DEAD":
            prefix = "ABANDONED"
        else:
            prefix = "LIVE"
        goods.append(f"({prefix}) IC {cn:03d}: {idents.get(cn, '')}.")
    kw["goods_and_services"] = goods
    return RegisterMark(**kw)


def _build_register_marks() -> Dict[str, RegisterMark]:
    """Seed the simulated federal register, keyed by serial number."""
    marks: Dict[str, RegisterMark] = {}

    def add(mark: RegisterMark) -> None:
        marks[mark.serial_number] = mark

    add(_build_register_mark(
        serial_number="86221012", registration_number="4623456",
        wordmark="MAGNOLIA ROAST", mark_type=["SERVICE MARK"],
        live_dead="LIVE", tm5_status="REGISTRATION/Issued and Active",
        status_code=700, status_text="Registered",
        filing_date="2013-02-05", registration_date="2013-07-09",
        owner_name="Crescent City Roasters LLC", owner_entity_type="LIMITED LIABILITY COMPANY",
        classes=[43], class_identifications={43: "Café services"},
        status_date="2013-07-09", attorney="Perkins, G. (Reg. No. 52,341)",
        correspondent_email="gperkins@examplelaw.com", filing_bases=["1(a)"],
        events=_default_register_events("2013-02-05", 700, "Registered", "2013-07-09"),
        documents=_default_register_docs("86221012", "2013-02-05", "2013-07-09"),
    ))
    add(_build_register_mark(
        serial_number="86234567", registration_number="4001123",
        wordmark="MAGNOLIA BAKERY", mark_type=["TRADEMARK"],
        live_dead="LIVE", tm5_status="REGISTRATION/Issued and Active",
        status_code=700, status_text="Registered",
        filing_date="2012-09-10", registration_date="2013-01-15",
        owner_name="Magnolia Brands, Inc.", owner_entity_type="CORPORATION",
        classes=[30], class_identifications={30: "Bakery goods"},
        status_date="2013-01-15", attorney="Reed, S. (Reg. No. 45,120)",
        correspondent_email="sreed@examplelaw.com", filing_bases=["1(a)"],
        events=_default_register_events("2012-09-10", 700, "Registered", "2013-01-15"),
        documents=_default_register_docs("86234567", "2012-09-10", "2013-01-15"),
    ))
    add(_build_register_mark(
        serial_number="85701234", registration_number=None,
        wordmark="MAGNOLIA ROASTING CO.", mark_type=["TRADEMARK"],
        live_dead="DEAD", tm5_status="APPLICATION/Withdrawn/Abandoned",
        status_code=602, status_text="Abandoned-Failure to Respond",
        filing_date="2012-08-14", registration_date=None,
        owner_name="Gulf Coast Coffee Company", owner_entity_type="CORPORATION",
        classes=[30], class_identifications={30: "Coffee"},
        status_date="2014-02-14", attorney=None,
        correspondent_email=None, filing_bases=["1(b)"],
        events=_default_register_events("2012-08-14", 602, "Abandoned-Failure to Respond", "2014-02-14"),
        documents=_default_register_docs("85701234", "2012-08-14", None),
    ))
    add(_build_register_mark(
        serial_number="78462704", registration_number="2410976",
        wordmark="STARBUCKS", mark_type=["TRADEMARK", "SERVICE MARK"],
        live_dead="LIVE", tm5_status="REGISTRATION/Issued and Active",
        status_code=700, status_text="Registered",
        filing_date="1985-03-29", registration_date="1987-01-20",
        owner_name="Starbucks Corporation", owner_entity_type="CORPORATION",
        classes=[30, 43], class_identifications={30: "Coffee", 43: "Café services"},
        status_date="1987-01-20", attorney="Chen, M. (Reg. No. 31,890)",
        correspondent_email="mchen@examplelaw.com", filing_bases=["1(a)"],
        events=_default_register_events("1985-03-29", 700, "Registered", "1987-01-20"),
        documents=_default_register_docs("78462704", "1985-03-29", "1987-01-20"),
    ))
    add(_build_register_mark(
        serial_number="78123456", registration_number="2789123",
        wordmark="PEET'S COFFEE", mark_type=["TRADEMARK", "SERVICE MARK"],
        live_dead="LIVE", tm5_status="REGISTRATION/Issued and Active",
        status_code=700, status_text="Registered",
        filing_date="2001-05-15", registration_date="2003-02-04",
        owner_name="Peet's Coffee & Tea, Inc.", owner_entity_type="CORPORATION",
        classes=[30, 43], class_identifications={30: "Coffee", 43: "Café services"},
        status_date="2003-02-04", attorney="Nguyen, T. (Reg. No. 44,210)",
        correspondent_email="tnguyen@examplelaw.com", filing_bases=["1(a)"],
        events=_default_register_events("2001-05-15", 700, "Registered", "2003-02-04"),
        documents=_default_register_docs("78123456", "2001-05-15", "2003-02-04"),
    ))
    add(_build_register_mark(
        serial_number="85345678", registration_number="4335678",
        wordmark="BLUE BOTTLE COFFEE", mark_type=["TRADEMARK", "SERVICE MARK"],
        live_dead="LIVE", tm5_status="REGISTRATION/Issued and Active",
        status_code=700, status_text="Registered",
        filing_date="2010-04-20", registration_date="2012-03-06",
        owner_name="Blue Bottle Coffee, Inc.", owner_entity_type="CORPORATION",
        classes=[30, 43], class_identifications={30: "Coffee", 43: "Café services"},
        status_date="2012-03-06", attorney="Okafor, N. (Reg. No. 47,655)",
        correspondent_email="nokafor@examplelaw.com", filing_bases=["1(a)"],
        events=_default_register_events("2010-04-20", 700, "Registered", "2012-03-06"),
        documents=_default_register_docs("85345678", "2010-04-20", "2012-03-06"),
    ))
    add(_build_register_mark(
        serial_number="86543210", registration_number="4456789",
        wordmark="LA COLOMBE COFFEE", mark_type=["TRADEMARK", "SERVICE MARK"],
        live_dead="LIVE", tm5_status="REGISTRATION/Issued and Active",
        status_code=700, status_text="Registered",
        filing_date="2011-11-08", registration_date="2013-06-11",
        owner_name="La Colombe Torrefaction, Inc.", owner_entity_type="CORPORATION",
        classes=[30, 43], class_identifications={30: "Coffee", 43: "Café services"},
        status_date="2013-06-11", attorney="Garcia, L. (Reg. No. 49,002)",
        correspondent_email="lgarcia@examplelaw.com", filing_bases=["1(a)"],
        events=_default_register_events("2011-11-08", 700, "Registered", "2013-06-11"),
        documents=_default_register_docs("86543210", "2011-11-08", "2013-06-11"),
    ))
    add(_build_register_mark(
        serial_number="77890123", registration_number="3890123",
        wordmark="INTELLIGENTSIA COFFEE", mark_type=["TRADEMARK"],
        live_dead="LIVE", tm5_status="REGISTRATION/Issued and Active",
        status_code=700, status_text="Registered",
        filing_date="2002-07-12", registration_date="2005-01-18",
        owner_name="Intelligentsia Coffee, Inc.", owner_entity_type="CORPORATION",
        classes=[30], class_identifications={30: "Coffee"},
        status_date="2005-01-18", attorney="Smith, A. (Reg. No. 38,445)",
        correspondent_email="asmith@examplelaw.com", filing_bases=["1(a)"],
        events=_default_register_events("2002-07-12", 700, "Registered", "2005-01-18"),
        documents=_default_register_docs("77890123", "2002-07-12", "2005-01-18"),
    ))
    add(_build_register_mark(
        serial_number="87654321", registration_number="4567890",
        wordmark="PHILZ COFFEE", mark_type=["TRADEMARK", "SERVICE MARK"],
        live_dead="LIVE", tm5_status="REGISTRATION/Issued and Active",
        status_code=700, status_text="Registered",
        filing_date="2013-05-22", registration_date="2015-02-10",
        owner_name="Philz Coffee, Inc.", owner_entity_type="CORPORATION",
        classes=[30, 43], class_identifications={30: "Coffee", 43: "Café services"},
        status_date="2015-02-10", attorney="Brown, J. (Reg. No. 51,208)",
        correspondent_email="jbrown@examplelaw.com", filing_bases=["1(a)"],
        events=_default_register_events("2013-05-22", 700, "Registered", "2015-02-10"),
        documents=_default_register_docs("87654321", "2013-05-22", "2015-02-10"),
    ))
    add(_build_register_mark(
        serial_number="88901234", registration_number=None,
        wordmark="KLATCH COFFEE", mark_type=["SERVICE MARK"],
        live_dead="LIVE", tm5_status="APPLICATION/Under Examination",
        status_code=638, status_text="New Application-Assigned to an examiner",
        filing_date="2014-01-15", registration_date=None,
        owner_name="Klatch Coffee LLC", owner_entity_type="LIMITED LIABILITY COMPANY",
        classes=[43], class_identifications={43: "Café services"},
        status_date="2014-02-01", attorney="Patel, R. (Reg. No. 53,117)",
        correspondent_email="rpatel@examplelaw.com", filing_bases=["1(b)"],
        events=_default_register_events("2014-01-15", 638, "New Application-Assigned to an examiner", "2014-02-01"),
        documents=[],
    ))
    add(_build_register_mark(
        serial_number="85432109", registration_number=None,
        wordmark="CAFÉ MAGNOLIA", mark_type=["SERVICE MARK"],
        live_dead="DEAD", tm5_status="APPLICATION/Withdrawn/Abandoned",
        status_code=601, status_text="Abandoned-Express",
        filing_date="2010-06-30", registration_date=None,
        owner_name="Café Magnolia LLC", owner_entity_type="LIMITED LIABILITY COMPANY",
        classes=[43], class_identifications={43: "Café services"},
        status_date="2011-01-05", attorney=None,
        correspondent_email=None, filing_bases=["1(b)"],
        events=_default_register_events("2010-06-30", 601, "Abandoned-Express", "2011-01-05"),
        documents=_default_register_docs("85432109", "2010-06-30", None),
    ))
    add(_build_register_mark(
        serial_number="78462705", registration_number="1079371",
        wordmark="APPLE", mark_type=["TRADEMARK"],
        live_dead="LIVE", tm5_status="REGISTRATION/Issued and Active",
        status_code=700, status_text="Registered",
        filing_date="1976-04-01", registration_date="1978-01-17",
        owner_name="Apple Inc.", owner_entity_type="CORPORATION",
        classes=[9], class_identifications={9: "Computers"},
        status_date="1978-01-17", attorney="Lee, K. (Reg. No. 12,045)",
        correspondent_email="klee@examplelaw.com", filing_bases=["1(a)"],
        events=_default_register_events("1976-04-01", 700, "Registered", "1978-01-17"),
        documents=_default_register_docs("78462705", "1976-04-01", "1978-01-17"),
    ))
    add(_build_register_mark(
        serial_number="72016902", registration_number="977938",
        wordmark="NIKE", mark_type=["TRADEMARK"],
        live_dead="LIVE", tm5_status="REGISTRATION/Issued and Active",
        status_code=700, status_text="Registered",
        filing_date="1971-06-28", registration_date="1974-01-15",
        owner_name="NIKE, Inc.", owner_entity_type="CORPORATION",
        classes=[25], class_identifications={25: "Footwear"},
        status_date="1974-01-15", attorney="Davis, M. (Reg. No. 11,230)",
        correspondent_email="mdavis@examplelaw.com", filing_bases=["1(a)"],
        events=_default_register_events("1971-06-28", 700, "Registered", "1974-01-15"),
        documents=_default_register_docs("72016902", "1971-06-28", "1974-01-15"),
    ))
    add(_build_register_mark(
        serial_number="97054561", registration_number=None,
        wordmark="OPENAI", mark_type=["TRADEMARK", "SERVICE MARK"],
        live_dead="LIVE", tm5_status="APPLICATION/Under Examination",
        status_code=680, status_text="Approved for publication",
        filing_date="2021-11-15", registration_date=None,
        owner_name="OpenAI, Inc.", owner_entity_type="CORPORATION",
        classes=[9, 42], class_identifications={9: "Computer software", 42: "Software as a service"},
        status_date="2023-01-10", attorney="Johnson, E. (Reg. No. 61,440)",
        correspondent_email="ejohnson@examplelaw.com", filing_bases=["1(a)"],
        events=_default_register_events("2021-11-15", 680, "Approved for publication", "2023-01-10"),
        documents=_default_register_docs("97054561", "2021-11-15", None),
    ))
    add(_build_register_mark(
        serial_number="97412340", registration_number=None,
        wordmark="BURBANK BLEND", mark_type=["TRADEMARK"],
        live_dead="LIVE", tm5_status="APPLICATION/Published for Opposition",
        status_code=686, status_text="Published for Opposition",
        filing_date="2026-03-02", registration_date=None,
        owner_name="Burbank Roastery Co.", owner_entity_type="CORPORATION",
        classes=[30], class_identifications={30: "Coffee"},
        status_date="2026-06-15", attorney="Taylor, S. (Reg. No. 55,902)",
        correspondent_email="staylor@examplelaw.com", filing_bases=["1(b)"],
        events=_default_register_events("2026-03-02", 686, "Published for Opposition", "2026-06-15"),
        documents=_default_register_docs("97412340", "2026-03-02", None),
    ))
    return marks


def _build_id_manual() -> Dict[str, IDManualEntry]:
    """Seed the Trademark ID Manual reference entries."""
    rows = [
        ("idm_coffee", 30, "Coffee"),
        ("idm_coffee_beans", 30, "Coffee beans"),
        ("idm_roasted_beans", 30, "Roasted coffee beans"),
        ("idm_ground_coffee", 30, "Ground coffee"),
        ("idm_brew_in", 30, "Coffee-based beverages"),
        ("idm_tea", 30, "Tea"),
        ("idm_hot_chocolate", 30, "Hot chocolate"),
        ("idm_bakery_goods", 30, "Bakery goods"),
        ("idm_pastries", 30, "Pastries"),
        ("idm_cafe_services", 43, "Café services"),
        ("idm_coffee_shop", 43, "Coffee shop services"),
        ("idm_restaurant", 43, "Restaurant services"),
        ("idm_retail_coffee", 35, "Retail store services featuring coffee, coffee beans, and coffee brewing equipment"),
        ("idm_online_retail_coffee", 35, "On-line retail store services featuring coffee, coffee beans, and coffee brewing equipment"),
        ("idm_t_shirts", 25, "T-shirts"),
        ("idm_apparel", 25, "Clothing, namely, tops as clothing"),
        ("idm_mugs", 21, "Mugs"),
        ("idm_tumblers", 21, "Insulated beverage tumblers"),
    ]
    return {eid: IDManualEntry(id=eid, class_number=cn, identification=ident) for eid, cn, ident in rows}


class MainModel(BaseModel):
    """Top-level scenario model holding the full trademark studio state."""

    today: str = Field(default="2026-07-20", description="Simulated current date (YYYY-MM-DD).")
    applicants: Dict[str, Applicant] = Field(default_factory=dict, description="Applicants by id.")
    marks: Dict[str, Mark] = Field(default_factory=dict, description="Marks by id.")
    applications: Dict[str, TrademarkApplication] = Field(default_factory=dict, description="Applications by id.")
    specimens: Dict[str, Specimen] = Field(default_factory=dict, description="Specimens by id.")
    office_actions: Dict[str, OfficeAction] = Field(default_factory=dict, description="Office actions by id.")
    register_marks: Dict[str, RegisterMark] = Field(default_factory=_build_register_marks, description="Seeded federal register keyed by serial number.")
    id_manual: Dict[str, IDManualEntry] = Field(default_factory=_build_id_manual, description="Trademark ID Manual reference data.")
    next_applicant_seq: int = Field(default=1, ge=0, description="Counter for applicant ids.")
    next_mark_seq: int = Field(default=1, ge=0, description="Counter for mark ids.")
    next_application_seq: int = Field(default=1, ge=0, description="Counter for application ids.")
    next_class_seq: int = Field(default=1, ge=0, description="Counter for class ids.")
    next_specimen_seq: int = Field(default=1, ge=0, description="Counter for specimen ids.")
    next_office_action_seq: int = Field(default=1, ge=0, description="Counter for office action ids.")
    next_event_seq: int = Field(default=1, ge=0, description="Counter for event ids.")
    next_serial: int = Field(default=97412345, ge=0, description="Next 8-digit serial number to assign.")
    next_registration: int = Field(default=6500123, ge=0, description="Next 7-digit registration number to assign.")
    next_confirmation: int = Field(default=7712345, ge=0, description="Next confirmation-number sequence.")


DATABASE_SCHEMA = [
    Applicant,
    Mark,
    GoodsServiceClass,
    Specimen,
    Refusal,
    Requirement,
    OfficeAction,
    ProsecutionEvent,
    TrademarkApplication,
    RegisterEvent,
    RegisterDocument,
    RegisterMark,
    IDManualEntry,
    MainModel,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class MagnoliaRoastTrademarkStudio:
    """USPTO trademark clearance, filing, prosecution, and registration studio."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MainModel(**config)

    # -- helpers -------------------------------------------------------------

    @staticmethod
    def _error(code: str, message: str, details: str) -> dict:
        return {"error": {"code": code, "message": message, "details": details}}

    @staticmethod
    def _add_days(date_str: str, days: int) -> str:
        return (date.fromisoformat(date_str) + timedelta(days=days)).isoformat()

    @staticmethod
    def _add_months(date_str: str, months: int) -> str:
        d = date.fromisoformat(date_str)
        month_index = d.month - 1 + months
        year = d.year + month_index // 12
        month = month_index % 12 + 1
        day = min(d.day, calendar.monthrange(year, month)[1])
        return date(year, month, day).isoformat()

    @staticmethod
    def _valid_date(value: Optional[str]) -> bool:
        if not value:
            return False
        try:
            date.fromisoformat(value)
            return True
        except ValueError:
            return False

    @staticmethod
    def _pseudo(text: str) -> str:
        return "".join(ch for ch in text if ch.isalnum())

    @staticmethod
    def _is_goods_class(class_number: int) -> bool:
        return class_number <= 34

    def _app_or_error(self, application_id: str):
        app = self.config.applications.get(application_id)
        if app is None:
            return None, self._error("NotFoundError", "application not found", "no application with this id")
        return app, None

    def _add_event(self, app, status_code: int, status_text: str, description: str, event_date: Optional[str] = None) -> None:
        evt_id = f"evt_{self.config.next_event_seq:04d}"
        self.config.next_event_seq += 1
        evt = ProsecutionEvent(
            id=evt_id,
            application_id=app.id,
            event_date=event_date if event_date is not None else self.config.today,
            status_code=status_code,
            status_text=status_text,
            description=description,
        )
        app.events.append(evt)

    def _set_status(self, app, status_code: int, status_text: str, tm5_status: str, phase: str, status_date: Optional[str] = None) -> None:
        app.status_code = status_code
        app.status_text = status_text
        app.tm5_status = tm5_status
        app.phase = phase
        app.status_date = status_date if status_date is not None else self.config.today

    def _set_dead(self, app, status_code: int, status_text: str, tm5_status: str, reason: str, description: str) -> None:
        self._set_status(app, status_code, status_text, tm5_status, "dead")
        app.live_dead = "DEAD"
        app.abandoned_reason = reason
        self._add_event(app, status_code, status_text, description)

    def _sync_filing_basis(self, app) -> None:
        bases = sorted({c.basis for c in app.classes if c.status != "deleted"})
        if bases:
            app.filing_basis = bases

    def _pending_office_action(self, app):
        for oa_id in sorted(app.office_action_ids):
            oa = self.config.office_actions.get(oa_id)
            if oa is not None and oa.status in ("pending", "maintained_final"):
                return oa
        return None

    def _fee_total(self, app) -> int:
        total = 0
        for c in app.classes:
            if c.status == "deleted":
                continue
            total += BASE_APPLICATION_FEE + c.custom_fee_charged + c.insufficient_info_fee
        return total

    def _fee_lines(self, app) -> List[dict]:
        lines = []
        for c in sorted([c for c in app.classes if c.status != "deleted"], key=lambda c: c.class_number):
            subtotal = BASE_APPLICATION_FEE + c.custom_fee_charged + c.insufficient_info_fee
            lines.append({
                "class_number": c.class_number,
                "base_fee": BASE_APPLICATION_FEE,
                "custom_fee": c.custom_fee_charged,
                "insufficient_info_fee": c.insufficient_info_fee,
                "subtotal": subtotal,
            })
        return lines

    def _apply_transitions(self, app) -> None:
        """Advance the case through any deadlines / scheduled steps that have passed."""
        while True:
            if app.phase == "office_action_pending":
                oa = self._pending_office_action(app)
                if oa is not None and oa.response_deadline and self.config.today >= oa.response_deadline:
                    oa.status = "deadline_passed"
                    self._set_dead(
                        app, 602, "Abandoned-Failure to Respond",
                        "APPLICATION/Withdrawn/Abandoned", "failure_to_respond",
                        "Abandoned for failure to respond to an office action.",
                    )
                    break
            if app.phase == "notice_of_allowance" and app.sou_deadline and self.config.today > app.sou_deadline:
                self._set_dead(
                    app, 606, "Abandoned-No Statement of Use filed",
                    "APPLICATION/Withdrawn/Abandoned", "no_sou",
                    "Abandoned for failure to file a Statement of Use.",
                )
                break
            if app.status_code == 818 and app.registration_pending_date and self.config.today >= app.registration_pending_date:
                self._set_status(app, 700, "Registered", "REGISTRATION/Issued and Active", "registered")
                self._add_event(app, 700, "Registered", "Mark registered.")
                continue
            if app.status_code == 661 and app.approval_date and self.config.today >= app.approval_date:
                self._set_status(app, 680, "Approved for publication", "APPLICATION/Under Examination", "under_examination")
                self._add_event(app, 680, "Approved for publication", "Mark approved for publication.")
                app.publication_date = self._add_days(app.status_date, 14)
                app.opposition_end_date = self._add_days(app.publication_date, 30)
                continue
            if app.status_code == 680 and app.publication_date and self.config.today >= app.publication_date:
                self._set_status(app, 686, "Published for Opposition", "APPLICATION/Published for Opposition", "published")
                self._add_event(app, 686, "Published for Opposition", "Mark published in the Official Gazette.")
                continue
            if app.status_code == 686 and app.opposition_end_date and self.config.today >= app.opposition_end_date:
                has_b = any(c.basis == "1(b)" and c.status != "deleted" for c in app.classes)
                if has_b:
                    self._set_status(app, 688, "Notice of Allowance-Issued", "APPLICATION/Published for Opposition", "notice_of_allowance")
                    app.notice_of_allowance_date = app.status_date
                    app.extension_count = 0
                    app.sou_deadline = self._add_months(app.status_date, 6)
                    self._add_event(app, 688, "Notice of Allowance-Issued", "Notice of Allowance issued.")
                else:
                    reg_num = str(self.config.next_registration)
                    self.config.next_registration += 1
                    self._set_status(app, 700, "Registered", "REGISTRATION/Issued and Active", "registered")
                    app.registration_number = reg_num
                    app.registration_date = app.status_date
                    self._add_event(app, 700, "Registered", "Mark registered.")
                continue
            break

    def _deadlines(self, app) -> List[dict]:
        deadlines: List[dict] = []
        if app.phase == "office_action_pending":
            oa = self._pending_office_action(app)
            if oa is not None:
                deadlines.append({"type": "office_action_response", "due_date": oa.response_deadline})
        if app.phase == "notice_of_allowance" and app.sou_deadline:
            deadlines.append({"type": "statement_of_use", "due_date": app.sou_deadline})
        if app.status_code == 686 and app.opposition_end_date:
            deadlines.append({"type": "opposition", "due_date": app.opposition_end_date})
        if app.status_code == 818 and app.registration_pending_date:
            deadlines.append({"type": "registration", "due_date": app.registration_pending_date})
        return deadlines

    def _class_projection(self, c: GoodsServiceClass) -> dict:
        return {
            "class_number": c.class_number,
            "identification": c.identification,
            "identification_source": c.identification_source,
            "basis": c.basis,
            "custom_fee_charged": c.custom_fee_charged,
            "insufficient_info_fee": c.insufficient_info_fee,
            "first_use_anywhere_date": c.first_use_anywhere_date,
            "first_use_in_commerce_date": c.first_use_in_commerce_date,
            "specimen_id": c.specimen_id,
            "status": c.status,
        }

    def _event_projection(self, e: ProsecutionEvent) -> dict:
        return {
            "id": e.id,
            "event_date": e.event_date,
            "status_code": e.status_code,
            "status_text": e.status_text,
            "description": e.description,
        }

    def _application_projection(self, app) -> dict:
        applicant = self.config.applicants.get(app.applicant_id)
        mark = self.config.marks.get(app.mark_id)
        return {
            "application_id": app.id,
            "serial_number": app.serial_number,
            "phase": app.phase,
            "status_code": app.status_code,
            "status_text": app.status_text,
            "tm5_status": app.tm5_status,
            "live_dead": app.live_dead,
            "filing_date": app.filing_date,
            "status_date": app.status_date,
            "publication_date": app.publication_date,
            "notice_of_allowance_date": app.notice_of_allowance_date,
            "registration_number": app.registration_number,
            "registration_date": app.registration_date,
            "attorney_name": app.attorney_name,
            "mark_text": mark.mark_text if mark else None,
            "mark_type": mark.mark_type if mark else None,
            "applicant_name": applicant.name if applicant else None,
            "legal_entity_type": applicant.legal_entity_type if applicant else None,
            "filing_basis": app.filing_basis,
            "classes": [self._class_projection(c) for c in app.classes],
            "total_fees_paid": app.total_fees_paid,
            "extension_count": app.extension_count,
            "sou_deadline": app.sou_deadline,
            "events": [self._event_projection(e) for e in app.events],
            "created_at": app.created_at,
        }

    def _search_mark_projection(self, m: RegisterMark) -> dict:
        return {
            "serial_number": m.serial_number,
            "registration_number": m.registration_number,
            "wordmark": m.wordmark,
            "mark_type": m.mark_type,
            "live_dead": m.live_dead,
            "tm5_status": m.tm5_status,
            "status_code": m.status_code,
            "status_text": m.status_text,
            "filing_date": m.filing_date,
            "registration_date": m.registration_date,
            "owner_name": m.owner_name,
            "classes": sorted(m.classes),
            "goods_and_services": m.goods_and_services,
        }

    def _mark_projection(self, m: RegisterMark) -> dict:
        if m.status_code == 700:
            class_status = "registered"
        elif m.live_dead == "DEAD":
            class_status = "abandoned"
        else:
            class_status = "pending"
        return {
            "serial_number": m.serial_number,
            "registration_number": m.registration_number,
            "mark": {"wordmark": m.wordmark, "standard_character_mark": m.standard_character_mark},
            "live_dead": m.live_dead,
            "tm5_status": m.tm5_status,
            "status_code": m.status_code,
            "status_text": m.status_text,
            "status_date": m.status_date,
            "filing_date": m.filing_date,
            "registration_date": m.registration_date,
            "owner_name": m.owner_name,
            "owner_entity_type": m.owner_entity_type,
            "attorney": m.attorney,
            "correspondent_email": m.correspondent_email,
            "filing_bases": m.filing_bases,
            "classes": [
                {"class_number": cn, "identification": m.class_identifications.get(cn, ""), "status": class_status}
                for cn in sorted(m.classes)
            ],
        }

    def _find_register_mark(self, serial_number: Optional[str] = None, registration_number: Optional[str] = None):
        if serial_number is not None:
            return self.config.register_marks.get(serial_number)
        if registration_number is not None:
            for serial in sorted(self.config.register_marks.keys()):
                m = self.config.register_marks[serial]
                if m.registration_number == registration_number:
                    return m
        return None

    def _oa_projection(self, oa: OfficeAction) -> dict:
        return {
            "office_action_id": oa.id,
            "action_number": oa.action_number,
            "kind": oa.kind,
            "issue_date": oa.issue_date,
            "response_deadline": oa.response_deadline,
            "refusals": [{"section": r.section, "citation": r.citation, "grounds": r.grounds} for r in oa.refusals],
            "requirements": [{"type": r.type, "detail": r.detail} for r in oa.requirements],
            "status": oa.status,
            "response_text": oa.response_text,
            "responded_at": oa.responded_at,
        }

    def _registration_projection(self, app) -> dict:
        mark = self.config.marks.get(app.mark_id)
        applicant = self.config.applicants.get(app.applicant_id)
        reg_year = int(app.registration_date[:4]) if app.registration_date else 0
        return {
            "registration_number": app.registration_number,
            "registration_date": app.registration_date,
            "mark_text": mark.mark_text if mark else None,
            "owner_name": applicant.name if applicant else None,
            "classes": sorted([c.class_number for c in app.classes if c.status != "deleted"]),
            "tm5_status": "REGISTRATION/Issued and Active",
            "maintenance_due": {
                "section_8_due_year": reg_year + 6,
                "note": "A Section 8 declaration of continued use is due in the 6th year after registration ($325/class).",
            },
        }

    def _register_registration_projection(self, m: RegisterMark) -> dict:
        reg_year = int(m.registration_date[:4]) if m.registration_date else 0
        return {
            "registration_number": m.registration_number,
            "registration_date": m.registration_date,
            "mark_text": m.wordmark,
            "owner_name": m.owner_name,
            "classes": sorted(m.classes),
            "tm5_status": m.tm5_status,
            "maintenance_due": {
                "section_8_due_year": reg_year + 6,
                "note": "A Section 8 declaration of continued use is due in the 6th year after registration ($325/class).",
            },
        }

    # -- discovery & reference ----------------------------------------------

    @tool
    def search_marks(self, query: str, owner: Optional[str] = None, class_number: Optional[int] = None,
                     live_dead: str = "all", page: int = 0, size: int = 10) -> dict:
        """Run a knockout search against the simulated federal register.

        Args:
            query: Wordmark text or 8-digit serial number to search.
            owner: Optional owner-name filter.
            class_number: Optional international class filter.
            live_dead: live, dead, or all (default all).
            page: Zero-based page number.
            size: Page size, default 10, maximum 50.

        Returns:
            Dictionary with total, page, size, and matching mark summaries.
        """
        if not query or not str(query).strip():
            return self._error("InvalidQueryError", "malformed query", "query cannot be parsed")
        if size is None or size < 1 or size > 50:
            return self._error("InvalidQueryError", "invalid size", "size must be between 1 and 50")
        if page is None or page < 0:
            return self._error("InvalidQueryError", "invalid page", "page must be zero or greater")
        if live_dead not in ("live", "dead", "all"):
            return self._error("InvalidQueryError", "invalid live_dead filter", "live_dead must be live, dead, or all")
        query = str(query).strip()
        q_upper = query.upper()
        q_pseudo = self._pseudo(q_upper)
        is_serial_query = len(query) == 8 and query.isdigit()
        results: List[RegisterMark] = []
        for serial in sorted(self.config.register_marks.keys()):
            m = self.config.register_marks[serial]
            if owner:
                if str(owner).upper() not in m.owner_name.upper():
                    continue
            if class_number is not None and class_number not in m.classes:
                continue
            if live_dead == "live" and m.live_dead != "LIVE":
                continue
            if live_dead == "dead" and m.live_dead != "DEAD":
                continue
            if is_serial_query:
                if m.serial_number != query:
                    continue
            else:
                wm = m.wordmark.upper()
                wm_pseudo = self._pseudo(wm)
                if q_upper not in wm and q_pseudo not in wm_pseudo:
                    continue
            results.append(m)
        total = len(results)
        start = page * size
        page_marks = results[start:start + size]
        return {
            "query": query,
            "total": total,
            "page": page,
            "size": size,
            "marks": [self._search_mark_projection(m) for m in page_marks],
        }

    @tool
    def get_mark(self, serial_number: Optional[str] = None, registration_number: Optional[str] = None) -> dict:
        """Return the TSDR case-status view for a seeded register mark.

        Args:
            serial_number: 8-digit serial number of a register mark.
            registration_number: 7-digit registration number of a register mark.

        Returns:
            Full register record with status_date, attorney, correspondent_email,
            filing_bases, and per-class status.
        """
        if (serial_number is None) == (registration_number is None):
            return self._error("IdentifierRequiredError", "identifier required", "exactly one of serial_number or registration_number is required")
        m = self._find_register_mark(serial_number=serial_number, registration_number=registration_number)
        if m is None:
            return self._error("NotFoundError", "mark not found", "no register record for the supplied number")
        return self._mark_projection(m)

    @tool
    def get_mark_events(self, serial_number: str, latest: Optional[int] = None) -> dict:
        """Return the prosecution-history events for a seeded register mark.

        Args:
            serial_number: 8-digit serial number of a register mark.
            latest: Return only the N most recent events.

        Returns:
            Dictionary with serial_number and events, newest first.
        """
        m = self.config.register_marks.get(serial_number)
        if m is None:
            return self._error("NotFoundError", "mark not found", "serial number not in the register")
        events = sorted(m.events, key=lambda e: (e.event_date, e.id), reverse=True)
        if latest is not None:
            events = events[:latest]
        return {
            "serial_number": serial_number,
            "events": [
                {"event_date": e.event_date, "status_code": e.status_code, "status_text": e.status_text, "description": e.description}
                for e in events
            ],
        }

    @tool
    def get_mark_documents(self, serial_number: str, type_code: Optional[str] = None) -> dict:
        """Return TSDR document metadata for a seeded register mark.

        Args:
            serial_number: 8-digit serial number of a register mark.
            type_code: Optional document type code, e.g. SPE, OA, NOA, REG.

        Returns:
            Dictionary with serial_number and matching document metadata.
        """
        m = self.config.register_marks.get(serial_number)
        if m is None:
            return self._error("NotFoundError", "mark not found", "serial number not in the register")
        docs = m.documents
        if type_code is not None:
            docs = [d for d in docs if d.document_type_code == type_code]
        return {
            "serial_number": serial_number,
            "documents": [
                {
                    "document_id": d.document_id,
                    "document_type_code": d.document_type_code,
                    "document_type_description": d.document_type_description,
                    "category_description": d.category_description,
                    "mail_room_date": d.mail_room_date,
                    "total_pages": d.total_pages,
                    "url": d.url,
                }
                for d in docs
            ],
        }

    @tool
    def get_id_manual(self, class_number: Optional[int] = None, query: Optional[str] = None) -> dict:
        """Search the USPTO Trademark ID Manual reference entries.

        Args:
            class_number: Optional international class filter (1-45).
            query: Optional keyword within the identification.

        Returns:
            Dictionary with total and matching entries.
        """
        if class_number is not None and (class_number < 1 or class_number > 45):
            return self._error("InvalidClassError", "invalid class", "class_number must be between 1 and 45")
        entries: List[IDManualEntry] = []
        for eid in sorted(self.config.id_manual.keys()):
            e = self.config.id_manual[eid]
            if class_number is not None and e.class_number != class_number:
                continue
            if query:
                if str(query).lower() not in e.identification.lower():
                    continue
            entries.append(e)
        return {
            "total": len(entries),
            "entries": [
                {"id": e.id, "class_number": e.class_number, "identification": e.identification, "source": e.source}
                for e in entries
            ],
        }

    @tool
    def get_fee_schedule(self) -> dict:
        """Return the current USPTO trademark fee table.

        Returns:
            Dictionary with the fee table as a list of item/fee pairs.
        """
        return {"fees": [{"item": item, "fee": fee} for item, fee in FEE_SCHEDULE]}

    @tool
    def check_clearance(self, query: str, class_numbers: list) -> dict:
        """Run a deterministic clearance advisory before filing.

        Args:
            query: The wordmark being cleared, e.g. MAGNOLIA ROAST.
            class_numbers: International classes to clear, e.g. [30, 43].

        Returns:
            Dictionary with verdict, conflicting marks, and advisory notes.
        """
        if not query or not str(query).strip():
            return self._error("ValidationError", "query required", "query must be provided")
        if not class_numbers:
            return self._error("ValidationError", "class numbers required", "class_numbers must be a non-empty list")
        for cn in class_numbers:
            if not isinstance(cn, int) or cn < 1 or cn > 45:
                return self._error("InvalidClassError", "invalid class", "class_numbers must be between 1 and 45")
        query = str(query).strip()
        query_upper = query.upper()
        query_words = [w for w in query_upper.split() if len(w) >= 3]
        query_pseudo = self._pseudo(query_upper)
        target_classes = sorted(set(class_numbers))
        conflicts: List[dict] = []
        notes: List[str] = []

        for serial in sorted(self.config.register_marks.keys()):
            m = self.config.register_marks[serial]
            wm = m.wordmark.upper()
            wm_pseudo = self._pseudo(wm)
            identical = wm == query_upper
            contains_query = query_upper in wm or query_pseudo in wm_pseudo
            shares_word = any(w in wm.split() for w in query_words) or any(
                w in wm_pseudo for w in query_words if len(w) >= 3
            )
            if not (identical or contains_query or shares_word):
                continue
            overlap = sorted(set(m.classes) & set(target_classes))
            if not overlap:
                continue
            if m.live_dead == "DEAD":
                notes.append(f"{m.wordmark} is DEAD ({m.status_code}) and is not a bar to registration (TMEP 1504).")
                continue
            if identical:
                severity = "red"
                match_desc = f"identical wordmark, overlapping class {', '.join(str(c) for c in overlap)}"
            else:
                severity = "yellow"
                if contains_query:
                    match_desc = f"contains the whole query, overlapping class {', '.join(str(c) for c in overlap)}"
                else:
                    shared = next((w for w in query_words if w in wm.split() or w in wm_pseudo), query_words[0] if query_words else query_upper)
                    match_desc = f"shares distinctive word {shared}, overlapping class {', '.join(str(c) for c in overlap)}"
            conflicts.append({
                "serial_number": m.serial_number,
                "wordmark": m.wordmark,
                "live_dead": m.live_dead,
                "tm5_status": m.tm5_status,
                "classes": sorted(m.classes),
                "match": match_desc,
                "severity": severity,
            })

        conflicts.sort(key=lambda c: (0 if c["severity"] == "red" else 1, c["serial_number"]))
        if any(c["severity"] == "red" for c in conflicts):
            verdict = "red"
        elif any(c["severity"] == "yellow" for c in conflicts):
            verdict = "yellow"
        else:
            verdict = "green"
        notes.append("A clearance search is advisory only and does not bind the USPTO.")
        return {
            "query": query,
            "class_numbers": target_classes,
            "verdict": verdict,
            "conflicting_marks": conflicts,
            "notes": notes,
        }

    # -- filing --------------------------------------------------------------

    @tool
    def create_application(self, applicant_name: str, legal_entity_type: str, citizenship: str,
                           domicile: dict, email: str, mark_text: str, mark_type: str = "TRADEMARK",
                           filing_basis: list = ["1(b)"], attorney_name: str = "Pro se") -> dict:
        """Create a draft trademark application from applicant and mark fields.

        Args:
            applicant_name: Applicant legal name.
            legal_entity_type: One of the USPTO applicant entity types.
            citizenship: Applicant citizenship or jurisdiction.
            domicile: Domicile address dict with street, city, state, and zip.
            email: Correspondence email.
            mark_text: The mark literal, up to 80 characters.
            mark_type: TRADEMARK, SERVICE MARK, or TRADEMARK AND SERVICE MARK.
            filing_basis: Application-level filing basis, subset of 1(a) and 1(b).
            attorney_name: Attorney of record.

        Returns:
            Dictionary with the new draft application.
        """
        if not applicant_name or not str(applicant_name).strip():
            return self._error("ValidationError", "missing required fields", "applicant_name is required")
        if legal_entity_type not in ALLOWED_ENTITY_TYPES:
            return self._error("ValidationError", "invalid entity type", "legal_entity_type must be one of the USPTO entity types")
        if not citizenship or not str(citizenship).strip():
            return self._error("ValidationError", "missing required fields", "citizenship is required")
        if not isinstance(domicile, dict) or not all(
            k in domicile and str(domicile.get(k, "")).strip() for k in ("street", "city", "state", "zip")
        ):
            return self._error("ValidationError", "missing required fields", "domicile must include street, city, state, and zip")
        if not email or not str(email).strip():
            return self._error("ValidationError", "missing required fields", "email is required")
        if not mark_text or not str(mark_text).strip():
            return self._error("ValidationError", "missing required fields", "mark_text is required")
        if len(str(mark_text)) > 80:
            return self._error("ValidationError", "invalid mark text", "mark_text cannot exceed 80 characters")
        if mark_type not in ALLOWED_MARK_TYPES:
            return self._error("ValidationError", "invalid mark type", "mark_type must be TRADEMARK, SERVICE MARK, or TRADEMARK AND SERVICE MARK")
        if not filing_basis or not all(b in ALLOWED_BASES for b in filing_basis):
            return self._error("ValidationError", "invalid filing basis", "filing_basis must be a non-empty subset of 1(a) and 1(b)")

        applicant_id = f"appl_{self.config.next_applicant_seq}"
        self.config.next_applicant_seq += 1
        mark_id = f"mk_{self.config.next_mark_seq}"
        self.config.next_mark_seq += 1
        app_id = f"app_{self.config.next_application_seq:04d}"
        self.config.next_application_seq += 1

        applicant = Applicant(
            id=applicant_id,
            name=str(applicant_name),
            legal_entity_type=legal_entity_type,
            citizenship=str(citizenship),
            domicile_street=str(domicile["street"]),
            domicile_city=str(domicile["city"]),
            domicile_state=str(domicile["state"]),
            domicile_zip=str(domicile["zip"]),
            email=str(email),
            phone=None,
        )
        mark = Mark(id=mark_id, mark_text=str(mark_text), mark_type=mark_type)
        application = TrademarkApplication(
            id=app_id,
            serial_number=None,
            applicant_id=applicant_id,
            mark_id=mark_id,
            filing_basis=list(filing_basis),
            phase="draft",
            status_code=None,
            status_text="Draft",
            tm5_status=None,
            live_dead=None,
            filing_date=None,
            status_date=self.config.today,
            publication_date=None,
            notice_of_allowance_date=None,
            registration_number=None,
            registration_date=None,
            attorney_name=str(attorney_name),
            classes=[],
            total_fees_paid=0,
            events=[],
            created_at=f"{self.config.today}T09:00:00Z",
        )
        self.config.applicants[applicant_id] = applicant
        self.config.marks[mark_id] = mark
        self.config.applications[app_id] = application
        return {
            "application": {
                "application_id": app_id,
                "phase": "draft",
                "status_code": None,
                "status_text": "Draft",
                "tm5_status": None,
                "live_dead": None,
                "attorney_name": str(attorney_name),
                "mark_text": str(mark_text),
                "mark_type": mark_type,
                "applicant_name": str(applicant_name),
                "legal_entity_type": legal_entity_type,
                "filing_basis": list(filing_basis),
                "classes": [],
            }
        }

    @tool
    def update_application(self, application_id: str, applicant_name: Optional[str] = None,
                           legal_entity_type: Optional[str] = None, citizenship: Optional[str] = None,
                           domicile: Optional[dict] = None, email: Optional[str] = None,
                           mark_text: Optional[str] = None, mark_type: Optional[str] = None,
                           attorney_name: Optional[str] = None) -> dict:
        """Edit applicant or mark fields of a draft application.

        Args:
            application_id: Draft application id.
            applicant_name: Updated applicant name.
            legal_entity_type: Updated entity type.
            citizenship: Updated citizenship.
            domicile: Updated domicile address.
            email: Updated correspondence email.
            mark_text: Updated mark literal.
            mark_type: Updated mark type.
            attorney_name: Updated attorney of record.

        Returns:
            Updated application summary.
        """
        app, err = self._app_or_error(application_id)
        if err:
            return err
        if app.phase != "draft":
            return self._error("InvalidStateError", "only draft applications can be edited", "current status: " + str(app.status_text))
        applicant = self.config.applicants.get(app.applicant_id)
        mark = self.config.marks.get(app.mark_id)
        if applicant is None or mark is None:
            return self._error("NotFoundError", "application not found", "applicant or mark record is missing")

        if legal_entity_type is not None and legal_entity_type not in ALLOWED_ENTITY_TYPES:
            return self._error("ValidationError", "invalid entity type", "legal_entity_type must be one of the USPTO entity types")
        if mark_type is not None and mark_type not in ALLOWED_MARK_TYPES:
            return self._error("ValidationError", "invalid mark type", "mark_type must be TRADEMARK, SERVICE MARK, or TRADEMARK AND SERVICE MARK")
        if mark_text is not None and len(str(mark_text)) > 80:
            return self._error("ValidationError", "invalid mark text", "mark_text cannot exceed 80 characters")
        if domicile is not None and (
            not isinstance(domicile, dict) or not all(
                k in domicile and str(domicile.get(k, "")).strip() for k in ("street", "city", "state", "zip")
            )
        ):
            return self._error("ValidationError", "invalid domicile", "domicile must include street, city, state, and zip")

        if applicant_name is not None:
            applicant.name = str(applicant_name)
        if legal_entity_type is not None:
            applicant.legal_entity_type = legal_entity_type
        if citizenship is not None:
            applicant.citizenship = str(citizenship)
        if email is not None:
            applicant.email = str(email)
        if domicile is not None:
            applicant.domicile_street = str(domicile["street"])
            applicant.domicile_city = str(domicile["city"])
            applicant.domicile_state = str(domicile["state"])
            applicant.domicile_zip = str(domicile["zip"])
        if mark_text is not None:
            mark.mark_text = str(mark_text)
        if mark_type is not None:
            mark.mark_type = mark_type
        if attorney_name is not None:
            app.attorney_name = str(attorney_name)

        return {
            "application_id": app.id,
            "phase": app.phase,
            "mark_text": mark.mark_text,
            "mark_type": mark.mark_type,
            "applicant_name": applicant.name,
            "legal_entity_type": applicant.legal_entity_type,
            "citizenship": applicant.citizenship,
            "email": applicant.email,
            "domicile": {
                "street": applicant.domicile_street,
                "city": applicant.domicile_city,
                "state": applicant.domicile_state,
                "zip": applicant.domicile_zip,
            },
            "attorney_name": app.attorney_name,
            "filing_basis": app.filing_basis,
            "classes": [self._class_projection(c) for c in app.classes],
        }

    @tool
    def add_goods_services(self, application_id: str, class_number: int, identification: str,
                           identification_source: str = "id_manual", basis: Optional[str] = None,
                           first_use_anywhere_date: Optional[str] = None,
                           first_use_in_commerce_date: Optional[str] = None) -> dict:
        """Add a goods/services class to a draft application with per-class fees.

        Args:
            application_id: Draft application id.
            class_number: Nice international class 1-45.
            identification: Goods/services identification text.
            identification_source: id_manual or custom.
            basis: 1(a) or 1(b); defaults to the application basis.
            first_use_anywhere_date: YYYY-MM-DD, required when basis is 1(a).
            first_use_in_commerce_date: YYYY-MM-DD, required when basis is 1(a).

        Returns:
            Dictionary with the updated class list.
        """
        app, err = self._app_or_error(application_id)
        if err:
            return err
        if app.phase != "draft":
            return self._error("InvalidStateError", "only draft applications can be edited", "current status: " + str(app.status_text))
        if class_number is None or class_number < 1 or class_number > 45:
            return self._error("InvalidClassError", "invalid class", "class_number must be between 1 and 45")
        if any(c.class_number == class_number for c in app.classes):
            return self._error("DuplicateClassError", "class already added", f"class {class_number} already exists on application {app.id}")
        if not identification or not str(identification).strip():
            return self._error("ValidationError", "identification required", "identification must be provided")
        if identification_source not in ("id_manual", "custom"):
            return self._error("ValidationError", "invalid identification source", "identification_source must be id_manual or custom")
        if basis is None:
            unique_bases = sorted(set(app.filing_basis))
            if len(unique_bases) != 1:
                return self._error("ValidationError", "basis required", "basis must be specified when the application has mixed bases")
            basis = unique_bases[0]
        if basis not in ALLOWED_BASES:
            return self._error("ValidationError", "invalid basis", "basis must be 1(a) or 1(b)")
        if basis == "1(a)":
            if not self._valid_date(first_use_anywhere_date) or not self._valid_date(first_use_in_commerce_date):
                return self._error("ValidationError", "first use dates required", "first-use-anywhere and first-use-in-commerce dates are required for basis 1(a)")

        custom_fee = CUSTOM_ID_FEE if identification_source == "custom" else 0
        words = str(identification).strip().split()
        insufficient_fee = INSUFFICIENT_INFO_FEE if identification_source == "custom" and len(words) == 1 else 0

        gsc_id = f"gsc_{self.config.next_class_seq:04d}"
        self.config.next_class_seq += 1
        gsc = GoodsServiceClass(
            id=gsc_id,
            application_id=app.id,
            class_number=class_number,
            identification=str(identification),
            identification_source=identification_source,
            custom_fee_charged=custom_fee,
            insufficient_info_fee=insufficient_fee,
            basis=basis,
            first_use_anywhere_date=first_use_anywhere_date,
            first_use_in_commerce_date=first_use_in_commerce_date,
            specimen_id=None,
            status="pending",
        )
        app.classes.append(gsc)
        self._sync_filing_basis(app)
        return {"classes": [self._class_projection(c) for c in app.classes]}

    @tool
    def set_filing_basis(self, application_id: str, class_number: int, basis: str,
                         first_use_anywhere_date: Optional[str] = None,
                         first_use_in_commerce_date: Optional[str] = None) -> dict:
        """Change the filing basis of one class in a draft application.

        Args:
            application_id: Draft application id.
            class_number: Class whose basis is changing.
            basis: 1(a) or 1(b).
            first_use_anywhere_date: YYYY-MM-DD, required when switching to 1(a).
            first_use_in_commerce_date: YYYY-MM-DD, required when switching to 1(a).

        Returns:
            Dictionary with the updated class basis and dates.
        """
        app, err = self._app_or_error(application_id)
        if err:
            return err
        if app.phase != "draft":
            return self._error("InvalidStateError", "only draft applications can be edited", "current status: " + str(app.status_text))
        if basis not in ALLOWED_BASES:
            return self._error("ValidationError", "invalid basis", "basis must be 1(a) or 1(b)")
        target = next((c for c in app.classes if c.class_number == class_number), None)
        if target is None:
            return self._error("NotFoundError", "class not found", f"class {class_number} is not on application {app.id}")
        if basis == "1(a)":
            if target.specimen_id is None:
                return self._error("SpecimenRequiredError", "specimen required", "a specimen is required for basis 1(a)")
            if not self._valid_date(first_use_anywhere_date) or not self._valid_date(first_use_in_commerce_date):
                return self._error("ValidationError", "first use dates required", "first-use-anywhere and first-use-in-commerce dates are required for basis 1(a)")
            target.basis = "1(a)"
            target.first_use_anywhere_date = first_use_anywhere_date
            target.first_use_in_commerce_date = first_use_in_commerce_date
        else:
            target.basis = "1(b)"
            target.first_use_anywhere_date = None
            target.first_use_in_commerce_date = None
        self._sync_filing_basis(app)
        return {
            "class_number": target.class_number,
            "basis": target.basis,
            "first_use_anywhere_date": target.first_use_anywhere_date,
            "first_use_in_commerce_date": target.first_use_in_commerce_date,
        }

    @tool
    def upload_specimen(self, application_id: str, class_number: int, kind: str,
                        file_name: str, description: str, submitted_for: str) -> dict:
        """Attach a specimen to support a 1(a) class or the Statement of Use.

        Args:
            application_id: Draft or pending application id.
            class_number: Class the specimen supports.
            kind: label, tag, packaging, photograph, webpage, advertisement, menu, or sign.
            file_name: Uploaded file name.
            description: What the specimen shows.
            submitted_for: basis_1a or statement_of_use.

        Returns:
            Dictionary with the new Specimen.
        """
        app, err = self._app_or_error(application_id)
        if err:
            return err
        # Specimen upload supports drafting and the Notice-of-Allowance SOU phase.
        if app.phase not in ("draft", "notice_of_allowance"):
            return self._error("InvalidStateError", "specimens cannot be uploaded in this phase", "current status: " + str(app.status_text))
        target = next((c for c in app.classes if c.class_number == class_number), None)
        if target is None:
            return self._error("NotFoundError", "class not found", f"class {class_number} is not on application {app.id}")
        if kind not in ALLOWED_SPECIMEN_KINDS:
            return self._error("InvalidSpecimenKindError", "invalid specimen kind", f"{kind} is not a valid specimen kind")
        if self._is_goods_class(class_number):
            if kind not in GOODS_SPECIMEN_KINDS:
                return self._error("InvalidSpecimenKindError", "invalid specimen kind", f"{kind} is not valid for a goods class")
        else:
            if kind not in SERVICES_SPECIMEN_KINDS:
                return self._error("InvalidSpecimenKindError", "invalid specimen kind", f"{kind} is not valid for a services class")
        if submitted_for not in ("basis_1a", "statement_of_use"):
            return self._error("ValidationError", "invalid submitted_for", "submitted_for must be basis_1a or statement_of_use")
        if not file_name or not str(file_name).strip():
            return self._error("ValidationError", "file name required", "file_name must be provided")
        if not description or not str(description).strip():
            return self._error("ValidationError", "description required", "description must be provided")

        spec_id = f"spec_{self.config.next_specimen_seq:04d}"
        self.config.next_specimen_seq += 1
        spec = Specimen(
            id=spec_id,
            application_id=app.id,
            kind=kind,
            file_name=str(file_name),
            description=str(description),
            submitted_for=submitted_for,
            accepted=None,
            accepted_at=None,
        )
        self.config.specimens[spec_id] = spec
        target.specimen_id = spec_id
        return {
            "specimen": {
                "specimen_id": spec_id,
                "kind": kind,
                "file_name": str(file_name),
                "description": str(description),
                "submitted_for": submitted_for,
                "accepted": None,
            }
        }

    @tool
    def get_filing_fee_quote(self, application_id: str) -> dict:
        """Compute the current fee total for an application, broken down by class.

        Args:
            application_id: Application id.

        Returns:
            Dictionary with per-class fee lines and the total.
        """
        app, err = self._app_or_error(application_id)
        if err:
            return err
        lines = self._fee_lines(app)
        return {"lines": lines, "total": sum(line["subtotal"] for line in lines)}

    @tool
    def pay_and_submit_application(self, application_id: str, payment_method: str) -> dict:
        """File the completed draft application and start the official record.

        Args:
            application_id: Draft application id.
            payment_method: Masked payment method string, e.g. 'Visa ••• 4242'.

        Returns:
            Filing receipt with confirmation number, serial number, and fees.
        """
        app, err = self._app_or_error(application_id)
        if err:
            return err
        if app.phase != "draft":
            return self._error("InvalidStateError", "application is not in draft", "only draft applications can be submitted")
        if not app.classes:
            return self._error("IncompleteApplicationError", "application is incomplete", "at least one goods/services class is required")
        missing: List[str] = []
        for c in app.classes:
            if c.status == "deleted":
                continue
            if c.basis == "1(a)":
                if not self._valid_date(c.first_use_anywhere_date):
                    missing.append(f"missing first-use-anywhere date for class {c.class_number}")
                if not self._valid_date(c.first_use_in_commerce_date):
                    missing.append(f"missing first-use-in-commerce date for class {c.class_number}")
                spec = self.config.specimens.get(c.specimen_id) if c.specimen_id else None
                if spec is None or spec.submitted_for != "basis_1a":
                    missing.append(f"missing specimen for class {c.class_number}")
        if missing:
            return self._error("IncompleteApplicationError", "application is incomplete", "; ".join(missing))
        fee_total = self._fee_total(app)
        if fee_total <= 0:
            return self._error("IncompleteApplicationError", "application is incomplete", "fee total must be greater than zero")
        if not payment_method or not str(payment_method).strip():
            return self._error("PaymentDeclinedError", "payment declined", "no payment method was supplied")
        if "declined" in str(payment_method).lower():
            return self._error("PaymentDeclinedError", "payment declined", "the payment method was declined")

        serial = str(self.config.next_serial)
        self.config.next_serial += 1
        app.serial_number = serial
        app.filing_date = self.config.today
        app.total_fees_paid += fee_total
        self._set_status(app, 630, "New Application-Record initialized", "APPLICATION/Awaiting Examination", "awaiting_examination")
        app.live_dead = "LIVE"
        self._add_event(app, 630, "New Application-Record initialized", "New application record initialized.")

        mark = self.config.marks.get(app.mark_id)
        applicant = self.config.applicants.get(app.applicant_id)
        year = self.config.today[:4]
        confirmation = f"TC-{year}-{self.config.next_confirmation:07d}"
        self.config.next_confirmation += 1

        receipt_classes = []
        for line in self._fee_lines(app):
            c = next((x for x in app.classes if x.class_number == line["class_number"]), None)
            receipt_classes.append({
                "class_number": line["class_number"],
                "identification": c.identification if c else None,
                "basis": c.basis if c else None,
                "fee": line["subtotal"],
            })

        return {
            "confirmation_number": confirmation,
            "serial_number": serial,
            "filing_date": app.filing_date,
            "mark_text": mark.mark_text if mark else None,
            "mark_type": mark.mark_type if mark else None,
            "owner_name": applicant.name if applicant else None,
            "legal_entity_type": applicant.legal_entity_type if applicant else None,
            "classes": receipt_classes,
            "fee_total": fee_total,
            "payment_method": str(payment_method),
            "status_code": 630,
            "status_text": "New Application-Record initialized",
            "tm5_status": "APPLICATION/Awaiting Examination",
            "live_dead": "LIVE",
        }

    @tool
    def get_application(self, application_id: str) -> dict:
        """Return the applicant's workspace view of the case.

        Args:
            application_id: Application id.

        Returns:
            Full application projection plus deadline summaries.
        """
        app, err = self._app_or_error(application_id)
        if err:
            return err
        self._apply_transitions(app)
        return {"application": self._application_projection(app), "deadlines": self._deadlines(app)}

    @tool
    def list_applications(self) -> dict:
        """List all of the applicant's applications with current status.

        Returns:
            Dictionary with a list of application summaries.
        """
        apps = []
        for app_id in sorted(self.config.applications.keys()):
            app = self.config.applications[app_id]
            apps.append({
                "application_id": app.id,
                "serial_number": app.serial_number,
                "status_code": app.status_code,
                "status_text": app.status_text,
                "live_dead": app.live_dead,
                "tm5_status": app.tm5_status,
                "classes": sorted([c.class_number for c in app.classes if c.status != "deleted"]),
                "registration_number": app.registration_number,
            })
        return {"applications": apps}

    @tool
    def withdraw_application(self, application_id: str, reason: str) -> dict:
        """Voluntarily abandon an application before registration.

        Args:
            application_id: Application id.
            reason: Required reason for voluntary abandonment.

        Returns:
            Dictionary with the new abandoned status.
        """
        app, err = self._app_or_error(application_id)
        if err:
            return err
        if app.status_code == 700 or app.phase == "registered":
            return self._error("InvalidStateError", "cannot withdraw a registered mark", "status: REGISTRATION/Issued and Active")
        if not reason or not str(reason).strip():
            return self._error("MissingReasonError", "reason required", "a reason for withdrawal is required")
        self._set_dead(app, 601, "Abandoned-Express", "APPLICATION/Withdrawn/Abandoned", "express", "Application expressly abandoned.")
        return {
            "application_id": app.id,
            "status_code": 601,
            "status_text": "Abandoned-Express",
            "live_dead": "DEAD",
            "tm5_status": "APPLICATION/Withdrawn/Abandoned",
        }

    # -- prosecution ---------------------------------------------------------

    @tool
    def get_office_action(self, application_id: str) -> dict:
        """Retrieve the pending examining attorney office action.

        Args:
            application_id: Application id.

        Returns:
            The pending OfficeAction with refusals, requirements, and deadline.
        """
        app, err = self._app_or_error(application_id)
        if err:
            return err
        self._apply_transitions(app)
        if app.live_dead == "DEAD":
            return self._error("InvalidStateError", "no pending office action", "case is not under examination")
        if app.phase == "awaiting_examination":
            self._set_status(app, 638, "New Application-Assigned to an examiner", "APPLICATION/Under Examination", "under_examination")
            self._add_event(app, 638, "New Application-Assigned to an examiner", "Application assigned to an examining attorney.")
            issue_date = self._add_days(app.filing_date, 14)
            if self.config.today > issue_date:
                issue_date = self.config.today
            oa_id = f"oa_{self.config.next_office_action_seq:04d}"
            self.config.next_office_action_seq += 1
            oa = OfficeAction(
                id=oa_id,
                application_id=app.id,
                action_number=1,
                kind="nonfinal",
                issue_date=issue_date,
                response_deadline=self._add_months(issue_date, 6),
                refusals=[
                    Refusal(
                        section="15 U.S.C. §1052(d)",
                        citation="U.S. Reg. No. 4623456 (MAGNOLIA ROAST, IC 043)",
                        grounds=(
                            "Applicant's mark is likely to be confused with the registered mark MAGNOLIA ROAST "
                            "for café services, which are related to applicant's coffee goods and café services; "
                            "the marks are identical and the goods/services travel in the same trade channels."
                        ),
                    )
                ],
                requirements=[
                    Requirement(
                        type="identification",
                        detail="Amend identification to specify the goods, e.g., 'Roasted coffee beans' for IC 030.",
                    )
                ],
                status="pending",
                response_text=None,
                responded_at=None,
            )
            self.config.office_actions[oa_id] = oa
            app.office_action_ids.append(oa_id)
            self._set_status(app, 641, "Non-final action-Mailed", "APPLICATION/Under Examination", "office_action_pending", status_date=issue_date)
            self._add_event(app, 641, "Non-final action-Mailed", "Examining attorney mailed a non-final action refusing registration.", event_date=issue_date)
            return self._oa_projection(oa)
        if app.phase == "office_action_pending":
            oa = self._pending_office_action(app)
            if oa is not None:
                return self._oa_projection(oa)
            return self._error("NotFoundError", "no pending office action", "no office action is pending for this application")
        return self._error("InvalidStateError", "no pending office action", "case is not under examination")

    @tool
    def respond_office_action(self, application_id: str, office_action_id: str, arguments: str,
                              amendment_kind: str = "none", amended_identification: Optional[str] = None,
                              class_number: Optional[int] = None) -> dict:
        """File a TEAS response to the pending nonfinal office action.

        Args:
            application_id: Application id.
            office_action_id: Id of the pending office action being responded to.
            arguments: Response arguments, at least 200 characters.
            amendment_kind: none, narrow_identification, or delete_class.
            amended_identification: Narrowed identification, required when narrowing.
            class_number: Class to delete, required when deleting.

        Returns:
            Updated office action and application status.
        """
        app, err = self._app_or_error(application_id)
        if err:
            return err
        self._apply_transitions(app)
        oa = self.config.office_actions.get(office_action_id)
        if oa is None or oa.application_id != app.id:
            return self._error("NotFoundError", "office action not found", "no office action with this id on this application")
        if oa.kind == "final" or oa.status == "maintained_final":
            return self._error("FinalRefusalError", "final refusal cannot be re-responded", "appeal to TTAB is outside this environment")
        if oa.status != "pending" or app.phase != "office_action_pending":
            return self._error("InvalidStateError", "no pending office action", "this office action is not pending")
        if not arguments or len(str(arguments)) < 200:
            return self._error("ValidationError", "arguments too short", "response arguments must be at least 200 characters")
        if amendment_kind not in ("none", "narrow_identification", "delete_class"):
            return self._error("ValidationError", "invalid amendment kind", "amendment_kind must be none, narrow_identification, or delete_class")
        if amendment_kind == "narrow_identification" and (not amended_identification or not str(amended_identification).strip()):
            return self._error("ValidationError", "missing amended identification", "amended_identification is required when narrowing")
        if amendment_kind == "delete_class":
            if class_number is None:
                return self._error("ValidationError", "missing class number", "class_number is required when deleting a class")
            if not any(c.class_number == class_number and c.status != "deleted" for c in app.classes):
                return self._error("ValidationError", "class not found", f"class {class_number} is not on the application")

        oa.response_text = str(arguments)
        oa.responded_at = self.config.today
        oa.status = "responded"

        if amendment_kind == "narrow_identification":
            target = next((c for c in app.classes if c.class_number == 30 and c.status != "deleted"), None)
            if target is None:
                non_deleted = sorted([c for c in app.classes if c.status != "deleted"], key=lambda c: c.class_number)
                target = non_deleted[0] if non_deleted else None
            if target is not None:
                target.identification = str(amended_identification)
            self._set_status(app, 661, "Response after non-Final action-Entered", "APPLICATION/Under Examination", "under_examination")
            app.approval_date = self._add_days(self.config.today, 7)
            self._add_event(app, 661, "Response after non-Final action-Entered", "Response to the non-final office action was entered.")
            return {
                "office_action": {"office_action_id": oa.id, "status": "responded", "kind": "nonfinal", "amendment_kind": "narrow_identification"},
                "application_status": {"status_code": 661, "status_text": "Response after non-Final action-Entered", "phase": "under_examination"},
            }

        if amendment_kind == "delete_class":
            for c in app.classes:
                if c.class_number == class_number:
                    c.status = "deleted"
            app.classes = [c for c in app.classes if c.status != "deleted"]
            self._sync_filing_basis(app)
            self._set_status(app, 661, "Response after non-Final action-Entered", "APPLICATION/Under Examination", "under_examination")
            app.approval_date = self._add_days(self.config.today, 7)
            self._add_event(app, 661, "Response after non-Final action-Entered", "Response to the non-final office action was entered.")
            return {
                "office_action": {"office_action_id": oa.id, "status": "responded", "kind": "nonfinal", "amendment_kind": "delete_class"},
                "application_status": {"status_code": 661, "status_text": "Response after non-Final action-Entered", "phase": "under_examination"},
            }

        # Arguments alone: maintained as a final refusal.
        oa.kind = "final"
        oa.status = "maintained_final"
        oa.response_deadline = self._add_months(self.config.today, 6)
        self._set_status(app, 645, "Final refusal-Mailed", "APPLICATION/Under Examination", "office_action_pending")
        self._add_event(app, 645, "Final refusal-Mailed", "Examining attorney mailed a final refusal.")
        return {
            "office_action": {"office_action_id": oa.id, "status": "maintained_final", "kind": "final", "amendment_kind": "none"},
            "application_status": {"status_code": 645, "status_text": "Final refusal-Mailed", "phase": "office_action_pending"},
        }

    @tool
    def file_statement_of_use(self, application_id: str, specimen_id: dict,
                              first_use_anywhere_date: dict, first_use_in_commerce_date: dict) -> dict:
        """File the Statement of Use after the Notice of Allowance.

        Args:
            application_id: Application id.
            specimen_id: Mapping of class_number to specimen_id for each 1(b) class.
            first_use_anywhere_date: Mapping of class_number to first-use-anywhere date.
            first_use_in_commerce_date: Mapping of class_number to first-use-in-commerce date.

        Returns:
            Acceptance notice with registration information.
        """
        app, err = self._app_or_error(application_id)
        if err:
            return err
        self._apply_transitions(app)
        if app.live_dead == "DEAD":
            if app.abandoned_reason == "no_sou":
                return self._error("DeadlinePassedError", "SOU deadline passed", "mark was abandoned under 606; petition to revive is required")
            return self._error("InvalidStateError", "statement of use not allowed", "dead applications cannot file a Statement of Use")
        if app.phase != "notice_of_allowance":
            return self._error("InvalidStateError", "statement of use not allowed", "the case is not in the Notice of Allowance phase")

        b_classes = [c for c in app.classes if c.basis == "1(b)" and c.status != "deleted"]
        if not b_classes:
            return self._error("ValidationError", "no 1(b) classes", "there are no intent-to-use classes to support with a Statement of Use")

        # Normalize map keys to ints: the function-call layer supplies string
        # class keys while lookups below use c.class_number (an int).
        spec_map = {int(k): v for k, v in (specimen_id or {}).items()}
        fua_map = {int(k): v for k, v in (first_use_anywhere_date or {}).items()}
        fic_map = {int(k): v for k, v in (first_use_in_commerce_date or {}).items()}
        for c in b_classes:
            sid = spec_map.get(c.class_number)
            spec = self.config.specimens.get(sid) if sid else None
            if spec is None or spec.application_id != app.id or spec.submitted_for != "statement_of_use":
                return self._error("SpecimenRequiredError", "specimen required", f"a valid statement-of-use specimen is required for class {c.class_number}")
            if not self._valid_date(fua_map.get(c.class_number)) or not self._valid_date(fic_map.get(c.class_number)):
                return self._error("ValidationError", "first use dates required", f"first-use-anywhere and first-use-in-commerce dates are required for class {c.class_number}")

        fees = SOU_FEE * len(b_classes)
        app.total_fees_paid += fees
        for c in b_classes:
            c.specimen_id = spec_map.get(c.class_number)
            c.first_use_anywhere_date = fua_map.get(c.class_number)
            c.first_use_in_commerce_date = fic_map.get(c.class_number)
            c.status = "accepted"
            spec = self.config.specimens[c.specimen_id]
            spec.accepted = True
            spec.accepted_at = self.config.today

        self._set_status(app, 744, "Statement of Use-Filed", "APPLICATION/Under Examination", "statement_of_use_pending")
        self._add_event(app, 744, "Statement of Use-Filed", "Statement of Use filed.")

        reg_num = str(self.config.next_registration)
        self.config.next_registration += 1
        reg_date = self._add_days(self.config.today, 14)
        app.registration_number = reg_num
        app.registration_date = reg_date
        app.registration_pending_date = reg_date
        self._set_status(app, 818, "Statement of Use accepted-Approved for Registration", "REGISTRATION/Issued and Active", "registered")
        self._add_event(app, 818, "Statement of Use accepted-Approved for Registration", "Statement of Use accepted; mark approved for registration.")

        return {
            "application_id": app.id,
            "serial_number": app.serial_number,
            "status_code": 818,
            "status_text": "Statement of Use accepted-Approved for Registration",
            "tm5_status": "REGISTRATION/Issued and Active",
            "live_dead": "LIVE",
            "registration_number": reg_num,
            "registration_date": reg_date,
            "fees_charged": fees,
            "classes": [
                {
                    "class_number": c.class_number,
                    "specimen": c.specimen_id,
                    "specimen_accepted": True,
                    "first_use_in_commerce_date": c.first_use_in_commerce_date,
                }
                for c in b_classes
            ],
            "message": "Your Statement of Use was accepted. Your mark is now registered.",
        }

    @tool
    def request_extension_sou(self, application_id: str) -> dict:
        """File a six-month extension to file the Statement of Use.

        Args:
            application_id: Application id.

        Returns:
            Extension grant with the new SOU deadline.
        """
        app, err = self._app_or_error(application_id)
        if err:
            return err
        self._apply_transitions(app)
        if app.live_dead == "DEAD":
            return self._error("InvalidStateError", "extension not allowed", "dead applications cannot request extensions; petition to revive is required")
        if app.phase != "notice_of_allowance":
            return self._error("InvalidStateError", "extension not allowed", "the case is not in the Notice of Allowance phase")
        if app.extension_count >= 5:
            return self._error("MaxExtensionError", "maximum extensions reached", "no more than 5 extensions and 36 months from the Notice of Allowance")
        b_classes = [c for c in app.classes if c.basis == "1(b)" and c.status != "deleted"]
        if not b_classes:
            return self._error("ValidationError", "no 1(b) classes", "there are no intent-to-use classes to extend")
        months_after = 6 * (app.extension_count + 2)
        if months_after > 36:
            return self._error("MaxExtensionError", "maximum extensions reached", "no more than 5 extensions and 36 months from the Notice of Allowance")

        fees = EXTENSION_FEE * len(b_classes)
        app.total_fees_paid += fees
        app.extension_count += 1
        n = app.extension_count
        request_code = 717 + n
        grant_code = 729 + n
        request_text = {
            1: "First Request for Extension of Time to File SOU-Filed",
            2: "Second Request for Extension of Time to File SOU-Filed",
            3: "Third Request for Extension of Time to File SOU-Filed",
            4: "Fourth Request for Extension of Time to File SOU-Filed",
            5: "Fifth Request for Extension of Time to File SOU-Filed",
        }[n]
        grant_text = {
            1: "First Extension-Granted",
            2: "Second Extension-Granted",
            3: "Third Extension-Granted",
            4: "Fourth Extension-Granted",
            5: "Fifth Extension-Granted",
        }[n]
        self._add_event(app, request_code, request_text, f"{request_text}.")
        self._set_status(app, grant_code, grant_text, "APPLICATION/Published for Opposition", "notice_of_allowance")
        self._add_event(app, grant_code, grant_text, f"{grant_text}.")
        months_used = 6 * (n + 1)
        app.sou_deadline = self._add_months(app.notice_of_allowance_date, months_used)
        return {
            "application_id": app.id,
            "status_code": grant_code,
            "status_text": grant_text,
            "extension_count": n,
            "sou_deadline": app.sou_deadline,
            "months_used_from_noa": months_used,
            "fees_charged": fees,
            "message": (
                f"Your request for a 6-month extension to file the Statement of Use is granted. "
                f"Deadline: {app.sou_deadline}. You may request up to 5 extensions and no more than "
                "36 months from the Notice of Allowance."
            ),
        }

    @tool
    def petition_to_revive(self, application_id: str, petition_text: str, delay_reason: str) -> dict:
        """Revive a DEAD application by filing a petition to revive.

        Args:
            application_id: Application id.
            petition_text: Required petition explanation.
            delay_reason: unintentional or unavoidable.

        Returns:
            Petition decision with the revived status and fresh deadline.
        """
        app, err = self._app_or_error(application_id)
        if err:
            return err
        if app.live_dead != "DEAD" or app.phase != "dead":
            return self._error("InvalidStateError", "application is not dead", "only DEAD applications can be revived")
        if not petition_text or not str(petition_text).strip():
            return self._error("MissingReasonError", "petition text required", "petition_text must be provided")
        if delay_reason not in ("unintentional", "unavoidable"):
            return self._error("ValidationError", "invalid delay reason", "delay_reason must be unintentional or unavoidable")

        app.total_fees_paid += PETITION_FEE
        self._add_event(app, 612, "Petition to Revive-received", "Petition to revive received.")
        self._set_status(app, 616, "Revived-Awaiting Further Action", "APPLICATION/Under Examination", "under_examination")
        app.live_dead = "LIVE"
        self._add_event(app, 616, "Revived-Awaiting Further Action", "Petition granted; application revived.")

        if app.abandoned_reason == "no_sou":
            app.sou_deadline = self._add_months(self.config.today, 6)
            app.phase = "notice_of_allowance"
            app.tm5_status = "APPLICATION/Published for Opposition"
            new_deadline = app.sou_deadline
        else:
            oa = self._pending_office_action(app)
            if oa is None and app.office_action_ids:
                oa = self.config.office_actions.get(sorted(app.office_action_ids)[-1])
            if oa is not None:
                oa.status = "pending"
                oa.kind = "nonfinal"
                oa.response_deadline = self._add_months(self.config.today, 6)
                app.phase = "office_action_pending"
                new_deadline = oa.response_deadline
            else:
                app.phase = "under_examination"
                new_deadline = None
        app.abandoned_reason = None
        return {
            "application_id": app.id,
            "serial_number": app.serial_number,
            "status_code": 616,
            "status_text": "Revived-Awaiting Further Action",
            "live_dead": "LIVE",
            "tm5_status": app.tm5_status,
            "delay_reason": delay_reason,
            "fees_charged": PETITION_FEE,
            "new_response_deadline": new_deadline,
            "decision": "GRANTED",
        }

    @tool
    def get_registration(self, application_id: Optional[str] = None, registration_number: Optional[str] = None) -> dict:
        """Return registration details and maintenance information.

        Args:
            application_id: Application id, exactly one of application_id or registration_number required.
            registration_number: Registration number, exactly one required.

        Returns:
            Registration details with Section 8 maintenance due year.
        """
        if (application_id is None) == (registration_number is None):
            return self._error("IdentifierRequiredError", "identifier required", "exactly one of application_id or registration_number is required")
        if application_id is not None:
            app, err = self._app_or_error(application_id)
            if err:
                return err
            self._apply_transitions(app)
            if app.registration_number is None:
                return self._error("NotRegisteredError", "not registered", "the case has no registration number")
            return self._registration_projection(app)
        for app_id in sorted(self.config.applications.keys()):
            app = self.config.applications[app_id]
            if app.registration_number == registration_number:
                self._apply_transitions(app)
                return self._registration_projection(app)
        m = self._find_register_mark(registration_number=registration_number)
        if m is not None and m.registration_number is not None:
            return self._register_registration_projection(m)
        return self._error("NotFoundError", "registration not found", "no registration matches the supplied number")

    # -- scenario control ----------------------------------------------------

    @tool
    def advance_time(self, days: int) -> dict:
        """Advance the simulated USPTO calendar.

        Args:
            days: Number of calendar days to advance, 1-365.

        Returns:
            New today value and any deadline changes that will be enforced.
        """
        if days is None or days < 1 or days > 365:
            return self._error("ValidationError", "invalid days", "days must be between 1 and 365")
        new_today = self._add_days(self.config.today, days)
        self.config.today = new_today
        changes: List[dict] = []
        for app_id in sorted(self.config.applications.keys()):
            app = self.config.applications[app_id]
            if app.phase == "office_action_pending":
                oa = self._pending_office_action(app)
                if oa is not None and oa.response_deadline and new_today >= oa.response_deadline:
                    changes.append({"application_id": app_id, "deadline": "office_action_response", "status_code": 602})
            if app.phase == "notice_of_allowance" and app.sou_deadline and new_today > app.sou_deadline:
                changes.append({"application_id": app_id, "deadline": "statement_of_use", "status_code": 606})
        return {"today": new_today, "deadline_changes": changes}


TOOL_CLASS = MagnoliaRoastTrademarkStudio
