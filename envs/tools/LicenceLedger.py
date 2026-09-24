"""LicenceLedger — Irish commercial broadcasting licence & venue media pass management.

Simulates management of Irish commercial-premises broadcasting entitlements: the
RTÉ/An Post TV Licence, the GAA+ Commercial Premises Pass, and the regulatory
compliance dossier (notices, statutory declarations, inspection records, optional
IMRO/PPI music licence) that a venue must keep. The clock advances in day-ticks;
the core loop is renewal checks, validity/expiry tracking, and compliance
documentation. Hidden mechanics include the 11-month first-licence quirk, late
renewal backdating, annual PIN rotation, two-reminder + fixed-penalty enforcement,
probabilistic inspections, and the non-auto-renewing seasonal GAA+ pass.
"""

import calendar
import re
from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Module-level reference data
# ---------------------------------------------------------------------------

PREMI_TYPES = {
    "PUB_BAR", "HOTEL", "RESTAURANT", "GUESTHOUSE_BB", "GYM_LEISURE",
    "RETAIL", "OFFICE", "SPORTS_SOCIAL_CLUB", "CARE_FACILITY", "CINEMA",
}

PAYMENT_METHODS = ("POST_OFFICE", "ONLINE", "PHONE", "DIRECT_DEBIT", "STAMPS")
NOTICE_TYPES = ("RENEWAL_REMINDER", "FIRST_REMINDER", "SECOND_REMINDER", "FIXED_PENALTY_NOTICE", "PROSECUTION_NOTICE")
INSPECTION_OUTCOMES = ("LICENCE_PRODUCED", "NO_LICENCE_FOUND", "DECLARATION_VERIFIED", "NO_TV_FOUND", "UNABLE_TO_ACCESS")
DECLARATION_TYPES = ("NO_TV_HELD", "NO_SIGNAL_RECEIVING_EQUIPMENT")
TERRITORIES = ("IE", "GB", "ROW", "US_CA")
TARIFFS = ("PVFI", "PLVA", "HRNPD", "J", "HLC", "RS", "SP", "MH")
DOC_TYPES = (
    "TV_LICENCE_CERTIFICATE", "RENEWAL_NOTICE", "FIXED_PENALTY_NOTICE",
    "STATUTORY_DECLARATION", "INSPECTION_REPORT", "GAA_PASS_CONFIRMATION",
    "MUSIC_LICENCE_CONTRACT", "VAT_RECLAIM_FORM", "CORRESPONDENCE", "COMPLIANCE_REPORT",
)
ALLOWED_EXTENSIONS = (".pdf", ".jpg", ".jpeg", ".png", ".doc", ".docx")

TARIFF_APPLICABILITY = {
    "PVFI": {"PUB_BAR"},
    "PLVA": {"PUB_BAR"},
    "HRNPD": {"HOTEL", "RESTAURANT", "GUESTHOUSE_BB"},
    "J": {"SPORTS_SOCIAL_CLUB"},
    "HLC": {"GYM_LEISURE"},
    "RS": {"RETAIL", "OFFICE"},
    "SP": {"GUESTHOUSE_BB", "OFFICE", "RETAIL", "CARE_FACILITY"},
    "MH": {"HOTEL", "RESTAURANT", "OFFICE", "RETAIL", "GUESTHOUSE_BB"},
}

TARIFF_ROYALTY = {
    "PVFI": 361.81,
    "PLVA": 382.50,
    "HRNPD": 520.00,
    "J": 415.00,
    "HLC": 465.00,
    "RS": 210.00,
    "SP": 145.00,
    "MH": 95.00,
}

DEFAULT_SEASON_CALENDAR = {
    "Championship 2025": {"season_start": "2025-04-12", "season_end": "2025-07-31"},
    "Championship 2026": {"season_start": "2026-04-11", "season_end": "2026-07-31"},
    "Championship 2027": {"season_start": "2027-04-10", "season_end": "2027-07-31"},
    "Championship 2028": {"season_start": "2028-04-08", "season_end": "2028-07-31"},
    "Championship 2029": {"season_start": "2029-04-14", "season_end": "2029-07-31"},
}


def _parse_date(value: str) -> date:
    return date.fromisoformat(value)


def _add_months(d: date, months: int) -> date:
    total = d.month - 1 + months
    year = d.year + total // 12
    month = total % 12 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _first_licence_expiry(issue: date) -> date:
    total = issue.month - 1 + 11
    year = issue.year + total // 12
    month = total % 12 + 1
    return date(year, month, calendar.monthrange(year, month)[1])


def _add_business_days(d: date, n: int) -> date:
    cur = d
    added = 0
    while added < n:
        cur += timedelta(days=1)
        if cur.weekday() < 5:
            added += 1
    return cur


def _season_year(season: str) -> int:
    match = re.search(r"(\d{4})", season)
    return int(match.group(1)) if match else 2026


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class Business(BaseModel):
    """The legal entity that owns/operates the venues."""
    business_id: str = Field(..., description="Auto-generated unique id, prefix bus_.")
    name: str = Field(..., min_length=1, max_length=200, description="Registered legal name, unique.")
    cro_number: str = Field(..., pattern=r"^\d{6,8}$", description="Companies Registration Office number.")
    vat_number: Optional[str] = Field(default=None, pattern=r"^IE\d{7}[A-Za-z]$", description="Optional Irish VAT number, format IE1234567X.")
    registered_address: str = Field(..., min_length=1, max_length=300, description="Registered address.")
    contact_email: str = Field(..., description="Contact email.")
    contact_phone: str = Field(..., description="Contact phone.")
    created_at: str = Field(..., description="ISO 8601 creation timestamp.")


class Premises(BaseModel):
    """A single commercial address operating under a Business."""
    premises_id: str = Field(..., description="Auto-generated unique id, prefix pre_.")
    business_id: str = Field(..., description="FK to the owning Business.")
    name: str = Field(..., min_length=1, max_length=200, description="Venue trading name.")
    premises_type: str = Field(default="PUB_BAR", description="Venue category; drives IMRO/PPI tariff applicability and inspection frequency.")
    address_line1: str = Field(..., description="First address line.")
    address_line2: Optional[str] = Field(default=None, description="Second address line, optional.")
    city: str = Field(..., description="City.")
    eircode: str = Field(..., description="7-character Eircode, unique across all premises.")
    is_vat_registered: bool = Field(default=False, description="VAT registration flag; forced true when the owning Business has a vat_number.")
    has_tv_equipment: bool = Field(default=True, description="Whether the premises keeps TV receiving equipment.")
    status: str = Field(default="OPERATIONAL", description="OPERATIONAL or CLOSED.")
    notes: str = Field(default="", max_length=2000, description="Free text.")
    screens_gaa: bool = Field(default=True, description="Whether the venue screens GAA+ content (requires a Commercial Pass during the season).")
    plays_music: bool = Field(default=True, description="Whether the venue plays copyrighted music (requires an IMRO/PPI Dual Music Licence).")


class TvLicence(BaseModel):
    """The RTÉ/An Post television licence for one premises."""
    licence_id: str = Field(..., description="Auto-generated unique id, prefix tvl_.")
    reference_number: str = Field(..., pattern=r"^\d{17}$", description="17-digit TV reference number, unique.")
    premises_id: str = Field(..., description="FK to Premises; one active licence per premises.")
    holder_name: str = Field(..., min_length=1, max_length=100, description="Licence holder Name in full.")
    holder_address: str = Field(..., description="The licensed specified place.")
    issue_date: str = Field(..., description="ISO date the licence was issued.")
    expiry_date: str = Field(..., description="ISO date the licence expires.")
    status: str = Field(default="ACTIVE", description="ACTIVE, LAPSED, EXPIRED, REVOKED, or TRANSFERRED.")
    is_first_licence: bool = Field(default=False, description="True when not granted by renewal.")
    is_renewal: bool = Field(default=False, description="True when granted within the renewal window for the same holder and same place.")
    previous_licence_id: Optional[str] = Field(default=None, description="FK to the licence being renewed, nullable.")
    payment_method: str = Field(default="POST_OFFICE", description="POST_OFFICE, ONLINE, PHONE, DIRECT_DEBIT, or STAMPS.")
    fee_paid_eur: float = Field(default=160.0, ge=0, description="Flat yearly TV licence fee.")
    direct_debit_active: bool = Field(default=False, description="Whether direct debit instalments are active.")
    pin: str = Field(..., pattern=r"^\d{5}$", description="Current 5-digit PIN, regenerated yearly and printed on the Renewal Notice.")
    last_notice_issued_at: Optional[str] = Field(default=None, description="ISO timestamp of the most recent An Post notice.")
    created_at: str = Field(..., description="ISO 8601 creation timestamp.")
    updated_at: str = Field(..., description="ISO 8601 last-update timestamp.")


class RenewalNotice(BaseModel):
    """An Post enforcement correspondence for a TV licence."""
    notice_id: str = Field(..., description="Auto-generated unique id, prefix ntc_.")
    licence_id: str = Field(..., description="FK to TvLicence.")
    premises_id: str = Field(..., description="FK to Premises.")
    notice_type: str = Field(..., description="RENEWAL_REMINDER, FIRST_REMINDER, SECOND_REMINDER, FIXED_PENALTY_NOTICE, or PROSECUTION_NOTICE.")
    issue_date: str = Field(..., description="ISO date the notice was issued.")
    response_deadline: Optional[str] = Field(default=None, description="ISO response deadline (21 days after a FIXED_PENALTY_NOTICE).")
    amount_due_eur: float = Field(default=0.0, ge=0, description="Amount due; 53.33 for a FIXED_PENALTY_NOTICE.")
    status: str = Field(default="ISSUED", description="ISSUED, PAID, RESPONDED, IGNORED, or LAPSED.")
    response_date: Optional[str] = Field(default=None, description="ISO date the notice was responded to or paid.")
    notes: str = Field(default="", description="Free text.")


