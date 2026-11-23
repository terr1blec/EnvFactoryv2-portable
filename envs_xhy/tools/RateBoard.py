"""RateBoard: the pricing desk of the Alder Commons car-sharing cooperative.

Publishes member-readable hourly rate codes, prices the MemberDesk protection
options, states the return terms and issues non-binding USD estimates.  It never
reserves, unlocks, returns or settles anything.
"""

import functools
from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

PACIFIC = timezone(timedelta(hours=-7))

VehicleClass = Literal["compact", "hatchback", "midsize_sedan", "wagon", "cargo_van", "pickup"]
LateChargeBasis = Literal["hourly_rate_per_started_hour", "flat_late_fee"]
FuelReturnPolicy = Literal["same_level", "full_to_full", "prepaid"]
DateTimeText = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

VEHICLE_CLASSES = ["compact", "hatchback", "midsize_sedan", "wagon", "cargo_van", "pickup"]
LATE_CHARGE_BASES = ["hourly_rate_per_started_hour", "flat_late_fee"]
FUEL_RETURN_POLICIES = ["same_level", "full_to_full", "prepaid"]
OPENING_TIME = "2026-07-24T16:00:00-07:00"

_SEED_PUBLISHED_AT = "2026-06-15T09:00:00-07:00"
_SEED_EFFECTIVE_FROM = "2026-07-01T00:00:00-07:00"


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class RateOfferVersion(BaseModel):
    """One immutable, self-contained quote-terms version of an hourly rate code."""

    rate_code: str = Field(description="Owning rate code.")
    version: int = Field(ge=1, description="Monotonic version number starting at 1.")
    effective_from: str = Field(description="Pacific instant from which this version governs quotes.")
    published_at: str = Field(description="Pacific instant the version was published.")
    reason_for_change: Optional[str] = Field(default=None, description="Why this version replaced its predecessor.")
    superseded_by_version: Optional[int] = Field(default=None, description="Version that replaced this one.")
    superseded_reason: Optional[str] = Field(default=None, description="Copy of the successor's reason_for_change.")
    hourly_price_cents: int = Field(gt=0, description="Hourly price in USD cents.")
    currency: Literal["USD"] = "USD"
    price_unit: Literal["per_hour"] = "per_hour"
    minimum_hours: int = Field(ge=1, description="Floor on billable hours.")
    included_miles_per_hour: int = Field(ge=0, description="Miles included per billable hour.")
    daily_mileage_cap_miles: int = Field(ge=0, description="Included-mileage ceiling per rental day.")
    excess_mile_price_cents: int = Field(ge=0, description="USD cents per mile beyond the included mileage.")
    daily_rate_cap_cents: Optional[int] = Field(default=None, gt=0, description="Ceiling on time-plus-mileage per day.")
    late_grace_minutes: int = Field(ge=0, description="Minutes past the booked return before a late charge starts.")
    late_charge_basis: LateChargeBasis = Field(description="How a late charge accrues.")
    late_flat_fee_cents: Optional[int] = Field(default=None, gt=0, description="Single late fee when the basis is flat.")
    fuel_return_policy: FuelReturnPolicy = Field(description="Published fuel/charge return condition.")
    cleaning_fee_cents: Optional[int] = Field(default=None, gt=0, description="Published cleaning fee.")


class RateOffer(BaseModel):
    """A member-facing hourly rate code."""

    rate_code: str = Field(description="Stable key of uppercase letters, digits and hyphens.")
    label: str
    description: str
    applies_to_vehicle_classes: List[VehicleClass] = Field(min_length=1)
    status: Literal["published", "archived"] = "published"
    current_version: int = Field(ge=1)
    created_at: str
    updated_at: str
    archived_at: Optional[str] = None
    archive_reason: Optional[str] = None


class ProtectionCatalogueEntry(BaseModel):
    """Read-only mirror of MemberDesk's published protection-option catalogue."""

    protection_option_code: str
    label: str
    catalogue_summary: str


class ProtectionOfferVersion(BaseModel):
    """One immutable priced version of a MemberDesk protection option."""

    protection_option_code: str
    version: int = Field(ge=1)
    per_hour_price_cents: int = Field(gt=0, description="USD cents per billable hour of protection.")
    currency: Literal["USD"] = "USD"
    price_unit: Literal["per_hour"] = "per_hour"
    deductible_cents: int = Field(ge=0, description="Member deductible in USD cents.")
    coverage_summary: str
    exclusions: List[str] = Field(default_factory=list)
    effective_from: str
    published_at: str
    reason_for_change: Optional[str] = None
    superseded_by_version: Optional[int] = None
    superseded_reason: Optional[str] = None


class ProtectionOffer(BaseModel):
    """A priced protection option keyed by a MemberDesk protection option code."""

    protection_option_code: str
    label: str
    status: Literal["published", "archived"] = "published"
    current_version: int = Field(ge=1)
    created_at: str
    updated_at: str
    archived_at: Optional[str] = None
    archive_reason: Optional[str] = None


class OfferQuote(BaseModel):
    """An immutable, explicitly non-binding USD estimate."""

    quote_reference: str
    rate_code: str
    rate_version: int = Field(ge=1)
    protection_option_code: str
    protection_version: int = Field(ge=1)
    pickup_at: str
    estimated_hours: int = Field(ge=1)
    estimated_miles: int = Field(ge=0)
    billable_hours: int = Field(ge=1)
    hourly_subtotal_cents: int = Field(ge=0)
    included_mileage_miles: int = Field(ge=0)
    estimated_excess_miles: int = Field(ge=0)
    estimated_excess_mile_charge_cents: int = Field(ge=0)
    protection_subtotal_cents: int = Field(ge=0)
    time_mileage_total_cents: int = Field(ge=0)
    estimated_total_cents: int = Field(ge=0)
    currency: Literal["USD"] = "USD"
    quoted_at: str
    superseded_by_quote_reference: Optional[str] = None


# ---------------------------------------------------------------------------
# Opening fixtures (published before the opening instant)
# ---------------------------------------------------------------------------

_RATE_FIXTURES = [
    ("ECO-HR", "Compact hourly", "Hourly use of a cooperative compact car.",
     ["compact"], 1150, 1, 20, 180, 45, 8900),
    ("WAGON-HR", "Midsize wagon hourly", "Hourly use of a cooperative midsize wagon.",
     ["wagon"], 1475, 1, 25, 200, 50, 11500),
    ("VAN-HR", "Cargo van hourly", "Hourly use of a cooperative cargo van.",
     ["cargo_van"], 1900, 2, 20, 150, 60, 13900),
]

_PROTECTION_FIXTURES = [
    ("PROTECT_STANDARD", "Standard protection", "Damage waiver with a standard deductible.",
     250, 100000, "Damage waiver with a standard deductible for covered damage.",
     ["personal belongings", "use outside the cooperative's operating area"]),
    ("PROTECT_REDUCED", "Reduced deductible", "Damage waiver with a reduced deductible.",
     600, 25000, "Damage waiver with a reduced deductible for covered damage.",
     ["personal belongings", "driving by an unlisted driver"]),
    ("PROTECT_ZERO", "Zero deductible", "Damage waiver with no deductible.",
     1100, 0, "Damage waiver with no deductible for covered damage.",
     ["personal belongings", "deliberate damage", "unauthorised off-road use"]),
]

# MemberDesk codes published in the catalogue that RateBoard has not yet priced.
_UNPRICED_CATALOGUE_FIXTURES = [
    ("PROTECT_PLUS", "Plus protection", "Extended damage waiver."),
]


def _seed_rate_offers() -> Dict[str, RateOffer]:
    out: Dict[str, RateOffer] = {}
    for code, label, desc, classes, _hourly, _minh, _incl, _capm, _excess, _daycap in _RATE_FIXTURES:
        out[code] = RateOffer(
            rate_code=code, label=label, description=desc,
            applies_to_vehicle_classes=list(classes), status="published", current_version=1,
            created_at=_SEED_PUBLISHED_AT, updated_at=_SEED_PUBLISHED_AT,
        )
    return out


def _seed_rate_versions() -> Dict[str, RateOfferVersion]:
    out: Dict[str, RateOfferVersion] = {}
    for code, _label, _desc, _classes, hourly, minh, incl, capm, excess, daycap in _RATE_FIXTURES:
        out[f"{code}:1"] = RateOfferVersion(
            rate_code=code, version=1, effective_from=_SEED_EFFECTIVE_FROM,
            published_at=_SEED_PUBLISHED_AT, reason_for_change=None,
            hourly_price_cents=hourly, minimum_hours=minh, included_miles_per_hour=incl,
            daily_mileage_cap_miles=capm, excess_mile_price_cents=excess,
            daily_rate_cap_cents=daycap, late_grace_minutes=15,
            late_charge_basis="hourly_rate_per_started_hour", late_flat_fee_cents=None,
            fuel_return_policy="same_level", cleaning_fee_cents=None,
        )
    return out


def _seed_protection_catalogue() -> Dict[str, ProtectionCatalogueEntry]:
    out: Dict[str, ProtectionCatalogueEntry] = {}
    for code, label, summary, _php, _ded, _cov, _exc in _PROTECTION_FIXTURES:
        out[code] = ProtectionCatalogueEntry(
            protection_option_code=code, label=label, catalogue_summary=summary)
    for code, label, summary in _UNPRICED_CATALOGUE_FIXTURES:
        out[code] = ProtectionCatalogueEntry(
            protection_option_code=code, label=label, catalogue_summary=summary)
    return out


