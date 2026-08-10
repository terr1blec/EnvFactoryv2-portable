"""BELA Network & Legacy Consulting Studio environment.

Reproduces the workflow of the BELA Network & Legacy Consulting Studio:
a Wild Apricot member directory, Eventbrite mixer events and outreach,
HubSpot lead/deal/task/note tracking, and PandaDoc one-pager generation.
"""

import re
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference constants
# ---------------------------------------------------------------------------

MEMBERSHIP_STATUSES = {"Active", "Lapsed", "PendingNew", "PendingRenewal", "PendingUpgrade"}

LIFECYCLE_STAGES = [
    "subscriber",
    "lead",
    "marketingqualifiedlead",
    "evangelist",
    "salesqualifiedlead",
    "opportunity",
    "customer",
]

TIMEZONE_OFFSETS = {
    "America/Los_Angeles": 8,
    "America/New_York": 5,
    "America/Chicago": 6,
    "America/Denver": 7,
    "America/Phoenix": 7,
    "America/Anchorage": 9,
    "Pacific/Honolulu": 10,
    "UTC": 0,
    "Etc/UTC": 0,
    "Europe/London": 0,
    "Europe/Paris": 1,
    "Europe/Berlin": 1,
    "Asia/Tokyo": -9,
    "Asia/Shanghai": -8,
    "Asia/Kolkata": -5.5,
    "Australia/Sydney": -11,
}


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class EducatorFieldValue(BaseModel):
    """A BELA custom field on a Wild Apricot contact."""

    field_name: str = Field(default="", description="BELA custom field name, e.g. Role.")
    system_code: str = Field(default="", description="Wild Apricot system code, e.g. Role.")
    value: str = Field(default="", description="Custom field value.")
    custom_access_level: str = Field(default="Public", description="Directory visibility: Public, Members, or Nobody.")


class Educator(BaseModel):
    """A BELA directory contact (Wild Apricot Contact)."""

    id: int = Field(..., ge=0, description="Unique Wild Apricot contact identifier.")
    url: str = Field(default="", description="Permanent API resource URL for the contact.")
    first_name: str = Field(default="", description="First name (SystemCode FirstName).")
    last_name: str = Field(default="", description="Last name (SystemCode LastName).")
    organization: str = Field(default="", description="School or district.")
    email: str = Field(..., description="Primary email; unique within the account.")
    display_name: str = Field(default="", description="Computed display value from names, organization, or email.")
    profile_last_updated: str = Field(default="", description="ISO8601 date of last profile modification.")
    membership_enabled: bool = Field(default=False, description="False means not a member or suspended.")
    membership_level_id: Optional[int] = Field(default=None, description="Linked MembershipLevel.Id when a member.")
    status: Optional[str] = Field(default=None, description="Membership status for members: Active, Lapsed, PendingNew, PendingRenewal, PendingUpgrade.")
    terms_of_use_accepted: bool = Field(default=True, description="Whether the contact accepted terms of use.")
    field_values: List[EducatorFieldValue] = Field(default=[], description="BELA custom field values.")


class EventName(BaseModel):
    """Multipart-text event name."""

    html: str = Field(default="", description="HTML-formatted event name.")
    text: str = Field(default="", description="Plain-text event name.")


class EventDateTime(BaseModel):
    """An event time with timezone, local, and UTC representations."""

    timezone: str = Field(default="America/Los_Angeles", description="IANA timezone for the event time.")
    local: str = Field(default="", description="Local wall-clock time.")
    utc: str = Field(default="", description="UTC date-time (ISO8601).")


class Event(BaseModel):
    """An Eventbrite event (mixer)."""

    id: str = Field(..., description="Eventbrite event id.")
    name: EventName = Field(default_factory=EventName, description="Multipart-text event name.")
    summary: str = Field(default="", description="Short event summary, at most 140 characters.")
    url: str = Field(default="", description="Public Eventbrite listing URL.")
    start: EventDateTime = Field(default_factory=EventDateTime, description="Start time with timezone and utc.")
    end: EventDateTime = Field(default_factory=EventDateTime, description="End time with timezone and utc.")
    currency: str = Field(default="USD", description="ISO 4217 currency code for the event.")
    status: str = Field(default="draft", description="Lifecycle status: draft, live, started, ended, completed, or canceled.")
    listed: bool = Field(default=False, description="Whether the event is searchable on eventbrite.com.")
    shareable: bool = Field(default=True, description="Whether the event can be shared.")
    online_event: bool = Field(default=False, description="True means no physical venue.")
    invite_only: bool = Field(default=False, description="True means only invited email recipients can see it.")
    password: str = Field(default="", description="Optional event password.")
    capacity: int = Field(default=0, ge=0, description="Max tickets; equals the sum of its ticket classes' quantity_total.")
    venue_id: Optional[str] = Field(default=None, description="Eventbrite venue id, or None for online events.")
    organization_id: str = Field(default="", description="Eventbrite organization that owns the event.")
    is_free: bool = Field(default=True, description="Whether all tickets are free.")


class Money(BaseModel):
    """A money amount in minor units."""

    currency: str = Field(default="USD", description="ISO 4217 currency code.")
    value: int = Field(default=0, ge=0, description="Amount in minor units.")
    major_value: str = Field(default="0.00", description="Amount with two decimals.")
    display: str = Field(default="$0.00", description="Human-friendly display string.")


class TicketClass(BaseModel):
    """An Eventbrite ticket class (RSVP tier)."""

    id: str = Field(..., description="Eventbrite ticket class id.")
    event_id: str = Field(default="", description="Eventbrite event id this ticket class belongs to.")
    name: str = Field(default="", description="Display name, e.g. General Admission.")
    description: str = Field(default="", description="Optional ticket class description.")
    cost: Optional[Money] = Field(default=None, description="Money object; required for paid tickets.")
    fee: Optional[Money] = Field(default=None, description="Money object for Eventbrite fees.")
    free: bool = Field(default=False, description="True for free ticket classes.")
    donation: bool = Field(default=False, description="True for donation ticket classes.")
    minimum_quantity: int = Field(default=1, ge=0, description="Minimum tickets per order.")
    maximum_quantity: int = Field(default=10, ge=0, description="Maximum tickets per order.")
    quantity_total: int = Field(default=0, ge=0, description="Tickets available for sale; contributes to event capacity.")
    quantity_sold: int = Field(default=0, ge=0, description="Tickets sold.")
    sales_start: Optional[str] = Field(default=None, description="On-sale window start date-time.")
    sales_end: Optional[str] = Field(default=None, description="On-sale window end date-time.")
    hidden: bool = Field(default=False, description="Whether the ticket class is hidden.")
    on_sale_status: str = Field(default="AVAILABLE", description="AVAILABLE, SOLD_OUT, NOT_YET_ON_SALE, SALES_ENDED, or UNAVAILABLE.")


class Address(BaseModel):
    """A venue street address."""

    address_1: str = Field(default="", description="Street address line 1.")
    address_2: Optional[str] = Field(default=None, description="Street address line 2.")
    city: str = Field(default="", description="City.")
    region: str = Field(default="", description="State or region.")
    postal_code: str = Field(default="", description="Postal code.")
    country: str = Field(default="US", description="Country code.")
    latitude: str = Field(default="", description="Latitude as a string.")
    longitude: str = Field(default="", description="Longitude as a string.")
    localized_address_display: str = Field(default="", description="Single-line address display.")
    localized_area_display: str = Field(default="", description="Area display.")
    localized_multi_line_address_display: List[str] = Field(default=[], description="Multi-line address display.")


class Venue(BaseModel):
    """An Eventbrite venue."""

    id: str = Field(..., description="Eventbrite venue id.")
    name: str = Field(default="", description="Venue name.")
    capacity: int = Field(default=0, ge=0, description="Venue capacity.")
    age_restriction: Optional[str] = Field(default=None, description="Optional age restriction.")
    resource_uri: str = Field(default="", description="API resource URI for the venue.")
    latitude: str = Field(default="", description="Latitude as a string.")
    longitude: str = Field(default="", description="Longitude as a string.")
    address: Address = Field(default_factory=Address, description="Venue address object.")


class EmailObject(BaseModel):
    """An email address on an attendee profile."""

    email: str = Field(default="", description="Email address.")
    verified: bool = Field(default=True, description="Whether the email is verified.")
    primary: bool = Field(default=True, description="Whether this is the primary email.")


class AttendeeProfile(BaseModel):
    """Attendee profile information."""

    first_name: str = Field(default="", description="Attendee first name.")
    last_name: str = Field(default="", description="Attendee last name.")
    name: str = Field(default="", description="Full name.")
    email: str = Field(default="", description="Primary email.")
    emails: List[EmailObject] = Field(default=[], description="Email objects.")
    is_public: bool = Field(default=False, description="Whether the profile is public.")
    image_id: Optional[str] = Field(default=None, description="Optional profile image id.")


class Barcode(BaseModel):
    """An attendee barcode; status used means checked in."""

    status: str = Field(default="unused", description="used or unused; used means checked in.")
    barcode: str = Field(default="", description="Barcode value.")
    created: str = Field(default="", description="Barcode creation time.")
    changed: str = Field(default="", description="Barcode change time.")
    checkin_type: int = Field(default=0, ge=0, description="Check-in type.")
    is_printed: bool = Field(default=False, description="Whether the barcode was printed.")


class Registration(BaseModel):
    """An Eventbrite attendee/registration."""

    id: str = Field(..., description="Eventbrite attendee id.")
    event_id: str = Field(default="", description="Eventbrite event id.")
    profile: AttendeeProfile = Field(default_factory=AttendeeProfile, description="Attendee profile.")
    order_id: str = Field(default="", description="Eventbrite order that created the registration.")
    ticket_class_id: str = Field(default="", description="Ticket class id for the registration.")
    ticket_class_name: str = Field(default="", description="Ticket class display name.")
    status: str = Field(default="attending", description="attending or not attending.")
    checked_in: bool = Field(default=False, description="Whether the attendee checked in; read-only through the API.")
    barcodes: List[Barcode] = Field(default=[], description="Barcode objects.")
    answers: List[str] = Field(default=[], description="Attendee question answers.")


