from datetime import datetime, timezone, timedelta
from decimal import Decimal
from email.utils import parsedate_to_datetime, format_datetime
import hashlib
import random
from typing import Dict, List, Optional, Union, Literal

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

# ----------------------------------------------------------------------------
# Authoring policy
# ----------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/desk_profile", "/messaging_services", "/phone_numbers",
        "/messages", "/media", "/verify_services", "/verifications",
        "/verification_checks", "/desk_events",
        "/message_statuses", "/verification_statuses", "/channels",
        "/capabilities", "/number_provisioning_statuses", "/scheduled_types",
        "/service_statuses", "/segment_encodings", "/countries",
        "/error_codes", "/available_numbers", "/verified_destinations",
    ],
    "advance": ["/messages", "/verifications", "/desk_events"],
    "protected": [
        "/desk_profile/account_sid",
        "/desk_profile/owner_account_sid",
        "/desk_profile/auth_token",
        "/desk_profile/region",
    ],
    "collections": {
        "/messages": {"key": "sid", "counter": "/message_seq"},
        "/phone_numbers": {"key": "sid", "counter": "/number_seq"},
        "/messaging_services": {"key": "sid", "counter": "/service_seq"},
        "/media": {"key": "sid", "counter": "/media_seq"},
        "/verify_services": {"key": "sid", "counter": "/verify_service_seq"},
        "/verifications": {"key": "sid", "counter": "/verification_seq"},
        "/verification_checks": {"key": "sid", "counter": "/check_seq"},
        "/desk_events": {"key": "event_id", "counter": "/event_seq"},
    },
}

# ----------------------------------------------------------------------------
# Nested models
# ----------------------------------------------------------------------------
class Capabilities(BaseModel):
    voice: bool = Field(default=True, description="Voice channel supported")
    sms: bool = Field(default=True, description="SMS channel supported")
    mms: bool = Field(default=True, description="MMS channel supported")

class SendAttempt(BaseModel):
    time: str = Field(..., description="RFC3339 delivery attempt time")
    channel: str = Field(default="sms", description="Delivery channel")

class Carrier(BaseModel):
    mobile_country_code: str = Field(default="310", description="Mobile country code")
    mobile_network_code: str = Field(default="410", description="Mobile network code")
    name: str = Field(default="Verizon", description="Carrier name")
    type: str = Field(default="mobile", description="Carrier type")

class CarrierLookup(BaseModel):
    carrier: Carrier = Field(default_factory=Carrier, description="Carrier lookup info")

# ----------------------------------------------------------------------------
# Core entities
# ----------------------------------------------------------------------------
class DeskProfile(BaseModel):
    account_sid: str = Field(default="ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX", description="Twilio Account SID, AC + 32 hex chars")
    owner_account_sid: str = Field(default="ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX", description="Master/subaccount owner SID")
    friendly_name: str = Field(default="Business Messaging", description="Account display name")
    status: Literal["active", "suspended", "closed"] = Field(default="active", description="Account lifecycle status")
    type: Literal["Trial", "Full"] = Field(default="Full", description="Trial or Full account")
    auth_token: str = Field(default="a3f64b2c9d1e0f4a7b8c2d3e4f5a6b7c", description="Auth credential, identity only")
    region: str = Field(default="us1", description="API region")
    policy_windows: Dict[str, Union[int, str]] = Field(default={
        "validity_period_seconds": 14400,
        "scheduling_min_ahead_minutes": 15,
        "scheduling_max_ahead_hours": 72,
        "verification_ttl_seconds": 600,
        "attempt_window_seconds": 300,
        "max_attempts": 10,
        "tcr_registration_days": 30,
        "provisioning_window_seconds": 3600,
        "failure_remediation_hours": 4,
    }, description="Named durations read by deadline derivation")

class MessagingService(BaseModel):
    sid: str = Field(..., description="Service SID, MG + 32 hex chars")
    friendly_name: str = Field(..., description="Display name")
    account_sid: str = Field(default="ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX", description="Owning account SID")
    date_created: str = Field(default="Fri, 24 May 2026 18:37:57 +0000", description="RFC2822 creation timestamp")
    date_updated: str = Field(default="Fri, 24 May 2026 18:37:57 +0000", description="RFC2822 last-update timestamp")
    status_callback: Optional[str] = Field(default=None, description="Webhook URL")
    validity_period: int = Field(default=14400, ge=1, description="Seconds a message lingers before failing 30006")
    smart_encoding_enabled: bool = Field(default=False, description="Convert to GSM-7 charset when possible")
    mms_converter: bool = Field(default=False, description="Render MMS from body when SMS too long")
    fallback_to_long_code: bool = Field(default=True, description="Fall back to long code when short code/TFN fails")
    sticky_sender: bool = Field(default=False, description="Keep same from for a recipient across messages")
    area_code_geomatch: bool = Field(default=False, description="Prefer sender matching recipient area code")
    synchronous_validation: bool = Field(default=False, description="Validate recipient before queueing")
    us_app_to_person_registered: bool = Field(default=False, description="10DLC/TCR registration gate for US A2P")
    number_count: int = Field(default=0, ge=0, description="Size of its sender pool")

class PhoneNumber(BaseModel):
    sid: str = Field(..., description="Number SID, PN + 32 hex chars")
    friendly_name: Optional[str] = Field(default=None, description="Display name")
    phone_number: str = Field(..., description="E.164 number, e.g. +14155551234")
    area_code: Optional[str] = Field(default=None, description="Area code used for provisioning")
    status: Literal["in-progress", "pending", "complete"] = Field(default="in-progress", description="Number lifecycle status")
    provisioning_status: Literal["in_progress", "complete", "failed"] = Field(default="in_progress", description="Simulated activation gate")
    capabilities: Capabilities = Field(default_factory=Capabilities, description="Per-channel capability booleans")
    address_requirements: Literal["none", "local", "federal", "any"] = Field(default="none", description="Regulatory registration requirement")
    toll_free: bool = Field(default=False, description="True if a toll-free number")
    messaging_service_sid: Optional[str] = Field(default=None, description="Pool it is assigned to")
    sms_url: Optional[str] = Field(default=None, description="SMS webhook URL")
    voice_url: Optional[str] = Field(default=None, description="Voice webhook URL")
    date_created: str = Field(default="Fri, 24 May 2026 18:37:57 +0000", description="RFC2822 creation timestamp")
    date_updated: str = Field(default="Fri, 24 May 2026 18:37:57 +0000", description="RFC2822 last-update timestamp")

class Media(BaseModel):
    sid: str = Field(..., description="Media SID, ME + 32 hex chars")
    message_sid: str = Field(default="", description="Owning Message SID (SM...)")
    content_type: str = Field(..., description="MIME type")
    size: int = Field(..., ge=0, description="Attachment size in bytes")
    url: str = Field(..., description="Download URL")

class Message(BaseModel):
    sid: str = Field(..., description="Message SID, SM + 32 hex chars")
    to: str = Field(..., description="E.164 recipient")
    from_number: Optional[str] = Field(default=None, description="E.164 sender, null when sourced from a pool")
    messaging_service_sid: Optional[str] = Field(default=None, description="Pool used, if any")
    body: str = Field(..., description="SMS body, <=1600 chars")
    num_segments: int = Field(default=1, ge=0, description="Segment count from body x encoding")
    num_media: int = Field(default=0, ge=0, description="Count of media attachments")
    status: Literal["queued", "sending", "sent", "delivered", "undelivered", "failed"] = Field(default="queued", description="Message lifecycle status")
    direction: Literal["outbound-api"] = Field(default="outbound-api", description="Message direction")
    date_sent: Optional[str] = Field(default=None, description="When sent to carrier")
    date_created: str = Field(default="Fri, 24 May 2026 18:37:57 +0000", description="RFC2822 creation timestamp")
    date_updated: str = Field(default="Fri, 24 May 2026 18:37:57 +0000", description="RFC2822 last-update timestamp")
    price: Optional[str] = Field(default=None, description="Decimal cost (per-segment price x segments), null until delivery")
    price_unit: Literal["USD"] = Field(default="USD", description="Billing currency")
    error_code: Optional[int] = Field(default=None, description="Failing Twilio error code")
    error_message: Optional[str] = Field(default=None, description="Human error text")
    schedule_type: Optional[Literal["fixed"]] = Field(default=None, description="fixed = scheduled send")
    send_at: Optional[str] = Field(default=None, description="Scheduled send time")
    date_scheduled: Optional[str] = Field(default=None, description="Time the schedule was set")
    validity_period: int = Field(default=14400, ge=1, description="Delivery attempt window in seconds")

class VerifyService(BaseModel):
    sid: str = Field(..., description="Service SID, VA + 32 hex chars")
    friendly_name: str = Field(..., description="Display name")
    account_sid: str = Field(default="ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX", description="Owning account SID")
    status: Literal["pending", "active", "inactive"] = Field(default="pending", description="Service status")
    code_length: int = Field(default=6, ge=4, le=10, description="Verification code length")
    skip_sms_to_landlines: bool = Field(default=False, description="Do not deliver to landlines")
    dtmf_input_required: bool = Field(default=False, description="Require DTMF entry")
    tts_name: Optional[str] = Field(default=None, description="Voice name for call channel")
    from_number: Optional[str] = Field(default=None, description="Sending number")
    custom_code_enabled: bool = Field(default=False, description="Allow operator-supplied codes")
    date_created: str = Field(default="2026-05-24T18:37:57Z", description="RFC3339 creation timestamp")
    date_updated: str = Field(default="2026-05-24T18:37:57Z", description="RFC3339 last-update timestamp")

class Verification(BaseModel):
    sid: str = Field(..., description="Verification SID, VE + 32 hex chars")
    service_sid: str = Field(..., description="Owning VerifyService SID")
    to: str = Field(..., description="E.164 recipient")
    channel: Literal["sms", "call", "email", "whatsapp", "silent_auth"] = Field(default="sms", description="Delivery channel")
    status: Literal["pending", "approved", "canceled", "max_attempts_reached", "expired"] = Field(default="pending", description="Verification status")
    valid: bool = Field(default=False, description="Surfaces only via a successful check")
    code: str = Field(..., description="Generated/custom code, internal only")
    ttl: int = Field(default=600, ge=1, description="Seconds until auto-expiry")
    expires_at: str = Field(..., description="created_at + ttl")
    send_code_attempts: List[SendAttempt] = Field(default=[], description="Delivery attempts")
    amount: Optional[str] = Field(default=None, description="PSD2 amount")
    payee: Optional[str] = Field(default=None, description="PSD2 payee")
    lookup: CarrierLookup = Field(default_factory=CarrierLookup, description="Carrier lookup")
    date_created: str = Field(default="2026-05-24T18:37:57Z", description="RFC3339 creation timestamp")
    date_updated: str = Field(default="2026-05-24T18:37:57Z", description="RFC3339 last-update timestamp")
    attempt_count: int = Field(default=0, ge=0, description="Cumulative check attempts")

