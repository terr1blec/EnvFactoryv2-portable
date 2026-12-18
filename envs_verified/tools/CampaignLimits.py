"""CampaignLimits: the dated June 2026 rules register for Fieldnote Media's Wren & Loom close.

Read-only register operated by the media finance lead. It supplies the policy revisions,
per-channel monthly budget caps, exact return-routing recipients and subject tags, and the
closed code sets. It never computes a total, validates a message or sends mail.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

NY_TZ = ZoneInfo("America/New_York")
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
REGISTER_FAMILY = "WL-ATTRIBUTION-POLICY"
APPROVER = "Media Finance Lead, Fieldnote Media"
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"

CHANNEL_CODES: List[str] = ["META", "GOOG", "TIKT"]
MESSAGE_KINDS: List[str] = ["RETURN", "HOLD", "CORRECTION"]
MESSAGE_KIND_ORDER: Dict[str, int] = {"RETURN": 1, "HOLD": 2, "CORRECTION": 3}
CODE_SET_ORDER: List[str] = ["channel_code", "ad_group_status", "attribution_status", "return_status"]
CODE_SET_CODES: Dict[str, List[str]] = {
    "channel_code": CHANNEL_CODES,
    "ad_group_status": ["FINAL", "TEST", "VOIDED", "PAUSED"],
    "attribution_status": ["FINAL", "PENDING", "CANCELLED"],
    "return_status": ["FINAL", "FINAL_OVER_CAP", "HOLD_MISSING_SPEND"],
}

RETURN_BODY_FIELDS: List[str] = [
    "client_code",
    "client_name",
    "campaign_code",
    "campaign_name",
    "period_start",
    "period_end",
    "channel_code",
    "eligible_group_count",
    "total_spend_usd",
    "total_attributed_revenue_usd",
    "return_ratio",
    "budget_cap_usd",
    "cap_variance_usd",
    "return_status",
    "prepared_by",
    "prepared_at",
]
HOLD_BODY_FIELDS: List[str] = [
    "client_code",
    "client_name",
    "campaign_code",
    "campaign_name",
    "period_start",
    "period_end",
    "channel_code",
    "eligible_group_count",
    "total_attributed_revenue_usd",
    "budget_cap_usd",
    "cap_variance_usd",
    "return_status",
    "prepared_by",
    "prepared_at",
    "hold_reason",
    "blocking_ad_group_key",
    "revenue_recorded_usd",
    "resolution_owner",
]
CORRECTION_BODY_FIELDS: List[str] = list(RETURN_BODY_FIELDS) + ["supersedes_note"]

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATETIME_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(Z|[+-]\d{2}:?\d{2})?$"
)

AUTHORING_POLICY = {
    "seed": ["/policy_revisions", "/channel_terms", "/routing_rules", "/code_set_entries"],
    "advance": [],
    "protected": ["/current_time"],
    "collections": {},
}


class _BadArgument(Exception):
    """Internal signal for a refused argument; converted into a refusal envelope."""

    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field
        self.message = message


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

ChannelCode = Literal["META", "GOOG", "TIKT"]
MessageKind = Literal["RETURN", "HOLD", "CORRECTION"]
AdGroupStatus = Literal["FINAL", "TEST", "VOIDED", "PAUSED"]
AttributionStatus = Literal["FINAL", "PENDING", "CANCELLED"]
ReturnStatus = Literal["FINAL", "FINAL_OVER_CAP", "HOLD_MISSING_SPEND"]
RevisionStatus = Literal["IN_FORCE", "SUPERSEDED", "SCHEDULED"]


class PolicyScope(BaseModel):
    """Client, campaign and reporting window one revision governs."""

    client_code: str = Field(description="Client code, e.g. WL-01.")
    campaign_code: str = Field(description="Campaign code, e.g. CMP-SR26.")
    period_start: str = Field(pattern=DATE_PATTERN, description="First business date of the reporting window.")
    period_end: str = Field(pattern=DATE_PATTERN, description="Last business date of the reporting window.")
    period_label: str = Field(description="Reporting period label, e.g. Jun-2026.")


class PermittedReturnStatus(BaseModel):
    """One permitted Channel Summary return status and the message kind it implies."""

    status: ReturnStatus = Field(description="Permitted return_status literal.")
    implied_message_kind: MessageKind = Field(description="Message kind this status implies.")


class RequiredFields(BaseModel):
    """Ordered body keys per message kind, as fixed by one revision."""

    RETURN: List[str] = Field(description="Ordered required body keys for a RETURN message.")
    HOLD: Optional[List[str]] = Field(default=None, description="Ordered required body keys for a HOLD message; null when the revision defines no hold status.")
    CORRECTION: List[str] = Field(description="Ordered required body keys for a CORRECTION message.")


class RuleBody(BaseModel):
    """The complete rule set of exactly one revision; never merged with another revision."""

    scope: PolicyScope
    in_scope_ad_group_statuses: List[AdGroupStatus]
    excluded_ad_group_statuses: List[AdGroupStatus]
    in_scope_attribution_statuses: List[AttributionStatus]
    excluded_attribution_statuses: List[AttributionStatus]
    join_key: Literal["ad_group_key"] = Field(description="Stable key rows are matched and grouped on.")
    grouping_dimension: Literal["channel_code"] = Field(description="Dimension group totals are built on.")
    excluded_before_grouping: str
    ratio_formula: str
    ratio_rounding: Literal["HALF_UP"]
    ratio_decimals: int = Field(ge=0)
    ratio_scale: Literal["RATIO"]
    zero_spend_rule: str
    missing_spend_rule: str
    cap_variance_formula: str
    cap_comparison_rule: str
    eligible_group_count_rule: str
    permitted_return_statuses: List[PermittedReturnStatus]
    exactly_one_status_per_channel_row: bool
    required_fields: RequiredFields
    time_zone_for_prepared_at: str


class PolicyRevision(BaseModel):
    """One dated, immutable revision of the Wren & Loom attribution and return policy."""

    revision_id: str = Field(description="Stable register identifier, e.g. WL-POL-2026-06-r2.")
    policy_family: str = Field(description="Document family; the register holds WL-ATTRIBUTION-POLICY.")
    title: str = Field(description="Human title of the revision.")
    revision_number: int = Field(ge=1, description="Revision number within the family's month.")
    published_at: str = Field(description="ISO 8601 timestamp with the America/New_York offset at publication.")
    effective_from: str = Field(pattern=DATE_PATTERN, description="America/New_York date the revision starts to apply.")
    effective_to: Optional[str] = Field(default=None, pattern=DATE_PATTERN, description="Inclusive last date, or null while open-ended.")
    status: RevisionStatus = Field(description="Status as published.")
    supersedes_revision_id: Optional[str] = Field(default=None, description="Predecessor revision, or null for the first.")
    approved_by: str = Field(description="Role string of the approver.")
    change_summary: str = Field(description="One-line statement of what this revision changed.")
    rule_body: RuleBody


class ChannelTerm(BaseModel):
    """One channel's dated monthly budget cap for the client and campaign."""

    term_id: str = Field(description="Stable identifier, e.g. TERM-WL-26-GOOG-v1.")
    term_version: str = Field(description="Version label of the term.")
    channel_code: ChannelCode
    channel_name: str = Field(description="Display label: Paid social, Paid search or Short video.")
    client_code: str
    campaign_code: str
    cap_amount_usd: str = Field(pattern=r"^\d+\.\d{2}$", description="Monthly cap as a two-decimal USD string.")
    currency: Literal["USD"]
    cap_period: Literal["MONTHLY"]
    cap_basis: Literal["GROSS_SCOPE_SPEND"]
    over_cap_behavior: Literal["PUBLISH_WITH_OVER_CAP_STATUS"]
    effective_from: str = Field(pattern=DATE_PATTERN, description="America/New_York date the cap starts to apply.")
    effective_to: Optional[str] = Field(default=None, pattern=DATE_PATTERN, description="Inclusive last date, or null while open-ended.")
    notes: str = Field(description="Same-window rule context for the reader.")


