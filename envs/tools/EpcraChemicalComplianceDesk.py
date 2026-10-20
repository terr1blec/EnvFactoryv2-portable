"""EPCRA/SARA Title III chemical compliance desk.

One manufacturing facility: chemical inventory ledger, §302 planning notices,
§304/CERCLA §103 emergency release notification with immediate telephonic and
30-day written follow-up, annual Tier II (§312) and TRI Form R (§313) reporting,
and a derived compliance deadline inventory.
"""
from datetime import date, datetime, timedelta
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------


class PolicyWindows(BaseModel):
    tier2_due: str = Field(default="*-03-01", description="Tier II due pattern")
    form_r_due: str = Field(default="*-07-01", description="Form R due pattern")
    section302_notice_days: int = Field(default=60, ge=0, description="Days for §302 notice")
    release_followup_days: int = Field(default=30, ge=1, description="Days for written follow-up")
    record_retention_years: int = Field(default=3, ge=1, description="Record retention years")


class FacilityProfile(BaseModel):
    facility_id: str = Field(..., description="Facility identifier")
    facility_name: str = Field(..., description="Display name")
    tri_facility_id: str = Field(..., description="EPA TRI facility id")
    naics: int = Field(..., ge=0, description="NAICS code")
    sic: int = Field(..., ge=0, description="SIC code")
    state: str = Field(..., description="Two-letter state")
    county: str = Field(..., description="County")
    epa_region: int = Field(..., ge=1, le=10, description="EPA region")
    full_time_employees: int = Field(..., ge=0, description="FTE count")
    serc_name: str = Field(..., description="SERC name")
    serc_contact: str = Field(default="", description="SERC contact")
    lepc_name: str = Field(..., description="LEPC name")
    lepc_contact: str = Field(default="", description="LEPC contact")
    fire_department: str = Field(..., description="Fire department")
    nrc_phone: str = Field(default="1-800-424-8802", description="NRC phone")
    today: str = Field(default="2026-03-10", description="Simulated clock date (YYYY-MM-DD)")
    policy_windows: PolicyWindows = Field(default=PolicyWindows(), description="Due-date policy")


class StorageLocation(BaseModel):
    storage_type: Literal["ABOVE_GROUND_TANK", "BELOW_GROUND_TANK", "DRUM", "CYLINDER", "BAG", "SILO", "PROCESS_VESSEL", "RAILCAR"] = Field(..., description="Storage container type")
    pressure: Literal["ambient", "high"] = Field(default="ambient", description="Pressure class")
    temp_class: Literal["ambient", "high"] = Field(default="ambient", description="Temp class")


class ChemicalReference(BaseModel):
    cas_number: str = Field(..., description="CAS Registry Number")
    chemical_name: str = Field(..., description="Chemical name")
    is_ehs: bool = Field(default=False, description="On EPCRA EHS list")
    ehs_tpq_lb: Optional[int] = Field(default=None, ge=0, description="EHS TPQ in lb")
    is_cercla_hazardous: bool = Field(default=False, description="On CERCLA hazardous list")
    cercla_rq_lb: Optional[int] = Field(default=None, ge=0, description="CERCLA RQ in lb")
    is_tri_listed: bool = Field(default=False, description="On TRI list")
    tri_threshold_type: Literal["standard", "pbt_low", "pbt_very_low"] = Field(default="standard", description="TRI threshold type")
    tri_manufacture_process_lb: int = Field(default=25000, ge=0, description="Manufacture/process threshold lb")
    tri_otherwise_use_lb: int = Field(default=10000, ge=0, description="Otherwise-use threshold lb")
    de_minimis_pct: float = Field(default=1.0, ge=0, description="De minimis percent")
    physical_state: Literal["solid", "liquid", "gas"] = Field(default="liquid", description="Physical state")
    hazard_classes: List[Literal["FIRE", "SUDDEN_RELEASE_PRESSURE", "REACTIVE", "SUDDEN_RELEASE", "ACUTE_HEALTH", "CHRONIC_HEALTH"]] = Field(default=[], description="Hazard classes")


class FacilityChemical(BaseModel):
    cas_number: str = Field(..., description="CAS")
    chemical_name: str = Field(..., description="Chemical name")
    max_amount_lb: int = Field(..., ge=0, description="Max onsite at any one time (lb)")
    average_daily_amount_lb: float = Field(default=0.0, ge=0, description="Average daily amount (lb)")
    days_on_site: int = Field(default=0, ge=0, description="Days on site during year")
    storage_locations: List[StorageLocation] = Field(default=[], description="Storage containers")
    added_date: str = Field(..., description="Date added")
    removed_date: Optional[str] = Field(default=None, description="Date removed")
    status: Literal["ACTIVE", "REMOVED"] = Field(default="ACTIVE", description="Status")
    planning_threshold_reached: bool = Field(default=False, description="§302 planning threshold reached")
    planning_notification_date: Optional[str] = Field(default=None, description="§302 notice date")
    emergency_coordinator: Optional[str] = Field(default=None, description="Emergency coordinator")
    tier2_reportable: bool = Field(default=False, description="Tier II reportable")
    last_tier2_year: Optional[int] = Field(default=None, description="Last Tier II filing year")


class ReleaseAssessment(BaseModel):
    rq_lb: Optional[int] = Field(default=None, ge=0, description="Reportable quantity (lb)")
    rq_exceeded: bool = Field(default=False, description="RQ exceeded")
    is_ehs: bool = Field(default=False, description="Is EHS")
    is_cercla_hazardous: bool = Field(default=False, description="Is CERCLA hazardous")
    notices_required: List[Literal["SERc_LEPC_304", "NRC_103"]] = Field(default=[], description="Required notices")


class ReleaseEvent(BaseModel):
    release_id: str = Field(..., description="Release identifier")
    cas_number: str = Field(..., description="CAS")
    chemical_name: str = Field(..., description="Chemical name")
    quantity_released_lb: float = Field(..., ge=0, description="Quantity released (lb)")
    media: Literal["AIR_FUGITIVE", "AIR_STACK", "WATER", "UNDERGROUND_INJECTION", "LAND", "OTHER"] = Field(..., description="Release media")
    date_time_of_release: str = Field(..., description="Release datetime")
    date_time_of_discovery: str = Field(..., description="Discovery datetime")
    is_federally_permitted: bool = Field(default=False, description="Federally permitted")
    is_continuous_release: bool = Field(default=False, description="Continuous release")
    description: str = Field(default="", description="Description")
    assessment: ReleaseAssessment = Field(default=ReleaseAssessment(), description="Computed assessment")
    status: Literal["DETECTED", "NOTICE_REQUIRED", "NO_NOTICE_REQUIRED", "OPEN", "CLOSED"] = Field(default="DETECTED", description="Release status")
    created_at: str = Field(..., description="Created at datetime")


class ReleaseNotification(BaseModel):
    notification_id: str = Field(..., description="Notification identifier")
    release_id: str = Field(..., description="Owning release")
    notice_type: Literal["SERc_LEPC_304", "NRC_103"] = Field(..., description="Notice type")
    recipient: str = Field(..., description="Recipient")
    immediate_due_date: str = Field(..., description="Immediate due date (day of release)")
    immediate_sent_date: Optional[str] = Field(default=None, description="Immediate sent date")
    immediate_method: Optional[Literal["PHONE", "CDX_ONLINE"]] = Field(default=None, description="Immediate method")
    followup_due_date: str = Field(..., description="Follow-up due date (+30 days)")
    followup_sent_date: Optional[str] = Field(default=None, description="Follow-up sent date")
    followup_document_id: Optional[str] = Field(default=None, description="Follow-up document id")
    status: Literal["IMMEDIATE_DUE", "IMMEDIATE_SENT", "FOLLOWUP_PENDING", "CLOSED"] = Field(default="IMMEDIATE_DUE", description="Notification status")


class Tier2Chemical(BaseModel):
    cas_number: str = Field(..., description="CAS")
    chemical_name: str = Field(..., description="Name")
    max_amount_lb: int = Field(..., ge=0, description="Max amount lb")
    average_daily_amount_lb: float = Field(default=0.0, ge=0, description="Average daily lb")
    days_on_site: int = Field(default=0, ge=0, description="Days on site")
    storage_locations: List[StorageLocation] = Field(default=[], description="Storage")


class TierIIReport(BaseModel):
    report_id: str = Field(..., description="Report identifier")
    reporting_year: int = Field(..., description="Reporting year")
    due_date: str = Field(..., description="Due date")
    chemicals: List[Tier2Chemical] = Field(default=[], description="Reported chemicals")
    serc: str = Field(default="", description="SERC")
    lepc: str = Field(default="", description="LEPC")
    fire_department: str = Field(default="", description="Fire department")
    status: Literal["PREPARED", "SUBMITTED"] = Field(default="PREPARED", description="Report status")
    submitted_date: Optional[str] = Field(default=None, description="Submitted date")
    submission_method: Optional[str] = Field(default=None, description="Submission method")
    confirmation_id: Optional[str] = Field(default=None, description="Confirmation id")
    certifier: Optional[str] = Field(default=None, description="Certifier")


class FormRRelease(BaseModel):
    media: Literal["AIR_FUGITIVE", "AIR_STACK", "WATER", "UNDERGROUND_INJECTION", "LAND", "OTHER"] = Field(..., description="Release media")
    quantity_lb: float = Field(..., ge=0, description="Quantity lb")


class OffsiteTransfer(BaseModel):
    type: Literal["RECYCLING", "TREATMENT", "STORAGE", "DISPOSAL"] = Field(..., description="Transfer type")
    quantity_lb: float = Field(..., ge=0, description="Quantity lb")
    facility_name: str = Field(..., description="Receiving facility")