class VerificationCheck(BaseModel):
    sid: str = Field(..., description="Unique VerificationCheck SID (CE...), equal to its collection key")
    service_sid: str = Field(..., description="Owning VerifyService SID")
    account_sid: str = Field(default="ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX", description="Owning account SID")
    to: str = Field(..., description="E.164 recipient")
    channel: Literal["sms", "call", "email", "whatsapp", "silent_auth"] = Field(default="sms", description="Channel")
    status: Literal["pending", "approved", "max_attempts_reached", "expired"] = Field(default="pending", description="Result status after check")
    valid: bool = Field(default=False, description="true only on a match within TTL")
    attempt_count: int = Field(default=0, ge=0, description="Cumulative check attempts")
    amount: Optional[str] = Field(default=None, description="PSD2 amount")
    payee: Optional[str] = Field(default=None, description="PSD2 payee")
    date_created: str = Field(..., description="RFC3339 creation timestamp")
    date_updated: str = Field(..., description="RFC3339 update timestamp")

class DeskEvent(BaseModel):
    event_id: str = Field(..., description="EV + 32 hex chars")
    resource_type: Literal["message", "verification", "check", "number", "service"] = Field(..., description="Affected resource type")
    resource_sid: str = Field(..., description="Affected resource SID")
    event_type: Literal["created", "status_change", "error", "scheduled", "cancelled", "provisioned", "pooled", "registered"] = Field(..., description="Event type")
    event_at: str = Field(..., description="RFC3339 timestamp")
    payload: Dict[str, Union[str, int, bool, None]] = Field(default={}, description="Error code, price, status delta")
    uri: str = Field(default="", description="Canonical resource URI")

# ----------------------------------------------------------------------------
# Main model
# ----------------------------------------------------------------------------
class TwilioMessagingState(BaseModel):
    model_config = ConfigDict(extra="ignore")

    current_time: str = Field(default="2026-05-24T18:37:57Z", description="Current time as an RFC3339 string (the single clock)")

    # identity / clocks / counters
    message_seq: int = Field(default=0, ge=0, description="Message SID counter")
    number_seq: int = Field(default=0, ge=0, description="PhoneNumber SID counter")
    service_seq: int = Field(default=0, ge=0, description="MessagingService SID counter")
    media_seq: int = Field(default=0, ge=0, description="Media SID counter")
    verify_service_seq: int = Field(default=0, ge=0, description="VerifyService SID counter")
    verification_seq: int = Field(default=0, ge=0, description="Verification SID counter")
    check_seq: int = Field(default=0, ge=0, description="VerificationCheck SID counter")
    event_seq: int = Field(default=0, ge=0, description="DeskEvent SID counter")

    desk_profile: DeskProfile = Field(default_factory=DeskProfile, description="Singleton account profile")

    messaging_services: Dict[str, MessagingService] = Field(default={}, description="MessagingServices keyed by sid")
    phone_numbers: Dict[str, PhoneNumber] = Field(default={}, description="PhoneNumbers keyed by sid")
    messages: Dict[str, Message] = Field(default={}, description="Messages keyed by sid")
    media: Dict[str, Media] = Field(default={}, description="Media keyed by sid")
    verify_services: Dict[str, VerifyService] = Field(default={}, description="VerifyServices keyed by sid")
    verifications: Dict[str, Verification] = Field(default={}, description="Verifications keyed by sid")
    verification_checks: Dict[str, VerificationCheck] = Field(default={}, description="VerificationChecks keyed by their own unique check SID; each key equals the row sid")
    desk_events: Dict[str, DeskEvent] = Field(default={}, description="Append-only ledger keyed by event_id")

    # reference data
    message_statuses: List[str] = Field(default=["queued", "sending", "sent", "delivered", "undelivered", "failed"], description="Message statuses")
    verification_statuses: List[str] = Field(default=["pending", "approved", "canceled", "max_attempts_reached", "expired"], description="Verification statuses")
    channels: List[str] = Field(default=["sms", "call", "email", "whatsapp", "silent_auth"], description="Verify channels")
    capabilities: List[Dict[str, bool]] = Field(default=[{"voice": True}, {"sms": True}, {"mms": True}], description="Capability objects")
    number_provisioning_statuses: List[str] = Field(default=["in_progress", "complete", "failed"], description="Number provisioning statuses")
    scheduled_types: List[str] = Field(default=["fixed"], description="Scheduling types")
    service_statuses: List[str] = Field(default=["pending", "active", "inactive"], description="Verify service statuses")
    segment_encodings: List[Dict[str, Union[str, int]]] = Field(default=[
        {"name": "GSM-7", "single_limit": 160, "multipart_limit": 153},
        {"name": "UCS-2", "single_limit": 70, "multipart_limit": 67},
    ], description="Segment encodings")
    countries: List[Dict[str, Union[str, bool]]] = Field(default=[
        {"code": "US", "dial_code": "+1", "sms": True, "segment_charset": "GSM-7", "price_per_segment": "0.0075"},
        {"code": "CA", "dial_code": "+1", "sms": True, "segment_charset": "GSM-7", "price_per_segment": "0.0075"},
        {"code": "UK", "dial_code": "+44", "sms": True, "segment_charset": "GSM-7", "price_per_segment": "0.04"},
        {"code": "IE", "dial_code": "+353", "sms": True, "segment_charset": "GSM-7", "price_per_segment": "0.04"},
        {"code": "DE", "dial_code": "+49", "sms": True, "segment_charset": "GSM-7", "price_per_segment": "0.055"},
        {"code": "FR", "dial_code": "+33", "sms": True, "segment_charset": "GSM-7", "price_per_segment": "0.065"},
        {"code": "ES", "dial_code": "+34", "sms": True, "segment_charset": "GSM-7", "price_per_segment": "0.0425"},
        {"code": "AU", "dial_code": "+61", "sms": True, "segment_charset": "GSM-7", "price_per_segment": "0.075"},
        {"code": "MX", "dial_code": "+52", "sms": True, "segment_charset": "GSM-7", "price_per_segment": "0.0069"},
        {"code": "BR", "dial_code": "+55", "sms": True, "segment_charset": "UCS-2", "price_per_segment": "0.0195"},
        {"code": "IN", "dial_code": "+91", "sms": True, "segment_charset": "GSM-7", "price_per_segment": "0.0078"},
        {"code": "JP", "dial_code": "+81", "sms": True, "segment_charset": "UCS-2", "price_per_segment": "0.132"},
    ], description="Country table with segment charsets and prices")
    error_codes: List[Dict[str, Union[str, int]]] = Field(default=[
        {"code": 21211, "message": "Invalid 'To' Phone Number", "more_info": "https://www.twilio.com/docs/errors/21211"},
        {"code": 21401, "message": "Invalid Account SID or Auth Token", "more_info": "https://www.twilio.com/docs/errors/21401"},
        {"code": 21408, "message": "Permission to send an SMS has not been enabled for the region", "more_info": "https://www.twilio.com/docs/errors/21408"},
        {"code": 21433, "message": "Scheduling is not supported for this message", "more_info": "https://www.twilio.com/docs/errors/21433"},
        {"code": 21602, "message": "Schedule window invalid", "more_info": "https://www.twilio.com/docs/errors/21602"},
        {"code": 21610, "message": "Unable to send: message exceeds size limit", "more_info": "https://www.twilio.com/docs/errors/21610"},
        {"code": 30002, "message": "Account suspended", "more_info": "https://www.twilio.com/docs/errors/30002"},
        {"code": 30003, "message": "Unreachable destination handset", "more_info": "https://www.twilio.com/docs/errors/30003"},
        {"code": 30004, "message": "Message delivery - Carrier error", "more_info": "https://www.twilio.com/docs/errors/30004"},
        {"code": 30005, "message": "Blocked by carrier", "more_info": "https://www.twilio.com/docs/errors/30005"},
        {"code": 30006, "message": "Invalid destination country/permission", "more_info": "https://www.twilio.com/docs/errors/30006"},
        {"code": 30007, "message": "Message blocked by carrier", "more_info": "https://www.twilio.com/docs/errors/30007"},
        {"code": 60200, "message": "Invalid parameter", "more_info": "https://www.twilio.com/docs/errors/60200"},
        {"code": 60203, "message": "Max check attempts reached", "more_info": "https://www.twilio.com/docs/errors/60203"},
    ], description="Error code table")

    # supporting runtime data
    available_numbers: Dict[str, List[str]] = Field(default={
        "415": ["+14155551001", "+14155551002"],
        "212": ["+12125552001"],
        "310": ["+13105553001", "+13105553002"],
        "555": ["+15559990011"],
        "800": ["+18005551001"],
    }, description="Available numbers by area code for provisioning")
    verified_destinations: List[str] = Field(default=[], description="Verified destinations for Trial accounts")
    attempt_log: Dict[str, List[str]] = Field(default={}, description="Verification attempt timestamps keyed by to:channel")

    # ---- authoring validation hook ----
    def validate_authoring(self, before: dict, after: dict, mode: str) -> None:
        """Validate domain invariants across an authored state change. Read-only."""
        # phone numbers must not duplicate or point at missing services
        numbers = after.get("phone_numbers", {})
        seen_phones = {}
        for sid, num in numbers.items():
            pn = num.get("phone_number")
            if pn in seen_phones:
                raise ValueError(
                    f"PhoneNumber {sid} sets phone_number {pn} which is already used by "
                    f"{seen_phones[pn]}; phone numbers must be unique."
                )
            seen_phones[pn] = sid
            svc = num.get("messaging_service_sid")
            if svc is not None and svc not in after.get("messaging_services", {}):
                raise ValueError(
                    f"PhoneNumber {sid} references missing messaging service {svc}."
                )

        # messages must reference existing services
        for mid, msg in after.get("messages", {}).items():
            svc = msg.get("messaging_service_sid")
            if svc is not None and svc not in after.get("messaging_services", {}):
                raise ValueError(
                    f"Message {mid} references missing messaging service {svc}."
                )

        # verifications must reference existing verify services
        for vid, ver in after.get("verifications", {}).items():
            svc = ver.get("service_sid")
            if svc not in after.get("verify_services", {}):
                raise ValueError(
                    f"Verification {vid} references missing verify service {svc}."
                )

        # service number_count must match pooled numbers
        for sid, svc in after.get("messaging_services", {}).items():
            pooled = [
                n for n in numbers.values()
                if n.get("messaging_service_sid") == sid
            ]
            if svc.get("number_count", 0) != len(pooled):
                raise ValueError(
                    f"MessagingService {sid} has number_count {svc.get('number_count')} "
                    f"but {len(pooled)} numbers are pooled to it; expected equality."
                )

