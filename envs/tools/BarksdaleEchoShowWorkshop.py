"""Barksdale Echo Show Workshop environment.

Single-scenario operations environment at the David M. Barksdale Active
Older Adult Center where presenter Ching runs a small-group Echo Show 8
workshop for adults 50+, controls a realistic Echo Show 8 demo unit, and
captures participant questions for follow-up.
"""

import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Static reference data
# ---------------------------------------------------------------------------

ECHO_WORKSHOP_DESCRIPTION = (
    "Hands-on demo of the Amazon Echo Show 8 smart display: video calls, "
    "timers, music, smart home, accessibility, and safety."
)

QUESTION_TOPICS = [
    "privacy_security", "video_calling", "timers_reminders",
    "music_entertainment", "smart_home", "cost_purchase", "setup_at_home",
    "accessibility", "caregiving_safety", "other",
]

WEEKDAY_NAMES = [
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
]

OPEN_START_MIN = 8 * 60  # 08:00
OPEN_END_MIN = 18 * 60   # 18:00

DEFAULT_ROOMS = {
    "open_computer_lab": {
        "id": "open_computer_lab", "name": "Open Computer Lab",
        "capacity": 15, "notes": None,
    },
    "dining_room": {
        "id": "dining_room", "name": "Dining Room",
        "capacity": 15, "notes": "Movie (Dining Room)",
    },
    "fitness_room": {
        "id": "fitness_room", "name": "Fitness Room",
        "capacity": 15, "notes": None,
    },
}

DEFAULT_CALENDAR = {
    "monday": [
        {"id": "line_dancing_mon", "title": "Line Dancing", "start_time": "10:00", "end_time": "10:45", "instructor": "Gail"},
        {"id": "arts_crafts_mon", "title": "Arts and Crafts", "start_time": "10:00", "end_time": "10:45", "instructor": "Rosie"},
        {"id": "bingo_mon", "title": "Bingo", "start_time": "11:00", "end_time": "11:45", "instructor": "Clarence"},
        {"id": "conditioning_mon", "title": "Conditioning", "start_time": "11:00", "end_time": "11:45", "instructor": "Meredith"},
        {"id": "circuit_training_mon", "title": "Circuit Training", "start_time": "12:00", "end_time": "12:45", "instructor": "Charlie"},
        {"id": "dominoes_mon", "title": "Dominoes", "start_time": "13:00", "end_time": "13:45"},
        {"id": "pickleball_lessons_mon", "title": "Pickleball Lessons", "start_time": "13:00", "end_time": "15:00"},
        {"id": "pickleball_open_mon", "title": "Pickleball Open Play", "start_time": "15:00", "end_time": "17:30"},
    ],
    "tuesday": [
        {"id": "9ball_tue", "title": "9-Ball", "start_time": "10:00", "end_time": "TBD", "instructor": "Charlie"},
        {"id": "strength_training_tue", "title": "Strength Training", "start_time": "11:00", "end_time": "11:45", "instructor": "Clarence"},
        {"id": "chair_yoga_tue", "title": "Chair Yoga", "start_time": "12:00", "end_time": "12:45", "instructor": "Rosie"},
        {"id": "urban_line_dancing_tue", "title": "Urban Line Dancing", "start_time": "13:00", "end_time": "13:45", "instructor": "Latricia"},
        {"id": "pickleball_open_tue", "title": "Pickleball Open Play", "start_time": "14:00", "end_time": "17:30"},
    ],
    "wednesday": [
        {"id": "morning_walk_wed", "title": "Morning Walk", "start_time": "09:00", "end_time": "09:45", "instructor": "Rosie"},
        {"id": "hiit_wed", "title": "HIIT", "start_time": "10:00", "end_time": "10:45", "instructor": "Meredith"},
        {"id": "beginner_line_dancing_wed", "title": "Beginner Line Dancing", "start_time": "11:00", "end_time": "11:45", "instructor": "Gail"},
        {"id": "strength_training_wed", "title": "Strength Training", "start_time": "12:00", "end_time": "12:45", "instructor": "Clarence"},
        {"id": "circuit_training_wed", "title": "Circuit Training", "start_time": "13:00", "end_time": "13:45", "instructor": "Charlie"},
        {"id": "pickleball_open_wed", "title": "Pickleball Open Play", "start_time": "14:00", "end_time": "17:30"},
    ],
    "thursday": [
        {"id": "9ball_thu", "title": "9-Ball", "start_time": "10:00", "end_time": "TBD", "instructor": "Charlie"},
        {"id": "art_painting_thu", "title": "Art/Painting", "start_time": "10:00", "end_time": "12:00"},
        {"id": "strength_training_thu", "title": "Strength Training", "start_time": "11:00", "end_time": "11:45", "instructor": "Clarence"},
        {"id": "bridge_thu", "title": "Bridge", "start_time": "11:00", "end_time": "13:00"},
        {"id": "chair_yoga_thu", "title": "Chair Yoga", "start_time": "12:00", "end_time": "12:45", "instructor": "Rosie"},
        {"id": "pickleball_open_thu", "title": "Pickleball Open Play", "start_time": "14:00", "end_time": "17:30"},
    ],
    "friday": [
        {"id": "8ball_fri", "title": "8-ball", "start_time": "10:00", "end_time": "TBD", "instructor": "Charlie"},
        {"id": "line_dancing_fri", "title": "Line Dancing", "start_time": "10:00", "end_time": "10:45", "instructor": "Gail"},
        {"id": "iphone_class_fri", "title": "iPhone Class", "start_time": "11:00", "end_time": "11:45", "instructor": "Rosie", "notes": "4 weeks, space limited"},
        {"id": "movie_fri", "title": "Movie", "start_time": "13:00", "end_time": "15:00", "room_id": "dining_room", "location": "Dining Room"},
        {"id": "pickleball_open_fri", "title": "Pickleball Open Play", "start_time": "14:00", "end_time": "17:30"},
    ],
}

DEFAULT_DEVICES = {
    "ECHO-8-001": {
        "device_id": "ECHO-8-001",
        "model": "Echo Show 8",
        "generation": 3,
        "serial_number": "SN-ECHO8-001",
        "room_id": "open_computer_lab",
        "online": True,
        "wake_word": "Alexa",
        "mic_muted": False,
        "camera_covered": False,
        "display": "8-inch HD 1280x800",
        "camera": "13MP, auto-framing, privacy shutter",
        "chip": "Octa-core with AZ2 neural engine",
        "audio": "Two 2-inch drivers, passive bass radiator, spatial audio",
        "smart_home_hub": "Zigbee, Sidewalk, Thread, Bluetooth, Matter",
        "firmware": "6296505201",
        "red_light": False,
        "blue_light": False,
        "demo_state": {
            "timer_active": False,
            "music_playing": False,
            "call_active": False,
            "light_power_state": "OFF",
        },
    }
}

