"""MuseumGuideUsabilitySession — scripted voice-interaction usability lab.

Facilitator Kevin runs a timed museum-guide Alexa skill script against a
configured Echo Show 8 with accessibility settings applied, while an
append-only raw observation log records every prompt, utterance, recognition
result, mishear, and recovery event. The ASR/NLU pipeline is fully
deterministic: every outcome comes from the seeded RecognitionRule table and
the session's accessibility snapshot. Time is purely state-driven (no wall
clock); the simulated clock lives in ``current_time`` and advances only when
a tool updates it.
"""

import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Deterministic time helpers
# ---------------------------------------------------------------------------

def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _format_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _add_iso(ts: str, seconds: int) -> str:
    return _format_iso(_parse_iso(ts) + timedelta(seconds=seconds))


def _iso_date(ts: str) -> str:
    return _parse_iso(ts).strftime("%Y-%m-%d")


_CARDINAL_WORDS = {
    1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six",
    7: "seven", 8: "eight", 9: "nine", 10: "ten", 11: "eleven", 12: "twelve",
}
_ORDINAL_WORDS = {
    1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth",
    7: "seventh", 8: "eighth", 9: "ninth", 10: "tenth", 11: "eleventh",
    12: "twelfth",
}


# ---------------------------------------------------------------------------
# Database schema — entities
# ---------------------------------------------------------------------------

class Participant(BaseModel):
    """A human usability-test participant."""
    participant_id: str = Field(..., description="Unique primary key for the participant, e.g. P-3001.")
    name: str = Field(..., description="Display name used in session summaries.")
    age: int = Field(..., ge=18, description="Demographic field, must be at least 18.")
    hearing_profile: str = Field(default="typical", description="typical | hard_of_hearing | deaf.")
    vision_profile: str = Field(default="typical", description="typical | low_vision | blind.")
    speech_profile: str = Field(default="typical", description="typical | speech_disability.")
    preferred_speaking_rate: int = Field(default=0, ge=-2, le=4, description="Desired Alexa speech speed, -2..+4.")
    notes: Optional[str] = Field(default=None, description="Optional free-text observer note.")


class VisionSettings(BaseModel):
    """Vision accessibility settings on the Echo Show 8."""
    voiceview: bool = Field(default=False, description="Screen-reader alternative; mutually exclusive with screen_magnifier.")
    screen_magnifier: bool = Field(default=False, description="Magnifier; mutually exclusive with voiceview.")
    color_inversion: bool = Field(default=False, description="Invert display colors.")
    color_correction: str = Field(default="off", description="off | deuteranomaly | protanomaly | tritanomaly.")


class HearingSettings(BaseModel):
    """Hearing accessibility settings on the Echo Show 8."""
    closed_captioning: bool = Field(default=False, description="Closed captioning for on-screen media.")
    alexa_captions: bool = Field(default=False, description="Captions for Alexa's spoken responses.")
    call_captioning: bool = Field(default=False, description="Captioning during calls.")
    real_time_text: bool = Field(default=False, description="Real-time text for calls.")
    caption_preferences: Dict[str, Union[str, float, int]] = Field(
        default_factory=lambda: {
            "text_size": "large",
            "font": "Default",
            "text_color": "white",
            "background_opacity": 0.8,
        },
        description="Caption styling: text_size, font, text_color, background_opacity.",
    )


class SpeechSettings(BaseModel):
    """Speech accessibility settings on the Echo Show 8."""
    preferred_speaking_rate: int = Field(default=0, ge=-2, le=4, description="Speech speed, -2..+4; -2 slowest, +4 fastest.")
    adaptive_listening: bool = Field(default=True, description="Gives users more time to finish speaking; extends the response window.")
    tap_to_alexa: bool = Field(default=False, description="Touch alternative to speaking.")


class AccessibilitySettings(BaseModel):
    """Grouped accessibility settings snapshot for the device/session."""
    vision: VisionSettings = Field(default_factory=VisionSettings, description="Vision settings.")
    hearing: HearingSettings = Field(default_factory=HearingSettings, description="Hearing settings.")
    speech: SpeechSettings = Field(default_factory=SpeechSettings, description="Speech settings.")


class EchoDevice(BaseModel):
    """The configured Echo Show 8 under test."""
    device_id: str = Field(..., description="Unique primary key, e.g. ECHO-8-001.")
    model: str = Field(default="Echo Show 8", description="Fixed device model.")
    generation: int = Field(default=3, description="Device generation (2023).")
    serial_number: str = Field(default="SN-12345", description="Physical serial number.")
    online: bool = Field(default=True, description="Whether commands work.")
    wake_word: str = Field(default="Alexa", description="Fixed wake word.")
    mic_muted: bool = Field(default=False, description="Privacy indicator; muted device cannot hear speech.")
    camera_covered: bool = Field(default=False, description="Camera shutter privacy indicator.")
    red_light: bool = Field(default=False, description="Privacy indicator for mic/camera off.")
    blue_light: bool = Field(default=False, description="Privacy indicator for assistant active.")
    firmware: str = Field(default="Fire OS 8", description="Current firmware version.")
    accessibility: AccessibilitySettings = Field(default_factory=AccessibilitySettings, description="Applied AccessibilitySettings object.")


class MuseumSkill(BaseModel):
    """The museum-guide Alexa skill under test."""
    skill_id: str = Field(..., description="Skill identifier, e.g. amzn1.ask.skill.museum-guide-lab.")
    invocation_name: str = Field(default="museum guide", description="Alexa invocation phrase.")
    docent_name: str = Field(default="Rosa", description="In-skill guide character.")
    locale: str = Field(default="en-US", description="Skill locale.")
    intents: List[str] = Field(default_factory=list, description="Custom-skill intents.")
    mishear_notes: List[str] = Field(default_factory=list, description="Documented confusable pairs, e.g. exhibit vs exit.")


class Exhibit(BaseModel):
    """One museum audio-guide stop."""
    stop_id: str = Field(..., description="Unique stop primary key, e.g. gallery-01.")
    stop_number: int = Field(..., ge=1, description="Physical guide stop number.")
    gallery_name: str = Field(..., description="Gallery or collection name.")
    title: str = Field(..., description="Exhibit title.")
    narrator_script: str = Field(default="", description="Docent's spoken commentary for the stop.")
    audio_length_sec: int = Field(default=0, ge=0, description="Audio track length in seconds.")


class PhrasingVariant(BaseModel):
    """Alternate wording for a scripted prompt."""
    variant: str = Field(..., description="Variant label, e.g. A or B.")
    task_text: Optional[str] = Field(default=None, description="Alternate task instruction text.")
    expected_utterance: str = Field(..., description="Canonical utterance for this variant.")
    target_intent: str = Field(..., description="Intended NLU intent for this variant.")
    target_slots: Dict[str, str] = Field(default_factory=dict, description="Intended slot values.")
    mishear_trigger: Optional[str] = Field(default=None, description="Phrase that deterministically triggers the documented mishear.")


class PromptItem(BaseModel):
    """One scripted prompt in the timed session script."""
    item_id: str = Field(..., description="Unique item primary key, conventionally p1..p8.")
    order: int = Field(..., ge=1, description="Position in the script.")
    scheduled_offset_sec: int = Field(..., ge=0, description="Seconds after session start when the prompt is due.")
    task_text: str = Field(..., description="Task instruction the facilitator reads.")
    expected_utterance: str = Field(..., description="Canonical participant utterance.")
    target_intent: str = Field(..., description="Intended NLU resolution.")
    target_slots: Dict[str, str] = Field(default_factory=dict, description="Intended slot values.")
    phrasing_variants: List[PhrasingVariant] = Field(default_factory=list, description="Alternate wording options.")
    response_window_sec: int = Field(default=8, ge=1, description="Per-item response window override in seconds.")
    recovery_protocol: str = Field(default="reprompt -> rephrase -> confirm -> escalate", description="Allowed recovery action chain.")
    max_retries: int = Field(default=3, ge=1, description="Maximum consecutive dialog-error recovery attempts.")


class SessionScript(BaseModel):
    """The timed usability-test protocol."""
    script_id: str = Field(..., description="Unique script primary key, e.g. script-gallery-tour-v1.")
    title: str = Field(default="Gallery Tour", description="Human-readable script title.")
    default_response_window_sec: int = Field(default=8, ge=1, description="Default open-microphone window in seconds.")
    items: List[PromptItem] = Field(default_factory=list, description="Ordered PromptItems.")


class UsabilitySession(BaseModel):
    """One scheduled usability session."""
    session_id: str = Field(..., description="Unique session primary key, e.g. US-2026-04-17-001.")
    facilitator: str = Field(default="Kevin", description="Session facilitator.")
    participant_id: str = Field(..., description="Foreign key to Participant.")
    script_id: str = Field(..., description="Foreign key to SessionScript.")
    device_id: str = Field(..., description="Foreign key to EchoDevice.")
    status: str = Field(default="scheduled", description="scheduled -> in_progress -> completed | aborted.")
    accessibility_snapshot: AccessibilitySettings = Field(default_factory=AccessibilitySettings, description="Device accessibility settings copied at session creation.")
    started_at: Optional[str] = Field(default=None, description="ISO start time; null until start_session succeeds.")
    completed_at: Optional[str] = Field(default=None, description="ISO end time; set when the session completes or aborts.")


class InteractionTurn(BaseModel):
    """The record of one voice exchange and its result."""
    turn_id: str = Field(..., description="Unique turn primary key, e.g. T-1.")
    session_id: str = Field(..., description="Foreign key to UsabilitySession.")
    item_id: str = Field(..., description="Foreign key to PromptItem.")
    scheduled_at: str = Field(..., description="ISO due time for the prompt.")
    issued_at: str = Field(..., description="ISO time the facilitator issued the prompt.")
    pacing: str = Field(default="on_time", description="on_time | early | late.")
    utterance_heard: str = Field(default="", description="ASR transcript; what the system actually heard.")
    expected_utterance: str = Field(default="", description="Canonical utterance expected for the item.")
    recognized_intent: str = Field(default="n/a", description="NLU intent resolution, or n/a.")
    recognized_slots: Dict[str, str] = Field(default_factory=dict, description="Resolved slot values.")
    expected_intent: str = Field(default="", description="Target intent for the item.")
    expected_slots: Dict[str, str] = Field(default_factory=dict, description="Expected slot values.")
    match: str = Field(default="success", description="success | mishear | fallback | low_confidence | no_input | wrong_wake.")
    mishear_type: Optional[str] = Field(default=None, description="false_accept | low_confidence | timeout | out_of_domain when not success.")
    confidence: str = Field(default="high", description="ASR/NLU confidence: low | medium | high.")
    alexa_response: str = Field(default="", description="Spoken skill output.")
    display_content: Dict[str, Union[str, bool]] = Field(default_factory=dict, description="APL/display content; caption_text when captioning is on.")
    latency_ms: int = Field(default=0, ge=0, description="Simulated pipeline latency in milliseconds.")
    responded_within_window: bool = Field(default=True, description="Whether the utterance arrived inside the response window.")
    recovery_attempts: int = Field(default=0, ge=0, description="Number of recovery actions already applied to the item.")
    outcome: str = Field(default="passed", description="passed | recovered | failed | escalated | awaiting_recovery.")


