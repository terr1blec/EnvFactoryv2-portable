from datetime import datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------- Reference helpers ----------------
def _parse_date(s: str):
    if "T" in s:
        s = s.split("T")[0]
    return datetime.strptime(s, "%Y-%m-%d").date()


# ---------------- Database Schema ----------------
class FieldOfficeProfile(BaseModel):
    field_office_id: str = Field(default="fo-020", description="Primary key")
    office_code: str = Field(default="CO-020", description="Office code")
    office_name: str = Field(default="Uncompahgre Field Office", description="Office name")
    state_code: str = Field(default="CO", description="State code")
    district: str = Field(default="Southwest District", description="District")
    authorized_officer: str = Field(default="Ranger", description="Authorized officer")
    today: str = Field(default="2026-06-01", description="Simulated current date")
    fee_years: List[dict] = Field(default_factory=lambda: [
        {"fee_year": 2023, "base_usd": 1.23, "fvi": 108, "ci": 111, "fee_rate_per_aum_usd": 1.35},
        {"fee_year": 2024, "base_usd": 1.23, "fvi": 111, "ci": 107, "fee_rate_per_aum_usd": 1.34},
        {"fee_year": 2025, "base_usd": 1.23, "fvi": 116, "ci": 115, "fee_rate_per_aum_usd": 1.42},
        {"fee_year": 2026, "base_usd": 1.23, "fvi": 120, "ci": 118, "fee_rate_per_aum_usd": 1.46},
    ], description="Fee year definitions")
    policy_windows: dict = Field(default_factory=lambda: {
        "due_in_days": 30, "cure_days": 30, "nonuse_request_window_days": 30,
    }, description="Policy windows in days")


class GrazingAllotment(BaseModel):
    allotment_id: str = Field(..., description="Primary key")
    allotment_number: str = Field(..., description="Allotment number")
    name: str = Field(..., description="Name")
    total_acres: int = Field(0, ge=0, description="Total acres")
    fed_acres: int = Field(0, ge=0, description="Federal acres")
    carrying_capacity_aum: float = Field(0, ge=0, description="Sustainable AUM capacity")
    season_start: str = Field(..., description="Season start MM-DD")
    season_end: str = Field(..., description="Season end MM-DD")
    land_status: str = Field("federal", description="Land status")
    stipulations: List[str] = Field(default_factory=list, description="Stipulations")
    nepa_complete: bool = Field(True, description="NEPA complete")
    status: str = Field("active", description="active/vacant/unavailable")


class Party(BaseModel):
    party_id: str = Field(..., description="Primary key")
    legal_name: str = Field(..., description="Legal name")
    party_type: str = Field(..., description="Party type")
    mailing_address: str = Field("", description="Address")
    state: str = Field("", description="State")
    county: str = Field("", description="County")
    phone: str = Field("", description="Phone")
    email: str = Field("", description="Email")
    active: bool = Field(True, description="Active")


class BaseProperty(BaseModel):
    base_property_id: str = Field(..., description="Primary key")
    owner_id: str = Field(..., description="Party owner")
    legal_description: str = Field(..., description="Legal description")
    state: str = Field(..., description="State")
    county: str = Field(..., description="County")
    total_acres: int = Field(0, ge=0, description="Total acres")
    land_type: str = Field("private", description="private/state/private_and_state")
    public_land_percent: float = Field(0, ge=0, le=100, description="Public land percent")
    verification_date: str = Field(..., description="Verification date")
    active: bool = Field(True, description="Active")


class PermitAuthorization(BaseModel):
    authorization_id: str = Field(..., description="Primary key")
    permit_id: str = Field(..., description="Permit FK")
    allotment_id: str = Field(..., description="Allotment FK")
    allotment_number: str = Field(..., description="Allotment number")
    livestock_class: str = Field(..., description="Livestock class")
    head_count: int = Field(0, ge=0, description="Head count")
    aum_per_head: float = Field(1.0, ge=0, description="AUM per head")
    season_start: str = Field(..., description="Season start MM-DD")
    season_end: str = Field(..., description="Season end MM-DD")
    authorized_aum: float = Field(0, ge=0, description="Computed AUM")
    status: str = Field("authorized", description="authorized/reduced")


class AnnualGrazingUse(BaseModel):
    use_id: str = Field(..., description="Primary key")
    permit_id: str = Field(..., description="Permit FK")
    permit_number: str = Field(..., description="Permit number")
    grazing_year: int = Field(..., description="Grazing year")
    authorized_aum: float = Field(0, ge=0, description="Total authorized AUM")
    nonuse_aum: float = Field(0, ge=0, description="Non-use reduced AUM")
    billed_aum: float = Field(0, ge=0, description="Billed AUM")
    fee_rate_per_aum_usd: float = Field(0, ge=0, description="Fee rate")
    gross_fee_usd: float = Field(0, ge=0, description="Gross fee")
    bill_number: str = Field("", description="Bill number")
    bill_date: str = Field("", description="Bill date")
    due_date: str = Field("", description="Due date")
    paid_date: Optional[str] = Field(default=None, description="Paid date")
    receipt_number: Optional[str] = Field(default=None, description="Receipt number")
    status: str = Field("pending", description="pending/billed/paid/overdue/waived")


class NonuseAuthorization(BaseModel):
    nonuse_id: str = Field(..., description="Primary key")
    permit_id: str = Field(..., description="Permit FK")
    grazing_year: int = Field(..., description="Grazing year")
    allotment_id: str = Field(..., description="Allotment FK")
    reason: str = Field(..., description="Natural condition reason")
    request_date: str = Field(..., description="Request date")
    requested_from: str = Field(..., description="Affected start")
    requested_to: str = Field(..., description="Affected end")
    aum_reduced: float = Field(0, ge=0, description="AUMs reduced")
    status: str = Field("requested", description="requested/approved/denied")
    decision_date: Optional[str] = Field(default=None, description="Decision date")
    decision_note: Optional[str] = Field(default=None, description="Decision note")


class PreferenceTransfer(BaseModel):
    transfer_id: str = Field(..., description="Primary key")
    permit_id: str = Field(..., description="Permit FK")
    grantor_id: str = Field(..., description="Grantor party")
    grantee_id: str = Field(..., description="Grantee party")
    basis: str = Field(..., description="Basis")
    filing_date: str = Field(..., description="Filing date")
    effective_grazing_year: int = Field(..., description="Effective grazing year")
    status: str = Field("filed", description="filed/approved/denied")
    approval_date: Optional[str] = Field(default=None, description="Approval date")
    new_permittee_id: Optional[str] = Field(default=None, description="New permittee")


class RenewalRecord(BaseModel):
    renewal_id: str = Field(..., description="Primary key")
    permit_id: str = Field(..., description="Permit FK")
    prior_expiration_date: str = Field(..., description="Prior expiration")
    term_start: str = Field(..., description="New term start")
    term_end: str = Field(..., description="New term end")
    renewal_type: str = Field("full", description="full/partial")
    status: str = Field("issued", description="Renewal status")
    issued_date: str = Field(..., description="Issued date")


class TerminationRecord(BaseModel):
    termination_id: str = Field(..., description="Primary key")
    permit_id: str = Field(..., description="Permit FK")
    reason: str = Field(..., description="Termination reason")
    notice_date: str = Field(..., description="Notice date")
    cure_deadline: Optional[str] = Field(default=None, description="Cure deadline")
    termination_date: Optional[str] = Field(default=None, description="Termination date")
    status: str = Field("noticed", description="noticed/cancelled/suspended/reinstated")
    reinstatement_note: Optional[str] = Field(default=None, description="Reinstatement note")


class GrazingPermit(BaseModel):
    permit_id: str = Field(..., description="Primary key")
    permit_number: str = Field(..., description="Serial number")
    permittee_id: str = Field(..., description="Permittee party")
    base_property_id: str = Field(..., description="Base property FK")
    permit_type: str = Field("permit", description="permit/lease")
    issue_date: Optional[str] = Field(default=None, description="Issue date")
    effective_date: str = Field(..., description="Effective date")
    term_years: int = Field(10, ge=1, description="Term years")
    expiration_date: Optional[str] = Field(default=None, description="Expiration date")
    preference_aum: float = Field(0, ge=0, description="Preference AUM")
    status: str = Field("pending", description="Permit status")
    reason: Optional[str] = Field(default=None, description="Free-text reason")


