"""City of Burbank Parks & Recreation / Community Services Department
site-coordination workflow for the Community Arts Grant Program.

The environment models discovering Burbank venues, scheduling site visits,
touring city-owned facilities with department staff, and producing and signing
the Venue Letter of Intent required (recommended) for the grant application.
"""

import calendar
import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference constants
# ---------------------------------------------------------------------------

BURBANK_ZIPS = {
    "91501", "91502", "91503", "91504", "91505", "91506",
    "91507", "91508", "91510", "91521", "91522", "91523", "91526",
}

VENUE_TYPES = [
    "art_gallery", "hall", "library", "mall", "recreation_center",
    "studio", "theater", "place_of_worship", "brewery", "music_school",
    "restaurant", "banquet_hall", "hotel", "country_club", "park",
    "community_center",
]

ROOM_TYPES = [
    "gallery", "studio", "classroom", "gym", "community_room",
    "multipurpose", "auditorium", "outdoor_space",
]

DISCIPLINES = ["visual_arts", "performing_arts", "multi_disciplinary"]

LA_COUNTY_CITIES = {
    "agoura hills", "alhambra", "arcadia", "artesia", "avalon", "azusa",
    "baldwin park", "bell", "bell gardens", "bellflower", "beverly hills",
    "bradbury", "burbank", "calabasas", "carson", "cerritos", "claremont",
    "commerce", "compton", "covina", "cudahy", "culver city", "diamond bar",
    "downey", "duarte", "el monte", "el segundo", "gardena", "glendale",
    "glendora", "hawaiian gardens", "hawthorne", "hermosa beach",
    "hidden hills", "huntington park", "industry", "inglewood", "irwindale",
    "la canada flintridge", "la habra heights", "la mirada", "la puente",
    "la verne", "lakewood", "lancaster", "lawndale", "lomita", "long beach",
    "los angeles", "lynwood", "malibu", "manhattan beach", "maywood",
    "monrovia", "montebello", "monterey park", "norwalk", "palmdale",
    "palos verdes estates", "paramount", "pasadena", "pico rivera",
    "pomona", "rancho palos verdes", "redondo beach", "rolling hills",
    "rolling hills estates", "rosemead", "san dimas", "san fernando",
    "san gabriel", "san marino", "santa clarita", "santa fe springs",
    "santa monica", "sierra madre", "signal hill", "south el monte",
    "south gate", "south pasadena", "temple city", "torrance", "vernon",
    "walnut", "west covina", "west hollywood", "westlake village",
    "whittier",
}

_DAY_INDEX = {
    "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6,
}


def _observed_holidays(year: int):
    """Return ISO date strings for City-observed holidays in a given year."""

    def _nth_weekday(y, m, weekday, n):
        first = date(y, m, 1)
        offset = (weekday - first.weekday()) % 7
        return first + timedelta(days=offset + 7 * (n - 1))

    def _last_weekday(y, m, weekday):
        if m == 12:
            nxt = date(y + 1, 1, 1)
        else:
            nxt = date(y, m + 1, 1)
        last = nxt - timedelta(days=1)
        offset = (last.weekday() - weekday) % 7
        return last - timedelta(days=offset)

    def _observed(d):
        if d.weekday() == 5:  # Saturday observed Friday
            return d - timedelta(days=1)
        if d.weekday() == 6:  # Sunday observed Monday
            return d + timedelta(days=1)
        return d

    days = [
        _observed(date(year, 1, 1)),                 # New Year's Day
        _nth_weekday(year, 1, 0, 3),                 # MLK Jr. Day
        _nth_weekday(year, 2, 0, 3),                 # Presidents' Day
        _last_weekday(year, 5, 0),                   # Memorial Day
        _observed(date(year, 6, 19)),                # Juneteenth
        _observed(date(year, 7, 4)),                 # Independence Day
        _nth_weekday(year, 9, 0, 1),                 # Labor Day
        _nth_weekday(year, 10, 0, 2),                # Indigenous Peoples'/Columbus Day
        _observed(date(year, 11, 11)),               # Veterans Day
        _nth_weekday(year, 11, 3, 4),                # Thanksgiving
        _observed(date(year, 12, 25)),               # Christmas
    ]
    return {d.isoformat() for d in days}


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class Applicant(BaseModel):
    """A grant applicant: an individual professional artist or a 501(c)(3)
    nonprofit arts organization based in Los Angeles County."""

    applicant_id: str = Field(..., description="Primary key, e.g., APL-0001.")
    applicant_type: Literal["individual_artist", "nonprofit_organization"] = Field(
        ..., description="individual_artist | nonprofit_organization."
    )
    legal_name: str = Field(..., description="Artist name or organization legal name.")
    contact_name: str = Field(..., description="Primary contact person.")
    email: str = Field(..., description="Contact email; grant staff contact is communityartsgrant@burbankca.gov.")
    phone: str = Field(..., description="Contact phone.")
    mailing_address: str = Field(..., description="Street address used for residency determination.")
    city: str = Field(..., description="Must be a Los Angeles County city.")
    zip_code: str = Field(..., description="Mailing zip; a Burbank zip sets is_burbank_based.")
    is_burbank_based: bool = Field(..., description="True when zip_code is a Burbank zip; grants +5 Burbank Residency Credit.")
    is_los_angeles_county_based: bool = Field(default=True, description="Eligibility gate; must be true to create an applicant.")
    is_21_or_older: Optional[bool] = Field(default=None, description="Individual artists only; must be true at creation.")
    years_practicing: Optional[int] = Field(default=None, ge=0, description="Individual artists only; must be >= 2.")
    nonprofit_mission: Optional[str] = Field(default=None, description="Organizations only; 501(c)(3) arts/culture mission.")
    public_programming_years: Optional[int] = Field(default=None, ge=0, description="Organizations only; must be >= 2.")


class Project(BaseModel):
    """A proposed arts project the applicant wants to fund and present in Burbank."""

    project_id: str = Field(..., description="Primary key, e.g., PRJ-0007.")
    applicant_id: str = Field(..., description="Foreign key to the owning applicant.")
    title: str = Field(..., description="Project title; appears in the Venue Letter of Intent.")
    discipline: Literal["visual_arts", "performing_arts", "multi_disciplinary"] = Field(
        ..., description="visual_arts | performing_arts | multi_disciplinary."
    )
    description: str = Field(..., description="Project proposal text.")
    planned_start_date: str = Field(..., description="Planned start date (YYYY-MM-DD) inside the grant project period.")
    planned_end_date: str = Field(..., description="Planned end date (YYYY-MM-DD) inside the grant project period.")
    culminating_public_event: bool = Field(default=False, description="True when the project ends in a public event open to the public.")
    target_audience: str = Field(default="", description="Who the project serves, e.g., Burbank residents, businesses, and visitors.")
    community_benefit: str = Field(default="", description="Community benefit text; feeds the Community Access and Impact criterion.")


class Venue(BaseModel):
    """A Burbank venue that can host the proposed project."""

    venue_id: str = Field(..., description="Primary key, e.g., VEN-OVROM-0001.")
    name: str = Field(..., description="Venue name as listed on burbankarts.com or the Parks and Facilities Directory.")
    address: str = Field(..., description="Street address, e.g., 601 S. San Fernando Boulevard.")
    zip_code: str = Field(..., description="Must be a Burbank zip code (91501-91526).")
    venue_type: Literal[
        "art_gallery", "hall", "library", "mall", "recreation_center", "studio",
        "theater", "place_of_worship", "brewery", "music_school", "restaurant",
        "banquet_hall", "hotel", "country_club", "park", "community_center",
    ] = Field(..., description="Venue type from the official venue list.")
    capacity: Optional[int] = Field(default=None, ge=0, description="Seating/occupancy where known; null when unspecified.")
    phone: str = Field(..., description="Venue phone.")
    email: Optional[str] = Field(default=None, description="Venue email; null when not published.")
    contact_person: Optional[str] = Field(default=None, description="Venue representative for LOI signature.")
    is_city_owned: bool = Field(..., description="True for facilities coordinated through Parks and Recreation.")
    open_to_public: bool = Field(..., description="True when open to the public during normal business hours; required for a grant letter.")
    ada_compliant: bool = Field(..., description="True when ADA-compliant; required for a grant letter.")
    hours: str = Field(..., description="Posted hours string, e.g., Mon-Thu 9:00am-9:00pm.")
    reservation_notes: Optional[str] = Field(default=None, description="Rental, capacity, or reservation notes.")
    website: Optional[str] = Field(default=None, description="Venue website; null when not published.")