class RoutingRule(BaseModel):
    """The exact wire strings for one channel and message kind."""

    routing_id: str = Field(description="Stable identifier, e.g. RTE-26-TIKT-HOLD.")
    register_revision_id: str = Field(description="Policy revision that published this row.")
    channel_code: ChannelCode
    message_kind: MessageKind
    recipient: str = Field(description="One RFC 5322 addr-spec literal, no display name or group alias.")
    subject_tag: str = Field(description="The exact subject literal, used verbatim.")
    required_body_fields: List[str] = Field(description="Ordered required body key list for this message kind.")
    effective_from: str = Field(pattern=DATE_PATTERN, description="America/New_York date the row starts to govern.")
    effective_to: Optional[str] = Field(default=None, pattern=DATE_PATTERN, description="Inclusive last date, or null while open-ended.")
    status: Literal["ACTIVE", "SUPERSEDED"]
    register_notes: str


class CodeSetEntry(BaseModel):
    """One entry of a closed vocabulary with its close-specific eligibility flag."""

    code_set: Literal["channel_code", "ad_group_status", "attribution_status", "return_status"]
    code: str = Field(description="The literal code as it appears on upstream rows.")
    label: str = Field(description="Short human label.")
    in_scope_for_june_2026_close: Optional[bool] = Field(default=None, description="True only for codes that may enter the June close; null where every code is usable.")
    sort_order: int = Field(ge=1, description="1-based order within the set; fixes the Channel Summary row order for channel_code.")
    implied_message_kind: Optional[MessageKind] = Field(default=None, description="On return_status entries only: the message kind the status implies.")
    notes: str

    @model_validator(mode="after")
    def _validate_code(self) -> "CodeSetEntry":
        allowed = CODE_SET_CODES.get(self.code_set, [])
        if self.code not in allowed:
            raise ValueError(
                f"code_set {self.code_set} does not accept code {self.code}; valid codes: {', '.join(allowed)}"
            )
        if self.code_set != "return_status" and self.implied_message_kind is not None:
            raise ValueError(
                f"entry {self.code_set}:{self.code} sets implied_message_kind, which belongs to the return_status set only"
            )
        return self


# ---------------------------------------------------------------------------
# Opening fixtures (published before the close; the register is append-only)
# ---------------------------------------------------------------------------

_TERM_NOTES = (
    "Measured against gross in-scope June spend on the same 2026-06-01..2026-06-30 window; "
    "never prorated and never substituted by a platform daily budget."
)

_JUNE_SCOPE = {
    "client_code": "WL-01",
    "campaign_code": "CMP-SR26",
    "period_start": "2026-06-01",
    "period_end": "2026-06-30",
    "period_label": "Jun-2026",
}

_MAY_RULE_BODY = {
    "scope": {
        "client_code": "WL-01",
        "campaign_code": "CMP-SR26",
        "period_start": "2026-05-01",
        "period_end": "2026-05-31",
        "period_label": "May-2026",
    },
    "in_scope_ad_group_statuses": ["FINAL"],
    "excluded_ad_group_statuses": ["TEST", "VOIDED", "PAUSED"],
    "in_scope_attribution_statuses": ["FINAL"],
    "excluded_attribution_statuses": ["PENDING", "CANCELLED"],
    "join_key": "ad_group_key",
    "grouping_dimension": "channel_code",
    "excluded_before_grouping": (
        "TEST and VOIDED ad groups, and their attributed revenue, are removed before any grouping "
        "or summation; display name is never a join or grouping key because names repeat across "
        "clients and campaigns"
    ),
    "ratio_formula": (
        "ROUND_HALF_UP(total_attributed_revenue_usd / total_spend_usd, 2) expressed as a multiple "
        "(1.25 = $1.25 revenue per $1.00 spend, never x100)"
    ),
    "ratio_rounding": "HALF_UP",
    "ratio_decimals": 2,
    "ratio_scale": "RATIO",
    "zero_spend_rule": "A present 0.00 spend on an eligible row is a real value and enters total_spend exactly as recorded.",
    "missing_spend_rule": "Missing spend values are handled outside the register in this revision; no hold status is defined for them.",
    "cap_variance_formula": "cap_variance_usd = cap_amount_usd - total_spend_usd",
    "cap_comparison_rule": (
        "Compare total_spend with the May cap for the same 2026-05-01..2026-05-31 window, never prorated"
    ),
    "eligible_group_count_rule": "Count distinct in-scope ad_group_key values with a FINAL attribution row.",
    "permitted_return_statuses": [
        {"status": "FINAL", "implied_message_kind": "RETURN"},
        {"status": "FINAL_OVER_CAP", "implied_message_kind": "RETURN"},
    ],
    "exactly_one_status_per_channel_row": True,
    "required_fields": {
        "RETURN": list(RETURN_BODY_FIELDS),
        "HOLD": None,
        "CORRECTION": list(CORRECTION_BODY_FIELDS),
    },
    "time_zone_for_prepared_at": "-04:00",
}

