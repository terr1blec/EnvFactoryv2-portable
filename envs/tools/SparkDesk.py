"""SparkDesk — a senior STEM circuit-building workshop facilitation environment.

The agent plays the facilitator of a two-session, 180-minute "Light Up Your
Life" electronics workshop for six older adults, each building a Blink-an-LED
circuit. The facilitator tracks per-participant build progress (Arduino IoT
Cloud style), answers SparkFun troubleshooting questions, assists participants,
runs Typeform-style feedback polls, manages shared component inventory and
attention, and wins only if all six builds are verified and average feedback
satisfaction is at least 4.0 within 36 five-minute ticks.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference data (fixed by the brief; fully deterministic)
# ---------------------------------------------------------------------------

_ROSTER = [
    {"pid": "prt_001", "first": "Margaret", "last": "Chen", "email": "margaret.chen@example.com", "pronoun": "She", "possessive": "Her", "exp": 1, "dex": 3, "vis": 4, "conf": 4, "stam": 3, "fat": 0.03, "style": "visual", "answer": "A little — I did crafts with circuits once"},
    {"pid": "prt_002", "first": "Robert", "last": "Alvarez", "email": "robert.alvarez@example.com", "pronoun": "He", "possessive": "His", "exp": 3, "dex": 4, "vis": 3, "conf": 5, "stam": 4, "fat": 0.02, "style": "hands_on", "answer": "I've built radios as a hobby"},
    {"pid": "prt_003", "first": "Evelyn", "last": "Brooks", "email": "evelyn.brooks@example.com", "pronoun": "She", "possessive": "Her", "exp": 0, "dex": 2, "vis": 3, "conf": 3, "stam": 2, "fat": 0.05, "style": "verbal", "answer": "None — this is my first time"},
    {"pid": "prt_004", "first": "James", "last": "Okafor", "email": "james.okafor@example.com", "pronoun": "He", "possessive": "His", "exp": 0, "dex": 4, "vis": 2, "conf": 3, "stam": 4, "fat": 0.03, "style": "verbal", "answer": "None — I've never done this"},
    {"pid": "prt_005", "first": "Doris", "last": "Whitfield", "email": "doris.whitfield@example.com", "pronoun": "She", "possessive": "Her", "exp": 1, "dex": 2, "vis": 4, "conf": 4, "stam": 3, "fat": 0.04, "style": "hands_on", "answer": "A little — I've done crafts"},
    {"pid": "prt_006", "first": "Frank", "last": "Delgado", "email": "frank.delgado@example.com", "pronoun": "He", "possessive": "His", "exp": 1, "dex": 3, "vis": 3, "conf": 2, "stam": 5, "fat": 0.02, "style": "visual", "answer": "A little — I used to fix farm equipment"},
]

_STEPS = [
    {"step_id": "stp_baseplate", "name": "Assemble baseplate & mount RedBoard", "parts": "baseplate, breadboard, RedBoard, screwdriver", "base_rate": 0.40, "questions": [], "property_name": "baseplate_assembled"},
    {"step_id": "stp_connect_usb", "name": "Connect microcontroller to computer", "parts": "USB cable", "base_rate": 0.40, "questions": [], "property_name": "usb_connected"},
    {"step_id": "stp_bend_legs", "name": "Bend 330Ω resistor legs 90°", "parts": "330Ω resistor", "base_rate": 0.35, "questions": ["q_bend_legs"], "property_name": "legs_bent"},
    {"step_id": "stp_insert_led", "name": "Insert LED at A1(−)/A2(+) with correct polarity", "parts": "LED", "base_rate": 0.30, "questions": ["q_which_leg_positive", "q_breadboard_rows"], "property_name": "led_inserted"},
    {"step_id": "stp_insert_resistor", "name": "Insert 330Ω resistor E2→F2", "parts": "330Ω resistor", "base_rate": 0.30, "questions": ["q_which_resistor", "q_what_is_resistor_for"], "property_name": "resistor_inserted"},
    {"step_id": "stp_connect_jumpers", "name": "Jumper GND→E1 and D13→J2", "parts": "2 jumper wires", "base_rate": 0.35, "questions": ["q_still_not_working"], "property_name": "wires_connected"},
    {"step_id": "stp_upload_sketch", "name": "Open SIK Blink code, select board/port, upload", "parts": "RedBoard, USB", "base_rate": 0.25, "questions": ["q_upload_error", "q_upload_error_2", "q_serial_port"], "property_name": "sketch_uploaded"},
    {"step_id": "stp_verify_blink", "name": "Confirm LED blinks 2s on/2s off", "parts": "—", "base_rate": 0.25, "questions": ["q_led_wont_turn_on", "q_onboard_led", "q_code_delay"], "property_name": "blink_verified"},
]

_BANK = [
    {"question_id": "q_upload_error", "step_id": "stp_upload_sketch", "type": "troubleshooting", "body": "I get an error when uploading my code", "tokens": ["board", "Arduino/Genuino Uno"], "hint": "Check Tools > Board is set to Arduino/Genuino Uno."},
    {"question_id": "q_upload_error_2", "step_id": "stp_upload_sketch", "type": "troubleshooting", "body": "I still get an error when uploading my code", "tokens": ["serial port"], "hint": "Make sure the right Serial Port is selected in Tools > Port."},
    {"question_id": "q_serial_port", "step_id": "stp_upload_sketch", "type": "troubleshooting", "body": "Which Serial Port is the right one?", "tokens": ["unplug", "disappeared"], "hint": "The port disappears when the board is unplugged."},
    {"question_id": "q_led_wont_turn_on", "step_id": "stp_verify_blink", "type": "troubleshooting", "body": "My code uploads, but my LED won't turn on", "tokens": ["180", "turn", "direction"], "hint": "LEDs only work in one direction — try turning it 180 degrees."},
    {"question_id": "q_still_not_working", "step_id": "stp_connect_jumpers", "type": "troubleshooting", "body": "Still not working?", "tokens": ["jumper wire", "replace"], "hint": "Jumper wires can go bad; try replacing one."},
    {"question_id": "q_which_resistor", "step_id": "stp_insert_resistor", "type": "parts", "body": "Which one is the 330 ohm resistor?", "tokens": ["orange, orange, brown"], "hint": "The 330Ω resistor has orange, orange, brown bands."},
    {"question_id": "q_which_leg_positive", "step_id": "stp_insert_led", "type": "parts", "body": "How do I know which LED leg is positive?", "tokens": ["long leg", "anode"], "hint": "The long leg is positive (anode)."},
    {"question_id": "q_what_is_resistor_for", "step_id": "stp_insert_resistor", "type": "concept", "body": "What does the resistor do?", "tokens": ["limit", "current", "burn"], "hint": "It limits current so the LED doesn't burn out."},
    {"question_id": "q_bend_legs", "step_id": "stp_bend_legs", "type": "concept", "body": "How do I bend the resistor legs?", "tokens": ["90"], "hint": "Bend each leg 90 degrees."},
    {"question_id": "q_breadboard_rows", "step_id": "stp_insert_led", "type": "concept", "body": "How does the breadboard connect things?", "tokens": ["row", "five", "horizontal"], "hint": "Each row of five holes is connected horizontally."},
    {"question_id": "q_code_delay", "step_id": "stp_verify_blink", "type": "concept", "body": "What does the delay(2000) do?", "tokens": ["wait", "two seconds"], "hint": "It waits 2000 ms (two seconds)."},
    {"question_id": "q_onboard_led", "step_id": "stp_verify_blink", "type": "concept", "body": "Why is there a second blinking LED?", "tokens": ["onboard", "pin 13"], "hint": "The onboard LED is on pin 13, same as the circuit."},
]

_INVENTORY = [
    {"item_id": "inv_redboard", "name": "RedBoard Qwiic", "category": "component", "stock": 6, "cost": 24.95},
    {"item_id": "inv_breadboard", "name": "Solderless Breadboard", "category": "component", "stock": 6, "cost": 4.95},
    {"item_id": "inv_baseplate", "name": "Arduino & Breadboard Holder", "category": "component", "stock": 6, "cost": 3.95},
    {"item_id": "inv_usb_cable", "name": "6' USB Micro-B Cable", "category": "component", "stock": 6, "cost": 4.95},
    {"item_id": "inv_resistor_330", "name": "330Ω Resistor (orange, orange, brown)", "category": "component", "stock": 12, "cost": 0.05},
    {"item_id": "inv_resistor_10k", "name": "10KΩ Resistor", "category": "component", "stock": 12, "cost": 0.05},
    {"item_id": "inv_led_red", "name": "Red LED", "category": "component", "stock": 9, "cost": 0.20},
    {"item_id": "inv_led_blue", "name": "Blue LED", "category": "component", "stock": 3, "cost": 0.20},
    {"item_id": "inv_led_yellow", "name": "Yellow LED", "category": "component", "stock": 3, "cost": 0.20},
    {"item_id": "inv_led_green", "name": "Green LED", "category": "component", "stock": 3, "cost": 0.20},
    {"item_id": "inv_jumper_wire", "name": "Jumper Wire (4\" M/M)", "category": "consumable", "stock": 18, "cost": 0.10},
    {"item_id": "inv_battery_holder", "name": "AA Battery Holder", "category": "component", "stock": 6, "cost": 2.95},
    {"item_id": "inv_screwdriver", "name": "Mini Screwdriver", "category": "tool", "stock": 6, "cost": 3.95},
]

_GUIDE = [
    {"step_id": "stp_upload_sketch", "problem": "I get an error when uploading my code", "solution": "The most likely cause is that you have the wrong board selected in the Arduino IDE. Make sure you have selected Tools > Board > Arduino/Genuino Uno."},
    {"step_id": "stp_verify_blink", "problem": "My code uploads, but my LED won't turn on", "solution": "LEDs will only work in one direction. Try taking it out of your breadboard, turning it 180 degrees, and reinserting it."},
    {"step_id": "stp_connect_jumpers", "problem": "Still not working?", "solution": "Jumper wires unfortunately can go \"bad\" from getting bent too much... try replacing one or more of the jumper wires for the component that is not working."},
]


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class ParticipantProfile(BaseModel):
    """Visible Eventbrite attendee profile."""
    first_name: str = Field(..., description="Attendee first name.")
    last_name: str = Field(..., description="Attendee last name.")
    email: str = Field(..., description="Attendee email address.")
    name: str = Field(..., description="Full display name.")


class RegistrationAnswer(BaseModel):
    """A pre-workshop registration survey answer."""
    question_id: str = Field(..., description="Registration question id (e.g. q_exp).")
    text: str = Field(..., description="Answer text; only the experience self-report is visible.")


class Participant(BaseModel):
    """A workshop attendee with visible and hidden attributes."""
    participant_id: str = Field(..., description="Unique identifier, prefix prt_. Immutable.")
    profile: ParticipantProfile = Field(..., description="Visible attendee profile.")
    checked_in: bool = Field(default=False, description="True once the workshop starts.")
    status: str = Field(default="attending", description="Attendee status: attending, Checked In, or not_attending.")
    ticket_class_name: str = Field(default="Senior Electronics", description="Ticket class.")
    answers: List[RegistrationAnswer] = Field(default_factory=list, description="Registration answers.")
    created: str = Field(default="", description="ISO 8601 attendee creation timestamp.")
    changed: str = Field(default="", description="ISO 8601 attendee last-change timestamp.")
    experience_level: int = Field(default=0, ge=0, le=3, description="Hidden 0-3 baseline build speed.")
    dexterity: int = Field(default=3, ge=1, le=5, description="Hidden 1-5 physical-step success.")
    vision_comfort: int = Field(default=3, ge=1, le=5, description="Hidden 1-5 color-band/polarity comfort.")
    confidence: int = Field(default=3, ge=1, le=5, description="Hidden 1-5 likelihood of asking vs struggling.")
    stamina: int = Field(default=3, ge=1, le=5, description="Hidden 1-5 stamina; decays each tick.")
    fatigue_rate: float = Field(default=0.03, ge=0.0, le=0.1, description="Hidden per-tick stamina decay.")
    learning_style: str = Field(default="visual", description="Hidden: visual, verbal, or hands_on.")
    satisfaction: float = Field(default=3.5, ge=1.0, le=5.0, description="Hidden 1-5 satisfaction.")
    engagement_band: str = Field(default="steady", description="Derived eager/steady/flagging/frustrated band.")
    pronoun: str = Field(default="They", description="Third-person pronoun used in qualitative hints.")
    possessive: str = Field(default="Their", description="Possessive form used in qualitative hints.")
    received_hint: bool = Field(default=False, description="Whether a check-in/assist hint has been received.")
    wrong_resistor_installed: bool = Field(default=False, description="Hidden latent wrong-resistor condition.")
    led_burned: bool = Field(default=False, description="Whether this participant's LED has burned out.")
    learning_factor_ticks: int = Field(default=0, ge=0, description="Ticks remaining of a style-matched x1.15 boost.")
    prevented_errors: List[str] = Field(default_factory=list, description="Bank question ids whose latent error was prevented.")
    asked_questions: List[str] = Field(default_factory=list, description="Bank question ids already asked by this participant.")


class BuildProperty(BaseModel):
    """An Arduino IoT Cloud property (cloud variable) tracking one build step."""
    property_id: str = Field(..., description="Unique property id, prefix prp_.")
    build_id: str = Field(..., description="Parent Build id.")
    name: str = Field(..., description="Cloud variable name.")
    type: str = Field(default="boolean", description="All build steps are boolean.")
    permission: str = Field(default="READ_WRITE", description="Facilitator may read and write.")
    update_strategy: str = Field(default="ON_CHANGE", description="Value changes only when the step state changes.")
    last_value: bool = Field(default=False, description="Current value; true when the step is done.")
    step_id: str = Field(..., description="BuildStep tracked by this property.")
    step_state: str = Field(default="pending", description="pending -> in_progress -> done; in_progress -> error; error -> in_progress when cleared.")
    progress: float = Field(default=0.0, ge=0.0, le=1.0, description="Accumulated progress on this step.")
    attempts: int = Field(default=0, ge=0, description="Times this step failed and was reset.")
    error_cause: Optional[str] = Field(default=None, description="Failure cause when step_state is error (hidden detail).")


class Build(BaseModel):
    """An Arduino IoT Cloud Thing: a participant's build with 8 properties."""
    build_id: str = Field(..., description="Unique Thing id, prefix bld_.")
    participant_id: str = Field(..., description="Owning Participant id.")
    device_id: str = Field(..., description="Assigned kit (RedBoard) id, prefix dev_.")
    name: str = Field(..., description="Thing name, 'Blink LED - <First Name>'.")
    properties: List[BuildProperty] = Field(default_factory=list, description="The 8 cloud variables, one per BuildStep.")
    progress: float = Field(default=0.0, ge=0.0, le=1.0, description="Derived fraction of properties done.")
    blink_verified: bool = Field(default=False, description="True exactly when stp_verify_blink is done.")


