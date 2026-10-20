from datetime import datetime, date, timedelta
import re

from pydantic import BaseModel, Field
from typing import Dict, List, Optional

from src.utils.decorator import tool

# ============================================================================
# Database Schema
# ============================================================================

class Debtor(BaseModel):
    """An organization or individual obligor on whose name the office indexes filings."""
    debtor_id: str = Field(..., description="Unique debtor identifier, e.g. 'dbr_88102'.")
    name: str = Field(..., description="Legal name of the debtor.")
    org_type: str = Field(..., description="One of individual, corporation, limited-liability-company, general-partnership, limited-partnership, limited-liability-partnership, business-trust, estate, trust, other.")
    is_registered_organization: bool = Field(..., description="Whether the debtor is a registered organization requiring a jurisdiction ID.")
    state_of_org: Optional[str] = Field(default=None, description="State of organization, null for individuals.")
    org_jurisdiction_id: Optional[str] = Field(default=None, description="SOS number or EIN for registered organizations.")
    address: Optional[str] = Field(default=None, description="Debtor address.")
    status: str = Field(default="active", description="active or inactive; filing tools refuse inactive debtors.")
    created_at: str = Field(..., description="Creation timestamp (ISO-8601).")


class FinancingStatement(BaseModel):
    """The central aggregate; a filed UCC-1 and the unit of perfection."""
    file_number: str = Field(..., description="Office-assigned file number, e.g. '2024-0471834'.")
    file_type: str = Field(default="initial", description="initial or transmitting_utility.")
    status: str = Field(default="active", description="active, lapsed, or terminated.")
    filed_at: str = Field(..., description="Recorded timestamp anchoring lapse arithmetic.")
    lapse_date: Optional[str] = Field(default=None, description="filed_at + 5 years; null for transmitting_utility.")
    continuation_window_open: Optional[str] = Field(default=None, description="lapse_date - 6 months.")
    continuation_window_close: Optional[str] = Field(default=None, description="lapse_date.")
    original_debtor_name: str = Field(..., description="Debtor name at initial filing.")
    current_debtor_name: str = Field(..., description="Updated by a name-change amendment.")
    last_name_change_at: Optional[str] = Field(default=None, description="Date of most recent name change, null if none.")
    name_change_checkpoint_at: Optional[str] = Field(default=None, description="last_name_change_at + 4 months.")
    debtors: List[Dict] = Field(default_factory=list, description="Array of debtor references with name and role 'debtor'.")
    additional_debtors: List[Dict] = Field(default_factory=list, description="Additional debtors, empty if none.")
    secured_party: str = Field(..., description="The desk lender at filing.")
    assignee_secured_party: Optional[str] = Field(default=None, description="Assignee who becomes secured party of record.")
    collateral_category: str = Field(..., description="Valid UCC-1 collateral category code.")
    collateral_description: str = Field(..., description="Collateral description.")
    obligation_satisfied_at: Optional[str] = Field(default=None, description="Date obligation satisfied.")
    termination_demand_at: Optional[str] = Field(default=None, description="Date a termination demand was received.")
    termination_due_at: Optional[str] = Field(default=None, description="Earlier of satisfaction+1mo or demand+20days.")
    authorized_termination: bool = Field(default=True, description="Whether termination is authorized per UCC § 9-509(d)(2).")
    terminated_at: Optional[str] = Field(default=None, description="Date the filing was terminated.")
    amendment_ids: List[str] = Field(default_factory=list, description="IDs of UccAmendment rows linked.")
    created_at: str = Field(..., description="Creation timestamp.")
    updated_at: str = Field(..., description="Last update timestamp.")


class UccAmendment(BaseModel):
    """One UCC-3 event against a FinancingStatement."""
    amendment_id: str = Field(..., description="Unique amendment identifier.")
    file_number: str = Field(..., description="Parent financing statement file number.")
    amendment_type: str = Field(..., description="continuation, termination, add_collateral, delete_collateral, add_debtor, delete_debtor, name_change, or assignment.")
    filed_at: str = Field(..., description="Recorded timestamp.")
    effective: bool = Field(..., description="Whether the amendment is within its statutory window.")
    effect: str = Field(..., description="Description of what changed.")
    fee_paid: bool = Field(..., description="Whether the filing fee was paid.")
    created_at: str = Field(..., description="Creation timestamp.")


class SearchLine(BaseModel):
    """One disclosed financing statement in a UCC-11 report."""
    line_id: str = Field(..., description="Unique line identifier.")
    search_id: str = Field(..., description="Parent search identifier.")
    file_number: str = Field(..., description="Disclosed filing's file number.")
    record_status: str = Field(..., description="active, lapsed, or terminated.")
    filed_at: str = Field(..., description="Filing date.")
    lapse_date: Optional[str] = Field(default=None, description="Lapse date of disclosed filing.")
    secured_party: str = Field(..., description="Secured party of record.")
    collateral_category: str = Field(..., description="Collateral category code.")
    matching_name: str = Field(..., description="Normalized indexed debtor name that matched.")


class SearchRecord(BaseModel):
    """A UCC-11 search executed against the office index."""
    search_id: str = Field(..., description="Unique search identifier.")
    search_logic: str = Field(default="MAR_2020_standard", description="MAR_2020_standard.")
    debtor_name_query: str = Field(..., description="The debtor name as queried.")
    normalized_query: str = Field(..., description="Name after IACA MAR § 5.0 normalization.")
    search_type: str = Field(..., description="uncertified or certified.")
    searched_at: str = Field(..., description="Timestamp of the search.")
    result_count: int = Field(..., ge=0, description="Number of disclosed financing statements.")
    status: str = Field(..., description="completed or no_matches.")
    certification_fee_paid: bool = Field(..., description="True for certified searches.")
    lines: List[SearchLine] = Field(default_factory=list, description="Disclosed SearchLines.")


class Deadline(BaseModel):
    """Derived, never-stored obligation computed on demand against DeskProfile.today."""
    deadline_id: str = Field(..., description="Synthetic identifier for the deadline instance.")
    kind: str = Field(..., description="lapse, continuation_window_opens, continuation_window_closes, name_change_checkpoint, or termination_due.")
    subject_type: str = Field(default="financing_statement", description="financing_statement.")
    subject_id: str = Field(..., description="File number of the subject filing.")
    basis_date: Optional[str] = Field(default=None, description="The date from which the deadline was derived.")
    due_at: str = Field(..., description="The due date of the obligation.")
    days_remaining: int = Field(..., description="Days from today to due_at, negative if past.")
    status: str = Field(..., description="open, due_now, overdue, or window_closed.")
    consequence: str = Field(..., description="Statutory consequence of missing the deadline.")


class DeskProfile(BaseModel):
    """Singleton identity and clock."""
    desk_id: str = Field(default="dl_001", description="Lender identifier.")
    lender_name: str = Field(default="First Lending Corp", description="The secured party name.")
    jurisdiction_code: str = Field(default="DE", description="Filing-office state.")
    filing_office: str = Field(default="Delaware Secretary of State, UCC Division", description="Filing-office display name.")
    fee_schedule: Dict[str, int] = Field(default_factory=lambda: {
        "ucc1_filing": 4000,
        "ucc3_filing": 4000,
        "ucc11_search_uncertified": 1500,
        "ucc11_search_certified": 3000,
        "image_copy": 500,
        "additional_secured_party_fee": 1200,
    }, description="Per-filing fees in USD cents.")
    lapse_period_months: int = Field(default=60, description="Initial effectiveness period, 60 months.")
    continuation_window_months: int = Field(default=6, description="Window before lapse, 6 months.")
    name_change_grace_months: int = Field(default=4, description="Grace period, 4 months.")
    termination_months: int = Field(default=1, description="Months to file a termination after satisfaction.")
    termination_demand_days: int = Field(default=20, description="Days to file a termination after demand.")
    search_logic_version: str = Field(default="MAR_2020_standard", description="IACA MAR § 5.0 version.")