class TriFormR(BaseModel):
    form_id: str = Field(..., description="Form identifier")
    reporting_year: int = Field(..., description="Reporting year")
    due_date: str = Field(..., description="Due date")
    cas_number: str = Field(..., description="CAS")
    chemical_name: str = Field(..., description="Name")
    activity: Literal["MANUFACTURE", "PROCESS", "OTHERWISE_USE"] = Field(default="MANUFACTURE", description="Activity")
    threshold_basis: str = Field(default="", description="Threshold basis")
    releases: List[FormRRelease] = Field(default=[], description="Releases")
    offsite_transfers: List[OffsiteTransfer] = Field(default=[], description="Off-site transfers")
    status: Literal["REPORTABLE", "DRAFT", "SUBMITTED"] = Field(default="REPORTABLE", description="Form status")
    submitted_date: Optional[str] = Field(default=None, description="Submitted date")
    confirmation_id: Optional[str] = Field(default=None, description="CDX confirmation")
    certifier: Optional[str] = Field(default=None, description="Certifier")
    waste_management: Dict[str, float] = Field(default={}, description="Waste management totals")


class TriProfile(BaseModel):
    activity: Literal["MANUFACTURE", "PROCESS", "OTHERWISE_USE"] = Field(default="MANUFACTURE", description="Dominant activity")
    activity_lb: int = Field(default=0, ge=0, description="Annual activity lb")
    offsite_transfers: List[OffsiteTransfer] = Field(default=[], description="Off-site transfers")
    reduction_lb: int = Field(default=0, ge=0, description="Source reduction lb")


class EpcraChemicalState(BaseModel):
    facility_profile: FacilityProfile = Field(default=FacilityProfile(
        facility_id="FAC-TX-004517",
        facility_name="Arroyo Industrial Coatings",
        tri_facility_id="TX0000004517",
        naics=325510,
        sic=2851,
        state="TX",
        county="Harris",
        epa_region=6,
        full_time_employees=210,
        serc_name="Texas Commission on Environmental Quality (SERC)",
        serc_contact="TCEQ SERC Desk",
        lepc_name="Harris County LEPC",
        lepc_contact="HC LEPC Coordinator",
        fire_department="Houston Fire Department",
    ), description="Facility identity and clock")
    chemical_references: Dict[str, ChemicalReference] = Field(default={}, description="Reference table by CAS")
    facility_chemicals: Dict[str, FacilityChemical] = Field(default={}, description="Inventory by CAS")
    release_events: Dict[str, ReleaseEvent] = Field(default={}, description="Releases by id")
    release_notifications: Dict[str, ReleaseNotification] = Field(default={}, description="Notifications by id")
    tier2_reports: Dict[str, TierIIReport] = Field(default={}, description="Tier II reports by id")
    tri_forms: Dict[str, TriFormR] = Field(default={}, description="TRI forms by id")
    tri_profiles: Dict[str, TriProfile] = Field(default={}, description="TRI annual activity profiles by CAS")
    release_seq: int = Field(default=0, ge=0, description="Release id counter")
    notification_seq: int = Field(default=0, ge=0, description="Notification id counter")
    tier2_seq: int = Field(default=0, ge=0, description="Tier II id counter")
    tri_seq: int = Field(default=0, ge=0, description="TRI id counter")


def _seed_references() -> Dict[str, ChemicalReference]:
    rows = [
        # EHS + CERCLA + TRI overlap
        ("7782-50-5", "Chlorine", True, 100, True, 10, True, "standard", 25000, 10000),
        ("7664-41-7", "Ammonia (anhydrous)", True, 500, True, 100, True, "standard", 25000, 10000),
        ("75-44-5", "Phosgene", True, 10, True, 10, False, "standard", 25000, 10000),
        ("74-90-8", "Hydrogen cyanide", True, 100, True, 10, False, "standard", 25000, 10000),
        ("7446-09-5", "Sulfur dioxide", True, 500, True, 500, False, "standard", 25000, 10000),
        ("7783-06-4", "Hydrogen sulfide", True, 500, False, None, False, "standard", 25000, 10000),
        ("107-02-8", "Acrolein", True, 500, True, 1, False, "standard", 25000, 10000),
        ("50-00-0", "Formaldehyde", True, 500, True, 1000, True, "standard", 25000, 10000),
        ("624-83-9", "Methyl isocyanate", True, 500, False, None, False, "standard", 25000, 10000),
        ("7719-12-2", "Phosphorus trichloride", True, 1000, False, None, False, "standard", 25000, 10000),
        ("75-21-8", "Ethylene oxide", True, 1000, False, None, True, "standard", 25000, 10000),
        ("107-13-1", "Acrylonitrile", True, 10000, False, None, True, "standard", 25000, 10000),
        ("75-56-9", "Propylene oxide", True, 10000, False, None, True, "standard", 25000, 10000),
        ("463-58-1", "Carbonyl sulfide", True, 100, False, None, False, "standard", 25000, 10000),
        # CERCLA + TRI (not EHS)
        ("71-43-2", "Benzene", False, None, True, 10, True, "standard", 25000, 10000),
        ("108-88-3", "Toluene", False, None, True, 1000, True, "standard", 25000, 10000),
        ("1330-20-7", "Xylene (mixed)", False, None, True, 100, True, "standard", 25000, 10000),
        ("67-56-1", "Methanol", False, None, True, 5000, True, "standard", 25000, 10000),
        ("108-95-2", "Phenol", False, None, True, 1000, True, "standard", 25000, 10000),
        ("110-82-7", "Cyclohexane", False, None, True, 100, False, "standard", 25000, 10000),
        ("78-93-3", "Methyl ethyl ketone", False, None, True, 5000, True, "standard", 25000, 10000),
        ("118-74-1", "Hexachlorobenzene", False, None, True, 10, False, "standard", 25000, 10000),
        # TRI PBTs
        ("7439-92-1", "Lead", False, None, False, None, True, "pbt_low", 100, 100),
        ("7439-97-6", "Mercury", False, None, False, None, True, "pbt_very_low", 10, 10),
        ("7440-02-0", "Nickel", False, None, False, None, True, "standard", 25000, 10000),
        ("7440-47-3", "Chromium", False, None, False, None, True, "standard", 25000, 10000),
        ("7440-66-6", "Zinc", False, None, False, None, True, "standard", 25000, 10000),
        ("91-20-3", "Naphthalene", False, None, False, None, True, "standard", 25000, 10000),
        ("100-42-5", "Styrene", False, None, False, None, True, "standard", 25000, 10000),
    ]
    refs = {}
    for (cas, name, is_ehs, tpq, is_cercla, rq, is_tri, ttype, mfg, other) in rows:
        hazard = []
        if is_ehs:
            hazard.append("ACUTE_HEALTH")
        if is_cercla:
            hazard.append("SUDDEN_RELEASE")
        if not (is_ehs or is_cercla):
            hazard.append("CHRONIC_HEALTH")
        if name in ("Benzene", "Toluene", "Xylene (mixed)", "Methanol", "Methyl ethyl ketone", "Phenol", "Naphthalene", "Styrene"):
            hazard.append("FIRE")
        refs[cas] = ChemicalReference(
            cas_number=cas,
            chemical_name=name,
            is_ehs=is_ehs,
            ehs_tpq_lb=tpq,
            is_cercla_hazardous=is_cercla,
            cercla_rq_lb=rq,
            is_tri_listed=is_tri,
            tri_threshold_type=ttype,
            tri_manufacture_process_lb=mfg,
            tri_otherwise_use_lb=other,
            de_minimis_pct=1.0 if ttype == "standard" else (0.1 if ttype == "pbt_low" else 0.01),
            physical_state="gas" if name in ("Chlorine", "Phosgene", "Sulfur dioxide", "Hydrogen sulfide",
                                            "Methyl isocyanate", "Ethylene oxide", "Carbonyl sulfide", "Hydrogen cyanide") else "liquid",
            hazard_classes=hazard,
        )
    return refs


def _seed_defaults(state: EpcraChemicalState) -> None:
    """Populate reference fixtures and a small realistic inventory fixture."""
    state.chemical_references = _seed_references()

    # Benzene: active inventory, CERCLA/TRI, no EHS. Used for releases and TRI.
    state.facility_chemicals["71-43-2"] = FacilityChemical(
        cas_number="71-43-2", chemical_name="Benzene", max_amount_lb=18500,
        average_daily_amount_lb=6400, days_on_site=280,
        storage_locations=[StorageLocation(storage_type="ABOVE_GROUND_TANK")],
        added_date="2024-01-15", status="ACTIVE",
        planning_threshold_reached=False, tier2_reportable=True, last_tier2_year=2024,
    )
    # Ammonia: active EHS at/above TPQ -> §302 planning obligation open.
    state.facility_chemicals["7664-41-7"] = FacilityChemical(
        cas_number="7664-41-7", chemical_name="Ammonia (anhydrous)", max_amount_lb=800,
        average_daily_amount_lb=420, days_on_site=365,
        storage_locations=[StorageLocation(storage_type="ABOVE_GROUND_TANK", pressure="high")],
        added_date="2024-03-01", status="ACTIVE",
        planning_threshold_reached=True, tier2_reportable=True, last_tier2_year=2024,
    )

    # TRI annual activity profile for Benzene (manufacture proxy via releases).
    state.tri_profiles["71-43-2"] = TriProfile(
        activity="MANUFACTURE", activity_lb=28000,
        offsite_transfers=[OffsiteTransfer(type="RECYCLING", quantity_lb=1120, facility_name="GreenCycle Solvent Recovery")],
        reduction_lb=900,
    )

    # 2025 Benzene releases (below RQ -> no notices) so TRI 2025 is reportable.
    seeds = [
        ("71-43-2", 8.0, "AIR_FUGITIVE", "2025-05-12T08:10:00Z", "2025-05-12T08:15:00Z", "Small fugitive valve leak"),
        ("71-43-2", 9.0, "AIR_STACK", "2025-08-03T14:00:00Z", "2025-08-03T14:05:00Z", "Stack scrubber upset"),
        ("71-43-2", 3.0, "WATER", "2025-11-20T06:30:00Z", "2025-11-20T06:40:00Z", "Condensate drip"),
    ]
    seq = 0
    for (cas, qty, media, rel_dt, disc_dt, desc) in seeds:
        seq += 1
        rq = state.chemical_references[cas].cercla_rq_lb
        rid = "REL-2025-" + str(seq).zfill(4)
        state.release_events[rid] = ReleaseEvent(
            release_id=rid, cas_number=cas, chemical_name=state.chemical_references[cas].chemical_name,
            quantity_released_lb=qty, media=media, date_time_of_release=rel_dt,
            date_time_of_discovery=disc_dt, is_federally_permitted=False,
            is_continuous_release=False, description=desc,
            assessment=ReleaseAssessment(
                rq_lb=rq, rq_exceeded=(qty >= rq),
                is_ehs=state.chemical_references[cas].is_ehs,
                is_cercla_hazardous=state.chemical_references[cas].is_cercla_hazardous,
                notices_required=[]),
            status="NO_NOTICE_REQUIRED", created_at=disc_dt,
        )
    state.release_seq = seq


