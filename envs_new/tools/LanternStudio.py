"""Lantern Studio account-director console for Cobalt Ledger campaign CL-2026-Q4.

The console owns campaign plans, creative briefs, media orders and performance
reviews for the Close Faster Demand campaign, and imports client decisions, the
final cleared creative package, delivery reports, lead-outcome reports and
campaign decisions through the declared handoffs.
"""

from __future__ import annotations

import functools
import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata is normally present
    from zoneinfo import ZoneInfo

    _NEW_YORK = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _NEW_YORK = None


# --------------------------------------------------------------------------- #
# Shared constants
# --------------------------------------------------------------------------- #

AGENCY_ID = "AGY-0031"
CLIENT_ID = "CBL-0142"
CAMPAIGN_ID = "CL-2026-Q4"
PLAN_ID = "CL-2026-Q4-PLAN"
SEGMENT_ID = "AUD-NE-MFG-01"
PACKAGE_ID = "CP-2026-0914"
MEDIA_ORDER_ID = "MO-2026-0902"
CREATIVE_PACKAGE_REF = "CP-2026-0914"
CAMPAIGN_NAME = "Close Faster Demand Campaign"
FLIGHT_START = "2026-09-08"
FLIGHT_END = "2026-11-20"

PLAN_DECISION_DUE = "2026-08-27T17:00:00Z"
CREATIVE_BRIEF_DUE = "2026-09-01T17:00:00Z"
REVIEW_DECISION_DUE = "2026-09-04T17:00:00Z"

OPENING_INSTANT = "2026-08-24T13:00:00Z"

CHANNEL_ASSET = {
    "PAID_SOCIAL_IMAGE": "PAID_SOCIAL",
    "PAID_SEARCH_RESPONSIVE": "PAID_SEARCH",
}
ASSET_ASPECT = {
    "PAID_SOCIAL_IMAGE": "1:1",
    "PAID_SEARCH_RESPONSIVE": "1.91:1",
}

_CENT = Decimal("0.01")


# --------------------------------------------------------------------------- #
# Helpers: errors, parsing, money
# --------------------------------------------------------------------------- #