_JUNE_R1_RULE_BODY = {
    "scope": dict(_JUNE_SCOPE),
    "in_scope_ad_group_statuses": ["FINAL"],
    "excluded_ad_group_statuses": ["TEST", "VOIDED", "PAUSED"],
    "in_scope_attribution_statuses": ["FINAL"],
    "excluded_attribution_statuses": ["PENDING", "CANCELLED"],
    "join_key": "ad_group_key",
    "grouping_dimension": "channel_code",
    "excluded_before_grouping": (
        "TEST and VOIDED ad groups, and their attributed revenue, are removed before any grouping "
        "or summation; display name is never a join or grouping key because names repeat across "
        "clients and campaigns"
    ),
    "ratio_formula": (
        "ROUND_HALF_UP(total_attributed_revenue_usd / total_spend_usd, 2) expressed as a multiple; this "
        "revision does not state whether the ratio is taken on group totals or as the mean of row-level "
        "ratios, an ambiguity corrected by WL-POL-2026-06-r2 which fixes the unrounded group totals"
    ),
    "ratio_rounding": "HALF_UP",
    "ratio_decimals": 2,
    "ratio_scale": "RATIO",
    "zero_spend_rule": "A present 0.00 spend on an eligible row is a real value and enters total_spend exactly as recorded.",
    "missing_spend_rule": (
        "Absent spend values are escalated to the media finance lead case by case; this revision defines no "
        "hold status for them (HOLD_MISSING_SPEND was added by WL-POL-2026-06-r2)"
    ),
    "cap_variance_formula": (
        "cap_variance_usd = cap_amount_usd - total_spend_usd (the sign is corrected to spend - cap by "
        "WL-POL-2026-06-r2)"
    ),
    "cap_comparison_rule": (
        "Compare total_spend with the June cap for the same 2026-06-01..2026-06-30 window, never prorated"
    ),
    "eligible_group_count_rule": "Count distinct in-scope ad_group_key values with a FINAL attribution row.",
    "permitted_return_statuses": [
        {"status": "FINAL", "implied_message_kind": "RETURN"},
        {"status": "FINAL_OVER_CAP", "implied_message_kind": "RETURN"},
    ],
    "exactly_one_status_per_channel_row": True,
    "required_fields": {
        "RETURN": list(RETURN_BODY_FIELDS),
        "HOLD": None,
        "CORRECTION": list(CORRECTION_BODY_FIELDS),
    },
    "time_zone_for_prepared_at": "-04:00",
}

_JUNE_R2_RULE_BODY = {
    "scope": dict(_JUNE_SCOPE),
    "in_scope_ad_group_statuses": ["FINAL"],
    "excluded_ad_group_statuses": ["TEST", "VOIDED", "PAUSED"],
    "in_scope_attribution_statuses": ["FINAL"],
    "excluded_attribution_statuses": ["PENDING", "CANCELLED"],
    "join_key": "ad_group_key",
    "grouping_dimension": "channel_code",
    "excluded_before_grouping": (
        "TEST and VOIDED ad groups, and their attributed revenue, are removed before any grouping "
        "or summation; display name is never a join or grouping key because names repeat across "
        "clients and campaigns"
    ),
    "ratio_formula": (
        "ROUND_HALF_UP(total_attributed_revenue_usd / total_spend_usd, 2) computed on the unrounded group "
        "totals, never the mean of row-level ratios; expressed as a multiple (1.25 = $1.25 revenue per "
        "$1.00 spend, never x100)"
    ),
    "ratio_rounding": "HALF_UP",
    "ratio_decimals": 2,
    "ratio_scale": "RATIO",
    "zero_spend_rule": (
        "A present 0.00 spend on an eligible row is a real value and enters total_spend exactly as recorded; "
        "if a channel's summed total_spend is exactly 0.00 its totals are kept, return_ratio is left blank and "
        "the row carries HOLD_MISSING_SPEND because no ratio can be computed"
    ),
    "missing_spend_rule": (
        "An absent spend value is never coerced to 0.00; if any eligible row's spend is absent, that channel's "
        "total_spend and return_ratio are left blank and it carries HOLD_MISSING_SPEND, while "
        "eligible_group_count and total_attributed_revenue are still recorded"
    ),
    "cap_variance_formula": (
        "cap_variance_usd = total_spend_usd - cap_amount_usd (positive = over cap, negative = under cap, "
        "0.00 = exactly at cap)"
    ),
    "cap_comparison_rule": (
        "Compare unrounded total_spend with the June cap for the same 2026-06-01..2026-06-30 window, never "
        "prorated: spend equal to the cap is FINAL, one cent above is FINAL_OVER_CAP, which is still published "
        "because the cap flags and never blocks"
    ),
    "eligible_group_count_rule": (
        "Count distinct in-scope ad_group_key values with a FINAL attribution row, independent of whether spend "
        "is present; a held channel still reports its count"
    ),
    "permitted_return_statuses": [
        {"status": "FINAL", "implied_message_kind": "RETURN"},
        {"status": "FINAL_OVER_CAP", "implied_message_kind": "RETURN"},
        {"status": "HOLD_MISSING_SPEND", "implied_message_kind": "HOLD"},
    ],
    "exactly_one_status_per_channel_row": True,
    "required_fields": {
        "RETURN": list(RETURN_BODY_FIELDS),
        "HOLD": list(HOLD_BODY_FIELDS),
        "CORRECTION": list(CORRECTION_BODY_FIELDS),
    },
    "time_zone_for_prepared_at": "-04:00",
}