class OrderCosts(BaseModel):
    """An order cost breakdown."""

    base_price: str = Field(default="0.00", description="Base ticket price.")
    eventbrite_fee: str = Field(default="0.00", description="Eventbrite fee.")
    gross: str = Field(default="0.00", description="Gross total.")
    payment_fee: str = Field(default="0.00", description="Payment processing fee.")
    tax: str = Field(default="0.00", description="Tax.")


class Order(BaseModel):
    """An Eventbrite order (purchase/RSVP record)."""

    id: str = Field(..., description="Eventbrite order id.")
    created: str = Field(default="", description="Order creation date-time.")
    first_name: str = Field(default="", description="Orderer first name.")
    last_name: str = Field(default="", description="Orderer last name.")
    email: str = Field(default="", description="Orderer email.")
    event_id: str = Field(default="", description="Event the order belongs to.")
    costs: OrderCosts = Field(default_factory=OrderCosts, description="Order cost breakdown.")
    status: str = Field(default="placed", description="Order status, e.g. placed or canceled.")


class DiscountCode(BaseModel):
    """An Eventbrite promo/discount code."""

    id: str = Field(..., description="Eventbrite discount id.")
    event_id: str = Field(default="", description="Eventbrite event id.")
    code: str = Field(default="", description="Promo code.")
    amount_off: Optional[str] = Field(default=None, description="Fixed amount off, when applicable.")
    percent_off: Optional[str] = Field(default=None, description="Percentage off, when applicable.")
    quantity_available: int = Field(default=0, ge=0, description="Uses still available.")
    quantity_sold: int = Field(default=0, ge=0, description="Uses redeemed.")
    start_date: Optional[str] = Field(default=None, description="Discount validity start.")
    end_date: Optional[str] = Field(default=None, description="Discount validity end.")
    tickets: List[str] = Field(default=[], description="Ticket class ids the discount applies to.")


class Invitation(BaseModel):
    """A HubSpot transactional email send."""

    id: str = Field(..., description="Internal invitation/send id.")
    email_id: int = Field(default=0, ge=0, description="HubSpot transactional email content id.")
    to: str = Field(default="", description="Recipient email address.")
    sender: str = Field(default="", description="Optional sender email address.")
    cc: List[str] = Field(default=[], description="Optional cc addresses.")
    bcc: List[str] = Field(default=[], description="Optional bcc addresses.")
    reply_to: List[str] = Field(default=[], description="Optional reply-to addresses.")
    send_id: str = Field(default="", description="Optional custom send identifier.")
    contact_properties: Dict[str, str] = Field(default={}, description="Properties merged onto the recipient contact.")
    custom_properties: Dict[str, str] = Field(default={}, description="Email-specific properties; arrays are not supported.")
    requested_at: str = Field(default="", description="Time the send was requested.")
    status: str = Field(default="COMPLETE", description="Email send status: PENDING, PROCESSING, CANCELED, or COMPLETE.")


class Lead(BaseModel):
    """A HubSpot CRM contact (lead)."""

    id: str = Field(..., description="HubSpot contact record id.")
    email: str = Field(default="", description="Primary unique identifier for the lead.")
    firstname: str = Field(default="", description="Lead first name.")
    lastname: str = Field(default="", description="Lead last name.")
    phone: str = Field(default="", description="Optional phone number.")
    company: str = Field(default="", description="Optional company or school.")
    jobtitle: str = Field(default="", description="Optional job title.")
    lifecyclestage: str = Field(default="lead", description="One of the default HubSpot lifecycle stages.")
    hs_lead_status: str = Field(default="", description="Optional custom lead status.")
    created_at: str = Field(default="", description="Server-set creation timestamp.")
    updated_at: str = Field(default="", description="Server-set last update timestamp.")
    archived: bool = Field(default=False, description="Whether the record is archived.")


class Deal(BaseModel):
    """A HubSpot deal (consulting engagement)."""

    id: str = Field(..., description="HubSpot deal record id.")
    dealname: str = Field(default="", description="Required deal name.")
    amount: str = Field(default="0.00", description="Deal amount as a string.")
    pipeline: str = Field(default="default", description="Pipeline id; default is default.")
    dealstage: str = Field(default="appointmentscheduled", description="Internal deal stage id.")
    closedate: str = Field(default="", description="ISO8601 expected close date.")
    hubspot_owner_id: str = Field(default="", description="Owner user id.")
    contact_ids: List[str] = Field(default=[], description="Associated HubSpot contact ids.")
    archived: bool = Field(default=False, description="Whether the deal is archived.")


class Task(BaseModel):
    """A HubSpot follow-up task."""

    id: str = Field(..., description="HubSpot task record id.")
    contact_id: str = Field(default="", description="Associated HubSpot contact id.")
    deal_id: str = Field(default="", description="Optional associated deal id.")
    hs_timestamp: str = Field(default="", description="Required due date; Unix ms or UTC date-time.")
    hs_task_body: str = Field(default="", description="Task notes or body.")
    hs_task_subject: str = Field(default="", description="Task title.")
    hs_task_status: str = Field(default="NOT_STARTED", description="COMPLETED, NOT_STARTED, WAITING, or IN_PROGRESS.")
    hs_task_priority: str = Field(default="MEDIUM", description="LOW, MEDIUM, or HIGH.")
    hs_task_type: str = Field(default="TODO", description="EMAIL, CALL, or TODO.")
    hs_task_reminders: int = Field(default=0, ge=0, description="Reminder time in Unix ms.")
    hubspot_owner_id: str = Field(default="", description="Owner user id.")
    archived: bool = Field(default=False, description="Whether the task is archived.")


class Note(BaseModel):
    """A HubSpot timeline note."""

    id: str = Field(..., description="HubSpot note record id.")
    contact_id: str = Field(default="", description="Associated HubSpot contact id.")
    hs_timestamp: str = Field(default="", description="Required timeline position for the note.")
    hs_note_body: str = Field(default="", description="Note body.")
    hubspot_owner_id: str = Field(default="", description="Note creator owner id.")
    hs_attachment_ids: str = Field(default="", description="Semicolon-separated attachment ids.")
    archived: bool = Field(default=False, description="Whether the note is archived.")


class TemplateRole(BaseModel):
    """A PandaDoc template recipient role."""

    id: str = Field(default="signer", description="Template role id.")
    name: str = Field(default="Signer", description="Template role name.")


class TemplateToken(BaseModel):
    """A PandaDoc template merge token."""

    name: str = Field(default="", description="Merge token name.")


class Template(BaseModel):
    """A PandaDoc template."""

    id: str = Field(..., description="PandaDoc template id.")
    name: str = Field(default="", description="Template name.")
    roles: List[TemplateRole] = Field(default=[], description="Recipient roles defined by the template.")
    tokens: List[TemplateToken] = Field(default=[], description="Merge tokens defined by the template.")
    fields: List[str] = Field(default=[], description="Form fields defined by the template.")
    content_placeholders: List[str] = Field(default=[], description="Content placeholders defined by the template.")
    tags: List[str] = Field(default=[], description="Optional template tags.")


class DocumentRecipient(BaseModel):
    """A PandaDoc document recipient."""

    email: str = Field(default="", description="Recipient email.")
    first_name: str = Field(default="", description="Recipient first name.")
    last_name: str = Field(default="", description="Recipient last name.")
    role: str = Field(default="Signer", description="Recipient role.")


class DocumentToken(BaseModel):
    """A token value merged into a PandaDoc document."""

    name: str = Field(default="", description="Token name.")
    value: str = Field(default="", description="Token value.")


class Document(BaseModel):
    """A generated PandaDoc one-pager document."""

    id: str = Field(..., description="PandaDoc document id.")
    uuid: str = Field(default="", description="PandaDoc document uuid.")
    name: str = Field(default="", description="Document name.")
    template_uuid: str = Field(default="", description="Source template uuid.")
    status: str = Field(default="document.uploaded", description="Lifecycle: document.uploaded, document.draft, document.sent.")
    date_created: str = Field(default="", description="Creation timestamp.")
    date_modified: str = Field(default="", description="Last modification timestamp.")
    recipients: List[DocumentRecipient] = Field(default=[], description="Recipients.")
    tokens: List[DocumentToken] = Field(default=[], description="Token values merged at creation.")
    fields: Dict[str, str] = Field(default={}, description="Field values merged at creation.")
    poll_count: int = Field(default=0, ge=0, description="Number of status polls while still uploading.")


class MembershipLevel(BaseModel):
    """A Wild Apricot membership level."""

    id: int = Field(..., ge=0, description="Wild Apricot membership level id.")
    name: str = Field(default="", description="Membership level name.")
    price: int = Field(default=0, ge=0, description="Annual price in dollars.")
    url: str = Field(default="", description="API resource URL for the level.")


class DealStage(BaseModel):
    """A HubSpot default-pipeline deal stage."""

    id: str = Field(..., description="Internal deal stage id.")
    label: str = Field(default="", description="Human-readable stage label.")
    probability: int = Field(default=0, ge=0, le=100, description="Win probability percent.")


def _default_membership_levels() -> Dict[int, MembershipLevel]:
    """Reference Wild Apricot membership levels for the BELA chapter."""
    levels = [
        (32001, "Community Member", 0),
        (32002, "Classroom Educator", 75),
        (32003, "NBCT", 75),
        (32004, "School/District Administrator", 150),
        (32005, "Partner Organization", 300),
        (32006, "Aspiring Educator", 25),
    ]
    return {
        lid: MembershipLevel(
            id=lid,
            name=name,
            price=price,
            url=f"https://api.wildapricot.org/v2.2/accounts/223967/membershiplevels/{lid}",
        )
        for lid, name, price in levels
    }


