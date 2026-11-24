"""LeadInbox: the intake coordinator's inbox of record for Marlow Equipment's inside-sales office."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference data (module-level catalogs)
# ---------------------------------------------------------------------------

INTAKE_CHANNELS = ["WEBSITE_FORM", "EXPO_BADGE_SCAN"]

SOURCE_CAMPAIGN_CODES: Dict[str, dict] = {
    "EXPO-IHE-2026": {
        "code": "EXPO-IHE-2026",
        "label": "Inland Hospitality Expo, Spokane Convention Center",
        "valid_from": "2026-07-14",
        "valid_to": "2026-07-15",
    },
    "WEB-2026Q3-GENERAL": {
        "code": "WEB-2026Q3-GENERAL",
        "label": "Website general contact/quote form, Q3 2026",
        "valid_from": "2026-07-01",
        "valid_to": "2026-09-30",
    },
    "WEB-2026Q3-DEMO": {
        "code": "WEB-2026Q3-DEMO",
        "label": "Website request-a-demo form, Q3 2026",
        "valid_from": "2026-07-01",
        "valid_to": "2026-09-30",
    },
}

MERGE_REASON_CODES: Dict[str, bool] = {
    "EVENT_AND_WEB_DUPLICATE": False,
    "SAME_CONTACT_REPEAT_SUBMISSION": False,
    "BADGE_AND_FORM_SAME_PERSON": False,
    "MANUAL_OVERRIDE_WITH_NOTE": True,
}

SPLIT_REASON_CODES: Dict[str, bool] = {
    "WRONG_DUPLICATE_MERGED": False,
    "WRONG_SURVIVOR_CHOSEN": False,
    "MERGED_IN_ERROR": False,
    "OTHER_WITH_NOTE": True,
}

VOID_REASON_CODES: Dict[str, bool] = {
    "SPAM_OR_BOT": False,
    "TEST_SUBMISSION": False,
    "VENDOR_SOLICITATION": False,
    "INCOMPLETE_CONTACT_DETAILS": False,
    "CONTACT_REQUESTED_REMOVAL": False,
    "OTHER_WITH_NOTE": True,
}

RESTORE_REASON_CODES: Dict[str, bool] = {
    "WRONG_VOID": False,
    "SPAM_MISJUDGED": False,
    "RESTORED_BY_REQUEST": False,
    "OTHER_WITH_NOTE": True,
}

CORRECTION_REASON_CODES: Dict[str, bool] = {
    "MISKEYED_CONTACT_DATA": False,
    "MISKEYED_COMPANY_NAME": False,
    "WRONG_RECEIVED_AT": False,
    "WRONG_SUBMITTED_AT": False,
    "WRONG_LOCATION": False,
    "WRONG_INTEREST_NOTE": False,
    "OTHER_WITH_NOTE": True,
}

ATTRIBUTION_BASIS_CODES = [
    "FORM_SOURCE_FIELD",
    "BADGE_SCAN_EVIDENCE",
    "COORDINATOR_REVIEW",
    "CORRECTION",
]

CONSENT_CHANNELS = ["EMAIL", "PHONE"]
CONSENT_STATUSES = ["GRANTED", "DECLINED", "NOT_STATED"]
CONSENT_BASES = [
    "WEB_FORM_CHECKBOX",
    "EXPO_BADGE_CONSENT_NOTICE",
    "VERBAL_AT_BOOTH",
    "CONTACT_WITHDRAWAL",
]
CONSENT_SCOPES = ["EVENT_FOLLOW_UP", "GENERAL"]

MATCH_KEYS = [
    {"key_type": "EMAIL", "confidence": 100},
    {"key_type": "PHONE", "confidence": 95},
    {"key_type": "DOMAIN", "confidence": 90},
    {"key_type": "COMPANY_NAME", "confidence": 70},
]

MERGE_BATCH_LIMIT = 3

EVENT_TYPES = [
    "INQUIRY_RECEIVED",
    "INQUIRY_CORRECTED",
    "LEADS_MERGED",
    "LEAD_SPLIT",
    "INQUIRY_VOIDED",
    "INQUIRY_RESTORED",
    "SOURCE_CAMPAIGN_RECORDED",
    "CONSENT_RECORDED",
    "INTAKE_CONFIRMED",
]

LEGAL_SUFFIXES = ("inc", "llc", "co", "corp", "ltd")


# ---------------------------------------------------------------------------
# Normalization helpers
# ---------------------------------------------------------------------------

def normalize_email(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = value.strip().lower()
    return text or None


def normalize_phone(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    digits = re.sub(r"[^0-9]", "", value)
    if not digits:
        return None
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    if len(digits) == 10:
        return "+1" + digits
    return "+" + digits


def normalize_domain(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = value.strip().lower()
    if not text:
        return None
    text = re.sub(r"^[a-z][a-z0-9+.\-]*://", "", text)
    text = text.split("/", 1)[0]
    text = text.split("?", 1)[0]
    if text.startswith("www."):
        text = text[4:]
    return text or None


def normalize_company(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = re.sub(r"\s+", " ", value.strip()).lower()
    if not text:
        return None
    parts = text.split(" ")
    while len(parts) > 1 and parts[-1].strip(".,") in LEGAL_SUFFIXES:
        parts.pop()
    return " ".join(parts).strip(" .,") or None


def parse_instant(value: str) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def format_instant(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def local_date(value: datetime) -> str:
    """America/Los_Angeles local calendar date (PDT = UTC-7 during July 2026)."""
    return (value.astimezone(timezone.utc) - _PDT_OFFSET).date().isoformat()


from datetime import timedelta

_PDT_OFFSET = timedelta(hours=7)


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------

class VoidRecord(BaseModel):
    void_reason_code: str
    note: Optional[str] = None
    voided_at: str
    restored_at: Optional[str] = None


class ConsentStatement(BaseModel):
    statement_id: str
    lead_reference: str
    channel: Literal["EMAIL", "PHONE"]
    status: Literal["GRANTED", "DECLINED", "NOT_STATED"]
    basis: Literal[
        "WEB_FORM_CHECKBOX",
        "EXPO_BADGE_CONSENT_NOTICE",
        "VERBAL_AT_BOOTH",
        "CONTACT_WITHDRAWAL",
    ]
    scope: Literal["EVENT_FOLLOW_UP", "GENERAL"]
    stated_at: str
    recorded_at: str
    supersedes_statement_id: Optional[str] = None
    superseded_by_statement_id: Optional[str] = None
    carried_from_lead_reference: Optional[str] = None
    is_current: bool = True


class Lead(BaseModel):
    lead_reference: str
    intake_channel: Literal["WEBSITE_FORM", "EXPO_BADGE_SCAN"]
    source_campaign_code: Optional[str] = None
    original_source_campaign_code: Optional[str] = None
    received_at: str
    submitted_at: Optional[str] = None
    external_reference: Optional[str] = None
    company_name: str
    company_name_key: Optional[str] = None
    contact_first_name: Optional[str] = None
    contact_last_name: str
    contact_title: Optional[str] = None
    email: Optional[str] = None
    email_key: Optional[str] = None
    phone: Optional[str] = None
    phone_key: Optional[str] = None
    website: Optional[str] = None
    domain_key: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    postal_code: Optional[str] = None
    interest_note: Optional[str] = None
    intake_state: Literal["UNPROCESSED", "ACTIVE", "MERGED", "VOID"] = "UNPROCESSED"
    merged_into_lead_reference: Optional[str] = None
    state_before_merge: Optional[str] = None
    void: Optional[VoidRecord] = None
    lineage_version: int = 1


class EventDetails(BaseModel):
    reason_code: Optional[str] = None
    note: Optional[str] = None
    field_name: Optional[str] = None
    previous_value: Optional[str] = None
    new_value: Optional[str] = None
    previous_code: Optional[str] = None
    new_code: Optional[str] = None
    basis: Optional[str] = None
    channel: Optional[str] = None
    status: Optional[str] = None
    statement_id: Optional[str] = None
    previous_statement_id: Optional[str] = None
    intake_channel: Optional[str] = None
    external_reference: Optional[str] = None
    merged_into_lead_reference: Optional[str] = None
    survivor_lead_reference: Optional[str] = None
    restored_lead_reference: Optional[str] = None
    source_campaign_code: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)
    filled_fields: List[str] = Field(default_factory=list)
    unwound_fields: List[str] = Field(default_factory=list)
    conflicts: List[str] = Field(default_factory=list)
    merged_lead_references: List[str] = Field(default_factory=list)
    carried_statement_ids: List[str] = Field(default_factory=list)
    withdrawn_statement_ids: List[str] = Field(default_factory=list)
    consent_statuses: List[str] = Field(default_factory=list)
    changes: List[str] = Field(default_factory=list)


class IntakeEvent(BaseModel):
    event_id: str
    lead_reference: str
    event_type: Literal[
        "INQUIRY_RECEIVED",
        "INQUIRY_CORRECTED",
        "LEADS_MERGED",
        "LEAD_SPLIT",
        "INQUIRY_VOIDED",
        "INQUIRY_RESTORED",
        "SOURCE_CAMPAIGN_RECORDED",
        "CONSENT_RECORDED",
        "INTAKE_CONFIRMED",
    ]
    occurred_at: str
    lineage_version_after: int
    details: EventDetails = Field(default_factory=EventDetails)


# ---------------------------------------------------------------------------
# Opening fixtures: the unprocessed weekend web forms and expo badge scans
# ---------------------------------------------------------------------------

_FIXTURE_ROWS: List[dict] = [
    {
        "lead_reference": "LI-2026-0001",
        "intake_channel": "EXPO_BADGE_SCAN",
        "received_at": "2026-07-16T14:10:00+00:00",
        "submitted_at": "2026-07-14T10:20:00-07:00",
        "external_reference": "BADGE-2026-4101",
        "company_name": "Spokane Falls Bistro",
        "contact_first_name": "Marcus",
        "contact_last_name": "Reyes",
        "contact_title": "Owner",
        "email": "marcus@spokanefallsbistro.com",
        "phone": "(509) 555-0110",
        "website": "https://spokanefallsbistro.com",
        "city": "Spokane",
        "state": "WA",
        "postal_code": "99201",
        "interest_note": "Two convection ovens for the new dining room",
    },
    {
        "lead_reference": "LI-2026-0002",
        "intake_channel": "EXPO_BADGE_SCAN",
        "received_at": "2026-07-16T14:12:00+00:00",
        "submitted_at": "2026-07-14T13:45:00-07:00",
        "external_reference": "BADGE-2026-4102",
        "company_name": "Davenport Grand Hotel",
        "contact_first_name": "Priya",
        "contact_last_name": "Raman",
        "contact_title": "Purchasing Manager",
        "email": "priya.raman@davenportgrand.com",
        "phone": "(509) 555-0121",
        "website": "davenportgrand.com",
        "city": "Spokane",
        "state": "WA",
        "postal_code": "99201",
        "interest_note": "Guest laundry replacement, two floors",
    },
    {
        "lead_reference": "LI-2026-0003",
        "intake_channel": "WEBSITE_FORM",
        "received_at": "2026-07-20T13:05:00+00:00",
        "submitted_at": "2026-07-18T09:15:00-07:00",
        "external_reference": "WF-2026-0718-2101",
        "company_name": "Kettle Falls Diner",
        "contact_first_name": "Tom",
        "contact_last_name": "Alvarez",
        "email": "tom@kettlefallsdiner.com",
        "phone": "(509) 555-0130",
        "website": "https://kettlefallsdiner.com/quote",
        "city": "Kettle Falls",
        "state": "WA",
        "postal_code": "99141",
        "interest_note": "Walk-in cooler and prep tables",
    },
    {
        "lead_reference": "LI-2026-0004",
        "intake_channel": "EXPO_BADGE_SCAN",
        "received_at": "2026-07-16T14:20:00+00:00",
        "submitted_at": "2026-07-15T11:42:00-07:00",
        "external_reference": "BADGE-2026-4417",
        "company_name": "Riverbend Hospitality Group",
        "contact_first_name": "Dana",
        "contact_last_name": "Whitfield",
        "email": "dana@riverbendhospitality.com",
        "phone": "(509) 555-0142",
        "website": "riverbendhospitality.com",
        "city": "Spokane",
        "state": "WA",
        "postal_code": "99201",
    },
    {
        "lead_reference": "LI-2026-0005",
        "intake_channel": "EXPO_BADGE_SCAN",
        "received_at": "2026-07-16T14:25:00+00:00",
        "submitted_at": "2026-07-15T09:05:00-07:00",
        "external_reference": "BADGE-2026-4418",
        "company_name": "Northside Laundry Co",
        "contact_first_name": "Ellen",
        "contact_last_name": "Cho",
        "contact_title": "Operations Lead",
        "email": "ellen@northsidelaundry.com",
        "phone": "(509) 555-0155",
        "website": "northsidelaundry.com",
        "city": "Spokane",
        "state": "WA",
        "postal_code": "99205",
        "interest_note": "Two 60-lb washer-extractors",
    },
    {
        "lead_reference": "LI-2026-0006",
        "intake_channel": "WEBSITE_FORM",
        "received_at": "2026-07-20T13:10:00+00:00",
        "submitted_at": "2026-07-18T16:40:00-07:00",
        "external_reference": "WF-2026-0718-2144",
        "company_name": "Palouse Grill House",
        "contact_first_name": "Jordan",
        "contact_last_name": "Pike",
        "email": "jordan@palousegrill.com",
        "phone": "(509) 555-0166",
        "website": "palousegrill.com",
        "city": "Pullman",
        "state": "WA",
        "postal_code": "99163",
        "interest_note": "Flat-top and two-door refrigerator",
    },
    {
        "lead_reference": "LI-2026-0007",
        "intake_channel": "WEBSITE_FORM",
        "received_at": "2026-07-19T14:12:00+00:00",
        "submitted_at": "2026-07-19T07:05:00-07:00",
        "external_reference": "WF-2026-0719-3391",
        "company_name": "Riverbend Hospitality Group",
        "contact_first_name": "Dana",
        "contact_last_name": "Whitfield",
        "contact_title": "Director of Operations",
        "email": "Dana@RiverbendHospitality.com",
        "phone": "(509) 555-0142",
        "website": "https://www.riverbendhospitality.com/contact",
        "city": "Spokane",
        "state": "WA",
        "postal_code": "99201",
        "interest_note": "Replacing two ranges and a rack conveyor line",
    },
    {
        "lead_reference": "LI-2026-0008",
        "intake_channel": "WEBSITE_FORM",
        "received_at": "2026-07-19T14:20:00+00:00",
        "submitted_at": "2026-07-19T08:30:00-07:00",
        "external_reference": "WF-2026-0719-3392",
        "company_name": "Riverbend Hospitality Group LLC",
        "contact_first_name": "Alex",
        "contact_last_name": "Moreau",
        "contact_title": "Catering Director",
        "email": "alex.moreau@riverbendevents.com",
        "phone": "(509) 555-0177",
        "city": "Spokane",
        "state": "WA",
        "postal_code": "99201",
        "interest_note": "Catering kitchen equipment list",
    },
    {
        "lead_reference": "LI-2026-0009",
        "intake_channel": "WEBSITE_FORM",
        "received_at": "2026-07-20T13:15:00+00:00",
        "submitted_at": "2026-07-19T18:05:00-07:00",
        "external_reference": "WF-2026-0719-3405",
        "company_name": "Cedar Lodge Hotel",
        "contact_first_name": "Sam",
        "contact_last_name": "Ortega",
        "email": "sam@cedarlodgehotel.com",
        "website": "https://www.cedarlodgehotel.com",
        "city": "Coeur d'Alene",
        "state": "ID",
        "postal_code": "83814",
        "interest_note": "Breakfast buffet line",
    },
    {
        "lead_reference": "LI-2026-0010",
        "intake_channel": "WEBSITE_FORM",
        "received_at": "2026-07-20T13:20:00+00:00",
        "submitted_at": "2026-07-19T22:00:00-07:00",
        "external_reference": "WF-2026-0719-3500",
        "company_name": "Best SEO Rankers",
        "contact_first_name": "Kevin",
        "contact_last_name": "Doyle",
        "email": "kevin@bestseorankers.example",
        "phone": "(509) 555-0199",
        "website": "bestseorankers.example",
        "city": "Spokane",
        "state": "WA",
        "postal_code": "99202",
        "interest_note": "SEO services for your restaurant",
    },
]


def _fixture_leads() -> Dict[str, Lead]:
    leads: Dict[str, Lead] = {}
    for row in _FIXTURE_ROWS:
        lead = Lead(
            lead_reference=row["lead_reference"],
            intake_channel=row["intake_channel"],
            received_at=row["received_at"],
            submitted_at=row.get("submitted_at"),
            external_reference=row.get("external_reference"),
            company_name=row["company_name"],
            contact_first_name=row.get("contact_first_name"),
            contact_last_name=row["contact_last_name"],
            contact_title=row.get("contact_title"),
            email=row.get("email"),
            phone=row.get("phone"),
            website=row.get("website"),
            city=row.get("city"),
            state=row.get("state"),
            postal_code=row.get("postal_code"),
            interest_note=row.get("interest_note"),
        )
        lead.company_name_key = normalize_company(lead.company_name)
        lead.email_key = normalize_email(lead.email)
        lead.phone_key = normalize_phone(lead.phone)
        lead.domain_key = normalize_domain(lead.website)
        leads[lead.lead_reference] = lead
    return leads


def _fixture_events(leads: Dict[str, Lead]) -> Dict[str, IntakeEvent]:
    ordered = sorted(leads.values(), key=lambda item: (item.received_at, item.lead_reference))
    events: Dict[str, IntakeEvent] = {}
    for index, lead in enumerate(ordered, start=1):
        event_id = f"EV-2026-{index:05d}"
        events[event_id] = IntakeEvent(
            event_id=event_id,
            lead_reference=lead.lead_reference,
            event_type="INQUIRY_RECEIVED",
            occurred_at=lead.received_at,
            lineage_version_after=1,
            details=EventDetails(
                intake_channel=lead.intake_channel,
                external_reference=lead.external_reference,
            ),
        )
    return events


class MergeFill(BaseModel):
    """Which survivor fields and consent statements were carried from one consumed lead."""

    survivor_lead_reference: str
    source_lead_reference: str
    filled_values: Dict[str, str] = Field(default_factory=dict)
    carried_statement_ids: List[str] = Field(default_factory=list)
    survivor_own_source_campaign_code: Optional[str] = None
    survivor_own_original_source_campaign_code: Optional[str] = None


class MainModel(BaseModel):
    current_time: str = "2026-07-20T16:00:00+00:00"
    lead_seq: int = 10
    statement_seq: int = 0
    event_seq: int = 10
    leads: Dict[str, Lead] = Field(default_factory=_fixture_leads)
    consent_statements: Dict[str, ConsentStatement] = Field(default_factory=dict)
    intake_events: Dict[str, IntakeEvent] = Field(
        default_factory=lambda: _fixture_events(_fixture_leads())
    )
    merge_fills: List[MergeFill] = Field(default_factory=list)


DATABASE_SCHEMA = [
    VoidRecord,
    ConsentStatement,
    Lead,
    EventDetails,
    IntakeEvent,
    MergeFill,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/leads",
        "/consent_statements",
        "/intake_events",
        "/merge_fills",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/leads/*/lead_reference",
        "/consent_statements/*/statement_id",
        "/intake_events/*/event_id",
    ],
    "collections": {
        "/leads": {
            "key": "lead_reference",
            "counter": "/lead_seq",
            "counter_prefix": "LI-2026-",
        },
        "/consent_statements": {
            "key": "statement_id",
            "counter": "/statement_seq",
            "counter_prefix": "CS-2026-",
        },
        "/intake_events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "EV-2026-",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants that Seed and Advance must not break."""

    leads = after.get("leads") or {}
    statements = after.get("consent_statements") or {}
    events = after.get("intake_events") or {}

    for ref, lead in leads.items():
        state = lead.get("intake_state")
        merged_into = lead.get("merged_into_lead_reference")
        if state == "MERGED":
            if not merged_into:
                raise ValueError(
                    f"lead {ref}: intake_state MERGED requires merged_into_lead_reference "
                    f"naming the surviving lead; accepted: an existing UNPROCESSED or ACTIVE reference"
                )
            if merged_into == ref:
                raise ValueError(f"lead {ref}: a lead cannot be merged into itself")
            if merged_into not in leads:
                raise ValueError(
                    f"lead {ref}: merged_into_lead_reference {merged_into} names no existing lead"
                )
            target_state = leads[merged_into].get("intake_state")
            if target_state in ("MERGED", "VOID"):
                raise ValueError(
                    f"lead {ref}: merged_into_lead_reference {merged_into} is {target_state}; "
                    f"accepted: a survivor in UNPROCESSED or ACTIVE state"
                )
        elif merged_into:
            raise ValueError(
                f"lead {ref}: merged_into_lead_reference must be null when intake_state is {state}"
            )
        void = lead.get("void")
        if state == "VOID" and not void:
            raise ValueError(f"lead {ref}: intake_state VOID requires a void entry")
        if void and state != "VOID" and not void.get("restored_at"):
            raise ValueError(
                f"lead {ref}: a void entry without restored_at requires intake_state VOID, not {state}"
            )

    for sid, statement in statements.items():
        lead_ref = statement.get("lead_reference")
        if lead_ref not in leads:
            raise ValueError(f"consent statement {sid}: lead_reference {lead_ref} names no existing lead")
        lead = leads[lead_ref]
        channel = statement.get("channel")
        if channel == "EMAIL" and not lead.get("email"):
            raise ValueError(
                f"consent statement {sid}: lead {lead_ref} supplied no email, so EMAIL cannot carry a statement"
            )
        if channel == "PHONE" and not lead.get("phone"):
            raise ValueError(
                f"consent statement {sid}: lead {lead_ref} supplied no phone, so PHONE cannot carry a statement"
            )

    for eid, event in events.items():
        if event.get("lead_reference") not in leads:
            raise ValueError(
                f"intake event {eid}: lead_reference {event.get('lead_reference')} names no existing lead"
            )

    for eid, event in (before.get("intake_events") or {}).items():
        if events.get(eid) != event:
            raise ValueError(
                f"intake event {eid} is append-only; existing audit entries cannot be edited or removed"
            )


