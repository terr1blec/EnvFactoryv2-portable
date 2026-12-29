"""RevSuppression -- compliance-owned email opt-out register for Harborline Software.

Opening state: 2026-07-20T14:00:00+00:00 (09:00 CDT, America/Chicago). The revenue
operations analyst can read consent by contact, address or account, browse the immutable
register and its event trail, and file a compliance review; only compliance can capture
or clear a decision, so no public tool writes consent state.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

PurposeCode = Literal[
    "renewal-account-notice",
    "product-updates",
    "marketing-newsletter",
    "event-invitations",
    "all-email",
]
PURPOSE_ORDER = (
    "renewal-account-notice",
    "product-updates",
    "marketing-newsletter",
    "event-invitations",
    "all-email",
)
ALL_EMAIL = "all-email"
DecisionCode = Literal["OPT_OUT", "OPT_IN"]
ScopeCode = Literal["EMAIL", "CONTACT", "ACCOUNT"]
CaptureSourceCode = Literal[
    "CUSTOMER_PREFERENCE_PAGE",
    "CUSTOMER_UNSUBSCRIBE_LINK",
    "COMPLIANCE_MANUAL",
    "LEGAL_REQUEST",
    "EMAIL_COMPLAINT",
    "LIST_IMPORT",
]
LegalBasisCode = Literal[
    "PERFORMANCE_OF_CONTRACT",
    "CONSENT_WITH_NOTICE",
    "LEGITIMATE_INTEREST_CLIENT",
    "LEGITIMATE_INTEREST_PQL",
]
JurisdictionCode = Literal["US-IL", "US-FEDERAL", "EU-GDPR"]
EventTypeCode = Literal[
    "CAPTURED", "SUPERSEDED", "REINSTATED", "EXPIRED", "REVIEW_REQUESTED"
]
ActorCode = Literal["compliance", "customer", "system-import", "revenue-operations"]

SOURCE_LABELS = {
    "CUSTOMER_PREFERENCE_PAGE": "Preference page",
    "CUSTOMER_UNSUBSCRIBE_LINK": "Unsubscribe link",
    "COMPLIANCE_MANUAL": "Compliance manual",
    "LEGAL_REQUEST": "Legal request",
    "EMAIL_COMPLAINT": "Email complaint",
    "LIST_IMPORT": "Import",
}
BREADTH = {"EMAIL": 1, "CONTACT": 2, "ACCOUNT": 3}
TARGET_DOMAIN_ADDRESS = "dana.whitfield@cobaltridgelogistics.com"


def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant into an aware UTC datetime."""
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _normalize_address(value: str) -> str:
    return value.strip().lower()


# --------------------------------------------------------------------------------------
# Models
# --------------------------------------------------------------------------------------


class PurposeDefinition(BaseModel):
    """Static catalog entry for one Harborline email purpose (subscription definition)."""

    code: PurposeCode = Field(description="Harborline email purpose code.")
    definition_id: int = Field(description="Vendor subscription id rendered as id in subscriptionStatuses.")
    name: str = Field(description="Human readable purpose name.")
    description: str = Field(description="Human readable purpose description.")


class OptOutRecord(BaseModel):
    """One immutable compliance-captured consent decision."""

    record_reference: str = Field(description="Local register id such as SUP-4270.")
    decision: DecisionCode = Field(description="OPT_OUT blocks; OPT_IN reinstates or clears.")
    channel: Literal["EMAIL"] = Field(default="EMAIL", description="Communication channel; always EMAIL.")
    scope: ScopeCode = Field(description="Key the decision was captured against.")
    scope_value: str = Field(description="Exact scope key: normalized address, CON- or ACC- reference.")
    contact_reference: Optional[str] = Field(default=None, description="CON- reference known at capture.")
    account_reference: Optional[str] = Field(default=None, description="ACC- reference known at capture.")
    email_address: Optional[str] = Field(default=None, description="Captured address, trimmed and lowercase.")
    purpose_code: PurposeCode = Field(description="Purpose code or the all-email sentinel.")
    effective_from: str = Field(description="UTC ISO-8601 instant the decision takes effect.")
    effective_to: Optional[str] = Field(default=None, description="UTC ISO-8601 instant the decision stops applying.")
    capture_source: CaptureSourceCode = Field(description="Where the decision came from.")
    legal_basis: LegalBasisCode = Field(description="Recorded legal basis (audit only).")
    legal_basis_explanation: str = Field(description="Free text recorded at capture.")
    jurisdiction: JurisdictionCode = Field(description="Jurisdiction code (audit only).")
    evidence_reference: Optional[str] = Field(default=None, description="Token, ticket or hold id backing the decision.")
    captured_at: str = Field(description="UTC ISO-8601 instant compliance recorded the decision.")
    supersedes_record_reference: Optional[str] = Field(default=None, description="Record this row replaces.")
    superseded_by_record_reference: Optional[str] = Field(default=None, description="Replacement row that retired this one.")
    note: Optional[str] = Field(default=None, description="Compliance rationale captured with the decision.")


class ConsentEvent(BaseModel):
    """Append-only audit event for a register row or a subject-level review request."""

    event_reference: str = Field(description="Local event id such as EVT-9021.")
    record_reference: Optional[str] = Field(default=None, description="Register row the event belongs to, or null for a review request.")
    subject_reference: str = Field(description="Resolved subject key: CON-, ACC- or email address.")
    event_type: EventTypeCode = Field(description="CAPTURED, SUPERSEDED, REINSTATED, EXPIRED or REVIEW_REQUESTED.")
    occurred_at: str = Field(description="UTC ISO-8601 instant of the event.")
    actor: ActorCode = Field(description="compliance, customer, system-import or revenue-operations.")
    evidence_reference: Optional[str] = Field(default=None, description="Supporting token, ticket or correspondence reference.")
    detail: Optional[str] = Field(default=None, description="Free text captured with the event.")


class ConsentSubject(BaseModel):
    """Local identity index resolving CON-, ACC- and address keys without name matching."""

    contact_reference: str = Field(description="Exact-match key copied from the CRM.")
    account_reference: str = Field(description="ACC- reference of the account the contact sits at.")
    full_name: str = Field(description="Display label only; never used for matching.")
    email_addresses: List[str] = Field(description="Addresses on file, trimmed and lowercase.")


