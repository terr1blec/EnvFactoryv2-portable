"""TraceSuppliers: the approved-supplier directory for Northfield Foods' Dock 4 cold warehouse.

Supplier quality manager member of the BatchTraceLab workspace: resolves a gate-captured
supplier string and site code to one approved legal entity, reports effective-dated approval
standing, keeps versioned notice recipients current, and records the case-scoped identity
confirmation that releases the supplier key and a recipient snapshot downstream.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - the fallback only matters where tzdata is absent
    from zoneinfo import ZoneInfo

    _CHICAGO_TZ = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    _CHICAGO_TZ = timezone(timedelta(hours=-5), "CDT")

_OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_STATE_RE = re.compile(r"^[A-Za-z]{2}$")
_WILDCARD_RE = re.compile(r"[*%]")

EntityType = Literal["llc", "cooperative", "corporation"]
VendorMasterState = Literal["active", "inactive"]
ApprovalStatus = Literal["approved", "conditional", "suspended", "withdrawn", "pending"]
VerificationBasis = Literal[
    "onsite_audit", "records_review", "sampling_and_testing", "certificate_review", "other"
]
RegistrationStatus = Literal["registered", "renewal_due", "expired"]
ProductFamily = Literal[
    "cultured_dairy", "fluid_dairy", "cheese", "bakery", "fresh_produce", "frozen_foods"
]
NoticeRole = Literal[
    "plant_quality_manager", "after_hours_line", "regulatory_affairs", "primary_qa_contact"
]
ContactCoverage = Literal["business_hours", "after_hours", "24x7"]
RetirementReason = Literal[
    "role_change", "departure", "contact_bounced", "consolidation", "site_closed", "data_entry_error"
]
ConfirmationState = Literal["current", "superseded"]
InvalidationReason = Literal[
    "wrong_entity", "wrong_site", "wrong_receipt_reference", "wrong_as_of_date"
]
ExclusionReason = Literal["approval_not_effective_at_date", "wrong_site_code"]

NOTICE_ROLES: Tuple[str, ...] = (
    "plant_quality_manager",
    "after_hours_line",
    "regulatory_affairs",
    "primary_qa_contact",
)
DISPATCH_ROLES: Tuple[str, ...] = (
    "plant_quality_manager",
    "after_hours_line",
    "regulatory_affairs",
)
PRODUCT_FAMILIES: Tuple[str, ...] = (
    "cultured_dairy",
    "fluid_dairy",
    "cheese",
    "bakery",
    "fresh_produce",
    "frozen_foods",
)
RETIREMENT_REASONS: Tuple[str, ...] = (
    "role_change",
    "departure",
    "contact_bounced",
    "consolidation",
    "site_closed",
    "data_entry_error",
)
INVALIDATION_REASONS: Tuple[str, ...] = (
    "wrong_entity",
    "wrong_site",
    "wrong_receipt_reference",
    "wrong_as_of_date",
)
EXCLUSION_REASONS: Tuple[str, ...] = (
    "approval_not_effective_at_date",
    "wrong_site_code",
)
CONFIRMED_BY = "Supplier Quality Manager, Northfield Foods"


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled refusal carrying the member's native error envelope."""

    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _refuse(code: str, message: str, field: str) -> "_Refusal":
    return _Refusal(code, message, field)


def _to_instant(text: str, field_name: str) -> datetime:
    """Parse an ISO 8601 instant that must carry an explicit UTC offset."""

    if not isinstance(text, str):
        raise _refuse(
            "invalid_datetime",
            f"{field_name} must be an ISO 8601 instant string with an offset; received {type(text).__name__}.",
            field_name,
        )
    raw = text.strip()
    if raw.endswith(("Z", "z")):
        raw = raw[:-1] + "+00:00"
    try:
        value = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise _refuse(
            "invalid_datetime",
            f"{field_name} must be an ISO 8601 instant with an offset, e.g. 2026-07-20T09:00:00-05:00; received {text!r}.",
            field_name,
        ) from exc
    if value.tzinfo is None:
        raise _refuse(
            "invalid_datetime",
            f"{field_name} must include a UTC offset such as -05:00; received {text!r}.",
            field_name,
        )
    return value


def _strict_date(text: str, field_name: str) -> date:
    """Parse a calendar date that must be written exactly as YYYY-MM-DD."""

    if not isinstance(text, str):
        raise _refuse(
            "invalid_date",
            f"{field_name} must be a calendar date string in YYYY-MM-DD form; received {type(text).__name__}.",
            field_name,
        )
    raw = text.strip()
    if not _DATE_RE.match(raw):
        raise _refuse(
            "invalid_date",
            f"{field_name} must be a calendar date written exactly as YYYY-MM-DD; received {text!r}.",
            field_name,
        )
    try:
        value = date.fromisoformat(raw)
    except ValueError as exc:
        raise _refuse(
            "invalid_date", f"{field_name} is not a real calendar date: {text!r}.", field_name
        ) from exc
    if value.isoformat() != raw:
        raise _refuse(
            "invalid_date",
            f"{field_name} must serialize back to the same value; received {text!r}.",
            field_name,
        )
    return value


def _exact_text(value: object, field_name: str) -> str:
    """Validate one exact wire identifier: string, non-blank, no wildcard."""

    if not isinstance(value, str):
        raise _refuse(
            "invalid_argument",
            f"{field_name} must be a string; received {type(value).__name__}.",
            field_name,
        )
    text = value.strip()
    if not text:
        raise _refuse(
            "exact_key_required",
            f"{field_name} must be one exact value; blank or whitespace-only input is not accepted.",
            field_name,
        )
    if _WILDCARD_RE.search(text):
        raise _refuse(
            "exact_key_required",
            f"{field_name} must be one exact value; wildcard or fragment lookup is not supported.",
            field_name,
        )
    return text


def _opt_exact(value: object, field_name: str) -> Optional[str]:
    if value is None:
        return None
    return _exact_text(value, field_name)


def _soft_instant(value: object) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if raw.endswith(("Z", "z")):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _normalize_name(text: str) -> str:
    return " ".join(text.split()).casefold()


def _fmt_instant(value: datetime) -> str:
    local = value.astimezone(_CHICAGO_TZ)
    timespec = "microseconds" if local.microsecond else "seconds"
    return local.isoformat(timespec=timespec)


def _chicago_date(value: datetime) -> date:
    return value.astimezone(_CHICAGO_TZ).date()


def _now(state: "TraceSuppliersState") -> datetime:
    return _to_instant(state.current_time, "current_time")


def _gate_matches(entity: "SupplierEntity", gate: str) -> bool:
    normalized = _normalize_name(gate)
    return normalized in (_normalize_name(entity.legal_name), _normalize_name(entity.trade_name))


def _contact_current_at(contact: "NoticeContact", instant: datetime) -> bool:
    started = _soft_instant(contact.effective_from)
    if started is None or started > instant:
        return False
    retired = _soft_instant(contact.retired_at)
    if retired is not None and retired <= instant:
        return False
    return True


def _contact_version_state(contact: "NoticeContact", instant: datetime) -> str:
    retired = _soft_instant(contact.retired_at)
    if retired is not None and retired <= instant:
        return "retired"
    started = _soft_instant(contact.effective_from)
    if started is not None and started > instant:
        return "not_yet_effective"
    return "current"


def _contact_payload(contact: "NoticeContact", version_state: str, dispatch_eligible: bool) -> dict:
    return {
        "contact_id": contact.contact_id,
        "site_id": contact.site_id,
        "role": contact.role,
        "name": contact.name,
        "title": contact.title,
        "email": contact.email,
        "phone": contact.phone,
        "coverage": contact.coverage,
        "effective_from": contact.effective_from,
        "retired_at": contact.retired_at,
        "retirement_reason": contact.retirement_reason,
        "supersedes_contact_id": contact.supersedes_contact_id,
        "version_state": version_state,
        "dispatch_eligible": dispatch_eligible,
    }


def _confirmation_payload(conf: "SupplierIdentityConfirmation") -> dict:
    return {
        "confirmation_id": conf.confirmation_id,
        "state": conf.state,
        "case_reference": conf.case_reference,
        "receipt_reference": conf.receipt_reference,
        "gate_string": conf.gate_string,
        "gate_site_code": conf.gate_site_code,
        "supplier_key": conf.supplier_key,
        "site_id": conf.site_id,
        "site_code": conf.site_code,
        "legal_name": conf.legal_name,
        "trade_name": conf.trade_name,
        "fda_facility_registration_number": conf.fda_facility_registration_number,
        "approval_status_at_receipt": conf.approval_status_at_receipt,
        "approval_effective_from": conf.approval_effective_from,
        "governing_approval_event_id": conf.governing_approval_event_id,
        "as_of_receipt_date": conf.as_of_receipt_date,
        "considered_candidates": [
            {
                "supplier_key": cand.supplier_key,
                "legal_name": cand.legal_name,
                "site_id": cand.site_id,
                "site_code": cand.site_code,
                "fda_facility_registration_number": cand.fda_facility_registration_number,
                "approval_status_at_receipt": cand.approval_status_at_receipt,
                "approval_effective_from": cand.approval_effective_from,
                "exclusion_reason": cand.exclusion_reason,
            }
            for cand in conf.considered_candidates
        ],
        "recipient_snapshot": [
            {
                "contact_id": snap.contact_id,
                "role": snap.role,
                "name": snap.name,
                "email": snap.email,
                "site_id": snap.site_id,
                "version_state": snap.version_state,
            }
            for snap in conf.recipient_snapshot
        ],
        "recipients_evaluated_as_of": conf.recipients_evaluated_as_of,
        "invalidated_reason": conf.invalidated_reason,
        "supersedes_confirmation_id": conf.supersedes_confirmation_id,
        "superseded_by_confirmation_id": conf.superseded_by_confirmation_id,
        "note": conf.note,
        "confirmed_by": conf.confirmed_by,
        "confirmed_at": conf.confirmed_at,
    }


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------


class SupplierEntity(BaseModel):
    """The legal counterparty whose identity survives gate-string variants."""

    supplier_key: str = Field(description="Opaque stable vendor-master key; the value the restricted lot-test table is keyed by.")
    legal_name: str = Field(description="Registered legal name, used on notices and confirmations.")
    trade_name: str = Field(description="The dba string that appears at the gate and on the receipt.")
    entity_type: EntityType = Field(description="Legal form of the entity.")
    registrant_contact_name: str = Field(description="Person named as the entity-level registrant contact.")
    registrant_contact_email: str = Field(description="Email of the registrant contact.")
    registrant_contact_phone: str = Field(description="Phone of the registrant contact.")
    vendor_master_state: VendorMasterState = Field(description="Whether the vendor-master record is active.")
    created_at: str = Field(description="Instant the vendor-master record was opened, ISO 8601 with offset.")