def _empty_state() -> EpcraChemicalState:
    st = EpcraChemicalState()
    _seed_defaults(st)
    return st


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain-invariant validation for author edits.

    Checks: protected identity never changes; every facility chemical and
    release references an existing chemical; notifications reference a release;
    submissions reference a report/form.
    """
    def ptr(root, path):
        for part in path.split("/"):
            if not part:
                continue
            if not isinstance(root, dict) or part not in root:
                return None
            root = root[part]
        return root

    # Protected identity is immutable in all modes.
    for path in ("facility_profile/facility_id", "facility_profile/tri_facility_id",
                 "issuing nothing"):
        if path == "issuing nothing":
            continue
    for path in ("facility_profile/facility_id", "facility_profile/tri_facility_id"):
        b = ptr(before, path)
        a = ptr(after, path)
        if b is not None and a is not None and b != a:
            raise ValueError(f"Protected identity field {path} cannot be changed from {b!r} to {a!r}")

    refs = after.get("chemical_references", {})
    for cas, row in after.get("facility_chemicals", {}).items():
        if cas not in refs:
            raise ValueError(f"Facility chemical {cas} has no chemical reference row")
    for rid, rel in after.get("release_events", {}).items():
        cas = rel.get("cas_number")
        if cas not in refs:
            raise ValueError(f"Release {rid} references unknown CAS {cas}")
    for nid, notif in after.get("release_notifications", {}).items():
        if notif.get("release_id") not in after.get("release_events", {}):
            raise ValueError(f"Notification {nid} references unknown release")
    # Reference chemistry is seed-owned; advances may not mutate the reference list values.
    if mode == "advance":
        refs_before = before.get("chemical_references", {})
        if refs_before != refs:
            raise ValueError("Reference chemistry table is read-only on advance")
    # A submitted report/form must carry a confirmation and submitted date.
    for rid, rep in after.get("tier2_reports", {}).items():
        if rep.get("status") == "SUBMITTED" and not rep.get("confirmation_id"):
            raise ValueError(f"Tier II report {rid} submitted without confirmation id")
    for fid, form in after.get("tri_forms", {}).items():
        if form.get("status") == "SUBMITTED" and not form.get("confirmation_id"):
            raise ValueError(f"Form R {fid} submitted without confirmation id")


AUTHORING_POLICY = {
    "seed": [
        "/chemical_references",
        "/facility_profile",
        "/tri_profiles",
        "/facility_chemicals",
        "/release_events",
        "/tier2_reports",
        "/tri_forms",
        "/release_notifications",
    ],
    "advance": [
        "/release_notifications",
        "/tier2_reports",
        "/tri_forms",
        "/release_events",
    ],
    "protected": [
        "/facility_profile/facility_id",
        "/facility_profile/tri_facility_id",
        "/chemical_references/*/cas_number",
        "/facility_chemicals/*/cas_number",
        "/release_events/*/release_id",
        "/release_notifications/*/notification_id",
    ],
    "collections": {
        "/facility_chemicals": {"key": "cas_number"},
        "/chemical_references": {"key": "cas_number"},
        "/release_events": {"key": "release_id", "counter": "/release_seq"},
        "/release_notifications": {"key": "notification_id", "counter": "/notification_seq"},
        "/tier2_reports": {"key": "report_id", "counter": "/tier2_seq"},
        "/tri_forms": {"key": "form_id", "counter": "/tri_seq"},
    },
}

DATABASE_SCHEMA = [
    PolicyWindows, FacilityProfile, StorageLocation, ChemicalReference,
    FacilityChemical, ReleaseAssessment, ReleaseEvent, ReleaseNotification,
    Tier2Chemical, TierIIReport, FormRRelease, OffsiteTransfer, TriFormR,
    TriProfile, EpcraChemicalState,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------


class EpcraChemicalComplianceDesk:
    def __init__(self, config: dict):
        self.config = EpcraChemicalState(**config) if config else _empty_state()

    # -- helpers -----------------------------------------------------------
    def _today(self) -> str:
        return self.config.facility_profile.today

    def _d(self, s: str) -> date:
        return date.fromisoformat(str(s)[:10])

    def _valid_date(self, s: str) -> bool:
        """Strictly validate a YYYY-MM-DD calendar date, rejecting impossible ones."""
        if not s:
            return False
        try:
            d = date.fromisoformat(str(s)[:10])
        except ValueError:
            return False
        return str(d) == str(s)[:10]
    def _add_days(self, s: str, days: int) -> str:
        return (self._d(s) + timedelta(days=days)).isoformat()

    def _request_id(self) -> str:
        c = self.config
        n = (len(c.facility_chemicals) + len(c.release_events) + len(c.release_notifications)
             + len(c.tier2_reports) + len(c.tri_forms))
        return "req_" + format(n, "04x")

    def _err(self, code: str, message: str, status: int = 400) -> dict:
        return {"success": False, "status": status, "requestId": self._request_id(),
                "errors": [{"code": code, "message": message}]}

    def _ref(self, cas: str) -> Optional[ChemicalReference]:
        return self.config.chemical_references.get(cas)

    def _parse_storage(self, storage_locations) -> List[StorageLocation]:
        if not storage_locations:
            return []
        out = []
        for item in storage_locations:
            try:
                out.append(StorageLocation(
                    storage_type=item.get("storageType"),
                    pressure=item.get("pressure", "ambient"),
                    temp_class=item.get("tempClass", "ambient"),
                ))
            except Exception:
                raise ValueError("invalid storage location: must include storageType (ABOVE_GROUND_TANK|BELOW_GROUND_TANK|DRUM|CYLINDER|BAG|SILO|PROCESS_VESSEL|RAILCAR), pressure (ambient|high), tempClass (ambient|high)")
        return out

    def _tier2_reason(self, ref: ChemicalReference, max_amount: int) -> Optional[str]:
        if ref.is_ehs:
            tpq = ref.ehs_tpq_lb or 0
            low = min(500, tpq)
            if max_amount >= low:
                return f"EHS present at or above {low} lb"
        if max_amount >= 10000:
            return "Hazardous chemical present at or above 10,000 lb"
        return None

    def _derive_flags(self, cas: str, max_amount: int) -> tuple:
        ref = self._ref(cas)
        planning = bool(ref and ref.is_ehs and ref.ehs_tpq_lb is not None and max_amount >= ref.ehs_tpq_lb)
        tier2 = bool(self._tier2_reason(ref, max_amount) is not None)
        return planning, tier2

    def _present_during_year(self, cas: str, year: int) -> bool:
        """TRI presence: whether a chemical was present during the calendar year.

        Date-based presence used for TRI reportability: present if added at or
        before the year's end, and removed only after the year's start. Considers
        added/removed dates relative to the reporting year boundaries,
        independent of current ACTIVE status.
        """
        fc = self.config.facility_chemicals.get(cas)
        if not fc:
            return False
        try:
            add_d = self._d(fc.added_date)
        except Exception:
            return False
        year_end = date(year, 12, 31)
        year_start = date(year, 1, 1)
        if add_d > year_end:
            return False
        if fc.removed_date:
            try:
                rem_d = self._d(fc.removed_date)
            except Exception:
                rem_d = None
            if rem_d is not None and rem_d < year_start:
                return False
        return True

    def _present_during_year_tier2(self, cas: str, year: int) -> bool:
        """Tier II presence: exclude REMOVED chemicals from a year's snapshot.

        A chemical removed from inventory (status REMOVED) is excluded from the
        reporting year's Tier II report regardless of added/removed dates.
        """
        fc = self.config.facility_chemicals.get(cas)
        if not fc:
            return False
        if fc.status == "REMOVED":
            return False
        return self._present_during_year(cas, year)

    def _camel_fc(self, fc: FacilityChemical, chemical_name: Optional[str] = None) -> dict:
        ref = self._ref(fc.cas_number)
        max_amt = fc.max_amount_lb
        planning, tier2 = self._derive_flags(fc.cas_number, max_amt)
        if fc.status == "REMOVED":
            planning = False
            tier2 = False
        return {
            "casNumber": fc.cas_number,
            "chemicalName": ref.chemical_name if ref else fc.chemical_name,
            "maxAmountLb": fc.max_amount_lb,
            "averageDailyAmountLb": fc.average_daily_amount_lb,
            "daysOnSite": fc.days_on_site,
            "storageLocations": [s.model_dump() for s in fc.storage_locations],
            "addedDate": fc.added_date,
            "removedDate": fc.removed_date,
            "status": fc.status,
            "planningThresholdReached": planning,
            "planningNotificationDate": fc.planning_notification_date,
            "emergencyCoordinator": fc.emergency_coordinator,
            "tier2Reportable": tier2,
            "lastTier2Year": fc.last_tier2_year,
        }

    def _notifications_for(self, release_id: str) -> List[ReleaseNotification]:
        return [n for n in self.config.release_notifications.values() if n.release_id == release_id]

    def _release_display_status(self, release: ReleaseEvent) -> str:
        notifs = self._notifications_for(release.release_id)
        if not notifs:
            return release.status
        if all(n.status == "CLOSED" for n in notifs):
            return "CLOSED"
        return "OPEN"

    # -- Discovery ---------------------------------------------------------
    @tool
    def get_facility_profile(self) -> dict:
        """Fetch the facility profile including the simulated clock and policy windows.

        Returns:
            Facility profile record (camelCase).
        """
        p = self.config.facility_profile
        return p.model_dump()

    @tool
    def get_reference_data(self, table: str, query: Optional[str] = None, limit: int = 20) -> dict:
        """Fetch rows from a controlled reference table.

        Args:
            table: One of ehs|cercla_rq|tri|hazard_classes|storage_types|media|notice_types|deadline_rules.
            query: Optional free-text filter on name or CAS.
            limit: Max rows to return.

        Returns:
            Reference rows envelope.
        """
        q = (query or "").lower()
        refs = self.config.chemical_references
        if table == "ehs":
            rows = [{"casNumber": r.cas_number, "chemicalName": r.chemical_name, "tpqLb": r.ehs_tpq_lb}
                    for r in refs.values() if r.is_ehs]
        elif table == "cercla_rq":
            rows = [{"casNumber": r.cas_number, "chemicalName": r.chemical_name, "rqLb": r.cercla_rq_lb}
                    for r in refs.values() if r.is_cercla_hazardous]
        elif table == "tri":
            rows = [{"casNumber": r.cas_number, "chemicalName": r.chemical_name,
                     "triThresholdType": r.tri_threshold_type,
                     "manufactureProcessLb": r.tri_manufacture_process_lb,
                     "otherwiseUseLb": r.tri_otherwise_use_lb}
                    for r in refs.values() if r.is_tri_listed]
        elif table in ("hazard_classes", "storage_types", "media", "notice_types"):
            lists = {
                "hazard_classes": ["FIRE", "SUDDEN_RELEASE_PRESSURE", "REACTIVE", "SUDDEN_RELEASE", "ACUTE_HEALTH", "CHRONIC_HEALTH"],
                "storage_types": ["ABOVE_GROUND_TANK", "BELOW_GROUND_TANK", "DRUM", "CYLINDER", "BAG", "SILO", "PROCESS_VESSEL", "RAILCAR"],
                "media": ["AIR_FUGITIVE", "AIR_STACK", "WATER", "UNDERGROUND_INJECTION", "LAND", "OTHER"],
                "notice_types": ["SERc_LEPC_304", "NRC_103"],
            }
            rows = lists[table]
            if q:
                rows = [x for x in rows if q in x.lower()]
        elif table == "deadline_rules":
            rows = [
                {"category": "SECTION302", "regulation": "40 CFR 355.30", "days": 60},
                {"category": "SECTION304", "regulation": "40 CFR 355.40(b/c)", "days": 30},
                {"category": "SECTION103", "regulation": "40 CFR 302.6", "days": 30},
                {"category": "TIER_II", "regulation": "40 CFR 370.30", "due": "*-03-01", "days": 0},
                {"category": "TRI", "regulation": "40 CFR 372.30", "due": "*-07-01", "days": 0},
                {"category": "RECORD_RETENTION", "regulation": "40 CFR 372.85", "years": 3},
            ]
        else:
            return self._err("UNKNOWN_TABLE", f"No reference table named '{table}'.", 400)
        if q and isinstance(rows, list) and rows and isinstance(rows[0], dict):
            rows = [r for r in rows
                    if q in str(r.get("chemicalName", "")).lower()
                    or q in str(r.get("casNumber", "")).lower()]
        rows = rows[:limit]
        return {"table": table, "count": len(rows), "rows": rows}

    @tool
    def search_chemicals(self, query: Optional[str] = None, cas_number: Optional[str] = None,
                         is_ehs: Optional[bool] = None, is_cercla: Optional[bool] = None,
                         is_tri: Optional[bool] = None, limit: int = 20) -> dict:
        """Search the chemical reference registry.

        Args:
            query: Free-text match on name or CAS.
            cas_number: Exact CAS match.
            is_ehs: Filter to EHS rows.
            is_cercla: Filter to CERCLA hazardous rows.
            is_tri: Filter to TRI-listed rows.
            limit: Max rows.

        Returns:
            Matching chemical rows.
        """
        q = (query or "").lower()
        result = []
        for cas, r in sorted(self.config.chemical_references.items()):
            if cas_number and cas != cas_number:
                continue
            if q and not (q in r.chemical_name.lower() or q in cas.lower()):
                continue
            if is_ehs is not None and r.is_ehs != is_ehs:
                continue
            if is_cercla is not None and r.is_cercla_hazardous != is_cercla:
                continue
            if is_tri is not None and r.is_tri_listed != is_tri:
                continue
            result.append(self._camel_ref(r))
        result = result[:limit]
        return {"count": len(result), "chemicals": result}

    def _camel_ref(self, r: ChemicalReference) -> dict:
        return {
            "casNumber": r.cas_number,
            "chemicalName": r.chemical_name,
            "isEhs": r.is_ehs,
            "ehsTpqLb": r.ehs_tpq_lb,
            "isCerclaHazardous": r.is_cercla_hazardous,
            "cerclaRqLb": r.cercla_rq_lb,
            "isTriListed": r.is_tri_listed,
            "triThresholdType": r.tri_threshold_type,
            "triManufactureProcessLb": r.tri_manufacture_process_lb,
            "triOtherwiseUseLb": r.tri_otherwise_use_lb,
            "deMinimisPct": r.de_minimis_pct,
            "physicalState": r.physical_state,
            "hazardClasses": list(r.hazard_classes),
        }

    @tool
    def get_chemical(self, cas_number: str) -> dict:
        """Fetch one chemical reference row.

        Args:
            cas_number: CAS Registry Number.

        Returns:
            Chemical reference row.
        """
        if cas_number not in self.config.chemical_references:
            return self._err("CHEMICAL_NOT_FOUND", f"No chemical with CAS {cas_number}.", 404)
        return self._camel_ref(self.config.chemical_references[cas_number])

    # -- Inventory & planning ---------------------------------------------
    @tool
    def list_facility_chemicals(self, status: Optional[str] = None,
                                planning_threshold_reached: Optional[bool] = None,
                                tier2_reportable: Optional[bool] = None,
                                limit: int = 20) -> dict:
        """List the ids of facility chemical inventory rows matching the filters.

        Each object in `facilityChemicals` carries only `casNumber`; resolve the
        full inventory record (chemicalName, maxAmountLb, averageDailyAmountLb,
        daysOnSite, storageLocations, addedDate, removedDate, status,
        planningThresholdReached, planningNotificationDate, emergencyCoordinator,
        tier2Reportable, lastTier2Year) with get_facility_chemical.

        Args:
            status: ACTIVE or REMOVED filter.
            planning_threshold_reached: §302 filter.
            tier2_reportable: Tier II filter.
            limit: Max rows.

        Returns:
            List envelope of facility chemical ids with count and nextCursor.
        """
        result = []
        for cas in sorted(self.config.facility_chemicals):
            fc = self.config.facility_chemicals[cas]
            row = self._camel_fc(fc)
            if status and row["status"] != status:
                continue
            if planning_threshold_reached is not None and row["planningThresholdReached"] != planning_threshold_reached:
                continue
            if tier2_reportable is not None and row["tier2Reportable"] != tier2_reportable:
                continue
            result.append({"casNumber": cas})
        result = result[:limit]
        return {"count": len(result), "nextCursor": None, "facilityChemicals": result}

    @tool
    def get_facility_chemical(self, cas_number: str) -> dict:
        """Fetch one inventory chemical with derived flags.

        Args:
            cas_number: CAS.

        Returns:
            Facility chemical row.
        """
        fc = self.config.facility_chemicals.get(cas_number)
        if fc is None:
            name = self._ref(cas_number).chemical_name if self._ref(cas_number) else cas_number
            return self._err("CHEMICAL_NOT_IN_INVENTORY", f"{name} is not in the facility inventory.", 404)
        return self._camel_fc(fc)

    def _apply_new_flags(self, fc: FacilityChemical) -> None:
        planning, tier2 = self._derive_flags(fc.cas_number, fc.max_amount_lb)
        fc.planning_threshold_reached = planning
        fc.tier2_reportable = tier2
        if fc.status == "REMOVED":
            fc.tier2_reportable = False

    @tool
    def add_facility_chemical(self, cas_number: str, max_amount_lb: int, average_daily_amount_lb: float,
                              days_on_site: int, storage_locations: Optional[list] = None,
                              added_date: Optional[str] = None) -> dict:
        """Add a chemical to the facility inventory.

        Args:
            cas_number: CAS to add.
            max_amount_lb: Max amount onsite (lb).
            average_daily_amount_lb: Average daily amount (lb).
            days_on_site: Days present.
            storage_locations: Storage container objects.
            added_date: Date added (defaults to today).

        Returns:
            Created facility chemical row.
        """
        ref = self._ref(cas_number)
        if ref is None:
            return self._err("CHEMICAL_NOT_FOUND", f"No chemical with CAS {cas_number}.", 404)
        if cas_number in self.config.facility_chemicals:
            return self._err("CHEMICAL_ALREADY_IN_INVENTORY",
                             f"{ref.chemical_name} is already in the facility inventory; use update_facility_chemical to amend.")
        if max_amount_lb < 0 or average_daily_amount_lb < 0 or days_on_site < 0:
            return self._err("INVALID_AMOUNTS", "amounts and days_on_site must be non-negative")
        add_date = added_date or self._today()
        try:
            date.fromisoformat(add_date[:10])
        except ValueError:
            return self._err("INVALID_DATE", f"{added_date} is not a valid date.")
        try:
            storage = self._parse_storage(storage_locations)
        except ValueError as e:
            return self._err("INVALID_STORAGE", str(e))
        planning, tier2 = self._derive_flags(cas_number, max_amount_lb)
        fc = FacilityChemical(
            cas_number=cas_number, chemical_name=ref.chemical_name,
            max_amount_lb=max_amount_lb, average_daily_amount_lb=average_daily_amount_lb,
            days_on_site=days_on_site, storage_locations=storage,
            added_date=add_date, status="ACTIVE",
            planning_threshold_reached=planning, tier2_reportable=tier2,
        )
        self.config.facility_chemicals[cas_number] = fc
        return self._camel_fc(fc)

    @tool
    def update_facility_chemical(self, cas_number: str, max_amount_lb: Optional[int] = None,
                                 average_daily_amount_lb: Optional[float] = None,
                                 days_on_site: Optional[int] = None,
                                 storage_locations: Optional[list] = None,
                                 remove: bool = False) -> dict:
        """Amend inventory amounts, storage, or remove a chemical.

        Args:
            cas_number: CAS to update.
            max_amount_lb: Revised max amount (lb); null leaves unchanged.
            average_daily_amount_lb: Revised average daily amount; null leaves unchanged.
            days_on_site: Revised days on site; null leaves unchanged.
            storage_locations: Revised storage containers; null leaves unchanged.
            remove: If true, mark REMOVED.

        Returns:
            Updated facility chemical row.
        """
        fc = self.config.facility_chemicals.get(cas_number)
        if fc is None:
            name = self._ref(cas_number).chemical_name if self._ref(cas_number) else cas_number
            return self._err("CHEMICAL_NOT_IN_INVENTORY", f"{name} is not in the facility inventory.", 404)
        if remove:
            fc.status = "REMOVED"
            fc.removed_date = self._today()
            fc.planning_threshold_reached = False
            fc.tier2_reportable = False
            return self._camel_fc(fc)
        # Validate the complete request before the first write.
        if max_amount_lb is not None and max_amount_lb < 0:
            return self._err("INVALID_AMOUNTS", "max_amount_lb must be non-negative")
        if average_daily_amount_lb is not None and average_daily_amount_lb < 0:
            return self._err("INVALID_AMOUNTS", "average_daily_amount_lb must be non-negative")
        if days_on_site is not None and days_on_site < 0:
            return self._err("INVALID_AMOUNTS", "days_on_site must be non-negative")
        try:
            storage = self._parse_storage(storage_locations) if storage_locations is not None else None
        except ValueError as e:
            return self._err("INVALID_STORAGE", str(e))
        # All inputs valid: apply mutations.
        if max_amount_lb is not None:
            fc.max_amount_lb = max_amount_lb
        if average_daily_amount_lb is not None:
            fc.average_daily_amount_lb = average_daily_amount_lb
        if days_on_site is not None:
            fc.days_on_site = days_on_site
        if storage is not None:
            fc.storage_locations = storage
        self._apply_new_flags(fc)
        return self._camel_fc(fc)

    @tool
    def check_planning_threshold(self, cas_number: str) -> dict:
        """Evaluate the §302 planning threshold without mutating state.

        Args:
            cas_number: CAS to evaluate.

        Returns:
            Planning threshold status, notice requirement, due date, Tier II flags.
        """
        fc = self.config.facility_chemicals.get(cas_number)
        if fc is None:
            name = self._ref(cas_number).chemical_name if self._ref(cas_number) else cas_number
            return self._err("CHEMICAL_NOT_IN_INVENTORY", f"{name} is not in the facility inventory.", 404)
        ref = self._ref(cas_number)
        planning, tier2 = self._derive_flags(cas_number, fc.max_amount_lb)
        notice_required = planning and fc.planning_notification_date is None
        due = self._add_days(self._today(), self.config.facility_profile.policy_windows.section302_notice_days) if notice_required else None
        reason = self._tier2_reason(ref, fc.max_amount_lb)
        return {
            "casNumber": cas_number,
            "planningThresholdReached": planning,
            "noticeRequired": notice_required,
            "noticeDueDate": due,
            "tier2Reportable": tier2,
            "tier2Reason": reason or "",
        }

    @tool
    def submit_302_notification(self, cas_number: str, emergency_coordinator: str,
                                notice_date: Optional[str] = None) -> dict:
        """Record the §302 SERC/LEPC planning notification and designate coordinator.

        Args:
            cas_number: CAS of EHS chemical.
            emergency_coordinator: Designated coordinator name.
            notice_date: Date notice sent (defaults to today).

        Returns:
            Confirmation of §302 notice.
        """
        fc = self.config.facility_chemicals.get(cas_number)
        if fc is None:
            name = self._ref(cas_number).chemical_name if self._ref(cas_number) else cas_number
            return self._err("CHEMICAL_NOT_IN_INVENTORY", f"{name} is not in the facility inventory.", 404)
        ref = self._ref(cas_number)
        if not (ref and ref.is_ehs):
            return self._err("NOT_EHS", f"{ref.chemical_name if ref else cas_number} is not an EHS chemical.")
        planning, _ = self._derive_flags(cas_number, fc.max_amount_lb)
        if not planning:
            return self._err("BELOW_TPQ", f"{ref.chemical_name} is below its Threshold Planning Quantity; no §302 notice is due.")
        if fc.planning_notification_date is not None:
            return self._err("NOTICE_ALREADY_SENT", f"A §302 notification was already submitted for {ref.chemical_name}.")
        sent = notice_date or self._today()
        if not self._valid_date(sent):
            return self._err("INVALID_DATE", f"{notice_date} is not a valid date.")
        fc.planning_notification_date = sent
        fc.emergency_coordinator = emergency_coordinator
        return {
            "casNumber": cas_number,
            "chemicalName": ref.chemical_name,
            "planningThresholdReached": True,
            "planningNotificationDate": sent,
            "emergencyCoordinator": emergency_coordinator,
            "noticeStatus": "SUBMITTED",
        }

    # -- Release & emergency notification -----------------------------------
    @tool
    def record_release(self, cas_number: str, quantity_released_lb: float, media: str,
                       date_time_of_release: str, date_time_of_discovery: str,
                       is_federally_permitted: bool = False, is_continuous_release: bool = False,
                       description: str = "") -> dict:
        """Record a release event and compute the §304/§103 RQ assessment.

        Args:
            cas_number: CAS of released chemical.
            quantity_released_lb: Quantity released (lb).
            media: Release media enum.
            date_time_of_release: ISO datetime of the release.
            date_time_of_discovery: ISO datetime of discovery.
            is_federally_permitted: True exempts from notification.
            is_continuous_release: Continuous release flag.
            description: Free text describing the release.

        Returns:
            Release event with assessment.
        """
        fc = self.config.facility_chemicals.get(cas_number)
        if fc is None or fc.status != "ACTIVE":
            name = self._ref(cas_number).chemical_name if self._ref(cas_number) else cas_number
            return self._err("CHEMICAL_NOT_IN_INVENTORY",
                             f"A release of {name} was recorded but {name} is not in the facility inventory.")
        ref = self._ref(cas_number)
        if ref is None:
            return self._err("CHEMICAL_NOT_FOUND", f"No chemical with CAS {cas_number}.", 404)
        if quantity_released_lb < 0:
            return self._err("INVALID_QUANTITY", "quantity_released_lb must be non-negative")
        valid_media = ["AIR_FUGITIVE", "AIR_STACK", "WATER", "UNDERGROUND_INJECTION", "LAND", "OTHER"]
        if media not in valid_media:
            return self._err("INVALID_MEDIA", f"media must be one of {valid_media}")
        try:
            datetime.fromisoformat(date_time_of_release.replace("Z", "+00:00"))
            datetime.fromisoformat(date_time_of_discovery.replace("Z", "+00:00"))
        except ValueError:
            return self._err("INVALID_DATETIME", "date_time_of_release/discovery must be ISO-8601 datetimes.")

        rq = ref.cercla_rq_lb if ref.is_cercla_hazardous else ref.ehs_tpq_lb
        rq_exceeded = (quantity_released_lb >= rq) if rq is not None else False
        notices = []
        if rq_exceeded and not is_federally_permitted:
            if ref.is_ehs or ref.is_cercla_hazardous:
                notices.append("SERc_LEPC_304")
            if ref.is_cercla_hazardous:
                notices.append("NRC_103")
        status = "NOTICE_REQUIRED" if notices else "NO_NOTICE_REQUIRED"

        year = date_time_of_release[:4]
        self.config.release_seq += 1
        rid = f"REL-{year}-{self.config.release_seq:04d}"
        rel = ReleaseEvent(
            release_id=rid, cas_number=cas_number, chemical_name=ref.chemical_name,
            quantity_released_lb=quantity_released_lb, media=media,
            date_time_of_release=date_time_of_release, date_time_of_discovery=date_time_of_discovery,
            is_federally_permitted=is_federally_permitted, is_continuous_release=is_continuous_release,
            description=description,
            assessment=ReleaseAssessment(
                rq_lb=rq, rq_exceeded=rq_exceeded, is_ehs=ref.is_ehs,
                is_cercla_hazardous=ref.is_cercla_hazardous, notices_required=notices),
            status=status, created_at=date_time_of_discovery,
        )
        self.config.release_events[rid] = rel
        return self._camel_release(rel)

    def _camel_release(self, r: ReleaseEvent, include_notifications: bool = False) -> dict:
        out = {
            "releaseId": r.release_id,
            "casNumber": r.cas_number,
            "chemicalName": r.chemical_name,
            "quantityReleasedLb": r.quantity_released_lb,
            "media": r.media,
            "dateTimeOfRelease": r.date_time_of_release,
            "dateTimeOfDiscovery": r.date_time_of_discovery,
            "isFederallyPermitted": r.is_federally_permitted,
            "isContinuousRelease": r.is_continuous_release,
            "description": r.description,
            "assessment": r.assessment.model_dump(),
            "status": self._release_display_status(r),
            "createdAt": r.created_at,
        }
        if include_notifications:
            notifs = sorted(self._notifications_for(r.release_id), key=lambda n: n.notification_id)
            out["notifications"] = [self._camel_notif(n) for n in notifs]
        return out

    def _camel_notif(self, n: ReleaseNotification) -> dict:
        return {
            "notificationId": n.notification_id,
            "noticeType": n.notice_type,
            "releaseId": n.release_id,
            "recipient": n.recipient,
            "immediateDueDate": n.immediate_due_date,
            "immediateSentDate": n.immediate_sent_date,
            "immediateMethod": n.immediate_method,
            "followupDueDate": n.followup_due_date,
            "followupSentDate": n.followup_sent_date,
            "followupDocumentId": n.followup_document_id,
            "status": n.status,
        }

    @tool
    def get_release(self, release_id: str) -> dict:
        """Fetch a release together with the ids of its notifications.

        Args:
            release_id: Release identifier.

        Returns:
            Release record (own fields plus assessment and status) with a
            notificationIds list; resolve each id via get_release_notification.
        """
        rel = self.config.release_events.get(release_id)
        if rel is None:
            return self._err("RELEASE_NOT_FOUND", f"No release with id {release_id}.", 404)
        out = self._camel_release(rel)
        notifs = sorted(self._notifications_for(release_id), key=lambda n: n.notification_id)
        out["notificationIds"] = [n.notification_id for n in notifs]
        return out

    @tool
    def get_release_notification(self, notification_id: str) -> dict:
        """Fetch one release notification record by its id.

        Args:
            notification_id: Notification identifier (for example NTF-2026-0004).

        Returns:
            Full notification record with notice type, recipient, immediate and
            follow-up due dates, sent dates, method, document id, and status.
        """
        n = self.config.release_notifications.get(notification_id)
        if n is None:
            return self._err("NOTIFICATION_NOT_FOUND", f"No notification with id {notification_id}.", 404)
        return self._camel_notif(n)

    @tool
    def list_releases(self, status: Optional[str] = None, cas_number: Optional[str] = None,
                      from_date: Optional[str] = None, to_date: Optional[str] = None,
                      limit: int = 20) -> dict:
        """List releases with filters.

        Args:
            status: Release status filter.
            cas_number: CAS filter.
            from_date: Earliest release date (YYYY-MM-DD).
            to_date: Latest release date (YYYY-MM-DD).
            limit: Max rows.

        Returns:
            Release summaries.
        """
        result = []
        for rid in sorted(self.config.release_events):
            rel = self.config.release_events[rid]
            if status and rel.status != status:
                continue
            if cas_number and rel.cas_number != cas_number:
                continue
            rel_day = rel.date_time_of_release[:10]
            if from_date and rel_day < from_date:
                continue
            if to_date and rel_day > to_date:
                continue
            result.append({
                "releaseId": rel.release_id,
                "casNumber": rel.cas_number,
                "chemicalName": rel.chemical_name,
                "quantityReleasedLb": rel.quantity_released_lb,
                "media": rel.media,
                "dateTimeOfRelease": rel.date_time_of_release,
                "status": self._release_display_status(rel),
            })
        result = result[:limit]
        return {"count": len(result), "releases": result}

    @tool
    def assess_release_notification(self, release_id: str) -> dict:
        """Materialize notification records with due windows for a release.

        Args:
            release_id: Release to assess.

        Returns:
            Release status and notifications.
        """
        rel = self.config.release_events.get(release_id)
        if rel is None:
            return self._err("RELEASE_NOT_FOUND", f"No release with id {release_id}.", 404)
        if rel.status == "DETECTED":
            return self._err("RELEASE_NOT_ASSESSED",
                             f"Release {release_id} is still DETECTED; call record_release before assess_release_notification.")
        if rel.status == "NO_NOTICE_REQUIRED":
            return {"releaseId": release_id, "status": "NO_NOTICE_REQUIRED", "notifications": []}
        rel.status = "OPEN"
        existing = {n.notice_type: n for n in self._notifications_for(release_id)}
        release_date = rel.date_time_of_release[:10]
        followup = self._add_days(release_date, self.config.facility_profile.policy_windows.release_followup_days)
        for notice_type in rel.assessment.notices_required:
            if notice_type in existing:
                continue
            self.config.notification_seq += 1
            nid = f"NTF-{release_date[:4]}-{self.config.notification_seq:04d}"
            if notice_type == "SERc_LEPC_304":
                recipient = f"{self.config.facility_profile.lepc_name} / {self.config.facility_profile.serc_name}"
            else:
                recipient = "National Response Center"
            n = ReleaseNotification(
                notification_id=nid, release_id=release_id, notice_type=notice_type,
                recipient=recipient, immediate_due_date=release_date, followup_due_date=followup,
                status="IMMEDIATE_DUE",
            )
            self.config.release_notifications[nid] = n
        notifs = sorted(self._notifications_for(release_id), key=lambda x: x.notification_id)
        return {
            "releaseId": release_id,
            "status": rel.status,
            "notifications": [self._camel_notif(n) for n in notifs],
        }

    def _find_notification(self, release_id: str, notice_type: Optional[str] = None) -> Optional[ReleaseNotification]:
        for n in self._notifications_for(release_id):
            if notice_type is None or n.notice_type == notice_type:
                return n
        return None

    @tool
    def notify_serc_lepcr_304(self, release_id: str, immediate_sent_date: Optional[str] = None,
                              immediate_method: str = "PHONE") -> dict:
        """Record the immediate telephonic §304 notice to SERC/LEPC.

        Args:
            release_id: Owning release.
            immediate_sent_date: Date sent (defaults to today).
            immediate_method: PHONE or CDX_ONLINE.

        Returns:
            Updated notification.
        """
        rel = self.config.release_events.get(release_id)
        if rel is None:
            return self._err("RELEASE_NOT_FOUND", f"No release with id {release_id}.", 404)
        if rel.status not in ("OPEN", "NOTICE_REQUIRED"):
            return self._err("RELEASE_NOT_OPEN", "Release must be OPEN or NOTICE_REQUIRED before sending immediate notice.")
        if immediate_method not in ("PHONE", "CDX_ONLINE"):
            return self._err("INVALID_METHOD", "immediate_method must be PHONE or CDX_ONLINE")
        n = self._find_notification(release_id, "SERc_LEPC_304")
        if n is None:
            return self._err("NOTICE_NOT_REQUIRED", "No §304 notification was opened for this release.")
        if n.immediate_sent_date is not None:
            return self._err("IMMEDIATE_NOTICE_ALREADY_SENT",
                             f"The immediate §304 notice for {release_id} was already sent.")
        sent = immediate_sent_date or self._today()
        if not self._valid_date(sent):
            return self._err("INVALID_DATE", f"{immediate_sent_date} is not a valid date.")
        n.immediate_sent_date = sent
        n.immediate_method = immediate_method
        n.status = "FOLLOWUP_PENDING"
        return self._camel_notif(n)

    @tool
    def notify_nrc_103(self, release_id: str, immediate_sent_date: Optional[str] = None,
                       immediate_method: str = "PHONE") -> dict:
        """Record the immediate telephonic §103 notice to the National Response Center.

        Args:
            release_id: Owning release.
            immediate_sent_date: Date sent (defaults to today).
            immediate_method: PHONE or CDX_ONLINE.

        Returns:
            Updated notification.
        """
        rel = self.config.release_events.get(release_id)
        if rel is None:
            return self._err("RELEASE_NOT_FOUND", f"No release with id {release_id}.", 404)
        if rel.status not in ("OPEN", "NOTICE_REQUIRED"):
            return self._err("RELEASE_NOT_OPEN", "Release must be OPEN or NOTICE_REQUIRED before sending immediate notice.")
        if immediate_method not in ("PHONE", "CDX_ONLINE"):
            return self._err("INVALID_METHOD", "immediate_method must be PHONE or CDX_ONLINE")
        n = self._find_notification(release_id, "NRC_103")
        if n is None:
            return self._err("NOTICE_NOT_REQUIRED", "No §103 notification was opened for this release.")
        if n.immediate_sent_date is not None:
            return self._err("IMMEDIATE_NOTICE_ALREADY_SENT",
                             f"The immediate §103 notice for {release_id} was already sent.")
        sent = immediate_sent_date or self._today()
        if not self._valid_date(sent):
            return self._err("INVALID_DATE", f"{immediate_sent_date} is not a valid date.")
        n.immediate_sent_date = sent
        n.immediate_method = immediate_method
        n.status = "FOLLOWUP_PENDING"
        return self._camel_notif(n)

    @tool
    def submit_release_followup(self, release_id: str, notice_id: str,
                                followup_sent_date: Optional[str] = None,
                                followup_document_id: str = "") -> dict:
        """File the written follow-up for a release notice.

        Args:
            release_id: Owning release.
            notice_id: Notification to close.
            followup_sent_date: Date filed (defaults to today).
            followup_document_id: Written follow-up document id.

        Returns:
            Closed notification.
        """
        rel = self.config.release_events.get(release_id)
        if rel is None:
            return self._err("RELEASE_NOT_FOUND", f"No release with id {release_id}.", 404)
        n = self.config.release_notifications.get(notice_id)
        if n is None or n.release_id != release_id:
            return self._err("NOTIFICATION_NOT_FOUND", f"No notification {notice_id} for release {release_id}.", 404)
        if n.status in ("IMMEDIATE_DUE", "IMMEDIATE_SENT") and n.immediate_sent_date is None:
            return self._err("IMMEDIATE_NOTICE_NOT_SENT",
                             f"Cannot file the follow-up: the immediate {n.notice_type} notice for {notice_id} has not been sent.")
        if n.status == "CLOSED":
            return self._err("FOLLOWUP_ALREADY_SENT", f"Follow-up for {notice_id} was already filed.")
        sent = followup_sent_date or self._today()
        if not self._valid_date(sent):
            return self._err("INVALID_DATE", f"{followup_sent_date} is not a valid date.")
        n.followup_sent_date = sent
        n.followup_document_id = followup_document_id
        n.status = "CLOSED"
        if all(nn.status == "CLOSED" for nn in self._notifications_for(release_id)):
            rel.status = "CLOSED"
        return self._camel_notif(n)

    # -- Annual Tier II -----------------------------------------------------
    @tool
    def prepare_tier2(self, reporting_year: int) -> dict:
        """Assemble the annual Tier II report for a reporting year.

        Args:
            reporting_year: Calendar year being reported.

        Returns:
            Prepared Tier II report.
        """
        if reporting_year < 1 or reporting_year > 9999:
            return self._err("INVALID_YEAR", f"reporting_year must be a valid calendar year, got {reporting_year}.")
        existing_submitted = [r for r in self.config.tier2_reports.values()
                              if r.reporting_year == reporting_year and r.status == "SUBMITTED"]
        if existing_submitted:
            rid = existing_submitted[0].report_id
            return self._err("ALREADY_SUBMITTED", f"Tier II report {rid} for {reporting_year} is already SUBMITTED.")
        chemicals = []
        for cas in sorted(self.config.facility_chemicals):
            fc = self.config.facility_chemicals[cas]
            if not self._present_during_year_tier2(cas, reporting_year):
                continue
            planning, tier2 = self._derive_flags(cas, fc.max_amount_lb)
            if not tier2:
                continue
            fc.last_tier2_year = reporting_year
            chemicals.append(Tier2Chemical(
                cas_number=cas, chemical_name=fc.chemical_name, max_amount_lb=fc.max_amount_lb,
                average_daily_amount_lb=fc.average_daily_amount_lb, days_on_site=fc.days_on_site,
                storage_locations=fc.storage_locations,
            ))
        if not chemicals:
            return self._err("NO_REPORTABLE_CHEMICALS", f"No tier2-reportable chemicals for reporting year {reporting_year}.")
        # replace any existing PREPARED draft
        for rid in [k for k, r in self.config.tier2_reports.items() if r.reporting_year == reporting_year]:
            del self.config.tier2_reports[rid]
        self.config.tier2_seq += 1
        rid = f"TIERII-{reporting_year}-{self.config.tier2_seq:04d}"
        due = f"{reporting_year + 1}-03-01"
        p = self.config.facility_profile
        rep = TierIIReport(
            report_id=rid, reporting_year=reporting_year, due_date=due, chemicals=chemicals,
            serc=p.serc_name, lepc=p.lepc_name, fire_department=p.fire_department,
            status="PREPARED",
        )
        self.config.tier2_reports[rid] = rep
        return self._camel_tier2(rep)

    def _camel_tier2(self, r: TierIIReport) -> dict:
        return {
            "reportId": r.report_id,
            "reportingYear": r.reporting_year,
            "dueDate": r.due_date,
            "chemicals": [c.model_dump() for c in r.chemicals],
            "serc": r.serc,
            "lepc": r.lepc,
            "fireDepartment": r.fire_department,
            "status": r.status,
            "submittedDate": r.submitted_date,
            "submissionMethod": r.submission_method,
            "confirmationId": r.confirmation_id,
            "certifier": r.certifier,
        }

    @tool
    def submit_tier2(self, report_id: str, submitted_date: Optional[str] = None,
                     submission_method: str = "CDX", certifier: str = "") -> dict:
        """Submit a prepared Tier II report.

        Args:
            report_id: Tier II report id.
            submitted_date: Date submitted (defaults to today).
            submission_method: Submission method.
            certifier: Certifier name.

        Returns:
            Submitted report.
        """
        rep = self.config.tier2_reports.get(report_id)
        if rep is None:
            return self._err("REPORT_NOT_FOUND", f"No Tier II report {report_id}.", 404)
        if rep.status != "PREPARED":
            return self._err("NOT_PREPARED", f"Tier II report {report_id} is not in PREPARED state.")
        sent = submitted_date or self._today()
        if not self._valid_date(sent):
            return self._err("INVALID_DATE", f"{submitted_date} is not a valid date.")
        if sent > rep.due_date:
            return self._err("LATE_TIER2_SUBMISSION",
                             f"Tier II report {report_id} is due {rep.due_date}; submission on {sent} exceeds the statutory deadline.")
        rep.status = "SUBMITTED"
        rep.submitted_date = sent
        rep.submission_method = submission_method
        rep.certifier = certifier
        rep.confirmation_id = f"T2-{self.config.tier2_seq:06d}" if not rep.confirmation_id else rep.confirmation_id
        return self._camel_tier2(rep)

    @tool
    def list_tier2_reports(self, reporting_year: Optional[int] = None,
                           status: Optional[str] = None) -> dict:
        """List Tier II reports with optional filters.

        Args:
            reporting_year: Filter by year.
            status: Filter by PREPARED|SUBMITTED.

        Returns:
            Report summaries.
        """
        result = []
        for rid in sorted(self.config.tier2_reports):
            r = self.config.tier2_reports[rid]
            if reporting_year is not None and r.reporting_year != reporting_year:
                continue
            if status and r.status != status:
                continue
            result.append({
                "reportId": r.report_id,
                "reportingYear": r.reporting_year,
                "dueDate": r.due_date,
                "chemicalCount": len(r.chemicals),
                "status": r.status,
                "submittedDate": r.submitted_date,
                "confirmationId": r.confirmation_id,
            })
        return {"count": len(result), "reports": result}

    @tool
    def get_tier2_report(self, report_id: str) -> dict:
        """Fetch the full stored snapshot of one Tier II report.

        Returns the exact chemical rows captured when the report was prepared,
        so a filed report's figures can be traced against later inventory
        revisions without altering either record.

        Args:
            report_id: Tier II report identifier (for example TIERII-2025-0001).

        Returns:
            Full Tier II report including the chemicals snapshot list.
        """
        rep = self.config.tier2_reports.get(report_id)
        if rep is None:
            return self._err("TIER2_NOT_FOUND", f"No Tier II report with id {report_id}.", 404)
        return self._camel_tier2(rep)

    # -- Annual TRI ---------------------------------------------------------
    @tool
    def compute_tri_obligation(self, reporting_year: int) -> dict:
        """Determine TRI-reportable chemicals for a year and create REPORTABLE Form R rows.

        Args:
            reporting_year: Calendar year being reported.

        Returns:
            List of reportable chemicals with form ids.
        """
        if reporting_year < 1 or reporting_year > 9999:
            return self._err("INVALID_YEAR", f"reporting_year must be a valid calendar year, got {reporting_year}.")
        p = self.config.facility_profile
        eligible = (p.full_time_employees >= 10) and (310000 <= p.naics < 340000)
        if not eligible:
            return self._err("TRI_INELIGIBLE",
                             f"Facility is not TRI-eligible: NAICS {p.naics} is out of scope or FTE < 10.")
        reportable = []
        cas_list = []
        for cas in sorted(self.config.facility_chemicals):
            ref = self._ref(cas)
            if not (ref and ref.is_tri_listed):
                continue
            if not self._present_during_year(cas, reporting_year):
                continue
            profile = self.config.tri_profiles.get(cas)
            if profile is not None:
                activity_lb = profile.activity_lb
                activity = profile.activity
                if activity in ("MANUFACTURE", "PROCESS"):
                    threshold = ref.tri_manufacture_process_lb
                    basis = f"{threshold:,} lb manufacture/process"
                else:
                    threshold = ref.tri_otherwise_use_lb
                    basis = f"{threshold:,} lb otherwise-use"
            else:
                activity_lb = self.config.facility_chemicals[cas].max_amount_lb
                activity = "MANUFACTURE"
                threshold = ref.tri_manufacture_process_lb
                basis = f"{threshold:,} lb manufacture/process"
            has_release = any(r.cas_number == cas and r.date_time_of_release[:4] == str(reporting_year)
                              for r in self.config.release_events.values())
            threshold_met = activity_lb >= threshold
            if not (threshold_met or has_release):
                continue
            # idempotent: reuse existing form for this chemical-year
            form = next((f for f in self.config.tri_forms.values()
                         if f.reporting_year == reporting_year and f.cas_number == cas), None)
            if form is None:
                self.config.tri_seq += 1
                fid = f"TRI-{reporting_year}-FR-{self.config.tri_seq:03d}"
                form = TriFormR(form_id=fid, reporting_year=reporting_year,
                                due_date=f"{reporting_year + 1}-07-01",
                                cas_number=cas, chemical_name=ref.chemical_name,
                                activity=activity, threshold_basis=basis, status="REPORTABLE")
                self.config.tri_forms[fid] = form
            reportable.append({
                "casNumber": cas,
                "chemicalName": ref.chemical_name,
                "formId": form.form_id,
                "activity": activity,
                "thresholdBasis": basis,
                "thresholdMet": threshold_met,
                "status": form.status,
            })
        return {"reportingYear": reporting_year, "eligible": True, "reportableChemicals": reportable}

    @tool
    def prepare_form_r(self, reporting_year: int, cas_number: str) -> dict:
        """Draft a TriFormR for a reportable chemical-year.

        Args:
            reporting_year: Reporting year.
            cas_number: CAS.

        Returns:
            Drafted Form R.
        """
        form = next((f for f in self.config.tri_forms.values()
                     if f.reporting_year == reporting_year and f.cas_number == cas_number), None)
        if form is None or form.status == "SUBMITTED":
            return self._err("FORM_R_NOT_REPORTABLE",
                             f"No REPORTABLE Form R for {cas_number} ({reporting_year}); run compute_tri_obligation first.")
        if form.status == "SUBMITTED":
            return self._err("FORM_R_SUBMITTED", f"Form R {form.form_id} is already SUBMITTED.")
        # aggregate release quantities by media for the reporting year
        by_media = {}
        for r in self.config.release_events.values():
            if r.cas_number == cas_number and r.date_time_of_release[:4] == str(reporting_year):
                by_media[r.media] = by_media.get(r.media, 0.0) + r.quantity_released_lb
        releases = [FormRRelease(media=m, quantity_lb=q) for m, q in sorted(by_media.items())]
        profile = self.config.tri_profiles.get(cas_number)
        transfers = list(profile.offsite_transfers) if profile else []
        form.releases = releases
        form.offsite_transfers = transfers
        form.activity = profile.activity if profile else form.activity
        total_released = sum(r.quantity_lb for r in releases)
        recycled = sum(t.quantity_lb for t in transfers if t.type == "RECYCLING")
        treated = sum(t.quantity_lb for t in transfers if t.type == "TREATMENT")
        disposed = sum(t.quantity_lb for t in transfers if t.type in ("STORAGE", "DISPOSAL"))
        reduction = profile.reduction_lb if profile else 0
        form.waste_management = {
            "totalReleased": total_released,
            "recycledOffsite": recycled,
            "treatedOffsite": treated,
            "disposedOffsite": disposed,
            "sourceReduction": reduction,
        }
        form.status = "DRAFT"
        return self._camel_form(form)

    def _camel_form(self, f: TriFormR) -> dict:
        return {
            "formId": f.form_id,
            "reportingYear": f.reporting_year,
            "dueDate": f.due_date,
            "casNumber": f.cas_number,
            "chemicalName": f.chemical_name,
            "activity": f.activity,
            "thresholdBasis": f.threshold_basis,
            "releases": [r.model_dump() for r in f.releases],
            "offsiteTransfers": [t.model_dump() for t in f.offsite_transfers],
            "status": f.status,
            "submittedDate": f.submitted_date,
            "confirmationId": f.confirmation_id,
            "certifier": f.certifier,
            "wasteManagement": f.waste_management,
        }

    @tool
    def submit_form_r(self, form_id: str, submitted_date: Optional[str] = None,
                      certifier: str = "") -> dict:
        """Submit a drafted TRI Form R.

        Args:
            form_id: Form R id.
            submitted_date: Date submitted (defaults to today).
            certifier: Certifier name.

        Returns:
            Submitted form.
        """
        form = self.config.tri_forms.get(form_id)
        if form is None:
            return self._err("FORM_NOT_FOUND", f"No Form R {form_id}.", 404)
        if form.status != "DRAFT":
            return self._err("NOT_DRAFT", f"Form R {form_id} is not in DRAFT state.")
        sent = submitted_date or self._today()
        if not self._valid_date(sent):
            return self._err("INVALID_DATE", f"{submitted_date} is not a valid date.")
        if sent > form.due_date:
            return self._err("LATE_FORM_R_SUBMISSION",
                             f"Form R {form_id} is due {form.due_date}; submission on {sent} exceeds the statutory deadline.")
        form.status = "SUBMITTED"
        form.submitted_date = sent
        form.certifier = certifier
        form.confirmation_id = form.confirmation_id or f"CDX-{int(form_id[-3:]):08d}"
        return self._camel_form(form)

    @tool
    def list_tri_forms(self, reporting_year: Optional[int] = None,
                       status: Optional[str] = None) -> dict:
        """List TRI Form R rows with optional filters.

        Args:
            reporting_year: Filter by year.
            status: Filter by REPORTABLE|DRAFT|SUBMITTED.

        Returns:
            Form summaries.
        """
        result = []
        for fid in sorted(self.config.tri_forms):
            f = self.config.tri_forms[fid]
            if reporting_year is not None and f.reporting_year != reporting_year:
                continue
            if status and f.status != status:
                continue
            result.append({
                "formId": f.form_id,
                "reportingYear": f.reporting_year,
                "casNumber": f.cas_number,
                "chemicalName": f.chemical_name,
                "status": f.status,
                "dueDate": f.due_date,
            })
        return {"count": len(result), "forms": result}

    # -- Compliance ---------------------------------------------------------
    def _build_deadlines(self) -> List[dict]:
        today = self._d(self._today())
        p = self.config.facility_profile
        deadlines = []
        for r in self.config.tier2_reports.values():
            if r.status != "SUBMITTED":
                due = self._d(r.due_date)
                deadlines.append({
                    "deadlineId": f"DL-312-{r.report_id}",
                    "category": "TIER_II",
                    "subjectType": "TierIIReport",
                    "subjectId": r.report_id,
                    "obligation": f"File Tier II inventory for {r.reporting_year}",
                    "regulation": "40 CFR 370.30",
                    "basisDate": None,
                    "dueDate": r.due_date,
                    "daysRemaining": (due - today).days,
                    "status": "OPEN",
                })
        for f in self.config.tri_forms.values():
            if f.status != "SUBMITTED":
                due = self._d(f.due_date)
                deadlines.append({
                    "deadlineId": f"DL-372-{f.form_id}",
                    "category": "TRI",
                    "subjectType": "TriFormR",
                    "subjectId": f.form_id,
                    "obligation": f"File TRI Form R for {f.chemical_name} (reporting year {f.reporting_year})",
                    "regulation": "40 CFR 372.30",
                    "basisDate": None,
                    "dueDate": f.due_date,
                    "daysRemaining": (due - today).days,
                    "status": "OPEN",
                })
        for cas, fc in self.config.facility_chemicals.items():
            if fc.status != "ACTIVE":
                continue
            planning, _ = self._derive_flags(cas, fc.max_amount_lb)
            if planning and fc.planning_notification_date is None:
                due = self._d(self._today()) + timedelta(days=p.policy_windows.section302_notice_days)
                deadlines.append({
                    "deadlineId": f"DL-302-{cas}",
                    "category": "SECTION302",
                    "subjectType": "FacilityChemical",
                    "subjectId": cas,
                    "obligation": f"Submit §302 planning notification for {fc.chemical_name}",
                    "regulation": "40 CFR 355.30",
                    "basisDate": self._today(),
                    "dueDate": due.isoformat(),
                    "daysRemaining": (due - today).days,
                    "status": "OPEN",
                })
        for n in self.config.release_notifications.values():
            if n.status == "CLOSED":
                continue
            cat = "SECTION304" if n.notice_type == "SERc_LEPC_304" else "SECTION103"
            if n.immediate_sent_date is None:
                due = self._d(n.immediate_due_date)
                deadlines.append({
                    "deadlineId": f"DL-{cat}-{n.notification_id}",
                    "category": cat,
                    "subjectType": "ReleaseNotification",
                    "subjectId": n.notification_id,
                    "obligation": f"Immediate {n.notice_type} notice for {n.release_id}",
                    "regulation": "40 CFR 355.40(b)" if cat == "SECTION304" else "40 CFR 302.6",
                    "basisDate": n.immediate_due_date,
                    "dueDate": n.immediate_due_date,
                    "daysRemaining": (due - today).days,
                    "status": "OPEN",
                })
            else:
                due = self._d(n.followup_due_date)
                deadlines.append({
                    "deadlineId": f"DL-{cat}-{n.notification_id}",
                    "category": cat,
                    "subjectType": "ReleaseNotification",
                    "subjectId": n.notification_id,
                    "obligation": f"Written follow-up for §{cat[-3:]} release notice",
                    "regulation": "40 CFR 355.40(c)" if cat == "SECTION304" else "40 CFR 302.6(c)",
                    "basisDate": n.immediate_due_date,
                    "dueDate": n.followup_due_date,
                    "daysRemaining": (due - today).days,
                    "status": "OPEN",
                })
        # record retention (3 years) after submission/closure
        ret_years = p.policy_windows.record_retention_years
        for r in self.config.tier2_reports.values():
            if r.status == "SUBMITTED" and r.submitted_date:
                due = self._d(r.submitted_date) + timedelta(days=365 * ret_years)
                deadlines.append({
                    "deadlineId": f"DL-RR-{r.report_id}",
                    "category": "RECORD_RETENTION",
                    "subjectType": "TierIIReport",
                    "subjectId": r.report_id,
                    "obligation": f"Retain Tier II records for {r.reporting_year}",
                    "regulation": "40 CFR 370.37",
                    "basisDate": r.submitted_date,
                    "dueDate": due.isoformat(),
                    "daysRemaining": (due - today).days,
                    "status": "OPEN",
                })
        for f in self.config.tri_forms.values():
            if f.status == "SUBMITTED" and f.submitted_date:
                due = self._d(f.submitted_date) + timedelta(days=365 * ret_years)
                deadlines.append({
                    "deadlineId": f"DL-RR-{f.form_id}",
                    "category": "RECORD_RETENTION",
                    "subjectType": "TriFormR",
                    "subjectId": f.form_id,
                    "obligation": f"Retain TRI records for {f.chemical_name} ({f.reporting_year})",
                    "regulation": "40 CFR 372.85",
                    "basisDate": f.submitted_date,
                    "dueDate": due.isoformat(),
                    "daysRemaining": (due - today).days,
                    "status": "OPEN",
                })
        deadlines.sort(key=lambda d: (d["dueDate"], d["deadlineId"]))
        return deadlines

    @tool
    def list_deadlines(self, category: Optional[str] = None, horizon_days: Optional[int] = None,
                       include_overdue: bool = False, subject_id: Optional[str] = None) -> dict:
        """List the derived compliance deadline inventory.

        Args:
            category: Filter by category enum.
            horizon_days: Only deadlines with days_remaining <= horizon.
            include_overdue: Include overdue (days_remaining < 0).
            subject_id: Filter by subject identifier.

        Returns:
            Deadline list.
        """
        result = []
        for d in self._build_deadlines():
            if category and d["category"] != category:
                continue
            if subject_id and d["subjectId"] != subject_id:
                continue
            if horizon_days is not None and d["daysRemaining"] > horizon_days:
                continue
            if not include_overdue and d["daysRemaining"] < 0:
                continue
            result.append(d)
        return {"deadlines": result}

    @tool
    def check_compliance(self, as_of: Optional[str] = None) -> dict:
        """Produce a compliance audit against a date.

        Args:
            as_of: Audit date (defaults to facility today).

        Returns:
            Violations and warnings with regulatory citations.
        """
        audit = as_of or self._today()
        try:
            audit_date = self._d(audit)
        except ValueError:
            return self._err("INVALID_DATE", f"as_of '{as_of}' is not a valid date.")
        violations = []
        warnings = []
        for d in self._build_deadlines():
            days = d["daysRemaining"]
            item = {k: v for k, v in d.items() if k != "daysRemaining"}
            item["daysRemaining"] = days
            if days < 0:
                violations.append(item)
            elif days <= 30:
                warnings.append(item)
        return {"asOf": audit, "violations": violations, "warnings": warnings}


TOOL_CLASS = EpcraChemicalComplianceDesk