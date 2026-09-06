"""Community Center fall registration & schedule environment.

A writable reproduction of the MINDBODY Public API v6 surface needed to run a
community center's fall registration season: browse the fall catalog, inspect
recurring Salsa Series classes and Saturday Salsa Social event capacity,
register clients, waitlist, and recover bookings.
"""
from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool


def to_pascal(name: str) -> str:
    """Convert a snake_case field name to MINDBODY-style PascalCase."""
    return "".join(part.capitalize() for part in name.split("_"))


class MBBase(BaseModel):
    """Base model providing MINDBODY PascalCase aliases for JSON output."""
    model_config = ConfigDict(alias_generator=to_pascal, populate_by_name=True)


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class Amenity(MBBase):
    """A venue amenity object."""
    id: int = Field(default=0, ge=0, description="Amenity id")
    name: str = Field(default="", description="Amenity name")
    description: str = Field(default="", description="Amenity description")


class Level(MBBase):
    """Difficulty level for a class description."""
    id: int = Field(default=0, ge=0, description="Level id")
    name: str = Field(default="", description="Level name")
    description: str = Field(default="", description="Level description")


class Program(MBBase):
    """A catalog bucket such as Dance or Special Events."""
    id: int = Field(default=0, ge=0, description="Program id")
    name: str = Field(default="", description="Program name")
    schedule_type: Optional[str] = Field(default=None, description="Schedule type or null")
    cancel_offset: int = Field(default=0, ge=0, description="Cancellation offset in minutes")
    content_formats: List[str] = Field(default_factory=list, description="Supported content formats")
    pricing_relationships: Optional[Dict[str, str]] = Field(default=None, description="Pricing relationship object or null")


class SessionType(MBBase):
    """A service type such as Salsa Series or Social Dance."""
    id: int = Field(default=0, ge=0, description="Session type id")
    name: str = Field(default="", description="Session type name")
    default_time_length: int = Field(default=0, ge=0, description="Default class length in minutes")
    staff_time_length: int = Field(default=0, ge=0, description="Staff-facing class length in minutes")
    num_deducted: int = Field(default=1, ge=0, description="Services deducted per booking")
    program_id: int = Field(default=0, ge=0, description="Owning program id")
    category: str = Field(default="", description="Category name")
    category_id: int = Field(default=0, ge=0, description="Category id")
    subcategory: str = Field(default="", description="Subcategory name")
    subcategory_id: int = Field(default=0, ge=0, description="Subcategory id")
    type: Optional[str] = Field(default=None, description="Type or null")
    online_description: str = Field(default="", description="Online-facing description")
    available_for_add_on: bool = Field(default=False, description="Whether this type can be added on")


class Resource(MBBase):
    """A room/resource used by a class."""
    id: int = Field(default=0, ge=0, description="Resource id")
    name: str = Field(default="", description="Resource name")


class BookingWindow(MBBase):
    """Booking start/end window for a class or event."""
    start_date_time: str = Field(default="", description="Window start timestamp")
    end_date_time: str = Field(default="", description="Window end timestamp")
    daily_start_time: str = Field(default="", description="Daily start time")
    daily_end_time: str = Field(default="", description="Daily end time")


class ClientType(MBBase):
    """Client type object."""
    id: int = Field(default=1, ge=0, description="Client type id")
    name: str = Field(default="Participant", description="Client type name")


class Liability(MBBase):
    """Liability release record."""
    agreement_date: Optional[str] = Field(default=None, description="Agreement timestamp")
    is_released: bool = Field(default=False, description="Whether liability is released")
    released_by: Optional[int] = Field(default=None, description="Staff id that recorded the release")


class Location(MBBase):
    """A venue or room at the center."""
    id: int = Field(default=0, ge=0, description="Location id")
    name: str = Field(default="", description="Venue display name")
    address: str = Field(default="", description="Street address")
    address2: str = Field(default="", description="Secondary address line")
    city: str = Field(default="", description="City")
    state_prov_code: str = Field(default="", description="State or province code")
    postal_code: str = Field(default="", description="Postal code")
    country: str = Field(default="US", description="Country code")
    phone: str = Field(default="", description="Location phone")
    phone_extension: str = Field(default="", description="Location phone extension")
    latitude: float = Field(default=0.0, description="Location latitude")
    longitude: float = Field(default=0.0, description="Location longitude")
    has_classes: bool = Field(default=True, description="Whether classes are offered here")
    site_id: int = Field(default=1, ge=0, description="Owning site id")
    description: str = Field(default="", description="Venue description")
    business_description: str = Field(default="", description="Business-facing description")
    additional_image_urls: List[str] = Field(default_factory=list, description="Additional venue images")
    average_rating: float = Field(default=0.0, description="Average rating")
    total_number_of_ratings: int = Field(default=0, ge=0, description="Count of ratings")
    total_number_of_deals: int = Field(default=0, ge=0, description="Count of deals")
    amenities: List[Amenity] = Field(default_factory=list, description="Venue amenity objects")


class Staff(MBBase):
    """An instructor or staff member."""
    id: int = Field(default=0, ge=0, description="Staff id")
    first_name: str = Field(default="", description="First name")
    last_name: str = Field(default="", description="Last name")
    display_name: str = Field(default="", description="Display name")
    name: str = Field(default="", description="Full name")
    email: str = Field(default="", description="Email address")
    bio: str = Field(default="", description="Biography text")
    address: str = Field(default="", description="Street address")
    city: str = Field(default="", description="City")
    state: str = Field(default="", description="State code")
    country: str = Field(default="US", description="Country code")
    postal_code: str = Field(default="", description="Postal code")
    home_phone: str = Field(default="", description="Home phone")
    mobile_phone: str = Field(default="", description="Mobile phone")
    work_phone: str = Field(default="", description="Work phone")
    is_male: bool = Field(default=False, description="Gender flag")
    image_url: str = Field(default="", description="Staff image URL")
    appointment_instructor: bool = Field(default=False, description="Whether staff gives appointments")
    class_teacher: bool = Field(default=True, description="Whether staff teaches classes")
    class_assistant: bool = Field(default=False, description="Whether staff assists classes")
    class_assistant2: bool = Field(default=False, description="Secondary assistant flag")
    independent_contractor: bool = Field(default=False, description="Independent contractor flag")
    always_allow_double_booking: bool = Field(default=False, description="Whether double booking is always allowed")
    sort_order: int = Field(default=0, ge=0, description="Display sort order")
    employment_start: Optional[str] = Field(default=None, description="Employment start timestamp")
    employment_end: Optional[str] = Field(default=None, description="Employment end timestamp or null")
    provider_ids: List[str] = Field(default_factory=list, description="Provider ids")
    staff_settings: Optional[Dict[str, str]] = Field(default=None, description="Staff settings object")
    emp_id: str = Field(default="", description="Employee id")


class ClassDescription(MBBase):
    """A catalog offering such as Salsa Series - Fall or Saturday Salsa Social."""
    id: int = Field(default=0, ge=0, description="Class description id")
    name: str = Field(default="", description="Offering name")
    description: str = Field(default="", description="Long description")
    notes: str = Field(default="", description="Participant notes")
    prereq: str = Field(default="", description="Prerequisite text")
    image_url: str = Field(default="", description="Image URL")
    last_updated: str = Field(default="", description="Last update timestamp")
    active: bool = Field(default=True, description="Whether the description is active")
    level: Optional[Level] = Field(default=None, description="Level object")
    program: Optional[Program] = Field(default=None, description="Program object")
    session_type: Optional[SessionType] = Field(default=None, description="SessionType object")
    category: str = Field(default="", description="Category name")
    category_id: int = Field(default=0, ge=0, description="Category id")
    subcategory: str = Field(default="", description="Subcategory name")
    subcategory_id: int = Field(default=0, ge=0, description="Subcategory id")


class Course(MBBase):
    """Course metadata for a class schedule."""
    id: int = Field(default=0, ge=0, description="Course id")
    name: str = Field(default="", description="Course name")
    description: str = Field(default="", description="Course description")
    notes: str = Field(default="", description="Course notes")
    start_date: str = Field(default="", description="Course start date")
    end_date: str = Field(default="", description="Course end date")
    location: Optional[Location] = Field(default=None, description="Location object")
    organizer: Optional[Staff] = Field(default=None, description="Organizer staff object")
    program: Optional[Program] = Field(default=None, description="Program object")
    image_url: str = Field(default="", description="Course image URL")


class Client(MBBase):
    """A participant whose string id is the canonical booking key."""
    id: str = Field(default="", description="Canonical RSSId used in ClientId fields")
    unique_id: int = Field(default=0, ge=0, description="Alternate numeric id")
    first_name: str = Field(default="", description="First name")
    middle_name: str = Field(default="", description="Middle name")
    last_name: str = Field(default="", description="Last name")
    email: str = Field(default="", description="Email used for lookup and notifications")
    gender: str = Field(default="", description="Gender value")
    mobile_phone: str = Field(default="", description="Mobile phone")
    home_phone: str = Field(default="", description="Home phone")
    work_phone: str = Field(default="", description="Work phone")
    work_extension: str = Field(default="", description="Work phone extension")
    address_line1: str = Field(default="", description="Street address")
    address_line2: str = Field(default="", description="Secondary address line")
    city: str = Field(default="", description="City")
    state: str = Field(default="", description="State code")
    postal_code: str = Field(default="", description="Postal code")
    country: str = Field(default="US", description="Country code")
    birth_date: Optional[str] = Field(default=None, description="Birth date timestamp")
    is_company: bool = Field(default=False, description="Whether the client is a company")
    is_prospect: bool = Field(default=False, description="Whether the client is a prospect")
    status: str = Field(default="Active", description="Status")
    account_balance: float = Field(default=0.0, ge=0, description="Account balance")
    creation_date: str = Field(default="", description="Creation timestamp")
    first_appointment_date: Optional[str] = Field(default=None, description="First appointment timestamp")
    first_class_date: Optional[str] = Field(default=None, description="First class timestamp")
    last_modified_date_time: str = Field(default="", description="Last modification timestamp")
    liability: Optional[Liability] = Field(default=None, description="Liability object")
    liability_release: bool = Field(default=False, description="Whether liability has been released")
    notes: str = Field(default="", description="Client notes")
    red_alert: str = Field(default="", description="Red alert text")
    yellow_alert: str = Field(default="", description="Yellow alert text")
    photo_url: str = Field(default="", description="Client photo URL")
    emergency_contact_info_name: str = Field(default="", description="Emergency contact name")
    emergency_contact_info_email: str = Field(default="", description="Emergency contact email")
    emergency_contact_info_phone: str = Field(default="", description="Emergency contact phone")
    emergency_contact_info_relationship: str = Field(default="", description="Emergency contact relationship")
    send_account_emails: bool = Field(default=True, description="Whether account emails are sent")
    send_account_texts: bool = Field(default=False, description="Whether account texts are sent")
    send_promotional_emails: bool = Field(default=True, description="Whether promotional emails are sent")
    send_promotional_texts: bool = Field(default=False, description="Whether promotional texts are sent")
    send_schedule_emails: bool = Field(default=True, description="Whether schedule emails are sent")
    send_schedule_texts: bool = Field(default=False, description="Whether schedule texts are sent")
    home_location: Optional[Location] = Field(default=None, description="Home Location object")
    client_type: Optional[ClientType] = Field(default=None, description="ClientType object")
    active: bool = Field(default=True, description="Whether the client is active")
    action: str = Field(default="None", description="Action enum")


class Visit(MBBase):
    """A booking record for a class or event."""
    id: int = Field(..., ge=0, description="Visit id")
    class_id: int = Field(default=0, ge=0, description="Booked Class id")
    event_id: Optional[int] = Field(default=None, description="Event id when the visit is an event booking")
    client_id: str = Field(default="", description="Booked client's canonical string id")
    start_date_time: str = Field(default="", description="Visit start timestamp")
    end_date_time: str = Field(default="", description="Visit end timestamp")
    appointment_id: int = Field(default=0, ge=0, description="Appointment id when applicable")
    appointment_gender_preference: str = Field(default="None", description="Appointment gender preference")
    appointment_status: str = Field(default="None", description="Appointment status")
    late_cancelled: bool = Field(default=False, description="Whether the booking was late-cancelled")
    location_id: int = Field(default=0, ge=0, description="Location id")
    make_up: bool = Field(default=False, description="Whether the visit is a makeup")
    name: str = Field(default="", description="Service/class display name")
    service_id: int = Field(default=0, ge=0, description="Service id used for payment deduction")
    service_name: str = Field(default="", description="Service name")
    product_id: int = Field(default=0, ge=0, description="Product id")
    signed_in: bool = Field(default=False, description="Whether the client signed in")
    staff_id: int = Field(default=0, ge=0, description="Instructor staff id")
    web_signup: bool = Field(default=True, description="Whether the visit was booked online")
    action: str = Field(default="None", description="Action enum")
    cross_regional_booking_performed: bool = Field(default=False, description="Whether a cross-regional service was used")
    site_id: int = Field(default=1, ge=0, description="Site id")
    waitlist_entry_id: Optional[int] = Field(default=None, description="Non-null when the booking is a waitlist placement")
    last_modified_date_time: str = Field(default="", description="Last modification timestamp")