class Room(BaseModel):
    """A rentable/tourable space inside a city-owned facility."""

    room_id: str = Field(..., description="Primary key, e.g., RM-OVROM-01.")
    facility_id: str = Field(..., description="Foreign key to the city-owned venue that contains the room.")
    room_name: str = Field(..., description="Name, e.g., Art Gallery, Pottery Studio, Gym, Community Room.")
    room_type: Literal[
        "gallery", "studio", "classroom", "gym", "community_room",
        "multipurpose", "auditorium", "outdoor_space",
    ] = Field(..., description="Room type.")
    permit_required: bool = Field(..., description="True when a reservation permit is required.")
    permit_period_hours: Optional[int] = Field(default=None, ge=0, description="Permit block length in hours; null when not applicable.")


class Staff(BaseModel):
    """Parks & Recreation / Community Services Department personnel."""

    staff_id: str = Field(..., description="Primary key, e.g., STF-031.")
    name: str = Field(..., description="Staff member name.")
    title: str = Field(..., description="Title, e.g., Facility Coordinator, Community Arts Grant Coordinator.")
    division: Literal["administration", "recreation_services", "community_services", "landscape_forestry"] = Field(
        ..., description="The Department's four divisions."
    )
    email: str = Field(..., description="Work email; the grant channel is communityartsgrant@burbankca.gov.")
    office_hours: str = Field(
        default="Monday - Friday 8:00 a.m. - 4:30 p.m. (appointments encouraged)",
        description="Availability string.",
    )


class SiteVisit(BaseModel):
    """An appointment to visit a venue to assess it for the proposed project."""

    site_visit_id: str = Field(..., description="Primary key, e.g., SV-1042.")
    applicant_id: str = Field(..., description="Foreign key to the applicant who requested the visit.")
    venue_id: str = Field(..., description="Foreign key to the venue being assessed.")
    project_id: Optional[str] = Field(default=None, description="Optional foreign key to the project.")
    purpose: str = Field(default="", description="Why the visit is requested.")
    preferred_dates: List[str] = Field(default_factory=list, description="List of requested dates (YYYY-MM-DD).")
    status: Literal["requested", "scheduled", "completed", "canceled"] = Field(
        default="requested", description="Lifecycle: requested -> scheduled -> completed | canceled."
    )
    scheduled_date: Optional[str] = Field(default=None, description="Date staff confirms; null until confirmed.")
    scheduled_time: Optional[str] = Field(default=None, description="Time staff confirms; null until confirmed.")
    confirmed_by: Optional[str] = Field(default=None, description="Staff id who confirmed; null until confirmed.")
    notes: Optional[str] = Field(default=None, description="Free text, typically set when the visit is completed.")
    created_at: str = Field(..., description="ISO datetime of creation.")


class Tour(BaseModel):
    """A guided tour of a city-owned facility conducted with department staff."""

    tour_id: str = Field(..., description="Primary key, e.g., TR-0088.")
    applicant_id: str = Field(..., description="Foreign key to the applicant.")
    facility_id: str = Field(..., description="Foreign key to the city-owned venue being toured.")
    scheduled_at: str = Field(..., description="ISO datetime of the guided tour.")
    staff_escort: str = Field(..., description="Staff id escorting the tour.")
    status: Literal["scheduled", "in_progress", "completed", "canceled"] = Field(
        default="scheduled", description="Tour lifecycle status."
    )
    rooms_visited: List[str] = Field(default_factory=list, description="Room ids recorded during the tour.")
    notes: Optional[str] = Field(default=None, description="Observations (ADA access, capacity, load-in, etc.).")
    outcome: Optional[str] = Field(default=None, description="Final assessment; null until completion.")


class VenueLetterOfIntent(BaseModel):
    """The signed Venue Letter of Intent deliverable for the grant application."""

    letter_id: str = Field(..., description="Primary key, e.g., LOI-0301.")
    project_id: str = Field(..., description="Foreign key to the project being hosted.")
    applicant_id: str = Field(..., description="Foreign key to the applicant.")
    venue_id: str = Field(..., description="Foreign key to the hosting venue.")
    format: Literal["template", "email", "letter"] = Field(
        default="template", description="template | email | letter; all three are acceptable to the grant."
    )
    on_letterhead: bool = Field(default=False, description="True when the venue writes the letter on its letterhead.")
    venue_representative_name: str = Field(default="", description="Name of the person signing for the venue.")
    venue_representative_title: str = Field(default="", description="Title of the venue signer.")
    intended_start_date: str = Field(..., description="Date the venue agrees to host; within the grant project period.")
    intended_end_date: str = Field(..., description="Date the venue agrees to host; within the grant project period.")
    project_description_excerpt: str = Field(default="", description="Brief description of the project the venue agrees to host.")
    status: Literal["draft", "pending_signature", "signed", "submitted"] = Field(
        default="draft", description="Letter lifecycle status."
    )
    signed_at: Optional[str] = Field(default=None, description="ISO datetime when signed; null until signing.")
    document_url: Optional[str] = Field(default=None, description="URL of the generated PDF/DOCX artifact.")
    submitted_to_application: bool = Field(default=False, description="False until uploaded to the Jotform application.")
    rendered_letter: Optional[str] = Field(default=None, description="Rendered body text of the letter.")


class GrantCycle(BaseModel):
    """Reference data for the current official grant cycle."""

    cycle_id: str = Field(default="2025", description="Primary key.")
    opens_on: str = Field(default="2025-09-09", description="Grant opportunity opens date.")
    workshop_date: str = Field(default="2025-09-17T16:00:00-07:00", description="Application workshop datetime.")
    office_hours_workshop: str = Field(default="2025-10-01T11:00:00-07:00", description="Office hours workshop/Q&A datetime.")
    application_deadline: str = Field(default="2025-10-17T17:00:00-07:00", description="Applications due (5pm PST).")
    panel_review_window: str = Field(default="November 2025 - December 2025", description="Panel review window.")
    notification_week: str = Field(default="Week of January 5, 2026", description="Grant recipient notification week.")
    project_period_start: str = Field(default="2026-03-01", description="Start of the grant project period.")
    project_period_end: str = Field(default="2027-02-28", description="End of the grant project period.")
    grant_min: int = Field(default=1000, ge=0, description="Minimum grant award in dollars.")
    grant_max: int = Field(default=5000, ge=0, description="Maximum grant award in dollars.")
    application_url: str = Field(default="https://form.jotform.com/252298138360157", description="Application URL.")


# ---------------------------------------------------------------------------
# Reference data seeders
# ---------------------------------------------------------------------------

