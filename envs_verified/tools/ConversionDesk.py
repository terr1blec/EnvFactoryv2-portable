"""ConversionDesk - conversion matching, submission and deduplication desk for Camino Media."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# closed vocabularies
# ---------------------------------------------------------------------------

ChannelCode = Literal["PAID_SEARCH", "PAID_SOCIAL", "LOCAL_RADIO"]
ConversionTypeCode = Literal["LEAD_SUBMIT", "PURCHASE"]

CHANNEL_CODES: List[str] = ["PAID_SEARCH", "PAID_SOCIAL", "LOCAL_RADIO"]
CONVERSION_TYPE_CODES: List[str] = ["LEAD_SUBMIT", "PURCHASE"]

LeadWithdrawalReason = Literal[
    "WRONG_SOURCE_CODE", "WRONG_EMAIL", "WRONG_SUBMISSION_TIME", "MISTAKEN_ENTRY", "DUPLICATE_MIRROR"
]
SalesWithdrawalReason = Literal[
    "WRONG_EMAIL", "WRONG_ORDER_REFERENCE", "WRONG_AMOUNT", "WRONG_EVENT_TIME",
    "MISTAKEN_ENTRY", "DUPLICATE_MIRROR",
]
VoidReasonCode = Literal[
    "CONSENT_REVOKED", "MISTAKEN_MATCH", "WRONG_VALUE", "WRONG_EVENT_TIME", "DUPLICATE_ENTRY",
    "WRONG_ATTRIBUTION", "WRONG_CHANNEL", "WRONG_CAMPAIGN", "WRONG_SNAPSHOT",
]

UTC = timezone.utc


# ---------------------------------------------------------------------------
# small pure helpers
# ---------------------------------------------------------------------------

def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _parse_instant(value: object) -> Optional[datetime]:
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
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _fmt_instant(moment: datetime) -> str:
    moment = moment.astimezone(UTC)
    if moment.microsecond:
        frac = f"{moment.microsecond:06d}".rstrip("0")
        return moment.strftime("%Y-%m-%dT%H:%M:%S") + "." + frac + "Z"
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_local_date(value: object) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return None
    if parsed.strftime("%Y-%m-%d") != value:
        return None
    return parsed


def _denver_is_dst(moment: datetime) -> bool:
    year = moment.year
    march_first = datetime(year, 3, 1, 9, 0, tzinfo=UTC)
    start = march_first + timedelta(days=(6 - march_first.weekday()) % 7 + 7)
    november_first = datetime(year, 11, 1, 8, 0, tzinfo=UTC)
    end = november_first + timedelta(days=(6 - november_first.weekday()) % 7)
    return start <= moment < end


def _denver_local(moment: datetime) -> datetime:
    offset = -6 if _denver_is_dst(moment) else -7
    return moment + timedelta(hours=offset)


def _denver_date(moment: datetime) -> str:
    return _denver_local(moment).strftime("%Y-%m-%d")


def _dec(value: object) -> Decimal:
    return Decimal(str(value))


def _money(value: object) -> float:
    return float(_dec(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _valid_amount(value: object) -> Optional[float]:
    if not _is_num(value):
        return None
    try:
        dec = Decimal(str(value))
    except Exception:  # pragma: no cover - defensive
        return None
    if not dec.is_finite() or dec <= 0:
        return None
    if -dec.as_tuple().exponent > 2:
        return None
    return float(dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    payload: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


def _normalize_email(value: str) -> str:
    return value.strip().lower()


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------

class CampaignAttributionPolicy(BaseModel):
    policy_reference: str = Field(description="CAP-<campaign_reference>-<plan_version_number>.")
    campaign_reference: str = Field(description="Campaign code the plan version covers.")
    plan_version_number: int = Field(description="Version number of the mirrored CampaignBoard plan version.")
    client_organization: str = Field(description="Client the campaign runs for.")
    flight_start_date: str = Field(description="First flight day, America/Denver local date YYYY-MM-DD.")
    flight_end_date: str = Field(description="Last flight day, America/Denver local date YYYY-MM-DD.")
    attribution_window_days: int = Field(description="Attribution window length in days from the touch.")
    attribution_model: Literal["LAST_TOUCH"] = Field(description="Attribution model code.")
    allowed_conversion_type_codes: List[ConversionTypeCode] = Field(description="Submittable conversion types.")
    source_code_to_channel_map: Dict[str, ChannelCode] = Field(description="Tracking source code to channel code.")
    pinned_audience_snapshot_reference: str = Field(description="Pinned AudienceBook snapshot reference.")
    pinned_audience_snapshot_version_number: int = Field(description="Pinned snapshot version number.")
    is_current: bool = Field(description="True while new submissions attribute under this version.")
    superseded_by_policy_reference: Optional[str] = Field(default=None, description="Newer version, or null.")
    recorded_at: str = Field(description="Instant the mirror was recorded, ISO 8601 UTC.")


class LeadSubmissionRecord(BaseModel):
    lead_submission_reference: str = Field(description="Opaque LeadForms submission reference.")
    record_sequence: int = Field(description="Mirror revision for this reference, starting at 1.")
    form_code: str = Field(description="Form the submission came from.")
    customer_email: str = Field(description="Email exactly as supplied by LeadForms.")
    customer_email_normalized: str = Field(description="Trimmed, lowercased join key.")
    submitted_at: str = Field(description="Instant the form was submitted, ISO 8601 UTC.")
    tracking_source_code: str = Field(description="Tracking source code carried by the click.")
    stated_consent: bool = Field(description="Consent stated on the form version.")
    campaign_reference: Optional[str] = Field(default=None, description="Campaign carried on the handoff, or null.")
    status: Literal["ACTIVE", "WITHDRAWN"] = Field(description="ACTIVE while usable as a touch.")
    withdrawal_reason_code: Optional[LeadWithdrawalReason] = Field(default=None, description="Withdrawal reason.")
    withdrawn_at: Optional[str] = Field(default=None, description="Withdrawal instant, ISO 8601 UTC.")
    recorded_at: str = Field(description="Instant this revision was recorded, ISO 8601 UTC.")


class AuthorizedSalesEvent(BaseModel):
    event_reference: str = Field(description="Opaque SalesLedger event reference.")
    record_sequence: int = Field(description="Mirror revision for this reference, starting at 1.")
    order_reference: str = Field(description="Store order reference; dedup key component for PURCHASE.")
    customer_email: str = Field(description="Email exactly as served on the authorized read.")
    customer_email_normalized: str = Field(description="Trimmed, lowercased join key.")
    event_time: str = Field(description="Instant the sale occurred, ISO 8601 UTC.")
    amount_usd: float = Field(description="Sale amount in USD, two decimal places.")
    currency: Literal["USD"] = Field(description="Currency of amount_usd.")
    authorization_standing: Literal["AUTHORIZED", "REVOKED"] = Field(description="Sharing authorization standing.")
    revoked_at: Optional[str] = Field(default=None, description="Consent withdrawal instant, or null.")
    status: Literal["ACTIVE", "WITHDRAWN"] = Field(description="ACTIVE while usable as evidence.")
    withdrawal_reason_code: Optional[SalesWithdrawalReason] = Field(default=None, description="Withdrawal reason.")
    withdrawn_at: Optional[str] = Field(default=None, description="Withdrawal instant, ISO 8601 UTC.")
    recorded_at: str = Field(description="Instant this revision was recorded, ISO 8601 UTC.")


class ConversionSubmission(BaseModel):
    submission_reference: str = Field(description="CVD-##### minted here.")
    dedup_key: str = Field(description="<order>|PURCHASE or <lead>|LEAD_SUBMIT.")
    client_order_reference: Optional[str] = Field(default=None, description="Store order, null for LEAD_SUBMIT.")
    conversion_type_code: ConversionTypeCode = Field(description="LEAD_SUBMIT or PURCHASE.")
    conversion_event_at: str = Field(description="Instant the conversion happened, ISO 8601 UTC.")
    conversion_local_date: str = Field(description="America/Denver date of conversion_event_at.")
    value_usd: Optional[float] = Field(default=None, description="USD value, null for LEAD_SUBMIT.")
    currency: Optional[str] = Field(default=None, description="USD for PURCHASE, null for LEAD_SUBMIT.")
    customer_email_normalized: str = Field(description="Email the lead and sale were matched on.")
    campaign_reference: str = Field(description="Campaign the conversion was attributed to.")
    channel_code: ChannelCode = Field(description="Channel resolved from the source map.")
    tracking_source_code: str = Field(description="Source code of the matched touch.")
    audience_snapshot_reference: str = Field(description="Pinned snapshot reference at submission time.")
    audience_snapshot_version: int = Field(description="Pinned snapshot version at submission time.")
    attribution_policy_reference: str = Field(description="Policy the attribution was derived from.")
    matched_lead_submission_reference: str = Field(description="Touch driving the attribution.")
    matched_sales_event_reference: Optional[str] = Field(default=None, description="Sale behind the value.")
    status: Literal["ACCEPTED", "DUPLICATE", "REJECTED", "VOIDED"] = Field(description="Submission outcome.")
    receipt_reference: str = Field(description="Channel receipt answering this submission.")
    submitted_at: str = Field(description="Instant the submission crossed to the channel account.")
    voided_at: Optional[str] = Field(default=None, description="Retraction instant, or null.")
    void_reason_code: Optional[VoidReasonCode] = Field(default=None, description="Coded retraction reason.")
    void_receipt_reference: Optional[str] = Field(default=None, description="MDV-##### channel retraction.")
    replaces_submission_reference: Optional[str] = Field(default=None, description="Submission this replaces.")
    superseded_by_submission_reference: Optional[str] = Field(default=None, description="Replacement submission.")


class ChannelReceipt(BaseModel):
    receipt_reference: str = Field(description="MDR-##### minted here.")
    submission_reference: str = Field(description="Submission this receipt answers.")
    outcome: Literal["ACCEPTED", "DUPLICATE", "REJECTED"] = Field(description="Channel answer.")
    reason_code: Optional[Literal["RETRACTED_KEY_ALREADY_USED"]] = Field(default=None, description="Rejection reason.")
    duplicate_of_receipt_reference: Optional[str] = Field(default=None, description="Receipt holding the dedup key.")
    channel_account_reference: str = Field(description="Channel account named by the answer, MDA-<channel_code>.")
    channel_code: ChannelCode = Field(description="Channel the submission was routed to.")
    received_at: str = Field(description="Instant the channel answer was recorded, ISO 8601 UTC.")


class ConversionLedgerEntry(BaseModel):
    conversion_reference: str = Field(description="CVL-##### minted here.")
    submission_reference: str = Field(description="Submission that produced this entry.")
    client_order_reference: Optional[str] = Field(default=None, description="Store order, null for LEAD_SUBMIT.")
    conversion_type_code: ConversionTypeCode = Field(description="LEAD_SUBMIT or PURCHASE.")
    conversion_date: str = Field(description="America/Denver conversion date.")
    conversion_event_at: str = Field(description="Instant the conversion happened, ISO 8601 UTC.")
    usd_value: Optional[float] = Field(default=None, description="Counted USD value, null for LEAD_SUBMIT.")
    attributed_campaign_code: str = Field(description="Campaign the conversion is attributed to.")
    attributed_channel_code: ChannelCode = Field(description="Channel the conversion is attributed to.")
    pinned_audience_snapshot_reference: str = Field(description="Snapshot reference attributed under.")
    pinned_audience_snapshot_version: int = Field(description="Snapshot version attributed under.")
    acceptance_receipt_reference: str = Field(description="ACCEPTED receipt that counted this entry.")
    status: Literal["ACCEPTED", "VOIDED"] = Field(description="ACCEPTED while counted.")
    accepted_at: str = Field(description="Instant the entry was counted, ISO 8601 UTC.")
    voided_at: Optional[str] = Field(default=None, description="Retraction instant, or null.")
    void_reason_code: Optional[VoidReasonCode] = Field(default=None, description="Coded retraction reason.")
    replaced_by_conversion_reference: Optional[str] = Field(default=None, description="Correcting entry, or null.")


def _opening_policies() -> Dict[str, CampaignAttributionPolicy]:
    policy = CampaignAttributionPolicy(
        policy_reference="CAP-RGO-TRAIL26-1",
        campaign_reference="RGO-TRAIL26",
        plan_version_number=1,
        client_organization="Rio Grande Outfitters",
        flight_start_date="2026-07-20",
        flight_end_date="2026-08-16",
        attribution_window_days=30,
        attribution_model="LAST_TOUCH",
        allowed_conversion_type_codes=["LEAD_SUBMIT", "PURCHASE"],
        source_code_to_channel_map={
            "TRAIL-SEARCH": "PAID_SEARCH",
            "TRAIL-SOCIAL": "PAID_SOCIAL",
            "TRAIL-RADIO": "LOCAL_RADIO",
        },
        pinned_audience_snapshot_reference="ABS-RGO-20260715-1",
        pinned_audience_snapshot_version_number=1,
        is_current=True,
        superseded_by_policy_reference=None,
        recorded_at="2026-07-16T16:20:00Z",
    )
    return {policy.policy_reference: policy}


class ConversionDeskModel(BaseModel):
    current_time: str = Field(default="2026-07-20T15:00:00+00:00", description="Runtime clock, ISO 8601.")
    campaign_policies: Dict[str, CampaignAttributionPolicy] = Field(default_factory=_opening_policies)
    lead_submissions: Dict[str, LeadSubmissionRecord] = Field(default_factory=dict)
    lead_submission_history: List[LeadSubmissionRecord] = Field(default_factory=list)
    sales_events: Dict[str, AuthorizedSalesEvent] = Field(default_factory=dict)
    sales_event_history: List[AuthorizedSalesEvent] = Field(default_factory=list)
    submissions: Dict[str, ConversionSubmission] = Field(default_factory=dict)
    receipts: Dict[str, ChannelReceipt] = Field(default_factory=dict)
    ledger_entries: Dict[str, ConversionLedgerEntry] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/campaign_policies",
        "/lead_submissions",
        "/lead_submission_history",
        "/sales_events",
        "/sales_event_history",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/submissions",
        "/receipts",
        "/ledger_entries",
    ],
    "collections": {
        "/campaign_policies": {"key": "policy_reference"},
        "/lead_submissions": {"key": "lead_submission_reference"},
        "/sales_events": {"key": "event_reference"},
        "/submissions": {"key": "submission_reference"},
        "/receipts": {"key": "receipt_reference"},
        "/ledger_entries": {"key": "conversion_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants Seed/Advance may not break: mirrors, receipts and ledger links."""
    lead_refs = set((after.get("lead_submissions") or {}).keys())
    for row in after.get("lead_submission_history") or []:
        if isinstance(row, dict) and isinstance(row.get("lead_submission_reference"), str):
            lead_refs.add(row["lead_submission_reference"])
    sale_refs = set((after.get("sales_events") or {}).keys())
    for row in after.get("sales_event_history") or []:
        if isinstance(row, dict) and isinstance(row.get("event_reference"), str):
            sale_refs.add(row["event_reference"])
    submissions = after.get("submissions") or {}
    for ref, sub in submissions.items():
        if not isinstance(sub, dict):
            continue
        lead_ref = sub.get("matched_lead_submission_reference")
        if lead_ref not in lead_refs:
            raise ValueError(
                f"submission {ref} matched_lead_submission_reference {lead_ref!r} is not a recorded lead "
                f"mirror; accepted values are {sorted(lead_refs)}"
            )
        sale_ref = sub.get("matched_sales_event_reference")
        if sale_ref is not None and sale_ref not in sale_refs:
            raise ValueError(
                f"submission {ref} matched_sales_event_reference {sale_ref!r} is not a recorded sales "
                f"mirror; accepted values are {sorted(sale_refs)}"
            )
    for ref, receipt in (after.get("receipts") or {}).items():
        if isinstance(receipt, dict) and receipt.get("submission_reference") not in submissions:
            raise ValueError(
                f"receipt {ref} submission_reference {receipt.get('submission_reference')!r} is not a "
                f"recorded submission; accepted values are {sorted(submissions)}"
            )
    for ref, entry in (after.get("ledger_entries") or {}).items():
        if not isinstance(entry, dict):
            continue
        if entry.get("submission_reference") not in submissions:
            raise ValueError(
                f"ledger entry {ref} submission_reference {entry.get('submission_reference')!r} is not a "
                f"recorded submission; accepted values are {sorted(submissions)}"
            )
        campaign = entry.get("attributed_campaign_code")
        if campaign not in (after.get("campaign_policies") or {}):
            policies = [
                row for row in (after.get("campaign_policies") or {}).values()
                if isinstance(row, dict) and row.get("campaign_reference") == campaign
            ]
            if not policies:
                raise ValueError(
                    f"ledger entry {ref} attributed_campaign_code {campaign!r} has no recorded campaign "
                    "policy; record the policy mirror before authoring ledger rows"
                )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------