DEFAULT_STAGES = {
    "privacy_basics": {
        "id": "privacy_basics", "order": 1, "name": "Welcome & privacy basics",
        "duration_min": 10,
        "description": "Ching introduces the wake word, the blue indicator, the mic/camera off button, the camera cover, and how to review voice history.",
        "commands": ["Alexa, go to Settings."],
    },
    "video_calling": {
        "id": "video_calling", "order": 2, "name": "Video calling",
        "duration_min": 10,
        "description": "Ching demonstrates video and audio calling to family contacts and answers questions about inbound calling.",
        "commands": ["Alexa, video call [contact].", "Alexa, call [contact]."],
    },
    "timers_reminders": {
        "id": "timers_reminders", "order": 3, "name": "Timers, reminders & calendar",
        "duration_min": 10,
        "description": "Ching demonstrates timers, reminders, and calendar voice commands.",
        "commands": [
            "Alexa, set a 10-minute timer.",
            "Alexa, remind me to water the plants.",
            "Alexa, what's on my calendar today?",
        ],
    },
    "music_entertainment": {
        "id": "music_entertainment", "order": 4, "name": "Music & entertainment",
        "duration_min": 10,
        "description": "Ching plays music and radio stations and shows how to identify the song that is playing.",
        "commands": [
            "Alexa, play music for cooking.",
            "Alexa, what song is this?",
            "Alexa, play Virgin Radio.",
        ],
    },
    "smart_home": {
        "id": "smart_home", "order": 5, "name": "Smart home control",
        "duration_min": 10,
        "description": "Ching controls a smart light and opens the smart home dashboard using the built-in Zigbee, Thread, and Matter hub.",
        "commands": [
            "Alexa, turn on the lights.",
            "Alexa, turn off the lights.",
            "Alexa, what's the living room temperature?",
            "Alexa, open my smart home dashboard.",
        ],
    },
    "info_news": {
        "id": "info_news", "order": 6, "name": "Information: weather, news & property questions",
        "duration_min": 10,
        "description": "Ching shows the news, the weather, and answers general knowledge questions.",
        "commands": [
            "Alexa, show me the news.",
            "Alexa, show me the weather.",
            "Alexa, who was the first man on the moon?",
            "Alexa, when is sunset?",
        ],
    },
    "photos_accessibility": {
        "id": "photos_accessibility", "order": 7, "name": "Photos & accessibility",
        "duration_min": 10,
        "description": "Ching shows Amazon Photos and accessibility settings such as larger text and captions.",
        "commands": ["Alexa, show my photos."],
    },
    "caregiving_safety": {
        "id": "caregiving_safety", "order": 8, "name": "Caregiving & safety",
        "duration_min": 5,
        "description": "Ching demonstrates Alexa Emergency Assist and explains how it replaced Alexa Together.",
        "commands": ["Alexa, call for help."],
    },
}

DEFAULT_PROGRAMS = {
    "ECHO-SHOW-8-WS": {
        "id": "ECHO-SHOW-8-WS",
        "title": "Echo Show 8 for Active Older Adults",
        "description": ECHO_WORKSHOP_DESCRIPTION,
        "category": "Senior Programs (SNR)",
        "presenter": "Ching",
        "weekday": "friday",
        "start_date": "2026-03-06",
        "end_date": "2026-03-06",
        "start_time": "11:00",
        "end_time": "12:15",
        "room_id": "open_computer_lab",
        "location": "Open Computer Lab",
        "capacity": 15,
        "seats_remaining": 15,
        "fee": 0.0,
        "rec_card_required": True,
        "status": "scheduled",
        "notes": None,
    }
}

# Real Alexa command catalog: canonical utterances and their expected behaviors.
_COMMAND_BEHAVIORS = {
    "Alexa, go to Settings.": {
        "stage": "privacy_basics",
        "response": "Opening Settings.",
        "display": {"type": "settings", "title": "Settings"},
        "mutate": None,
    },
    "Alexa, set a 10-minute timer.": {
        "stage": "timers_reminders",
        "response": "10 minutes. Starting now.",
        "display": {"type": "timer", "countdown_seconds": 600, "ring_volume": "normal"},
        "mutate": "timer",
    },
    "Alexa, remind me to water the plants.": {
        "stage": "timers_reminders",
        "response": "Reminder set. I'll remind you to water the plants.",
        "display": {"type": "reminder", "message": "Water the plants", "status": "created"},
        "mutate": None,
    },
    "Alexa, what's on my calendar today?": {
        "stage": "timers_reminders",
        "response": "Here's your day: 11:00 AM, Echo Show 8 for Active Older Adults.",
        "display": {
            "type": "calendar",
            "events": [{"time": "11:00 AM", "title": "Echo Show 8 for Active Older Adults"}],
        },
        "mutate": None,
    },
    "Alexa, play music for cooking.": {
        "stage": "music_entertainment",
        "response": "Playing music for cooking from Amazon Music.",
        "display": {"type": "music", "station": "Cooking", "provider": "Amazon Music"},
        "mutate": "music",
    },
    "Alexa, what song is this?": {
        "stage": "music_entertainment",
        "response": "That's 'Easy Listening for Relaxation' from Amazon Music.",
        "display": {"type": "now_playing", "song": "Easy Listening for Relaxation", "provider": "Amazon Music"},
        "mutate": None,
    },
    "Alexa, play Virgin Radio.": {
        "stage": "music_entertainment",
        "response": "Playing Virgin Radio.",
        "display": {"type": "music", "station": "Virgin Radio", "provider": "Live radio"},
        "mutate": "music",
    },
    "Alexa, turn on the lights.": {
        "stage": "smart_home",
        "response": "Turning on the lights.",
        "display": {"type": "smart_home", "endpoint": "lab-lamp-01", "property": "powerState", "value": "ON"},
        "mutate": "light_on",
    },
    "Alexa, turn off the lights.": {
        "stage": "smart_home",
        "response": "Turning off the lights.",
        "display": {"type": "smart_home", "endpoint": "lab-lamp-01", "property": "powerState", "value": "OFF"},
        "mutate": "light_off",
    },
    "Alexa, what's the living room temperature?": {
        "stage": "smart_home",
        "response": "The living room is 72 degrees.",
        "display": {"type": "smart_home", "endpoint": "living-room-sensor", "property": "temperature", "value": "72 degrees", "room": "living room"},
        "mutate": None,
    },
    "Alexa, open my smart home dashboard.": {
        "stage": "smart_home",
        "response": "Opening your smart home dashboard.",
        "display": {"type": "smart_home_dashboard"},
        "mutate": None,
    },
    "Alexa, show me the news.": {
        "stage": "info_news",
        "response": "Here's the news from ABC News.",
        "display": {"type": "news", "provider": "ABC News"},
        "mutate": None,
    },
    "Alexa, show me the weather.": {
        "stage": "info_news",
        "response": "Today in Tampa, partly cloudy with a high of 78 degrees.",
        "display": {"type": "weather", "location": "Tampa, FL", "condition": "Partly cloudy", "high": "78 degrees"},
        "mutate": None,
    },
    "Alexa, who was the first man on the moon?": {
        "stage": "info_news",
        "response": "Neil Armstrong.",
        "display": {"type": "answer", "question": "First man on the moon", "answer": "Neil Armstrong"},
        "mutate": None,
    },
    "Alexa, when is sunset?": {
        "stage": "info_news",
        "response": "Sunset today is at 6:42 PM.",
        "display": {"type": "answer", "question": "Sunset time", "answer": "6:42 PM"},
        "mutate": None,
    },
    "Alexa, show my photos.": {
        "stage": "photos_accessibility",
        "response": "Showing your Amazon Photos.",
        "display": {"type": "photos", "source": "Amazon Photos"},
        "mutate": None,
    },
    "Alexa, call for help.": {
        "stage": "caregiving_safety",
        "response": "Connecting you to Urgent Response. An agent will be with you shortly.",
        "display": {"type": "urgent_response", "service": "Alexa Emergency Assist"},
        "mutate": "call",
    },
}