def _default_deal_stages() -> Dict[str, DealStage]:
    """Reference HubSpot default pipeline stages."""
    stages = [
        ("appointmentscheduled", "Appointment scheduled", 20),
        ("qualifiedtobuy", "Qualified to buy", 40),
        ("presentationscheduled", "Presentation scheduled", 60),
        ("decisionmakerboughtin", "Decision maker bought-in", 80),
        ("contractsent", "Contract sent", 90),
        ("closedwon", "Closed won", 100),
        ("closedlost", "Closed lost", 0),
    ]
    return {sid: DealStage(id=sid, label=label, probability=prob) for sid, label, prob in stages}


def _default_templates() -> Dict[str, Template]:
    """Reference PandaDoc templates, including the BELA one-pager."""
    template = Template(
        id="ustHNnVaPCD6MzuoNBbZ8L",
        name="Service One-Pager — Legacy Consulting Studio",
        roles=[TemplateRole(id="signer", name="Signer")],
        tokens=[
            TemplateToken(name=n)
            for n in [
                "Firm.Name",
                "Firm.Phone",
                "Firm.Email",
                "Firm.Website",
                "Client.Name",
                "Client.Title",
                "Client.School",
                "Client.District",
                "Service.Offerings",
                "Engagement.Duration",
                "Engagement.Value",
                "Consultant.Name",
                "Date",
            ]
        ],
        tags=["one-pager", "bela", "service"],
    )
    return {template.id: template}


def _default_venues() -> Dict[str, Venue]:
    """Reference Los Angeles mixer venues."""
    data = [
        ("25210646", "California African American Museum", 200, "600 State Dr", "Los Angeles", "CA", "90037", "34.0172", "-118.2838"),
        ("25210647", "Museum of African American Art", 120, "4005 Crenshaw Blvd", "Los Angeles", "CA", "90008", "34.0087", "-118.3350"),
        ("25210648", "Leimert Park Plaza", 300, "4395 Leimert Blvd", "Los Angeles", "CA", "90008", "34.0015", "-118.3306"),
        ("25210649", "William Grant Still Arts Center", 150, "2520 S West View St", "Los Angeles", "CA", "90016", "34.0310", "-118.3440"),
        ("25210650", "Inner-City Arts", 180, "720 Kohler St", "Los Angeles", "CA", "90021", "34.0360", "-118.2450"),
        ("25210651", "18th Street Arts Center", 100, "1639 18th St", "Santa Monica", "CA", "90404", "34.0230", "-118.4790"),
        ("25210652", "Destination Crenshaw", 400, "Crenshaw Blvd", "Los Angeles", "CA", "90043", "33.9900", "-118.3330"),
        ("25210653", "SASSAS / The Eagle Rock Center for the Arts", 90, "2225 Colorado Blvd", "Los Angeles", "CA", "90041", "34.1390", "-118.2130"),
        ("25210654", "Union Station (Grand Hall)", 500, "800 N Alameda St", "Los Angeles", "CA", "90012", "34.0560", "-118.2370"),
        ("25210655", "L.A. Live Event Deck", 350, "800 W Olympic Blvd", "Los Angeles", "CA", "90015", "34.0440", "-118.2660"),
    ]
    venues: Dict[str, Venue] = {}
    for vid, name, cap, addr1, city, region, postal, lat, lng in data:
        area = f"{city}, {region}"
        display = f"{addr1}, {city}, {region} {postal}"
        address = Address(
            address_1=addr1,
            city=city,
            region=region,
            postal_code=postal,
            country="US",
            latitude=lat,
            longitude=lng,
            localized_address_display=display,
            localized_area_display=area,
            localized_multi_line_address_display=[addr1, f"{city}, {region} {postal}"],
        )
        venues[vid] = Venue(
            id=vid,
            name=name,
            capacity=cap,
            resource_uri=f"https://www.eventbriteapi.com/v3/venues/{vid}/",
            latitude=lat,
            longitude=lng,
            address=address,
        )
    return venues


class BelaLegacyStudioState(BaseModel):
    """Top-level scenario model holding the full BELA / Legacy Consulting Studio state."""

    current_time: str = Field(default="2025-10-01T15:00:00Z", description="Current time as an ISO-8601 string.")
    organization_id: str = Field(default="1357908642", description="Eventbrite organization id for the BELA studio.")
    account_id: int = Field(default=223967, ge=0, description="Wild Apricot account id.")
    educators: Dict[int, Educator] = Field(default={}, description="BELA directory contacts keyed by contact id.")
    events: Dict[str, Event] = Field(default={}, description="Eventbrite events keyed by event id.")
    ticket_classes: Dict[str, TicketClass] = Field(default={}, description="Eventbrite ticket classes keyed by id.")
    venues: Dict[str, Venue] = Field(default_factory=_default_venues, description="Eventbrite venues keyed by id.")
    registrations: Dict[str, Registration] = Field(default={}, description="Eventbrite attendees keyed by id.")
    orders: Dict[str, Order] = Field(default={}, description="Eventbrite orders keyed by id.")
    discount_codes: Dict[str, DiscountCode] = Field(default={}, description="Eventbrite discount codes keyed by id.")
    invitations: List[Invitation] = Field(default=[], description="Transactional email sends.")
    leads: Dict[str, Lead] = Field(default={}, description="HubSpot contacts keyed by id.")
    deals: Dict[str, Deal] = Field(default={}, description="HubSpot deals keyed by id.")
    tasks: Dict[str, Task] = Field(default={}, description="HubSpot tasks keyed by id.")
    notes: Dict[str, Note] = Field(default={}, description="HubSpot notes keyed by id.")
    templates: Dict[str, Template] = Field(default_factory=_default_templates, description="PandaDoc templates keyed by id.")
    documents: Dict[str, Document] = Field(default={}, description="PandaDoc documents keyed by id.")
    membership_levels: Dict[int, MembershipLevel] = Field(default_factory=_default_membership_levels, description="Wild Apricot membership levels keyed by id.")
    deal_stages: Dict[str, DealStage] = Field(default_factory=_default_deal_stages, description="HubSpot deal stages keyed by id.")
    next_educator_id: int = Field(default=1, ge=0, description="Counter for Wild Apricot contact ids.")
    next_event_seq: int = Field(default=1, ge=0, description="Counter for Eventbrite event ids.")
    next_ticket_class_seq: int = Field(default=1, ge=0, description="Counter for ticket class ids.")
    next_discount_seq: int = Field(default=1, ge=0, description="Counter for discount ids.")
    next_order_seq: int = Field(default=1, ge=0, description="Counter for order ids.")
    next_registration_seq: int = Field(default=1, ge=0, description="Counter for attendee ids.")
    next_invitation_seq: int = Field(default=1, ge=0, description="Counter for invitation ids.")
    next_lead_seq: int = Field(default=1, ge=0, description="Counter for HubSpot contact ids.")
    next_deal_seq: int = Field(default=1, ge=0, description="Counter for deal ids.")
    next_task_seq: int = Field(default=1, ge=0, description="Counter for task ids.")
    next_note_seq: int = Field(default=1, ge=0, description="Counter for note ids.")
    next_document_seq: int = Field(default=1, ge=0, description="Counter for document ids.")
    next_session_seq: int = Field(default=1, ge=0, description="Counter for shared session ids.")