class ConversionDesk:
    """Tracking specialist's conversion matching, submission and dedup desk."""

    def __init__(self, config: dict) -> None:
        self.config = ConversionDeskModel(**config)

    # -- clock ------------------------------------------------------------
    def _now(self) -> datetime:
        moment = _parse_instant(self.config.current_time)
        if moment is None:
            moment = datetime(2026, 7, 20, 15, 0, tzinfo=UTC)
        return moment

    def _now_str(self) -> str:
        return _fmt_instant(self._now())

    # -- id allocation ----------------------------------------------------
    @staticmethod
    def _next_ref(prefix: str, keys) -> str:
        highest = 0
        for key in keys:
            if isinstance(key, str) and key.startswith(prefix):
                tail = key[len(prefix):]
                if tail.isdigit():
                    highest = max(highest, int(tail))
        return f"{prefix}{highest + 1:05d}"

    def _next_void_ref(self) -> str:
        highest = 0
        for submission in self.config.submissions.values():
            value = submission.void_receipt_reference
            if isinstance(value, str) and value.startswith("MDV-") and value[4:].isdigit():
                highest = max(highest, int(value[4:]))
        return f"MDV-{highest + 1:05d}"

    # -- lookups ----------------------------------------------------------
    def _policies_for(self, campaign_reference: str) -> List[CampaignAttributionPolicy]:
        rows = [p for p in self.config.campaign_policies.values() if p.campaign_reference == campaign_reference]
        rows.sort(key=lambda p: (p.plan_version_number, p.policy_reference))
        return rows

    def _current_policy(self, campaign_reference: str) -> Optional[CampaignAttributionPolicy]:
        rows = [p for p in self._policies_for(campaign_reference) if p.is_current]
        return rows[-1] if rows else None

    # -- serializers ------------------------------------------------------
    @staticmethod
    def _policy_payload(policy: CampaignAttributionPolicy) -> dict:
        return {
            "policy_reference": policy.policy_reference,
            "campaign_reference": policy.campaign_reference,
            "plan_version_number": policy.plan_version_number,
            "client_organization": policy.client_organization,
            "flight_start_date": policy.flight_start_date,
            "flight_end_date": policy.flight_end_date,
            "attribution_window_days": policy.attribution_window_days,
            "attribution_model": policy.attribution_model,
            "allowed_conversion_type_codes": list(policy.allowed_conversion_type_codes),
            "source_code_to_channel_map": dict(policy.source_code_to_channel_map),
            "pinned_audience_snapshot_reference": policy.pinned_audience_snapshot_reference,
            "pinned_audience_snapshot_version_number": policy.pinned_audience_snapshot_version_number,
            "is_current": policy.is_current,
            "superseded_by_policy_reference": policy.superseded_by_policy_reference,
            "recorded_at": policy.recorded_at,
        }

    @staticmethod
    def _lead_payload(lead: LeadSubmissionRecord) -> dict:
        return {
            "lead_submission_reference": lead.lead_submission_reference,
            "record_sequence": lead.record_sequence,
            "form_code": lead.form_code,
            "customer_email": lead.customer_email,
            "customer_email_normalized": lead.customer_email_normalized,
            "submitted_at": lead.submitted_at,
            "tracking_source_code": lead.tracking_source_code,
            "stated_consent": lead.stated_consent,
            "campaign_reference": lead.campaign_reference,
            "status": lead.status,
            "withdrawal_reason_code": lead.withdrawal_reason_code,
            "withdrawn_at": lead.withdrawn_at,
            "recorded_at": lead.recorded_at,
        }

    @staticmethod
    def _sale_payload(sale: AuthorizedSalesEvent) -> dict:
        return {
            "event_reference": sale.event_reference,
            "record_sequence": sale.record_sequence,
            "order_reference": sale.order_reference,
            "customer_email": sale.customer_email,
            "customer_email_normalized": sale.customer_email_normalized,
            "event_time": sale.event_time,
            "amount_usd": _money(sale.amount_usd),
            "currency": sale.currency,
            "authorization_standing": sale.authorization_standing,
            "revoked_at": sale.revoked_at,
            "status": sale.status,
            "withdrawal_reason_code": sale.withdrawal_reason_code,
            "withdrawn_at": sale.withdrawn_at,
            "recorded_at": sale.recorded_at,
        }

    @staticmethod
    def _receipt_payload(receipt: ChannelReceipt) -> dict:
        return {
            "receipt_reference": receipt.receipt_reference,
            "outcome": receipt.outcome,
            "reason_code": receipt.reason_code,
            "duplicate_of_receipt_reference": receipt.duplicate_of_receipt_reference,
            "channel_account_reference": receipt.channel_account_reference,
            "channel_code": receipt.channel_code,
            "received_at": receipt.received_at,
        }

    @staticmethod
    def _submission_payload(submission: ConversionSubmission) -> dict:
        return {
            "submission_reference": submission.submission_reference,
            "dedup_key": submission.dedup_key,
            "client_order_reference": submission.client_order_reference,
            "conversion_type_code": submission.conversion_type_code,
            "conversion_event_at": submission.conversion_event_at,
            "conversion_local_date": submission.conversion_local_date,
            "value_usd": None if submission.value_usd is None else _money(submission.value_usd),
            "currency": submission.currency,
            "customer_email_normalized": submission.customer_email_normalized,
            "campaign_reference": submission.campaign_reference,
            "channel_code": submission.channel_code,
            "tracking_source_code": submission.tracking_source_code,
            "audience_snapshot_reference": submission.audience_snapshot_reference,
            "audience_snapshot_version": submission.audience_snapshot_version,
            "attribution_policy_reference": submission.attribution_policy_reference,
            "matched_lead_submission_reference": submission.matched_lead_submission_reference,
            "matched_sales_event_reference": submission.matched_sales_event_reference,
            "status": submission.status,
            "submitted_at": submission.submitted_at,
            "voided_at": submission.voided_at,
            "void_reason_code": submission.void_reason_code,
            "void_receipt_reference": submission.void_receipt_reference,
            "replaces_submission_reference": submission.replaces_submission_reference,
            "superseded_by_submission_reference": submission.superseded_by_submission_reference,
        }

    @staticmethod
    def _ledger_payload(entry: ConversionLedgerEntry) -> dict:
        return {
            "conversion_reference": entry.conversion_reference,
            "submission_reference": entry.submission_reference,
            "client_order_reference": entry.client_order_reference,
            "conversion_type_code": entry.conversion_type_code,
            "conversion_date": entry.conversion_date,
            "conversion_event_at": entry.conversion_event_at,
            "usd_value": None if entry.usd_value is None else _money(entry.usd_value),
            "attributed_campaign_code": entry.attributed_campaign_code,
            "attributed_channel_code": entry.attributed_channel_code,
            "pinned_audience_snapshot_reference": entry.pinned_audience_snapshot_reference,
            "pinned_audience_snapshot_version": entry.pinned_audience_snapshot_version,
            "acceptance_receipt_reference": entry.acceptance_receipt_reference,
            "status": entry.status,
            "accepted_at": entry.accepted_at,
            "voided_at": entry.voided_at,
            "void_reason_code": entry.void_reason_code,
            "replaced_by_conversion_reference": entry.replaced_by_conversion_reference,
        }

    # -- paging -----------------------------------------------------------
    @staticmethod
    def _chain_refs(submissions: Dict[str, ConversionSubmission], start: str) -> List[str]:
        seen: List[str] = [start]
        cursor: Optional[str] = start
        while cursor is not None:
            row = submissions.get(cursor)
            if row is None:
                break
            nxt = row.replaces_submission_reference
            if nxt is None or nxt in seen or nxt not in submissions:
                break
            seen.insert(0, nxt)
            cursor = nxt
        cursor = start
        while cursor is not None:
            row = submissions.get(cursor)
            if row is None:
                break
            nxt = row.superseded_by_submission_reference
            if nxt is None or nxt in seen or nxt not in submissions:
                break
            seen.append(nxt)
            cursor = nxt
        return seen

    @staticmethod
    def _paging(limit: object, offset: object):
        if not _is_int(limit) or limit < 1 or limit > 100:
            return None, None, _err("INVALID_ARGUMENT", "limit must be an integer between 1 and 100.", "limit")
        if not _is_int(offset) or offset < 0:
            return None, None, _err("INVALID_ARGUMENT", "offset must be an integer of 0 or more.", "offset")
        return limit, offset, None

    @staticmethod
    def _page(items: List[dict], limit: int, offset: int) -> dict:
        return {
            "total_count": len(items),
            "limit": limit,
            "offset": offset,
            "items": items[offset:offset + limit],
        }

    # -- shared submission evaluation -------------------------------------
    def _dedup_state(self, dedup_key: str, exclude: Optional[str] = None):
        holder = None
        voided = None
        ordered = sorted(
            self.config.submissions.values(),
            key=lambda s: (s.submitted_at, s.submission_reference),
        )
        for submission in ordered:
            if submission.dedup_key != dedup_key:
                continue
            if exclude is not None and submission.submission_reference == exclude:
                continue
            if submission.status == "ACCEPTED" and holder is None:
                holder = submission
            elif submission.status == "VOIDED" and voided is None:
                voided = submission
        return holder, voided

    def _evaluate(self, policy: CampaignAttributionPolicy, campaign_reference: str,
                  conversion_type_code: str, lead: LeadSubmissionRecord,
                  sale: Optional[AuthorizedSalesEvent], order_reference: Optional[str]):
        """Derive attribution from stored evidence; return (derived, error)."""
        lead_at = _parse_instant(lead.submitted_at)
        if lead_at is None:
            return None, _err("INVALID_INSTANT", "The lead submission instant cannot be parsed.",
                              "lead_submission_reference")
        if conversion_type_code not in policy.allowed_conversion_type_codes:
            return None, _err(
                "CONVERSION_TYPE_NOT_ALLOWED",
                f"Conversion type {conversion_type_code} is not allowed by policy {policy.policy_reference}.",
                "conversion_type_code",
            )
        if lead.campaign_reference is not None and lead.campaign_reference != campaign_reference:
            return None, _err(
                "CAMPAIGN_MISMATCH",
                f"Lead submission {lead.lead_submission_reference} carries campaign "
                f"{lead.campaign_reference}, not {campaign_reference}.",
                "lead_submission_reference",
            )

        if conversion_type_code == "PURCHASE":
            if sale is None:
                return None, _err(
                    "SALES_EVENT_NOT_FOUND",
                    "A PURCHASE conversion requires the mirrored authorized sale event_reference.",
                    "event_reference",
                )
            if sale.status != "ACTIVE":
                return None, _err(
                    "SALES_EVENT_WITHDRAWN",
                    f"Sales event {sale.event_reference} is withdrawn and cannot back a submission.",
                    "event_reference",
                )
            if order_reference is not None and order_reference != sale.order_reference:
                return None, _err(
                    "ORDER_REFERENCE_MISMATCH",
                    f"Order reference {order_reference} does not match the mirrored sale order "
                    f"{sale.order_reference}.",
                    "order_reference",
                )
            if sale.authorization_standing != "AUTHORIZED":
                return None, _err(
                    "SALE_NOT_AUTHORIZED",
                    f"Event {sale.event_reference} is not currently authorized for sharing with the agency, "
                    "so no conversion may be submitted.",
                    "event_reference",
                )
            if sale.currency != "USD":
                return None, _err("CURRENCY_MISMATCH", "Only USD sales may be converted.", "event_reference")
            amount = _valid_amount(sale.amount_usd)
            if amount is None:
                return None, _err("INVALID_AMOUNT", "The mirrored sale amount is not a positive USD value "
                                                    "with at most two decimals.", "event_reference")
            event_at = _parse_instant(sale.event_time)
            if event_at is None:
                return None, _err("INVALID_INSTANT", "The sale event instant cannot be parsed.", "event_reference")
            if event_at < lead_at:
                return None, _err(
                    "CONVERSION_PRECEDES_TOUCH",
                    f"Sale {sale.event_reference} at {sale.event_time} precedes touch "
                    f"{lead.lead_submission_reference} at {lead.submitted_at}.",
                    "event_reference",
                )
            window = timedelta(days=policy.attribution_window_days)
            if event_at - lead_at > window:
                return None, _err(
                    "OUTSIDE_ATTRIBUTION_WINDOW",
                    f"Sale {sale.event_reference} falls outside the {policy.attribution_window_days}-day "
                    "attribution window measured from the touch.",
                    "event_reference",
                )
            for other in sorted(self.config.lead_submissions.values(),
                                key=lambda l: (l.submitted_at, l.lead_submission_reference)):
                if other.status != "ACTIVE":
                    continue
                if other.lead_submission_reference == lead.lead_submission_reference:
                    continue
                if other.customer_email_normalized != lead.customer_email_normalized:
                    continue
                other_at = _parse_instant(other.submitted_at)
                if other_at is None:
                    continue
                if lead_at < other_at <= event_at and (event_at - other_at) <= window:
                    return None, _err(
                        "TOUCH_NOT_LAST_TOUCH",
                        f"Lead submission {other.lead_submission_reference} is a later touch for "
                        f"{lead.customer_email_normalized} inside the window for "
                        f"{sale.event_reference}; last touch governs.",
                        "lead_submission_reference",
                    )
            order_ref: Optional[str] = sale.order_reference
            value: Optional[float] = amount
            currency: Optional[str] = "USD"
            sale_ref: Optional[str] = sale.event_reference
            dedup_key = f"{sale.order_reference}|PURCHASE"
        else:
            event_at = lead_at
            order_ref = None
            value = None
            currency = None
            sale_ref = None
            dedup_key = f"{lead.lead_submission_reference}|LEAD_SUBMIT"

        flight_start = _parse_local_date(policy.flight_start_date)
        flight_end = _parse_local_date(policy.flight_end_date)
        if flight_start is None or flight_end is None or flight_start > flight_end:
            return None, _err("INVALID_FLIGHT_WINDOW", f"Policy {policy.policy_reference} has an invalid flight "
                                                       "window.", "policy_reference")
        touch_local = _denver_local(lead_at).date()
        if touch_local < flight_start.date() or touch_local > flight_end.date():
            return None, _err(
                "TOUCH_OUTSIDE_FLIGHT",
                f"Touch {lead.lead_submission_reference} falls on {touch_local.isoformat()}, outside the flight "
                f"window {policy.flight_start_date} to {policy.flight_end_date}.",
                "lead_submission_reference",
            )
        if event_at > self._now():
            return None, _err(
                "FUTURE_CONVERSION_TIME",
                f"The conversion instant {_fmt_instant(event_at)} is later than the current time "
                f"{self._now_str()}.",
                "lead_submission_reference",
            )
        channel = policy.source_code_to_channel_map.get(lead.tracking_source_code)
        if channel is None:
            return None, _err(
                "SOURCE_CODE_UNMAPPED",
                f"Tracking source code {lead.tracking_source_code} appears in no map on policy "
                f"{policy.policy_reference}.",
                "lead_submission_reference",
            )

        derived = {
            "dedup_key": dedup_key,
            "client_order_reference": order_ref,
            "conversion_type_code": conversion_type_code,
            "conversion_event_at": _fmt_instant(event_at),
            "conversion_local_date": _denver_date(event_at),
            "value_usd": value,
            "currency": currency,
            "customer_email_normalized": lead.customer_email_normalized,
            "campaign_reference": campaign_reference,
            "channel_code": channel,
            "tracking_source_code": lead.tracking_source_code,
            "audience_snapshot_reference": policy.pinned_audience_snapshot_reference,
            "audience_snapshot_version": policy.pinned_audience_snapshot_version_number,
            "attribution_policy_reference": policy.policy_reference,
            "matched_lead_submission_reference": lead.lead_submission_reference,
            "matched_sales_event_reference": sale_ref,
        }
        return derived, None

    # ------------------------------------------------------------------
    # tool implementations
    # ------------------------------------------------------------------
    @tool
    def get_campaign_policy(
        self,
        campaign_reference: str,
        policy_reference: Optional[str] = None,
        include_superseded: bool = False,
    ) -> dict:
        """Read the mirrored CampaignBoard plan version used to attribute conversions.

        Args:
            campaign_reference: Campaign code whose plan version is mirrored, e.g. RGO-TRAIL26.
            policy_reference: Optional policy reference such as CAP-RGO-TRAIL26-1 to read one
                specific plan version instead of the current one.
            include_superseded: When true, also return superseded plan versions for the campaign;
                defaults to false.

        Returns:
            Object with campaign_reference, current_policy_reference and policies, each carrying
            the flight window, attribution window and model, allowed conversion types, source map
            and pinned audience snapshot.
        """
        if not isinstance(campaign_reference, str) or not campaign_reference.strip():
            return _err("INVALID_ARGUMENT", "campaign_reference must be a non-empty string.",
                        "campaign_reference")
        if policy_reference is not None and not isinstance(policy_reference, str):
            return _err("INVALID_ARGUMENT", "policy_reference must be a string or omitted.",
                        "policy_reference")
        if not isinstance(include_superseded, bool):
            return _err("INVALID_ARGUMENT", "include_superseded must be a boolean.",
                        "include_superseded")
        current = self._current_policy(campaign_reference)
        if policy_reference is not None:
            chosen = self.config.campaign_policies.get(policy_reference)
            if chosen is None:
                return _err(
                    "CAMPAIGN_POLICY_NOT_FOUND",
                    f"No attribution policy is recorded with reference {policy_reference}.",
                    "policy_reference",
                )
            if chosen.campaign_reference != campaign_reference:
                return _err(
                    "POLICY_CAMPAIGN_MISMATCH",
                    f"Policy {policy_reference} covers campaign {chosen.campaign_reference}, not "
                    f"{campaign_reference}.",
                    "policy_reference",
                )
            rows = [chosen]
        else:
            if current is None:
                return _err(
                    "CAMPAIGN_POLICY_NOT_FOUND",
                    f"No attribution policy is recorded for campaign {campaign_reference}.",
                    "campaign_reference",
                )
            rows = self._policies_for(campaign_reference) if include_superseded else [current]
        return {
            "campaign_reference": campaign_reference,
            "current_policy_reference": current.policy_reference if current is not None else None,
            "policies": [self._policy_payload(row) for row in rows],
        }

    @tool
    def record_campaign_policy(
        self,
        campaign_reference: str,
        plan_version_number: int,
        client_organization: str,
        flight_start_date: str,
        flight_end_date: str,
        attribution_window_days: int,
        attribution_model: str,
        allowed_conversion_type_codes: List[str],
        source_code_to_channel_map: Dict[str, str],
        pinned_audience_snapshot_reference: str,
        pinned_audience_snapshot_version_number: int,
    ) -> dict:
        """Mirror a published CampaignBoard plan version; a newer version supersedes the current one.

        Args:
            campaign_reference: Campaign code the plan version covers, e.g. RGO-TRAIL26.
            plan_version_number: Published plan version; must exceed every recorded version for the
                campaign.
            client_organization: Client organization the campaign runs for.
            flight_start_date: First flight day, America/Denver local date YYYY-MM-DD.
            flight_end_date: Last flight day, America/Denver local date YYYY-MM-DD.
            attribution_window_days: Attribution window length in days from the touch, 1-90.
            attribution_model: Attribution model code; only LAST_TOUCH is accepted.
            allowed_conversion_type_codes: Conversion type codes that may be submitted, drawn from
                LEAD_SUBMIT and PURCHASE.
            source_code_to_channel_map: Object mapping tracking source codes to channel codes;
                values must be PAID_SEARCH, PAID_SOCIAL or LOCAL_RADIO.
            pinned_audience_snapshot_reference: AudienceBook snapshot reference the plan pins.
            pinned_audience_snapshot_version_number: Numbered snapshot version the plan pins.

        Returns:
            The stored policy with its policy_reference and is_current flag, plus
            superseded_policy_reference naming the version it replaced (null when it replaced none).
        """
        if not isinstance(campaign_reference, str) or not campaign_reference.strip():
            return _err("INVALID_ARGUMENT", "campaign_reference must be a non-empty string.",
                        "campaign_reference")
        if not _is_int(plan_version_number):
            return _err("INVALID_ARGUMENT", "plan_version_number must be an integer.",
                        "plan_version_number")
        if not isinstance(client_organization, str) or not client_organization.strip():
            return _err("INVALID_ARGUMENT", "client_organization must be a non-empty string.",
                        "client_organization")
        start = _parse_local_date(flight_start_date)
        if start is None:
            return _err("INVALID_FLIGHT_WINDOW",
                        f"flight_start_date {flight_start_date!r} is not a YYYY-MM-DD date.",
                        "flight_start_date")
        end = _parse_local_date(flight_end_date)
        if end is None:
            return _err("INVALID_FLIGHT_WINDOW",
                        f"flight_end_date {flight_end_date!r} is not a YYYY-MM-DD date.",
                        "flight_end_date")
        if start > end:
            return _err("INVALID_FLIGHT_WINDOW",
                        f"flight_start_date {flight_start_date} is after flight_end_date "
                        f"{flight_end_date}.", "flight_start_date")
        if not _is_int(attribution_window_days) or not 1 <= attribution_window_days <= 90:
            return _err("INVALID_ATTRIBUTION_WINDOW",
                        "attribution_window_days must be an integer between 1 and 90.",
                        "attribution_window_days")
        if not isinstance(attribution_model, str) or attribution_model != "LAST_TOUCH":
            return _err("INVALID_ATTRIBUTION_MODEL",
                        f"attribution_model {attribution_model!r} is not supported; only LAST_TOUCH is "
                        "accepted.", "attribution_model")
        if not isinstance(allowed_conversion_type_codes, list) or not allowed_conversion_type_codes:
            return _err("INVALID_CONVERSION_TYPE_CODE",
                        "allowed_conversion_type_codes must be a non-empty list of conversion type "
                        f"codes from {CONVERSION_TYPE_CODES}.", "allowed_conversion_type_codes")
        types: List[str] = []
        for code in allowed_conversion_type_codes:
            if not isinstance(code, str) or code not in CONVERSION_TYPE_CODES:
                return _err("INVALID_CONVERSION_TYPE_CODE",
                            f"Conversion type code {code!r} is not one of {CONVERSION_TYPE_CODES}.",
                            "allowed_conversion_type_codes")
            if code not in types:
                types.append(code)
        if not isinstance(source_code_to_channel_map, dict) or not source_code_to_channel_map:
            return _err("INVALID_SOURCE_CODE_MAP",
                        "source_code_to_channel_map must be a non-empty object of tracking source "
                        "code to channel code.", "source_code_to_channel_map")
        mapping: Dict[str, str] = {}
        for source_code, channel_code in source_code_to_channel_map.items():
            if not isinstance(source_code, str) or not source_code.strip():
                return _err("INVALID_SOURCE_CODE_MAP",
                            f"Tracking source code {source_code!r} must be a non-empty string.",
                            "source_code_to_channel_map")
            if not isinstance(channel_code, str) or channel_code not in CHANNEL_CODES:
                return _err("INVALID_CHANNEL_CODE",
                            f"Channel code {channel_code!r} for source code {source_code} is not one of "
                            f"{CHANNEL_CODES}.", "source_code_to_channel_map")
            mapping[source_code] = channel_code
        if not isinstance(pinned_audience_snapshot_reference, str) or \
                not pinned_audience_snapshot_reference.strip():
            return _err("INVALID_ARGUMENT",
                        "pinned_audience_snapshot_reference must be a non-empty string.",
                        "pinned_audience_snapshot_reference")
        if not _is_int(pinned_audience_snapshot_version_number) or \
                pinned_audience_snapshot_version_number < 1:
            return _err("INVALID_ARGUMENT",
                        "pinned_audience_snapshot_version_number must be a positive integer.",
                        "pinned_audience_snapshot_version_number")

        existing = self._policies_for(campaign_reference)
        highest = max((row.plan_version_number for row in existing), default=0)
        if plan_version_number <= highest:
            return _err(
                "PLAN_VERSION_NOT_INCREASING",
                f"Plan version {plan_version_number} is not greater than the recorded version {highest} "
                f"for {campaign_reference}.",
                "plan_version_number",
            )

        policy_reference = f"CAP-{campaign_reference}-{plan_version_number}"
        superseded_reference: Optional[str] = None
        for row in existing:
            if row.is_current:
                row.is_current = False
                row.superseded_by_policy_reference = policy_reference
                superseded_reference = row.policy_reference
        policy = CampaignAttributionPolicy(
            policy_reference=policy_reference,
            campaign_reference=campaign_reference,
            plan_version_number=plan_version_number,
            client_organization=client_organization,
            flight_start_date=flight_start_date,
            flight_end_date=flight_end_date,
            attribution_window_days=attribution_window_days,
            attribution_model="LAST_TOUCH",
            allowed_conversion_type_codes=types,
            source_code_to_channel_map=mapping,
            pinned_audience_snapshot_reference=pinned_audience_snapshot_reference,
            pinned_audience_snapshot_version_number=pinned_audience_snapshot_version_number,
            is_current=True,
            superseded_by_policy_reference=None,
            recorded_at=self._now_str(),
        )
        self.config.campaign_policies[policy_reference] = policy
        payload = self._policy_payload(policy)
        payload["superseded_policy_reference"] = superseded_reference
        return payload

    @tool
    def record_lead_submission(
        self,
        lead_submission_reference: str,
        form_code: str,
        customer_email: str,
        submitted_at: str,
        tracking_source_code: str,
        stated_consent: bool,
        campaign_reference: Optional[str] = None,
    ) -> dict:
        """Mirror one LeadForms handoff so the touch becomes matchable and can resolve a channel.

        Args:
            lead_submission_reference: Opaque reference minted by LeadForms, mirrored unchanged.
            form_code: Form the submission came from, e.g. TRAIL-GUIDE.
            customer_email: Customer email exactly as supplied; stored trimmed and lowercased for
                matching.
            submitted_at: Instant the form was submitted, ISO 8601 (08:12 MDT is
                2026-07-20T14:12:00Z).
            tracking_source_code: Tracking source code carried by the click, e.g. TRAIL-SEARCH;
                mapped to a channel only through the campaign policy.
            stated_consent: Whether the visitor stated the consent on the form version.
            campaign_reference: Campaign code carried on the handoff, or null when it carries none;
                when supplied the source code must appear in that campaign's policy map.

        Returns:
            The stored lead mirror with its record_sequence, normalized email and ACTIVE status; a
            withdrawn reference re-recorded here returns the next record_sequence.
        """
        for name, value in (
            ("lead_submission_reference", lead_submission_reference),
            ("form_code", form_code),
            ("tracking_source_code", tracking_source_code),
        ):
            if not isinstance(value, str) or not value.strip():
                return _err("INVALID_ARGUMENT", f"{name} must be a non-empty string.", name)
        if not isinstance(customer_email, str) or not _normalize_email(customer_email):
            return _err("INVALID_ARGUMENT", "customer_email must be a non-empty email address.",
                        "customer_email")
        if not isinstance(stated_consent, bool):
            return _err("INVALID_ARGUMENT", "stated_consent must be a boolean.", "stated_consent")
        if campaign_reference is not None and not isinstance(campaign_reference, str):
            return _err("INVALID_ARGUMENT", "campaign_reference must be a string or omitted.",
                        "campaign_reference")
        instant = _parse_instant(submitted_at)
        if instant is None:
            return _err("INVALID_INSTANT",
                        f"submitted_at {submitted_at!r} is not an ISO 8601 instant.", "submitted_at")
        if instant > self._now():
            return _err("FUTURE_SUBMISSION_TIME",
                        f"submitted_at {submitted_at} is later than the current time {self._now_str()}.",
                        "submitted_at")
        existing = self.config.lead_submissions.get(lead_submission_reference)
        if existing is not None and existing.status == "ACTIVE":
            return _err(
                "LEAD_SUBMISSION_ALREADY_RECORDED",
                f"Lead submission {lead_submission_reference} already holds an ACTIVE mirror recorded "
                f"at {existing.recorded_at}.",
                "lead_submission_reference",
            )
        if campaign_reference is not None:
            policy = self._current_policy(campaign_reference)
            if policy is None:
                return _err(
                    "CAMPAIGN_POLICY_NOT_FOUND",
                    f"No attribution policy is recorded for campaign {campaign_reference}.",
                    "campaign_reference",
                )
            if tracking_source_code not in policy.source_code_to_channel_map:
                return _err(
                    "SOURCE_CODE_UNMAPPED",
                    f"Tracking source code {tracking_source_code} appears in no recorded policy map for "
                    f"{campaign_reference}; accepted codes are "
                    f"{sorted(policy.source_code_to_channel_map)}.",
                    "tracking_source_code",
                )
        sequence = 1
        if existing is not None:
            sequence = existing.record_sequence + 1
            self.config.lead_submission_history.append(existing)
        record = LeadSubmissionRecord(
            lead_submission_reference=lead_submission_reference,
            record_sequence=sequence,
            form_code=form_code,
            customer_email=customer_email,
            customer_email_normalized=_normalize_email(customer_email),
            submitted_at=_fmt_instant(instant),
            tracking_source_code=tracking_source_code,
            stated_consent=stated_consent,
            campaign_reference=campaign_reference,
            status="ACTIVE",
            withdrawal_reason_code=None,
            withdrawn_at=None,
            recorded_at=self._now_str(),
        )
        self.config.lead_submissions[lead_submission_reference] = record
        return self._lead_payload(record)

    @tool
    def withdraw_lead_submission(self, lead_submission_reference: str, reason_code: str) -> dict:
        """Retire a mistaken or mis-keyed lead mirror while keeping its original values readable.

        Args:
            lead_submission_reference: Reference of the mirrored lead submission to retire.
            reason_code: Closed reason: WRONG_SOURCE_CODE, WRONG_EMAIL, WRONG_SUBMISSION_TIME,
                MISTAKEN_ENTRY or DUPLICATE_MIRROR.

        Returns:
            The retired mirror with status WITHDRAWN, its withdrawal reason and instant, plus the
            retained source code, normalized email and submission time for re-recording.
        """
        allowed = {"WRONG_SOURCE_CODE", "WRONG_EMAIL", "WRONG_SUBMISSION_TIME", "MISTAKEN_ENTRY",
                   "DUPLICATE_MIRROR"}
        if not isinstance(lead_submission_reference, str):
            return _err("INVALID_ARGUMENT", "lead_submission_reference must be a string.",
                        "lead_submission_reference")
        if not isinstance(reason_code, str) or reason_code not in allowed:
            return _err("INVALID_WITHDRAWAL_REASON",
                        f"reason_code {reason_code!r} is not one of {sorted(allowed)}.", "reason_code")
        lead = self.config.lead_submissions.get(lead_submission_reference)
        if lead is None:
            return _err("LEAD_SUBMISSION_NOT_FOUND",
                        f"No lead submission mirror is recorded for {lead_submission_reference}.",
                        "lead_submission_reference")
        if lead.status == "WITHDRAWN":
            return _err("LEAD_SUBMISSION_ALREADY_WITHDRAWN",
                        f"Lead submission {lead_submission_reference} was already withdrawn at "
                        f"{lead.withdrawn_at}.", "lead_submission_reference")
        for submission in self.config.submissions.values():
            if submission.matched_lead_submission_reference != lead_submission_reference:
                continue
            if submission.status == "ACCEPTED":
                return _err(
                    "SUBMISSION_IN_USE",
                    f"Lead submission {lead_submission_reference} is the attribution evidence of accepted "
                    f"submission {submission.submission_reference}; void or correct it first.",
                    "lead_submission_reference",
                )
        lead.status = "WITHDRAWN"
        lead.withdrawal_reason_code = reason_code
        lead.withdrawn_at = self._now_str()
        return {
            "lead_submission_reference": lead.lead_submission_reference,
            "record_sequence": lead.record_sequence,
            "status": lead.status,
            "withdrawal_reason_code": lead.withdrawal_reason_code,
            "withdrawn_at": lead.withdrawn_at,
            "tracking_source_code": lead.tracking_source_code,
            "customer_email_normalized": lead.customer_email_normalized,
            "submitted_at": lead.submitted_at,
        }

    @tool
    def record_authorized_sales_event(
        self,
        event_reference: str,
        order_reference: str,
        customer_email: str,
        event_time: str,
        amount_usd: float,
        currency: str,
        sharing_authorized: bool,
    ) -> dict:
        """Mirror one event from SalesLedger's authorized read so a sale can be matched and converted.

        Args:
            event_reference: Opaque event reference minted by SalesLedger, mirrored unchanged.
            order_reference: The store's order reference; with PURCHASE it forms the exactly-once
                dedup key.
            customer_email: Customer email exactly as served on the authorized read; stored trimmed
                and lowercased for matching.
            event_time: Instant the sale occurred, ISO 8601 (08:47 MDT is 2026-07-20T14:47:00Z).
            amount_usd: Sale amount in USD, positive with at most two decimal places, e.g. 214.6.
            currency: Currency of amount_usd; only USD is accepted.
            sharing_authorized: Whether the customer's sharing authorization stands on the read the
                event was served from; only true is accepted.

        Returns:
            The stored sales mirror with its record_sequence, normalized email, USD amount and
            AUTHORIZED standing; a withdrawn reference re-recorded here returns the next sequence.
        """
        for name, value in (("event_reference", event_reference),
                            ("order_reference", order_reference)):
            if not isinstance(value, str) or not value.strip():
                return _err("INVALID_ARGUMENT", f"{name} must be a non-empty string.", name)
        if not isinstance(customer_email, str) or not _normalize_email(customer_email):
            return _err("INVALID_ARGUMENT", "customer_email must be a non-empty email address.",
                        "customer_email")
        if not isinstance(sharing_authorized, bool):
            return _err("INVALID_ARGUMENT", "sharing_authorized must be a boolean.", "sharing_authorized")
        if not sharing_authorized:
            return _err(
                "SALE_NOT_AUTHORIZED",
                f"Event {event_reference} is not currently authorized for sharing with the agency.",
                "sharing_authorized",
            )
        if not isinstance(currency, str) or currency != "USD":
            return _err("CURRENCY_MISMATCH",
                        f"Currency {currency!r} is not supported; only USD is accepted.", "currency")
        amount = _valid_amount(amount_usd)
        if amount is None:
            return _err("INVALID_AMOUNT",
                        "amount_usd must be a positive number with at most two decimal places.",
                        "amount_usd")
        instant = _parse_instant(event_time)
        if instant is None:
            return _err("INVALID_INSTANT", f"event_time {event_time!r} is not an ISO 8601 instant.",
                        "event_time")
        if instant > self._now():
            return _err("FUTURE_EVENT_TIME",
                        f"event_time {event_time} is later than the current time {self._now_str()}.",
                        "event_time")
        existing = self.config.sales_events.get(event_reference)
        if existing is not None and existing.status == "ACTIVE":
            return _err(
                "SALES_EVENT_ALREADY_RECORDED",
                f"Event {event_reference} already holds an ACTIVE mirror recorded at {existing.recorded_at}.",
                "event_reference",
            )
        sequence = 1
        if existing is not None:
            sequence = existing.record_sequence + 1
            self.config.sales_event_history.append(existing)
        record = AuthorizedSalesEvent(
            event_reference=event_reference,
            record_sequence=sequence,
            order_reference=order_reference,
            customer_email=customer_email,
            customer_email_normalized=_normalize_email(customer_email),
            event_time=_fmt_instant(instant),
            amount_usd=amount,
            currency="USD",
            authorization_standing="AUTHORIZED",
            revoked_at=None,
            status="ACTIVE",
            withdrawal_reason_code=None,
            withdrawn_at=None,
            recorded_at=self._now_str(),
        )
        self.config.sales_events[event_reference] = record
        return self._sale_payload(record)

    @tool
    def withdraw_sales_event(self, event_reference: str, reason_code: str) -> dict:
        """Retire a mistaken sales mirror while keeping its original values readable.

        Args:
            event_reference: Reference of the mirrored sales event to retire.
            reason_code: Closed reason: WRONG_EMAIL, WRONG_ORDER_REFERENCE, WRONG_AMOUNT,
                WRONG_EVENT_TIME, MISTAKEN_ENTRY or DUPLICATE_MIRROR.

        Returns:
            The retired mirror with status WITHDRAWN, its withdrawal reason and instant, plus the
            retained order, normalized email, event time and amount for re-recording.
        """
        allowed = {"WRONG_EMAIL", "WRONG_ORDER_REFERENCE", "WRONG_AMOUNT", "WRONG_EVENT_TIME",
                   "MISTAKEN_ENTRY", "DUPLICATE_MIRROR"}
        if not isinstance(event_reference, str):
            return _err("INVALID_ARGUMENT", "event_reference must be a string.", "event_reference")
        if not isinstance(reason_code, str) or reason_code not in allowed:
            return _err("INVALID_WITHDRAWAL_REASON",
                        f"reason_code {reason_code!r} is not one of {sorted(allowed)}.", "reason_code")
        sale = self.config.sales_events.get(event_reference)
        if sale is None:
            return _err("SALES_EVENT_NOT_FOUND",
                        f"No sales event mirror is recorded for {event_reference}.", "event_reference")
        if sale.status == "WITHDRAWN":
            return _err("SALES_EVENT_ALREADY_WITHDRAWN",
                        f"Sales event {event_reference} was already withdrawn at {sale.withdrawn_at}.",
                        "event_reference")
        for submission in self.config.submissions.values():
            if submission.matched_sales_event_reference != event_reference:
                continue
            if submission.status == "ACCEPTED":
                return _err(
                    "SUBMISSION_IN_USE",
                    f"Sales event {event_reference} backs accepted submission "
                    f"{submission.submission_reference}; void or correct it first.",
                    "event_reference",
                )
        sale.status = "WITHDRAWN"
        sale.withdrawal_reason_code = reason_code
        sale.withdrawn_at = self._now_str()
        return {
            "event_reference": sale.event_reference,
            "record_sequence": sale.record_sequence,
            "status": sale.status,
            "withdrawal_reason_code": sale.withdrawal_reason_code,
            "withdrawn_at": sale.withdrawn_at,
            "order_reference": sale.order_reference,
            "customer_email_normalized": sale.customer_email_normalized,
            "event_time": sale.event_time,
            "amount_usd": _money(sale.amount_usd),
        }

    @tool
    def record_consent_revocation(self, event_reference: str, revoked_at: Optional[str] = None) -> dict:
        """Apply a SalesLedger standing re-read that withdrew the customer's sharing consent.

        Args:
            event_reference: Reference of the mirrored sales event whose sharing consent was
                withdrawn.
            revoked_at: Instant the withdrawal took effect per the SalesLedger read, ISO 8601 UTC;
                omit to use the current time.

        Returns:
            The event with REVOKED standing and its revoked_at, plus submissions_requiring_void
            listing accepted submission references the operator must retract with void_conversion.
        """
        if not isinstance(event_reference, str):
            return _err("INVALID_ARGUMENT", "event_reference must be a string.", "event_reference")
        sale = self.config.sales_events.get(event_reference)
        if sale is None:
            return _err("SALES_EVENT_NOT_FOUND",
                        f"No sales event mirror is recorded for {event_reference}.", "event_reference")
        if sale.status == "WITHDRAWN":
            return _err("SALES_EVENT_WITHDRAWN",
                        f"Sales event {event_reference} is withdrawn and cannot take a standing change.",
                        "event_reference")
        if sale.authorization_standing == "REVOKED":
            return _err("CONSENT_ALREADY_REVOKED",
                        f"Sharing consent for event {event_reference} was already recorded as revoked at "
                        f"{sale.revoked_at}.", "event_reference")
        if revoked_at is None:
            moment = self._now()
        else:
            moment = _parse_instant(revoked_at)
            if moment is None:
                return _err("INVALID_INSTANT",
                            f"revoked_at {revoked_at!r} is not an ISO 8601 instant.", "revoked_at")
            if moment > self._now():
                return _err("FUTURE_REVOCATION_TIME",
                            f"revoked_at {revoked_at} is later than the current time {self._now_str()}.",
                            "revoked_at")
        sale.authorization_standing = "REVOKED"
        sale.revoked_at = _fmt_instant(moment)
        requiring: List[str] = []
        for submission in sorted(self.config.submissions.values(),
                                 key=lambda s: (s.submitted_at, s.submission_reference)):
            if submission.matched_sales_event_reference != event_reference:
                continue
            if submission.status == "ACCEPTED":
                requiring.append(submission.submission_reference)
        return {
            "event_reference": sale.event_reference,
            "order_reference": sale.order_reference,
            "customer_email_normalized": sale.customer_email_normalized,
            "authorization_standing": sale.authorization_standing,
            "revoked_at": sale.revoked_at,
            "status": sale.status,
            "submissions_requiring_void": requiring,
        }

    @tool
    def find_conversion_matches(
        self,
        customer_email: Optional[str] = None,
        order_reference: Optional[str] = None,
        campaign_reference: str = "RGO-TRAIL26",
        conversion_type_code: str = "PURCHASE",
    ) -> dict:
        """Dry-run eligibility: show candidate touches, the authorized sale and the window arithmetic.

        Args:
            customer_email: Email to match on; compared after trimming and lowercasing against both
                lead submissions and authorized sales events.
            order_reference: Store order reference to match on instead of or in addition to an email.
            campaign_reference: Campaign whose current policy supplies the flight window, attribution
                window and source map; defaults to RGO-TRAIL26.
            conversion_type_code: Conversion type being considered, LEAD_SUBMIT or PURCHASE; defaults
                to PURCHASE and drives the dedup-key check.

        Returns:
            Read-only preview with candidate_touches (window and flight arithmetic per touch),
            governing_touch, candidate_sales, the dedup_key state and an eligible flag with
            blocking_reason_codes; nothing is written.
        """
        if customer_email is None and order_reference is None:
            return _err("MATCH_QUERY_REQUIRED", "Supply customer_email or order_reference to search for "
                                                 "matches.", "customer_email")
        if customer_email is not None and not isinstance(customer_email, str):
            return _err("INVALID_ARGUMENT", "customer_email must be a string or omitted.",
                        "customer_email")
        if order_reference is not None and not isinstance(order_reference, str):
            return _err("INVALID_ARGUMENT", "order_reference must be a string or omitted.",
                        "order_reference")
        if not isinstance(campaign_reference, str) or not campaign_reference.strip():
            return _err("INVALID_ARGUMENT", "campaign_reference must be a non-empty string.",
                        "campaign_reference")
        if not isinstance(conversion_type_code, str) or conversion_type_code not in CONVERSION_TYPE_CODES:
            return _err("INVALID_CONVERSION_TYPE_CODE",
                        f"conversion_type_code {conversion_type_code!r} is not one of "
                        f"{CONVERSION_TYPE_CODES}.", "conversion_type_code")
        policy = self._current_policy(campaign_reference)
        if policy is None:
            return _err("CAMPAIGN_POLICY_NOT_FOUND",
                        f"No attribution policy is recorded for campaign {campaign_reference}.",
                        "campaign_reference")
        email_key = _normalize_email(customer_email) if customer_email is not None else None
        active_sales = [s for s in self.config.sales_events.values() if s.status == "ACTIVE"]
        sales = [
            s for s in active_sales
            if (email_key is None or s.customer_email_normalized == email_key)
            and (order_reference is None or s.order_reference == order_reference)
        ]
        sales.sort(key=lambda s: (s.event_time, s.event_reference))
        active_leads = [l for l in self.config.lead_submissions.values() if l.status == "ACTIVE"]
        if email_key is not None:
            leads = [l for l in active_leads if l.customer_email_normalized == email_key]
        else:
            emails = {s.customer_email_normalized for s in sales}
            leads = [l for l in active_leads if l.customer_email_normalized in emails]
        leads.sort(key=lambda l: (l.submitted_at, l.lead_submission_reference))
        if not leads and not sales:
            selector = customer_email if customer_email is not None else order_reference
            return _err("NO_MATCHING_RECORD",
                        f"No ACTIVE lead submission or authorized sales event matches {selector!r}.",
                        "customer_email" if customer_email is not None else "order_reference")
        focus_sale = sales[-1] if sales else None
        sale_at = _parse_instant(focus_sale.event_time) if focus_sale is not None else None
        window = timedelta(days=policy.attribution_window_days)
        flight_start = _parse_local_date(policy.flight_start_date)
        flight_end = _parse_local_date(policy.flight_end_date)
        flight_ok = flight_start is not None and flight_end is not None
        now = self._now()

        candidate_touches: List[dict] = []
        eligible_touches: List[dict] = []
        for lead in leads:
            touch_at = _parse_instant(lead.submitted_at)
            inside_flight = False
            if flight_ok and touch_at is not None:
                local = _denver_local(touch_at).date()
                inside_flight = flight_start.date() <= local <= flight_end.date()
            resolved = policy.source_code_to_channel_map.get(lead.tracking_source_code)
            sale_not_before: Optional[bool] = None
            inside_window: Optional[bool] = None
            days_between: Optional[float] = None
            if sale_at is not None and touch_at is not None:
                sale_not_before = sale_at >= touch_at
                inside_window = sale_not_before and (sale_at - touch_at) <= window
                days_between = round((sale_at - touch_at).total_seconds() / 86400.0, 4)
            eligible_touch = inside_flight and resolved is not None and \
                (sale_not_before is not False) and (inside_window is not False)
            row = {
                "lead_submission_reference": lead.lead_submission_reference,
                "submitted_at": lead.submitted_at,
                "tracking_source_code": lead.tracking_source_code,
                "resolved_channel_code": resolved,
                "touch_inside_flight": inside_flight,
                "sale_not_before_touch": sale_not_before,
                "days_between_touch_and_sale": days_between,
                "inside_attribution_window": inside_window,
                "eligible": eligible_touch,
            }
            candidate_touches.append(row)
            if eligible_touch:
                eligible_touches.append(row)
        candidate_touches.sort(key=lambda r: (r["submitted_at"], r["lead_submission_reference"]), reverse=True)
        governing = eligible_touches[-1] if eligible_touches else (candidate_touches[0] if candidate_touches else None)

        blocking: List[str] = []
        if not candidate_touches:
            blocking.append("NO_MATCHING_TOUCH")
        if conversion_type_code == "PURCHASE" and focus_sale is None:
            blocking.append("NO_MATCHING_SALE")
        if conversion_type_code not in policy.allowed_conversion_type_codes:
            blocking.append("CONVERSION_TYPE_NOT_ALLOWED")
        if focus_sale is not None and focus_sale.authorization_standing != "AUTHORIZED":
            blocking.append("SALE_NOT_AUTHORIZED")
        if governing is not None:
            if not governing["touch_inside_flight"]:
                blocking.append("TOUCH_OUTSIDE_FLIGHT")
            if governing["resolved_channel_code"] is None:
                blocking.append("SOURCE_CODE_UNMAPPED")
            if sale_at is not None:
                if governing["sale_not_before_touch"] is False:
                    blocking.append("CONVERSION_PRECEDES_TOUCH")
                elif governing["inside_attribution_window"] is False:
                    blocking.append("OUTSIDE_ATTRIBUTION_WINDOW")
        event_at: Optional[datetime] = None
        if conversion_type_code == "PURCHASE":
            event_at = sale_at
        elif governing is not None:
            event_at = _parse_instant(governing["submitted_at"])
        if event_at is not None and event_at > now:
            blocking.append("FUTURE_CONVERSION_TIME")

        dedup_key: Optional[str] = None
        if conversion_type_code == "PURCHASE" and focus_sale is not None:
            dedup_key = f"{focus_sale.order_reference}|PURCHASE"
        elif conversion_type_code == "LEAD_SUBMIT" and governing is not None:
            dedup_key = f"{governing['lead_submission_reference']}|LEAD_SUBMIT"
        existing_ref: Optional[str] = None
        existing_status: Optional[str] = None
        if dedup_key is not None:
            holder, voided = self._dedup_state(dedup_key)
            if holder is not None:
                existing_ref = holder.submission_reference
                existing_status = holder.status
                blocking.append("ALREADY_SUBMITTED")
            elif voided is not None:
                existing_ref = voided.submission_reference
                existing_status = voided.status
                blocking.append("RETRACTED_KEY_ALREADY_USED")

        ordered_blocking: List[str] = []
        for code in blocking:
            if code not in ordered_blocking:
                ordered_blocking.append(code)
        return {
            "campaign_reference": campaign_reference,
            "policy_reference": policy.policy_reference,
            "customer_email_normalized": email_key if email_key is not None else (
                focus_sale.customer_email_normalized if focus_sale is not None else
                (leads[0].customer_email_normalized if leads else None)),
            "conversion_type_code": conversion_type_code,
            "candidate_touches": candidate_touches,
            "governing_touch": None if governing is None else {
                "lead_submission_reference": governing["lead_submission_reference"],
                "tracking_source_code": governing["tracking_source_code"],
                "resolved_channel_code": governing["resolved_channel_code"],
            },
            "candidate_sales": [
                {
                    "event_reference": sale.event_reference,
                    "order_reference": sale.order_reference,
                    "event_time": sale.event_time,
                    "amount_usd": _money(sale.amount_usd),
                    "authorization_standing": sale.authorization_standing,
                    "status": sale.status,
                }
                for sale in sales
            ],
            "attribution_window_days": policy.attribution_window_days,
            "attribution_model": policy.attribution_model,
            "pinned_audience_snapshot_reference": policy.pinned_audience_snapshot_reference,
            "pinned_audience_snapshot_version_number": policy.pinned_audience_snapshot_version_number,
            "dedup_key": dedup_key,
            "existing_submission_reference": existing_ref,
            "existing_submission_status": existing_status,
            "eligible": not ordered_blocking,
            "blocking_reason_codes": ordered_blocking,
        }

    @tool
    def submit_conversion(
        self,
        campaign_reference: str,
        conversion_type_code: str,
        lead_submission_reference: str,
        event_reference: Optional[str] = None,
        order_reference: Optional[str] = None,
        policy_reference: Optional[str] = None,
    ) -> dict:
        """Submit one conversion to the channel account the plan version resolves, with its receipt.

        Args:
            campaign_reference: Campaign the conversion is attributed to, e.g. RGO-TRAIL26.
            conversion_type_code: LEAD_SUBMIT or PURCHASE; must appear in the policy's allowed set.
            lead_submission_reference: The matched touch, from find_conversion_matches or the
                LeadForms handoff; supplies the tracking source code and, for LEAD_SUBMIT, the time.
            event_reference: The mirrored authorized sale the conversion is for; required for
                PURCHASE and ignored for LEAD_SUBMIT.
            order_reference: Store order reference for the PURCHASE dedup key; optional, and when
                supplied must equal the mirrored sale's order_reference.
            policy_reference: Specific plan version to attribute under, e.g. CAP-RGO-TRAIL26-1;
                defaults to the campaign's current policy and is refused if superseded.

        Returns:
            The stored submission with derived attribution and its receipt (ACCEPTED, DUPLICATE
            naming the receipt holding the key, or REJECTED with a reason), plus ledger_entry when
            the receipt accepted it and null otherwise.
        """
        if not isinstance(campaign_reference, str) or not campaign_reference.strip():
            return _err("INVALID_ARGUMENT", "campaign_reference must be a non-empty string.",
                        "campaign_reference")
        if not isinstance(conversion_type_code, str) or conversion_type_code not in CONVERSION_TYPE_CODES:
            return _err("INVALID_CONVERSION_TYPE_CODE",
                        f"conversion_type_code {conversion_type_code!r} is not one of "
                        f"{CONVERSION_TYPE_CODES}.", "conversion_type_code")
        if not isinstance(lead_submission_reference, str) or not lead_submission_reference.strip():
            return _err("INVALID_ARGUMENT", "lead_submission_reference must be a non-empty string.",
                        "lead_submission_reference")
        for name, value in (("event_reference", event_reference),
                            ("order_reference", order_reference),
                            ("policy_reference", policy_reference)):
            if value is not None and not isinstance(value, str):
                return _err("INVALID_ARGUMENT", f"{name} must be a string or omitted.", name)

        if policy_reference is not None:
            policy = self.config.campaign_policies.get(policy_reference)
            if policy is None or policy.campaign_reference != campaign_reference:
                return _err(
                    "CAMPAIGN_POLICY_NOT_FOUND",
                    f"No attribution policy {policy_reference} is recorded for campaign "
                    f"{campaign_reference}.",
                    "policy_reference",
                )
            if not policy.is_current:
                return _err(
                    "POLICY_NOT_CURRENT",
                    f"Policy {policy_reference} was superseded by "
                    f"{policy.superseded_by_policy_reference}; attribute under the current version.",
                    "policy_reference",
                )
        else:
            policy = self._current_policy(campaign_reference)
            if policy is None:
                return _err("CAMPAIGN_POLICY_NOT_FOUND",
                            f"No attribution policy is recorded for campaign {campaign_reference}.",
                            "campaign_reference")
        lead = self.config.lead_submissions.get(lead_submission_reference)
        if lead is None:
            return _err("LEAD_SUBMISSION_NOT_FOUND",
                        f"No lead submission mirror is recorded for {lead_submission_reference}.",
                        "lead_submission_reference")
        if lead.status != "ACTIVE":
            return _err("LEAD_SUBMISSION_WITHDRAWN",
                        f"Lead submission {lead_submission_reference} was withdrawn at "
                        f"{lead.withdrawn_at} and cannot be a touch.", "lead_submission_reference")
        sale: Optional[AuthorizedSalesEvent] = None
        if conversion_type_code == "PURCHASE":
            if event_reference is None or not event_reference.strip():
                return _err("SALES_EVENT_NOT_FOUND",
                            "A PURCHASE conversion requires the mirrored authorized sale "
                            "event_reference.", "event_reference")
            sale = self.config.sales_events.get(event_reference)
            if sale is None:
                return _err("SALES_EVENT_NOT_FOUND",
                            f"No sales event mirror is recorded for {event_reference}.",
                            "event_reference")
        derived, error = self._evaluate(policy, campaign_reference, conversion_type_code, lead, sale,
                                        order_reference)
        if error is not None:
            return error
        holder, voided = self._dedup_state(derived["dedup_key"])

        submission_reference = self._next_ref("CVD-", self.config.submissions.keys())
        receipt_reference = self._next_ref("MDR-", self.config.receipts.keys())
        now_str = self._now_str()
        if holder is not None:
            status = "DUPLICATE"
            outcome = "DUPLICATE"
            reason_code = None
            duplicate_of = holder.receipt_reference
        elif voided is not None:
            status = "REJECTED"
            outcome = "REJECTED"
            reason_code = "RETRACTED_KEY_ALREADY_USED"
            duplicate_of = None
        else:
            status = "ACCEPTED"
            outcome = "ACCEPTED"
            reason_code = None
            duplicate_of = None

        submission = ConversionSubmission(
            submission_reference=submission_reference,
            dedup_key=derived["dedup_key"],
            client_order_reference=derived["client_order_reference"],
            conversion_type_code=derived["conversion_type_code"],
            conversion_event_at=derived["conversion_event_at"],
            conversion_local_date=derived["conversion_local_date"],
            value_usd=derived["value_usd"],
            currency=derived["currency"],
            customer_email_normalized=derived["customer_email_normalized"],
            campaign_reference=derived["campaign_reference"],
            channel_code=derived["channel_code"],
            tracking_source_code=derived["tracking_source_code"],
            audience_snapshot_reference=derived["audience_snapshot_reference"],
            audience_snapshot_version=derived["audience_snapshot_version"],
            attribution_policy_reference=derived["attribution_policy_reference"],
            matched_lead_submission_reference=derived["matched_lead_submission_reference"],
            matched_sales_event_reference=derived["matched_sales_event_reference"],
            status=status,
            receipt_reference=receipt_reference,
            submitted_at=now_str,
            voided_at=None,
            void_reason_code=None,
            void_receipt_reference=None,
            replaces_submission_reference=None,
            superseded_by_submission_reference=None,
        )
        receipt = ChannelReceipt(
            receipt_reference=receipt_reference,
            submission_reference=submission_reference,
            outcome=outcome,
            reason_code=reason_code,
            duplicate_of_receipt_reference=duplicate_of,
            channel_account_reference=f"MDA-{derived['channel_code']}",
            channel_code=derived["channel_code"],
            received_at=now_str,
        )
        ledger_payload: Optional[dict] = None
        entry: Optional[ConversionLedgerEntry] = None
        if status == "ACCEPTED":
            conversion_reference = self._next_ref("CVL-", self.config.ledger_entries.keys())
            entry = ConversionLedgerEntry(
                conversion_reference=conversion_reference,
                submission_reference=submission_reference,
                client_order_reference=derived["client_order_reference"],
                conversion_type_code=derived["conversion_type_code"],
                conversion_date=derived["conversion_local_date"],
                conversion_event_at=derived["conversion_event_at"],
                usd_value=derived["value_usd"],
                attributed_campaign_code=derived["campaign_reference"],
                attributed_channel_code=derived["channel_code"],
                pinned_audience_snapshot_reference=derived["audience_snapshot_reference"],
                pinned_audience_snapshot_version=derived["audience_snapshot_version"],
                acceptance_receipt_reference=receipt_reference,
                status="ACCEPTED",
                accepted_at=now_str,
                voided_at=None,
                void_reason_code=None,
                replaced_by_conversion_reference=None,
            )
            ledger_payload = {
                "conversion_reference": entry.conversion_reference,
                "status": entry.status,
                "usd_value": None if entry.usd_value is None else _money(entry.usd_value),
                "conversion_date": entry.conversion_date,
            }

        self.config.submissions[submission_reference] = submission
        self.config.receipts[receipt_reference] = receipt
        if entry is not None:
            self.config.ledger_entries[entry.conversion_reference] = entry

        payload = self._submission_payload(submission)
        payload["receipt"] = self._receipt_payload(receipt)
        payload["ledger_entry"] = ledger_payload
        return payload

    @tool
    def void_conversion(self, conversion_reference: str, reason_code: str) -> dict:
        """Retract an accepted conversion so it stops counting, keeping entry, evidence and receipts.

        Args:
            conversion_reference: Ledger entry to retract, e.g. CVL-00001, from submit_conversion or
                list_conversion_ledger.
            reason_code: Closed reason: CONSENT_REVOKED, MISTAKEN_MATCH, WRONG_VALUE,
                WRONG_EVENT_TIME, DUPLICATE_ENTRY or WRONG_ATTRIBUTION. CONSENT_REVOKED requires the
                mirrored sale to already read REVOKED.

        Returns:
            The voided ledger entry with its void time, reason and channel retraction reference
            (MDV-#####), plus the order, type, value and channel a later report version shows voided.
        """
        allowed = {"CONSENT_REVOKED", "MISTAKEN_MATCH", "WRONG_VALUE", "WRONG_EVENT_TIME",
                   "DUPLICATE_ENTRY", "WRONG_ATTRIBUTION"}
        if not isinstance(conversion_reference, str) or not conversion_reference.strip():
            return _err("INVALID_ARGUMENT", "conversion_reference must be a non-empty string.",
                        "conversion_reference")
        if not isinstance(reason_code, str) or reason_code not in allowed:
            return _err("INVALID_VOID_REASON",
                        f"reason_code {reason_code!r} is not one of {sorted(allowed)}.", "reason_code")
        entry = self.config.ledger_entries.get(conversion_reference)
        if entry is None:
            return _err("CONVERSION_NOT_FOUND",
                        f"No ledger entry matches {conversion_reference}.", "conversion_reference")
        if entry.status != "ACCEPTED":
            return _err("CONVERSION_ALREADY_VOIDED",
                        f"Ledger entry {conversion_reference} was already voided at {entry.voided_at} "
                        f"with reason {entry.void_reason_code}.", "conversion_reference")
        submission = self.config.submissions.get(entry.submission_reference)
        if submission is None:
            return _err("CONVERSION_NOT_FOUND",
                        f"Ledger entry {conversion_reference} has no backing submission.",
                        "conversion_reference")
        if reason_code == "CONSENT_REVOKED":
            sale_ref = submission.matched_sales_event_reference
            sale = self.config.sales_events.get(sale_ref) if sale_ref is not None else None
            if sale is None or sale.authorization_standing != "REVOKED":
                return _err(
                    "CONSENT_STANDING_CONFLICT",
                    f"Sale {sale_ref} still reads AUTHORIZED; record the consent revocation before "
                    "voiding for consent.",
                    "reason_code",
                )
        now_str = self._now_str()
        void_ref = self._next_void_ref()
        entry.status = "VOIDED"
        entry.voided_at = now_str
        entry.void_reason_code = reason_code
        submission.status = "VOIDED"
        submission.voided_at = now_str
        submission.void_reason_code = reason_code
        submission.void_receipt_reference = void_ref
        return {
            "conversion_reference": entry.conversion_reference,
            "submission_reference": entry.submission_reference,
            "status": entry.status,
            "voided_at": entry.voided_at,
            "void_reason_code": entry.void_reason_code,
            "void_receipt_reference": void_ref,
            "client_order_reference": entry.client_order_reference,
            "conversion_type_code": entry.conversion_type_code,
            "usd_value": None if entry.usd_value is None else _money(entry.usd_value),
            "attributed_campaign_code": entry.attributed_campaign_code,
            "attributed_channel_code": entry.attributed_channel_code,
            "acceptance_receipt_reference": entry.acceptance_receipt_reference,
            "replaced_by_conversion_reference": entry.replaced_by_conversion_reference,
        }

    @tool
    def correct_conversion_attribution(
        self,
        conversion_reference: str,
        reason_code: str,
        corrected_lead_submission_reference: Optional[str] = None,
        corrected_sales_event_reference: Optional[str] = None,
        corrected_campaign_reference: Optional[str] = None,
        corrected_policy_reference: Optional[str] = None,
    ) -> dict:
        """Void a wrong conversion and store a replacement recomputed from corrected evidence.

        Args:
            conversion_reference: Ledger entry to replace - accepted, or voided and not yet
                replaced, e.g. CVL-00001.
            reason_code: Closed reason: WRONG_CHANNEL, WRONG_CAMPAIGN, WRONG_SNAPSHOT, WRONG_VALUE,
                WRONG_EVENT_TIME or MISTAKEN_MATCH.
            corrected_lead_submission_reference: The corrected touch to attribute from, from a
                re-recorded lead mirror; omit to keep the existing touch.
            corrected_sales_event_reference: The corrected authorized sale supplying value and event
                time, from a re-recorded sales mirror; omit to keep the existing sale.
            corrected_campaign_reference: The campaign the replacement should be attributed to when
                the original attribution named the wrong campaign, e.g. RGO-TRAIL26; that campaign's
                current plan version supplies the source map and pinned snapshot. Required for
                reason_code WRONG_CAMPAIGN; omit to keep the existing campaign.
            corrected_policy_reference: The current plan version of the attributed campaign whose
                pinned audience snapshot should apply instead, e.g. CAP-RGO-TRAIL26-2; it must belong
                to that campaign and be current.

        Returns:
            The voided_entry with its void receipt and replaced_by_conversion_reference, and the
            replacement submission with its receipt and ledger_entry (null when uncounted).
        """
        allowed = {"WRONG_CHANNEL", "WRONG_CAMPAIGN", "WRONG_SNAPSHOT", "WRONG_VALUE",
                   "WRONG_EVENT_TIME", "MISTAKEN_MATCH"}
        if not isinstance(conversion_reference, str) or not conversion_reference.strip():
            return _err("INVALID_ARGUMENT", "conversion_reference must be a non-empty string.",
                        "conversion_reference")
        if not isinstance(reason_code, str) or reason_code not in allowed:
            return _err("INVALID_VOID_REASON",
                        f"reason_code {reason_code!r} is not one of {sorted(allowed)}.", "reason_code")
        for name, value in (("corrected_lead_submission_reference", corrected_lead_submission_reference),
                            ("corrected_sales_event_reference", corrected_sales_event_reference),
                            ("corrected_campaign_reference", corrected_campaign_reference),
                            ("corrected_policy_reference", corrected_policy_reference)):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                return _err("INVALID_ARGUMENT", f"{name} must be a non-empty string or omitted.", name)
        if reason_code == "WRONG_CAMPAIGN" and corrected_campaign_reference is None:
            return _err(
                "CORRECTED_CAMPAIGN_REQUIRED",
                f"reason_code WRONG_CAMPAIGN requires corrected_campaign_reference naming the campaign "
                f"the replacement for {conversion_reference} should be attributed to.",
                "corrected_campaign_reference",
            )
        entry = self.config.ledger_entries.get(conversion_reference)
        if entry is None:
            return _err("CONVERSION_NOT_FOUND",
                        f"No ledger entry matches {conversion_reference}.", "conversion_reference")
        if entry.replaced_by_conversion_reference is not None:
            return _err("CONVERSION_ALREADY_REPLACED",
                        f"Ledger entry {conversion_reference} was already replaced by "
                        f"{entry.replaced_by_conversion_reference}.", "conversion_reference")
        if corrected_lead_submission_reference is None and corrected_sales_event_reference is None and \
                corrected_campaign_reference is None and corrected_policy_reference is None:
            return _err(
                "NO_CORRECTION_SUPPLIED",
                "Supply corrected_lead_submission_reference, corrected_sales_event_reference, "
                f"corrected_campaign_reference or corrected_policy_reference to replace "
                f"{conversion_reference}.",
                "conversion_reference",
            )
        original = self.config.submissions.get(entry.submission_reference)
        if original is None:
            return _err("CONVERSION_NOT_FOUND",
                        f"Ledger entry {conversion_reference} has no backing submission.",
                        "conversion_reference")
        lead_ref = corrected_lead_submission_reference or original.matched_lead_submission_reference
        lead = self.config.lead_submissions.get(lead_ref)
        if lead is None:
            return _err("LEAD_SUBMISSION_NOT_FOUND",
                        f"No lead submission mirror is recorded for {lead_ref}.",
                        "corrected_lead_submission_reference")
        if lead.status != "ACTIVE":
            return _err("LEAD_SUBMISSION_WITHDRAWN",
                        f"Lead submission {lead_ref} was withdrawn and cannot be a touch.",
                        "corrected_lead_submission_reference")
        sale: Optional[AuthorizedSalesEvent] = None
        if original.conversion_type_code == "PURCHASE":
            sale_ref = corrected_sales_event_reference or original.matched_sales_event_reference
            sale = self.config.sales_events.get(sale_ref) if sale_ref is not None else None
            if sale is None:
                return _err("SALES_EVENT_NOT_FOUND",
                            f"No sales event mirror is recorded for {sale_ref}.",
                            "corrected_sales_event_reference")
        campaign_reference = corrected_campaign_reference or entry.attributed_campaign_code
        if corrected_policy_reference is not None:
            policy = self.config.campaign_policies.get(corrected_policy_reference)
            if policy is None:
                return _err("CAMPAIGN_POLICY_NOT_FOUND",
                            f"No attribution policy {corrected_policy_reference} is recorded.",
                            "corrected_policy_reference")
            if policy.campaign_reference != campaign_reference:
                return _err("POLICY_CAMPAIGN_MISMATCH",
                            f"Policy {corrected_policy_reference} covers campaign "
                            f"{policy.campaign_reference}, not {campaign_reference}.",
                            "corrected_policy_reference")
            if not policy.is_current:
                return _err("POLICY_NOT_CURRENT",
                            f"Policy {corrected_policy_reference} was superseded by "
                            f"{policy.superseded_by_policy_reference}; attribute under the current "
                            "version.", "corrected_policy_reference")
        else:
            policy = self._current_policy(campaign_reference)
            if policy is None:
                return _err("CAMPAIGN_POLICY_NOT_FOUND",
                            f"No attribution policy is recorded for campaign {campaign_reference}.",
                            "corrected_campaign_reference"
                            if corrected_campaign_reference is not None else "conversion_reference")
        derived, error = self._evaluate(policy, campaign_reference, original.conversion_type_code,
                                        lead, sale, None)
        if error is not None:
            return error

        chain = self._chain_refs(self.config.submissions, original.submission_reference)
        live_outside: Optional[ConversionSubmission] = None
        voided_outside: Optional[ConversionSubmission] = None
        for other in sorted(self.config.submissions.values(),
                            key=lambda s: (s.submitted_at, s.submission_reference)):
            if other.dedup_key != derived["dedup_key"]:
                continue
            if other.submission_reference in chain:
                continue
            if other.status == "ACCEPTED" and live_outside is None:
                live_outside = other
            elif other.status == "VOIDED" and voided_outside is None:
                voided_outside = other
        if live_outside is not None:
            return _err(
                "DUPLICATE_SUBMISSION_EXISTS",
                f"Dedup key {derived['dedup_key']} is already held by live submission "
                f"{live_outside.submission_reference}; a correction cannot double count it.",
                "conversion_reference",
            )

        now_str = self._now_str()
        void_ref: Optional[str] = None
        if entry.status == "ACCEPTED":
            void_ref = self._next_void_ref()
            entry.status = "VOIDED"
            entry.voided_at = now_str
            entry.void_reason_code = reason_code
            original.status = "VOIDED"
            original.voided_at = now_str
            original.void_reason_code = reason_code
            original.void_receipt_reference = void_ref

        replacement_reference = self._next_ref("CVD-", self.config.submissions.keys())
        receipt_reference = self._next_ref("MDR-", self.config.receipts.keys())
        if voided_outside is not None:
            replacement_status = "REJECTED"
            outcome = "REJECTED"
            rejection_reason: Optional[str] = "RETRACTED_KEY_ALREADY_USED"
        else:
            replacement_status = "ACCEPTED"
            outcome = "ACCEPTED"
            rejection_reason = None
        replacement = ConversionSubmission(
            submission_reference=replacement_reference,
            dedup_key=derived["dedup_key"],
            client_order_reference=derived["client_order_reference"],
            conversion_type_code=derived["conversion_type_code"],
            conversion_event_at=derived["conversion_event_at"],
            conversion_local_date=derived["conversion_local_date"],
            value_usd=derived["value_usd"],
            currency=derived["currency"],
            customer_email_normalized=derived["customer_email_normalized"],
            campaign_reference=derived["campaign_reference"],
            channel_code=derived["channel_code"],
            tracking_source_code=derived["tracking_source_code"],
            audience_snapshot_reference=derived["audience_snapshot_reference"],
            audience_snapshot_version=derived["audience_snapshot_version"],
            attribution_policy_reference=derived["attribution_policy_reference"],
            matched_lead_submission_reference=derived["matched_lead_submission_reference"],
            matched_sales_event_reference=derived["matched_sales_event_reference"],
            status=replacement_status,
            receipt_reference=receipt_reference,
            submitted_at=now_str,
            voided_at=None,
            void_reason_code=None,
            void_receipt_reference=None,
            replaces_submission_reference=original.submission_reference,
            superseded_by_submission_reference=None,
        )
        receipt = ChannelReceipt(
            receipt_reference=receipt_reference,
            submission_reference=replacement_reference,
            outcome=outcome,
            reason_code=rejection_reason,
            duplicate_of_receipt_reference=None,
            channel_account_reference=f"MDA-{derived['channel_code']}",
            channel_code=derived["channel_code"],
            received_at=now_str,
        )
        replacement_entry: Optional[ConversionLedgerEntry] = None
        if replacement_status == "ACCEPTED":
            replacement_entry = ConversionLedgerEntry(
                conversion_reference=self._next_ref("CVL-", self.config.ledger_entries.keys()),
                submission_reference=replacement_reference,
                client_order_reference=derived["client_order_reference"],
                conversion_type_code=derived["conversion_type_code"],
                conversion_date=derived["conversion_local_date"],
                conversion_event_at=derived["conversion_event_at"],
                usd_value=derived["value_usd"],
                attributed_campaign_code=derived["campaign_reference"],
                attributed_channel_code=derived["channel_code"],
                pinned_audience_snapshot_reference=derived["audience_snapshot_reference"],
                pinned_audience_snapshot_version=derived["audience_snapshot_version"],
                acceptance_receipt_reference=receipt_reference,
                status="ACCEPTED",
                accepted_at=now_str,
                voided_at=None,
                void_reason_code=None,
                replaced_by_conversion_reference=None,
            )
            entry.replaced_by_conversion_reference = replacement_entry.conversion_reference
        original.superseded_by_submission_reference = replacement_reference

        self.config.submissions[replacement_reference] = replacement
        self.config.receipts[receipt_reference] = receipt
        if replacement_entry is not None:
            self.config.ledger_entries[replacement_entry.conversion_reference] = replacement_entry

        replacement_payload = self._submission_payload(replacement)
        replacement_payload["receipt"] = self._receipt_payload(receipt)
        replacement_payload["ledger_entry"] = None if replacement_entry is None else {
            "conversion_reference": replacement_entry.conversion_reference,
            "status": replacement_entry.status,
            "usd_value": None if replacement_entry.usd_value is None else _money(
                replacement_entry.usd_value),
            "conversion_date": replacement_entry.conversion_date,
        }
        return {
            "reason_code": reason_code,
            "voided_entry": {
                "conversion_reference": entry.conversion_reference,
                "submission_reference": entry.submission_reference,
                "status": entry.status,
                "voided_at": entry.voided_at,
                "void_reason_code": entry.void_reason_code,
                "void_receipt_reference": void_ref,
                "attributed_channel_code": entry.attributed_channel_code,
                "replaced_by_conversion_reference": entry.replaced_by_conversion_reference,
            },
            "replacement": replacement_payload,
        }

    @tool
    def list_lead_submissions(
        self,
        customer_email: Optional[str] = None,
        campaign_reference: Optional[str] = None,
        status: str = "ALL",
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """Browse mirrored LeadForms touches by email, campaign or status, newest submission first.

        Args:
            customer_email: Filter by customer email; compared trimmed and lowercased.
            campaign_reference: Filter by the campaign code carried on the handoff, e.g. RGO-TRAIL26.
            status: ACTIVE, WITHDRAWN or ALL; defaults to ALL so retired revisions remain readable.
            limit: Maximum records to return, 1-100; defaults to 25.
            offset: Number of matching records to skip; defaults to 0.

        Returns:
            Page object with total_count, limit, offset and items carrying each mirror's reference,
            record_sequence, email, submission time, source code, consent and status; empty is valid.
        """
        if customer_email is not None and not isinstance(customer_email, str):
            return _err("INVALID_ARGUMENT", "customer_email must be a string or omitted.",
                        "customer_email")
        if campaign_reference is not None and not isinstance(campaign_reference, str):
            return _err("INVALID_ARGUMENT", "campaign_reference must be a string or omitted.",
                        "campaign_reference")
        if not isinstance(status, str) or status not in ("ACTIVE", "WITHDRAWN", "ALL"):
            return _err("INVALID_ARGUMENT", "status must be ACTIVE, WITHDRAWN or ALL.", "status")
        limit, offset, error = self._paging(limit, offset)
        if error is not None:
            return error
        email_key = _normalize_email(customer_email) if customer_email is not None else None
        revisions: List[LeadSubmissionRecord] = []
        seen = set()
        for row in list(self.config.lead_submissions.values()) + list(
                self.config.lead_submission_history):
            marker = (row.lead_submission_reference, row.record_sequence)
            if marker in seen:
                continue
            seen.add(marker)
            revisions.append(row)
        rows = [
            lead for lead in revisions
            if (email_key is None or lead.customer_email_normalized == email_key)
            and (campaign_reference is None or lead.campaign_reference == campaign_reference)
            and (status == "ALL" or lead.status == status)
        ]
        rows.sort(key=lambda l: (l.submitted_at, l.lead_submission_reference, l.record_sequence),
                  reverse=True)
        return self._page([self._lead_payload(row) for row in rows], limit, offset)

    @tool
    def list_sales_events(
        self,
        customer_email: Optional[str] = None,
        order_reference: Optional[str] = None,
        authorization_standing: str = "ALL",
        status: str = "ALL",
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """Browse mirrored authorized sales events by email, order, standing or status.

        Args:
            customer_email: Filter by customer email; compared trimmed and lowercased.
            order_reference: Filter by the store order reference, e.g. RGO-88213.
            authorization_standing: AUTHORIZED, REVOKED or ALL; defaults to ALL.
            status: ACTIVE, WITHDRAWN or ALL; defaults to ALL so retired revisions remain readable.
            limit: Maximum records to return, 1-100; defaults to 25.
            offset: Number of matching records to skip; defaults to 0.

        Returns:
            Page object with total_count, limit, offset and items carrying each mirror's reference,
            order, email, event time, USD amount, standing and status; empty is valid.
        """
        if customer_email is not None and not isinstance(customer_email, str):
            return _err("INVALID_ARGUMENT", "customer_email must be a string or omitted.",
                        "customer_email")
        if order_reference is not None and not isinstance(order_reference, str):
            return _err("INVALID_ARGUMENT", "order_reference must be a string or omitted.",
                        "order_reference")
        if not isinstance(authorization_standing, str) or \
                authorization_standing not in ("AUTHORIZED", "REVOKED", "ALL"):
            return _err("INVALID_ARGUMENT", "authorization_standing must be AUTHORIZED, REVOKED or ALL.",
                        "authorization_standing")
        if not isinstance(status, str) or status not in ("ACTIVE", "WITHDRAWN", "ALL"):
            return _err("INVALID_ARGUMENT", "status must be ACTIVE, WITHDRAWN or ALL.", "status")
        limit, offset, error = self._paging(limit, offset)
        if error is not None:
            return error
        email_key = _normalize_email(customer_email) if customer_email is not None else None
        revisions: List[AuthorizedSalesEvent] = []
        seen = set()
        for row in list(self.config.sales_events.values()) + list(self.config.sales_event_history):
            marker = (row.event_reference, row.record_sequence)
            if marker in seen:
                continue
            seen.add(marker)
            revisions.append(row)
        rows = [
            sale for sale in revisions
            if (email_key is None or sale.customer_email_normalized == email_key)
            and (order_reference is None or sale.order_reference == order_reference)
            and (authorization_standing == "ALL" or sale.authorization_standing == authorization_standing)
            and (status == "ALL" or sale.status == status)
        ]
        rows.sort(key=lambda s: (s.event_time, s.event_reference, s.record_sequence), reverse=True)
        return self._page([self._sale_payload(row) for row in rows], limit, offset)

    @tool
    def list_conversion_submissions(
        self,
        campaign_reference: Optional[str] = None,
        order_reference: Optional[str] = None,
        conversion_type_code: Optional[str] = None,
        status: str = "ALL",
        conversion_local_date: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List submissions with status, attribution and channel receipt, newest submission first.

        Args:
            campaign_reference: Filter by attributed campaign code, e.g. RGO-TRAIL26.
            order_reference: Filter by client order reference, e.g. RGO-88213.
            conversion_type_code: Filter by LEAD_SUBMIT or PURCHASE.
            status: ACCEPTED, DUPLICATE, REJECTED, VOIDED or ALL; defaults to ALL.
            conversion_local_date: Filter to one America/Denver conversion date, YYYY-MM-DD.
            limit: Maximum records to return, 1-100; defaults to 25.
            offset: Number of matching records to skip; defaults to 0.

        Returns:
            Page object with total_count, limit, offset and items carrying each submission's full
            attribution and embedded receipt; DUPLICATE and REJECTED attempts stay visible.
        """
        for name, value in (("campaign_reference", campaign_reference),
                            ("order_reference", order_reference),
                            ("conversion_type_code", conversion_type_code),
                            ("conversion_local_date", conversion_local_date)):
            if value is not None and not isinstance(value, str):
                return _err("INVALID_ARGUMENT", f"{name} must be a string or omitted.", name)
        if not isinstance(status, str) or status not in ("ACCEPTED", "DUPLICATE", "REJECTED",
                                                         "VOIDED", "ALL"):
            return _err("INVALID_ARGUMENT",
                        "status must be ACCEPTED, DUPLICATE, REJECTED, VOIDED or ALL.", "status")
        if conversion_type_code is not None and conversion_type_code not in CONVERSION_TYPE_CODES:
            return _err("INVALID_CONVERSION_TYPE_CODE",
                        f"conversion_type_code {conversion_type_code!r} is not one of "
                        f"{CONVERSION_TYPE_CODES}.", "conversion_type_code")
        if conversion_local_date is not None and _parse_local_date(conversion_local_date) is None:
            return _err("INVALID_DATE",
                        f"conversion_local_date {conversion_local_date!r} is not a YYYY-MM-DD date.",
                        "conversion_local_date")
        limit, offset, error = self._paging(limit, offset)
        if error is not None:
            return error
        rows = [
            sub for sub in self.config.submissions.values()
            if (campaign_reference is None or sub.campaign_reference == campaign_reference)
            and (order_reference is None or sub.client_order_reference == order_reference)
            and (conversion_type_code is None or sub.conversion_type_code == conversion_type_code)
            and (status == "ALL" or sub.status == status)
            and (conversion_local_date is None or sub.conversion_local_date == conversion_local_date)
        ]
        rows.sort(key=lambda s: (s.submitted_at, s.submission_reference), reverse=True)
        items: List[dict] = []
        for sub in rows:
            payload = self._submission_payload(sub)
            receipt = self.config.receipts.get(sub.receipt_reference)
            payload["receipt"] = None if receipt is None else self._receipt_payload(receipt)
            items.append(payload)
        return self._page(items, limit, offset)

    @tool
    def list_conversion_ledger(
        self,
        campaign_reference: str,
        conversion_date_from: Optional[str] = None,
        conversion_date_to: Optional[str] = None,
        status: str = "ALL",
        channel_code: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """Serve the counted-versus-voided conversion ledger a campaign report aggregates.

        Args:
            campaign_reference: Campaign code whose ledger is read, e.g. RGO-TRAIL26.
            conversion_date_from: Earliest America/Denver conversion date to include, YYYY-MM-DD;
                inclusive.
            conversion_date_to: Latest America/Denver conversion date to include, YYYY-MM-DD;
                inclusive.
            status: ACCEPTED, VOIDED or ALL; defaults to ALL so voids stay visible.
            channel_code: Restrict to PAID_SEARCH, PAID_SOCIAL or LOCAL_RADIO.
            limit: Maximum entries to return, 1-100; defaults to 25.
            offset: Number of matching entries to skip; defaults to 0.

        Returns:
            Object with summary (accepted_count, accepted_value_usd, voided_count, by_channel) plus
            total_count, limit, offset and entries ordered by conversion_date then reference.
        """
        if not isinstance(campaign_reference, str) or not campaign_reference.strip():
            return _err("INVALID_ARGUMENT", "campaign_reference must be a non-empty string.",
                        "campaign_reference")
        for name, value in (("conversion_date_from", conversion_date_from),
                            ("conversion_date_to", conversion_date_to)):
            if value is not None and (not isinstance(value, str) or _parse_local_date(value) is None):
                return _err("INVALID_DATE", f"{name} must be a YYYY-MM-DD date or omitted.", name)
        if not isinstance(status, str) or status not in ("ACCEPTED", "VOIDED", "ALL"):
            return _err("INVALID_ARGUMENT", "status must be ACCEPTED, VOIDED or ALL.", "status")
        if channel_code is not None and (not isinstance(channel_code, str) or
                                        channel_code not in CHANNEL_CODES):
            return _err("INVALID_CHANNEL_CODE",
                        f"channel_code {channel_code!r} is not one of {CHANNEL_CODES}.",
                        "channel_code")
        limit, offset, error = self._paging(limit, offset)
        if error is not None:
            return error
        all_for_campaign = [
            entry for entry in self.config.ledger_entries.values()
            if entry.attributed_campaign_code == campaign_reference
        ]
        if not all_for_campaign and self._current_policy(campaign_reference) is None and \
                not self._policies_for(campaign_reference):
            return _err("CAMPAIGN_POLICY_NOT_FOUND",
                        f"No conversions are recorded for campaign {campaign_reference}.",
                        "campaign_reference")
        rows = [
            entry for entry in all_for_campaign
            if (conversion_date_from is None or entry.conversion_date >= conversion_date_from)
            and (conversion_date_to is None or entry.conversion_date <= conversion_date_to)
            and (status == "ALL" or entry.status == status)
            and (channel_code is None or entry.attributed_channel_code == channel_code)
        ]
        rows.sort(key=lambda e: (e.conversion_date, e.conversion_reference))
        accepted = [e for e in rows if e.status == "ACCEPTED"]
        voided_count = len([e for e in rows if e.status == "VOIDED"])
        accepted_total = sum((_dec(e.usd_value) for e in accepted if e.usd_value is not None),
                             Decimal("0"))
        by_channel: List[dict] = []
        for code in CHANNEL_CODES:
            channel_rows = [e for e in accepted if e.attributed_channel_code == code]
            channel_total = sum((_dec(e.usd_value) for e in channel_rows if e.usd_value is not None),
                                Decimal("0"))
            by_channel.append({
                "channel_code": code,
                "accepted_count": len(channel_rows),
                "accepted_value_usd": _money(channel_total),
            })
        return {
            "campaign_reference": campaign_reference,
            "summary": {
                "accepted_count": len(accepted),
                "accepted_value_usd": _money(accepted_total),
                "voided_count": voided_count,
                "by_channel": by_channel,
            },
            "total_count": len(rows),
            "limit": limit,
            "offset": offset,
            "entries": [self._ledger_payload(entry) for entry in rows[offset:offset + limit]],
        }

    @tool
    def get_conversion_standing(
        self,
        conversion_reference: Optional[str] = None,
        submission_reference: Optional[str] = None,
    ) -> dict:
        """Read one conversion end to end: submission, attribution, receipt, void and correction chain.

        Args:
            conversion_reference: Ledger entry to read, e.g. CVL-00001.
            submission_reference: Submission to read instead, e.g. CVD-00001, for a DUPLICATE or
                REJECTED attempt that has no ledger entry.

        Returns:
            Object with the submission and its embedded receipt, the ledger_entry when one exists,
            matched_evidence for the stored lead and sale, and correction_chain in replacement order.
        """
        if conversion_reference is None and submission_reference is None:
            return _err("CONVERSION_REFERENCE_REQUIRED",
                        "Supply conversion_reference or submission_reference to read a conversion.",
                        "conversion_reference")
        for name, value in (("conversion_reference", conversion_reference),
                            ("submission_reference", submission_reference)):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                return _err("INVALID_ARGUMENT", f"{name} must be a non-empty string or omitted.", name)
        entry: Optional[ConversionLedgerEntry] = None
        submission: Optional[ConversionSubmission] = None
        if conversion_reference is not None:
            entry = self.config.ledger_entries.get(conversion_reference)
            if entry is None:
                return _err("CONVERSION_NOT_FOUND",
                            f"No conversion or submission matches {conversion_reference}.",
                            "conversion_reference")
            submission = self.config.submissions.get(entry.submission_reference)
        else:
            submission = self.config.submissions.get(submission_reference)
            if submission is None:
                return _err("CONVERSION_NOT_FOUND",
                            f"No conversion or submission matches {submission_reference}.",
                            "submission_reference")
            for candidate in self.config.ledger_entries.values():
                if candidate.submission_reference == submission.submission_reference:
                    entry = candidate
                    break
        if submission is None:
            return _err("CONVERSION_NOT_FOUND",
                        f"No submission backs {conversion_reference}.", "conversion_reference")
        receipt = self.config.receipts.get(submission.receipt_reference)
        lead = self.config.lead_submissions.get(submission.matched_lead_submission_reference)
        sale_ref = submission.matched_sales_event_reference
        sale = self.config.sales_events.get(sale_ref) if sale_ref is not None else None
        submission_payload = self._submission_payload(submission)
        submission_payload["receipt"] = None if receipt is None else self._receipt_payload(receipt)
        ledger_payload: Optional[dict] = None
        if entry is not None:
            ledger_payload = {
                "conversion_reference": entry.conversion_reference,
                "status": entry.status,
                "usd_value": None if entry.usd_value is None else _money(entry.usd_value),
                "conversion_date": entry.conversion_date,
                "voided_at": entry.voided_at,
                "void_reason_code": entry.void_reason_code,
                "replaced_by_conversion_reference": entry.replaced_by_conversion_reference,
            }
        matched_evidence = {
            "lead": None if lead is None else {
                "lead_submission_reference": lead.lead_submission_reference,
                "record_sequence": lead.record_sequence,
                "submitted_at": lead.submitted_at,
                "tracking_source_code": lead.tracking_source_code,
                "status": lead.status,
            },
            "sale": None if sale is None else {
                "event_reference": sale.event_reference,
                "record_sequence": sale.record_sequence,
                "order_reference": sale.order_reference,
                "event_time": sale.event_time,
                "amount_usd": _money(sale.amount_usd),
                "authorization_standing": sale.authorization_standing,
                "status": sale.status,
            },
            "attributed_as_submitted": {
                "tracking_source_code": submission.tracking_source_code,
                "channel_code": submission.channel_code,
                "value_usd": None if submission.value_usd is None else _money(submission.value_usd),
                "conversion_event_at": submission.conversion_event_at,
                "audience_snapshot_reference": submission.audience_snapshot_reference,
            },
        }
        return {
            "submission": submission_payload,
            "receipt": None if receipt is None else self._receipt_payload(receipt),
            "ledger_entry": ledger_payload,
            "matched_evidence": matched_evidence,
            "correction_chain": self._chain_refs(self.config.submissions,
                                                 submission.submission_reference),
        }


DATABASE_SCHEMA = [
    CampaignAttributionPolicy,
    LeadSubmissionRecord,
    AuthorizedSalesEvent,
    ConversionSubmission,
    ChannelReceipt,
    ConversionLedgerEntry,
    ConversionDeskModel,
]

TOOL_CLASS = ConversionDesk
