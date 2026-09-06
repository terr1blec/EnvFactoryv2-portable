"""CaseFlow — Salesforce Service Cloud help-desk environment.

The environment reproduces the Salesforce Service Cloud object model and REST
APIs over 14 simulated days of 1-hour ticks: cases, case comments, email
messages, queues, business hours, entitlement processes with SLA milestones,
service contracts, entitlements, and a knowledge base.
"""

import random
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Module constants
# ---------------------------------------------------------------------------

WEEKDAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
SIM_START_DATE = date(2026, 6, 1)
UNCHANGED = "__UNCHANGED__"

FEED_SUBJECTS = [
    ("Cannot log in to account", "User is unable to sign in after a password change."),
    ("Billing discrepancy on latest invoice", "Invoice shows a charge the customer does not recognize."),
    ("API rate limit errors", "Calls are failing with 429 rate limit responses."),
    ("VPN connectivity issues", "Remote user cannot establish a VPN session."),
    ("Data export request", "Customer requests a full export of their data."),
    ("License activation failure", "Product license will not activate after install."),
    ("Duplicate invoice generated", "Two invoices were generated for the same period."),
    ("SSO integration not working", "Single sign-on handshake fails during login."),
    ("Performance degradation reported", "Application response times are slow in the afternoon."),
    ("Hardware RMA request", "Customer wants to return a defective hardware unit."),
    ("Feature request: bulk actions", "Customer asks for bulk edit capabilities."),
    ("Question about renewal pricing", "Customer asks about next year's pricing."),
]


def _parse_time(s: str) -> datetime:
    """Parse an ISO-8601 timestamp (with optional trailing Z) into a naive datetime."""
    return datetime.fromisoformat(s.replace("Z", ""))


def _fmt(dt: datetime) -> str:
    """Format a datetime as the simulation's ISO-8601 string."""
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _to_minutes(hhmm: Optional[str]) -> Optional[int]:
    """Convert an HH:MM string into minutes past midnight."""
    if not hhmm:
        return None
    parts = hhmm.split(":")
    hour = int(parts[0])
    minute = int(parts[1]) if len(parts) > 1 else 0
    return hour * 60 + minute


def _day_interval(bh, day_name: str):
    """Return (start_min, end_min) for a business-hours day, or None if closed."""
    start_s = getattr(bh, day_name + "_start", None)
    end_s = getattr(bh, day_name + "_end", None)
    if not start_s or not end_s:
        return None
    start = _to_minutes(start_s)
    end = _to_minutes(end_s)
    if start is None or end is None:
        return None
    # 00:00-00:00 means closed that day; 00:00-24:00 means open all day.
    if start == 0 and end == 0:
        return None
    return (start, end)


def _is_open_at(bh, dt: datetime) -> bool:
    interval = _day_interval(bh, WEEKDAY_NAMES[dt.weekday()])
    if interval is None:
        return False
    start, end = interval
    cur = dt.hour * 60 + dt.minute
    return start <= cur < end


def _add_business_minutes(bh, start_dt: datetime, minutes: int) -> datetime:
    """Advance start_dt by `minutes` of business time (pausing outside hours)."""
    if bh is None or minutes <= 0:
        return start_dt
    dt = start_dt
    remaining = minutes
    while remaining > 0:
        interval = _day_interval(bh, WEEKDAY_NAMES[dt.weekday()])
        if interval is None:
            dt = (dt.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1))
            continue
        start_min, end_min = interval
        cur = dt.hour * 60 + dt.minute
        if cur < start_min:
            dt = dt.replace(hour=start_min // 60, minute=start_min % 60, second=0, microsecond=0)
            continue
        if cur >= end_min:
            dt = (dt.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1))
            continue
        if end_min == 1440:
            remaining_today = 1440 - cur
        else:
            remaining_today = end_min - cur
        if remaining <= remaining_today:
            return dt + timedelta(minutes=remaining)
        remaining -= remaining_today
        dt = (dt.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1))
    return dt


def _business_minutes_between(bh, start_dt: datetime, end_dt: datetime) -> int:
    """Count business minutes between two datetimes using the given business hours."""
    if bh is None or end_dt <= start_dt:
        return 0
    total = 0.0
    dt = start_dt
    while dt < end_dt:
        interval = _day_interval(bh, WEEKDAY_NAMES[dt.weekday()])
        cur = dt.hour * 60 + dt.minute
        if interval is None:
            dt = (dt.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1))
            continue
        start_min, end_min = interval
        if cur < start_min:
            dt = dt.replace(hour=start_min // 60, minute=start_min % 60, second=0, microsecond=0)
            continue
        if cur >= end_min:
            dt = (dt.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1))
            continue
        if end_min == 1440:
            seg_end = dt.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        else:
            seg_end = dt.replace(hour=end_min // 60, minute=end_min % 60, second=0, microsecond=0)
        if seg_end >= end_dt:
            total += (end_dt - dt).total_seconds() / 60.0
            break
        total += (seg_end - dt).total_seconds() / 60.0
        dt = seg_end
    return int(round(total))


def _add_months(d: date, months: int) -> date:
    """Add a number of months to a date, clamping the day-of-month."""
    month_index = d.month - 1 + months
    year = d.year + month_index // 12
    month = month_index % 12 + 1
    days_in_month = [
        31,
        29 if (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)) else 28,
        31, 30, 31, 30, 31, 31, 30, 31, 30, 31,
    ]
    day = min(d.day, days_in_month[month - 1])
    return date(year, month, day)


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class User(BaseModel):
    """A support team user."""
    user_id: str = Field(..., description="Primary key, prefix usr_.")
    name: str = Field(..., description="Display name of the user.")
    email: str = Field(..., description="Email address of the user.")
    manager_id: Optional[str] = Field(default=None, description="FK to User; nullable.")


class Account(BaseModel):
    """A customer account (reused from DealFlow)."""
    account_id: str = Field(..., description="Primary key, prefix acc_.")
    name: str = Field(..., description="Account name.")


class Contact(BaseModel):
    """A contact belonging to an account (reused from DealFlow)."""
    contact_id: str = Field(..., description="Primary key, prefix con_.")
    account_id: str = Field(..., description="FK to Account.")
    email: str = Field(..., description="Contact email address.")


class Product2(BaseModel):
    """A product in the catalog (reused from DealFlow)."""
    product2_id: str = Field(..., description="Primary key, prefix prd_.")
    name: str = Field(..., description="Product name.")


class Pricebook2(BaseModel):
    """A pricebook (reused from DealFlow)."""
    pricebook2_id: str = Field(..., description="Primary key, prefix pb_.")
    name: str = Field(..., description="Pricebook name.")


class Case(BaseModel):
    """A customer support case."""
    case_id: str = Field(..., description="Primary key, prefix cas_.")
    case_number: str = Field(..., description="Read-only auto-assigned case number (0000NNNN).")
    account_id: Optional[str] = Field(default=None, description="FK to Account; nullable.")
    contact_id: Optional[str] = Field(default=None, description="FK to Contact; must belong to account.")
    owner_id: Optional[str] = Field(default=None, description="FK to User or Queue; defaults to Unassigned queue.")
    entitlement_id: Optional[str] = Field(default=None, description="FK to Entitlement; nullable.")
    business_hours_id: Optional[str] = Field(default=None, description="FK to BusinessHours; nullable.")
    subject: str = Field(..., description="Brief title of the issue (1-255 characters).")
    description: Optional[str] = Field(default=None, description="Detailed issue description.")
    status: str = Field(default="New", description="Picklist: New, Working, Escalated, Closed.")
    priority: str = Field(default="Medium", description="Picklist: High, Medium, Low.")
    origin: str = Field(default="Web", description="Picklist: Web, Phone, Email, Chat, Social, In Person.")
    type: str = Field(default="Question", description="Picklist: Question, Problem, Feature Request, Other.")
    reason: Optional[str] = Field(default=None, description="Reason the case was created.")
    is_escalated: bool = Field(default=False, description="Whether the case has been escalated.")
    is_closed: bool = Field(default=False, description="Read-only; true iff status is Closed.")
    sla_start_date: Optional[str] = Field(default=None, description="ISO 8601 SLA start date.")
    sla_exit_date: Optional[str] = Field(default=None, description="ISO 8601 SLA exit date.")
    stopped: bool = Field(default=False, description="Whether the entitlement process is stopped.")
    stopped_since: Optional[str] = Field(default=None, description="ISO 8601 stop timestamp.")
    csat_score: Optional[int] = Field(default=None, ge=1, le=5, description="Customer satisfaction score (1-5).")
    created_at: str = Field(..., description="ISO 8601 CreatedDate; immutable.")
    closed_at: Optional[str] = Field(default=None, description="ISO 8601 ClosedDate; set on first close.")
    last_activity_at: Optional[str] = Field(default=None, description="ISO 8601 last activity timestamp (simulation).")
    escalated_at: Optional[str] = Field(default=None, description="ISO 8601 escalation timestamp (simulation).")
    escalation_response_spawned: bool = Field(default=False, description="Whether an Escalation Response milestone was spawned.")


class CaseComment(BaseModel):
    """A comment attached to a case."""
    case_comment_id: str = Field(..., description="Primary key, prefix ccm_.")
    parent_id: str = Field(..., description="FK to Case.")
    comment_body: str = Field(..., description="Text content of the comment.")
    is_published: bool = Field(default=False, description="Whether the comment is visible on the portal.")
    created_by_id: Optional[str] = Field(default=None, description="Read-only FK to User who created the comment.")
    created_at: str = Field(..., description="ISO 8601 CreatedDate; immutable.")


class EmailMessage(BaseModel):
    """An email message attached to a case."""
    email_message_id: str = Field(..., description="Primary key, prefix eml_.")
    parent_id: str = Field(..., description="FK to Case.")
    subject: str = Field(..., description="Subject of the email.")
    text_body: str = Field(..., description="Body text of the email.")
    incoming: bool = Field(default=False, description="Whether the email is inbound.")
    from_address: Optional[str] = Field(default=None, description="Sender email address.")
    to_address: Optional[str] = Field(default=None, description="Recipient email address.")
    message_date: Optional[str] = Field(default=None, description="ISO 8601 message datetime.")
    created_at: str = Field(..., description="ISO 8601 CreatedDate; immutable.")


class Queue(BaseModel):
    """A Salesforce queue (a Group with Type='Queue')."""
    queue_id: str = Field(..., description="Primary key, prefix que_.")
    name: str = Field(..., description="Unique display name (1-80 characters).")
    developer_name: str = Field(..., description="Unique API name.")
    type: str = Field(default="Queue", description="Fixed value Queue.")
    member_ids: List[str] = Field(default_factory=list, description="Member User IDs.")
    created_at: str = Field(..., description="ISO 8601 CreatedDate; immutable.")


class BusinessHours(BaseModel):
    """Business hours used by SLA calculations."""
    business_hours_id: str = Field(..., description="Primary key, prefix bh_.")
    name: str = Field(..., description="Required name.")
    is_active: bool = Field(default=True, description="Whether these business hours are active.")
    is_default: bool = Field(default=False, description="Whether these are the org default business hours.")
    time_zone_sid_key: str = Field(default="America/New_York", description="Timezone.")
    monday_start: Optional[str] = Field(default="09:00", description="Monday open time (HH:MM).")
    monday_end: Optional[str] = Field(default="17:00", description="Monday close time (HH:MM).")
    tuesday_start: Optional[str] = Field(default="09:00", description="Tuesday open time (HH:MM).")
    tuesday_end: Optional[str] = Field(default="17:00", description="Tuesday close time (HH:MM).")
    wednesday_start: Optional[str] = Field(default="09:00", description="Wednesday open time (HH:MM).")
    wednesday_end: Optional[str] = Field(default="17:00", description="Wednesday close time (HH:MM).")
    thursday_start: Optional[str] = Field(default="09:00", description="Thursday open time (HH:MM).")
    thursday_end: Optional[str] = Field(default="17:00", description="Thursday close time (HH:MM).")
    friday_start: Optional[str] = Field(default="09:00", description="Friday open time (HH:MM).")
    friday_end: Optional[str] = Field(default="17:00", description="Friday close time (HH:MM).")
    saturday_start: Optional[str] = Field(default=None, description="Saturday open time; null means closed.")
    saturday_end: Optional[str] = Field(default=None, description="Saturday close time; null means closed.")
    sunday_start: Optional[str] = Field(default=None, description="Sunday open time; null means closed.")
    sunday_end: Optional[str] = Field(default=None, description="Sunday close time; null means closed.")


class MilestoneType(BaseModel):
    """A milestone type (a step in a customer support process)."""
    milestone_type_id: str = Field(..., description="Primary key, prefix mty_.")
    name: str = Field(..., description="Unique name (1-80 characters).")
    description: str = Field(default="", description="Description (max 255 characters).")
    recurrence_type: str = Field(default="None", description="Picklist: None, Independent, Sequential.")


class EntitlementProcessMilestone(BaseModel):
    """A milestone row on an entitlement process."""
    entitlement_process_milestone_id: str = Field(..., description="Primary key, prefix epm_.")
    milestone_type_id: str = Field(..., description="FK to MilestoneType.")
    target_response_in_mins: int = Field(..., ge=0, description="Business minutes allowed to complete the milestone.")
    start_time: str = Field(default="Record Created", description="Picklist: Record Created or Entitlement Process Start.")
    order: int = Field(..., ge=1, description="Order of the milestone within the process.")
    business_hours_id: Optional[str] = Field(default=None, description="Nullable FK to BusinessHours; overrides process hours.")
    criteria: Dict[str, object] = Field(default_factory=dict, description="Record criteria the case must match.")
    warning_trigger_mins: Optional[int] = Field(default=None, ge=0, description="Business minutes before expiry at which a warning fires.")
    violation_trigger_mins: int = Field(default=0, ge=0, description="Minutes past target after which a violation is recorded.")