class Class(MBBase):
    """A single dated meeting of a ClassSchedule."""
    id: int = Field(..., ge=0, description="Class id used as ClassId in booking calls")
    class_schedule_id: int = Field(..., ge=0, description="Parent ClassSchedule id")
    class_description: Optional[ClassDescription] = Field(default=None, description="ClassDescription object")
    staff: Optional[Staff] = Field(default=None, description="Instructor Staff object")
    location: Optional[Location] = Field(default=None, description="Location object")
    resource: Optional[Resource] = Field(default=None, description="Resource object")
    visits: List[Visit] = Field(default_factory=list, description="Visit bookings for this class")
    clients: List[Client] = Field(default_factory=list, description="Clients booked into this class")
    max_capacity: int = Field(default=0, ge=0, description="Maximum total bookings")
    web_capacity: int = Field(default=0, ge=0, description="Maximum online bookings")
    total_booked: int = Field(default=0, ge=0, description="Current total bookings")
    total_signed_in: int = Field(default=0, ge=0, description="Current signed-in count")
    total_booked_waitlist: int = Field(default=0, ge=0, description="Current waitlist booking count")
    web_booked: int = Field(default=0, ge=0, description="Current online bookings")
    semester_id: int = Field(default=1, ge=0, description="Semester id")
    is_canceled: bool = Field(default=False, description="Whether this meeting is canceled")
    substitute: bool = Field(default=False, description="Whether a substitute instructor is assigned")
    active: bool = Field(default=True, description="Whether the class is active")
    is_waitlist_available: bool = Field(default=True, description="Whether waitlist placement is allowed")
    is_enrolled: bool = Field(default=False, description="Whether the requesting client is enrolled")
    hide_cancel: bool = Field(default=False, description="Whether cancellation is hidden from clients")
    is_available: bool = Field(default=True, description="Whether the class is bookable")
    start_date_time: str = Field(default="", description="Meeting start timestamp")
    end_date_time: str = Field(default="", description="Meeting end timestamp")
    last_modified_date_time: str = Field(default="", description="Last modification timestamp")
    booking_window: Optional[BookingWindow] = Field(default=None, description="BookingWindow object")
    booking_status: str = Field(default="PaymentRequired", description="Booking status enum")
    virtual_stream_link: Optional[str] = Field(default=None, description="Virtual class link when applicable")
    wait_list_size: int = Field(default=0, ge=0, description="Number of clients on the waitlist")
    class_notes: str = Field(default="", description="Meeting-specific notes")


class Event(MBBase):
    """A one-off dated social/event with its own capacity and waitlist."""
    id: int = Field(..., ge=0, description="Event id")
    class_description: Optional[ClassDescription] = Field(default=None, description="ClassDescription object")
    location: Optional[Location] = Field(default=None, description="Location object")
    staff: Optional[Staff] = Field(default=None, description="Staff object")
    booking_window: Optional[BookingWindow] = Field(default=None, description="BookingWindow object")
    max_capacity: int = Field(default=0, ge=0, description="Maximum total bookings")
    total_booked: int = Field(default=0, ge=0, description="Current total bookings")
    web_capacity: int = Field(default=0, ge=0, description="Maximum online bookings")
    web_booked: int = Field(default=0, ge=0, description="Current online bookings")
    total_booked_waitlist: int = Field(default=0, ge=0, description="Current waitlist booking count")
    web_booked_waitlist: int = Field(default=0, ge=0, description="Current online waitlist count")
    is_waitlist_available: bool = Field(default=True, description="Whether waitlist placement is allowed")
    wait_list_size: int = Field(default=0, ge=0, description="Number of clients on the waitlist")
    hide_cancel: bool = Field(default=False, description="Whether cancellation is hidden from clients")
    start_date_time: str = Field(default="", description="Event start timestamp")
    end_date_time: str = Field(default="", description="Event end timestamp")
    booking_status: str = Field(default="PaymentRequired", description="Booking status enum")
    image_url: str = Field(default="", description="Event image URL")
    external_id: Optional[str] = Field(default=None, description="External id or null")
    day_sunday: bool = Field(default=False, description="Recurs on Sunday")
    day_monday: bool = Field(default=False, description="Recurs on Monday")
    day_tuesday: bool = Field(default=False, description="Recurs on Tuesday")
    day_wednesday: bool = Field(default=False, description="Recurs on Wednesday")
    day_thursday: bool = Field(default=False, description="Recurs on Thursday")
    day_friday: bool = Field(default=False, description="Recurs on Friday")
    day_saturday: bool = Field(default=True, description="Recurs on Saturday")
    start_time: str = Field(default="", description="Recurring start time")
    end_time: str = Field(default="", description="Recurring end time")
    frequency_type: str = Field(default="Single", description="Recurrence frequency")
    frequency_interval: int = Field(default=1, ge=0, description="Recurrence interval")


class WaitlistEntry(MBBase):
    """A position on a class or event waitlist; position 0 promotes first."""
    id: int = Field(..., ge=0, description="Waitlist entry id")
    class_id: Optional[int] = Field(default=None, description="Class id for class waitlists")
    event_id: Optional[int] = Field(default=None, description="Event id for event waitlists")
    client: Optional[Client] = Field(default=None, description="Client object")
    client_id: str = Field(default="", description="Client's canonical id")
    created_date_time: str = Field(default="", description="Creation timestamp")
    service_id: int = Field(default=0, ge=0, description="Service id")
    web_submission: bool = Field(default=True, description="Whether the waitlist was submitted online")


class ClassSchedule(MBBase):
    """A recurring series from which dated Class meetings are generated."""
    id: int = Field(..., ge=0, description="Schedule id")
    classes: List[Class] = Field(default_factory=list, description="Generated Class objects")
    clients: List[Client] = Field(default_factory=list, description="Enrolled Client objects")
    course: Optional[Course] = Field(default=None, description="Course object")
    semester_id: int = Field(default=1, ge=0, description="Semester id")
    is_available: bool = Field(default=True, description="Whether the schedule is available for booking")
    class_description: Optional[ClassDescription] = Field(default=None, description="ClassDescription object")
    day_sunday: bool = Field(default=False, description="Meetings occur on Sunday")
    day_monday: bool = Field(default=False, description="Meetings occur on Monday")
    day_tuesday: bool = Field(default=False, description="Meetings occur on Tuesday")
    day_wednesday: bool = Field(default=False, description="Meetings occur on Wednesday")
    day_thursday: bool = Field(default=False, description="Meetings occur on Thursday")
    day_friday: bool = Field(default=False, description="Meetings occur on Friday")
    day_saturday: bool = Field(default=False, description="Meetings occur on Saturday")
    allow_open_enrollment: bool = Field(default=False, description="Whether mid-series enrollment is allowed")
    allow_date_forward_enrollment: bool = Field(default=True, description="Whether future meetings may be enrolled in advance")
    start_time: str = Field(default="", description="Meeting start time")
    end_time: str = Field(default="", description="Meeting end time")
    start_date: str = Field(default="", description="Series start date")
    end_date: str = Field(default="", description="Series end date")
    staff: Optional[Staff] = Field(default=None, description="Primary instructor Staff object")
    location: Optional[Location] = Field(default=None, description="Location object")
    frequency_type: str = Field(default="Weekly", description="Recurrence frequency")
    frequency_interval: int = Field(default=1, ge=0, description="Recurrence interval")


class Enrollment(MBBase):
    """A client's enrollment in a recurring series."""
    id: int = Field(..., ge=0, description="Enrollment id")
    class_schedule_id: int = Field(..., ge=0, description="The ClassSchedule id enrolled in")
    client_id: str = Field(default="", description="Enrolled client's canonical id")
    start_date: str = Field(default="", description="Enrollment start date")
    end_date: str = Field(default="", description="Enrollment end date")
    visits: List[Visit] = Field(default_factory=list, description="Visit objects for the series meetings")
    location: Optional[Location] = Field(default=None, description="Location object")
    staff: Optional[Staff] = Field(default=None, description="Staff object")
    program: Optional[Program] = Field(default=None, description="Program object")
    class_description: Optional[ClassDescription] = Field(default=None, description="ClassDescription object")
    max_capacity: int = Field(default=0, ge=0, description="Per-meeting capacity")
    total_booked: int = Field(default=0, ge=0, description="Current bookings")
    is_available: bool = Field(default=True, description="Whether enrollment is available")
    waitlist_size: int = Field(default=0, ge=0, description="Current waitlist size for the series")


class PaginationResponse(MBBase):
    """Wrapper returned by every list endpoint."""
    total_results: int = Field(default=0, ge=0, description="Total results matching the query")
    page_version: int = Field(default=1, ge=0, description="Version of the result set")
    requested_limit: int = Field(default=100, ge=0, description="Limit echoed back")
    requested_offset: int = Field(default=0, ge=0, description="Offset echoed back")


class ClientService(MBBase):
    """An internal service/pass held by a client used for payment checks."""
    id: int = Field(..., ge=0, description="Client service instance id")
    service_id: int = Field(..., ge=0, description="Service product id")
    name: str = Field(default="", description="Service name")
    num_remaining: int = Field(default=0, ge=0, description="Remaining count")
    expiration_date: Optional[str] = Field(default=None, description="Expiration date or null for no expiry")


class EventBooking(MBBase):
    """An internal event booking record."""
    id: int = Field(..., ge=0, description="Booking id")
    event_id: int = Field(..., ge=0, description="Event id")
    client_id: str = Field(default="", description="Client canonical id")
    start_date_time: str = Field(default="", description="Booking start timestamp")
    end_date_time: str = Field(default="", description="Booking end timestamp")
    web_signup: bool = Field(default=True, description="Whether the booking was online")
    late_cancelled: bool = Field(default=False, description="Whether the booking was late-cancelled")
    created_date_time: str = Field(default="", description="Creation timestamp")


class Site(MBBase):
    """The tenant that scopes every API-Key and SiteId header value."""
    id: int = Field(default=1, ge=0, description="Unique site id")
    name: str = Field(default="Maplewood Community Center", description="Tenant display name")
    description: str = Field(default="Community center offering dance, fitness, arts, and special events.", description="Site description")
    phone: str = Field(default="+14155550100", description="Site phone number")
    email: str = Field(default="info@maplewoodcc.org", description="Site email address")
    website_url: str = Field(default="https://maplewoodcc.org", description="Site website URL")
    full_address: str = Field(default="123 Main St, San Francisco, CA 94110", description="Full street address")
    currency_code: str = Field(default="USD", description="Currency code")
    tax_rate: float = Field(default=0.0, description="Tax rate as a decimal")
    latitude: float = Field(default=37.7749, description="Site latitude")
    longitude: float = Field(default=-122.4194, description="Site longitude")
    logo_url: str = Field(default="https://example.mindbodyonline.com/resource/logo.png", description="URL to site logo")


class Counters(MBBase):
    """Deterministic ID counters used to derive new identifiers."""
    client_unique_id: int = Field(default=1011, ge=0, description="Next new client unique id")
    visit_id: int = Field(default=90050, ge=0, description="Next visit id")
    waitlist_id: int = Field(default=778100, ge=0, description="Next waitlist entry id")
    enrollment_id: int = Field(default=5001, ge=0, description="Next enrollment id")
    event_booking_id: int = Field(default=95001, ge=0, description="Next event booking id")
    token_id: int = Field(default=1, ge=0, description="Next access token id")
    service_id: int = Field(default=90011, ge=0, description="Next client service instance id")
    class_id: int = Field(default=3100, ge=0, description="Next auto-generated class id")


class CommunityCenterState(MBBase):
    """Top-level scenario model holding the complete community center state."""
    current_time: str = Field(default="2025-09-08T12:00:00Z", description="Current time as an ISO-8601 string")
    site: Site = Field(default_factory=Site, description="Tenant site")
    locations: Dict[int, Location] = Field(default_factory=dict, description="Locations keyed by id")
    programs: Dict[int, Program] = Field(default_factory=dict, description="Programs keyed by id")
    session_types: Dict[int, SessionType] = Field(default_factory=dict, description="Session types keyed by id")
    staff: Dict[int, Staff] = Field(default_factory=dict, description="Staff keyed by id")
    class_descriptions: Dict[int, ClassDescription] = Field(default_factory=dict, description="Class descriptions keyed by id")
    class_schedules: Dict[int, ClassSchedule] = Field(default_factory=dict, description="Class schedules keyed by id")
    classes: Dict[int, Class] = Field(default_factory=dict, description="Class meetings keyed by id")
    events: Dict[int, Event] = Field(default_factory=dict, description="Events keyed by id")
    clients: Dict[str, Client] = Field(default_factory=dict, description="Clients keyed by canonical string id")
    visits: Dict[int, Visit] = Field(default_factory=dict, description="Visits keyed by id")
    waitlist_entries: Dict[int, WaitlistEntry] = Field(default_factory=dict, description="Waitlist entries keyed by id")
    enrollments: Dict[int, Enrollment] = Field(default_factory=dict, description="Client enrollments keyed by id")
    event_bookings: Dict[int, EventBooking] = Field(default_factory=dict, description="Event bookings keyed by id")
    client_services: Dict[str, List[ClientService]] = Field(default_factory=dict, description="Client services keyed by client id")
    user_tokens: Dict[str, bool] = Field(default_factory=dict, description="Issued access tokens and active flags")
    counters: Counters = Field(default_factory=Counters, description="Deterministic ID counters")