class BuildStep(BaseModel):
    """Registry entry for one of the 8 SIK build steps."""
    step_id: str = Field(..., description="Unique step id, prefix stp_; steps proceed strictly in order.")
    name: str = Field(..., description="Step display name.")
    parts: str = Field(default="", description="Parts used by this step.")
    base_rate: float = Field(default=0.3, ge=0.0, le=1.0, description="Per-tick progress rate of this step.")
    questions: List[str] = Field(default_factory=list, description="Bank question ids that can be asked on this step.")


class Question(BaseModel):
    """A participant question drawn from the SparkFun troubleshooting canon."""
    question_id: str = Field(..., description="Unique id, prefix qst_.")
    participant_id: str = Field(default="", description="Participant who asked.")
    build_id: str = Field(default="", description="Their Build.")
    step_id: str = Field(..., description="BuildStep they are on.")
    question_type: str = Field(..., description="troubleshooting, concept, parts, or safety.")
    body: str = Field(..., description="Verbatim question text from the question bank.")
    status: str = Field(default="open", description="open -> answered -> resolved, or open -> escalated -> answered.")
    created_at: str = Field(default="", description="ISO 8601 when asked.")
    answered_at: Optional[str] = Field(default=None, description="ISO 8601 when answered; null until then.")
    ticks_open: int = Field(default=0, ge=0, description="Ticks the question has stayed open; escalation when > 2.")
    canonical_tokens: List[str] = Field(default_factory=list, description="Hidden reference keywords a correct answer must hit.")
    hint: str = Field(default="", description="Pointer to the guide, visible only after one wrong attempt.")
    bank_id: str = Field(default="", description="Originating bank question id (hidden internal reference).")