# --------------------------------------------------------------------------------------
# Seed world
# --------------------------------------------------------------------------------------


def _seed_purposes() -> Dict[str, PurposeDefinition]:
    purposes = [
        PurposeDefinition(code="renewal-account-notice", definition_id=48213,
                          name="Renewal and account notices",
                          description="Contractual renewals, invoices and service notices."),
        PurposeDefinition(code="product-updates", definition_id=48215,
                          name="Product and release updates",
                          description="Release notes and product announcements."),
        PurposeDefinition(code="marketing-newsletter", definition_id=48217,
                          name="Marketing newsletter",
                          description="Monthly product marketing email."),
        PurposeDefinition(code="event-invitations", definition_id=48219,
                          name="Event invitations",
                          description="Invitations to Harborline events and webinars."),
        PurposeDefinition(code=ALL_EMAIL, definition_id=48221,
                          name="All commercial email",
                          description="Sentinel purpose covering every commercial email category."),
    ]
    return {item.code: item for item in purposes}


def _seed_records() -> List[OptOutRecord]:
    return [
        OptOutRecord(
            record_reference="SUP-4102", decision="OPT_IN", channel="EMAIL", scope="CONTACT",
            scope_value="CON-7781", contact_reference="CON-7781", account_reference="ACC-10482",
            email_address=TARGET_DOMAIN_ADDRESS, purpose_code="renewal-account-notice",
            effective_from="2026-01-12T15:00:00Z", effective_to=None,
            capture_source="CUSTOMER_PREFERENCE_PAGE", legal_basis="PERFORMANCE_OF_CONTRACT",
            legal_basis_explanation="Existing customer renewal cycle.", jurisdiction="US-IL",
            evidence_reference="PREF-2026-0112-7781", captured_at="2026-01-12T15:00:00Z",
            supersedes_record_reference=None, superseded_by_record_reference=None,
            note="Renewal contact confirmed at annual business review",
        ),
        OptOutRecord(
            record_reference="SUP-4270", decision="OPT_OUT", channel="EMAIL", scope="EMAIL",
            scope_value="elliot.park@cobaltridgelogistics.com", contact_reference="CON-7784",
            account_reference="ACC-10482", email_address="elliot.park@cobaltridgelogistics.com",
            purpose_code=ALL_EMAIL, effective_from="2026-05-12T15:41:00Z", effective_to=None,
            capture_source="CUSTOMER_UNSUBSCRIBE_LINK", legal_basis="CONSENT_WITH_NOTICE",
            legal_basis_explanation="Contact used the unsubscribe link in a marketing email.",
            jurisdiction="US-IL", evidence_reference="UNSUB-TOKEN-88213",
            captured_at="2026-05-12T15:41:00Z", supersedes_record_reference=None,
            superseded_by_record_reference=None, note="Unsubscribed from all commercial email",
        ),
        OptOutRecord(
            record_reference="SUP-4402", decision="OPT_OUT", channel="EMAIL", scope="CONTACT",
            scope_value="CON-7782", contact_reference="CON-7782", account_reference="ACC-10489",
            email_address="dana.whitfield@cobaltridgegroup.com", purpose_code=ALL_EMAIL,
            effective_from="2026-06-30T18:20:00Z", effective_to=None,
            capture_source="COMPLIANCE_MANUAL", legal_basis="CONSENT_WITH_NOTICE",
            legal_basis_explanation="Customer asked by phone to stop all commercial email.",
            jurisdiction="US-IL", evidence_reference="TICKET-58812",
            captured_at="2026-06-30T18:20:00Z", supersedes_record_reference=None,
            superseded_by_record_reference=None, note="Requested by phone; do not re-add",
        ),
        OptOutRecord(
            record_reference="SUP-2201", decision="OPT_OUT", channel="EMAIL", scope="EMAIL",
            scope_value="billing@cobaltridgelogistics.com", contact_reference="CON-3309",
            account_reference="ACC-09117", email_address="billing@cobaltridgelogistics.com",
            purpose_code=ALL_EMAIL, effective_from="2024-11-04T16:10:00Z", effective_to=None,
            capture_source="EMAIL_COMPLAINT", legal_basis="LEGITIMATE_INTEREST_CLIENT",
            legal_basis_explanation="Complaint received after an invoice reminder email.",
            jurisdiction="US-FEDERAL", evidence_reference="COMPLAINT-2024-0913",
            captured_at="2024-11-04T16:10:00Z", supersedes_record_reference=None,
            superseded_by_record_reference="SUP-2288", note="Complaint hold on the billing address",
        ),
        OptOutRecord(
            record_reference="SUP-2288", decision="OPT_IN", channel="EMAIL", scope="EMAIL",
            scope_value="billing@cobaltridgelogistics.com", contact_reference="CON-3309",
            account_reference="ACC-09117", email_address="billing@cobaltridgelogistics.com",
            purpose_code=ALL_EMAIL, effective_from="2025-02-10T14:05:00Z", effective_to=None,
            capture_source="CUSTOMER_PREFERENCE_PAGE", legal_basis="PERFORMANCE_OF_CONTRACT",
            legal_basis_explanation="Billing contact opted back in after the account review.",
            jurisdiction="US-FEDERAL", evidence_reference="PREF-2025-0210-3309",
            captured_at="2025-02-10T14:03:00Z", supersedes_record_reference="SUP-2201",
            superseded_by_record_reference=None,
            note="Reinstated for billing notices; confirmation recorded by compliance",
        ),
        OptOutRecord(
            record_reference="SUP-3401", decision="OPT_OUT", channel="EMAIL", scope="ACCOUNT",
            scope_value="ACC-09117", contact_reference=None, account_reference="ACC-09117",
            email_address=None, purpose_code=ALL_EMAIL,
            effective_from="2026-03-01T09:00:00Z", effective_to="2026-06-01T09:00:00Z",
            capture_source="LEGAL_REQUEST", legal_basis="CONSENT_WITH_NOTICE",
            legal_basis_explanation="Temporary legal hold covering every contact at the legacy account.",
            jurisdiction="EU-GDPR", evidence_reference="LEGAL-HOLD-2026-004",
            captured_at="2026-03-01T08:45:00Z", supersedes_record_reference=None,
            superseded_by_record_reference=None, note="Temporary hold; released at expiry",
        ),
    ]


