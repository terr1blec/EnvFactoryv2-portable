"""LeaseRegister: authoritative lease register for Alder Court Apartments."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

SYSTEM_NAME = "LeaseRegister"

LEASE_STATUS = Literal["in force", "expired", "cancelled"]
RENEWAL_STATUS = Literal[
    "awaiting response", "accepted", "declined", "cancelled", "superseded"
]
DECISION_VALUE = Literal["accepted", "declined"]

DOC_DATE = Annotated[str, Field(json_schema_extra={"format": "date"})]


# --------------------------------------------------------------------------
# Reference entities
# --------------------------------------------------------------------------
class Property(BaseModel):
    property_reference: str = Field(description="Stable property key, e.g. AC-ALDER.")
    name: str = Field(description="Property name.")
    address_line1: str = Field(description="Street address.")
    city: str = Field(description="City.")
    state: str = Field(description="Two-letter state code.")
    time_zone: str = Field(description="IANA time zone of the property.")
    currency: str = Field(description="ISO-4217 currency code.")


class Unit(BaseModel):
    unit_code: str = Field(description="Short unit code such as 3B.")
    property_reference: str = Field(description="Owning property key.")
    bedrooms: int = Field(ge=0, description="Bedroom count.")


class Party(BaseModel):
    party_reference: str = Field(description="Stable tenant party key.")
    full_name: str = Field(description="Legal name as on the executed agreement.")
    email_address: str = Field(description="Contact email of record.")


class RentFreeConcession(BaseModel):
    concession_reference: str = Field(description="Stable concession key.")
    lease_reference: str = Field(description="Lease the concession is attached to.")
    concession_code: Literal["RF-TURNOVER"] = Field(
        description="Shared concession category; RF-TURNOVER is an approved rent-free concession."
    )
    approval_status: Literal["approved", "pending", "denied"] = Field(
        description="Approval state of the concession term."
    )
    rent_free_start: str = Field(description="First rent-free calendar date, YYYY-MM-DD.")
    rent_free_end: str = Field(description="Last rent-free calendar date, YYYY-MM-DD.")
    reason: str = Field(description="Short reason text.")
    approved_on: Optional[str] = Field(
        default=None, description="Date the concession was approved, YYYY-MM-DD."
    )


class LeaseAmendment(BaseModel):
    amendment_reference: str = Field(description="Stable amendment key.")
    field_name: str = Field(description="Executed term amended.")
    prior_value: str = Field(description="Superseded value, retained readable.")
    new_value: str = Field(description="Replacement value.")
    effective_date: str = Field(description="Amendment effective date, YYYY-MM-DD.")
    recorded_at: str = Field(description="Registration instant of the amendment.")


class Lease(BaseModel):
    lease_reference: str = Field(description="Stable cross-system lease key.")
    property_reference: str = Field(description="Owning property key.")
    unit_code: str = Field(description="Leased unit code.")
    tenant_name: str = Field(description="Tenant legal name as executed.")
    party_reference: str = Field(description="Stable tenant party key.")
    term_start: str = Field(description="Executed term start date, YYYY-MM-DD.")
    term_end: str = Field(description="Executed term end date, YYYY-MM-DD.")
    monthly_rent: float = Field(ge=0, description="Contractual monthly rent in USD.")
    currency: str = Field(description="Currency of monthly_rent.")
    lease_status: LEASE_STATUS = Field(description="Agreement state.")
    executed_at: str = Field(description="Execution instant, protected.")
    executed_version: str = Field(description="Executed version marker, protected.")
    amendments: List[LeaseAmendment] = Field(
        default_factory=list, description="Append-only amendment history."
    )


class Cancellation(BaseModel):
    reason: str = Field(description="Reason retained verbatim.")
    effective_date: str = Field(description="Effective date as submitted, YYYY-MM-DD.")
    recorded_at: str = Field(description="Registration instant of the cancellation.")


class RetiredDecision(BaseModel):
    decision: DECISION_VALUE = Field(description="The voided decision value.")
    decision_date: str = Field(description="The voided decision date as submitted.")
    evidence_note: Optional[str] = Field(
        default=None, description="Evidence note submitted with the decision."
    )
    recorded_at: str = Field(description="Instant the decision was originally recorded.")
    recorded_after_deadline: Optional[bool] = Field(
        default=None, description="Whether the voided decision was late."
    )
    retired_at: str = Field(description="Instant the decision was voided.")
    retirement_reason: str = Field(description="Reason for voiding, retained verbatim.")
    retirement_effective_date: str = Field(
        description="Effective date of the voiding, as submitted."
    )


class RenewalRecord(BaseModel):
    renewal_reference: str = Field(description="Stable renewal record key.")
    lease_reference: str = Field(description="Parent executed lease key.")
    proposed_term_start: str = Field(description="Proposed term start, YYYY-MM-DD.")
    proposed_term_end: str = Field(description="Proposed term end, YYYY-MM-DD.")
    proposed_monthly_rent: float = Field(ge=0, description="Proposed monthly rent in USD.")
    currency: str = Field(description="Currency of the proposed rent.")
    offer_date: str = Field(description="Date the offer was issued, YYYY-MM-DD.")
    response_deadline: str = Field(
        description="Inclusive tenant decision deadline date, YYYY-MM-DD."
    )
    renewal_status: RENEWAL_STATUS = Field(description="Stored renewal status.")
    decision: Optional[DECISION_VALUE] = Field(
        default=None, description="Active tenant decision, when one is on record."
    )
    decision_date: Optional[str] = Field(
        default=None, description="Decision date as submitted, YYYY-MM-DD."
    )
    decision_evidence_note: Optional[str] = Field(
        default=None, description="Evidence note as submitted."
    )
    decision_recorded_at: Optional[str] = Field(
        default=None, description="Instant the active decision was recorded."
    )
    superseded_by_renewal_reference: Optional[str] = Field(
        default=None, description="Renewal record that superseded this one."
    )
    cancellation: Optional[Cancellation] = Field(
        default=None, description="Cancellation entry, retained append-only."
    )
    decision_history: List[RetiredDecision] = Field(
        default_factory=list, description="Append-only voided decision history."
    )
    recorded_at: str = Field(description="Instant the renewal record was created.")


class RenewalSeason(BaseModel):
    season_reference: str = Field(description="Stable renewal season key.")
    property_reference: str = Field(description="Property the season applies to.")
    offer_window_opens: str = Field(description="Season offer window opening date.")
    decision_deadline: str = Field(description="Building-wide tenant decision deadline.")
    term_expiry_date: str = Field(description="Term end date expiring this season.")


# --------------------------------------------------------------------------
# Main model
# --------------------------------------------------------------------------
def _seed_properties() -> Dict[str, Property]:
    return {
        "AC-ALDER": Property(
            property_reference="AC-ALDER",
            name="Alder Court Apartments",
            address_line1="118 Alder Street",
            city="Providence",
            state="RI",
            time_zone="America/New_York",
            currency="USD",
        )
    }


def _seed_units() -> Dict[str, Unit]:
    return {
        "1A": Unit(unit_code="1A", property_reference="AC-ALDER", bedrooms=1),
        "2C": Unit(unit_code="2C", property_reference="AC-ALDER", bedrooms=1),
        "3B": Unit(unit_code="3B", property_reference="AC-ALDER", bedrooms=2),
    }


def _seed_parties() -> Dict[str, Party]:
    return {
        "PTY-3B-VEGA": Party(
            party_reference="PTY-3B-VEGA",
            full_name="Marisol Vega",
            email_address="marisol.vega@example.com",
        ),
        "PTY-2C-VEGA": Party(
            party_reference="PTY-2C-VEGA",
            full_name="Marisol Vega",
            email_address="m.vega.2c@example.com",
        ),
        "PTY-1A-WHITFIELD": Party(
            party_reference="PTY-1A-WHITFIELD",
            full_name="Dana Whitfield",
            email_address="dana.whitfield@example.com",
        ),
    }


def _seed_leases() -> Dict[str, Lease]:
    return {
        "AC-1A-2025": Lease(
            lease_reference="AC-1A-2025",
            property_reference="AC-ALDER",
            unit_code="1A",
            tenant_name="Dana Whitfield",
            party_reference="PTY-1A-WHITFIELD",
            term_start="2025-09-01",
            term_end="2026-08-31",
            monthly_rent=1650.0,
            currency="USD",
            lease_status="cancelled",
            executed_at="2025-08-05T13:00:00Z",
            executed_version="v1",
        ),
        "AC-2C-2025": Lease(
            lease_reference="AC-2C-2025",
            property_reference="AC-ALDER",
            unit_code="2C",
            tenant_name="Marisol Vega",
            party_reference="PTY-2C-VEGA",
            term_start="2025-10-01",
            term_end="2026-09-30",
            monthly_rent=1725.0,
            currency="USD",
            lease_status="in force",
            executed_at="2025-09-12T16:00:00Z",
            executed_version="v1",
        ),
        "AC-3B-2024": Lease(
            lease_reference="AC-3B-2024",
            property_reference="AC-ALDER",
            unit_code="3B",
            tenant_name="Marisol Vega",
            party_reference="PTY-3B-VEGA",
            term_start="2024-09-01",
            term_end="2025-08-31",
            monthly_rent=1795.0,
            currency="USD",
            lease_status="expired",
            executed_at="2024-08-14T14:05:00Z",
            executed_version="v1",
        ),
        "AC-3B-2025": Lease(
            lease_reference="AC-3B-2025",
            property_reference="AC-ALDER",
            unit_code="3B",
            tenant_name="Marisol Vega",
            party_reference="PTY-3B-VEGA",
            term_start="2025-09-01",
            term_end="2026-08-31",
            monthly_rent=1850.0,
            currency="USD",
            lease_status="in force",
            executed_at="2025-08-18T15:30:00Z",
            executed_version="v1",
        ),
    }


def _seed_concessions() -> Dict[str, RentFreeConcession]:
    return {
        "RF-AC2C-2025-01": RentFreeConcession(
            concession_reference="RF-AC2C-2025-01",
            lease_reference="AC-2C-2025",
            concession_code="RF-TURNOVER",
            approval_status="pending",
            rent_free_start="2026-08-01",
            rent_free_end="2026-08-31",
            reason="Bathroom ceiling repair displacement in Unit 2C",
            approved_on=None,
        ),
        "RF-AC3B-2025-01": RentFreeConcession(
            concession_reference="RF-AC3B-2025-01",
            lease_reference="AC-3B-2025",
            concession_code="RF-TURNOVER",
            approval_status="approved",
            rent_free_start="2026-06-15",
            rent_free_end="2026-07-14",
            reason="Turnover restoration of Unit 3B",
            approved_on="2025-08-18",
        ),
    }


def _seed_renewals() -> Dict[str, RenewalRecord]:
    return {
        "RN-2026-2C-001": RenewalRecord(
            renewal_reference="RN-2026-2C-001",
            lease_reference="AC-2C-2025",
            proposed_term_start="2026-10-01",
            proposed_term_end="2027-09-30",
            proposed_monthly_rent=1760.0,
            currency="USD",
            offer_date="2026-07-06",
            response_deadline="2026-08-07",
            renewal_status="awaiting response",
            recorded_at="2026-07-06T15:20:00Z",
        ),
        "RN-2026-3B-001": RenewalRecord(
            renewal_reference="RN-2026-3B-001",
            lease_reference="AC-3B-2025",
            proposed_term_start="2026-09-01",
            proposed_term_end="2027-08-31",
            proposed_monthly_rent=1950.0,
            currency="USD",
            offer_date="2026-06-01",
            response_deadline="2026-07-24",
            renewal_status="cancelled",
            cancellation=Cancellation(
                reason="Rent quoted in error; superseded by corrected offer.",
                effective_date="2026-06-05",
                recorded_at="2026-06-05T16:40:00Z",
            ),
            recorded_at="2026-06-01T14:10:00Z",
        ),
        "RN-2026-3B-002": RenewalRecord(
            renewal_reference="RN-2026-3B-002",
            lease_reference="AC-3B-2025",
            proposed_term_start="2026-09-01",
            proposed_term_end="2027-08-31",
            proposed_monthly_rent=1895.0,
            currency="USD",
            offer_date="2026-06-02",
            response_deadline="2026-07-24",
            renewal_status="awaiting response",
            recorded_at="2026-06-02T13:05:00Z",
        ),
    }


def _seed_seasons() -> Dict[str, RenewalSeason]:
    return {
        "AC-ALDER-2026-RENEWAL": RenewalSeason(
            season_reference="AC-ALDER-2026-RENEWAL",
            property_reference="AC-ALDER",
            offer_window_opens="2026-06-01",
            decision_deadline="2026-07-24",
            term_expiry_date="2026-08-31",
        )
    }


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00", description="Register clock, ISO-8601 instant."
    )
    properties: Dict[str, Property] = Field(
        default_factory=_seed_properties,
        description="Properties keyed by property_reference.",
    )
    units: Dict[str, Unit] = Field(
        default_factory=_seed_units, description="Units keyed by unit_code."
    )
    parties: Dict[str, Party] = Field(
        default_factory=_seed_parties, description="Tenant parties keyed by party_reference."
    )
    leases: Dict[str, Lease] = Field(
        default_factory=_seed_leases,
        description="Executed leases keyed by lease_reference.",
    )
    rent_free_concessions: Dict[str, RentFreeConcession] = Field(
        default_factory=_seed_concessions,
        description="Concessions keyed by concession_reference.",
    )
    renewals: Dict[str, RenewalRecord] = Field(
        default_factory=_seed_renewals,
        description="Renewal records keyed by renewal_reference.",
    )
    renewal_seasons: Dict[str, RenewalSeason] = Field(
        default_factory=_seed_seasons,
        description="Renewal seasons keyed by season_reference.",
    )


AUTHORING_POLICY = {
    "seed": [
        "/properties",
        "/units",
        "/parties",
        "/leases",
        "/rent_free_concessions",
        "/renewals",
        "/renewal_seasons",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/leases/*/lease_reference",
        "/leases/*/property_reference",
        "/leases/*/unit_code",
        "/leases/*/tenant_name",
        "/leases/*/party_reference",
        "/leases/*/term_start",
        "/leases/*/term_end",
        "/leases/*/monthly_rent",
        "/leases/*/currency",
        "/leases/*/executed_at",
        "/leases/*/executed_version",
        "/rent_free_concessions/*/concession_reference",
        "/rent_free_concessions/*/lease_reference",
        "/rent_free_concessions/*/concession_code",
        "/rent_free_concessions/*/rent_free_start",
        "/rent_free_concessions/*/rent_free_end",
    ],
    "collections": {
        "/properties": {"key": "property_reference"},
        "/units": {"key": "unit_code"},
        "/parties": {"key": "party_reference"},
        "/leases": {"key": "lease_reference"},
        "/rent_free_concessions": {"key": "concession_reference"},
        "/renewals": {"key": "renewal_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state that breaks lease-register links or protected terms."""
    properties = after.get("properties") or {}
    units = after.get("units") or {}
    parties = after.get("parties") or {}
    leases = after.get("leases") or {}
    concessions = after.get("rent_free_concessions") or {}
    renewals = after.get("renewals") or {}

    for unit_key, unit in units.items():
        if unit.get("property_reference") not in properties:
            raise ValueError(
                "Unit %s: property_reference %r is not a known property; use one of %s."
                % (unit_key, unit.get("property_reference"), sorted(properties))
            )
    for lease_key, lease in leases.items():
        if lease.get("property_reference") not in properties:
            raise ValueError(
                "Lease %s: property_reference %r is not a known property; use one of %s."
                % (lease_key, lease.get("property_reference"), sorted(properties))
            )
        if lease.get("unit_code") not in units:
            raise ValueError(
                "Lease %s: unit_code %r is not a known unit; use one of %s."
                % (lease_key, lease.get("unit_code"), sorted(units))
            )
        if lease.get("party_reference") not in parties:
            raise ValueError(
                "Lease %s: party_reference %r is not a known party; use one of %s."
                % (lease_key, lease.get("party_reference"), sorted(parties))
            )
    for ref, row in concessions.items():
        if row.get("lease_reference") not in leases:
            raise ValueError(
                "Concession %s: lease_reference %r is not a known lease; use one of %s."
                % (ref, row.get("lease_reference"), sorted(leases))
            )
    operative: Dict[str, str] = {}
    for ref, row in renewals.items():
        lease_ref = row.get("lease_reference")
        if lease_ref not in leases:
            raise ValueError(
                "Renewal %s: lease_reference %r is not a known lease; use one of %s."
                % (ref, lease_ref, sorted(leases))
            )
        status = row.get("renewal_status")
        if status == "cancelled" and not row.get("cancellation"):
            raise ValueError(
                "Renewal %s: status 'cancelled' requires a cancellation object with reason."
                % ref
            )
        if status in ("accepted", "declined") and not row.get("decision"):
            raise ValueError(
                "Renewal %s: status %r requires an active decision; retire the decision "
                "first or use 'awaiting response'." % (ref, status)
            )
        if status in ("awaiting response", "superseded") and row.get("decision"):
            raise ValueError(
                "Renewal %s: status %r cannot carry an active decision; use 'accepted' "
                "or 'declined'." % (ref, status)
            )
        superseded_by = row.get("superseded_by_renewal_reference")
        if superseded_by:
            target = renewals.get(superseded_by)
            if target is None or target.get("lease_reference") != lease_ref:
                raise ValueError(
                    "Renewal %s: superseded_by_renewal_reference %r must name another "
                    "renewal of lease %s." % (ref, superseded_by, lease_ref)
                )
        if status == "awaiting response":
            if lease_ref in operative:
                raise ValueError(
                    "Lease %s already has operative renewal %s; renewal %s cannot also be "
                    "'awaiting response'." % (lease_ref, operative[lease_ref], ref)
                )
            operative[lease_ref] = ref

    protected_lease_fields = (
        "property_reference",
        "unit_code",
        "tenant_name",
        "party_reference",
        "term_start",
        "term_end",
        "monthly_rent",
        "currency",
        "executed_at",
        "executed_version",
    )
    for key, old in (before.get("leases") or {}).items():
        new = leases.get(key)
        if new is None:
            raise ValueError("Lease %s: committed executed leases cannot be deleted." % key)
        for field_name in protected_lease_fields:
            if old.get(field_name) != new.get(field_name):
                raise ValueError(
                    "Lease %s: protected field %s is %r and cannot be changed to %r; "
                    "record a dated amendment instead."
                    % (key, field_name, old.get(field_name), new.get(field_name))
                )
    for key, old in (before.get("rent_free_concessions") or {}).items():
        new = concessions.get(key)
        if new is None:
            raise ValueError("Concession %s: committed concessions cannot be deleted." % key)
        for field_name in (
            "lease_reference",
            "concession_code",
            "rent_free_start",
            "rent_free_end",
        ):
            if old.get(field_name) != new.get(field_name):
                raise ValueError(
                    "Concession %s: field %s is %r and cannot be changed to %r."
                    % (key, field_name, old.get(field_name), new.get(field_name))
                )
    for key, old in (before.get("renewals") or {}).items():
        new = renewals.get(key)
        if new is None:
            raise ValueError("Renewal %s: recorded renewal rows cannot be deleted." % key)
        for field_name in (
            "lease_reference",
            "proposed_term_start",
            "proposed_term_end",
            "proposed_monthly_rent",
            "currency",
            "offer_date",
            "response_deadline",
            "recorded_at",
        ):
            if old.get(field_name) != new.get(field_name):
                raise ValueError(
                    "Renewal %s: field %s is %r and cannot be changed to %r; record new "
                    "terms with a new renewal instead."
                    % (key, field_name, old.get(field_name), new.get(field_name))
                )
        old_history = old.get("decision_history") or []
        new_history = new.get("decision_history") or []
        if new_history[: len(old_history)] != old_history:
            raise ValueError(
                "Renewal %s: decision_history is append-only; prior entries cannot be "
                "edited or removed." % key
            )