DATABASE_SCHEMA = [Capabilities, SendAttempt, Carrier, CarrierLookup, DeskProfile,
                   MessagingService, PhoneNumber, Media, Message, VerifyService,
                   Verification, VerificationCheck, DeskEvent, TwilioMessagingState]


# ----------------------------------------------------------------------------
# Environment class
# ----------------------------------------------------------------------------
class TwilioMessagingDesk:
    def __init__(self, config: dict):
        self.config = TwilioMessagingState(**config)
        self._seed_defaults()

    def _seed_defaults(self):
        """Populate a small realistic fixture when the world is fresh (no services)."""
        if not self.config.messaging_services and not self.config.phone_numbers:
            now_r2822 = "Fri, 24 May 2026 18:37:57 +0000"
            # A pre-configured messaging service, A2P registered.
            self.config.messaging_services = {
                "MG11111111111111111111111111111111": MessagingService(
                    sid="MG11111111111111111111111111111111",
                    friendly_name="Outbound Sales",
                    account_sid=self.config.desk_profile.account_sid,
                    date_created=now_r2822, date_updated=now_r2822,
                    validity_period=14400, smart_encoding_enabled=True,
                    fallback_to_long_code=True, sticky_sender=False,
                    us_app_to_person_registered=True, number_count=2,
                )
            }
            self.config.phone_numbers = {
                "PN2a0747eba6abf96b7e3c3ff0b4530f6e": PhoneNumber(
                    sid="PN2a0747eba6abf96b7e3c3ff0b4530f6e",
                    friendly_name="Outbound Sales Pool",
                    phone_number="+14155551234", area_code="415",
                    status="complete", provisioning_status="complete",
                    capabilities=Capabilities(),
                    messaging_service_sid="MG11111111111111111111111111111111",
                    date_created=now_r2822, date_updated=now_r2822,
                ),
                "PN1b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e": PhoneNumber(
                    sid="PN1b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e",
                    friendly_name="Outbound Sales Secondary",
                    phone_number="+15017122661", area_code="501",
                    status="complete", provisioning_status="complete",
                    capabilities=Capabilities(),
                    messaging_service_sid="MG11111111111111111111111111111111",
                    date_created=now_r2822, date_updated=now_r2822,
                ),
                "PN3c5d6e7f8a9b0c1d2e3f4a5b6c7d8e9f": PhoneNumber(
                    sid="PN3c5d6e7f8a9b0c1d2e3f4a5b6c7d8e9f",
                    phone_number="+14155559876", area_code="415",
                    status="in-progress", provisioning_status="in_progress",
                    capabilities=Capabilities(),
                    date_created=now_r2822, date_updated=now_r2822,
                ),
            }
            # One delivered message, a priced example.
            self.config.messages = {
                "SM1a7b2c3d4e5f6a7b8c9d0e1f2a3b4c5d": Message(
                    sid="SM1a7b2c3d4e5f6a7b8c9d0e1f2a3b4c5d",
                    to="+15558675310", from_number="+15017122661",
                    messaging_service_sid="MG11111111111111111111111111111111",
                    body="Hello there!",
                    num_segments=1, num_media=0, status="delivered",
                    date_created=now_r2822,
                    date_updated="Fri, 24 May 2026 18:38:01 +0000",
                    date_sent="Fri, 24 May 2026 18:38:01 +0000",
                    price="0.0075",
                ),
            }
            # A verify program.
            self.config.verify_services = {
                "VA1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6": VerifyService(
                    sid="VA1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6",
                    friendly_name="2FA Service",
                    account_sid=self.config.desk_profile.account_sid,
                    status="active", code_length=6,
                    from_number="+14155551234",
                    date_created="2026-05-24T18:37:57Z",
                    date_updated="2026-05-24T18:37:57Z",
                )
            }
            self.config.verifications = {}
        elif not self.config.messaging_services and self.config.phone_numbers:
            pass

    # ------------------------- helpers -------------------------
    def _err(self, code, message=None, status=400):
        return {
            "code": code,
            "message": message or "Request failed",
            "more_info": f"https://www.twilio.com/docs/errors/{code}",
            "status": status,
        }

    def _now_dt(self) -> datetime:
        return datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))

    def _fmt_r3339(self, dt: datetime) -> str:
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _fmt_r2822(self, dt: datetime) -> str:
        return format_datetime(dt.astimezone(timezone.utc), usegmt=False)

    def _parse(self, s: Optional[str]) -> Optional[datetime]:
        if not s:
            return None
        s = s.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(s)
        except ValueError:
            try:
                return parsedate_to_datetime(s)
            except Exception:
                return None

    def _touch(self):
        return self._fmt_r3339(self._now_dt())

    def _sid(self, counter_name: str, prefix: str) -> str:
        seq = getattr(self.config, counter_name) + 1
        setattr(self.config, counter_name, seq)
        candidate = f"{prefix}{seq:032x}"
        # guarantee uniqueness across all SID-bearing stores
        while self._sid_exists(candidate):
            seq += 1
            setattr(self.config, counter_name, seq)
            candidate = f"{prefix}{seq:032x}"
        return candidate

    def _sid_exists(self, sid: str) -> bool:
        stores = [self.config.messages, self.config.phone_numbers,
                  self.config.messaging_services, self.config.media,
                  self.config.verify_services, self.config.verifications,
                  self.config.desk_events]
        return any(sid in st for st in stores)

    def _log(self, resource_type, resource_sid, event_type, payload=None, uri=""):
        eid = self._sid("event_seq", "EV")
        self.config.desk_events[eid] = DeskEvent(
            event_id=eid, resource_type=resource_type, resource_sid=resource_sid,
            event_type=event_type, event_at=self._touch(), payload=payload or {},
            uri=uri,
        )

    def _acct(self):
        return self.config.desk_profile.account_sid

    # URIs
    def _msg_uri(self, sid):
        return f"/2010-04-01/Accounts/{self._acct()}/Messages/{sid}.json"
    def _media_uri(self, sid):
        return f"/2010-04-01/Accounts/{self._acct()}/Messages/{sid}/Media.json"
    def _num_uri(self, sid):
        return f"/2010-04-01/Accounts/{self._acct()}/IncomingPhoneNumbers/{sid}.json"
    def _svc_uri(self, sid):
        return f"/2010-04-01/Accounts/{self._acct()}/MessagingServices/{sid}.json"
    def _vs_uri(self, sid):
        return f"/v2/Services/{sid}"
    def _ver_uri(self, sid):
        return f"/v2/Services/{self._service_of(sid)}/Verifications/{sid}"
    def _service_of(self, ver_sid):
        v = self.config.verifications.get(ver_sid)
        return v.service_sid if v else ""

    # segmentation
    def _is_gsm7(self, body: str) -> bool:
        return all(ord(c) < 128 for c in body)

    def _num_segments(self, body: str, smart: bool) -> int:
        if self._is_gsm7(body):
            single, multi = 160, 153
        else:
            single, multi = 70, 67
        n = len(body)
        if n <= single:
            return 1
        return 1 + ((n - single + multi - 1) // multi)

    def _price_for(self, to: str) -> Decimal:
        best = None
        for c in self.config.countries:
            dc = str(c["dial_code"])
            if to.startswith(dc) and (best is None or len(dc) > len(best[0])):
                best = (dc, Decimal(str(c["price_per_segment"])))
        return best[1] if best else Decimal("0.0075")

    def _is_us(self, to: str) -> bool:
        return to.startswith("+1")

    def _is_tollfree(self, num: str) -> bool:
        if not num.startswith("+1"):
            return False
        return num[2:5] in ("800", "833", "844", "855", "866", "877", "888")

    def _valid_e164(self, s: str) -> bool:
        if not s or not s.startswith("+"):
            return False
        digits = s[1:]
        return digits.isdigit() and 7 <= len(digits) <= 15

    def _window_count(self, to: str, channel: str, now: datetime, window: int) -> int:
        key = f"{to}:{channel}"
        entries = self.config.attempt_log.get(key, [])
        count = 0
        for ts in entries:
            t = self._parse(ts)
            if t and now - t <= timedelta(seconds=window):
                count += 1
        return count

    def _append_attempt(self, to: str, channel: str, now: datetime):
        key = f"{to}:{channel}"
        self.config.attempt_log.setdefault(key, [])
        self.config.attempt_log[key].append(self._fmt_r3339(now))

    def _service_meta(self):
        return {"page": 0, "page_size": 50, "first_page_url": "/v2/Services",
                "next_page_url": None, "previous_page_url": None}

    # message output serializer
    def _msg_out(self, m: Message, full: bool = True) -> dict:
        d = {
            "account_sid": m.account_sid if hasattr(m, "account_sid") else self._acct(),
            "api_version": "2010-04-01",
            "body": m.body,
            "date_created": m.date_created,
            "date_updated": m.date_updated,
            "date_sent": m.date_sent,
            "direction": m.direction,
            "error_code": m.error_code,
            "error_message": m.error_message,
            "from": m.from_number,
            "messaging_service_sid": m.messaging_service_sid,
            "num_media": str(m.num_media),
            "num_segments": str(m.num_segments),
            "price": m.price,
            "price_unit": m.price_unit,
            "sid": m.sid,
            "status": m.status,
            "subresource_uris": {"media": self._media_uri(m.sid)},
            "to": m.to,
            "uri": self._msg_uri(m.sid),
        }
        if m.schedule_type:
            d["schedule_type"] = m.schedule_type
            d["send_at"] = m.send_at
            d["date_scheduled"] = m.date_scheduled
        if m.num_media:
            d["media"] = [self._media_out(me) for me in
                          sorted((e for e in self.config.media.values()
                                  if e.message_sid == m.sid),
                                 key=lambda x: x.sid)]
        return d

    def _media_out(self, me: Media) -> dict:
        return {"sid": me.sid, "content_type": me.content_type, "size": me.size,
                "url": me.url,
                "date_created": self._fmt_r3339(self._now_dt())}

    def _num_out(self, pn: PhoneNumber, brief: bool = False) -> dict:
        if brief:
            return {
                "sid": pn.sid, "phone_number": pn.phone_number,
                "provisioning_status": pn.provisioning_status,
                "messaging_service_sid": pn.messaging_service_sid,
                "capabilities": pn.capabilities.model_dump(),
            }
        return {
            "sid": pn.sid, "account_sid": self._acct(),
            "friendly_name": pn.friendly_name,
            "phone_number": pn.phone_number,
            "status": pn.status,
            "provisioning_status": pn.provisioning_status,
            "capabilities": pn.capabilities.model_dump(),
            "address_requirements": pn.address_requirements,
            "toll_free": pn.toll_free,
            "messaging_service_sid": pn.messaging_service_sid,
            "sms_url": pn.sms_url, "voice_url": pn.voice_url,
            "date_created": pn.date_created, "date_updated": pn.date_updated,
            "uri": self._num_uri(pn.sid),
        }

    def _ver_out(self, v: Verification) -> dict:
        return {
            "sid": v.sid, "service_sid": v.service_sid,
            "account_sid": self._acct(), "to": v.to, "channel": v.channel,
            "status": v.status, "valid": v.valid,
            "date_created": v.date_created, "date_updated": v.date_updated,
            "amount": v.amount, "payee": v.payee,
            "send_code_attempts": [a.model_dump() for a in v.send_code_attempts],
            "lookup": v.lookup.model_dump(),
        }

    def _service_out(self, s: MessagingService, brief: bool = False) -> dict:
        if brief:
            return {
                "sid": s.sid, "friendly_name": s.friendly_name,
                "number_count": s.number_count, "validity_period": s.validity_period,
                "us_app_to_person_registered": s.us_app_to_person_registered,
                "date_updated": s.date_updated,
            }
        return {
            "sid": s.sid, "account_sid": self._acct(),
            "friendly_name": s.friendly_name,
            "validity_period": s.validity_period,
            "smart_encoding_enabled": s.smart_encoding_enabled,
            "mms_converter": s.mms_converter,
            "fallback_to_long_code": s.fallback_to_long_code,
            "sticky_sender": s.sticky_sender,
            "area_code_geomatch": s.area_code_geomatch,
            "synchronous_validation": s.synchronous_validation,
            "us_app_to_person_registered": s.us_app_to_person_registered,
            "number_count": s.number_count,
            "date_created": s.date_created, "date_updated": s.date_updated,
            "uri": self._svc_uri(s.sid),
        }

    def _vs_out(self, vs: VerifyService, brief: bool = False) -> dict:
        if brief:
            return {
                "sid": vs.sid, "friendly_name": vs.friendly_name,
                "status": vs.status, "code_length": vs.code_length,
                "date_updated": vs.date_updated,
            }
        return {
            "sid": vs.sid, "account_sid": self._acct(),
            "friendly_name": vs.friendly_name, "status": vs.status,
            "code_length": vs.code_length,
            "skip_sms_to_landlines": vs.skip_sms_to_landlines,
            "dtmf_input_required": vs.dtmf_input_required,
            "tts_name": vs.tts_name, "from": vs.from_number,
            "custom_code_enabled": vs.custom_code_enabled,
            "date_created": vs.date_created, "date_updated": vs.date_updated,
        }

    # ------------------------- deadline derivation -------------------------
    def _derive_deadlines(self):
        now = self._now_dt()
        dl = []
        pw = self.config.desk_profile.policy_windows
        attempt_window = int(pw.get("attempt_window_seconds", 300))
        prov_window = int(pw.get("provisioning_window_seconds", 3600))
        tcr_days = int(pw.get("tcr_registration_days", 30))
        validity = int(pw.get("validity_period_seconds", 14400))
        remediation = int(pw.get("failure_remediation_hours", 4))

        # scheduled sends
        for m in self.config.messages.values():
            if m.status == "queued" and m.schedule_type == "fixed" and m.send_at:
                due = self._parse(m.send_at)
                if due:
                    dl.append(("scheduled_send", "message", m.sid,
                               self._fmt_r3339(due), "Message fires at scheduled send time"))

        # verification expiries
        for v in self.config.verifications.values():
            if v.status == "pending":
                due = self._parse(v.expires_at)
                if due:
                    cons = "Verification expires and codes become invalid"
                    if now > due:
                        cons += " (OVERDUE - lapse detected)"
                    dl.append(("verification_expiry", "verification", v.sid,
                               self._fmt_r3339(due), cons))

        # attempt windows close (verifications that have pending checks in-window)
        for key, entries in self.config.attempt_log.items():
            fresh = [t for t in entries if self._parse(t) and now - self._parse(t) <= timedelta(seconds=attempt_window)]
            if not fresh:
                continue
            to, _chan = key.split(":", 1)
            due = max(self._parse(t) for t in fresh)
            if due:
                dl.append(("attempt_window", "destination", to,
                           self._fmt_r3339(due + timedelta(seconds=attempt_window)),
                           "Verification attempt window closes; further checks may exceed the limit"))

        # provisioning windows
        for pn in self.config.phone_numbers.values():
            if pn.provisioning_status == "in_progress":
                created = self._parse(pn.date_created) or now
                due = created + timedelta(seconds=prov_window)
                cons = "Number provisioning must complete before it can be pooled or used to send"
                if now > due:
                    cons += " (OVERDUE)"
                dl.append(("provisioning", "number", pn.sid, self._fmt_r3339(due), cons))

        # TCR registration
        for s in self.config.messaging_services.values():
            has_tollfree = any(
                pn.messaging_service_sid == s.sid and pn.toll_free
                for pn in self.config.phone_numbers.values()
            )
            if (not s.us_app_to_person_registered) and (has_tollfree or self._service_sends_us(s)):
                created = self._parse(s.date_created) or now
                due = created + timedelta(days=tcr_days)
                cons = "10DLC/TCR registration required before further US A2P sends"
                if now > due:
                    cons += " (OVERDUE)"
                dl.append(("tcr_registration", "service", s.sid, self._fmt_r3339(due), cons))

        # failure remediation
        for m in self.config.messages.values():
            if m.status in ("failed", "undelivered"):
                sent = self._parse(m.date_sent) or now
                due = sent + timedelta(seconds=validity)
                if now > due:
                    cons = "Blocked sends / chargeback risk; no remediation after validity window"
                    due_display = self._fmt_r3339(now)
                else:
                    cons = "Failure-remediation expected before message lapses"
                    due_display = self._fmt_r3339(due)
                dl.append(("attempt_window", "message", m.sid, due_display, cons))

        # suspended remediation
        if self.config.desk_profile.status != "active":
            dl.append(("suspended_remediation", "account", self.config.desk_profile.account_sid,
                       self._fmt_r3339(now),
                       "Account suspended: all outbound sends blocked until remediated"))

        return dl

    def _service_sends_us(self, s: MessagingService) -> bool:
        # best-effort: any pooled US number or US recipient in history
        for pn in self.config.phone_numbers.values():
            if pn.messaging_service_sid == s.sid and self._is_us(pn.phone_number):
                return True
        for m in self.config.messages.values():
            if m.messaging_service_sid == s.sid and self._is_us(m.to):
                return True
        return False

    def _deadline_status(self, due_str: str) -> str:
        due = self._parse(due_str)
        if due is None:
            return "pending"
        return "overdue" if due <= self._now_dt() else "pending"

    # ------------------------- Tools -------------------------
    @tool
    def get_desk_profile(self) -> dict:
        """Return the account profile and the simulated clock.

        Args:
            (none)

        Returns:
            The DeskProfile with today's date and policy windows.
        """
        if self.config.desk_profile.status != "active":
            return self._err(30002, "Account suspended", 403)
        p = self.config.desk_profile
        today = self._now_dt().strftime("%Y-%m-%d")
        return {
            "account_sid": p.account_sid, "owner_account_sid": p.owner_account_sid,
            "friendly_name": p.friendly_name, "status": p.status, "type": p.type,
            "region": p.region, "policy_windows": p.policy_windows, "today": today,
        }

    @tool
    def get_reference_data(self, table: Optional[str] = None, query: Optional[str] = None,
                           limit: int = 20) -> dict:
        """Enumerate a reference table (statuses, countries, error codes, ...).

        Args:
            table: Reference table name to enumerate.
            query: Optional substring filter on key names.
            limit: Max rows (default 20).

        Returns:
            A table with the requested rows.
        """
        tables = {
            "message_statuses": (self.config.message_statuses, str),
            "verification_statuses": (self.config.verification_statuses, str),
            "channels": (self.config.channels, str),
            "capabilities": (self.config.capabilities, lambda c: ", ".join(sorted([k for k, v in c.items() if v]))),
            "number_provisioning_statuses": (self.config.number_provisioning_statuses, str),
            "scheduled_types": (self.config.scheduled_types, str),
            "service_statuses": (self.config.service_statuses, str),
            "segment_encodings": (self.config.segment_encodings, lambda e: str(e.get("name", ""))),
            "countries": (self.config.countries, lambda c: f"{c.get('code', '')} {c.get('dial_code', '')}"),
            "error_codes": (self.config.error_codes, lambda e: str(e.get("code", ""))),
        }
        if table is None or table not in tables:
            return {
                "table": table or "",
                "rows": [],
                "available_tables": sorted(tables.keys()),
            }
        rows, keyfn = tables[table]
        out = []
        for r in rows:
            if query and query.lower() not in keyfn(r).lower():
                continue
            out.append(r)
            if len(out) >= limit:
                break
        return {"table": table, "rows": out}

    @tool
    def create_messaging_service(self, friendly_name: Optional[str] = None,
                                 validity_period: int = 14400,
                                 smart_encoding_enabled: bool = False,
                                 sticky_sender: bool = False,
                                 fallback_to_long_code: bool = True,
                                 us_app_to_person_registered: bool = False) -> dict:
        """Create a MessagingService sender pool.

        Args:
            friendly_name: Display name (required).
            validity_period: Delivery-attempt window seconds (default 14400).
            smart_encoding_enabled: Enable GSM-7 conversion.
            sticky_sender: Keep same sender per recipient.
            fallback_to_long_code: Allow long-code fallback.
            us_app_to_person_registered: 10DLC/TCR registration gate.

        Returns:
            The created MessagingService.
        """
        if not friendly_name:
            return self._err(20001, "Invalid parameter - friendly_name required")
        if validity_period < 1:
            return self._err(20001, "Invalid parameter - validity_period must be >= 1")
        now = self._fmt_r2822(self._now_dt())
        sid = self._sid("service_seq", "MG")
        svc = MessagingService(
            sid=sid, friendly_name=friendly_name,
            account_sid=self._acct(),
            date_created=now, date_updated=now,
            validity_period=validity_period,
            smart_encoding_enabled=smart_encoding_enabled,
            sticky_sender=sticky_sender,
            fallback_to_long_code=fallback_to_long_code,
            us_app_to_person_registered=us_app_to_person_registered,
        )
        self.config.messaging_services[sid] = svc
        self._log("service", sid, "created", {"friendly_name": friendly_name},
                  self._svc_uri(sid))
        return self._service_out(svc)

    @tool
    def get_messaging_service(self, sid: Optional[str] = None) -> dict:
        """Return a MessagingService by sid.

        Args:
            sid: MessagingService SID (MG...).

        Returns:
            The MessagingService.
        """
        svc = self.config.messaging_services.get(sid or "")
        if svc is None:
            return self._err(20404, "Resource not found", 404)
        return self._service_out(svc)

    @tool
    def list_messaging_services(self, limit: int = 50, after: Optional[str] = None) -> dict:
        """List all MessagingServices (page envelope).

        Args:
            limit: Max rows (default 50).
            after: Cursor for next page.

        Returns:
            Page of messaging services.
        """
        if limit < 1:
            return self._err(20001, "Invalid parameter - limit must be >= 1")
        items = sorted(self.config.messaging_services.values(), key=lambda s: s.date_created)
        index = 0
        if after:
            for i, s in enumerate(items):
                if s.sid == after:
                    index = i + 1
                    break
        page = items[index:index + limit]
        return {
            "messaging_services": [self._service_out(s, brief=True) for s in page],
            "first_page_uri": f"/2010-04-01/Accounts/{self._acct()}/MessagingServices.json",
            "next_page_uri": (f"...after={page[-1].sid}" if index + limit < len(items) else None),
            "page": 0, "page_size": limit,
        }

    @tool
    def update_messaging_service(self, sid: Optional[str] = None,
                                 friendly_name: Optional[str] = None,
                                 validity_period: Optional[int] = None,
                                 sticky_sender: Optional[bool] = None,
                                 fallback_to_long_code: Optional[bool] = None,
                                 smart_encoding_enabled: Optional[bool] = None,
                                 us_app_to_person_registered: Optional[bool] = None) -> dict:
        """Reconfigure a MessagingService.

        Args:
            sid: MessagingService SID.
            friendly_name: New display name.
            validity_period: New delivery window seconds.
            sticky_sender: Enable sticky sender.
            fallback_to_long_code: Enable/disable long-code fallback.
            smart_encoding_enabled: Enable GSM-7 conversion.
            us_app_to_person_registered: Flip 10DLC registration.

        Returns:
            The updated MessagingService.
        """
        svc = self.config.messaging_services.get(sid or "")
        if svc is None:
            return self._err(20404, "Resource not found", 404)
        if validity_period is not None and validity_period < 1:
            return self._err(20001, "Invalid parameter - validity_period must be >= 1")
        if friendly_name is not None:
            svc.friendly_name = friendly_name
        if validity_period is not None:
            svc.validity_period = validity_period
        if sticky_sender is not None:
            svc.sticky_sender = sticky_sender
        if fallback_to_long_code is not None:
            svc.fallback_to_long_code = fallback_to_long_code
        if smart_encoding_enabled is not None:
            svc.smart_encoding_enabled = smart_encoding_enabled
        if us_app_to_person_registered is not None:
            svc.us_app_to_person_registered = us_app_to_person_registered
        svc.date_updated = self._fmt_r2822(self._now_dt())
        self._log("service", svc.sid, "registered"
                  if (us_app_to_person_registered is True) else "status_change",
                  {"friendly_name": svc.friendly_name}, self._svc_uri(svc.sid))
        return self._service_out(svc)

    @tool
    def provision_phone_number(self, phone_number: Optional[str] = None,
                               area_code: Optional[str] = None,
                               capabilities: Optional[dict] = None,
                               friendly_name: Optional[str] = None) -> dict:
        """Provision a phone number by exact number or area code.

        Args:
            phone_number: Exact E.164 number; exclusive with area_code.
            area_code: Request a number in this area code.
            capabilities: {voice,sms,mms} bools.
            friendly_name: Display name.

        Returns:
            The provisioned PhoneNumber (in-progress).
        """
        if bool(phone_number) == bool(area_code):
            return self._err(20001, "Invalid parameter - provide exactly one of phone_number or area_code")
        caps = capabilities or {"voice": True, "sms": True, "mms": True}
        # locate inventory number
        chosen = None
        if phone_number:
            if not self._valid_e164(phone_number):
                return self._err(20001, "Invalid parameter - phone_number not valid E.164")
            for ac, nums in self.config.available_numbers.items():
                if phone_number in nums:
                    chosen = (ac, phone_number)
                    break
            if chosen is None:
                return self._err(21452, "Number not available", 400)
        else:
            nums = self.config.available_numbers.get(area_code, [])
            if not nums:
                return self._err(21452, "Number not available in area", 400)
            chosen = (area_code, nums[0])
        ac, num = chosen
        self.config.available_numbers[ac].remove(num)
        if not self.config.available_numbers[ac]:
            del self.config.available_numbers[ac]

        now = self._fmt_r2822(self._now_dt())
        sid = self._sid("number_seq", "PN")
        cap_obj = Capabilities(**{k: bool(caps.get(k, False)) for k in ("voice", "sms", "mms")})
        pn = PhoneNumber(
            sid=sid, friendly_name=friendly_name, phone_number=num, area_code=ac,
            status="in-progress", provisioning_status="in_progress",
            capabilities=cap_obj, toll_free=self._is_tollfree(num),
            date_created=now, date_updated=now,
        )
        self.config.phone_numbers[sid] = pn
        self._log("number", sid, "provisioned", {"phone_number": num}, self._num_uri(sid))
        return self._num_out(pn)

    @tool
    def complete_number_provisioning(self, sid: Optional[str] = None, outcome: str = "complete") -> dict:
        """Advance number provisioning to complete (or failed).

        Args:
            sid: PhoneNumber SID (PN...).
            outcome: complete (default) or failed.

        Returns:
            The updated PhoneNumber.
        """
        pn = self.config.phone_numbers.get(sid or "")
        if pn is None:
            return self._err(20404, "Resource not found", 404)
        if pn.provisioning_status == "failed":
            return self._err(20404, "Resource not found - cannot complete a failed number", 404)
        if outcome not in ("complete", "failed"):
            return self._err(20001, "Invalid parameter - outcome must be complete or failed")
        if pn.provisioning_status == "complete":
            # idempotent
            return self._num_out(pn)
        if outcome == "failed":
            pn.provisioning_status = "failed"
        else:
            pn.provisioning_status = "complete"
            pn.status = "complete"
        pn.date_updated = self._fmt_r2822(self._now_dt())
        self._log("number", pn.sid, "provisioned", {"outcome": outcome,
                  "provisioning_status": pn.provisioning_status}, self._num_uri(pn.sid))
        return self._num_out(pn)

    @tool
    def get_phone_number(self, sid: Optional[str] = None) -> dict:
        """Return a PhoneNumber by sid.

        Args:
            sid: PhoneNumber SID (PN...).

        Returns:
            The PhoneNumber.
        """
        pn = self.config.phone_numbers.get(sid or "")
        if pn is None:
            return self._err(20404, "Resource not found", 404)
        return self._num_out(pn)

    @tool
    def list_phone_numbers(self, phone_number: Optional[str] = None,
                           provisioning_status: Optional[str] = None,
                           messaging_service_sid: Optional[str] = None,
                           limit: int = 50) -> dict:
        """List PhoneNumbers filtered by the given criteria.

        Args:
            phone_number: Filter by exact E.164.
            provisioning_status: in_progress/complete/failed.
            messaging_service_sid: Filter by pool membership.
            limit: Max rows.

        Returns:
            Page of phone numbers.
        """
        items = sorted(self.config.phone_numbers.values(), key=lambda p: p.sid)
        out = []
        for pn in items:
            if phone_number and pn.phone_number != phone_number:
                continue
            if provisioning_status and pn.provisioning_status != provisioning_status:
                continue
            if messaging_service_sid is not None and pn.messaging_service_sid != messaging_service_sid:
                continue
            out.append(self._num_out(pn, brief=True))
            if len(out) >= limit:
                break
        base = f"/2010-04-01/Accounts/{self._acct()}/IncomingPhoneNumbers.json"
        return {
            "incoming_phone_numbers": out,
            "end": len(out), "start": 0, "total": len(self.config.phone_numbers),
            "first_page_uri": base + "?PageSize=50&Page=0",
            "page": 0, "page_size": limit,
            "uri": base,
        }

    @tool
    def add_number_to_messaging_service(self, messaging_service_sid: Optional[str] = None,
                                        phone_number_sid: Optional[str] = None) -> dict:
        """Pool a provisioned SMS-capable number into a MessagingService.

        Args:
            messaging_service_sid: Target service SID (MG...).
            phone_number_sid: PhoneNumber SID (PN...).

        Returns:
            The PhoneNumber with messaging_service_sid set.
        """
        svc = self.config.messaging_services.get(messaging_service_sid or "")
        pn = self.config.phone_numbers.get(phone_number_sid or "")
        if svc is None or pn is None:
            return self._err(20404, "Resource not found", 404)
        if pn.messaging_service_sid is not None:
            return self._err(21461, "Number already in messaging service", 400)
        if pn.provisioning_status != "complete":
            return self._err(21408, "Number not eligible - must be provisioned (complete)", 400)
        if not pn.capabilities.sms:
            return self._err(21408, "Number not eligible - must be SMS capable", 400)
        pn.messaging_service_sid = svc.sid
        svc.number_count += 1
        pn.date_updated = self._fmt_r2822(self._now_dt())
        svc.date_updated = self._fmt_r2822(self._now_dt())
        self._log("number", pn.sid, "pooled", {"messaging_service_sid": svc.sid},
                  self._num_uri(pn.sid))
        self._log("service", svc.sid, "pooled", {}, self._svc_uri(svc.sid))
        return self._num_out(pn)

    @tool
    def create_verify_service(self, friendly_name: Optional[str] = None,
                              code_length: int = 6,
                              skip_sms_to_landlines: bool = False,
                              from_number: Optional[str] = None,
                              dtmf_input_required: bool = False,
                              status: str = "pending") -> dict:
        """Create a VerifyService.

        Args:
            friendly_name: Display name (required).
            code_length: Verification code length 4-10.
            skip_sms_to_landlines: Do not deliver to landlines.
            from_number: Sending number for SMS channel.
            dtmf_input_required: Require DTMF entry.
            status: pending/active/inactive.

        Returns:
            The created VerifyService.
        """
        if not friendly_name:
            return self._err(20001, "Invalid parameter - friendly_name required")
        if not (4 <= code_length <= 10):
            return self._err(20001, "Invalid parameter - code_length must be 4-10")
        if status not in ("pending", "active", "inactive"):
            return self._err(20001, "Invalid parameter - status invalid")
        now = self._fmt_r3339(self._now_dt())
        sid = self._sid("verify_service_seq", "VA")
        vs = VerifyService(
            sid=sid, friendly_name=friendly_name,
            account_sid=self._acct(), status=status, code_length=code_length,
            skip_sms_to_landlines=skip_sms_to_landlines,
            dtmf_input_required=dtmf_input_required,
            from_number=from_number,
            date_created=now, date_updated=now,
        )
        self.config.verify_services[sid] = vs
        self._log("service", sid, "created", {"friendly_name": friendly_name}, self._vs_uri(sid))
        return self._vs_out(vs)

    @tool
    def get_verify_service(self, sid: Optional[str] = None) -> dict:
        """Return a VerifyService by sid.

        Args:
            sid: VerifyService SID (VA...).

        Returns:
            The VerifyService.
        """
        vs = self.config.verify_services.get(sid or "")
        if vs is None:
            return self._err(20404, "Resource not found", 404)
        return self._vs_out(vs)

    @tool
    def list_verify_services(self, limit: int = 50, after: Optional[str] = None) -> dict:
        """List all VerifyServices.

        Args:
            limit: Max rows.
            after: Cursor for next page.

        Returns:
            Page of verify services.
        """
        if limit < 1:
            return self._err(20001, "Invalid parameter - limit must be >= 1")
        items = sorted(self.config.verify_services.values(), key=lambda s: s.date_created)
        index = 0
        if after:
            for i, s in enumerate(items):
                if s.sid == after:
                    index = i + 1
                    break
        page = items[index:index + limit]
        return {
            "services": [self._vs_out(s, brief=True) for s in page],
            "meta": {"page": 0, "page_size": limit,
                     "first_page_url": "/v2/Services",
                     "next_page_url": (f"...after={page[-1].sid}" if index + limit < len(items) else None)},
        }

    # ------------------------- message send -------------------------
    def _resolve_sender(self, to: str, from_num: Optional[str],
                        messenger_sid: Optional[str],
                        service: Optional[MessagingService]) -> tuple:
        """Return (from_number, messaging_service_sid). Mutates service for sticky if needed."""
        if from_num:
            pn = next((p for p in self.config.phone_numbers.values()
                       if p.phone_number == from_num), None)
            if pn is None:
                return None, "21408"
            if pn.provisioning_status != "complete":
                return None, "21408"
            if not pn.capabilities.sms:
                return None, "21408"
            return pn.phone_number, None
        # messaging service path
        pooled = [p for p in self.config.phone_numbers.values()
                  if p.messaging_service_sid == service.sid
                  and p.provisioning_status == "complete" and p.capabilities.sms]
        if not pooled:
            return None, "21408"
        chosen = None
        if service.sticky_sender:
            # reuse most recent sender for this recipient via this service
            for m in sorted(self.config.messages.values(),
                            key=lambda x: self._parse(x.date_created) or datetime.min, reverse=True):
                if m.to == to and m.messaging_service_sid == service.sid and m.from_number:
                    match = next((p for p in pooled if p.phone_number == m.from_number), None)
                    if match:
                        chosen = match
                        break
        if chosen is None and service.area_code_geomatch and self._is_us(to):
            area = to[2:5]
            match = next((p for p in pooled if (p.area_code or "") == area), None)
            if match:
                chosen = match
        if chosen is None:
            chosen = sorted(pooled, key=lambda p: p.sid)[0]
        return chosen.phone_number, service.sid

    @tool
    def send_message(self, to: Optional[str] = None, from_number: Optional[str] = None,
                     messaging_service_sid: Optional[str] = None,
                     body: Optional[str] = None, media_url: Optional[list] = None,
                     send_at: Optional[str] = None, schedule_type: Optional[str] = None,
                     validity_period: Optional[int] = None,
                     status_callback: Optional[str] = None) -> dict:
        """Send an outbound SMS/MMS, immediate or scheduled.

        Args:
            to: E.164 recipient.
            from_number: E.164 sender; exclusive with messaging_service_sid.
            messaging_service_sid: Pool to source the sender.
            body: SMS body <= 1600 chars.
            media_url: Up to 10 attachment URLs for MMS.
            send_at: RFC3339 scheduled send time.
            schedule_type: fixed for scheduled.
            validity_period: Override service delivery window (seconds).
            status_callback: Webhook URL.

        Returns:
            The queued Message.
        """
        # basic account gate
        if self.config.desk_profile.status != "active":
            return self._err(30002, "Account suspended", 403)
        if not self._valid_e164(to or ""):
            return self._err(21211, "Invalid 'To' Phone Number", 400)
        if not body or not body.strip():
            return self._err(20001, "Invalid parameter - body required")
        if len(body) > 1600:
            return self._err(21610, "Unable to send: message exceeds size limit", 400)
        if media_url is None:
            media_url = []
        if len(media_url) > 10:
            return self._err(21610, "Unable to send: too many media attachments", 400)
        if bool(from_number) == bool(messaging_service_sid):
            return self._err(21401, "Provide exactly one of from_number or messaging_service_sid", 400)

        # Trial gate
        if self.config.desk_profile.type == "Trial" and to not in self.config.verified_destinations:
            return self._err(30003, "Trial account can only send to verified destinations", 400)

        # scheduling validation
        scheduled = False
        if send_at:
            if schedule_type != "fixed":
                return self._err(21602, "send_at requires schedule_type=fixed", 400)
            due = self._parse(send_at)
            now = self._now_dt()
            if due is None or due <= now:
                return self._err(21602, "Schedule window invalid - send_at must be in the future", 400)
            min_ahead = timedelta(minutes=int(self.config.desk_profile.policy_windows.get("scheduling_min_ahead_minutes", 15)))
            max_ahead = timedelta(hours=int(self.config.desk_profile.policy_windows.get("scheduling_max_ahead_hours", 72)))
            if due < now + min_ahead or due > now + max_ahead:
                return self._err(21602, "Schedule window invalid - must be 15 min to 72 h ahead", 400)
            scheduled = True
        elif schedule_type == "fixed":
            return self._err(21602, "schedule_type=fixed requires send_at", 400)

        service = self.config.messaging_services.get(messaging_service_sid or "") \
            if messaging_service_sid else None

        sender, sender_err = self._resolve_sender(to, from_number, messaging_service_sid, service)
        if sender is None:
            return self._err(int(sender_err), "No eligible sender for this message", 400)

        # US A2P / TCR gate
        registered = service.us_app_to_person_registered if service else False
        if self._is_tollfree(sender) and not registered:
            return self._err(21408, "Permission to send an SMS has not been enabled for the region", 400)
        if service and not registered and self._is_us(to):
            return self._err(21408, "US A2P requires 10DLC/TCR registration (us_app_to_person_registered)", 400)

        validity = validity_period if validity_period is not None else (service.validity_period if service else 14400)
        if validity < 1:
            return self._err(20001, "Invalid parameter - validity_period must be >= 1")

        # build media
        now_dt = self._now_dt()
        sid = self._sid("message_seq", "SM")
        num_media = 0
        for url in media_url:
            mid = self._sid("media_seq", "ME")
            ctype = self._media_type(url)
            size = len(url) * 11 % 100000 + 1024
            self.config.media[mid] = Media(
                sid=mid, message_sid=sid, content_type=ctype, size=size, url=url,
            )
            num_media += 1

        num_segments = self._num_segments(body, bool(service and service.smart_encoding_enabled))
        now_r2822 = self._fmt_r2822(now_dt)
        msg = Message(
            sid=sid, to=to, from_number=sender,
            messaging_service_sid=service.sid if service else None,
            body=body, num_segments=num_segments, num_media=num_media,
            status="queued", date_created=now_r2822, date_updated=now_r2822,
            validity_period=validity,
        )
        if scheduled:
            msg.schedule_type = "fixed"
            msg.send_at = send_at
            msg.date_scheduled = self._fmt_r3339(now_dt)
        self.config.messages[sid] = msg
        event_type = "scheduled" if scheduled else "created"
        self._log("message", sid, event_type,
                  {"to": to, "num_segments": num_segments, "num_media": num_media},
                  self._msg_uri(sid))
        return self._msg_out(msg)

    def _media_type(self, url: str) -> str:
        low = url.lower()
        if ".jpg" in low or ".jpeg" in low:
            return "image/jpeg"
        if ".png" in low:
            return "image/png"
        if ".gif" in low:
            return "image/gif"
        if ".mp4" in low:
            return "video/mp4"
        if ".pdf" in low:
            return "application/pdf"
        return "application/octet-stream"

    @tool
    def get_message(self, sid: Optional[str] = None) -> dict:
        """Return a Message by sid.

        Args:
            sid: Message SID (SM...).

        Returns:
            The Message.
        """
        m = self.config.messages.get(sid or "")
        if m is None:
            return self._err(20404, "Resource not found", 404)
        return self._msg_out(m)

    @tool
    def list_messages(self, to: Optional[str] = None, from_number: Optional[str] = None,
                      status: Optional[str] = None,
                      date_sent_after: Optional[str] = None,
                      date_sent_before: Optional[str] = None,
                      limit: int = 50, after: Optional[str] = None) -> dict:
        """List Messages filtered by the criteria supplied.

        Args:
            to: Filter by recipient.
            from_number: Filter by sender.
            status: Filter by status.
            date_sent_after: Only messages sent after this instant.
            date_sent_before: Only messages sent before this instant.
            limit: Max rows.
            after: Cursor for next page.

        Returns:
            Page of messages.
        """
        items = sorted(self.config.messages.values(), key=lambda m: m.date_created)
        filtered = []
        for m in items:
            if to and m.to != to:
                continue
            if from_number and m.from_number != from_number:
                continue
            if status and m.status != status:
                continue
            if date_sent_after:
                bound = self._parse(date_sent_after)
                if bound is None:
                    return self._err(20001, "Invalid parameter - date_sent_after not a valid date")
                d = self._parse(m.date_sent) if m.date_sent else None
                if d is None or d <= bound:
                    continue
            if date_sent_before:
                bound = self._parse(date_sent_before)
                if bound is None:
                    return self._err(20001, "Invalid parameter - date_sent_before not a valid date")
                d = self._parse(m.date_sent) if m.date_sent else None
                if d is None or d >= bound:
                    continue
            filtered.append(m)
        index = 0
        if after:
            for i, m in enumerate(filtered):
                if m.sid == after:
                    index = i + 1
                    break
        page = filtered[index:index + limit]
        out = []
        for m in page:
            out.append({
                "sid": m.sid, "status": m.status, "to": m.to, "from": m.from_number,
                "body": m.body, "num_segments": str(m.num_segments),
                "num_media": str(m.num_media), "price": m.price,
                "price_unit": m.price_unit, "error_code": m.error_code,
                "date_sent": m.date_sent, "date_created": m.date_created,
                "uri": self._msg_uri(m.sid),
            })
        base = f"/2010-04-01/Accounts/{self._acct()}/Messages.json"
        return {
            "messages": out, "end": index + len(page), "start": index,
            "page_size": limit, "page": 0,
            "first_page_uri": base + "?PageSize=50&Page=0",
            "next_page_uri": (f"{base}?Page={index + limit}" if index + limit < len(filtered) else None),
            "previous_page_uri": None, "uri": base,
        }

    _RANK = {"queued": 0, "sending": 1, "sent": 2,
             "delivered": 3, "undelivered": 3, "failed": 3}

    @tool
    def record_message_delivery(self, sid: Optional[str] = None, status: Optional[str] = None,
                                price: Optional[str] = None, price_unit: str = "USD",
                                error_code: Optional[int] = None,
                                error_message: Optional[str] = None) -> dict:
        """Simulate the carrier outcome for a message.

        Args:
            sid: Message SID (SM...).
            status: Target status (sent/delivered/undelivered/failed).
            price: Decimal price; default derived from per-segment price.
            price_unit: Always USD.
            error_code: Twilio error on failure.
            error_message: Human error text on failure.

        Returns:
            The updated Message status summary.
        """
        m = self.config.messages.get(sid or "")
        if m is None:
            return self._err(20404, "Resource not found", 404)
        if status not in ("sending", "sent", "delivered", "undelivered", "failed"):
            return self._err(20001, "Invalid parameter - status must be sending/sent/delivered/undelivered/failed")
        if m.status == "queued" and m.schedule_type == "fixed" and m.send_at:
            return self._err(21433, "Message is still scheduled; cannot record delivery", 400)
        target_rank = self._RANK[status]
        current_rank = self._RANK[m.status]
        if target_rank != current_rank + 1:
            return self._err(400, f"Cannot move message from {m.status} to {status}; require one forward step", 400)

        now_dt = self._now_dt()
        m.status = status
        m.date_updated = self._fmt_r2822(now_dt)
        if m.date_sent is None and status in ("sent", "delivered", "undelivered", "failed"):
            m.date_sent = self._fmt_r2822(now_dt)

        if status in ("sent", "delivered"):
            if price is None:
                per = self._price_for(m.to)
                price = str((per * m.num_segments).normalize())
            m.price = price
            m.price_unit = price_unit if price_unit in ("USD",) else "USD"
        else:
            # undelivered / failed : set price only if explicitly supplied
            if price is not None:
                m.price = price
                m.price_unit = price_unit if price_unit == "USD" else "USD"
        if status in ("failed", "undelivered"):
            if error_code is not None:
                m.error_code = error_code
            if error_message is not None:
                m.error_message = error_message
        elif status in ("sent", "delivered"):
            if status == "delivered":
                m.error_code = None
                m.error_message = None

        payload = {"status": status, "price": m.price}
        if m.error_code is not None:
            payload["error_code"] = m.error_code
        self._log("message", m.sid, "status_change" if status in ("sending", "sent", "delivered")
                  else "error", payload, self._msg_uri(m.sid))
        return {
            "sid": m.sid, "status": m.status, "date_sent": m.date_sent,
            "price": m.price, "price_unit": m.price_unit,
            "error_code": m.error_code, "error_message": m.error_message,
            "num_segments": str(m.num_segments), "to": m.to, "from": m.from_number,
        }

    @tool
    def cancel_scheduled_message(self, sid: Optional[str] = None) -> dict:
        """Cancel a queued scheduled message before it fires.

        Args:
            sid: Message SID (SM...).

        Returns:
            The unscheduled Message.
        """
        m = self.config.messages.get(sid or "")
        if m is None:
            return self._err(20404, "Resource not found", 404)
        if m.status != "queued" or m.schedule_type != "fixed":
            return self._err(20001, "Message is not a queued scheduled message", 400)
        if m.send_at:
            due = self._parse(m.send_at)
            if due and due <= self._now_dt():
                return self._err(21433, "Schedule expired", 400)
        m.schedule_type = None
        m.send_at = None
        m.date_scheduled = None
        m.date_updated = self._fmt_r2822(self._now_dt())
        self._log("message", m.sid, "cancelled", {}, self._msg_uri(m.sid))
        return {
            "sid": m.sid, "status": m.status, "body": m.body, "to": m.to,
            "from": m.from_number, "schedule_type": m.schedule_type,
            "send_at": m.send_at, "date_scheduled": m.date_scheduled,
            "date_updated": m.date_updated,
        }

    # ------------------------- verification -------------------------
    @tool
    def send_verification_code(self, service_sid: Optional[str] = None, to: Optional[str] = None,
                               channel: str = "sms", custom_code: Optional[str] = None,
                               ttl: int = 600, amount: Optional[str] = None,
                               payee: Optional[str] = None,
                               custom_message: Optional[str] = None) -> dict:
        """Issue a 2FA verification code.

        Args:
            service_sid: VerifyService SID (VA...).
            to: E.164 recipient.
            channel: Send channel (sms).
            custom_code: Operator-supplied code (requires custom_code_enabled).
            ttl: Seconds until expiry (default 600).
            amount: PSD2 amount.
            payee: PSD2 payee.
            custom_message: Custom SMS body (identity).

        Returns:
            The pending Verification (code never returned).
        """
        if self.config.desk_profile.status != "active":
            return self._err(30002, "Account suspended", 403)
        vs = self.config.verify_services.get(service_sid or "")
        if vs is None:
            return self._err(20404, "Resource not found", 404)
        if vs.status != "active":
            return self._err(60200, "VerifyService is not active", 400)
        if channel != "sms":
            return self._err(60200, "Only sms channel is supported", 400)
        if not self._valid_e164(to or ""):
            return self._err(60200, "Invalid parameter - to not valid E.164", 400)
        if ttl < 1:
            return self._err(60200, "Invalid parameter - ttl must be >= 1", 400)
        if custom_code is not None:
            if not vs.custom_code_enabled:
                return self._err(60200, "custom_code requires custom_code_enabled on the service", 400)
            if not str(custom_code).isdigit() or len(str(custom_code)) != vs.code_length:
                return self._err(60200, f"custom_code must be {vs.code_length} digits", 400)

        # shared window accounting (G7)
        now_dt = self._now_dt()
        attempt_window = int(self.config.desk_profile.policy_windows.get("attempt_window_seconds", 300))
        max_attempts = int(self.config.desk_profile.policy_windows.get("max_attempts", 10))
        if self._window_count(to, channel, now_dt, attempt_window) >= max_attempts:
            return self._err(60203, "Max check attempts reached", 400)

        # generate code deterministically
        if custom_code is not None:
            code = str(custom_code)
        else:
            seq = self.config.verification_seq + 1
            rng = random.Random(seq * 7919 + len(self.config.verifications))
            code = "".join(str(rng.randint(0, 9)) for _ in range(vs.code_length))

        sid = self._sid("verification_seq", "VE")
        expires = now_dt + timedelta(seconds=ttl)
        now_r3339 = self._fmt_r3339(now_dt)
        ver = Verification(
            sid=sid, service_sid=vs.sid, to=to, channel=channel,
            status="pending", valid=False, code=code, ttl=ttl,
            expires_at=self._fmt_r3339(expires),
            send_code_attempts=[SendAttempt(time=now_r3339, channel=channel)],
            amount=amount, payee=payee,
            date_created=now_r3339, date_updated=now_r3339,
        )
        self.config.verifications[sid] = ver
        self._append_attempt(to, channel, now_dt)
        self._log("verification", sid, "created", {"to": to, "channel": channel},
                  self._ver_uri(sid))
        return self._ver_out(ver)

    @tool
    def get_verification(self, sid: Optional[str] = None, service_sid: Optional[str] = None) -> dict:
        """Return a Verification by sid.

        Args:
            sid: Verification SID (VE...).
            service_sid: Optional scope.

        Returns:
            The Verification.
        """
        ver = self.config.verifications.get(sid or "")
        if ver is None:
            return self._err(20404, "Resource not found", 404)
        if service_sid and ver.service_sid != service_sid:
            return self._err(20404, "Resource not found", 404)
        return self._ver_out(ver)

    @tool
    def list_verifications(self, service_sid: Optional[str] = None, to: Optional[str] = None,
                           status: Optional[str] = None, limit: int = 50) -> dict:
        """List Verifications filtered by the criteria.

        Args:
            service_sid: VerifyService SID.
            to: Filter by recipient.
            status: Filter by status.
            limit: Max rows.

        Returns:
            Page of verifications.
        """
        if limit < 1:
            return self._err(20001, "Invalid parameter")
        items = sorted(self.config.verifications.values(), key=lambda v: v.date_created)
        out = []
        for v in items:
            if service_sid and v.service_sid != service_sid:
                continue
            if to and v.to != to:
                continue
            if status and v.status != status:
                continue
            out.append({
                "sid": v.sid, "service_sid": v.service_sid, "to": v.to,
                "channel": v.channel, "status": v.status, "valid": v.valid,
                "date_created": v.date_created, "date_updated": v.date_updated,
            })
            if len(out) >= limit:
                break
        return {
            "verifications": out,
            "meta": {"page": 0, "page_size": limit, "first_page_url": "/v2/Services",
                     "next_page_url": None},
        }

    @tool
    def check_verification_code(self, service_sid: Optional[str] = None,
                                verification_sid: Optional[str] = None,
                                to: Optional[str] = None, channel: str = "sms",
                                code: Optional[str] = None) -> dict:
        """Check a 2FA code, the only path to valid=true.

        Args:
            service_sid: VerifyService SID.
            verification_sid: Specific verification SID, alternative to to+channel.
            to: Recipient; used with channel when verification_sid is omitted.
            channel: Channel (sms).
            code: The code to check.

        Returns:
            A VerificationCheck reflecting the outcome.
        """
        if code is None:
            return self._err(20001, "Invalid parameter - code required")
        now_dt = self._now_dt()
        attempt_window = int(self.config.desk_profile.policy_windows.get("attempt_window_seconds", 300))
        max_attempts = int(self.config.desk_profile.policy_windows.get("max_attempts", 10))

        ver = None
        if verification_sid:
            ver = self.config.verifications.get(verification_sid)
            if ver is None:
                return self._err(20404, "Resource not found", 404)
        else:
            if not self._valid_e164(to or ""):
                return self._err(20001, "Invalid parameter - to required")
            cands = [v for v in self.config.verifications.values()
                     if v.to == to and v.channel == channel and v.service_sid == (service_sid or "")
                     and v.status == "pending"]
            if not cands:
                return self._err(60201, "No pending verification for the recipient", 400)
            cands.sort(key=lambda v: v.date_created, reverse=True)
            ver = cands[0]

        if service_sid and ver.service_sid != service_sid:
            return self._err(20404, "Resource not found", 404)

        if ver.status == "approved":
            return self._err(60201, "Verification already approved", 400)
        if ver.status == "max_attempts_reached":
            return self._err(60203, "Max check attempts reached", 400)

        now_r3339 = self._fmt_r3339(now_dt)
        # expiry check
        if self._parse(ver.expires_at) and now_dt > self._parse(ver.expires_at):
            ver.status = "expired"
            ver.date_updated = now_r3339
            ver.valid = False
            self._log("verification", ver.sid, "status_change", {"status": "expired",
                      "reason": "past TTL"}, self._ver_uri(ver.sid))
            return self._check_out(ver, now_r3339)

        # record attempt
        ver.attempt_count += 1
        self._append_attempt(ver.to, ver.channel, now_dt)
        window_count = self._window_count(ver.to, ver.channel, now_dt, attempt_window)

        if code == ver.code:
            ver.status = "approved"
            ver.valid = True
            ver.date_updated = now_r3339
        else:
            if window_count >= max_attempts:
                ver.status = "max_attempts_reached"
                ver.valid = False
            else:
                ver.status = "pending"
                ver.valid = False
            ver.date_updated = now_r3339

        # persist a VerificationCheck (sid = the check's own unique id)
        cid = self._sid("check_seq", "CE")
        self.config.verification_checks[cid] = VerificationCheck(
            sid=cid, service_sid=ver.service_sid, account_sid=self._acct(),
            to=ver.to, channel=ver.channel, status=ver.status, valid=ver.valid,
            attempt_count=ver.attempt_count, amount=ver.amount, payee=ver.payee,
            date_created=now_r3339, date_updated=now_r3339,
        )
        event_type = "status_change" if ver.status in ("approved", "max_attempts_reached") else "status_change"
        self._log("check", ver.sid, event_type, {"status": ver.status, "valid": ver.valid},
                  self._ver_uri(ver.sid))
        return self._check_out(ver, now_r3339)

    def _check_out(self, ver: Verification, now_r3339: str) -> dict:
        return {
            "sid": ver.sid, "service_sid": ver.service_sid,
            "account_sid": self._acct(), "to": ver.to, "channel": ver.channel,
            "status": ver.status, "valid": ver.valid,
            "amount": ver.amount, "payee": ver.payee,
            "attempt_count": ver.attempt_count,
            "date_created": ver.date_created, "date_updated": now_r3339,
        }

    # ------------------------- deadlines / compliance -------------------------
    @tool
    def list_deadlines(self, kind: Optional[str] = None, subject_id: Optional[str] = None,
                       horizon_hours: int = 24, include_overdue: bool = True) -> dict:
        """List the derived obligation inventory.

        Args:
            kind: Filter by deadline kind.
            subject_id: Filter by owning resource SID.
            horizon_hours: Only deadlines within this many hours.
            include_overdue: Include overdue deadlines (default true).

        Returns:
            Deadline inventory.
        """
        if horizon_hours < 0:
            return self._err(20001, "Invalid parameter - horizon_hours must be >= 0")
        now = self._now_dt()
        rows = self._derive_deadlines()
        out = []
        for dkind, stype, sid, due_str, cons in rows:
            if kind and dkind != kind:
                continue
            if subject_id and sid != subject_id:
                continue
            due = self._parse(due_str)
            if due is None:
                continue
            is_overdue = due <= now
            if is_overdue and not include_overdue:
                continue
            if not is_overdue and (due - now) > timedelta(hours=horizon_hours):
                continue
            dl_id = "DL" + hashlib.md5(f"{dkind}:{sid}:{due_str}".encode()).hexdigest()[:32]
            out.append({
                "deadline_id": dl_id, "kind": dkind, "subject_type": stype,
                "subject_id": sid, "basis_at": due_str, "due_at": due_str,
                "status": "overdue" if is_overdue else "pending",
                "consequence": cons,
            })
        out.sort(key=lambda d: d["due_at"])
        return {"deadlines": out, "total": len(out)}

    @tool
    def check_compliance(self, horizon_hours: int = 24, subject_id: Optional[str] = None) -> dict:
        """Audit the desk: flag clock-lapsed obligations.

        Args:
            horizon_hours: Only consider obligations within this many hours.
            subject_id: Scoped check for one resource.

        Returns:
            Compliance report with violations and consequences.
        """
        if horizon_hours < 0:
            return self._err(20001, "Invalid parameter - horizon_hours must be >= 0")
        now = self._now_dt()
        violations = []
        pw = self.config.desk_profile.policy_windows
        validity = int(pw.get("validity_period_seconds", 14400))

        # scheduled sends fired but still queued
        for m in self.config.messages.values():
            if subject_id and m.sid != subject_id:
                continue
            if m.status == "queued" and m.schedule_type == "fixed" and m.send_at:
                due = self._parse(m.send_at)
                if due and due <= now:
                    violations.append({
                        "subject_type": "message", "subject_id": m.sid,
                        "kind": "scheduled_send", "due_at": m.send_at,
                        "consequence": "Scheduled message fired on the clock but never sent; blocked sends risk",
                    })
            # failure remediation
            if m.status in ("failed", "undelivered"):
                sent = self._parse(m.date_sent) or now
                if now > sent + timedelta(seconds=validity):
                    violations.append({
                        "subject_type": "message", "subject_id": m.sid,
                        "kind": "failure_remediation", "due_at": self._fmt_r3339(sent),
                        "consequence": "Blocked sends / chargeback risk - failed message never remediated",
                    })

        # verification expiry lapse
        for v in self.config.verifications.values():
            if subject_id and v.sid != subject_id:
                continue
            if v.status == "pending":
                exp = self._parse(v.expires_at)
                if exp and exp <= now:
                    violations.append({
                        "subject_type": "verification", "subject_id": v.sid,
                        "kind": "verification_expiry", "due_at": v.expires_at,
                        "consequence": "Verification past expiry was never checked/approved",
                    })

        # provisioning window lapse
        prov_window = int(pw.get("provisioning_window_seconds", 3600))
        for pn in self.config.phone_numbers.values():
            if subject_id and pn.sid != subject_id:
                continue
            if pn.provisioning_status == "in_progress":
                created = self._parse(pn.date_created) or now
                if now > created + timedelta(seconds=prov_window):
                    violations.append({
                        "subject_type": "number", "subject_id": pn.sid,
                        "kind": "provisioning", "due_at": self._fmt_r3339(created),
                        "consequence": "Number provisioning window elapsed; number cannot be pooled or used",
                    })

        # TCR registration lapse
        tcr_days = int(pw.get("tcr_registration_days", 30))
        for s in self.config.messaging_services.values():
            if subject_id and s.sid != subject_id:
                continue
            if not s.us_app_to_person_registered and self._service_sends_us(s):
                created = self._parse(s.date_created) or now
                if now > created + timedelta(days=tcr_days):
                    violations.append({
                        "subject_type": "service", "subject_id": s.sid,
                        "kind": "tcr_registration", "due_at": self._fmt_r3339(created),
                        "consequence": "US A2P 10DLC/TCR registration lapsed; further US sends blocked (21408)",
                    })

        # replay desk events to confirm ledger advanced (no silent lapse)
        for ev in self.config.desk_events.values():
            at = self._parse(ev.event_at)
            if at and at > now:
                violations.append({
                    "subject_type": ev.resource_type, "subject_id": ev.resource_sid,
                    "kind": "clock_drift", "due_at": ev.event_at,
                    "consequence": "Desk event timestamp is in the future relative to the clock",
                })

        return {
            "compliant": len(violations) == 0,
            "violations": violations,
            "checked_at": self._fmt_r3339(now),
        }


def advance(state: dict, new_time: str) -> dict:
    """Apply time-driven effects when the runtime advances the clock."""
    st = TwilioMessagingState(**state)

    def parse(s):
        if not s:
            return None
        s = s.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(s)
        except ValueError:
            try:
                return parsedate_to_datetime(s)
            except Exception:
                return None

    new_dt = parse(new_time)
    now_r2822 = format_datetime(new_dt.astimezone(timezone.utc), usegmt=False)

    # scheduled sends that have come due fire
    changed = False
    for m in st.messages.values():
        if m.status == "queued" and m.schedule_type == "fixed" and m.send_at:
            due = parse(m.send_at)
            if due and due <= new_dt:
                m.status = "sent"
                m.date_sent = now_r2822
                m.date_updated = now_r2822
                if m.price is None:
                    per = Decimal("0.0075")
                    for c in st.countries:
                        dc = str(c["dial_code"])
                        if m.to.startswith(dc):
                            per = Decimal(str(c["price_per_segment"]))
                            break
                    m.price = str((per * m.num_segments).normalize())
                changed = True
        # validity failure for undelivered messages past its window
        elif m.status in ("sending", "sent") and m.date_sent:
            sent = parse(m.date_sent)
            if sent and new_dt > sent + timedelta(seconds=m.validity_period):
                m.status = "failed"
                m.error_code = 30006
                m.error_message = "Delivery attempt window elapsed"
                m.date_updated = now_r2822
                changed = True

    # verification expiry
    for v in st.verifications.values():
        if v.status == "pending":
            exp = parse(v.expires_at)
            if exp and exp <= new_dt:
                v.status = "expired"
                v.date_updated = new_time if new_time.endswith("Z") else new_time
                changed = True

    st.current_time = new_time
    if changed:
        pass  # desk events for time-driven effects are audit-only; ledger retained
    return st.model_dump()


TOOL_CLASS = TwilioMessagingDesk