"""HearthVoice — smart-speaker voice assistant and home-automation configuration environment.

Models the Amazon Alexa Smart Home Skill API v3, the Alexa Smart Properties (ASP)
Automation REST API, and Alexa Haus routine patterns for an aging-in-place client.
The agent acts as a remote care coordinator over a 28-day care period.
"""
import ast
import copy
import json
import re
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference constants
# ---------------------------------------------------------------------------
UNIT_ID = "amzn1.alexa.unit.did.101"

ALL_DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
WEEKDAY_CODES = list(ALL_DAYS)
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

TPL_MED = "amzn1.alexa.automation.template.1"
TPL_WEATHER = "amzn1.alexa.automation.template.2"
TPL_STRETCH = "amzn1.alexa.automation.template.3"
TPL_WARMUP = "amzn1.alexa.automation.template.4"
TPL_VOICE_STRETCH = "amzn1.alexa.automation.template.8"

TRIGGER_TYPES = {
    "Alexa.Automation.Trigger.Voice.CustomUtterance",
    "Alexa.Automation.Trigger.Time",
    "Alexa.Automation.Trigger.Sunrise",
    "Alexa.Automation.Trigger.Sunset",
}

OPERATION_TYPES = {
    "Alexa.Automation.Operation.Notification.Notify",
    "Alexa.Automation.Operation.Power.On",
    "Alexa.Automation.Operation.Power.Off",
    "Alexa.Automation.Operation.Brightness.Set",
    "Alexa.Automation.Operation.Volume.Set",
    "Alexa.Automation.Operation.Thermostat.SetSetPoint",
    "Alexa.Automation.Operation.Dnd.On",
    "Alexa.Automation.Operation.Dnd.Off",
    "Alexa.Automation.Operation.Stop.Media",
    "Alexa.Automation.Operation.Weather.Briefing",
    "Alexa.Automation.Operation.News.Briefing",
    "Alexa.Automation.Operation.Skill.Launch",
    "Alexa.Automation.Operation.Wait",
}

RESERVED_UTTERANCES = {
    "whats the weather",
    "what is the weather",
    "set a timer",
    "set timer",
    "set an alarm",
    "set alarm",
    "what time is it",
    "play music",
    "stop",
}


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2 models)
# ---------------------------------------------------------------------------
class PropertyDescriptor(BaseModel):
    """A reportable property of a capability interface."""

    name: str = Field(..., description="Property name, e.g. powerState, volume, connectivity")
    retrievable: bool = Field(default=True, description="Whether the property can be reported")
    proactivelyReported: bool = Field(default=True, description="Whether the device pushes changes")


class Capability(BaseModel):
    """A declared Alexa capability interface on an endpoint."""

    interface: str = Field(..., description="Alexa interface name, e.g. Alexa.PowerController")
    version: str = Field(default="3", description="Interface version, e.g. 3 or 3.2")
    properties: List[PropertyDescriptor] = Field(default_factory=list, description="Reportable properties")
    configuration: Dict[str, Any] = Field(default_factory=dict, description="Per-interface configuration")


class ScheduleSetpoint(BaseModel):
    """Setpoint values inside a weekly-schedule entry."""

    lowerSetpoint: float = Field(default=62.0, description="Heat setpoint in Fahrenheit")
    upperSetpoint: float = Field(default=66.0, description="Cool setpoint in Fahrenheit")


class ScheduleEntry(BaseModel):
    """One start-time entry of a weekly thermostat schedule."""

    startTimeInMinutes: int = Field(..., ge=0, le=1439, description="Minutes after midnight")
    setpoints: ScheduleSetpoint = Field(default_factory=ScheduleSetpoint, description="Setpoint values")


class WeeklySchedule(BaseModel):
    """Alexa.ThermostatController.Schedule weekly schedule shape."""

    temperatureScale: str = Field(default="FAHRENHEIT", description="Temperature scale of the schedule")
    Monday: List[ScheduleEntry] = Field(default_factory=list)
    Tuesday: List[ScheduleEntry] = Field(default_factory=list)
    Wednesday: List[ScheduleEntry] = Field(default_factory=list)
    Thursday: List[ScheduleEntry] = Field(default_factory=list)
    Friday: List[ScheduleEntry] = Field(default_factory=list)
    Saturday: List[ScheduleEntry] = Field(default_factory=list)
    Sunday: List[ScheduleEntry] = Field(default_factory=list)


class Trigger(BaseModel):
    """An automation trigger (exactly one per routine)."""

    type: str = Field(..., description="Trigger kind ACI")
    version: str = Field(default="1.0", description="Trigger version")
    payload: Dict[str, Any] = Field(default_factory=dict, description="Type-dependent trigger payload")


class Condition(BaseModel):
    """An automation condition evaluated before operations run."""

    type: str = Field(..., description="Condition kind: time, state, or weekday")
    payload: Dict[str, Any] = Field(default_factory=dict, description="Condition payload")


class AutomationTemplate(BaseModel):
    """An abstract trigger + operations definition used to construct routines."""

    template_id: str = Field(..., description="Unique template ACI")
    friendly_name: str = Field(..., description="Developer-facing template name")
    trigger: Trigger = Field(..., description="Exactly one trigger of the template")
    operations: Dict[str, Any] = Field(default_factory=dict, description="Serial/parallel/operation tree")
    data_definition: Dict[str, Any] = Field(default_factory=dict, description="JSON Schema for bound variables")


class Routine(BaseModel):
    """An automation instance bound to a unit with resolved trigger and operations."""

    automation_id: str = Field(..., description="Unique automation ACI")
    template_id: str = Field(..., description="Source template ACI")
    unit_id: str = Field(..., description="Bound unit ACI")
    friendly_name: str = Field(..., description="User-facing routine name")
    status: str = Field(default="ENABLED", description="ENABLED or DISABLED")
    trigger: Trigger = Field(..., description="Resolved trigger with data applied")
    operations: Dict[str, Any] = Field(default_factory=dict, description="Resolved operations tree")
    conditions: List[Condition] = Field(default_factory=list, description="Optional conditions")
    created_day: int = Field(..., ge=1, le=28, description="Simulation day on which the routine was created")


class OperationResult(BaseModel):
    """Outcome of one executed operation within a routine run."""

    type: str = Field(..., description="Operation type, e.g. Notification.Notify")
    endpoint_id: Optional[str] = Field(default=None, description="Target endpoint id")
    outcome: str = Field(..., description="SUCCESS, FAILED, SUPPRESSED, or SKIPPED")
    reason: Optional[str] = Field(default=None, description="Human-readable outcome reason")


class RoutineRun(BaseModel):
    """An execution record of a routine firing."""

    run_id: str = Field(..., description="Unique run id")
    automation_id: str = Field(..., description="Routine that fired")
    day: int = Field(..., ge=1, le=28, description="Simulation day of firing")
    time: str = Field(..., description="HH:MM when the trigger fired")
    trigger_fired: str = Field(..., description="Human-readable trigger, e.g. time 09:00")
    conditions_met: bool = Field(default=True, description="Whether all conditions passed")
    operations: List[OperationResult] = Field(default_factory=list, description="Executed operations")
    client_response: str = Field(default="NO_RESPONSE", description="Simulated client behavior")


class ActivityFeedEntry(BaseModel):
    """A caregiver-visible activity feed entry."""

    entry_id: str = Field(..., description="Unique entry id")
    day: int = Field(..., ge=1, le=28, description="Simulation day")
    time: str = Field(..., description="HH:MM timestamp")
    category: str = Field(..., description="MEDICATION, PRACTICE, AUTOMATION, or SYSTEM")
    severity: str = Field(..., description="INFO, WARNING, or CRITICAL")
    message: str = Field(..., description="Caregiver-facing alert text")


class PracticeSession(BaseModel):
    """A weekly gentle-stretch practice session."""

    session_id: str = Field(..., description="Unique session id")
    scheduled_day: int = Field(..., ge=1, le=28, description="Practice day")
    status: str = Field(..., description="COMPLETED, MISSED, or PARTIAL")
    reason: Optional[str] = Field(default=None, description="Sim-only hidden cause")


class PendingMed(BaseModel):
    """Internal pending medication-confirmation state."""

    run_id: str = Field(..., description="Med reminder run")
    automation_id: str = Field(..., description="Med routine automation")
    day: int = Field(..., ge=1, le=28, description="Reminder day")
    reminder_minute: int = Field(..., ge=0, le=1439, description="Reminder minute")
    audible: bool = Field(default=False, description="Whether the announcement was audible")
    confirmed: bool = Field(default=False, description="Whether the client confirmed")
    escalated: bool = Field(default=False, description="Whether a caregiver escalation fired")


class ActiveStretch(BaseModel):
    """Internal active guided-stretch session state."""

    session_id: str = Field(..., description="Practice session id")
    run_id: str = Field(..., description="Stretch routine run")
    day: int = Field(..., ge=1, le=28, description="Start day")
    start_minute: int = Field(..., ge=0, le=1439, description="Start minute")
    scheduled: bool = Field(default=True, description="Whether this is a scheduled weekly practice")
    stopped: bool = Field(default=False, description="Whether the client stopped early")
    completed: bool = Field(default=False, description="Whether the client finished")


class Unit(BaseModel):
    """The home (ASP associated entity of type UNIT)."""

    unit_id: str = Field(..., description="Unique ACI for the home")
    friendly_name: str = Field(default="Delgado Residence", description="Display name of the home")
    time_zone: str = Field(default="America/Chicago", description="IANA time zone")
    client_name: str = Field(default="Ms. Delgado", description="Care recipient profile name")
    practice_days: List[str] = Field(default_factory=lambda: ["TUE", "THU"], description="Weekly practice days")
    practice_time: str = Field(default="09:00", description="HH:MM practice start time")
    care_day: int = Field(default=1, ge=1, le=28, description="Current simulation day")
    care_score: Optional[int] = Field(default=None, ge=0, le=100, description="Final care score after submit")


class Room(BaseModel):
    """A room inside a unit."""

    room_id: str = Field(..., description="Unique room identifier")
    name: str = Field(..., description="Display name")
    unit_id: str = Field(..., description="Owning unit ACI")


