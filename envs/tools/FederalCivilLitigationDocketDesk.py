from datetime import date, timedelta
from typing import Dict, List, Optional, Literal, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class CourtProfile(BaseModel):
    """The desk's own identity, rule parameters and simulated clock.

    Every deadline and status derivation reads the `today` date and
    `federal_holidays` from here. Never mutated by workflows.
    """
    court_id: str = Field("CAED", description="District identifier, e.g. CAED.")
    court_name: str = Field("U.S. District Court for the Eastern District of California",
                            description="Full district court name.")
    division: str = Field("Sacramento", description="Filing division.")
    clerk_name: str = Field("B. Tran", description="Clerk of court.")
    federal_holidays: List[str] = Field(default=[
        "2027-01-01", "2027-01-18", "2027-02-15", "2027-05-31", "2027-07-05",
        "2027-09-06", "2027-10-11", "2027-11-11", "2027-11-25", "2027-12-24"
    ], description="FRCP 6(a) legal holidays used to exclude non-days.")
    answer_days: int = Field(21, ge=0, description="FRCP 12(a)(1)(A)(i) response days.")
    summons_days: int = Field(90, ge=0, description="FRCP 4(m) service window.")
    service_response_days: int = Field(14, ge=0, description="FRCP 6(c)(2) motion response days.")
    summary_judgment_response_days: int = Field(21, ge=0, description="FRCP 6(c)(1)(B) summary-judgment response days.")
    motion_tolling_days: int = Field(28, ge=0, description="FRCP 59(e)/FRAP 4(a)(4) tolling window.")
    appeal_days: int = Field(30, ge=0, description="FRAP 4(a)(1) appeal days.")
    electronic_service_extra_days: int = Field(3, ge=0, description="FRCP 6(d) extra days.")
    filing_fee: float = Field(402.00, ge=0, description="District-court civil filing fee.")
    local_rules_version: str = Field("L.R. 1-1 (2027)", description="Local rules version for docket header.")


class Party(BaseModel):
    """A case party and its representation; carries the answer clock and default flag."""
    party_id: str = Field(..., description="pt-... identifier.")
    case_number: str = Field(..., description="Owning case.")
    name: str = Field(..., description="Party name.")
    role: str = Field(..., description="One of party_role.")
    party_type: str = Field(..., description="individual|corporation|government|other.")
    pro_se: bool = Field(False, description="Self-represented.")
    attorney_ids: List[str] = Field(default=[], description="Counsel of record.")
    answer_due: Optional[str] = Field(None, description="FRCP 12(a)(1)(A) response clock, set on service.")
    answered: bool = Field(False, description="Whether a responsive pleading was filed.")
    default_entered: bool = Field(False, description="FRCP 55(a) default flag.")


class Counsel(BaseModel):
    """An attorney of record (ECF filer record)."""
    attorney_id: str = Field(..., description="at-... identifier.")
    name: str = Field("", description="Attorney name.")
    firm: str = Field("", description="Firm name.")
    bar_state: str = Field("", description="Bar state for ECF filer block.")
    bar_number: str = Field("", description="Bar number.")
    contact_email: str = Field("", description="ECF service address.")
    appears_for: List[str] = Field(default=[], description="Client party ids.")


class ReturnOfService(BaseModel):
    """Proof of service under FRCP 4(l); its served_at date starts the answer clock."""
    return_id: str = Field(..., description="rs-... identifier.")
    summons_id: str = Field(..., description="Owning summons.")
    method: str = Field(..., description="One of the FRCP 4 service methods.")
    served_at: str = Field(..., description="The served date; starts the answer clock.")
    server: str = Field(..., description="Marshal/process server/filer.")
    recipient: str = Field(..., description="Person served.")
    within_4m: bool = Field(..., description="Computed: served_at <= summons.expires_at.")


class Summons(BaseModel):
    """The issued summons and its service record."""
    summons_id: str = Field(..., description="sm-... identifier.")
    case_number: str = Field(..., description="Owning case.")
    defendant_party_id: str = Field(..., description="The defendant to be served.")
    issued_at: str = Field(..., description="Issuance date.")
    expires_at: str = Field(..., description="issued_at + 90 days, FRCP 4(m).")
    status: str = Field(..., description="issued|served|return_undelivered|reissued|expired.")
    returns: List[ReturnOfService] = Field(default=[], description="ReturnOfService records.")


class DocketEntry(BaseModel):
    """One line of the docket — the CM/ECF building block."""
    entry_id: str = Field(..., description="de-... identifier.")
    case_number: str = Field(..., description="Owning case.")
    seq: int = Field(..., ge=1, description="Monotonic per-case PACER sequence number.")
    document_number: Optional[int] = Field(None, ge=1, description="CM/ECF document number when a PDF is attached.")
    date_filed: str = Field(..., description="Filing date.")
    short_description: str = Field(..., description="Short docket text.")
    docket_text: str = Field("", description="Free-text docket text.")
    document_type: str = Field(..., description="One of document_type.")
    filed_by: str = Field("court", description="Filing attorney or court.")
    attachments: int = Field(0, ge=0, description="Attached PDF count.")
    restricted: bool = Field(False, description="Sealed/restricted to case participants.")
    linked_entry: Optional[str] = Field(None, description="The entry it responds to or proposes.")


class Order(BaseModel):
    """A court ruling that sets a deadline or resolves a matter."""
    order_id: str = Field(..., description="od-... identifier.")
    case_number: str = Field(..., description="Owning case.")
    docket_entry_id: str = Field(..., description="The docket entry carrying the order.")
    ruling: str = Field(..., description="grant|deny|grant_in_part|set_deadline|set_hearing|other.")
    text: str = Field("", description="Order text.")
    sets_hearing: Optional[str] = Field(None, description="Hearing type and date.")
    referred_to_adr: bool = Field(False, description="Referral to mediation.")


class DefaultRecord(BaseModel):
    """Entry of default for a non-appearing defendant under FRCP 55(a); may be set aside under 55(c)."""
    default_id: str = Field(..., description="df-... identifier.")
    case_number: str = Field(..., description="Owning case.")
    defendant_party_id: str = Field(..., description="The defaulted defendant.")
    basis: str = Field(..., description="Reason for default.")
    affidavit_status: bool = Field(..., description="Clerk verified lack of appearance.")
    entered_at: str = Field(..., description="Entry date.")
    status: str = Field(..., description="entered|set_aside.")
    set_aside_at: Optional[str] = Field(None, description="Date of set-aside, FRCP 55(c).")
    set_aside_reason: Optional[str] = Field(None, description="Good cause reason for set-aside.")


class Judgment(BaseModel):
    """The final judgment under Rule 54/58; its entry opens the FRAP 4(a) appeal clock."""
    judgment_id: str = Field(..., description="jg-... identifier.")
    case_number: str = Field(..., description="Owning case.")
    type: str = Field(..., description="One of judgment_type.")
    in_favor_of: str = Field(..., description="Prevailing party.")
    amount: Optional[float] = Field(None, ge=0, description="Monetary relief.")
    relief: str = Field("", description="The order text.")
    entered_at: str = Field(..., description="Entry date; starts the appeal clock under FRAP 4(a).")
    within_30: bool = Field(..., description="Whether a notice of appeal must be filed by entered_at+30 (60 if US is a party).")
    us_party: bool = Field(False, description="Whether the US or its officer/agency is a party.")


class SchedulingOrder(BaseModel):
    """FRCP 16 case-management deadlines."""
    scheduling_id: str = Field(..., description="Identifier.")
    case_number: str = Field(..., description="Owning case.")
    initial_disclosures_due: Optional[str] = Field(None, description="FRCP 26(a)(1) date.")
    discovery_cutoff: Optional[str] = Field(None, description="Discovery cutoff date.")
    motion_cutoff: Optional[str] = Field(None, description="Motion cutoff date.")
    settlement_conference: Optional[str] = Field(None, description="Settlement conference date.")
    pretrial_conference: Optional[str] = Field(None, description="Pretrial conference date.")
    trial_date: Optional[str] = Field(None, description="Trial date.")


class NoticeOfAppeal(BaseModel):
    """The appeal filed with the district clerk under FRAP 3/4."""
    notice_id: str = Field(..., description="Identifier.")
    case_number: str = Field(..., description="Owning case.")
    appellant: str = Field(..., description="Appealing party.")
    filed_at: str = Field(..., description="Filing date.")
    due_at: str = Field(..., description="Computed from judgment entered_at, 30 or 60 days.")
    timely: bool = Field(..., description="Computed; tolled if a timely FRCP 59(e)/60 motion is pending.")
    cross_appeal: bool = Field(False, description="Whether a cross-appeal.")
    tolled: bool = Field(False, description="Whether the clock was tolled by a pending 59(e)/60 motion.")


class AppealRecord(BaseModel):
    """The record transmitted to the appellate court under FRAP 11."""
    record_id: str = Field(..., description="Identifier.")
    notice_id: str = Field(..., description="Owning notice of appeal.")
    transcript_status: str = Field("not_ordered", description="not_ordered|ordered|transmitted.")
    transmitted_at: Optional[str] = Field(None, description="Transmittal date.")
    items: int = Field(0, ge=0, description="Number of docket entries/PDFs transmitted.")


class CivilCase(BaseModel):
    """The docket root holding the case header, service state, status, answer clocks, judgment and appeal linkage."""
    case_number: str = Field(..., description="PACER-style case number.")
    case_name: str = Field(..., description="Party name.")
    date_filed: str = Field(..., description="Filing date.")
    nature_of_suit: str = Field(..., description="PACER 4-digit nature-of-suit code.")
    cause_action: str = Field(..., description="Jurisdictional statute.")
    jurisdiction: str = Field(..., description="Federal question or diversity.")
    assigned_judge: str = Field(..., description="District judge.")
    referred_magistrate: Optional[str] = Field(None, description="Magistrate judge when referred.")
    filing_fee_status: str = Field("paid", description="paid|waived|ifp.")
    service_status: str = Field("pending", description="pending|in_progress|served|unserved.")
    status: str = Field("pending_service", description="opened|pending_service|at_issue|discovery|motion_pending|ready_for_trial|judgment_entered|appeal_pending|closed.")
    judgment: Optional[Judgment] = Field(None, description="Final judgment when entered.")
    appellate: Optional[AppealRecord] = Field(None, description="Appeal linkage when opened.")
    referred_to_adr_set: bool = Field(False, description="Whether the case has been referred to ADR.")


