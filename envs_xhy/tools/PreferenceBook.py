"""PreferenceBook: versioned caller-preference register for Millbrook Community Advice.

The signed-in handling adviser maintains explicit-key caller preferences per CaseLink
person reference.  Every effective value is a version; at most one version per
(person_reference, preference_key) is ``current``.
"""

import json
import re
from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

INITIAL_TIME = "2026-07-20T14:00:00+00:00"
SIGNED_IN_STAFF_ID = "adviser_a_ferris"
TIME_ZONE = "Europe/London"
ADVICE_LINE_OPEN = "09:00"
ADVICE_LINE_CLOSE = "17:00"

SOURCE_CHANNELS = [
    "phone_call",
    "in_person",
    "letter",
    "email",
    "interpreter_assisted",
]
VERSION_STATUSES = ["draft", "current", "superseded", "withdrawn", "retracted"]
EVENT_TYPES = [
    "version_recorded",
    "version_superseded",
    "draft_created",
    "draft_updated",
    "draft_applied",
    "draft_discarded",
    "version_withdrawn",
    "version_retracted",
    "version_restored",
]
CORRECTION_REASONS = [
    "recorded_against_wrong_person",
    "value_misheard",
    "wrong_key",
    "caller_did_not_say",
]
WITHDRAWAL_REASONS = ["caller_withdrew_preference", "consent_withdrawn"]

CONTACT_METHOD_CODES = ["phone", "sms", "email", "letter", "textphone"]
ACCESSIBILITY_CODES = [
    "step_free_access",
    "hearing_loop",
    "large_print",
    "easy_read",
    "sign_language_interpreter",
    "home_visit",
]
MESSAGE_HANDLING_CODES = ["voicemail_ok", "no_voicemail", "no_messages"]

CONTACT_METHOD_LABELS = {
    "phone": "Phone",
    "sms": "SMS",
    "email": "Email",
    "letter": "Letter",
    "textphone": "Textphone",
}
ACCESSIBILITY_LABELS = {
    "step_free_access": "Step-free access",
    "hearing_loop": "Hearing loop",
    "large_print": "Large print",
    "easy_read": "Easy read",
    "sign_language_interpreter": "Sign language interpreter",
    "home_visit": "Home visit",
}
MESSAGE_HANDLING_LABELS = {
    "voicemail_ok": "Voicemail OK",
    "no_voicemail": "No voicemail",
    "no_messages": "No messages",
}
LANGUAGE_NAMES = {
    "en": "English",
    "ur": "Urdu",
    "pl": "Polish",
    "ro": "Romanian",
    "bn": "Bengali",
    "so": "Somali",
    "cy": "Welsh",
    "ar": "Arabic",
    "pa": "Punjabi",
    "gu": "Gujarati",
    "hi": "Hindi",
    "zh": "Chinese",
    "pt": "Portuguese",
    "fr": "French",
    "es": "Spanish",
}
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

PREFERENCE_KEY_CATALOGUE = [
    {
        "key_code": "contact_method",
        "label": "Contact method",
        "description": (
            "Preferred channel type for contacting the caller. Records the channel "
            "only; telephone numbers, email addresses and postal addresses belong to "
            "ContactHub."
        ),
        "value_type": "single_enum",
        "allowed_values": list(CONTACT_METHOD_CODES),
        "multi_valued": False,
        "schema_note": (
            "One of phone, sms, email, letter or textphone. Any value containing a "
            "digit or '@' is refused because verified contact details are not stored here."
        ),
        "booking_relevant": True,
        "special_category_risk": False,
        "key_status": "active",
    },
    {
        "key_code": "language",
        "label": "Language",
        "description": (
            "Language the caller prefers to be advised in. May amount to "
            "special-category data; recorded only with an asserted consent reference."
        ),
        "value_type": "language_tag",
        "allowed_values": [],
        "multi_valued": False,
        "schema_note": (
            "Syntactically valid BCP 47 tag normalised to canonical case, e.g. en-GB, "
            "ur, pl, ro, bn, so. The catalogue examples are a convenience, not a closed set."
        ),
        "booking_relevant": True,
        "special_category_risk": True,
        "key_status": "active",
    },
    {
        "key_code": "accessibility",
        "label": "Accessibility needs",
        "description": (
            "Adjustments the caller needs for an appointment or contact. May amount to "
            "special-category data; recorded only with an asserted consent reference."
        ),
        "value_type": "multi_enum",
        "allowed_values": list(ACCESSIBILITY_CODES),
        "multi_valued": True,
        "schema_note": (
            "Non-empty array of allowed codes. There is no 'none' code: clear the key "
            "to record that nothing is needed."
        ),
        "booking_relevant": True,
        "special_category_risk": True,
        "key_status": "active",
    },
    {
        "key_code": "callback_window",
        "label": "Callback window",
        "description": (
            "Local wall-clock window in which the caller may be telephoned. Stored in "
            "the fixed office time zone, so a seasonal clock change never shifts it."
        ),
        "value_type": "local_time_window",
        "allowed_values": [],
        "multi_valued": False,
        "schema_note": (
            "days non-empty subset of 1-7, start < end as HH:MM on the same local day, "
            "time_zone Europe/London. A window outside 09:00-17:00 is accepted and "
            "flagged outside_advice_line_hours."
        ),
        "booking_relevant": True,
        "special_category_risk": False,
        "key_status": "active",
    },
    {
        "key_code": "message_handling",
        "label": "Message handling",
        "description": (
            "Whether the contact desk may leave a message for the caller. Not required "
            "for a booking decision."
        ),
        "value_type": "single_enum",
        "allowed_values": list(MESSAGE_HANDLING_CODES),
        "multi_valued": False,
        "schema_note": "One of voicemail_ok, no_voicemail or no_messages.",
        "booking_relevant": False,
        "special_category_risk": False,
        "key_status": "active",
    },
]

PreferenceKeyCode = Literal[
    "contact_method", "language", "accessibility", "callback_window", "message_handling"
]
SourceChannel = Literal[
    "phone_call", "in_person", "letter", "email", "interpreter_assisted"
]
VersionStatus = Literal["draft", "current", "superseded", "withdrawn", "retracted"]
EventType = Literal[
    "version_recorded",
    "version_superseded",
    "draft_created",
    "draft_updated",
    "draft_applied",
    "draft_discarded",
    "version_withdrawn",
    "version_retracted",
    "version_restored",
]
CorrectionReason = Literal[
    "recorded_against_wrong_person", "value_misheard", "wrong_key", "caller_did_not_say"
]
WithdrawalReason = Literal["caller_withdrew_preference", "consent_withdrawn"]
PreferenceValue = Union[str, List[str], Dict[str, Union[str, List[int]]]]

_BCP47_PATTERN = re.compile(
    r"^[A-Za-z]{2,3}(-[A-Za-z]{4})?(-([A-Za-z]{2}|[0-9]{3}))?"
    r"(-([A-Za-z0-9]{5,8}|[0-9][A-Za-z0-9]{3}))*$"
)
_HHMM_PATTERN = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")


def _canonical_language_tag(tag: str) -> str:
    parts = tag.split("-")
    out = [parts[0].lower()]
    for part in parts[1:]:
        if len(part) == 4 and part.isalpha():
            out.append(part.title())
        elif (len(part) == 2 and part.isalpha()) or (len(part) == 3 and part.isdigit()):
            out.append(part.upper())
        else:
            out.append(part.lower())
    return "-".join(out)


def _language_display(tag: str) -> str:
    name = LANGUAGE_NAMES.get(tag.lower())
    if name is None:
        name = LANGUAGE_NAMES.get(tag.split("-")[0].lower())
    if name is None:
        return tag
    return f"{name} ({tag})"


def _format_days(days: List[int]) -> str:
    if len(days) == 7:
        return "Every day"
    runs = []
    run_start = days[0]
    previous = days[0]
    for day in days[1:]:
        if day == previous + 1:
            previous = day
        else:
            runs.append((run_start, previous))
            run_start = day
            previous = day
    runs.append((run_start, previous))
    parts: List[str] = []
    for first, last in runs:
        if last - first >= 2:
            parts.append(f"{DAY_NAMES[first - 1]}-{DAY_NAMES[last - 1]}")
        elif first == last:
            parts.append(DAY_NAMES[first - 1])
        else:
            parts.append(DAY_NAMES[first - 1])
            parts.append(DAY_NAMES[last - 1])
    return ", ".join(parts)