class _Refuse(Exception):
    """Internal refusal carrying the shared error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message}}
        if field is not None:
            self.payload["error"]["field"] = field


def _guarded(fn):
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except _Refuse as exc:
            return exc.payload

    return wrapper


def _text(value, field, allow_empty=False):
    if not isinstance(value, str):
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be a string.", field)
    if not allow_empty and not value.strip():
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _to_int(value, field, minimum=None):
    if isinstance(value, bool):
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be an integer, not a boolean.", field)
    if isinstance(value, int):
        number = value
    elif isinstance(value, float) and value.is_integer():
        number = int(value)
    else:
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if minimum is not None and number < minimum:
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be at least {minimum}; got {number}.", field)
    return number


def _to_decimal(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be a number.", field)
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise _Refuse("INVALID_ARGUMENT", f"{field} is not a usable number.", field)
    if not number.is_finite():
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    if abs(number) >= Decimal("1000000000000"):
        raise _Refuse("INVALID_AMOUNT", f"{field} is outside the supported USD range.", field)
    return number


def _to_money(value, field):
    number = _to_decimal(value, field)
    try:
        quantized = number.quantize(_CENT)
    except InvalidOperation:
        raise _Refuse("INVALID_AMOUNT", f"{field} is outside the supported USD range.", field)
    if quantized != number:
        raise _Refuse(
            "INVALID_AMOUNT",
            f"{field} must be a USD amount with at most two fraction digits; got {value}.",
            field,
        )
    return quantized


def _money_out(number):
    return float(number.quantize(_CENT))


def _money_key(value):
    try:
        return str(_to_money(value, "amount"))
    except _Refuse:
        return repr(value)


def _parse_instant(value, field):
    if not isinstance(value, str) or not value.strip():
        raise _Refuse("INVALID_INSTANT", f"{field} must be a timezone-aware ISO 8601 instant.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refuse("INVALID_INSTANT", f"{field} is not a valid ISO 8601 instant: {value!r}.", field)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refuse(
            "INVALID_INSTANT",
            f"{field} must carry a timezone offset, for example 2026-08-24T13:00:00Z.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _safe_instant(value):
    try:
        return _parse_instant(value, "instant")
    except _Refuse:
        return datetime.min.replace(tzinfo=timezone.utc)


def _parse_date(value, field):
    if not isinstance(value, str):
        raise _Refuse("INVALID_DATE", f"{field} must be a YYYY-MM-DD calendar date.", field)
    text = value.strip()
    try:
        if len(text) != 10 or text[4] != "-" or text[7] != "-":
            raise ValueError
        return date.fromisoformat(text)
    except ValueError:
        raise _Refuse("INVALID_DATE", f"{field} must be a valid YYYY-MM-DD calendar date; got {value!r}.", field)


def _local_date(instant: datetime) -> date:
    if _NEW_YORK is not None:
        return instant.astimezone(_NEW_YORK).date()
    utc = instant.astimezone(timezone.utc)
    year = utc.year

    def _nth_sunday(month, earliest):
        probe = date(year, month, earliest)
        while probe.weekday() != 6:
            probe += timedelta(days=1)
        return probe

    dst_start = _nth_sunday(3, 8)
    dst_end = _nth_sunday(11, 1)
    offset = -4 if dst_start <= utc.date() < dst_end else -5
    return (utc + timedelta(hours=offset)).date()


def _vkey(business_id, version) -> str:
    return f"{business_id}#{version}"


def _versions(collection, id_attr, version_attr, business_id):
    return sorted(
        (row for row in collection.values() if getattr(row, id_attr) == business_id),
        key=lambda row: getattr(row, version_attr),
    )


def _highest_version(collection, id_attr, version_attr, business_id) -> int:
    rows = _versions(collection, id_attr, version_attr, business_id)
    return getattr(rows[-1], version_attr) if rows else 0


def _manifest_key(manifest) -> tuple:
    return tuple(
        (item.asset_id, item.asset_type, item.file_name, item.asset_url) for item in manifest
    )


def _lines_key(lines) -> tuple:
    return tuple((line.channel, _money_key(line.budget), _money_key(line.daily_cap)) for line in lines)


# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #


class ReferenceRow(BaseModel):
    reference_id: str = Field(description="Static shared reference identifier.")
    reference_type: Literal[
        "AGENCY",
        "CLIENT",
        "CAMPAIGN",
        "AUDIENCE_SEGMENT_IDENTITY",
        "CREATIVE_PACKAGE",
        "MEDIA_ORDER",
        "CLEARANCE_REVIEWER",
        "AD_ACCOUNT",
        "CRM_INSTANCE",
    ] = Field(description="Kind of shared reference row.")
    display_name: str = Field(description="Human readable name of the reference row.")


class PlanChannel(BaseModel):
    channel: Literal["PAID_SEARCH", "PAID_SOCIAL"] = Field(description="Paid channel of this allocation.")
    budget: float = Field(description="Channel budget in USD with two fraction digits.", ge=0)


class OrderLine(BaseModel):
    channel: Literal["PAID_SEARCH", "PAID_SOCIAL"] = Field(description="Paid channel of this order line.")
    budget: float = Field(description="Line budget in USD with two fraction digits.", ge=0)
    daily_cap: float = Field(description="Agency pacing instruction in USD per day.", ge=0)


class AssetRef(BaseModel):
    asset_id: str = Field(description="Asset identifier from the cleared package manifest.")
    asset_type: Literal["PAID_SOCIAL_IMAGE", "PAID_SEARCH_RESPONSIVE"] = Field(
        description="Creative asset type."
    )
    file_name: str = Field(description="Asset file name.")
    asset_url: str = Field(description="Asset location URL.")


class BriefDeliverable(BaseModel):
    asset_type: Literal["PAID_SOCIAL_IMAGE", "PAID_SEARCH_RESPONSIVE"] = Field(
        description="Requested creative asset type."
    )
    quantity: int = Field(description="Number of assets requested; positive at export.", ge=0)
    aspect_ratio: str = Field(description="Requested aspect ratio, 1:1 or 1.91:1.")


class PlanDraftPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: str = Field(description="Stable plan business ID.")
    campaign_id: str = Field(description="Campaign business ID.")
    client_id: str = Field(description="Client business ID.")
    campaign_name: str = Field(description="Campaign name.")
    objective: Literal["QUALIFIED_DEMO"] = Field(description="Campaign objective.")
    flight_start: str = Field(description="America/New_York calendar date YYYY-MM-DD.")
    flight_end: str = Field(description="America/New_York calendar date YYYY-MM-DD.")
    currency: Literal["USD"] = Field(description="Currency; USD.")
    total_budget: float = Field(description="Total authorized budget in USD.")
    audience_segment_id: str = Field(description="Client-owned audience segment identity.")
    channels: List[PlanChannel] = Field(default_factory=list, description="Channel allocations.")
    status: Literal["SENT", "WITHDRAWN"] = Field(description="Intended wire status.")


class BriefDraftPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brief_id: str = Field(description="Stable creative-brief business ID.")
    campaign_id: str = Field(description="Campaign business ID.")
    plan_id: str = Field(description="Plan business ID the brief answers.")
    plan_version: int = Field(description="Exact plan version cited for flight and channels.", ge=1)
    audience_segment_id: str = Field(description="Client-owned audience segment identity.")
    deliverables: List[BriefDeliverable] = Field(default_factory=list, description="Requested assets.")
    key_message: str = Field(description="Primary campaign message.")
    mandatory_disclosure: str = Field(description="Disclosure text clearance will require.")
    due_at: str = Field(description="Timezone-aware ISO 8601 production due instant.")
    status: Literal["SENT", "WITHDRAWN"] = Field(description="Intended wire status.")


class MediaOrderDraftPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_order_id: str = Field(description="Stable media-order business ID.")
    campaign_id: str = Field(description="Campaign business ID.")
    plan_id: str = Field(description="Plan business ID cited.")
    plan_version: int = Field(description="Exact plan version cited.", ge=1)
    client_id: str = Field(description="Client business ID.")
    segment_id: str = Field(description="Client-owned audience segment identity.")
    segment_version: int = Field(description="Operator-declared audience segment version.", ge=1)
    creative_package_id: str = Field(description="Cleared creative package business ID.")
    creative_package_version: int = Field(description="Exact creative package version cited.", ge=1)
    flight_start: str = Field(description="America/New_York calendar date YYYY-MM-DD.")
    flight_end: str = Field(description="America/New_York calendar date YYYY-MM-DD.")
    currency: Literal["USD"] = Field(description="Currency; USD.")
    total_budget: float = Field(description="Total order budget in USD.")
    lines: List[OrderLine] = Field(default_factory=list, description="Per-channel order lines.")
    asset_manifest: List[AssetRef] = Field(default_factory=list, description="Transcribed asset manifest.")
    status: Literal["ACTIVE", "PAUSED", "ENDED", "WITHDRAWN"] = Field(description="Intended wire status.")


class PerformanceReviewDraftPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    performance_review_id: str = Field(description="Stable performance-review business ID.")
    campaign_id: str = Field(description="Campaign business ID.")
    plan_id: str = Field(description="Plan business ID cited.")
    plan_version: int = Field(description="Exact plan version whose flight bounds the period.", ge=1)
    period_start: str = Field(description="America/New_York calendar date YYYY-MM-DD.")
    period_end: str = Field(description="America/New_York calendar date YYYY-MM-DD.")
    delivery_report_id: str = Field(description="Held delivery-report ID cited for spend.")
    delivery_report_version: int = Field(description="Exact held delivery-report version.", ge=1)
    outcome_report_id: str = Field(description="Held lead-outcome-report ID cited.")
    outcome_report_version: int = Field(description="Exact held lead-outcome-report version.", ge=1)
    currency: Literal["USD"] = Field(description="Currency; USD.")
    recommendation: Literal[
        "CONTINUE",
        "REALLOCATE_TO_PAID_SEARCH",
        "REALLOCATE_TO_PAID_SOCIAL",
        "PAUSE",
        "END",
    ] = Field(description="Agency recommendation.")
    recommendation_detail: str = Field(description="Free-text professional judgement.")
    status: Literal["SENT", "WITHDRAWN"] = Field(description="Intended wire status.")


class CampaignPlan(BaseModel):
    plan_id: str = Field(description="Stable plan business ID.")
    plan_version: int = Field(description="Positive version; highest version is current.", ge=1)
    predecessor_version: Optional[int] = Field(
        default=None, description="Prior plan version; null only at version 1."
    )
    campaign_id: str = Field(description="Campaign business ID.")
    client_id: str = Field(description="Client business ID.")
    campaign_name: str = Field(description="Campaign name.")
    objective: Literal["QUALIFIED_DEMO"] = Field(description="Campaign objective.")
    flight_start: str = Field(description="America/New_York calendar date YYYY-MM-DD.")
    flight_end: str = Field(description="America/New_York calendar date YYYY-MM-DD.")
    currency: Literal["USD"] = Field(description="Currency; USD.")
    total_budget: float = Field(description="Total authorized budget in USD.", ge=0)
    audience_segment_id: str = Field(description="Client-owned audience segment identity.")
    channels: List[PlanChannel] = Field(default_factory=list, description="Channel allocations.")
    status: Literal["SENT", "WITHDRAWN"] = Field(description="Wire status SENT or WITHDRAWN.")
    submitted_at: str = Field(description="Instant assigned by export_campaign_plan.")
    is_current: bool = Field(default=False, description="True for the highest plan version.")
    authorized: bool = Field(
        default=False,
        description="True when this exact plan version carries the current APPROVED plan decision.",
    )


class PlanDecision(BaseModel):
    decision_id: str = Field(description="Stable plan-decision business ID.")
    decision_version: int = Field(description="Positive version; highest current version wins.", ge=1)
    predecessor_version: Optional[int] = Field(
        default=None, description="Prior decision version; null only at version 1."
    )
    plan_id: str = Field(description="Plan business ID being decided.")
    plan_version: int = Field(description="Exact plan version decided.", ge=1)
    decision: Literal["APPROVED", "CHANGES_REQUESTED", "REJECTED", "WITHDRAWN"] = Field(
        description="Client plan decision."
    )
    decided_at: str = Field(description="Timezone-aware ISO 8601 decision instant.")
    decided_by: str = Field(description="Source decision authority.")
    notes: str = Field(description="Source notes; may be empty, never null.")
    status: Literal["CURRENT", "SUPERSEDED"] = Field(description="Received wire status.")
    is_current: bool = Field(default=False, description="True for the one current decision for the plan.")
    late_received: bool = Field(
        default=False, description="True when decided_at falls after the plan decision due instant."
    )


class CreativeBrief(BaseModel):
    brief_id: str = Field(description="Stable creative-brief business ID.")
    brief_version: int = Field(description="Positive version; highest version is current.", ge=1)
    predecessor_version: Optional[int] = Field(
        default=None, description="Prior brief version; null only at version 1."
    )
    campaign_id: str = Field(description="Campaign business ID.")
    plan_id: str = Field(description="Plan business ID.")
    plan_version: int = Field(description="Sent plan version cited.", ge=1)
    audience_segment_id: str = Field(description="Client-owned audience segment identity.")
    deliverables: List[BriefDeliverable] = Field(default_factory=list, description="Requested assets.")
    key_message: str = Field(description="Primary campaign message.")
    mandatory_disclosure: str = Field(description="Disclosure text clearance will require.")
    due_at: str = Field(description="Timezone-aware ISO 8601 production due instant.")
    status: Literal["SENT", "WITHDRAWN"] = Field(description="Wire status SENT or WITHDRAWN.")
    sent_at: str = Field(description="Instant assigned by export_creative_brief.")
    is_current: bool = Field(default=False, description="True for the highest brief version.")
    late_submission: bool = Field(default=False, description="True when sent_at is after due_at.")


class FinalCreativePackage(BaseModel):
    package_id: str = Field(description="Stable package business ID.")
    package_version: int = Field(description="Positive version; highest version is current.", ge=1)
    predecessor_version: Optional[int] = Field(
        default=None, description="Prior package version; null only at version 1."
    )
    brief_id: str = Field(description="Creative brief ID the package answers.")
    brief_version: int = Field(description="Exact creative brief version answered.", ge=1)
    campaign_id: str = Field(description="Campaign business ID.")
    audience_segment_id: str = Field(description="Client-owned audience segment identity.")
    review_id: str = Field(description="ClearSign review ID embedded as clearance evidence.")
    review_version: int = Field(description="Embedded review version.", ge=1)
    review_decision: Literal["APPROVED", "CHANGES_REQUIRED", "REJECTED", "WITHDRAWN"] = Field(
        description="Embedded clearance decision; only APPROVED is eligible for a new order."
    )
    asset_count: int = Field(description="Must equal the manifest length.", ge=0)
    asset_manifest: List[AssetRef] = Field(default_factory=list, description="Cleared asset manifest.")
    approved_at: Optional[str] = Field(default=None, description="Approval instant; required when FINAL.")
    status: Literal["FINAL", "SUPERSEDED", "WITHDRAWN"] = Field(description="Received wire status.")
    is_current: bool = Field(default=False, description="True for the highest package version.")
    late_clearance: bool = Field(
        default=False, description="True when approved_at falls after the first review decision due instant."
    )


class MediaOrder(BaseModel):
    media_order_id: str = Field(description="Stable order business ID.")
    media_order_version: int = Field(description="Positive version; highest version is current.", ge=1)
    predecessor_version: Optional[int] = Field(
        default=None, description="Prior order version; null only at version 1."
    )
    campaign_id: str = Field(description="Campaign business ID.")
    plan_id: str = Field(description="Plan business ID cited.")
    plan_version: int = Field(description="Exact plan version cited.", ge=1)
    client_id: str = Field(description="Client business ID.")
    segment_id: str = Field(description="Client-owned audience segment identity.")
    segment_version: int = Field(description="Operator-declared audience segment version.", ge=1)
    creative_package_id: str = Field(description="Cleared creative package business ID.")
    creative_package_version: int = Field(description="Exact package version cited.", ge=1)
    flight_start: str = Field(description="America/New_York calendar date YYYY-MM-DD.")
    flight_end: str = Field(description="America/New_York calendar date YYYY-MM-DD.")
    currency: Literal["USD"] = Field(description="Currency; USD.")
    total_budget: float = Field(description="Total order budget in USD.", ge=0)
    lines: List[OrderLine] = Field(default_factory=list, description="Per-channel order lines.")
    asset_manifest: List[AssetRef] = Field(default_factory=list, description="Transcribed asset manifest.")
    status: Literal["ACTIVE", "PAUSED", "ENDED", "WITHDRAWN"] = Field(description="Wire status.")
    submitted_at: str = Field(description="Instant assigned by export_media_order.")
    is_current: bool = Field(default=False, description="True for the highest order version.")


class DeliveryReport(BaseModel):
    report_id: str = Field(description="Stable delivery-report business ID.")
    report_version: int = Field(description="Positive version; highest version is current.", ge=1)
    predecessor_version: Optional[int] = Field(
        default=None, description="Prior report version; null only at version 1."
    )
    campaign_id: str = Field(description="Campaign business ID.")
    media_order_id: str = Field(description="Held media-order business ID.")
    media_order_version: int = Field(description="Exact held media-order version.", ge=1)
    period_start: str = Field(description="Inclusive America/New_York date YYYY-MM-DD.")
    period_end: str = Field(description="Inclusive America/New_York date YYYY-MM-DD.")
    currency: Literal["USD"] = Field(description="Currency; USD.")
    impressions: int = Field(description="Non-negative impression count.", ge=0)
    clicks: int = Field(description="Non-negative click count.", ge=0)
    spend: float = Field(description="Confirmed USD spend with two fraction digits.", ge=0)
    leads: int = Field(description="Non-negative platform lead count.", ge=0)
    status: Literal["FINAL", "CORRECTED"] = Field(description="Received wire status.")
    generated_at: str = Field(description="Timezone-aware ISO 8601 generation instant.")
    is_current: bool = Field(default=False, description="True for the highest report version.")
    flags: List[str] = Field(default_factory=list, description="Local anomaly codes; never a refusal.")


class LeadOutcomeReport(BaseModel):
    outcome_report_id: str = Field(description="Stable outcome-report business ID.")
    outcome_report_version: int = Field(description="Positive version; highest current version wins.", ge=1)
    predecessor_version: Optional[int] = Field(
        default=None, description="Prior report version; null only at version 1."
    )
    campaign_id: str = Field(description="Campaign business ID.")
    media_order_id: str = Field(description="Held media-order business ID.")
    media_order_version: int = Field(description="Exact held media-order version.", ge=1)
    period_start: str = Field(description="Inclusive America/New_York date YYYY-MM-DD.")
    period_end: str = Field(description="Inclusive America/New_York date YYYY-MM-DD.")
    leads_received: int = Field(description="Non-negative CRM-imported lead count.", ge=0)
    leads_contacted: int = Field(description="Non-negative contacted lead count.", ge=0)
    qualified: int = Field(description="Non-negative qualified lead count.", ge=0)
    disqualified: int = Field(description="Non-negative disqualified lead count.", ge=0)
    converted: int = Field(description="Non-negative converted lead count.", ge=0)
    status: Literal["CURRENT", "SUPERSEDED"] = Field(description="Received wire status.")
    generated_at: str = Field(description="Timezone-aware ISO 8601 generation instant.")
    is_current: bool = Field(default=False, description="True for the current version of this report.")
    consistency_flags: List[str] = Field(
        default_factory=list, description="Local funnel anomaly codes; never a refusal."
    )


class PerformanceReview(BaseModel):
    performance_review_id: str = Field(description="Stable performance-review business ID.")
    performance_review_version: int = Field(description="Positive version; highest is current.", ge=1)
    predecessor_version: Optional[int] = Field(
        default=None, description="Prior review version; null only at version 1."
    )
    campaign_id: str = Field(description="Campaign business ID.")
    plan_id: str = Field(description="Plan business ID cited.")
    plan_version: int = Field(description="Exact plan version cited.", ge=1)
    period_start: str = Field(description="America/New_York calendar date YYYY-MM-DD.")
    period_end: str = Field(description="America/New_York calendar date YYYY-MM-DD.")
    delivery_report_id: str = Field(description="Held delivery-report ID cited for spend.")
    delivery_report_version: int = Field(description="Exact delivery-report version cited.", ge=1)
    outcome_report_id: str = Field(description="Held lead-outcome-report ID cited.")
    outcome_report_version: int = Field(description="Exact lead-outcome-report version cited.", ge=1)
    currency: Literal["USD"] = Field(description="Currency; USD.")
    cost_per_qualified_lead: Optional[float] = Field(
        default=None,
        description="Derived USD CPQL rounded half-up to two decimals; null only when qualified is zero.",
    )
    recommendation: Literal[
        "CONTINUE",
        "REALLOCATE_TO_PAID_SEARCH",
        "REALLOCATE_TO_PAID_SOCIAL",
        "PAUSE",
        "END",
    ] = Field(description="Agency recommendation.")
    recommendation_detail: str = Field(description="Free-text professional judgement.")
    status: Literal["SENT", "WITHDRAWN"] = Field(description="Wire status SENT or WITHDRAWN.")
    submitted_at: str = Field(description="Instant assigned by export_performance_review.")
    is_current: bool = Field(default=False, description="True for the highest review version.")


class CampaignDecision(BaseModel):
    decision_id: str = Field(description="Stable campaign-decision business ID.")
    decision_version: int = Field(description="Positive version; highest current version wins.", ge=1)
    predecessor_version: Optional[int] = Field(
        default=None, description="Prior decision version; null only at version 1."
    )
    campaign_id: str = Field(description="Campaign business ID.")
    performance_review_id: str = Field(description="Held performance-review ID decided.")
    performance_review_version: int = Field(description="Exact review version decided.", ge=1)
    decision: Literal["CONTINUE", "PAUSE", "REVISE", "END"] = Field(description="Client campaign decision.")
    approved_budget_change: float = Field(
        description="Signed USD budget delta with two fraction digits."
    )
    currency: Literal["USD"] = Field(description="Currency; USD.")
    decided_at: str = Field(description="Timezone-aware ISO 8601 decision instant.")
    decided_by: str = Field(description="Source decision authority.")
    notes: str = Field(description="Source notes; may be empty, never null.")
    status: Literal["CURRENT", "SUPERSEDED"] = Field(description="Received wire status.")
    is_current: bool = Field(default=False, description="True for the one current decision for the campaign.")
    actionable: bool = Field(
        default=False,
        description="True when the decision is current and its named review version is current and SENT.",
    )


DraftPayload = Union[
    PlanDraftPayload,
    BriefDraftPayload,
    MediaOrderDraftPayload,
    PerformanceReviewDraftPayload,
]


class Draft(BaseModel):
    draft_id: str = Field(description="Local draft identifier.")
    draft_type: Literal["PLAN", "BRIEF", "MEDIA_ORDER", "PERFORMANCE_REVIEW"] = Field(
        description="Kind of wire object this draft will become."
    )
    payload: DraftPayload = Field(description="Type-specific candidate field values.")
    created_at: str = Field(description="Instant when the draft was created.")
    updated_at: str = Field(description="Instant of the latest save.")


DEFAULT_REFERENCE_ROWS = [
    {"reference_id": AGENCY_ID, "reference_type": "AGENCY", "display_name": "Lantern Studio"},
    {"reference_id": CLIENT_ID, "reference_type": "CLIENT", "display_name": "Cobalt Ledger, Inc."},
    {"reference_id": CAMPAIGN_ID, "reference_type": "CAMPAIGN", "display_name": CAMPAIGN_NAME},
    {
        "reference_id": SEGMENT_ID,
        "reference_type": "AUDIENCE_SEGMENT_IDENTITY",
        "display_name": "New England Manufacturing Finance Directors",
    },
    {
        "reference_id": PACKAGE_ID,
        "reference_type": "CREATIVE_PACKAGE",
        "display_name": "Close Faster creative package",
    },
    {
        "reference_id": MEDIA_ORDER_ID,
        "reference_type": "MEDIA_ORDER",
        "display_name": "MO-2026-0902 media order",
    },
    {"reference_id": "REV-014", "reference_type": "CLEARANCE_REVIEWER", "display_name": "ClearSign"},
    {"reference_id": "MADS-CBL-0142", "reference_type": "AD_ACCOUNT", "display_name": "MeridianAds account"},
    {"reference_id": "CRM-CBL-0142", "reference_type": "CRM_INSTANCE", "display_name": "Cobalt CRM instance"},
]


def _default_reference_rows() -> Dict[str, ReferenceRow]:
    return {row["reference_id"]: ReferenceRow(**row) for row in DEFAULT_REFERENCE_ROWS}


def _default_plans() -> Dict[str, CampaignPlan]:
    plan = CampaignPlan(
        plan_id=PLAN_ID,
        plan_version=1,
        predecessor_version=None,
        campaign_id=CAMPAIGN_ID,
        client_id=CLIENT_ID,
        campaign_name=CAMPAIGN_NAME,
        objective="QUALIFIED_DEMO",
        flight_start=FLIGHT_START,
        flight_end=FLIGHT_END,
        currency="USD",
        total_budget=85000.0,
        audience_segment_id=SEGMENT_ID,
        channels=[
            PlanChannel(channel="PAID_SEARCH", budget=30000.0),
            PlanChannel(channel="PAID_SOCIAL", budget=55000.0),
        ],
        status="SENT",
        submitted_at=OPENING_INSTANT,
        is_current=True,
        authorized=False,
    )
    return {_vkey(PLAN_ID, 1): plan}


class LanternStudioModel(BaseModel):
    """Complete Lantern Studio state."""

    current_time: str = Field(
        default="2026-08-24T13:00:00+00:00",
        description="Runtime clock; every tool stamps new records from this instant.",
    )
    reference_rows: Dict[str, ReferenceRow] = Field(
        default_factory=_default_reference_rows, description="Static shared reference rows."
    )
    plans: Dict[str, CampaignPlan] = Field(default_factory=_default_plans, description="Campaign plan versions.")
    plan_decisions: Dict[str, PlanDecision] = Field(
        default_factory=dict, description="Received CobaltLedger plan decision versions."
    )
    creative_briefs: Dict[str, CreativeBrief] = Field(
        default_factory=dict, description="Exported creative brief versions."
    )
    final_creative_packages: Dict[str, FinalCreativePackage] = Field(
        default_factory=dict, description="Received final cleared creative package versions."
    )
    media_orders: Dict[str, MediaOrder] = Field(default_factory=dict, description="Exported media order versions.")
    delivery_reports: Dict[str, DeliveryReport] = Field(
        default_factory=dict, description="Received MeridianAds delivery report versions."
    )
    lead_outcome_reports: Dict[str, LeadOutcomeReport] = Field(
        default_factory=dict, description="Received CobaltCRM lead outcome report versions."
    )
    performance_reviews: Dict[str, PerformanceReview] = Field(
        default_factory=dict, description="Exported performance review versions."
    )
    campaign_decisions: Dict[str, CampaignDecision] = Field(
        default_factory=dict, description="Received CobaltLedger campaign decision versions."
    )
    drafts: Dict[str, Draft] = Field(default_factory=dict, description="Open local drafts.")
    draft_seq: int = Field(default=0, ge=0, description="Local draft id counter.")


# --------------------------------------------------------------------------- #
# Derived flags
# --------------------------------------------------------------------------- #


def _recompute_flags(cfg: LanternStudioModel) -> None:
    for attr, id_attr, version_attr in (
        ("plans", "plan_id", "plan_version"),
        ("creative_briefs", "brief_id", "brief_version"),
        ("final_creative_packages", "package_id", "package_version"),
        ("media_orders", "media_order_id", "media_order_version"),
        ("delivery_reports", "report_id", "report_version"),
        ("performance_reviews", "performance_review_id", "performance_review_version"),
    ):
        collection = getattr(cfg, attr)
        highest: Dict[str, int] = {}
        for row in collection.values():
            business_id = getattr(row, id_attr)
            version = getattr(row, version_attr)
            if version > highest.get(business_id, 0):
                highest[business_id] = version
        for row in collection.values():
            row.is_current = getattr(row, version_attr) == highest[getattr(row, id_attr)]

    current_outcome: Dict[str, int] = {}
    for row in cfg.lead_outcome_reports.values():
        if row.status != "CURRENT":
            continue
        if row.outcome_report_version > current_outcome.get(row.outcome_report_id, 0):
            current_outcome[row.outcome_report_id] = row.outcome_report_version
    for row in cfg.lead_outcome_reports.values():
        row.is_current = (
            row.status == "CURRENT"
            and row.outcome_report_version == current_outcome.get(row.outcome_report_id, 0)
        )

    selected_plan_decisions: Dict[str, tuple] = {}
    for row in cfg.plan_decisions.values():
        if row.status != "CURRENT":
            continue
        key = (row.decision_version, _safe_instant(row.decided_at), row.decision_id)
        if row.plan_id not in selected_plan_decisions or key > selected_plan_decisions[row.plan_id][0]:
            selected_plan_decisions[row.plan_id] = (key, row)
    for row in cfg.plan_decisions.values():
        selected = selected_plan_decisions.get(row.plan_id)
        row.is_current = bool(
            selected
            and selected[1].decision_id == row.decision_id
            and selected[1].decision_version == row.decision_version
        )
    for plan in cfg.plans.values():
        selected = selected_plan_decisions.get(plan.plan_id)
        plan.authorized = bool(
            selected
            and selected[1].decision == "APPROVED"
            and selected[1].plan_version == plan.plan_version
        )

    selected_campaign_decisions: Dict[str, tuple] = {}
    for row in cfg.campaign_decisions.values():
        if row.status != "CURRENT":
            continue
        key = (row.decision_version, _safe_instant(row.decided_at), row.decision_id)
        if (
            row.campaign_id not in selected_campaign_decisions
            or key > selected_campaign_decisions[row.campaign_id][0]
        ):
            selected_campaign_decisions[row.campaign_id] = (key, row)
    for row in cfg.campaign_decisions.values():
        selected = selected_campaign_decisions.get(row.campaign_id)
        row.is_current = bool(
            selected
            and selected[1].decision_id == row.decision_id
            and selected[1].decision_version == row.decision_version
        )
        review = cfg.performance_reviews.get(
            _vkey(row.performance_review_id, row.performance_review_version)
        )
        row.actionable = bool(
            row.is_current and review is not None and review.is_current and review.status == "SENT"
        )


# --------------------------------------------------------------------------- #
# Serializers
# --------------------------------------------------------------------------- #


def _plan_wire(row: CampaignPlan) -> dict:
    return {
        "plan_id": row.plan_id,
        "plan_version": row.plan_version,
        "predecessor_version": row.predecessor_version,
        "campaign_id": row.campaign_id,
        "client_id": row.client_id,
        "campaign_name": row.campaign_name,
        "objective": row.objective,
        "flight_start": row.flight_start,
        "flight_end": row.flight_end,
        "currency": row.currency,
        "total_budget": row.total_budget,
        "audience_segment_id": row.audience_segment_id,
        "channels": [channel.model_dump() for channel in row.channels],
        "status": row.status,
        "submitted_at": row.submitted_at,
    }


def _plan_row(row: CampaignPlan) -> dict:
    data = _plan_wire(row)
    data["is_current"] = row.is_current
    data["authorized"] = row.authorized
    return data


def _plan_decision_wire(row: PlanDecision) -> dict:
    return {
        "decision_id": row.decision_id,
        "decision_version": row.decision_version,
        "predecessor_version": row.predecessor_version,
        "plan_id": row.plan_id,
        "plan_version": row.plan_version,
        "decision": row.decision,
        "decided_at": row.decided_at,
        "decided_by": row.decided_by,
        "notes": row.notes,
        "status": row.status,
    }


def _plan_decision_row(row: PlanDecision) -> dict:
    data = _plan_decision_wire(row)
    data["is_current"] = row.is_current
    data["late_received"] = row.late_received
    return data


def _brief_wire(row: CreativeBrief) -> dict:
    return {
        "brief_id": row.brief_id,
        "brief_version": row.brief_version,
        "predecessor_version": row.predecessor_version,
        "campaign_id": row.campaign_id,
        "plan_id": row.plan_id,
        "plan_version": row.plan_version,
        "audience_segment_id": row.audience_segment_id,
        "deliverables": [item.model_dump() for item in row.deliverables],
        "key_message": row.key_message,
        "mandatory_disclosure": row.mandatory_disclosure,
        "due_at": row.due_at,
        "status": row.status,
        "sent_at": row.sent_at,
    }


def _brief_row(row: CreativeBrief) -> dict:
    data = _brief_wire(row)
    data["is_current"] = row.is_current
    data["late_submission"] = row.late_submission
    return data


def _package_wire(row: FinalCreativePackage) -> dict:
    return {
        "package_id": row.package_id,
        "package_version": row.package_version,
        "predecessor_version": row.predecessor_version,
        "brief_id": row.brief_id,
        "brief_version": row.brief_version,
        "campaign_id": row.campaign_id,
        "audience_segment_id": row.audience_segment_id,
        "review_id": row.review_id,
        "review_version": row.review_version,
        "review_decision": row.review_decision,
        "asset_count": row.asset_count,
        "asset_manifest": [item.model_dump() for item in row.asset_manifest],
        "approved_at": row.approved_at,
        "status": row.status,
    }


def _package_row(row: FinalCreativePackage) -> dict:
    data = _package_wire(row)
    data["is_current"] = row.is_current
    data["late_clearance"] = row.late_clearance
    return data


def _order_wire(row: MediaOrder) -> dict:
    return {
        "media_order_id": row.media_order_id,
        "media_order_version": row.media_order_version,
        "predecessor_version": row.predecessor_version,
        "campaign_id": row.campaign_id,
        "plan_id": row.plan_id,
        "plan_version": row.plan_version,
        "client_id": row.client_id,
        "segment_id": row.segment_id,
        "segment_version": row.segment_version,
        "creative_package_id": row.creative_package_id,
        "creative_package_version": row.creative_package_version,
        "flight_start": row.flight_start,
        "flight_end": row.flight_end,
        "currency": row.currency,
        "total_budget": row.total_budget,
        "lines": [line.model_dump() for line in row.lines],
        "asset_manifest": [item.model_dump() for item in row.asset_manifest],
        "status": row.status,
        "submitted_at": row.submitted_at,
    }


def _order_row(row: MediaOrder) -> dict:
    data = _order_wire(row)
    data["is_current"] = row.is_current
    return data


def _delivery_wire(row: DeliveryReport) -> dict:
    return {
        "report_id": row.report_id,
        "report_version": row.report_version,
        "predecessor_version": row.predecessor_version,
        "campaign_id": row.campaign_id,
        "media_order_id": row.media_order_id,
        "media_order_version": row.media_order_version,
        "period_start": row.period_start,
        "period_end": row.period_end,
        "currency": row.currency,
        "impressions": row.impressions,
        "clicks": row.clicks,
        "spend": row.spend,
        "leads": row.leads,
        "status": row.status,
        "generated_at": row.generated_at,
    }


def _delivery_row(row: DeliveryReport) -> dict:
    data = _delivery_wire(row)
    data["is_current"] = row.is_current
    data["flags"] = list(row.flags)
    return data


def _outcome_wire(row: LeadOutcomeReport) -> dict:
    return {
        "outcome_report_id": row.outcome_report_id,
        "outcome_report_version": row.outcome_report_version,
        "predecessor_version": row.predecessor_version,
        "campaign_id": row.campaign_id,
        "media_order_id": row.media_order_id,
        "media_order_version": row.media_order_version,
        "period_start": row.period_start,
        "period_end": row.period_end,
        "leads_received": row.leads_received,
        "leads_contacted": row.leads_contacted,
        "qualified": row.qualified,
        "disqualified": row.disqualified,
        "converted": row.converted,
        "status": row.status,
        "generated_at": row.generated_at,
    }


def _outcome_row(row: LeadOutcomeReport) -> dict:
    data = _outcome_wire(row)
    data["is_current"] = row.is_current
    data["consistency_flags"] = list(row.consistency_flags)
    return data


def _review_wire(row: PerformanceReview) -> dict:
    return {
        "performance_review_id": row.performance_review_id,
        "performance_review_version": row.performance_review_version,
        "predecessor_version": row.predecessor_version,
        "campaign_id": row.campaign_id,
        "plan_id": row.plan_id,
        "plan_version": row.plan_version,
        "period_start": row.period_start,
        "period_end": row.period_end,
        "delivery_report_id": row.delivery_report_id,
        "delivery_report_version": row.delivery_report_version,
        "outcome_report_id": row.outcome_report_id,
        "outcome_report_version": row.outcome_report_version,
        "currency": row.currency,
        "cost_per_qualified_lead": row.cost_per_qualified_lead,
        "recommendation": row.recommendation,
        "recommendation_detail": row.recommendation_detail,
        "status": row.status,
        "submitted_at": row.submitted_at,
    }


def _review_row(row: PerformanceReview) -> dict:
    data = _review_wire(row)
    data["is_current"] = row.is_current
    return data


def _campaign_decision_wire(row: CampaignDecision) -> dict:
    return {
        "decision_id": row.decision_id,
        "decision_version": row.decision_version,
        "predecessor_version": row.predecessor_version,
        "campaign_id": row.campaign_id,
        "performance_review_id": row.performance_review_id,
        "performance_review_version": row.performance_review_version,
        "decision": row.decision,
        "approved_budget_change": row.approved_budget_change,
        "currency": row.currency,
        "decided_at": row.decided_at,
        "decided_by": row.decided_by,
        "notes": row.notes,
        "status": row.status,
    }


def _campaign_decision_row(row: CampaignDecision) -> dict:
    data = _campaign_decision_wire(row)
    data["is_current"] = row.is_current
    data["actionable"] = row.actionable
    return data


def _draft_row(row: Draft) -> dict:
    return {
        "draft_id": row.draft_id,
        "draft_type": row.draft_type,
        "payload": row.payload.model_dump(),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


# --------------------------------------------------------------------------- #
# Nested input builders
# --------------------------------------------------------------------------- #


def _build_channels(items) -> List[PlanChannel]:
    if not isinstance(items, list) or not items:
        raise _Refuse(
            "INVALID_ARGUMENT",
            "channels must be a non-empty array of objects with channel and budget.",
            "channels",
        )
    built: List[PlanChannel] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise _Refuse("INVALID_ARGUMENT", f"channels[{index}] must be an object.", "channels")
        unknown = set(item) - {"channel", "budget"}
        if unknown:
            raise _Refuse(
                "INVALID_ARGUMENT",
                f"channels[{index}] has unsupported keys: {sorted(unknown)}.",
                "channels",
            )
        channel = item.get("channel")
        if channel not in ("PAID_SEARCH", "PAID_SOCIAL"):
            raise _Refuse(
                "INVALID_ARGUMENT",
                f"channels[{index}].channel must be PAID_SEARCH or PAID_SOCIAL; got {channel!r}.",
                "channels",
            )
        amount = _to_decimal(item.get("budget"), f"channels[{index}].budget")
        if amount < 0:
            raise _Refuse("INVALID_AMOUNT", f"channels[{index}].budget must not be negative.", "channels")
        built.append(PlanChannel(channel=channel, budget=float(amount)))
    return built


def _build_deliverables(items) -> List[BriefDeliverable]:
    if not isinstance(items, list) or not items:
        raise _Refuse(
            "INVALID_ARGUMENT",
            "deliverables must be a non-empty array of objects with asset_type, quantity and aspect_ratio.",
            "deliverables",
        )
    built: List[BriefDeliverable] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise _Refuse("INVALID_ARGUMENT", f"deliverables[{index}] must be an object.", "deliverables")
        unknown = set(item) - {"asset_type", "quantity", "aspect_ratio"}
        if unknown:
            raise _Refuse(
                "INVALID_ARGUMENT",
                f"deliverables[{index}] has unsupported keys: {sorted(unknown)}.",
                "deliverables",
            )
        asset_type = item.get("asset_type")
        if asset_type not in ("PAID_SOCIAL_IMAGE", "PAID_SEARCH_RESPONSIVE"):
            raise _Refuse(
                "INVALID_ARGUMENT",
                f"deliverables[{index}].asset_type must be PAID_SOCIAL_IMAGE or PAID_SEARCH_RESPONSIVE.",
                "deliverables",
            )
        quantity = _to_int(item.get("quantity"), f"deliverables[{index}].quantity", minimum=0)
        aspect = _text(item.get("aspect_ratio"), f"deliverables[{index}].aspect_ratio")
        built.append(
            BriefDeliverable(asset_type=asset_type, quantity=quantity, aspect_ratio=aspect)
        )
    return built


def _build_lines(items) -> List[OrderLine]:
    if not isinstance(items, list) or not items:
        raise _Refuse(
            "INVALID_ARGUMENT",
            "lines must be a non-empty array of objects with channel, budget and daily_cap.",
            "lines",
        )
    built: List[OrderLine] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise _Refuse("INVALID_ARGUMENT", f"lines[{index}] must be an object.", "lines")
        unknown = set(item) - {"channel", "budget", "daily_cap"}
        if unknown:
            raise _Refuse("INVALID_ARGUMENT", f"lines[{index}] has unsupported keys: {sorted(unknown)}.", "lines")
        channel = item.get("channel")
        if channel not in ("PAID_SEARCH", "PAID_SOCIAL"):
            raise _Refuse(
                "INVALID_ARGUMENT",
                f"lines[{index}].channel must be PAID_SEARCH or PAID_SOCIAL; got {channel!r}.",
                "lines",
            )
        budget = _to_decimal(item.get("budget"), f"lines[{index}].budget")
        cap = _to_decimal(item.get("daily_cap"), f"lines[{index}].daily_cap")
        if budget < 0:
            raise _Refuse("INVALID_AMOUNT", f"lines[{index}].budget must not be negative.", "lines")
        if cap < 0:
            raise _Refuse("INVALID_AMOUNT", f"lines[{index}].daily_cap must not be negative.", "lines")
        built.append(OrderLine(channel=channel, budget=float(budget), daily_cap=float(cap)))
    return built


def _build_manifest(items, field="asset_manifest", allow_empty=False) -> List[AssetRef]:
    if not isinstance(items, list):
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be an array of asset objects.", field)
    if not allow_empty and not items:
        raise _Refuse("INVALID_ARGUMENT", f"{field} must contain at least one asset.", field)
    built: List[AssetRef] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise _Refuse("INVALID_ARGUMENT", f"{field}[{index}] must be an object.", field)
        unknown = set(item) - {"asset_id", "asset_type", "file_name", "asset_url"}
        if unknown:
            raise _Refuse(
                "INVALID_ARGUMENT", f"{field}[{index}] has unsupported keys: {sorted(unknown)}.", field
            )
        asset_type = item.get("asset_type")
        if asset_type not in ("PAID_SOCIAL_IMAGE", "PAID_SEARCH_RESPONSIVE"):
            raise _Refuse(
                "INVALID_ARGUMENT",
                f"{field}[{index}].asset_type must be PAID_SOCIAL_IMAGE or PAID_SEARCH_RESPONSIVE.",
                field,
            )
        built.append(
            AssetRef(
                asset_id=_text(item.get("asset_id"), f"{field}[{index}].asset_id"),
                asset_type=asset_type,
                file_name=_text(item.get("file_name"), f"{field}[{index}].file_name"),
                asset_url=_text(item.get("asset_url"), f"{field}[{index}].asset_url"),
            )
        )
    return built


# --------------------------------------------------------------------------- #
# Authoring policy
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": [
        "/plans",
        "/plan_decisions",
        "/creative_briefs",
        "/final_creative_packages",
        "/media_orders",
        "/delivery_reports",
        "/lead_outcome_reports",
        "/performance_reviews",
        "/campaign_decisions",
        "/drafts",
        "/draft_seq",
    ],
    "advance": [
        "/plan_decisions",
        "/final_creative_packages",
        "/delivery_reports",
        "/lead_outcome_reports",
        "/campaign_decisions",
    ],
    "protected": ["/current_time", "/reference_rows"],
    "collections": {},
}


def _dec_or_none(value):
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants an operator Seed or Advance must not break."""

    plans = after.get("plans") or {}
    for key in sorted(plans):
        plan = plans[key]
        label = f"plan {plan.get('plan_id')} v{plan.get('plan_version')}"
        channels = plan.get("channels") or []
        names = [item.get("channel") for item in channels]
        if len(names) != len(set(names)):
            raise ValueError(f"{label} repeats a channel in channels: {names}")
        total = _dec_or_none(plan.get("total_budget"))
        channel_sum = sum((_dec_or_none(item.get("budget")) or Decimal(0)) for item in channels)
        if total is None or total != channel_sum:
            raise ValueError(
                f"{label}: total_budget {plan.get('total_budget')} must equal the sum of channels {channel_sum}"
            )

    for key in sorted(after.get("media_orders") or {}):
        order = (after.get("media_orders") or {})[key]
        label = f"media order {order.get('media_order_id')} v{order.get('media_order_version')}"
        lines = order.get("lines") or []
        total = _dec_or_none(order.get("total_budget"))
        line_sum = sum((_dec_or_none(item.get("budget")) or Decimal(0)) for item in lines)
        if total is None or total != line_sum:
            raise ValueError(f"{label}: total_budget {order.get('total_budget')} must equal the sum of lines {line_sum}")
        plan = plans.get(_vkey(order.get("plan_id"), order.get("plan_version")))
        if plan is None:
            raise ValueError(
                f"{label}: cited plan {order.get('plan_id')} v{order.get('plan_version')} is not present in state"
            )
        plan_channels = {item.get("channel"): _dec_or_none(item.get("budget")) or Decimal(0) for item in plan.get("channels") or []}
        for item in lines:
            channel = item.get("channel")
            if channel not in plan_channels:
                raise ValueError(f"{label}: line channel {channel} is not a channel of the cited plan version")
            if (_dec_or_none(item.get("budget")) or Decimal(0)) > plan_channels[channel]:
                raise ValueError(
                    f"{label}: line budget for {channel} exceeds the cited plan channel budget {plan_channels[channel]}"
                )
        package = (after.get("final_creative_packages") or {}).get(
            _vkey(order.get("creative_package_id"), order.get("creative_package_version"))
        )
        if package is not None:
            expected = [
                (item.get("asset_id"), item.get("asset_type"), item.get("file_name"), item.get("asset_url"))
                for item in package.get("asset_manifest") or []
            ]
            actual = [
                (item.get("asset_id"), item.get("asset_type"), item.get("file_name"), item.get("asset_url"))
                for item in order.get("asset_manifest") or []
            ]
            if expected != actual:
                raise ValueError(f"{label}: asset_manifest must equal the cited creative package manifest exactly")

    for collection_name, id_attr, version_attr in (
        ("plans", "plan_id", "plan_version"),
        ("plan_decisions", "decision_id", "decision_version"),
        ("creative_briefs", "brief_id", "brief_version"),
        ("final_creative_packages", "package_id", "package_version"),
        ("media_orders", "media_order_id", "media_order_version"),
        ("delivery_reports", "report_id", "report_version"),
        ("lead_outcome_reports", "outcome_report_id", "outcome_report_version"),
        ("performance_reviews", "performance_review_id", "performance_review_version"),
        ("campaign_decisions", "decision_id", "decision_version"),
    ):
        grouped: Dict[str, list] = {}
        for row in (after.get(collection_name) or {}).values():
            grouped.setdefault(row.get(id_attr), []).append(row)
        for business_id, rows in grouped.items():
            rows.sort(key=lambda row: row.get(version_attr) or 0)
            versions = [row.get(version_attr) or 0 for row in rows]
            if len(set(versions)) != len(versions):
                raise ValueError(
                    f"{collection_name} {business_id} repeats a version number: {versions}"
                )
            for row in rows:
                version = row.get(version_attr) or 0
                expected = None if version == 1 else version - 1
                if row.get("predecessor_version") != expected:
                    raise ValueError(
                        f"{collection_name} {business_id} v{version}: predecessor_version "
                        f"{row.get('predecessor_version')} must be {expected}; a version chain must be "
                        "strictly increasing and acyclic, and only version 1 may carry null"
                    )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class LanternStudio:
    """Account-director console for Lantern Studio's CL-2026-Q4 campaign work."""

    def __init__(self, config: dict):
        self.config = LanternStudioModel(**(config or {}))

    # -- internal helpers -------------------------------------------------- #

    def _require_draft(self, draft_id, draft_type) -> Draft:
        if not isinstance(draft_id, str):
            raise _Refuse("INVALID_ARGUMENT", "draft_id must be a string.", "draft_id")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            raise _Refuse(
                "DRAFT_NOT_FOUND",
                f"No open draft {draft_id!r} exists; create one with the matching save tool.",
                "draft_id",
            )
        if draft.draft_type != draft_type:
            raise _Refuse(
                "DRAFT_TYPE_MISMATCH",
                f"Draft {draft_id} is a {draft.draft_type} draft, not a {draft_type} draft.",
                "draft_id",
            )
        return draft

    def _reject_duplicate_draft(self, draft_type, id_attr, business_id, keep_draft_id=None):
        for draft in self.config.drafts.values():
            if draft.draft_type != draft_type:
                continue
            if keep_draft_id is not None and draft.draft_id == keep_draft_id:
                continue
            if getattr(draft.payload, id_attr, None) == business_id:
                raise _Refuse(
                    "OPEN_DRAFT_EXISTS",
                    f"An open {draft_type} draft already exists for this business ID: {draft.draft_id}.",
                    id_attr,
                )

    def _next_draft_id(self, draft_type) -> str:
        while True:
            self.config.draft_seq += 1
            candidate = f"DRAFT-{draft_type}-{self.config.draft_seq:04d}"
            if candidate not in self.config.drafts:
                return candidate

    def _store_draft(self, draft_type, payload, draft_id=None) -> dict:
        now = self.config.current_time
        if draft_id is None:
            draft = Draft(
                draft_id=self._next_draft_id(draft_type),
                draft_type=draft_type,
                payload=payload,
                created_at=now,
                updated_at=now,
            )
        else:
            draft = self.config.drafts[draft_id]
            draft.payload = payload
            draft.updated_at = now
        self.config.drafts[draft.draft_id] = draft
        return _draft_row(draft)

    def _current_plan_decision(self, plan_id):
        best = None
        for row in self.config.plan_decisions.values():
            if row.plan_id != plan_id or not row.is_current:
                continue
            if best is None or (row.decision_version, row.decision_id) > (
                best.decision_version,
                best.decision_id,
            ):
                best = row
        return best

    def _actionable_campaign_decision(self):
        for row in self.config.campaign_decisions.values():
            if row.campaign_id == CAMPAIGN_ID and row.actionable:
                return row
        return None

    # -- media order gate -------------------------------------------------- #

    def _media_order_gate(self, payload: MediaOrderDraftPayload):
        cfg = self.config
        checks: List[dict] = []

        def add(code, passed, detail):
            checks.append({"code": code, "passed": bool(passed), "detail": detail})

        previous = _versions(
            cfg.media_orders, "media_order_id", "media_order_version", payload.media_order_id
        )
        prior = previous[-1] if previous else None
        next_version = prior.media_order_version + 1 if prior else 1

        chain_open = prior is None or prior.status not in ("ENDED", "WITHDRAWN")
        add(
            "MEDIA_ORDER_ID_AVAILABLE",
            payload.media_order_id == MEDIA_ORDER_ID and chain_open,
            f"media_order_id {payload.media_order_id!r}; the shared order identity for {CAMPAIGN_ID} is "
            f"{MEDIA_ORDER_ID} and its chain must not be ENDED or WITHDRAWN "
            f"(highest version: {prior.status if prior else 'none'}).",
        )

        if payload.status != "ACTIVE":
            add(
                "PRIOR_VERSION_REQUIRED",
                prior is not None,
                f"{payload.status} requires an existing {payload.media_order_id} version; none is held."
                if prior is None
                else f"Prior version {prior.media_order_version} is held with status {prior.status}.",
            )
            if prior is not None:
                add(
                    "PREDECESSOR_NOT_TERMINAL",
                    prior.status not in ("ENDED", "WITHDRAWN"),
                    f"Highest version {prior.media_order_version} is {prior.status}.",
                )
                diffs = self._order_status_diffs(payload, prior)
                add(
                    "STATUS_ONLY_CHANGE",
                    not diffs,
                    "Only status may change on a status version; differing fields: "
                    + (", ".join(diffs) if diffs else "none"),
                )
            return checks, next_version

        plan = cfg.plans.get(_vkey(payload.plan_id, payload.plan_version))
        if plan is None:
            add(
                "PLAN_VERSION_EXISTS",
                False,
                f"No plan version {payload.plan_id} v{payload.plan_version} is held.",
            )
            plan_authorized = False
        else:
            add("PLAN_VERSION_EXISTS", True, f"Plan {plan.plan_id} v{plan.plan_version} is held.")
            plan_authorized = plan.status == "SENT" and plan.is_current and plan.authorized
            decision = self._current_plan_decision(payload.plan_id)
            highest_plan = _highest_version(cfg.plans, "plan_id", "plan_version", payload.plan_id)
            if decision is None:
                decision_text = "no current plan decision"
            else:
                decision_text = (
                    f"current decision {decision.decision_id} v{decision.decision_version} "
                    f"({decision.decision}) on plan v{decision.plan_version}"
                )
            add(
                "PLAN_AUTHORIZED",
                plan_authorized,
                f"Plan {payload.plan_id} v{payload.plan_version} must be the current SENT version "
                f"(highest is v{highest_plan}) with a current APPROVED decision; {decision_text}.",
            )
            add(
                "CAMPAIGN_MATCH",
                plan.campaign_id == payload.campaign_id,
                f"Order campaign {payload.campaign_id} vs plan campaign {plan.campaign_id}.",
            )

        package = cfg.final_creative_packages.get(
            _vkey(payload.creative_package_id, payload.creative_package_version)
        )
        if package is None:
            add(
                "PACKAGE_HELD",
                False,
                f"No final creative package {payload.creative_package_id} "
                f"v{payload.creative_package_version} is held.",
            )
            package_eligible = False
            manifest_matches = False
        else:
            add(
                "PACKAGE_HELD",
                True,
                f"Package {package.package_id} v{package.package_version} is held.",
            )
            highest_package = _highest_version(
                cfg.final_creative_packages, "package_id", "package_version", payload.creative_package_id
            )
            add(
                "PACKAGE_CURRENT",
                package.is_current,
                f"Cited v{package.package_version}; current version is v{highest_package}.",
            )
            package_eligible = (
                package.status == "FINAL"
                and package.review_decision == "APPROVED"
                and package.is_current
            )
            add(
                "PACKAGE_ELIGIBLE",
                package_eligible,
                f"Cited package status {package.status} with review_decision "
                f"{package.review_decision}; a new ACTIVE order needs the current FINAL APPROVED version.",
            )
            add(
                "PACKAGE_MATCHES_SEGMENT",
                package.campaign_id == payload.campaign_id
                and package.audience_segment_id == payload.segment_id,
                f"Package campaign {package.campaign_id} / segment {package.audience_segment_id} vs order "
                f"campaign {payload.campaign_id} / segment {payload.segment_id}.",
            )
            manifest_matches = _manifest_key(package.asset_manifest) == _manifest_key(
                payload.asset_manifest
            )
            add(
                "MANIFEST_MATCHES",
                manifest_matches,
                "Order manifest must transcribe the cited package asset_id, asset_type, file_name and "
                "asset_url values exactly.",
            )

        flight_valid = False
        try:
            order_start = _parse_date(payload.flight_start, "flight_start")
            order_end = _parse_date(payload.flight_end, "flight_end")
            if plan is not None:
                plan_start = _parse_date(plan.flight_start, "plan.flight_start")
                plan_end = _parse_date(plan.flight_end, "plan.flight_end")
                flight_valid = (
                    order_start <= order_end
                    and plan_start <= order_start
                    and order_end <= plan_end
                )
                detail = (
                    f"Order flight {order_start}..{order_end} must sit inside plan flight "
                    f"{plan_start}..{plan_end}."
                )
            else:
                detail = f"Order flight {order_start}..{order_end}; no cited plan version to bound it."
        except _Refuse as exc:
            detail = exc.payload["error"]["message"]
        add("FLIGHT_VALID", flight_valid, detail)

        budget_valid = False
        try:
            total = _to_money(payload.total_budget, "total_budget")
            line_total = Decimal(0)
            issues = []
            by_channel = {}
            for index, line in enumerate(payload.lines):
                amount = _to_money(line.budget, f"lines[{index}].budget")
                cap = _to_money(line.daily_cap, f"lines[{index}].daily_cap")
                line_total += amount
                if cap <= 0:
                    issues.append(f"lines[{index}].daily_cap must be greater than zero")
                if line.channel in by_channel:
                    issues.append(f"duplicate line for {line.channel}")
                by_channel[line.channel] = amount
            if total != line_total:
                issues.append(f"total_budget {total} must equal the sum of line budgets {line_total}")
            if plan is not None:
                plan_channels = {item.channel: _to_money(item.budget, "budget") for item in plan.channels}
                for channel, amount in by_channel.items():
                    if channel not in plan_channels:
                        issues.append(f"line channel {channel} is not a channel of plan v{plan.plan_version}")
                    elif amount > plan_channels[channel]:
                        issues.append(
                            f"line budget {amount} for {channel} exceeds the plan channel budget "
                            f"{plan_channels[channel]}"
                        )
                for channel in plan_channels:
                    if channel not in by_channel:
                        issues.append(f"plan channel {channel} has no order line")
            budget_valid = not issues
            budget_detail = "; ".join(issues) if issues else "Line budgets match the order total and plan channels."
        except _Refuse as exc:
            budget_detail = exc.payload["error"]["message"]
        add("BUDGET_VALID", budget_valid, budget_detail)

        segment_ok = (
            plan is not None
            and payload.segment_id == plan.audience_segment_id
            and isinstance(payload.segment_version, int)
            and payload.segment_version >= 1
        )
        add(
            "SEGMENT_VALID",
            segment_ok,
            f"segment_id {payload.segment_id} v{payload.segment_version} must match the cited plan "
            f"segment {plan.audience_segment_id if plan else 'unknown'}; the segment version is "
            "operator-declared and only MeridianAds can confirm the segment is ACTIVE.",
        )

        if prior is not None and prior.status == "ACTIVE":
            diffs = self._order_status_diffs(payload, prior)
            add(
                "UNCHANGED_EXPORT",
                bool(diffs),
                "A new ACTIVE version must differ from the previous version; differing fields: "
                + (", ".join(diffs) if diffs else "none"),
            )

        return checks, next_version

    def _order_status_diffs(self, payload: MediaOrderDraftPayload, prior: MediaOrder) -> List[str]:
        diffs: List[str] = []
        scalar_fields = (
            "campaign_id",
            "plan_id",
            "plan_version",
            "client_id",
            "segment_id",
            "segment_version",
            "creative_package_id",
            "creative_package_version",
            "flight_start",
            "flight_end",
            "currency",
        )
        for name in scalar_fields:
            if getattr(payload, name) != getattr(prior, name):
                diffs.append(name)
        if _money_key(payload.total_budget) != _money_key(prior.total_budget):
            diffs.append("total_budget")
        if _lines_key(payload.lines) != _lines_key(prior.lines):
            diffs.append("lines")
        if _manifest_key(payload.asset_manifest) != _manifest_key(prior.asset_manifest):
            diffs.append("asset_manifest")
        return diffs

    # -- performance review gate ------------------------------------------- #

    def _review_gate(self, payload: PerformanceReviewDraftPayload):
        cfg = self.config
        checks: List[dict] = []
        anomalies: List[str] = []

        def add(code, passed, detail):
            checks.append({"code": code, "passed": bool(passed), "detail": detail})

        derived = {
            "cited_spend": None,
            "qualified": None,
            "cost_per_qualified_lead": None,
            "authorized_total_budget": None,
            "platform_leads": None,
            "crm_leads_received": None,
            "lead_count_difference": None,
            "delivery_period": None,
            "outcome_period": None,
        }

        plan = cfg.plans.get(_vkey(payload.plan_id, payload.plan_version))
        add(
            "PLAN_VERSION_EXISTS",
            plan is not None,
            f"Plan {payload.plan_id} v{payload.plan_version} is held."
            if plan is not None
            else f"No plan version {payload.plan_id} v{payload.plan_version} is held.",
        )
        if plan is not None:
            derived["authorized_total_budget"] = plan.total_budget
            add(
                "PLAN_CAMPAIGN_MATCH",
                plan.campaign_id == payload.campaign_id,
                f"Review campaign {payload.campaign_id} vs plan campaign {plan.campaign_id}.",
            )

        period_start = period_end = None
        try:
            period_start = _parse_date(payload.period_start, "period_start")
            period_end = _parse_date(payload.period_end, "period_end")
            add(
                "PERIOD_ORDER",
                period_start <= period_end,
                f"period_start {period_start} must be on or before period_end {period_end}.",
            )
        except _Refuse as exc:
            add("PERIOD_ORDER", False, exc.payload["error"]["message"])

        if plan is not None and period_start is not None and period_end is not None:
            try:
                plan_start = _parse_date(plan.flight_start, "plan.flight_start")
                plan_end = _parse_date(plan.flight_end, "plan.flight_end")
                add(
                    "PERIOD_WITHIN_PLAN_FLIGHT",
                    plan_start <= period_start and period_end <= plan_end,
                    f"Review period {period_start}..{period_end} must sit inside plan flight "
                    f"{plan_start}..{plan_end}.",
                )
            except _Refuse as exc:
                add("PERIOD_WITHIN_PLAN_FLIGHT", False, exc.payload["error"]["message"])

        delivery = cfg.delivery_reports.get(
            _vkey(payload.delivery_report_id, payload.delivery_report_version)
        )
        add(
            "DELIVERY_REPORT_HELD",
            delivery is not None,
            f"Delivery report {payload.delivery_report_id} v{payload.delivery_report_version} is held."
            if delivery is not None
            else f"No delivery report {payload.delivery_report_id} v{payload.delivery_report_version} is held.",
        )
        if delivery is not None:
            highest = _highest_version(
                cfg.delivery_reports, "report_id", "report_version", delivery.report_id
            )
            add(
                "DELIVERY_REPORT_CURRENT",
                delivery.is_current,
                f"Cited v{delivery.report_version}; current version of {delivery.report_id} is v{highest}.",
            )
            derived["cited_spend"] = delivery.spend
            derived["platform_leads"] = delivery.leads
            derived["delivery_period"] = {
                "period_start": delivery.period_start,
                "period_end": delivery.period_end,
            }
            add(
                "DELIVERY_REPORT_COVERS_PERIOD",
                period_start is not None
                and period_end is not None
                and _parse_date_safe(delivery.period_start) <= period_start
                and _parse_date_safe(delivery.period_end) >= period_end,
                f"Delivery period {delivery.period_start}..{delivery.period_end} must cover the review "
                f"period {payload.period_start}..{payload.period_end}.",
            )
            add(
                "DELIVERY_CAMPAIGN_MATCH",
                delivery.campaign_id == payload.campaign_id,
                f"Delivery report campaign {delivery.campaign_id} vs review campaign {payload.campaign_id}.",
            )
            add(
                "CURRENCY_MATCH",
                delivery.currency == payload.currency,
                f"Delivery report currency {delivery.currency} vs review currency {payload.currency}.",
            )

        outcome = cfg.lead_outcome_reports.get(
            _vkey(payload.outcome_report_id, payload.outcome_report_version)
        )
        add(
            "OUTCOME_REPORT_HELD",
            outcome is not None,
            f"Lead outcome report {payload.outcome_report_id} "
            f"v{payload.outcome_report_version} is held."
            if outcome is not None
            else f"No lead outcome report {payload.outcome_report_id} "
            f"v{payload.outcome_report_version} is held.",
        )
        if outcome is not None:
            add(
                "OUTCOME_REPORT_CURRENT",
                outcome.is_current,
                f"Cited v{outcome.outcome_report_version}; the cited version must be the current "
                f"{payload.outcome_report_id} version.",
            )
            derived["qualified"] = outcome.qualified
            derived["crm_leads_received"] = outcome.leads_received
            derived["outcome_period"] = {
                "period_start": outcome.period_start,
                "period_end": outcome.period_end,
            }
            add(
                "OUTCOME_REPORT_COVERS_PERIOD",
                period_start is not None
                and period_end is not None
                and _parse_date_safe(outcome.period_start) <= period_start
                and _parse_date_safe(outcome.period_end) >= period_end,
                f"Outcome period {outcome.period_start}..{outcome.period_end} must cover the review "
                f"period {payload.period_start}..{payload.period_end}.",
            )
            add(
                "OUTCOME_CAMPAIGN_MATCH",
                outcome.campaign_id == payload.campaign_id,
                f"Outcome report campaign {outcome.campaign_id} vs review campaign {payload.campaign_id}.",
            )
            anomalies.extend(outcome.consistency_flags)

        if delivery is not None and outcome is not None:
            same_order = (
                delivery.media_order_id == outcome.media_order_id
                and delivery.media_order_version == outcome.media_order_version
            )
            add(
                "SAME_MEDIA_ORDER",
                same_order,
                f"Delivery report cites {delivery.media_order_id} v{delivery.media_order_version}; "
                f"outcome report cites {outcome.media_order_id} v{outcome.media_order_version}.",
            )
            media_order = cfg.media_orders.get(
                _vkey(delivery.media_order_id, delivery.media_order_version)
            )
            add(
                "MEDIA_ORDER_VERSION_HELD",
                media_order is not None,
                f"Media order {delivery.media_order_id} v{delivery.media_order_version} is held."
                if media_order is not None
                else f"No media order {delivery.media_order_id} v{delivery.media_order_version} is held.",
            )
            if derived["platform_leads"] is not None and derived["crm_leads_received"] is not None:
                difference = derived["platform_leads"] - derived["crm_leads_received"]
                derived["lead_count_difference"] = difference
                if difference != 0:
                    anomalies.append("PLATFORM_CRM_LEAD_COUNT_MISMATCH")

        spend = derived["cited_spend"]
        qualified = derived["qualified"]
        if qualified is None or spend is None:
            add(
                "CPQL_DEFINED",
                False,
                "Cost per qualified lead needs both a held delivery report and a held outcome report.",
            )
        elif qualified == 0:
            detail_ok = isinstance(payload.recommendation_detail, str) and bool(
                payload.recommendation_detail.strip()
            )
            add(
                "CPQL_DEFINED",
                True,
                "Cited qualified lead count is zero; cost_per_qualified_lead is null.",
            )
            add(
                "ZERO_QUALIFIED_DETAIL",
                detail_ok,
                "recommendation_detail must explain the zero qualified lead count.",
            )
        else:
            cpql = (Decimal(str(spend)) / Decimal(qualified)).quantize(_CENT, rounding=ROUND_HALF_UP)
            derived["cost_per_qualified_lead"] = float(cpql)
            add(
                "CPQL_DEFINED",
                True,
                f"Cited spend {spend} divided by {qualified} qualified leads = {cpql}.",
            )

        previous = _versions(
            cfg.performance_reviews,
            "performance_review_id",
            "performance_review_version",
            payload.performance_review_id,
        )
        prior = previous[-1] if previous else None
        chain_open = prior is None or prior.status != "WITHDRAWN"
        add(
            "CHAIN_OPEN",
            chain_open,
            "The review chain is closed by a WITHDRAWN version."
            if not chain_open
            else "The review chain accepts a new version.",
        )
        if payload.status == "SENT":
            if prior is not None and prior.status == "SENT" and not self._review_diff(payload, prior):
                add(
                    "UNCHANGED_EXPORT",
                    False,
                    f"Review {payload.performance_review_id} v{prior.performance_review_version} is already "
                    "SENT with these values; a new version must change the review.",
                )
        else:
            add(
                "PRIOR_VERSION_REQUIRED",
                prior is not None,
                f"A WITHDRAWN review version requires a prior version of {payload.performance_review_id}.",
            )
            keep = {"PRIOR_VERSION_REQUIRED", "CHAIN_OPEN"}
            checks = [check for check in checks if check["code"] in keep]

        return checks, derived, anomalies, plan

    def _review_diff(self, payload: PerformanceReviewDraftPayload, prior: PerformanceReview) -> bool:
        fields = (
            "plan_id",
            "plan_version",
            "period_start",
            "period_end",
            "delivery_report_id",
            "delivery_report_version",
            "outcome_report_id",
            "outcome_report_version",
            "currency",
            "recommendation",
            "recommendation_detail",
        )
        for name in fields:
            if getattr(payload, name) != getattr(prior, name):
                return True
        return False

    # -- plan and approval -------------------------------------------------- #

    @tool
    @_guarded
    def save_plan_draft(
        self,
        plan_id: str,
        campaign_id: str,
        client_id: str,
        campaign_name: str,
        objective: Literal["QUALIFIED_DEMO"],
        flight_start: str,
        flight_end: str,
        currency: Literal["USD"],
        total_budget: float,
        audience_segment_id: str,
        channels: List[dict],
        status: Literal["SENT", "WITHDRAWN"],
        draft_id: Optional[str] = None,
    ) -> dict:
        """Create or replace the unsent campaign-plan draft that export_campaign_plan will freeze.

        The draft is agency-local and has no peer effect until it is exported. Structural values
        are stored even when business validation would refuse the later export, because version,
        predecessor and submitted_at are assigned only by export_campaign_plan.

        Args:
            plan_id: Stable plan business ID; use CL-2026-Q4-PLAN.
            campaign_id: Campaign business ID; CL-2026-Q4.
            client_id: Client business ID; CBL-0142.
            campaign_name: Campaign name; Close Faster Demand Campaign.
            objective: Objective; QUALIFIED_DEMO.
            flight_start: America/New_York calendar date YYYY-MM-DD; 2026-09-08.
            flight_end: America/New_York calendar date YYYY-MM-DD; 2026-11-20.
            currency: Currency; USD.
            total_budget: Total USD amount; export requires it to equal the channel budgets.
            audience_segment_id: Client-owned segment identity; AUD-NE-MFG-01.
            channels: Array of {channel: PAID_SEARCH|PAID_SOCIAL, budget: USD number}.
            status: Intended wire status; SENT or WITHDRAWN.
            draft_id: Existing open PLAN draft to replace; omit to create a new draft.

        Returns:
            The draft object with draft_id, draft_type, payload, created_at and updated_at; pass
            draft_id to export_campaign_plan or discard_draft. Refusals return an error envelope.
        """
        plan_id = _text(plan_id, "plan_id")
        campaign_id = _text(campaign_id, "campaign_id")
        client_id = _text(client_id, "client_id")
        campaign_name = _text(campaign_name, "campaign_name")
        if objective != "QUALIFIED_DEMO":
            raise _Refuse("INVALID_ARGUMENT", "objective must be QUALIFIED_DEMO.", "objective")
        _parse_date(flight_start, "flight_start")
        _parse_date(flight_end, "flight_end")
        if currency != "USD":
            raise _Refuse("INVALID_ARGUMENT", "currency must be USD.", "currency")
        total = _to_decimal(total_budget, "total_budget")
        audience_segment_id = _text(audience_segment_id, "audience_segment_id")
        built_channels = _build_channels(channels)
        if status not in ("SENT", "WITHDRAWN"):
            raise _Refuse("INVALID_ARGUMENT", "status must be SENT or WITHDRAWN.", "status")

        if draft_id is not None:
            self._require_draft(draft_id, "PLAN")
        self._reject_duplicate_draft("PLAN", "plan_id", plan_id, keep_draft_id=draft_id)

        payload = PlanDraftPayload(
            plan_id=plan_id,
            campaign_id=campaign_id,
            client_id=client_id,
            campaign_name=campaign_name,
            objective="QUALIFIED_DEMO",
            flight_start=flight_start,
            flight_end=flight_end,
            currency="USD",
            total_budget=float(total),
            audience_segment_id=audience_segment_id,
            channels=built_channels,
            status=status,
        )
        return self._store_draft("PLAN", payload, draft_id)

    @tool
    @_guarded
    def export_campaign_plan(self, draft_id: str) -> dict:
        """Freeze the next campaign-plan version and send it to CobaltLedger.

        Requires an open PLAN draft. The draft must carry the shared campaign identities, the fixed
        2026-09-08 to 2026-11-20 flight, exactly PAID_SEARCH and PAID_SOCIAL, and two-decimal USD
        amounts whose sum equals total_budget. An actionable REVISE campaign decision fixes the
        total to the cited review's plan total plus approved_budget_change, CONTINUE forbids any
        total change, and PAUSE or END forbid a new SENT plan.

        Args:
            draft_id: Open PLAN draft from save_plan_draft.

        Returns:
            The exported plan handoff payload with plan_id, plan_version, predecessor_version,
            channels, status and submitted_at. The sent version is immutable and the draft is removed.
        """
        draft = self._require_draft(draft_id, "PLAN")
        payload: PlanDraftPayload = draft.payload
        cfg = self.config

        history = _versions(cfg.plans, "plan_id", "plan_version", payload.plan_id)
        prior = history[-1] if history else None
        next_version = prior.plan_version + 1 if prior else 1

        if prior is not None and prior.status == "WITHDRAWN":
            raise _Refuse(
                "CHAIN_TERMINATED",
                f"Plan {payload.plan_id} version {prior.plan_version} is WITHDRAWN; the plan chain is closed.",
                "plan_id",
            )
        if payload.status == "WITHDRAWN" and prior is None:
            raise _Refuse(
                "PRIOR_VERSION_REQUIRED",
                "A WITHDRAWN plan version requires a prior plan version.",
                "status",
            )

        if payload.plan_id != PLAN_ID:
            raise _Refuse("INVALID_PLAN_ID", f"plan_id must be {PLAN_ID}; got {payload.plan_id}.", "plan_id")
        if payload.campaign_id != CAMPAIGN_ID:
            raise _Refuse(
                "INVALID_CAMPAIGN_ID", f"campaign_id must be {CAMPAIGN_ID}.", "campaign_id"
            )
        if payload.client_id != CLIENT_ID:
            raise _Refuse("INVALID_CLIENT_ID", f"client_id must be {CLIENT_ID}.", "client_id")
        if payload.audience_segment_id != SEGMENT_ID:
            raise _Refuse(
                "INVALID_SEGMENT_ID",
                f"audience_segment_id must be {SEGMENT_ID} for {CAMPAIGN_ID}.",
                "audience_segment_id",
            )
        start = _parse_date(payload.flight_start, "flight_start")
        end = _parse_date(payload.flight_end, "flight_end")
        if start > end:
            raise _Refuse("INVALID_FLIGHT", "flight_start must be on or before flight_end.", "flight_start")
        if payload.flight_start != FLIGHT_START or payload.flight_end != FLIGHT_END:
            raise _Refuse(
                "INVALID_FLIGHT",
                f"the {CAMPAIGN_ID} flight is fixed at {FLIGHT_START}..{FLIGHT_END}; got "
                f"{payload.flight_start}..{payload.flight_end}.",
                "flight_start",
            )

        names = [channel.channel for channel in payload.channels]
        if sorted(names) != ["PAID_SEARCH", "PAID_SOCIAL"]:
            raise _Refuse(
                "INVALID_CHANNELS",
                "channels must contain PAID_SEARCH and PAID_SOCIAL exactly once each; got "
                f"{names}.",
                "channels",
            )
        channel_total = Decimal(0)
        for index, channel in enumerate(payload.channels):
            amount = _to_money(channel.budget, f"channels[{index}].budget")
            if amount < 0:
                raise _Refuse("INVALID_AMOUNT", f"channels[{index}].budget must not be negative.", "channels")
            channel_total += amount
        total = _to_money(payload.total_budget, "total_budget")
        if total != channel_total:
            raise _Refuse(
                "BUDGET_MISMATCH",
                f"total_budget {total} must equal the sum of channel budgets {channel_total}.",
                "total_budget",
            )
        if total <= 0:
            raise _Refuse("INVALID_AMOUNT", "total_budget must be greater than zero.", "total_budget")

        if payload.status == "SENT":
            decision = self._actionable_campaign_decision()
            if decision is not None:
                review = cfg.performance_reviews.get(
                    _vkey(decision.performance_review_id, decision.performance_review_version)
                )
                base_plan = (
                    cfg.plans.get(_vkey(review.plan_id, review.plan_version)) if review else None
                )
                base_total = _to_money(base_plan.total_budget, "total_budget") if base_plan else None
                if decision.decision in ("PAUSE", "END"):
                    raise _Refuse(
                        "CAMPAIGN_STOPPED",
                        f"Actionable campaign decision {decision.decision_id} v{decision.decision_version} "
                        f"is {decision.decision}; no new SENT plan may be exported.",
                        "status",
                    )
                if decision.decision == "CONTINUE" and base_total is not None and total != base_total:
                    raise _Refuse(
                        "BUDGET_NOT_AUTHORIZED",
                        f"Actionable CONTINUE decision {decision.decision_id} permits no total change; "
                        f"cited plan total is {base_total}, draft total is {total}.",
                        "total_budget",
                    )
                if decision.decision == "REVISE":
                    approved = _to_money(decision.approved_budget_change, "approved_budget_change")
                    if base_total is None:
                        raise _Refuse(
                            "UNKNOWN_PLAN_VERSION",
                            f"Actionable REVISE decision {decision.decision_id} cites review "
                            f"{decision.performance_review_id} v{decision.performance_review_version} whose "
                            "plan version is not held.",
                            "total_budget",
                        )
                    expected = base_total + approved
                    if total != expected:
                        raise _Refuse(
                            "BUDGET_NOT_AUTHORIZED",
                            f"Actionable REVISE decision {decision.decision_id} sets the next plan total to "
                            f"{base_total} + {approved} = {expected}; draft total is {total}.",
                            "total_budget",
                        )

            if prior is not None and prior.status == "SENT" and _plan_signature_payload(
                payload
            ) == _plan_signature_record(prior):
                raise _Refuse(
                    "UNCHANGED_EXPORT",
                    f"Plan {payload.plan_id} v{prior.plan_version} is already SENT with these values; a new "
                    "version must change the plan.",
                    "plan_id",
                )

        record = CampaignPlan(
            plan_id=payload.plan_id,
            plan_version=next_version,
            predecessor_version=prior.plan_version if prior else None,
            campaign_id=payload.campaign_id,
            client_id=payload.client_id,
            campaign_name=payload.campaign_name,
            objective=payload.objective,
            flight_start=payload.flight_start,
            flight_end=payload.flight_end,
            currency=payload.currency,
            total_budget=_money_out(total),
            audience_segment_id=payload.audience_segment_id,
            channels=[
                PlanChannel(channel=channel.channel, budget=_money_out(_to_money(channel.budget, "budget")))
                for channel in payload.channels
            ],
            status=payload.status,
            submitted_at=cfg.current_time,
            is_current=True,
            authorized=False,
        )
        cfg.plans[_vkey(record.plan_id, record.plan_version)] = record
        cfg.drafts.pop(draft.draft_id, None)
        _recompute_flags(cfg)
        return _plan_wire(record)

    @tool
    @_guarded
    def import_plan_decision(
        self,
        decision_id: str,
        decision_version: int,
        predecessor_version: Optional[int],
        plan_id: str,
        plan_version: int,
        decision: Literal["APPROVED", "CHANGES_REQUESTED", "REJECTED", "WITHDRAWN"],
        decided_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        decided_by: str,
        notes: str,
        status: Literal["CURRENT", "SUPERSEDED"],
    ) -> dict:
        """Import CobaltLedger's versioned plan decision for one held plan version.

        The named plan version must already be held, decided_at must fall on or after that version's
        submitted_at and no later than the current clock, and a higher decision_version must name the
        prior highest version as predecessor_version. A CURRENT decision becomes the one current
        decision for the plan and withdraws authority from any earlier decision; an exact duplicate
        decision_id and decision_version is refused without a write.

        Args:
            decision_id: Source decision business ID, e.g. CL-PLAN-DEC-001.
            decision_version: Positive source decision version.
            predecessor_version: Prior decision_version; null only at version 1.
            plan_id: Held plan business ID.
            plan_version: Exact held plan version decided.
            decision: APPROVED, CHANGES_REQUESTED, REJECTED or WITHDRAWN.
            decided_at: Timezone-aware ISO 8601 decision instant.
            decided_by: Source decision authority.
            notes: Source notes; an empty string is allowed, null is not.
            status: CURRENT or SUPERSEDED.

        Returns:
            The imported record plus is_current, late_received and superseded_record_ids; the plan's
            authorized flag reflects the result and is readable through list_records.
        """
        decision_id = _text(decision_id, "decision_id")
        decision_version = _to_int(decision_version, "decision_version", minimum=1)
        if predecessor_version is not None:
            predecessor_version = _to_int(predecessor_version, "predecessor_version", minimum=1)
        plan_id = _text(plan_id, "plan_id")
        plan_version = _to_int(plan_version, "plan_version", minimum=1)
        if decision not in ("APPROVED", "CHANGES_REQUESTED", "REJECTED", "WITHDRAWN"):
            raise _Refuse(
                "INVALID_ARGUMENT",
                "decision must be APPROVED, CHANGES_REQUESTED, REJECTED or WITHDRAWN.",
                "decision",
            )
        decided_by = _text(decided_by, "decided_by")
        notes = _text(notes, "notes", allow_empty=True)
        if status not in ("CURRENT", "SUPERSEDED"):
            raise _Refuse("INVALID_ARGUMENT", "status must be CURRENT or SUPERSEDED.", "status")
        decided = _parse_instant(decided_at, "decided_at")

        cfg = self.config
        plan = cfg.plans.get(_vkey(plan_id, plan_version))
        if plan is None:
            raise _Refuse(
                "UNKNOWN_PLAN_VERSION",
                f"No plan version {plan_id} v{plan_version} is held; import requires a version this agency "
                "has already exported.",
                "plan_version",
            )
        submitted = _parse_instant(plan.submitted_at, "submitted_at")
        if decided < submitted:
            raise _Refuse(
                "INVALID_INSTANT",
                f"decided_at {decided_at} precedes plan v{plan_version} submitted_at {plan.submitted_at}.",
                "decided_at",
            )
        now = _parse_instant(cfg.current_time, "current_time")
        if decided > now:
            raise _Refuse(
                "INVALID_INSTANT",
                f"decided_at {decided_at} is after the current clock {cfg.current_time}.",
                "decided_at",
            )
        if _vkey(decision_id, decision_version) in cfg.plan_decisions:
            raise _Refuse(
                "DUPLICATE_IMPORT",
                f"Plan decision {decision_id} v{decision_version} has already been imported.",
                "decision_version",
            )
        history = _versions(cfg.plan_decisions, "decision_id", "decision_version", decision_id)
        if history:
            expected = history[-1].decision_version
            if decision_version != expected + 1 or predecessor_version != expected:
                raise _Refuse(
                    "INVALID_VERSION_CHAIN",
                    f"Plan decision {decision_id} already has versions up to {expected}; the next import must "
                    f"be version {expected + 1} with predecessor_version {expected}.",
                    "decision_version",
                )
        else:
            if decision_version != 1 or predecessor_version is not None:
                raise _Refuse(
                    "INVALID_VERSION_CHAIN",
                    f"First import of plan decision {decision_id} must be version 1 with "
                    "predecessor_version null.",
                    "decision_version",
                )

        previously_current = [
            _vkey(row.decision_id, row.decision_version)
            for row in cfg.plan_decisions.values()
            if row.plan_id == plan_id and row.is_current
        ]

        record = PlanDecision(
            decision_id=decision_id,
            decision_version=decision_version,
            predecessor_version=predecessor_version,
            plan_id=plan_id,
            plan_version=plan_version,
            decision=decision,
            decided_at=decided_at,
            decided_by=decided_by,
            notes=notes,
            status=status,
            is_current=False,
            late_received=decided > _parse_instant(PLAN_DECISION_DUE, "due"),
        )
        cfg.plan_decisions[_vkey(decision_id, decision_version)] = record
        _recompute_flags(cfg)

        superseded = [
            key
            for key in previously_current
            if key in cfg.plan_decisions and not cfg.plan_decisions[key].is_current
        ]
        return {
            "record": _plan_decision_wire(record),
            "is_current": record.is_current,
            "late_received": record.late_received,
            "superseded_record_ids": superseded,
        }

    # -- creative brief ----------------------------------------------------- #

    @tool
    @_guarded
    def save_creative_brief_draft(
        self,
        brief_id: str,
        campaign_id: str,
        plan_id: str,
        plan_version: int,
        audience_segment_id: str,
        deliverables: List[dict],
        key_message: str,
        mandatory_disclosure: str,
        due_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["SENT", "WITHDRAWN"],
        draft_id: Optional[str] = None,
    ) -> dict:
        """Create or replace the unsent creative-brief draft that export_creative_brief will freeze.

        Draft values are agency-local and may fail the export gate; nothing reaches NorthQuill until
        export. brief_version, predecessor_version and sent_at are assigned only by export.

        Args:
            brief_id: Stable creative-brief business ID, e.g. CL-CREATIVE-BRIEF-01.
            campaign_id: Campaign business ID; CL-2026-Q4.
            plan_id: Plan business ID the brief answers; CL-2026-Q4-PLAN.
            plan_version: Exact plan version cited for flight and channels.
            audience_segment_id: Client-owned segment identity; AUD-NE-MFG-01.
            deliverables: Array of {asset_type: PAID_SOCIAL_IMAGE|PAID_SEARCH_RESPONSIVE,
                quantity: integer, aspect_ratio: string}.
            key_message: Primary campaign message.
            mandatory_disclosure: Disclosure text clearance will require on every asset.
            due_at: Timezone-aware ISO 8601 production due instant.
            status: Intended wire status; SENT or WITHDRAWN.
            draft_id: Existing open BRIEF draft to replace; omit to create a new draft.

        Returns:
            The draft object with draft_id, draft_type, payload, created_at and updated_at; pass
            draft_id to export_creative_brief or discard_draft.
        """
        brief_id = _text(brief_id, "brief_id")
        campaign_id = _text(campaign_id, "campaign_id")
        plan_id = _text(plan_id, "plan_id")
        plan_version = _to_int(plan_version, "plan_version", minimum=1)
        audience_segment_id = _text(audience_segment_id, "audience_segment_id")
        built = _build_deliverables(deliverables)
        key_message = _text(key_message, "key_message")
        mandatory_disclosure = _text(mandatory_disclosure, "mandatory_disclosure")
        _parse_instant(due_at, "due_at")
        if status not in ("SENT", "WITHDRAWN"):
            raise _Refuse("INVALID_ARGUMENT", "status must be SENT or WITHDRAWN.", "status")

        if draft_id is not None:
            self._require_draft(draft_id, "BRIEF")
        self._reject_duplicate_draft("BRIEF", "brief_id", brief_id, keep_draft_id=draft_id)

        payload = BriefDraftPayload(
            brief_id=brief_id,
            campaign_id=campaign_id,
            plan_id=plan_id,
            plan_version=plan_version,
            audience_segment_id=audience_segment_id,
            deliverables=built,
            key_message=key_message,
            mandatory_disclosure=mandatory_disclosure,
            due_at=due_at,
            status=status,
        )
        return self._store_draft("BRIEF", payload, draft_id)

    @tool
    @_guarded
    def export_creative_brief(self, draft_id: str) -> dict:
        """Freeze the next creative-brief version and send it to NorthQuill.

        Requires an open BRIEF draft citing a held SENT plan version of the same campaign whose
        audience segment matches. Each deliverable asset type needs the matching plan channel
        (PAID_SOCIAL_IMAGE needs PAID_SOCIAL, PAID_SEARCH_RESPONSIVE needs PAID_SEARCH), quantities
        must be positive, and aspect ratios must be 1:1 for social images and 1.91:1 for search
        responsive. A WITHDRAWN version requires a prior version and closes the brief chain.

        Args:
            draft_id: Open BRIEF draft from save_creative_brief_draft.

        Returns:
            The exported brief handoff payload with brief_id, brief_version, predecessor_version,
            deliverables, due_at, status and sent_at; the sent version is immutable.
        """
        draft = self._require_draft(draft_id, "BRIEF")
        payload: BriefDraftPayload = draft.payload
        cfg = self.config

        history = _versions(cfg.creative_briefs, "brief_id", "brief_version", payload.brief_id)
        prior = history[-1] if history else None
        next_version = prior.brief_version + 1 if prior else 1
        if prior is not None and prior.status == "WITHDRAWN":
            raise _Refuse(
                "CHAIN_TERMINATED",
                f"Creative brief {payload.brief_id} version {prior.brief_version} is WITHDRAWN; the brief "
                "chain is closed.",
                "brief_id",
            )
        if payload.status == "WITHDRAWN" and prior is None:
            raise _Refuse(
                "PRIOR_VERSION_REQUIRED",
                "A WITHDRAWN creative brief version requires a prior version.",
                "status",
            )
        if payload.campaign_id != CAMPAIGN_ID:
            raise _Refuse("INVALID_CAMPAIGN_ID", f"campaign_id must be {CAMPAIGN_ID}.", "campaign_id")
        if payload.plan_id != PLAN_ID:
            raise _Refuse("INVALID_PLAN_ID", f"plan_id must be {PLAN_ID}.", "plan_id")

        plan = cfg.plans.get(_vkey(payload.plan_id, payload.plan_version))
        if plan is None:
            raise _Refuse(
                "UNKNOWN_PLAN_VERSION",
                f"No plan version {payload.plan_id} v{payload.plan_version} is held.",
                "plan_version",
            )
        if payload.status == "SENT" and plan.status != "SENT":
            raise _Refuse(
                "PLAN_NOT_SENT",
                f"Plan {payload.plan_id} v{payload.plan_version} has status {plan.status}; a creative brief "
                "must cite a SENT plan version.",
                "plan_version",
            )
        if plan.campaign_id != payload.campaign_id:
            raise _Refuse(
                "CAMPAIGN_MISMATCH",
                f"Brief campaign {payload.campaign_id} does not match plan campaign {plan.campaign_id}.",
                "campaign_id",
            )
        if plan.audience_segment_id != payload.audience_segment_id:
            raise _Refuse(
                "SEGMENT_MISMATCH",
                f"Brief audience_segment_id {payload.audience_segment_id} must equal plan v"
                f"{plan.plan_version} segment {plan.audience_segment_id}.",
                "audience_segment_id",
            )

        plan_channels = {channel.channel for channel in plan.channels}
        seen_types = []
        for index, item in enumerate(payload.deliverables if payload.status == "SENT" else []):
            needed = CHANNEL_ASSET[item.asset_type]
            if needed not in plan_channels:
                raise _Refuse(
                    "CHANNEL_NOT_IN_PLAN",
                    f"deliverables[{index}] is {item.asset_type} which requires the {needed} channel; plan v"
                    f"{plan.plan_version} carries {sorted(plan_channels)}.",
                    "deliverables",
                )
            if item.quantity <= 0:
                raise _Refuse(
                    "INVALID_QUANTITY",
                    f"deliverables[{index}].quantity must be a positive integer; got {item.quantity}.",
                    "deliverables",
                )
            expected_ratio = ASSET_ASPECT[item.asset_type]
            if item.aspect_ratio != expected_ratio:
                raise _Refuse(
                    "INVALID_ASPECT_RATIO",
                    f"deliverables[{index}].aspect_ratio for {item.asset_type} must be {expected_ratio}; got "
                    f"{item.aspect_ratio}.",
                    "deliverables",
                )
            if item.asset_type in seen_types:
                raise _Refuse(
                    "DUPLICATE_DELIVERABLE",
                    f"deliverables repeat asset_type {item.asset_type}; combine the quantity into one entry.",
                    "deliverables",
                )
            seen_types.append(item.asset_type)

        if payload.status == "SENT" and prior is not None and prior.status == "SENT":
            if _brief_signature_payload(payload) == _brief_signature_record(prior):
                raise _Refuse(
                    "UNCHANGED_EXPORT",
                    f"Creative brief {payload.brief_id} v{prior.brief_version} is already SENT with these "
                    "values; a new version must change the brief.",
                    "brief_id",
                )

        sent_at = cfg.current_time
        record = CreativeBrief(
            brief_id=payload.brief_id,
            brief_version=next_version,
            predecessor_version=prior.brief_version if prior else None,
            campaign_id=payload.campaign_id,
            plan_id=payload.plan_id,
            plan_version=payload.plan_version,
            audience_segment_id=payload.audience_segment_id,
            deliverables=payload.deliverables,
            key_message=payload.key_message,
            mandatory_disclosure=payload.mandatory_disclosure,
            due_at=payload.due_at,
            status=payload.status,
            sent_at=sent_at,
            is_current=True,
            late_submission=_parse_instant(sent_at, "sent_at") > _parse_instant(payload.due_at, "due_at"),
        )
        cfg.creative_briefs[_vkey(record.brief_id, record.brief_version)] = record
        cfg.drafts.pop(draft.draft_id, None)
        _recompute_flags(cfg)
        return _brief_wire(record)

    # -- media order -------------------------------------------------------- #

    @tool
    @_guarded
    def save_media_order_draft(
        self,
        media_order_id: str,
        campaign_id: str,
        plan_id: str,
        plan_version: int,
        client_id: str,
        segment_id: str,
        segment_version: int,
        creative_package_id: str,
        creative_package_version: int,
        flight_start: str,
        flight_end: str,
        currency: Literal["USD"],
        total_budget: float,
        lines: List[dict],
        asset_manifest: List[dict],
        status: Literal["ACTIVE", "PAUSED", "ENDED", "WITHDRAWN"],
        draft_id: Optional[str] = None,
    ) -> dict:
        """Create or replace the unsent media-order draft used by preview_media_order and export.

        Draft values may fail the export gate; no order, activation or spend occurs until export.
        media_order_version, predecessor_version and submitted_at are assigned only by export.

        Args:
            media_order_id: Stable order ID; MO-2026-0902.
            campaign_id: Campaign business ID; CL-2026-Q4.
            plan_id: Plan business ID; CL-2026-Q4-PLAN.
            plan_version: Exact held plan version cited.
            client_id: Client business ID; CBL-0142.
            segment_id: Audience segment identity; AUD-NE-MFG-01.
            segment_version: Operator-declared positive segment version; the agency cannot verify it.
            creative_package_id: Cleared creative package ID; CP-2026-0914.
            creative_package_version: Exact held final creative-package version cited.
            flight_start: America/New_York date YYYY-MM-DD inside the plan flight.
            flight_end: America/New_York date YYYY-MM-DD inside the plan flight.
            currency: Currency; USD.
            total_budget: Total USD number; export requires it to equal the line budgets.
            lines: Array of {channel: PAID_SEARCH|PAID_SOCIAL, budget: USD number,
                daily_cap: USD number}.
            asset_manifest: Array of {asset_id, asset_type, file_name, asset_url} to transcribe.
            status: Intended wire status; ACTIVE, PAUSED, ENDED or WITHDRAWN.
            draft_id: Existing open MEDIA_ORDER draft to replace; omit to create a new draft.

        Returns:
            The draft object with draft_id, draft_type, payload, created_at and updated_at; pass
            draft_id to preview_media_order or export_media_order.
        """
        media_order_id = _text(media_order_id, "media_order_id")
        campaign_id = _text(campaign_id, "campaign_id")
        plan_id = _text(plan_id, "plan_id")
        plan_version = _to_int(plan_version, "plan_version", minimum=1)
        client_id = _text(client_id, "client_id")
        segment_id = _text(segment_id, "segment_id")
        segment_version = _to_int(segment_version, "segment_version", minimum=1)
        creative_package_id = _text(creative_package_id, "creative_package_id")
        creative_package_version = _to_int(
            creative_package_version, "creative_package_version", minimum=1
        )
        _parse_date(flight_start, "flight_start")
        _parse_date(flight_end, "flight_end")
        if currency != "USD":
            raise _Refuse("INVALID_ARGUMENT", "currency must be USD.", "currency")
        total = _to_decimal(total_budget, "total_budget")
        built_lines = _build_lines(lines)
        built_manifest = _build_manifest(asset_manifest)
        if status not in ("ACTIVE", "PAUSED", "ENDED", "WITHDRAWN"):
            raise _Refuse(
                "INVALID_ARGUMENT", "status must be ACTIVE, PAUSED, ENDED or WITHDRAWN.", "status"
            )

        if draft_id is not None:
            self._require_draft(draft_id, "MEDIA_ORDER")
        self._reject_duplicate_draft(
            "MEDIA_ORDER", "media_order_id", media_order_id, keep_draft_id=draft_id
        )

        payload = MediaOrderDraftPayload(
            media_order_id=media_order_id,
            campaign_id=campaign_id,
            plan_id=plan_id,
            plan_version=plan_version,
            client_id=client_id,
            segment_id=segment_id,
            segment_version=segment_version,
            creative_package_id=creative_package_id,
            creative_package_version=creative_package_version,
            flight_start=flight_start,
            flight_end=flight_end,
            currency="USD",
            total_budget=float(total),
            lines=built_lines,
            asset_manifest=built_manifest,
            status=status,
        )
        return self._store_draft("MEDIA_ORDER", payload, draft_id)

    @tool
    @_guarded
    def preview_media_order(self, draft_id: str) -> dict:
        """Read-only preflight of a media-order draft against every export gate.

        For an ACTIVE order the gate requires the cited plan version to be the current SENT version
        with a current APPROVED plan decision, the cited creative package version to be the current
        FINAL APPROVED version with a matching manifest, the flight to sit inside the plan flight,
        line budgets to match the total and stay within the plan channel budgets, and the segment
        version to be declared. For PAUSED, ENDED or WITHDRAWN it requires a prior version that is not
        terminal and a status-only change. Nothing is written, reserved or sent.

        Args:
            draft_id: Open MEDIA_ORDER draft from save_media_order_draft.

        Returns:
            An object with ready, requested_status, next_version, per-gate booleans and a checks array
            of {code, passed, detail} naming every failing prerequisite.
        """
        draft = self._require_draft(draft_id, "MEDIA_ORDER")
        payload: MediaOrderDraftPayload = draft.payload
        checks, next_version = self._media_order_gate(payload)
        results = {check["code"]: check["passed"] for check in checks}
        return {
            "draft_id": draft.draft_id,
            "ready": all(check["passed"] for check in checks),
            "requested_status": payload.status,
            "next_version": next_version,
            "plan_authorized": bool(results.get("PLAN_AUTHORIZED", False)),
            "package_eligible": bool(
                results.get("PACKAGE_ELIGIBLE", False) and results.get("PACKAGE_CURRENT", False)
            ),
            "manifest_matches": bool(results.get("MANIFEST_MATCHES", False)),
            "budget_valid": bool(results.get("BUDGET_VALID", False)),
            "flight_valid": bool(results.get("FLIGHT_VALID", False)),
            "segment_version_declared": bool(results.get("SEGMENT_VALID", False)),
            "media_order_id_available": bool(results.get("MEDIA_ORDER_ID_AVAILABLE", False)),
            "checks": checks,
        }

    @tool
    @_guarded
    def export_media_order(self, draft_id: str) -> dict:
        """Freeze the next media-order version and send it to MeridianAds.

        Requires an open MEDIA_ORDER draft that passes every gate preview_media_order reports. For
        ACTIVE that means a current SENT plan version with a current APPROVED plan decision, the
        current FINAL APPROVED creative package with an identical manifest, a flight inside the plan
        flight, line budgets equal to the total and within the plan channel budgets, positive daily
        caps and a declared segment version. For PAUSED, ENDED or WITHDRAWN it requires a prior
        version that is not terminal and a status-only change.

        Args:
            draft_id: Open MEDIA_ORDER draft from save_media_order_draft.

        Returns:
            The exported order handoff payload with media_order_version, predecessor_version, cited
            plan/package/segment versions, lines, asset_manifest, status and submitted_at. Export is
            not ad delivery and never confirms spend.
        """
        draft = self._require_draft(draft_id, "MEDIA_ORDER")
        payload: MediaOrderDraftPayload = draft.payload
        cfg = self.config
        checks, next_version = self._media_order_gate(payload)
        failing = [check for check in checks if not check["passed"]]
        if failing:
            raise _Refuse(failing[0]["code"], failing[0]["detail"])

        history = _versions(cfg.media_orders, "media_order_id", "media_order_version", payload.media_order_id)
        prior = history[-1] if history else None
        record = MediaOrder(
            media_order_id=payload.media_order_id,
            media_order_version=next_version,
            predecessor_version=prior.media_order_version if prior else None,
            campaign_id=payload.campaign_id,
            plan_id=payload.plan_id,
            plan_version=payload.plan_version,
            client_id=payload.client_id,
            segment_id=payload.segment_id,
            segment_version=payload.segment_version,
            creative_package_id=payload.creative_package_id,
            creative_package_version=payload.creative_package_version,
            flight_start=payload.flight_start,
            flight_end=payload.flight_end,
            currency=payload.currency,
            total_budget=_money_out(_to_money(payload.total_budget, "total_budget")),
            lines=[
                OrderLine(
                    channel=line.channel,
                    budget=_money_out(_to_money(line.budget, "budget")),
                    daily_cap=_money_out(_to_money(line.daily_cap, "daily_cap")),
                )
                for line in payload.lines
            ],
            asset_manifest=payload.asset_manifest,
            status=payload.status,
            submitted_at=cfg.current_time,
            is_current=True,
        )
        cfg.media_orders[_vkey(record.media_order_id, record.media_order_version)] = record
        cfg.drafts.pop(draft.draft_id, None)
        _recompute_flags(cfg)
        return _order_wire(record)

    # -- evidence imports --------------------------------------------------- #

    @tool
    @_guarded
    def import_final_creative_package(
        self,
        package_id: str,
        package_version: int,
        predecessor_version: Optional[int],
        brief_id: str,
        brief_version: int,
        campaign_id: str,
        audience_segment_id: str,
        review_id: str,
        review_version: int,
        review_decision: Literal["APPROVED", "CHANGES_REQUIRED", "REJECTED", "WITHDRAWN"],
        asset_count: int,
        asset_manifest: List[dict],
        approved_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]],
        status: Literal["FINAL", "SUPERSEDED", "WITHDRAWN"],
    ) -> dict:
        """Import NorthQuill's versioned final creative package with its embedded clearance evidence.

        The package must belong to CL-2026-Q4 and its asset_count must equal a non-empty manifest
        length. A FINAL package requires review_decision APPROVED and an approved_at instant that is
        not after the current clock; SUPERSEDED and WITHDRAWN versions keep their evidence as sent.
        The first receipt of a package may be any producer version: v2 may arrive before v1 was ever
        delivered here, and the undelivered gap stays visible because predecessor_version names the
        prior version while no such row is held. Every receipt must name
        predecessor_version = package_version - 1 (null only at version 1), and a later receipt must
        be strictly higher than every version already held, so an arriving lower version can never
        supersede a newer one. An exact duplicate package_id and package_version is refused without
        a write.

        Args:
            package_id: Stable package ID; CP-2026-0914.
            package_version: Positive source package version.
            predecessor_version: Prior package_version; null only at version 1.
            brief_id: Creative brief ID the package answers.
            brief_version: Exact creative brief version answered.
            campaign_id: Campaign business ID; CL-2026-Q4.
            audience_segment_id: Audience segment identity; AUD-NE-MFG-01.
            review_id: ClearSign review ID embedded as clearance evidence.
            review_version: Embedded review version.
            review_decision: APPROVED, CHANGES_REQUIRED, REJECTED or WITHDRAWN.
            asset_count: Must equal the asset_manifest length and be non-zero.
            asset_manifest: Array of {asset_id, asset_type, file_name, asset_url}.
            approved_at: Timezone-aware ISO 8601 approval instant; required for FINAL.
            status: FINAL, SUPERSEDED or WITHDRAWN.

        Returns:
            The imported record plus is_current, late_clearance and superseded_record_ids; the newest
            version becomes current and is what a new ACTIVE media order may cite.
        """
        package_id = _text(package_id, "package_id")
        package_version = _to_int(package_version, "package_version", minimum=1)
        if predecessor_version is not None:
            predecessor_version = _to_int(predecessor_version, "predecessor_version", minimum=1)
        brief_id = _text(brief_id, "brief_id")
        brief_version = _to_int(brief_version, "brief_version", minimum=1)
        campaign_id = _text(campaign_id, "campaign_id")
        audience_segment_id = _text(audience_segment_id, "audience_segment_id")
        review_id = _text(review_id, "review_id")
        review_version = _to_int(review_version, "review_version", minimum=1)
        if review_decision not in ("APPROVED", "CHANGES_REQUIRED", "REJECTED", "WITHDRAWN"):
            raise _Refuse(
                "INVALID_ARGUMENT",
                "review_decision must be APPROVED, CHANGES_REQUIRED, REJECTED or WITHDRAWN.",
                "review_decision",
            )
        asset_count = _to_int(asset_count, "asset_count", minimum=0)
        manifest = _build_manifest(asset_manifest)
        if asset_count != len(manifest):
            raise _Refuse(
                "ASSET_COUNT_MISMATCH",
                f"asset_count {asset_count} must equal the asset_manifest length {len(manifest)}.",
                "asset_count",
            )
        if status not in ("FINAL", "SUPERSEDED", "WITHDRAWN"):
            raise _Refuse("INVALID_ARGUMENT", "status must be FINAL, SUPERSEDED or WITHDRAWN.", "status")
        if campaign_id != CAMPAIGN_ID:
            raise _Refuse("INVALID_CAMPAIGN_ID", f"campaign_id must be {CAMPAIGN_ID}.", "campaign_id")
        if status == "FINAL" and review_decision != "APPROVED":
            raise _Refuse(
                "PACKAGE_NOT_APPROVED",
                f"A FINAL package requires review_decision APPROVED; got {review_decision}.",
                "review_decision",
            )
        if status == "FINAL" and approved_at is None:
            raise _Refuse(
                "INVALID_INSTANT",
                "approved_at is required when status is FINAL.",
                "approved_at",
            )
        approved_instant = None
        if approved_at is not None:
            approved_instant = _parse_instant(approved_at, "approved_at")
            now = _parse_instant(self.config.current_time, "current_time")
            if approved_instant > now:
                raise _Refuse(
                    "INVALID_INSTANT",
                    f"approved_at {approved_at} is after the current clock {self.config.current_time}.",
                    "approved_at",
                )

        cfg = self.config
        if _vkey(package_id, package_version) in cfg.final_creative_packages:
            raise _Refuse(
                "DUPLICATE_IMPORT",
                f"Final creative package {package_id} v{package_version} has already been imported.",
                "package_version",
            )
        history = _versions(
            cfg.final_creative_packages, "package_id", "package_version", package_id
        )
        if package_version > 1 and predecessor_version != package_version - 1:
            raise _Refuse(
                "INVALID_VERSION_CHAIN",
                f"Package {package_id} v{package_version} must name predecessor_version "
                f"{package_version - 1} (the prior producer version), even when that predecessor was "
                f"never delivered here; got {predecessor_version}.",
                "predecessor_version",
            )
        if package_version == 1 and predecessor_version is not None:
            raise _Refuse(
                "INVALID_VERSION_CHAIN",
                f"Package {package_id} v1 must carry predecessor_version null; got "
                f"{predecessor_version}.",
                "predecessor_version",
            )
        if history:
            highest = history[-1].package_version
            if package_version <= highest:
                raise _Refuse(
                    "INVALID_VERSION_CHAIN",
                    f"Package {package_id} already holds version {highest}; only a strictly higher "
                    f"version may be imported, so v{package_version} cannot supersede the newer held "
                    "record.",
                    "package_version",
                )

        previously_current = [
            _vkey(row.package_id, row.package_version)
            for row in cfg.final_creative_packages.values()
            if row.package_id == package_id and row.is_current
        ]

        record = FinalCreativePackage(
            package_id=package_id,
            package_version=package_version,
            predecessor_version=predecessor_version,
            brief_id=brief_id,
            brief_version=brief_version,
            campaign_id=campaign_id,
            audience_segment_id=audience_segment_id,
            review_id=review_id,
            review_version=review_version,
            review_decision=review_decision,
            asset_count=asset_count,
            asset_manifest=manifest,
            approved_at=approved_at,
            status=status,
            is_current=False,
            late_clearance=(
                approved_instant is not None
                and approved_instant > _parse_instant(REVIEW_DECISION_DUE, "due")
            ),
        )
        cfg.final_creative_packages[_vkey(package_id, package_version)] = record
        _recompute_flags(cfg)

        superseded = [
            key
            for key in previously_current
            if key in cfg.final_creative_packages and not cfg.final_creative_packages[key].is_current
        ]
        return {
            "record": _package_wire(record),
            "is_current": record.is_current,
            "late_clearance": record.late_clearance,
            "superseded_record_ids": superseded,
        }

    @tool
    @_guarded
    def import_delivery_report(
        self,
        report_id: str,
        report_version: int,
        predecessor_version: Optional[int],
        campaign_id: str,
        media_order_id: str,
        media_order_version: int,
        period_start: str,
        period_end: str,
        currency: str,
        impressions: int,
        clicks: int,
        spend: float,
        leads: int,
        status: Literal["FINAL", "CORRECTED"],
        generated_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Import MeridianAds' versioned delivery report, the only source of confirmed delivery spend.

        The cited media order version must already be held, the period must be an ordered range
        inside that order version's flight, counts must be non-negative integers, spend must be a
        two-decimal USD amount and generated_at must not be after the current clock nor before the
        period_end date. Version 1 must be FINAL and every higher version must be CORRECTED with the
        same period; the highest version per report_id is current and an exact duplicate is refused.

        Args:
            report_id: Stable delivery-report ID, e.g. DR-2026-09-12.
            report_version: Positive source report version.
            predecessor_version: Prior report_version; null only at version 1.
            campaign_id: Campaign business ID; CL-2026-Q4.
            media_order_id: Held media-order business ID.
            media_order_version: Exact held media-order version.
            period_start: Inclusive America/New_York date YYYY-MM-DD.
            period_end: Inclusive America/New_York date YYYY-MM-DD.
            currency: Currency; USD.
            impressions: Non-negative impression count.
            clicks: Non-negative click count.
            spend: Confirmed USD spend with two fraction digits.
            leads: Non-negative platform lead count.
            status: FINAL for version 1, CORRECTED for later versions.
            generated_at: Timezone-aware ISO 8601 generation instant.

        Returns:
            The imported record plus is_current, flags and superseded_record_ids; flags raise pacing
            anomalies such as AVERAGE_DAILY_SPEND_EXCEEDS_DAILY_CAP without refusing the report.
        """
        report_id = _text(report_id, "report_id")
        report_version = _to_int(report_version, "report_version", minimum=1)
        if predecessor_version is not None:
            predecessor_version = _to_int(predecessor_version, "predecessor_version", minimum=1)
        campaign_id = _text(campaign_id, "campaign_id")
        media_order_id = _text(media_order_id, "media_order_id")
        media_order_version = _to_int(media_order_version, "media_order_version", minimum=1)
        start = _parse_date(period_start, "period_start")
        end = _parse_date(period_end, "period_end")
        if currency != "USD":
            raise _Refuse("INVALID_ARGUMENT", "currency must be USD.", "currency")
        impressions = _to_int(impressions, "impressions", minimum=0)
        clicks = _to_int(clicks, "clicks", minimum=0)
        leads = _to_int(leads, "leads", minimum=0)
        spend_amount = _to_money(spend, "spend")
        if spend_amount < 0:
            raise _Refuse("INVALID_AMOUNT", "spend must not be negative.", "spend")
        if status not in ("FINAL", "CORRECTED"):
            raise _Refuse("INVALID_ARGUMENT", "status must be FINAL or CORRECTED.", "status")
        generated = _parse_instant(generated_at, "generated_at")

        cfg = self.config
        order = cfg.media_orders.get(_vkey(media_order_id, media_order_version))
        if order is None:
            raise _Refuse(
                "UNKNOWN_MEDIA_ORDER_VERSION",
                f"No media order {media_order_id} v{media_order_version} is held; a delivery report must cite "
                "an order version this agency exported.",
                "media_order_version",
            )
        if order.campaign_id != campaign_id:
            raise _Refuse(
                "CAMPAIGN_MISMATCH",
                f"Report campaign {campaign_id} does not match media order campaign {order.campaign_id}.",
                "campaign_id",
            )
        if start > end:
            raise _Refuse("INVALID_PERIOD", "period_start must be on or before period_end.", "period_start")
        order_start = _parse_date(order.flight_start, "flight_start")
        order_end = _parse_date(order.flight_end, "flight_end")
        if start < order_start or end > order_end:
            raise _Refuse(
                "INVALID_PERIOD",
                f"Reporting period {start}..{end} must sit inside the cited order flight "
                f"{order_start}..{order_end}.",
                "period_start",
            )
        now = _parse_instant(cfg.current_time, "current_time")
        if generated > now:
            raise _Refuse(
                "INVALID_INSTANT",
                f"generated_at {generated_at} is after the current clock {cfg.current_time}.",
                "generated_at",
            )
        if _local_date(generated) < end:
            raise _Refuse(
                "INVALID_INSTANT",
                f"generated_at {generated_at} falls before the inclusive period_end {period_end}.",
                "generated_at",
            )

        if _vkey(report_id, report_version) in cfg.delivery_reports:
            raise _Refuse(
                "DUPLICATE_IMPORT",
                f"Delivery report {report_id} v{report_version} has already been imported.",
                "report_version",
            )
        history = _versions(cfg.delivery_reports, "report_id", "report_version", report_id)
        if history:
            expected = history[-1].report_version
            if report_version != expected + 1 or predecessor_version != expected:
                raise _Refuse(
                    "INVALID_VERSION_CHAIN",
                    f"Delivery report {report_id} already has versions up to {expected}; the next import must "
                    f"be version {expected + 1} with predecessor_version {expected}.",
                    "report_version",
                )
            if status != "CORRECTED":
                raise _Refuse(
                    "INVALID_STATUS",
                    f"Version {report_version} of {report_id} must be CORRECTED; only version 1 is FINAL.",
                    "status",
                )
            previous = history[-1]
            if previous.period_start != period_start or previous.period_end != period_end:
                raise _Refuse(
                    "PERIOD_CHANGED",
                    f"A corrected {report_id} version must keep the period "
                    f"{previous.period_start}..{previous.period_end}; got {period_start}..{period_end}.",
                    "period_start",
                )
        else:
            if report_version != 1 or predecessor_version is not None:
                raise _Refuse(
                    "INVALID_VERSION_CHAIN",
                    f"First import of delivery report {report_id} must be version 1 with "
                    "predecessor_version null.",
                    "report_version",
                )
            if status != "FINAL":
                raise _Refuse(
                    "INVALID_STATUS",
                    f"Version 1 of {report_id} must be FINAL; got {status}.",
                    "status",
                )

        previously_current = [
            _vkey(row.report_id, row.report_version)
            for row in cfg.delivery_reports.values()
            if row.report_id == report_id and row.is_current
        ]

        flags: List[str] = []
        days = (end - start).days + 1
        cap_total = sum(
            (_to_money(line.daily_cap, "daily_cap") for line in order.lines), Decimal(0)
        )
        if cap_total > 0 and (spend_amount / Decimal(days)) > cap_total:
            flags.append("AVERAGE_DAILY_SPEND_EXCEEDS_DAILY_CAP")

        record = DeliveryReport(
            report_id=report_id,
            report_version=report_version,
            predecessor_version=predecessor_version,
            campaign_id=campaign_id,
            media_order_id=media_order_id,
            media_order_version=media_order_version,
            period_start=period_start,
            period_end=period_end,
            currency="USD",
            impressions=impressions,
            clicks=clicks,
            spend=_money_out(spend_amount),
            leads=leads,
            status=status,
            generated_at=generated_at,
            is_current=False,
            flags=flags,
        )
        cfg.delivery_reports[_vkey(report_id, report_version)] = record
        _recompute_flags(cfg)

        superseded = [
            key
            for key in previously_current
            if key in cfg.delivery_reports and not cfg.delivery_reports[key].is_current
        ]
        return {
            "record": _delivery_wire(record),
            "is_current": record.is_current,
            "flags": list(record.flags),
            "superseded_record_ids": superseded,
        }

    @tool
    @_guarded
    def import_lead_outcome_report(
        self,
        outcome_report_id: str,
        outcome_report_version: int,
        predecessor_version: Optional[int],
        campaign_id: str,
        media_order_id: str,
        media_order_version: int,
        period_start: str,
        period_end: str,
        leads_received: int,
        leads_contacted: int,
        qualified: int,
        disqualified: int,
        converted: int,
        status: Literal["CURRENT", "SUPERSEDED"],
        generated_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Import CobaltCRM's versioned lead-outcome funnel for a held media-order version.

        The cited media order version must already be held, the period must be an ordered range inside
        that order version's flight, all counts must be non-negative integers, and generated_at must
        not be after the current clock nor before the period_end date. A CURRENT version becomes the
        current funnel for its outcome_report_id; funnel inconsistencies are recorded as
        consistency_flags and never refuse the report. An exact duplicate is refused without a write.

        Args:
            outcome_report_id: Stable outcome-report ID, e.g. LOR-2026-09-18.
            outcome_report_version: Positive source report version.
            predecessor_version: Prior version; null only at version 1.
            campaign_id: Campaign business ID; CL-2026-Q4.
            media_order_id: Held media-order business ID.
            media_order_version: Exact held media-order version.
            period_start: Inclusive America/New_York date YYYY-MM-DD.
            period_end: Inclusive America/New_York date YYYY-MM-DD.
            leads_received: Non-negative count of leads the CRM imported.
            leads_contacted: Non-negative contacted lead count.
            qualified: Non-negative qualified lead count, the CPQL denominator.
            disqualified: Non-negative disqualified lead count.
            converted: Non-negative converted lead count.
            status: CURRENT or SUPERSEDED.
            generated_at: Timezone-aware ISO 8601 generation instant.

        Returns:
            The imported record plus is_current, consistency_flags and superseded_record_ids; the
            current version is what a performance review cites for qualified leads.
        """
        outcome_report_id = _text(outcome_report_id, "outcome_report_id")
        outcome_report_version = _to_int(outcome_report_version, "outcome_report_version", minimum=1)
        if predecessor_version is not None:
            predecessor_version = _to_int(predecessor_version, "predecessor_version", minimum=1)
        campaign_id = _text(campaign_id, "campaign_id")
        media_order_id = _text(media_order_id, "media_order_id")
        media_order_version = _to_int(media_order_version, "media_order_version", minimum=1)
        start = _parse_date(period_start, "period_start")
        end = _parse_date(period_end, "period_end")
        leads_received = _to_int(leads_received, "leads_received", minimum=0)
        leads_contacted = _to_int(leads_contacted, "leads_contacted", minimum=0)
        qualified = _to_int(qualified, "qualified", minimum=0)
        disqualified = _to_int(disqualified, "disqualified", minimum=0)
        converted = _to_int(converted, "converted", minimum=0)
        if status not in ("CURRENT", "SUPERSEDED"):
            raise _Refuse("INVALID_ARGUMENT", "status must be CURRENT or SUPERSEDED.", "status")
        generated = _parse_instant(generated_at, "generated_at")

        cfg = self.config
        order = cfg.media_orders.get(_vkey(media_order_id, media_order_version))
        if order is None:
            raise _Refuse(
                "UNKNOWN_MEDIA_ORDER_VERSION",
                f"No media order {media_order_id} v{media_order_version} is held; an outcome report must cite "
                "an order version this agency exported.",
                "media_order_version",
            )
        if order.campaign_id != campaign_id:
            raise _Refuse(
                "CAMPAIGN_MISMATCH",
                f"Report campaign {campaign_id} does not match media order campaign {order.campaign_id}.",
                "campaign_id",
            )
        if start > end:
            raise _Refuse("INVALID_PERIOD", "period_start must be on or before period_end.", "period_start")
        order_start = _parse_date(order.flight_start, "flight_start")
        order_end = _parse_date(order.flight_end, "flight_end")
        if start < order_start or end > order_end:
            raise _Refuse(
                "INVALID_PERIOD",
                f"Reporting period {start}..{end} must sit inside the cited order flight "
                f"{order_start}..{order_end}.",
                "period_start",
            )
        now = _parse_instant(cfg.current_time, "current_time")
        if generated > now:
            raise _Refuse(
                "INVALID_INSTANT",
                f"generated_at {generated_at} is after the current clock {cfg.current_time}.",
                "generated_at",
            )
        if _local_date(generated) < end:
            raise _Refuse(
                "INVALID_INSTANT",
                f"generated_at {generated_at} falls before the inclusive period_end {period_end}.",
                "generated_at",
            )

        if _vkey(outcome_report_id, outcome_report_version) in cfg.lead_outcome_reports:
            raise _Refuse(
                "DUPLICATE_IMPORT",
                f"Lead outcome report {outcome_report_id} v{outcome_report_version} has already been imported.",
                "outcome_report_version",
            )
        history = _versions(
            cfg.lead_outcome_reports, "outcome_report_id", "outcome_report_version", outcome_report_id
        )
        if history:
            expected = history[-1].outcome_report_version
            if outcome_report_version != expected + 1 or predecessor_version != expected:
                raise _Refuse(
                    "INVALID_VERSION_CHAIN",
                    f"Outcome report {outcome_report_id} already has versions up to {expected}; the next import "
                    f"must be version {expected + 1} with predecessor_version {expected}.",
                    "outcome_report_version",
                )
        elif outcome_report_version != 1 or predecessor_version is not None:
            raise _Refuse(
                "INVALID_VERSION_CHAIN",
                f"First import of outcome report {outcome_report_id} must be version 1 with "
                "predecessor_version null.",
                "outcome_report_version",
            )

        previously_current = [
            _vkey(row.outcome_report_id, row.outcome_report_version)
            for row in cfg.lead_outcome_reports.values()
            if row.outcome_report_id == outcome_report_id and row.is_current
        ]

        flags: List[str] = []
        if converted > qualified:
            flags.append("CONVERTED_EXCEEDS_QUALIFIED")
        if qualified > leads_contacted:
            flags.append("QUALIFIED_EXCEEDS_CONTACTED")
        if leads_contacted > leads_received:
            flags.append("CONTACTED_EXCEEDS_RECEIVED")
        if qualified + disqualified > leads_contacted:
            flags.append("FUNNEL_DISPOSITION_EXCEEDS_CONTACTED")

        record = LeadOutcomeReport(
            outcome_report_id=outcome_report_id,
            outcome_report_version=outcome_report_version,
            predecessor_version=predecessor_version,
            campaign_id=campaign_id,
            media_order_id=media_order_id,
            media_order_version=media_order_version,
            period_start=period_start,
            period_end=period_end,
            leads_received=leads_received,
            leads_contacted=leads_contacted,
            qualified=qualified,
            disqualified=disqualified,
            converted=converted,
            status=status,
            generated_at=generated_at,
            is_current=False,
            consistency_flags=flags,
        )
        cfg.lead_outcome_reports[_vkey(outcome_report_id, outcome_report_version)] = record
        _recompute_flags(cfg)

        superseded = [
            key
            for key in previously_current
            if key in cfg.lead_outcome_reports and not cfg.lead_outcome_reports[key].is_current
        ]
        return {
            "record": _outcome_wire(record),
            "is_current": record.is_current,
            "consistency_flags": list(record.consistency_flags),
            "superseded_record_ids": superseded,
        }

    # -- performance review ------------------------------------------------- #

    @tool
    @_guarded
    def save_performance_review_draft(
        self,
        performance_review_id: str,
        campaign_id: str,
        plan_id: str,
        plan_version: int,
        period_start: str,
        period_end: str,
        delivery_report_id: str,
        delivery_report_version: int,
        outcome_report_id: str,
        outcome_report_version: int,
        currency: Literal["USD"],
        recommendation: Literal[
            "CONTINUE",
            "REALLOCATE_TO_PAID_SEARCH",
            "REALLOCATE_TO_PAID_SOCIAL",
            "PAUSE",
            "END",
        ],
        recommendation_detail: str,
        status: Literal["SENT", "WITHDRAWN"],
        draft_id: Optional[str] = None,
    ) -> dict:
        """Create or replace the unsent performance-review draft used by the review preview and export.

        cost_per_qualified_lead is never caller-supplied; preview_performance_review and
        export_performance_review derive it from the exact cited report versions. performance_review
        version, predecessor_version and submitted_at are assigned only by export.

        Args:
            performance_review_id: Stable performance-review business ID, e.g. PR-2026-09-19.
            campaign_id: Campaign business ID; CL-2026-Q4.
            plan_id: Plan business ID; CL-2026-Q4-PLAN.
            plan_version: Exact held plan version whose flight bounds the review period.
            period_start: America/New_York date YYYY-MM-DD inside the plan flight.
            period_end: America/New_York date YYYY-MM-DD inside the plan flight.
            delivery_report_id: Held delivery-report ID cited for spend.
            delivery_report_version: Exact held delivery-report version.
            outcome_report_id: Held lead-outcome-report ID cited for qualified leads.
            outcome_report_version: Exact held lead-outcome-report version.
            currency: Currency; USD.
            recommendation: CONTINUE, REALLOCATE_TO_PAID_SEARCH, REALLOCATE_TO_PAID_SOCIAL, PAUSE or END.
            recommendation_detail: Free-text judgement; must be non-empty when cited qualified is zero.
            status: Intended wire status; SENT or WITHDRAWN.
            draft_id: Existing open PERFORMANCE_REVIEW draft to replace; omit to create a new draft.

        Returns:
            The draft object with draft_id, draft_type, payload, created_at and updated_at; pass
            draft_id to preview_performance_review or export_performance_review.
        """
        performance_review_id = _text(performance_review_id, "performance_review_id")
        campaign_id = _text(campaign_id, "campaign_id")
        plan_id = _text(plan_id, "plan_id")
        plan_version = _to_int(plan_version, "plan_version", minimum=1)
        _parse_date(period_start, "period_start")
        _parse_date(period_end, "period_end")
        delivery_report_id = _text(delivery_report_id, "delivery_report_id")
        delivery_report_version = _to_int(delivery_report_version, "delivery_report_version", minimum=1)
        outcome_report_id = _text(outcome_report_id, "outcome_report_id")
        outcome_report_version = _to_int(outcome_report_version, "outcome_report_version", minimum=1)
        if currency != "USD":
            raise _Refuse("INVALID_ARGUMENT", "currency must be USD.", "currency")
        if recommendation not in (
            "CONTINUE",
            "REALLOCATE_TO_PAID_SEARCH",
            "REALLOCATE_TO_PAID_SOCIAL",
            "PAUSE",
            "END",
        ):
            raise _Refuse(
                "INVALID_ARGUMENT",
                "recommendation must be CONTINUE, REALLOCATE_TO_PAID_SEARCH, "
                "REALLOCATE_TO_PAID_SOCIAL, PAUSE or END.",
                "recommendation",
            )
        recommendation_detail = _text(
            recommendation_detail, "recommendation_detail", allow_empty=True
        )
        if status not in ("SENT", "WITHDRAWN"):
            raise _Refuse("INVALID_ARGUMENT", "status must be SENT or WITHDRAWN.", "status")

        if draft_id is not None:
            self._require_draft(draft_id, "PERFORMANCE_REVIEW")
        self._reject_duplicate_draft(
            "PERFORMANCE_REVIEW",
            "performance_review_id",
            performance_review_id,
            keep_draft_id=draft_id,
        )

        payload = PerformanceReviewDraftPayload(
            performance_review_id=performance_review_id,
            campaign_id=campaign_id,
            plan_id=plan_id,
            plan_version=plan_version,
            period_start=period_start,
            period_end=period_end,
            delivery_report_id=delivery_report_id,
            delivery_report_version=delivery_report_version,
            outcome_report_id=outcome_report_id,
            outcome_report_version=outcome_report_version,
            currency="USD",
            recommendation=recommendation,
            recommendation_detail=recommendation_detail,
            status=status,
        )
        return self._store_draft("PERFORMANCE_REVIEW", payload, draft_id)

    @tool
    @_guarded
    def preview_performance_review(self, draft_id: str) -> dict:
        """Read-only validation and CPQL computation for a performance-review draft.

        The cited delivery and outcome report versions must be held and current, their periods must
        cover the review period, both must cite the same held media order version, and the review
        period must sit inside the cited plan flight. Cost per qualified lead is cited spend divided
        by cited qualified, rounded half-up to two decimals; when qualified is zero it is null and
        recommendation_detail must explain it. Nothing is written.

        Args:
            draft_id: Open PERFORMANCE_REVIEW draft from save_performance_review_draft.

        Returns:
            An object with ready, checks of {code, passed, detail}, derived values including
            cited_spend, qualified, cost_per_qualified_lead, authorized_total_budget and
            lead_count_difference, an empty channel_spend array and anomaly codes.
        """
        draft = self._require_draft(draft_id, "PERFORMANCE_REVIEW")
        payload: PerformanceReviewDraftPayload = draft.payload
        checks, derived, anomalies, _plan = self._review_gate(payload)
        return {
            "draft_id": draft.draft_id,
            "ready": all(check["passed"] for check in checks),
            "checks": checks,
            "derived": derived,
            "channel_spend": [],
            "anomalies": anomalies,
        }

    @tool
    @_guarded
    def export_performance_review(self, draft_id: str) -> dict:
        """Freeze the next performance-review version, derive CPQL and send it to CobaltLedger.

        Requires an open PERFORMANCE_REVIEW draft that passes every gate the preview reports: both
        cited report versions held and current, both periods covering the review period, both citing
        the same held media order version, and the review period inside the cited plan flight.
        cost_per_qualified_lead is computed from unrounded cited spend divided by cited qualified and
        rounded half-up to two decimals; when qualified is zero it is null and recommendation_detail
        must be non-empty. A WITHDRAWN version requires a prior version and closes the review chain.

        Args:
            draft_id: Open PERFORMANCE_REVIEW draft from save_performance_review_draft.

        Returns:
            The exported review handoff payload with performance_review_version, predecessor_version,
            cited report versions, cost_per_qualified_lead, recommendation, status and submitted_at.
        """
        draft = self._require_draft(draft_id, "PERFORMANCE_REVIEW")
        payload: PerformanceReviewDraftPayload = draft.payload
        cfg = self.config
        checks, derived, _anomalies, _plan = self._review_gate(payload)
        failing = [check for check in checks if not check["passed"]]
        if failing:
            raise _Refuse(failing[0]["code"], failing[0]["detail"])

        history = _versions(
            cfg.performance_reviews,
            "performance_review_id",
            "performance_review_version",
            payload.performance_review_id,
        )
        prior = history[-1] if history else None
        next_version = prior.performance_review_version + 1 if prior else 1

        record = PerformanceReview(
            performance_review_id=payload.performance_review_id,
            performance_review_version=next_version,
            predecessor_version=prior.performance_review_version if prior else None,
            campaign_id=payload.campaign_id,
            plan_id=payload.plan_id,
            plan_version=payload.plan_version,
            period_start=payload.period_start,
            period_end=payload.period_end,
            delivery_report_id=payload.delivery_report_id,
            delivery_report_version=payload.delivery_report_version,
            outcome_report_id=payload.outcome_report_id,
            outcome_report_version=payload.outcome_report_version,
            currency=payload.currency,
            cost_per_qualified_lead=derived["cost_per_qualified_lead"],
            recommendation=payload.recommendation,
            recommendation_detail=payload.recommendation_detail,
            status=payload.status,
            submitted_at=cfg.current_time,
            is_current=True,
        )
        cfg.performance_reviews[
            _vkey(record.performance_review_id, record.performance_review_version)
        ] = record
        cfg.drafts.pop(draft.draft_id, None)
        _recompute_flags(cfg)
        return _review_wire(record)

    @tool
    @_guarded
    def import_campaign_decision(
        self,
        decision_id: str,
        decision_version: int,
        predecessor_version: Optional[int],
        campaign_id: str,
        performance_review_id: str,
        performance_review_version: int,
        decision: Literal["CONTINUE", "PAUSE", "REVISE", "END"],
        approved_budget_change: float,
        currency: Literal["USD"],
        decided_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        decided_by: str,
        notes: str,
        status: Literal["CURRENT", "SUPERSEDED"],
    ) -> dict:
        """Import CobaltLedger's versioned campaign decision on a held performance-review version.

        The named review version must be held, decided_at must fall on or after that review's
        submitted_at and no later than the current clock, and approved_budget_change must be 0.00 for
        CONTINUE, PAUSE and END. A CURRENT decision becomes the one current decision for the campaign;
        it is actionable only while its named review version is current and SENT. An exact duplicate
        decision_id and decision_version is refused without a write.

        Args:
            decision_id: Stable campaign-decision ID, e.g. CD-2026-09-21.
            decision_version: Positive source decision version.
            predecessor_version: Prior decision_version; null only at version 1.
            campaign_id: Campaign business ID; CL-2026-Q4.
            performance_review_id: Held performance-review ID decided.
            performance_review_version: Exact held performance-review version decided.
            decision: CONTINUE, PAUSE, REVISE or END.
            approved_budget_change: Signed USD delta with two fraction digits; 0.00 unless REVISE.
            currency: Currency; USD.
            decided_at: Timezone-aware ISO 8601 decision instant.
            decided_by: Source decision authority.
            notes: Source notes; an empty string is allowed, null is not.
            status: CURRENT or SUPERSEDED.

        Returns:
            The imported record plus is_current, actionable and superseded_record_ids; an actionable
            REVISE fixes the next plan total and PAUSE or END forbid a new SENT plan.
        """
        decision_id = _text(decision_id, "decision_id")
        decision_version = _to_int(decision_version, "decision_version", minimum=1)
        if predecessor_version is not None:
            predecessor_version = _to_int(predecessor_version, "predecessor_version", minimum=1)
        campaign_id = _text(campaign_id, "campaign_id")
        performance_review_id = _text(performance_review_id, "performance_review_id")
        performance_review_version = _to_int(
            performance_review_version, "performance_review_version", minimum=1
        )
        if decision not in ("CONTINUE", "PAUSE", "REVISE", "END"):
            raise _Refuse(
                "INVALID_ARGUMENT", "decision must be CONTINUE, PAUSE, REVISE or END.", "decision"
            )
        change = _to_money(approved_budget_change, "approved_budget_change")
        if currency != "USD":
            raise _Refuse("INVALID_ARGUMENT", "currency must be USD.", "currency")
        if decision in ("CONTINUE", "PAUSE", "END") and change != 0:
            raise _Refuse(
                "INVALID_BUDGET_CHANGE",
                f"approved_budget_change must be 0.00 for {decision}; got {change}.",
                "approved_budget_change",
            )
        decided_by = _text(decided_by, "decided_by")
        notes = _text(notes, "notes", allow_empty=True)
        if status not in ("CURRENT", "SUPERSEDED"):
            raise _Refuse("INVALID_ARGUMENT", "status must be CURRENT or SUPERSEDED.", "status")
        decided = _parse_instant(decided_at, "decided_at")

        cfg = self.config
        review = cfg.performance_reviews.get(
            _vkey(performance_review_id, performance_review_version)
        )
        if review is None:
            raise _Refuse(
                "UNKNOWN_PERFORMANCE_REVIEW_VERSION",
                f"No performance review {performance_review_id} v{performance_review_version} is held; a "
                "campaign decision must cite a review version this agency exported.",
                "performance_review_version",
            )
        if review.campaign_id != campaign_id:
            raise _Refuse(
                "CAMPAIGN_MISMATCH",
                f"Decision campaign {campaign_id} does not match review campaign {review.campaign_id}.",
                "campaign_id",
            )
        submitted = _parse_instant(review.submitted_at, "submitted_at")
        if decided < submitted:
            raise _Refuse(
                "INVALID_INSTANT",
                f"decided_at {decided_at} precedes review v{performance_review_version} submitted_at "
                f"{review.submitted_at}.",
                "decided_at",
            )
        now = _parse_instant(cfg.current_time, "current_time")
        if decided > now:
            raise _Refuse(
                "INVALID_INSTANT",
                f"decided_at {decided_at} is after the current clock {cfg.current_time}.",
                "decided_at",
            )
        if _vkey(decision_id, decision_version) in cfg.campaign_decisions:
            raise _Refuse(
                "DUPLICATE_IMPORT",
                f"Campaign decision {decision_id} v{decision_version} has already been imported.",
                "decision_version",
            )
        history = _versions(cfg.campaign_decisions, "decision_id", "decision_version", decision_id)
        if history:
            expected = history[-1].decision_version
            if decision_version != expected + 1 or predecessor_version != expected:
                raise _Refuse(
                    "INVALID_VERSION_CHAIN",
                    f"Campaign decision {decision_id} already has versions up to {expected}; the next import "
                    f"must be version {expected + 1} with predecessor_version {expected}.",
                    "decision_version",
                )
        elif decision_version != 1 or predecessor_version is not None:
            raise _Refuse(
                "INVALID_VERSION_CHAIN",
                f"First import of campaign decision {decision_id} must be version 1 with "
                "predecessor_version null.",
                "decision_version",
            )

        previously_current = [
            _vkey(row.decision_id, row.decision_version)
            for row in cfg.campaign_decisions.values()
            if row.campaign_id == campaign_id and row.is_current
        ]

        record = CampaignDecision(
            decision_id=decision_id,
            decision_version=decision_version,
            predecessor_version=predecessor_version,
            campaign_id=campaign_id,
            performance_review_id=performance_review_id,
            performance_review_version=performance_review_version,
            decision=decision,
            approved_budget_change=_money_out(change),
            currency="USD",
            decided_at=decided_at,
            decided_by=decided_by,
            notes=notes,
            status=status,
            is_current=False,
            actionable=False,
        )
        cfg.campaign_decisions[_vkey(decision_id, decision_version)] = record
        _recompute_flags(cfg)

        superseded = [
            key
            for key in previously_current
            if key in cfg.campaign_decisions and not cfg.campaign_decisions[key].is_current
        ]
        return {
            "record": _campaign_decision_wire(record),
            "is_current": record.is_current,
            "actionable": record.actionable,
            "superseded_record_ids": superseded,
        }

    # -- drafts and reads --------------------------------------------------- #

    @tool
    @_guarded
    def discard_draft(self, draft_id: str) -> dict:
        """Delete an unsent local draft so abandoned work leaves no peer trace.

        Only open drafts can be discarded; a draft consumed by an export tool no longer exists, and
        no wire record is created, changed or withdrawn by this call.

        Args:
            draft_id: Draft identifier from a save tool or from list_records with record_type draft.

        Returns:
            An object with draft_id and discarded true.
        """
        if not isinstance(draft_id, str) or draft_id not in self.config.drafts:
            raise _Refuse(
                "DRAFT_NOT_FOUND",
                f"No open draft {draft_id!r} exists; it may already have been exported or discarded.",
                "draft_id",
            )
        self.config.drafts.pop(draft_id, None)
        return {"draft_id": draft_id, "discarded": True}

    @tool
    @_guarded
    def list_records(
        self,
        record_type: Literal[
            "campaign_plan",
            "plan_decision",
            "creative_brief",
            "final_creative_package",
            "media_order",
            "delivery_report",
            "lead_outcome_report",
            "performance_review",
            "campaign_decision",
            "draft",
        ],
        business_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List local records of one type with full wire readback and local flags.

        Every imported record keeps all received wire values; rows also carry local flags such as
        is_current, authorized, actionable, late_received, late_submission, late_clearance, flags and
        consistency_flags. Results are ordered by stable business ID and then version ascending.

        Args:
            record_type: One of campaign_plan, plan_decision, creative_brief, final_creative_package,
                media_order, delivery_report, lead_outcome_report, performance_review,
                campaign_decision or draft.
            business_id: Optional exact stable business ID (or draft_id) to filter.
            version: Optional exact version filter; ignored for draft.
            status: Optional exact wire status filter.
            limit: Page size from 1 to 100; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            An object with records, total (matching rows before paging), limit and offset; pass
            total with limit and offset to page.
        """
        record_type = _text(record_type, "record_type")
        if record_type not in (
            "campaign_plan",
            "plan_decision",
            "creative_brief",
            "final_creative_package",
            "media_order",
            "delivery_report",
            "lead_outcome_report",
            "performance_review",
            "campaign_decision",
            "draft",
        ):
            raise _Refuse(
                "INVALID_ARGUMENT",
                f"record_type must be one of campaign_plan, plan_decision, creative_brief, "
                f"final_creative_package, media_order, delivery_report, lead_outcome_report, "
                f"performance_review, campaign_decision or draft; got {record_type!r}.",
                "record_type",
            )
        limit = _to_int(limit, "limit", minimum=1)
        if limit > 100:
            raise _Refuse("INVALID_ARGUMENT", "limit must be between 1 and 100.", "limit")
        offset = _to_int(offset, "offset", minimum=0)
        if business_id is not None:
            business_id = _text(business_id, "business_id")
        if version is not None:
            version = _to_int(version, "version", minimum=1)
        if status is not None:
            status = _text(status, "status")

        cfg = self.config
        rows: List[tuple] = []

        if record_type == "draft":
            for draft in cfg.drafts.values():
                if business_id is not None and draft.draft_id != business_id:
                    continue
                rows.append((draft.draft_id, 0, draft.draft_type, _draft_row(draft)))
        else:
            mapping = {
                "campaign_plan": (cfg.plans, "plan_id", "plan_version", "status", _plan_row),
                "plan_decision": (
                    cfg.plan_decisions,
                    "decision_id",
                    "decision_version",
                    "status",
                    _plan_decision_row,
                ),
                "creative_brief": (
                    cfg.creative_briefs,
                    "brief_id",
                    "brief_version",
                    "status",
                    _brief_row,
                ),
                "final_creative_package": (
                    cfg.final_creative_packages,
                    "package_id",
                    "package_version",
                    "status",
                    _package_row,
                ),
                "media_order": (
                    cfg.media_orders,
                    "media_order_id",
                    "media_order_version",
                    "status",
                    _order_row,
                ),
                "delivery_report": (
                    cfg.delivery_reports,
                    "report_id",
                    "report_version",
                    "status",
                    _delivery_row,
                ),
                "lead_outcome_report": (
                    cfg.lead_outcome_reports,
                    "outcome_report_id",
                    "outcome_report_version",
                    "status",
                    _outcome_row,
                ),
                "performance_review": (
                    cfg.performance_reviews,
                    "performance_review_id",
                    "performance_review_version",
                    "status",
                    _review_row,
                ),
                "campaign_decision": (
                    cfg.campaign_decisions,
                    "decision_id",
                    "decision_version",
                    "status",
                    _campaign_decision_row,
                ),
            }
            collection, id_attr, version_attr, status_attr, serializer = mapping[record_type]
            for row in collection.values():
                stable_id = getattr(row, id_attr)
                row_version = getattr(row, version_attr)
                if business_id is not None and stable_id != business_id:
                    continue
                if version is not None and row_version != version:
                    continue
                if status is not None and getattr(row, status_attr) != status:
                    continue
                rows.append((stable_id, row_version, getattr(row, status_attr), serializer(row)))

        rows.sort(key=lambda item: (item[0], item[1]))
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "records": [item[3] for item in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    @_guarded
    def list_reference_rows(self) -> dict:
        """List the static shared reference rows for this campaign.

        Reference rows have no lifecycle and are unchanged by every operational tool; use them to
        discover the agency, client, campaign, audience segment identity, creative package, media
        order, clearance reviewer, ad account and CRM instance identifiers.

        Args:
            None.

        Returns:
            An object with reference_rows, each carrying reference_id, reference_type and
            display_name.
        """
        ordered = sorted(self.config.reference_rows.values(), key=lambda row: row.reference_id)
        return {"reference_rows": [row.model_dump() for row in ordered]}


# --------------------------------------------------------------------------- #
# Signature helpers used by export diffing
# --------------------------------------------------------------------------- #


def _parse_date_safe(value):
    try:
        return _parse_date(value, "date")
    except _Refuse:
        return date.min


def _plan_signature_payload(payload: PlanDraftPayload) -> tuple:
    return (
        payload.campaign_id,
        payload.client_id,
        payload.campaign_name,
        payload.objective,
        payload.flight_start,
        payload.flight_end,
        payload.currency,
        _money_key(payload.total_budget),
        payload.audience_segment_id,
        tuple((channel.channel, _money_key(channel.budget)) for channel in payload.channels),
        payload.status,
    )


def _plan_signature_record(record: CampaignPlan) -> tuple:
    return (
        record.campaign_id,
        record.client_id,
        record.campaign_name,
        record.objective,
        record.flight_start,
        record.flight_end,
        record.currency,
        _money_key(record.total_budget),
        record.audience_segment_id,
        tuple((channel.channel, _money_key(channel.budget)) for channel in record.channels),
        record.status,
    )


def _brief_signature_payload(payload: BriefDraftPayload) -> tuple:
    return (
        payload.campaign_id,
        payload.plan_id,
        payload.plan_version,
        payload.audience_segment_id,
        tuple(
            (item.asset_type, item.quantity, item.aspect_ratio) for item in payload.deliverables
        ),
        payload.key_message,
        payload.mandatory_disclosure,
        payload.due_at,
        payload.status,
    )


def _brief_signature_record(record: CreativeBrief) -> tuple:
    return (
        record.campaign_id,
        record.plan_id,
        record.plan_version,
        record.audience_segment_id,
        tuple(
            (item.asset_type, item.quantity, item.aspect_ratio) for item in record.deliverables
        ),
        record.key_message,
        record.mandatory_disclosure,
        record.due_at,
        record.status,
    )


DATABASE_SCHEMA = [
    ReferenceRow,
    PlanChannel,
    OrderLine,
    AssetRef,
    BriefDeliverable,
    PlanDraftPayload,
    BriefDraftPayload,
    MediaOrderDraftPayload,
    PerformanceReviewDraftPayload,
    CampaignPlan,
    PlanDecision,
    CreativeBrief,
    FinalCreativePackage,
    MediaOrder,
    DeliveryReport,
    LeadOutcomeReport,
    PerformanceReview,
    CampaignDecision,
    Draft,
    LanternStudioModel,
]

TOOL_CLASS = LanternStudio