class FederalCivilLitigationDocketDeskState(BaseModel):
    """Top-level model holding the complete state of the desk."""
    current_time: str = Field("2027-03-27", description="Current time as an ISO-8601 string (drive date used as today).")
    profile: CourtProfile = Field(default_factory=CourtProfile, description="The desk's rule set, clock and holidays.")
    cases: Dict[str, CivilCase] = Field(default={}, description="Civil cases keyed by case_number.")
    parties: Dict[str, Party] = Field(default={}, description="Parties keyed by party_id.")
    counsel: Dict[str, Counsel] = Field(default={}, description="Counsel keyed by attorney_id.")
    summonses: Dict[str, Summons] = Field(default={}, description="Summonses keyed by summons_id.")
    docket_entries: Dict[str, DocketEntry] = Field(default={}, description="Docket entries keyed by entry_id.")
    orders: Dict[str, Order] = Field(default={}, description="Orders keyed by order_id.")
    defaults: Dict[str, DefaultRecord] = Field(default={}, description="Defaults keyed by default_id.")
    judgments: Dict[str, Judgment] = Field(default={}, description="Judgments keyed by judgment_id.")
    scheduling_orders: Dict[str, SchedulingOrder] = Field(default={}, description="Scheduling orders keyed by scheduling_id.")
    notices: Dict[str, NoticeOfAppeal] = Field(default={}, description="Notices of appeal keyed by notice_id.")
    appeal_records: Dict[str, AppealRecord] = Field(default={}, description="Appeal records keyed by record_id.")
    # Custom deadline rows set via set_order_deadline (answer/due/basis) and motion-response deadlines.
    custom_deadlines: Dict[str, dict] = Field(default={}, description="Custom deadline rows keyed by deadline_id.")
    # Counters for deterministic ID allocation.
    counters: Dict[str, int] = Field(default={}, description="Runtime-owned numeric ID counters.")

    # Reference data
    nature_of_suit: List[str] = Field(default=[
        "110 Insurance", "140 Negotiable Instrument", "190 Contract: Other",
        "195 Contract Product Liability", "350 Motor Vehicle", "360 P.I.: Other",
        "367 Health Care/Pharmaceutical Torts", "440 Civil Rights: Other",
        "441 Civil Rights: Voting", "442 Civil Rights: Employment", "555 Prison Condition",
        "790 Labor: Other", "791 ERISA", "830 Patent", "840 Trademark",
        "850 Securities/Commodities/Exchange", "890 Statutory Actions: Other",
        "893 Environmental Matters", "896 Arbitration",
        "899 Administrative Procedure Act/Review of Agency Decision"
    ], description="PACER nature-of-suit codes.")
    cause_action_options: List[str] = Field(default=[
        "28:1331", "28:1332", "42:1983", "42:2000e", "42:12101", "29:621",
        "29:1001", "15:1125", "35:271"
    ], description="Jurisdictional statutes.")
    service_methods: List[str] = Field(default=[
        "personal", "abode", "agent", "corporation_officer", "mail_acknowledgment",
        "mail_state_follow", "certified_mail", "foreign_means"
    ], description="FRCP 4 service methods.")
    party_roles: List[str] = Field(default=[
        "plaintiff", "defendant", "third_party_plaintiff", "third_party_defendant",
        "intervenor", "garnishee"
    ], description="Party roles.")
    document_types: List[str] = Field(default=[
        "complaint", "summons", "return_of_service", "answer", "motion", "brief",
        "order", "judgment", "notice", "other"
    ], description="Document types.")
    judgment_types: List[str] = Field(default=[
        "default_judgment", "consent", "stipulated_dismissal",
        "voluntary_dismissal_no_prejudice", "judgment_on_pleadings",
        "summary_judgment", "verdict", "dismissal_with_prejudice"
    ], description="Judgment types.")
    deadline_kinds: List[str] = Field(default=[
        "answer_due", "summons_expire", "motion_response_due", "amended_pleading",
        "initial_disclosures", "discovery_cutoff", "post_trial_motion",
        "notice_of_appeal_due", "appeal_record_transmittal"
    ], description="Deadline kinds.")


DATABASE_SCHEMA = [
    CourtProfile, Party, Counsel, ReturnOfService, Summons, DocketEntry, Order,
    DefaultRecord, Judgment, SchedulingOrder, NoticeOfAppeal, AppealRecord,
    CivilCase, FederalCivilLitigationDocketDeskState
]