class SupplierSite(BaseModel):
    """A registered facility; approval, product scope and exact-key lookups attach here."""

    site_id: str = Field(description="Site identifier allocated in this directory.")
    supplier_key: str = Field(description="Owning legal entity.")
    site_code: str = Field(description="Northfield's local gate-captured site code, used as an exact key.")
    site_name_as_registered: str = Field(description="Facility name as filed for registration.")
    street: str = Field(description="Registered street address.")
    city: str = Field(description="Registered city.")
    state: str = Field(description="Two-letter US state code.")
    postal_code: str = Field(description="Registered ZIP code.")
    country: str = Field(description="ISO 3166-1 alpha-2 country code.")
    fda_facility_registration_number: str = Field(description="Facility registration number; an exact lookup key independent of the name.")
    registration_status: RegistrationStatus = Field(description="Registration standing of the facility.")
    registration_renewal_opens_on: str = Field(description="First day of the current biennial renewal window.")
    registration_renewal_closes_on: str = Field(description="Last day of the current biennial renewal window.")
    product_families: List[ProductFamily] = Field(description="Product scope of the site; never a lot or test inference.")


class SupplierApproval(BaseModel):
    """An append-only, effective-dated approval event: the only source of approval state."""

    approval_event_id: str = Field(description="Identifier of the event in the approved-supplier file.")
    supplier_key: str = Field(description="Entity whose approval this event states.")
    site_id: str = Field(description="Site the approval covers.")
    status: ApprovalStatus = Field(description="Status the event puts in force from its effective date.")
    effective_from: str = Field(description="Business date the status takes effect, America/Chicago.")
    effective_to: Optional[str] = Field(default=None, description="Business date the status stops applying, or null when open-ended.")
    basis: VerificationBasis = Field(description="Verification activity behind the event.")
    evidence_reference: str = Field(description="Pointer into the approved-supplier verification file.")
    recorded_by: str = Field(description="Business role that recorded the event.")
    recorded_at: str = Field(description="Instant the event was entered, ISO 8601 with offset.")
    supersedes_approval_event_id: Optional[str] = Field(default=None, description="Earlier event this one replaces, or null.")
    correction_reason: Optional[str] = Field(default=None, description="Reason recorded when a superseding event corrects an earlier one, or null.")


class NoticeContact(BaseModel):
    """A versioned notice recipient; retired by supersession, never edited in place."""

    contact_id: str = Field(description="Identifier of the contact version.")
    supplier_key: str = Field(description="Entity the contact belongs to.")
    site_id: Optional[str] = Field(default=None, description="Site the contact covers, or null for an entity-level contact.")
    role: NoticeRole = Field(description="Notice role of the recipient.")
    name: str = Field(description="Person or line name receiving the notice.")
    title: str = Field(description="Business title of the recipient.")
    email: str = Field(description="Notice email of the recipient.")
    phone: str = Field(description="Contact phone of the recipient.")
    coverage: ContactCoverage = Field(description="Coverage window the recipient answers in.")
    effective_from: str = Field(description="Instant the version becomes current, ISO 8601 with offset.")
    retired_at: Optional[str] = Field(default=None, description="Instant the version stops being current, or null while open-ended.")
    retirement_reason: Optional[RetirementReason] = Field(default=None, description="Why the version was retired, or null while open-ended.")
    supersedes_contact_id: Optional[str] = Field(default=None, description="The earlier version this one replaces, or null.")


class ConsideredCandidate(BaseModel):
    """A namesake inspected and excluded while confirming one receipt."""

    supplier_key: str = Field(description="Candidate entity key, copied from the directory.")
    legal_name: str = Field(description="Candidate legal name, copied from the directory.")
    site_id: str = Field(description="Candidate site inspected.")
    site_code: str = Field(description="Stored site code of the candidate site.")
    fda_facility_registration_number: str = Field(description="Stored registration number of the candidate site.")
    approval_status_at_receipt: Optional[ApprovalStatus] = Field(default=None, description="Status the candidate site resolved to on the receipt date, or null when no event was in force.")
    approval_effective_from: Optional[str] = Field(default=None, description="Effective date of the governing candidate event, or null.")
    exclusion_reason: ExclusionReason = Field(description="Why the candidate was excluded from the case scope.")


class SnapshotRecipient(BaseModel):
    """One contact version as it stood when a confirmation was recorded."""

    contact_id: str = Field(description="Contact version captured in the snapshot.")
    role: NoticeRole = Field(description="Notice role captured at snapshot time.")
    name: str = Field(description="Recipient name captured at snapshot time.")
    email: str = Field(description="Recipient email captured at snapshot time.")
    site_id: Optional[str] = Field(default=None, description="Site scope captured at snapshot time, or null for entity-level.")
    version_state: str = Field(description="Version state of the contact at the snapshot instant.")


class SupplierIdentityConfirmation(BaseModel):
    """The case-scoped determination that releases a supplier key downstream."""

    confirmation_id: str = Field(description="Identifier allocated at creation.")
    state: ConfirmationState = Field(description="Whether this determination is current or replaced.")
    case_reference: str = Field(description="Shipment reference taken from the overnight alert.")
    receipt_reference: str = Field(description="Warehouse receipt reference from the receiving index.")
    gate_string: str = Field(description="Supplier name captured at the gate and carried on the receipt.")
    gate_site_code: str = Field(description="Site code captured at the gate.")
    supplier_key: str = Field(description="The released supplier key the restricted lot-test lookup is keyed by.")
    site_id: str = Field(description="The selected supplier site.")
    site_code: str = Field(description="Stored site code of the selected site.")
    legal_name: str = Field(description="Legal name of the confirmed entity.")
    trade_name: str = Field(description="Trade name of the confirmed entity.")
    fda_facility_registration_number: str = Field(description="Registration number of the confirmed site.")
    approval_status_at_receipt: str = Field(description="Status resolved from approval events at the receipt date.")
    approval_effective_from: str = Field(description="Effective date of the governing approval event.")
    governing_approval_event_id: str = Field(description="Approval event that governed at the receipt date.")
    as_of_receipt_date: str = Field(description="Business date the approval was evaluated against.")
    considered_candidates: List[ConsideredCandidate] = Field(description="Namesakes inspected and excluded, with reasons.")
    recipient_snapshot: List[SnapshotRecipient] = Field(description="Contacts current when the confirmation was recorded; evidence at that instant only.")
    recipients_evaluated_as_of: str = Field(description="Instant the snapshot was evaluated.")
    invalidated_reason: Optional[InvalidationReason] = Field(default=None, description="Why this determination was replaced, or null while current.")
    supersedes_confirmation_id: Optional[str] = Field(default=None, description="Determination this record replaced, or null.")
    superseded_by_confirmation_id: Optional[str] = Field(default=None, description="Replacement that retired this record, or null.")
    note: Optional[str] = Field(default=None, description="Free-text remark that never overrides structured evidence.")
    confirmed_by: str = Field(description="Operator identity that recorded the determination.")
    confirmed_at: str = Field(description="Instant the confirmation was recorded.")


# ---------------------------------------------------------------------------
# opening directory fixtures
# ---------------------------------------------------------------------------


def _supplier_fixtures() -> Dict[str, SupplierEntity]:
    rows = [
        SupplierEntity(
            supplier_key="SUP-4182065",
            legal_name="Highmoor Creamery LLC",
            trade_name="Highmoor Creamery",
            entity_type="llc",
            registrant_contact_name="Marguerite Halloran",
            registrant_contact_email="marguerite.halloran@highmoorcreamery.example",
            registrant_contact_phone="+1-320-555-0110",
            vendor_master_state="active",
            created_at="2021-02-08T09:15:00-06:00",
        ),
        SupplierEntity(
            supplier_key="SUP-7710394",
            legal_name="Highmoor Creamery Co-operative",
            trade_name="Highmoor Creamery",
            entity_type="cooperative",
            registrant_contact_name="Anders Kjeldsen",
            registrant_contact_email="anders.kjeldsen@highmoorcoop.example",
            registrant_contact_phone="+1-320-555-0123",
            vendor_master_state="active",
            created_at="2019-05-20T11:00:00-05:00",
        ),
        SupplierEntity(
            supplier_key="SUP-3305412",
            legal_name="North Prairie Bakery Inc.",
            trade_name="North Prairie Bakery",
            entity_type="corporation",
            registrant_contact_name="Alicia Vang",
            registrant_contact_email="alicia.vang@northprairiebakery.example",
            registrant_contact_phone="+1-763-555-0118",
            vendor_master_state="active",
            created_at="2023-08-22T10:15:00-05:00",
        ),
        SupplierEntity(
            supplier_key="SUP-3309981",
            legal_name="North Prairie Bakery Co-op",
            trade_name="North Prairie Bakery",
            entity_type="cooperative",
            registrant_contact_name="Boyd Halvorsen",
            registrant_contact_email="boyd.halvorsen@northprairiebakerycoop.example",
            registrant_contact_phone="+1-320-555-0135",
            vendor_master_state="active",
            created_at="2021-04-06T13:40:00-05:00",
        ),
        SupplierEntity(
            supplier_key="SUP-5602781",
            legal_name="Cedar Valley Produce LLC",
            trade_name="Cedar Valley Produce",
            entity_type="llc",
            registrant_contact_name="Tomas Reyes",
            registrant_contact_email="tomas.reyes@cedarvalleyproduce.example",
            registrant_contact_phone="+1-507-555-0166",
            vendor_master_state="active",
            created_at="2020-11-02T08:30:00-06:00",
        ),
    ]
    return {row.supplier_key: row for row in rows}


