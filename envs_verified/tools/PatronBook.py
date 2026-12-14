"""PatronBook: the Wickham Theater's patron services household record.

Households, versioned contact destinations, per-channel marketing consent,
patron opt-outs, staff do-not-contact flags, season subscriptions and exchange
entitlements, with the contactability audience read CampaignDesk cites and the
exchange entitlement read TicketWindow relies on.
"""

from __future__ import annotations

from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------
# Reference data
# --------------------------------------------------------------------------

CHANNEL_CODES = ["EMAIL", "SMS", "PHONE", "POST"]
CAMPAIGN_CHANNELS = ["EMAIL", "SMS"]

CHANNEL_CATALOG: List[Dict[str, str]] = [
    {
        "channel_code": "EMAIL",
        "campaign_channel": "YES",
        "destination_format": "RFC 5322 mailbox address",
    },
    {
        "channel_code": "SMS",
        "campaign_channel": "YES",
        "destination_format": "E.164 mobile number, e.g. +12035550123",
    },
    {
        "channel_code": "PHONE",
        "campaign_channel": "NO",
        "destination_format": "E.164 or US 10-digit voice number",
    },
    {
        "channel_code": "POST",
        "campaign_channel": "NO",
        "destination_format": "Postal block: line1, line2, city, state, postal_code, country",
    },
]

CONSENT_STATUSES = ["GRANTED", "DECLINED", "WITHDRAWN", "CORRECTED"]
CONSENT_SOURCES = [
    "WEB_FORM",
    "BOX_OFFICE",
    "PHONE_REQUEST",
    "PAPER_FORM",
    "SUBSCRIPTION_RENEWAL",
    "IMPORT",
]

OPT_OUT_REASONS = ["PATRON_REQUEST", "UNSUBSCRIBE_LINK", "COMPLAINT", "WRONG_HOUSEHOLD"]
DNC_REASONS = ["DECEASED", "COMPLAINT", "LEGAL_HOLD", "DUPLICATE_RECORD", "STAFF_REQUEST"]
AUTHORITY_REQUIRED_DNC = ["DECEASED", "LEGAL_HOLD"]

PACKAGE_CODES = ["FULL_SEASON_6PLAY", "MAINSTAGE_4PLAY", "STUDIO_3PLAY", "FLEX_PASS"]

TIER_CATALOG: List[Dict[str, str]] = [
    {"tier_code": "BENEFACTOR", "exchange_benefit": "FREE_UNLIMITED_EXCHANGE"},
    {"tier_code": "PREMIUM", "exchange_benefit": "FREE_UNLIMITED_EXCHANGE"},
    {"tier_code": "STANDARD", "exchange_benefit": "FREE_UNLIMITED_EXCHANGE"},
    {"tier_code": "BASIC", "exchange_benefit": "FEE_APPLIES_EXCHANGE"},
]

ENTITLEMENT_CODES = ["FREE_UNLIMITED_EXCHANGE", "FEE_APPLIES_EXCHANGE", "REFUND_ONLY"]
BASIS_TYPES = ["SUBSCRIPTION", "SINGLE_TICKET_POLICY"]

SEASON_CODE = "2026_SUMMER_FALL"
SEASON_START = "2026-07-24"
SEASON_END = "2026-11-15"
TIME_ZONE = "America/New_York"

HOUSEHOLD_STATUSES = ["ACTIVE", "INACTIVE", "CLOSED", "MERGED"]
STANDING_VALUES = ["SUBSCRIBER_ACTIVE", "SUBSCRIBER_LAPSED", "NON_SUBSCRIBER"]
RESTRICTION_TYPES = ["OPT_OUT", "DO_NOT_CONTACT"]
CONTACT_PURPOSES = ["MARKETING", "SERVICE"]

SUPPRESSION_PRECEDENCE = [
    "HOUSEHOLD_INACTIVE",
    "HOUSEHOLD_MERGED",
    "DO_NOT_CONTACT",
    "OPT_OUT",
    "CONSENT_NOT_GRANTED",
    "CONSENT_WITHDRAWN",
    "CONSENT_DECLINED",
    "MISSING_DESTINATION",
]

TIER_BENEFIT = {row["tier_code"]: row["exchange_benefit"] for row in TIER_CATALOG}

AUTHORING_POLICY = {
    "seed": [
        "/households",
        "/contact_channels",
        "/consent_versions",
        "/restrictions",
        "/subscriptions",
        "/entitlements",
        "/events",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/household_seq",
        "/contact_channel_seq",
        "/consent_seq",
        "/restriction_seq",
        "/subscription_seq",
        "/entitlement_seq",
        "/event_seq",
    ],
    "collections": {
        "/households": {
            "key": "household_reference",
            "counter": "/household_seq",
            "counter_prefix": "HH-",
            "counter_offset": 0,
        },
        "/contact_channels": {
            "key": "channel_version_id",
            "counter": "/contact_channel_seq",
            "counter_prefix": "CHV-",
            "counter_offset": 0,
        },
        "/consent_versions": {
            "key": "consent_version_id",
            "counter": "/consent_seq",
            "counter_prefix": "CV-",
            "counter_offset": 0,
        },
        "/restrictions": {
            "key": "restriction_id",
            "counter": "/restriction_seq",
            "counter_prefix": "RS-",
            "counter_offset": 0,
        },
        "/subscriptions": {
            "key": "subscription_version_id",
            "counter": "/subscription_seq",
            "counter_prefix": "SV-",
            "counter_offset": 0,
        },
        "/entitlements": {
            "key": "entitlement_version_id",
            "counter": "/entitlement_seq",
            "counter_prefix": "EV-",
            "counter_offset": 0,
        },
        "/events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "HE-",
            "counter_offset": 0,
        },
    },
}


# --------------------------------------------------------------------------
# Records
# --------------------------------------------------------------------------


class Household(BaseModel):
    household_reference: str = Field(description="PatronBook-issued stable household reference.")
    display_name: str
    primary_contact_name: str
    line1: str
    line2: Optional[str] = None
    city: str
    state: str = "CT"
    postal_code: str
    country: str = "USA"
    household_status: Literal["ACTIVE", "INACTIVE", "CLOSED", "MERGED"] = "ACTIVE"
    merged_into_household_reference: Optional[str] = None
    record_version: int = 1
    created_at: str
    updated_at: str
    notes: Optional[str] = None


class HouseholdContactChannel(BaseModel):
    channel_version_id: str
    household_reference: str
    channel_code: Literal["EMAIL", "SMS", "PHONE", "POST"]
    recipient_name: str
    destination: str
    is_primary: bool = False
    status: Literal["ACTIVE", "RETIRED"] = "ACTIVE"
    channel_version: int = 1
    supersedes_channel_version: Optional[str] = None
    recorded_at: str
    note: Optional[str] = None


class MarketingConsentVersion(BaseModel):
    consent_version_id: str
    household_reference: str
    channel_code: Literal["EMAIL", "SMS", "PHONE", "POST"]
    version: int
    consent_status: Literal["GRANTED", "DECLINED", "WITHDRAWN", "CORRECTED"]
    consent_source: Optional[str] = None
    evidence_reference: Optional[str] = None
    consent_text_version: Optional[str] = None
    effective_at: str
    recorded_at: str
    recorded_by: str
    supersedes_version_id: Optional[str] = None
    superseded_by_version_id: Optional[str] = None
    correction_of_version_id: Optional[str] = None
    reason_code: Optional[str] = None
    note: Optional[str] = None


class ContactRestriction(BaseModel):
    restriction_id: str
    household_reference: str
    restriction_type: Literal["OPT_OUT", "DO_NOT_CONTACT"]
    scope: Literal["ALL_CHANNELS", "EMAIL", "SMS", "PHONE", "POST"]
    reason_code: str
    source: str
    evidence_reference: Optional[str] = None
    stated_at: Optional[str] = None
    effective_from: str
    status: Literal["ACTIVE", "WITHDRAWN", "VOID"] = "ACTIVE"
    withdrawn_at: Optional[str] = None
    withdrawal_evidence_reference: Optional[str] = None
    recorded_by: str
    note: Optional[str] = None


class SubscriptionVersion(BaseModel):
    subscription_version_id: str
    subscription_reference: str
    household_reference: str
    version: int
    season_code: str = SEASON_CODE
    package_code: str
    tier_code: str
    status: Literal["ACTIVE", "LAPSED", "CANCELLED", "ENDED"]
    started_on: str
    ends_on: str
    ticket_quantity: int
    renewal_of_subscription_reference: Optional[str] = None
    effective_from: str
    supersedes_version_id: Optional[str] = None
    reason_code: Optional[str] = None
    recorded_at: str


class ExchangeEntitlementVersion(BaseModel):
    entitlement_version_id: str
    entitlement_reference: str
    household_reference: str
    version: int
    entitlement_code: Literal["FREE_UNLIMITED_EXCHANGE", "FEE_APPLIES_EXCHANGE", "REFUND_ONLY"]
    exchange_fee_applies: bool
    basis_type: Literal["SUBSCRIPTION", "SINGLE_TICKET_POLICY"]
    basis_subscription_reference: Optional[str] = None
    effective_from: str
    status: Literal["CURRENT", "SUPERSEDED", "CORRECTED", "PENDING"] = "CURRENT"
    supersedes_version_id: Optional[str] = None
    reason_code: Optional[str] = None
    recorded_at: str


class HouseholdEvent(BaseModel):
    event_id: str
    household_reference: str
    event_type: str
    subject_type: Optional[str] = None
    subject_reference: Optional[str] = None
    occurred_at: str
    actor: str = "patron_services_coordinator"
    reason_code: Optional[str] = None
    note: Optional[str] = None
    changed_fields: Dict[str, str] = Field(default_factory=dict)


def _opening(field: str):
    """Return a fresh copy of one slice of the 2026-07-20 opening world."""
    return _build_fixtures()[field]


class MainModel(BaseModel):
    """Complete PatronBook state; the field defaults are the opening world."""

    current_time: str = "2026-07-20T14:00:00+00:00"
    households: Dict[str, Household] = Field(
        default_factory=lambda: _opening("households"))
    contact_channels: Dict[str, HouseholdContactChannel] = Field(
        default_factory=lambda: _opening("contact_channels"))
    consent_versions: Dict[str, MarketingConsentVersion] = Field(
        default_factory=lambda: _opening("consent_versions"))
    restrictions: Dict[str, ContactRestriction] = Field(
        default_factory=lambda: _opening("restrictions"))
    subscriptions: Dict[str, SubscriptionVersion] = Field(
        default_factory=lambda: _opening("subscriptions"))
    entitlements: Dict[str, ExchangeEntitlementVersion] = Field(
        default_factory=lambda: _opening("entitlements"))
    events: Dict[str, HouseholdEvent] = Field(
        default_factory=lambda: _opening("events"))
    household_seq: int = Field(default_factory=lambda: _opening("household_seq"))
    contact_channel_seq: int = Field(default_factory=lambda: _opening("contact_channel_seq"))
    consent_seq: int = Field(default_factory=lambda: _opening("consent_seq"))
    restriction_seq: int = Field(default_factory=lambda: _opening("restriction_seq"))
    subscription_seq: int = Field(default_factory=lambda: _opening("subscription_seq"))
    entitlement_seq: int = Field(default_factory=lambda: _opening("entitlement_seq"))
    event_seq: int = Field(default_factory=lambda: _opening("event_seq"))


DATABASE_SCHEMA = [
    Household,
    HouseholdContactChannel,
    MarketingConsentVersion,
    ContactRestriction,
    SubscriptionVersion,
    ExchangeEntitlementVersion,
    HouseholdEvent,
    MainModel,
]


# --------------------------------------------------------------------------
# Fixtures (opening state)
# --------------------------------------------------------------------------

OPENING = "2026-07-20T14:00:00+00:00"


def _seed_household(ref, name, contact, line1, city, postal, version=1):
    return Household(
        household_reference=ref,
        display_name=name,
        primary_contact_name=contact,
        line1=line1,
        city=city,
        state="CT",
        postal_code=postal,
        country="USA",
        household_status="ACTIVE",
        record_version=version,
        created_at=OPENING,
        updated_at=OPENING,
    )


def _seed_channel(cid, ref, code, recipient, dest, primary, version=1):
    return HouseholdContactChannel(
        channel_version_id=cid,
        household_reference=ref,
        channel_code=code,
        recipient_name=recipient,
        destination=dest,
        is_primary=primary,
        status="ACTIVE",
        channel_version=version,
        recorded_at=OPENING,
    )


def _seed_consent(cid, ref, code, version, status, source, evidence, effective_at):
    return MarketingConsentVersion(
        consent_version_id=cid,
        household_reference=ref,
        channel_code=code,
        version=version,
        consent_status=status,
        consent_source=source,
        evidence_reference=evidence,
        consent_text_version="2026_MARKETING_V3",
        effective_at=effective_at,
        recorded_at=OPENING,
        recorded_by="patron_services_coordinator",
    )


def _seed_subscription(vid, sref, ref, version, package, tier, status, started, ends, qty):
    return SubscriptionVersion(
        subscription_version_id=vid,
        subscription_reference=sref,
        household_reference=ref,
        version=version,
        package_code=package,
        tier_code=tier,
        status=status,
        started_on=started,
        ends_on=ends,
        ticket_quantity=qty,
        effective_from=OPENING,
        recorded_at=OPENING,
    )


def _seed_entitlement(vid, eref, ref, version, code, basis_type, basis_sub):
    return ExchangeEntitlementVersion(
        entitlement_version_id=vid,
        entitlement_reference=eref,
        household_reference=ref,
        version=version,
        entitlement_code=code,
        exchange_fee_applies=(code != "FREE_UNLIMITED_EXCHANGE"),
        basis_type=basis_type,
        basis_subscription_reference=basis_sub,
        effective_from=OPENING,
        status="CURRENT",
        recorded_at=OPENING,
    )


