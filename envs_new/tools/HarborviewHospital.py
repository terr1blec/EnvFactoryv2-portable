"""HarborviewHospital — hospital-side linen-exchange console.

NorthshoreLinenExchange setting, 2026 NSL-2026 summer linen-exchange programme.
The signed-in operator is the hospital linen-services coordinator for
Harborview Regional Medical Center (SITE-HARB-01), Duluth, Minnesota.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SITE_ID = "SITE-HARB-01"
SITE_NAME = "Harborview Regional Medical Center"
PLANT_ID = "PLANT-NSL-01"
PLANT_NAME = "Northshore Textile Services Plant"
CARRIER_ID = "CARRIER-TPLC-01"
CARRIER_NAME = "Twin Ports Linen Courier"
TIME_ZONE = "America/Chicago"
SEASON_START = "2026-06-01"
SEASON_END = "2026-09-30"

LINEN_CATEGORIES = ("BED_LINEN", "TERRY", "PATIENT_GOWNS", "SCRUBS", "TABLE_LINEN")
EXCHANGE_STATUSES = ("REQUESTED", "CANCELLED")
EXCHANGE_LOCAL_STATES = ("DRAFT", "SENT")
LEGS = ("SOILED_TO_PLANT", "CLEAN_TO_SITE")
CONDITIONS = ("OK", "DAMAGED", "SHORT", "OVER", "EXCEPTION")
CONFIRMATION_STATUSES = ("DELIVERED", "EXCEPTION")
ACCEPTANCE_OUTCOMES = ("ACCEPTED", "ACCEPTED_WITH_EXCEPTION", "REJECTED")
EFFECTIVE_STATUSES = ("ACTIVE", "SUPERSEDED", "VOIDED")

LocationType = Literal["SITE", "PLANT"]
LinenCategory = Literal["BED_LINEN", "TERRY", "PATIENT_GOWNS", "SCRUBS", "TABLE_LINEN"]
ExchangeStatus = Literal["REQUESTED", "CANCELLED"]
ExchangeLocalState = Literal["DRAFT", "SENT"]
LegType = Literal["SOILED_TO_PLANT", "CLEAN_TO_SITE"]
ConditionType = Literal["OK", "DAMAGED", "SHORT", "OVER", "EXCEPTION"]
ConfirmationStatus = Literal["DELIVERED", "EXCEPTION"]
AcceptanceOutcome = Literal["ACCEPTED", "ACCEPTED_WITH_EXCEPTION", "REJECTED"]
ConflictReason = Literal[
    "CITED_EXCHANGE_VERSION_SUPERSEDED", "CITED_EXCHANGE_CANCELLED"
]

AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/reference_locations",
        "/carrier_references",
        "/exchange_requests",
        "/delivery_confirmations",
        "/receipt_acceptances",
    ],
    "advance": [],
    "protected": [
        "/exchange_requests/*/exchange_id",
        "/exchange_requests/*/version",
        "/exchange_requests/*/supersedes_version",
        "/delivery_confirmations/*/confirmation_id",
        "/delivery_confirmations/*/version",
        "/receipt_acceptances/*/acceptance_id",
    ],
    # Exchange and confirmation rows are composite-keyed (id:version), so they are
    # not single-key collections; only local acceptances allocate numeric IDs.
    "collections": {
        "/receipt_acceptances": {
            "key": "acceptance_id",
            "counter": "/acceptance_seq",
            "counter_prefix": "ACC-HARB-2026-",
            "counter_offset": 0,
        },
    },
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_ISO_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[Tt](\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))?"
    r"(Z|z|[+-]\d{2}:\d{2})$"
)
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_CST = timezone(timedelta(hours=-5))  # America/Chicago CDT in the 2026 summer season


class _Refusal(Exception):
    """Internal refusal carrier; converted into the shared error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _parse_instant(value: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal(
            "INVALID_TIMESTAMP",
            "Expected an ISO 8601 UTC timestamp string.",
            "timestamp",
        )
    m = _ISO_RE.match(value.strip())
    if not m:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"'{value}' is not an ISO 8601 timestamp with a UTC offset.",
            "timestamp",
        )
    year, month, day, hour, minute, second = (int(m.group(i)) for i in range(1, 7))
    frac = m.group(7) or ""
    micro = int(frac.ljust(6, "0")) if frac else 0
    offset_text = m.group(8)
    if offset_text in ("Z", "z"):
        tz = timezone.utc
    else:
        sign = 1 if offset_text[0] == "+" else -1
        tz = timezone(
            sign * timedelta(hours=int(offset_text[1:3]), minutes=int(offset_text[4:6]))
        )
    try:
        return datetime(year, month, day, hour, minute, second, micro, tzinfo=tz)
    except ValueError:
        raise _Refusal(
            "INVALID_TIMESTAMP", f"'{value}' is not a valid calendar instant.", "timestamp"
        )


def _fmt_instant(dt: datetime) -> str:
    dt = dt.astimezone(timezone.utc)
    if dt.microsecond:
        text = dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond:06d}".rstrip("0")
    else:
        text = dt.strftime("%Y-%m-%dT%H:%M:%S")
    return text + "Z"


def _parse_date(value: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value.strip()):
        raise _Refusal(
            "INVALID_DATE", f"'{value}' is not a YYYY-MM-DD calendar date.", "service_date"
        )
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _Refusal(
            "INVALID_DATE", f"'{value}' is not a valid calendar date.", "service_date"
        )


def _local_date_of(dt: datetime) -> date:
    return dt.astimezone(_CST).date()


def _now(state_model) -> datetime:
    return _parse_instant(state_model.current_time)


def _decimal(value, field: str, minimum: Optional[str] = "0") -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise _Refusal(
            "INVALID_NUMBER", f"{field} must be a decimal number.", field
        )
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise _Refusal("INVALID_NUMBER", f"{field} must be finite.", field)
    try:
        d = Decimal(str(value))
    except Exception:
        raise _Refusal("INVALID_NUMBER", f"{field} must be a decimal number.", field)
    if not d.is_finite():
        raise _Refusal("INVALID_NUMBER", f"{field} must be finite.", field)
    if minimum is not None and d < Decimal(minimum):
        raise _Refusal(
            "INVALID_NUMBER", f"{field} must be >= {minimum}.", field
        )
    return d


def _require_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_TYPE", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_VALUE", f"{field} must be >= {minimum}.", field)
    return value


def _require_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_TYPE", f"{field} must be a string.", field)
    if not value.strip():
        raise _Refusal("INVALID_VALUE", f"{field} must be non-empty.", field)
    return value


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------


class ReferenceLocation(BaseModel):
    location_id: str = Field(
        description="SITE-HARB-01 or PLANT-NSL-01.",
        pattern=r"^(SITE-HARB-01|PLANT-NSL-01)$",
    )
    location_name: str = Field(
        description="Harborview Regional Medical Center or Northshore Textile Services Plant."
    )
    location_type: LocationType = Field(description="SITE or PLANT.")
    time_zone: str = Field(default=TIME_ZONE, description="America/Chicago.")


class CarrierReference(BaseModel):
    carrier_id: str = Field(
        default=CARRIER_ID, description="CARRIER-TPLC-01.", pattern=r"^CARRIER-TPLC-01$"
    )
    carrier_name: str = Field(
        default=CARRIER_NAME, description="Twin Ports Linen Courier."
    )


class ExchangeRequestVersion(BaseModel):
    exchange_id: str = Field(
        description="Business ID for the exchange; never changed by a later version."
    )
    version: int = Field(ge=1, description="Version number >=1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately previous version, or null on v1."
    )
    site_id: str = Field(
        default=SITE_ID, description="Fixed SITE-HARB-01.", pattern=r"^SITE-HARB-01$"
    )
    site_name: str = Field(
        default=SITE_NAME, description="Fixed Harborview Regional Medical Center."
    )
    service_date: str = Field(
        description="Local service date YYYY-MM-DD in America/Chicago."
    )
    pickup_window_start: str = Field(description="ISO 8601 UTC pickup-window start.")
    pickup_window_end: str = Field(description="ISO 8601 UTC pickup-window end.")
    soiled_cart_count: int = Field(ge=0, description="Integer soiled cart count >=0.")
    soiled_estimated_weight_lb: float = Field(
        ge=0, description="Estimated decimal pounds >=0; stored without rounding."
    )
    linen_categories: List[LinenCategory] = Field(
        description="Non-empty duplicate-free subset of the shared linen categories."
    )
    clean_cart_count_requested: int = Field(
        ge=0, description="Requested clean cart count >=0."
    )
    status: ExchangeStatus = Field(description="REQUESTED or CANCELLED.")
    requested_at: str = Field(description="ISO 8601 UTC recorded request time.")
    local_state: ExchangeLocalState = Field(
        default="DRAFT", description="DRAFT or SENT; drafts are never on the wire."
    )

    @field_validator("linen_categories")
    @classmethod
    def _check_categories(cls, value: List[str]) -> List[str]:
        if not value:
            raise ValueError("linen_categories must be non-empty.")
        if len(set(value)) != len(value):
            raise ValueError("linen_categories must not contain duplicates.")
        return value