def _site_fixtures() -> Dict[str, SupplierSite]:
    rows = [
        SupplierSite(
            site_id="SIT-1041",
            supplier_key="SUP-4182065",
            site_code="MW-D-2214",
            site_name_as_registered="Highmoor Creamery - Cokato plant",
            street="1180 County Road 3 SW",
            city="Cokato",
            state="MN",
            postal_code="55321",
            country="US",
            fda_facility_registration_number="19344062718",
            registration_status="registered",
            registration_renewal_opens_on="2026-10-01",
            registration_renewal_closes_on="2026-12-31",
            product_families=["cultured_dairy", "cheese"],
        ),
        SupplierSite(
            site_id="SIT-1052",
            supplier_key="SUP-7710394",
            site_code="MW-D-2087",
            site_name_as_registered="Highmoor Creamery Co-operative - Litchfield plant",
            street="440 N Sibley Ave",
            city="Litchfield",
            state="MN",
            postal_code="55355",
            country="US",
            fda_facility_registration_number="18775204613",
            registration_status="registered",
            registration_renewal_opens_on="2026-10-01",
            registration_renewal_closes_on="2026-12-31",
            product_families=["cultured_dairy", "fluid_dairy"],
        ),
        SupplierSite(
            site_id="SIT-1002",
            supplier_key="SUP-3305412",
            site_code="MW-B-1502",
            site_name_as_registered="North Prairie Bakery - Elk River plant",
            street="1420 Jackson Ave NW",
            city="Elk River",
            state="MN",
            postal_code="55330",
            country="US",
            fda_facility_registration_number="16620938554",
            registration_status="registered",
            registration_renewal_opens_on="2026-10-01",
            registration_renewal_closes_on="2026-12-31",
            product_families=["bakery"],
        ),
        SupplierSite(
            site_id="SIT-1006",
            supplier_key="SUP-3309981",
            site_code="MW-B-1655",
            site_name_as_registered="North Prairie Bakery Co-op - Hutchinson plant",
            street="905 Adams St SE",
            city="Hutchinson",
            state="MN",
            postal_code="55350",
            country="US",
            fda_facility_registration_number="16620938872",
            registration_status="registered",
            registration_renewal_opens_on="2026-10-01",
            registration_renewal_closes_on="2026-12-31",
            product_families=["bakery"],
        ),
        SupplierSite(
            site_id="SIT-1003",
            supplier_key="SUP-5602781",
            site_code="MW-P-1188",
            site_name_as_registered="Cedar Valley Produce - Owatonna packing house",
            street="2275 26th St NW",
            city="Owatonna",
            state="MN",
            postal_code="55060",
            country="US",
            fda_facility_registration_number="17482063977",
            registration_status="registered",
            registration_renewal_opens_on="2026-10-01",
            registration_renewal_closes_on="2026-12-31",
            product_families=["fresh_produce"],
        ),
    ]
    return {row.site_id: row for row in rows}


def _approval_fixtures() -> Dict[str, SupplierApproval]:
    rows = [
        SupplierApproval(
            approval_event_id="APV-4088",
            supplier_key="SUP-4182065",
            site_id="SIT-1041",
            status="approved",
            effective_from="2021-03-01",
            effective_to="2024-03-11",
            basis="onsite_audit",
            evidence_reference="ASF-2021-0301-HM",
            recorded_by="supplier quality manager",
            recorded_at="2021-03-01T16:20:00-06:00",
        ),
        SupplierApproval(
            approval_event_id="APV-4101",
            supplier_key="SUP-4182065",
            site_id="SIT-1041",
            status="approved",
            effective_from="2024-03-11",
            basis="onsite_audit",
            evidence_reference="ASF-2024-0311-HM",
            recorded_by="supplier quality manager",
            recorded_at="2024-03-11T15:05:00-05:00",
        ),
        SupplierApproval(
            approval_event_id="APV-6102",
            supplier_key="SUP-7710394",
            site_id="SIT-1052",
            status="approved",
            effective_from="2022-08-15",
            basis="onsite_audit",
            evidence_reference="ASF-2022-0815-HC",
            recorded_by="supplier quality manager",
            recorded_at="2022-08-15T14:10:00-05:00",
        ),
        SupplierApproval(
            approval_event_id="APV-6148",
            supplier_key="SUP-7710394",
            site_id="SIT-1052",
            status="suspended",
            effective_from="2026-05-02",
            basis="records_review",
            evidence_reference="ASF-2026-0502-HC-SUSP",
            recorded_by="supplier quality manager",
            recorded_at="2026-05-02T10:45:00-05:00",
        ),
        SupplierApproval(
            approval_event_id="APV-5021",
            supplier_key="SUP-3305412",
            site_id="SIT-1002",
            status="approved",
            effective_from="2023-09-05",
            basis="onsite_audit",
            evidence_reference="ASF-2023-0905-NPB",
            recorded_by="supplier quality manager",
            recorded_at="2023-09-05T09:00:00-05:00",
        ),
        SupplierApproval(
            approval_event_id="APV-5203",
            supplier_key="SUP-3309981",
            site_id="SIT-1006",
            status="approved",
            effective_from="2021-06-14",
            basis="onsite_audit",
            evidence_reference="ASF-2021-0614-NPC",
            recorded_by="supplier quality manager",
            recorded_at="2021-06-14T11:30:00-05:00",
        ),
        SupplierApproval(
            approval_event_id="APV-5266",
            supplier_key="SUP-3309981",
            site_id="SIT-1006",
            status="withdrawn",
            effective_from="2026-01-12",
            basis="other",
            evidence_reference="ASF-2026-0112-NPC-WD",
            recorded_by="supplier quality manager",
            recorded_at="2026-01-12T16:00:00-06:00",
        ),
        SupplierApproval(
            approval_event_id="APV-5504",
            supplier_key="SUP-5602781",
            site_id="SIT-1003",
            status="approved",
            effective_from="2025-02-10",
            basis="onsite_audit",
            evidence_reference="ASF-2025-0201-CV",
            recorded_by="supplier quality manager",
            recorded_at="2025-02-10T13:15:00-06:00",
        ),
        SupplierApproval(
            approval_event_id="APV-5505",
            supplier_key="SUP-5602781",
            site_id="SIT-1003",
            status="approved",
            effective_from="2025-02-10",
            basis="onsite_audit",
            evidence_reference="ASF-2025-0210-CV",
            recorded_by="supplier quality manager",
            recorded_at="2025-02-11T09:20:00-06:00",
            supersedes_approval_event_id="APV-5504",
            correction_reason="evidence reference corrected to the filed verification report",
        ),
    ]
    return {row.approval_event_id: row for row in rows}


def _contact_fixtures() -> Dict[str, NoticeContact]:
    rows = [
        NoticeContact(
            contact_id="CNT-2201",
            supplier_key="SUP-4182065",
            site_id="SIT-1041",
            role="plant_quality_manager",
            name="Dana Whitlock",
            title="Plant Quality Manager",
            email="dana.whitlock@highmoorcreamery.example",
            phone="+1-320-555-0142",
            coverage="business_hours",
            effective_from="2022-05-16T00:00:00-05:00",
            retired_at="2026-04-30T17:00:00-05:00",
            retirement_reason="role_change",
        ),
        NoticeContact(
            contact_id="CNT-2202",
            supplier_key="SUP-4182065",
            site_id="SIT-1041",
            role="plant_quality_manager",
            name="Priya Raghunathan",
            title="Plant Quality Manager",
            email="priya.raghunathan@highmoorcreamery.example",
            phone="+1-320-555-0177",
            coverage="business_hours",
            effective_from="2026-05-01T00:00:00-05:00",
            supersedes_contact_id="CNT-2201",
        ),
        NoticeContact(
            contact_id="CNT-2203",
            supplier_key="SUP-4182065",
            site_id="SIT-1041",
            role="after_hours_line",
            name="Highmoor Creamery after-hours line",
            title="24x7 plant escalation line",
            email="afterhours@highmoorcreamery.example",
            phone="+1-320-555-0199",
            coverage="24x7",
            effective_from="2021-09-01T00:00:00-05:00",
        ),
        NoticeContact(
            contact_id="CNT-2204",
            supplier_key="SUP-4182065",
            site_id=None,
            role="regulatory_affairs",
            name="Marguerite Halloran",
            title="Regulatory Affairs Manager",
            email="regulatory@highmoorcreamery.example",
            phone="+1-651-555-0164",
            coverage="business_hours",
            effective_from="2025-06-02T00:00:00-05:00",
        ),
        NoticeContact(
            contact_id="CNT-2205",
            supplier_key="SUP-4182065",
            site_id=None,
            role="primary_qa_contact",
            name="Ellis Nkemdirim",
            title="Primary QA Contact",
            email="qa@highmoorcreamery.example",
            phone="+1-651-555-0188",
            coverage="business_hours",
            effective_from="2026-08-01T00:00:00-05:00",
        ),
        NoticeContact(
            contact_id="CNT-2301",
            supplier_key="SUP-3305412",
            site_id="SIT-1002",
            role="plant_quality_manager",
            name="Marcus Deere",
            title="Plant Quality Manager",
            email="marcus.deere@northprairiebakery.example",
            phone="+1-763-555-0127",
            coverage="business_hours",
            effective_from="2023-09-05T00:00:00-05:00",
        ),
        NoticeContact(
            contact_id="CNT-2302",
            supplier_key="SUP-3305412",
            site_id="SIT-1002",
            role="after_hours_line",
            name="North Prairie Bakery after-hours line",
            title="After-hours escalation line",
            email="afterhours@northprairiebakery.example",
            phone="+1-763-555-0155",
            coverage="after_hours",
            effective_from="2026-08-01T00:00:00-05:00",
        ),
        NoticeContact(
            contact_id="CNT-2304",
            supplier_key="SUP-3305412",
            site_id=None,
            role="regulatory_affairs",
            name="Alicia Vang",
            title="Regulatory Affairs Contact",
            email="regulatory@northprairiebakery.example",
            phone="+1-763-555-0118",
            coverage="business_hours",
            effective_from="2023-09-05T00:00:00-05:00",
        ),
        NoticeContact(
            contact_id="CNT-2311",
            supplier_key="SUP-3309981",
            site_id="SIT-1006",
            role="plant_quality_manager",
            name="Boyd Halvorsen",
            title="Plant Quality Manager",
            email="boyd.halvorsen@northprairiebakerycoop.example",
            phone="+1-320-555-0135",
            coverage="business_hours",
            effective_from="2025-04-14T00:00:00-05:00",
        ),
        NoticeContact(
            contact_id="CNT-2401",
            supplier_key="SUP-7710394",
            site_id="SIT-1052",
            role="plant_quality_manager",
            name="Anders Kjeldsen",
            title="Plant Quality Manager",
            email="anders.kjeldsen@highmoorcoop.example",
            phone="+1-320-555-0123",
            coverage="business_hours",
            effective_from="2022-08-15T00:00:00-05:00",
        ),
        NoticeContact(
            contact_id="CNT-2402",
            supplier_key="SUP-7710394",
            site_id="SIT-1052",
            role="after_hours_line",
            name="Highmoor Co-operative after-hours line",
            title="After-hours escalation line",
            email="afterhours@highmoorcoop.example",
            phone="+1-320-555-0129",
            coverage="24x7",
            effective_from="2022-08-15T00:00:00-05:00",
        ),
        NoticeContact(
            contact_id="CNT-2501",
            supplier_key="SUP-5602781",
            site_id="SIT-1003",
            role="plant_quality_manager",
            name="Renata Oyelaran",
            title="Packing House Quality Manager",
            email="renata.oyelaran@cedarvalleyproduce.example",
            phone="+1-507-555-0171",
            coverage="business_hours",
            effective_from="2025-02-10T00:00:00-06:00",
        ),
        NoticeContact(
            contact_id="CNT-2502",
            supplier_key="SUP-5602781",
            site_id="SIT-1003",
            role="after_hours_line",
            name="Cedar Valley Produce after-hours line",
            title="After-hours escalation line",
            email="afterhours@cedarvalleyproduce.example",
            phone="+1-507-555-0179",
            coverage="24x7",
            effective_from="2025-02-10T00:00:00-06:00",
        ),
    ]
    return {row.contact_id: row for row in rows}