class InventoryItem(BaseModel):
    """A shared component/tool/consumable from the SIK parts list."""
    item_id: str = Field(..., description="Unique id, prefix inv_.")
    name: str = Field(..., description="Display name.")
    category: str = Field(..., description="component, tool, or consumable.")
    stock_total: int = Field(..., ge=0, description="Fixed initial stock.")
    stock_available: int = Field(..., ge=0, description="Remaining stock 0..stock_total.")
    unit_cost: float = Field(default=0.0, ge=0.0, description="USD unit cost; informational.")


class TypeformField(BaseModel):
    """Typeform answer field reference."""
    id: str = Field(..., description="Field id.")
    type: str = Field(..., description="Field type: rating, opinion_scale, or long_text.")
    ref: str = Field(..., description="Field ref.")


class FeedbackAnswer(BaseModel):
    """One Typeform-shaped answer inside a feedback response."""
    field: TypeformField = Field(..., description="The question field.")
    type: str = Field(..., description="Answer type: number or text.")
    number: Optional[int] = Field(default=None, ge=1, le=5, description="Numeric answer for rating/opinion_scale.")
    text: Optional[str] = Field(default=None, description="Text answer for long_text.")


class FeedbackPoll(BaseModel):
    """A Typeform-style feedback poll."""
    poll_id: str = Field(..., description="Form id, prefix pol_.")
    title: str = Field(default="Workshop Feedback", description="Poll title.")
    status: str = Field(default="draft", description="draft -> open -> closed.")
    started_at: Optional[str] = Field(default=None, description="ISO 8601 when opened.")
    closed_at: Optional[str] = Field(default=None, description="ISO 8601 when closed.")


class FeedbackResponse(BaseModel):
    """A Typeform-style feedback response from one participant."""
    response_id: str = Field(..., description="Auto id like Typeform landing_id, prefix rsp_.")
    poll_id: str = Field(..., description="Parent poll.")
    participant_id: str = Field(..., description="Who responded.")
    submitted_at: str = Field(default="", description="ISO 8601 submission time.")
    answers: List[FeedbackAnswer] = Field(default_factory=list, description="Typeform-shaped answers.")
    rating: float = Field(default=0.0, ge=1.0, le=5.0, description="Extracted satisfaction rating.")
    comment: str = Field(default="", description="Text comment from the hidden-profile comment pool.")


class Incident(BaseModel):
    """A damaged/burned component incident."""
    incident_id: str = Field(..., description="Unique id, prefix inc_.")
    participant_id: str = Field(..., description="Participant who damaged the component.")
    item_id: str = Field(..., description="InventoryItem consumed.")
    cause: str = Field(..., description="burned_led, broken_jumper, reversed_polarity, or wrong_resistor.")
    tick: int = Field(default=0, ge=0, le=36, description="Tick 0-36 when the incident happened.")


class Workshop(BaseModel):
    """The Eventbrite-style workshop shell and live clock."""
    workshop_id: str = Field(default="wks_001", description="Unique identifier, prefix wks_. Immutable.")
    name: str = Field(default="Light Up Your Life: Build a Blinking LED Circuit", description="Workshop title.")
    start_at: str = Field(default="2025-01-10T14:00:00Z", description="ISO 8601 session start.")
    end_at: str = Field(default="2025-01-10T17:00:00Z", description="ISO 8601 session end.")
    timezone: str = Field(default="America/New_York", description="IANA timezone.")
    status: str = Field(default="scheduled", description="Lifecycle state: scheduled -> live -> ended.")
    capacity: int = Field(default=6, ge=1, description="Maximum attendees, fixed at 6.")
    is_free: bool = Field(default=True, description="Free community workshop.")
    online_event: bool = Field(default=False, description="In-person workshop.")
    currency: str = Field(default="USD", description="Currency code.")
    tick: int = Field(default=0, ge=0, le=36, description="Number of 5-minute ticks elapsed.")
    minute: int = Field(default=0, ge=0, description="Derived minutes elapsed, tick x 5.")
    attention: int = Field(default=0, ge=0, le=3, description="Interventions available this tick.")
    phase: str = Field(default="setup", description="Derived: setup (0-1), building (2-32), wrap_up (33-36).")
    avg_satisfaction: Optional[float] = Field(default=None, ge=1.0, le=5.0, description="Latest poll mean; null until first poll.")
    incident_count: int = Field(default=0, ge=0, description="Damaged/burned components so far.")


def _default_participants() -> Dict[str, Participant]:
    result: Dict[str, Participant] = {}
    for row in _ROSTER:
        pid = row["pid"]
        result[pid] = Participant(
            participant_id=pid,
            profile=ParticipantProfile(first_name=row["first"], last_name=row["last"], email=row["email"], name=f"{row['first']} {row['last']}"),
            checked_in=False,
            status="attending",
            ticket_class_name="Senior Electronics",
            answers=[RegistrationAnswer(question_id="q_exp", text=row["answer"])],
            created="2025-01-10T14:00:00Z",
            changed="2025-01-10T14:02:11Z",
            experience_level=row["exp"],
            dexterity=row["dex"],
            vision_comfort=row["vis"],
            confidence=row["conf"],
            stamina=row["stam"],
            fatigue_rate=row["fat"],
            learning_style=row["style"],
            satisfaction=3.5,
            engagement_band="steady",
            pronoun=row["pronoun"],
            possessive=row["possessive"],
            received_hint=False,
            wrong_resistor_installed=False,
            led_burned=False,
            learning_factor_ticks=0,
            prevented_errors=[],
            asked_questions=[],
        )
    return result


def _default_builds() -> Dict[str, Build]:
    result: Dict[str, Build] = {}
    for i, row in enumerate(_ROSTER, start=1):
        pid = row["pid"]
        build_id = f"bld_6e171f42-ed71-44a8-8425-0bff272485{i:02d}"
        device_id = f"dev_91a{i}"
        props = []
        for j, step in enumerate(_STEPS):
            props.append(BuildProperty(
                property_id=f"prp_{step['property_name']}",
                build_id=build_id,
                name=step["property_name"],
                type="boolean",
                permission="READ_WRITE",
                update_strategy="ON_CHANGE",
                last_value=False,
                step_id=step["step_id"],
                step_state="in_progress" if j == 0 else "pending",
                progress=0.0,
                attempts=0,
                error_cause=None,
            ))
        result[pid] = Build(
            build_id=build_id,
            participant_id=pid,
            device_id=device_id,
            name=f"Blink LED - {row['first']}",
            properties=props,
            progress=0.0,
            blink_verified=False,
        )
    return result


def _default_steps() -> Dict[str, BuildStep]:
    return {s["step_id"]: BuildStep(step_id=s["step_id"], name=s["name"], parts=s["parts"], base_rate=s["base_rate"], questions=list(s["questions"])) for s in _STEPS}


def _default_bank() -> Dict[str, Question]:
    return {b["question_id"]: Question(
        question_id=b["question_id"],
        participant_id="",
        build_id="",
        step_id=b["step_id"],
        question_type=b["type"],
        body=b["body"],
        status="bank",
        created_at="",
        answered_at=None,
        ticks_open=0,
        canonical_tokens=list(b["tokens"]),
        hint=b["hint"],
        bank_id=b["question_id"],
    ) for b in _BANK}


def _default_inventory() -> Dict[str, InventoryItem]:
    return {r["item_id"]: InventoryItem(item_id=r["item_id"], name=r["name"], category=r["category"], stock_total=r["stock"], stock_available=r["stock"], unit_cost=r["cost"]) for r in _INVENTORY}


