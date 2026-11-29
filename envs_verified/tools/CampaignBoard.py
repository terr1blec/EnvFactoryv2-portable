from __future__ import annotations

import math
from datetime import date as _date
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Shared closed vocabularies
# ---------------------------------------------------------------------------

CHANNEL_CODES: tuple = ("PAID_SEARCH", "PAID_SOCIAL", "LOCAL_RADIO")
CONVERSION_TYPE_CODES: tuple = ("LEAD_SUBMIT", "PURCHASE")
DENVER_OFFSET = timezone(timedelta(hours=-6))

ChannelCode = Literal["PAID_SEARCH", "PAID_SOCIAL", "LOCAL_RADIO"]
ConversionTypeCode = Literal["LEAD_SUBMIT", "PURCHASE"]

_CENT = Decimal("0.01")


# ---------------------------------------------------------------------------
# Refusals and small helpers
# ---------------------------------------------------------------------------

class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> Dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _check_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("invalid_text", f"{field} must be a non-blank string.", field)
    return value


def _check_date(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD format.", field)
    try:
        parsed = _date.fromisoformat(value)
    except ValueError:
        raise _Refusal("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD format.", field)
    if parsed.isoformat() != value:
        raise _Refusal("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD format.", field)
    return value


def _check_int(value: Any, field: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_integer", f"{field} must be an integer between {low} and {high}.", field)
    if value < low or value > high:
        raise _Refusal("invalid_integer", f"{field} must be an integer between {low} and {high}.", field)
    return value


def _check_timestamp(value: Any, field: str) -> str:
    text = _check_text(value, field)
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal("invalid_timestamp", f"{field} must be a valid ISO-8601 timestamp.", field)
    return text


def _to_cents(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_amount", f"{field} must be a USD number with at most two decimals.", field)
    as_float = float(value)
    if not math.isfinite(as_float):
        raise _Refusal("invalid_amount", f"{field} must be a finite USD amount.", field)
    try:
        dec = Decimal(str(as_float))
    except InvalidOperation:
        raise _Refusal("invalid_amount", f"{field} must be a USD number with at most two decimals.", field)
    quantized = dec.quantize(_CENT)
    if quantized != dec:
        raise _Refusal("invalid_amount", f"{field} must have at most two decimals.", field)
    return int(quantized * 100)


def _from_cents(cents: int) -> float:
    return float(Decimal(cents) / Decimal(100))


def _cents_from_json(value: Any) -> int:
    try:
        return int(Decimal(str(value)).quantize(_CENT) * 100)
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"value {value!r} is not a two-decimal USD amount.")


def _local_now(current_time: str) -> str:
    try:
        dt = datetime.fromisoformat(current_time)
    except (ValueError, TypeError):
        dt = datetime(2026, 7, 20, 15, 0, 0, tzinfo=timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(DENVER_OFFSET).isoformat()


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------

class AllocationLine(BaseModel):
    channel_code: ChannelCode = Field(description="Channel code the allocation line covers.")
    usd_amount: float = Field(description="Planned USD amount for that channel, two decimals.")


class SourceCodeLine(BaseModel):
    source_code: str = Field(description="Tracking source code the plan accepts, e.g. TRAIL-SEARCH.")
    channel_code: ChannelCode = Field(description="Channel code the source code maps to.")


class SpendLine(BaseModel):
    spend_date: str = Field(description="Local America/Denver date of the spend, YYYY-MM-DD.")
    usd_spend: float = Field(description="USD spend recorded by the buyer for that date.")


class ChannelLine(BaseModel):
    channel_code: ChannelCode = Field(description="Channel code the line reports.")
    account_reference: str = Field(description="MediaDesk channel account reference cited by the line.")
    tracking_source_code: str = Field(description="Tracking source code the cited account delivers.")
    channel_read_reference: str = Field(description="Reference of the MediaDesk day read the line copies.")
    usd_spend: float = Field(description="USD spend copied from the buyer's read for the report date.")
    accepted_lead_submit_count: int = Field(description="Accepted LEAD_SUBMIT conversions on this channel.")
    accepted_purchase_count: int = Field(description="Accepted PURCHASE conversions on this channel.")
    accepted_conversion_count: int = Field(description="Total accepted conversions on this channel.")
    accepted_conversion_usd: float = Field(description="Total accepted conversion value in USD on this channel.")
    voided_conversion_references: List[str] = Field(description="Voided conversion references for this channel and date.")


class ConversionLine(BaseModel):
    conversion_reference: str = Field(description="ConversionDesk conversion reference counted by the report.")
    conversion_type_code: ConversionTypeCode = Field(description="LEAD_SUBMIT or PURCHASE.")
    usd_value: float = Field(description="Conversion value in USD.")
    attributed_channel_code: ChannelCode = Field(description="Channel code the tracking desk attributed.")
    attributed_campaign_code: str = Field(description="Campaign code the tracking desk attributed.")
    pinned_audience_snapshot_reference: str = Field(description="Audience snapshot reference carried by the conversion.")
    acceptance_receipt_reference: str = Field(description="Channel receipt reference of the accepted submission.")


class CampaignPlanVersion(BaseModel):
    plan_version_id: str = Field(description="Opaque plan version ID; drafts use PLAN-DRAFT-nnnn.")
    campaign_code: str = Field(description="Client-facing campaign code, e.g. RGO-TRAIL26.")
    client_organization: str = Field(description="Client organization the campaign runs for.")
    version_number: Optional[int] = Field(default=None, description="Monotonic published version number per campaign; null while draft.")
    status: Literal["draft", "published", "superseded", "withdrawn"] = Field(description="Lifecycle status of the plan version.")
    flight_start_date: str = Field(description="Inclusive first flight date in America/Denver, YYYY-MM-DD.")
    flight_end_date: str = Field(description="Inclusive last flight date in America/Denver, YYYY-MM-DD.")
    total_budget_usd: float = Field(description="Whole-flight planned budget in USD.")
    allocations: List[AllocationLine] = Field(description="One USD allocation line per channel code.")
    source_code_map: List[SourceCodeLine] = Field(description="Source code to channel code mapping lines.")
    attribution_window_days: int = Field(description="Click-through attribution window in days, 0-90.")
    attribution_model: Literal["LAST_TOUCH"] = Field(default="LAST_TOUCH", description="Fixed LAST_TOUCH attribution model.")
    allowed_conversion_type_codes: List[ConversionTypeCode] = Field(description="Conversion type codes a report citing this plan counts.")
    pinned_audience_snapshot_reference: str = Field(description="Audience snapshot reference this plan pins.")
    pinned_audience_snapshot_version_number: int = Field(description="Version number copied from the pinned snapshot.")
    pinned_audience_member_count: int = Field(description="Member count copied from the pinned snapshot.")
    pinned_audience_channel_contactable_counts: Dict[ChannelCode, int] = Field(description="Per-channel contactable counts copied from the pinned snapshot.")
    issued_at: Optional[str] = Field(default=None, description="America/Denver instant the version was published; null while draft.")
    superseded_by_version_number: Optional[int] = Field(default=None, description="Version number that superseded this one.")
    superseded_at: Optional[str] = Field(default=None, description="America/Denver instant this version was superseded.")
    supersession_reason: Optional[str] = Field(default=None, description="Reason recorded when a later version superseded this one.")
    withdrawn_at: Optional[str] = Field(default=None, description="America/Denver instant this version was withdrawn.")
    withdrawal_reason: Optional[str] = Field(default=None, description="Reason supplied when the version was withdrawn.")
    created_at: str = Field(description="America/Denver instant the draft was created.")
    updated_at: str = Field(description="America/Denver instant of the last draft update.")


class CampaignReportVersion(BaseModel):
    report_version_id: str = Field(description="Opaque report version ID.")
    campaign_code: str = Field(description="Campaign code the report covers.")
    report_date: str = Field(description="Local America/Denver report date, YYYY-MM-DD.")
    version_number: int = Field(description="Monotonic report version number per campaign and report date.")
    status: Literal["issued", "voided"] = Field(description="issued or voided; voided versions stay readable.")
    plan_version_cited: str = Field(description="Plan version ID the report cites.")
    plan_version_number_cited: int = Field(description="Version number of the cited plan version.")
    pinned_audience_snapshot_reference_cited: str = Field(description="Snapshot reference pinned by the cited plan.")
    issued_at: str = Field(description="America/Denver instant the version was issued.")
    issue_reason: Optional[str] = Field(default=None, description="Reason the account manager stated for this issue.")
    channel_lines: List[ChannelLine] = Field(description="One line per channel code in the cited plan.")
    conversion_lines: List[ConversionLine] = Field(description="One line per counted accepted conversion.")
    total_usd_spend: float = Field(description="Sum of channel line USD spend.")
    total_accepted_conversion_count: int = Field(description="Sum of accepted conversions across channel lines.")
    total_accepted_lead_submit_count: int = Field(description="Sum of accepted LEAD_SUBMIT conversions.")
    total_accepted_purchase_count: int = Field(description="Sum of accepted PURCHASE conversions.")
    total_accepted_conversion_usd: float = Field(description="Sum of accepted conversion USD values.")
    voided_at: Optional[str] = Field(default=None, description="America/Denver instant the version was voided.")
    void_reason: Optional[str] = Field(default=None, description="Reason supplied when the version was voided.")


class AudienceSnapshot(BaseModel):
    snapshot_reference: str = Field(description="Snapshot version reference issued by the audience desk.")
    campaign_code: str = Field(description="Campaign code the snapshot was issued for.")
    version_number: int = Field(description="Snapshot version number per campaign code.")
    status: Literal["draft", "issued", "withdrawn"] = Field(description="draft, issued or withdrawn; only issued snapshots are pinnable.")
    issued_at: Optional[str] = Field(default=None, description="America/Denver instant the snapshot was issued.")
    member_count: Optional[int] = Field(default=None, description="Total audience members in the snapshot.")
    channel_contactable_counts: Optional[Dict[ChannelCode, int]] = Field(default=None, description="Per-channel contactable counts at issue.")


class ChannelAccount(BaseModel):
    account_reference: str = Field(description="Channel account reference owned by MediaDesk.")
    campaign_code: str = Field(description="Campaign code the account is linked to.")
    channel_code: ChannelCode = Field(description="Channel code of the account.")
    tracking_source_code: str = Field(description="Tracking source code the account delivers.")
    currency_code: Literal["USD"] = Field(default="USD", description="Always USD.")
    status: Literal["funded", "paused"] = Field(description="funded or paused.")
    daily_spend: List[SpendLine] = Field(description="Dated USD spend lines recorded by the buyer.")


class ConversionReceipt(BaseModel):
    conversion_reference: str = Field(description="Conversion reference assigned by the tracking desk.")
    client_order_reference: str = Field(description="Client order reference the conversion belongs to.")
    conversion_type_code: ConversionTypeCode = Field(description="LEAD_SUBMIT or PURCHASE.")
    conversion_date: str = Field(description="Local America/Denver conversion date, YYYY-MM-DD.")
    conversion_event_at: str = Field(description="America/Denver instant of the underlying event.")
    usd_value: float = Field(description="Conversion value in USD, two decimals.")
    attributed_channel_code: ChannelCode = Field(description="Channel code the tracking desk attributed.")
    attributed_campaign_code: str = Field(description="Campaign code the tracking desk attributed.")
    pinned_audience_snapshot_reference: str = Field(description="Audience snapshot reference attributed to the conversion.")
    acceptance_receipt_reference: str = Field(description="Channel receipt reference for the accepted submission.")
    status: Literal["accepted", "voided"] = Field(description="accepted or voided; only accepted entries are counted.")
    accepted_at: str = Field(description="America/Denver instant the channel accepted the submission.")
    voided_at: Optional[str] = Field(default=None, description="America/Denver instant the entry was voided.")


class IssuedDocument(BaseModel):
    document_kind: Literal["plan", "report"] = Field(description="Which numbering sequence is tracked.")
    campaign_code: str = Field(description="Campaign code the sequence belongs to.")
    report_date: Optional[str] = Field(default=None, description="Report date for report sequences; null for plan sequences.")
    last_version_number: int = Field(description="Highest version number already issued in this sequence.")


# ---------------------------------------------------------------------------
# Opening world fixtures
# ---------------------------------------------------------------------------

def _seed_audience_snapshots() -> Dict[str, AudienceSnapshot]:
    issued = AudienceSnapshot(
        snapshot_reference="SNP-000001",
        campaign_code="RGO-TRAIL26",
        version_number=1,
        status="issued",
        issued_at="2026-07-15T10:20:00-06:00",
        member_count=6,
        channel_contactable_counts={"PAID_SEARCH": 5, "PAID_SOCIAL": 5, "LOCAL_RADIO": 3},
    )
    return {issued.snapshot_reference: issued}


def _seed_channel_accounts() -> Dict[str, ChannelAccount]:
    rows = [
        ChannelAccount(
            account_reference="MDA-1001",
            campaign_code="RGO-TRAIL26",
            channel_code="PAID_SEARCH",
            tracking_source_code="TRAIL-SEARCH",
            currency_code="USD",
            status="funded",
            daily_spend=[SpendLine(spend_date="2026-07-20", usd_spend=128.45)],
        ),
        ChannelAccount(
            account_reference="MDA-1002",
            campaign_code="RGO-TRAIL26",
            channel_code="PAID_SOCIAL",
            tracking_source_code="TRAIL-SOCIAL",
            currency_code="USD",
            status="funded",
            daily_spend=[SpendLine(spend_date="2026-07-20", usd_spend=86.20)],
        ),
        ChannelAccount(
            account_reference="MDA-1003",
            campaign_code="RGO-TRAIL26",
            channel_code="LOCAL_RADIO",
            tracking_source_code="TRAIL-RADIO",
            currency_code="USD",
            status="funded",
            daily_spend=[SpendLine(spend_date="2026-07-20", usd_spend=250.00)],
        ),
    ]
    return {row.account_reference: row for row in rows}


def _seed_plans() -> Dict[str, CampaignPlanVersion]:
    plan = CampaignPlanVersion(
        plan_version_id="PLAN-RGO-TRAIL26-0001",
        campaign_code="RGO-TRAIL26",
        client_organization="Rio Grande Outfitters",
        version_number=1,
        status="published",
        flight_start_date="2026-07-20",
        flight_end_date="2026-08-16",
        total_budget_usd=18000.00,
        allocations=[
            AllocationLine(channel_code="PAID_SEARCH", usd_amount=8000.00),
            AllocationLine(channel_code="PAID_SOCIAL", usd_amount=6000.00),
            AllocationLine(channel_code="LOCAL_RADIO", usd_amount=4000.00),
        ],
        source_code_map=[
            SourceCodeLine(source_code="TRAIL-SEARCH", channel_code="PAID_SEARCH"),
            SourceCodeLine(source_code="TRAIL-SOCIAL", channel_code="PAID_SOCIAL"),
            SourceCodeLine(source_code="TRAIL-RADIO", channel_code="LOCAL_RADIO"),
        ],
        attribution_window_days=30,
        attribution_model="LAST_TOUCH",
        allowed_conversion_type_codes=["LEAD_SUBMIT", "PURCHASE"],
        pinned_audience_snapshot_reference="SNP-000001",
        pinned_audience_snapshot_version_number=1,
        pinned_audience_member_count=6,
        pinned_audience_channel_contactable_counts={"PAID_SEARCH": 5, "PAID_SOCIAL": 5, "LOCAL_RADIO": 3},
        issued_at="2026-07-15T14:05:00-06:00",
        created_at="2026-07-15T13:50:00-06:00",
        updated_at="2026-07-15T14:05:00-06:00",
    )
    return {plan.plan_version_id: plan}


def _seed_reports() -> Dict[str, CampaignReportVersion]:
    lines = [
        ChannelLine(
            channel_code="PAID_SEARCH",
            account_reference="MDA-1001",
            tracking_source_code="TRAIL-SEARCH",
            channel_read_reference="MEDIAREAD-MDA-1001-2026-07-20",
            usd_spend=128.45,
            accepted_lead_submit_count=0,
            accepted_purchase_count=0,
            accepted_conversion_count=0,
            accepted_conversion_usd=0.00,
            voided_conversion_references=[],
        ),
        ChannelLine(
            channel_code="PAID_SOCIAL",
            account_reference="MDA-1002",
            tracking_source_code="TRAIL-SOCIAL",
            channel_read_reference="MEDIAREAD-MDA-1002-2026-07-20",
            usd_spend=86.20,
            accepted_lead_submit_count=0,
            accepted_purchase_count=0,
            accepted_conversion_count=0,
            accepted_conversion_usd=0.00,
            voided_conversion_references=[],
        ),
        ChannelLine(
            channel_code="LOCAL_RADIO",
            account_reference="MDA-1003",
            tracking_source_code="TRAIL-RADIO",
            channel_read_reference="MEDIAREAD-MDA-1003-2026-07-20",
            usd_spend=250.00,
            accepted_lead_submit_count=0,
            accepted_purchase_count=0,
            accepted_conversion_count=0,
            accepted_conversion_usd=0.00,
            voided_conversion_references=[],
        ),
    ]
    report = CampaignReportVersion(
        report_version_id="RPT-RGO-TRAIL26-2026-07-20-0001",
        campaign_code="RGO-TRAIL26",
        report_date="2026-07-20",
        version_number=1,
        status="issued",
        plan_version_cited="PLAN-RGO-TRAIL26-0001",
        plan_version_number_cited=1,
        pinned_audience_snapshot_reference_cited="SNP-000001",
        issued_at="2026-07-20T08:45:00-06:00",
        issue_reason=None,
        channel_lines=lines,
        conversion_lines=[],
        total_usd_spend=464.65,
        total_accepted_conversion_count=0,
        total_accepted_lead_submit_count=0,
        total_accepted_purchase_count=0,
        total_accepted_conversion_usd=0.00,
        voided_at=None,
        void_reason=None,
    )
    return {report.report_version_id: report}


def _seed_issued_documents() -> Dict[str, IssuedDocument]:
    plan_doc = IssuedDocument(document_kind="plan", campaign_code="RGO-TRAIL26", report_date=None, last_version_number=1)
    report_doc = IssuedDocument(document_kind="report", campaign_code="RGO-TRAIL26", report_date="2026-07-20", last_version_number=1)
    return {"plan|RGO-TRAIL26|": plan_doc, "report|RGO-TRAIL26|2026-07-20": report_doc}


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------

class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T15:00:00+00:00", description="Current instant as an ISO-8601 string in UTC.")
    plans: Dict[str, CampaignPlanVersion] = Field(default_factory=_seed_plans, description="Campaign plan versions keyed by plan_version_id.")
    reports: Dict[str, CampaignReportVersion] = Field(default_factory=_seed_reports, description="Campaign report versions keyed by report_version_id.")
    audience_snapshots: Dict[str, AudienceSnapshot] = Field(default_factory=_seed_audience_snapshots, description="Audience snapshot versions issued by the audience desk, keyed by snapshot_reference.")
    channel_accounts: Dict[str, ChannelAccount] = Field(default_factory=_seed_channel_accounts, description="MediaDesk channel accounts keyed by account_reference.")
    conversion_receipts: Dict[str, ConversionReceipt] = Field(default_factory=dict, description="ConversionDesk ledger entries keyed by conversion_reference.")
    issued_documents: Dict[str, IssuedDocument] = Field(default_factory=_seed_issued_documents, description="Internal numbering registry for plan and report sequences.")


# ---------------------------------------------------------------------------
# Authoring policy and domain validation hook
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/plans",
        "/reports",
        "/audience_snapshots",
        "/channel_accounts",
        "/conversion_receipts",
        "/issued_documents",
    ],
    "advance": [
        "/conversion_receipts",
        "/channel_accounts",
        "/audience_snapshots",
    ],
    "protected": [
        "/current_time",
        "/plans/*/plan_version_id",
        "/plans/*/campaign_code",
        "/reports/*/report_version_id",
        "/reports/*/version_number",
        "/reports/*/campaign_code",
        "/reports/*/report_date",
        "/audience_snapshots/*/snapshot_reference",
        "/channel_accounts/*/account_reference",
        "/conversion_receipts/*/conversion_reference",
        "/issued_documents/*/last_version_number",
    ],
    "collections": {
        "/plans": {"key": "plan_version_id"},
        "/reports": {"key": "report_version_id"},
        "/audience_snapshots": {"key": "snapshot_reference"},
        "/channel_accounts": {"key": "account_reference"},
        "/conversion_receipts": {"key": "conversion_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    plans = after.get("plans") or {}
    reports = after.get("reports") or {}
    receipts = after.get("conversion_receipts") or {}
    accounts = after.get("channel_accounts") or {}
    snapshots = after.get("audience_snapshots") or {}

    for plan_id, plan in plans.items():
        allocations = plan.get("allocations") or []
        codes = [line.get("channel_code") for line in allocations]
        if sorted(codes) != sorted(CHANNEL_CODES):
            raise ValueError(
                f"plan {plan_id} field allocations must cover exactly PAID_SEARCH, PAID_SOCIAL, LOCAL_RADIO once each; got {codes}."
            )
        amounts = [_cents_from_json(line.get("usd_amount")) for line in allocations]
        if any(amount < 0 for amount in amounts):
            raise ValueError(f"plan {plan_id} field allocations.usd_amount must be non-negative.")
        if sum(amounts) != _cents_from_json(plan.get("total_budget_usd")):
            raise ValueError(
                f"plan {plan_id} field total_budget_usd must equal the sum of its allocations usd_amount values."
            )
        mapping = plan.get("source_code_map") or []
        source_codes = [line.get("source_code") for line in mapping]
        if len(set(source_codes)) != len(source_codes):
            raise ValueError(f"plan {plan_id} field source_code_map must not repeat a source_code; got {source_codes}.")
        mapped_channels = [line.get("channel_code") for line in mapping]
        if sorted(mapped_channels) != sorted(CHANNEL_CODES):
            raise ValueError(
                f"plan {plan_id} field source_code_map must map exactly one source_code per channel code; got {mapped_channels}."
            )
        if plan.get("status") != "draft":
            if plan.get("version_number") is None or not plan.get("issued_at"):
                raise ValueError(
                    f"plan {plan_id} field version_number and issued_at must be set when status is {plan.get('status')}."
                )
        snapshot_ref = plan.get("pinned_audience_snapshot_reference")
        snapshot = snapshots.get(snapshot_ref)
        if snapshot is None:
            raise ValueError(
                f"plan {plan_id} field pinned_audience_snapshot_reference references unknown snapshot {snapshot_ref}."
            )
        if snapshot.get("campaign_code") != plan.get("campaign_code"):
            raise ValueError(
                f"plan {plan_id} field pinned_audience_snapshot_reference {snapshot_ref} was issued for "
                f"{snapshot.get('campaign_code')}, not {plan.get('campaign_code')}."
            )

    for report_id, report in reports.items():
        cited = plans.get(report.get("plan_version_cited"))
        if cited is None:
            raise ValueError(
                f"report {report_id} field plan_version_cited references unknown plan {report.get('plan_version_cited')}."
            )
        lines = report.get("channel_lines") or []
        if sorted(line.get("channel_code") for line in lines) != sorted(CHANNEL_CODES):
            raise ValueError(f"report {report_id} field channel_lines must carry exactly one line per channel code.")
        spend = sum(_cents_from_json(line.get("usd_spend")) for line in lines)
        if spend != _cents_from_json(report.get("total_usd_spend")):
            raise ValueError(f"report {report_id} field total_usd_spend must equal the sum of its channel_lines usd_spend.")
        counted = sum(int(line.get("accepted_conversion_count", 0)) for line in lines)
        if counted != int(report.get("total_accepted_conversion_count", 0)):
            raise ValueError(
                f"report {report_id} field total_accepted_conversion_count must equal the sum of its channel lines."
            )
        by_type = int(report.get("total_accepted_lead_submit_count", 0)) + int(report.get("total_accepted_purchase_count", 0))
        if by_type != counted:
            raise ValueError(
                f"report {report_id} fields total_accepted_lead_submit_count and total_accepted_purchase_count must add up to "
                f"total_accepted_conversion_count ({counted})."
            )
        value = sum(_cents_from_json(line.get("accepted_conversion_usd")) for line in lines)
        if value != _cents_from_json(report.get("total_accepted_conversion_usd")):
            raise ValueError(
                f"report {report_id} field total_accepted_conversion_usd must equal the sum of its channel lines."
            )

    for receipt_id, receipt in receipts.items():
        if receipt.get("attributed_channel_code") not in CHANNEL_CODES:
            raise ValueError(
                f"conversion {receipt_id} field attributed_channel_code must be one of PAID_SEARCH, PAID_SOCIAL, LOCAL_RADIO."
            )
        if receipt.get("conversion_type_code") not in CONVERSION_TYPE_CODES:
            raise ValueError(f"conversion {receipt_id} field conversion_type_code must be LEAD_SUBMIT or PURCHASE.")
        if receipt.get("status") == "voided" and not receipt.get("voided_at"):
            raise ValueError(f"conversion {receipt_id} field voided_at must be set when status is voided.")
        if receipt.get("status") == "accepted" and receipt.get("voided_at"):
            raise ValueError(f"conversion {receipt_id} field voided_at must be null while status is accepted.")

    for account_id, account in accounts.items():
        if account.get("channel_code") not in CHANNEL_CODES:
            raise ValueError(
                f"channel account {account_id} field channel_code must be one of PAID_SEARCH, PAID_SOCIAL, LOCAL_RADIO."
            )
        for line in account.get("daily_spend") or []:
            _cents_from_json(line.get("usd_spend"))

    for snapshot_id, snapshot in snapshots.items():
        if snapshot.get("status") == "issued":
            if not snapshot.get("issued_at") or snapshot.get("member_count") is None or snapshot.get("channel_contactable_counts") is None:
                raise ValueError(
                    f"snapshot {snapshot_id} must carry issued_at, member_count and channel_contactable_counts when status is issued."
                )

    if mode == "advance":
        for report_id, report in (before.get("reports") or {}).items():
            if after.get("reports", {}).get(report_id) != report:
                raise ValueError(f"report {report_id} is an issued record and cannot be rewritten by an advance edit.")


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class CampaignBoard:
    """Camino Media's campaign plan and report desk for the account manager."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> str:
        return _local_now(self.config.current_time)

    def _next_draft_id(self) -> str:
        index = 1
        while True:
            candidate = f"PLAN-DRAFT-{index:04d}"
            if candidate not in self.config.plans:
                return candidate
            index += 1

    def _next_plan_version(self, campaign_code: str) -> int:
        key = f"plan|{campaign_code}|"
        doc = self.config.issued_documents.get(key)
        last = doc.last_version_number if doc is not None else 0
        existing = [
            plan.version_number or 0
            for plan in self.config.plans.values()
            if plan.campaign_code == campaign_code and plan.version_number is not None
        ]
        number = max([last] + existing) + 1
        while f"PLAN-{campaign_code}-{number:04d}" in self.config.plans:
            number += 1
        self.config.issued_documents[key] = IssuedDocument(
            document_kind="plan",
            campaign_code=campaign_code,
            report_date=None,
            last_version_number=number,
        )
        return number

    def _next_report_version(self, campaign_code: str, report_date: str) -> int:
        key = f"report|{campaign_code}|{report_date}"
        doc = self.config.issued_documents.get(key)
        last = doc.last_version_number if doc is not None else 0
        existing = [
            report.version_number
            for report in self.config.reports.values()
            if report.campaign_code == campaign_code and report.report_date == report_date
        ]
        number = max([last] + existing) + 1
        while f"RPT-{campaign_code}-{report_date}-{number:04d}" in self.config.reports:
            number += 1
        self.config.issued_documents[key] = IssuedDocument(
            document_kind="report",
            campaign_code=campaign_code,
            report_date=report_date,
            last_version_number=number,
        )
        return number

    def _plan_or_refuse(self, plan_version_id: Any) -> CampaignPlanVersion:
        plan_version_id = _check_text(plan_version_id, "plan_version_id")
        plan = self.config.plans.get(plan_version_id)
        if plan is None:
            raise _Refusal(
                "plan_not_found",
                "No campaign plan version matches that plan_version_id.",
                "plan_version_id",
            )
        return plan

    def _snapshot_issued(self, reference: str) -> bool:
        snapshot = self.config.audience_snapshots.get(reference)
        return snapshot is not None and snapshot.status == "issued"

    def _effective_plan(self, campaign_code: str, report_date: str) -> CampaignPlanVersion:
        candidates = [
            plan
            for plan in self.config.plans.values()
            if plan.campaign_code == campaign_code
            and plan.status == "published"
            and plan.flight_start_date <= report_date <= plan.flight_end_date
            and self._snapshot_issued(plan.pinned_audience_snapshot_reference)
        ]
        if not candidates:
            raise _Refusal(
                "no_effective_plan",
                f"No published, non-withdrawn plan version with an issued pinned snapshot covers {report_date} for {campaign_code}.",
                "report_date",
            )
        return max(candidates, key=lambda plan: (plan.version_number or 0, plan.plan_version_id))

    def _resolve_snapshot(self, reference: Any, campaign_code: str) -> AudienceSnapshot:
        reference = _check_text(reference, "pinned_audience_snapshot_reference")
        snapshot = self.config.audience_snapshots.get(reference)
        if snapshot is None:
            raise _Refusal(
                "snapshot_not_found",
                f"No audience snapshot {reference} is known; pin a snapshot issued by the audience desk.",
                "pinned_audience_snapshot_reference",
            )
        if snapshot.campaign_code != campaign_code:
            raise _Refusal(
                "snapshot_campaign_mismatch",
                f"Snapshot {reference} was issued for {snapshot.campaign_code}, not {campaign_code}.",
                "pinned_audience_snapshot_reference",
            )
        if snapshot.status != "issued":
            raise _Refusal(
                "snapshot_not_issuable",
                f"The pinned snapshot {reference} has status {snapshot.status}; only an issued snapshot for {campaign_code} can be pinned.",
                "pinned_audience_snapshot_reference",
            )
        if snapshot.member_count is None or snapshot.channel_contactable_counts is None:
            raise _Refusal(
                "snapshot_not_issuable",
                f"The pinned snapshot {reference} carries no member counts; only an issued snapshot can be pinned.",
                "pinned_audience_snapshot_reference",
            )
        return snapshot

    def _validate_allocations(self, allocations: Any, total_cents: int) -> List[Dict[str, Any]]:
        if not isinstance(allocations, list):
            raise _Refusal(
                "invalid_allocations",
                "allocations must be an array of {channel_code, usd_amount} lines.",
                "allocations",
            )
        seen: List[str] = []
        cents_by_code: Dict[str, int] = {}
        for index, line in enumerate(allocations):
            if not isinstance(line, dict):
                raise _Refusal(
                    "invalid_allocations",
                    f"allocations[{index}] must be an object with channel_code and usd_amount.",
                    "allocations",
                )
            extra = sorted(set(line) - {"channel_code", "usd_amount"})
            if extra:
                raise _Refusal(
                    "invalid_allocations",
                    f"allocations[{index}] carries unsupported keys {extra}; only channel_code and usd_amount are accepted.",
                    "allocations",
                )
            code = line.get("channel_code")
            if not isinstance(code, str) or code not in CHANNEL_CODES:
                raise _Refusal(
                    "invalid_channel_code",
                    f"allocations[{index}].channel_code must be one of PAID_SEARCH, PAID_SOCIAL, LOCAL_RADIO.",
                    "allocations",
                )
            if code in seen:
                raise _Refusal(
                    "invalid_allocations",
                    f"allocations lists channel code {code} more than once; one line per channel code is required.",
                    "allocations",
                )
            seen.append(code)
            cents = _to_cents(line.get("usd_amount"), f"allocations[{index}].usd_amount")
            if cents < 0:
                raise _Refusal(
                    "invalid_allocations",
                    f"allocations[{index}].usd_amount must be non-negative.",
                    "allocations",
                )
            cents_by_code[code] = cents
        missing = [code for code in CHANNEL_CODES if code not in seen]
        if missing:
            raise _Refusal(
                "invalid_allocations",
                f"allocations must cover exactly PAID_SEARCH, PAID_SOCIAL, LOCAL_RADIO; missing {', '.join(missing)}.",
                "allocations",
            )
        if sum(cents_by_code.values()) != total_cents:
            raise _Refusal(
                "invalid_total_budget",
                "total_budget_usd must equal the sum of the allocation usd_amount values.",
                "total_budget_usd",
            )
        return [
            {"channel_code": code, "usd_amount": _from_cents(cents_by_code[code])}
            for code in CHANNEL_CODES
        ]

    def _validate_source_map(self, source_code_map: Any) -> List[Dict[str, str]]:
        if not isinstance(source_code_map, list):
            raise _Refusal(
                "invalid_source_code_map",
                "source_code_map must be an array of {source_code, channel_code} lines.",
                "source_code_map",
            )
        seen_sources: List[str] = []
        by_channel: Dict[str, str] = {}
        for index, line in enumerate(source_code_map):
            if not isinstance(line, dict):
                raise _Refusal(
                    "invalid_source_code_map",
                    f"source_code_map[{index}] must be an object with source_code and channel_code.",
                    "source_code_map",
                )
            extra = sorted(set(line) - {"source_code", "channel_code"})
            if extra:
                raise _Refusal(
                    "invalid_source_code_map",
                    f"source_code_map[{index}] carries unsupported keys {extra}; only source_code and channel_code are accepted.",
                    "source_code_map",
                )
            source_code = line.get("source_code")
            if not isinstance(source_code, str) or not source_code.strip():
                raise _Refusal(
                    "invalid_source_code_map",
                    f"source_code_map[{index}].source_code must be a non-blank string.",
                    "source_code_map",
                )
            code = line.get("channel_code")
            if not isinstance(code, str) or code not in CHANNEL_CODES:
                raise _Refusal(
                    "invalid_channel_code",
                    f"source_code_map[{index}].channel_code must be one of PAID_SEARCH, PAID_SOCIAL, LOCAL_RADIO.",
                    "source_code_map",
                )
            if source_code in seen_sources:
                raise _Refusal(
                    "invalid_source_code_map",
                    f"source_code_map lists source code {source_code} more than once.",
                    "source_code_map",
                )
            if code in by_channel:
                raise _Refusal(
                    "invalid_source_code_map",
                    f"source_code_map maps more than one source code to channel code {code}.",
                    "source_code_map",
                )
            seen_sources.append(source_code)
            by_channel[code] = source_code
        missing = [code for code in CHANNEL_CODES if code not in by_channel]
        if missing:
            raise _Refusal(
                "invalid_source_code_map",
                f"source_code_map must map exactly one source code per channel code; missing {', '.join(missing)}.",
                "source_code_map",
            )
        return [{"source_code": by_channel[code], "channel_code": code} for code in CHANNEL_CODES]

    def _validate_allowed_types(self, allowed: Any) -> List[str]:
        if not isinstance(allowed, list) or not allowed:
            raise _Refusal(
                "invalid_allowed_conversion_types",
                "allowed_conversion_type_codes must be a non-empty array drawn from LEAD_SUBMIT and PURCHASE.",
                "allowed_conversion_type_codes",
            )
        seen: List[str] = []
        for index, code in enumerate(allowed):
            if not isinstance(code, str) or code not in CONVERSION_TYPE_CODES:
                raise _Refusal(
                    "invalid_allowed_conversion_types",
                    f"allowed_conversion_type_codes[{index}] must be LEAD_SUBMIT or PURCHASE.",
                    "allowed_conversion_type_codes",
                )
            if code in seen:
                raise _Refusal(
                    "invalid_allowed_conversion_types",
                    f"allowed_conversion_type_codes lists {code} more than once.",
                    "allowed_conversion_type_codes",
                )
            seen.append(code)
        return [code for code in CONVERSION_TYPE_CODES if code in seen]

    def _validated_plan_values(
        self,
        campaign_code: Any,
        client_organization: Any,
        flight_start_date: Any,
        flight_end_date: Any,
        total_budget_usd: Any,
        allocations: Any,
        source_code_map: Any,
        attribution_window_days: Any,
        allowed_conversion_type_codes: Any,
        pinned_audience_snapshot_reference: Any,
    ) -> Dict[str, Any]:
        campaign_code = _check_text(campaign_code, "campaign_code")
        client_organization = _check_text(client_organization, "client_organization")
        start = _check_date(flight_start_date, "flight_start_date")
        end = _check_date(flight_end_date, "flight_end_date")
        if end < start:
            raise _Refusal(
                "invalid_flight_window",
                f"flight_end_date {end} must not precede flight_start_date {start}.",
                "flight_end_date",
            )
        total_cents = _to_cents(total_budget_usd, "total_budget_usd")
        if total_cents <= 0:
            raise _Refusal(
                "invalid_total_budget",
                "total_budget_usd must be greater than zero.",
                "total_budget_usd",
            )
        allocation_lines = self._validate_allocations(allocations, total_cents)
        map_lines = self._validate_source_map(source_code_map)
        window_days = _check_int(attribution_window_days, "attribution_window_days", 0, 90)
        allowed_types = self._validate_allowed_types(allowed_conversion_type_codes)
        snapshot = self._resolve_snapshot(pinned_audience_snapshot_reference, campaign_code)
        return {
            "campaign_code": campaign_code,
            "client_organization": client_organization,
            "flight_start_date": start,
            "flight_end_date": end,
            "total_budget_usd": _from_cents(total_cents),
            "allocations": allocation_lines,
            "source_code_map": map_lines,
            "attribution_window_days": window_days,
            "allowed_conversion_type_codes": allowed_types,
            "snapshot": snapshot,
        }

    # -- serializers --------------------------------------------------------

    def _plan_full(self, plan: CampaignPlanVersion) -> Dict[str, Any]:
        return {
            "plan_version_id": plan.plan_version_id,
            "campaign_code": plan.campaign_code,
            "client_organization": plan.client_organization,
            "version_number": plan.version_number,
            "status": plan.status,
            "flight_start_date": plan.flight_start_date,
            "flight_end_date": plan.flight_end_date,
            "total_budget_usd": plan.total_budget_usd,
            "allocations": [
                {"channel_code": line.channel_code, "usd_amount": line.usd_amount}
                for line in plan.allocations
            ],
            "source_code_map": [
                {"source_code": line.source_code, "channel_code": line.channel_code}
                for line in plan.source_code_map
            ],
            "attribution_window_days": plan.attribution_window_days,
            "attribution_model": plan.attribution_model,
            "allowed_conversion_type_codes": list(plan.allowed_conversion_type_codes),
            "pinned_audience_snapshot_reference": plan.pinned_audience_snapshot_reference,
            "pinned_audience_snapshot_version_number": plan.pinned_audience_snapshot_version_number,
            "pinned_audience_member_count": plan.pinned_audience_member_count,
            "pinned_audience_channel_contactable_counts": dict(plan.pinned_audience_channel_contactable_counts),
            "issued_at": plan.issued_at,
            "superseded_by_version_number": plan.superseded_by_version_number,
            "superseded_at": plan.superseded_at,
            "supersession_reason": plan.supersession_reason,
            "withdrawn_at": plan.withdrawn_at,
            "withdrawal_reason": plan.withdrawal_reason,
            "created_at": plan.created_at,
            "updated_at": plan.updated_at,
        }

    def _plan_row(self, plan: CampaignPlanVersion) -> Dict[str, Any]:
        return {
            "plan_version_id": plan.plan_version_id,
            "campaign_code": plan.campaign_code,
            "client_organization": plan.client_organization,
            "version_number": plan.version_number,
            "status": plan.status,
            "flight_start_date": plan.flight_start_date,
            "flight_end_date": plan.flight_end_date,
            "total_budget_usd": plan.total_budget_usd,
            "attribution_window_days": plan.attribution_window_days,
            "attribution_model": plan.attribution_model,
            "allowed_conversion_type_codes": list(plan.allowed_conversion_type_codes),
            "pinned_audience_snapshot_reference": plan.pinned_audience_snapshot_reference,
            "issued_at": plan.issued_at,
            "created_at": plan.created_at,
            "updated_at": plan.updated_at,
        }

    def _report_row(self, report: CampaignReportVersion) -> Dict[str, Any]:
        return {
            "report_version_id": report.report_version_id,
            "campaign_code": report.campaign_code,
            "report_date": report.report_date,
            "version_number": report.version_number,
            "status": report.status,
            "plan_version_cited": report.plan_version_cited,
            "plan_version_number_cited": report.plan_version_number_cited,
            "pinned_audience_snapshot_reference_cited": report.pinned_audience_snapshot_reference_cited,
            "issued_at": report.issued_at,
            "issue_reason": report.issue_reason,
            "total_usd_spend": report.total_usd_spend,
            "total_accepted_conversion_count": report.total_accepted_conversion_count,
            "total_accepted_lead_submit_count": report.total_accepted_lead_submit_count,
            "total_accepted_purchase_count": report.total_accepted_purchase_count,
            "total_accepted_conversion_usd": report.total_accepted_conversion_usd,
            "voided_at": report.voided_at,
            "void_reason": report.void_reason,
        }

    def _report_full(self, report: CampaignReportVersion) -> Dict[str, Any]:
        body = self._report_row(report)
        body["channel_lines"] = [
            {
                "channel_code": line.channel_code,
                "account_reference": line.account_reference,
                "tracking_source_code": line.tracking_source_code,
                "channel_read_reference": line.channel_read_reference,
                "usd_spend": line.usd_spend,
                "accepted_lead_submit_count": line.accepted_lead_submit_count,
                "accepted_purchase_count": line.accepted_purchase_count,
                "accepted_conversion_count": line.accepted_conversion_count,
                "accepted_conversion_usd": line.accepted_conversion_usd,
                "voided_conversion_references": list(line.voided_conversion_references),
            }
            for line in report.channel_lines
        ]
        body["conversion_lines"] = [
            {
                "conversion_reference": line.conversion_reference,
                "conversion_type_code": line.conversion_type_code,
                "usd_value": line.usd_value,
                "attributed_channel_code": line.attributed_channel_code,
                "attributed_campaign_code": line.attributed_campaign_code,
                "pinned_audience_snapshot_reference": line.pinned_audience_snapshot_reference,
                "acceptance_receipt_reference": line.acceptance_receipt_reference,
            }
            for line in report.conversion_lines
        ]
        return body

    def _snapshot_row(self, snapshot: AudienceSnapshot) -> Dict[str, Any]:
        counts = snapshot.channel_contactable_counts
        return {
            "snapshot_reference": snapshot.snapshot_reference,
            "campaign_code": snapshot.campaign_code,
            "version_number": snapshot.version_number,
            "status": snapshot.status,
            "issued_at": snapshot.issued_at,
            "member_count": snapshot.member_count,
            "channel_contactable_counts": dict(counts) if counts is not None else None,
        }

    def _account_row(self, account: ChannelAccount) -> Dict[str, Any]:
        return {
            "account_reference": account.account_reference,
            "campaign_code": account.campaign_code,
            "channel_code": account.channel_code,
            "tracking_source_code": account.tracking_source_code,
            "currency_code": account.currency_code,
            "status": account.status,
            "daily_spend": [
                {"spend_date": line.spend_date, "usd_spend": line.usd_spend}
                for line in account.daily_spend
            ],
        }

    def _receipt_row(self, receipt: ConversionReceipt) -> Dict[str, Any]:
        return {
            "conversion_reference": receipt.conversion_reference,
            "client_order_reference": receipt.client_order_reference,
            "conversion_type_code": receipt.conversion_type_code,
            "conversion_date": receipt.conversion_date,
            "conversion_event_at": receipt.conversion_event_at,
            "usd_value": receipt.usd_value,
            "attributed_channel_code": receipt.attributed_channel_code,
            "attributed_campaign_code": receipt.attributed_campaign_code,
            "pinned_audience_snapshot_reference": receipt.pinned_audience_snapshot_reference,
            "acceptance_receipt_reference": receipt.acceptance_receipt_reference,
            "status": receipt.status,
            "accepted_at": receipt.accepted_at,
            "voided_at": receipt.voided_at,
        }

    # -- plan side tools ----------------------------------------------------

    @tool
    def list_campaign_plans(
        self,
        campaign_code: Optional[str] = None,
        include_drafts: Optional[bool] = True,
        limit: Optional[int] = 50,
    ) -> Dict[str, Any]:
        """List the campaign plan versions owned for a campaign, newest published version first.

        Args:
            campaign_code: Campaign code to list plans for, e.g. RGO-TRAIL26; omit for all campaigns.
            include_drafts: Whether draft (unpublished) plan versions are included; defaults to true.
            limit: Maximum number of plan versions to return, 1-100; defaults to 50.

        Returns:
            {campaign_code, count, plans} where each plan row carries the plan header fields but not the
            allocation, source-map or pinned-count detail that get_campaign_plan returns.
        """
        try:
            if include_drafts is None:
                include_drafts = True
            if not isinstance(include_drafts, bool):
                raise _Refusal("invalid_flag", "include_drafts must be a boolean.", "include_drafts")
            if limit is None:
                limit = 50
            limit = _check_int(limit, "limit", 1, 100)
            code: Optional[str] = None
            if campaign_code is not None:
                code = _check_text(campaign_code, "campaign_code")
            rows = [
                plan
                for plan in self.config.plans.values()
                if (code is None or plan.campaign_code == code)
                and (include_drafts or plan.status != "draft")
            ]
            drafts = sorted(
                [plan for plan in rows if plan.status == "draft"],
                key=lambda plan: (plan.created_at, plan.plan_version_id),
            )
            issued = sorted(
                [plan for plan in rows if plan.status != "draft"],
                key=lambda plan: (plan.campaign_code, -(plan.version_number or 0), plan.plan_version_id),
            )
            ordered = drafts + issued
            return {
                "campaign_code": code,
                "count": min(len(ordered), limit),
                "plans": [self._plan_row(plan) for plan in ordered[:limit]],
            }
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def get_campaign_plan(self, plan_version_id: str) -> Dict[str, Any]:
        """Read one plan version in full, including allocations, source-code map and pinned snapshot counts.

        Args:
            plan_version_id: Plan version ID from list_campaign_plans or a plan create/publish result,
                e.g. PLAN-RGO-TRAIL26-0001.

        Returns:
            The complete plan version record with flight window, allocation lines, source-code map,
            attribution window, allowed conversion types, pinned snapshot counts and retirement metadata.
        """
        try:
            return self._plan_full(self._plan_or_refuse(plan_version_id))
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def get_effective_plan(self, campaign_code: str, report_date: str) -> Dict[str, Any]:
        """Resolve the published plan version that governs a report date for a campaign.

        Args:
            campaign_code: Campaign code to resolve, e.g. RGO-TRAIL26.
            report_date: Local America/Denver calendar date the report will cover, format YYYY-MM-DD;
                flight bounds are inclusive.

        Returns:
            The governing plan version in the same shape as get_campaign_plan plus resolved_report_date;
            refuses with no_effective_plan when no published plan with an issued pin covers the date.
        """
        try:
            code = _check_text(campaign_code, "campaign_code")
            day = _check_date(report_date, "report_date")
            plan = self._effective_plan(code, day)
            body = self._plan_full(plan)
            body["resolved_report_date"] = day
            return body
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def create_campaign_plan_draft(
        self,
        campaign_code: str,
        client_organization: str,
        flight_start_date: str,
        flight_end_date: str,
        total_budget_usd: float,
        allocations: List[Dict[str, Union[str, float]]],
        source_code_map: List[Dict[str, str]],
        attribution_window_days: int,
        allowed_conversion_type_codes: List[str],
        pinned_audience_snapshot_reference: str,
    ) -> Dict[str, Any]:
        """Create a new draft plan version for a campaign without touching any published version.

        Args:
            campaign_code: Client-facing campaign code the plan governs, e.g. RGO-TRAIL26.
            client_organization: Client organization the campaign runs for.
            flight_start_date: Inclusive first flight date in America/Denver, YYYY-MM-DD.
            flight_end_date: Inclusive last flight date in America/Denver, YYYY-MM-DD; not before the start.
            total_budget_usd: Whole-flight planned budget in USD, two decimals; must equal the allocation sum.
            allocations: Array of {channel_code, usd_amount} with exactly one non-negative line per
                PAID_SEARCH, PAID_SOCIAL and LOCAL_RADIO.
            source_code_map: Array of {source_code, channel_code} mapping exactly one source code per
                channel code, with no source code repeated.
            attribution_window_days: Click-through attribution window in days, 0-90 inclusive.
            allowed_conversion_type_codes: Non-empty subset of ["LEAD_SUBMIT", "PURCHASE"].
            pinned_audience_snapshot_reference: An issued AudienceSnapshot for this campaign_code, from
                list_audience_snapshots, e.g. SNP-RGO-0003.

        Returns:
            The stored draft plan version, including its plan_version_id and copied pinned snapshot counts;
            invalid input is refused and creates nothing.
        """
        try:
            values = self._validated_plan_values(
                campaign_code,
                client_organization,
                flight_start_date,
                flight_end_date,
                total_budget_usd,
                allocations,
                source_code_map,
                attribution_window_days,
                allowed_conversion_type_codes,
                pinned_audience_snapshot_reference,
            )
            snapshot: AudienceSnapshot = values["snapshot"]
            now = self._now()
            plan = CampaignPlanVersion(
                plan_version_id=self._next_draft_id(),
                campaign_code=values["campaign_code"],
                client_organization=values["client_organization"],
                version_number=None,
                status="draft",
                flight_start_date=values["flight_start_date"],
                flight_end_date=values["flight_end_date"],
                total_budget_usd=values["total_budget_usd"],
                allocations=[AllocationLine(**line) for line in values["allocations"]],
                source_code_map=[SourceCodeLine(**line) for line in values["source_code_map"]],
                attribution_window_days=values["attribution_window_days"],
                attribution_model="LAST_TOUCH",
                allowed_conversion_type_codes=values["allowed_conversion_type_codes"],
                pinned_audience_snapshot_reference=snapshot.snapshot_reference,
                pinned_audience_snapshot_version_number=snapshot.version_number,
                pinned_audience_member_count=int(snapshot.member_count or 0),
                pinned_audience_channel_contactable_counts=dict(snapshot.channel_contactable_counts or {}),
                issued_at=None,
                created_at=now,
                updated_at=now,
            )
            self.config.plans[plan.plan_version_id] = plan
            return self._plan_full(plan)
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def update_campaign_plan_draft(
        self,
        plan_version_id: str,
        flight_start_date: Optional[str] = None,
        flight_end_date: Optional[str] = None,
        total_budget_usd: Optional[float] = None,
        allocations: Optional[List[Dict[str, Union[str, float]]]] = None,
        source_code_map: Optional[List[Dict[str, str]]] = None,
        attribution_window_days: Optional[int] = None,
        allowed_conversion_type_codes: Optional[List[str]] = None,
        pinned_audience_snapshot_reference: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Correct or extend an unpublished plan draft before it is published.

        Args:
            plan_version_id: Draft plan version ID, e.g. PLAN-DRAFT-0001.
            flight_start_date: New inclusive first flight date, YYYY-MM-DD; omit to keep the current value.
            flight_end_date: New inclusive last flight date, YYYY-MM-DD; omit to keep the current value.
            total_budget_usd: New whole-flight budget in USD; must equal the resulting allocation sum.
            allocations: Replacement allocation array of {channel_code, usd_amount}; omit to keep the lines.
            source_code_map: Replacement array of {source_code, channel_code}; omit to keep the map.
            attribution_window_days: New attribution window in days, 0-90; omit to keep the current value.
            allowed_conversion_type_codes: Replacement non-empty subset of ["LEAD_SUBMIT", "PURCHASE"].
            pinned_audience_snapshot_reference: New issued AudienceSnapshot reference for this campaign_code.

        Returns:
            The updated draft plan version; a published, superseded or withdrawn version is refused and the
            draft stays unchanged when any supplied value is invalid.
        """
        try:
            plan = self._plan_or_refuse(plan_version_id)
            if plan.status != "draft":
                raise _Refusal(
                    "plan_not_draft",
                    f"Plan version {plan.plan_version_id} is {plan.status} and cannot be edited; create a new draft instead.",
                    "plan_version_id",
                )
            candidate = plan.model_dump()
            if flight_start_date is not None:
                candidate["flight_start_date"] = _check_date(flight_start_date, "flight_start_date")
            if flight_end_date is not None:
                candidate["flight_end_date"] = _check_date(flight_end_date, "flight_end_date")
            if total_budget_usd is not None:
                candidate["total_budget_usd"] = total_budget_usd
            if allocations is not None:
                candidate["allocations"] = allocations
            if source_code_map is not None:
                candidate["source_code_map"] = source_code_map
            if attribution_window_days is not None:
                candidate["attribution_window_days"] = attribution_window_days
            if allowed_conversion_type_codes is not None:
                candidate["allowed_conversion_type_codes"] = allowed_conversion_type_codes
            if pinned_audience_snapshot_reference is not None:
                candidate["pinned_audience_snapshot_reference"] = pinned_audience_snapshot_reference

            values = self._validated_plan_values(
                plan.campaign_code,
                candidate["client_organization"],
                candidate["flight_start_date"],
                candidate["flight_end_date"],
                candidate["total_budget_usd"],
                candidate["allocations"],
                candidate["source_code_map"],
                candidate["attribution_window_days"],
                candidate["allowed_conversion_type_codes"],
                candidate["pinned_audience_snapshot_reference"],
            )
            snapshot: AudienceSnapshot = values["snapshot"]
            now = self._now()
            updated = CampaignPlanVersion(
                plan_version_id=plan.plan_version_id,
                campaign_code=plan.campaign_code,
                client_organization=values["client_organization"],
                version_number=None,
                status="draft",
                flight_start_date=values["flight_start_date"],
                flight_end_date=values["flight_end_date"],
                total_budget_usd=values["total_budget_usd"],
                allocations=[AllocationLine(**line) for line in values["allocations"]],
                source_code_map=[SourceCodeLine(**line) for line in values["source_code_map"]],
                attribution_window_days=values["attribution_window_days"],
                attribution_model="LAST_TOUCH",
                allowed_conversion_type_codes=values["allowed_conversion_type_codes"],
                pinned_audience_snapshot_reference=snapshot.snapshot_reference,
                pinned_audience_snapshot_version_number=snapshot.version_number,
                pinned_audience_member_count=int(snapshot.member_count or 0),
                pinned_audience_channel_contactable_counts=dict(snapshot.channel_contactable_counts or {}),
                issued_at=None,
                created_at=plan.created_at,
                updated_at=now,
            )
            self.config.plans[plan.plan_version_id] = updated
            return self._plan_full(updated)
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def publish_campaign_plan(self, plan_version_id: str, reason: Optional[str] = None) -> Dict[str, Any]:
        """Publish a draft as the next immutable numbered plan version and retire the version it replaces.

        Args:
            plan_version_id: Draft plan version ID to publish, e.g. PLAN-DRAFT-0001.
            reason: Reason this version replaces the prior published one, recorded on the superseded
                version, e.g. a corrected allocation or a newly pinned snapshot; omit when there is no prior.

        Returns:
            The published plan version with its new version_number, issued_at and superseded_plan_version_id;
            a non-draft plan or a no-longer-issued pinned snapshot is refused and nothing changes.
        """
        try:
            plan = self._plan_or_refuse(plan_version_id)
            if plan.status != "draft":
                raise _Refusal(
                    "plan_not_draft",
                    f"Plan version {plan.plan_version_id} is {plan.status} and cannot be published; only a draft can be published.",
                    "plan_version_id",
                )
            stated_reason: Optional[str] = None
            if reason is not None:
                stated_reason = _check_text(reason, "reason")
            values = self._validated_plan_values(
                plan.campaign_code,
                plan.client_organization,
                plan.flight_start_date,
                plan.flight_end_date,
                plan.total_budget_usd,
                [line.model_dump() for line in plan.allocations],
                [line.model_dump() for line in plan.source_code_map],
                plan.attribution_window_days,
                list(plan.allowed_conversion_type_codes),
                plan.pinned_audience_snapshot_reference,
            )
            snapshot: AudienceSnapshot = values["snapshot"]
            prior = [
                other
                for other in self.config.plans.values()
                if other.campaign_code == plan.campaign_code
                and other.status == "published"
                and other.plan_version_id != plan.plan_version_id
            ]
            number = self._next_plan_version(plan.campaign_code)
            now = self._now()
            published = CampaignPlanVersion(
                plan_version_id=f"PLAN-{plan.campaign_code}-{number:04d}",
                campaign_code=plan.campaign_code,
                client_organization=values["client_organization"],
                version_number=number,
                status="published",
                flight_start_date=values["flight_start_date"],
                flight_end_date=values["flight_end_date"],
                total_budget_usd=values["total_budget_usd"],
                allocations=[AllocationLine(**line) for line in values["allocations"]],
                source_code_map=[SourceCodeLine(**line) for line in values["source_code_map"]],
                attribution_window_days=values["attribution_window_days"],
                attribution_model="LAST_TOUCH",
                allowed_conversion_type_codes=values["allowed_conversion_type_codes"],
                pinned_audience_snapshot_reference=snapshot.snapshot_reference,
                pinned_audience_snapshot_version_number=snapshot.version_number,
                pinned_audience_member_count=int(snapshot.member_count or 0),
                pinned_audience_channel_contactable_counts=dict(snapshot.channel_contactable_counts or {}),
                issued_at=now,
                created_at=plan.created_at,
                updated_at=now,
            )
            superseded_ids: List[str] = []
            for other in sorted(prior, key=lambda item: (item.version_number or 0, item.plan_version_id)):
                other.status = "superseded"
                other.superseded_by_version_number = number
                other.superseded_at = now
                other.supersession_reason = stated_reason
                superseded_ids.append(other.plan_version_id)
            self.config.plans[published.plan_version_id] = published
            del self.config.plans[plan.plan_version_id]
            body = self._plan_full(published)
            body["superseded_plan_version_id"] = superseded_ids[-1] if superseded_ids else None
            body["superseded_plan_version_ids"] = superseded_ids
            return body
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def withdraw_campaign_plan(self, plan_version_id: str, reason: str) -> Dict[str, Any]:
        """Retire a published or superseded plan version created in error so it stops governing new report dates.

        Args:
            plan_version_id: Published or superseded plan version ID, e.g. PLAN-RGO-TRAIL26-0002.
            reason: Stated reason for the withdrawal, stored on the version, e.g. wrong client campaign.

        Returns:
            The withdrawn version with withdrawn_at, withdrawal_reason and cited_by_report_versions;
            a version still cited by a non-voided report, already withdrawn, or still a draft is refused.
        """
        try:
            plan = self._plan_or_refuse(plan_version_id)
            stated = _check_text(reason, "reason")
            if plan.status == "draft":
                raise _Refusal(
                    "plan_not_published",
                    f"Plan version {plan.plan_version_id} is still a draft; correct or abandon the draft instead of withdrawing it.",
                    "plan_version_id",
                )
            if plan.status == "withdrawn":
                raise _Refusal(
                    "plan_already_withdrawn",
                    f"Plan version {plan.plan_version_id} is already withdrawn.",
                    "plan_version_id",
                )
            citing = sorted(
                report.report_version_id
                for report in self.config.reports.values()
                if report.plan_version_cited == plan.plan_version_id and report.status != "voided"
            )
            if citing:
                raise _Refusal(
                    "plan_cited_by_report",
                    f"Report version {citing[0]} cites this plan version; void that report first.",
                    "plan_version_id",
                )
            plan.status = "withdrawn"
            plan.withdrawn_at = self._now()
            plan.withdrawal_reason = stated
            return {
                "plan_version_id": plan.plan_version_id,
                "campaign_code": plan.campaign_code,
                "version_number": plan.version_number,
                "status": plan.status,
                "withdrawn_at": plan.withdrawn_at,
                "withdrawal_reason": plan.withdrawal_reason,
                "cited_by_report_versions": [],
            }
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_audience_snapshots(
        self,
        campaign_code: Optional[str] = None,
        status: Optional[Literal["draft", "issued", "withdrawn"]] = None,
    ) -> Dict[str, Any]:
        """List the audience snapshot versions the AudienceBook desk issued, newest version first.

        Args:
            campaign_code: Campaign code whose snapshots to list, e.g. RGO-TRAIL26; omit for all campaigns.
            status: Optional filter: draft, issued or withdrawn; omit to return every status.

        Returns:
            {count, snapshots} with snapshot_reference, campaign_code, version_number, status, issued_at,
            member_count and channel_contactable_counts (null while draft); only issued snapshots are pinnable.
        """
        try:
            code: Optional[str] = None
            if campaign_code is not None:
                code = _check_text(campaign_code, "campaign_code")
            wanted: Optional[str] = None
            if status is not None:
                if not isinstance(status, str) or status not in ("draft", "issued", "withdrawn"):
                    raise _Refusal(
                        "invalid_status",
                        "status must be one of draft, issued, withdrawn.",
                        "status",
                    )
                wanted = status
            rows = [
                snapshot
                for snapshot in self.config.audience_snapshots.values()
                if (code is None or snapshot.campaign_code == code)
                and (wanted is None or snapshot.status == wanted)
            ]
            rows.sort(key=lambda item: (item.campaign_code, -item.version_number, item.snapshot_reference))
            return {"count": len(rows), "snapshots": [self._snapshot_row(item) for item in rows]}
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_channel_accounts(
        self,
        campaign_code: str,
        channel_code: Optional[Literal["PAID_SEARCH", "PAID_SOCIAL", "LOCAL_RADIO"]] = None,
    ) -> Dict[str, Any]:
        """Read the MediaDesk channel accounts linked to a campaign, with funding status and dated spend.

        Args:
            campaign_code: Campaign code the accounts are linked to, e.g. RGO-TRAIL26.
            channel_code: Optional filter: PAID_SEARCH, PAID_SOCIAL or LOCAL_RADIO; omit to return all three.

        Returns:
            {campaign_code, count, accounts} where each account carries its reference, channel code,
            tracking source code, currency, funding status and daily_spend lines copied from the buyer.
        """
        try:
            code = _check_text(campaign_code, "campaign_code")
            wanted: Optional[str] = None
            if channel_code is not None:
                if not isinstance(channel_code, str) or channel_code not in CHANNEL_CODES:
                    raise _Refusal(
                        "invalid_channel_code",
                        "channel_code must be one of PAID_SEARCH, PAID_SOCIAL, LOCAL_RADIO.",
                        "channel_code",
                    )
                wanted = channel_code
            rows = [
                account
                for account in self.config.channel_accounts.values()
                if account.campaign_code == code and (wanted is None or account.channel_code == wanted)
            ]
            rows.sort(key=lambda item: (CHANNEL_CODES.index(item.channel_code), item.account_reference))
            return {"campaign_code": code, "count": len(rows), "accounts": [self._account_row(item) for item in rows]}
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def get_channel_day_read(self, account_reference: str, spend_date: str) -> Dict[str, Any]:
        """Read the buyer's authoritative spend for one channel account on one date.

        Args:
            account_reference: Channel account reference from list_channel_accounts, e.g. ADS-884201.
            spend_date: Local America/Denver date to read spend for, format YYYY-MM-DD.

        Returns:
            The account's read for that date with account_reference, channel_code, tracking_source_code,
            channel_read_reference, spend_date, usd_spend and currency_code; an unknown account or a date
            with no spend line is refused.
        """
        try:
            reference = _check_text(account_reference, "account_reference")
            day = _check_date(spend_date, "spend_date")
            account = self.config.channel_accounts.get(reference)
            if account is None:
                raise _Refusal(
                    "account_not_found",
                    f"No channel account {reference} is known to MediaDesk.",
                    "account_reference",
                )
            spend = next((line for line in account.daily_spend if line.spend_date == day), None)
            if spend is None:
                raise _Refusal(
                    "no_channel_read",
                    f"Channel account {reference} has no spend line for {day}.",
                    "spend_date",
                )
            return {
                "account_reference": account.account_reference,
                "campaign_code": account.campaign_code,
                "channel_code": account.channel_code,
                "tracking_source_code": account.tracking_source_code,
                "channel_read_reference": f"MEDIAREAD-{account.account_reference}-{day}",
                "spend_date": day,
                "usd_spend": spend.usd_spend,
                "currency_code": account.currency_code,
            }
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_accepted_conversions(
        self,
        campaign_code: str,
        conversion_date: str,
        status: Optional[Literal["accepted", "voided"]] = None,
    ) -> Dict[str, Any]:
        """Read the ConversionDesk ledger for a campaign and conversion date.

        Args:
            campaign_code: Campaign code the conversions were attributed to, e.g. RGO-TRAIL26.
            conversion_date: Local America/Denver conversion date, format YYYY-MM-DD.
            status: Optional filter: accepted or voided; omit to return both.

        Returns:
            {campaign_code, conversion_date, count, conversions} newest first, each with its attribution
            fields; only accepted entries are counted by issue_campaign_report and voided ones surface as
            voided references.
        """
        try:
            code = _check_text(campaign_code, "campaign_code")
            day = _check_date(conversion_date, "conversion_date")
            wanted: Optional[str] = None
            if status is not None:
                if not isinstance(status, str) or status not in ("accepted", "voided"):
                    raise _Refusal("invalid_status", "status must be accepted or voided.", "status")
                wanted = status
            rows = [
                receipt
                for receipt in self.config.conversion_receipts.values()
                if receipt.attributed_campaign_code == code
                and receipt.conversion_date == day
                and (wanted is None or receipt.status == wanted)
            ]
            rows.sort(key=lambda item: (item.accepted_at, item.conversion_reference), reverse=True)
            return {
                "campaign_code": code,
                "conversion_date": day,
                "count": len(rows),
                "conversions": [self._receipt_row(item) for item in rows],
            }
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def issue_campaign_report(
        self,
        campaign_code: str,
        report_date: str,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Issue the next numbered report version for a campaign and local report date.

        Args:
            campaign_code: Campaign code to report on, e.g. RGO-TRAIL26.
            report_date: Local America/Denver calendar date to report, format YYYY-MM-DD; must fall inside
                the effective plan's inclusive flight window.
            reason: Stated reason for this issue, e.g. refreshing after the first accepted conversion or
                after a corrected channel read; stored as issue_reason.

        Returns:
            The new immutable report version with channel lines copied from the buyer's reads, counted
            conversion lines and totals; a missing channel read or no effective plan is refused and nothing
            is issued. A repeat issue for the same date creates the next version.
        """
        try:
            code = _check_text(campaign_code, "campaign_code")
            day = _check_date(report_date, "report_date")
            stated_reason: Optional[str] = None
            if reason is not None:
                stated_reason = _check_text(reason, "reason")
            plan = self._effective_plan(code, day)

            plan_channels = [line.channel_code for line in plan.allocations]
            reads: Dict[str, Dict[str, Any]] = {}
            for channel in plan_channels:
                account = next(
                    (
                        item
                        for item in sorted(
                            self.config.channel_accounts.values(),
                            key=lambda entry: entry.account_reference,
                        )
                        if item.campaign_code == code and item.channel_code == channel
                    ),
                    None,
                )
                if account is None:
                    raise _Refusal(
                        "missing_channel_read",
                        f"No MediaDesk channel account is linked to {channel} for {code}; no report version was issued.",
                        "report_date",
                    )
                spend = next((line for line in account.daily_spend if line.spend_date == day), None)
                if spend is None:
                    raise _Refusal(
                        "missing_channel_read",
                        f"No MediaDesk spend read for {channel} on {day}; no report version was issued.",
                        "report_date",
                    )
                reads[channel] = {
                    "account_reference": account.account_reference,
                    "tracking_source_code": account.tracking_source_code,
                    "channel_read_reference": f"MEDIAREAD-{account.account_reference}-{day}",
                    "usd_spend": spend.usd_spend,
                }

            allowed = set(plan.allowed_conversion_type_codes)
            receipts = [
                receipt
                for receipt in self.config.conversion_receipts.values()
                if receipt.attributed_campaign_code == code and receipt.conversion_date == day
            ]
            counted = [
                receipt
                for receipt in receipts
                if receipt.status == "accepted"
                and receipt.conversion_type_code in allowed
                and receipt.attributed_channel_code in plan_channels
            ]
            voided = [
                receipt
                for receipt in receipts
                if receipt.status == "voided" and receipt.attributed_channel_code in plan_channels
            ]

            channel_lines: List[ChannelLine] = []
            conversion_lines: List[ConversionLine] = []
            for channel in plan_channels:
                read = reads[channel]
                on_channel = sorted(
                    [item for item in counted if item.attributed_channel_code == channel],
                    key=lambda item: item.conversion_reference,
                )
                lead_count = sum(1 for item in on_channel if item.conversion_type_code == "LEAD_SUBMIT")
                purchase_count = sum(1 for item in on_channel if item.conversion_type_code == "PURCHASE")
                value_cents = sum(_cents_from_json(item.usd_value) for item in on_channel)
                channel_lines.append(
                    ChannelLine(
                        channel_code=channel,
                        account_reference=read["account_reference"],
                        tracking_source_code=read["tracking_source_code"],
                        channel_read_reference=read["channel_read_reference"],
                        usd_spend=read["usd_spend"],
                        accepted_lead_submit_count=lead_count,
                        accepted_purchase_count=purchase_count,
                        accepted_conversion_count=lead_count + purchase_count,
                        accepted_conversion_usd=_from_cents(value_cents),
                        voided_conversion_references=sorted(
                            item.conversion_reference
                            for item in voided
                            if item.attributed_channel_code == channel
                        ),
                    )
                )
                for item in on_channel:
                    conversion_lines.append(
                        ConversionLine(
                            conversion_reference=item.conversion_reference,
                            conversion_type_code=item.conversion_type_code,
                            usd_value=item.usd_value,
                            attributed_channel_code=item.attributed_channel_code,
                            attributed_campaign_code=item.attributed_campaign_code,
                            pinned_audience_snapshot_reference=item.pinned_audience_snapshot_reference,
                            acceptance_receipt_reference=item.acceptance_receipt_reference,
                        )
                    )

            total_spend_cents = sum(_cents_from_json(line.usd_spend) for line in channel_lines)
            total_value_cents = sum(_cents_from_json(line.accepted_conversion_usd) for line in channel_lines)
            total_count = sum(line.accepted_conversion_count for line in channel_lines)
            total_lead = sum(line.accepted_lead_submit_count for line in channel_lines)
            total_purchase = sum(line.accepted_purchase_count for line in channel_lines)
            number = self._next_report_version(code, day)
            report = CampaignReportVersion(
                report_version_id=f"RPT-{code}-{day}-{number:04d}",
                campaign_code=code,
                report_date=day,
                version_number=number,
                status="issued",
                plan_version_cited=plan.plan_version_id,
                plan_version_number_cited=plan.version_number or 0,
                pinned_audience_snapshot_reference_cited=plan.pinned_audience_snapshot_reference,
                issued_at=self._now(),
                issue_reason=stated_reason,
                channel_lines=channel_lines,
                conversion_lines=conversion_lines,
                total_usd_spend=_from_cents(total_spend_cents),
                total_accepted_conversion_count=total_count,
                total_accepted_lead_submit_count=total_lead,
                total_accepted_purchase_count=total_purchase,
                total_accepted_conversion_usd=_from_cents(total_value_cents),
                voided_at=None,
                void_reason=None,
            )
            self.config.reports[report.report_version_id] = report
            return self._report_full(report)
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_campaign_reports(
        self,
        campaign_code: str,
        report_date: Optional[str] = None,
        status: Optional[Literal["issued", "voided"]] = None,
        limit: Optional[int] = 50,
    ) -> Dict[str, Any]:
        """List report versions for a campaign or a single report date, newest first.

        Args:
            campaign_code: Campaign code whose report versions to list, e.g. RGO-TRAIL26.
            report_date: Optional local date filter, YYYY-MM-DD; omit to list every date for the campaign.
            status: Optional filter: issued or voided; omit to return both.
            limit: Maximum number of report versions to return, 1-100; defaults to 50.

        Returns:
            {campaign_code, count, report_versions} newest report date first and highest version first within
            a date, each row carrying header, totals and the cited plan and snapshot; every version stays
            listed, including voided ones.
        """
        try:
            code = _check_text(campaign_code, "campaign_code")
            day: Optional[str] = None
            if report_date is not None:
                day = _check_date(report_date, "report_date")
            wanted: Optional[str] = None
            if status is not None:
                if not isinstance(status, str) or status not in ("issued", "voided"):
                    raise _Refusal("invalid_status", "status must be issued or voided.", "status")
                wanted = status
            if limit is None:
                limit = 50
            limit = _check_int(limit, "limit", 1, 100)
            rows = [
                report
                for report in self.config.reports.values()
                if report.campaign_code == code
                and (day is None or report.report_date == day)
                and (wanted is None or report.status == wanted)
            ]
            rows.sort(key=lambda item: (item.report_date, item.version_number), reverse=True)
            return {
                "campaign_code": code,
                "count": min(len(rows), limit),
                "report_versions": [self._report_row(item) for item in rows[:limit]],
            }
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def get_campaign_report(
        self,
        campaign_code: str,
        report_date: str,
        version_number: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Read one report version in full, including channel lines, counted conversions and totals.

        Args:
            campaign_code: Campaign code of the report, e.g. RGO-TRAIL26.
            report_date: Local America/Denver report date, format YYYY-MM-DD.
            version_number: Specific report version number to read; omit for the highest non-voided version
                on that date.

        Returns:
            The complete report version with every channel line, every counted conversion line, voided
            references and totals; an unknown campaign, date or version is refused.
        """
        try:
            code = _check_text(campaign_code, "campaign_code")
            day = _check_date(report_date, "report_date")
            versions = [
                report
                for report in self.config.reports.values()
                if report.campaign_code == code and report.report_date == day
            ]
            if not versions:
                raise _Refusal(
                    "report_not_found",
                    f"No report version exists for {code} on {day}.",
                    "report_date",
                )
            if version_number is not None:
                wanted = _check_int(version_number, "version_number", 1, 1000000)
                match = next((item for item in versions if item.version_number == wanted), None)
                if match is None:
                    raise _Refusal(
                        "report_version_not_found",
                        f"No report version {wanted} exists for {code} on {day}.",
                        "version_number",
                    )
                return self._report_full(match)
            live = [item for item in versions if item.status != "voided"]
            pool = live if live else versions
            return self._report_full(max(pool, key=lambda item: item.version_number))
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def void_campaign_report(self, report_version_id: str, reason: str) -> Dict[str, Any]:
        """Void an issued report version while keeping its stored lines and totals readable.

        Args:
            report_version_id: Report version ID to void, from list_campaign_reports or an issue result,
                e.g. RPT-RGO-TRAIL26-2026-07-20-0002.
            reason: Stated reason for the void, stored as void_reason, e.g. issued for the wrong report date.

        Returns:
            The voided version with voided_at, void_reason, its preserved totals and current_version_number;
            an unknown or already voided version is refused and nothing changes.
        """
        try:
            reference = _check_text(report_version_id, "report_version_id")
            stated = _check_text(reason, "reason")
            report = self.config.reports.get(reference)
            if report is None:
                raise _Refusal(
                    "report_version_not_found",
                    "No report version matches that report_version_id.",
                    "report_version_id",
                )
            if report.status == "voided":
                raise _Refusal(
                    "report_already_voided",
                    f"Report version {report.report_version_id} is already voided.",
                    "report_version_id",
                )
            report.status = "voided"
            report.voided_at = self._now()
            report.void_reason = stated
            remaining = [
                item
                for item in self.config.reports.values()
                if item.campaign_code == report.campaign_code
                and item.report_date == report.report_date
                and item.status != "voided"
            ]
            return {
                "report_version_id": report.report_version_id,
                "campaign_code": report.campaign_code,
                "report_date": report.report_date,
                "version_number": report.version_number,
                "status": report.status,
                "voided_at": report.voided_at,
                "void_reason": report.void_reason,
                "total_usd_spend": report.total_usd_spend,
                "total_accepted_conversion_count": report.total_accepted_conversion_count,
                "current_version_number": max((item.version_number for item in remaining), default=None),
            }
        except _Refusal as refusal:
            return refusal.payload()


    @tool
    def record_conversion_receipt(
        self,
        conversion_reference: str,
        client_order_reference: str,
        conversion_type_code: Literal["LEAD_SUBMIT", "PURCHASE"],
        conversion_date: str,
        conversion_event_at: str,
        usd_value: float,
        attributed_channel_code: Literal["PAID_SEARCH", "PAID_SOCIAL", "LOCAL_RADIO"],
        attributed_campaign_code: str,
        pinned_audience_snapshot_reference: str,
        acceptance_receipt_reference: str,
        accepted_at: str,
        status: Literal["accepted", "voided"] = "accepted",
        voided_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Mirror an accepted or voided conversion receipt from ConversionDesk/MediaDesk into CampaignBoard.

        Args:
            conversion_reference: Conversion reference assigned by ConversionDesk, e.g. CNV-0001.
            client_order_reference: Client order reference the conversion belongs to, e.g. ORD-2026-0720-001.
            conversion_type_code: LEAD_SUBMIT or PURCHASE.
            conversion_date: Local America/Denver conversion date, YYYY-MM-DD.
            conversion_event_at: ISO-8601 instant of the underlying conversion event.
            usd_value: Conversion value in USD, non-negative, at most two decimals.
            attributed_channel_code: Attributed channel code: PAID_SEARCH, PAID_SOCIAL or LOCAL_RADIO.
            attributed_campaign_code: Campaign code the conversion is attributed to, e.g. RGO-TRAIL26.
            pinned_audience_snapshot_reference: Audience snapshot reference cited on the conversion.
            acceptance_receipt_reference: MediaDesk acceptance receipt reference, e.g. RCPT-1001.
            accepted_at: ISO-8601 instant MediaDesk accepted the submission.
            status: accepted or voided; default accepted.
            voided_at: ISO-8601 instant the conversion was voided when status is voided.

        Returns:
            The stored ConversionReceipt record; subsequent issue_campaign_report calls count accepted entries.
        """
        try:
            conv_ref = _check_text(conversion_reference, "conversion_reference")
            order_ref = _check_text(client_order_reference, "client_order_reference")
            if conversion_type_code not in ("LEAD_SUBMIT", "PURCHASE"):
                raise _Refusal(
                    "invalid_conversion_type",
                    "conversion_type_code must be LEAD_SUBMIT or PURCHASE.",
                    "conversion_type_code",
                )
            day = _check_date(conversion_date, "conversion_date")
            event_at = _check_timestamp(conversion_event_at, "conversion_event_at")
            cents = _to_cents(usd_value, "usd_value")
            if cents < 0:
                raise _Refusal("invalid_amount", "usd_value must be non-negative.", "usd_value")
            if attributed_channel_code not in CHANNEL_CODES:
                raise _Refusal(
                    "invalid_channel_code",
                    "attributed_channel_code must be PAID_SEARCH, PAID_SOCIAL or LOCAL_RADIO.",
                    "attributed_channel_code",
                )
            campaign = _check_text(attributed_campaign_code, "attributed_campaign_code")
            snap_ref = _check_text(pinned_audience_snapshot_reference, "pinned_audience_snapshot_reference")
            rcpt_ref = _check_text(acceptance_receipt_reference, "acceptance_receipt_reference")
            acc_at = _check_timestamp(accepted_at, "accepted_at")
            if status not in ("accepted", "voided"):
                raise _Refusal("invalid_status", "status must be accepted or voided.", "status")
            v_at: Optional[str] = None
            if status == "voided":
                v_at = _check_timestamp(voided_at, "voided_at") if voided_at is not None else self._now()
            entry = ConversionReceipt(
                conversion_reference=conv_ref,
                client_order_reference=order_ref,
                conversion_type_code=conversion_type_code,
                conversion_date=day,
                conversion_event_at=event_at,
                usd_value=_from_cents(cents),
                attributed_channel_code=attributed_channel_code,
                attributed_campaign_code=campaign,
                pinned_audience_snapshot_reference=snap_ref,
                acceptance_receipt_reference=rcpt_ref,
                status=status,
                accepted_at=acc_at,
                voided_at=v_at,
            )
            self.config.conversion_receipts[conv_ref] = entry
            return entry.model_dump()
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def record_audience_snapshot(
        self,
        snapshot_reference: str,
        campaign_code: str,
        version_number: int,
        issued_at: str,
        member_count: int,
        channel_contactable_counts: Dict[str, int],
        status: Literal["draft", "issued", "withdrawn"] = "issued",
    ) -> Dict[str, Any]:
        """Mirror an AudienceBook snapshot version into CampaignBoard so a plan draft can pin it.

        Args:
            snapshot_reference: Snapshot reference from AudienceBook, e.g. SNP-000001 or SNP-000001:2.
            campaign_code: Campaign code the snapshot covers, e.g. RGO-TRAIL26.
            version_number: Positive integer version number of the snapshot.
            issued_at: ISO-8601 instant the snapshot was issued.
            member_count: Non-negative total member count in the snapshot.
            channel_contactable_counts: Map of PAID_SEARCH, PAID_SOCIAL and LOCAL_RADIO to non-negative counts.
            status: draft, issued or withdrawn; default issued.

        Returns:
            The stored snapshot entry including the exact snapshot_reference key to pin on a plan draft.
        """
        try:
            raw_ref = _check_text(snapshot_reference, "snapshot_reference")
            code = _check_text(campaign_code, "campaign_code")
            ver = _check_int(version_number, "version_number", 1, 100000)
            iss_at = _check_timestamp(issued_at, "issued_at")
            members = _check_int(member_count, "member_count", 0, 100000000)
            if status not in ("draft", "issued", "withdrawn"):
                raise _Refusal("invalid_status", "status must be draft, issued or withdrawn.", "status")
            if not isinstance(channel_contactable_counts, dict):
                raise _Refusal(
                    "invalid_counts",
                    "channel_contactable_counts must map PAID_SEARCH, PAID_SOCIAL and LOCAL_RADIO to counts.",
                    "channel_contactable_counts",
                )
            counts: Dict[ChannelCode, int] = {}
            for ch in CHANNEL_CODES:
                if ch not in channel_contactable_counts:
                    raise _Refusal(
                        "invalid_counts",
                        f"channel_contactable_counts is missing {ch}.",
                        "channel_contactable_counts",
                    )
                counts[ch] = _check_int(channel_contactable_counts[ch], f"channel_contactable_counts.{ch}", 0, 100000000)
            stored_key = raw_ref
            existing = self.config.audience_snapshots.get(stored_key)
            if existing is not None and existing.version_number != ver:
                stored_key = f"{raw_ref}:v{ver}"
            snap = AudienceSnapshot(
                snapshot_reference=stored_key,
                campaign_code=code,
                version_number=ver,
                status=status,
                issued_at=iss_at,
                member_count=members,
                channel_contactable_counts=counts,
            )
            self.config.audience_snapshots[stored_key] = snap
            return self._snapshot_row(snap)
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def record_channel_day_read(
        self,
        account_reference: str,
        spend_date: str,
        usd_spend: float,
    ) -> Dict[str, Any]:
        """Mirror an updated authoritative MediaDesk daily spend read for one channel account and date.

        Args:
            account_reference: MediaDesk channel account reference, e.g. MDA-1001.
            spend_date: Local America/Denver calendar date, YYYY-MM-DD.
            usd_spend: Authoritative USD spend for that account and date, non-negative, at most two decimals.

        Returns:
            The updated channel day read that subsequent issue_campaign_report calls will cite.
        """
        try:
            ref = _check_text(account_reference, "account_reference")
            day = _check_date(spend_date, "spend_date")
            cents = _to_cents(usd_spend, "usd_spend")
            if cents < 0:
                raise _Refusal("invalid_amount", "usd_spend must be non-negative.", "usd_spend")
            account = self.config.channel_accounts.get(ref)
            if account is None:
                raise _Refusal(
                    "channel_account_not_found",
                    f"No MediaDesk channel account matches {ref}.",
                    "account_reference",
                )
            amount = _from_cents(cents)
            updated = False
            for line in account.daily_spend:
                if line.spend_date == day:
                    line.usd_spend = amount
                    updated = True
                    break
            if not updated:
                account.daily_spend.append(SpendLine(spend_date=day, usd_spend=amount))
            return {
                "account_reference": account.account_reference,
                "campaign_code": account.campaign_code,
                "channel_code": account.channel_code,
                "tracking_source_code": account.tracking_source_code,
                "spend_date": day,
                "channel_read_reference": f"MEDIAREAD-{account.account_reference}-{day}",
                "usd_spend": amount,
            }
        except _Refusal as refusal:
            return refusal.payload()


DATABASE_SCHEMA = [
    AllocationLine,
    SourceCodeLine,
    SpendLine,
    ChannelLine,
    ConversionLine,
    CampaignPlanVersion,
    CampaignReportVersion,
    AudienceSnapshot,
    ChannelAccount,
    ConversionReceipt,
    IssuedDocument,
    MainModel,
]

TOOL_CLASS = CampaignBoard