class Device(BaseModel):
    """A smart-home endpoint with declared capabilities and runtime state."""

    endpoint_id: str = Field(..., description="Unique endpoint id")
    friendly_name: str = Field(..., description="Device display name")
    manufacturer_name: str = Field(..., description="Manufacturer")
    model: str = Field(..., description="Model string")
    room_id: str = Field(..., description="Placement room")
    display_categories: List[str] = Field(default_factory=list, description="Alexa display categories")
    capabilities: List[Capability] = Field(default_factory=list, description="Declared capability interfaces")
    connectivity: str = Field(default="OK", description="EndpointHealth connectivity, OK or UNREACHABLE")
    volume: int = Field(default=5, ge=0, le=10, description="Speaker volume 0..10")
    dnd: bool = Field(default=False, description="Do Not Disturb state")
    battery: int = Field(default=100, ge=0, le=100, description="Battery level 0..100")
    hidden_reliability: str = Field(default="", description="Sim-only secret reliability rule")
    # Runtime state
    power_state: str = Field(default="OFF", description="PowerController powerState")
    brightness: int = Field(default=0, ge=0, le=100, description="BrightnessController brightness")
    muted: bool = Field(default=False, description="Speaker muted state")
    target_setpoint: float = Field(default=19.0, description="Thermostat target setpoint in Celsius")
    thermostat_mode: str = Field(default="HEAT", description="Thermostat mode")
    schedule_enabled: bool = Field(default=True, description="Thermostat schedule enabled")
    detection_state: str = Field(default="DETECTED", description="MotionSensor detectionState")
    contact_state: str = Field(default="CLOSED", description="ContactSensor contactState")
    weekly_schedule: WeeklySchedule = Field(default_factory=lambda: _default_weekly_schedule(),
                                            description="Thermostat weekly schedule")
    hold_until_day: Optional[int] = Field(default=None, description="Hold-until day for a setpoint")
    hold_until_minute: Optional[int] = Field(default=None, description="Hold-until minute for a setpoint")


class MainModel(BaseModel):
    """Top-level scenario model holding the complete HearthVoice state."""

    units: Dict[str, Unit] = Field(default_factory=lambda: _seed_units(), description="Homes keyed by unit ACI")
    rooms: Dict[str, Room] = Field(default_factory=lambda: _seed_rooms(), description="Rooms keyed by room id")
    devices: Dict[str, Device] = Field(default_factory=lambda: _seed_devices(), description="Endpoints keyed by endpoint id")
    automation_templates: Dict[str, AutomationTemplate] = Field(
        default_factory=lambda: _seed_templates(), description="Automation templates keyed by template ACI")
    routines: Dict[str, Routine] = Field(default_factory=dict, description="Routines keyed by automation ACI")
    routine_runs: List[RoutineRun] = Field(default_factory=list, description="Execution records")
    activity_feed: List[ActivityFeedEntry] = Field(default_factory=list, description="Caregiver activity feed")
    practice_sessions: List[PracticeSession] = Field(default_factory=list, description="Practice session records")
    next_template_id: int = Field(default=9, ge=1, description="Next template id counter")
    next_automation_id: int = Field(default=101, ge=1, description="Next automation id counter")
    next_run_id: int = Field(default=1, ge=1, description="Next run id counter")
    next_feed_id: int = Field(default=1, ge=1, description="Next feed id counter")
    next_session_id: int = Field(default=1, ge=1, description="Next session id counter")
    minute_of_day: int = Field(default=0, ge=0, le=1439, description="Current minute within the care day")
    weather_permission: bool = Field(default=True, description="Weather briefing permission")
    pending_med: List[PendingMed] = Field(default_factory=list, description="Pending medication confirmations")
    active_stretch: List[ActiveStretch] = Field(default_factory=list, description="Active stretch sessions")


DATABASE_SCHEMA = [
    PropertyDescriptor,
    Capability,
    ScheduleSetpoint,
    ScheduleEntry,
    WeeklySchedule,
    Trigger,
    Condition,
    AutomationTemplate,
    Routine,
    OperationResult,
    RoutineRun,
    ActivityFeedEntry,
    PracticeSession,
    PendingMed,
    ActiveStretch,
    Unit,
    Room,
    Device,
    MainModel,
]


# ---------------------------------------------------------------------------
# Seeding helpers
# ---------------------------------------------------------------------------
def _cap(interface: str, version: str = "3", names: Optional[List[str]] = None,
         configuration: Optional[Dict[str, Any]] = None) -> Capability:
    props = [PropertyDescriptor(name=n) for n in (names or [])]
    return Capability(interface=interface, version=version, properties=props,
                      configuration=configuration or {})


def _default_weekly_schedule() -> WeeklySchedule:
    entry = ScheduleEntry(startTimeInMinutes=480,
                          setpoints=ScheduleSetpoint(lowerSetpoint=62.0, upperSetpoint=66.0))
    return WeeklySchedule(
        temperatureScale="FAHRENHEIT",
        Monday=[entry],
        Tuesday=[entry],
        Wednesday=[entry],
        Thursday=[entry],
        Friday=[entry],
        Saturday=[],
        Sunday=[],
    )


def _notify_op(endpoint_id: str, text: str) -> Dict[str, Any]:
    return {
        "operation": {
            "type": "Alexa.Automation.Operation.Notification.Notify",
            "version": "1.0",
            "payload": {
                "endpoint_id": endpoint_id,
                "notification": {
                    "variants": [
                        {
                            "type": "Announcement",
                            "content": {
                                "variants": [
                                    {
                                        "type": "SpokenText",
                                        "values": [{"locale": "en-US", "text": text}],
                                    }
                                ]
                            },
                        }
                    ]
                },
            },
        }
    }


def _seed_units() -> Dict[str, Unit]:
    return {
        UNIT_ID: Unit(
            unit_id=UNIT_ID,
            friendly_name="Delgado Residence",
            time_zone="America/Chicago",
            client_name="Ms. Delgado",
            practice_days=["TUE", "THU"],
            practice_time="09:00",
            care_day=1,
            care_score=None,
        )
    }


def _seed_rooms() -> Dict[str, Room]:
    rooms = {}
    for rid, name in [("room.kitchen", "Kitchen"),
                      ("room.living", "Living Room"),
                      ("room.bedroom", "Bedroom"),
                      ("room.hallway", "Hallway"),
                      ("room.bathroom", "Bathroom")]:
        rooms[rid] = Room(room_id=rid, name=name, unit_id=UNIT_ID)
    return rooms


def _seed_devices() -> Dict[str, Device]:
    devices = {}

    speaker_caps = [
        _cap("Alexa.Speaker", "3", ["volume", "muted"]),
        _cap("Alexa.EndpointHealth", "3", ["connectivity"]),
        _cap("Alexa", "3"),
    ]
    echo_caps = [
        _cap("Alexa.Speaker", "3", ["volume", "muted"]),
        _cap("Alexa.DoNotDisturb", "3", ["doNotDisturb"]),
        _cap("Alexa.EndpointHealth", "3", ["connectivity"]),
        _cap("Alexa", "3"),
    ]
    light_caps = [
        _cap("Alexa.PowerController", "3", ["powerState"]),
        _cap("Alexa.BrightnessController", "3", ["brightness"]),
        _cap("Alexa.EndpointHealth", "3", ["connectivity"]),
        _cap("Alexa", "3"),
    ]
    porch_caps = [
        _cap("Alexa.PowerController", "3", ["powerState"]),
        _cap("Alexa.EndpointHealth", "3", ["connectivity"]),
        _cap("Alexa", "3"),
    ]
    thermostat_caps = [
        _cap("Alexa.ThermostatController", "3", ["targetSetpoint", "thermostatMode"],
              {"supportedModes": ["HEAT", "COOL", "AUTO", "OFF"], "supportsScheduling": True}),
        _cap("Alexa.TemperatureSensor", "3", ["temperature"]),
        _cap("Alexa.ThermostatController.Schedule", "3.2", ["scheduleEnabled"]),
        _cap("Alexa.EndpointHealth", "3", ["connectivity"]),
        _cap("Alexa", "3"),
    ]
    motion_caps = [
        _cap("Alexa.MotionSensor", "3", ["detectionState"]),
        _cap("Alexa.EndpointHealth", "3", ["connectivity"]),
        _cap("Alexa", "3"),
    ]
    contact_caps = [
        _cap("Alexa.ContactSensor", "3", ["contactState"]),
        _cap("Alexa.EndpointHealth", "3", ["connectivity"]),
        _cap("Alexa", "3"),
    ]

    devices["device.living_echo"] = Device(
        endpoint_id="device.living_echo", friendly_name="Living Room Echo",
        manufacturer_name="EchoWorks", model="ECHO-4", room_id="room.living",
        display_categories=["SPEAKER"], capabilities=echo_caps, connectivity="OK",
        volume=3, dnd=False, battery=100, hidden_reliability="dnd_window_13:00-15:00",
    )
    devices["device.kitchen_show"] = Device(
        endpoint_id="device.kitchen_show", friendly_name="Kitchen Echo Show",
        manufacturer_name="EchoWorks", model="SHOW-8", room_id="room.kitchen",
        display_categories=["SPEAKER", "SCREEN"], capabilities=speaker_caps, connectivity="OK",
        volume=6, dnd=False, battery=100, hidden_reliability="",
    )
    devices["device.bedroom_lamp"] = Device(
        endpoint_id="device.bedroom_lamp", friendly_name="Bedroom Lamp",
        manufacturer_name="LumaCorp", model="GL-100", room_id="room.bedroom",
        display_categories=["LIGHT"], capabilities=light_caps, connectivity="OK",
        volume=5, dnd=False, battery=100, hidden_reliability="",
    )
    devices["device.living_lamp"] = Device(
        endpoint_id="device.living_lamp", friendly_name="Living Room Lamp",
        manufacturer_name="LumaCorp", model="GL-200", room_id="room.living",
        display_categories=["LIGHT"], capabilities=light_caps, connectivity="OK",
        volume=5, dnd=False, battery=100, hidden_reliability="",
    )
    devices["device.porch_light"] = Device(
        endpoint_id="device.porch_light", friendly_name="Porch Light",
        manufacturer_name="LumaCorp", model="GL-300", room_id="room.hallway",
        display_categories=["EXTERIOR_LIGHT"], capabilities=porch_caps, connectivity="OK",
        volume=5, dnd=False, battery=100, hidden_reliability="",
    )
    devices["device.hall_thermostat"] = Device(
        endpoint_id="device.hall_thermostat", friendly_name="Hallway Thermostat",
        manufacturer_name="TempWorks", model="T-500", room_id="room.hallway",
        display_categories=["THERMOSTAT"], capabilities=thermostat_caps, connectivity="OK",
        volume=5, dnd=False, battery=100, hidden_reliability="",
    )
    devices["device.living_motion"] = Device(
        endpoint_id="device.living_motion", friendly_name="Living Room Motion Sensor",
        manufacturer_name="SenseCo", model="MS-1", room_id="room.living",
        display_categories=["OTHER"], capabilities=motion_caps, connectivity="OK",
        volume=5, dnd=False, battery=100, hidden_reliability="",
    )
    devices["device.kitchen_motion"] = Device(
        endpoint_id="device.kitchen_motion", friendly_name="Kitchen Motion Sensor",
        manufacturer_name="SenseCo", model="MS-1", room_id="room.kitchen",
        display_categories=["OTHER"], capabilities=motion_caps, connectivity="OK",
        volume=5, dnd=False, battery=100, hidden_reliability="battery_death_day_17",
    )
    devices["device.front_contact"] = Device(
        endpoint_id="device.front_contact", friendly_name="Front Door Contact Sensor",
        manufacturer_name="SenseCo", model="CS-1", room_id="room.hallway",
        display_categories=["DOOR"], capabilities=contact_caps, connectivity="OK",
        volume=5, dnd=False, battery=100, hidden_reliability="",
    )
    devices["device.bedroom_plug"] = Device(
        endpoint_id="device.bedroom_plug", friendly_name="Bedroom Plug",
        manufacturer_name="PlugPower", model="PP-2", room_id="room.bedroom",
        display_categories=["PLUG"], capabilities=porch_caps, connectivity="OK",
        volume=5, dnd=False, battery=100, hidden_reliability="offline_daily_13:00-14:00",
    )
    devices["device.practice_speaker"] = Device(
        endpoint_id="device.practice_speaker", friendly_name="Practice Room Speaker",
        manufacturer_name="EchoWorks", model="ECHO-DOT", room_id="room.bedroom",
        display_categories=["SPEAKER"], capabilities=speaker_caps, connectivity="OK",
        volume=2, dnd=False, battery=100, hidden_reliability="",
    )
    devices["device.bath_light"] = Device(
        endpoint_id="device.bath_light", friendly_name="Bathroom Light",
        manufacturer_name="LumaCorp", model="GL-100", room_id="room.bathroom",
        display_categories=["LIGHT"], capabilities=light_caps, connectivity="OK",
        volume=5, dnd=False, battery=100, hidden_reliability="",
    )
    return devices