class InspectionEvent(BaseModel):
    """Record of an An Post inspector visit to a premises."""
    inspection_id: str = Field(..., description="Auto-generated unique id, prefix ins_.")
    premises_id: str = Field(..., description="FK to Premises.")
    licence_id: Optional[str] = Field(default=None, description="FK to TvLicence; null when no licence is on record.")
    inspection_date: str = Field(..., description="ISO date of the inspector visit.")
    outcome: str = Field(..., description="LICENCE_PRODUCED, NO_LICENCE_FOUND, DECLARATION_VERIFIED, NO_TV_FOUND, or UNABLE_TO_ACCESS.")
    notes: str = Field(default="", max_length=1000, description="Free text.")
    created_at: str = Field(..., description="ISO 8601 creation timestamp.")


class StatutoryDeclaration(BaseModel):
    """A no-TV/no-receiving-equipment statutory declaration."""
    declaration_id: str = Field(..., description="Auto-generated unique id, prefix dec_.")
    premises_id: str = Field(..., description="FK to Premises.")
    notice_id: Optional[str] = Field(default=None, description="FK to the initiating notice, nullable for self-initiated declarations.")
    declaration_type: str = Field(..., description="NO_TV_HELD or NO_SIGNAL_RECEIVING_EQUIPMENT.")
    submitted_date: str = Field(..., description="ISO date the declaration was submitted.")
    response_deadline: str = Field(..., description="ISO date, 21 days from the initiating notice (or submission when self-initiated).")
    status: str = Field(default="PENDING_VERIFICATION", description="PENDING_VERIFICATION, VERIFIED, REJECTED, or OVERDUE.")
    verified_date: Optional[str] = Field(default=None, description="ISO date when verified.")
    notes: str = Field(default="", description="Free text.")


class GaaPass(BaseModel):
    """A GAA+ Commercial Premises Pass for a season."""
    pass_id: str = Field(..., description="Auto-generated unique id, prefix gps_.")
    premises_id: str = Field(..., description="FK to Premises.")
    season: str = Field(..., description="Season label, e.g. Championship 2026; unique per premises per season.")
    territory: str = Field(default="IE", description="IE, GB, ROW, or US_CA.")
    purchase_date: str = Field(..., description="ISO date the pass was purchased.")
    season_start: str = Field(..., description="ISO date of the first exclusive match day of the season.")
    season_end: str = Field(..., description="ISO date of the end of the inter-county season.")
    price_eur: float = Field(default=300.0, ge=0, description="Commercial Premises Pass price, VAT included.")
    vat_amount: float = Field(default=57.38, ge=0, description="VAT content of the price; reclaimable for VAT-registered businesses.")
    status: str = Field(default="ACTIVE", description="ACTIVE, EXPIRED, or VOID. Does not auto-renew.")
    screens: int = Field(default=1, ge=1, description="Number of screens; values above 1 require supplier approval.")
    confirmation_ref: str = Field(..., description="Auto-generated confirmation reference.")
    purchase_channel: str = Field(default="GAA_PLUS_DIRECT", description="GAA_PLUS_DIRECT for IE/GB/ROW, PREMIUM_SPORTS for US_CA.")
    notes: str = Field(default="", description="Free text.")


class MusicLicence(BaseModel):
    """An optional IMRO/PPI Dual Music Licence."""
    licence_id: str = Field(..., description="Auto-generated unique id, prefix mus_.")
    premises_id: str = Field(..., description="FK to Premises.")
    tariff_code: str = Field(..., description="PVFI, PLVA, HRNPD, J, HLC, RS, SP, or MH.")
    licence_year: int = Field(..., ge=2000, description="Year the licence covers.")
    annual_royalty_eur: float = Field(..., ge=0, description="Annual royalty per the tariff table.")
    status: str = Field(default="ACTIVE", description="ACTIVE, LAPSED, or EXPIRED.")
    renewal_due_date: str = Field(..., description="ISO date, annual renewal.")
    notes: str = Field(default="", description="Free text.")


class ComplianceDocument(BaseModel):
    """A document in a premises' regulatory compliance dossier."""
    document_id: str = Field(..., description="Auto-generated unique id, prefix doc_.")
    premises_id: str = Field(..., description="FK to Premises.")
    document_type: str = Field(..., description="One of the compliance document types.")
    title: str = Field(..., min_length=1, max_length=200, description="Document title.")
    doc_ref: Optional[str] = Field(default=None, description="Optional reference, e.g. the licence reference number.")
    issue_date: str = Field(..., description="ISO date.")
    status: str = Field(default="CURRENT", description="CURRENT, SUPERSEDED, or ARCHIVED.")
    file_name: str = Field(..., description="File name with an allowed extension.")
    created_at: str = Field(..., description="ISO 8601 creation timestamp.")


class TransferRequest(BaseModel):
    """A pending 10-working-day TV licence address transfer."""
    transfer_id: str = Field(..., description="Auto-generated unique id, prefix trf_.")
    licence_id: str = Field(..., description="FK to TvLicence.")
    premises_id: str = Field(..., description="FK to Premises.")
    reference_number: str = Field(..., description="17-digit TV reference number.")
    new_eircode: str = Field(..., description="New premises Eircode.")
    new_address: str = Field(..., description="New specified place address.")
    evidence: str = Field(..., description="Evidence reference, e.g. utility bill or bank statement.")
    requested_date: str = Field(..., description="ISO date the transfer was requested.")
    effective_date: str = Field(..., description="ISO date the database update completes (10 working days later).")
    status: str = Field(default="PENDING", description="PENDING or COMPLETED.")


class VATReclaim(BaseModel):
    """A submitted VAT reclaim for a GAA+ pass."""
    reclaim_id: str = Field(..., description="Auto-generated unique id, prefix vat_.")
    pass_id: str = Field(..., description="FK to GaaPass.")
    premises_id: str = Field(..., description="FK to Premises.")
    season: str = Field(..., description="Season label.")
    vat_amount: float = Field(..., ge=0, description="VAT amount reclaimed.")
    status: str = Field(default="SUBMITTED", description="SUBMITTED.")
    submitted_date: str = Field(..., description="ISO date of submission.")


class GaaSeason(BaseModel):
    """Calendar dates for a GAA+ Championship season."""
    season_start: str = Field(..., description="ISO date of the first exclusive match day.")
    season_end: str = Field(..., description="ISO date of the end of the inter-county season.")


class LicenceLedgerState(BaseModel):
    """Top-level scenario model holding the full LicenceLedger state."""
    current_time: str = Field(default="2026-04-15T09:00:00Z", description="Current environment clock as an ISO-8601 timestamp.")
    rng_seed: int = Field(default=20260101, ge=0, description="Seed for deterministic inspection draws.")
    next_business_seq: int = Field(default=1, ge=0, description="Sequential id counter for Business.")
    next_premises_seq: int = Field(default=1, ge=0, description="Sequential id counter for Premises.")
    next_licence_seq: int = Field(default=1, ge=0, description="Sequential id counter for TvLicence.")
    next_notice_seq: int = Field(default=1, ge=0, description="Sequential id counter for RenewalNotice.")
    next_inspection_seq: int = Field(default=1, ge=0, description="Sequential id counter for InspectionEvent.")
    next_declaration_seq: int = Field(default=1, ge=0, description="Sequential id counter for StatutoryDeclaration.")
    next_pass_seq: int = Field(default=1, ge=0, description="Sequential id counter for GaaPass.")
    next_music_seq: int = Field(default=1, ge=0, description="Sequential id counter for MusicLicence.")
    next_document_seq: int = Field(default=1, ge=0, description="Sequential id counter for ComplianceDocument.")
    next_transfer_seq: int = Field(default=1, ge=0, description="Sequential id counter for TransferRequest.")
    next_reclaim_seq: int = Field(default=1, ge=0, description="Sequential id counter for VATReclaim.")
    reference_seq: int = Field(default=0, ge=0, description="Sequential counter for 17-digit TV reference numbers.")
    pin_seed: int = Field(default=1, ge=0, description="Sequential counter for 5-digit PIN generation.")
    businesses: Dict[str, Business] = Field(default_factory=dict, description="Businesses keyed by business_id.")
    premises: Dict[str, Premises] = Field(default_factory=dict, description="Premises keyed by premises_id.")
    tv_licences: Dict[str, TvLicence] = Field(default_factory=dict, description="TV licences keyed by licence_id.")
    notices: Dict[str, RenewalNotice] = Field(default_factory=dict, description="Renewal notices keyed by notice_id.")
    inspections: Dict[str, InspectionEvent] = Field(default_factory=dict, description="Inspection events keyed by inspection_id.")
    declarations: Dict[str, StatutoryDeclaration] = Field(default_factory=dict, description="Statutory declarations keyed by declaration_id.")
    gaa_passes: Dict[str, GaaPass] = Field(default_factory=dict, description="GAA+ passes keyed by pass_id.")
    music_licences: Dict[str, MusicLicence] = Field(default_factory=dict, description="Music licences keyed by licence_id.")
    compliance_documents: Dict[str, ComplianceDocument] = Field(default_factory=dict, description="Compliance documents keyed by document_id.")
    transfers: Dict[str, TransferRequest] = Field(default_factory=dict, description="Pending/completed transfers keyed by transfer_id.")
    vat_reclaims: Dict[str, VATReclaim] = Field(default_factory=dict, description="VAT reclaims keyed by pass_id.")
    season_calendar: Dict[str, GaaSeason] = Field(
        default_factory=lambda: {k: GaaSeason(**v) for k, v in DEFAULT_SEASON_CALENDAR.items()},
        description="GAA+ Championship season calendar keyed by season label.",
    )