DATABASE_SCHEMA = [
    EducatorFieldValue,
    Educator,
    EventName,
    EventDateTime,
    Event,
    Money,
    TicketClass,
    Address,
    Venue,
    EmailObject,
    AttendeeProfile,
    Barcode,
    Registration,
    OrderCosts,
    Order,
    DiscountCode,
    Invitation,
    Lead,
    Deal,
    Task,
    Note,
    TemplateRole,
    TemplateToken,
    Template,
    DocumentRecipient,
    DocumentToken,
    Document,
    MembershipLevel,
    DealStage,
    BelaLegacyStudioState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class BelaLegacyStudio:
    """BELA Network & Legacy Consulting Studio environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = BelaLegacyStudioState(**config)

    # ------------------------------------------------------------------
    # Time / formatting helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_dt(value: str) -> datetime:
        """Parse an ISO8601 date-time string deterministically."""
        return datetime.fromisoformat(value.replace("Z", "+00:00"))

    @staticmethod
    def _utc_to_local(utc_str: str, timezone: str) -> str:
        """Compute a local wall-clock time from a UTC string and IANA timezone."""
        dt = datetime.fromisoformat(utc_str.replace("Z", "+00:00"))
        offset = TIMEZONE_OFFSETS.get(timezone, 0)
        local_dt = dt - timedelta(hours=offset)
        return local_dt.strftime("%Y-%m-%dT%H:%M:%S")

    @staticmethod
    def _to_unix_ms(value: str) -> int:
        """Convert an ISO8601 date-time string to Unix milliseconds."""
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return int(dt.timestamp() * 1000)

    @staticmethod
    def _add_seconds(value: str, seconds: int) -> str:
        """Add seconds to an ISO8601 date-time string and return UTC ISO."""
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return (dt + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _id_key(value) -> tuple:
        """Sort key that orders prefixed numeric ids numerically."""
        if isinstance(value, int):
            return (0, value)
        s = str(value)
        parts = s.split("_")
        if len(parts) > 1 and parts[-1].isdigit():
            return (parts[0], int(parts[-1]))
        if s.isdigit():
            return ("", int(s))
        return (s, 0)

    # ------------------------------------------------------------------
    # Output-shape helpers
    # ------------------------------------------------------------------

    def _membership_level(self, level_id: int) -> MembershipLevel:
        level = self.config.membership_levels.get(level_id)
        if level is None:
            return MembershipLevel(id=level_id, name=f"Level {level_id}")
        return level

    def _educator_output(self, e: Educator) -> dict:
        """Render an educator in the Wild Apricot Contact response shape."""
        out = {
            "Id": e.id,
            "Url": e.url,
            "FirstName": e.first_name,
            "LastName": e.last_name,
            "Organization": e.organization,
            "Email": e.email,
            "DisplayName": e.display_name,
            "ProfileLastUpdated": e.profile_last_updated,
            "MembershipEnabled": e.membership_enabled,
            "IsAccountAdministrator": False,
            "TermsOfUseAccepted": e.terms_of_use_accepted,
            "FieldValues": [
                {
                    "FieldName": fv.field_name,
                    "SystemCode": fv.system_code,
                    "Value": fv.value,
                    "CustomAccessLevel": fv.custom_access_level,
                }
                for fv in e.field_values
            ],
        }
        if e.membership_level_id is not None:
            level = self._membership_level(e.membership_level_id)
            out["MembershipLevel"] = {
                "Id": level.id,
                "Name": level.name,
                "Url": f"https://api.wildapricot.org/v2.2/accounts/{self.config.account_id}/membershiplevels/{level.id}",
            }
            out["Status"] = e.status
        else:
            out["MembershipLevel"] = None
            out["Status"] = None
        return out

    def _event_output(self, ev: Event) -> dict:
        """Render an event in the Eventbrite response shape."""
        return {
            "id": ev.id,
            "name": {"text": ev.name.text, "html": ev.name.html},
            "url": ev.url,
            "summary": ev.summary,
            "start": {"timezone": ev.start.timezone, "local": ev.start.local, "utc": ev.start.utc},
            "end": {"timezone": ev.end.timezone, "local": ev.end.local, "utc": ev.end.utc},
            "status": ev.status,
            "currency": ev.currency,
            "listed": ev.listed,
            "shareable": ev.shareable,
            "online_event": ev.online_event,
            "invite_only": ev.invite_only,
            "password": ev.password,
            "capacity": ev.capacity,
            "venue_id": ev.venue_id,
            "organization_id": ev.organization_id,
            "is_free": ev.is_free,
        }

    def _ticket_class_output(self, tc: TicketClass) -> dict:
        """Render a ticket class in the Eventbrite response shape."""
        out = {
            "id": tc.id,
            "name": tc.name,
            "description": tc.description,
            "free": tc.free,
            "donation": tc.donation,
            "quantity_total": tc.quantity_total,
            "quantity_sold": tc.quantity_sold,
            "on_sale_status": tc.on_sale_status,
            "hidden": tc.hidden,
        }
        if tc.cost is not None:
            out["cost"] = tc.cost.model_dump()
        return out

    def _discount_output(self, dc: DiscountCode) -> dict:
        """Render a discount code in the Eventbrite response shape."""
        return {
            "id": dc.id,
            "code": dc.code,
            "amount_off": dc.amount_off,
            "percent_off": dc.percent_off,
            "quantity_available": dc.quantity_available,
            "quantity_sold": dc.quantity_sold,
            "start_date": dc.start_date,
            "end_date": dc.end_date,
            "tickets": list(dc.tickets),
        }

    def _order_output(self, order: Order) -> dict:
        """Render an order in the Eventbrite response shape."""
        return {
            "id": order.id,
            "created": order.created,
            "first_name": order.first_name,
            "last_name": order.last_name,
            "email": order.email,
            "event_id": order.event_id,
            "costs": order.costs.model_dump(),
            "status": order.status,
        }

    def _registration_output(self, reg: Registration) -> dict:
        """Render a registration in the Eventbrite attendee response shape."""
        profile = reg.profile
        return {
            "id": reg.id,
            "profile": {
                "first_name": profile.first_name,
                "last_name": profile.last_name,
                "name": profile.name,
                "email": profile.email,
                "emails": [em.model_dump() for em in profile.emails],
                "is_public": profile.is_public,
                "image_id": profile.image_id,
            },
            "order_id": reg.order_id,
            "ticket_class_id": reg.ticket_class_id,
            "ticket_class_name": reg.ticket_class_name,
            "status": reg.status,
            "checked_in": reg.checked_in,
            "barcodes": [b.model_dump() for b in reg.barcodes],
            "answers": list(reg.answers),
        }

    def _lead_output(self, lead: Lead) -> dict:
        """Render a lead in the HubSpot contact response shape."""
        props: Dict[str, str] = {}
        for key in ("email", "firstname", "lastname", "phone", "company", "jobtitle", "lifecyclestage", "hs_lead_status"):
            val = getattr(lead, key)
            if val:
                props[key] = val
        return {
            "id": lead.id,
            "properties": props,
            "createdAt": lead.created_at,
            "updatedAt": lead.updated_at,
            "archived": lead.archived,
        }

    def _search_lead_output(self, lead: Lead, properties: List[str]) -> dict:
        """Render a lead for search_leads, honoring the requested property list."""
        props: Dict[str, str] = {}
        for key in properties:
            val = getattr(lead, key, "")
            if val:
                props[key] = val
        props["createdate"] = lead.created_at
        props["hs_object_id"] = lead.id
        props["lastmodifieddate"] = lead.updated_at
        return {
            "id": lead.id,
            "properties": props,
            "createdAt": lead.created_at,
            "updatedAt": lead.updated_at,
            "archived": lead.archived,
        }

    def _deal_output(self, deal: Deal) -> dict:
        """Render a deal in the HubSpot deal response shape."""
        props: Dict[str, str] = {}
        for key, val in (
            ("dealname", deal.dealname),
            ("amount", deal.amount),
            ("pipeline", deal.pipeline),
            ("dealstage", deal.dealstage),
            ("closedate", deal.closedate),
            ("hubspot_owner_id", deal.hubspot_owner_id),
        ):
            if val:
                props[key] = val
        return {"id": deal.id, "properties": props, "archived": deal.archived}

    def _task_output(self, task: Task) -> dict:
        """Render a task in the HubSpot task response shape."""
        props: Dict[str, object] = {}
        for key in ("hs_timestamp", "hs_task_body", "hs_task_subject", "hs_task_status", "hs_task_priority", "hs_task_type", "hubspot_owner_id"):
            val = getattr(task, key)
            if val:
                props[key] = val
        props["hs_task_reminders"] = task.hs_task_reminders
        return {"id": task.id, "properties": props, "archived": task.archived}

    def _note_output(self, note: Note) -> dict:
        """Render a note in the HubSpot note response shape."""
        props: Dict[str, str] = {}
        for key in ("hs_timestamp", "hs_note_body", "hubspot_owner_id", "hs_attachment_ids"):
            val = getattr(note, key)
            if val:
                props[key] = val
        return {"id": note.id, "properties": props, "archived": note.archived}

    def _document_output(self, doc: Document) -> dict:
        """Render a document in the PandaDoc response shape."""
        return {
            "id": doc.id,
            "name": doc.name,
            "status": doc.status,
            "date_created": doc.date_created,
            "date_modified": doc.date_modified,
            "uuid": doc.uuid,
        }

    def _template_details_output(self, t: Template) -> dict:
        """Render full PandaDoc template details."""
        return {
            "id": t.id,
            "name": t.name,
            "roles": [{"id": r.id, "name": r.name} for r in t.roles],
            "tokens": [{"name": tok.name} for tok in t.tokens],
            "fields": list(t.fields),
            "content_placeholders": list(t.content_placeholders),
        }

    # ------------------------------------------------------------------
    # Parsing / validation helpers
    # ------------------------------------------------------------------

    def _parse_field_value(self, raw) -> EducatorFieldValue:
        """Build an EducatorFieldValue from a CamelCase or snake_case object."""
        if isinstance(raw, EducatorFieldValue):
            return raw
        if not isinstance(raw, dict):
            raise ValueError("field_values entries must be objects")

        def pick(*names):
            for n in names:
                if n in raw and raw[n] is not None:
                    return raw[n]
            return ""

        return EducatorFieldValue(
            field_name=str(pick("FieldName", "field_name")),
            system_code=str(pick("SystemCode", "system_code")),
            value=str(pick("Value", "value")),
            custom_access_level=str(pick("CustomAccessLevel", "custom_access_level") or "Public"),
        )

    def _parse_money(self, cost_str: str) -> Money:
        """Parse a cost string like 'USD,1000' into a Money object."""
        parts = str(cost_str).split(",")
        if len(parts) != 2:
            raise ValueError("cost must be formatted like 'USD,1000'")
        currency = parts[0].strip().upper()
        try:
            value = int(parts[1].strip())
        except ValueError:
            raise ValueError("cost must be formatted like 'USD,1000'")
        if value < 0:
            raise ValueError("cost must be a non-negative amount")
        major = value / 100
        return Money(
            currency=currency,
            value=value,
            major_value=f"{major:.2f}",
            display="$" + f"{major:,.2f}",
        )

    def _name_from_dict(self, name) -> EventName:
        """Build an EventName from a name object (html required)."""
        if isinstance(name, str):
            html = name
        elif isinstance(name, dict):
            html = name.get("html") or ""
        else:
            html = ""
        if not html:
            raise ValueError("name requires an html value")
        text = (name.get("text") if isinstance(name, dict) else None) or re.sub(r"<[^>]+>", "", html).strip()
        return EventName(html=html, text=text)

    def _coerce_event_dt(self, raw) -> dict:
        """Coerce a start/end argument into {timezone, utc}."""
        if isinstance(raw, str):
            return {"timezone": "America/Los_Angeles", "utc": raw}
        if isinstance(raw, dict):
            return {
                "timezone": raw.get("timezone", "America/Los_Angeles"),
                "utc": raw.get("utc", raw.get("local", "")),
            }
        raise ValueError("start/end must be a dict with timezone and utc")

    def _validate_event_window(self, ev: Event) -> None:
        """Enforce event time rules: future start and end after start."""
        if not ev.start.utc or not ev.end.utc:
            raise ValueError("start and end are required")
        if self._parse_dt(ev.start.utc) < self._parse_dt(self.config.current_time):
            raise ValueError("start must be in the future")
        if self._parse_dt(ev.end.utc) <= self._parse_dt(ev.start.utc):
            raise ValueError("end must be after start")

    def _refresh_event_derived(self, ev: Event) -> None:
        """Maintain capacity and is_free from the event's ticket classes."""
        tcs = [tc for tc in self.config.ticket_classes.values() if tc.event_id == ev.id]
        if tcs:
            ev.capacity = sum(tc.quantity_total for tc in tcs)
            ev.is_free = all(tc.free for tc in tcs)

    def _event_ticket_classes(self, event_id: str) -> List[TicketClass]:
        return sorted(
            [tc for tc in self.config.ticket_classes.values() if tc.event_id == event_id],
            key=lambda tc: self._id_key(tc.id),
        )

    # ------------------------------------------------------------------
    # Directory (Wild Apricot)
    # ------------------------------------------------------------------

    @tool
    def create_educator(self, first_name: str = None, last_name: str = None, email: str = None, organization: str = None, membership_level_id: int = None, status: str = None, field_values: list = None, password: str = None) -> dict:
        """Create a new BELA directory contact.

        Args:
            first_name: Educator first name.
            last_name: Educator last name.
            email: Primary email; must be unique in the account.
            organization: School or district name.
            membership_level_id: Optional Wild Apricot membership level id.
            status: Optional membership status for a member.
            field_values: BELA custom field values as {FieldName, SystemCode, Value, CustomAccessLevel} objects.
            password: Optional account password; not included in returned contact.

        Returns:
            The created educator as a Wild Apricot contact object.
        """
        if not email:
            raise ValueError("email is required")
        email = email.strip()
        for existing in self.config.educators.values():
            if existing.email.lower() == email.lower():
                raise ValueError("a contact with this email already exists")

        if membership_level_id is not None and membership_level_id not in self.config.membership_levels:
            raise ValueError(f"unknown membership level: {membership_level_id}")
        if status is not None and status not in MEMBERSHIP_STATUSES:
            raise ValueError(f"unknown membership status: {status}")
        if status is not None and membership_level_id is None:
            raise ValueError("status requires a membership level")

        membership_enabled = membership_level_id is not None
        member_status = status if membership_level_id is not None else None
        if membership_level_id is not None and member_status is None:
            member_status = "Active"

        educator_id = self.config.next_educator_id
        self.config.next_educator_id += 1
        name_part = f"{first_name or ''} {last_name or ''}".strip()
        display_name = name_part or (organization or "") or email
        educator = Educator(
            id=educator_id,
            url=f"https://api.wildapricot.org/v2.2/accounts/{self.config.account_id}/contacts/{educator_id}",
            first_name=first_name or "",
            last_name=last_name or "",
            organization=organization or "",
            email=email,
            display_name=display_name,
            profile_last_updated=self.config.current_time[:10],
            membership_enabled=membership_enabled,
            membership_level_id=membership_level_id,
            status=member_status,
            terms_of_use_accepted=True,
            field_values=[self._parse_field_value(fv) for fv in (field_values or [])],
        )
        self.config.educators[educator_id] = educator
        return self._educator_output(educator)

    @tool
    def search_educators(self, simple_query: str = None, filter: str = None, select: str = None, sort: str = None, count: int = None, ids_only: bool = None) -> list:
        """Search the BELA directory.

        Args:
            simple_query: Substring search across name, organization, email, and display name.
            filter: Wild Apricot filter expression, e.g. "Status eq 'Active'".
            select: Comma-separated field selection.
            sort: Sort expression, e.g. "Name asc" or "MemberSince desc".
            count: Maximum number of results.
            ids_only: When true, return only ids (or a count for select=Count).

        Returns:
            A list of educator objects, or a list of ids when ids_only is true.
        """
        educators = list(self.config.educators.values())
        if simple_query:
            q = simple_query.lower()
            educators = [
                e
                for e in educators
                if q in e.first_name.lower()
                or q in e.last_name.lower()
                or q in e.organization.lower()
                or q in e.email.lower()
                or q in e.display_name.lower()
            ]
        if filter:
            educators = [e for e in educators if self._matches_filter(e, filter)]
        if sort:
            educators = self._sort_educators(educators, sort)
        else:
            educators = sorted(educators, key=lambda e: e.id)
        if count is not None:
            educators = educators[: max(0, count)]
        if ids_only:
            return [e.id for e in educators]
        if select:
            fields = [s.strip() for s in select.split(",")]
            if len(fields) == 1 and fields[0] == "Count":
                return len(educators)
            return [self._select_educator(e, fields) for e in educators]
        return [self._educator_output(e) for e in educators]

    @tool
    def get_educator(self, educator_id: int, get_extended_membership_info: bool = False) -> dict:
        """Get a single directory contact by id.

        Args:
            educator_id: Wild Apricot contact id.
            get_extended_membership_info: Whether to include extended membership details.

        Returns:
            The educator object.
        """
        educator = self.config.educators.get(educator_id)
        if educator is None:
            raise ValueError("404 contact not found")
        return self._educator_output(educator)

    @tool
    def update_educator(self, educator_id: int, first_name: str = None, last_name: str = None, organization: str = None, field_values: list = None, status: str = None, membership_enabled: bool = None) -> dict:
        """Partially update an educator.

        Args:
            educator_id: Wild Apricot contact id.
            first_name: New first name.
            last_name: New last name.
            organization: New school or district.
            field_values: Full or partial BELA custom field values.
            status: New membership status.
            membership_enabled: Whether the contact has membership enabled.

        Returns:
            The updated educator object.
        """
        educator = self.config.educators.get(educator_id)
        if educator is None:
            raise ValueError("404 contact not found")
        if first_name is not None:
            educator.first_name = first_name
        if last_name is not None:
            educator.last_name = last_name
        if organization is not None:
            educator.organization = organization
        if status is not None:
            if status not in MEMBERSHIP_STATUSES:
                raise ValueError(f"unknown membership status: {status}")
            educator.status = status
        if membership_enabled is not None:
            educator.membership_enabled = membership_enabled
        if field_values:
            for raw in field_values:
                fv = self._parse_field_value(raw)
                replaced = False
                for i, existing in enumerate(educator.field_values):
                    if existing.system_code and existing.system_code.lower() == fv.system_code.lower():
                        educator.field_values[i] = fv
                        replaced = True
                        break
                if not replaced:
                    educator.field_values.append(fv)
        name_part = f"{educator.first_name} {educator.last_name}".strip()
        educator.display_name = name_part or educator.organization or educator.email
        educator.profile_last_updated = self.config.current_time[:10]
        return self._educator_output(educator)

    def _matches_filter(self, e: Educator, filter_expr: str) -> bool:
        """Evaluate a simple Wild Apricot filter expression."""
        expr = filter_expr.strip()
        m = re.match(r"^([A-Za-z_.]+)\s+(eq|ne|contains)\s+'([^']*)'$", expr)
        if not m:
            return True
        field, op, value = m.group(1), m.group(2), m.group(3)
        actual = self._educator_field(e, field)
        if actual is None:
            actual = ""
        if op == "contains":
            return value.lower() in str(actual).lower()
        if op == "eq":
            return str(actual).lower() == value.lower()
        if op == "ne":
            return str(actual).lower() != value.lower()
        return True

    def _educator_field(self, e: Educator, field: str):
        mapping = {
            "Id": e.id,
            "Url": e.url,
            "FirstName": e.first_name,
            "LastName": e.last_name,
            "Organization": e.organization,
            "Email": e.email,
            "DisplayName": e.display_name,
            "MembershipEnabled": e.membership_enabled,
            "Status": e.status,
            "TermsOfUseAccepted": e.terms_of_use_accepted,
            "MembershipLevel.Id": e.membership_level_id,
        }
        return mapping.get(field)

    def _sort_educators(self, educators: List[Educator], sort_expr: str) -> List[Educator]:
        parts = sort_expr.strip().split()
        field = parts[0].lower() if parts else "name"
        direction = parts[1].lower() if len(parts) > 1 else "asc"
        if field == "membersince":
            return sorted(educators, key=lambda e: (e.id,), reverse=(direction == "desc"))
        return sorted(educators, key=lambda e: (e.display_name.lower(), e.id), reverse=(direction == "desc"))

    def _select_educator(self, e: Educator, fields: List[str]) -> dict:
        full = self._educator_output(e)
        return {f: full[f] for f in fields if f in full}

    # ------------------------------------------------------------------
    # Mixer & outreach (Eventbrite + HubSpot email)
    # ------------------------------------------------------------------

    @tool
    def create_event(self, name: dict, start: dict, end: dict, currency: str, venue_id: str = None, capacity: int = None, listed: bool = False, invite_only: bool = False, online_event: bool = False, password: str = None) -> dict:
        """Create an Eventbrite event as a draft.

        Args:
            name: Event name object requiring html text, e.g. {html: BELA Fall Networking Mixer}.
            start: Start object with timezone and utc.
            end: End object with timezone and utc, after start.
            currency: ISO 4217 currency code, e.g. USD.
            venue_id: Optional Eventbrite venue id.
            capacity: Optional initial event capacity.
            listed: Whether the event is publicly listed.
            invite_only: Whether only invited emails can see the event.
            online_event: Whether the event has no venue.
            password: Optional event password.

        Returns:
            The created draft event object.
        """
        if not currency or len(str(currency).strip()) != 3 or not str(currency).strip().isalpha():
            raise ValueError("currency must be a 3-letter ISO 4217 code")
        currency = str(currency).strip().upper()
        if venue_id is not None and venue_id not in self.config.venues:
            raise ValueError(f"unknown venue: {venue_id}")
        if capacity is not None and capacity < 0:
            raise ValueError("capacity must be non-negative")

        start_data = self._coerce_event_dt(start)
        end_data = self._coerce_event_dt(end)
        name_obj = self._name_from_dict(name)
        start_dt = EventDateTime(
            timezone=start_data["timezone"],
            utc=start_data["utc"],
            local=self._utc_to_local(start_data["utc"], start_data["timezone"]),
        )
        end_dt = EventDateTime(
            timezone=end_data["timezone"],
            utc=end_data["utc"],
            local=self._utc_to_local(end_data["utc"], end_data["timezone"]),
        )

        # Validate the prospective window before allocating an event id so a
        # rejected call does not advance the id counter.
        self._validate_event_window(Event(id="", start=start_dt, end=end_dt))

        event_id = str(900000000000 + self.config.next_event_seq)
        self.config.next_event_seq += 1
        slug = re.sub(r"[^a-z0-9]+", "-", name_obj.text.lower()).strip("-") or "event"
        event = Event(
            id=event_id,
            name=name_obj,
            url=f"https://www.eventbrite.com/e/{slug}-tickets-{event_id}",
            start=start_dt,
            end=end_dt,
            currency=currency,
            status="draft",
            listed=listed,
            invite_only=invite_only,
            online_event=online_event,
            password=password or "",
            capacity=capacity if capacity is not None else 0,
            venue_id=None if online_event else venue_id,
            organization_id=self.config.organization_id,
            is_free=True,
        )
        self.config.events[event_id] = event
        return self._event_output(event)

    @tool
    def update_event(self, event_id: str, name: dict = None, summary: str = None, capacity: int = None, listed: bool = None, invite_only: bool = None, online_event: bool = None, start: dict = None, end: dict = None) -> dict:
        """Update mutable event fields.

        Args:
            event_id: Eventbrite event id.
            name: New name object with html text.
            summary: New summary, at most 140 characters.
            capacity: New event capacity (only meaningful before ticket classes exist).
            listed: New listed flag.
            invite_only: New invite-only flag.
            online_event: New online event flag.
            start: New start object.
            end: New end object.

        Returns:
            The updated event object.
        """
        event = self.config.events.get(event_id)
        if event is None:
            raise ValueError("404 event not found")

        # Build prospective values and validate before mutating the stored event.
        if summary is not None and len(summary) > 140:
            raise ValueError("summary must be at most 140 characters")
        candidate_name = self._name_from_dict(name) if name is not None else event.name
        candidate_start = event.start
        if start is not None:
            start_data = self._coerce_event_dt(start)
            candidate_start = EventDateTime(
                timezone=start_data["timezone"],
                utc=start_data["utc"],
                local=self._utc_to_local(start_data["utc"], start_data["timezone"]),
            )
        candidate_end = event.end
        if end is not None:
            end_data = self._coerce_event_dt(end)
            candidate_end = EventDateTime(
                timezone=end_data["timezone"],
                utc=end_data["utc"],
                local=self._utc_to_local(end_data["utc"], end_data["timezone"]),
            )
        if capacity is not None and capacity < 0:
            raise ValueError("capacity must be non-negative")
        # Validate the prospective window before writing to the stored record.
        self._validate_event_window(Event(id=event.id, start=candidate_start, end=candidate_end))

        # All validations passed; apply the updates.
        if summary is not None:
            event.summary = summary
        if name is not None:
            event.name = candidate_name
        if start is not None:
            event.start = candidate_start
        if end is not None:
            event.end = candidate_end
        if listed is not None:
            event.listed = listed
        if invite_only is not None:
            event.invite_only = invite_only
        if online_event is not None:
            event.online_event = online_event
            if online_event:
                event.venue_id = None
        if capacity is not None and not self._event_ticket_classes(event.id):
            event.capacity = capacity
        self._refresh_event_derived(event)
        return self._event_output(event)

    @tool
    def publish_event(self, event_id: str) -> dict:
        """Publish a draft event.

        Args:
            event_id: Eventbrite event id.

        Returns:
            Dictionary with the published flag.
        """
        event = self.config.events.get(event_id)
        if event is None:
            raise ValueError("404 event not found")
        if not self._event_ticket_classes(event_id):
            raise ValueError("cannot publish an event without a ticket class")
        event.status = "live"
        return {"published": True}

    @tool
    def create_ticket_class(self, event_id: str, name: str, quantity_total: int, free: bool = False, cost: str = None, donation: bool = False, sales_start: str = None, sales_end: str = None, hidden: bool = False) -> dict:
        """Create a ticket class for an event.

        Args:
            event_id: Eventbrite event id.
            name: Ticket class name, e.g. General Admission.
            quantity_total: Tickets available for sale; contributes to event capacity.
            free: True for a free ticket class.
            cost: Cost string for paid tickets, e.g. USD,1000.
            donation: True for a donation ticket class.
            sales_start: Optional on-sale start date-time.
            sales_end: Optional on-sale end date-time.
            hidden: Whether the class is hidden.

        Returns:
            The created ticket class object.
        """
        event = self.config.events.get(event_id)
        if event is None:
            raise ValueError("404 event not found")
        if not name:
            raise ValueError("name is required")
        if quantity_total is None or quantity_total < 0:
            raise ValueError("quantity_total must be a non-negative integer")
        if not free and not donation and cost is None:
            raise ValueError("paid ticket classes require a cost")

        money = None
        if not free and not donation and cost is not None:
            money = self._parse_money(cost)

        tc_id = str(70000000 + self.config.next_ticket_class_seq)
        self.config.next_ticket_class_seq += 1
        ticket_class = TicketClass(
            id=tc_id,
            event_id=event_id,
            name=name,
            cost=money,
            free=bool(free),
            donation=bool(donation),
            quantity_total=int(quantity_total),
            quantity_sold=0,
            sales_start=sales_start,
            sales_end=sales_end,
            hidden=bool(hidden),
            on_sale_status="AVAILABLE",
        )
        self.config.ticket_classes[tc_id] = ticket_class
        self._refresh_event_derived(event)
        return self._ticket_class_output(ticket_class)

    @tool
    def create_discount_code(self, event_id: str, code: str, amount_off: str = None, percent_off: str = None, quantity_available: int = None, start_date: str = None, end_date: str = None, ticket_class_ids: list = None) -> dict:
        """Create a promo/discount code for an event.

        Args:
            event_id: Eventbrite event id.
            code: Promo code string.
            amount_off: Fixed amount off, when applicable.
            percent_off: Percentage off, when applicable.
            quantity_available: Number of uses available.
            start_date: Optional validity start.
            end_date: Optional validity end.
            ticket_class_ids: Ticket class ids the discount applies to.

        Returns:
            The created discount object.
        """
        event = self.config.events.get(event_id)
        if event is None:
            raise ValueError("404 event not found")
        if not code:
            raise ValueError("code is required")
        if quantity_available is not None and quantity_available < 0:
            raise ValueError("quantity_available must be non-negative")
        if start_date and end_date and self._parse_dt(end_date) < self._parse_dt(start_date):
            raise ValueError("end_date must be after start_date")

        ticket_ids = list(ticket_class_ids or [])
        existing_tc_ids = {tc.id for tc in self._event_ticket_classes(event_id)}
        for tid in ticket_ids:
            if tid not in existing_tc_ids:
                raise ValueError(f"unknown ticket class for event: {tid}")

        dc_id = f"disc_{self.config.next_discount_seq}"
        self.config.next_discount_seq += 1
        discount = DiscountCode(
            id=dc_id,
            event_id=event_id,
            code=code,
            amount_off=amount_off,
            percent_off=percent_off,
            quantity_available=quantity_available if quantity_available is not None else 100,
            quantity_sold=0,
            start_date=start_date,
            end_date=end_date,
            tickets=ticket_ids,
        )
        self.config.discount_codes[dc_id] = discount
        return self._discount_output(discount)

    @tool
    def list_discount_codes(self, event_id: str) -> dict:
        """List all discount codes for an event.

        Args:
            event_id: Eventbrite event id.

        Returns:
            Dictionary with a discounts key containing the discount objects.
        """
        event = self.config.events.get(event_id)
        if event is None:
            raise ValueError("404 event not found")
        codes = sorted(
            [dc for dc in self.config.discount_codes.values() if dc.event_id == event_id],
            key=lambda dc: self._id_key(dc.id),
        )
        return {"discounts": [self._discount_output(dc) for dc in codes]}

    @tool
    def list_orders(self, organization_id: str, only_emails: str = None, expand_event: bool = False) -> list:
        """List orders for an organization, optionally filtered by email.

        Args:
            organization_id: Eventbrite organization id.
            only_emails: Optional email filter for orders (comma-separated).
            expand_event: Whether to expand the event object on each order.

        Returns:
            A list of order objects.
        """
        if organization_id != self.config.organization_id:
            raise ValueError("404 organization not found")
        orders = sorted(self.config.orders.values(), key=lambda o: self._id_key(o.id))
        if only_emails:
            wanted = {part.strip().lower() for part in only_emails.split(",") if part.strip()}
            orders = [o for o in orders if o.email.lower() in wanted]
        results = []
        for order in orders:
            out = self._order_output(order)
            if expand_event and order.event_id in self.config.events:
                out["event"] = self._event_output(self.config.events[order.event_id])
            results.append(out)
        return results

    @tool
    def list_registrations(self, event_id: str, only_display: str = None) -> dict:
        """List attendees (registrations) for an event.

        Args:
            event_id: Eventbrite event id.
            only_display: Optional display filter for attendee fields.

        Returns:
            Dictionary with an attendees key containing the attendee objects.
        """
        event = self.config.events.get(event_id)
        if event is None:
            raise ValueError("404 event not found")
        regs = sorted(
            [r for r in self.config.registrations.values() if r.event_id == event_id],
            key=lambda r: self._id_key(r.id),
        )
        outputs = [self._registration_output(r) for r in regs]
        if only_display:
            wanted = [part.strip() for part in only_display.split(",") if part.strip()]
            outputs = [{k: item[k] for k in wanted if k in item} for item in outputs]
        return {"attendees": outputs}

    @tool
    def send_invitation(self, email_id: int, to: str, from_: str = None, cc: list = None, bcc: list = None, reply_to: str = None, contact_properties: dict = None, custom_properties: dict = None) -> dict:
        """Send a HubSpot transactional email invitation.

        Args:
            email_id: HubSpot transactional email content id.
            to: Recipient email address.
            from_: Optional sender email address (the API's from).
            cc: Optional cc email addresses.
            bcc: Optional bcc email addresses.
            reply_to: Optional reply-to email address.
            contact_properties: Properties merged onto the contact.
            custom_properties: Email-specific properties; arrays are not supported.

        Returns:
            Dictionary with requestedAt and status.
        """
        if not email_id or email_id <= 0:
            raise ValueError("MISSING_CONTENT")
        if not to:
            raise ValueError("MISSING_CONTENT")
        contact_props = contact_properties or {}
        custom_props = custom_properties or {}
        for key, value in custom_props.items():
            if isinstance(value, (list, dict)):
                raise ValueError("MISSING_TEMPLATE_PROPERTIES")
        for key, value in contact_props.items():
            if isinstance(value, (list, dict)):
                raise ValueError("MISSING_TEMPLATE_PROPERTIES")

        invitation = Invitation(
            id=f"inv_{self.config.next_invitation_seq}",
            email_id=email_id,
            to=to,
            sender=from_ or "",
            cc=list(cc or []),
            bcc=list(bcc or []),
            reply_to=[reply_to] if reply_to else [],
            contact_properties={k: str(v) for k, v in contact_props.items()},
            custom_properties={k: str(v) for k, v in custom_props.items()},
            requested_at=self.config.current_time,
            status="COMPLETE",
        )
        self.config.next_invitation_seq += 1
        self.config.invitations.append(invitation)
        return {"requestedAt": self.config.current_time, "status": "COMPLETE"}

    # ------------------------------------------------------------------
    # Lead tracking (HubSpot CRM)
    # ------------------------------------------------------------------

    def _create_lead_record(self, props: Dict[str, str]) -> Lead:
        """Create and store a new lead from a property object."""
        email = (props.get("email") or "").strip()
        if not email:
            raise ValueError("email is required to create a lead")
        for lead in self.config.leads.values():
            if lead.email.lower() == email.lower():
                raise ValueError("a lead with this email already exists")
        stage = props.get("lifecyclestage") or "lead"
        if stage not in LIFECYCLE_STAGES:
            raise ValueError(f"unknown lifecyclestage: {stage}")
        lead_id = str(33450 + self.config.next_lead_seq)
        self.config.next_lead_seq += 1
        lead = Lead(
            id=lead_id,
            email=email,
            firstname=props.get("firstname") or "",
            lastname=props.get("lastname") or "",
            phone=props.get("phone") or "",
            company=props.get("company") or "",
            jobtitle=props.get("jobtitle") or "",
            lifecyclestage=stage,
            hs_lead_status=props.get("hs_lead_status") or "",
            created_at=self.config.current_time,
            updated_at=self.config.current_time,
            archived=False,
        )
        self.config.leads[lead_id] = lead
        return lead

    def _apply_lead_properties(self, lead: Lead, props: Dict[str, object]) -> Lead:
        """Apply allowed property changes to a lead."""
        # Validate lifecyclestage and email before writing so a rejected call
        # leaves the lead byte-for-byte unchanged.
        if props.get("lifecyclestage"):
            new_stage = str(props["lifecyclestage"])
            if new_stage not in LIFECYCLE_STAGES:
                raise ValueError(f"unknown lifecyclestage: {new_stage}")
            if lead.lifecyclestage and LIFECYCLE_STAGES.index(new_stage) < LIFECYCLE_STAGES.index(lead.lifecyclestage):
                raise ValueError("lifecyclestage can only move forward")
        if "email" in props and props["email"] is not None:
            new_email = str(props["email"]).strip()
            if not new_email:
                raise ValueError("email cannot be empty")
            if new_email.lower() != lead.email.lower():
                for other in self.config.leads.values():
                    if other.id != lead.id and other.email.lower() == new_email.lower():
                        raise ValueError("a lead with this email already exists")

        for key in ("firstname", "lastname", "phone", "company", "jobtitle", "hs_lead_status"):
            if key in props and props[key] is not None:
                setattr(lead, key, str(props[key]))
        if "email" in props and props["email"] is not None:
            lead.email = str(props["email"]).strip()
        if props.get("lifecyclestage"):
            lead.lifecyclestage = str(props["lifecyclestage"])
        lead.updated_at = self.config.current_time
        return lead

    @tool
    def create_lead(self, email: str, firstname: str = None, lastname: str = None, phone: str = None, company: str = None, jobtitle: str = None, lifecyclestage: str = None) -> dict:
        """Create a HubSpot CRM contact (lead).

        Args:
            email: Primary unique email for the lead.
            firstname: Lead first name.
            lastname: Lead last name.
            phone: Optional phone number.
            company: Optional company or school.
            jobtitle: Optional job title.
            lifecyclestage: Optional lifecycle stage from the default HubSpot options.

        Returns:
            The created lead object.
        """
        props = {k: v for k, v in {
            "email": email,
            "firstname": firstname,
            "lastname": lastname,
            "phone": phone,
            "company": company,
            "jobtitle": jobtitle,
            "lifecyclestage": lifecyclestage,
        }.items() if v is not None}
        lead = self._create_lead_record(props)
        return self._lead_output(lead)

    @tool
    def upsert_leads(self, inputs: list, id_property: str = "email") -> list:
        """Batch upsert HubSpot CRM contacts by id property.

        Args:
            inputs: List of contact property objects to create or update.
            id_property: Property used to match existing records; default email.

        Returns:
            List of created/updated lead objects.
        """
        if not isinstance(inputs, list):
            raise ValueError("inputs must be a list of property objects")
        if id_property not in ("email", "id", "hs_object_id"):
            raise ValueError(f"unsupported id_property: {id_property}")
        results = []
        for item in inputs:
            if not isinstance(item, dict):
                raise ValueError("each input must be a property object")
            props = dict(item)
            if id_property == "email":
                match_key = (props.get("email") or "").strip().lower()
                existing = next(
                    (lead for lead in self.config.leads.values() if lead.email.lower() == match_key),
                    None,
                )
            else:
                match_key = str(props.get(id_property) or "")
                existing = self.config.leads.get(match_key)
            if existing is not None:
                results.append(self._apply_lead_properties(existing, props))
            else:
                results.append(self._create_lead_record(props))
        return [self._lead_output(lead) for lead in results]

    @tool
    def update_lead(self, contact_id: str, properties: dict) -> dict:
        """Update a HubSpot contact lead.

        Args:
            contact_id: HubSpot contact id.
            properties: Contact properties to update, including lifecyclestage.

        Returns:
            The updated lead object.
        """
        lead = self.config.leads.get(contact_id)
        if lead is None:
            raise ValueError("404 contact not found")
        if not isinstance(properties, dict):
            raise ValueError("properties must be an object")
        self._apply_lead_properties(lead, properties)
        return self._lead_output(lead)

    @tool
    def search_leads(self, limit: int = 100, after: str = None, properties: list = None) -> dict:
        """List and page HubSpot contact leads.

        Args:
            limit: Maximum results per page.
            after: Pagination cursor from paging.next.after.
            properties: Contact properties to return.

        Returns:
            Dictionary with results and, when more records exist, paging.next.after.
        """
        if properties is None:
            properties = ["email", "firstname", "lastname", "phone", "lifecyclestage", "jobtitle", "company"]
        leads = sorted(self.config.leads.values(), key=lambda lead: int(lead.id))
        start_idx = 0
        if after is not None:
            after_int = int(after)
            while start_idx < len(leads) and int(leads[start_idx].id) <= after_int:
                start_idx += 1
        page_limit = max(0, limit if limit is not None else 100)
        page = leads[start_idx : start_idx + page_limit]
        more = page_limit > 0 and start_idx + page_limit < len(leads)
        out: Dict[str, object] = {"results": [self._search_lead_output(lead, list(properties)) for lead in page]}
        if more and page:
            out["paging"] = {
                "next": {
                    "after": page[-1].id,
                    "link": f"https://api.hubspot.com/crm/objects/v3/contacts?limit={page_limit}",
                }
            }
        return out

    @tool
    def create_deal(self, dealname: str, amount: str, dealstage: str, pipeline: str = "default", closedate: str = None, hubspot_owner_id: str = None) -> dict:
        """Create a HubSpot deal.

        Args:
            dealname: Required deal name.
            amount: Deal amount as a string, e.g. 4800.00.
            dealstage: Internal deal stage id, e.g. contractsent.
            pipeline: Pipeline id; default is default.
            closedate: ISO8601 close date.
            hubspot_owner_id: Owner user id.

        Returns:
            The created deal object.
        """
        if not dealname:
            raise ValueError("dealname is required")
        if pipeline != "default":
            raise ValueError(f"unknown pipeline: {pipeline}")
        if dealstage not in self.config.deal_stages:
            raise ValueError(f"unknown dealstage: {dealstage}")
        try:
            amount_value = float(amount)
        except (TypeError, ValueError):
            raise ValueError("amount must be a numeric string")
        if amount_value < 0:
            raise ValueError("amount must be non-negative")
        deal_id = f"deal_{self.config.next_deal_seq}"
        self.config.next_deal_seq += 1
        deal = Deal(
            id=deal_id,
            dealname=dealname,
            amount=str(amount),
            pipeline=pipeline,
            dealstage=dealstage,
            closedate=closedate or "",
            hubspot_owner_id=hubspot_owner_id or "",
        )
        self.config.deals[deal_id] = deal
        return self._deal_output(deal)

    @tool
    def update_deal_stage(self, deal_id: str, dealstage: str) -> dict:
        """Update a deal to a new deal stage.

        Args:
            deal_id: HubSpot deal id.
            dealstage: Internal deal stage id to set.

        Returns:
            The updated deal object.
        """
        deal = self.config.deals.get(deal_id)
        if deal is None:
            raise ValueError("404 deal not found")
        if dealstage not in self.config.deal_stages:
            raise ValueError(f"unknown dealstage: {dealstage}")
        deal.dealstage = dealstage
        return self._deal_output(deal)

    @tool
    def associate_deal_contact(self, deal_id: str, contact_id: str) -> dict:
        """Create a deal-to-contact association (type 5).

        Args:
            deal_id: HubSpot deal id.
            contact_id: HubSpot contact id.

        Returns:
            Dictionary describing the association.
        """
        deal = self.config.deals.get(deal_id)
        if deal is None:
            raise ValueError("404 deal not found")
        if contact_id not in self.config.leads:
            raise ValueError("404 contact not found")
        if contact_id not in deal.contact_ids:
            deal.contact_ids.append(contact_id)
        return {"deal_id": deal_id, "contact_id": contact_id, "association_type_id": 5}

    @tool
    def create_follow_up_tasks(self, contact_id: str, deal_id: str = None, first_subject: str = None, first_body: str = None, first_due_at: str = None, second_subject: str = None, second_body: str = None, second_due_at: str = None, owner_id: str = None) -> list:
        """Create exactly two follow-up tasks for a lead.

        Args:
            contact_id: HubSpot contact/lead id to associate tasks to.
            deal_id: Optional deal id accepted for deal context.
            first_subject: Subject for the first EMAIL follow-up.
            first_body: Body for the first EMAIL follow-up.
            first_due_at: Due time for the first EMAIL follow-up.
            second_subject: Subject for the second CALL follow-up.
            second_body: Body for the second CALL follow-up.
            second_due_at: Due time for the second CALL follow-up.
            owner_id: Optional owner id for both tasks.

        Returns:
            A list of exactly two task objects.
        """
        if contact_id not in self.config.leads:
            raise ValueError("404 contact not found")
        required = {
            "first_subject": first_subject,
            "first_body": first_body,
            "first_due_at": first_due_at,
            "second_subject": second_subject,
            "second_body": second_body,
            "second_due_at": second_due_at,
        }
        for name, value in required.items():
            if not value:
                raise ValueError(f"{name} is required")

        first_reminder = max(0, self._to_unix_ms(first_due_at) - 2 * 3600 * 1000)
        second_reminder = max(0, self._to_unix_ms(second_due_at) - 24 * 3600 * 1000)

        task1 = Task(
            id=f"task_{self.config.next_task_seq}",
            contact_id=contact_id,
            deal_id=deal_id or "",
            hs_timestamp=first_due_at,
            hs_task_body=first_body,
            hs_task_subject=first_subject,
            hs_task_status="NOT_STARTED",
            hs_task_priority="MEDIUM",
            hs_task_type="EMAIL",
            hs_task_reminders=first_reminder,
            hubspot_owner_id=owner_id or "",
        )
        self.config.next_task_seq += 1
        task2 = Task(
            id=f"task_{self.config.next_task_seq}",
            contact_id=contact_id,
            deal_id=deal_id or "",
            hs_timestamp=second_due_at,
            hs_task_body=second_body,
            hs_task_subject=second_subject,
            hs_task_status="NOT_STARTED",
            hs_task_priority="HIGH",
            hs_task_type="CALL",
            hs_task_reminders=second_reminder,
            hubspot_owner_id=owner_id or "",
        )
        self.config.next_task_seq += 1
        self.config.tasks[task1.id] = task1
        self.config.tasks[task2.id] = task2
        return [self._task_output(task1), self._task_output(task2)]

    @tool
    def complete_task(self, task_id: str) -> dict:
        """Mark a HubSpot task as completed.

        Args:
            task_id: HubSpot task id.

        Returns:
            The updated task object.
        """
        task = self.config.tasks.get(task_id)
        if task is None:
            raise ValueError("404 task not found")
        task.hs_task_status = "COMPLETED"
        return self._task_output(task)

    @tool
    def log_note(self, contact_id: str, body: str, timestamp: str, owner_id: str = None) -> dict:
        """Create a HubSpot note on a contact's timeline.

        Args:
            contact_id: HubSpot contact id to associate the note to.
            body: Note body.
            timestamp: Timeline timestamp for the note.
            owner_id: Optional owner id for the note.

        Returns:
            The created note object.
        """
        if contact_id not in self.config.leads:
            raise ValueError("404 contact not found")
        if not body or not timestamp:
            raise ValueError("body and timestamp are required")
        note_id = f"note_{self.config.next_note_seq}"
        self.config.next_note_seq += 1
        note = Note(
            id=note_id,
            contact_id=contact_id,
            hs_timestamp=timestamp,
            hs_note_body=body,
            hubspot_owner_id=owner_id or "",
        )
        self.config.notes[note_id] = note
        return self._note_output(note)

    # ------------------------------------------------------------------
    # One-pager (PandaDoc)
    # ------------------------------------------------------------------

    @tool
    def list_templates(self, q: str = None, tag: str = None) -> dict:
        """List PandaDoc templates.

        Args:
            q: Optional search query.
            tag: Optional template tag.

        Returns:
            Dictionary with a results key containing the templates.
        """
        templates = sorted(self.config.templates.values(), key=lambda t: self._id_key(t.id))
        if q:
            needle = q.lower()
            templates = [t for t in templates if needle in t.name.lower()]
        if tag:
            templates = [t for t in templates if tag in t.tags]
        return {"results": [{"id": t.id, "name": t.name} for t in templates]}

    @tool
    def get_template_details(self, template_id: str) -> dict:
        """Get detailed PandaDoc template information.

        Args:
            template_id: PandaDoc template id.

        Returns:
            Dictionary with roles, tokens, fields, and content placeholders.
        """
        template = self.config.templates.get(template_id)
        if template is None:
            raise ValueError("404 template not found")
        return self._template_details_output(template)

    @tool
    def create_one_pager(self, template_id: str, name: str = None, recipients: list = None, tokens: list = None, fields: dict = None) -> dict:
        """Create a PandaDoc document from a template.

        Args:
            template_id: PandaDoc template id.
            name: Document name; supports variables.
            recipients: Recipients as {email, first_name, last_name, role}.
            tokens: Token values as {name, value}.
            fields: Field values to merge.

        Returns:
            The created document with status document.uploaded.
        """
        template = self.config.templates.get(template_id)
        if template is None:
            raise ValueError("404 template not found")
        if not name:
            raise ValueError("name is required")

        recipient_models = []
        for raw in (recipients or []):
            if not isinstance(raw, dict) or not raw.get("email"):
                raise ValueError("each recipient requires an email")
            recipient_models.append(
                DocumentRecipient(
                    email=raw.get("email", ""),
                    first_name=raw.get("first_name", ""),
                    last_name=raw.get("last_name", ""),
                    role=raw.get("role", "Signer"),
                )
            )

        token_models = []
        for raw in (tokens or []):
            if not isinstance(raw, dict):
                raise ValueError("each token must be an object with name and value")
            token_models.append(
                DocumentToken(name=str(raw.get("name", "")), value=str(raw.get("value", "")))
            )

        field_values: Dict[str, str] = {}
        for key, value in (fields or {}).items():
            if isinstance(value, (list, dict)):
                raise ValueError("field values must be scalars")
            field_values[str(key)] = str(value)

        doc_id = f"doc_{self.config.next_document_seq}"
        self.config.next_document_seq += 1
        document = Document(
            id=doc_id,
            uuid=doc_id,
            name=name,
            template_uuid=template_id,
            status="document.uploaded",
            date_created=self.config.current_time,
            date_modified=self.config.current_time,
            recipients=recipient_models,
            tokens=token_models,
            fields=field_values,
        )
        self.config.documents[doc_id] = document
        return self._document_output(document)

    @tool
    def get_document_status(self, document_id: str) -> dict:
        """Poll a PandaDoc document status.

        Args:
            document_id: PandaDoc document id.

        Returns:
            The document object once processing reaches document.draft.
        """
        document = self.config.documents.get(document_id)
        if document is None:
            raise ValueError("404 document not found")
        if document.status == "document.uploaded":
            document.poll_count += 1
            if document.poll_count < 2:
                raise ValueError("404 document not ready")
            document.status = "document.draft"
            document.date_modified = self.config.current_time
        return self._document_output(document)

    @tool
    def send_document(self, document_id: str, subject: str = None, message: str = None) -> dict:
        """Send a PandaDoc document to its recipients.

        Args:
            document_id: PandaDoc document id.
            subject: Optional email subject.
            message: Optional email message.

        Returns:
            Dictionary with the document id and sent status.
        """
        document = self.config.documents.get(document_id)
        if document is None:
            raise ValueError("404 document not found")
        if document.status != "document.draft":
            raise ValueError("404 document not ready")
        document.status = "document.sent"
        return {"id": document.id, "status": "document.sent"}

    @tool
    def create_shared_session(self, document_id: str, recipient_email: str = None, lifetime_seconds: int = 3600) -> dict:
        """Create a shareable PandaDoc session for a document.

        Args:
            document_id: PandaDoc document id.
            recipient_email: Email of the recipient who can view the session.
            lifetime_seconds: Session lifetime in seconds; default 3600.

        Returns:
            Dictionary with the session id and expiration.
        """
        document = self.config.documents.get(document_id)
        if document is None:
            raise ValueError("404 document not found")
        if lifetime_seconds is None:
            lifetime_seconds = 3600
        if lifetime_seconds <= 0:
            raise ValueError("lifetime_seconds must be positive")
        session_id = f"sess_{self.config.next_session_seq}"
        self.config.next_session_seq += 1
        return {
            "id": session_id,
            "expires_at": self._add_seconds(self.config.current_time, int(lifetime_seconds)),
        }


TOOL_CLASS = BelaLegacyStudio