class MainModel(BaseModel):
    """Top-level model holding the complete state."""
    current_time: str = Field(default="2025-02-01T00:00:00Z", description="Current time as an ISO-8601 string; runtime advances it.")
    profile: DeskProfile = Field(default_factory=DeskProfile, description="Desk identity and clock.")
    debtors: Dict[str, Debtor] = Field(default_factory=dict, description="Debtors keyed by debtor_id.")
    financing_statements: Dict[str, FinancingStatement] = Field(default_factory=dict, description="Financing statements keyed by file_number.")
    amendments: Dict[str, UccAmendment] = Field(default_factory=dict, description="UCC-3 amendments keyed by amendment_id.")
    searches: Dict[str, SearchRecord] = Field(default_factory=dict, description="UCC-11 searches keyed by search_id.")
    search_lines: Dict[str, SearchLine] = Field(default_factory=dict, description="Search lines keyed by line_id.")
    file_seq: int = Field(default=1, description="Deterministic file-number sequence counter.")
    debtor_seq: int = Field(default=1000, description="Deterministic debtor-id sequence counter.")
    amendment_seq: int = Field(default=1000, description="Deterministic amendment-id sequence counter.")
    search_seq: int = Field(default=4000, description="Deterministic search-id sequence counter.")
    line_seq: int = Field(default=1000, description="Deterministic search-line sequence counter.")
    reference_tables: Dict[str, List[Dict]] = Field(default_factory=dict, description="Controlled vocabulary reference tables.")


DATABASE_SCHEMA = [Debtor, FinancingStatement, UccAmendment, SearchLine, SearchRecord, Deadline, DeskProfile, MainModel]

# ============================================================================
# Authoring policy
# ============================================================================

AUTHORING_POLICY = {
    "seed": ["/profile", "/debtors", "/financing_statements", "/amendments", "/searches", "/search_lines"],
    "advance": ["/current_time"],
    "protected": ["/financing_statements/*/file_number", "/financing_statements/*/original_debtor_name",
                  "/financing_statements/*/created_at", "/debtors/*/debtor_id"],
    "collections": {
        "/financing_statements": {"key": "file_number", "counter": "/file_seq"},
        "/debtors": {"key": "debtor_id", "counter": "/debtor_seq"},
        "/amendments": {"key": "amendment_id", "counter": "/amendment_seq"},
        "/searches": {"key": "search_id", "counter": "/search_seq"},
        "/search_lines": {"key": "line_id", "counter": "/line_seq"},
    },
}