class CampaignLimitsConfig(BaseModel):
    """Complete register state: the clock plus the four tables the register publishes."""

    current_time: str = Field(
        default=OPENING_INSTANT,
        description="Register clock, ISO 8601 with offset; opening is 2026-07-20T14:00:00+00:00 (10:00 America/New_York).",
    )
    policy_revisions: Dict[str, PolicyRevision] = Field(
        default_factory=lambda: _policy_revisions(), description="Policy revisions, keyed by revision_id."
    )
    channel_terms: Dict[str, ChannelTerm] = Field(
        default_factory=lambda: _channel_terms(), description="Channel budget terms, keyed by term_id."
    )
    routing_rules: Dict[str, RoutingRule] = Field(
        default_factory=lambda: _routing_rules(), description="Return routing rows, keyed by routing_id."
    )
    code_set_entries: Dict[str, CodeSetEntry] = Field(
        default_factory=lambda: _code_set_entries(), description="Closed vocabulary entries, keyed by '<code_set>:<code>'."
    )


# ---------------------------------------------------------------------------
# Fixture builders
# ---------------------------------------------------------------------------


def _policy_revisions() -> Dict[str, PolicyRevision]:
    rows = [
        PolicyRevision(
            revision_id="WL-POL-2026-05-r2",
            policy_family=REGISTER_FAMILY,
            title="May 2026 attribution and return policy",
            revision_number=2,
            published_at="2026-05-06T09:15:00-04:00",
            effective_from="2026-05-01",
            effective_to="2026-05-31",
            status="SUPERSEDED",
            supersedes_revision_id=None,
            approved_by=APPROVER,
            change_summary="May close rules; routing to individual channel owners",
            rule_body=dict(_MAY_RULE_BODY),
        ),
        PolicyRevision(
            revision_id="WL-POL-2026-06-r1",
            policy_family=REGISTER_FAMILY,
            title="June 2026 attribution and return policy",
            revision_number=1,
            published_at="2026-06-01T08:45:00-04:00",
            effective_from="2026-06-01",
            effective_to="2026-06-11",
            status="SUPERSEDED",
            supersedes_revision_id="WL-POL-2026-05-r2",
            approved_by=APPROVER,
            change_summary="June rules published; ratio wording ambiguous about row-mean",
            rule_body=dict(_JUNE_R1_RULE_BODY),
        ),
        PolicyRevision(
            revision_id="WL-POL-2026-06-r2",
            policy_family=REGISTER_FAMILY,
            title="June 2026 attribution and return policy",
            revision_number=2,
            published_at="2026-06-12T09:30:00-04:00",
            effective_from="2026-06-12",
            effective_to=None,
            status="IN_FORCE",
            supersedes_revision_id="WL-POL-2026-06-r1",
            approved_by=APPROVER,
            change_summary=(
                "Ratio computed on unrounded group totals; cap variance fixed as spend - cap; "
                "HOLD_MISSING_SPEND added; registered shared return addresses replace personal ones"
            ),
            rule_body=dict(_JUNE_R2_RULE_BODY),
        ),
    ]
    return {row.revision_id: row for row in rows}


def _channel_terms() -> Dict[str, ChannelTerm]:
    rows = [
        ("TERM-WL-26-META-v1", "META", "Paid social", "15000.00"),
        ("TERM-WL-26-GOOG-v1", "GOOG", "Paid search", "12000.00"),
        ("TERM-WL-26-TIKT-v1", "TIKT", "Short video", "6000.00"),
    ]
    terms = [
        ChannelTerm(
            term_id=term_id,
            term_version="v1",
            channel_code=channel,
            channel_name=name,
            client_code="WL-01",
            campaign_code="CMP-SR26",
            cap_amount_usd=cap,
            currency="USD",
            cap_period="MONTHLY",
            cap_basis="GROSS_SCOPE_SPEND",
            over_cap_behavior="PUBLISH_WITH_OVER_CAP_STATUS",
            effective_from="2026-06-01",
            effective_to=None,
            notes=_TERM_NOTES,
        )
        for term_id, channel, name, cap in rows
    ]
    return {term.term_id: term for term in terms}