def _seed_venues() -> Dict[str, Venue]:
    """Build the reference venue table from burbankarts.com and the
    Parks and Facilities Directory."""
    raw = [
        {
            "venue_id": "VEN-OVROM-0001",
            "name": "Ovrom Community Center",
            "address": "601 S. San Fernando Boulevard",
            "zip_code": "91502",
            "venue_type": "community_center",
            "capacity": None,
            "phone": "(818) 238-5435",
            "email": None,
            "contact_person": "Facility Coordinator",
            "is_city_owned": True,
            "open_to_public": True,
            "ada_compliant": True,
            "hours": "Mon-Thu 9:00am-9:00pm; Fri 9:00am-5:00pm; Sat 9:00am-4:00pm; Sun Closed",
            "reservation_notes": "Basketball Court (lighted) | Picnic Tables | Playground | Restrooms. Park permits via Parks and Recreation Administrative Office, 150 N. Third Street, (818) 238-5300.",
            "website": None,
        },
        {
            "venue_id": "VEN-BLUEKE-0002",
            "name": "Betsy Lueke Creative Arts Center Gallery",
            "address": "1100 W. Clark Avenue",
            "zip_code": "91506",
            "venue_type": "art_gallery",
            "capacity": None,
            "phone": "(818) 238-5397",
            "email": None,
            "contact_person": "Creative Arts Coordinator",
            "is_city_owned": True,
            "open_to_public": True,
            "ada_compliant": True,
            "hours": "Mon-Thu 9:00am-9:00pm; Fri 9:00am-7:00pm; Sat 9:00am-1:00pm",
            "reservation_notes": "Pottery studio, classroom and art gallery; hosts monthly gallery shows.",
            "website": None,
        },
        {
            "venue_id": "VEN-COLONY-0003",
            "name": "The Colony Theatre",
            "address": "555 N. 3rd St",
            "zip_code": "91502",
            "venue_type": "theater",
            "capacity": None,
            "phone": "(818) 558-7000",
            "email": "rentals@colonytheatre.org",
            "contact_person": "Rental Manager",
            "is_city_owned": False,
            "open_to_public": True,
            "ada_compliant": True,
            "hours": "Varies by performance schedule",
            "reservation_notes": "Rental questionnaire online; email rentals@colonytheatre.org.",
            "website": None,
        },
        {
            "venue_id": "VEN-BGC-0004",
            "name": "Boys and Girls Club of Burbank",
            "address": "300 E. Angeleno Ave",
            "zip_code": "91502",
            "venue_type": "hall",
            "capacity": None,
            "phone": "(818) 842-9333",
            "email": None,
            "contact_person": "Program Director",
            "is_city_owned": False,
            "open_to_public": True,
            "ada_compliant": True,
            "hours": "Call for hours",
            "reservation_notes": "Gym $70-100/hr; Warner Bros. Performing Arts Center.",
            "website": None,
        },
        {
            "venue_id": "VEN-BVPL-0005",
            "name": "Buena Vista Branch Public Library",
            "address": "300 N Buena Vista St",
            "zip_code": "91505",
            "venue_type": "library",
            "capacity": None,
            "phone": "(818) 238-5551",
            "email": None,
            "contact_person": "Branch Manager",
            "is_city_owned": True,
            "open_to_public": True,
            "ada_compliant": True,
            "hours": "Mon-Thu 10:00am-8:00pm; Fri-Sat 10:00am-5:00pm; Sun Closed",
            "reservation_notes": "Meeting Room application; (818) 238-5551.",
            "website": None,
        },
        {
            "venue_id": "VEN-FCC-0006",
            "name": "First Christian Church",
            "address": "221 South Sixth Street",
            "zip_code": "91501",
            "venue_type": "place_of_worship",
            "capacity": None,
            "phone": "(818) 845-7459",
            "email": None,
            "contact_person": "Church Administrator",
            "is_city_owned": False,
            "open_to_public": True,
            "ada_compliant": True,
            "hours": "Call for hours",
            "reservation_notes": "2 Halls, Chapel, Lounge Room, Classroom.",
            "website": None,
        },
        {
            "venue_id": "VEN-FPC-0007",
            "name": "First Presbyterian Church of Burbank",
            "address": "521 E Olive Ave",
            "zip_code": "91501",
            "venue_type": "place_of_worship",
            "capacity": None,
            "phone": "(818) 842-5103",
            "email": None,
            "contact_person": "Church Administrator",
            "is_city_owned": False,
            "open_to_public": True,
            "ada_compliant": True,
            "hours": "Call for hours",
            "reservation_notes": "Courtyard, Large Auditorium w/stage, classrooms.",
            "website": None,
        },
        {
            "venue_id": "VEN-GARYMARSHALL-0008",
            "name": "Gary Marshall Theater",
            "address": "4252 Riverside Drive",
            "zip_code": "91505",
            "venue_type": "theater",
            "capacity": 130,
            "phone": "(818) 955-8004",
            "email": None,
            "contact_person": "Theater Manager",
            "is_city_owned": False,
            "open_to_public": True,
            "ada_compliant": True,
            "hours": "Varies by performance schedule",
            "reservation_notes": "Screen/projector available.",
            "website": None,
        },
        {
            "venue_id": "VEN-LACONNECTION-0009",
            "name": "LA Connection Comedy Theatre",
            "address": "3435 W Magnolia Blvd",
            "zip_code": "91505",
            "venue_type": "theater",
            "capacity": 80,
            "phone": "(818) 710-1320 ext. 3",
            "email": None,
            "contact_person": "Theater Manager",
            "is_city_owned": False,
            "open_to_public": True,
            "ada_compliant": True,
            "hours": "Varies by performance schedule",
            "reservation_notes": "Comedy theatre; rental inquiries by phone.",
            "website": None,
        },
        {
            "venue_id": "VEN-LINCOLN-0010",
            "name": "Lincoln Beer Company",
            "address": "3083 N. Lima St.",
            "zip_code": "91504",
            "venue_type": "brewery",
            "capacity": 138,
            "phone": "(818) 861-7169",
            "email": None,
            "contact_person": "Events Manager",
            "is_city_owned": False,
            "open_to_public": True,
            "ada_compliant": True,
            "hours": "Call for hours",
            "reservation_notes": "Indoor/outdoor, A/V.",
            "website": None,
        },
        {
            "venue_id": "VEN-MCCAMBRIDGE-0011",
            "name": "McCambridge Recreation Center",
            "address": "1515 N. Glenoaks Boulevard",
            "zip_code": "91504",
            "venue_type": "recreation_center",
            "capacity": None,
            "phone": "(818) 238-5378",
            "email": None,
            "contact_person": "Recreation Center Coordinator",
            "is_city_owned": True,
            "open_to_public": True,
            "ada_compliant": True,
            "hours": "Mon-Fri 9:00am-9:00pm; Sat 9:00am-4:00pm; Sun Closed",
            "reservation_notes": "Gym; indoor courts.",
            "website": None,
        },
        {
            "venue_id": "VEN-OLIVE-0012",
            "name": "Olive Recreation Center",
            "address": "1111 W. Olive Avenue",
            "zip_code": "91506",
            "venue_type": "recreation_center",
            "capacity": None,
            "phone": "(818) 238-5385",
            "email": None,
            "contact_person": "Recreation Center Coordinator",
            "is_city_owned": True,
            "open_to_public": True,
            "ada_compliant": True,
            "hours": "Mon-Fri 9:00am-9:00pm; Sat 9:00am-4:00pm; Sun Closed",
            "reservation_notes": "Gym; indoor courts.",
            "website": None,
        },
        {
            "venue_id": "VEN-ALVORD-0013",
            "name": "Mary Alvord Recreation Center",
            "address": "3201 W. Verdugo Avenue",
            "zip_code": "91505",
            "venue_type": "recreation_center",
            "capacity": None,
            "phone": "(818) 238-5390",
            "email": None,
            "contact_person": "Recreation Center Coordinator",
            "is_city_owned": True,
            "open_to_public": True,
            "ada_compliant": True,
            "hours": "Mon-Fri 9:00am-9:00pm; Sat 9:00am-4:00pm; Sun Closed",
            "reservation_notes": "Previously Verdugo Recreation Center; gym.",
            "website": None,
        },
        {
            "venue_id": "VEN-SALIT-0014",
            "name": "Salit Conservatory of Music",
            "address": "1001 W Riverside Dr",
            "zip_code": "91506",
            "venue_type": "music_school",
            "capacity": 120,
            "phone": "(818) 967-7952",
            "email": None,
            "contact_person": "Director of Operations",
            "is_city_owned": False,
            "open_to_public": True,
            "ada_compliant": True,
            "hours": "Call for hours",
            "reservation_notes": "2,000 sq ft recital hall.",
            "website": None,
        },
        {
            "venue_id": "VEN-STOUGH-0015",
            "name": "Stough Canyon Park",
            "address": "1335 Lockheed View Drive",
            "zip_code": "91504",
            "venue_type": "park",
            "capacity": None,
            "phone": "(818) 238-5440",
            "email": None,
            "contact_person": "Park Naturalist",
            "is_city_owned": True,
            "open_to_public": True,
            "ada_compliant": True,
            "hours": "Daily 6:00am-10:00pm",
            "reservation_notes": "Grantee venue 2024; Nature Center.",
            "website": None,
        },
        {
            "venue_id": "VEN-STUSPACE-0016",
            "name": "Stu Space Burbank",
            "address": "820 N. Hollywood Way",
            "zip_code": "91505",
            "venue_type": "studio",
            "capacity": 100,
            "phone": "",
            "email": None,
            "contact_person": "Studio Manager",
            "is_city_owned": False,
            "open_to_public": True,
            "ada_compliant": True,
            "hours": "Call for hours",
            "reservation_notes": "1,900 sq ft; rates start $160/hr.",
            "website": None,
        },
        {
            "venue_id": "VEN-VICTORY-0017",
            "name": "The Victory Theatre Center",
            "address": "3326 West Victory Blvd",
            "zip_code": "91505",
            "venue_type": "theater",
            "capacity": 93,
            "phone": "(818) 841-4404",
            "email": None,
            "contact_person": "Theater Manager",
            "is_city_owned": False,
            "open_to_public": True,
            "ada_compliant": True,
            "hours": "Varies by performance schedule",
            "reservation_notes": "Big Victory 93, Little Victory 48.",
            "website": None,
        },
        {
            "venue_id": "VEN-TOWNCENTER-0018",
            "name": "Burbank Town Center",
            "address": "201 E Magnolia Blvd",
            "zip_code": "91502",
            "venue_type": "mall",
            "capacity": None,
            "phone": "(818) 566-8556",
            "email": None,
            "contact_person": "Mall Manager",
            "is_city_owned": False,
            "open_to_public": True,
            "ada_compliant": True,
            "hours": "Mon-Sat 10:00am-9:00pm; Sun 11:00am-7:00pm",
            "reservation_notes": "Indoor and outdoor space.",
            "website": None,
        },
    ]
    return {v["venue_id"]: Venue(**v) for v in raw}


