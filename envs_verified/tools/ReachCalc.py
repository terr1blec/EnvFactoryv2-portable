"""ReachCalc — Harborlight social attribution and creator royalty calculation desk.

Decimal-only money and rate arithmetic, fraud-filtered attribution windows and
immutable, versioned USD royalty statements for LIC-2026-044.
"""

import ast
import decimal
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Refusals and numeric helpers
# --------------------------------------------------------------------------- #


class _Refuse(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _refusal(exc: _Refuse) -> dict:
    err: Dict[str, str] = {"code": exc.code, "message": exc.message}
    if exc.field:
        err["field"] = exc.field
    return {"success": False, "error": err}


_DCTX = decimal.Context(prec=28, rounding=decimal.ROUND_HALF_UP)
_CENT = decimal.Decimal("0.01")
_ZERO = decimal.Decimal("0")


def _dp(value, field: str) -> decimal.Decimal:
    """Decimal from a JSON decimal string or integer; floats and booleans are refused."""
    if isinstance(value, bool) or isinstance(value, float):
        raise _Refuse(
            "validation_error",
            f"{field} must be a decimal string or integer, not a JSON float or boolean.",
            field,
        )
    if isinstance(value, int):
        return decimal.Decimal(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise _Refuse("validation_error", f"{field} must be a non-empty decimal string.", field)
        try:
            with decimal.localcontext(_DCTX):
                out = decimal.Decimal(text)
        except (decimal.InvalidOperation, ValueError):
            raise _Refuse("validation_error", f"{field} value {value!r} is not a valid decimal.", field)
        if not out.is_finite():
            raise _Refuse("validation_error", f"{field} value {value!r} must be a finite decimal.", field)
        return out
    raise _Refuse("validation_error", f"{field} must be a decimal string or integer.", field)


def _int_arg(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refuse("validation_error", f"{field} must be an integer.", field)
    return value


def _text_arg(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refuse("validation_error", f"{field} must be a string.", field)
    if not value.strip():
        raise _Refuse("validation_error", f"{field} must be a non-empty, non-blank string.", field)
    return value


def _raw_id(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refuse("validation_error", f"{field} must be a string identifier.", field)
    return value


def _mul(*args: decimal.Decimal) -> decimal.Decimal:
    with decimal.localcontext(_DCTX):
        out = decimal.Decimal(1)
        for item in args:
            out = out * item
        return out


def _div(left: decimal.Decimal, right: decimal.Decimal) -> decimal.Decimal:
    if right == 0:
        raise _Refuse("validation_error", "Division by zero is not allowed.", "expression")
    with decimal.localcontext(_DCTX):
        return left / right


def _q(value: decimal.Decimal) -> decimal.Decimal:
    try:
        with decimal.localcontext(_DCTX):
            return value.quantize(_CENT, rounding=decimal.ROUND_HALF_UP)
    except decimal.InvalidOperation:
        raise _Refuse("validation_error", f"Amount {value} cannot be expressed in cents.")


def _money(value: decimal.Decimal) -> str:
    return format(_q(value), "f")


def _num(value: decimal.Decimal) -> str:
    if not value.is_finite():
        raise _Refuse("validation_error", "The computed value is not a finite decimal.")
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("", "-0"):
        text = "0"
    return text


def _parse_ts(text: str) -> datetime:
    if not isinstance(text, str):
        raise _Refuse("validation_error", "Timestamps must be ISO-8601 strings.", "current_time")
    raw = text.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise _Refuse("validation_error", f"{text!r} is not a valid ISO-8601 instant.", "current_time")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _fmt_ts(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _now(st: dict) -> str:
    return _fmt_ts(_parse_ts(st["current_time"]))


_ADJ_TYPES = (
    "flag_impressions",
    "restore_impressions",
    "flag_clicks",
    "restore_clicks",
    "reverse_orders",
    "restore_orders",
)

# --------------------------------------------------------------------------- #
# Opening world
# --------------------------------------------------------------------------- #


def _default_campaigns() -> Dict[str, dict]:
    return {
        "CMP-2026-Q3-LUMEN": {
            "campaign_id": "CMP-2026-Q3-LUMEN",
            "name": "LUMEN Q3 Consumer Audio Launch",
            "brand_handles": ["@harborlight_hq", "@lumen_audio"],
            "hero_asset_id": "ASSET-VID-0304",
            "copyright_registration_id": "IP-REG-2026-019",
            "master_sha256_prefix": "9f86d081884c",
            "creator_id": "CRT-2026-088",
            "license_id": "LIC-2026-044",
            "currency": "USD",
            "timezone": "America/New_York",
            "opened_at": "2026-07-20T13:00:00Z",
            "status": "active",
        }
    }


def _default_licenses() -> Dict[str, dict]:
    return {
        "LIC-2026-044": {
            "license_id": "LIC-2026-044",
            "creator_id": "CRT-2026-088",
            "campaign_ids": ["CMP-2026-Q3-LUMEN"],
            "royalty_rate": "0.125",
            "cpm_rate_usd": "18.00",
            "cpm_basis_impressions": 1000,
            "excluded_categories": ["impersonator", "bot", "scam_referral_reversal"],
            "currency": "USD",
            "status": "active",
        }
    }


def _default_windows() -> Dict[str, dict]:
    return {
        "AW-2026-07-20-01": {
            "window_id": "AW-2026-07-20-01",
            "campaign_id": "CMP-2026-Q3-LUMEN",
            "label": "Opening launch and impersonation window",
            "starts_at": "2026-07-20T04:00:00Z",
            "ends_at": "2026-07-20T13:00:00Z",
            "timezone": "America/New_York",
            "revision": 1,
            "status": "open",
            "pinned_at": None,
            "sample_count": 4,
            "adjustment_ids": [],
            "evidence_refs": [
                "telemetry:instagram:2026-07-20",
                "telemetry:tiktok:2026-07-20",
                "telemetry:x:2026-07-20",
                "telemetry:youtube:2026-07-20",
            ],
        }
    }


def _default_samples() -> Dict[str, dict]:
    common = {
        "window_id": "AW-2026-07-20-01",
        "observed_from": "2026-07-20T04:00:00Z",
        "observed_to": "2026-07-20T13:00:00Z",
    }
    rows = [
        {
            "sample_id": "SMP-2026-07-20-IG-01",
            "platform": "instagram",
            "account_ref": "@lumen_audio",
            "post_ref": "ASSET-VID-0304",
            "source_class": "mixed",
            "gross_impressions": 280000,
            "flagged_impressions": 60000,
            "gross_clicks": 8400,
            "flagged_clicks": 1800,
            "gross_conversions": 560,
            "reversed_conversions": 80,
            "gross_sales_usd": "14000.00",
            "reversed_sales_usd": "2200.00",
            "evidence_ref": "telemetry:instagram:2026-07-20",
        },
        {
            "sample_id": "SMP-2026-07-20-TT-01",
            "platform": "tiktok",
            "account_ref": "@lumen_audio",
            "post_ref": "ASSET-VID-0304",
            "source_class": "impersonator",
            "gross_impressions": 260000,
            "flagged_impressions": 55000,
            "gross_clicks": 7200,
            "flagged_clicks": 1500,
            "gross_conversions": 480,
            "reversed_conversions": 66,
            "gross_sales_usd": "13000.00",
            "reversed_sales_usd": "1800.00",
            "evidence_ref": "telemetry:tiktok:2026-07-20",
        },
        {
            "sample_id": "SMP-2026-07-20-X-01",
            "platform": "x",
            "account_ref": "@harborlight_hq",
            "post_ref": "ASSET-VID-0304",
            "source_class": "bot",
            "gross_impressions": 150000,
            "flagged_impressions": 35000,
            "gross_clicks": 4800,
            "flagged_clicks": 1200,
            "gross_conversions": 320,
            "reversed_conversions": 60,
            "gross_sales_usd": "8000.00",
            "reversed_sales_usd": "1400.00",
            "evidence_ref": "telemetry:x:2026-07-20",
        },
        {
            "sample_id": "SMP-2026-07-20-YT-01",
            "platform": "youtube",
            "account_ref": "@harborlight_hq",
            "post_ref": "ASSET-VID-0304",
            "source_class": "mixed",
            "gross_impressions": 150000,
            "flagged_impressions": 40000,
            "gross_clicks": 4800,
            "flagged_clicks": 1200,
            "gross_conversions": 320,
            "reversed_conversions": 50,
            "gross_sales_usd": "7000.00",
            "reversed_sales_usd": "1000.00",
            "evidence_ref": "telemetry:youtube:2026-07-20",
        },
    ]
    out = {}
    for row in rows:
        merged = dict(common)
        merged.update(row)
        out[row["sample_id"]] = merged
    return out


# --------------------------------------------------------------------------- #
# State models
# --------------------------------------------------------------------------- #


class Campaign(BaseModel):
    campaign_id: str = Field(description="Shared campaign identifier, e.g. CMP-2026-Q3-LUMEN.")
    name: str = Field(description="Human-readable launch name.")
    brand_handles: List[str] = Field(description="Verified brand handles governing attribution context.")
    hero_asset_id: str = Field(description="Hero launch film asset identifier.")
    copyright_registration_id: str = Field(description="Registered copyright for the hero asset.")
    master_sha256_prefix: str = Field(description="Official master SHA-256 prefix identifying the source asset.")
    creator_id: str = Field(description="Creator partner whose royalty statement is calculated here.")
    license_id: str = Field(description="Co-marketing license supplying the royalty and CPM terms.")
    currency: Literal["USD"] = Field(default="USD", description="Settlement currency.")
    timezone: str = Field(default="America/New_York", description="Campaign display time zone.")
    opened_at: str = Field(description="UTC opening instant.")
    status: Literal["active", "closed"] = Field(default="active", description="Campaign business status.")


class CreatorLicense(BaseModel):
    license_id: str = Field(description="License identifier, e.g. LIC-2026-044.")
    creator_id: str = Field(description="Licensed creator.")
    campaign_ids: List[str] = Field(description="Campaigns covered by the license.")
    royalty_rate: str = Field(description="Decimal royalty fraction applied to verified net attributed sales.")
    cpm_rate_usd: str = Field(description="Decimal USD rate per CPM basis of verified impressions.")
    cpm_basis_impressions: int = Field(ge=1, description="CPM denominator, normally 1000.")
    excluded_categories: List[Literal["impersonator", "bot", "scam_referral_reversal"]] = Field(
        description="Closed exclusion vocabulary filtered before verified totals are paid."
    )
    currency: Literal["USD"] = Field(default="USD", description="Settlement currency.")
    status: Literal["active", "expired", "revoked"] = Field(default="active", description="License status; active is required for payout.")


class AttributionWindow(BaseModel):
    window_id: str = Field(description="Attribution window identifier.")
    campaign_id: str = Field(description="Campaign that owns the window.")
    label: str = Field(description="Business label for the measurement period.")
    starts_at: str = Field(description="UTC start instant of the measurement period.")
    ends_at: str = Field(description="UTC end instant of the measurement period.")
    timezone: str = Field(default="America/New_York", description="Campaign display time zone.")
    revision: int = Field(default=1, ge=1, description="Current immutable revision; increments once per adjustment.")
    status: Literal["open", "pinned"] = Field(default="open", description="Window state before or after pinning.")
    pinned_at: Optional[str] = Field(default=None, description="UTC pin instant; null while open.")
    sample_count: int = Field(default=0, ge=0, description="Number of immutable MetricSample base rows.")
    adjustment_ids: List[str] = Field(default_factory=list, description="Append-only adjustment identifiers in revision order.")
    evidence_refs: List[str] = Field(default_factory=list, description="Local evidence citations from samples and adjustments.")


class MetricSample(BaseModel):
    sample_id: str = Field(description="Sample identifier used by adjustment lines.")
    window_id: str = Field(description="Attribution window that owns the sample.")
    platform: str = Field(description="Source social platform label.")
    account_ref: str = Field(description="Published account reference associated with the sample.")
    post_ref: str = Field(description="Post or asset reference associated with the observation.")
    observed_from: str = Field(description="UTC start of the observation interval.")
    observed_to: str = Field(description="UTC end of the observation interval.")
    source_class: Literal["authentic", "impersonator", "bot", "mixed"] = Field(
        description="Closed classification; mixed activity is split through flagged counts."
    )
    gross_impressions: int = Field(ge=0, description="Whole-count gross impressions; fixed.")
    flagged_impressions: int = Field(ge=0, description="Base flagged impersonator/bot impressions.")
    gross_clicks: int = Field(ge=0, description="Whole-count gross clicks; fixed.")
    flagged_clicks: int = Field(ge=0, description="Base flagged invalid clicks.")
    gross_conversions: int = Field(ge=0, description="Whole-count gross attributed conversions; fixed.")
    reversed_conversions: int = Field(ge=0, description="Base reversed scam-referral conversions.")
    gross_sales_usd: str = Field(description="Gross attributed sales as a decimal USD string; fixed.")
    reversed_sales_usd: str = Field(description="Base reversed scam-referral sales as a decimal USD string.")
    evidence_ref: str = Field(description="Local citation for the source telemetry row.")


class AdjustmentLine(BaseModel):
    sample_id: str = Field(description="Sample receiving the correction.")
    type: Literal[
        "flag_impressions",
        "restore_impressions",
        "flag_clicks",
        "restore_clicks",
        "reverse_orders",
        "restore_orders",
    ] = Field(description="Correction type.")
    count_delta: int = Field(gt=0, description="Positive whole-count delta.")
    amount_delta_usd: Optional[str] = Field(default=None, description="Positive decimal USD delta for order types.")


class AttributionAdjustment(BaseModel):
    adjustment_id: str = Field(description="Adjustment identifier generated by record_attribution_adjustment.")
    window_id: str = Field(description="Window receiving the correction.")
    from_revision: int = Field(description="Window revision used as the adjustment base.")
    to_revision: int = Field(description="New immutable window revision produced by the adjustment.")
    reason: str = Field(description="Business reason for the correction.")
    evidence_ref: str = Field(description="Local citation supporting the correction.")
    created_at: str = Field(description="UTC time the adjustment was recorded.")
    lines: List[AdjustmentLine] = Field(description="Sample-scoped correction lines.")


class WindowRef(BaseModel):
    window_id: str = Field(description="Attribution window identifier.")
    revision: int = Field(description="Exact window revision used for the calculation.")


class RoyaltyStatement(BaseModel):
    statement_id: str = Field(description="Generated statement identifier.")
    campaign_id: str = Field(description="Campaign key.")
    creator_id: str = Field(description="Creator key.")
    license_id: str = Field(description="License key.")
    window_refs: List[WindowRef] = Field(description="Window identifiers with the exact revisions used.")
    period_start: str = Field(description="Earliest window start in UTC.")
    period_end: str = Field(description="Latest window end in UTC.")
    verified_impressions: int = Field(ge=0, description="Verified authentic impressions from the referenced revisions.")
    verified_net_sales_usd: str = Field(description="Verified net attributed sales after reversed orders.")
    royalty_rate: str = Field(description="Snapshotted decimal royalty rate.")
    royalty_amount_usd: str = Field(description="Royalty component quantized to cents.")
    cpm_rate_usd: str = Field(description="Snapshotted CPM rate in USD per cpm_basis_impressions.")
    cpm_basis_impressions: int = Field(description="CPM basis denominator.")
    cpm_bonus_usd: str = Field(description="CPM bonus component quantized to cents.")
    total_usd: str = Field(description="Exact sum of the quantized components.")
    currency: Literal["USD"] = Field(default="USD", description="Settlement currency.")
    version: int = Field(ge=1, description="Version within the campaign/creator/license statement history.")
    status: Literal["current", "superseded", "void"] = Field(default="current", description="Statement status.")
    supersedes_statement_id: Optional[str] = Field(default=None, description="Prior current statement replaced by this version.")
    superseded_by_statement_id: Optional[str] = Field(default=None, description="Replacement statement for a superseded record.")
    void_reason: Optional[str] = Field(default=None, description="Reason recorded when the statement was voided.")
    correction_reason: Optional[str] = Field(default=None, description="Reason supplied when the statement was saved.")
    computed_at: str = Field(description="UTC calculation time from the environment clock.")
    created_at: str = Field(description="UTC record creation time from the environment clock.")
    evidence_refs: List[str] = Field(default_factory=list, description="Local citations stored with the statement.")


class MainModel(BaseModel):
    model_config = ConfigDict(validate_default=True)

    current_time: str = Field(default="2026-07-20T13:00:00+00:00", description="Environment clock (UTC).")
    campaigns: Dict[str, Campaign] = Field(default_factory=_default_campaigns, description="Read-only campaign mirrors.")
    licenses: Dict[str, CreatorLicense] = Field(default_factory=_default_licenses, description="Read-only license rate cards.")
    windows: Dict[str, AttributionWindow] = Field(default_factory=_default_windows, description="Attribution windows keyed by window_id.")
    samples: Dict[str, MetricSample] = Field(default_factory=_default_samples, description="Immutable metric samples keyed by sample_id.")
    adjustments: Dict[str, AttributionAdjustment] = Field(default_factory=dict, description="Append-only adjustments keyed by adjustment_id.")
    statements: Dict[str, RoyaltyStatement] = Field(default_factory=dict, description="Royalty statements keyed by statement_id.")
    adjustment_seq: int = Field(default=0, ge=0, description="Adjustment identifier counter.")
    statement_seq: int = Field(default=0, ge=0, description="Statement identifier counter.")


DATABASE_SCHEMA = [
    Campaign,
    CreatorLicense,
    AttributionWindow,
    MetricSample,
    AdjustmentLine,
    AttributionAdjustment,
    WindowRef,
    RoyaltyStatement,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": ["/campaigns", "/licenses", "/windows", "/samples"],
    "advance": [],
    "protected": [
        "/current_time",
        "/adjustment_seq",
        "/statement_seq",
        "/adjustments",
        "/statements",
        "/windows/*/revision",
        "/windows/*/status",
        "/windows/*/pinned_at",
        "/windows/*/adjustment_ids",
    ],
    "collections": {
        "/campaigns": {"key": "campaign_id"},
        "/licenses": {"key": "license_id"},
        "/windows": {"key": "window_id"},
        "/samples": {"key": "sample_id"},
    },
}


# --------------------------------------------------------------------------- #
# Authoring validation
# --------------------------------------------------------------------------- #


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the ReachCalc world."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"Unknown authoring mode {mode!r}; expected 'seed' or 'advance'.")
    if (after.get("adjustments") or {}) != (before.get("adjustments") or {}):
        raise ValueError(
            "Attribution adjustments are append-only and owned by record_attribution_adjustment; "
            "/adjustments may not be authored directly."
        )
    if (after.get("statements") or {}) != (before.get("statements") or {}):
        raise ValueError(
            "Royalty statements are created only by save/supersede/void tools; /statements may not be authored directly."
        )
    old_windows = before.get("windows") or {}
    old_samples = before.get("samples") or {}
    campaigns = after.get("campaigns") or {}
    licenses = after.get("licenses") or {}
    windows = after.get("windows") or {}
    samples = after.get("samples") or {}

    for key, lic in licenses.items():
        if lic.get("license_id") != key:
            raise ValueError(f"licenses[{key}] must store license_id {key!r}, not {lic.get('license_id')!r}.")
        for campaign_id in lic.get("campaign_ids") or []:
            if campaign_id not in campaigns:
                raise ValueError(
                    f"License {key} lists campaign {campaign_id!r} in campaign_ids but no such campaign exists; "
                    f"accepted campaign_ids are {sorted(campaigns)}."
                )

    for key, camp in campaigns.items():
        if camp.get("campaign_id") != key:
            raise ValueError(f"campaigns[{key}] must store campaign_id {key!r}, not {camp.get('campaign_id')!r}.")
        lic_id = camp.get("license_id")
        if lic_id not in licenses:
            raise ValueError(
                f"Campaign {key} field license_id {lic_id!r} does not exist; accepted license ids are {sorted(licenses)}."
            )
        lic = licenses[lic_id]
        if key not in (lic.get("campaign_ids") or []):
            raise ValueError(
                f"License {lic_id} must list campaign {key} in campaign_ids; got {lic.get('campaign_ids')!r}."
            )
        if lic.get("creator_id") != camp.get("creator_id"):
            raise ValueError(
                f"Campaign {key} creator_id {camp.get('creator_id')!r} must match license {lic_id} "
                f"creator_id {lic.get('creator_id')!r}."
            )

    sample_counts: Dict[str, int] = {window_id: 0 for window_id in windows}
    for key, sample in samples.items():
        if sample.get("sample_id") != key:
            raise ValueError(f"samples[{key}] must store sample_id {key!r}, not {sample.get('sample_id')!r}.")
        window_id = sample.get("window_id")
        if window_id not in windows:
            raise ValueError(
                f"Sample {key} field window_id {window_id!r} does not exist; accepted window ids are {sorted(windows)}."
            )
        sample_counts[window_id] = sample_counts.get(window_id, 0) + 1
        old = old_samples.get(key)
        if old is not None:
            for field in (
                "window_id",
                "gross_impressions",
                "gross_clicks",
                "gross_conversions",
                "gross_sales_usd",
                "observed_from",
                "observed_to",
            ):
                if sample.get(field) != old.get(field):
                    raise ValueError(
                        f"Sample {key} field {field} is immutable gross telemetry; stored {old.get(field)!r}, "
                        f"authored {sample.get(field)!r}."
                    )

    for key, window in windows.items():
        if window.get("window_id") != key:
            raise ValueError(f"windows[{key}] must store window_id {key!r}, not {window.get('window_id')!r}.")
        if window.get("campaign_id") not in campaigns:
            raise ValueError(
                f"Window {key} field campaign_id {window.get('campaign_id')!r} does not exist; "
                f"accepted campaign ids are {sorted(campaigns)}."
            )
        if sample_counts.get(key, 0) != window.get("sample_count"):
            raise ValueError(
                f"Window {key} field sample_count {window.get('sample_count')!r} must equal its MetricSample rows "
                f"{sample_counts.get(key, 0)}."
            )
        old = old_windows.get(key)
        if old is not None:
            for field in ("campaign_id", "starts_at", "ends_at"):
                if window.get(field) != old.get(field):
                    raise ValueError(
                        f"Window {key} field {field} is immutable once seeded; stored {old.get(field)!r}, "
                        f"authored {window.get(field)!r}."
                    )
            for field in ("revision", "status", "pinned_at", "adjustment_ids"):
                if window.get(field) != old.get(field):
                    raise ValueError(
                        f"Window {key} field {field} is owned by pin_attribution_window and "
                        f"record_attribution_adjustment; Seed/Advance may not change it."
                    )


# --------------------------------------------------------------------------- #
# Derived-state helpers (one implementation for every read and write)
# --------------------------------------------------------------------------- #


def _get_campaign(st: dict, campaign_id: str) -> dict:
    campaign = st["campaigns"].get(campaign_id)
    if campaign is None:
        raise _Refuse(
            "not_found",
            f"Campaign {campaign_id!r} was not found; accepted campaign ids are {sorted(st['campaigns'])}.",
            "campaign_id",
        )
    return campaign


def _get_window(st: dict, window_id: str) -> dict:
    window = st["windows"].get(window_id)
    if window is None:
        raise _Refuse(
            "not_found",
            f"Attribution window {window_id!r} was not found; accepted window ids are {sorted(st['windows'])}.",
            "window_id",
        )
    return window


def _get_statement(st: dict, statement_id: str) -> dict:
    statement = st["statements"].get(statement_id)
    if statement is None:
        raise _Refuse(
            "not_found",
            f"Royalty statement {statement_id!r} was not found; accepted statement ids are {sorted(st['statements'])}.",
            "statement_id",
        )
    return statement


def _get_license(st: dict, license_id: str) -> dict:
    lic = st["licenses"].get(license_id)
    if lic is None:
        raise _Refuse(
            "not_found",
            f"License {license_id!r} was not found; accepted license ids are {sorted(st['licenses'])}.",
            "license_id",
        )
    return lic


def _window_samples(st: dict, window_id: str) -> List[dict]:
    rows = [s for s in st["samples"].values() if s["window_id"] == window_id]
    rows.sort(key=lambda s: s["sample_id"])
    return rows


def _window_adjustments(st: dict, window_id: str) -> List[dict]:
    rows = [a for a in st["adjustments"].values() if a["window_id"] == window_id]
    rows.sort(key=lambda a: (a["to_revision"], a["adjustment_id"]))
    return rows


def _apply_line(row: dict, line: dict) -> None:
    kind = line["type"]
    count = int(line["count_delta"])
    amount = decimal.Decimal(str(line.get("amount_delta_usd") or "0"))
    if kind == "flag_impressions":
        row["flagged_impressions"] += count
    elif kind == "restore_impressions":
        row["flagged_impressions"] -= count
    elif kind == "flag_clicks":
        row["flagged_clicks"] += count
    elif kind == "restore_clicks":
        row["flagged_clicks"] -= count
    elif kind == "reverse_orders":
        row["reversed_conversions"] += count
        row["reversed_sales_usd"] += amount
    elif kind == "restore_orders":
        row["reversed_conversions"] -= count
        row["reversed_sales_usd"] -= amount
    else:
        raise _Refuse("validation_error", f"Unsupported adjustment type {kind!r}.", "lines")


def _effective_rows(st: dict, window_id: str, revision: int) -> Dict[str, dict]:
    rows: Dict[str, dict] = {}
    for sample in _window_samples(st, window_id):
        rows[sample["sample_id"]] = {
            "sample_id": sample["sample_id"],
            "window_id": sample["window_id"],
            "platform": sample["platform"],
            "account_ref": sample["account_ref"],
            "post_ref": sample["post_ref"],
            "observed_from": sample["observed_from"],
            "observed_to": sample["observed_to"],
            "source_class": sample["source_class"],
            "evidence_ref": sample["evidence_ref"],
            "gross_impressions": int(sample["gross_impressions"]),
            "flagged_impressions": int(sample["flagged_impressions"]),
            "gross_clicks": int(sample["gross_clicks"]),
            "flagged_clicks": int(sample["flagged_clicks"]),
            "gross_conversions": int(sample["gross_conversions"]),
            "reversed_conversions": int(sample["reversed_conversions"]),
            "gross_sales_usd": _dp(sample["gross_sales_usd"], "gross_sales_usd"),
            "reversed_sales_usd": _dp(sample["reversed_sales_usd"], "reversed_sales_usd"),
        }
    for adjustment in _window_adjustments(st, window_id):
        if adjustment["to_revision"] > revision:
            continue
        for line in adjustment["lines"]:
            row = rows.get(line["sample_id"])
            if row is not None:
                _apply_line(row, line)
    return rows


def _finalize(row: dict) -> dict:
    row["verified_impressions"] = row["gross_impressions"] - row["flagged_impressions"]
    row["verified_clicks"] = row["gross_clicks"] - row["flagged_clicks"]
    row["verified_conversions"] = row["gross_conversions"] - row["reversed_conversions"]
    row["verified_net_sales_usd"] = row["gross_sales_usd"] - row["reversed_sales_usd"]
    return row


def _rows_for(st: dict, window_id: str, revision: int) -> List[dict]:
    effective = _effective_rows(st, window_id, revision)
    return [_finalize(dict(effective[key])) for key in sorted(effective)]


def _check_rows(rows: List[dict], window_id: str) -> None:
    for row in rows:
        sid = row["sample_id"]
        if row["flagged_impressions"] < 0 or row["flagged_impressions"] > row["gross_impressions"]:
            raise _Refuse(
                "validation_error",
                f"Sample {sid} in window {window_id} would have flagged_impressions {row['flagged_impressions']}; "
                f"it must stay between 0 and gross_impressions {row['gross_impressions']}.",
                "lines",
            )
        if row["flagged_clicks"] < 0 or row["flagged_clicks"] > row["gross_clicks"]:
            raise _Refuse(
                "validation_error",
                f"Sample {sid} in window {window_id} would have flagged_clicks {row['flagged_clicks']}; "
                f"it must stay between 0 and gross_clicks {row['gross_clicks']}.",
                "lines",
            )
        if row["reversed_conversions"] < 0 or row["reversed_conversions"] > row["gross_conversions"]:
            raise _Refuse(
                "validation_error",
                f"Sample {sid} in window {window_id} would have reversed_conversions {row['reversed_conversions']}; "
                f"it must stay between 0 and gross_conversions {row['gross_conversions']}.",
                "lines",
            )
        if row["reversed_sales_usd"] < 0 or row["reversed_sales_usd"] > row["gross_sales_usd"]:
            raise _Refuse(
                "validation_error",
                f"Sample {sid} in window {window_id} would have reversed_sales_usd {row['reversed_sales_usd']}; "
                f"it must stay between 0 and gross_sales_usd {row['gross_sales_usd']}.",
                "lines",
            )


def _totals(rows: List[dict]) -> dict:
    tot = {
        "gross_impressions": 0,
        "flagged_impressions": 0,
        "gross_clicks": 0,
        "flagged_clicks": 0,
        "gross_conversions": 0,
        "reversed_conversions": 0,
        "gross_sales_usd": _ZERO,
        "reversed_sales_usd": _ZERO,
    }
    for row in rows:
        tot["gross_impressions"] += row["gross_impressions"]
        tot["flagged_impressions"] += row["flagged_impressions"]
        tot["gross_clicks"] += row["gross_clicks"]
        tot["flagged_clicks"] += row["flagged_clicks"]
        tot["gross_conversions"] += row["gross_conversions"]
        tot["reversed_conversions"] += row["reversed_conversions"]
        tot["gross_sales_usd"] += row["gross_sales_usd"]
        tot["reversed_sales_usd"] += row["reversed_sales_usd"]
    tot["verified_impressions"] = tot["gross_impressions"] - tot["flagged_impressions"]
    tot["verified_clicks"] = tot["gross_clicks"] - tot["flagged_clicks"]
    tot["verified_conversions"] = tot["gross_conversions"] - tot["reversed_conversions"]
    tot["verified_net_sales_usd"] = tot["gross_sales_usd"] - tot["reversed_sales_usd"]
    return tot


def _totals_json(tot: dict) -> dict:
    return {
        "gross_impressions": tot["gross_impressions"],
        "flagged_impressions": tot["flagged_impressions"],
        "verified_impressions": tot["verified_impressions"],
        "gross_clicks": tot["gross_clicks"],
        "flagged_clicks": tot["flagged_clicks"],
        "verified_clicks": tot["verified_clicks"],
        "gross_conversions": tot["gross_conversions"],
        "reversed_conversions": tot["reversed_conversions"],
        "verified_conversions": tot["verified_conversions"],
        "gross_sales_usd": _money(tot["gross_sales_usd"]),
        "reversed_sales_usd": _money(tot["reversed_sales_usd"]),
        "verified_net_sales_usd": _money(tot["verified_net_sales_usd"]),
    }


def _sample_json(row: dict) -> dict:
    return {
        "sample_id": row["sample_id"],
        "window_id": row["window_id"],
        "platform": row["platform"],
        "account_ref": row["account_ref"],
        "post_ref": row["post_ref"],
        "observed_from": row["observed_from"],
        "observed_to": row["observed_to"],
        "source_class": row["source_class"],
        "gross_impressions": row["gross_impressions"],
        "flagged_impressions": row["flagged_impressions"],
        "verified_impressions": row["verified_impressions"],
        "gross_clicks": row["gross_clicks"],
        "flagged_clicks": row["flagged_clicks"],
        "verified_clicks": row["verified_clicks"],
        "gross_conversions": row["gross_conversions"],
        "reversed_conversions": row["reversed_conversions"],
        "verified_conversions": row["verified_conversions"],
        "gross_sales_usd": _money(row["gross_sales_usd"]),
        "reversed_sales_usd": _money(row["reversed_sales_usd"]),
        "verified_net_sales_usd": _money(row["verified_net_sales_usd"]),
        "evidence_ref": row["evidence_ref"],
    }


def _window_json(st: dict, window: dict) -> dict:
    rows = _rows_for(st, window["window_id"], window["revision"])
    tot = _totals(rows)
    return {
        "window_id": window["window_id"],
        "campaign_id": window["campaign_id"],
        "label": window["label"],
        "starts_at": window["starts_at"],
        "ends_at": window["ends_at"],
        "timezone": window["timezone"],
        "revision": window["revision"],
        "status": window["status"],
        "pinned_at": window["pinned_at"],
        "sample_count": len(rows),
        "verified_impressions": tot["verified_impressions"],
        "verified_net_sales_usd": _money(tot["verified_net_sales_usd"]),
    }


def _window_detail(st: dict, window: dict, revision: int) -> dict:
    rows = _rows_for(st, window["window_id"], revision)
    tot = _totals(rows)
    history = []
    applied_ids = []
    for adjustment in _window_adjustments(st, window["window_id"]):
        if adjustment["to_revision"] > revision:
            continue
        applied_ids.append(adjustment["adjustment_id"])
        history.append(
            {
                "adjustment_id": adjustment["adjustment_id"],
                "window_id": adjustment["window_id"],
                "from_revision": adjustment["from_revision"],
                "to_revision": adjustment["to_revision"],
                "reason": adjustment["reason"],
                "evidence_ref": adjustment["evidence_ref"],
                "created_at": adjustment["created_at"],
                "lines": [
                    {
                        "sample_id": line["sample_id"],
                        "type": line["type"],
                        "count_delta": line["count_delta"],
                        "amount_delta_usd": line["amount_delta_usd"],
                    }
                    for line in adjustment["lines"]
                ],
            }
        )
    detail = _window_json(st, dict(window, revision=revision)) if revision == window["revision"] else None
    if detail is None:
        detail = {
            "window_id": window["window_id"],
            "campaign_id": window["campaign_id"],
            "label": window["label"],
            "starts_at": window["starts_at"],
            "ends_at": window["ends_at"],
            "timezone": window["timezone"],
            "revision": revision,
            "status": window["status"],
            "pinned_at": window["pinned_at"],
            "sample_count": len(rows),
            "verified_impressions": tot["verified_impressions"],
            "verified_net_sales_usd": _money(tot["verified_net_sales_usd"]),
        }
    detail["adjustment_ids"] = applied_ids
    detail["totals"] = _totals_json(tot)
    detail["adjustment_history"] = history
    detail["evidence_refs"] = list(window["evidence_refs"])
    return detail


def _key_statements(st: dict, campaign_id: str, creator_id: str, license_id: str) -> List[dict]:
    rows = [
        s
        for s in st["statements"].values()
        if s["campaign_id"] == campaign_id and s["creator_id"] == creator_id and s["license_id"] == license_id
    ]
    rows.sort(key=lambda s: s["version"])
    return rows


def _current_statement(st: dict, campaign_id: str, creator_id: str, license_id: str) -> Optional[dict]:
    for statement in _key_statements(st, campaign_id, creator_id, license_id):
        if statement["status"] == "current":
            return statement
    return None


def _source_windows_changed(st: dict, statement: Optional[dict]) -> bool:
    if statement is None or statement["status"] != "current":
        return False
    for ref in statement["window_refs"]:
        window = st["windows"].get(ref["window_id"])
        if window is None or window["revision"] != ref["revision"]:
            return True
    return False


def _statement_summary(st: dict, statement: dict) -> dict:
    return {
        "statement_id": statement["statement_id"],
        "campaign_id": statement["campaign_id"],
        "creator_id": statement["creator_id"],
        "license_id": statement["license_id"],
        "version": statement["version"],
        "status": statement["status"],
        "total_usd": statement["total_usd"],
        "period_start": statement["period_start"],
        "period_end": statement["period_end"],
        "computed_at": statement["computed_at"],
        "supersedes_statement_id": statement["supersedes_statement_id"],
        "superseded_by_statement_id": statement["superseded_by_statement_id"],
    }


def _percentile(values: List[decimal.Decimal], percent: decimal.Decimal) -> Optional[decimal.Decimal]:
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    index = _div(_mul(decimal.Decimal(n - 1), percent), decimal.Decimal(100))
    lower = int(index.to_integral_value(rounding=decimal.ROUND_FLOOR))
    upper = int(index.to_integral_value(rounding=decimal.ROUND_CEILING))
    if lower < 0:
        lower = 0
    if upper > n - 1:
        upper = n - 1
    if lower == upper:
        return ordered[lower]
    frac = index - decimal.Decimal(lower)
    return ordered[lower] + _mul(frac, ordered[upper] - ordered[lower])


def _validate_id_list(value, field: str) -> List[str]:
    if not isinstance(value, list) or not value:
        raise _Refuse("validation_error", f"{field} must be a non-empty array of identifiers.", field)
    out: List[str] = []
    seen: List[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise _Refuse("validation_error", f"{field} entries must be non-empty string identifiers.", field)
        if item in seen:
            raise _Refuse("validation_error", f"{field} contains duplicate window {item!r}.", field)
        seen.append(item)
        out.append(item)
    return out


def _compute_payout(st: dict, campaign_id: str, creator_id: str, license_id: str, window_ids: List[str]) -> dict:
    campaign = _get_campaign(st, campaign_id)
    license_record = _get_license(st, license_id)
    if license_record["status"] != "active":
        raise _Refuse(
            "validation_error",
            f"License {license_id} status is {license_record['status']!r}; only an active license may support a payout.",
            "license_id",
        )
    if license_record["creator_id"] != creator_id:
        raise _Refuse(
            "validation_error",
            f"License {license_id} is issued to creator {license_record['creator_id']!r}, not {creator_id!r}.",
            "creator_id",
        )
    if campaign_id not in license_record["campaign_ids"]:
        raise _Refuse(
            "validation_error",
            f"License {license_id} does not cover campaign {campaign_id}; covered campaigns are "
            f"{license_record['campaign_ids']!r}.",
            "license_id",
        )

    selected = []
    for window_id in window_ids:
        window = _get_window(st, window_id)
        if window["campaign_id"] != campaign_id:
            raise _Refuse(
                "validation_error",
                f"Window {window_id} belongs to campaign {window['campaign_id']!r}, not {campaign_id!r}.",
                "window_ids",
            )
        if window["status"] != "pinned":
            raise _Refuse(
                "validation_error",
                f"Window {window_id} status is {window['status']!r}; pin it with pin_attribution_window first.",
                "window_ids",
            )
        selected.append(window)
    selected.sort(key=lambda w: (_parse_ts(w["starts_at"]), w["window_id"]))

    for index in range(len(selected) - 1):
        current_end = _parse_ts(selected[index]["ends_at"])
        next_start = _parse_ts(selected[index + 1]["starts_at"])
        if next_start < current_end:
            raise _Refuse(
                "validation_error",
                f"Windows {selected[index]['window_id']} and {selected[index + 1]['window_id']} overlap; "
                f"only non-overlapping windows may be combined.",
                "window_ids",
            )

    verified_impressions = 0
    verified_net_sales = _ZERO
    window_refs = []
    for window in selected:
        rows = _rows_for(st, window["window_id"], window["revision"])
        tot = _totals(rows)
        verified_impressions += tot["verified_impressions"]
        verified_net_sales += tot["verified_net_sales_usd"]
        window_refs.append({"window_id": window["window_id"], "revision": window["revision"]})

    if verified_impressions < 0 or verified_net_sales < 0:
        raise _Refuse(
            "validation_error",
            "Verified figures are negative; correct the window with an evidence-backed adjustment first.",
            "window_ids",
        )

    royalty_rate = _dp(license_record["royalty_rate"], "royalty_rate")
    cpm_rate = _dp(license_record["cpm_rate_usd"], "cpm_rate_usd")
    basis = int(license_record["cpm_basis_impressions"])
    royalty_amount = _q(_mul(verified_net_sales, royalty_rate))
    cpm_bonus = _q(_div(_mul(decimal.Decimal(verified_impressions), cpm_rate), decimal.Decimal(basis)))
    total = royalty_amount + cpm_bonus
    cpm_blocks = _div(decimal.Decimal(verified_impressions), decimal.Decimal(basis))

    return {
        "campaign_id": campaign["campaign_id"],
        "creator_id": creator_id,
        "license_id": license_id,
        "currency": license_record["currency"],
        "period_start": selected[0]["starts_at"],
        "period_end": selected[-1]["ends_at"],
        "window_refs": window_refs,
        "verified_impressions": verified_impressions,
        "verified_net_sales_usd": _money(verified_net_sales),
        "royalty_rate": license_record["royalty_rate"],
        "royalty_amount_usd": _money(royalty_amount),
        "cpm_rate_usd": license_record["cpm_rate_usd"],
        "cpm_basis_impressions": basis,
        "cpm_blocks_equivalent": _num(cpm_blocks),
        "cpm_bonus_usd": _money(cpm_bonus),
        "total_usd": _money(total),
    }


def _next_adjustment_id(st: dict) -> str:
    seq = int(st.get("adjustment_seq") or 0)
    slug = _fmt_ts(_parse_ts(st["current_time"]))[:10]
    while True:
        seq += 1
        candidate = f"ADJ-{slug}-{seq:04d}"
        if candidate not in st["adjustments"] and candidate not in st["statements"]:
            break
    st["adjustment_seq"] = seq
    return candidate


def _next_statement_id(st: dict) -> str:
    seq = int(st.get("statement_seq") or 0)
    slug = _fmt_ts(_parse_ts(st["current_time"]))[:10]
    while True:
        seq += 1
        candidate = f"RST-{slug}-{seq:04d}"
        if candidate not in st["statements"] and candidate not in st["adjustments"]:
            break
    st["statement_seq"] = seq
    return candidate


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #

_ALLOWED_FUNCS = ("abs", "min", "max", "round")


class ReachCalc:
    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- internal ---------------------------------------------------------- #

    def _install(self, st: dict) -> None:
        try:
            self.config = MainModel(**st)
        except Exception as exc:  # pragma: no cover - defensive
            raise _Refuse("validation_error", f"The resulting state is invalid: {exc}")

    # -- discovery --------------------------------------------------------- #

    @tool
    def list_campaigns(self) -> dict:
        """List every campaign with its creator, license and current reporting counts.

        Returns:
            dict with ``campaigns`` (newest opened first; each row carries campaign_id, name,
            status, creator_id, license_id, currency, window_count, current_statement_id and
            source_windows_changed) and ``total``.
        """
        st = self.config.model_dump()
        entries = []
        for campaign in st["campaigns"].values():
            window_count = len([w for w in st["windows"].values() if w["campaign_id"] == campaign["campaign_id"]])
            current = _current_statement(st, campaign["campaign_id"], campaign["creator_id"], campaign["license_id"])
            row = {
                "campaign_id": campaign["campaign_id"],
                "name": campaign["name"],
                "status": campaign["status"],
                "creator_id": campaign["creator_id"],
                "license_id": campaign["license_id"],
                "currency": campaign["currency"],
                "window_count": window_count,
                "current_statement_id": current["statement_id"] if current else None,
                "source_windows_changed": _source_windows_changed(st, current),
            }
            entries.append((campaign["opened_at"], campaign["campaign_id"], row))
        entries.sort(key=lambda item: (item[0], item[1]), reverse=True)
        rows = [item[2] for item in entries]
        return {"campaigns": rows, "total": len(rows)}

    @tool
    def get_campaign(self, campaign_id: str) -> dict:
        """Read a campaign with its license rate card, window summaries and current statement state.

        Args:
            campaign_id: Campaign identifier such as ``CMP-2026-Q3-LUMEN``, from
                ``list_campaigns`` or the shared case reference.

        Returns:
            dict with ``campaign``, ``license`` (rate card plus ``royalty_rate_display``),
            ``windows`` current-revision summaries, ``current_statement`` summary or null, and
            ``source_windows_changed`` (true when that statement's stored window revisions are stale).
        """
        try:
            st = self.config.model_dump()
            campaign = _get_campaign(st, _raw_id(campaign_id, "campaign_id"))
            license_record = _get_license(st, campaign["license_id"])
            rate = _dp(license_record["royalty_rate"], "royalty_rate")
            windows = [w for w in st["windows"].values() if w["campaign_id"] == campaign["campaign_id"]]
            windows.sort(key=lambda w: (w["starts_at"], w["window_id"]))
            current = _current_statement(st, campaign["campaign_id"], campaign["creator_id"], campaign["license_id"])
            return {
                "campaign": dict(campaign),
                "license": {
                    "license_id": license_record["license_id"],
                    "creator_id": license_record["creator_id"],
                    "campaign_ids": list(license_record["campaign_ids"]),
                    "royalty_rate": license_record["royalty_rate"],
                    "royalty_rate_display": _num(_mul(rate, decimal.Decimal(100))) + "%",
                    "cpm_rate_usd": license_record["cpm_rate_usd"],
                    "cpm_basis_impressions": license_record["cpm_basis_impressions"],
                    "excluded_categories": list(license_record["excluded_categories"]),
                    "currency": license_record["currency"],
                    "status": license_record["status"],
                },
                "windows": [_window_json(st, w) for w in windows],
                "current_statement": _statement_summary(st, current) if current else None,
                "source_windows_changed": _source_windows_changed(st, current),
            }
        except _Refuse as exc:
            return _refusal(exc)

    @tool
    def list_attribution_windows(self, campaign_id: str, status: Optional[Literal["open", "pinned"]] = None) -> dict:
        """List current window revisions for a campaign, optionally filtered by pin state.

        Args:
            campaign_id: Campaign identifier from ``list_campaigns`` or ``get_campaign``.
            status: Optional filter; ``open`` or ``pinned``.

        Returns:
            dict with ``windows`` (each carrying window_id, label, starts_at, ends_at, revision,
            status, pinned_at, sample_count, verified_impressions, verified_net_sales_usd) and ``total``.
        """
        try:
            st = self.config.model_dump()
            campaign = _get_campaign(st, _raw_id(campaign_id, "campaign_id"))
            if status is not None and status not in ("open", "pinned"):
                raise _Refuse("validation_error", "status must be one of: open, pinned.", "status")
            windows = [w for w in st["windows"].values() if w["campaign_id"] == campaign["campaign_id"]]
            if status is not None:
                windows = [w for w in windows if w["status"] == status]
            windows.sort(key=lambda w: (w["starts_at"], w["window_id"]))
            rows = [_window_json(st, w) for w in windows]
            return {"windows": rows, "total": len(rows)}
        except _Refuse as exc:
            return _refusal(exc)

    @tool
    def get_attribution_window(self, window_id: str, revision: Optional[int] = None) -> dict:
        """Inspect one window revision's totals, pin state and append-only adjustment history.

        Args:
            window_id: Attribution window identifier from ``list_attribution_windows`` or ``get_campaign``.
            revision: Optional immutable revision number; omit for the current revision.

        Returns:
            dict with the window identity, revision, status, pinned_at, sample_count,
            ``totals`` (gross, flagged, verified impressions/clicks/conversions and USD sales),
            ``adjustment_ids``, ``adjustment_history`` and ``evidence_refs``.
        """
        try:
            st = self.config.model_dump()
            window = _get_window(st, _raw_id(window_id, "window_id"))
            if revision is None:
                target = window["revision"]
            else:
                target = _int_arg(revision, "revision")
                if target < 1 or target > window["revision"]:
                    raise _Refuse(
                        "not_found",
                        f"Window {window_id} has revisions 1..{window['revision']}; {target} does not exist.",
                        "revision",
                    )
            return _window_detail(st, window, target)
        except _Refuse as exc:
            return _refusal(exc)

    @tool
    def list_metric_samples(
        self,
        window_id: str,
        revision: Optional[int] = None,
        limit: int = 50,
        cursor: Optional[str] = None,
    ) -> dict:
        """Read the effective per-sample rows that back statistics and payout reconciliation.

        Args:
            window_id: Attribution window identifier from ``get_attribution_window``.
            revision: Optional immutable revision; omit for the current revision.
            limit: Page size, 1-200; defaults to 50.
            cursor: Opaque ``next_cursor`` from a previous call; omit for the first page.

        Returns:
            dict with ``window_id``, ``revision``, ``samples`` (effective base-plus-adjustment rows
            with verified figures, account/post refs and evidence_ref), ``total`` and ``next_cursor``.
        """
        try:
            st = self.config.model_dump()
            window = _get_window(st, _raw_id(window_id, "window_id"))
            if revision is None:
                target = window["revision"]
            else:
                target = _int_arg(revision, "revision")
                if target < 1 or target > window["revision"]:
                    raise _Refuse(
                        "not_found",
                        f"Window {window_id} has revisions 1..{window['revision']}; {target} does not exist.",
                        "revision",
                    )
            if limit is None:
                limit = 50
            limit = _int_arg(limit, "limit")
            if limit < 1 or limit > 200:
                raise _Refuse("validation_error", "limit must be between 1 and 200.", "limit")
            rows = _rows_for(st, window["window_id"], target)
            total = len(rows)
            offset = 0
            if cursor is not None:
                if not isinstance(cursor, str) or not cursor.strip().isdigit():
                    raise _Refuse("validation_error", "cursor must be a next_cursor value from a previous call.", "cursor")
                offset = int(cursor.strip())
                if offset < 0 or offset > total:
                    raise _Refuse("validation_error", "cursor is out of range for this window revision.", "cursor")
            page = rows[offset : offset + limit]
            next_offset = offset + len(page)
            next_cursor = str(next_offset) if next_offset < total else None
            return {
                "window_id": window["window_id"],
                "revision": target,
                "samples": [_sample_json(row) for row in page],
                "total": total,
                "next_cursor": next_cursor,
            }
        except _Refuse as exc:
            return _refusal(exc)

    # -- window lifecycle -------------------------------------------------- #

    @tool
    def pin_attribution_window(self, window_id: str, expected_revision: int) -> dict:
        """Pin an ended, reconciled window as the measurement period used by payouts and statements.

        Args:
            window_id: Attribution window identifier from ``list_attribution_windows``.
            expected_revision: Current window revision from ``get_attribution_window``; stale values are refused.

        Returns:
            dict with window_id, campaign_id, revision, status ``pinned``, pinned_at (UTC),
            sample_count and the revision ``totals``.
        """
        try:
            st = self.config.model_dump()
            window = _get_window(st, _raw_id(window_id, "window_id"))
            expected = _int_arg(expected_revision, "expected_revision")
            if expected != window["revision"]:
                raise _Refuse(
                    "validation_error",
                    f"expected_revision {expected} does not match the current window revision "
                    f"{window['revision']}; re-read the window.",
                    "expected_revision",
                )
            if window["status"] == "pinned":
                raise _Refuse("validation_error", f"Window {window_id} is already pinned.", "window_id")
            if _parse_ts(window["ends_at"]) > _parse_ts(st["current_time"]):
                raise _Refuse(
                    "validation_error",
                    f"Window {window_id} ends at {window['ends_at']} which is after the current time "
                    f"{st['current_time']}; only an ended window may be pinned.",
                    "window_id",
                )
            rows = _rows_for(st, window["window_id"], window["revision"])
            _check_rows(rows, window["window_id"])
            tot = _totals(rows)
            window["status"] = "pinned"
            window["pinned_at"] = _now(st)
            self._install(st)
            return {
                "window_id": window["window_id"],
                "campaign_id": window["campaign_id"],
                "revision": window["revision"],
                "status": window["status"],
                "pinned_at": window["pinned_at"],
                "sample_count": len(rows),
                "totals": _totals_json(tot),
            }
        except _Refuse as exc:
            return _refusal(exc)

    @tool
    def record_attribution_adjustment(
        self,
        window_id: str,
        expected_revision: int,
        lines: List[Dict[str, Union[str, int]]],
        evidence_ref: str,
        reason: str,
    ) -> dict:
        """Append an evidence-backed, sample-scoped correction and create the next window revision.

        Args:
            window_id: Attribution window identifier from ``get_attribution_window``.
            expected_revision: Current window revision; stale values are refused.
            lines: Non-empty array of objects with sample_id (from ``list_metric_samples``), type
                (flag_impressions, restore_impressions, flag_clicks, restore_clicks, reverse_orders,
                restore_orders), positive integer count_delta, and for order types a positive
                decimal-string amount_delta_usd in USD.
            evidence_ref: Required citation supporting the correction, stored unchanged.
            reason: Required non-empty business reason.

        Returns:
            dict with the new adjustment_id, from_revision, to_revision, created_at, the applied
            lines, the new revision ``totals`` and ``stale_statement_ids`` now out of date.
        """
        try:
            st = self.config.model_dump()
            window = _get_window(st, _raw_id(window_id, "window_id"))
            expected = _int_arg(expected_revision, "expected_revision")
            if expected != window["revision"]:
                raise _Refuse(
                    "validation_error",
                    f"expected_revision {expected} does not match the current window revision "
                    f"{window['revision']}; re-read the window.",
                    "expected_revision",
                )
            reason_text = _text_arg(reason, "reason")
            evidence_text = _text_arg(evidence_ref, "evidence_ref")
            validated = self._validate_lines(st, window["window_id"], lines)

            base_rows = _effective_rows(st, window["window_id"], window["revision"])
            trial = {key: dict(value) for key, value in base_rows.items()}
            for line in validated:
                _apply_line(trial[line["sample_id"]], line)
            trial_rows = [_finalize(dict(trial[key])) for key in sorted(trial)]
            _check_rows(trial_rows, window["window_id"])
            new_totals = _totals(trial_rows)

            adjustment_id = _next_adjustment_id(st)
            new_revision = window["revision"] + 1
            st["adjustments"][adjustment_id] = {
                "adjustment_id": adjustment_id,
                "window_id": window["window_id"],
                "from_revision": window["revision"],
                "to_revision": new_revision,
                "reason": reason_text,
                "evidence_ref": evidence_text,
                "created_at": _now(st),
                "lines": validated,
            }
            window["revision"] = new_revision
            window["adjustment_ids"] = list(window["adjustment_ids"]) + [adjustment_id]
            refs = list(window["evidence_refs"])
            if evidence_text not in refs:
                refs.append(evidence_text)
            window["evidence_refs"] = refs

            stale = [
                statement["statement_id"]
                for statement in st["statements"].values()
                if statement["status"] == "current"
                and any(ref["window_id"] == window["window_id"] for ref in statement["window_refs"])
            ]
            stale.sort()
            self._install(st)
            return {
                "adjustment_id": adjustment_id,
                "window_id": window["window_id"],
                "from_revision": new_revision - 1,
                "to_revision": new_revision,
                "reason": reason_text,
                "evidence_ref": evidence_text,
                "created_at": st["adjustments"][adjustment_id]["created_at"],
                "lines": validated,
                "totals": _totals_json(new_totals),
                "stale_statement_ids": stale,
            }
        except _Refuse as exc:
            return _refusal(exc)

    def _validate_lines(self, st: dict, window_id: str, lines) -> List[dict]:
        if not isinstance(lines, list) or not lines:
            raise _Refuse("validation_error", "lines must be a non-empty array of adjustment objects.", "lines")
        sample_ids = {sample["sample_id"] for sample in _window_samples(st, window_id)}
        out: List[dict] = []
        for index, line in enumerate(lines):
            field = f"lines[{index}]"
            if not isinstance(line, dict):
                raise _Refuse("validation_error", f"{field} must be an object.", field)
            sample_id = line.get("sample_id")
            if not isinstance(sample_id, str) or not sample_id.strip():
                raise _Refuse("validation_error", f"{field}.sample_id must be a non-empty string.", field)
            if sample_id not in sample_ids:
                raise _Refuse(
                    "not_found",
                    f"{field}.sample_id {sample_id!r} is not a sample of window {window_id}; "
                    f"accepted sample ids are {sorted(sample_ids)}.",
                    field,
                )
            kind = line.get("type")
            if kind not in _ADJ_TYPES:
                raise _Refuse(
                    "validation_error",
                    f"{field}.type must be one of: {', '.join(_ADJ_TYPES)}.",
                    field,
                )
            count = line.get("count_delta")
            if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
                raise _Refuse("validation_error", f"{field}.count_delta must be a positive integer.", field)
            amount_raw = line.get("amount_delta_usd")
            if kind in ("reverse_orders", "restore_orders"):
                if amount_raw is None:
                    raise _Refuse("validation_error", f"{field}.amount_delta_usd is required for {kind}.", field)
                amount = _dp(amount_raw, f"{field}.amount_delta_usd")
                if amount <= 0:
                    raise _Refuse("validation_error", f"{field}.amount_delta_usd must be positive USD.", field)
                if amount != _q(amount):
                    raise _Refuse(
                        "validation_error",
                        f"{field}.amount_delta_usd {amount_raw!r} must be an exact cent amount.",
                        field,
                    )
                out.append(
                    {
                        "sample_id": sample_id,
                        "type": kind,
                        "count_delta": count,
                        "amount_delta_usd": format(_q(amount), "f"),
                    }
                )
            else:
                if amount_raw is not None:
                    raise _Refuse(
                        "validation_error",
                        f"{field}.amount_delta_usd is only allowed for order types, not {kind}.",
                        field,
                    )
                out.append(
                    {"sample_id": sample_id, "type": kind, "count_delta": count, "amount_delta_usd": None}
                )
        return out

    # -- calculation ------------------------------------------------------- #

    @tool
    def evaluate_media_formula(
        self, expression: str, variables: Optional[Dict[str, Union[str, int]]] = None
    ) -> dict:
        """Evaluate a media, ROAS or royalty formula with exact Decimal arithmetic and no side effects.

        Args:
            expression: Formula such as ``verified_net_sales_usd * royalty_rate``; supports numeric
                literals, variable names, parentheses, ``+ - * / // % **``, unary signs and the
                functions abs, min, max and round (0-12 digits, half-up).
            variables: Optional named values; each must be a decimal string or integer, never a JSON float.

        Returns:
            dict with ``expression``, the canonical decimal ``result`` string and the echoed
            ``variables``; unsupported syntax, unknown names and non-finite results are refused.
        """
        try:
            if not isinstance(expression, str):
                raise _Refuse("validation_error", "expression must be a string.", "expression")
            if not expression.strip():
                raise _Refuse("validation_error", "expression must be non-empty.", "expression")
            if len(expression) > 2000:
                raise _Refuse("validation_error", "expression must be at most 2000 characters.", "expression")
            if variables is None:
                variables = {}
            if not isinstance(variables, dict):
                raise _Refuse("validation_error", "variables must be an object of named values.", "variables")
            values: Dict[str, decimal.Decimal] = {}
            for name, raw in variables.items():
                if not isinstance(name, str) or not name.isidentifier():
                    raise _Refuse("validation_error", f"variable name {name!r} must be a valid identifier.", "variables")
                if name in _ALLOWED_FUNCS:
                    raise _Refuse(
                        "validation_error",
                        f"variable name {name!r} collides with an allowed function name.",
                        "variables",
                    )
                values[name] = _dp(raw, f"variables.{name}")
            try:
                tree = ast.parse(expression, mode="eval")
            except SyntaxError:
                raise _Refuse("validation_error", "expression is not valid Python-style arithmetic syntax.", "expression")
            if sum(1 for _ in ast.walk(tree)) > 200:
                raise _Refuse("validation_error", "expression exceeds the limit of 200 syntax nodes.", "expression")
            result = _eval_formula_node(tree, expression, values)
            if not result.is_finite():
                raise _Refuse("validation_error", "expression produced a non-finite decimal.", "expression")
            return {
                "expression": expression,
                "result": _num(result),
                "variables": dict(variables),
            }
        except _Refuse as exc:
            return _refusal(exc)
        except (decimal.DecimalException, ZeroDivisionError):
            return _refusal(_Refuse("validation_error", "expression could not be evaluated as a finite decimal.", "expression"))

    @tool
    def compute_engagement_statistics(self, window_id: str, revision: Optional[int] = None) -> dict:
        """Compute fraud-filtered engagement statistics for a window revision.

        Args:
            window_id: Attribution window identifier from ``list_attribution_windows``.
            revision: Optional immutable revision; omit for the current revision.

        Returns:
            dict with gross, flagged and verified impressions/clicks/conversions, ``ctr``
            (verified clicks / verified impressions), ``cvr`` (verified conversions / verified
            clicks), mean and linearly interpolated p50/p95 of per-sample verified impressions,
            plus ``warnings``; a zero denominator yields null, never zero.
        """
        try:
            st = self.config.model_dump()
            window = _get_window(st, _raw_id(window_id, "window_id"))
            if revision is None:
                target = window["revision"]
            else:
                target = _int_arg(revision, "revision")
                if target < 1 or target > window["revision"]:
                    raise _Refuse(
                        "not_found",
                        f"Window {window_id} has revisions 1..{window['revision']}; {target} does not exist.",
                        "revision",
                    )
            rows = _rows_for(st, window["window_id"], target)
            if not rows:
                raise _Refuse(
                    "validation_error",
                    f"Window {window_id} has no metric samples; statistics cannot be computed.",
                    "window_id",
                )
            tot = _totals(rows)
            warnings: List[str] = []
            ctr: Optional[str]
            cvr: Optional[str]
            if tot["verified_impressions"] == 0:
                ctr = None
                warnings.append("verified_impressions is zero; ctr is null.")
            else:
                ctr = _num(_div(decimal.Decimal(tot["verified_clicks"]), decimal.Decimal(tot["verified_impressions"])))
            if tot["verified_clicks"] == 0:
                cvr = None
                warnings.append("verified_clicks is zero; cvr is null.")
            else:
                cvr = _num(
                    _div(decimal.Decimal(tot["verified_conversions"]), decimal.Decimal(tot["verified_clicks"]))
                )
            per_sample = [decimal.Decimal(row["verified_impressions"]) for row in rows]
            mean = _div(sum(per_sample, _ZERO), decimal.Decimal(len(per_sample)))
            p50 = _percentile(per_sample, decimal.Decimal(50))
            p95 = _percentile(per_sample, decimal.Decimal(95))
            return {
                "window_id": window["window_id"],
                "revision": target,
                "sample_count": len(rows),
                "gross_impressions": tot["gross_impressions"],
                "flagged_impressions": tot["flagged_impressions"],
                "verified_impressions": tot["verified_impressions"],
                "gross_clicks": tot["gross_clicks"],
                "flagged_clicks": tot["flagged_clicks"],
                "verified_clicks": tot["verified_clicks"],
                "gross_conversions": tot["gross_conversions"],
                "reversed_conversions": tot["reversed_conversions"],
                "verified_conversions": tot["verified_conversions"],
                "ctr": ctr,
                "cvr": cvr,
                "mean_verified_impressions_per_sample": _num(mean),
                "p50_verified_impressions": _num(p50) if p50 is not None else None,
                "p95_verified_impressions": _num(p95) if p95 is not None else None,
                "warnings": warnings,
            }
        except _Refuse as exc:
            return _refusal(exc)

    @tool
    def convert_media_units(
        self,
        value: str,
        from_unit: Literal[
            "impressions",
            "thousands",
            "bps",
            "percent",
            "seconds",
            "minutes",
            "usd_per_cpm",
            "usd_per_impression",
        ],
        to_unit: Literal[
            "impressions",
            "thousands",
            "bps",
            "percent",
            "seconds",
            "minutes",
            "usd_per_cpm",
            "usd_per_impression",
        ],
    ) -> dict:
        """Convert a campaign count, rate or duration into another unit of the same dimension.

        Args:
            value: Decimal string or integer to convert, such as ``18.00`` or ``840000``.
            from_unit: Source unit: impressions, thousands, bps, percent, seconds, minutes,
                usd_per_cpm or usd_per_impression.
            to_unit: Target unit from the same list; it must share the source dimension.

        Returns:
            dict with ``value``, ``from_unit``, ``to_unit``, the ``dimension`` (count, ratio,
            duration or usd_rate) and the exact decimal ``result`` string.
        """
        try:
            factors = {
                "impressions": ("count", decimal.Decimal(1)),
                "thousands": ("count", decimal.Decimal(1000)),
                "bps": ("ratio", decimal.Decimal(1)),
                "percent": ("ratio", decimal.Decimal(100)),
                "seconds": ("duration", decimal.Decimal(1)),
                "minutes": ("duration", decimal.Decimal(60)),
                "usd_per_impression": ("usd_rate", decimal.Decimal(1)),
                "usd_per_cpm": ("usd_rate", decimal.Decimal("0.001")),
            }
            if not isinstance(from_unit, str) or from_unit not in factors:
                raise _Refuse(
                    "validation_error",
                    f"from_unit must be one of: {', '.join(sorted(factors))}.",
                    "from_unit",
                )
            if not isinstance(to_unit, str) or to_unit not in factors:
                raise _Refuse(
                    "validation_error",
                    f"to_unit must be one of: {', '.join(sorted(factors))}.",
                    "to_unit",
                )
            dim_from, factor_from = factors[from_unit]
            dim_to, factor_to = factors[to_unit]
            if dim_from != dim_to:
                raise _Refuse(
                    "validation_error",
                    f"Cannot convert {from_unit} ({dim_from}) to {to_unit} ({dim_to}); "
                    f"a CPM is a rate of USD per 1000 impressions, never an impression count.",
                    "to_unit",
                )
            amount = _dp(value, "value")
            if amount < 0:
                raise _Refuse(
                    "validation_error",
                    f"value {value!r} is negative; counts, durations and rates must be non-negative.",
                    "value",
                )
            result = _div(_mul(amount, factor_from), factor_to)
            return {
                "value": value,
                "from_unit": from_unit,
                "to_unit": to_unit,
                "dimension": dim_from,
                "result": _num(result),
            }
        except _Refuse as exc:
            return _refusal(exc)

    @tool
    def calculate_creator_payout(
        self,
        campaign_id: str,
        creator_id: str,
        license_id: str,
        window_ids: List[str],
    ) -> dict:
        """Preview a creator payout from pinned, non-overlapping current window revisions.

        Args:
            campaign_id: Campaign identifier from ``get_campaign``.
            creator_id: Creator identifier from ``get_campaign``; it must match the license.
            license_id: Active license identifier from ``get_campaign`` covering the campaign.
            window_ids: One or more pinned window IDs from ``list_attribution_windows``;
                duplicates and overlapping periods are refused.

        Returns:
            dict with the period, ``window_refs`` (window_id plus revision), verified impressions,
            verified net sales in USD, the royalty rate and amount, the CPM rate, basis and bonus,
            ``cpm_blocks_equivalent`` and ``total_usd``; nothing is persisted.
        """
        try:
            st = self.config.model_dump()
            ids = _validate_id_list(window_ids, "window_ids")
            payout = _compute_payout(
                st,
                _raw_id(campaign_id, "campaign_id"),
                _raw_id(creator_id, "creator_id"),
                _raw_id(license_id, "license_id"),
                ids,
            )
            return payout
        except _Refuse as exc:
            return _refusal(exc)

    # -- statements -------------------------------------------------------- #

    @tool
    def save_royalty_statement(
        self,
        campaign_id: str,
        creator_id: str,
        license_id: str,
        window_ids: List[str],
        reason: Optional[str] = None,
        evidence_refs: Optional[List[str]] = None,
        expected_total_usd: Optional[str] = None,
    ) -> dict:
        """Save an immutable, current royalty statement for a campaign/creator/license key.

        Args:
            campaign_id: Campaign identifier from ``get_campaign``.
            creator_id: Creator identifier from ``get_campaign``; it must match the license.
            license_id: Active license identifier covering the campaign.
            window_ids: Pinned, non-overlapping window IDs; their current revisions are snapshotted.
            reason: Optional reason stored as ``correction_reason``.
            evidence_refs: Optional citation strings such as TrustGate or AssetBox references.
            expected_total_usd: Optional decimal USD total from ``calculate_creator_payout``; a mismatch is refused.

        Returns:
            The full saved statement (statement_id, window_refs, verified figures, components,
            total_usd, version, status, timestamps); use the statement_id with get, supersede or void.
        """
        try:
            st = self.config.model_dump()
            campaign_key = _raw_id(campaign_id, "campaign_id")
            creator_key = _raw_id(creator_id, "creator_id")
            license_key = _raw_id(license_id, "license_id")
            ids = _validate_id_list(window_ids, "window_ids")
            reason_text = None if reason is None else _text_arg(reason, "reason")
            refs = self._validate_evidence_refs(evidence_refs)
            if _current_statement(st, campaign_key, creator_key, license_key) is not None:
                raise _Refuse(
                    "conflict",
                    f"A current royalty statement already exists for {campaign_key}/{creator_key}/{license_key}; "
                    f"use supersede_royalty_statement to replace it.",
                    "campaign_id",
                )
            payout = _compute_payout(st, campaign_key, creator_key, license_key, ids)
            self._check_expected_total(expected_total_usd, payout["total_usd"])
            history = _key_statements(st, campaign_key, creator_key, license_key)
            version = (history[-1]["version"] + 1) if history else 1
            statement_id = _next_statement_id(st)
            stamp = _now(st)
            st["statements"][statement_id] = {
                "statement_id": statement_id,
                "campaign_id": campaign_key,
                "creator_id": creator_key,
                "license_id": license_key,
                "window_refs": payout["window_refs"],
                "period_start": payout["period_start"],
                "period_end": payout["period_end"],
                "verified_impressions": payout["verified_impressions"],
                "verified_net_sales_usd": payout["verified_net_sales_usd"],
                "royalty_rate": payout["royalty_rate"],
                "royalty_amount_usd": payout["royalty_amount_usd"],
                "cpm_rate_usd": payout["cpm_rate_usd"],
                "cpm_basis_impressions": payout["cpm_basis_impressions"],
                "cpm_bonus_usd": payout["cpm_bonus_usd"],
                "total_usd": payout["total_usd"],
                "currency": payout["currency"],
                "version": version,
                "status": "current",
                "supersedes_statement_id": None,
                "superseded_by_statement_id": None,
                "void_reason": None,
                "correction_reason": reason_text,
                "computed_at": stamp,
                "created_at": stamp,
                "evidence_refs": refs,
            }
            self._install(st)
            return dict(st["statements"][statement_id])
        except _Refuse as exc:
            return _refusal(exc)

    @tool
    def supersede_royalty_statement(
        self,
        statement_id: str,
        window_ids: List[str],
        reason: str,
        evidence_refs: Optional[List[str]] = None,
        expected_total_usd: Optional[str] = None,
    ) -> dict:
        """Replace a current royalty statement with the next immutable version after corrected figures.

        Args:
            statement_id: Current statement identifier from save, get or list.
            window_ids: Pinned, non-overlapping window IDs; their current revisions are snapshotted.
            reason: Required non-empty correction reason stored on the new statement.
            evidence_refs: Optional citation strings stored on the new statement.
            expected_total_usd: Optional decimal USD total from ``calculate_creator_payout``; a mismatch is refused.

        Returns:
            The new current statement (version prior+1, supersedes_statement_id set); the prior
            version stays readable with status ``superseded``.
        """
        try:
            st = self.config.model_dump()
            prior = _get_statement(st, _raw_id(statement_id, "statement_id"))
            if prior["status"] != "current":
                raise _Refuse(
                    "conflict",
                    f"Statement {statement_id} status is {prior['status']!r}; only a current statement can be superseded.",
                    "statement_id",
                )
            reason_text = _text_arg(reason, "reason")
            refs = self._validate_evidence_refs(evidence_refs)
            ids = _validate_id_list(window_ids, "window_ids")
            payout = _compute_payout(st, prior["campaign_id"], prior["creator_id"], prior["license_id"], ids)
            self._check_expected_total(expected_total_usd, payout["total_usd"])
            prior_refs = [
                {"window_id": ref["window_id"], "revision": ref["revision"]} for ref in prior["window_refs"]
            ]
            if prior_refs == payout["window_refs"] and prior["total_usd"] == payout["total_usd"]:
                raise _Refuse(
                    "validation_error",
                    "The prior statement already reflects these window revisions and figures; record an "
                    "evidence-backed adjustment first.",
                    "window_ids",
                )
            new_id = _next_statement_id(st)
            stamp = _now(st)
            st["statements"][new_id] = {
                "statement_id": new_id,
                "campaign_id": prior["campaign_id"],
                "creator_id": prior["creator_id"],
                "license_id": prior["license_id"],
                "window_refs": payout["window_refs"],
                "period_start": payout["period_start"],
                "period_end": payout["period_end"],
                "verified_impressions": payout["verified_impressions"],
                "verified_net_sales_usd": payout["verified_net_sales_usd"],
                "royalty_rate": payout["royalty_rate"],
                "royalty_amount_usd": payout["royalty_amount_usd"],
                "cpm_rate_usd": payout["cpm_rate_usd"],
                "cpm_basis_impressions": payout["cpm_basis_impressions"],
                "cpm_bonus_usd": payout["cpm_bonus_usd"],
                "total_usd": payout["total_usd"],
                "currency": payout["currency"],
                "version": prior["version"] + 1,
                "status": "current",
                "supersedes_statement_id": prior["statement_id"],
                "superseded_by_statement_id": None,
                "void_reason": None,
                "correction_reason": reason_text,
                "computed_at": stamp,
                "created_at": stamp,
                "evidence_refs": refs,
            }
            prior["status"] = "superseded"
            prior["superseded_by_statement_id"] = new_id
            self._install(st)
            return dict(st["statements"][new_id])
        except _Refuse as exc:
            return _refusal(exc)

    @tool
    def void_royalty_statement(self, statement_id: str, reason: str) -> dict:
        """Void a current royalty statement that should not exist under its key, keeping the record readable.

        Args:
            statement_id: Current statement identifier from save, get or list.
            reason: Required non-empty reason stored as ``void_reason``.

        Returns:
            dict with statement_id, status ``void``, void_reason, version, total_usd and
            superseded_by_statement_id; no replacement statement is created.
        """
        try:
            st = self.config.model_dump()
            statement = _get_statement(st, _raw_id(statement_id, "statement_id"))
            if statement["status"] != "current":
                raise _Refuse(
                    "conflict",
                    f"Statement {statement_id} status is {statement['status']!r}; only a current statement can be voided.",
                    "statement_id",
                )
            reason_text = _text_arg(reason, "reason")
            statement["status"] = "void"
            statement["void_reason"] = reason_text
            self._install(st)
            return {
                "statement_id": statement["statement_id"],
                "status": statement["status"],
                "void_reason": statement["void_reason"],
                "version": statement["version"],
                "total_usd": statement["total_usd"],
                "superseded_by_statement_id": statement["superseded_by_statement_id"],
            }
        except _Refuse as exc:
            return _refusal(exc)

    @tool
    def get_royalty_statement(self, statement_id: str) -> dict:
        """Read one statement's figures, components, status and version chain.

        Args:
            statement_id: Statement identifier from ``list_royalty_statements``,
                ``save_royalty_statement`` or ``supersede_royalty_statement``.

        Returns:
            dict with ``statement`` (all stored fields), ``components`` (royalty and CPM bonus
            lines with basis, rate and amount), ``version_chain`` sorted by version, and
            ``source_windows_changed`` (true only for a current statement with stale window revisions).
        """
        try:
            st = self.config.model_dump()
            statement = _get_statement(st, _raw_id(statement_id, "statement_id"))
            chain = _key_statements(st, statement["campaign_id"], statement["creator_id"], statement["license_id"])
            components = [
                {
                    "component": "royalty",
                    "basis": "verified_net_sales_usd",
                    "rate": statement["royalty_rate"],
                    "amount_usd": statement["royalty_amount_usd"],
                },
                {
                    "component": "cpm_bonus",
                    "basis": "verified_impressions",
                    "rate_usd": statement["cpm_rate_usd"],
                    "basis_impressions": statement["cpm_basis_impressions"],
                    "amount_usd": statement["cpm_bonus_usd"],
                },
            ]
            return {
                "statement": dict(statement),
                "components": components,
                "version_chain": [
                    {
                        "statement_id": row["statement_id"],
                        "version": row["version"],
                        "status": row["status"],
                        "total_usd": row["total_usd"],
                    }
                    for row in chain
                ],
                "source_windows_changed": _source_windows_changed(st, statement),
            }
        except _Refuse as exc:
            return _refusal(exc)

    @tool
    def list_royalty_statements(
        self,
        campaign_id: Optional[str] = None,
        creator_id: Optional[str] = None,
        status: Optional[Literal["current", "superseded", "void"]] = None,
    ) -> dict:
        """List current and historical royalty statements, optionally filtered.

        Args:
            campaign_id: Optional campaign identifier filter.
            creator_id: Optional creator identifier filter.
            status: Optional status filter; ``current``, ``superseded`` or ``void``.

        Returns:
            dict with ``statements`` (summaries sorted by key then version, each carrying
            statement_id, version, status, total_usd, period and supersede links) and ``total``.
        """
        try:
            st = self.config.model_dump()
            if campaign_id is not None and not isinstance(campaign_id, str):
                raise _Refuse("validation_error", "campaign_id must be a string.", "campaign_id")
            if creator_id is not None and not isinstance(creator_id, str):
                raise _Refuse("validation_error", "creator_id must be a string.", "creator_id")
            if status is not None and status not in ("current", "superseded", "void"):
                raise _Refuse("validation_error", "status must be one of: current, superseded, void.", "status")
            rows = list(st["statements"].values())
            if campaign_id is not None:
                rows = [row for row in rows if row["campaign_id"] == campaign_id]
            if creator_id is not None:
                rows = [row for row in rows if row["creator_id"] == creator_id]
            if status is not None:
                rows = [row for row in rows if row["status"] == status]
            rows.sort(
                key=lambda row: (
                    row["campaign_id"],
                    row["creator_id"],
                    row["license_id"],
                    row["version"],
                    row["statement_id"],
                )
            )
            return {"statements": [_statement_summary(st, row) for row in rows], "total": len(rows)}
        except _Refuse as exc:
            return _refusal(exc)

    # -- shared statement helpers ------------------------------------------ #

    def _validate_evidence_refs(self, evidence_refs) -> List[str]:
        if evidence_refs is None:
            return []
        if not isinstance(evidence_refs, list):
            raise _Refuse("validation_error", "evidence_refs must be an array of strings.", "evidence_refs")
        out: List[str] = []
        for index, item in enumerate(evidence_refs):
            if not isinstance(item, str) or not item.strip():
                raise _Refuse(
                    "validation_error",
                    f"evidence_refs[{index}] must be a non-empty, non-blank string.",
                    "evidence_refs",
                )
            out.append(item)
        return out

    def _check_expected_total(self, expected_total_usd, computed_total: str) -> None:
        if expected_total_usd is None:
            return
        expected = _dp(expected_total_usd, "expected_total_usd")
        if expected != decimal.Decimal(computed_total):
            raise _Refuse(
                "validation_error",
                f"expected_total_usd {expected_total_usd!r} does not match the computed total "
                f"{computed_total} for these window revisions.",
                "expected_total_usd",
            )


def _range_check(value: decimal.Decimal, field: str) -> decimal.Decimal:
    if not value.is_finite():
        raise _Refuse("validation_error", f"{field} produced a non-finite decimal.", field)
    if value != 0 and abs(value.adjusted()) > 12:
        raise _Refuse(
            "validation_error",
            f"{field} is outside the supported decimal exponent range -12..12.",
            field,
        )
    return value


def _eval_formula_node(node: ast.AST, source: str, values: Dict[str, decimal.Decimal]) -> decimal.Decimal:
    if isinstance(node, ast.Expression):
        return _eval_formula_node(node.body, source, values)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or node.value is None:
            raise _Refuse("validation_error", "Only numeric literals are allowed.", "expression")
        if isinstance(node.value, (int, float)):
            segment = ast.get_source_segment(source, node)
            if segment is None:
                raise _Refuse("validation_error", "Numeric literal could not be read from the expression.", "expression")
            try:
                with decimal.localcontext(_DCTX):
                    literal = decimal.Decimal(segment)
            except (decimal.InvalidOperation, ValueError):
                raise _Refuse("validation_error", f"Numeric literal {segment!r} is not a valid decimal.", "expression")
            return _range_check(literal, f"literal {segment}")
        raise _Refuse("validation_error", "Only numeric literals are allowed.", "expression")
    if isinstance(node, ast.Name):
        if node.id not in values:
            raise _Refuse(
                "validation_error",
                f"Unknown variable {node.id!r}; supplied variables are {sorted(values)}.",
                "expression",
            )
        return values[node.id]
    if isinstance(node, ast.UnaryOp):
        operand = _eval_formula_node(node.operand, source, values)
        if isinstance(node.op, ast.USub):
            return _range_check(-operand, "unary minus")
        if isinstance(node.op, ast.UAdd):
            return _range_check(+operand, "unary plus")
        raise _Refuse("validation_error", "Only unary + and - are allowed.", "expression")
    if isinstance(node, ast.BinOp):
        left = _eval_formula_node(node.left, source, values)
        right = _eval_formula_node(node.right, source, values)
        with decimal.localcontext(_DCTX):
            if isinstance(node.op, ast.Add):
                return _range_check(left + right, "addition")
            if isinstance(node.op, ast.Sub):
                return _range_check(left - right, "subtraction")
            if isinstance(node.op, ast.Mult):
                return _range_check(left * right, "multiplication")
            if isinstance(node.op, ast.Div):
                if right == 0:
                    raise _Refuse("validation_error", "Division by zero is not allowed.", "expression")
                return _range_check(left / right, "division")
            if isinstance(node.op, ast.FloorDiv):
                if right == 0:
                    raise _Refuse("validation_error", "Division by zero is not allowed.", "expression")
                return _range_check((left / right).to_integral_value(rounding=decimal.ROUND_FLOOR), "floor division")
            if isinstance(node.op, ast.Mod):
                if right == 0:
                    raise _Refuse("validation_error", "Modulo by zero is not allowed.", "expression")
                return _range_check(left % right, "modulo")
            if isinstance(node.op, ast.Pow):
                if right != right.to_integral_value():
                    raise _Refuse("validation_error", "Exponents must be whole numbers.", "expression")
                exponent = int(right)
                if abs(exponent) > 12:
                    raise _Refuse("validation_error", "Exponents must be between -12 and 12.", "expression")
                if left == 0 and exponent < 0:
                    raise _Refuse("validation_error", "Division by zero is not allowed.", "expression")
                return _range_check(left**exponent, "power")
        raise _Refuse("validation_error", "Unsupported arithmetic operator.", "expression")
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _ALLOWED_FUNCS:
            raise _Refuse(
                "validation_error",
                f"Only the functions {', '.join(_ALLOWED_FUNCS)} may be called.",
                "expression",
            )
        if node.keywords:
            raise _Refuse("validation_error", "Keyword arguments are not supported.", "expression")
        for arg in node.args:
            if isinstance(arg, ast.Starred):
                raise _Refuse("validation_error", "Starred arguments are not supported.", "expression")
        name = node.func.id
        if name in ("abs",):
            if len(node.args) != 1:
                raise _Refuse("validation_error", "abs() takes exactly one argument.", "expression")
            return _range_check(abs(_eval_formula_node(node.args[0], source, values)), "abs")
        if name in ("min", "max"):
            if not node.args:
                raise _Refuse("validation_error", f"{name}() needs at least one argument.", "expression")
            items = [_eval_formula_node(arg, source, values) for arg in node.args]
            return _range_check(min(items) if name == "min" else max(items), name)
        if len(node.args) not in (1, 2):
            raise _Refuse("validation_error", "round() takes one or two arguments.", "expression")
        target = _eval_formula_node(node.args[0], source, values)
        digits = 0
        if len(node.args) == 2:
            second = node.args[1]
            if not isinstance(second, ast.Constant) or isinstance(second.value, bool) or not isinstance(second.value, int):
                raise _Refuse("validation_error", "round() digits must be an integer literal.", "expression")
            digits = second.value
            if digits < 0 or digits > 12:
                raise _Refuse("validation_error", "round() digits must be between 0 and 12.", "expression")
        try:
            with decimal.localcontext(_DCTX):
                quantum = decimal.Decimal(1).scaleb(-digits)
                return _range_check(
                    target.quantize(quantum, rounding=decimal.ROUND_HALF_UP), "round"
                )
        except decimal.InvalidOperation:
            raise _Refuse("validation_error", "round() result cannot be expressed at that precision.", "expression")
    raise _Refuse(
        "validation_error",
        f"Unsupported syntax element {type(node).__name__}; only arithmetic over numbers is allowed.",
        "expression",
    )


TOOL_CLASS = ReachCalc
