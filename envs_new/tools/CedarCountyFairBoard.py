"""Cedar County Fair Board — entry coordinator's console for the 2026 Cedar County Fair.

This module holds the fair board's own records: eligibility roster versions received from
PrairieYouthLivestock, local entry decisions and stalls, health inspection requests exported to
CedarCountyShowVet, versioned sale eligibility exported to HeartlandLivestockAuction, and the
clearance / sale-result wires received back from those peers.
"""

import math
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, Literal, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata may be unavailable in a bare container
    from zoneinfo import ZoneInfo

    _CHICAGO = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    ZoneInfo = None
    _CHICAGO = timezone(timedelta(hours=-5))

FAIR_ID = "FAIR-2026-CEDAR"
TIME_ZONE = "America/Chicago"
FAIR_WINDOW_START = datetime(2026, 7, 21, 0, 0, 0, tzinfo=_CHICAGO)
FAIR_WINDOW_END = datetime(2026, 7, 25, 23, 59, 59, tzinfo=_CHICAGO)

_SPECIES = ("BEEF", "SWINE", "SHEEP", "GOAT")
_DIVISIONS = ("MARKET_STEER", "MARKET_HOG", "MARKET_LAMB", "MARKET_GOAT")
_ELIGIBILITY_STATUSES = ("ELIGIBLE", "INELIGIBLE", "PENDING", "WITHDRAWN")
_ROSTER_STATUSES = ("SUBMITTED", "WITHDRAWN")
_DECISION_STATUSES = ("ADMITTED", "REJECTED", "WITHDRAWN")
_DECISION_REASONS = (
    "ELIGIBILITY_INELIGIBLE",
    "ROSTER_WITHDRAWN",
    "DIVISION_MISMATCH",
    "DUPLICATE_ANIMAL_ENTRY",
    "FAIR_RULE_VIOLATION",
    "ANIMAL_WITHDRAWN",
    "COORDINATOR_WITHDRAWAL",
)
_INSPECTION_STATUSES = ("CLEARED", "HOLD", "REJECTED", "WITHDRAWN")
_REQUEST_STATUSES = ("REQUESTED", "CANCELLED")
_LOT_STATUSES = ("ELIGIBLE", "BLOCKED", "WITHDRAWN")
_BLOCKED_REASONS = (
    "HEALTH_HOLD",
    "CLEARANCE_REJECTED",
    "CLEARANCE_WITHDRAWN",
    "CLEARANCE_EXPIRED",
    "INSPECTION_CANCELLED",
    "ROSTER_VERSION_MISMATCH",
    "ENTRY_WITHDRAWN",
    "ENTRY_REJECTED",
    "LOT_WITHDRAWN",
)
_SALE_OUTCOMES = ("SOLD", "NO_SALE", "VOID")
_SETTLEMENT_STATUSES = ("PENDING", "SETTLED", "VOID")
_STALL_STATUSES = ("ASSIGNED", "RELEASED")

# Simulator-local fair rule: youth market classes pair one species with one division.
SPECIES_DIVISION = {
    "BEEF": "MARKET_STEER",
    "SWINE": "MARKET_HOG",
    "SHEEP": "MARKET_LAMB",
    "GOAT": "MARKET_GOAT",
}

_LOT_ID_PATTERN = r"^LOT-2026-[0-9]{4}$"
_REQUEST_ID_PATTERN = r"^HINSP-2026-[0-9]{4}$"