def _build_fixtures() -> dict:
    households = {}
    channels = {}
    consents = {}
    restrictions = {}
    subscriptions = {}
    entitlements = {}
    events = {}

    def add_hh(h):
        households[h.household_reference] = h

    def add_ch(ch):
        channels[ch.channel_version_id] = ch

    def add_co(c):
        consents[c.consent_version_id] = c

    def add_rs(r):
        restrictions[r.restriction_id] = r

    def add_su(s):
        subscriptions[s.subscription_version_id] = s

    def add_en(e):
        entitlements[e.entitlement_version_id] = e

    # H1: full-season PREMIUM subscriber, EMAIL consent GRANTED, free unlimited exchange.
    add_hh(_seed_household("HH-1001", "Avery Whitfield", "Avery Whitfield",
                           "18 Harbor Lane", "Fairhaven", "06437"))
    add_ch(_seed_channel("CHV-1001", "HH-1001", "EMAIL", "Avery Whitfield",
                         "avery.whitfield@example.com", True))
    add_ch(_seed_channel("CHV-1002", "HH-1001", "POST", "Avery Whitfield",
                         "18 Harbor Lane, Fairhaven, CT 06437, USA", False))
    add_co(_seed_consent("CV-1001", "HH-1001", "EMAIL", 1, "GRANTED", "BOX_OFFICE",
                         "BOX-NOTE-2026-0311", "2026-03-11T15:00:00+00:00"))
    add_su(_seed_subscription("SV-1001", "SUB-1001", "HH-1001", 1, "FULL_SEASON_6PLAY",
                              "PREMIUM", "ACTIVE", "2026-07-24", "2026-11-15", 6))
    add_en(_seed_entitlement("EV-1001", "ENT-1001", "HH-1001", 1,
                             "FREE_UNLIMITED_EXCHANGE", "SUBSCRIPTION", "SUB-1001"))

    # H2: MAINSTAGE_4PLAY STANDARD subscriber, EMAIL consent WITHDRAWN in June, ACTIVE EMAIL opt-out.
    add_hh(_seed_household("HH-1002", "Bellamy Okonkwo", "Bellamy Okonkwo",
                           "77 Charter Oak Drive", "Fairhaven", "06437"))
    add_ch(_seed_channel("CHV-1003", "HH-1002", "EMAIL", "Bellamy Okonkwo",
                         "b.okonkwo@example.com", True))
    add_co(_seed_consent("CV-1002", "HH-1002", "EMAIL", 1, "GRANTED", "WEB_FORM",
                         "WEB-2026-0204-88", "2026-02-04T18:30:00+00:00"))
    add_co(_seed_consent("CV-1003", "HH-1002", "EMAIL", 2, "WITHDRAWN", "WEB_FORM",
                         "WEB-2026-0618-12", "2026-06-18T13:05:00+00:00"))
    add_rs(ContactRestriction(
        restriction_id="RS-1001", household_reference="HH-1002",
        restriction_type="OPT_OUT", scope="EMAIL", reason_code="UNSUBSCRIBE_LINK",
        source="WEB_FORM", evidence_reference="WEB-2026-0618-12",
        stated_at="2026-06-18T13:05:00+00:00", effective_from="2026-06-18T13:05:00+00:00",
        status="ACTIVE", recorded_by="patron_services_coordinator"))
    add_su(_seed_subscription("SV-1002", "SUB-1002", "HH-1002", 1, "MAINSTAGE_4PLAY",
                              "STANDARD", "ACTIVE", "2026-07-24", "2026-11-15", 4))
    add_en(_seed_entitlement("EV-1002", "ENT-1002", "HH-1002", 1,
                             "FREE_UNLIMITED_EXCHANGE", "SUBSCRIPTION", "SUB-1002"))

    # H3: NON_SUBSCRIBER with EMAIL consent GRANTED and FEE_APPLIES_EXCHANGE.
    add_hh(_seed_household("HH-1003", "Dana Ruiz-Marsh", "Dana Ruiz-Marsh",
                           "9 Salt Marsh Road", "Guilford", "06437"))
    add_ch(_seed_channel("CHV-1004", "HH-1003", "EMAIL", "Dana Ruiz-Marsh",
                         "dana.ruizmarsh@example.com", True))
    add_co(_seed_consent("CV-1004", "HH-1003", "EMAIL", 1, "GRANTED", "WEB_FORM",
                         "WEB-2026-0501-44", "2026-05-01T16:00:00+00:00"))
    add_en(_seed_entitlement("EV-1003", "ENT-1003", "HH-1003", 1,
                             "FEE_APPLIES_EXCHANGE", "SINGLE_TICKET_POLICY", None))

    # H4: ACTIVE ALL_CHANNELS DO_NOT_CONTACT flag (COMPLAINT).
    add_hh(_seed_household("HH-1004", "Corinne Halvorsen", "Corinne Halvorsen",
                           "240 Leetes Island Road", "Branford", "06405"))
    add_ch(_seed_channel("CHV-1005", "HH-1004", "EMAIL", "Corinne Halvorsen",
                         "c.halvorsen@example.com", True))
    add_co(_seed_consent("CV-1005", "HH-1004", "EMAIL", 1, "GRANTED", "PAPER_FORM",
                         "SCAN-2026-0122-07", "2026-01-22T19:00:00+00:00"))
    add_rs(ContactRestriction(
        restriction_id="RS-1002", household_reference="HH-1004",
        restriction_type="DO_NOT_CONTACT", scope="ALL_CHANNELS", reason_code="COMPLAINT",
        source="PATRON_SERVICES", evidence_reference="CASE-2026-0702-03",
        effective_from="2026-07-02T17:45:00+00:00", status="ACTIVE",
        recorded_by="patron_services_coordinator"))
    add_en(_seed_entitlement("EV-1004", "ENT-1004", "HH-1004", 1,
                             "FEE_APPLIES_EXCHANGE", "SINGLE_TICKET_POLICY", None))

    # H5: EMAIL consent GRANTED but the email destination was retired -> MISSING_DESTINATION.
    add_hh(_seed_household("HH-1005", "Ezra Lindqvist", "Ezra Lindqvist",
                           "5 Mulberry Street", "Madison", "06443"))
    add_ch(HouseholdContactChannel(
        channel_version_id="CHV-1006", household_reference="HH-1005", channel_code="EMAIL",
        recipient_name="Ezra Lindqvist", destination="ezra.lindqvist@example.com",
        is_primary=True, status="RETIRED", channel_version=1, recorded_at=OPENING))
    add_co(_seed_consent("CV-1006", "HH-1005", "EMAIL", 1, "GRANTED", "SUBSCRIPTION_RENEWAL",
                         "RENEW-2026-0402-19", "2026-04-02T14:20:00+00:00"))
    add_en(_seed_entitlement("EV-1005", "ENT-1005", "HH-1005", 1,
                             "FEE_APPLIES_EXCHANGE", "SINGLE_TICKET_POLICY", None))

    # H6: BASIC-tier subscriber whose exchange carries a fee; SMS consent granted.
    add_hh(_seed_household("HH-1006", "Fenwick Ali", "Fenwick Ali",
                           "312 Boston Post Road", "Old Saybrook", "06475"))
    add_ch(_seed_channel("CHV-1007", "HH-1006", "SMS", "Fenwick Ali", "+12035550142", True))
    add_ch(_seed_channel("CHV-1008", "HH-1006", "EMAIL", "Fenwick Ali",
                         "fenwick.ali@example.com", False))
    add_co(_seed_consent("CV-1007", "HH-1006", "SMS", 1, "GRANTED", "PHONE_REQUEST",
                         "CALL-2026-0610-21", "2026-06-10T15:10:00+00:00"))
    add_su(_seed_subscription("SV-1003", "SUB-1003", "HH-1006", 1, "STUDIO_3PLAY",
                              "BASIC", "ACTIVE", "2026-07-24", "2026-11-15", 3))
    add_en(_seed_entitlement("EV-1006", "ENT-1006", "HH-1006", 1,
                             "FEE_APPLIES_EXCHANGE", "SUBSCRIPTION", "SUB-1003"))

    return {
        "households": households,
        "contact_channels": channels,
        "consent_versions": consents,
        "restrictions": restrictions,
        "subscriptions": subscriptions,
        "entitlements": entitlements,
        "events": events,
        "household_seq": 6,
        "contact_channel_seq": 8,
        "consent_seq": 7,
        "restriction_seq": 2,
        "subscription_seq": 3,
        "entitlement_seq": 6,
        "event_seq": 0,
    }


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _err(code: str, message: str, **extra) -> dict:
    payload = {"success": False, "error": {"code": code, "message": message}}
    payload.update(extra)
    return payload


def _parse_instant(value: str) -> Optional[str]:
    """Return a canonical UTC ISO-8601 instant, or None when unparsable."""
    from datetime import datetime, timezone

    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc).isoformat()


def _instant_value(instant: str) -> float:
    from datetime import datetime

    return datetime.fromisoformat(instant.replace("Z", "+00:00")).timestamp()


def _parse_date(value: str) -> Optional[str]:
    from datetime import date

    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed.isoformat()


# --------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------