class UCCLienPerfectionDesk:
    """UCC Article 9 lien-perfection & filings desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        if not self.config.reference_tables:
            self._seed_reference_tables()

    # ------------------------------------------------------------------
    # Reference data seeding
    # ------------------------------------------------------------------
    def _seed_reference_tables(self):
        self.config.reference_tables = {
            "collateral_categories": [
                {"code": "accounts", "label": "Accounts"},
                {"code": "agricultural-lien", "label": "Agricultural Lien"},
                {"code": "as-extracted-collateral", "label": "As-Extracted Collateral"},
                {"code": "commercial-tort-claims", "label": "Commercial Tort Claims"},
                {"code": "deposit-accounts", "label": "Deposit Accounts"},
                {"code": "equipment", "label": "Equipment"},
                {"code": "farm-products", "label": "Farm Products"},
                {"code": "fixtures", "label": "Fixtures"},
                {"code": "general-intangibles", "label": "General Intangibles"},
                {"code": "goods-being-installed", "label": "Goods Being Installed"},
                {"code": "inventory", "label": "Inventory"},
                {"code": "investment-property", "label": "Investment Property"},
                {"code": "letter-of-credit-rights", "label": "Letter-of-Credit Rights"},
                {"code": "livestock", "label": "Livestock"},
                {"code": "manufactured-homes", "label": "Manufactured Homes"},
                {"code": "minerals", "label": "Minerals"},
                {"code": "negotiable-instruments", "label": "Negotiable Instruments"},
                {"code": "timber", "label": "Timber"},
                {"code": "other", "label": "Other"},
                {"code": "vehicle", "label": "Vehicle"},
            ],
            "org_types": [
                {"code": "individual", "label": "Individual"},
                {"code": "corporation", "label": "Corporation"},
                {"code": "limited-liability-company", "label": "Limited Liability Company"},
                {"code": "general-partnership", "label": "General Partnership"},
                {"code": "limited-partnership", "label": "Limited Partnership"},
                {"code": "limited-liability-partnership", "label": "Limited Liability Partnership"},
                {"code": "business-trust", "label": "Business Trust"},
                {"code": "estate", "label": "Estate"},
                {"code": "trust", "label": "Trust"},
                {"code": "other", "label": "Other"},
            ],
            "amendment_types": [
                {"code": "continuation", "label": "Continuation"},
                {"code": "termination", "label": "Termination"},
                {"code": "add_collateral", "label": "Add Collateral"},
                {"code": "delete_collateral", "label": "Delete Collateral"},
                {"code": "add_debtor", "label": "Add Debtor"},
                {"code": "delete_debtor", "label": "Delete Debtor"},
                {"code": "name_change", "label": "Name Change"},
                {"code": "assignment", "label": "Assignment"},
            ],
            "filing_statuses": [
                {"code": "active", "label": "Active"},
                {"code": "lapsed", "label": "Lapsed"},
                {"code": "terminated", "label": "Terminated"},
            ],
            "search_logic": [
                {"code": "MAR_2020_standard", "label": "IACA MAR § 5.0 standard"},
            ],
            "fee_schedule": [
                {"code": "ucc1_filing", "fee_cents": 4000, "label": "UCC-1 filing"},
                {"code": "ucc3_filing", "fee_cents": 4000, "label": "UCC-3 filing"},
                {"code": "ucc11_search_uncertified", "fee_cents": 1500, "label": "UCC-11 uncertified"},
                {"code": "ucc11_search_certified", "fee_cents": 3000, "label": "UCC-11 certified"},
                {"code": "image_copy", "fee_cents": 500, "label": "Image copy"},
                {"code": "additional_secured_party_fee", "fee_cents": 1200, "label": "Additional secured party"},
            ],
            "deadline_kinds": [
                {"code": "lapse", "label": "Lapse"},
                {"code": "continuation_window_opens", "label": "Continuation window opens"},
                {"code": "continuation_window_closes", "label": "Continuation window closes"},
                {"code": "name_change_checkpoint", "label": "Name change checkpoint"},
                {"code": "termination_due", "label": "Termination due"},
            ],
            "compliance_consequences": [
                {"code": "lapse", "consequence": "Effectiveness expires at lapse; re-perfection requires a new UCC-1 (new priority position)."},
                {"code": "continuation_window_opens", "consequence": "Continuation window has opened; a continuation may now be filed."},
                {"code": "continuation_window_closes", "consequence": "Failure to file a continuation before this date lapses the filing; re-perfection requires a new UCC-1 (UCC § 9-515)."},
                {"code": "name_change_checkpoint", "consequence": "Perfection not effective against collateral acquired after this date without a new filing naming the new name."},
                {"code": "termination_due", "consequence": "Failure to file a termination by this date creates liability under UCC § 9-625(f) ($500 for consumer goods or actual damages)."},
            ],
        }
        self._seed_fixtures()

    # ------------------------------------------------------------------
    # Date / time helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_date(value):
        if isinstance(value, date) and not isinstance(value, datetime):
            return value
        if isinstance(value, datetime):
            return value.date()
        s = str(value)
        try:
            return date.fromisoformat(s)
        except ValueError:
            # Accept full ISO datetime strings (e.g. '2026-08-22T00:00:00Z') by
            # reusing the _parse_dt handling that tolerates the Z timezone suffix,
            # then taking the date part.
            return UCCLienPerfectionDesk._parse_dt(s).date()

    @staticmethod
    def _parse_dt(value):
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))

    def _today(self):
        t = self.config.current_time
        try:
            return self._parse_dt(t).date()
        except ValueError:
            return self._parse_date("2025-02-01")

    def _add_months(self, d, months):
        month = d.month - 1 + months
        year = d.year + month // 12
        month = month % 12 + 1
        day = min(d.day, [31, 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28,
                          31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1])
        return date(year, month, day)

    def _is_valid_category(self, code):
        return any(r["code"] == code for r in self.config.reference_tables["collateral_categories"])

    def _is_valid_org_type(self, code):
        return any(r["code"] == code for r in self.config.reference_tables["org_types"])

    # ------------------------------------------------------------------
    # IACA MAR § 5.0 normalization
    # ------------------------------------------------------------------
    def normalize_name(self, name):
        s = name.strip().upper()
        tokens = re.split(r"\s+", s)
        tokens = [t for t in tokens if t]
        suffix_set = {"CO", "COMPANY", "CORP", "CORPORATION", "INC", "INCORPORATED",
                      "L.L.C.", "LLC", "LTD", "LIMITED", "L.P.", "LP", "L.L.P.", "LLP",
                      "PLLC", "P.C.", "PC", "P.A.", "TRUST"}
        while tokens and tokens[0] in {"A", "AN", "THE"}:
            tokens.pop(0)
        while tokens and tokens[-1] in suffix_set:
            tokens.pop()
        joined = "".join(tokens)
        joined = re.sub(r"[^A-Z0-9]", "", joined)
        return joined

    # ------------------------------------------------------------------
    # Error helper
    # ------------------------------------------------------------------
    @staticmethod
    def _error(code, message, subject_id, details=None):
        return {"error": {"code": code, "message": message,
                          "subject_id": subject_id, "details": details or {}}}

    # ------------------------------------------------------------------
    # Deadline computation
    # ------------------------------------------------------------------
    def _consequence(self, kind):
        for r in self.config.reference_tables["compliance_consequences"]:
            if r["code"] == kind:
                return r["consequence"]
        return ""

    @staticmethod
    def _consequence_static(kind, ref_tables):
        for r in ref_tables["compliance_consequences"]:
            if r["code"] == kind:
                return r["consequence"]
        return ""

    @staticmethod
    def _mk_deadline(kind, subject_id, basis_date, due_at, today, ref_tables):
        due = UCCLienPerfectionDesk._parse_date(due_at)
        days = (due - today).days
        if days < 0:
            status = "overdue"
        elif days == 0:
            status = "due_now"
        else:
            status = "open"
        return Deadline(
            deadline_id=f"dl_{kind}_{subject_id}",
            kind=kind,
            subject_type="financing_statement",
            subject_id=subject_id,
            basis_date=basis_date,
            due_at=due.isoformat(),
            days_remaining=days,
            status=status,
            consequence=UCCLienPerfectionDesk._consequence_static(kind, ref_tables),
        )

    def _compute_deadlines(self, fs, today):
        out = []
        ref = self.config.reference_tables
        if fs.file_type == "transmitting_utility":
            return out
        if fs.lapse_date:
            out.append(self._mk_deadline("lapse", fs.file_number, fs.filed_at, fs.lapse_date, today, ref))
        if fs.continuation_window_open and fs.continuation_window_close:
            out.append(self._mk_deadline("continuation_window_opens", fs.file_number, fs.lapse_date,
                                         fs.continuation_window_open, today, ref))
            out.append(self._mk_deadline("continuation_window_closes", fs.file_number, fs.lapse_date,
                                         fs.continuation_window_close, today, ref))
        if fs.name_change_checkpoint_at and fs.current_debtor_name != fs.original_debtor_name:
            out.append(self._mk_deadline("name_change_checkpoint", fs.file_number,
                                         fs.last_name_change_at or fs.filed_at,
                                         fs.name_change_checkpoint_at, today, ref))
        if fs.termination_due_at and fs.status != "terminated":
            out.append(self._mk_deadline("termination_due", fs.file_number,
                                         fs.obligation_satisfied_at or fs.termination_demand_at or fs.filed_at,
                                         fs.termination_due_at, today, ref))
        return out

    def _next_deadline(self, fs, today):
        deadlines = self._compute_deadlines(fs, today)
        if not deadlines:
            return None
        future = [d for d in deadlines if d.days_remaining >= 0]
        pool = future if future else deadlines
        d = min(pool, key=lambda x: x.due_at)
        return {"kind": d.kind, "due_at": d.due_at, "days_remaining": d.days_remaining}

    def _inline_deadlines(self, fs, today):
        dls = self._compute_deadlines(fs, today)
        d = {}
        for dl in dls:
            d[dl.kind] = {"kind": dl.kind, "due_at": dl.due_at, "days_remaining": dl.days_remaining, "status": dl.status}
        return d

    def _recompute_termination_due(self, fs):
        candid = []
        if fs.obligation_satisfied_at:
            candid.append(self._add_months(self._parse_date(fs.obligation_satisfied_at),
                                           self.config.profile.termination_months).isoformat())
        if fs.termination_demand_at:
            candid.append((self._parse_date(fs.termination_demand_at)
                           + timedelta(days=self.config.profile.termination_demand_days)).isoformat())
        if candid:
            fs.termination_due_at = min(candid)
        else:
            fs.termination_due_at = None
        return fs

    # ------------------------------------------------------------------
    # Fixtures seeding
    # ------------------------------------------------------------------
    def _seed_fixtures(self):
        if self.config.debtors or self.config.financing_statements:
            return
        acme = Debtor(
            debtor_id="dbr_88102", name="Acme Manufacturing LLC",
            org_type="limited-liability-company", is_registered_organization=True,
            state_of_org="DE", org_jurisdiction_id="EIN-45-8871204",
            address="100 Industrial Way", status="active",
            created_at="2024-01-10T00:00:00Z")
        beta = Debtor(
            debtor_id="dbr_99113", name="Beta Supply Co",
            org_type="corporation", is_registered_organization=True,
            state_of_org="PA", org_jurisdiction_id="EIN-23-118873",
            address="42 Commerce Blvd", status="active",
            created_at="2024-01-10T00:00:00Z")
        self.config.debtors[acme.debtor_id] = acme
        self.config.debtors[beta.debtor_id] = beta
        self.config.debtor_seq = 1000

        acme_fs = FinancingStatement(
            file_number="2024-0471834", file_type="initial", status="active",
            filed_at="2024-11-18T14:02:17Z",
            lapse_date="2029-11-18",
            continuation_window_open="2029-05-18",
            continuation_window_close="2029-11-18",
            original_debtor_name="Acme Manufacturing LLC",
            current_debtor_name="Acme Manufacturing LLC",
            debtors=[{"debtor_id": "dbr_88102", "name": "Acme Manufacturing LLC", "role": "debtor"}],
            additional_debtors=[],
            secured_party="First Lending Corp",
            collateral_category="equipment",
            collateral_description="All equipment as defined in UCC §9-102(a)(33), wherever located.",
            created_at="2024-11-18T14:02:17Z", updated_at="2024-11-18T14:02:17Z")
        self.config.financing_statements[acme_fs.file_number] = acme_fs
        self.config.file_seq = max(self.config.file_seq, 48381)

        tu_fs = FinancingStatement(
            file_number="2024-0000001", file_type="transmitting_utility", status="active",
            filed_at="2024-06-01T09:00:00Z", lapse_date=None,
            continuation_window_open=None, continuation_window_close=None,
            original_debtor_name="Acme Manufacturing LLC", current_debtor_name="Acme Manufacturing LLC",
            debtors=[{"debtor_id": "dbr_88102", "name": "Acme Manufacturing LLC", "role": "debtor"}],
            additional_debtors=[], secured_party="First Lending Corp",
            collateral_category="general-intangibles",
            collateral_description="All accounts and general intangibles.",
            created_at="2024-06-01T09:00:00Z", updated_at="2024-06-01T09:00:00Z")
        self.config.financing_statements[tu_fs.file_number] = tu_fs

        beta_fs = FinancingStatement(
            file_number="2020-0004321", file_type="initial", status="active",
            filed_at="2020-02-01T10:00:00Z", lapse_date="2025-02-01",
            continuation_window_open="2024-08-01", continuation_window_close="2025-02-01",
            original_debtor_name="Beta Supply Co", current_debtor_name="Beta Supply Co",
            debtors=[{"debtor_id": "dbr_99113", "name": "Beta Supply Co", "role": "debtor"}],
            additional_debtors=[], secured_party="First Lending Corp",
            collateral_category="inventory",
            collateral_description="All inventory of Beta Supply Co.",
            created_at="2020-02-01T10:00:00Z", updated_at="2020-02-01T10:00:00Z")
        self.config.financing_statements[beta_fs.file_number] = beta_fs

    def _assign_file_number(self):
        seq = self.config.file_seq
        self.config.file_seq = seq + 1
        year = self._today().year
        return f"{year}-{seq:07d}"

    def _next_debtor_id(self):
        seq = self.config.debtor_seq
        self.config.debtor_seq = seq + 1
        return f"dbr_{seq:05d}"

    def _next_amendment_id(self):
        seq = self.config.amendment_seq
        self.config.amendment_seq = seq + 1
        return f"am_{seq:04d}"

    def _next_search_id(self):
        seq = self.config.search_seq
        self.config.search_seq = seq + 1
        return f"SR-{seq}"

    def _next_line_id(self):
        seq = self.config.line_seq
        self.config.line_seq = seq + 1
        return f"sl_{seq}"

    def _add_amendment(self, fs, amendment_type, effect, fee_paid=True):
        ts = self.config.current_time
        aid = self._next_amendment_id()
        am = UccAmendment(
            amendment_id=aid, file_number=fs.file_number, amendment_type=amendment_type,
            filed_at=ts, effective=True, effect=effect, fee_paid=fee_paid, created_at=ts)
        self.config.amendments[aid] = am
        fs.amendment_ids.append(aid)
        fs.updated_at = ts
        return am

    # ------------------------------------------------------------------
    # @tool implementations
    # ------------------------------------------------------------------

    @tool
    def get_desk_profile(self) -> dict:
        """Return the desk profile including today and all statutory windows.

        Returns:
            DeskProfile object with today, windows, fee schedule, search-logic version.
        """
        p = self.config.profile
        return {
            "desk_id": p.desk_id,
            "lender_name": p.lender_name,
            "jurisdiction_code": p.jurisdiction_code,
            "filing_office": p.filing_office,
            "fee_schedule": dict(p.fee_schedule),
            "lapse_period_months": p.lapse_period_months,
            "continuation_window_months": p.continuation_window_months,
            "name_change_grace_months": p.name_change_grace_months,
            "termination_months": p.termination_months,
            "termination_demand_days": p.termination_demand_days,
            "search_logic_version": p.search_logic_version,
            "today": self._today().isoformat(),
        }

    @tool
    def get_reference_data(self, table: str, query: str = None, limit: int = 50) -> dict:
        """Return rows from a named reference table.

        Args:
            table: Reference table name.
            query: Optional filter text.
            limit: Maximum rows to return.

        Returns:
            Dictionary with table and rows.
        """
        if table not in self.config.reference_tables:
            valid_tables = sorted(self.config.reference_tables.keys())
            return self._error(
                "UNKNOWN_TABLE",
                "Unknown reference table; the available tables are: " + ", ".join(valid_tables) + ".",
                table,
                details={"valid_tables": valid_tables},
            )
        rows = self.config.reference_tables[table]
        if query:
            q = query.lower()
            rows = [r for r in rows if q in str(r.get("code", "")).lower() or q in str(r.get("label", "")).lower()]
        return {"table": table, "rows": rows[:limit]}

    @tool
    def list_debtors(self, name_contains: str = None, org_type: str = None, status: str = None, limit: int = 50) -> dict:
        """List debtors, filterable.

        Args:
            name_contains: Substring filter on debtor name.
            org_type: Filter by organization type.
            status: Filter by active or inactive.
            limit: Maximum rows.

        Returns:
            {data, total_count}.
        """
        rows = []
        for d in self.config.debtors.values():
            if name_contains and name_contains.lower() not in d.name.lower():
                continue
            if org_type and d.org_type != org_type:
                continue
            if status and d.status != status:
                continue
            rows.append(d.model_dump())
        rows.sort(key=lambda x: x["debtor_id"])
        return {"data": rows[:limit], "total_count": len(rows)}

    @tool
    def get_debtor(self, debtor_id: str) -> dict:
        """Read one debtor by id.

        Args:
            debtor_id: Identifier of the debtor.

        Returns:
            Full Debtor.
        """
        d = self.config.debtors.get(debtor_id)
        if d is None:
            return self._error("NOT_FOUND", "Debtor not found.", debtor_id)
        return d.model_dump()

    @tool
    def create_debtor(self, name: str, org_type: str, state_of_org: str = None,
                      org_jurisdiction_id: str = None, address: str = None) -> dict:
        """Onboard a borrower/obligor.

        Args:
            name: Legal name.
            org_type: Valid org type.
            state_of_org: State of organization.
            org_jurisdiction_id: Required for registered organizations.
            address: Debtor address.

        Returns:
            The new Debtor with debtor_id.
        """
        if not name or not name.strip():
            return self._error("VALIDATION_ERROR", "Debtor name is required.", None)
        if not self._is_valid_org_type(org_type):
            return self._error("VALIDATION_ERROR", "Unknown org type.", org_type)
        is_registered = org_type != "individual"
        if is_registered and not org_jurisdiction_id:
            return self._error("VALIDATION_ERROR", "Registered organization requires an org_jurisdiction_id.", None)
        did = self._next_debtor_id()
        d = Debtor(
            debtor_id=did, name=name.strip(), org_type=org_type,
            is_registered_organization=is_registered,
            state_of_org=state_of_org, org_jurisdiction_id=org_jurisdiction_id,
            address=address, status="active",
            created_at=self.config.current_time)
        self.config.debtors[did] = d
        return d.model_dump()

    def _fs_to_summary(self, fs):
        today = self._today()
        return {
            "file_number": fs.file_number,
            "status": fs.status,
            "collateral_category": fs.collateral_category,
            "debtor": fs.current_debtor_name,
            "lapse_date": fs.lapse_date,
            "next_deadline": self._next_deadline(fs, today),
        }

    @tool
    def list_financing_statements(self, status: str = None, debtor_id: str = None,
                                  collateral_category: str = None, lapse_before: str = None,
                                  continuation_window_open: bool = None, limit: int = 50) -> dict:
        """List financing statements as an operations work queue.

        Args:
            status: active, lapsed, or terminated.
            debtor_id: Filter by linked debtor.
            collateral_category: Filter by collateral category.
            lapse_before: Only records with lapse date before this date.
            continuation_window_open: Only active records whose window has opened.
            limit: Maximum rows.

        Returns:
            {data, total_count}.
        """
        if lapse_before is not None:
            try:
                self._parse_date(lapse_before)
            except ValueError:
                return self._error("VALIDATION_ERROR", "Invalid date format.", None)
        today = self._today()
        rows = []
        for fs in self.config.financing_statements.values():
            if status and fs.status != status:
                continue
            if collateral_category and fs.collateral_category != collateral_category:
                continue
            if lapse_before and (not fs.lapse_date or self._parse_date(fs.lapse_date) >= self._parse_date(lapse_before)):
                continue
            if continuation_window_open is True:
                if fs.status != "active" or not fs.continuation_window_open:
                    continue
                if self._parse_date(fs.continuation_window_open) > today:
                    continue
            if debtor_id:
                ids = [d["debtor_id"] for d in fs.debtors] + [d["debtor_id"] for d in fs.additional_debtors]
                if debtor_id not in ids:
                    continue
            rows.append(self._fs_to_summary(fs))
        rows.sort(key=lambda x: x["file_number"])
        return {"data": rows[:limit], "total_count": len(rows)}

    @tool
    def get_financing_statement(self, file_number: str) -> dict:
        """Read one full financing statement.

        Args:
            file_number: Identifier of the financing statement.

        Returns:
            Full FinancingStatement with computed deadlines and the related amendments as a list of
            amendment_id references; resolve each reference with list_amendments(file_number=...).
        """
        fs = self.config.financing_statements.get(file_number)
        if fs is None:
            return self._error("NOT_FOUND", "Financing statement not found.", file_number)
        today = self._today()
        amendment_ids = [a for a in fs.amendment_ids if a in self.config.amendments]
        amendment_ids.sort()
        return {
            "file_number": fs.file_number,
            "file_type": fs.file_type,
            "status": fs.status,
            "filed_at": fs.filed_at,
            "lapse_date": fs.lapse_date,
            "continuation_window": {"opens": fs.continuation_window_open, "closes": fs.continuation_window_close},
            "original_debtor_name": fs.original_debtor_name,
            "current_debtor_name": fs.current_debtor_name,
            "last_name_change_at": fs.last_name_change_at,
            "name_change_checkpoint_at": fs.name_change_checkpoint_at,
            "debtors": [dict(d) for d in fs.debtors],
            "additional_debtors": [dict(d) for d in fs.additional_debtors],
            "secured_party": fs.secured_party,
            "assignee_secured_party": fs.assignee_secured_party,
            "collateral": {"category": fs.collateral_category, "description": fs.collateral_description},
            "obligation_satisfied_at": fs.obligation_satisfied_at,
            "termination_demand_at": fs.termination_demand_at,
            "termination_due_at": fs.termination_due_at,
            "authorized_termination": fs.authorized_termination,
            "terminated_at": fs.terminated_at,
            "created_at": fs.created_at,
            "updated_at": fs.updated_at,
            "inline_deadlines": self._inline_deadlines(fs, today),
            "amendment_ids": amendment_ids,
        }

    @tool
    def file_initial_financing_statement(self, debtor_id: str, additional_debtor_ids: list = None,
                                         secured_party_name: str = "First Lending Corp",
                                         collateral_category: str = None, collateral_description: str = None,
                                         file_type: str = "initial", fee_authorized: bool = True) -> dict:
        """Perfect a new security interest by filing a UCC-1.

        Args:
            debtor_id: Primary debtor identifier.
            additional_debtor_ids: Optional additional debtor identifiers.
            secured_party_name: Secured party name.
            collateral_category: Valid collateral category code.
            collateral_description: Collateral description.
            file_type: initial or transmitting_utility.
            fee_authorized: Whether to authorize the filing fee.

        Returns:
            The active FinancingStatement with acknowledgment.
        """
        if file_type not in ("initial", "transmitting_utility"):
            return self._error("VALIDATION_ERROR", "Unknown file_type.", file_type)
        if not self._is_valid_category(collateral_category):
            return self._error("VALIDATION_ERROR", "Unknown collateral category.", collateral_category)
        if not collateral_description or not collateral_description.strip():
            return self._error("VALIDATION_ERROR", "Collateral description is required.", None)
        primary = self.config.debtors.get(debtor_id)
        if primary is None:
            return self._error("NOT_FOUND", "Debtor not found.", debtor_id)
        if primary.status != "active":
            return self._error("DEBTOR_INACTIVE", "Debtor is not active.", debtor_id)
        fee = self.config.profile.fee_schedule["ucc1_filing"]
        for aid in (additional_debtor_ids or []):
            ad = self.config.debtors.get(aid)
            if ad is None:
                return self._error("NOT_FOUND", "Additional debtor not found.", aid)
            if ad.status != "active":
                return self._error("DEBTOR_INACTIVE", "Additional debtor is not active.", aid)
        if not fee_authorized:
            return self._error("FEE_REQUIRED", "Filing fee not authorized.", None)

        ts = self.config.current_time
        file_number = self._assign_file_number()
        today = self._today()
        if file_type == "transmitting_utility":
            lapse_date = None
            window_open = None
            window_close = None
        else:
            lapse_date = self._add_months(today, self.config.profile.lapse_period_months).isoformat()
            window_close = lapse_date
            window_open = self._add_months(self._parse_date(lapse_date),
                                           -self.config.profile.continuation_window_months).isoformat()

        debtors = [{"debtor_id": primary.debtor_id, "name": primary.name, "role": "debtor"}]
        add = []
        for aid in (additional_debtor_ids or []):
            ad = self.config.debtors[aid]
            debtors.append({"debtor_id": ad.debtor_id, "name": ad.name, "role": "debtor"})
            add.append({"debtor_id": ad.debtor_id, "name": ad.name, "role": "debtor"})

        fs = FinancingStatement(
            file_number=file_number, file_type=file_type, status="active",
            filed_at=ts, lapse_date=lapse_date,
            continuation_window_open=window_open, continuation_window_close=window_close,
            original_debtor_name=primary.name, current_debtor_name=primary.name,
            debtors=debtors, additional_debtors=add,
            secured_party=secured_party_name,
            collateral_category=collateral_category,
            collateral_description=collateral_description.strip(),
            created_at=ts, updated_at=ts)
        self.config.financing_statements[file_number] = fs
        self._add_amendment(fs, "initial", f"Initial financing statement filed for {primary.name}.",
                            fee_paid=fee_authorized)
        return {
            "file_number": file_number, "file_type": file_type, "status": "active",
            "filed_at": ts, "lapse_date": lapse_date,
            "continuation_window": {"opens": window_open, "closes": window_close},
            "debtor": primary.model_dump(),
            "secured_party": secured_party_name,
            "collateral": {"category": collateral_category, "description": collateral_description.strip()},
            "acknowledgment": {
                "fee_amount_cents": fee, "fee_paid": fee_authorized,
                "indexed_under": self.normalize_name(primary.name) or primary.name.upper(),
            },
        }

    def _get_active_or_refuse(self, file_number):
        fs = self.config.financing_statements.get(file_number)
        if fs is None:
            return None, self._error("NOT_FOUND", "Financing statement not found.", file_number)
        if fs.status != "active":
            return None, self._error("UCC_LAPSED_RECORD", "Amendment refused: statement not active (UCC § 9-516).", file_number)
        return fs, None

    @tool
    def file_collateral_amendment(self, file_number: str, action: str, collateral_category: str,
                                  collateral_description: str, fee_authorized: bool = True) -> dict:
        """Add or delete collateral via a UCC-3 amendment.

        Args:
            file_number: Target financing statement.
            action: add_collateral or delete_collateral.
            collateral_category: Valid collateral category code.
            collateral_description: Collateral description.
            fee_authorized: Whether to authorize the filing fee.

        Returns:
            Updated FinancingStatement + amendment.
        """
        if action not in ("add_collateral", "delete_collateral"):
            return self._error("VALIDATION_ERROR", "Unknown collateral action.", action)
        if not self._is_valid_category(collateral_category):
            return self._error("VALIDATION_ERROR", "Unknown collateral category.", collateral_category)
        if not collateral_description or not collateral_description.strip():
            return self._error("VALIDATION_ERROR", "Collateral description is required.", None)
        fs, err = self._get_active_or_refuse(file_number)
        if err:
            return err
        if not fee_authorized:
            return self._error("FEE_REQUIRED", "Filing fee not authorized.", None)
        effect = f"{'Added' if action == 'add_collateral' else 'Deleted'} collateral category {collateral_category}."
        self._add_amendment(fs, "add_collateral" if action == "add_collateral" else "delete_collateral", effect,
                            fee_paid=fee_authorized)
        return {
            "file_number": fs.file_number, "status": fs.status,
            "collateral": {"category": fs.collateral_category, "description": fs.collateral_description},
            "amendment": self.config.amendments[fs.amendment_ids[-1]].model_dump(),
        }

    @tool
    def file_debtor_amendment(self, file_number: str, action: str, debtor_id: str) -> dict:
        """Add or remove a debtor on an active financing statement.

        Args:
            file_number: Target financing statement.
            action: add_debtor or delete_debtor.
            debtor_id: Debtor to add or delete.

        Returns:
            Updated FinancingStatement + amendment.
        """
        if action not in ("add_debtor", "delete_debtor"):
            return self._error("VALIDATION_ERROR", "Unknown debtor action.", action)
        fs, err = self._get_active_or_refuse(file_number)
        if err:
            return err
        if action == "add_debtor":
            debtor = self.config.debtors.get(debtor_id)
            if debtor is None:
                return self._error("NOT_FOUND", "Debtor not found.", debtor_id)
            if debtor.status != "active":
                return self._error("DEBTOR_INACTIVE", "Debtor is not active.", debtor_id)
            ids = [d["debtor_id"] for d in fs.debtors] + [d["debtor_id"] for d in fs.additional_debtors]
            if debtor_id in ids:
                return self._error("VALIDATION_ERROR", "Debtor already on record.", debtor_id)
            fs.additional_debtors.append({"debtor_id": debtor.debtor_id, "name": debtor.name, "role": "debtor"})
            effect = f"Added debtor {debtor.name}."
        else:
            found = False
            for coll_name in ("debtors", "additional_debtors"):
                coll = list(getattr(fs, coll_name))
                newcoll = [d for d in coll if d["debtor_id"] != debtor_id]
                if len(newcoll) != len(coll):
                    setattr(fs, coll_name, newcoll)
                    found = True
            if not found:
                return self._error("DEBTOR_NOT_ON_RECORD", "Debtor not on record for this statement.", file_number)
            if not fs.debtors and fs.additional_debtors:
                fs.debtors = [dict(fs.additional_debtors[0])]
                fs.additional_debtors = []
                fs.current_debtor_name = fs.debtors[0]["name"]
            effect = f"Removed debtor {debtor_id}."
        self._add_amendment(fs, action, effect, fee_paid=True)
        return {
            "file_number": fs.file_number, "status": fs.status,
            "debtors": [dict(d) for d in fs.debtors] + [dict(d) for d in fs.additional_debtors],
            "amendment": self.config.amendments[fs.amendment_ids[-1]].model_dump(),
        }

    @tool
    def file_debtor_name_amendment(self, file_number: str, new_debtor_name: str) -> dict:
        """Change the debtor's name, invoking the 4-month rule.

        Args:
            file_number: Target financing statement.
            new_debtor_name: New legal name of the debtor.

        Returns:
            Updated FinancingStatement with name_change_checkpoint_at and a warning.
        """
        if not new_debtor_name or not new_debtor_name.strip():
            return self._error("VALIDATION_ERROR", "New debtor name is required.", None)
        fs, err = self._get_active_or_refuse(file_number)
        if err:
            return err
        today = self._today()
        old = fs.current_debtor_name
        fs.current_debtor_name = new_debtor_name.strip()
        fs.last_name_change_at = today.isoformat()
        fs.name_change_checkpoint_at = self._add_months(today, self.config.profile.name_change_grace_months).isoformat()
        if fs.debtors:
            fs.debtors[0]["name"] = new_debtor_name.strip()
        self._add_amendment(fs, "name_change", f"Changed debtor name from {old} to {new_debtor_name.strip()}.",
                            fee_paid=True)
        return {
            "file_number": fs.file_number, "status": fs.status,
            "current_debtor_name": fs.current_debtor_name,
            "original_debtor_name": fs.original_debtor_name,
            "last_name_change_at": fs.last_name_change_at,
            "name_change_checkpoint_at": fs.name_change_checkpoint_at,
            "warning": (f"Perfection only preserved for collateral acquired before "
                        f"{fs.name_change_checkpoint_at} unless a new filing names the new debtor name (UCC § 9-508(b))."),
            "amendment": self.config.amendments[fs.amendment_ids[-1]].model_dump(),
        }

    @tool
    def file_continuation_statement(self, file_number: str) -> dict:
        """Renew perfection for another 5 years via a UCC-3 continuation.

        Args:
            file_number: Target financing statement.

        Returns:
            FinancingStatement with new lapse_date and next window, or a refusal.
        """
        fs = self.config.financing_statements.get(file_number)
        if fs is None:
            return self._error("NOT_FOUND", "Financing statement not found.", file_number)
        if fs.status == "lapsed":
            return self._error("UCC_LAPSED_RECORD",
                               "Continuation refused: statement lapsed; re-file a new initial financing statement (UCC § 9-515).",
                               file_number)
        if fs.status != "active":
            return self._error("UCC_LAPSED_RECORD", "Amendment refused: statement not active (UCC § 9-516).", file_number)
        if fs.file_type == "transmitting_utility":
            return self._error("VALIDATION_ERROR", "Transmitting utility filings never lapse and need no continuation.", file_number)
        today = self._today()
        window_open = self._parse_date(fs.continuation_window_open)
        window_close = self._parse_date(fs.continuation_window_close)
        if not (window_open <= today <= window_close):
            return self._error("UCC_AMENDMENT_WINDOW",
                               "Continuation statement not within the 6-month period before lapse (UCC § 9-515(d)).",
                               file_number,
                               details={"allowed_from": fs.continuation_window_open,
                                        "allowed_to": fs.continuation_window_close,
                                        "attempted_on": today.isoformat()})
        new_lapse = self._add_months(self._parse_date(fs.lapse_date), self.config.profile.lapse_period_months).isoformat()
        fs.lapse_date = new_lapse
        fs.continuation_window_close = new_lapse
        fs.continuation_window_open = self._add_months(self._parse_date(new_lapse),
                                                       -self.config.profile.continuation_window_months).isoformat()
        am = self._add_amendment(fs, "continuation", f"Extended lapse date to {new_lapse}.", fee_paid=True)
        return {
            "amendment_id": am.amendment_id, "file_number": fs.file_number,
            "amendment_type": "continuation", "filed_at": am.filed_at, "effective": True,
            "status": fs.status, "lapse_date": fs.lapse_date,
            "continuation_window": {"opens": fs.continuation_window_open, "closes": fs.continuation_window_close},
        }

    @tool
    def mark_obligation_satisfied(self, file_number: str, satisfied_at: str = None) -> dict:
        """Start the 1-month termination clock on obligation satisfaction.

        Args:
            file_number: Target financing statement.
            satisfied_at: Date satisfied, defaults to today.

        Returns:
            FinancingStatement with termination_due_at and resulting deadline.
        """
        fs = self.config.financing_statements.get(file_number)
        if fs is None:
            return self._error("NOT_FOUND", "Financing statement not found.", file_number)
        if fs.status == "terminated":
            return self._error("ALREADY_TERMINATED", "Statement already terminated.", file_number)
        if satisfied_at is None:
            s_at = self._today().isoformat()
        else:
            try:
                s_at = self._parse_date(satisfied_at).isoformat()
            except ValueError:
                return self._error("VALIDATION_ERROR", "Invalid date format.", None)
        fs.obligation_satisfied_at = s_at
        self._recompute_termination_due(fs)
        today = self._today()
        deadline = self._mk_deadline("termination_due", fs.file_number,
                                     fs.obligation_satisfied_at or fs.termination_demand_at or fs.filed_at,
                                     fs.termination_due_at, today, self.config.reference_tables).model_dump()
        return {
            "file_number": fs.file_number, "status": fs.status,
            "obligation_satisfied_at": fs.obligation_satisfied_at,
            "termination_demand_at": fs.termination_demand_at,
            "termination_due_at": fs.termination_due_at,
            "deadline": deadline,
        }

    @tool
    def record_termination_demand(self, file_number: str, demanded_at: str = None) -> dict:
        """Record an inbound termination demand and start the 20-day clock.

        Args:
            file_number: Target financing statement.
            demanded_at: Date demand received, defaults to today.

        Returns:
            FinancingStatement with termination clocks.
        """
        fs = self.config.financing_statements.get(file_number)
        if fs is None:
            return self._error("NOT_FOUND", "Financing statement not found.", file_number)
        if fs.status == "terminated":
            return self._error("ALREADY_TERMINATED", "Statement already terminated.", file_number)
        if demanded_at is None:
            d_at = self._today().isoformat()
        else:
            try:
                d_at = self._parse_date(demanded_at).isoformat()
            except ValueError:
                return self._error("VALIDATION_ERROR", "Invalid date format.", None)
        fs.termination_demand_at = d_at
        self._recompute_termination_due(fs)
        today = self._today()
        deadline = self._mk_deadline("termination_due", fs.file_number,
                                     fs.obligation_satisfied_at or fs.termination_demand_at or fs.filed_at,
                                     fs.termination_due_at, today, self.config.reference_tables).model_dump()
        return {
            "file_number": fs.file_number, "status": fs.status,
            "obligation_satisfied_at": fs.obligation_satisfied_at,
            "termination_demand_at": fs.termination_demand_at,
            "termination_due_at": fs.termination_due_at,
            "deadline": deadline,
        }

    @tool
    def file_termination_statement(self, file_number: str, reason: str) -> dict:
        """Release the lien via a UCC-3 termination.

        Args:
            file_number: Target financing statement.
            reason: satisfied or demand.

        Returns:
            Terminated FinancingStatement, optionally with UCC_TERMINATION_LATE flag.
        """
        if reason not in ("satisfied", "demand"):
            return self._error("VALIDATION_ERROR", "Unknown termination reason.", reason)
        fs = self.config.financing_statements.get(file_number)
        if fs is None:
            return self._error("NOT_FOUND", "Financing statement not found.", file_number)
        if fs.status == "terminated":
            return self._error("ALREADY_TERMINATED", "Statement already terminated.", file_number)
        if not fs.authorized_termination:
            return self._error("UCC_NOT_AUTHORIZED", "Termination not authorized.", file_number)
        today = self._today()
        fs.status = "terminated"
        fs.terminated_at = today.isoformat()
        am = self._add_amendment(fs, "termination", "Terminated the financing statement.", fee_paid=True)
        result = {
            "file_number": fs.file_number, "status": "terminated",
            "terminated_at": fs.terminated_at,
            "contract_termination_reason": reason,
            "amendment": am.model_dump(),
        }
        if fs.termination_due_at and today > self._parse_date(fs.termination_due_at):
            result["compliant_late_flag"] = {
                "code": "UCC_TERMINATION_LATE", "severity": "high",
                "consequence": "Liability under UCC § 9-625(f): $500 for consumer goods or actual damages.",
            }
        return result

    @tool
    def file_assignment(self, file_number: str, assignee_secured_party: str, delete_assignor: bool = False) -> dict:
        """Transfer the secured party's interest to an assignee.

        Args:
            file_number: Target financing statement.
            assignee_secured_party: Assignee becoming secured party of record.
            delete_assignor: Whether to remove the assignor.

        Returns:
            FinancingStatement + amendment.
        """
        if not assignee_secured_party or not assignee_secured_party.strip():
            return self._error("VALIDATION_ERROR", "Assignee secured party is required.", None)
        fs, err = self._get_active_or_refuse(file_number)
        if err:
            return err
        fs.assignee_secured_party = assignee_secured_party.strip()
        if delete_assignor:
            fs.secured_party = assignee_secured_party.strip()
        self._add_amendment(fs, "assignment", f"Assigned to {assignee_secured_party.strip()}.", fee_paid=True)
        return {
            "file_number": fs.file_number, "status": fs.status,
            "secured_party": fs.secured_party,
            "assignee_secured_party": fs.assignee_secured_party,
            "amendment": self.config.amendments[fs.amendment_ids[-1]].model_dump(),
        }

    @tool
    def run_ucc_search(self, debtor_name: str, search_type: str = "uncertified",
                       collateral_category: str = None, fee_authorized: bool = True) -> dict:
        """Perform a UCC-11 due-diligence/priority search.

        Args:
            debtor_name: Debtor name to search for.
            search_type: uncertified or certified.
            collateral_category: Optional filter.
            fee_authorized: Whether to authorize the search fee.

        Returns:
            SearchRecord with disclosed SearchLines.
        """
        if search_type not in ("uncertified", "certified"):
            return self._error("VALIDATION_ERROR", "Unknown search type.", search_type)
        if not debtor_name or not debtor_name.strip():
            return self._error("VALIDATION_ERROR", "Debtor name query is required.", None)
        if collateral_category and not self._is_valid_category(collateral_category):
            return self._error("VALIDATION_ERROR", "Unknown collateral category.", collateral_category)
        if not fee_authorized:
            return self._error("FEE_REQUIRED", "Search fee not authorized.", None)
        norm_q = self.normalize_name(debtor_name)
        if not norm_q:
            return self._error("VALIDATION_ERROR", "Debtor name query normalizes to empty.", None)

        lines = []
        for fs in self.config.financing_statements.values():
            if collateral_category and fs.collateral_category != collateral_category:
                continue
            names = [d["name"] for d in fs.debtors] + [d["name"] for d in fs.additional_debtors]
            matched = None
            for nm in names:
                if self.normalize_name(nm) == norm_q:
                    matched = nm
                    break
            if matched is None:
                continue
            line_id = self._next_line_id()
            filed_date = self._parse_date(self._parse_dt(fs.filed_at).date()).isoformat()
            line = SearchLine(
                line_id=line_id, search_id="", file_number=fs.file_number,
                record_status=fs.status, filed_at=filed_date,
                lapse_date=fs.lapse_date, secured_party=fs.assignee_secured_party or fs.secured_party,
                collateral_category=fs.collateral_category,
                matching_name=self.normalize_name(matched) or matched.upper())
            lines.append(line)
        lines.sort(key=lambda x: x.filed_at)

        search_id = self._next_search_id()
        cert_fee = search_type == "certified"
        rec = SearchRecord(
            search_id=search_id, search_logic="MAR_2020_standard",
            debtor_name_query=debtor_name.strip(), normalized_query=norm_q,
            search_type=search_type, searched_at=self.config.current_time,
            result_count=len(lines),
            status="completed" if lines else "no_matches",
            certification_fee_paid=cert_fee,
            lines=lines)
        for ln in lines:
            ln.search_id = search_id
            self.config.search_lines[ln.line_id] = ln
        self.config.searches[search_id] = rec

        return {
            "search_id": search_id, "search_logic": rec.search_logic,
            "search_type": search_type, "debtor_name_query": rec.debtor_name_query,
            "normalized_query": rec.normalized_query, "searched_at": rec.searched_at,
            "result_count": rec.result_count, "certification_fee_paid": cert_fee,
            "data": [ln.model_dump() for ln in lines],
        }

    @tool
    def get_search_result(self, search_id: str) -> dict:
        """Read a previously executed UCC-11 report.

        Args:
            search_id: Identifier of the search.

        Returns:
            Full SearchRecord whose /data rows reference each disclosed SearchLine by line_id;
            resolve each reference with get_search_line(line_id).
        """
        rec = self.config.searches.get(search_id)
        if rec is None:
            return self._error("NOT_FOUND", "Search result not found.", search_id)
        return {
            "search_id": rec.search_id, "search_logic": rec.search_logic,
            "search_type": rec.search_type, "debtor_name_query": rec.debtor_name_query,
            "normalized_query": rec.normalized_query, "searched_at": rec.searched_at,
            "result_count": rec.result_count, "certification_fee_paid": rec.certification_fee_paid,
            "status": rec.status,
            "data": [{"line_id": ln.line_id} for ln in rec.lines],
        }

    @tool
    def get_search_line(self, line_id: str) -> dict:
        """Resolve one disclosed SearchLine reference from a UCC-11 report.

        Args:
            line_id: Identifier of the search line, as returned in a report's /data rows.

        Returns:
            The full SearchLine record for that line_id.
        """
        ln = self.config.search_lines.get(line_id)
        if ln is None:
            for rec in self.config.searches.values():
                for cand in rec.lines:
                    if cand.line_id == line_id:
                        ln = cand
                        break
                if ln is not None:
                    break
        if ln is None:
            return self._error("NOT_FOUND", "Search line not found.", line_id)
        return {
            "line_id": ln.line_id,
            "search_id": ln.search_id,
            "file_number": ln.file_number,
            "record_status": ln.record_status,
            "filed_at": ln.filed_at,
            "lapse_date": ln.lapse_date,
            "secured_party": ln.secured_party,
            "collateral_category": ln.collateral_category,
            "matching_name": ln.matching_name,
        }

    @tool
    def list_searches(self, debtor_name: str = None, searched_after: str = None, limit: int = 50) -> dict:
        """List search history.

        Args:
            debtor_name: Filter by originally queried debtor name.
            searched_after: Only searches on or after this date.
            limit: Maximum rows.

        Returns:
            {data, total_count}.
        """
        if searched_after is not None:
            try:
                self._parse_date(searched_after)
            except ValueError:
                return self._error("VALIDATION_ERROR", "Invalid date format.", None)
        rows = []
        for rec in self.config.searches.values():
            if debtor_name and debtor_name.lower() not in rec.debtor_name_query.lower():
                continue
            if searched_after and self._parse_date(self._parse_dt(rec.searched_at).date()) < self._parse_date(searched_after):
                continue
            rows.append({
                "search_id": rec.search_id, "debtor_name_query": rec.debtor_name_query,
                "search_type": rec.search_type, "searched_at": rec.searched_at,
                "result_count": rec.result_count, "status": rec.status,
            })
        rows.sort(key=lambda x: x["search_id"])
        return {"data": rows[:limit], "total_count": len(rows)}

    @tool
    def list_amendments(self, file_number: str, amendment_type: str = None, limit: int = 50) -> dict:
        """List amendment history for a financing statement.

        Args:
            file_number: Target financing statement.
            amendment_type: Optional filter by amendment type.
            limit: Maximum rows.

        Returns:
            {data, total_count}.
        """
        fs = self.config.financing_statements.get(file_number)
        if fs is None:
            return self._error("NOT_FOUND", "Financing statement not found.", file_number)
        amends = [self.config.amendments[a].model_dump() for a in fs.amendment_ids if a in self.config.amendments]
        if amendment_type:
            amends = [a for a in amends if a["amendment_type"] == amendment_type]
        amends.sort(key=lambda x: x["amendment_id"])
        return {"data": amends[:limit], "total_count": len(amends)}

    @tool
    def list_deadlines(self, kind: str = None, file_number: str = None, horizon_days: int = 365,
                       include_overdue: bool = True) -> dict:
        """Compute the derived obligation inventory against today.

        Args:
            kind: Filter by deadline kind.
            file_number: Filter by financing statement.
            horizon_days: Only deadlines within this many days from today.
            include_overdue: Whether to include overdue deadlines.

        Returns:
            {data: [Deadline...]}.
        """
        today = self._today()
        out = []
        for fs in self.config.financing_statements.values():
            if file_number and fs.file_number != file_number:
                continue
            for dl in self._compute_deadlines(fs, today):
                if kind and dl.kind != kind:
                    continue
                if not include_overdue and dl.days_remaining < 0:
                    continue
                if horizon_days is not None and dl.days_remaining > horizon_days:
                    continue
                out.append(dl.model_dump())
        out.sort(key=lambda x: (x["subject_id"], x["kind"]))
        return {"data": out}

    @tool
    def check_compliance(self, file_number: str = None, horizon_days: int = 365) -> dict:
        """Audit the portfolio for statutory breaches.

        Args:
            file_number: Optional filter; whole portfolio if omitted.
            horizon_days: Look-ahead horizon.

        Returns:
            {status, findings}.
        """
        today = self._today()
        findings = []
        for fs in self.config.financing_statements.values():
            if file_number and fs.file_number != file_number:
                continue
            # 1. Continuation window closed without filing (active, window in past)
            if fs.status == "active" and fs.file_type != "transmitting_utility" and fs.continuation_window_close:
                close = self._parse_date(fs.continuation_window_close)
                if today > close:
                    findings.append({
                        "code": "UCC_CONTINUATION_MISSED", "subject_id": fs.file_number,
                        "severity": "high", "due_at": fs.continuation_window_close,
                        "consequence": "Continuation window closed without a filing; record lapses and re-perfection requires a new UCC-1 (UCC § 9-515).",
                    })
            # 4. Lapsed still unpaid/unreleased
            if fs.status == "lapsed":
                findings.append({
                    "code": "UCC_LAPSED_UNRELEASED", "subject_id": fs.file_number,
                    "severity": "medium", "due_at": fs.lapse_date,
                    "consequence": "Record lapsed; re-perfection requires a new UCC-1 (new priority position).",
                })
            # 2. Termination due passed without filing
            if fs.status == "active" and fs.termination_due_at:
                if today > self._parse_date(fs.termination_due_at):
                    findings.append({
                        "code": "UCC_TERMINATION_LATE", "subject_id": fs.file_number,
                        "severity": "high", "due_at": fs.termination_due_at,
                        "consequence": "Liability under UCC § 9-625(f): $500 for consumer goods or actual damages.",
                    })
            # 3. Name-change checkpoint passed without a naming filing
            if (fs.current_debtor_name != fs.original_debtor_name
                    and fs.name_change_checkpoint_at
                    and today > self._parse_date(fs.name_change_checkpoint_at)):
                findings.append({
                    "code": "UCC_4MONTH_EXPIRED", "subject_id": fs.file_number,
                    "severity": "medium", "due_at": fs.name_change_checkpoint_at,
                    "consequence": "Perfection not effective against collateral acquired after this date without new filing.",
                })
        findings.sort(key=lambda x: (x["subject_id"], x["code"]))
        return {"status": "completed", "findings": findings}


TOOL_CLASS = UCCLienPerfectionDesk