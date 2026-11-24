"""NorthReefMarine — marine underwriting desk for Sable Point Harbor, Maine.

Holds the policy register, orders condition surveys from KeelLineSurvey, imports
versioned survey reports, and exports versioned coverage confirmations to
SablePointMarina.  All state lives in ``NorthReefMarine.config`` (a
``MainModel``), and every tool reads or mutates that object.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SURVEY_TYPES = ("CONDITION_AND_VALUATION", "PRE_PURCHASE", "DAMAGE_CLAIM")
OVERALL_CONDITIONS = ("EXCELLENT", "GOOD", "FAIR", "POOR")
SEVERITIES = ("REQUIRED", "RECOMMENDED", "ADVISORY")
RECOMMENDATIONS = ("BIND", "BIND_WITH_REQUIREMENTS", "DECLINE")
COVERAGE_STATUSES = ("BOUND", "BOUND_WITH_REQUIREMENTS", "DECLINED", "WITHDRAWN")

SO_PATTERN = re.compile(r"^SO-\d{4}-\d{4}$")
SR_PATTERN = re.compile(r"^SR-\d{4}-\d{4}$")
CC_PATTERN = re.compile(r"^CC-\d{4}-\d{4}$")

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

EASTERN = "America/New_York"

AUTHORING_POLICY = {
    "seed": [
        "/policies",
        "/vessel_references",
        "/survey_orders",
        "/survey_report_revisions",
        "/coverage_confirmation_revisions",
        "/current_time",
    ],
    "advance": [],
    "protected": [
        "/policies/*/policy_id",
        "/vessel_references/*/vessel_id",
        "/survey_orders/*/survey_order_id",
        "/survey_report_revisions/*/survey_report_id",
        "/coverage_confirmation_revisions/*/coverage_confirmation_id",
    ],
    "collections": {
        "/policies": {"key": "policy_id"},
        "/vessel_references": {"key": "vessel_id"},
        "/survey_orders": {"key": "survey_order_id"},
        "/survey_order_drafts": {"key": "survey_order_id"},
        "/coverage_confirmation_drafts": {"key": "coverage_confirmation_id"},
    },
}


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class ToolError(Exception):
    """Internal refusal carrying the shared error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None, **extra):
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message}}
        if field is not None:
            self.payload["error"]["field"] = field
        if extra:
            self.payload["error"].update(extra)


def _refuse(code: str, message: str, field: Optional[str] = None, **extra) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    body.update(extra)
    return {"error": body}


# ---------------------------------------------------------------------------
# Date / time helpers
# ---------------------------------------------------------------------------

def _parse_calendar_date(value, field: str) -> str:
    """Validate a YYYY-MM-DD calendar date (America/New_York scope)."""
    if not isinstance(value, str):
        raise ToolError(
            "INVALID_DATE",
            f"{field} must be a YYYY-MM-DD calendar date string.",
            field,
        )
    if not DATE_RE.match(value):
        raise ToolError(
            "INVALID_DATE",
            f"{field} must be a YYYY-MM-DD calendar date string; got '{value}'.",
            field,
        )
    try:
        parsed = date(int(value[0:4]), int(value[5:7]), int(value[8:10]))
    except ValueError:
        raise ToolError(
            "INVALID_DATE",
            f"{field} is not a real calendar date: '{value}'.",
            field,
        )
    return parsed.isoformat()


def _calendar_date(value: str) -> date:
    return date(int(value[0:4]), int(value[5:7]), int(value[8:10]))


def _parse_wire_timestamp(value, field: str) -> datetime:
    """Validate an ISO 8601 UTC timestamp ending in Z."""
    if not isinstance(value, str):
        raise ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC timestamp ending in Z.",
            field,
        )
    if not TIMESTAMP_RE.match(value):
        raise ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must look like 2026-04-29T20:05:00Z; got '{value}'.",
            field,
        )
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        raise ToolError(
            "INVALID_TIMESTAMP",
            f"{field} is not a real UTC timestamp: '{value}'.",
            field,
        )
    return parsed