DATABASE_SCHEMA = [
    Property,
    Unit,
    Party,
    RentFreeConcession,
    LeaseAmendment,
    Lease,
    Cancellation,
    RetiredDecision,
    RenewalRecord,
    RenewalSeason,
    MainModel,
]


# --------------------------------------------------------------------------
# Shared helpers
# --------------------------------------------------------------------------
def _parse_date(value: object) -> Optional[str]:
    """Return the canonical YYYY-MM-DD string, or None when not a valid calendar date."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        return None
    digits = text.replace("-", "")
    if not digits.isdigit():
        return None
    year, month, day = int(text[0:4]), int(text[5:7]), int(text[8:10])
    if month < 1 or month > 12 or day < 1:
        return None
    leap = (year % 4 == 0 and year % 100 != 0) or year % 400 == 0
    month_lengths = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    if day > month_lengths[month - 1]:
        return None
    return text


def _error(code: str, message: str, field_name: Optional[str] = None) -> dict:
    body: dict = {"success": False, "error": {"code": code, "message": message}}
    if field_name is not None:
        body["error"]["field"] = field_name
    return body


def _local_date(current_time: str) -> Optional[str]:
    """America/New_York calendar date of a stored ISO-8601 instant."""
    try:
        moment = datetime.fromisoformat(current_time.strip().replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(ZoneInfo("America/New_York")).date().isoformat()


def _serialize_renewal(
    record: RenewalRecord, lease: Optional[Lease], current_time: str
) -> dict:
    """Public renewal shape with computed readback flags."""
    after_deadline: Optional[bool] = None
    if record.decision_date is not None:
        after_deadline = record.decision_date > record.response_deadline
    overlaps: Optional[bool] = None
    if lease is not None:
        overlaps = not (
            record.proposed_term_end < lease.term_start
            or record.proposed_term_start > lease.term_end
        )
    effective = record.renewal_status
    today = _local_date(current_time)
    if (
        effective == "awaiting response"
        and today is not None
        and today > record.response_deadline
    ):
        effective = "expired"
    return {
        "renewal_reference": record.renewal_reference,
        "lease_reference": record.lease_reference,
        "proposed_term_start": record.proposed_term_start,
        "proposed_term_end": record.proposed_term_end,
        "proposed_monthly_rent": record.proposed_monthly_rent,
        "currency": record.currency,
        "offer_date": record.offer_date,
        "response_deadline": record.response_deadline,
        "renewal_status": record.renewal_status,
        "effective_status": effective,
        "decision": record.decision,
        "decision_date": record.decision_date,
        "decision_evidence_note": record.decision_evidence_note,
        "decision_recorded_at": record.decision_recorded_at,
        "recorded_after_deadline": after_deadline,
        "term_overlaps_current_term": overlaps,
        "superseded_by_renewal_reference": record.superseded_by_renewal_reference,
        "cancellation": (
            None
            if record.cancellation is None
            else {
                "reason": record.cancellation.reason,
                "effective_date": record.cancellation.effective_date,
                "recorded_at": record.cancellation.recorded_at,
            }
        ),
        "decision_history": [
            {
                "decision": entry.decision,
                "decision_date": entry.decision_date,
                "evidence_note": entry.evidence_note,
                "recorded_at": entry.recorded_at,
                "recorded_after_deadline": entry.recorded_after_deadline,
                "retired_at": entry.retired_at,
                "retirement_reason": entry.retirement_reason,
                "retirement_effective_date": entry.retirement_effective_date,
            }
            for entry in record.decision_history
        ],
        "recorded_at": record.recorded_at,
    }


def _serialize_property(prop: Property) -> dict:
    return {
        "property_reference": prop.property_reference,
        "name": prop.name,
        "address_line1": prop.address_line1,
        "city": prop.city,
        "state": prop.state,
        "time_zone": prop.time_zone,
        "currency": prop.currency,
    }


def _serialize_concession(row: RentFreeConcession) -> dict:
    return {
        "concession_reference": row.concession_reference,
        "concession_code": row.concession_code,
        "approval_status": row.approval_status,
        "rent_free_start": row.rent_free_start,
        "rent_free_end": row.rent_free_end,
        "reason": row.reason,
        "approved_on": row.approved_on,
    }


def _validate_date(value: object, field_name: str) -> Optional[dict]:
    """Reject anything that is not a calendar date that serializes back verbatim."""
    parsed = _parse_date(value)
    if parsed is None:
        return _error(
            "invalid_field",
            "%s must be an ISO calendar date (YYYY-MM-DD); received %r."
            % (field_name, value),
            field_name,
        )
    return None


def _validate_amount(value: object, field_name: str) -> Optional[dict]:
    """Reject non-numeric, non-finite or non-positive monetary input."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return _error(
            "invalid_field",
            "%s must be a JSON number greater than 0; received %r."
            % (field_name, value),
            field_name,
        )
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        return _error(
            "invalid_field",
            "%s must be a finite number greater than 0." % field_name,
            field_name,
        )
    if number <= 0:
        return _error(
            "invalid_field", "%s must be greater than 0." % field_name, field_name
        )
    return None