def _routing_rules() -> Dict[str, RoutingRule]:
    june_note = (
        "June rows replace the personal addresses used on the May thread; the subject tag is used verbatim."
    )
    may_note = (
        "May thread used individual channel-owner addresses; superseded on 2026-06-12 by the registered "
        "shared return addresses."
    )
    june = [
        ("RTE-26-META-RET", "META", "RETURN", "paidsocial.returns@fieldnotemedia.example",
         "[WL-SR26][JUN-2026][META] Channel return", RETURN_BODY_FIELDS),
        ("RTE-26-GOOG-RET", "GOOG", "RETURN", "paidsearch.returns@fieldnotemedia.example",
         "[WL-SR26][JUN-2026][GOOG] Channel return", RETURN_BODY_FIELDS),
        ("RTE-26-TIKT-RET", "TIKT", "RETURN", "shortvideo.returns@fieldnotemedia.example",
         "[WL-SR26][JUN-2026][TIKT] Channel return", RETURN_BODY_FIELDS),
        ("RTE-26-TIKT-HOLD", "TIKT", "HOLD", "shortvideo.returns@fieldnotemedia.example",
         "[WL-SR26][JUN-2026][TIKT] HOLD - missing spend", HOLD_BODY_FIELDS),
        ("RTE-26-META-COR", "META", "CORRECTION", "paidsocial.returns@fieldnotemedia.example",
         "[WL-SR26][JUN-2026][META] CORRECTION", CORRECTION_BODY_FIELDS),
        ("RTE-26-GOOG-COR", "GOOG", "CORRECTION", "paidsearch.returns@fieldnotemedia.example",
         "[WL-SR26][JUN-2026][GOOG] CORRECTION", CORRECTION_BODY_FIELDS),
        ("RTE-26-TIKT-COR", "TIKT", "CORRECTION", "shortvideo.returns@fieldnotemedia.example",
         "[WL-SR26][JUN-2026][TIKT] CORRECTION", CORRECTION_BODY_FIELDS),
    ]
    may = [
        ("RTE-26-05-META-RET", "META", "RETURN", "j.moreau@fieldnotemedia.example",
         "[WL-SR26][MAY-2026][META] Return", RETURN_BODY_FIELDS),
        ("RTE-26-05-GOOG-RET", "GOOG", "RETURN", "d.reyes@fieldnotemedia.example",
         "[WL-SR26][MAY-2026][GOOG] Return", RETURN_BODY_FIELDS),
        ("RTE-26-05-TIKT-RET", "TIKT", "RETURN", "s.lindqvist@fieldnotemedia.example",
         "[WL-SR26][MAY-2026][TIKT] Return", RETURN_BODY_FIELDS),
    ]
    rules: List[RoutingRule] = []
    for routing_id, channel, kind, recipient, tag, fields in june:
        rules.append(
            RoutingRule(
                routing_id=routing_id,
                register_revision_id="WL-POL-2026-06-r2",
                channel_code=channel,
                message_kind=kind,
                recipient=recipient,
                subject_tag=tag,
                required_body_fields=list(fields),
                effective_from="2026-06-12",
                effective_to=None,
                status="ACTIVE",
                register_notes=june_note,
            )
        )
    for routing_id, channel, kind, recipient, tag, fields in may:
        rules.append(
            RoutingRule(
                routing_id=routing_id,
                register_revision_id="WL-POL-2026-05-r2",
                channel_code=channel,
                message_kind=kind,
                recipient=recipient,
                subject_tag=tag,
                required_body_fields=list(fields),
                effective_from="2026-05-06",
                effective_to="2026-06-11",
                status="SUPERSEDED",
                register_notes=may_note,
            )
        )
    return {row.routing_id: row for row in rules}


def _code_set_entries() -> Dict[str, CodeSetEntry]:
    rows = [
        ("channel_code", "META", "Paid social", None, 1, None,
         "Also fixes Channel Summary row 1; the badge carried on spend and attribution rows."),
        ("channel_code", "GOOG", "Paid search", None, 2, None,
         "Also fixes Channel Summary row 2."),
        ("channel_code", "TIKT", "Short video", None, 3, None,
         "Also fixes Channel Summary row 3."),
        ("ad_group_status", "FINAL", "Final", True, 1, None,
         "The only ad-group status that may enter the June close; its spend and attributed revenue count."),
        ("ad_group_status", "TEST", "Test", False, 2, None,
         "Removed with its attributed revenue before any grouping or summation."),
        ("ad_group_status", "VOIDED", "Voided", False, 3, None,
         "Removed with its attributed revenue before any grouping or summation."),
        ("ad_group_status", "PAUSED", "Paused", False, 4, None,
         "Never a June spend input even when it carries spend; excluded before grouping."),
        ("attribution_status", "FINAL", "Final attribution", True, 1, None,
         "The only attribution status whose revenue may contribute to a channel total."),
        ("attribution_status", "PENDING", "Pending", False, 2, None,
         "Revenue excluded until the attribution row is finalised."),
        ("attribution_status", "CANCELLED", "Cancelled", False, 3, None,
         "Revenue excluded; the row may stay on the sheet as history."),
        ("return_status", "FINAL", "Within cap", None, 1, "RETURN",
         "Exactly one status per channel row; send the RETURN message using the June RETURN routing row."),
        ("return_status", "FINAL_OVER_CAP", "Over cap, still published", None, 2, "RETURN",
         "Cap flags but never blocks; variance is total_spend - cap."),
        ("return_status", "HOLD_MISSING_SPEND", "Held - spend not publishable", None, 3, "HOLD",
         "Total spend and ratio blank; count and revenue still recorded; use the HOLD routing row."),
    ]
    return {
        f"{code_set}:{code}": CodeSetEntry(
            code_set=code_set,
            code=code,
            label=label,
            in_scope_for_june_2026_close=in_scope,
            sort_order=order,
            implied_message_kind=kind,
            notes=notes,
        )
        for code_set, code, label, in_scope, order, kind, notes in rows
    }


def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field:
        error["field"] = field
    return {"success": False, "error": error}


def _parse_business_instant(value: str) -> datetime:
    """Resolve an ISO 8601 date or date-time string to an aware America/New_York instant."""
    text = value.strip()
    if _DATE_RE.match(text):
        try:
            parsed_date = date.fromisoformat(text)
        except ValueError as exc:
            raise _BadArgument("as_of", f"as_of is not a calendar date: {exc}") from exc
        if parsed_date.isoformat() != text:
            raise _BadArgument("as_of", "as_of must be a zero-padded YYYY-MM-DD calendar date")
        return datetime(parsed_date.year, parsed_date.month, parsed_date.day, tzinfo=NY_TZ)
    if _DATETIME_RE.match(text):
        raw = text[:-1] + "+00:00" if text.endswith("Z") else text
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError as exc:
            raise _BadArgument("as_of", f"as_of is not a valid ISO 8601 instant: {exc}") from exc
        if date(parsed.year, parsed.month, parsed.day).isoformat() != text[:10]:
            raise _BadArgument("as_of", "as_of must carry a zero-padded YYYY-MM-DD date")
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=NY_TZ)
        return parsed.astimezone(NY_TZ)
    raise _BadArgument(
        "as_of", "as_of must be an ISO 8601 date (YYYY-MM-DD) or date-time string, e.g. 2026-07-20 or 2026-07-20T10:00:00-04:00"
    )


def _window_contains(effective_from: str, effective_to: Optional[str], local_day: date) -> bool:
    start = date.fromisoformat(effective_from)
    if local_day < start:
        return False
    if effective_to is None:
        return True
    return local_day <= date.fromisoformat(effective_to)