class DeliveryConfirmation(BaseModel):
    confirmation_id: str = Field(
        description="Courier business ID for the delivery confirmation."
    )
    version: int = Field(ge=1, description="Version number >=1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately previous version, or null on v1."
    )
    movement_id: str = Field(description="Opaque courier movement reference.")
    movement_version: int = Field(ge=1, description="Opaque movement version >=1.")
    exchange_id: str = Field(description="Hospital exchange business ID cited.")
    exchange_version: int = Field(ge=1, description="Sent hospital exchange version cited.")
    leg: LegType = Field(description="SOILED_TO_PLANT or CLEAN_TO_SITE.")
    service_date: str = Field(description="Valid local date YYYY-MM-DD.")
    pickup_site_id: str = Field(description="Pickup location ID.")
    pickup_site_name: str = Field(description="Pickup location name.")
    delivery_site_id: str = Field(description="Delivery location ID.")
    delivery_site_name: str = Field(description="Delivery location name.")
    cart_count: int = Field(ge=0, description="Integer cart count >=0.")
    pickup_event_time: str = Field(description="ISO 8601 UTC pickup event instant.")
    pickup_weight_lb: float = Field(ge=0, description="Courier-recorded decimal pounds >=0.")
    delivery_event_time: str = Field(description="ISO 8601 UTC delivery event instant.")
    delivery_weight_lb: float = Field(
        ge=0, description="Courier-recorded decimal pounds >=0."
    )
    signed_by: str = Field(description="Printed name of the custody signatory.")
    condition: ConditionType = Field(description="OK, DAMAGED, SHORT, OVER or EXCEPTION.")
    status: ConfirmationStatus = Field(description="DELIVERED or EXCEPTION.")
    recorded_at: str = Field(description="ISO 8601 UTC courier recording time.")
    source_carrier_id: str = Field(
        default=CARRIER_ID, description="Local provenance; not part of the wire."
    )
    reference_conflict: bool = Field(
        default=False,
        description="Set at import when the cited exchange version is not current or is CANCELLED.",
    )
    reference_conflict_reason: Optional[ConflictReason] = Field(
        default=None, description="Local only; null when there is no conflict."
    )


class CleanLinenReceiptAcceptance(BaseModel):
    acceptance_id: str = Field(description="Local acceptance identifier.")
    confirmation_id: str = Field(description="Courier confirmation business ID.")
    confirmation_version: int = Field(ge=1, description="Exact confirmation version.")
    exchange_id: str = Field(description="Exchange business ID cited by that confirmation.")
    exchange_version: int = Field(ge=1, description="Exchange version cited.")
    service_date: str = Field(description="Local service date copied from the confirmation.")
    accepted_at: str = Field(description="ISO 8601 UTC acceptance time.")
    accepted_by: str = Field(description="Printed name of the hospital coordinator.")
    outcome: AcceptanceOutcome = Field(
        description="ACCEPTED, ACCEPTED_WITH_EXCEPTION or REJECTED."
    )
    accepted_cart_count: int = Field(ge=0, description="Integer cart count accepted >=0.")
    accepted_weight_lb: float = Field(ge=0, description="Decimal pounds accepted >=0.")
    cart_count_variance: int = Field(
        description="accepted_cart_count minus the cited clean_cart_count_requested."
    )
    exception_reason: Optional[str] = Field(
        default=None,
        description="Reason for exception or rejection; null on full acceptance.",
    )
    voided_at: Optional[str] = Field(default=None, description="Void instant, or null.")
    void_reason: Optional[str] = Field(default=None, description="Void reason, or null.")


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-06-15T13:00:00+00:00",
        description="Shared ISO 8601 clock; tools read now from here.",
    )
    acceptance_seq: int = Field(
        default=0, ge=0, description="Numeric counter for local acceptance IDs."
    )
    reference_locations: Dict[str, ReferenceLocation] = Field(
        default_factory=dict, description="Read-only shared site and plant mappings."
    )
    carrier_references: Dict[str, CarrierReference] = Field(
        default_factory=dict, description="Read-only courier identity reference."
    )
    exchange_requests: Dict[str, ExchangeRequestVersion] = Field(
        default_factory=dict,
        description="Held exchange-request versions keyed by 'exchange_id:version'.",
    )
    delivery_confirmations: Dict[str, DeliveryConfirmation] = Field(
        default_factory=dict,
        description="Held courier delivery confirmations keyed by 'confirmation_id:version'.",
    )
    receipt_acceptances: Dict[str, CleanLinenReceiptAcceptance] = Field(
        default_factory=dict, description="Local receipt acceptances keyed by acceptance_id."
    )


DATABASE_SCHEMA = [
    ReferenceLocation,
    CarrierReference,
    ExchangeRequestVersion,
    DeliveryConfirmation,
    CleanLinenReceiptAcceptance,
    MainModel,
]