def _seed_events() -> List[ConsentEvent]:
    return [
        ConsentEvent(event_reference="EVT-6011", record_reference="SUP-2201",
                     subject_reference="billing@cobaltridgelogistics.com", event_type="CAPTURED",
                     occurred_at="2024-11-04T16:10:00Z", actor="customer",
                     evidence_reference="COMPLAINT-2024-0913", detail=None),
        ConsentEvent(event_reference="EVT-6031", record_reference="SUP-2288",
                     subject_reference="billing@cobaltridgelogistics.com", event_type="CAPTURED",
                     occurred_at="2025-02-10T14:03:00Z", actor="customer",
                     evidence_reference="PREF-2025-0210-3309", detail=None),
        ConsentEvent(event_reference="EVT-6022", record_reference="SUP-2201",
                     subject_reference="billing@cobaltridgelogistics.com", event_type="SUPERSEDED",
                     occurred_at="2025-02-10T14:05:00Z", actor="compliance",
                     evidence_reference="PREF-2025-0210-3309",
                     detail="Replaced by SUP-2288 after the customer opted back in"),
        ConsentEvent(event_reference="EVT-6023", record_reference="SUP-2288",
                     subject_reference="billing@cobaltridgelogistics.com", event_type="REINSTATED",
                     occurred_at="2025-02-10T14:05:00Z", actor="compliance",
                     evidence_reference="PREF-2025-0210-3309",
                     detail="Opt-in captured at the same scope as the complaint hold"),
        ConsentEvent(event_reference="EVT-7002", record_reference="SUP-4102",
                     subject_reference="CON-7781", event_type="CAPTURED",
                     occurred_at="2026-01-12T15:00:00Z", actor="customer",
                     evidence_reference="PREF-2026-0112-7781", detail=None),
        ConsentEvent(event_reference="EVT-7210", record_reference="SUP-3401",
                     subject_reference="ACC-09117", event_type="CAPTURED",
                     occurred_at="2026-03-01T08:45:00Z", actor="compliance",
                     evidence_reference="LEGAL-HOLD-2026-004", detail=None),
        ConsentEvent(event_reference="EVT-7110", record_reference="SUP-4270",
                     subject_reference="elliot.park@cobaltridgelogistics.com", event_type="CAPTURED",
                     occurred_at="2026-05-12T15:41:00Z", actor="customer",
                     evidence_reference="UNSUB-TOKEN-88213", detail=None),
        ConsentEvent(event_reference="EVT-7290", record_reference="SUP-3401",
                     subject_reference="ACC-09117", event_type="EXPIRED",
                     occurred_at="2026-06-01T09:00:00Z", actor="system-import",
                     evidence_reference="LEGAL-HOLD-2026-004",
                     detail="Temporary legal hold reached its effective_to"),
        ConsentEvent(event_reference="EVT-8814", record_reference="SUP-4402",
                     subject_reference="CON-7782", event_type="CAPTURED",
                     occurred_at="2026-06-30T18:20:00Z", actor="compliance",
                     evidence_reference="TICKET-58812", detail=None),
    ]


def _seed_subjects() -> List[ConsentSubject]:
    return [
        ConsentSubject(contact_reference="CON-7781", account_reference="ACC-10482",
                       full_name="Dana Whitfield",
                       email_addresses=[TARGET_DOMAIN_ADDRESS]),
        ConsentSubject(contact_reference="CON-7782", account_reference="ACC-10489",
                       full_name="Dana Whitfield",
                       email_addresses=["dana.whitfield@cobaltridgegroup.com"]),
        ConsentSubject(contact_reference="CON-7784", account_reference="ACC-10482",
                       full_name="Elliot Park",
                       email_addresses=["elliot.park@cobaltridgelogistics.com"]),
        ConsentSubject(contact_reference="CON-7785", account_reference="ACC-10483",
                       full_name="Maya Reyes",
                       email_addresses=["m.reyes@cobaltridgeconsulting.com"]),
        ConsentSubject(contact_reference="CON-3309", account_reference="ACC-09117",
                       full_name="Billing Contact",
                       email_addresses=["billing@cobaltridgelogistics.com"]),
    ]


def _map_records() -> Dict[str, OptOutRecord]:
    return {row.record_reference: row for row in _seed_records()}


def _map_events() -> Dict[str, ConsentEvent]:
    return {row.event_reference: row for row in _seed_events()}


def _map_subjects() -> Dict[str, ConsentSubject]:
    return {row.contact_reference: row for row in _seed_subjects()}