class EntitlementProcess(BaseModel):
    """An entitlement process (SlaProcess)."""
    entitlement_process_id: str = Field(..., description="Primary key, prefix sla_.")
    name: str = Field(..., description="Required name.")
    description: str = Field(default="", description="Description (max 32,000 characters).")
    is_active: bool = Field(default=False, description="Whether the process is active.")
    sobject_type: str = Field(default="Case", description="Fixed to Case in this environment.")
    business_hours_id: Optional[str] = Field(default=None, description="FK to BusinessHours.")
    entry_criteria: Dict[str, object] = Field(default_factory=dict, description="Hidden criteria for records to enter the process.")
    exit_criteria: Dict[str, object] = Field(default_factory=lambda: {"status": "Closed"}, description="Hidden criteria for records to exit the process.")
    milestones: List[EntitlementProcessMilestone] = Field(default_factory=list, description="Ordered related-list milestones.")
    created_at: str = Field(..., description="ISO 8601 CreatedDate; immutable.")


class Entitlement(BaseModel):
    """The customer support an account is eligible to receive."""
    entitlement_id: str = Field(..., description="Primary key, prefix ent_.")
    name: str = Field(..., description="Required name.")
    account_id: str = Field(..., description="Required FK to Account.")
    service_contract_id: Optional[str] = Field(default=None, description="Nullable FK to ServiceContract.")
    contract_line_item_id: Optional[str] = Field(default=None, description="Nullable FK to ContractLineItem.")
    asset_id: Optional[str] = Field(default=None, description="Nullable asset identifier.")
    entitlement_process_id: Optional[str] = Field(default=None, description="Nullable FK to EntitlementProcess.")
    business_hours_id: Optional[str] = Field(default=None, description="Nullable FK to BusinessHours.")
    type: Optional[str] = Field(default=None, description="Type or account classification.")
    start_date: str = Field(..., description="Start date (YYYY-MM-DD).")
    end_date: str = Field(..., description="End date (YYYY-MM-DD); must be >= start_date.")
    is_per_incident: bool = Field(default=False, description="Whether the entitlement supports a specific number of cases.")
    cases_per_entitlement: Optional[int] = Field(default=None, ge=0, description="Total cases supported when per-incident.")
    remaining_cases: Optional[int] = Field(default=None, ge=0, description="Read-only computed remaining cases.")
    status: str = Field(default="Active", description="Read-only: Active, Inactive, or Expired.")
    created_at: str = Field(..., description="ISO 8601 CreatedDate; immutable.")


class ServiceContract(BaseModel):
    """A customer support agreement."""
    service_contract_id: str = Field(..., description="Primary key, prefix sco_.")
    contract_number: str = Field(..., description="Read-only auto-assigned contract number (SC-0001).")
    name: str = Field(..., description="Required name.")
    account_id: str = Field(..., description="Required FK to Account.")
    status: str = Field(default="Draft", description="Picklist: Draft, In Approval Process, Activated, Expired.")
    start_date: str = Field(..., description="Start date (YYYY-MM-DD).")
    end_date: str = Field(..., description="End date (YYYY-MM-DD); computed from term when omitted.")
    term: int = Field(..., ge=1, description="Length in months.")
    activation_date: Optional[str] = Field(default=None, description="ISO 8601 activation datetime.")
    pricebook2_id: Optional[str] = Field(default=None, description="Nullable FK to Pricebook2.")
    special_terms: str = Field(default="", description="Special terms (max 32,000 characters).")
    parent_service_contract_id: Optional[str] = Field(default=None, description="Nullable FK to ServiceContract.")
    description: str = Field(default="", description="Description (max 32,000 characters).")
    created_at: str = Field(..., description="ISO 8601 CreatedDate; immutable.")


class ContractLineItem(BaseModel):
    """A product covered by a service contract."""
    contract_line_item_id: str = Field(..., description="Primary key, prefix cli_.")
    service_contract_id: str = Field(..., description="FK to ServiceContract.")
    product2_id: str = Field(..., description="FK to Product2.")
    quantity: int = Field(..., ge=0, description="Quantity covered.")
    unit_price: float = Field(..., ge=0, description="Price per unit.")
    description: str = Field(default="", description="Optional line item description.")


class CaseMilestone(BaseModel):
    """A runtime SLA milestone on a case."""
    case_milestone_id: str = Field(..., description="Primary key, prefix cms_.")
    case_id: str = Field(..., description="FK to Case.")
    milestone_type_id: str = Field(..., description="FK to MilestoneType.")
    start_date: str = Field(..., description="ISO 8601 start datetime.")
    target_date: str = Field(..., description="ISO 8601 target datetime (computed in business hours).")
    completion_date: Optional[str] = Field(default=None, description="ISO 8601 completion datetime.")
    is_completed: bool = Field(default=False, description="Whether the milestone is completed.")
    is_violated: bool = Field(default=False, description="Whether the milestone is violated.")
    target_response_in_mins: int = Field(default=0, ge=0, description="Target duration in business minutes.")
    time_remaining_in_mins: int = Field(default=0, ge=0, description="Business minutes remaining.")
    elapsed_time_in_mins: int = Field(default=0, ge=0, description="Elapsed business minutes.")
    business_hours_id: Optional[str] = Field(default=None, description="FK to BusinessHours used for the timer.")
    warning_trigger_mins: Optional[int] = Field(default=None, ge=0, description="Warning threshold in business minutes.")
    warning_emitted: bool = Field(default=False, description="Whether a warning event has been emitted.")
    paused_business_minutes: int = Field(default=0, ge=0, description="Business minutes paused while stopped.")


class KnowledgeArticle(BaseModel):
    """A knowledge base article."""
    knowledge_article_id: str = Field(..., description="Primary key, prefix ka_.")
    article_number: str = Field(..., description="Read-only auto-assigned article number.")
    title: str = Field(..., description="Required title.")
    summary: str = Field(..., description="Required summary.")
    url_name: str = Field(..., description="Required unique URL slug.")
    publish_status: str = Field(default="Draft", description="Draft -> Online -> Archived -> Draft.")
    language: str = Field(default="en_US", description="Article language.")
    version_number: int = Field(default=1, ge=1, description="Increments on each publish.")
    body: str = Field(default="", description="Article content (max 32,000 characters).")
    is_visible_in_agent_desk: bool = Field(default=False, description="True only when publish_status is Online.")


class CaseFlowState(BaseModel):
    """Top-level scenario model holding the complete CaseFlow state."""
    current_time: str = Field(default="2026-06-01T09:00:00.000Z", description="Simulation clock.")
    tick: int = Field(default=0, ge=0, description="Number of 1-hour ticks advanced.")
    case_seq: int = Field(default=0, ge=0, description="Case id sequence counter.")
    comment_seq: int = Field(default=0, ge=0, description="Comment id sequence counter.")
    email_seq: int = Field(default=0, ge=0, description="Email id sequence counter.")
    queue_seq: int = Field(default=0, ge=0, description="Queue id sequence counter.")
    bh_seq: int = Field(default=0, ge=0, description="Business hours id sequence counter.")
    mty_seq: int = Field(default=0, ge=0, description="Milestone type id sequence counter.")
    sla_seq: int = Field(default=0, ge=0, description="Entitlement process id sequence counter.")
    epm_seq: int = Field(default=0, ge=0, description="Entitlement process milestone id sequence counter.")
    ent_seq: int = Field(default=0, ge=0, description="Entitlement id sequence counter.")
    sco_seq: int = Field(default=0, ge=0, description="Service contract id sequence counter.")
    cli_seq: int = Field(default=0, ge=0, description="Contract line item id sequence counter.")
    cms_seq: int = Field(default=0, ge=0, description="Case milestone id sequence counter.")
    ka_seq: int = Field(default=0, ge=0, description="Knowledge article id sequence counter.")
    article_seq: int = Field(default=0, ge=0, description="Knowledge article number sequence counter.")
    users: Dict[str, User] = Field(default_factory=dict, description="Support team users.")
    accounts: Dict[str, Account] = Field(default_factory=dict, description="Customer accounts.")
    contacts: Dict[str, Contact] = Field(default_factory=dict, description="Account contacts.")
    products: Dict[str, Product2] = Field(default_factory=dict, description="Product catalog.")
    pricebooks: Dict[str, Pricebook2] = Field(default_factory=dict, description="Pricebooks.")
    queues: Dict[str, Queue] = Field(default_factory=dict, description="Queues.")
    business_hours: Dict[str, BusinessHours] = Field(default_factory=dict, description="Business hours records.")
    milestone_types: Dict[str, MilestoneType] = Field(default_factory=dict, description="Milestone types.")
    entitlement_processes: Dict[str, EntitlementProcess] = Field(default_factory=dict, description="Entitlement processes.")
    entitlements: Dict[str, Entitlement] = Field(default_factory=dict, description="Entitlements.")
    service_contracts: Dict[str, ServiceContract] = Field(default_factory=dict, description="Service contracts.")
    contract_line_items: Dict[str, ContractLineItem] = Field(default_factory=dict, description="Contract line items.")
    cases: Dict[str, Case] = Field(default_factory=dict, description="Cases.")
    case_comments: Dict[str, CaseComment] = Field(default_factory=dict, description="Case comments.")
    email_messages: Dict[str, EmailMessage] = Field(default_factory=dict, description="Email messages.")
    case_milestones: Dict[str, CaseMilestone] = Field(default_factory=dict, description="Case milestones.")
    knowledge_articles: Dict[str, KnowledgeArticle] = Field(default_factory=dict, description="Knowledge articles.")