def _seed_rooms() -> Dict[str, Room]:
    """Build the documented rooms/spaces inside city-owned facilities."""
    raw = [
        {
            "room_id": "RM-OVROM-01",
            "facility_id": "VEN-OVROM-0001",
            "room_name": "Community Center",
            "room_type": "multipurpose",
            "permit_required": True,
            "permit_period_hours": 2,
        },
        {
            "room_id": "RM-OVROM-02",
            "facility_id": "VEN-OVROM-0001",
            "room_name": "Basketball Court (lighted)",
            "room_type": "outdoor_space",
            "permit_required": False,
            "permit_period_hours": 4,
        },
        {
            "room_id": "RM-BLUEKE-01",
            "facility_id": "VEN-BLUEKE-0002",
            "room_name": "Art Gallery",
            "room_type": "gallery",
            "permit_required": False,
            "permit_period_hours": None,
        },
        {
            "room_id": "RM-BLUEKE-02",
            "facility_id": "VEN-BLUEKE-0002",
            "room_name": "Pottery Studio",
            "room_type": "studio",
            "permit_required": True,
            "permit_period_hours": 2,
        },
        {
            "room_id": "RM-BLUEKE-03",
            "facility_id": "VEN-BLUEKE-0002",
            "room_name": "Classroom",
            "room_type": "classroom",
            "permit_required": True,
            "permit_period_hours": 2,
        },
        {
            "room_id": "RM-BVPL-01",
            "facility_id": "VEN-BVPL-0005",
            "room_name": "Meeting Room",
            "room_type": "community_room",
            "permit_required": True,
            "permit_period_hours": 2,
        },
        {
            "room_id": "RM-MCCAMBRIDGE-01",
            "facility_id": "VEN-MCCAMBRIDGE-0011",
            "room_name": "Gym",
            "room_type": "gym",
            "permit_required": True,
            "permit_period_hours": 2,
        },
        {
            "room_id": "RM-MCCAMBRIDGE-02",
            "facility_id": "VEN-MCCAMBRIDGE-0011",
            "room_name": "Community Room",
            "room_type": "community_room",
            "permit_required": True,
            "permit_period_hours": 2,
        },
        {
            "room_id": "RM-OLIVE-01",
            "facility_id": "VEN-OLIVE-0012",
            "room_name": "Gym",
            "room_type": "gym",
            "permit_required": True,
            "permit_period_hours": 2,
        },
        {
            "room_id": "RM-ALVORD-01",
            "facility_id": "VEN-ALVORD-0013",
            "room_name": "Gym",
            "room_type": "gym",
            "permit_required": True,
            "permit_period_hours": 2,
        },
        {
            "room_id": "RM-STOUGH-01",
            "facility_id": "VEN-STOUGH-0015",
            "room_name": "Nature Center",
            "room_type": "multipurpose",
            "permit_required": False,
            "permit_period_hours": None,
        },
        {
            "room_id": "RM-STOUGH-02",
            "facility_id": "VEN-STOUGH-0015",
            "room_name": "Picnic Area",
            "room_type": "outdoor_space",
            "permit_required": True,
            "permit_period_hours": 4,
        },
    ]
    return {r["room_id"]: Room(**r) for r in raw}


def _seed_staff() -> Dict[str, Staff]:
    """Build Parks & Recreation / Community Services staff reference data."""
    office = "Monday - Friday 8:00 a.m. - 4:30 p.m. (appointments encouraged)"
    raw = [
        {
            "staff_id": "STF-031",
            "name": "M. Rivera",
            "title": "Facility Coordinator, Parks and Recreation",
            "division": "recreation_services",
            "email": "communityartsgrant@burbankca.gov",
            "office_hours": office,
        },
        {
            "staff_id": "STF-032",
            "name": "Jamie Alvarez",
            "title": "Community Arts Grant Coordinator",
            "division": "community_services",
            "email": "communityartsgrant@burbankca.gov",
            "office_hours": office,
        },
        {
            "staff_id": "STF-033",
            "name": "Riley Chen",
            "title": "Community Services Manager",
            "division": "administration",
            "email": "communityservices@burbankca.gov",
            "office_hours": office,
        },
        {
            "staff_id": "STF-034",
            "name": "Taylor Nguyen",
            "title": "Parks Supervisor",
            "division": "landscape_forestry",
            "email": "parks@burbankca.gov",
            "office_hours": office,
        },
    ]
    return {s["staff_id"]: Staff(**s) for s in raw}


class BurbankParksRecreationState(BaseModel):
    """Top-level scenario model holding the complete environment state."""

    current_time: str = Field(
        default="2025-09-09T08:00:00-07:00",
        description="Deterministic 'now'; advances by a fixed step on successful mutations.",
    )
    applicants: Dict[str, Applicant] = Field(default_factory=dict, description="Applicants keyed by applicant_id.")
    projects: Dict[str, Project] = Field(default_factory=dict, description="Projects keyed by project_id.")
    venues: Dict[str, Venue] = Field(default_factory=_seed_venues, description="Reference venues keyed by venue_id.")
    rooms: Dict[str, Room] = Field(default_factory=_seed_rooms, description="Reference rooms keyed by room_id.")
    staff: Dict[str, Staff] = Field(default_factory=_seed_staff, description="Reference staff keyed by staff_id.")
    site_visits: Dict[str, SiteVisit] = Field(default_factory=dict, description="Site visits keyed by site_visit_id.")
    tours: Dict[str, Tour] = Field(default_factory=dict, description="Tours keyed by tour_id.")
    letters: Dict[str, VenueLetterOfIntent] = Field(default_factory=dict, description="Letters keyed by letter_id.")
    grant_cycle: GrantCycle = Field(default_factory=GrantCycle, description="Current grant cycle reference data.")
    counters: Dict[str, int] = Field(
        default_factory=lambda: {"applicant": 1, "project": 1, "site_visit": 1, "tour": 1, "letter": 1},
        description="Deterministic id counters.",
    )


