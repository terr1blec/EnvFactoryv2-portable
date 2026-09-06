import base64
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2 models)
# ---------------------------------------------------------------------------

class UserRef(BaseModel):
    """A lightweight user identity {id, displayName}."""
    id: str = Field(..., description="User resource id")
    display_name: str = Field(..., description="User display name")


class Address(BaseModel):
    """Loss location address object."""
    address_line1: str = Field(default="", description="Street address line 1")
    address_line2: Optional[str] = Field(default=None, description="Street address line 2")
    city: str = Field(default="", description="City")
    state: str = Field(default="", description="State")
    postal_code: str = Field(default="", description="Postal code")
    country: str = Field(default="US", description="Country code")


class CodeName(BaseModel):
    """A Guidewire typelist value {code, name}."""
    code: str = Field(..., description="Typelist code")
    name: str = Field(..., description="Display name")


class Claim(BaseModel):
    """A seeded CAT hail property claim (read-only in this workspace)."""
    id: str = Field(..., description="Resource id, e.g. cc:401")
    claim_number: str = Field(..., description="Public claim number, ###-YY-NNNNNN")
    status: str = Field(..., description="ClaimStatus display value")
    loss_type: str = Field(..., description="LossType code")
    loss_cause: str = Field(..., description="LossCause code")
    loss_date: str = Field(..., description="YYYY-MM-DD loss date")
    loss_description: str = Field(..., description="Free-text loss description")
    reported_date: str = Field(..., description="ISO reporting timestamp")
    policy_number: str = Field(..., description="Policy number")
    insured: UserRef = Field(..., description="Named insured")
    claimant: Optional[UserRef] = Field(default=None, description="Claimant, or null when insured")
    assigned_adjuster: UserRef = Field(..., description="Assigned adjuster")
    assigned_group: str = Field(default="CAT-CO-HAIL", description="Assigned group")
    loss_location: Address = Field(default_factory=Address, description="Loss location")
    total_incurred: float = Field(default=0.0, ge=0, description="Total incurred")
    total_paid: float = Field(default=0.0, ge=0, description="Total paid")
    flagged: bool = Field(default=False, description="Adjuster flag")
    created_date: str = Field(..., description="ISO creation timestamp")
    closed_date: Optional[str] = Field(default=None, description="ISO close timestamp or null")
    exposures: List[Dict[str, str]] = Field(default_factory=list, description="Exposures (always empty here)")


class Document(BaseModel):
    """A file in the claim file: a field photo or a signed form."""
    id: str = Field(..., description="Document resource id")
    claim_id: str = Field(..., description="Parent claim resource id")
    name: str = Field(..., description="File name")
    description: Optional[str] = Field(default=None, description="Optional free-text description")
    type: CodeName = Field(..., description="DocumentType {code,name}")
    status: CodeName = Field(..., description="DocumentStatusType {code,name}")
    author: Optional[str] = Field(default=None, description="Metadata author")
    mime_type: Optional[str] = Field(default=None, description="MIME type when content is stored")
    content: Optional[str] = Field(default=None, description="Stored bytes as base64")
    doc_uid: Optional[str] = Field(default=None, description="DMS identifier")
    pending_doc_uid: Optional[str] = Field(default=None, description="Pending-storage identifier")
    dms: bool = Field(default=False, description="DMS-managed flag")
    visibility: str = Field(default="public", description="public or private")
    uploaded_date: str = Field(..., description="ISO upload timestamp")
    uploaded_by: UserRef = Field(..., description="Uploading user")
    size_bytes: Optional[int] = Field(default=None, ge=0, description="File size when content is stored")


class Note(BaseModel):
    """A file note on a claim."""
    id: str = Field(..., description="Note resource id")
    claim_id: str = Field(..., description="Parent claim resource id")
    body: str = Field(..., description="Note text")
    subject: Optional[str] = Field(default=None, description="Optional subject line")
    topic: CodeName = Field(..., description="NoteTopicType {code,name}")
    confidential: bool = Field(default=False, description="Confidential flag")
    security_type: Optional[CodeName] = Field(default=None, description="NoteSecurityType {code,name}")
    related_to: Optional[Dict[str, str]] = Field(default=None, description="Child object reference {id,type}")
    author: UserRef = Field(..., description="Creating user")
    created_time: str = Field(..., description="ISO creation timestamp")
    updated_time: str = Field(..., description="ISO last-updated timestamp")


class Coverage(BaseModel):
    """A policy coverage line."""
    name: str = Field(..., description="Coverage name")
    type: CodeName = Field(..., description="Coverage type {code,name}")
    limit: float = Field(..., ge=0, description="Coverage limit")
    deductible: float = Field(..., ge=0, description="Deductible")


class Policy(BaseModel):
    """Policy context behind a claim."""
    id: str = Field(..., description="Policy resource id")
    claim_id: str = Field(..., description="Parent claim resource id")
    policy_number: str = Field(..., description="Policy number")
    policy_type: CodeName = Field(..., description="PolicyType {code,name}")
    policy_status: CodeName = Field(..., description="PolicyStatus {code,name}")
    insured: UserRef = Field(..., description="Named insured")
    effective_date: str = Field(..., description="YYYY-MM-DD effective date")
    expiration_date: str = Field(..., description="YYYY-MM-DD expiration date")
    coverages: List[Coverage] = Field(default_factory=list, description="Coverage lines")


class TypelistEntry(BaseModel):
    """A Guidewire typelist entry."""
    code: str = Field(..., description="Typelist code")
    name: str = Field(..., description="Display name")
    description: str = Field(..., description="Description")
    priority: int = Field(default=-1, description="Priority")
    sortOrder: int = Field(default=1, description="Sort order")
    retired: bool = Field(default=False, description="Retired flag")


class MainModel(BaseModel):
    """Top-level scenario model holding the complete workspace state."""
    workspace_date: str = Field(default="2026-07-20T08:00:00-06:00", description="Fixed environment clock")
    claims: Dict[str, Claim] = Field(default_factory=dict, description="Claims keyed by claim id")
    documents: Dict[str, Document] = Field(default_factory=dict, description="Documents keyed by document id")
    notes: Dict[str, Note] = Field(default_factory=dict, description="Notes keyed by note id")
    policies: Dict[str, Policy] = Field(default_factory=dict, description="Policies keyed by policy id")
    users: Dict[str, UserRef] = Field(default_factory=dict, description="Seeded users keyed by user id")
    typelists: Dict[str, List[TypelistEntry]] = Field(default_factory=dict, description="Typelists keyed by name")
    allowed_mime_types: List[str] = Field(default_factory=list, description="Allowed MIME types")
    next_document_id: int = Field(default=1, ge=0, description="Next document id counter")
    next_note_id: int = Field(default=101, ge=0, description="Next note id counter")
    clock_minutes: int = Field(default=480, ge=0, description="Workspace clock minutes for deterministic timestamps")