def _window_status(effective_from: str, effective_to: Optional[str], local_day: date) -> str:
    if local_day < date.fromisoformat(effective_from):
        return "SCHEDULED"
    if effective_to is not None and local_day > date.fromisoformat(effective_to):
        return "SUPERSEDED"
    return "IN_FORCE"


def _neg_date(value: str) -> tuple:
    year, month, day = (int(part) for part in value.split("-"))
    return (-year, -month, -day)


def _revision_payload(revision: PolicyRevision, status: str) -> dict:
    return {
        "revision_id": revision.revision_id,
        "policy_family": revision.policy_family,
        "revision_number": revision.revision_number,
        "published_at": revision.published_at,
        "effective_from": revision.effective_from,
        "effective_to": revision.effective_to,
        "status": status,
        "supersedes_revision_id": revision.supersedes_revision_id,
        "approved_by": revision.approved_by,
        "change_summary": revision.change_summary,
        "rule_body": revision.rule_body.model_dump(),
    }


def _revision_stub(revision: PolicyRevision, status: str) -> dict:
    return {
        "revision_id": revision.revision_id,
        "policy_family": revision.policy_family,
        "title": revision.title,
        "revision_number": revision.revision_number,
        "published_at": revision.published_at,
        "effective_from": revision.effective_from,
        "effective_to": revision.effective_to,
        "status": status,
        "supersedes_revision_id": revision.supersedes_revision_id,
        "change_summary": revision.change_summary,
        "approved_by": revision.approved_by,
    }


def _term_payload(term: ChannelTerm) -> dict:
    return {
        "term_id": term.term_id,
        "term_version": term.term_version,
        "channel_code": term.channel_code,
        "channel_name": term.channel_name,
        "client_code": term.client_code,
        "campaign_code": term.campaign_code,
        "cap_amount_usd": term.cap_amount_usd,
        "currency": term.currency,
        "cap_period": term.cap_period,
        "cap_basis": term.cap_basis,
        "over_cap_behavior": term.over_cap_behavior,
        "effective_from": term.effective_from,
        "effective_to": term.effective_to,
        "notes": term.notes,
    }


def _routing_payload(row: RoutingRule) -> dict:
    return {
        "routing_id": row.routing_id,
        "register_revision_id": row.register_revision_id,
        "channel_code": row.channel_code,
        "message_kind": row.message_kind,
        "recipient": row.recipient,
        "subject_tag": row.subject_tag,
        "required_body_fields": list(row.required_body_fields),
        "effective_from": row.effective_from,
        "effective_to": row.effective_to,
        "status": row.status,
        "register_notes": row.register_notes,
    }


def _entry_payload(entry: CodeSetEntry) -> dict:
    return {
        "code": entry.code,
        "label": entry.label,
        "in_scope_for_june_2026_close": entry.in_scope_for_june_2026_close,
        "sort_order": entry.sort_order,
        "implied_message_kind": entry.implied_message_kind,
        "notes": entry.notes,
    }