DATABASE_SCHEMA = [
    Amenity, Level, Program, SessionType, Resource, BookingWindow, ClientType,
    Liability, Location, Staff, ClassDescription, Course, Client, Visit, Class,
    Event, WaitlistEntry, ClassSchedule, Enrollment, PaginationResponse,
    ClientService, EventBooking, Site, Counters, CommunityCenterState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class CommunityCenter:
    """A writable MINDBODY Public API v6 community center environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CommunityCenterState(**config)
        if not self.config.class_schedules:
            self._seed()

    # ------------------------------------------------------------------
    # Seed helpers
    # ------------------------------------------------------------------
    def _seed(self) -> None:
        s = self.config

        def _loc(lid, name, address, phone):
            return Location(
                id=lid, name=name, address=address, address2="", city="San Francisco",
                state_prov_code="CA", postal_code="94110", country="US", phone=phone,
                phone_extension="", latitude=37.7749, longitude=-122.4194,
                has_classes=True, site_id=1, description=name, business_description="",
                additional_image_urls=[], average_rating=4.8,
                total_number_of_ratings=120, total_number_of_deals=0, amenities=[],
            )

        loc101 = _loc(101, "Studio A - Main Building", "123 Main St", "+14155550101")
        loc102 = _loc(102, "Community Hall", "456 Oak Ave", "+14155550102")
        loc103 = _loc(103, "Dance Annex", "123 Market St", "+14155550103")
        loc104 = _loc(104, "Gymnasium", "789 Pine Blvd", "+14155550104")
        s.locations = {101: loc101, 102: loc102, 103: loc103, 104: loc104}

        def _prog(pid, name):
            return Program(id=pid, name=name, schedule_type=None, cancel_offset=10,
                           content_formats=[], pricing_relationships=None)

        program_names = {
            1: "Dance", 2: "Fitness", 3: "Music", 4: "Arts & Crafts", 5: "Kids & Teens",
            6: "Senior Programs", 7: "Cooking", 8: "Language", 9: "Technology", 10: "Special Events",
        }
        s.programs = {pid: _prog(pid, name) for pid, name in program_names.items()}

        def _stype(sid, name, dlen, plen, pid, cat, cat_id, subcat="", subcat_id=0, online=""):
            return SessionType(
                id=sid, name=name, default_time_length=dlen, staff_time_length=plen,
                num_deducted=1, program_id=pid, category=cat, category_id=cat_id,
                subcategory=subcat, subcategory_id=subcat_id, type=None,
                online_description=online, available_for_add_on=False,
            )

        s.session_types = {
            101: _stype(101, "Salsa Series", 75, 75, 1, "Dance", 1, "Latin", 2, "Beginner salsa series"),
            102: _stype(102, "Bachata Series", 75, 75, 1, "Dance", 1, "Latin", 2, "Bachata fundamentals"),
            103: _stype(103, "Merengue 101", 60, 60, 1, "Dance", 1, "Latin", 2, "Merengue essentials"),
            104: _stype(104, "Social Dance", 180, 180, 10, "Special Events", 10, "Social", 11, "Open social dance nights"),
            105: _stype(105, "Drop-In Zumba", 60, 60, 2, "Fitness", 2, "Cardio", 3, "Drop-in zumba"),
            106: _stype(106, "Yoga", 60, 60, 2, "Fitness", 2, "Mind Body", 4, "Morning yoga flow"),
            107: _stype(107, "Water Aerobics", 45, 45, 2, "Fitness", 2, "Aquatics", 5, "Low-impact aqua fitness"),
            108: _stype(108, "Pottery", 120, 120, 4, "Arts & Crafts", 4, "Ceramics", 6, "Pottery wheel basics"),
            109: _stype(109, "Guitar Group", 60, 60, 3, "Music", 3, "Instruments", 7, "Beginner guitar group"),
            110: _stype(110, "Teen Hip-Hop", 60, 60, 5, "Kids & Teens", 5, "Dance", 8, "High-energy teen hip-hop"),
        }

        def _staff(sid, first, last, email, is_male, bio, mobile, class_teacher=True):
            return Staff(
                id=sid, first_name=first, last_name=last, display_name=f"{first} {last}",
                name=f"{first} {last}", email=email, bio=bio, address="", city="San Francisco",
                state="CA", country="US", postal_code="94110", home_phone="", mobile_phone=mobile,
                work_phone="", is_male=is_male,
                image_url=f"https://example.mindbodyonline.com/resource/{first.lower()}.jpg",
                appointment_instructor=False, class_teacher=class_teacher, class_assistant=False,
                class_assistant2=False, independent_contractor=False,
                always_allow_double_booking=False, sort_order=sid,
                employment_start="2020-01-01T00:00:00Z", employment_end=None,
                provider_ids=[], staff_settings=None, emp_id=f"E{sid}",
            )

        s.staff = {
            501: _staff(501, "Rosa", "Delgado", "rosa@maplewoodcc.org", False, "Salsa instructor.", "+14155550501"),
            502: _staff(502, "Mateo", "Cruz", "mateo@maplewoodcc.org", True, "Bachata and musicality coach.", "+14155550502"),
            503: _staff(503, "Elena", "Vasquez", "elena@maplewoodcc.org", False, "Merengue and latin rhythms.", "+14155550503"),
            504: _staff(504, "Jasmine", "Lee", "jasmine@maplewoodcc.org", False, "Zumba certified instructor.", "+14155550504"),
            505: _staff(505, "Marcus", "Webb", "marcus@maplewoodcc.org", True, "Yoga and mindfulness teacher.", "+14155550505"),
            506: _staff(506, "Priya", "Patel", "priya@maplewoodcc.org", False, "Water aerobics specialist.", "+14155550506"),
            507: _staff(507, "Sam", "Okafor", "sam@maplewoodcc.org", True, "Ceramics and pottery artist.", "+14155550507"),
            508: _staff(508, "Diego", "Fuentes", "diego@maplewoodcc.org", True, "Guitar instructor.", "+14155550508"),
            509: _staff(509, "Aaliyah", "Brown", "aaliyah@maplewoodcc.org", False, "Teen hip-hop choreographer.", "+14155550509"),
            510: _staff(510, "Tom", "Nguyen", "tom@maplewoodcc.org", True, "Front desk and operations manager.", "+14155550510", class_teacher=False),
        }

        def _level(lid, name, desc):
            return Level(id=lid, name=name, description=desc)

        beg = _level(1, "Beginner", "No experience needed")
        inter = _level(2, "Intermediate", "Salsa experience recommended")

        def _cd(cid, name, desc, program, session_type, level, category, cat_id, subcat, subcat_id, notes="", image="", prereq=""):
            return ClassDescription(
                id=cid, name=name, description=desc, notes=notes, prereq=prereq,
                image_url=image if image else f"https://example.mindbodyonline.com/resource/cd{cid}.jpg",
                last_updated="2025-08-01T10:00:00Z", active=True, level=level,
                program=program, session_type=session_type, category=category,
                category_id=cat_id, subcategory=subcat, subcategory_id=subcat_id,
            )

        prog1 = s.programs[1]
        prog2 = s.programs[2]
        prog3 = s.programs[3]
        prog4 = s.programs[4]
        prog5 = s.programs[5]
        prog10 = s.programs[10]
        st101 = s.session_types[101]
        st102 = s.session_types[102]
        st103 = s.session_types[103]
        st104 = s.session_types[104]
        st105 = s.session_types[105]
        st106 = s.session_types[106]
        st107 = s.session_types[107]
        st108 = s.session_types[108]
        st109 = s.session_types[109]
        st110 = s.session_types[110]

        salsa_img = "https://example.mindbodyonline.com/resource/salsa.jpg"
        social_img = "https://example.mindbodyonline.com/resource/social.jpg"

        s.class_descriptions = {
            1001: _cd(1001, "Salsa Series - Fall",
                      "Learn the fundamentals of salsa: basic step, cross-body lead, and turns.",
                      prog1, st101, beg, "Dance", 1, "Latin", 2,
                      notes="Wear comfortable shoes. Partners rotate.", image=salsa_img),
            1002: _cd(1002, "Salsa Series - Fall Intermediate",
                      "Build on the basics with shines, turns, and musicality.",
                      prog1, st101, inter, "Dance", 1, "Latin", 2,
                      notes="Prerequisite: Salsa Series - Fall or equivalent.", image=salsa_img,
                      prereq="Salsa Series - Fall or equivalent"),
            1003: _cd(1003, "Bachata Basics",
                      "Learn the foundational bachata step and partner work.",
                      prog1, st102, beg, "Dance", 1, "Latin", 2,
                      notes="Bring water. No partner needed."),
            1004: _cd(1004, "Merengue 101",
                      "Merengue essentials for the social floor.",
                      prog1, st103, beg, "Dance", 1, "Latin", 2,
                      notes="Comfortable shoes recommended."),
            1005: _cd(1005, "Salsa On2 Intensive",
                      "Salsa on2 timing, shines, and advanced partner patterns.",
                      prog1, st101, inter, "Dance", 1, "Latin", 2,
                      notes="Intermediate level required."),
            1006: _cd(1006, "Saturday Salsa Social",
                      "Open social dancing with the salsa community.",
                      prog10, st104, beg, "Special Events", 10, "Social", 11,
                      notes="All levels welcome. Cash bar.", image=social_img),
            1007: _cd(1007, "Zumba Drop-In",
                      "High-energy dance fitness set to latin music.",
                      prog2, st105, beg, "Fitness", 2, "Cardio", 3,
                      notes="Drop-in friendly."),
            1008: _cd(1008, "Morning Yoga Flow",
                      "Gentle vinyasa flow to start your day.",
                      prog2, st106, beg, "Fitness", 2, "Mind Body", 4,
                      notes="Bring a mat."),
            1009: _cd(1009, "Water Aerobics",
                      "Low-impact aqua fitness class.",
                      prog2, st107, beg, "Fitness", 2, "Aquatics", 5,
                      notes="Pool provided."),
            1010: _cd(1010, "Pottery Wheel Basics",
                      "Learn to throw clay on the pottery wheel.",
                      prog4, st108, beg, "Arts & Crafts", 4, "Ceramics", 6,
                      notes="Apron provided."),
            1011: _cd(1011, "Guitar Group - Beginner",
                      "Group guitar lessons for beginners.",
                      prog3, st109, beg, "Music", 3, "Instruments", 7,
                      notes="Bring your own guitar."),
            1012: _cd(1012, "Teen Hip-Hop",
                      "High-energy hip-hop choreography for teens.",
                      prog5, st110, beg, "Kids & Teens", 5, "Dance", 8,
                      notes="Ages 13-18."),
        }

        def _sched(sid, cd, staff, loc, days, start_time, end_time, start_date, end_date,
                   allow_open=False, allow_date_forward=True):
            return ClassSchedule(
                id=sid, classes=[], clients=[], course=None, semester_id=1, is_available=True,
                class_description=cd,
                day_sunday="sunday" in days, day_monday="monday" in days,
                day_tuesday="tuesday" in days, day_wednesday="wednesday" in days,
                day_thursday="thursday" in days, day_friday="friday" in days,
                day_saturday="saturday" in days,
                allow_open_enrollment=allow_open, allow_date_forward_enrollment=allow_date_forward,
                start_time=start_time, end_time=end_time, start_date=start_date, end_date=end_date,
                staff=staff, location=loc, frequency_type="Weekly", frequency_interval=1,
            )

        cd1001 = s.class_descriptions[1001]
        cd1002 = s.class_descriptions[1002]
        cd1003 = s.class_descriptions[1003]
        cd1004 = s.class_descriptions[1004]
        cd1005 = s.class_descriptions[1005]
        cd1007 = s.class_descriptions[1007]
        cd1008 = s.class_descriptions[1008]
        cd1009 = s.class_descriptions[1009]
        cd1012 = s.class_descriptions[1012]
        staff501 = s.staff[501]
        staff502 = s.staff[502]
        staff503 = s.staff[503]
        staff504 = s.staff[504]
        staff505 = s.staff[505]
        staff506 = s.staff[506]
        staff509 = s.staff[509]

        s.class_schedules = {
            2001: _sched(2001, cd1001, staff501, loc103, ["tuesday"],
                         "2025-09-09T19:00:00", "2025-09-09T20:30:00", "2025-09-09", "2025-10-28"),
            2002: _sched(2002, cd1001, staff501, loc103, ["thursday"],
                         "2025-09-11T19:00:00", "2025-09-11T20:30:00", "2025-09-11", "2025-10-30"),
            2003: _sched(2003, cd1002, staff502, loc103, ["tuesday"],
                         "2025-09-09T20:45:00", "2025-09-09T22:15:00", "2025-09-09", "2025-10-28"),
            2004: _sched(2004, cd1003, staff502, loc103, ["thursday"],
                         "2025-09-11T20:45:00", "2025-09-11T22:00:00", "2025-09-11", "2025-10-30"),
            2005: _sched(2005, cd1004, staff503, loc103, ["saturday"],
                         "2025-09-13T11:00:00", "2025-09-13T12:00:00", "2025-09-13", "2025-10-25"),
            2006: _sched(2006, cd1005, staff501, loc103, ["saturday"],
                         "2025-09-13T12:30:00", "2025-09-13T14:30:00", "2025-09-13", "2025-10-25"),
            2007: _sched(2007, cd1007, staff504, loc101, ["monday", "wednesday"],
                         "2025-09-08T18:00:00", "2025-09-08T19:00:00", "2025-09-08", "2025-10-29"),
            2008: _sched(2008, cd1008, staff505, loc101, ["monday", "wednesday", "friday"],
                         "2025-09-08T07:00:00", "2025-09-08T08:00:00", "2025-09-08", "2025-10-31"),
            2009: _sched(2009, cd1009, staff506, loc104, ["monday", "wednesday", "friday"],
                         "2025-09-08T09:30:00", "2025-09-08T10:15:00", "2025-09-08", "2025-10-31"),
            2010: _sched(2010, cd1012, staff509, loc104, ["thursday"],
                         "2025-09-11T17:00:00", "2025-09-11T18:00:00", "2025-09-11", "2025-10-30"),
        }

        # Course metadata for every schedule
        for sid, sch in s.class_schedules.items():
            cd = sch.class_description
            sch.course = Course(
                id=sid, name=cd.name if cd else "", description=cd.description if cd else "",
                notes="", start_date=sch.start_date + "T00:00:00Z",
                end_date=sch.end_date + "T00:00:00Z", location=sch.location,
                organizer=sch.staff, program=cd.program if cd else None,
                image_url=cd.image_url if cd else "",
            )

        self._seed_classes()

        # Events -- Saturday Salsa Social
        cd1006 = s.class_descriptions[1006]
        event_data = [
            (4001, "2025-09-13", 38, 35, 2, 2),
            (4002, "2025-09-20", 40, 37, 5, 5),
            (4003, "2025-09-27", 35, 32, 0, 0),
            (4004, "2025-10-04", 29, 26, 0, 0),
            (4005, "2025-10-11", 22, 19, 0, 0),
            (4006, "2025-10-18", 12, 9, 0, 0),
        ]
        for eid, day, total, web, wl_total, wl_web in event_data:
            end_day = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
            s.events[eid] = Event(
                id=eid, class_description=cd1006, location=loc102, staff=staff501,
                booking_window=BookingWindow(
                    start_date_time="2025-08-25T00:00:00Z",
                    end_date_time="2025-10-31T23:59:00Z",
                    daily_start_time="2025-01-01T00:00:00Z",
                    daily_end_time="2025-01-01T23:59:00Z",
                ),
                max_capacity=40, total_booked=total, web_capacity=40, web_booked=web,
                total_booked_waitlist=wl_total, web_booked_waitlist=wl_web,
                is_waitlist_available=True, wait_list_size=wl_total, hide_cancel=False,
                start_date_time=f"{day}T21:00:00", end_date_time=f"{end_day}T00:00:00",
                booking_status="PaymentRequired", image_url=social_img, external_id=None,
                day_saturday=True, start_time=f"{day}T21:00:00", end_time=f"{day}T23:30:00",
                frequency_type="Single", frequency_interval=1,
            )

        # Clients
        def _client(cid, first, last, email, phone, creation="2025-08-15T09:00:00Z"):
            return Client(
                id=str(cid), unique_id=cid, first_name=first, last_name=last, email=email,
                mobile_phone=phone, city="San Francisco", state="CA", postal_code="94110",
                country="US", status="Active", account_balance=0.0,
                creation_date=creation, last_modified_date_time=creation,
                liability=Liability(agreement_date=creation, is_released=True, released_by=1),
                liability_release=True, active=True, action="None",
                send_account_emails=True, send_promotional_emails=True, send_schedule_emails=True,
                home_location=loc103, client_type=ClientType(id=1, name="Participant"),
            )

        s.clients = {
            "1001": _client(1001, "Carmen", "Ortiz", "carmen.ortiz@example.com", "+14155550123"),
            "1002": _client(1002, "David", "Kim", "david.kim@example.com", "+14155550124"),
            "1003": _client(1003, "Fatima", "Al-Sayed", "fatima@example.com", "+14155550125"),
            "1004": _client(1004, "Greg", "Miller", "greg@example.com", "+14155550126"),
            "1005": _client(1005, "Hannah", "Chen", "hannah@example.com", "+14155550127"),
            "1006": _client(1006, "Isabella", "Rossi", "isabella@example.com", "+14155550128"),
            "1007": _client(1007, "Jamal", "Wright", "jamal@example.com", "+14155550129"),
            "1008": _client(1008, "Karen", "Liu", "karen@example.com", "+14155550130"),
            "1009": _client(1009, "Luis", "Herrera", "luis@example.com", "+14155550131"),
            "1010": _client(1010, "Maya", "Patel", "maya@example.com", "+14155550132"),
        }

        # Every seeded client holds a fall pass so payment-required bookings work,
        # except client 1010 whose fall pass has already expired.  Because client
        # services are not exposed by any read tool, booking client 1010 into a
        # payment-required class/event naturally refuses with 1007, keeping the
        # rejected-input error contract observable through ordinary workflow.
        for i, cid in enumerate(sorted(s.clients)):
            expired = (cid == "1010")
            s.client_services[cid] = [
                ClientService(id=90001 + i, service_id=9001, name="Fall Unlimited Pass",
                              num_remaining=999,
                              expiration_date="2025-08-01T00:00:00Z" if expired else None)
            ]

        # Seeded visits and waitlists
        cls3001 = s.classes[3001]
        s.visits[90001] = Visit(
            id=90001, class_id=3001, client_id="1001",
            start_date_time=cls3001.start_date_time, end_date_time=cls3001.end_date_time,
            location_id=103, staff_id=501, name="Salsa Series - Fall", web_signup=True,
            signed_in=False, late_cancelled=False, action="None", service_id=0,
            service_name="", product_id=0, site_id=1, waitlist_entry_id=None,
            last_modified_date_time="2025-09-01T08:00:00Z",
        )

        def _waitlist(wid, class_id, event_id, cid, created):
            s.waitlist_entries[wid] = WaitlistEntry(
                id=wid, class_id=class_id, event_id=event_id, client=s.clients[cid],
                client_id=cid, created_date_time=created, service_id=0, web_submission=True,
            )

        _waitlist(777001, 3004, None, "1003", "2025-09-05T10:00:00Z")
        _waitlist(777002, 3004, None, "1004", "2025-09-06T10:00:00Z")
        _waitlist(777003, 3004, None, "1005", "2025-09-07T10:00:00Z")
        _waitlist(777004, 3006, None, "1009", "2025-09-07T12:00:00Z")
        _waitlist(778001, None, 4001, "1002", "2025-09-06T11:00:00Z")
        _waitlist(778002, None, 4001, "1007", "2025-09-07T11:00:00Z")
        _waitlist(778003, None, 4002, "1006", "2025-09-08T11:30:00Z")
        _waitlist(778004, None, 4002, "1008", "2025-09-08T12:00:00Z")
        _waitlist(778005, None, 4002, "1010", "2025-09-08T12:30:00Z")
        _waitlist(778006, None, 4002, "1001", "2025-09-08T13:00:00Z")
        _waitlist(778007, None, 4002, "1003", "2025-09-08T13:30:00Z")

        # Class waitlist placements also carry a visit with the waitlist entry id.
        for cls_id, wl_id, cid in ((3004, 777001, "1003"), (3004, 777002, "1004"),
                                   (3004, 777003, "1005"), (3006, 777004, "1009")):
            cls = s.classes[cls_id]
            s.visits[90002 + (wl_id - 777001)] = Visit(
                id=90002 + (wl_id - 777001), class_id=cls_id, client_id=cid,
                start_date_time=cls.start_date_time, end_date_time=cls.end_date_time,
                location_id=103, staff_id=501, name=cls.class_description.name if cls.class_description else "",
                web_signup=True, signed_in=False, late_cancelled=False, action="None",
                service_id=0, service_name="", product_id=0, site_id=1,
                waitlist_entry_id=wl_id, last_modified_date_time="2025-09-05T10:00:00Z",
            )

        # Deterministic counters after seeding
        s.counters.client_unique_id = 1011
        s.counters.visit_id = 90050
        s.counters.waitlist_id = 778100
        s.counters.enrollment_id = 5001
        s.counters.event_booking_id = 95001
        s.counters.token_id = 1
        s.counters.service_id = 90011

    def _seed_classes(self) -> None:
        s = self.config
        auto_id = 3100
        booked_counts = {
            3001: (24, 20), 3002: (24, 21), 3003: (24, 22), 3004: (24, 24),
            3005: (24, 23), 3006: (24, 24), 3007: (24, 18), 3008: (24, 15),
            3010: (16, 10), 3020: (20, 12), 3030: (20, 18),
        }
        waitlist_counts = {3004: 3, 3006: 1}

        def default_capacity(sid):
            if sid in (2001, 2002):
                return 24
            if sid == 2003:
                return 16
            if sid == 2008:
                return 25
            return 20

        for sid in sorted(s.class_schedules):
            sch = s.class_schedules[sid]
            day_flags = {
                6: sch.day_sunday, 0: sch.day_monday, 1: sch.day_tuesday,
                2: sch.day_wednesday, 3: sch.day_thursday, 4: sch.day_friday,
                5: sch.day_saturday,
            }
            start = date.fromisoformat(sch.start_date[:10])
            end = date.fromisoformat(sch.end_date[:10])
            start_time_str = sch.start_time[11:19] if len(sch.start_time) > 11 else "00:00:00"
            end_time_str = sch.end_time[11:19] if len(sch.end_time) > 11 else "00:00:00"
            meetings = []
            d = start
            while d <= end:
                if day_flags.get(d.weekday()):
                    meetings.append(d)
                d += timedelta(days=1)
            for idx, md in enumerate(meetings):
                if sid == 2001:
                    cid = 3001 + idx
                elif sid == 2003 and idx == 0:
                    cid = 3010
                elif sid == 2004 and idx == 0:
                    cid = 3020
                elif sid == 2007 and idx == 0:
                    cid = 3030
                else:
                    cid = auto_id
                    auto_id += 1
                max_cap, total = booked_counts.get(cid, (default_capacity(sid), 0))
                wl = waitlist_counts.get(cid, 0)
                web_booked = max(0, total - 2)
                start_dt = f"{md.isoformat()}T{start_time_str}"
                end_dt = f"{md.isoformat()}T{end_time_str}"
                canceled_meeting = (sid == 2010 and idx == len(meetings) - 1)
                s.classes[cid] = Class(
                    id=cid, class_schedule_id=sid,
                    class_description=sch.class_description, staff=sch.staff, location=sch.location,
                    resource=Resource(id=sch.location.id if sch.location else 0,
                                       name=sch.location.name if sch.location else ""),
                    visits=[], clients=[], max_capacity=max_cap, web_capacity=max_cap,
                    total_booked=total, total_signed_in=0, total_booked_waitlist=wl,
                    web_booked=web_booked, semester_id=1, is_canceled=canceled_meeting, substitute=False,
                    active=True, is_waitlist_available=True, is_enrolled=False, hide_cancel=False,
                    is_available=True, start_date_time=start_dt, end_date_time=end_dt,
                    last_modified_date_time="2025-09-01T08:00:00Z",
                    booking_window=BookingWindow(
                        start_date_time="2025-08-25T00:00:00Z",
                        end_date_time=f"{sch.end_date[:10]}T23:59:00Z",
                        daily_start_time="2025-01-01T00:00:00Z",
                        daily_end_time="2025-01-01T23:59:00Z",
                    ),
                    booking_status="PaymentRequired", virtual_stream_link=None,
                    wait_list_size=wl, class_notes=f"Session {idx + 1} of {len(meetings)}.",
                )
        s.counters.class_id = auto_id

    # ------------------------------------------------------------------
    # Output / helper helpers
    # ------------------------------------------------------------------
    def _out(self, model):
        """Serialize a model to a MINDBODY PascalCase dict."""
        return model.model_dump(by_alias=True)

    def _paginate(self, items, limit, offset, key):
        """Wrap a list of models or dicts in a PaginationResponse."""
        try:
            limit = 100 if limit is None else max(0, int(limit))
        except (TypeError, ValueError):
            limit = 100
        try:
            offset = 0 if offset is None else max(0, int(offset))
        except (TypeError, ValueError):
            offset = 0
        total = len(items)
        start = offset if offset < total else total
        start = max(0, min(start, total))
        page = items[start:start + limit]
        out = [self._out(x) if not isinstance(x, dict) else x for x in page]
        pag = PaginationResponse(total_results=total, page_version=1,
                                 requested_limit=limit, requested_offset=offset)
        return {"PaginationResponse": self._out(pag), key: out}

    def _auth_refusal(self) -> dict:
        return {"Message": "Access token is required for this operation.", "ErrorCode": 401}

    def _has_active_token(self) -> bool:
        return any(self.config.user_tokens.values())

    def _resolve_client(self, client_id, unique_id=None):
        if unique_id is not None:
            for cid, client in self.config.clients.items():
                if client.unique_id == unique_id:
                    return client, cid
            return None, None
        if client_id is None:
            return None, None
        client = self.config.clients.get(client_id)
        return (client, client_id) if client is not None else (None, None)

    def _has_applicable_service(self, cid) -> bool:
        for svc in self.config.client_services.get(cid, []):
            if svc.num_remaining > 0 and (svc.expiration_date is None
                                          or svc.expiration_date >= self.config.current_time):
                return True
        return False

    def _validate_client_service(self, cid, client_service_id) -> bool:
        """Return True when the client owns a still-valid service instance."""
        if client_service_id is None:
            return True
        for svc in self.config.client_services.get(cid, []):
            if svc.id == client_service_id and svc.num_remaining > 0 and (
                    svc.expiration_date is None
                    or svc.expiration_date >= self.config.current_time):
                return True
        return False

    def _within_booking_window(self, window) -> bool:
        if window is None:
            return True
        now = self.config.current_time
        if window.start_date_time and now < window.start_date_time:
            return False
        if window.end_date_time and now > window.end_date_time:
            return False
        if window.daily_start_time and window.daily_end_time:
            now_time = now[11:19] if len(now) > 11 else "00:00:00"
            start_time = window.daily_start_time[11:19]
            end_time = window.daily_end_time[11:19]
            if start_time <= end_time:
                if now_time < start_time or now_time > end_time:
                    return False
            else:
                if now_time < start_time and now_time > end_time:
                    return False
        return True

    def _find_any_class_visit(self, cid, class_id):
        for v in self.config.visits.values():
            if v.client_id == cid and v.class_id == class_id and not v.late_cancelled:
                return v
        return None

    def _find_real_class_visit(self, cid, class_id):
        for v in self.config.visits.values():
            if (v.client_id == cid and v.class_id == class_id
                    and v.waitlist_entry_id is None and not v.late_cancelled):
                return v
        return None

    def _find_event_booking(self, cid, event_id):
        for eb in self.config.event_bookings.values():
            if eb.client_id == cid and eb.event_id == event_id:
                return eb
        return None

    def _find_event_waitlist(self, cid, event_id):
        for wl in self.config.waitlist_entries.values():
            if wl.client_id == cid and wl.event_id == event_id:
                return wl
        return None

    def _first_waitlist_for_class(self, class_id):
        entries = [wl for wl in self.config.waitlist_entries.values() if wl.class_id == class_id]
        if not entries:
            return None
        entries.sort(key=lambda w: (w.created_date_time, w.id))
        return entries[0]

    def _first_waitlist_for_event(self, event_id):
        entries = [wl for wl in self.config.waitlist_entries.values() if wl.event_id == event_id]
        if not entries:
            return None
        entries.sort(key=lambda w: (w.created_date_time, w.id))
        return entries[0]

    def _remove_waitlist_visit(self, wl_id):
        for vid, v in list(self.config.visits.items()):
            if v.waitlist_entry_id == wl_id:
                del self.config.visits[vid]

    def _make_class_visit(self, cls, client, cross_performed=False, service_id=0,
                          waitlist_entry_id=None):
        desc = cls.class_description
        return Visit(
            id=self.config.counters.visit_id,
            class_id=cls.id,
            client_id=client.id,
            start_date_time=cls.start_date_time,
            end_date_time=cls.end_date_time,
            location_id=cls.location.id if cls.location else 0,
            staff_id=cls.staff.id if cls.staff else 0,
            name=desc.name if desc else "",
            web_signup=True,
            signed_in=False,
            late_cancelled=False,
            action="None",
            service_id=service_id or 0,
            service_name="",
            product_id=0,
            site_id=1,
            waitlist_entry_id=waitlist_entry_id,
            cross_regional_booking_performed=cross_performed,
            last_modified_date_time=self.config.current_time,
        )

    def _store_visit(self, visit):
        self.config.visits[visit.id] = visit
        self.config.counters.visit_id += 1

    def _make_event_booking(self, event, client):
        return EventBooking(
            id=self.config.counters.event_booking_id,
            event_id=event.id,
            client_id=client.id,
            start_date_time=event.start_date_time,
            end_date_time=event.end_date_time,
            web_signup=True,
            late_cancelled=False,
            created_date_time=self.config.current_time,
        )

    def _store_event_booking(self, booking):
        self.config.event_bookings[booking.id] = booking
        self.config.counters.event_booking_id += 1

    def _class_out(self, cls, client_id=None):
        d = self._out(cls)
        if client_id is not None:
            d["IsEnrolled"] = self._find_real_class_visit(client_id, cls.id) is not None
        return d

    def _staff_location_set(self, location_ids):
        result = set()
        for c in self.config.classes.values():
            if c.location and c.location.id in location_ids and c.staff:
                result.add(c.staff.id)
        for e in self.config.events.values():
            if e.location and e.location.id in location_ids and e.staff:
                result.add(e.staff.id)
        for sch in self.config.class_schedules.values():
            if sch.location and sch.location.id in location_ids and sch.staff:
                result.add(sch.staff.id)
        return result

    def _description_staff_map(self):
        m = {}
        for c in self.config.classes.values():
            if c.class_description and c.staff:
                m.setdefault(c.class_description.id, set()).add(c.staff.id)
        for sch in self.config.class_schedules.values():
            if sch.class_description and sch.staff:
                m.setdefault(sch.class_description.id, set()).add(sch.staff.id)
        return m

    def _description_location_map(self):
        m = {}
        for c in self.config.classes.values():
            if c.class_description and c.location:
                m.setdefault(c.class_description.id, set()).add(c.location.id)
        for sch in self.config.class_schedules.values():
            if sch.class_description and sch.location:
                m.setdefault(sch.class_description.id, set()).add(sch.location.id)
        return m

    def _description_date_map(self):
        m = {}
        for c in self.config.classes.values():
            if c.class_description:
                m.setdefault(c.class_description.id, []).append(c.start_date_time)
        return m

    def _client_has_event_relation(self, cid, event_id):
        if self._find_event_booking(cid, event_id) is not None:
            return True
        return self._find_event_waitlist(cid, event_id) is not None

    def _event_booking_visit_dict(self, eb):
        ev = self.config.events.get(eb.event_id)
        desc = ev.class_description if ev else None
        return {
            "Id": eb.id, "ClassId": 0, "EventId": eb.event_id, "ClientId": eb.client_id,
            "StartDateTime": eb.start_date_time, "EndDateTime": eb.end_date_time,
            "Name": desc.name if desc else "",
            "LocationId": ev.location.id if ev and ev.location else 0,
            "StaffId": ev.staff.id if ev and ev.staff else 0,
            "WebSignup": eb.web_signup, "SignedIn": False, "LateCancelled": eb.late_cancelled,
            "Action": "None", "WaitlistEntryId": None,
        }

    def _event_waitlist_visit_dict(self, wl):
        ev = self.config.events.get(wl.event_id)
        desc = ev.class_description if ev else None
        return {
            "Id": wl.id, "ClassId": 0, "EventId": wl.event_id, "ClientId": wl.client_id,
            "StartDateTime": ev.start_date_time if ev else wl.created_date_time,
            "EndDateTime": ev.end_date_time if ev else "",
            "Name": desc.name if desc else "",
            "LocationId": ev.location.id if ev and ev.location else 0,
            "StaffId": ev.staff.id if ev and ev.staff else 0,
            "WebSignup": wl.web_submission, "SignedIn": False, "LateCancelled": False,
            "Action": "None", "WaitlistEntryId": wl.id,
        }

    def _course_enrollment(self, sid):
        sch = self.config.class_schedules[sid]
        sched_classes = sorted(
            [c for c in self.config.classes.values() if c.class_schedule_id == sid],
            key=lambda c: (c.start_date_time, c.id),
        )
        first = sched_classes[0] if sched_classes else None
        return Enrollment(
            id=sid, class_schedule_id=sid, client_id="",
            start_date=sch.start_date[:10] + "T00:00:00Z",
            end_date=sch.end_date[:10] + "T00:00:00Z",
            visits=[], location=sch.location, staff=sch.staff,
            program=sch.class_description.program if sch.class_description else None,
            class_description=sch.class_description,
            max_capacity=first.max_capacity if first else 0,
            total_booked=first.total_booked if first else 0,
            is_available=sch.is_available,
            waitlist_size=first.wait_list_size if first else 0,
        )

    # ------------------------------------------------------------------
    # Authentication & discovery
    # ------------------------------------------------------------------
    @tool
    def issue_user_token(self, username: Optional[str] = None, password: Optional[str] = None) -> dict:
        """Authenticate staff credentials and obtain the Bearer access token required for writes.

        Args:
            username: Staff username.
            password: Staff password.

        Returns:
            Dictionary with AccessToken, TokenType, and ExpiresIn, or a refusal.
        """
        if not username or not password:
            return {"Message": "Invalid username or password.", "ErrorCode": 401}
        token = f"MB-ACCESS-TOKEN-{self.config.counters.token_id}"
        self.config.counters.token_id += 1
        self.config.user_tokens[token] = True
        return {"AccessToken": token, "TokenType": "Bearer", "ExpiresIn": 86400}

    @tool
    def revoke_user_token(self, access_token: str) -> dict:
        """Invalidate a staff access token for security or recovery.

        Args:
            access_token: The token to revoke.

        Returns:
            An empty successful body.
        """
        if access_token in self.config.user_tokens:
            self.config.user_tokens[access_token] = False
            return {}
        return {"Message": "Access token not found.", "ErrorCode": 401}

    @tool
    def get_sites(self) -> dict:
        """Discover the tenant SiteId and site metadata.

        Returns:
            Dictionary with the tenant Sites list.
        """
        return {"Sites": [self._out(self.config.site)]}

    @tool
    def get_locations(self, site_ids: Optional[List[int]] = None, limit: int = 100, offset: int = 0) -> dict:
        """List center venues and rooms.

        Args:
            site_ids: Only return locations in these sites.
            limit: Maximum results per page.
            offset: Page offset.

        Returns:
            PaginationResponse with Locations.
        """
        items = [loc for loc in self.config.locations.values()
                 if site_ids is None or loc.site_id in site_ids]
        items.sort(key=lambda l: l.id)
        return self._paginate(items, limit, offset, "Locations")

    @tool
    def get_programs(self, program_ids: Optional[List[int]] = None,
                     schedule_type: Optional[str] = None, limit: int = 100, offset: int = 0) -> dict:
        """List catalog buckets such as Dance and Special Events.

        Args:
            program_ids: Only return these programs.
            schedule_type: Only return programs with this schedule type.
            limit: Maximum results per page.
            offset: Page offset.

        Returns:
            PaginationResponse with Programs.
        """
        items = [p for p in self.config.programs.values()
                 if (program_ids is None or p.id in program_ids)
                 and (schedule_type is None or p.schedule_type == schedule_type)]
        items.sort(key=lambda p: p.id)
        return self._paginate(items, limit, offset, "Programs")

    @tool
    def get_session_types(self, program_ids: Optional[List[int]] = None,
                          limit: int = 100, offset: int = 0) -> dict:
        """List service types such as Salsa Series and Social Dance.

        Args:
            program_ids: Only return session types in these programs.
            limit: Maximum results per page.
            offset: Page offset.

        Returns:
            PaginationResponse with SessionTypes.
        """
        items = [st for st in self.config.session_types.values()
                 if program_ids is None or st.program_id in program_ids]
        items.sort(key=lambda s: s.id)
        return self._paginate(items, limit, offset, "SessionTypes")

    @tool
    def get_staff(self, staff_ids: Optional[List[int]] = None,
                  staff_credentials: Optional[str] = None,
                  location_ids: Optional[List[int]] = None,
                  limit: int = 100, offset: int = 0) -> dict:
        """Discover instructors such as the salsa teacher.

        Args:
            staff_ids: Only return these staff members.
            staff_credentials: Filter by staff credentials/login.
            location_ids: Only return staff at these locations.
            limit: Maximum results per page.
            offset: Page offset.

        Returns:
            PaginationResponse with StaffMembers.
        """
        loc_staff = self._staff_location_set(location_ids) if location_ids is not None else None
        items = []
        for st in self.config.staff.values():
            if staff_ids is not None and st.id not in staff_ids:
                continue
            if staff_credentials:
                creds = staff_credentials.lower()
                if not (creds in st.email.lower() or creds in st.display_name.lower()
                        or creds in st.name.lower() or st.emp_id.lower() == creds):
                    continue
            if loc_staff is not None and st.id not in loc_staff:
                continue
            items.append(st)
        items.sort(key=lambda s: s.id)
        return self._paginate(items, limit, offset, "StaffMembers")

    # ------------------------------------------------------------------
    # Catalog & schedule
    # ------------------------------------------------------------------
    @tool
    def get_class_descriptions(self, program_ids: Optional[List[int]] = None,
                               staff_ids: Optional[List[int]] = None,
                               location_ids: Optional[List[int]] = None,
                               start_class_date_time: Optional[str] = None,
                               end_class_date_time: Optional[str] = None,
                               limit: int = 100, offset: int = 0) -> dict:
        """Browse the fall catalog offerings.

        Args:
            program_ids: Only return descriptions in these programs.
            staff_ids: Only return descriptions taught by these staff.
            location_ids: Only return descriptions at these locations.
            start_class_date_time: Only return descriptions with classes starting at or after this timestamp.
            end_class_date_time: Only return descriptions with classes ending at or before this timestamp.
            limit: Maximum results per page.
            offset: Page offset.

        Returns:
            PaginationResponse with ClassDescriptions.
        """
        staff_map = self._description_staff_map() if staff_ids is not None else {}
        loc_map = self._description_location_map() if location_ids is not None else {}
        date_map = self._description_date_map()
        items = []
        for d in self.config.class_descriptions.values():
            if program_ids is not None and (not d.program or d.program.id not in program_ids):
                continue
            if staff_ids is not None and not (staff_map.get(d.id, set()) & set(staff_ids)):
                continue
            if location_ids is not None and not (loc_map.get(d.id, set()) & set(location_ids)):
                continue
            if start_class_date_time is not None or end_class_date_time is not None:
                ok = False
                for dt in date_map.get(d.id, []):
                    if start_class_date_time is not None and dt < start_class_date_time:
                        continue
                    if end_class_date_time is not None and dt > end_class_date_time:
                        continue
                    ok = True
                    break
                if not ok:
                    continue
            items.append(d)
        items.sort(key=lambda x: x.id)
        return self._paginate(items, limit, offset, "ClassDescriptions")

    @tool
    def get_class_schedules(self, class_schedule_ids: Optional[List[int]] = None,
                            location_ids: Optional[List[int]] = None,
                            program_ids: Optional[List[int]] = None,
                            staff_ids: Optional[List[int]] = None,
                            start_date: Optional[str] = None,
                            end_date: Optional[str] = None,
                            limit: int = 100, offset: int = 0) -> dict:
        """Find recurring series such as the fall Salsa Series.

        Args:
            class_schedule_ids: Only return these schedule ids.
            location_ids: Only return schedules at these locations.
            program_ids: Only return schedules in these programs.
            staff_ids: Only return schedules taught by these staff.
            start_date: Only return schedules overlapping this start date.
            end_date: Only return schedules overlapping this end date.
            limit: Maximum results per page.
            offset: Page offset.

        Returns:
            PaginationResponse with ClassSchedules.
        """
        items = []
        for sch in self.config.class_schedules.values():
            if class_schedule_ids is not None and sch.id not in class_schedule_ids:
                continue
            if location_ids is not None and (not sch.location or sch.location.id not in location_ids):
                continue
            if program_ids is not None and (not sch.class_description or not sch.class_description.program
                                            or sch.class_description.program.id not in program_ids):
                continue
            if staff_ids is not None and (not sch.staff or sch.staff.id not in staff_ids):
                continue
            if start_date is not None and sch.end_date[:10] < start_date[:10]:
                continue
            if end_date is not None and sch.start_date[:10] > end_date[:10]:
                continue
            items.append(sch)
        items.sort(key=lambda s: s.id)
        return self._paginate(items, limit, offset, "ClassSchedules")

    @tool
    def get_classes(self, class_ids: Optional[List[int]] = None,
                    class_schedule_ids: Optional[List[int]] = None,
                    location_ids: Optional[List[int]] = None,
                    program_ids: Optional[List[int]] = None,
                    staff_ids: Optional[List[int]] = None,
                    start_date_time: Optional[str] = None,
                    end_date_time: Optional[str] = None,
                    client_id: Optional[str] = None,
                    hide_canceled_classes: bool = False,
                    limit: int = 100, offset: int = 0) -> dict:
        """List dated class meetings with live capacity.

        Args:
            class_ids: Only return these classes.
            class_schedule_ids: Only return classes from these schedules.
            location_ids: Only return classes at these locations.
            program_ids: Only return classes in these programs.
            staff_ids: Only return classes taught by these staff.
            start_date_time: Only return classes starting at or after this timestamp.
            end_date_time: Only return classes ending at or before this timestamp.
            client_id: Only return classes involving this client.
            hide_canceled_classes: Whether to exclude canceled classes.
            limit: Maximum results per page.
            offset: Page offset.

        Returns:
            PaginationResponse with Classes.
        """
        items = []
        for c in self.config.classes.values():
            if class_ids is not None and c.id not in class_ids:
                continue
            if class_schedule_ids is not None and c.class_schedule_id not in class_schedule_ids:
                continue
            if location_ids is not None and (not c.location or c.location.id not in location_ids):
                continue
            if program_ids is not None and (not c.class_description or not c.class_description.program
                                            or c.class_description.program.id not in program_ids):
                continue
            if staff_ids is not None and (not c.staff or c.staff.id not in staff_ids):
                continue
            if start_date_time is not None and c.start_date_time < start_date_time:
                continue
            if end_date_time is not None and c.end_date_time > end_date_time:
                continue
            if client_id is not None and self._find_any_class_visit(client_id, c.id) is None:
                continue
            if hide_canceled_classes and c.is_canceled:
                continue
            items.append(c)
        items.sort(key=lambda x: (x.start_date_time, x.id))
        out = [self._class_out(c, client_id) for c in items]
        return self._paginate(out, limit, offset, "Classes")

    @tool
    def get_events(self, event_ids: Optional[List[int]] = None,
                   location_ids: Optional[List[int]] = None,
                   program_ids: Optional[List[int]] = None,
                   staff_ids: Optional[List[int]] = None,
                   start_date_time: Optional[str] = None,
                   end_date_time: Optional[str] = None,
                   client_id: Optional[str] = None,
                   limit: int = 100, offset: int = 0) -> dict:
        """List one-off events such as Saturday Salsa Social with live capacity.

        Args:
            event_ids: Only return these events.
            location_ids: Only return events at these locations.
            program_ids: Only return events in these programs.
            staff_ids: Only return events taught by these staff.
            start_date_time: Only return events starting at or after this timestamp.
            end_date_time: Only return events ending at or before this timestamp.
            client_id: Only return events involving this client.
            limit: Maximum results per page.
            offset: Page offset.

        Returns:
            PaginationResponse with Events.
        """
        items = []
        for e in self.config.events.values():
            if event_ids is not None and e.id not in event_ids:
                continue
            if location_ids is not None and (not e.location or e.location.id not in location_ids):
                continue
            if program_ids is not None and (not e.class_description or not e.class_description.program
                                            or e.class_description.program.id not in program_ids):
                continue
            if staff_ids is not None and (not e.staff or e.staff.id not in staff_ids):
                continue
            if start_date_time is not None and e.start_date_time < start_date_time:
                continue
            if end_date_time is not None and e.end_date_time > end_date_time:
                continue
            if client_id is not None and not self._client_has_event_relation(client_id, e.id):
                continue
            items.append(e)
        items.sort(key=lambda x: (x.start_date_time, x.id))
        return self._paginate(items, limit, offset, "Events")

    # ------------------------------------------------------------------
    # Registration (writes)
    # ------------------------------------------------------------------
    @tool
    def add_client(self, first_name: Optional[str] = None, last_name: Optional[str] = None,
                   email: Optional[str] = None, mobile_phone: Optional[str] = None,
                   birth_date: Optional[str] = None, send_account_emails: bool = True,
                   send_account_texts: bool = False, send_promotional_emails: bool = True,
                   send_schedule_emails: bool = True, send_schedule_texts: bool = False,
                   client_type: Optional[dict] = None) -> dict:
        """Create a new participant client.

        Args:
            first_name: Client first name.
            last_name: Client last name.
            email: Client email.
            mobile_phone: Client mobile phone.
            birth_date: Client birth date timestamp.
            send_account_emails: Send account emails.
            send_account_texts: Send account texts.
            send_promotional_emails: Send promotional emails.
            send_schedule_emails: Send schedule emails.
            send_schedule_texts: Send schedule texts.
            client_type: ClientType object with Id and Name.

        Returns:
            Dictionary with the created Client, or a refusal.
        """
        if not self._has_active_token():
            return self._auth_refusal()
        if not first_name or not last_name or not email:
            return {"Message": "Required client fields are missing.", "ErrorCode": 1001}
        if client_type is not None:
            if not isinstance(client_type, dict):
                return {"Message": "Invalid client type.", "ErrorCode": 1001}
            allowed_keys = {"Id", "Name", "id", "name"}
            if any(k not in allowed_keys for k in client_type.keys()):
                return {"Message": "Invalid client type.", "ErrorCode": 1001}
            try:
                parsed_client_type = ClientType(**client_type)
            except Exception:
                return {"Message": "Invalid client type.", "ErrorCode": 1001}
        else:
            parsed_client_type = ClientType()
        cid_int = self.config.counters.client_unique_id
        self.config.counters.client_unique_id += 1
        cid = str(cid_int)
        now = self.config.current_time
        client = Client(
            id=cid, unique_id=cid_int, first_name=first_name, last_name=last_name,
            email=email, mobile_phone=mobile_phone or "", birth_date=birth_date,
            status="Active", account_balance=0.0, creation_date=now,
            last_modified_date_time=now,
            liability=Liability(agreement_date=None, is_released=False, released_by=None),
            liability_release=False, active=True, action="None",
            send_account_emails=send_account_emails, send_account_texts=send_account_texts,
            send_promotional_emails=send_promotional_emails,
            send_schedule_emails=send_schedule_emails, send_schedule_texts=send_schedule_texts,
            home_location=self.config.locations.get(103),
            client_type=parsed_client_type,
        )
        self.config.clients[cid] = client
        svc = ClientService(id=self.config.counters.service_id, service_id=9001,
                            name="Fall Unlimited Pass", num_remaining=999, expiration_date=None)
        self.config.client_services[cid] = [svc]
        self.config.counters.service_id += 1
        return {"Client": self._out(client)}

    @tool
    def update_client(self, client_id: Optional[str] = None, email: Optional[str] = None,
                      mobile_phone: Optional[str] = None, status: Optional[str] = None,
                      send_promotional_emails: Optional[bool] = None,
                      notes: Optional[str] = None) -> dict:
        """Update an existing participant's contact details or preferences.

        Args:
            client_id: Canonical client id to update.
            email: New email.
            mobile_phone: New mobile phone.
            status: New status.
            send_promotional_emails: New promotional email preference.
            notes: New client notes.

        Returns:
            Dictionary with the updated Client, or a refusal.
        """
        if not self._has_active_token():
            return self._auth_refusal()
        client = self.config.clients.get(client_id or "")
        if client is None:
            return {"Message": "Client not found.", "ErrorCode": 1002}
        if email is not None:
            client.email = email
        if mobile_phone is not None:
            client.mobile_phone = mobile_phone
        if status is not None:
            client.status = status
        if send_promotional_emails is not None:
            client.send_promotional_emails = send_promotional_emails
        if notes is not None:
            client.notes = notes
        client.last_modified_date_time = self.config.current_time
        return {"Client": self._out(client)}

    @tool
    def add_client_to_class(self, client_id: Optional[str] = None, class_id: Optional[int] = None,
                            test: bool = False, require_payment: bool = True,
                            waitlist: bool = False, send_email: bool = True,
                            waitlist_entry_id: Optional[int] = None,
                            client_service_id: Optional[int] = None,
                            cross_regional_booking: bool = False,
                            cross_regional_booking_client_service_site_id: Optional[int] = None,
                            unique_id: Optional[int] = None) -> dict:
        """Book a client into a single class meeting, or waitlist when full.

        Args:
            client_id: Canonical client id to book.
            class_id: Class id to book; obtained from get_classes.
            test: Validate without persisting when true.
            require_payment: Require an applicable service/pass or payment source.
            waitlist: Join the waitlist if the class is full.
            send_email: Send confirmation email.
            waitlist_entry_id: Optional existing waitlist entry id to promote.
            client_service_id: Optional client service id used for payment.
            cross_regional_booking: Allow cross-regional booking.
            cross_regional_booking_client_service_site_id: Sibling site id supplying the service.
            unique_id: Optional alternate client id; takes precedence over ClientId.

        Returns:
            Dictionary with the Visit, or a refusal.
        """
        if not self._has_active_token():
            return self._auth_refusal()
        client, cid = self._resolve_client(client_id, unique_id)
        if client is None:
            return {"Message": "Client not found.", "ErrorCode": 1002}
        cls = self.config.classes.get(class_id or 0)
        if cls is None:
            return {"Message": "Class not found.", "ErrorCode": 1003}
        cross_performed = False
        if cross_regional_booking:
            if cross_regional_booking_client_service_site_id != 1:
                return {"Message": "Cross-regional booking is not available for this site.", "ErrorCode": 1008}
            cross_performed = True
        existing = self._find_any_class_visit(cid, cls.id)
        if existing is not None:
            return {"Visit": self._out(existing)}
        if cls.is_canceled:
            return {"Message": "This class has been canceled.", "ErrorCode": 1004}
        if not cls.is_available:
            return {"Message": "This class is not available for booking.", "ErrorCode": 1004}
        if not self._within_booking_window(cls.booking_window):
            return {"Message": "This class is outside the booking window.", "ErrorCode": 1004}
        if client_service_id is not None and not self._validate_client_service(cid, client_service_id):
            return {"Message": "Client service not found.", "ErrorCode": 1009}
        if require_payment and cls.booking_status == "PaymentRequired":
            if client_service_id is None and not self._has_applicable_service(cid):
                return {"Message": "Payment is required for this class.", "ErrorCode": 1007}

        if cls.total_booked < cls.max_capacity:
            if waitlist_entry_id is not None:
                entry = self.config.waitlist_entries.get(waitlist_entry_id)
                if entry is None or entry.client_id != cid or entry.class_id != cls.id:
                    return {"Message": "Waitlist entry not found.", "ErrorCode": 1006}
                visit = self._make_class_visit(cls, client, cross_performed,
                                               client_service_id or 0, None)
                if test:
                    return {"Visit": self._out(visit)}
                del self.config.waitlist_entries[waitlist_entry_id]
                self._remove_waitlist_visit(waitlist_entry_id)
                cls.total_booked_waitlist = max(0, cls.total_booked_waitlist - 1)
                cls.wait_list_size = max(0, cls.wait_list_size - 1)
                self._store_visit(visit)
                cls.total_booked += 1
                if cls.web_booked < cls.web_capacity:
                    cls.web_booked += 1
                cls.last_modified_date_time = self.config.current_time
                return {"Visit": self._out(visit)}
            visit = self._make_class_visit(cls, client, cross_performed,
                                           client_service_id or 0, None)
            if test:
                return {"Visit": self._out(visit)}
            self._store_visit(visit)
            cls.total_booked += 1
            if cls.web_booked < cls.web_capacity:
                cls.web_booked += 1
            cls.last_modified_date_time = self.config.current_time
            return {"Visit": self._out(visit)}

        # Full class
        if waitlist and cls.is_waitlist_available:
            entry = WaitlistEntry(id=self.config.counters.waitlist_id, class_id=cls.id,
                                  event_id=None, client=client, client_id=cid,
                                  created_date_time=self.config.current_time,
                                  service_id=0, web_submission=True)
            visit = self._make_class_visit(cls, client, cross_performed, 0, entry.id)
            if test:
                return {"Visit": self._out(visit)}
            self.config.waitlist_entries[entry.id] = entry
            self.config.counters.waitlist_id += 1
            self._store_visit(visit)
            cls.total_booked_waitlist += 1
            cls.wait_list_size += 1
            cls.last_modified_date_time = self.config.current_time
            return {"Visit": self._out(visit)}
        if cls.is_waitlist_available:
            return {"Message": "This class is full. Please join the waitlist.", "ErrorCode": 1004}
        return {"Message": "This class is full and the waitlist is not available.", "ErrorCode": 1004}

    @tool
    def add_client_to_event(self, client_id: Optional[str] = None, event_id: Optional[int] = None,
                            test: bool = False, send_email: bool = True, waitlist: bool = False,
                            client_service_id: Optional[int] = None,
                            cross_regional_booking: bool = False,
                            cross_regional_booking_client_service_site_id: Optional[int] = None) -> dict:
        """Book a client into a Saturday Social event slot, or waitlist when full.

        Args:
            client_id: Canonical client id to book.
            event_id: Event id to book; obtained from get_events.
            test: Validate without persisting when true.
            send_email: Send confirmation email.
            waitlist: Join the waitlist if the event is full.
            client_service_id: Optional client service id; validated when the event requires payment.
            cross_regional_booking: Allow cross-regional booking.
            cross_regional_booking_client_service_site_id: Sibling site id supplying the service.

        Returns:
            Dictionary with the updated Event, or a refusal.
        """
        if not self._has_active_token():
            return self._auth_refusal()
        client = self.config.clients.get(client_id or "")
        if client is None:
            return {"Message": "Client not found.", "ErrorCode": 1002}
        event = self.config.events.get(event_id or 0)
        if event is None:
            return {"Message": "Event not found.", "ErrorCode": 1003}
        if cross_regional_booking:
            if cross_regional_booking_client_service_site_id != 1:
                return {"Message": "Cross-regional booking is not available for this site.", "ErrorCode": 1008}
        if self._find_event_booking(client_id, event.id) is not None:
            return {"Event": self._out(event)}
        if self._find_event_waitlist(client_id, event.id) is not None:
            return {"Event": self._out(event)}
        if not self._within_booking_window(event.booking_window):
            return {"Message": "This event is outside the booking window.", "ErrorCode": 1004}
        if client_service_id is not None and not self._validate_client_service(client_id, client_service_id):
            return {"Message": "Client service not found.", "ErrorCode": 1009}
        if event.booking_status == "PaymentRequired":
            if client_service_id is None and not self._has_applicable_service(client_id):
                return {"Message": "Payment is required for this event.", "ErrorCode": 1007}

        if event.total_booked < event.max_capacity:
            booking = self._make_event_booking(event, client)
            if test:
                result = event.model_copy(deep=True)
                result.total_booked += 1
                if result.web_booked < result.web_capacity:
                    result.web_booked += 1
                return {"Event": self._out(result)}
            self._store_event_booking(booking)
            event.total_booked += 1
            if event.web_booked < event.web_capacity:
                event.web_booked += 1
            return {"Event": self._out(event)}

        if waitlist and event.is_waitlist_available:
            entry = WaitlistEntry(id=self.config.counters.waitlist_id, class_id=None,
                                  event_id=event.id, client=client, client_id=client_id,
                                  created_date_time=self.config.current_time,
                                  service_id=0, web_submission=True)
            if test:
                result = event.model_copy(deep=True)
                result.total_booked_waitlist += 1
                result.web_booked_waitlist += 1
                result.wait_list_size += 1
                return {"Event": self._out(result)}
            self.config.waitlist_entries[entry.id] = entry
            self.config.counters.waitlist_id += 1
            event.total_booked_waitlist += 1
            event.web_booked_waitlist += 1
            event.wait_list_size += 1
            return {"Event": self._out(event)}
        if event.is_waitlist_available:
            return {"Message": "This event is full. Please join the waitlist.", "ErrorCode": 1004}
        return {"Message": "This event is full and the waitlist is not available.", "ErrorCode": 1004}

    @tool
    def add_client_to_enrollment(self, client_id: Optional[str] = None, class_id: Optional[int] = None,
                                 test: bool = False, require_payment: bool = True,
                                 waitlist: bool = False, send_email: bool = True,
                                 client_service_id: Optional[int] = None,
                                 start_date: Optional[str] = None,
                                 cross_regional_booking: bool = False,
                                 cross_regional_booking_client_service_site_id: Optional[int] = None,
                                 unique_id: Optional[int] = None) -> dict:
        """Enroll a participant in an entire recurring series.

        Args:
            client_id: Canonical client id to enroll.
            class_id: ClassSchedule id of the series; obtained from get_class_schedules.
            test: Validate without persisting when true.
            require_payment: Require an applicable service/pass for the enrolled meetings.
            waitlist: Join the waitlist if a meeting is full.
            send_email: Send confirmation email.
            client_service_id: Optional client service id.
            start_date: Optional enrollment start date; defaults to the series start.
            cross_regional_booking: Allow cross-regional booking.
            cross_regional_booking_client_service_site_id: Sibling site id supplying the service.
            unique_id: Optional alternate client id; takes precedence over ClientId.

        Returns:
            Dictionary with the Enrollment, or a refusal.
        """
        if not self._has_active_token():
            return self._auth_refusal()
        client, cid = self._resolve_client(client_id, unique_id)
        if client is None:
            return {"Message": "Client not found.", "ErrorCode": 1002}
        sch = self.config.class_schedules.get(class_id or 0)
        if sch is None:
            return {"Message": "Class schedule not found.", "ErrorCode": 1003}
        if cross_regional_booking:
            if cross_regional_booking_client_service_site_id != 1:
                return {"Message": "Cross-regional booking is not available for this site.", "ErrorCode": 1008}
        for enr in self.config.enrollments.values():
            if enr.client_id == cid and enr.class_schedule_id == class_id:
                return {"Enrollment": self._out(enr)}
        if not sch.is_available:
            return {"Message": "Enrollment is not available for this series.", "ErrorCode": 1005}
        eff_start = (start_date or sch.start_date)[:10]
        sched_start = sch.start_date[:10]
        now = self.config.current_time[:10]
        if not sch.allow_open_enrollment and eff_start > sched_start:
            return {"Message": "Enrollment is not available for this series.", "ErrorCode": 1005}
        if not sch.allow_date_forward_enrollment and eff_start > now:
            return {"Message": "Enrollment is not available for this series.", "ErrorCode": 1005}
        if client_service_id is not None and not self._validate_client_service(cid, client_service_id):
            return {"Message": "Client service not found.", "ErrorCode": 1009}
        if require_payment:
            if client_service_id is None and not self._has_applicable_service(cid):
                return {"Message": "Payment is required for this series.", "ErrorCode": 1007}

        sched_classes = sorted(
            [c for c in self.config.classes.values() if c.class_schedule_id == class_id],
            key=lambda c: (c.start_date_time, c.id),
        )
        created_visits = []
        for cls in sched_classes:
            if cls.start_date_time[:10] < eff_start:
                continue
            if cls.is_canceled:
                continue
            if not self._within_booking_window(cls.booking_window):
                continue
            if self._find_any_class_visit(cid, cls.id) is not None:
                continue
            if cls.total_booked < cls.max_capacity:
                visit = self._make_class_visit(cls, client, False, client_service_id or 0, None)
                created_visits.append(visit)
                if not test:
                    self._store_visit(visit)
                    cls.total_booked += 1
                    if cls.web_booked < cls.web_capacity:
                        cls.web_booked += 1
                    cls.last_modified_date_time = self.config.current_time
            elif waitlist and cls.is_waitlist_available:
                entry = WaitlistEntry(id=self.config.counters.waitlist_id, class_id=cls.id,
                                      event_id=None, client=client, client_id=cid,
                                      created_date_time=self.config.current_time,
                                      service_id=0, web_submission=True)
                visit = self._make_class_visit(cls, client, False, 0, entry.id)
                created_visits.append(visit)
                if not test:
                    self.config.waitlist_entries[entry.id] = entry
                    self.config.counters.waitlist_id += 1
                    self._store_visit(visit)
                    cls.total_booked_waitlist += 1
                    cls.wait_list_size += 1
                    cls.last_modified_date_time = self.config.current_time

        first = sched_classes[0] if sched_classes else None
        enr = Enrollment(
            id=self.config.counters.enrollment_id, class_schedule_id=class_id, client_id=cid,
            start_date=eff_start + "T00:00:00Z", end_date=sch.end_date[:10] + "T00:00:00Z",
            visits=created_visits, location=sch.location, staff=sch.staff,
            program=sch.class_description.program if sch.class_description else None,
            class_description=sch.class_description,
            max_capacity=first.max_capacity if first else 0,
            total_booked=first.total_booked if first else 0,
            is_available=sch.is_available,
            waitlist_size=first.wait_list_size if first else 0,
        )
        if test:
            return {"Enrollment": self._out(enr)}
        self.config.enrollments[enr.id] = enr
        self.config.counters.enrollment_id += 1
        return {"Enrollment": self._out(enr)}

    # ------------------------------------------------------------------
    # Verification
    # ------------------------------------------------------------------
    @tool
    def get_enrollments(self, enrollment_ids: Optional[List[int]] = None,
                        class_schedule_ids: Optional[List[int]] = None,
                        location_ids: Optional[List[int]] = None,
                        program_ids: Optional[List[int]] = None,
                        staff_ids: Optional[List[int]] = None,
                        start_date: Optional[str] = None,
                        end_date: Optional[str] = None,
                        limit: int = 100, offset: int = 0) -> dict:
        """List enrollable courses and client enrollments.

        Args:
            enrollment_ids: Only return these enrollment ids.
            class_schedule_ids: Only return enrollments for these schedules.
            location_ids: Only return enrollments at these locations.
            program_ids: Only return enrollments in these programs.
            staff_ids: Only return enrollments taught by these staff.
            start_date: Only return enrollments starting on or after this date.
            end_date: Only return enrollments ending on or before this date.
            limit: Maximum results per page.
            offset: Page offset.

        Returns:
            PaginationResponse with Enrollments.
        """
        records = []
        for sid in sorted(self.config.class_schedules):
            sch = self.config.class_schedules[sid]
            rec = self._course_enrollment(sid)
            if enrollment_ids is not None and rec.id not in enrollment_ids:
                continue
            if class_schedule_ids is not None and rec.class_schedule_id not in class_schedule_ids:
                continue
            if location_ids is not None and (not rec.location or rec.location.id not in location_ids):
                continue
            if program_ids is not None and (not rec.program or rec.program.id not in program_ids):
                continue
            if staff_ids is not None and (not rec.staff or rec.staff.id not in staff_ids):
                continue
            if start_date is not None and rec.start_date[:10] < start_date[:10]:
                continue
            if end_date is not None and rec.end_date[:10] > end_date[:10]:
                continue
            records.append(rec)
        for eid in sorted(self.config.enrollments):
            rec = self.config.enrollments[eid]
            if enrollment_ids is not None and rec.id not in enrollment_ids:
                continue
            if class_schedule_ids is not None and rec.class_schedule_id not in class_schedule_ids:
                continue
            if location_ids is not None and (not rec.location or rec.location.id not in location_ids):
                continue
            if program_ids is not None and (not rec.program or rec.program.id not in program_ids):
                continue
            if staff_ids is not None and (not rec.staff or rec.staff.id not in staff_ids):
                continue
            if start_date is not None and rec.start_date[:10] < start_date[:10]:
                continue
            if end_date is not None and rec.end_date[:10] > end_date[:10]:
                continue
            records.append(rec)
        records.sort(key=lambda r: r.id)
        return self._paginate(records, limit, offset, "Enrollments")

    @tool
    def get_class_visits(self, class_id: Optional[int] = None,
                         class_schedule_id: Optional[int] = None,
                         client_id: Optional[str] = None,
                         start_date_time: Optional[str] = None,
                         end_date_time: Optional[str] = None,
                         limit: int = 100, offset: int = 0) -> dict:
        """Return the roster of Visit bookings for a class.

        Args:
            class_id: Return visits for this class.
            class_schedule_id: Return visits for classes in this schedule.
            client_id: Only return visits for this client.
            start_date_time: Only return visits starting at or after this timestamp.
            end_date_time: Only return visits ending at or before this timestamp.
            limit: Maximum results per page.
            offset: Page offset.

        Returns:
            Dictionary with ClassVisits.
        """
        items = []
        for v in self.config.visits.values():
            if v.waitlist_entry_id is not None or v.late_cancelled:
                continue
            if class_id is not None and v.class_id != class_id:
                continue
            if class_schedule_id is not None:
                c = self.config.classes.get(v.class_id)
                if c is None or c.class_schedule_id != class_schedule_id:
                    continue
            if client_id is not None and v.client_id != client_id:
                continue
            if start_date_time is not None and v.start_date_time < start_date_time:
                continue
            if end_date_time is not None and v.end_date_time > end_date_time:
                continue
            items.append(v)
        items.sort(key=lambda v: v.id)
        try:
            limit = 100 if limit is None else max(0, int(limit))
        except (TypeError, ValueError):
            limit = 100
        try:
            offset = 0 if offset is None else max(0, int(offset))
        except (TypeError, ValueError):
            offset = 0
        total = len(items)
        start = max(0, min(offset, total))
        page = items[start:start + limit]
        return {"ClassVisits": [self._out(v) for v in page]}

    @tool
    def get_client_visits(self, client_id: Optional[str] = None,
                          start_date: Optional[str] = None,
                          end_date: Optional[str] = None,
                          limit: int = 100, offset: int = 0) -> dict:
        """Return a participant's visit history across classes and events.

        Args:
            client_id: Return visits for this client.
            start_date: Only return visits on or after this date.
            end_date: Only return visits on or before this date.
            limit: Maximum results per page.
            offset: Page offset.

        Returns:
            PaginationResponse with Visits.
        """
        if not client_id:
            return self._paginate([], limit, offset, "Visits")
        rows = []
        for v in self.config.visits.values():
            if v.client_id == client_id:
                rows.append(self._out(v))
        for eb in self.config.event_bookings.values():
            if eb.client_id == client_id:
                rows.append(self._event_booking_visit_dict(eb))
        for wl in self.config.waitlist_entries.values():
            if wl.client_id == client_id and wl.event_id is not None:
                rows.append(self._event_waitlist_visit_dict(wl))
        if start_date:
            rows = [r for r in rows if (r.get("StartDateTime") or "")[:10] >= start_date[:10]]
        if end_date:
            rows = [r for r in rows if (r.get("StartDateTime") or "")[:10] <= end_date[:10]]
        rows.sort(key=lambda r: (r.get("StartDateTime") or "", r.get("Id") or 0))
        try:
            limit = 100 if limit is None else max(0, int(limit))
        except (TypeError, ValueError):
            limit = 100
        try:
            offset = 0 if offset is None else max(0, int(offset))
        except (TypeError, ValueError):
            offset = 0
        return self._paginate(rows, limit, offset, "Visits")

    @tool
    def get_clients(self, client_ids: Optional[List[str]] = None,
                    search_text: Optional[str] = None,
                    first_name: Optional[str] = None,
                    last_name: Optional[str] = None,
                    email: Optional[str] = None,
                    limit: int = 100, offset: int = 0) -> dict:
        """Find an existing participant by id, name, or email.

        Args:
            client_ids: Only return these client ids.
            search_text: Free-text client search.
            first_name: Filter by first name.
            last_name: Filter by last name.
            email: Filter by email.
            limit: Maximum results per page.
            offset: Page offset.

        Returns:
            PaginationResponse with Clients.
        """
        items = []
        for cid, client in self.config.clients.items():
            if client_ids is not None and cid not in client_ids:
                continue
            if search_text:
                text = search_text.lower()
                if not (text in client.first_name.lower() or text in client.last_name.lower()
                        or text in client.email.lower()):
                    continue
            if first_name and client.first_name.lower() != first_name.lower():
                continue
            if last_name and client.last_name.lower() != last_name.lower():
                continue
            if email and client.email.lower() != email.lower():
                continue
            items.append(client)
        items.sort(key=lambda c: c.unique_id)
        return self._paginate(items, limit, offset, "Clients")

    @tool
    def get_waitlist_entries(self, class_ids: Optional[List[int]] = None,
                             class_schedule_ids: Optional[List[int]] = None,
                             client_ids: Optional[List[str]] = None,
                             waitlist_entry_ids: Optional[List[int]] = None,
                             limit: int = 100, offset: int = 0) -> dict:
        """Verify class waitlist positions.

        Args:
            class_ids: Only return waitlist entries for these classes.
            class_schedule_ids: Only return waitlist entries for these schedules.
            client_ids: Only return waitlist entries for these clients.
            waitlist_entry_ids: Only return these waitlist entry ids.
            limit: Maximum results per page.
            offset: Page offset.

        Returns:
            PaginationResponse with WaitlistEntries.
        """
        items = []
        for wl in self.config.waitlist_entries.values():
            if wl.class_id is None:
                continue
            if class_ids is not None and wl.class_id not in class_ids:
                continue
            if class_schedule_ids is not None:
                c = self.config.classes.get(wl.class_id)
                if c is None or c.class_schedule_id not in class_schedule_ids:
                    continue
            if client_ids is not None and wl.client_id not in client_ids:
                continue
            if waitlist_entry_ids is not None and wl.id not in waitlist_entry_ids:
                continue
            items.append(wl)
        items.sort(key=lambda w: (w.created_date_time, w.id))
        return self._paginate(items, limit, offset, "WaitlistEntries")

    @tool
    def get_event_waitlist_entries(self, event_ids: Optional[List[int]] = None,
                                   client_ids: Optional[List[str]] = None,
                                   waitlist_entry_ids: Optional[List[int]] = None,
                                   limit: int = 100, offset: int = 0) -> dict:
        """Verify event waitlist positions for socials.

        Args:
            event_ids: Only return waitlist entries for these events.
            client_ids: Only return waitlist entries for these clients.
            waitlist_entry_ids: Only return these waitlist entry ids.
            limit: Maximum results per page.
            offset: Page offset.

        Returns:
            PaginationResponse with EventWaitlistEntries.
        """
        items = []
        for wl in self.config.waitlist_entries.values():
            if wl.event_id is None:
                continue
            if event_ids is not None and wl.event_id not in event_ids:
                continue
            if client_ids is not None and wl.client_id not in client_ids:
                continue
            if waitlist_entry_ids is not None and wl.id not in waitlist_entry_ids:
                continue
            items.append(wl)
        items.sort(key=lambda w: (w.created_date_time, w.id))
        return self._paginate(items, limit, offset, "EventWaitlistEntries")

    # ------------------------------------------------------------------
    # Recovery
    # ------------------------------------------------------------------
    @tool
    def remove_client_from_class(self, client_id: Optional[str] = None,
                                 class_id: Optional[int] = None,
                                 test: bool = False, send_email: bool = True,
                                 late_cancel: bool = False,
                                 cross_regional_booking: bool = False,
                                 cross_regional_booking_client_service_site_id: Optional[int] = None,
                                 unique_id: Optional[int] = None) -> dict:
        """Cancel a class booking, free a slot, and trigger waitlist promotion.

        Args:
            client_id: Canonical client id.
            class_id: Class id of the booking to cancel.
            test: Validate without persisting when true.
            send_email: Send cancellation email.
            late_cancel: Mark the visit as late-cancelled.
            cross_regional_booking: Cross-regional booking flag.
            cross_regional_booking_client_service_site_id: Sibling site id for cross-regional service.
            unique_id: Optional alternate client id; takes precedence over ClientId.

        Returns:
            Dictionary with the updated Class, or a refusal.
        """
        if not self._has_active_token():
            return self._auth_refusal()
        client, cid = self._resolve_client(client_id, unique_id)
        if client is None:
            return {"Message": "Client not found.", "ErrorCode": 1002}
        cls = self.config.classes.get(class_id or 0)
        if cls is None:
            return {"Message": "Class not found.", "ErrorCode": 1003}
        visit = self._find_real_class_visit(cid, cls.id)
        if visit is None:
            return {"Message": "Client is not booked into this class.", "ErrorCode": 1002}
        wl = self._first_waitlist_for_class(cls.id)

        if test:
            result = cls.model_copy(deep=True)
            result.total_booked = max(0, result.total_booked - 1)
            if result.web_booked > 0:
                result.web_booked -= 1
            if wl is not None:
                result.total_booked += 1
                if result.web_booked < result.web_capacity:
                    result.web_booked += 1
                result.total_booked_waitlist = max(0, result.total_booked_waitlist - 1)
                result.wait_list_size = max(0, result.wait_list_size - 1)
            result.last_modified_date_time = self.config.current_time
            return {"Class": self._out(result)}

        if late_cancel:
            visit.late_cancelled = True
            visit.last_modified_date_time = self.config.current_time
        else:
            del self.config.visits[visit.id]
        cls.total_booked = max(0, cls.total_booked - 1)
        if visit.web_signup and cls.web_booked > 0:
            cls.web_booked -= 1

        if wl is not None:
            del self.config.waitlist_entries[wl.id]
            self._remove_waitlist_visit(wl.id)
            promoted_client = self.config.clients.get(wl.client_id)
            if promoted_client is not None:
                new_visit = self._make_class_visit(cls, promoted_client, False, 0, None)
                self._store_visit(new_visit)
                cls.total_booked += 1
                if cls.web_booked < cls.web_capacity:
                    cls.web_booked += 1
            cls.total_booked_waitlist = max(0, cls.total_booked_waitlist - 1)
            cls.wait_list_size = max(0, cls.wait_list_size - 1)
        cls.last_modified_date_time = self.config.current_time
        return {"Class": self._out(cls)}

    @tool
    def remove_client_from_event(self, client_id: Optional[str] = None,
                                 event_id: Optional[int] = None,
                                 test: bool = False, send_email: bool = True) -> dict:
        """Cancel a Saturday Social event booking and trigger waitlist promotion.

        Args:
            client_id: Canonical client id.
            event_id: Event id of the booking to cancel.
            test: Validate without persisting when true.
            send_email: Send cancellation email.

        Returns:
            Dictionary with the updated Event, or a refusal.
        """
        if not self._has_active_token():
            return self._auth_refusal()
        client = self.config.clients.get(client_id or "")
        if client is None:
            return {"Message": "Client not found.", "ErrorCode": 1002}
        event = self.config.events.get(event_id or 0)
        if event is None:
            return {"Message": "Event not found.", "ErrorCode": 1003}
        booking = self._find_event_booking(client_id, event.id)
        if booking is None:
            return {"Message": "Client is not booked into this event.", "ErrorCode": 1002}
        wl = self._first_waitlist_for_event(event.id)

        if test:
            result = event.model_copy(deep=True)
            result.total_booked = max(0, result.total_booked - 1)
            if result.web_booked > 0:
                result.web_booked -= 1
            if wl is not None:
                result.total_booked += 1
                if result.web_booked < result.web_capacity:
                    result.web_booked += 1
                result.total_booked_waitlist = max(0, result.total_booked_waitlist - 1)
                result.web_booked_waitlist = max(0, result.web_booked_waitlist - 1)
                result.wait_list_size = max(0, result.wait_list_size - 1)
            return {"Event": self._out(result)}

        del self.config.event_bookings[booking.id]
        event.total_booked = max(0, event.total_booked - 1)
        if booking.web_signup and event.web_booked > 0:
            event.web_booked -= 1

        if wl is not None:
            del self.config.waitlist_entries[wl.id]
            promoted_client = self.config.clients.get(wl.client_id)
            if promoted_client is not None:
                new_booking = self._make_event_booking(event, promoted_client)
                self._store_event_booking(new_booking)
                event.total_booked += 1
                if event.web_booked < event.web_capacity:
                    event.web_booked += 1
            event.total_booked_waitlist = max(0, event.total_booked_waitlist - 1)
            event.web_booked_waitlist = max(0, event.web_booked_waitlist - 1)
            event.wait_list_size = max(0, event.wait_list_size - 1)
        return {"Event": self._out(event)}

    @tool
    def remove_from_waitlist(self, client_id: Optional[str] = None,
                             class_id: Optional[int] = None,
                             waitlist_entry_id: Optional[int] = None,
                             test: bool = False, send_email: bool = True) -> dict:
        """Remove a client from a class or event waitlist.

        Args:
            client_id: Canonical client id.
            class_id: Class id, or event id for event waitlists, the entry belongs to.
            waitlist_entry_id: Waitlist entry id to remove.
            test: Validate without persisting when true.
            send_email: Send removal notification email.

        Returns:
            An empty successful body, or a refusal.
        """
        if not self._has_active_token():
            return self._auth_refusal()
        entry = self.config.waitlist_entries.get(waitlist_entry_id or 0)
        if entry is None or entry.client_id != client_id:
            return {"Message": "Waitlist entry not found.", "ErrorCode": 1006}
        if class_id is not None:
            if entry.class_id is not None and entry.class_id != class_id:
                return {"Message": "Waitlist entry not found.", "ErrorCode": 1006}
            if entry.event_id is not None and entry.event_id != class_id:
                return {"Message": "Waitlist entry not found.", "ErrorCode": 1006}
        if test:
            return {}
        del self.config.waitlist_entries[entry.id]
        self._remove_waitlist_visit(entry.id)
        if entry.class_id is not None:
            cls = self.config.classes.get(entry.class_id)
            if cls is not None:
                cls.total_booked_waitlist = max(0, cls.total_booked_waitlist - 1)
                cls.wait_list_size = max(0, cls.wait_list_size - 1)
                cls.last_modified_date_time = self.config.current_time
        if entry.event_id is not None:
            event = self.config.events.get(entry.event_id)
            if event is not None:
                event.total_booked_waitlist = max(0, event.total_booked_waitlist - 1)
                event.web_booked_waitlist = max(0, event.web_booked_waitlist - 1)
                event.wait_list_size = max(0, event.wait_list_size - 1)
        return {}


TOOL_CLASS = CommunityCenter