class TraceSuppliersState(BaseModel):
    """Complete state of the TraceSuppliers directory."""

    current_time: str = Field(default=_OPENING_INSTANT, description="Runtime-owned instant; the only clock this member reads.")
    suppliers: Dict[str, SupplierEntity] = Field(default_factory=_supplier_fixtures, description="Legal supplier entities keyed by supplier_key.")
    sites: Dict[str, SupplierSite] = Field(default_factory=_site_fixtures, description="Registered supplier sites keyed by site_id.")
    approvals: Dict[str, SupplierApproval] = Field(default_factory=_approval_fixtures, description="Append-only approval events keyed by approval_event_id.")
    contacts: Dict[str, NoticeContact] = Field(default_factory=_contact_fixtures, description="Versioned notice contacts keyed by contact_id.")
    confirmations: Dict[str, SupplierIdentityConfirmation] = Field(default_factory=dict, description="Case-scoped identity confirmations keyed by confirmation_id.")
    contact_seq: int = Field(default=2500, description="Last issued CNT-#### number.")
    confirmation_seq: int = Field(default=7000, description="Last issued SIC-#### number.")


# ---------------------------------------------------------------------------
# authoring policy and domain invariants for Seed / Advance
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/suppliers", "/sites", "/approvals", "/contacts"],
    "advance": ["/approvals", "/contacts"],
    "protected": ["/current_time", "/confirmations", "/confirmation_seq"],
    "collections": {
        "/suppliers": {"key": "supplier_key"},
        "/sites": {"key": "site_id"},
        "/approvals": {"key": "approval_event_id"},
        "/contacts": {"key": "contact_id", "counter": "/contact_seq", "counter_prefix": "CNT-"},
        "/confirmations": {"key": "confirmation_id", "counter": "/confirmation_seq", "counter_prefix": "SIC-"},
    },
}