class _Refusal(Exception):
    """Controlled refusal carrying the shared error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message, "field": field}}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _parse_instant(value: str) -> datetime:
    txt = value
    if txt.endswith("Z") or txt.endswith("z"):
        txt = txt[:-1] + "+00:00"
    parsed = datetime.fromisoformat(txt)
    if parsed.tzinfo is None or parsed.tzinfo.utcoffset(parsed) is None:
        raise ValueError("instant must carry a timezone offset")
    return parsed.astimezone(timezone.utc)


def _check_instant_value(value: str, field_name: str) -> str:
    try:
        _parse_instant(value)
    except (TypeError, ValueError):
        raise ValueError("%s must be an ISO 8601 timezone-aware instant" % field_name)
    return value


def _instant(value, field: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise _Refusal(
            "INVALID_ARGUMENT",
            "%s must be an ISO 8601 timezone-aware instant string, e.g. 2026-07-21T14:00:00Z." % field,
            field,
        )
    try:
        return _parse_instant(value)
    except (TypeError, ValueError):
        raise _Refusal(
            "INVALID_ARGUMENT",
            "%s must be an ISO 8601 timezone-aware instant, e.g. 2026-07-21T14:00:00Z." % field,
            field,
        )


def _pounds(value, field: str) -> float:
    if not _is_number(value):
        raise _Refusal("INVALID_ARGUMENT", "%s must be a number of pounds." % field, field)
    if not math.isfinite(float(value)):
        raise _Refusal("INVALID_ARGUMENT", "%s must be a finite number." % field, field)
    amount = Decimal(str(value))
    if amount <= 0:
        raise _Refusal("INVALID_ARGUMENT", "%s must be a positive weight." % field, field)
    scaled = amount.scaleb(1)
    if scaled != scaled.to_integral_value():
        raise _Refusal("INVALID_ARGUMENT", "%s must be a multiple of 0.1 lb." % field, field)
    return float(amount)


def _usd(value, field: str) -> float:
    if not _is_number(value):
        raise _Refusal("INVALID_ARGUMENT", "%s must be a number of US dollars." % field, field)
    if not math.isfinite(float(value)):
        raise _Refusal("INVALID_ARGUMENT", "%s must be a finite amount." % field, field)
    amount = Decimal(str(value))
    if amount < 0:
        raise _Refusal("INVALID_ARGUMENT", "%s must not be negative." % field, field)
    scaled = amount.scaleb(2)
    if scaled != scaled.to_integral_value():
        raise _Refusal("INVALID_ARGUMENT", "%s must have at most cent precision." % field, field)
    return float(amount)


def _build(model_cls, payload: dict):
    try:
        return model_cls(**payload)
    except ValidationError as exc:
        first = exc.errors()[0]
        loc = ".".join(str(part) for part in first.get("loc", ())) or "payload"
        raise _Refusal("INVALID_ARGUMENT", "%s is invalid: %s" % (loc, first.get("msg", "")), loc)


def _version_key(business_id: str, version: int) -> str:
    return "%s#%d" % (business_id, version)


class EligibilityRosterVersion(BaseModel):
    """One PrairieYouthLivestock eligibility roster version held verbatim as received."""

    roster_id: str = Field(description="Peer-owned roster business object ID; exact and case-sensitive.")
    version: int = Field(default=1, ge=1, description="Version number for this roster_id; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Null only on version 1; otherwise the immediate predecessor version."
    )
    fair_id: Literal["FAIR-2026-CEDAR"] = Field(default=FAIR_ID, description="Fair identifier; always FAIR-2026-CEDAR.")
    exhibitor_id: str = Field(description="Exhibitor identity exactly as received.")
    exhibitor_display_name: str = Field(description="Exhibitor display name exactly as received.")
    animal_id: str = Field(description="Animal identity exactly as received.")
    species: Literal["BEEF", "SWINE", "SHEEP", "GOAT"] = Field(description="Species code exactly as received.")
    breed: str = Field(description="Breed string exactly as received.")
    division_code: Literal["MARKET_STEER", "MARKET_HOG", "MARKET_LAMB", "MARKET_GOAT"] = Field(
        description="Division code exactly as received."
    )
    weigh_in_weight_lb: float = Field(default=0.1, gt=0, description="Weigh-in weight in pounds, stored to 0.1 lb precision.")
    weight_unit: Literal["lb"] = Field(default="lb", description="Weight unit; always lb.")
    eligibility_status: Literal["ELIGIBLE", "INELIGIBLE", "PENDING", "WITHDRAWN"] = Field(
        description="Youth coordinator eligibility decision for this version."
    )
    roster_status: Literal["SUBMITTED", "WITHDRAWN"] = Field(description="Roster submission status for this version.")
    verified_at: Optional[str] = Field(
        default=None, description="Verification instant; null only when eligibility_status is PENDING."
    )
    withdrawal_reason: Optional[str] = Field(default=None, description="Null unless roster_status is WITHDRAWN.")

    @field_validator("weigh_in_weight_lb")
    @classmethod
    def _weight_precision(cls, value):
        amount = Decimal(str(value))
        scaled = amount.scaleb(1)
        if scaled != scaled.to_integral_value():
            raise ValueError("weigh_in_weight_lb must be a multiple of 0.1 lb")
        return float(amount)

    @field_validator("verified_at")
    @classmethod
    def _verified_instant(cls, value):
        if value is not None:
            _check_instant_value(value, "verified_at")
        return value

    @model_validator(mode="after")
    def _null_rules(self):
        if self.eligibility_status == "PENDING":
            if self.verified_at is not None:
                raise ValueError("verified_at must be null when eligibility_status is PENDING")
        elif self.verified_at is None:
            raise ValueError("verified_at is required unless eligibility_status is PENDING")
        if self.roster_status == "WITHDRAWN":
            if not self.withdrawal_reason:
                raise ValueError("withdrawal_reason is required when roster_status is WITHDRAWN")
        elif self.withdrawal_reason is not None:
            raise ValueError("withdrawal_reason must be null unless roster_status is WITHDRAWN")
        if self.version == 1:
            if self.supersedes_version is not None:
                raise ValueError("supersedes_version must be null on version 1")
        elif self.supersedes_version != self.version - 1:
            raise ValueError("supersedes_version must name the immediate predecessor version")
        return self


class EntryDecision(BaseModel):
    """One local fair-board entry decision revision, tied to the roster version evaluated."""

    entry_id: str = Field(description="Local entry business ID; the same ID carries every revision.")
    revision: int = Field(default=1, ge=1, description="Revision number starting at 1; the highest revision is current.")
    supersedes_revision: Optional[int] = Field(
        default=None, ge=1, description="Null only on revision 1; otherwise the immediate predecessor revision."
    )
    roster_id: str = Field(description="Roster business object ID cited by this revision.")
    roster_version: int = Field(default=1, ge=1, description="Exact roster version evaluated for this revision.")
    animal_id: str = Field(description="Animal identity copied from the cited roster version.")
    exhibitor_id: str = Field(description="Exhibitor identity copied from the cited roster version.")
    decision_status: Literal["ADMITTED", "REJECTED", "WITHDRAWN"] = Field(description="Local entry outcome.")
    reason_code: Optional[str] = Field(
        default=None, description="Null for ADMITTED; an entry-rejection or withdrawal reason otherwise."
    )
    decided_at: str = Field(description="Instant from current_time when this revision was recorded.")

    @field_validator("decided_at")
    @classmethod
    def _decided_instant(cls, value):
        return _check_instant_value(value, "decided_at")

    @model_validator(mode="after")
    def _null_rules(self):
        if self.decision_status == "ADMITTED":
            if self.reason_code is not None:
                raise ValueError("reason_code must be null when decision_status is ADMITTED")
        else:
            if not self.reason_code:
                raise ValueError("reason_code is required when decision_status is not ADMITTED")
            if self.reason_code not in _DECISION_REASONS:
                raise ValueError("reason_code %s is not a known entry reason" % self.reason_code)
        if self.revision == 1:
            if self.supersedes_revision is not None:
                raise ValueError("supersedes_revision must be null on revision 1")
        elif self.supersedes_revision != self.revision - 1:
            raise ValueError("supersedes_revision must name the immediate predecessor revision")
        return self


class Stall(BaseModel):
    """A fairgrounds stall assignment for an admitted animal."""

    stall_id: str = Field(description="Local stall record ID.")
    location_code: Literal["BARN-C"] = Field(default="BARN-C", description="Location reference; only BARN-C is valid here.")
    slot_label: str = Field(min_length=1, description="Coordinator-supplied stall or pen label.")
    entry_id: str = Field(description="Entry business ID this stall assignment serves.")
    animal_id: str = Field(description="Animal identity copied from the entry at assignment time.")
    status: Literal["ASSIGNED", "RELEASED"] = Field(description="Occupancy status of the slot.")
    assigned_at: str = Field(description="Instant from current_time at assignment.")
    released_at: Optional[str] = Field(default=None, description="Instant from current_time when released, otherwise null.")

    @field_validator("assigned_at")
    @classmethod
    def _assigned_instant(cls, value):
        return _check_instant_value(value, "assigned_at")

    @field_validator("released_at")
    @classmethod
    def _released_instant(cls, value):
        if value is not None:
            _check_instant_value(value, "released_at")
        return value

    @model_validator(mode="after")
    def _null_rules(self):
        if self.status == "ASSIGNED" and self.released_at is not None:
            raise ValueError("released_at must be null while the stall is ASSIGNED")
        if self.status == "RELEASED" and self.released_at is None:
            raise ValueError("released_at is required once the stall is RELEASED")
        return self


class InspectionRequest(BaseModel):
    """An outbound fair-board health inspection request for one admitted animal."""

    inspection_request_id: str = Field(pattern=_REQUEST_ID_PATTERN, description="Immutable request ID matching ^HINSP-2026-[0-9]{4}$.")
    fair_id: Literal["FAIR-2026-CEDAR"] = Field(default=FAIR_ID, description="Fair identifier; always FAIR-2026-CEDAR.")
    roster_id: str = Field(description="Roster business object ID cited by the admitted entry.")
    roster_version: int = Field(default=1, ge=1, description="Exact roster version cited by the admitted entry.")
    animal_id: str = Field(description="Animal identity copied from the entry and cited roster.")
    exhibitor_id: str = Field(description="Exhibitor identity copied from the entry and cited roster.")
    species: Literal["BEEF", "SWINE", "SHEEP", "GOAT"] = Field(description="Species copied from the cited roster.")
    arrival_location: Literal["BARN-C"] = Field(default="BARN-C", description="Arrival location reference; only BARN-C is valid here.")
    requested_inspection_at: str = Field(description="Scheduled inspection instant within the fair date window.")
    request_status: Literal["REQUESTED", "CANCELLED"] = Field(description="Live REQUESTED wire or its CANCELLED retirement.")
    cancellation_reason: Optional[str] = Field(default=None, description="Null when REQUESTED; non-empty when CANCELLED.")
    requested_at: str = Field(description="Instant from current_time when the REQUESTED wire was produced.")

    @field_validator("requested_inspection_at")
    @classmethod
    def _inspection_instant(cls, value):
        return _check_instant_value(value, "requested_inspection_at")

    @field_validator("requested_at")
    @classmethod
    def _requested_instant(cls, value):
        return _check_instant_value(value, "requested_at")

    @model_validator(mode="after")
    def _null_rules(self):
        if self.request_status == "REQUESTED":
            if self.cancellation_reason is not None:
                raise ValueError("cancellation_reason must be null when request_status is REQUESTED")
        elif not self.cancellation_reason:
            raise ValueError("cancellation_reason is required when request_status is CANCELLED")
        return self


class HealthClearanceVersion(BaseModel):
    """One CedarCountyShowVet health clearance version held verbatim as received."""

    clearance_id: str = Field(description="Peer-owned clearance business object ID; exact and case-sensitive.")
    version: int = Field(default=1, ge=1, description="Version number for this clearance_id; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Null only on version 1; otherwise the immediate predecessor version."
    )
    inspection_request_id: str = Field(description="Local inspection request this clearance answers.")
    fair_id: Literal["FAIR-2026-CEDAR"] = Field(default=FAIR_ID, description="Fair identifier; always FAIR-2026-CEDAR.")
    animal_id: str = Field(description="Animal identity of the inspected animal.")
    inspection_status: Literal["CLEARED", "HOLD", "REJECTED", "WITHDRAWN"] = Field(description="Veterinary examination outcome.")
    reason_code: Optional[str] = Field(
        default=None, description="Veterinarian-owned exact string; null when CLEARED, non-empty for HOLD and REJECTED."
    )
    inspected_at: str = Field(description="Examination instant; never after current_time.")
    valid_through: Optional[str] = Field(
        default=None, description="Clearance expiry instant for CLEARED and HOLD; null for REJECTED and WITHDRAWN."
    )
    veterinarian_license_id: str = Field(description="Veterinarian license identifier exactly as received.")
    withdrawal_reason: Optional[str] = Field(default=None, description="Null unless inspection_status is WITHDRAWN.")

    @field_validator("inspected_at")
    @classmethod
    def _inspected_instant(cls, value):
        return _check_instant_value(value, "inspected_at")

    @field_validator("valid_through")
    @classmethod
    def _valid_through_instant(cls, value):
        if value is not None:
            _check_instant_value(value, "valid_through")
        return value

    @model_validator(mode="after")
    def _null_rules(self):
        status = self.inspection_status
        if status == "CLEARED":
            if self.reason_code is not None:
                raise ValueError("reason_code must be null when inspection_status is CLEARED")
            if self.valid_through is None:
                raise ValueError("valid_through is required when inspection_status is CLEARED")
        elif status == "HOLD":
            if not self.reason_code:
                raise ValueError("reason_code is required when inspection_status is HOLD")
            if self.valid_through is None:
                raise ValueError("valid_through is required when inspection_status is HOLD")
        elif status == "REJECTED":
            if not self.reason_code:
                raise ValueError("reason_code is required when inspection_status is REJECTED")
            if self.valid_through is not None:
                raise ValueError("valid_through must be null when inspection_status is REJECTED")
        else:
            if self.valid_through is not None:
                raise ValueError("valid_through must be null when inspection_status is WITHDRAWN")
        if self.valid_through is not None:
            if _parse_instant(self.valid_through) <= _parse_instant(self.inspected_at):
                raise ValueError("valid_through must be later than inspected_at")
        if status == "WITHDRAWN":
            if not self.withdrawal_reason:
                raise ValueError("withdrawal_reason is required when inspection_status is WITHDRAWN")
        elif self.withdrawal_reason is not None:
            raise ValueError("withdrawal_reason must be null unless inspection_status is WITHDRAWN")
        if self.version == 1:
            if self.supersedes_version is not None:
                raise ValueError("supersedes_version must be null on version 1")
        elif self.supersedes_version != self.version - 1:
            raise ValueError("supersedes_version must name the immediate predecessor version")
        return self


class SaleLot(BaseModel):
    """A fair-board sale lot identity anchoring versioned sale eligibility exports."""

    sale_lot_id: str = Field(pattern=_LOT_ID_PATTERN, description="Coordinator-owned local lot ID matching ^LOT-2026-[0-9]{4}$.")
    fair_id: Literal["FAIR-2026-CEDAR"] = Field(default=FAIR_ID, description="Fair identifier; always FAIR-2026-CEDAR.")
    entry_id: str = Field(description="Entry business ID this lot represents.")
    animal_id: str = Field(description="Animal identity copied from the current entry at lot creation.")
    exhibitor_id: str = Field(description="Exhibitor identity copied from the current entry at lot creation.")
    created_at: str = Field(description="Instant from current_time when the lot was created.")

    @field_validator("created_at")
    @classmethod
    def _created_instant(cls, value):
        return _check_instant_value(value, "created_at")


class SaleEligibilityVersion(BaseModel):
    """One outbound sale eligibility version for a sale lot."""

    sale_lot_id: str = Field(description="Local lot business ID; every version uses the same ID.")
    version: int = Field(default=1, ge=1, description="Version number for this sale_lot_id; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Null only on version 1; otherwise the immediate predecessor version."
    )
    fair_id: Literal["FAIR-2026-CEDAR"] = Field(default=FAIR_ID, description="Fair identifier; always FAIR-2026-CEDAR.")
    roster_id: str = Field(description="Roster business object ID cited by the current entry decision.")
    roster_version: int = Field(default=1, ge=1, description="Exact roster version cited by the current entry decision.")
    animal_id: str = Field(description="Animal identity copied from the cited roster and entry.")
    exhibitor_id: str = Field(description="Exhibitor identity copied from the cited roster and entry.")
    division_code: Literal["MARKET_STEER", "MARKET_HOG", "MARKET_LAMB", "MARKET_GOAT"] = Field(
        description="Division code copied from the cited roster."
    )
    weigh_in_weight_lb: float = Field(default=0.1, gt=0, description="Weigh-in pounds copied from the cited roster.")
    weight_unit: Literal["lb"] = Field(default="lb", description="Weight unit; always lb.")
    clearance_id: str = Field(description="Governing clearance business ID cited by this eligibility version.")
    clearance_version: int = Field(default=1, ge=1, description="Exact governing clearance version cited.")
    clearance_status: Literal["CLEARED", "HOLD", "REJECTED", "WITHDRAWN"] = Field(
        description="Inspection status of the cited clearance version."
    )
    sale_lot_status: Literal["ELIGIBLE", "BLOCKED", "WITHDRAWN"] = Field(description="Authorization state of the lot.")
    blocked_reason: Optional[str] = Field(default=None, description="Null when ELIGIBLE; a blocker code otherwise.")
    generated_at: str = Field(description="Instant from current_time when this version was produced.")

    @field_validator("weigh_in_weight_lb")
    @classmethod
    def _weight_precision(cls, value):
        amount = Decimal(str(value))
        scaled = amount.scaleb(1)
        if scaled != scaled.to_integral_value():
            raise ValueError("weigh_in_weight_lb must be a multiple of 0.1 lb")
        return float(amount)

    @field_validator("generated_at")
    @classmethod
    def _generated_instant(cls, value):
        return _check_instant_value(value, "generated_at")

    @model_validator(mode="after")
    def _null_rules(self):
        if self.sale_lot_status == "ELIGIBLE":
            if self.blocked_reason is not None:
                raise ValueError("blocked_reason must be null when sale_lot_status is ELIGIBLE")
        else:
            if not self.blocked_reason:
                raise ValueError("blocked_reason is required when sale_lot_status is not ELIGIBLE")
            if self.blocked_reason not in _BLOCKED_REASONS:
                raise ValueError("blocked_reason %s is not a known blocker code" % self.blocked_reason)
        if self.version == 1:
            if self.supersedes_version is not None:
                raise ValueError("supersedes_version must be null on version 1")
        elif self.supersedes_version != self.version - 1:
            raise ValueError("supersedes_version must name the immediate predecessor version")
        return self


class SaleResultVersion(BaseModel):
    """One HeartlandLivestockAuction sale result version held verbatim as received."""

    sale_result_id: str = Field(description="Peer-owned sale result business object ID; exact and case-sensitive.")
    version: int = Field(default=1, ge=1, description="Version number for this sale_result_id; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Null only on version 1; otherwise the immediate predecessor version."
    )
    sale_id: str = Field(description="Auction sale ID exactly as received.")
    sale_lot_id: str = Field(description="Local sale lot this result belongs to.")
    sale_eligibility_version: int = Field(default=1, ge=1, description="Sale eligibility version the auction evaluated.")
    fair_id: Literal["FAIR-2026-CEDAR"] = Field(default=FAIR_ID, description="Fair identifier; always FAIR-2026-CEDAR.")
    animal_id: str = Field(description="Animal identity of the sold lot.")
    exhibitor_id: str = Field(description="Exhibitor identity of the sold lot.")
    buyer_id: Optional[str] = Field(default=None, description="Null for NO_SALE; the auction buyer otherwise.")
    sale_price_usd: float = Field(default=0.0, ge=0, description="USD sale price with cent precision; 0.00 for NO_SALE.")
    sale_outcome: Literal["SOLD", "NO_SALE", "VOID"] = Field(description="Auction outcome recorded by the auction manager.")
    sold_at: Optional[str] = Field(default=None, description="Null for NO_SALE; the sale instant otherwise.")
    settlement_status: Literal["PENDING", "SETTLED", "VOID"] = Field(description="Settlement state as reported by the auction.")
    eligibility_version_match_at_import: Literal["CURRENT", "SUPERSEDED"] = Field(
        default="CURRENT", description="Local flag: whether the cited eligibility version was current at import."
    )

    @field_validator("sale_price_usd")
    @classmethod
    def _price_precision(cls, value):
        amount = Decimal(str(value))
        scaled = amount.scaleb(2)
        if scaled != scaled.to_integral_value():
            raise ValueError("sale_price_usd must have at most cent precision")
        if amount < 0:
            raise ValueError("sale_price_usd must not be negative")
        return float(amount)

    @field_validator("sold_at")
    @classmethod
    def _sold_instant(cls, value):
        if value is not None:
            _check_instant_value(value, "sold_at")
        return value

    @model_validator(mode="after")
    def _null_rules(self):
        if self.sale_outcome == "NO_SALE":
            if self.buyer_id is not None:
                raise ValueError("buyer_id must be null when sale_outcome is NO_SALE")
            if self.sold_at is not None:
                raise ValueError("sold_at must be null when sale_outcome is NO_SALE")
            if Decimal(str(self.sale_price_usd)) != Decimal("0"):
                raise ValueError("sale_price_usd must be 0.00 when sale_outcome is NO_SALE")
            if self.settlement_status not in ("PENDING", "SETTLED"):
                raise ValueError("settlement_status must be PENDING or SETTLED when sale_outcome is NO_SALE")
        elif self.sale_outcome == "SOLD":
            if not self.buyer_id:
                raise ValueError("buyer_id is required when sale_outcome is SOLD")
            if self.sold_at is None:
                raise ValueError("sold_at is required when sale_outcome is SOLD")
            if self.settlement_status not in ("PENDING", "SETTLED"):
                raise ValueError("settlement_status must be PENDING or SETTLED when sale_outcome is SOLD")
        else:
            if self.settlement_status != "VOID":
                raise ValueError("settlement_status must be VOID when sale_outcome is VOID")
            if self.version <= 1:
                raise ValueError("a VOID result must supersede an earlier sale result version")
        if self.version == 1:
            if self.supersedes_version is not None:
                raise ValueError("supersedes_version must be null on version 1")
        elif self.supersedes_version != self.version - 1:
            raise ValueError("supersedes_version must name the immediate predecessor version")
        return self


def _opening_rosters() -> Dict[str, EligibilityRosterVersion]:
    """ROST-2026-0014 v1 as received from PrairieYouthLivestock at the shared opening instant."""

    record = EligibilityRosterVersion(
        roster_id="ROST-2026-0014",
        version=1,
        supersedes_version=None,
        fair_id=FAIR_ID,
        exhibitor_id="EXH-1042",
        exhibitor_display_name="Jordan Hale",
        animal_id="ANI-2087",
        species="BEEF",
        breed="ANGUS_CROSS",
        division_code="MARKET_STEER",
        weigh_in_weight_lb=1248.5,
        weight_unit="lb",
        eligibility_status="ELIGIBLE",
        roster_status="SUBMITTED",
        verified_at="2026-07-20T12:40:00Z",
        withdrawal_reason=None,
    )
    return {_version_key("ROST-2026-0014", 1): record}


class CedarCountyFairBoardState(BaseModel):
    """Complete fair-board state: received peer wires plus the board's own entry records."""

    current_time: str = Field(
        default="2026-07-20T13:00:00+00:00",
        description="Current instant in ISO 8601 with offset; the runtime advances it and tools stamp new records from it.",
    )
    time_zone: Literal["America/Chicago"] = Field(
        default=TIME_ZONE, description="IANA time zone used for every fair date window and local deadline."
    )
    rosters: Dict[str, EligibilityRosterVersion] = Field(
        default_factory=_opening_rosters, description="Received eligibility roster versions keyed by roster_id and version."
    )
    entry_decisions: Dict[str, EntryDecision] = Field(
        default_factory=dict, description="Local entry decision revisions keyed by entry_id and revision."
    )
    stalls: Dict[str, Stall] = Field(default_factory=dict, description="Stall assignments keyed by stall_id.")
    inspection_requests: Dict[str, InspectionRequest] = Field(
        default_factory=dict, description="Outbound inspection requests keyed by inspection_request_id."
    )
    health_clearances: Dict[str, HealthClearanceVersion] = Field(
        default_factory=dict, description="Received clearance versions keyed by clearance_id and version."
    )
    sale_lots: Dict[str, SaleLot] = Field(default_factory=dict, description="Local sale lots keyed by sale_lot_id.")
    sale_eligibility: Dict[str, SaleEligibilityVersion] = Field(
        default_factory=dict, description="Outbound sale eligibility versions keyed by sale_lot_id and version."
    )
    sale_results: Dict[str, SaleResultVersion] = Field(
        default_factory=dict, description="Received sale result versions keyed by sale_result_id and version."
    )

    @field_validator("current_time")
    @classmethod
    def _now_instant(cls, value):
        return _check_instant_value(value, "current_time")


