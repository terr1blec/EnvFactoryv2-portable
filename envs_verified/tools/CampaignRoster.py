"""CampaignRoster: the marketing coordinator's campaign membership and consent register.

Marlow Equipment inside-sales office, Spokane, Washington.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference data (closed catalogs)
# ---------------------------------------------------------------------------

SOURCE_TYPES: List[str] = ["expo_badge_scan", "website_form", "inbound_phone", "referral"]
CHANNELS: List[str] = ["email", "phone"]
CONSENT_BASES: List[str] = ["stated_at_intake", "written_opt_in", "existing_relationship"]
WITHDRAWAL_REASONS: List[str] = [
    "contact_opt_out",
    "spam_complaint",
    "hard_bounce",
    "administrative_correction",
]
MEMBERSHIP_WITHDRAWAL_REASONS: List[str] = [
    "contact_opt_out",
    "duplicate_roster_row",
    "administrative_correction",
]
MEMBERSHIP_VOID_REASONS: List[str] = [
    "wrong_contact_ref",
    "wrong_lead_ref",
    "administrative_correction",
]
CONSENT_VOID_REASONS: List[str] = [
    "wrong_channel",
    "wrong_contact",
    "wrong_instant",
    "wrong_statement_version",
    "administrative_correction",
]
STATEMENT_VERSIONS: Dict[str, str] = {
    "email": "email-demo-confirm-v1",
    "phone": "phone-demo-confirm-v1",
}
STATEMENT_TEXTS: Dict[str, str] = {
    "email-demo-confirm-v1": "Marlow Equipment may contact me about this inquiry by email.",
    "phone-demo-confirm-v1": "Marlow Equipment may contact me about this inquiry by phone.",
}


def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant, returning an aware UTC datetime."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("not an ISO-8601 instant")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_date(value: str) -> str:
    """Validate a YYYY-MM-DD calendar date and return it unchanged."""
    if not isinstance(value, str):
        raise ValueError("not a calendar date")
    parsed = datetime.strptime(value, "%Y-%m-%d").date()
    if parsed.isoformat() != value:
        raise ValueError("not a YYYY-MM-DD calendar date")
    return value


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------

CampaignStatus = Literal["open", "closed"]
MembershipStatus = Literal["active", "withdrawn", "voided"]
ConsentStatus = Literal["granted", "withdrawn"]
Channel = Literal["email", "phone"]
SourceType = Literal["expo_badge_scan", "website_form", "inbound_phone", "referral"]
ConsentBasis = Literal["stated_at_intake", "written_opt_in", "existing_relationship"]
StatementVersion = Literal["email-demo-confirm-v1", "phone-demo-confirm-v1"]
WithdrawalReason = Literal["contact_opt_out", "spam_complaint", "hard_bounce", "administrative_correction"]
MembershipWithdrawalReason = Literal["contact_opt_out", "duplicate_roster_row", "administrative_correction"]
MembershipVoidReason = Literal["wrong_contact_ref", "wrong_lead_ref", "administrative_correction"]
ConsentVoidReason = Literal[
    "wrong_channel", "wrong_contact", "wrong_instant", "wrong_statement_version", "administrative_correction"
]


class Campaign(BaseModel):
    """One intake source's roster register entry."""

    campaign_id: str = Field(description="Stable local identifier, camp_<8 hex> for created campaigns.")
    name: str = Field(description="Human label for the intake source.")
    source_code: str = Field(description="Operator-supplied intake source code, case-insensitive-unique.")
    source_type: SourceType = Field(description="Origin category of the intake source.")
    status: CampaignStatus = Field(default="open", description="open or closed.")
    starts_on: Optional[str] = Field(default=None, description="First active calendar date (YYYY-MM-DD).")
    ends_on: Optional[str] = Field(default=None, description="Last active calendar date (YYYY-MM-DD).")
    description: Optional[str] = Field(default=None, description="Operator note about the source.")
    created_at: str = Field(description="UTC ISO-8601 instant the campaign record was created.")
    closed_at: Optional[str] = Field(default=None, description="UTC ISO-8601 instant the campaign was closed.")


class Membership(BaseModel):
    """One contact's enrolment in one campaign."""

    membership_id: str = Field(description="Local identifier mbr_<8 hex>.")
    campaign_id: str = Field(description="Campaign the contact is enrolled in.")
    contact_ref: str = Field(description="Opaque contact reference supplied by account conversion.")
    lead_ref: Optional[str] = Field(default=None, description="Optional surviving-lead reference.")
    source_code: str = Field(description="Copy of the campaign's source_code at enrolment.")
    status: MembershipStatus = Field(default="active", description="active, withdrawn or voided.")
    enrolled_at: str = Field(description="UTC ISO-8601 instant of enrolment.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC ISO-8601 instant of withdrawal.")
    withdrawal_reason: Optional[MembershipWithdrawalReason] = Field(
        default=None, description="Why the row was withdrawn."
    )
    voided_at: Optional[str] = Field(default=None, description="UTC ISO-8601 instant the row was voided.")
    void_reason: Optional[MembershipVoidReason] = Field(default=None, description="Why the row was voided.")
    last_changed: str = Field(description="UTC ISO-8601 instant of the most recent change.")


class ConsentRecord(BaseModel):
    """One append-only channel-level consent decision for one contact reference."""

    consent_id: str = Field(description="Local identifier cons_<8 hex>.")
    contact_ref: str = Field(description="Opaque contact reference the consent belongs to.")
    channel: Channel = Field(description="email or phone.")
    status: ConsentStatus = Field(description="granted or withdrawn.")
    basis: ConsentBasis = Field(description="How consent was obtained.")
    statement_version: StatementVersion = Field(description="Wording version the contact agreed to.")
    statement_text: str = Field(description="Wording derived from statement_version.")
    captured_at: str = Field(description="UTC ISO-8601 instant the decision was captured.")
    effective_at: str = Field(description="UTC ISO-8601 instant the decision takes effect.")
    campaign_id: Optional[str] = Field(default=None, description="Campaign where the consent was obtained.")
    source_code: Optional[str] = Field(default=None, description="Copy of that campaign's source_code.")
    membership_id: Optional[str] = Field(default=None, description="Optional roster row cited by the consent.")
    evidence_ref: Optional[str] = Field(default=None, description="Optional lead or call reference.")
    withdrawal_reason: Optional[WithdrawalReason] = Field(
        default=None, description="Required when status is withdrawn."
    )
    supersedes_consent_id: Optional[str] = Field(default=None, description="Record this one replaced.")
    voided: bool = Field(default=False, description="True once the record has been voided.")
    void_reason: Optional[ConsentVoidReason] = Field(default=None, description="Why the record was voided.")
    voided_at: Optional[str] = Field(default=None, description="UTC ISO-8601 instant of the void.")
    recorded_at: str = Field(description="UTC ISO-8601 instant the record was appended.")


class MainModel(BaseModel):
    """Complete CampaignRoster state."""

    current_time: str = Field(
        default="2026-07-20T16:00:00+00:00",
        description="Current UTC ISO-8601 instant, advanced by the runtime.",
    )
    campaign_seq: int = Field(default=0, description="Counter for created campaign identifiers.")
    membership_seq: int = Field(default=0, description="Counter for created membership identifiers.")
    consent_seq: int = Field(default=0, description="Counter for created consent identifiers.")
    campaigns: Dict[str, Campaign] = Field(default_factory=dict, description="Campaigns by campaign_id.")
    memberships: Dict[str, Membership] = Field(default_factory=dict, description="Memberships by membership_id.")
    consents: Dict[str, ConsentRecord] = Field(default_factory=dict, description="Consent records by consent_id.")