DATABASE_SCHEMA = [
    User,
    Account,
    Contact,
    Product2,
    Pricebook2,
    Case,
    CaseComment,
    EmailMessage,
    Queue,
    BusinessHours,
    MilestoneType,
    EntitlementProcess,
    EntitlementProcessMilestone,
    Entitlement,
    ServiceContract,
    ContractLineItem,
    CaseMilestone,
    KnowledgeArticle,
    CaseFlowState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class CaseFlow:
    """Salesforce Service Cloud help-desk environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CaseFlowState(**config)
        if not self.config.users:
            self._seed()

    # -- low-level helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_time(self.config.current_time)

    def _set_now(self, dt: datetime) -> None:
        self.config.current_time = _fmt(dt)

    def _fmt_now(self) -> str:
        return _fmt(self._now())

    def _next_id(self, prefix: str, seq_field: str) -> str:
        setattr(self.config, seq_field, getattr(self.config, seq_field) + 1)
        return f"{prefix}_{getattr(self.config, seq_field):04d}"

    def _error(self, code: str) -> None:
        raise ValueError(code)

    def _get_bh(self, bh_id: Optional[str]):
        if bh_id and bh_id in self.config.business_hours:
            return self.config.business_hours[bh_id]
        for bh in sorted(self.config.business_hours.values(), key=lambda b: b.business_hours_id):
            if bh.is_default:
                return bh
        if self.config.business_hours:
            return sorted(self.config.business_hours.values(), key=lambda b: b.business_hours_id)[0]
        return None

    def _default_bh_id(self) -> Optional[str]:
        for bh in sorted(self.config.business_hours.values(), key=lambda b: b.business_hours_id):
            if bh.is_default:
                return bh.business_hours_id
        if self.config.business_hours:
            return sorted(self.config.business_hours.values(), key=lambda b: b.business_hours_id)[0].business_hours_id
        return None

    # -- seed data -----------------------------------------------------------

    def _seed(self) -> None:
        seed_ts = "2026-06-01T09:00:00.000Z"
        act_ts = "2026-01-01T00:00:00.000Z"

        user_specs = [
            ("usr_manager", "Support Manager", "support.manager@caseflow.example", None),
            ("usr_t1_1", "Alex Rivera", "alex.rivera@caseflow.example", "usr_manager"),
            ("usr_t1_2", "Priya Patel", "priya.patel@caseflow.example", "usr_manager"),
            ("usr_t1_3", "Marcus Chen", "marcus.chen@caseflow.example", "usr_manager"),
            ("usr_t1_4", "Sofia Garcia", "sofia.garcia@caseflow.example", "usr_manager"),
            ("usr_t2_1", "Dana Kim", "dana.kim@caseflow.example", "usr_manager"),
            ("usr_t2_2", "Ethan Brooks", "ethan.brooks@caseflow.example", "usr_manager"),
            ("usr_kadmin", "Nadia Hassan", "nadia.hassan@caseflow.example", "usr_manager"),
        ]
        for uid, name, email, mgr in user_specs:
            self.config.users[uid] = User(user_id=uid, name=name, email=email, manager_id=mgr)

        account_specs = [
            ("acc_acme", "Acme Corp"),
            ("acc_globex", "Globex"),
            ("acc_initech", "Initech"),
            ("acc_umbrella", "Umbrella Corp"),
            ("acc_stark", "Stark Industries"),
            ("acc_wayne", "Wayne Enterprises"),
        ]
        for aid, name in account_specs:
            self.config.accounts[aid] = Account(account_id=aid, name=name)

        contact_specs = [
            ("con_acme_1", "acc_acme", "lois.lane@acme.example"),
            ("con_acme_2", "acc_acme", "clark.kent@acme.example"),
            ("con_globex_1", "acc_globex", "hank.scorpio@globex.example"),
            ("con_globex_2", "acc_globex", "mindy.simmons@globex.example"),
            ("con_initech_1", "acc_initech", "peter.gibbons@initech.example"),
            ("con_umbrella_1", "acc_umbrella", "alice.monroe@umbrella.example"),
            ("con_stark_1", "acc_stark", "pepper.potts@stark.example"),
            ("con_stark_2", "acc_stark", "tony.stark@stark.example"),
            ("con_wayne_1", "acc_wayne", "lucius.fox@wayne.example"),
            ("con_wayne_2", "acc_wayne", "barbara.gordon@wayne.example"),
        ]
        for cid, aid, email in contact_specs:
            self.config.contacts[cid] = Contact(contact_id=cid, account_id=aid, email=email)

        product_specs = [
            ("prd_cloud", "Cloud Platform"),
            ("prd_api", "API Gateway"),
            ("prd_crm", "CRM License"),
            ("prd_support", "Priority Support Add-on"),
            ("prd_data", "Data Export Service"),
            ("prd_hw", "Hardware Appliance"),
        ]
        for pid, name in product_specs:
            self.config.products[pid] = Product2(product2_id=pid, name=name)

        self.config.pricebooks["pb_std"] = Pricebook2(pricebook2_id="pb_std", name="Standard Price Book")
        self.config.pricebooks["pb_partner"] = Pricebook2(pricebook2_id="pb_partner", name="Partner Price Book")

        # Business hours
        self.config.business_hours["bh_24x7"] = BusinessHours(
            business_hours_id="bh_24x7", name="24x7", is_active=True, is_default=False,
            time_zone_sid_key="America/New_York",
            monday_start="00:00", monday_end="24:00",
            tuesday_start="00:00", tuesday_end="24:00",
            wednesday_start="00:00", wednesday_end="24:00",
            thursday_start="00:00", thursday_end="24:00",
            friday_start="00:00", friday_end="24:00",
            saturday_start="00:00", saturday_end="24:00",
            sunday_start="00:00", sunday_end="24:00",
        )
        self.config.business_hours["bh_standard"] = BusinessHours(
            business_hours_id="bh_standard", name="Standard Business Hours", is_active=True, is_default=True,
            time_zone_sid_key="America/New_York",
            monday_start="09:00", monday_end="17:00",
            tuesday_start="09:00", tuesday_end="17:00",
            wednesday_start="09:00", wednesday_end="17:00",
            thursday_start="09:00", thursday_end="17:00",
            friday_start="09:00", friday_end="17:00",
            saturday_start=None, saturday_end=None,
            sunday_start=None, sunday_end=None,
        )
        self.config.business_hours["bh_extended"] = BusinessHours(
            business_hours_id="bh_extended", name="Extended Support Hours", is_active=True, is_default=False,
            time_zone_sid_key="America/New_York",
            monday_start="08:00", monday_end="20:00",
            tuesday_start="08:00", tuesday_end="20:00",
            wednesday_start="08:00", wednesday_end="20:00",
            thursday_start="08:00", thursday_end="20:00",
            friday_start="08:00", friday_end="20:00",
            saturday_start="08:00", saturday_end="20:00",
            sunday_start=None, sunday_end=None,
        )

        # Milestone types
        mty_specs = [
            ("mty_first_response", "First Response"),
            ("mty_resolution", "Resolution"),
            ("mty_agent_assignment", "Agent Assignment"),
            ("mty_escalation_response", "Escalation Response"),
        ]
        for mid, name in mty_specs:
            self.config.milestone_types[mid] = MilestoneType(milestone_type_id=mid, name=name)

        # Queues
        queue_specs = [
            ("que_unassigned", "Unassigned", "Unassigned_Queue", []),
            ("que_triage", "Triage", "Triage_Queue", ["usr_t1_1", "usr_t1_2", "usr_t1_3", "usr_t1_4"]),
            ("que_tier1", "Tier-1 Support", "Tier1_Support_Queue", ["usr_t1_1", "usr_t1_2", "usr_t1_3", "usr_t1_4"]),
            ("que_tier2", "Tier-2 Support", "Tier2_Support_Queue", ["usr_t2_1", "usr_t2_2"]),
            ("que_escalations", "Escalations", "Escalations_Queue", ["usr_manager"]),
        ]
        for qid, name, dev, members in queue_specs:
            self.config.queues[qid] = Queue(
                queue_id=qid, name=name, developer_name=dev, type="Queue", member_ids=list(members), created_at=seed_ts,
            )

        # Entitlement processes
        self.config.entitlement_processes["sla_platinum"] = EntitlementProcess(
            entitlement_process_id="sla_platinum",
            name="Platinum Support Process",
            description="Platinum tier: 2-hour first response, 8-hour resolution, 24x7.",
            is_active=True,
            sobject_type="Case",
            business_hours_id="bh_24x7",
            entry_criteria={},
            exit_criteria={"status": "Closed"},
            milestones=[
                EntitlementProcessMilestone(
                    entitlement_process_milestone_id="epm_pl_fr",
                    milestone_type_id="mty_first_response",
                    target_response_in_mins=120,
                    start_time="Record Created",
                    order=1,
                    criteria={},
                    warning_trigger_mins=60,
                ),
                EntitlementProcessMilestone(
                    entitlement_process_milestone_id="epm_pl_res",
                    milestone_type_id="mty_resolution",
                    target_response_in_mins=480,
                    start_time="Record Created",
                    order=2,
                    criteria={},
                    warning_trigger_mins=60,
                ),
            ],
            created_at=seed_ts,
        )
        self.config.entitlement_processes["sla_gold"] = EntitlementProcess(
            entitlement_process_id="sla_gold",
            name="Gold Support Process",
            description="Gold tier: 4-hour first response; high priority resolved in 4 business hours, others in 16.",
            is_active=True,
            sobject_type="Case",
            business_hours_id="bh_standard",
            entry_criteria={},
            exit_criteria={"status": "Closed"},
            milestones=[
                EntitlementProcessMilestone(
                    entitlement_process_milestone_id="epm_go_fr",
                    milestone_type_id="mty_first_response",
                    target_response_in_mins=240,
                    start_time="Record Created",
                    order=1,
                    criteria={},
                    warning_trigger_mins=60,
                ),
                EntitlementProcessMilestone(
                    entitlement_process_milestone_id="epm_go_res_high",
                    milestone_type_id="mty_resolution",
                    target_response_in_mins=240,
                    start_time="Record Created",
                    order=2,
                    criteria={"priority": "High"},
                    warning_trigger_mins=60,
                ),
                EntitlementProcessMilestone(
                    entitlement_process_milestone_id="epm_go_res_other",
                    milestone_type_id="mty_resolution",
                    target_response_in_mins=960,
                    start_time="Record Created",
                    order=3,
                    criteria={"priority_in": ["Medium", "Low"]},
                    warning_trigger_mins=60,
                ),
            ],
            created_at=seed_ts,
        )
        self.config.entitlement_processes["sla_standard"] = EntitlementProcess(
            entitlement_process_id="sla_standard",
            name="Standard Support Process",
            description="Standard tier: next-business-day response, five-business-day resolution.",
            is_active=True,
            sobject_type="Case",
            business_hours_id="bh_standard",
            entry_criteria={},
            exit_criteria={"status": "Closed"},
            milestones=[
                EntitlementProcessMilestone(
                    entitlement_process_milestone_id="epm_st_fr",
                    milestone_type_id="mty_first_response",
                    target_response_in_mins=480,
                    start_time="Record Created",
                    order=1,
                    criteria={},
                    warning_trigger_mins=60,
                ),
                EntitlementProcessMilestone(
                    entitlement_process_milestone_id="epm_st_res",
                    milestone_type_id="mty_resolution",
                    target_response_in_mins=7200,
                    start_time="Record Created",
                    order=2,
                    criteria={},
                    warning_trigger_mins=60,
                ),
            ],
            created_at=seed_ts,
        )

        # Service contracts
        contract_specs = [
            ("sco_acme", "Acme Support", "acc_acme", "2026-01-01", "2026-12-31", 12, "Activated", act_ts, "pb_std"),
            ("sco_globex", "Globex Support", "acc_globex", "2026-01-01", "2026-12-31", 12, "Activated", act_ts, "pb_std"),
            ("sco_initech", "Initech Support", "acc_initech", "2026-01-01", "2027-12-31", 24, "Draft", None, None),
            ("sco_umbrella", "Umbrella Support", "acc_umbrella", "2026-01-01", "2026-12-31", 12, "Activated", act_ts, "pb_std"),
            ("sco_stark", "Stark Support", "acc_stark", "2026-01-01", "2028-12-31", 36, "Activated", act_ts, "pb_partner"),
            ("sco_wayne", "Wayne Support", "acc_wayne", "2026-01-01", "2026-06-30", 6, "In Approval Process", None, None),
        ]
        for i, (sid, name, aid, start, end, term, status, act, pb) in enumerate(contract_specs, start=1):
            self.config.service_contracts[sid] = ServiceContract(
                service_contract_id=sid,
                contract_number=f"SC-{i:04d}",
                name=name,
                account_id=aid,
                status=status,
                start_date=start,
                end_date=end,
                term=term,
                activation_date=act,
                pricebook2_id=pb,
                special_terms="",
                parent_service_contract_id=None,
                description="",
                created_at=seed_ts,
            )
        self.config.sco_seq = len(contract_specs)

        cli_specs = [
            ("cli_acme_cloud", "sco_acme", "prd_cloud", 10, 99.0),
            ("cli_globex_api", "sco_globex", "prd_api", 5, 149.0),
            ("cli_stark_hw", "sco_stark", "prd_hw", 2, 499.0),
            ("cli_wayne_data", "sco_wayne", "prd_data", 1, 29.0),
        ]
        for cli_id, sid, pid, qty, price in cli_specs:
            self.config.contract_line_items[cli_id] = ContractLineItem(
                contract_line_item_id=cli_id,
                service_contract_id=sid,
                product2_id=pid,
                quantity=qty,
                unit_price=price,
                description="",
            )

        ent_specs = [
            ("ent_acme_platinum", "Acme Platinum", "acc_acme", "sla_platinum", "sco_acme", "cli_acme_cloud",
             "2026-06-01", "2027-05-31", False, None),
            ("ent_acme_platinum_expired", "Acme Platinum Legacy", "acc_acme", "sla_platinum", None, None,
             "2025-01-01", "2025-12-31", False, None),
            ("ent_globex_gold", "Globex Gold", "acc_globex", "sla_gold", "sco_globex", "cli_globex_api",
             "2026-06-01", "2027-05-31", True, 20),
            ("ent_globex_standard", "Globex Standard", "acc_globex", "sla_standard", None, None,
             "2026-06-01", "2027-05-31", False, None),
            ("ent_initech_gold", "Initech Gold", "acc_initech", "sla_gold", None, None,
             "2026-06-01", "2027-05-31", True, 10),
            ("ent_umbrella_standard", "Umbrella Standard", "acc_umbrella", "sla_standard", None, None,
             "2026-06-01", "2027-05-31", False, None),
            ("ent_stark_platinum", "Stark Platinum", "acc_stark", "sla_platinum", "sco_stark", "cli_stark_hw",
             "2026-06-01", "2027-05-31", False, None),
            ("ent_wayne_standard", "Wayne Standard", "acc_wayne", "sla_standard", None, None,
             "2026-06-01", "2026-11-30", False, None),
        ]
        for eid, name, aid, proc, sco, cli, start, end, per_incident, cap in ent_specs:
            ent = Entitlement(
                entitlement_id=eid,
                name=name,
                account_id=aid,
                service_contract_id=sco,
                contract_line_item_id=cli,
                asset_id=None,
                entitlement_process_id=proc,
                business_hours_id=None,
                type=None,
                start_date=start,
                end_date=end,
                is_per_incident=per_incident,
                cases_per_entitlement=cap,
                remaining_cases=cap if per_incident else None,
                status="Active",
                created_at=seed_ts,
            )
            self.config.entitlements[eid] = ent
            self._sync_entitlement(ent)

        # Knowledge articles (8 Online / 2 Draft / 2 Archived)
        ka_specs = [
            ("ka_reset_password", "Reset Account Password", "Steps to reset a forgotten password via self-service.",
             "reset-account-password", "Online", 2),
            ("ka_billing", "Billing Discrepancy Resolution", "How to research and resolve a billing discrepancy.",
             "billing-discrepancy-resolution", "Online", 2),
            ("ka_api_rate", "API Rate Limit Errors", "How to handle 429 rate-limit responses from the API.",
             "api-rate-limit-errors", "Online", 2),
            ("ka_vpn", "VPN Connectivity Troubleshooting", "Diagnose and fix common VPN connectivity issues.",
             "vpn-connectivity-troubleshooting", "Online", 2),
            ("ka_data_export", "Data Export Request Process", "How to submit and track a data export request.",
             "data-export-request-process", "Online", 2),
            ("ka_license", "License Activation Failure", "Troubleshoot product license activation failures.",
             "license-activation-failure", "Online", 2),
            ("ka_duplicate_invoice", "Duplicate Invoice Fix", "Steps to resolve duplicate invoice records.",
             "duplicate-invoice-fix", "Online", 2),
            ("ka_sso", "SSO Integration Setup", "Configure single sign-on with the platform.",
             "sso-integration-setup", "Online", 2),
            ("ka_performance", "Performance Tuning Checklist", "Checklist for tuning application performance.",
             "performance-tuning-checklist", "Draft", 1),
            ("ka_hardware_rma", "Hardware RMA Procedure", "Procedure for returning defective hardware.",
             "hardware-rma-procedure", "Draft", 1),
            ("ka_onboarding_old", "Old Onboarding Guide", "Legacy onboarding guide (superseded).",
             "old-onboarding-guide", "Archived", 2),
            ("ka_portal_faq", "Legacy Portal FAQ", "Frequently asked questions for the legacy portal.",
             "legacy-portal-faq", "Archived", 2),
        ]
        for i, (kid, title, summary, url, status, version) in enumerate(ka_specs, start=1):
            self.config.knowledge_articles[kid] = KnowledgeArticle(
                knowledge_article_id=kid,
                article_number=f"{i:09d}",
                title=title,
                summary=summary,
                url_name=url,
                publish_status=status,
                language="en_US",
                version_number=version,
                body=f"{summary} Full article body for {title}.",
                is_visible_in_agent_desk=(status == "Online"),
            )
        self.config.article_seq = len(ka_specs)

    # -- payload helpers -----------------------------------------------------

    def _case_summary(self, case: Case) -> dict:
        return {
            "attributes": {"type": "Case", "url": f"/services/data/v59.0/sobjects/Case/{case.case_id}"},
            "Id": case.case_id,
            "CaseNumber": case.case_number,
            "Subject": case.subject,
            "Status": case.status,
            "Priority": case.priority,
            "Origin": case.origin,
            "Type": case.type,
            "AccountId": case.account_id,
            "ContactId": case.contact_id,
            "OwnerId": case.owner_id,
            "EntitlementId": case.entitlement_id,
            "IsEscalated": case.is_escalated,
            "IsClosed": case.is_closed,
            "CreatedDate": case.created_at,
            "ClosedDate": case.closed_at,
        }

    def _case_payload(self, case: Case, include_milestones: bool = False) -> dict:
        payload = self._case_summary(case)
        payload.update({
            "Description": case.description,
            "Reason": case.reason,
            "BusinessHoursId": case.business_hours_id,
            "Stopped": case.stopped,
            "StoppedSince": case.stopped_since,
            "CsatScore": case.csat_score,
            "SlaStartDate": case.sla_start_date,
            "SlaExitDate": case.sla_exit_date,
        })
        if case.entitlement_id:
            ent = self.config.entitlements.get(case.entitlement_id)
            if ent is not None:
                self._sync_entitlement(ent)
                payload["RemainingCases"] = ent.remaining_cases
        if include_milestones:
            payload["CaseMilestones"] = [self._milestone_payload(cm) for cm in self._milestones_for_case(case.case_id)]
        return payload

    def _milestone_payload(self, cm: CaseMilestone) -> dict:
        mty = self.config.milestone_types.get(cm.milestone_type_id)
        return {
            "Id": cm.case_milestone_id,
            "CaseId": cm.case_id,
            "MilestoneTypeId": cm.milestone_type_id,
            "MilestoneType": {"Name": mty.name} if mty else None,
            "StartDate": cm.start_date,
            "TargetDate": cm.target_date,
            "CompletionDate": cm.completion_date,
            "IsCompleted": cm.is_completed,
            "IsViolated": cm.is_violated,
            "TargetResponseInMins": cm.target_response_in_mins,
            "TimeRemainingInMins": cm.time_remaining_in_mins,
            "ElapsedTimeInMins": cm.elapsed_time_in_mins,
        }

    def _comment_payload(self, cc: CaseComment) -> dict:
        return {
            "case_comment_id": cc.case_comment_id,
            "parent_id": cc.parent_id,
            "comment_body": cc.comment_body,
            "is_published": cc.is_published,
            "created_by_id": cc.created_by_id,
            "created_at": cc.created_at,
        }

    def _email_payload(self, em: EmailMessage) -> dict:
        return {
            "email_message_id": em.email_message_id,
            "parent_id": em.parent_id,
            "subject": em.subject,
            "text_body": em.text_body,
            "incoming": em.incoming,
            "from_address": em.from_address,
            "to_address": em.to_address,
            "message_date": em.message_date,
            "created_at": em.created_at,
        }

    def _queue_payload(self, q: Queue) -> dict:
        return {
            "queue_id": q.queue_id,
            "name": q.name,
            "developer_name": q.developer_name,
            "type": q.type,
            "member_ids": list(q.member_ids),
            "created_at": q.created_at,
        }

    def _bh_payload(self, bh: BusinessHours) -> dict:
        payload = {
            "business_hours_id": bh.business_hours_id,
            "name": bh.name,
            "is_active": bh.is_active,
            "is_default": bh.is_default,
            "time_zone_sid_key": bh.time_zone_sid_key,
        }
        for day in WEEKDAY_NAMES:
            payload[f"{day}_start"] = getattr(bh, f"{day}_start")
            payload[f"{day}_end"] = getattr(bh, f"{day}_end")
        return payload

    def _mty_payload(self, mty: MilestoneType) -> dict:
        return {
            "milestone_type_id": mty.milestone_type_id,
            "name": mty.name,
            "description": mty.description,
            "recurrence_type": mty.recurrence_type,
        }

    def _pm_payload(self, pm: EntitlementProcessMilestone) -> dict:
        return {
            "entitlement_process_milestone_id": pm.entitlement_process_milestone_id,
            "milestone_type_id": pm.milestone_type_id,
            "target_response_in_mins": pm.target_response_in_mins,
            "start_time": pm.start_time,
            "order": pm.order,
            "business_hours_id": pm.business_hours_id,
            "criteria": dict(pm.criteria),
            "warning_trigger_mins": pm.warning_trigger_mins,
            "violation_trigger_mins": pm.violation_trigger_mins,
        }

    def _process_payload(self, proc: EntitlementProcess) -> dict:
        return {
            "entitlement_process_id": proc.entitlement_process_id,
            "name": proc.name,
            "description": proc.description,
            "is_active": proc.is_active,
            "sobject_type": proc.sobject_type,
            "business_hours_id": proc.business_hours_id,
            "entry_criteria": dict(proc.entry_criteria),
            "exit_criteria": dict(proc.exit_criteria),
            "milestones": [
                self._pm_payload(pm)
                for pm in sorted(proc.milestones, key=lambda m: (m.order, m.entitlement_process_milestone_id))
            ],
            "created_at": proc.created_at,
        }

    def _ent_payload(self, ent: Entitlement) -> dict:
        return {
            "entitlement_id": ent.entitlement_id,
            "name": ent.name,
            "account_id": ent.account_id,
            "service_contract_id": ent.service_contract_id,
            "contract_line_item_id": ent.contract_line_item_id,
            "asset_id": ent.asset_id,
            "entitlement_process_id": ent.entitlement_process_id,
            "business_hours_id": ent.business_hours_id,
            "type": ent.type,
            "start_date": ent.start_date,
            "end_date": ent.end_date,
            "is_per_incident": ent.is_per_incident,
            "cases_per_entitlement": ent.cases_per_entitlement,
            "remaining_cases": ent.remaining_cases,
            "status": ent.status,
            "created_at": ent.created_at,
        }

    def _contract_payload(self, sco: ServiceContract) -> dict:
        return {
            "service_contract_id": sco.service_contract_id,
            "contract_number": sco.contract_number,
            "name": sco.name,
            "account_id": sco.account_id,
            "status": sco.status,
            "start_date": sco.start_date,
            "end_date": sco.end_date,
            "term": sco.term,
            "activation_date": sco.activation_date,
            "pricebook2_id": sco.pricebook2_id,
            "special_terms": sco.special_terms,
            "parent_service_contract_id": sco.parent_service_contract_id,
            "description": sco.description,
            "created_at": sco.created_at,
        }

    def _cli_payload(self, cli: ContractLineItem) -> dict:
        return {
            "contract_line_item_id": cli.contract_line_item_id,
            "service_contract_id": cli.service_contract_id,
            "product2_id": cli.product2_id,
            "quantity": cli.quantity,
            "unit_price": cli.unit_price,
            "description": cli.description,
        }

    def _knowledge_payload(self, ka: KnowledgeArticle) -> dict:
        return {
            "attributes": {
                "type": "Knowledge__kav",
                "url": f"/services/data/v59.0/sobjects/Knowledge__kav/{ka.knowledge_article_id}",
            },
            "Id": ka.knowledge_article_id,
            "Title": ka.title,
            "Summary": ka.summary,
            "Body": ka.body,
            "UrlName": ka.url_name,
            "ArticleNumber": ka.article_number,
            "PublishStatus": ka.publish_status,
            "Language": ka.language,
            "VersionNumber": ka.version_number,
            "IsVisibleInAgentDesk": ka.is_visible_in_agent_desk,
        }

    # -- domain helpers ------------------------------------------------------

    def _matches_criteria(self, record: dict, criteria: dict) -> bool:
        for key, val in (criteria or {}).items():
            if key.endswith("_in"):
                field = key[:-3]
                if record.get(field) not in (val or []):
                    return False
            else:
                if record.get(key) != val:
                    return False
        return True

    def _case_dict(self, case: Case) -> dict:
        return {
            "status": case.status,
            "priority": case.priority,
            "origin": case.origin,
            "type": case.type,
            "account_id": case.account_id,
            "contact_id": case.contact_id,
            "entitlement_id": case.entitlement_id,
        }

    def _milestone_type_by_name(self, name: str):
        for mty in self.config.milestone_types.values():
            if mty.name == name:
                return mty
        return None

    def _mty_name(self, mty_id: str) -> str:
        mty = self.config.milestone_types.get(mty_id)
        return mty.name if mty else mty_id

    def _milestones_for_case(self, case_id: str) -> List[CaseMilestone]:
        ms = [cm for cm in self.config.case_milestones.values() if cm.case_id == case_id]
        return sorted(ms, key=lambda cm: (cm.start_date, cm.case_milestone_id))

    def _remaining_cases(self, ent: Entitlement) -> Optional[int]:
        if not ent.is_per_incident or ent.cases_per_entitlement is None:
            return None
        used = sum(1 for c in self.config.cases.values() if c.entitlement_id == ent.entitlement_id)
        return max(0, ent.cases_per_entitlement - used)

    def _compute_ent_status(self, ent: Entitlement, today: date) -> str:
        start = date.fromisoformat(ent.start_date)
        end = date.fromisoformat(ent.end_date)
        if today < start:
            return "Inactive"
        if today > end:
            return "Expired"
        return "Active"

    def _sync_entitlement(self, ent: Entitlement) -> None:
        ent.status = self._compute_ent_status(ent, self._now().date())
        ent.remaining_cases = self._remaining_cases(ent)

    def _check_entitlement(self, entitlement_id: str) -> Entitlement:
        ent = self.config.entitlements.get(entitlement_id)
        if ent is None:
            self._error("InvalidEntitlementId")
        self._sync_entitlement(ent)
        if ent.status != "Active":
            self._error("EntitlementInactive")
        if ent.is_per_incident and ent.remaining_cases <= 0:
            self._error("NoEntitlementAvailable")
        return ent

    def _tier_for_case(self, case: Case) -> str:
        ent = self.config.entitlements.get(case.entitlement_id) if case.entitlement_id else None
        if ent is not None:
            proc = self.config.entitlement_processes.get(ent.entitlement_process_id) if ent.entitlement_process_id else None
            if proc is not None:
                name = proc.name.lower()
                if "platinum" in name:
                    return "Platinum"
                if "gold" in name:
                    return "Gold"
        return "Standard"

    def _assign_csat(self, case: Case, now_dt: datetime) -> None:
        if case.csat_score is not None:
            return
        tier = self._tier_for_case(case)
        rng = random.Random("csat:" + case.case_id)
        if tier == "Platinum":
            case.csat_score = rng.randint(4, 5)
        elif tier == "Gold":
            case.csat_score = rng.randint(3, 5)
        else:
            case.csat_score = rng.randint(3, 4)

    def _milestone_bh_id(self, pm: EntitlementProcessMilestone, process, case: Case) -> Optional[str]:
        if pm.business_hours_id:
            return pm.business_hours_id
        if process is not None and process.business_hours_id:
            return process.business_hours_id
        if case.business_hours_id:
            return case.business_hours_id
        return self._default_bh_id()

    def _spawn_milestones(self, case: Case, process: EntitlementProcess, now_dt: datetime) -> None:
        case_dict = self._case_dict(case)
        for pm in sorted(process.milestones, key=lambda m: (m.order, m.entitlement_process_milestone_id)):
            if not self._matches_criteria(case_dict, pm.criteria):
                continue
            bh_id = self._milestone_bh_id(pm, process, case)
            bh = self._get_bh(bh_id)
            target = _add_business_minutes(bh, now_dt, pm.target_response_in_mins)
            cm = CaseMilestone(
                case_milestone_id=self._next_id("cms", "cms_seq"),
                case_id=case.case_id,
                milestone_type_id=pm.milestone_type_id,
                start_date=_fmt(now_dt),
                target_date=_fmt(target),
                completion_date=None,
                is_completed=False,
                is_violated=False,
                target_response_in_mins=pm.target_response_in_mins,
                time_remaining_in_mins=pm.target_response_in_mins,
                elapsed_time_in_mins=0,
                business_hours_id=bh_id,
                warning_trigger_mins=pm.warning_trigger_mins,
                warning_emitted=False,
                paused_business_minutes=0,
            )
            self.config.case_milestones[cm.case_milestone_id] = cm

    def _attach_process(self, case: Case, now_dt: datetime) -> None:
        if not case.entitlement_id:
            return
        ent = self.config.entitlements.get(case.entitlement_id)
        if ent is None or not ent.entitlement_process_id:
            return
        process = self.config.entitlement_processes.get(ent.entitlement_process_id)
        if process is None or not process.is_active:
            return
        if not self._matches_criteria(self._case_dict(case), process.entry_criteria):
            return
        case.sla_start_date = _fmt(now_dt)
        self._spawn_milestones(case, process, now_dt)

    def _complete_milestone(self, cm: CaseMilestone, now_dt: datetime) -> None:
        if cm.is_completed:
            return
        cm.completion_date = _fmt(now_dt)
        cm.is_completed = True
        bh = self._get_bh(cm.business_hours_id)
        paused = cm.paused_business_minutes
        case = self.config.cases.get(cm.case_id)
        if case is not None and case.stopped and case.stopped_since:
            paused += _business_minutes_between(bh, _parse_time(case.stopped_since), now_dt)
        elapsed = max(0, _business_minutes_between(bh, _parse_time(cm.start_date), now_dt) - paused)
        cm.elapsed_time_in_mins = elapsed
        cm.time_remaining_in_mins = max(0, cm.target_response_in_mins - elapsed)

    def _complete_first_response(self, case_id: str, now_dt: datetime):
        mty = self._milestone_type_by_name("First Response")
        if mty is None:
            return None
        for cm in self._milestones_for_case(case_id):
            if cm.milestone_type_id == mty.milestone_type_id and not cm.is_completed:
                self._complete_milestone(cm, now_dt)
                return cm
        return None

    def _complete_resolution(self, case_id: str, now_dt: datetime):
        mty = self._milestone_type_by_name("Resolution")
        if mty is None:
            return None
        for cm in self._milestones_for_case(case_id):
            if cm.milestone_type_id == mty.milestone_type_id and not cm.is_completed:
                self._complete_milestone(cm, now_dt)
                return cm
        return None

    def _create_comment_internal(self, case_id: str, body: str, is_published: bool,
                                 created_by_id: Optional[str], now_dt: datetime) -> CaseComment:
        cc = CaseComment(
            case_comment_id=self._next_id("ccm", "comment_seq"),
            parent_id=case_id,
            comment_body=body,
            is_published=is_published,
            created_by_id=created_by_id,
            created_at=_fmt(now_dt),
        )
        self.config.case_comments[cc.case_comment_id] = cc
        case = self.config.cases.get(case_id)
        if case is not None:
            case.last_activity_at = _fmt(now_dt)
        if is_published:
            self._complete_first_response(case_id, now_dt)
        return cc

    def _apply_stopped(self, case: Case, stopped: bool, now_dt: datetime) -> None:
        now_s = _fmt(now_dt)
        if stopped and not case.stopped:
            case.stopped = True
            case.stopped_since = now_s
            case.last_activity_at = now_s
        elif not stopped and case.stopped:
            if case.stopped_since:
                pause_start = _parse_time(case.stopped_since)
                for cm in self._milestones_for_case(case.case_id):
                    if cm.is_completed:
                        continue
                    bh = self._get_bh(cm.business_hours_id)
                    cm.paused_business_minutes += _business_minutes_between(bh, pause_start, now_dt)
            case.stopped = False
            case.stopped_since = None
            case.last_activity_at = now_s

    def _create_case_internal(self, account_id, contact_id, entitlement_id, business_hours_id,
                              subject, description, status, priority, origin, ctype, reason,
                              owner_id, is_published_comment, now_dt) -> Case:
        if not subject:
            self._error("RequiredFieldMissing")
        if account_id is not None and account_id not in self.config.accounts:
            self._error("InvalidAccountId")
        if contact_id is not None:
            contact = self.config.contacts.get(contact_id)
            if contact is None:
                self._error("InvalidContactId")
            if account_id is not None and contact.account_id != account_id:
                self._error("InvalidContactId")
        ent = None
        if entitlement_id is not None:
            ent = self._check_entitlement(entitlement_id)
        if business_hours_id is not None and business_hours_id not in self.config.business_hours:
            self._error("InvalidBusinessHoursId")
        if status not in ("New", "Working", "Escalated", "Closed"):
            self._error("InvalidTransition")
        if priority not in ("High", "Medium", "Low"):
            self._error("InvalidTransition")
        if origin not in ("Web", "Phone", "Email", "Chat", "Social", "In Person"):
            self._error("InvalidTransition")
        if ctype not in ("Question", "Problem", "Feature Request", "Other"):
            self._error("InvalidTransition")
        owner = owner_id or "que_unassigned"
        if owner_id is not None and owner_id not in self.config.users and owner_id not in self.config.queues:
            self._error("InvalidOwnerId")

        now_s = _fmt(now_dt)
        case = Case(
            case_id=self._next_id("cas", "case_seq"),
            case_number=f"{self.config.case_seq:08d}",
            account_id=account_id,
            contact_id=contact_id,
            owner_id=owner,
            entitlement_id=entitlement_id,
            business_hours_id=business_hours_id,
            subject=subject,
            description=description,
            status=status,
            priority=priority,
            origin=origin,
            type=ctype,
            reason=reason,
            is_escalated=False,
            is_closed=(status == "Closed"),
            sla_start_date=None,
            sla_exit_date=None,
            stopped=False,
            stopped_since=None,
            csat_score=None,
            created_at=now_s,
            closed_at=(now_s if status == "Closed" else None),
            last_activity_at=now_s,
            escalated_at=None,
            escalation_response_spawned=False,
        )
        self.config.cases[case.case_id] = case
        if ent is not None:
            self._attach_process(case, now_dt)
        if is_published_comment:
            self._create_comment_internal(case.case_id, "Customer reported issue via self-service portal.", True, None, now_dt)
        if status == "Closed":
            self._complete_resolution(case.case_id, now_dt)
            self._assign_csat(case, now_dt)
        return case

    def _recompute_milestones(self, now_dt: datetime, events: List[dict]) -> None:
        for cm in sorted(self.config.case_milestones.values(), key=lambda m: (m.case_id, m.case_milestone_id)):
            if cm.is_completed:
                continue
            case = self.config.cases.get(cm.case_id)
            if case is None or case.stopped:
                continue
            bh = self._get_bh(cm.business_hours_id)
            elapsed = max(0, _business_minutes_between(bh, _parse_time(cm.start_date), now_dt) - cm.paused_business_minutes)
            remaining = max(0, cm.target_response_in_mins - elapsed)
            cm.elapsed_time_in_mins = elapsed
            cm.time_remaining_in_mins = remaining
            if not cm.is_violated and now_dt > _parse_time(cm.target_date):
                cm.is_violated = True
                events.append({
                    "type": "violation",
                    "case_id": cm.case_id,
                    "milestone_type": self._mty_name(cm.milestone_type_id),
                })
            if (not cm.is_completed and not cm.is_violated and not cm.warning_emitted
                    and cm.warning_trigger_mins is not None and remaining <= cm.warning_trigger_mins):
                cm.warning_emitted = True
                events.append({
                    "type": "warning",
                    "case_id": cm.case_id,
                    "milestone_type": self._mty_name(cm.milestone_type_id),
                    "time_remaining_in_mins": remaining,
                })

    def _run_auto_escalation(self, now_dt: datetime, events: List[dict]) -> None:
        now_s = _fmt(now_dt)
        for case in sorted(self.config.cases.values(), key=lambda c: c.case_id):
            if case.is_closed:
                continue
            last = case.last_activity_at or case.created_at
            if case.priority == "High" and case.status != "Escalated":
                hours = (now_dt - _parse_time(last)).total_seconds() / 3600.0
                if hours >= 8.0:
                    case.status = "Escalated"
                    case.is_escalated = True
                    case.escalated_at = now_s
                    case.last_activity_at = now_s
                    events.append({"type": "auto_escalation", "case_id": case.case_id, "reason": "no_activity_8h"})
                    self._create_comment_internal(
                        case.case_id,
                        "Case escalated automatically after 8 hours without activity.",
                        False,
                        None,
                        now_dt,
                    )
            if case.status == "Escalated" and not case.escalation_response_spawned and case.escalated_at:
                hours = (now_dt - _parse_time(case.escalated_at)).total_seconds() / 3600.0
                if hours >= 24.0:
                    case.escalation_response_spawned = True
                    mty = self._milestone_type_by_name("Escalation Response")
                    if mty is not None:
                        bh_id = case.business_hours_id or self._default_bh_id()
                        bh = self._get_bh(bh_id)
                        target = _add_business_minutes(bh, now_dt, 480)
                        cm = CaseMilestone(
                            case_milestone_id=self._next_id("cms", "cms_seq"),
                            case_id=case.case_id,
                            milestone_type_id=mty.milestone_type_id,
                            start_date=now_s,
                            target_date=_fmt(target),
                            completion_date=None,
                            is_completed=False,
                            is_violated=False,
                            target_response_in_mins=480,
                            time_remaining_in_mins=480,
                            elapsed_time_in_mins=0,
                            business_hours_id=bh_id,
                            warning_trigger_mins=60,
                            warning_emitted=False,
                            paused_business_minutes=0,
                        )
                        self.config.case_milestones[cm.case_milestone_id] = cm
                        events.append({"type": "escalation_response", "case_id": case.case_id})

    def _recompute_statuses(self, now_dt: datetime) -> None:
        today = now_dt.date()
        for ent in self.config.entitlements.values():
            ent.status = self._compute_ent_status(ent, today)
        for sco in self.config.service_contracts.values():
            if sco.status == "Activated":
                end = date.fromisoformat(sco.end_date)
                if today > end:
                    sco.status = "Expired"

    def _pick_feed_entitlement(self, account_id: str) -> Optional[str]:
        candidates = [
            ent for ent in sorted(self.config.entitlements.values(), key=lambda e: e.entitlement_id)
            if ent.account_id == account_id
        ]
        for ent in candidates:
            self._sync_entitlement(ent)
            if ent.status != "Active":
                continue
            if ent.is_per_incident and ent.remaining_cases <= 0:
                continue
            return ent.entitlement_id
        return None

    def _feed_case(self, rng, now_dt: datetime):
        if rng.random() < 0.30:
            account_ids = ["acc_globex", "acc_initech"]
        else:
            account_ids = ["acc_acme", "acc_umbrella", "acc_stark", "acc_wayne"]
        acc_id = rng.choice(account_ids)
        if acc_id not in self.config.accounts:
            return None
        contacts = [c for c in self.config.contacts.values() if c.account_id == acc_id]
        if not contacts:
            return None
        contact = rng.choice(sorted(contacts, key=lambda c: c.contact_id))
        entitlement_id = self._pick_feed_entitlement(acc_id)
        priority = "High" if rng.random() < 0.15 else ("Medium" if rng.random() < 0.5 else "Low")
        origin = rng.choice(["Web", "Phone", "Email", "Chat"])
        subject, desc = rng.choice(FEED_SUBJECTS)
        is_problem = rng.random() < 0.20
        ctype = "Problem" if is_problem else ("Question" if rng.random() < 0.6 else "Feature Request")
        try:
            return self._create_case_internal(
                account_id=acc_id,
                contact_id=contact.contact_id,
                entitlement_id=entitlement_id,
                business_hours_id=None,
                subject=subject,
                description=desc,
                status="New",
                priority=priority,
                origin=origin,
                ctype=ctype,
                reason=None,
                owner_id="que_unassigned",
                is_published_comment=False,
                now_dt=now_dt,
            )
        except ValueError:
            # Fall back to creating the case without the exhausted entitlement.
            try:
                return self._create_case_internal(
                    account_id=acc_id,
                    contact_id=contact.contact_id,
                    entitlement_id=None,
                    business_hours_id=None,
                    subject=subject,
                    description=desc,
                    status="New",
                    priority=priority,
                    origin=origin,
                    ctype=ctype,
                    reason=None,
                    owner_id="que_unassigned",
                    is_published_comment=False,
                    now_dt=now_dt,
                )
            except ValueError:
                return None

    def _arrival_feed(self, now_dt: datetime) -> List[Case]:
        rng = random.Random(2000 + self.config.tick)
        arrivals = 0
        if rng.random() < 0.30:
            arrivals = 1
        if rng.random() < 0.04:
            arrivals += 1
        new_cases = []
        for _ in range(arrivals):
            case = self._feed_case(rng, now_dt)
            if case is not None:
                new_cases.append(case)
        return new_cases

    # -- agent tools ---------------------------------------------------------

    @tool
    def create_case(self, subject: str, account_id: Optional[str] = None, contact_id: Optional[str] = None,
                    entitlement_id: Optional[str] = None, business_hours_id: Optional[str] = None,
                    description: Optional[str] = None, status: str = "New", priority: str = "Medium",
                    origin: str = "Web", type: str = "Question", reason: Optional[str] = None,
                    owner_id: Optional[str] = None, is_published_comment: bool = False) -> dict:
        """Create a case.

        Args:
            subject: Case subject (required, 1-255 characters).
            account_id: FK to Account; optional.
            contact_id: FK to Contact; must belong to account_id.
            entitlement_id: FK to Entitlement; must be Active with remaining capacity.
            business_hours_id: FK to BusinessHours; optional.
            description: Case description; optional.
            status: New, Working, Escalated, or Closed.
            priority: High, Medium, or Low.
            origin: Web, Phone, Email, Chat, Social, or In Person.
            type: Question, Problem, Feature Request, or Other.
            reason: Optional reason.
            owner_id: FK to User or Queue; defaults to the Unassigned queue.
            is_published_comment: When true, also creates an initial published comment.

        Returns:
            201 Created envelope with the new case id.
        """
        now_dt = self._now()
        case = self._create_case_internal(
            account_id=account_id,
            contact_id=contact_id,
            entitlement_id=entitlement_id,
            business_hours_id=business_hours_id,
            subject=subject,
            description=description,
            status=status,
            priority=priority,
            origin=origin,
            ctype=type,
            reason=reason,
            owner_id=owner_id,
            is_published_comment=is_published_comment,
            now_dt=now_dt,
        )
        return {"id": case.case_id, "success": True, "errors": []}

    @tool
    def get_case(self, case_id: str, include_milestones: bool = False) -> dict:
        """Get a case by ID.

        Args:
            case_id: Case ID.
            include_milestones: When true, include case_milestones[].

        Returns:
            Case record with computed fields.
        """
        case = self.config.cases.get(case_id)
        if case is None:
            self._error("CaseNotFound")
        return self._case_payload(case, include_milestones=include_milestones)

    @tool
    def update_case(self, case_id: str, subject: Optional[str] = None, description: Optional[str] = None,
                    status: Optional[str] = None, priority: Optional[str] = None, origin: Optional[str] = None,
                    type: Optional[str] = None, reason: Optional[str] = None, owner_id: Optional[str] = None,
                    entitlement_id: Optional[str] = UNCHANGED, stopped: Optional[bool] = None,
                    stopped_since: Optional[str] = None, csat_score: Optional[int] = None) -> dict:
        """Update case fields.

        Args:
            case_id: Case ID.
            subject: New subject.
            description: New description.
            status: New status; reopen only to New or Working.
            priority: New priority.
            origin: New origin.
            type: New type.
            reason: New reason.
            owner_id: New owner; User or Queue.
            entitlement_id: Set or clear entitlement; null clears the entitlement.
            stopped: True pauses the entitlement process; false resumes.
            stopped_since: Optional stop timestamp.
            csat_score: 1-5 survey score.

        Returns:
            Updated case record.
        """
        case = self.config.cases.get(case_id)
        if case is None:
            self._error("CaseNotFound")
        now_dt = self._now()
        now_s = _fmt(now_dt)

        if status is not None and status not in ("New", "Working", "Escalated", "Closed"):
            self._error("InvalidTransition")
        if priority is not None and priority not in ("High", "Medium", "Low"):
            self._error("InvalidTransition")
        if origin is not None and origin not in ("Web", "Phone", "Email", "Chat", "Social", "In Person"):
            self._error("InvalidTransition")
        if type is not None and type not in ("Question", "Problem", "Feature Request", "Other"):
            self._error("InvalidTransition")
        if owner_id is not None and owner_id not in self.config.users and owner_id not in self.config.queues:
            self._error("InvalidOwnerId")
        if csat_score is not None and (csat_score < 1 or csat_score > 5):
            self._error("InvalidCsatScore")

        is_reopen = status in ("New", "Working")
        if case.is_closed and not is_reopen:
            self._error("RecordLocked")

        changed = False
        if subject is not None:
            case.subject = subject
            changed = True
        if description is not None:
            case.description = description
            changed = True
        if priority is not None:
            case.priority = priority
            changed = True
        if origin is not None:
            case.origin = origin
            changed = True
        if type is not None:
            case.type = type
            changed = True
        if reason is not None:
            case.reason = reason
            changed = True
        if owner_id is not None:
            case.owner_id = owner_id
            changed = True

        if entitlement_id != UNCHANGED:
            if entitlement_id is None:
                if case.entitlement_id is not None:
                    case.entitlement_id = None
                    case.sla_exit_date = now_s
                    changed = True
            elif entitlement_id != case.entitlement_id:
                self._check_entitlement(entitlement_id)
                case.entitlement_id = entitlement_id
                self._attach_process(case, now_dt)
                changed = True

        if stopped is not None:
            self._apply_stopped(case, stopped, now_dt)
            changed = True
        if stopped_since is not None:
            case.stopped_since = stopped_since
            changed = True

        if status is not None:
            if status == "Closed":
                if not case.is_closed:
                    case.status = "Closed"
                    case.is_closed = True
                    if case.closed_at is None:
                        case.closed_at = now_s
                    case.last_activity_at = now_s
                    case.sla_exit_date = now_s
                    self._complete_resolution(case.case_id, now_dt)
                    self._assign_csat(case, now_dt)
                    changed = True
            elif case.is_closed:
                # explicit reopen
                case.status = status
                case.is_closed = False
                case.closed_at = None
                case.last_activity_at = now_s
                changed = True
            else:
                case.status = status
                case.last_activity_at = now_s
                changed = True

        if csat_score is not None:
            case.csat_score = csat_score
            changed = True

        if changed and not case.is_closed:
            case.last_activity_at = now_s

        return self._case_payload(case)

    @tool
    def delete_case(self, case_id: str) -> dict:
        """Delete a non-closed case.

        Args:
            case_id: Case ID.

        Returns:
            Deletion confirmation.
        """
        case = self.config.cases.get(case_id)
        if case is None:
            self._error("CaseNotFound")
        if case.is_closed:
            self._error("CaseClosed")
        for cc in [c for c in self.config.case_comments.values() if c.parent_id == case_id]:
            del self.config.case_comments[cc.case_comment_id]
        for em in [e for e in self.config.email_messages.values() if e.parent_id == case_id]:
            del self.config.email_messages[em.email_message_id]
        for cm in [m for m in self.config.case_milestones.values() if m.case_id == case_id]:
            del self.config.case_milestones[cm.case_milestone_id]
        del self.config.cases[case_id]
        return {"success": True}

    @tool
    def list_cases(self, page: int = 1, per_page: int = 20, status: Optional[str] = None,
                   priority: Optional[str] = None, account_id: Optional[str] = None,
                   owner_id: Optional[str] = None, entitlement_id: Optional[str] = None,
                   is_escalated: Optional[bool] = None, is_closed: Optional[bool] = None,
                   date_from: Optional[str] = None, date_to: Optional[str] = None) -> dict:
        """Query cases with optional filters and pagination.

        Args:
            page: Page number.
            per_page: Records per page.
            status: Filter by status.
            priority: Filter by priority.
            account_id: Filter by account.
            owner_id: Filter by owner.
            entitlement_id: Filter by entitlement.
            is_escalated: Filter by escalation flag.
            is_closed: Filter by closed flag.
            date_from: Created on-or-after ISO datetime.
            date_to: Created before-or-on ISO datetime.

        Returns:
            Salesforce query envelope {totalSize, done, records}.
        """
        records = sorted(self.config.cases.values(), key=lambda c: (c.created_at, c.case_id))
        if status is not None:
            records = [c for c in records if c.status == status]
        if priority is not None:
            records = [c for c in records if c.priority == priority]
        if account_id is not None:
            records = [c for c in records if c.account_id == account_id]
        if owner_id is not None:
            records = [c for c in records if c.owner_id == owner_id]
        if entitlement_id is not None:
            records = [c for c in records if c.entitlement_id == entitlement_id]
        if is_escalated is not None:
            records = [c for c in records if c.is_escalated == is_escalated]
        if is_closed is not None:
            records = [c for c in records if c.is_closed == is_closed]
        if date_from is not None:
            from_dt = _parse_time(date_from)
            records = [c for c in records if _parse_time(c.created_at) >= from_dt]
        if date_to is not None:
            to_dt = _parse_time(date_to)
            records = [c for c in records if _parse_time(c.created_at) <= to_dt]
        total = len(records)
        start = (page - 1) * per_page
        page_records = records[start:start + per_page]
        return {"totalSize": total, "done": True, "records": [self._case_summary(c) for c in page_records]}

    @tool
    def search_cases(self, query: str, in_fields: Optional[list] = None) -> dict:
        """Full-text search over case fields.

        Args:
            query: Search text.
            in_fields: Fields to search; defaults to subject, case_number, description.

        Returns:
            Matching case records.
        """
        if not query or not query.strip():
            self._error("InvalidSearchQuery")
        fields = in_fields if in_fields else ["subject", "case_number", "description"]
        q = query.strip().lower()
        results = []
        for case in sorted(self.config.cases.values(), key=lambda c: (c.created_at, c.case_id)):
            haystack = " ".join(str(getattr(case, f, "") or "") for f in fields)
            if q in haystack.lower():
                results.append(self._case_summary(case))
        return {"records": results}

    @tool
    def create_case_comment(self, case_id: str, comment_body: str, is_published: bool = False) -> dict:
        """Add a comment to a case.

        Args:
            case_id: Case ID.
            comment_body: Comment text.
            is_published: Whether the comment is visible to customers.

        Returns:
            201 Created envelope.
        """
        case = self.config.cases.get(case_id)
        if case is None:
            self._error("CaseNotFound")
        if case.is_closed:
            self._error("CaseClosed")
        if not comment_body:
            self._error("RequiredFieldMissing")
        now_dt = self._now()
        created_by = case.owner_id if case.owner_id in self.config.users else None
        cc = self._create_comment_internal(case_id, comment_body, is_published, created_by, now_dt)
        return {"id": cc.case_comment_id, "success": True, "errors": []}

    @tool
    def list_case_comments(self, case_id: str, is_published: Optional[bool] = None,
                           page: int = 1, per_page: int = 20) -> dict:
        """List comments for a case.

        Args:
            case_id: Case ID.
            is_published: Filter by published flag.
            page: Page number.
            per_page: Records per page.

        Returns:
            Comment records.
        """
        comments = [c for c in self.config.case_comments.values() if c.parent_id == case_id]
        if is_published is not None:
            comments = [c for c in comments if c.is_published == is_published]
        comments.sort(key=lambda c: (c.created_at, c.case_comment_id))
        total = len(comments)
        start = (page - 1) * per_page
        page_items = comments[start:start + per_page]
        return {"totalSize": total, "done": True, "records": [self._comment_payload(c) for c in page_items]}

    @tool
    def create_email_message(self, case_id: str, subject: str, text_body: str, incoming: bool = False,
                             from_address: Optional[str] = None, to_address: Optional[str] = None,
                             message_date: Optional[str] = None) -> dict:
        """Add an email message to a case.

        Args:
            case_id: Case ID.
            subject: Email subject.
            text_body: Email body.
            incoming: False for outbound email.
            from_address: Sender address.
            to_address: Recipient address.
            message_date: ISO 8601 message datetime; defaults to now.

        Returns:
            201 Created envelope.
        """
        case = self.config.cases.get(case_id)
        if case is None:
            self._error("CaseNotFound")
        if case.is_closed:
            self._error("CaseClosed")
        if not subject or not text_body:
            self._error("RequiredFieldMissing")
        now_dt = self._now()
        try:
            msg_dt = _parse_time(message_date) if message_date else now_dt
        except ValueError:
            self._error("InvalidMessageDate")
        contact = self.config.contacts.get(case.contact_id) if case.contact_id else None
        if not incoming and (contact is None or not contact.email):
            self._error("ContactEmailMissing")
        from_addr = from_address if from_address is not None else "support@caseflow.example"
        to_addr = to_address
        if to_addr is None and not incoming:
            to_addr = contact.email if contact is not None else None
        em = EmailMessage(
            email_message_id=self._next_id("eml", "email_seq"),
            parent_id=case_id,
            subject=subject,
            text_body=text_body,
            incoming=incoming,
            from_address=from_addr,
            to_address=to_addr,
            message_date=_fmt(msg_dt),
            created_at=_fmt(now_dt),
        )
        self.config.email_messages[em.email_message_id] = em
        case.last_activity_at = _fmt(now_dt)
        if not incoming and contact is not None and contact.email and to_addr == contact.email:
            self._complete_first_response(case_id, now_dt)
        return {"id": em.email_message_id, "success": True, "errors": []}

    @tool
    def list_email_messages(self, case_id: str, incoming: Optional[bool] = None,
                            page: int = 1, per_page: int = 20) -> dict:
        """List email messages for a case.

        Args:
            case_id: Case ID.
            incoming: Filter by inbound flag.
            page: Page number.
            per_page: Records per page.

        Returns:
            Email message records.
        """
        emails = [e for e in self.config.email_messages.values() if e.parent_id == case_id]
        if incoming is not None:
            emails = [e for e in emails if e.incoming == incoming]
        emails.sort(key=lambda e: (e.created_at, e.email_message_id))
        total = len(emails)
        start = (page - 1) * per_page
        page_items = emails[start:start + per_page]
        return {"totalSize": total, "done": True, "records": [self._email_payload(e) for e in page_items]}

    @tool
    def create_queue(self, name: str, developer_name: str, member_ids: Optional[list] = None) -> dict:
        """Create a Queue group.

        Args:
            name: Unique display name.
            developer_name: Unique API name.
            member_ids: List of User IDs to add as members.

        Returns:
            Created queue record.
        """
        if not name or not developer_name:
            self._error("RequiredFieldMissing")
        for q in self.config.queues.values():
            if q.name.lower() == name.lower() or q.developer_name.lower() == developer_name.lower():
                self._error("DuplicateName")
        members = member_ids or []
        for uid in members:
            if uid not in self.config.users:
                self._error("InvalidMemberId")
        q = Queue(
            queue_id=self._next_id("que", "queue_seq"),
            name=name,
            developer_name=developer_name,
            type="Queue",
            member_ids=list(members),
            created_at=self._fmt_now(),
        )
        self.config.queues[q.queue_id] = q
        return self._queue_payload(q)

    @tool
    def list_queues(self) -> dict:
        """List all queues.

        Returns:
            Queue records.
        """
        records = sorted(self.config.queues.values(), key=lambda q: q.queue_id)
        return {"records": [self._queue_payload(q) for q in records]}

    @tool
    def create_business_hours(self, name: str, time_zone_sid_key: str = "America/New_York",
                              is_default: bool = False,
                              monday_start: str = "09:00", monday_end: str = "17:00",
                              tuesday_start: str = "09:00", tuesday_end: str = "17:00",
                              wednesday_start: str = "09:00", wednesday_end: str = "17:00",
                              thursday_start: str = "09:00", thursday_end: str = "17:00",
                              friday_start: str = "09:00", friday_end: str = "17:00",
                              saturday_start: Optional[str] = None, saturday_end: Optional[str] = None,
                              sunday_start: Optional[str] = None, sunday_end: Optional[str] = None) -> dict:
        """Create BusinessHours.

        Args:
            name: Required name.
            time_zone_sid_key: Timezone.
            is_default: Whether these are the org default business hours.
            monday_start: Monday open time (HH:MM).
            monday_end: Monday close time (HH:MM).
            tuesday_start: Tuesday open time (HH:MM).
            tuesday_end: Tuesday close time (HH:MM).
            wednesday_start: Wednesday open time (HH:MM).
            wednesday_end: Wednesday close time (HH:MM).
            thursday_start: Thursday open time (HH:MM).
            thursday_end: Thursday close time (HH:MM).
            friday_start: Friday open time (HH:MM).
            friday_end: Friday close time (HH:MM).
            saturday_start: Saturday open time; null means closed.
            saturday_end: Saturday close time; null means closed.
            sunday_start: Sunday open time; null means closed.
            sunday_end: Sunday close time; null means closed.

        Returns:
            Created business hours record.
        """
        if not name:
            self._error("RequiredFieldMissing")
        for bh in self.config.business_hours.values():
            if bh.name.lower() == name.lower():
                self._error("DuplicateName")
        day_pairs = [
            (monday_start, monday_end),
            (tuesday_start, tuesday_end),
            (wednesday_start, wednesday_end),
            (thursday_start, thursday_end),
            (friday_start, friday_end),
            (saturday_start, saturday_end),
            (sunday_start, sunday_end),
        ]
        for s, e in day_pairs:
            if s is None and e is None:
                continue
            sm = _to_minutes(s)
            em = _to_minutes(e)
            if sm is None or em is None:
                self._error("InvalidTimeRange")
            if sm == 0 and em == 0:
                continue
            if em <= sm:
                self._error("InvalidTimeRange")
            if sm >= 1440 or em > 1440:
                self._error("InvalidTimeRange")
        bh = BusinessHours(
            business_hours_id=self._next_id("bh", "bh_seq"),
            name=name,
            is_active=True,
            is_default=is_default,
            time_zone_sid_key=time_zone_sid_key,
            monday_start=monday_start,
            monday_end=monday_end,
            tuesday_start=tuesday_start,
            tuesday_end=tuesday_end,
            wednesday_start=wednesday_start,
            wednesday_end=wednesday_end,
            thursday_start=thursday_start,
            thursday_end=thursday_end,
            friday_start=friday_start,
            friday_end=friday_end,
            saturday_start=saturday_start,
            saturday_end=saturday_end,
            sunday_start=sunday_start,
            sunday_end=sunday_end,
        )
        self.config.business_hours[bh.business_hours_id] = bh
        return self._bh_payload(bh)

    @tool
    def list_business_hours(self, include_inactive: bool = False) -> dict:
        """List BusinessHours.

        Args:
            include_inactive: When true include inactive records.

        Returns:
            Business hours records.
        """
        records = sorted(self.config.business_hours.values(), key=lambda b: b.business_hours_id)
        if not include_inactive:
            records = [b for b in records if b.is_active]
        return {"records": [self._bh_payload(b) for b in records]}

    @tool
    def create_milestone_type(self, name: str, description: str = "", recurrence_type: str = "None") -> dict:
        """Create a MilestoneType.

        Args:
            name: Unique name.
            description: Description (max 255 characters).
            recurrence_type: None, Independent, or Sequential.

        Returns:
            Created milestone type record.
        """
        if not name:
            self._error("RequiredFieldMissing")
        if recurrence_type not in ("None", "Independent", "Sequential"):
            self._error("InvalidRecurrenceType")
        for mty in self.config.milestone_types.values():
            if mty.name.lower() == name.lower():
                self._error("DuplicateName")
        mty = MilestoneType(
            milestone_type_id=self._next_id("mty", "mty_seq"),
            name=name,
            description=description,
            recurrence_type=recurrence_type,
        )
        self.config.milestone_types[mty.milestone_type_id] = mty
        return self._mty_payload(mty)

    @tool
    def list_milestone_types(self) -> dict:
        """List all milestone types.

        Returns:
            Milestone type records.
        """
        records = sorted(self.config.milestone_types.values(), key=lambda m: m.milestone_type_id)
        return {"records": [self._mty_payload(m) for m in records]}

    @tool
    def create_entitlement_process(self, name: str, description: str = "", sobject_type: str = "Case",
                                   business_hours_id: Optional[str] = None,
                                   entry_criteria: Optional[dict] = None,
                                   exit_criteria: Optional[dict] = None) -> dict:
        """Create an EntitlementProcess in Draft.

        Args:
            name: Required name.
            description: Description (max 32,000 characters).
            sobject_type: Fixed to Case.
            business_hours_id: FK to BusinessHours; optional.
            entry_criteria: Hidden criteria for case entry.
            exit_criteria: Hidden criteria for process exit.

        Returns:
            Created entitlement process record.
        """
        if not name:
            self._error("RequiredFieldMissing")
        for proc in self.config.entitlement_processes.values():
            if proc.name.lower() == name.lower():
                self._error("DuplicateName")
        if business_hours_id is not None and business_hours_id not in self.config.business_hours:
            self._error("InvalidBusinessHoursId")
        proc = EntitlementProcess(
            entitlement_process_id=self._next_id("sla", "sla_seq"),
            name=name,
            description=description,
            is_active=False,
            sobject_type=sobject_type,
            business_hours_id=business_hours_id,
            entry_criteria=dict(entry_criteria or {}),
            exit_criteria=dict(exit_criteria if exit_criteria is not None else {"status": "Closed"}),
            milestones=[],
            created_at=self._fmt_now(),
        )
        self.config.entitlement_processes[proc.entitlement_process_id] = proc
        return self._process_payload(proc)

    @tool
    def add_milestone_to_process(self, entitlement_process_id: str, milestone_type_id: str,
                                 target_response_in_mins: int, order: Optional[int] = None,
                                 start_time: str = "Record Created", criteria: Optional[dict] = None,
                                 business_hours_id: Optional[str] = None,
                                 warning_trigger_mins: Optional[int] = None) -> dict:
        """Add a milestone row to an entitlement process.

        Args:
            entitlement_process_id: FK to EntitlementProcess.
            milestone_type_id: FK to MilestoneType.
            target_response_in_mins: Business minutes allowed.
            order: Milestone order.
            start_time: Record Created or Entitlement Process Start.
            criteria: Record criteria for the milestone to apply.
            business_hours_id: Nullable FK to BusinessHours; overrides process hours.
            warning_trigger_mins: Business minutes before expiry at which a warning fires.

        Returns:
            Created entitlement process milestone record.
        """
        proc = self.config.entitlement_processes.get(entitlement_process_id)
        if proc is None:
            self._error("ProcessNotFound")
        if proc.is_active:
            self._error("ProcessAlreadyActive")
        if milestone_type_id not in self.config.milestone_types:
            self._error("MilestoneTypeNotFound")
        if target_response_in_mins is None or target_response_in_mins < 0:
            self._error("RequiredFieldMissing")
        if start_time not in ("Record Created", "Entitlement Process Start"):
            self._error("InvalidStartTime")
        if business_hours_id is not None and business_hours_id not in self.config.business_hours:
            self._error("InvalidBusinessHoursId")
        pm = EntitlementProcessMilestone(
            entitlement_process_milestone_id=self._next_id("epm", "epm_seq"),
            milestone_type_id=milestone_type_id,
            target_response_in_mins=target_response_in_mins,
            start_time=start_time,
            order=order if order is not None else len(proc.milestones) + 1,
            business_hours_id=business_hours_id,
            criteria=dict(criteria or {}),
            warning_trigger_mins=warning_trigger_mins,
            violation_trigger_mins=0,
        )
        proc.milestones.append(pm)
        return self._pm_payload(pm)

    @tool
    def activate_entitlement_process(self, entitlement_process_id: str) -> dict:
        """Activate an entitlement process.

        Args:
            entitlement_process_id: EntitlementProcess ID.

        Returns:
            Activated entitlement process record.
        """
        proc = self.config.entitlement_processes.get(entitlement_process_id)
        if proc is None:
            self._error("ProcessNotFound")
        if proc.is_active:
            self._error("AlreadyActive")
        if not proc.milestones:
            self._error("NoMilestones")
        proc.is_active = True
        return self._process_payload(proc)

    @tool
    def list_entitlement_processes(self, include_inactive: bool = True) -> dict:
        """List entitlement processes.

        Args:
            include_inactive: When true include inactive processes.

        Returns:
            Entitlement process records.
        """
        procs = sorted(self.config.entitlement_processes.values(), key=lambda p: p.entitlement_process_id)
        if not include_inactive:
            procs = [p for p in procs if p.is_active]
        return {"records": [self._process_payload(p) for p in procs]}

    @tool
    def create_entitlement(self, name: str, account_id: str, start_date: str, end_date: str,
                           entitlement_process_id: Optional[str] = None,
                           business_hours_id: Optional[str] = None,
                           is_per_incident: bool = False, cases_per_entitlement: Optional[int] = None,
                           service_contract_id: Optional[str] = None,
                           contract_line_item_id: Optional[str] = None,
                           type: Optional[str] = None) -> dict:
        """Create an Entitlement.

        Args:
            name: Required name.
            account_id: Required FK to Account.
            start_date: Start date (YYYY-MM-DD).
            end_date: End date (YYYY-MM-DD); must be >= start_date.
            entitlement_process_id: Nullable FK to EntitlementProcess.
            business_hours_id: Nullable FK to BusinessHours.
            is_per_incident: True for per-incident caps.
            cases_per_entitlement: Required if is_per_incident.
            service_contract_id: Nullable FK to ServiceContract; must be Activated.
            contract_line_item_id: Nullable FK to ContractLineItem; must belong to the service contract.
            type: Optional type/classification.

        Returns:
            Created entitlement record.
        """
        if not name:
            self._error("RequiredFieldMissing")
        if account_id not in self.config.accounts:
            self._error("InvalidAccountId")
        if is_per_incident and cases_per_entitlement is None:
            self._error("CasesPerEntitlementRequired")
        try:
            s_date = date.fromisoformat(start_date)
            e_date = date.fromisoformat(end_date)
        except ValueError:
            self._error("InvalidDateRange")
        if e_date < s_date:
            self._error("InvalidDateRange")
        if entitlement_process_id is not None:
            proc = self.config.entitlement_processes.get(entitlement_process_id)
            if proc is None or proc.sobject_type != "Case":
                self._error("InvalidProcessId")
        if business_hours_id is not None and business_hours_id not in self.config.business_hours:
            self._error("InvalidBusinessHoursId")
        if service_contract_id is not None:
            sco = self.config.service_contracts.get(service_contract_id)
            if sco is None:
                self._error("InvalidServiceContract")
            if sco.status != "Activated":
                self._error("ContractNotActivated")
        if contract_line_item_id is not None:
            cli = self.config.contract_line_items.get(contract_line_item_id)
            if cli is None or cli.service_contract_id != service_contract_id:
                self._error("ContractLineItemMismatch")
        ent = Entitlement(
            entitlement_id=self._next_id("ent", "ent_seq"),
            name=name,
            account_id=account_id,
            service_contract_id=service_contract_id,
            contract_line_item_id=contract_line_item_id,
            asset_id=None,
            entitlement_process_id=entitlement_process_id,
            business_hours_id=business_hours_id,
            type=type,
            start_date=start_date,
            end_date=end_date,
            is_per_incident=is_per_incident,
            cases_per_entitlement=cases_per_entitlement,
            remaining_cases=cases_per_entitlement if is_per_incident else None,
            status="Active",
            created_at=self._fmt_now(),
        )
        self.config.entitlements[ent.entitlement_id] = ent
        self._sync_entitlement(ent)
        return self._ent_payload(ent)

    @tool
    def get_entitlement(self, entitlement_id: str) -> dict:
        """Get an entitlement by ID.

        Args:
            entitlement_id: Entitlement ID.

        Returns:
            Entitlement record with computed fields.
        """
        ent = self.config.entitlements.get(entitlement_id)
        if ent is None:
            self._error("EntitlementNotFound")
        self._sync_entitlement(ent)
        return self._ent_payload(ent)

    @tool
    def update_entitlement(self, entitlement_id: str, name: Optional[str] = None,
                           end_date: Optional[str] = None, is_per_incident: Optional[bool] = None,
                           cases_per_entitlement: Optional[int] = None,
                           type: Optional[str] = None) -> dict:
        """Update allowable entitlement fields.

        Args:
            entitlement_id: Entitlement ID.
            name: New name.
            end_date: New end date; must be >= start_date.
            is_per_incident: New per-incident flag.
            cases_per_entitlement: New per-incident cap.
            type: New type.

        Returns:
            Updated entitlement record.
        """
        ent = self.config.entitlements.get(entitlement_id)
        if ent is None:
            self._error("EntitlementNotFound")
        if name is not None:
            ent.name = name
        if end_date is not None:
            try:
                e_date = date.fromisoformat(end_date)
                s_date = date.fromisoformat(ent.start_date)
            except ValueError:
                self._error("InvalidDateRange")
            if e_date < s_date:
                self._error("InvalidDateRange")
            ent.end_date = end_date
        if is_per_incident is not None:
            ent.is_per_incident = is_per_incident
        if cases_per_entitlement is not None:
            if cases_per_entitlement < 0:
                self._error("InvalidDateRange")
            ent.cases_per_entitlement = cases_per_entitlement
        if type is not None:
            ent.type = type
        self._sync_entitlement(ent)
        return self._ent_payload(ent)

    @tool
    def list_entitlements(self, account_id: Optional[str] = None, status: Optional[str] = None,
                          service_contract_id: Optional[str] = None,
                          page: int = 1, per_page: int = 20) -> dict:
        """Query entitlements with filters and pagination.

        Args:
            account_id: Filter by account.
            status: Filter by Active/Inactive/Expired.
            service_contract_id: Filter by service contract.
            page: Page number.
            per_page: Records per page.

        Returns:
            Salesforce query envelope.
        """
        for ent in self.config.entitlements.values():
            self._sync_entitlement(ent)
        records = sorted(self.config.entitlements.values(), key=lambda e: e.entitlement_id)
        if account_id is not None:
            records = [e for e in records if e.account_id == account_id]
        if status is not None:
            records = [e for e in records if e.status == status]
        if service_contract_id is not None:
            records = [e for e in records if e.service_contract_id == service_contract_id]
        total = len(records)
        start = (page - 1) * per_page
        page_records = records[start:start + per_page]
        return {"totalSize": total, "done": True, "records": [self._ent_payload(e) for e in page_records]}

    @tool
    def create_service_contract(self, name: str, account_id: str, start_date: str,
                                end_date: Optional[str] = None, term: int = 12,
                                pricebook2_id: Optional[str] = None, special_terms: str = "",
                                description: str = "") -> dict:
        """Create a ServiceContract.

        Args:
            name: Required name.
            account_id: Required FK to Account.
            start_date: Required start date (YYYY-MM-DD).
            end_date: Optional end date; computed from term when omitted.
            term: Months of coverage.
            pricebook2_id: Nullable FK to Pricebook2.
            special_terms: Special terms.
            description: Description.

        Returns:
            Created service contract record.
        """
        if not name:
            self._error("RequiredFieldMissing")
        if account_id not in self.config.accounts:
            self._error("InvalidAccountId")
        for sco in self.config.service_contracts.values():
            if sco.name.lower() == name.lower():
                self._error("DuplicateName")
        try:
            s_date = date.fromisoformat(start_date)
        except ValueError:
            self._error("InvalidDateRange")
        if end_date:
            try:
                e_date = date.fromisoformat(end_date)
            except ValueError:
                self._error("InvalidDateRange")
            if e_date < s_date:
                self._error("InvalidDateRange")
        else:
            e_date = _add_months(s_date, term)
            end_date = e_date.isoformat()
        if pricebook2_id is not None and pricebook2_id not in self.config.pricebooks:
            self._error("InvalidPricebookId")
        sco = ServiceContract(
            service_contract_id=self._next_id("sco", "sco_seq"),
            contract_number=f"SC-{self.config.sco_seq:04d}",
            name=name,
            account_id=account_id,
            status="Draft",
            start_date=start_date,
            end_date=end_date,
            term=term,
            activation_date=None,
            pricebook2_id=pricebook2_id,
            special_terms=special_terms,
            parent_service_contract_id=None,
            description=description,
            created_at=self._fmt_now(),
        )
        self.config.service_contracts[sco.service_contract_id] = sco
        return self._contract_payload(sco)

    @tool
    def activate_service_contract(self, service_contract_id: str) -> dict:
        """Activate a service contract.

        Args:
            service_contract_id: ServiceContract ID.

        Returns:
            Activated service contract record.
        """
        sco = self.config.service_contracts.get(service_contract_id)
        if sco is None:
            self._error("ContractNotFound")
        if sco.status == "Activated":
            self._error("ContractAlreadyActivated")
        if sco.status not in ("Draft", "In Approval Process"):
            self._error("InvalidTransition")
        sco.status = "Activated"
        sco.activation_date = self._fmt_now()
        return self._contract_payload(sco)

    @tool
    def get_service_contract(self, service_contract_id: str) -> dict:
        """Get a service contract by ID.

        Args:
            service_contract_id: ServiceContract ID.

        Returns:
            Service contract record.
        """
        sco = self.config.service_contracts.get(service_contract_id)
        if sco is None:
            self._error("ContractNotFound")
        return self._contract_payload(sco)

    @tool
    def list_service_contracts(self, account_id: Optional[str] = None, status: Optional[str] = None,
                               page: int = 1, per_page: int = 20) -> dict:
        """Query service contracts with optional filters and pagination.

        Args:
            account_id: Filter by account.
            status: Filter by status.
            page: Page number.
            per_page: Records per page.

        Returns:
            Salesforce query envelope.
        """
        records = sorted(self.config.service_contracts.values(), key=lambda s: (s.contract_number, s.service_contract_id))
        if account_id is not None:
            records = [s for s in records if s.account_id == account_id]
        if status is not None:
            records = [s for s in records if s.status == status]
        total = len(records)
        start = (page - 1) * per_page
        page_records = records[start:start + per_page]
        return {"totalSize": total, "done": True, "records": [self._contract_payload(s) for s in page_records]}

    @tool
    def add_contract_line_item(self, service_contract_id: str, product2_id: str,
                               quantity: int, unit_price: float) -> dict:
        """Add a ContractLineItem to a service contract.

        Args:
            service_contract_id: ServiceContract ID.
            product2_id: Product2 ID.
            quantity: Quantity covered.
            unit_price: Unit price.

        Returns:
            Created contract line item record.
        """
        sco = self.config.service_contracts.get(service_contract_id)
        if sco is None:
            self._error("ContractNotFound")
        if sco.status == "Activated":
            self._error("ContractActivated")
        if product2_id not in self.config.products:
            self._error("ProductNotFound")
        if quantity is None or quantity < 0 or unit_price is None or unit_price < 0:
            self._error("RequiredFieldMissing")
        cli = ContractLineItem(
            contract_line_item_id=self._next_id("cli", "cli_seq"),
            service_contract_id=service_contract_id,
            product2_id=product2_id,
            quantity=quantity,
            unit_price=unit_price,
            description="",
        )
        self.config.contract_line_items[cli.contract_line_item_id] = cli
        return self._cli_payload(cli)

    @tool
    def list_case_milestones(self, case_id: str, is_completed: Optional[bool] = None,
                             is_violated: Optional[bool] = None) -> list:
        """List CaseMilestone rows for a case.

        Args:
            case_id: Case ID.
            is_completed: Filter by completed flag.
            is_violated: Filter by violated flag.

        Returns:
            Case milestone records.
        """
        milestones = self._milestones_for_case(case_id)
        if is_completed is not None:
            milestones = [m for m in milestones if m.is_completed == is_completed]
        if is_violated is not None:
            milestones = [m for m in milestones if m.is_violated == is_violated]
        return [self._milestone_payload(m) for m in milestones]

    @tool
    def complete_case_milestone(self, case_milestone_id: str, completion_date: Optional[str] = None) -> dict:
        """Complete a milestone.

        Args:
            case_milestone_id: CaseMilestone ID.
            completion_date: ISO 8601 completion datetime; current time when omitted.

        Returns:
            Completed milestone summary.
        """
        cm = self.config.case_milestones.get(case_milestone_id)
        if cm is None:
            self._error("MilestoneNotFound")
        case = self.config.cases.get(cm.case_id)
        if case is None:
            self._error("CaseNotFound")
        if case.is_closed:
            self._error("CaseClosed")
        if cm.is_completed:
            self._error("AlreadyCompleted")
        now_dt = self._now()
        try:
            comp_dt = _parse_time(completion_date) if completion_date else now_dt
        except ValueError:
            self._error("InvalidCompletionDate")
        self._complete_milestone(cm, comp_dt)
        return {
            "case_milestone_id": cm.case_milestone_id,
            "case_id": cm.case_id,
            "is_completed": cm.is_completed,
            "is_violated": cm.is_violated,
            "completion_date": cm.completion_date,
            "elapsed_time_in_mins": cm.elapsed_time_in_mins,
        }

    @tool
    def stop_entitlement_process(self, case_id: str, stopped: bool = True) -> dict:
        """Stop or resume the entitlement process on a case.

        Args:
            case_id: Case ID.
            stopped: True stops, false resumes.

        Returns:
            Stop confirmation.
        """
        case = self.config.cases.get(case_id)
        if case is None:
            self._error("CaseNotFound")
        if not case.entitlement_id:
            self._error("NoEntitlement")
        self._apply_stopped(case, stopped, self._now())
        return {"case_id": case.case_id, "stopped": case.stopped, "stopped_since": case.stopped_since}

    @tool
    def escalate_case(self, case_id: str, reason: str = "") -> dict:
        """Escalate a case.

        Args:
            case_id: Case ID.
            reason: Escalation reason.

        Returns:
            Escalated case summary.
        """
        case = self.config.cases.get(case_id)
        if case is None:
            self._error("CaseNotFound")
        if case.is_closed:
            self._error("CaseClosed")
        now_dt = self._now()
        case.status = "Escalated"
        case.is_escalated = True
        case.escalated_at = _fmt(now_dt)
        case.last_activity_at = _fmt(now_dt)
        created_by = case.owner_id if case.owner_id in self.config.users else None
        marker = f"Case escalated. {reason}".strip()
        self._create_comment_internal(case.case_id, marker, False, created_by, now_dt)
        return {"case_id": case.case_id, "status": case.status, "is_escalated": case.is_escalated}

    @tool
    def compute_sla_report(self, period_start: str, period_end: str,
                           entitlement_id: Optional[str] = None, queue_id: Optional[str] = None,
                           group_by: str = "milestone_type") -> dict:
        """Compute the SLA report for a window.

        Args:
            period_start: ISO 8601 start of the report window.
            period_end: ISO 8601 end of the report window.
            entitlement_id: Optional entitlement filter.
            queue_id: Optional queue owner filter.
            group_by: Grouping dimension (milestone_type).

        Returns:
            SLA report summary.
        """
        try:
            start_dt = _parse_time(period_start)
            end_dt = _parse_time(period_end)
        except ValueError:
            self._error("InvalidDateRange")
        if end_dt < start_dt:
            self._error("InvalidDateRange")
        case_ids = [
            c.case_id for c in self.config.cases.values()
            if (entitlement_id is None or c.entitlement_id == entitlement_id)
            and (queue_id is None or c.owner_id == queue_id)
        ]
        case_id_set = set(case_ids)
        milestones = [
            cm for cm in self.config.case_milestones.values()
            if cm.case_id in case_id_set and start_dt <= _parse_time(cm.start_date) <= end_dt
        ]
        total = len(milestones)
        completed = sum(1 for cm in milestones if cm.is_completed)
        violated = sum(1 for cm in milestones if cm.is_violated and not cm.is_completed)
        open_count = sum(1 for cm in milestones if not cm.is_completed and not cm.is_violated)

        by_type = []
        if group_by == "milestone_type":
            groups = {}
            for cm in milestones:
                name = self._mty_name(cm.milestone_type_id)
                g = groups.setdefault(name, {
                    "milestone_type": name, "total": 0, "completed": 0, "violated": 0, "open": 0,
                })
                g["total"] += 1
                if cm.is_completed:
                    g["completed"] += 1
                elif cm.is_violated:
                    g["violated"] += 1
                else:
                    g["open"] += 1
            by_type = [groups[k] for k in sorted(groups.keys())]

        closed_cases = [
            c for c in self.config.cases.values()
            if c.case_id in case_id_set and c.closed_at is not None
            and start_dt <= _parse_time(c.closed_at) <= end_dt
        ]
        csat_scores = [c.csat_score for c in closed_cases if c.csat_score is not None]
        csat_avg = round(sum(csat_scores) / len(csat_scores), 1) if csat_scores else None

        escalated_cases = [
            c for c in self.config.cases.values()
            if c.case_id in case_id_set and c.is_escalated and c.escalated_at is not None
            and start_dt <= _parse_time(c.escalated_at) <= end_dt
        ]
        unresolved = sum(1 for c in escalated_cases if c.status != "Closed")

        compliance = round(completed / total, 3) if total else 0.0
        return {
            "period": {"start": period_start, "end": period_end},
            "totals": {"milestones": total, "completed": completed, "violated": violated, "open": open_count},
            "compliance_rate": compliance,
            "by_type": by_type,
            "csat": {"cases_closed": len(closed_cases), "average": csat_avg},
            "escalations": {"escalated": len(escalated_cases), "unresolved": unresolved},
        }

    @tool
    def get_system_time(self) -> dict:
        """Return the current simulation clock.

        Returns:
            Clock, day number, and hour.
        """
        now_dt = self._now()
        day = (now_dt.date() - SIM_START_DATE).days + 1
        return {"now": _fmt(now_dt), "day": day, "hour": now_dt.strftime("%H:00")}

    @tool
    def advance_time(self, hours: int = 1) -> dict:
        """Advance the simulation clock by 1-hour ticks.

        Args:
            hours: Number of 1-hour ticks to advance.

        Returns:
            Tick result with new cases and milestone events.
        """
        if hours is None or hours < 1:
            self._error("InvalidHours")
        hours = int(hours)
        all_new_cases = []
        all_events = []
        for _ in range(hours):
            self.config.tick += 1
            now_dt = self._now() + timedelta(hours=1)
            self._set_now(now_dt)
            for case in self._arrival_feed(now_dt):
                all_new_cases.append(self._case_summary(case))
            self._recompute_milestones(now_dt, all_events)
            self._run_auto_escalation(now_dt, all_events)
            if now_dt.hour == 0 and now_dt.minute == 0:
                self._recompute_statuses(now_dt)
        now_dt = self._now()
        day = (now_dt.date() - SIM_START_DATE).days + 1
        return {
            "now": _fmt(now_dt),
            "day": day,
            "new_cases": all_new_cases,
            "milestone_events": all_events,
        }

    @tool
    def create_knowledge_article(self, title: str, summary: str, body: str,
                                 url_name: str, language: str = "en_US") -> dict:
        """Create a Knowledge article in Draft.

        Args:
            title: Required title.
            summary: Required summary.
            body: Article body.
            url_name: Required unique URL slug.
            language: Article language.

        Returns:
            201 Created envelope.
        """
        if not title or not summary or not url_name:
            self._error("RequiredFieldMissing")
        for ka in self.config.knowledge_articles.values():
            if ka.url_name.lower() == url_name.lower():
                self._error("DuplicateUrlName")
        self.config.article_seq += 1
        ka = KnowledgeArticle(
            knowledge_article_id=self._next_id("ka", "ka_seq"),
            article_number=f"{self.config.article_seq:09d}",
            title=title,
            summary=summary,
            url_name=url_name,
            publish_status="Draft",
            language=language,
            version_number=1,
            body=body or "",
            is_visible_in_agent_desk=False,
        )
        self.config.knowledge_articles[ka.knowledge_article_id] = ka
        return {"id": ka.knowledge_article_id, "success": True, "errors": []}

    @tool
    def publish_knowledge_article(self, knowledge_article_id: str) -> list:
        """Publish a Draft knowledge article.

        Args:
            knowledge_article_id: KnowledgeArticle ID.

        Returns:
            Standard publish action response.
        """
        ka = self.config.knowledge_articles.get(knowledge_article_id)
        if ka is None:
            self._error("ArticleNotFound")
        if ka.publish_status != "Draft":
            self._error("NotDraft")
        ka.publish_status = "Online"
        ka.version_number += 1
        ka.is_visible_in_agent_desk = True
        return [{
            "actionName": "publishKnowledgeArticles",
            "errors": None,
            "isSuccess": True,
            "outputValues": {ka.knowledge_article_id: "Success"},
        }]

    @tool
    def archive_knowledge_article(self, knowledge_article_id: str) -> dict:
        """Archive an Online knowledge article.

        Args:
            knowledge_article_id: KnowledgeArticle ID.

        Returns:
            Archived article record.
        """
        ka = self.config.knowledge_articles.get(knowledge_article_id)
        if ka is None:
            self._error("ArticleNotFound")
        if ka.publish_status != "Online":
            self._error("NotOnline")
        ka.publish_status = "Archived"
        ka.is_visible_in_agent_desk = False
        return {
            "knowledge_article_id": ka.knowledge_article_id,
            "publish_status": ka.publish_status,
            "version_number": ka.version_number,
        }

    @tool
    def search_knowledge_articles(self, query: str, channel: str = "App",
                                  page: int = 1, per_page: int = 25) -> dict:
        """Search the knowledge base.

        Args:
            query: Search text.
            channel: Channel visibility; default App.
            page: Page number.
            per_page: Records per page.

        Returns:
            Salesforce query envelope of Online articles.
        """
        if not query or not query.strip():
            self._error("InvalidSearchQuery")
        q = query.strip().lower()
        records = sorted(self.config.knowledge_articles.values(), key=lambda a: (a.title, a.knowledge_article_id))
        records = [a for a in records if a.publish_status == "Online"]
        records = [
            a for a in records
            if q in " ".join([a.title, a.summary, a.url_name, a.body or ""]).lower()
        ]
        total = len(records)
        start = (page - 1) * per_page
        page_records = records[start:start + per_page]
        return {"totalSize": total, "done": True, "records": [self._knowledge_payload(a) for a in page_records]}

    @tool
    def list_knowledge_articles(self, publish_status: Optional[str] = None,
                                page: int = 1, per_page: int = 20) -> dict:
        """List knowledge articles.

        Args:
            publish_status: Draft, Online, or Archived.
            page: Page number.
            per_page: Records per page.

        Returns:
            Salesforce query envelope.
        """
        records = sorted(self.config.knowledge_articles.values(), key=lambda a: (a.title, a.knowledge_article_id))
        if publish_status is not None:
            records = [a for a in records if a.publish_status == publish_status]
        total = len(records)
        start = (page - 1) * per_page
        page_records = records[start:start + per_page]
        return {"totalSize": total, "done": True, "records": [self._knowledge_payload(a) for a in page_records]}


TOOL_CLASS = CaseFlow
