"""CallDesk - live-call intake console for the Millbrook Community Advice line.

Handling advisers open call records, record consent decisions and withdrawals,
capture the caller's stated and caller-confirmed contact details, record the
opaque CaseLink person/household/referral references, and raise, submit or
cancel callback requests for the contact desk.
"""

from datetime import datetime, time as dtime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tz database availability
    from zoneinfo import ZoneInfo

    _LONDON_TZ = ZoneInfo("Europe/London")
except Exception:  # pragma: no cover
    _LONDON_TZ = timezone(timedelta(hours=1))

DEFAULT_CURRENT_TIME = "2026-07-20T14:00:00+00:00"
SIGNED_IN_ADVISER_ID = "A-104"
ADVICE_LINE_QUEUE = "advice_line"
OPEN_LOCAL = dtime(9, 0)
CLOSE_LOCAL = dtime(17, 0)

CONSENT_PURPOSES: List[str] = ["store_case_information", "callback_contact"]
CONSENT_STATEMENTS: List[Dict[str, str]] = [
    {"version": "CS-2026-01", "effective": "2026-01-05"},
    {"version": "CS-2026-02", "effective": "2026-06-01"},
]
STATEMENT_VERSIONS: List[str] = ["CS-2026-01", "CS-2026-02"]
CALL_STATES: List[str] = ["in_progress", "completed", "voided"]
CALLBACK_STATES: List[str] = ["draft", "submitted", "cancelled"]
CALLBACK_CHANNELS: List[str] = ["voice_call", "sms"]
CANCELLATION_REASON_CODES: List[str] = [
    "referral_withdrawn",
    "consent_withdrawn",
    "caller_cancelled",
    "duplicate",
    "wrong_person",
    "other",
]
DIRECTIONS: List[str] = ["inbound", "outbound_callback"]
LINK_KINDS: List[str] = ["person", "household", "referral"]
DISPOSITION_CODES: List[str] = [
    "advice_given",
    "callback_requested",
    "appointment_requested",
    "referral_requested",
    "declined_consent",
    "wrong_number",
    "caller_ended",
    "transferred_out",
    "duplicate_call",
]
STORED_CASE_DISPOSITIONS: List[str] = [
    "advice_given",
    "callback_requested",
    "appointment_requested",
    "referral_requested",
]

DispositionCode = Literal[
    "advice_given",
    "callback_requested",
    "appointment_requested",
    "referral_requested",
    "declined_consent",
    "wrong_number",
    "caller_ended",
    "transferred_out",
    "duplicate_call",
]
CancellationReason = Literal[
    "referral_withdrawn",
    "consent_withdrawn",
    "caller_cancelled",
    "duplicate",
    "wrong_person",
    "other",
]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _err(code: str, message: str, field: str) -> Dict[str, Any]:
    """Build the CallDesk refusal envelope."""
    return {"error": {"code": code, "message": message, "field": field}}


def _parse_instant(value: Any) -> Optional[datetime]:
    """Parse an ISO-8601 instant; naive values are read as UTC."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _iso(moment: datetime) -> str:
    """Render an instant in UTC ISO-8601 form."""
    return moment.astimezone(timezone.utc).isoformat()


def _local_iso(moment: Optional[datetime]) -> Optional[str]:
    """Render an instant in Europe/London local time."""
    if moment is None:
        return None
    return moment.astimezone(_LONDON_TZ).isoformat()


def _normalize_phone(raw: Any) -> Optional[str]:
    """Normalise a spoken UK number to E.164, or return None when unparseable."""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    digits = "".join(ch for ch in text if ch.isdigit())
    if not digits:
        return None
    if text.startswith("+"):
        candidate = "+" + digits
    elif text.startswith("00"):
        candidate = "+" + digits[2:]
    elif digits.startswith("0"):
        candidate = "+44" + digits[1:]
    elif digits.startswith("44") and len(digits) == 12:
        candidate = "+" + digits
    else:
        return None
    body = candidate[1:]
    if not body.isdigit() or body.startswith("0"):
        return None
    if not (7 <= len(body) <= 15):
        return None
    return candidate


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


class Adviser(BaseModel):
    """A Millbrook Community Advice adviser (reference record)."""

    adviser_id: str = Field(description="Opaque adviser identifier, e.g. A-104.")
    display_name: str = Field(description="Display name shown on the console.")
    role: Literal["paid", "volunteer"] = Field(description="Paid staff or volunteer adviser.")
    shift: Literal["morning", "afternoon"] = Field(description="Shift the adviser normally works.")


class ContactConfirmation(BaseModel):
    """The caller's own verbal confirmation of a contact number (evidence only)."""

    e164: str = Field(description="Confirmed number in E.164 form.")
    confirmed_at: str = Field(description="ISO-8601 UTC instant of the confirmation.")
    confirmed_by: Literal["caller"] = Field(default="caller", description="Always the caller.")
    method: Literal["verbal"] = Field(default="verbal", description="Always verbal on a live call.")
    adviser_id: str = Field(description="The adviser who recorded the confirmation.")


class ConsentEntry(BaseModel):
    """One append-only consent decision recorded on a call."""

    consent_id: str = Field(description="Opaque consent identifier, e.g. consent-0001.")
    call_id: str = Field(description="The call the decision belongs to.")
    purpose: Literal["store_case_information", "callback_contact"] = Field(
        description="The processing purpose the decision covers."
    )
    decision: Literal["granted", "refused", "withdrawn"] = Field(
        description="The caller's decision; only the latest entry per purpose is current."
    )
    recorded_at: str = Field(description="ISO-8601 UTC instant the decision was recorded.")
    recorded_by: str = Field(description="The adviser who recorded the decision.")
    method: Literal["verbal"] = Field(default="verbal", description="Always verbal.")
    statement_version: Literal["CS-2026-01", "CS-2026-02"] = Field(
        description="The consent wording the caller heard."
    )
    withdrawal_reason: Optional[str] = Field(
        default=None, description="Reason supplied to withdraw_consent; null otherwise."
    )
    supersedes_consent_id: Optional[str] = Field(
        default=None,
        description="Earlier refused or withdrawn entry this grant supersedes, when any.",
    )


class CaseLink(BaseModel):
    """One entry in the append-only history of CaseLink references on a call."""

    link_id: str = Field(description="Opaque link identifier, e.g. link-0001.")
    kind: Literal["person", "household", "referral"] = Field(description="Which reference kind.")
    reference: str = Field(description="Opaque CaseLink reference stored verbatim.")
    status: Literal["active", "replaced", "unlinked"] = Field(description="Link status.")
    linked_at: str = Field(description="ISO-8601 UTC instant the link was recorded.")
    linked_by: str = Field(description="The adviser who recorded the link.")
    link_reason: str = Field(description="Why the reference was recorded.")
    ended_at: Optional[str] = Field(default=None, description="When the link stopped being active.")
    ended_reason: Optional[str] = Field(default=None, description="Why the link stopped being active.")


class CorrectionChange(BaseModel):
    """One before/after pair inside a post-completion correction."""

    field: str = Field(description="The field that changed.")
    before: Optional[Union[str, ContactConfirmation]] = Field(
        default=None, description="Value before the correction."
    )
    after: Optional[Union[str, ContactConfirmation]] = Field(
        default=None, description="Value after the correction."
    )


class Correction(BaseModel):
    """One append-only post-completion correction of a call record."""

    correction_id: str = Field(description="Opaque correction identifier, e.g. corr-0001.")
    corrected_at: str = Field(description="ISO-8601 UTC instant of the correction.")
    corrected_by: str = Field(description="The adviser who made the correction.")
    reason: str = Field(description="Why the correction was needed.")
    changes: List[CorrectionChange] = Field(
        default_factory=list, description="Every changed field with its before and after value."
    )