DATABASE_SCHEMA = [
    Business,
    Premises,
    TvLicence,
    RenewalNotice,
    InspectionEvent,
    StatutoryDeclaration,
    GaaPass,
    MusicLicence,
    ComplianceDocument,
    TransferRequest,
    VATReclaim,
    GaaSeason,
    LicenceLedgerState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class LicenceLedger:
    """Simulated compliance manager for Irish commercial broadcasting entitlements."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = LicenceLedgerState(**config)

    # ------------------------------------------------------------------
    # Deterministic helpers
    # ------------------------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> str:
        return self.config.current_time[:10]

    def _parse_today_date(self) -> date:
        return _parse_date(self._today())

    def _timestamp(self, day: str) -> str:
        return f"{day}T09:00:00Z"

    def _resolve_date(self, value: Optional[str]) -> str:
        if value is None or value == "today":
            return self._today()
        return value

    def _next_id(self, prefix: str, attr: str, width: int = 4) -> str:
        seq = getattr(self.config, attr)
        setattr(self.config, attr, seq + 1)
        n = (seq * 7919) % (16 ** width)
        return f"{prefix}{n:0{width}x}"

    def _next_reference(self) -> str:
        ref = f"{40000000000000000 + self.config.reference_seq}"
        self.config.reference_seq += 1
        return ref

    def _next_pin(self) -> str:
        pin = f"{10000 + (self.config.pin_seed * 7919) % 90000:05d}"
        self.config.pin_seed += 1
        return pin

    def _licence_by_reference(self, reference_number: str):
        for lic in self.config.tv_licences.values():
            if lic.reference_number == reference_number:
                return lic
        return None

    def _active_licence_for_premises(self, premises_id: str):
        for lic in self.config.tv_licences.values():
            if lic.premises_id == premises_id and lic.status == "ACTIVE":
                return lic
        return None

    def _has_lapsed_licence(self, premises_id: str) -> bool:
        for lic in self.config.tv_licences.values():
            if lic.premises_id == premises_id and lic.status == "LAPSED":
                return True
        return False

    def _notice_of_type(self, licence_id: str, notice_type: str):
        for n in self.config.notices.values():
            if n.licence_id == licence_id and n.notice_type == notice_type:
                return n
        return None

    def _pending_declarations(self, premises_id: str) -> List[StatutoryDeclaration]:
        items = [
            d for d in self.config.declarations.values()
            if d.premises_id == premises_id and d.status in ("PENDING_VERIFICATION", "OVERDUE")
        ]
        items.sort(key=lambda d: (d.submitted_date, d.declaration_id))
        return items

    def _season_covering(self, d: date) -> Optional[str]:
        for label in sorted(self.config.season_calendar.keys()):
            cal = self.config.season_calendar[label]
            if _parse_date(cal.season_start) <= d <= _parse_date(cal.season_end):
                return label
        return None

    def _next_season(self, season_label: Optional[str]) -> Optional[str]:
        if season_label:
            candidate = f"Championship {_season_year(season_label) + 1}"
            return candidate if candidate in self.config.season_calendar else None
        today = self._parse_today_date()
        upcoming = [
            s for s in sorted(self.config.season_calendar.keys())
            if _parse_date(self.config.season_calendar[s].season_start) >= today
        ]
        if upcoming:
            return upcoming[0]
        return sorted(self.config.season_calendar.keys())[0] if self.config.season_calendar else None

    def _issue_notice(self, lic, notice_type: str, day: date, amount: float = 0.0, notes: str = ""):
        notice_id = self._next_id("ntc_", "next_notice_seq", 4)
        deadline = None
        if notice_type == "FIXED_PENALTY_NOTICE":
            deadline = (day + timedelta(days=21)).isoformat()
        notice = RenewalNotice(
            notice_id=notice_id,
            licence_id=lic.licence_id,
            premises_id=lic.premises_id,
            notice_type=notice_type,
            issue_date=day.isoformat(),
            response_deadline=deadline,
            amount_due_eur=amount,
            status="ISSUED",
            notes=notes,
        )
        self.config.notices[notice_id] = notice
        lic.last_notice_issued_at = self._timestamp(day.isoformat())
        lic.updated_at = self._timestamp(day.isoformat())
        return notice

    def _clear_fixed_penalties(self, premises_id: str, day: str, note: str) -> None:
        for notice in self.config.notices.values():
            if (
                notice.premises_id == premises_id
                and notice.notice_type == "FIXED_PENALTY_NOTICE"
                and notice.status == "ISSUED"
            ):
                notice.status = "PAID"
                notice.response_date = day
                notice.notes = (notice.notes + " " + note).strip()

    def _create_document(self, premises_id: str, document_type: str, title: str, doc_ref: Optional[str],
                         issue_date: str, file_name: str) -> ComplianceDocument:
        doc_id = self._next_id("doc_", "next_document_seq", 4)
        doc = ComplianceDocument(
            document_id=doc_id,
            premises_id=premises_id,
            document_type=document_type,
            title=title,
            doc_ref=doc_ref,
            issue_date=issue_date,
            status="CURRENT",
            file_name=file_name,
            created_at=self._timestamp(issue_date),
        )
        self.config.compliance_documents[doc_id] = doc
        return doc

    def _supersede_documents(self, premises_id: str, document_type: str) -> None:
        for doc in self.config.compliance_documents.values():
            if doc.premises_id == premises_id and doc.document_type == document_type and doc.status == "CURRENT":
                doc.status = "SUPERSEDED"

    def _licence_dict(self, lic, include_pin: bool = True, include_note: bool = False) -> dict:
        out = lic.model_dump()
        out.pop("updated_at", None)
        out.pop("last_notice_issued_at", None)
        if not include_pin:
            out.pop("pin", None)
        if include_note:
            out["note"] = "First licence valid until the end of the 11th month after the month of issue. Issued by An Post on behalf of the Minister."
        return out

    def _gaa_pass_dict(self, p) -> dict:
        out = p.model_dump()
        out.pop("notes", None)
        premises = self.config.premises.get(p.premises_id)
        out["vat_reclaimable"] = bool(premises and premises.is_vat_registered)
        return out

    # ------------------------------------------------------------------
    # Business and premises
    # ------------------------------------------------------------------

    @tool
    def register_business(self, name: str, cro_number: str, registered_address: str, contact_email: str,
                          contact_phone: str, vat_number: Optional[str] = None) -> dict:
        """Register a business entity.

        Args:
            name: Registered legal name (1-200 chars, unique).
            cro_number: Companies Registration Office number (6-8 digits).
            registered_address: Registered address.
            contact_email: Contact email.
            contact_phone: Contact phone.
            vat_number: Optional Irish VAT number in the form IE1234567X.

        Returns:
            The created Business record, or {"error": code} on refusal.
        """
        name = (name or "").strip()
        if not name or len(name) > 200:
            return {"error": "INVALID_NAME"}
        for b in self.config.businesses.values():
            if b.name.strip().lower() == name.lower():
                return {"error": "NAME_TAKEN"}
        if not re.fullmatch(r"\d{6,8}", (cro_number or "").strip()):
            return {"error": "INVALID_CRO"}
        if vat_number is not None and vat_number.strip() != "":
            if not re.fullmatch(r"IE\d{7}[A-Za-z]", vat_number.strip()):
                return {"error": "INVALID_VAT"}
        seq = self.config.next_business_seq
        self.config.next_business_seq += 1
        business = Business(
            business_id=f"bus_{seq}",
            name=name,
            cro_number=cro_number.strip(),
            vat_number=vat_number.strip() if vat_number else None,
            registered_address=registered_address,
            contact_email=contact_email,
            contact_phone=contact_phone,
            created_at=self._now(),
        )
        self.config.businesses[business.business_id] = business
        return business.model_dump()

    @tool
    def create_premises(self, business_id: str, name: str, address_line1: str, city: str, eircode: str,
                        premises_type: str = "PUB_BAR", address_line2: Optional[str] = None,
                        is_vat_registered: bool = False, has_tv_equipment: bool = True) -> dict:
        """Create a premises for a business.

        Args:
            business_id: Owning Business id.
            name: Venue trading name.
            address_line1: First address line.
            city: City.
            eircode: 7-character Eircode, unique.
            premises_type: Venue category.
            address_line2: Second address line, optional.
            is_vat_registered: VAT registration flag (forced true when the Business has a vat_number).
            has_tv_equipment: Whether the premises has TV equipment.

        Returns:
            The created Premises record, or {"error": code} on refusal.
        """
        business = self.config.businesses.get(business_id)
        if business is None:
            return {"error": "BUSINESS_NOT_FOUND"}
        name = (name or "").strip()
        if not name or len(name) > 200:
            return {"error": "INVALID_NAME"}
        if premises_type not in PREMI_TYPES:
            return {"error": "INVALID_PREMISES_TYPE"}
        norm_eircode = (eircode or "").replace(" ", "").upper()
        if len(norm_eircode) != 7:
            return {"error": "INVALID_EIRCODE"}
        for p in self.config.premises.values():
            if p.eircode.replace(" ", "").upper() == norm_eircode:
                return {"error": "DUPLICATE_EIRCODE"}
        is_vat = is_vat_registered or bool(business.vat_number)
        seq = self.config.next_premises_seq
        self.config.next_premises_seq += 1
        premises = Premises(
            premises_id=f"pre_{seq:03d}",
            business_id=business_id,
            name=name,
            premises_type=premises_type,
            address_line1=address_line1,
            address_line2=address_line2,
            city=city,
            eircode=eircode,
            is_vat_registered=is_vat,
            has_tv_equipment=has_tv_equipment,
            status="OPERATIONAL",
            notes="",
        )
        self.config.premises[premises.premises_id] = premises
        return premises.model_dump()

    # ------------------------------------------------------------------
    # TV licence lifecycle
    # ------------------------------------------------------------------

    @tool
    def purchase_tv_licence(self, premises_id: str, holder_name: str, payment_method: str = "POST_OFFICE",
                            payment_date: str = "today") -> dict:
        """Purchase a first-time TV licence for a premises.

        Args:
            premises_id: Premises to licence.
            holder_name: Licence holder Name in full.
            payment_method: POST_OFFICE, ONLINE, PHONE, DIRECT_DEBIT, or STAMPS.
            payment_date: Date of payment; defaults to today.

        Returns:
            The full TvLicence record, or {"error": code} on refusal.
        """
        premises = self.config.premises.get(premises_id)
        if premises is None:
            return {"error": "PREMISES_NOT_FOUND"}
        if premises.status != "OPERATIONAL":
            return {"error": "PREMISES_CLOSED"}
        if not premises.has_tv_equipment:
            return {"error": "NO_TV_EQUIPMENT"}
        if self._active_licence_for_premises(premises_id) is not None:
            return {"error": "LICENCE_ALREADY_ACTIVE"}
        if payment_method not in PAYMENT_METHODS:
            return {"error": "INVALID_PAYMENT_METHOD"}
        pdate = self._resolve_date(payment_date)
        expiry = _first_licence_expiry(_parse_date(pdate))
        licence_id = self._next_id("tvl_", "next_licence_seq", 6)
        ref = self._next_reference()
        pin = self._next_pin()
        ts = self._timestamp(pdate)
        address_parts = [premises.address_line1]
        if premises.address_line2:
            address_parts.append(premises.address_line2)
        address_parts.append(premises.city)
        address_parts.append(premises.eircode)
        lic = TvLicence(
            licence_id=licence_id,
            reference_number=ref,
            premises_id=premises_id,
            holder_name=holder_name,
            holder_address=", ".join(address_parts),
            issue_date=pdate,
            expiry_date=expiry.isoformat(),
            status="ACTIVE",
            is_first_licence=True,
            is_renewal=False,
            previous_licence_id=None,
            payment_method=payment_method,
            fee_paid_eur=160.0,
            direct_debit_active=(payment_method == "DIRECT_DEBIT"),
            pin=pin,
            last_notice_issued_at=None,
            created_at=ts,
            updated_at=ts,
        )
        self.config.tv_licences[licence_id] = lic
        for existing_lic in self.config.tv_licences.values():
            if existing_lic.premises_id == premises_id and existing_lic.status == "LAPSED":
                existing_lic.status = "EXPIRED"
                existing_lic.updated_at = ts
        self._supersede_documents(premises_id, "TV_LICENCE_CERTIFICATE")
        self._create_document(premises_id, "TV_LICENCE_CERTIFICATE", "TV Licence Certificate", ref, pdate, "tv-licence-certificate.pdf")
        return self._licence_dict(lic, include_pin=True, include_note=True)

    @tool
    def get_tv_licence(self, reference_number: str, holder_name: Optional[str] = None) -> dict:
        """Fetch a TV licence by its 17-digit reference number.

        Args:
            reference_number: 17-digit TV reference number.
            holder_name: Optional holder name; must match to reveal the PIN.

        Returns:
            The TV licence record (PIN included only when holder_name matches), or {"error": code}.
        """
        lic = self._licence_by_reference(reference_number)
        if lic is None:
            return {"error": "LICENCE_NOT_FOUND"}
        include_pin = (
            holder_name is not None
            and holder_name.strip().lower() == lic.holder_name.strip().lower()
        )
        return self._licence_dict(lic, include_pin=include_pin)

    @tool
    def list_tv_licences(self, premises_id: Optional[str] = None, status: Optional[str] = None,
                         page: int = 1, per_page: int = 20) -> dict:
        """List TV licences with optional filters and pagination.

        Args:
            premises_id: Optional premises filter.
            status: Optional status filter.
            page: Page number.
            per_page: Items per page.

        Returns:
            A paged dictionary of licence records.
        """
        items = [
            l for l in self.config.tv_licences.values()
            if (premises_id is None or l.premises_id == premises_id)
            and (status is None or l.status == status)
        ]
        items.sort(key=lambda l: (l.issue_date, l.reference_number))
        page = max(1, page)
        per_page = max(1, per_page)
        start = (page - 1) * per_page
        sliced = items[start:start + per_page]
        return {
            "items": [self._licence_dict(l, include_pin=True) for l in sliced],
            "page": page,
            "per_page": per_page,
            "total": len(items),
        }

    @tool
    def check_tv_licence_renewal(self, reference_number: str) -> dict:
        """Compute the renewal and enforcement state for a TV licence.

        Args:
            reference_number: 17-digit TV reference number.

        Returns:
            A renewal/enforcement report for the licence, or {"error": code}.
        """
        lic = self._licence_by_reference(reference_number)
        if lic is None:
            return {"error": "LICENCE_NOT_FOUND"}
        today = self._parse_today_date()
        expiry = _parse_date(lic.expiry_date)
        status = lic.status
        if status == "ACTIVE" and expiry < today:
            status = "LAPSED"
        days_to_expiry = (expiry - today).days
        window_start = _add_months(expiry, -1)
        window_end = _add_months(expiry, 12)
        window_open = window_start <= today <= window_end
        effective_start = (expiry + timedelta(days=1)).isoformat()
        effective_end = _add_months(expiry, 12).isoformat()
        notices = sorted(
            [n for n in self.config.notices.values() if n.licence_id == lic.licence_id],
            key=lambda n: (n.issue_date, n.notice_id),
        )
        active_types = [n.notice_type for n in notices if n.status in ("ISSUED", "IGNORED", "LAPSED")]
        if "PROSECUTION_NOTICE" in active_types:
            stage = "prosecution"
        elif "FIXED_PENALTY_NOTICE" in active_types:
            stage = "fixed-penalty"
        elif "SECOND_REMINDER" in active_types:
            stage = "second"
        elif "FIRST_REMINDER" in active_types:
            stage = "first"
        elif "RENEWAL_REMINDER" in active_types:
            stage = "renewal-reminder"
        else:
            stage = "none"
        return {
            "reference_number": lic.reference_number,
            "pin_required": "new PIN issued each year — printed on the current Renewal Notice",
            "status": status,
            "expiry_date": lic.expiry_date,
            "days_to_expiry": days_to_expiry,
            "renewal_window_open": window_open,
            "renewal_fee_eur": 160.0,
            "effective_start_date": effective_start,
            "effective_end_date": effective_end,
            "auth_required": {
                "online": "17-digit reference + 5-digit PIN",
                "phone": "17-digit reference",
                "post_office": "reminder notice barcode",
            },
            "enforcement_stage": stage,
            "notices_issued": [
                {"notice_id": n.notice_id, "notice_type": n.notice_type, "issue_date": n.issue_date, "status": n.status}
                for n in notices
            ],
        }

    @tool
    def renew_tv_licence(self, reference_number: str, pin: Optional[str] = None, payment_method: str = "POST_OFFICE",
                         payment_date: str = "today") -> dict:
        """Renew an existing TV licence.

        Args:
            reference_number: 17-digit TV reference number of the licence to renew.
            pin: Current 5-digit PIN, required for ONLINE/PHONE payment.
            payment_method: POST_OFFICE, ONLINE, PHONE, DIRECT_DEBIT, or STAMPS.
            payment_date: Date of payment; defaults to today.

        Returns:
            The new (successor) TvLicence, or {"error": code} on refusal.
        """
        lic = self._licence_by_reference(reference_number)
        if lic is None:
            return {"error": "LICENCE_NOT_FOUND"}
        if lic.status == "EXPIRED":
            return {"error": "LICENCE_ALREADY_RENEWED"}
        if lic.status not in ("ACTIVE", "LAPSED"):
            return {"error": "OUTSIDE_RENEWAL_WINDOW"}
        for other in self.config.tv_licences.values():
            if other.previous_licence_id == lic.licence_id:
                return {"error": "LICENCE_ALREADY_RENEWED"}
        if payment_method not in PAYMENT_METHODS:
            return {"error": "INVALID_PAYMENT_METHOD"}
        pdate = self._resolve_date(payment_date)
        expiry = _parse_date(lic.expiry_date)
        window_start = _add_months(expiry, -1)
        window_end = _add_months(expiry, 12)
        if _parse_date(pdate) < window_start or _parse_date(pdate) > window_end:
            return {"error": "OUTSIDE_RENEWAL_WINDOW"}
        if payment_method in ("ONLINE", "PHONE") and (pin is None or pin != lic.pin):
            return {"error": "INVALID_PIN"}
        new_expiry = _add_months(expiry, 12)
        new_licence_id = self._next_id("tvl_", "next_licence_seq", 6)
        new_ref = self._next_reference()
        new_pin = self._next_pin()
        ts = self._timestamp(pdate)
        new_lic = TvLicence(
            licence_id=new_licence_id,
            reference_number=new_ref,
            premises_id=lic.premises_id,
            holder_name=lic.holder_name,
            holder_address=lic.holder_address,
            issue_date=pdate,
            expiry_date=new_expiry.isoformat(),
            status="ACTIVE",
            is_first_licence=False,
            is_renewal=True,
            previous_licence_id=lic.licence_id,
            payment_method=payment_method,
            fee_paid_eur=160.0,
            direct_debit_active=(payment_method == "DIRECT_DEBIT"),
            pin=new_pin,
            last_notice_issued_at=None,
            created_at=ts,
            updated_at=ts,
        )
        self.config.tv_licences[new_licence_id] = new_lic
        lic.status = "EXPIRED"
        lic.updated_at = ts
        self._clear_fixed_penalties(lic.premises_id, pdate, "Fixed penalty cleared: TV licence renewed and licence evidence produced.")
        self._supersede_documents(lic.premises_id, "TV_LICENCE_CERTIFICATE")
        self._create_document(lic.premises_id, "TV_LICENCE_CERTIFICATE", "TV Licence Certificate", new_ref, pdate, "tv-licence-certificate.pdf")
        return self._licence_dict(new_lic, include_pin=True)

    @tool
    def transfer_tv_licence(self, reference_number: str, pin: Optional[str] = None, new_eircode: str = "",
                            new_address: str = "", evidence: str = "") -> dict:
        """Initiate a change of premises address for a TV licence.

        Args:
            reference_number: 17-digit TV reference number.
            pin: Current 5-digit PIN.
            new_eircode: New premises Eircode.
            new_address: New specified place address.
            evidence: Evidence reference, e.g. utility bill or bank statement.

        Returns:
            A TransferReceipt with the effective date, or {"error": code} on refusal.
        """
        lic = self._licence_by_reference(reference_number)
        if lic is None:
            return {"error": "LICENCE_NOT_FOUND"}
        if pin != lic.pin:
            return {"error": "INVALID_PIN"}
        if not evidence or not evidence.strip():
            return {"error": "MISSING_EVIDENCE"}
        premises = self.config.premises.get(lic.premises_id)
        norm_new = (new_eircode or "").replace(" ", "").upper()
        if len(norm_new) != 7:
            return {"error": "INVALID_EIRCODE"}
        if premises is not None and premises.eircode.replace(" ", "").upper() == norm_new:
            return {"error": "ADDRESS_SAME"}
        if new_address and new_address.strip().lower() == lic.holder_address.strip().lower():
            return {"error": "ADDRESS_SAME"}
        today = self._parse_today_date()
        effective = _add_business_days(today, 10)
        transfer_id = self._next_id("trf_", "next_transfer_seq", 4)
        tr = TransferRequest(
            transfer_id=transfer_id,
            licence_id=lic.licence_id,
            premises_id=lic.premises_id,
            reference_number=reference_number,
            new_eircode=new_eircode,
            new_address=new_address,
            evidence=evidence,
            requested_date=today.isoformat(),
            effective_date=effective.isoformat(),
            status="PENDING",
        )
        self.config.transfers[transfer_id] = tr
        return {
            "reference_number": reference_number,
            "new_eircode": new_eircode,
            "new_address": new_address,
            "evidence": evidence,
            "effective_date": effective.isoformat(),
            "status": "PENDING",
        }

    # ------------------------------------------------------------------
    # Declarations, notices, inspections
    # ------------------------------------------------------------------

    @tool
    def file_statutory_declaration(self, premises_id: str, declaration_type: str, notice_id: Optional[str] = None) -> dict:
        """File a no-TV/no-receiving-equipment statutory declaration.

        Args:
            premises_id: Premises making the declaration.
            declaration_type: NO_TV_HELD or NO_SIGNAL_RECEIVING_EQUIPMENT.
            notice_id: Optional initiating notice id.

        Returns:
            The created StatutoryDeclaration, or {"error": code} on refusal.
        """
        premises = self.config.premises.get(premises_id)
        if premises is None:
            return {"error": "PREMISES_NOT_FOUND"}
        if declaration_type not in DECLARATION_TYPES:
            return {"error": "INVALID_DECLARATION_TYPE"}
        if self._active_licence_for_premises(premises_id) is not None:
            return {"error": "ACTIVE_TV_LICENCE"}
        submitted = self._today()
        if notice_id is not None:
            initiating = self.config.notices.get(notice_id)
            if initiating is None or initiating.notice_type not in ("RENEWAL_REMINDER", "FIRST_REMINDER", "SECOND_REMINDER", "FIXED_PENALTY_NOTICE"):
                return {"error": "NO_INITIATING_NOTICE"}
            if initiating.premises_id != premises_id:
                return {"error": "NO_INITIATING_NOTICE"}
            deadline = (_parse_date(initiating.issue_date) + timedelta(days=21)).isoformat()
        else:
            deadline = (_parse_date(submitted) + timedelta(days=21)).isoformat()
        premises.has_tv_equipment = False
        decl_id = self._next_id("dec_", "next_declaration_seq", 4)
        dec = StatutoryDeclaration(
            declaration_id=decl_id,
            premises_id=premises_id,
            notice_id=notice_id,
            declaration_type=declaration_type,
            submitted_date=submitted,
            response_deadline=deadline,
            status="PENDING_VERIFICATION",
            verified_date=None,
            notes="",
        )
        self.config.declarations[decl_id] = dec
        self._create_document(premises_id, "STATUTORY_DECLARATION", "Statutory Declaration", decl_id, submitted, "statutory-declaration.pdf")
        return dec.model_dump()

    @tool
    def list_notices(self, premises_id: Optional[str] = None, licence_id: Optional[str] = None,
                     status: Optional[str] = None) -> list:
        """List renewal notices, oldest first.

        Args:
            premises_id: Optional premises filter.
            licence_id: Optional licence filter.
            status: Optional notice status filter.

        Returns:
            A list of RenewalNotice records.
        """
        items = [
            n for n in self.config.notices.values()
            if (premises_id is None or n.premises_id == premises_id)
            and (licence_id is None or n.licence_id == licence_id)
            and (status is None or n.status == status)
        ]
        items.sort(key=lambda n: (n.issue_date, n.notice_id))
        result = []
        for n in items:
            d = n.model_dump()
            d["note"] = d.pop("notes")
            result.append(d)
        return result

    @tool
    def respond_to_fixed_penalty(self, notice_id: str, action: str) -> dict:
        """Respond to a FIXED_PENALTY_NOTICE within its 21-day window.

        Args:
            notice_id: FIXED_PENALTY_NOTICE id.
            action: PAY, SUBMIT_DECLARATION, or RENEW.

        Returns:
            The updated notice outcome, or {"error": code} on refusal.
        """
        notice = self.config.notices.get(notice_id)
        if notice is None:
            return {"error": "NOTICE_NOT_FOUND"}
        if notice.notice_type != "FIXED_PENALTY_NOTICE":
            return {"error": "WRONG_NOTICE_TYPE"}
        if notice.status != "ISSUED":
            return {"error": "NOTICE_LAPSED"}
        today = self._today()
        if _parse_date(today) > _parse_date(notice.response_deadline):
            notice.status = "LAPSED"
            return {"error": "NOTICE_LAPSED"}
        if action == "PAY":
            active = self._active_licence_for_premises(notice.premises_id)
            if active is None:
                return {"error": "NO_LICENCE_EVIDENCE"}
            notice.status = "PAID"
            notice.response_date = today
            notice.notes = "Fixed penalty paid with evidence of a current TV licence for the premises."
            return {
                "notice_id": notice_id,
                "status": "PAID",
                "response_date": today,
                "amount_paid_eur": 53.33,
                "offence_cleared": True,
            }
        if action == "SUBMIT_DECLARATION":
            if self._active_licence_for_premises(notice.premises_id) is not None:
                return {"error": "ACTIVE_TV_LICENCE"}
            result = self.file_statutory_declaration(notice.premises_id, "NO_TV_HELD", notice_id)
            if "error" in result:
                return result
            notice.status = "RESPONDED"
            notice.response_date = today
            notice.notes = "Responded by filing a statutory declaration (no TV held)."
            return {
                "notice_id": notice_id,
                "status": "RESPONDED",
                "response_date": today,
                "amount_paid_eur": 0.0,
                "offence_cleared": True,
                "declaration_id": result["declaration_id"],
            }
        if action == "RENEW":
            lic = self.config.tv_licences.get(notice.licence_id)
            if lic is None:
                return {"error": "NO_LICENCE_EVIDENCE"}
            active = self._active_licence_for_premises(notice.premises_id)
            if active is not None:
                notice.status = "PAID"
                notice.response_date = today
                notice.notes = "Fixed penalty cleared: evidence of current TV licence produced."
                return {
                    "notice_id": notice_id,
                    "status": "PAID",
                    "response_date": today,
                    "amount_paid_eur": 0.0,
                    "offence_cleared": True,
                    "renewal_reference_number": active.reference_number,
                }
            result = self.renew_tv_licence(lic.reference_number, None, "POST_OFFICE", today)
            if "error" in result:
                return result
            return {
                "notice_id": notice_id,
                "status": "PAID",
                "response_date": today,
                "amount_paid_eur": 0.0,
                "offence_cleared": True,
                "renewal_reference_number": result["reference_number"],
            }
        return {"error": "INVALID_ACTION"}

    @tool
    def list_inspections(self, premises_id: str) -> list:
        """List inspection events for a premises.

        Args:
            premises_id: Premises to list inspections for.

        Returns:
            A list of InspectionEvent records.
        """
        items = [i for i in self.config.inspections.values() if i.premises_id == premises_id]
        items.sort(key=lambda i: (i.inspection_date, i.inspection_id))
        return [i.model_dump() for i in items]

    # ------------------------------------------------------------------
    # GAA+ Commercial Pass
    # ------------------------------------------------------------------

    def _purchase_gaa_pass(self, premises_id: str, season: str, territory: str, screens: int,
                           purchase_date: str, supplier_approved: bool, duplicate_error: str) -> dict:
        premises = self.config.premises.get(premises_id)
        if premises is None:
            return {"error": "PREMISES_NOT_FOUND"}
        if season not in self.config.season_calendar:
            return {"error": "UNKNOWN_SEASON"}
        if territory not in TERRITORIES:
            return {"error": "INVALID_TERRITORY"}
        if screens > 1 and not supplier_approved:
            return {"error": "MULTI_SCREEN_NOT_APPROVED"}
        existing = [p for p in self.config.gaa_passes.values() if p.premises_id == premises_id and p.season == season]
        if duplicate_error == "PASS_ALREADY_ACTIVE":
            if any(p.status == "ACTIVE" for p in existing):
                return {"error": "PASS_ALREADY_ACTIVE"}
        else:
            if existing:
                return {"error": "SEASON_ALREADY_COVERED"}
        pdate = self._resolve_date(purchase_date)
        cal = self.config.season_calendar[season]
        channel = "PREMIUM_SPORTS" if territory == "US_CA" else "GAA_PLUS_DIRECT"
        year = _season_year(season)
        seq = self.config.next_pass_seq
        pass_id = self._next_id("gps_", "next_pass_seq", 4)
        confirm = f"GAA-CP-{year}-{10000 + (seq * 7919) % 90000:05d}"
        pass_obj = GaaPass(
            pass_id=pass_id,
            premises_id=premises_id,
            season=season,
            territory=territory,
            purchase_date=pdate,
            season_start=cal.season_start,
            season_end=cal.season_end,
            price_eur=300.0,
            vat_amount=57.38,
            status="ACTIVE",
            screens=screens,
            confirmation_ref=confirm,
            purchase_channel=channel,
            notes="",
        )
        self.config.gaa_passes[pass_id] = pass_obj
        self._supersede_documents(premises_id, "GAA_PASS_CONFIRMATION")
        self._create_document(premises_id, "GAA_PASS_CONFIRMATION", "GAA+ Commercial Pass Confirmation", confirm, pdate, "gaa-pass-confirmation.pdf")
        out = self._gaa_pass_dict(pass_obj)
        if duplicate_error == "PASS_ALREADY_ACTIVE":
            out["note"] = "Seasonal, non-renewing pass. Includes ~40 exclusive Championship games in Ireland; screening requires a Commercial Pass. Does not auto-renew."
        return out

    @tool
    def purchase_gaa_pass(self, premises_id: str, season: str, territory: str = "IE", screens: int = 1,
                          purchase_date: str = "today", supplier_approved: bool = False) -> dict:
        """Purchase a GAA+ Commercial Pass for a season.

        Args:
            premises_id: Premises purchasing the pass.
            season: Season label, e.g. Championship 2026.
            territory: IE, GB, ROW, or US_CA.
            screens: Number of screens; >1 requires supplier approval.
            purchase_date: Date of purchase; defaults to today.
            supplier_approved: Supplier approval flag for multi-screen passes.

        Returns:
            The GaaPass record, or {"error": code} on refusal.
        """
        return self._purchase_gaa_pass(premises_id, season, territory, screens, purchase_date, supplier_approved, "PASS_ALREADY_ACTIVE")

    @tool
    def get_gaa_pass(self, pass_id: str) -> dict:
        """Fetch a single GAA+ pass by pass_id.

        Args:
            pass_id: Pass id.

        Returns:
            The GaaPass record, or {"error": code}.
        """
        p = self.config.gaa_passes.get(pass_id)
        if p is None:
            return {"error": "PASS_NOT_FOUND"}
        return self._gaa_pass_dict(p)

    @tool
    def list_gaa_passes(self, premises_id: Optional[str] = None, season: Optional[str] = None,
                        status: Optional[str] = None) -> list:
        """List GAA+ passes with optional filters.

        Args:
            premises_id: Optional premises filter.
            season: Optional season filter.
            status: Optional status filter.

        Returns:
            A list of GaaPass records.
        """
        items = [
            p for p in self.config.gaa_passes.values()
            if (premises_id is None or p.premises_id == premises_id)
            and (season is None or p.season == season)
            and (status is None or p.status == status)
        ]
        items.sort(key=lambda p: (p.season, p.pass_id))
        return [self._gaa_pass_dict(p) for p in items]

    @tool
    def check_gaa_pass_validity(self, pass_id: str, date: str = "today") -> dict:
        """Check whether a GAA+ pass authorises screening on a given date.

        Args:
            pass_id: Pass id.
            date: Date to check; defaults to today.

        Returns:
            A validity report, or {"error": code}.
        """
        p = self.config.gaa_passes.get(pass_id)
        if p is None:
            return {"error": "PASS_NOT_FOUND"}
        d = _parse_date(self._resolve_date(date))
        s_start = _parse_date(p.season_start)
        s_end = _parse_date(p.season_end)
        covering = self._season_covering(d)
        in_season = s_start <= d <= s_end
        valid = p.status == "ACTIVE" and in_season and (covering is None or covering == p.season)
        if valid:
            days_remaining = (s_end - d).days
            reason = f"Pass ACTIVE for {p.season} on {d.isoformat()}. Screening permitted. Does not auto-renew."
        else:
            days_remaining = 0
            if p.status != "ACTIVE":
                reason = f"Pass is {p.status}. Screening GAA+ at a commercial outlet without an ACTIVE Commercial Pass is not permitted."
            elif d < s_start:
                reason = f"Pass for {p.season} is not yet valid — the season starts on {p.season_start}."
            elif d > s_end:
                next_season = self._next_season(p.season)
                next_text = f"No pass purchased for the {next_season} season. " if next_season else ""
                reason = f"Pass covered {p.season} only (seasonal, non-renewing). It expired on {p.season_end}. {next_text}Screening GAA+ at a commercial outlet without a Commercial Pass is not permitted."
            else:
                reason = f"Pass covered {p.season} only (seasonal, non-renewing). Screening GAA+ at a commercial outlet without a Commercial Pass is not permitted."
        return {
            "pass_id": pass_id,
            "date": d.isoformat(),
            "valid": valid,
            "reason": reason,
            "season": p.season,
            "season_start": p.season_start,
            "season_end": p.season_end,
            "days_remaining": days_remaining,
            "auto_renews": False,
            "screening_allowed": valid,
        }

    @tool
    def renew_gaa_pass(self, premises_id: str, season: str, territory: str = "IE", screens: int = 1,
                       purchase_date: str = "today", supplier_approved: bool = False) -> dict:
        """Purchase the next season's GAA+ Commercial Pass.

        Args:
            premises_id: Premises purchasing the pass.
            season: New season label, e.g. Championship 2027.
            territory: IE, GB, ROW, or US_CA.
            screens: Number of screens.
            purchase_date: Date of purchase; defaults to today.
            supplier_approved: Supplier approval flag for multi-screen passes.

        Returns:
            The new GaaPass record, or {"error": code} on refusal.
        """
        premises = self.config.premises.get(premises_id)
        if premises is None:
            return {"error": "PREMISES_NOT_FOUND"}
        if season not in self.config.season_calendar:
            return {"error": "UNKNOWN_SEASON"}
        if any(p.premises_id == premises_id and p.season == season for p in self.config.gaa_passes.values()):
            return {"error": "SEASON_ALREADY_COVERED"}
        return self._purchase_gaa_pass(premises_id, season, territory, screens, purchase_date, supplier_approved, "SEASON_ALREADY_COVERED")

    # ------------------------------------------------------------------
    # VAT reclaim, music licence, compliance documents
    # ------------------------------------------------------------------

    @tool
    def submit_vat_reclaim(self, pass_id: str) -> dict:
        """Submit a VAT reclaim for a GAA+ pass.

        Args:
            pass_id: GAA+ pass id.

        Returns:
            A VATReclaim record, or {"error": code} on refusal.
        """
        p = self.config.gaa_passes.get(pass_id)
        if p is None:
            return {"error": "PASS_NOT_FOUND"}
        premises = self.config.premises.get(p.premises_id)
        business = self.config.businesses.get(premises.business_id) if premises else None
        vat_ok = (premises is not None and premises.is_vat_registered) or (business is not None and bool(business.vat_number))
        if not vat_ok:
            return {"error": "NOT_VAT_REGISTERED"}
        if pass_id in self.config.vat_reclaims:
            return {"error": "ALREADY_RECLAIMED"}
        reclaim_id = self._next_id("vat_", "next_reclaim_seq", 4)
        today = self._today()
        reclaim = VATReclaim(
            reclaim_id=reclaim_id,
            pass_id=pass_id,
            premises_id=p.premises_id,
            season=p.season,
            vat_amount=p.vat_amount,
            status="SUBMITTED",
            submitted_date=today,
        )
        self.config.vat_reclaims[pass_id] = reclaim
        self._create_document(p.premises_id, "VAT_RECLAIM_FORM", "GAA+ Pass VAT Reclaim Form", pass_id, today, "vat-reclaim-form.pdf")
        return {"pass_id": pass_id, "season": p.season, "vat_amount": p.vat_amount, "status": "SUBMITTED"}

    @tool
    def purchase_music_licence(self, premises_id: str, tariff_code: str, licence_year: int) -> dict:
        """Purchase an optional IMRO/PPI Dual Music Licence.

        Args:
            premises_id: Premises to licence.
            tariff_code: PVFI, PLVA, HRNPD, J, HLC, RS, SP, or MH.
            licence_year: Year the licence covers.

        Returns:
            The MusicLicence record, or {"error": code} on refusal.
        """
        premises = self.config.premises.get(premises_id)
        if premises is None:
            return {"error": "PREMISES_NOT_FOUND"}
        if tariff_code not in TARIFFS:
            return {"error": "INVALID_TARIFF"}
        if premises.premises_type not in TARIFF_APPLICABILITY.get(tariff_code, set()):
            return {"error": "TARIFF_INAPPLICABLE"}
        if any(m.premises_id == premises_id and m.licence_year == licence_year for m in self.config.music_licences.values()):
            return {"error": "LICENCE_EXISTS"}
        music_id = self._next_id("mus_", "next_music_seq", 4)
        royalty = TARIFF_ROYALTY.get(tariff_code, 0.0)
        mus = MusicLicence(
            licence_id=music_id,
            premises_id=premises_id,
            tariff_code=tariff_code,
            licence_year=licence_year,
            annual_royalty_eur=royalty,
            status="ACTIVE",
            renewal_due_date=f"{licence_year + 1}-01-01",
            notes="",
        )
        self.config.music_licences[music_id] = mus
        self._supersede_documents(premises_id, "MUSIC_LICENCE_CONTRACT")
        self._create_document(premises_id, "MUSIC_LICENCE_CONTRACT", "IMRO/PPI Dual Music Licence Contract", music_id, f"{licence_year}-01-01", "music-licence-contract.pdf")
        return mus.model_dump()

    @tool
    def upload_compliance_document(self, premises_id: str, document_type: str, title: str, doc_ref: Optional[str] = None,
                                   issue_date: str = "today", file_name: str = "") -> dict:
        """Add a compliance document to a premises dossier.

        Args:
            premises_id: Premises owning the document.
            document_type: One of the compliance document types.
            title: Document title, 1-200 chars.
            doc_ref: Optional reference, e.g. the licence reference number.
            issue_date: Issue date; defaults to today.
            file_name: File name with an allowed extension.

        Returns:
            The created ComplianceDocument, or {"error": code} on refusal.
        """
        if self.config.premises.get(premises_id) is None:
            return {"error": "PREMISES_NOT_FOUND"}
        if document_type not in DOC_TYPES:
            return {"error": "INVALID_DOCUMENT_TYPE"}
        low = (file_name or "").lower()
        if not any(low.endswith(ext) for ext in ALLOWED_EXTENSIONS):
            return {"error": "INVALID_FILE_TYPE"}
        idate = self._resolve_date(issue_date)
        doc = self._create_document(premises_id, document_type, title, doc_ref, idate, file_name)
        return doc.model_dump()

    @tool
    def list_compliance_documents(self, premises_id: str, document_type: Optional[str] = None,
                                  status: Optional[str] = None) -> list:
        """List compliance documents for a premises.

        Args:
            premises_id: Premises to list documents for.
            document_type: Optional document type filter.
            status: Optional status filter.

        Returns:
            A list of ComplianceDocument records.
        """
        items = [
            d for d in self.config.compliance_documents.values()
            if d.premises_id == premises_id
            and (document_type is None or d.document_type == document_type)
            and (status is None or d.status == status)
        ]
        items.sort(key=lambda d: (d.created_at, d.document_id))
        return [d.model_dump() for d in items]

    # ------------------------------------------------------------------
    # Compliance dossier
    # ------------------------------------------------------------------

    @tool
    def get_compliance_dossier(self, premises_id: str) -> dict:
        """Build the regulatory compliance report for a premises.

        Args:
            premises_id: Premises to report on.

        Returns:
            A ComplianceReport with entitlements, enforcement, document checklist,
            compliance_status, risk_level and gaps, or {"error": code}.
        """
        premises = self.config.premises.get(premises_id)
        if premises is None:
            return {"error": "PREMISES_NOT_FOUND"}
        today = self._parse_today_date()
        lics = [l for l in self.config.tv_licences.values() if l.premises_id == premises_id]
        active = self._active_licence_for_premises(premises_id)
        latest = active
        if latest is None and lics:
            latest = max(lics, key=lambda l: (l.issue_date, l.licence_id))

        if latest is not None:
            expiry = _parse_date(latest.expiry_date)
            tv_status = latest.status
            if tv_status == "ACTIVE" and expiry < today:
                tv_status = "LAPSED"
            tv_expiry = latest.expiry_date
            window_start = _add_months(expiry, -1)
            window_end = _add_months(expiry, 12)
            tv_window = window_start <= today <= window_end
        else:
            tv_status = "NOT_HELD"
            tv_expiry = None
            tv_window = False
        verified_decl = any(d.premises_id == premises_id and d.status == "VERIFIED" for d in self.config.declarations.values())
        tv_ok = (tv_status == "ACTIVE") or verified_decl

        passes = [p for p in self.config.gaa_passes.values() if p.premises_id == premises_id]
        latest_pass = max(passes, key=lambda p: (p.season, p.pass_id)) if passes else None
        covering_season = self._season_covering(today)
        next_available = self._next_season(latest_pass.season if latest_pass else None)
        gaa_season = latest_pass.season if latest_pass else None
        gaa_pass_status = latest_pass.status if latest_pass else "NOT_HELD"
        has_active_for_covering = covering_season is not None and any(
            p.premises_id == premises_id and p.season == covering_season and p.status == "ACTIVE" for p in passes
        )
        gaa_gap = False
        gaa_minor = False
        if premises.screens_gaa:
            if covering_season is not None:
                if not has_active_for_covering:
                    gaa_gap = True
            else:
                if next_available is not None:
                    has_next = any(p.premises_id == premises_id and p.season == next_available and p.status == "ACTIVE" for p in passes)
                    if not has_next:
                        gaa_minor = True

        musics = [m for m in self.config.music_licences.values() if m.premises_id == premises_id]
        latest_music = max(musics, key=lambda m: (m.licence_year, m.licence_id)) if musics else None
        music_status = None
        music_tariff = None
        music_renewal_due = None
        if latest_music is not None:
            music_status = latest_music.status
            if music_status == "ACTIVE" and _parse_date(latest_music.renewal_due_date) < today:
                music_status = "LAPSED"
            music_tariff = latest_music.tariff_code
            music_renewal_due = latest_music.renewal_due_date
        music_ok = (not premises.plays_music) or (music_status == "ACTIVE")

        notices = sorted(
            [n for n in self.config.notices.values() if n.premises_id == premises_id],
            key=lambda n: (n.issue_date, n.notice_id),
        )
        has_fpn_or_prosecution = any(
            n.notice_type in ("FIXED_PENALTY_NOTICE", "PROSECUTION_NOTICE") and n.status in ("ISSUED", "IGNORED", "LAPSED")
            for n in notices
        )
        decls = sorted(
            [d for d in self.config.declarations.values() if d.premises_id == premises_id],
            key=lambda d: (d.submitted_date, d.declaration_id),
        )
        declaration_overdue = any(d.status == "OVERDUE" for d in decls)
        declaration_pending = any(d.status == "PENDING_VERIFICATION" for d in decls)

        required_types = []
        if premises.has_tv_equipment or lics:
            required_types.append("TV_LICENCE_CERTIFICATE")
        if notices:
            required_types.append("RENEWAL_NOTICE")
        if premises.screens_gaa:
            required_types.append("GAA_PASS_CONFIRMATION")
        if premises.plays_music:
            required_types.append("MUSIC_LICENCE_CONTRACT")
        if decls:
            required_types.append("STATUTORY_DECLARATION")
        current_doc_types = set()
        for doc in self.config.compliance_documents.values():
            if doc.premises_id == premises_id and doc.status == "CURRENT":
                current_doc_types.add(doc.document_type)
        current = [t for t in required_types if t in current_doc_types]
        missing = [t for t in required_types if t not in current_doc_types]

        gaps = []
        risk = 0
        if not tv_ok:
            if tv_status == "LAPSED":
                gaps.append(
                    f"TV licence lapsed since {tv_expiry} — renew within 12 months of expiry to backdate cover, "
                    "or face prosecution (fine €1,000 first / €2,000 subsequent)."
                )
                risk += 40
            elif tv_status == "NOT_HELD":
                gaps.append("No TV licence held for premises — a TV licence (€160/year) is required while TV equipment is kept on the premises.")
                risk += 50
            else:
                gaps.append(f"TV licence is {tv_status} — a valid ACTIVE TV licence (or verified declaration) is required.")
                risk += 50
        if gaa_gap:
            gaps.append(
                f"Screening GAA+ at a commercial outlet without a Commercial Pass is not permitted — "
                f"purchase the {covering_season} Commercial Pass (€300). It does not auto-renew."
            )
            risk += 25
        elif gaa_minor:
            gaps.append(
                f"No GAA+ Commercial Pass for {next_available} — pass must be purchased before the season starts; "
                "it does not auto-renew."
            )
            risk += 10
        if not music_ok:
            gaps.append(
                "No current IMRO/PPI Dual Music Licence while music is played — missing licence while playing music "
                "is copyright infringement (Copyright and Related Rights Act 2000 s.38)."
            )
            risk += 15
        for n in notices:
            if n.notice_type == "FIXED_PENALTY_NOTICE":
                if n.status == "ISSUED":
                    gaps.append("Fixed penalty notice unpaid — respond within the 21-day window with payment and licence evidence.")
                    risk += 20
                elif n.status in ("LAPSED", "IGNORED"):
                    gaps.append("Fixed penalty notice lapsed unpaid — prosecution may follow.")
                    risk += 25
            elif n.notice_type == "PROSECUTION_NOTICE":
                gaps.append("Prosecution notice issued — court proceedings may follow; fine €1,000 first / €2,000 subsequent.")
                risk += 25
        if declaration_overdue:
            gaps.append(
                "Statutory declaration overdue — failure to return a served declaration within 21 days creates a "
                "presumption of a TV set with no licence."
            )
            risk += 20
        elif declaration_pending:
            gaps.append("Statutory declaration awaiting verification by a TV Licence Inspector.")
            risk += 10
        for t in missing:
            gaps.append(f"Missing required document: {t}.")
            risk += 10
        inspections = sorted(
            [i for i in self.config.inspections.values() if i.premises_id == premises_id],
            key=lambda i: (i.inspection_date, i.inspection_id),
        )
        for insp in inspections:
            if insp.outcome == "NO_LICENCE_FOUND":
                risk += 5
        risk = min(100, int(risk))

        serious = (not tv_ok) or gaa_gap or (not music_ok) or has_fpn_or_prosecution or declaration_overdue
        if serious:
            compliance_status = "NON_COMPLIANT"
        elif risk > 0:
            compliance_status = "AT_RISK"
        else:
            compliance_status = "COMPLIANT"

        return {
            "premises_id": premises_id,
            "generated_at": self._now(),
            "compliance_status": compliance_status,
            "risk_level": risk,
            "entitlements": {
                "tv_licence": {"status": tv_status, "expiry_date": tv_expiry, "renewal_window_open": tv_window},
                "gaa_pass": {"season": gaa_season, "status": gaa_pass_status, "next_season_available": next_available},
                "music_licence": (
                    {"tariff_code": music_tariff, "status": music_status, "renewal_due_date": music_renewal_due}
                    if latest_music is not None
                    else {"tariff_code": None, "status": "NOT_HELD", "renewal_due_date": None}
                ),
            },
            "enforcement": {
                "notices": [
                    {"notice_type": n.notice_type, "status": n.status, "response_deadline": n.response_deadline}
                    for n in notices
                ],
                "inspections": [
                    {"outcome": i.outcome, "date": i.inspection_date}
                    for i in inspections
                ],
                "declarations": [
                    {"status": d.status, "submitted_date": d.submitted_date, "declaration_type": d.declaration_type}
                    for d in decls
                ],
            },
            "documents": {
                "required_types": required_types,
                "missing": missing,
                "current": current,
            },
            "gaps": gaps,
        }

    # ------------------------------------------------------------------
    # Clock
    # ------------------------------------------------------------------

    def _inspection_happens(self, premises_id: str, day: date, prob: float) -> bool:
        # Deterministic pseudo-random draw derived purely from state; no RNG module.
        seed_bytes = f"{self.config.rng_seed}:{premises_id}:{day.isoformat()}".encode("utf-8")
        h = int.from_bytes(seed_bytes, "big")
        h = (h ^ (h >> 16)) * 0x45D9F3B
        h &= 0xFFFFFFFF
        h = (h ^ (h >> 13)) * 0x45D9F3B
        h &= 0xFFFFFFFF
        h = h ^ (h >> 16)
        return (h % 100000) / 100000.0 < prob

    def _inspection_probability(self, premises_id: str) -> float:
        if self._pending_declarations(premises_id):
            return 0.20
        if self._has_lapsed_licence(premises_id):
            return 0.12
        return 0.02

    def _process_day(self, day: date, events: List[dict]) -> None:
        day_str = day.isoformat()
        # TV licence status rollover (ACTIVE -> LAPSED the day after expiry).
        for lic in list(self.config.tv_licences.values()):
            expiry = _parse_date(lic.expiry_date)
            if lic.status == "ACTIVE" and expiry < day:
                lic.status = "LAPSED"
                lic.updated_at = self._timestamp(day_str)
                events.append({
                    "type": "LICENCE_LAPSED", "date": day_str,
                    "licence_id": lic.licence_id, "premises_id": lic.premises_id,
                })
        # Renewal reminders and the enforcement ladder.
        for lic in list(self.config.tv_licences.values()):
            expiry = _parse_date(lic.expiry_date)
            has_reminder = any(
                n.licence_id == lic.licence_id and n.notice_type == "RENEWAL_REMINDER"
                for n in self.config.notices.values()
            )
            if lic.status == "ACTIVE" and (expiry - day).days == 30 and not has_reminder:
                n = self._issue_notice(
                    lic, "RENEWAL_REMINDER", day,
                    notes="Your TV licence renewal is due. Renew online with your 17-digit reference number and current 5-digit PIN.",
                )
                events.append({"type": "RENEWAL_REMINDER", "date": day_str, "notice_id": n.notice_id, "licence_id": lic.licence_id, "premises_id": lic.premises_id})
            if lic.status == "LAPSED":
                first = self._notice_of_type(lic.licence_id, "FIRST_REMINDER")
                if first is None:
                    n = self._issue_notice(
                        lic, "FIRST_REMINDER", day,
                        notes="TV licence reminder — a television licence is required for this premises.",
                    )
                    events.append({"type": "FIRST_REMINDER", "date": day_str, "notice_id": n.notice_id, "licence_id": lic.licence_id, "premises_id": lic.premises_id})
                else:
                    second = self._notice_of_type(lic.licence_id, "SECOND_REMINDER")
                    if second is None and (day - _parse_date(first.issue_date)).days >= 28:
                        n = self._issue_notice(
                            lic, "SECOND_REMINDER", day,
                            notes="Second reminder — the TV licence for this premises remains unpaid. A fixed payment notice may follow.",
                        )
                        events.append({"type": "SECOND_REMINDER", "date": day_str, "notice_id": n.notice_id, "licence_id": lic.licence_id, "premises_id": lic.premises_id})
                    elif second is not None:
                        fpn = self._notice_of_type(lic.licence_id, "FIXED_PENALTY_NOTICE")
                        if fpn is None and (day - _parse_date(second.issue_date)).days >= 28:
                            n = self._issue_notice(
                                lic, "FIXED_PENALTY_NOTICE", day, amount=53.33,
                                notes="Pay within 21 days and provide evidence of a valid TV licence for the premises to avoid prosecution (Broadcasting Act 2009 s.149).",
                            )
                            self._create_document(lic.premises_id, "FIXED_PENALTY_NOTICE", "Fixed Penalty Notice", lic.reference_number, day_str, "fixed-penalty-notice.pdf")
                            events.append({"type": "FIXED_PENALTY_NOTICE", "date": day_str, "notice_id": n.notice_id, "licence_id": lic.licence_id, "premises_id": lic.premises_id})
                        elif fpn is not None and fpn.status == "ISSUED" and (day - _parse_date(fpn.issue_date)).days >= 21:
                            fpn.status = "LAPSED"
                            n = self._issue_notice(
                                lic, "PROSECUTION_NOTICE", day,
                                notes="Court proceedings may be initiated for unlicensed television reception (Broadcasting Act 2009 ss.148-150). Fine €1,000 first offence / €2,000 subsequent.",
                            )
                            events.append({"type": "PROSECUTION_NOTICE", "date": day_str, "notice_id": n.notice_id, "licence_id": lic.licence_id, "premises_id": lic.premises_id})
        # Statutory declaration deadlines.
        for dec in list(self.config.declarations.values()):
            if dec.status == "PENDING_VERIFICATION" and _parse_date(dec.response_deadline) < day:
                dec.status = "OVERDUE"
                events.append({"type": "DECLARATION_OVERDUE", "date": day_str, "declaration_id": dec.declaration_id, "premises_id": dec.premises_id})
        # Pending transfers complete after 10 working days.
        for tr in list(self.config.transfers.values()):
            if tr.status == "PENDING" and tr.effective_date == day_str:
                lic = self.config.tv_licences.get(tr.licence_id)
                if lic is not None:
                    lic.holder_address = tr.new_address
                    lic.status = "TRANSFERRED"
                    lic.updated_at = self._timestamp(day_str)
                tr.status = "COMPLETED"
                events.append({"type": "TRANSFER_COMPLETED", "date": day_str, "transfer_id": tr.transfer_id, "licence_id": tr.licence_id, "premises_id": tr.premises_id})
        # GAA+ season rollover.
        for p in list(self.config.gaa_passes.values()):
            if p.status == "ACTIVE" and _parse_date(p.season_end) < day:
                p.status = "EXPIRED"
                events.append({"type": "GAA_SEASON_EXPIRED", "date": day_str, "pass_id": p.pass_id, "premises_id": p.premises_id, "season": p.season})
        # Music licence annual rollover.
        for m in list(self.config.music_licences.values()):
            if m.status == "ACTIVE" and _parse_date(m.renewal_due_date) < day:
                m.status = "LAPSED"
                events.append({"type": "MUSIC_LICENCE_LAPSED", "date": day_str, "licence_id": m.licence_id, "premises_id": m.premises_id})
        # Probabilistic inspections.
        for prem in sorted(self.config.premises.values(), key=lambda p: p.premises_id):
            if prem.status != "OPERATIONAL":
                continue
            prob = self._inspection_probability(prem.premises_id)
            if not self._inspection_happens(prem.premises_id, day, prob):
                continue
            active = self._active_licence_for_premises(prem.premises_id)
            pending = self._pending_declarations(prem.premises_id)
            if pending and not prem.has_tv_equipment:
                dec = pending[0]
                dec.status = "VERIFIED"
                dec.verified_date = day_str
                outcome = "DECLARATION_VERIFIED"
                notes = "Inspector verified the statutory declaration; no television receiving equipment found on the premises."
            elif not prem.has_tv_equipment:
                outcome = "NO_TV_FOUND"
                notes = "Inspector attended; no television set or receiving equipment found on the premises."
            elif active is not None:
                outcome = "LICENCE_PRODUCED"
                notes = "Inspector attended during opening hours; a valid TV licence was produced for the premises."
            else:
                outcome = "NO_LICENCE_FOUND"
                notes = "Officer attended during opening hours; licence for premises could not be produced. First reminder notice to follow."
            ins_id = self._next_id("ins_", "next_inspection_seq", 4)
            ins = InspectionEvent(
                inspection_id=ins_id,
                premises_id=prem.premises_id,
                licence_id=active.licence_id if active else None,
                inspection_date=day_str,
                outcome=outcome,
                notes=notes,
                created_at=self._timestamp(day_str),
            )
            self.config.inspections[ins_id] = ins
            self._create_document(prem.premises_id, "INSPECTION_REPORT", "Inspection Report", None, day_str, f"inspection-{ins_id}.pdf")
            events.append({"type": "INSPECTION", "date": day_str, "inspection_id": ins_id, "premises_id": prem.premises_id, "outcome": outcome})

    @tool
    def advance_time(self, days: int) -> dict:
        """Advance the environment clock by days.

        Args:
            days: Number of days to advance, 1-90.

        Returns:
            A dictionary with the new date and the events emitted during the advance,
            or {"error": code}.
        """
        if not isinstance(days, int) or isinstance(days, bool) or days < 1 or days > 90:
            return {"error": "INVALID_DAYS"}
        events = []
        cur = self._parse_today_date()
        for _ in range(days):
            cur = cur + timedelta(days=1)
            self._process_day(cur, events)
            self.config.current_time = f"{cur.isoformat()}T12:00:00Z"
        events.sort(key=lambda e: (
            e.get("date", ""),
            e.get("type", ""),
            e.get("premises_id", ""),
            e.get("licence_id", ""),
            e.get("notice_id", ""),
            e.get("inspection_id", ""),
        ))
        return {"date": cur.isoformat(), "events": events}


TOOL_CLASS = LicenceLedger