def _parse_state_clock(value: str) -> datetime:
    """Parse the stored current_time (tolerant of an explicit +00:00 offset)."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _clock_wire(now: datetime) -> str:
    return now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_dst(utc_dt: datetime) -> bool:
    """US Eastern daylight time for a UTC instant, computed without tzdata."""
    year = utc_dt.year
    # Second Sunday in March 02:00 EST -> 07:00 UTC
    march = datetime(year, 3, 1, tzinfo=timezone.utc)
    first_sunday_offset = (6 - march.weekday()) % 7
    second_sunday = 1 + first_sunday_offset + 7
    dst_start = datetime(year, 3, second_sunday, 7, 0, 0, tzinfo=timezone.utc)
    # First Sunday in November 02:00 EDT -> 06:00 UTC
    nov = datetime(year, 11, 1, tzinfo=timezone.utc)
    first_sunday_nov = 1 + (6 - nov.weekday()) % 7
    dst_end = datetime(year, 11, first_sunday_nov, 6, 0, 0, tzinfo=timezone.utc)
    return dst_start <= utc_dt < dst_end


def _eastern_offset_hours(utc_dt: datetime) -> int:
    return -4 if _is_dst(utc_dt) else -5


def _eastern_date_of(utc_dt: datetime) -> date:
    """America/New_York local calendar date for a UTC instant."""
    local = utc_dt + timedelta(hours=_eastern_offset_hours(utc_dt))
    return local.date()


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

class Policy(BaseModel):
    """Held marine insurance contract; read-only reference data."""

    policy_id: str = Field(
        default="", description="Business key in the shared POL-YYYY-#### format."
    )
    vessel_id: str = Field(default="", description="Shared vessel-register reference.")
    owner_id: str = Field(default="", description="Shared owner-register reference.")
    effective_date: str = Field(
        default="", description="Inclusive start of the policy term (America/New_York date)."
    )
    expiration_date: str = Field(
        default="", description="Inclusive end of the policy term (America/New_York date)."
    )


class VesselReference(BaseModel):
    """Read-only shared vessel row used to enrich policy readback."""

    vessel_id: str = Field(default="", description="Shared vessel-register key.")
    vessel_name: str = Field(default="", description="Vessel name from the shared register.")
    vessel_length_ft: float = Field(
        default=0.0, ge=0, description="Decimal feet from the shared register."
    )
    owner_id: str = Field(default="", description="Shared owner-register key.")
    home_slip: str = Field(default="", description="Home slip code, e.g. B-14.")


class SurveyOrderDraft(BaseModel):
    """Local unexported survey request."""

    survey_order_id: str = Field(default="", description="SO-YYYY-#### business key.")
    state: Literal["DRAFT"] = Field(default="DRAFT", description="Always DRAFT.")
    policy_id: str = Field(default="", description="Held policy selected for the order.")
    vessel_id: str = Field(default="", description="Derived from the selected policy.")
    owner_id: str = Field(default="", description="Derived from the selected policy.")
    survey_type: Literal[
        "CONDITION_AND_VALUATION", "PRE_PURCHASE", "DAMAGE_CLAIM"
    ] = Field(default="CONDITION_AND_VALUATION", description="Closed wire enum.")
    due_date: str = Field(default="", description="Target completion date, America/New_York.")


class SurveyOrder(BaseModel):
    """Exported immutable survey request wire (revision 1 in this scope)."""

    survey_order_id: str = Field(default="", description="SO-YYYY-#### business key.")
    revision: int = Field(default=1, ge=1, description="Integer revision.")
    previous_revision: Optional[int] = Field(
        default=None, description="null for revision 1."
    )
    policy_id: str = Field(default="", description="Held policy referenced.")
    vessel_id: str = Field(default="", description="Insured vessel matching the policy.")
    owner_id: str = Field(default="", description="Named owner matching the policy.")
    survey_type: Literal[
        "CONDITION_AND_VALUATION", "PRE_PURCHASE", "DAMAGE_CLAIM"
    ] = Field(default="CONDITION_AND_VALUATION", description="Closed wire enum.")
    due_date: str = Field(default="", description="Target completion date, America/New_York.")
    ordered_at: str = Field(default="", description="ISO 8601 UTC export timestamp.")


class Finding(BaseModel):
    """One survey finding on a report."""

    finding_code: str = Field(default="", description="Opaque finding code.")
    severity: Literal["REQUIRED", "RECOMMENDED", "ADVISORY"] = Field(
        default="ADVISORY", description="Closed severity enum."
    )
    note: str = Field(default="", description="Free-text note from the surveyor.")


class SurveyReportRevision(BaseModel):
    """Imported immutable survey report revision."""

    survey_report_id: str = Field(default="", description="SR-YYYY-#### business key.")
    revision: int = Field(default=1, ge=1, description="Integer revision starting at 1.")
    previous_revision: Optional[int] = Field(
        default=None, description="null for revision 1, else revision - 1."
    )
    survey_order_id: str = Field(default="", description="Held survey order fulfilled.")
    survey_order_revision: int = Field(
        default=1, ge=1, description="Revision of the held survey order fulfilled."
    )
    policy_id: str = Field(default="", description="Policy matching the survey order.")
    vessel_id: str = Field(default="", description="Vessel matching the survey order.")
    survey_date: str = Field(default="", description="Inspection date, America/New_York.")
    overall_condition: Literal["EXCELLENT", "GOOD", "FAIR", "POOR"] = Field(
        default="GOOD", description="Closed overall-condition enum."
    )
    market_value_cents: int = Field(
        default=0, ge=0, description="Integer count of US cents; nonnegative."
    )
    recommendation: Literal["BIND", "BIND_WITH_REQUIREMENTS", "DECLINE"] = Field(
        default="BIND", description="Closed surveyor recommendation enum."
    )
    findings: List[Finding] = Field(default_factory=list, description="Survey findings.")
    surveyor_license: str = Field(default="", description="Opaque surveyor license id.")
    finalized_at: str = Field(default="", description="ISO 8601 UTC finalization timestamp.")
    received_at: str = Field(default="", description="Local import timestamp, ISO 8601 UTC.")
    late: bool = Field(
        default=False,
        description="True when received_at's local date is after the order's due_date.",
    )


class CoverageConfirmationDraft(BaseModel):
    """Pending local coverage confirmation or withdrawal draft."""

    coverage_confirmation_id: str = Field(default="", description="CC-YYYY-#### business key.")
    state: Literal["DRAFT"] = Field(default="DRAFT", description="Always DRAFT.")
    policy_id: str = Field(default="", description="Held policy selected.")
    vessel_id: str = Field(default="", description="Derived from the selected policy.")
    owner_id: str = Field(default="", description="Derived from the selected policy.")
    status: Literal[
        "BOUND", "BOUND_WITH_REQUIREMENTS", "DECLINED", "WITHDRAWN"
    ] = Field(default="BOUND", description="Closed coverage-status enum.")
    effective_date: str = Field(default="", description="Inclusive renewal-term start date.")
    expiration_date: str = Field(default="", description="Inclusive renewal-term end date.")
    annual_premium_cents: int = Field(
        default=0, ge=0, description="Integer count of US cents; nonnegative."
    )
    survey_report_id: str = Field(default="", description="Relied-on survey report.")
    survey_report_revision: int = Field(
        default=0, ge=0, description="Revision of the relied-on survey report."
    )


class CoverageConfirmationRevision(BaseModel):
    """Exported immutable coverage confirmation revision."""

    coverage_confirmation_id: str = Field(default="", description="CC-YYYY-#### business key.")
    revision: int = Field(default=1, ge=1, description="Integer revision starting at 1.")
    previous_revision: Optional[int] = Field(
        default=None, description="null for revision 1, else revision - 1."
    )
    policy_id: str = Field(default="", description="Held policy whose renewal is authorized.")
    vessel_id: str = Field(default="", description="Insured vessel matching the policy.")
    owner_id: str = Field(default="", description="Named owner matching the policy.")
    status: Literal[
        "BOUND", "BOUND_WITH_REQUIREMENTS", "DECLINED", "WITHDRAWN"
    ] = Field(default="BOUND", description="Closed coverage-status enum.")
    effective_date: str = Field(default="", description="Inclusive renewal-term start date.")
    expiration_date: str = Field(default="", description="Inclusive renewal-term end date.")
    annual_premium_cents: int = Field(
        default=0, ge=0, description="Integer count of US cents; nonnegative."
    )
    survey_report_id: str = Field(default="", description="Relied-on survey report.")
    survey_report_revision: int = Field(
        default=1, ge=1, description="Revision of the relied-on survey report."
    )
    issued_at: str = Field(default="", description="ISO 8601 UTC export timestamp.")


class MainModel(BaseModel):
    """Complete NorthReefMarine state; yields a valid state from ``{}``."""

    current_time: str = Field(
        default="2026-04-06T12:00:00+00:00",
        description="Desk clock; ISO 8601 timestamp with UTC offset.",
    )
    policies: Dict[str, Policy] = Field(
        default_factory=dict, description="Held policies keyed by policy_id."
    )
    vessel_references: Dict[str, VesselReference] = Field(
        default_factory=dict, description="Read-only shared vessel rows keyed by vessel_id."
    )
    survey_order_drafts: Dict[str, SurveyOrderDraft] = Field(
        default_factory=dict, description="Pending survey-order drafts keyed by survey_order_id."
    )
    survey_orders: Dict[str, SurveyOrder] = Field(
        default_factory=dict, description="Exported survey orders keyed by survey_order_id."
    )
    survey_report_revisions: Dict[str, SurveyReportRevision] = Field(
        default_factory=dict,
        description="Imported survey report revisions keyed by '<survey_report_id>#<revision>'.",
    )
    coverage_confirmation_drafts: Dict[str, CoverageConfirmationDraft] = Field(
        default_factory=dict,
        description="Pending coverage drafts keyed by coverage_confirmation_id.",
    )
    coverage_confirmation_revisions: Dict[str, CoverageConfirmationRevision] = Field(
        default_factory=dict,
        description=(
            "Exported coverage confirmation revisions keyed by "
            "'<coverage_confirmation_id>#<revision>'."
        ),
    )


DATABASE_SCHEMA = [
    Policy,
    VesselReference,
    SurveyOrderDraft,
    SurveyOrder,
    Finding,
    SurveyReportRevision,
    CoverageConfirmationDraft,
    CoverageConfirmationRevision,
    MainModel,
]


# ---------------------------------------------------------------------------
# Authoring validation
# ---------------------------------------------------------------------------

def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Guard domain invariants for Seed/Advance authoring. Does not mutate."""

    policies = after.get("policies") or {}
    vessels = after.get("vessel_references") or {}
    orders = after.get("survey_orders") or {}

    for key, policy in policies.items():
        pid = policy.get("policy_id") or key
        if pid != key:
            raise ValueError(
                f"policies[{key}].policy_id is '{pid}'; the field must equal its key '{key}'."
            )
        vessel = vessels.get(policy.get("vessel_id"))
        if vessel is not None and vessel.get("owner_id") != policy.get("owner_id"):
            raise ValueError(
                f"policies[{key}].owner_id is '{policy.get('owner_id')}' but vessel "
                f"'{policy.get('vessel_id')}' is owned by '{vessel.get('owner_id')}'; "
                f"the policy owner must equal the vessel owner '{vessel.get('owner_id')}'."
            )
        try:
            effective = _calendar_date(policy.get("effective_date", ""))
            expiration = _calendar_date(policy.get("expiration_date", ""))
        except Exception:
            raise ValueError(
                f"policies[{key}] needs real YYYY-MM-DD effective_date and "
                f"expiration_date values."
            )
        if expiration < effective:
            raise ValueError(
                f"policies[{key}].expiration_date '{policy.get('expiration_date')}' precedes "
                f"effective_date '{policy.get('effective_date')}'; the expiration must be on "
                f"or after the effective date."
            )

    for key, order in orders.items():
        oid = order.get("survey_order_id") or key
        if oid != key:
            raise ValueError(
                f"survey_orders[{key}].survey_order_id is '{oid}'; it must equal its key '{key}'."
            )
        policy = policies.get(order.get("policy_id"))
        if policy is None:
            raise ValueError(
                f"survey_orders[{key}].policy_id '{order.get('policy_id')}' is not a held "
                f"policy; use one of {sorted(policies)}."
            )
        if order.get("vessel_id") != policy.get("vessel_id"):
            raise ValueError(
                f"survey_orders[{key}].vessel_id is '{order.get('vessel_id')}' but policy "
                f"'{policy.get('policy_id')}' insures '{policy.get('vessel_id')}'; set "
                f"vessel_id to '{policy.get('vessel_id')}'."
            )
        if order.get("owner_id") != policy.get("owner_id"):
            raise ValueError(
                f"survey_orders[{key}].owner_id is '{order.get('owner_id')}' but policy "
                f"'{policy.get('policy_id')}' names '{policy.get('owner_id')}'; set owner_id "
                f"to '{policy.get('owner_id')}'."
            )

    seen_reports = {}
    for key, report in (after.get("survey_report_revisions") or {}).items():
        rid = report.get("survey_report_id", "")
        pair = (rid, report.get("revision"))
        if pair in seen_reports:
            raise ValueError(
                f"survey_report_revisions[{key}] repeats survey_report_id '{rid}' revision "
                f"{report.get('revision')}, also stored under '{seen_reports[pair]}'; keep "
                f"exactly one row per survey_report_id and revision."
            )
        seen_reports[pair] = key
        order = orders.get(report.get("survey_order_id"))
        if order is None:
            raise ValueError(
                f"survey_report_revisions[{key}].survey_order_id "
                f"'{report.get('survey_order_id')}' is not an exported survey order; use one "
                f"of {sorted(orders)}."
            )
        if report.get("policy_id") != order.get("policy_id"):
            raise ValueError(
                f"survey_report_revisions[{key}].policy_id is '{report.get('policy_id')}' but "
                f"survey order '{order.get('survey_order_id')}' names "
                f"'{order.get('policy_id')}'."
            )
        if report.get("vessel_id") != order.get("vessel_id"):
            raise ValueError(
                f"survey_report_revisions[{key}].vessel_id is '{report.get('vessel_id')}' but "
                f"survey order '{order.get('survey_order_id')}' names "
                f"'{order.get('vessel_id')}'."
            )

    seen_confs = {}
    for key, conf in (after.get("coverage_confirmation_revisions") or {}).items():
        cid = conf.get("coverage_confirmation_id", "")
        pair = (cid, conf.get("revision"))
        if pair in seen_confs:
            raise ValueError(
                f"coverage_confirmation_revisions[{key}] repeats coverage_confirmation_id "
                f"'{cid}' revision {conf.get('revision')}, also stored under "
                f"'{seen_confs[pair]}'; keep exactly one row per business ID and revision."
            )
        seen_confs[pair] = key
        policy = policies.get(conf.get("policy_id"))
        if policy is None:
            raise ValueError(
                f"coverage_confirmation_revisions[{key}].policy_id "
                f"'{conf.get('policy_id')}' is not a held policy; use one of {sorted(policies)}."
            )
        if conf.get("vessel_id") != policy.get("vessel_id"):
            raise ValueError(
                f"coverage_confirmation_revisions[{key}].vessel_id is "
                f"'{conf.get('vessel_id')}' but policy '{policy.get('policy_id')}' insures "
                f"'{policy.get('vessel_id')}'."
            )
        if conf.get("owner_id") != policy.get("owner_id"):
            raise ValueError(
                f"coverage_confirmation_revisions[{key}].owner_id is "
                f"'{conf.get('owner_id')}' but policy '{policy.get('policy_id')}' names "
                f"'{policy.get('owner_id')}'."
            )
        try:
            effective = _calendar_date(conf.get("effective_date", ""))
            expiration = _calendar_date(conf.get("expiration_date", ""))
        except Exception:
            raise ValueError(
                f"coverage_confirmation_revisions[{key}] needs real YYYY-MM-DD "
                f"effective_date and expiration_date values."
            )
        if expiration <= effective:
            raise ValueError(
                f"coverage_confirmation_revisions[{key}].expiration_date "
                f"'{conf.get('expiration_date')}' must be after effective_date "
                f"'{conf.get('effective_date')}'."
            )