DATABASE_SCHEMA = [Campaign, Membership, ConsentRecord, MainModel]


AUTHORING_POLICY = {
    "seed": [
        "/campaigns",
        "/memberships",
        "/consents",
    ],
    "advance": [],
    "protected": [
        "/campaigns/*/campaign_id",
        "/memberships/*/membership_id",
        "/consents/*/consent_id",
        "/current_time",
        "/campaign_seq",
        "/membership_seq",
        "/consent_seq",
    ],
    "collections": {
        "/campaigns": {"key": "campaign_id", "counter": "/campaign_seq"},
        "/memberships": {"key": "membership_id", "counter": "/membership_seq"},
        "/consents": {"key": "consent_id", "counter": "/consent_seq"},
    },
}


OPENING_CAMPAIGNS: Dict[str, dict] = {
    "camp_expo2026": {
        "campaign_id": "camp_expo2026",
        "name": "Inland Hospitality Expo 2026",
        "source_code": "EXPO2026",
        "source_type": "expo_badge_scan",
        "status": "open",
        "starts_on": "2026-07-14",
        "ends_on": "2026-07-15",
        "description": "Badge scans from the Spokane Convention Center, 14-15 July 2026.",
        "created_at": "2026-07-01T15:00:00+00:00",
        "closed_at": None,
    },
    "camp_webq3": {
        "campaign_id": "camp_webq3",
        "name": "Website inquiries - Q3 2026",
        "source_code": "WEB-Q3-2026",
        "source_type": "website_form",
        "status": "open",
        "starts_on": "2026-07-01",
        "ends_on": "2026-09-30",
        "description": "Inbound web forms, selling period to 2026-09-30.",
        "created_at": "2026-07-01T15:00:00+00:00",
        "closed_at": None,
    },
}


def _opening_state() -> dict:
    return {
        "current_time": "2026-07-20T16:00:00+00:00",
        "campaign_seq": 0,
        "membership_seq": 0,
        "consent_seq": 0,
        "campaigns": {cid: dict(row) for cid, row in OPENING_CAMPAIGNS.items()},
        "memberships": {},
        "consents": {},
    }


# ---------------------------------------------------------------------------
# Error envelope
# ---------------------------------------------------------------------------

def _error(code: str, message: str, field: Optional[str] = None, **extra: str) -> dict:
    body: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    for key, value in extra.items():
        body[key] = value
    return {"error": body}


def _invalid(message: str, field: Optional[str] = None) -> dict:
    return _error("invalid_resource", message, field)