class CallRecord(BaseModel):
    """The adviser's own record of one live call."""

    call_id: str = Field(description="Opaque CallDesk identifier, e.g. call-0001.")
    direction: Literal["inbound", "outbound_callback"] = Field(
        default="inbound", description="Inbound call or outbound callback placed by the adviser."
    )
    channel: Literal["VOICE"] = Field(default="VOICE", description="Always VOICE.")
    queue: Literal["advice_line"] = Field(default="advice_line", description="Always advice_line.")
    handling_adviser_id: str = Field(
        default=SIGNED_IN_ADVISER_ID, description="The signed-in adviser handling the call."
    )
    state: Literal["in_progress", "completed", "voided"] = Field(
        default="in_progress", description="Call lifecycle state."
    )
    started_at: str = Field(description="ISO-8601 UTC instant the call began.")
    ended_at: Optional[str] = Field(default=None, description="ISO-8601 UTC instant the call ended.")
    duration_seconds: Optional[int] = Field(
        default=None, description="ended_at minus started_at in whole seconds."
    )
    stated_name: Optional[str] = Field(
        default=None, description="The caller's name in their own words; unverified."
    )
    stated_phone_raw: Optional[str] = Field(
        default=None, description="The number exactly as the caller spoke it."
    )
    stated_phone_e164: Optional[str] = Field(
        default=None, description="The stated number normalised to E.164; not a verification."
    )
    contact_confirmation: Optional[ContactConfirmation] = Field(
        default=None, description="The caller's own confirmation of the contact number."
    )
    case_links: List[CaseLink] = Field(
        default_factory=list, description="Append-only history of CaseLink references."
    )
    consent_entries: List[ConsentEntry] = Field(
        default_factory=list, description="Append-only consent decisions in recorded order."
    )
    disposition: Optional[DispositionCode] = Field(
        default=None, description="Completion disposition; null while in progress."
    )
    corrections: List[Correction] = Field(
        default_factory=list, description="Append-only post-completion corrections."
    )
    voided_at: Optional[str] = Field(default=None, description="ISO-8601 UTC instant the call was voided.")
    void_reason: Optional[str] = Field(default=None, description="Reason supplied to void_call.")


class CallbackRequest(BaseModel):
    """A callback request the adviser raises for the contact desk."""

    callback_request_id: str = Field(description="Opaque identifier, e.g. cb-0001.")
    call_id: str = Field(description="The call the request was raised from.")
    person_reference: Optional[str] = Field(
        default=None, description="CaseLink person reference copied at raise time."
    )
    referral_reference: Optional[str] = Field(
        default=None, description="CaseLink referral reference copied at raise time, when linked."
    )
    channel: Literal["voice_call", "sms"] = Field(description="Requested contact channel.")
    contact_number_e164: str = Field(
        description="Number copied from the call's caller-confirmed contact number."
    )
    consent_reference: str = Field(description="The granted callback_contact consent relied on.")
    urgency: Literal["routine", "urgent"] = Field(default="routine", description="Requested urgency.")
    requested_time_note: Optional[str] = Field(
        default=None, description="The caller's stated wish in their own words; advisory only."
    )
    stated_earliest_time: Optional[str] = Field(
        default=None, description="ISO-8601 instant the caller said they were first available."
    )
    state: Literal["draft", "submitted", "cancelled"] = Field(
        default="draft", description="Request lifecycle state."
    )
    created_at: str = Field(description="ISO-8601 UTC instant the draft was raised.")
    submitted_at: Optional[str] = Field(default=None, description="When the request was submitted.")
    peer_reference: Optional[str] = Field(
        default=None, description="The contact desk's own reference when known."
    )
    cancellation_reason: Optional[CancellationReason] = Field(
        default=None, description="Reason the request was cancelled."
    )
    cancelled_at: Optional[str] = Field(default=None, description="When the request was cancelled.")


class CallDeskState(BaseModel):
    """Complete CallDesk state: the call desk's own records only."""

    current_time: str = Field(
        default=DEFAULT_CURRENT_TIME, description="Current instant, ISO-8601 with offset."
    )
    adviser_id: str = Field(
        default=SIGNED_IN_ADVISER_ID, description="The signed-in handling adviser."
    )
    advisers: Dict[str, Adviser] = Field(
        default_factory=lambda: {
            "A-104": Adviser(
                adviser_id="A-104",
                display_name="Priya Raman",
                role="paid",
                shift="afternoon",
            ),
            "V-207": Adviser(
                adviser_id="V-207",
                display_name="Tom Beckett",
                role="volunteer",
                shift="afternoon",
            ),
        },
        description="Adviser reference records keyed by adviser_id.",
    )
    calls: Dict[str, CallRecord] = Field(
        default_factory=dict, description="Call records keyed by call_id."
    )
    callback_requests: Dict[str, CallbackRequest] = Field(
        default_factory=dict, description="Callback requests keyed by callback_request_id."
    )
    call_seq: int = Field(default=0, description="Last issued call number.")
    consent_seq: int = Field(default=0, description="Last issued consent number.")
    link_seq: int = Field(default=0, description="Last issued case-link number.")
    correction_seq: int = Field(default=0, description="Last issued correction number.")
    callback_seq: int = Field(default=0, description="Last issued callback-request number.")