class RecoveryEvent(BaseModel):
    """A mishear recovery action applied by the facilitator or the skill."""
    recovery_id: str = Field(..., description="Unique recovery primary key, e.g. R-1.")
    turn_id: str = Field(..., description="Foreign key to the misheard InteractionTurn.")
    item_id: str = Field(..., description="Foreign key to PromptItem.")
    mishear_type: str = Field(default="false_accept", description="low_confidence | false_accept | timeout | out_of_domain.")
    action: str = Field(..., description="reprompt | rephrase | confirm | fallback | escalate.")
    detail: str = Field(default="", description="Content of the action, e.g. the reprompt text.")
    at: str = Field(..., description="ISO timestamp of the recovery action.")
    success: bool = Field(default=False, description="Whether the following turn matched after recovery.")


PayloadValue = Union[str, int, float, bool, List[str], Dict[str, str], None]


class ObservationLogEntry(BaseModel):
    """One immutable, append-only raw observation log entry."""
    log_id: int = Field(..., ge=1, description="Auto-incrementing primary key.")
    session_id: str = Field(..., description="Foreign key to UsabilitySession.")
    at: str = Field(..., description="ISO 8601 timestamp.")
    source: str = Field(..., description="participant | alexa | skill | facilitator | system.")
    event_type: str = Field(..., description="session_event | prompt_issued | user_utterance | asr_result | intent_resolved | skill_response | mishear_detected | recovery | facilitator_note.")
    payload: Dict[str, PayloadValue] = Field(default_factory=dict, description="Raw verbatim JSON payload.")


class RecognitionRule(BaseModel):
    """Deterministic ASR/NLU simulation table row."""
    rule_id: str = Field(..., description="Unique rule primary key.")
    trigger_phrase: str = Field(..., description="Normalized spoken form that activates the rule.")
    asr_transcript: str = Field(..., description="What ASR produces; possibly misheard from the trigger.")
    confidence: str = Field(default="high", description="low | medium | high.")
    resolved_intent: str = Field(default="n/a", description="NLU intent or n/a.")
    resolved_slots: Dict[str, str] = Field(default_factory=dict, description="Resolved slots.")
    error_type: str = Field(default="none", description="none | false_accept | low_confidence | out_of_domain | no_input.")
    condition: Dict[str, Union[str, bool]] = Field(default_factory=dict, description="Optional condition for rule activation.")


class ItemRuntimeState(BaseModel):
    """Internal per-session per-item lifecycle state (not a public entity)."""
    item_id: str = Field(..., description="PromptItem primary key.")
    state: str = Field(default="pending", description="pending | awaiting_response | awaiting_recovery | passed | recovered | failed | escalated.")
    phrasing_variant: str = Field(default="A", description="Active phrasing variant label.")
    task_text: str = Field(default="", description="Active task instruction text.")
    expected_utterance: str = Field(default="", description="Active canonical utterance.")
    target_intent: str = Field(default="", description="Active target intent.")
    target_slots: Dict[str, str] = Field(default_factory=dict, description="Active target slots.")
    pacing: Optional[str] = Field(default=None, description="Pacing computed when the prompt was issued.")
    recovery_attempts: int = Field(default=0, ge=0, description="Recovery actions applied so far.")
    recovery_context: Optional[str] = Field(default=None, description="reprompt | rephrase | confirm | fallback when a recovery window is open.")
    issued_at: Optional[str] = Field(default=None, description="ISO time the prompt was issued.")
    window_end_at: Optional[str] = Field(default=None, description="ISO time the response window closes.")
    active_turn_id: Optional[str] = Field(default=None, description="Latest InteractionTurn for the item.")
    last_recovery_id: Optional[str] = Field(default=None, description="Most recent RecoveryEvent for the item.")
    last_misheard_turn_id: Optional[str] = Field(default=None, description="Most recent misheard turn awaiting recovery.")


# ---------------------------------------------------------------------------
# Seed data factories
# ---------------------------------------------------------------------------

def _default_exhibits() -> List[Exhibit]:
    return [
        Exhibit(stop_id="gallery-01", stop_number=1, gallery_name="Vintage Radio Commercials", title="Alka-Seltzer — Speedy's Jingle", narrator_script="Radio advertising made Alka-Seltzer a household name. Speedy's cheerful jingle sold relief by the tune.", audio_length_sec=42),
        Exhibit(stop_id="gallery-02", stop_number=2, gallery_name="Vintage Radio Commercials", title="Camel Cigarettes — March of Time", narrator_script="This commercial borrowed the March of Time newsreel style to sell cigarettes with authority.", audio_length_sec=38),
        Exhibit(stop_id="gallery-03", stop_number=3, gallery_name="Vintage Radio Commercials", title="Armour Hot Dogs — Dinner Bell", narrator_script="The dinner bell called families to Armour Star Franks, a jingle that rang for decades.", audio_length_sec=35),
        Exhibit(stop_id="gallery-04", stop_number=4, gallery_name="Vintage Radio Commercials", title="Columbia Records — 45 RPM Intro", narrator_script="Columbia introduced the 45 RPM record with a spoken intro that became part of the sound of an era.", audio_length_sec=47),
        Exhibit(stop_id="gallery-05", stop_number=5, gallery_name="Great Speeches", title="FDR — Day of Infamy (excerpt)", narrator_script="President Roosevelt addresses Congress after the attack on Pearl Harbor.", audio_length_sec=61),
        Exhibit(stop_id="gallery-06", stop_number=6, gallery_name="Great Speeches", title="JFK — Moon Address (excerpt)", narrator_script="President Kennedy challenges the nation to reach the moon before the decade is out.", audio_length_sec=55),
        Exhibit(stop_id="gallery-07", stop_number=7, gallery_name="Sound Effects", title="Steam Locomotive 4472", narrator_script="The whistle and churn of the preserved Flying Scotsman locomotive.", audio_length_sec=29),
        Exhibit(stop_id="gallery-08", stop_number=8, gallery_name="Sound Effects", title="Analog Telephone Ring", narrator_script="The mechanical bell of a rotary-era telephone.", audio_length_sec=18),
        Exhibit(stop_id="gallery-09", stop_number=9, gallery_name="Musical Instruments", title="The Theremin", narrator_script="One of the first electronic instruments, played without being touched.", audio_length_sec=33),
        Exhibit(stop_id="gallery-10", stop_number=10, gallery_name="Musical Instruments", title="Harpsichord Prelude", narrator_script="A plucked-string prelude from the Baroque era.", audio_length_sec=41),
        Exhibit(stop_id="gallery-11", stop_number=11, gallery_name="Spoken Word", title="Opening of the Museum", narrator_script="The museum's recorded opening announcement.", audio_length_sec=26),
        Exhibit(stop_id="gallery-12", stop_number=12, gallery_name="Spoken Word", title="How to Tour by Voice", narrator_script="A short guide to touring hands-free with your voice.", audio_length_sec=31),
    ]


def _default_skill() -> MuseumSkill:
    return MuseumSkill(
        skill_id="amzn1.ask.skill.museum-guide-lab",
        invocation_name="museum guide",
        docent_name="Rosa",
        locale="en-US",
        intents=[
            "LaunchRequest", "NextStopIntent", "StopInfoIntent", "RepeatIntent",
            "AMAZON.HelpIntent", "AMAZON.StopIntent", "AMAZON.CancelIntent",
            "AMAZON.FallbackIntent",
        ],
        mishear_notes=[
            "Alexa easily confuses 'exhibit' with 'exit'; the skill refers to exhibits as 'galleries'.",
            "Short single words ('next', 'gallery', 'return') are low-confidence or confusable.",
        ],
    )