_VIDEO_CALL_RE = re.compile(r"^Alexa, video call (.+)\.?$")
_AUDIO_CALL_RE = re.compile(r"^Alexa, call (.+)\.?$")


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class OpenHours(BaseModel):
    """Open hours for the center, keyed by day grouping."""
    monday_friday: str = Field(default="8:00 AM - 6:00 PM", description="Hours on weekdays")
    saturday_sunday: str = Field(default="closed", description="Hours on weekends (closed)")


class Center(BaseModel):
    """Singleton facility profile for the David M. Barksdale Active Older Adult Center."""
    name: str = Field(default="David M. Barksdale Active Older Adult Center", description="Official facility name")
    address: str = Field(default="1801 N Lincoln Ave, Tampa, FL 33607", description="Official street address")
    phone: str = Field(default="(813) 348-1180", description="Front-desk phone line")
    open_hours: OpenHours = Field(default_factory=OpenHours, description="Open hours by day grouping")
    min_age: int = Field(default=50, ge=0, description="Minimum age for center programming")
    rec_card_required: bool = Field(default=True, description="Whether a Rec Card is required for most programs")
    rec_card_cost: float = Field(default=15.0, ge=0, description="Annual senior Rec Card price in USD")
    registration_system: str = Field(default="WebTrac", description="Online registration software used by the city")
    source: str = Field(default="tampa.gov/parks-and-recreation/activities-recreation/seniors", description="Attribution URL for the profile data")


class Room(BaseModel):
    """A room at the center with a planning capacity."""
    id: str = Field(..., description="Stable room key, e.g. open_computer_lab")
    name: str = Field(..., description="Display name, e.g. Open Computer Lab")
    capacity: int = Field(default=15, ge=1, description="Planning capacity; used for seats_remaining checks")
    notes: Optional[str] = Field(default=None, description="Optional calendar annotation")


class CalendarEntry(BaseModel):
    """One activity row from the official weekly Barksdale calendar."""
    id: str = Field(..., description="Unique calendar activity key")
    title: str = Field(..., description="Activity title")
    start_time: str = Field(..., description="Start time in HH:MM 24-hour format")
    end_time: str = Field(..., description="End time in HH:MM 24-hour format, or TBD")
    instructor: Optional[str] = Field(default=None, description="Instructor or leader name")
    location: Optional[str] = Field(default=None, description="Room display name when known")
    room_id: Optional[str] = Field(default=None, description="Room key when the calendar lists a location")
    notes: Optional[str] = Field(default=None, description="Optional calendar notes")


class Program(BaseModel):
    """A single-day program or workshop at the center."""
    id: str = Field(..., description="Unique program key")
    title: str = Field(..., description="Activity title")
    description: str = Field(default=ECHO_WORKSHOP_DESCRIPTION, description="One-line program description shown in WebTrac activity detail")
    category: str = Field(default="Senior Programs (SNR)", description="WebTrac category")
    presenter: str = Field(default="Ching", description="Instructor or presenter")
    weekday: str = Field(..., description="Day of week the single-day program runs, one of monday..friday")
    start_date: str = Field(..., description="ISO date the program runs")
    end_date: str = Field(..., description="ISO date the program ends; single-day programs share the start date")
    start_time: str = Field(..., description="Start time in HH:MM 24-hour within 08:00-18:00")
    end_time: str = Field(..., description="End time in HH:MM 24-hour within 08:00-18:00")
    room_id: str = Field(default="open_computer_lab", description="Room where the program is held")
    location: str = Field(default="", description="Room display name derived from room_id")
    capacity: int = Field(default=15, ge=1, description="Maximum participants; treated as space limited")
    seats_remaining: int = Field(default=15, ge=0, description="Derived available seats = capacity minus active registrations")
    fee: float = Field(default=0.0, ge=0, description="Program fee in USD")
    rec_card_required: bool = Field(default=True, description="Whether participants need an active Rec Card")
    status: str = Field(default="draft", description="Lifecycle status: draft, scheduled, in_progress, completed, or cancelled")
    notes: Optional[str] = Field(default=None, description="Optional notes such as '4 weeks, space limited'")


class Household(BaseModel):
    """A WebTrac-style household account."""
    household_id: str = Field(..., description="WebTrac-style household account key")
    primary_contact: str = Field(..., description="Name, email, or phone of the account holder")
    email: str = Field(..., description="Account email; required by WebTrac and used for follow-up")
    phone: Optional[str] = Field(default=None, description="Optional contact phone")
    address: str = Field(..., description="Mailing address; residency is verified by address documents in WebTrac")
    residency: str = Field(..., description="resident or non_resident")


class Participant(BaseModel):
    """A member of a household participating in center programs."""
    participant_id: str = Field(..., description="Unique participant key within a household")
    household_id: str = Field(..., description="Owning household key")
    first_name: str = Field(..., description="Participant first name")
    last_name: str = Field(..., description="Participant last name")
    name: str = Field(..., description="Computed full display name, e.g. Gloria Alvarez")
    birthdate: str = Field(..., description="ISO birthdate; age is derived from it and must be at least 50")
    age: int = Field(..., ge=0, description="Derived age from birthdate at current date")
    email: str = Field(..., description="Required valid email for the WebTrac account")
    phone: Optional[str] = Field(default=None, description="Optional contact phone")
    rec_card_status: str = Field(default="none", description="active, expired, or none")
    rec_card_expires: Optional[str] = Field(default=None, description="ISO date one year after purchase, or null")


class Registration(BaseModel):
    """A participant's registration in a program."""
    registration_id: str = Field(..., description="Unique registration key")
    participant_id: str = Field(..., description="Registered participant")
    program_id: str = Field(..., description="Program the participant is registered for")
    status: str = Field(default="registered", description="registered, waitlisted, attended, no_show, or cancelled")
    source: str = Field(default="web", description="web, phone, or walk_in")
    registered_at: str = Field(..., description="ISO 8601 timestamp when the registration was created")


class DemoState(BaseModel):
    """Mutable live demo state for an Echo Show 8 device."""
    timer_active: bool = Field(default=False, description="Whether a demo timer is running")
    music_playing: bool = Field(default=False, description="Whether demo music is playing")
    call_active: bool = Field(default=False, description="Whether a demo call is active")
    light_power_state: str = Field(default="OFF", description="Smart-home light endpoint powerState (ON/OFF)")


