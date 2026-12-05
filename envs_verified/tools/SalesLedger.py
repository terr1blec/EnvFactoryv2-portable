"""SalesLedger — Rio Grande Outfitters' sales-and-sharing desk, Santa Fe, New Mexico.

The store-side ledger of in-store purchases.  The sales-operations analyst posts a
sale, corrects it through append-only revisions, voids a duplicate, records or
revokes the customer's authorization to share that exact event with Camino Media,
and issues the numbered, minimal authorized-event share the agency's tracking
specialist matches on.  No campaign, channel, audience or conversion reference is
ever accepted, stored or served here.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # zoneinfo data may be absent in a minimal runtime
    from zoneinfo import ZoneInfo

    LOCAL_TZ = ZoneInfo("America/Denver")
except Exception:  # pragma: no cover - fixed MDT offset fallback
    LOCAL_TZ = timezone(timedelta(hours=-6))

OPENING_INSTANT = "2026-07-20T15:00:00+00:00"

# ---------------------------------------------------------------------------
# Closed code vocabularies
# ---------------------------------------------------------------------------
SalesChannelCode = Literal["IN_STORE", "ONLINE"]
EventStatusCode = Literal["POSTED", "VOIDED"]
VoidReasonCode = Literal["DUPLICATE_ENTRY", "MISKEYED_EVENT", "OTHER"]
SaleCorrectionReasonCode = Literal[
    "MISKEYED_EMAIL",
    "MISKEYED_TIME",
    "MISKEYED_AMOUNT",
    "MISKEYED_ORDER_REFERENCE",
    "MISKEYED_LOCATION",
    "OTHER",
]
AuthorizationStatusCode = Literal["NOT_RECORDED", "AUTHORIZED", "REVOKED"]
AuthorizationMethodCode = Literal[
    "IN_STORE_WRITTEN",
    "IN_STORE_VERBAL_WITNESSED",
    "EMAIL_CONFIRMATION",
    "RECEIPT_CONSENT_CODE",
]
AuthorizationCorrectionReasonCode = Literal[
    "AUTHORIZATION_RECORDED_IN_ERROR",
    "WRONG_METHOD",
    "WRONG_TIME",
    "OTHER",
]
RevocationMethodCode = Literal["AT_COUNTER", "BY_EMAIL", "BY_PHONE", "WRITTEN_REQUEST"]
RevocationReasonCode = Literal[
    "NO_LONGER_WANTS_SHARING",
    "PRIVACY_CONCERN",
    "AUTHORIZATION_RECORDED_IN_ERROR",
    "OTHER",
]
RecipientPartyCode = Literal["CAMINO_MEDIA"]
PurposeCode = Literal["CAMPAIGN_MEASUREMENT"]
StoreLocationCode = Literal["RGO-PLAZA", "RGO-SOUTHSIDE"]
ShareExclusionCode = Literal[
    "AUTHORIZATION_REVOKED",
    "AUTHORIZATION_NEVER_RECORDED",
    "EVENT_VOIDED",
    "OUTSIDE_WINDOW",
]
AuthorizationActionCode = Literal["AUTHORIZE", "CORRECT", "REVOKE", "REAUTHORIZE"]

REFERENCE_CATALOGS: Dict[str, List[str]] = {
    "sales_channel": ["IN_STORE", "ONLINE"],
    "event_status": ["POSTED", "VOIDED"],
    "void_reason": ["DUPLICATE_ENTRY", "MISKEYED_EVENT", "OTHER"],
    "sale_correction_reason": [
        "MISKEYED_EMAIL",
        "MISKEYED_TIME",
        "MISKEYED_AMOUNT",
        "MISKEYED_ORDER_REFERENCE",
        "MISKEYED_LOCATION",
        "OTHER",
    ],
    "authorization_status": ["NOT_RECORDED", "AUTHORIZED", "REVOKED"],
    "authorization_method": [
        "IN_STORE_WRITTEN",
        "IN_STORE_VERBAL_WITNESSED",
        "EMAIL_CONFIRMATION",
        "RECEIPT_CONSENT_CODE",
    ],
    "authorization_correction_reason": [
        "AUTHORIZATION_RECORDED_IN_ERROR",
        "WRONG_METHOD",
        "WRONG_TIME",
        "OTHER",
    ],
    "revocation_method": ["AT_COUNTER", "BY_EMAIL", "BY_PHONE", "WRITTEN_REQUEST"],
    "revocation_reason": [
        "NO_LONGER_WANTS_SHARING",
        "PRIVACY_CONCERN",
        "AUTHORIZATION_RECORDED_IN_ERROR",
        "OTHER",
    ],
    "recipient_party": ["CAMINO_MEDIA"],
    "purpose": ["CAMPAIGN_MEASUREMENT"],
    "share_exclusion_reason": [
        "AUTHORIZATION_REVOKED",
        "AUTHORIZATION_NEVER_RECORDED",
        "EVENT_VOIDED",
        "OUTSIDE_WINDOW",
    ],
    "store_location": ["RGO-PLAZA", "RGO-SOUTHSIDE"],
}

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_ISO_Z = ("Z", "z")
WireValue = Union[str, int, float, bool]


# ---------------------------------------------------------------------------
# Small pure helpers
# ---------------------------------------------------------------------------
def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _parse_dt(value: str) -> datetime:
    text = value.strip()
    if text[-1:] in _ISO_Z:
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


def _format_instant(moment: datetime) -> str:
    return moment.astimezone(LOCAL_TZ).isoformat(timespec="seconds")


def _instant(value: WireValue, field: str, code: str) -> Tuple[Optional[datetime], Optional[dict]]:
    if not isinstance(value, str):
        return None, _error(
            code,
            "{0} must be an ISO 8601 instant with an explicit UTC offset, e.g. 2026-07-20T08:47:00-06:00.".format(field),
            field,
        )
    try:
        parsed = _parse_dt(value)
    except (TypeError, ValueError):
        return None, _error(
            code,
            "{0} is not a valid ISO 8601 instant; expected e.g. 2026-07-20T08:47:00-06:00.".format(field),
            field,
        )
    if parsed.tzinfo is None:
        return None, _error(
            code,
            "{0} must carry an explicit UTC offset (for example -06:00 for America/Denver in July).".format(field),
            field,
        )
    return parsed.astimezone(LOCAL_TZ), None


def _amount(value: WireValue, field: str = "amount_usd") -> Tuple[Optional[Decimal], Optional[dict]]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, _error(
            "INVALID_AMOUNT",
            "{0} must be a JSON number greater than 0 with at most two decimal places.".format(field),
            field,
        )
    if isinstance(value, float) and not math.isfinite(value):
        return None, _error("INVALID_AMOUNT", "{0} must be a finite USD amount.".format(field), field)
    decimal_value = Decimal(str(value))
    if not decimal_value.is_finite() or decimal_value <= 0 or decimal_value.as_tuple().exponent < -2:
        return None, _error(
            "INVALID_AMOUNT",
            "{0} must be greater than 0 with at most two decimal places.".format(field),
            field,
        )
    return decimal_value, None


def _email(value: WireValue, field: str = "customer_email") -> Tuple[Optional[str], Optional[str], Optional[dict]]:
    if not isinstance(value, str):
        return None, None, _error("INVALID_EMAIL", "{0} must be an email address string.".format(field), field)
    trimmed = value.strip()
    if not trimmed or not EMAIL_PATTERN.match(trimmed):
        return None, None, _error(
            "INVALID_EMAIL",
            "{0} must be a plausible email address such as marisol.quintana@example.com.".format(field),
            field,
        )
    return trimmed, trimmed.lower(), None


def _order_reference(value: WireValue) -> Tuple[Optional[str], Optional[dict]]:
    if not isinstance(value, str):
        return None, _error(
            "INVALID_ORDER_REFERENCE",
            "order_reference must be the store receipt/order number string.",
            "order_reference",
        )
    if not 3 <= len(value) <= 40:
        return None, _error(
            "INVALID_ORDER_REFERENCE",
            "order_reference must be 3 to 40 characters, e.g. RGO-20260720-0419.",
            "order_reference",
        )
    return value, None


def _calendar_date(value: WireValue, field: str) -> Tuple[Optional[date], Optional[dict]]:
    if not isinstance(value, str):
        return None, _error("INVALID_DATE", "{0} must be a YYYY-MM-DD calendar date.".format(field), field)
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None, _error("INVALID_DATE", "{0} must be a real calendar date in YYYY-MM-DD form.".format(field), field)
    if parsed.strftime("%Y-%m-%d") != value:
        return None, _error("INVALID_DATE", "{0} must be a real calendar date in YYYY-MM-DD form.".format(field), field)
    return parsed, None


def _page_int(value: WireValue, field: str, minimum: int, maximum: Optional[int]) -> Tuple[Optional[int], Optional[dict]]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None, _error("INVALID_PAGINATION", "{0} must be an integer.".format(field), field)
    if value < minimum or (maximum is not None and value > maximum):
        bound = "{0}..{1}".format(minimum, maximum) if maximum is not None else "at least {0}".format(minimum)
        return None, _error("INVALID_PAGINATION", "{0} must be {1}.".format(field, bound), field)
    return value, None


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------
class SaleRevision(BaseModel):
    revision_number: int = Field(..., ge=1, description="1-based position in the append-only correction chain.")
    corrected_at: str = Field(..., description="Desk-clock instant of the correction, with -06:00 offset.")
    reason_code: SaleCorrectionReasonCode
    prior_values: Dict[str, Union[str, float]] = Field(default_factory=dict)
    new_values: Dict[str, Union[str, float]] = Field(default_factory=dict)


class AuthorizationRevision(BaseModel):
    revision_number: int = Field(..., ge=1)
    recorded_at: str = Field(..., description="Desk-clock instant the consent change was recorded.")
    action: AuthorizationActionCode
    reason_code: Optional[str] = None
    prior_status: AuthorizationStatusCode
    new_status: AuthorizationStatusCode
    prior_values: Dict[str, Union[str, float]] = Field(default_factory=dict)
    new_values: Dict[str, Union[str, float]] = Field(default_factory=dict)


class SalesEvent(BaseModel):
    event_reference: str = Field(..., description="Store-minted key SE-YYYYMMDD-NNNN; never served to the agency.")
    order_reference: str = Field(..., description="Store receipt/order number; unique among posted events.")
    customer_email: str = Field(..., description="Email exactly as keyed, trimmed.")
    customer_email_normalized: str = Field(..., description="Trimmed lower-case email used for matching.")
    event_time: str = Field(..., description="Sale instant with explicit -06:00 America/Denver offset.")
    business_date: str = Field(..., description="America/Denver calendar date derived from event_time.")
    amount_usd: float = Field(..., gt=0, description="Sale total in USD, at most two decimal places.")
    currency: Literal["USD"] = Field(default="USD")
    sales_channel: SalesChannelCode
    store_location_code: StoreLocationCode
    status: EventStatusCode = Field(default="POSTED")
    void_reason_code: Optional[VoidReasonCode] = None
    voided_at: Optional[str] = None
    posted_at: str = Field(..., description="Desk-clock instant the event was recorded; immutable.")
    authorization_reference: str = Field(..., description="The one SharingAuthorization covering this event.")
    revisions: List[SaleRevision] = Field(default_factory=list)


class SharingAuthorization(BaseModel):
    authorization_reference: str = Field(..., description="AUTH-YYYYMMDD-NNNN, minted with the event.")
    event_reference: str
    status: AuthorizationStatusCode = Field(default="NOT_RECORDED")
    recipient_party_code: Optional[RecipientPartyCode] = None
    purpose_code: Optional[PurposeCode] = None
    method_code: Optional[AuthorizationMethodCode] = None
    authorized_at: Optional[str] = None
    revoked_at: Optional[str] = None
    revocation_method_code: Optional[RevocationMethodCode] = None
    revocation_reason_code: Optional[RevocationReasonCode] = None
    revision_number: int = Field(default=0, ge=0)
    revisions: List[AuthorizationRevision] = Field(default_factory=list)


class ShareIncludedEvent(BaseModel):
    event_reference: str = Field(..., description="Internal link used for readback; never serialized.")
    order_reference: str
    event_time: str
    amount_usd: float
    customer_email: str


class ShareExcludedEvent(BaseModel):
    event_reference: str = Field(..., description="Internal link used for readback; never serialized.")
    order_reference: str
    event_time: str
    exclusion_code: ShareExclusionCode


class AuthorizedEventShare(BaseModel):
    share_reference: str = Field(..., description="SHARE-YYYYMMDD-NNNN, per America/Denver issue date.")
    requested_email: str = Field(..., description="Email exactly as the caller supplied it.")
    requested_email_normalized: str
    window_from: Optional[str] = None
    window_to: Optional[str] = None
    issued_at: str
    as_of_instant: str
    included_events: List[ShareIncludedEvent] = Field(default_factory=list)
    excluded_events: List[ShareExcludedEvent] = Field(default_factory=list)
    included_count: int = Field(default=0, ge=0)
    included_amount_usd: float = Field(default=0.0, ge=0)
    excluded_count: int = Field(default=0, ge=0)


OPENING_EVENT_REFERENCE = "SE-20260720-0001"
OPENING_AUTH_REFERENCE = "AUTH-20260720-0001"
OPENING_ORDER_REFERENCE = "RGO-20260720-0418"
OPENING_EMAIL = "marisol.quintana@example.com"
OPENING_EVENT_TIME = "2026-07-20T08:47:00-06:00"
OPENING_AUTHORIZED_AT = "2026-07-20T08:52:00-06:00"


def _opening_events() -> Dict[str, SalesEvent]:
    event = SalesEvent(
        event_reference=OPENING_EVENT_REFERENCE,
        order_reference=OPENING_ORDER_REFERENCE,
        customer_email=OPENING_EMAIL,
        customer_email_normalized=OPENING_EMAIL,
        event_time=OPENING_EVENT_TIME,
        business_date="2026-07-20",
        amount_usd=214.6,
        currency="USD",
        sales_channel="IN_STORE",
        store_location_code="RGO-PLAZA",
        status="POSTED",
        void_reason_code=None,
        voided_at=None,
        posted_at="2026-07-20T08:49:00-06:00",
        authorization_reference=OPENING_AUTH_REFERENCE,
        revisions=[],
    )
    return {event.event_reference: event}


def _opening_authorizations() -> Dict[str, SharingAuthorization]:
    authorization = SharingAuthorization(
        authorization_reference=OPENING_AUTH_REFERENCE,
        event_reference=OPENING_EVENT_REFERENCE,
        status="AUTHORIZED",
        recipient_party_code="CAMINO_MEDIA",
        purpose_code="CAMPAIGN_MEASUREMENT",
        method_code="IN_STORE_WRITTEN",
        authorized_at=OPENING_AUTHORIZED_AT,
        revoked_at=None,
        revocation_method_code=None,
        revocation_reason_code=None,
        revision_number=1,
        revisions=[
            AuthorizationRevision(
                revision_number=1,
                recorded_at=OPENING_AUTHORIZED_AT,
                action="AUTHORIZE",
                reason_code=None,
                prior_status="NOT_RECORDED",
                new_status="AUTHORIZED",
                prior_values={"status": "NOT_RECORDED"},
                new_values={
                    "status": "AUTHORIZED",
                    "recipient_party_code": "CAMINO_MEDIA",
                    "purpose_code": "CAMPAIGN_MEASUREMENT",
                    "method_code": "IN_STORE_WRITTEN",
                    "authorized_at": OPENING_AUTHORIZED_AT,
                },
            )
        ],
    )
    return {authorization.authorization_reference: authorization}


class SalesLedgerConfig(BaseModel):
    current_time: str = Field(default=OPENING_INSTANT, description="Desk clock, ISO 8601 instant; runtime-owned.")
    events: Dict[str, SalesEvent] = Field(default_factory=_opening_events)
    authorizations: Dict[str, SharingAuthorization] = Field(default_factory=_opening_authorizations)
    shares: Dict[str, AuthorizedEventShare] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    SaleRevision,
    AuthorizationRevision,
    SalesEvent,
    SharingAuthorization,
    ShareIncludedEvent,
    ShareExcludedEvent,
    AuthorizedEventShare,
    SalesLedgerConfig,
]


AUTHORING_POLICY = {
    "seed": ["/events", "/authorizations"],
    "advance": [],
    "protected": [
        "/shares",
        "/events/*/event_reference",
        "/events/*/posted_at",
        "/events/*/revisions",
        "/events/*/authorization_reference",
        "/authorizations/*/authorization_reference",
        "/authorizations/*/event_reference",
        "/authorizations/*/revisions",
    ],
    "collections": {
        "/events": {"key": "event_reference"},
        "/authorizations": {"key": "authorization_reference"},
    },
}


def _revision_prefix_preserved(before_rows: list, after_rows: list, label: str) -> None:
    for index, row in enumerate(before_rows):
        if index >= len(after_rows) or after_rows[index] != row:
            raise ValueError(
                "{0} revision {1} was rewritten; committed correction and consent history is append-only, "
                "so earlier rows must stay byte-identical and new rows may only be appended.".format(label, index + 1)
            )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the Seed/Advance authors must not break (host owns paths and clocks)."""
    events = after.get("events") or {}
    authorizations = after.get("authorizations") or {}
    shares = after.get("shares") or {}

    posted_orders: Dict[str, str] = {}
    for reference, event in events.items():
        if event.get("status") == "VOIDED" and not (event.get("voided_at") and event.get("void_reason_code")):
            raise ValueError(
                "event {0} is VOIDED but lacks voided_at and void_reason_code; a void must record its reason and "
                "instant.".format(reference)
            )
        if event.get("status") == "POSTED" and (event.get("voided_at") or event.get("void_reason_code")):
            raise ValueError(
                "event {0} is POSTED yet carries voided_at or void_reason_code; clear both or mark it VOIDED.".format(
                    reference
                )
            )
        if event.get("status") == "POSTED":
            order = event.get("order_reference")
            if order in posted_orders:
                raise ValueError(
                    "events {0} and {1} are both POSTED with order_reference {2!r}; a receipt number may be held by "
                    "only one posted event (void the duplicate before re-posting it).".format(
                        posted_orders[order], reference, order
                    )
                )
            posted_orders[order] = reference
        auth_reference = event.get("authorization_reference")
        authorization = authorizations.get(auth_reference)
        if authorization is None:
            raise ValueError(
                "event {0} cites authorization {1!r} which is absent; add the authorization row with "
                "event_reference {0!r}.".format(reference, auth_reference)
            )
        if authorization.get("event_reference") != reference:
            raise ValueError(
                "authorization {0} is linked to event {1!r} but event {2} cites it; the link must be mutual.".format(
                    auth_reference, authorization.get("event_reference"), reference
                )
            )
        authorized_at = authorization.get("authorized_at")
        if authorized_at:
            try:
                consent_moment = _parse_dt(authorized_at)
                sale_moment = _parse_dt(event.get("event_time") or "")
            except (TypeError, ValueError):
                raise ValueError(
                    "event {0} carries event_time {1!r} or authorized_at {2!r} that is not an ISO 8601 instant with "
                    "an offset.".format(reference, event.get("event_time"), authorized_at)
                )
            if consent_moment < sale_moment:
                raise ValueError(
                    "event {0} authorized_at {1!r} precedes its event_time {2!r}; consent must be at or after the "
                    "sale, so correct the sale time or re-record the authorization with a later instant.".format(
                        reference, authorized_at, event.get("event_time")
                    )
                )
        for index, revision in enumerate(event.get("revisions") or [], start=1):
            if revision.get("revision_number") != index:
                raise ValueError(
                    "event {0} revision chain must be numbered 1..n; found {1} at position {2}.".format(
                        reference, revision.get("revision_number"), index
                    )
                )
        keyed_email = (event.get("customer_email") or "").strip()
        expected_normalized = keyed_email.lower()
        if event.get("customer_email_normalized") != expected_normalized:
            raise ValueError(
                "event {0} customer_email_normalized {1!r} must be the trimmed lower-case form of customer_email, "
                "{2!r}.".format(reference, event.get("customer_email_normalized"), expected_normalized)
            )
        try:
            derived_date = _parse_dt(event.get("event_time") or "").date().isoformat()
        except (TypeError, ValueError):
            raise ValueError(
                "event {0} event_time {1!r} is not an ISO 8601 instant with an offset.".format(
                    reference, event.get("event_time")
                )
            )
        if event.get("business_date") != derived_date:
            raise ValueError(
                "event {0} business_date {1!r} must be the America/Denver date of event_time, {2!r}.".format(
                    reference, event.get("business_date"), derived_date
                )
            )

    for auth_reference, authorization in authorizations.items():
        event_reference = authorization.get("event_reference")
        if event_reference not in events:
            raise ValueError(
                "authorization {0} cites event {1!r} which is absent; every authorization must cover an existing "
                "sales event.".format(auth_reference, event_reference)
            )
        revisions = authorization.get("revisions") or []
        if len(revisions) != int(authorization.get("revision_number") or 0):
            raise ValueError(
                "authorization {0} reports revision_number {1} but carries {2} revisions.".format(
                    auth_reference, authorization.get("revision_number"), len(revisions)
                )
            )
        for index, revision in enumerate(revisions, start=1):
            if revision.get("revision_number") != index:
                raise ValueError(
                    "authorization {0} revision chain must be numbered 1..n; found {1} at position {2}.".format(
                        auth_reference, revision.get("revision_number"), index
                    )
                )
        status = authorization.get("status")
        if status == "AUTHORIZED" and not authorization.get("authorized_at"):
            raise ValueError("authorization {0} is AUTHORIZED but has no authorized_at.".format(auth_reference))
        if status == "REVOKED" and not authorization.get("revoked_at"):
            raise ValueError("authorization {0} is REVOKED but has no revoked_at.".format(auth_reference))

    before_shares = before.get("shares") or {}
    for share_reference, share in shares.items():
        if share_reference in before_shares and before_shares[share_reference] != share:
            raise ValueError(
                "share {0} was edited; an issued authorized-event share is frozen and may never be rewritten.".format(
                    share_reference
                )
            )
        included = share.get("included_events") or []
        excluded = share.get("excluded_events") or []
        if share.get("included_count") != len(included):
            raise ValueError("share {0} included_count does not match its included_events.".format(share_reference))
        if share.get("excluded_count") != len(excluded):
            raise ValueError("share {0} excluded_count does not match its excluded_events.".format(share_reference))
        total = sum((Decimal(str(row.get("amount_usd"))) for row in included), Decimal("0"))
        if Decimal(str(share.get("included_amount_usd"))) != total:
            raise ValueError(
                "share {0} included_amount_usd {1} does not equal the sum of its served amounts {2}.".format(
                    share_reference, share.get("included_amount_usd"), total
                )
            )
        for row in included:
            if row.get("event_reference") not in events:
                raise ValueError(
                    "share {0} serves order {1!r} from event {2!r}, which is absent from the ledger.".format(
                        share_reference, row.get("order_reference"), row.get("event_reference")
                    )
                )

    before_events = before.get("events") or {}
    for reference, event in before_events.items():
        current = events.get(reference)
        if current is None:
            raise ValueError("event {0} was deleted; voided and corrected events stay readable.".format(reference))
        _revision_prefix_preserved(
            event.get("revisions") or [], current.get("revisions") or [], "event {0}".format(reference)
        )
    before_authorizations = before.get("authorizations") or {}
    for reference, authorization in before_authorizations.items():
        current = authorizations.get(reference)
        if current is None:
            raise ValueError(
                "authorization {0} was deleted; earlier consent facts stay readable.".format(reference)
            )
        _revision_prefix_preserved(
            authorization.get("revisions") or [], current.get("revisions") or [], "authorization {0}".format(reference)
        )
        if current.get("status") != authorization.get("status"):
            appended = (current.get("revisions") or [])[len(authorization.get("revisions") or []):]
            if not any(rev.get("new_status") == current.get("status") for rev in appended):
                raise ValueError(
                    "authorization {0} moved from {1} to {2} without an appended consent revision; record the "
                    "authorization, correction or revocation with its instant and method.".format(
                        reference, authorization.get("status"), current.get("status")
                    )
                )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class SalesLedger:
    """Rio Grande Outfitters' sales-and-sharing desk."""

    def __init__(self, config: dict):
        self.config = SalesLedgerConfig(**config)

    # -- clock -------------------------------------------------------------
    def _now(self) -> datetime:
        try:
            moment = _parse_dt(self.config.current_time)
        except (TypeError, ValueError):
            moment = datetime(2026, 7, 20, 15, 0, 0, tzinfo=timezone.utc)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(LOCAL_TZ)

    def _now_text(self) -> str:
        return _format_instant(self._now())

    # -- identifiers -------------------------------------------------------
    @staticmethod
    def _next_reference(prefix: str, collection: Dict[str, object], id_field: str) -> str:
        taken = set(collection.keys())
        for row in collection.values():
            identifier = getattr(row, id_field, None)
            if isinstance(identifier, str):
                taken.add(identifier)
        highest = 0
        for reference in taken:
            if reference.startswith(prefix):
                suffix = reference[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        sequence = highest + 1
        reference = "{0}{1:04d}".format(prefix, sequence)
        while reference in taken:
            sequence += 1
            reference = "{0}{1:04d}".format(prefix, sequence)
        return reference

    def _allocate_event_reference(self, moment: datetime) -> str:
        return self._next_reference(
            "SE-{0}-".format(moment.strftime("%Y%m%d")), self.config.events, "event_reference"
        )

    def _allocate_auth_reference(self, moment: datetime) -> str:
        return self._next_reference(
            "AUTH-{0}-".format(moment.strftime("%Y%m%d")), self.config.authorizations, "authorization_reference"
        )

    def _allocate_share_reference(self, moment: datetime) -> str:
        return self._next_reference(
            "SHARE-{0}-".format(moment.strftime("%Y%m%d")), self.config.shares, "share_reference"
        )

    # -- lookups -----------------------------------------------------------
    def _event(self, event_reference: WireValue) -> Optional[SalesEvent]:
        if not isinstance(event_reference, str):
            return None
        return self.config.events.get(event_reference)

    def _auth_for(self, event: SalesEvent) -> Optional[SharingAuthorization]:
        return self.config.authorizations.get(event.authorization_reference)

    def _posted_holder(self, order_reference: str, exclude_event: Optional[str] = None) -> Optional[SalesEvent]:
        for reference, event in self.config.events.items():
            if reference == exclude_event:
                continue
            if event.status == "POSTED" and event.order_reference == order_reference:
                return event
        return None

    def _standing(self, event: Optional[SalesEvent]) -> str:
        if event is None or event.status == "VOIDED":
            return "EVENT_VOIDED"
        authorization = self._auth_for(event)
        if authorization is None:
            return "AUTHORIZATION_NEVER_RECORDED"
        if authorization.status == "AUTHORIZED":
            return "AUTHORIZED"
        if authorization.status == "REVOKED":
            return "REVOKED"
        return "NOT_RECORDED"

    # -- serializers -------------------------------------------------------
    def _auth_view(self, authorization: Optional[SharingAuthorization]) -> Optional[dict]:
        if authorization is None:
            return None
        return {
            "authorization_reference": authorization.authorization_reference,
            "status": authorization.status,
            "recipient_party_code": authorization.recipient_party_code,
            "purpose_code": authorization.purpose_code,
            "method_code": authorization.method_code,
            "authorized_at": authorization.authorized_at,
            "revoked_at": authorization.revoked_at,
            "revocation_method_code": authorization.revocation_method_code,
            "revocation_reason_code": authorization.revocation_reason_code,
            "revision_number": authorization.revision_number,
            "revisions": [revision.model_dump() for revision in authorization.revisions],
        }

    def _event_view(self, event: SalesEvent) -> dict:
        return {
            "event_reference": event.event_reference,
            "order_reference": event.order_reference,
            "customer_email": event.customer_email,
            "customer_email_normalized": event.customer_email_normalized,
            "event_time": event.event_time,
            "business_date": event.business_date,
            "amount_usd": event.amount_usd,
            "currency": event.currency,
            "sales_channel": event.sales_channel,
            "store_location_code": event.store_location_code,
            "status": event.status,
            "void_reason_code": event.void_reason_code,
            "voided_at": event.voided_at,
            "posted_at": event.posted_at,
            "revision_count": len(event.revisions),
            "revisions": [revision.model_dump() for revision in event.revisions],
            "authorization": self._auth_view(self._auth_for(event)),
        }

    def _share_view(self, share: AuthorizedEventShare) -> dict:
        included: List[dict] = []
        total = Decimal("0")
        for entry in share.included_events:
            total += Decimal(str(entry.amount_usd))
            event = self.config.events.get(entry.event_reference)
            standing = self._standing(event)
            current_order = event.order_reference if event else entry.order_reference
            current_time = event.event_time if event else entry.event_time
            current_amount = event.amount_usd if event else entry.amount_usd
            current_email = event.customer_email if event else entry.customer_email
            diverged = bool(
                standing != "AUTHORIZED"
                or current_order != entry.order_reference
                or current_time != entry.event_time
                or Decimal(str(current_amount)) != Decimal(str(entry.amount_usd))
                or current_email != entry.customer_email
            )
            included.append(
                {
                    "order_reference": entry.order_reference,
                    "event_time": entry.event_time,
                    "amount_usd": entry.amount_usd,
                    "customer_email": entry.customer_email,
                    "current_standing": standing,
                    "current_order_reference": current_order,
                    "current_event_time": current_time,
                    "current_amount_usd": current_amount,
                    "current_customer_email": current_email,
                    "diverged": diverged,
                }
            )
        excluded = [
            {
                "order_reference": entry.order_reference,
                "event_time": entry.event_time,
                "exclusion_code": entry.exclusion_code,
            }
            for entry in share.excluded_events
        ]
        return {
            "share_reference": share.share_reference,
            "requested_email": share.requested_email,
            "requested_email_normalized": share.requested_email_normalized,
            "window_from": share.window_from,
            "window_to": share.window_to,
            "issued_at": share.issued_at,
            "as_of_instant": share.as_of_instant,
            "included_count": len(included),
            "included_amount_usd": float(total),
            "excluded_count": len(excluded),
            "included_events": included,
            "excluded_events": excluded,
        }

    # --- sale posting and correction ---
    @tool
    def record_sale(
        self,
        order_reference: str,
        customer_email: str,
        event_time: str,
        amount_usd: float,
        sales_channel: Literal["IN_STORE", "ONLINE"],
        store_location_code: Literal["RGO-PLAZA", "RGO-SOUTHSIDE"],
    ) -> dict:
        """Post one in-store or online sale as a new sales event in the store's books.

        Args:
            order_reference: Store receipt/order number, 3-40 characters, unique among posted events (a voided holder releases it).
            customer_email: Customer email as keyed; stored trimmed with a lower-case normalized copy used for matching.
            event_time: Sale instant, ISO 8601 with an explicit offset such as 2026-07-20T08:47:00-06:00; never later than the desk clock.
            amount_usd: Sale total in USD, greater than 0, at most two decimal places.
            sales_channel: IN_STORE or ONLINE.
            store_location_code: RGO-PLAZA or RGO-SOUTHSIDE.

        Returns:
            The internal event view (event_reference, order_reference, current values, status, revisions and the
            NOT_RECORDED authorization) used by the correction, void and authorization tools.
        """
        order, err = _order_reference(order_reference)
        if err:
            return err
        email, normalized, err = _email(customer_email)
        if err:
            return err
        moment, err = _instant(event_time, "event_time", "INVALID_EVENT_TIME")
        if err:
            return err
        amount, err = _amount(amount_usd)
        if err:
            return err
        if sales_channel not in REFERENCE_CATALOGS["sales_channel"]:
            return _error(
                "INVALID_SALES_CHANNEL",
                "sales_channel must be IN_STORE or ONLINE.",
                "sales_channel",
            )
        if store_location_code not in REFERENCE_CATALOGS["store_location"]:
            return _error(
                "INVALID_STORE_LOCATION",
                "store_location_code must be RGO-PLAZA or RGO-SOUTHSIDE.",
                "store_location_code",
            )
        now = self._now()
        if moment > now:
            return _error(
                "FUTURE_EVENT_TIME",
                "event_time {0} is later than the desk clock {1}; post the sale when it has happened.".format(
                    _format_instant(moment), _format_instant(now)
                ),
                "event_time",
            )
        if self._posted_holder(order) is not None:
            return _error(
                "DUPLICATE_ORDER_REFERENCE",
                "Order reference is already held by a posted event.",
                "order_reference",
            )

        event_reference = self._allocate_event_reference(now)
        auth_reference = self._allocate_auth_reference(now)
        now_text = _format_instant(now)
        event = SalesEvent(
            event_reference=event_reference,
            order_reference=order,
            customer_email=email,
            customer_email_normalized=normalized,
            event_time=_format_instant(moment),
            business_date=moment.date().isoformat(),
            amount_usd=float(amount),
            currency="USD",
            sales_channel=sales_channel,
            store_location_code=store_location_code,
            status="POSTED",
            void_reason_code=None,
            voided_at=None,
            posted_at=now_text,
            authorization_reference=auth_reference,
            revisions=[],
        )
        authorization = SharingAuthorization(
            authorization_reference=auth_reference,
            event_reference=event_reference,
            status="NOT_RECORDED",
            revision_number=0,
            revisions=[],
        )
        candidate = self.config.model_copy(deep=True)
        candidate.events[event_reference] = event
        candidate.authorizations[auth_reference] = authorization
        self.config = SalesLedgerConfig(**candidate.model_dump())
        return self._event_view(self.config.events[event_reference])

    @tool
    def correct_sale(
        self,
        event_reference: str,
        reason_code: Literal[
            "MISKEYED_EMAIL",
            "MISKEYED_TIME",
            "MISKEYED_AMOUNT",
            "MISKEYED_ORDER_REFERENCE",
            "MISKEYED_LOCATION",
            "OTHER",
        ],
        customer_email: Optional[str] = None,
        event_time: Optional[str] = None,
        amount_usd: Optional[float] = None,
        order_reference: Optional[str] = None,
        store_location_code: Optional[Literal["RGO-PLAZA", "RGO-SOUTHSIDE"]] = None,
    ) -> dict:
        """Correct a mis-keyed field on a posted sale, keeping the prior values in an appended revision.

        Args:
            event_reference: Target event, from search_sales_events, get_sales_event or record_sale.
            reason_code: MISKEYED_EMAIL, MISKEYED_TIME, MISKEYED_AMOUNT, MISKEYED_ORDER_REFERENCE, MISKEYED_LOCATION or OTHER.
            customer_email: Replacement email as keyed; omit to leave unchanged.
            event_time: Replacement sale instant with explicit offset, not later than the desk clock and not later than
                the current sharing authorization's authorized_at; omit to leave unchanged.
            amount_usd: Replacement USD total greater than 0 with at most two decimals; omit to leave unchanged.
            order_reference: Replacement receipt/order number, unique among posted events; omit to leave unchanged.
            store_location_code: RGO-PLAZA or RGO-SOUTHSIDE; omit to leave unchanged.

        Returns:
            The internal event view with the new revision appended; already-issued shares keep the values they served.
            A new event_time later than the current authorized_at is refused (AUTHORIZED_AT_PRECEDES_EVENT) so
            consent never predates the sale it covers.
        """
        event = self._event(event_reference)
        if event is None:
            return _error("EVENT_NOT_FOUND", "No sales event exists with that event_reference.", "event_reference")
        if event.status == "VOIDED":
            return _error(
                "EVENT_VOIDED",
                "Event {0} is voided and cannot be corrected.".format(event.event_reference),
                "event_reference",
            )
        if reason_code not in REFERENCE_CATALOGS["sale_correction_reason"]:
            return _error("INVALID_REASON_CODE", "reason_code is not a known correction reason.", "reason_code")
        if (
            customer_email is None
            and event_time is None
            and amount_usd is None
            and order_reference is None
            and store_location_code is None
        ):
            return _error(
                "NO_CHANGES",
                "Supply at least one of customer_email, event_time, amount_usd, order_reference or store_location_code.",
                None,
            )
        now = self._now()
        prior: Dict[str, Union[str, float]] = {}
        new: Dict[str, Union[str, float]] = {}
        updates: Dict[str, Union[str, float]] = {}
        if customer_email is not None:
            email, normalized, err = _email(customer_email)
            if err:
                return err
            if email != event.customer_email:
                prior["customer_email"] = event.customer_email
                new["customer_email"] = email
                updates["customer_email"] = email
                updates["customer_email_normalized"] = normalized
        if event_time is not None:
            moment, err = _instant(event_time, "event_time", "INVALID_EVENT_TIME")
            if err:
                return err
            if moment > now:
                return _error(
                    "FUTURE_EVENT_TIME",
                    "event_time {0} is later than the desk clock {1}.".format(
                        _format_instant(moment), _format_instant(now)
                    ),
                    "event_time",
                )
            normalized_time = _format_instant(moment)
            if normalized_time != event.event_time:
                authorization = self._auth_for(event)
                if authorization is not None and authorization.authorized_at is not None:
                    authorized_moment = _parse_dt(authorization.authorized_at)
                    if authorized_moment < moment:
                        return _error(
                            "AUTHORIZED_AT_PRECEDES_EVENT",
                            "Moving event_time to {0} would place the sale after the recorded consent at {1}; "
                            "re-record the customer's sharing authorization for the corrected sale time.".format(
                                normalized_time, authorization.authorized_at
                            ),
                            "event_time",
                        )
                prior["event_time"] = event.event_time
                new["event_time"] = normalized_time
                updates["event_time"] = normalized_time
                updates["business_date"] = moment.date().isoformat()
        if amount_usd is not None:
            amount, err = _amount(amount_usd)
            if err:
                return err
            if Decimal(str(event.amount_usd)) != amount:
                prior["amount_usd"] = event.amount_usd
                new["amount_usd"] = float(amount)
                updates["amount_usd"] = float(amount)
        if order_reference is not None:
            order, err = _order_reference(order_reference)
            if err:
                return err
            if order != event.order_reference:
                if self._posted_holder(order, exclude_event=event.event_reference) is not None:
                    return _error(
                        "DUPLICATE_ORDER_REFERENCE",
                        "Order reference is already held by another posted event.",
                        "order_reference",
                    )
                prior["order_reference"] = event.order_reference
                new["order_reference"] = order
                updates["order_reference"] = order
        if store_location_code is not None:
            if store_location_code not in REFERENCE_CATALOGS["store_location"]:
                return _error(
                    "INVALID_STORE_LOCATION",
                    "store_location_code must be RGO-PLAZA or RGO-SOUTHSIDE.",
                    "store_location_code",
                )
            if store_location_code != event.store_location_code:
                prior["store_location_code"] = event.store_location_code
                new["store_location_code"] = store_location_code
                updates["store_location_code"] = store_location_code
        if not updates:
            return _error(
                "NO_CHANGES",
                "Every supplied value already matches the event; nothing was corrected.",
                None,
            )
        candidate = self.config.model_copy(deep=True)
        target = candidate.events[event.event_reference]
        revision = SaleRevision(
            revision_number=len(target.revisions) + 1,
            corrected_at=_format_instant(now),
            reason_code=reason_code,
            prior_values=prior,
            new_values=new,
        )
        for key, value in updates.items():
            setattr(target, key, value)
        target.revisions.append(revision)
        self.config = SalesLedgerConfig(**candidate.model_dump())
        return self._event_view(self.config.events[event.event_reference])

    @tool
    def void_sale(
        self,
        event_reference: str,
        reason_code: Literal["DUPLICATE_ENTRY", "MISKEYED_EVENT", "OTHER"],
    ) -> dict:
        """Void a double-entered or unusable sale so it is never served again while its history stays readable.

        Args:
            event_reference: Event to void, from search_sales_events or get_sales_event.
            reason_code: DUPLICATE_ENTRY, MISKEYED_EVENT or OTHER.

        Returns:
            The internal event view with status VOIDED, void_reason_code, voided_at and the released order reference;
            earlier shares stay readable and report current_standing EVENT_VOIDED.
        """
        event = self._event(event_reference)
        if event is None:
            return _error("EVENT_NOT_FOUND", "No sales event exists with that event_reference.", "event_reference")
        if event.status == "VOIDED":
            return _error("EVENT_ALREADY_VOIDED", "Event is already voided.", "event_reference")
        if reason_code not in REFERENCE_CATALOGS["void_reason"]:
            return _error("INVALID_REASON_CODE", "reason_code is not a known void reason.", "reason_code")
        now_text = self._now_text()
        candidate = self.config.model_copy(deep=True)
        target = candidate.events[event.event_reference]
        target.status = "VOIDED"
        target.void_reason_code = reason_code
        target.voided_at = now_text
        self.config = SalesLedgerConfig(**candidate.model_dump())
        return self._event_view(self.config.events[event.event_reference])

    @tool
    def get_sales_event(self, event_reference: str) -> dict:
        """Read one sale with its current values, correction chain, void standing and authorization standing.

        Args:
            event_reference: Event identifier such as SE-20260720-0001, from search_sales_events or record_sale.

        Returns:
            The internal store-side event view including every revision and the current authorization; this is not
            the served share and never carries campaign, channel or conversion values.
        """
        event = self._event(event_reference)
        if event is None:
            return _error("EVENT_NOT_FOUND", "No sales event exists with that event_reference.", "event_reference")
        return self._event_view(event)

    @tool
    def search_sales_events(
        self,
        customer_email: Optional[str] = None,
        order_reference: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Find sales events by customer email, order reference or America/Denver business-date window.

        Args:
            customer_email: Email to match on the trimmed lower-case form; optional.
            order_reference: Exact store receipt/order number; optional.
            date_from: Inclusive America/Denver business date, YYYY-MM-DD; optional.
            date_to: Inclusive America/Denver business date, YYYY-MM-DD; optional.
            limit: Maximum rows to return, 1-100; defaults to 25.
            offset: Rows to skip for paging, 0 or greater; defaults to 0.

        Returns:
            rows (current values, status, void reason, revision_count, authorization_status) with total, limit, offset
            and the echoed filters; each row's event_reference feeds the authorization and void tools.
        """
        normalized: Optional[str] = None
        if customer_email is not None:
            _, normalized, err = _email(customer_email)
            if err:
                return err
        if order_reference is not None:
            if not isinstance(order_reference, str):
                return _error(
                    "INVALID_ORDER_REFERENCE",
                    "order_reference must be the store receipt/order number string.",
                    "order_reference",
                )
        start = end = None
        if date_from is not None:
            start, err = _calendar_date(date_from, "date_from")
            if err:
                return err
        if date_to is not None:
            end, err = _calendar_date(date_to, "date_to")
            if err:
                return err
        if start is not None and end is not None and start > end:
            return _error("INVALID_DATE_RANGE", "date_from must not be later than date_to.", "date_from")
        if normalized is None and order_reference is None and start is None and end is None:
            return _error(
                "NO_SEARCH_CRITERIA",
                "Supply at least one of customer_email, order_reference, date_from or date_to.",
                None,
            )
        page_limit = 25 if limit is None else limit
        page_offset = 0 if offset is None else offset
        page_limit, err = _page_int(page_limit, "limit", 1, 100)
        if err:
            return err
        page_offset, err = _page_int(page_offset, "offset", 0, None)
        if err:
            return err

        matched: List[SalesEvent] = []
        for event in self.config.events.values():
            if normalized is not None and event.customer_email_normalized != normalized:
                continue
            if order_reference is not None and event.order_reference != order_reference:
                continue
            business_date = event.business_date
            if start is not None and business_date < start.isoformat():
                continue
            if end is not None and business_date > end.isoformat():
                continue
            matched.append(event)
        matched.sort(key=lambda item: (item.business_date, item.event_time, item.event_reference), reverse=True)
        total = len(matched)
        window = matched[page_offset: page_offset + page_limit]
        rows = []
        for event in window:
            authorization = self._auth_for(event)
            rows.append(
                {
                    "event_reference": event.event_reference,
                    "order_reference": event.order_reference,
                    "customer_email": event.customer_email,
                    "customer_email_normalized": event.customer_email_normalized,
                    "event_time": event.event_time,
                    "business_date": event.business_date,
                    "amount_usd": event.amount_usd,
                    "currency": event.currency,
                    "sales_channel": event.sales_channel,
                    "store_location_code": event.store_location_code,
                    "status": event.status,
                    "void_reason_code": event.void_reason_code,
                    "voided_at": event.voided_at,
                    "posted_at": event.posted_at,
                    "revision_count": len(event.revisions),
                    "authorization_reference": event.authorization_reference,
                    "authorization_status": authorization.status if authorization else "NOT_RECORDED",
                }
            )
        return {
            "rows": rows,
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
            "filters": {
                "customer_email": customer_email if customer_email is not None else None,
                "order_reference": order_reference,
                "date_from": start.isoformat() if start else None,
                "date_to": end.isoformat() if end else None,
            },
        }

    # --- sharing authorization ---
    def _check_authorized_at(
        self, value: WireValue, event: SalesEvent, authorization: SharingAuthorization
    ) -> Tuple[Optional[str], Optional[dict]]:
        moment, err = _instant(value, "authorized_at", "INVALID_AUTHORIZED_AT")
        if err:
            return None, err
        event_moment = _parse_dt(event.event_time)
        now = self._now()
        if moment < event_moment:
            return None, _error(
                "INVALID_AUTHORIZED_AT",
                "authorized_at {0} precedes the sale's event_time {1}.".format(
                    _format_instant(moment), event.event_time
                ),
                "authorized_at",
            )
        if moment > now:
            return None, _error(
                "INVALID_AUTHORIZED_AT",
                "authorized_at {0} is later than the desk clock {1}.".format(
                    _format_instant(moment), _format_instant(now)
                ),
                "authorized_at",
            )
        if authorization.revoked_at is not None:
            revoked_moment = _parse_dt(authorization.revoked_at)
            if moment < revoked_moment:
                return None, _error(
                    "INVALID_AUTHORIZED_AT",
                    "authorized_at {0} precedes the prior revocation at {1}; a re-authorization must be at or after it.".format(
                        _format_instant(moment), authorization.revoked_at
                    ),
                    "authorized_at",
                )
        return _format_instant(moment), None

    @tool
    def record_sharing_authorization(
        self,
        event_reference: str,
        method_code: Literal[
            "IN_STORE_WRITTEN",
            "IN_STORE_VERBAL_WITNESSED",
            "EMAIL_CONFIRMATION",
            "RECEIPT_CONSENT_CODE",
        ],
        authorized_at: str,
    ) -> dict:
        """Record the customer's authorization to share one exact posted sale with Camino Media.

        Args:
            event_reference: The exact event the customer authorized, from search_sales_events.
            method_code: IN_STORE_WRITTEN, IN_STORE_VERBAL_WITNESSED, EMAIL_CONFIRMATION or RECEIPT_CONSENT_CODE.
            authorized_at: Instant consent was given, ISO 8601 with offset; at or after the sale's event_time and the
                prior revocation (if any), never later than the desk clock.

        Returns:
            The internal event view whose authorization is now AUTHORIZED for CAMINO_MEDIA / CAMPAIGN_MEASUREMENT,
            making the sale servable to the agency's tracking specialist.
        """
        event = self._event(event_reference)
        if event is None:
            return _error("EVENT_NOT_FOUND", "No sales event exists with that event_reference.", "event_reference")
        if event.status == "VOIDED":
            return _error(
                "EVENT_VOIDED",
                "Event {0} is voided and cannot be authorized for sharing.".format(event.event_reference),
                "event_reference",
            )
        authorization = self._auth_for(event)
        if authorization is None:
            return _error(
                "AUTHORIZATION_NOT_RECORDED",
                "Event {0} has no authorization record to update.".format(event.event_reference),
                "event_reference",
            )
        if authorization.status == "AUTHORIZED":
            return _error(
                "AUTHORIZATION_ALREADY_ACTIVE",
                "Event {0} already has an active authorization; use correct_sharing_authorization to fix it.".format(
                    event.event_reference
                ),
                "event_reference",
            )
        if method_code not in REFERENCE_CATALOGS["authorization_method"]:
            return _error("INVALID_METHOD_CODE", "method_code is not a known authorization method.", "method_code")
        authorized_text, err = self._check_authorized_at(authorized_at, event, authorization)
        if err:
            return err

        now_text = self._now_text()
        prior_status = authorization.status
        action = "REAUTHORIZE" if prior_status == "REVOKED" else "AUTHORIZE"
        prior_values: Dict[str, Union[str, float]] = {"status": prior_status}
        new_values: Dict[str, Union[str, float]] = {
            "status": "AUTHORIZED",
            "recipient_party_code": "CAMINO_MEDIA",
            "purpose_code": "CAMPAIGN_MEASUREMENT",
            "method_code": method_code,
            "authorized_at": authorized_text,
        }
        candidate = self.config.model_copy(deep=True)
        target = candidate.authorizations[authorization.authorization_reference]
        target.status = "AUTHORIZED"
        target.recipient_party_code = "CAMINO_MEDIA"
        target.purpose_code = "CAMPAIGN_MEASUREMENT"
        target.method_code = method_code
        target.authorized_at = authorized_text
        target.revoked_at = None
        target.revocation_method_code = None
        target.revocation_reason_code = None
        target.revision_number = len(target.revisions) + 1
        target.revisions.append(
            AuthorizationRevision(
                revision_number=target.revision_number,
                recorded_at=now_text,
                action=action,
                reason_code=None,
                prior_status=prior_status,
                new_status="AUTHORIZED",
                prior_values=prior_values,
                new_values=new_values,
            )
        )
        self.config = SalesLedgerConfig(**candidate.model_dump())
        return self._event_view(self.config.events[event.event_reference])

    @tool
    def correct_sharing_authorization(
        self,
        event_reference: str,
        reason_code: Literal["AUTHORIZATION_RECORDED_IN_ERROR", "WRONG_METHOD", "WRONG_TIME", "OTHER"],
        method_code: Optional[
            Literal[
                "IN_STORE_WRITTEN",
                "IN_STORE_VERBAL_WITNESSED",
                "EMAIL_CONFIRMATION",
                "RECEIPT_CONSENT_CODE",
            ]
        ] = None,
        authorized_at: Optional[str] = None,
    ) -> dict:
        """Supersede an active authorization recorded with the wrong method or instant, keeping prior facts readable.

        Args:
            event_reference: Event whose authorization is being corrected.
            reason_code: AUTHORIZATION_RECORDED_IN_ERROR, WRONG_METHOD, WRONG_TIME or OTHER.
            method_code: Replacement method (IN_STORE_WRITTEN, IN_STORE_VERBAL_WITNESSED, EMAIL_CONFIRMATION or
                RECEIPT_CONSENT_CODE); omit to leave unchanged.
            authorized_at: Replacement consent instant with explicit offset; omit to leave unchanged.

        Returns:
            The internal event view whose authorization keeps the same reference with an appended CORRECT revision;
            already-issued shares are untouched.
        """
        event = self._event(event_reference)
        if event is None:
            return _error("EVENT_NOT_FOUND", "No sales event exists with that event_reference.", "event_reference")
        if event.status == "VOIDED":
            return _error(
                "EVENT_VOIDED",
                "Event {0} is voided and cannot be authorized.".format(event.event_reference),
                "event_reference",
            )
        authorization = self._auth_for(event)
        if authorization is None:
            return _error(
                "AUTHORIZATION_NOT_RECORDED",
                "Event {0} has no authorization record to correct.".format(event.event_reference),
                "event_reference",
            )
        if authorization.status == "NOT_RECORDED":
            return _error(
                "AUTHORIZATION_NOT_RECORDED",
                "Event {0} has no authorization to correct; use record_sharing_authorization.".format(
                    event.event_reference
                ),
                "event_reference",
            )
        if authorization.status == "REVOKED":
            return _error(
                "AUTHORIZATION_REVOKED",
                "Event {0} is revoked; record a fresh authorization instead of correcting the old one.".format(
                    event.event_reference
                ),
                "event_reference",
            )
        if reason_code not in REFERENCE_CATALOGS["authorization_correction_reason"]:
            return _error("INVALID_REASON_CODE", "reason_code is not a known correction reason.", "reason_code")
        if method_code is None and authorized_at is None:
            return _error(
                "NO_CHANGES",
                "Supply method_code and/or authorized_at to correct.",
                None,
            )
        prior_values: Dict[str, Union[str, float]] = {}
        new_values: Dict[str, Union[str, float]] = {}
        new_method = authorization.method_code
        new_authorized_at = authorization.authorized_at
        if method_code is not None:
            if method_code not in REFERENCE_CATALOGS["authorization_method"]:
                return _error("INVALID_METHOD_CODE", "method_code is not a known authorization method.", "method_code")
            if method_code != authorization.method_code:
                prior_values["method_code"] = authorization.method_code or ""
                new_values["method_code"] = method_code
                new_method = method_code
        if authorized_at is not None:
            authorized_text, err = self._check_authorized_at(authorized_at, event, authorization)
            if err:
                return err
            if authorized_text != authorization.authorized_at:
                prior_values["authorized_at"] = authorization.authorized_at or ""
                new_values["authorized_at"] = authorized_text
                new_authorized_at = authorized_text
        if not new_values:
            return _error(
                "NO_CHANGES",
                "Every supplied authorization value already matches the record; nothing was corrected.",
                None,
            )
        now_text = self._now_text()
        candidate = self.config.model_copy(deep=True)
        target = candidate.authorizations[authorization.authorization_reference]
        target.method_code = new_method
        target.authorized_at = new_authorized_at
        target.revision_number = len(target.revisions) + 1
        target.revisions.append(
            AuthorizationRevision(
                revision_number=target.revision_number,
                recorded_at=now_text,
                action="CORRECT",
                reason_code=reason_code,
                prior_status="AUTHORIZED",
                new_status="AUTHORIZED",
                prior_values=prior_values,
                new_values=new_values,
            )
        )
        self.config = SalesLedgerConfig(**candidate.model_dump())
        return self._event_view(self.config.events[event.event_reference])

    @tool
    def revoke_sharing_authorization(
        self,
        event_reference: str,
        revoked_at: str,
        revocation_method_code: Literal["AT_COUNTER", "BY_EMAIL", "BY_PHONE", "WRITTEN_REQUEST"],
        revocation_reason_code: Literal[
            "NO_LONGER_WANTS_SHARING",
            "PRIVACY_CONCERN",
            "AUTHORIZATION_RECORDED_IN_ERROR",
            "OTHER",
        ],
    ) -> dict:
        """Record the customer's withdrawal of sharing consent for one exact sale.

        Args:
            event_reference: Event whose live authorization the customer withdraws.
            revoked_at: Instant of withdrawal, ISO 8601 with offset; at or after the current authorized_at and never
                later than the desk clock.
            revocation_method_code: AT_COUNTER, BY_EMAIL, BY_PHONE or WRITTEN_REQUEST.
            revocation_reason_code: NO_LONGER_WANTS_SHARING, PRIVACY_CONCERN, AUTHORIZATION_RECORDED_IN_ERROR or OTHER.

        Returns:
            The internal event view whose authorization is now REVOKED; the sale leaves later authorized reads while
            issued shares stay readable and report the revocation.
        """
        event = self._event(event_reference)
        if event is None:
            return _error("EVENT_NOT_FOUND", "No sales event exists with that event_reference.", "event_reference")
        authorization = self._auth_for(event)
        if authorization is None or authorization.status == "NOT_RECORDED":
            return _error(
                "AUTHORIZATION_NOT_RECORDED",
                "Event {0} has no live authorization to revoke.".format(event.event_reference),
                "event_reference",
            )
        if authorization.status == "REVOKED":
            return _error(
                "AUTHORIZATION_ALREADY_REVOKED",
                "Event {0} authorization is already revoked.".format(event.event_reference),
                "event_reference",
            )
        if revocation_method_code not in REFERENCE_CATALOGS["revocation_method"]:
            return _error(
                "INVALID_REVOCATION_METHOD",
                "revocation_method_code is not a known revocation method.",
                "revocation_method_code",
            )
        if revocation_reason_code not in REFERENCE_CATALOGS["revocation_reason"]:
            return _error(
                "INVALID_REVOCATION_REASON",
                "revocation_reason_code is not a known revocation reason.",
                "revocation_reason_code",
            )
        moment, err = _instant(revoked_at, "revoked_at", "INVALID_REVOKED_AT")
        if err:
            return err
        now = self._now()
        if moment > now:
            return _error(
                "INVALID_REVOKED_AT",
                "revoked_at {0} is later than the desk clock {1}.".format(_format_instant(moment), _format_instant(now)),
                "revoked_at",
            )
        if authorization.authorized_at is not None and moment < _parse_dt(authorization.authorized_at):
            return _error(
                "INVALID_REVOKED_AT",
                "revoked_at {0} precedes the current authorized_at {1}.".format(
                    _format_instant(moment), authorization.authorized_at
                ),
                "revoked_at",
            )
        revoked_text = _format_instant(moment)
        now_text = _format_instant(now)
        candidate = self.config.model_copy(deep=True)
        target = candidate.authorizations[authorization.authorization_reference]
        target.status = "REVOKED"
        target.revoked_at = revoked_text
        target.revocation_method_code = revocation_method_code
        target.revocation_reason_code = revocation_reason_code
        target.revision_number = len(target.revisions) + 1
        target.revisions.append(
            AuthorizationRevision(
                revision_number=target.revision_number,
                recorded_at=now_text,
                action="REVOKE",
                reason_code=revocation_reason_code,
                prior_status="AUTHORIZED",
                new_status="REVOKED",
                prior_values={"status": "AUTHORIZED", "authorized_at": authorization.authorized_at or ""},
                new_values={
                    "status": "REVOKED",
                    "revoked_at": revoked_text,
                    "revocation_method_code": revocation_method_code,
                    "revocation_reason_code": revocation_reason_code,
                },
            )
        )
        self.config = SalesLedgerConfig(**candidate.model_dump())
        return self._event_view(self.config.events[event.event_reference])

    # --- boundary read ---
    @tool
    def serve_authorized_events(
        self,
        customer_email: str,
        window_from: Optional[str] = None,
        window_to: Optional[str] = None,
    ) -> dict:
        """Issue the numbered, minimal authorized-event read for one customer email.

        Args:
            customer_email: Email the agency is matching on; compared on its trimmed lower-case form, no fuzzy matching.
            window_from: Optional inclusive lower bound on event_time, ISO 8601 with offset, e.g. 2026-06-20T00:00:00-06:00.
            window_to: Optional inclusive upper bound on event_time, ISO 8601 with offset.

        Returns:
            The issued share: share_reference, frozen included_events (order_reference, event_time, amount_usd,
            customer_email only) with included_count and included_amount_usd, plus excluded_events with exclusion codes.
        """
        email, normalized, err = _email(customer_email)
        if err:
            return err
        from_moment = to_moment = None
        if window_from is not None:
            from_moment, err = _instant(window_from, "window_from", "INVALID_WINDOW")
            if err:
                return err
        if window_to is not None:
            to_moment, err = _instant(window_to, "window_to", "INVALID_WINDOW")
            if err:
                return err
        if from_moment is not None and to_moment is not None and from_moment > to_moment:
            return _error("INVALID_WINDOW", "window_from must not be later than window_to.", "window_from")

        now = self._now()
        now_text = _format_instant(now)
        included: List[ShareIncludedEvent] = []
        excluded: List[ShareExcludedEvent] = []
        candidates = [
            event
            for event in self.config.events.values()
            if event.customer_email_normalized == normalized
        ]
        candidates.sort(key=lambda item: (item.event_time, item.event_reference))
        for event in candidates:
            if event.status == "VOIDED":
                excluded.append(
                    ShareExcludedEvent(
                        event_reference=event.event_reference,
                        order_reference=event.order_reference,
                        event_time=event.event_time,
                        exclusion_code="EVENT_VOIDED",
                    )
                )
                continue
            authorization = self._auth_for(event)
            if authorization is None or authorization.status == "NOT_RECORDED":
                excluded.append(
                    ShareExcludedEvent(
                        event_reference=event.event_reference,
                        order_reference=event.order_reference,
                        event_time=event.event_time,
                        exclusion_code="AUTHORIZATION_NEVER_RECORDED",
                    )
                )
                continue
            if authorization.status == "REVOKED":
                excluded.append(
                    ShareExcludedEvent(
                        event_reference=event.event_reference,
                        order_reference=event.order_reference,
                        event_time=event.event_time,
                        exclusion_code="AUTHORIZATION_REVOKED",
                    )
                )
                continue
            event_moment = _parse_dt(event.event_time)
            if from_moment is not None and event_moment < from_moment:
                excluded.append(
                    ShareExcludedEvent(
                        event_reference=event.event_reference,
                        order_reference=event.order_reference,
                        event_time=event.event_time,
                        exclusion_code="OUTSIDE_WINDOW",
                    )
                )
                continue
            if to_moment is not None and event_moment > to_moment:
                excluded.append(
                    ShareExcludedEvent(
                        event_reference=event.event_reference,
                        order_reference=event.order_reference,
                        event_time=event.event_time,
                        exclusion_code="OUTSIDE_WINDOW",
                    )
                )
                continue
            included.append(
                ShareIncludedEvent(
                    event_reference=event.event_reference,
                    order_reference=event.order_reference,
                    event_time=event.event_time,
                    amount_usd=event.amount_usd,
                    customer_email=event.customer_email,
                )
            )
        total = sum((Decimal(str(row.amount_usd)) for row in included), Decimal("0"))
        share = AuthorizedEventShare(
            share_reference=self._allocate_share_reference(now),
            requested_email=email,
            requested_email_normalized=normalized,
            window_from=_format_instant(from_moment) if from_moment is not None else None,
            window_to=_format_instant(to_moment) if to_moment is not None else None,
            issued_at=now_text,
            as_of_instant=now_text,
            included_events=included,
            excluded_events=excluded,
            included_count=len(included),
            included_amount_usd=float(total),
            excluded_count=len(excluded),
        )
        candidate = self.config.model_copy(deep=True)
        candidate.shares[share.share_reference] = share
        self.config = SalesLedgerConfig(**candidate.model_dump())
        return self._share_view(self.config.shares[share.share_reference])

    @tool
    def get_authorized_share(self, share_reference: str) -> dict:
        """Read back an issued share with its frozen contents and each included event's current standing.

        Args:
            share_reference: Share identifier such as SHARE-20260720-0001, from serve_authorized_events or
                list_authorized_shares.

        Returns:
            The share exactly as issued plus, per included event, current_standing (AUTHORIZED, REVOKED or
            EVENT_VOIDED), the current order reference, event time, amount, email and a diverged flag.
        """
        if not isinstance(share_reference, str):
            return _error("SHARE_NOT_FOUND", "No issued share exists with that share_reference.", "share_reference")
        share = self.config.shares.get(share_reference)
        if share is None:
            return _error("SHARE_NOT_FOUND", "No issued share exists with that share_reference.", "share_reference")
        return self._share_view(share)

    @tool
    def list_authorized_shares(
        self,
        customer_email: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List issued authorized-event shares by customer email or America/Denver issue date.

        Args:
            customer_email: Email to match on the normalized requested email; optional.
            date_from: Inclusive America/Denver issue date, YYYY-MM-DD; optional.
            date_to: Inclusive America/Denver issue date, YYYY-MM-DD; optional.
            limit: Maximum rows, 1-100; defaults to 25.
            offset: Rows to skip, 0 or greater; defaults to 0.

        Returns:
            rows (share_reference, requested_email, issued_at, included_count, included_amount_usd, excluded_count,
            has_divergence) newest first, with total, limit and offset; share_reference feeds get_authorized_share.
        """
        normalized: Optional[str] = None
        if customer_email is not None:
            _, normalized, err = _email(customer_email)
            if err:
                return err
        start = end = None
        if date_from is not None:
            start, err = _calendar_date(date_from, "date_from")
            if err:
                return err
        if date_to is not None:
            end, err = _calendar_date(date_to, "date_to")
            if err:
                return err
        if start is not None and end is not None and start > end:
            return _error("INVALID_DATE_RANGE", "date_from must not be later than date_to.", "date_from")
        page_limit = 25 if limit is None else limit
        page_offset = 0 if offset is None else offset
        page_limit, err = _page_int(page_limit, "limit", 1, 100)
        if err:
            return err
        page_offset, err = _page_int(page_offset, "offset", 0, None)
        if err:
            return err

        matched: List[AuthorizedEventShare] = []
        for share in self.config.shares.values():
            if normalized is not None and share.requested_email_normalized != normalized:
                continue
            issue_date = _parse_dt(share.issued_at).date().isoformat()
            if start is not None and issue_date < start.isoformat():
                continue
            if end is not None and issue_date > end.isoformat():
                continue
            matched.append(share)
        matched.sort(key=lambda item: (item.issued_at, item.share_reference), reverse=True)
        total = len(matched)
        window = matched[page_offset: page_offset + page_limit]
        rows = []
        for share in window:
            view = self._share_view(share)
            rows.append(
                {
                    "share_reference": share.share_reference,
                    "requested_email": share.requested_email,
                    "issued_at": share.issued_at,
                    "included_count": view["included_count"],
                    "included_amount_usd": view["included_amount_usd"],
                    "excluded_count": view["excluded_count"],
                    "has_divergence": any(row["diverged"] for row in view["included_events"]),
                }
            )
        return {"rows": rows, "total": total, "limit": page_limit, "offset": page_offset}

    @tool
    def get_reference_data(self, catalog: Optional[str] = None) -> dict:
        """Serve the closed code vocabularies used for posting sales, recording consent and reading exclusions.

        Args:
            catalog: Optional catalog name such as authorization_method, event_status or share_exclusion_reason;
                omit to return every catalog.

        Returns:
            catalogs mapping each requested catalog name to its ordered code list.
        """
        if catalog is None:
            return {"catalogs": {name: list(codes) for name, codes in REFERENCE_CATALOGS.items()}}
        if not isinstance(catalog, str) or catalog not in REFERENCE_CATALOGS:
            return _error(
                "UNKNOWN_CATALOG",
                "Unknown catalog name; available catalogs: {0}.".format(", ".join(REFERENCE_CATALOGS)),
                "catalog",
            )
        return {"catalogs": {catalog: list(REFERENCE_CATALOGS[catalog])}}


TOOL_CLASS = SalesLedger