DATABASE_SCHEMA = [
    UserRef,
    Address,
    CodeName,
    Claim,
    Document,
    Note,
    Coverage,
    Policy,
    TypelistEntry,
    MainModel,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class CatClaimsFileOrganizer:
    """A Guidewire ClaimCenter REST reproduction for organizing Colorado CAT hail claim files."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MainModel(**config)
        if not self.config.claims:
            self._seed()

    # ------------------------------------------------------------------
    # Seed helpers
    # ------------------------------------------------------------------

    def _seed(self) -> None:
        """Populate the fixed seeded batch, reference data, and counters."""
        self.config.users.update({
            "demo_sample:11": UserRef(id="demo_sample:11", display_name="Dana Whitfield"),
            "demo_sample:12": UserRef(id="demo_sample:12", display_name="Marcus Leal"),
            "demo_sample:13": UserRef(id="demo_sample:13", display_name="Priya Raman"),
            "demo_sample:14": UserRef(id="demo_sample:14", display_name="J.T. Okafor"),
        })
        self.config.allowed_mime_types = [
            "image/jpeg",
            "image/png",
            "image/heic",
            "application/pdf",
            "text/plain",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ]
        self.config.typelists.update(self._build_typelists())

        claim_rows = [
            # id, claim_number, insured_id, insured_name, addr1, city, zip,
            # policy_no, reported_date, adjuster, loss_desc, policy_id, effective, policy_type
            ("cc:401", "035-26-000401", "cc:1101", "Maria Gonzalez", "1820 Nome St", "Aurora", "80010",
             "HO-88413-01", "2026-07-15T18:02:11.000Z", "demo_sample:11", "Hail damage to roof and siding",
             "cc:2001", "2025-08-01", "HO3"),
            ("cc:402", "035-26-000402", "cc:1102", "Robert & Elaine Hsu", "4475 Pierce St", "Wheat Ridge", "80033",
             "HO-77102-04", "2026-07-15T19:14:00.000Z", "demo_sample:11", "Hail damage to roof, gutters, and south windows",
             "cc:2002", "2025-09-01", "HO3"),
            ("cc:403", "035-26-000403", "cc:1103", "Thomas Beaumont", "9132 W 56th Ave", "Arvada", "80002",
             "HO-66190-02", "2026-07-15T20:45:00.000Z", "demo_sample:11", "Hail strikes to roof and north siding",
             "cc:2003", "2025-06-15", "DP3"),
            ("cc:404", "035-26-000404", "cc:1104", "Yolanda Castillo", "12878 E 47th Ave", "Denver", "80239",
             "HO-50944-01", "2026-07-16T15:20:00.000Z", "demo_sample:12", "Hail damage to roof and fence",
             "cc:2004", "2025-07-01", "HO3"),
            ("cc:405", "035-26-000405", "cc:1105", "Frank Lindqvist", "5560 S Emporia Ct", "Greenwood Village", "80111",
             "HO-33418-03", "2026-07-16T16:38:00.000Z", "demo_sample:12", "Wind and hail damage to roof shingles",
             "cc:2005", "2025-10-01", "HO3"),
            ("cc:406", "035-26-000406", "cc:1106", "Anita Sharma", "7892 Pecos St", "Westminster", "80030",
             "HO-99871-02", "2026-07-16T17:55:00.000Z", "demo_sample:12", "Hail damage to roof, skylight, and siding",
             "cc:2006", "2025-05-01", "HO3"),
            ("cc:407", "035-26-000407", "cc:1107", "Dwayne Carter", "3311 E 104th Ave", "Thornton", "80233",
             "HO-40265-01", "2026-07-16T19:10:00.000Z", "demo_sample:13", "Hail impacts to roof and garage",
             "cc:2007", "2025-04-01", "HO3"),
            ("cc:408", "035-26-000408", "cc:1108", "Lucia Fernandez", "21400 E Quincy Ave", "Aurora", "80015",
             "HO-18734-02", "2026-07-17T14:22:00.000Z", "demo_sample:13", "Hail damage to roof, gutters, and windows",
             "cc:2008", "2025-11-01", "HO6"),
            ("cc:409", "035-26-000409", "cc:1109", "Samuel Okonkwo", "1207 S Sheridan Blvd", "Lakewood", "80232",
             "HO-77620-01", "2026-07-17T15:47:00.000Z", "demo_sample:13", "Hail damage to roof and west elevation",
             "cc:2009", "2025-03-01", "HO3"),
            ("cc:410", "035-26-000410", "cc:1110", "Karen O'Dell", "2840 W 144th Ave", "Broomfield", "80023",
             "HO-51208-04", "2026-07-17T17:30:00.000Z", "demo_sample:14", "Hail damage to roof and siding",
             "cc:2010", "2025-12-01", "HO3"),
        ]
        dwelling_limits = [350000.0, 320000.0, 400000.0, 380000.0, 310000.0, 360000.0, 340000.0, 300000.0, 330000.0, 370000.0]
        deductibles = [2500.0, 2500.0, 5000.0, 2500.0, 5000.0, 2500.0, 2500.0, 1000.0, 2500.0, 5000.0]

        for idx, row in enumerate(claim_rows):
            (cid, cnum, iid, iname, addr1, city, zipcode, pnum, reported, adjuster, desc, pid, effective, ptype) = row
            claim = Claim(
                id=cid,
                claim_number=cnum,
                status="Open",
                loss_type="property",
                loss_cause="windhail",
                loss_date="2026-07-14",
                loss_description=desc,
                reported_date=reported,
                policy_number=pnum,
                insured=UserRef(id=iid, display_name=iname),
                claimant=None,
                assigned_adjuster=self.config.users[adjuster],
                assigned_group="CAT-CO-HAIL",
                loss_location=Address(
                    address_line1=addr1,
                    address_line2=None,
                    city=city,
                    state="CO",
                    postal_code=zipcode,
                    country="US",
                ),
                total_incurred=0.0,
                total_paid=0.0,
                flagged=False,
                created_date=reported,
                closed_date=None,
                exposures=[],
            )
            self.config.claims[cid] = claim

            dwelling = dwelling_limits[idx]
            deductible = deductibles[idx]
            policy = Policy(
                id=pid,
                claim_id=cid,
                policy_number=pnum,
                policy_type=CodeName(code=ptype, name=self._typelist_name("PolicyType", ptype)),
                policy_status=CodeName(code="active", name=self._typelist_name("PolicyStatus", "active")),
                insured=UserRef(id=iid, display_name=iname),
                effective_date=effective,
                expiration_date=self._expiration(effective),
                coverages=[
                    Coverage(name="Dwelling", type=CodeName(code="dwelling", name="Dwelling"),
                             limit=dwelling, deductible=deductible),
                    Coverage(name="Other Structures", type=CodeName(code="otherstructures", name="Other Structures"),
                             limit=round(dwelling * 0.1, 2), deductible=deductible),
                    Coverage(name="Personal Property", type=CodeName(code="personalproperty", name="Personal Property"),
                             limit=round(dwelling * 0.5, 2), deductible=deductible),
                ],
            )
            self.config.policies[pid] = policy

        doc_rows = [
            # num, claim_id, name, type_code, status_code, uploaded_date, uploaded_by, author, description, mime_type
            (1, "cc:401", "IMG_2401_front.jpg", "photo", "final", "2026-07-18T15:40:00.000Z", "demo_sample:11", "Maria Gonzalez", "Front of house with hail impacts on the south elevation", "image/jpeg"),
            (2, "cc:401", "IMG_2402_rear.jpg", "photo", "final", "2026-07-18T15:42:00.000Z", "demo_sample:11", "Maria Gonzalez", "Rear elevation with hail impacts", "image/jpeg"),
            (3, "cc:401", "IMG_2403_left_side.jpg", "photo", "final", "2026-07-18T15:45:00.000Z", "demo_sample:11", "Maria Gonzalez", "Left side elevation", "image/jpeg"),
            (4, "cc:401", "IMG_2404_right_side.jpg", "photo", "final", "2026-07-18T15:47:00.000Z", "demo_sample:11", "Maria Gonzalez", "Right side elevation", "image/jpeg"),
            (5, "cc:401", "IMG_2405_north_roof.jpg", "photo", "final", "2026-07-18T15:52:00.000Z", "demo_sample:11", "Maria Gonzalez", "North roof slope with hail strikes", "image/jpeg"),
            (6, "cc:401", "IMG_2406_roof_closeup.jpg", "photo", "final", "2026-07-18T15:56:00.000Z", "demo_sample:11", "Maria Gonzalez", "Close-up of hail strikes at test square", "image/jpeg"),
            (7, "cc:401", "ACORD017_ProofOfLoss_signed.pdf", "proof_of_loss", "final", "2026-07-19T10:15:00.000Z", "demo_sample:11", "Maria Gonzalez", "Signed proof of loss for hail damage", "application/pdf"),
            (8, "cc:402", "IMG_2421_front.jpg", "photo", "final", "2026-07-18T16:05:00.000Z", "demo_sample:11", "Robert & Elaine Hsu", "Front elevation with hail damage", "image/jpeg"),
            (9, "cc:402", "IMG_2422_rear.jpg", "photo", "final", "2026-07-18T16:08:00.000Z", "demo_sample:11", "Robert & Elaine Hsu", "Rear elevation", "image/jpeg"),
            (10, "cc:402", "IMG_2423_left.jpg", "photo", "final", "2026-07-18T16:11:00.000Z", "demo_sample:11", "Robert & Elaine Hsu", "Left elevation", "image/jpeg"),
            (11, "cc:402", "IMG_2424_right.jpg", "photo", "final", "2026-07-18T16:14:00.000Z", "demo_sample:11", "Robert & Elaine Hsu", "Right elevation", "image/jpeg"),
            (12, "cc:402", "IMG_2425_roof.jpg", "photo", "final", "2026-07-18T16:18:00.000Z", "demo_sample:11", "Robert & Elaine Hsu", "Roof slopes with hail impacts", "image/jpeg"),
            (13, "cc:402", "ACORD017_ProofOfLoss_signed.pdf", "proof_of_loss", "final", "2026-07-19T11:00:00.000Z", "demo_sample:11", "Robert & Elaine Hsu", "Signed proof of loss", "application/pdf"),
            (14, "cc:403", "IMG_2441_north_roof.jpg", "photo", "draft", "2026-07-18T16:12:00.000Z", "demo_sample:11", "Thomas Beaumont", "North roof slope, hail strikes at test square 2", "image/jpeg"),
            (15, "cc:403", "IMG_2442_front.jpg", "photo", "final", "2026-07-18T16:15:00.000Z", "demo_sample:11", "Thomas Beaumont", "Front elevation", "image/jpeg"),
            (16, "cc:403", "IMG_2443_rear.jpg", "photo", "final", "2026-07-18T16:19:00.000Z", "demo_sample:11", "Thomas Beaumont", "Rear elevation", "image/jpeg"),
            (17, "cc:403", "IMG_2444_left.jpg", "photo", "final", "2026-07-18T16:22:00.000Z", "demo_sample:11", "Thomas Beaumont", "Left elevation with siding damage", "image/jpeg"),
            (18, "cc:403", "IMG_2445_roof.jpg", "photo", "final", "2026-07-18T16:26:00.000Z", "demo_sample:11", "Thomas Beaumont", "Roof slopes overview", "image/jpeg"),
            (19, "cc:404", "IMG_2461_front.jpg", "photo", "final", "2026-07-18T17:05:00.000Z", "demo_sample:12", "Yolanda Castillo", "Front elevation", "image/jpeg"),
            (20, "cc:404", "IMG_2462_rear.jpg", "photo", "final", "2026-07-18T17:08:00.000Z", "demo_sample:12", "Yolanda Castillo", "Rear elevation", "image/jpeg"),
            (21, "cc:404", "IMG_2463_left.jpg", "photo", "final", "2026-07-18T17:11:00.000Z", "demo_sample:12", "Yolanda Castillo", "Left elevation", "image/jpeg"),
            (22, "cc:404", "IMG_2464_right.jpg", "photo", "final", "2026-07-18T17:14:00.000Z", "demo_sample:12", "Yolanda Castillo", "Right elevation", "image/jpeg"),
            (23, "cc:404", "IMG_2465_roof.jpg", "photo", "final", "2026-07-18T17:17:00.000Z", "demo_sample:12", "Yolanda Castillo", "Roof slopes", "image/jpeg"),
            (24, "cc:404", "IMG_2466_fence.jpg", "photo", "final", "2026-07-18T17:21:00.000Z", "demo_sample:12", "Yolanda Castillo", "Damaged fence panels", "image/jpeg"),
            (25, "cc:404", "Authorization_To_Obtain_Records_signed.pdf", "signed_form", "draft", "2026-07-19T09:20:00.000Z", "demo_sample:12", "Yolanda Castillo", "Signed authorization to obtain records", "application/pdf"),
            (26, "cc:405", "IMG_2481_front.jpg", "photo", "final", "2026-07-18T18:05:00.000Z", "demo_sample:12", "Frank Lindqvist", "Front elevation", "image/jpeg"),
            (27, "cc:405", "IMG_2482_rear.jpg", "photo", "final", "2026-07-18T18:08:00.000Z", "demo_sample:12", "Frank Lindqvist", "Rear elevation", "image/jpeg"),
            (28, "cc:405", "IMG_2483_left.jpg", "photo", "final", "2026-07-18T18:11:00.000Z", "demo_sample:12", "Frank Lindqvist", "Left elevation", "image/jpeg"),
            (29, "cc:405", "IMG_2484_right.jpg", "photo", "final", "2026-07-18T18:14:00.000Z", "demo_sample:12", "Frank Lindqvist", "Right elevation", "image/jpeg"),
            (30, "cc:405", "IMG_2485_roof.jpg", "photo", "draft", "2026-07-18T18:18:00.000Z", "demo_sample:12", "Frank Lindqvist", "Roof slopes, hail strikes at test square 3", "image/jpeg"),
            (31, "cc:406", "IMG_2501_front.jpg", "photo", "final", "2026-07-19T09:05:00.000Z", "demo_sample:12", "Anita Sharma", "Front elevation", "image/jpeg"),
            (32, "cc:406", "IMG_2502_rear.jpg", "photo", "final", "2026-07-19T09:08:00.000Z", "demo_sample:12", "Anita Sharma", "Rear elevation", "image/jpeg"),
            (33, "cc:406", "IMG_2503_left.jpg", "photo", "final", "2026-07-19T09:11:00.000Z", "demo_sample:12", "Anita Sharma", "Left elevation", "image/jpeg"),
            (34, "cc:406", "IMG_2504_right.jpg", "photo", "final", "2026-07-19T09:14:00.000Z", "demo_sample:12", "Anita Sharma", "Right elevation", "image/jpeg"),
            (35, "cc:406", "IMG_2505_roof.jpg", "photo", "final", "2026-07-19T09:17:00.000Z", "demo_sample:12", "Anita Sharma", "Roof slopes with hail strikes", "image/jpeg"),
            (36, "cc:406", "IMG_2506_roof_closeup.jpg", "photo", "final", "2026-07-19T09:20:00.000Z", "demo_sample:12", "Anita Sharma", "Close-up of hail strikes near skylight", "image/jpeg"),
            (37, "cc:406", "IMG_2507_skylight.jpg", "estimate", "final", "2026-07-19T09:23:00.000Z", "demo_sample:12", "Anita Sharma", "Skylight damage (mis-typed; should be photo)", "image/jpeg"),
            (38, "cc:407", "IMG_2521_front.jpg", "photo", "final", "2026-07-19T10:05:00.000Z", "demo_sample:13", "Dwayne Carter", "Front elevation", "image/jpeg"),
            (39, "cc:407", "IMG_2522_rear.jpg", "photo", "final", "2026-07-19T10:08:00.000Z", "demo_sample:13", "Dwayne Carter", "Rear elevation", "image/jpeg"),
            (40, "cc:407", "IMG_2523_left.jpg", "photo", "final", "2026-07-19T10:11:00.000Z", "demo_sample:13", "Dwayne Carter", "Left elevation", "image/jpeg"),
            (41, "cc:407", "IMG_2524_right.jpg", "photo", "final", "2026-07-19T10:14:00.000Z", "demo_sample:13", "Dwayne Carter", "Right elevation", "image/jpeg"),
            (42, "cc:407", "IMG_2525_roof.jpg", "photo", "final", "2026-07-19T10:18:00.000Z", "demo_sample:13", "Dwayne Carter", "Roof slopes", "image/jpeg"),
            (43, "cc:407", "ACORD017_ProofOfLoss_signed.pdf", "proof_of_loss", "final", "2026-07-19T11:30:00.000Z", "demo_sample:13", "Dwayne Carter", "Signed proof of loss", "application/pdf"),
            (44, "cc:408", "IMG_2541_front.jpg", "photo", "final", "2026-07-19T12:05:00.000Z", "demo_sample:13", "Lucia Fernandez", "Front elevation", "image/jpeg"),
            (45, "cc:408", "IMG_2542_rear.jpg", "photo", "final", "2026-07-19T12:08:00.000Z", "demo_sample:13", "Lucia Fernandez", "Rear elevation", "image/jpeg"),
            (46, "cc:408", "IMG_2543_left.jpg", "photo", "final", "2026-07-19T12:11:00.000Z", "demo_sample:13", "Lucia Fernandez", "Left elevation", "image/jpeg"),
            (47, "cc:408", "IMG_2544_right.jpg", "photo", "final", "2026-07-19T12:14:00.000Z", "demo_sample:13", "Lucia Fernandez", "Right elevation", "image/jpeg"),
            (48, "cc:408", "IMG_2545_roof.jpg", "photo", "final", "2026-07-19T12:18:00.000Z", "demo_sample:13", "Lucia Fernandez", "Roof slopes with window damage", "image/jpeg"),
            (49, "cc:408", "ACORD017_ProofOfLoss_signed.pdf", "proof_of_loss", "final", "2026-07-19T13:00:00.000Z", "demo_sample:13", "Lucia Fernandez", "Signed proof of loss", "application/pdf"),
            (50, "cc:409", "IMG_2561_front.jpg", "photo", "final", "2026-07-19T14:05:00.000Z", "demo_sample:13", "Samuel Okonkwo", "Front elevation", "image/jpeg"),
            (51, "cc:409", "IMG_2562_rear.jpg", "photo", "final", "2026-07-19T14:08:00.000Z", "demo_sample:13", "Samuel Okonkwo", "Rear elevation", "image/jpeg"),
            (52, "cc:409", "IMG_2563_left.jpg", "photo", "final", "2026-07-19T14:11:00.000Z", "demo_sample:13", "Samuel Okonkwo", "Left elevation", "image/jpeg"),
            (53, "cc:409", "IMG_2564_right.jpg", "photo", "final", "2026-07-19T14:14:00.000Z", "demo_sample:13", "Samuel Okonkwo", "Right elevation", "image/jpeg"),
            (54, "cc:409", "IMG_2565_roof.jpg", "photo", "final", "2026-07-19T14:18:00.000Z", "demo_sample:13", "Samuel Okonkwo", "Roof slopes with hail strikes", "image/jpeg"),
            (55, "cc:410", "IMG_2581_front.jpg", "photo", "final", "2026-07-19T15:05:00.000Z", "demo_sample:14", "Karen O'Dell", "Front elevation", "image/jpeg"),
            (56, "cc:410", "IMG_2582_rear.jpg", "photo", "final", "2026-07-19T15:08:00.000Z", "demo_sample:14", "Karen O'Dell", "Rear elevation", "image/jpeg"),
            (57, "cc:410", "IMG_2583_left.jpg", "photo", "final", "2026-07-19T15:11:00.000Z", "demo_sample:14", "Karen O'Dell", "Left elevation", "image/jpeg"),
            (58, "cc:410", "IMG_2584_roof.jpg", "photo", "final", "2026-07-19T15:15:00.000Z", "demo_sample:14", "Karen O'Dell", "Roof slopes with hail strikes", "image/jpeg"),
        ]
        for row in doc_rows:
            (num, claim_id, name, type_code, status_code, uploaded_date, uploaded_by, author, description, mime_type) = row
            doc_id = f"doc:11-{num:02d}"
            content_b64 = base64.b64encode(f"{name}|{doc_id}".encode("utf-8")).decode("ascii")
            self.config.documents[doc_id] = Document(
                id=doc_id,
                claim_id=claim_id,
                name=name,
                description=description,
                type=CodeName(code=type_code, name=self._typelist_name("DocumentType", type_code)),
                status=CodeName(code=status_code, name=self._typelist_name("DocumentStatusType", status_code)),
                author=author,
                mime_type=mime_type,
                content=content_b64,
                doc_uid=None,
                pending_doc_uid=None,
                dms=False,
                visibility="public",
                uploaded_date=uploaded_date,
                uploaded_by=self.config.users[uploaded_by],
                size_bytes=len(base64.b64decode(content_b64)),
            )

        note_rows = [
            # num, claim_id, body, subject, created_time, author
            (101, "cc:401", "Initial intake call completed; insured will send signed ACORD.", "Initial intake call", "2026-07-15T18:30:00.000Z", "demo_sample:11"),
            (102, "cc:401", "Field inspection completed; documented 6 roof slopes. Insured signed proof of loss.", "Field inspection", "2026-07-18T17:00:00.000Z", "demo_sample:11"),
            (103, "cc:402", "Initial intake call completed; insured will provide signed ACORD.", "Initial intake call", "2026-07-15T19:30:00.000Z", "demo_sample:11"),
            (104, "cc:402", "Field inspection completed; photographed all elevations.", "Field inspection", "2026-07-18T17:30:00.000Z", "demo_sample:11"),
            (105, "cc:403", "Initial intake call completed; insured reported hail strikes on roof.", "Initial intake call", "2026-07-15T21:00:00.000Z", "demo_sample:11"),
            (106, "cc:404", "Initial intake call completed; insured will sign authorization to obtain records.", "Initial intake call", "2026-07-16T15:40:00.000Z", "demo_sample:12"),
            (107, "cc:405", "Initial intake call completed; insured will send signed ACORD.", "Initial intake call", "2026-07-16T16:55:00.000Z", "demo_sample:12"),
            (108, "cc:406", "Initial intake call completed; insured noted skylight damage.", "Initial intake call", "2026-07-16T18:15:00.000Z", "demo_sample:12"),
            (109, "cc:407", "Initial intake call completed; insured will send signed ACORD.", "Initial intake call", "2026-07-16T19:30:00.000Z", "demo_sample:13"),
            (110, "cc:407", "Field inspection completed; garage roof heavily impacted.", "Field inspection", "2026-07-19T11:00:00.000Z", "demo_sample:13"),
            (111, "cc:408", "Initial intake call completed; insured will send signed ACORD.", "Initial intake call", "2026-07-17T14:40:00.000Z", "demo_sample:13"),
            (112, "cc:409", "Initial intake call completed; insured reported roof and west elevation damage.", "Initial intake call", "2026-07-17T16:00:00.000Z", "demo_sample:13"),
            (113, "cc:410", "Initial intake call completed; insured will send signed ACORD.", "Initial intake call", "2026-07-17T17:45:00.000Z", "demo_sample:14"),
        ]
        for (num, claim_id, body, subject, created_time, author) in note_rows:
            note_id = f"cc:{num}"
            self.config.notes[note_id] = Note(
                id=note_id,
                claim_id=claim_id,
                body=body,
                subject=subject,
                topic=CodeName(code="general", name=self._typelist_name("NoteTopicType", "general")),
                confidential=False,
                security_type=CodeName(code="public", name=self._typelist_name("NoteSecurityType", "public")),
                related_to=None,
                author=self.config.users[author],
                created_time=created_time,
                updated_time=created_time,
            )

        self.config.next_document_id = 59
        self.config.next_note_id = 114

    def _build_typelists(self) -> Dict[str, List[TypelistEntry]]:
        """Return the fixed Guidewire typelists used by this workspace."""
        def entry(code, name, description, sort_order):
            return TypelistEntry(code=code, name=name, description=description, priority=-1,
                                 sortOrder=sort_order, retired=False)

        return {
            "DocumentType": [
                entry("photo", "Field Photo", "Photograph taken during the field inspection", 1),
                entry("signed_form", "Signed Form", "Signed form returned by the insured or a vendor", 2),
                entry("proof_of_loss", "Proof of Loss", "ACORD 017 proof of loss", 3),
                entry("authorization", "Authorization", "Signed authorization to obtain records", 4),
                entry("estimate", "Estimate", "Repair estimate from a contractor or vendor", 5),
                entry("correspondence", "Correspondence", "General correspondence", 6),
                entry("letter_received", "Letter Received", "Letter received from the insured or a vendor", 7),
                entry("report", "Report", "Inspection or investigation report", 8),
                entry("form", "Form", "General insurance form", 9),
                entry("application", "Application", "Insurance application", 10),
                entry("policy", "Policy", "Policy document", 11),
                entry("misc", "Miscellaneous", "Miscellaneous document", 12),
            ],
            "DocumentStatusType": [
                entry("draft", "Draft", "Document is not yet final", 1),
                entry("final", "Final", "Document is final", 2),
            ],
            "NoteTopicType": [
                entry("general", "General", "General file note", 1),
                entry("coverage", "Coverage", "Coverage discussion or decision", 2),
                entry("investigation", "Investigation", "Investigation activity", 3),
                entry("phone", "Phone", "Phone conversation", 4),
                entry("litigation", "Litigation", "Litigation-related note", 5),
                entry("subrogation", "Subrogation", "Subrogation activity", 6),
                entry("policy", "Policy", "Policy-related note", 7),
                entry("other", "Other", "Other note", 8),
            ],
            "NoteSecurityType": [
                entry("public", "Public", "Visible to all users", 1),
                entry("private", "Private", "Visible to the author's group", 2),
                entry("internal", "Internal", "Internal visibility", 3),
                entry("confidential", "Confidential", "Confidential visibility", 4),
            ],
            "LossType": [
                entry("property", "Property", "Property loss", 1),
                entry("auto", "Auto", "Auto loss", 2),
                entry("liability", "Liability", "Liability loss", 3),
                entry("workers_comp", "Workers Comp", "Workers compensation loss", 4),
            ],
            "LossCause": [
                entry("windhail", "Wind and Hail", "Wind and hail", 1),
                entry("hail", "Hail", "Hail", 2),
                entry("wind", "Wind", "Wind", 3),
                entry("fire", "Fire", "Fire", 4),
                entry("water", "Water", "Water", 5),
                entry("lightning", "Lightning", "Lightning", 6),
                entry("vandalism", "Vandalism", "Vandalism", 7),
                entry("theft", "Theft", "Theft", 8),
                entry("flood", "Flood", "Flood", 9),
                entry("collapse", "Collapse", "Collapse", 10),
                entry("smoke", "Smoke", "Smoke", 11),
                entry("explosion", "Explosion", "Explosion", 12),
            ],
            "ClaimStatus": [
                entry("draft", "Draft", "Draft claim", 1),
                entry("open", "Open", "Open claim", 2),
                entry("closed", "Closed", "Closed claim", 3),
                entry("reopened", "Reopened", "Reopened claim", 4),
            ],
            "PolicyType": [
                entry("HO3", "Special Form", "Special Form homeowners policy", 1),
                entry("HO4", "Contents Broad Form", "Contents Broad Form renters policy", 2),
                entry("HO6", "Unit-Owners Form", "Unit-Owners Form condominium policy", 3),
                entry("DP3", "Dwelling Fire Special Form", "Dwelling Fire Special Form", 4),
            ],
            "PolicyStatus": [
                entry("active", "Active", "Policy is active", 1),
                entry("cancelled", "Cancelled", "Policy is cancelled", 2),
                entry("expired", "Expired", "Policy is expired", 3),
            ],
        }

    def _expiration(self, effective_date: str) -> str:
        """One-year expiration from an effective date, e.g. 2025-08-01 -> 2026-08-01."""
        d = date.fromisoformat(effective_date)
        exp = d.replace(year=d.year + 1)
        return exp.isoformat()

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _typelist_name(self, typelist: str, code: str) -> str:
        for entry in self.config.typelists.get(typelist, []):
            if entry.code == code:
                return entry.name
        return code

    def _valid_code(self, typelist: str, code: str) -> bool:
        return any(entry.code == code for entry in self.config.typelists.get(typelist, []))

    def _valid_date(self, value: Optional[str]) -> bool:
        if not isinstance(value, str):
            return False
        try:
            date.fromisoformat(value)
        except ValueError:
            return False
        return True

    def _resolve_claim(self, claim_id: Optional[str]):
        """Resolve a claim by resource id (cc:N) or public claim number."""
        if claim_id is None or not isinstance(claim_id, str):
            return None
        claim = self.config.claims.get(claim_id)
        if claim is not None:
            return claim
        for candidate in self.config.claims.values():
            if candidate.claim_number == claim_id:
                return candidate
        return None

    def _now(self) -> str:
        """Deterministic workspace timestamp; advances 15 minutes per successful mutation."""
        offset = self.config.clock_minutes
        self.config.clock_minutes += 15
        ts = datetime(2026, 7, 20, 0, 0, 0) + timedelta(minutes=offset)
        return ts.strftime("%Y-%m-%dT%H:%M:%S.000Z")

    # ------------------------------------------------------------------
    # Serializers
    # ------------------------------------------------------------------

    def _claim_to_dict(self, claim: Claim) -> dict:
        return {
            "id": claim.id,
            "claimNumber": claim.claim_number,
            "status": claim.status,
            "lossType": claim.loss_type,
            "lossCause": claim.loss_cause,
            "lossDate": claim.loss_date,
            "lossDescription": claim.loss_description,
            "reportedDate": claim.reported_date,
            "policyNumber": claim.policy_number,
            "insured": {"id": claim.insured.id, "displayName": claim.insured.display_name},
            "claimant": None if claim.claimant is None else {
                "id": claim.claimant.id, "displayName": claim.claimant.display_name
            },
            "assignedAdjuster": {"id": claim.assigned_adjuster.id, "displayName": claim.assigned_adjuster.display_name},
            "assignedGroup": claim.assigned_group,
            "lossLocation": {
                "address_line1": claim.loss_location.address_line1,
                "address_line2": claim.loss_location.address_line2,
                "city": claim.loss_location.city,
                "state": claim.loss_location.state,
                "postal_code": claim.loss_location.postal_code,
                "country": claim.loss_location.country,
            },
            "totalIncurred": claim.total_incurred,
            "totalPaid": claim.total_paid,
            "flagged": claim.flagged,
            "createdDate": claim.created_date,
            "closedDate": claim.closed_date,
            "exposures": claim.exposures,
        }

    def _document_to_dict(self, doc: Document, include_content: bool = False) -> dict:
        data = {
            "id": doc.id,
            "claim_id": doc.claim_id,
            "name": doc.name,
            "description": doc.description,
            "type": {"code": doc.type.code, "name": doc.type.name},
            "status": {"code": doc.status.code, "name": doc.status.name},
            "author": doc.author,
            "mime_type": doc.mime_type,
            "content": None,
            "doc_uid": doc.doc_uid,
            "pending_doc_uid": doc.pending_doc_uid,
            "dms": doc.dms,
            "visibility": doc.visibility,
            "uploaded_date": doc.uploaded_date,
            "uploaded_by": {"id": doc.uploaded_by.id, "displayName": doc.uploaded_by.display_name},
            "size_bytes": doc.size_bytes,
        }
        if include_content and doc.content is not None:
            data["content"] = doc.content
        return data

    def _document_summary(self, doc: Document) -> dict:
        return {
            "id": doc.id,
            "claim_id": doc.claim_id,
            "name": doc.name,
            "type": {"code": doc.type.code, "name": doc.type.name},
            "status": {"code": doc.status.code, "name": doc.status.name},
            "visibility": doc.visibility,
            "uploaded_date": doc.uploaded_date,
            "uploaded_by": {"id": doc.uploaded_by.id, "displayName": doc.uploaded_by.display_name},
        }

    def _note_summary(self, note: Note, include_body: bool = False) -> dict:
        data = {
            "id": note.id,
            "claim_id": note.claim_id,
            "subject": note.subject,
            "topic": {"code": note.topic.code, "name": note.topic.name},
            "confidential": note.confidential,
            "security_type": None if note.security_type is None else {
                "code": note.security_type.code, "name": note.security_type.name
            },
            "author": {"id": note.author.id, "displayName": note.author.display_name},
            "created_time": note.created_time,
            "updated_time": note.updated_time,
        }
        if include_body:
            data["body"] = note.body
        return data

    def _note_full(self, note: Note) -> dict:
        data = self._note_summary(note, include_body=True)
        data["related_to"] = note.related_to
        return data

    def _policy_to_dict(self, policy: Policy) -> dict:
        return {
            "id": policy.id,
            "claim_id": policy.claim_id,
            "policyNumber": policy.policy_number,
            "policyType": {"code": policy.policy_type.code, "name": policy.policy_type.name},
            "policyStatus": {"code": policy.policy_status.code, "name": policy.policy_status.name},
            "insured": {"id": policy.insured.id, "displayName": policy.insured.display_name},
            "effectiveDate": policy.effective_date,
            "expirationDate": policy.expiration_date,
            "coverages": [
                {
                    "name": cov.name,
                    "type": {"code": cov.type.code, "name": cov.type.name},
                    "limit": cov.limit,
                    "deductible": cov.deductible,
                }
                for cov in policy.coverages
            ],
        }

    def _search_attributes(self, claim: Claim) -> dict:
        if claim.claimant is not None:
            claimants = [claim.claimant.display_name]
        else:
            claimants = [claim.insured.display_name]
        return {
            "adjusterName": claim.assigned_adjuster.display_name,
            "assignedGroup": claim.assigned_group,
            "claimId": claim.id,
            "claimNumber": claim.claim_number,
            "claimants": claimants,
            "flagged": claim.flagged,
            "futurePayments": {"amount": "0.00", "currency": "usd"},
            "insuredName": claim.insured.display_name,
            "lossDate": claim.loss_date + "T00:00:00.000Z",
            "lossCause": {"code": claim.loss_cause, "name": self._typelist_name("LossCause", claim.loss_cause)},
            "paid": {"amount": "0.00", "currency": "usd"},
            "policyNumber": claim.policy_number,
            "remainingReserves": {"amount": "0.00", "currency": "usd"},
            "status": {"code": claim.status.lower(), "name": self._typelist_name("ClaimStatus", claim.status.lower())},
        }

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def list_claims(self, loss_date_from: Optional[str] = None, loss_date_to: Optional[str] = None,
                    reported_date_from: Optional[str] = None, reported_date_to: Optional[str] = None,
                    status: Optional[str] = None, group: Optional[str] = None,
                    adjuster: Optional[str] = None, flagged: Optional[bool] = None,
                    page_size: int = 25, page_number: int = 1) -> dict:
        """List paginated claim summaries, optionally filtered.

        Args:
            loss_date_from: Inclusive lower bound on loss_date, YYYY-MM-DD.
            loss_date_to: Inclusive upper bound on loss_date, YYYY-MM-DD.
            reported_date_from: Inclusive lower bound on reported_date, YYYY-MM-DD.
            reported_date_to: Inclusive upper bound on reported_date, YYYY-MM-DD.
            status: Lower-case ClaimStatus code filter, e.g. open.
            group: Exact assigned-group filter, e.g. CAT-CO-HAIL.
            adjuster: Assigned adjuster user resource id filter.
            flagged: Whether to filter only flagged claims.
            page_size: Number of summaries per page.
            page_number: One-based page number.

        Returns:
            A dict with data (claim summaries) and meta pagination totals.
        """
        for label, value in (("loss_date_from", loss_date_from), ("loss_date_to", loss_date_to),
                             ("reported_date_from", reported_date_from), ("reported_date_to", reported_date_to)):
            if value is not None and not self._valid_date(value):
                return {"status": 400, "errorCode": "INVALID_FILTER",
                        "userMessage": "An invalid filter or pagination value was specified"}
        if status is not None and not self._valid_code("ClaimStatus", status):
            return {"status": 400, "errorCode": "INVALID_FILTER",
                    "userMessage": "An invalid filter or pagination value was specified"}
        if adjuster is not None and (not isinstance(adjuster, str) or adjuster not in self.config.users):
            return {"status": 400, "errorCode": "INVALID_FILTER",
                    "userMessage": "An invalid filter or pagination value was specified"}
        if group is not None and not isinstance(group, str):
            return {"status": 400, "errorCode": "INVALID_FILTER",
                    "userMessage": "An invalid filter or pagination value was specified"}
        if not isinstance(page_size, int) or page_size < 1 or not isinstance(page_number, int) or page_number < 1:
            return {"status": 400, "errorCode": "INVALID_FILTER",
                    "userMessage": "An invalid filter or pagination value was specified"}
        if flagged is not None and not isinstance(flagged, bool):
            return {"status": 400, "errorCode": "INVALID_FILTER",
                    "userMessage": "An invalid filter or pagination value was specified"}

        claims = list(self.config.claims.values())
        if loss_date_from is not None:
            claims = [c for c in claims if c.loss_date >= loss_date_from]
        if loss_date_to is not None:
            claims = [c for c in claims if c.loss_date <= loss_date_to]
        if reported_date_from is not None:
            claims = [c for c in claims if c.reported_date[:10] >= reported_date_from]
        if reported_date_to is not None:
            claims = [c for c in claims if c.reported_date[:10] <= reported_date_to]
        if status is not None:
            claims = [c for c in claims if c.status.lower() == status.lower()]
        if group is not None:
            claims = [c for c in claims if c.assigned_group == group]
        if adjuster is not None:
            claims = [c for c in claims if c.assigned_adjuster.id == adjuster]
        if flagged is not None:
            claims = [c for c in claims if c.flagged == flagged]

        claims.sort(key=lambda c: c.claim_number)
        total = len(claims)
        start = (page_number - 1) * page_size
        end = start + page_size
        page = claims[start:end]

        data = [
            {
                "id": c.id,
                "claimNumber": c.claim_number,
                "status": c.status,
                "lossDate": c.loss_date,
                "lossCause": {"code": c.loss_cause, "name": self._typelist_name("LossCause", c.loss_cause)},
                "insuredName": c.insured.display_name,
                "policyNumber": c.policy_number,
                "assignedAdjuster": {"id": c.assigned_adjuster.id, "displayName": c.assigned_adjuster.display_name},
                "flagged": c.flagged,
            }
            for c in page
        ]
        return {"data": data, "meta": {"total": total, "page_size": page_size, "page_number": page_number}}

    @tool
    def search_claims(self, claim_number: Optional[str] = None, policy_number: Optional[str] = None,
                      first_name: Optional[str] = None, last_name: Optional[str] = None,
                      company_name: Optional[str] = None, loss_date_from: Optional[str] = None,
                      loss_date_to: Optional[str] = None, name_search_type: str = "claimant") -> dict:
        """Search claims by claim number, policy number, contact name, or loss date.

        Args:
            claim_number: Exact claim number, e.g. 035-26-000401.
            policy_number: Exact policy number on the claim.
            first_name: Contact first name; requires last_name.
            last_name: Contact last name; requires first_name.
            company_name: Company contact name; cannot combine with names.
            loss_date_from: Inclusive lower bound on loss_date, YYYY-MM-DD.
            loss_date_to: Inclusive upper bound on loss_date, YYYY-MM-DD.
            name_search_type: claimant, insured, addinsured, or any.

        Returns:
            The documented claim-search result shape with count and attributes.
        """
        provided = any(v is not None for v in (
            claim_number, policy_number, first_name, last_name, company_name, loss_date_from, loss_date_to))
        if not provided:
            return {
                "status": 400,
                "errorCode": "INVALID_SEARCH_CRITERIA",
                "userMessage": "Please specify Claim #, Policy #, any Contact field, Assigned To Group, Assigned To User, Created By, Cat #, VIN or License Plate",
            }
        if (first_name is None) != (last_name is None):
            return {"status": 400, "errorCode": "INVALID_SEARCH_CRITERIA",
                    "userMessage": "Please specify Claim #, Policy #, any Contact field, Assigned To Group, Assigned To User, Created By, Cat #, VIN or License Plate"}
        if company_name is not None and (first_name is not None or last_name is not None):
            return {"status": 400, "errorCode": "INVALID_SEARCH_CRITERIA",
                    "userMessage": "Please specify Claim #, Policy #, any Contact field, Assigned To Group, Assigned To User, Created By, Cat #, VIN or License Plate"}
        for label, value in (("claim_number", claim_number), ("policy_number", policy_number),
                             ("first_name", first_name), ("last_name", last_name),
                             ("company_name", company_name)):
            if value is not None and not isinstance(value, str):
                return {"status": 400, "errorCode": "INVALID_SEARCH_CRITERIA",
                        "userMessage": "Please specify Claim #, Policy #, any Contact field, Assigned To Group, Assigned To User, Created By, Cat #, VIN or License Plate"}
        if name_search_type not in ("claimant", "insured", "addinsured", "any"):
            return {"status": 400, "errorCode": "INVALID_SEARCH_CRITERIA",
                    "userMessage": "Please specify Claim #, Policy #, any Contact field, Assigned To Group, Assigned To User, Created By, Cat #, VIN or License Plate"}
        for value in (loss_date_from, loss_date_to):
            if value is not None and not self._valid_date(value):
                return {"status": 400, "errorCode": "INVALID_SEARCH_CRITERIA",
                        "userMessage": "Please specify Claim #, Policy #, any Contact field, Assigned To Group, Assigned To User, Created By, Cat #, VIN or License Plate"}

        claims = list(self.config.claims.values())
        if claim_number is not None:
            claims = [c for c in claims if c.claim_number == claim_number]
        if policy_number is not None:
            claims = [c for c in claims if c.policy_number == policy_number]
        if loss_date_from is not None:
            claims = [c for c in claims if c.loss_date >= loss_date_from]
        if loss_date_to is not None:
            claims = [c for c in claims if c.loss_date <= loss_date_to]

        if first_name is not None and last_name is not None:
            f = str(first_name).lower()
            l = str(last_name).lower()

            def contact_names(c):
                names = []
                if name_search_type in ("claimant", "any"):
                    names.append(c.insured.display_name if c.claimant is None else c.claimant.display_name)
                if name_search_type in ("insured", "any"):
                    names.append(c.insured.display_name)
                return names

            claims = [c for c in claims if any(f in n.lower() and l in n.lower() for n in contact_names(c))]

        if company_name is not None:
            # No seeded claim carries a company contact, so nothing matches.
            claims = []

        claims.sort(key=lambda c: c.claim_number)
        return {
            "count": len(claims),
            "data": [{"attributes": self._search_attributes(c)} for c in claims],
        }

    @tool
    def get_claim(self, claim_id: str) -> dict:
        """Inspect the full claim record for one claim.

        Args:
            claim_id: Claim resource id (cc:N) or public claim number.

        Returns:
            The full Claim object, or a 404 refusal.
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Claim not found"}
        return {"data": self._claim_to_dict(claim)}

    @tool
    def get_policy(self, claim_id: str) -> dict:
        """Get the policy behind a claim.

        Args:
            claim_id: Claim resource id (cc:N) or public claim number.

        Returns:
            The Policy object, or a 404 refusal.
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Claim not found"}
        policy = None
        for candidate in self.config.policies.values():
            if candidate.claim_id == claim.id:
                policy = candidate
                break
        if policy is None:
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Policy not found"}
        return {"data": self._policy_to_dict(policy)}

    @tool
    def list_documents(self, claim_id: str, type: Optional[str] = None, status: Optional[str] = None,
                       visibility: Optional[str] = None, uploaded_by: Optional[str] = None) -> dict:
        """List a claim's document summaries without content.

        Args:
            claim_id: Claim resource id (cc:N) or public claim number.
            type: DocumentType code filter, e.g. photo.
            status: DocumentStatusType code filter, e.g. final.
            visibility: Visibility filter: public or private.
            uploaded_by: Uploading user resource id filter.

        Returns:
            A dict with the document summary list, or a refusal.
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Claim not found"}
        if type is not None and not self._valid_code("DocumentType", type):
            return {"status": 400, "errorCode": "INVALID_CODE",
                    "userMessage": "An invalid document type or status code was specified"}
        if status is not None and not self._valid_code("DocumentStatusType", status):
            return {"status": 400, "errorCode": "INVALID_CODE",
                    "userMessage": "An invalid document type or status code was specified"}
        if visibility is not None and visibility not in ("public", "private"):
            return {"status": 400, "errorCode": "INVALID_CODE",
                    "userMessage": "An invalid document type or status code was specified"}
        if uploaded_by is not None and (not isinstance(uploaded_by, str) or uploaded_by not in self.config.users):
            return {"status": 400, "errorCode": "INVALID_CODE",
                    "userMessage": "An invalid filter value was specified"}

        docs = [d for d in self.config.documents.values() if d.claim_id == claim.id]
        if type is not None:
            docs = [d for d in docs if d.type.code == type]
        if status is not None:
            docs = [d for d in docs if d.status.code == status]
        if visibility is not None:
            docs = [d for d in docs if d.visibility == visibility]
        if uploaded_by is not None:
            docs = [d for d in docs if d.uploaded_by.id == uploaded_by]
        docs.sort(key=lambda d: d.id)
        return {"data": [self._document_summary(d) for d in docs]}

    @tool
    def get_document(self, claim_id: str, document_id: str, include_content: bool = False) -> dict:
        """Verify a single document in the claim file.

        Args:
            claim_id: Claim resource id (cc:N) or public claim number.
            document_id: Document resource id.
            include_content: Whether to return stored base64 content.

        Returns:
            The full Document, or a 404 refusal.
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Claim not found"}
        if not isinstance(document_id, str):
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Document not found"}
        doc = self.config.documents.get(document_id)
        if doc is None or doc.claim_id != claim.id:
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Document not found"}
        return {"data": self._document_to_dict(doc, include_content=include_content)}

    @tool
    def upload_document(self, claim_id: str, name: str, type: str, description: Optional[str] = None,
                        status: str = "draft", visibility: str = "public", content: Optional[str] = None,
                        mime_type: Optional[str] = None, doc_uid: Optional[str] = None,
                        pending_doc_uid: Optional[str] = None, dms: bool = False) -> dict:
        """File a field photo or signed form into a claim's file.

        Document names must be unique within a claim's file; uploading a document
        whose name already exists for the same claim is refused and leaves the
        claim file unchanged.

        Args:
            claim_id: Claim resource id (cc:N) or public claim number.
            name: Document file name.
            type: DocumentType code, e.g. photo or proof_of_loss.
            description: Optional free-text description.
            status: DocumentStatusType code; default draft.
            visibility: public or private; default public.
            content: Optional base64-encoded file content.
            mime_type: MIME type, required when content is provided.
            doc_uid: DMS identifier; mutually exclusive with pending_doc_uid and content.
            pending_doc_uid: Pending-storage identifier; cannot combine with dms=true or status=final.
            dms: DMS-managed flag.

        Returns:
            The created Document, or a refusal that leaves state unchanged.
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Claim not found"}
        name = name if isinstance(name, str) else ""
        if not name.strip():
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "Document name is required", "field": "name",
                    "userMessage": "Document name is required"}
        for other in self.config.documents.values():
            if other.claim_id == claim.id and other.name.lower() == name.strip().lower():
                return {"status": 409, "errorCode": "DUPLICATE_DOCUMENT_NAME",
                        "userMessage": "A document with this name already exists in the claim file"}
        if description is not None and not isinstance(description, str):
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "Description must be a string", "field": "description",
                    "userMessage": "Description must be a string"}
        type = type if isinstance(type, str) else ""
        if not self._valid_code("DocumentType", type):
            return {"status": 400, "errorCode": "INVALID_CODE", "userMessage": "Invalid document type code"}
        if status is not None and not isinstance(status, str):
            return {"status": 400, "errorCode": "INVALID_CODE", "userMessage": "Invalid document status code"}
        status = status if status else "draft"
        if not self._valid_code("DocumentStatusType", status):
            return {"status": 400, "errorCode": "INVALID_CODE", "userMessage": "Invalid document status code"}
        if visibility is not None and not isinstance(visibility, str):
            return {"status": 400, "errorCode": "INVALID_CODE", "userMessage": "Invalid visibility"}
        visibility = visibility if visibility else "public"
        if visibility not in ("public", "private"):
            return {"status": 400, "errorCode": "INVALID_CODE", "userMessage": "Invalid visibility"}

        has_content = content is not None and content != ""
        size_bytes = None
        if content is not None and content == "":
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "Content cannot be empty", "field": "content",
                    "userMessage": "Content cannot be empty"}
        if content is not None and not isinstance(content, str):
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "Content must be a base64 string", "field": "content",
                    "userMessage": "Content must be a base64 string"}
        if mime_type is not None and not has_content:
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "mimeType requires content", "field": "mimeType",
                    "userMessage": "mimeType requires content"}
        if has_content:
            if mime_type is None or mime_type not in self.config.allowed_mime_types:
                return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                        "message": "Unsupported MIME type", "field": "mimeType",
                        "userMessage": "Unsupported MIME type"}
            try:
                size_bytes = len(base64.b64decode(content))
            except Exception:
                return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                        "message": "Invalid base64 content", "field": "content",
                        "userMessage": "Invalid base64 content"}

        if doc_uid is not None and not isinstance(doc_uid, str):
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "doc_uid must be a string", "field": "docUid",
                    "userMessage": "doc_uid must be a string"}
        if pending_doc_uid is not None and not isinstance(pending_doc_uid, str):
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "pending_doc_uid must be a string", "field": "pendingDocUid",
                    "userMessage": "pending_doc_uid must be a string"}
        doc_uid = doc_uid if doc_uid != "" else None
        pending_doc_uid = pending_doc_uid if pending_doc_uid != "" else None

        if has_content and (doc_uid is not None or pending_doc_uid is not None):
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "Content cannot be combined with a document UID", "field": "content",
                    "userMessage": "Content cannot be combined with a document UID"}
        if doc_uid is not None and pending_doc_uid is not None:
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "doc_uid and pending_doc_uid are mutually exclusive", "field": "docUid",
                    "userMessage": "doc_uid and pending_doc_uid are mutually exclusive"}
        if pending_doc_uid is not None and dms:
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "pending_doc_uid cannot be combined with dms=true", "field": "pendingDocUid",
                    "userMessage": "pending_doc_uid cannot be combined with dms=true"}
        if pending_doc_uid is not None and status == "final":
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "A final document cannot have a pending_doc_uid", "field": "pendingDocUid",
                    "userMessage": "A final document cannot have a pending_doc_uid"}

        doc_id = f"doc:11-{self.config.next_document_id:02d}"
        self.config.next_document_id += 1
        doc = Document(
            id=doc_id,
            claim_id=claim.id,
            name=name,
            description=description,
            type=CodeName(code=type, name=self._typelist_name("DocumentType", type)),
            status=CodeName(code=status, name=self._typelist_name("DocumentStatusType", status)),
            author=claim.insured.display_name,
            mime_type=mime_type if has_content else None,
            content=content if has_content else None,
            doc_uid=doc_uid,
            pending_doc_uid=pending_doc_uid,
            dms=bool(dms),
            visibility=visibility,
            uploaded_date=self._now(),
            uploaded_by=claim.assigned_adjuster,
            size_bytes=size_bytes,
        )
        self.config.documents[doc_id] = doc
        return {"data": self._document_to_dict(doc, include_content=False)}

    @tool
    def update_document(self, claim_id: str, document_id: str, name: Optional[str] = None,
                        description: Optional[str] = None, type: Optional[str] = None,
                        status: Optional[str] = None, visibility: Optional[str] = None,
                        doc_uid: Optional[str] = None, pending_doc_uid: Optional[str] = None) -> dict:
        """Correct or finalize an existing document's metadata.

        Renaming a document to a name already used by another document in the same
        claim is refused and leaves the document unchanged.

        Args:
            claim_id: Claim resource id (cc:N) or public claim number.
            document_id: Document resource id to patch.
            name: Replacement document file name.
            description: Replacement description.
            type: Replacement DocumentType code.
            status: Replacement DocumentStatusType code; draft to final only.
            visibility: Replacement visibility: public or private.
            doc_uid: DMS identifier; mutually exclusive with pending_doc_uid.
            pending_doc_uid: Pending-storage identifier; cannot combine with status=final.

        Returns:
            The updated Document, or a refusal that leaves the document unchanged.
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Claim not found"}
        if not isinstance(document_id, str):
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Document not found"}
        doc = self.config.documents.get(document_id)
        if doc is None or doc.claim_id != claim.id:
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Document not found"}
        if type is not None and not self._valid_code("DocumentType", type):
            return {"status": 400, "errorCode": "INVALID_CODE", "userMessage": "Invalid document type code"}
        if status is not None and not self._valid_code("DocumentStatusType", status):
            return {"status": 400, "errorCode": "INVALID_CODE", "userMessage": "Invalid document status code"}
        if visibility is not None and visibility not in ("public", "private"):
            return {"status": 400, "errorCode": "INVALID_CODE", "userMessage": "Invalid visibility"}
        if description is not None and not isinstance(description, str):
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "Description must be a string", "field": "description",
                    "userMessage": "Description must be a string"}

        new_status = status if status is not None else doc.status.code
        if doc.status.code == "final" and new_status == "draft":
            return {"status": 422,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.OperationNotCurrentlyAllowedException",
                    "userMessage": "The operation is not currently allowed for this resource"}

        if name is not None:
            if not isinstance(name, str) or not name.strip():
                return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                        "message": "Document name is required", "field": "name",
                        "userMessage": "Document name is required"}
            target_name = name.strip()
            for other in self.config.documents.values():
                if other.claim_id == claim.id and other.id != doc.id and other.name.lower() == target_name.lower():
                    return {"status": 409, "errorCode": "DUPLICATE_DOCUMENT_NAME",
                            "userMessage": "A document with this name already exists in the claim file"}

        if doc_uid is not None and not isinstance(doc_uid, str):
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "doc_uid must be a string", "field": "docUid",
                    "userMessage": "doc_uid must be a string"}
        if pending_doc_uid is not None and not isinstance(pending_doc_uid, str):
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "pending_doc_uid must be a string", "field": "pendingDocUid",
                    "userMessage": "pending_doc_uid must be a string"}
        doc_uid = doc_uid if doc_uid != "" else None
        pending_doc_uid = pending_doc_uid if pending_doc_uid != "" else None
        eff_doc_uid = doc_uid if doc_uid is not None else doc.doc_uid
        eff_pending = pending_doc_uid if pending_doc_uid is not None else doc.pending_doc_uid

        if doc.content is not None and (eff_doc_uid is not None or eff_pending is not None):
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "Content-bearing documents cannot carry a document UID", "field": "content",
                    "userMessage": "Content-bearing documents cannot carry a document UID"}
        if eff_doc_uid is not None and eff_pending is not None:
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "doc_uid and pending_doc_uid are mutually exclusive", "field": "docUid",
                    "userMessage": "doc_uid and pending_doc_uid are mutually exclusive"}
        if eff_pending is not None and doc.dms:
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "pending_doc_uid cannot be combined with dms=true", "field": "pendingDocUid",
                    "userMessage": "pending_doc_uid cannot be combined with dms=true"}
        if eff_pending is not None and new_status == "final":
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "A final document cannot have a pending_doc_uid", "field": "pendingDocUid",
                    "userMessage": "A final document cannot have a pending_doc_uid"}

        if name is not None:
            doc.name = name
        if description is not None:
            doc.description = description
        if type is not None:
            doc.type = CodeName(code=type, name=self._typelist_name("DocumentType", type))
        if status is not None:
            doc.status = CodeName(code=status, name=self._typelist_name("DocumentStatusType", status))
        if visibility is not None:
            doc.visibility = visibility
        if doc_uid is not None:
            doc.doc_uid = doc_uid
        if pending_doc_uid is not None:
            doc.pending_doc_uid = pending_doc_uid

        return {"data": self._document_to_dict(doc, include_content=False)}

    @tool
    def list_notes(self, claim_id: str, include_body: bool = False, topic: Optional[str] = None,
                   author: Optional[str] = None) -> dict:
        """List a claim's file notes.

        Args:
            claim_id: Claim resource id (cc:N) or public claim number.
            include_body: Whether to include note bodies.
            topic: NoteTopicType code filter.
            author: Author user resource id filter.

        Returns:
            A dict with the note list, or a refusal.
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Claim not found"}
        if topic is not None and not self._valid_code("NoteTopicType", topic):
            return {"status": 400, "errorCode": "INVALID_CODE",
                    "userMessage": "An invalid note topic code was specified"}
        if author is not None and (not isinstance(author, str) or author not in self.config.users):
            return {"status": 400, "errorCode": "INVALID_CODE",
                    "userMessage": "An invalid filter value was specified"}
        notes = [n for n in self.config.notes.values() if n.claim_id == claim.id]
        if topic is not None:
            notes = [n for n in notes if n.topic.code == topic]
        if author is not None:
            notes = [n for n in notes if n.author.id == author]
        notes.sort(key=lambda n: n.id)
        return {"data": [self._note_summary(n, include_body=include_body) for n in notes]}

    @tool
    def get_note(self, claim_id: str, note_id: str) -> dict:
        """Read one note with its full body and metadata.

        Args:
            claim_id: Claim resource id (cc:N) or public claim number.
            note_id: Note resource id.

        Returns:
            The full Note, or a 404 refusal.
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Claim not found"}
        if not isinstance(note_id, str):
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Note not found"}
        note = self.config.notes.get(note_id)
        if note is None or note.claim_id != claim.id:
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Note not found"}
        return {"data": self._note_full(note)}

    @tool
    def create_note(self, claim_id: str, body: str, subject: Optional[str] = None,
                    topic: str = "general", confidential: bool = False,
                    security_type: Optional[str] = None, related_to: Optional[dict] = None) -> dict:
        """Write a file note on a claim.

        Args:
            claim_id: Claim resource id (cc:N) or public claim number.
            body: Required note text.
            subject: Optional subject line.
            topic: NoteTopicType code; default general.
            confidential: Confidential flag.
            security_type: NoteSecurityType code, e.g. public, private, internal, confidential.
            related_to: Optional child object reference {id, type}.

        Returns:
            The created Note, or a refusal that leaves state unchanged.
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Claim not found"}
        body = body if isinstance(body, str) else ""
        if not body.strip():
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "Note body is required", "field": "body",
                    "userMessage": "Note body is required"}
        if topic is not None and not isinstance(topic, str):
            return {"status": 400, "errorCode": "INVALID_CODE", "userMessage": "Invalid note topic or security type"}
        topic = topic if topic else "general"
        if not self._valid_code("NoteTopicType", topic):
            return {"status": 400, "errorCode": "INVALID_CODE", "userMessage": "Invalid note topic or security type"}
        if security_type is not None and (not isinstance(security_type, str) or not self._valid_code("NoteSecurityType", security_type)):
            return {"status": 400, "errorCode": "INVALID_CODE", "userMessage": "Invalid note topic or security type"}
        if subject is not None and not isinstance(subject, str):
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "Subject must be a string", "field": "subject",
                    "userMessage": "Subject must be a string"}
        if related_to is not None and (not isinstance(related_to, dict) or "id" not in related_to or "type" not in related_to):
            return {"status": 400, "errorCode": "INVALID_CODE", "userMessage": "Invalid related_to reference"}

        note_id = f"cc:{self.config.next_note_id}"
        self.config.next_note_id += 1
        now = self._now()
        note = Note(
            id=note_id,
            claim_id=claim.id,
            body=body,
            subject=subject,
            topic=CodeName(code=topic, name=self._typelist_name("NoteTopicType", topic)),
            confidential=bool(confidential),
            security_type=None if security_type is None else CodeName(
                code=security_type, name=self._typelist_name("NoteSecurityType", security_type)),
            related_to=None if related_to is None else {
                "id": str(related_to["id"]), "type": str(related_to["type"])
            },
            author=claim.assigned_adjuster,
            created_time=now,
            updated_time=now,
        )
        self.config.notes[note_id] = note
        return {"data": self._note_full(note)}

    @tool
    def update_note(self, claim_id: str, note_id: str, body: Optional[str] = None,
                    subject: Optional[str] = None, topic: Optional[str] = None,
                    confidential: Optional[bool] = None, security_type: Optional[str] = None) -> dict:
        """Correct an existing file note's metadata.

        Args:
            claim_id: Claim resource id (cc:N) or public claim number.
            note_id: Note resource id to patch.
            body: Replacement note body.
            subject: Replacement subject line.
            topic: Replacement NoteTopicType code.
            confidential: Replacement confidential flag.
            security_type: Replacement NoteSecurityType code.

        Returns:
            The updated Note, or a refusal that leaves the note unchanged.
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Claim not found"}
        if not isinstance(note_id, str):
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Note not found"}
        note = self.config.notes.get(note_id)
        if note is None or note.claim_id != claim.id:
            return {"status": 404,
                    "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                    "userMessage": "Note not found"}
        if topic is not None and not self._valid_code("NoteTopicType", topic):
            return {"status": 400, "errorCode": "INVALID_CODE", "userMessage": "Invalid note topic or security type"}
        if security_type is not None and not self._valid_code("NoteSecurityType", security_type):
            return {"status": 400, "errorCode": "INVALID_CODE", "userMessage": "Invalid note topic or security type"}
        if body is not None and (not isinstance(body, str) or not body.strip()):
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "Note body is required", "field": "body",
                    "userMessage": "Note body is required"}
        if subject is not None and not isinstance(subject, str):
            return {"status": 400, "errorCode": "DATA_INTEGRITY_VIOLATION",
                    "message": "Subject must be a string", "field": "subject",
                    "userMessage": "Subject must be a string"}

        changed = False
        if body is not None:
            if note.body != body:
                note.body = body
                changed = True
        if subject is not None:
            if note.subject != subject:
                note.subject = subject
                changed = True
        if topic is not None:
            if note.topic.code != topic:
                note.topic = CodeName(code=topic, name=self._typelist_name("NoteTopicType", topic))
                changed = True
        if confidential is not None:
            if note.confidential != bool(confidential):
                note.confidential = bool(confidential)
                changed = True
        if security_type is not None:
            if note.security_type is None or note.security_type.code != security_type:
                note.security_type = CodeName(code=security_type, name=self._typelist_name("NoteSecurityType", security_type))
                changed = True
        if changed:
            note.updated_time = self._now()
        return {"data": self._note_full(note)}

    @tool
    def get_typelist(self, typelist_name: str, include_retired: bool = False) -> dict:
        """Look up allowed codes and display names for a typelist.

        Args:
            typelist_name: Recognized Guidewire typelist name.
            include_retired: Whether to include retired entries.

        Returns:
            A dict with the typelist entries, or a 400 refusal.
        """
        if not isinstance(typelist_name, str):
            return {"status": 400, "errorCode": "INVALID_CODE", "userMessage": "Unknown typelist name"}
        entries = self.config.typelists.get(typelist_name)
        if entries is None:
            return {"status": 400, "errorCode": "INVALID_CODE", "userMessage": "Unknown typelist name"}
        filtered = [e for e in entries if include_retired or not e.retired]
        return {"data": [e.model_dump() for e in filtered]}

    @tool
    def get_file_readiness(self, claim_numbers: Optional[list] = None) -> dict:
        """Verify per-claim and batch file readiness.

        Args:
            claim_numbers: Optional list of claim resource ids or claim numbers to filter the summary.

        Returns:
            Per-claim photo/signed-form/note counts, readiness flags, and the batch summary.
        """
        if claim_numbers is None:
            claims = list(self.config.claims.values())
        else:
            if not isinstance(claim_numbers, (list, tuple)):
                return {"status": 400, "errorCode": "INVALID_FILTER",
                        "userMessage": "claim_numbers must be a list"}
            claims = []
            seen = set()
            for ref in claim_numbers:
                c = self._resolve_claim(ref)
                if c is not None and c.id not in seen:
                    seen.add(c.id)
                    claims.append(c)
        claims.sort(key=lambda c: c.claim_number)

        ready_count = 0
        per_claim = []
        for claim in claims:
            docs = [d for d in self.config.documents.values() if d.claim_id == claim.id]
            photos = [d for d in docs if d.type.code == "photo"]
            signed_forms = [d for d in docs if d.type.code in ("signed_form", "proof_of_loss", "authorization")]
            notes = [n for n in self.config.notes.values() if n.claim_id == claim.id]
            photos_final = sum(1 for d in photos if d.status.code == "final")
            photos_draft = sum(1 for d in photos if d.status.code == "draft")
            signed_final = sum(1 for d in signed_forms if d.status.code == "final")
            photos_ok = photos_final >= 1
            signed_forms_ok = signed_final >= 1
            notes_ok = len(notes) >= 1
            ready = photos_ok and signed_forms_ok and notes_ok
            if ready:
                ready_count += 1
            per_claim.append({
                "claim_id": claim.id,
                "claim_number": claim.claim_number,
                "insured": claim.insured.display_name,
                "photos": {"count": len(photos), "final": photos_final, "draft": photos_draft},
                "signed_forms": {"count": len(signed_forms), "final": signed_final},
                "notes": {"count": len(notes)},
                "readiness": {
                    "photos_ok": photos_ok,
                    "signed_forms_ok": signed_forms_ok,
                    "notes_ok": notes_ok,
                    "ready": ready,
                },
            })

        return {
            "workspace_date": self.config.workspace_date,
            "batch": {
                "total_claims": len(claims),
                "ready": ready_count,
                "not_ready": len(claims) - ready_count,
            },
            "claims": per_claim,
        }


TOOL_CLASS = CatClaimsFileOrganizer