class MainModel(BaseModel):
    """Top-level state for the Rangeland Grazing Desk."""
    current_time: str = Field(default="2026-06-01", description="ISO-8601 current time")
    office: FieldOfficeProfile = Field(default_factory=FieldOfficeProfile)
    allotments: Dict[str, GrazingAllotment] = Field(default_factory=dict)
    parties: Dict[str, Party] = Field(default_factory=dict)
    base_properties: Dict[str, BaseProperty] = Field(default_factory=dict)
    permits: Dict[str, GrazingPermit] = Field(default_factory=dict)
    authorizations: Dict[str, PermitAuthorization] = Field(default_factory=dict)
    uses: Dict[str, AnnualGrazingUse] = Field(default_factory=dict)
    nonuse: Dict[str, NonuseAuthorization] = Field(default_factory=dict)
    transfers: Dict[str, PreferenceTransfer] = Field(default_factory=dict)
    renewals: Dict[str, RenewalRecord] = Field(default_factory=dict)
    terminations: Dict[str, TerminationRecord] = Field(default_factory=dict)
    # counters
    permit_seq: int = Field(default=451, description="Permit serial seed")
    ath_seq: int = Field(default=0, description="Authorization counter")
    use_seq: int = Field(default=0, description="Use counter")
    nu_seq: int = Field(default=0, description="Nonuse counter")
    tr_seq: int = Field(default=0, description="Transfer counter")
    rn_seq: int = Field(default=0, description="Renewal counter")
    tm_seq: int = Field(default=0, description="Termination counter")
    bp_seq: int = Field(default=2, description="Base property counter")
    rct_seq: int = Field(default=0, description="Receipt counter")

    def _today(self):
        return _parse_date(self.current_time)

    def eval_overdue(self):
        """Compute the current status for each use record against current_time."""
        today = self._today()
        for u in self.uses.values():
            if u.status in ("billed", "overdue"):
                if u.due_date and _parse_date(u.due_date) < today:
                    u.status = "overdue"
                else:
                    u.status = "billed"


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain-authored integrity checks (Seed/Advance)."""
    if mode == "seed":
        return
    return


DATABASE_SCHEMA = [FieldOfficeProfile, GrazingAllotment, Party, BaseProperty,
                   PermitAuthorization, AnnualGrazingUse, NonuseAuthorization,
                   PreferenceTransfer, RenewalRecord, TerminationRecord,
                   GrazingPermit, MainModel]

AUTHORING_POLICY = {
    "seed": ["/current_time", "/office", "/allotments", "/parties", "/base_properties",
             "/permits", "/authorizations", "/uses", "/nonuse", "/transfers",
             "/renewals", "/terminations"],
    "advance": ["/current_time", "/office", "/nonuse", "/transfers", "/terminations"],
    "protected": ["/permit_seq", "/ath_seq", "/use_seq", "/nu_seq", "/tr_seq", "/rn_seq",
                  "/tm_seq", "/bp_seq", "/rct_seq"],
    "collections": {},
}


# Reference data constants
LIVESTOCK_CLASSES = {
    "cow_calf_pair": {"description": "Mature cow/calf pair", "aum_per_head": 1.0},
    "bull": {"description": "Mature bull", "aum_per_head": 1.2},
    "horse": {"description": "Horse", "aum_per_head": 1.0},
    "sheep": {"description": "Sheep", "aum_per_head": 0.2},
    "goat": {"description": "Goat", "aum_per_head": 0.2},
    "bison": {"description": "Bison", "aum_per_head": 1.0},
    "elk": {"description": "Elk", "aum_per_head": 0.8},
}
LAND_STATUSES = ["federal", "state", "private", "federal_state", "federal_private", "mixed"]
PERMIT_TYPES = ["permit", "lease"]
PERMIT_STATUSES = ["pending", "active", "expired", "renewed", "cancelled", "suspended"]
NONUSE_REASONS = ["drought", "fire", "insect_infestation", "severe_winter", "other_natural"]
VIOLATION_CODES = {
    "NV-1": {"description": "Grazing fee nonpayment", "severity": "violation",
             "regulation": "43 CFR 4130.8", "remedy": "Pay outstanding bill or request non-use relief"},
    "NV-2": {"description": "Unauthorized grazing", "severity": "violation",
             "regulation": "43 CFR 4130.6", "remedy": "Cease grazing outside authorization"},
    "NV-3": {"description": "Overuse of AUMs", "severity": "violation",
             "regulation": "43 CFR 4130.3-2", "remedy": "Reduce livestock or request non-use"},
    "NV-4": {"description": "Failure to comply with terms & conditions", "severity": "warning",
             "regulation": "43 CFR 4130.7", "remedy": "Comply with permit terms"},
    "NV-5": {"description": "Failure to maintain range facilities", "severity": "warning",
             "regulation": "43 CFR 4130.7", "remedy": "Repair range facilities"},
}
REFERENCE_TABLES = {
    "livestock_classes": [{"code": k, "description": v["description"],
                           "attributes": {"aum_per_head": v["aum_per_head"]}, "is_terminal": False}
                          for k, v in LIVESTOCK_CLASSES.items()],
    "land_statuses": [{"code": c, "description": c, "attributes": {}, "is_terminal": True} for c in LAND_STATUSES],
    "permit_types": [{"code": c, "description": c, "attributes": {}, "is_terminal": True} for c in PERMIT_TYPES],
    "permit_statuses": [{"code": c, "description": c, "attributes": {}, "is_terminal": False} for c in PERMIT_STATUSES],
    "nonuse_reasons": [{"code": c, "description": c, "attributes": {}, "is_terminal": False} for c in NONUSE_REASONS],
    "violation_codes": [{"code": k, "description": v["description"],
                         "attributes": {"regulation": v["regulation"], "remedy": v["remedy"]}, "is_terminal": True}
                        for k, v in VIOLATION_CODES.items()],
    "fee_years": [],
}


def _seed_data() -> dict:
    """Build reference data and fixture records."""
    office = FieldOfficeProfile()
    allotments = {
        "alt-1001": GrazingAllotment(
            allotment_id="alt-1001", allotment_number="1001", name="North Pasture",
            total_acres=12000, fed_acres=8000, carrying_capacity_aum=500.0,
            season_start="05-01", season_end="10-31", land_status="federal",
            stipulations=["No grazing in riparian zone"], nepa_complete=True, status="active"),
        "alt-1002": GrazingAllotment(
            allotment_id="alt-1002", allotment_number="1002", name="South Bench",
            total_acres=9000, fed_acres=6500, carrying_capacity_aum=320.0,
            season_start="06-01", season_end="09-30", land_status="mixed",
            stipulations=[], nepa_complete=True, status="active"),
        "alt-1003": GrazingAllotment(
            allotment_id="alt-1003", allotment_number="1003", name="East Ridge",
            total_acres=15000, fed_acres=12000, carrying_capacity_aum=400.0,
            season_start="05-15", season_end="10-15", land_status="federal",
            stipulations=["Protect sage-grouse lek"], nepa_complete=False, status="active"),
    }
    parties = {
        "pty-010": Party(party_id="pty-010", legal_name="Mesa Verde Ranching LLC",
                         party_type="permittee", mailing_address="PO Box 10, Montrose CO",
                         state="CO", county="Montrose", phone="555-0101", email="mesa@example.com"),
        "pty-011": Party(party_id="pty-011", legal_name="Gunnison Basin Cattle Co",
                         party_type="permittee", mailing_address="PO Box 11, Gunnison CO",
                         state="CO", county="Gunnison", phone="555-0102", email="gunn@example.com"),
        "pty-012": Party(party_id="pty-012", legal_name="Sagebrush Stock Growers",
                         party_type="grantee", mailing_address="PO Box 12, Ridgway CO",
                         state="CO", county="Ouray", phone="555-0103", email="sage@example.com"),
        "pty-013": Party(party_id="pty-013", legal_name="Colorado State Land Board",
                         party_type="state_office", mailing_address="1313 Sherman St, Denver CO",
                         state="CO", county="Denver", phone="555-0104", email="landboard@co.gov"),
    }
    base_props = {
        "bp-001": BaseProperty(base_property_id="bp-001", owner_id="pty-010",
                               legal_description="SW 1/4, Sec 5, T1N R1W", state="CO",
                               county="Montrose", total_acres=640, land_type="private",
                               public_land_percent=62.5, verification_date="2024-01-15",
                               active=True),
        "bp-002": BaseProperty(base_property_id="bp-002", owner_id="pty-011",
                               legal_description="NE 1/4, Sec 6, T1N R1W", state="CO",
                               county="Gunnison", total_acres=320, land_type="private",
                               public_land_percent=50.0, verification_date="2024-02-20",
                               active=True),
    }
    return {
        "office": office,
        "allotments": allotments,
        "parties": parties,
        "base_properties": base_props,
    }


# ---------------- Environment Class ----------------
class RangelandGrazingDesk:
    def _today(self):
        return _parse_date(self.config.current_time)

    def __init__(self, config: dict):
        base = _seed_data()
        if config:
            base.update(config)
        base.setdefault("current_time", "2026-06-01")
        self.config = MainModel(**base)
        self._init_id_sequences()
        self.config.eval_overdue()

    def _init_id_sequences(self):
        """Advance counters beyond existing seed record ids to avoid collisions."""
        # Imported permits can have office-prefixed numbers outside our numeric serial namespace.
        numbers = [int(p.permit_number) for p in self.config.permits.values()
                   if p.permit_number.isascii() and p.permit_number.isdecimal()]
        self.config.permit_seq = max([self.config.permit_seq, *numbers])
        for d, prefix in [(self.config.authorizations, "ath-"), (self.config.uses, "use-"),
                          (self.config.nonuse, "nu-"), (self.config.transfers, "tr-"),
                          (self.config.renewals, "rn-"), (self.config.terminations, "tm-")]:
            nums = []
            for k in d.keys():
                if k.startswith(prefix):
                    try:
                        nums.append(int(k[len(prefix):]))
                    except ValueError:
                        pass
            if nums:
                counter = {
                    "ath-": "ath_seq", "use-": "use_seq", "nu-": "nu_seq",
                    "tr-": "tr_seq", "rn-": "rn_seq", "tm-": "tm_seq"
                }[prefix]
                setattr(self.config, counter, max(getattr(self.config, counter), max(nums)))
            else:
                # fall back to scanning numeric portion anywhere
                pass

    # ---------- helpers ----------
    def _next_permit_number(self):
        self.config.permit_seq += 1
        return f"{self.config.permit_seq:07d}"

    def _next_id(self, counter_attr, prefix):
        setattr(self.config, counter_attr, getattr(self.config, counter_attr) + 1)
        return f"{prefix}{getattr(self.config, counter_attr)}"

    def _fee_rate_for_year(self, grazing_year):
        """Fee year is the fiscal year containing the grazing year's season start (Oct-1 based)."""
        fy = grazing_year
        while True:
            fy_row = next((r for r in self.config.office.fee_years if r["fee_year"] == fy), None)
            if fy_row:
                return fy_row
            fy -= 1
            if fy < min((r["fee_year"] for r in self.config.office.fee_years), default=2023):
                break
        row = min(self.config.office.fee_years, key=lambda r: r["fee_year"])
        return row

    def _sum_authorized_aum(self, permit_id):
        return sum(a.authorized_aum for a in self.config.authorizations.values()
                   if a.permit_id == permit_id and a.status == "authorized")

    def _find_use_for_year(self, permit_id, grazing_year):
        for u in self.config.uses.values():
            if u.permit_id == permit_id and u.grazing_year == grazing_year:
                return u
        return None

    def _graceful(self, code, message, details=None):
        return {"error": {"code": code, "message": message, "details": details or []}}

    # ---------- tools ----------
    @tool
    def list_parties(self, party_type: Optional[str] = None, active: Optional[bool] = None,
                     limit: int = 20, offset: int = 0) -> dict:
        """List parties.

        Args:
            party_type: Filter by party type.
            active: Filter by active status.
            limit: Max rows.
            offset: Skip offset.

        Returns:
            Envelope with data and meta.
        """
        rows = [p for p in self.config.parties.values()]
        if party_type:
            rows = [p for p in rows if p.party_type == party_type]
        if active is not None:
            rows = [p for p in rows if p.active == active]
        rows = sorted(rows, key=lambda p: p.party_id)
        total = len(rows)
        rows = rows[offset:offset + limit]
        return {"data": [{"party_id": p.party_id, "legal_name": p.legal_name,
                           "party_type": p.party_type, "state": p.state, "county": p.county,
                           "email": p.email, "active": p.active} for p in rows],
                "meta": {"limit": limit, "offset": offset, "total": total}}

    @tool
    def get_party(self, party_id: str) -> dict:
        """Read a single party.

        Args:
            party_id: Party ID.

        Returns:
            The party record.
        """
        p = self.config.parties.get(party_id)
        if not p:
            return {"error": {"code": "NOT_FOUND", "message": f"Party {party_id} not found.", "details": []}}
        return p.model_dump()

    @tool
    def get_office_profile(self) -> dict:
        """Return the singleton office profile.

        Returns:
            The FieldOfficeProfile record.
        """
        return self.config.office.model_dump()

    @tool
    def get_reference_data(self, table: str, query: Optional[str] = None, limit: int = 20) -> dict:
        """Retrieve validated reference table rows.

        Args:
            table: Reference table name.
            query: Optional substring filter on code or description.
            limit: Maximum rows to return.

        Returns:
            Envelope with data rows and meta.
        """
        if table not in REFERENCE_TABLES and table != "fee_years":
            return {"error": {"code": "INVALID_TABLE",
                              "message": f"Unknown reference table: {table}.", "details": []}}
        rows = REFERENCE_TABLES.get(table, [])
        if table == "fee_years":
            rows = [{"code": str(r["fee_year"]), "description": f"Fee year {r['fee_year']}",
                     "attributes": r, "is_terminal": True} for r in self.config.office.fee_years]
        rows = list(rows)
        if query:
            q = query.lower()
            rows = [r for r in rows if q in r["code"].lower() or q in r.get("description", "").lower()]
        total = len(rows)
        rows = sorted(rows, key=lambda r: r["code"])
        rows = rows[:limit]
        return {"data": rows, "meta": {"limit": limit, "offset": 0, "total": total}}

    @tool
    def list_allotments(self, status: Optional[str] = None, name_query: Optional[str] = None,
                        limit: int = 20, offset: int = 0) -> dict:
        """List allotments.

        Args:
            status: Filter by allotment status.
            name_query: Substring filter on name.
            limit: Max rows.
            offset: Skip offset.

        Returns:
            Envelope with data and meta.
        """
        if status is not None and status not in ("active", "vacant", "unavailable"):
            return {"error": {"code": "INVALID_PARAMETER", "message": "Invalid status filter.", "details": []}}
        rows = list(self.config.allotments.values())
        if status:
            rows = [a for a in rows if a.status == status]
        if name_query:
            rows = [a for a in rows if name_query.lower() in a.name.lower()]
        rows = sorted(rows, key=lambda a: a.allotment_id)
        total = len(rows)
        rows = rows[offset:offset + limit]
        return {"data": [a.model_dump() for a in rows], "meta": {"limit": limit, "offset": offset, "total": total}}

    @tool
    def get_allotment(self, allotment_id: str) -> dict:
        """Read a single allotment.

        Args:
            allotment_id: Allotment ID.

        Returns:
            The allotment record.
        """
        a = self.config.allotments.get(allotment_id)
        if not a:
            return {"error": {"code": "NOT_FOUND", "message": f"Allotment {allotment_id} not found.", "details": []}}
        return a.model_dump()

    @tool
    def list_base_properties(self, owner_id: Optional[str] = None, active: Optional[bool] = None,
                             limit: int = 20, offset: int = 0) -> dict:
        """List base properties.

        Args:
            owner_id: Filter by owner party ID.
            active: Filter by active status.
            limit: Max rows.
            offset: Skip offset.

        Returns:
            Envelope with data and meta.
        """
        rows = list(self.config.base_properties.values())
        if owner_id:
            rows = [b for b in rows if b.owner_id == owner_id]
        if active is not None:
            rows = [b for b in rows if b.active == active]
        rows = sorted(rows, key=lambda b: b.base_property_id)
        total = len(rows)
        rows = rows[offset:offset + limit]
        return {"data": [b.model_dump() for b in rows], "meta": {"limit": limit, "offset": offset, "total": total}}

    @tool
    def get_base_property(self, base_property_id: str) -> dict:
        """Read a single base property.

        Args:
            base_property_id: Base property ID.

        Returns:
            The base property record.
        """
        b = self.config.base_properties.get(base_property_id)
        if not b:
            return {"error": {"code": "NOT_FOUND", "message": f"Base property {base_property_id} not found.", "details": []}}
        return b.model_dump()

    @tool
    def create_base_property(self, owner_id: str, legal_description: str, state: str, county: str,
                             total_acres: int, land_type: str, public_land_percent: float) -> dict:
        """Register qualifying ranchland.

        Args:
            owner_id: Party ID of the owner.
            legal_description: Legal description.
            state: State code.
            county: County.
            total_acres: Total acres.
            land_type: private/state/private_and_state.
            public_land_percent: Percent 0-100.

        Returns:
            The created base property.
        """
        party = self.config.parties.get(owner_id)
        if not party or not party.active:
            return {"error": {"code": "VALIDATION_ERROR", "message": f"Owner {owner_id} not found or inactive.",
                              "details": [{"field": "owner_id", "reason": "unknown party"}]}}
        if land_type not in ("private", "state", "private_and_state"):
            return {"error": {"code": "VALIDATION_ERROR", "message": "Invalid land_type.",
                              "details": [{"field": "land_type", "reason": "invalid value"}]}}
        if not (0 <= public_land_percent <= 100):
            return {"error": {"code": "VALIDATION_ERROR", "message": "public_land_percent must be between 0 and 100.",
                              "details": [{"field": "public_land_percent", "reason": "value out of range"}]}}
        if total_acres < 0:
            return {"error": {"code": "VALIDATION_ERROR", "message": "total_acres must be non-negative.",
                              "details": [{"field": "total_acres", "reason": "negative"}]}}
        if not legal_description.strip():
            return {"error": {"code": "VALIDATION_ERROR", "message": "legal_description is required.",
                              "details": [{"field": "legal_description", "reason": "required"}]}}
        bp_id = self._next_id("bp_seq", "bp-")
        bp = BaseProperty(base_property_id=bp_id, owner_id=owner_id, legal_description=legal_description,
                          state=state, county=county, total_acres=total_acres, land_type=land_type,
                          public_land_percent=public_land_percent, verification_date=self.config.current_time)
        self.config.base_properties[bp_id] = bp
        return bp.model_dump()

    @tool
    def list_permits(self, status: Optional[str] = None, permittee_id: Optional[str] = None,
                     expiring_before: Optional[str] = None, limit: int = 20, offset: int = 0) -> dict:
        """List permits.

        Args:
            status: Filter by status.
            permittee_id: Filter by permittee.
            expiring_before: Filter by expiration before date.
            limit: Max rows.
            offset: Skip offset.

        Returns:
            Envelope with data and meta.
        """
        if status is not None and status not in PERMIT_STATUSES:
            return {"error": {"code": "INVALID_PARAMETER", "message": "Invalid status filter.", "details": []}}
        rows = list(self.config.permits.values())
        if status:
            rows = [p for p in rows if p.status == status]
        if permittee_id:
            rows = [p for p in rows if p.permittee_id == permittee_id]
        if expiring_before:
            try:
                _parse_date(expiring_before)
            except ValueError:
                return {"error": {"code": "INVALID_PARAMETER", "message": "Invalid expiring_before date.", "details": []}}
            rows = [p for p in rows if p.expiration_date and p.expiration_date < expiring_before]
        rows = sorted(rows, key=lambda p: p.permit_number)
        total = len(rows)
        rows = rows[offset:offset + limit]
        return {"data": [{
            "permit_id": p.permit_id, "permit_number": p.permit_number, "permittee_id": p.permittee_id,
            "status": p.status, "effective_date": p.effective_date, "expiration_date": p.expiration_date}
            for p in rows], "meta": {"limit": limit, "offset": offset, "total": total}}

    @tool
    def get_permit(self, permit_id: str) -> dict:
        """Read the full permit aggregate.

        Args:
            permit_id: Permit ID.

        Returns:
            Permit with nested authorizations, uses, nonuse, transfers, renewals, terminations.
        """
        p = self.config.permits.get(permit_id)
        if not p:
            return {"error": {"code": "NOT_FOUND", "message": f"Permit {permit_id} not found.", "details": []}}
        self.config.eval_overdue()
        auths = sorted([a for a in self.config.authorizations.values() if a.permit_id == permit_id],
                       key=lambda a: a.allotment_id)
        uses = [u for u in self.config.uses.values() if u.permit_id == permit_id]
        latest = max(uses, key=lambda u: u.grazing_year) if uses else None
        result = p.model_dump()
        result["authorizations"] = [a.model_dump() for a in auths]
        if latest:
            result["latest_use"] = latest.model_dump()
        else:
            result["latest_use"] = None
        result["nonuse"] = [n.model_dump() for n in
                            sorted([n for n in self.config.nonuse.values() if n.permit_id == permit_id],
                                   key=lambda n: n.nonuse_id)]
        result["transfers"] = [t.model_dump() for t in
                               sorted([t for t in self.config.transfers.values() if t.permit_id == permit_id],
                                      key=lambda t: t.transfer_id)]
        result["renewals"] = [r.model_dump() for r in
                              sorted([r for r in self.config.renewals.values() if r.permit_id == permit_id],
                                     key=lambda r: r.renewal_id)]
        result["terminations"] = [t.model_dump() for t in
                                  sorted([t for t in self.config.terminations.values() if t.permit_id == permit_id],
                                         key=lambda t: t.termination_id)]
        return result

    @tool
    def create_permit(self, permittee_id: str, base_property_id: str,
                      permit_type: str = "permit", effective_date: Optional[str] = None,
                      term_years: int = 10) -> dict:
        """Open a new pending permit.

        Args:
            permittee_id: Party ID of the permittee.
            base_property_id: Base property ID.
            permit_type: permit or lease.
            effective_date: Desired effective date (defaults to today).
            term_years: Term length.

        Returns:
            The created pending permit.
        """
        permittee = self.config.parties.get(permittee_id)
        if not permittee or not permittee.active:
            return {"error": {"code": "VALIDATION_ERROR", "message": f"Permittee {permittee_id} not found.",
                              "details": [{"field": "permittee_id", "reason": "unknown party"}]}}
        bp = self.config.base_properties.get(base_property_id)
        if not bp or not bp.active:
            return {"error": {"code": "VALIDATION_ERROR", "message": f"Base property {base_property_id} not found or inactive.",
                              "details": [{"field": "base_property_id", "reason": "inactive or unknown"}]}}
        if bp.owner_id != permittee_id:
            return {"error": {"code": "VALIDATION_ERROR", "message": "Permittee does not own the base property.",
                              "details": [{"field": "base_property_id", "reason": "not owned by permittee"}]}}
        if not bp.verification_date:
            return {"error": {"code": "VALIDATION_ERROR", "message": "Base property not verified.",
                              "details": [{"field": "verification_date", "reason": "missing"}]}}
        if permit_type not in PERMIT_TYPES:
            return {"error": {"code": "VALIDATION_ERROR", "message": "Invalid permit_type.",
                              "details": [{"field": "permit_type", "reason": "invalid value"}]}}
        if term_years < 1:
            return {"error": {"code": "VALIDATION_ERROR", "message": "term_years must be >= 1.",
                              "details": [{"field": "term_years", "reason": "invalid value"}]}}
        eff = effective_date or self.config.current_time
        try:
            _parse_date(eff)
        except ValueError:
            return {"error": {"code": "VALIDATION_ERROR", "message": "Invalid effective_date.",
                              "details": [{"field": "effective_date", "reason": "invalid date"}]}}
        if eff < self.config.current_time:
            return {"error": {"code": "VALIDATION_ERROR", "message": "effective_date must be >= today.",
                              "details": [{"field": "effective_date", "reason": "in the past"}]}}
        pid = self._next_permit_id()
        number = self._next_permit_number()
        permit = GrazingPermit(permit_id=pid, permit_number=number, permittee_id=permittee_id,
                               base_property_id=base_property_id, permit_type=permit_type,
                               effective_date=eff, term_years=term_years, status="pending")
        self.config.permits[pid] = permit
        return self.get_permit(pid)

    def _next_permit_id(self):
        # derive next permit id from existing keys
        nums = []
        for k in self.config.permits.keys():
            if k.startswith("prm-"):
                try:
                    nums.append(int(k[4:]))
                except ValueError:
                    pass
        return f"prm-{max(nums) + 1 if nums else 1}"

    @tool
    def add_permit_authorization(self, permit_id: str, allotment_id: str, livestock_class: str,
                                 head_count: int, season_start: str, season_end: str) -> dict:
        """Attach an allotment authorization line.

        Args:
            permit_id: Permit ID.
            allotment_id: Allotment ID.
            livestock_class: Livestock class code.
            head_count: Number of head.
            season_start: Season start MM-DD.
            season_end: Season end MM-DD.

        Returns:
            The created authorization.
        """
        permit = self.config.permits.get(permit_id)
        if not permit:
            return {"error": {"code": "NOT_FOUND", "message": f"Permit {permit_id} not found.", "details": []}}
        if permit.status != "pending":
            return {"error": {"code": "CONFLICT", "message": "Only pending permits accept new authorizations.",
                              "details": []}}
        allot = self.config.allotments.get(allotment_id)
        if not allot:
            return {"error": {"code": "NOT_FOUND", "message": f"Allotment {allotment_id} not found.", "details": []}}
        if allot.status != "active":
            return {"error": {"code": "CONFLICT", "message": f"Allotment {allotment_id} is not active.",
                              "details": [{"field": "allotment_id", "reason": "not active"}]}}
        if not allot.nepa_complete:
            return {"error": {"code": "CONFLICT", "message": f"NEPA not complete for allotment {allotment_id}.",
                              "details": [{"field": "allotment_id", "reason": "nepa incomplete"}]}}
        if livestock_class not in LIVESTOCK_CLASSES:
            return {"error": {"code": "VALIDATION_ERROR", "message": "Invalid livestock_class.",
                              "details": [{"field": "livestock_class", "reason": "unknown class"}]}}
        if head_count < 1:
            return {"error": {"code": "VALIDATION_ERROR", "message": "head_count must be >= 1.",
                              "details": [{"field": "head_count", "reason": "must be positive"}]}}
        if not _valid_season(season_start) or not _valid_season(season_end):
            return {"error": {"code": "VALIDATION_ERROR", "message": "Invalid season dates.",
                              "details": [{"field": "season", "reason": "invalid MM-DD"}]}}
        if not season_within(season_start, season_end, allot.season_start, allot.season_end):
            return {"error": {"code": "VALIDATION_ERROR", "message": "Season must fall within allotment season.",
                              "details": [{"field": "season", "reason": "outside allotment season"}]}}
        aum = round(head_count * LIVESTOCK_CLASSES[livestock_class]["aum_per_head"], 2)
        used = sum(a.authorized_aum for a in self.config.authorizations.values()
                   if a.permit_id == permit_id and a.allotment_id == allotment_id and a.status == "authorized")
        if used + aum > allot.carrying_capacity_aum:
            return {"error": {"code": "CONFLICT", "message": f"Allotment {allotment_id} has insufficient remaining capacity.",
                              "details": [{"field": "authorized_aum", "reason": "exceeds carrying_capacity_aum"}]}}
        self.config.ath_seq += 1
        aid = f"ath-{self.config.ath_seq}"
        auth = PermitAuthorization(authorization_id=aid, permit_id=permit_id, allotment_id=allotment_id,
                                   allotment_number=allot.allotment_number, livestock_class=livestock_class,
                                   head_count=head_count, aum_per_head=LIVESTOCK_CLASSES[livestock_class]["aum_per_head"],
                                   season_start=season_start, season_end=season_end, authorized_aum=aum)
        self.config.authorizations[aid] = auth
        return auth.model_dump()

    @tool
    def activate_permit(self, permit_id: str, issue_date: Optional[str] = None) -> dict:
        """Issue a pending permit.

        Args:
            permit_id: Permit ID.
            issue_date: Issue date (defaults to today).

        Returns:
            The active permit.
        """
        permit = self.config.permits.get(permit_id)
        if not permit:
            return {"error": {"code": "NOT_FOUND", "message": f"Permit {permit_id} not found.", "details": []}}
        if permit.status != "pending":
            return {"error": {"code": "CONFLICT", "message": f"Permit {permit.permit_number} is already active; renew or terminate the current term before issuing another.",
                              "details": [{"field": "effective_date", "reason": "overlaps active term"}]}}
        auths = [a for a in self.config.authorizations.values() if a.permit_id == permit_id and a.status == "authorized"]
        if not auths:
            return {"error": {"code": "VALIDATION_ERROR", "message": "Permit must have at least one authorization.",
                              "details": [{"field": "authorizations", "reason": "none present"}]}}
        issue = issue_date or self.config.current_time
        try:
            idate = _parse_date(issue)
        except ValueError:
            return {"error": {"code": "VALIDATION_ERROR", "message": "Invalid issue_date.", "details": []}}
        expire = idate.replace(year=idate.year + permit.term_years) - timedelta(days=1)
        permit.issue_date = issue
        permit.effective_date = issue
        permit.expiration_date = expire.isoformat()
        permit.preference_aum = self._sum_authorized_aum(permit_id)
        permit.status = "active"
        return self.get_permit(permit_id)

    @tool
    def record_annual_grazing_use(self, permit_id: str, grazing_year: int,
                                  billed_aum: Optional[float] = None) -> dict:
        """Finalize a grazing year's use and open billing.

        Args:
            permit_id: Permit ID.
            grazing_year: Grazing year to bill.
            billed_aum: Optional override for billed AUM.

        Returns:
            The billing record (billed).
        """
        permit = self.config.permits.get(permit_id)
        if not permit:
            return {"error": {"code": "NOT_FOUND", "message": f"Permit {permit_id} not found.", "details": []}}
        if permit.status not in ("active", "renewed"):
            return {"error": {"code": "CONFLICT", "message": "Permit must be active to bill.", "details": []}}
        if self._find_use_for_year(permit_id, grazing_year):
            return {"error": {"code": "CONFLICT", "message": f"Grazing year {grazing_year} already billed for this permit.",
                              "details": [{"field": "grazing_year", "reason": "duplicate billing"}]}}
        # check within term
        if permit.expiration_date:
            exp = _parse_date(permit.expiration_date)
            if exp.year < grazing_year:
                return {"error": {"code": "CONFLICT", "message": "grazing_year outside term.",
                                  "details": []}}
        fy = self._fee_rate_for_year(grazing_year)
        if billed_aum is not None:
            if billed_aum < 0 or billed_aum > self._sum_authorized_aum(permit_id) + 1e-9:
                return {"error": {"code": "VALIDATION_ERROR", "message": "billed_aum out of range.",
                                  "details": [{"field": "billed_aum", "reason": "invalid override"}]}}
        authorized = self._sum_authorized_aum(permit_id)
        effective_billed = billed_aum if billed_aum is not None else authorized
        gross = round(effective_billed * fy["fee_rate_per_aum_usd"], 2)
        seq = sum(1 for u in self.config.uses.values() if u.permit_id == permit_id and u.grazing_year == grazing_year)
        self.config.use_seq += 1
        uid = f"use-{self.config.use_seq}"
        bill_date = self.config.current_time
        due = (datetime.strptime(bill_date, "%Y-%m-%d") + timedelta(days=self.config.office.policy_windows["due_in_days"])).strftime("%Y-%m-%d")
        bill_number = f"GB-{grazing_year}-{permit.permit_number}-{seq + 1:02d}"
        use = AnnualGrazingUse(use_id=uid, permit_id=permit_id, permit_number=permit.permit_number,
                               grazing_year=grazing_year, authorized_aum=authorized, nonuse_aum=0.0,
                               billed_aum=effective_billed, fee_rate_per_aum_usd=fy["fee_rate_per_aum_usd"],
                               gross_fee_usd=gross, bill_number=bill_number, bill_date=bill_date,
                               due_date=due, status="billed")
        self.config.uses[uid] = use
        self.config.eval_overdue()
        return use.model_dump()

    @tool
    def compute_grazing_fee(self, use_id: str) -> dict:
        """Apply the PRIA formula rate for a billed use.

        Args:
            use_id: Annual grazing use / billing ID.

        Returns:
            fee_year, rate, billed_aum, and gross fee.
        """
        self.config.eval_overdue()
        u = self.config.uses.get(use_id)
        if not u:
            return {"error": {"code": "NOT_FOUND", "message": f"Billing {use_id} not found.", "details": []}}
        if u.status not in ("billed", "overdue", "paid", "waived"):
            return {"error": {"code": "CONFLICT", "message": "Use not yet billed.", "details": []}}
        fy = self._fee_rate_for_year(u.grazing_year)
        return {"use_id": u.use_id, "fee_year": fy["fee_year"], "fee_rate_per_aum_usd": fy["fee_rate_per_aum_usd"],
                "billed_aum": u.billed_aum, "gross_fee_usd": u.gross_fee_usd}

    @tool
    def list_billings(self, status: Optional[str] = None, grazing_year: Optional[int] = None,
                      due_before: Optional[str] = None, limit: int = 20, offset: int = 0) -> dict:
        """List billings.

        Args:
            status: Filter by status.
            grazing_year: Filter by grazing year.
            due_before: Filter by due before date.
            limit: Max rows.
            offset: Skip offset.

        Returns:
            Envelope with data and meta.
        """
        self.config.eval_overdue()
        valid = ("pending", "billed", "paid", "overdue", "waived")
        if status is not None and status not in valid:
            return {"error": {"code": "INVALID_PARAMETER", "message": "Invalid status filter.", "details": []}}
        rows = list(self.config.uses.values())
        if status:
            rows = [u for u in rows if u.status == status]
        if grazing_year is not None:
            rows = [u for u in rows if u.grazing_year == grazing_year]
        if due_before:
            rows = [u for u in rows if u.due_date and u.due_date < due_before]
        rows = sorted(rows, key=lambda u: (u.permit_number, u.grazing_year))
        total = len(rows)
        rows = rows[offset:offset + limit]
        return {"data": [{"use_id": u.use_id, "permit_number": u.permit_number, "grazing_year": u.grazing_year,
                          "billed_aum": u.billed_aum, "gross_fee_usd": u.gross_fee_usd,
                          "due_date": u.due_date, "status": u.status} for u in rows],
                "meta": {"limit": limit, "offset": offset, "total": total}}

    @tool
    def get_billing(self, use_id: str) -> dict:
        """Read a single billing record.

        Args:
            use_id: Annual grazing use / billing ID.

        Returns:
            The full AnnualGrazingUse record.
        """
        self.config.eval_overdue()
        u = self.config.uses.get(use_id)
        if not u:
            return {"error": {"code": "NOT_FOUND", "message": f"Billing {use_id} not found.", "details": []}}
        return u.model_dump()

    @tool
    def pay_grazing_fee(self, use_id: str, payment_amount: float, paid_date: Optional[str] = None) -> dict:
        """Record payment of a billed grazing fee.

        Args:
            use_id: Annual grazing use / billing ID.
            payment_amount: Payment amount in USD.
            paid_date: Payment date (defaults to today).

        Returns:
            The updated bill (paid).
        """
        self.config.eval_overdue()
        u = self.config.uses.get(use_id)
        if not u:
            return {"error": {"code": "NOT_FOUND", "message": f"Billing {use_id} not found.", "details": []}}
        if u.status not in ("billed", "overdue"):
            return {"error": {"code": "CONFLICT", "message": "Only billed or overdue bills can be paid.", "details": []}}
        if payment_amount < u.gross_fee_usd:
            return {"error": {"code": "INSUFFICIENT_PAYMENT",
                              "message": f"Payment amount {payment_amount:.2f} is less than gross fee {u.gross_fee_usd:.2f}.",
                              "details": [{"field": "payment_amount", "reason": "amount below billed fee"}]}}
        pdate = paid_date or self.config.current_time
        try:
            _parse_date(pdate)
        except ValueError:
            return {"error": {"code": "VALIDATION_ERROR", "message": "Invalid paid_date.", "details": []}}
        self.config.rct_seq += 1
        u.paid_date = pdate
        u.receipt_number = f"RCPT-{u.grazing_year}-{u.permit_number}-{self.config.rct_seq:02d}"
        u.status = "paid"
        return u.model_dump()

    @tool
    def request_nonuse(self, permit_id: str, grazing_year: int, allotment_id: str, reason: str,
                       requested_from: str, requested_to: str, aum_reduced: Optional[float] = None) -> dict:
        """File natural-condition non-use relief.

        Args:
            permit_id: Permit ID.
            grazing_year: Grazing year.
            allotment_id: Affected allotment.
            reason: Natural condition reason.
            requested_from: Start of affected period.
            requested_to: End of affected period.
            aum_reduced: AUMs to reduce (defaults to authorization AUM for the allotment).

        Returns:
            The nonuse request (requested).
        """
        permit = self.config.permits.get(permit_id)
        if not permit:
            return {"error": {"code": "NOT_FOUND", "message": f"Permit {permit_id} not found.", "details": []}}
        if permit.status != "active":
            return {"error": {"code": "CONFLICT", "message": "Permit must be active to request non-use.", "details": []}}
        if reason not in NONUSE_REASONS:
            return {"error": {"code": "VALIDATION_ERROR", "message": "Reason must be a natural condition.",
                              "details": [{"field": "reason", "reason": "invalid reason"}]}}
        if allotment_id not in self.config.allotments:
            return {"error": {"code": "VALIDATION_ERROR", "message": f"Allotment {allotment_id} not found.", "details": []}}
        try:
            f = _parse_date(requested_from)
            t = _parse_date(requested_to)
        except ValueError:
            return {"error": {"code": "VALIDATION_ERROR", "message": "Invalid request dates.", "details": []}}
        if t < f:
            return {"error": {"code": "VALIDATION_ERROR", "message": "requested_to must be after requested_from.",
                              "details": []}}
        if t.year != grazing_year:
            return {"error": {"code": "VALIDATION_ERROR", "message": "Request must fall within the grazing year.",
                              "details": []}}
        if aum_reduced is not None and aum_reduced < 0:
            return {"error": {"code": "VALIDATION_ERROR", "message": "aum_reduced must be >= 0.", "details": []}}
        if aum_reduced is None:
            aum_reduced = self._sum_authorized_aum(permit_id)
        self.config.nu_seq += 1
        nu_id = f"nu-{self.config.nu_seq}"
        nu = NonuseAuthorization(nonuse_id=nu_id, permit_id=permit_id, grazing_year=grazing_year,
                                 allotment_id=allotment_id, reason=reason, request_date=self.config.current_time,
                                 requested_from=requested_from, requested_to=requested_to, aum_reduced=aum_reduced)
        self.config.nonuse[nu_id] = nu
        return nu.model_dump()

    @tool
    def decide_nonuse(self, nonuse_id: str, outcome: str, decision_note: Optional[str] = None) -> dict:
        """Approve or deny a non-use request.

        Args:
            nonuse_id: Nonuse authorization ID.
            outcome: approved or denied.
            decision_note: Optional note.

        Returns:
            The nonuse record and the updated use for the year.
        """
        nu = self.config.nonuse.get(nonuse_id)
        if not nu:
            return {"error": {"code": "NOT_FOUND", "message": f"Nonuse {nonuse_id} not found.", "details": []}}
        if nu.status != "requested":
            return {"error": {"code": "CONFLICT", "message": f"Nonuse {nonuse_id} is already decided.", "details": []}}
        if outcome not in ("approved", "denied"):
            return {"error": {"code": "VALIDATION_ERROR", "message": "outcome must be approved or denied.", "details": []}}
        nu.status = outcome
        nu.decision_date = self.config.current_time
        nu.decision_note = decision_note
        if outcome == "approved":
            use = self._find_use_for_year(nu.permit_id, nu.grazing_year)
            if use and use.status in ("billed", "overdue"):
                new_nu = min(nu.aum_reduced, use.billed_aum)
                use.nonuse_aum = round(use.nonuse_aum + new_nu, 2)
                use.billed_aum = round(use.billed_aum - new_nu, 2)
                use.gross_fee_usd = round(use.billed_aum * use.fee_rate_per_aum_usd, 2)
                self.config.eval_overdue()
                return {"nonuse": nu.model_dump(), "use": use.model_dump()}
        return {"nonuse": nu.model_dump(), "use": None}

    @tool
    def file_preference_transfer(self, permit_id: str, grantor_id: str, grantee_id: str,
                                 basis: str, effective_grazing_year: int) -> dict:
        """File a conveyance of grazing preference.

        Args:
            permit_id: Permit ID.
            grantor_id: Current permittee.
            grantee_id: Successor party.
            basis: purchase/inheritance/lease/other.
            effective_grazing_year: Grazing year the transfer takes effect.

        Returns:
            The filed transfer.
        """
        permit = self.config.permits.get(permit_id)
        if not permit:
            return {"error": {"code": "NOT_FOUND", "message": f"Permit {permit_id} not found.", "details": []}}
        if permit.status != "active":
            return {"error": {"code": "CONFLICT", "message": "Permit must be active to transfer.", "details": []}}
        if grantor_id != permit.permittee_id:
            return {"error": {"code": "VALIDATION_ERROR", "message": "Grantor must match the current permittee.",
                              "details": [{"field": "grantor_id", "reason": "does not match permittee"}]}}
        grantee = self.config.parties.get(grantee_id)
        if not grantee or not grantee.active:
            return {"error": {"code": "VALIDATION_ERROR", "message": "Grantee not found or inactive.",
                              "details": [{"field": "grantee_id", "reason": "unknown party"}]}}
        if grantee_id == grantor_id:
            return {"error": {"code": "VALIDATION_ERROR", "message": "Grantee must differ from grantor.", "details": []}}
        if basis not in ("purchase", "inheritance", "lease", "other"):
            return {"error": {"code": "VALIDATION_ERROR", "message": "Invalid basis.", "details": []}}
        current_year = int(self.config.current_time[:4])
        if effective_grazing_year < current_year:
            return {"error": {"code": "VALIDATION_ERROR", "message": "effective_grazing_year must be >= current grazing year.",
                              "details": []}}
        # refuse duplicate pending transfer for same permit not yet decided
        for t in self.config.transfers.values():
            if t.permit_id == permit_id and t.status == "filed":
                return {"error": {"code": "CONFLICT", "message": "A transfer is already pending for this permit.",
                                  "details": []}}
        self.config.tr_seq += 1
        tr_id = f"tr-{self.config.tr_seq}"
        tr = PreferenceTransfer(transfer_id=tr_id, permit_id=permit_id, grantor_id=grantor_id,
                                grantee_id=grantee_id, basis=basis, filing_date=self.config.current_time,
                                effective_grazing_year=effective_grazing_year, status="filed")
        self.config.transfers[tr_id] = tr
        return tr.model_dump()

    @tool
    def decide_preference_transfer(self, transfer_id: str, outcome: str,
                                   approval_date: Optional[str] = None) -> dict:
        """Approve or deny a preference transfer.

        Args:
            transfer_id: Preference transfer ID.
            outcome: approved or denied.
            approval_date: Approval date (defaults to today).

        Returns:
            The transfer and updated permit.
        """
        tr = self.config.transfers.get(transfer_id)
        if not tr:
            return {"error": {"code": "NOT_FOUND", "message": f"Transfer {transfer_id} not found.", "details": []}}
        if tr.status != "filed":
            return {"error": {"code": "CONFLICT", "message": f"Transfer {transfer_id} is already decided.", "details": []}}
        if outcome not in ("approved", "denied"):
            return {"error": {"code": "VALIDATION_ERROR", "message": "outcome must be approved or denied.", "details": []}}
        adate = approval_date or self.config.current_time
        try:
            _parse_date(adate)
        except ValueError:
            return {"error": {"code": "VALIDATION_ERROR", "message": "Invalid approval_date.", "details": []}}
        permit = self.config.permits.get(tr.permit_id)
        if outcome == "approved":
            # approval_date on or after end of effective grazing year
            end_of_year = f"{tr.effective_grazing_year}-12-31"
            if adate < end_of_year:
                return {"error": {"code": "CONFLICT",
                                  "message": "Approval date must be on or after the end of the effective grazing year.",
                                  "details": []}}
            tr.status = "approved"
            tr.approval_date = adate
            tr.new_permittee_id = tr.grantee_id
            if permit:
                permit.permittee_id = tr.grantee_id
        else:
            tr.status = "denied"
            tr.approval_date = adate
        return {"transfer": tr.model_dump(),
                "permit": {"permit_id": tr.permit_id, "permittee_id": permit.permittee_id if permit else None,
                           "status": permit.status if permit else None}}

    @tool
    def renew_permit(self, permit_id: str, term_start: Optional[str] = None,
                     renewal_type: str = "full") -> dict:
        """Run the 10-year renewal path to issuance.

        Args:
            permit_id: Permit ID.
            term_start: Start of new term (defaults to prior expiration).
            renewal_type: full or partial.

        Returns:
            The renewal record and updated permit.
        """
        permit = self.config.permits.get(permit_id)
        if not permit:
            return {"error": {"code": "NOT_FOUND", "message": f"Permit {permit_id} not found.", "details": []}}
        if permit.status not in ("active", "renewed", "expired"):
            return {"error": {"code": "CONFLICT", "message": "Permit not eligible for renewal.", "details": []}}
        if not permit.expiration_date:
            return {"error": {"code": "CONFLICT", "message": "Permit has no expiration date.", "details": []}}
        if renewal_type not in ("full", "partial"):
            return {"error": {"code": "VALIDATION_ERROR", "message": "renewal_type must be full or partial.", "details": []}}
        today = _parse_date(self.config.current_time)
        exp = _parse_date(permit.expiration_date)
        # within 1 year before expiration (renewal eligibility window)
        if today < exp - timedelta(days=365):
            return {"error": {"code": "CONFLICT", "message": "Permit is not eligible for renewal (more than 1 year before expiration).",
                              "details": [{"field": "expiration_date", "reason": "more than 1 year away"}]}}
        # require NEPA on referenced allotments
        tstart = term_start or permit.expiration_date
        try:
            ts = _parse_date(tstart)
        except ValueError:
            return {"error": {"code": "VALIDATION_ERROR", "message": "Invalid term_start.", "details": []}}
        tend = ts.replace(year=ts.year + permit.term_years) - timedelta(days=1)
        self.config.rn_seq += 1
        rn_id = f"rn-{self.config.rn_seq}"
        rn = RenewalRecord(renewal_id=rn_id, permit_id=permit_id,
                           prior_expiration_date=permit.expiration_date, term_start=tstart,
                           term_end=tend.isoformat(), renewal_type=renewal_type, status="issued",
                           issued_date=self.config.current_time)
        self.config.renewals[rn_id] = rn
        # update permit
        permit.expiration_date = tend.isoformat()
        permit.preference_aum = self._sum_authorized_aum(permit_id)
        permit.effective_date = tstart
        permit.status = "renewed" if today < tend else "active"
        permit.reason = None
        return {"renewal": rn.model_dump(),
                "permit": {"permit_id": permit.permit_id, "status": permit.status,
                           "expiration_date": permit.expiration_date, "preference_aum": permit.preference_aum}}

    @tool
    def terminate_permit(self, permit_id: str, reason: str,
                         notice_date: Optional[str] = None, action: str = "notice") -> dict:
        """Notice, cancel, suspend, or reinstate a permit.

        Args:
            permit_id: Permit ID.
            reason: nonpayment/noncompliance/expiration/requested_by_permittee/violation.
            notice_date: Notice date (defaults to today).
            action: notice/cancel/suspend/reinstate.

        Returns:
            The termination record and updated permit.
        """
        if action not in ("notice", "cancel", "suspend", "reinstate"):
            return {"error": {"code": "VALIDATION_ERROR", "message": "action must be notice/cancel/suspend/reinstate.",
                              "details": []}}
        if reason not in ("nonpayment", "noncompliance", "expiration", "requested_by_permittee", "violation"):
            return {"error": {"code": "VALIDATION_ERROR", "message": "Invalid reason.", "details": []}}
        permit = self.config.permits.get(permit_id)
        if not permit:
            return {"error": {"code": "NOT_FOUND", "message": f"Permit {permit_id} not found.", "details": []}}
        ndate = notice_date or self.config.current_time
        try:
            nd = _parse_date(ndate)
        except ValueError:
            return {"error": {"code": "VALIDATION_ERROR", "message": "Invalid notice_date.", "details": []}}

        existing = [t for t in self.config.terminations.values() if t.permit_id == permit_id]
        latest = max(existing, key=lambda t: t.notice_date) if existing else None

        if action == "notice":
            if latest and latest.status in ("cancelled", "suspended", "reinstated"):
                return {"error": {"code": "CONFLICT", "message": "Permit already has an acted-upon termination.",
                                  "details": []}}
            tot = round(len(self.config.terminations.values()) // 10)
            self.config.tm_seq += 1
            tm_id = f"tm-{self.config.tm_seq}"
            cure = (nd + timedelta(days=self.config.office.policy_windows["cure_days"])).isoformat()
            tr = TerminationRecord(termination_id=tm_id, permit_id=permit_id, reason=reason,
                                   notice_date=ndate, cure_deadline=cure, status="noticed")
            self.config.terminations[tm_id] = tr
            return {"termination": tr.model_dump(),
                    "permit": {"permit_id": permit.permit_id, "status": permit.status, "reason": permit.reason}}
        if action == "cancel":
            if not (latest and latest.status == "noticed"):
                return {"error": {"code": "CONFLICT", "message": "Cannot cancel a permit that is not noticed.",
                                  "details": [{"field": "action", "reason": "invalid transition"}]}}
            latest.status = "cancelled"
            latest.termination_date = f"{latest.notice_date[:4]}-12-31"
            permit.status = "cancelled"
            permit.reason = reason
            return {"termination": latest.model_dump(),
                    "permit": {"permit_id": permit.permit_id, "status": permit.status, "reason": permit.reason}}
        if action == "suspend":
            if not (latest and latest.status == "noticed"):
                return {"error": {"code": "CONFLICT", "message": "Cannot suspend a permit that is not noticed.",
                                  "details": [{"field": "action", "reason": "invalid transition"}]}}
            latest.status = "suspended"
            latest.termination_date = self.config.current_time
            permit.status = "suspended"
            permit.reason = reason
            return {"termination": latest.model_dump(),
                    "permit": {"permit_id": permit.permit_id, "status": permit.status, "reason": permit.reason}}
        # reinstate
        if not (latest and latest.status == "suspended"):
            return {"error": {"code": "CONFLICT", "message": "Cannot reinstate a permit that is not suspended.",
                              "details": [{"field": "action", "reason": "invalid transition"}]}}
        latest.status = "reinstated"
        latest.termination_date = None
        latest.reinstatement_note = f"Reinstated on {self.config.current_time}"
        permit.status = "active"
        permit.reason = None
        return {"termination": latest.model_dump(),
                "permit": {"permit_id": permit.permit_id, "status": permit.status, "reason": permit.reason}}

    # ----------------- deadline synthesis -----------------
    def _synthesize_deadlines(self):
        self.config.eval_overdue()
        today = self._today()
        dl = []
        # billing deadlines
        for u in self.config.uses.values():
            if u.status in ("paid", "waived"):
                continue
            dl.append({
                "deadline_id": f"dl-bill-{u.use_id}",
                "category": "billing", "subject_type": "billing", "subject_id": u.permit_id,
                "obligation": "Pay grazing fee", "regulation": "43 CFR 4130.8",
                "basis_date": u.bill_date, "due_date": u.due_date, "status": _dl_status(u.due_date, today),
                "consequence": "Nonpayment may lead to permit cancellation",
            })
        # renewal deadlines for active permits within window
        for p in self.config.permits.values():
            if p.status in ("active", "renewed") and p.expiration_date:
                exp = _parse_date(p.expiration_date)
                if today <= exp:
                    dl.append({
                        "deadline_id": f"dl-rn-{p.permit_id}",
                        "category": "renewal", "subject_type": "permit", "subject_id": p.permit_id,
                        "obligation": "Initiate 10-year permit renewal", "regulation": "43 CFR 4130.2",
                        "basis_date": (exp - timedelta(days=365)).isoformat(), "due_date": p.expiration_date,
                        "status": _dl_status(p.expiration_date, today),
                        "consequence": "Permit expires; grazing authorization lapses",
                    })
        # termination cure deadlines
        for t in self.config.terminations.values():
            if t.status == "noticed" and t.cure_deadline:
                dl.append({
                    "deadline_id": f"dl-tm-{t.termination_id}",
                    "category": "termination", "subject_type": "permit", "subject_id": t.permit_id,
                    "obligation": f"Cure {t.reason} or permit will be cancelled", "regulation": "43 CFR 4130.8",
                    "basis_date": t.notice_date, "due_date": t.cure_deadline,
                    "status": _dl_status(t.cure_deadline, today),
                    "consequence": "Permit cancellation at end of grazing year",
                })
        # transfers pending decision
        for tr in self.config.transfers.values():
            if tr.status == "filed":
                dl.append({
                    "deadline_id": f"dl-tr-{tr.transfer_id}",
                    "category": "transfer", "subject_type": "permit", "subject_id": tr.permit_id,
                    "obligation": "Decide preference transfer", "regulation": "43 CFR 4110.2-4",
                    "basis_date": tr.filing_date, "due_date": f"{tr.effective_grazing_year}-12-31",
                    "status": _dl_status(f"{tr.effective_grazing_year}-12-31", today),
                    "consequence": "Transfer lapses; preference retained by grantor",
                })
        return dl

    @tool
    def list_deadlines(self, category: Optional[str] = None, subject_id: Optional[str] = None,
                       horizon_days: int = 30, include_overdue: bool = True,
                       limit: int = 20, offset: int = 0) -> dict:
        """Provide a derived inventory of statutory obligations.

        Args:
            category: billing/renewal/termination/transfer.
            subject_id: Filter by subject (permit) ID.
            horizon_days: Only deadlines due within this many days.
            include_overdue: Include overdue deadlines.
            limit: Max rows.
            offset: Skip offset.

        Returns:
            Envelope with deadline records and meta.
        """
        if category is not None and category not in ("billing", "renewal", "termination", "transfer"):
            return {"error": {"code": "INVALID_PARAMETER", "message": "Invalid category.", "details": []}}
        today = self._today()
        rows = self._synthesize_deadlines()
        if category:
            rows = [r for r in rows if r["category"] == category]
        if subject_id:
            rows = [r for r in rows if r["subject_id"] == subject_id]

        def in_horizon(r):
            if r["status"] == "overdue":
                return include_overdue
            due = _parse_date(r["due_date"])
            return (due - today).days <= horizon_days

        rows = [r for r in rows if in_horizon(r)]
        rows = sorted(rows, key=lambda r: r["due_date"])
        total = len(rows)
        rows = rows[offset:offset + limit]
        return {"data": rows, "meta": {"limit": limit, "offset": offset, "total": total}}

    @tool
    def check_compliance(self, permit_id: Optional[str] = None,
                         as_of: Optional[str] = None) -> dict:
        """Run an audit sweep over permits.

        Args:
            permit_id: Optional: restrict check to one permit.
            as_of: As-of date (defaults to today).

        Returns:
            Findings list with violation codes and remedies.
        """
        self.config.eval_overdue()
        today = as_of or self.config.current_time
        try:
            t = _parse_date(today)
        except ValueError:
            return {"error": {"code": "VALIDATION_ERROR", "message": "Invalid as_of date.", "details": []}}
        if permit_id and permit_id not in self.config.permits:
            return {"error": {"code": "NOT_FOUND", "message": f"Permit {permit_id} not found.", "details": []}}
        permits = [self.config.permits[permit_id]] if permit_id else list(self.config.permits.values())
        findings = []
        for p in permits:
            tnum = p.permit_number
            # NV-1 nonpayment
            for u in self.config.uses.values():
                if u.permit_id == p.permit_id and u.status == "overdue":
                    findings.append(self._finding(p, "NV-1"))
                    break
            # NV-3 overuse: billed_aum > authorized_aum impossible; check total authorizations vs capacity
            for a in self.config.authorizations.values():
                if a.permit_id != p.permit_id:
                    continue
            # NV-4 / NV-5 can surface if a termination exists
            tm = [t for t in self.config.terminations.values() if t.permit_id == p.permit_id]
            if any(t.status == "noticed" for t in tm):
                # determine violation from reason
                reason = next((t.reason for t in tm if t.status == "noticed"), None)
                if reason == "noncompliance":
                    findings.append(self._finding(p, "NV-4"))
                elif reason == "violation":
                    findings.append(self._finding(p, "NV-2"))
        # dedupe by (permit, code)
        seen = set()
        dedupe = []
        for f in findings:
            key = (f["permit_id"], f["violation_code"])
            if key not in seen:
                seen.add(key)
                f["as_of"] = today
                dedupe.append(f)
        # remove as_of inside findings; report top-level
        for f in dedupe:
            f.pop("as_of", None)
        return {"findings": dedupe, "as_of": today}

    def _finding(self, p, code):
        v = VIOLATION_CODES[code]
        return {"permit_id": p.permit_id, "permit_number": p.permit_number,
                "violation_code": code, "severity": v["severity"], "description": v["description"],
                "regulation": v["regulation"], "remedy": v["remedy"]}


# ---------------- helpers ----------------
def _valid_season(s):
    try:
        datetime.strptime(s, "%m-%d")
        return True
    except ValueError:
        return False


def season_within(s1, e1, s2, e2):
    """Check whether season [s1,e1] falls within [s2,e2] as month-day ranges."""
    def key(s):
        m, d = s.split("-")
        return int(m) * 100 + int(d)
    return key(s2) <= key(s1) and key(e1) <= key(e2)


def _dl_status(due_str, today):
    due = _parse_date(due_str)
    if due < today:
        return "overdue"
    if due == today:
        return "due"
    return "upcoming"


def advance(state: dict, new_time: str) -> dict:
    """Advance the environment clock; recompute overdue statuses."""
    state["current_time"] = new_time
    office = state.get("office", {})
    office["today"] = new_time
    state["office"] = office
    # recompute overdue for uses
    try:
        today = _parse_date(new_time)
    except ValueError:
        return state
    for u in state.get("uses", {}).values():
        if u.get("status") in ("billed", "overdue") and u.get("due_date"):
            if _parse_date(u["due_date"]) < today:
                u["status"] = "overdue"
            else:
                u["status"] = "billed"
    return state


TOOL_CLASS = RangelandGrazingDesk