class LeadInbox:
    """The intake coordinator's inbox of record."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------

    def _now(self) -> datetime:
        parsed = parse_instant(self.config.current_time)
        if parsed is None:
            raise ValueError("current_time is not a valid ISO-8601 instant with offset")
        return parsed

    def _now_text(self) -> str:
        return format_instant(self._now())

    def _err(self, code: str, message: str, field: Optional[str] = None) -> dict:
        error: Dict[str, str] = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    def _text(self, value, field: str):
        if not isinstance(value, str):
            return None, self._err("VALIDATION_ERROR", f"{field} must be a string.", field)
        return value, None

    def _opt_text(self, value, field: str):
        if value is None:
            return None, None
        return self._text(value, field)

    def _next_lead_reference(self) -> str:
        taken = set(self.config.leads.keys())
        seq = self.config.lead_seq
        while True:
            seq += 1
            reference = f"LI-2026-{seq:04d}"
            if reference not in taken:
                self.config.lead_seq = seq
                return reference

    def _next_statement_id(self) -> str:
        taken = set(self.config.consent_statements.keys())
        seq = self.config.statement_seq
        while True:
            seq += 1
            statement_id = f"CS-2026-{seq:04d}"
            if statement_id not in taken:
                self.config.statement_seq = seq
                return statement_id

    def _next_event_id(self) -> str:
        taken = set(self.config.intake_events.keys())
        seq = self.config.event_seq
        while True:
            seq += 1
            event_id = f"EV-2026-{seq:05d}"
            if event_id not in taken:
                self.config.event_seq = seq
                return event_id

    def _append_event(
        self,
        lead_reference: str,
        event_type: str,
        lineage_version_after: int,
        details: Optional[EventDetails] = None,
    ) -> IntakeEvent:
        event = IntakeEvent(
            event_id=self._next_event_id(),
            lead_reference=lead_reference,
            event_type=event_type,
            occurred_at=self._now_text(),
            lineage_version_after=lineage_version_after,
            details=details or EventDetails(),
        )
        self.config.intake_events[event.event_id] = event
        return event

    def _lead(self, reference: str) -> Optional[Lead]:
        return self.config.leads.get(reference)

    def _supplied_channels(self, lead: Lead) -> List[str]:
        channels: List[str] = []
        if lead.email_key:
            channels.append("EMAIL")
        if lead.phone_key:
            channels.append("PHONE")
        return channels

    def _current_statement(self, lead_reference: str, channel: str) -> Optional[ConsentStatement]:
        for statement in self.config.consent_statements.values():
            if (
                statement.lead_reference == lead_reference
                and statement.channel == channel
                and statement.is_current
            ):
                return statement
        return None

    def _statements_for(self, lead_reference: str) -> List[ConsentStatement]:
        rows = [
            statement
            for statement in self.config.consent_statements.values()
            if statement.lead_reference == lead_reference
        ]
        rows.sort(key=lambda item: (item.recorded_at, item.statement_id))
        return rows

    def _record_statement(
        self,
        lead: Lead,
        channel: str,
        status: str,
        basis: str,
        scope: str,
        stated_at: str,
        carried_from: Optional[str] = None,
    ) -> ConsentStatement:
        previous = self._current_statement(lead.lead_reference, channel)
        statement = ConsentStatement(
            statement_id=self._next_statement_id(),
            lead_reference=lead.lead_reference,
            channel=channel,
            status=status,
            basis=basis,
            scope=scope,
            stated_at=stated_at,
            recorded_at=self._now_text(),
            supersedes_statement_id=previous.statement_id if previous else None,
            carried_from_lead_reference=carried_from,
            is_current=True,
        )
        if previous is not None:
            previous.is_current = False
            previous.superseded_by_statement_id = statement.statement_id
        self.config.consent_statements[statement.statement_id] = statement
        return statement

    def _merged_children(self, reference: str) -> List[str]:
        rows = [
            lead.lead_reference
            for lead in self.config.leads.values()
            if lead.merged_into_lead_reference == reference
        ]
        rows.sort()
        return rows

    def _intrinsic_attribution(self, lead: Lead) -> Tuple[Optional[str], Optional[str]]:
        """The lead's own (source, original) codes, before any merge overwrote them."""
        for fill in self.config.merge_fills:
            if fill.survivor_lead_reference == lead.lead_reference:
                return (
                    fill.survivor_own_source_campaign_code,
                    fill.survivor_own_original_source_campaign_code,
                )
        return lead.source_campaign_code, lead.original_source_campaign_code

    def _derive_attribution(self, reference: str) -> None:
        """Re-derive the merged set's attribution from each member's own codes."""
        lead = self._lead(reference)
        if lead is None:
            return
        own_source, own_original = self._intrinsic_attribution(lead)
        members: List[Tuple[Lead, Optional[str], Optional[str]]] = [
            (lead, own_source, own_original)
        ]
        for item in self.config.leads.values():
            if item.merged_into_lead_reference == reference:
                members.append(
                    (item, item.source_campaign_code, item.original_source_campaign_code)
                )
        coded = [row for row in members if row[1]]

        def sort_key(row: Tuple[Lead, Optional[str], Optional[str]]):
            instant = parse_instant(row[0].received_at)
            return (instant.timestamp() if instant else 0.0, row[0].lead_reference)

        if not coded:
            lead.source_campaign_code = own_source
            lead.original_source_campaign_code = own_original
            return
        coded.sort(key=sort_key)
        earliest = coded[0]
        latest = coded[-1]
        lead.original_source_campaign_code = earliest[2] or earliest[1]
        lead.source_campaign_code = latest[1]

    def _recompute_keys(self, lead: Lead) -> None:
        lead.company_name_key = normalize_company(lead.company_name)
        lead.email_key = normalize_email(lead.email)
        lead.phone_key = normalize_phone(lead.phone)
        lead.domain_key = normalize_domain(lead.website)

    def _serialize_statement(self, statement: ConsentStatement) -> dict:
        return {
            "statement_id": statement.statement_id,
            "lead_reference": statement.lead_reference,
            "channel": statement.channel,
            "status": statement.status,
            "basis": statement.basis,
            "scope": statement.scope,
            "stated_at": statement.stated_at,
            "recorded_at": statement.recorded_at,
            "supersedes_statement_id": statement.supersedes_statement_id,
            "superseded_by_statement_id": statement.superseded_by_statement_id,
            "carried_from_lead_reference": statement.carried_from_lead_reference,
            "is_current": statement.is_current,
        }

    def _current_consent(self, lead: Lead) -> List[dict]:
        rows: List[dict] = []
        for channel in self._supplied_channels(lead):
            statement = self._current_statement(lead.lead_reference, channel)
            if statement is None:
                rows.append(
                    {
                        "channel": channel,
                        "status": "NOT_STATED",
                        "statement_id": None,
                        "basis": None,
                        "scope": None,
                        "stated_at": None,
                    }
                )
            else:
                rows.append(
                    {
                        "channel": channel,
                        "status": statement.status,
                        "statement_id": statement.statement_id,
                        "basis": statement.basis,
                        "scope": statement.scope,
                        "stated_at": statement.stated_at,
                    }
                )
        return rows

    def _serialize_event(self, event: IntakeEvent) -> dict:
        return {
            "event_id": event.event_id,
            "lead_reference": event.lead_reference,
            "event_type": event.event_type,
            "occurred_at": event.occurred_at,
            "lineage_version_after": event.lineage_version_after,
            "details": event.details.model_dump(),
        }

    def _lineage_events(self, reference: str) -> List[IntakeEvent]:
        rows = [
            event
            for event in self.config.intake_events.values()
            if event.lead_reference == reference
            and event.event_type in ("LEADS_MERGED", "LEAD_SPLIT")
        ]
        rows.sort(key=lambda item: (item.occurred_at, item.event_id))
        return rows

    def _serialize_lead(self, lead: Lead) -> dict:
        return {
            "lead_reference": lead.lead_reference,
            "intake_channel": lead.intake_channel,
            "intake_state": lead.intake_state,
            "state_before_merge": lead.state_before_merge,
            "merged_into_lead_reference": lead.merged_into_lead_reference,
            "source_campaign_code": lead.source_campaign_code,
            "original_source_campaign_code": lead.original_source_campaign_code,
            "received_at": lead.received_at,
            "submitted_at": lead.submitted_at,
            "external_reference": lead.external_reference,
            "company_name": lead.company_name,
            "company_name_key": lead.company_name_key,
            "contact_first_name": lead.contact_first_name,
            "contact_last_name": lead.contact_last_name,
            "contact_title": lead.contact_title,
            "email": lead.email,
            "email_key": lead.email_key,
            "phone": lead.phone,
            "phone_key": lead.phone_key,
            "website": lead.website,
            "domain_key": lead.domain_key,
            "city": lead.city,
            "state": lead.state,
            "postal_code": lead.postal_code,
            "interest_note": lead.interest_note,
            "current_consent": self._current_consent(lead),
            "consent_history": [
                self._serialize_statement(statement)
                for statement in self._statements_for(lead.lead_reference)
            ],
            "merge_lineage": [
                self._serialize_event(event) for event in self._lineage_events(lead.lead_reference)
            ],
            "merged_children": self._merged_children(lead.lead_reference),
            "void": lead.void.model_dump() if lead.void else None,
            "lineage_version": lead.lineage_version,
        }

    def _summary(self, lead: Lead) -> dict:
        contact_name = " ".join(
            part for part in (lead.contact_first_name, lead.contact_last_name) if part
        )
        return {
            "lead_reference": lead.lead_reference,
            "intake_channel": lead.intake_channel,
            "intake_state": lead.intake_state,
            "source_campaign_code": lead.source_campaign_code,
            "company_name": lead.company_name,
            "contact_name": contact_name or lead.contact_last_name,
            "email": lead.email,
            "phone": lead.phone,
            "received_at": lead.received_at,
            "lineage_version": lead.lineage_version,
        }

    def _key_match(self, lead: Lead, value: str) -> bool:
        email_key = normalize_email(value)
        phone_key = normalize_phone(value)
        domain_key = normalize_domain(value)
        company_key = normalize_company(value)
        if email_key and lead.email_key == email_key:
            return True
        if phone_key and lead.phone_key == phone_key:
            return True
        if domain_key and lead.domain_key == domain_key:
            return True
        if company_key and lead.company_name_key == company_key:
            return True
        return False

    def _commit(self, snapshot: dict) -> Optional[dict]:
        try:
            self.config = MainModel(**self.config.model_dump())
        except Exception as exc:  # noqa: BLE001 - refusal path
            self.config = MainModel(**snapshot)
            return self._err(
                "VALIDATION_ERROR", f"The resulting intake record would be invalid: {exc}"
            )
        return None

    # ------------------------------------------------------------------
    # reads
    # ------------------------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Return every closed catalog a write must cite.

        Returns:
            dict: intake_channels, source_campaign_codes (with informational valid_from/valid_to
            windows that never block attribution), merge/split/void/restore/correction reason codes
            each with requires_note, attribution_basis_codes, consent channels/statuses/bases/scopes,
            match_keys confidence bands and merge_batch_limit.
        """
        return {
            "intake_channels": list(INTAKE_CHANNELS),
            "source_campaign_codes": [
                dict(SOURCE_CAMPAIGN_CODES[code]) for code in SOURCE_CAMPAIGN_CODES
            ],
            "merge_reason_codes": [
                {"code": code, "requires_note": note}
                for code, note in MERGE_REASON_CODES.items()
            ],
            "split_reason_codes": [
                {"code": code, "requires_note": note}
                for code, note in SPLIT_REASON_CODES.items()
            ],
            "void_reason_codes": [
                {"code": code, "requires_note": note}
                for code, note in VOID_REASON_CODES.items()
            ],
            "restore_reason_codes": [
                {"code": code, "requires_note": note}
                for code, note in RESTORE_REASON_CODES.items()
            ],
            "correction_reason_codes": [
                {"code": code, "requires_note": note}
                for code, note in CORRECTION_REASON_CODES.items()
            ],
            "attribution_basis_codes": list(ATTRIBUTION_BASIS_CODES),
            "consent": {
                "channels": list(CONSENT_CHANNELS),
                "statuses": list(CONSENT_STATUSES),
                "bases": list(CONSENT_BASES),
                "scopes": list(CONSENT_SCOPES),
            },
            "match_keys": [dict(row) for row in MATCH_KEYS],
            "merge_batch_limit": MERGE_BATCH_LIMIT,
        }

    @tool
    def list_leads(
        self,
        intake_state: Optional[List[str]] = None,
        intake_channel: Optional[str] = None,
        source_campaign_code: Optional[str] = None,
        received_from: Optional[str] = None,
        received_to: Optional[str] = None,
        key_value: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """List intake records, filterable by state, channel, attribution, receipt window or key.

        Args:
            intake_state: One or more of UNPROCESSED, ACTIVE, MERGED, VOID; omit for all states.
            intake_channel: WEBSITE_FORM or EXPO_BADGE_SCAN; omit for both.
            source_campaign_code: Current attribution code; leads with no code are excluded.
            received_from: Inclusive lower bound on received_at, ISO-8601 with offset.
            received_to: Inclusive upper bound on received_at, ISO-8601 with offset.
            key_value: Email, phone, website host or company name matched against normalized keys.
            page: 1-based page number.
            page_size: Rows per page, default 50, maximum 200.

        Returns:
            dict: leads (summary rows with lead_reference, intake_state, channel, attribution,
            company, contact, email, phone, received_at, lineage_version), page, page_size, total.
        """
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            return self._err("VALIDATION_ERROR", "page must be an integer of at least 1.", "page")
        if isinstance(page_size, bool) or not isinstance(page_size, int) or not (1 <= page_size <= 200):
            return self._err(
                "VALIDATION_ERROR", "page_size must be an integer between 1 and 200.", "page_size"
            )

        states: Optional[List[str]] = None
        if intake_state is not None:
            if not isinstance(intake_state, list) or not intake_state:
                return self._err(
                    "VALIDATION_ERROR", "intake_state must be a non-empty list of state codes.", "intake_state"
                )
            states = []
            for item in intake_state:
                if not isinstance(item, str) or item not in (
                    "UNPROCESSED",
                    "ACTIVE",
                    "MERGED",
                    "VOID",
                ):
                    return self._err(
                        "VALIDATION_ERROR",
                        f"intake_state {item!r} is not one of UNPROCESSED, ACTIVE, MERGED, VOID.",
                        "intake_state",
                    )
                states.append(item)

        if intake_channel is not None:
            if not isinstance(intake_channel, str) or intake_channel not in INTAKE_CHANNELS:
                return self._err(
                    "VALIDATION_ERROR",
                    f"intake_channel {intake_channel!r} is not one of {', '.join(INTAKE_CHANNELS)}.",
                    "intake_channel",
                )
        if source_campaign_code is not None:
            if (
                not isinstance(source_campaign_code, str)
                or source_campaign_code not in SOURCE_CAMPAIGN_CODES
            ):
                return self._err(
                    "UNKNOWN_CODE",
                    f"source_campaign_code {source_campaign_code!r} is not in the reference catalog.",
                    "source_campaign_code",
                )

        lower = None
        if received_from is not None:
            if not isinstance(received_from, str) or parse_instant(received_from) is None:
                return self._err(
                    "INVALID_INSTANT",
                    "received_from must be an ISO-8601 instant with offset, e.g. 2026-07-18T00:00:00-07:00.",
                    "received_from",
                )
            lower = parse_instant(received_from)
        upper = None
        if received_to is not None:
            if not isinstance(received_to, str) or parse_instant(received_to) is None:
                return self._err(
                    "INVALID_INSTANT",
                    "received_to must be an ISO-8601 instant with offset.",
                    "received_to",
                )
            upper = parse_instant(received_to)

        if key_value is not None and not isinstance(key_value, str):
            return self._err("VALIDATION_ERROR", "key_value must be a string.", "key_value")

        rows = list(self.config.leads.values())
        if states is not None:
            rows = [lead for lead in rows if lead.intake_state in states]
        if intake_channel is not None:
            rows = [lead for lead in rows if lead.intake_channel == intake_channel]
        if source_campaign_code is not None:
            rows = [lead for lead in rows if lead.source_campaign_code == source_campaign_code]
        if lower is not None or upper is not None:
            kept = []
            for lead in rows:
                instant = parse_instant(lead.received_at)
                if instant is None:
                    continue
                if lower is not None and instant < lower:
                    continue
                if upper is not None and instant > upper:
                    continue
                kept.append(lead)
            rows = kept
        if key_value is not None and key_value.strip():
            rows = [lead for lead in rows if self._key_match(lead, key_value)]

        rows.sort(key=lambda lead: (parse_instant(lead.received_at) or self._now(), lead.lead_reference))
        total = len(rows)
        start = (page - 1) * page_size
        window = rows[start : start + page_size]
        return {
            "leads": [self._summary(lead) for lead in window],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    @tool
    def get_lead(self, lead_reference: str) -> dict:
        """Read one intake record in any state, including MERGED and VOID records.

        Args:
            lead_reference: Lead reference such as LI-2026-0007, from list_leads,
                find_duplicate_candidates, merge_leads or a downstream handoff.

        Returns:
            dict: as-submitted values with normalized keys, both timestamps, intake_state and
            merged_into_lead_reference, attribution, current_consent (one entry per supplied
            channel), consent_history, merge_lineage, merged_children, void details and
            lineage_version.
        """
        if not isinstance(lead_reference, str):
            return self._err("VALIDATION_ERROR", "lead_reference must be a string.", "lead_reference")
        lead = self._lead(lead_reference)
        if lead is None:
            return self._err(
                "UNKNOWN_REFERENCE",
                f"No lead with reference {lead_reference}.",
                "lead_reference",
            )
        return self._serialize_lead(lead)

    @tool
    def list_intake_events(
        self,
        lead_reference: Optional[str] = None,
        event_type: Optional[List[str]] = None,
        occurred_from: Optional[str] = None,
        occurred_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """Read the append-only intake audit trail for merges, splits, corrections and voids.

        Args:
            lead_reference: Restrict to events on this lead; omit for the whole inbox.
            event_type: One or more of INQUIRY_RECEIVED, INQUIRY_CORRECTED, LEADS_MERGED,
                LEAD_SPLIT, INQUIRY_VOIDED, INQUIRY_RESTORED, SOURCE_CAMPAIGN_RECORDED,
                CONSENT_RECORDED, INTAKE_CONFIRMED.
            occurred_from: Inclusive lower bound on occurred_at, ISO-8601 with offset.
            occurred_to: Inclusive upper bound on occurred_at, ISO-8601 with offset.
            page: 1-based page number.
            page_size: Rows per page, default 50, maximum 200.

        Returns:
            dict: events ordered by occurred_at then event_id, each with event_id,
            lead_reference, event_type, occurred_at, lineage_version_after and details; plus
            page, page_size and total.
        """
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            return self._err("VALIDATION_ERROR", "page must be an integer of at least 1.", "page")
        if isinstance(page_size, bool) or not isinstance(page_size, int) or not (1 <= page_size <= 200):
            return self._err(
                "VALIDATION_ERROR", "page_size must be an integer between 1 and 200.", "page_size"
            )
        if lead_reference is not None:
            if not isinstance(lead_reference, str):
                return self._err(
                    "VALIDATION_ERROR", "lead_reference must be a string.", "lead_reference"
                )
            if self._lead(lead_reference) is None:
                return self._err(
                    "UNKNOWN_REFERENCE",
                    f"No lead with reference {lead_reference}.",
                    "lead_reference",
                )

        types: Optional[List[str]] = None
        if event_type is not None:
            if not isinstance(event_type, list) or not event_type:
                return self._err(
                    "VALIDATION_ERROR", "event_type must be a non-empty list of event codes.", "event_type"
                )
            types = []
            for item in event_type:
                if not isinstance(item, str) or item not in EVENT_TYPES:
                    return self._err(
                        "VALIDATION_ERROR",
                        f"event_type {item!r} is not a recognised intake event type.",
                        "event_type",
                    )
                types.append(item)

        lower = None
        if occurred_from is not None:
            if not isinstance(occurred_from, str) or parse_instant(occurred_from) is None:
                return self._err(
                    "INVALID_INSTANT",
                    "occurred_from must be an ISO-8601 instant with offset.",
                    "occurred_from",
                )
            lower = parse_instant(occurred_from)
        upper = None
        if occurred_to is not None:
            if not isinstance(occurred_to, str) or parse_instant(occurred_to) is None:
                return self._err(
                    "INVALID_INSTANT",
                    "occurred_to must be an ISO-8601 instant with offset.",
                    "occurred_to",
                )
            upper = parse_instant(occurred_to)

        rows = list(self.config.intake_events.values())
        if lead_reference is not None:
            rows = [event for event in rows if event.lead_reference == lead_reference]
        if types is not None:
            rows = [event for event in rows if event.event_type in types]
        if lower is not None or upper is not None:
            kept = []
            for event in rows:
                instant = parse_instant(event.occurred_at)
                if instant is None:
                    continue
                if lower is not None and instant < lower:
                    continue
                if upper is not None and instant > upper:
                    continue
                kept.append(event)
            rows = kept

        rows.sort(key=lambda event: (parse_instant(event.occurred_at) or self._now(), event.event_id))
        total = len(rows)
        start = (page - 1) * page_size
        window = rows[start : start + page_size]
        return {
            "events": [self._serialize_event(event) for event in window],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    # ------------------------------------------------------------------
    # intake writes
    # ------------------------------------------------------------------

    def _external_reference_owner(self, external_reference: str) -> Optional[str]:
        for lead in self.config.leads.values():
            if (lead.external_reference or "") == external_reference:
                return lead.lead_reference
        return None

    @tool
    def record_inquiry(
        self,
        intake_channel: str,
        company_name: str,
        contact_last_name: str,
        contact_first_name: Optional[str] = None,
        contact_title: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        website: Optional[str] = None,
        city: Optional[str] = None,
        state: Optional[str] = None,
        postal_code: Optional[str] = None,
        interest_note: Optional[str] = None,
        external_reference: Optional[str] = None,
        received_at: Optional[str] = None,
        submitted_at: Optional[str] = None,
        source_campaign_code: Optional[str] = None,
        consent_statements: Optional[List[Dict[str, str]]] = None,
    ) -> dict:
        """Receive one website-form or expo badge-scan submission as a new UNPROCESSED lead.

        Args:
            intake_channel: WEBSITE_FORM or EXPO_BADGE_SCAN.
            company_name: Company name exactly as submitted.
            contact_last_name: Contact family name as submitted.
            contact_first_name: Contact given name as submitted.
            contact_title: Contact job title as submitted.
            email: Email as submitted; required unless a phone is supplied.
            phone: Phone in any common US format; required unless an email is supplied.
            website: Website as submitted; scheme and path are allowed and stripped from the key.
            city: Submitted city.
            state: Submitted state or province code, e.g. WA.
            postal_code: Submitted postal code.
            interest_note: What the contact is interested in.
            external_reference: Source form submission id or badge/scan id; required for
                EXPO_BADGE_SCAN and refused when already stored on another lead.
            received_at: Office ingestion instant, ISO-8601 with offset; defaults to the current
                instant, may be backdated, never in the future.
            submitted_at: Instant the source claims the contact submitted, ISO-8601 with offset;
                must not be later than received_at, and for a badge scan must fall on 14 or 15
                July 2026 local.
            source_campaign_code: EXPO-IHE-2026, WEB-2026Q3-GENERAL or WEB-2026Q3-DEMO; also
                sets original_source_campaign_code.
            consent_statements: Optional list of objects with channel (EMAIL or PHONE), status
                (GRANTED, DECLINED or NOT_STATED), basis (WEB_FORM_CHECKBOX,
                EXPO_BADGE_CONSENT_NOTICE, VERBAL_AT_BOOTH or CONTACT_WITHDRAWAL), scope
                (EVENT_FOLLOW_UP or GENERAL) and optional stated_at (ISO-8601 with offset,
                defaulting to received_at).

        Returns:
            dict: the created record as get_lead returns it, including lead_reference, normalized
            keys, current_consent and lineage_version 1; or an error object on refusal.
        """
        if not isinstance(intake_channel, str) or intake_channel not in INTAKE_CHANNELS:
            return self._err(
                "VALIDATION_ERROR",
                f"intake_channel {intake_channel!r} is not one of {', '.join(INTAKE_CHANNELS)}.",
                "intake_channel",
            )
        if not isinstance(company_name, str) or not company_name.strip():
            return self._err("VALIDATION_ERROR", "company_name must be a non-blank string.", "company_name")
        if not isinstance(contact_last_name, str) or not contact_last_name.strip():
            return self._err(
                "VALIDATION_ERROR", "contact_last_name must be a non-blank string.", "contact_last_name"
            )

        optional_fields = {
            "contact_first_name": contact_first_name,
            "contact_title": contact_title,
            "email": email,
            "phone": phone,
            "website": website,
            "city": city,
            "state": state,
            "postal_code": postal_code,
            "interest_note": interest_note,
            "external_reference": external_reference,
        }
        for field_name, value in optional_fields.items():
            if value is not None and not isinstance(value, str):
                return self._err("VALIDATION_ERROR", f"{field_name} must be a string.", field_name)

        email_key = normalize_email(email)
        phone_key = normalize_phone(phone)
        if not email_key and not phone_key:
            return self._err(
                "MISSING_CONTACT_CHANNEL",
                "An inquiry needs at least one contact channel: supply an email or a phone.",
                "email",
            )

        if intake_channel == "EXPO_BADGE_SCAN" and not (external_reference or "").strip():
            return self._err(
                "MISSING_EXTERNAL_REFERENCE",
                "An EXPO_BADGE_SCAN inquiry needs the badge/scan reference from the source system.",
                "external_reference",
            )
        if external_reference is not None and external_reference.strip():
            duplicate_owner = self._external_reference_owner(external_reference.strip())
            if duplicate_owner is not None:
                return self._err(
                    "DUPLICATE_EXTERNAL_REFERENCE",
                    f"external_reference {external_reference.strip()} is already stored on lead "
                    f"{duplicate_owner}; the same source submission cannot be imported twice.",
                    "external_reference",
                )

        now = self._now()
        if received_at is None:
            received = now
        else:
            received = parse_instant(received_at) if isinstance(received_at, str) else None
            if received is None:
                return self._err(
                    "INVALID_INSTANT",
                    "received_at must be an ISO-8601 instant with offset, e.g. 2026-07-19T14:12:00+00:00.",
                    "received_at",
                )
            if received > now:
                return self._err(
                    "FUTURE_RECEIVED_AT",
                    f"received_at {received_at} is later than the current instant {self._now_text()}.",
                    "received_at",
                )

        submitted = None
        if submitted_at is not None:
            submitted = parse_instant(submitted_at) if isinstance(submitted_at, str) else None
            if submitted is None:
                return self._err(
                    "INVALID_INSTANT",
                    "submitted_at must be an ISO-8601 instant with offset.",
                    "submitted_at",
                )
            if submitted > received:
                return self._err(
                    "SUBMITTED_AFTER_RECEIVED",
                    f"submitted_at {submitted_at} is later than received_at {format_instant(received)}.",
                    "submitted_at",
                )
            if intake_channel == "EXPO_BADGE_SCAN":
                local_day = local_date(submitted)
                if local_day not in ("2026-07-14", "2026-07-15"):
                    return self._err(
                        "BADGE_SCAN_OUTSIDE_EVENT",
                        f"An EXPO_BADGE_SCAN submitted_at must fall on 2026-07-14 or 2026-07-15 local; "
                        f"{submitted_at} is {local_day} in America/Los_Angeles.",
                        "submitted_at",
                    )

        if source_campaign_code is not None:
            if (
                not isinstance(source_campaign_code, str)
                or source_campaign_code not in SOURCE_CAMPAIGN_CODES
            ):
                return self._err(
                    "UNKNOWN_CODE",
                    f"source_campaign_code {source_campaign_code!r} is not in the reference catalog.",
                    "source_campaign_code",
                )

        parsed_statements: List[dict] = []
        if consent_statements is not None:
            if not isinstance(consent_statements, list):
                return self._err(
                    "VALIDATION_ERROR", "consent_statements must be a list of statement objects.",
                    "consent_statements",
                )
            for index, item in enumerate(consent_statements):
                if not isinstance(item, dict):
                    return self._err(
                        "VALIDATION_ERROR",
                        f"consent_statements[{index}] must be an object.",
                        "consent_statements",
                    )
                for required_key in ("channel", "status", "basis", "scope"):
                    value = item.get(required_key)
                    if not isinstance(value, str) or not value:
                        return self._err(
                            "VALIDATION_ERROR",
                            f"consent_statements[{index}].{required_key} is required.",
                            "consent_statements",
                        )
                channel = item["channel"]
                if channel not in CONSENT_CHANNELS:
                    return self._err(
                        "UNKNOWN_CODE",
                        f"consent_statements[{index}].channel {channel!r} is not one of "
                        f"{', '.join(CONSENT_CHANNELS)}.",
                        "consent_statements",
                    )
                if channel == "EMAIL" and not email_key:
                    return self._err(
                        "CHANNEL_NOT_SUPPLIED",
                        "An EMAIL consent statement needs an email on the inquiry.",
                        "consent_statements",
                    )
                if channel == "PHONE" and not phone_key:
                    return self._err(
                        "CHANNEL_NOT_SUPPLIED",
                        "A PHONE consent statement needs a phone on the inquiry.",
                        "consent_statements",
                    )
                if item["status"] not in CONSENT_STATUSES:
                    return self._err(
                        "UNKNOWN_CODE",
                        f"consent_statements[{index}].status {item['status']!r} is not one of "
                        f"{', '.join(CONSENT_STATUSES)}.",
                        "consent_statements",
                    )
                if item["basis"] not in CONSENT_BASES:
                    return self._err(
                        "UNKNOWN_CODE",
                        f"consent_statements[{index}].basis {item['basis']!r} is not one of "
                        f"{', '.join(CONSENT_BASES)}.",
                        "consent_statements",
                    )
                if item["scope"] not in CONSENT_SCOPES:
                    return self._err(
                        "UNKNOWN_CODE",
                        f"consent_statements[{index}].scope {item['scope']!r} is not one of "
                        f"{', '.join(CONSENT_SCOPES)}.",
                        "consent_statements",
                    )
                stated_text = item.get("stated_at")
                if stated_text is None:
                    stated = received
                else:
                    stated = parse_instant(stated_text) if isinstance(stated_text, str) else None
                    if stated is None:
                        return self._err(
                            "INVALID_INSTANT",
                            f"consent_statements[{index}].stated_at must be an ISO-8601 instant with offset.",
                            "consent_statements",
                        )
                    if stated > now:
                        return self._err(
                            "FUTURE_STATED_AT",
                            f"consent_statements[{index}].stated_at {stated_text} is later than the "
                            f"current instant {self._now_text()}.",
                            "consent_statements",
                        )
                parsed_statements.append(
                    {
                        "channel": channel,
                        "status": item["status"],
                        "basis": item["basis"],
                        "scope": item["scope"],
                        "stated_at": stated,
                    }
                )

        snapshot = self.config.model_dump()
        reference = self._next_lead_reference()
        lead = Lead(
            lead_reference=reference,
            intake_channel=intake_channel,
            source_campaign_code=source_campaign_code,
            original_source_campaign_code=source_campaign_code,
            received_at=format_instant(received),
            submitted_at=format_instant(submitted) if submitted is not None else None,
            external_reference=(external_reference or None),
            company_name=company_name,
            contact_first_name=contact_first_name,
            contact_last_name=contact_last_name,
            contact_title=contact_title,
            email=email,
            phone=phone,
            website=website,
            city=city,
            state=state,
            postal_code=postal_code,
            interest_note=interest_note,
            intake_state="UNPROCESSED",
            lineage_version=1,
        )
        self._recompute_keys(lead)
        self.config.leads[reference] = lead
        for statement in parsed_statements:
            self._record_statement(
                lead,
                statement["channel"],
                statement["status"],
                statement["basis"],
                statement["scope"],
                format_instant(statement["stated_at"]),
            )
        self._append_event(
            reference,
            "INQUIRY_RECEIVED",
            1,
            EventDetails(
                intake_channel=intake_channel,
                external_reference=lead.external_reference,
                source_campaign_code=source_campaign_code,
            ),
        )
        failure = self._commit(snapshot)
        if failure is not None:
            return failure
        return self._serialize_lead(self.config.leads[reference])

    @tool
    def correct_inquiry(
        self,
        lead_reference: str,
        correction_reason_code: str,
        note: Optional[str] = None,
        company_name: Optional[str] = None,
        contact_first_name: Optional[str] = None,
        contact_last_name: Optional[str] = None,
        contact_title: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        website: Optional[str] = None,
        city: Optional[str] = None,
        state: Optional[str] = None,
        postal_code: Optional[str] = None,
        interest_note: Optional[str] = None,
        received_at: Optional[str] = None,
        submitted_at: Optional[str] = None,
    ) -> dict:
        """Correct mistaken as-submitted data on a live intake record and re-normalize its keys.

        Args:
            lead_reference: Reference of the UNPROCESSED or ACTIVE lead to correct.
            correction_reason_code: MISKEYED_CONTACT_DATA, MISKEYED_COMPANY_NAME,
                WRONG_RECEIVED_AT, WRONG_SUBMITTED_AT, WRONG_LOCATION, WRONG_INTEREST_NOTE or
                OTHER_WITH_NOTE.
            note: What was wrong and what it was corrected to; required when the reason code
                requires a note.
            company_name: Corrected company name as submitted.
            contact_first_name: Corrected contact given name.
            contact_last_name: Corrected contact family name.
            contact_title: Corrected contact title.
            email: Corrected email; the email key is recomputed from it.
            phone: Corrected phone in any common US format; the phone key is recomputed.
            website: Corrected website; the domain key is recomputed from its host.
            city: Corrected city.
            state: Corrected state or province code.
            postal_code: Corrected postal code.
            interest_note: Corrected interest note.
            received_at: Corrected office receipt instant, ISO-8601 with offset, not later than
                the current instant.
            submitted_at: Corrected claimed submission instant, ISO-8601 with offset, not later
                than the resulting received_at.

        Returns:
            dict: the corrected record as get_lead returns it, with recomputed keys and the
            incremented lineage_version; or an error object on refusal.
        """
        if not isinstance(lead_reference, str):
            return self._err("VALIDATION_ERROR", "lead_reference must be a string.", "lead_reference")
        lead = self._lead(lead_reference)
        if lead is None:
            return self._err(
                "UNKNOWN_REFERENCE", f"No lead with reference {lead_reference}.", "lead_reference"
            )
        if lead.intake_state == "MERGED":
            return self._err(
                "RECORD_NOT_CORRECTABLE",
                f"Lead {lead_reference} is MERGED into {lead.merged_into_lead_reference}; split it "
                f"before correcting.",
                "lead_reference",
            )
        if lead.intake_state == "VOID":
            return self._err(
                "RECORD_NOT_CORRECTABLE",
                f"Lead {lead_reference} is VOID; restore it before correcting.",
                "lead_reference",
            )
        if (
            not isinstance(correction_reason_code, str)
            or correction_reason_code not in CORRECTION_REASON_CODES
        ):
            return self._err(
                "UNKNOWN_CODE",
                f"correction_reason_code {correction_reason_code!r} is not in the reference catalog.",
                "correction_reason_code",
            )
        if note is not None and not isinstance(note, str):
            return self._err("VALIDATION_ERROR", "note must be a string.", "note")
        if CORRECTION_REASON_CODES[correction_reason_code] and not (note or "").strip():
            return self._err(
                "NOTE_REQUIRED",
                f"correction_reason_code {correction_reason_code} requires a note explaining the fix.",
                "note",
            )

        supplied = {
            "company_name": company_name,
            "contact_first_name": contact_first_name,
            "contact_last_name": contact_last_name,
            "contact_title": contact_title,
            "email": email,
            "phone": phone,
            "website": website,
            "city": city,
            "state": state,
            "postal_code": postal_code,
            "interest_note": interest_note,
            "received_at": received_at,
            "submitted_at": submitted_at,
        }
        changed = [name for name, value in supplied.items() if value is not None]
        if not changed:
            return self._err(
                "NO_CHANGES",
                "Supply at least one corrected field value.",
                "lead_reference",
            )
        for name in changed:
            if not isinstance(supplied[name], str):
                return self._err("VALIDATION_ERROR", f"{name} must be a string.", name)
        if "company_name" in changed and not supplied["company_name"].strip():
            return self._err("VALIDATION_ERROR", "company_name must be a non-blank string.", "company_name")
        if "contact_last_name" in changed and not supplied["contact_last_name"].strip():
            return self._err(
                "VALIDATION_ERROR", "contact_last_name must be a non-blank string.", "contact_last_name"
            )

        now = self._now()
        new_received_text = lead.received_at
        if "received_at" in changed:
            parsed_received = parse_instant(supplied["received_at"])
            if parsed_received is None:
                return self._err(
                    "INVALID_INSTANT",
                    "received_at must be an ISO-8601 instant with offset.",
                    "received_at",
                )
            if parsed_received > now:
                return self._err(
                    "FUTURE_RECEIVED_AT",
                    f"received_at {supplied['received_at']} is later than the current instant "
                    f"{self._now_text()}.",
                    "received_at",
                )
            new_received_text = format_instant(parsed_received)

        resulting_email = supplied["email"] if "email" in changed else lead.email
        resulting_phone = supplied["phone"] if "phone" in changed else lead.phone
        if not normalize_email(resulting_email) and not normalize_phone(resulting_phone):
            return self._err(
                "MISSING_CONTACT_CHANNEL",
                "The corrected record would have no contact channel; keep at least an email or a phone.",
                "email",
            )

        new_submitted_text = lead.submitted_at
        if "submitted_at" in changed:
            if supplied["submitted_at"].strip() == "":
                new_submitted_text = None
            else:
                parsed_submitted = parse_instant(supplied["submitted_at"])
                if parsed_submitted is None:
                    return self._err(
                        "INVALID_INSTANT",
                        "submitted_at must be an ISO-8601 instant with offset.",
                        "submitted_at",
                    )
                new_submitted_text = format_instant(parsed_submitted)

        if new_submitted_text is not None:
            parsed_submitted = parse_instant(new_submitted_text)
            parsed_received = parse_instant(new_received_text)
            if parsed_submitted is not None and parsed_received is not None and parsed_submitted > parsed_received:
                return self._err(
                    "SUBMITTED_AFTER_RECEIVED",
                    f"submitted_at {new_submitted_text} is later than received_at {new_received_text}.",
                    "submitted_at",
                )

        snapshot = self.config.model_dump()
        changes: List[str] = []
        for name in changed:
            if name == "received_at":
                prior, new_value = lead.received_at, new_received_text
            elif name == "submitted_at":
                prior, new_value = lead.submitted_at, new_submitted_text
            else:
                prior, new_value = getattr(lead, name), supplied[name]
            if prior == new_value:
                continue
            changes.append(f"{name}: {prior!r} -> {new_value!r}")
            if name == "received_at":
                lead.received_at = new_received_text
            elif name == "submitted_at":
                lead.submitted_at = new_submitted_text
            else:
                setattr(lead, name, new_value)

        if not changes:
            self.config = MainModel(**snapshot)
            return self._err(
                "NO_CHANGES",
                "The supplied values match the stored record; nothing was corrected.",
                "lead_reference",
            )

        self._recompute_keys(lead)
        lead.lineage_version += 1
        self._append_event(
            lead.lead_reference,
            "INQUIRY_CORRECTED",
            lead.lineage_version,
            EventDetails(
                reason_code=correction_reason_code,
                note=note,
                changed_fields=[item.split(":", 1)[0] for item in changes],
                changes=changes,
            ),
        )
        failure = self._commit(snapshot)
        if failure is not None:
            return failure
        return self._serialize_lead(self.config.leads[lead_reference])

    @tool
    def find_duplicate_candidates(
        self,
        lead_reference: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        website: Optional[str] = None,
        company_name: Optional[str] = None,
    ) -> dict:
        """Surface other live intake records sharing a normalized key with a lead or given values.

        Args:
            lead_reference: Subject lead whose stored normalized keys are matched; alternative to
                supplying explicit values. MERGED and VOID subjects are allowed.
            email: Explicit email to match, normalized before comparison.
            phone: Explicit phone to match, normalized to +1 NANP before comparison.
            website: Explicit website to match by host only.
            company_name: Explicit company name to match on its normalized key.

        Returns:
            dict: subject keys plus candidates ranked by match_confidence, each with
            candidate_lead_reference, intake_channel, intake_state, matched_keys (key_type,
            submitted_value, existing_value, match_type), match_confidence and merge_eligible;
            or an error object on refusal.
        """
        if email is not None and not isinstance(email, str):
            return self._err("VALIDATION_ERROR", "email must be a string.", "email")
        if phone is not None and not isinstance(phone, str):
            return self._err("VALIDATION_ERROR", "phone must be a string.", "phone")
        if website is not None and not isinstance(website, str):
            return self._err("VALIDATION_ERROR", "website must be a string.", "website")
        if company_name is not None and not isinstance(company_name, str):
            return self._err("VALIDATION_ERROR", "company_name must be a string.", "company_name")

        subject_lead: Optional[Lead] = None
        if lead_reference is not None:
            if not isinstance(lead_reference, str):
                return self._err(
                    "VALIDATION_ERROR", "lead_reference must be a string.", "lead_reference"
                )
            subject_lead = self._lead(lead_reference)
            if subject_lead is None:
                return self._err(
                    "UNKNOWN_REFERENCE",
                    f"No lead with reference {lead_reference}.",
                    "lead_reference",
                )

        explicit_keys: Dict[str, str] = {}
        explicit_submitted: Dict[str, str] = {}
        if email is not None and normalize_email(email):
            explicit_keys["EMAIL"] = normalize_email(email)
            explicit_submitted["EMAIL"] = email
        if phone is not None and normalize_phone(phone):
            explicit_keys["PHONE"] = normalize_phone(phone)
            explicit_submitted["PHONE"] = phone
        if website is not None and normalize_domain(website):
            explicit_keys["DOMAIN"] = normalize_domain(website)
            explicit_submitted["DOMAIN"] = website
        if company_name is not None and normalize_company(company_name):
            explicit_keys["COMPANY_NAME"] = normalize_company(company_name)
            explicit_submitted["COMPANY_NAME"] = company_name

        if subject_lead is None and not explicit_keys:
            return self._err(
                "MISSING_SUBJECT",
                "Supply lead_reference or at least one of email, phone, website or company_name.",
                "lead_reference",
            )

        if subject_lead is not None:
            subject = {
                "lead_reference": subject_lead.lead_reference,
                "company_name_key": subject_lead.company_name_key,
                "email_key": subject_lead.email_key,
                "phone_key": subject_lead.phone_key,
                "domain_key": subject_lead.domain_key,
            }
            subject_values = {
                "EMAIL": subject_lead.email,
                "PHONE": subject_lead.phone,
                "DOMAIN": subject_lead.website,
                "COMPANY_NAME": subject_lead.company_name,
            }
            subject_keys = {
                "EMAIL": subject_lead.email_key,
                "PHONE": subject_lead.phone_key,
                "DOMAIN": subject_lead.domain_key,
                "COMPANY_NAME": subject_lead.company_name_key,
            }
        else:
            subject = {
                "lead_reference": None,
                "company_name_key": explicit_keys.get("COMPANY_NAME"),
                "email_key": explicit_keys.get("EMAIL"),
                "phone_key": explicit_keys.get("PHONE"),
                "domain_key": explicit_keys.get("DOMAIN"),
            }
            subject_values = dict(explicit_submitted)
            subject_keys = dict(explicit_keys)

        for name, value in (("email", email), ("phone", phone), ("website", website)):
            if value is not None and value.strip() and not normalize_email(value) and not normalize_phone(value) and not normalize_domain(value):
                return self._err(
                    "INVALID_KEY_VALUE", f"{name} {value!r} cannot be normalized into a match key.", name
                )

        candidates: List[dict] = []
        for lead in self.config.leads.values():
            if subject_lead is not None and lead.lead_reference == subject_lead.lead_reference:
                continue
            if lead.intake_state not in ("UNPROCESSED", "ACTIVE"):
                continue
            matched: List[dict] = []
            best = 0
            eligible = False
            for key_type, confidence in (
                ("EMAIL", 100),
                ("PHONE", 95),
                ("DOMAIN", 90),
                ("COMPANY_NAME", 70),
            ):
                subject_key = subject_keys.get(key_type)
                if not subject_key:
                    continue
                existing_key = {
                    "EMAIL": lead.email_key,
                    "PHONE": lead.phone_key,
                    "DOMAIN": lead.domain_key,
                    "COMPANY_NAME": lead.company_name_key,
                }[key_type]
                if not existing_key or existing_key != subject_key:
                    continue
                existing_value = {
                    "EMAIL": lead.email,
                    "PHONE": lead.phone,
                    "DOMAIN": lead.website,
                    "COMPANY_NAME": lead.company_name,
                }[key_type]
                match_type = "NORMALIZED" if key_type == "COMPANY_NAME" else "EXACT"
                matched.append(
                    {
                        "key_type": key_type,
                        "submitted_value": subject_values.get(key_type),
                        "existing_value": existing_value,
                        "match_type": match_type,
                    }
                )
                best = max(best, confidence)
                if key_type != "COMPANY_NAME":
                    eligible = True
            if not matched:
                continue
            candidates.append(
                {
                    "candidate_lead_reference": lead.lead_reference,
                    "intake_channel": lead.intake_channel,
                    "intake_state": lead.intake_state,
                    "company_name": lead.company_name,
                    "contact_last_name": lead.contact_last_name,
                    "received_at": lead.received_at,
                    "matched_keys": matched,
                    "match_confidence": best,
                    "merge_eligible": eligible,
                }
            )

        candidates.sort(
            key=lambda row: (
                -row["match_confidence"],
                parse_instant(row["received_at"]) or self._now(),
                row["candidate_lead_reference"],
            )
        )
        return {"subject": subject, "candidates": candidates}

    _FILLABLE_FIELDS = (
        "contact_first_name",
        "contact_title",
        "email",
        "phone",
        "website",
        "city",
        "state",
        "postal_code",
        "interest_note",
    )

    def _shared_exact_key(self, left: Lead, right: Lead) -> Optional[str]:
        for key_type, left_key, right_key in (
            ("EMAIL", left.email_key, right.email_key),
            ("PHONE", left.phone_key, right.phone_key),
            ("DOMAIN", left.domain_key, right.domain_key),
        ):
            if left_key and right_key and left_key == right_key:
                return key_type
        return None

    @tool
    def merge_leads(
        self,
        survivor_lead_reference: str,
        duplicate_lead_references: List[str],
        merge_reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Merge duplicate intake records into one surviving lead that keeps its own reference.

        Args:
            survivor_lead_reference: The lead whose reference survives; must be UNPROCESSED or
                ACTIVE.
            duplicate_lead_references: One or two distinct references to consume into the
                survivor, from find_duplicate_candidates or list_leads.
            merge_reason_code: EVENT_AND_WEB_DUPLICATE, SAME_CONTACT_REPEAT_SUBMISSION,
                BADGE_AND_FORM_SAME_PERSON or MANUAL_OVERRIDE_WITH_NOTE.
            note: Why these records are one case; required for MANUAL_OVERRIDE_WITH_NOTE and for
                any company-name-only match.

        Returns:
            dict: the survivor as get_lead returns it, plus merged_lead_references, filled_fields,
            conflicts and carried_statements; each consumed lead becomes MERGED and points here.
            Returns an error object on refusal.
        """
        if not isinstance(survivor_lead_reference, str):
            return self._err(
                "VALIDATION_ERROR", "survivor_lead_reference must be a string.", "survivor_lead_reference"
            )
        if not isinstance(duplicate_lead_references, list) or not duplicate_lead_references:
            return self._err(
                "VALIDATION_ERROR",
                "duplicate_lead_references must be a non-empty list of lead references.",
                "duplicate_lead_references",
            )
        for item in duplicate_lead_references:
            if not isinstance(item, str):
                return self._err(
                    "VALIDATION_ERROR",
                    "duplicate_lead_references entries must be strings.",
                    "duplicate_lead_references",
                )
        if len(set(duplicate_lead_references)) != len(duplicate_lead_references):
            return self._err(
                "DUPLICATE_REFERENCE_REPEATED",
                "duplicate_lead_references contains the same reference more than once.",
                "duplicate_lead_references",
            )
        if survivor_lead_reference in duplicate_lead_references:
            return self._err(
                "SELF_MERGE",
                f"{survivor_lead_reference} cannot be merged into itself.",
                "duplicate_lead_references",
            )
        if len(duplicate_lead_references) + 1 > MERGE_BATCH_LIMIT:
            return self._err(
                "MERGE_BATCH_TOO_LARGE",
                f"One merge may combine at most {MERGE_BATCH_LIMIT} records, survivor included.",
                "duplicate_lead_references",
            )
        if not isinstance(merge_reason_code, str) or merge_reason_code not in MERGE_REASON_CODES:
            return self._err(
                "UNKNOWN_CODE",
                f"merge_reason_code {merge_reason_code!r} is not in the reference catalog.",
                "merge_reason_code",
            )
        if note is not None and not isinstance(note, str):
            return self._err("VALIDATION_ERROR", "note must be a string.", "note")

        survivor = self._lead(survivor_lead_reference)
        if survivor is None:
            return self._err(
                "UNKNOWN_REFERENCE",
                f"No lead with reference {survivor_lead_reference}.",
                "survivor_lead_reference",
            )
        duplicates: List[Lead] = []
        for reference in duplicate_lead_references:
            duplicate = self._lead(reference)
            if duplicate is None:
                return self._err(
                    "UNKNOWN_REFERENCE",
                    f"No lead with reference {reference}.",
                    "duplicate_lead_references",
                )
            duplicates.append(duplicate)

        for record in [survivor] + duplicates:
            if record.intake_state not in ("UNPROCESSED", "ACTIVE"):
                return self._err(
                    "RECORD_NOT_MERGEABLE",
                    f"Lead {record.lead_reference} is {record.intake_state}; only UNPROCESSED or "
                    f"ACTIVE leads can be merged.",
                    "duplicate_lead_references",
                )

        manual_override = merge_reason_code == "MANUAL_OVERRIDE_WITH_NOTE"
        company_only = False
        for duplicate in duplicates:
            if self._shared_exact_key(survivor, duplicate) is None:
                company_only = True
        if company_only and not manual_override:
            names = ", ".join(duplicate.lead_reference for duplicate in duplicates)
            return self._err(
                "MERGE_KEY_INSUFFICIENT",
                f"Only the company name matches {names}; use MANUAL_OVERRIDE_WITH_NOTE with a note "
                f"to merge on a company-name-only match.",
                "duplicate_lead_references",
            )
        if (MERGE_REASON_CODES[merge_reason_code] or company_only) and not (note or "").strip():
            return self._err(
                "NOTE_REQUIRED",
                f"merge_reason_code {merge_reason_code} requires a note explaining why these records "
                f"are one case.",
                "note",
            )

        snapshot = self.config.model_dump()
        own_source, own_original = self._intrinsic_attribution(survivor)
        filled_fields: List[str] = []
        conflicts: List[str] = []
        carried_statements: List[dict] = []
        for duplicate in duplicates:
            filled_values: Dict[str, str] = {}
            for field_name in self._FILLABLE_FIELDS:
                survivor_value = getattr(survivor, field_name)
                duplicate_value = getattr(duplicate, field_name)
                if duplicate_value is None or not str(duplicate_value).strip():
                    continue
                if survivor_value is None or not str(survivor_value).strip():
                    setattr(survivor, field_name, duplicate_value)
                    filled_values[field_name] = str(duplicate_value)
                    if field_name not in filled_fields:
                        filled_fields.append(field_name)
                elif str(survivor_value) != str(duplicate_value):
                    conflicts.append(
                        f"{field_name}: survivor {survivor_value!r} kept over "
                        f"{duplicate.lead_reference} {duplicate_value!r}"
                    )
            carried_ids: List[str] = []
            for channel in CONSENT_CHANNELS:
                if channel not in self._supplied_channels(survivor):
                    continue
                if self._current_statement(survivor.lead_reference, channel) is not None:
                    continue
                source_statement = self._current_statement(duplicate.lead_reference, channel)
                if source_statement is None:
                    continue
                carried = self._record_statement(
                    survivor,
                    channel,
                    source_statement.status,
                    source_statement.basis,
                    source_statement.scope,
                    source_statement.stated_at,
                    carried_from=duplicate.lead_reference,
                )
                carried_ids.append(carried.statement_id)
                carried_statements.append(
                    {
                        "statement_id": carried.statement_id,
                        "channel": carried.channel,
                        "status": carried.status,
                        "carried_from_lead_reference": carried.carried_from_lead_reference,
                    }
                )
            self.config.merge_fills.append(
                MergeFill(
                    survivor_lead_reference=survivor.lead_reference,
                    source_lead_reference=duplicate.lead_reference,
                    filled_values=filled_values,
                    carried_statement_ids=carried_ids,
                    survivor_own_source_campaign_code=own_source,
                    survivor_own_original_source_campaign_code=own_original,
                )
            )

        # Mark the duplicates as MERGED first so the attribution re-derivation sees the
        # whole merged set: original_source_campaign_code comes from the earliest-received
        # record and source_campaign_code follows the latest touch among all of them.
        for duplicate in duplicates:
            duplicate.state_before_merge = duplicate.intake_state
            duplicate.intake_state = "MERGED"
            duplicate.merged_into_lead_reference = survivor.lead_reference
            duplicate.lineage_version += 1
        self._recompute_keys(survivor)
        self._derive_attribution(survivor.lead_reference)
        survivor.lineage_version += 1

        self._append_event(
            survivor.lead_reference,
            "LEADS_MERGED",
            survivor.lineage_version,
            EventDetails(
                reason_code=merge_reason_code,
                note=note,
                survivor_lead_reference=survivor.lead_reference,
                merged_lead_references=list(duplicate_lead_references),
                filled_fields=filled_fields,
                carried_statement_ids=[row["statement_id"] for row in carried_statements],
                conflicts=conflicts,
                source_campaign_code=survivor.source_campaign_code,
            ),
        )
        for duplicate in duplicates:
            self._append_event(
                duplicate.lead_reference,
                "LEADS_MERGED",
                duplicate.lineage_version,
                EventDetails(
                    reason_code=merge_reason_code,
                    note=note,
                    survivor_lead_reference=survivor.lead_reference,
                    merged_into_lead_reference=survivor.lead_reference,
                    merged_lead_references=list(duplicate_lead_references),
                ),
            )

        failure = self._commit(snapshot)
        if failure is not None:
            return failure
        result = self._serialize_lead(self.config.leads[survivor.lead_reference])
        result["merged_lead_references"] = list(duplicate_lead_references)
        result["filled_fields"] = filled_fields
        result["conflicts"] = conflicts
        result["carried_statements"] = carried_statements
        return result

    @tool
    def split_merged_lead(
        self, lead_reference: str, split_reason_code: str, note: Optional[str] = None
    ) -> dict:
        """Restore one MERGED record and unwind exactly what it carried onto the survivor.

        Args:
            lead_reference: Reference of the MERGED record to restore, from get_lead
                merged_children or list_leads filtered to intake_state MERGED.
            split_reason_code: WRONG_DUPLICATE_MERGED, WRONG_SURVIVOR_CHOSEN, MERGED_IN_ERROR or
                OTHER_WITH_NOTE.
            note: Why the merge was wrong; required when the reason code requires a note.

        Returns:
            dict: restored_lead and survivor_lead (each as get_lead returns it, the survivor
            carrying unwound_fields and withdrawn_statement_ids) plus split_event; both records
            keep the whole audit trail. Returns an error object on refusal.
        """
        if not isinstance(lead_reference, str):
            return self._err("VALIDATION_ERROR", "lead_reference must be a string.", "lead_reference")
        lead = self._lead(lead_reference)
        if lead is None:
            return self._err(
                "UNKNOWN_REFERENCE", f"No lead with reference {lead_reference}.", "lead_reference"
            )
        if lead.intake_state != "MERGED":
            return self._err(
                "RECORD_NOT_MERGED",
                f"Lead {lead_reference} is {lead.intake_state}, not MERGED; nothing to split.",
                "lead_reference",
            )
        if not isinstance(split_reason_code, str) or split_reason_code not in SPLIT_REASON_CODES:
            return self._err(
                "UNKNOWN_CODE",
                f"split_reason_code {split_reason_code!r} is not in the reference catalog.",
                "split_reason_code",
            )
        if note is not None and not isinstance(note, str):
            return self._err("VALIDATION_ERROR", "note must be a string.", "note")
        if SPLIT_REASON_CODES[split_reason_code] and not (note or "").strip():
            return self._err(
                "NOTE_REQUIRED",
                f"split_reason_code {split_reason_code} requires a note.",
                "note",
            )

        survivor_reference = lead.merged_into_lead_reference
        survivor = self._lead(survivor_reference) if survivor_reference else None
        if survivor is None:
            return self._err(
                "BROKEN_MERGE_LINK",
                f"Lead {lead_reference} names survivor {survivor_reference}, which does not exist.",
                "lead_reference",
            )

        snapshot = self.config.model_dump()
        own_source, own_original = self._intrinsic_attribution(survivor)
        restored_state = lead.state_before_merge or "UNPROCESSED"
        lead.intake_state = restored_state
        lead.merged_into_lead_reference = None
        lead.state_before_merge = None
        lead.lineage_version += 1

        unwound_fields: List[str] = []
        withdrawn_ids: List[str] = []
        remaining_fills: List[MergeFill] = []
        for fill in self.config.merge_fills:
            if (
                fill.survivor_lead_reference == survivor.lead_reference
                and fill.source_lead_reference == lead.lead_reference
            ):
                for field_name, carried_value in fill.filled_values.items():
                    if getattr(survivor, field_name) == carried_value:
                        setattr(survivor, field_name, None)
                        unwound_fields.append(field_name)
                for statement_id in fill.carried_statement_ids:
                    statement = self.config.consent_statements.get(statement_id)
                    if statement is not None and statement.is_current:
                        statement.is_current = False
                        statement.superseded_by_statement_id = None
                        withdrawn_ids.append(statement_id)
                continue
            remaining_fills.append(fill)
        self.config.merge_fills = remaining_fills

        self._recompute_keys(survivor)
        survivor.source_campaign_code = own_source
        survivor.original_source_campaign_code = own_original
        self._derive_attribution(survivor.lead_reference)
        survivor.lineage_version += 1

        self._append_event(
            lead.lead_reference,
            "LEAD_SPLIT",
            lead.lineage_version,
            EventDetails(
                reason_code=split_reason_code,
                note=note,
                survivor_lead_reference=survivor.lead_reference,
                restored_lead_reference=lead.lead_reference,
                unwound_fields=unwound_fields,
                withdrawn_statement_ids=withdrawn_ids,
            ),
        )
        self._append_event(
            survivor.lead_reference,
            "LEAD_SPLIT",
            survivor.lineage_version,
            EventDetails(
                reason_code=split_reason_code,
                note=note,
                survivor_lead_reference=survivor.lead_reference,
                restored_lead_reference=lead.lead_reference,
                unwound_fields=unwound_fields,
                withdrawn_statement_ids=withdrawn_ids,
                source_campaign_code=survivor.source_campaign_code,
            ),
        )

        failure = self._commit(snapshot)
        if failure is not None:
            return failure
        survivor_row = self._serialize_lead(self.config.leads[survivor.lead_reference])
        survivor_row["unwound_fields"] = unwound_fields
        survivor_row["withdrawn_statement_ids"] = withdrawn_ids
        return {
            "restored_lead": self._serialize_lead(self.config.leads[lead.lead_reference]),
            "survivor_lead": survivor_row,
            "split_event": {
                "event_type": "LEAD_SPLIT",
                "reason_code": split_reason_code,
                "occurred_at": self._now_text(),
                "unwound_fields": unwound_fields,
                "withdrawn_statement_ids": withdrawn_ids,
            },
        }

    @tool
    def void_inquiry(self, lead_reference: str, void_reason_code: str, note: Optional[str] = None) -> dict:
        """Retire an inquiry that should never become a case, keeping it readable and restorable.

        Args:
            lead_reference: Reference of the UNPROCESSED or ACTIVE lead to void.
            void_reason_code: SPAM_OR_BOT, TEST_SUBMISSION, VENDOR_SOLICITATION,
                INCOMPLETE_CONTACT_DETAILS, CONTACT_REQUESTED_REMOVAL or OTHER_WITH_NOTE.
            note: Supporting detail; required when the reason code requires a note.

        Returns:
            dict: the voided record as get_lead returns it, with the void object carrying
            void_reason_code, note, voided_at and restored_at, and the incremented
            lineage_version. Returns an error object on refusal.
        """
        if not isinstance(lead_reference, str):
            return self._err("VALIDATION_ERROR", "lead_reference must be a string.", "lead_reference")
        lead = self._lead(lead_reference)
        if lead is None:
            return self._err(
                "UNKNOWN_REFERENCE", f"No lead with reference {lead_reference}.", "lead_reference"
            )
        if lead.intake_state == "VOID":
            return self._err(
                "RECORD_ALREADY_VOID",
                f"Lead {lead_reference} is already VOID.",
                "lead_reference",
            )
        if lead.intake_state == "MERGED":
            return self._err(
                "RECORD_NOT_VOIDABLE",
                f"Lead {lead_reference} is MERGED into {lead.merged_into_lead_reference}; split it "
                f"before voiding.",
                "lead_reference",
            )
        children = self._merged_children(lead.lead_reference)
        if children:
            return self._err(
                "RECORD_HAS_MERGED_CHILDREN",
                f"Lead {lead_reference} still has merged records {', '.join(children)}; split them "
                f"before voiding.",
                "lead_reference",
            )
        if not isinstance(void_reason_code, str) or void_reason_code not in VOID_REASON_CODES:
            return self._err(
                "UNKNOWN_CODE",
                f"void_reason_code {void_reason_code!r} is not in the reference catalog.",
                "void_reason_code",
            )
        if note is not None and not isinstance(note, str):
            return self._err("VALIDATION_ERROR", "note must be a string.", "note")
        if VOID_REASON_CODES[void_reason_code] and not (note or "").strip():
            return self._err(
                "NOTE_REQUIRED", f"void_reason_code {void_reason_code} requires a note.", "note"
            )

        snapshot = self.config.model_dump()
        lead.state_before_merge = lead.intake_state
        lead.intake_state = "VOID"
        lead.void = VoidRecord(
            void_reason_code=void_reason_code, note=note, voided_at=self._now_text(), restored_at=None
        )
        lead.lineage_version += 1
        self._append_event(
            lead.lead_reference,
            "INQUIRY_VOIDED",
            lead.lineage_version,
            EventDetails(reason_code=void_reason_code, note=note),
        )
        failure = self._commit(snapshot)
        if failure is not None:
            return failure
        return self._serialize_lead(self.config.leads[lead_reference])

    @tool
    def restore_inquiry(
        self, lead_reference: str, restore_reason_code: str, note: Optional[str] = None
    ) -> dict:
        """Reverse a wrong void, returning the record to its pre-void state with the void kept.

        Args:
            lead_reference: Reference of the VOID record to restore.
            restore_reason_code: WRONG_VOID, SPAM_MISJUDGED, RESTORED_BY_REQUEST or
                OTHER_WITH_NOTE.
            note: Why the void was wrong; required when the reason code requires a note.

        Returns:
            dict: the restored record as get_lead returns it, with the pre-void intake_state
            restored, void.restored_at set, the void evidence still readable and the incremented
            lineage_version. Returns an error object on refusal.
        """
        if not isinstance(lead_reference, str):
            return self._err("VALIDATION_ERROR", "lead_reference must be a string.", "lead_reference")
        lead = self._lead(lead_reference)
        if lead is None:
            return self._err(
                "UNKNOWN_REFERENCE", f"No lead with reference {lead_reference}.", "lead_reference"
            )
        if lead.intake_state != "VOID":
            return self._err(
                "RECORD_NOT_VOID",
                f"Lead {lead_reference} is {lead.intake_state}, not VOID; nothing to restore.",
                "lead_reference",
            )
        if not isinstance(restore_reason_code, str) or restore_reason_code not in RESTORE_REASON_CODES:
            return self._err(
                "UNKNOWN_CODE",
                f"restore_reason_code {restore_reason_code!r} is not in the reference catalog.",
                "restore_reason_code",
            )
        if note is not None and not isinstance(note, str):
            return self._err("VALIDATION_ERROR", "note must be a string.", "note")
        if RESTORE_REASON_CODES[restore_reason_code] and not (note or "").strip():
            return self._err(
                "NOTE_REQUIRED", f"restore_reason_code {restore_reason_code} requires a note.", "note"
            )

        snapshot = self.config.model_dump()
        restored_state = lead.state_before_merge or "UNPROCESSED"
        lead.intake_state = restored_state
        lead.state_before_merge = None
        if lead.void is not None:
            lead.void.restored_at = self._now_text()
        lead.lineage_version += 1
        self._append_event(
            lead.lead_reference,
            "INQUIRY_RESTORED",
            lead.lineage_version,
            EventDetails(
                reason_code=restore_reason_code,
                note=note,
                status=restored_state,
            ),
        )
        failure = self._commit(snapshot)
        if failure is not None:
            return failure
        return self._serialize_lead(self.config.leads[lead_reference])

    @tool
    def record_source_campaign(
        self, lead_reference: str, source_campaign_code: str, basis: str, note: Optional[str] = None
    ) -> dict:
        """Set or supersede the source campaign attribution on a live intake record.

        Args:
            lead_reference: Reference of the UNPROCESSED or ACTIVE lead to attribute.
            source_campaign_code: EXPO-IHE-2026, WEB-2026Q3-GENERAL or WEB-2026Q3-DEMO; validity
                windows are informational and never block attribution.
            basis: FORM_SOURCE_FIELD, BADGE_SCAN_EVIDENCE, COORDINATOR_REVIEW or CORRECTION.
            note: Why this code, especially when superseding a previously recorded one.

        Returns:
            dict: the attributed record as get_lead returns it, with source_campaign_code,
            original_source_campaign_code and the incremented lineage_version. Returns an error
            object on refusal.
        """
        if not isinstance(lead_reference, str):
            return self._err("VALIDATION_ERROR", "lead_reference must be a string.", "lead_reference")
        lead = self._lead(lead_reference)
        if lead is None:
            return self._err(
                "UNKNOWN_REFERENCE", f"No lead with reference {lead_reference}.", "lead_reference"
            )
        if lead.intake_state == "MERGED":
            return self._err(
                "RECORD_NOT_ATTRIBUTABLE",
                f"Lead {lead_reference} is MERGED into {lead.merged_into_lead_reference}; split it "
                f"before attributing it.",
                "lead_reference",
            )
        if lead.intake_state == "VOID":
            return self._err(
                "RECORD_NOT_ATTRIBUTABLE",
                f"Lead {lead_reference} is VOID; restore it before attributing it.",
                "lead_reference",
            )
        if (
            not isinstance(source_campaign_code, str)
            or source_campaign_code not in SOURCE_CAMPAIGN_CODES
        ):
            return self._err(
                "UNKNOWN_CODE",
                f"source_campaign_code {source_campaign_code!r} is not in the reference catalog.",
                "source_campaign_code",
            )
        if not isinstance(basis, str) or basis not in ATTRIBUTION_BASIS_CODES:
            return self._err(
                "UNKNOWN_CODE",
                f"basis {basis!r} is not one of {', '.join(ATTRIBUTION_BASIS_CODES)}.",
                "basis",
            )
        if note is not None and not isinstance(note, str):
            return self._err("VALIDATION_ERROR", "note must be a string.", "note")
        if lead.source_campaign_code == source_campaign_code:
            return self._err(
                "UNCHANGED_CODE",
                f"Lead {lead_reference} is already attributed to {source_campaign_code}.",
                "source_campaign_code",
            )

        snapshot = self.config.model_dump()
        previous_code = lead.source_campaign_code
        lead.source_campaign_code = source_campaign_code
        if lead.original_source_campaign_code is None:
            lead.original_source_campaign_code = source_campaign_code
        lead.lineage_version += 1
        self._append_event(
            lead.lead_reference,
            "SOURCE_CAMPAIGN_RECORDED",
            lead.lineage_version,
            EventDetails(
                previous_code=previous_code,
                new_code=source_campaign_code,
                basis=basis,
                note=note,
                source_campaign_code=source_campaign_code,
            ),
        )
        failure = self._commit(snapshot)
        if failure is not None:
            return failure
        return self._serialize_lead(self.config.leads[lead_reference])

    @tool
    def record_stated_consent(
        self,
        lead_reference: str,
        channel: str,
        status: str,
        basis: str,
        scope: str,
        stated_at: Optional[str] = None,
    ) -> dict:
        """Record what the contact stated at intake for one channel, superseding the prior statement.

        Args:
            lead_reference: Reference of the UNPROCESSED or ACTIVE lead whose consent is recorded.
            channel: EMAIL or PHONE; the lead must have supplied that contact value.
            status: GRANTED, DECLINED or NOT_STATED.
            basis: WEB_FORM_CHECKBOX, EXPO_BADGE_CONSENT_NOTICE, VERBAL_AT_BOOTH or
                CONTACT_WITHDRAWAL.
            scope: EVENT_FOLLOW_UP or GENERAL.
            stated_at: Instant the contact made the statement, ISO-8601 with offset; defaults to
                the current instant and is never in the future.

        Returns:
            dict: lead_reference, current_statement (statement_id, channel, status, basis, scope,
            stated_at, recorded_at, supersedes_statement_id, carried_from_lead_reference,
            is_current), superseded_statement_id, current_consent and lineage_version. Intake
            evidence only: it changes no campaign consent and cancels no appointment.
        """
        if not isinstance(lead_reference, str):
            return self._err("VALIDATION_ERROR", "lead_reference must be a string.", "lead_reference")
        lead = self._lead(lead_reference)
        if lead is None:
            return self._err(
                "UNKNOWN_REFERENCE", f"No lead with reference {lead_reference}.", "lead_reference"
            )
        if lead.intake_state == "MERGED":
            return self._err(
                "RECORD_NOT_EDITABLE",
                f"Lead {lead_reference} is MERGED into {lead.merged_into_lead_reference}; split it "
                f"before recording consent.",
                "lead_reference",
            )
        if lead.intake_state == "VOID":
            return self._err(
                "RECORD_NOT_EDITABLE",
                f"Lead {lead_reference} is VOID; restore it before recording consent.",
                "lead_reference",
            )
        if not isinstance(channel, str) or channel not in CONSENT_CHANNELS:
            return self._err(
                "UNKNOWN_CODE",
                f"channel {channel!r} is not one of {', '.join(CONSENT_CHANNELS)}.",
                "channel",
            )
        if not isinstance(status, str) or status not in CONSENT_STATUSES:
            return self._err(
                "UNKNOWN_CODE",
                f"status {status!r} is not one of {', '.join(CONSENT_STATUSES)}.",
                "status",
            )
        if not isinstance(basis, str) or basis not in CONSENT_BASES:
            return self._err(
                "UNKNOWN_CODE",
                f"basis {basis!r} is not one of {', '.join(CONSENT_BASES)}.",
                "basis",
            )
        if not isinstance(scope, str) or scope not in CONSENT_SCOPES:
            return self._err(
                "UNKNOWN_CODE",
                f"scope {scope!r} is not one of {', '.join(CONSENT_SCOPES)}.",
                "scope",
            )
        if channel == "EMAIL" and not lead.email_key:
            return self._err(
                "CHANNEL_NOT_SUPPLIED",
                f"Lead {lead_reference} has no email, so EMAIL consent cannot be recorded.",
                "channel",
            )
        if channel == "PHONE" and not lead.phone_key:
            return self._err(
                "CHANNEL_NOT_SUPPLIED",
                f"Lead {lead_reference} has no phone number, so PHONE consent cannot be recorded.",
                "channel",
            )

        now = self._now()
        if stated_at is None:
            stated = now
        else:
            stated = parse_instant(stated_at) if isinstance(stated_at, str) else None
            if stated is None:
                return self._err(
                    "INVALID_INSTANT",
                    "stated_at must be an ISO-8601 instant with offset.",
                    "stated_at",
                )
            if stated > now:
                return self._err(
                    "FUTURE_STATED_AT",
                    f"stated_at {stated_at} is later than the current instant {self._now_text()}.",
                    "stated_at",
                )

        snapshot = self.config.model_dump()
        previous = self._current_statement(lead.lead_reference, channel)
        statement = self._record_statement(
            lead, channel, status, basis, scope, format_instant(stated)
        )
        lead.lineage_version += 1
        self._append_event(
            lead.lead_reference,
            "CONSENT_RECORDED",
            lead.lineage_version,
            EventDetails(
                channel=channel,
                status=status,
                basis=basis,
                statement_id=statement.statement_id,
                previous_statement_id=previous.statement_id if previous else None,
            ),
        )
        failure = self._commit(snapshot)
        if failure is not None:
            return failure
        current = self.config.consent_statements[statement.statement_id]
        return {
            "lead_reference": lead_reference,
            "current_statement": self._serialize_statement(current),
            "superseded_statement_id": current.supersedes_statement_id,
            "lineage_version": self.config.leads[lead_reference].lineage_version,
            "current_consent": self._current_consent(self.config.leads[lead_reference]),
        }

    @tool
    def confirm_intake(self, lead_reference: str) -> dict:
        """Promote a deduplicated lead from UNPROCESSED to ACTIVE once intake is complete.

        Args:
            lead_reference: Reference of the UNPROCESSED lead to confirm, normally the merge
                survivor.

        Returns:
            dict: the confirmed record as get_lead returns it, with intake_state ACTIVE and the
            incremented lineage_version that downstream qualification stores. Refuses an
            incomplete lead, naming every missing prerequisite.
        """
        if not isinstance(lead_reference, str):
            return self._err("VALIDATION_ERROR", "lead_reference must be a string.", "lead_reference")
        lead = self._lead(lead_reference)
        if lead is None:
            return self._err(
                "UNKNOWN_REFERENCE", f"No lead with reference {lead_reference}.", "lead_reference"
            )
        if lead.intake_state == "ACTIVE":
            return self._err(
                "RECORD_ALREADY_ACTIVE",
                f"Lead {lead_reference} is already ACTIVE; intake confirmation is not repeated.",
                "lead_reference",
            )
        if lead.intake_state != "UNPROCESSED":
            return self._err(
                "RECORD_NOT_CONFIRMABLE",
                f"Lead {lead_reference} is {lead.intake_state}; only an UNPROCESSED lead can be "
                f"confirmed.",
                "lead_reference",
            )

        missing: List[str] = []
        if not lead.source_campaign_code:
            missing.append("no source_campaign_code")
        for channel in self._supplied_channels(lead):
            if self._current_statement(lead.lead_reference, channel) is None:
                missing.append(f"no {channel} consent statement")
        if missing:
            return self._err(
                "INTAKE_INCOMPLETE",
                f"Lead {lead_reference} is missing " + " and ".join(missing) + ".",
                "lead_reference",
            )

        snapshot = self.config.model_dump()
        lead.intake_state = "ACTIVE"
        lead.lineage_version += 1
        self._append_event(
            lead.lead_reference,
            "INTAKE_CONFIRMED",
            lead.lineage_version,
            EventDetails(
                source_campaign_code=lead.source_campaign_code,
                consent_statuses=[
                    f"{row['channel']}:{row['status']}" for row in self._current_consent(lead)
                ],
            ),
        )
        failure = self._commit(snapshot)
        if failure is not None:
            return failure
        return self._serialize_lead(self.config.leads[lead_reference])


TOOL_CLASS = LeadInbox