AUTHORING_POLICY = {
    "seed": ["/advisers", "/calls"],
    "advance": [],
    "protected": [
        "/calls/*/call_id",
        "/calls/*/consent_entries",
        "/calls/*/case_links",
        "/calls/*/corrections",
        "/callback_requests",
    ],
    "collections": {
        "/calls": {"key": "call_id", "counter": "/call_seq", "counter_prefix": "call-"},
        "/callback_requests": {
            "key": "callback_request_id",
            "counter": "/callback_seq",
            "counter_prefix": "cb-",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants a Seed or Advance edit must not break."""
    calls = after.get("calls") or {}
    requests = after.get("callback_requests") or {}
    if not isinstance(calls, dict) or not isinstance(requests, dict):
        raise ValueError("calls and callback_requests must be objects keyed by identifier")
    for call_id, call in calls.items():
        if not isinstance(call, dict):
            raise ValueError(f"call {call_id}: must be an object")
        if call.get("call_id") != call_id:
            raise ValueError(
                f"call {call_id}: call_id field must equal its key, got {call.get('call_id')!r}"
            )
        raw = call.get("stated_phone_raw")
        e164 = call.get("stated_phone_e164")
        if raw is not None:
            expected = _normalize_phone(raw)
            if expected is None:
                raise ValueError(
                    f"call {call_id}: stated_phone_raw {raw!r} is not a parseable number; "
                    "use a UK national form such as 07700 900123 or E.164 +447700900123"
                )
            if e164 != expected:
                raise ValueError(
                    f"call {call_id}: stated_phone_e164 must be {expected!r} for "
                    f"stated_phone_raw {raw!r}, got {e164!r}"
                )
        confirmation = call.get("contact_confirmation")
        if isinstance(confirmation, dict) and confirmation.get("e164") != e164:
            raise ValueError(
                f"call {call_id}: contact_confirmation.e164 must equal stated_phone_e164 "
                f"{e164!r}, got {confirmation.get('e164')!r}; clear the confirmation instead"
            )
        active: Dict[str, Any] = {}
        for link in call.get("case_links") or []:
            if isinstance(link, dict) and link.get("status") == "active":
                kind = link.get("kind")
                if kind in active:
                    raise ValueError(
                        f"call {call_id}: only one active {kind} case link is allowed; end the "
                        "earlier link with status replaced or unlinked"
                    )
                active[kind] = link.get("reference")
        consent_ids = [
            entry.get("consent_id")
            for entry in (call.get("consent_entries") or [])
            if isinstance(entry, dict)
        ]
        if len(consent_ids) != len(set(consent_ids)):
            raise ValueError(f"call {call_id}: consent_id values must be unique within the call")
    for request_id, request in requests.items():
        if not isinstance(request, dict):
            raise ValueError(f"callback request {request_id}: must be an object")
        if request.get("callback_request_id") != request_id:
            raise ValueError(
                f"callback request {request_id}: callback_request_id field must equal its key, "
                f"got {request.get('callback_request_id')!r}"
            )
        call = calls.get(request.get("call_id"))
        if not isinstance(call, dict):
            raise ValueError(
                f"callback request {request_id}: call_id {request.get('call_id')!r} does not exist"
            )
        consent_ids = {
            entry.get("consent_id")
            for entry in (call.get("consent_entries") or [])
            if isinstance(entry, dict)
        }
        if request.get("consent_reference") not in consent_ids:
            raise ValueError(
                f"callback request {request_id}: consent_reference "
                f"{request.get('consent_reference')!r} is not a consent entry of call "
                f"{request.get('call_id')!r}"
            )


class CallDesk:
    """Live-call intake console for the Millbrook Community Advice line."""

    def __init__(self, config: dict):
        self.config = CallDeskState(**config)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            parsed = _parse_instant(DEFAULT_CURRENT_TIME)
        return parsed

    def _lookup_call(self, call_id: Any):
        if not isinstance(call_id, str) or not call_id:
            return None, _err("invalid_argument", "call_id must be a non-empty string.", "call_id")
        call = self.config.calls.get(call_id)
        if call is None:
            return None, _err("not_found", "No call record with that identifier.", "call_id")
        return call, None

    def _lookup_request(self, callback_request_id: Any):
        if not isinstance(callback_request_id, str) or not callback_request_id:
            return None, _err(
                "invalid_argument",
                "callback_request_id must be a non-empty string.",
                "callback_request_id",
            )
        request = self.config.callback_requests.get(callback_request_id)
        if request is None:
            return None, _err(
                "not_found", "No callback request with that identifier.", "callback_request_id"
            )
        return request, None

    def _next_call_id(self) -> str:
        self.config.call_seq += 1
        candidate = f"call-{self.config.call_seq:04d}"
        while candidate in self.config.calls:
            self.config.call_seq += 1
            candidate = f"call-{self.config.call_seq:04d}"
        return candidate

    def _next_consent_id(self) -> str:
        taken = {
            entry.consent_id
            for call in self.config.calls.values()
            for entry in call.consent_entries
        }
        self.config.consent_seq += 1
        candidate = f"consent-{self.config.consent_seq:04d}"
        while candidate in taken:
            self.config.consent_seq += 1
            candidate = f"consent-{self.config.consent_seq:04d}"
        return candidate

    def _next_link_id(self) -> str:
        taken = {link.link_id for call in self.config.calls.values() for link in call.case_links}
        self.config.link_seq += 1
        candidate = f"link-{self.config.link_seq:04d}"
        while candidate in taken:
            self.config.link_seq += 1
            candidate = f"link-{self.config.link_seq:04d}"
        return candidate

    def _next_correction_id(self) -> str:
        taken = {
            correction.correction_id
            for call in self.config.calls.values()
            for correction in call.corrections
        }
        self.config.correction_seq += 1
        candidate = f"corr-{self.config.correction_seq:04d}"
        while candidate in taken:
            self.config.correction_seq += 1
            candidate = f"corr-{self.config.correction_seq:04d}"
        return candidate

    def _next_callback_id(self) -> str:
        self.config.callback_seq += 1
        candidate = f"cb-{self.config.callback_seq:04d}"
        while candidate in self.config.callback_requests:
            self.config.callback_seq += 1
            candidate = f"cb-{self.config.callback_seq:04d}"
        return candidate

    def _active_link(self, call: CallRecord, kind: str) -> Optional[CaseLink]:
        for link in call.case_links:
            if link.kind == kind and link.status == "active":
                return link
        return None

    def _current_refs(self, call: CallRecord) -> Dict[str, Optional[str]]:
        return {
            "person_reference": (self._active_link(call, "person").reference
                                 if self._active_link(call, "person") else None),
            "household_reference": (self._active_link(call, "household").reference
                                    if self._active_link(call, "household") else None),
            "referral_reference": (self._active_link(call, "referral").reference
                                   if self._active_link(call, "referral") else None),
        }

    def _latest_consent_entry(self, call: CallRecord, purpose: str) -> Optional[ConsentEntry]:
        latest: Optional[ConsentEntry] = None
        for entry in call.consent_entries:
            if entry.purpose == purpose:
                latest = entry
        return latest

    def _granted_consent(self, call: CallRecord, purpose: str) -> Optional[ConsentEntry]:
        latest = self._latest_consent_entry(call, purpose)
        if latest is not None and latest.decision == "granted":
            return latest
        return None

    def _current_consent(self, call: CallRecord) -> Dict[str, Any]:
        view: Dict[str, Any] = {"store_case_information": None, "callback_contact": None}
        for purpose in CONSENT_PURPOSES:
            latest = self._latest_consent_entry(call, purpose)
            if latest is not None:
                view[purpose] = {
                    "consent_id": latest.consent_id,
                    "decision": latest.decision,
                    "recorded_at": latest.recorded_at,
                    "statement_version": latest.statement_version,
                }
        return view

    def _requests_for(self, call_id: str) -> List[CallbackRequest]:
        rows = [r for r in self.config.callback_requests.values() if r.call_id == call_id]
        rows.sort(key=lambda r: (r.created_at, r.callback_request_id))
        return rows

    def _cancel_request(self, request: CallbackRequest, reason: str, now: datetime) -> None:
        request.state = "cancelled"
        request.cancellation_reason = reason
        request.cancelled_at = _iso(now)

    def _reconcile_after_link_change(self, call: CallRecord, now: datetime) -> None:
        """Cancel drafts whose copied references no longer match the active links."""
        refs = self._current_refs(call)
        for request in self._requests_for(call.call_id):
            if request.state != "draft":
                continue
            stale = request.person_reference != refs["person_reference"]
            if not stale and request.referral_reference is not None:
                stale = request.referral_reference != refs["referral_reference"]
            if stale:
                self._cancel_request(request, "wrong_person", now)

    def _reconcile_after_number_change(self, call: CallRecord, now: datetime) -> None:
        """Cancel drafts and submitted requests whose copied number lost its match."""
        confirmation = call.contact_confirmation
        for request in self._requests_for(call.call_id):
            if request.state == "cancelled":
                continue
            if confirmation is None or request.contact_number_e164 != confirmation.e164:
                self._cancel_request(request, "wrong_person", now)

    def _request_view(self, request: CallbackRequest) -> Dict[str, Any]:
        return {
            "callback_request_id": request.callback_request_id,
            "call_id": request.call_id,
            "person_reference": request.person_reference,
            "referral_reference": request.referral_reference,
            "channel": request.channel,
            "contact_number_e164": request.contact_number_e164,
            "consent_reference": request.consent_reference,
            "urgency": request.urgency,
            "requested_time_note": request.requested_time_note,
            "stated_earliest_time": request.stated_earliest_time,
            "state": request.state,
            "created_at": request.created_at,
            "submitted_at": request.submitted_at,
            "peer_reference": request.peer_reference,
            "cancellation_reason": request.cancellation_reason,
            "cancelled_at": request.cancelled_at,
        }

    def _call_view(self, call: CallRecord) -> Dict[str, Any]:
        started = _parse_instant(call.started_at)
        ended = _parse_instant(call.ended_at) if call.ended_at else None
        return {
            "call_id": call.call_id,
            "direction": call.direction,
            "channel": call.channel,
            "queue": call.queue,
            "handling_adviser_id": call.handling_adviser_id,
            "state": call.state,
            "started_at": call.started_at,
            "started_at_local": _local_iso(started),
            "ended_at": call.ended_at,
            "ended_at_local": _local_iso(ended),
            "duration_seconds": call.duration_seconds,
            "stated_name": call.stated_name,
            "stated_phone_raw": call.stated_phone_raw,
            "stated_phone_e164": call.stated_phone_e164,
            "contact_confirmation": (
                call.contact_confirmation.model_dump() if call.contact_confirmation else None
            ),
            "case_links": [link.model_dump() for link in call.case_links],
            "current_case_references": self._current_refs(call),
            "consent_entries": [entry.model_dump() for entry in call.consent_entries],
            "current_consent": self._current_consent(call),
            "callback_requests": [self._request_view(r) for r in self._requests_for(call.call_id)],
            "disposition": call.disposition,
            "corrections": [correction.model_dump() for correction in call.corrections],
            "voided_at": call.voided_at,
            "void_reason": call.void_reason,
        }

    def _call_summary(self, call: CallRecord) -> Dict[str, Any]:
        started = _parse_instant(call.started_at)
        confirmation = call.contact_confirmation
        return {
            "call_id": call.call_id,
            "direction": call.direction,
            "state": call.state,
            "started_at": call.started_at,
            "started_at_local": _local_iso(started),
            "ended_at": call.ended_at,
            "duration_seconds": call.duration_seconds,
            "stated_name": call.stated_name,
            "stated_phone_e164": call.stated_phone_e164,
            "confirmed_number_e164": confirmation.e164 if confirmation else None,
            "disposition": call.disposition,
            "current_case_references": self._current_refs(call),
            "callback_request_count": len(self._requests_for(call.call_id)),
        }

    # ------------------------------------------------------------------
    # public tools
    # ------------------------------------------------------------------

    @tool
    def open_call(
        self,
        direction: Literal["inbound", "outbound_callback"] = "inbound",
        stated_name: Optional[str] = None,
        stated_phone_raw: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Open a call record for the caller currently on the line.

        Refuses outside 09:00-17:00 Europe/London with outside_opening_hours and creates
        nothing. started_at is the current instant, queue is advice_line and the handling
        adviser is the signed-in operator. stated_phone_raw is kept verbatim and normalised
        to stated_phone_e164; an unparseable number is refused with invalid_argument.

        Args:
            direction: inbound (default) or outbound_callback.
            stated_name: The caller's name in their own words, unverified; optional.
            stated_phone_raw: The number exactly as spoken, e.g. 07700 900123; optional.

        Returns:
            The full call object, whose call_id every later consent, link, confirmation and
            callback operation needs; ended_at, duration_seconds and disposition are null
            while the call is in_progress.
        """
        if not isinstance(direction, str) or direction not in DIRECTIONS:
            return _err(
                "invalid_argument",
                "direction must be inbound or outbound_callback.",
                "direction",
            )
        if stated_name is not None and not isinstance(stated_name, str):
            return _err("invalid_argument", "stated_name must be a string.", "stated_name")
        if stated_phone_raw is not None:
            if not isinstance(stated_phone_raw, str):
                return _err(
                    "invalid_argument",
                    "stated_phone_raw must be a string.",
                    "stated_phone_raw",
                )
            e164 = _normalize_phone(stated_phone_raw)
            if e164 is None:
                return _err(
                    "invalid_argument",
                    "stated_phone_raw is not a parseable telephone number; use a UK national "
                    "form such as 07700 900123 or E.164 +447700900123.",
                    "stated_phone_raw",
                )
        else:
            e164 = None
        now = self._now()
        local_now = now.astimezone(_LONDON_TZ)
        if not (OPEN_LOCAL <= local_now.time() < CLOSE_LOCAL):
            return _err(
                "outside_opening_hours",
                "New call records may only be opened between 09:00 and 17:00 Europe/London.",
                "started_at",
            )
        call_id = self._next_call_id()
        call = CallRecord(
            call_id=call_id,
            direction=direction,
            handling_adviser_id=self.config.adviser_id,
            started_at=_iso(now),
            stated_name=stated_name,
            stated_phone_raw=stated_phone_raw,
            stated_phone_e164=e164,
        )
        self.config.calls[call_id] = call
        return self._call_view(call)

    @tool
    def update_stated_details(
        self,
        call_id: str,
        stated_name: Optional[str] = None,
        stated_phone_raw: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Correct the caller's stated name or number while the call is still live.

        The call must be in_progress; a completed or voided call is corrected with
        correct_call instead. A new stated_phone_raw replaces the raw value, re-derives
        stated_phone_e164 and clears contact_confirmation when it no longer matches the
        confirmed number, cancelling any callback request that lost its match with
        wrong_person so the caller must confirm again.

        Args:
            call_id: The call to correct, from open_call or list_calls.
            stated_name: Replacement name in the caller's own words; unverified.
            stated_phone_raw: Replacement number as spoken, e.g. 07700 900999; stored
                verbatim and normalised to E.164.

        Returns:
            The full call object with the corrected stated details and current confirmation;
            consent entries, case links and surviving callback requests are unchanged.
        """
        call, error = self._lookup_call(call_id)
        if error:
            return error
        if call.state != "in_progress":
            return _err(
                "invalid_state",
                "A completed call can only be corrected with correct_call.",
                "call_id",
            )
        if stated_name is None and stated_phone_raw is None:
            return _err(
                "invalid_argument",
                "Supply stated_name or stated_phone_raw to correct the stated details.",
                "stated_name",
            )
        if stated_name is not None and not isinstance(stated_name, str):
            return _err("invalid_argument", "stated_name must be a string.", "stated_name")
        new_e164: Optional[str] = None
        if stated_phone_raw is not None:
            if not isinstance(stated_phone_raw, str):
                return _err(
                    "invalid_argument",
                    "stated_phone_raw must be a string.",
                    "stated_phone_raw",
                )
            new_e164 = _normalize_phone(stated_phone_raw)
            if new_e164 is None:
                return _err(
                    "invalid_argument",
                    "stated_phone_raw is not a parseable telephone number.",
                    "stated_phone_raw",
                )
        now = self._now()
        if stated_name is not None:
            call.stated_name = stated_name
        if stated_phone_raw is not None:
            call.stated_phone_raw = stated_phone_raw
            call.stated_phone_e164 = new_e164
            if call.contact_confirmation is not None and (
                call.contact_confirmation.e164 != new_e164
            ):
                call.contact_confirmation = None
                self._reconcile_after_number_change(call, now)
        return self._call_view(call)

    @tool
    def record_contact_confirmation(
        self,
        call_id: str,
        contact_number: str,
        newly_stated: bool = False,
    ) -> Dict[str, Any]:
        """Record the caller's own verbal confirmation of the number the contact desk may use.

        The call must be in_progress. The number is normalised to E.164; when it equals
        stated_phone_e164 it is confirmed directly, and when it differs newly_stated must be
        true, in which case the same act replaces the stated raw and E.164 values. This is
        the caller's evidence only, never a verified channel. A confirmation that replaces a
        different number cancels any callback request whose copied number no longer matches.

        Args:
            call_id: The live call on which the caller confirmed the number.
            contact_number: The number the caller confirmed, national or E.164 form.
            newly_stated: True when the caller gave this number for the first time on this
                call, so the stated details are updated in the same act; default false.

        Returns:
            The full call object with contact_confirmation holding the confirmed e164,
            confirmed_at instant, confirmed_by caller, method verbal and adviser_id.
        """
        call, error = self._lookup_call(call_id)
        if error:
            return error
        if call.state != "in_progress":
            return _err(
                "invalid_state",
                "Contact confirmation is recorded while the call is in progress.",
                "call_id",
            )
        if not isinstance(contact_number, str):
            return _err(
                "invalid_argument", "contact_number must be a string.", "contact_number"
            )
        if not isinstance(newly_stated, bool):
            return _err(
                "invalid_argument", "newly_stated must be a boolean.", "newly_stated"
            )
        e164 = _normalize_phone(contact_number)
        if e164 is None:
            return _err(
                "invalid_argument",
                "contact_number is not a parseable telephone number.",
                "contact_number",
            )
        if e164 != call.stated_phone_e164 and not newly_stated:
            return _err(
                "confirmation_mismatch",
                "The confirmed number was not stated on this call; resend with newly_stated "
                "true to record it as newly stated.",
                "contact_number",
            )
        now = self._now()
        if e164 != call.stated_phone_e164:
            call.stated_phone_raw = contact_number
            call.stated_phone_e164 = e164
        previous = call.contact_confirmation.e164 if call.contact_confirmation else None
        call.contact_confirmation = ContactConfirmation(
            e164=e164,
            confirmed_at=_iso(now),
            adviser_id=self.config.adviser_id,
        )
        if previous is not None and previous != e164:
            self._reconcile_after_number_change(call, now)
        return self._call_view(call)

    @tool
    def record_consent(
        self,
        call_id: str,
        purpose: Literal["store_case_information", "callback_contact"],
        decision: Literal["granted", "refused"],
        statement_version: Literal["CS-2026-01", "CS-2026-02"],
    ) -> Dict[str, Any]:
        """Append the caller's consent decision for a purpose with the wording they heard.

        The call must be in_progress, because consent is recorded during the call. purpose is
        store_case_information or callback_contact and statement_version is CS-2026-01 or
        CS-2026-02. decision is granted or refused; withdrawal is recorded only by
        withdraw_consent. A grant that follows a refused or withdrawn entry for the same
        purpose records supersedes_consent_id; earlier entries never change.

        Args:
            call_id: The live call during which the caller gave the decision.
            purpose: store_case_information (gates case linking and stored-case dispositions)
                or callback_contact (gates callback requests).
            decision: granted or refused.
            statement_version: The consent wording the caller heard.

        Returns:
            The full call object with consent_entries in recorded order and current_consent
            derived from the latest entry per purpose.
        """
        call, error = self._lookup_call(call_id)
        if error:
            return error
        if call.state != "in_progress":
            return _err(
                "invalid_state",
                "Consent must be recorded while the call is in progress; this call is "
                f"{call.state}.",
                "call_id",
            )
        if not isinstance(purpose, str) or purpose not in CONSENT_PURPOSES:
            return _err(
                "invalid_argument",
                "purpose must be store_case_information or callback_contact.",
                "purpose",
            )
        if not isinstance(decision, str) or decision not in ("granted", "refused"):
            return _err(
                "invalid_argument",
                "decision must be granted or refused; withdraw_consent records withdrawal.",
                "decision",
            )
        if not isinstance(statement_version, str) or statement_version not in STATEMENT_VERSIONS:
            return _err(
                "invalid_argument",
                "statement_version must be CS-2026-01 or CS-2026-02.",
                "statement_version",
            )
        now = self._now()
        previous = self._latest_consent_entry(call, purpose)
        supersedes: Optional[str] = None
        if previous is not None and previous.decision in ("refused", "withdrawn"):
            supersedes = previous.consent_id
        entry = ConsentEntry(
            consent_id=self._next_consent_id(),
            call_id=call.call_id,
            purpose=purpose,
            decision=decision,
            recorded_at=_iso(now),
            recorded_by=self.config.adviser_id,
            statement_version=statement_version,
            withdrawal_reason=None,
            supersedes_consent_id=supersedes,
        )
        call.consent_entries.append(entry)
        return self._call_view(call)

    @tool
    def withdraw_consent(
        self,
        call_id: str,
        purpose: Literal["store_case_information", "callback_contact"],
        reason: str,
    ) -> Dict[str, Any]:
        """Record the caller withdrawing consent for a purpose and stop requests relying on it.

        Withdrawal is available on an in_progress or completed call but never on a voided one,
        and it is as easy as giving consent: a withdrawn entry is appended while the earlier
        granted entry and every case link stay readable for audit. Every draft and submitted
        callback request of this call relying on the withdrawn purpose is cancelled with
        cancellation_reason consent_withdrawn, so the call stops being a source for new
        handoff.

        Args:
            call_id: The call whose consent entry is being withdrawn.
            purpose: The purpose being withdrawn: store_case_information or callback_contact.
            reason: The caller's reason, or the adviser's note of it, stored as
                withdrawal_reason.

        Returns:
            The full call object with the new withdrawn consent entry, the derived
            current_consent and any callback request the withdrawal cancelled.
        """
        call, error = self._lookup_call(call_id)
        if error:
            return error
        if call.state == "voided":
            return _err(
                "invalid_state",
                "A voided call cannot record further consent decisions.",
                "call_id",
            )
        if not isinstance(purpose, str) or purpose not in CONSENT_PURPOSES:
            return _err(
                "invalid_argument",
                "purpose must be store_case_information or callback_contact.",
                "purpose",
            )
        if not isinstance(reason, str) or not reason.strip():
            return _err(
                "invalid_argument",
                "reason must be a non-empty description of the withdrawal.",
                "reason",
            )
        latest = self._latest_consent_entry(call, purpose)
        if latest is None:
            return _err(
                "invalid_argument",
                f"This call has no {purpose} consent entry to withdraw.",
                "purpose",
            )
        if latest.decision != "granted":
            return _err(
                "consent_not_granted",
                "There is no granted consent for this purpose on this call to withdraw.",
                "purpose",
            )
        now = self._now()
        call.consent_entries.append(
            ConsentEntry(
                consent_id=self._next_consent_id(),
                call_id=call.call_id,
                purpose=purpose,
                decision="withdrawn",
                recorded_at=_iso(now),
                recorded_by=self.config.adviser_id,
                statement_version=latest.statement_version,
                withdrawal_reason=reason,
                supersedes_consent_id=None,
            )
        )
        for request in self._requests_for(call.call_id):
            if request.state not in ("draft", "submitted"):
                continue
            relied = next(
                (
                    entry
                    for entry in call.consent_entries
                    if entry.consent_id == request.consent_reference
                ),
                None,
            )
            if relied is not None and relied.purpose == purpose:
                self._cancel_request(request, "consent_withdrawn", now)
        return self._call_view(call)

    @tool
    def link_case_references(
        self,
        call_id: str,
        reason: str,
        person_reference: Optional[str] = None,
        household_reference: Optional[str] = None,
        referral_reference: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Record the opaque CaseLink references the coordinator resolved for this caller.

        The call must be in_progress and hold a currently granted store_case_information
        consent at the moment of linking, otherwise nothing is linked. References are opaque
        peer strings stored verbatim and never parsed, derived or matched. Each supplied kind
        appends an active link and marks the previously active link of that kind replaced; a
        draft callback request left pointing at a retired person or referral reference is
        cancelled with wrong_person.

        Args:
            call_id: The live call the references belong to.
            reason: Why these references are recorded, e.g. coordinator resolved caller to an
                existing household.
            person_reference: Opaque person reference returned by the CaseLink coordinator.
            household_reference: Opaque household reference returned by the CaseLink
                coordinator.
            referral_reference: Opaque referral reference returned by the CaseLink
                coordinator, when a referral exists.

        Returns:
            The full call object with the case_links history and current_case_references
            derived from the active link of each kind.
        """
        call, error = self._lookup_call(call_id)
        if error:
            return error
        if call.state != "in_progress":
            return _err(
                "invalid_state",
                "Case references are recorded while the call is in progress.",
                "call_id",
            )
        supplied = {
            "person": person_reference,
            "household": household_reference,
            "referral": referral_reference,
        }
        for kind, value in supplied.items():
            if value is not None and (not isinstance(value, str) or not value.strip()):
                return _err(
                    "invalid_argument",
                    f"{kind}_reference must be a non-empty string when supplied.",
                    f"{kind}_reference",
                )
        if all(value is None for value in supplied.values()):
            return _err(
                "invalid_argument",
                "Supply person_reference, household_reference or referral_reference.",
                "person_reference",
            )
        if not isinstance(reason, str) or not reason.strip():
            return _err(
                "invalid_argument",
                "reason must be a non-empty explanation for recording the references.",
                "reason",
            )
        if self._granted_consent(call, "store_case_information") is None:
            return _err(
                "consent_required",
                "Case references may only be recorded while the caller has granted "
                "store_case_information consent on this call.",
                "call_id",
            )
        for kind, value in supplied.items():
            if value is None:
                continue
            active = self._active_link(call, kind)
            if active is not None and active.reference == value:
                return _err(
                    "invalid_argument",
                    f"{value} is already the active {kind} reference on this call.",
                    f"{kind}_reference",
                )
        now = self._now()
        for kind, value in supplied.items():
            if value is None:
                continue
            active = self._active_link(call, kind)
            if active is not None:
                active.status = "replaced"
                active.ended_at = _iso(now)
                active.ended_reason = reason
            call.case_links.append(
                CaseLink(
                    link_id=self._next_link_id(),
                    kind=kind,
                    reference=value,
                    status="active",
                    linked_at=_iso(now),
                    linked_by=self.config.adviser_id,
                    link_reason=reason,
                )
            )
        self._reconcile_after_link_change(call, now)
        return self._call_view(call)

    @tool
    def unlink_case_reference(
        self,
        call_id: str,
        kind: Literal["person", "household", "referral"],
        reason: str,
    ) -> Dict[str, Any]:
        """Retire a mistaken CaseLink reference without deleting it from the call history.

        The call must be in_progress and the kind must have an active link. The link is marked
        unlinked with the current instant and the supplied reason and that kind's current
        reference becomes null, so a correct reference can be linked afterwards. A draft
        callback request whose copied person or referral reference no longer matches is
        cancelled with wrong_person; a submitted request is never re-pointed and must be
        cancelled with cancel_callback_request.

        Args:
            call_id: The live call holding the reference to retire.
            kind: Which active reference to retire: person, household or referral.
            reason: Why the reference is retired, e.g. mistaken identity; stored as
                ended_reason.

        Returns:
            The full call object with the retired link in case_links, the derived
            current_case_references and any callback request the retirement cancelled.
        """
        call, error = self._lookup_call(call_id)
        if error:
            return error
        if call.state != "in_progress":
            return _err(
                "invalid_state",
                "Case references are retired while the call is in progress.",
                "call_id",
            )
        if not isinstance(kind, str) or kind not in LINK_KINDS:
            return _err(
                "invalid_argument",
                "kind must be person, household or referral.",
                "kind",
            )
        if not isinstance(reason, str) or not reason.strip():
            return _err(
                "invalid_argument",
                "reason must be a non-empty explanation for retiring the reference.",
                "reason",
            )
        active = self._active_link(call, kind)
        if active is None:
            return _err(
                "invalid_argument",
                f"There is no active {kind} reference on this call to unlink.",
                "kind",
            )
        now = self._now()
        active.status = "unlinked"
        active.ended_at = _iso(now)
        active.ended_reason = reason
        self._reconcile_after_link_change(call, now)
        return self._call_view(call)

    @tool
    def complete_call(
        self,
        call_id: str,
        disposition: DispositionCode,
    ) -> Dict[str, Any]:
        """Close a live call with its disposition, making the record final evidence.

        The call must be in_progress. A disposition that stores case information
        (advice_given, callback_requested, appointment_requested, referral_requested) needs a
        currently granted store_case_information consent and an active case reference;
        declined_consent needs a refused store_case_information entry. A live call may be
        completed after 17:00 local on the same date, and ended_at never precedes started_at.
        Draft callback requests stay draft.

        Args:
            call_id: The live call being closed.
            disposition: The closed disposition catalog value for the call outcome.

        Returns:
            The full call object with state completed, ended_at, ended_at_local and
            duration_seconds derived from the single clock.
        """
        call, error = self._lookup_call(call_id)
        if error:
            return error
        if call.state != "in_progress":
            return _err(
                "invalid_state",
                f"Only an in-progress call can be completed; this call is {call.state}.",
                "call_id",
            )
        if not isinstance(disposition, str) or disposition not in DISPOSITION_CODES:
            return _err(
                "invalid_argument",
                "disposition must be one of the call disposition catalog codes.",
                "disposition",
            )
        if disposition in STORED_CASE_DISPOSITIONS:
            has_link = any(link.status == "active" for link in call.case_links)
            if not has_link or self._granted_consent(call, "store_case_information") is None:
                return _err(
                    "consent_required",
                    "This disposition stores case information, so an active case reference and "
                    "granted store_case_information consent are required.",
                    "disposition",
                )
        if disposition == "declined_consent":
            latest = self._latest_consent_entry(call, "store_case_information")
            if latest is None or latest.decision != "refused":
                return _err(
                    "consent_required",
                    "declined_consent needs a refused store_case_information entry on this "
                    "call.",
                    "disposition",
                )
        now = self._now()
        started = _parse_instant(call.started_at)
        if started is not None and now < started:
            return _err(
                "invalid_argument",
                "The call cannot end before it started; check the recorded start instant.",
                "disposition",
            )
        call.state = "completed"
        call.disposition = disposition
        call.ended_at = _iso(now)
        call.duration_seconds = (
            int((now - started).total_seconds()) if started is not None else 0
        )
        return self._call_view(call)

    @tool
    def correct_call(
        self,
        call_id: str,
        reason: str,
        stated_name: Optional[str] = None,
        stated_phone_raw: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Repair a completed call's stated details, keeping before and after values as evidence.

        The call must be completed; an in_progress call is corrected with
        update_stated_details and a voided call can never be corrected. One correction entry
        listing every changed field is appended. Consent entries, case links and the copied
        payload of a callback request are never altered: a corrected number that no longer
        matches the caller's confirmation clears that confirmation and cancels any request
        still relying on the old number with wrong_person, so a fresh request is raised
        instead of re-pointing the old one.

        Args:
            call_id: The completed call being corrected.
            reason: Why the correction is needed; retained on the correction entry.
            stated_name: Corrected caller name; omit when unchanged.
            stated_phone_raw: Corrected number as spoken; re-normalised to E.164 and stored
                verbatim.

        Returns:
            The full call object with the appended correction entry, the corrected stated
            details and the confirmation state after the correction.
        """
        call, error = self._lookup_call(call_id)
        if error:
            return error
        if call.state == "voided":
            return _err(
                "invalid_state",
                "A voided call can never be corrected; it is retained for audit only.",
                "call_id",
            )
        if call.state != "completed":
            return _err(
                "invalid_state",
                "An in-progress call is edited with update_stated_details, not correct_call.",
                "call_id",
            )
        if not isinstance(reason, str) or not reason.strip():
            return _err(
                "invalid_argument",
                "reason must be a non-empty explanation for the correction.",
                "reason",
            )
        if stated_name is None and stated_phone_raw is None:
            return _err(
                "invalid_argument",
                "Supply stated_name or stated_phone_raw to correct the call.",
                "stated_name",
            )
        if stated_name is not None and not isinstance(stated_name, str):
            return _err("invalid_argument", "stated_name must be a string.", "stated_name")
        new_e164: Optional[str] = None
        if stated_phone_raw is not None:
            if not isinstance(stated_phone_raw, str):
                return _err(
                    "invalid_argument",
                    "stated_phone_raw must be a string.",
                    "stated_phone_raw",
                )
            new_e164 = _normalize_phone(stated_phone_raw)
            if new_e164 is None:
                return _err(
                    "invalid_argument",
                    "stated_phone_raw is not a parseable telephone number.",
                    "stated_phone_raw",
                )
        now = self._now()
        changes: List[CorrectionChange] = []
        if stated_name is not None and stated_name != call.stated_name:
            changes.append(
                CorrectionChange(field="stated_name", before=call.stated_name, after=stated_name)
            )
            call.stated_name = stated_name
        if stated_phone_raw is not None:
            if stated_phone_raw != call.stated_phone_raw:
                changes.append(
                    CorrectionChange(
                        field="stated_phone_raw",
                        before=call.stated_phone_raw,
                        after=stated_phone_raw,
                    )
                )
            if new_e164 != call.stated_phone_e164:
                changes.append(
                    CorrectionChange(
                        field="stated_phone_e164",
                        before=call.stated_phone_e164,
                        after=new_e164,
                    )
                )
            call.stated_phone_raw = stated_phone_raw
            call.stated_phone_e164 = new_e164
            if call.contact_confirmation is not None and (
                call.contact_confirmation.e164 != new_e164
            ):
                changes.append(
                    CorrectionChange(
                        field="contact_confirmation",
                        before=call.contact_confirmation,
                        after=None,
                    )
                )
                call.contact_confirmation = None
                self._reconcile_after_number_change(call, now)
        if not changes:
            return _err(
                "invalid_argument",
                "The supplied values match the current record, so nothing was corrected.",
                "stated_name",
            )
        call.corrections.append(
            Correction(
                correction_id=self._next_correction_id(),
                corrected_at=_iso(now),
                corrected_by=self.config.adviser_id,
                reason=reason,
                changes=changes,
            )
        )
        return self._call_view(call)

    @tool
    def void_call(self, call_id: str, reason: str) -> Dict[str, Any]:
        """Void an in-progress call record created in error, keeping its evidence for audit.

        The call must be in_progress; a completed call is corrected instead and cannot be
        voided. The call becomes terminal voided with voided_at, ended_at, duration_seconds and
        void_reason, and is excluded from handoff. Every draft and submitted callback request
        of the call is cancelled with cancellation_reason other so the contact desk stops its
        task; no consent entry or case link is removed.

        Args:
            call_id: The in-progress call to void.
            reason: Why the record is voided, e.g. opened against the wrong line; stored as
                void_reason.

        Returns:
            The full call object with state voided, its void fields and the callback requests
            the void cancelled.
        """
        call, error = self._lookup_call(call_id)
        if error:
            return error
        if call.state == "completed":
            return _err(
                "invalid_state",
                "A completed call cannot be voided; record a correction instead.",
                "call_id",
            )
        if call.state != "in_progress":
            return _err(
                "invalid_state", "This call is already voided.", "call_id"
            )
        if not isinstance(reason, str) or not reason.strip():
            return _err(
                "invalid_argument",
                "reason must be a non-empty explanation for voiding the call.",
                "reason",
            )
        now = self._now()
        started = _parse_instant(call.started_at)
        call.state = "voided"
        call.voided_at = _iso(now)
        call.void_reason = reason
        call.ended_at = _iso(now)
        call.duration_seconds = (
            int((now - started).total_seconds()) if started is not None else 0
        )
        if call.duration_seconds is not None and call.duration_seconds < 0:
            call.duration_seconds = 0
        for request in self._requests_for(call.call_id):
            if request.state in ("draft", "submitted"):
                self._cancel_request(request, "other", now)
        return self._call_view(call)

    @tool
    def raise_callback_request(
        self,
        call_id: str,
        channel: Literal["voice_call", "sms"],
        urgency: Literal["routine", "urgent"] = "routine",
        requested_time_note: Optional[str] = None,
        stated_earliest_time: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Raise the draft callback request the contact desk will verify and work.

        The call must be in_progress and hold a currently granted callback_contact consent, the
        caller's recorded contact confirmation and an active person reference. The draft copies
        the confirmed number (never the merely stated number), the active person and referral
        references and the granted consent entry. requested_time_note is the caller's wish in
        their own words and is advisory only, never a schedule. Repeating an identical raise for
        the same call, channel and consent returns the existing draft.

        Args:
            call_id: The live call supplying the confirmed number, references and consent.
            channel: voice_call or sms; the contact desk verifies whichever is requested.
            urgency: routine (default) or urgent.
            requested_time_note: The caller's stated wish in their own words; advisory only.
            stated_earliest_time: ISO-8601 instant the caller said they were first available;
                not before the call's started_at.

        Returns:
            The full request object whose callback_request_id submit, cancel and delete need,
            with state draft and submitted_at null.
        """
        call, error = self._lookup_call(call_id)
        if error:
            return error
        if call.state != "in_progress":
            return _err(
                "invalid_state",
                "Callback requests are raised while the call is in progress.",
                "call_id",
            )
        if not isinstance(channel, str) or channel not in CALLBACK_CHANNELS:
            return _err(
                "invalid_argument", "channel must be voice_call or sms.", "channel"
            )
        if not isinstance(urgency, str) or urgency not in ("routine", "urgent"):
            return _err(
                "invalid_argument", "urgency must be routine or urgent.", "urgency"
            )
        if requested_time_note is not None and not isinstance(requested_time_note, str):
            return _err(
                "invalid_argument",
                "requested_time_note must be a string.",
                "requested_time_note",
            )
        grant = self._granted_consent(call, "callback_contact")
        if grant is None:
            return _err(
                "consent_required",
                "A callback request needs a currently granted callback_contact consent on this "
                "call.",
                "call_id",
            )
        if call.contact_confirmation is None:
            return _err(
                "confirmation_required",
                "A callback request needs the caller's recorded confirmation of the contact "
                "number.",
                "call_id",
            )
        person_link = self._active_link(call, "person")
        if person_link is None:
            return _err(
                "person_reference_required",
                "A callback request needs the call's active CaseLink person reference.",
                "call_id",
            )
        earliest: Optional[str] = None
        if stated_earliest_time is not None:
            parsed = _parse_instant(stated_earliest_time)
            if parsed is None:
                return _err(
                    "invalid_argument",
                    "stated_earliest_time must be an ISO-8601 instant such as "
                    "2026-07-21T09:00:00+00:00.",
                    "stated_earliest_time",
                )
            started = _parse_instant(call.started_at)
            if started is not None and parsed < started:
                return _err(
                    "invalid_argument",
                    "stated_earliest_time cannot precede the call's started_at.",
                    "stated_earliest_time",
                )
            earliest = _iso(parsed)
        for existing in self._requests_for(call.call_id):
            if (
                existing.state == "draft"
                and existing.channel == channel
                and existing.consent_reference == grant.consent_id
            ):
                return self._request_view(existing)
        now = self._now()
        referral_link = self._active_link(call, "referral")
        request_id = self._next_callback_id()
        request = CallbackRequest(
            callback_request_id=request_id,
            call_id=call.call_id,
            person_reference=person_link.reference,
            referral_reference=referral_link.reference if referral_link else None,
            channel=channel,
            contact_number_e164=call.contact_confirmation.e164,
            consent_reference=grant.consent_id,
            urgency=urgency,
            requested_time_note=requested_time_note,
            stated_earliest_time=earliest,
            state="draft",
            created_at=_iso(now),
        )
        self.config.callback_requests[request_id] = request
        return self._request_view(request)

    @tool
    def submit_callback_request(
        self,
        callback_request_id: str,
        peer_reference: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Submit a draft callback request so the contact desk verifies and acts on it.

        The request must be a draft; re-submitting an already submitted request returns it
        unchanged. Submission re-checks the live evidence: a currently granted
        callback_contact consent, the request's person reference still matching the call's
        active person link, and its copied number still matching the caller's confirmation. A
        request that lost its match is never re-pointed; it is cancelled with wrong_person and
        a fresh request raised instead.

        Args:
            callback_request_id: The draft request, from raise_callback_request or
                list_callback_requests.
            peer_reference: The contact desk's own reference when already known; stored
                verbatim.

        Returns:
            The full request object with state submitted, submitted_at and the retained copied
            payload and peer_reference.
        """
        request, error = self._lookup_request(callback_request_id)
        if error:
            return error
        if peer_reference is not None and not isinstance(peer_reference, str):
            return _err(
                "invalid_argument", "peer_reference must be a string.", "peer_reference"
            )
        if request.state == "submitted":
            return self._request_view(request)
        if request.state == "cancelled":
            return _err(
                "invalid_state",
                "This callback request is cancelled and cannot be submitted.",
                "callback_request_id",
            )
        call, call_error = self._lookup_call(request.call_id)
        if call_error:
            return call_error
        now = self._now()
        grant = self._granted_consent(call, "callback_contact")
        if grant is None:
            return _err(
                "consent_required",
                "The callback_contact consent relied on by this request is no longer granted.",
                "callback_request_id",
            )
        person_link = self._active_link(call, "person")
        if person_link is None or person_link.reference != request.person_reference:
            return _err(
                "person_reference_required",
                "The request's person reference no longer matches the call's active person "
                "link; cancel it with wrong_person and raise a new request.",
                "callback_request_id",
            )
        confirmation = call.contact_confirmation
        if confirmation is None or confirmation.e164 != request.contact_number_e164:
            return _err(
                "confirmation_required",
                "The copied number no longer matches the caller's confirmation; cancel this "
                "draft with wrong_person, have the caller confirm again and raise a fresh "
                "request.",
                "callback_request_id",
            )
        request.state = "submitted"
        request.submitted_at = _iso(now)
        if peer_reference is not None:
            request.peer_reference = peer_reference
        return self._request_view(request)

    @tool
    def cancel_callback_request(
        self,
        callback_request_id: str,
        cancellation_reason: CancellationReason,
    ) -> Dict[str, Any]:
        """Cancel a draft or submitted callback request, keeping it readable for the contact desk.

        The request must be draft or submitted. Cancelling never deletes the request: the
        submitted_at and peer_reference are retained so the contact desk can stop the task it
        already holds. Repeating a cancel on an already cancelled request with the same reason
        returns it unchanged. The call, its consent entries and its case references are
        untouched.

        Args:
            callback_request_id: The request to cancel, from raise_callback_request,
                list_callback_requests or the call record.
            cancellation_reason: referral_withdrawn, consent_withdrawn, caller_cancelled,
                duplicate, wrong_person or other.

        Returns:
            The full request object with state cancelled, cancelled_at and the reason, plus the
            retained copied payload and peer_reference.
        """
        request, error = self._lookup_request(callback_request_id)
        if error:
            return error
        if not isinstance(cancellation_reason, str) or (
            cancellation_reason not in CANCELLATION_REASON_CODES
        ):
            return _err(
                "invalid_argument",
                "cancellation_reason must be one of the callback cancellation catalog codes.",
                "cancellation_reason",
            )
        if request.state == "cancelled":
            if request.cancellation_reason == cancellation_reason:
                return self._request_view(request)
            return _err(
                "invalid_state",
                "This callback request is already cancelled with a different reason.",
                "callback_request_id",
            )
        self._cancel_request(request, cancellation_reason, self._now())
        return self._request_view(request)

    @tool
    def delete_draft_callback_request(self, callback_request_id: str) -> Dict[str, Any]:
        """Discard an unsubmitted callback draft raised in error.

        Only a draft can be deleted. A submitted request is kept and cancelled instead, because
        the contact desk may already hold its payload. The identifier is retired and never
        reissued.

        Args:
            callback_request_id: The draft request, from raise_callback_request or
                list_callback_requests.

        Returns:
            The deleted identifier, its call_id and the call's remaining callback requests with
            their identifiers and states.
        """
        request, error = self._lookup_request(callback_request_id)
        if error:
            return error
        if request.state != "draft":
            return _err(
                "invalid_state",
                "Only a draft callback request can be deleted; a submitted request is cancelled "
                "instead.",
                "callback_request_id",
            )
        call_id = request.call_id
        del self.config.callback_requests[callback_request_id]
        remaining = [
            {"callback_request_id": r.callback_request_id, "state": r.state}
            for r in self._requests_for(call_id)
        ]
        return {
            "deleted_callback_request_id": callback_request_id,
            "call_id": call_id,
            "callback_requests": remaining,
        }

    @tool
    def list_calls(
        self,
        state: Optional[Literal["in_progress", "completed", "voided"]] = None,
        stated_or_confirmed_number: Optional[str] = None,
        has_callback_request: Optional[bool] = None,
        started_from: Optional[str] = None,
        started_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        """Find call records by state, number, callback presence and start window.

        Read-only; filters combine with AND. A number match covers calls where that number was
        stated or confirmed and is prior-call context only: it never proves identity and
        nothing is linked. Rows are sorted by started_at descending and paged, with page
        defaulting to 1 and page_size to 20 (maximum 100); an out-of-range page returns an
        empty calls array with has_more false.

        Args:
            state: Filter to in_progress, completed or voided.
            stated_or_confirmed_number: National or E.164 number matched against the stated and
                confirmed numbers.
            has_callback_request: True for calls holding at least one callback request, false
                for calls with none.
            started_from: ISO-8601 instant lower bound on started_at, inclusive.
            started_to: ISO-8601 instant upper bound on started_at, inclusive.
            page: 1-based page number; default 1.
            page_size: Rows per page, default 20, maximum 100.

        Returns:
            An object with calls summary rows, page, page_size, total and has_more; each row
            carries its call_id, which get_call expands into the full record.
        """
        if state is not None and (not isinstance(state, str) or state not in CALL_STATES):
            return _err(
                "invalid_argument",
                "state must be in_progress, completed or voided.",
                "state",
            )
        wanted_number: Optional[str] = None
        if stated_or_confirmed_number is not None:
            if not isinstance(stated_or_confirmed_number, str):
                return _err(
                    "invalid_argument",
                    "stated_or_confirmed_number must be a string.",
                    "stated_or_confirmed_number",
                )
            wanted_number = _normalize_phone(stated_or_confirmed_number)
            if wanted_number is None:
                return _err(
                    "invalid_argument",
                    "stated_or_confirmed_number is not a parseable telephone number.",
                    "stated_or_confirmed_number",
                )
        if has_callback_request is not None and not isinstance(has_callback_request, bool):
            return _err(
                "invalid_argument",
                "has_callback_request must be a boolean.",
                "has_callback_request",
            )
        lower: Optional[datetime] = None
        if started_from is not None:
            lower = _parse_instant(started_from)
            if lower is None:
                return _err(
                    "invalid_argument",
                    "started_from must be an ISO-8601 instant.",
                    "started_from",
                )
        upper: Optional[datetime] = None
        if started_to is not None:
            upper = _parse_instant(started_to)
            if upper is None:
                return _err(
                    "invalid_argument",
                    "started_to must be an ISO-8601 instant.",
                    "started_to",
                )
        if not isinstance(page, int) or isinstance(page, bool):
            return _err("invalid_argument", "page must be an integer.", "page")
        if not isinstance(page_size, int) or isinstance(page_size, bool):
            return _err("invalid_argument", "page_size must be an integer.", "page_size")
        if page < 1:
            return _err("invalid_argument", "page must be 1 or greater.", "page")
        if page_size < 1:
            return _err("invalid_argument", "page_size must be 1 or greater.", "page_size")
        size = min(page_size, 100)
        rows = []
        for call in self.config.calls.values():
            if state is not None and call.state != state:
                continue
            if wanted_number is not None:
                confirmed = call.contact_confirmation.e164 if call.contact_confirmation else None
                if wanted_number not in (call.stated_phone_e164, confirmed):
                    continue
            if has_callback_request is not None:
                has_any = len(self._requests_for(call.call_id)) > 0
                if has_any != has_callback_request:
                    continue
            started = _parse_instant(call.started_at)
            if lower is not None and (started is None or started < lower):
                continue
            if upper is not None and (started is None or started > upper):
                continue
            rows.append(call)
        rows.sort(key=lambda c: (c.started_at, c.call_id), reverse=True)
        total = len(rows)
        start_index = (page - 1) * size
        window = rows[start_index:start_index + size] if start_index < total else []
        return {
            "calls": [self._call_summary(call) for call in window],
            "page": page,
            "page_size": size,
            "total": total,
            "has_more": start_index + size < total,
        }

    @tool
    def get_call(self, call_id: str) -> Dict[str, Any]:
        """Read one call in full: consent history, stated and confirmed details and requests.

        Read-only; nothing is recomputed into state and no time-driven effect is applied.
        Returns the identifiers, UTC timestamps with ended_at_local in Europe/London, state,
        stated name and number with the E.164 normalisation, the caller's contact
        confirmation, the case_links history with end reasons, current_case_references from
        the active links, consent_entries in recorded order with current_consent derived per
        purpose, every non-deleted callback request in full, the disposition, corrections and
        void fields.

        Args:
            call_id: The call to read, from open_call or list_calls.

        Returns:
            The complete call object; an unknown identifier is refused with not_found.
        """
        call, error = self._lookup_call(call_id)
        if error:
            return error
        return self._call_view(call)

    @tool
    def list_callback_requests(
        self,
        state: Optional[Literal["draft", "submitted", "cancelled"]] = None,
        person_reference: Optional[str] = None,
        referral_reference: Optional[str] = None,
        channel: Optional[Literal["voice_call", "sms"]] = None,
        created_from: Optional[str] = None,
        created_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        """Find callback requests by state, case reference, channel and creation window.

        Read-only; filters combine with AND and reference filters are exact opaque matches that
        are never parsed. Rows are sorted by created_at descending and paged, with page
        defaulting to 1 and page_size to 20 (maximum 100). Each returned request carries the
        copied confirmed number, the consent it relies on, the caller's requested_time_note,
        the contact desk's peer_reference and any cancellation fields. Deleted drafts do not
        appear.

        Args:
            state: Filter to draft, submitted or cancelled.
            person_reference: Exact CaseLink person reference copied onto the request.
            referral_reference: Exact CaseLink referral reference copied onto the request.
            channel: voice_call or sms.
            created_from: ISO-8601 instant lower bound on created_at, inclusive.
            created_to: ISO-8601 instant upper bound on created_at, inclusive.
            page: 1-based page number; default 1.
            page_size: Rows per page, default 20, maximum 100.

        Returns:
            An object with callback_requests in full, page, page_size, total and has_more; each
            row carries its callback_request_id for submit, cancel or get_call.
        """
        if state is not None and (not isinstance(state, str) or state not in CALLBACK_STATES):
            return _err(
                "invalid_argument", "state must be draft, submitted or cancelled.", "state"
            )
        if channel is not None and (
            not isinstance(channel, str) or channel not in CALLBACK_CHANNELS
        ):
            return _err(
                "invalid_argument", "channel must be voice_call or sms.", "channel"
            )
        for field_name, value in (
            ("person_reference", person_reference),
            ("referral_reference", referral_reference),
        ):
            if value is not None and not isinstance(value, str):
                return _err(
                    "invalid_argument", f"{field_name} must be a string.", field_name
                )
        lower: Optional[datetime] = None
        if created_from is not None:
            lower = _parse_instant(created_from)
            if lower is None:
                return _err(
                    "invalid_argument",
                    "created_from must be an ISO-8601 instant.",
                    "created_from",
                )
        upper: Optional[datetime] = None
        if created_to is not None:
            upper = _parse_instant(created_to)
            if upper is None:
                return _err(
                    "invalid_argument",
                    "created_to must be an ISO-8601 instant.",
                    "created_to",
                )
        if not isinstance(page, int) or isinstance(page, bool):
            return _err("invalid_argument", "page must be an integer.", "page")
        if not isinstance(page_size, int) or isinstance(page_size, bool):
            return _err("invalid_argument", "page_size must be an integer.", "page_size")
        if page < 1:
            return _err("invalid_argument", "page must be 1 or greater.", "page")
        if page_size < 1:
            return _err("invalid_argument", "page_size must be 1 or greater.", "page_size")
        size = min(page_size, 100)
        rows: List[CallbackRequest] = []
        for request in self.config.callback_requests.values():
            if state is not None and request.state != state:
                continue
            if person_reference is not None and request.person_reference != person_reference:
                continue
            if referral_reference is not None and (
                request.referral_reference != referral_reference
            ):
                continue
            if channel is not None and request.channel != channel:
                continue
            created = _parse_instant(request.created_at)
            if lower is not None and (created is None or created < lower):
                continue
            if upper is not None and (created is None or created > upper):
                continue
            rows.append(request)
        rows.sort(key=lambda r: (r.created_at, r.callback_request_id), reverse=True)
        total = len(rows)
        start_index = (page - 1) * size
        window = rows[start_index:start_index + size] if start_index < total else []
        return {
            "callback_requests": [self._request_view(r) for r in window],
            "page": page,
            "page_size": size,
            "total": total,
            "has_more": start_index + size < total,
        }

    @tool
    def get_reference_data(self) -> Dict[str, Any]:
        """Read the closed catalogs an adviser chooses from when recording a call.

        Read-only and always succeeds. Returns the consent purposes and their gates, the
        consent statement versions with effective dates, the call dispositions, callback
        channels, cancellation reasons, queues and advisers with role and shift, plus the
        opening hours with the Europe/London time zone and the current local and UTC instants
        derived from the single clock.

        Returns:
            An object with consent_purposes, consent_statements, dispositions,
            callback_channels, cancellation_reasons, queues, advisers and opening_hours.
        """
        now = self._now()
        return {
            "consent_purposes": [
                {
                    "code": "store_case_information",
                    "gates": "case linking and stored-case dispositions",
                },
                {
                    "code": "callback_contact",
                    "gates": "callback request creation and submission",
                },
            ],
            "consent_statements": [dict(row) for row in CONSENT_STATEMENTS],
            "dispositions": list(DISPOSITION_CODES),
            "callback_channels": list(CALLBACK_CHANNELS),
            "cancellation_reasons": list(CANCELLATION_REASON_CODES),
            "queues": [ADVICE_LINE_QUEUE],
            "advisers": [
                {
                    "adviser_id": adviser.adviser_id,
                    "display_name": adviser.display_name,
                    "role": adviser.role,
                    "shift": adviser.shift,
                }
                for adviser in sorted(
                    self.config.advisers.values(), key=lambda a: a.adviser_id
                )
            ],
            "opening_hours": {
                "time_zone": "Europe/London",
                "open": "09:00",
                "close": "17:00",
                "current_time_local": _local_iso(now),
                "current_time_utc": _iso(now),
            },
        }


DATABASE_SCHEMA = [
    Adviser,
    ContactConfirmation,
    ConsentEntry,
    CaseLink,
    CorrectionChange,
    Correction,
    CallRecord,
    CallbackRequest,
    CallDeskState,
]

TOOL_CLASS = CallDesk