class PatronBook:
    """Patron services household record for The Wickham Theater."""

    def __init__(self, config: dict):
        data = dict(config) if config else {}
        self.config = MainModel(**data)

    # ---------------- internal helpers ----------------

    def _now(self) -> str:
        return self.config.current_time

    def _next_id(self, prefix: str, seq_field: str, collection: dict) -> str:
        seq = getattr(self.config, seq_field)
        while True:
            seq += 1
            candidate = f"{prefix}-{seq}"
            if candidate not in collection:
                break
        setattr(self.config, seq_field, seq)
        return candidate

    def _log(self, household_reference: str, event_type: str, subject_type=None,
             subject_reference=None, reason_code=None, note=None,
             changed_fields=None, occurred_at=None) -> str:
        event_id = self._next_id("HE", "event_seq", self.config.events)
        self.config.events[event_id] = HouseholdEvent(
            event_id=event_id,
            household_reference=household_reference,
            event_type=event_type,
            subject_type=subject_type,
            subject_reference=subject_reference,
            occurred_at=occurred_at or self._now(),
            reason_code=reason_code,
            note=note,
            changed_fields=changed_fields or {},
        )
        return event_id

    def _household_or_error(self, household_reference: str):
        hh = self.config.households.get(household_reference)
        if hh is None:
            return None, _err("HOUSEHOLD_UNKNOWN",
                              f"No household with reference {household_reference!r}.")
        return hh, None

    def _active_channels(self, household_reference: str, channel_code: str):
        rows = [
            c for c in self.config.contact_channels.values()
            if c.household_reference == household_reference
            and c.channel_code == channel_code
            and c.status == "ACTIVE"
        ]
        rows.sort(key=lambda c: (not c.is_primary, -c.channel_version))
        return rows

    def _governing_consent(self, household_reference: str, channel_code: str, at: str):
        best = None
        for cv in self.config.consent_versions.values():
            if cv.household_reference != household_reference:
                continue
            if cv.channel_code != channel_code:
                continue
            if cv.consent_status == "CORRECTED":
                continue
            if _instant_value(cv.effective_at) > _instant_value(at):
                continue
            if best is None or cv.version > best.version:
                best = cv
        return best

    def _pending_consent(self, household_reference: str, channel_code: str, at: str):
        rows = [
            cv for cv in self.config.consent_versions.values()
            if cv.household_reference == household_reference
            and cv.channel_code == channel_code
            and cv.consent_status != "CORRECTED"
            and _instant_value(cv.effective_at) > _instant_value(at)
        ]
        rows.sort(key=lambda cv: (cv.version, cv.effective_at))
        return rows

    def _active_restrictions(self, household_reference: str, at: str):
        rows = []
        for r in self.config.restrictions.values():
            if r.household_reference != household_reference:
                continue
            if r.status != "ACTIVE":
                continue
            if _instant_value(r.effective_from) > _instant_value(at):
                continue
            rows.append(r)
        rows.sort(key=lambda r: r.restriction_id)
        return rows

    def _standing(self, household_reference: str, at: str):
        versions = [
            s for s in self.config.subscriptions.values()
            if s.household_reference == household_reference
            and _instant_value(s.effective_from) <= _instant_value(at)
        ]
        if not versions:
            return "NON_SUBSCRIBER", None
        versions.sort(key=lambda s: (s.version, _instant_value(s.effective_from)))
        current = versions[-1]
        if current.status == "ACTIVE":
            return "SUBSCRIBER_ACTIVE", current
        return "SUBSCRIBER_LAPSED", current

    def _entitlement_versions(self, household_reference: str):
        rows = [
            e for e in self.config.entitlements.values()
            if e.household_reference == household_reference
        ]
        rows.sort(key=lambda e: (e.version, _instant_value(e.effective_from)))
        return rows

    def _governing_entitlement(self, household_reference: str, at: str):
        """Highest-numbered entitlement version effective at `at` that is not retired.

        A SUPERSEDED or CORRECTED version never governs again, and a PENDING version
        governs only once its effective_from has arrived.
        """
        best = None
        for e in self.config.entitlements.values():
            if e.household_reference != household_reference:
                continue
            if e.status not in ("CURRENT", "PENDING"):
                continue
            if _instant_value(e.effective_from) > _instant_value(at):
                continue
            if best is None or e.version > best.version:
                best = e
        return best

    def _subscription_by_reference(self, subscription_reference: str, at: str):
        rows = [
            s for s in self.config.subscriptions.values()
            if s.subscription_reference == subscription_reference
            and _instant_value(s.effective_from) <= _instant_value(at)
        ]
        if not rows:
            return None
        rows.sort(key=lambda s: (s.version, _instant_value(s.effective_from)))
        return rows[-1]

    def _evaluate(self, household, channel_code: str, purpose: str, at: str):
        """Return (contactable: bool, reasons: List[str], restriction_ids: List[str],
        destination_row, governing_consent)."""
        reasons: List[str] = []
        restriction_ids: List[str] = []

        active_restrictions = self._active_restrictions(household.household_reference, at)
        covering = [
            r for r in active_restrictions
            if r.scope == "ALL_CHANNELS" or r.scope == channel_code
        ]
        dnc = [r for r in covering if r.restriction_type == "DO_NOT_CONTACT"]
        opt = [r for r in covering if r.restriction_type == "OPT_OUT"]

        if household.household_status == "MERGED":
            reasons.append("HOUSEHOLD_MERGED")
        elif household.household_status in ("INACTIVE", "CLOSED"):
            reasons.append("HOUSEHOLD_INACTIVE")
        if dnc:
            reasons.append("DO_NOT_CONTACT")
            restriction_ids.extend(r.restriction_id for r in dnc)
        if opt:
            reasons.append("OPT_OUT")
            restriction_ids.extend(r.restriction_id for r in opt)

        consent = self._governing_consent(household.household_reference, channel_code, at)
        if purpose == "MARKETING":
            if consent is None:
                reasons.append("CONSENT_NOT_GRANTED")
            elif consent.consent_status == "WITHDRAWN":
                reasons.append("CONSENT_WITHDRAWN")
            elif consent.consent_status == "DECLINED":
                reasons.append("CONSENT_DECLINED")
            elif consent.consent_status != "GRANTED":
                reasons.append("CONSENT_NOT_GRANTED")

        destinations = self._active_channels(household.household_reference, channel_code)
        if not destinations:
            reasons.append("MISSING_DESTINATION")

        ordered = [r for r in SUPPRESSION_PRECEDENCE if r in reasons]
        return (len(ordered) == 0, ordered, restriction_ids,
                destinations[0] if destinations else None, consent)

    # ---------------- serializers ----------------

    def _channel_public(self, row: HouseholdContactChannel) -> dict:
        return {
            "channel_version_id": row.channel_version_id,
            "channel_code": row.channel_code,
            "recipient_name": row.recipient_name,
            "destination": row.destination,
            "is_primary": row.is_primary,
            "status": row.status,
            "channel_version": row.channel_version,
            "supersedes_channel_version": row.supersedes_channel_version,
            "recorded_at": row.recorded_at,
        }

    def _consent_public(self, row: MarketingConsentVersion) -> dict:
        return {
            "consent_version_id": row.consent_version_id,
            "household_reference": row.household_reference,
            "channel_code": row.channel_code,
            "version": row.version,
            "consent_status": row.consent_status,
            "consent_source": row.consent_source,
            "evidence_reference": row.evidence_reference,
            "consent_text_version": row.consent_text_version,
            "effective_at": row.effective_at,
            "recorded_at": row.recorded_at,
            "recorded_by": row.recorded_by,
            "supersedes_version_id": row.supersedes_version_id,
            "superseded_by_version_id": row.superseded_by_version_id,
            "correction_of_version_id": row.correction_of_version_id,
            "reason_code": row.reason_code,
            "note": row.note,
        }

    def _restriction_public(self, row: ContactRestriction) -> dict:
        return {
            "restriction_id": row.restriction_id,
            "household_reference": row.household_reference,
            "restriction_type": row.restriction_type,
            "scope": row.scope,
            "reason_code": row.reason_code,
            "source": row.source,
            "evidence_reference": row.evidence_reference,
            "stated_at": row.stated_at,
            "effective_from": row.effective_from,
            "status": row.status,
            "withdrawn_at": row.withdrawn_at,
            "withdrawal_evidence_reference": row.withdrawal_evidence_reference,
            "recorded_by": row.recorded_by,
            "note": row.note,
        }

    def _subscription_public(self, row: SubscriptionVersion) -> dict:
        return {
            "subscription_version_id": row.subscription_version_id,
            "subscription_reference": row.subscription_reference,
            "household_reference": row.household_reference,
            "version": row.version,
            "season_code": row.season_code,
            "package_code": row.package_code,
            "tier_code": row.tier_code,
            "status": row.status,
            "started_on": row.started_on,
            "ends_on": row.ends_on,
            "ticket_quantity": row.ticket_quantity,
            "renewal_of_subscription_reference": row.renewal_of_subscription_reference,
            "effective_from": row.effective_from,
            "supersedes_version_id": row.supersedes_version_id,
            "reason_code": row.reason_code,
            "recorded_at": row.recorded_at,
        }

    def _entitlement_public(self, row: ExchangeEntitlementVersion) -> dict:
        return {
            "entitlement_version_id": row.entitlement_version_id,
            "entitlement_reference": row.entitlement_reference,
            "household_reference": row.household_reference,
            "version": row.version,
            "entitlement_code": row.entitlement_code,
            "exchange_fee_applies": row.exchange_fee_applies,
            "basis_type": row.basis_type,
            "basis_subscription_reference": row.basis_subscription_reference,
            "effective_from": row.effective_from,
            "status": row.status,
            "supersedes_version_id": row.supersedes_version_id,
            "reason_code": row.reason_code,
            "recorded_at": row.recorded_at,
        }

    def _household_public(self, row: Household) -> dict:
        return {
            "household_reference": row.household_reference,
            "display_name": row.display_name,
            "primary_contact_name": row.primary_contact_name,
            "postal_address": {
                "line1": row.line1,
                "line2": row.line2,
                "city": row.city,
                "state": row.state,
                "postal_code": row.postal_code,
                "country": row.country,
            },
            "household_status": row.household_status,
            "merged_into_household_reference": row.merged_into_household_reference,
            "record_version": row.record_version,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
            "notes": row.notes,
        }

    def _resolve_as_of(self, as_of: Optional[str]):
        if as_of is None:
            return self._now(), None
        if not isinstance(as_of, str):
            return None, _err("INVALID_AS_OF", "as_of must be an ISO-8601 instant string.")
        instant = _parse_instant(as_of)
        if instant is None:
            return None, _err(
                "INVALID_AS_OF",
                "as_of must be an ISO-8601 instant with an explicit UTC offset.")
        if _instant_value(instant) > _instant_value(self._now()):
            return None, _err(
                "AS_OF_IN_FUTURE",
                f"as_of {as_of} is later than the current instant {self._now()}; "
                "PatronBook reports records, never predictions.")
        return instant, None

    def _channels_param(self, channels):
        if channels is None:
            return list(CHANNEL_CODES), None
        if not isinstance(channels, list) or not channels:
            return None, _err("INVALID_CHANNELS",
                              "channels must be a non-empty list of channel codes.")
        out: List[str] = []
        for code in channels:
            if not isinstance(code, str) or code not in CHANNEL_CODES:
                return None, _err(
                    "UNKNOWN_CHANNEL",
                    f"Unknown channel code {code!r}; known channels are {CHANNEL_CODES}.")
            if code not in out:
                out.append(code)
        return out, None

    # ---------------- reads: reference and discovery ----------------

    @tool
    def get_reference_data(self) -> dict:
        """Return the closed catalogs, season window, time zone and current instant.

        Returns:
            dict with channel catalog (with campaign eligibility and destination
            format), consent statuses and sources, restriction reason codes, package
            and tier catalogs with their exchange benefits, entitlement codes, basis
            types, the 2026_SUMMER_FALL season window, time zone and current_time.
        """
        return {
            "success": True,
            "current_time": self._now(),
            "time_zone": TIME_ZONE,
            "season": {
                "season_code": SEASON_CODE,
                "starts_on": SEASON_START,
                "ends_on": SEASON_END,
            },
            "channel_catalog": [dict(row) for row in CHANNEL_CATALOG],
            "consent_statuses": list(CONSENT_STATUSES),
            "consent_sources": list(CONSENT_SOURCES),
            "opt_out_reason_codes": list(OPT_OUT_REASONS),
            "do_not_contact_reason_codes": list(DNC_REASONS),
            "do_not_contact_reasons_requiring_authority": list(AUTHORITY_REQUIRED_DNC),
            "package_codes": list(PACKAGE_CODES),
            "tier_catalog": [dict(row) for row in TIER_CATALOG],
            "entitlement_codes": list(ENTITLEMENT_CODES),
            "basis_types": list(BASIS_TYPES),
            "suppression_reason_precedence": list(SUPPRESSION_PRECEDENCE),
            "standing_values": list(STANDING_VALUES),
            "household_statuses": list(HOUSEHOLD_STATUSES),
            "restriction_types": list(RESTRICTION_TYPES),
            "contact_purposes": list(CONTACT_PURPOSES),
        }

    @tool
    def search_households(
        self,
        query: Optional[str] = None,
        city: Optional[str] = None,
        household_status: Optional[Literal["ACTIVE", "INACTIVE", "CLOSED", "MERGED"]] = None,
        standing: Optional[Literal["SUBSCRIBER_ACTIVE", "SUBSCRIBER_LAPSED", "NON_SUBSCRIBER"]] = None,
        tier_code: Optional[Literal["BENEFACTOR", "PREMIUM", "STANDARD", "BASIC"]] = None,
        restriction_type: Optional[Literal["OPT_OUT", "DO_NOT_CONTACT"]] = None,
        as_of: Optional[str] = None,
        limit: int = 50,
    ) -> dict:
        """Find households by name, reference, contact address, phone or city, plus filters.

        Args:
            query: case-insensitive substring matched against household_reference,
                display_name, primary_contact_name, any contact destination, line1
                and city. Omit to match all households.
            city: exact case-insensitive city filter.
            household_status: restrict to one household status.
            standing: subscription standing computed at as_of.
            tier_code: current subscription tier filter.
            restriction_type: only households with an ACTIVE restriction of this type.
            as_of: ISO-8601 instant, defaults to the current instant; later than
                current_time is refused.
            limit: maximum households returned, 1-200.

        Returns:
            dict with count, the effective as_of and a households list of
            household_reference, display_name, status, city, primary destinations,
            standing, tier_code and record_version. Same-name households are listed
            separately with their own references.
        """
        at, err = self._resolve_as_of(as_of)
        if err:
            return err
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 200:
            return _err("INVALID_LIMIT", "limit must be an integer between 1 and 200.")
        for label, value, allowed in (
            ("household_status", household_status, HOUSEHOLD_STATUSES),
            ("standing", standing, STANDING_VALUES),
            ("tier_code", tier_code, sorted(TIER_BENEFIT)),
            ("restriction_type", restriction_type, RESTRICTION_TYPES),
        ):
            if value is not None and value not in allowed:
                return _err("INVALID_FILTER",
                            f"{label} must be one of {allowed} when supplied; got {value!r}.")
        if query is not None and not isinstance(query, str):
            return _err("INVALID_QUERY", "query must be a string when supplied.")
        if city is not None and not isinstance(city, str):
            return _err("INVALID_CITY", "city must be a string when supplied.")

        needle = query.strip().lower() if query else None
        city_needle = city.strip().lower() if city else None

        results = []
        for hh in self.config.households.values():
            if household_status is not None and hh.household_status != household_status:
                continue
            if city_needle is not None and hh.city.strip().lower() != city_needle:
                continue
            stand, sub = self._standing(hh.household_reference, at)
            if standing is not None and stand != standing:
                continue
            if tier_code is not None and (sub is None or sub.tier_code != tier_code):
                continue
            if restriction_type is not None:
                types = {r.restriction_type
                         for r in self._active_restrictions(hh.household_reference, at)}
                if restriction_type not in types:
                    continue
            if needle is not None:
                destinations = [
                    c.destination for c in self.config.contact_channels.values()
                    if c.household_reference == hh.household_reference
                ]
                haystack = " | ".join(
                    [hh.household_reference, hh.display_name, hh.primary_contact_name,
                     hh.line1, hh.line2 or "", hh.city, hh.postal_code]
                    + destinations).lower()
                if needle not in haystack:
                    continue
            results.append((hh, stand, sub))

        results.sort(key=lambda item: item[0].household_reference)
        rows = []
        for hh, stand, sub in results[:limit]:
            destinations = {}
            for code in CHANNEL_CODES:
                active = self._active_channels(hh.household_reference, code)
                destinations[code] = active[0].destination if active else None
            rows.append({
                "household_reference": hh.household_reference,
                "display_name": hh.display_name,
                "primary_contact_name": hh.primary_contact_name,
                "household_status": hh.household_status,
                "merged_into_household_reference": hh.merged_into_household_reference,
                "city": hh.city,
                "record_version": hh.record_version,
                "standing": stand,
                "tier_code": sub.tier_code if sub else None,
                "active_destinations": destinations,
            })
        return {
            "success": True,
            "as_of": at,
            "count": len(rows),
            "total_matches": len(results),
            "households": rows,
        }

    def _contactability_payload(self, hh: Household, purpose: str,
                                channels: List[str], at: str) -> dict:
        stand, sub = self._standing(hh.household_reference, at)
        channel_rows = []
        contactable_channels = []
        suppressed_channels = []
        for code in channels:
            ok, reasons, restriction_ids, destination, consent = self._evaluate(
                hh, code, purpose, at)
            pending = self._pending_consent(hh.household_reference, code, at)
            row = {
                "channel_code": code,
                "contactable": ok,
                "primary_reason": reasons[0] if reasons else None,
                "reasons": reasons,
                "restriction_ids": restriction_ids,
                "destination": destination.destination if destination else None,
                "recipient_name": destination.recipient_name if destination else None,
                "channel_version_id": destination.channel_version_id if destination else None,
                "consent_version_id": consent.consent_version_id if consent else None,
                "consent_status": consent.consent_status if consent else None,
                "pending_consent_version_id": pending[0].consent_version_id if pending else None,
            }
            channel_rows.append(row)
            if ok:
                contactable_channels.append({
                    "channel_code": code,
                    "recipient_name": row["recipient_name"],
                    "destination": row["destination"],
                    "channel_version_id": row["channel_version_id"],
                    "consent_version_id": row["consent_version_id"],
                })
            else:
                suppressed_channels.append({
                    "channel_code": code,
                    "primary_reason": row["primary_reason"],
                    "reasons": reasons,
                    "restriction_ids": restriction_ids,
                    "consent_version_id": row["consent_version_id"],
                })
        return {
            "household_reference": hh.household_reference,
            "display_name": hh.display_name,
            "household_status": hh.household_status,
            "merged_into_household_reference": hh.merged_into_household_reference,
            "standing": stand,
            "tier_code": sub.tier_code if sub else None,
            "subscription_reference": sub.subscription_reference if sub else None,
            "subscription_version": sub.version if sub else None,
            "subscription_version_id": sub.subscription_version_id if sub else None,
            "channels": channel_rows,
            "contactable_channels": contactable_channels,
            "suppressed_channels": suppressed_channels,
            "contactable": len(contactable_channels) > 0,
        }

    @tool
    def get_household(
        self,
        household_reference: str,
        as_of: Optional[str] = None,
    ) -> dict:
        """Full readback of one household at an instant, including derived contactability.

        Args:
            household_reference: the PatronBook household reference, e.g. HH-1001.
            as_of: ISO-8601 instant, defaults to the current instant; later than
                current_time is refused with AS_OF_IN_FUTURE.

        Returns:
            dict with household identity and record_version, every channel destination
            version, governing and pending consent per channel, active restrictions,
            current subscription version, current exchange entitlement, and MARKETING
            plus SERVICE contactability per channel.
        """
        at, err = self._resolve_as_of(as_of)
        if err:
            return err
        hh, err = self._household_or_error(household_reference)
        if err:
            return err

        stand, sub = self._standing(hh.household_reference, at)
        channels = []
        for code in CHANNEL_CODES:
            rows = [
                c for c in self.config.contact_channels.values()
                if c.household_reference == hh.household_reference and c.channel_code == code
            ]
            rows.sort(key=lambda c: (c.channel_version, c.channel_version_id))
            governing = self._governing_consent(hh.household_reference, code, at)
            pending = self._pending_consent(hh.household_reference, code, at)
            consent_history = [
                self._consent_public(cv)
                for cv in sorted(self.config.consent_versions.values(),
                                 key=lambda cv: (cv.version, cv.consent_version_id))
                if cv.household_reference == hh.household_reference and cv.channel_code == code
            ]
            channels.append({
                "channel_code": code,
                "destinations": [self._channel_public(c) for c in rows],
                "governing_consent": self._consent_public(governing) if governing else None,
                "pending_consent": [self._consent_public(cv) for cv in pending],
                "consent_history": consent_history,
            })

        restrictions = [
            self._restriction_public(r)
            for r in sorted(self.config.restrictions.values(),
                            key=lambda r: r.restriction_id)
            if r.household_reference == hh.household_reference
        ]
        active_restrictions = [
            self._restriction_public(r)
            for r in self._active_restrictions(hh.household_reference, at)
        ]

        entitlement = self._governing_entitlement(hh.household_reference, at)
        entitlement_history = [
            self._entitlement_public(e)
            for e in self._entitlement_versions(hh.household_reference)
        ]
        subscription_history = [
            self._subscription_public(s)
            for s in sorted(self.config.subscriptions.values(),
                            key=lambda s: (s.version, s.subscription_version_id))
            if s.household_reference == hh.household_reference
        ]

        marketing = self._contactability_payload(hh, "MARKETING", list(CHANNEL_CODES), at)
        service = self._contactability_payload(hh, "SERVICE", list(CHANNEL_CODES), at)

        return {
            "success": True,
            "as_of": at,
            "household": self._household_public(hh),
            "channels": channels,
            "active_restrictions": active_restrictions,
            "restrictions": restrictions,
            "standing": stand,
            "current_subscription": self._subscription_public(sub) if sub else None,
            "subscription_history": subscription_history,
            "current_entitlement": self._entitlement_public(entitlement) if entitlement else None,
            "entitlement_history": entitlement_history,
            "contactability": {
                "MARKETING": marketing,
                "SERVICE": service,
            },
        }

    @tool
    def get_household_contactability(
        self,
        household_reference: str,
        purpose: Literal["MARKETING", "SERVICE"] = "MARKETING",
        channels: Optional[List[str]] = None,
        as_of: Optional[str] = None,
    ) -> dict:
        """Contactability for one household with every suppression reason and its causes.

        Args:
            household_reference: the PatronBook household reference.
            purpose: MARKETING requires a governing GRANTED consent per channel; SERVICE
                ignores marketing consent but still honours restrictions and destinations.
            channels: subset of EMAIL, SMS, PHONE, POST; defaults to all four.
            as_of: ISO-8601 instant, defaults to the current instant; later than
                current_time is refused with AS_OF_IN_FUTURE.

        Returns:
            dict with household status and standing, plus per channel contactable flag,
            ordered suppression reasons, responsible restriction_ids, destination,
            governing and pending consent_version_id, and the contactable channel list.
        """
        at, err = self._resolve_as_of(as_of)
        if err:
            return err
        if purpose not in CONTACT_PURPOSES:
            return _err("INVALID_PURPOSE",
                        f"purpose must be one of {CONTACT_PURPOSES}; got {purpose!r}.")
        codes, err = self._channels_param(channels)
        if err:
            return err
        hh, err = self._household_or_error(household_reference)
        if err:
            return err
        payload = self._contactability_payload(hh, purpose, codes, at)
        payload["success"] = True
        payload["purpose"] = purpose
        payload["as_of"] = at
        return payload

    # ---------------- household maintenance ----------------

    @tool
    def create_household(
        self,
        display_name: str,
        primary_contact_name: str,
        address: Dict[str, str],
        channels: List[Dict[str, str]],
        primary_channel: Optional[Literal["EMAIL", "SMS", "PHONE", "POST"]] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Register a household with its postal address and initial destinations.

        Args:
            display_name: household name used in listings and search.
            primary_contact_name: person the coordinator speaks to.
            address: required keys line1, city, postal_code; optional line2, state
                (default CT), country (default USA).
            channels: one or more objects with required string keys channel_code
                (EMAIL, SMS, PHONE or POST), recipient_name and destination.
            primary_channel: optional channel marked as the household's preferred one.
            notes: optional free-text note.

        Returns:
            dict with the issued household_reference, record_version 1 and the created
            channel_version_id per channel. Creating a household grants no marketing
            consent and no exchange entitlement.
        """
        if not isinstance(display_name, str) or not display_name.strip():
            return _err("INVALID_DISPLAY_NAME", "display_name must be a non-empty string.")
        if not isinstance(primary_contact_name, str) or not primary_contact_name.strip():
            return _err("INVALID_PRIMARY_CONTACT",
                        "primary_contact_name must be a non-empty string.")
        if not isinstance(address, dict):
            return _err("INVALID_ADDRESS", "address must be an object with string values.")
        for key, value in address.items():
            if not isinstance(value, str):
                return _err("INVALID_ADDRESS",
                            f"address field {key!r} must be a string.")
        line1 = address.get("line1")
        city = address.get("city")
        postal_code = address.get("postal_code")
        for label, value in (("line1", line1), ("city", city),
                             ("postal_code", postal_code)):
            if not isinstance(value, str) or not value.strip():
                return _err("INVALID_ADDRESS",
                            f"address requires a non-empty {label} string.")
        if notes is not None and not isinstance(notes, str):
            return _err("INVALID_NOTES", "notes must be a string when supplied.")
        if primary_channel is not None and primary_channel not in CHANNEL_CODES:
            return _err("UNKNOWN_CHANNEL",
                        f"Unknown channel code {primary_channel!r}; known channels are {CHANNEL_CODES}.")
        if not isinstance(channels, list) or not channels:
            return _err("INVALID_CHANNELS", "channels must be a non-empty list of destinations.")

        parsed = []
        seen = []
        for entry in channels:
            if not isinstance(entry, dict):
                return _err("INVALID_CHANNEL_ENTRY",
                            "Each channels entry must be an object.")
            code = entry.get("channel_code")
            recipient = entry.get("recipient_name")
            destination = entry.get("destination")
            if not isinstance(code, str) or code not in CHANNEL_CODES:
                return _err("UNKNOWN_CHANNEL",
                            f"Unknown channel_code {code!r}; known channels are {CHANNEL_CODES}.")
            if code in seen:
                return _err("DUPLICATE_CHANNEL",
                            f"Channel {code} appears more than once; use set_contact_channel "
                            "to correct an existing destination.")
            if not isinstance(recipient, str) or not recipient.strip():
                return _err("INVALID_RECIPIENT_NAME",
                            f"recipient_name for {code} must be a non-empty string.")
            if not isinstance(destination, str) or destination == "":
                return _err("INVALID_DESTINATION",
                            f"destination for {code} must be a non-empty string.")
            seen.append(code)
            parsed.append((code, recipient, destination))

        if primary_channel is not None and primary_channel not in seen:
            return _err("PRIMARY_CHANNEL_NOT_PROVIDED",
                        f"primary_channel {primary_channel} has no destination in channels.")

        now = self._now()
        household_reference = self._next_id("HH", "household_seq", self.config.households)
        hh = Household(
            household_reference=household_reference,
            display_name=display_name,
            primary_contact_name=primary_contact_name,
            line1=line1,
            line2=address.get("line2"),
            city=city,
            state=address.get("state") or "CT",
            postal_code=postal_code,
            country=address.get("country") or "USA",
            household_status="ACTIVE",
            record_version=1,
            created_at=now,
            updated_at=now,
            notes=notes,
        )

        created_channels = {}
        for code, recipient, destination in parsed:
            cid = self._next_id("CHV", "contact_channel_seq", self.config.contact_channels)
            created_channels[cid] = HouseholdContactChannel(
                channel_version_id=cid,
                household_reference=household_reference,
                channel_code=code,
                recipient_name=recipient,
                destination=destination,
                is_primary=(primary_channel == code),
                status="ACTIVE",
                channel_version=1,
                recorded_at=now,
            )

        self.config.households[household_reference] = hh
        self.config.contact_channels.update(created_channels)
        self._log(household_reference, "HOUSEHOLD_CREATED",
                  subject_type="HOUSEHOLD", subject_reference=household_reference,
                  changed_fields={"household_status": "->ACTIVE",
                                  "display_name": f"->{display_name}"})
        for cid, row in created_channels.items():
            self._log(household_reference, "CONTACT_CHANNEL_RECORDED",
                      subject_type="CONTACT_CHANNEL", subject_reference=cid,
                      changed_fields={"destination": f"->{row.destination}"})
        return {
            "success": True,
            "household": self._household_public(hh),
            "household_reference": household_reference,
            "record_version": 1,
            "channels": [self._channel_public(row) for row in created_channels.values()],
            "marketing_consent_granted": [],
            "exchange_entitlement": None,
        }

    @tool
    def update_household(
        self,
        household_reference: str,
        expected_record_version: int,
        reason_code: str,
        display_name: Optional[str] = None,
        primary_contact_name: Optional[str] = None,
        address: Optional[Dict[str, str]] = None,
        household_status: Optional[Literal["ACTIVE", "INACTIVE", "CLOSED", "MERGED"]] = None,
        merged_into_household_reference: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Correct a household's name, address, notes or status under a version guard.

        Args:
            household_reference: the household to correct.
            expected_record_version: the record_version the caller last read; a stale
                value is refused with RECORD_VERSION_CONFLICT.
            reason_code: mandatory short code explaining the correction.
            display_name: new household name.
            primary_contact_name: new primary contact person.
            address: subset of line1, line2, city, state, postal_code, country to replace.
            household_status: new status; ACTIVE reopens a mistaken INACTIVE/CLOSED/MERGED
                record, MERGED requires merged_into_household_reference.
            merged_into_household_reference: surviving ACTIVE household; accepted only when
                household_status is MERGED (omitting it keeps the current survivor) and
                refused while this household holds an ACTIVE subscription or a CURRENT
                fee-free entitlement.
            notes: replacement note text.

        Returns:
            dict with the updated household, its new record_version and the changed field
            names. Merging transfers no consent, subscription or entitlement.
        """
        hh, err = self._household_or_error(household_reference)
        if err:
            return err
        if not isinstance(expected_record_version, int) or isinstance(expected_record_version, bool):
            return _err("INVALID_EXPECTED_VERSION",
                        "expected_record_version must be an integer.")
        if hh.record_version != expected_record_version:
            return _err("RECORD_VERSION_CONFLICT",
                        f"Household {household_reference} is at record_version "
                        f"{hh.record_version}, not {expected_record_version}; re-read the "
                        "household and retry.")
        if not isinstance(reason_code, str) or not reason_code.strip():
            return _err("REASON_REQUIRED", "reason_code must be a non-empty string.")
        if display_name is not None and (not isinstance(display_name, str)
                                         or not display_name.strip()):
            return _err("INVALID_DISPLAY_NAME", "display_name must be a non-empty string.")
        if primary_contact_name is not None and (
                not isinstance(primary_contact_name, str) or not primary_contact_name.strip()):
            return _err("INVALID_PRIMARY_CONTACT",
                        "primary_contact_name must be a non-empty string.")
        if notes is not None and not isinstance(notes, str):
            return _err("INVALID_NOTES", "notes must be a string when supplied.")
        if address is not None:
            if not isinstance(address, dict):
                return _err("INVALID_ADDRESS", "address must be an object with string values.")
            allowed = {"line1", "line2", "city", "state", "postal_code", "country"}
            for key, value in address.items():
                if key not in allowed:
                    return _err("INVALID_ADDRESS_FIELD",
                                f"Unknown address field {key!r}; allowed fields are "
                                f"{sorted(allowed)}.")
                if not isinstance(value, str):
                    return _err("INVALID_ADDRESS",
                                f"address field {key!r} must be a string.")
            for key in ("line1", "city", "postal_code", "state", "country"):
                if key in address and not address[key].strip():
                    return _err("INVALID_ADDRESS",
                                f"address field {key!r} may not be blank.")
        if household_status is not None and household_status not in (
                "ACTIVE", "INACTIVE", "CLOSED", "MERGED"):
            return _err("INVALID_HOUSEHOLD_STATUS",
                        "household_status must be ACTIVE, INACTIVE, CLOSED or MERGED.")

        target_status = household_status or hh.household_status
        if target_status == "MERGED":
            merge_target = (merged_into_household_reference
                            if merged_into_household_reference is not None
                            else hh.merged_into_household_reference)
            if not isinstance(merge_target, str) or not merge_target.strip():
                return _err("MERGE_TARGET_REQUIRED",
                            "household_status MERGED requires merged_into_household_reference "
                            "naming the surviving ACTIVE household.")
            if merge_target != hh.merged_into_household_reference:
                if merge_target == hh.household_reference:
                    return _err("MERGE_TARGET_INVALID",
                                "A household cannot be merged into itself.")
                survivor, err = self._household_or_error(merge_target)
                if err:
                    return err
                if survivor.household_status != "ACTIVE":
                    return _err("MERGE_TARGET_NOT_ACTIVE",
                                f"Survivor {merge_target} is {survivor.household_status}; "
                                "reopen it with update_household before merging into it.")
                stand, sub = self._standing(hh.household_reference, self._now())
                if sub is not None and sub.status == "ACTIVE":
                    return _err("MERGE_BLOCKED_ACTIVE_SUBSCRIPTION",
                                f"Household {household_reference} holds ACTIVE subscription "
                                f"{sub.subscription_reference}; call end_subscription before merging.")
                entitlement = self._governing_entitlement(hh.household_reference, self._now())
                if entitlement is not None and not entitlement.exchange_fee_applies:
                    return _err("MERGE_BLOCKED_CURRENT_ENTITLEMENT",
                                f"Household {household_reference} holds CURRENT fee-free entitlement "
                                f"{entitlement.entitlement_reference}; call set_exchange_entitlement "
                                "before merging.")
        else:
            if merged_into_household_reference is not None \
                    and not isinstance(merged_into_household_reference, str):
                return _err("INVALID_MERGE_TARGET",
                            "merged_into_household_reference must be a string or null.")
            if merged_into_household_reference is not None \
                    and merged_into_household_reference.strip():
                return _err(
                    "MERGE_TARGET_NOT_APPLICABLE",
                    f"merged_into_household_reference may only name a survivor when "
                    f"household_status is MERGED; household {household_reference} would be "
                    f"{target_status}. Supply household_status MERGED or omit the field.")
            merge_target = None

        now = self._now()
        changes: Dict[str, str] = {}
        if display_name is not None and display_name != hh.display_name:
            changes["display_name"] = f"{hh.display_name} -> {display_name}"
            hh.display_name = display_name
        if primary_contact_name is not None and primary_contact_name != hh.primary_contact_name:
            changes["primary_contact_name"] = f"{hh.primary_contact_name} -> {primary_contact_name}"
            hh.primary_contact_name = primary_contact_name
        if address is not None:
            for key, value in address.items():
                prior = getattr(hh, key)
                if prior != value:
                    changes[key] = f"{prior} -> {value}"
                    setattr(hh, key, value)
        if notes is not None and notes != hh.notes:
            changes["notes"] = "updated"
            hh.notes = notes
        if household_status is not None and household_status != hh.household_status:
            changes["household_status"] = f"{hh.household_status} -> {household_status}"
            hh.household_status = household_status
        if merge_target != hh.merged_into_household_reference:
            changes["merged_into_household_reference"] = (
                f"{hh.merged_into_household_reference} -> {merge_target}")
            hh.merged_into_household_reference = merge_target

        if not changes:
            return _err("NO_CHANGES",
                        "No supplied field differs from the stored household; nothing to write.")

        hh.record_version += 1
        hh.updated_at = now
        event_id = self._log(
            hh.household_reference,
            "HOUSEHOLD_MERGED" if target_status == "MERGED" else "HOUSEHOLD_CORRECTED",
            subject_type="HOUSEHOLD", subject_reference=hh.household_reference,
            reason_code=reason_code, changed_fields=changes)
        return {
            "success": True,
            "event_id": event_id,
            "household": self._household_public(hh),
            "record_version": hh.record_version,
            "changed_fields": sorted(changes.keys()),
        }

    # ---------------- contact destinations ----------------

    def _require_writable_household(self, household_reference: str):
        hh, err = self._household_or_error(household_reference)
        if err:
            return None, err
        if hh.household_status == "MERGED":
            return None, _err(
                "HOUSEHOLD_MERGED",
                f"Household {household_reference} was merged into "
                f"{hh.merged_into_household_reference}; record the fact on the survivor.")
        if hh.household_status == "CLOSED":
            return None, _err(
                "HOUSEHOLD_CLOSED",
                f"Household {household_reference} is CLOSED; reopen it with update_household "
                "before writing patron facts.")
        return hh, None

    def _next_channel_version(self, household_reference: str, channel_code: str) -> int:
        versions = [
            c.channel_version for c in self.config.contact_channels.values()
            if c.household_reference == household_reference and c.channel_code == channel_code
        ]
        return (max(versions) + 1) if versions else 1

    @tool
    def set_contact_channel(
        self,
        household_reference: str,
        channel_code: Literal["EMAIL", "SMS", "PHONE", "POST"],
        recipient_name: str,
        destination: str,
        is_primary: bool = False,
        note: Optional[str] = None,
    ) -> dict:
        """Record a new destination version for one channel, retiring the prior version.

        Args:
            household_reference: the household whose destination is corrected.
            channel_code: EMAIL, SMS, PHONE or POST.
            recipient_name: who in the household receives this channel.
            destination: new address or number; for POST give the full postal block.
            is_primary: mark this destination as the household's preferred one.
            note: optional note recorded with the version.

        Returns:
            dict with the new channel_version_id and channel_version, the retired
            channel_version_id it supersedes, and an unchanged_consent flag: consent is
            never re-validated or revived by a destination change.
        """
        hh, err = self._require_writable_household(household_reference)
        if err:
            return err
        if channel_code not in CHANNEL_CODES:
            return _err("UNKNOWN_CHANNEL",
                        f"Unknown channel code {channel_code!r}; known channels are {CHANNEL_CODES}.")
        if not isinstance(recipient_name, str) or not recipient_name.strip():
            return _err("INVALID_RECIPIENT_NAME", "recipient_name must be a non-empty string.")
        if not isinstance(destination, str) or destination == "":
            return _err("INVALID_DESTINATION", "destination must be a non-empty string.")
        if not isinstance(is_primary, bool):
            return _err("INVALID_IS_PRIMARY", "is_primary must be a boolean.")
        if note is not None and not isinstance(note, str):
            return _err("INVALID_NOTE", "note must be a string when supplied.")

        now = self._now()
        prior_active = self._active_channels(household_reference, channel_code)
        supersedes = prior_active[0].channel_version_id if prior_active else None

        if is_primary:
            for other in self.config.contact_channels.values():
                if other.household_reference == household_reference and other.is_primary:
                    other.is_primary = False

        cid = self._next_id("CHV", "contact_channel_seq", self.config.contact_channels)
        row = HouseholdContactChannel(
            channel_version_id=cid,
            household_reference=household_reference,
            channel_code=channel_code,
            recipient_name=recipient_name,
            destination=destination,
            is_primary=is_primary,
            status="ACTIVE",
            channel_version=self._next_channel_version(household_reference, channel_code),
            supersedes_channel_version=supersedes,
            recorded_at=now,
            note=note,
        )
        retired = []
        for prior in prior_active:
            prior.status = "RETIRED"
            retired.append(prior.channel_version_id)
        self.config.contact_channels[cid] = row

        governing = self._governing_consent(household_reference, channel_code, now)
        self._log(household_reference, "CONTACT_CHANNEL_RECORDED",
                  subject_type="CONTACT_CHANNEL", subject_reference=cid,
                  changed_fields={"destination": f"{supersedes} -> {destination}",
                                  "retired_versions": ",".join(retired) or "none"})
        return {
            "success": True,
            "channel": self._channel_public(row),
            "channel_version_id": cid,
            "superseded_channel_version_id": supersedes,
            "retired_channel_version_ids": retired,
            "governing_consent_version_id": governing.consent_version_id if governing else None,
            "consent_unchanged": True,
        }

    @tool
    def retire_contact_channel(
        self,
        household_reference: str,
        channel_code: Literal["EMAIL", "SMS", "PHONE", "POST"],
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Retire a channel's active destination so the channel reads MISSING_DESTINATION.

        Args:
            household_reference: the household whose destination is retired.
            channel_code: EMAIL, SMS, PHONE or POST.
            reason_code: mandatory short code explaining the retirement.
            note: optional note recorded with the retirement.

        Returns:
            dict with the retired channel_version_ids and the derived contactability for
            that channel, which now reports MISSING_DESTINATION while consent is untouched.
        """
        hh, err = self._require_writable_household(household_reference)
        if err:
            return err
        if channel_code not in CHANNEL_CODES:
            return _err("UNKNOWN_CHANNEL",
                        f"Unknown channel code {channel_code!r}; known channels are {CHANNEL_CODES}.")
        if not isinstance(reason_code, str) or not reason_code.strip():
            return _err("REASON_REQUIRED", "reason_code must be a non-empty string.")
        if note is not None and not isinstance(note, str):
            return _err("INVALID_NOTE", "note must be a string when supplied.")
        active = self._active_channels(household_reference, channel_code)
        if not active:
            return _err("NO_ACTIVE_DESTINATION",
                        f"Household {household_reference} has no ACTIVE {channel_code} "
                        "destination to retire.")
        retired = []
        for row in active:
            row.status = "RETIRED"
            retired.append(row.channel_version_id)
        self._log(household_reference, "CONTACT_CHANNEL_RETIRED",
                  subject_type="CONTACT_CHANNEL", subject_reference=retired[0],
                  reason_code=reason_code, note=note,
                  changed_fields={"status": "ACTIVE -> RETIRED"})
        ok, reasons, restriction_ids, destination, consent = self._evaluate(
            hh, channel_code, "MARKETING", self._now())
        return {
            "success": True,
            "household_reference": household_reference,
            "channel_code": channel_code,
            "retired_channel_version_ids": retired,
            "contactable": ok,
            "reasons": reasons,
            "restriction_ids": restriction_ids,
            "governing_consent_version_id": consent.consent_version_id if consent else None,
            "consent_unchanged": True,
        }

    # ---------------- marketing consent ----------------

    def _consent_head(self, household_reference: str, channel_code: str):
        rows = [
            cv for cv in self.config.consent_versions.values()
            if cv.household_reference == household_reference
            and cv.channel_code == channel_code
            and cv.consent_status != "CORRECTED"
        ]
        if not rows:
            return None
        rows.sort(key=lambda cv: (cv.version, _instant_value(cv.effective_at)))
        return rows[-1]

    def _next_consent_version(self, household_reference: str, channel_code: str) -> int:
        versions = [
            cv.version for cv in self.config.consent_versions.values()
            if cv.household_reference == household_reference and cv.channel_code == channel_code
        ]
        return (max(versions) + 1) if versions else 1

    @tool
    def record_marketing_consent(
        self,
        household_reference: str,
        channel_code: Literal["EMAIL", "SMS", "PHONE", "POST"],
        consent_status: Literal["GRANTED", "DECLINED"],
        consent_source: Literal["WEB_FORM", "BOX_OFFICE", "PHONE_REQUEST",
                               "PAPER_FORM", "SUBSCRIPTION_RENEWAL", "IMPORT"],
        evidence_reference: str,
        effective_at: str,
        expected_current_version_id: Optional[str] = None,
        correction_of_version_id: Optional[str] = None,
        consent_text_version: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record or supersede GRANTED or DECLINED marketing consent for one channel.

        Args:
            household_reference: the household granting or declining consent.
            channel_code: EMAIL, SMS, PHONE or POST.
            consent_status: GRANTED or DECLINED; use withdraw_marketing_consent to withdraw.
            consent_source: where the consent came from; required with evidence_reference.
            evidence_reference: form submission id, scanned form or box-office note id.
            effective_at: ISO-8601 instant the consent takes effect; a future instant is
                stored pending while the prior version keeps governing.
            expected_current_version_id: the governing consent_version_id the caller last
                read, or null when none existed; a mismatch is refused.
            correction_of_version_id: a version keyed against the wrong household or channel;
                it becomes CORRECTED, stays readable, and the new version replaces it.
            consent_text_version: which wording the patron accepted.
            note: optional note.

        Returns:
            dict with the new consent_version_id, version, effective_at, governing flag,
            the corrected and superseded version ids, and derived contactability on that
            channel.
        """
        hh, err = self._require_writable_household(household_reference)
        if err:
            return err
        if channel_code not in CHANNEL_CODES:
            return _err("UNKNOWN_CHANNEL",
                        f"Unknown channel code {channel_code!r}; known channels are {CHANNEL_CODES}.")
        if consent_status not in ("GRANTED", "DECLINED"):
            return _err("INVALID_CONSENT_STATUS",
                        "consent_status must be GRANTED or DECLINED.")
        if not isinstance(consent_source, str) or consent_source not in CONSENT_SOURCES:
            return _err("UNKNOWN_CONSENT_SOURCE",
                        f"consent_source must be one of {CONSENT_SOURCES}.")
        if not isinstance(evidence_reference, str) or not evidence_reference.strip():
            return _err("EVIDENCE_REQUIRED",
                        "evidence_reference is required for GRANTED or DECLINED consent.")
        instant = _parse_instant(effective_at) if isinstance(effective_at, str) else None
        if instant is None:
            return _err("INVALID_EFFECTIVE_AT",
                        "effective_at must be an ISO-8601 instant with an explicit UTC offset.")
        if consent_text_version is not None and not isinstance(consent_text_version, str):
            return _err("INVALID_CONSENT_TEXT_VERSION",
                        "consent_text_version must be a string when supplied.")
        if note is not None and not isinstance(note, str):
            return _err("INVALID_NOTE", "note must be a string when supplied.")
        if expected_current_version_id is not None and not isinstance(
                expected_current_version_id, str):
            return _err("INVALID_EXPECTED_VERSION",
                        "expected_current_version_id must be a string or null.")

        corrected = None
        if correction_of_version_id is not None:
            if not isinstance(correction_of_version_id, str):
                return _err("INVALID_CORRECTION_REFERENCE",
                            "correction_of_version_id must be a string when supplied.")
            corrected = self.config.consent_versions.get(correction_of_version_id)
            if corrected is None:
                return _err("CONSENT_VERSION_UNKNOWN",
                            f"No consent version {correction_of_version_id!r}.")
            if corrected.consent_status == "CORRECTED":
                return _err("CONSENT_ALREADY_CORRECTED",
                            f"Consent version {correction_of_version_id} is already CORRECTED.")

        head = self._consent_head(household_reference, channel_code)
        head_id = head.consent_version_id if head else None
        if expected_current_version_id is not None or head_id is not None:
            if expected_current_version_id != head_id:
                return _err("CONSENT_VERSION_CONFLICT",
                            f"Household {household_reference} channel {channel_code} currently "
                            f"rests on consent version {head_id}; the caller expected "
                            f"{expected_current_version_id}. Re-read with get_household and retry.")

        now = self._now()
        new_version = self._next_consent_version(household_reference, channel_code)
        supersedes = None
        if corrected is not None and corrected.household_reference == household_reference \
                and corrected.channel_code == channel_code:
            supersedes = head_id
        elif corrected is None:
            supersedes = head_id

        cid = self._next_id("CV", "consent_seq", self.config.consent_versions)
        row = MarketingConsentVersion(
            consent_version_id=cid,
            household_reference=household_reference,
            channel_code=channel_code,
            version=new_version,
            consent_status=consent_status,
            consent_source=consent_source,
            evidence_reference=evidence_reference,
            consent_text_version=consent_text_version,
            effective_at=instant,
            recorded_at=now,
            recorded_by="patron_services_coordinator",
            supersedes_version_id=supersedes,
            correction_of_version_id=correction_of_version_id,
            note=note,
        )
        if corrected is not None:
            corrected.consent_status = "CORRECTED"
            if corrected.superseded_by_version_id is None:
                corrected.superseded_by_version_id = cid
        self.config.consent_versions[cid] = row

        self._log(household_reference, "CONSENT_RECORDED",
                  subject_type="CONSENT_VERSION", subject_reference=cid,
                  reason_code=("CORRECTION" if corrected is not None else None), note=note,
                  changed_fields={"consent_status": f"->{consent_status}",
                                  "channel_code": f"->{channel_code}",
                                  "effective_at": f"->{instant}"})
        if corrected is not None:
            self._log(corrected.household_reference, "CONSENT_CORRECTED",
                      subject_type="CONSENT_VERSION",
                      subject_reference=corrected.consent_version_id,
                      note=f"disavowed and replaced by {cid}",
                      changed_fields={"consent_status": "->CORRECTED"})

        governing = self._governing_consent(household_reference, channel_code, now)
        ok, reasons, restriction_ids, destination, _ = self._evaluate(
            hh, channel_code, "MARKETING", now)
        return {
            "success": True,
            "consent": self._consent_public(row),
            "consent_version_id": cid,
            "version": new_version,
            "effective_at": instant,
            "governing": governing is not None and governing.consent_version_id == cid,
            "supersedes_version_id": supersedes,
            "corrected_version_id": correction_of_version_id,
            "contactable": ok,
            "suppression_reasons": reasons,
            "restriction_ids": restriction_ids,
        }

    @tool
    def withdraw_marketing_consent(
        self,
        household_reference: str,
        channel: Literal["ALL_CHANNELS", "EMAIL", "SMS", "PHONE", "POST"],
        consent_source: Literal["WEB_FORM", "BOX_OFFICE", "PHONE_REQUEST",
                               "PAPER_FORM", "SUBSCRIPTION_RENEWAL", "IMPORT"],
        evidence_reference: str,
        effective_at: str,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record the patron's consent withdrawal for one channel or all channels.

        Args:
            household_reference: the household withdrawing consent.
            channel: EMAIL, SMS, PHONE, POST or ALL_CHANNELS for every channel that
                carries consent history.
            consent_source: where the withdrawal came from.
            evidence_reference: the unsubscribe submission id or written request id.
            effective_at: ISO-8601 instant the withdrawal takes effect; a future instant
                keeps the prior version governing until then.
            reason_code: optional short code, e.g. PATRON_REQUEST.
            note: optional note.

        Returns:
            dict with the WITHDRAWN consent_version_ids issued, the effective_at and the
            per-channel derived contactability, which reports CONSENT_WITHDRAWN.
        """
        hh, err = self._require_writable_household(household_reference)
        if err:
            return err
        if channel not in ("ALL_CHANNELS",) + tuple(CHANNEL_CODES):
            return _err("UNKNOWN_CHANNEL",
                        f"channel must be ALL_CHANNELS or one of {CHANNEL_CODES}.")
        if not isinstance(consent_source, str) or consent_source not in CONSENT_SOURCES:
            return _err("UNKNOWN_CONSENT_SOURCE",
                        f"consent_source must be one of {CONSENT_SOURCES}.")
        if not isinstance(evidence_reference, str) or not evidence_reference.strip():
            return _err("EVIDENCE_REQUIRED",
                        "evidence_reference is required to withdraw consent.")
        instant = _parse_instant(effective_at) if isinstance(effective_at, str) else None
        if instant is None:
            return _err("INVALID_EFFECTIVE_AT",
                        "effective_at must be an ISO-8601 instant with an explicit UTC offset.")
        if note is not None and not isinstance(note, str):
            return _err("INVALID_NOTE", "note must be a string when supplied.")

        targets = list(CHANNEL_CODES) if channel == "ALL_CHANNELS" else [channel]
        candidates = []
        for code in targets:
            history = [
                cv for cv in self.config.consent_versions.values()
                if cv.household_reference == household_reference
                and cv.channel_code == code
                and cv.consent_status != "CORRECTED"
            ]
            if history:
                candidates.append(code)
        if not candidates:
            return _err("NO_CONSENT_ON_RECORD",
                        f"Household {household_reference} has no consent version on record for "
                        f"{channel}; nothing to withdraw.")

        now = self._now()
        created = []
        for code in candidates:
            head = self._consent_head(household_reference, code)
            cid = self._next_id("CV", "consent_seq", self.config.consent_versions)
            row = MarketingConsentVersion(
                consent_version_id=cid,
                household_reference=household_reference,
                channel_code=code,
                version=self._next_consent_version(household_reference, code),
                consent_status="WITHDRAWN",
                consent_source=consent_source,
                evidence_reference=evidence_reference,
                effective_at=instant,
                recorded_at=now,
                recorded_by="patron_services_coordinator",
                supersedes_version_id=head.consent_version_id if head else None,
                reason_code=reason_code,
                note=note,
            )
            if head is not None:
                head.superseded_by_version_id = cid
            self.config.consent_versions[cid] = row
            created.append(row)
            self._log(household_reference, "CONSENT_WITHDRAWN",
                      subject_type="CONSENT_VERSION", subject_reference=cid,
                      reason_code=reason_code, note=note,
                      changed_fields={"consent_status": "->WITHDRAWN",
                                      "channel_code": f"->{code}",
                                      "effective_at": f"->{instant}"})

        results = []
        for code in candidates:
            ok, reasons, restriction_ids, destination, consent = self._evaluate(
                hh, code, "MARKETING", now)
            results.append({
                "channel_code": code,
                "contactable": ok,
                "suppression_reasons": reasons,
                "restriction_ids": restriction_ids,
            })
        return {
            "success": True,
            "household_reference": household_reference,
            "effective_at": instant,
            "withdrawn_channel_codes": candidates,
            "consent_version_ids": [row.consent_version_id for row in created],
            "consent_versions": [self._consent_public(row) for row in created],
            "channels": results,
        }

    # ---------------- restrictions ----------------

    def _covers(self, scope: str, channel_code: str) -> bool:
        return scope == "ALL_CHANNELS" or scope == channel_code

    def _restriction_effect(self, hh, restriction, channels: List[str]) -> List[dict]:
        out = []
        for code in channels:
            if not self._covers(restriction.scope, code):
                continue
            ok, reasons, restriction_ids, destination, consent = self._evaluate(
                hh, code, "MARKETING", self._now())
            out.append({
                "channel_code": code,
                "contactable": ok,
                "suppression_reasons": reasons,
                "restriction_ids": restriction_ids,
            })
        return out

    @tool
    def record_opt_out(
        self,
        household_reference: str,
        scope: Literal["ALL_CHANNELS", "EMAIL", "SMS", "PHONE", "POST"],
        reason_code: Literal["PATRON_REQUEST", "UNSUBSCRIBE_LINK", "COMPLAINT"],
        source: str,
        evidence_reference: str,
        stated_at: str,
        note: Optional[str] = None,
    ) -> dict:
        """Record a patron-initiated opt-out effective immediately at the stated instant.

        Args:
            household_reference: the household opting out.
            scope: ALL_CHANNELS or a single EMAIL, SMS, PHONE or POST channel.
            reason_code: PATRON_REQUEST, UNSUBSCRIBE_LINK or COMPLAINT.
            source: where the opt-out arrived, e.g. WEB_FORM or BOX_OFFICE.
            evidence_reference: the submission, call or note id proving the request.
            stated_at: ISO-8601 instant the patron stated the opt-out; it takes effect at
                once and a later instant than current_time is refused as STATED_AT_IN_FUTURE.
            note: optional note.

        Returns:
            dict with the restriction_id, its effective_from and status ACTIVE, and the
            resulting per-channel contactability. Consent versions are left untouched.
        """
        hh, err = self._household_or_error(household_reference)
        if err:
            return err
        if scope not in ("ALL_CHANNELS",) + tuple(CHANNEL_CODES):
            return _err("INVALID_SCOPE",
                        f"scope must be ALL_CHANNELS or one of {CHANNEL_CODES}.")
        if reason_code not in OPT_OUT_REASONS:
            return _err("INVALID_REASON_CODE",
                        f"reason_code must be one of {OPT_OUT_REASONS}.")
        if not isinstance(source, str) or not source.strip():
            return _err("SOURCE_REQUIRED", "source must be a non-empty string.")
        if not isinstance(evidence_reference, str) or not evidence_reference.strip():
            return _err("EVIDENCE_REQUIRED", "evidence_reference is required for an opt-out.")
        if note is not None and not isinstance(note, str):
            return _err("INVALID_NOTE", "note must be a string when supplied.")
        stated = _parse_instant(stated_at) if isinstance(stated_at, str) else None
        if stated is None:
            return _err("INVALID_STATED_AT",
                        "stated_at must be an ISO-8601 instant with an explicit UTC offset.")
        if _instant_value(stated) > _instant_value(self._now()):
            return _err("STATED_AT_IN_FUTURE",
                        f"stated_at {stated_at} is later than the current instant "
                        f"{self._now()}; a patron opt-out is effective immediately.")

        rid = self._next_id("RS", "restriction_seq", self.config.restrictions)
        row = ContactRestriction(
            restriction_id=rid,
            household_reference=household_reference,
            restriction_type="OPT_OUT",
            scope=scope,
            reason_code=reason_code,
            source=source,
            evidence_reference=evidence_reference,
            stated_at=stated,
            effective_from=stated,
            status="ACTIVE",
            recorded_by="patron_services_coordinator",
            note=note,
        )
        self.config.restrictions[rid] = row
        self._log(household_reference, "OPT_OUT_RECORDED",
                  subject_type="RESTRICTION", subject_reference=rid,
                  reason_code=reason_code, note=note,
                  changed_fields={"status": "->ACTIVE", "scope": f"->{scope}",
                                  "effective_from": f"->{stated}"})
        targets = list(CHANNEL_CODES) if scope == "ALL_CHANNELS" else [scope]
        return {
            "success": True,
            "restriction": self._restriction_public(row),
            "restriction_id": rid,
            "effective_from": stated,
            "channels": self._restriction_effect(hh, row, targets),
            "consent_unchanged": True,
        }

    @tool
    def withdraw_opt_out(
        self,
        restriction_id: str,
        reason_code: Literal["PATRON_REQUEST", "WRONG_HOUSEHOLD", "ERROR", "RESCINDED"],
        withdrawal_evidence_reference: str,
        note: Optional[str] = None,
    ) -> dict:
        """Retire an active opt-out without restoring marketing consent.

        Args:
            restriction_id: the opt-out restriction to withdraw, e.g. RS-1001.
            reason_code: PATRON_REQUEST, WRONG_HOUSEHOLD, ERROR or RESCINDED.
            withdrawal_evidence_reference: the rescission or correction evidence id.
            note: optional note.

        Returns:
            dict with the WITHDRAWN restriction and the per-channel contactability after
            the clear, which stays suppressed unless a GRANTED consent version still governs.
        """
        row = self.config.restrictions.get(restriction_id) if isinstance(
            restriction_id, str) else None
        if row is None:
            return _err("RESTRICTION_UNKNOWN",
                        f"No restriction with id {restriction_id!r}.")
        if row.restriction_type != "OPT_OUT":
            return _err("NOT_AN_OPT_OUT",
                        f"Restriction {restriction_id} is a {row.restriction_type}; "
                        "use clear_do_not_contact_flag.")
        if row.status != "ACTIVE":
            return _err("RESTRICTION_NOT_ACTIVE",
                        f"Restriction {restriction_id} is already {row.status}.")
        if reason_code not in ("PATRON_REQUEST", "WRONG_HOUSEHOLD", "ERROR", "RESCINDED"):
            return _err("INVALID_REASON_CODE",
                        "reason_code must be PATRON_REQUEST, WRONG_HOUSEHOLD, ERROR or RESCINDED.")
        if not isinstance(withdrawal_evidence_reference, str) \
                or not withdrawal_evidence_reference.strip():
            return _err("EVIDENCE_REQUIRED",
                        "withdrawal_evidence_reference is required to withdraw an opt-out.")
        if note is not None and not isinstance(note, str):
            return _err("INVALID_NOTE", "note must be a string when supplied.")
        hh, err = self._household_or_error(row.household_reference)
        if err:
            return err

        now = self._now()
        row.status = "WITHDRAWN"
        row.withdrawn_at = now
        row.withdrawal_evidence_reference = withdrawal_evidence_reference
        if note is not None:
            row.note = note
        self._log(row.household_reference, "OPT_OUT_WITHDRAWN",
                  subject_type="RESTRICTION", subject_reference=restriction_id,
                  reason_code=reason_code, note=note,
                  changed_fields={"status": "ACTIVE -> WITHDRAWN",
                                  "withdrawn_at": f"->{now}"})
        targets = list(CHANNEL_CODES) if row.scope == "ALL_CHANNELS" else [row.scope]
        channels = []
        for code in targets:
            ok, reasons, restriction_ids, destination, consent = self._evaluate(
                hh, code, "MARKETING", now)
            channels.append({
                "channel_code": code,
                "contactable": ok,
                "suppression_reasons": reasons,
                "restriction_ids": restriction_ids,
                "governing_consent_version_id": consent.consent_version_id if consent else None,
            })
        return {
            "success": True,
            "restriction": self._restriction_public(row),
            "restriction_id": restriction_id,
            "channels": channels,
            "consent_restored": False,
        }

    @tool
    def set_do_not_contact_flag(
        self,
        household_reference: str,
        scope: Literal["ALL_CHANNELS", "EMAIL", "SMS", "PHONE", "POST"],
        reason_code: Literal["DECEASED", "COMPLAINT", "LEGAL_HOLD",
                             "DUPLICATE_RECORD", "STAFF_REQUEST"],
        source: str,
        effective_from: str,
        evidence_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Set a staff or legal do-not-contact flag for all channels or one channel.

        Args:
            household_reference: the household being flagged.
            scope: ALL_CHANNELS or a single EMAIL, SMS, PHONE or POST channel.
            reason_code: DECEASED, COMPLAINT, LEGAL_HOLD, DUPLICATE_RECORD or STAFF_REQUEST.
            source: who set the flag, e.g. PATRON_SERVICES or LEGAL.
            effective_from: ISO-8601 instant the flag starts to apply; a future instant is
                stored and takes effect then.
            evidence_reference: authority or case id; strongly recommended and required
                later to clear a DECEASED or LEGAL_HOLD flag.
            note: optional note.

        Returns:
            dict with the restriction_id, its status and effective_from, and the resulting
            per-channel contactability. A DECEASED or LEGAL_HOLD flag also blocks the
            exchange entitlement read.
        """
        hh, err = self._household_or_error(household_reference)
        if err:
            return err
        if scope not in ("ALL_CHANNELS",) + tuple(CHANNEL_CODES):
            return _err("INVALID_SCOPE",
                        f"scope must be ALL_CHANNELS or one of {CHANNEL_CODES}.")
        if reason_code not in DNC_REASONS:
            return _err("INVALID_REASON_CODE",
                        f"reason_code must be one of {DNC_REASONS}.")
        if not isinstance(source, str) or not source.strip():
            return _err("SOURCE_REQUIRED", "source must be a non-empty string.")
        if evidence_reference is not None and not isinstance(evidence_reference, str):
            return _err("INVALID_EVIDENCE_REFERENCE",
                        "evidence_reference must be a string when supplied.")
        if note is not None and not isinstance(note, str):
            return _err("INVALID_NOTE", "note must be a string when supplied.")
        effective = _parse_instant(effective_from) if isinstance(effective_from, str) else None
        if effective is None:
            return _err("INVALID_EFFECTIVE_FROM",
                        "effective_from must be an ISO-8601 instant with an explicit UTC offset.")

        rid = self._next_id("RS", "restriction_seq", self.config.restrictions)
        row = ContactRestriction(
            restriction_id=rid,
            household_reference=household_reference,
            restriction_type="DO_NOT_CONTACT",
            scope=scope,
            reason_code=reason_code,
            source=source,
            evidence_reference=evidence_reference,
            effective_from=effective,
            status="ACTIVE",
            recorded_by="patron_services_coordinator",
            note=note,
        )
        self.config.restrictions[rid] = row
        self._log(household_reference, "DNC_SET",
                  subject_type="RESTRICTION", subject_reference=rid,
                  reason_code=reason_code, note=note,
                  changed_fields={"status": "->ACTIVE", "scope": f"->{scope}",
                                  "effective_from": f"->{effective}"})
        targets = list(CHANNEL_CODES) if scope == "ALL_CHANNELS" else [scope]
        return {
            "success": True,
            "restriction": self._restriction_public(row),
            "restriction_id": rid,
            "effective_from": effective,
            "blocks_exchange_entitlement": reason_code in AUTHORITY_REQUIRED_DNC,
            "channels": self._restriction_effect(hh, row, targets),
            "consent_unchanged": True,
        }

    @tool
    def clear_do_not_contact_flag(
        self,
        restriction_id: str,
        reason_code: str,
        withdrawal_evidence_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Clear a mistaken or lifted do-not-contact flag without restoring consent.

        Args:
            restriction_id: the do-not-contact restriction to clear, e.g. RS-1002.
            reason_code: why the flag is cleared, e.g. STAFF_REQUEST or RESCINDED.
            withdrawal_evidence_reference: the authority naming who may clear it; required
                when clearing a DECEASED or LEGAL_HOLD flag.
            note: optional note.

        Returns:
            dict with the WITHDRAWN restriction and the per-channel contactability after
            the clear; consent is never recreated by clearing a flag.
        """
        row = self.config.restrictions.get(restriction_id) if isinstance(
            restriction_id, str) else None
        if row is None:
            return _err("RESTRICTION_UNKNOWN", f"No restriction with id {restriction_id!r}.")
        if row.restriction_type != "DO_NOT_CONTACT":
            return _err("NOT_A_DO_NOT_CONTACT_FLAG",
                        f"Restriction {restriction_id} is an {row.restriction_type}; "
                        "use withdraw_opt_out.")
        if row.status != "ACTIVE":
            return _err("RESTRICTION_NOT_ACTIVE",
                        f"Restriction {restriction_id} is already {row.status}.")
        if not isinstance(reason_code, str) or not reason_code.strip():
            return _err("REASON_REQUIRED", "reason_code must be a non-empty string.")
        if row.reason_code in AUTHORITY_REQUIRED_DNC:
            if not isinstance(withdrawal_evidence_reference, str) \
                    or not withdrawal_evidence_reference.strip():
                return _err("AUTHORITY_EVIDENCE_REQUIRED",
                            f"Clearing a {row.reason_code} flag requires "
                            "withdrawal_evidence_reference naming the authority.")
        if withdrawal_evidence_reference is not None and not isinstance(
                withdrawal_evidence_reference, str):
            return _err("INVALID_EVIDENCE_REFERENCE",
                        "withdrawal_evidence_reference must be a string when supplied.")
        if note is not None and not isinstance(note, str):
            return _err("INVALID_NOTE", "note must be a string when supplied.")
        hh, err = self._household_or_error(row.household_reference)
        if err:
            return err

        now = self._now()
        row.status = "WITHDRAWN"
        row.withdrawn_at = now
        row.withdrawal_evidence_reference = withdrawal_evidence_reference
        if note is not None:
            row.note = note
        self._log(row.household_reference, "DNC_CLEARED",
                  subject_type="RESTRICTION", subject_reference=restriction_id,
                  reason_code=reason_code, note=note,
                  changed_fields={"status": "ACTIVE -> WITHDRAWN",
                                  "withdrawn_at": f"->{now}"})
        targets = list(CHANNEL_CODES) if row.scope == "ALL_CHANNELS" else [row.scope]
        channels = []
        for code in targets:
            ok, reasons, restriction_ids, destination, consent = self._evaluate(
                hh, code, "MARKETING", now)
            channels.append({
                "channel_code": code,
                "contactable": ok,
                "suppression_reasons": reasons,
                "restriction_ids": restriction_ids,
                "governing_consent_version_id": consent.consent_version_id if consent else None,
            })
        return {
            "success": True,
            "restriction": self._restriction_public(row),
            "restriction_id": restriction_id,
            "channels": channels,
            "consent_restored": False,
        }

    # ---------------- campaign audience read ----------------

    @tool
    def list_contactable_households(
        self,
        purpose: Literal["MARKETING", "SERVICE"] = "MARKETING",
        channels: Optional[List[str]] = None,
        as_of: Optional[str] = None,
        standing: Optional[Literal["SUBSCRIBER_ACTIVE", "SUBSCRIBER_LAPSED", "NON_SUBSCRIBER"]] = None,
        tier_code: Optional[Literal["BENEFACTOR", "PREMIUM", "STANDARD", "BASIC"]] = None,
        include_suppressed: bool = True,
        limit: int = 100,
        offset: int = 0,
    ) -> dict:
        """Campaign audience read: every in-scope household with per-channel contactability.

        Args:
            purpose: MARKETING needs a governing GRANTED consent per channel; SERVICE does not
                need marketing consent but still honours restrictions and destinations.
            channels: subset of EMAIL, SMS, PHONE, POST; defaults to all four.
            as_of: ISO-8601 instant, defaults to the current instant; later is refused.
            standing: restrict scope to one subscription standing at as_of.
            tier_code: restrict scope to the current subscription tier.
            include_suppressed: include households with no contactable requested channel
                (default true) so suppression is reported rather than silent.
            limit: page size, 1-200.
            offset: zero-based index of the first household in the ordered result.

        Returns:
            dict with evaluated_at, scope counts, suppressed_by_reason, and households each
            with standing, tier, contactable_channels with destination and consent_version_id,
            plus suppressed channel reasons and restriction_ids.
        """
        at, err = self._resolve_as_of(as_of)
        if err:
            return err
        if purpose not in CONTACT_PURPOSES:
            return _err("INVALID_PURPOSE",
                        f"purpose must be one of {CONTACT_PURPOSES}; got {purpose!r}.")
        for label, value, allowed in (
            ("standing", standing, STANDING_VALUES),
            ("tier_code", tier_code, sorted(TIER_BENEFIT)),
        ):
            if value is not None and value not in allowed:
                return _err("INVALID_FILTER",
                            f"{label} must be one of {allowed} when supplied; got {value!r}.")
        codes, err = self._channels_param(channels)
        if err:
            return err
        if not isinstance(include_suppressed, bool):
            return _err("INVALID_INCLUDE_SUPPRESSED", "include_suppressed must be a boolean.")
        for label, value in (("limit", limit), ("offset", offset)):
            if not isinstance(value, int) or isinstance(value, bool):
                return _err("INVALID_PAGINATION", f"{label} must be an integer.")
        if limit < 1 or limit > 200:
            return _err("INVALID_PAGINATION", "limit must be between 1 and 200.")
        if offset < 0:
            return _err("INVALID_PAGINATION", "offset must be zero or greater.")

        scoped = []
        for hh in self.config.households.values():
            stand, sub = self._standing(hh.household_reference, at)
            if standing is not None and stand != standing:
                continue
            if tier_code is not None and (sub is None or sub.tier_code != tier_code):
                continue
            scoped.append(hh)
        scoped.sort(key=lambda h: h.household_reference)

        rows = []
        contactable_count = 0
        suppressed_by_reason: Dict[str, int] = {}
        for hh in scoped:
            payload = self._contactability_payload(hh, purpose, codes, at)
            if payload["contactable"]:
                contactable_count += 1
            elif payload["suppressed_channels"]:
                reason = payload["suppressed_channels"][0]["primary_reason"]
                suppressed_by_reason[reason] = suppressed_by_reason.get(reason, 0) + 1
            rows.append(payload)

        visible = [r for r in rows if include_suppressed or r["contactable"]]
        page = visible[offset:offset + limit]
        next_offset = offset + limit
        return {
            "success": True,
            "evaluated_at": at,
            "purpose": purpose,
            "channels": codes,
            "total_in_scope": len(scoped),
            "contactable_households": contactable_count,
            "suppressed_households": len(scoped) - contactable_count,
            "suppressed_by_reason": suppressed_by_reason,
            "count": len(page),
            "offset": offset,
            "limit": limit,
            "has_more": next_offset < len(visible),
            "next_offset": next_offset if next_offset < len(visible) else None,
            "households": page,
        }

    # ---------------- subscriptions and entitlements ----------------

    def _entitlement_reference_for(self, household_reference: str) -> str:
        used = {
            e.entitlement_reference for e in self.config.entitlements.values()
            if e.household_reference != household_reference
        }
        digits = household_reference.split("-")[-1]
        candidate = f"ENT-{digits}"
        while candidate in used:
            digits = str(int(digits) + 1) if digits.isdigit() else digits + "A"
            candidate = f"ENT-{digits}"
        return candidate

    def _subscription_reference_for(self, household_reference: str) -> str:
        head = self._standing(household_reference, self._now())[1]
        if head is not None:
            return head.subscription_reference
        used = {
            s.subscription_reference for s in self.config.subscriptions.values()
            if s.household_reference != household_reference
        }
        digits = household_reference.split("-")[-1]
        candidate = f"SUB-{digits}"
        while candidate in used:
            digits = str(int(digits) + 1) if digits.isdigit() else digits + "A"
            candidate = f"SUB-{digits}"
        return candidate

    def _next_subscription_version(self, subscription_reference: str) -> int:
        versions = [
            s.version for s in self.config.subscriptions.values()
            if s.subscription_reference == subscription_reference
        ]
        return (max(versions) + 1) if versions else 1

    def _write_entitlement(self, household_reference: str, code: str, basis_type: str,
                           basis_subscription_reference, effective_from: str,
                           reason_code, supersedes_id) -> ExchangeEntitlementVersion:
        now = self._now()
        versions = self._entitlement_versions(household_reference)
        effective_now = _instant_value(effective_from) <= _instant_value(now)
        if effective_now:
            for prior in versions:
                if prior.status in ("CURRENT", "PENDING") \
                        and _instant_value(prior.effective_from) <= _instant_value(now):
                    prior.status = "SUPERSEDED"
        reference = versions[-1].entitlement_reference if versions \
            else self._entitlement_reference_for(household_reference)
        version = (max(e.version for e in versions) + 1) if versions else 1
        eid = self._next_id("EV", "entitlement_seq", self.config.entitlements)
        row = ExchangeEntitlementVersion(
            entitlement_version_id=eid,
            entitlement_reference=reference,
            household_reference=household_reference,
            version=version,
            entitlement_code=code,
            exchange_fee_applies=(code != "FREE_UNLIMITED_EXCHANGE"),
            basis_type=basis_type,
            basis_subscription_reference=basis_subscription_reference,
            effective_from=effective_from,
            status=("CURRENT" if effective_now else "PENDING"),
            supersedes_version_id=supersedes_id,
            reason_code=reason_code,
            recorded_at=now,
        )
        self.config.entitlements[eid] = row
        return row

    @tool
    def record_subscription(
        self,
        household_reference: str,
        package_code: Literal["FULL_SEASON_6PLAY", "MAINSTAGE_4PLAY", "STUDIO_3PLAY", "FLEX_PASS"],
        tier_code: Literal["BENEFACTOR", "PREMIUM", "STANDARD", "BASIC"],
        started_on: str,
        ends_on: str,
        ticket_quantity: int,
        status: Literal["ACTIVE", "LAPSED"] = "ACTIVE",
        effective_from: Optional[str] = None,
        renewal_of_subscription_reference: Optional[str] = None,
        reason_code: Optional[str] = None,
        entitlement_after_end: Optional[Literal["FEE_APPLIES_EXCHANGE", "REFUND_ONLY"]] = None,
    ) -> dict:
        """Record or supersede a household's season subscription and its entitlement.

        Args:
            household_reference: the subscribing household.
            package_code: FULL_SEASON_6PLAY, MAINSTAGE_4PLAY, STUDIO_3PLAY or FLEX_PASS.
            tier_code: BENEFACTOR, PREMIUM, STANDARD or BASIC; the tier sets the exchange benefit.
            started_on: YYYY-MM-DD subscription start within the 2026 summer-fall season.
            ends_on: YYYY-MM-DD subscription end, not before started_on.
            ticket_quantity: whole tickets per production, at least 1.
            status: ACTIVE (default) or LAPSED; LAPSED requires entitlement_after_end.
            effective_from: ISO-8601 instant this version applies from; defaults to now.
            renewal_of_subscription_reference: prior season's subscription reference, if any.
            reason_code: optional short code for the version.
            entitlement_after_end: FEE_APPLIES_EXCHANGE or REFUND_ONLY, required when status
                is LAPSED.

        Returns:
            dict with subscription_reference, version, the stored version, and the derived
            entitlement version with entitlement_code and exchange_fee_applies.
        """
        hh, err = self._require_writable_household(household_reference)
        if err:
            return err
        if package_code not in PACKAGE_CODES:
            return _err("UNKNOWN_PACKAGE_CODE", f"package_code must be one of {PACKAGE_CODES}.")
        if tier_code not in TIER_BENEFIT:
            return _err("UNKNOWN_TIER_CODE",
                        f"tier_code must be one of {sorted(TIER_BENEFIT)}.")
        if status not in ("ACTIVE", "LAPSED"):
            return _err("INVALID_SUBSCRIPTION_STATUS",
                        "status must be ACTIVE or LAPSED; use end_subscription for other ends.")
        start = _parse_date(started_on) if isinstance(started_on, str) else None
        end = _parse_date(ends_on) if isinstance(ends_on, str) else None
        if start is None:
            return _err("INVALID_STARTED_ON", "started_on must be a YYYY-MM-DD calendar date.")
        if end is None:
            return _err("INVALID_ENDS_ON", "ends_on must be a YYYY-MM-DD calendar date.")
        if end < start:
            return _err("INVALID_SUBSCRIPTION_WINDOW",
                        f"ends_on {end} is before started_on {start}.")
        if not isinstance(ticket_quantity, int) or isinstance(ticket_quantity, bool) \
                or ticket_quantity < 1:
            return _err("INVALID_TICKET_QUANTITY",
                        "ticket_quantity must be a whole number of at least 1.")
        if renewal_of_subscription_reference is not None and not isinstance(
                renewal_of_subscription_reference, str):
            return _err("INVALID_RENEWAL_REFERENCE",
                        "renewal_of_subscription_reference must be a string when supplied.")
        if reason_code is not None and not isinstance(reason_code, str):
            return _err("INVALID_REASON_CODE", "reason_code must be a string when supplied.")
        if entitlement_after_end is not None and entitlement_after_end not in (
                "FEE_APPLIES_EXCHANGE", "REFUND_ONLY"):
            return _err("ENTITLEMENT_DECISION_REQUIRED",
                        "entitlement_after_end must be FEE_APPLIES_EXCHANGE or REFUND_ONLY "
                        "when supplied.")
        if status == "LAPSED" and entitlement_after_end not in (
                "FEE_APPLIES_EXCHANGE", "REFUND_ONLY"):
            return _err("ENTITLEMENT_DECISION_REQUIRED",
                        "A LAPSED subscription requires entitlement_after_end of "
                        "FEE_APPLIES_EXCHANGE or REFUND_ONLY.")
        if effective_from is None:
            effective = self._now()
        else:
            effective = _parse_instant(effective_from) if isinstance(effective_from, str) else None
            if effective is None:
                return _err("INVALID_EFFECTIVE_FROM",
                            "effective_from must be an ISO-8601 instant with an explicit UTC offset.")

        now = self._now()
        reference = self._subscription_reference_for(household_reference)
        head = self._standing(household_reference, now)[1]
        if head is not None:
            reference = head.subscription_reference
        version = self._next_subscription_version(reference)
        prior_same = [
            s for s in self.config.subscriptions.values()
            if s.subscription_reference == reference
        ]
        prior_same.sort(key=lambda s: s.version)
        supersedes = prior_same[-1].subscription_version_id if prior_same else None

        sid = self._next_id("SV", "subscription_seq", self.config.subscriptions)
        row = SubscriptionVersion(
            subscription_version_id=sid,
            subscription_reference=reference,
            household_reference=household_reference,
            version=version,
            package_code=package_code,
            tier_code=tier_code,
            status=status,
            started_on=start,
            ends_on=end,
            ticket_quantity=ticket_quantity,
            renewal_of_subscription_reference=renewal_of_subscription_reference,
            effective_from=effective,
            supersedes_version_id=supersedes,
            reason_code=reason_code,
            recorded_at=now,
        )
        if status == "ACTIVE":
            code = TIER_BENEFIT[tier_code]
            basis_type = "SUBSCRIPTION"
            basis_reference = reference
        else:
            code = entitlement_after_end
            basis_type = "SINGLE_TICKET_POLICY"
            basis_reference = None
        prior_entitlement = self._governing_entitlement(household_reference, now)
        self.config.subscriptions[sid] = row
        entitlement = self._write_entitlement(
            household_reference, code, basis_type, basis_reference, effective, reason_code,
            prior_entitlement.entitlement_version_id if prior_entitlement else None)
        self._log(household_reference, "SUBSCRIPTION_RECORDED",
                  subject_type="SUBSCRIPTION_VERSION", subject_reference=sid,
                  reason_code=reason_code,
                  changed_fields={"status": f"->{status}", "tier_code": f"->{tier_code}",
                                  "effective_from": f"->{effective}"})
        self._log(household_reference, "ENTITLEMENT_SET",
                  subject_type="ENTITLEMENT_VERSION",
                  subject_reference=entitlement.entitlement_version_id,
                  reason_code=reason_code,
                  changed_fields={"entitlement_code": f"->{code}"})
        return {
            "success": True,
            "household_reference": household_reference,
            "subscription_reference": reference,
            "version": version,
            "subscription": self._subscription_public(row),
            "standing": self._standing(household_reference, now)[0],
            "entitlement": self._entitlement_public(entitlement),
        }

    @tool
    def end_subscription(
        self,
        household_reference: str,
        effective_on: str,
        reason_code: str,
        entitlement_after_end: Literal["FEE_APPLIES_EXCHANGE", "REFUND_ONLY",
                                       "RETAIN_UNTIL_TERM_END"],
        status: Literal["ENDED", "CANCELLED", "LAPSED"] = "ENDED",
        note: Optional[str] = None,
    ) -> dict:
        """End, cancel or lapse a subscription and write the post-subscription entitlement.

        Args:
            household_reference: the household whose subscription ends.
            effective_on: YYYY-MM-DD date the change takes effect; a later date keeps the
                current subscription and entitlement in force until then.
            reason_code: mandatory short code for the ending.
            entitlement_after_end: FEE_APPLIES_EXCHANGE or REFUND_ONLY to replace the
                subscriber benefit, or RETAIN_UNTIL_TERM_END to keep the tier benefit until
                the subscription's own ends_on date.
            status: ENDED (default), CANCELLED or LAPSED.
            note: optional note.

        Returns:
            dict with the terminal subscription version, the new entitlement version and the
            recomputed standing, so no window exists where a benefit rests on a dead subscription.
        """
        hh, err = self._require_writable_household(household_reference)
        if err:
            return err
        if not isinstance(reason_code, str) or not reason_code.strip():
            return _err("REASON_REQUIRED", "reason_code must be a non-empty string.")
        if status not in ("ENDED", "CANCELLED", "LAPSED"):
            return _err("INVALID_SUBSCRIPTION_STATUS",
                        "status must be ENDED, CANCELLED or LAPSED.")
        if entitlement_after_end not in ("FEE_APPLIES_EXCHANGE", "REFUND_ONLY",
                                         "RETAIN_UNTIL_TERM_END"):
            return _err("ENTITLEMENT_DECISION_REQUIRED",
                        "entitlement_after_end must be FEE_APPLIES_EXCHANGE, REFUND_ONLY or "
                        "RETAIN_UNTIL_TERM_END.")
        end_date = _parse_date(effective_on) if isinstance(effective_on, str) else None
        if end_date is None:
            return _err("INVALID_EFFECTIVE_ON", "effective_on must be a YYYY-MM-DD calendar date.")
        if note is not None and not isinstance(note, str):
            return _err("INVALID_NOTE", "note must be a string when supplied.")

        now = self._now()
        stand, current = self._standing(household_reference, now)
        if current is None:
            return _err("NO_SUBSCRIPTION",
                        f"Household {household_reference} has no subscription on record; use "
                        "record_subscription first.")
        if current.status != "ACTIVE":
            return _err("SUBSCRIPTION_NOT_ACTIVE",
                        f"Subscription {current.subscription_reference} is already "
                        f"{current.status}; nothing to end.")
        if end_date < current.started_on:
            return _err("INVALID_EFFECTIVE_ON",
                        f"effective_on {end_date} is before the subscription start "
                        f"{current.started_on}.")

        effective = f"{end_date}T00:00:00+00:00"
        reference = current.subscription_reference
        sid = self._next_id("SV", "subscription_seq", self.config.subscriptions)
        row = SubscriptionVersion(
            subscription_version_id=sid,
            subscription_reference=reference,
            household_reference=household_reference,
            version=self._next_subscription_version(reference),
            season_code=current.season_code,
            package_code=current.package_code,
            tier_code=current.tier_code,
            status=status,
            started_on=current.started_on,
            ends_on=end_date,
            ticket_quantity=current.ticket_quantity,
            renewal_of_subscription_reference=current.renewal_of_subscription_reference,
            effective_from=effective,
            supersedes_version_id=current.subscription_version_id,
            reason_code=reason_code,
            recorded_at=now,
        )
        self.config.subscriptions[sid] = row

        prior_entitlement = self._governing_entitlement(household_reference, now)
        if entitlement_after_end == "RETAIN_UNTIL_TERM_END":
            code = prior_entitlement.entitlement_code if prior_entitlement \
                else TIER_BENEFIT[current.tier_code]
            entitlement = self._write_entitlement(
                household_reference, code, "SINGLE_TICKET_POLICY", None,
                f"{current.ends_on}T00:00:00+00:00", reason_code,
                prior_entitlement.entitlement_version_id if prior_entitlement else None)
        else:
            code = entitlement_after_end
            entitlement = self._write_entitlement(
                household_reference, code, "SINGLE_TICKET_POLICY", None, effective, reason_code,
                prior_entitlement.entitlement_version_id if prior_entitlement else None)

        self._log(household_reference, "SUBSCRIPTION_ENDED",
                  subject_type="SUBSCRIPTION_VERSION", subject_reference=sid,
                  reason_code=reason_code, note=note,
                  changed_fields={"status": f"ACTIVE -> {status}",
                                  "ends_on": f"->{end_date}",
                                  "entitlement_after_end": f"->{entitlement_after_end}"})
        self._log(household_reference, "ENTITLEMENT_SET",
                  subject_type="ENTITLEMENT_VERSION",
                  subject_reference=entitlement.entitlement_version_id,
                  reason_code=reason_code,
                  changed_fields={"entitlement_code": f"->{code}"})
        return {
            "success": True,
            "household_reference": household_reference,
            "subscription_reference": reference,
            "subscription": self._subscription_public(row),
            "standing": self._standing(household_reference, now)[0],
            "entitlement": self._entitlement_public(entitlement),
        }

    @tool
    def set_exchange_entitlement(
        self,
        household_reference: str,
        entitlement_code: Literal["FREE_UNLIMITED_EXCHANGE", "FEE_APPLIES_EXCHANGE",
                                  "REFUND_ONLY"],
        basis_type: Literal["SUBSCRIPTION", "SINGLE_TICKET_POLICY"],
        reason_code: str,
        effective_from: Optional[str] = None,
        basis_subscription_reference: Optional[str] = None,
        correction_of_version_id: Optional[str] = None,
    ) -> dict:
        """Record the next forward-effective exchange entitlement version for a household.

        Args:
            household_reference: the household whose entitlement changes.
            entitlement_code: FREE_UNLIMITED_EXCHANGE, FEE_APPLIES_EXCHANGE or REFUND_ONLY.
            basis_type: SUBSCRIPTION when a subscription justifies the entitlement, otherwise
                SINGLE_TICKET_POLICY.
            reason_code: mandatory short code for the change.
            effective_from: ISO-8601 instant, defaults to now; earlier than the current instant
                is refused because a served version keeps its citation.
            basis_subscription_reference: the SUB- reference behind a SUBSCRIPTION basis.
            correction_of_version_id: a version recorded in error; it becomes CORRECTED and
                stays readable while the new version governs from effective_from.

        Returns:
            dict with the new entitlement_version_id, entitlement_reference, version,
            exchange_fee_applies and effective_from, plus the corrected version id.
        """
        hh, err = self._require_writable_household(household_reference)
        if err:
            return err
        if entitlement_code not in ENTITLEMENT_CODES:
            return _err("UNKNOWN_ENTITLEMENT_CODE",
                        f"entitlement_code must be one of {ENTITLEMENT_CODES}.")
        if basis_type not in BASIS_TYPES:
            return _err("UNKNOWN_BASIS_TYPE", f"basis_type must be one of {BASIS_TYPES}.")
        if not isinstance(reason_code, str) or not reason_code.strip():
            return _err("REASON_REQUIRED", "reason_code must be a non-empty string.")
        if effective_from is None:
            effective = self._now()
        else:
            effective = _parse_instant(effective_from) if isinstance(effective_from, str) else None
            if effective is None:
                return _err("INVALID_EFFECTIVE_FROM",
                            "effective_from must be an ISO-8601 instant with an explicit UTC offset.")
            if _instant_value(effective) < _instant_value(self._now()):
                return _err("EFFECTIVE_FROM_IN_PAST",
                            f"effective_from {effective_from} is before the current instant "
                            f"{self._now()}; corrections are forward-effective so a version "
                            "already cited on a decided exchange keeps its citation.")
        if basis_type == "SUBSCRIPTION":
            if not isinstance(basis_subscription_reference, str) \
                    or not basis_subscription_reference.strip():
                return _err("BASIS_SUBSCRIPTION_REQUIRED",
                            "basis_type SUBSCRIPTION requires basis_subscription_reference.")
            basis_row = self._subscription_by_reference(basis_subscription_reference, self._now())
            if basis_row is None or basis_row.household_reference != household_reference:
                return _err("BASIS_SUBSCRIPTION_UNKNOWN",
                            f"Household {household_reference} has no subscription "
                            f"{basis_subscription_reference}; record it with record_subscription.")
        else:
            basis_subscription_reference = None

        corrected = None
        if correction_of_version_id is not None:
            if not isinstance(correction_of_version_id, str):
                return _err("INVALID_CORRECTION_REFERENCE",
                            "correction_of_version_id must be a string when supplied.")
            corrected = self.config.entitlements.get(correction_of_version_id)
            if corrected is None:
                return _err("ENTITLEMENT_VERSION_UNKNOWN",
                            f"No entitlement version {correction_of_version_id!r}.")
            if corrected.household_reference != household_reference:
                return _err("ENTITLEMENT_VERSION_NOT_HOUSEHOLD",
                            f"Entitlement version {correction_of_version_id} belongs to "
                            f"{corrected.household_reference}, not {household_reference}.")
            if corrected.status == "CORRECTED":
                return _err("ENTITLEMENT_ALREADY_CORRECTED",
                            f"Entitlement version {correction_of_version_id} is already CORRECTED.")

        prior = self._governing_entitlement(household_reference, self._now())
        row = self._write_entitlement(
            household_reference, entitlement_code, basis_type, basis_subscription_reference,
            effective, reason_code, prior.entitlement_version_id if prior else None)
        if corrected is not None:
            corrected.status = "CORRECTED"
        self._log(household_reference, "ENTITLEMENT_SET",
                  subject_type="ENTITLEMENT_VERSION",
                  subject_reference=row.entitlement_version_id, reason_code=reason_code,
                  changed_fields={"entitlement_code": f"->{entitlement_code}",
                                  "effective_from": f"->{effective}"})
        if corrected is not None:
            self._log(household_reference, "ENTITLEMENT_CORRECTED",
                      subject_type="ENTITLEMENT_VERSION",
                      subject_reference=corrected.entitlement_version_id,
                      note=f"superseded by {row.entitlement_version_id}",
                      changed_fields={"status": "->CORRECTED"})
        return {
            "success": True,
            "entitlement": self._entitlement_public(row),
            "entitlement_version_id": row.entitlement_version_id,
            "entitlement_reference": row.entitlement_reference,
            "version": row.version,
            "exchange_fee_applies": row.exchange_fee_applies,
            "effective_from": row.effective_from,
            "corrected_version_id": correction_of_version_id,
        }

    @tool
    def get_exchange_entitlement(
        self,
        household_reference: str,
        as_of: Optional[str] = None,
    ) -> dict:
        """The TicketWindow handoff: serve the exchange entitlement effective at an instant.

        Args:
            household_reference: the ordering household's PatronBook reference.
            as_of: ISO-8601 instant, defaults to the current instant; later than current_time
                is refused with AS_OF_IN_FUTURE.

        Returns:
            dict with entitlement_reference, version, entitlement_code, exchange_fee_applies,
            basis_type, basis_subscription_reference with its status, effective_from and
            household_status. Refusals name their recovery tool.
        """
        at, err = self._resolve_as_of(as_of)
        if err:
            return err
        hh, err = self._household_or_error(household_reference)
        if err:
            return _err("HOUSEHOLD_UNKNOWN",
                        f"No household with reference {household_reference!r}; find the "
                        "household with search_households before serving an entitlement.")
        if hh.household_status == "CLOSED":
            return _err("HOUSEHOLD_CLOSED",
                        f"Household {household_reference} is CLOSED and serves no entitlement; "
                        "reopen it with update_household if the closure was mistaken.")
        if hh.household_status == "MERGED":
            return _err("HOUSEHOLD_MERGED",
                        f"Household {household_reference} was merged into "
                        f"{hh.merged_into_household_reference}; read the entitlement from the "
                        "surviving household.")
        blocking = [
            r for r in self._active_restrictions(household_reference, at)
            if r.reason_code in AUTHORITY_REQUIRED_DNC
        ]
        if blocking:
            return _err("HOUSEHOLD_BLOCKED",
                        f"Household {household_reference} carries an active "
                        f"{blocking[0].reason_code} flag ({blocking[0].restriction_id}) and "
                        "serves no entitlement; clear it with clear_do_not_contact_flag only "
                        "when the flag is mistaken or lifted.",
                        restriction_ids=[r.restriction_id for r in blocking])

        entitlement = self._governing_entitlement(household_reference, at)
        if entitlement is None:
            return _err("NO_EFFECTIVE_ENTITLEMENT",
                        f"Household {household_reference} has no entitlement version effective "
                        f"at {at}; record one with set_exchange_entitlement.")

        basis_status = None
        basis_version = None
        if entitlement.basis_type == "SUBSCRIPTION" \
                and entitlement.basis_subscription_reference:
            basis_row = self._subscription_by_reference(
                entitlement.basis_subscription_reference, at)
            if basis_row is None or basis_row.status != "ACTIVE":
                return _err(
                    "ENTITLEMENT_BASIS_STALE",
                    f"Entitlement {entitlement.entitlement_reference} version "
                    f"{entitlement.version} rests on subscription "
                    f"{entitlement.basis_subscription_reference}, which is "
                    f"{basis_row.status if basis_row else 'not on record'}; record the current "
                    "entitlement with set_exchange_entitlement (or end the subscription with "
                    "end_subscription) before serving it.")
            basis_status = basis_row.status
            basis_version = basis_row.version

        return {
            "success": True,
            "as_of": at,
            "household_reference": household_reference,
            "household_status": hh.household_status,
            "entitlement_reference": entitlement.entitlement_reference,
            "entitlement_version_id": entitlement.entitlement_version_id,
            "version": entitlement.version,
            "entitlement_code": entitlement.entitlement_code,
            "exchange_fee_applies": entitlement.exchange_fee_applies,
            "basis_type": entitlement.basis_type,
            "basis_subscription_reference": entitlement.basis_subscription_reference,
            "basis_subscription_status": basis_status,
            "basis_subscription_version": basis_version,
            "effective_from": entitlement.effective_from,
            "version_status": "CURRENT",
        }

    @tool
    def list_household_events(
        self,
        household_reference: Optional[str] = None,
        event_type: Optional[str] = None,
        from_instant: Optional[str] = None,
        to_instant: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict:
        """Explain after the fact why a household is suppressed or which version was served.

        Args:
            household_reference: restrict to one household; omit for every household.
            event_type: exact event type filter, e.g. CONSENT_WITHDRAWN or
                ENTITLEMENT_CORRECTED.
            from_instant: inclusive ISO-8601 lower bound on occurred_at.
            to_instant: inclusive ISO-8601 upper bound on occurred_at; later than current_time
                is refused.
            limit: page size, 1-200.
            offset: zero-based index of the first event in occurred_at order.

        Returns:
            dict with the append-only events in occurred_at order, each carrying event_type,
            subject_reference, occurred_at, reason_code, note and changed_fields with prior
            and new values, plus count, has_more and next_offset.
        """
        for label, value in (("limit", limit), ("offset", offset)):
            if not isinstance(value, int) or isinstance(value, bool):
                return _err("INVALID_PAGINATION", f"{label} must be an integer.")
        if limit < 1 or limit > 200:
            return _err("INVALID_PAGINATION", "limit must be between 1 and 200.")
        if offset < 0:
            return _err("INVALID_PAGINATION", "offset must be zero or greater.")
        if household_reference is not None:
            if not isinstance(household_reference, str):
                return _err("INVALID_HOUSEHOLD_REFERENCE",
                            "household_reference must be a string when supplied.")
            hh, err = self._household_or_error(household_reference)
            if err:
                return err
        if event_type is not None and not isinstance(event_type, str):
            return _err("INVALID_EVENT_TYPE", "event_type must be a string when supplied.")

        lower = None
        if from_instant is not None:
            lower = _parse_instant(from_instant) if isinstance(from_instant, str) else None
            if lower is None:
                return _err("INVALID_FROM_INSTANT",
                            "from_instant must be an ISO-8601 instant with an explicit offset.")
        upper = None
        if to_instant is not None:
            upper = _parse_instant(to_instant) if isinstance(to_instant, str) else None
            if upper is None:
                return _err("INVALID_TO_INSTANT",
                            "to_instant must be an ISO-8601 instant with an explicit offset.")
            if _instant_value(upper) > _instant_value(self._now()):
                return _err("AS_OF_IN_FUTURE",
                            f"to_instant {to_instant} is later than the current instant "
                            f"{self._now()}.")

        rows = []
        for event in self.config.events.values():
            if household_reference is not None \
                    and event.household_reference != household_reference:
                continue
            if event_type is not None and event.event_type != event_type:
                continue
            occurred = _instant_value(event.occurred_at)
            if lower is not None and occurred < _instant_value(lower):
                continue
            if upper is not None and occurred > _instant_value(upper):
                continue
            rows.append(event)
        rows.sort(key=lambda e: (_instant_value(e.occurred_at), e.event_id))
        page = rows[offset:offset + limit]
        next_offset = offset + limit
        return {
            "success": True,
            "count": len(page),
            "total": len(rows),
            "offset": offset,
            "limit": limit,
            "has_more": next_offset < len(rows),
            "next_offset": next_offset if next_offset < len(rows) else None,
            "events": [
                {
                    "event_id": e.event_id,
                    "household_reference": e.household_reference,
                    "event_type": e.event_type,
                    "subject_type": e.subject_type,
                    "subject_reference": e.subject_reference,
                    "occurred_at": e.occurred_at,
                    "actor": e.actor,
                    "reason_code": e.reason_code,
                    "note": e.note,
                    "changed_fields": dict(e.changed_fields),
                }
                for e in page
            ],
        }


# --------------------------------------------------------------------------
# Time-driven effects
# --------------------------------------------------------------------------


def advance(state: dict, new_time: str) -> dict:
    """Stamp the advanced instant and promote due PENDING entitlement versions."""
    instant = _parse_instant(new_time)
    if instant is None:
        return state
    state["current_time"] = instant
    now_value = _instant_value(instant)
    entitlements = state.get("entitlements") or {}
    by_household: Dict[str, List[dict]] = {}
    for key in sorted(entitlements):
        row = entitlements[key]
        if not isinstance(row, dict):
            continue
        by_household.setdefault(row.get("household_reference"), []).append(row)
    for rows in by_household.values():
        rows.sort(key=lambda r: (r.get("version") or 0, r.get("entitlement_version_id") or ""))
        for row in rows:
            if row.get("status") != "PENDING":
                continue
            effective = _parse_instant(row.get("effective_from") or "")
            if effective is None or _instant_value(effective) > now_value:
                continue
            for prior in rows:
                if prior is row:
                    continue
                if prior.get("status") != "CURRENT":
                    continue
                prior_effective = _parse_instant(prior.get("effective_from") or "")
                if prior_effective is None:
                    continue
                if _instant_value(prior_effective) <= _instant_value(effective):
                    prior["status"] = "SUPERSEDED"
            row["status"] = "CURRENT"
    return state


# --------------------------------------------------------------------------
# Authoring validation hook
# --------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state that breaks PatronBook's links or rewrites committed history."""
    households = after.get("households") or {}

    def fail(message: str) -> None:
        raise ValueError(message)

    for collection, label in (
        ("contact_channels", "contact channel"),
        ("consent_versions", "consent version"),
        ("restrictions", "restriction"),
        ("subscriptions", "subscription version"),
        ("entitlements", "entitlement version"),
        ("events", "household event"),
    ):
        for key, row in (after.get(collection) or {}).items():
            if not isinstance(row, dict):
                continue
            reference = row.get("household_reference")
            if reference not in households:
                fail(f"{label} {key} names household_reference {reference!r}, which does not "
                     "exist; add the household first or point the record at an existing "
                     "household_reference.")

    for key, household in households.items():
        status = household.get("household_status")
        merged_into = household.get("merged_into_household_reference")
        if status == "MERGED":
            if merged_into not in households:
                fail(f"household {key} is MERGED but merged_into_household_reference "
                     f"{merged_into!r} does not exist; name an existing survivor.")
            if merged_into == key:
                fail(f"household {key} cannot be merged into itself.")
        elif merged_into is not None:
            fail(f"household {key} is {status} but still names "
                 f"merged_into_household_reference {merged_into!r}; clear it.")

    for key, subscription in (after.get("subscriptions") or {}).items():
        tier = subscription.get("tier_code")
        if tier not in TIER_BENEFIT:
            fail(f"subscription version {key} has tier_code {tier!r}; accepted values are "
                 f"{sorted(TIER_BENEFIT)}.")
        package = subscription.get("package_code")
        if package not in PACKAGE_CODES:
            fail(f"subscription version {key} has package_code {package!r}; accepted values "
                 f"are {PACKAGE_CODES}.")

    for key, entitlement in (after.get("entitlements") or {}).items():
        code = entitlement.get("entitlement_code")
        if code not in ENTITLEMENT_CODES:
            fail(f"entitlement version {key} has entitlement_code {code!r}; accepted values "
                 f"are {ENTITLEMENT_CODES}.")
        expected = code != "FREE_UNLIMITED_EXCHANGE"
        if bool(entitlement.get("exchange_fee_applies")) != expected:
            fail(f"entitlement version {key} has exchange_fee_applies "
                 f"{entitlement.get('exchange_fee_applies')!r} but entitlement_code {code} "
                 f"requires {expected}.")

    for key, restriction in (after.get("restrictions") or {}).items():
        scope = restriction.get("scope")
        if scope not in ("ALL_CHANNELS",) + tuple(CHANNEL_CODES):
            fail(f"restriction {key} has scope {scope!r}; accepted values are ALL_CHANNELS and "
                 f"{CHANNEL_CODES}.")
        kind = restriction.get("restriction_type")
        reason = restriction.get("reason_code")
        allowed = OPT_OUT_REASONS if kind == "OPT_OUT" else DNC_REASONS
        if reason not in allowed:
            fail(f"restriction {key} of type {kind} has reason_code {reason!r}; accepted "
                 f"values are {allowed}.")

    before_events = before.get("events") or {}
    after_events = after.get("events") or {}
    for key, event in before_events.items():
        if after_events.get(key) != event:
            fail(f"household event {key} is append-only but was changed or removed; add a new "
                 "event instead.")

    for collection, label in (
        ("consent_versions", "consent version"),
        ("subscriptions", "subscription version"),
        ("entitlements", "entitlement version"),
        ("restrictions", "restriction"),
        ("contact_channels", "contact channel"),
    ):
        for key in (before.get(collection) or {}):
            if key not in (after.get(collection) or {}):
                fail(f"{label} {key} was removed; corrections supersede rather than delete.")


TOOL_CLASS = PatronBook