# ---------------------------------------------------------------------------
# Authoring validation hook
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Pure domain-invariant check for Seed/Advance authoring.

    Raises ValueError for invalid version chains, broken site identity, or a
    confirmation/acceptance citing a reference the environment does not hold.
    """
    locations = after.get("reference_locations") or {}
    for loc_id, loc in locations.items():
        if loc.get("location_id") != loc_id:
            raise ValueError(
                f"reference_locations[{loc_id}].location_id must be '{loc_id}', "
                f"got '{loc.get('location_id')}'."
            )
    if SITE_ID in locations:
        if locations[SITE_ID].get("location_name") != SITE_NAME:
            raise ValueError(
                f"reference_locations[{SITE_ID}].location_name must be "
                f"'{SITE_NAME}', got '{locations[SITE_ID].get('location_name')}'."
            )
    if PLANT_ID in locations:
        if locations[PLANT_ID].get("location_name") != PLANT_NAME:
            raise ValueError(
                f"reference_locations[{PLANT_ID}].location_name must be "
                f"'{PLANT_NAME}', got '{locations[PLANT_ID].get('location_name')}'."
            )

    exchanges = after.get("exchange_requests") or {}
    by_exchange: Dict[str, Dict[int, dict]] = {}
    for key, row in exchanges.items():
        if key != f"{row.get('exchange_id')}:{row.get('version')}":
            raise ValueError(
                f"exchange_requests[{key}] must be keyed by "
                f"'exchange_id:version', got key for "
                f"{row.get('exchange_id')} v{row.get('version')}."
            )
        if row.get("site_id") != SITE_ID:
            raise ValueError(
                f"exchange_requests[{key}].site_id must be '{SITE_ID}', "
                f"got '{row.get('site_id')}'."
            )
        if row.get("site_name") != SITE_NAME:
            raise ValueError(
                f"exchange_requests[{key}].site_name must be '{SITE_NAME}', "
                f"got '{row.get('site_name')}'."
            )
        version = row.get("version")
        expected = None if version == 1 else version - 1
        if row.get("supersedes_version") != expected:
            raise ValueError(
                f"exchange_requests[{key}].supersedes_version must be "
                f"{expected} for version {version}, got "
                f"{row.get('supersedes_version')}."
            )
        by_exchange.setdefault(row.get("exchange_id"), {})[version] = row

    for exchange_id, versions in by_exchange.items():
        sent = sorted(v for v, r in versions.items() if r.get("local_state") == "SENT")
        for version in sent:
            if version > 1 and (version - 1) not in sent:
                raise ValueError(
                    f"exchange_requests[{exchange_id}:{version}] is SENT but the "
                    f"previous sent version {version - 1} of '{exchange_id}' is missing."
                )
        drafts = sorted(v for v, r in versions.items() if r.get("local_state") == "DRAFT")
        if len(drafts) > 1:
            raise ValueError(
                f"exchange_requests['{exchange_id}'] has more than one open draft "
                f"({drafts}); exactly one draft may be open."
            )
        if drafts:
            expected = (max(sent) + 1) if sent else 1
            if drafts[0] != expected:
                raise ValueError(
                    f"exchange_requests[{exchange_id}:{drafts[0]}] draft version must "
                    f"be {expected} (the next version after the highest sent version)."
                )

    confirmations = after.get("delivery_confirmations") or {}
    for key, row in confirmations.items():
        if key != f"{row.get('confirmation_id')}:{row.get('version')}":
            raise ValueError(
                f"delivery_confirmations[{key}] must be keyed by "
                f"'confirmation_id:version', got key for "
                f"{row.get('confirmation_id')} v{row.get('version')}."
            )
        version = row.get("version")
        expected = None if version == 1 else version - 1
        if row.get("supersedes_version") != expected:
            raise ValueError(
                f"delivery_confirmations[{key}].supersedes_version must be "
                f"{expected} for version {version}, got "
                f"{row.get('supersedes_version')}."
            )
        if row.get("source_carrier_id") != CARRIER_ID:
            raise ValueError(
                f"delivery_confirmations[{key}].source_carrier_id must be "
                f"'{CARRIER_ID}', got '{row.get('source_carrier_id')}'."
            )
        cited = by_exchange.get(row.get("exchange_id"), {}).get(
            row.get("exchange_version")
        )
        if cited is None:
            raise ValueError(
                f"delivery_confirmations[{key}] cites exchange "
                f"'{row.get('exchange_id')}' v{row.get('exchange_version')} which is "
                f"not held; import confirmations only for a SENT hospital exchange version."
            )
        if cited.get("local_state") != "SENT":
            raise ValueError(
                f"delivery_confirmations[{key}] cites exchange "
                f"'{row.get('exchange_id')}' v{row.get('exchange_version')} which is a "
                f"DRAFT; only SENT exchange versions may be cited."
            )

    acceptances = after.get("receipt_acceptances") or {}
    for key, row in acceptances.items():
        if key != row.get("acceptance_id"):
            raise ValueError(
                f"receipt_acceptances[{key}] must be keyed by its acceptance_id, "
                f"got '{row.get('acceptance_id')}'."
            )
        conf = confirmations.get(
            f"{row.get('confirmation_id')}:{row.get('confirmation_version')}"
        )
        if conf is None:
            raise ValueError(
                f"receipt_acceptances[{key}] cites confirmation "
                f"'{row.get('confirmation_id')}' v{row.get('confirmation_version')} "
                f"which is not held."
            )
        if conf.get("leg") != "CLEAN_TO_SITE":
            raise ValueError(
                f"receipt_acceptances[{key}] cites a "
                f"'{conf.get('leg')}' confirmation; a receipt acceptance requires "
                f"CLEAN_TO_SITE evidence."
            )
        cited = by_exchange.get(row.get("exchange_id"), {}).get(
            row.get("exchange_version")
        )
        if cited is None:
            raise ValueError(
                f"receipt_acceptances[{key}] cites exchange "
                f"'{row.get('exchange_id')}' v{row.get('exchange_version')} which is "
                f"not held."
            )
        expected_variance = row.get("accepted_cart_count", 0) - cited.get(
            "clean_cart_count_requested", 0
        )
        if row.get("cart_count_variance") != expected_variance:
            raise ValueError(
                f"receipt_acceptances[{key}].cart_count_variance must be "
                f"{expected_variance} for accepted_cart_count "
                f"{row.get('accepted_cart_count')} against requested "
                f"{cited.get('clean_cart_count_requested')}, got "
                f"{row.get('cart_count_variance')}."
            )
        if row.get("outcome") == "ACCEPTED":
            if row.get("exception_reason") not in (None, ""):
                raise ValueError(
                    f"receipt_acceptances[{key}] has outcome ACCEPTED, so "
                    f"exception_reason must be null; got "
                    f"'{row.get('exception_reason')}'."
                )
        else:
            reason = row.get("exception_reason")
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError(
                    f"receipt_acceptances[{key}] has outcome {row.get('outcome')}, so "
                    f"exception_reason must be a non-empty string."
                )
    return None


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


def _wire_exchange(row: ExchangeRequestVersion) -> dict:
    return {
        "exchange_id": row.exchange_id,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "site_id": row.site_id,
        "site_name": row.site_name,
        "service_date": row.service_date,
        "pickup_window_start": row.pickup_window_start,
        "pickup_window_end": row.pickup_window_end,
        "soiled_cart_count": row.soiled_cart_count,
        "soiled_estimated_weight_lb": row.soiled_estimated_weight_lb,
        "linen_categories": list(row.linen_categories),
        "clean_cart_count_requested": row.clean_cart_count_requested,
        "status": row.status,
        "requested_at": row.requested_at,
    }


def _exchange_view(row: ExchangeRequestVersion, current_sent: Optional[int]) -> dict:
    out = _wire_exchange(row)
    out["local_state"] = row.local_state
    out["is_current"] = (
        row.local_state == "SENT" and row.version == current_sent
    )
    return out


def _wire_confirmation(row: DeliveryConfirmation) -> dict:
    return {
        "confirmation_id": row.confirmation_id,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "movement_id": row.movement_id,
        "movement_version": row.movement_version,
        "exchange_id": row.exchange_id,
        "exchange_version": row.exchange_version,
        "leg": row.leg,
        "service_date": row.service_date,
        "pickup_site_id": row.pickup_site_id,
        "pickup_site_name": row.pickup_site_name,
        "delivery_site_id": row.delivery_site_id,
        "delivery_site_name": row.delivery_site_name,
        "cart_count": row.cart_count,
        "pickup_event_time": row.pickup_event_time,
        "pickup_weight_lb": row.pickup_weight_lb,
        "delivery_event_time": row.delivery_event_time,
        "delivery_weight_lb": row.delivery_weight_lb,
        "signed_by": row.signed_by,
        "condition": row.condition,
        "status": row.status,
        "recorded_at": row.recorded_at,
    }


def _confirmation_view(
    row: DeliveryConfirmation, current_version: int, held_versions: set
) -> dict:
    out = _wire_confirmation(row)
    out["source_carrier_id"] = row.source_carrier_id
    out["reference_conflict"] = row.reference_conflict
    out["reference_conflict_reason"] = row.reference_conflict_reason
    out["is_current"] = row.version == current_version
    out["history_gap"] = row.version > 1 and (row.version - 1) not in held_versions
    return out


def _acceptance_view(row: CleanLinenReceiptAcceptance, current_conf_version: Optional[int]) -> dict:
    out = {
        "acceptance_id": row.acceptance_id,
        "confirmation_id": row.confirmation_id,
        "confirmation_version": row.confirmation_version,
        "exchange_id": row.exchange_id,
        "exchange_version": row.exchange_version,
        "service_date": row.service_date,
        "accepted_at": row.accepted_at,
        "accepted_by": row.accepted_by,
        "outcome": row.outcome,
        "accepted_cart_count": row.accepted_cart_count,
        "accepted_weight_lb": row.accepted_weight_lb,
        "cart_count_variance": row.cart_count_variance,
        "exception_reason": row.exception_reason,
        "voided_at": row.voided_at,
        "void_reason": row.void_reason,
    }
    if row.voided_at is not None:
        out["effective_status"] = "VOIDED"
    elif current_conf_version is not None and row.confirmation_version != current_conf_version:
        out["effective_status"] = "SUPERSEDED"
    else:
        out["effective_status"] = "ACTIVE"
    return out


class HarborviewHospital:
    """Hospital linen-services console for Harborview Regional Medical Center."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        self._seed_reference_data()
        self._seed_opening_fixture()

    # -- seeding ----------------------------------------------------------
    def _seed_reference_data(self) -> None:
        if not self.config.reference_locations:
            self.config.reference_locations = {
                SITE_ID: ReferenceLocation(
                    location_id=SITE_ID,
                    location_name=SITE_NAME,
                    location_type="SITE",
                    time_zone=TIME_ZONE,
                ),
                PLANT_ID: ReferenceLocation(
                    location_id=PLANT_ID,
                    location_name=PLANT_NAME,
                    location_type="PLANT",
                    time_zone=TIME_ZONE,
                ),
            }
        if not self.config.carrier_references:
            self.config.carrier_references = {
                CARRIER_ID: CarrierReference(
                    carrier_id=CARRIER_ID, carrier_name=CARRIER_NAME
                )
            }

    def _seed_opening_fixture(self) -> None:
        """Seed the shared opening state: sent EXC-HARB-2026-0042 v1."""
        if self.config.exchange_requests:
            return
        opening = ExchangeRequestVersion(
            exchange_id="EXC-HARB-2026-0042",
            version=1,
            supersedes_version=None,
            site_id=SITE_ID,
            site_name=SITE_NAME,
            service_date="2026-06-16",
            pickup_window_start="2026-06-16T13:00:00Z",
            pickup_window_end="2026-06-16T15:00:00Z",
            soiled_cart_count=12,
            soiled_estimated_weight_lb=840.5,
            linen_categories=["BED_LINEN", "TERRY", "PATIENT_GOWNS"],
            clean_cart_count_requested=12,
            status="REQUESTED",
            requested_at="2026-06-15T12:30:00Z",
            local_state="SENT",
        )
        self.config.exchange_requests[
            f"{opening.exchange_id}:{opening.version}"
        ] = opening

    # -- internal helpers -------------------------------------------------
    def _all_exchange_versions(self, exchange_id: str) -> Dict[int, ExchangeRequestVersion]:
        out: Dict[int, ExchangeRequestVersion] = {}
        for row in self.config.exchange_requests.values():
            if row.exchange_id == exchange_id:
                out[row.version] = row
        return out

    def _current_sent_version(self, exchange_id: str) -> Optional[ExchangeRequestVersion]:
        versions = self._all_exchange_versions(exchange_id)
        sent = [v for v in versions.values() if v.local_state == "SENT"]
        if not sent:
            return None
        return max(sent, key=lambda r: r.version)

    def _open_draft(self, exchange_id: str) -> Optional[ExchangeRequestVersion]:
        versions = self._all_exchange_versions(exchange_id)
        drafts = [v for v in versions.values() if v.local_state == "DRAFT"]
        if not drafts:
            return None
        return max(drafts, key=lambda r: r.version)

    def _current_sent_number(self, exchange_id: str) -> Optional[int]:
        row = self._current_sent_version(exchange_id)
        return row.version if row else None

    def _held_confirmations_for_exchange(
        self, exchange_id: str
    ) -> List[DeliveryConfirmation]:
        return [
            row
            for row in self.config.delivery_confirmations.values()
            if row.exchange_id == exchange_id
        ]

    def _current_confirmation_version(self, confirmation_id: str) -> Optional[int]:
        versions = [
            row.version
            for row in self.config.delivery_confirmations.values()
            if row.confirmation_id == confirmation_id
        ]
        return max(versions) if versions else None

    def _held_versions(self, confirmation_id: str) -> set:
        return {
            row.version
            for row in self.config.delivery_confirmations.values()
            if row.confirmation_id == confirmation_id
        }

    def _next_acceptance_id(self) -> tuple:
        """Return (acceptance_id, next_counter) without mutating state."""
        existing = set(self.config.receipt_acceptances.keys())
        highest = self.config.acceptance_seq
        for taken in existing:
            suffix = taken.rsplit("-", 1)[-1]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
        seq = highest
        while True:
            seq += 1
            candidate = f"ACC-HARB-2026-{seq:04d}"
            if candidate not in existing:
                return candidate, seq

    # -- shared validation ------------------------------------------------
    def _validate_exchange_fields(
        self,
        *,
        service_date: str,
        pickup_window_start: str,
        pickup_window_end: str,
        soiled_cart_count,
        soiled_estimated_weight_lb,
        linen_categories,
        clean_cart_count_requested,
        requested_at: str,
        now: datetime,
        require_future_start: bool,
    ) -> dict:
        """Validate every operational exchange field; returns normalized values."""
        sd = _parse_date(service_date)
        if sd < _parse_date(SEASON_START) or sd > _parse_date(SEASON_END):
            raise _Refusal(
                "SERVICE_DATE_OUT_OF_SEASON",
                f"service_date {service_date} must fall within {SEASON_START} "
                f"through {SEASON_END}.",
                "service_date",
            )
        local_today = _local_date_of(now)
        if sd < local_today:
            raise _Refusal(
                "SERVICE_DATE_IN_PAST",
                f"service_date {service_date} is before the current local date "
                f"{local_today.isoformat()} in America/Chicago.",
                "service_date",
            )

        start = _parse_instant(pickup_window_start)
        end = _parse_instant(pickup_window_end)
        if _local_date_of(start) != sd:
            raise _Refusal(
                "PICKUP_WINDOW_DATE_MISMATCH",
                f"pickup_window_start {pickup_window_start} is not on service_date "
                f"{service_date} in America/Chicago.",
                "pickup_window_start",
            )
        if _local_date_of(end) != sd:
            raise _Refusal(
                "PICKUP_WINDOW_DATE_MISMATCH",
                f"pickup_window_end {pickup_window_end} is not on service_date "
                f"{service_date} in America/Chicago.",
                "pickup_window_end",
            )
        if end <= start:
            raise _Refusal(
                "PICKUP_WINDOW_INVALID",
                "pickup_window_end must be later than pickup_window_start.",
                "pickup_window_end",
            )
        if require_future_start and start <= now:
            raise _Refusal(
                "PICKUP_WINDOW_IN_PAST",
                f"pickup_window_start {pickup_window_start} must be later than the "
                f"current time {_fmt_instant(now)} for a first version.",
                "pickup_window_start",
            )

        soiled = _require_int(soiled_cart_count, "soiled_cart_count", 0)
        clean = _require_int(
            clean_cart_count_requested, "clean_cart_count_requested", 0
        )
        if soiled == 0 and clean == 0:
            raise _Refusal(
                "CART_COUNTS_EMPTY",
                "At least one of soiled_cart_count and clean_cart_count_requested "
                "must be greater than zero.",
                "soiled_cart_count",
            )

        weight = _decimal(
            soiled_estimated_weight_lb, "soiled_estimated_weight_lb", "0"
        )

        if not isinstance(linen_categories, list) or not linen_categories:
            raise _Refusal(
                "LINEN_CATEGORIES_INVALID",
                "linen_categories must be a non-empty array drawn from "
                + ", ".join(LINEN_CATEGORIES)
                + ".",
                "linen_categories",
            )
        seen: List[str] = []
        for cat in linen_categories:
            if not isinstance(cat, str) or cat not in LINEN_CATEGORIES:
                raise _Refusal(
                    "LINEN_CATEGORIES_INVALID",
                    f"linen_categories entry {cat!r} is not one of "
                    + ", ".join(LINEN_CATEGORIES)
                    + ".",
                    "linen_categories",
                )
            if cat in seen:
                raise _Refusal(
                    "LINEN_CATEGORIES_INVALID",
                    f"linen_categories contains duplicate entry '{cat}'.",
                    "linen_categories",
                )
            seen.append(cat)

        req = _parse_instant(requested_at)
        if req > now:
            raise _Refusal(
                "REQUESTED_AT_IN_FUTURE",
                f"requested_at {requested_at} is later than the current time "
                f"{_fmt_instant(now)}.",
                "requested_at",
            )
        if req > start:
            raise _Refusal(
                "REQUESTED_AT_AFTER_WINDOW",
                f"requested_at {requested_at} is later than pickup_window_start "
                f"{pickup_window_start}.",
                "requested_at",
            )

        return {
            "service_date": sd.isoformat(),
            "pickup_window_start": _fmt_instant(start),
            "pickup_window_end": _fmt_instant(end),
            "soiled_cart_count": soiled,
            "soiled_estimated_weight_lb": float(weight),
            "linen_categories": seen,
            "clean_cart_count_requested": clean,
            "requested_at": _fmt_instant(req),
        }

    def _guard_successor_allowed(self, exchange_id: str, now: datetime) -> ExchangeRequestVersion:
        """Common precondition check for preparing a successor version."""
        current = self._current_sent_version(exchange_id)
        if current is None:
            raise _Refusal(
                "NO_SENT_EXCHANGE",
                f"exchange_id '{exchange_id}' has no sent version to succeed.",
                "exchange_id",
            )
        if current.status == "CANCELLED":
            raise _Refusal(
                "EXCHANGE_CANCELLED_TERMINAL",
                f"exchange '{exchange_id}' v{current.version} is CANCELLED and "
                f"terminal; raise a new exchange_id for further changes.",
                "exchange_id",
            )
        if self._open_draft(exchange_id) is not None:
            draft = self._open_draft(exchange_id)
            raise _Refusal(
                "OPEN_DRAFT_EXISTS",
                f"exchange '{exchange_id}' already has an open draft at version "
                f"{draft.version}; export or discard it before preparing another "
                f"version.",
                "exchange_id",
            )
        if self._held_confirmations_for_exchange(exchange_id):
            held = self._held_confirmations_for_exchange(exchange_id)[0]
            raise _Refusal(
                "PICKUP_EVIDENCE_HELD",
                f"courier confirmation '{held.confirmation_id}' v{held.version} for "
                f"exchange '{exchange_id}' records custody; corrections and "
                f"cancellations are not accepted after pickup.",
                "exchange_id",
            )
        if now >= _parse_instant(current.pickup_window_end):
            raise _Refusal(
                "PICKUP_WINDOW_CLOSED",
                f"the pickup window for exchange '{exchange_id}' v{current.version} "
                f"ended at {current.pickup_window_end}; raise a new exchange_id "
                f"instead of a late correction.",
                "exchange_id",
            )
        return current

    def _conflict_flags(self, exchange_id: str, exchange_version: int) -> tuple:
        versions = self._all_exchange_versions(exchange_id)
        cited = versions.get(exchange_version)
        current = self._current_sent_version(exchange_id)
        if current is not None and current.status == "CANCELLED" and current.version == exchange_version:
            return True, "CITED_EXCHANGE_CANCELLED"
        if current is not None and current.version != exchange_version:
            return True, "CITED_EXCHANGE_VERSION_SUPERSEDED"
        if cited is not None and cited.status == "CANCELLED" and (
            current is None or current.version == exchange_version
        ):
            return True, "CITED_EXCHANGE_CANCELLED"
        return False, None

    # -- tool: create draft ----------------------------------------------
    @tool
    def create_exchange_request_draft(
        self,
        exchange_id: str,
        service_date: str,
        pickup_window_start: str,
        pickup_window_end: str,
        soiled_cart_count: int,
        soiled_estimated_weight_lb: float,
        linen_categories: List[str],
        clean_cart_count_requested: int,
        requested_at: Optional[str] = None,
    ) -> dict:
        """Create an unsent v1 exchange request for SITE-HARB-01.

        Args:
            exchange_id: Business ID chosen for the new exchange. It must not
                identify any existing sent version or open draft.
            service_date: Local service date YYYY-MM-DD in America/Chicago;
                within 2026-06-01 through 2026-09-30 and not before the current
                local date.
            pickup_window_start: ISO 8601 UTC pickup-window start; must fall on
                service_date in America/Chicago and be later than the current time.
            pickup_window_end: ISO 8601 UTC pickup-window end; must fall on
                service_date in America/Chicago and be later than the start.
            soiled_cart_count: Integer soiled cart count >= 0; at least one of the
                two cart counts must exceed zero.
            soiled_estimated_weight_lb: Estimated decimal pounds >= 0, stored
                without rounding.
            linen_categories: Non-empty duplicate-free array drawn from BED_LINEN,
                TERRY, PATIENT_GOWNS, SCRUBS, TABLE_LINEN.
            clean_cart_count_requested: Integer clean cart count requested >= 0;
                independent of the soiled count.
            requested_at: ISO 8601 UTC recorded request time; omit to use the
                current time. Must not be later than the current time or the
                pickup-window start.

        Returns:
            The stored DRAFT record with all 14 wire fields, local_state DRAFT and
            is_current false; export_exchange_request next to transmit the wire.
        """
        try:
            exchange_id = _require_text(exchange_id, "exchange_id")
            now = _now(self.config)
            existing = self._all_exchange_versions(exchange_id)
            if existing:
                raise _Refusal(
                    "EXCHANGE_ID_CONFLICT",
                    f"An exchange request or open draft already uses this "
                    f"exchange_id '{exchange_id}'.",
                    "exchange_id",
                )
            stamp = _fmt_instant(now) if requested_at is None else requested_at
            normalized = self._validate_exchange_fields(
                service_date=service_date,
                pickup_window_start=pickup_window_start,
                pickup_window_end=pickup_window_end,
                soiled_cart_count=soiled_cart_count,
                soiled_estimated_weight_lb=soiled_estimated_weight_lb,
                linen_categories=linen_categories,
                clean_cart_count_requested=clean_cart_count_requested,
                requested_at=stamp,
                now=now,
                require_future_start=True,
            )
            record = ExchangeRequestVersion(
                exchange_id=exchange_id,
                version=1,
                supersedes_version=None,
                site_id=SITE_ID,
                site_name=SITE_NAME,
                status="REQUESTED",
                local_state="DRAFT",
                **normalized,
            )
            key = f"{record.exchange_id}:{record.version}"
            self.config.exchange_requests[key] = record
            return _exchange_view(record, None)
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValueError as exc:
            return _error("VALIDATION_ERROR", str(exc), None)

    # -- tool: update draft ----------------------------------------------
    @tool
    def update_exchange_request_draft(
        self,
        exchange_id: str,
        version: int,
        service_date: Optional[str] = None,
        pickup_window_start: Optional[str] = None,
        pickup_window_end: Optional[str] = None,
        soiled_cart_count: Optional[int] = None,
        soiled_estimated_weight_lb: Optional[float] = None,
        linen_categories: Optional[List[str]] = None,
        clean_cart_count_requested: Optional[int] = None,
        requested_at: Optional[str] = None,
    ) -> dict:
        """Correct any operational field of an unsent exchange-request draft.

        Sent versions are never edited; corrections to sent requests require a
        successor draft. Omitted fields carry their prior values forward.

        Args:
            exchange_id: Business ID of the draft exchange request.
            version: Draft version to update; must be an existing DRAFT.
            service_date: Replacement local service date YYYY-MM-DD.
            pickup_window_start: Replacement ISO 8601 UTC pickup-window start.
            pickup_window_end: Replacement ISO 8601 UTC pickup-window end.
            soiled_cart_count: Replacement integer soiled cart count >= 0.
            soiled_estimated_weight_lb: Replacement estimated decimal pounds >= 0.
            linen_categories: Replacement non-empty duplicate-free category array.
            clean_cart_count_requested: Replacement integer clean cart count >= 0.
            requested_at: Replacement ISO 8601 UTC request time; must not be later
                than the current time or the pickup-window start.

        Returns:
            The updated DRAFT record with all 14 wire fields, local_state DRAFT and
            is_current false; export_exchange_request next to transmit the wire.
        """
        try:
            exchange_id = _require_text(exchange_id, "exchange_id")
            version = _require_int(version, "version", 1)
            now = _now(self.config)
            key = f"{exchange_id}:{version}"
            record = self.config.exchange_requests.get(key)
            if record is None:
                raise _Refusal(
                    "EXCHANGE_VERSION_NOT_FOUND",
                    f"No exchange request '{exchange_id}' v{version} is held.",
                    "exchange_id",
                )
            if record.local_state != "DRAFT":
                raise _Refusal(
                    "EXCHANGE_VERSION_NOT_DRAFT",
                    f"exchange '{exchange_id}' v{version} is {record.local_state} and "
                    f"sent versions are immutable; prepare a successor version "
                    f"instead.",
                    "version",
                )
            supplied = {
                "service_date": service_date,
                "pickup_window_start": pickup_window_start,
                "pickup_window_end": pickup_window_end,
                "soiled_cart_count": soiled_cart_count,
                "soiled_estimated_weight_lb": soiled_estimated_weight_lb,
                "linen_categories": linen_categories,
                "clean_cart_count_requested": clean_cart_count_requested,
                "requested_at": requested_at,
            }
            if all(value is None for value in supplied.values()):
                raise _Refusal(
                    "NO_CHANGES_SUPPLIED",
                    "Supply at least one operational field to update; omitted fields "
                    "carry their prior values forward.",
                    None,
                )
            merged = {
                "service_date": record.service_date,
                "pickup_window_start": record.pickup_window_start,
                "pickup_window_end": record.pickup_window_end,
                "soiled_cart_count": record.soiled_cart_count,
                "soiled_estimated_weight_lb": record.soiled_estimated_weight_lb,
                "linen_categories": list(record.linen_categories),
                "clean_cart_count_requested": record.clean_cart_count_requested,
                "requested_at": record.requested_at,
            }
            for name, value in supplied.items():
                if value is not None:
                    merged[name] = value
            normalized = self._validate_exchange_fields(
                now=now,
                require_future_start=(record.version == 1),
                **merged,
            )
            updated = record.model_copy(update=normalized)
            candidate = self.config.model_copy(deep=True)
            candidate.exchange_requests[key] = updated
            self.config = candidate
            return _exchange_view(updated, self._current_sent_number(exchange_id))
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValueError as exc:
            return _error("VALIDATION_ERROR", str(exc), None)

    # -- tool: discard draft ---------------------------------------------
    @tool
    def discard_exchange_request_draft(self, exchange_id: str, version: int) -> dict:
        """Remove an unsent draft without producing a wire.

        Args:
            exchange_id: Business ID of the draft exchange request.
            version: Draft version to discard; must be an existing DRAFT.

        Returns:
            An object with discarded true plus the discarded exchange_id and
            version; sent versions and other drafts are unaffected.
        """
        try:
            exchange_id = _require_text(exchange_id, "exchange_id")
            version = _require_int(version, "version", 1)
            key = f"{exchange_id}:{version}"
            record = self.config.exchange_requests.get(key)
            if record is None:
                raise _Refusal(
                    "EXCHANGE_VERSION_NOT_FOUND",
                    f"No exchange request '{exchange_id}' v{version} is held.",
                    "exchange_id",
                )
            if record.local_state != "DRAFT":
                raise _Refusal(
                    "EXCHANGE_VERSION_NOT_DRAFT",
                    f"exchange '{exchange_id}' v{version} is {record.local_state}; only "
                    f"drafts can be discarded.",
                    "version",
                )
            candidate = self.config.model_copy(deep=True)
            del candidate.exchange_requests[key]
            self.config = candidate
            return {"discarded": True, "exchange_id": exchange_id, "version": version}
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValueError as exc:
            return _error("VALIDATION_ERROR", str(exc), None)

    # -- tool: correction draft ------------------------------------------
    @tool
    def create_exchange_correction_draft(
        self,
        exchange_id: str,
        service_date: Optional[str] = None,
        pickup_window_start: Optional[str] = None,
        pickup_window_end: Optional[str] = None,
        soiled_cart_count: Optional[int] = None,
        soiled_estimated_weight_lb: Optional[float] = None,
        linen_categories: Optional[List[str]] = None,
        clean_cart_count_requested: Optional[int] = None,
        requested_at: Optional[str] = None,
    ) -> dict:
        """Prepare a corrective successor version of the current sent request.

        Allowed only before courier pickup evidence is held and before the base
        version's pickup window ends; the sent predecessor is never edited.

        Args:
            exchange_id: Business ID of the exchange whose current sent version is
                being corrected.
            service_date: Replacement local service date YYYY-MM-DD.
            pickup_window_start: Replacement ISO 8601 UTC pickup-window start.
            pickup_window_end: Replacement ISO 8601 UTC pickup-window end.
            soiled_cart_count: Replacement integer soiled cart count >= 0.
            soiled_estimated_weight_lb: Replacement estimated decimal pounds >= 0.
            linen_categories: Replacement non-empty duplicate-free category array.
            clean_cart_count_requested: Replacement integer clean cart count >= 0.
            requested_at: Replacement ISO 8601 UTC request time; omit to carry the
                current sent value forward.

        Returns:
            The successor DRAFT with version current+1, supersedes_version equal to
            the current sent version, local_state DRAFT and is_current false; export
            it with export_exchange_request.
        """
        try:
            exchange_id = _require_text(exchange_id, "exchange_id")
            now = _now(self.config)
            current = self._guard_successor_allowed(exchange_id, now)
            supplied = {
                "service_date": service_date,
                "pickup_window_start": pickup_window_start,
                "pickup_window_end": pickup_window_end,
                "soiled_cart_count": soiled_cart_count,
                "soiled_estimated_weight_lb": soiled_estimated_weight_lb,
                "linen_categories": linen_categories,
                "clean_cart_count_requested": clean_cart_count_requested,
                "requested_at": requested_at,
            }
            if all(value is None for value in supplied.values()):
                raise _Refusal(
                    "NO_CHANGES_SUPPLIED",
                    "Supply at least one field that differs from the current sent "
                    "version; an unchanged successor is not a correction.",
                    None,
                )
            base = {
                "service_date": current.service_date,
                "pickup_window_start": current.pickup_window_start,
                "pickup_window_end": current.pickup_window_end,
                "soiled_cart_count": current.soiled_cart_count,
                "soiled_estimated_weight_lb": current.soiled_estimated_weight_lb,
                "linen_categories": list(current.linen_categories),
                "clean_cart_count_requested": current.clean_cart_count_requested,
                "requested_at": current.requested_at,
            }
            for name, value in supplied.items():
                if value is not None:
                    base[name] = value
            normalized = self._validate_exchange_fields(
                now=now, require_future_start=False, **base
            )
            if all(
                normalized[name] == getattr(current, name)
                for name in (
                    "service_date",
                    "pickup_window_start",
                    "pickup_window_end",
                    "soiled_cart_count",
                    "soiled_estimated_weight_lb",
                    "clean_cart_count_requested",
                    "requested_at",
                )
            ) and normalized["linen_categories"] == list(current.linen_categories):
                raise _Refusal(
                    "NO_CHANGES_SUPPLIED",
                    f"the successor would be identical to exchange '{exchange_id}' "
                    f"v{current.version}; a correction must change at least one field.",
                    None,
                )
            record = ExchangeRequestVersion(
                exchange_id=exchange_id,
                version=current.version + 1,
                supersedes_version=current.version,
                site_id=SITE_ID,
                site_name=SITE_NAME,
                status="REQUESTED",
                local_state="DRAFT",
                **normalized,
            )
            key = f"{record.exchange_id}:{record.version}"
            candidate = self.config.model_copy(deep=True)
            candidate.exchange_requests[key] = record
            self.config = candidate
            return _exchange_view(record, current.version)
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValueError as exc:
            return _error("VALIDATION_ERROR", str(exc), None)

    # -- tool: cancellation draft ----------------------------------------
    @tool
    def create_exchange_cancellation_draft(self, exchange_id: str) -> dict:
        """Prepare a CANCELLED successor version of the current sent request.

        Allowed only before courier pickup evidence is held and before the base
        version's pickup window ends; the original request is retained.

        Args:
            exchange_id: Business ID of the exchange whose current sent version is
                being cancelled.

        Returns:
            The cancellation DRAFT with version current+1, supersedes_version equal
            to the current sent version, status CANCELLED and local_state DRAFT;
            export it with export_exchange_request to complete the cancellation.
        """
        try:
            exchange_id = _require_text(exchange_id, "exchange_id")
            now = _now(self.config)
            current = self._guard_successor_allowed(exchange_id, now)
            record = ExchangeRequestVersion(
                exchange_id=exchange_id,
                version=current.version + 1,
                supersedes_version=current.version,
                site_id=current.site_id,
                site_name=current.site_name,
                service_date=current.service_date,
                pickup_window_start=current.pickup_window_start,
                pickup_window_end=current.pickup_window_end,
                soiled_cart_count=current.soiled_cart_count,
                soiled_estimated_weight_lb=current.soiled_estimated_weight_lb,
                linen_categories=list(current.linen_categories),
                clean_cart_count_requested=current.clean_cart_count_requested,
                status="CANCELLED",
                requested_at=current.requested_at,
                local_state="DRAFT",
            )
            key = f"{record.exchange_id}:{record.version}"
            candidate = self.config.model_copy(deep=True)
            candidate.exchange_requests[key] = record
            self.config = candidate
            return _exchange_view(record, current.version)
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValueError as exc:
            return _error("VALIDATION_ERROR", str(exc), None)

    # -- tool: export ----------------------------------------------------
    @tool
    def export_exchange_request(self, exchange_id: str, version: int) -> dict:
        """Send the exact fixed exchange-request wire to NorthshoreLinen.

        Args:
            exchange_id: Business ID of the draft exchange request to export.
            version: Draft version to export; must be an existing DRAFT.

        Returns:
            Exactly the 14 wire keys of the transmitted payload; the stored record
            becomes SENT and is_current true, and no local metadata is added to the
            payload.
        """
        try:
            exchange_id = _require_text(exchange_id, "exchange_id")
            version = _require_int(version, "version", 1)
            now = _now(self.config)
            key = f"{exchange_id}:{version}"
            record = self.config.exchange_requests.get(key)
            if record is None:
                raise _Refusal(
                    "EXCHANGE_VERSION_NOT_FOUND",
                    f"No exchange request '{exchange_id}' v{version} is held.",
                    "exchange_id",
                )
            if record.local_state != "DRAFT":
                raise _Refusal(
                    "EXCHANGE_VERSION_NOT_DRAFT",
                    f"exchange '{exchange_id}' v{version} is already "
                    f"{record.local_state}; sent versions cannot be re-exported.",
                    "version",
                )
            current_sent = self._current_sent_version(exchange_id)
            expected_base = current_sent.version if current_sent else None
            if record.supersedes_version != expected_base:
                raise _Refusal(
                    "ILLEGAL_VERSION_CHAIN",
                    f"exchange '{exchange_id}' v{version} supersedes "
                    f"{record.supersedes_version} but the current sent version is "
                    f"{expected_base}; export must extend the current sent version.",
                    "version",
                )
            normalized = self._validate_exchange_fields(
                service_date=record.service_date,
                pickup_window_start=record.pickup_window_start,
                pickup_window_end=record.pickup_window_end,
                soiled_cart_count=record.soiled_cart_count,
                soiled_estimated_weight_lb=record.soiled_estimated_weight_lb,
                linen_categories=list(record.linen_categories),
                clean_cart_count_requested=record.clean_cart_count_requested,
                requested_at=record.requested_at,
                now=now,
                require_future_start=(record.version == 1),
            )
            if record.version == 1:
                if current_sent is not None:
                    raise _Refusal(
                        "ILLEGAL_VERSION_CHAIN",
                        f"exchange '{exchange_id}' already has sent version "
                        f"{current_sent.version}; only a successor may be exported.",
                        "version",
                    )
            else:
                if current_sent is None:
                    raise _Refusal(
                        "ILLEGAL_VERSION_CHAIN",
                        f"exchange '{exchange_id}' has no sent predecessor for "
                        f"v{record.version}.",
                        "version",
                    )
                if current_sent.status == "CANCELLED":
                    raise _Refusal(
                        "EXCHANGE_CANCELLED_TERMINAL",
                        f"exchange '{exchange_id}' v{current_sent.version} is "
                        f"CANCELLED and terminal; raise a new exchange_id.",
                        "exchange_id",
                    )
                if self._held_confirmations_for_exchange(exchange_id):
                    held = self._held_confirmations_for_exchange(exchange_id)[0]
                    raise _Refusal(
                        "PICKUP_EVIDENCE_HELD",
                        f"courier confirmation '{held.confirmation_id}' "
                        f"v{held.version} records custody for exchange "
                        f"'{exchange_id}'; corrections and cancellations are refused "
                        f"after pickup.",
                        "exchange_id",
                    )
                if now >= _parse_instant(current_sent.pickup_window_end):
                    raise _Refusal(
                        "PICKUP_WINDOW_CLOSED",
                        f"the pickup window for exchange '{exchange_id}' "
                        f"v{current_sent.version} ended at "
                        f"{current_sent.pickup_window_end}; raise a new exchange_id.",
                        "exchange_id",
                    )
                predecessor_wire = _wire_exchange(current_sent)
                successor_wire = _wire_exchange(record.model_copy(update=normalized))
                for field_name, value in successor_wire.items():
                    if field_name in ("version", "supersedes_version"):
                        continue
                    if predecessor_wire.get(field_name) != value:
                        break
                else:
                    raise _Refusal(
                        "UNCHANGED_DUPLICATE",
                        f"exchange '{exchange_id}' v{version} carries exactly the same "
                        f"wire values as v{current_sent.version}; an unchanged "
                        f"duplicate is not exported.",
                        "version",
                    )
            sent = record.model_copy(update={"local_state": "SENT", **normalized})
            candidate = self.config.model_copy(deep=True)
            candidate.exchange_requests[key] = sent
            self.config = candidate
            return _wire_exchange(sent)
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValueError as exc:
            return _error("VALIDATION_ERROR", str(exc), None)

    # -- tool: list exchange requests ------------------------------------
    @tool
    def list_exchange_requests(
        self,
        exchange_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[str] = None,
        service_date: Optional[str] = None,
        local_state: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """Read held exchange requests and drafts by business keys.

        Args:
            exchange_id: Optional exact exchange business ID filter.
            version: Optional exact exchange version filter.
            status: Optional wire status filter: REQUESTED or CANCELLED.
            service_date: Optional exact local service-date filter YYYY-MM-DD.
            local_state: Optional local state filter: DRAFT or SENT.
            current_only: When true, return only the highest SENT version per
                exchange_id and exclude drafts; defaults to false.

        Returns:
            An object with items sorted by exchange_id then version, each carrying
            all 14 wire fields plus local_state and is_current, and a total count.
        """
        try:
            if version is not None:
                version = _require_int(version, "version", 1)
            if status is not None:
                if status not in EXCHANGE_STATUSES:
                    raise _Refusal(
                        "INVALID_FILTER",
                        f"status filter must be one of "
                        + ", ".join(EXCHANGE_STATUSES)
                        + ".",
                        "status",
                    )
            if local_state is not None:
                if local_state not in EXCHANGE_LOCAL_STATES:
                    raise _Refusal(
                        "INVALID_FILTER",
                        f"local_state filter must be one of "
                        + ", ".join(EXCHANGE_LOCAL_STATES)
                        + ".",
                        "local_state",
                    )
            if service_date is not None:
                _parse_date(service_date)
            rows = list(self.config.exchange_requests.values())
            current_map: Dict[str, Optional[int]] = {}
            for row in rows:
                if row.exchange_id not in current_map:
                    current_map[row.exchange_id] = self._current_sent_number(row.exchange_id)
            views = [
                _exchange_view(row, current_map[row.exchange_id]) for row in rows
            ]
            if exchange_id is not None:
                views = [v for v in views if v["exchange_id"] == exchange_id]
            if version is not None:
                views = [v for v in views if v["version"] == version]
            if status is not None:
                views = [v for v in views if v["status"] == status]
            if service_date is not None:
                views = [v for v in views if v["service_date"] == service_date]
            if local_state is not None:
                views = [v for v in views if v["local_state"] == local_state]
            if current_only:
                views = [v for v in views if v["is_current"]]
            views.sort(key=lambda v: (v["exchange_id"], v["version"]))
            return {"items": views, "total": len(views)}
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValueError as exc:
            return _error("VALIDATION_ERROR", str(exc), None)

    # -- tool: import delivery confirmation ------------------------------
    @tool
    def import_delivery_confirmation(
        self,
        confirmation_id: str,
        version: int,
        supersedes_version: Optional[int],
        movement_id: str,
        movement_version: int,
        exchange_id: str,
        exchange_version: int,
        leg: str,
        service_date: str,
        pickup_site_id: str,
        pickup_site_name: str,
        delivery_site_id: str,
        delivery_site_name: str,
        cart_count: int,
        pickup_event_time: str,
        pickup_weight_lb: float,
        delivery_event_time: str,
        delivery_weight_lb: float,
        signed_by: str,
        condition: str,
        status: str,
        recorded_at: str,
    ) -> dict:
        """Receive TwinPortsLinenCourier's exact delivery-confirmation wire.

        Every version is preserved verbatim; a later version is a new record, not
        an overwrite, and a late lower version is stored as historical evidence.

        Args:
            confirmation_id: Courier business ID for the delivery confirmation.
            version: Confirmation version >= 1; current is the highest held version.
            supersedes_version: null on version 1, otherwise version - 1.
            movement_id: Opaque courier movement reference; no local transport
                request is held or required.
            movement_version: Opaque movement version >= 1.
            exchange_id: Hospital exchange business ID cited by the courier.
            exchange_version: Sent hospital exchange version cited; must exist
                locally as a SENT version.
            leg: SOILED_TO_PLANT or CLEAN_TO_SITE.
            service_date: Valid local date YYYY-MM-DD in America/Chicago.
            pickup_site_id: Pickup location ID from the shared site/plant mapping.
            pickup_site_name: Pickup location name matched to pickup_site_id.
            delivery_site_id: Delivery location ID from the shared mapping.
            delivery_site_name: Delivery location name matched to delivery_site_id.
            cart_count: Integer cart count >= 0.
            pickup_event_time: ISO 8601 UTC pickup event instant.
            pickup_weight_lb: Courier-recorded decimal pounds >= 0.
            delivery_event_time: ISO 8601 UTC delivery event instant, later than
                pickup_event_time.
            delivery_weight_lb: Courier-recorded decimal pounds >= 0.
            signed_by: Printed name of the custody signatory; non-empty.
            condition: OK, DAMAGED, SHORT, OVER or EXCEPTION.
            status: DELIVERED or EXCEPTION.
            recorded_at: ISO 8601 UTC courier recording time; not earlier than
                delivery_event_time and not later than the current time.

        Returns:
            The stored wire record with exactly the 22 received wire keys; the
            record is current when it is the highest held version for its
            confirmation_id.
        """
        try:
            confirmation_id = _require_text(confirmation_id, "confirmation_id")
            version = _require_int(version, "version", 1)
            if supersedes_version is not None:
                supersedes_version = _require_int(
                    supersedes_version, "supersedes_version", 1
                )
            if version == 1:
                if supersedes_version is not None:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        "supersedes_version must be null for confirmation version 1.",
                        "supersedes_version",
                    )
            else:
                if supersedes_version != version - 1:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"supersedes_version must be {version - 1} for version "
                        f"{version}.",
                        "supersedes_version",
                    )
            if leg not in LEGS:
                raise _Refusal(
                    "INVALID_LEG",
                    "leg must be " + " or ".join(LEGS) + ".",
                    "leg",
                )
            if condition not in CONDITIONS:
                raise _Refusal(
                    "INVALID_CONDITION",
                    "condition must be one of " + ", ".join(CONDITIONS) + ".",
                    "condition",
                )
            if status not in CONFIRMATION_STATUSES:
                raise _Refusal(
                    "INVALID_STATUS",
                    "status must be one of "
                    + ", ".join(CONFIRMATION_STATUSES)
                    + ".",
                    "status",
                )
            movement_id = _require_text(movement_id, "movement_id")
            movement_version = _require_int(movement_version, "movement_version", 1)
            exchange_id = _require_text(exchange_id, "exchange_id")
            exchange_version = _require_int(exchange_version, "exchange_version", 1)
            signed_by = _require_text(signed_by, "signed_by")
            _parse_date(service_date)

            expected_pickup_id, expected_pickup_name = (
                (PLANT_ID, PLANT_NAME)
                if leg == "CLEAN_TO_SITE"
                else (SITE_ID, SITE_NAME)
            )
            expected_delivery_id, expected_delivery_name = (
                (SITE_ID, SITE_NAME)
                if leg == "CLEAN_TO_SITE"
                else (PLANT_ID, PLANT_NAME)
            )
            if (pickup_site_id, pickup_site_name) != (
                expected_pickup_id,
                expected_pickup_name,
            ):
                raise _Refusal(
                    "MISDIRECTED_CONFIRMATION",
                    f"for leg {leg} the pickup location must be "
                    f"'{expected_pickup_id}' / '{expected_pickup_name}', got "
                    f"'{pickup_site_id}' / '{pickup_site_name}'.",
                    "pickup_site_id",
                )
            if (delivery_site_id, delivery_site_name) != (
                expected_delivery_id,
                expected_delivery_name,
            ):
                raise _Refusal(
                    "MISDIRECTED_CONFIRMATION",
                    f"for leg {leg} the delivery location must be "
                    f"'{expected_delivery_id}' / '{expected_delivery_name}', got "
                    f"'{delivery_site_id}' / '{delivery_site_name}'.",
                    "delivery_site_id",
                )

            versions = self._all_exchange_versions(exchange_id)
            cited = versions.get(exchange_version)
            if cited is None or cited.local_state != "SENT":
                raise _Refusal(
                    "UNKNOWN_EXCHANGE_REFERENCE",
                    f"exchange '{exchange_id}' v{exchange_version} is not a sent "
                    f"hospital exchange version; misdirected courier data is "
                    f"refused.",
                    "exchange_id",
                )

            cart_count = _require_int(cart_count, "cart_count", 0)
            pickup_weight = _decimal(pickup_weight_lb, "pickup_weight_lb", "0")
            delivery_weight = _decimal(delivery_weight_lb, "delivery_weight_lb", "0")

            now = _now(self.config)
            pickup_at = _parse_instant(pickup_event_time)
            delivery_at = _parse_instant(delivery_event_time)
            recorded = _parse_instant(recorded_at)
            for label, value in (
                ("pickup_event_time", pickup_at),
                ("delivery_event_time", delivery_at),
                ("recorded_at", recorded),
            ):
                if value > now:
                    raise _Refusal(
                        "TIMESTAMP_IN_FUTURE",
                        f"{label} {_fmt_instant(value)} is later than the current "
                        f"time {_fmt_instant(now)}.",
                        label,
                    )
            if delivery_at <= pickup_at:
                raise _Refusal(
                    "INVALID_EVENT_ORDER",
                    "delivery_event_time must be later than pickup_event_time.",
                    "delivery_event_time",
                )
            if recorded < delivery_at:
                raise _Refusal(
                    "INVALID_EVENT_ORDER",
                    "recorded_at must not be earlier than delivery_event_time.",
                    "recorded_at",
                )

            existing_key = f"{confirmation_id}:{version}"
            payload = {
                "confirmation_id": confirmation_id,
                "version": version,
                "supersedes_version": supersedes_version,
                "movement_id": movement_id,
                "movement_version": movement_version,
                "exchange_id": exchange_id,
                "exchange_version": exchange_version,
                "leg": leg,
                "service_date": service_date,
                "pickup_site_id": pickup_site_id,
                "pickup_site_name": pickup_site_name,
                "delivery_site_id": delivery_site_id,
                "delivery_site_name": delivery_site_name,
                "cart_count": cart_count,
                "pickup_event_time": _fmt_instant(pickup_at),
                "pickup_weight_lb": float(pickup_weight),
                "delivery_event_time": _fmt_instant(delivery_at),
                "delivery_weight_lb": float(delivery_weight),
                "signed_by": signed_by,
                "condition": condition,
                "status": status,
                "recorded_at": _fmt_instant(recorded),
            }
            held = self.config.delivery_confirmations.get(existing_key)
            if held is not None:
                held_wire = _wire_confirmation(held)
                if held_wire == payload:
                    raise _Refusal(
                        "EXACT_DUPLICATE",
                        f"confirmation '{confirmation_id}' v{version} is already held "
                        f"with identical values; no write was made.",
                        "confirmation_id",
                    )
                raise _Refusal(
                    "CONFLICTING_DUPLICATE",
                    f"A different confirmation already exists for this "
                    f"confirmation_id and version ('{confirmation_id}' v{version}).",
                    "confirmation_id",
                )

            conflict, reason = self._conflict_flags(exchange_id, exchange_version)
            record = DeliveryConfirmation(
                **payload,
                source_carrier_id=CARRIER_ID,
                reference_conflict=conflict,
                reference_conflict_reason=reason,
            )
            candidate = self.config.model_copy(deep=True)
            candidate.delivery_confirmations[existing_key] = record
            self.config = candidate
            return _wire_confirmation(record)
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValueError as exc:
            return _error("VALIDATION_ERROR", str(exc), None)

    # -- tool: list delivery confirmations -------------------------------
    @tool
    def list_delivery_confirmations(
        self,
        confirmation_id: Optional[str] = None,
        version: Optional[int] = None,
        exchange_id: Optional[str] = None,
        movement_id: Optional[str] = None,
        service_date: Optional[str] = None,
        leg: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """Read imported courier confirmations by business keys and currentness.

        Args:
            confirmation_id: Optional exact confirmation business ID filter.
            version: Optional exact confirmation version filter.
            exchange_id: Optional exact cited exchange business ID filter.
            movement_id: Optional exact opaque movement ID filter.
            service_date: Optional exact local service-date filter YYYY-MM-DD.
            leg: Optional leg filter: SOILED_TO_PLANT or CLEAN_TO_SITE.
            current_only: When true, return only the highest held version per
                confirmation_id; defaults to false.

        Returns:
            An object with items sorted by confirmation_id then version, each
            carrying all 22 wire keys plus source_carrier_id, reference_conflict,
            reference_conflict_reason, is_current and history_gap, and a total.
        """
        try:
            if version is not None:
                version = _require_int(version, "version", 1)
            if leg is not None and leg not in LEGS:
                raise _Refusal(
                    "INVALID_FILTER",
                    "leg filter must be " + " or ".join(LEGS) + ".",
                    "leg",
                )
            if service_date is not None:
                _parse_date(service_date)
            rows = list(self.config.delivery_confirmations.values())
            current_map: Dict[str, int] = {}
            held_map: Dict[str, set] = {}
            for row in rows:
                if row.confirmation_id not in current_map:
                    current_version = self._current_confirmation_version(
                        row.confirmation_id
                    )
                    current_map[row.confirmation_id] = current_version
                    held_map[row.confirmation_id] = self._held_versions(
                        row.confirmation_id
                    )
            views = [
                _confirmation_view(
                    row,
                    current_map[row.confirmation_id],
                    held_map[row.confirmation_id],
                )
                for row in rows
            ]
            if confirmation_id is not None:
                views = [v for v in views if v["confirmation_id"] == confirmation_id]
            if version is not None:
                views = [v for v in views if v["version"] == version]
            if exchange_id is not None:
                views = [v for v in views if v["exchange_id"] == exchange_id]
            if movement_id is not None:
                views = [v for v in views if v["movement_id"] == movement_id]
            if service_date is not None:
                views = [v for v in views if v["service_date"] == service_date]
            if leg is not None:
                views = [v for v in views if v["leg"] == leg]
            if current_only:
                views = [v for v in views if v["is_current"]]
            views.sort(key=lambda v: (v["confirmation_id"], v["version"]))
            return {"items": views, "total": len(views)}
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValueError as exc:
            return _error("VALIDATION_ERROR", str(exc), None)

    # -- tool: record receipt acceptance ---------------------------------
    @tool
    def record_clean_linen_receipt_acceptance(
        self,
        confirmation_id: str,
        confirmation_version: int,
        outcome: str,
        accepted_by: str,
        accepted_at: Optional[str] = None,
        accepted_cart_count: Optional[int] = None,
        accepted_weight_lb: Optional[float] = None,
        exception_reason: Optional[str] = None,
    ) -> dict:
        """Record the hospital's acceptance decision for a clean-linen delivery.

        The cited courier confirmation version must be the current held version and
        must be CLEAN_TO_SITE evidence; the confirmation itself is never modified.

        Args:
            confirmation_id: Courier confirmation business ID being accepted or
                disputed.
            confirmation_version: Exact courier confirmation version; must be the
                current held version for confirmation_id.
            outcome: ACCEPTED, ACCEPTED_WITH_EXCEPTION or REJECTED. Full ACCEPTED
                requires DELIVERED, condition OK, and courier and accepted cart
                counts equal to the cited current REQUESTED clean cart count.
            accepted_by: Printed name of the hospital coordinator recording the
                acceptance; non-empty and separate from the wire signed_by.
            accepted_at: ISO 8601 UTC acceptance time; omit to use the current
                time. Must be at or after delivery_event_time.
            accepted_cart_count: Integer cart count accepted >= 0; omit to use the
                courier cart_count.
            accepted_weight_lb: Decimal pounds accepted >= 0; omit to use the
                courier delivery_weight_lb. Stored unrounded with no tolerance.
            exception_reason: Non-empty reason required for ACCEPTED_WITH_EXCEPTION
                or REJECTED; omit or null for full ACCEPTED.

        Returns:
            The stored acceptance with acceptance_id, cart_count_variance,
            voided_at and void_reason null, and effective_status ACTIVE; use
            void_clean_linen_receipt_acceptance to retire a mistaken decision.
        """
        try:
            confirmation_id = _require_text(confirmation_id, "confirmation_id")
            confirmation_version = _require_int(
                confirmation_version, "confirmation_version", 1
            )
            accepted_by = _require_text(accepted_by, "accepted_by")
            if outcome not in ACCEPTANCE_OUTCOMES:
                raise _Refusal(
                    "INVALID_OUTCOME",
                    "outcome must be one of "
                    + ", ".join(ACCEPTANCE_OUTCOMES)
                    + ".",
                    "outcome",
                )
            key = f"{confirmation_id}:{confirmation_version}"
            conf = self.config.delivery_confirmations.get(key)
            if conf is None:
                raise _Refusal(
                    "CONFIRMATION_NOT_FOUND",
                    f"No delivery confirmation '{confirmation_id}' "
                    f"v{confirmation_version} is held.",
                    "confirmation_id",
                )
            current_version = self._current_confirmation_version(confirmation_id)
            if conf.version != current_version:
                raise _Refusal(
                    "CONFIRMATION_NOT_CURRENT",
                    f"confirmation '{confirmation_id}' v{confirmation_version} is not "
                    f"current (current version is {current_version}); record the "
                    f"acceptance against the current version.",
                    "confirmation_version",
                )
            if conf.leg != "CLEAN_TO_SITE":
                raise _Refusal(
                    "NOT_CLEAN_LEG",
                    f"confirmation '{confirmation_id}' v{confirmation_version} is "
                    f"{conf.leg}; clean-linen receipt acceptance requires "
                    f"CLEAN_TO_SITE evidence.",
                    "confirmation_id",
                )
            exchange_versions = self._all_exchange_versions(conf.exchange_id)
            cited = exchange_versions.get(conf.exchange_version)
            if cited is None or cited.local_state != "SENT":
                raise _Refusal(
                    "UNKNOWN_EXCHANGE_REFERENCE",
                    f"the confirmation cites exchange '{conf.exchange_id}' "
                    f"v{conf.exchange_version}, which is not a sent hospital exchange "
                    f"version.",
                    "confirmation_version",
                )
            current_sent = self._current_sent_version(conf.exchange_id)

            now = _now(self.config)
            if accepted_at is None:
                accepted_stamp = now
            else:
                accepted_stamp = _parse_instant(accepted_at)
            delivery_at = _parse_instant(conf.delivery_event_time)
            if accepted_stamp < delivery_at:
                raise _Refusal(
                    "ACCEPTED_AT_TOO_EARLY",
                    f"accepted_at must be at or after the delivery event time "
                    f"{conf.delivery_event_time}.",
                    "accepted_at",
                )
            if accepted_stamp > now:
                raise _Refusal(
                    "ACCEPTED_AT_IN_FUTURE",
                    f"accepted_at must not be later than the current time "
                    f"{_fmt_instant(now)}.",
                    "accepted_at",
                )

            cart_accepted = (
                conf.cart_count
                if accepted_cart_count is None
                else _require_int(accepted_cart_count, "accepted_cart_count", 0)
            )
            weight_accepted = (
                conf.delivery_weight_lb
                if accepted_weight_lb is None
                else float(_decimal(accepted_weight_lb, "accepted_weight_lb", "0"))
            )

            reason = exception_reason
            if reason is not None:
                reason = _require_text(reason, "exception_reason")

            if outcome == "ACCEPTED":
                if reason is not None:
                    raise _Refusal(
                        "EXCEPTION_REASON_NOT_ALLOWED",
                        "exception_reason must be omitted or null for a full "
                        "ACCEPTED outcome.",
                        "exception_reason",
                    )
                problems: List[str] = []
                if conf.status != "DELIVERED":
                    problems.append(f"confirmation status is {conf.status}")
                if conf.condition != "OK":
                    problems.append(f"condition is {conf.condition}")
                if conf.cart_count != cited.clean_cart_count_requested:
                    problems.append(
                        f"courier cart_count {conf.cart_count} differs from the "
                        f"requested clean carts {cited.clean_cart_count_requested}"
                    )
                if cart_accepted != cited.clean_cart_count_requested:
                    problems.append(
                        f"accepted_cart_count {cart_accepted} differs from the "
                        f"requested clean carts {cited.clean_cart_count_requested}"
                    )
                if cited.status != "REQUESTED":
                    problems.append(
                        f"the cited exchange version is {cited.status}"
                    )
                if current_sent is None or cited.version != current_sent.version:
                    problems.append(
                        f"the cited exchange version {cited.version} is not current"
                    )
                if problems:
                    raise _Refusal(
                        "ACCEPTED_EVIDENCE_MISMATCH",
                        "a full ACCEPTED outcome requires a current clean delivery "
                        "with condition OK and matching cart counts; recorded "
                        + "; ".join(problems)
                        + ". Record ACCEPTED_WITH_EXCEPTION or REJECTED with a "
                        "reason instead.",
                        "outcome",
                    )
            else:
                if reason is None:
                    raise _Refusal(
                        "EXCEPTION_REASON_REQUIRED",
                        f"exception_reason is required for outcome {outcome}.",
                        "exception_reason",
                    )

            acceptance_id, next_seq = self._next_acceptance_id()
            record = CleanLinenReceiptAcceptance(
                acceptance_id=acceptance_id,
                confirmation_id=conf.confirmation_id,
                confirmation_version=conf.version,
                exchange_id=conf.exchange_id,
                exchange_version=conf.exchange_version,
                service_date=conf.service_date,
                accepted_at=_fmt_instant(accepted_stamp),
                accepted_by=accepted_by,
                outcome=outcome,
                accepted_cart_count=cart_accepted,
                accepted_weight_lb=weight_accepted,
                cart_count_variance=cart_accepted - cited.clean_cart_count_requested,
                exception_reason=reason,
                voided_at=None,
                void_reason=None,
            )
            candidate = self.config.model_copy(deep=True)
            for existing in candidate.receipt_acceptances.values():
                if (
                    existing.confirmation_id == record.confirmation_id
                    and existing.confirmation_version == record.confirmation_version
                    and existing.voided_at is None
                ):
                    raise _Refusal(
                        "ACCEPTANCE_ALREADY_ACTIVE",
                        f"acceptance '{existing.acceptance_id}' is already active for "
                        f"confirmation '{confirmation_id}' v{confirmation_version}; "
                        f"void it before recording a replacement.",
                        "confirmation_id",
                    )
            candidate.receipt_acceptances[record.acceptance_id] = record
            candidate.acceptance_seq = next_seq
            self.config = candidate
            return _acceptance_view(record, current_version)
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValueError as exc:
            return _error("VALIDATION_ERROR", str(exc), None)

    # -- tool: void acceptance -------------------------------------------
    @tool
    def void_clean_linen_receipt_acceptance(
        self, acceptance_id: str, void_reason: str
    ) -> dict:
        """Retire a mistaken local acceptance so a corrected decision can be recorded.

        Args:
            acceptance_id: Local acceptance identifier to void.
            void_reason: Non-empty reason for voiding the acceptance; retained for
                later readback.

        Returns:
            The retired acceptance with voided_at set to the current time,
            void_reason retained, and effective_status VOIDED; the courier
            confirmation and exchange records are unchanged.
        """
        try:
            acceptance_id = _require_text(acceptance_id, "acceptance_id")
            void_reason = _require_text(void_reason, "void_reason")
            record = self.config.receipt_acceptances.get(acceptance_id)
            if record is None:
                raise _Refusal(
                    "ACCEPTANCE_NOT_FOUND",
                    f"No receipt acceptance '{acceptance_id}' is held.",
                    "acceptance_id",
                )
            if record.voided_at is not None:
                raise _Refusal(
                    "ACCEPTANCE_ALREADY_VOIDED",
                    f"acceptance '{acceptance_id}' was already voided at "
                    f"{record.voided_at}.",
                    "acceptance_id",
                )
            now = _now(self.config)
            updated = record.model_copy(
                update={"voided_at": _fmt_instant(now), "void_reason": void_reason}
            )
            candidate = self.config.model_copy(deep=True)
            candidate.receipt_acceptances[acceptance_id] = updated
            self.config = candidate
            return _acceptance_view(
                updated, self._current_confirmation_version(updated.confirmation_id)
            )
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValueError as exc:
            return _error("VALIDATION_ERROR", str(exc), None)

    # -- tool: list acceptances ------------------------------------------
    @tool
    def list_clean_linen_receipt_acceptances(
        self,
        acceptance_id: Optional[str] = None,
        confirmation_id: Optional[str] = None,
        confirmation_version: Optional[int] = None,
        exchange_id: Optional[str] = None,
        outcome: Optional[str] = None,
        effective_status: Optional[str] = None,
    ) -> dict:
        """Read local receipt acceptances and their current, superseded or voided state.

        Args:
            acceptance_id: Optional exact local acceptance ID filter.
            confirmation_id: Optional exact confirmation ID filter.
            confirmation_version: Optional exact confirmation version filter.
            exchange_id: Optional exact cited exchange ID filter.
            outcome: Optional outcome filter: ACCEPTED, ACCEPTED_WITH_EXCEPTION or
                REJECTED.
            effective_status: Optional effective-status filter: ACTIVE, SUPERSEDED
                or VOIDED.

        Returns:
            An object with items sorted by accepted_at then acceptance_id, each
            carrying all acceptance fields plus effective_status, and a total count.
        """
        try:
            if confirmation_version is not None:
                confirmation_version = _require_int(
                    confirmation_version, "confirmation_version", 1
                )
            if outcome is not None and outcome not in ACCEPTANCE_OUTCOMES:
                raise _Refusal(
                    "INVALID_FILTER",
                    "outcome filter must be one of "
                    + ", ".join(ACCEPTANCE_OUTCOMES)
                    + ".",
                    "outcome",
                )
            if effective_status is not None and effective_status not in EFFECTIVE_STATUSES:
                raise _Refusal(
                    "INVALID_FILTER",
                    "effective_status filter must be one of "
                    + ", ".join(EFFECTIVE_STATUSES)
                    + ".",
                    "effective_status",
                )
            views = [
                _acceptance_view(
                    row, self._current_confirmation_version(row.confirmation_id)
                )
                for row in self.config.receipt_acceptances.values()
            ]
            if acceptance_id is not None:
                views = [v for v in views if v["acceptance_id"] == acceptance_id]
            if confirmation_id is not None:
                views = [v for v in views if v["confirmation_id"] == confirmation_id]
            if confirmation_version is not None:
                views = [
                    v for v in views if v["confirmation_version"] == confirmation_version
                ]
            if exchange_id is not None:
                views = [v for v in views if v["exchange_id"] == exchange_id]
            if outcome is not None:
                views = [v for v in views if v["outcome"] == outcome]
            if effective_status is not None:
                views = [
                    v for v in views if v["effective_status"] == effective_status
                ]
            views.sort(key=lambda v: (v["accepted_at"], v["acceptance_id"]))
            return {"items": views, "total": len(views)}
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValueError as exc:
            return _error("VALIDATION_ERROR", str(exc), None)


TOOL_CLASS = HarborviewHospital