class SparkDeskState(BaseModel):
    """Top-level scenario model holding the complete workshop state."""
    workshop: Workshop = Field(default_factory=Workshop, description="Workshop shell and clock.")
    participants: Dict[str, Participant] = Field(default_factory=_default_participants, description="Attendees, keyed by participant_id.")
    builds: Dict[str, Build] = Field(default_factory=_default_builds, description="Builds, keyed by participant_id.")
    build_steps: Dict[str, BuildStep] = Field(default_factory=_default_steps, description="8-step registry, keyed by step_id.")
    question_bank: Dict[str, Question] = Field(default_factory=_default_bank, description="Reference question bank, keyed by bank question_id.")
    questions: Dict[str, Question] = Field(default_factory=dict, description="Live questions, keyed by question_id.")
    inventory: Dict[str, InventoryItem] = Field(default_factory=_default_inventory, description="Shared inventory, keyed by item_id.")
    feedback_polls: Dict[str, FeedbackPoll] = Field(default_factory=dict, description="Feedback polls, keyed by poll_id.")
    feedback_responses: Dict[str, FeedbackResponse] = Field(default_factory=dict, description="Feedback responses, keyed by response_id.")
    incidents: Dict[str, Incident] = Field(default_factory=dict, description="Incidents, keyed by incident_id.")
    notes: List[str] = Field(default_factory=list, description="Facilitator notes.")
    question_seq: int = Field(default=0, ge=0, description="Deterministic question id counter.")
    poll_seq: int = Field(default=0, ge=0, description="Deterministic poll id counter.")
    response_seq: int = Field(default=0, ge=0, description="Deterministic response id counter.")
    incident_seq: int = Field(default=0, ge=0, description="Deterministic incident id counter.")
    rng_seed: int = Field(default=20250110, ge=0, description="Deterministic RNG seed derived from state.")
    last_poll_tick: Optional[int] = Field(default=None, description="Tick of the previous feedback poll.")
    last_advance_was_break: bool = Field(default=False, description="Whether the previous time-advancing call was a break.")