def _not_found(message: str, field: str) -> dict:
    return _error("resource_not_found", message, field)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the CampaignRoster state."""
    campaigns = after.get("campaigns") or {}
    memberships = after.get("memberships") or {}
    consents = after.get("consents") or {}
    before_consents = (before or {}).get("consents") or {}

    for key, row in campaigns.items():
        if row.get("campaign_id") != key:
            raise ValueError(
                f"campaigns[{key}].campaign_id is {row.get('campaign_id')!r}; accepted value is the key {key!r}."
            )
        if row.get("source_type") not in SOURCE_TYPES:
            raise ValueError(
                f"campaigns[{key}].source_type is {row.get('source_type')!r}; accepted values are {SOURCE_TYPES}."
            )
        if row.get("status") not in ("open", "closed"):
            raise ValueError(
                f"campaigns[{key}].status is {row.get('status')!r}; accepted values are open, closed."
            )
        for field_name in ("starts_on", "ends_on"):
            value = row.get(field_name)
            if value is not None:
                try:
                    _parse_date(value)
                except (ValueError, TypeError):
                    raise ValueError(
                        f"campaigns[{key}].{field_name} is {value!r}; accepted format is YYYY-MM-DD."
                    )
        if row.get("starts_on") and row.get("ends_on") and row["ends_on"] < row["starts_on"]:
            raise ValueError(
                f"campaigns[{key}].ends_on {row['ends_on']!r} precedes starts_on {row['starts_on']!r}."
            )
        if row.get("status") == "closed" and not row.get("closed_at"):
            raise ValueError(f"campaigns[{key}].closed_at is required once status is closed.")

    codes: Dict[str, str] = {}
    for key, row in campaigns.items():
        code = (row.get("source_code") or "").strip().lower()
        if not code:
            raise ValueError(f"campaigns[{key}].source_code must be a non-blank code.")
        if code in codes:
            raise ValueError(
                f"campaigns[{key}].source_code {row.get('source_code')!r} duplicates campaigns[{codes[code]}].source_code; source codes are unique case-insensitively."
            )
        codes[code] = key

    for key, row in memberships.items():
        if row.get("membership_id") != key:
            raise ValueError(
                f"memberships[{key}].membership_id is {row.get('membership_id')!r}; accepted value is the key {key!r}."
            )
        campaign_id = row.get("campaign_id")
        if campaign_id not in campaigns:
            raise ValueError(
                f"memberships[{key}].campaign_id {campaign_id!r} names no campaign; accepted values are {sorted(campaigns)}."
            )
        if row.get("status") not in ("active", "withdrawn", "voided"):
            raise ValueError(
                f"memberships[{key}].status is {row.get('status')!r}; accepted values are active, withdrawn, voided."
            )
        expected_code = campaigns[campaign_id].get("source_code")
        if row.get("source_code") != expected_code:
            raise ValueError(
                f"memberships[{key}].source_code is {row.get('source_code')!r}; accepted value is the campaign code {expected_code!r}."
            )

    seen_keys: Dict[tuple, str] = {}
    for key, row in memberships.items():
        if row.get("status") == "voided":
            continue
        pair = (row.get("campaign_id"), row.get("contact_ref"))
        if pair in seen_keys:
            raise ValueError(
                f"memberships[{key}] repeats the campaign/contact pair of memberships[{seen_keys[pair]}]; only voided rows may share a pair."
            )
        seen_keys[pair] = key

    for key, row in consents.items():
        if row.get("consent_id") != key:
            raise ValueError(
                f"consents[{key}].consent_id is {row.get('consent_id')!r}; accepted value is the key {key!r}."
            )
        if row.get("channel") not in CHANNELS:
            raise ValueError(
                f"consents[{key}].channel is {row.get('channel')!r}; accepted values are {CHANNELS}."
            )
        if row.get("status") not in ("granted", "withdrawn"):
            raise ValueError(
                f"consents[{key}].status is {row.get('status')!r}; accepted values are granted, withdrawn."
            )
        if row.get("basis") not in CONSENT_BASES:
            raise ValueError(
                f"consents[{key}].basis is {row.get('basis')!r}; accepted values are {CONSENT_BASES}."
            )
        expected_version = STATEMENT_VERSIONS[row["channel"]]
        if row.get("statement_version") != expected_version:
            raise ValueError(
                f"consents[{key}].statement_version is {row.get('statement_version')!r}; accepted value for channel {row['channel']} is {expected_version!r}."
            )
        if row.get("status") == "withdrawn" and row.get("withdrawal_reason") not in WITHDRAWAL_REASONS:
            raise ValueError(
                f"consents[{key}].withdrawal_reason is {row.get('withdrawal_reason')!r}; accepted values are {WITHDRAWAL_REASONS}."
            )
        if row.get("voided") and not row.get("void_reason"):
            raise ValueError(f"consents[{key}].void_reason is required when the record is voided.")
        membership_id = row.get("membership_id")
        if membership_id is not None:
            cited = memberships.get(membership_id)
            if cited is None:
                raise ValueError(
                    f"consents[{key}].membership_id {membership_id!r} names no membership."
                )
            if cited.get("contact_ref") != row.get("contact_ref"):
                raise ValueError(
                    f"consents[{key}].contact_ref {row.get('contact_ref')!r} does not match memberships[{membership_id}].contact_ref {cited.get('contact_ref')!r}."
                )
        campaign_id = row.get("campaign_id")
        if campaign_id is not None:
            if campaign_id not in campaigns:
                raise ValueError(
                    f"consents[{key}].campaign_id {campaign_id!r} names no campaign; accepted values are {sorted(campaigns)}."
                )
            expected_code = campaigns[campaign_id].get("source_code")
            if row.get("source_code") != expected_code:
                raise ValueError(
                    f"consents[{key}].source_code is {row.get('source_code')!r}; accepted value is the campaign code {expected_code!r}."
                )

    if mode == "advance":
        for key, row in before_consents.items():
            if key in consents and consents[key] != row:
                raise ValueError(
                    f"consents[{key}] is append-only; record a correction instead of editing committed consent history."
                )


class CampaignRoster:
    """Campaign register, roster membership and per-channel consent for Marlow Equipment."""

    def __init__(self, config: dict):
        if not config:
            self.config = MainModel(**_opening_state())
        else:
            self.config = MainModel(**config)

    # -- internals ---------------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _next_id(self, kind: str) -> str:
        if kind == "campaign":
            taken = set(self.config.campaigns.keys())
            seq = self.config.campaign_seq
            while True:
                seq += 1
                candidate = "camp_%08x" % seq
                if candidate not in taken:
                    self.config.campaign_seq = seq
                    return candidate
        if kind == "membership":
            taken = set(self.config.memberships.keys())
            seq = self.config.membership_seq
            while True:
                seq += 1
                candidate = "mbr_%08x" % seq
                if candidate not in taken:
                    self.config.membership_seq = seq
                    return candidate
        taken = set(self.config.consents.keys())
        seq = self.config.consent_seq
        while True:
            seq += 1
            candidate = "cons_%08x" % seq
            if candidate not in taken:
                self.config.consent_seq = seq
                return candidate

    def _campaign(self, campaign_id: str) -> Optional[Campaign]:
        return self.config.campaigns.get(campaign_id)

    def _find_campaign_by_code(self, source_code: str) -> Optional[Campaign]:
        wanted = source_code.strip().lower()
        for campaign in self.config.campaigns.values():
            if campaign.source_code.strip().lower() == wanted:
                return campaign
        return None

    def _member_count(self, campaign_id: str) -> int:
        return sum(
            1
            for row in self.config.memberships.values()
            if row.campaign_id == campaign_id and row.status != "voided"
        )

    def _campaign_view(self, campaign: Campaign) -> dict:
        return {
            "campaign_id": campaign.campaign_id,
            "name": campaign.name,
            "source_code": campaign.source_code,
            "source_type": campaign.source_type,
            "status": campaign.status,
            "starts_on": campaign.starts_on,
            "ends_on": campaign.ends_on,
            "description": campaign.description,
            "created_at": campaign.created_at,
            "closed_at": campaign.closed_at,
            "member_count": self._member_count(campaign.campaign_id),
        }

    def _campaign_row(self, campaign: Campaign) -> dict:
        """Campaign object without the roster count (for list pages)."""
        return {
            "campaign_id": campaign.campaign_id,
            "name": campaign.name,
            "source_code": campaign.source_code,
            "source_type": campaign.source_type,
            "status": campaign.status,
            "starts_on": campaign.starts_on,
            "ends_on": campaign.ends_on,
            "description": campaign.description,
            "created_at": campaign.created_at,
            "closed_at": campaign.closed_at,
            "member_count": self._member_count(campaign.campaign_id),
        }

    def _membership_view(self, row: Membership) -> dict:
        return {
            "membership_id": row.membership_id,
            "campaign_id": row.campaign_id,
            "contact_ref": row.contact_ref,
            "lead_ref": row.lead_ref,
            "source_code": row.source_code,
            "status": row.status,
            "enrolled_at": row.enrolled_at,
            "withdrawn_at": row.withdrawn_at,
            "withdrawal_reason": row.withdrawal_reason,
            "voided_at": row.voided_at,
            "void_reason": row.void_reason,
            "last_changed": row.last_changed,
        }

    def _consent_view(self, row: ConsentRecord) -> dict:
        return {
            "consent_id": row.consent_id,
            "contact_ref": row.contact_ref,
            "channel": row.channel,
            "status": row.status,
            "basis": row.basis,
            "statement_version": row.statement_version,
            "statement_text": row.statement_text,
            "captured_at": row.captured_at,
            "effective_at": row.effective_at,
            "campaign_id": row.campaign_id,
            "source_code": row.source_code,
            "membership_id": row.membership_id,
            "evidence_ref": row.evidence_ref,
            "withdrawal_reason": row.withdrawal_reason,
            "supersedes_consent_id": row.supersedes_consent_id,
            "voided": row.voided,
            "void_reason": row.void_reason,
            "voided_at": row.voided_at,
            "recorded_at": row.recorded_at,
        }

    def _standing_consent(self, contact_ref: str, channel: str) -> Optional[ConsentRecord]:
        """Non-voided record with the greatest effective_at; ties to the later recorded_at."""
        best: Optional[ConsentRecord] = None
        for row in self.config.consents.values():
            if row.voided or row.contact_ref != contact_ref or row.channel != channel:
                continue
            if best is None:
                best = row
                continue
            key = (_parse_instant(row.effective_at), _parse_instant(row.recorded_at), row.consent_id)
            best_key = (_parse_instant(best.effective_at), _parse_instant(best.recorded_at), best.consent_id)
            if key > best_key:
                best = row
        return best

    def _membership_blocking(self, contact_ref: str, campaign_id: str) -> bool:
        for row in self.config.memberships.values():
            if (
                row.contact_ref == contact_ref
                and row.campaign_id == campaign_id
                and row.status == "withdrawn"
            ):
                return True
        return False

    def _contactability(self, contact_ref: str, campaign_id: Optional[str]) -> dict:
        channels: List[dict] = []
        usable: List[str] = []
        blocked = self._membership_blocking(contact_ref, campaign_id) if campaign_id else False
        for channel in CHANNELS:
            standing = self._standing_consent(contact_ref, channel)
            if standing is None:
                entry = {
                    "channel": channel,
                    "usable": False,
                    "standing_status": "none",
                    "reason_code": "no_consent_on_record",
                    "consent_id": None,
                    "effective_at": None,
                }
            elif standing.status == "granted":
                if blocked:
                    entry = {
                        "channel": channel,
                        "usable": False,
                        "standing_status": "granted",
                        "reason_code": "membership_inactive",
                        "consent_id": standing.consent_id,
                        "effective_at": standing.effective_at,
                    }
                else:
                    entry = {
                        "channel": channel,
                        "usable": True,
                        "standing_status": "granted",
                        "reason_code": "consent_granted",
                        "consent_id": standing.consent_id,
                        "effective_at": standing.effective_at,
                    }
            else:
                entry = {
                    "channel": channel,
                    "usable": False,
                    "standing_status": "withdrawn",
                    "reason_code": "consent_withdrawn",
                    "consent_id": standing.consent_id,
                    "effective_at": standing.effective_at,
                }
            channels.append(entry)
            if entry["usable"]:
                usable.append(channel)
        return {
            "contact_ref": contact_ref,
            "as_of": self._now(),
            "campaign_id": campaign_id,
            "channels": channels,
            "usable_channels": usable,
        }

    def _instant_ok(self, value: str, field: str) -> tuple[Optional[str], Optional[dict]]:
        try:
            parsed = _parse_instant(value)
        except (ValueError, TypeError):
            return None, _invalid(
                f"{field} must be an ISO-8601 instant such as 2026-07-15T18:04:22+00:00.", field
            )
        if parsed > self._now_dt():
            return None, _invalid(f"{field} may not be in the future.", field)
        return parsed.astimezone(timezone.utc).isoformat(), None

    # -- campaign register -------------------------------------------------

    @tool
    def create_campaign(
        self,
        name: str,
        source_code: str,
        source_type: Literal["expo_badge_scan", "website_form", "inbound_phone", "referral"],
        starts_on: Optional[str] = None,
        ends_on: Optional[str] = None,
        description: Optional[str] = None,
    ) -> dict:
        """Register a new intake-source campaign so its source code can be cited by memberships and consent records.

        Args:
            name: Human label for the intake source; must not be blank.
            source_code: Intake source code such as SRS2026, stored as supplied and unique case-insensitively across all campaigns.
            source_type: Origin category: expo_badge_scan, website_form, inbound_phone or referral.
            starts_on: Optional first active calendar date as YYYY-MM-DD.
            ends_on: Optional last active calendar date as YYYY-MM-DD; may not precede starts_on.
            description: Optional note about the source, read back by the campaign reads.

        Returns:
            The created campaign object (campaign_id, source_code, status, dates, created_at, member_count); its campaign_id feeds enroll_member. Refusals return an error object.
        """
        if not isinstance(name, str) or not name.strip():
            return _invalid("name must be a non-blank campaign label.", "name")
        if not isinstance(source_code, str) or not source_code.strip():
            return _invalid("source_code must be a non-blank intake source code.", "source_code")
        if source_type not in SOURCE_TYPES:
            return _invalid(
                "source_type must be one of expo_badge_scan, website_form, inbound_phone, referral.",
                "source_type",
            )
        if description is not None and not isinstance(description, str):
            return _invalid("description must be a string when supplied.", "description")

        parsed_dates: Dict[str, Optional[str]] = {}
        for field_name, value in (("starts_on", starts_on), ("ends_on", ends_on)):
            if value is None:
                parsed_dates[field_name] = None
                continue
            try:
                parsed_dates[field_name] = _parse_date(value)
            except (ValueError, TypeError):
                return _invalid(f"{field_name} must be a calendar date in YYYY-MM-DD form.", field_name)
        if parsed_dates["starts_on"] and parsed_dates["ends_on"]:
            if parsed_dates["ends_on"] < parsed_dates["starts_on"]:
                return _invalid("ends_on may not precede starts_on.", "ends_on")

        existing = self._find_campaign_by_code(source_code)
        if existing is not None:
            return _invalid(
                f"source_code is already used by campaign {existing.campaign_id}.", "source_code"
            )

        campaign_id = self._next_id("campaign")
        campaign = Campaign(
            campaign_id=campaign_id,
            name=name,
            source_code=source_code,
            source_type=source_type,
            status="open",
            starts_on=parsed_dates["starts_on"],
            ends_on=parsed_dates["ends_on"],
            description=description,
            created_at=self._now(),
            closed_at=None,
        )
        self.config.campaigns[campaign_id] = campaign
        return self._campaign_view(campaign)

    @tool
    def update_campaign(
        self,
        campaign_id: str,
        name: Optional[str] = None,
        source_code: Optional[str] = None,
        source_type: Optional[
            Literal["expo_badge_scan", "website_form", "inbound_phone", "referral"]
        ] = None,
        starts_on: Optional[str] = None,
        ends_on: Optional[str] = None,
        description: Optional[str] = None,
    ) -> dict:
        """Correct a campaign's label, source type, active dates or description, and fix a mistyped source code while unreferenced.

        Args:
            campaign_id: Campaign to correct, from create_campaign or list_campaigns.
            name: Replacement label; must not be blank when supplied.
            source_code: Corrected source code, accepted only while no membership or consent record cites the campaign.
            source_type: Corrected origin category: expo_badge_scan, website_form, inbound_phone or referral.
            starts_on: Corrected first active date as YYYY-MM-DD.
            ends_on: Corrected last active date as YYYY-MM-DD; may not precede the resulting starts_on.
            description: Corrected note about the source.

        Returns:
            The updated campaign object with its current member_count. A cited source_code is refused with instructions to create a replacement campaign.
        """
        campaign = self._campaign(campaign_id)
        if campaign is None:
            return _not_found(f"Campaign {campaign_id} does not exist.", "campaign_id")
        if all(
            value is None
            for value in (name, source_code, source_type, starts_on, ends_on, description)
        ):
            return _invalid("Supply at least one field to correct.", None)

        updates: Dict[str, object] = {}
        if name is not None:
            if not isinstance(name, str) or not name.strip():
                return _invalid("name must be a non-blank campaign label.", "name")
            updates["name"] = name
        if source_type is not None:
            if source_type not in SOURCE_TYPES:
                return _invalid(
                    "source_type must be one of expo_badge_scan, website_form, inbound_phone, referral.",
                    "source_type",
                )
            updates["source_type"] = source_type
        if description is not None:
            if not isinstance(description, str):
                return _invalid("description must be a string.", "description")
            updates["description"] = description

        if source_code is not None:
            if not isinstance(source_code, str) or not source_code.strip():
                return _invalid("source_code must be a non-blank intake source code.", "source_code")
            cited_by_membership = any(
                row.campaign_id == campaign.campaign_id for row in self.config.memberships.values()
            )
            cited_by_consent = any(
                row.campaign_id == campaign.campaign_id for row in self.config.consents.values()
            )
            if cited_by_membership or cited_by_consent:
                return _invalid(
                    f"source_code cannot change after campaign {campaign.campaign_id} is cited by a membership or consent record; create a replacement campaign with the corrected code and re-enrol the memberships.",
                    "source_code",
                )
            clash = self._find_campaign_by_code(source_code)
            if clash is not None and clash.campaign_id != campaign.campaign_id:
                return _invalid(
                    f"source_code is already used by campaign {clash.campaign_id}.", "source_code"
                )
            updates["source_code"] = source_code

        resulting_starts = campaign.starts_on
        resulting_ends = campaign.ends_on
        for field_name, value in (("starts_on", starts_on), ("ends_on", ends_on)):
            if value is None:
                continue
            try:
                parsed = _parse_date(value)
            except (ValueError, TypeError):
                return _invalid(f"{field_name} must be a calendar date in YYYY-MM-DD form.", field_name)
            updates[field_name] = parsed
            if field_name == "starts_on":
                resulting_starts = parsed
            else:
                resulting_ends = parsed
        if resulting_starts and resulting_ends and resulting_ends < resulting_starts:
            return _invalid("ends_on may not precede starts_on.", "ends_on")

        candidate = campaign.model_copy(update=updates)
        try:
            Campaign(**candidate.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            return _invalid(f"Campaign update is invalid: {exc}", None)
        self.config.campaigns[campaign.campaign_id] = candidate
        return self._campaign_view(candidate)

    @tool
    def close_campaign(self, campaign_id: str) -> dict:
        """Retire a roster so it no longer accepts enrolments while its memberships and consent evidence stay readable.

        Args:
            campaign_id: Campaign to retire, from get_campaign or list_campaigns.

        Returns:
            The closed campaign object with closed_at and member_count. A second close is refused; there is no reopen, and consent recording plus contactability reads keep working.
        """
        campaign = self._campaign(campaign_id)
        if campaign is None:
            return _not_found(f"Campaign {campaign_id} does not exist.", "campaign_id")
        if campaign.status == "closed":
            return _invalid(
                f"Campaign {campaign_id} is already closed; create a new campaign instead of reopening.",
                "campaign_id",
            )
        campaign.status = "closed"
        campaign.closed_at = self._now()
        return self._campaign_view(campaign)

    @tool
    def get_campaign(self, campaign_id: str) -> dict:
        """Read one campaign register entry by id, including its current roster count.

        Args:
            campaign_id: Campaign to read, from create_campaign, list_campaigns or a membership row.

        Returns:
            The campaign object with source_code, status, active dates, description, closed_at and member_count (non-voided roster rows). An unknown id returns a resource_not_found error.
        """
        campaign = self._campaign(campaign_id)
        if campaign is None:
            return _not_found(f"Campaign {campaign_id} does not exist.", "campaign_id")
        return self._campaign_view(campaign)

    @tool
    def list_campaigns(
        self,
        source_code: Optional[str] = None,
        source_type: Optional[
            Literal["expo_badge_scan", "website_form", "inbound_phone", "referral"]
        ] = None,
        status: Optional[Literal["open", "closed"]] = None,
        count: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List campaigns matching the supplied filters, ordered by creation instant, so a source code can be resolved to its roster.

        Args:
            source_code: Optional exact source code to match, case-insensitive, e.g. EXPO2026.
            source_type: Optional origin category: expo_badge_scan, website_form, inbound_phone or referral.
            status: Optional roster status filter: open or closed.
            count: Page size 1-100; defaults to 10.
            offset: Number of matching campaigns to skip; defaults to 0.

        Returns:
            An object with campaigns (each carrying campaign_id, source_code, status, dates, closed_at and member_count), total_items, count and offset. An empty match is a successful empty page.
        """
        if source_type is not None and source_type not in SOURCE_TYPES:
            return _invalid(
                "source_type must be one of expo_badge_scan, website_form, inbound_phone, referral.",
                "source_type",
            )
        if status is not None and status not in ("open", "closed"):
            return _invalid("status must be open or closed.", "status")
        if count is None:
            count = 10
        if offset is None:
            offset = 0
        if not isinstance(count, int) or isinstance(count, bool) or count < 1 or count > 100:
            return _invalid("count must be an integer between 1 and 100.", "count")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _invalid("offset must be a non-negative integer.", "offset")

        rows = list(self.config.campaigns.values())
        if source_code is not None:
            if not isinstance(source_code, str):
                return _invalid("source_code must be a string.", "source_code")
            wanted = source_code.strip().lower()
            rows = [row for row in rows if row.source_code.strip().lower() == wanted]
        if source_type is not None:
            rows = [row for row in rows if row.source_type == source_type]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        rows.sort(key=lambda row: (_parse_instant(row.created_at), row.campaign_id))

        total = len(rows)
        page = rows[offset : offset + count]
        return {
            "campaigns": [self._campaign_row(row) for row in page],
            "total_items": total,
            "count": count,
            "offset": offset,
        }

    # -- roster membership -------------------------------------------------

    @tool
    def enroll_member(
        self,
        campaign_id: str,
        contact_ref: str,
        lead_ref: Optional[str] = None,
        enrolled_at: Optional[str] = None,
    ) -> dict:
        """Enrol an account-conversion contact reference on an open campaign roster, carrying that campaign's source code.

        Args:
            campaign_id: Open campaign to enrol into, from list_campaigns or get_campaign.
            contact_ref: Opaque contact reference from account conversion, e.g. cnt_77120; no email address or phone number is accepted.
            lead_ref: Optional opaque surviving-lead reference showing which inquiry the enrolment came from.
            enrolled_at: Optional ISO-8601 instant of the real intake, e.g. 2026-07-15T18:04:22+00:00; defaults to now and may not be in the future.

        Returns:
            created (false when a non-voided row already exists for the pair) plus the membership object whose membership_id is cited by record_consent and get_membership.
        """
        campaign = self._campaign(campaign_id)
        if campaign is None:
            return _not_found(f"Campaign {campaign_id} does not exist.", "campaign_id")
        if not isinstance(contact_ref, str) or not contact_ref.strip():
            return _invalid("contact_ref must be a non-blank opaque contact reference.", "contact_ref")
        if lead_ref is not None and not isinstance(lead_ref, str):
            return _invalid("lead_ref must be a string when supplied.", "lead_ref")
        if enrolled_at is None:
            stamp = self._now()
        else:
            stamp, problem = self._instant_ok(enrolled_at, "enrolled_at")
            if problem is not None:
                return problem
        if campaign.status == "closed":
            return _error(
                "campaign_closed",
                f"Campaign {campaign_id} is closed and does not accept new enrolments.",
                "campaign_id",
            )

        for row in self.config.memberships.values():
            if (
                row.campaign_id == campaign.campaign_id
                and row.contact_ref == contact_ref
                and row.status != "voided"
            ):
                return {"created": False, "membership": self._membership_view(row)}

        membership_id = self._next_id("membership")
        membership = Membership(
            membership_id=membership_id,
            campaign_id=campaign.campaign_id,
            contact_ref=contact_ref,
            lead_ref=lead_ref,
            source_code=campaign.source_code,
            status="active",
            enrolled_at=stamp,
            withdrawn_at=None,
            withdrawal_reason=None,
            voided_at=None,
            void_reason=None,
            last_changed=self._now(),
        )
        self.config.memberships[membership_id] = membership
        return {"created": True, "membership": self._membership_view(membership)}

    @tool
    def get_membership(self, membership_id: str) -> dict:
        """Read one roster row by membership id, including its status and the source code it carries.

        Args:
            membership_id: Roster row to read, from enroll_member or list_campaign_members.

        Returns:
            The membership object with campaign_id, contact_ref, lead_ref, source_code, status, enrolment, withdrawal and void evidence. An unknown id returns a resource_not_found error.
        """
        row = self.config.memberships.get(membership_id)
        if row is None:
            return _not_found(f"Membership {membership_id} does not exist.", "membership_id")
        return self._membership_view(row)

    @tool
    def list_campaign_members(
        self,
        campaign_id: str,
        status: Optional[Literal["active", "withdrawn", "voided", "all"]] = None,
        count: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Read a campaign's roster filtered by row status, ordered by enrolment instant.

        Args:
            campaign_id: Campaign whose roster is read, from list_campaigns or get_campaign.
            status: Filter: active, withdrawn, voided or all; defaults to active.
            count: Page size 1-100; defaults to 25.
            offset: Number of matching rows to skip; defaults to 0.

        Returns:
            An object with campaign_id, members (membership_id, contact_ref, lead_ref, source_code, status, timestamps), total_items, count and offset.
        """
        if self._campaign(campaign_id) is None:
            return _not_found(f"Campaign {campaign_id} does not exist.", "campaign_id")
        if status is None:
            status = "active"
        if status not in ("active", "withdrawn", "voided", "all"):
            return _invalid("status must be active, withdrawn, voided or all.", "status")
        if count is None:
            count = 25
        if offset is None:
            offset = 0
        if not isinstance(count, int) or isinstance(count, bool) or count < 1 or count > 100:
            return _invalid("count must be an integer between 1 and 100.", "count")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _invalid("offset must be a non-negative integer.", "offset")

        rows = [row for row in self.config.memberships.values() if row.campaign_id == campaign_id]
        if status != "all":
            rows = [row for row in rows if row.status == status]
        rows.sort(key=lambda row: (_parse_instant(row.enrolled_at), row.membership_id))

        total = len(rows)
        page = rows[offset : offset + count]
        return {
            "campaign_id": campaign_id,
            "members": [self._membership_view(row) for row in page],
            "total_items": total,
            "count": count,
            "offset": offset,
        }

    @tool
    def withdraw_membership(
        self,
        membership_id: str,
        reason: Literal["contact_opt_out", "duplicate_roster_row", "administrative_correction"],
    ) -> dict:
        """Retire an active roster row while keeping the row and its evidence readable.

        Args:
            membership_id: Roster row to retire, from enroll_member or list_campaign_members.
            reason: Why the row is retired: contact_opt_out, duplicate_roster_row or administrative_correction.

        Returns:
            The membership object with status withdrawn, withdrawn_at, withdrawal_reason and last_changed. Consent records are untouched, and the campaign/contact key stays occupied until void_membership runs.
        """
        row = self.config.memberships.get(membership_id)
        if row is None:
            return _not_found(f"Membership {membership_id} does not exist.", "membership_id")
        if reason not in MEMBERSHIP_WITHDRAWAL_REASONS:
            return _invalid(
                "reason must be contact_opt_out, duplicate_roster_row or administrative_correction.",
                "reason",
            )
        if row.status != "active":
            return _invalid(
                f"Membership {membership_id} is {row.status} and cannot be withdrawn; only active rows can be withdrawn.",
                "membership_id",
            )
        now = self._now()
        row.status = "withdrawn"
        row.withdrawn_at = now
        row.withdrawal_reason = reason
        row.last_changed = now
        return self._membership_view(row)

    @tool
    def void_membership(
        self,
        membership_id: str,
        reason: Literal["wrong_contact_ref", "wrong_lead_ref", "administrative_correction"],
    ) -> dict:
        """Void a mis-keyed roster row and free its campaign/contact key for a corrected enrolment.

        Args:
            membership_id: Roster row to void, from get_membership or list_campaign_members.
            reason: Why the row is voided: wrong_contact_ref, wrong_lead_ref or administrative_correction.

        Returns:
            The membership object with status voided, voided_at, void_reason and last_changed. Refused with membership_cited while a non-voided consent record still cites the row.
        """
        row = self.config.memberships.get(membership_id)
        if row is None:
            return _not_found(f"Membership {membership_id} does not exist.", "membership_id")
        if reason not in MEMBERSHIP_VOID_REASONS:
            return _invalid(
                "reason must be wrong_contact_ref, wrong_lead_ref or administrative_correction.",
                "reason",
            )
        if row.status == "voided":
            return _invalid(
                f"Membership {membership_id} is already voided.", "membership_id"
            )
        for consent in self.config.consents.values():
            if consent.membership_id == membership_id and not consent.voided:
                return _error(
                    "membership_cited",
                    f"Consent record {consent.consent_id} still cites this membership; correct or void that consent record first.",
                    "membership_id",
                )
        now = self._now()
        row.status = "voided"
        row.voided_at = now
        row.void_reason = reason
        row.last_changed = now
        return self._membership_view(row)

    # -- consent -----------------------------------------------------------

    @tool
    def record_consent(
        self,
        contact_ref: str,
        channel: Literal["email", "phone"],
        basis: Literal["stated_at_intake", "written_opt_in", "existing_relationship"],
        statement_version: Literal["email-demo-confirm-v1", "phone-demo-confirm-v1"],
        captured_at: Optional[str] = None,
        campaign_id: Optional[str] = None,
        membership_id: Optional[str] = None,
        evidence_ref: Optional[str] = None,
    ) -> dict:
        """Record a contact's stated channel-level consent captured at intake, superseding the standing record on that channel.

        Args:
            contact_ref: Opaque contact reference from account conversion, e.g. cnt_77120; the consent belongs to this contact across campaigns.
            channel: Channel the consent governs: email or phone.
            basis: How consent was obtained: stated_at_intake, written_opt_in or existing_relationship.
            statement_version: Wording agreed to: email-demo-confirm-v1 for email, phone-demo-confirm-v1 for phone.
            captured_at: Optional ISO-8601 instant the consent was captured, e.g. 2026-07-15T18:04:22+00:00; defaults to now and may not be in the future.
            campaign_id: Optional campaign where the consent was obtained; its source_code is copied onto the record.
            membership_id: Optional roster row the consent was captured through; must belong to the same contact_ref and not be voided.
            evidence_ref: Optional opaque lead or call reference evidencing the consent, e.g. lead_9a13.

        Returns:
            standing (true when the new record now stands) plus the consent object with consent_id, statement_text, captured_at, effective_at and supersedes_consent_id.
        """
        if not isinstance(contact_ref, str) or not contact_ref.strip():
            return _invalid("contact_ref must be a non-blank opaque contact reference.", "contact_ref")
        if channel not in CHANNELS:
            return _invalid("channel must be email or phone.", "channel")
        if basis not in CONSENT_BASES:
            return _invalid(
                "basis must be stated_at_intake, written_opt_in or existing_relationship.", "basis"
            )
        if statement_version not in STATEMENT_TEXTS:
            return _invalid(
                "statement_version must be email-demo-confirm-v1 or phone-demo-confirm-v1.",
                "statement_version",
            )
        if statement_version != STATEMENT_VERSIONS[channel]:
            return _invalid(
                f"statement_version {statement_version} cannot be used with channel {channel}.",
                "statement_version",
            )
        if evidence_ref is not None and not isinstance(evidence_ref, str):
            return _invalid("evidence_ref must be a string when supplied.", "evidence_ref")
        if captured_at is None:
            stamp = self._now()
        else:
            stamp, problem = self._instant_ok(captured_at, "captured_at")
            if problem is not None:
                return problem

        campaign: Optional[Campaign] = None
        if campaign_id is not None:
            campaign = self._campaign(campaign_id)
            if campaign is None:
                return _not_found(f"Campaign {campaign_id} does not exist.", "campaign_id")

        cited_membership: Optional[Membership] = None
        if membership_id is not None:
            cited_membership = self.config.memberships.get(membership_id)
            if cited_membership is None:
                return _not_found(f"Membership {membership_id} does not exist.", "membership_id")
            if cited_membership.contact_ref != contact_ref:
                return _error(
                    "membership_mismatch",
                    f"Membership {membership_id} belongs to contact {cited_membership.contact_ref}, not {contact_ref}.",
                    "membership_id",
                )
            if cited_membership.status == "voided":
                return _invalid(
                    f"Membership {membership_id} is voided and cannot be cited by a new consent record.",
                    "membership_id",
                )

        standing = self._standing_consent(contact_ref, channel)
        consent_id = self._next_id("consent")
        record = ConsentRecord(
            consent_id=consent_id,
            contact_ref=contact_ref,
            channel=channel,
            status="granted",
            basis=basis,
            statement_version=statement_version,
            statement_text=STATEMENT_TEXTS[statement_version],
            captured_at=stamp,
            effective_at=stamp,
            campaign_id=campaign.campaign_id if campaign is not None else None,
            source_code=campaign.source_code if campaign is not None else None,
            membership_id=membership_id,
            evidence_ref=evidence_ref,
            withdrawal_reason=None,
            supersedes_consent_id=standing.consent_id if standing is not None else None,
            voided=False,
            void_reason=None,
            voided_at=None,
            recorded_at=self._now(),
        )
        self.config.consents[consent_id] = record
        now_standing = self._standing_consent(contact_ref, channel)
        return {
            "standing": now_standing is not None and now_standing.consent_id == consent_id,
            "consent": self._consent_view(record),
        }

    @tool
    def withdraw_consent(
        self,
        contact_ref: str,
        channel: Literal["email", "phone"],
        reason_code: Literal[
            "contact_opt_out", "spam_complaint", "hard_bounce", "administrative_correction"
        ],
        effective_at: Optional[str] = None,
    ) -> dict:
        """Record an opt-out or suppression on one channel so contactability stops offering that channel from the effective instant.

        Args:
            contact_ref: Contact reference whose channel consent is withdrawn.
            channel: Channel being withdrawn: email or phone.
            reason_code: Why consent is withdrawn: contact_opt_out, spam_complaint, hard_bounce or administrative_correction.
            effective_at: Optional ISO-8601 instant the withdrawal takes effect; defaults to now, may not precede the withdrawn grant's captured_at and may not be in the future.

        Returns:
            standing (true when the withdrawal now stands) plus the withdrawn consent object superseding the earlier grant. Only record_consent restores the channel afterwards.
        """
        if not isinstance(contact_ref, str) or not contact_ref.strip():
            return _invalid("contact_ref must be a non-blank opaque contact reference.", "contact_ref")
        if channel not in CHANNELS:
            return _invalid("channel must be email or phone.", "channel")
        if reason_code not in WITHDRAWAL_REASONS:
            return _invalid(
                "reason_code must be contact_opt_out, spam_complaint, hard_bounce or administrative_correction.",
                "reason_code",
            )
        grant = self._standing_consent(contact_ref, channel)
        if grant is None or grant.status != "granted":
            return _error(
                "no_standing_consent",
                f"No granted consent stands for contact {contact_ref} on channel {channel}.",
                "contact_ref",
            )
        if effective_at is None:
            stamp = self._now()
        else:
            stamp, problem = self._instant_ok(effective_at, "effective_at")
            if problem is not None:
                return problem
        if _parse_instant(stamp) < _parse_instant(grant.captured_at):
            return _invalid(
                "effective_at may not precede the captured_at of the grant being withdrawn.",
                "effective_at",
            )

        consent_id = self._next_id("consent")
        record = ConsentRecord(
            consent_id=consent_id,
            contact_ref=contact_ref,
            channel=channel,
            status="withdrawn",
            basis=grant.basis,
            statement_version=grant.statement_version,
            statement_text=grant.statement_text,
            captured_at=stamp,
            effective_at=stamp,
            campaign_id=None,
            source_code=None,
            membership_id=None,
            evidence_ref=None,
            withdrawal_reason=reason_code,
            supersedes_consent_id=grant.consent_id,
            voided=False,
            void_reason=None,
            voided_at=None,
            recorded_at=self._now(),
        )
        self.config.consents[consent_id] = record
        now_standing = self._standing_consent(contact_ref, channel)
        return {
            "standing": now_standing is not None and now_standing.consent_id == consent_id,
            "consent": self._consent_view(record),
        }

    @tool
    def correct_consent(
        self,
        consent_id: str,
        void_reason: Literal[
            "wrong_channel",
            "wrong_contact",
            "wrong_instant",
            "wrong_statement_version",
            "administrative_correction",
        ],
        corrected_contact_ref: Optional[str] = None,
        corrected_channel: Optional[Literal["email", "phone"]] = None,
        corrected_captured_at: Optional[str] = None,
        corrected_statement_version: Optional[
            Literal["email-demo-confirm-v1", "phone-demo-confirm-v1"]
        ] = None,
        corrected_basis: Optional[
            Literal["stated_at_intake", "written_opt_in", "existing_relationship"]
        ] = None,
    ) -> dict:
        """Void a wrongly recorded consent decision and, when corrected values are supplied, append the corrected replacement.

        Args:
            consent_id: Consent record to repair, from record_consent, get_contact_consent or list_consent_events.
            void_reason: Why the record is wrong: wrong_channel, wrong_contact, wrong_instant, wrong_statement_version or administrative_correction.
            corrected_contact_ref: Optional corrected contact reference; a different one moves the replacement and clears the membership citation.
            corrected_channel: Optional corrected channel: email or phone.
            corrected_captured_at: Optional corrected ISO-8601 capture instant; may not be in the future.
            corrected_statement_version: Optional corrected wording version matching the resulting channel.
            corrected_basis: Optional corrected basis: stated_at_intake, written_opt_in or existing_relationship.

        Returns:
            voided_consent, replacement_consent (null when no corrected value was supplied) and standing, a map of channel to the consent id now standing. Refusals change nothing.
        """
        record = self.config.consents.get(consent_id)
        if record is None:
            return _not_found(f"Consent record {consent_id} does not exist.", "consent_id")
        if record.voided:
            return _error(
                "already_voided",
                f"Consent record {consent_id} is already voided.",
                "consent_id",
            )
        if void_reason not in CONSENT_VOID_REASONS:
            return _invalid(
                "void_reason must be wrong_channel, wrong_contact, wrong_instant, wrong_statement_version or administrative_correction.",
                "void_reason",
            )

        any_correction = any(
            value is not None
            for value in (
                corrected_contact_ref,
                corrected_channel,
                corrected_captured_at,
                corrected_statement_version,
                corrected_basis,
            )
        )

        new_contact = record.contact_ref
        new_channel = record.channel
        new_captured = record.captured_at
        new_version = record.statement_version
        new_basis = record.basis

        if corrected_contact_ref is not None:
            if not isinstance(corrected_contact_ref, str) or not corrected_contact_ref.strip():
                return _invalid(
                    "corrected_contact_ref must be a non-blank opaque contact reference.",
                    "corrected_contact_ref",
                )
            new_contact = corrected_contact_ref
        if corrected_channel is not None:
            if corrected_channel not in CHANNELS:
                return _invalid("corrected_channel must be email or phone.", "corrected_channel")
            new_channel = corrected_channel
        if corrected_captured_at is not None:
            new_captured, problem = self._instant_ok(corrected_captured_at, "corrected_captured_at")
            if problem is not None:
                return problem
        if corrected_statement_version is not None:
            if corrected_statement_version not in STATEMENT_TEXTS:
                return _invalid(
                    "corrected_statement_version must be email-demo-confirm-v1 or phone-demo-confirm-v1.",
                    "corrected_statement_version",
                )
            new_version = corrected_statement_version
        if corrected_basis is not None:
            if corrected_basis not in CONSENT_BASES:
                return _invalid(
                    "corrected_basis must be stated_at_intake, written_opt_in or existing_relationship.",
                    "corrected_basis",
                )
            new_basis = corrected_basis

        if new_version != STATEMENT_VERSIONS[new_channel]:
            return _invalid(
                f"statement_version {new_version} cannot be used with channel {new_channel}.",
                "corrected_statement_version",
            )

        now = self._now()
        record.voided = True
        record.void_reason = void_reason
        record.voided_at = now
        voided_view = self._consent_view(record)

        replacement_view: Optional[dict] = None
        if any_correction:
            new_effective = new_captured
            target_standing = self._standing_consent(new_contact, new_channel)
            replacement_id = self._next_id("consent")
            replacement = ConsentRecord(
                consent_id=replacement_id,
                contact_ref=new_contact,
                channel=new_channel,
                status=record.status,
                basis=new_basis,
                statement_version=new_version,
                statement_text=STATEMENT_TEXTS[new_version],
                captured_at=new_captured,
                effective_at=new_effective,
                campaign_id=record.campaign_id,
                source_code=record.source_code,
                membership_id=record.membership_id if new_contact == record.contact_ref else None,
                evidence_ref=record.evidence_ref,
                withdrawal_reason=record.withdrawal_reason,
                supersedes_consent_id=(
                    target_standing.consent_id
                    if target_standing is not None
                    else record.consent_id
                ),
                voided=False,
                void_reason=None,
                voided_at=None,
                recorded_at=now,
            )
            self.config.consents[replacement_id] = replacement
            replacement_view = self._consent_view(replacement)

        standing: Dict[str, Optional[str]] = {}
        for channel in CHANNELS:
            current = self._standing_consent(new_contact, channel)
            standing[channel] = current.consent_id if current is not None else None
        if new_contact != record.contact_ref:
            for channel in CHANNELS:
                current = self._standing_consent(record.contact_ref, channel)
                standing[f"{record.contact_ref}:{channel}"] = (
                    current.consent_id if current is not None else None
                )

        return {
            "voided_consent": voided_view,
            "replacement_consent": replacement_view,
            "standing": standing,
        }

    # -- reads -------------------------------------------------------------

    @tool
    def get_contact_consent(self, contact_ref: str, channel: Optional[Literal["email", "phone"]] = None) -> dict:
        """Read the standing consent record per channel for one contact reference, with the full history of superseded and voided records.

        Args:
            contact_ref: Contact reference whose consent evidence is read, e.g. cnt_77120.
            channel: Optional channel filter applied to the history: email or phone.

        Returns:
            contact_ref, as_of, standing (email and phone entries, each the standing consent object or null) and history ordered by recorded_at, each row flagged standing. A contact with no records returns nulls and an empty history.
        """
        if not isinstance(contact_ref, str) or not contact_ref.strip():
            return _invalid("contact_ref must be a non-blank opaque contact reference.", "contact_ref")
        if channel is not None and channel not in CHANNELS:
            return _invalid("channel must be email or phone when supplied.", "channel")

        standing: Dict[str, Optional[dict]] = {}
        standing_ids: Dict[str, Optional[str]] = {}
        for name in CHANNELS:
            current = self._standing_consent(contact_ref, name)
            standing[name] = self._consent_view(current) if current is not None else None
            standing_ids[name] = current.consent_id if current is not None else None

        rows = [row for row in self.config.consents.values() if row.contact_ref == contact_ref]
        if channel is not None:
            rows = [row for row in rows if row.channel == channel]
        rows.sort(key=lambda row: (_parse_instant(row.recorded_at), row.consent_id))

        history: List[dict] = []
        for row in rows:
            entry = self._consent_view(row)
            entry["standing"] = standing_ids.get(row.channel) == row.consent_id
            history.append(entry)

        return {
            "contact_ref": contact_ref,
            "as_of": self._now(),
            "standing": standing,
            "history": history,
        }

    @tool
    def get_contactability(
        self, contact_ref: str, campaign_id: Optional[str] = None
    ) -> dict:
        """Answer which channels may carry a demo confirmation to a contact, derived from standing consent and roster status.

        Args:
            contact_ref: Contact reference to answer for, e.g. cnt_77120; a contact with no records is answerable.
            campaign_id: Optional campaign to scope the answer to, from list_campaigns; omit for a contact-wide read.

        Returns:
            contact_ref, as_of, campaign_id, channels (per channel: usable, standing_status, reason_code, consent_id, effective_at) and usable_channels, e.g. ["phone"]. Read-only; no consent is changed.
        """
        if not isinstance(contact_ref, str) or not contact_ref.strip():
            return _invalid("contact_ref must be a non-blank opaque contact reference.", "contact_ref")
        if campaign_id is not None:
            if self._campaign(campaign_id) is None:
                return _not_found(f"Campaign {campaign_id} does not exist.", "campaign_id")
        return self._contactability(contact_ref, campaign_id)

    @tool
    def list_consent_events(
        self,
        contact_ref: Optional[str] = None,
        channel: Optional[Literal["email", "phone"]] = None,
        campaign_id: Optional[str] = None,
        include_voided: Optional[bool] = None,
        count: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Read the append-only consent ledger across contacts, campaigns and channels, ordered by recording instant.

        Args:
            contact_ref: Optional exact contact reference to filter to.
            channel: Optional channel filter: email or phone.
            campaign_id: Optional campaign to filter to, e.g. camp_expo2026.
            include_voided: Whether voided records are included; defaults to true.
            count: Page size 1-100; defaults to 25.
            offset: Number of matching records to skip; defaults to 0.

        Returns:
            events (full consent objects plus standing and superseded flags), total_items, count and offset. An empty filter match is a successful empty page.
        """
        if contact_ref is not None and not isinstance(contact_ref, str):
            return _invalid("contact_ref must be a string when supplied.", "contact_ref")
        if channel is not None and channel not in CHANNELS:
            return _invalid("channel must be email or phone when supplied.", "channel")
        if include_voided is None:
            include_voided = True
        if not isinstance(include_voided, bool):
            return _invalid("include_voided must be a boolean.", "include_voided")
        if count is None:
            count = 25
        if offset is None:
            offset = 0
        if not isinstance(count, int) or isinstance(count, bool) or count < 1 or count > 100:
            return _invalid("count must be an integer between 1 and 100.", "count")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _invalid("offset must be a non-negative integer.", "offset")

        rows = list(self.config.consents.values())
        if contact_ref is not None:
            rows = [row for row in rows if row.contact_ref == contact_ref]
        if channel is not None:
            rows = [row for row in rows if row.channel == channel]
        if campaign_id is not None:
            rows = [row for row in rows if row.campaign_id == campaign_id]
        if not include_voided:
            rows = [row for row in rows if not row.voided]
        rows.sort(key=lambda row: (_parse_instant(row.recorded_at), row.consent_id))

        total = len(rows)
        page = rows[offset : offset + count]
        events: List[dict] = []
        for row in page:
            entry = self._consent_view(row)
            current = self._standing_consent(row.contact_ref, row.channel)
            entry["standing"] = current is not None and current.consent_id == row.consent_id
            entry["superseded"] = any(
                other.supersedes_consent_id == row.consent_id for other in self.config.consents.values()
            )
            events.append(entry)

        return {
            "events": events,
            "total_items": total,
            "count": count,
            "offset": offset,
        }


TOOL_CLASS = CampaignRoster