class CallbackWindow(BaseModel):
    """Local wall-clock callback window in the fixed office time zone."""

    days: List[int] = Field(
        description="ISO 8601 weekday numbers, 1=Monday to 7=Sunday; non-empty subset."
    )
    start: str = Field(description="Inclusive local start time as HH:MM.")
    end: str = Field(description="Exclusive local end time as HH:MM, later than start.")
    time_zone: Literal["Europe/London"] = Field(
        default="Europe/London", description="Fixed office time zone."
    )


class PreferenceFlags(BaseModel):
    """Derived read-time annotations for one preference version."""

    outside_advice_line_hours: bool = Field(
        default=False,
        description=(
            "True when a callback window falls wholly or partly outside the "
            "09:00-17:00 local advice-line hours."
        ),
    )


class PreferenceKey(BaseModel):
    """Closed reference catalogue entry describing one explicit preference key."""

    key_code: PreferenceKeyCode = Field(description="Closed preference key code.")
    label: str = Field(description="Human-readable key label.")
    description: str = Field(description="What the key records and its peer boundary.")
    value_type: Literal[
        "single_enum", "multi_enum", "language_tag", "local_time_window"
    ] = Field(description="Value schema this key accepts.")
    allowed_values: List[str] = Field(
        default_factory=list,
        description="Closed allowed codes for enum keys; empty for open or structured keys.",
    )
    multi_valued: bool = Field(
        default=False, description="True only for keys whose value is an array of codes."
    )
    schema_note: str = Field(description="Validation note for the key.")
    booking_relevant: bool = Field(
        default=False, description="True when a booking decision may read this key."
    )
    special_category_risk: bool = Field(
        default=False, description="True when the value can amount to special-category data."
    )
    key_status: Literal["active", "retired"] = Field(
        default="active", description="Only active keys accept new writes."
    )


class PreferenceVersion(BaseModel):
    """One stated preference value at one position in a key's version chain."""

    preference_version_id: str = Field(description="Local opaque version identifier.")
    person_reference: str = Field(
        description="CaseLink person reference copied verbatim; never verified here."
    )
    preference_key: PreferenceKeyCode = Field(description="Explicit preference key code.")
    version_number: int = Field(
        ge=1, description="Monotonic per chain, counting drafts; never reused."
    )
    status: VersionStatus = Field(description="Lifecycle status of this version.")
    value: Union[CallbackWindow, str, List[str]] = Field(
        description="Value typed by the key: window object, code string or code array."
    )
    value_display: str = Field(description="Human-readable rendering of the value.")
    recorded_at: Optional[str] = Field(
        default=None,
        description="UTC instant the version became effective; null while an unapplied draft.",
    )
    draft_created_at: Optional[str] = Field(
        default=None, description="UTC instant the draft was created; null when not drafted."
    )
    recorded_by_staff_id: str = Field(description="Adviser who authored the version.")
    source_channel: SourceChannel = Field(description="How the caller stated the preference.")
    source_reference: Optional[str] = Field(
        default=None, description="Opaque originating evidence id; not resolved here."
    )
    consent_reference: str = Field(
        description="Opaque CallDesk consent record id asserted to cover this storage."
    )
    supersedes_version_id: Optional[str] = Field(
        default=None, description="Immediately preceding non-draft version of the chain."
    )
    superseded_by_version_id: Optional[str] = Field(
        default=None, description="Newer version that replaced this one, while superseded."
    )
    status_changed_at: Optional[str] = Field(
        default=None, description="UTC instant of the latest status change."
    )
    status_changed_by_staff_id: Optional[str] = Field(
        default=None, description="Adviser who made the latest status change."
    )
    status_reason_code: Optional[Union[CorrectionReason, WithdrawalReason]] = Field(
        default=None, description="Reason code recorded with a withdrawal or retraction."
    )
    status_reason_note: Optional[str] = Field(
        default=None, description="Optional free-text explanation of the status change."
    )
    flags: Optional[PreferenceFlags] = Field(
        default=None, description="Derived annotations; only callback windows carry them."
    )


class PreferenceEvent(BaseModel):
    """Append-only audit row for one preference transition."""

    event_id: str = Field(description="Local opaque event identifier.")
    preference_version_id: str = Field(description="Version the event concerns.")
    person_reference: str = Field(description="CaseLink person reference, verbatim.")
    preference_key: PreferenceKeyCode = Field(description="Affected preference key.")
    event_type: EventType = Field(description="Closed event type.")
    occurred_at: str = Field(description="UTC instant of the transition.")
    actor_staff_id: str = Field(description="Adviser who performed the transition.")
    reason_code: Optional[Union[CorrectionReason, WithdrawalReason]] = Field(
        default=None, description="Reason code supplied for the transition."
    )
    reason_note: Optional[str] = Field(
        default=None, description="Optional free-text explanation supplied for the transition."
    )
    prior_version_id: Optional[str] = Field(
        default=None, description="Predecessor or affected version id, when applicable."
    )
    resulting_version_id: Optional[str] = Field(
        default=None, description="New, restored or applied version id, when applicable."
    )


def _default_preference_keys() -> Dict[str, PreferenceKey]:
    return {
        row["key_code"]: PreferenceKey(**row) for row in PREFERENCE_KEY_CATALOGUE
    }


class MainModel(BaseModel):
    """Complete PreferenceBook state."""

    current_time: str = Field(
        default=INITIAL_TIME, description="Environment clock as an ISO-8601 instant."
    )
    signed_in_staff_id: str = Field(
        default=SIGNED_IN_STAFF_ID, description="The one signed-in handling adviser."
    )
    preference_version_seq: int = Field(
        default=0, description="Last issued preference version number suffix."
    )
    event_seq: int = Field(default=0, description="Last issued preference event suffix.")
    chain_counters: Dict[str, int] = Field(
        default_factory=dict,
        description="Highest version number ever issued per (person, key) chain.",
    )
    preference_keys: Dict[str, PreferenceKey] = Field(
        default_factory=_default_preference_keys,
        description="Closed preference key catalogue keyed by key code.",
    )
    versions: Dict[str, PreferenceVersion] = Field(
        default_factory=dict, description="All preference versions keyed by version id."
    )
    events: Dict[str, PreferenceEvent] = Field(
        default_factory=dict, description="All preference events keyed by event id."
    )


DATABASE_SCHEMA = [
    CallbackWindow,
    PreferenceFlags,
    PreferenceKey,
    PreferenceVersion,
    PreferenceEvent,
    MainModel,
]