class EchoDevice(BaseModel):
    """The demo Echo Show 8 unit (3rd Gen, 2023)."""
    device_id: str = Field(..., description="Fleet-managed demo unit key")
    model: str = Field(default="Echo Show 8", description="Fixed model name")
    generation: int = Field(default=3, ge=1, description="Device generation, fixed 3 (2023)")
    serial_number: str = Field(..., description="Unique hardware serial number")
    room_id: str = Field(default="open_computer_lab", description="Room where the device is deployed")
    online: bool = Field(default=True, description="Device connectivity; demo commands only work while online")
    wake_word: str = Field(default="Alexa", description="Wake word the device responds to")
    mic_muted: bool = Field(default=False, description="Mic/camera off state; when true power to mic and camera is disconnected")
    camera_covered: bool = Field(default=False, description="Mechanical privacy shutter state covering the lens")
    display: str = Field(default="8-inch HD 1280x800", description="Display spec")
    camera: str = Field(default="13MP, auto-framing, privacy shutter", description="Camera spec")
    chip: str = Field(default="Octa-core with AZ2 neural engine", description="Processor spec")
    audio: str = Field(default="Two 2-inch drivers, passive bass radiator, spatial audio", description="Audio spec")
    smart_home_hub: str = Field(default="Zigbee, Sidewalk, Thread, Bluetooth, Matter", description="Built-in smart home hub")
    firmware: str = Field(default="6296505201", description="Current device firmware version string")
    red_light: bool = Field(default=False, description="Privacy indicator; true when mic/camera are muted")
    blue_light: bool = Field(default=False, description="Indicator shown while device audio is being sent to Amazon's cloud")
    demo_state: DemoState = Field(default_factory=DemoState, description="Mutable live demo state")


class DemoStage(BaseModel):
    """One row of the workshop demo agenda."""
    id: str = Field(..., description="Stage key, e.g. timers_reminders")
    order: int = Field(..., ge=1, description="Agenda order 1..8")
    name: str = Field(..., description="Human-readable stage title")
    duration_min: int = Field(..., ge=1, description="Planned minutes for the stage")
    description: str = Field(..., description="What Ching demonstrates in this segment")
    commands: List[str] = Field(default_factory=list, description="Real utterance list for the stage")


class Question(BaseModel):
    """A captured participant question for follow-up."""
    question_id: str = Field(..., description="Unique question key")
    participant_id: str = Field(..., description="Participant who asked the question")
    program_id: str = Field(..., description="Workshop the question belongs to")
    demo_stage_id: Optional[str] = Field(default=None, description="Optional demo stage that prompted the question")
    text: str = Field(..., description="Verbatim question text; must be non-empty")
    topic: str = Field(..., description="One of the enumerated question topics")
    status: str = Field(default="open", description="Lifecycle status open, answered, or closed")
    follow_up_channel: str = Field(..., description="email, phone, or in_person")
    follow_up_due: str = Field(..., description="ISO due date, defaulting to three business days after creation")
    follow_up_owner: str = Field(default="Ching", description="Owner assigned to follow up")
    notes: Optional[str] = Field(default=None, description="Optional follow-up notes")
    resolution: Optional[str] = Field(default=None, description="Optional resolution text recorded when closed")
    created_at: str = Field(..., description="ISO 8601 timestamp when the question was logged")
    resolved_at: Optional[str] = Field(default=None, description="ISO 8601 timestamp set when the question is closed")


class BarksdaleEchoShowWorkshopState(BaseModel):
    """Top-level scenario model holding the full workshop environment state."""
    current_datetime: str = Field(
        default="2026-03-06T11:00:00Z",
        description="Simulated current time (ISO 8601); advances deterministically as tools run",
    )
    center: Center = Field(default_factory=Center, description="Singleton center profile")
    rooms: Dict[str, Room] = Field(
        default_factory=lambda: {rid: Room(**data) for rid, data in DEFAULT_ROOMS.items()},
        description="Rooms keyed by room id",
    )
    weekly_calendar: Dict[str, List[CalendarEntry]] = Field(
        default_factory=lambda: {
            wd: [CalendarEntry(**entry) for entry in entries]
            for wd, entries in DEFAULT_CALENDAR.items()
        },
        description="Official weekly Barksdale calendar keyed by weekday",
    )
    programs: Dict[str, Program] = Field(
        default_factory=lambda: {pid: Program(**data) for pid, data in DEFAULT_PROGRAMS.items()},
        description="Programs keyed by program id (the Echo Show workshop is pre-scheduled)",
    )
    households: Dict[str, Household] = Field(default_factory=dict, description="Households keyed by household id")
    participants: Dict[str, Participant] = Field(default_factory=dict, description="Participants keyed by participant id")
    registrations: List[Registration] = Field(default_factory=list, description="Registration records in creation order")
    devices: Dict[str, EchoDevice] = Field(
        default_factory=lambda: {did: EchoDevice(**data) for did, data in DEFAULT_DEVICES.items()},
        description="Echo Show demo devices keyed by device id",
    )
    demo_stages: Dict[str, DemoStage] = Field(
        default_factory=lambda: {sid: DemoStage(**data) for sid, data in DEFAULT_STAGES.items()},
        description="Demo agenda stages keyed by stage id",
    )
    questions: List[Question] = Field(default_factory=list, description="Captured questions in creation order")
    program_counter: int = Field(default=1, ge=0, description="Counter for generated program ids (WS-n)")
    registration_counter: int = Field(default=0, ge=0, description="Counter for generated registration ids (REG-n)")
    question_counter: int = Field(default=0, ge=0, description="Counter for generated question ids (Q-n)")
    household_counter: int = Field(default=0, ge=0, description="Counter for generated household ids (H-n)")
    participant_counter: int = Field(default=0, ge=0, description="Counter for generated participant ids (P-n)")
    smart_home_msg_counter: int = Field(default=9920, ge=0, description="Counter for Alexa Smart Home response message ids")