def _authoring_fail(message: str) -> None:
    raise ValueError(message)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored state: links, versions and immutable outcomes."""

    suppliers = after.get("suppliers") or {}
    sites = after.get("sites") or {}
    approvals = after.get("approvals") or {}
    contacts = after.get("contacts") or {}
    confirmations = after.get("confirmations") or {}

    if (before.get("confirmations") or {}) != confirmations:
        _authoring_fail(
            "/confirmations is owned by record_identity_confirmation; authoring cannot add, replace or "
            "retire a confirmation record."
        )

    for key, row in suppliers.items():
        if row.get("supplier_key") != key:
            _authoring_fail(
                f"supplier {key}: supplier_key field {row.get('supplier_key')!r} must equal its collection key {key!r}."
            )

    for key, row in sites.items():
        if row.get("site_id") != key:
            _authoring_fail(
                f"site {key}: site_id field {row.get('site_id')!r} must equal its collection key {key!r}."
            )
        owner = row.get("supplier_key")
        if owner not in suppliers:
            _authoring_fail(
                f"site {key}: supplier_key {owner!r} is not a known supplier; accepted values are the keys of "
                f"/suppliers, e.g. {sorted(suppliers)[:3]}."
            )
        if row.get("state") is not None and not _STATE_RE.match(str(row.get("state"))):
            _authoring_fail(f"site {key}: state {row.get('state')!r} must be a two-letter US state code.")

    for key, row in approvals.items():
        if row.get("approval_event_id") != key:
            _authoring_fail(
                f"approval {key}: approval_event_id field {row.get('approval_event_id')!r} must equal its collection key {key!r}."
            )
        owner = row.get("supplier_key")
        if owner not in suppliers:
            _authoring_fail(
                f"approval {key}: supplier_key {owner!r} is not a known supplier; accepted values are the keys of /suppliers."
            )
        site = sites.get(row.get("site_id"))
        if site is None:
            _authoring_fail(
                f"approval {key}: site_id {row.get('site_id')!r} is not a known site; accepted values are the keys of /sites."
            )
        if site.get("supplier_key") != owner:
            _authoring_fail(
                f"approval {key}: site_id {row.get('site_id')!r} belongs to supplier {site.get('supplier_key')!r}, "
                f"not {owner!r}."
            )
        if not _DATE_RE.match(str(row.get("effective_from") or "")):
            _authoring_fail(
                f"approval {key}: effective_from {row.get('effective_from')!r} must be a YYYY-MM-DD business date."
            )
        end_raw = row.get("effective_to")
        if end_raw is not None:
            if not _DATE_RE.match(str(end_raw)):
                _authoring_fail(
                    f"approval {key}: effective_to {end_raw!r} must be null or a YYYY-MM-DD business date."
                )
            if str(end_raw) <= str(row.get("effective_from")):
                _authoring_fail(
                    f"approval {key}: effective_to {end_raw!r} must be later than effective_from "
                    f"{row.get('effective_from')!r}."
                )
        previous_id = row.get("supersedes_approval_event_id")
        if previous_id is not None:
            previous = approvals.get(previous_id)
            if previous is None:
                _authoring_fail(
                    f"approval {key}: supersedes_approval_event_id {previous_id!r} is not a known approval event; "
                    f"accepted values are the keys of /approvals."
                )
            if previous.get("supplier_key") != owner or previous.get("site_id") != row.get("site_id"):
                _authoring_fail(
                    f"approval {key}: a superseding event must restate the same supplier_key {owner!r} and site_id "
                    f"{row.get('site_id')!r} as {previous_id!r}."
                )
            if not row.get("correction_reason"):
                _authoring_fail(
                    f"approval {key}: superseding {previous_id!r} requires a non-empty correction_reason."
                )

    for key, row in contacts.items():
        if row.get("contact_id") != key:
            _authoring_fail(
                f"contact {key}: contact_id field {row.get('contact_id')!r} must equal its collection key {key!r}."
            )
        owner = row.get("supplier_key")
        if owner not in suppliers:
            _authoring_fail(
                f"contact {key}: supplier_key {owner!r} is not a known supplier; accepted values are the keys of /suppliers."
            )
        site_id = row.get("site_id")
        if site_id is not None:
            site = sites.get(site_id)
            if site is None or site.get("supplier_key") != owner:
                _authoring_fail(
                    f"contact {key}: site_id {site_id!r} must be null or a site owned by supplier {owner!r}; "
                    f"accepted values are the keys of /sites for that supplier."
                )
        started = _soft_instant(row.get("effective_from"))
        if started is None:
            _authoring_fail(
                f"contact {key}: effective_from {row.get('effective_from')!r} must be an ISO 8601 instant with an "
                f"offset, e.g. 2026-05-01T00:00:00-05:00."
            )
        retired_raw = row.get("retired_at")
        if retired_raw is not None:
            retired = _soft_instant(retired_raw)
            if retired is None:
                _authoring_fail(
                    f"contact {key}: retired_at {retired_raw!r} must be null or an ISO 8601 instant with an offset."
                )
            if retired <= started:
                _authoring_fail(
                    f"contact {key}: retired_at {retired_raw!r} must be later than effective_from "
                    f"{row.get('effective_from')!r}."
                )
            if not row.get("retirement_reason"):
                _authoring_fail(
                    f"contact {key}: a retired version requires retirement_reason from "
                    f"{list(RETIREMENT_REASONS)}."
                )
        previous_id = row.get("supersedes_contact_id")
        if previous_id is not None:
            previous = contacts.get(previous_id)
            if previous is None:
                _authoring_fail(
                    f"contact {key}: supersedes_contact_id {previous_id!r} is not a known contact; accepted values are "
                    f"the keys of /contacts."
                )
            if previous.get("supplier_key") != owner or previous.get("site_id") != site_id or previous.get(
                "role"
            ) != row.get("role"):
                _authoring_fail(
                    f"contact {key}: a replacement version must keep supplier_key {owner!r}, site_id {site_id!r} and "
                    f"role {row.get('role')!r} of {previous_id!r}."
                )
            if previous.get("retired_at") is None:
                _authoring_fail(
                    f"contact {key}: supersedes_contact_id {previous_id!r} must already carry retired_at and "
                    f"retirement_reason before a replacement version is recorded."
                )

    groups: Dict[Tuple[str, Optional[str], str], List[dict]] = {}
    for key in sorted(contacts):
        row = contacts[key]
        groups.setdefault((row.get("supplier_key"), row.get("site_id"), row.get("role")), []).append(row)
    epoch = datetime.min.replace(tzinfo=timezone.utc)
    for (owner, site_id, role), rows in groups.items():
        rows.sort(key=lambda item: _soft_instant(item.get("effective_from")) or epoch)
        for index in range(len(rows) - 1):
            earlier = rows[index]
            later = rows[index + 1]
            retired = _soft_instant(earlier.get("retired_at"))
            later_start = _soft_instant(later.get("effective_from"))
            if retired is None or (later_start is not None and retired > later_start):
                _authoring_fail(
                    f"contacts {earlier.get('contact_id')} and {later.get('contact_id')} would both be current for "
                    f"role {role!r} at supplier {owner!r} / site {site_id!r}; retire the earlier version with "
                    f"retired_at at or before the later effective_from {later.get('effective_from')!r}."
                )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class TraceSuppliers:
    """Approved-supplier directory for Northfield Foods' Dock 4 cold warehouse."""

    def __init__(self, config: dict) -> None:
        self.config = TraceSuppliersState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _now(self.config)

    def _today(self) -> date:
        return _chicago_date(self._now())

    def _default_display_instant(self) -> str:
        return _fmt_instant(self._now())

    def _supplier_sites(self, supplier_key: str) -> List[SupplierSite]:
        return sorted(
            (site for site in self.config.sites.values() if site.supplier_key == supplier_key),
            key=lambda site: site.site_id,
        )

    def _supplier_contacts(self, supplier_key: str) -> List[NoticeContact]:
        return sorted(
            (contact for contact in self.config.contacts.values() if contact.supplier_key == supplier_key),
            key=lambda contact: contact.contact_id,
        )

    def _resolve_approval(
        self, supplier_key: str, site_id: Optional[str], on_date: date
    ) -> Tuple[Optional[str], Optional[SupplierApproval], List[SupplierApproval]]:
        events = [
            event
            for event in self.config.approvals.values()
            if event.supplier_key == supplier_key and (site_id is None or event.site_id == site_id)
        ]
        events.sort(key=lambda event: (event.effective_from, event.recorded_at, event.approval_event_id))
        superseded = {
            event.supersedes_approval_event_id
            for event in events
            if event.supersedes_approval_event_id and event.effective_from <= on_date.isoformat()
        }
        active = [
            event
            for event in events
            if event.effective_from <= on_date.isoformat()
            and (event.effective_to is None or on_date.isoformat() < event.effective_to)
            and event.approval_event_id not in superseded
        ]
        governing = active[-1] if active else None
        return (governing.status if governing is not None else None), governing, events

    def _next_contact_id(self) -> Tuple[str, int]:
        seq = self.config.contact_seq
        while True:
            seq += 1
            candidate = f"CNT-{seq}"
            if candidate not in self.config.contacts:
                return candidate, seq

    def _next_confirmation_id(self) -> Tuple[str, int]:
        seq = self.config.confirmation_seq
        while True:
            seq += 1
            candidate = f"SIC-{seq}"
            if candidate not in self.config.confirmations:
                return candidate, seq

    # -- public tools -------------------------------------------------------

    @tool
    def find_supplier_site(
        self,
        gate_string: str,
        site_code: Optional[str] = None,
        fda_facility_registration_number: Optional[str] = None,
        site_state: Optional[str] = None,
        product_family: Optional[str] = None,
        as_of_date: Optional[str] = None,
    ) -> dict:
        """Resolve the supplier string and site code captured at the gate into candidate supplier sites.

        Requires the gate string plus exactly one selective key: `site_code`, or
        `fda_facility_registration_number`, or the recovery composite `site_state` with
        `product_family`. A supplier name on its own cannot resolve an entity, and blank,
        wildcard or fragment-only input is refused. Approval standing is resolved from the
        stored approval events for each candidate at `as_of_date`. Read-only: no contacts, no
        lot codes and no test data are returned, and an unknown key yields an empty no-match
        that names no alternative.

        Args:
            gate_string: Supplier name captured at the gate and carried on the receipt. It is
                compared case-insensitively with each candidate's legal and trade name to
                report `gate_string_matches`; it never selects an entity by itself.
            site_code: Exact gate-captured site code from the receipt. Supply this, or
                `fda_facility_registration_number`, or `site_state` with `product_family`.
            fda_facility_registration_number: Exact facility registration number, the
                name-independent alternative to `site_code`.
            site_state: Two-letter US state, used only with `product_family` on the recovery
                path when the gate site code is unusable.
            product_family: One of cultured_dairy, fluid_dairy, cheese, bakery, fresh_produce,
                frozen_foods; used only together with `site_state`.
            as_of_date: Business date (YYYY-MM-DD, America/Chicago) at which approval is
                resolved; defaults to the current Chicago date and must not be later than it.

        Returns:
            `result` (matched or no_match), the resolved `as_of_date`, `match_count` and
            `candidates` header rows with `supplier_key`, `site_id`, `site_code`, registration
            number, city/state, product families, approval status and effective date, and
            `gate_string_matches`.
        """
        try:
            gate = _exact_text(gate_string, "gate_string")
            code = _opt_exact(site_code, "site_code")
            registration = _opt_exact(fda_facility_registration_number, "fda_facility_registration_number")
            state_value = _opt_exact(site_state, "site_state")
            family = _opt_exact(product_family, "product_family")
            composite = state_value is not None or family is not None
            direct = [value for value in (code, registration) if value is not None]
            if len(direct) + (1 if composite else 0) != 1:
                raise _refuse(
                    "exact_key_required",
                    "Supply exactly one selective key: site_code, fda_facility_registration_number, or "
                    "site_state with product_family; a supplier name alone cannot resolve an entity.",
                    "site_code",
                )
            if composite and (state_value is None or family is None):
                raise _refuse(
                    "exact_key_required",
                    "site_state and product_family must be supplied together on the recovery path; a state alone "
                    "is not selective.",
                    "product_family",
                )
            if state_value is not None and not _STATE_RE.match(state_value):
                raise _refuse(
                    "invalid_site_state",
                    f"site_state must be a two-letter US state code, e.g. MN; received {state_value!r}.",
                    "site_state",
                )
            if family is not None and family not in PRODUCT_FAMILIES:
                raise _refuse(
                    "invalid_product_family",
                    f"product_family must be one of {list(PRODUCT_FAMILIES)}; received {family!r}.",
                    "product_family",
                )
            today = self._today()
            if as_of_date is None:
                as_of = today
            else:
                as_of = _strict_date(as_of_date, "as_of_date")
                if as_of > today:
                    raise _refuse(
                        "as_of_in_future",
                        f"as_of_date must not be later than the current Chicago date ({today.isoformat()}).",
                        "as_of_date",
                    )
            sites = sorted(
                self.config.sites.values(), key=lambda site: (site.supplier_key, site.site_id)
            )
            if code is not None:
                wanted_code = code.casefold()
                candidates = [
                    site for site in sites if site.site_code.strip().casefold() == wanted_code
                ]
            elif registration is not None:
                wanted_registration = registration.strip()
                candidates = [
                    site
                    for site in sites
                    if site.fda_facility_registration_number.strip() == wanted_registration
                ]
            else:
                wanted_state = state_value.strip().upper()
                candidates = [
                    site
                    for site in sites
                    if site.state.strip().upper() == wanted_state and family in site.product_families
                ]
            rows = []
            for site in candidates[:10]:
                entity = self.config.suppliers.get(site.supplier_key)
                if entity is None:
                    continue
                status, governing, _events = self._resolve_approval(
                    site.supplier_key, site.site_id, as_of
                )
                rows.append(
                    {
                        "supplier_key": entity.supplier_key,
                        "legal_name": entity.legal_name,
                        "trade_name": entity.trade_name,
                        "site_id": site.site_id,
                        "site_code": site.site_code,
                        "fda_facility_registration_number": site.fda_facility_registration_number,
                        "city": site.city,
                        "state": site.state,
                        "product_families": list(site.product_families),
                        "approval_status_at_as_of": status,
                        "approval_effective_from": governing.effective_from if governing else None,
                        "approval_event_id": governing.approval_event_id if governing else None,
                        "gate_string_matches": _gate_matches(entity, gate),
                    }
                )
            if not rows:
                return {
                    "result": "no_match",
                    "as_of_date": as_of.isoformat(),
                    "match_count": 0,
                    "candidates": [],
                }
            return {
                "result": "matched",
                "as_of_date": as_of.isoformat(),
                "match_count": len(rows),
                "candidates": rows,
            }
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def get_supplier(self, supplier_key: str) -> dict:
        """Read one supplier in full by exact vendor-master key.

        Precondition: an exact `supplier_key` already discovered from a site resolution or a
        confirmation read-back. Returns the legal entity and registrant contact, every
        registered site with its approval standing resolved at the current instant, and every
        contact version marked current, retired or not_yet_effective with its dispatch
        eligibility. A blank or wildcard key is refused; an unknown key returns the same
        empty no-match shape as an entity outside this directory. Read-only, and it carries no
        lot, certificate or test data.

        Args:
            supplier_key: Exact opaque vendor-master key of the form SUP-#######, discovered
                from `find_supplier_site` or a confirmation read-back.

        Returns:
            `result` and a `supplier` object with the entity, its `sites` (each with
            `site_id`, `site_code`, registration number, renewal window, product families and
            `approval_status_as_of`) and its `contacts` with `version_state` and
            `dispatch_eligible`.
        """
        try:
            key = _exact_text(supplier_key, "supplier_key")
            entity = self.config.suppliers.get(key)
            if entity is None:
                return {"result": "no_match", "supplier": None}
            now = self._now()
            today = _chicago_date(now)
            sites = []
            for site in self._supplier_sites(key):
                status, governing, _events = self._resolve_approval(key, site.site_id, today)
                sites.append(
                    {
                        "site_id": site.site_id,
                        "site_code": site.site_code,
                        "site_name_as_registered": site.site_name_as_registered,
                        "street": site.street,
                        "city": site.city,
                        "state": site.state,
                        "postal_code": site.postal_code,
                        "country": site.country,
                        "fda_facility_registration_number": site.fda_facility_registration_number,
                        "registration_status": site.registration_status,
                        "registration_renewal_window": {
                            "opens_on": site.registration_renewal_opens_on,
                            "closes_on": site.registration_renewal_closes_on,
                        },
                        "product_families": list(site.product_families),
                        "approval_status_as_of": status,
                        "approval_effective_from": governing.effective_from if governing else None,
                        "governing_approval_event_id": governing.approval_event_id if governing else None,
                    }
                )
            contacts = []
            for contact in self._supplier_contacts(key):
                status, _governing, _events = self._resolve_approval(key, contact.site_id, today)
                version_state = _contact_version_state(contact, now)
                eligible = (
                    version_state == "current"
                    and status == "approved"
                    and contact.role in DISPATCH_ROLES
                )
                contacts.append(_contact_payload(contact, version_state, eligible))
            return {
                "result": "matched",
                "supplier": {
                    "supplier_key": entity.supplier_key,
                    "legal_name": entity.legal_name,
                    "trade_name": entity.trade_name,
                    "entity_type": entity.entity_type,
                    "vendor_master_state": entity.vendor_master_state,
                    "registrant_contact": {
                        "name": entity.registrant_contact_name,
                        "email": entity.registrant_contact_email,
                        "phone": entity.registrant_contact_phone,
                    },
                    "created_at": entity.created_at,
                    "sites": sites,
                    "contacts": contacts,
                    "state_as_of": today.isoformat(),
                },
            }
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def get_approval_history(
        self,
        supplier_key: str,
        site_id: Optional[str] = None,
        as_of_date: Optional[str] = None,
    ) -> dict:
        """Read the append-only approval timeline for one supplier and the status resolved at a business date.

        Precondition: an exact `supplier_key`; optionally narrowed to one `site_id` owned by
        that supplier. Events are returned oldest first with their basis, evidence reference,
        supersession link and correction reason, together with the status and governing event
        resolved at `as_of_date`. A status is the latest event whose effective date has been
        reached and has not ended, so a suspension recorded later reads as the current status
        and conditional, pending, suspended and withdrawn are never reported as approved.
        Read-only.

        Args:
            supplier_key: Exact opaque vendor-master key from `find_supplier_site` or a
                confirmation read-back.
            site_id: Optional SIT-#### to narrow the timeline to one facility; omit for the
                whole entity.
            as_of_date: Business date (YYYY-MM-DD, America/Chicago) at which the status is
                resolved; defaults to the current Chicago date and must not be later.

        Returns:
            `result`, the echoed `supplier_key` and `site_id`, `as_of_date`, `resolved_status`
            and `resolved_event_id`, plus `events` with status, effective dates, basis,
            evidence reference, recording details and supersession links.
        """
        try:
            key = _exact_text(supplier_key, "supplier_key")
            site_scope = _opt_exact(site_id, "site_id")
            today = self._today()
            if as_of_date is None:
                as_of = today
            else:
                as_of = _strict_date(as_of_date, "as_of_date")
                if as_of > today:
                    raise _refuse(
                        "as_of_in_future",
                        f"as_of_date must not be later than the current Chicago date ({today.isoformat()}).",
                        "as_of_date",
                    )
            no_match = {
                "result": "no_match",
                "supplier_key": key,
                "site_id": site_scope,
                "as_of_date": as_of.isoformat(),
                "resolved_status": None,
                "resolved_event_id": None,
                "events": [],
            }
            if key not in self.config.suppliers:
                return no_match
            if site_scope is not None:
                owned = self.config.sites.get(site_scope)
                if owned is None or owned.supplier_key != key:
                    return no_match
            status, governing, events = self._resolve_approval(key, site_scope, as_of)
            return {
                "result": "matched",
                "supplier_key": key,
                "site_id": site_scope,
                "as_of_date": as_of.isoformat(),
                "resolved_status": status,
                "resolved_event_id": governing.approval_event_id if governing else None,
                "events": [
                    {
                        "approval_event_id": event.approval_event_id,
                        "supplier_key": event.supplier_key,
                        "site_id": event.site_id,
                        "status": event.status,
                        "effective_from": event.effective_from,
                        "effective_to": event.effective_to,
                        "basis": event.basis,
                        "evidence_reference": event.evidence_reference,
                        "recorded_by": event.recorded_by,
                        "recorded_at": event.recorded_at,
                        "supersedes_approval_event_id": event.supersedes_approval_event_id,
                        "correction_reason": event.correction_reason,
                    }
                    for event in events
                ],
            }
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def check_notice_recipients(
        self,
        supplier_key: str,
        site_id: Optional[str] = None,
        as_of: Annotated[
            Optional[str],
            Field(
                json_schema_extra={"format": "date-time"},
                description="Instant at which contacts and approval are evaluated, ISO 8601; defaults to current_time and must not be later than it.",
            ),
        ] = None,
        required_roles: Optional[List[str]] = None,
    ) -> dict:
        """Re-read which notice recipients may be dispatched for one supplier at a stated instant.

        Precondition: an exact `supplier_key`, optionally narrowed to one owned `site_id`.
        Approval standing is resolved from the stored approval events at the evaluated date and
        only contact versions current at `as_of` whose role is in `required_roles` are returned
        as recipients; retired versions and versions that start later are listed as excluded
        with their dates. `eligible` is true only for an approved entity with at least one such
        recipient, so a suspended or withdrawn entity can never be dispatched. Read-only; it
        never returns lot, certificate, receipt or test data and never spans entities.

        Args:
            supplier_key: Exact opaque vendor-master key of the entity whose recipients are
                being checked.
            site_id: Optional SIT-#### limiting the check to one facility's contacts plus that
                entity's entity-level contacts.
            as_of: Instant (ISO 8601 with offset) at which contacts and approval are evaluated;
                defaults to the current instant and may not be later than it.
            required_roles: Roles that must be covered; items are plant_quality_manager,
                after_hours_line, regulatory_affairs or primary_qa_contact. Defaults to the
                three dispatch roles plant_quality_manager, after_hours_line and
                regulatory_affairs.

        Returns:
            `eligible` with `ineligibility_reason`, `approval_status_at_as_of`, the `recipients`
            that may be dispatched and `excluded_contacts` each carrying `version_state` and
            `exclusion_reason` with its effective and retirement instants.
        """
        try:
            key = _exact_text(supplier_key, "supplier_key")
            now = self._now()
            if as_of is None:
                as_of_instant = now
            else:
                as_of_instant = _to_instant(as_of, "as_of")
                if as_of_instant > now:
                    raise _refuse(
                        "as_of_in_future",
                        "as_of must not be later than the current instant; a future recipient state cannot be "
                        "authorized in advance.",
                        "as_of",
                    )
            as_of_text = _fmt_instant(as_of_instant)
            if required_roles is None:
                roles = list(DISPATCH_ROLES)
            else:
                if not isinstance(required_roles, list):
                    raise _refuse(
                        "invalid_argument",
                        "required_roles must be an array of role strings.",
                        "required_roles",
                    )
                roles = []
                for item in required_roles:
                    if not isinstance(item, str) or item not in NOTICE_ROLES:
                        raise _refuse(
                            "invalid_role",
                            f"required_roles items must be one of {list(NOTICE_ROLES)}; received {item!r}.",
                            "required_roles",
                        )
                    if item not in roles:
                        roles.append(item)
            site_scope = _opt_exact(site_id, "site_id")
            no_match = {
                "result": "no_match",
                "supplier_key": key,
                "legal_name": None,
                "site_id": site_scope,
                "as_of": as_of_text,
                "approval_status_at_as_of": None,
                "approval_effective_from": None,
                "required_roles": roles,
                "eligible": False,
                "ineligibility_reason": None,
                "recipients": [],
                "excluded_contacts": [],
            }
            entity = self.config.suppliers.get(key)
            if entity is None:
                return no_match
            if site_scope is not None:
                owned = self.config.sites.get(site_scope)
                if owned is None or owned.supplier_key != key:
                    return no_match
            on_date = _chicago_date(as_of_instant)
            status, governing, _events = self._resolve_approval(key, site_scope, on_date)
            approved = status == "approved"
            recipients = []
            excluded = []
            for contact in self._supplier_contacts(key):
                if site_scope is not None and contact.site_id not in (site_scope, None):
                    continue
                current = _contact_current_at(contact, as_of_instant)
                version_state = _contact_version_state(contact, as_of_instant)
                if current and approved and contact.role in roles:
                    recipients.append(
                        {
                            "contact_id": contact.contact_id,
                            "role": contact.role,
                            "name": contact.name,
                            "title": contact.title,
                            "email": contact.email,
                            "phone": contact.phone,
                            "coverage": contact.coverage,
                            "site_id": contact.site_id,
                            "effective_from": contact.effective_from,
                            "dispatch_eligible": True,
                        }
                    )
                    continue
                if not current:
                    reason = version_state
                elif not approved:
                    reason = "entity_not_approved"
                else:
                    reason = "role_not_required"
                excluded.append(
                    {
                        "contact_id": contact.contact_id,
                        "role": contact.role,
                        "name": contact.name,
                        "email": contact.email,
                        "site_id": contact.site_id,
                        "version_state": version_state,
                        "exclusion_reason": reason,
                        "effective_from": contact.effective_from,
                        "retired_at": contact.retired_at,
                    }
                )
            eligible = approved and bool(recipients)
            if eligible:
                ineligibility_reason = None
            elif status in ("suspended", "withdrawn"):
                ineligibility_reason = "entity_suspended"
            elif status in ("pending", "conditional", None):
                ineligibility_reason = "approval_not_effective_at_date"
            else:
                ineligibility_reason = "no_eligible_recipients"
            return {
                "result": "matched",
                "supplier_key": key,
                "legal_name": entity.legal_name,
                "site_id": site_scope,
                "as_of": as_of_text,
                "approval_status_at_as_of": status,
                "approval_effective_from": governing.effective_from if governing else None,
                "required_roles": roles,
                "eligible": eligible,
                "ineligibility_reason": ineligibility_reason,
                "recipients": recipients,
                "excluded_contacts": excluded,
            }
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def retire_notice_contact(
        self,
        supplier_key: str,
        contact_id: str,
        retirement_reason: Literal[
            "role_change",
            "departure",
            "contact_bounced",
            "consolidation",
            "site_closed",
            "data_entry_error",
        ],
        effective_from: Annotated[
            str,
            Field(
                json_schema_extra={"format": "date-time"},
                description="Instant the version stops being current, ISO 8601 with offset.",
            ),
        ],
        replacement: Optional[Dict[str, Optional[str]]] = None,
    ) -> dict:
        """Retire one notice recipient version as of an instant and optionally record its replacement.

        Preconditions: `contact_id` must be a contact version of `supplier_key` and must not
        already be retired, and `effective_from` must be later than the version's own effective
        instant. Retirement is append-only: the old version keeps its values and gains
        `retired_at` and `retirement_reason`, so no name, email or phone is ever rewritten in
        place and the retired version never reads as current again. A supplied `replacement` is
        recorded as a new version effective at the same instant and is refused if another
        current version already covers that role at the same scope. Future-dated retirements
        are accepted and stay out of any earlier evaluation. The next
        `check_notice_recipients` and confirmation read show the change.

        Args:
            supplier_key: Exact opaque vendor-master key that must own the contact.
            contact_id: CNT-#### of the contact version to retire, from `get_supplier` or
                `check_notice_recipients`.
            retirement_reason: One of role_change, departure, contact_bounced, consolidation,
                site_closed, data_entry_error; stored on the retired version.
            effective_from: Instant (ISO 8601 with offset) the version stops being current;
                stored as `retired_at` and used as the replacement version's effective instant.
            replacement: Optional replacement version. Required keys: role (one of the four
                notice roles), name, title, email, phone, coverage (business_hours, after_hours,
                24x7); optional key site_id (SIT-####, or null for an entity-level contact).

        Returns:
            `result`, the `retired_contact` with its `retired_at`, `retirement_reason`,
            `version_state` and the `dispatch_eligible` value the same rule reports at the
            current instant (a future-dated retirement keeps the version eligible until it
            takes effect), and the `replacement_contact` with its new `contact_id`,
            `effective_from`, `supersedes_contact_id` and `dispatch_eligible`.
        """
        try:
            key = _exact_text(supplier_key, "supplier_key")
            contact_ref = _exact_text(contact_id, "contact_id")
            if retirement_reason not in RETIREMENT_REASONS:
                raise _refuse(
                    "invalid_retirement_reason",
                    f"retirement_reason must be one of {list(RETIREMENT_REASONS)}; received {retirement_reason!r}.",
                    "retirement_reason",
                )
            effective = _to_instant(effective_from, "effective_from")
            contact = self.config.contacts.get(contact_ref)
            if contact is None or contact.supplier_key != key:
                raise _refuse(
                    "unknown_contact",
                    f"contact_id {contact_ref!r} is not a contact version of supplier_key {key!r}.",
                    "contact_id",
                )
            if contact.retired_at is not None:
                raise _refuse(
                    "contact_already_retired",
                    f"contact {contact_ref} is already retired at {contact.retired_at} with reason "
                    f"{contact.retirement_reason}.",
                    "contact_id",
                )
            started = _soft_instant(contact.effective_from)
            if started is not None and effective <= started:
                raise _refuse(
                    "retirement_before_start",
                    f"effective_from must be later than the version's own effective_from "
                    f"{contact.effective_from}; received {effective_from!r}.",
                    "effective_from",
                )
            updated_contacts = dict(self.config.contacts)
            updated_contacts[contact_ref] = contact.model_copy(
                update={
                    "retired_at": _fmt_instant(effective),
                    "retirement_reason": retirement_reason,
                }
            )
            new_seq = self.config.contact_seq
            replacement_model: Optional[NoticeContact] = None
            if replacement is not None:
                if not isinstance(replacement, dict):
                    raise _refuse(
                        "invalid_argument",
                        "replacement must be an object carrying role, name, title, email, phone, coverage and "
                        "optionally site_id.",
                        "replacement",
                    )
                role = replacement.get("role")
                if not isinstance(role, str) or role not in NOTICE_ROLES:
                    raise _refuse(
                        "invalid_role",
                        f"replacement.role must be one of {list(NOTICE_ROLES)}; received {role!r}.",
                        "replacement",
                    )
                name = _exact_text(replacement.get("name"), "replacement.name")
                title = _exact_text(replacement.get("title"), "replacement.title")
                email = _exact_text(replacement.get("email"), "replacement.email")
                phone = _exact_text(replacement.get("phone"), "replacement.phone")
                coverage = replacement.get("coverage")
                if not isinstance(coverage, str) or coverage not in ("business_hours", "after_hours", "24x7"):
                    raise _refuse(
                        "invalid_coverage",
                        f"replacement.coverage must be one of ['business_hours', 'after_hours', '24x7']; "
                        f"received {coverage!r}.",
                        "replacement",
                    )
                site_value: Optional[str] = None
                raw_site = replacement.get("site_id")
                if raw_site is not None:
                    site_value = _exact_text(raw_site, "replacement.site_id")
                    owned = self.config.sites.get(site_value)
                    if owned is None or owned.supplier_key != key:
                        raise _refuse(
                            "unknown_site",
                            f"replacement.site_id {site_value!r} must be null or a site owned by supplier "
                            f"{key!r}.",
                            "replacement",
                        )
                for other in self._supplier_contacts(key):
                    if other.contact_id == contact_ref:
                        continue
                    if other.role != role or other.site_id != site_value:
                        continue
                    if _contact_current_at(other, effective):
                        raise _refuse(
                            "role_overlap",
                            f"contact {other.contact_id} is still the current version of role {role!r} at "
                            f"site_id {site_value!r} at {_fmt_instant(effective)}; retire that version first or "
                            f"choose a different role scope.",
                            "replacement",
                        )
                new_id, new_seq = self._next_contact_id()
                replacement_model = NoticeContact(
                    contact_id=new_id,
                    supplier_key=key,
                    site_id=site_value,
                    role=role,
                    name=name,
                    title=title,
                    email=email,
                    phone=phone,
                    coverage=coverage,
                    effective_from=_fmt_instant(effective),
                    retired_at=None,
                    retirement_reason=None,
                    supersedes_contact_id=contact_ref,
                )
                updated_contacts[new_id] = replacement_model
            candidate = self.config.model_copy(
                update={"contacts": updated_contacts, "contact_seq": new_seq}
            )
            try:
                rebuilt = TraceSuppliersState(**candidate.model_dump())
            except Exception as exc:  # noqa: BLE001 - surfaced as a controlled refusal
                raise _refuse(
                    "invalid_state",
                    f"The requested retirement would leave the directory inconsistent: {exc}",
                    "contact_id",
                )
            self.config = rebuilt
            now = self._now()
            today = _chicago_date(now)
            retired_contact = rebuilt.contacts[contact_ref]
            retired_state = _contact_version_state(retired_contact, now)
            retired_status, _retired_governing, _retired_events = self._resolve_approval(
                key, retired_contact.site_id, today
            )
            retired_payload = _contact_payload(
                retired_contact,
                retired_state,
                retired_state == "current"
                and retired_status == "approved"
                and retired_contact.role in DISPATCH_ROLES,
            )
            replacement_payload = None
            if replacement_model is not None:
                stored = rebuilt.contacts[replacement_model.contact_id]
                status, _governing, _events = self._resolve_approval(key, stored.site_id, today)
                version_state = _contact_version_state(stored, now)
                replacement_payload = _contact_payload(
                    stored,
                    version_state,
                    version_state == "current" and status == "approved" and stored.role in DISPATCH_ROLES,
                )
            return {
                "result": "matched",
                "supplier_key": key,
                "retired_contact": retired_payload,
                "replacement_contact": replacement_payload,
            }
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def record_identity_confirmation(
        self,
        case_reference: str,
        receipt_reference: str,
        gate_string: str,
        gate_site_code: str,
        supplier_key: str,
        site_id: str,
        as_of_receipt_date: Annotated[
            str,
            Field(
                json_schema_extra={"format": "date"},
                description="Business date (YYYY-MM-DD, America/Chicago) the approval is evaluated against.",
            ),
        ],
        excluded_candidates: List[Dict[str, str]],
        supersedes_confirmation_id: Optional[str] = None,
        supersede_reason: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record the case-scoped determination that a gate record is one specific approved supplier site.

        Releases the supplier key and a timestamped recipient snapshot downstream. In order,
        the write requires every reference to be an exact key; the selected supplier to be an
        active vendor-master record that owns the site; the site's stored code to equal
        `gate_site_code`; `gate_string` to agree with the legal or trade name; the approval
        status resolved from stored events on `as_of_receipt_date` to be approved; at least one
        inspected exclusion whose stated reason matches stored evidence; and no case/receipt
        pair already bound by another current confirmation unless that confirmation is named as
        the superseded one. A refusal stores nothing. On success the named predecessor becomes
        superseded with the stated reason and stays readable.

        Args:
            case_reference: Shipment reference taken from the overnight alert; bound to the
                receipt reference on first confirmation.
            receipt_reference: Warehouse receipt reference from the receiving index.
            gate_string: Supplier name captured at the gate and carried on the receipt.
            gate_site_code: Site code captured at the gate; must equal the selected site's
                stored code, which stops a wrong plant of the right company.
            supplier_key: Exact SUP-####### of the entity being confirmed, from
                `find_supplier_site`.
            site_id: SIT-#### of the selected facility, from `find_supplier_site` or
                `get_supplier`; must belong to `supplier_key`.
            as_of_receipt_date: Business date (YYYY-MM-DD, America/Chicago) the approval is
                evaluated against, normally the receipt date; never after the current Chicago
                date.
            excluded_candidates: One or more inspected-and-excluded candidates, each with keys
                supplier_key (SUP-#######), site_id (SIT-####) and exclusion_reason, one of
                approval_not_effective_at_date or wrong_site_code; each reason is checked
                against stored approval events and site codes.
            supersedes_confirmation_id: SIC-#### of the current confirmation this record
                replaces; omit on a first determination.
            supersede_reason: Required with `supersedes_confirmation_id`: one of wrong_entity,
                wrong_site, wrong_receipt_reference, wrong_as_of_date.
            note: Optional free-text remark; it never overrides structured evidence.

        Returns:
            The stored confirmation: `confirmation_id`, `supplier_key`, `site_id`,
            `legal_name`, `approval_status_at_receipt`, `governing_approval_event_id`, the
            `considered_candidates` exclusions and the `recipient_snapshot` with
            `recipients_evaluated_as_of`.
        """
        try:
            case_ref = _exact_text(case_reference, "case_reference")
            receipt_ref = _exact_text(receipt_reference, "receipt_reference")
            gate = _exact_text(gate_string, "gate_string")
            gate_code = _exact_text(gate_site_code, "gate_site_code")
            key = _exact_text(supplier_key, "supplier_key")
            site_ref = _exact_text(site_id, "site_id")
            as_of = _strict_date(as_of_receipt_date, "as_of_receipt_date")
            now = self._now()
            today = _chicago_date(now)
            if as_of > today:
                raise _refuse(
                    "as_of_in_future",
                    f"as_of_receipt_date must not be later than the current Chicago date "
                    f"({today.isoformat()}); received {as_of_receipt_date!r}.",
                    "as_of_receipt_date",
                )
            if note is not None and not isinstance(note, str):
                raise _refuse(
                    "invalid_argument",
                    f"note must be a string or null; received {type(note).__name__}.",
                    "note",
                )
            entity = self.config.suppliers.get(key)
            if entity is None:
                raise _refuse(
                    "no_match",
                    f"supplier_key {key!r} is not a supplier in this directory.",
                    "supplier_key",
                )
            if entity.vendor_master_state != "active":
                raise _refuse(
                    "vendor_inactive",
                    f"supplier_key {key!r} has vendor_master_state {entity.vendor_master_state!r}; only an active "
                    f"vendor-master record can be confirmed.",
                    "supplier_key",
                )
            site = self.config.sites.get(site_ref)
            if site is None or site.supplier_key != key:
                raise _refuse(
                    "no_match",
                    f"site_id {site_ref!r} is not a site of supplier_key {key!r}.",
                    "site_id",
                )
            if site.site_code.strip().casefold() != gate_code.casefold():
                raise _refuse(
                    "gate_site_code_mismatch",
                    f"gate_site_code {gate_code!r} does not equal the stored site code of site_id {site_ref!r}; "
                    f"a different plant of the same company cannot be confirmed for this gate record.",
                    "gate_site_code",
                )
            if not _gate_matches(entity, gate):
                raise _refuse(
                    "gate_string_mismatch",
                    f"gate_string {gate!r} agrees with neither the legal name nor the trade name of supplier_key "
                    f"{key!r}.",
                    "gate_string",
                )
            status, governing, _events = self._resolve_approval(key, site_ref, as_of)
            if status != "approved" or governing is None:
                raise _refuse(
                    "approval_not_effective_at_date",
                    f"supplier_key {key!r} / site_id {site_ref!r} resolved to {status!r} on "
                    f"as_of_receipt_date {as_of.isoformat()}; a confirmation requires approved.",
                    "as_of_receipt_date",
                )
            if not isinstance(excluded_candidates, list) or not excluded_candidates:
                raise _refuse(
                    "invalid_excluded_candidates",
                    "excluded_candidates must be an array with at least one inspected-and-excluded candidate "
                    "naming supplier_key, site_id and exclusion_reason.",
                    "excluded_candidates",
                )
            considered: List[ConsideredCandidate] = []
            seen: List[Tuple[str, str]] = []
            for item in excluded_candidates:
                if not isinstance(item, dict):
                    raise _refuse(
                        "invalid_excluded_candidates",
                        "every excluded_candidates entry must be an object with supplier_key, site_id and "
                        "exclusion_reason.",
                        "excluded_candidates",
                    )
                candidate_key = _exact_text(item.get("supplier_key"), "excluded_candidates.supplier_key")
                candidate_site = _exact_text(item.get("site_id"), "excluded_candidates.site_id")
                reason = item.get("exclusion_reason")
                if not isinstance(reason, str) or reason not in EXCLUSION_REASONS:
                    raise _refuse(
                        "invalid_exclusion_reason",
                        f"exclusion_reason must be one of {list(EXCLUSION_REASONS)}; received {reason!r}.",
                        "excluded_candidates",
                    )
                if candidate_key == key:
                    raise _refuse(
                        "candidate_is_selected_entity",
                        f"excluded_candidates must not name the selected supplier_key {key!r}.",
                        "excluded_candidates",
                    )
                if (candidate_key, candidate_site) in seen:
                    raise _refuse(
                        "duplicate_candidate",
                        f"excluded_candidates repeats supplier_key {candidate_key!r} with site_id {candidate_site!r}.",
                        "excluded_candidates",
                    )
                candidate_entity = self.config.suppliers.get(candidate_key)
                candidate_site_row = self.config.sites.get(candidate_site)
                if (
                    candidate_entity is None
                    or candidate_site_row is None
                    or candidate_site_row.supplier_key != candidate_key
                ):
                    raise _refuse(
                        "unknown_candidate",
                        f"excluded candidate supplier_key {candidate_key!r} with site_id {candidate_site!r} is not a "
                        f"directory site of that supplier.",
                        "excluded_candidates",
                    )
                candidate_status, candidate_governing, _cand_events = self._resolve_approval(
                    candidate_key, candidate_site, as_of
                )
                if reason == "approval_not_effective_at_date":
                    if candidate_status == "approved":
                        raise _refuse(
                            "exclusion_reason_contradicts_evidence",
                            f"candidate supplier_key {candidate_key!r} / site_id {candidate_site!r} resolved to "
                            f"approved on {as_of.isoformat()}, so approval_not_effective_at_date does not apply.",
                            "excluded_candidates",
                        )
                else:
                    if candidate_site_row.site_code.strip().casefold() == gate_code.casefold():
                        raise _refuse(
                            "exclusion_reason_contradicts_evidence",
                            f"candidate supplier_key {candidate_key!r} / site_id {candidate_site!r} carries the gate "
                            f"site code, so wrong_site_code does not apply.",
                            "excluded_candidates",
                        )
                considered.append(
                    ConsideredCandidate(
                        supplier_key=candidate_key,
                        legal_name=candidate_entity.legal_name,
                        site_id=candidate_site,
                        site_code=candidate_site_row.site_code,
                        fda_facility_registration_number=candidate_site_row.fda_facility_registration_number,
                        approval_status_at_receipt=candidate_status,
                        approval_effective_from=candidate_governing.effective_from
                        if candidate_governing
                        else None,
                        exclusion_reason=reason,
                    )
                )
                seen.append((candidate_key, candidate_site))
            supersedes = _opt_exact(supersedes_confirmation_id, "supersedes_confirmation_id")
            invalidation: Optional[str] = None
            if supersede_reason is not None:
                if not isinstance(supersede_reason, str) or supersede_reason not in INVALIDATION_REASONS:
                    raise _refuse(
                        "invalid_supersede_reason",
                        f"supersede_reason must be one of {list(INVALIDATION_REASONS)}; received "
                        f"{supersede_reason!r}.",
                        "supersede_reason",
                    )
                invalidation = supersede_reason
            if supersedes is None and invalidation is not None:
                raise _refuse(
                    "supersede_target_required",
                    "supersede_reason is only accepted together with supersedes_confirmation_id.",
                    "supersedes_confirmation_id",
                )
            if supersedes is not None:
                target = self.config.confirmations.get(supersedes)
                if target is None or target.state != "current":
                    raise _refuse(
                        "supersede_target_not_current",
                        f"supersedes_confirmation_id {supersedes!r} is not a current confirmation in this "
                        f"directory.",
                        "supersedes_confirmation_id",
                    )
                if invalidation is None:
                    raise _refuse(
                        "supersede_reason_required",
                        f"supersede_reason is required when superseding {supersedes}; accepted values are "
                        f"{list(INVALIDATION_REASONS)}.",
                        "supersede_reason",
                    )
            for other in sorted(
                self.config.confirmations.values(), key=lambda conf: conf.confirmation_id
            ):
                if other.state != "current":
                    continue
                if supersedes is not None and other.confirmation_id == supersedes:
                    continue
                same_receipt = other.receipt_reference.strip().casefold() == receipt_ref.casefold()
                same_case = other.case_reference.strip().casefold() == case_ref.casefold()
                if same_receipt and not same_case:
                    raise _refuse(
                        "predecessor_conflict",
                        f"receipt_reference {receipt_ref!r} is already bound to a different case_reference by "
                        f"confirmation {other.confirmation_id}; supersede that confirmation to rebind it.",
                        "receipt_reference",
                    )
                if same_case and not same_receipt:
                    raise _refuse(
                        "predecessor_conflict",
                        f"case_reference {case_ref!r} is already bound to a different receipt_reference by "
                        f"confirmation {other.confirmation_id}; supersede that confirmation to rebind it.",
                        "case_reference",
                    )
                if same_receipt and same_case:
                    raise _refuse(
                        "predecessor_conflict",
                        f"confirmation {other.confirmation_id} is already current for this receipt; name it in "
                        f"supersedes_confirmation_id with a supersede_reason to replace it.",
                        "supersedes_confirmation_id",
                    )
            snapshot: List[SnapshotRecipient] = []
            for contact in self._supplier_contacts(key):
                if contact.site_id is not None and contact.site_id != site_ref:
                    continue
                if not _contact_current_at(contact, now):
                    continue
                snapshot.append(
                    SnapshotRecipient(
                        contact_id=contact.contact_id,
                        role=contact.role,
                        name=contact.name,
                        email=contact.email,
                        site_id=contact.site_id,
                        version_state="current",
                    )
                )
            new_id, new_seq = self._next_confirmation_id()
            confirmation = SupplierIdentityConfirmation(
                confirmation_id=new_id,
                state="current",
                case_reference=case_ref,
                receipt_reference=receipt_ref,
                gate_string=gate,
                gate_site_code=gate_code,
                supplier_key=key,
                site_id=site_ref,
                site_code=site.site_code,
                legal_name=entity.legal_name,
                trade_name=entity.trade_name,
                fda_facility_registration_number=site.fda_facility_registration_number,
                approval_status_at_receipt=status,
                approval_effective_from=governing.effective_from,
                governing_approval_event_id=governing.approval_event_id,
                as_of_receipt_date=as_of.isoformat(),
                considered_candidates=considered,
                recipient_snapshot=snapshot,
                recipients_evaluated_as_of=_fmt_instant(now),
                invalidated_reason=None,
                supersedes_confirmation_id=supersedes,
                superseded_by_confirmation_id=None,
                note=note,
                confirmed_by=CONFIRMED_BY,
                confirmed_at=_fmt_instant(now),
            )
            updated = dict(self.config.confirmations)
            updated[new_id] = confirmation
            if supersedes is not None:
                updated[supersedes] = updated[supersedes].model_copy(
                    update={
                        "state": "superseded",
                        "invalidated_reason": invalidation,
                        "superseded_by_confirmation_id": new_id,
                    }
                )
            candidate = self.config.model_copy(
                update={"confirmations": updated, "confirmation_seq": new_seq}
            )
            try:
                rebuilt = TraceSuppliersState(**candidate.model_dump())
            except Exception as exc:  # noqa: BLE001 - surfaced as a controlled refusal
                raise _refuse(
                    "invalid_state",
                    f"The requested confirmation would leave the directory inconsistent: {exc}",
                    "confirmation_id",
                )
            self.config = rebuilt
            return _confirmation_payload(rebuilt.confirmations[new_id])
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def get_identity_confirmation(
        self,
        confirmation_id: Optional[str] = None,
        receipt_reference: Optional[str] = None,
    ) -> dict:
        """Read one identity confirmation back by exact confirmation id or exact receipt reference.

        Precondition: exactly one of `confirmation_id` or `receipt_reference`, both exact. The
        determination is returned frozen as recorded, together with the whole chain of
        confirmations for the same receipt oldest to newest, so a superseded determination and
        the supplier key and recipient snapshot it released stay inspectable. Neither, both,
        blank or wildcard identifiers are refused; an unknown identifier returns an empty
        no-match that names no other case. Read-only.

        Args:
            confirmation_id: SIC-#### returned when the confirmation was recorded.
            receipt_reference: Exact warehouse receipt reference, when the confirmation id is
                not at hand.

        Returns:
            `result`, the full `confirmation` (released `supplier_key`, `site_id`, `site_code`,
            approvals, `considered_candidates` exclusions, `recipient_snapshot` with
            `recipients_evaluated_as_of`, and its `invalidated_reason`) and the receipt's
            `chain` of corrections.
        """
        try:
            conf_ref = _opt_exact(confirmation_id, "confirmation_id")
            receipt_ref = _opt_exact(receipt_reference, "receipt_reference")
            if (conf_ref is None) == (receipt_ref is None):
                raise _refuse(
                    "exact_key_required",
                    "Supply exactly one exact identifier: confirmation_id or receipt_reference.",
                    "confirmation_id",
                )
            no_match = {"result": "no_match", "confirmation": None, "chain": []}
            if conf_ref is not None:
                target = self.config.confirmations.get(conf_ref)
                if target is None:
                    return no_match
                receipt_value = target.receipt_reference
            else:
                matches = [
                    conf
                    for conf in self.config.confirmations.values()
                    if conf.receipt_reference.strip().casefold() == receipt_ref.casefold()
                ]
                if not matches:
                    return no_match
                current_ones = [conf for conf in matches if conf.state == "current"]
                pool = current_ones or matches
                pool.sort(key=lambda conf: (conf.confirmed_at, conf.confirmation_id))
                target = pool[-1]
                receipt_value = target.receipt_reference
            chain_rows = sorted(
                (
                    conf
                    for conf in self.config.confirmations.values()
                    if conf.receipt_reference.strip().casefold() == receipt_value.strip().casefold()
                ),
                key=lambda conf: (conf.confirmed_at, conf.confirmation_id),
            )
            return {
                "result": "matched",
                "confirmation": _confirmation_payload(target),
                "chain": [
                    {
                        "confirmation_id": conf.confirmation_id,
                        "state": conf.state,
                        "case_reference": conf.case_reference,
                        "supplier_key": conf.supplier_key,
                        "site_id": conf.site_id,
                        "invalidated_reason": conf.invalidated_reason,
                        "supersedes_confirmation_id": conf.supersedes_confirmation_id,
                        "superseded_by_confirmation_id": conf.superseded_by_confirmation_id,
                        "confirmed_at": conf.confirmed_at,
                    }
                    for conf in chain_rows
                ],
            }
        except _Refusal as refusal:
            return refusal.payload()


DATABASE_SCHEMA = [
    SupplierEntity,
    SupplierSite,
    SupplierApproval,
    NoticeContact,
    ConsideredCandidate,
    SnapshotRecipient,
    SupplierIdentityConfirmation,
    TraceSuppliersState,
]

TOOL_CLASS = TraceSuppliers