def _seed_protection_offers() -> Dict[str, ProtectionOffer]:
    out: Dict[str, ProtectionOffer] = {}
    for code, label, _summary, _php, _ded, _cov, _exc in _PROTECTION_FIXTURES:
        out[code] = ProtectionOffer(
            protection_option_code=code, label=label, status="published", current_version=1,
            created_at=_SEED_PUBLISHED_AT, updated_at=_SEED_PUBLISHED_AT)
    return out


def _seed_protection_versions() -> Dict[str, ProtectionOfferVersion]:
    out: Dict[str, ProtectionOfferVersion] = {}
    for code, _label, _summary, php, ded, cov, exc in _PROTECTION_FIXTURES:
        out[f"{code}:1"] = ProtectionOfferVersion(
            protection_option_code=code, version=1, per_hour_price_cents=php,
            deductible_cents=ded, coverage_summary=cov, exclusions=list(exc),
            effective_from=_SEED_EFFECTIVE_FROM, published_at=_SEED_PUBLISHED_AT,
        )
    return out


class RateBoardState(BaseModel):
    """Complete RateBoard state."""

    current_time: str = Field(default=OPENING_TIME, description="Pacific instant the desk reads as now.")
    quote_seq: int = Field(default=0, ge=0, description="Last issued quote sequence number.")
    rate_offers: Dict[str, RateOffer] = Field(default_factory=_seed_rate_offers)
    rate_versions: Dict[str, RateOfferVersion] = Field(default_factory=_seed_rate_versions)
    protection_catalogue: Dict[str, ProtectionCatalogueEntry] = Field(default_factory=_seed_protection_catalogue)
    protection_offers: Dict[str, ProtectionOffer] = Field(default_factory=_seed_protection_offers)
    protection_versions: Dict[str, ProtectionOfferVersion] = Field(default_factory=_seed_protection_versions)
    quotes: Dict[str, OfferQuote] = Field(default_factory=dict)


AUTHORING_POLICY = {
    "seed": [
        "/rate_offers",
        "/rate_versions",
        "/protection_catalogue",
        "/protection_offers",
        "/protection_versions",
    ],
    "advance": [],
    "protected": [
        "/quote_seq",
        "/rate_offers/*/rate_code",
        "/protection_offers/*/protection_option_code",
        "/protection_catalogue/*/protection_option_code",
    ],
    "collections": {
        "/rate_offers": {"key": "rate_code"},
        "/protection_offers": {"key": "protection_option_code"},
        "/quotes": {"key": "quote_reference", "counter": "/quote_seq",
                    "counter_prefix": "QT-", "counter_offset": 0},
    },
}


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled business refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, param: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.param = param

    def envelope(self) -> dict:
        body = {"type": "invalid_request_error", "code": self.code, "message": self.message}
        if self.param is not None:
            body["param"] = self.param
        return {"error": body}


def _catch_refusal(func):
    """Return RateBoard's native refusal envelope instead of raising out of the tool."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            errors = exc.errors()
            message = errors[0].get("msg", "invalid") if errors else "invalid"
            return _Refusal(
                "invalid_parameter",
                f"the request would create an invalid record: {message}",
            ).envelope()

    return wrapper


def _parse_instant(value, param: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("invalid_parameter",
                       f"{param} must be an ISO-8601 date-time string, e.g. 2026-07-25T10:00:00-07:00",
                       param)
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal("invalid_parameter",
                       f"{param} must be an ISO-8601 date-time, e.g. 2026-07-25T10:00:00-07:00",
                       param)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=PACIFIC)
    return parsed


def _fmt_instant(moment: datetime) -> str:
    return moment.astimezone(PACIFIC).isoformat()


def _require_text(value, param: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_parameter", f"{param} must be a string", param)
    if not value.strip():
        raise _Refusal("invalid_parameter", f"{param} must not be blank", param)
    return value


def _require_int(value, param: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_parameter", f"{param} must be an integer", param)
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_parameter", f"{param} must be at least {minimum}", param)
    return value


def _optional_int(value, param: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _require_int(value, param, minimum)


def _require_bool(value, param: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("invalid_parameter", f"{param} must be a boolean", param)
    return value


def _require_code(value, param: str) -> str:
    text = _require_text(value, param)
    allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-")
    if text != text.strip() or text[0] == "-" or any(ch not in allowed for ch in text):
        raise _Refusal("invalid_parameter",
                       f"{param} must use only uppercase letters, digits and hyphens, e.g. 'PICKUP-HR'",
                       param)
    return text


def _require_string_list(value, param: str, allow_empty: bool) -> List[str]:
    if not isinstance(value, list):
        raise _Refusal("invalid_parameter", f"{param} must be a list of strings", param)
    out: List[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise _Refusal("invalid_parameter", f"{param} must contain only non-blank strings", param)
        out.append(item)
    if not allow_empty and not out:
        raise _Refusal("invalid_parameter", f"{param} must contain at least one entry", param)
    return out


def _require_choice(value, param: str, allowed: List[str]) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_parameter", f"{param} must be a string", param)
    if value not in allowed:
        raise _Refusal("invalid_parameter", f"{param} must be one of {', '.join(allowed)}", param)
    return value


_RATE_TERM_FIELDS = (
    "hourly_price_cents", "minimum_hours", "included_miles_per_hour", "daily_mileage_cap_miles",
    "excess_mile_price_cents", "daily_rate_cap_cents", "late_grace_minutes", "late_charge_basis",
    "late_flat_fee_cents", "fuel_return_policy", "cleaning_fee_cents",
)
_PROTECTION_TERM_FIELDS = ("per_hour_price_cents", "deductible_cents", "coverage_summary", "exclusions")
_FROZEN_RATE_VERSION_FIELDS = _RATE_TERM_FIELDS + ("rate_code", "version", "effective_from", "published_at")
_FROZEN_PROTECTION_VERSION_FIELDS = _PROTECTION_TERM_FIELDS + (
    "protection_option_code", "version", "effective_from", "published_at")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state that breaks RateBoard's links or rewrites published terms."""
    offers = after.get("rate_offers") or {}
    versions = after.get("rate_versions") or {}
    catalogue = after.get("protection_catalogue") or {}
    priced = after.get("protection_offers") or {}
    priced_versions = after.get("protection_versions") or {}

    for key, offer in offers.items():
        if offer.get("rate_code") != key:
            raise ValueError(f"rate_offers[{key!r}].rate_code is {offer.get('rate_code')!r}; it must equal the key {key!r}")
        if f"{key}:{offer.get('current_version')}" not in versions:
            raise ValueError(
                f"rate_offers[{key!r}].current_version {offer.get('current_version')} has no rate_versions entry; "
                f"accepted versions are {sorted(versions)}")

    for key, ver in versions.items():
        code = ver.get("rate_code")
        if code not in offers:
            raise ValueError(f"rate_versions[{key!r}].rate_code {code!r} is not a known rate offer")
        if key != f"{code}:{ver.get('version')}":
            raise ValueError(f"rate_versions key {key!r} must be '<rate_code>:<version>', i.e. {code}:{ver.get('version')}")
        if ver.get("version", 0) > offers[code].get("current_version", 0):
            raise ValueError(
                f"rate_versions[{key!r}].version {ver.get('version')} is newer than rate_offers[{code!r}].current_version "
                f"{offers[code].get('current_version')}")
        successor = ver.get("superseded_by_version")
        if successor is not None:
            skey = f"{code}:{successor}"
            if skey not in versions:
                raise ValueError(f"rate_versions[{key!r}].superseded_by_version {successor} has no {skey} entry")
            if successor <= ver.get("version", 0):
                raise ValueError(f"rate_versions[{key!r}].superseded_by_version {successor} must be later than version {ver.get('version')}")
            if _parse_instant(versions[skey].get("effective_from"), "effective_from") <= _parse_instant(
                    ver.get("effective_from"), "effective_from"):
                raise ValueError(
                    f"rate_versions[{skey}].effective_from must be later than rate_versions[{key}].effective_from")

    for code, offer in priced.items():
        if offer.get("protection_option_code") != code:
            raise ValueError(f"protection_offers[{code!r}].protection_option_code must equal the key {code!r}")
        if code not in catalogue:
            raise ValueError(
                f"protection_offers[{code!r}] prices a code MemberDesk does not publish; "
                f"accepted codes are {sorted(catalogue)}")
        if f"{code}:{offer.get('current_version')}" not in priced_versions:
            raise ValueError(f"protection_offers[{code!r}].current_version {offer.get('current_version')} has no priced version")

    for key, ver in priced_versions.items():
        code = ver.get("protection_option_code")
        if code not in priced:
            raise ValueError(f"protection_versions[{key!r}] prices {code!r}, which has no protection_offers record")
        if code not in catalogue:
            raise ValueError(f"protection_versions[{key!r}] prices {code!r}, which MemberDesk does not publish")
        if key != f"{code}:{ver.get('version')}":
            raise ValueError(f"protection_versions key {key!r} must be '{code}:{ver.get('version')}'")
        successor = ver.get("superseded_by_version")
        if successor is not None:
            skey = f"{code}:{successor}"
            if skey not in priced_versions:
                raise ValueError(f"protection_versions[{key!r}].superseded_by_version {successor} has no {skey} entry")

    for key, old in (before.get("rate_versions") or {}).items():
        new = versions.get(key)
        if new is None:
            raise ValueError(f"published rate version {key!r} may not be deleted; publish a new version instead")
        for field in _FROZEN_RATE_VERSION_FIELDS:
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"rate_versions[{key!r}].{field} is immutable once published "
                    f"(was {old.get(field)!r}, would become {new.get(field)!r}); publish a new version instead")

    for key, old in (before.get("protection_versions") or {}).items():
        new = priced_versions.get(key)
        if new is None:
            raise ValueError(f"priced protection version {key!r} may not be deleted; publish a new version instead")
        for field in _FROZEN_PROTECTION_VERSION_FIELDS:
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"protection_versions[{key!r}].{field} is immutable once published "
                    f"(was {old.get(field)!r}, would become {new.get(field)!r}); publish a new version instead")

    for ref, quote in (after.get("quotes") or {}).items():
        if quote.get("quote_reference") != ref:
            raise ValueError(f"quotes[{ref!r}].quote_reference must equal the key {ref!r}")
        if f"{quote.get('rate_code')}:{quote.get('rate_version')}" not in versions:
            raise ValueError(f"quotes[{ref!r}] cites rate version {quote.get('rate_code')}:{quote.get('rate_version')}, which does not exist")
        if f"{quote.get('protection_option_code')}:{quote.get('protection_version')}" not in priced_versions:
            raise ValueError(f"quotes[{ref!r}] cites protection version {quote.get('protection_option_code')}:{quote.get('protection_version')}, which does not exist")
        if quote.get("estimated_total_cents") != quote.get("time_mileage_total_cents", 0) + quote.get("protection_subtotal_cents", 0):
            raise ValueError(f"quotes[{ref!r}].estimated_total_cents must equal time_mileage_total_cents + protection_subtotal_cents")