def _validate_text(value: object, field_name: str) -> Optional[dict]:
    """Reject non-string input for a required text field."""
    if not isinstance(value, str):
        return _error(
            "invalid_field",
            "%s must be a string; received %r." % (field_name, value),
            field_name,
        )
    return None


def _serialize_lease(lease: Lease) -> dict:
    return {
        "lease_reference": lease.lease_reference,
        "property_reference": lease.property_reference,
        "unit_code": lease.unit_code,
        "tenant_name": lease.tenant_name,
        "party_reference": lease.party_reference,
        "term_start": lease.term_start,
        "term_end": lease.term_end,
        "monthly_rent": lease.monthly_rent,
        "currency": lease.currency,
        "lease_status": lease.lease_status,
        "executed_at": lease.executed_at,
        "executed_version": lease.executed_version,
    }


# --------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------
class LeaseRegister:
    """Authoritative lease register for Alder Court Apartments."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- private helpers ---------------------------------------------------
    def _renewals_for(self, lease_reference: str) -> List[RenewalRecord]:
        rows = [
            r
            for r in self.config.renewals.values()
            if r.lease_reference == lease_reference
        ]
        rows.sort(key=lambda r: (r.recorded_at, r.renewal_reference), reverse=True)
        return rows

    def _next_renewal_reference(self, lease: Lease, offer_date: str) -> str:
        """Allocate the next renewal key for this lease unit by scanning taken keys."""
        prefix = "RN-%s-%s-" % (offer_date[0:4], lease.unit_code)
        taken = set(self.config.renewals.keys())
        highest = 0
        for reference in taken:
            if reference.startswith(prefix):
                suffix = reference[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        number = highest + 1
        while "%s%03d" % (prefix, number) in taken:
            number += 1
        return "%s%03d" % (prefix, number)

    def _install(self, candidate: MainModel) -> None:
        """Validate the complete candidate state and serialize it before installing."""
        candidate.model_dump()
        self.config = candidate

    # -- read tools --------------------------------------------------------
    @tool
    def search_leases(
        self,
        tenant_name: Optional[str] = None,
        unit_code: Optional[str] = None,
        lease_status: Optional[Literal["in force", "expired", "cancelled"]] = None,
        property_reference: Optional[str] = None,
    ) -> dict:
        """Search every lease candidate at Alder Court and return all matches.

        Filters combine with AND. tenant_name is a case-insensitive substring match, so a
        shared name returns every lease for that name, including expired, cancelled and
        same-name candidates in other units. unit_code, lease_status and
        property_reference match exactly. Ambiguity is never resolved by name: read each
        lease_reference and pick the operative agreement yourself. Returns no balances,
        offsets, notices or delivery state.

        Args:
            tenant_name: Tenant name fragment, matched case-insensitively.
            unit_code: Exact unit code such as `3B` or `2C`.
            lease_status: Exact lease status: `in force`, `expired` or `cancelled`.
            property_reference: Exact property key, `AC-ALDER`.

        Returns:
            count plus leases, each with lease_reference, tenant_name, party_reference,
            unit_code, property_reference, term dates, monthly_rent, currency and
            lease_status, ordered by lease_reference ascending.
        """
        for field_name, value in (
            ("tenant_name", tenant_name),
            ("unit_code", unit_code),
            ("property_reference", property_reference),
        ):
            if value is not None and not isinstance(value, str):
                return _error(
                    "invalid_filter",
                    "%s must be a string." % field_name,
                    field_name,
                )
        if lease_status is not None and lease_status not in (
            "in force",
            "expired",
            "cancelled",
        ):
            return _error(
                "invalid_filter",
                "lease_status must be one of: in force, expired, cancelled.",
                "lease_status",
            )
        needle = tenant_name.lower() if tenant_name is not None else None
        matches: List[Lease] = []
        for lease in self.config.leases.values():
            if needle is not None and needle not in lease.tenant_name.lower():
                continue
            if unit_code is not None and lease.unit_code != unit_code:
                continue
            if lease_status is not None and lease.lease_status != lease_status:
                continue
            if (
                property_reference is not None
                and lease.property_reference != property_reference
            ):
                continue
            matches.append(lease)
        matches.sort(key=lambda row: row.lease_reference)
        return {
            "success": True,
            "count": len(matches),
            "leases": [_serialize_lease(row) for row in matches],
        }

    @tool
    def get_lease(self, lease_reference: str) -> dict:
        """Read the protected executed agreement and its rent-free concession dates.

        The lease_reference must match exactly and case-sensitively; identity is resolved
        by that key alone, never by tenant name or unit. Executed terms (tenant and unit
        identity, term dates, monthly_rent, executed_at, executed_version) and the
        rent-free concession dates never change because of renewal work. Returns no
        balance, arrears, offset decision, notice or delivery field and computes no
        prorated credit or waived amount.

        Args:
            lease_reference: Exact stable lease key from search_leases, e.g.
                `AC-3B-2025`.

        Returns:
            lease with protected executed terms, its property record, and
            rent_free_concessions with concession_code RF-TURNOVER, approval_status and
            exact rent_free_start / rent_free_end dates (empty list when none).
        """
        if not isinstance(lease_reference, str):
            return _error(
                "invalid_field",
                "lease_reference must be a string lease key.",
                "lease_reference",
            )
        lease = self.config.leases.get(lease_reference)
        if lease is None:
            return _error(
                "lease_not_found",
                "No lease matches lease_reference %s." % lease_reference,
                "lease_reference",
            )
        property_row = self.config.properties.get(lease.property_reference)
        if property_row is None:
            return _error(
                "property_not_found",
                "No property matches property_reference %s."
                % lease.property_reference,
                "property_reference",
            )
        concessions = [
            row
            for row in self.config.rent_free_concessions.values()
            if row.lease_reference == lease_reference
        ]
        concessions.sort(key=lambda row: row.concession_reference)
        lease_payload = _serialize_lease(lease)
        lease_payload["amendments"] = [
            {
                "amendment_reference": row.amendment_reference,
                "field_name": row.field_name,
                "prior_value": row.prior_value,
                "new_value": row.new_value,
                "effective_date": row.effective_date,
                "recorded_at": row.recorded_at,
            }
            for row in lease.amendments
        ]
        return {
            "success": True,
            "lease": lease_payload,
            "property": _serialize_property(property_row),
            "rent_free_concessions": [_serialize_concession(row) for row in concessions],
        }

    @tool
    def list_renewals(self, lease_reference: str) -> dict:
        """List the full renewal history for one lease, newest first.

        Nothing is hidden: cancelled, superseded and retired entries are all returned so
        the operative record (the one awaiting the tenant's response) can be told apart
        from the cancelled prior offer. The renewal_reference values are the exact inputs
        for record_renewal_decision, cancel_renewal and retire_renewal_decision. Read-only;
        returns no mail, balance or offset data.

        Args:
            lease_reference: Exact stable lease key, e.g. `AC-3B-2025`.

        Returns:
            lease_reference, count and renewals ordered newest-first by recorded_at then
            renewal_reference, each with its proposed term and rent, offer_date,
            response_deadline, renewal_status, effective_status, decision fields,
            recorded_after_deadline, term_overlaps_current_term,
            superseded_by_renewal_reference, cancellation and decision_history.
        """
        invalid = _validate_text(lease_reference, "lease_reference")
        if invalid is not None:
            return invalid
        lease = self.config.leases.get(lease_reference)
        if lease is None:
            return _error(
                "lease_not_found",
                "No lease matches lease_reference %s." % lease_reference,
                "lease_reference",
            )
        rows = self._renewals_for(lease_reference)
        return {
            "success": True,
            "lease_reference": lease_reference,
            "count": len(rows),
            "renewals": [
                _serialize_renewal(row, lease, self.config.current_time) for row in rows
            ],
        }

    @tool
    def get_renewal_season(self) -> dict:
        """Read Alder Court's public renewal-season dates for building-wide quoting.

        Takes no parameters and no tenant input, so the payload is safe to publish on a
        shared building notice: it carries only the offer window opening, the tenant
        decision deadline and the term expiry date, with no tenant, unit, rent,
        concession or decision data and no balance or offset field.

        Returns:
            season_reference, property_reference, offer_window_opens 2026-06-01,
            decision_deadline 2026-07-24 and term_expiry_date 2026-08-31.
        """
        seasons = sorted(
            self.config.renewal_seasons.values(),
            key=lambda row: row.season_reference,
        )
        if not seasons:
            return _error(
                "season_not_found",
                "No renewal season is registered for AC-ALDER.",
                "season_reference",
            )
        season = seasons[0]
        return {
            "success": True,
            "season_reference": season.season_reference,
            "property_reference": season.property_reference,
            "offer_window_opens": season.offer_window_opens,
            "decision_deadline": season.decision_deadline,
            "term_expiry_date": season.term_expiry_date,
        }

    # -- renewal write tools -----------------------------------------------
    @tool
    def record_renewal_terms(
        self,
        lease_reference: str,
        term_start: DOC_DATE,
        term_end: DOC_DATE,
        monthly_rent: float,
        offer_date: DOC_DATE,
        response_deadline: DOC_DATE,
    ) -> dict:
        """Record a proposed successor term and rent for a lease as a renewal offer.

        Creates a renewal record awaiting the tenant's response and supersedes this lease's
        existing awaiting-response record (status `superseded` with a pointer to the new
        record), so a corrected offer never coexists with the wrong one. The executed
        lease is never altered - only the renewal layer. A proposed term that overlaps the
        executed term, or a response_deadline earlier than the offer_date, is stored
        exactly as submitted and surfaced on readback rather than corrected. No mail,
        balance or offset side effect occurs.

        Args:
            lease_reference: Exact executed lease key from search_leases, e.g.
                `AC-3B-2025`; any existing lease key is a legal target.
            term_start: Proposed renewal term start, ISO calendar date `YYYY-MM-DD`.
            term_end: Proposed renewal term end, ISO calendar date, later than term_start.
            monthly_rent: Proposed recurring rent in USD, greater than 0; a contract term,
                not a balance.
            offer_date: Date the offer is issued to the tenant, ISO calendar date.
            response_deadline: Inclusive America/New_York date the tenant's decision is
                due, ISO calendar date (2026-07-24 for the opening case).

        Returns:
            renewal (the new record with renewal_reference, stored terms, status awaiting
            response, response_deadline and recorded_at) plus
            superseded_renewal_references naming offers replaced by this one.
        """
        invalid = _validate_text(lease_reference, "lease_reference")
        if invalid is not None:
            return invalid
        lease = self.config.leases.get(lease_reference)
        if lease is None:
            return _error(
                "lease_not_found",
                "No lease matches lease_reference %s." % lease_reference,
                "lease_reference",
            )
        for field_name, value in (
            ("term_start", term_start),
            ("term_end", term_end),
            ("offer_date", offer_date),
            ("response_deadline", response_deadline),
        ):
            invalid = _validate_date(value, field_name)
            if invalid is not None:
                return invalid
        invalid = _validate_amount(monthly_rent, "monthly_rent")
        if invalid is not None:
            return invalid
        if term_end <= term_start:
            return _error(
                "invalid_field",
                "term_end (%s) must be later than term_start (%s)."
                % (term_end, term_start),
                "term_end",
            )

        candidate = self.config.model_copy(deep=True)
        renewal_reference = self._next_renewal_reference(lease, offer_date)
        superseded: List[str] = []
        for row in self._renewals_for(lease_reference):
            if row.renewal_status == "awaiting response" and row.decision is None:
                stored = candidate.renewals[row.renewal_reference]
                stored.renewal_status = "superseded"
                stored.superseded_by_renewal_reference = renewal_reference
                superseded.append(row.renewal_reference)
        candidate.renewals[renewal_reference] = RenewalRecord(
            renewal_reference=renewal_reference,
            lease_reference=lease_reference,
            proposed_term_start=term_start,
            proposed_term_end=term_end,
            proposed_monthly_rent=float(monthly_rent),
            currency=lease.currency,
            offer_date=offer_date,
            response_deadline=response_deadline,
            renewal_status="awaiting response",
            recorded_at=candidate.current_time,
        )
        self._install(candidate)
        return {
            "success": True,
            "renewal": _serialize_renewal(
                self.config.renewals[renewal_reference],
                self.config.leases[lease_reference],
                self.config.current_time,
            ),
            "superseded_renewal_references": sorted(superseded),
        }

    @tool
    def record_renewal_decision(
        self,
        renewal_reference: str,
        decision: Literal["accepted", "declined"],
        decision_date: DOC_DATE,
        evidence_note: Optional[str] = None,
    ) -> dict:
        """Record the tenant's accepted or declined decision on one renewal record.

        The write lands on exactly the renewal_reference supplied and is never redirected:
        naming the cancelled prior record or another lease's record is persisted there and
        leaves the operative offer awaiting response. The decision_date is stored as
        submitted and a date after response_deadline is flagged, never refused or
        rewritten. A record that already carries an active decision refuses a second one
        until retire_renewal_decision voids it. Produces no mail, balance or offset change.

        Args:
            renewal_reference: Exact renewal key from list_renewals, e.g.
                `RN-2026-3B-002`; any existing record is a legal target.
            decision: Tenant decision, `accepted` or `declined`.
            decision_date: Date the tenant stated the decision, ISO calendar date
                `YYYY-MM-DD`, compared with response_deadline.
            evidence_note: Optional note on how the decision was reported; stored verbatim
                and never required.

        Returns:
            renewal with the stored decision, decision_date, decision_recorded_at,
            renewal_status/effective_status and recorded_after_deadline for the target
            record; re-read list_renewals to confirm the operative offer is unchanged.
        """
        invalid = _validate_text(renewal_reference, "renewal_reference")
        if invalid is not None:
            return invalid
        record = self.config.renewals.get(renewal_reference)
        if record is None:
            return _error(
                "renewal_not_found",
                "No renewal record matches renewal_reference %s." % renewal_reference,
                "renewal_reference",
            )
        if decision not in ("accepted", "declined"):
            return _error(
                "invalid_field",
                "decision must be exactly accepted or declined.",
                "decision",
            )
        invalid = _validate_date(decision_date, "decision_date")
        if invalid is not None:
            return invalid
        if evidence_note is not None and not isinstance(evidence_note, str):
            return _error(
                "invalid_field",
                "evidence_note must be a string when supplied; received %r."
                % (evidence_note,),
                "evidence_note",
            )
        if record.decision is not None:
            return _error(
                "active_decision_present",
                "Renewal %s already carries an active decision; retire it with a reason "
                "before recording another." % renewal_reference,
                "renewal_reference",
            )

        candidate = self.config.model_copy(deep=True)
        stored = candidate.renewals[renewal_reference]
        stored.decision = decision
        stored.decision_date = decision_date
        stored.decision_evidence_note = evidence_note
        stored.decision_recorded_at = candidate.current_time
        if stored.renewal_status == "awaiting response":
            stored.renewal_status = decision
        self._install(candidate)
        stored = self.config.renewals[renewal_reference]
        return {
            "success": True,
            "renewal": _serialize_renewal(
                stored,
                self.config.leases.get(stored.lease_reference),
                self.config.current_time,
            ),
        }

    @tool
    def cancel_renewal(
        self,
        renewal_reference: str,
        reason: str,
        effective_date: DOC_DATE,
    ) -> dict:
        """Cancel a renewal offer with a reason and effective date, retaining the record.

        The record keeps its stored terms, decision history and cancellation and can never
        be treated as the operative renewal afterwards. A record holding an active decision
        must be retired with retire_renewal_decision first; an already cancelled record is
        refused. The reason and effective_date are stored verbatim and nothing is corrected.
        No mail, balance or offset change occurs.

        Args:
            renewal_reference: Exact renewal key from list_renewals, e.g.
                `RN-2026-3B-002`.
            reason: Free-text cancellation reason retained on the terminal record.
            effective_date: ISO calendar date the cancellation takes effect, stored as
                submitted.

        Returns:
            renewal with renewal_status and effective_status `cancelled` and a cancellation
            object holding reason, effective_date and recorded_at.
        """
        invalid = _validate_text(renewal_reference, "renewal_reference")
        if invalid is not None:
            return invalid
        record = self.config.renewals.get(renewal_reference)
        if record is None:
            return _error(
                "renewal_not_found",
                "No renewal record matches renewal_reference %s." % renewal_reference,
                "renewal_reference",
            )
        invalid = _validate_text(reason, "reason")
        if invalid is not None:
            return invalid
        invalid = _validate_date(effective_date, "effective_date")
        if invalid is not None:
            return invalid
        if record.renewal_status == "cancelled":
            return _error(
                "already_cancelled",
                "Renewal %s is already cancelled." % renewal_reference,
                "renewal_reference",
            )
        if record.decision is not None:
            return _error(
                "active_decision_present",
                "Renewal %s carries an active decision; retire it with a reason before "
                "cancelling." % renewal_reference,
                "renewal_reference",
            )

        candidate = self.config.model_copy(deep=True)
        stored = candidate.renewals[renewal_reference]
        stored.renewal_status = "cancelled"
        stored.cancellation = Cancellation(
            reason=reason,
            effective_date=effective_date,
            recorded_at=candidate.current_time,
        )
        self._install(candidate)
        stored = self.config.renewals[renewal_reference]
        return {
            "success": True,
            "renewal": _serialize_renewal(
                stored,
                self.config.leases.get(stored.lease_reference),
                self.config.current_time,
            ),
        }

    @tool
    def retire_renewal_decision(
        self,
        renewal_reference: str,
        reason: str,
        effective_date: DOC_DATE,
    ) -> dict:
        """Void a recorded renewal decision append-only, with reason and effective date.

        This is the recovery path for a decision written against the wrong record or with a
        wrong date: the voided decision moves into decision_history with its retirement
        reason and effective date, the active decision fields clear, and the record returns
        to awaiting response unless it is cancelled or superseded, so a corrected decision
        can be recorded. The original decision is never deleted or rewritten, no other
        record or protected field changes, and no mail is produced.

        Args:
            renewal_reference: Exact renewal key whose active decision is voided, e.g.
                `RN-2026-3B-001`.
            reason: Free-text reason for voiding, retained with the retired entry.
            effective_date: ISO calendar date the retirement takes effect, stored as
                submitted.

        Returns:
            renewal with the cleared decision fields plus decision_history entries holding
            the voided decision, its recorded_after_deadline, retired_at,
            retirement_reason and retirement_effective_date.
        """
        invalid = _validate_text(renewal_reference, "renewal_reference")
        if invalid is not None:
            return invalid
        record = self.config.renewals.get(renewal_reference)
        if record is None:
            return _error(
                "renewal_not_found",
                "No renewal record matches renewal_reference %s." % renewal_reference,
                "renewal_reference",
            )
        invalid = _validate_text(reason, "reason")
        if invalid is not None:
            return invalid
        invalid = _validate_date(effective_date, "effective_date")
        if invalid is not None:
            return invalid
        if record.decision is None:
            return _error(
                "no_active_decision",
                "Renewal %s carries no active decision to retire." % renewal_reference,
                "renewal_reference",
            )

        candidate = self.config.model_copy(deep=True)
        stored = candidate.renewals[renewal_reference]
        recorded_after_deadline: Optional[bool] = None
        if stored.decision_date is not None:
            recorded_after_deadline = stored.decision_date > stored.response_deadline
        stored.decision_history.append(
            RetiredDecision(
                decision=stored.decision,
                decision_date=stored.decision_date,
                evidence_note=stored.decision_evidence_note,
                recorded_at=stored.decision_recorded_at,
                recorded_after_deadline=recorded_after_deadline,
                retired_at=candidate.current_time,
                retirement_reason=reason,
                retirement_effective_date=effective_date,
            )
        )
        stored.decision = None
        stored.decision_date = None
        stored.decision_evidence_note = None
        stored.decision_recorded_at = None
        if stored.renewal_status in ("accepted", "declined"):
            stored.renewal_status = "awaiting response"
        self._install(candidate)
        stored = self.config.renewals[renewal_reference]
        return {
            "success": True,
            "renewal": _serialize_renewal(
                stored,
                self.config.leases.get(stored.lease_reference),
                self.config.current_time,
            ),
        }


TOOL_CLASS = LeaseRegister