DATABASE_SCHEMA = [
    ParticipantProfile,
    RegistrationAnswer,
    Participant,
    BuildProperty,
    Build,
    BuildStep,
    Question,
    InventoryItem,
    TypeformField,
    FeedbackAnswer,
    FeedbackPoll,
    FeedbackResponse,
    Incident,
    Workshop,
    SparkDeskState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class SparkDesk:
    """Live facilitation environment for the 'Light Up Your Life' workshop."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = SparkDeskState(**config)

    # ----- deterministic helpers -------------------------------------------------

    def _time_at(self) -> str:
        base = datetime.fromisoformat(self.config.workshop.start_at.replace("Z", "+00:00"))
        t = base + timedelta(minutes=self.config.workshop.tick * 5)
        return t.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _participant_index(self, pid: str) -> int:
        return int(pid.split("_")[1])

    def _phase(self, tick: int) -> str:
        if tick <= 1:
            return "setup"
        if tick <= 32:
            return "building"
        return "wrap_up"

    def _property_for_step(self, build: Build, step_id: str) -> Optional[BuildProperty]:
        for prop in build.properties:
            if prop.step_id == step_id:
                return prop
        return None

    def _current_property(self, build: Build) -> Optional[BuildProperty]:
        for prop in build.properties:
            if prop.step_state == "done":
                continue
            if prop.step_state == "error" and prop.error_cause == "wrong_value":
                continue
            return prop
        return None

    def _is_blocking_error(self, prop: BuildProperty) -> bool:
        return prop.step_state == "error" and prop.error_cause != "wrong_value"

    def _has_open_question(self, pid: str) -> bool:
        for q in self.config.questions.values():
            if q.participant_id == pid and q.status in ("open", "escalated"):
                return True
        return False

    def _refresh_build(self, build: Build) -> None:
        done = sum(1 for prop in build.properties if prop.step_state == "done")
        build.progress = round(done / 8.0, 4)
        verify = self._property_for_step(build, "stp_verify_blink")
        build.blink_verified = verify is not None and verify.step_state == "done"

    def _set_property_error(self, build: Build, step_id: str, cause: str) -> None:
        prop = self._property_for_step(build, step_id)
        if prop is None or prop.step_state == "done":
            return
        prop.step_state = "error"
        prop.last_value = False
        prop.error_cause = cause

    def _clear_error(self, build: Build, step_id: str) -> bool:
        prop = self._property_for_step(build, step_id)
        if prop is None or prop.step_state != "error":
            return False
        prop.step_state = "in_progress"
        prop.progress = 0.5
        prop.attempts += 1
        prop.error_cause = None
        return True

    def _progress_gain(self, p: Participant, prop: BuildProperty) -> float:
        step = self.config.build_steps.get(prop.step_id)
        base = step.base_rate if step is not None else 0.3
        exp_factor = 0.85 + 0.15 * p.experience_level
        stamina_factor = {5: 1.0, 4: 1.0, 3: 0.95, 2: 0.85, 1: 0.70}.get(p.stamina, 0.7)
        confidence_factor = {5: 1.0, 4: 1.0, 3: 0.95, 2: 0.85, 1: 0.70}.get(p.confidence, 0.7)
        learning_factor = 1.15 if p.learning_factor_ticks > 0 else 1.0
        return round(base * exp_factor * stamina_factor * confidence_factor * learning_factor, 4)

    def _step_failure_roll(self, p: Participant, build: Build, prop: BuildProperty) -> bool:
        if prop.attempts > 0:
            return False
        index = self._participant_index(p.participant_id)
        rng = random.Random(self.config.rng_seed * 1000003 + self.config.workshop.tick * 10007 + index * 131 + 7)
        if prop.step_id == "stp_insert_led":
            if "q_which_leg_positive" in p.prevented_errors:
                return False
            if p.vision_comfort < 3 and not p.received_hint:
                if rng.random() < 0.35:
                    self._set_property_error(build, prop.step_id, "reversed_polarity")
                    return True
        elif prop.step_id == "stp_insert_resistor":
            if "q_which_resistor" in p.prevented_errors:
                return False
            if p.vision_comfort < 3 and not p.received_hint:
                if rng.random() < 0.40:
                    p.wrong_resistor_installed = True
                    self._set_property_error(build, prop.step_id, "wrong_value")
                    return True
        elif prop.step_id == "stp_connect_jumpers":
            if rng.random() < 0.15:
                self._set_property_error(build, prop.step_id, "broken_jumper")
                return True
        return False

    def _complete_step(self, p: Participant, build: Build, prop: BuildProperty, events: List[str]) -> None:
        if self._step_failure_roll(p, build, prop):
            return
        prop.step_state = "done"
        prop.last_value = True
        prop.progress = 1.0
        step = self.config.build_steps.get(prop.step_id)
        step_name = step.name if step is not None else prop.step_id
        events.append(f"{p.profile.name} finished {step_name} ({prop.name} = true).")
        if prop.step_id == "stp_verify_blink":
            build.blink_verified = True
            events.append(f"{p.profile.name}'s circuit is verified blinking (blink_verified = true).")

    def _spawn_question(self, p: Participant, build: Build, events: List[str]) -> bool:
        prop = self._current_property(build)
        if prop is None:
            return False
        step = self.config.build_steps.get(prop.step_id)
        if step is None or not step.questions:
            return False
        index = self._participant_index(p.participant_id)
        rng = random.Random(self.config.rng_seed * 1000003 + self.config.workshop.tick * 10007 + index * 131)
        prob = 0.10
        if p.experience_level == 0:
            prob += 0.05
        if p.vision_comfort < 3:
            prob += 0.05
        if rng.random() >= prob:
            return False
        candidates = [qid for qid in step.questions if qid not in p.asked_questions]
        if not candidates:
            return False
        if p.vision_comfort < 3:
            typed = [qid for qid in candidates if self.config.question_bank[qid].question_type == "parts"]
            if typed:
                candidates = typed
        elif p.experience_level == 0:
            typed = [qid for qid in candidates if self.config.question_bank[qid].question_type == "concept"]
            if typed:
                candidates = typed
        elif prop.step_id in ("stp_connect_jumpers", "stp_upload_sketch", "stp_verify_blink"):
            typed = [qid for qid in candidates if self.config.question_bank[qid].question_type == "troubleshooting"]
            if typed:
                candidates = typed
        qid = candidates[0]
        bank = self.config.question_bank[qid]
        live_id = f"qst_{self.config.question_seq:03d}"
        self.config.question_seq += 1
        live_q = Question(
            question_id=live_id,
            participant_id=p.participant_id,
            build_id=build.build_id,
            step_id=bank.step_id,
            question_type=bank.question_type,
            body=bank.body,
            status="open",
            created_at=self._time_at(),
            answered_at=None,
            ticks_open=0,
            canonical_tokens=list(bank.canonical_tokens),
            hint=bank.hint,
            bank_id=qid,
        )
        self.config.questions[live_id] = live_q
        p.asked_questions.append(qid)
        events.append(f"{p.profile.name} asked: \"{bank.body}\" ({live_id}, open).")
        return True

    def _check_burn(self, p: Participant, build: Build, events: List[str]) -> bool:
        if p.led_burned or not p.wrong_resistor_installed:
            return False
        resistor = self._property_for_step(build, "stp_insert_resistor")
        if resistor is None or resistor.step_state != "error":
            return False
        p.led_burned = True
        p.wrong_resistor_installed = False
        self._set_property_error(build, "stp_insert_led", "burned_led")
        resistor.step_state = "in_progress"
        resistor.progress = 0.5
        resistor.last_value = False
        resistor.attempts += 1
        resistor.error_cause = None
        led_item = self.config.inventory["inv_led_red"]
        led_item.stock_available = max(0, led_item.stock_available - 1)
        self.config.workshop.incident_count += 1
        p.satisfaction = max(1.0, round(p.satisfaction - 0.15, 2))
        self._update_engagement(p)
        incident_id = f"inc_{self.config.incident_seq:03d}"
        self.config.incident_seq += 1
        self.config.incidents[incident_id] = Incident(
            incident_id=incident_id,
            participant_id=p.participant_id,
            item_id="inv_led_red",
            cause="burned_led",
            tick=self.config.workshop.tick,
        )
        self._refresh_build(build)
        events.append(f"{p.profile.name}'s LED burned out when the circuit powered up (wrong 330Ω resistor was used).")
        return True

    def _update_engagement(self, p: Participant) -> None:
        if p.satisfaction < 2.5:
            p.engagement_band = "frustrated"
        elif p.stamina < 2 or p.satisfaction < 3.0:
            p.engagement_band = "flagging"
        elif p.satisfaction >= 4.0 and p.stamina >= 4:
            p.engagement_band = "eager"
        else:
            p.engagement_band = "steady"

    def _energy_band(self, p: Participant) -> str:
        if p.stamina >= 4:
            return "energetic"
        if p.stamina == 3:
            return "steady"
        if p.stamina == 2:
            return "tired"
        return "exhausted"

    def _progress_band(self, progress: float) -> str:
        if progress == 0.0:
            return "not_started"
        if progress < 0.2:
            return "getting_started"
        if progress < 0.7:
            return "on_track"
        if progress < 1.0:
            return "almost_done"
        return "complete"

    def _satisfaction_band(self, p: Participant) -> str:
        if p.satisfaction >= 4.0:
            return "satisfied"
        if p.satisfaction >= 3.0:
            return "neutral"
        return "dissatisfied"

    def _style_match(self, help_mode: str, question_type: Optional[str], p: Participant) -> bool:
        if help_mode == "troubleshoot":
            return question_type == "troubleshooting"
        style = p.learning_style
        return (style == "visual" and help_mode == "demonstrate") or \
               (style == "verbal" and help_mode == "explain") or \
               (style == "hands_on" and help_mode == "assist")

    def _checkin_hints(self, p: Participant) -> List[str]:
        hints: List[str] = []
        if p.dexterity < 3:
            hints.append(f"{p.possessive} fingers struggle to grip the tiny LED legs.")
        if p.vision_comfort < 3:
            hints.append(f"{p.pronoun} squints hard at the resistor bands.")
        if p.experience_level == 0:
            hints.append(f"{p.pronoun} has never touched a circuit before.")
        if p.confidence < 3:
            hints.append(f"{p.pronoun} second-guesses every connection.")
        if p.stamina < 3:
            hints.append(f"{p.pronoun} is slowing down noticeably.")
        if p.learning_style == "visual":
            hints.append(f"{p.pronoun} watches your hands closely.")
        elif p.learning_style == "hands_on":
            hints.append(f"{p.pronoun} learns by doing, not just listening.")
        else:
            hints.append(f"{p.pronoun} repeats your spoken instructions back.")
        return hints[:2]

    def _comment(self, p: Participant) -> str:
        if p.vision_comfort < 3:
            return "The color bands are too small for me to read."
        if p.dexterity < 3:
            return "The little legs are so fiddly; I wish my hands were steadier."
        if p.experience_level == 0:
            return "I had no idea what a breadboard was!"
        if p.confidence < 3:
            return "I kept thinking I'd broken something."
        if p.stamina < 3:
            return "My eyes are getting tired — I need a rest."
        if p.learning_style == "hands_on":
            return "I learn by doing, not just listening."
        if p.learning_style == "visual":
            return "It helps when I can see it done first."
        return "I really enjoyed the workshop!"

    def _property_dict(self, prop: BuildProperty) -> dict:
        return {
            "id": prop.property_id,
            "name": prop.name,
            "type": prop.type,
            "permission": prop.permission,
            "update_strategy": prop.update_strategy,
            "last_value": prop.last_value,
            "step_id": prop.step_id,
            "step_state": prop.step_state,
            "progress": prop.progress,
            "attempts": prop.attempts,
        }

    def _incident_dict(self, inc: Incident) -> dict:
        return {
            "incident_id": inc.incident_id,
            "participant_id": inc.participant_id,
            "item_id": inc.item_id,
            "cause": inc.cause,
            "tick": inc.tick,
        }

    def _question_summary(self, q: Question) -> dict:
        return {
            "question_id": q.question_id,
            "body": q.body,
            "status": q.status,
        }

    def _order_id(self, pid: str) -> str:
        return f"ord_{880 + self._participant_index(pid)}"

    def _process_tick(self, events: List[str], is_break: bool) -> None:
        w = self.config.workshop
        for q in self.config.questions.values():
            if q.status == "answered":
                q.status = "resolved"
        for q in sorted(self.config.questions.values(), key=lambda x: x.question_id):
            if q.status == "open":
                q.ticks_open += 1
                if q.ticks_open > 2:
                    q.status = "escalated"
                    p = self.config.participants[q.participant_id]
                    p.satisfaction = max(1.0, round(p.satisfaction - 0.2, 2))
                    self._update_engagement(p)
                    events.append(f"{p.profile.name}'s question {q.question_id} escalated ({q.ticks_open} ticks open).")
        for pid in sorted(self.config.participants):
            p = self.config.participants[pid]
            build = self.config.builds[pid]
            if not is_break:
                if p.learning_factor_ticks > 0:
                    p.learning_factor_ticks -= 1
                p.stamina = max(1, round(p.stamina - p.fatigue_rate, 4))
                self._update_engagement(p)
                if p.stamina <= 2:
                    events.append(f"{p.profile.name} is getting tired (energy band: {self._energy_band(p)}).")
            self._refresh_build(build)
            prop = self._current_property(build)
            if prop is not None and prop.step_id == "stp_verify_blink":
                self._check_burn(p, build, events)
                prop = self._current_property(build)
            if is_break:
                continue
            if self._has_open_question(pid):
                continue
            if prop is None:
                continue
            if prop.step_state == "error" and self._is_blocking_error(prop):
                continue
            if self._spawn_question(p, build, events):
                continue
            gain = self._progress_gain(p, prop)
            prop.progress = min(1.0, round(prop.progress + gain, 4))
            if prop.progress >= 1.0:
                self._complete_step(p, build, prop, events)
                self._refresh_build(build)
                new_prop = self._current_property(build)
                if new_prop is not None and new_prop.step_id == "stp_verify_blink":
                    self._check_burn(p, build, events)
            self._refresh_build(build)

    # ----- tools ---------------------------------------------------------------

    @tool
    def start_workshop(self) -> dict:
        """Start the workshop and check in all six attendees.

        Args:
            None.

        Returns:
            Workshop summary with status live and attendees checked in.
        """
        w = self.config.workshop
        if w.status != "scheduled":
            return {"error": {"code": "InvalidTransition", "message": "Workshop is not in scheduled status"}}
        w.status = "live"
        w.phase = self._phase(w.tick)
        w.attention = 3
        self.config.last_advance_was_break = False
        for p in self.config.participants.values():
            p.checked_in = True
            p.status = "Checked In"
            p.changed = self._time_at()
        return {
            "workshop_id": w.workshop_id,
            "name": w.name,
            "status": "live",
            "tick": w.tick,
            "attendees_checked_in": 6,
        }

    @tool
    def get_workshop_status(self) -> dict:
        """Read-only dashboard of the whole workshop.

        Args:
            None.

        Returns:
            Phase, clock, attention, per-participant rows, incidents, low stock.
        """
        w = self.config.workshop
        surveyed = len(self.config.feedback_polls) > 0
        participants = []
        for pid in sorted(self.config.participants):
            p = self.config.participants[pid]
            build = self.config.builds[pid]
            self._refresh_build(build)
            prop = self._current_property(build)
            current_step = prop.step_id if prop is not None else "complete"
            participants.append({
                "participant_id": pid,
                "name": p.profile.name,
                "current_step": current_step,
                "progress_band": self._progress_band(build.progress),
                "engagement_band": p.engagement_band,
                "satisfaction_band": self._satisfaction_band(p) if surveyed else "not yet surveyed",
            })
        incidents = [self._incident_dict(inc) for inc in sorted(self.config.incidents.values(), key=lambda x: x.incident_id)]
        low_stock = [
            {"item_id": iid, "name": item.name, "stock_available": item.stock_available}
            for iid, item in sorted(self.config.inventory.items())
            if item.stock_available <= 2
        ]
        return {
            "workshop_id": w.workshop_id,
            "status": w.status,
            "phase": w.phase,
            "tick": w.tick,
            "minute": w.minute,
            "attention_left": w.attention,
            "avg_satisfaction": w.avg_satisfaction,
            "participants": participants,
            "incidents": incidents,
            "low_stock_warnings": low_stock,
        }

    @tool
    def list_participants(self, status: Optional[str] = None) -> dict:
        """List attendees as an Eventbrite-style array.

        Args:
            status: Optional filter: 'attending', 'Checked In', or 'not_attending'.

        Returns:
            Attendee array with pagination; hidden attributes never exposed.
        """
        attendees = []
        for pid in sorted(self.config.participants):
            p = self.config.participants[pid]
            if status is not None and p.status != status:
                continue
            attendees.append({
                "id": p.participant_id,
                "profile": p.profile.model_dump(),
                "answers": [a.model_dump() for a in p.answers],
                "checked_in": p.checked_in,
                "cancelled": False,
                "refunded": False,
                "status": p.status,
                "ticket_class_name": p.ticket_class_name,
                "event_id": self.config.workshop.workshop_id,
                "order_id": self._order_id(pid),
                "created": p.created,
                "changed": p.changed,
            })
        return {
            "attendees": attendees,
            "pagination": {
                "object_count": len(attendees),
                "page_number": 1,
                "page_size": 50,
                "page_count": 1,
                "has_more_items": False,
                "continuation": None,
            },
        }

    @tool
    def get_participant(self, participant_id: str) -> dict:
        """Return one participant's visible profile, build summary, and qualitative bands.

        Args:
            participant_id: Target participant.

        Returns:
            Visible participant detail; never exposes hidden numeric attributes.
        """
        if participant_id not in self.config.participants:
            return {"error": {"code": "ParticipantNotFound", "message": "Unknown participant_id"}}
        p = self.config.participants[participant_id]
        build = self.config.builds[participant_id]
        self._refresh_build(build)
        open_qs = [
            self._question_summary(q)
            for q in sorted(self.config.questions.values(), key=lambda x: x.question_id)
            if q.participant_id == participant_id and q.status in ("open", "escalated")
        ]
        return {
            "participant_id": participant_id,
            "profile": p.profile.model_dump(),
            "build": {"progress": build.progress, "blink_verified": build.blink_verified},
            "open_questions": open_qs,
            "energy": self._energy_band(p),
            "confidence": "confident" if p.confidence >= 4 else "uncertain",
        }

    @tool
    def get_build(self, participant_id: str) -> dict:
        """Return a participant's build as an Arduino IoT Cloud Thing view.

        Args:
            participant_id: Owner of the build to read.

        Returns:
            Thing with all 8 properties plus derived progress and blink_verified.
        """
        if participant_id not in self.config.participants:
            return {"error": {"code": "ParticipantNotFound", "message": "Unknown participant_id"}}
        build = self.config.builds[participant_id]
        self._refresh_build(build)
        return {
            "id": build.build_id,
            "name": build.name,
            "device_id": build.device_id,
            "properties": [self._property_dict(prop) for prop in build.properties],
            "progress": build.progress,
            "blink_verified": build.blink_verified,
        }

    @tool
    def get_build_property(self, participant_id: str, property_id: str) -> dict:
        """Return a single build property detail.

        Args:
            participant_id: Owner of the build.
            property_id: Property to read, e.g. prp_led_inserted.

        Returns:
            Property detail including permission, update_strategy, and attempts.
        """
        if participant_id not in self.config.participants:
            return {"error": {"code": "ParticipantNotFound", "message": "Unknown participant_id"}}
        build = self.config.builds[participant_id]
        for prop in build.properties:
            if prop.property_id == property_id:
                return self._property_dict(prop)
        return {"error": {"code": "PropertyNotFound", "message": "No such property for this participant"}}

    @tool
    def list_questions(self, status: Optional[str] = None, participant_id: Optional[str] = None) -> dict:
        """List live questions, optionally filtered.

        Args:
            status: Optional filter on question status.
            participant_id: Optional filter on the asking participant.

        Returns:
            Question array with verbatim body, type, step, ticks_open, and status.
        """
        questions = []
        for q in sorted(self.config.questions.values(), key=lambda x: x.question_id):
            if status is not None and q.status != status:
                continue
            if participant_id is not None and q.participant_id != participant_id:
                continue
            questions.append({
                "question_id": q.question_id,
                "participant_id": q.participant_id,
                "build_id": q.build_id,
                "step_id": q.step_id,
                "question_type": q.question_type,
                "body": q.body,
                "status": q.status,
                "created_at": q.created_at,
                "answered_at": q.answered_at,
                "ticks_open": q.ticks_open,
            })
        return {"questions": questions}

    @tool
    def answer_question(self, question_id: str, answer_text: str, help_mode: str = "explain") -> dict:
        """Answer a participant's open or escalated question.

        Args:
            question_id: Question to answer.
            answer_text: Facilitator's answer; scored against canonical tokens.
            help_mode: One of explain, demonstrate, assist, troubleshoot.

        Returns:
            Correct/incorrect outcome and satisfaction delta. Costs 1 attention.
        """
        w = self.config.workshop
        if w.status != "live":
            return {"error": {"code": "WorkshopNotLive", "message": "Workshop has not started"}}
        if question_id not in self.config.questions:
            return {"error": {"code": "QuestionNotFound", "message": "Unknown question_id"}}
        q = self.config.questions[question_id]
        if q.status not in ("open", "escalated"):
            return {"error": {"code": "QuestionAlreadyAnswered", "message": "Question has already been answered"}}
        if w.attention <= 0:
            return {"error": {"code": "NoAttention", "message": "No attention left this tick"}}
        w.attention -= 1
        p = self.config.participants[q.participant_id]
        build = self.config.builds[q.participant_id]
        text = answer_text.lower()
        tokens = [t.lower() for t in q.canonical_tokens]
        correct = all(t in text for t in tokens)
        q.status = "answered"
        q.answered_at = self._time_at()
        if self._style_match(help_mode, q.question_type, p):
            p.learning_factor_ticks = 2
        if correct:
            p.satisfaction = min(5.0, round(p.satisfaction + 0.1, 2))
            self._update_engagement(p)
            if q.bank_id and q.bank_id not in p.prevented_errors:
                p.prevented_errors.append(q.bank_id)
            prop = self._current_property(build)
            if prop is not None and prop.step_state in ("pending", "in_progress"):
                prop.progress = min(1.0, round(prop.progress + 0.15, 4))
            return {
                "question_id": q.question_id,
                "status": "answered",
                "correct": True,
                "progress_gain": 0.15,
                "satisfaction_gain": 0.1,
            }
        p.satisfaction = max(1.0, round(p.satisfaction - 0.25, 2))
        p.confidence = max(1, int(p.confidence - 0.3))
        self._update_engagement(p)
        if q.question_type == "parts":
            if q.step_id == "stp_insert_resistor":
                prop = self._property_for_step(build, "stp_insert_resistor")
                if prop is not None and prop.step_state in ("pending", "in_progress"):
                    p.wrong_resistor_installed = True
                    self._set_property_error(build, "stp_insert_resistor", "wrong_value")
            elif q.step_id == "stp_insert_led":
                prop = self._property_for_step(build, "stp_insert_led")
                if prop is not None and prop.step_state in ("pending", "in_progress"):
                    self._set_property_error(build, "stp_insert_led", "reversed_polarity")
        return {
            "question_id": q.question_id,
            "status": "answered",
            "correct": False,
            "satisfaction_delta": -0.25,
        }

    @tool
    def assist_participant(self, participant_id: str, assist_type: str) -> dict:
        """Provide hands-on help to a participant.

        Args:
            participant_id: Participant to assist.
            assist_type: One of correct_component, seat_led, or replace_wire.

        Returns:
            Cleared error and progress gained. Costs 1 attention.
        """
        if participant_id not in self.config.participants:
            return {"error": {"code": "ParticipantNotFound", "message": "Unknown participant_id"}}
        if self.config.workshop.attention <= 0:
            return {"error": {"code": "NoAttention", "message": "No attention left this tick"}}
        p = self.config.participants[participant_id]
        build = self.config.builds[participant_id]
        mapping = {
            "seat_led": ("reversed_polarity", "stp_insert_led"),
            "replace_wire": ("broken_jumper", "stp_connect_jumpers"),
            "correct_component": ("wrong_value", "stp_insert_resistor"),
        }
        matched = False
        cleared = None
        if assist_type in mapping:
            cause, step_id = mapping[assist_type]
            prop = self._property_for_step(build, step_id)
            if prop is not None and prop.step_state == "error" and prop.error_cause == cause:
                matched = True
                cleared = cause
                self._clear_error(build, step_id)
                prop = self._property_for_step(build, step_id)
                prop.progress = min(1.0, round(prop.progress + 0.1, 4))
                if cause == "wrong_value":
                    p.wrong_resistor_installed = False
        if not matched:
            return {"error": {"code": "NothingToAssist", "message": "No matching error to assist"}}
        self.config.workshop.attention -= 1
        p.received_hint = True
        style_assist = {"show_where": "demonstrate", "walk_through": "explain"}.get(assist_type, "assist")
        if self._style_match(style_assist, None, p):
            p.learning_factor_ticks = 2
            p.satisfaction = min(5.0, round(p.satisfaction + 0.1, 2))
            self._update_engagement(p)
        self._refresh_build(build)
        return {
            "participant_id": participant_id,
            "assist_type": assist_type,
            "cleared_error": cleared,
            "progress_gain": 0.1,
        }

    @tool
    def check_in_participant(self, participant_id: str) -> dict:
        """Do a one-on-one check-in and return qualitative hints.

        Args:
            participant_id: Participant to check in with.

        Returns:
            Hints drawn from the hidden-attribute pool. Costs 1 attention.
        """
        if participant_id not in self.config.participants:
            return {"error": {"code": "ParticipantNotFound", "message": "Unknown participant_id"}}
        if self.config.workshop.attention <= 0:
            return {"error": {"code": "NoAttention", "message": "No attention left this tick"}}
        p = self.config.participants[participant_id]
        self.config.workshop.attention -= 1
        p.satisfaction = min(5.0, round(p.satisfaction + 0.1, 2))
        p.received_hint = True
        self._update_engagement(p)
        hints = self._checkin_hints(p)
        return {"participant_id": participant_id, "hints": hints, "satisfaction_gain": 0.1}

    @tool
    def run_feedback_poll(self, title: str = "Workshop Feedback") -> dict:
        """Run a Typeform-style feedback poll for all checked-in participants.

        Args:
            title: Poll title; default 'Workshop Feedback'.

        Returns:
            Poll id and Typeform-shaped response items. Costs 1 attention.
        """
        w = self.config.workshop
        if w.status != "live":
            return {"error": {"code": "WorkshopNotLive", "message": "Workshop has not started"}}
        if w.attention <= 0:
            return {"error": {"code": "NoAttention", "message": "No attention left this tick"}}
        if self.config.last_poll_tick is not None and w.tick - self.config.last_poll_tick < 2:
            return {"error": {"code": "PollCooldown", "message": "Wait at least 2 ticks between polls"}}
        w.attention -= 1
        poll_id = f"pol_{self.config.poll_seq:03d}"
        self.config.poll_seq += 1
        now = self._time_at()
        poll = FeedbackPoll(poll_id=poll_id, title=title, status="closed", started_at=now, closed_at=now)
        self.config.feedback_polls[poll_id] = poll
        self.config.last_poll_tick = w.tick
        items = []
        ratings = []
        for pid in sorted(self.config.participants):
            p = self.config.participants[pid]
            if not p.checked_in:
                continue
            rating = max(1, min(5, int(round(p.satisfaction))))
            conf = max(1, min(5, int(round(p.confidence))))
            comment = self._comment(p)
            response_id = f"rsp_{self.config.response_seq:04d}"
            self.config.response_seq += 1
            answers = [
                FeedbackAnswer(field=TypeformField(id="f_rating", type="rating", ref="satisfaction"), type="number", number=rating),
                FeedbackAnswer(field=TypeformField(id="f_conf", type="opinion_scale", ref="confidence"), type="number", number=conf),
                FeedbackAnswer(field=TypeformField(id="f_comment", type="long_text", ref="comments"), type="text", text=comment),
            ]
            resp = FeedbackResponse(
                response_id=response_id,
                poll_id=poll_id,
                participant_id=pid,
                submitted_at=now,
                answers=answers,
                rating=float(rating),
                comment=comment,
            )
            self.config.feedback_responses[response_id] = resp
            ratings.append(rating)
            items.append({
                "landing_id": response_id,
                "token": response_id,
                "submitted_at": now,
                "answers": [
                    {"field": {"id": "f_rating", "type": "rating", "ref": "satisfaction"}, "type": "number", "number": rating},
                    {"field": {"id": "f_conf", "type": "opinion_scale", "ref": "confidence"}, "type": "number", "number": conf},
                    {"field": {"id": "f_comment", "type": "long_text", "ref": "comments"}, "type": "text", "text": comment},
                ],
            })
        if ratings:
            w.avg_satisfaction = round(sum(ratings) / len(ratings), 2)
        return {"poll_id": poll_id, "total_items": len(items), "items": items}

    @tool
    def get_feedback_responses(self, poll_id: Optional[str] = None) -> dict:
        """Return feedback responses for a poll (or the latest).

        Args:
            poll_id: Poll to read; default is the latest poll.

        Returns:
            Poll id and response list with ratings and comments.
        """
        if not self.config.feedback_polls:
            return {"error": {"code": "NoPoll", "message": "No feedback poll has been run"}}
        if poll_id is None:
            poll_id = max(self.config.feedback_polls.keys(), key=lambda x: int(x.split("_")[1]))
        if poll_id not in self.config.feedback_polls:
            return {"error": {"code": "NoPoll", "message": "Unknown poll_id"}}
        responses = []
        for rid in sorted(self.config.feedback_responses):
            r = self.config.feedback_responses[rid]
            if r.poll_id == poll_id:
                rating_out = int(r.rating) if r.rating == int(r.rating) else r.rating
                responses.append({
                    "response_id": r.response_id,
                    "participant_id": r.participant_id,
                    "submitted_at": r.submitted_at,
                    "rating": rating_out,
                    "comment": r.comment,
                })
        return {"poll_id": poll_id, "responses": responses}

    @tool
    def check_inventory(self, category: Optional[str] = None) -> dict:
        """Return inventory rows, optionally filtered by category.

        Args:
            category: Optional filter: component, tool, or consumable.

        Returns:
            Inventory items with stock totals, availability, and unit cost.
        """
        items = []
        for iid in sorted(self.config.inventory):
            item = self.config.inventory[iid]
            if category is not None and item.category != category:
                continue
            items.append({
                "item_id": item.item_id,
                "name": item.name,
                "category": item.category,
                "stock_total": item.stock_total,
                "stock_available": item.stock_available,
                "unit_cost": item.unit_cost,
            })
        return {"items": items}

    @tool
    def replace_component(self, participant_id: str, item_id: str, note: Optional[str] = None) -> dict:
        """Replace a damaged component from shared inventory.

        Args:
            participant_id: Participant whose component is replaced.
            item_id: InventoryItem to draw from stock.
            note: Optional facilitation note.

        Returns:
            Incident id, updated stock, and cleared error. Costs 1 attention.
        """
        if participant_id not in self.config.participants:
            return {"error": {"code": "ParticipantNotFound", "message": "Unknown participant_id"}}
        if item_id not in self.config.inventory:
            return {"error": {"code": "ItemNotFound", "message": "Unknown item_id"}}
        if self.config.workshop.attention <= 0:
            return {"error": {"code": "NoAttention", "message": "No attention left this tick"}}
        item = self.config.inventory[item_id]
        if item.stock_available <= 0:
            return {"error": {"code": "OutOfStock", "message": "No stock available for this item"}}
        p = self.config.participants[participant_id]
        build = self.config.builds[participant_id]
        self.config.workshop.attention -= 1
        item.stock_available -= 1
        step_for_item = {
            "inv_resistor_330": "stp_insert_resistor",
            "inv_resistor_10k": "stp_insert_resistor",
            "inv_led_red": "stp_insert_led",
            "inv_led_blue": "stp_insert_led",
            "inv_led_yellow": "stp_insert_led",
            "inv_led_green": "stp_insert_led",
            "inv_jumper_wire": "stp_connect_jumpers",
        }
        cleared = None
        cause = "replacement"
        prop = self._property_for_step(build, step_for_item.get(item_id, ""))
        if prop is not None and prop.step_state == "error":
            cleared = prop.error_cause
            cause = "wrong_resistor" if prop.error_cause == "wrong_value" else prop.error_cause
            self._clear_error(build, prop.step_id)
            if cleared == "wrong_value":
                p.wrong_resistor_installed = False
            self._refresh_build(build)
        incident_id = f"inc_{self.config.incident_seq:03d}"
        self.config.incident_seq += 1
        self.config.incidents[incident_id] = Incident(
            incident_id=incident_id,
            participant_id=participant_id,
            item_id=item_id,
            cause=cause,
            tick=self.config.workshop.tick,
        )
        self.config.workshop.incident_count += 1
        p.satisfaction = max(1.0, round(p.satisfaction - 0.15, 2))
        self._update_engagement(p)
        if note is not None:
            self.config.notes.append(note)
        return {
            "incident_id": incident_id,
            "participant_id": participant_id,
            "item_id": item_id,
            "stock_available": item.stock_available,
            "cleared_error": cleared,
        }

    @tool
    def take_break(self, minutes: int = 5) -> dict:
        """Take a 5- or 10-minute break for the whole group.

        Args:
            minutes: Break length: 5 or 10 (1 or 2 ticks).

        Returns:
            New tick, minutes advanced, and participants whose stamina rose.
        """
        w = self.config.workshop
        if w.status != "live":
            return {"error": {"code": "WorkshopNotLive", "message": "Workshop has not started"}}
        if w.tick >= 36:
            return {"error": {"code": "WorkshopOver", "message": "The workshop clock is at tick 36"}}
        if self.config.last_advance_was_break:
            return {"error": {"code": "BreakCooldown", "message": "Cannot take breaks back to back"}}
        if minutes not in (5, 10):
            return {"error": {"code": "InvalidMinutes", "message": "minutes must be 5 or 10"}}
        start_tick = w.tick
        ticks = minutes // 5
        restored = 0
        for _ in range(ticks):
            if w.tick >= 36:
                break
            w.tick += 1
            w.minute = w.tick * 5
            w.phase = self._phase(w.tick)
            w.attention = 3
            for pid in sorted(self.config.participants):
                p = self.config.participants[pid]
                before = p.stamina
                p.stamina = min(5, p.stamina + 2)
                if p.stamina > before:
                    restored += 1
                self._update_engagement(p)
        self.config.last_advance_was_break = True
        minutes_advanced = (w.tick - start_tick) * 5
        return {"tick": w.tick, "minutes_advanced": minutes_advanced, "stamina_restored_for": restored}

    @tool
    def advance_time(self, ticks: int = 1) -> dict:
        """Advance the workshop clock by 1-3 ticks.

        Args:
            ticks: Number of 5-minute ticks to advance, 1-3.

        Returns:
            New tick and narrative of events.
        """
        w = self.config.workshop
        if w.status != "live":
            return {"error": {"code": "WorkshopNotLive", "message": "Workshop has not started"}}
        if w.tick >= 36:
            return {"error": {"code": "WorkshopOver", "message": "The workshop clock is at tick 36"}}
        ticks = max(1, min(3, ticks))
        events = []
        for _ in range(ticks):
            if w.tick >= 36:
                break
            w.tick += 1
            w.minute = w.tick * 5
            w.phase = self._phase(w.tick)
            w.attention = 3
            self._process_tick(events, is_break=False)
        self.config.last_advance_was_break = False
        return {"tick": w.tick, "attention_refilled_to": 3, "events": events}

    @tool
    def get_troubleshooting_guide(self, step_id: Optional[str] = None) -> dict:
        """Return the verbatim SparkFun Circuit 1A troubleshooting table.

        Args:
            step_id: Optional step to look up; the full table is returned regardless.

        Returns:
            Problem/solution pairs from the reference troubleshooting guide.
        """
        return {
            "step_id": step_id or "all",
            "troubleshooting": [{"problem": row["problem"], "solution": row["solution"]} for row in _GUIDE],
        }

    @tool
    def end_workshop(self) -> dict:
        """End the workshop and produce the final pass/fail report.

        Args:
            None.

        Returns:
            Final report with builds completed, satisfaction, incidents, and pass/fail.
        """
        w = self.config.workshop
        if w.status != "live":
            return {"error": {"code": "InvalidTransition", "message": "Workshop is not live"}}
        w.status = "ended"
        builds_completed = sum(1 for build in self.config.builds.values() if build.blink_verified)
        unverified = [pid for pid in sorted(self.config.builds) if not self.config.builds[pid].blink_verified]
        spares_left = {iid: item.stock_available for iid, item in sorted(self.config.inventory.items())}
        avg = w.avg_satisfaction
        if avg is None:
            shortfall = 4.0
        else:
            shortfall = round(max(0.0, 4.0 - avg), 2)
        pass_ = builds_completed == len(self.config.builds) and avg is not None and avg >= 4.0
        return {
            "workshop_id": w.workshop_id,
            "status": "ended",
            "builds_completed": builds_completed,
            "avg_satisfaction": avg,
            "incidents": w.incident_count,
            "spares_left": spares_left,
            "pass": pass_,
            "failures": {
                "unverified_participants": unverified,
                "satisfaction_shortfall": shortfall,
            },
        }

    @tool
    def record_note(self, note_text: str) -> dict:
        """Append a facilitator note to the workshop log.

        Args:
            note_text: Note to log.

        Returns:
            Confirmation that the note was recorded.
        """
        self.config.notes.append(note_text)
        return {"status": "recorded"}


TOOL_CLASS = SparkDesk