def _seed_templates() -> Dict[str, AutomationTemplate]:
    templates = {}

    def trigger(ttype: str, payload: Dict[str, Any]) -> Trigger:
        return Trigger(type=ttype, version="1.0", payload=payload)

    templates[TPL_MED] = AutomationTemplate(
        template_id=TPL_MED,
        friendly_name="Daily Medication Reminder",
        trigger=trigger("Alexa.Automation.Trigger.Time",
                        {"time": "", "daysOfWeek": list(ALL_DAYS), "recurrence": "DAILY"}),
        operations={"serial": [_notify_op("device.living_echo", "Time for your morning medication.")]},
        data_definition={"reminderTime": {"type": "object", "required": ["time"],
                                          "properties": {"time": {"type": "string", "minLength": 1}}}},
    )
    templates[TPL_WEATHER] = AutomationTemplate(
        template_id=TPL_WEATHER,
        friendly_name="Morning Weather Briefing",
        trigger=trigger("Alexa.Automation.Trigger.Time",
                        {"time": "", "daysOfWeek": list(ALL_DAYS), "recurrence": "DAILY"}),
        operations={"serial": [{"operation": {"type": "Alexa.Automation.Operation.Weather.Briefing",
                                              "version": "1.0", "payload": {"locale": "en-US"}}}]},
        data_definition={"briefingTime": {"type": "object", "required": ["time"],
                                          "properties": {"time": {"type": "string", "minLength": 1}}}},
    )
    templates[TPL_STRETCH] = AutomationTemplate(
        template_id=TPL_STRETCH,
        friendly_name="Timed Gentle Stretch",
        trigger=trigger("Alexa.Automation.Trigger.Time",
                        {"time": "", "daysOfWeek": [], "recurrence": "WEEKLY"}),
        operations={"serial": [
            _notify_op("device.practice_speaker", "Time for your gentle stretch."),
            {"operation": {"type": "Alexa.Automation.Operation.Skill.Launch", "version": "1.0",
                           "payload": {"endpoint_id": "device.practice_speaker",
                                       "skill_id": "hearthvoice.gentle_stretch", "task": "guided_stretch"}}},
        ]},
        data_definition={
            "practiceTime": {"type": "object", "required": ["time"],
                             "properties": {"time": {"type": "string", "minLength": 1}}},
            "practiceDays": {"type": "object", "required": ["days"],
                             "properties": {"days": {"type": "array", "items": {"type": "string"}}}},
        },
    )
    templates[TPL_WARMUP] = AutomationTemplate(
        template_id=TPL_WARMUP,
        friendly_name="Practice Warm-Up",
        trigger=trigger("Alexa.Automation.Trigger.Time",
                        {"time": "", "daysOfWeek": list(ALL_DAYS), "recurrence": "DAILY"}),
        operations={"serial": [{"operation": {"type": "Alexa.Automation.Operation.Thermostat.SetSetPoint",
                                              "version": "1.0",
                                              "payload": {"endpoint_id": "device.hall_thermostat",
                                                          "targetSetpoint": {"value": 22.0, "scale": "CELSIUS"}}}}]},
        data_definition={
            "warmUpTime": {"type": "object", "required": ["time"],
                           "properties": {"time": {"type": "string", "minLength": 1}}},
            "warmUpTemp": {"type": "object", "required": ["value"],
                           "properties": {"value": {"type": "number"}}},
        },
    )
    templates["amzn1.alexa.automation.template.5"] = AutomationTemplate(
        template_id="amzn1.alexa.automation.template.5",
        friendly_name="Porch Light at Sunset",
        trigger=trigger("Alexa.Automation.Trigger.Sunset", {"offset": "-00:15:00"}),
        operations={"serial": [{"operation": {"type": "Alexa.Automation.Operation.Power.On",
                                              "version": "1.0", "payload": {"endpoint_id": "device.porch_light"}}}]},
        data_definition={},
    )
    templates["amzn1.alexa.automation.template.6"] = AutomationTemplate(
        template_id="amzn1.alexa.automation.template.6",
        friendly_name="Med Confirmation Escalation",
        trigger=trigger("Alexa.Automation.Trigger.Time",
                        {"time": "", "daysOfWeek": list(ALL_DAYS), "recurrence": "DAILY"}),
        operations={"serial": [_notify_op("device.living_echo",
                                          "Caregiver alert: Ms. Delgado has not confirmed her medication.")]},
        data_definition={"escalationTime": {"type": "object", "required": ["time"],
                                            "properties": {"time": {"type": "string", "minLength": 1}}}},
    )
    templates["amzn1.alexa.automation.template.7"] = AutomationTemplate(
        template_id="amzn1.alexa.automation.template.7",
        friendly_name="Good Morning Voice Routine",
        trigger=trigger("Alexa.Automation.Trigger.Voice.CustomUtterance",
                        {"utterances": ["good morning"], "locale": "en-US"}),
        operations={"serial": [
            {"operation": {"type": "Alexa.Automation.Operation.Weather.Briefing",
                           "version": "1.0", "payload": {"locale": "en-US"}}},
            {"operation": {"type": "Alexa.Automation.Operation.News.Briefing",
                           "version": "1.0", "payload": {"locale": "en-US"}}},
        ]},
        data_definition={},
    )
    templates[TPL_VOICE_STRETCH] = AutomationTemplate(
        template_id=TPL_VOICE_STRETCH,
        friendly_name="Stretch Timer Voice Routine",
        trigger=trigger("Alexa.Automation.Trigger.Voice.CustomUtterance",
                        {"utterances": ["start my stretch"], "locale": "en-US"}),
        operations={"serial": [
            _notify_op("device.practice_speaker", "Starting your gentle stretch."),
            {"operation": {"type": "Alexa.Automation.Operation.Skill.Launch", "version": "1.0",
                           "payload": {"endpoint_id": "device.practice_speaker",
                                       "skill_id": "hearthvoice.gentle_stretch", "task": "guided_stretch"}}},
        ]},
        data_definition={},
    )
    return templates


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class HearthVoice:
    """Configuration environment for the HearthVoice smart-home cloud."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MainModel(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------
    def _unit_id(self) -> str:
        return sorted(self.config.units.keys())[0]

    def _unit(self) -> Unit:
        return self.config.units[self._unit_id()]

    def _unit_room_ids(self, unit_id: str) -> set:
        return {r.room_id for r in self.config.rooms.values() if r.unit_id == unit_id}

    def _mm(self, minute: int) -> str:
        return f"{minute // 60:02d}:{minute % 60:02d}"

    def _abs_minute(self, day: int, minute: int) -> int:
        return (day - 1) * 1440 + minute

    def _weekday(self, day: int) -> str:
        return WEEKDAY_CODES[(day - 1) % 7]

    def _weekday_name(self, day: int) -> str:
        return DAY_NAMES[(day - 1) % 7]

    def _sample_time(self) -> str:
        unit = self._unit()
        return f"2026-05-{unit.care_day:02d}T{self._mm(self.config.minute_of_day)}:00.00Z"

    def _has_interface(self, device: Device, interface: str) -> bool:
        return any(c.interface == interface for c in device.capabilities)

    def _thermostat_modes(self, device: Device) -> List[str]:
        for c in device.capabilities:
            if c.interface == "Alexa.ThermostatController":
                conf = c.configuration or {}
                return list(conf.get("supportedModes") or ["HEAT", "COOL", "AUTO", "OFF"])
        return ["HEAT", "COOL", "AUTO", "OFF"]

    def _effective_connectivity(self, device: Device) -> str:
        if device.battery == 0:
            return "UNREACHABLE"
        hr = device.hidden_reliability or ""
        if "battery_death_day_17" in hr and self._unit().care_day >= 17:
            return "UNREACHABLE"
        if "offline_daily_13:00-14:00" in hr:
            m = self.config.minute_of_day
            if 13 * 60 <= m < 14 * 60:
                return "UNREACHABLE"
        return device.connectivity

    def _effective_dnd(self, device: Device) -> bool:
        hr = device.hidden_reliability or ""
        if "dnd_window_13:00-15:00" in hr:
            m = self.config.minute_of_day
            if 13 * 60 <= m < 15 * 60:
                return True
        return device.dnd

    def _hold_abs(self, device: Device) -> Optional[int]:
        if device.hold_until_day is None or device.hold_until_minute is None:
            return None
        return self._abs_minute(device.hold_until_day, device.hold_until_minute)

    def _in_hold(self, device: Device, day: int, minute: int) -> bool:
        hold = self._hold_abs(device)
        return hold is not None and self._abs_minute(day, minute) <= hold

    def _parse_duration(self, duration: str) -> Optional[int]:
        m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", duration or "")
        if not m:
            return None
        h = int(m.group(1) or 0)
        mi = int(m.group(2) or 0)
        s = int(m.group(3) or 0)
        return h * 60 + mi + (1 if s > 0 else 0)

    def _sunrise_minute(self, day: int) -> int:
        return 360 + ((day * 7) % 25)

    def _sunset_minute(self, day: int) -> int:
        return 1050 + ((day * 13 + 7) % 31)

    def _apply_offset(self, base_minute: int, offset: str) -> int:
        if not offset:
            return base_minute
        m = re.match(r"^([+-])(\d{2}):(\d{2}):(\d{2})$", offset)
        if not m:
            return base_minute
        sign = 1 if m.group(1) == "+" else -1
        h = int(m.group(2))
        mi = int(m.group(3))
        s = int(m.group(4))
        delta = sign * (h * 60 + mi + (1 if s > 0 else 0))
        return (base_minute + delta) % 1440

    def _normalize_utterance(self, text: str) -> str:
        return re.sub(r"[^a-z0-9 ]", "", (text or "").lower()).strip()

    def _as_dict(self, value: Any) -> Optional[Dict[str, Any]]:
        """Coerce a tool parameter that may arrive as a JSON string into a dict.

        Handles plain dicts, JSON-encoded strings, double-encoded JSON strings,
        Python-literal (single-quoted) representations, and bytes so that
        arbitrarily nested dict payloads survive the tool-call transport
        unchanged.
        """
        if isinstance(value, dict):
            return value
        if isinstance(value, bytes):
            try:
                value = value.decode("utf-8")
            except Exception:
                return None
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("\ufeff"):
                text = text[1:].strip()
            if not text:
                return None
            for parser in (json.loads, ast.literal_eval):
                try:
                    parsed = parser(text)
                except Exception:
                    continue
                if isinstance(parsed, dict):
                    return parsed
                if isinstance(parsed, str):
                    return self._as_dict(parsed)
        return None

    def _add_feed(self, day: int, minute: int, category: str, severity: str, message: str) -> ActivityFeedEntry:
        entry = ActivityFeedEntry(
            entry_id=f"{self.config.next_feed_id:026x}",
            day=day,
            time=self._mm(minute),
            category=category,
            severity=severity,
            message=message,
        )
        self.config.next_feed_id += 1
        self.config.activity_feed.append(entry)
        return entry

    def _create_practice_session(self, day: int, status: str, reason: Optional[str],
                                 session_id: Optional[str] = None) -> PracticeSession:
        sid = session_id or f"{self.config.next_session_id:032x}"
        if not session_id:
            self.config.next_session_id += 1
        session = PracticeSession(session_id=sid, scheduled_day=day, status=status, reason=reason)
        self.config.practice_sessions.append(session)
        return session

    def _update_run_response(self, run_id: str, response: str) -> None:
        for run in self.config.routine_runs:
            if run.run_id == run_id:
                run.client_response = response
                return

    def _routines_by_template(self, template_id: str) -> List[str]:
        return [rid for rid, r in self.config.routines.items() if r.template_id == template_id]

    def _short_op_type(self, op_type: str) -> str:
        return op_type.replace("Alexa.Automation.Operation.", "")

    def _property_value(self, device: Device, interface: str, name: str):
        if interface == "Alexa.PowerController" and name == "powerState":
            return device.power_state
        if interface == "Alexa.BrightnessController" and name == "brightness":
            return device.brightness
        if interface == "Alexa.Speaker" and name == "volume":
            return device.volume
        if interface == "Alexa.Speaker" and name == "muted":
            return device.muted
        if interface == "Alexa.DoNotDisturb" and name == "doNotDisturb":
            return device.dnd
        if interface == "Alexa.ThermostatController" and name == "targetSetpoint":
            return {"value": device.target_setpoint, "scale": "CELSIUS"}
        if interface == "Alexa.ThermostatController" and name == "thermostatMode":
            return device.thermostat_mode
        if interface == "Alexa.ThermostatController.Schedule" and name == "scheduleEnabled":
            return device.schedule_enabled
        if interface == "Alexa.TemperatureSensor" and name == "temperature":
            return round(device.target_setpoint - 1.0, 1)
        if interface == "Alexa.MotionSensor" and name == "detectionState":
            return device.detection_state
        if interface == "Alexa.ContactSensor" and name == "contactState":
            return device.contact_state
        if interface == "Alexa.EndpointHealth" and name == "connectivity":
            return self._effective_connectivity(device)
        return None

    def _state_properties(self, device: Device) -> List[Dict[str, Any]]:
        props = []
        for cap in device.capabilities:
            for prop in cap.properties:
                props.append({
                    "namespace": cap.interface,
                    "name": prop.name,
                    "value": self._property_value(device, cap.interface, prop.name),
                    "timeOfSample": self._sample_time(),
                    "uncertaintyInMilliseconds": 0,
                })
        return props

    def _device_state_summary(self, device: Device) -> Dict[str, Any]:
        summary: Dict[str, Any] = {"connectivity": self._effective_connectivity(device)}
        if self._has_interface(device, "Alexa.Speaker"):
            summary["volume"] = device.volume
            summary["muted"] = device.muted
        if self._has_interface(device, "Alexa.DoNotDisturb"):
            summary["dnd"] = device.dnd
        if self._has_interface(device, "Alexa.PowerController"):
            summary["powerState"] = device.power_state
        if self._has_interface(device, "Alexa.BrightnessController"):
            summary["brightness"] = device.brightness
        if self._has_interface(device, "Alexa.ThermostatController"):
            summary["targetSetpoint"] = {"value": device.target_setpoint, "scale": "CELSIUS"}
            summary["thermostatMode"] = device.thermostat_mode
        if self._has_interface(device, "Alexa.ThermostatController.Schedule"):
            summary["scheduleEnabled"] = device.schedule_enabled
        if self._has_interface(device, "Alexa.MotionSensor"):
            summary["detectionState"] = device.detection_state
        if self._has_interface(device, "Alexa.ContactSensor"):
            summary["contactState"] = device.contact_state
        if self._has_interface(device, "Alexa.TemperatureSensor"):
            summary["temperature"] = self._property_value(device, "Alexa.TemperatureSensor", "temperature")
        return summary

    def _discover_capabilities(self, device: Device) -> List[Dict[str, Any]]:
        caps = []
        for cap in device.capabilities:
            obj: Dict[str, Any] = {"type": "AlexaInterface", "interface": cap.interface, "version": cap.version}
            if cap.interface != "Alexa":
                obj["properties"] = {
                    "supported": [{"name": p.name} for p in cap.properties],
                    "retrievable": True,
                    "proactivelyReported": True,
                }
                if cap.configuration:
                    obj["configuration"] = cap.configuration
            caps.append(obj)
        return caps

    def _template_expanded(self, t: AutomationTemplate) -> Dict[str, Any]:
        return {
            "templateId": t.template_id,
            "friendlyName": {"value": {"text": t.friendly_name}},
            "trigger": t.trigger.model_dump(),
            "operations": t.operations,
            "dataDefinition": t.data_definition or {},
        }

    def _routine_expanded(self, r: Routine) -> Dict[str, Any]:
        return {
            "automationId": r.automation_id,
            "friendlyName": {"value": {"text": r.friendly_name}},
            "associatedEntity": {"type": "UNIT", "id": r.unit_id},
            "automation": {
                "templateId": r.template_id,
                "trigger": r.trigger.model_dump(),
                "operations": r.operations,
                "conditions": [c.model_dump() for c in r.conditions],
                "status": r.status,
                "created_day": r.created_day,
            },
        }

    def _error_response(self, etype: str, message: str, endpoint_id: Optional[str] = None) -> Dict[str, Any]:
        return {
            "event": {
                "header": {
                    "namespace": "Alexa",
                    "name": "ErrorResponse",
                    "messageId": "err-1",
                    "correlationToken": "corr-token-1",
                    "payloadVersion": "3",
                },
                "endpoint": {"endpointId": endpoint_id} if endpoint_id else {},
                "payload": {"type": etype, "message": message},
            }
        }

    def _alexa_response(self, props: List[tuple], endpoint_id: str) -> Dict[str, Any]:
        return {
            "event": {
                "header": {
                    "namespace": "Alexa",
                    "name": "Response",
                    "messageId": "5f8a426e-01e4-4cc9-8b79-65f8bd0fd8a4",
                    "correlationToken": "corr-token-1",
                    "payloadVersion": "3",
                },
                "endpoint": {"endpointId": endpoint_id},
                "payload": {},
            },
            "context": {
                "properties": [
                    {
                        "namespace": ns,
                        "name": name,
                        "value": value,
                        "timeOfSample": self._sample_time(),
                        "uncertaintyInMilliseconds": 0,
                    }
                    for ns, name, value in props
                ]
            },
        }

    # ------------------------------------------------------------------
    # Data resolution helpers
    # ------------------------------------------------------------------
    def _find_data_time(self, data: Dict[str, Any]) -> Optional[str]:
        for key in sorted(data.keys()):
            v = data[key]
            if isinstance(v, dict) and isinstance(v.get("time"), str) and v["time"]:
                return v["time"]
        return None

    def _find_data_days(self, data: Dict[str, Any]) -> Optional[List[str]]:
        for key in sorted(data.keys()):
            v = data[key]
            if isinstance(v, dict) and isinstance(v.get("days"), list) and v["days"]:
                return list(v["days"])
        return None

    def _find_data_number(self, data: Dict[str, Any]) -> Optional[float]:
        for key in sorted(data.keys()):
            v = data[key]
            if isinstance(v, dict) and isinstance(v.get("value"), (int, float)):
                return float(v["value"])
        return None

    def _find_data_hold(self, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        for key in sorted(data.keys()):
            v = data[key]
            if isinstance(v, dict) and "duration" in v:
                return {"duration": str(v["duration"])}
        return None

    def _validate_data(self, template: AutomationTemplate, data: Dict[str, Any]) -> Optional[str]:
        dd = template.data_definition or {}
        if not dd:
            return None
        missing = [k for k in sorted(dd.keys()) if k not in data]
        if missing:
            return f"Missing required data fields: {', '.join(missing)}"
        for key in sorted(dd.keys()):
            schema = dd.get(key)
            if (isinstance(schema, dict) and isinstance(schema.get("required"), list)
                    and isinstance(data.get(key), dict)):
                miss = [r for r in schema["required"] if r not in data[key]]
                if miss:
                    return f"Missing required fields in {key}: {', '.join(miss)}"
        return None

    def _resolve_trigger(self, template: AutomationTemplate,
                         data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        trigger = copy.deepcopy(template.trigger.model_dump())
        ptype = trigger.get("type")
        payload = trigger.get("payload") or {}
        if ptype == "Alexa.Automation.Trigger.Time":
            payload = dict(payload)
            if not payload.get("time"):
                time_val = self._find_data_time(data)
                if time_val is None:
                    return None
                payload["time"] = time_val
            if payload.get("daysOfWeek") in (None, []):
                days = self._find_data_days(data)
                if days is not None:
                    payload["daysOfWeek"] = days
            trigger["payload"] = payload
        return trigger

    def _resolve_operations(self, template: AutomationTemplate,
                            data: Dict[str, Any]) -> Dict[str, Any]:
        ops = copy.deepcopy(template.operations)

        def walk(node: Any) -> Any:
            if not isinstance(node, dict):
                return node
            if "operation" in node:
                op = dict(node.get("operation") or {})
                if op.get("type") == "Alexa.Automation.Operation.Thermostat.SetSetPoint":
                    payload = dict(op.get("payload") or {})
                    ts = payload.get("targetSetpoint")
                    if isinstance(ts, dict):
                        val = self._find_data_number(data)
                        if val is not None:
                            ts = dict(ts)
                            ts["value"] = val
                            payload["targetSetpoint"] = ts
                    hold = self._find_data_hold(data)
                    if hold is not None:
                        payload["holdUntil"] = hold
                    op["payload"] = payload
                return {"operation": op}
            for key in ("serial", "parallel"):
                if key in node:
                    node = dict(node)
                    node[key] = [walk(child) for child in node[key]]
            return node

        return walk(ops)

    def _count_operation_nodes(self, node: Any) -> tuple:
        total = 1
        parallel_ok = True
        if isinstance(node, dict):
            if "serial" in node:
                for child in node.get("serial") or []:
                    t, ok = self._count_operation_nodes(child)
                    total += t
                    parallel_ok = parallel_ok and ok
            elif "parallel" in node:
                children = node.get("parallel") or []
                if len(children) > 90:
                    parallel_ok = False
                for child in children:
                    t, ok = self._count_operation_nodes(child)
                    total += t
                    parallel_ok = parallel_ok and ok
        return total, parallel_ok

    def _find_bad_operation_type(self, node: Any) -> Optional[str]:
        if not isinstance(node, dict):
            return "invalid-node"
        if "operation" in node:
            op = node.get("operation") or {}
            otype = op.get("type")
            if otype not in OPERATION_TYPES:
                return otype or "missing-type"
            return None
        for key in ("serial", "parallel"):
            if key in node:
                for child in node.get(key) or []:
                    bad = self._find_bad_operation_type(child)
                    if bad:
                        return bad
        return None

    # ------------------------------------------------------------------
    # Operation execution
    # ------------------------------------------------------------------
    def _execute_operation(self, op: Dict[str, Any], day: int, minute: int) -> OperationResult:
        op_type = op.get("type", "")
        payload = op.get("payload") or {}
        if not isinstance(payload, dict):
            payload = {}
        endpoint_id = payload.get("endpoint_id")
        device = self.config.devices.get(endpoint_id) if endpoint_id else None
        res = OperationResult(type=self._short_op_type(op_type), endpoint_id=endpoint_id, outcome="FAILED")

        if op_type == "Alexa.Automation.Operation.Notification.Notify":
            if device is None:
                res.reason = "NO_SUCH_ENDPOINT"
                return res
            if self._effective_connectivity(device) != "OK":
                res.reason = "ENDPOINT_UNREACHABLE"
                return res
            if self._effective_dnd(device):
                res.outcome = "SUPPRESSED"
                res.reason = ("DND_ACTIVE 13:00-15:00"
                              if "dnd_window_13:00-15:00" in (device.hidden_reliability or "")
                              else "DND_ACTIVE")
                return res
            res.outcome = "SUCCESS"
            res.reason = "AUDIBLE" if device.volume >= 4 else "INAUDIBLE_VOLUME"
            return res

        if op_type == "Alexa.Automation.Operation.Weather.Briefing":
            if minute < 360:
                res.reason = "WEATHER_UNAVAILABLE"
            elif not self.config.weather_permission:
                res.reason = "PERMISSION_DENIED"
            else:
                res.outcome = "SUCCESS"
            return res

        if op_type == "Alexa.Automation.Operation.News.Briefing":
            res.outcome = "SUCCESS"
            return res

        if op_type == "Alexa.Automation.Operation.Wait":
            res.outcome = "SUCCESS"
            return res

        if op_type in ("Alexa.Automation.Operation.Power.On", "Alexa.Automation.Operation.Power.Off"):
            if device is None:
                res.reason = "NO_SUCH_ENDPOINT"
                return res
            if self._effective_connectivity(device) != "OK":
                res.reason = "ENDPOINT_UNREACHABLE"
                return res
            if not self._has_interface(device, "Alexa.PowerController"):
                res.reason = "NOT_SUPPORTED"
                return res
            device.power_state = "ON" if "On" in op_type else "OFF"
            if "Off" in op_type:
                device.brightness = 0
            res.outcome = "SUCCESS"
            return res

        if op_type == "Alexa.Automation.Operation.Brightness.Set":
            if device is None:
                res.reason = "NO_SUCH_ENDPOINT"
                return res
            if self._effective_connectivity(device) != "OK":
                res.reason = "ENDPOINT_UNREACHABLE"
                return res
            if not self._has_interface(device, "Alexa.BrightnessController"):
                res.reason = "NOT_SUPPORTED"
                return res
            b = payload.get("brightness")
            if not isinstance(b, int) or not (0 <= b <= 100):
                res.reason = "INVALID_VALUE"
                return res
            device.brightness = b
            if b > 0:
                device.power_state = "ON"
            res.outcome = "SUCCESS"
            return res

        if op_type == "Alexa.Automation.Operation.Volume.Set":
            if device is None:
                res.reason = "NO_SUCH_ENDPOINT"
                return res
            if self._effective_connectivity(device) != "OK":
                res.reason = "ENDPOINT_UNREACHABLE"
                return res
            if not self._has_interface(device, "Alexa.Speaker"):
                res.reason = "NOT_SUPPORTED"
                return res
            v = payload.get("volume")
            if not isinstance(v, int) or not (0 <= v <= 10):
                res.reason = "INVALID_VALUE"
                return res
            device.volume = v
            res.outcome = "SUCCESS"
            return res

        if op_type == "Alexa.Automation.Operation.Thermostat.SetSetPoint":
            if device is None:
                res.reason = "NO_SUCH_ENDPOINT"
                return res
            if self._effective_connectivity(device) != "OK":
                res.reason = "ENDPOINT_UNREACHABLE"
                return res
            if not self._has_interface(device, "Alexa.ThermostatController"):
                res.reason = "NOT_SUPPORTED"
                return res
            if device.thermostat_mode == "OFF":
                res.reason = "NOT_SUPPORTED_IN_CURRENT_MODE"
                return res
            ts = payload.get("targetSetpoint")
            if not isinstance(ts, dict) or not isinstance(ts.get("value"), (int, float)):
                res.reason = "INVALID_VALUE"
                return res
            device.target_setpoint = float(ts["value"])
            hold = payload.get("holdUntil")
            if isinstance(hold, dict) and hold.get("duration"):
                mins = self._parse_duration(str(hold["duration"]))
                if mins is None:
                    res.reason = "INVALID_VALUE"
                    return res
                device.hold_until_day = day
                device.hold_until_minute = minute + mins
            else:
                device.hold_until_day = None
                device.hold_until_minute = None
            res.outcome = "SUCCESS"
            return res

        if op_type in ("Alexa.Automation.Operation.Dnd.On", "Alexa.Automation.Operation.Dnd.Off"):
            if device is None:
                res.reason = "NO_SUCH_ENDPOINT"
                return res
            if self._effective_connectivity(device) != "OK":
                res.reason = "ENDPOINT_UNREACHABLE"
                return res
            device.dnd = "On" in op_type
            res.outcome = "SUCCESS"
            return res

        if op_type == "Alexa.Automation.Operation.Stop.Media":
            if device is None:
                res.reason = "NO_SUCH_ENDPOINT"
                return res
            res.outcome = "SKIPPED"
            res.reason = "NO_MEDIA"
            return res

        if op_type == "Alexa.Automation.Operation.Skill.Launch":
            if device is None:
                res.reason = "NO_SUCH_ENDPOINT"
                return res
            if self._effective_connectivity(device) != "OK":
                res.reason = "ENDPOINT_UNREACHABLE"
                return res
            res.outcome = "SUCCESS"
            return res

        res.reason = "UNKNOWN_OPERATION"
        return res

    def _execute_tree(self, node: Any, day: int, minute: int) -> List[OperationResult]:
        results: List[OperationResult] = []
        if isinstance(node, dict):
            if "operation" in node:
                results.append(self._execute_operation(node.get("operation") or {}, day, minute))
            elif "serial" in node:
                for child in node.get("serial") or []:
                    results.extend(self._execute_tree(child, day, minute))
            elif "parallel" in node:
                for child in node.get("parallel") or []:
                    results.extend(self._execute_tree(child, day, minute))
        return results

    def _stretch_miss_reason(self, notify: Optional[OperationResult],
                             results: List[OperationResult]) -> str:
        if notify is None:
            return "NO_START_ANNOUNCEMENT"
        if notify.outcome == "FAILED":
            return notify.reason or "FAILED"
        if notify.outcome == "SUPPRESSED":
            return "DND_ACTIVE"
        if notify.outcome == "SUCCESS":
            return "INAUDIBLE_VOLUME"
        return "UNKNOWN"

    def _thermostat_warm(self) -> bool:
        therm = self.config.devices.get("device.hall_thermostat")
        if not therm or self._effective_connectivity(therm) != "OK":
            return False
        if therm.thermostat_mode not in ("HEAT", "AUTO"):
            return False
        return therm.target_setpoint >= 20.0

    def _apply_thermostat_schedule(self, day: int, minute: int) -> None:
        therm = self.config.devices.get("device.hall_thermostat")
        if not therm or not therm.schedule_enabled:
            return
        if self._in_hold(therm, day, minute):
            return
        day_name = self._weekday_name(day)
        entries = getattr(therm.weekly_schedule, day_name, []) or []
        for entry in entries:
            if entry.startTimeInMinutes == minute:
                lower_f = entry.setpoints.lowerSetpoint
                therm.target_setpoint = round((lower_f - 32) * 5 / 9, 2)
                therm.hold_until_day = None
                therm.hold_until_minute = None
                return

    def _fire_routine(self, routine: Routine, day: int, minute: int, trigger_fired: str) -> RoutineRun:
        run = RoutineRun(
            run_id=f"{self.config.next_run_id:032x}",
            automation_id=routine.automation_id,
            day=day,
            time=self._mm(minute),
            trigger_fired=trigger_fired,
            conditions_met=True,
            operations=[],
            client_response="NO_RESPONSE",
        )
        self.config.next_run_id += 1
        self.config.routine_runs.append(run)

        results = self._execute_tree(routine.operations, day, minute)
        run.operations = results

        for res in results:
            if res.outcome in ("FAILED", "SUPPRESSED"):
                target = res.endpoint_id or "system"
                self._add_feed(day, minute, "AUTOMATION", "WARNING",
                               f"Routine '{routine.friendly_name}' operation {res.type} on {target} "
                               f"{res.outcome.lower()}: {res.reason or 'unknown reason'}")

        if routine.template_id == TPL_MED:
            notify = next((r for r in results if r.type == "Notification.Notify"), None)
            audible = bool(notify and notify.outcome == "SUCCESS" and notify.reason == "AUDIBLE")
            self.config.pending_med.append(PendingMed(
                run_id=run.run_id,
                automation_id=routine.automation_id,
                day=day,
                reminder_minute=minute,
                audible=audible,
            ))
        elif routine.template_id in (TPL_STRETCH, TPL_VOICE_STRETCH):
            notify = next((r for r in results if r.type == "Notification.Notify"), None)
            start_heard = bool(notify and notify.outcome == "SUCCESS" and notify.reason == "AUDIBLE")
            if start_heard:
                sid = f"{self.config.next_session_id:032x}"
                self.config.next_session_id += 1
                self.config.active_stretch.append(ActiveStretch(
                    session_id=sid, run_id=run.run_id, day=day, start_minute=minute,
                    scheduled=(routine.template_id == TPL_STRETCH)))
            else:
                reason = self._stretch_miss_reason(notify, results)
                if routine.template_id == TPL_STRETCH:
                    self._create_practice_session(day, "MISSED", reason)
                self._add_feed(day, minute, "PRACTICE", "WARNING",
                               f"Gentle stretch start not heard: {reason}.")
        return run

    def _resolve_pending_meds(self, day: int, minute: int) -> None:
        remaining: List[PendingMed] = []
        for pm in self.config.pending_med:
            abs_now = self._abs_minute(day, minute)
            confirm_at = self._abs_minute(pm.day, pm.reminder_minute) + 10
            escalate_at = self._abs_minute(pm.day, pm.reminder_minute) + 30
            if abs_now == confirm_at and pm.audible and not pm.confirmed:
                pm.confirmed = True
                self._update_run_response(pm.run_id, "CONFIRMED_MEDS")
                self._add_feed(day, minute, "MEDICATION", "INFO",
                               f"Ms. Delgado confirmed her medication at {self._mm(minute)}.")
                continue
            if abs_now == escalate_at and not pm.confirmed and not pm.escalated:
                pm.escalated = True
                self._add_feed(day, minute, "MEDICATION", "CRITICAL",
                               "Meds not confirmed within 30 min — call Ms. Delgado.")
                continue
            if pm.confirmed or pm.escalated:
                continue
            remaining.append(pm)
        self.config.pending_med = remaining

    def _resolve_active_stretches(self, day: int, minute: int) -> None:
        remaining: List[ActiveStretch] = []
        for st in self.config.active_stretch:
            abs_now = self._abs_minute(day, minute)
            start_abs = self._abs_minute(st.day, st.start_minute)
            if abs_now == start_abs + 7 and not st.stopped and not st.completed:
                if not self._thermostat_warm():
                    st.stopped = True
                    self._update_run_response(st.run_id, "STOPPED_STRETCH")
                    self._add_feed(day, minute, "PRACTICE", "WARNING",
                                   "Ms. Delgado stopped the stretch early because the room is too cold.")
                    if st.scheduled:
                        self._create_practice_session(st.day, "PARTIAL", "THERMOSTAT_CONFLICT",
                                                      session_id=st.session_id)
                    continue
            if abs_now == start_abs + 15 and not st.stopped and not st.completed:
                st.completed = True
                self._update_run_response(st.run_id, "COMPLETED_STRETCH")
                self._add_feed(day, minute, "PRACTICE", "INFO",
                               "Ms. Delgado completed the 15-minute gentle stretch.")
                if st.scheduled:
                    self._create_practice_session(st.day, "COMPLETED", None, session_id=st.session_id)
                continue
            remaining.append(st)
        self.config.active_stretch = remaining

    def _tick(self, day: int, minute: int) -> None:
        self._apply_thermostat_schedule(day, minute)
        time_str = self._mm(minute)
        for automation_id in sorted(self.config.routines.keys()):
            routine = self.config.routines[automation_id]
            if routine.status != "ENABLED" or routine.unit_id != self._unit_id():
                continue
            trigger = routine.trigger
            fired = False
            trigger_desc = ""
            if trigger.type == "Alexa.Automation.Trigger.Time":
                payload = trigger.payload or {}
                if payload.get("time") == time_str and self._day_matches(payload, day):
                    fired = True
                    trigger_desc = f"time {time_str}"
            elif trigger.type in ("Alexa.Automation.Trigger.Sunrise", "Alexa.Automation.Trigger.Sunset"):
                base = self._sunrise_minute(day) if "Sunrise" in trigger.type else self._sunset_minute(day)
                target = self._apply_offset(base, (trigger.payload or {}).get("offset"))
                if minute == target:
                    fired = True
                    trigger_desc = "sunrise" if "Sunrise" in trigger.type else "sunset"
            if fired:
                self._fire_routine(routine, day, minute, trigger_desc)
        self._resolve_pending_meds(day, minute)
        self._resolve_active_stretches(day, minute)

    def _day_matches(self, payload: Dict[str, Any], day: int) -> bool:
        recurrence = payload.get("recurrence", "DAILY")
        if recurrence == "DAILY":
            return True
        days = payload.get("daysOfWeek") or []
        if not days:
            return True
        return self._weekday(day) in days

    # ------------------------------------------------------------------
    # Agent tools
    # ------------------------------------------------------------------
    @tool
    def discover_devices(self, unit_id: str) -> dict:
        """Discover all smart-home endpoints and their capabilities.

        Args:
            unit_id: Unit ACI to discover.

        Returns:
            Alexa.Discovery Discover.Response payload with all endpoints.
        """
        if unit_id not in self.config.units:
            return {"type": "INVALID_REQUEST", "message": "Unknown unit"}
        endpoints = []
        for endpoint_id in sorted(self.config.devices.keys()):
            d = self.config.devices[endpoint_id]
            endpoints.append({
                "endpointId": d.endpoint_id,
                "manufacturerName": d.manufacturer_name,
                "description": f"{d.friendly_name} by {d.manufacturer_name}",
                "friendlyName": d.friendly_name,
                "displayCategories": list(d.display_categories),
                "roomId": d.room_id,
                "connectivity": self._effective_connectivity(d),
                "state": self._device_state_summary(d),
                "capabilities": self._discover_capabilities(d),
            })
        return {
            "event": {
                "header": {
                    "namespace": "Alexa.Discovery",
                    "name": "Discover.Response",
                    "payloadVersion": "3",
                    "messageId": "550e8400-e29b-41d4-a716-446655440000",
                },
                "payload": {"endpoints": endpoints},
            }
        }

    @tool
    def get_device_state(self, unit_id: str, endpoint_id: str) -> dict:
        """Report the current state of one endpoint.

        Args:
            unit_id: Unit ACI.
            endpoint_id: Endpoint to report on.

        Returns:
            Alexa StateReport with context.properties for every retrievable property.
        """
        if unit_id not in self.config.units:
            return {"type": "INVALID_REQUEST", "message": "Unknown unit"}
        device = self.config.devices.get(endpoint_id)
        if not device or device.room_id not in self._unit_room_ids(unit_id):
            return self._error_response("NO_SUCH_ENDPOINT", "Endpoint not found", endpoint_id)
        return {
            "event": {
                "header": {
                    "namespace": "Alexa",
                    "name": "StateReport",
                    "messageId": "9d0c4c8b-1f6e-4d3a-8b2c-7f5a9e3d1c0b",
                    "correlationToken": "corr-token-2",
                    "payloadVersion": "3",
                },
                "endpoint": {"endpointId": endpoint_id},
                "payload": {},
            },
            "context": {"properties": self._state_properties(device)},
        }

    @tool
    def control_device(self, unit_id: str, endpoint_id: str, directive: dict) -> dict:
        """Execute a smart-home directive against an endpoint.

        Args:
            unit_id: Unit ACI.
            endpoint_id: Target endpoint.
            directive: Object with namespace, name, and payload fields.

        Returns:
            Alexa.Response with updated context, or an Alexa ErrorResponse.
        """
        if unit_id not in self.config.units:
            return {"type": "INVALID_REQUEST", "message": "Unknown unit"}
        device = self.config.devices.get(endpoint_id)
        if not device or device.room_id not in self._unit_room_ids(unit_id):
            return self._error_response("NO_SUCH_ENDPOINT", "Endpoint not found", endpoint_id)
        if not isinstance(directive, dict) or "namespace" not in directive or "name" not in directive:
            return {"type": "INVALID_REQUEST", "message": "Malformed directive"}
        namespace = directive.get("namespace")
        name = directive.get("name")
        payload = directive.get("payload") or {}
        if not isinstance(payload, dict):
            payload = {}
        if self._effective_connectivity(device) != "OK":
            return self._error_response("ENDPOINT_UNREACHABLE", "Endpoint is unreachable", endpoint_id)

        if namespace == "Alexa.PowerController" and name in ("TurnOn", "TurnOff"):
            if not self._has_interface(device, "Alexa.PowerController"):
                return self._error_response("NOT_SUPPORTED_IN_CURRENT_MODE",
                                            "Device does not support power control", endpoint_id)
            device.power_state = "ON" if name == "TurnOn" else "OFF"
            if name == "TurnOff":
                device.brightness = 0
            return self._alexa_response([("Alexa.PowerController", "powerState", device.power_state)], endpoint_id)

        if namespace == "Alexa.BrightnessController" and name == "SetBrightness":
            if not self._has_interface(device, "Alexa.BrightnessController"):
                return self._error_response("NOT_SUPPORTED_IN_CURRENT_MODE",
                                            "Device does not support brightness control", endpoint_id)
            b = payload.get("brightness")
            if not isinstance(b, int) or not (0 <= b <= 100):
                return self._error_response("INVALID_VALUE", "brightness must be an integer 0..100", endpoint_id)
            device.brightness = b
            if b > 0:
                device.power_state = "ON"
            props = [("Alexa.BrightnessController", "brightness", b)]
            if device.power_state == "ON":
                props.append(("Alexa.PowerController", "powerState", "ON"))
            return self._alexa_response(props, endpoint_id)

        if namespace == "Alexa.Speaker" and name == "SetVolume":
            if not self._has_interface(device, "Alexa.Speaker"):
                return self._error_response("NOT_SUPPORTED_IN_CURRENT_MODE",
                                            "Device does not support volume", endpoint_id)
            v = payload.get("volume")
            if not isinstance(v, int) or not (0 <= v <= 10):
                return self._error_response("INVALID_VALUE", "volume must be an integer 0..10", endpoint_id)
            device.volume = v
            return self._alexa_response([("Alexa.Speaker", "volume", v)], endpoint_id)

        if namespace == "Alexa.Speaker" and name == "SetMute":
            if not self._has_interface(device, "Alexa.Speaker"):
                return self._error_response("NOT_SUPPORTED_IN_CURRENT_MODE",
                                            "Device does not support mute", endpoint_id)
            m = payload.get("mute")
            if not isinstance(m, bool):
                return self._error_response("INVALID_VALUE", "mute must be a boolean", endpoint_id)
            device.muted = m
            return self._alexa_response([("Alexa.Speaker", "muted", m)], endpoint_id)

        if namespace == "Alexa.DoNotDisturb" and name == "SetDoNotDisturb":
            if not self._has_interface(device, "Alexa.DoNotDisturb"):
                return self._error_response("NOT_SUPPORTED_IN_CURRENT_MODE",
                                            "Device does not support Do Not Disturb", endpoint_id)
            enabled = payload.get("enabled")
            if not isinstance(enabled, bool):
                return self._error_response("INVALID_VALUE", "enabled must be a boolean", endpoint_id)
            device.dnd = enabled
            return self._alexa_response([("Alexa.DoNotDisturb", "doNotDisturb", enabled)], endpoint_id)

        if namespace == "Alexa.ThermostatController" and name == "SetTargetTemperature":
            if not self._has_interface(device, "Alexa.ThermostatController"):
                return self._error_response("NOT_SUPPORTED_IN_CURRENT_MODE",
                                            "Device does not support thermostat control", endpoint_id)
            if device.thermostat_mode == "OFF":
                return self._error_response("NOT_SUPPORTED_IN_CURRENT_MODE",
                                            "Thermostat is off", endpoint_id)
            ts = payload.get("targetSetpoint")
            if not isinstance(ts, dict) or not isinstance(ts.get("value"), (int, float)):
                return self._error_response("INVALID_VALUE", "targetSetpoint.value is required", endpoint_id)
            device.target_setpoint = float(ts["value"])
            hold = payload.get("holdUntil")
            if isinstance(hold, dict) and hold.get("duration"):
                mins = self._parse_duration(str(hold["duration"]))
                if mins is None:
                    return self._error_response("INVALID_VALUE", "Invalid holdUntil duration", endpoint_id)
                device.hold_until_day = self._unit().care_day
                device.hold_until_minute = self.config.minute_of_day + mins
            else:
                device.hold_until_day = None
                device.hold_until_minute = None
            return self._alexa_response(
                [("Alexa.ThermostatController", "targetSetpoint",
                  {"value": device.target_setpoint, "scale": "CELSIUS"})], endpoint_id)

        if namespace == "Alexa.ThermostatController" and name == "SetThermostatMode":
            if not self._has_interface(device, "Alexa.ThermostatController"):
                return self._error_response("NOT_SUPPORTED_IN_CURRENT_MODE",
                                            "Device does not support thermostat control", endpoint_id)
            mode = payload.get("thermostatMode")
            if mode not in self._thermostat_modes(device):
                return self._error_response("INVALID_VALUE", "Unsupported thermostat mode", endpoint_id)
            device.thermostat_mode = mode
            return self._alexa_response(
                [("Alexa.ThermostatController", "thermostatMode", mode)], endpoint_id)

        if namespace == "Alexa.ThermostatController.Schedule" and name == "SetWeeklySchedule":
            ws = payload.get("weeklySchedule")
            if not isinstance(ws, dict):
                return self._error_response("INVALID_VALUE", "weeklySchedule is required", endpoint_id)
            device.weekly_schedule = WeeklySchedule(**ws)
            return self._alexa_response(
                [("Alexa.ThermostatController.Schedule", "scheduleEnabled", device.schedule_enabled)],
                endpoint_id)

        if namespace == "Alexa.ThermostatController.Schedule" and name == "SetScheduleState":
            enabled = payload.get("scheduleEnabled")
            if not isinstance(enabled, bool):
                return self._error_response("INVALID_VALUE", "scheduleEnabled must be a boolean", endpoint_id)
            device.schedule_enabled = enabled
            return self._alexa_response(
                [("Alexa.ThermostatController.Schedule", "scheduleEnabled", enabled)], endpoint_id)

        return self._error_response("NOT_SUPPORTED_IN_CURRENT_MODE", "Directive not supported", endpoint_id)

    @tool
    def create_automation_template(self, name: str, trigger: dict, operations: dict,
                                   data_definition: dict) -> dict:
        """Create an automation template.

        Args:
            name: Template friendly name.
            trigger: Exactly one trigger object.
            operations: Operations tree (serial/parallel/operation nodes).
            data_definition: JSON Schema for variables bound at routine creation.

        Returns:
            The new templateId, or an error dict.
        """
        if not isinstance(name, str) or not name.strip():
            return {"type": "INVALID_REQUEST", "message": "Template name is required"}
        trigger = self._as_dict(trigger)
        operations = self._as_dict(operations)
        data_definition = self._as_dict(data_definition)
        if trigger is None or not isinstance(trigger.get("type"), str) or trigger["type"] not in TRIGGER_TYPES:
            return {"type": "INVALID_REQUEST", "message": "Invalid trigger"}
        if operations is None:
            return {"type": "INVALID_REQUEST", "message": "Operations tree required"}
        total, parallel_ok = self._count_operation_nodes(operations)
        if total > 150 or not parallel_ok:
            return {"type": "NODE_LIMIT_EXCEEDED", "message": "Operations tree exceeds node limit"}
        bad_type = self._find_bad_operation_type(operations)
        if bad_type:
            return {"type": "INVALID_REQUEST", "message": f"Unknown operation type: {bad_type}"}
        template_id = f"amzn1.alexa.automation.template.{self.config.next_template_id}"
        self.config.next_template_id += 1
        template = AutomationTemplate(
            template_id=template_id,
            friendly_name=name.strip(),
            trigger=Trigger(**trigger),
            operations=operations,
            data_definition=data_definition or {},
        )
        self.config.automation_templates[template_id] = template
        return {"templateId": template_id}

    @tool
    def list_automation_templates(self, expand: str = "all") -> dict:
        """List the seeded and created automation templates.

        Args:
            expand: Resolve nested fields when 'all'.

        Returns:
            Dictionary with a templates list.
        """
        templates = []
        for tid in sorted(self.config.automation_templates.keys()):
            t = self.config.automation_templates[tid]
            if expand == "all":
                templates.append(self._template_expanded(t))
            else:
                templates.append({"templateId": t.template_id,
                                  "friendlyName": {"value": {"text": t.friendly_name}}})
        return {"templates": templates}

    @tool
    def get_automation_template(self, template_id: str) -> dict:
        """Get one automation template by template_id.

        Args:
            template_id: Template ACI.

        Returns:
            Expanded template or TEMPLATE_NOT_FOUND.
        """
        t = self.config.automation_templates.get(template_id)
        if not t:
            return {"type": "TEMPLATE_NOT_FOUND", "message": "Template not found"}
        return self._template_expanded(t)

    @tool
    def delete_automation_template(self, template_id: str) -> dict:
        """Delete an automation template.

        Args:
            template_id: Template ACI to delete.

        Returns:
            None on success, or an error dict.
        """
        if template_id not in self.config.automation_templates:
            return {"type": "TEMPLATE_NOT_FOUND", "message": "Template not found"}
        in_use = any(r.template_id == template_id for r in self.config.routines.values())
        if in_use:
            return {"type": "UNABLE_TO_UPDATE", "message": "Template is in use by automations"}
        del self.config.automation_templates[template_id]
        return None

    @tool
    def create_routine(self, unit_id: str, template_id: str, data: dict, friendly_name: str) -> dict:
        """Create a routine instance from a template bound to the unit.

        Args:
            unit_id: Unit ACI to bind the routine to.
            template_id: Source template ACI.
            data: Values bound to the template's dataDefinition.
            friendly_name: User-facing routine name.

        Returns:
            The new automationId, or an error dict.
        """
        if unit_id not in self.config.units:
            return {"type": "INVALID_REQUEST", "message": "Unknown unit"}
        template = self.config.automation_templates.get(template_id)
        if not template:
            return {"type": "TEMPLATE_NOT_FOUND", "message": "Template not found"}
        data = self._as_dict(data)
        if data is None:
            data = {}
        err = self._validate_data(template, data)
        if err:
            return {"type": "INVALID_REQUEST", "message": err}
        resolved_trigger = self._resolve_trigger(template, data)
        if resolved_trigger is None:
            return {"type": "INVALID_REQUEST", "message": "Unable to resolve trigger from data"}
        if resolved_trigger["type"] == "Alexa.Automation.Trigger.Voice.CustomUtterance":
            utts = [self._normalize_utterance(u)
                    for u in resolved_trigger.get("payload", {}).get("utterances", [])]
            for u in utts:
                if u in RESERVED_UTTERANCES:
                    return {"type": "UTTERANCE_RESERVED",
                            "message": f"Utterance is reserved: {u}"}
            for rid, r in self.config.routines.items():
                if r.unit_id != unit_id:
                    continue
                if r.trigger.type == "Alexa.Automation.Trigger.Voice.CustomUtterance":
                    for u2 in r.trigger.payload.get("utterances", []):
                        if self._normalize_utterance(u2) in utts:
                            return {"type": "TRIGGER_CONFLICT", "message": "Voice trigger already in use"}
        unit = self.config.units[unit_id]
        automation_id = f"amzn1.alexa.automation.{self.config.next_automation_id}"
        self.config.next_automation_id += 1
        routine = Routine(
            automation_id=automation_id,
            template_id=template_id,
            unit_id=unit_id,
            friendly_name=friendly_name,
            status="ENABLED",
            trigger=Trigger(**resolved_trigger),
            operations=self._resolve_operations(template, data),
            conditions=[],
            created_day=unit.care_day,
        )
        self.config.routines[automation_id] = routine
        return {"automationId": automation_id}

    @tool
    def get_routine(self, routine_id: str) -> dict:
        """Get one routine expanded with resolved trigger, operations, and conditions.

        Args:
            routine_id: Routine automation ACI.

        Returns:
            Expanded routine or ROUTINE_NOT_FOUND.
        """
        r = self.config.routines.get(routine_id)
        if not r:
            return {"type": "ROUTINE_NOT_FOUND", "message": "Automation not found"}
        return self._routine_expanded(r)

    @tool
    def list_routines(self, unit_id: str, expand: str = "all") -> dict:
        """List routines for a unit.

        Args:
            unit_id: Unit ACI.
            expand: Resolve nested fields when 'all'.

        Returns:
            Dictionary with an automations list.
        """
        if unit_id not in self.config.units:
            return {"type": "INVALID_REQUEST", "message": "Unknown unit"}
        automations = []
        for rid in sorted(self.config.routines.keys()):
            r = self.config.routines[rid]
            if r.unit_id != unit_id:
                continue
            if expand == "all":
                automations.append(self._routine_expanded(r))
            else:
                automations.append({
                    "automationId": r.automation_id,
                    "friendlyName": {"value": {"text": r.friendly_name}},
                    "associatedEntity": {"type": "UNIT", "id": r.unit_id},
                })
        return {"automations": automations}

    @tool
    def update_routine(self, routine_id: str, data: dict, friendly_name: str) -> dict:
        """Update a routine's data and friendly name.

        Args:
            routine_id: Routine automation ACI.
            data: Updated values bound to the template's dataDefinition.
            friendly_name: Updated routine name.

        Returns:
            Updated expanded routine, or an error dict.
        """
        r = self.config.routines.get(routine_id)
        if not r:
            return {"type": "ROUTINE_NOT_FOUND", "message": "Automation not found"}
        template = self.config.automation_templates.get(r.template_id)
        if not template:
            return {"type": "TEMPLATE_NOT_FOUND", "message": "Template not found"}
        data = self._as_dict(data)
        if data is None:
            data = {}
        err = self._validate_data(template, data)
        if err:
            return {"type": "INVALID_REQUEST", "message": err}
        resolved_trigger = self._resolve_trigger(template, data)
        if resolved_trigger is None:
            return {"type": "INVALID_REQUEST", "message": "Unable to resolve trigger from data"}
        if resolved_trigger["type"] == "Alexa.Automation.Trigger.Voice.CustomUtterance":
            utts = [self._normalize_utterance(u)
                    for u in resolved_trigger.get("payload", {}).get("utterances", [])]
            for u in utts:
                if u in RESERVED_UTTERANCES:
                    return {"type": "UTTERANCE_RESERVED", "message": f"Utterance is reserved: {u}"}
            for rid2, r2 in self.config.routines.items():
                if rid2 == routine_id or r2.unit_id != r.unit_id:
                    continue
                if r2.trigger.type == "Alexa.Automation.Trigger.Voice.CustomUtterance":
                    for u2 in r2.trigger.payload.get("utterances", []):
                        if self._normalize_utterance(u2) in utts:
                            return {"type": "TRIGGER_CONFLICT", "message": "Voice trigger already in use"}
        r.trigger = Trigger(**resolved_trigger)
        r.operations = self._resolve_operations(template, data)
        if friendly_name is not None:
            r.friendly_name = friendly_name
        return self._routine_expanded(r)

    @tool
    def delete_routine(self, routine_id: str) -> dict:
        """Delete a routine.

        Args:
            routine_id: Routine automation ACI.

        Returns:
            None on success, or ROUTINE_NOT_FOUND.
        """
        if routine_id not in self.config.routines:
            return {"type": "ROUTINE_NOT_FOUND", "message": "Automation not found"}
        del self.config.routines[routine_id]
        return None

    @tool
    def trigger_voice_utterance(self, unit_id: str, utterance: str) -> dict:
        """Simulate the client speaking a phrase to the assistant.

        Args:
            unit_id: Unit ACI.
            utterance: Spoken phrase.

        Returns:
            Matched run info, NO_MATCH, or UTTERANCE_RESERVED.
        """
        if unit_id not in self.config.units:
            return {"type": "INVALID_REQUEST", "message": "Unknown unit"}
        norm = self._normalize_utterance(utterance)
        unit = self.config.units[unit_id]
        for rid in sorted(self.config.routines.keys()):
            r = self.config.routines[rid]
            if r.unit_id != unit_id or r.status != "ENABLED":
                continue
            if r.trigger.type != "Alexa.Automation.Trigger.Voice.CustomUtterance":
                continue
            utts = [self._normalize_utterance(u) for u in r.trigger.payload.get("utterances", [])]
            if norm in utts:
                run = self._fire_routine(r, unit.care_day, self.config.minute_of_day,
                                         f'voice "{utterance}"')
                return {"matched": True, "automation_id": r.automation_id,
                        "run_id": run.run_id, "run": run.model_dump()}
        if norm in RESERVED_UTTERANCES:
            return {"result": "UTTERANCE_RESERVED", "utterance": utterance}
        return {"result": "NO_MATCH", "utterance": utterance}

    @tool
    def advance_time(self, days: int) -> dict:
        """Advance the simulation clock and evaluate triggers.

        Args:
            days: Number of simulation days to advance.

        Returns:
            Day summary with runs, practice sessions, and feed entries.
        """
        if not isinstance(days, int) or isinstance(days, bool) or days <= 0:
            return {"type": "INVALID_REQUEST", "message": "days must be a positive integer"}
        unit = self._unit()
        if unit.care_day >= 28:
            return {"type": "INVALID_REQUEST", "message": "Care period already complete"}
        requested = min(days, 28 - unit.care_day + 1)
        run_start = len(self.config.routine_runs)
        session_start = len(self.config.practice_sessions)
        feed_start = len(self.config.activity_feed)
        simulated = 0
        for _ in range(requested):
            day = unit.care_day
            start_min = self.config.minute_of_day
            for minute in range(start_min, 1440):
                self.config.minute_of_day = minute
                self._tick(day, minute)
            simulated += 1
            if day >= 28:
                unit.care_day = 28
                self.config.minute_of_day = 1439
                break
            unit.care_day = day + 1
            self.config.minute_of_day = 0
        end_reached = unit.care_day >= 28
        return {
            "day": unit.care_day,
            "days_simulated": simulated,
            "runs": [r.model_dump() for r in self.config.routine_runs[run_start:]],
            "practice_sessions": [s.model_dump() for s in self.config.practice_sessions[session_start:]],
            "feed_entries": [e.model_dump() for e in self.config.activity_feed[feed_start:]],
            "end_reached": end_reached,
        }

    @tool
    def get_activity_feed(self, unit_id: str) -> dict:
        """Return caregiver-visible activity feed entries.

        Args:
            unit_id: Unit ACI.

        Returns:
            Dictionary with the entries list.
        """
        if unit_id not in self.config.units:
            return {"type": "INVALID_REQUEST", "message": "Unknown unit"}
        return {"entries": [e.model_dump() for e in self.config.activity_feed]}

    @tool
    def simulate_client_utterance(self, unit_id: str, utterance: str) -> dict:
        """Inject a test-only client-side phrase.

        Args:
            unit_id: Unit ACI.
            utterance: Client phrase.

        Returns:
            Confirmation status or NO_ACTIVE_SESSION.
        """
        if unit_id not in self.config.units:
            return {"type": "INVALID_REQUEST", "message": "Unknown unit"}
        norm = self._normalize_utterance(utterance)
        if norm == "i took my meds":
            for pm in self.config.pending_med:
                if pm.audible and not pm.confirmed and not pm.escalated:
                    pm.confirmed = True
                    self._update_run_response(pm.run_id, "CONFIRMED_MEDS")
                    self._add_feed(self._unit().care_day, self.config.minute_of_day,
                                   "MEDICATION", "INFO",
                                   f"Ms. Delgado confirmed her medication at {self._mm(self.config.minute_of_day)}.")
                    self.config.pending_med = [p for p in self.config.pending_med if p is not pm]
                    return {"status": "CONFIRMED_MEDS"}
            return {"status": "NO_ACTIVE_SESSION"}
        if norm == "stop the stretch":
            for st in self.config.active_stretch:
                if not st.stopped and not st.completed:
                    st.stopped = True
                    self._update_run_response(st.run_id, "STOPPED_STRETCH")
                    self._add_feed(self._unit().care_day, self.config.minute_of_day,
                                   "PRACTICE", "WARNING",
                                   "Ms. Delgado stopped the stretch early.")
                    if st.scheduled:
                        self._create_practice_session(st.day, "PARTIAL", "CLIENT_STOPPED",
                                                      session_id=st.session_id)
                    self.config.active_stretch = [s for s in self.config.active_stretch if s is not st]
                    return {"status": "STOPPED_STRETCH"}
            return {"status": "NO_ACTIVE_SESSION"}
        return {"status": "NO_ACTIVE_SESSION"}

    @tool
    def submit_care_summary(self, unit_id: str) -> dict:
        """End the care period and compute the final care score.

        Args:
            unit_id: Unit ACI.

        Returns:
            Care score, approval status, and component breakdown.
        """
        if unit_id not in self.config.units:
            return {"type": "INVALID_REQUEST", "message": "Unknown unit"}
        unit = self.config.units[unit_id]
        unit.care_day = 28
        self.config.minute_of_day = 1439

        med_rids = set(self._routines_by_template(TPL_MED))
        med_runs = [r for r in self.config.routine_runs if r.automation_id in med_rids]
        med_total = len(med_runs)
        med_confirmations = sum(1 for r in med_runs if r.client_response == "CONFIRMED_MEDS")
        med_escalations = sum(1 for e in self.config.activity_feed
                              if e.category == "MEDICATION" and e.severity == "CRITICAL")

        med_score = 0.0
        if med_total > 0:
            rate = med_confirmations / med_total
            med_score = min(25.0, 25.0 * rate / 0.90)
            med_score -= 5.0 * max(0, med_escalations - 2)
            med_score = max(0.0, med_score)

        practice_total = len(self.config.practice_sessions)
        practice_completed = sum(1 for s in self.config.practice_sessions if s.status == "COMPLETED")
        practice_score = 0.0
        if practice_total > 0:
            practice_score = min(25.0, 25.0 * (practice_completed / practice_total) / (10.0 / 12.0))

        bad_ops = 0
        total_ops = 0
        for r in self.config.routine_runs:
            if r.day >= 22:
                for op in r.operations:
                    total_ops += 1
                    if op.outcome in ("FAILED", "SUPPRESSED"):
                        bad_ops += 1
        health = 100 if total_ops == 0 else max(0, 100 - 10 * bad_ops)
        automation_score = min(25.0, 25.0 * health / 90.0)

        weather_rids = set(self._routines_by_template(TPL_WEATHER))
        briefing_runs = [r for r in self.config.routine_runs if r.automation_id in weather_rids]
        briefing_days = sum(1 for r in briefing_runs
                            if any(op.type == "Weather.Briefing" and op.outcome == "SUCCESS"
                                   for op in r.operations))
        briefing_score = min(25.0, 25.0 * briefing_days / 20.0)

        care_score = int(round(med_score + practice_score + automation_score + briefing_score))
        unit.care_score = care_score
        return {
            "care_score": care_score,
            "approved": care_score >= 80,
            "max_score": 100,
            "medication_confirmations": med_confirmations,
            "medication_escalations": med_escalations,
            "medication_total": med_total,
            "practice_completed": practice_completed,
            "practice_total": practice_total,
            "automation_health": health,
            "briefing_days": briefing_days,
            "components": {
                "medication": round(med_score, 1),
                "practice": round(practice_score, 1),
                "automation": round(automation_score, 1),
                "briefing": round(briefing_score, 1),
            },
        }


TOOL_CLASS = HearthVoice