class RateBoard:
    """RateBoard environment: published tariffs, priced protection and non-binding estimates."""

    def __init__(self, config: dict):
        self.config = RateBoardState(**config)

    # -- internals ---------------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _install(self, data: dict) -> None:
        try:
            self.config = RateBoardState(**data)
        except ValidationError as exc:
            raise _Refusal("invalid_parameter", f"the resulting state would be invalid: {exc.errors()[0].get('msg', 'invalid')}", None)

    def _governing_rate_version(self, code: str, at: datetime) -> Optional[RateOfferVersion]:
        best: Optional[RateOfferVersion] = None
        best_eff: Optional[datetime] = None
        for key in self.config.rate_versions:
            ver = self.config.rate_versions[key]
            if ver.rate_code != code:
                continue
            eff = _parse_instant(ver.effective_from, "effective_from")
            if eff <= at and (best_eff is None or eff > best_eff):
                best, best_eff = ver, eff
        return best

    def _governing_protection_version(self, code: str, at: datetime) -> Optional[ProtectionOfferVersion]:
        best: Optional[ProtectionOfferVersion] = None
        best_eff: Optional[datetime] = None
        for key in self.config.protection_versions:
            ver = self.config.protection_versions[key]
            if ver.protection_option_code != code:
                continue
            eff = _parse_instant(ver.effective_from, "effective_from")
            if eff <= at and (best_eff is None or eff > best_eff):
                best, best_eff = ver, eff
        return best

    def _rate_until(self, code: str, version: int) -> Optional[str]:
        nxt = self.config.rate_versions.get(f"{code}:{version + 1}")
        return nxt.effective_from if nxt is not None else None

    def _protection_until(self, code: str, version: int) -> Optional[str]:
        nxt = self.config.protection_versions.get(f"{code}:{version + 1}")
        return nxt.effective_from if nxt is not None else None

    def _rate_terms(self, ver: RateOfferVersion) -> dict:
        return {
            "hourly_price_cents": ver.hourly_price_cents,
            "price_unit": ver.price_unit,
            "minimum_hours": ver.minimum_hours,
            "included_miles_per_hour": ver.included_miles_per_hour,
            "daily_mileage_cap_miles": ver.daily_mileage_cap_miles,
            "excess_mile_price_cents": ver.excess_mile_price_cents,
            "daily_rate_cap_cents": ver.daily_rate_cap_cents,
            "late_grace_minutes": ver.late_grace_minutes,
            "late_charge_basis": ver.late_charge_basis,
            "late_flat_fee_cents": ver.late_flat_fee_cents,
            "fuel_return_policy": ver.fuel_return_policy,
            "cleaning_fee_cents": ver.cleaning_fee_cents,
            "effective_from": ver.effective_from,
            "effective_until": self._rate_until(ver.rate_code, ver.version),
        }

    def _rate_version_payload(self, ver: RateOfferVersion) -> dict:
        payload = {"version": ver.version}
        payload.update(self._rate_terms(ver))
        payload["published_at"] = ver.published_at
        payload["reason_for_change"] = ver.reason_for_change
        payload["superseded_by_version"] = ver.superseded_by_version
        payload["superseded_reason"] = ver.superseded_reason
        payload["currency"] = ver.currency
        return payload

    def _protection_terms(self, ver: ProtectionOfferVersion) -> dict:
        return {
            "per_hour_price_cents": ver.per_hour_price_cents,
            "price_unit": ver.price_unit,
            "deductible_cents": ver.deductible_cents,
            "coverage_summary": ver.coverage_summary,
            "exclusions": list(ver.exclusions),
            "effective_from": ver.effective_from,
            "effective_until": self._protection_until(ver.protection_option_code, ver.version),
        }

    def _protection_version_payload(self, ver: ProtectionOfferVersion) -> dict:
        payload = {"version": ver.version}
        payload.update(self._protection_terms(ver))
        payload["published_at"] = ver.published_at
        payload["reason_for_change"] = ver.reason_for_change
        payload["superseded_by_version"] = ver.superseded_by_version
        payload["superseded_reason"] = ver.superseded_reason
        payload["currency"] = ver.currency
        return payload

    def _rate_offer_payload(self, offer: RateOffer, ver: RateOfferVersion) -> dict:
        return {
            "rate_code": offer.rate_code,
            "label": offer.label,
            "description": offer.description,
            "applies_to_vehicle_classes": list(offer.applies_to_vehicle_classes),
            "status": offer.status,
            "current_version": offer.current_version,
            "is_current": ver.version == offer.current_version,
            "created_at": offer.created_at,
            "updated_at": offer.updated_at,
            "archived_at": offer.archived_at,
            "archive_reason": offer.archive_reason,
            "version": self._rate_version_payload(ver),
        }

    def _protection_offer_payload(self, offer: ProtectionOffer, ver: ProtectionOfferVersion) -> dict:
        return {
            "protection_option_code": offer.protection_option_code,
            "label": offer.label,
            "status": offer.status,
            "current_version": offer.current_version,
            "is_current": ver.version == offer.current_version,
            "created_at": offer.created_at,
            "updated_at": offer.updated_at,
            "archived_at": offer.archived_at,
            "archive_reason": offer.archive_reason,
            "version": self._protection_version_payload(ver),
        }

    def _page_args(self, page, per_page):
        page_num = _require_int(page, "page", 1)
        per = _require_int(per_page, "per_page", 1)
        if per > 100:
            raise _Refusal("invalid_parameter", "per_page must be between 1 and 100", "per_page")
        return page_num, per

    def _paginate(self, rows: List[dict], page: int, per_page: int) -> dict:
        start = (page - 1) * per_page
        return {
            "object": "list",
            "page": page,
            "per_page": per_page,
            "has_more": start + per_page < len(rows),
            "data": rows[start:start + per_page],
        }

    def _validated_rate_terms(
        self,
        hourly_price_cents,
        minimum_hours,
        included_miles_per_hour,
        daily_mileage_cap_miles,
        excess_mile_price_cents,
        daily_rate_cap_cents,
        late_grace_minutes,
        late_charge_basis,
        late_flat_fee_cents,
        fuel_return_policy,
        cleaning_fee_cents,
    ) -> dict:
        hourly = _require_int(hourly_price_cents, "hourly_price_cents", 1)
        minimum = _require_int(minimum_hours, "minimum_hours", 1)
        included = _require_int(included_miles_per_hour, "included_miles_per_hour", 0)
        cap_miles = _require_int(daily_mileage_cap_miles, "daily_mileage_cap_miles", 0)
        excess = _require_int(excess_mile_price_cents, "excess_mile_price_cents", 0)
        day_cap = _optional_int(daily_rate_cap_cents, "daily_rate_cap_cents", 1)
        grace = _require_int(late_grace_minutes, "late_grace_minutes", 0)
        basis = _require_choice(late_charge_basis, "late_charge_basis", LATE_CHARGE_BASES)
        flat = _optional_int(late_flat_fee_cents, "late_flat_fee_cents", 1)
        fuel = _require_choice(fuel_return_policy, "fuel_return_policy", FUEL_RETURN_POLICIES)
        cleaning = _optional_int(cleaning_fee_cents, "cleaning_fee_cents", 1)
        if basis == "flat_late_fee":
            if flat is None:
                raise _Refusal("invalid_parameter",
                               "late_flat_fee_cents is required when late_charge_basis is flat_late_fee",
                               "late_flat_fee_cents")
        elif flat is not None:
            raise _Refusal("invalid_parameter",
                           "late_flat_fee_cents must be omitted unless late_charge_basis is flat_late_fee",
                           "late_flat_fee_cents")
        return {
            "hourly_price_cents": hourly,
            "minimum_hours": minimum,
            "included_miles_per_hour": included,
            "daily_mileage_cap_miles": cap_miles,
            "excess_mile_price_cents": excess,
            "daily_rate_cap_cents": day_cap,
            "late_grace_minutes": grace,
            "late_charge_basis": basis,
            "late_flat_fee_cents": flat,
            "fuel_return_policy": fuel,
            "cleaning_fee_cents": cleaning,
        }

    def _validated_protection_terms(self, per_hour_price_cents, deductible_cents, coverage_summary, exclusions) -> dict:
        per_hour = _require_int(per_hour_price_cents, "per_hour_price_cents", 1)
        deductible = _require_int(deductible_cents, "deductible_cents", 0)
        summary = _require_text(coverage_summary, "coverage_summary")
        items = _require_string_list(exclusions, "exclusions", allow_empty=True)
        return {
            "per_hour_price_cents": per_hour,
            "deductible_cents": deductible,
            "coverage_summary": summary,
            "exclusions": items,
        }

    # -- public tools: discovery -------------------------------------------

    @tool
    @_catch_refusal
    def list_rate_offers(
        self,
        vehicle_class: Optional[VehicleClass] = None,
        rate_code: Optional[str] = None,
        pickup_at: Optional[DateTimeText] = None,
        include_archived: bool = False,
        page: int = 1,
        per_page: int = 10,
    ) -> dict:
        """Lists the published hourly offers the reservations coordinator compares.

        Read-only: it states tariff terms, never availability, and holds no vehicle. Each
        row shows the version in force at `pickup_at` (otherwise the newest version) with
        its hourly price in USD cents, included-mileage and late/return terms.

        Args:
            vehicle_class: Optional class filter, one of compact, hatchback, midsize_sedan,
                wagon, cargo_van, pickup; matches the class of the chosen fleet vehicle.
            rate_code: Optional case-insensitive substring match on the rate code.
            pickup_at: Optional pickup instant in Pacific time; selects the governing version.
            include_archived: Also return withdrawn offers; default false.
            page: 1-based page number; default 1.
            per_page: Rows per page, 1-100; default 10.

        Returns:
            A list envelope with page, per_page, has_more and data rows of rate code, label,
            classes, status, current_version, effective flag and full version terms
            including hourly_price_cents, included mileage, late basis and fuel policy.
        """
        if vehicle_class is not None:
            _require_choice(vehicle_class, "vehicle_class", VEHICLE_CLASSES)
        if rate_code is not None:
            _require_text(rate_code, "rate_code")
        include_archived = _require_bool(include_archived, "include_archived")
        page_num, per = self._page_args(page, per_page)
        if pickup_at is not None:
            reference = _parse_instant(pickup_at, "pickup_at")
        else:
            reference = self._now()
        needle = rate_code.lower() if rate_code is not None else None
        rows: List[dict] = []
        for code in sorted(self.config.rate_offers):
            offer = self.config.rate_offers[code]
            if not include_archived and offer.status != "published":
                continue
            if needle is not None and needle not in code.lower():
                continue
            if vehicle_class is not None and vehicle_class not in offer.applies_to_vehicle_classes:
                continue
            if pickup_at is not None:
                ver = self._governing_rate_version(code, reference)
            else:
                ver = self.config.rate_versions.get(f"{code}:{offer.current_version}")
            row = {
                "rate_code": offer.rate_code,
                "label": offer.label,
                "description": offer.description,
                "applies_to_vehicle_classes": list(offer.applies_to_vehicle_classes),
                "status": offer.status,
                "current_version": offer.current_version,
                "effective": ver is not None and _parse_instant(ver.effective_from, "effective_from") <= reference,
                "version": self._rate_version_payload(ver) if ver is not None else None,
                "created_at": offer.created_at,
                "updated_at": offer.updated_at,
                "archived_at": offer.archived_at,
                "archive_reason": offer.archive_reason,
            }
            rows.append(row)
        return self._paginate(rows, page_num, per)

    @tool
    @_catch_refusal
    def get_rate_offer(
        self,
        rate_code: str,
        version: Optional[int] = None,
        pickup_at: Optional[DateTimeText] = None,
    ) -> dict:
        """Resolves one rate code and version, including versions a booking already cites.

        Read-only. Use it to confirm the exact terms stored in a booking's quote snapshot:
        a superseded version is returned unchanged with is_current false and the reason it
        was replaced, and archived codes stay readable with their archive reason.

        Args:
            rate_code: Rate code to read, as stored in a booking snapshot or listed by
                list_rate_offers, e.g. 'ECO-HR'.
            version: Optional exact version number to resolve.
            pickup_at: Optional pickup instant in Pacific time; resolves the governing
                version when `version` is omitted.

        Returns:
            The offer with status, current_version, is_current, the resolved version's full
            terms and version_history newest first; unknown codes or versions are refused.
        """
        code = _require_text(rate_code, "rate_code")
        offer = self.config.rate_offers.get(code)
        if offer is None:
            raise _Refusal("resource_missing", f"No such rate code: '{code}'", "rate_code")
        if version is not None:
            wanted = _require_int(version, "version", 1)
            ver = self.config.rate_versions.get(f"{code}:{wanted}")
            if ver is None:
                raise _Refusal("resource_missing", f"Rate code '{code}' has no version {wanted}", "version")
        elif pickup_at is not None:
            reference = _parse_instant(pickup_at, "pickup_at")
            ver = self._governing_rate_version(code, reference)
            if ver is None:
                raise _Refusal("resource_missing",
                               f"Rate code '{code}' has no version in force at {_fmt_instant(reference)}",
                               "pickup_at")
        else:
            ver = self.config.rate_versions.get(f"{code}:{offer.current_version}")
            if ver is None:
                raise _Refusal("resource_missing",
                               f"Rate code '{code}' has no version {offer.current_version}", "rate_code")
        payload = self._rate_offer_payload(offer, ver)
        history = [
            self._rate_version_payload(self.config.rate_versions[key])
            for key in sorted(
                (k for k in self.config.rate_versions if self.config.rate_versions[k].rate_code == code),
                key=lambda k: self.config.rate_versions[k].version,
                reverse=True,
            )
        ]
        payload["version_history"] = history
        return payload

    # -- public tools: publish / revise the tariff --------------------------

    @tool
    @_catch_refusal
    def publish_rate_offer(
        self,
        rate_code: str,
        label: str,
        description: str,
        applies_to_vehicle_classes: List[VehicleClass],
        hourly_price_cents: int,
        minimum_hours: int,
        included_miles_per_hour: int,
        daily_mileage_cap_miles: int,
        excess_mile_price_cents: int,
        late_grace_minutes: int,
        late_charge_basis: LateChargeBasis,
        fuel_return_policy: FuelReturnPolicy,
        daily_rate_cap_cents: Optional[int] = None,
        late_flat_fee_cents: Optional[int] = None,
        cleaning_fee_cents: Optional[int] = None,
        effective_from: Optional[DateTimeText] = None,
    ) -> dict:
        """Creates a new hourly rate code at version 1 so it becomes quotable.

        A rate code is never reused, in any status, because bookings cite rate code plus
        version forever; a mistaken code is repaired by archiving it and minting a new one.
        Publication is atomic and the version terms are immutable afterwards.

        Args:
            rate_code: New stable key of uppercase letters, digits and hyphens, e.g. 'PICKUP-HR'.
            label: Member-readable name, e.g. 'Pickup hourly'.
            description: One or two member-readable sentences describing the offer.
            applies_to_vehicle_classes: Non-empty list from compact, hatchback,
                midsize_sedan, wagon, cargo_van, pickup.
            hourly_price_cents: Hourly price in USD cents, greater than 0.
            minimum_hours: Floor on billable hours, at least 1.
            included_miles_per_hour: Miles included per billable hour, 0 or more.
            daily_mileage_cap_miles: Included-mileage ceiling per rental day, 0 or more.
            excess_mile_price_cents: USD cents per mile beyond the included mileage.
            late_grace_minutes: Minutes past the booked return before a late charge starts.
            late_charge_basis: hourly_rate_per_started_hour or flat_late_fee.
            fuel_return_policy: same_level, full_to_full or prepaid; a return condition only.
            daily_rate_cap_cents: Optional ceiling on the time-plus-mileage component per day.
            late_flat_fee_cents: Required when late_charge_basis is flat_late_fee, else omit.
            cleaning_fee_cents: Optional stated cleaning fee; a return condition only.
            effective_from: Pacific date-time from which version 1 governs quotes; defaults
                to the current instant and may not be in the past.

        Returns:
            The new offer with status published, current_version 1 and the full version 1
            terms; a duplicate code, unknown vehicle class or past effective date is refused.
        """
        code = _require_code(rate_code, "rate_code")
        name = _require_text(label, "label")
        summary = _require_text(description, "description")
        classes = _require_string_list(applies_to_vehicle_classes, "applies_to_vehicle_classes", allow_empty=False)
        for item in classes:
            _require_choice(item, "applies_to_vehicle_classes", VEHICLE_CLASSES)
        terms = self._validated_rate_terms(
            hourly_price_cents, minimum_hours, included_miles_per_hour, daily_mileage_cap_miles,
            excess_mile_price_cents, daily_rate_cap_cents, late_grace_minutes, late_charge_basis,
            late_flat_fee_cents, fuel_return_policy, cleaning_fee_cents)
        now = self._now()
        if effective_from is None:
            effective = now
        else:
            effective = _parse_instant(effective_from, "effective_from")
            if effective < now:
                raise _Refusal("invalid_parameter",
                               f"effective_from may not precede the current instant ({self.config.current_time})",
                               "effective_from")
        if code in self.config.rate_offers:
            raise _Refusal("resource_already_exists",
                           f"Rate code '{code}' already exists; a code is never reused, publish a new code instead",
                           "rate_code")
        stamp = _fmt_instant(now)
        data = self.config.model_dump()
        data["rate_offers"][code] = {
            "rate_code": code, "label": name, "description": summary,
            "applies_to_vehicle_classes": classes, "status": "published",
            "current_version": 1, "created_at": stamp, "updated_at": stamp,
            "archived_at": None, "archive_reason": None,
        }
        version = {
            "rate_code": code, "version": 1, "effective_from": _fmt_instant(effective),
            "published_at": stamp, "reason_for_change": None,
            "superseded_by_version": None, "superseded_reason": None,
            "currency": "USD", "price_unit": "per_hour",
        }
        version.update(terms)
        data["rate_versions"][f"{code}:1"] = version
        self._install(data)
        return self._rate_offer_payload(self.config.rate_offers[code], self.config.rate_versions[f"{code}:1"])

    @tool
    @_catch_refusal
    def revise_rate_offer(
        self,
        rate_code: str,
        reason_for_change: str,
        hourly_price_cents: int,
        minimum_hours: int,
        included_miles_per_hour: int,
        daily_mileage_cap_miles: int,
        excess_mile_price_cents: int,
        late_grace_minutes: int,
        late_charge_basis: LateChargeBasis,
        fuel_return_policy: FuelReturnPolicy,
        daily_rate_cap_cents: Optional[int] = None,
        late_flat_fee_cents: Optional[int] = None,
        cleaning_fee_cents: Optional[int] = None,
        effective_from: Optional[DateTimeText] = None,
    ) -> dict:
        """Publishes a new immutable version of a published rate code, superseding the prior one.

        Use it for a re-price or a correction: restate the complete term set, because each
        version is self-contained and the prior version is never edited. The prior version
        stays readable through get_rate_offer with the supplied reason as its
        superseded_reason, so a booking snapshot citing it still resolves.

        Args:
            rate_code: Existing published rate code to revise, e.g. 'ECO-HR'.
            reason_for_change: Non-blank explanation copied into the prior version's
                superseded_reason, e.g. 'hourly price keyed as 11.50 instead of 15.10'.
            hourly_price_cents: Hourly price in USD cents for the new version, greater than 0.
            minimum_hours: Floor on billable hours, at least 1.
            included_miles_per_hour: Miles included per billable hour, 0 or more.
            daily_mileage_cap_miles: Included-mileage ceiling per rental day, 0 or more.
            excess_mile_price_cents: USD cents per mile beyond the included mileage.
            late_grace_minutes: Minutes past the booked return before a late charge starts.
            late_charge_basis: hourly_rate_per_started_hour or flat_late_fee.
            fuel_return_policy: same_level, full_to_full or prepaid; a return condition only.
            daily_rate_cap_cents: Optional ceiling on the time-plus-mileage component per day.
            late_flat_fee_cents: Required when late_charge_basis is flat_late_fee, else omit.
            cleaning_fee_cents: Optional stated cleaning fee; a return condition only.
            effective_from: Pacific date-time from which the new version governs quotes;
                defaults to the current instant, may not be in the past or at or before the
                latest version's effective_from.

        Returns:
            The offer with the new current_version and its version terms plus the superseded
            version summary; an archived code, an unchanged term set or a non-increasing
            effective date is refused with nothing changed.
        """
        code = _require_text(rate_code, "rate_code")
        reason = _require_text(reason_for_change, "reason_for_change")
        offer = self.config.rate_offers.get(code)
        if offer is None:
            raise _Refusal("resource_missing", f"No such rate code: '{code}'", "rate_code")
        if offer.status != "published":
            raise _Refusal("invalid_state",
                           f"Rate code '{code}' is archived and cannot be revised; publish a new code instead",
                           "rate_code")
        terms = self._validated_rate_terms(
            hourly_price_cents, minimum_hours, included_miles_per_hour, daily_mileage_cap_miles,
            excess_mile_price_cents, daily_rate_cap_cents, late_grace_minutes, late_charge_basis,
            late_flat_fee_cents, fuel_return_policy, cleaning_fee_cents)
        latest = self.config.rate_versions[f"{code}:{offer.current_version}"]
        if all(getattr(latest, field) == terms[field] for field in _RATE_TERM_FIELDS):
            raise _Refusal("invalid_parameter",
                           "The supplied terms match the latest version; nothing to revise",
                           "hourly_price_cents")
        now = self._now()
        if effective_from is None:
            effective = now
        else:
            effective = _parse_instant(effective_from, "effective_from")
            if effective < now:
                raise _Refusal("invalid_parameter",
                               f"effective_from may not precede the current instant ({self.config.current_time})",
                               "effective_from")
        if effective <= _parse_instant(latest.effective_from, "effective_from"):
            raise _Refusal("invalid_parameter",
                           f"effective_from must be later than the latest version's effective_from ({latest.effective_from})",
                           "effective_from")
        stamp = _fmt_instant(now)
        new_version = offer.current_version + 1
        data = self.config.model_dump()
        version = {
            "rate_code": code, "version": new_version, "effective_from": _fmt_instant(effective),
            "published_at": stamp, "reason_for_change": reason,
            "superseded_by_version": None, "superseded_reason": None,
            "currency": "USD", "price_unit": "per_hour",
        }
        version.update(terms)
        data["rate_versions"][f"{code}:{new_version}"] = version
        prior = data["rate_versions"][f"{code}:{offer.current_version}"]
        prior["superseded_by_version"] = new_version
        prior["superseded_reason"] = reason
        data["rate_offers"][code]["current_version"] = new_version
        data["rate_offers"][code]["updated_at"] = stamp
        self._install(data)
        payload = self._rate_offer_payload(
            self.config.rate_offers[code], self.config.rate_versions[f"{code}:{new_version}"])
        superseded = self.config.rate_versions[f"{code}:{offer.current_version}"]
        payload["superseded_version"] = {
            "version": superseded.version,
            "effective_from": superseded.effective_from,
            "effective_until": _fmt_instant(effective),
            "superseded_by_version": superseded.superseded_by_version,
            "superseded_reason": superseded.superseded_reason,
            "hourly_price_cents": superseded.hourly_price_cents,
        }
        return payload

    @tool
    @_catch_refusal
    def archive_rate_offer(self, rate_code: str, archive_reason: str) -> dict:
        """Withdraws a rate code so it cannot be quoted for new trips.

        Every version and every quote already issued from the code stay readable, and the
        code is never released for reuse. Archiving never rewrites a booking snapshot; it
        only makes the withdrawal visible through list_rate_offers and get_rate_offer.

        Args:
            rate_code: Published rate code to withdraw, e.g. 'VAN-HR'.
            archive_reason: Non-blank reason for the withdrawal, e.g. 'cargo van retired
                from the fleet'.

        Returns:
            The offer with status archived, archived_at, archive_reason and its current
            version summary; an unknown or already-archived code is refused unchanged.
        """
        code = _require_text(rate_code, "rate_code")
        reason = _require_text(archive_reason, "archive_reason")
        offer = self.config.rate_offers.get(code)
        if offer is None:
            raise _Refusal("resource_missing", f"No such rate code: '{code}'", "rate_code")
        if offer.status != "published":
            raise _Refusal("invalid_state", f"Rate code '{code}' is already archived", "rate_code")
        stamp = _fmt_instant(self._now())
        data = self.config.model_dump()
        data["rate_offers"][code]["status"] = "archived"
        data["rate_offers"][code]["archived_at"] = stamp
        data["rate_offers"][code]["archive_reason"] = reason
        data["rate_offers"][code]["updated_at"] = stamp
        self._install(data)
        offer = self.config.rate_offers[code]
        ver = self.config.rate_versions[f"{code}:{offer.current_version}"]
        return {
            "rate_code": offer.rate_code,
            "label": offer.label,
            "status": offer.status,
            "current_version": offer.current_version,
            "updated_at": offer.updated_at,
            "archived_at": offer.archived_at,
            "archive_reason": offer.archive_reason,
            "version": {
                "version": ver.version,
                "effective_from": ver.effective_from,
                "effective_until": self._rate_until(code, ver.version),
                "hourly_price_cents": ver.hourly_price_cents,
                "minimum_hours": ver.minimum_hours,
            },
        }

    # -- public tools: priced protection -----------------------------------

    @tool
    @_catch_refusal
    def list_protection_offers(
        self,
        protection_option_code: Optional[str] = None,
        pickup_at: Optional[DateTimeText] = None,
        pricing_status: Literal["priced", "unpriced", "both"] = "both",
        include_archived: bool = False,
        include_history: bool = False,
        page: int = 1,
        per_page: int = 10,
    ) -> dict:
        """Lists the priced insurance options the reservations coordinator compares.

        Read-only. One row per MemberDesk protection code, joined to RateBoard's pricing; a
        catalogue code with no priced version is listed as not_priced with null price fields
        so a gap is never filled with a guessed price. Each row shows the per-hour price in
        USD cents, deductible, coverage summary, exclusions and the governing version.

        Args:
            protection_option_code: Optional exact MemberDesk code filter, e.g.
                'PROTECT_REDUCED'.
            pickup_at: Optional pickup instant in Pacific time; selects the priced version in
                force then instead of the newest version.
            pricing_status: priced, unpriced or both; default both.
            include_archived: Also return withdrawn priced options; default false.
            include_history: Include each priced option's version history; default false.
            page: 1-based page number; default 1.
            per_page: Rows per page, 1-100; default 10.

        Returns:
            A list envelope with page, per_page, has_more and data rows carrying the code,
            label, catalogue_summary, priced flag, status, current_version, effective flag,
            version terms and optional version_history.
        """
        if protection_option_code is not None:
            _require_text(protection_option_code, "protection_option_code")
        _require_choice(pricing_status, "pricing_status", ["priced", "unpriced", "both"])
        include_archived = _require_bool(include_archived, "include_archived")
        include_history = _require_bool(include_history, "include_history")
        page_num, per = self._page_args(page, per_page)
        if pickup_at is not None:
            reference = _parse_instant(pickup_at, "pickup_at")
        else:
            reference = self._now()
        rows: List[dict] = []
        for code in sorted(self.config.protection_catalogue):
            entry = self.config.protection_catalogue[code]
            if protection_option_code is not None and code != protection_option_code:
                continue
            offer = self.config.protection_offers.get(code)
            if offer is None:
                if pricing_status == "priced":
                    continue
                rows.append({
                    "protection_option_code": code,
                    "label": entry.label,
                    "catalogue_summary": entry.catalogue_summary,
                    "priced": False,
                    "status": "not_priced",
                    "current_version": None,
                    "effective": False,
                    "archived_at": None,
                    "archive_reason": None,
                    "version": None,
                })
                continue
            if pricing_status == "unpriced":
                continue
            if not include_archived and offer.status != "published":
                continue
            if pickup_at is not None:
                ver = self._governing_protection_version(code, reference)
            else:
                ver = self.config.protection_versions.get(f"{code}:{offer.current_version}")
            row = {
                "protection_option_code": code,
                "label": entry.label,
                "catalogue_summary": entry.catalogue_summary,
                "priced": True,
                "status": offer.status,
                "current_version": offer.current_version,
                "effective": ver is not None and _parse_instant(ver.effective_from, "effective_from") <= reference,
                "archived_at": offer.archived_at,
                "archive_reason": offer.archive_reason,
                "version": self._protection_version_payload(ver) if ver is not None else None,
            }
            if include_history:
                row["version_history"] = [
                    self._protection_version_payload(self.config.protection_versions[key])
                    for key in sorted(
                        (k for k in self.config.protection_versions
                         if self.config.protection_versions[k].protection_option_code == code),
                        key=lambda k: self.config.protection_versions[k].version,
                        reverse=True,
                    )
                ]
            rows.append(row)
        return self._paginate(rows, page_num, per)

    @tool
    @_catch_refusal
    def get_protection_offer(
        self,
        protection_option_code: str,
        version: Optional[int] = None,
        pickup_at: Optional[DateTimeText] = None,
    ) -> dict:
        """Resolves one priced protection option and version, including versions a booking cites.

        Read-only. Use it to confirm the exact per-hour price, deductible and coverage stored
        in a booking's protection snapshot: a superseded version is returned unchanged with
        is_current false and the reason it was replaced, and archived options stay readable.

        Args:
            protection_option_code: Priced MemberDesk code to read, e.g. 'PROTECT_REDUCED'.
            version: Optional exact priced version to resolve.
            pickup_at: Optional pickup instant in Pacific time; resolves the governing version
                when `version` is omitted.

        Returns:
            The option with status, current_version, is_current, the resolved version's priced
            terms and version_history newest first; an unpriced code or unknown version is
            refused.
        """
        code = _require_text(protection_option_code, "protection_option_code")
        offer = self.config.protection_offers.get(code)
        if offer is None:
            if code in self.config.protection_catalogue:
                raise _Refusal("resource_missing",
                               f"Protection option '{code}' is not priced by RateBoard",
                               "protection_option_code")
            raise _Refusal("resource_missing",
                           f"Protection option '{code}' has no priced record",
                           "protection_option_code")
        if version is not None:
            wanted = _require_int(version, "version", 1)
            ver = self.config.protection_versions.get(f"{code}:{wanted}")
            if ver is None:
                raise _Refusal("resource_missing", f"Protection option '{code}' has no version {wanted}", "version")
        elif pickup_at is not None:
            reference = _parse_instant(pickup_at, "pickup_at")
            ver = self._governing_protection_version(code, reference)
            if ver is None:
                raise _Refusal("resource_missing",
                               f"Protection option '{code}' has no version in force at {_fmt_instant(reference)}",
                               "pickup_at")
        else:
            ver = self.config.protection_versions.get(f"{code}:{offer.current_version}")
            if ver is None:
                raise _Refusal("resource_missing",
                               f"Protection option '{code}' has no version {offer.current_version}",
                               "protection_option_code")
        payload = self._protection_offer_payload(offer, ver)
        payload["version_history"] = [
            self._protection_version_payload(self.config.protection_versions[key])
            for key in sorted(
                (k for k in self.config.protection_versions
                 if self.config.protection_versions[k].protection_option_code == code),
                key=lambda k: self.config.protection_versions[k].version,
                reverse=True,
            )
        ]
        return payload

    @tool
    @_catch_refusal
    def publish_protection_offer(
        self,
        protection_option_code: str,
        per_hour_price_cents: int,
        deductible_cents: int,
        coverage_summary: str,
        exclusions: List[str],
        effective_from: Optional[DateTimeText] = None,
    ) -> dict:
        """Prices a MemberDesk protection option for the first time by creating its version 1.

        The code must already exist in MemberDesk's published protection catalogue: RateBoard
        prices those codes and never mints one of its own, so an unknown code is refused as a
        missing mapping. The option becomes selectable for new quotes once published.

        Args:
            protection_option_code: MemberDesk catalogue code to price, e.g. 'PROTECT_ZERO'.
            per_hour_price_cents: USD cents charged per billable hour, greater than 0.
            deductible_cents: Member deductible in USD cents, 0 or more.
            coverage_summary: Member-readable description of what the option covers.
            exclusions: List of short member-readable strings listing what is not covered.
            effective_from: Pacific date-time from which version 1 governs quotes; defaults to
                the current instant and may not be in the past.

        Returns:
            The new priced option with status published, current_version 1 and the version
            terms; an unknown catalogue code or an already-priced code is refused unchanged.
        """
        code = _require_text(protection_option_code, "protection_option_code")
        terms = self._validated_protection_terms(
            per_hour_price_cents, deductible_cents, coverage_summary, exclusions)
        if code not in self.config.protection_catalogue:
            raise _Refusal("resource_missing",
                           f"No MemberDesk protection option carries code '{code}'; "
                           "RateBoard cannot mint a protection code",
                           "protection_option_code")
        if code in self.config.protection_offers:
            raise _Refusal("resource_already_exists",
                           f"Protection option '{code}' already has a priced record; use "
                           "revise_protection_offer instead",
                           "protection_option_code")
        now = self._now()
        if effective_from is None:
            effective = now
        else:
            effective = _parse_instant(effective_from, "effective_from")
            if effective < now:
                raise _Refusal("invalid_parameter",
                               f"effective_from may not precede the current instant ({self.config.current_time})",
                               "effective_from")
        stamp = _fmt_instant(now)
        label = self.config.protection_catalogue[code].label
        data = self.config.model_dump()
        data["protection_offers"][code] = {
            "protection_option_code": code, "label": label, "status": "published",
            "current_version": 1, "created_at": stamp, "updated_at": stamp,
            "archived_at": None, "archive_reason": None,
        }
        version = {
            "protection_option_code": code, "version": 1,
            "effective_from": _fmt_instant(effective), "published_at": stamp,
            "reason_for_change": None, "superseded_by_version": None,
            "superseded_reason": None, "currency": "USD", "price_unit": "per_hour",
        }
        version.update(terms)
        data["protection_versions"][f"{code}:1"] = version
        self._install(data)
        return self._protection_offer_payload(
            self.config.protection_offers[code], self.config.protection_versions[f"{code}:1"])

    @tool
    @_catch_refusal
    def revise_protection_offer(
        self,
        protection_option_code: str,
        reason_for_change: str,
        per_hour_price_cents: int,
        deductible_cents: int,
        coverage_summary: str,
        exclusions: List[str],
        effective_from: Optional[DateTimeText] = None,
    ) -> dict:
        """Publishes a new priced version of a protection option, superseding the prior one.

        Use it for a re-price or a corrected deductible, coverage summary or exclusions;
        restate the complete priced term set, because each version is self-contained and the
        prior one is never edited. It also restores a previously archived option to
        published. The prior version stays readable with the supplied reason.

        Args:
            protection_option_code: Existing priced MemberDesk code, e.g. 'PROTECT_STANDARD'.
            reason_for_change: Non-blank reason copied into the prior version's
                superseded_reason, e.g. 'deductible keyed as 1000.00 instead of 100.00'.
            per_hour_price_cents: USD cents charged per billable hour, greater than 0.
            deductible_cents: Member deductible in USD cents, 0 or more.
            coverage_summary: Member-readable coverage description for the new version.
            exclusions: List of short member-readable strings listing what is not covered.
            effective_from: Pacific date-time from which the new version governs quotes;
                defaults to the current instant, may not be in the past or at or before the
                latest version's effective_from.

        Returns:
            The option with the new current_version, its priced version terms and the
            superseded version summary; an unpriced code, unchanged terms or a non-increasing
            effective date is refused with nothing changed.
        """
        code = _require_text(protection_option_code, "protection_option_code")
        reason = _require_text(reason_for_change, "reason_for_change")
        terms = self._validated_protection_terms(
            per_hour_price_cents, deductible_cents, coverage_summary, exclusions)
        offer = self.config.protection_offers.get(code)
        if offer is None:
            raise _Refusal("resource_missing",
                           f"Protection option '{code}' has no priced record",
                           "protection_option_code")
        latest = self.config.protection_versions[f"{code}:{offer.current_version}"]
        if all(getattr(latest, field) == terms[field] for field in _PROTECTION_TERM_FIELDS):
            raise _Refusal("invalid_parameter",
                           "The supplied priced terms match the latest version; nothing to revise",
                           "deductible_cents")
        now = self._now()
        if effective_from is None:
            effective = now
        else:
            effective = _parse_instant(effective_from, "effective_from")
            if effective < now:
                raise _Refusal("invalid_parameter",
                               f"effective_from may not precede the current instant ({self.config.current_time})",
                               "effective_from")
        if effective <= _parse_instant(latest.effective_from, "effective_from"):
            raise _Refusal("invalid_parameter",
                           f"effective_from must be later than the latest version's effective_from ({latest.effective_from})",
                           "effective_from")
        stamp = _fmt_instant(now)
        new_version = offer.current_version + 1
        data = self.config.model_dump()
        version = {
            "protection_option_code": code, "version": new_version,
            "effective_from": _fmt_instant(effective), "published_at": stamp,
            "reason_for_change": reason, "superseded_by_version": None,
            "superseded_reason": None, "currency": "USD", "price_unit": "per_hour",
        }
        version.update(terms)
        data["protection_versions"][f"{code}:{new_version}"] = version
        prior = data["protection_versions"][f"{code}:{offer.current_version}"]
        prior["superseded_by_version"] = new_version
        prior["superseded_reason"] = reason
        record = data["protection_offers"][code]
        record["current_version"] = new_version
        record["updated_at"] = stamp
        record["status"] = "published"
        record["archived_at"] = None
        record["archive_reason"] = None
        self._install(data)
        payload = self._protection_offer_payload(
            self.config.protection_offers[code], self.config.protection_versions[f"{code}:{new_version}"])
        superseded = self.config.protection_versions[f"{code}:{offer.current_version}"]
        payload["superseded_version"] = {
            "version": superseded.version,
            "per_hour_price_cents": superseded.per_hour_price_cents,
            "deductible_cents": superseded.deductible_cents,
            "effective_from": superseded.effective_from,
            "effective_until": _fmt_instant(effective),
            "superseded_by_version": superseded.superseded_by_version,
            "superseded_reason": superseded.superseded_reason,
        }
        return payload

    @tool
    @_catch_refusal
    def archive_protection_offer(self, protection_option_code: str, archive_reason: str) -> dict:
        """Withdraws a priced protection option so no new quote can select it.

        Every priced version and every quote already issued from the option stay readable and
        are flagged stale on read; nothing already stored downstream is repriced. A later
        revise_protection_offer restores the option to published.

        Args:
            protection_option_code: Published priced code to withdraw, e.g. 'PROTECT_ZERO'.
            archive_reason: Non-blank reason for the withdrawal, e.g. 'carrier withdrew the
                zero-deductible product'.

        Returns:
            The option with status archived, archived_at, archive_reason and its current priced
            version summary; an unpriced or already-archived option is refused unchanged.
        """
        code = _require_text(protection_option_code, "protection_option_code")
        reason = _require_text(archive_reason, "archive_reason")
        offer = self.config.protection_offers.get(code)
        if offer is None:
            raise _Refusal("resource_missing",
                           f"Protection option '{code}' has no priced record",
                           "protection_option_code")
        if offer.status != "published":
            raise _Refusal("invalid_state",
                           f"Protection option '{code}' is already archived",
                           "protection_option_code")
        stamp = _fmt_instant(self._now())
        data = self.config.model_dump()
        data["protection_offers"][code]["status"] = "archived"
        data["protection_offers"][code]["archived_at"] = stamp
        data["protection_offers"][code]["archive_reason"] = reason
        data["protection_offers"][code]["updated_at"] = stamp
        self._install(data)
        offer = self.config.protection_offers[code]
        ver = self.config.protection_versions[f"{code}:{offer.current_version}"]
        return {
            "protection_option_code": offer.protection_option_code,
            "label": offer.label,
            "status": offer.status,
            "current_version": offer.current_version,
            "updated_at": offer.updated_at,
            "archived_at": offer.archived_at,
            "archive_reason": offer.archive_reason,
            "version": {
                "version": ver.version,
                "per_hour_price_cents": ver.per_hour_price_cents,
                "deductible_cents": ver.deductible_cents,
                "effective_from": ver.effective_from,
                "effective_until": self._protection_until(code, ver.version),
            },
        }

    # -- public tools: estimates -------------------------------------------

    def _quote_payload(self, quote: OfferQuote) -> dict:
        payload = quote.model_dump()
        rate_ver = self.config.rate_versions.get(f"{quote.rate_code}:{quote.rate_version}")
        prot_ver = self.config.protection_versions.get(
            f"{quote.protection_option_code}:{quote.protection_version}")
        payload["rate_terms"] = self._rate_terms(rate_ver) if rate_ver is not None else None
        payload["protection_terms"] = self._protection_terms(prot_ver) if prot_ver is not None else None
        payload["binding"] = False
        return payload

    def _stale_reasons(self, quote: OfferQuote) -> List[str]:
        reasons: List[str] = []
        rate_ver = self.config.rate_versions.get(f"{quote.rate_code}:{quote.rate_version}")
        if rate_ver is not None and rate_ver.superseded_by_version is not None:
            reasons.append("rate_version_superseded")
        rate_offer = self.config.rate_offers.get(quote.rate_code)
        if rate_offer is not None and rate_offer.status == "archived":
            reasons.append("rate_offer_archived")
        prot_ver = self.config.protection_versions.get(
            f"{quote.protection_option_code}:{quote.protection_version}")
        if prot_ver is not None and prot_ver.superseded_by_version is not None:
            reasons.append("protection_version_superseded")
        prot_offer = self.config.protection_offers.get(quote.protection_option_code)
        if prot_offer is not None and prot_offer.status == "archived":
            reasons.append("protection_offer_archived")
        return reasons

    def _next_quote_reference(self, data: dict) -> str:
        seq = int(data.get("quote_seq", 0))
        taken = set(data.get("quotes") or {})
        while True:
            seq += 1
            candidate = f"QT-{seq:04d}"
            if candidate not in taken:
                data["quote_seq"] = seq
                return candidate

    @tool
    @_catch_refusal
    def quote_trip(
        self,
        rate_code: str,
        protection_option_code: str,
        pickup_at: DateTimeText,
        estimated_hours: int,
        estimated_miles: int,
        rate_version: Optional[int] = None,
        protection_version: Optional[int] = None,
        supersedes_quote_reference: Optional[str] = None,
    ) -> dict:
        """Records a non-binding USD estimate for a trip and returns the terms to copy onward.

        It resolves the rate and protection versions governing the pickup (a future-dated
        revision never governs an earlier pickup), computes the amounts in integer cents and
        records the estimate under a QT-nnnn reference. It never reserves, holds, expires or
        checks availability, and it does not price fuel or cleaning conditions into the total.

        Args:
            rate_code: Published rate code chosen from list_rate_offers, e.g. 'ECO-HR'.
            protection_option_code: Published priced code from list_protection_offers.
            pickup_at: Requested pickup instant in Pacific time, e.g.
                '2026-07-25T10:00:00-07:00'; may not be earlier than the current instant.
            estimated_hours: Estimated rental hours, at least 1.
            estimated_miles: Estimated trip miles, 0 or more.
            rate_version: Optional pin of a rate version, refused unless it governs pickup_at.
            protection_version: Optional pin of a priced version, refused unless it governs
                pickup_at.
            supersedes_quote_reference: Optional earlier quote this estimate replaces; that
                quote is marked superseded once and keeps its original figures.

        Returns:
            The quote with quote_reference, cited rate and protection versions, billable
            hours, subtotals, estimated_total_cents, rate_terms and protection_terms and
            binding false; archived or unpriced selections and past pickups are refused.
        """
        code = _require_text(rate_code, "rate_code")
        prot_code = _require_text(protection_option_code, "protection_option_code")
        pickup = _parse_instant(pickup_at, "pickup_at")
        hours = _require_int(estimated_hours, "estimated_hours", 1)
        miles = _require_int(estimated_miles, "estimated_miles", 0)
        pinned_rate = _optional_int(rate_version, "rate_version", 1)
        pinned_prot = _optional_int(protection_version, "protection_version", 1)
        if supersedes_quote_reference is not None:
            _require_text(supersedes_quote_reference, "supersedes_quote_reference")
        now = self._now()
        if pickup < now:
            raise _Refusal("invalid_parameter",
                           f"pickup_at may not precede the current instant ({self.config.current_time})",
                           "pickup_at")
        offer = self.config.rate_offers.get(code)
        if offer is None:
            raise _Refusal("resource_missing", f"No such rate code: '{code}'", "rate_code")
        if offer.status != "published":
            raise _Refusal("invalid_state",
                           f"Rate code '{code}' is archived and cannot be quoted for a new trip",
                           "rate_code")
        prot_offer = self.config.protection_offers.get(prot_code)
        if prot_offer is None:
            raise _Refusal("resource_missing",
                           f"Protection option '{prot_code}' is not priced by RateBoard and cannot be quoted",
                           "protection_option_code")
        if prot_offer.status != "published":
            raise _Refusal("invalid_state",
                           f"Protection option '{prot_code}' is archived and cannot be quoted for a new trip",
                           "protection_option_code")
        rate_ver = self._governing_rate_version(code, pickup)
        if rate_ver is None:
            raise _Refusal("invalid_state",
                           f"Rate code '{code}' has no version in force at {_fmt_instant(pickup)}",
                           "pickup_at")
        if pinned_rate is not None and pinned_rate != rate_ver.version:
            raise _Refusal("invalid_parameter",
                           f"rate_version {pinned_rate} is not in force at {_fmt_instant(pickup)}; "
                           f"version {rate_ver.version} governs that pickup",
                           "rate_version")
        prot_ver = self._governing_protection_version(prot_code, pickup)
        if prot_ver is None:
            raise _Refusal("invalid_state",
                           f"Protection option '{prot_code}' has no version in force at {_fmt_instant(pickup)}",
                           "pickup_at")
        if pinned_prot is not None and pinned_prot != prot_ver.version:
            raise _Refusal("invalid_parameter",
                           f"protection_version {pinned_prot} is not in force at {_fmt_instant(pickup)}; "
                           f"version {prot_ver.version} governs that pickup",
                           "protection_version")
        supersedes = None
        if supersedes_quote_reference is not None:
            prior = self.config.quotes.get(supersedes_quote_reference)
            if prior is None:
                raise _Refusal("resource_missing",
                               f"No such quote: '{supersedes_quote_reference}'",
                               "supersedes_quote_reference")
            if prior.superseded_by_quote_reference is not None:
                raise _Refusal("invalid_state",
                               f"Quote '{supersedes_quote_reference}' is already superseded by "
                               f"'{prior.superseded_by_quote_reference}' and may be replaced only once",
                               "supersedes_quote_reference")
            supersedes = prior.quote_reference
        billable = max(hours, rate_ver.minimum_hours)
        rental_days = (billable + 23) // 24
        included = min(rate_ver.included_miles_per_hour * billable,
                       rate_ver.daily_mileage_cap_miles * rental_days)
        excess_miles = max(0, miles - included)
        hourly_subtotal = rate_ver.hourly_price_cents * billable
        excess_charge = excess_miles * rate_ver.excess_mile_price_cents
        time_mileage = hourly_subtotal + excess_charge
        if rate_ver.daily_rate_cap_cents is not None:
            capped = rate_ver.daily_rate_cap_cents * rental_days
            if capped < time_mileage:
                time_mileage = capped
        protection_subtotal = prot_ver.per_hour_price_cents * billable
        total = time_mileage + protection_subtotal
        stamp = _fmt_instant(now)
        data = self.config.model_dump()
        reference = self._next_quote_reference(data)
        data["quotes"][reference] = {
            "quote_reference": reference,
            "rate_code": code,
            "rate_version": rate_ver.version,
            "protection_option_code": prot_code,
            "protection_version": prot_ver.version,
            "pickup_at": _fmt_instant(pickup),
            "estimated_hours": hours,
            "estimated_miles": miles,
            "billable_hours": billable,
            "hourly_subtotal_cents": hourly_subtotal,
            "included_mileage_miles": included,
            "estimated_excess_miles": excess_miles,
            "estimated_excess_mile_charge_cents": excess_charge,
            "protection_subtotal_cents": protection_subtotal,
            "time_mileage_total_cents": time_mileage,
            "estimated_total_cents": total,
            "currency": "USD",
            "quoted_at": stamp,
            "superseded_by_quote_reference": None,
        }
        if supersedes is not None:
            data["quotes"][supersedes]["superseded_by_quote_reference"] = reference
        self._install(data)
        return self._quote_payload(self.config.quotes[reference])

    @tool
    @_catch_refusal
    def get_quote(self, quote_reference: str) -> dict:
        """Reads one recorded estimate exactly as issued, with read-time staleness.

        Read-only. Use it to re-check the figures mapped into a booking request, and to see a
        replaced estimate alongside its replacement. Staleness is computed on read and never
        rewrites the stored amounts, cited versions or reference.

        Args:
            quote_reference: Reference returned by quote_trip, e.g. 'QT-0001'.

        Returns:
            The stored quote with its cited rate and protection versions, subtotals,
            estimated_total_cents, rate_terms, protection_terms, binding false, plus is_stale
            and stale_reasons; an unknown reference is refused.
        """
        reference = _require_text(quote_reference, "quote_reference")
        quote = self.config.quotes.get(reference)
        if quote is None:
            raise _Refusal("resource_missing", f"No such quote: '{reference}'", "quote_reference")
        payload = self._quote_payload(quote)
        reasons = self._stale_reasons(quote)
        payload["is_stale"] = bool(reasons)
        payload["stale_reasons"] = reasons
        return payload

    @tool
    @_catch_refusal
    def list_quotes(
        self,
        rate_code: Optional[str] = None,
        protection_option_code: Optional[str] = None,
        quoted_after: Optional[DateTimeText] = None,
        quoted_before: Optional[DateTimeText] = None,
        include_superseded: bool = True,
        page: int = 1,
        per_page: int = 10,
    ) -> dict:
        """Lists recent estimates newest first, including ones already superseded.

        Read-only. Use it to find a quote reference issued earlier and confirm what terms were
        published before the reservations coordinator mapped them into a booking request.

        Args:
            rate_code: Optional exact rate code filter, e.g. 'ECO-HR'.
            protection_option_code: Optional exact protection code filter.
            quoted_after: Optional inclusive lower bound on quoted_at in Pacific time.
            quoted_before: Optional inclusive upper bound on quoted_at in Pacific time.
            include_superseded: When false, hide quotes replaced by a newer estimate; default true.
            page: 1-based page number; default 1.
            per_page: Rows per page, 1-100; default 10.

        Returns:
            A list envelope with page, per_page, has_more and data rows of quote reference,
            cited codes and versions, pickup_at, estimated hours and miles,
            estimated_total_cents, quoted_at, supersession and read-time is_stale.
        """
        if rate_code is not None:
            _require_text(rate_code, "rate_code")
        if protection_option_code is not None:
            _require_text(protection_option_code, "protection_option_code")
        include_superseded = _require_bool(include_superseded, "include_superseded")
        page_num, per = self._page_args(page, per_page)
        lower = _parse_instant(quoted_after, "quoted_after") if quoted_after is not None else None
        upper = _parse_instant(quoted_before, "quoted_before") if quoted_before is not None else None
        if lower is not None and upper is not None and lower > upper:
            raise _Refusal("invalid_parameter",
                           "quoted_after must not be later than quoted_before",
                           "quoted_before")
        rows: List[dict] = []
        for reference in self.config.quotes:
            quote = self.config.quotes[reference]
            if rate_code is not None and quote.rate_code != rate_code:
                continue
            if protection_option_code is not None and quote.protection_option_code != protection_option_code:
                continue
            stamp = _parse_instant(quote.quoted_at, "quoted_at")
            if lower is not None and stamp < lower:
                continue
            if upper is not None and stamp > upper:
                continue
            if not include_superseded and quote.superseded_by_quote_reference is not None:
                continue
            rows.append({
                "quote_reference": quote.quote_reference,
                "rate_code": quote.rate_code,
                "rate_version": quote.rate_version,
                "protection_option_code": quote.protection_option_code,
                "protection_version": quote.protection_version,
                "pickup_at": quote.pickup_at,
                "estimated_hours": quote.estimated_hours,
                "estimated_miles": quote.estimated_miles,
                "estimated_total_cents": quote.estimated_total_cents,
                "currency": quote.currency,
                "quoted_at": quote.quoted_at,
                "superseded_by_quote_reference": quote.superseded_by_quote_reference,
                "is_stale": bool(self._stale_reasons(quote)),
            })
        rows.sort(key=lambda row: (row["quoted_at"], row["quote_reference"]), reverse=True)
        return self._paginate(rows, page_num, per)


DATABASE_SCHEMA = [
    RateOfferVersion,
    RateOffer,
    ProtectionCatalogueEntry,
    ProtectionOfferVersion,
    ProtectionOffer,
    OfferQuote,
    RateBoardState,
]

TOOL_CLASS = RateBoard