# ---------------------------------------------------------------------------
# Helpers shared by tools
# ---------------------------------------------------------------------------

def _now(config: MainModel) -> datetime:
    return _parse_state_clock(config.current_time)


def _local_today(config: MainModel) -> date:
    return _eastern_date_of(_now(config))


def _require_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise ToolError(
            "INVALID_ARGUMENT", f"{field} must be a string.", field
        )
    if value.strip() == "":
        raise ToolError("INVALID_ARGUMENT", f"{field} must not be empty.", field)
    return value


def _require_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be an integer; got {type(value).__name__}.",
            field,
        )
    if minimum is not None and value < minimum:
        raise ToolError(
            "INVALID_ARGUMENT", f"{field} must be at least {minimum}.", field
        )
    return value


def _require_enum(value, field: str, allowed) -> str:
    if not isinstance(value, str):
        raise ToolError(
            "INVALID_ARGUMENT", f"{field} must be a string.", field
        )
    if value not in allowed:
        raise ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be one of {list(allowed)}; got '{value}'.",
            field,
        )
    return value


def _current_report(config: MainModel, report_id: str) -> Optional[SurveyReportRevision]:
    revisions = [
        r
        for r in config.survey_report_revisions.values()
        if r.survey_report_id == report_id
    ]
    if not revisions:
        return None
    return max(revisions, key=lambda r: r.revision)


def _report_by_key(
    config: MainModel, report_id: str, revision: int
) -> Optional[SurveyReportRevision]:
    direct = config.survey_report_revisions.get(f"{report_id}#{revision}")
    if direct is not None:
        return direct
    for row in config.survey_report_revisions.values():
        if row.survey_report_id == report_id and row.revision == revision:
            return row
    return None


def _current_coverage(
    config: MainModel, confirmation_id: str
) -> Optional[CoverageConfirmationRevision]:
    revisions = [
        r
        for r in config.coverage_confirmation_revisions.values()
        if r.coverage_confirmation_id == confirmation_id
    ]
    if not revisions:
        return None
    return max(revisions, key=lambda r: r.revision)


def _coverage_revisions(
    config: MainModel, confirmation_id: str
) -> List[CoverageConfirmationRevision]:
    rows = [
        r
        for r in config.coverage_confirmation_revisions.values()
        if r.coverage_confirmation_id == confirmation_id
    ]
    return sorted(rows, key=lambda r: r.revision)


def _allowed_survey_ids(config: MainModel) -> List[str]:
    """Every survey-order business ID already taken (draft or exported)."""
    ids = set(config.survey_orders)
    ids.update(config.survey_order_drafts)
    return sorted(ids)


def _allowed_cc_ids(config: MainModel) -> List[str]:
    ids = set(config.coverage_confirmation_revisions)
    for rev in config.coverage_confirmation_revisions.values():
        ids.add(rev.coverage_confirmation_id)
    ids.update(config.coverage_confirmation_drafts)
    return sorted(ids)


def _next_sequence(config: MainModel, prefix: str, taken) -> str:
    year = _local_today(config).year
    used: List[int] = []
    pattern = re.compile(r"^%s-%d-(\d{4})$" % (re.escape(prefix), year))
    for ident in taken:
        match = pattern.match(ident)
        if match:
            used.append(int(match.group(1)))
    next_num = 1
    while next_num in used:
        next_num += 1
    return f"{prefix}-{year}-{next_num:04d}"


def _survey_order_wire(order: SurveyOrder) -> dict:
    return {
        "survey_order_id": order.survey_order_id,
        "revision": order.revision,
        "previous_revision": order.previous_revision,
        "policy_id": order.policy_id,
        "vessel_id": order.vessel_id,
        "owner_id": order.owner_id,
        "survey_type": order.survey_type,
        "due_date": order.due_date,
        "ordered_at": order.ordered_at,
    }


def _survey_draft_view(draft: SurveyOrderDraft) -> dict:
    return {
        "survey_order_id": draft.survey_order_id,
        "state": "DRAFT",
        "policy_id": draft.policy_id,
        "vessel_id": draft.vessel_id,
        "owner_id": draft.owner_id,
        "survey_type": draft.survey_type,
        "due_date": draft.due_date,
    }


def _survey_report_wire(report: SurveyReportRevision) -> dict:
    return {
        "survey_report_id": report.survey_report_id,
        "revision": report.revision,
        "previous_revision": report.previous_revision,
        "survey_order_id": report.survey_order_id,
        "survey_order_revision": report.survey_order_revision,
        "policy_id": report.policy_id,
        "vessel_id": report.vessel_id,
        "survey_date": report.survey_date,
        "overall_condition": report.overall_condition,
        "market_value_cents": report.market_value_cents,
        "recommendation": report.recommendation,
        "findings": [
            {"finding_code": f.finding_code, "severity": f.severity, "note": f.note}
            for f in report.findings
        ],
        "surveyor_license": report.surveyor_license,
        "finalized_at": report.finalized_at,
    }


def _coverage_wire(conf: CoverageConfirmationRevision) -> dict:
    return {
        "coverage_confirmation_id": conf.coverage_confirmation_id,
        "revision": conf.revision,
        "previous_revision": conf.previous_revision,
        "policy_id": conf.policy_id,
        "vessel_id": conf.vessel_id,
        "owner_id": conf.owner_id,
        "status": conf.status,
        "effective_date": conf.effective_date,
        "expiration_date": conf.expiration_date,
        "annual_premium_cents": conf.annual_premium_cents,
        "survey_report_id": conf.survey_report_id,
        "survey_report_revision": conf.survey_report_revision,
        "issued_at": conf.issued_at,
    }


def _coverage_draft_view(draft: CoverageConfirmationDraft) -> dict:
    return {
        "coverage_confirmation_id": draft.coverage_confirmation_id,
        "state": "DRAFT",
        "policy_id": draft.policy_id,
        "vessel_id": draft.vessel_id,
        "owner_id": draft.owner_id,
        "status": draft.status,
        "effective_date": draft.effective_date,
        "expiration_date": draft.expiration_date,
        "annual_premium_cents": draft.annual_premium_cents,
        "survey_report_id": draft.survey_report_id,
        "survey_report_revision": draft.survey_report_revision,
    }


def _report_supports(
    config: MainModel,
    policy_id: str,
    vessel_id: str,
    report_id: str,
    report_revision: int,
) -> SurveyReportRevision:
    """Validate that a report revision is usable evidence for policy/vessel."""
    report = _report_by_key(config, report_id, report_revision)
    if report is None:
        available = sorted(
            f"{r.survey_report_id}#{r.revision}"
            for r in config.survey_report_revisions.values()
            if r.survey_report_id == report_id
        )
        raise ToolError(
            "SURVEY_REPORT_NOT_FOUND",
            f"No held survey report revision matches survey_report_id '{report_id}' "
            f"revision {report_revision}."
            + (f" Held revisions: {available}." if available else " None are held."),
            "survey_report_id",
        )
    current = _current_report(config, report_id)
    if current is not None and current.revision != report_revision:
        raise ToolError(
            "SURVEY_REPORT_NOT_CURRENT",
            f"Survey report '{report_id}' revision {report_revision} is not current; "
            f"revision {current.revision} is the highest revision held. Rely on revision "
            f"{current.revision}.",
            "survey_report_revision",
        )
    order = config.survey_orders.get(report.survey_order_id)
    if order is None or order.revision != report.survey_order_revision:
        raise ToolError(
            "SURVEY_ORDER_MISMATCH",
            f"Survey report '{report_id}' revision {report_revision} cites survey order "
            f"'{report.survey_order_id}' revision {report.survey_order_revision}, which this "
            f"desk does not hold as an exported order.",
            "survey_report_id",
        )
    if order.policy_id != policy_id or order.vessel_id != vessel_id:
        raise ToolError(
            "SURVEY_ORDER_MISMATCH",
            f"Survey report '{report_id}' revision {report_revision} fulfils survey order "
            f"'{order.survey_order_id}' for policy '{order.policy_id}' / vessel "
            f"'{order.vessel_id}', not policy '{policy_id}' / vessel '{vessel_id}'.",
            "survey_report_id",
        )
    return report