def _default_rules() -> List[RecognitionRule]:
    return [
        RecognitionRule(rule_id="r1", trigger_phrase="alexa open museum guide", asr_transcript="alexa open museum guide", confidence="high", resolved_intent="LaunchRequest", resolved_slots={}, error_type="none", condition={}),
        RecognitionRule(rule_id="r2", trigger_phrase="alexa tell rosa about the first gallery", asr_transcript="alexa tell rosa about the first gallery", confidence="high", resolved_intent="StopInfoIntent", resolved_slots={"stop": "gallery-01"}, error_type="none", condition={}),
        RecognitionRule(rule_id="r3", trigger_phrase="alexa tell rosa about the exhibit", asr_transcript="alexa tell rosa about the exit", confidence="high", resolved_intent="AMAZON.FallbackIntent", resolved_slots={}, error_type="false_accept", condition={}),
        RecognitionRule(rule_id="r4", trigger_phrase="tell rosa about the exhibit", asr_transcript="tell rosa about the exit", confidence="high", resolved_intent="AMAZON.FallbackIntent", resolved_slots={}, error_type="false_accept", condition={}),
        RecognitionRule(rule_id="r5", trigger_phrase="tell rosa about the gallery", asr_transcript="tell rosa about the gallery", confidence="high", resolved_intent="StopInfoIntent", resolved_slots={"stop": "gallery-01"}, error_type="none", condition={}),
        RecognitionRule(rule_id="r6", trigger_phrase="next stop", asr_transcript="next stop", confidence="high", resolved_intent="NextStopIntent", resolved_slots={}, error_type="none", condition={}),
        RecognitionRule(rule_id="r7", trigger_phrase="next", asr_transcript="next", confidence="low", resolved_intent="n/a", resolved_slots={}, error_type="low_confidence", condition={}),
        RecognitionRule(rule_id="r8", trigger_phrase="repeat that", asr_transcript="repeat that", confidence="high", resolved_intent="RepeatIntent", resolved_slots={}, error_type="none", condition={}),
        RecognitionRule(rule_id="r9", trigger_phrase="return", asr_transcript="repeat", confidence="medium", resolved_intent="RepeatIntent", resolved_slots={}, error_type="false_accept", condition={}),
        RecognitionRule(rule_id="r10", trigger_phrase="gallery", asr_transcript="galley", confidence="medium", resolved_intent="AMAZON.FallbackIntent", resolved_slots={}, error_type="false_accept", condition={}),
        RecognitionRule(rule_id="r11", trigger_phrase="alexa go back", asr_transcript="alexa go back", confidence="high", resolved_intent="AMAZON.CancelIntent", resolved_slots={}, error_type="none", condition={}),
        RecognitionRule(rule_id="r12", trigger_phrase="alexa help", asr_transcript="alexa help", confidence="high", resolved_intent="AMAZON.HelpIntent", resolved_slots={}, error_type="none", condition={}),
        RecognitionRule(rule_id="r13", trigger_phrase="tell me about the whales", asr_transcript="tell me about the whales", confidence="high", resolved_intent="AMAZON.FallbackIntent", resolved_slots={}, error_type="out_of_domain", condition={}),
        RecognitionRule(rule_id="r14", trigger_phrase="alexa tell rosa about the second gallery", asr_transcript="alexa tell rosa about the second gallery", confidence="high", resolved_intent="StopInfoIntent", resolved_slots={"stop": "gallery-02"}, error_type="none", condition={}),
        RecognitionRule(rule_id="r15", trigger_phrase="alexa tell rosa about the third gallery", asr_transcript="", confidence="low", resolved_intent="n/a", resolved_slots={}, error_type="no_input", condition={"adaptive_listening": False, "pace": "fast"}),
        RecognitionRule(rule_id="r16", trigger_phrase="theres nothing there", asr_transcript="theres nothing there", confidence="low", resolved_intent="n/a", resolved_slots={}, error_type="low_confidence", condition={}),
        RecognitionRule(rule_id="r17", trigger_phrase="alexa stop", asr_transcript="alexa stop", confidence="high", resolved_intent="AMAZON.StopIntent", resolved_slots={}, error_type="none", condition={}),
        RecognitionRule(rule_id="r18", trigger_phrase="stop", asr_transcript="stop", confidence="high", resolved_intent="AMAZON.StopIntent", resolved_slots={}, error_type="none", condition={}),
        RecognitionRule(rule_id="r19", trigger_phrase="yes", asr_transcript="yes", confidence="high", resolved_intent="AMAZON.YesIntent", resolved_slots={}, error_type="none", condition={}),
        RecognitionRule(rule_id="r20", trigger_phrase="no", asr_transcript="no", confidence="high", resolved_intent="AMAZON.NoIntent", resolved_slots={}, error_type="none", condition={}),
        RecognitionRule(rule_id="r21", trigger_phrase="alexa tell rosa about the third gallery", asr_transcript="alexa tell rosa about the third gallery", confidence="high", resolved_intent="StopInfoIntent", resolved_slots={"stop": "gallery-03"}, error_type="none", condition={}),
    ]


def _default_devices() -> Dict[str, EchoDevice]:
    return {
        "ECHO-8-001": EchoDevice(
            device_id="ECHO-8-001",
            model="Echo Show 8",
            generation=3,
            serial_number="SN-12345",
            online=True,
            wake_word="Alexa",
            mic_muted=False,
            camera_covered=False,
            red_light=False,
            blue_light=False,
            firmware="Fire OS 8",
            accessibility=AccessibilitySettings(),
        )
    }


def _default_devices_applied() -> Dict[str, bool]:
    return {"ECHO-8-001": True}


def _default_scripts() -> Dict[str, SessionScript]:
    protocol = "reprompt -> rephrase -> confirm -> escalate"
    items = [
        PromptItem(
            item_id="p1", order=1, scheduled_offset_sec=0,
            task_text="Say 'Alexa, open museum guide' to start the tour.",
            expected_utterance="alexa open museum guide", target_intent="LaunchRequest", target_slots={},
            phrasing_variants=[PhrasingVariant(variant="A", task_text="Say 'Alexa, open museum guide' to start the tour.", expected_utterance="alexa open museum guide", target_intent="LaunchRequest", target_slots={})],
            response_window_sec=8, recovery_protocol=protocol, max_retries=3,
        ),
        PromptItem(
            item_id="p2", order=2, scheduled_offset_sec=120,
            task_text="Ask the guide about the first gallery.",
            expected_utterance="alexa tell rosa about the first gallery", target_intent="StopInfoIntent", target_slots={"stop": "gallery-01"},
            phrasing_variants=[
                PhrasingVariant(variant="A", task_text="Ask the guide about the first gallery.", expected_utterance="alexa tell rosa about the first gallery", target_intent="StopInfoIntent", target_slots={"stop": "gallery-01"}),
                PhrasingVariant(variant="B", task_text="Ask Rosa about the exhibit.", expected_utterance="alexa tell rosa about the exhibit", target_intent="StopInfoIntent", target_slots={"stop": "gallery-01"}, mishear_trigger="exhibit"),
            ],
            response_window_sec=8, recovery_protocol=protocol, max_retries=3,
        ),
        PromptItem(
            item_id="p3", order=3, scheduled_offset_sec=240,
            task_text="Say 'next stop' to move on.",
            expected_utterance="next stop", target_intent="NextStopIntent", target_slots={},
            phrasing_variants=[PhrasingVariant(variant="A", task_text="Say 'next stop' to move on.", expected_utterance="next stop", target_intent="NextStopIntent", target_slots={})],
            response_window_sec=8, recovery_protocol=protocol, max_retries=3,
        ),
        PromptItem(
            item_id="p4", order=4, scheduled_offset_sec=360,
            task_text="Ask the guide about the second gallery.",
            expected_utterance="alexa tell rosa about the second gallery", target_intent="StopInfoIntent", target_slots={"stop": "gallery-02"},
            phrasing_variants=[PhrasingVariant(variant="A", task_text="Ask the guide about the second gallery.", expected_utterance="alexa tell rosa about the second gallery", target_intent="StopInfoIntent", target_slots={"stop": "gallery-02"})],
            response_window_sec=8, recovery_protocol=protocol, max_retries=3,
        ),
        PromptItem(
            item_id="p5", order=5, scheduled_offset_sec=480,
            task_text="Ask the guide about the third gallery.",
            expected_utterance="alexa tell rosa about the third gallery", target_intent="StopInfoIntent", target_slots={"stop": "gallery-03"},
            phrasing_variants=[PhrasingVariant(variant="A", task_text="Ask the guide about the third gallery.", expected_utterance="alexa tell rosa about the third gallery", target_intent="StopInfoIntent", target_slots={"stop": "gallery-03"})],
            response_window_sec=8, recovery_protocol=protocol, max_retries=3,
        ),
        PromptItem(
            item_id="p6", order=6, scheduled_offset_sec=600,
            task_text="Ask for help.",
            expected_utterance="alexa help", target_intent="AMAZON.HelpIntent", target_slots={},
            phrasing_variants=[PhrasingVariant(variant="A", task_text="Ask for help.", expected_utterance="alexa help", target_intent="AMAZON.HelpIntent", target_slots={})],
            response_window_sec=8, recovery_protocol=protocol, max_retries=3,
        ),
        PromptItem(
            item_id="p7", order=7, scheduled_offset_sec=720,
            task_text="Say 'repeat that'.",
            expected_utterance="repeat that", target_intent="RepeatIntent", target_slots={},
            phrasing_variants=[PhrasingVariant(variant="A", task_text="Say 'repeat that'.", expected_utterance="repeat that", target_intent="RepeatIntent", target_slots={})],
            response_window_sec=8, recovery_protocol=protocol, max_retries=3,
        ),
        PromptItem(
            item_id="p8", order=8, scheduled_offset_sec=840,
            task_text="Say 'stop' to end the tour.",
            expected_utterance="alexa stop", target_intent="AMAZON.StopIntent", target_slots={},
            phrasing_variants=[PhrasingVariant(variant="A", task_text="Say 'stop' to end the tour.", expected_utterance="alexa stop", target_intent="AMAZON.StopIntent", target_slots={})],
            response_window_sec=8, recovery_protocol=protocol, max_retries=3,
        ),
    ]
    return {
        "script-gallery-tour-v1": SessionScript(
            script_id="script-gallery-tour-v1",
            title="Gallery Tour",
            default_response_window_sec=8,
            items=items,
        )
    }


class MuseumGuideUsabilitySessionState(BaseModel):
    """Top-level scenario model holding the complete environment state."""
    current_time: str = Field(default="2026-04-17T10:00:00Z", description="Simulated current time (ISO 8601).")
    participants: Dict[str, Participant] = Field(default_factory=dict, description="Registered participants by participant_id.")
    devices: Dict[str, EchoDevice] = Field(default_factory=_default_devices, description="Echo Show devices by device_id.")
    devices_accessibility_applied: Dict[str, bool] = Field(default_factory=_default_devices_applied, description="Whether accessibility is fully applied per device.")
    scripts: Dict[str, SessionScript] = Field(default_factory=_default_scripts, description="Available session scripts by script_id.")
    sessions: Dict[str, UsabilitySession] = Field(default_factory=dict, description="Usability sessions by session_id.")
    turns: Dict[str, InteractionTurn] = Field(default_factory=dict, description="Interaction turns by turn_id.")
    recoveries: Dict[str, RecoveryEvent] = Field(default_factory=dict, description="Recovery events by recovery_id.")
    observation_logs: Dict[str, List[ObservationLogEntry]] = Field(default_factory=dict, description="Append-only observation log per session.")
    exhibits: List[Exhibit] = Field(default_factory=_default_exhibits, description="Seeded museum guide stops.")
    skill: MuseumSkill = Field(default_factory=_default_skill, description="The museum-guide skill under test.")
    recognition_rules: List[RecognitionRule] = Field(default_factory=_default_rules, description="Deterministic ASR/NLU rules.")
    item_runtime: Dict[str, Dict[str, ItemRuntimeState]] = Field(default_factory=dict, description="Per-session per-item lifecycle state.")
    session_current_stops: Dict[str, int] = Field(default_factory=dict, description="Current guide stop number per session.")
    session_last_responses: Dict[str, str] = Field(default_factory=dict, description="Last skill response text per session.")
    session_skill_open: Dict[str, bool] = Field(default_factory=dict, description="Whether the skill is open per session.")
    turn_counter: int = Field(default=0, ge=0, description="Deterministic turn counter.")
    recovery_counter: int = Field(default=0, ge=0, description="Deterministic recovery counter.")
    log_counter: int = Field(default=0, ge=0, description="Deterministic observation log counter.")
    session_counter: int = Field(default=0, ge=0, description="Deterministic session counter.")