DATABASE_SCHEMA = [
    OpenHours,
    Center,
    Room,
    CalendarEntry,
    Program,
    Household,
    Participant,
    Registration,
    DemoState,
    EchoDevice,
    DemoStage,
    Question,
    BarksdaleEchoShowWorkshopState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class BarksdaleEchoShowWorkshop:
    """Operations environment for the Barksdale Echo Show workshop."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = BarksdaleEchoShowWorkshopState(**config)

    # -- helpers ------------------------------------------------------------

    def _now(self) -> str:
        """Return the current simulated datetime and advance the clock one minute."""
        current = datetime.strptime(self.config.current_datetime, "%Y-%m-%dT%H:%M:%SZ")
        self.config.current_datetime = (current + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        return current.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _today(self) -> str:
        """Return the simulated current date (YYYY-MM-DD)."""
        return self.config.current_datetime[:10]

    def _age(self, birthdate: str) -> Optional[int]:
        """Derive age from an ISO birthdate at the simulated current date."""
        try:
            bd = date.fromisoformat(birthdate)
        except ValueError:
            return None
        today = date.fromisoformat(self._today())
        return today.year - bd.year - ((today.month, today.day) < (bd.month, bd.day))

    def _add_one_year(self, date_str: str) -> str:
        """Return the same calendar date one year later, clamping Feb 29."""
        d = date.fromisoformat(date_str)
        try:
            return d.replace(year=d.year + 1).isoformat()
        except ValueError:
            return d.replace(year=d.year + 1, day=28).isoformat()

    def _add_business_days(self, start: str, n: int) -> str:
        """Return the ISO date n business days after start (skipping Sat/Sun)."""
        d = date.fromisoformat(start)
        added = 0
        while added < n:
            d += timedelta(days=1)
            if d.weekday() < 5:
                added += 1
        return d.isoformat()

    def _weekday(self, date_str: str) -> Optional[str]:
        """Return the lowercase weekday name for an ISO date, or None if unparsable."""
        try:
            d = date.fromisoformat(date_str)
        except ValueError:
            return None
        return WEEKDAY_NAMES[d.weekday()]

    @staticmethod
    def _minutes(hhmm: str) -> int:
        """Convert an HH:MM 24-hour time to minutes since midnight."""
        h, m = hhmm.split(":")
        return int(h) * 60 + int(m)

    def _valid_window(self, start_time: str, end_time: str) -> bool:
        """Return True if start/end are within 08:00-18:00 and start precedes end."""
        try:
            start = self._minutes(start_time)
            end = self._minutes(end_time)
        except (ValueError, TypeError):
            return False
        return OPEN_START_MIN <= start < end <= OPEN_END_MIN

    @staticmethod
    def _overlaps(s1: int, e1: int, s2: int, e2: int) -> bool:
        """Return True when two half-open time windows overlap."""
        return s1 < e2 and s2 < e1

    def _find_conflicts(self, room_id: str, weekday: str, date_str: str, start_time: str, end_time: str) -> List[dict]:
        """Return conflicting weekly-calendar and scheduled-program entries for a room/window."""
        start = self._minutes(start_time)
        end = self._minutes(end_time)
        conflicts: List[dict] = []
        for entry in self.config.weekly_calendar.get(weekday, []):
            if entry.room_id != room_id or entry.end_time == "TBD":
                continue
            es = self._minutes(entry.start_time)
            ee = self._minutes(entry.end_time)
            if self._overlaps(start, end, es, ee):
                conflicts.append({
                    "program_id": entry.id,
                    "title": entry.title,
                    "start_time": entry.start_time,
                    "end_time": entry.end_time,
                })
        for pid in sorted(self.config.programs):
            prog = self.config.programs[pid]
            if prog.room_id != room_id or prog.status not in ("scheduled", "in_progress"):
                continue
            if prog.start_date != date_str:
                continue
            ps = self._minutes(prog.start_time)
            pe = self._minutes(prog.end_time)
            if self._overlaps(start, end, ps, pe):
                conflicts.append({
                    "program_id": prog.id,
                    "title": prog.title,
                    "start_time": prog.start_time,
                    "end_time": prog.end_time,
                })
        return conflicts

    def _find_registration(self, program_id: str, participant_id: str) -> Optional[Registration]:
        """Return the registration record for a participant/program, if any."""
        for reg in self.config.registrations:
            if reg.program_id == program_id and reg.participant_id == participant_id:
                return reg
        return None

    def _has_registration(self, participant_id: str, program_id: str) -> bool:
        """Return True if any registration record exists for a participant/program."""
        return self._find_registration(program_id, participant_id) is not None

    def _is_registered(self, participant_id: str, program_id: str) -> bool:
        """Return True when a participant holds a non-cancelled registration in a program."""
        for reg in self.config.registrations:
            if reg.program_id == program_id and reg.participant_id == participant_id and reg.status != "cancelled":
                return True
        return False

    def _find_question(self, question_id: str) -> Optional[Question]:
        """Return the question record with the given id, if any."""
        for q in self.config.questions:
            if q.question_id == question_id:
                return q
        return None

    def _program_description(self, title: str) -> str:
        """Return a deterministic program description for a new workshop title."""
        if "echo" in title.lower():
            return ECHO_WORKSHOP_DESCRIPTION
        return f"{title} at the David M. Barksdale Active Older Adult Center."

    def _resolve_command(self, utterance: str) -> Optional[dict]:
        """Resolve an utterance against the real Alexa command catalog."""
        if utterance in _COMMAND_BEHAVIORS:
            return _COMMAND_BEHAVIORS[utterance]
        m = _VIDEO_CALL_RE.match(utterance)
        if m:
            contact = m.group(1).strip()
            return {
                "stage": "video_calling",
                "response": f"Calling {contact}.",
                "display": {"type": "call", "mode": "video", "contact": contact},
                "mutate": "call",
            }
        m = _AUDIO_CALL_RE.match(utterance)
        if m:
            contact = m.group(1).strip()
            return {
                "stage": "video_calling",
                "response": f"Calling {contact}.",
                "display": {"type": "call", "mode": "audio", "contact": contact},
                "mutate": "call",
            }
        return None

    # -- Facility & scheduling ---------------------------------------------

    @tool
    def get_center_profile(self) -> dict:
        """Return the singleton Center profile.

        Args:
            None.

        Returns:
            Dictionary with the center's name, address, phone, open hours,
            minimum age, Rec Card policy, and registration system.
        """
        return {"center": self.config.center.model_dump()}

    @tool
    def get_daily_calendar(self, weekday: str) -> dict:
        """Return the official Barksdale weekly calendar for a weekday.

        Args:
            weekday: Weekday to return, one of monday..sunday.

        Returns:
            Dictionary with the weekday and the list of programs; Saturday
            and Sunday return an empty program list because the center is closed.
        """
        wd = weekday.lower()
        if wd in ("saturday", "sunday"):
            return {"weekday": wd, "programs": []}
        programs = []
        for entry in self.config.weekly_calendar.get(wd, []):
            item = {
                "id": entry.id,
                "title": entry.title,
                "start_time": entry.start_time,
                "end_time": entry.end_time,
            }
            if entry.instructor:
                item["instructor"] = entry.instructor
            if entry.location:
                item["location"] = entry.location
            if entry.notes:
                item["notes"] = entry.notes
            programs.append(item)
        return {"weekday": wd, "programs": programs}

    @tool
    def list_rooms(self) -> dict:
        """Return the center's rooms with planning capacities.

        Args:
            None.

        Returns:
            Dictionary with the list of rooms (id, name, capacity).
        """
        rooms = []
        for rid in sorted(self.config.rooms):
            room = self.config.rooms[rid]
            rooms.append({"id": room.id, "name": room.name, "capacity": room.capacity})
        return {"rooms": rooms}

    @tool
    def check_room_availability(self, room_id: str, date: str, start_time: str, end_time: str) -> dict:
        """Check whether a room is free on a date/time against the calendar and workshops.

        Args:
            room_id: Room to check.
            date: ISO date of the requested window.
            start_time: Start time in HH:MM 24-hour format.
            end_time: End time in HH:MM 24-hour format.

        Returns:
            Dictionary with availability and a conflicts list, or an error
            (CENTER_CLOSED, INVALID_HOURS, ROOM_NOT_FOUND, INVALID_DATE).
        """
        if room_id not in self.config.rooms:
            return {"error": "ROOM_NOT_FOUND"}
        weekday = self._weekday(date)
        if weekday is None:
            return {"error": "INVALID_DATE"}
        if weekday in ("saturday", "sunday"):
            return {"error": "CENTER_CLOSED"}
        if not self._valid_window(start_time, end_time):
            return {"error": "INVALID_HOURS"}
        conflicts = self._find_conflicts(room_id, weekday, date, start_time, end_time)
        return {"available": not conflicts, "conflicts": conflicts}

    @tool
    def schedule_workshop(self, title: str, date: str, start_time: str, end_time: str, presenter: str = "Ching", room_id: str = "open_computer_lab", capacity: int = 15, fee: float = 0.0, rec_card_required: bool = True) -> dict:
        """Schedule a new single-day workshop in scheduled status.

        Args:
            title: Workshop title.
            presenter: Presenter or instructor; defaults to Ching.
            room_id: Room for the workshop; defaults to open_computer_lab.
            date: ISO date of the workshop.
            start_time: Start time in HH:MM 24-hour format.
            end_time: End time in HH:MM 24-hour format.
            capacity: Maximum participants; must be greater than 0.
            fee: Program fee in USD.
            rec_card_required: Whether participants need an active Rec Card.

        Returns:
            Dictionary with the created program, or an error (INVALID_HOURS,
            CENTER_CLOSED, ROOM_CONFLICT, INVALID_CAPACITY, ROOM_NOT_FOUND,
            INVALID_DATE).
        """
        if room_id not in self.config.rooms:
            return {"error": "ROOM_NOT_FOUND"}
        weekday = self._weekday(date)
        if weekday is None:
            return {"error": "INVALID_DATE"}
        if weekday in ("saturday", "sunday"):
            return {"error": "CENTER_CLOSED"}
        if not self._valid_window(start_time, end_time):
            return {"error": "INVALID_HOURS"}
        if capacity <= 0:
            return {"error": "INVALID_CAPACITY"}
        conflicts = self._find_conflicts(room_id, weekday, date, start_time, end_time)
        if conflicts:
            return {"error": "ROOM_CONFLICT"}
        pid = f"WS-{self.config.program_counter}"
        self.config.program_counter += 1
        program = Program(
            id=pid,
            title=title,
            description=self._program_description(title),
            category="Senior Programs (SNR)",
            presenter=presenter,
            weekday=weekday,
            start_date=date,
            end_date=date,
            start_time=start_time,
            end_time=end_time,
            room_id=room_id,
            location=self.config.rooms[room_id].name,
            capacity=capacity,
            seats_remaining=capacity,
            fee=fee,
            rec_card_required=rec_card_required,
            status="scheduled",
            notes=None,
        )
        self.config.programs[pid] = program
        return {"program": program.model_dump()}

    # -- Registration (WebTrac-style) --------------------------------------

    @tool
    def create_household(self, primary_contact: str, email: str, address: str, residency: str, phone: Optional[str] = None) -> dict:
        """Create a WebTrac-style household account.

        Args:
            primary_contact: Name, email, or phone of the account holder.
            email: Account email.
            phone: Optional contact phone.
            address: Mailing address used for residency verification.
            residency: resident or non_resident.

        Returns:
            Dictionary with the created household and its assigned id.
        """
        hid = f"H-{1001 + self.config.household_counter}"
        self.config.household_counter += 1
        household = Household(
            household_id=hid,
            primary_contact=primary_contact,
            email=email,
            phone=phone or None,
            address=address,
            residency=residency,
        )
        self.config.households[hid] = household
        return {"household": household.model_dump()}

    @tool
    def add_participant(self, household_id: str, first_name: str, last_name: str, birthdate: str, email: str, phone: Optional[str] = None) -> dict:
        """Add a participant to a household and derive age from birthdate.

        Args:
            household_id: Household to add the participant to.
            first_name: Participant first name.
            last_name: Participant last name.
            birthdate: Participant birthdate in ISO format.
            email: Participant email.
            phone: Optional participant phone.

        Returns:
            Dictionary with the created participant, or AGE_REQUIREMENT /
            HOUSEHOLD_NOT_FOUND / INVALID_BIRTHDATE when nothing was created.
        """
        if household_id not in self.config.households:
            return {"error": "HOUSEHOLD_NOT_FOUND"}
        age = self._age(birthdate)
        if age is None:
            return {"error": "INVALID_BIRTHDATE"}
        if age < 50:
            return {"error": "AGE_REQUIREMENT"}
        pid = f"P-{2101 + self.config.participant_counter}"
        self.config.participant_counter += 1
        participant = Participant(
            participant_id=pid,
            household_id=household_id,
            first_name=first_name,
            last_name=last_name,
            name=f"{first_name} {last_name}",
            birthdate=birthdate,
            age=age,
            email=email,
            phone=phone or None,
            rec_card_status="none",
            rec_card_expires=None,
        )
        self.config.participants[pid] = participant
        return {"participant": participant.model_dump()}

    @tool
    def purchase_rec_card(self, participant_id: str) -> dict:
        """Purchase the annual senior Rec Card for a participant.

        Args:
            participant_id: Participant purchasing the card.

        Returns:
            Dictionary with the participant's card summary and cost paid, or
            ALREADY_ACTIVE when a card is already active.
        """
        if participant_id not in self.config.participants:
            return {"error": "PARTICIPANT_NOT_FOUND"}
        participant = self.config.participants[participant_id]
        if participant.rec_card_status == "active":
            return {"error": "ALREADY_ACTIVE"}
        participant.rec_card_status = "active"
        participant.rec_card_expires = self._add_one_year(self._today())
        return {
            "participant": {
                "participant_id": participant.participant_id,
                "name": participant.name,
                "rec_card_status": participant.rec_card_status,
                "rec_card_expires": participant.rec_card_expires,
                "cost_paid": 15.0,
            }
        }

    @tool
    def register_participant(self, participant_id: str, program_id: str, source: str = "web") -> dict:
        """Register a participant in a program (WebTrac-style activity detail).

        Args:
            participant_id: Participant to register.
            program_id: Program to register into.
            source: Registration source: web, phone, or walk_in.

        Returns:
            Dictionary with the WebTrac-style registration detail, or an error
            (REC_CARD_REQUIRED, REC_CARD_EXPIRED, AGE_REQUIREMENT,
            WORKSHOP_FULL, REGISTRATION_CLOSED, ALREADY_REGISTERED,
            PROGRAM_NOT_FOUND, PARTICIPANT_NOT_FOUND).
        """
        if program_id not in self.config.programs:
            return {"error": "PROGRAM_NOT_FOUND"}
        if participant_id not in self.config.participants:
            return {"error": "PARTICIPANT_NOT_FOUND"}
        program = self.config.programs[program_id]
        participant = self.config.participants[participant_id]
        if program.status not in ("scheduled", "in_progress"):
            return {"error": "REGISTRATION_CLOSED"}
        if participant.age < 50:
            return {"error": "AGE_REQUIREMENT"}
        if self._has_registration(participant_id, program_id):
            return {"error": "ALREADY_REGISTERED"}
        if program.seats_remaining <= 0:
            return {"error": "WORKSHOP_FULL"}
        if program.rec_card_required:
            if participant.rec_card_status != "active":
                return {"error": "REC_CARD_REQUIRED" if participant.rec_card_status == "none" else "REC_CARD_EXPIRED"}
            if participant.rec_card_expires is None or participant.rec_card_expires < program.end_date:
                return {"error": "REC_CARD_EXPIRED"}
        reg_id = f"REG-{1001 + self.config.registration_counter}"
        self.config.registration_counter += 1
        registration = Registration(
            registration_id=reg_id,
            participant_id=participant_id,
            program_id=program_id,
            status="registered",
            source=source,
            registered_at=self._now(),
        )
        self.config.registrations.append(registration)
        program.seats_remaining -= 1
        availability = "Available" if program.seats_remaining > 0 else "Full"
        return {
            "registration": {
                "registration_id": registration.registration_id,
                "activity": {
                    "activity_id": program.id,
                    "title": program.title,
                    "description": program.description,
                    "category": program.category,
                    "start_date": program.start_date,
                    "end_date": program.end_date,
                    "start_time": program.start_time,
                    "end_time": program.end_time,
                    "location": program.location,
                    "price": program.fee,
                    "capacity": program.capacity,
                    "seats_remaining": program.seats_remaining,
                    "availability": availability,
                },
                "participant": {
                    "participant_id": participant.participant_id,
                    "name": participant.name,
                    "age": participant.age,
                    "rec_card_status": participant.rec_card_status,
                },
                "source": registration.source,
                "status": registration.status,
                "registered_at": registration.registered_at,
            }
        }

    @tool
    def list_participants(self, program_id: str) -> dict:
        """List registrations for a program with participant and Rec Card status.

        Args:
            program_id: Program to list participants for.

        Returns:
            Dictionary with the program id and participant list (empty when
            the program has no registrations).
        """
        regs = [r for r in self.config.registrations if r.program_id == program_id]
        regs.sort(key=lambda r: r.registration_id)
        participants = []
        for reg in regs:
            participant = self.config.participants.get(reg.participant_id)
            if participant is None:
                continue
            participants.append({
                "registration_id": reg.registration_id,
                "participant": {
                    "participant_id": participant.participant_id,
                    "name": participant.name,
                    "age": participant.age,
                    "rec_card_status": participant.rec_card_status,
                },
                "status": reg.status,
                "source": reg.source,
            })
        return {"program_id": program_id, "participants": participants}

    @tool
    def mark_attendance(self, program_id: str, participant_id: str, status: str) -> dict:
        """Record attendance on a program roster.

        Args:
            program_id: Program where attendance is recorded.
            participant_id: Participant whose attendance is recorded.
            status: attended or no_show.

        Returns:
            Dictionary with the updated registration, or PROGRAM_NOT_IN_PROGRESS,
            PARTICIPANT_NOT_REGISTERED, PROGRAM_NOT_FOUND, or INVALID_STATUS.
        """
        if program_id not in self.config.programs:
            return {"error": "PROGRAM_NOT_FOUND"}
        program = self.config.programs[program_id]
        if program.status != "in_progress":
            return {"error": "PROGRAM_NOT_IN_PROGRESS"}
        if status not in ("attended", "no_show"):
            return {"error": "INVALID_STATUS"}
        reg = self._find_registration(program_id, participant_id)
        if reg is None:
            return {"error": "PARTICIPANT_NOT_REGISTERED"}
        reg.status = status
        return {"registration": reg.model_dump()}

    # -- Device demo -------------------------------------------------------

    @tool
    def get_device_status(self, device_id: str) -> dict:
        """Return current Echo Show 8 device state.

        Args:
            device_id: Device to inspect.

        Returns:
            Dictionary with the full device state, or DEVICE_NOT_FOUND.
        """
        if device_id not in self.config.devices:
            return {"error": "DEVICE_NOT_FOUND"}
        return {"device": self.config.devices[device_id].model_dump()}

    @tool
    def demo_alexa_command(self, device_id: str, utterance: str, stage_id: str) -> dict:
        """Simulate a live Alexa demo command against the real command catalog.

        Args:
            device_id: Device running the demo.
            utterance: Spoken command, e.g. 'Alexa, set a 10-minute timer.'.
            stage_id: Demo stage the command belongs to.

        Returns:
            Dictionary with the real Alexa behavior (the smart-home light
            command returns the Alexa Smart Home API contract), or
            UNSUPPORTED_COMMAND / MIC_CAMERA_OFF / DEVICE_NOT_FOUND /
            DEVICE_OFFLINE.
        """
        if device_id not in self.config.devices:
            return {"error": "DEVICE_NOT_FOUND"}
        device = self.config.devices[device_id]
        if not device.online:
            return {"error": "DEVICE_OFFLINE"}
        if device.mic_muted:
            return {"error": "MIC_CAMERA_OFF"}
        behavior = self._resolve_command(utterance)
        if behavior is None:
            return {"error": "UNSUPPORTED_COMMAND"}
        if behavior["stage"] != stage_id:
            return {"error": "UNSUPPORTED_COMMAND"}

        mutate = behavior.get("mutate")
        if mutate == "timer":
            device.demo_state.timer_active = True
        elif mutate == "music":
            device.demo_state.music_playing = True
        elif mutate == "call":
            device.demo_state.call_active = True
        elif mutate in ("light_on", "light_off"):
            new_state = "ON" if mutate == "light_on" else "OFF"
            device.demo_state.light_power_state = new_state
            self.config.smart_home_msg_counter += 1
            msg_id = f"msg-{self.config.smart_home_msg_counter}"
            sample_time = self._now()
            return {
                "event": {
                    "header": {
                        "namespace": "Alexa",
                        "name": "Response",
                        "messageId": msg_id,
                        "payloadVersion": "3",
                    },
                    "endpoint": {"endpointId": "lab-lamp-01"},
                    "payload": {},
                },
                "context": {
                    "properties": [
                        {
                            "namespace": "Alexa.PowerController",
                            "name": "powerState",
                            "value": new_state,
                            "timeOfSample": sample_time,
                            "uncertaintyInMilliseconds": 500,
                        }
                    ]
                },
                "device_state": {
                    "mic_muted": device.mic_muted,
                    "camera_covered": device.camera_covered,
                },
            }

        return {
            "command": {
                "device_id": device_id,
                "utterance": utterance,
                "stage": stage_id,
            },
            "alexa_response": behavior["response"],
            "display_content": behavior["display"],
            "privacy_state": {
                "mic_muted": device.mic_muted,
                "camera_covered": device.camera_covered,
                "wake_word": device.wake_word,
            },
            "timestamp": self._now(),
        }

    @tool
    def set_device_privacy(self, device_id: str, mic_muted: bool = False, camera_covered: bool = False) -> dict:
        """Set the device's mic/camera and camera-cover privacy controls.

        Args:
            device_id: Device whose privacy controls are set.
            mic_muted: Whether to mute the mic/camera.
            camera_covered: Whether to cover the camera lens.

        Returns:
            Dictionary with the updated device status (red_light reflects the
            mute state), or DEVICE_NOT_FOUND.
        """
        if device_id not in self.config.devices:
            return {"error": "DEVICE_NOT_FOUND"}
        device = self.config.devices[device_id]
        device.mic_muted = mic_muted
        device.camera_covered = camera_covered
        device.red_light = mic_muted
        device.blue_light = False
        return {
            "device_status": {
                "device_id": device.device_id,
                "mic_muted": device.mic_muted,
                "camera_covered": device.camera_covered,
                "red_light": device.red_light,
                "blue_light": device.blue_light,
                "online": device.online,
            }
        }

    @tool
    def show_demo_stage(self, stage_id: str) -> dict:
        """Return a demo stage's agenda so Ching can follow the script.

        Args:
            stage_id: Stage to show.

        Returns:
            Dictionary with the stage agenda, or STAGE_NOT_FOUND.
        """
        if stage_id not in self.config.demo_stages:
            return {"error": "STAGE_NOT_FOUND"}
        return {"stage": self.config.demo_stages[stage_id].model_dump()}

    @tool
    def start_demo(self, program_id: str, device_id: str) -> dict:
        """Start the workshop demo for a scheduled program.

        Args:
            program_id: Workshop to start.
            device_id: Echo Show device used in the demo.

        Returns:
            Dictionary with the program and device state, or
            PROGRAM_NOT_SCHEDULED / PROGRAM_NOT_FOUND / DEVICE_NOT_FOUND.
        """
        if program_id not in self.config.programs:
            return {"error": "PROGRAM_NOT_FOUND"}
        program = self.config.programs[program_id]
        if program.status != "scheduled":
            return {"error": "PROGRAM_NOT_SCHEDULED"}
        if device_id not in self.config.devices:
            return {"error": "DEVICE_NOT_FOUND"}
        device = self.config.devices[device_id]
        program.status = "in_progress"
        device.online = True
        device.mic_muted = False
        device.camera_covered = False
        device.red_light = False
        device.blue_light = False
        device.demo_state.timer_active = False
        device.demo_state.music_playing = False
        device.demo_state.call_active = False
        device.demo_state.light_power_state = "OFF"
        return {
            "program": {"id": program.id, "status": program.status},
            "device": {
                "device_id": device.device_id,
                "online": device.online,
                "mic_muted": device.mic_muted,
                "camera_covered": device.camera_covered,
            },
        }

    # -- Q&A follow-up -----------------------------------------------------

    @tool
    def log_question(self, program_id: str, participant_id: str, text: str, topic: str, follow_up_channel: str, demo_stage_id: Optional[str] = None, follow_up_due: Optional[str] = None) -> dict:
        """Log a participant's question for follow-up.

        Args:
            program_id: Workshop the question belongs to.
            participant_id: Participant asking the question.
            text: Verbatim question text.
            topic: Question topic from the enumerated list.
            demo_stage_id: Optional demo stage that prompted the question.
            follow_up_channel: email, phone, or in_person.
            follow_up_due: ISO due date; defaults to three business days from creation.

        Returns:
            Dictionary with the created question, or PARTICIPANT_NOT_REGISTERED,
            EMPTY_TEXT, PROGRAM_NOT_FOUND, INVALID_TOPIC, or INVALID_CHANNEL.
        """
        if program_id not in self.config.programs:
            return {"error": "PROGRAM_NOT_FOUND"}
        if not text or not text.strip():
            return {"error": "EMPTY_TEXT"}
        if not self._is_registered(participant_id, program_id):
            return {"error": "PARTICIPANT_NOT_REGISTERED"}
        if topic not in QUESTION_TOPICS:
            return {"error": "INVALID_TOPIC"}
        if follow_up_channel not in ("email", "phone", "in_person"):
            return {"error": "INVALID_CHANNEL"}
        qid = f"Q-{1 + self.config.question_counter}"
        self.config.question_counter += 1
        due = follow_up_due or self._add_business_days(self._today(), 3)
        question = Question(
            question_id=qid,
            participant_id=participant_id,
            program_id=program_id,
            demo_stage_id=demo_stage_id,
            text=text,
            topic=topic,
            status="open",
            follow_up_channel=follow_up_channel,
            follow_up_due=due,
            follow_up_owner="Ching",
            created_at=self._now(),
        )
        self.config.questions.append(question)
        return {"question": question.model_dump()}

    @tool
    def list_questions(self, program_id: str, status: Optional[str] = None) -> dict:
        """List questions for a program, optionally filtered by status.

        Args:
            program_id: Workshop to list questions for.
            status: Optional status filter: open, answered, or closed.

        Returns:
            Dictionary with the workshop id and the question list.
        """
        questions = [q for q in self.config.questions if q.program_id == program_id]
        if status:
            questions = [q for q in questions if q.status == status]
        questions.sort(key=lambda q: q.question_id)
        return {
            "workshop_id": program_id,
            "questions": [q.model_dump() for q in questions],
        }

    @tool
    def update_question(self, question_id: str, status: Optional[str] = None, follow_up_channel: Optional[str] = None, follow_up_due: Optional[str] = None, notes: Optional[str] = None, resolution: Optional[str] = None) -> dict:
        """Update follow-up fields on a question and/or advance its status.

        Args:
            question_id: Question to update.
            status: Optional new status; must follow open to answered to closed.
            follow_up_channel: Optional new follow-up channel.
            follow_up_due: Optional new due date.
            notes: Optional notes to set.
            resolution: Optional resolution text to set.

        Returns:
            Dictionary with the updated question, or INVALID_TRANSITION /
            QUESTION_NOT_FOUND.
        """
        question = self._find_question(question_id)
        if question is None:
            return {"error": "QUESTION_NOT_FOUND"}
        if status is not None:
            if status == question.status:
                pass
            elif question.status == "open" and status == "answered":
                question.status = "answered"
            elif question.status == "answered" and status == "closed":
                question.status = "closed"
                question.resolved_at = self._now()
            else:
                return {"error": "INVALID_TRANSITION"}
        if follow_up_channel is not None:
            question.follow_up_channel = follow_up_channel
        if follow_up_due is not None:
            question.follow_up_due = follow_up_due
        if notes is not None:
            question.notes = notes
        if resolution is not None:
            question.resolution = resolution
        return {"question": question.model_dump()}

    @tool
    def generate_follow_up_list(self, program_id: str) -> dict:
        """Generate the follow-up deliverable for a workshop.

        Args:
            program_id: Workshop to summarize.

        Returns:
            Dictionary with open questions grouped by follow-up channel, the
            open question count, and the overdue count.
        """
        open_qs = [q for q in self.config.questions if q.program_id == program_id and q.status == "open"]
        open_qs.sort(key=lambda q: q.question_id)
        today = self._today()
        by_channel: Dict[str, List[dict]] = {}
        overdue = 0
        for q in open_qs:
            participant = self.config.participants.get(q.participant_id)
            pname = participant.name if participant is not None else q.participant_id
            entry = {
                "question_id": q.question_id,
                "participant": pname,
                "topic": q.topic,
                "text": q.text,
                "due": q.follow_up_due,
            }
            by_channel.setdefault(q.follow_up_channel, []).append(entry)
            if q.follow_up_due < today:
                overdue += 1
        ordered: Dict[str, List[dict]] = {}
        for channel in ("email", "phone", "in_person"):
            if channel in by_channel:
                ordered[channel] = by_channel[channel]
        for channel in sorted(k for k in by_channel if k not in ordered):
            ordered[channel] = by_channel[channel]
        return {
            "workshop_id": program_id,
            "open_questions": len(open_qs),
            "by_channel": ordered,
            "overdue": overdue,
        }


TOOL_CLASS = BarksdaleEchoShowWorkshop