def _underwriting_conflict(
    status: str, report: SurveyReportRevision
) -> Optional[tuple]:
    """Return (code, message) when the status contradicts the report evidence."""
    recommendation = report.recommendation
    has_required = any(f.severity == "REQUIRED" for f in report.findings)
    if status in ("BOUND", "BOUND_WITH_REQUIREMENTS") and recommendation == "DECLINE":
        return (
            "COVERAGE_EVIDENCE_CONFLICT",
            f"status '{status}' cannot be exported against the current survey report "
            f"'{report.survey_report_id}' revision {report.revision}, whose recommendation is "
            f"DECLINE; export DECLINED or obtain a later report.",
        )
    if status == "BOUND" and recommendation == "BIND_WITH_REQUIREMENTS":
        return (
            "COVERAGE_EVIDENCE_CONFLICT",
            f"status BOUND cannot be exported against the current survey report "
            f"'{report.survey_report_id}' revision {report.revision}, whose recommendation is "
            f"BIND_WITH_REQUIREMENTS; export BOUND_WITH_REQUIREMENTS.",
        )
    if status == "BOUND" and has_required:
        return (
            "COVERAGE_EVIDENCE_CONFLICT",
            f"status BOUND cannot be exported against the current survey report "
            f"'{report.survey_report_id}' revision {report.revision}, which carries at least "
            f"one REQUIRED finding; export BOUND_WITH_REQUIREMENTS.",
        )
    return None


def _validate_new_confirmation_id(config: MainModel, confirmation_id: str) -> None:
    """A new business ID must be unused by any revision or draft."""
    if not CC_PATTERN.match(confirmation_id):
        raise ToolError(
            "INVALID_ID",
            f"coverage_confirmation_id must match CC-YYYY-####; got '{confirmation_id}'.",
            "coverage_confirmation_id",
        )
    if _coverage_revisions(config, confirmation_id):
        raise ToolError(
            "COVERAGE_ID_IN_USE",
            f"Coverage confirmation '{confirmation_id}' already has exported revisions; "
            f"prepare a withdrawal draft instead of a new confirmation under that ID.",
            "coverage_confirmation_id",
        )