DATABASE_SCHEMA = [
    Applicant,
    Project,
    Venue,
    Room,
    Staff,
    SiteVisit,
    Tour,
    VenueLetterOfIntent,
    GrantCycle,
    BurbankParksRecreationState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class BurbankParksRecreation:
    """City of Burbank Parks & Recreation site-coordination environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = BurbankParksRecreationState(**config)

    # ------------------------------------------------------------------
    # Helpers (not tools)
    # ------------------------------------------------------------------

    def _error(self, code: str, message: str) -> dict:
        return {"error": code, "message": message}

    def _now(self) -> str:
        return self.config.current_time

    def _advance_time(self) -> None:
        dt = datetime.fromisoformat(self.config.current_time)
        self.config.current_time = (dt + timedelta(minutes=15)).isoformat()

    def _today(self) -> date:
        return date.fromisoformat(self.config.current_time[:10])

    def _add_months(self, d: date, months: int) -> date:
        month = d.month - 1 + months
        year = d.year + month // 12
        month = month % 12 + 1
        day = min(d.day, calendar.monthrange(year, month)[1])
        return date(year, month, day)

    def _is_holiday(self, d: date) -> bool:
        return d.isoformat() in _observed_holidays(d.year)

    def _business_days_between(self, start: date, end: date) -> int:
        holidays = _observed_holidays(start.year) | _observed_holidays(end.year)
        count = 0
        d = start + timedelta(days=1)
        while d <= end:
            if d.weekday() < 5 and d.isoformat() not in holidays:
                count += 1
            d += timedelta(days=1)
        return count

    def _next_id(self, prefix: str, key: str) -> str:
        n = self.config.counters.get(key, 1)
        self.config.counters[key] = n + 1
        return f"{prefix}-{n:04d}"

    def _parse_time12(self, s) -> Optional[int]:
        if not s:
            return None
        s = s.strip().lower().replace(" ", "").replace(".", "")
        m = re.match(r"^(\d{1,2}):(\d{2})(am|pm)?$", s)
        if not m:
            return None
        hour = int(m.group(1))
        minute = int(m.group(2))
        mer = m.group(3)
        if mer == "pm" and hour < 12:
            hour += 12
        elif mer == "am" and hour == 12:
            hour = 0
        if hour < 0 or hour > 23 or minute < 0 or minute > 59:
            return None
        return hour * 60 + minute

    def _expand_days(self, token: str) -> List[int]:
        t = token.strip().lower()
        if t == "daily":
            return list(range(7))
        if "," in t:
            return [idx for x in t.split(",") if x.strip() for idx in [self._day_index(x.strip()[:3])]]
        if "-" in t:
            left, _, right = t.partition("-")
            i = _DAY_INDEX.get(left[:3])
            j = _DAY_INDEX.get(right[:3])
            if i is None or j is None:
                return list(range(7))
            if i <= j:
                return list(range(i, j + 1))
            return list(range(i, 7)) + list(range(0, j + 1))
        i = _DAY_INDEX.get(t[:3])
        return [i] if i is not None else list(range(7))

    @staticmethod
    def _day_index(token: str) -> int:
        return _DAY_INDEX.get(token, 0)

    def _parse_span(self, s: str):
        s = s.strip().lower().replace(" ", "").replace(".", "")
        parts = s.split("-")
        if len(parts) != 2:
            return (0, 24 * 60)
        start = self._parse_time12(parts[0])
        end = self._parse_time12(parts[1])
        if start is None or end is None:
            return (0, 24 * 60)
        return (start, end)

    def _parse_hours(self, venue):
        hours_str = (venue.hours or "").strip()
        low = hours_str.lower()
        if not hours_str or "call" in low or "varies" in low or "appointment" in low:
            return None
        result = {}
        for segment in hours_str.split(";"):
            segment = segment.strip()
            if not segment:
                continue
            parts = segment.split(None, 1)
            if not parts:
                continue
            day_token = parts[0]
            rest = parts[1] if len(parts) > 1 else ""
            weekdays = self._expand_days(day_token)
            if rest.strip().lower() == "closed":
                span = None
            else:
                span = self._parse_span(rest)
            for wd in weekdays:
                result[wd] = span
        return result

    def _venue_open_on_date(self, venue, d: date) -> bool:
        parsed = self._parse_hours(venue)
        if parsed is None:
            return True
        span = parsed.get(d.weekday())
        return span is not None

    def _within_facility_hours(self, venue, dt: datetime) -> bool:
        parsed = self._parse_hours(venue)
        if parsed is None:
            return True
        span = parsed.get(dt.weekday())
        if span is None:
            return False
        minutes = dt.hour * 60 + dt.minute
        return span[0] <= minutes < span[1]

    def _staff_available(self, staff_id: str, dt: datetime) -> bool:
        if staff_id not in self.config.staff:
            return False
        for tour in self.config.tours.values():
            if tour.staff_escort == staff_id and tour.status in ("scheduled", "in_progress"):
                try:
                    other = datetime.fromisoformat(tour.scheduled_at)
                except (ValueError, TypeError):
                    continue
                if abs((other - dt).total_seconds()) < 2 * 3600:
                    return False
        return True

    def _venue_dict(self, venue) -> dict:
        d = venue.model_dump()
        if venue.is_city_owned:
            rooms = [
                self.config.rooms[rid].model_dump()
                for rid in sorted(self.config.rooms)
                if self.config.rooms[rid].facility_id == venue.venue_id
            ]
            d["rooms"] = rooms
        return d

    def _letter_dict(self, letter, include_rendered: bool = True) -> dict:
        d = letter.model_dump()
        if not include_rendered:
            d.pop("rendered_letter", None)
        return d

    def _is_department_signer(self, name: str, title: str) -> bool:
        name = (name or "").strip()
        title = (title or "").strip()
        name_l = name.lower()
        title_l = title.lower()
        if not name_l and not title_l:
            return False
        for staff in self.config.staff.values():
            if name_l and name_l == staff.name.strip().lower():
                return True
            if title_l and title_l == staff.title.strip().lower():
                return True
        keywords = [
            "facility", "manager", "coordinator", "supervisor", "director",
            "department", "recreation", "parks", "community services",
            "administrative",
        ]
        return any(k in title_l for k in keywords)

    def _render_letter(self, letter, signed: bool = False) -> str:
        venue = self.config.venues[letter.venue_id]
        project = self.config.projects[letter.project_id]
        applicant = self.config.applicants[project.applicant_id]

        if venue.is_city_owned:
            letterhead = "\n".join([
                "[VENUE LETTERHEAD]",
                "City of Burbank Parks and Recreation Department",
                venue.name,
                f"{venue.address}, Burbank, CA {venue.zip_code}",
                venue.phone,
            ])
        else:
            letterhead = "\n".join([
                "[VENUE LETTERHEAD]",
                venue.name,
                f"{venue.address}, Burbank, CA {venue.zip_code}",
                venue.phone,
            ])

        if signed:
            re_line = f"Re: Letter of Intent to Host {project.title} - Community Arts Grant Application"
            period = f"{letter.intended_start_date} through {letter.intended_end_date}"
            signer_name = letter.venue_representative_name
            signer_title = letter.venue_representative_title
            signed_date = (letter.signed_at or self._now())[:10]
            extra_sentence = ""
            applicant_block = ""
            body = (
                f"{venue.name} confirms its intent to host {project.title} by "
                f"{applicant.legal_name}, scheduled for the period {period} at {venue.address}."
            )
        else:
            re_line = "Re: Letter of Intent to Host [PROJECT TITLE] \u2014 Community Arts Grant Application"
            period = "[INTENDED START DATE] through [INTENDED END DATE]"
            signer_name = "[VENUE REPRESENTATIVE NAME]"
            signer_title = "[VENUE REPRESENTATIVE TITLE]"
            signed_date = None
            extra_sentence = " This letter is submitted in support of the applicant's City of Burbank Community Arts Grant application."
            applicant_block = "\n\nApplicant acknowledgment:\n________________________\n[APPLICANT NAME]"
            body = (
                f"[VENUE NAME] confirms its intent to host [PROJECT TITLE] by "
                f"[APPLICANT NAME], scheduled for the period {period} at [VENUE ADDRESS]."
            )
        public_sentence = (
            "The project will be open to the general public during normal business hours "
            "and the venue is ADA-compliant."
        ) + extra_sentence

        lines = [
            "--- VENUE LETTER OF INTENT ---",
            letterhead,
            "",
        ]
        if not signed:
            lines.append(f"Date: {self._today().strftime('%B %d, %Y')}")
            lines.append("")
        lines.append(re_line)
        lines.append("")
        lines.append("To Whom It May Concern:")
        lines.append("")
        lines.append(body)
        lines.append("")
        lines.append(public_sentence)
        lines.append("")
        lines.append("Sincerely,")
        lines.append("")
        lines.append("________________________")
        lines.append(signer_name)
        lines.append(signer_title)
        if signed:
            lines.append(f"Date: {signed_date}")
        else:
            lines.append("Date: ________________________")
        text = "\n".join(lines)
        if applicant_block:
            text += applicant_block
        text += "\n"
        return text

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def create_applicant(
        self,
        applicant_type: str,
        legal_name: str,
        contact_name: str,
        email: str,
        phone: str,
        mailing_address: str,
        city: str,
        zip_code: str,
        is_21_or_older: Optional[bool] = None,
        years_practicing: Optional[int] = None,
        nonprofit_mission: Optional[str] = None,
        public_programming_years: Optional[int] = None,
    ) -> dict:
        """Create a grant applicant and apply eligibility gates.

        Args:
            applicant_type: individual_artist or nonprofit_organization.
            legal_name: Artist name or organization legal name.
            contact_name: Primary contact person.
            email: Contact email.
            phone: Contact phone.
            mailing_address: Street address.
            city: Must be a Los Angeles County city.
            zip_code: Mailing zip; Burbank zips set is_burbank_based.
            is_21_or_older: Required true for individual_artist.
            years_practicing: Required >= 2 for individual_artist.
            nonprofit_mission: Required for nonprofit_organization.
            public_programming_years: Required >= 2 for nonprofit_organization.

        Returns:
            The created applicant, or a refusal error.
        """
        if applicant_type not in ("individual_artist", "nonprofit_organization"):
            return self._error("invalid_applicant_type", f"Unknown applicant_type: {applicant_type}.")
        if city.strip().lower() not in LA_COUNTY_CITIES:
            return self._error("not_los_angeles_county", "Applicant must be based in Los Angeles County.")
        is_burbank = zip_code in BURBANK_ZIPS
        if applicant_type == "individual_artist":
            if not is_21_or_older:
                return self._error(
                    "individual_artist_not_eligible",
                    "Individual artist applicants must be 21 years of age or older at the time of application submission.",
                )
            if years_practicing is None or years_practicing < 2:
                return self._error(
                    "individual_artist_not_eligible",
                    "Individual artist applicants must show a minimum of two years as a practicing artist.",
                )
            nonprofit_mission = None
            public_programming_years = None
        else:
            if not nonprofit_mission or not nonprofit_mission.strip():
                return self._error(
                    "nonprofit_organization_not_eligible",
                    "Nonprofit organizations must be established as a 501(c)(3) with arts and culture as a primary mission.",
                )
            if public_programming_years is None or public_programming_years < 2:
                return self._error(
                    "nonprofit_organization_not_eligible",
                    "Nonprofit organizations must have at least two years of public programming experience.",
                )
            is_21_or_older = None
            years_practicing = None
        applicant_id = self._next_id("APL", "applicant")
        applicant = Applicant(
            applicant_id=applicant_id,
            applicant_type=applicant_type,
            legal_name=legal_name,
            contact_name=contact_name,
            email=email,
            phone=phone,
            mailing_address=mailing_address,
            city=city,
            zip_code=zip_code,
            is_burbank_based=is_burbank,
            is_los_angeles_county_based=True,
            is_21_or_older=is_21_or_older,
            years_practicing=years_practicing,
            nonprofit_mission=nonprofit_mission,
            public_programming_years=public_programming_years,
        )
        self.config.applicants[applicant_id] = applicant
        self._advance_time()
        return applicant.model_dump()

    @tool
    def create_project(
        self,
        applicant_id: str,
        title: str,
        discipline: str,
        description: str,
        planned_start_date: str,
        planned_end_date: str,
        culminating_public_event: bool = False,
        target_audience: str = "",
        community_benefit: str = "",
    ) -> dict:
        """Create a project for an existing applicant.

        Args:
            applicant_id: Existing applicant id.
            title: Project title.
            discipline: visual_arts, performing_arts, or multi_disciplinary.
            description: Project proposal text.
            planned_start_date: YYYY-MM-DD inside the grant project period.
            planned_end_date: YYYY-MM-DD inside the grant project period.
            culminating_public_event: True when the project ends in a public event.
            target_audience: Who the project serves.
            community_benefit: Community benefit text.

        Returns:
            The created project, or a refusal error.
        """
        if applicant_id not in self.config.applicants:
            return self._error("applicant_not_found", f"Applicant {applicant_id} not found.")
        if discipline not in DISCIPLINES:
            return self._error("invalid_discipline", f"Unknown discipline: {discipline}.")
        cycle = self.config.grant_cycle
        try:
            start = date.fromisoformat(planned_start_date)
            end = date.fromisoformat(planned_end_date)
            period_start = date.fromisoformat(cycle.project_period_start)
            period_end = date.fromisoformat(cycle.project_period_end)
        except (ValueError, TypeError):
            return self._error(
                "dates_outside_project_period",
                f"Planned dates must fall within the grant project period ({cycle.project_period_start}..{cycle.project_period_end}).",
            )
        if start < period_start or end > period_end or start > end:
            return self._error(
                "dates_outside_project_period",
                f"Planned dates must fall within the grant project period ({cycle.project_period_start}..{cycle.project_period_end}).",
            )
        project_id = self._next_id("PRJ", "project")
        project = Project(
            project_id=project_id,
            applicant_id=applicant_id,
            title=title,
            discipline=discipline,
            description=description,
            planned_start_date=planned_start_date,
            planned_end_date=planned_end_date,
            culminating_public_event=bool(culminating_public_event),
            target_audience=target_audience,
            community_benefit=community_benefit,
        )
        self.config.projects[project_id] = project
        self._advance_time()
        return project.model_dump()

    @tool
    def list_venues(
        self,
        venue_type: Optional[str] = None,
        is_city_owned: Optional[bool] = None,
        ada_compliant: Optional[bool] = None,
        zip_code: Optional[str] = None,
        open_to_public: Optional[bool] = None,
    ) -> dict:
        """List venues from the official Burbank venue list and Parks and Facilities Directory.

        Args:
            venue_type: Optional venue type filter.
            is_city_owned: Optional city-owned filter.
            ada_compliant: Optional ADA compliance filter.
            zip_code: Optional venue zip filter.
            open_to_public: Optional open-to-public filter.

        Returns:
            A count and list of matching venue objects.
        """
        if venue_type is not None and venue_type not in VENUE_TYPES:
            return self._error("invalid_filter", f"Unknown venue_type: {venue_type} is not a recognized venue type.")
        results = []
        for vid in sorted(self.config.venues):
            v = self.config.venues[vid]
            if venue_type is not None and v.venue_type != venue_type:
                continue
            if is_city_owned is not None and v.is_city_owned != is_city_owned:
                continue
            if ada_compliant is not None and v.ada_compliant != ada_compliant:
                continue
            if zip_code is not None and v.zip_code != zip_code:
                continue
            if open_to_public is not None and v.open_to_public != open_to_public:
                continue
            results.append(self._venue_dict(v))
        return {"count": len(results), "venues": results}

    @tool
    def get_venue(self, venue_id: str) -> dict:
        """Get the full venue object, including rooms for city-owned venues.

        Args:
            venue_id: Venue id to fetch.

        Returns:
            The venue object, or a not_found error.
        """
        if venue_id not in self.config.venues:
            return self._error("not_found", f"Venue {venue_id} not found.")
        return self._venue_dict(self.config.venues[venue_id])

    @tool
    def list_rooms(self, facility_id: str) -> dict:
        """List the rooms inside a city-owned facility.

        Args:
            facility_id: City-owned venue id.

        Returns:
            The facility and its rooms, or a refusal error.
        """
        if facility_id not in self.config.venues:
            return self._error("not_found", f"Venue {facility_id} not found.")
        venue = self.config.venues[facility_id]
        if not venue.is_city_owned:
            return self._error(
                "not_city_owned",
                f"Only city-owned facilities have rooms; {venue.name} is not city-owned.",
            )
        rooms = [
            self.config.rooms[rid].model_dump()
            for rid in sorted(self.config.rooms)
            if self.config.rooms[rid].facility_id == facility_id
        ]
        return {
            "facility": {"venue_id": venue.venue_id, "name": venue.name, "is_city_owned": True},
            "rooms": rooms,
        }

    @tool
    def request_site_visit(
        self,
        applicant_id: str,
        venue_id: str,
        project_id: Optional[str] = None,
        purpose: str = "",
        preferred_dates: Optional[List[str]] = None,
    ) -> dict:
        """Request a site visit to assess a venue.

        Args:
            applicant_id: Existing applicant id.
            venue_id: Existing venue id.
            project_id: Optional project id to link.
            purpose: Purpose of the visit.
            preferred_dates: List of requested dates as YYYY-MM-DD strings.

        Returns:
            The created site visit, or a refusal error.
        """
        if applicant_id not in self.config.applicants:
            return self._error("applicant_not_found", f"Applicant {applicant_id} not found.")
        if venue_id not in self.config.venues:
            return self._error("venue_not_found", f"Venue {venue_id} not found.")
        if not preferred_dates:
            return self._error("invalid_dates", "At least one preferred date is required.")
        venue = self.config.venues[venue_id]
        today = self._today()
        max_date = self._add_months(today, 3)
        parsed_dates = []
        for ds in preferred_dates:
            try:
                d = date.fromisoformat(ds)
            except (ValueError, TypeError):
                return self._error("invalid_dates", f"Invalid date: {ds}.")
            if d < today or d > max_date:
                return self._error(
                    "date_outside_booking_window",
                    "Reservations can be made three months in advance and no later than 10 business days in advance.",
                )
            if self._business_days_between(today, d) < 10:
                return self._error(
                    "date_outside_booking_window",
                    "Reservations can be made three months in advance and no later than 10 business days in advance.",
                )
            if self._is_holiday(d):
                return self._error(
                    "holiday_not_allowed",
                    f"{ds} is a City-observed holiday; site visits are not scheduled on holidays.",
                )
            if not self._venue_open_on_date(venue, d):
                return self._error(
                    "outside_facility_hours",
                    f"{venue.name} is not open on {ds}.",
                )
            parsed_dates.append(ds)
        site_visit_id = self._next_id("SV", "site_visit")
        visit = SiteVisit(
            site_visit_id=site_visit_id,
            applicant_id=applicant_id,
            venue_id=venue_id,
            project_id=project_id,
            purpose=purpose,
            preferred_dates=parsed_dates,
            status="requested",
            scheduled_date=None,
            scheduled_time=None,
            confirmed_by=None,
            notes=None,
            created_at=self._now(),
        )
        self.config.site_visits[site_visit_id] = visit
        self._advance_time()
        return visit.model_dump()

    @tool
    def confirm_site_visit(
        self,
        site_visit_id: str,
        scheduled_date: str,
        scheduled_time: str,
        staff_id: str,
    ) -> dict:
        """Confirm a requested site visit with a staff appointment.

        Args:
            site_visit_id: Existing site_visit id.
            scheduled_date: Confirmed date as YYYY-MM-DD.
            scheduled_time: Confirmed time, e.g., 10:00 AM.
            staff_id: Confirming staff id.

        Returns:
            The updated site visit with a confirmation message, or a refusal error.
        """
        if site_visit_id not in self.config.site_visits:
            return self._error("not_found", f"Site visit {site_visit_id} not found.")
        visit = self.config.site_visits[site_visit_id]
        if visit.status != "requested":
            return self._error("already_scheduled", "This site visit is already scheduled.")
        try:
            d = date.fromisoformat(scheduled_date)
        except (ValueError, TypeError):
            return self._error("outside_office_hours", "Confirmations are only made Monday through Friday 8:00 a.m.-4:30 p.m.")
        if self._is_holiday(d):
            return self._error(
                "holiday_not_allowed",
                f"{scheduled_date} is a City-observed holiday; confirmations are not made on holidays.",
            )
        if d.weekday() >= 5:
            return self._error("outside_office_hours", "Confirmations are only made Monday through Friday 8:00 a.m.-4:30 p.m.")
        t = self._parse_time12(scheduled_time)
        if t is None or t < 8 * 60 or t > 16 * 60 + 30:
            return self._error("outside_office_hours", "Confirmations are only made Monday through Friday 8:00 a.m.-4:30 p.m.")
        visit.status = "scheduled"
        visit.scheduled_date = scheduled_date
        visit.scheduled_time = scheduled_time
        visit.confirmed_by = staff_id
        self._advance_time()
        return {
            "site_visit_id": visit.site_visit_id,
            "status": visit.status,
            "scheduled_date": visit.scheduled_date,
            "scheduled_time": visit.scheduled_time,
            "confirmed_by": visit.confirmed_by,
            "message": "Confirmed. Appointments are coordinated through the Parks and Recreation Administrative Office, 150 N. Third Street, (818) 238-5300.",
        }

    @tool
    def complete_site_visit(self, site_visit_id: str, notes: Optional[str] = None) -> dict:
        """Mark a scheduled site visit as completed.

        Args:
            site_visit_id: Existing site_visit id.
            notes: Optional visit notes.

        Returns:
            The updated site visit, or a refusal error.
        """
        if site_visit_id not in self.config.site_visits:
            return self._error("not_found", f"Site visit {site_visit_id} not found.")
        visit = self.config.site_visits[site_visit_id]
        if visit.status != "scheduled":
            return self._error("not_scheduled", "Only scheduled site visits can be completed.")
        visit.status = "completed"
        if notes is not None:
            visit.notes = notes
        self._advance_time()
        return {
            "site_visit_id": visit.site_visit_id,
            "status": visit.status,
            "scheduled_date": visit.scheduled_date,
            "scheduled_time": visit.scheduled_time,
            "notes": visit.notes,
        }

    @tool
    def cancel_site_visit(self, site_visit_id: str, reason: str) -> dict:
        """Cancel a site visit.

        Args:
            site_visit_id: Existing site_visit id.
            reason: Cancellation reason.

        Returns:
            The updated site visit, or a refusal error.
        """
        if site_visit_id not in self.config.site_visits:
            return self._error("not_found", f"Site visit {site_visit_id} not found.")
        visit = self.config.site_visits[site_visit_id]
        if visit.status == "canceled":
            return self._error("already_canceled", "This site visit is already canceled.")
        if visit.status not in ("requested", "scheduled"):
            return self._error("not_scheduled", "Only requested or scheduled site visits can be canceled.")
        visit.status = "canceled"
        visit.notes = reason
        self._advance_time()
        return {
            "site_visit_id": visit.site_visit_id,
            "status": visit.status,
            "notes": visit.notes,
        }

    @tool
    def schedule_tour(
        self,
        applicant_id: str,
        facility_id: str,
        scheduled_at: str,
        staff_id: str,
    ) -> dict:
        """Schedule a guided tour of a city-owned facility with a staff escort.

        Args:
            applicant_id: Existing applicant id.
            facility_id: City-owned venue id to tour.
            scheduled_at: ISO datetime of the tour.
            staff_id: Staff escort id.

        Returns:
            The created tour, or a refusal error.
        """
        if applicant_id not in self.config.applicants:
            return self._error("applicant_not_found", f"Applicant {applicant_id} not found.")
        if facility_id not in self.config.venues:
            return self._error("facility_not_found", f"Facility {facility_id} not found.")
        facility = self.config.venues[facility_id]
        if not facility.is_city_owned:
            return self._error(
                "not_city_owned",
                f"Tours are only offered at city-owned facilities; {facility.name} is not city-owned.",
            )
        try:
            dt = datetime.fromisoformat(scheduled_at)
        except (ValueError, TypeError):
            return self._error("outside_facility_hours", "Tour time must fall within the facility's posted hours.")
        if self._is_holiday(dt.date()):
            return self._error(
                "holiday_not_allowed",
                f"{scheduled_at} falls on a City-observed holiday; tours are not scheduled on holidays.",
            )
        if not self._within_facility_hours(facility, dt):
            return self._error(
                "outside_facility_hours",
                f"Tour time must fall within {facility.name}'s posted hours.",
            )
        if not self._staff_available(staff_id, dt):
            return self._error("staff_unavailable", f"Staff member {staff_id} is not available at the requested time.")
        tour_id = self._next_id("TR", "tour")
        tour = Tour(
            tour_id=tour_id,
            applicant_id=applicant_id,
            facility_id=facility_id,
            scheduled_at=scheduled_at,
            staff_escort=staff_id,
            status="scheduled",
            rooms_visited=[],
            notes=None,
            outcome=None,
        )
        self.config.tours[tour_id] = tour
        self._advance_time()
        return {
            "tour_id": tour.tour_id,
            "applicant_id": tour.applicant_id,
            "facility_id": tour.facility_id,
            "facility_name": facility.name,
            "scheduled_at": tour.scheduled_at,
            "staff_escort": tour.staff_escort,
            "status": tour.status,
            "rooms_visited": list(tour.rooms_visited),
            "notes": tour.notes,
            "outcome": tour.outcome,
        }

    @tool
    def record_tour_stop(self, tour_id: str, room_id: str, note: Optional[str] = None) -> dict:
        """Record a room stop during a tour.

        Args:
            tour_id: Existing tour id.
            room_id: Room id inside the toured facility.
            note: Optional observation about the stop.

        Returns:
            The updated tour, or a refusal error.
        """
        if tour_id not in self.config.tours:
            return self._error("not_found", f"Tour {tour_id} not found.")
        tour = self.config.tours[tour_id]
        if tour.status not in ("scheduled", "in_progress"):
            return self._error("not_scheduled", "Only active tours can record stops.")
        if room_id not in self.config.rooms or self.config.rooms[room_id].facility_id != tour.facility_id:
            facility = self.config.venues.get(tour.facility_id)
            facility_name = facility.name if facility else tour.facility_id
            return self._error("room_not_in_facility", f"Room {room_id} is not part of {facility_name}.")
        if room_id not in tour.rooms_visited:
            tour.rooms_visited.append(room_id)
        tour.status = "in_progress"
        self._advance_time()
        return {
            "tour_id": tour.tour_id,
            "status": tour.status,
            "rooms_visited": list(tour.rooms_visited),
            "note": note,
        }

    @tool
    def complete_tour(self, tour_id: str, outcome: str, notes: Optional[str] = None) -> dict:
        """Complete a tour and store its outcome.

        Args:
            tour_id: Existing tour id.
            outcome: Final assessment, e.g., Venue suitable.
            notes: Optional completion notes.

        Returns:
            The completed tour, or a refusal error.
        """
        if tour_id not in self.config.tours:
            return self._error("not_found", f"Tour {tour_id} not found.")
        tour = self.config.tours[tour_id]
        if tour.status in ("completed", "canceled"):
            return self._error("already_completed", "This tour is already completed.")
        tour.status = "completed"
        tour.outcome = outcome
        if notes is not None:
            tour.notes = notes
        self._advance_time()
        return {
            "tour_id": tour.tour_id,
            "status": tour.status,
            "rooms_visited": list(tour.rooms_visited),
            "outcome": tour.outcome,
            "notes": tour.notes,
        }

    @tool
    def cancel_tour(self, tour_id: str, reason: str) -> dict:
        """Cancel a tour.

        Args:
            tour_id: Existing tour id.
            reason: Cancellation reason.

        Returns:
            The updated tour, or a refusal error.
        """
        if tour_id not in self.config.tours:
            return self._error("not_found", f"Tour {tour_id} not found.")
        tour = self.config.tours[tour_id]
        if tour.status == "canceled":
            return self._error("already_canceled", "This tour is already canceled.")
        if tour.status not in ("scheduled", "in_progress"):
            return self._error("already_completed", "Only scheduled or in-progress tours can be canceled.")
        tour.status = "canceled"
        tour.notes = reason
        self._advance_time()
        return {
            "tour_id": tour.tour_id,
            "status": tour.status,
            "notes": tour.notes,
        }

    @tool
    def generate_venue_letter(
        self,
        project_id: str,
        venue_id: str,
        format: str = "template",
        on_letterhead: bool = False,
        venue_representative_name: str = "",
        venue_representative_title: str = "",
        intended_start_date: str = "",
        intended_end_date: str = "",
        project_description_excerpt: str = "",
    ) -> dict:
        """Generate a draft Venue Letter of Intent from the official sample template.

        Args:
            project_id: Existing project id.
            venue_id: Existing venue id.
            format: template, email, or letter.
            on_letterhead: True when the venue writes on letterhead.
            venue_representative_name: Venue signer name.
            venue_representative_title: Venue signer title.
            intended_start_date: YYYY-MM-DD within the grant project period.
            intended_end_date: YYYY-MM-DD within the grant project period.
            project_description_excerpt: Brief project description.

        Returns:
            The draft letter with rendered body text, or a refusal error.
        """
        if project_id not in self.config.projects:
            return self._error("project_not_found", f"Project {project_id} not found.")
        if venue_id not in self.config.venues:
            return self._error("venue_not_found", f"Venue {venue_id} not found.")
        venue = self.config.venues[venue_id]
        if not venue.open_to_public:
            return self._error(
                "venue_not_open_to_public",
                f"{venue.name} is not open to the public during normal business hours.",
            )
        if not venue.ada_compliant:
            return self._error("venue_not_ada_compliant", f"{venue.name} is not ADA-compliant.")
        if venue.zip_code not in BURBANK_ZIPS:
            return self._error("zip_not_burbank", f"{venue.name} is not in a Burbank zip code.")
        if format not in ("template", "email", "letter"):
            return self._error("invalid_format", f"Unknown format: {format}.")
        cycle = self.config.grant_cycle
        try:
            start = date.fromisoformat(intended_start_date)
            end = date.fromisoformat(intended_end_date)
            period_start = date.fromisoformat(cycle.project_period_start)
            period_end = date.fromisoformat(cycle.project_period_end)
        except (ValueError, TypeError):
            return self._error(
                "dates_outside_project_period",
                f"Intended dates must fall within the grant project period ({cycle.project_period_start}..{cycle.project_period_end}).",
            )
        if start < period_start or end > period_end or start > end:
            return self._error(
                "dates_outside_project_period",
                f"Intended dates must fall within the grant project period ({cycle.project_period_start}..{cycle.project_period_end}).",
            )
        project = self.config.projects[project_id]
        letter_id = self._next_id("LOI", "letter")
        letter = VenueLetterOfIntent(
            letter_id=letter_id,
            project_id=project_id,
            applicant_id=project.applicant_id,
            venue_id=venue_id,
            format=format,
            on_letterhead=bool(on_letterhead),
            venue_representative_name=venue_representative_name,
            venue_representative_title=venue_representative_title,
            intended_start_date=intended_start_date,
            intended_end_date=intended_end_date,
            project_description_excerpt=project_description_excerpt,
            status="draft",
            signed_at=None,
            document_url=None,
            submitted_to_application=False,
            rendered_letter=None,
        )
        letter.rendered_letter = self._render_letter(letter, signed=False)
        self.config.letters[letter_id] = letter
        self._advance_time()
        return self._letter_dict(letter, include_rendered=True)

    @tool
    def sign_venue_letter(
        self,
        letter_id: str,
        signed_by_name: str = "",
        signed_by_title: str = "",
        on_behalf_of: str = "",
        signed_at: Optional[str] = None,
    ) -> dict:
        """Sign a Venue Letter of Intent.

        Args:
            letter_id: Existing letter id.
            signed_by_name: Name of the signer.
            signed_by_title: Title of the signer.
            on_behalf_of: Venue name the signer represents.
            signed_at: ISO datetime of signature; defaults to now.

        Returns:
            The signed letter metadata, or a refusal error.
        """
        if letter_id not in self.config.letters:
            return self._error("not_found", f"Letter {letter_id} not found.")
        letter = self.config.letters[letter_id]
        if letter.status in ("signed", "submitted"):
            return self._error("already_signed", "This letter is already signed.")
        venue = self.config.venues[letter.venue_id]
        if venue.is_city_owned:
            if not self._is_department_signer(signed_by_name, signed_by_title) and not self._is_department_signer(
                letter.venue_representative_name, letter.venue_representative_title
            ):
                return self._error(
                    "signer_required",
                    "For city-owned venues, the letter must be signed by department staff or a facility manager.",
                )
        if signed_at is None or signed_at == "now":
            signed_at_value = self._now()
        else:
            signed_at_value = signed_at
        letter.status = "signed"
        letter.signed_at = signed_at_value
        letter.document_url = f"https://api.burbank.example/letters/{letter.letter_id}.pdf"
        letter.rendered_letter = self._render_letter(letter, signed=True)
        self._advance_time()
        return {
            "letter_id": letter.letter_id,
            "status": letter.status,
            "signed_at": letter.signed_at,
            "document_url": letter.document_url,
        }

    @tool
    def get_venue_letter(self, letter_id: str) -> dict:
        """Get a full letter object including the rendered body text.

        Args:
            letter_id: Existing letter id.

        Returns:
            The letter object, or a not_found error.
        """
        if letter_id not in self.config.letters:
            return self._error("not_found", f"Letter {letter_id} not found.")
        return self._letter_dict(self.config.letters[letter_id], include_rendered=True)

    @tool
    def check_letter_compliance(self, letter_id: str) -> dict:
        """Validate an existing letter against grant rules.

        Args:
            letter_id: Existing letter id.

        Returns:
            A compliance report with per-rule checks, or a not_found error.
        """
        if letter_id not in self.config.letters:
            return self._error("not_found", f"Letter {letter_id} not found.")
        letter = self.config.letters[letter_id]
        venue = self.config.venues[letter.venue_id]
        cycle = self.config.grant_cycle

        checks = []
        checks.append({"rule": "venue_open_to_public", "passed": bool(venue.open_to_public)})
        checks.append({"rule": "venue_ada_compliant", "passed": bool(venue.ada_compliant)})

        zip_pass = venue.zip_code in BURBANK_ZIPS
        zip_check = {"rule": "venue_in_burbank_zip", "passed": zip_pass}
        if zip_pass:
            zip_check["zip_code"] = venue.zip_code
        checks.append(zip_check)

        try:
            start = date.fromisoformat(letter.intended_start_date)
            end = date.fromisoformat(letter.intended_end_date)
            period_start = date.fromisoformat(cycle.project_period_start)
            period_end = date.fromisoformat(cycle.project_period_end)
            dates_pass = period_start <= start <= end <= period_end
        except (ValueError, TypeError):
            dates_pass = False
        dates_check = {"rule": "dates_within_project_period", "passed": dates_pass}
        if dates_pass:
            dates_check["project_period"] = f"{cycle.project_period_start}..{cycle.project_period_end}"
        checks.append(dates_check)

        format_pass = letter.format in ("template", "email", "letter")
        format_check = {"rule": "format_acceptable", "passed": format_pass}
        if format_pass:
            format_check["format"] = letter.format
        checks.append(format_check)

        signed_pass = letter.status == "signed"
        checks.append({"rule": "signed_by_venue_representative", "passed": signed_pass})

        compliant = all(c["passed"] for c in checks)
        return {"letter_id": letter.letter_id, "compliant": compliant, "checks": checks}

    @tool
    def list_site_visits(self, applicant_id: str, status: Optional[str] = None) -> dict:
        """List site visits for an applicant.

        Args:
            applicant_id: Existing applicant id.
            status: Optional status filter.

        Returns:
            A count and list of site visits, or an applicant_not_found error.
        """
        if applicant_id not in self.config.applicants:
            return self._error("applicant_not_found", f"Applicant {applicant_id} not found.")
        visits = []
        for vid in sorted(self.config.site_visits):
            v = self.config.site_visits[vid]
            if v.applicant_id != applicant_id:
                continue
            if status is not None and v.status != status:
                continue
            visits.append(v.model_dump())
        return {"count": len(visits), "site_visits": visits}

    @tool
    def list_tours(self, applicant_id: str, status: Optional[str] = None) -> dict:
        """List tours for an applicant.

        Args:
            applicant_id: Existing applicant id.
            status: Optional status filter.

        Returns:
            A count and list of tours, or an applicant_not_found error.
        """
        if applicant_id not in self.config.applicants:
            return self._error("applicant_not_found", f"Applicant {applicant_id} not found.")
        tours = []
        for tid in sorted(self.config.tours):
            t = self.config.tours[tid]
            if t.applicant_id != applicant_id:
                continue
            if status is not None and t.status != status:
                continue
            tours.append(t.model_dump())
        return {"count": len(tours), "tours": tours}

    @tool
    def list_letters(self, applicant_id: str, status: Optional[str] = None) -> dict:
        """List Venue Letters of Intent for an applicant.

        Args:
            applicant_id: Existing applicant id.
            status: Optional status filter.

        Returns:
            A count and list of letters, or an applicant_not_found error.
        """
        if applicant_id not in self.config.applicants:
            return self._error("applicant_not_found", f"Applicant {applicant_id} not found.")
        letters = []
        for lid in sorted(self.config.letters):
            l = self.config.letters[lid]
            if l.applicant_id != applicant_id:
                continue
            if status is not None and l.status != status:
                continue
            letters.append(self._letter_dict(l, include_rendered=False))
        return {"count": len(letters), "letters": letters}

    @tool
    def get_grant_cycle(self, cycle_id: Optional[str] = None) -> dict:
        """Get the current grant cycle reference data.

        Args:
            cycle_id: Optional cycle id; defaults to the current cycle.

        Returns:
            The grant cycle object.
        """
        cycle = self.config.grant_cycle
        if cycle_id is not None and cycle_id != cycle.cycle_id:
            return self._error("not_found", f"Grant cycle {cycle_id} not found.")
        return cycle.model_dump()


TOOL_CLASS = BurbankParksRecreation