# Every record in this member is a caller outcome created through the public tools, and
# the reference catalogue is part of the opening world, so nothing is Seed- or
# Advance-writable.  Counters and the clock stay runtime-owned.
AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/current_time",
        "/signed_in_staff_id",
        "/preference_version_seq",
        "/event_seq",
        "/chain_counters",
        "/preference_keys",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check PreferenceBook domain invariants on an authored state."""
    versions = after.get("versions", {}) or {}
    currents: Dict[str, str] = {}
    for version_id, row in versions.items():
        chain = json.dumps(
            [row.get("person_reference"), row.get("preference_key")], ensure_ascii=False
        )
        if row.get("status") == "current":
            if chain in currents:
                raise ValueError(
                    f"version {version_id} and {currents[chain]} are both current for "
                    f"person {row.get('person_reference')} key {row.get('preference_key')}; "
                    "at most one current version per person and key is accepted"
                )
            currents[chain] = version_id
        predecessor_id = row.get("supersedes_version_id")
        if predecessor_id is not None:
            predecessor = versions.get(predecessor_id)
            if predecessor is None:
                raise ValueError(
                    f"version {version_id} supersedes unknown version {predecessor_id}; "
                    "the predecessor must exist in the same chain"
                )
            if (
                predecessor.get("person_reference") != row.get("person_reference")
                or predecessor.get("preference_key") != row.get("preference_key")
            ):
                raise ValueError(
                    f"version {version_id} supersedes {predecessor_id} from a different "
                    "person or key; only the same chain may be linked"
                )
            if predecessor.get("version_number", 0) >= row.get("version_number", 0):
                raise ValueError(
                    f"version {version_id} (number {row.get('version_number')}) supersedes "
                    f"{predecessor_id} (number {predecessor.get('version_number')}); the "
                    "predecessor must carry a lower version_number"
                )
    before_events = before.get("events", {}) or {}
    after_events = after.get("events", {}) or {}
    for event_id, row in before_events.items():
        if after_events.get(event_id) != row:
            raise ValueError(
                f"event {event_id} is append-only; it cannot be removed or rewritten by "
                f"{mode} authoring"
            )


class PreferenceBook:
    """Versioned caller-preference register keyed by CaseLink person reference."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _error(code, message, field=None, **extra):
        body = {"code": code, "message": message}
        if field is not None:
            body["field"] = field
        body.update(extra)
        return {"error": body}

    def _now(self):
        return self.config.current_time

    def _staff(self):
        return self.config.signed_in_staff_id

    @staticmethod
    def _chain_key(person_reference, preference_key):
        return json.dumps([person_reference, preference_key], ensure_ascii=False)

    @staticmethod
    def _parse_instant(text):
        if not isinstance(text, str) or not text.strip():
            return None
        raw = text.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _chain_versions(self, person_reference, preference_key):
        rows = [
            version
            for version in self.config.versions.values()
            if version.person_reference == person_reference
            and version.preference_key == preference_key
        ]
        rows.sort(key=lambda version: version.version_number)
        return rows

    def _current_version(self, person_reference, preference_key):
        for version in self._chain_versions(person_reference, preference_key):
            if version.status == "current":
                return version
        return None

    def _latest_non_draft(self, person_reference, preference_key, exclude_id=None):
        rows = [
            version
            for version in self._chain_versions(person_reference, preference_key)
            if version.status != "draft"
            and version.preference_version_id != exclude_id
        ]
        return rows[-1] if rows else None

    def _next_version_number(self, person_reference, preference_key):
        highest = self.config.chain_counters.get(
            self._chain_key(person_reference, preference_key), 0
        )
        for version in self._chain_versions(person_reference, preference_key):
            highest = max(highest, version.version_number)
        return highest + 1

    def _record_chain_counter(self, person_reference, preference_key, number):
        self.config.chain_counters[
            self._chain_key(person_reference, preference_key)
        ] = number

    def _alloc_version_id(self):
        seq = self.config.preference_version_seq
        taken = set(self.config.versions)
        taken.update(event.preference_version_id for event in self.config.events.values())
        while True:
            seq += 1
            candidate = f"pv_{seq:04d}"
            if candidate not in taken:
                break
        self.config.preference_version_seq = seq
        return candidate

    def _alloc_event_id(self):
        seq = self.config.event_seq
        while True:
            seq += 1
            candidate = f"pe_{seq:04d}"
            if candidate not in self.config.events:
                break
        self.config.event_seq = seq
        return candidate

    def _add_event(
        self,
        version_id,
        person_reference,
        preference_key,
        event_type,
        prior_version_id=None,
        resulting_version_id=None,
        reason_code=None,
        reason_note=None,
    ):
        event = PreferenceEvent(
            event_id=self._alloc_event_id(),
            preference_version_id=version_id,
            person_reference=person_reference,
            preference_key=preference_key,
            event_type=event_type,
            occurred_at=self._now(),
            actor_staff_id=self._staff(),
            reason_code=reason_code,
            reason_note=reason_note,
            prior_version_id=prior_version_id,
            resulting_version_id=resulting_version_id,
        )
        self.config.events[event.event_id] = event
        return event

    def _check_person(self, person_reference):
        if not isinstance(person_reference, str):
            return self._error(
                "invalid_person_reference",
                "person_reference must be a CaseLink person reference string.",
                "person_reference",
            )
        if not person_reference.strip():
            return self._error(
                "blank_person_reference",
                "person_reference must be a non-blank CaseLink person reference.",
                "person_reference",
            )
        return None

    def _check_key(self, preference_key, require_active=True):
        if (
            not isinstance(preference_key, str)
            or preference_key not in self.config.preference_keys
        ):
            return None, self._error(
                "unknown_key",
                f"preference_key {preference_key!r} is not in the key catalogue; "
                "call get_reference_data for the closed catalogue.",
                "preference_key",
            )
        key = self.config.preference_keys[preference_key]
        if require_active and key.key_status != "active":
            return None, self._error(
                "retired_key",
                f"preference_key {preference_key} is retired and cannot be used for "
                "new writes; existing versions stay readable.",
                "preference_key",
            )
        return key, None

    def _check_source_channel(self, source_channel):
        if (
            not isinstance(source_channel, str)
            or source_channel not in SOURCE_CHANNELS
        ):
            return self._error(
                "invalid_source_channel",
                "source_channel must be one of: " + ", ".join(SOURCE_CHANNELS) + ".",
                "source_channel",
            )
        return None

    def _check_consent(self, consent_reference):
        if not isinstance(consent_reference, str) or not consent_reference.strip():
            return self._error(
                "missing_consent_reference",
                "consent_reference must be a non-blank CallDesk consent record id; "
                "preferences may only be stored with an asserted consent reference.",
                "consent_reference",
            )
        return None

    def _check_reason_code(self, reason_code, catalogue, field="reason_code"):
        if reason_code is None:
            return None
        if not isinstance(reason_code, str) or reason_code not in catalogue:
            return self._error(
                "invalid_reason_code",
                f"{field} must be one of: " + ", ".join(catalogue) + ".",
                field,
            )
        return None

    def _check_reason_note(self, reason_note):
        if reason_note is not None and not isinstance(reason_note, str):
            return self._error(
                "invalid_reason_note", "reason_note must be a text string.", "reason_note"
            )
        return None

    def _check_expected(self, expected_current_version_id):
        if expected_current_version_id is not None and not isinstance(
            expected_current_version_id, str
        ):
            return self._error(
                "invalid_expected_current_version_id",
                "expected_current_version_id must be the current preference_version_id "
                "just read, or explicit null when the key has no current version.",
                "expected_current_version_id",
            )
        return None

    def _validate_value(self, key_code, raw):
        key = self.config.preference_keys[key_code]
        if key.value_type == "single_enum":
            if not isinstance(raw, str):
                return (
                    None,
                    None,
                    None,
                    self._error(
                        "invalid_value",
                        f"value for {key_code} must be a single code from: "
                        + ", ".join(key.allowed_values)
                        + ".",
                        "value",
                    ),
                )
            if key_code == "contact_method" and (
                any(char.isdigit() for char in raw) or "@" in raw
            ):
                return (
                    None,
                    None,
                    None,
                    self._error(
                        "contact_details_not_allowed",
                        "contact_method records the channel type only; a telephone "
                        "number or email address must not be stored here because "
                        "verified contact details belong to ContactHub.",
                        "value",
                    ),
                )
            if raw not in key.allowed_values:
                return (
                    None,
                    None,
                    None,
                    self._error(
                        "invalid_value",
                        f"value for {key_code} must be one of: "
                        + ", ".join(key.allowed_values)
                        + ".",
                        "value",
                    ),
                )
            labels = (
                CONTACT_METHOD_LABELS
                if key_code == "contact_method"
                else MESSAGE_HANDLING_LABELS
            )
            return raw, labels[raw], None, None

        if key.value_type == "multi_enum":
            if not isinstance(raw, list) or not raw:
                return (
                    None,
                    None,
                    None,
                    self._error(
                        "invalid_value",
                        f"value for {key_code} must be a non-empty array of codes from: "
                        + ", ".join(key.allowed_values)
                        + ". There is no 'none' code; clear the key to record that "
                        "nothing is needed.",
                        "value",
                    ),
                )
            codes: List[str] = []
            for item in raw:
                if not isinstance(item, str) or item not in key.allowed_values:
                    return (
                        None,
                        None,
                        None,
                        self._error(
                            "invalid_value",
                            f"value for {key_code} must be a non-empty array of codes "
                            "from: " + ", ".join(key.allowed_values) + ".",
                            "value",
                        ),
                    )
                if item not in codes:
                    codes.append(item)
            display = ", ".join(ACCESSIBILITY_LABELS[code] for code in codes)
            return codes, display, None, None

        if key.value_type == "language_tag":
            if not isinstance(raw, str):
                return (
                    None,
                    None,
                    None,
                    self._error(
                        "invalid_language_tag",
                        "value for language must be a BCP 47 language tag such as en-GB "
                        "or ur.",
                        "value",
                    ),
                )
            if not _BCP47_PATTERN.match(raw):
                return (
                    None,
                    None,
                    None,
                    self._error(
                        "invalid_language_tag",
                        f"value {raw!r} is not a syntactically valid BCP 47 language tag.",
                        "value",
                    ),
                )
            tag = _canonical_language_tag(raw)
            return tag, _language_display(tag), None, None

        if not isinstance(raw, dict):
            return (
                None,
                None,
                None,
                self._error(
                    "invalid_callback_window",
                    "value for callback_window must be an object with days, start, end "
                    "and time_zone.",
                    "value",
                ),
            )
        unexpected = [name for name in raw if name not in {"days", "start", "end", "time_zone"}]
        if unexpected:
            return (
                None,
                None,
                None,
                self._error(
                    "invalid_callback_window",
                    "callback_window accepts only days, start, end and time_zone; "
                    f"unexpected keys: {', '.join(sorted(unexpected))}.",
                    "value",
                ),
            )
        days_raw = raw.get("days")
        if not isinstance(days_raw, list) or not days_raw:
            return (
                None,
                None,
                None,
                self._error(
                    "invalid_callback_window",
                    "days must be a non-empty array of ISO 8601 weekday numbers, "
                    "1=Monday to 7=Sunday.",
                    "value",
                ),
            )
        days: List[int] = []
        for item in days_raw:
            if type(item) is not int or item < 1 or item > 7:
                return (
                    None,
                    None,
                    None,
                    self._error(
                        "invalid_callback_window",
                        "days must contain only ISO 8601 weekday numbers 1 to 7 as "
                        f"integers; {item!r} is not accepted.",
                        "value",
                    ),
                )
            if item not in days:
                days.append(item)
        days.sort()
        start = raw.get("start")
        end = raw.get("end")
        for name, value in (("start", start), ("end", end)):
            if not isinstance(value, str) or not _HHMM_PATTERN.match(value):
                return (
                    None,
                    None,
                    None,
                    self._error(
                        "invalid_callback_window",
                        f"{name} must be a 24-hour HH:MM local wall-clock time.",
                        "value",
                    ),
                )
        if not start < end:
            return (
                None,
                None,
                None,
                self._error(
                    "invalid_callback_window",
                    "start must be earlier than end within the same local day.",
                    "value",
                ),
            )
        zone = raw.get("time_zone")
        if not isinstance(zone, str) or zone != TIME_ZONE:
            return (
                None,
                None,
                None,
                self._error(
                    "invalid_callback_window",
                    f"time_zone must be {TIME_ZONE}; windows are stored as local "
                    "wall-clock times in the office time zone.",
                    "value",
                ),
            )
        window = CallbackWindow(days=days, start=start, end=end, time_zone=TIME_ZONE)
        outside = not (start >= ADVICE_LINE_OPEN and end <= ADVICE_LINE_CLOSE)
        flags = PreferenceFlags(outside_advice_line_hours=outside)
        display = f"{_format_days(days)} {start}-{end}"
        return window, display, flags, None

    @staticmethod
    def _dump_version(version):
        data = version.model_dump()
        data["flags"] = (
            version.flags.model_dump() if version.flags is not None else {}
        )
        return data

    @staticmethod
    def _dump_event(event):
        return {
            "event_id": event.event_id,
            "event_type": event.event_type,
            "occurred_at": event.occurred_at,
            "actor_staff_id": event.actor_staff_id,
            "person_reference": event.person_reference,
            "preference_key": event.preference_key,
            "preference_version_id": event.preference_version_id,
            "prior_version_id": event.prior_version_id,
            "resulting_version_id": event.resulting_version_id,
            "reason_code": event.reason_code,
            "reason_note": event.reason_note,
        }

    def _events_for_version(self, version_id):
        rows = [
            event
            for event in self.config.events.values()
            if event.preference_version_id == version_id
        ]
        rows.sort(key=lambda event: event.event_id)
        return rows

    def _validate_common_write(
        self, person_reference, preference_key, value, source_channel, consent_reference,
        reason_code=None, reason_note=None, reason_catalogue=CORRECTION_REASONS,
    ):
        refusal = self._check_person(person_reference)
        if refusal is not None:
            return None, None, None, refusal
        key, key_error = self._check_key(preference_key)
        if key_error is not None:
            return None, None, None, key_error
        refusal = self._check_source_channel(source_channel)
        if refusal is not None:
            return None, None, None, refusal
        refusal = self._check_consent(consent_reference)
        if refusal is not None:
            return None, None, None, refusal
        refusal = self._check_reason_code(reason_code, reason_catalogue)
        if refusal is not None:
            return None, None, None, refusal
        refusal = self._check_reason_note(reason_note)
        if refusal is not None:
            return None, None, None, refusal
        stored_value, display, flags, value_error = self._validate_value(
            preference_key, value
        )
        if value_error is not None:
            return None, None, None, value_error
        return key, (stored_value, display, flags), None, None

    def _stale_refusal(self, actual, message):
        return self._error(
            "stale_current_version",
            message,
            "expected_current_version_id",
            actual_current_version_id=(
                actual.preference_version_id if actual is not None else None
            ),
        )

    def _supersede_current(self, current, new_version_id):
        current.status = "superseded"
        current.superseded_by_version_id = new_version_id
        current.status_changed_at = self._now()
        current.status_changed_by_staff_id = self._staff()

    # ------------------------------------------------------------------- tools
    @tool
    def get_reference_data(self) -> dict:
        """Read the closed preference reference catalogue before any write.

        Returns every preference key (active and retired) with its value type, allowed
        values, multi-valued flag, validation note, booking relevance, sensitivity flag
        and status, plus the closed source channels, version statuses, correction and
        withdrawal reason codes, the fixed office time zone and the advice-line hours.

        Returns:
            A dict with time_zone, advice_line_open, advice_line_close,
            preference_keys, source_channels, statuses, correction_reason_codes and
            withdrawal_reason_codes.
        """
        keys = [
            key.model_dump()
            for key in sorted(
                self.config.preference_keys.values(),
                key=lambda row: [
                    entry["key_code"] for entry in PREFERENCE_KEY_CATALOGUE
                ].index(row.key_code)
                if row.key_code
                in [entry["key_code"] for entry in PREFERENCE_KEY_CATALOGUE]
                else 99,
            )
        ]
        return {
            "time_zone": TIME_ZONE,
            "advice_line_open": ADVICE_LINE_OPEN,
            "advice_line_close": ADVICE_LINE_CLOSE,
            "preference_keys": keys,
            "source_channels": list(SOURCE_CHANNELS),
            "statuses": list(VERSION_STATUSES),
            "correction_reason_codes": list(CORRECTION_REASONS),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASONS),
        }

    @tool
    def list_current_preferences(
        self,
        person_reference: str,
        purpose: Optional[Literal["booking", "contact"]] = None,
    ) -> dict:
        """Read the current preference value in force under each explicit key for a caller.

        Only versions with status current are returned; drafts, superseded, withdrawn and
        retracted versions never appear. Keys with no current version are reported as
        not_stated rather than omitted, and an unknown CaseLink person reference reads as
        all not_stated rather than an error.

        Args:
            person_reference: CaseLink person reference copied verbatim from the case
                coordinator; opaque, never inferred from a name or number.
            purpose: Optional filter. booking returns the booking-relevant keys,
                contact returns contact_method and message_handling, omitted returns all
                five catalogue keys.

        Returns:
            A dict with person_reference, purpose, as_of and a preferences array of rows
            (preference_key, status, preference_version_id, version_number, value,
            value_display, recorded_at, recorded_by_staff_id, flags).
        """
        refusal = self._check_person(person_reference)
        if refusal is not None:
            return refusal
        if purpose is not None and purpose not in ("booking", "contact"):
            return self._error(
                "invalid_purpose",
                "purpose must be booking, contact or omitted.",
                "purpose",
            )
        catalogue_order = [entry["key_code"] for entry in PREFERENCE_KEY_CATALOGUE]
        keys = [self.config.preference_keys[code] for code in catalogue_order]
        if purpose == "booking":
            keys = [key for key in keys if key.booking_relevant]
        elif purpose == "contact":
            keys = [
                key
                for key in keys
                if key.key_code in ("contact_method", "message_handling")
            ]
        rows = []
        for key in keys:
            current = self._current_version(person_reference, key.key_code)
            if current is None:
                rows.append(
                    {
                        "preference_key": key.key_code,
                        "status": "not_stated",
                        "preference_version_id": None,
                        "version_number": None,
                        "value": None,
                        "value_display": None,
                        "recorded_at": None,
                        "recorded_by_staff_id": None,
                        "flags": {},
                    }
                )
                continue
            rows.append(
                {
                    "preference_key": key.key_code,
                    "status": "current",
                    "preference_version_id": current.preference_version_id,
                    "version_number": current.version_number,
                    "value": (
                        current.value.model_dump()
                        if isinstance(current.value, CallbackWindow)
                        else current.value
                    ),
                    "value_display": current.value_display,
                    "recorded_at": current.recorded_at,
                    "recorded_by_staff_id": current.recorded_by_staff_id,
                    "flags": (
                        current.flags.model_dump() if current.flags is not None else {}
                    ),
                }
            )
        return {
            "person_reference": person_reference,
            "purpose": purpose,
            "as_of": self._now(),
            "preferences": rows,
        }

    @tool
    def record_preference(
        self,
        person_reference: str,
        preference_key: PreferenceKeyCode,
        value: PreferenceValue,
        source_channel: SourceChannel,
        consent_reference: str,
        expected_current_version_id: Optional[str],
        source_reference: Optional[str] = None,
        reason_code: Optional[CorrectionReason] = None,
        reason_note: Optional[str] = None,
    ) -> dict:
        """Record a stated preference as an immediately current version, superseding the prior one.

        The key must be an active catalogue code and the value must satisfy its value
        schema. The write is refused, with nothing changed, when
        expected_current_version_id does not equal the key's actual current version id
        (pass explicit null when the key has no current version); the refusal returns
        actual_current_version_id so the adviser can re-read and re-decide.

        Args:
            person_reference: CaseLink person reference from the case coordinator;
                opaque, non-blank, never a name or number.
            preference_key: Explicit key code: contact_method, language, accessibility,
                callback_window or message_handling.
            value: Typed by key: a code string for contact_method, language (BCP 47 tag)
                or message_handling; a non-empty array of codes for accessibility; an
                object {days, start, end, time_zone} for callback_window.
            source_channel: How the caller stated it: phone_call, in_person, letter,
                email or interpreter_assisted.
            consent_reference: Non-blank CallDesk consent record id asserted to cover
                this storage; recorded as asserted evidence, not evaluated.
            expected_current_version_id: The key's current preference_version_id just
                read, or explicit null when the key has no current version.
            source_reference: Optional opaque originating evidence id such as a CallDesk
                call record id; stored verbatim and not resolved.
            reason_code: Optional correction reason retained with the event:
                recorded_against_wrong_person, value_misheard, wrong_key or
                caller_did_not_say.
            reason_note: Optional free-text explanation retained with the event.

        Returns:
            The new version with preference_version_id, version_number, status, value,
            value_display, recorded_at, supersedes_version_id, superseded_version_id and
            flags; cite preference_version_id downstream.
        """
        refusal = self._check_expected(expected_current_version_id)
        if refusal is not None:
            return refusal
        key, payload, _, refusal = self._validate_common_write(
            person_reference,
            preference_key,
            value,
            source_channel,
            consent_reference,
            reason_code,
            reason_note,
        )
        if refusal is not None:
            return refusal
        stored_value, display, flags = payload
        actual = self._current_version(person_reference, preference_key)
        actual_id = actual.preference_version_id if actual is not None else None
        if expected_current_version_id != actual_id:
            return self._stale_refusal(
                actual,
                "expected_current_version_id does not match the current version of this "
                "key; nothing was written. Re-read the current version and retry.",
            )
        predecessor = self._latest_non_draft(person_reference, preference_key)
        version_number = self._next_version_number(person_reference, preference_key)
        version_id = self._alloc_version_id()
        version = PreferenceVersion(
            preference_version_id=version_id,
            person_reference=person_reference,
            preference_key=preference_key,
            version_number=version_number,
            status="current",
            value=stored_value,
            value_display=display,
            recorded_at=self._now(),
            draft_created_at=None,
            recorded_by_staff_id=self._staff(),
            source_channel=source_channel,
            source_reference=source_reference,
            consent_reference=consent_reference,
            supersedes_version_id=(
                predecessor.preference_version_id if predecessor is not None else None
            ),
            superseded_by_version_id=None,
            status_changed_at=None,
            status_changed_by_staff_id=None,
            status_reason_code=None,
            status_reason_note=None,
            flags=flags,
        )
        self.config.versions[version_id] = version
        self._record_chain_counter(person_reference, preference_key, version_number)
        if actual is not None:
            self._supersede_current(actual, version_id)
        self._add_event(
            version_id,
            person_reference,
            preference_key,
            "version_recorded",
            prior_version_id=(
                predecessor.preference_version_id if predecessor is not None else None
            ),
            resulting_version_id=version_id,
            reason_code=reason_code,
            reason_note=reason_note,
        )
        if actual is not None:
            self._add_event(
                actual.preference_version_id,
                person_reference,
                preference_key,
                "version_superseded",
                prior_version_id=actual.preference_version_id,
                resulting_version_id=version_id,
                reason_code=reason_code,
                reason_note=reason_note,
            )
        return {
            "preference_version_id": version_id,
            "person_reference": person_reference,
            "preference_key": preference_key,
            "version_number": version_number,
            "status": "current",
            "value": (
                stored_value.model_dump()
                if isinstance(stored_value, CallbackWindow)
                else stored_value
            ),
            "value_display": display,
            "recorded_at": version.recorded_at,
            "recorded_by_staff_id": version.recorded_by_staff_id,
            "supersedes_version_id": version.supersedes_version_id,
            "superseded_version_id": actual_id,
            "flags": flags.model_dump() if flags is not None else {},
        }

    @tool
    def create_preference_draft(
        self,
        person_reference: str,
        preference_key: PreferenceKeyCode,
        value: PreferenceValue,
        source_channel: SourceChannel,
        consent_reference: str,
        source_reference: Optional[str] = None,
    ) -> dict:
        """Stage an unconfirmed preference as a draft without changing the current value.

        The draft is owned by the signed-in adviser, is invisible to
        list_current_preferences, and affects no booking or contact decision until it is
        applied. The same key, value and consent validation as record_preference applies,
        but no expected-current guard is required.

        Args:
            person_reference: CaseLink person reference, non-blank and opaque.
            preference_key: Explicit active key code.
            value: Typed by key exactly as for record_preference.
            source_channel: phone_call, in_person, letter, email or
                interpreter_assisted.
            consent_reference: Non-blank CallDesk consent record id asserted to cover
                this storage.
            source_reference: Optional opaque originating evidence id.

        Returns:
            The draft version with preference_version_id, version_number, status draft,
            value, value_display and draft_created_at; apply or discard it by that id.
        """
        key, payload, _, refusal = self._validate_common_write(
            person_reference,
            preference_key,
            value,
            source_channel,
            consent_reference,
        )
        if refusal is not None:
            return refusal
        stored_value, display, flags = payload
        version_number = self._next_version_number(person_reference, preference_key)
        version_id = self._alloc_version_id()
        version = PreferenceVersion(
            preference_version_id=version_id,
            person_reference=person_reference,
            preference_key=preference_key,
            version_number=version_number,
            status="draft",
            value=stored_value,
            value_display=display,
            recorded_at=None,
            draft_created_at=self._now(),
            recorded_by_staff_id=self._staff(),
            source_channel=source_channel,
            source_reference=source_reference,
            consent_reference=consent_reference,
            supersedes_version_id=None,
            superseded_by_version_id=None,
            status_changed_at=None,
            status_changed_by_staff_id=None,
            status_reason_code=None,
            status_reason_note=None,
            flags=flags,
        )
        self.config.versions[version_id] = version
        self._record_chain_counter(person_reference, preference_key, version_number)
        self._add_event(
            version_id,
            person_reference,
            preference_key,
            "draft_created",
            resulting_version_id=version_id,
        )
        return {
            "preference_version_id": version_id,
            "person_reference": person_reference,
            "preference_key": preference_key,
            "version_number": version_number,
            "status": "draft",
            "value": (
                stored_value.model_dump()
                if isinstance(stored_value, CallbackWindow)
                else stored_value
            ),
            "value_display": display,
            "recorded_at": None,
            "draft_created_at": version.draft_created_at,
            "recorded_by_staff_id": version.recorded_by_staff_id,
            "source_channel": source_channel,
            "source_reference": source_reference,
            "consent_reference": consent_reference,
            "supersedes_version_id": None,
            "superseded_version_id": None,
        }

    @tool
    def update_preference_draft(
        self,
        preference_version_id: str,
        value: Optional[PreferenceValue] = None,
        source_channel: Optional[SourceChannel] = None,
        source_reference: Optional[str] = None,
        consent_reference: Optional[str] = None,
    ) -> dict:
        """Amend the signed-in adviser's own unapplied draft in place.

        Supplied fields replace the stored ones after the same per-key validation as
        record_preference; omitted fields keep their stored values. The person reference
        and key cannot be changed, and current reads stay unchanged.

        Args:
            preference_version_id: Draft id from create_preference_draft or
                list_my_drafts.
            value: Replacement value, typed by the draft's key.
            source_channel: Replacement source channel: phone_call, in_person, letter,
                email or interpreter_assisted.
            source_reference: Replacement opaque originating evidence id.
            consent_reference: Replacement non-blank CallDesk consent record id.

        Returns:
            The amended draft with preference_version_id, version_number, status draft,
            value, value_display, source_channel, source_reference and consent_reference.
        """
        if not isinstance(preference_version_id, str) or not preference_version_id.strip():
            return self._error(
                "invalid_preference_version_id",
                "preference_version_id must be a non-blank version id.",
                "preference_version_id",
            )
        version = self.config.versions.get(preference_version_id)
        if version is None:
            return self._error(
                "version_not_found",
                f"No version with preference_version_id {preference_version_id} exists.",
                "preference_version_id",
            )
        if version.recorded_by_staff_id != self._staff():
            return self._error(
                "draft_owned_by_other_adviser",
                "Only the adviser who created a draft may amend it.",
                "preference_version_id",
            )
        if version.status != "draft":
            return self._error(
                "draft_not_open",
                "Only an unapplied draft can be amended; this version has status "
                f"{version.status}.",
                "preference_version_id",
            )
        new_channel = version.source_channel if source_channel is None else source_channel
        new_consent = (
            version.consent_reference if consent_reference is None else consent_reference
        )
        new_value = version.value if value is None else value
        new_source_reference = (
            version.source_reference if source_reference is None else source_reference
        )
        if source_reference is not None and not isinstance(source_reference, str):
            return self._error(
                "invalid_source_reference",
                "source_reference must be an opaque text id.",
                "source_reference",
            )
        refusal = self._check_source_channel(new_channel)
        if refusal is not None:
            return refusal
        refusal = self._check_consent(new_consent)
        if refusal is not None:
            return refusal
        stored_value, display, flags, value_error = self._validate_value(
            version.preference_key, new_value
        )
        if value_error is not None:
            return value_error
        version.value = stored_value
        version.value_display = display
        version.flags = flags
        version.source_channel = new_channel
        version.consent_reference = new_consent
        version.source_reference = new_source_reference
        self._add_event(
            version.preference_version_id,
            version.person_reference,
            version.preference_key,
            "draft_updated",
            resulting_version_id=version.preference_version_id,
        )
        return {
            "preference_version_id": version.preference_version_id,
            "person_reference": version.person_reference,
            "preference_key": version.preference_key,
            "version_number": version.version_number,
            "status": "draft",
            "value": (
                stored_value.model_dump()
                if isinstance(stored_value, CallbackWindow)
                else stored_value
            ),
            "value_display": display,
            "source_channel": new_channel,
            "source_reference": new_source_reference,
            "consent_reference": new_consent,
            "draft_created_at": version.draft_created_at,
        }

    @tool
    def apply_preference_draft(
        self,
        preference_version_id: str,
        expected_current_version_id: Optional[str],
        reason_code: Optional[CorrectionReason] = None,
        reason_note: Optional[str] = None,
    ) -> dict:
        """Promote the signed-in adviser's own draft to current, superseding the prior value.

        The draft's recorded_at becomes the apply instant and the prior current version
        is superseded in the same operation. Nothing is written when
        expected_current_version_id no longer matches the key's current version (pass
        explicit null when the key has none); the refusal returns
        actual_current_version_id.

        Args:
            preference_version_id: Draft id from create_preference_draft or
                list_my_drafts.
            expected_current_version_id: The key's current preference_version_id just
                re-read, or explicit null when the key has no current version.
            reason_code: Optional correction reason retained with the events:
                recorded_against_wrong_person, value_misheard, wrong_key or
                caller_did_not_say.
            reason_note: Optional free-text explanation retained with the events.

        Returns:
            The now-current version with preference_version_id, version_number, value,
            value_display, recorded_at, supersedes_version_id, superseded_version_id and
            flags.
        """
        refusal = self._check_expected(expected_current_version_id)
        if refusal is not None:
            return refusal
        refusal = self._check_reason_code(reason_code, CORRECTION_REASONS)
        if refusal is not None:
            return refusal
        refusal = self._check_reason_note(reason_note)
        if refusal is not None:
            return refusal
        if not isinstance(preference_version_id, str) or not preference_version_id.strip():
            return self._error(
                "invalid_preference_version_id",
                "preference_version_id must be a non-blank version id.",
                "preference_version_id",
            )
        version = self.config.versions.get(preference_version_id)
        if version is None:
            return self._error(
                "version_not_found",
                f"No version with preference_version_id {preference_version_id} exists.",
                "preference_version_id",
            )
        if version.recorded_by_staff_id != self._staff():
            return self._error(
                "draft_owned_by_other_adviser",
                "Only the adviser who created a draft may apply it.",
                "preference_version_id",
            )
        if version.status != "draft":
            return self._error(
                "draft_not_open",
                "Only an unapplied draft can be applied; this version has status "
                f"{version.status}.",
                "preference_version_id",
            )
        actual = self._current_version(version.person_reference, version.preference_key)
        actual_id = actual.preference_version_id if actual is not None else None
        if expected_current_version_id != actual_id:
            return self._stale_refusal(
                actual,
                "expected_current_version_id does not match the current version of this "
                "key; nothing was applied. Re-read the current version and retry.",
            )
        version.status = "current"
        version.recorded_at = self._now()
        version.supersedes_version_id = actual_id
        version.superseded_by_version_id = None
        version.status_changed_at = None
        version.status_changed_by_staff_id = None
        version.status_reason_code = None
        version.status_reason_note = None
        if actual is not None:
            self._supersede_current(actual, version.preference_version_id)
        self._add_event(
            version.preference_version_id,
            version.person_reference,
            version.preference_key,
            "draft_applied",
            prior_version_id=actual_id,
            resulting_version_id=version.preference_version_id,
            reason_code=reason_code,
            reason_note=reason_note,
        )
        if actual is not None:
            self._add_event(
                actual.preference_version_id,
                version.person_reference,
                version.preference_key,
                "version_superseded",
                prior_version_id=actual.preference_version_id,
                resulting_version_id=version.preference_version_id,
                reason_code=reason_code,
                reason_note=reason_note,
            )
        return {
            "preference_version_id": version.preference_version_id,
            "person_reference": version.person_reference,
            "preference_key": version.preference_key,
            "version_number": version.version_number,
            "status": "current",
            "value": (
                version.value.model_dump()
                if isinstance(version.value, CallbackWindow)
                else version.value
            ),
            "value_display": version.value_display,
            "recorded_at": version.recorded_at,
            "draft_created_at": version.draft_created_at,
            "recorded_by_staff_id": version.recorded_by_staff_id,
            "supersedes_version_id": actual_id,
            "superseded_version_id": actual_id,
            "flags": version.flags.model_dump() if version.flags is not None else {},
        }

    @tool
    def discard_preference_draft(self, preference_version_id: str) -> dict:
        """Destroy the signed-in adviser's own unapplied draft, leaving no current value.

        The draft version is hard-deleted and its version_number stays retired, while one
        draft_discarded event is retained in activity so the gap can be explained. No
        current value is created, changed or restored.

        Args:
            preference_version_id: Draft id from create_preference_draft or
                list_my_drafts.

        Returns:
            A dict with preference_version_id, person_reference, preference_key,
            discarded true, discarded_at, event_id and the key's current_version_id.
        """
        if not isinstance(preference_version_id, str) or not preference_version_id.strip():
            return self._error(
                "invalid_preference_version_id",
                "preference_version_id must be a non-blank version id.",
                "preference_version_id",
            )
        version = self.config.versions.get(preference_version_id)
        if version is None:
            return self._error(
                "version_not_found",
                f"No version with preference_version_id {preference_version_id} exists.",
                "preference_version_id",
            )
        if version.recorded_by_staff_id != self._staff():
            return self._error(
                "draft_owned_by_other_adviser",
                "Only the adviser who created a draft may discard it.",
                "preference_version_id",
            )
        if version.status != "draft":
            return self._error(
                "draft_not_open",
                "Only an unapplied draft can be discarded; use "
                "retract_preference_version or clear_preference for an effective version.",
                "preference_version_id",
            )
        person_reference = version.person_reference
        preference_key = version.preference_key
        version_number = version.version_number
        del self.config.versions[preference_version_id]
        self._record_chain_counter(person_reference, preference_key, version_number)
        event = self._add_event(
            preference_version_id,
            person_reference,
            preference_key,
            "draft_discarded",
            prior_version_id=preference_version_id,
        )
        current = self._current_version(person_reference, preference_key)
        return {
            "preference_version_id": preference_version_id,
            "person_reference": person_reference,
            "preference_key": preference_key,
            "discarded": True,
            "discarded_at": event.occurred_at,
            "event_id": event.event_id,
            "current_version_id": (
                current.preference_version_id if current is not None else None
            ),
        }

    @tool
    def get_preference_version(self, preference_version_id: str) -> dict:
        """Read one preference version in full, with its chain links and events.

        Retained terminal versions stay readable. A discarded draft no longer exists and
        is refused; only its events remain visible through list_preference_activity.

        Args:
            preference_version_id: Version id returned by a write, a current read, a
                history read or an activity event.

        Returns:
            The complete version record plus an events array for that version, so an
            adviser can justify why a value was or was not used downstream.
        """
        if not isinstance(preference_version_id, str) or not preference_version_id.strip():
            return self._error(
                "invalid_preference_version_id",
                "preference_version_id must be a non-blank version id.",
                "preference_version_id",
            )
        version = self.config.versions.get(preference_version_id)
        if version is None:
            discarded = any(
                event.preference_version_id == preference_version_id
                and event.event_type == "draft_discarded"
                for event in self.config.events.values()
            )
            if discarded:
                return self._error(
                    "draft_not_found",
                    f"Draft {preference_version_id} was discarded and no longer exists; "
                    "its retained events are visible through list_preference_activity.",
                    "preference_version_id",
                )
            return self._error(
                "version_not_found",
                f"No version with preference_version_id {preference_version_id} exists.",
                "preference_version_id",
            )
        data = self._dump_version(version)
        data["events"] = [
            self._dump_event(event)
            for event in self._events_for_version(preference_version_id)
        ]
        return data

    @tool
    def list_preference_history(
        self, person_reference: str, preference_key: str
    ) -> dict:
        """Read the whole version chain for one caller and key, newest first.

        Retained superseded, withdrawn and retracted versions are included; discarded
        drafts are absent from the chain but their events remain in activity. An unknown
        person or a key never recorded returns an empty versions array, not an error.

        Args:
            person_reference: CaseLink person reference copied verbatim.
            preference_key: Explicit key code: contact_method, language, accessibility,
                callback_window or message_handling.

        Returns:
            A dict with person_reference, preference_key, current_version_id (or null),
            chain_length and a versions array ordered by descending version_number.
        """
        refusal = self._check_person(person_reference)
        if refusal is not None:
            return refusal
        key, key_error = self._check_key(preference_key, require_active=False)
        if key_error is not None:
            return key_error
        chain = self._chain_versions(person_reference, preference_key)
        current = None
        rows = []
        for version in reversed(chain):
            if version.status == "current":
                current = version.preference_version_id
            rows.append(
                {
                    "preference_version_id": version.preference_version_id,
                    "version_number": version.version_number,
                    "status": version.status,
                    "value": (
                        version.value.model_dump()
                        if isinstance(version.value, CallbackWindow)
                        else version.value
                    ),
                    "value_display": version.value_display,
                    "recorded_at": version.recorded_at,
                    "recorded_by_staff_id": version.recorded_by_staff_id,
                    "source_channel": version.source_channel,
                    "supersedes_version_id": version.supersedes_version_id,
                    "superseded_by_version_id": version.superseded_by_version_id,
                    "status_reason_code": version.status_reason_code,
                    "status_reason_note": version.status_reason_note,
                    "flags": (
                        version.flags.model_dump() if version.flags is not None else {}
                    ),
                }
            )
        return {
            "person_reference": person_reference,
            "preference_key": preference_key,
            "current_version_id": current,
            "chain_length": len(rows),
            "versions": rows,
        }

    @tool
    def retract_preference_version(
        self,
        preference_version_id: str,
        reason_code: CorrectionReason,
        reason_note: Optional[str] = None,
    ) -> dict:
        """Disavow a wrong or misheard current version, restoring a genuine superseded value.

        The version becomes retracted and stops being current. Its immediate predecessor
        returns to current only when that predecessor ended superseded; when the
        predecessor was withdrawn or there is none, the key reads not_stated. A
        superseded version can only be retracted once its newer successor has itself been
        retracted, and a draft is discarded rather than retracted.

        Args:
            preference_version_id: Current version id from list_current_preferences,
                list_preference_history or get_preference_version.
            reason_code: Correction reason: recorded_against_wrong_person,
                value_misheard, wrong_key or caller_did_not_say.
            reason_note: Optional free-text explanation retained with the retraction.

        Returns:
            The retracted version with status retracted, status_changed_at,
            status_reason_code, restored_version_id and the key's current_version_id.
        """
        if not isinstance(preference_version_id, str) or not preference_version_id.strip():
            return self._error(
                "invalid_preference_version_id",
                "preference_version_id must be a non-blank version id.",
                "preference_version_id",
            )
        if reason_code is None or (
            not isinstance(reason_code, str) or reason_code not in CORRECTION_REASONS
        ):
            return self._error(
                "invalid_reason_code",
                "reason_code must be a correction reason: "
                + ", ".join(CORRECTION_REASONS)
                + ".",
                "reason_code",
            )
        refusal = self._check_reason_note(reason_note)
        if refusal is not None:
            return refusal
        version = self.config.versions.get(preference_version_id)
        if version is None:
            return self._error(
                "version_not_found",
                f"No version with preference_version_id {preference_version_id} exists.",
                "preference_version_id",
            )
        if version.status == "draft":
            return self._error(
                "draft_not_open",
                "This version is an unapplied draft; use discard_preference_draft instead "
                "of retracting it.",
                "preference_version_id",
            )
        if version.status == "superseded":
            return self._error(
                "newer_version_must_be_retracted_first",
                "This version is superseded; retract the newer version of the chain first.",
                "preference_version_id",
            )
        if version.status != "current":
            return self._error(
                "version_not_current",
                "Only a current version can be retracted; this version has status "
                f"{version.status} and its history stays readable.",
                "preference_version_id",
            )
        person_reference = version.person_reference
        preference_key = version.preference_key
        chain = [
            row
            for row in self._chain_versions(person_reference, preference_key)
            if row.version_number < version.version_number and row.status != "draft"
        ]
        predecessor = chain[-1] if chain else None
        version.status = "retracted"
        version.superseded_by_version_id = None
        version.status_changed_at = self._now()
        version.status_changed_by_staff_id = self._staff()
        version.status_reason_code = reason_code
        version.status_reason_note = reason_note
        self._add_event(
            preference_version_id,
            person_reference,
            preference_key,
            "version_retracted",
            prior_version_id=(
                predecessor.preference_version_id if predecessor is not None else None
            ),
            resulting_version_id=preference_version_id,
            reason_code=reason_code,
            reason_note=reason_note,
        )
        restored_id = None
        if predecessor is not None and predecessor.status == "superseded":
            predecessor.status = "current"
            predecessor.superseded_by_version_id = None
            predecessor.status_changed_at = self._now()
            predecessor.status_changed_by_staff_id = self._staff()
            predecessor.status_reason_code = None
            predecessor.status_reason_note = None
            restored_id = predecessor.preference_version_id
            self._add_event(
                predecessor.preference_version_id,
                person_reference,
                preference_key,
                "version_restored",
                prior_version_id=preference_version_id,
                resulting_version_id=predecessor.preference_version_id,
                reason_code=reason_code,
                reason_note=reason_note,
            )
        current = self._current_version(person_reference, preference_key)
        return {
            "preference_version_id": preference_version_id,
            "person_reference": person_reference,
            "preference_key": preference_key,
            "status": "retracted",
            "status_changed_at": version.status_changed_at,
            "status_changed_by_staff_id": version.status_changed_by_staff_id,
            "status_reason_code": reason_code,
            "status_reason_note": reason_note,
            "restored_version_id": restored_id,
            "current_version_id": (
                current.preference_version_id if current is not None else None
            ),
        }

    @tool
    def clear_preference(
        self,
        person_reference: str,
        preference_key: PreferenceKeyCode,
        expected_current_version_id: str,
        reason_code: WithdrawalReason,
        reason_note: Optional[str] = None,
    ) -> dict:
        """Record that the caller withdrew a preference, leaving no current value for the key.

        The current version becomes withdrawn and the key then reads not_stated; no
        substitute value is fabricated and no earlier version is restored. Nothing is
        written when expected_current_version_id is not the key's actual current version
        id; the refusal returns actual_current_version_id.

        Args:
            person_reference: CaseLink person reference copied verbatim.
            preference_key: Explicit key code whose current value is withdrawn.
            expected_current_version_id: The key's current preference_version_id just
                read.
            reason_code: Withdrawal reason: caller_withdrew_preference or
                consent_withdrawn.
            reason_note: Optional free-text explanation retained with the withdrawal.

        Returns:
            The withdrawn version with status withdrawn, status_changed_at,
            status_reason_code, current_version_id null and the retained event_id.
        """
        refusal = self._check_person(person_reference)
        if refusal is not None:
            return refusal
        key, key_error = self._check_key(preference_key)
        if key_error is not None:
            return key_error
        if not isinstance(expected_current_version_id, str) or not expected_current_version_id.strip():
            return self._error(
                "invalid_expected_current_version_id",
                "expected_current_version_id must be the key's current "
                "preference_version_id just read.",
                "expected_current_version_id",
            )
        if reason_code is None or (
            not isinstance(reason_code, str) or reason_code not in WITHDRAWAL_REASONS
        ):
            return self._error(
                "invalid_reason_code",
                "reason_code must be a withdrawal reason: "
                + ", ".join(WITHDRAWAL_REASONS)
                + "; correction reasons belong to retract_preference_version.",
                "reason_code",
            )
        refusal = self._check_reason_note(reason_note)
        if refusal is not None:
            return refusal
        actual = self._current_version(person_reference, preference_key)
        if actual is None:
            return self._error(
                "no_current_version",
                "This person has no current version for the key, so there is nothing to "
                "clear.",
                "preference_key",
            )
        if expected_current_version_id != actual.preference_version_id:
            return self._stale_refusal(
                actual,
                "expected_current_version_id does not match the current version of this "
                "key; nothing was written. Re-read the current version and retry.",
            )
        actual.status = "withdrawn"
        actual.superseded_by_version_id = None
        actual.status_changed_at = self._now()
        actual.status_changed_by_staff_id = self._staff()
        actual.status_reason_code = reason_code
        actual.status_reason_note = reason_note
        event = self._add_event(
            actual.preference_version_id,
            person_reference,
            preference_key,
            "version_withdrawn",
            prior_version_id=actual.preference_version_id,
            reason_code=reason_code,
            reason_note=reason_note,
        )
        return {
            "preference_version_id": actual.preference_version_id,
            "person_reference": person_reference,
            "preference_key": preference_key,
            "status": "withdrawn",
            "status_changed_at": actual.status_changed_at,
            "status_changed_by_staff_id": actual.status_changed_by_staff_id,
            "status_reason_code": reason_code,
            "status_reason_note": reason_note,
            "current_version_id": None,
            "event_id": event.event_id,
        }

    @tool
    def list_preference_activity(
        self,
        person_reference: Optional[str] = None,
        occurred_from: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        occurred_to: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        event_types: Optional[List[str]] = None,
    ) -> dict:
        """Read ordered preference events for handover by reference, newest first.

        Retained events survive retraction, withdrawal and draft discard, so a discarded
        draft can still be explained. All filters are optional and combined.

        Args:
            person_reference: Optional CaseLink person reference to restrict to one
                caller.
            occurred_from: Optional inclusive lower bound on occurred_at, as an instant
                such as 2026-07-20T13:00:00Z.
            occurred_to: Optional inclusive upper bound on occurred_at, as an instant
                such as 2026-07-20T16:00:00Z (the 17:00 local shift end).
            event_types: Optional event types to include: version_recorded,
                version_superseded, draft_created, draft_updated, draft_applied,
                draft_discarded, version_withdrawn, version_retracted, version_restored.

        Returns:
            A dict with count and an events array (event_id, event_type, occurred_at,
            actor_staff_id, person_reference, preference_key, version ids, reasons).
        """
        if person_reference is not None and not isinstance(person_reference, str):
            return self._error(
                "invalid_person_reference",
                "person_reference must be a CaseLink person reference string.",
                "person_reference",
            )
        lower = None
        upper = None
        if occurred_from is not None:
            lower = self._parse_instant(occurred_from)
            if lower is None:
                return self._error(
                    "invalid_instant",
                    "occurred_from must be an ISO-8601 instant such as "
                    "2026-07-20T13:00:00Z.",
                    "occurred_from",
                )
        if occurred_to is not None:
            upper = self._parse_instant(occurred_to)
            if upper is None:
                return self._error(
                    "invalid_instant",
                    "occurred_to must be an ISO-8601 instant such as "
                    "2026-07-20T16:00:00Z.",
                    "occurred_to",
                )
        wanted: Optional[List[str]] = None
        if event_types is not None:
            if not isinstance(event_types, list) or not all(
                isinstance(item, str) for item in event_types
            ):
                return self._error(
                    "invalid_event_type",
                    "event_types must be an array of event type codes.",
                    "event_types",
                )
            for item in event_types:
                if item not in EVENT_TYPES:
                    return self._error(
                        "invalid_event_type",
                        f"event_types contains {item!r}, which is outside the closed event "
                        "catalogue: " + ", ".join(EVENT_TYPES) + ".",
                        "event_types",
                    )
            wanted = list(event_types)
        selected = []
        for event in self.config.events.values():
            if person_reference is not None and event.person_reference != person_reference:
                continue
            if wanted is not None and event.event_type not in wanted:
                continue
            instant = self._parse_instant(event.occurred_at)
            if instant is None:
                continue
            if lower is not None and instant < lower:
                continue
            if upper is not None and instant > upper:
                continue
            selected.append((instant, event.event_id, event))
        selected.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return {
            "count": len(selected),
            "events": [self._dump_event(item[2]) for item in selected],
        }

    @tool
    def list_my_drafts(self, person_reference: Optional[str] = None) -> dict:
        """List the signed-in adviser's own unapplied drafts, oldest first.

        Only versions with status draft authored by the signed-in adviser are returned;
        other advisers' drafts and every applied, discarded, withdrawn or retracted
        version are excluded. Use it to finish or discard a draft before the 17:00 local
        handover.

        Args:
            person_reference: Optional CaseLink person reference to restrict the list to
                one caller.

        Returns:
            A dict with count and a drafts array (preference_version_id,
            person_reference, preference_key, version_number, value, value_display,
            source fields, draft_created_at).
        """
        if person_reference is not None:
            if not isinstance(person_reference, str):
                return self._error(
                    "invalid_person_reference",
                    "person_reference must be a CaseLink person reference string.",
                    "person_reference",
                )
        rows = []
        for version in self.config.versions.values():
            if version.status != "draft":
                continue
            if version.recorded_by_staff_id != self._staff():
                continue
            if person_reference is not None and version.person_reference != person_reference:
                continue
            rows.append(version)
        rows.sort(key=lambda version: (version.draft_created_at or "", version.preference_version_id))
        drafts = []
        for version in rows:
            drafts.append(
                {
                    "preference_version_id": version.preference_version_id,
                    "person_reference": version.person_reference,
                    "preference_key": version.preference_key,
                    "version_number": version.version_number,
                    "value": (
                        version.value.model_dump()
                        if isinstance(version.value, CallbackWindow)
                        else version.value
                    ),
                    "value_display": version.value_display,
                    "source_channel": version.source_channel,
                    "source_reference": version.source_reference,
                    "consent_reference": version.consent_reference,
                    "draft_created_at": version.draft_created_at,
                }
            )
        return {"count": len(drafts), "drafts": drafts}


TOOL_CLASS = PreferenceBook