def _open_confirmation_for_policy(
    config: MainModel, policy_id: str, exclude_id: Optional[str] = None
) -> Optional[CoverageConfirmationRevision]:
    """Current non-WITHDRAWN confirmation for a policy, if any."""
    for rev in config.coverage_confirmation_revisions.values():
        if rev.policy_id != policy_id:
            continue
        if exclude_id is not None and rev.coverage_confirmation_id == exclude_id:
            continue
        current = _current_coverage(config, rev.coverage_confirmation_id)
        if current is None:
            continue
        if current.revision != rev.revision:
            continue
        if current.status != "WITHDRAWN":
            return current
    return None


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class NorthReefMarine:
    """Marine underwriting desk for Sable Point Harbor renewals."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        if not self.config.policies:
            self.config.policies = {
                "POL-2026-4412": Policy(
                    policy_id="POL-2026-4412",
                    vessel_id="VSL-0107",
                    owner_id="OWN-0231",
                    effective_date="2025-06-01",
                    expiration_date="2026-05-31",
                )
            }
        if not self.config.vessel_references:
            self.config.vessel_references = {
                "VSL-0107": VesselReference(
                    vessel_id="VSL-0107",
                    vessel_name="Aster",
                    vessel_length_ft=32.5,
                    owner_id="OWN-0231",
                    home_slip="B-14",
                ),
                "VSL-0114": VesselReference(
                    vessel_id="VSL-0114",
                    vessel_name="Gull",
                    vessel_length_ft=27.0,
                    owner_id="OWN-0288",
                    home_slip="C-06",
                ),
            }
        if not self.config.survey_orders:
            self.config.survey_orders = {
                "SO-2026-0003": SurveyOrder(
                    survey_order_id="SO-2026-0003",
                    revision=1,
                    previous_revision=None,
                    policy_id="POL-2026-4412",
                    vessel_id="VSL-0107",
                    owner_id="OWN-0231",
                    survey_type="CONDITION_AND_VALUATION",
                    due_date="2026-05-01",
                    ordered_at="2026-04-02T15:00:00Z",
                )
            }

    # -- internal helpers ---------------------------------------------------

    def _fail(self, code: str, message: str, field: Optional[str] = None, **extra):
        return _refuse(code, message, field, **extra)

    def _policy_or_fail(self, policy_id) -> Policy:
        pid = _require_text(policy_id, "policy_id")
        policy = self.config.policies.get(pid)
        if policy is None:
            raise ToolError(
                "POLICY_NOT_FOUND",
                f"No held policy matches policy_id '{pid}'. Held policies: "
                f"{sorted(self.config.policies)}.",
                "policy_id",
            )
        return policy

    # -- policy readback ----------------------------------------------------

    @tool
    def list_policies(self) -> dict:
        """List every policy held by the underwriting desk.

        Returns:
            dict: `items` holds one entry per held policy with `policy_id`,
            `vessel_id`, `owner_id`, `effective_date` and `expiration_date`;
            `count` is the number of entries. Read-only.
        """
        items = []
        for policy in sorted(
            self.config.policies.values(), key=lambda p: p.policy_id
        ):
            items.append(
                {
                    "policy_id": policy.policy_id,
                    "vessel_id": policy.vessel_id,
                    "owner_id": policy.owner_id,
                    "effective_date": policy.effective_date,
                    "expiration_date": policy.expiration_date,
                }
            )
        return {"items": items, "count": len(items)}

    @tool
    def get_policy(self, policy_id: str) -> dict:
        """Read one held policy with its vessel details and related record IDs.

        Args:
            policy_id: Policy business key from `list_policies`, e.g. POL-2026-4412.

        Returns:
            dict: Policy fields plus `vessel_name`, `vessel_length_ft`, `home_slip`,
            `survey_order_ids`, `coverage_confirmation_ids`,
            `pending_survey_order_draft_ids` and
            `pending_coverage_confirmation_draft_ids`. Read-only.
        """
        try:
            policy = self._policy_or_fail(policy_id)
        except ToolError as exc:
            return exc.payload

        vessel = self.config.vessel_references.get(policy.vessel_id)
        survey_order_ids = sorted(
            o.survey_order_id
            for o in self.config.survey_orders.values()
            if o.policy_id == policy.policy_id
        )
        coverage_ids = sorted(
            {
                r.coverage_confirmation_id
                for r in self.config.coverage_confirmation_revisions.values()
                if r.policy_id == policy.policy_id
            }
        )
        pending_survey = sorted(
            d.survey_order_id
            for d in self.config.survey_order_drafts.values()
            if d.policy_id == policy.policy_id
        )
        pending_cov = sorted(
            d.coverage_confirmation_id
            for d in self.config.coverage_confirmation_drafts.values()
            if d.policy_id == policy.policy_id
        )
        return {
            "policy_id": policy.policy_id,
            "vessel_id": policy.vessel_id,
            "owner_id": policy.owner_id,
            "effective_date": policy.effective_date,
            "expiration_date": policy.expiration_date,
            "vessel_name": vessel.vessel_name if vessel else "",
            "vessel_length_ft": vessel.vessel_length_ft if vessel else 0.0,
            "home_slip": vessel.home_slip if vessel else "",
            "survey_order_ids": survey_order_ids,
            "coverage_confirmation_ids": coverage_ids,
            "pending_survey_order_draft_ids": pending_survey,
            "pending_coverage_confirmation_draft_ids": pending_cov,
        }

    # -- survey order drafts ------------------------------------------------

    @tool
    def create_survey_order_draft(
        self,
        policy_id: str,
        survey_type: Literal[
            "CONDITION_AND_VALUATION", "PRE_PURCHASE", "DAMAGE_CLAIM"
        ],
        due_date: str,
        survey_order_id: Optional[str] = None,
    ) -> dict:
        """Save an unexported survey-order draft for a held policy.

        Args:
            policy_id: Held policy key from `list_policies` or `get_policy`.
            survey_type: One of CONDITION_AND_VALUATION, PRE_PURCHASE, DAMAGE_CLAIM.
            due_date: Target completion date, YYYY-MM-DD in America/New_York; must not
                precede the desk's current local date.
            survey_order_id: Optional SO-YYYY-#### key. Omit to auto-assign the lowest
                unused key for the current year.

        Returns:
            dict: The stored draft with `survey_order_id`, `state` DRAFT,
            `policy_id`, derived `vessel_id` and `owner_id`, `survey_type`, `due_date`.
        """
        try:
            policy = self._policy_or_fail(policy_id)
            stype = _require_enum(survey_type, "survey_type", SURVEY_TYPES)
            due = _parse_calendar_date(due_date, "due_date")
            today = _local_today(self.config)
            if _calendar_date(due) < today:
                raise ToolError(
                    "INVALID_DATE",
                    f"due_date '{due}' precedes the desk's current America/New_York date "
                    f"'{today.isoformat()}'; supply a due date on or after it.",
                    "due_date",
                )
            taken = _allowed_survey_ids(self.config)
            if survey_order_id is None:
                assigned = _next_sequence(self.config, "SO", taken)
            else:
                assigned = _require_text(survey_order_id, "survey_order_id")
                if not SO_PATTERN.match(assigned):
                    raise ToolError(
                        "INVALID_ID",
                        f"survey_order_id must match SO-YYYY-####; got '{assigned}'.",
                        "survey_order_id",
                    )
                if assigned in taken:
                    raise ToolError(
                        "SURVEY_ORDER_ID_IN_USE",
                        f"survey_order_id '{assigned}' is already used by an exported order or "
                        f"a pending draft; omit the argument to auto-assign the next free key.",
                        "survey_order_id",
                    )
            draft = SurveyOrderDraft(
                survey_order_id=assigned,
                state="DRAFT",
                policy_id=policy.policy_id,
                vessel_id=policy.vessel_id,
                owner_id=policy.owner_id,
                survey_type=stype,
                due_date=due,
            )
            if assigned in self.config.survey_order_drafts:
                raise ToolError(
                    "SURVEY_ORDER_DRAFT_EXISTS",
                    f"A pending draft already exists for survey_order_id '{assigned}'; "
                    f"discard it before preparing a replacement.",
                    "survey_order_id",
                )
            self.config.survey_order_drafts[assigned] = draft
            return _survey_draft_view(draft)
        except ToolError as exc:
            return exc.payload

    @tool
    def discard_survey_order_draft(self, survey_order_id: str) -> dict:
        """Discard an unexported survey-order draft without sending it.

        Args:
            survey_order_id: Draft key from `create_survey_order_draft` or
                `list_survey_orders`.

        Returns:
            dict: `survey_order_id` and `state` DISCARDED. The unexported business ID
            becomes available for reuse; exported orders are never affected.
        """
        try:
            oid = _require_text(survey_order_id, "survey_order_id")
            draft = self.config.survey_order_drafts.get(oid)
            if draft is None:
                if oid in self.config.survey_orders:
                    raise ToolError(
                        "SURVEY_ORDER_ALREADY_EXPORTED",
                        f"survey_order_id '{oid}' is already exported and immutable; only a "
                        f"pending DRAFT can be discarded.",
                        "survey_order_id",
                    )
                raise ToolError(
                    "SURVEY_ORDER_DRAFT_NOT_FOUND",
                    f"No pending draft matches survey_order_id '{oid}'. Pending drafts: "
                    f"{sorted(self.config.survey_order_drafts)}.",
                    "survey_order_id",
                )
            del self.config.survey_order_drafts[oid]
            return {"survey_order_id": oid, "state": "DISCARDED"}
        except ToolError as exc:
            return exc.payload

    @tool
    def export_survey_order(self, survey_order_id: str) -> dict:
        """Export a pending survey-order draft to KeelLineSurvey as revision 1.

        Args:
            survey_order_id: Pending draft key from `create_survey_order_draft` or
                `list_survey_orders`.

        Returns:
            dict: The exported wire with `survey_order_id`, `revision`,
            `previous_revision`, `policy_id`, `vessel_id`, `owner_id`, `survey_type`,
            `due_date` and `ordered_at`. The draft is removed and the order is immutable.
        """
        try:
            oid = _require_text(survey_order_id, "survey_order_id")
            draft = self.config.survey_order_drafts.get(oid)
            if draft is None:
                if oid in self.config.survey_orders:
                    raise ToolError(
                        "SURVEY_ORDER_ALREADY_EXPORTED",
                        f"survey_order_id '{oid}' already has an exported revision; exported "
                        f"orders are immutable and this scope creates no later revision.",
                        "survey_order_id",
                    )
                raise ToolError(
                    "SURVEY_ORDER_DRAFT_NOT_FOUND",
                    f"No pending draft matches survey_order_id '{oid}'. Pending drafts: "
                    f"{sorted(self.config.survey_order_drafts)}.",
                    "survey_order_id",
                )
            policy = self.config.policies.get(draft.policy_id)
            if policy is None:
                raise ToolError(
                    "POLICY_NOT_FOUND",
                    f"Draft '{oid}' cites policy '{draft.policy_id}', which this desk does not "
                    f"hold. Discard the draft and start again.",
                    "policy_id",
                )
            if policy.vessel_id != draft.vessel_id or policy.owner_id != draft.owner_id:
                raise ToolError(
                    "POLICY_MISMATCH",
                    f"Draft '{oid}' carries vessel '{draft.vessel_id}' / owner "
                    f"'{draft.owner_id}' but policy '{policy.policy_id}' insures "
                    f"'{policy.vessel_id}' / '{policy.owner_id}'. Discard and re-create it.",
                    "policy_id",
                )
            today = _local_today(self.config)
            if _calendar_date(draft.due_date) < today:
                raise ToolError(
                    "INVALID_DATE",
                    f"Draft '{oid}' due_date '{draft.due_date}' now precedes the desk's "
                    f"current local date '{today.isoformat()}'; discard it and prepare a "
                    f"draft with a due date on or after that date.",
                    "due_date",
                )
            now = _now(self.config)
            order = SurveyOrder(
                survey_order_id=oid,
                revision=1,
                previous_revision=None,
                policy_id=policy.policy_id,
                vessel_id=policy.vessel_id,
                owner_id=policy.owner_id,
                survey_type=draft.survey_type,
                due_date=draft.due_date,
                ordered_at=_clock_wire(now),
            )
            if oid in self.config.survey_orders:
                raise ToolError(
                    "SURVEY_ORDER_ALREADY_EXPORTED",
                    f"survey_order_id '{oid}' already has an exported revision.",
                    "survey_order_id",
                )
            # Build candidate state, validate, then install.
            candidate = self.config.model_copy(deep=True)
            del candidate.survey_order_drafts[oid]
            candidate.survey_orders[oid] = order
            MainModel(**candidate.model_dump())
            self.config = candidate
            return _survey_order_wire(order)
        except ToolError as exc:
            return exc.payload

    @tool
    def list_survey_orders(
        self,
        policy_id: Optional[str] = None,
        state: Optional[Literal["DRAFT", "EXPORTED"]] = None,
    ) -> dict:
        """List survey-order drafts and exported orders, optionally filtered.

        Args:
            policy_id: Optional held policy key to filter related survey orders.
            state: Optional DRAFT or EXPORTED; omit to return both.

        Returns:
            dict: `items` sorted by `survey_order_id`; drafts carry `state` DRAFT and
            exported orders carry every wire key plus `state` EXPORTED. `count` is the
            number of items. Read-only.
        """
        try:
            if policy_id is not None:
                pid = _require_text(policy_id, "policy_id")
            else:
                pid = None
            if state is not None:
                wanted = _require_enum(state, "state", ("DRAFT", "EXPORTED"))
            else:
                wanted = None
        except ToolError as exc:
            return exc.payload

        items = []
        if wanted in (None, "DRAFT"):
            for draft in sorted(
                self.config.survey_order_drafts.values(),
                key=lambda d: d.survey_order_id,
            ):
                if pid is not None and draft.policy_id != pid:
                    continue
                items.append(_survey_draft_view(draft))
        if wanted in (None, "EXPORTED"):
            for order in sorted(
                self.config.survey_orders.values(), key=lambda o: o.survey_order_id
            ):
                if pid is not None and order.policy_id != pid:
                    continue
                view = _survey_order_wire(order)
                view["state"] = "EXPORTED"
                items.append(view)
        items.sort(key=lambda item: item["survey_order_id"])
        return {"items": items, "count": len(items)}

    # -- survey report import ----------------------------------------------

    @tool
    def import_survey_report(
        self,
        survey_report_id: str,
        revision: int,
        previous_revision: Optional[int],
        survey_order_id: str,
        survey_order_revision: int,
        policy_id: str,
        vessel_id: str,
        survey_date: str,
        overall_condition: Literal["EXCELLENT", "GOOD", "FAIR", "POOR"],
        market_value_cents: int,
        recommendation: Literal["BIND", "BIND_WITH_REQUIREMENTS", "DECLINE"],
        findings: list,
        surveyor_license: str,
        finalized_at: str,
    ) -> dict:
        """Receive a versioned survey report from KeelLineSurvey.

        Args:
            survey_report_id: Business key in SR-YYYY-#### format.
            revision: Integer revision starting at 1.
            previous_revision: null for revision 1; otherwise revision - 1 for the same
                survey_report_id. Pass JSON null for revision 1.
            survey_order_id: Held exported survey-order key from `list_survey_orders`.
            survey_order_revision: Revision of that held survey order.
            policy_id: Policy that must match the survey order, e.g. POL-2026-4412.
            vessel_id: Vessel that must match the survey order, e.g. VSL-0107.
            survey_date: Inspection date, YYYY-MM-DD in America/New_York.
            overall_condition: EXCELLENT, GOOD, FAIR or POOR.
            market_value_cents: Integer count of US cents; nonnegative.
            recommendation: BIND, BIND_WITH_REQUIREMENTS or DECLINE.
            findings: List of objects with `finding_code`, `severity` (REQUIRED,
                RECOMMENDED or ADVISORY) and `note`; may be empty.
            surveyor_license: Opaque license identifier from the surveyor.
            finalized_at: ISO 8601 UTC timestamp ending in Z when the report was finalized.

        Returns:
            dict: The received wire keys unchanged. Stored revisions are immutable and
            readable through `list_survey_reports`; the highest revision is current.
        """
        try:
            rid = _require_text(survey_report_id, "survey_report_id")
            if not SR_PATTERN.match(rid):
                raise ToolError(
                    "INVALID_ID",
                    f"survey_report_id must match SR-YYYY-####; got '{rid}'.",
                    "survey_report_id",
                )
            rev = _require_int(revision, "revision", 1)
            if revision == 1:
                if previous_revision is not None:
                    raise ToolError(
                        "INVALID_REVISION",
                        f"Revision 1 of '{rid}' must carry previous_revision null; got "
                        f"{previous_revision!r}.",
                        "previous_revision",
                    )
                prev: Optional[int] = None
            else:
                if previous_revision is None:
                    raise ToolError(
                        "INVALID_REVISION",
                        f"Revision {rev} of '{rid}' must carry previous_revision {rev - 1}; "
                        f"got null.",
                        "previous_revision",
                    )
                prev_val = _require_int(previous_revision, "previous_revision", 1)
                if prev_val != rev - 1:
                    raise ToolError(
                        "INVALID_REVISION",
                        f"Revision {rev} of '{rid}' must carry previous_revision {rev - 1}; "
                        f"got {prev_val}.",
                        "previous_revision",
                    )
                prev = prev_val

            oid = _require_text(survey_order_id, "survey_order_id")
            order = self.config.survey_orders.get(oid)
            if order is None:
                raise ToolError(
                    "SURVEY_ORDER_NOT_FOUND",
                    f"No exported survey order matches survey_order_id '{oid}'. Exported "
                    f"orders: {sorted(self.config.survey_orders)}.",
                    "survey_order_id",
                )
            order_rev = _require_int(survey_order_revision, "survey_order_revision", 1)
            if order_rev != order.revision:
                raise ToolError(
                    "SURVEY_ORDER_REVISION_MISMATCH",
                    f"Survey order '{oid}' is held at revision {order.revision}; "
                    f"survey_order_revision {order_rev} does not exist.",
                    "survey_order_revision",
                )
            pid = _require_text(policy_id, "policy_id")
            vid = _require_text(vessel_id, "vessel_id")
            if pid != order.policy_id:
                raise ToolError(
                    "POLICY_MISMATCH",
                    f"policy_id '{pid}' does not match survey order '{oid}', which cites "
                    f"policy '{order.policy_id}'.",
                    "policy_id",
                )
            if vid != order.vessel_id:
                raise ToolError(
                    "VESSEL_MISMATCH",
                    f"vessel_id '{vid}' does not match survey order '{oid}', which cites "
                    f"vessel '{order.vessel_id}'.",
                    "vessel_id",
                )
            sdate = _parse_calendar_date(survey_date, "survey_date")
            order_local_date = _eastern_date_of(
                _parse_wire_timestamp(order.ordered_at, "ordered_at")
            )
            if _calendar_date(sdate) < order_local_date:
                raise ToolError(
                    "INVALID_DATE",
                    f"survey_date '{sdate}' precedes the survey order's local order date "
                    f"'{order_local_date.isoformat()}'; a report cannot inspect before it was "
                    f"ordered.",
                    "survey_date",
                )
            condition = _require_enum(
                overall_condition, "overall_condition", OVERALL_CONDITIONS
            )
            value_cents = _require_int(
                market_value_cents, "market_value_cents", 0
            )
            rec = _require_enum(recommendation, "recommendation", RECOMMENDATIONS)
            license_id = _require_text(surveyor_license, "surveyor_license")

            if not isinstance(findings, list):
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "findings must be a list of objects; pass [] when there are none.",
                    "findings",
                )
            parsed_findings: List[Finding] = []
            for index, item in enumerate(findings):
                if not isinstance(item, dict):
                    raise ToolError(
                        "INVALID_ARGUMENT",
                        f"findings[{index}] must be an object with finding_code, severity "
                        f"and note.",
                        "findings",
                    )
                extra_keys = set(item) - {"finding_code", "severity", "note"}
                if extra_keys:
                    raise ToolError(
                        "INVALID_ARGUMENT",
                        f"findings[{index}] has unsupported keys {sorted(extra_keys)}; only "
                        f"finding_code, severity and note are accepted.",
                        "findings",
                    )
                for required_key in ("finding_code", "severity", "note"):
                    if required_key not in item:
                        raise ToolError(
                            "INVALID_ARGUMENT",
                            f"findings[{index}] is missing '{required_key}'.",
                            "findings",
                        )
                code = _require_text(
                    item["finding_code"], f"findings[{index}].finding_code"
                )
                severity = _require_enum(
                    item["severity"], f"findings[{index}].severity", SEVERITIES
                )
                if not isinstance(item["note"], str):
                    raise ToolError(
                        "INVALID_ARGUMENT",
                        f"findings[{index}].note must be a string.",
                        "findings",
                    )
                parsed_findings.append(
                    Finding(finding_code=code, severity=severity, note=item["note"])
                )

            finalized = _parse_wire_timestamp(finalized_at, "finalized_at")
            now = _now(self.config)
            if finalized > now:
                raise ToolError(
                    "INVALID_TIMESTAMP",
                    f"finalized_at '{finalized_at}' is after the desk's current time "
                    f"'{_clock_wire(now)}'; a report cannot be finalized in the future.",
                    "finalized_at",
                )
            finalized_local = _eastern_date_of(finalized)
            if finalized_local < _calendar_date(sdate):
                raise ToolError(
                    "INVALID_DATE",
                    f"finalized_at '{finalized_at}' falls on local date "
                    f"'{finalized_local.isoformat()}', before survey_date '{sdate}'.",
                    "finalized_at",
                )

            existing = _report_by_key(self.config, rid, rev)
            if existing is not None:
                if _survey_report_wire(existing) == {
                    "survey_report_id": rid,
                    "revision": rev,
                    "previous_revision": prev,
                    "survey_order_id": oid,
                    "survey_order_revision": order_rev,
                    "policy_id": pid,
                    "vessel_id": vid,
                    "survey_date": sdate,
                    "overall_condition": condition,
                    "market_value_cents": value_cents,
                    "recommendation": rec,
                    "findings": [
                        {
                            "finding_code": f.finding_code,
                            "severity": f.severity,
                            "note": f.note,
                        }
                        for f in parsed_findings
                    ],
                    "surveyor_license": license_id,
                    "finalized_at": finalized_at,
                }:
                    raise ToolError(
                        "DUPLICATE_SURVEY_REPORT",
                        f"Survey report '{rid}' revision {rev} is already held with identical "
                        f"content; nothing was written.",
                        "survey_report_id",
                    )
                raise ToolError(
                    "CONFLICTING_SURVEY_REPORT_REVISION",
                    f"Survey report '{rid}' revision {rev} is already held with different "
                    f"content; a received revision is immutable. Send a later revision "
                    f"{rev + 1} with previous_revision {rev}.",
                    "revision",
                )

            received_local = _eastern_date_of(now)
            late = received_local > _calendar_date(order.due_date)
            stored = SurveyReportRevision(
                survey_report_id=rid,
                revision=rev,
                previous_revision=prev,
                survey_order_id=oid,
                survey_order_revision=order_rev,
                policy_id=pid,
                vessel_id=vid,
                survey_date=sdate,
                overall_condition=condition,
                market_value_cents=value_cents,
                recommendation=rec,
                findings=parsed_findings,
                surveyor_license=license_id,
                finalized_at=finalized_at,
                received_at=_clock_wire(now),
                late=late,
            )
            candidate = self.config.model_copy(deep=True)
            candidate.survey_report_revisions[f"{rid}#{rev}"] = stored
            MainModel(**candidate.model_dump())
            self.config = candidate
            return _survey_report_wire(stored)
        except ToolError as exc:
            return exc.payload

    @tool
    def list_survey_reports(
        self,
        survey_report_id: Optional[str] = None,
        survey_order_id: Optional[str] = None,
        current_only: Optional[bool] = None,
    ) -> dict:
        """List imported survey-report revisions with currentness and late flags.

        Args:
            survey_report_id: Optional SR-YYYY-#### key to return all its revisions.
            survey_order_id: Optional survey-order key to filter fulfilling reports.
            current_only: Optional; defaults to false. When true, return only the
                highest revision held for each survey_report_id.

        Returns:
            dict: `items` sorted by report ID then revision, each retaining every wire
            key plus `received_at`, `is_current` and `late`; `count` is the number of
            items. Unknown filters yield an empty list. Read-only.
        """
        try:
            rid = None
            if survey_report_id is not None:
                rid = _require_text(survey_report_id, "survey_report_id")
            oid = None
            if survey_order_id is not None:
                oid = _require_text(survey_order_id, "survey_order_id")
            if current_only is not None and not isinstance(current_only, bool):
                raise ToolError(
                    "INVALID_ARGUMENT", "current_only must be a boolean.", "current_only"
                )
        except ToolError as exc:
            return exc.payload

        rows = sorted(
            self.config.survey_report_revisions.values(),
            key=lambda r: (r.survey_report_id, r.revision),
        )
        current_map: Dict[str, int] = {}
        for report in rows:
            best = current_map.get(report.survey_report_id)
            if best is None or report.revision > best:
                current_map[report.survey_report_id] = report.revision

        items = []
        for report in rows:
            if rid is not None and report.survey_report_id != rid:
                continue
            if oid is not None and report.survey_order_id != oid:
                continue
            is_current = current_map.get(report.survey_report_id) == report.revision
            if current_only and not is_current:
                continue
            view = _survey_report_wire(report)
            view["received_at"] = report.received_at
            view["is_current"] = is_current
            view["late"] = report.late
            items.append(view)
        return {"items": items, "count": len(items)}

    # -- coverage drafts ----------------------------------------------------

    @tool
    def create_coverage_confirmation_draft(
        self,
        policy_id: str,
        status: Literal["BOUND", "BOUND_WITH_REQUIREMENTS", "DECLINED"],
        effective_date: str,
        expiration_date: str,
        annual_premium_cents: int,
        survey_report_id: str,
        survey_report_revision: int,
        coverage_confirmation_id: Optional[str] = None,
    ) -> dict:
        """Save a pending coverage confirmation or reissue draft from current survey evidence.

        Args:
            policy_id: Held policy key from `list_policies` or `get_policy`.
            status: BOUND, BOUND_WITH_REQUIREMENTS or DECLINED; WITHDRAWN uses
                `create_coverage_withdrawal_draft`.
            effective_date: Inclusive renewal-term start, YYYY-MM-DD in America/New_York.
            expiration_date: Inclusive renewal-term end, YYYY-MM-DD; must be after the
                effective date.
            annual_premium_cents: Integer count of US cents, nonnegative, explicit input.
            survey_report_id: Current survey-report key from `list_survey_reports`.
            survey_report_revision: Revision relied on; must be the current revision.
            coverage_confirmation_id: Optional CC-YYYY-#### key. Omit to auto-assign the
                lowest unused key; supply an unused key for a new confirmation or an
                existing fully WITHDRAWN key to reissue.

        Returns:
            dict: The stored draft with `coverage_confirmation_id`, `state` DRAFT,
            `policy_id`, derived `vessel_id`/`owner_id`, `status`, term dates,
            `annual_premium_cents` and the relied-on `survey_report_id`/revision.
        """
        try:
            policy = self._policy_or_fail(policy_id)
            wanted = _require_enum(status, "status", ("BOUND", "BOUND_WITH_REQUIREMENTS", "DECLINED"))
            effective = _parse_calendar_date(effective_date, "effective_date")
            expiration = _parse_calendar_date(expiration_date, "expiration_date")
            if _calendar_date(expiration) <= _calendar_date(effective):
                raise ToolError(
                    "INVALID_DATE",
                    f"expiration_date '{expiration}' must be after effective_date "
                    f"'{effective}'.",
                    "expiration_date",
                )
            premium = _require_int(
                annual_premium_cents, "annual_premium_cents", 0
            )
            rid = _require_text(survey_report_id, "survey_report_id")
            rrev = _require_int(survey_report_revision, "survey_report_revision", 1)
            report = _report_supports(
                self.config, policy.policy_id, policy.vessel_id, rid, rrev
            )
            conflict = _underwriting_conflict(wanted, report)
            if conflict is not None:
                raise ToolError(
                    conflict[0], conflict[1], "status"
                )

            # Resolve the business ID.
            if coverage_confirmation_id is None:
                assigned = _next_sequence(
                    self.config, "CC", _allowed_cc_ids(self.config)
                )
                _validate_new_confirmation_id(self.config, assigned)
                if assigned in self.config.coverage_confirmation_drafts:
                    raise ToolError(
                        "COVERAGE_DRAFT_EXISTS",
                        f"A pending draft already exists for coverage_confirmation_id "
                        f"'{assigned}'.",
                        "coverage_confirmation_id",
                    )
            else:
                assigned = _require_text(
                    coverage_confirmation_id, "coverage_confirmation_id"
                )
                if not CC_PATTERN.match(assigned):
                    raise ToolError(
                        "INVALID_ID",
                        f"coverage_confirmation_id must match CC-YYYY-####; got "
                        f"'{assigned}'.",
                        "coverage_confirmation_id",
                    )
                history = _coverage_revisions(self.config, assigned)
                if history:
                    current = history[-1]
                    if current.policy_id != policy.policy_id:
                        raise ToolError(
                            "COVERAGE_ID_POLICY_MISMATCH",
                            f"coverage_confirmation_id '{assigned}' was used for policy "
                            f"'{current.policy_id}'; reissue it only for that policy. Open a "
                            f"new business ID for policy '{policy.policy_id}'.",
                            "coverage_confirmation_id",
                        )
                    if current.vessel_id != policy.vessel_id or (
                        current.owner_id != policy.owner_id
                    ):
                        raise ToolError(
                            "COVERAGE_ID_REFERENCE_MISMATCH",
                            f"coverage_confirmation_id '{assigned}' names vessel "
                            f"'{current.vessel_id}' / owner '{current.owner_id}'; reissue must "
                            f"keep vessel '{policy.vessel_id}' / owner '{policy.owner_id}'.",
                            "coverage_confirmation_id",
                        )
                    if current.status != "WITHDRAWN":
                        raise ToolError(
                            "COVERAGE_ID_NOT_REISSUABLE",
                            f"Current revision {current.revision} of '{assigned}' has status "
                            f"'{current.status}'; a reissue requires the current revision to be "
                            f"WITHDRAWN. Withdraw it first with "
                            f"create_coverage_withdrawal_draft.",
                            "coverage_confirmation_id",
                        )

                if assigned in self.config.coverage_confirmation_drafts:
                    raise ToolError(
                        "COVERAGE_DRAFT_EXISTS",
                        f"A pending draft already exists for coverage_confirmation_id "
                        f"'{assigned}'; export or discard it first.",
                        "coverage_confirmation_id",
                    )
                if not history:
                    _validate_new_confirmation_id(self.config, assigned)

            open_rev = _open_confirmation_for_policy(
                self.config, policy.policy_id, exclude_id=assigned
            )
            if open_rev is not None:
                raise ToolError(
                    "ACTIVE_COVERAGE_CONFIRMATION_EXISTS",
                    f"Policy '{policy.policy_id}' already has current coverage confirmation "
                    f"'{open_rev.coverage_confirmation_id}' revision {open_rev.revision} with "
                    f"status '{open_rev.status}'. Withdraw it before preparing a new or "
                    f"reissued confirmation.",
                    "policy_id",
                )
            # An existing WITHDRAWN ID being reissued also requires no other open
            # confirmation for the policy, already checked above.
            draft = CoverageConfirmationDraft(
                coverage_confirmation_id=assigned,
                state="DRAFT",
                policy_id=policy.policy_id,
                vessel_id=policy.vessel_id,
                owner_id=policy.owner_id,
                status=wanted,
                effective_date=effective,
                expiration_date=expiration,
                annual_premium_cents=premium,
                survey_report_id=rid,
                survey_report_revision=rrev,
            )
            candidate = self.config.model_copy(deep=True)
            candidate.coverage_confirmation_drafts[assigned] = draft
            MainModel(**candidate.model_dump())
            self.config = candidate
            return _coverage_draft_view(draft)
        except ToolError as exc:
            return exc.payload

    @tool
    def create_coverage_withdrawal_draft(self, coverage_confirmation_id: str) -> dict:
        """Prepare a withdrawal of the current coverage confirmation revision.

        Args:
            coverage_confirmation_id: Existing CC-YYYY-#### key from
                `list_coverage_confirmations`.

        Returns:
            dict: The pending withdrawal draft with `state` DRAFT and `status`
            WITHDRAWN, copying the current revision's policy, vessel, owner, term,
            premium and relied-on survey reference.
        """
        try:
            cid = _require_text(
                coverage_confirmation_id, "coverage_confirmation_id"
            )
            current = _current_coverage(self.config, cid)
            if current is None:
                raise ToolError(
                    "COVERAGE_CONFIRMATION_NOT_FOUND",
                    f"No exported revision matches coverage_confirmation_id '{cid}'. "
                    f"Known confirmations: "
                    f"{sorted({r.coverage_confirmation_id for r in self.config.coverage_confirmation_revisions.values()})}.",
                    "coverage_confirmation_id",
                )
            if current.status == "WITHDRAWN":
                raise ToolError(
                    "COVERAGE_ALREADY_WITHDRAWN",
                    f"Current revision {current.revision} of '{cid}' already has status "
                    f"WITHDRAWN; there is nothing left to retract.",
                    "coverage_confirmation_id",
                )
            if cid in self.config.coverage_confirmation_drafts:
                raise ToolError(
                    "COVERAGE_DRAFT_EXISTS",
                    f"A pending draft already exists for '{cid}'; export or discard it before "
                    f"preparing a withdrawal.",
                    "coverage_confirmation_id",
                )
            draft = CoverageConfirmationDraft(
                coverage_confirmation_id=cid,
                state="DRAFT",
                policy_id=current.policy_id,
                vessel_id=current.vessel_id,
                owner_id=current.owner_id,
                status="WITHDRAWN",
                effective_date=current.effective_date,
                expiration_date=current.expiration_date,
                annual_premium_cents=current.annual_premium_cents,
                survey_report_id=current.survey_report_id,
                survey_report_revision=current.survey_report_revision,
            )
            candidate = self.config.model_copy(deep=True)
            candidate.coverage_confirmation_drafts[cid] = draft
            MainModel(**candidate.model_dump())
            self.config = candidate
            return _coverage_draft_view(draft)
        except ToolError as exc:
            return exc.payload

    @tool
    def discard_coverage_confirmation_draft(self, coverage_confirmation_id: str) -> dict:
        """Discard a pending coverage confirmation or withdrawal draft.

        Args:
            coverage_confirmation_id: Pending draft key from
                `create_coverage_confirmation_draft`,
                `create_coverage_withdrawal_draft` or `get_policy`.

        Returns:
            dict: `coverage_confirmation_id` and `state` DISCARDED. Exported revisions are
            unchanged; an unexported new business ID becomes available for reuse.
        """
        try:
            cid = _require_text(
                coverage_confirmation_id, "coverage_confirmation_id"
            )
            if cid not in self.config.coverage_confirmation_drafts:
                raise ToolError(
                    "COVERAGE_DRAFT_NOT_FOUND",
                    f"No pending draft matches coverage_confirmation_id '{cid}'. Pending "
                    f"drafts: {sorted(self.config.coverage_confirmation_drafts)}.",
                    "coverage_confirmation_id",
                )
            candidate = self.config.model_copy(deep=True)
            del candidate.coverage_confirmation_drafts[cid]
            MainModel(**candidate.model_dump())
            self.config = candidate
            return {"coverage_confirmation_id": cid, "state": "DISCARDED"}
        except ToolError as exc:
            return exc.payload

    @tool
    def export_coverage_confirmation(self, coverage_confirmation_id: str) -> dict:
        """Export a pending coverage draft, withdrawal or reissue to SablePointMarina.

        Args:
            coverage_confirmation_id: Pending draft key from
                `create_coverage_confirmation_draft`,
                `create_coverage_withdrawal_draft` or `get_policy`.

        Returns:
            dict: The immutable exported wire with `coverage_confirmation_id`,
            `revision`, `previous_revision`, policy/vessel/owner, `status`, inclusive term
            dates, `annual_premium_cents`, the relied-on `survey_report_id`/revision and
            `issued_at`. The draft is removed. DECLINED exports as a valid outcome.
        """
        try:
            cid = _require_text(
                coverage_confirmation_id, "coverage_confirmation_id"
            )
            draft = self.config.coverage_confirmation_drafts.get(cid)
            if draft is None:
                raise ToolError(
                    "COVERAGE_DRAFT_NOT_FOUND",
                    f"No pending draft matches coverage_confirmation_id '{cid}'. Pending "
                    f"drafts: {sorted(self.config.coverage_confirmation_drafts)}. Prepare a "
                    f"draft before exporting.",
                    "coverage_confirmation_id",
                )
            policy = self.config.policies.get(draft.policy_id)
            if policy is None:
                raise ToolError(
                    "POLICY_NOT_FOUND",
                    f"Draft '{cid}' cites policy '{draft.policy_id}', which this desk does not "
                    f"hold. Discard the draft and start again.",
                    "policy_id",
                )
            if policy.vessel_id != draft.vessel_id or policy.owner_id != draft.owner_id:
                raise ToolError(
                    "POLICY_MISMATCH",
                    f"Draft '{cid}' carries vessel '{draft.vessel_id}' / owner "
                    f"'{draft.owner_id}' but policy '{policy.policy_id}' insures "
                    f"'{policy.vessel_id}' / '{policy.owner_id}'. Discard and re-create it.",
                    "policy_id",
                )
            effective = _parse_calendar_date(draft.effective_date, "effective_date")
            expiration = _parse_calendar_date(draft.expiration_date, "expiration_date")
            if _calendar_date(expiration) <= _calendar_date(effective):
                raise ToolError(
                    "INVALID_DATE",
                    f"Draft '{cid}' expiration_date '{expiration}' must be after "
                    f"effective_date '{effective}'.",
                    "expiration_date",
                )
            if draft.annual_premium_cents < 0:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "annual_premium_cents must be nonnegative.",
                    "annual_premium_cents",
                )

            history = _coverage_revisions(self.config, cid)
            current = history[-1] if history else None

            if draft.status == "WITHDRAWN":
                if current is None:
                    raise ToolError(
                        "COVERAGE_WITHDRAWAL_WITHOUT_HISTORY",
                        f"coverage_confirmation_id '{cid}' has no exported revision to "
                        f"withdraw; prepare a normal confirmation draft instead.",
                        "coverage_confirmation_id",
                    )
                if current.status == "WITHDRAWN":
                    raise ToolError(
                        "COVERAGE_ALREADY_WITHDRAWN",
                        f"Current revision {current.revision} of '{cid}' already has status "
                        f"WITHDRAWN; a withdrawn revision cannot be withdrawn again.",
                        "coverage_confirmation_id",
                    )
                if (
                    draft.policy_id != current.policy_id
                    or draft.vessel_id != current.vessel_id
                    or draft.owner_id != current.owner_id
                ):
                    raise ToolError(
                        "COVERAGE_WITHDRAWAL_REFERENCE_MISMATCH",
                        f"Withdrawal draft '{cid}' must preserve policy "
                        f"'{current.policy_id}', vessel '{current.vessel_id}' and owner "
                        f"'{current.owner_id}' from current revision {current.revision}.",
                        "coverage_confirmation_id",
                    )
            else:
                if draft.status in ("BOUND", "BOUND_WITH_REQUIREMENTS", "DECLINED"):
                    pass
                else:
                    raise ToolError(
                        "INVALID_ARGUMENT",
                        f"status must be one of BOUND, BOUND_WITH_REQUIREMENTS, DECLINED, "
                        f"WITHDRAWN; got '{draft.status}'.",
                        "status",
                    )
                if current is not None:
                    if current.policy_id != draft.policy_id:
                        raise ToolError(
                            "COVERAGE_ID_POLICY_MISMATCH",
                            f"coverage_confirmation_id '{cid}' was used for policy "
                            f"'{current.policy_id}'; open a new business ID for policy "
                            f"'{draft.policy_id}'.",
                            "coverage_confirmation_id",
                        )
                    if current.status != "WITHDRAWN":
                        raise ToolError(
                            "ACTIVE_COVERAGE_CONFIRMATION_EXISTS",
                            f"Current revision {current.revision} of '{cid}' has status "
                            f"'{current.status}'. Withdraw it with "
                            f"create_coverage_withdrawal_draft before reissuing under the same "
                            f"ID.",
                            "coverage_confirmation_id",
                        )
                report = _report_supports(
                    self.config,
                    draft.policy_id,
                    draft.vessel_id,
                    draft.survey_report_id,
                    draft.survey_report_revision,
                )
                conflict = _underwriting_conflict(draft.status, report)
                if conflict is not None:
                    raise ToolError(conflict[0], conflict[1], "status")
                open_rev = _open_confirmation_for_policy(
                    self.config, draft.policy_id, exclude_id=cid
                )
                if open_rev is not None:
                    raise ToolError(
                        "ACTIVE_COVERAGE_CONFIRMATION_EXISTS",
                        f"Policy '{draft.policy_id}' already has current coverage confirmation "
                        f"'{open_rev.coverage_confirmation_id}' revision {open_rev.revision} "
                        f"with status '{open_rev.status}'; withdraw it before exporting "
                        f"another non-withdrawn confirmation.",
                        "policy_id",
                    )

            revision = (current.revision + 1) if current is not None else 1
            previous_revision = current.revision if current is not None else None
            now = _now(self.config)
            exported = CoverageConfirmationRevision(
                coverage_confirmation_id=cid,
                revision=revision,
                previous_revision=previous_revision,
                policy_id=draft.policy_id,
                vessel_id=draft.vessel_id,
                owner_id=draft.owner_id,
                status=draft.status,
                effective_date=effective,
                expiration_date=expiration,
                annual_premium_cents=draft.annual_premium_cents,
                survey_report_id=draft.survey_report_id,
                survey_report_revision=draft.survey_report_revision,
                issued_at=_clock_wire(now),
            )
            candidate = self.config.model_copy(deep=True)
            del candidate.coverage_confirmation_drafts[cid]
            candidate.coverage_confirmation_revisions[
                f"{cid}#{revision}"
            ] = exported
            MainModel(**candidate.model_dump())
            self.config = candidate
            return _coverage_wire(exported)
        except ToolError as exc:
            return exc.payload

    # -- coverage readback --------------------------------------------------

    @tool
    def list_coverage_confirmations(
        self,
        policy_id: Optional[str] = None,
        coverage_confirmation_id: Optional[str] = None,
        current_only: Optional[bool] = None,
    ) -> dict:
        """List coverage-confirmation revisions with currentness and stale-evidence flags.

        Args:
            policy_id: Optional held policy key to filter confirmations.
            coverage_confirmation_id: Optional CC-YYYY-#### key to return all revisions.
            current_only: Optional; defaults to false. When true, return only the highest
                revision held for each coverage_confirmation_id.

        Returns:
            dict: `items` sorted by ID then revision, each retaining every wire key plus
            `is_current` and `evidence_review_required`; `count` is the number of items.
            Withdrawn, declined and superseded revisions remain readable. Read-only.
        """
        try:
            pid = None
            if policy_id is not None:
                pid = _require_text(policy_id, "policy_id")
            cid = None
            if coverage_confirmation_id is not None:
                cid = _require_text(
                    coverage_confirmation_id, "coverage_confirmation_id"
                )
            if current_only is not None and not isinstance(current_only, bool):
                raise ToolError(
                    "INVALID_ARGUMENT", "current_only must be a boolean.", "current_only"
                )
        except ToolError as exc:
            return exc.payload

        rows = sorted(
            self.config.coverage_confirmation_revisions.values(),
            key=lambda r: (r.coverage_confirmation_id, r.revision),
        )
        current_map: Dict[str, int] = {}
        for row in rows:
            best = current_map.get(row.coverage_confirmation_id)
            if best is None or row.revision > best:
                current_map[row.coverage_confirmation_id] = row.revision
        latest_report: Dict[str, int] = {}
        for report in self.config.survey_report_revisions.values():
            best = latest_report.get(report.survey_report_id)
            if best is None or report.revision > best:
                latest_report[report.survey_report_id] = report.revision

        items = []
        for row in rows:
            if pid is not None and row.policy_id != pid:
                continue
            if cid is not None and row.coverage_confirmation_id != cid:
                continue
            is_current = (
                current_map.get(row.coverage_confirmation_id) == row.revision
            )
            if current_only and not is_current:
                continue
            held = latest_report.get(row.survey_report_id)
            stale = (
                is_current
                and row.status != "WITHDRAWN"
                and (held is None or held != row.survey_report_revision)
            )
            view = _coverage_wire(row)
            view["is_current"] = is_current
            view["evidence_review_required"] = stale
            items.append(view)
        return {"items": items, "count": len(items)}

    @tool
    def list_coverage_confirmation_drafts(
        self,
        policy_id: Optional[str] = None,
        coverage_confirmation_id: Optional[str] = None,
    ) -> dict:
        """List pending coverage confirmation and withdrawal drafts.

        Args:
            policy_id: Optional held policy key to filter pending drafts.
            coverage_confirmation_id: Optional CC-YYYY-#### key to filter one draft.

        Returns:
            dict: `items` sorted by coverage_confirmation_id, each with `state` DRAFT and
            every caller-supplied draft value; `count` is the number of items. Unknown
            filters yield an empty list. Read-only.
        """
        try:
            pid = None
            if policy_id is not None:
                pid = _require_text(policy_id, "policy_id")
            cid = None
            if coverage_confirmation_id is not None:
                cid = _require_text(
                    coverage_confirmation_id, "coverage_confirmation_id"
                )
        except ToolError as exc:
            return exc.payload

        items = []
        for draft in sorted(
            self.config.coverage_confirmation_drafts.values(),
            key=lambda d: d.coverage_confirmation_id,
        ):
            if pid is not None and draft.policy_id != pid:
                continue
            if cid is not None and draft.coverage_confirmation_id != cid:
                continue
            items.append(_coverage_draft_view(draft))
        return {"items": items, "count": len(items)}


TOOL_CLASS = NorthReefMarine