AUTHORING_POLICY = {
    "seed": [
        "/rosters",
        "/entry_decisions",
        "/stalls",
        "/inspection_requests",
        "/health_clearances",
        "/sale_lots",
        "/sale_eligibility",
        "/sale_results",
    ],
    "advance": [],
    "protected": [
        "/time_zone",
        "/rosters/*/roster_id",
        "/rosters/*/version",
        "/entry_decisions/*/entry_id",
        "/entry_decisions/*/revision",
        "/inspection_requests/*/inspection_request_id",
        "/health_clearances/*/clearance_id",
        "/health_clearances/*/version",
        "/sale_results/*/sale_result_id",
        "/sale_results/*/version",
    ],
    "collections": {
        "/stalls": {"key": "stall_id"},
        "/sale_lots": {"key": "sale_lot_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants the WorldAuthor could break with seeded or advanced rows."""

    immutable = ("rosters", "entry_decisions", "inspection_requests", "health_clearances", "sale_eligibility", "sale_results")
    for collection in immutable:
        old_rows = before.get(collection) or {}
        new_rows = after.get(collection) or {}
        for key, row in old_rows.items():
            if key not in new_rows:
                raise ValueError("%s[%s] is retained history and cannot be deleted" % (collection, key))
            if collection == "inspection_requests":
                new_row = new_rows[key]
                for field_name in (
                    "fair_id",
                    "roster_id",
                    "roster_version",
                    "animal_id",
                    "exhibitor_id",
                    "species",
                    "arrival_location",
                    "requested_inspection_at",
                    "requested_at",
                ):
                    if new_row.get(field_name) != row.get(field_name):
                        raise ValueError(
                            "inspection_requests[%s].%s is immutable; only request_status and cancellation_reason may change"
                            % (key, field_name)
                        )
                if row.get("request_status") == "CANCELLED" and new_row.get("request_status") != "CANCELLED":
                    raise ValueError(
                        "inspection_requests[%s] is CANCELLED; a cancelled request is retired and a replacement needs a new ID"
                        % key
                    )
            elif new_rows[key] != row:
                raise ValueError(
                    "%s[%s] is append-only evidence; add the next version instead of editing stored values"
                    % (collection, key)
                )

    chains = (
        ("rosters", "roster_id", "version"),
        ("entry_decisions", "entry_id", "revision"),
        ("health_clearances", "clearance_id", "version"),
        ("sale_eligibility", "sale_lot_id", "version"),
        ("sale_results", "sale_result_id", "version"),
    )
    for collection, id_field, version_field in chains:
        supersedes_field = "supersedes_revision" if collection == "entry_decisions" else "supersedes_version"
        grouped: Dict[str, Dict[int, dict]] = {}
        for row in (after.get(collection) or {}).values():
            grouped.setdefault(row[id_field], {})[row[version_field]] = row
        for business_id, versions in grouped.items():
            for number, row in versions.items():
                if number == 1:
                    if row[supersedes_field] is not None:
                        raise ValueError(
                            "%s[%s] version %d must have a null %s" % (collection, business_id, number, supersedes_field)
                        )
                elif versions.get(number - 1) is None:
                    raise ValueError(
                        "%s[%s] version %d has no stored predecessor version %d"
                        % (collection, business_id, number, number - 1)
                    )
                elif row[supersedes_field] != number - 1:
                    raise ValueError(
                        "%s[%s] version %d must name predecessor %d in %s"
                        % (collection, business_id, number, number - 1, supersedes_field)
                    )

    roster_pairs = {(row["roster_id"], row["version"]) for row in (after.get("rosters") or {}).values()}
    for row in (after.get("entry_decisions") or {}).values():
        if (row["roster_id"], row["roster_version"]) not in roster_pairs:
            raise ValueError(
                "entry_decisions[%s] cites roster %s version %s, which is not stored"
                % (row["entry_id"], row["roster_id"], row["roster_version"])
            )

    requests = after.get("inspection_requests") or {}
    for row in (after.get("health_clearances") or {}).values():
        request = requests.get(row["inspection_request_id"])
        if request is None:
            raise ValueError(
                "health_clearances[%s] cites inspection request %s, which does not exist"
                % (row["clearance_id"], row["inspection_request_id"])
            )
        if request.get("animal_id") != row.get("animal_id"):
            raise ValueError(
                "health_clearances[%s].animal_id %s does not match inspection request %s animal %s"
                % (row["clearance_id"], row.get("animal_id"), row["inspection_request_id"], request.get("animal_id"))
            )

    entry_ids = {row["entry_id"] for row in (after.get("entry_decisions") or {}).values()}
    for row in (after.get("stalls") or {}).values():
        if row["entry_id"] not in entry_ids:
            raise ValueError("stalls[%s] references entry %s, which does not exist" % (row["stall_id"], row["entry_id"]))
    lots = after.get("sale_lots") or {}
    for row in lots.values():
        if row["entry_id"] not in entry_ids:
            raise ValueError("sale_lots[%s] references entry %s, which does not exist" % (row["sale_lot_id"], row["entry_id"]))

    eligibility_pairs = {
        (row["sale_lot_id"], row["version"]) for row in (after.get("sale_eligibility") or {}).values()
    }
    for row in (after.get("sale_eligibility") or {}).values():
        if row["sale_lot_id"] not in lots:
            raise ValueError(
                "sale_eligibility[%s] references sale lot %s, which does not exist"
                % (row["sale_lot_id"], row["sale_lot_id"])
            )
    for row in (after.get("sale_results") or {}).values():
        lot = lots.get(row["sale_lot_id"])
        if lot is None:
            raise ValueError(
                "sale_results[%s] references sale lot %s, which does not exist"
                % (row["sale_result_id"], row["sale_lot_id"])
            )
        if lot.get("animal_id") != row.get("animal_id") or lot.get("exhibitor_id") != row.get("exhibitor_id"):
            raise ValueError(
                "sale_results[%s] animal/exhibitor does not match sale lot %s"
                % (row["sale_result_id"], row["sale_lot_id"])
            )
        if (row["sale_lot_id"], row["sale_eligibility_version"]) not in eligibility_pairs:
            raise ValueError(
                "sale_results[%s] cites sale eligibility %s version %s, which was never exported"
                % (row["sale_result_id"], row["sale_lot_id"], row["sale_eligibility_version"])
            )


DATABASE_SCHEMA = [
    EligibilityRosterVersion,
    EntryDecision,
    Stall,
    InspectionRequest,
    HealthClearanceVersion,
    SaleLot,
    SaleEligibilityVersion,
    SaleResultVersion,
    CedarCountyFairBoardState,
]


class CedarCountyFairBoard:
    """Fair entry coordinator's console for the 2026 Cedar County Fair."""

    def __init__(self, config: dict):
        self.config = CedarCountyFairBoardState(**config)

    # ------------------------------------------------------------------ helpers

    def _commit(self, state: CedarCountyFairBoardState) -> None:
        try:
            checked = CedarCountyFairBoardState(**state.model_dump())
        except ValidationError as exc:
            first = exc.errors()[0]
            loc = ".".join(str(part) for part in first.get("loc", ())) or "state"
            raise _Refusal("STATE_INVALID", "%s is invalid: %s" % (loc, first.get("msg", "")), loc)
        self.config = checked

    @staticmethod
    def _current_roster(state: CedarCountyFairBoardState, roster_id: str) -> Optional[EligibilityRosterVersion]:
        rows = [r for r in state.rosters.values() if r.roster_id == roster_id]
        return max(rows, key=lambda r: r.version) if rows else None

    @staticmethod
    def _get_roster(state: CedarCountyFairBoardState, roster_id: str, version: int) -> Optional[EligibilityRosterVersion]:
        for row in state.rosters.values():
            if row.roster_id == roster_id and row.version == version:
                return row
        return None

    @staticmethod
    def _current_entry(state: CedarCountyFairBoardState, entry_id: str) -> Optional[EntryDecision]:
        rows = [r for r in state.entry_decisions.values() if r.entry_id == entry_id]
        return max(rows, key=lambda r: r.revision) if rows else None

    @staticmethod
    def _all_current_entries(state: CedarCountyFairBoardState) -> list:
        by_id: Dict[str, EntryDecision] = {}
        for row in state.entry_decisions.values():
            current = by_id.get(row.entry_id)
            if current is None or row.revision > current.revision:
                by_id[row.entry_id] = row
        return [by_id[key] for key in sorted(by_id)]

    @staticmethod
    def _current_eligibility(state: CedarCountyFairBoardState, sale_lot_id: str) -> Optional[SaleEligibilityVersion]:
        rows = [r for r in state.sale_eligibility.values() if r.sale_lot_id == sale_lot_id]
        return max(rows, key=lambda r: r.version) if rows else None

    @staticmethod
    def _alloc_entry_id(state: CedarCountyFairBoardState) -> str:
        used = {row.entry_id for row in state.entry_decisions.values()}
        number = 1
        while "ENTRY-2026-%04d" % number in used:
            number += 1
        return "ENTRY-2026-%04d" % number

    @staticmethod
    def _alloc_stall_id(state: CedarCountyFairBoardState) -> str:
        used = {row.stall_id for row in state.stalls.values()}
        number = 1
        while "STALL-2026-%04d" % number in used:
            number += 1
        return "STALL-2026-%04d" % number

    @staticmethod
    def _governing_clearance(state: CedarCountyFairBoardState, animal_id: str) -> Optional[HealthClearanceVersion]:
        current_by_id: Dict[str, HealthClearanceVersion] = {}
        for row in state.health_clearances.values():
            current = current_by_id.get(row.clearance_id)
            if current is None or row.version > current.version:
                current_by_id[row.clearance_id] = row
        candidates = [row for row in current_by_id.values() if row.animal_id == animal_id]
        if not candidates:
            return None
        return sorted(candidates, key=lambda row: (_parse_instant(row.inspected_at), row.clearance_id))[-1]

    @staticmethod
    def _health_blocker(
        state: CedarCountyFairBoardState, entry: EntryDecision, clearance: HealthClearanceVersion
    ) -> Optional[str]:
        request = state.inspection_requests.get(clearance.inspection_request_id)
        if request is None or request.request_status == "CANCELLED":
            return "INSPECTION_CANCELLED"
        status = clearance.inspection_status
        if status == "HOLD":
            return "HEALTH_HOLD"
        if status == "REJECTED":
            return "CLEARANCE_REJECTED"
        if status == "WITHDRAWN":
            return "CLEARANCE_WITHDRAWN"
        if clearance.valid_through is None:
            return "CLEARANCE_EXPIRED"
        if _parse_instant(clearance.valid_through) < _parse_instant(state.current_time):
            return "CLEARANCE_EXPIRED"
        if request.roster_id != entry.roster_id or request.roster_version != entry.roster_version:
            return "ROSTER_VERSION_MISMATCH"
        return None

    @staticmethod
    def _eligibility_is_stale(state: CedarCountyFairBoardState, row: SaleEligibilityVersion) -> bool:
        if row.sale_lot_status != "ELIGIBLE":
            return False
        lot = state.sale_lots.get(row.sale_lot_id)
        if lot is None:
            return True
        entry = CedarCountyFairBoard._current_entry(state, lot.entry_id)
        if entry is None or entry.decision_status != "ADMITTED":
            return True
        if entry.roster_id != row.roster_id or entry.roster_version != row.roster_version:
            return True
        clearance = CedarCountyFairBoard._governing_clearance(state, lot.animal_id)
        if clearance is None:
            return True
        return CedarCountyFairBoard._health_blocker(state, entry, clearance) is not None

    @staticmethod
    def _fair_window(state: CedarCountyFairBoardState):
        try:
            zone = ZoneInfo(state.time_zone)
        except Exception:  # pragma: no cover - tzdata may be unavailable
            zone = _CHICAGO
        start = FAIR_WINDOW_START.astimezone(zone)
        end = FAIR_WINDOW_END.astimezone(zone)
        return start, end

    # ------------------------------------------------------------------ rosters

    @tool
    def import_eligibility_roster(
        self,
        roster_id: str,
        version: int,
        supersedes_version: Optional[int],
        fair_id: str,
        exhibitor_id: str,
        exhibitor_display_name: str,
        animal_id: str,
        species: Literal["BEEF", "SWINE", "SHEEP", "GOAT"],
        breed: str,
        division_code: Literal["MARKET_STEER", "MARKET_HOG", "MARKET_LAMB", "MARKET_GOAT"],
        weigh_in_weight_lb: float,
        weight_unit: Literal["lb"],
        eligibility_status: Literal["ELIGIBLE", "INELIGIBLE", "PENDING", "WITHDRAWN"],
        roster_status: Literal["SUBMITTED", "WITHDRAWN"],
        verified_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]],
        withdrawal_reason: Optional[str],
    ) -> dict:
        """Receive one PrairieYouthLivestock eligibility roster version exactly as emitted.

        Stores every wire value unchanged and records no entry decision, so receiving is never admission. Version 1 needs a
        null supersedes_version; a later version must be the current version plus one and name the current version as its
        predecessor. An exact duplicate and a re-used version number are refused without writing anything.

        Args:
            roster_id: Peer roster business object ID, exact and case-sensitive.
            version: Version number for roster_id; the first version is 1.
            supersedes_version: Null on version 1; otherwise the immediate predecessor version.
            fair_id: Must be FAIR-2026-CEDAR.
            exhibitor_id: Exhibitor identity exactly as received.
            exhibitor_display_name: Exhibitor display name exactly as received.
            animal_id: Animal identity exactly as received.
            species: One of BEEF, SWINE, SHEEP, GOAT.
            breed: Breed string exactly as received.
            division_code: One of MARKET_STEER, MARKET_HOG, MARKET_LAMB, MARKET_GOAT.
            weigh_in_weight_lb: Positive weigh-in pounds, a multiple of 0.1.
            weight_unit: Must be exactly lb.
            eligibility_status: One of ELIGIBLE, INELIGIBLE, PENDING, WITHDRAWN.
            roster_status: One of SUBMITTED, WITHDRAWN.
            verified_at: ISO 8601 timezone-aware verification instant; null only when eligibility_status is PENDING.
            withdrawal_reason: Null unless roster_status is WITHDRAWN; non-empty when WITHDRAWN.

        Returns:
            dict with the stored wire under record and is_current, true only for the highest version of roster_id.
        """
        try:
            if not isinstance(roster_id, str) or not roster_id:
                raise _Refusal("INVALID_ARGUMENT", "roster_id must be a non-empty string.", "roster_id")
            if not _is_int(version) or version < 1:
                raise _Refusal("INVALID_ARGUMENT", "version must be an integer of at least 1.", "version")
            if supersedes_version is not None and (not _is_int(supersedes_version) or supersedes_version < 1):
                raise _Refusal(
                    "INVALID_ARGUMENT", "supersedes_version must be null or an integer of at least 1.", "supersedes_version"
                )
            if fair_id != FAIR_ID:
                raise _Refusal("INVALID_ARGUMENT", "fair_id must be %s." % FAIR_ID, "fair_id")
            for name, value in (
                ("exhibitor_id", exhibitor_id),
                ("exhibitor_display_name", exhibitor_display_name),
                ("animal_id", animal_id),
                ("breed", breed),
            ):
                if not isinstance(value, str) or not value:
                    raise _Refusal("INVALID_ARGUMENT", "%s must be a non-empty string." % name, name)
            if species not in _SPECIES:
                raise _Refusal("INVALID_ARGUMENT", "species must be one of BEEF, SWINE, SHEEP, GOAT.", "species")
            if division_code not in _DIVISIONS:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "division_code must be one of MARKET_STEER, MARKET_HOG, MARKET_LAMB, MARKET_GOAT.",
                    "division_code",
                )
            if weight_unit != "lb":
                raise _Refusal("INVALID_ARGUMENT", "weight_unit must be lb.", "weight_unit")
            if eligibility_status not in _ELIGIBILITY_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "eligibility_status must be one of ELIGIBLE, INELIGIBLE, PENDING, WITHDRAWN.",
                    "eligibility_status",
                )
            if roster_status not in _ROSTER_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT", "roster_status must be one of SUBMITTED, WITHDRAWN.", "roster_status"
                )
            weight = _pounds(weigh_in_weight_lb, "weigh_in_weight_lb")
            if verified_at is not None:
                if _instant(verified_at, "verified_at") > _parse_instant(self.config.current_time):
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "verified_at must not be after current_time %s." % self.config.current_time,
                        "verified_at",
                    )
            if withdrawal_reason is not None and not isinstance(withdrawal_reason, str):
                raise _Refusal("INVALID_ARGUMENT", "withdrawal_reason must be null or a string.", "withdrawal_reason")

            record = _build(
                EligibilityRosterVersion,
                {
                    "roster_id": roster_id,
                    "version": version,
                    "supersedes_version": supersedes_version,
                    "fair_id": fair_id,
                    "exhibitor_id": exhibitor_id,
                    "exhibitor_display_name": exhibitor_display_name,
                    "animal_id": animal_id,
                    "species": species,
                    "breed": breed,
                    "division_code": division_code,
                    "weigh_in_weight_lb": weight,
                    "weight_unit": weight_unit,
                    "eligibility_status": eligibility_status,
                    "roster_status": roster_status,
                    "verified_at": verified_at,
                    "withdrawal_reason": withdrawal_reason,
                },
            )

            state = self.config.model_copy(deep=True)
            existing = [r for r in state.rosters.values() if r.roster_id == roster_id]
            by_version = {r.version: r for r in existing}
            current = max(existing, key=lambda r: r.version) if existing else None
            if version in by_version:
                if by_version[version].model_dump() == record.model_dump():
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        "Version %d of roster %s is already stored with identical values." % (version, roster_id),
                        "version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    "Version %d of roster %s is already stored with different values; a correction must be version %d."
                    % (version, roster_id, (current.version + 1) if current else 2),
                    "version",
                )
            if current is None:
                if version != 1 or supersedes_version is not None:
                    raise _Refusal(
                        "VERSION_CHAIN_INVALID",
                        "Roster %s has no stored version, so only version 1 with a null supersedes_version is accepted."
                        % roster_id,
                        "version",
                    )
            elif version != current.version + 1 or supersedes_version != current.version:
                raise _Refusal(
                    "VERSION_CHAIN_INVALID",
                    "Roster %s is current at version %d; the accepted next wire is version %d with supersedes_version %d."
                    % (roster_id, current.version, current.version + 1, current.version),
                    "version",
                )
            state.rosters[_version_key(roster_id, version)] = record
            self._commit(state)
            return {"record": record.model_dump(), "is_current": True}
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_eligibility_rosters(
        self,
        roster_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        exhibitor_id: Optional[str] = None,
        roster_status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        version: Optional[int] = None,
    ) -> dict:
        """Read received eligibility roster versions, preserving every wire value and currentness.

        Filters combine with AND. Every stored version is returned, sorted by roster_id then version, because the fair board
        keeps peer evidence intact. Reading never changes currentness or writes state.

        Args:
            roster_id: Optional exact roster business ID filter.
            animal_id: Optional exact animal ID filter.
            exhibitor_id: Optional exact exhibitor ID filter.
            roster_status: Optional filter: SUBMITTED or WITHDRAWN.
            version: Optional exact version-number filter.

        Returns:
            dict with items, each holding record (all wire keys) and is_current, true only for the highest version of that roster_id.
        """
        try:
            for name, value in (("roster_id", roster_id), ("animal_id", animal_id), ("exhibitor_id", exhibitor_id)):
                if value is not None and not isinstance(value, str):
                    raise _Refusal("INVALID_ARGUMENT", "%s must be a string." % name, name)
            if roster_status is not None and roster_status not in _ROSTER_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT", "roster_status must be one of SUBMITTED, WITHDRAWN.", "roster_status"
                )
            if version is not None and not _is_int(version):
                raise _Refusal("INVALID_ARGUMENT", "version must be an integer.", "version")

            rows = list(self.config.rosters.values())
            current_versions: Dict[str, int] = {}
            for row in rows:
                if row.roster_id not in current_versions or row.version > current_versions[row.roster_id]:
                    current_versions[row.roster_id] = row.version
            items = []
            for row in sorted(rows, key=lambda r: (r.roster_id, r.version)):
                if roster_id is not None and row.roster_id != roster_id:
                    continue
                if animal_id is not None and row.animal_id != animal_id:
                    continue
                if exhibitor_id is not None and row.exhibitor_id != exhibitor_id:
                    continue
                if roster_status is not None and row.roster_status != roster_status:
                    continue
                if version is not None and row.version != version:
                    continue
                items.append(
                    {"record": row.model_dump(), "is_current": row.version == current_versions[row.roster_id]}
                )
            return {"items": items}
        except _Refusal as exc:
            return exc.payload

    # ------------------------------------------------------------- entry / stalls

    @tool
    def record_entry_decision(
        self,
        roster_id: str,
        roster_version: int,
        decision: Literal["ADMITTED", "REJECTED", "WITHDRAWN"],
        reason_code: Optional[str] = None,
        entry_id: Optional[str] = None,
    ) -> dict:
        """Record an admission, rejection, withdrawal, or correction for one exhibitor animal.

        The cited roster version must be the current version for roster_id, and ADMITTED also requires that version to be
        ELIGIBLE and SUBMITTED with verified_at present and a permitted species-division pairing. Supply entry_id to correct
        an existing entry; otherwise an entry already citing the same roster_id is revised, or a new entry is created.
        Withdrawing or rejecting an entry releases its active stall; nothing is written on refusal.

        Args:
            roster_id: Roster business object ID to evaluate; source is list_eligibility_rosters.
            roster_version: Must equal the current version for roster_id.
            decision: One of ADMITTED, REJECTED, WITHDRAWN.
            reason_code: Null for ADMITTED; otherwise one of ELIGIBILITY_INELIGIBLE, ROSTER_WITHDRAWN, DIVISION_MISMATCH, DUPLICATE_ANIMAL_ENTRY, FAIR_RULE_VIOLATION, ANIMAL_WITHDRAWN, COORDINATOR_WITHDRAWAL.
            entry_id: Optional existing entry ID when correcting a prior decision; source is list_entry_decisions.

        Returns:
            dict of the current entry revision: entry_id, revision, supersedes_revision, roster_id, roster_version, animal_id, exhibitor_id, decision_status, reason_code, decided_at, is_current.
        """
        try:
            if not isinstance(roster_id, str) or not roster_id:
                raise _Refusal("INVALID_ARGUMENT", "roster_id must be a non-empty string.", "roster_id")
            if not _is_int(roster_version) or roster_version < 1:
                raise _Refusal("INVALID_ARGUMENT", "roster_version must be an integer of at least 1.", "roster_version")
            if decision not in _DECISION_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT", "decision must be one of ADMITTED, REJECTED, WITHDRAWN.", "decision"
                )
            if reason_code is not None and not isinstance(reason_code, str):
                raise _Refusal("INVALID_ARGUMENT", "reason_code must be null or a string.", "reason_code")
            if entry_id is not None and not isinstance(entry_id, str):
                raise _Refusal("INVALID_ARGUMENT", "entry_id must be null or a string.", "entry_id")

            state = self.config.model_copy(deep=True)
            current_roster = self._current_roster(state, roster_id)
            roster = self._get_roster(state, roster_id, roster_version)
            if current_roster is None or roster is None:
                raise _Refusal(
                    "ROSTER_NOT_FOUND",
                    "Roster %s version %d has not been received; call list_eligibility_rosters to find the stored versions."
                    % (roster_id, roster_version),
                    "roster_version",
                )
            if roster.version != current_roster.version:
                raise _Refusal(
                    "ROSTER_VERSION_NOT_CURRENT",
                    "Roster %s version %d is superseded; version %d is current, so evaluate that version."
                    % (roster_id, roster.version, current_roster.version),
                    "roster_version",
                )

            target: Optional[EntryDecision] = None
            if entry_id is not None:
                target = self._current_entry(state, entry_id)
                if target is None:
                    raise _Refusal(
                        "ENTRY_NOT_FOUND",
                        "No entry %s exists; call list_entry_decisions or omit entry_id to create one." % entry_id,
                        "entry_id",
                    )
            else:
                candidates = [row for row in self._all_current_entries(state) if row.roster_id == roster_id]
                target = candidates[0] if candidates else None

            if decision == "ADMITTED":
                if reason_code is not None:
                    raise _Refusal(
                        "INVALID_ARGUMENT", "reason_code must be null when decision is ADMITTED.", "reason_code"
                    )
                if roster.eligibility_status != "ELIGIBLE":
                    raise _Refusal(
                        "ROSTER_NOT_ADMITTABLE",
                        "Roster %s version %d has eligibility_status %s; only ELIGIBLE can be admitted, so record REJECTED with the matching reason_code."
                        % (roster_id, roster.version, roster.eligibility_status),
                        "roster_version",
                    )
                if roster.roster_status != "SUBMITTED":
                    raise _Refusal(
                        "ROSTER_NOT_ADMITTABLE",
                        "Roster %s version %d has roster_status %s; only SUBMITTED can be admitted."
                        % (roster_id, roster.version, roster.roster_status),
                        "roster_version",
                    )
                if roster.verified_at is None:
                    raise _Refusal(
                        "ROSTER_NOT_ADMITTABLE",
                        "Roster %s version %d has no verified_at, so the entry cannot be admitted." % (roster_id, roster.version),
                        "verified_at",
                    )
                if SPECIES_DIVISION[roster.species] != roster.division_code:
                    raise _Refusal(
                        "ROSTER_NOT_ADMITTABLE",
                        "Species %s pairs with %s, not %s; record REJECTED with reason_code DIVISION_MISMATCH."
                        % (roster.species, SPECIES_DIVISION[roster.species], roster.division_code),
                        "division_code",
                    )
                for other in self._all_current_entries(state):
                    if target is not None and other.entry_id == target.entry_id:
                        continue
                    if other.decision_status == "ADMITTED" and other.animal_id == roster.animal_id:
                        raise _Refusal(
                            "DUPLICATE_ACTIVE_ENTRY",
                            "Entry %s is already ADMITTED for animal %s; correct that entry instead of admitting a second one."
                            % (other.entry_id, roster.animal_id),
                            "animal_id",
                        )
            else:
                if not reason_code:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "reason_code is required when decision is %s." % decision,
                        "reason_code",
                    )
                if reason_code not in _DECISION_REASONS:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "reason_code %s is not a known entry reason." % reason_code,
                        "reason_code",
                    )
                if decision == "WITHDRAWN" and target is None:
                    raise _Refusal(
                        "ENTRY_NOT_FOUND",
                        "No entry exists for roster %s, so there is nothing to withdraw; supply entry_id or record REJECTED."
                        % roster_id,
                        "entry_id",
                    )

            if target is None:
                new_entry_id = entry_id if entry_id is not None else self._alloc_entry_id(state)
                revision = 1
                supersedes = None
            else:
                new_entry_id = target.entry_id
                revision = target.revision + 1
                supersedes = target.revision

            record = _build(
                EntryDecision,
                {
                    "entry_id": new_entry_id,
                    "revision": revision,
                    "supersedes_revision": supersedes,
                    "roster_id": roster.roster_id,
                    "roster_version": roster.version,
                    "animal_id": roster.animal_id,
                    "exhibitor_id": roster.exhibitor_id,
                    "decision_status": decision,
                    "reason_code": reason_code,
                    "decided_at": state.current_time,
                },
            )

            release = decision != "ADMITTED"
            if target is not None and (target.animal_id != record.animal_id or target.exhibitor_id != record.exhibitor_id):
                release = True
            if release:
                for key, stall in list(state.stalls.items()):
                    if stall.entry_id == record.entry_id and stall.status == "ASSIGNED":
                        state.stalls[key] = stall.model_copy(
                            update={"status": "RELEASED", "released_at": state.current_time}
                        )

            state.entry_decisions[_version_key(record.entry_id, record.revision)] = record
            self._commit(state)
            payload = record.model_dump()
            payload["is_current"] = True
            return payload
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_entry_decisions(
        self,
        entry_id: Optional[str] = None,
        roster_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        exhibitor_id: Optional[str] = None,
        decision_status: Optional[Literal["ADMITTED", "REJECTED", "WITHDRAWN"]] = None,
    ) -> dict:
        """Read local entry decisions and every revision the coordinator recorded.

        Filters combine with AND. Each revision keeps the exact roster version it evaluated, so a later roster correction
        never rewrites history. Reading never writes state.

        Args:
            entry_id: Optional exact entry ID filter.
            roster_id: Optional exact cited roster ID filter.
            animal_id: Optional exact animal ID filter.
            exhibitor_id: Optional exact exhibitor ID filter.
            decision_status: Optional filter: ADMITTED, REJECTED, or WITHDRAWN.

        Returns:
            dict with items, each carrying entry_id, revision, supersedes_revision, roster_id, roster_version, animal_id, exhibitor_id, decision_status, reason_code, decided_at and is_current.
        """
        try:
            for name, value in (
                ("entry_id", entry_id),
                ("roster_id", roster_id),
                ("animal_id", animal_id),
                ("exhibitor_id", exhibitor_id),
            ):
                if value is not None and not isinstance(value, str):
                    raise _Refusal("INVALID_ARGUMENT", "%s must be a string." % name, name)
            if decision_status is not None and decision_status not in _DECISION_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT", "decision_status must be one of ADMITTED, REJECTED, WITHDRAWN.", "decision_status"
                )

            rows = list(self.config.entry_decisions.values())
            current_revisions: Dict[str, int] = {}
            for row in rows:
                if row.entry_id not in current_revisions or row.revision > current_revisions[row.entry_id]:
                    current_revisions[row.entry_id] = row.revision
            items = []
            for row in sorted(rows, key=lambda r: (r.entry_id, r.revision)):
                if entry_id is not None and row.entry_id != entry_id:
                    continue
                if roster_id is not None and row.roster_id != roster_id:
                    continue
                if animal_id is not None and row.animal_id != animal_id:
                    continue
                if exhibitor_id is not None and row.exhibitor_id != exhibitor_id:
                    continue
                if decision_status is not None and row.decision_status != decision_status:
                    continue
                payload = row.model_dump()
                payload["is_current"] = row.revision == current_revisions[row.entry_id]
                items.append(payload)
            return {"items": items}
        except _Refusal as exc:
            return exc.payload

    @tool
    def assign_stall(self, entry_id: str, location_code: Literal["BARN-C"], slot_label: str) -> dict:
        """Assign an exclusive BARN-C stall slot to a currently admitted entry.

        The entry must have a current ADMITTED decision, must not already hold an active stall, and the location and slot
        label pair must not be active for another stall. Slot exclusivity is simulator-local policy; no barn capacity rule
        is applied. Nothing is written on refusal.

        Args:
            entry_id: Current admitted entry ID; source is list_entry_decisions.
            location_code: Must be BARN-C.
            slot_label: Coordinator-supplied stall or pen label, unique while the pair is ASSIGNED.

        Returns:
            dict stall record: stall_id, location_code, slot_label, entry_id, animal_id, status, assigned_at, released_at.
        """
        try:
            if not isinstance(entry_id, str) or not entry_id:
                raise _Refusal("INVALID_ARGUMENT", "entry_id must be a non-empty string.", "entry_id")
            if location_code != "BARN-C":
                raise _Refusal("INVALID_ARGUMENT", "location_code must be BARN-C.", "location_code")
            if not isinstance(slot_label, str) or not slot_label:
                raise _Refusal("INVALID_ARGUMENT", "slot_label must be a non-empty string.", "slot_label")

            state = self.config.model_copy(deep=True)
            entry = self._current_entry(state, entry_id)
            if entry is None:
                raise _Refusal(
                    "ENTRY_NOT_FOUND",
                    "No entry %s exists; call list_entry_decisions to find an admitted entry." % entry_id,
                    "entry_id",
                )
            if entry.decision_status != "ADMITTED":
                raise _Refusal(
                    "ENTRY_NOT_ADMITTED",
                    "Entry %s is %s; only a current ADMITTED entry can hold a stall." % (entry_id, entry.decision_status),
                    "entry_id",
                )
            for stall in state.stalls.values():
                if stall.status != "ASSIGNED":
                    continue
                if stall.entry_id == entry_id:
                    raise _Refusal(
                        "STALL_ALREADY_ASSIGNED",
                        "Entry %s already holds stall %s; release it with release_stall before assigning another."
                        % (entry_id, stall.stall_id),
                        "entry_id",
                    )
                if stall.location_code == location_code and stall.slot_label == slot_label:
                    raise _Refusal(
                        "SLOT_OCCUPIED",
                        "%s %s is occupied by stall %s; pick another slot_label or release that stall first."
                        % (location_code, slot_label, stall.stall_id),
                        "slot_label",
                    )

            record = _build(
                Stall,
                {
                    "stall_id": self._alloc_stall_id(state),
                    "location_code": location_code,
                    "slot_label": slot_label,
                    "entry_id": entry.entry_id,
                    "animal_id": entry.animal_id,
                    "status": "ASSIGNED",
                    "assigned_at": state.current_time,
                    "released_at": None,
                },
            )
            state.stalls[record.stall_id] = record
            self._commit(state)
            return record.model_dump()
        except _Refusal as exc:
            return exc.payload

    @tool
    def release_stall(self, stall_id: str) -> dict:
        """Release an assigned stall so its location and slot can be reassigned.

        The stall row is retained with status RELEASED and released_at stamped from current_time. A stall that is already
        released is refused, and nothing is written on refusal.

        Args:
            stall_id: Stall record ID from assign_stall or list_stalls.

        Returns:
            dict stall record after release: stall_id, location_code, slot_label, entry_id, animal_id, status, assigned_at, released_at.
        """
        try:
            if not isinstance(stall_id, str) or not stall_id:
                raise _Refusal("INVALID_ARGUMENT", "stall_id must be a non-empty string.", "stall_id")
            state = self.config.model_copy(deep=True)
            stall = state.stalls.get(stall_id)
            if stall is None:
                raise _Refusal(
                    "STALL_NOT_FOUND", "No stall %s exists; call list_stalls to find it." % stall_id, "stall_id"
                )
            if stall.status != "ASSIGNED":
                raise _Refusal(
                    "STALL_NOT_ASSIGNED", "Stall %s is already RELEASED." % stall_id, "stall_id"
                )
            released = stall.model_copy(update={"status": "RELEASED", "released_at": state.current_time})
            state.stalls[stall_id] = released
            self._commit(state)
            return released.model_dump()
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_stalls(
        self,
        stall_id: Optional[str] = None,
        entry_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        status: Optional[Literal["ASSIGNED", "RELEASED"]] = None,
        location_code: Optional[Literal["BARN-C"]] = None,
    ) -> dict:
        """Read stall assignments and releases for housing audit and slot reuse.

        Filters combine with AND and no matches returns an empty items array. Reading does not alter slot occupancy.

        Args:
            stall_id: Optional exact stall ID filter.
            entry_id: Optional exact entry ID filter.
            animal_id: Optional exact animal ID filter.
            status: Optional filter: ASSIGNED or RELEASED.
            location_code: Optional exact location filter; the only valid value is BARN-C.

        Returns:
            dict with items, each holding stall_id, location_code, slot_label, entry_id, animal_id, status, assigned_at and released_at.
        """
        try:
            for name, value in (("stall_id", stall_id), ("entry_id", entry_id), ("animal_id", animal_id)):
                if value is not None and not isinstance(value, str):
                    raise _Refusal("INVALID_ARGUMENT", "%s must be a string." % name, name)
            if status is not None and status not in _STALL_STATUSES:
                raise _Refusal("INVALID_ARGUMENT", "status must be one of ASSIGNED, RELEASED.", "status")
            if location_code is not None and location_code != "BARN-C":
                raise _Refusal("INVALID_ARGUMENT", "location_code must be BARN-C.", "location_code")

            items = []
            for row in sorted(self.config.stalls.values(), key=lambda r: r.stall_id):
                if stall_id is not None and row.stall_id != stall_id:
                    continue
                if entry_id is not None and row.entry_id != entry_id:
                    continue
                if animal_id is not None and row.animal_id != animal_id:
                    continue
                if status is not None and row.status != status:
                    continue
                if location_code is not None and row.location_code != location_code:
                    continue
                items.append(row.model_dump())
            return {"items": items}
        except _Refusal as exc:
            return exc.payload

    # --------------------------------------------------------------- sale lots

    @tool
    def create_sale_lot(self, sale_lot_id: str, entry_id: str) -> dict:
        """Create the local sale-lot identity for an admitted animal before eligibility is exported.

        The entry must have a current ADMITTED decision, the lot ID must match ^LOT-2026-[0-9]{4}$ and be unused, and an
        entry may hold only one lot. The lot itself produces no wire; export_sale_eligibility appends its version chain.

        Args:
            sale_lot_id: Coordinator-owned local lot ID matching ^LOT-2026-[0-9]{4}$.
            entry_id: Current admitted entry ID; source is list_entry_decisions.

        Returns:
            dict lot record: sale_lot_id, fair_id, entry_id, animal_id, exhibitor_id, created_at, current_eligibility_version (null until an export) and current_sale_lot_status.
        """
        try:
            if not isinstance(sale_lot_id, str) or not re.match(_LOT_ID_PATTERN, sale_lot_id):
                raise _Refusal(
                    "INVALID_LOT_ID", "sale_lot_id must match ^LOT-2026-[0-9]{4}$, e.g. LOT-2026-0047.", "sale_lot_id"
                )
            if not isinstance(entry_id, str) or not entry_id:
                raise _Refusal("INVALID_ARGUMENT", "entry_id must be a non-empty string.", "entry_id")

            state = self.config.model_copy(deep=True)
            if sale_lot_id in state.sale_lots:
                raise _Refusal(
                    "LOT_ID_IN_USE", "Sale lot %s already exists; use another ID." % sale_lot_id, "sale_lot_id"
                )
            entry = self._current_entry(state, entry_id)
            if entry is None:
                raise _Refusal(
                    "ENTRY_NOT_FOUND",
                    "No entry %s exists; call list_entry_decisions to find an admitted entry." % entry_id,
                    "entry_id",
                )
            if entry.decision_status != "ADMITTED":
                raise _Refusal(
                    "ENTRY_NOT_ADMITTED",
                    "Entry %s is %s; only a current ADMITTED entry can anchor a sale lot." % (entry_id, entry.decision_status),
                    "entry_id",
                )
            for lot in state.sale_lots.values():
                if lot.entry_id == entry_id:
                    raise _Refusal(
                        "SALE_LOT_EXISTS",
                        "Entry %s already has sale lot %s; export eligibility for that lot." % (entry_id, lot.sale_lot_id),
                        "entry_id",
                    )

            record = _build(
                SaleLot,
                {
                    "sale_lot_id": sale_lot_id,
                    "fair_id": FAIR_ID,
                    "entry_id": entry.entry_id,
                    "animal_id": entry.animal_id,
                    "exhibitor_id": entry.exhibitor_id,
                    "created_at": state.current_time,
                },
            )
            state.sale_lots[record.sale_lot_id] = record
            self._commit(state)
            payload = record.model_dump()
            payload["current_eligibility_version"] = None
            payload["current_sale_lot_status"] = None
            return payload
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_sale_lots(
        self,
        sale_lot_id: Optional[str] = None,
        entry_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        exhibitor_id: Optional[str] = None,
        current_sale_lot_status: Optional[Literal["ELIGIBLE", "BLOCKED", "WITHDRAWN"]] = None,
    ) -> dict:
        """Read local sale lots with the current eligibility summary for each lot.

        current_eligibility_version is the highest exported version for the lot, or null when none exists, and
        current_sale_lot_status is that version's status. Filters combine with AND; reading never writes state.

        Args:
            sale_lot_id: Optional exact sale lot ID filter.
            entry_id: Optional exact entry ID filter.
            animal_id: Optional exact animal ID filter.
            exhibitor_id: Optional exact exhibitor ID filter.
            current_sale_lot_status: Optional filter: ELIGIBLE, BLOCKED, or WITHDRAWN.

        Returns:
            dict with items, each holding sale_lot_id, fair_id, entry_id, animal_id, exhibitor_id, created_at, current_eligibility_version and current_sale_lot_status.
        """
        try:
            for name, value in (
                ("sale_lot_id", sale_lot_id),
                ("entry_id", entry_id),
                ("animal_id", animal_id),
                ("exhibitor_id", exhibitor_id),
            ):
                if value is not None and not isinstance(value, str):
                    raise _Refusal("INVALID_ARGUMENT", "%s must be a string." % name, name)
            if current_sale_lot_status is not None and current_sale_lot_status not in _LOT_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "current_sale_lot_status must be one of ELIGIBLE, BLOCKED, WITHDRAWN.",
                    "current_sale_lot_status",
                )

            items = []
            for lot in sorted(self.config.sale_lots.values(), key=lambda r: r.sale_lot_id):
                if sale_lot_id is not None and lot.sale_lot_id != sale_lot_id:
                    continue
                if entry_id is not None and lot.entry_id != entry_id:
                    continue
                if animal_id is not None and lot.animal_id != animal_id:
                    continue
                if exhibitor_id is not None and lot.exhibitor_id != exhibitor_id:
                    continue
                current = self._current_eligibility(self.config, lot.sale_lot_id)
                status = current.sale_lot_status if current is not None else None
                if current_sale_lot_status is not None and status != current_sale_lot_status:
                    continue
                payload = lot.model_dump()
                payload["current_eligibility_version"] = current.version if current is not None else None
                payload["current_sale_lot_status"] = status
                items.append(payload)
            return {"items": items}
        except _Refusal as exc:
            return exc.payload

    # --------------------------------------------------------- inspection requests

    @tool
    def export_health_inspection_request(
        self,
        inspection_request_id: str,
        request_status: Literal["REQUESTED", "CANCELLED"],
        entry_id: Optional[str] = None,
        arrival_location: Optional[Literal["BARN-C"]] = None,
        requested_inspection_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        cancellation_reason: Optional[str] = None,
    ) -> dict:
        """Produce the CedarCountyShowVet inspection request wire, or retire a live request.

        For REQUESTED, supply entry_id, arrival_location and requested_inspection_at: the entry must be currently ADMITTED,
        the inspection instant must be after current_time and inside the fair date window (2026-07-21 through 2026-07-25 in
        America/Chicago), the ID must be unused, and no live request may exist for that animal. For CANCELLED, supply only
        the existing request ID and a non-empty cancellation_reason; the same ID is re-emitted as CANCELLED and can never be
        un-cancelled or reused, so a replacement needs a new inspection_request_id.

        Args:
            inspection_request_id: Immutable request ID matching ^HINSP-2026-[0-9]{4}$.
            request_status: One of REQUESTED, CANCELLED.
            entry_id: Required for REQUESTED; current admitted entry ID from list_entry_decisions.
            arrival_location: Required for REQUESTED; must be BARN-C.
            requested_inspection_at: Required for REQUESTED; ISO 8601 timezone-aware instant after current_time and within the fair window.
            cancellation_reason: Required for CANCELLED; non-empty reason. Null or omitted for REQUESTED.

        Returns:
            dict of the flat request wire: inspection_request_id, fair_id, roster_id, roster_version, animal_id, exhibitor_id, species, arrival_location, requested_inspection_at, request_status, cancellation_reason, requested_at.
        """
        try:
            if not isinstance(inspection_request_id, str) or not re.match(_REQUEST_ID_PATTERN, inspection_request_id):
                raise _Refusal(
                    "INVALID_REQUEST_ID",
                    "inspection_request_id must match ^HINSP-2026-[0-9]{4}$, e.g. HINSP-2026-0031.",
                    "inspection_request_id",
                )
            if request_status not in _REQUEST_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT", "request_status must be one of REQUESTED, CANCELLED.", "request_status"
                )
            state = self.config.model_copy(deep=True)
            existing = state.inspection_requests.get(inspection_request_id)

            if request_status == "REQUESTED":
                if existing is not None:
                    raise _Refusal(
                        "DUPLICATE_REQUEST_ID",
                        "Inspection request %s already exists (%s); a replacement request needs a new ID."
                        % (inspection_request_id, existing.request_status),
                        "inspection_request_id",
                    )
                if entry_id is None or not isinstance(entry_id, str) or not entry_id:
                    raise _Refusal(
                        "INVALID_ARGUMENT", "entry_id is required when request_status is REQUESTED.", "entry_id"
                    )
                if arrival_location is None or arrival_location != "BARN-C":
                    raise _Refusal(
                        "INVALID_ARGUMENT", "arrival_location is required and must be BARN-C.", "arrival_location"
                    )
                if requested_inspection_at is None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "requested_inspection_at is required when request_status is REQUESTED.",
                        "requested_inspection_at",
                    )
                if cancellation_reason is not None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "cancellation_reason must be null when request_status is REQUESTED.",
                        "cancellation_reason",
                    )
                scheduled = _instant(requested_inspection_at, "requested_inspection_at")
                now = _parse_instant(state.current_time)
                if scheduled <= now:
                    raise _Refusal(
                        "INSPECTION_TIME_NOT_FUTURE",
                        "requested_inspection_at must be after current_time %s." % state.current_time,
                        "requested_inspection_at",
                    )
                window_start, window_end = self._fair_window(state)
                if scheduled < window_start or scheduled > window_end:
                    raise _Refusal(
                        "OUTSIDE_FAIR_WINDOW",
                        "requested_inspection_at must fall between 2026-07-21T00:00:00 and 2026-07-25T23:59:59 America/Chicago.",
                        "requested_inspection_at",
                    )
                entry = self._current_entry(state, entry_id)
                if entry is None:
                    raise _Refusal(
                        "ENTRY_NOT_FOUND",
                        "No entry %s exists; call list_entry_decisions to find an admitted entry." % entry_id,
                        "entry_id",
                    )
                if entry.decision_status != "ADMITTED":
                    raise _Refusal(
                        "ENTRY_NOT_ADMITTED",
                        "Entry %s is %s; only a current ADMITTED entry can be sent for inspection."
                        % (entry_id, entry.decision_status),
                        "entry_id",
                    )
                roster = self._get_roster(state, entry.roster_id, entry.roster_version)
                if roster is None:
                    raise _Refusal(
                        "ROSTER_NOT_FOUND",
                        "Entry %s cites roster %s version %d, which is not stored."
                        % (entry_id, entry.roster_id, entry.roster_version),
                        "roster_id",
                    )
                for row in state.inspection_requests.values():
                    if row.animal_id == entry.animal_id and row.request_status == "REQUESTED":
                        raise _Refusal(
                            "INSPECTION_REQUEST_LIVE",
                            "Request %s is live for animal %s; cancel it before issuing another request for that animal."
                            % (row.inspection_request_id, entry.animal_id),
                            "entry_id",
                        )
                record = _build(
                    InspectionRequest,
                    {
                        "inspection_request_id": inspection_request_id,
                        "fair_id": FAIR_ID,
                        "roster_id": entry.roster_id,
                        "roster_version": entry.roster_version,
                        "animal_id": entry.animal_id,
                        "exhibitor_id": entry.exhibitor_id,
                        "species": roster.species,
                        "arrival_location": arrival_location,
                        "requested_inspection_at": requested_inspection_at,
                        "request_status": "REQUESTED",
                        "cancellation_reason": None,
                        "requested_at": state.current_time,
                    },
                )
                state.inspection_requests[inspection_request_id] = record
                self._commit(state)
                return record.model_dump()

            if existing is None:
                raise _Refusal(
                    "NO_LIVE_REQUEST",
                    "No inspection request %s exists; call list_inspection_requests to find a live request."
                    % inspection_request_id,
                    "inspection_request_id",
                )
            for name, value in (
                ("entry_id", entry_id),
                ("arrival_location", arrival_location),
                ("requested_inspection_at", requested_inspection_at),
            ):
                if value is not None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "%s must be omitted when request_status is CANCELLED." % name,
                        name,
                    )
            if not isinstance(cancellation_reason, str) or not cancellation_reason:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "cancellation_reason must be a non-empty reason when request_status is CANCELLED.",
                    "cancellation_reason",
                )
            if existing.request_status != "REQUESTED":
                raise _Refusal(
                    "REQUEST_NOT_LIVE",
                    "Inspection request %s is already CANCELLED; a replacement needs a new inspection_request_id."
                    % inspection_request_id,
                    "inspection_request_id",
                )
            cancelled = existing.model_copy(
                update={"request_status": "CANCELLED", "cancellation_reason": cancellation_reason}
            )
            state.inspection_requests[inspection_request_id] = cancelled
            self._commit(state)
            return cancelled.model_dump()
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_inspection_requests(
        self,
        inspection_request_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        exhibitor_id: Optional[str] = None,
        request_status: Optional[Literal["REQUESTED", "CANCELLED"]] = None,
    ) -> dict:
        """Read inspection request records including cancellations and every wire field.

        Requests are unversioned, so a cancellation updates the same row and appears as request_status CANCELLED with its
        cancellation_reason. Filters combine with AND; reading never writes state.

        Args:
            inspection_request_id: Optional exact request ID filter.
            animal_id: Optional exact animal ID filter.
            exhibitor_id: Optional exact exhibitor ID filter.
            request_status: Optional filter: REQUESTED or CANCELLED.

        Returns:
            dict with items, each holding the full request wire: inspection_request_id, fair_id, roster_id, roster_version, animal_id, exhibitor_id, species, arrival_location, requested_inspection_at, request_status, cancellation_reason, requested_at.
        """
        try:
            for name, value in (
                ("inspection_request_id", inspection_request_id),
                ("animal_id", animal_id),
                ("exhibitor_id", exhibitor_id),
            ):
                if value is not None and not isinstance(value, str):
                    raise _Refusal("INVALID_ARGUMENT", "%s must be a string." % name, name)
            if request_status is not None and request_status not in _REQUEST_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT", "request_status must be one of REQUESTED, CANCELLED.", "request_status"
                )

            items = []
            for row in sorted(self.config.inspection_requests.values(), key=lambda r: r.inspection_request_id):
                if inspection_request_id is not None and row.inspection_request_id != inspection_request_id:
                    continue
                if animal_id is not None and row.animal_id != animal_id:
                    continue
                if exhibitor_id is not None and row.exhibitor_id != exhibitor_id:
                    continue
                if request_status is not None and row.request_status != request_status:
                    continue
                items.append(row.model_dump())
            return {"items": items}
        except _Refusal as exc:
            return exc.payload

    # -------------------------------------------------------------- clearances

    @tool
    def import_health_clearance(
        self,
        clearance_id: str,
        version: int,
        supersedes_version: Optional[int],
        inspection_request_id: str,
        fair_id: str,
        animal_id: str,
        inspection_status: Literal["CLEARED", "HOLD", "REJECTED", "WITHDRAWN"],
        reason_code: Optional[str],
        inspected_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        valid_through: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]],
        veterinarian_license_id: str,
        withdrawal_reason: Optional[str],
    ) -> dict:
        """Receive one CedarCountyShowVet health clearance version exactly as emitted.

        The wire must cite an inspection request this board issued, and its animal_id must match that request. Version 1
        needs a null supersedes_version; later versions must be the current version plus one naming the current version.
        inspected_at may not be after current_time, and valid_through is stored exactly as received and never adjusted. An
        exact duplicate is refused without writing. A clearance for a cancelled request is kept as evidence but never makes
        a lot ELIGIBLE.

        Args:
            clearance_id: Peer clearance business object ID, exact and case-sensitive.
            version: Version number for the clearance_id; the first version is 1.
            supersedes_version: Null on version 1; otherwise the immediate predecessor version.
            inspection_request_id: Existing local request ID from list_inspection_requests.
            fair_id: Must be FAIR-2026-CEDAR.
            animal_id: Must equal the named inspection request animal_id.
            inspection_status: One of CLEARED, HOLD, REJECTED, WITHDRAWN.
            reason_code: Null when CLEARED; non-empty for HOLD and REJECTED; otherwise the veterinarian's exact string.
            inspected_at: ISO 8601 timezone-aware examination instant not after current_time.
            valid_through: Required and later than inspected_at for CLEARED and HOLD; null for REJECTED and WITHDRAWN.
            veterinarian_license_id: Veterinarian license identifier exactly as received.
            withdrawal_reason: Null unless inspection_status is WITHDRAWN; non-empty when WITHDRAWN.

        Returns:
            dict with the stored wire under record and is_current, true only for the highest version of clearance_id.
        """
        try:
            if not isinstance(clearance_id, str) or not clearance_id:
                raise _Refusal("INVALID_ARGUMENT", "clearance_id must be a non-empty string.", "clearance_id")
            if not _is_int(version) or version < 1:
                raise _Refusal("INVALID_ARGUMENT", "version must be an integer of at least 1.", "version")
            if supersedes_version is not None and (not _is_int(supersedes_version) or supersedes_version < 1):
                raise _Refusal(
                    "INVALID_ARGUMENT", "supersedes_version must be null or an integer of at least 1.", "supersedes_version"
                )
            if not isinstance(inspection_request_id, str) or not inspection_request_id:
                raise _Refusal(
                    "INVALID_ARGUMENT", "inspection_request_id must be a non-empty string.", "inspection_request_id"
                )
            if fair_id != FAIR_ID:
                raise _Refusal("INVALID_ARGUMENT", "fair_id must be %s." % FAIR_ID, "fair_id")
            if inspection_status not in _INSPECTION_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "inspection_status must be one of CLEARED, HOLD, REJECTED, WITHDRAWN.",
                    "inspection_status",
                )
            if reason_code is not None and not isinstance(reason_code, str):
                raise _Refusal("INVALID_ARGUMENT", "reason_code must be null or a string.", "reason_code")
            if not isinstance(veterinarian_license_id, str) or not veterinarian_license_id:
                raise _Refusal(
                    "INVALID_ARGUMENT", "veterinarian_license_id must be a non-empty string.", "veterinarian_license_id"
                )
            if withdrawal_reason is not None and not isinstance(withdrawal_reason, str):
                raise _Refusal("INVALID_ARGUMENT", "withdrawal_reason must be null or a string.", "withdrawal_reason")
            inspected = _instant(inspected_at, "inspected_at")
            if inspected > _parse_instant(self.config.current_time):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "inspected_at must not be after current_time %s." % self.config.current_time,
                    "inspected_at",
                )
            if valid_through is not None:
                _instant(valid_through, "valid_through")

            state = self.config.model_copy(deep=True)
            request = state.inspection_requests.get(inspection_request_id)
            if request is None:
                raise _Refusal(
                    "UNMATCHED_REFERENCE",
                    "Inspection request %s was never issued by this board; call list_inspection_requests." % inspection_request_id,
                    "inspection_request_id",
                )
            if animal_id != request.animal_id:
                raise _Refusal(
                    "UNMATCHED_REFERENCE",
                    "animal_id %s does not match inspection request %s animal %s."
                    % (animal_id, inspection_request_id, request.animal_id),
                    "animal_id",
                )

            record = _build(
                HealthClearanceVersion,
                {
                    "clearance_id": clearance_id,
                    "version": version,
                    "supersedes_version": supersedes_version,
                    "inspection_request_id": inspection_request_id,
                    "fair_id": fair_id,
                    "animal_id": animal_id,
                    "inspection_status": inspection_status,
                    "reason_code": reason_code,
                    "inspected_at": inspected_at,
                    "valid_through": valid_through,
                    "veterinarian_license_id": veterinarian_license_id,
                    "withdrawal_reason": withdrawal_reason,
                },
            )

            existing = [r for r in state.health_clearances.values() if r.clearance_id == clearance_id]
            by_version = {r.version: r for r in existing}
            current = max(existing, key=lambda r: r.version) if existing else None
            if version in by_version:
                if by_version[version].model_dump() == record.model_dump():
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        "Version %d of clearance %s is already stored with identical values." % (version, clearance_id),
                        "version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    "Version %d of clearance %s is already stored with different values; a correction must be version %d."
                    % (version, clearance_id, (current.version + 1) if current else 2),
                    "version",
                )
            if current is None:
                if version != 1 or supersedes_version is not None:
                    raise _Refusal(
                        "VERSION_CHAIN_INVALID",
                        "Clearance %s has no stored version, so only version 1 with a null supersedes_version is accepted."
                        % clearance_id,
                        "version",
                    )
            elif version != current.version + 1 or supersedes_version != current.version:
                raise _Refusal(
                    "VERSION_CHAIN_INVALID",
                    "Clearance %s is current at version %d; the accepted next wire is version %d with supersedes_version %d."
                    % (clearance_id, current.version, current.version + 1, current.version),
                    "version",
                )
            state.health_clearances[_version_key(clearance_id, version)] = record
            self._commit(state)
            return {"record": record.model_dump(), "is_current": True}
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_health_clearances(
        self,
        clearance_id: Optional[str] = None,
        inspection_request_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        inspection_status: Optional[Literal["CLEARED", "HOLD", "REJECTED", "WITHDRAWN"]] = None,
    ) -> dict:
        """Read received clearance versions with currentness and the cited request status.

        Every version is retained, so superseded CLEARED to HOLD, REJECTED or WITHDRAWN progressions stay visible.
        inspection_request_status shows whether the cited request is still live or already retired. Filters combine with
        AND; reading never writes state.

        Args:
            clearance_id: Optional exact clearance ID filter.
            inspection_request_id: Optional exact inspection request ID filter.
            animal_id: Optional exact animal ID filter.
            inspection_status: Optional filter: CLEARED, HOLD, REJECTED, or WITHDRAWN.

        Returns:
            dict with items, each holding record (all wire keys), is_current and inspection_request_status (REQUESTED or CANCELLED).
        """
        try:
            for name, value in (
                ("clearance_id", clearance_id),
                ("inspection_request_id", inspection_request_id),
                ("animal_id", animal_id),
            ):
                if value is not None and not isinstance(value, str):
                    raise _Refusal("INVALID_ARGUMENT", "%s must be a string." % name, name)
            if inspection_status is not None and inspection_status not in _INSPECTION_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "inspection_status must be one of CLEARED, HOLD, REJECTED, WITHDRAWN.",
                    "inspection_status",
                )

            rows = list(self.config.health_clearances.values())
            current_versions: Dict[str, int] = {}
            for row in rows:
                if row.clearance_id not in current_versions or row.version > current_versions[row.clearance_id]:
                    current_versions[row.clearance_id] = row.version
            items = []
            for row in sorted(rows, key=lambda r: (r.clearance_id, r.version)):
                if clearance_id is not None and row.clearance_id != clearance_id:
                    continue
                if inspection_request_id is not None and row.inspection_request_id != inspection_request_id:
                    continue
                if animal_id is not None and row.animal_id != animal_id:
                    continue
                if inspection_status is not None and row.inspection_status != inspection_status:
                    continue
                request = self.config.inspection_requests.get(row.inspection_request_id)
                items.append(
                    {
                        "record": row.model_dump(),
                        "is_current": row.version == current_versions[row.clearance_id],
                        "inspection_request_status": request.request_status if request is not None else None,
                    }
                )
            return {"items": items}
        except _Refusal as exc:
            return exc.payload

    # ------------------------------------------------------- sale eligibility

    @tool
    def export_sale_eligibility(
        self, sale_lot_id: str, sale_lot_status: Literal["ELIGIBLE", "BLOCKED", "WITHDRAWN"]
    ) -> dict:
        """Produce the next versioned HeartlandLivestockAuction sale eligibility wire for a sale lot.

        The governing clearance is the current version with the latest inspected_at for the lot's animal (ties broken by the
        greater clearance_id). ELIGIBLE requires a current ADMITTED entry and a governing clearance that is CLEARED, still
        live and unexpired, citing the entry's roster version; otherwise the call refuses with the blocker code. BLOCKED
        requires an ADMITTED entry and an active blocker. WITHDRAWN is allowed for an ADMITTED, REJECTED or WITHDRAWN entry
        and records ENTRY_WITHDRAWN, ENTRY_REJECTED or LOT_WITHDRAWN. Each success appends one version.

        Args:
            sale_lot_id: Local sale lot ID from list_sale_lots or create_sale_lot.
            sale_lot_status: One of ELIGIBLE, BLOCKED, WITHDRAWN.

        Returns:
            dict of the new flat eligibility wire: sale_lot_id, version, supersedes_version, fair_id, roster_id, roster_version, animal_id, exhibitor_id, division_code, weigh_in_weight_lb, weight_unit, clearance_id, clearance_version, clearance_status, sale_lot_status, blocked_reason, generated_at.
        """
        try:
            if not isinstance(sale_lot_id, str) or not sale_lot_id:
                raise _Refusal("INVALID_ARGUMENT", "sale_lot_id must be a non-empty string.", "sale_lot_id")
            if sale_lot_status not in _LOT_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "sale_lot_status must be one of ELIGIBLE, BLOCKED, WITHDRAWN.",
                    "sale_lot_status",
                )

            state = self.config.model_copy(deep=True)
            lot = state.sale_lots.get(sale_lot_id)
            if lot is None:
                raise _Refusal(
                    "SALE_LOT_NOT_FOUND",
                    "No sale lot %s exists; create one with create_sale_lot." % sale_lot_id,
                    "sale_lot_id",
                )
            entry = self._current_entry(state, lot.entry_id)
            if entry is None:
                raise _Refusal(
                    "ENTRY_NOT_FOUND",
                    "Sale lot %s references entry %s, which has no recorded decision."
                    % (sale_lot_id, lot.entry_id),
                    "sale_lot_id",
                )
            clearance = self._governing_clearance(state, lot.animal_id)
            if clearance is None:
                raise _Refusal(
                    "CLEARANCE_REQUIRED",
                    "No health clearance version has been received for animal %s; import one before exporting sale eligibility."
                    % lot.animal_id,
                    "clearance_id",
                )
            roster = self._get_roster(state, entry.roster_id, entry.roster_version)
            if roster is None:
                raise _Refusal(
                    "ROSTER_NOT_FOUND",
                    "Entry %s cites roster %s version %d, which is not stored."
                    % (entry.entry_id, entry.roster_id, entry.roster_version),
                    "roster_id",
                )
            blocker = self._health_blocker(state, entry, clearance)

            if sale_lot_status == "ELIGIBLE":
                if entry.decision_status != "ADMITTED":
                    raise _Refusal(
                        "ENTRY_NOT_ADMITTED",
                        "Entry %s is %s; export WITHDRAWN instead, or admit the entry again before exporting ELIGIBLE."
                        % (entry.entry_id, entry.decision_status),
                        "sale_lot_status",
                    )
                if blocker is not None:
                    raise _Refusal(
                        blocker,
                        "Sale lot %s is blocked by %s; export BLOCKED instead, or wait for a later clearance version."
                        % (sale_lot_id, blocker),
                        "sale_lot_status",
                    )
                blocked_reason = None
            elif sale_lot_status == "BLOCKED":
                if entry.decision_status != "ADMITTED":
                    raise _Refusal(
                        "ENTRY_NOT_ADMITTED",
                        "Entry %s is %s; export WITHDRAWN instead of BLOCKED."
                        % (entry.entry_id, entry.decision_status),
                        "sale_lot_status",
                    )
                if blocker is None:
                    raise _Refusal(
                        "NO_BLOCKING_CONDITION",
                        "No health blocker applies to sale lot %s; export ELIGIBLE instead." % sale_lot_id,
                        "sale_lot_status",
                    )
                blocked_reason = blocker
            else:
                if entry.decision_status == "WITHDRAWN":
                    blocked_reason = "ENTRY_WITHDRAWN"
                elif entry.decision_status == "REJECTED":
                    blocked_reason = "ENTRY_REJECTED"
                else:
                    blocked_reason = "LOT_WITHDRAWN"

            existing = [r.version for r in state.sale_eligibility.values() if r.sale_lot_id == sale_lot_id]
            version = (max(existing) + 1) if existing else 1
            supersedes = max(existing) if existing else None
            record = _build(
                SaleEligibilityVersion,
                {
                    "sale_lot_id": sale_lot_id,
                    "version": version,
                    "supersedes_version": supersedes,
                    "fair_id": FAIR_ID,
                    "roster_id": entry.roster_id,
                    "roster_version": entry.roster_version,
                    "animal_id": roster.animal_id,
                    "exhibitor_id": roster.exhibitor_id,
                    "division_code": roster.division_code,
                    "weigh_in_weight_lb": roster.weigh_in_weight_lb,
                    "weight_unit": roster.weight_unit,
                    "clearance_id": clearance.clearance_id,
                    "clearance_version": clearance.version,
                    "clearance_status": clearance.inspection_status,
                    "sale_lot_status": sale_lot_status,
                    "blocked_reason": blocked_reason,
                    "generated_at": state.current_time,
                },
            )
            state.sale_eligibility[_version_key(sale_lot_id, version)] = record
            self._commit(state)
            return record.model_dump()
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_sale_eligibility(
        self,
        sale_lot_id: Optional[str] = None,
        version: Optional[int] = None,
        sale_lot_status: Optional[Literal["ELIGIBLE", "BLOCKED", "WITHDRAWN"]] = None,
        clearance_id: Optional[str] = None,
    ) -> dict:
        """Read every sale eligibility version with currentness and staleness.

        is_current is true only for the highest version of a lot. is_stale is true only for a current ELIGIBLE version whose
        entry is no longer ADMITTED, whose cited roster version no longer matches the entry, or whose governing clearance now
        carries a health blocker; superseded and current BLOCKED or WITHDRAWN versions are never stale. Reading never writes.

        Args:
            sale_lot_id: Optional exact sale lot ID filter.
            version: Optional exact eligibility version filter.
            sale_lot_status: Optional filter: ELIGIBLE, BLOCKED, or WITHDRAWN.
            clearance_id: Optional exact cited clearance ID filter.

        Returns:
            dict with items, each holding record (all wire keys), is_current and is_stale.
        """
        try:
            if sale_lot_id is not None and not isinstance(sale_lot_id, str):
                raise _Refusal("INVALID_ARGUMENT", "sale_lot_id must be a string.", "sale_lot_id")
            if version is not None and not _is_int(version):
                raise _Refusal("INVALID_ARGUMENT", "version must be an integer.", "version")
            if sale_lot_status is not None and sale_lot_status not in _LOT_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT", "sale_lot_status must be one of ELIGIBLE, BLOCKED, WITHDRAWN.", "sale_lot_status"
                )
            if clearance_id is not None and not isinstance(clearance_id, str):
                raise _Refusal("INVALID_ARGUMENT", "clearance_id must be a string.", "clearance_id")

            rows = list(self.config.sale_eligibility.values())
            current_versions: Dict[str, int] = {}
            for row in rows:
                if row.sale_lot_id not in current_versions or row.version > current_versions[row.sale_lot_id]:
                    current_versions[row.sale_lot_id] = row.version
            items = []
            for row in sorted(rows, key=lambda r: (r.sale_lot_id, r.version)):
                if sale_lot_id is not None and row.sale_lot_id != sale_lot_id:
                    continue
                if version is not None and row.version != version:
                    continue
                if sale_lot_status is not None and row.sale_lot_status != sale_lot_status:
                    continue
                if clearance_id is not None and row.clearance_id != clearance_id:
                    continue
                current = row.version == current_versions[row.sale_lot_id]
                stale = current and self._eligibility_is_stale(self.config, row)
                items.append({"record": row.model_dump(), "is_current": current, "is_stale": stale})
            return {"items": items}
        except _Refusal as exc:
            return exc.payload

    # ----------------------------------------------------------- sale results

    @tool
    def import_sale_result(
        self,
        sale_result_id: str,
        version: int,
        supersedes_version: Optional[int],
        sale_id: str,
        sale_lot_id: str,
        sale_eligibility_version: int,
        fair_id: str,
        animal_id: str,
        exhibitor_id: str,
        buyer_id: Optional[str],
        sale_price_usd: float,
        sale_outcome: Literal["SOLD", "NO_SALE", "VOID"],
        sold_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]],
        settlement_status: Literal["PENDING", "SETTLED", "VOID"],
    ) -> dict:
        """Receive one HeartlandLivestockAuction sale result version exactly as emitted.

        The wire must cite an existing sale lot with matching animal and exhibitor and a sale eligibility version this board
        exported for that lot. NO_SALE requires a null buyer and sold_at with price 0.00; SOLD requires a buyer and sold_at
        not after current_time; VOID requires version 2 or later, settlement_status VOID, and the prior buyer, price and
        sold_at unchanged. An exact duplicate is refused without writing, and a SOLD result citing a superseded eligibility
        version is stored and flagged for follow-up, never corrected here.

        Args:
            sale_result_id: Peer sale result business object ID, exact and case-sensitive.
            version: Version number for the sale_result_id; the first version is 1.
            supersedes_version: Null on version 1; otherwise the immediate predecessor version.
            sale_id: Auction sale ID exactly as received.
            sale_lot_id: Must name an existing local sale lot.
            sale_eligibility_version: Must name an existing eligibility version for the same sale lot.
            fair_id: Must be FAIR-2026-CEDAR.
            animal_id: Must match the sale lot animal_id.
            exhibitor_id: Must match the sale lot exhibitor_id.
            buyer_id: Null for NO_SALE; non-empty for SOLD; VOID preserves the prior value.
            sale_price_usd: USD amount with cent precision; 0.00 for NO_SALE; VOID preserves the prior value.
            sale_outcome: One of SOLD, NO_SALE, VOID.
            sold_at: Null for NO_SALE; otherwise the timezone-aware sale instant; VOID preserves the prior value.
            settlement_status: One of PENDING, SETTLED, VOID; must be VOID when sale_outcome is VOID.

        Returns:
            dict with the stored wire under record, is_current, and eligibility_version_match_at_import (CURRENT or SUPERSEDED).
        """
        try:
            if not isinstance(sale_result_id, str) or not sale_result_id:
                raise _Refusal("INVALID_ARGUMENT", "sale_result_id must be a non-empty string.", "sale_result_id")
            if not _is_int(version) or version < 1:
                raise _Refusal("INVALID_ARGUMENT", "version must be an integer of at least 1.", "version")
            if supersedes_version is not None and (not _is_int(supersedes_version) or supersedes_version < 1):
                raise _Refusal(
                    "INVALID_ARGUMENT", "supersedes_version must be null or an integer of at least 1.", "supersedes_version"
                )
            if not isinstance(sale_id, str) or not sale_id:
                raise _Refusal("INVALID_ARGUMENT", "sale_id must be a non-empty string.", "sale_id")
            if not isinstance(sale_lot_id, str) or not sale_lot_id:
                raise _Refusal("INVALID_ARGUMENT", "sale_lot_id must be a non-empty string.", "sale_lot_id")
            if not _is_int(sale_eligibility_version) or sale_eligibility_version < 1:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "sale_eligibility_version must be an integer of at least 1.",
                    "sale_eligibility_version",
                )
            if fair_id != FAIR_ID:
                raise _Refusal("INVALID_ARGUMENT", "fair_id must be %s." % FAIR_ID, "fair_id")
            if not isinstance(animal_id, str) or not animal_id:
                raise _Refusal("INVALID_ARGUMENT", "animal_id must be a non-empty string.", "animal_id")
            if not isinstance(exhibitor_id, str) or not exhibitor_id:
                raise _Refusal("INVALID_ARGUMENT", "exhibitor_id must be a non-empty string.", "exhibitor_id")
            if buyer_id is not None and not isinstance(buyer_id, str):
                raise _Refusal("INVALID_ARGUMENT", "buyer_id must be null or a string.", "buyer_id")
            if sale_outcome not in _SALE_OUTCOMES:
                raise _Refusal(
                    "INVALID_ARGUMENT", "sale_outcome must be one of SOLD, NO_SALE, VOID.", "sale_outcome"
                )
            if settlement_status not in _SETTLEMENT_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "settlement_status must be one of PENDING, SETTLED, VOID.",
                    "settlement_status",
                )
            price = _usd(sale_price_usd, "sale_price_usd")
            if sold_at is not None:
                if _instant(sold_at, "sold_at") > _parse_instant(self.config.current_time):
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "sold_at must not be after current_time %s." % self.config.current_time,
                        "sold_at",
                    )

            state = self.config.model_copy(deep=True)
            lot = state.sale_lots.get(sale_lot_id)
            if lot is None:
                raise _Refusal(
                    "UNMATCHED_REFERENCE",
                    "Sale lot %s does not exist; call list_sale_lots to find the lot." % sale_lot_id,
                    "sale_lot_id",
                )
            if animal_id != lot.animal_id or exhibitor_id != lot.exhibitor_id:
                raise _Refusal(
                    "UNMATCHED_REFERENCE",
                    "Animal %s / exhibitor %s do not match sale lot %s (animal %s, exhibitor %s)."
                    % (animal_id, exhibitor_id, sale_lot_id, lot.animal_id, lot.exhibitor_id),
                    "animal_id",
                )
            cited = None
            for row in state.sale_eligibility.values():
                if row.sale_lot_id == sale_lot_id and row.version == sale_eligibility_version:
                    cited = row
                    break
            if cited is None:
                raise _Refusal(
                    "UNMATCHED_REFERENCE",
                    "Sale lot %s has no sale eligibility version %d; call list_sale_eligibility."
                    % (sale_lot_id, sale_eligibility_version),
                    "sale_eligibility_version",
                )

            existing = [r for r in state.sale_results.values() if r.sale_result_id == sale_result_id]
            by_version = {r.version: r for r in existing}
            current = max(existing, key=lambda r: r.version) if existing else None
            current_eligibility = self._current_eligibility(state, sale_lot_id)
            match_flag = (
                "CURRENT"
                if current_eligibility is not None and current_eligibility.version == sale_eligibility_version
                else "SUPERSEDED"
            )

            if sale_outcome == "VOID" and current is not None:
                if Decimal(str(price)) != Decimal(str(current.sale_price_usd)):
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "A VOID result must preserve sale_price_usd %s from version %d."
                        % (current.sale_price_usd, current.version),
                        "sale_price_usd",
                    )
                if buyer_id != current.buyer_id:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "A VOID result must preserve buyer_id %s from version %d." % (current.buyer_id, current.version),
                        "buyer_id",
                    )
                prior_sold = _parse_instant(current.sold_at) if current.sold_at is not None else None
                new_sold = _parse_instant(sold_at) if sold_at is not None else None
                if prior_sold != new_sold:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "A VOID result must preserve sold_at %s from version %d." % (current.sold_at, current.version),
                        "sold_at",
                    )

            record = _build(
                SaleResultVersion,
                {
                    "sale_result_id": sale_result_id,
                    "version": version,
                    "supersedes_version": supersedes_version,
                    "sale_id": sale_id,
                    "sale_lot_id": sale_lot_id,
                    "sale_eligibility_version": sale_eligibility_version,
                    "fair_id": fair_id,
                    "animal_id": animal_id,
                    "exhibitor_id": exhibitor_id,
                    "buyer_id": buyer_id,
                    "sale_price_usd": price,
                    "sale_outcome": sale_outcome,
                    "sold_at": sold_at,
                    "settlement_status": settlement_status,
                    "eligibility_version_match_at_import": match_flag,
                },
            )

            if version in by_version:
                if self._sale_result_wire(by_version[version]) == self._sale_result_wire(record):
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        "Version %d of sale result %s is already stored with identical values."
                        % (version, sale_result_id),
                        "version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    "Version %d of sale result %s is already stored with different values; a correction must be version %d."
                    % (version, sale_result_id, (current.version + 1) if current else 2),
                    "version",
                )
            if current is None:
                if version != 1 or supersedes_version is not None:
                    raise _Refusal(
                        "VERSION_CHAIN_INVALID",
                        "Sale result %s has no stored version, so only version 1 with a null supersedes_version is accepted."
                        % sale_result_id,
                        "version",
                    )
            elif version != current.version + 1 or supersedes_version != current.version:
                raise _Refusal(
                    "VERSION_CHAIN_INVALID",
                    "Sale result %s is current at version %d; the accepted next wire is version %d with supersedes_version %d."
                    % (sale_result_id, current.version, current.version + 1, current.version),
                    "version",
                )

            state.sale_results[_version_key(sale_result_id, version)] = record
            self._commit(state)
            return {
                "record": self._sale_result_wire(record),
                "is_current": True,
                "eligibility_version_match_at_import": match_flag,
            }
        except _Refusal as exc:
            return exc.payload

    @staticmethod
    def _sale_result_wire(record: SaleResultVersion) -> dict:
        keys = (
            "sale_result_id",
            "version",
            "supersedes_version",
            "sale_id",
            "sale_lot_id",
            "sale_eligibility_version",
            "fair_id",
            "animal_id",
            "exhibitor_id",
            "buyer_id",
            "sale_price_usd",
            "sale_outcome",
            "sold_at",
            "settlement_status",
        )
        dumped = record.model_dump()
        return {key: dumped[key] for key in keys}

    @tool
    def list_sale_results(
        self,
        sale_result_id: Optional[str] = None,
        sale_lot_id: Optional[str] = None,
        sale_id: Optional[str] = None,
        sale_outcome: Optional[Literal["SOLD", "NO_SALE", "VOID"]] = None,
        settlement_status: Optional[Literal["PENDING", "SETTLED", "VOID"]] = None,
    ) -> dict:
        """Read received sale result versions with currentness, mismatch and lot-status flags.

        Every version is retained and is_current is true only for the highest version of a sale result. A current VOID row is
        terminal, so that result is no longer reported as sold. Filters combine with AND; reading never writes state.

        Args:
            sale_result_id: Optional exact sale result ID filter.
            sale_lot_id: Optional exact sale lot ID filter.
            sale_id: Optional exact auction sale ID filter.
            sale_outcome: Optional filter: SOLD, NO_SALE, or VOID.
            settlement_status: Optional filter: PENDING, SETTLED, or VOID.

        Returns:
            dict with items, each holding record (all wire keys), is_current, eligibility_version_match_at_import, referenced_sale_lot_status and eligibility_version_is_current.
        """
        try:
            for name, value in (
                ("sale_result_id", sale_result_id),
                ("sale_lot_id", sale_lot_id),
                ("sale_id", sale_id),
            ):
                if value is not None and not isinstance(value, str):
                    raise _Refusal("INVALID_ARGUMENT", "%s must be a string." % name, name)
            if sale_outcome is not None and sale_outcome not in _SALE_OUTCOMES:
                raise _Refusal(
                    "INVALID_ARGUMENT", "sale_outcome must be one of SOLD, NO_SALE, VOID.", "sale_outcome"
                )
            if settlement_status is not None and settlement_status not in _SETTLEMENT_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "settlement_status must be one of PENDING, SETTLED, VOID.",
                    "settlement_status",
                )

            rows = list(self.config.sale_results.values())
            current_versions: Dict[str, int] = {}
            for row in rows:
                if row.sale_result_id not in current_versions or row.version > current_versions[row.sale_result_id]:
                    current_versions[row.sale_result_id] = row.version
            items = []
            for row in sorted(rows, key=lambda r: (r.sale_result_id, r.version)):
                if sale_result_id is not None and row.sale_result_id != sale_result_id:
                    continue
                if sale_lot_id is not None and row.sale_lot_id != sale_lot_id:
                    continue
                if sale_id is not None and row.sale_id != sale_id:
                    continue
                if sale_outcome is not None and row.sale_outcome != sale_outcome:
                    continue
                if settlement_status is not None and row.settlement_status != settlement_status:
                    continue
                cited = None
                for candidate in self.config.sale_eligibility.values():
                    if (
                        candidate.sale_lot_id == row.sale_lot_id
                        and candidate.version == row.sale_eligibility_version
                    ):
                        cited = candidate
                        break
                current_eligibility = self._current_eligibility(self.config, row.sale_lot_id)
                items.append(
                    {
                        "record": self._sale_result_wire(row),
                        "is_current": row.version == current_versions[row.sale_result_id],
                        "eligibility_version_match_at_import": row.eligibility_version_match_at_import,
                        "referenced_sale_lot_status": cited.sale_lot_status if cited is not None else None,
                        "eligibility_version_is_current": (
                            current_eligibility is not None
                            and current_eligibility.version == row.sale_eligibility_version
                        ),
                    }
                )
            return {"items": items}
        except _Refusal as exc:
            return exc.payload


TOOL_CLASS = CedarCountyFairBoard