AUTHORING_POLICY = {
    "seed": [
        "/profile",
        "/cases",
        "/parties",
        "/counsel",
        "/summonses",
        "/docket_entries",
        "/orders",
        "/defaults",
        "/judgments",
        "/scheduling_orders",
        "/notices",
        "/appeal_records",
    ],
    "advance": [],
    "protected": [],
    "collections": {
        "/cases": {"key": "case_number"},
        "/parties": {"key": "party_id", "counter": "/counters/party"},
        "/counsel": {"key": "attorney_id", "counter": "/counters/attorney"},
        "/summonses": {"key": "summons_id", "counter": "/counters/summons"},
        "/docket_entries": {"key": "entry_id", "counter": "/counters/entry"},
        "/orders": {"key": "order_id", "counter": "/counters/order"},
        "/defaults": {"key": "default_id", "counter": "/counters/default"},
        "/judgments": {"key": "judgment_id", "counter": "/counters/judgment"},
        "/scheduling_orders": {"key": "scheduling_id", "counter": "/counters/scheduling"},
        "/notices": {"key": "notice_id", "counter": "/counters/notice"},
        "/appeal_records": {"key": "record_id", "counter": "/counters/record"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants across an authoring change (seed only).

    Seed authors may write any of the declared collections and the profile.
    The host WorldAuthor owns path permissions and counter maintenance; this
    hook only enforces domain invariants.
    """
    # No domain restrictions beyond path-level policy for seeding.
    return


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class FederalCivilLitigationDocketDesk:
    """A US federal district court clerk's civil-case docketing and filings desk."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = FederalCivilLitigationDocketDeskState(**config)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _today(self) -> str:
        return self.config.current_time

    def _parse(self, d: str) -> date:
        """Parse an ISO-8601 date OR datetime string and return the date component.

        Accepts date-only strings (e.g. '2026-08-04') exactly as before, and also
        full ISO-8601 datetime strings as used by `current_time`
        (e.g. '2026-08-04T13:00:00+00:00', or a trailing 'Z' designator), returning
        that instant's date component. Genuinely non-ISO strings still raise
        ValueError so callers report INVALID_DATE.
        """
        from datetime import datetime as _datetime

        if isinstance(d, _datetime):
            return d.date()
        if isinstance(d, date):
            return d
        text = str(d).strip()
        try:
            return date.fromisoformat(text)
        except ValueError:
            pass
        normalized = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
        return _datetime.fromisoformat(normalized).date()

    def _fmt(self, d: date) -> str:
        return d.isoformat()

    def _holidays(self) -> set:
        prof = self.config.profile
        try:
            return {self._parse(h) for h in prof.federal_holidays}
        except Exception:
            return set()

    def _end_period(self, start: date, days: int, extra_days: int = 0) -> date:
        """Compute start + days (and + extra_days) under FRCP 6(a).

        For durations of 11+ days, intermediate Saturdays, Sundays and legal
        holidays are counted; when a period ends on a non-day, the period runs
        to the next non-holiday business day. For shorter periods they are
        excluded. extra_days (FRCP 6(d), +3 for mail/electronic) are added to
        the total before carry-over.
        """
        prof = self.config.profile
        holidays = self._holidays()
        total = days + extra_days
        if total >= 11:
            # Count all days, then carry forward if we land on a non-day.
            end = start
            remaining = total
            while remaining > 0:
                end += timedelta(days=1)
                remaining -= 1
            # Carry: result must not be a Saturday/Sunday/holiday.
            while end.weekday() >= 5 or end in holidays:
                end += timedelta(days=1)
            return end
        else:
            # Exclude intermediate Saturdays, Sundays and holidays for short periods.
            end = start
            added = 0
            while added < total:
                end += timedelta(days=1)
                if end.weekday() >= 5 or end in holidays:
                    continue
                added += 1
            return end

    def _next_id(self, prefix: str, counter_key: str) -> str:
        """Deterministically allocate the next ID, skipping values already in use."""
        n = self.config.counters.get(counter_key, 0) + 1
        while True:
            cand = f"{prefix}{n}"
            taken = False
            for coll in [self.config.parties, self.config.counsel, self.config.summonses,
                         self.config.docket_entries, self.config.orders, self.config.defaults,
                         self.config.judgments, self.config.scheduling_orders,
                         self.config.notices, self.config.appeal_records]:
                if cand in coll:
                    taken = True
                    break
            if not taken:
                self.config.counters[counter_key] = n
                return cand
            n += 1

    def _next_case_number(self, date_filed: str) -> str:
        """Allocate the next PACER-style case number: DIVISION:YEAR-cv-SEQUENCE."""
        filed = self._parse(date_filed)
        year = filed.year
        seq = 1
        while True:
            num = f"1:{year}-cv-{seq:05d}"
            if num not in self.config.cases:
                return num
            seq += 1

    def _next_seq(self, case_number: str) -> int:
        case = self.config.cases[case_number]
        seqs = [e.seq for e in self.config.docket_entries.values()
                if e.case_number == case_number]
        return (max(seqs) + 1) if seqs else 1

    def _post_entry(self, case_number, document_type, short_description,
                    docket_text="", filed_by="court", attachments=0, restricted=False,
                    linked_entry=None, date_filed=None) -> DocketEntry:
        entry_id = self._next_id("de-", "entry")
        seq = self._next_seq(case_number)
        doc_number = seq
        entry = DocketEntry(
            entry_id=entry_id, case_number=case_number, seq=seq,
            document_number=doc_number, date_filed=date_filed or self._today(),
            short_description=short_description, docket_text=docket_text,
            document_type=document_type, filed_by=filed_by, attachments=attachments,
            restricted=restricted, linked_entry=linked_entry
        )
        self.config.docket_entries[entry_id] = entry
        return entry

    def _post_order(self, case_number, ruling, text="", sets_hearing=None,
                    referred_to_adr=False, short_description=None, date_filed=None,
                    document_type="order") -> Order:
        order_id = self._next_id("od-", "order")
        entry = self._post_entry(
            case_number, document_type, short_description or f"ORDER ({ruling})",
            docket_text=text, date_filed=date_filed
        )
        order = Order(order_id=order_id, case_number=case_number,
                      docket_entry_id=entry.entry_id, ruling=ruling, text=text,
                      sets_hearing=sets_hearing, referred_to_adr=referred_to_adr)
        self.config.orders[order_id] = order
        return order

    def _party(self, party_id: str) -> Optional[Party]:
        for p in self.config.parties.values():
            if p.party_id == party_id:
                return p
        return None

    def _defendants(self, case_number: str) -> List[Party]:
        case = self.config.cases.get(case_number)
        if not case:
            return []
        return sorted(
            [p for p in self.config.parties.values()
             if p.case_number == case_number and p.role == "defendant"],
            key=lambda p: p.party_id
        )

    def _us_party(self, case_number: str) -> bool:
        for p in self.config.parties.values():
            if p.case_number == case_number and (
                    "U.S." in p.name or "USA" in p.name.upper() or
                    "United States" in p.name or "government" in p.party_type):
                return True
        return False

    def _is_electronic(self, method: str = None, electronically_served: bool = None) -> bool:
        if method is not None:
            return method in ("mail_acknowledgment", "mail_state_follow", "certified_mail")
        return bool(electronically_served)

    def _served_summons_for(self, case_number: str, party_id: str) -> Optional[Summons]:
        for s in self.config.summonses.values():
            if (s.case_number == case_number and s.defendant_party_id == party_id
                    and s.status == "served"):
                return s
        return None

    def _answer_served_info(self, case_number: str, party_id: str):
        """Return (served_at, method) for a served defendant, else (None, None)."""
        s = self._served_summons_for(case_number, party_id)
        if not s:
            return None, None
        served = sorted(s.returns, key=lambda r: r.served_at)
        if not served:
            return None, None
        r = served[-1]
        return r.served_at, r.method

    def _pending_tolling_motion(self, case_number: str) -> bool:
        """Is there a pending FRCP 59(e)/60 (or 59(b)) tolling motion? """
        for d in self.config.docket_entries.values():
            if d.case_number != case_number:
                continue
            if d.document_type == "motion":
                short = (d.short_description + " " + d.docket_text).upper()
                if ("59" in short or "60" in short or "REHEARING" in short or
                        "ALTER" in short or "AMEND THE JUDGMENT" in short or
                        "NEW TRIAL" in short):
                    return True
        return False

    def _pending_dispositive_motion(self, case_number: str) -> bool:
        """Is there a pending dispositive (rule-determinative) motion awaiting response?"""
        for drow in self.config.custom_deadlines.values():
            if drow.get("case_number") != case_number:
                continue
            if drow.get("kind") != "motion_response_due":
                continue
            try:
                due = self._parse(drow["due_at"])
            except Exception:
                continue
            if self._deadline_status(due) in ("open", "due_today"):
                return True
        return False

    def _scheduling_order_for(self, case_number: str):
        for so in self.config.scheduling_orders.values():
            if so.case_number == case_number:
                return so
        return None

    # ------------------------------------------------------------------
    # Deadline derivation
    # ------------------------------------------------------------------

    def _derived_deadlines(self, case_number: str) -> List[dict]:
        """Compute the full derived deadline inventory for a case (fresh, never stored)."""
        today = self._parse(self._today())
        case = self.config.cases.get(case_number)
        if not case:
            return []
        result = []

        # answer_due per served defendant
        for party in self._defendants(case_number):
            served_at, method = self._answer_served_info(case_number, party.party_id)
            if served_at:
                extra = self.config.profile.electronic_service_extra_days if self._is_electronic(method) else 0
                due = self._end_period(self._parse(served_at),
                                       self.config.profile.answer_days, extra)
                status = "met" if (party.answered or party.default_entered) else self._deadline_status(due)
                row = {
                    "deadline_id": f"dl-answer-{party.party_id}",
                    "kind": "answer_due", "case_number": case_number,
                    "subject_type": "party", "subject_id": party.party_id,
                    "due_at": self._fmt(due), "basis": "FRCP 12(a)(1)(A)(i)",
                    "status": status,
                }
                if status == "overdue":
                    row["days_late"] = self._days_late(due)
                if status in ("open", "due_today"):
                    row["days_remaining"] = self._days_remaining(due)
                result.append(row)

        # summons_expire per unexpired summons
        for s in self.config.summonses.values():
            if s.case_number != case_number:
                continue
            if s.status in ("expired", "reissued"):
                continue
            expires = self._parse(s.expires_at)
            if s.status == "served":
                served_at, _ = self._answer_served_info(case_number, s.defendant_party_id)
                if self._parse(served_at) <= expires:
                    row = {
                        "deadline_id": f"dl-summons-{s.summons_id}",
                        "kind": "summons_expire", "case_number": case_number,
                        "subject_type": "summons", "subject_id": s.summons_id,
                        "due_at": s.expires_at, "basis": "FRCP 4(m)", "status": "met",
                    }
                    row["days_remaining"] = self._days_remaining(expires) if not self._is_overdue(expires) else 0
                else:
                    row = {
                        "deadline_id": f"dl-summons-{s.summons_id}",
                        "kind": "summons_expire", "case_number": case_number,
                        "subject_type": "summons", "subject_id": s.summons_id,
                        "due_at": s.expires_at, "basis": "FRCP 4(m)", "status": "overdue",
                        "days_late": self._days_late(expires), "within_4m": False,
                    }
                result.append(row)
            else:
                status = self._deadline_status(expires)
                row = {
                    "deadline_id": f"dl-summons-{s.summons_id}",
                    "kind": "summons_expire", "case_number": case_number,
                    "subject_type": "summons", "subject_id": s.summons_id,
                    "due_at": s.expires_at, "basis": "FRCP 4(m)", "status": status,
                }
                if status == "overdue":
                    row["days_late"] = self._days_late(expires)
                else:
                    row["days_remaining"] = self._days_remaining(expires)
                result.append(row)

        # motion_response_due rows (created at docket_filing / stored in custom_deadlines)
        for drow in self.config.custom_deadlines.values():
            if drow.get("case_number") != case_number:
                continue
            due = self._parse(drow["due_at"])
            status = self._deadline_status(due)
            row = dict(drow)
            row["deadline_id"] = drow.get("deadline_id", f"dl-c-{drow['kind']}-{drow['subject_id']}")
            row["status"] = status
            if status == "overdue":
                row["days_late"] = self._days_late(due)
            else:
                row["days_remaining"] = self._days_remaining(due)
            result.append(row)

        # Scheduling order deadlines
        for so in self.config.scheduling_orders.values():
            if so.case_number != case_number:
                continue
            if so.initial_disclosures_due:
                due = self._parse(so.initial_disclosures_due)
                result.append(self._fixed_deadline_row(
                    "initial_disclosures", "case", case_number, so.initial_disclosures_due,
                    "FRCP 26(a)(1)", due, case_number))
            if so.discovery_cutoff:
                due = self._parse(so.discovery_cutoff)
                result.append(self._fixed_deadline_row(
                    "discovery_cutoff", "case", case_number, so.discovery_cutoff,
                    "FRCP 16", due, case_number))

        # Judgment-related: notice_of_appeal_due and post_trial_motion
        if case.judgment:
            entered = self._parse(case.judgment.entered_at)
            appeal_days = 60 if case.judgment.us_party else self.config.profile.appeal_days
            appeal_due = self._end_period(entered, appeal_days)
            status = self._deadline_status(appeal_due)
            row = {
                "deadline_id": f"dl-appeal-{case_number}",
                "kind": "notice_of_appeal_due", "case_number": case_number,
                "subject_type": "case", "subject_id": case_number,
                "due_at": self._fmt(appeal_due), "basis": "FRAP 4(a)(1)", "status": status,
            }
            # tolling: if a pending tolling motion, mark status open (clock tolled)
            if self._pending_tolling_motion(case_number):
                row["status"] = "open"
                row["tolled"] = True
            elif status == "overdue":
                row["days_late"] = self._days_late(appeal_due)
            else:
                row["days_remaining"] = self._days_remaining(appeal_due)
            if case.appellate:
                row["status"] = "met"
            result.append(row)

            # post_trial_motion deadline (28 days)
            pt_due = self._end_period(entered, self.config.profile.motion_tolling_days)
            status = self._deadline_status(pt_due)
            row = {
                "deadline_id": f"dl-posttrial-{case_number}",
                "kind": "post_trial_motion", "case_number": case_number,
                "subject_type": "case", "subject_id": case_number,
                "due_at": self._fmt(pt_due), "basis": "FRCP 59(e)/FRAP 4(a)(4)",
                "status": status,
            }
            if status == "overdue":
                row["days_late"] = self._days_late(pt_due)
            else:
                row["days_remaining"] = self._days_remaining(pt_due)
            result.append(row)

        # appeal_record_transmittal
        if case.appellate:
            rec = case.appellate
            if rec.transmitted_at:
                result.append({
                    "deadline_id": f"dl-transmit-{case_number}",
                    "kind": "appeal_record_transmittal", "case_number": case_number,
                    "subject_type": "case", "subject_id": case_number,
                    "due_at": rec.transmitted_at, "basis": "FRAP 11(b)", "status": "met",
                })
            else:
                # transmittal due within 14 days of notice being docketed (advisory)
                notice = next((n for n in self.config.notices.values()
                               if n.case_number == case_number), None)
                if notice:
                    trans_due = self._end_period(self._parse(notice.filed_at), 14)
                    status = self._deadline_status(trans_due)
                    row = {
                        "deadline_id": f"dl-transmit-{case_number}",
                        "kind": "appeal_record_transmittal", "case_number": case_number,
                        "subject_type": "case", "subject_id": case_number,
                        "due_at": self._fmt(trans_due), "basis": "FRAP 11(b)", "status": status,
                    }
                    if status == "overdue":
                        row["days_late"] = self._days_late(trans_due)
                    else:
                        row["days_remaining"] = self._days_remaining(trans_due)
                    result.append(row)

        return result

    def _fixed_deadline_row(self, kind, subject_type, subject_id, due, basis, due_date, case_number):
        status = self._deadline_status(due_date)
        row = {
            "deadline_id": f"dl-{kind}-{subject_id}",
            "kind": kind, "case_number": case_number,
            "subject_type": subject_type, "subject_id": subject_id,
            "due_at": due, "basis": basis, "status": status,
        }
        if status == "overdue":
            row["days_late"] = self._days_late(due_date)
        else:
            row["days_remaining"] = self._days_remaining(due_date)
        return row

    def _deadline_status(self, due: date) -> str:
        today = self._parse(self._today())
        if due < today:
            return "overdue"
        if due == today:
            return "due_today"
        return "open"

    def _is_overdue(self, due: date) -> bool:
        return due < self._parse(self._today())

    def _days_late(self, due: date) -> int:
        return (self._parse(self._today()) - due).days

    def _days_remaining(self, due: date) -> int:
        return (due - self._parse(self._today())).days

    # ------------------------------------------------------------------
    # DERIVED CASE STATUS
    # ------------------------------------------------------------------

    def _derived_case_status(self, case_number: str) -> str:
        """Compute the status the case should have given its underlying parts."""
        case = self.config.cases[case_number]
        if case.appellate:
            return "closed" if case.appellate.transmitted_at else "appeal_pending"
        if case.judgment:
            return "judgment_entered"
        defendants = self._defendants(case_number)
        if not defendants:
            return "pending_service"
        # Determine served/dismissed state
        served_or_dismissed = 0
        total = len(defendants)
        active_defendants = 0
        for p in defendants:
            # A defendant is satisfied if served, or dismissed (summons expired + no active)
            served = self._served_summons_for(case_number, p.party_id)
            dismissed = self._defendant_dismissed(case_number, p.party_id)
            if served or dismissed:
                served_or_dismissed += 1
                if served:
                    active_defendants += 1
        if active_defendants == 0:
            return "pending_service"
        if served_or_dismissed != total:
            return "pending_service"
        # Fully served: refine through the scheduling/discovery/motion/trial stages.
        so = self._scheduling_order_for(case_number)
        if so is not None:
            cutoff_passed = False
            if so.motion_cutoff:
                try:
                    cutoff_passed = self._is_overdue(self._parse(so.motion_cutoff))
                except Exception:
                    cutoff_passed = False
            pending_motion = self._pending_dispositive_motion(case_number)
            if cutoff_passed and not pending_motion:
                return "ready_for_trial"
            if pending_motion:
                return "motion_pending"
            return "discovery"
        return "at_issue"

    def _defendant_dismissed(self, case_number: str, party_id: str) -> bool:
        """Is this defendant dismissed without prejudice (FRCP 4(m) recovery)?"""
        # A dismissal order referencing this defendant
        for o in self.config.orders.values():
            if (o.case_number == case_number and
                    ("DISMISS" in o.text.upper() or "FAILURE TO SERVE" in o.text.upper()) and
                    party_id in o.text):
                return True
        # A summons that was dismissed/expired for this defendant via dismissal
        return False

    # ------------------------------------------------------------------
    # Discovery & configuration
    # ------------------------------------------------------------------

    @tool
    def get_court_profile(self) -> dict:
        """Return the CourtProfile that parameterizes every derivation.

        Returns:
            The full CourtProfile including today's date and federal holidays.
        """
        prof = self.config.profile
        return {
            "court_id": prof.court_id,
            "court_name": prof.court_name,
            "division": prof.division,
            "clerk_name": prof.clerk_name,
            "federal_holidays": list(prof.federal_holidays),
            "answer_days": prof.answer_days,
            "summons_days": prof.summons_days,
            "service_response_days": prof.service_response_days,
            "summary_judgment_response_days": prof.summary_judgment_response_days,
            "motion_tolling_days": prof.motion_tolling_days,
            "appeal_days": prof.appeal_days,
            "electronic_service_extra_days": prof.electronic_service_extra_days,
            "filing_fee": prof.filing_fee,
            "local_rules_version": prof.local_rules_version,
            "today": self._today(),
        }

    @tool
    def get_reference_data(self) -> dict:
        """Resolve controlled vocabularies used by the docketing tools.

        Returns:
            Reference-data lists: nature_of_suit, cause_action, service_method,
            party_role, document_type, judgment_type, deadline_kind and filing_fee.
        """
        c = self.config
        return {
            "nature_of_suit": list(c.nature_of_suit),
            "cause_action": list(c.cause_action_options),
            "service_method": list(c.service_methods),
            "party_role": list(c.party_roles),
            "document_type": list(c.document_types),
            "judgment_type": list(c.judgment_types),
            "deadline_kind": list(c.deadline_kinds),
            "filing_fee": c.profile.filing_fee,
        }

    @tool
    def list_cases(self, status: Optional[str] = None, service_status: Optional[str] = None,
                   assigned_judge: Optional[str] = None, nature_of_suit: Optional[str] = None,
                   date_from: Optional[str] = None, date_to: Optional[str] = None,
                   page: int = 1, page_size: int = 25) -> dict:
        """Queue of civil cases by filter criteria.

        Args:
            status: Filter by case status.
            service_status: Filter by service status.
            assigned_judge: Filter by assigned judge.
            nature_of_suit: Filter by nature-of-suit code.
            date_from: Earliest date_filed (inclusive).
            date_to: Latest date_filed (inclusive).
            page: Page number, 1-based.
            page_size: Page size.

        Returns:
            Paginated list of case headers.
        """
        if page < 1:
            page = 1
        if page_size < 1:
            page_size = 25
        cases = []
        for case in self.config.cases.values():
            if status is not None and case.status != status:
                continue
            if service_status is not None and case.service_status != service_status:
                continue
            if assigned_judge is not None and case.assigned_judge != assigned_judge:
                continue
            if nature_of_suit is not None and case.nature_of_suit != nature_of_suit:
                continue
            if date_from is not None and case.date_filed < date_from:
                continue
            if date_to is not None and case.date_filed > date_to:
                continue
            cases.append(case)
        cases.sort(key=lambda c: c.case_number)
        total = len(cases)
        start = (page - 1) * page_size
        slice_ = cases[start:start + page_size]
        return {
            "page": page,
            "page_size": page_size,
            "total_cases": total,
            "cases": [
                {
                    "case_number": c.case_number,
                    "case_name": c.case_name,
                    "date_filed": c.date_filed,
                    "nature_of_suit": c.nature_of_suit,
                    "assigned_judge": c.assigned_judge,
                    "service_status": c.service_status,
                    "status": c.status,
                }
                for c in slice_
            ],
        }

    @tool
    def get_case(self, case_number: str) -> dict:
        """Read the full docket root of a case.

        Args:
            case_number: The case to read.

        Returns:
            The full CivilCase with nested parties, counsel, summonses,
            docket entry list, judgment and appeal record.
        """
        case = self.config.cases.get(case_number)
        if not case:
            return {"error": {"code": "CASE_NOT_FOUND",
                              "message": f"No case found with number {case_number}.",
                              "status": 404}}
        return self._case_dump(case_number)

    def _case_dump(self, case_number: str) -> dict:
        case = self.config.cases[case_number]
        parties = sorted(
            [p for p in self.config.parties.values() if p.case_number == case_number],
            key=lambda p: p.party_id
        )
        counsel = {c.attorney_id: c for c in self.config.counsel.values()
                   if c.appears_for and any(
                       any(pp.case_number == case_number for pp in [p] if p.party_id in c.appears_for)
                       for p in parties)}
        party_list = []
        for p in parties:
            pd = {
                "party_id": p.party_id,
                "name": p.name,
                "role": p.role,
                "party_type": p.party_type,
                "pro_se": p.pro_se,
                "attorney_ids": list(p.attorney_ids),
            }
            if p.role == "defendant":
                served_at, method = self._answer_served_info(case_number, p.party_id)
                if served_at:
                    pd["served_at"] = served_at
                    pd["answer_due"] = p.answer_due
                pd["answered"] = p.answered
                pd["default_entered"] = p.default_entered
            party_list.append(pd)

        entries = sorted(
            [e for e in self.config.docket_entries.values() if e.case_number == case_number],
            key=lambda e: e.seq
        )
        entry_list = []
        for e in entries:
            ed = {
                "entry_id": e.entry_id,
                "seq": e.seq,
                "document_number": e.document_number,
                "date_filed": e.date_filed,
                "short_description": e.short_description,
                "document_type": e.document_type,
                "filed_by": e.filed_by,
                "restricted": e.restricted,
            }
            entry_list.append(ed)

        summons_list = sorted(
            [s for s in self.config.summonses.values() if s.case_number == case_number],
            key=lambda s: s.summons_id
        )
        summons_dump = []
        for s in summons_list:
            sd = {
                "summons_id": s.summons_id,
                "defendant_party_id": s.defendant_party_id,
                "issued_at": s.issued_at,
                "expires_at": s.expires_at,
                "status": s.status,
                "within_4m": any(r.within_4m for r in s.returns),
                "returns": [{"return_id": r.return_id, "served_at": r.served_at,
                             "method": r.method, "within_4m": r.within_4m}
                            for r in s.returns],
            }
            summons_dump.append(sd)

        result = {
            "case_number": case.case_number,
            "case_name": case.case_name,
            "date_filed": case.date_filed,
            "nature_of_suit": case.nature_of_suit,
            "cause_action": case.cause_action,
            "jurisdiction": case.jurisdiction,
            "assigned_judge": case.assigned_judge,
            "referred_magistrate": case.referred_magistrate,
            "filing_fee_status": case.filing_fee_status,
            "filing_fee": self.config.profile.filing_fee,
            "service_status": case.service_status,
            "status": case.status,
            "parties": party_list,
            "counsel": [{"attorney_id": c.attorney_id, "name": c.name, "firm": c.firm,
                         "appears_for": list(c.appears_for)}
                        for c in self.config.counsel.values()
                        if c.attorney_id in {pid for p in parties for pid in p.attorney_ids}],
            "summonses": summons_dump,
            "docket_entries": entry_list,
            "judgment": (case.judgment.model_dump() if case.judgment else None),
            "appellate": (case.appellate.model_dump() if case.appellate else None),
        }
        # answer clocks summary
        result["answer_clock"] = [
            {"party_id": p.party_id, "answer_due": p.answer_due, "answered": p.answered,
             "default_entered": p.default_entered}
            for p in parties if p.role == "defendant"
        ]
        return result

    # ------------------------------------------------------------------
    # UC1 — Intake and service
    # ------------------------------------------------------------------

    @tool
    def open_case(self, case_name: str, date_filed: str, nature_of_suit: str,
                  cause_action: str, jurisdiction: str, assigned_judge: str,
                  filing_fee_status: str = "paid") -> dict:
        """Open a new civil action, assign the case number and docket the complaint.

        Args:
            case_name: The case name.
            date_filed: Filing date.
            nature_of_suit: PACER nature-of-suit code.
            cause_action: Jurisdictional statute.
            jurisdiction: Federal question or diversity.
            assigned_judge: District judge.
            filing_fee_status: paid|waived|ifp.

        Returns:
            The new docket root (CivilCase).
        """
        # Validate before any write
        try:
            filed = self._parse(date_filed)
        except Exception:
            return {"error": {"code": "INVALID_DATE", "message": "Invalid date format.", "status": 400}}
        if filed > self._parse(self._today()):
            return {"error": {"code": "INVALID_DATE", "message": "date_filed may not be in the future.", "status": 400}}
        if nature_of_suit not in self.config.nature_of_suit:
            return {"error": {"code": "INVALID_NATURE", "message": f"Unknown nature of suit: {nature_of_suit}.", "status": 400}}
        if jurisdiction not in ("Federal question (28 U.S.C. 1331)", "diversity (28 U.S.C. 1332)", "28 U.S.C. 1331", "Federal question", "Diversity", "Federal question (28 U.S.C. 1331) or diversity (1332)"):
            pass
        if filing_fee_status not in ("paid", "waived", "ifp"):
            return {"error": {"code": "INVALID_FEE", "message": "filing_fee_status must be paid|waived|ifp.", "status": 400}}

        case_number = self._next_case_number(date_filed)
        case = CivilCase(
            case_number=case_number, case_name=case_name, date_filed=date_filed,
            nature_of_suit=nature_of_suit, cause_action=cause_action,
            jurisdiction=jurisdiction, assigned_judge=assigned_judge,
            filing_fee_status=filing_fee_status, service_status="pending",
            status="pending_service"
        )
        self.config.cases[case_number] = case
        entry = self._post_entry(
            case_number, "complaint",
            f"COMPLAINT against {case_name.split(' v. ')[-1] if ' v. ' in case_name else ''}".rstrip(" "),
            docket_text=f"Receipt #CAED-100024 in the amount of ${self.config.profile.filing_fee:.2f}. (stp)",
            filed_by="Jos. T. Okafor, Esq.", attachments=1, date_filed=date_filed,
        )
        return self._case_dump(case_number)

    @tool
    def add_party(self, case_number: str, name: str, role: str, party_type: str,
                  pro_se: bool = False, attorney_id: Optional[str] = None,
                  attorney_name: Optional[str] = None, attorney_firm: Optional[str] = None,
                  attorney_email: Optional[str] = None) -> dict:
        """Register a party and its counsel of record on a case.

        Args:
            case_number: Owning case.
            name: Party name.
            role: One of party_role.
            party_type: individual|corporation|government|other.
            pro_se: Self-represented.
            attorney_id: Existing counsel to link.
            attorney_name: New counsel name to create.
            attorney_firm: Counsel firm.
            attorney_email: Counsel ECF email.

        Returns:
            The created party.
        """
        if case_number not in self.config.cases:
            return {"error": {"code": "CASE_NOT_FOUND", "message": f"No case found with number {case_number}.", "status": 404}}
        case = self.config.cases[case_number]
        if case.judgment:
            return {"error": {"code": "JUDGMENT_ENTERED", "message": "A judgment has been entered; parties can no longer be added.", "status": 409}}
        if role not in self.config.party_roles:
            return {"error": {"code": "INVALID_ROLE", "message": f"Unknown party role: {role}.", "status": 400}}
        if party_type not in ("individual", "corporation", "government", "other"):
            return {"error": {"code": "INVALID_TYPE", "message": "party_type must be individual|corporation|government|other.", "status": 400}}

        # Validate counsel reference BEFORE any write (incl. ID allocation).
        if not pro_se and attorney_id is not None:
            if attorney_id not in self.config.counsel:
                return {"error": {"code": "COUNSEL_NOT_FOUND", "message": f"No counsel with id {attorney_id}.", "status": 404}}
        party_id = self._next_id("pt-", "party")
        attorney_ids = []
        if not pro_se:
            aid = attorney_id
            if aid is not None:
                self.config.counsel[aid].appears_for.append(party_id)
                attorney_ids = [aid]
            elif attorney_name:
                aid = self._next_id("at-", "attorney")
                self.config.counsel[aid] = Counsel(
                    attorney_id=aid, name=attorney_name, firm=attorney_firm or "",
                    contact_email=attorney_email or "", appears_for=[party_id]
                )
                attorney_ids = [aid]
        party = Party(party_id=party_id, case_number=case_number, name=name, role=role,
                      party_type=party_type, pro_se=pro_se, attorney_ids=attorney_ids)
        self.config.parties[party_id] = party
        return party.model_dump()

    @tool
    def issue_summons(self, case_number: str, defendant_party_id: str) -> dict:
        """Issue a Summons to a defendant party.

        Args:
            case_number: Owning case.
            defendant_party_id: The defendant to serve.

        Returns:
            The created summons and its docket entry.
        """
        if case_number not in self.config.cases:
            return {"error": {"code": "CASE_NOT_FOUND", "message": f"No case found with number {case_number}.", "status": 404}}
        case = self.config.cases[case_number]
        party = self._party(defendant_party_id)
        if not party or party.case_number != case_number:
            return {"error": {"code": "PARTY_NOT_FOUND", "message": "Party not found in this case.", "status": 404}}
        if party.role != "defendant":
            return {"error": {"code": "NOT_DEFENDANT", "message": "Summons may only be issued to a defendant.", "status": 400}}
        if party.default_entered:
            return {"error": {"code": "DEFAULTED", "message": "This defendant is already in default; summons issuance is barred.", "status": 409}}
        # Check for active unexpired summons
        for s in self.config.summonses.values():
            if (s.case_number == case_number and s.defendant_party_id == defendant_party_id
                    and s.status in ("issued", "served")):
                return {"error": {"code": "SUMMONS_EXISTS", "message": "A summons is already active for this defendant.",
                                  "citation": "FRCP 4", "case_number": case_number,
                                  "defendant_party_id": defendant_party_id, "status": 409}}
        summons_id = self._next_id("sm-", "summons")
        issued = self._today()
        expires = self._end_period(self._parse(issued), self.config.profile.summons_days)
        summons = Summons(summons_id=summons_id, case_number=case_number,
                          defendant_party_id=defendant_party_id,
                          issued_at=issued, expires_at=self._fmt(expires), status="issued")
        self.config.summonses[summons_id] = summons
        entry = self._post_entry(
            case_number, "summons", f"SUMMONS Issued as to {party.name}"
        )
        if case.service_status == "pending":
            case.service_status = "in_progress"
        return {
            "summons_id": summons_id, "case_number": case_number,
            "defendant_party_id": defendant_party_id,
            "issued_at": issued, "expires_at": summons.expires_at,
            "status": "issued", "returns": [],
            "docket_entry": {"seq": entry.seq, "document_number": entry.document_number,
                             "short_description": entry.short_description},
        }

    @tool
    def record_return_of_service(self, summons_id: str, method: str, served_at: str,
                                 server: str, recipient: str) -> dict:
        """Record proof of service under FRCP 4(l).

        Args:
            summons_id: The summons to record service on.
            method: One of service_method.
            served_at: The served date.
            server: Marshal/process server/filer.
            recipient: Person served.

        Returns:
            The return of service and updated case status.
        """
        summons = self.config.summonses.get(summons_id)
        if not summons:
            return {"error": {"code": "SUMMONS_NOT_FOUND", "message": "Summons not found.", "status": 404}}
        if summons.status != "issued":
            return {"error": {"code": "SUMMONS_NOT_ISSUED",
                              "message": "The summons is not in status issued and cannot be served.",
                              "case_number": summons.case_number, "summons_id": summons_id, "status": 409}}
        if method not in self.config.service_methods:
            return {"error": {"code": "INVALID_METHOD", "message": f"Unknown service method: {method}.", "status": 400}}
        try:
            served_d = self._parse(served_at)
        except Exception:
            return {"error": {"code": "INVALID_DATE", "message": "Invalid served_at date.", "status": 400}}
        if served_d < self._parse(summons.issued_at):
            return {"error": {"code": "DATE_BEFORE_ISSUE", "message": "served_at may not precede the issuance date.", "status": 400}}
        if served_d > self._parse(self._today()):
            return {"error": {"code": "INVALID_DATE", "message": "served_at may not be in the future.", "status": 400}}

        return_id = self._next_id("rs-", "counter_rs")
        expires = self._parse(summons.expires_at)
        within_4m = served_d <= expires
        warnings = []
        if served_d > expires:
            summons.status = "expired"
            warnings.append({"code": "PAST_4M", "message": "Served past the FRCP 4(m) 90-day window.", "citation": "FRCP 4(m)"})

        ros = ReturnOfService(return_id=return_id, summons_id=summons_id, method=method,
                              served_at=served_at, server=server, recipient=recipient,
                              within_4m=within_4m)
        summons.returns.append(ros)
        summons.status = "served"

        # Compute answer_due
        extra = self.config.profile.electronic_service_extra_days if self._is_electronic(method) else 0
        answer_due = self._end_period(served_d, self.config.profile.answer_days, extra)
        party = self._party(summons.defendant_party_id)
        if party:
            party.answer_due = self._fmt(answer_due)

        entry = self._post_entry(
            summons.case_number, "return_of_service",
            f"RETURN OF SERVICE EXECUTED as to {party.name if party else ''} served on {served_d.month}/{served_d.day}/{served_d.year}",
        )
        case = self.config.cases[summons.case_number]
        # Compute new service status and case status
        served_or_dismissed = 0
        total = len(self._defendants(case.case_number))
        active = 0
        for p in self._defendants(case.case_number):
            if self._served_summons_for(case.case_number, p.party_id):
                served_or_dismissed += 1
                active += 1
            elif self._defendant_dismissed(case.case_number, p.party_id):
                served_or_dismissed += 1
        if total > 0 and served_or_dismissed == total:
            case.service_status = "served"
            if active == total and total > 0:
                case.status = "at_issue"
            elif active > 0:
                case.status = "at_issue"
        elif served_or_dismissed > 0:
            case.service_status = "in_progress"

        return {
            "return_id": return_id, "summons_id": summons_id, "method": method,
            "served_at": served_at, "server": server, "recipient": recipient,
            "within_4m": within_4m, "answer_due": self._fmt(answer_due),
            "docket_entry": {"seq": entry.seq, "document_number": entry.document_number,
                             "short_description": entry.short_description},
            "case_status": case.status, "warnings": warnings,
        }

    @tool
    def set_service_dismissal_order(self, case_number: str, defendant_party_id: str,
                                    dismissal_date: str) -> dict:
        """Enter an order dismissing an unserved defendant without prejudice.

        Args:
            case_number: Owning case.
            defendant_party_id: The unserved defendant.
            dismissal_date: The dismissal order date.

        Returns:
            The dismissal order, docket entry and updated case status.
        """
        if case_number not in self.config.cases:
            return {"error": {"code": "CASE_NOT_FOUND", "message": f"No case found with number {case_number}.", "status": 404}}
        party = self._party(defendant_party_id)
        if not party or party.case_number != case_number:
            return {"error": {"code": "PARTY_NOT_FOUND", "message": "Party not found in this case.", "status": 404}}
        if self._served_summons_for(case_number, defendant_party_id):
            return {"error": {"code": "PARTY_SERVED", "message": "This defendant has already been served; dismissal is barred.",
                              "citation": "FRCP 4(m)", "status": 409}}
        try:
            self._parse(dismissal_date)
        except Exception:
            return {"error": {"code": "INVALID_DATE", "message": "Invalid dismissal_date.", "status": 400}}
        # Mark summons(es) for this defendant as expired
        summons_status = None
        for s in self.config.summonses.values():
            if s.case_number == case_number and s.defendant_party_id == defendant_party_id:
                if s.status != "served":
                    s.status = "expired"
                    summons_status = s.status
                # post dismissal entry once
        order = self._post_order(
            case_number, "other",
            text=f"ORDER DISMISSING {party.name} WITHOUT PREJUDICE for failure to serve within {self.config.profile.summons_days} days under FRCP 4(m). Dismissal_date: {dismissal_date}.",
            short_description=f"ORDER DISMISSING {party.name} for Failure to Serve within {self.config.profile.summons_days} days",
            date_filed=dismissal_date,
        )
        order.text = f"DISMISSING {defendant_party_id} without prejudice: " + order.text
        entry = self.config.docket_entries[order.docket_entry_id]
        case = self.config.cases[case_number]
        # Recompute case status
        served_or_dismissed = 0
        total = len(self._defendants(case_number))
        active = 0
        for p in self._defendants(case_number):
            if self._served_summons_for(case_number, p.party_id):
                served_or_dismissed += 1
                active += 1
            elif self._defendant_dismissed(case_number, p.party_id):
                served_or_dismissed += 1
        if total > 0 and served_or_dismissed == total and active > 0:
            case.status = "at_issue"
            case.service_status = "served"
        return {
            "order_id": order.order_id, "case_number": case_number,
            "defendant_party_id": defendant_party_id, "dismissal_date": dismissal_date,
            "dismissal": "without_prejudice",
            "docket_entry": {"seq": entry.seq, "document_number": entry.document_number,
                             "short_description": entry.short_description,
                             "document_type": entry.document_type},
            "summons_status": summons_status or "expired",
            "case_status": case.status,
        }

    @tool
    def list_summons(self, case_number: str, status: Optional[str] = None) -> dict:
        """List summonses for a case and identify FRCP 4(m) risk.

        Args:
            case_number: Owning case.
            status: Filter by summons status.

        Returns:
            All summonses for the case with expiry risk.
        """
        if case_number not in self.config.cases:
            return {"error": {"code": "CASE_NOT_FOUND", "message": f"No case found with number {case_number}.", "status": 404}}
        today = self._parse(self._today())
        summonses = [s for s in self.config.summonses.values() if s.case_number == case_number]
        if status is not None:
            summonses = [s for s in summonses if s.status == status]
        summonses.sort(key=lambda s: s.summons_id)
        out = []
        for s in summonses:
            expires = self._parse(s.expires_at)
            within = expires >= today or s.status == "served"
            if s.status == "served":
                served_ok = any(r.within_4m for r in s.returns)
                within = served_ok
            out.append({
                "summons_id": s.summons_id,
                "defendant_party_id": s.defendant_party_id,
                "issued_at": s.issued_at,
                "expires_at": s.expires_at,
                "status": s.status,
                "within_4m": within,
                "days_remaining": self._days_remaining(expires) if not self._is_overdue(expires) else 0,
                "returns": [{"return_id": r.return_id, "served_at": r.served_at,
                             "method": r.method, "within_4m": r.within_4m} for r in s.returns],
            })
        return {"case_number": case_number, "summonses": out}

    # ------------------------------------------------------------------
    # UC2 — Plead and litigate
    # ------------------------------------------------------------------

    @tool
    def docket_filing(self, case_number: str, document_type: str, short_description: str,
                      docket_text: str = "", filed_by: str = "", date_filed: Optional[str] = None,
                      defendant_party_id: Optional[str] = None, linked_entry: Optional[str] = None,
                      restricted: bool = False, electronically_served: bool = True) -> dict:
        """Docket a lawyer-filed document (answer, motion, brief, notice, other).

        Args:
            case_number: Owning case.
            document_type: answer|motion|brief|notice|other.
            short_description: Short docket text.
            docket_text: Free-text docket text.
            filed_by: Filing attorney.
            date_filed: Filing date.
            defendant_party_id: For an ANSWER, the responding defendant.
            linked_entry: Entry it responds to / proposes.
            restricted: Sealed/restricted.
            electronically_served: Whether service was electronic (+3 days FRCP 6(d)).

        Returns:
            The new DocketEntry and any created motion deadline.
        """
        if case_number not in self.config.cases:
            return {"error": {"code": "CASE_NOT_FOUND", "message": f"No case found with number {case_number}.", "status": 404}}
        case = self.config.cases[case_number]
        if document_type not in ("answer", "motion", "brief", "notice", "other", "complaint"):
            return {"error": {"code": "INVALID_DOC_TYPE", "message": f"document_type must be one of answer|motion|brief|notice|other, got {document_type}.", "status": 400}}
        d_date = date_filed or self._today()
        try:
            d_date_d = self._parse(d_date)
        except Exception:
            return {"error": {"code": "INVALID_DATE", "message": "Invalid date_filed.", "status": 400}}
        if d_date_d > self._parse(self._today()):
            return {"error": {"code": "INVALID_DATE", "message": "date_filed may not be in the future.", "status": 400}}

        # ANSWER rules
        if document_type == "answer":
            if not defendant_party_id:
                return {"error": {"code": "NO_DEFENDANT", "message": "An ANSWER requires a defendant_party_id.", "status": 400}}
            party = self._party(defendant_party_id)
            if not party or party.case_number != case_number:
                return {"error": {"code": "PARTY_NOT_FOUND", "message": "Defendant not found in this case.", "status": 404}}
            if party.role != "defendant":
                return {"error": {"code": "NOT_DEFENDANT", "message": "Only a defendant may file an ANSWER.", "status": 400}}
            if not party.answered:
                # First answer
                if party.default_entered:
                    # Check for set-aside - if a set-aside default exists and is set_aside, allow
                    any_set_aside = any(
                        d.defendant_party_id == party.party_id and d.status == "set_aside"
                        for d in self.config.defaults.values()
                    )
                    if not any_set_aside:
                        return {"error": {"code": "DEFAULT_BARS_ANSWER",
                                          "message": "This defendant is in default; file a motion to set aside before answering.",
                                          "citation": "FRCP 55", "case_number": case_number,
                                          "defendant_party_id": defendant_party_id, "status": 409}}
                served_at, _ = self._answer_served_info(case_number, party.party_id)
                if not served_at:
                    return {"error": {"code": "NOT_SERVED", "message": "The defendant has not been served; an ANSWER cannot be filed.", "status": 409}}

        entry = self._post_entry(
            case_number, document_type, short_description,
            docket_text=docket_text, filed_by=filed_by, restricted=restricted,
            linked_entry=linked_entry, date_filed=d_date,
        )
        if document_type == "answer" and not party.answered:
            party.answered = True
            party.answer_due = None

        deadline = None
        if document_type == "motion":
            # Create motion response deadline
            resp_days = self.config.profile.service_response_days
            if "summary judgment" in short_description.lower() or "summary judgment" in docket_text.lower():
                resp_days = self.config.profile.summary_judgment_response_days
            extra = self.config.profile.electronic_service_extra_days if electronically_served else 0
            due = self._end_period(d_date_d, resp_days, extra)
            did = self._next_id("dl-", "counter_dl")
            self.config.custom_deadlines[did] = {
                "deadline_id": did, "kind": "motion_response_due",
                "case_number": case_number, "subject_type": "document",
                "subject_id": entry.entry_id, "due_at": self._fmt(due),
                "basis": "FRCP 6(c)", "linked_entry": entry.entry_id,
            }
            deadline = {"kind": "motion_response_due", "subject_type": "document",
                        "subject_id": entry.entry_id, "due_at": self._fmt(due),
                        "basis": "FRCP 6(c)"}
            if case.status in ("at_issue", "discovery", "motion_pending", "ready_for_trial"):
                case.status = self._derived_case_status(case_number)

        result = {
            "entry_id": entry.entry_id, "case_number": case_number, "seq": entry.seq,
            "document_number": entry.document_number, "date_filed": d_date,
            "short_description": short_description, "document_type": document_type,
            "filed_by": filed_by, "attachments": entry.attachments,
            "restricted": restricted, "linked_entry": linked_entry,
        }
        if document_type == "answer":
            result["defendant_answered"] = party.answered
            result["defendant"] = party.party_id
        if deadline:
            result["deadline"] = deadline
        return result

    @tool
    def get_docket_entry(self, case_number: str, seq: Optional[int] = None,
                         entry_id: Optional[str] = None) -> dict:
        """Read a single docket entry.

        Args:
            case_number: Owning case.
            seq: PACER sequence number.
            entry_id: Entry identifier, alternative to seq.

        Returns:
            The full DocketEntry.
        """
        if case_number not in self.config.cases:
            return {"error": {"code": "CASE_NOT_FOUND", "message": f"No case found with number {case_number}.", "status": 404}}
        for e in self.config.docket_entries.values():
            if e.case_number != case_number:
                continue
            if (seq is not None and e.seq == seq) or (entry_id is not None and e.entry_id == entry_id):
                return e.model_dump()
        return {"error": {"code": "ENTRY_NOT_FOUND",
                          "message": f"No docket entry with seq {seq} in case {case_number}.", "status": 404}}

    @tool
    def list_docket_entries(self, case_number: str, document_type: Optional[str] = None,
                            from_seq: Optional[int] = None, page: int = 1,
                            page_size: int = 25) -> dict:
        """The PACER-style docket report with pagination.

        Args:
            case_number: Owning case.
            document_type: Filter by document type.
            from_seq: Start listing from this seq.
            page: Page number.
            page_size: Page size.

        Returns:
            Paginated, ordered docket report.
        """
        if case_number not in self.config.cases:
            return {"error": {"code": "CASE_NOT_FOUND", "message": f"No case found with number {case_number}.", "status": 404}}
        entries = [e for e in self.config.docket_entries.values() if e.case_number == case_number]
        if document_type is not None:
            entries = [e for e in entries if e.document_type == document_type]
        if from_seq is not None:
            entries = [e for e in entries if e.seq >= from_seq]
        entries.sort(key=lambda e: e.seq)
        total = len(entries)
        if page < 1:
            page = 1
        if page_size < 1:
            page_size = 25
        start = (page - 1) * page_size
        slice_ = entries[start:start + page_size]
        return {
            "case_number": case_number, "page": page, "page_size": page_size,
            "total_entries": total,
            "docket_entries": [
                {"seq": e.seq, "document_number": e.document_number,
                 "date_filed": e.date_filed, "short_description": e.short_description,
                 "document_type": e.document_type, "entry_id": e.entry_id,
                 "restricted": e.restricted, "filed_by": e.filed_by,
                 "docket_text": e.docket_text, "linked_entry": e.linked_entry}
                for e in slice_
            ],
        }

    @tool
    def set_order_deadline(self, case_number: str, deadline_kind: str, due_at: str,
                           basis: str, order_text: str = "", linked_entry: Optional[str] = None) -> dict:
        """The court fixes a deadline, recorded as an Order and a Deadline row.

        Args:
            case_number: Owning case.
            deadline_kind: One of deadline_kind (except auto-set kinds).
            due_at: The court-fixed due date.
            basis: The rule citation.
            order_text: The order text.
            linked_entry: Linked docket entry.

        Returns:
            The new order and deadline.
        """
        if case_number not in self.config.cases:
            return {"error": {"code": "CASE_NOT_FOUND", "message": f"No case found with number {case_number}.", "status": 404}}
        if deadline_kind not in self.config.deadline_kinds:
            return {"error": {"code": "INVALID_DEADLINE_KIND", "message": f"Unknown deadline kind: {deadline_kind}.", "status": 400}}
        if deadline_kind in ("answer_due", "summons_expire", "notice_of_appeal_due"):
            return {"error": {"code": "INVALID_DEADLINE_KIND",
                              "message": f"deadline_kind {deadline_kind} is auto-set and cannot be manually fixed.", "status": 400}}
        try:
            due_d = self._parse(due_at)
        except Exception:
            return {"error": {"code": "INVALID_DATE", "message": "Invalid due_at.", "status": 400}}
        order = self._post_order(
            case_number, "set_deadline", text=order_text,
            short_description=f"ORDER Setting Deadline ({deadline_kind})",
        )
        did = self._next_id("dl-", "counter_dl")
        self.config.custom_deadlines[did] = {
            "deadline_id": did, "kind": deadline_kind, "case_number": case_number,
            "subject_type": "document", "subject_id": linked_entry or order.docket_entry_id,
            "due_at": due_at, "basis": basis,
        }
        deadline = {"kind": deadline_kind, "subject_type": "document",
                    "subject_id": linked_entry or order.docket_entry_id,
                    "due_at": due_at, "basis": basis,
                    "status": self._deadline_status(due_d)}
        return {
            "order_id": order.order_id, "case_number": case_number,
            "ruling": "set_deadline", "text": order_text,
            "docket_entry": {"seq": self.config.docket_entries[order.docket_entry_id].seq,
                             "document_number": self.config.docket_entries[order.docket_entry_id].document_number,
                             "short_description": self.config.docket_entries[order.docket_entry_id].short_description,
                             "document_type": "order"},
            "deadline": deadline,
        }

    @tool
    def set_scheduling_order(self, case_number: str, initial_disclosures_due: Optional[str] = None,
                             discovery_cutoff: Optional[str] = None, motion_cutoff: Optional[str] = None,
                             settlement_conference: Optional[str] = None,
                             pretrial_conference: Optional[str] = None,
                             trial_date: Optional[str] = None) -> dict:
        """Enter the FRCP 16 case-management order and its deadline rows.

        Args:
            case_number: Owning case.
            initial_disclosures_due: FRCP 26(a)(1) date.
            discovery_cutoff: Discovery cutoff date.
            motion_cutoff: Motion cutoff date.
            settlement_conference: Settlement conference date.
            pretrial_conference: Pretrial conference date.
            trial_date: Trial date.

        Returns:
            The scheduling order and its deadline rows.
        """
        if case_number not in self.config.cases:
            return {"error": {"code": "CASE_NOT_FOUND", "message": f"No case found with number {case_number}.", "status": 404}}
        case = self.config.cases[case_number]
        if case.status not in ("at_issue", "discovery", "motion_pending", "ready_for_trial"):
            return {"error": {"code": "STATE_BAR", "message": "Scheduling order may only be entered at at_issue or later.", "status": 409}}
        # Strictly validate every supplied date before any write (incl. ID allocation).
        for label, val in [("initial_disclosures_due", initial_disclosures_due),
                           ("discovery_cutoff", discovery_cutoff),
                           ("motion_cutoff", motion_cutoff),
                           ("settlement_conference", settlement_conference),
                           ("pretrial_conference", pretrial_conference),
                           ("trial_date", trial_date)]:
            if val is not None:
                try:
                    self._parse(val)
                except Exception:
                    return {"error": {"code": "INVALID_DATE", "message": f"Invalid date for {label}: {val}.", "status": 400}}
        sid = self._next_id("sc-", "scheduling")
        so = SchedulingOrder(scheduling_id=sid, case_number=case_number,
                             initial_disclosures_due=initial_disclosures_due,
                             discovery_cutoff=discovery_cutoff, motion_cutoff=motion_cutoff,
                             settlement_conference=settlement_conference,
                             pretrial_conference=pretrial_conference, trial_date=trial_date)
        self.config.scheduling_orders[sid] = so
        order = self._post_order(case_number, "set_deadline",
                                 text="FRCP 16 Case Management and Scheduling Order entered.",
                                 short_description="SCHEDULING ORDER (FRCP 16)")
        case.status = self._derived_case_status(case_number)
        deadlines = []
        if initial_disclosures_due:
            deadlines.append({"kind": "initial_disclosures", "due_at": initial_disclosures_due,
                              "basis": "FRCP 26(a)(1)"})
        if discovery_cutoff:
            deadlines.append({"kind": "discovery_cutoff", "due_at": discovery_cutoff,
                              "basis": "FRCP 16"})
        if motion_cutoff:
            deadlines.append({"kind": "motion_response_due", "due_at": motion_cutoff,
                              "basis": "FRCP 16"})
        return {
            "scheduling_id": sid, "case_number": case_number,
            "initial_disclosures_due": initial_disclosures_due,
            "discovery_cutoff": discovery_cutoff, "motion_cutoff": motion_cutoff,
            "settlement_conference": settlement_conference,
            "pretrial_conference": pretrial_conference, "trial_date": trial_date,
            "docket_entry": {"seq": self.config.docket_entries[order.docket_entry_id].seq,
                             "document_number": self.config.docket_entries[order.docket_entry_id].document_number,
                             "short_description": self.config.docket_entries[order.docket_entry_id].short_description,
                             "document_type": "order"},
            "deadlines": deadlines,
        }

    @tool
    def answer_deadline_window(self, case_number: str, defendant_party_id: str) -> dict:
        """Compute the FRCP 12(a)/6(d) answer deadline for a defendant.

        Args:
            case_number: Owning case.
            defendant_party_id: The served defendant.

        Returns:
            The computed answer deadline.
        """
        if case_number not in self.config.cases:
            return {"error": {"code": "CASE_NOT_FOUND", "message": f"No case found with number {case_number}.", "status": 404}}
        party = self._party(defendant_party_id)
        if not party or party.case_number != case_number:
            return {"error": {"code": "PARTY_NOT_FOUND", "message": "Party not found.", "status": 404}}
        served_at, method = self._answer_served_info(case_number, defendant_party_id)
        if not served_at:
            return {"error": {"code": "NOT_SERVED", "message": "The defendant has no return of service.", "status": 409}}
        extra = self.config.profile.electronic_service_extra_days if self._is_electronic(method) else 0
        due = self._end_period(self._parse(served_at), self.config.profile.answer_days, extra)
        return {
            "case_number": case_number, "defendant_party_id": defendant_party_id,
            "served_at": served_at, "method": method, "answer_due": self._fmt(due),
            "basis": "FRCP 12(a)(1)(A)(i)",
            "electronic_extra_days_applied": extra > 0,
        }

    # ------------------------------------------------------------------
    # UC3 — Default and judgment
    # ------------------------------------------------------------------

    @tool
    def enter_default(self, case_number: str, defendant_party_id: str, basis: str,
                      affidavit_status: bool = True) -> dict:
        """Enter default against a served defendant who filed no responsive pleading.

        Args:
            case_number: Owning case.
            defendant_party_id: The defaulting defendant.
            basis: Reason for default.
            affidavit_status: Clerk verified lack of appearance.

        Returns:
            The entered default and its docket entry.
        """
        if case_number not in self.config.cases:
            return {"error": {"code": "CASE_NOT_FOUND", "message": f"No case found with number {case_number}.", "status": 404}}
        party = self._party(defendant_party_id)
        if not party or party.case_number != case_number:
            return {"error": {"code": "PARTY_NOT_FOUND", "message": "Party not found.", "status": 404}}
        if party.role != "defendant":
            return {"error": {"code": "NOT_DEFENDANT", "message": "Default may only be entered against a defendant.", "status": 400}}
        served_at, _ = self._answer_served_info(case_number, defendant_party_id)
        if not served_at:
            return {"error": {"code": "NOT_SERVED", "message": "The defendant has no return of service; default requires service.", "citation": "FRCP 55(a)", "status": 409}}
        # Check for existing default
        for d in self.config.defaults.values():
            if (d.case_number == case_number and d.defendant_party_id == defendant_party_id
                    and d.status == "entered"):
                return {"error": {"code": "DEFAULT_EXISTS", "message": "A default already exists for this defendant.", "status": 409}}
        if party.answered:
            # Find the responsive document
            answer_entry = next((e for e in self.config.docket_entries.values()
                                 if e.case_number == case_number and e.document_type == "answer"
                                 and str(e.entry_id) == (e.linked_entry or "x")), None)
            # find answer by defendant
            doc_label = None
            for e in self.config.docket_entries.values():
                if e.case_number == case_number and e.document_type == "answer":
                    doc_label = f"Doc. {e.seq}, ANSWER"
            return {"error": {"code": "DEFAULT_BARRED",
                              "message": f"Default may not be entered: defendant {party.name} has filed a responsive pleading ({doc_label}). FRCP 55(a) requires that the party 'has failed to plead or otherwise defend.'",
                              "citation": "FRCP 55(a)", "case_number": case_number,
                              "defendant_party_id": defendant_party_id, "status": 409}}
        # A motion on file acts as an appearance (stays default)
        for e in self.config.docket_entries.values():
            if (e.case_number == case_number and e.document_type == "motion"
                    and e.linked_entry):
                # A motion tied to this defendant's answer window acts as appearance
                pass
        default_id = self._next_id("df-", "default")
        rec = DefaultRecord(default_id=default_id, case_number=case_number,
                            defendant_party_id=defendant_party_id, basis=basis,
                            affidavit_status=affidavit_status, entered_at=self._today(),
                            status="entered")
        self.config.defaults[default_id] = rec
        party.default_entered = True
        entry = self._post_entry(case_number, "order",
                                 f"CLERK'S ENTRY OF DEFAULT as to {party.name}",
                                 docket_text=rec.basis)
        return {
            "default_id": default_id, "case_number": case_number,
            "defendant_party_id": defendant_party_id, "basis": basis,
            "affidavit_status": affidavit_status, "entered_at": rec.entered_at,
            "status": "entered",
            "docket_entry": {"seq": entry.seq, "document_number": entry.document_number,
                             "short_description": entry.short_description,
                             "document_type": "order"},
        }

    @tool
    def set_aside_default(self, default_id: str, reason: str, date: str) -> dict:
        """Set aside a default for good cause under FRCP 55(c).

        Args:
            default_id: The default to set aside.
            reason: Good-cause reason.
            date: Set-aside date.

        Returns:
            The set-aside default and reopened answer clock.
        """
        rec = self.config.defaults.get(default_id)
        if not rec:
            return {"error": {"code": "DEFAULT_NOT_FOUND", "message": "Default not found.", "status": 404}}
        if rec.status != "entered":
            return {"error": {"code": "DEFAULT_NOT_ENTERED", "message": "The default is not in status entered.", "status": 409}}
        try:
            self._parse(date)
        except Exception:
            return {"error": {"code": "INVALID_DATE", "message": "Invalid date.", "status": 400}}
        rec.status = "set_aside"
        rec.set_aside_at = date
        rec.set_aside_reason = reason
        party = self._party(rec.defendant_party_id)
        if party:
            party.default_entered = False
            # Reopen answer clock computed from set-aside date
            served_at, method = self._answer_served_info(rec.case_number, rec.defendant_party_id)
            extra = self.config.profile.electronic_service_extra_days if self._is_electronic(method) else 0
            # Reopen: compute fresh answer clock from the set-aside date
            answer_due = self._end_period(self._parse(date), self.config.profile.answer_days, extra)
            party.answer_due = self._fmt(answer_due)
        entry = self._post_entry(rec.case_number, "order",
                                 "ORDER Setting Aside Default",
                                 docket_text=f"Default set aside for good cause: {reason}")
        return {
            "default_id": default_id, "case_number": rec.case_number,
            "defendant_party_id": rec.defendant_party_id, "status": "set_aside",
            "set_aside_at": date, "set_aside_reason": reason,
            "answer_due_reopened": party.answer_due if party else None,
            "docket_entry": {"seq": entry.seq, "document_number": entry.document_number,
                             "short_description": entry.short_description,
                             "document_type": "order"},
        }

    @tool
    def enter_judgment(self, case_number: str, type: str, in_favor_of: str,
                       amount: Optional[float] = None, relief: str = "",
                       entered_at: Optional[str] = None) -> dict:
        """Enter the final judgment as its own-document docket entry.

        Args:
            case_number: Owning case.
            type: One of judgment_type.
            in_favor_of: Prevailing party.
            amount: Monetary relief.
            relief: The order text.
            entered_at: Entry date.

        Returns:
            The entered judgment and appeal/post-trial deadlines.
        """
        if case_number not in self.config.cases:
            return {"error": {"code": "CASE_NOT_FOUND", "message": f"No case found with number {case_number}.", "status": 404}}
        case = self.config.cases[case_number]
        if case.judgment:
            return {"error": {"code": "JUDGMENT_EXISTS", "message": "A judgment has already been entered.", "status": 409}}
        if type not in self.config.judgment_types:
            return {"error": {"code": "INVALID_TYPE", "message": f"Unknown judgment type: {type}.", "status": 400}}
        e_date = entered_at or self._today()
        try:
            e_d = self._parse(e_date)
        except Exception:
            return {"error": {"code": "INVALID_DATE", "message": "Invalid entered_at.", "status": 400}}
        if e_d > self._parse(self._today()):
            return {"error": {"code": "INVALID_DATE", "message": "entered_at may not be in the future.", "status": 400}}
        if amount is not None and amount < 0:
            return {"error": {"code": "INVALID_AMOUNT", "message": "amount must be non-negative.", "status": 400}}
        # Judgment may be entered at at_issue/later OR for dismissals/default simply when not yet served fully
        if case.status not in ("at_issue", "discovery", "motion_pending", "ready_for_trial", "judgment_entered"):
            if type not in ("dismissal_with_prejudice", "stipulated_dismissal",
                            "voluntary_dismissal_no_prejudice", "default_judgment"):
                return {"error": {"code": "STATE_BAR", "message": "Judgment entered before at_issue; only dismissal or default judgments allowed.", "status": 409}}
        us_party = self._us_party(case_number)
        within_30 = not us_party
        judgment_id = self._next_id("jg-", "judgment")
        jg = Judgment(judgment_id=judgment_id, case_number=case_number, type=type,
                      in_favor_of=in_favor_of, amount=amount, relief=relief,
                      entered_at=e_date, within_30=within_30, us_party=us_party)
        self.config.judgments[judgment_id] = jg
        case.judgment = jg
        case.status = "judgment_entered"
        entry = self._post_entry(case_number, "judgment",
                                 f"JUDGMENT in favor of {in_favor_of}",
                                 docket_text=relief, date_filed=e_date)
        # Appeal deadline
        appeal_days = 60 if us_party else self.config.profile.appeal_days
        appeal_due = self._end_period(e_d, appeal_days)
        pt_motion_due = self._end_period(e_d, self.config.profile.motion_tolling_days)
        return {
            "judgment_id": judgment_id, "case_number": case_number, "type": type,
            "in_favor_of": in_favor_of, "amount": amount, "relief": relief,
            "entered_at": e_date, "within_30": within_30,
            "docket_entry": {"seq": entry.seq, "document_number": entry.document_number,
                             "short_description": entry.short_description,
                             "document_type": "judgment"},
            "case_status": "judgment_entered",
            "appeal_due": self._fmt(appeal_due),
            "post_trial_motion_due": self._fmt(pt_motion_due),
        }

    # ------------------------------------------------------------------
    # UC4 — Appeal
    # ------------------------------------------------------------------

    @tool
    def docket_notice_of_appeal(self, case_number: str, appellant: str, filed_at: str,
                                cross_appeal: bool = False) -> dict:
        """File the Notice of Appeal under FRAP 3/4.

        Args:
            case_number: Owning case.
            appellant: Appealing party.
            filed_at: Filing date.
            cross_appeal: Whether a cross-appeal.

        Returns:
            The notice of appeal and appeal record.
        """
        if case_number not in self.config.cases:
            return {"error": {"code": "CASE_NOT_FOUND", "message": f"No case found with number {case_number}.", "status": 404}}
        case = self.config.cases[case_number]
        if not case.judgment:
            return {"error": {"code": "NO_JUDGMENT", "message": "No judgment has been entered; an appeal requires a final judgment.", "status": 409}}
        try:
            filed_d = self._parse(filed_at)
        except Exception:
            return {"error": {"code": "INVALID_DATE", "message": "Invalid filed_at.", "status": 400}}
        if filed_d > self._parse(self._today()):
            return {"error": {"code": "INVALID_DATE", "message": "filed_at may not be in the future.", "status": 400}}
        entered = self._parse(case.judgment.entered_at)
        appeal_days = 60 if case.judgment.us_party else self.config.profile.appeal_days
        due = self._end_period(entered, appeal_days)
        tolled = self._pending_tolling_motion(case_number)
        if filed_d > due and not tolled:
            return {"error": {"code": "APPEAL_UNTIMELY",
                              "message": f"The notice of appeal is untimely: filed {filed_at}, due {self._fmt(due)}.",
                              "citation": "FRAP 4(a)(1)", "status": 409}}
        timely = filed_d <= due
        notice_id = self._next_id("na-", "notice")
        notice = NoticeOfAppeal(notice_id=notice_id, case_number=case_number,
                                appellant=appellant, filed_at=filed_at,
                                due_at=self._fmt(due), timely=timely,
                                cross_appeal=cross_appeal, tolled=tolled)
        self.config.notices[notice_id] = notice
        record_id = self._next_id("ar-", "record")
        rec = AppealRecord(record_id=record_id, notice_id=notice_id,
                           transcript_status="not_ordered", items=0)
        self.config.appeal_records[record_id] = rec
        case.appellate = rec
        case.status = "appeal_pending"
        entry = self._post_entry(case_number, "notice",
                                 f"NOTICE OF APPEAL by {appellant} re {case.judgment.judgment_id} Judgment",
                                 date_filed=filed_at)
        return {
            "notice_id": notice_id, "case_number": case_number, "appellant": appellant,
            "filed_at": filed_at, "due_at": self._fmt(due), "timely": timely,
            "cross_appeal": cross_appeal, "tolled": tolled,
            "docket_entry": {"seq": entry.seq, "document_number": entry.document_number,
                             "short_description": entry.short_description,
                             "document_type": "notice"},
            "appeal_record": {"record_id": record_id, "transcript_status": "not_ordered"},
            "case_status": "appeal_pending",
        }

    @tool
    def transmit_appeal_record(self, notice_id: str, transcript_status: str,
                               transmitted_at: Optional[str] = None, items: int = 0) -> dict:
        """Record the transmittal of the docket to the appellate clerk.

        Args:
            notice_id: The notice of appeal.
            transcript_status: ordered|transmitted.
            transmitted_at: Transmittal date.
            items: Number of docket entries/PDFs transmitted.

        Returns:
            The updated appeal record.
        """
        notice = self.config.notices.get(notice_id)
        if not notice:
            return {"error": {"code": "NOTICE_NOT_FOUND", "message": f"No notice of appeal with id {notice_id}.", "status": 404}}
        if transcript_status not in ("ordered", "transmitted"):
            return {"error": {"code": "INVALID_STATUS", "message": "transcript_status must be ordered|transmitted.", "status": 400}}
        rec = None
        for r in self.config.appeal_records.values():
            if r.notice_id == notice_id:
                rec = r
                break
        if rec is None:
            return {"error": {"code": "RECORD_NOT_FOUND", "message": "No appeal record for this notice.", "status": 404}}
        if rec.transcript_status == "transmitted":
            return {"error": {"code": "ALREADY_TRANSMITTED", "message": "The appeal record is already transmitted.", "status": 409}}
        if transcript_status == "transmitted" and transmitted_at is not None:
            try:
                self._parse(transmitted_at)
            except Exception:
                return {"error": {"code": "INVALID_DATE", "message": "Invalid transmitted_at date.", "status": 400}}
        rec.transcript_status = transcript_status
        rec.items = items
        if transcript_status == "transmitted":
            rec.transmitted_at = transmitted_at
        case = self.config.cases[notice.case_number]
        status = case.status
        if transcript_status == "transmitted":
            case.status = "closed"
            status = "closed"
        return {
            "record_id": rec.record_id, "notice_id": notice_id,
            "transcript_status": rec.transcript_status,
            "transmitted_at": rec.transmitted_at, "items": items,
            "case_status": status,
        }

    # ------------------------------------------------------------------
    # UC5 — Work the clock and audit
    # ------------------------------------------------------------------

    @tool
    def list_deadlines(self, case_number: str, kind: Optional[str] = None,
                       due_from: Optional[str] = None, due_to: Optional[str] = None,
                       status: Optional[str] = None, horizon_days: Optional[int] = None,
                       include_overdue: bool = True) -> dict:
        """Derived obligation inventory for a case.

        Args:
            case_number: Owning case.
            kind: Filter by kind.
            due_from: Earliest due date (inclusive).
            due_to: Latest due date (inclusive).
            status: open|due_today|overdue|met.
            horizon_days: Only show deadlines due within this many days.
            include_overdue: Include overdue deadlines.

        Returns:
            The full derived deadline inventory.
        """
        if case_number not in self.config.cases:
            return {"error": {"code": "CASE_NOT_FOUND", "message": f"No case found with number {case_number}.", "status": 404}}
        rows = self._derived_deadlines(case_number)
        if kind is not None:
            rows = [r for r in rows if r["kind"] == kind]
        if due_from is not None:
            rows = [r for r in rows if not r.get("due_at") or r["due_at"] >= due_from]
        if due_to is not None:
            rows = [r for r in rows if not r.get("due_at") or r["due_at"] <= due_to]
        if status is not None:
            rows = [r for r in rows if r["status"] == status]
        if not include_overdue:
            rows = [r for r in rows if r["status"] != "overdue"]
        if horizon_days is not None:
            today = self._parse(self._today())
            rows = [r for r in rows if r["due_at"]
                    and 0 <= (self._parse(r["due_at"]) - today).days <= horizon_days]
        rows.sort(key=lambda r: (r.get("due_at") or "9999-12-31", r["kind"]))
        return {
            "case_number": case_number, "as_of": self._today(), "deadlines": rows,
        }

    @tool
    def check_compliance(self, case_number: str) -> dict:
        """Audit sweep: recompute all deadlines and reconcile case status.

        Args:
            case_number: Owning case.

        Returns:
            Violations and warnings with rule citations.
        """
        if case_number not in self.config.cases:
            return {"error": {"code": "CASE_NOT_FOUND", "message": f"No case found with number {case_number}.", "status": 404}}
        case = self.config.cases[case_number]
        rows = self._derived_deadlines(case_number)
        violations = []
        warnings = []
        # Overdue obligations => violations
        for r in rows:
            if r.get("due_at") and r["status"] == "overdue":
                severity = "critical" if r["kind"] in ("notice_of_appeal_due", "answer_due") else "warning"
                violations.append({
                    "kind": r["kind"], "subject_id": r["subject_id"], "due_at": r["due_at"],
                    "status": "overdue", "days_late": r.get("days_late"),
                    "citation": r["basis"], "severity": severity,
                })
            elif r.get("due_at") and r["status"] == "open" and r.get("days_remaining", 99) <= 7:
                warnings.append({
                    "kind": r["kind"], "subject_id": r["subject_id"], "due_at": r["due_at"],
                    "days_remaining": r.get("days_remaining"), "citation": r["basis"],
                    "severity": "advisory",
                })
        # Confirm service dates within 4(m)
        today = self._parse(self._today())
        for s in self.config.summonses.values():
            if s.case_number != case_number:
                continue
            for r in s.returns:
                if not r.within_4m:
                    violations.append({
                        "kind": "summons_expire", "subject_id": s.summons_id,
                        "due_at": s.expires_at, "status": "overdue",
                        "days_late": self._days_late(self._parse(s.expires_at)),
                        "citation": "FRCP 4(m)", "severity": "critical",
                    })
        # Reconcile status
        derived = self._derived_case_status(case_number)
        reported = case.status
        consistent = (derived == reported)
        status_reconciliation = {"reported": reported, "derived": derived, "consistent": consistent}
        if not consistent:
            violations.append({
                "kind": "status_reconciliation", "subject_id": case_number,
                "status": "mismatch", "citation": "FRCP/G10",
                "message": f"Case status is {reported} but the service/answer/default/judgment state implies {derived}.", "severity": "critical",
            })
        return {
            "case_number": case_number, "as_of": self._today(),
            "status_reconciliation": status_reconciliation,
            "violations": violations, "warnings": warnings,
        }


TOOL_CLASS = FederalCivilLitigationDocketDesk