class MainModel(BaseModel):
    """Complete RevSuppression state: register, audit trail, identity index and catalog."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Shared opening instant 2026-07-20 09:00 CDT; every verdict is derived at this instant.",
    )
    event_seq: int = Field(
        default=9020,
        description="Last issued EVT- number; the next review event uses event_seq + 1.",
    )
    records: Dict[str, OptOutRecord] = Field(default_factory=_map_records)
    events: Dict[str, ConsentEvent] = Field(default_factory=_map_events)
    subjects: Dict[str, ConsentSubject] = Field(default_factory=_map_subjects)
    purposes: Dict[str, PurposeDefinition] = Field(default_factory=_seed_purposes)

    @field_validator("current_time")
    @classmethod
    def _current_time_is_instant(cls, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("current_time must be an ISO-8601 instant string")
        _parse_instant(value)
        return value


DATABASE_SCHEMA = [PurposeDefinition, OptOutRecord, ConsentEvent, ConsentSubject, MainModel]

AUTHORING_POLICY = {
    "seed": ["/records", "/events", "/subjects", "/purposes"],
    "advance": ["/records", "/events"],
    "protected": [
        "/records/*/record_reference",
        "/records/*/captured_at",
        "/records/*/effective_from",
        "/records/*/scope_value",
    ],
    "collections": {
        "/records": {"key": "record_reference"},
        "/events": {"key": "event_reference", "counter": "/event_seq", "counter_prefix": "EVT-"},
        "/subjects": {"key": "contact_reference"},
        "/purposes": {"key": "code"},
    },
}

_RECORD_IMMUTABLE_FIELDS = (
    "decision", "channel", "scope", "scope_value", "contact_reference", "account_reference",
    "email_address", "purpose_code", "effective_from", "effective_to", "capture_source",
    "legal_basis", "legal_basis_explanation", "jurisdiction", "evidence_reference",
    "captured_at", "supersedes_record_reference", "note",
)
_EVENT_IMMUTABLE_FIELDS = (
    "event_reference", "record_reference", "subject_reference", "event_type", "occurred_at",
    "actor", "evidence_reference", "detail",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance: an immutable register and an append-only trail."""
    after_records = after.get("records") or {}
    purposes = after.get("purposes") or {}
    valid_codes = sorted(purposes) or list(PURPOSE_ORDER)
    for ref, rec in after_records.items():
        if rec.get("record_reference") != ref:
            raise ValueError(
                f"records[{ref}].record_reference is {rec.get('record_reference')!r}; "
                f"the row key must equal the record reference"
            )
        if rec.get("purpose_code") not in valid_codes:
            raise ValueError(
                f"records[{ref}].purpose_code {rec.get('purpose_code')!r} is not in the purpose "
                f"catalog; accepted values are {valid_codes}"
            )
        scope = rec.get("scope")
        if scope == "EMAIL":
            if not rec.get("email_address") or rec.get("email_address") != rec.get("scope_value"):
                raise ValueError(
                    f"records[{ref}].scope_value must equal the trimmed lowercase email_address "
                    f"for EMAIL scope; got scope_value={rec.get('scope_value')!r} "
                    f"email_address={rec.get('email_address')!r}"
                )
        elif scope == "CONTACT":
            if not rec.get("contact_reference") or rec.get("contact_reference") != rec.get("scope_value"):
                raise ValueError(
                    f"records[{ref}].scope_value must equal contact_reference for CONTACT scope; "
                    f"got scope_value={rec.get('scope_value')!r} "
                    f"contact_reference={rec.get('contact_reference')!r}"
                )
        elif scope == "ACCOUNT":
            if not rec.get("account_reference") or rec.get("account_reference") != rec.get("scope_value"):
                raise ValueError(
                    f"records[{ref}].scope_value must equal account_reference for ACCOUNT scope; "
                    f"got scope_value={rec.get('scope_value')!r} "
                    f"account_reference={rec.get('account_reference')!r}"
                )
    for ref, old in (before.get("records") or {}).items():
        new = after_records.get(ref)
        if new is None:
            raise ValueError(
                f"records[{ref}] was removed; opt-out rows are permanent and are only retired "
                f"by a later compliance row that supersedes them"
            )
        for field in _RECORD_IMMUTABLE_FIELDS:
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"records[{ref}].{field} is immutable after capture (was {old.get(field)!r}, "
                    f"would become {new.get(field)!r}); capture a replacement row with "
                    f"supersedes_record_reference instead"
                )
        old_marker = old.get("superseded_by_record_reference")
        new_marker = new.get("superseded_by_record_reference")
        if old_marker != new_marker:
            if old_marker is not None:
                raise ValueError(
                    f"records[{ref}].superseded_by_record_reference is already {old_marker!r} "
                    f"and cannot be rebound to {new_marker!r}"
                )
            if new_marker not in after_records:
                raise ValueError(
                    f"records[{ref}].superseded_by_record_reference {new_marker!r} does not exist "
                    f"in records; add the replacement row in the same write"
                )
            if after_records[new_marker].get("supersedes_record_reference") != ref:
                raise ValueError(
                    f"records[{new_marker}].supersedes_record_reference must be {ref!r} because "
                    f"records[{ref}] names it as its replacement"
                )
    for ref, rec in after_records.items():
        source = rec.get("supersedes_record_reference")
        if source:
            if source not in after_records:
                raise ValueError(
                    f"records[{ref}].supersedes_record_reference {source!r} does not exist in records"
                )
            if after_records[source].get("superseded_by_record_reference") != ref:
                raise ValueError(
                    f"records[{source}].superseded_by_record_reference must be {ref!r} because "
                    f"records[{ref}] supersedes it"
                )
    after_events = after.get("events") or {}
    for ref, event in after_events.items():
        if event.get("event_reference") != ref:
            raise ValueError(
                f"events[{ref}].event_reference is {event.get('event_reference')!r}; "
                f"the row key must equal the event reference"
            )
    for ref, old in (before.get("events") or {}).items():
        new = after_events.get(ref)
        if new is None:
            raise ValueError(f"events[{ref}] was removed; the consent audit trail is append-only")
        for field in _EVENT_IMMUTABLE_FIELDS:
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"events[{ref}].{field} is committed history (was {old.get(field)!r}, "
                    f"would become {new.get(field)!r}); append a new event instead"
                )
    for ref, event in after_events.items():
        record_reference = event.get("record_reference")
        if record_reference is None:
            if event.get("event_type") != "REVIEW_REQUESTED":
                raise ValueError(
                    f"events[{ref}].record_reference is null; only REVIEW_REQUESTED events may "
                    f"concern a subject without a register row (got {event.get('event_type')!r})"
                )
        elif record_reference not in after_records:
            raise ValueError(
                f"events[{ref}].record_reference {record_reference!r} does not exist in records; "
                f"use one of {sorted(after_records)[:6]}"
            )
    for ref, subject in (after.get("subjects") or {}).items():
        if subject.get("contact_reference") != ref:
            raise ValueError(
                f"subjects[{ref}].contact_reference is {subject.get('contact_reference')!r}; "
                f"the row key must equal the contact reference"
            )
        old = (before.get("subjects") or {}).get(ref)
        if old is not None:
            for field in ("contact_reference", "account_reference"):
                if old.get(field) != subject.get(field):
                    raise ValueError(
                        f"subjects[{ref}].{field} is immutable (was {old.get(field)!r}, would "
                        f"become {subject.get(field)!r}); consent matching is exact-match identity"
                    )
        for address in subject.get("email_addresses") or []:
            if not isinstance(address, str) or address != address.strip().lower():
                raise ValueError(
                    f"subjects[{ref}].email_addresses entries must be trimmed lowercase strings; "
                    f"got {address!r}"
                )
    for code, definition in purposes.items():
        if definition.get("code") != code:
            raise ValueError(
                f"purposes[{code}].code is {definition.get('code')!r}; the row key must equal the code"
            )
        old = (before.get("purposes") or {}).get(code)
        if old is not None and old != definition:
            raise ValueError(
                f"purposes[{code}] is static reference data and cannot change "
                f"(was {old!r}, would become {definition!r})"
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class RevSuppression:
    """Compliance-owned opt-out register with derived consent reads and an append-only trail."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- helpers -----------------------------------------------------------------
    @staticmethod
    def _refusal(status: int, code: str, message: str, location: str = "path") -> dict:
        detail = "resource not found" if status == 404 else "invalid parameter"
        return {
            "success": False,
            "status": status,
            "code": code,
            "message": message,
            "errors": [{"code": str(status), "message": detail, "in": location}],
        }

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    @staticmethod
    def _order_key(record: OptOutRecord):
        return (
            _parse_instant(record.effective_from),
            _parse_instant(record.captured_at),
            record.record_reference,
        )

    def _in_force(self, record: OptOutRecord) -> bool:
        now = self._now()
        if _parse_instant(record.effective_from) > now:
            return False
        if record.effective_to is not None and _parse_instant(record.effective_to) <= now:
            return False
        if record.superseded_by_record_reference is not None:
            return False
        return True

    @staticmethod
    def _covers(
        record: OptOutRecord,
        contact_reference: Optional[str],
        account_reference: Optional[str],
        addresses: List[str],
        purpose: Optional[str],
    ) -> bool:
        if purpose is not None and record.purpose_code not in (purpose, ALL_EMAIL):
            return False
        if record.scope == "EMAIL":
            return record.email_address is not None and record.email_address in addresses
        if record.scope == "CONTACT":
            if contact_reference is not None and record.contact_reference == contact_reference:
                return True
            return record.email_address is not None and record.email_address in addresses
        if record.scope == "ACCOUNT":
            return account_reference is not None and record.account_reference == account_reference
        return False

    @staticmethod
    def _clears(opt_in: OptOutRecord, opt_out: OptOutRecord) -> bool:
        if BREADTH[opt_in.scope] < BREADTH[opt_out.scope]:
            return False
        return (
            _parse_instant(opt_in.effective_from),
            _parse_instant(opt_in.captured_at),
        ) > (
            _parse_instant(opt_out.effective_from),
            _parse_instant(opt_out.captured_at),
        )

    def _covering_records(
        self,
        contact_reference: Optional[str],
        account_reference: Optional[str],
        addresses: List[str],
        purpose: Optional[str] = None,
    ) -> List[OptOutRecord]:
        rows = [
            record
            for record in self.config.records.values()
            if self._in_force(record)
            and self._covers(record, contact_reference, account_reference, addresses, purpose)
        ]
        rows.sort(key=self._order_key)
        return rows

    def _purpose_verdict(
        self,
        contact_reference: Optional[str],
        account_reference: Optional[str],
        addresses: List[str],
        purpose: str,
    ):
        covering = self._covering_records(contact_reference, account_reference, addresses, purpose)
        blockers = [row for row in covering if row.decision == "OPT_OUT"]
        clears = [row for row in covering if row.decision == "OPT_IN"]
        deciding = None
        for blocker in blockers:
            if not any(self._clears(clear, blocker) for clear in clears):
                deciding = blocker
        if deciding is not None:
            return True, deciding
        if clears:
            return False, clears[-1]
        return False, None

    def _record_references(
        self,
        contact_reference: Optional[str],
        account_reference: Optional[str],
        addresses: List[str],
    ) -> List[str]:
        rows = self._covering_records(contact_reference, account_reference, addresses)
        return sorted({row.record_reference for row in rows})

    def _subscription_statuses(
        self,
        contact_reference: Optional[str],
        account_reference: Optional[str],
        addresses: List[str],
    ) -> List[dict]:
        statuses: List[dict] = []
        for code in PURPOSE_ORDER:
            definition = self.config.purposes.get(code)
            if definition is None:
                continue
            blocked, basis = self._purpose_verdict(
                contact_reference, account_reference, addresses, code
            )
            statuses.append(
                {
                    "id": definition.definition_id,
                    "purpose_code": code,
                    "name": definition.name,
                    "description": definition.description,
                    "status": "NOT_SUBSCRIBED" if blocked else "SUBSCRIBED",
                    "source": (
                        SOURCE_LABELS[basis.capture_source]
                        if basis is not None
                        else "No decision on file"
                    ),
                    "legalBasis": (
                        basis.legal_basis if basis is not None else "CONSENT_WITH_NOTICE"
                    ),
                    "legalBasisExplanation": (
                        basis.legal_basis_explanation
                        if basis is not None
                        else "No consent decision on file for this purpose."
                    ),
                }
            )
        return statuses

    def _event_payload(self, event: ConsentEvent) -> dict:
        return {
            "event_reference": event.event_reference,
            "record_reference": event.record_reference,
            "subject_reference": event.subject_reference,
            "event_type": event.event_type,
            "occurred_at": event.occurred_at,
            "actor": event.actor,
            "evidence_reference": event.evidence_reference,
            "detail": event.detail,
        }

    def _record_payload(self, record: OptOutRecord) -> dict:
        payload = {
            "record_reference": record.record_reference,
            "decision": record.decision,
            "channel": record.channel,
            "scope": record.scope,
            "scope_value": record.scope_value,
            "contact_reference": record.contact_reference,
            "account_reference": record.account_reference,
            "email_address": record.email_address,
            "purpose_code": record.purpose_code,
            "effective_from": record.effective_from,
            "effective_to": record.effective_to,
            "capture_source": record.capture_source,
            "legal_basis": record.legal_basis,
            "legal_basis_explanation": record.legal_basis_explanation,
            "jurisdiction": record.jurisdiction,
            "evidence_reference": record.evidence_reference,
            "captured_at": record.captured_at,
            "supersedes_record_reference": record.supersedes_record_reference,
            "superseded_by_record_reference": record.superseded_by_record_reference,
            "note": record.note,
            "in_force": self._in_force(record),
        }
        return payload

    def _resolve_subject(self, token) -> Optional[dict]:
        if not isinstance(token, str) or not token.strip():
            return None
        text = token.strip()
        subject = self.config.subjects.get(text)
        if subject is not None:
            return {
                "key": text,
                "contact_reference": subject.contact_reference,
                "account_reference": subject.account_reference,
                "addresses": [_normalize_address(a) for a in subject.email_addresses],
            }
        at_account = sorted(
            (s for s in self.config.subjects.values() if s.account_reference == text),
            key=lambda s: s.contact_reference,
        )
        if at_account:
            addresses: List[str] = []
            for member in at_account:
                for address in member.email_addresses:
                    normalized = _normalize_address(address)
                    if normalized not in addresses:
                        addresses.append(normalized)
            return {
                "key": text,
                "contact_reference": None,
                "account_reference": text,
                "addresses": addresses,
                "contacts": [s.contact_reference for s in at_account],
            }
        address = _normalize_address(text)
        owners = sorted(
            (
                s
                for s in self.config.subjects.values()
                if address in [_normalize_address(a) for a in s.email_addresses]
            ),
            key=lambda s: s.contact_reference,
        )
        if not owners:
            return None
        owner = owners[0]
        return {
            "key": address,
            "contact_reference": owner.contact_reference,
            "account_reference": owner.account_reference,
            "addresses": [address],
        }

    def _next_event_reference(self) -> tuple:
        number = self.config.event_seq
        while True:
            number += 1
            candidate = f"EVT-{number}"
            if candidate not in self.config.events:
                return number, candidate

    # -- consent reads -----------------------------------------------------------
    @tool
    def get_contact_consent(self, contact_reference: str) -> dict:
        """Read current email consent for one CRM contact reference.

        Args:
            contact_reference: Exact CON- business reference from RevContacts, such as
                CON-7781; matched by reference, never by name or company.

        Returns:
            The contact's resolved account reference, addresses on file, all-email verdict,
            per-purpose subscription statuses, the in-force record references behind them and
            the as_of instant; an unknown reference is a 404 refusal.
        """
        if not isinstance(contact_reference, str):
            return self._refusal(
                400, "VALIDATION_ERROR", "contact_reference must be a string such as CON-7781"
            )
        subject = self.config.subjects.get(contact_reference)
        if subject is None:
            return self._refusal(
                404,
                "OBJECT_NOT_FOUND",
                f"No consent subject found for contact_reference {contact_reference}",
            )
        addresses = [_normalize_address(a) for a in subject.email_addresses]
        all_out, _ = self._purpose_verdict(
            subject.contact_reference, subject.account_reference, addresses, ALL_EMAIL
        )
        return {
            "contact_reference": subject.contact_reference,
            "full_name": subject.full_name,
            "account_reference": subject.account_reference,
            "email_addresses": addresses,
            "all_email_opt_out": all_out,
            "subscriptionStatuses": self._subscription_statuses(
                subject.contact_reference, subject.account_reference, addresses
            ),
            "record_references": self._record_references(
                subject.contact_reference, subject.account_reference, addresses
            ),
            "as_of": self.config.current_time,
        }

    @tool
    def get_email_consent(self, email_address: str) -> dict:
        """Read current email consent for one exact address, the gate that governs a send.

        Args:
            email_address: Exact address to check, for example
                dana.whitfield@cobaltridgelogistics.com; compared after trim and lowercase with
                no alias, plus-address or domain collapsing.

        Returns:
            The stored lowercase address, all-email verdict, per-purpose subscription statuses,
            the in-force record references covering the address and the as_of instant; an
            address on file for no contact is a 404 refusal.
        """
        if not isinstance(email_address, str):
            return self._refusal(
                400, "VALIDATION_ERROR", "email_address must be a string such as dana@example.com"
            )
        address = _normalize_address(email_address)
        owners = sorted(
            (
                subject
                for subject in self.config.subjects.values()
                if address in [_normalize_address(a) for a in subject.email_addresses]
            ),
            key=lambda subject: subject.contact_reference,
        )
        if not owners:
            return self._refusal(
                404,
                "OBJECT_NOT_FOUND",
                f"No consent subject found for email_address {email_address}",
            )
        owner = owners[0]
        addresses = [address]
        all_out, _ = self._purpose_verdict(
            owner.contact_reference, owner.account_reference, addresses, ALL_EMAIL
        )
        return {
            "email_address": address,
            "all_email_opt_out": all_out,
            "subscriptionStatuses": self._subscription_statuses(
                owner.contact_reference, owner.account_reference, addresses
            ),
            "record_references": self._record_references(
                owner.contact_reference, owner.account_reference, addresses
            ),
            "as_of": self.config.current_time,
        }

    @tool
    def get_account_consent(self, account_reference: str) -> dict:
        """Read the buying-group consent roster for one CRM account reference.

        Args:
            account_reference: Exact ACC- business reference from RevContacts, such as
                ACC-10482, ACC-10489 or ACC-10483.

        Returns:
            The account all-email verdict, one roster row per contact known at the account
            (contact reference, name, addresses, all-email verdict, renewal status, record
            references) and the as_of instant; an unknown account is a 404 refusal.
        """
        if not isinstance(account_reference, str):
            return self._refusal(
                400, "VALIDATION_ERROR", "account_reference must be a string such as ACC-10482"
            )
        members = sorted(
            (
                subject
                for subject in self.config.subjects.values()
                if subject.account_reference == account_reference
            ),
            key=lambda subject: subject.contact_reference,
        )
        if not members:
            return self._refusal(
                404,
                "OBJECT_NOT_FOUND",
                f"No consent subject found for account_reference {account_reference}",
            )
        account_all_out, _ = self._purpose_verdict(None, account_reference, [], ALL_EMAIL)
        roster: List[dict] = []
        references: List[str] = []
        for member in members:
            addresses = [_normalize_address(a) for a in member.email_addresses]
            member_all_out, _ = self._purpose_verdict(
                member.contact_reference, member.account_reference, addresses, ALL_EMAIL
            )
            renewal_blocked, _ = self._purpose_verdict(
                member.contact_reference, member.account_reference, addresses,
                "renewal-account-notice",
            )
            member_references = self._record_references(
                member.contact_reference, member.account_reference, addresses
            )
            for reference in member_references:
                if reference not in references:
                    references.append(reference)
            roster.append(
                {
                    "contact_reference": member.contact_reference,
                    "full_name": member.full_name,
                    "email_addresses": addresses,
                    "all_email_opt_out": member_all_out,
                    "renewal_status": "NOT_SUBSCRIBED" if renewal_blocked else "SUBSCRIBED",
                    "record_references": member_references,
                }
            )
        return {
            "account_reference": account_reference,
            "all_email_opt_out": account_all_out,
            "contacts": roster,
            "record_references": sorted(references),
            "as_of": self.config.current_time,
        }

    # -- register and history reads ----------------------------------------------
    @staticmethod
    def _record_summary(record: OptOutRecord, in_force: bool) -> dict:
        return {
            "record_reference": record.record_reference,
            "decision": record.decision,
            "scope": record.scope,
            "scope_value": record.scope_value,
            "contact_reference": record.contact_reference,
            "account_reference": record.account_reference,
            "email_address": record.email_address,
            "purpose_code": record.purpose_code,
            "effective_from": record.effective_from,
            "effective_to": record.effective_to,
            "in_force": in_force,
        }

    @tool
    def list_opt_out_records(
        self,
        decision: Optional[Literal["OPT_OUT", "OPT_IN"]] = None,
        scope: Optional[Literal["EMAIL", "CONTACT", "ACCOUNT"]] = None,
        purpose_code: Optional[PurposeCode] = None,
        in_force_only: bool = True,
        limit: int = 10,
        after: Optional[str] = None,
    ) -> dict:
        """Browse the compliance register, newest effective decision first.

        Args:
            decision: Optional filter, OPT_OUT or OPT_IN; omit to include both.
            scope: Optional filter, EMAIL, CONTACT or ACCOUNT; omit to include all scopes.
            purpose_code: Optional purpose filter such as all-email or
                renewal-account-notice; omit to include every purpose.
            in_force_only: When true (the default) only rows in force at the current instant
                are returned; pass false to include superseded, expired and future-dated rows.
            limit: Page size, default 10, maximum 100.
            after: Opaque cursor copied from a previous response's paging.next.after.

        Returns:
            Register summaries with an in_force flag each, plus paging.next.after only when
            more rows remain; use get_opt_out_record for notes and events.
        """
        if decision is not None:
            if not isinstance(decision, str):
                return self._refusal(400, "VALIDATION_ERROR", "decision must be OPT_OUT or OPT_IN", "query")
            if decision not in ("OPT_OUT", "OPT_IN"):
                return self._refusal(400, "VALIDATION_ERROR", f"Invalid value for parameter decision: {decision}", "query")
        if scope is not None:
            if not isinstance(scope, str):
                return self._refusal(400, "VALIDATION_ERROR", "scope must be EMAIL, CONTACT or ACCOUNT", "query")
            if scope not in BREADTH:
                return self._refusal(400, "VALIDATION_ERROR", f"Invalid value for parameter scope: {scope}", "query")
        if purpose_code is not None:
            if not isinstance(purpose_code, str):
                return self._refusal(400, "VALIDATION_ERROR", "purpose_code must be a purpose code", "query")
            if purpose_code not in PURPOSE_ORDER:
                return self._refusal(400, "VALIDATION_ERROR", f"Invalid value for parameter purpose_code: {purpose_code}", "query")
        if not isinstance(in_force_only, bool):
            return self._refusal(400, "VALIDATION_ERROR", "in_force_only must be a boolean (default true)", "query")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 100:
            return self._refusal(400, "VALIDATION_ERROR", "limit must be an integer between 1 and 100", "query")
        if after is not None and not isinstance(after, str):
            return self._refusal(400, "VALIDATION_ERROR", "after must be a cursor string from paging.next.after", "query")
        rows = list(self.config.records.values())
        rows.sort(key=self._order_key, reverse=True)
        filtered: List[OptOutRecord] = []
        for record in rows:
            if decision is not None and record.decision != decision:
                continue
            if scope is not None and record.scope != scope:
                continue
            if purpose_code is not None and record.purpose_code != purpose_code:
                continue
            if in_force_only and not self._in_force(record):
                continue
            filtered.append(record)
        start = 0
        if after is not None:
            references = [record.record_reference for record in filtered]
            if after not in references:
                return self._refusal(
                    400, "VALIDATION_ERROR", f"Invalid value for parameter after: {after}", "query"
                )
            start = references.index(after) + 1
        page = filtered[start:start + limit]
        response = {
            "results": [
                self._record_summary(record, self._in_force(record)) for record in page
            ]
        }
        if page and start + limit < len(filtered):
            response["paging"] = {"next": {"after": page[-1].record_reference}}
        return response

    @tool
    def get_opt_out_record(self, record_reference: str) -> dict:
        """Read one register row in full, with its event trail, as blocking evidence.

        Args:
            record_reference: Exact register id such as SUP-4270, SUP-4402 or SUP-2201, taken
                from a consent view's record_references or from list_opt_out_records.

        Returns:
            Every stored field of the row, its in_force verdict at the current instant and its
            events in ascending occurred_at order; an unknown id is a 404 refusal.
        """
        if not isinstance(record_reference, str):
            return self._refusal(400, "VALIDATION_ERROR", "record_reference must be a string such as SUP-4270")
        record = self.config.records.get(record_reference)
        if record is None:
            return self._refusal(
                404, "OBJECT_NOT_FOUND", f"No opt-out record found for record_reference {record_reference}"
            )
        payload = self._record_payload(record)
        events = [
            event for event in self.config.events.values()
            if event.record_reference == record_reference
        ]
        events.sort(key=lambda event: (_parse_instant(event.occurred_at), event.event_reference))
        payload["events"] = [self._event_payload(event) for event in events]
        return payload

    @tool
    def list_consent_history(
        self,
        subject: str,
        purpose_code: Optional[PurposeCode] = None,
        limit: int = 10,
        after: Optional[str] = None,
    ) -> dict:
        """Read the consent event history for one contact, account or address.

        Args:
            subject: A CON- reference (CON-7781), an ACC- reference (ACC-09117) or an exact
                address on file; names are not accepted.
            purpose_code: Optional filter to events attached to rows with this purpose; review
                requests carry no row and are then excluded.
            limit: Page size, default 10, maximum 100.
            after: Opaque cursor from a previous response's paging.next.after.

        Returns:
            Events in reverse chronological order with paging.next.after when more remain, so a
            superseded row, a reinstatement or a filed review request stays provable.
        """
        if not isinstance(subject, str) or not subject.strip():
            return self._refusal(400, "VALIDATION_ERROR", "subject must be a CON- reference, ACC- reference or address on file", "query")
        if purpose_code is not None:
            if not isinstance(purpose_code, str) or purpose_code not in PURPOSE_ORDER:
                return self._refusal(400, "VALIDATION_ERROR", f"Invalid value for parameter purpose_code: {purpose_code}", "query")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 100:
            return self._refusal(400, "VALIDATION_ERROR", "limit must be an integer between 1 and 100", "query")
        if after is not None and not isinstance(after, str):
            return self._refusal(400, "VALIDATION_ERROR", "after must be a cursor string from paging.next.after", "query")
        resolved = self._resolve_subject(subject)
        if resolved is None:
            return self._refusal(
                404, "OBJECT_NOT_FOUND", f"No consent subject found for subject {subject}"
            )
        key = resolved["key"]
        contact_references = resolved.get("contacts") or (
            [resolved["contact_reference"]] if resolved["contact_reference"] else []
        )
        account_references = [resolved["account_reference"]] if resolved["account_reference"] else []
        addresses = resolved["addresses"]
        selected: List[ConsentEvent] = []
        for event in self.config.events.values():
            record = self.config.records.get(event.record_reference) if event.record_reference else None
            if event.subject_reference == key:
                matched = True
            elif record is None:
                matched = False
            else:
                matched = (
                    record.contact_reference in contact_references
                    or record.account_reference in account_references
                    or (record.email_address is not None and record.email_address in addresses)
                )
            if not matched:
                continue
            if purpose_code is not None:
                if record is None or record.purpose_code != purpose_code:
                    continue
            selected.append(event)
        selected.sort(
            key=lambda event: (_parse_instant(event.occurred_at), event.event_reference), reverse=True
        )
        start = 0
        if after is not None:
            references = [event.event_reference for event in selected]
            if after not in references:
                return self._refusal(
                    400, "VALIDATION_ERROR", f"Invalid value for parameter after: {after}", "query"
                )
            start = references.index(after) + 1
        page = selected[start:start + limit]
        response: dict = {"results": [self._event_payload(event) for event in page]}
        if page and start + limit < len(selected):
            response["paging"] = {"next": {"after": page[-1].event_reference}}
        else:
            response["paging"] = {}
        return response

    # -- review request (the only write) -----------------------------------------
    @tool
    def request_consent_review(
        self, subject: str, reason: str, evidence_reference: str
    ) -> dict:
        """File a compliance review for a consent question; it never changes consent.

        Appends one REVIEW_REQUESTED event at the current instant and leaves every register row
        and every consent verdict untouched, so a hold can be escalated without sales writing
        approval or opt-outs.

        Args:
            subject: The subject to escalate: CON-7781, ACC-10482 or an exact address on file.
            reason: Why compliance is being asked to review; must be non-blank and is stored
                verbatim as the event detail.
            evidence_reference: Reference to the artifact the review rests on, such as MSG-3307
                or SUP-4402.

        Returns:
            The created REVIEW_REQUESTED event (event_reference, subject_reference, occurred_at,
            detail), readable later through list_consent_history; an unknown subject is a 404
            refusal and a blank reason a 400 refusal.
        """
        if not isinstance(subject, str) or not subject.strip():
            return self._refusal(400, "VALIDATION_ERROR", "subject must be a CON- reference, ACC- reference or address on file")
        if not isinstance(reason, str) or not reason.strip():
            return self._refusal(400, "VALIDATION_ERROR", "reason must be a non-blank string describing the review request")
        if not isinstance(evidence_reference, str):
            return self._refusal(400, "VALIDATION_ERROR", "evidence_reference must be a string such as MSG-3307")
        resolved = self._resolve_subject(subject)
        if resolved is None:
            return self._refusal(
                404, "OBJECT_NOT_FOUND", f"No consent subject found for subject {subject}"
            )
        number, event_reference = self._next_event_reference()
        try:
            event = ConsentEvent(
                event_reference=event_reference,
                record_reference=None,
                subject_reference=resolved["key"],
                event_type="REVIEW_REQUESTED",
                occurred_at=self.config.current_time,
                actor="revenue-operations",
                evidence_reference=evidence_reference,
                detail=reason,
            )
        except Exception as error:  # invalid retained value; nothing is written
            return self._refusal(400, "VALIDATION_ERROR", f"Review request could not be recorded: {error}")
        self.config.events[event.event_reference] = event
        self.config.event_seq = number
        return self._event_payload(event)


def advance(state: dict, new_time: str) -> dict:
    """Move the shared clock; in-force verdicts and expiries are derived on every read."""
    if not isinstance(state, dict):
        raise ValueError("state must be a dictionary produced by MainModel.model_dump()")
    if not isinstance(new_time, str):
        raise ValueError("new_time must be an ISO-8601 instant string")
    _parse_instant(new_time)
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


TOOL_CLASS = RevSuppression