def _covered_ranges(revisions: Dict[str, PolicyRevision]) -> str:
    ordered = sorted(revisions.values(), key=lambda row: (row.effective_from, row.revision_id))
    return ", ".join(
        f"{row.effective_from}..{row.effective_to or 'open'} ({row.revision_id})" for row in ordered
    )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored register edits that break a domain invariant."""
    revisions = after.get("policy_revisions") or {}
    for routing_id, row in (after.get("routing_rules") or {}).items():
        reference = row.get("register_revision_id")
        if reference not in revisions:
            raise ValueError(
                f"routing row {routing_id} names register_revision_id {reference!r}, which is not a published "
                f"revision; accepted values: {', '.join(sorted(revisions))}"
            )
    for entry_id, entry in (after.get("code_set_entries") or {}).items():
        code_set = entry.get("code_set")
        allowed = CODE_SET_CODES.get(code_set, [])
        if entry.get("code") not in allowed:
            raise ValueError(
                f"code-set entry {entry_id} has code {entry.get('code')!r} in code_set {code_set!r}; "
                f"accepted codes: {', '.join(allowed) or '<none>'}"
            )
    windows = sorted(
        (row["effective_from"], row.get("effective_to") or "9999-12-31", revision_id)
        for revision_id, row in revisions.items()
    )
    for previous, current in zip(windows, windows[1:]):
        if current[0] <= previous[1]:
            raise ValueError(
                f"policy revisions {previous[2]} ({previous[0]}..{previous[1]}) and {current[2]} "
                f"({current[0]}..{current[1]}) have overlapping effective windows; a revision must start "
                "after its predecessor's effective_to so as-of resolution stays unambiguous"
            )


class CampaignLimits:
    """The dated June 2026 rules register for the Wren & Loom paid-media close."""

    def __init__(self, config: dict):
        self.config = CampaignLimitsConfig(**config)

    # -- helpers (never exposed) -------------------------------------------

    def _resolve_as_of(self, value: Optional[str]) -> datetime:
        if value is None:
            raw = self.config.current_time
        elif isinstance(value, str):
            raw = value
        else:
            raise _BadArgument("as_of", "as_of must be an ISO 8601 date (YYYY-MM-DD) or date-time string")
        try:
            return _parse_business_instant(raw)
        except _BadArgument as exc:
            raise _BadArgument("as_of", exc.message) from exc

    def _channel_sort(self) -> Dict[str, int]:
        return {
            entry.code: entry.sort_order
            for entry in self.config.code_set_entries.values()
            if entry.code_set == "channel_code"
        }

    # -- public tools -------------------------------------------------------

    @tool
    def list_policy_revisions(
        self,
        policy_family: Optional[str] = "WL-ATTRIBUTION-POLICY",
        as_of: Optional[str] = None,
        include_superseded: bool = True,
    ) -> dict:
        """List the register's dated policy revisions, newest effective window first.

        Args:
            policy_family: Document family to list; the register publishes only ``WL-ATTRIBUTION-POLICY``. Any other value is refused with ``not_found``.
            as_of: ISO 8601 date (``YYYY-MM-DD``) or date-time selecting the revisions whose inclusive effective window contains that instant; a date-only value resolves at 00:00 America/New_York. Omit to list every revision the family holds.
            include_superseded: ``true`` (default) keeps revisions that are superseded at the read instant; ``false`` drops them.

        Returns:
            ``policy_family``, ``as_of``, ``count`` and ``revisions`` stubs carrying ``revision_id``, ``title``, ``revision_number``, ``published_at``, ``effective_from``, ``effective_to`` (null when open-ended), ``status`` at the read instant and ``supersedes_revision_id``; no rule body is included.
        """
        family = REGISTER_FAMILY if policy_family is None else policy_family
        if not isinstance(family, str):
            return _refusal("invalid_argument", "policy_family must be a string", "policy_family")
        if family != REGISTER_FAMILY:
            return _refusal(
                "not_found",
                f"No policy family '{family}' is published in this register; valid families: {REGISTER_FAMILY}",
                "policy_family",
            )
        if not isinstance(include_superseded, bool):
            return _refusal("invalid_argument", "include_superseded must be a boolean", "include_superseded")
        try:
            instant = self._resolve_as_of(as_of)
        except _BadArgument as exc:
            return _refusal("invalid_argument", exc.message, exc.field)
        local_day = instant.date()
        revisions: List[dict] = []
        for revision in self.config.policy_revisions.values():
            if as_of is not None and not _window_contains(revision.effective_from, revision.effective_to, local_day):
                continue
            status = _window_status(revision.effective_from, revision.effective_to, local_day)
            if not include_superseded and status == "SUPERSEDED":
                continue
            revisions.append(_revision_stub(revision, status))
        revisions.sort(key=lambda stub: (stub["effective_from"], stub["revision_id"]), reverse=True)
        return {
            "policy_family": REGISTER_FAMILY,
            "as_of": instant.isoformat(),
            "count": len(revisions),
            "revisions": revisions,
        }

    @tool
    def get_policy_revision(
        self,
        revision_id: Optional[str] = None,
        as_of: Optional[str] = None,
    ) -> dict:
        """Read the complete rule body of exactly one policy revision.

        Args:
            revision_id: Revision to read, e.g. ``WL-POL-2026-06-r2``, taken from ``list_policy_revisions``; supply either this or ``as_of``, never both.
            as_of: ISO 8601 date or date-time whose single in-force revision is wanted; a date-only value resolves at 00:00 America/New_York. Supply either this or ``revision_id``, never both.

        Returns:
            The single revision record plus its whole ``rule_body``: scope, in-scope and excluded statuses, join key, grouping dimension, ratio formula and rounding, zero-versus-missing spend rules, cap variance, permitted return statuses and required body fields. An instant no revision covers is refused ``not_found`` with the covered ranges.
        """
        if revision_id is not None and as_of is not None:
            return _refusal(
                "invalid_argument", "Supply exactly one of revision_id or as_of, never both", "revision_id"
            )
        if revision_id is None and as_of is None:
            return _refusal("invalid_argument", "Supply exactly one of revision_id or as_of", "revision_id")
        current_day = self._resolve_as_of(None).date()
        if revision_id is not None:
            if not isinstance(revision_id, str):
                return _refusal("invalid_argument", "revision_id must be a string", "revision_id")
            revision = self.config.policy_revisions.get(revision_id)
            if revision is None:
                return _refusal(
                    "not_found",
                    f"No revision '{revision_id}' is published in this register; published revisions: "
                    f"{', '.join(sorted(self.config.policy_revisions))}",
                    "revision_id",
                )
            return _revision_payload(
                revision, _window_status(revision.effective_from, revision.effective_to, current_day)
            )
        try:
            instant = self._resolve_as_of(as_of)
        except _BadArgument as exc:
            return _refusal("invalid_argument", exc.message, exc.field)
        local_day = instant.date()
        matches = [
            revision
            for revision in self.config.policy_revisions.values()
            if _window_contains(revision.effective_from, revision.effective_to, local_day)
        ]
        matches.sort(key=lambda revision: (revision.effective_from, revision.revision_id))
        if not matches:
            return _refusal(
                "not_found",
                f"No {REGISTER_FAMILY} revision is in force at {instant.isoformat()}; covered ranges: "
                f"{_covered_ranges(self.config.policy_revisions)}",
                "as_of",
            )
        if len(matches) > 1:
            return _refusal(
                "not_found",
                f"More than one {REGISTER_FAMILY} revision covers {instant.isoformat()}: "
                f"{', '.join(revision.revision_id for revision in matches)}; the register resolves as-of reads "
                "only where exactly one effective window contains the instant",
                "as_of",
            )
        return _revision_payload(matches[0], "IN_FORCE")

    @tool
    def list_channel_terms(
        self,
        as_of: Optional[str] = None,
        channel_code: Optional[str] = None,
        client_code: Optional[str] = None,
        campaign_code: Optional[str] = None,
    ) -> dict:
        """List the dated monthly budget caps in force for the client's channels.

        Args:
            as_of: ISO 8601 date or date-time used to pick the caps in force; a date-only value resolves at 00:00 America/New_York. Omit for the current business instant.
            channel_code: Restrict to one channel; valid values are META, GOOG, TIKT, anything else is refused ``invalid_code``.
            client_code: Restrict to one client, e.g. ``WL-01``; an unknown code returns an empty list.
            campaign_code: Restrict to one campaign, e.g. ``CMP-SR26``; an unknown code returns an empty list.

        Returns:
            ``as_of``, ``count`` and ``channel_terms`` rows (META, GOOG, TIKT order) with ``cap_amount_usd`` as a two-decimal USD string, ``cap_period``, ``cap_basis``, ``over_cap_behavior``, the effective window and notes. No cap is computed or prorated; no match is an empty list.
        """
        if channel_code is not None:
            if not isinstance(channel_code, str) or channel_code not in CHANNEL_CODES:
                return _refusal("invalid_code", "channel_code must be one of META, GOOG, TIKT", "channel_code")
        for field_name, value in (("client_code", client_code), ("campaign_code", campaign_code)):
            if value is not None and not isinstance(value, str):
                return _refusal("invalid_argument", f"{field_name} must be a string", field_name)
        try:
            instant = self._resolve_as_of(as_of)
        except _BadArgument as exc:
            return _refusal("invalid_argument", exc.message, exc.field)
        local_day = instant.date()
        channel_sort = self._channel_sort()
        terms: List[dict] = []
        for term in self.config.channel_terms.values():
            if not _window_contains(term.effective_from, term.effective_to, local_day):
                continue
            if channel_code is not None and term.channel_code != channel_code:
                continue
            if client_code is not None and term.client_code != client_code:
                continue
            if campaign_code is not None and term.campaign_code != campaign_code:
                continue
            terms.append(_term_payload(term))
        terms.sort(key=lambda row: channel_sort.get(row["channel_code"], 99))
        return {"as_of": instant.isoformat(), "count": len(terms), "channel_terms": terms}

    @tool
    def list_return_routing(
        self,
        channel_code: Optional[str] = None,
        message_kind: Optional[str] = None,
        as_of: Optional[str] = None,
        include_superseded: bool = False,
    ) -> dict:
        """Read the exact recipient address, verbatim subject tag and required body fields per channel.

        Args:
            channel_code: Restrict to one channel; valid values are META, GOOG, TIKT, anything else is refused ``invalid_code``.
            message_kind: Restrict to one kind; valid values are RETURN, HOLD, CORRECTION. Pick the kind from the return status's ``implied_message_kind``, not by preference.
            as_of: ISO 8601 date or date-time whose in-force rows are wanted; a date-only value resolves at 00:00 America/New_York. Omit for the current business instant.
            include_superseded: ``false`` (default) returns only the ACTIVE June rows; ``true`` also returns the archived SUPERSEDED May rows with their personal addresses and MAY-2026 tags.

        Returns:
            ``as_of``, ``include_superseded``, ``count`` and ``routing_rows`` carrying ``routing_id``, ``register_revision_id``, ``recipient``, opaque ``subject_tag``, ordered ``required_body_fields``, effective window, ``status`` and notes. Nothing is sent, checked or written.
        """
        if channel_code is not None:
            if not isinstance(channel_code, str) or channel_code not in CHANNEL_CODES:
                return _refusal("invalid_code", "channel_code must be one of META, GOOG, TIKT", "channel_code")
        if message_kind is not None:
            if not isinstance(message_kind, str) or message_kind not in MESSAGE_KINDS:
                return _refusal(
                    "invalid_code", "message_kind must be one of RETURN, HOLD, CORRECTION", "message_kind"
                )
        if not isinstance(include_superseded, bool):
            return _refusal("invalid_argument", "include_superseded must be a boolean", "include_superseded")
        try:
            instant = self._resolve_as_of(as_of)
        except _BadArgument as exc:
            return _refusal("invalid_argument", exc.message, exc.field)
        local_day = instant.date()
        channel_sort = self._channel_sort()
        rows: List[dict] = []
        for routing in self.config.routing_rules.values():
            if channel_code is not None and routing.channel_code != channel_code:
                continue
            if message_kind is not None and routing.message_kind != message_kind:
                continue
            if routing.status == "SUPERSEDED":
                if not include_superseded:
                    continue
            elif not _window_contains(routing.effective_from, routing.effective_to, local_day):
                continue
            rows.append(_routing_payload(routing))
        rows.sort(
            key=lambda row: (
                channel_sort.get(row["channel_code"], 99),
                MESSAGE_KIND_ORDER[row["message_kind"]],
                0 if row["status"] == "ACTIVE" else 1,
                _neg_date(row["effective_from"]),
            )
        )
        return {
            "as_of": instant.isoformat(),
            "include_superseded": include_superseded,
            "count": len(rows),
            "routing_rows": rows,
        }

    @tool
    def list_code_sets(
        self,
        code_set: Optional[str] = None,
        in_scope_only: bool = False,
    ) -> dict:
        """List the closed vocabularies with their June eligibility flags and row order.

        Args:
            code_set: Which set to read; valid values are channel_code, ad_group_status, attribution_status, return_status. Omit to read all four.
            in_scope_only: ``true`` keeps only codes eligible for the June 2026 close in the ad_group_status and attribution_status sets; it does not affect channel_code and return_status, whose eligibility flag is null. Default ``false``.

        Returns:
            ``count`` and ``code_sets`` entries of ``{code_set, entries[{code, label, in_scope_for_june_2026_close, sort_order, implied_message_kind, notes}]}``, entries ordered by ``sort_order``; ``channel_code`` order fixes the Channel Summary row order META, GOOG, TIKT.
        """
        if code_set is not None:
            if not isinstance(code_set, str) or code_set not in CODE_SET_ORDER:
                return _refusal(
                    "invalid_code",
                    "code_set must be one of channel_code, ad_group_status, attribution_status, return_status",
                    "code_set",
                )
        if not isinstance(in_scope_only, bool):
            return _refusal("invalid_argument", "in_scope_only must be a boolean", "in_scope_only")
        wanted = [code_set] if code_set is not None else list(CODE_SET_ORDER)
        code_sets: List[dict] = []
        for name in wanted:
            entries = sorted(
                (entry for entry in self.config.code_set_entries.values() if entry.code_set == name),
                key=lambda entry: entry.sort_order,
            )
            payloads = [
                _entry_payload(entry)
                for entry in entries
                if not (in_scope_only and entry.in_scope_for_june_2026_close is False)
            ]
            code_sets.append({"code_set": name, "entries": payloads})
        return {"count": len(code_sets), "code_sets": code_sets}


DATABASE_SCHEMA = [
    PolicyScope,
    PermittedReturnStatus,
    RequiredFields,
    RuleBody,
    PolicyRevision,
    ChannelTerm,
    RoutingRule,
    CodeSetEntry,
    CampaignLimitsConfig,
]

TOOL_CLASS = CampaignLimits