DATABASE_SCHEMA = [
    Participant,
    VisionSettings,
    HearingSettings,
    SpeechSettings,
    AccessibilitySettings,
    EchoDevice,
    MuseumSkill,
    Exhibit,
    PhrasingVariant,
    PromptItem,
    SessionScript,
    UsabilitySession,
    InteractionTurn,
    RecoveryEvent,
    ObservationLogEntry,
    RecognitionRule,
    ItemRuntimeState,
    MuseumGuideUsabilitySessionState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class MuseumGuideUsabilitySession:
    """Scripted voice-interaction usability lab on a configured Echo Show 8."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MuseumGuideUsabilitySessionState(**config)

    # -- helpers -----------------------------------------------------------

    def _error(self, code: str, message: str) -> dict:
        return {"error": {"code": code, "message": message}}

    def _append_log(self, session_id: str, source: str, event_type: str, payload: dict, at: Optional[str] = None) -> ObservationLogEntry:
        self.config.log_counter += 1
        entry = ObservationLogEntry(
            log_id=self.config.log_counter,
            session_id=session_id,
            at=at or self.config.current_time,
            source=source,
            event_type=event_type,
            payload=payload,
        )
        self.config.observation_logs.setdefault(session_id, []).append(entry)
        return entry

    def _normalize(self, utterance: str) -> str:
        s = str(utterance).lower()
        s = re.sub(r"[^a-z0-9\s]", "", s)
        s = re.sub(r"\s+", " ", s).strip()
        return s

    def _exhibit_by_stop_id(self, stop_id: str) -> Optional[Exhibit]:
        for e in self.config.exhibits:
            if e.stop_id == stop_id:
                return e
        return None

    def _exhibit_by_stop_number(self, number: int) -> Optional[Exhibit]:
        for e in self.config.exhibits:
            if e.stop_number == number:
                return e
        return None

    def _cardinal(self, n: int) -> str:
        return _CARDINAL_WORDS.get(n, str(n))

    def _ordinal(self, n: int) -> str:
        return _ORDINAL_WORDS.get(n, str(n))

    def _pick_variant(self, item: PromptItem, variant_label: str) -> PhrasingVariant:
        for v in item.phrasing_variants:
            if v.variant == variant_label:
                return v
        if item.phrasing_variants:
            return item.phrasing_variants[0]
        return PhrasingVariant(
            variant="A",
            task_text=item.task_text,
            expected_utterance=item.expected_utterance,
            target_intent=item.target_intent,
            target_slots=item.target_slots,
        )

    def _next_variant(self, item: PromptItem, current_variant: str) -> PhrasingVariant:
        if not item.phrasing_variants:
            return self._pick_variant(item, "A")
        candidates = [v for v in item.phrasing_variants if v.variant != current_variant]
        if candidates:
            triggered = [v for v in candidates if v.mishear_trigger]
            if triggered:
                return triggered[0]
            return candidates[0]
        return item.phrasing_variants[0]

    def _protocol_list(self, item: PromptItem) -> List[str]:
        return [p.strip() for p in item.recovery_protocol.split("->")]

    def _slots_match(self, recognized: Dict[str, str], expected: Dict[str, str]) -> bool:
        for key, val in expected.items():
            if recognized.get(key) != val:
                return False
        return True

    def _current_pace(self, st: ItemRuntimeState) -> str:
        if st.issued_at:
            gap = (_parse_iso(self.config.current_time) - _parse_iso(st.issued_at)).total_seconds()
            return "fast" if gap <= 4 else "normal"
        return "normal"

    def _rule_condition_holds(self, rule: RecognitionRule, session: UsabilitySession, st: ItemRuntimeState) -> bool:
        if not rule.condition:
            return True
        for key, val in rule.condition.items():
            if key == "adaptive_listening":
                if session.accessibility_snapshot.speech.adaptive_listening != val:
                    return False
            elif key == "pace":
                if self._current_pace(st) != val:
                    return False
            else:
                return False
        return True

    def _current_item_state(self, session_id: str):
        session = self.config.sessions[session_id]
        script = self.config.scripts[session.script_id]
        runtime = self.config.item_runtime.get(session_id, {})
        for item in script.items:
            st = runtime.get(item.item_id)
            if st is None:
                continue
            if st.state in ("pending", "awaiting_response", "awaiting_recovery"):
                return item, st
        return None, None

    def _all_items_terminal(self, session_id: str) -> bool:
        runtime = self.config.item_runtime.get(session_id, {})
        for st in runtime.values():
            if st.state not in ("passed", "recovered", "failed", "escalated"):
                return False
        return True

    def _captioning_on(self, session: UsabilitySession) -> bool:
        h = session.accessibility_snapshot.hearing
        return h.alexa_captions or h.closed_captioning

    def _latency(self, match: str, intent: str) -> int:
        base = {
            "LaunchRequest": 214,
            "StopInfoIntent": 196,
            "NextStopIntent": 201,
            "RepeatIntent": 178,
            "AMAZON.HelpIntent": 192,
            "AMAZON.StopIntent": 165,
            "AMAZON.CancelIntent": 170,
            "AMAZON.FallbackIntent": 188,
            "AMAZON.YesIntent": 172,
            "AMAZON.NoIntent": 168,
            "n/a": 240,
        }.get(intent, 190)
        if match == "no_input":
            return 300
        return base + (self.config.turn_counter % 3)

    def _request_payload(self, session_id: str, turn_id: str, intent_name: str, slots: Dict[str, str], at: str) -> dict:
        session = self.config.sessions[session_id]
        skill = self.config.skill
        seq = self.config.turn_counter
        is_new = not self.config.session_skill_open.get(session_id, False)
        return {
            "session": {
                "sessionId": f"SessionId.{session_id}-0000-0000-{seq:04d}",
                "application": {"applicationId": skill.skill_id},
                "attributes": {},
                "user": {"userId": "amzn1.ask.account.XXXXXX"},
                "new": is_new,
            },
            "request": {
                "type": "IntentRequest",
                "requestId": f"EdwRequestId.{turn_id}-0000-0000-{seq:08d}",
                "timestamp": at,
                "intent": {"name": intent_name, "slots": slots},
                "locale": skill.locale,
            },
            "version": "1.0",
        }

    def _voiceview_text(self, item: PromptItem, st: ItemRuntimeState) -> str:
        ex = self._exhibit_by_stop_id(st.target_slots.get("stop", ""))
        if ex:
            return f"VoiceView: {ex.gallery_name}. {ex.title}."
        return f"VoiceView: {item.task_text}"

    def _build_response(self, session: UsabilitySession, item: PromptItem, st: ItemRuntimeState, match: str, recognized_intent: str, recognized_slots: Dict[str, str], confidence: str):
        if match == "success":
            if recognized_intent == "LaunchRequest":
                return "Welcome to the Museum Guide. I'm Rosa, your docent. Say, next stop, to begin the tour.", "launch"
            if recognized_intent == "StopInfoIntent":
                stop_id = recognized_slots.get("stop") or st.target_slots.get("stop", "")
                ex = self._exhibit_by_stop_id(stop_id)
                if ex:
                    return f"Gallery {self._cardinal(ex.stop_number)}. {ex.gallery_name}. {ex.title}.", "stop_info"
                return f"Stop {stop_id}.", "stop_info"
            if recognized_intent == "NextStopIntent":
                current = self.config.session_current_stops.get(session.session_id, 0)
                nxt = current + 1
                ex = self._exhibit_by_stop_number(nxt)
                if ex:
                    return f"Next stop. {self._cardinal(ex.stop_number)}. {ex.gallery_name}. {ex.title}.", "next_stop"
                return f"Next stop. Stop {nxt}.", "next_stop"
            if recognized_intent == "RepeatIntent":
                last = self.config.session_last_responses.get(session.session_id, "")
                if last:
                    return f"Repeating. {last}", "repeat"
                return "Repeating. You can say, next stop, or ask about a gallery.", "repeat"
            if recognized_intent == "AMAZON.HelpIntent":
                return "You can say, next stop, ask about a gallery, or say stop to end the tour.", "help"
            if recognized_intent == "AMAZON.StopIntent":
                return "Goodbye. Thanks for visiting the Museum Guide.", "stop"
            if recognized_intent == "AMAZON.CancelIntent":
                return "Cancelled. Say, next stop, to continue, or say stop to end.", "cancel"
            if recognized_intent == "AMAZON.YesIntent":
                stop_id = st.target_slots.get("stop", "")
                ex = self._exhibit_by_stop_id(stop_id)
                if ex:
                    return f"Gallery {self._cardinal(ex.stop_number)}. {ex.gallery_name}. {ex.title}.", "stop_info"
                return "Okay.", "confirm"
            if recognized_intent == "AMAZON.NoIntent":
                return "Okay. Say, tell Rosa about a gallery, or say next stop.", "confirm"
            return "Okay.", "skill"
        if match == "no_input":
            return "I'm sorry, I didn't hear anything. You can say, tell Rosa about a gallery, or say next stop.", "reprompt"
        if match == "wrong_wake":
            return "I didn't hear the wake word. Please start with, Alexa.", "reprompt"
        if match == "fallback":
            return "I'm sorry, I didn't catch that. Say, tell Rosa about the first gallery, or say next stop.", "fallback"
        if match == "low_confidence":
            return "I'm sorry, I didn't quite catch that. Could you say that again?", "reprompt"
        return "I'm sorry, I didn't catch that. Say, tell Rosa about the first gallery, or say next stop.", "fallback"

    def _profiler_note(self, st: ItemRuntimeState, rule: Optional[RecognitionRule], match: str, recognized_intent: str) -> str:
        if match == "success":
            return f"matched expected intent {st.target_intent}"
        note = f"expected {st.target_intent}; recognized {recognized_intent}"
        if rule is not None and rule.asr_transcript != rule.trigger_phrase:
            note += f"; documented {rule.trigger_phrase}->{rule.asr_transcript} confusion"
        return note

    def _update_skill_context(self, session_id: str, recognized_intent: str, recognized_slots: Dict[str, str], alexa_response: str) -> None:
        self.config.session_last_responses[session_id] = alexa_response
        if recognized_intent == "StopInfoIntent":
            stop_id = recognized_slots.get("stop", "")
            ex = self._exhibit_by_stop_id(stop_id)
            if ex:
                self.config.session_current_stops[session_id] = ex.stop_number
        elif recognized_intent == "NextStopIntent":
            current = self.config.session_current_stops.get(session_id, 0)
            self.config.session_current_stops[session_id] = current + 1

    def _finish_turn(self, session: UsabilitySession, item: PromptItem, st: ItemRuntimeState, utterance: str, normalized: str, rule: Optional[RecognitionRule], match: str, mishear_type: Optional[str], utterance_heard: str, confidence: str, recognized_intent: str, recognized_slots: Dict[str, str], responded_within_window: bool) -> dict:
        session_id = session.session_id
        self.config.turn_counter += 1
        turn_id = f"T-{self.config.turn_counter}"
        speak_at = _add_iso(self.config.current_time, 2)
        response_at = _add_iso(speak_at, 1)
        self.config.current_time = response_at
        scheduled_at = _add_iso(session.started_at, item.scheduled_offset_sec)
        issued_at = st.issued_at or scheduled_at
        alexa_response, display_type = self._build_response(session, item, st, match, recognized_intent, recognized_slots, confidence)
        display_content = {"type": display_type}
        if self._captioning_on(session):
            display_content["caption_text"] = alexa_response
        if session.accessibility_snapshot.vision.voiceview:
            display_content["voiceview_text"] = self._voiceview_text(item, st)
        latency_ms = self._latency(match, recognized_intent)
        if match == "success":
            if st.recovery_attempts > 0 or st.recovery_context is not None:
                outcome = "recovered"
                if st.last_recovery_id and st.last_recovery_id in self.config.recoveries:
                    self.config.recoveries[st.last_recovery_id].success = True
                if st.last_misheard_turn_id and st.last_misheard_turn_id in self.config.turns:
                    self.config.turns[st.last_misheard_turn_id].outcome = "recovered"
            else:
                outcome = "passed"
            st.state = outcome
            st.recovery_context = None
            self.config.session_skill_open[session_id] = True
            self._update_skill_context(session_id, recognized_intent, recognized_slots, alexa_response)
        else:
            st.last_misheard_turn_id = turn_id
            if st.recovery_attempts >= item.max_retries:
                outcome = "failed"
                st.state = "failed"
            else:
                outcome = "awaiting_recovery"
                st.state = "awaiting_recovery"
        turn = InteractionTurn(
            turn_id=turn_id,
            session_id=session_id,
            item_id=item.item_id,
            scheduled_at=scheduled_at,
            issued_at=issued_at,
            pacing=st.pacing or "on_time",
            utterance_heard=utterance_heard,
            expected_utterance=st.expected_utterance,
            recognized_intent=recognized_intent,
            recognized_slots=recognized_slots,
            expected_intent=st.target_intent,
            expected_slots=st.target_slots,
            match=match,
            mishear_type=mishear_type,
            confidence=confidence,
            alexa_response=alexa_response,
            display_content=display_content,
            latency_ms=latency_ms,
            responded_within_window=responded_within_window,
            recovery_attempts=st.recovery_attempts,
            outcome=outcome,
        )
        self.config.turns[turn_id] = turn
        st.active_turn_id = turn_id
        log_entries = []
        log_entries.append(self._append_log(session_id, "participant", "user_utterance", {"spoken": utterance}, at=speak_at))
        log_entries.append(self._append_log(session_id, "alexa", "asr_result", {"transcript": utterance_heard, "confidence": confidence}, at=speak_at))
        log_entries.append(self._append_log(session_id, "skill", "intent_resolved", {"intent": recognized_intent, "slots": recognized_slots, "profiler_note": self._profiler_note(st, rule, match, recognized_intent)}, at=speak_at))
        log_entries.append(self._append_log(session_id, "skill", "skill_response", {"outputSpeech": {"type": "PlainText", "text": alexa_response}}, at=response_at))
        if match != "success":
            log_entries.append(self._append_log(session_id, "system", "mishear_detected", {"turn_id": turn_id, "mishear_type": mishear_type, "recovery_protocol": self._protocol_list(item)}, at=response_at))
        result = {
            "turn": turn.model_dump(),
            "request_payload": self._request_payload(session_id, turn_id, recognized_intent, recognized_slots, speak_at),
        }
        if match != "success":
            result["log"] = [e.model_dump() for e in log_entries]
        return result

    def _wrong_wake_turn(self, session: UsabilitySession, item: PromptItem, st: ItemRuntimeState, normalized: str, utterance: str) -> dict:
        session_id = session.session_id
        self.config.turn_counter += 1
        turn_id = f"T-{self.config.turn_counter}"
        speak_at = _add_iso(self.config.current_time, 2)
        response_at = _add_iso(speak_at, 1)
        self.config.current_time = response_at
        scheduled_at = _add_iso(session.started_at, item.scheduled_offset_sec)
        issued_at = st.issued_at or scheduled_at
        alexa_response = "I didn't hear the wake word. Please start with, Alexa."
        display_content = {"type": "reprompt"}
        if self._captioning_on(session):
            display_content["caption_text"] = alexa_response
        turn = InteractionTurn(
            turn_id=turn_id,
            session_id=session_id,
            item_id=item.item_id,
            scheduled_at=scheduled_at,
            issued_at=issued_at,
            pacing=st.pacing or "on_time",
            utterance_heard=normalized,
            expected_utterance=st.expected_utterance,
            recognized_intent="n/a",
            recognized_slots={},
            expected_intent=st.target_intent,
            expected_slots=st.target_slots,
            match="wrong_wake",
            mishear_type="false_accept",
            confidence="low",
            alexa_response=alexa_response,
            display_content=display_content,
            latency_ms=120 + (self.config.turn_counter % 3),
            responded_within_window=True,
            recovery_attempts=st.recovery_attempts,
            outcome="awaiting_recovery",
        )
        self.config.turns[turn_id] = turn
        st.active_turn_id = turn_id
        st.last_misheard_turn_id = turn_id
        st.state = "awaiting_recovery"
        log_entries = []
        log_entries.append(self._append_log(session_id, "participant", "user_utterance", {"spoken": utterance}, at=speak_at))
        log_entries.append(self._append_log(session_id, "alexa", "asr_result", {"transcript": normalized, "confidence": "low"}, at=speak_at))
        log_entries.append(self._append_log(session_id, "skill", "intent_resolved", {"intent": "n/a", "slots": {}, "profiler_note": f"expected {st.target_intent}; wake word required"}, at=speak_at))
        log_entries.append(self._append_log(session_id, "skill", "skill_response", {"outputSpeech": {"type": "PlainText", "text": alexa_response}}, at=response_at))
        log_entries.append(self._append_log(session_id, "system", "mishear_detected", {"turn_id": turn_id, "mishear_type": "false_accept", "recovery_protocol": self._protocol_list(item)}, at=response_at))
        return {
            "turn": turn.model_dump(),
            "log": [e.model_dump() for e in log_entries],
            "request_payload": self._request_payload(session_id, turn_id, "n/a", {}, speak_at),
        }

    # -- participant tools -------------------------------------------------

    @tool
    def create_participant(self, participant_id: str, name: str, age: int, hearing_profile: str = "typical", vision_profile: str = "typical", speech_profile: str = "typical", preferred_speaking_rate: int = 0, notes: Optional[str] = None) -> dict:
        """Create and store a usability-test participant.

        Args:
            participant_id: Unique participant ID, e.g. P-3001.
            name: Display name.
            age: Age in years, must be at least 18.
            hearing_profile: typical, hard_of_hearing, or deaf.
            vision_profile: typical, low_vision, or blind.
            speech_profile: typical or speech_disability.
            preferred_speaking_rate: Desired Alexa speech speed, -2..+4.
            notes: Optional free-text observer note.

        Returns:
            The created participant, or an INVALID_AGE refusal.
        """
        if age < 18:
            return self._error("INVALID_AGE", "Participant must be at least 18 years old.")
        participant = Participant(
            participant_id=participant_id,
            name=name,
            age=age,
            hearing_profile=hearing_profile,
            vision_profile=vision_profile,
            speech_profile=speech_profile,
            preferred_speaking_rate=preferred_speaking_rate,
            notes=notes,
        )
        self.config.participants[participant_id] = participant
        return {"participant": participant.model_dump()}

    @tool
    def get_participant(self, participant_id: str) -> dict:
        """Return a stored participant.

        Args:
            participant_id: Participant primary key.

        Returns:
            The participant, or a PARTICIPANT_NOT_FOUND refusal.
        """
        participant = self.config.participants.get(participant_id)
        if participant is None:
            return self._error("PARTICIPANT_NOT_FOUND", f"Participant {participant_id} was not found.")
        return {"participant": participant.model_dump()}

    # -- content tools -----------------------------------------------------

    @tool
    def list_exhibits(self) -> dict:
        """Return the seeded museum-guide stops the docent narrates.

        Returns:
            A list of exhibits with stop_number, gallery_name, title, and audio_length_sec.
        """
        exhibits = sorted(self.config.exhibits, key=lambda e: e.stop_number)
        return {
            "exhibits": [
                {
                    "stop_number": e.stop_number,
                    "gallery_name": e.gallery_name,
                    "title": e.title,
                    "audio_length_sec": e.audio_length_sec,
                }
                for e in exhibits
            ]
        }

    @tool
    def get_session_script(self, script_id: str) -> dict:
        """Return a timed session script with all ordered prompt items.

        Args:
            script_id: Script primary key, e.g. script-gallery-tour-v1.

        Returns:
            The script with items, or a SCRIPT_NOT_FOUND refusal.
        """
        script = self.config.scripts.get(script_id)
        if script is None:
            return self._error("SCRIPT_NOT_FOUND", f"Script {script_id} was not found.")
        return script.model_dump()

    @tool
    def list_scripts(self) -> dict:
        """Return the identifiers and titles of every available session script.

        Returns:
            A list of scripts with script_id, title, and item_count.
        """
        scripts = sorted(self.config.scripts.values(), key=lambda s: s.script_id)
        return {
            "scripts": [
                {
                    "script_id": s.script_id,
                    "title": s.title,
                    "item_count": len(s.items),
                }
                for s in scripts
            ]
        }

    # -- session tools -----------------------------------------------------

    @tool
    def create_usability_session(self, participant_id: str, script_id: str, device_id: str, facilitator: str = "Kevin") -> dict:
        """Create a scheduled usability session on a ready, configured device.

        Args:
            participant_id: Participant primary key.
            script_id: SessionScript primary key.
            device_id: EchoDevice primary key.
            facilitator: Usability facilitator name, defaults to Kevin.

        Returns:
            The scheduled session with accessibility snapshot, or a refusal.
        """
        if participant_id not in self.config.participants:
            return self._error("PARTICIPANT_NOT_FOUND", f"Participant {participant_id} was not found.")
        if script_id not in self.config.scripts:
            return self._error("SCRIPT_NOT_FOUND", f"Script {script_id} was not found.")
        device = self.config.devices.get(device_id)
        if device is None or not device.online or device.mic_muted or not self.config.devices_accessibility_applied.get(device_id, False):
            return self._error("DEVICE_NOT_READY", "Device is offline, muted, or accessibility is not fully applied.")
        self.config.session_counter += 1
        session_id = f"US-{_iso_date(self.config.current_time)}-{self.config.session_counter:03d}"
        snapshot = device.accessibility.model_copy(deep=True)
        session = UsabilitySession(
            session_id=session_id,
            facilitator=facilitator,
            participant_id=participant_id,
            script_id=script_id,
            device_id=device_id,
            status="scheduled",
            accessibility_snapshot=snapshot,
        )
        self.config.sessions[session_id] = session
        script = self.config.scripts[script_id]
        runtime = {}
        for item in script.items:
            variant = self._pick_variant(item, "A")
            runtime[item.item_id] = ItemRuntimeState(
                item_id=item.item_id,
                expected_utterance=variant.expected_utterance,
                target_intent=variant.target_intent,
                target_slots=variant.target_slots,
                task_text=variant.task_text or item.task_text,
            )
        self.config.item_runtime[session_id] = runtime
        self.config.session_current_stops[session_id] = 0
        self.config.session_last_responses[session_id] = ""
        self.config.session_skill_open[session_id] = False
        self._append_log(session_id, "system", "session_event", {"status": "scheduled", "session_id": session_id})
        participant = self.config.participants[participant_id]
        return {
            "session": {
                "session_id": session_id,
                "facilitator": facilitator,
                "participant": {
                    "participant_id": participant.participant_id,
                    "name": participant.name,
                    "hearing_profile": participant.hearing_profile,
                },
                "script_id": script_id,
                "status": "scheduled",
                "device_id": device_id,
                "accessibility_snapshot": snapshot.model_dump(),
                "started_at": None,
            }
        }

    @tool
    def list_sessions(self, participant_id: Optional[str] = None, script_id: Optional[str] = None, status: Optional[str] = None) -> dict:
        """Return the identifiers and basic metadata of every usability session.

        Args:
            participant_id: Optional participant filter.
            script_id: Optional script filter.
            status: Optional status filter (scheduled, in_progress, completed, aborted).

        Returns:
            A list of sessions with session_id, status, participant_id, script_id, and device_id.
        """
        sessions = sorted(self.config.sessions.values(), key=lambda s: s.session_id)
        result = []
        for s in sessions:
            if participant_id and s.participant_id != participant_id:
                continue
            if script_id and s.script_id != script_id:
                continue
            if status and s.status != status:
                continue
            result.append({
                "session_id": s.session_id,
                "status": s.status,
                "participant_id": s.participant_id,
                "script_id": s.script_id,
                "device_id": s.device_id,
                "started_at": s.started_at,
                "completed_at": s.completed_at,
            })
        return {"sessions": result}

    @tool
    def start_session(self, session_id: str) -> dict:
        """Open the skill with a LaunchRequest and make the first prompt due.

        Args:
            session_id: Session primary key.

        Returns:
            The in-progress session with welcome message, or SESSION_NOT_SCHEDULED.
        """
        session = self.config.sessions.get(session_id)
        if session is None or session.status != "scheduled":
            return self._error("SESSION_NOT_SCHEDULED", "Session is not in scheduled status.")
        session.status = "in_progress"
        session.started_at = self.config.current_time
        self._append_log(session_id, "system", "session_event", {"status": "in_progress", "started_at": session.started_at})
        return {
            "session_id": session_id,
            "status": "in_progress",
            "started_at": session.started_at,
            "welcome": "Welcome to the Museum Guide. I'm Rosa, your docent. Say, next stop, to begin the tour.",
            "first_item_due_at": session.started_at,
        }

    @tool
    def get_prompt_item(self, session_id: str) -> dict:
        """Return the current next non-terminal prompt item for a session.

        Args:
            session_id: Session primary key.

        Returns:
            The current prompt item with due time and state, or a refusal.
        """
        session = self.config.sessions.get(session_id)
        if session is None or session.status != "in_progress":
            return self._error("SESSION_NOT_IN_PROGRESS", "Session is not in_progress.")
        item, st = self._current_item_state(session_id)
        if item is None:
            return self._error("SCRIPT_EXHAUSTED", "All script items are terminal.")
        script = self.config.scripts[session.script_id]
        scheduled_at = _add_iso(session.started_at, item.scheduled_offset_sec)
        return {
            "item_id": item.item_id,
            "order": item.order,
            "task_text": st.task_text or item.task_text,
            "expected_utterance": st.expected_utterance,
            "target_intent": st.target_intent,
            "target_slots": st.target_slots,
            "response_window_sec": item.response_window_sec if item.response_window_sec else script.default_response_window_sec,
            "recovery_protocol": item.recovery_protocol,
            "max_retries": item.max_retries,
            "due_at": scheduled_at,
            "state": st.state,
        }

    @tool
    def issue_prompt(self, session_id: str, item_id: str, phrasing_variant: str = "A") -> dict:
        """Read a phrasing variant of a scripted prompt to the participant.

        Args:
            session_id: Session primary key.
            item_id: PromptItem primary key to issue.
            phrasing_variant: Which phrasing variant to read, A by default.

        Returns:
            The prompt card with pacing and response window, or a refusal.
        """
        session = self.config.sessions.get(session_id)
        if session is None or session.status != "in_progress":
            return self._error("SESSION_NOT_IN_PROGRESS", "Session is not in_progress.")
        script = self.config.scripts[session.script_id]
        item = next((i for i in script.items if i.item_id == item_id), None)
        if item is None:
            return self._error("UNKNOWN_ITEM", f"Item {item_id} is not in the session script.")
        st = self.config.item_runtime[session_id][item_id]
        if st.state != "pending":
            return self._error("ITEM_ALREADY_ISSUED", f"Item {item_id} has already been issued.")
        current_item, _ = self._current_item_state(session_id)
        if current_item is None or current_item.item_id != item_id:
            return self._error("ITEM_OUT_OF_ORDER", f"Item {item_id} is not the next pending item in the script.")
        variant = self._pick_variant(item, phrasing_variant)
        st.phrasing_variant = variant.variant
        st.task_text = variant.task_text or item.task_text
        st.expected_utterance = variant.expected_utterance
        st.target_intent = variant.target_intent
        st.target_slots = variant.target_slots
        scheduled_at = _add_iso(session.started_at, item.scheduled_offset_sec)
        due_plus = _add_iso(scheduled_at, 5)
        issued_at = self.config.current_time if self.config.current_time > due_plus else due_plus
        self.config.current_time = issued_at
        diff = (_parse_iso(issued_at) - _parse_iso(scheduled_at)).total_seconds()
        if abs(diff) <= 10.0:
            pacing = "on_time"
        elif diff > 0:
            pacing = "late"
        else:
            pacing = "early"
        window_sec = item.response_window_sec if item.response_window_sec else script.default_response_window_sec
        adaptive = session.accessibility_snapshot.speech.adaptive_listening
        window_end = _add_iso(issued_at, window_sec + (6 if adaptive else 0))
        st.state = "awaiting_response"
        st.pacing = pacing
        st.issued_at = issued_at
        st.window_end_at = window_end
        self._append_log(
            session_id,
            "facilitator",
            "prompt_issued",
            {
                "item_id": item_id,
                "phrasing_variant": variant.variant,
                "task_text": st.task_text,
                "scheduled_at": scheduled_at,
                "issued_at": issued_at,
                "pacing": pacing,
            },
        )
        return {
            "item_id": item_id,
            "order": item.order,
            "task_text": st.task_text,
            "expected_utterance": st.expected_utterance,
            "phrasing_variant": variant.variant,
            "scheduled_at": scheduled_at,
            "issued_at": issued_at,
            "pacing": pacing,
            "response_window_sec": window_sec,
            "adaptive_listening_extended": adaptive,
            "window_end_at": window_end,
        }

    @tool
    def speak(self, session_id: str, utterance: str) -> dict:
        """Run the deterministic simulated pipeline for a participant utterance.

        Args:
            session_id: Session primary key.
            utterance: What the participant says, e.g. "Alexa, tell Rosa about the exhibit."

        Returns:
            The resulting InteractionTurn plus log and request payload, or a refusal.
        """
        session = self.config.sessions.get(session_id)
        if session is None or session.status != "in_progress":
            return self._error("SESSION_NOT_IN_PROGRESS", "Session is not in_progress.")
        device = self.config.devices.get(session.device_id)
        if device is None or not device.online:
            return self._error("DEVICE_OFFLINE", "The device is offline.")
        if device.mic_muted:
            return self._error("MIC_MUTED", "The device microphone is muted.")
        if utterance is None or not str(utterance).strip():
            return self._error("EMPTY_UTTERANCE", "Utterance must be non-empty.")
        item, st = self._current_item_state(session_id)
        if item is None or st.state != "awaiting_response":
            return self._error("NO_ACTIVE_PROMPT", "No prompt is currently awaiting a response.")
        normalized = self._normalize(utterance)
        skill_open = self.config.session_skill_open.get(session_id, False)
        if not skill_open and not normalized.startswith(device.wake_word.lower()):
            return self._wrong_wake_turn(session, item, st, normalized, utterance)
        rule = None
        for r in self.config.recognition_rules:
            if r.trigger_phrase == normalized and self._rule_condition_holds(r, session, st):
                rule = r
                break
        if rule is None:
            return self._finish_turn(session, item, st, utterance, normalized, None, "low_confidence", "low_confidence", normalized, "low", "n/a", {}, True)
        if rule.error_type == "no_input":
            return self._finish_turn(session, item, st, utterance, normalized, rule, "no_input", "timeout", rule.asr_transcript, rule.confidence, "n/a", {}, False)
        if rule.error_type == "false_accept":
            return self._finish_turn(session, item, st, utterance, normalized, rule, "mishear", "false_accept", rule.asr_transcript, rule.confidence, rule.resolved_intent, rule.resolved_slots, True)
        if rule.error_type == "low_confidence":
            return self._finish_turn(session, item, st, utterance, normalized, rule, "low_confidence", "low_confidence", rule.asr_transcript, rule.confidence, "n/a", {}, True)
        if rule.error_type == "out_of_domain":
            return self._finish_turn(session, item, st, utterance, normalized, rule, "fallback", "out_of_domain", rule.asr_transcript, rule.confidence, rule.resolved_intent, rule.resolved_slots, True)
        if rule.resolved_intent == st.target_intent and self._slots_match(rule.resolved_slots, st.target_slots):
            return self._finish_turn(session, item, st, utterance, normalized, rule, "success", None, rule.asr_transcript, rule.confidence, rule.resolved_intent, rule.resolved_slots, True)
        return self._finish_turn(session, item, st, utterance, normalized, rule, "mishear", "false_accept", rule.asr_transcript, rule.confidence, rule.resolved_intent, rule.resolved_slots, True)

    @tool
    def recover_mishear(self, session_id: str, turn_id: str, action: str) -> dict:
        """Apply the next step of the item's recovery protocol to a misheard turn.

        Args:
            session_id: Session primary key.
            turn_id: InteractionTurn primary key to recover.
            action: reprompt, rephrase, confirm, fallback, or escalate.

        Returns:
            The RecoveryEvent and resulting turn, or a refusal.
        """
        session = self.config.sessions.get(session_id)
        if session is None or session.status != "in_progress":
            return self._error("SESSION_NOT_IN_PROGRESS", "Session is not in_progress.")
        turn = self.config.turns.get(turn_id)
        item = None
        st = None
        if turn is not None and turn.session_id == session_id:
            script = self.config.scripts[session.script_id]
            item = next((i for i in script.items if i.item_id == turn.item_id), None)
            st = self.config.item_runtime.get(session_id, {}).get(turn.item_id)
        if turn is None or item is None or st is None or turn.match == "success" or st.state != "awaiting_recovery":
            return self._error("TURN_NOT_MISHEARD", "Turn is not a misheard turn awaiting recovery.")
        if st.recovery_attempts >= item.max_retries:
            return self._error("MAX_RETRIES_EXCEEDED", f"Item {item.item_id} has reached its maximum retries ({item.max_retries}).")
        protocol = self._protocol_list(item)
        next_step = protocol[min(st.recovery_attempts, len(protocol) - 1)]
        if action != "escalate" and action != next_step:
            return self._error("INVALID_ACTION_FOR_PROTOCOL", "The chosen action is not the next step in this item's recovery protocol.")
        at = self.config.current_time
        self.config.current_time = _add_iso(at, 6)
        mishear_type = turn.mishear_type or "false_accept"
        self.config.recovery_counter += 1
        recovery_id = f"R-{self.config.recovery_counter}"
        script = self.config.scripts[session.script_id]
        window_sec = item.response_window_sec if item.response_window_sec else script.default_response_window_sec
        adaptive = session.accessibility_snapshot.speech.adaptive_listening
        if action == "escalate":
            detail = f"Facilitator {session.facilitator} took over item {item.item_id}."
            recovery = RecoveryEvent(
                recovery_id=recovery_id,
                turn_id=turn_id,
                item_id=item.item_id,
                mishear_type=mishear_type,
                action="escalate",
                detail=detail,
                at=at,
                success=False,
            )
            self.config.recoveries[recovery_id] = recovery
            st.last_recovery_id = recovery_id
            st.recovery_attempts += 1
            st.state = "escalated"
            turn.outcome = "escalated"
            self._append_log(session_id, "system", "recovery", {"turn_id": turn_id, "action": "escalate", "success": False}, at=at)
            return {"recovery": recovery.model_dump(), "turn": turn.model_dump()}
        if action == "confirm":
            return self._apply_confirm(session, item, st, turn, recovery_id, mishear_type, at)
        if action == "rephrase":
            variant = self._next_variant(item, st.phrasing_variant)
            st.phrasing_variant = variant.variant
            st.task_text = variant.task_text or item.task_text
            st.expected_utterance = variant.expected_utterance
            st.target_intent = variant.target_intent
            st.target_slots = variant.target_slots
            detail = f"Rephrased prompt: {st.task_text}"
        else:
            detail = "I'm sorry, I didn't catch that. Say, tell Rosa about the first gallery, or say next stop."
        recovery = RecoveryEvent(
            recovery_id=recovery_id,
            turn_id=turn_id,
            item_id=item.item_id,
            mishear_type=mishear_type,
            action=action,
            detail=detail,
            at=at,
            success=False,
        )
        self.config.recoveries[recovery_id] = recovery
        st.last_recovery_id = recovery_id
        st.recovery_attempts += 1
        st.recovery_context = action
        st.state = "awaiting_response"
        st.window_end_at = _add_iso(at, window_sec + (6 if adaptive else 0))
        self._append_log(session_id, "system", "recovery", {"turn_id": turn_id, "action": action, "success": False, "detail": detail}, at=at)
        return {"recovery": recovery.model_dump(), "turn": turn.model_dump()}

    def _apply_confirm(self, session: UsabilitySession, item: PromptItem, st: ItemRuntimeState, turn: InteractionTurn, recovery_id: str, mishear_type: str, at: str) -> dict:
        session_id = session.session_id
        stop_id = st.target_slots.get("stop", "")
        ex = self._exhibit_by_stop_id(stop_id)
        if ex:
            detail = f"Did you mean the {self._ordinal(ex.stop_number)} gallery, {ex.gallery_name}?"
        else:
            detail = "Did you mean that?"
        recovery = RecoveryEvent(
            recovery_id=recovery_id,
            turn_id=turn.turn_id,
            item_id=item.item_id,
            mishear_type=mishear_type,
            action="confirm",
            detail=detail,
            at=at,
            success=True,
        )
        self.config.recoveries[recovery_id] = recovery
        st.last_recovery_id = recovery_id
        st.recovery_attempts += 1
        self.config.turn_counter += 1
        follow_id = f"T-{self.config.turn_counter}"
        alexa_response, display_type = self._build_response(session, item, st, "success", "AMAZON.YesIntent", st.target_slots, "high")
        display_content = {"type": display_type}
        if self._captioning_on(session):
            display_content["caption_text"] = alexa_response
        if session.accessibility_snapshot.vision.voiceview:
            display_content["voiceview_text"] = self._voiceview_text(item, st)
        scheduled_at = _add_iso(session.started_at, item.scheduled_offset_sec)
        follow = InteractionTurn(
            turn_id=follow_id,
            session_id=session_id,
            item_id=item.item_id,
            scheduled_at=scheduled_at,
            issued_at=st.issued_at or at,
            pacing=st.pacing or "on_time",
            utterance_heard="yes",
            expected_utterance=st.expected_utterance,
            recognized_intent="AMAZON.YesIntent",
            recognized_slots={},
            expected_intent=st.target_intent,
            expected_slots=st.target_slots,
            match="success",
            confidence="high",
            alexa_response=alexa_response,
            display_content=display_content,
            latency_ms=172 + (self.config.turn_counter % 3),
            responded_within_window=True,
            recovery_attempts=st.recovery_attempts,
            outcome="recovered",
        )
        self.config.turns[follow_id] = follow
        st.active_turn_id = follow_id
        st.last_misheard_turn_id = None
        st.state = "recovered"
        st.recovery_context = None
        turn.outcome = "recovered"
        self.config.session_skill_open[session_id] = True
        self._update_skill_context(session_id, "StopInfoIntent", st.target_slots, alexa_response)
        yes_at = _add_iso(at, 2)
        resp_at = _add_iso(at, 3)
        self._append_log(session_id, "system", "recovery", {"turn_id": turn.turn_id, "action": "confirm", "success": True}, at=at)
        self._append_log(session_id, "participant", "user_utterance", {"spoken": "Yes."}, at=yes_at)
        self._append_log(session_id, "alexa", "asr_result", {"transcript": "yes", "confidence": "high"}, at=yes_at)
        self._append_log(session_id, "skill", "intent_resolved", {"intent": "AMAZON.YesIntent", "slots": {}, "profiler_note": "confirmed explicit confirmation"}, at=yes_at)
        self._append_log(session_id, "skill", "skill_response", {"outputSpeech": {"type": "PlainText", "text": alexa_response}}, at=resp_at)
        return {"recovery": recovery.model_dump(), "turn": follow.model_dump()}

    @tool
    def log_observation(self, session_id: str, source: str = "facilitator", payload: dict = None) -> dict:
        """Append a raw facilitator/system observation note to the log.

        Args:
            session_id: Session primary key.
            source: facilitator or system.
            payload: Non-empty raw note payload, e.g. {"note": "..."}.

        Returns:
            The appended immutable ObservationLogEntry, or a refusal.
        """
        session = self.config.sessions.get(session_id)
        if session is None or session.status != "in_progress":
            return self._error("SESSION_NOT_FOUND", "Session was not found.")
        if not payload:
            return self._error("EMPTY_PAYLOAD", "Observation payload must be non-empty.")
        if source not in ("facilitator", "system"):
            source = "facilitator"
        self.config.current_time = _add_iso(self.config.current_time, 6)
        entry = self._append_log(session_id, source, "facilitator_note", payload)
        return {"log_entry": entry.model_dump()}

    @tool
    def get_observation_log(self, session_id: str, source: Optional[str] = None, event_type: Optional[str] = None, since: Optional[str] = None) -> dict:
        """Return the append-only raw observation log, optionally filtered.

        Args:
            session_id: Session primary key.
            source: Optional source filter.
            event_type: Optional event-type filter.
            since: Optional ISO 8601 lower-bound filter.

        Returns:
            The filtered entries in ascending log_id order, or SESSION_NOT_FOUND.
        """
        if session_id not in self.config.sessions:
            return self._error("SESSION_NOT_FOUND", "Session was not found.")
        entries = self.config.observation_logs.get(session_id, [])
        result = []
        for e in entries:
            if source and e.source != source:
                continue
            if event_type and e.event_type != event_type:
                continue
            if since and e.at < since:
                continue
            result.append(e.model_dump())
        return {"session_id": session_id, "entries": result}

    @tool
    def get_session_summary(self, session_id: str) -> dict:
        """Aggregate a session's live state into a usability summary.

        Args:
            session_id: Session primary key.

        Returns:
            The aggregated summary, or SESSION_NOT_FOUND.
        """
        session = self.config.sessions.get(session_id)
        if session is None:
            return self._error("SESSION_NOT_FOUND", "Session was not found.")
        runtime = self.config.item_runtime.get(session_id, {})
        issued = sum(1 for st in runtime.values() if st.issued_at is not None)
        passed = sum(1 for st in runtime.values() if st.state == "passed")
        recovered = sum(1 for st in runtime.values() if st.state == "recovered")
        failed = sum(1 for st in runtime.values() if st.state == "failed")
        escalated = sum(1 for st in runtime.values() if st.state == "escalated")
        pacing = {"on_time": 0, "early": 0, "late": 0}
        for st in runtime.values():
            if st.issued_at is not None and st.pacing in pacing:
                pacing[st.pacing] += 1
        turns = [t for t in self.config.turns.values() if t.session_id == session_id]
        mishears = {"false_accept": 0, "low_confidence": 0, "out_of_domain": 0, "no_input": 0}
        for t in turns:
            if t.match == "mishear":
                mishears["false_accept"] += 1
            elif t.match == "low_confidence":
                mishears["low_confidence"] += 1
            elif t.match == "fallback":
                mishears["out_of_domain"] += 1
            elif t.match == "no_input":
                mishears["no_input"] += 1
            elif t.match == "wrong_wake":
                mishears["false_accept"] += 1
        if turns:
            avg_latency = int(round(sum(t.latency_ms for t in turns) / len(turns)))
        else:
            avg_latency = 0
        observations_logged = len(self.config.observation_logs.get(session_id, []))
        participant = self.config.participants[session.participant_id]
        return {
            "session_id": session_id,
            "script_id": session.script_id,
            "device_id": session.device_id,
            "status": session.status,
            "participant": {
                "participant_id": participant.participant_id,
                "name": participant.name,
                "age": participant.age,
                "hearing_profile": participant.hearing_profile,
            },
            "prompts": {
                "issued": issued,
                "passed": passed,
                "recovered": recovered,
                "failed": failed,
                "escalated": escalated,
            },
            "mishears": mishears,
            "pacing": pacing,
            "avg_latency_ms": avg_latency,
            "observations_logged": observations_logged,
            "completed_at": session.completed_at,
        }

    @tool
    def complete_session(self, session_id: str) -> dict:
        """Complete the session once every prompt item is terminal.

        Args:
            session_id: Session primary key.

        Returns:
            The completed session, or a refusal.
        """
        session = self.config.sessions.get(session_id)
        if session is None or session.status != "in_progress":
            return self._error("SESSION_NOT_IN_PROGRESS", "Session is not in_progress.")
        if not self._all_items_terminal(session_id):
            return self._error("ITEMS_PENDING", "Cannot complete the session while prompts remain pending.")
        session.status = "completed"
        session.completed_at = self.config.current_time
        self._append_log(session_id, "system", "session_event", {"status": "completed", "completed_at": session.completed_at})
        return {"session_id": session_id, "status": "completed", "completed_at": session.completed_at}

    @tool
    def abort_session(self, session_id: str) -> dict:
        """Abort the session early.

        Args:
            session_id: Session primary key.

        Returns:
            The aborted session, or SESSION_NOT_IN_PROGRESS.
        """
        session = self.config.sessions.get(session_id)
        if session is None or session.status != "in_progress":
            return self._error("SESSION_NOT_IN_PROGRESS", "Session is not in_progress.")
        session.status = "aborted"
        session.completed_at = self.config.current_time
        self._append_log(session_id, "system", "session_event", {"status": "aborted", "completed_at": session.completed_at})
        return {"session_id": session_id, "status": "aborted", "aborted_at": session.completed_at}

    # -- device / accessibility tools --------------------------------------

    @tool
    def list_devices(self) -> dict:
        """Return the identifiers and readiness of every configured Echo Show device.

        Returns:
            A list of devices with device_id, model, online, wake_word, and accessibility_applied.
        """
        devices = sorted(self.config.devices.values(), key=lambda d: d.device_id)
        return {
            "devices": [
                {
                    "device_id": d.device_id,
                    "model": d.model,
                    "generation": d.generation,
                    "online": d.online,
                    "wake_word": d.wake_word,
                    "accessibility_applied": self.config.devices_accessibility_applied.get(d.device_id, False),
                }
                for d in devices
            ]
        }

    @tool
    def get_device_status(self, device_id: str) -> dict:
        """Return the Echo Show device-status surface.

        Args:
            device_id: EchoDevice primary key.

        Returns:
            The device status, or DEVICE_NOT_FOUND.
        """
        device = self.config.devices.get(device_id)
        if device is None:
            return self._error("DEVICE_NOT_FOUND", f"Device {device_id} was not found.")
        return {
            "device_id": device.device_id,
            "model": device.model,
            "generation": device.generation,
            "serial_number": device.serial_number,
            "online": device.online,
            "wake_word": device.wake_word,
            "mic_muted": device.mic_muted,
            "camera_covered": device.camera_covered,
            "red_light": device.red_light,
            "blue_light": device.blue_light,
            "firmware": device.firmware,
        }

    @tool
    def get_accessibility_settings(self, device_id: str) -> dict:
        """Return the device's current accessibility settings grouped by category.

        Args:
            device_id: EchoDevice primary key.

        Returns:
            The grouped accessibility settings, or DEVICE_NOT_FOUND.
        """
        device = self.config.devices.get(device_id)
        if device is None:
            return self._error("DEVICE_NOT_FOUND", f"Device {device_id} was not found.")
        return device.accessibility.model_dump()

    @tool
    def set_accessibility_setting(self, device_id: str, setting: str, value: Union[bool, int, str, dict]) -> dict:
        """Update one accessibility setting on the device.

        Args:
            device_id: EchoDevice primary key.
            setting: Setting key (voiceview, screen_magnifier, color_inversion, color_correction,
                closed_captioning, alexa_captions, call_captioning, real_time_text,
                caption_preferences, preferred_speaking_rate, adaptive_listening,
                tap_to_alexa, or the consolidated captions switch).
            value: New value. Toggle settings accept booleans, integers 0/1, or the
                string forms true/false/on/off/yes/no/1/0. preferred_speaking_rate
                accepts an integer -2..+4. color_correction accepts off, deuteranomaly,
                protanomaly, or tritanomaly. caption_preferences accepts a non-empty dict.

        Returns:
            The updated grouped accessibility settings, or a refusal.
        """
        device = self.config.devices.get(device_id)
        if device is None:
            return self._error("DEVICE_NOT_FOUND", f"Device {device_id} was not found.")
        if not self.config.devices_accessibility_applied.get(device_id, False):
            return self._error("DeviceNotReady", "Accessibility settings are not yet applied.")
        acc = device.accessibility

        def _coerce_bool(v):
            """Return (bool, None) or (None, error_code) for invalid toggle values."""
            if isinstance(v, bool):
                return v, None
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                if v in (0, 1):
                    return bool(v), None
                return None, "INVALID_BOOLEAN"
            if isinstance(v, str):
                s = v.strip().lower()
                if s in ("true", "1", "yes", "on"):
                    return True, None
                if s in ("false", "0", "no", "off"):
                    return False, None
                return None, "INVALID_BOOLEAN"
            return None, "INVALID_BOOLEAN"

        def _coerce_int(v):
            """Return (int, None) or (None, error_code) for malformed numeric input."""
            if isinstance(v, bool):
                return int(v), None
            if isinstance(v, int):
                return v, None
            if isinstance(v, float):
                if v.is_integer():
                    return int(v), None
                return None, "INVALID_SPEAKING_RATE"
            if isinstance(v, str):
                s = v.strip()
                if re.fullmatch(r"[+-]?\d+", s):
                    return int(s), None
                return None, "INVALID_SPEAKING_RATE"
            return None, "INVALID_SPEAKING_RATE"

        _toggle_settings = {
            "voiceview", "screen_magnifier", "color_inversion", "closed_captioning",
            "alexa_captions", "call_captioning", "real_time_text", "adaptive_listening",
            "tap_to_alexa", "captions",
        }
        if setting in _toggle_settings:
            new_val, err = _coerce_bool(value)
            if err is not None:
                return self._error(err, f"{setting} must be a boolean or one of true/false/on/off/yes/no/1/0.")
            if setting == "voiceview":
                if new_val and acc.vision.screen_magnifier:
                    return self._error("MUTUALLY_EXCLUSIVE", "VoiceView and Screen Magnifier cannot both be enabled.")
                acc.vision.voiceview = new_val
            elif setting == "screen_magnifier":
                if new_val and acc.vision.voiceview:
                    return self._error("MUTUALLY_EXCLUSIVE", "VoiceView and Screen Magnifier cannot both be enabled.")
                acc.vision.screen_magnifier = new_val
            elif setting == "color_inversion":
                acc.vision.color_inversion = new_val
            elif setting == "closed_captioning":
                acc.hearing.closed_captioning = new_val
            elif setting == "alexa_captions":
                acc.hearing.alexa_captions = new_val
            elif setting == "call_captioning":
                acc.hearing.call_captioning = new_val
            elif setting == "real_time_text":
                acc.hearing.real_time_text = new_val
            elif setting == "adaptive_listening":
                acc.speech.adaptive_listening = new_val
            elif setting == "tap_to_alexa":
                acc.speech.tap_to_alexa = new_val
            elif setting == "captions":
                acc.hearing.closed_captioning = new_val
                acc.hearing.call_captioning = new_val
                acc.hearing.alexa_captions = new_val
            return acc.model_dump()

        if setting == "color_correction":
            valid = {"off", "deuteranomaly", "protanomaly", "tritanomaly"}
            if not isinstance(value, str) or value not in valid:
                return self._error("INVALID_COLOR_CORRECTION", "color_correction must be off, deuteranomaly, protanomaly, or tritanomaly.")
            acc.vision.color_correction = value
            return acc.model_dump()

        if setting == "caption_preferences":
            if not isinstance(value, dict) or not value:
                return self._error("INVALID_CAPTION_PREFERENCES", "caption_preferences must be a non-empty dict.")
            acc.hearing.caption_preferences = {str(k): v for k, v in value.items()}
            return acc.model_dump()

        if setting == "preferred_speaking_rate":
            new_val, err = _coerce_int(value)
            if err is not None:
                return self._error(err, "preferred_speaking_rate must be an integer between -2 and 4.")
            if new_val < -2:
                return self._error("ALREADY_AT_LOWEST", "Sorry, I am already at my lowest speaking rate.")
            if new_val > 4:
                return self._error("ALREADY_AT_HIGHEST", "Sorry, I am already at my highest speaking rate.")
            acc.speech.preferred_speaking_rate = new_val
            return acc.model_dump()

        return self._error("INVALID_SETTING", f"Unknown accessibility setting: {setting}.")


TOOL_CLASS = MuseumGuideUsabilitySession
