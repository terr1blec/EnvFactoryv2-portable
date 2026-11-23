"""NewYorkSLA: New York State Liquor Authority brand-label registration desk.

Owns received label-registration applications, local documentary label reviews,
unsent decision drafts and exported registration decisions for the 2026 Finger
Lakes wine crush. It owns no wine, labels, lots, purchase orders or custody.
"""

import math
import re
from datetime import date, datetime, time as dt_time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

INITIAL_TIME = "2026-09-09T13:00:00+00:00"
OPENING_TIME = "2026-09-09T13:00:00+00:00"

REVIEW_CHECKPOINTS = [
    "BRAND_NAME",
    "CLASS_AND_TYPE",
    "NET_CONTENTS",
    "ALCOHOL_CONTENT",
    "APPELLATION",
    "VARIETAL",
    "VINTAGE",
    "SULFITE_DECLARATION",
    "HEALTH_WARNING",
    "PROHIBITED_CLAIMS",
    "LABEL_REFERENCE",
]
APPLICATION_STATUSES = ["SUBMITTED", "WITHDRAWN"]
DECISION_STATUSES = ["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"]
FINDING_OUTCOMES = ["PASS", "FAIL", "UNKNOWN"]

AUTHORING_POLICY = {
    "seed": [
        "/applications",
        "/reviews",
        "/decisions",
        "/decision_drafts",
        "/reference_data",
    ],
    "advance": [
        "/applications",
        "/reviews",
        "/decisions",
        "/decision_drafts",
    ],
    "protected": [
        "/applications/*/registration_version",
        "/applications/*/previous_version",
        "/applications/*/submitted_at",
        "/decisions/*/decision_version",
        "/decisions/*/previous_version",
    ],
    "collections": {
        "/reviews": {"key": "review_id"},
        "/decision_drafts": {"key": "decision_id"},
    },
}


class ToolRefusal(Exception):
    """Internal refusal carrying the desk's native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


# ---------------------------------------------------------------------------
# time helpers (America/New_York calendar dates, aware instants)
# ---------------------------------------------------------------------------

_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _new_york_zone():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("America/New_York")
    except Exception:
        return None


_NY_ZONE = _new_york_zone()


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    shift = (6 - first.weekday()) % 7
    return first + timedelta(days=shift + 7 * (n - 1))


def _new_york_date(instant: datetime) -> date:
    utc = instant.astimezone(timezone.utc)
    if _NY_ZONE is not None:
        return utc.astimezone(_NY_ZONE).date()
    year = utc.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), dt_time(7, 0)).replace(tzinfo=timezone.utc)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), dt_time(6, 0)).replace(tzinfo=timezone.utc)
    offset = -4 if (dst_start <= utc < dst_end) else -5
    return (utc + timedelta(hours=offset)).date()


def _registration_expiration(effective: date) -> date:
    """effective_date plus three calendar years minus one day (inclusive term)."""
    year = effective.year + 3
    month = effective.month
    day = effective.day
    while day >= 1:
        try:
            end = date(year, month, day)
            return end - timedelta(days=1)
        except ValueError:
            day -= 1
    raise ValueError("effective_date cannot be advanced by three years.")


def _parse_instant(value, field: str) -> datetime:
    text = _require_text(value, field, code="INVALID_DATETIME")
    candidate = text
    if candidate.endswith("Z") or candidate.endswith("z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(candidate)
    except ValueError:
        raise ToolRefusal(
            "INVALID_DATETIME",
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-09-09T13:00:00Z.",
            field,
        )
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ToolRefusal("INVALID_DATETIME", f"{field} must include a timezone offset.", field)
    return moment


def _parse_calendar_date(value, field: str) -> date:
    text = _require_text(value, field, code="INVALID_DATE")
    if not _DATE_PATTERN.match(text):
        raise ToolRefusal(
            "INVALID_DATE",
            f"{field} must be an America/New_York calendar date written YYYY-MM-DD.",
            field,
        )
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ToolRefusal("INVALID_DATE", f"{field} is not a real calendar date.", field)


def _require_text(value, field: str, code: str = "INVALID_FIELD") -> str:
    if not isinstance(value, str):
        raise ToolRefusal(code, f"{field} must be a string.", field)
    if value == "":
        raise ToolRefusal(code, f"{field} must not be empty.", field)
    return value


def _require_integer(value, field: str, minimum: Optional[int] = None, code: str = "INVALID_FIELD") -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolRefusal(code, f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise ToolRefusal(code, f"{field} must be at least {minimum}.", field)
    return value


def _require_number(value, field: str, code: str = "INVALID_FIELD") -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolRefusal(code, f"{field} must be a number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise ToolRefusal(code, f"{field} must be a finite number.", field)
    return number


def _decimal_places(value: float) -> int:
    try:
        exponent = Decimal(str(value)).as_tuple().exponent
    except (InvalidOperation, ValueError):
        return 99
    return -int(exponent) if exponent < 0 else 0


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


class LicenseeRef(BaseModel):
    license_id: str = Field(description="Licensee identifier held by the Authority, such as NY-WIN-0142.")
    legal_name: str = Field(description="Legal name of the licensed holder of record.")
    license_type: str = Field(description="License class description, such as winery.")


class AppellationRef(BaseModel):
    name: str = Field(description="Exact appellation of origin name.")
    region: str = Field(description="State or region the appellation belongs to.")
    minimum_percent: int = Field(ge=0, le=100, description="Minimum share of grapes required from the named area.")


class ClassTypeRef(BaseModel):
    designation: str = Field(description="TTB class and type designation reviewed on the label.")
    abv_min: float = Field(description="Lower bound of alcohol by volume in percent.")
    abv_max: Optional[float] = Field(default=None, description="Upper bound of alcohol by volume in percent; null when unbounded.")


class FeeScheduleRef(BaseModel):
    beverage_class: str = Field(description="Beverage class the fee row applies to.")
    annual_fee_usd: int = Field(ge=0, description="Annual registration fee in whole US dollars; reference only.")
    term_years: int = Field(ge=1, description="Registration term length in years.")
    denial_refund_percent: int = Field(ge=0, le=100, description="Percent of the fee refunded on denial.")


class LabelReviewFinding(BaseModel):
    checkpoint: Literal[
        "BRAND_NAME",
        "CLASS_AND_TYPE",
        "NET_CONTENTS",
        "ALCOHOL_CONTENT",
        "APPELLATION",
        "VARIETAL",
        "VINTAGE",
        "SULFITE_DECLARATION",
        "HEALTH_WARNING",
        "PROHIBITED_CLAIMS",
        "LABEL_REFERENCE",
    ] = Field(description="Reviewed label checkpoint.")
    outcome: Literal["PASS", "FAIL", "UNKNOWN"] = Field(description="Outcome of the documentary check.")
    detail: Optional[str] = Field(default=None, description="Null, or the specific reason when outcome is FAIL.")


class ReceivedLabelRegistrationApplication(BaseModel):
    registration_id: str = Field(description="Exact application business ID; one ID identifies one brand/product/vintage label.")
    registration_version: int = Field(ge=1, description="Application version integer >=1; the highest version is current.")
    previous_version: Optional[int] = Field(default=None, ge=1, description="Immediately preceding version of the same registration_id; null on version 1.")
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(description="SUBMITTED or WITHDRAWN; WITHDRAWN is terminal.")
    brand_name: str = Field(description="Exact brand or trade name.")
    product_name: str = Field(description="Exact product name.")
    vintage: int = Field(description="Four-digit vintage year.")
    appellation: str = Field(description="Exact declared appellation of origin.")
    varietal: str = Field(description="Exact varietal statement.")
    alcohol_percent: float = Field(description="Declared alcohol by volume, at most one decimal place.")
    bottle_size_ml: int = Field(ge=1, description="Declared net contents in milliliters.")
    label_image_ref: str = Field(description="Exact opaque label reference; stored and read, never opened.")
    submitted_at: str = Field(description="Timezone-aware ISO 8601 instant when this version was submitted.")


class LabelReview(BaseModel):
    review_id: str = Field(description="Generated local review identifier.")
    registration_id: str = Field(description="Reviewed application business ID.")
    registration_version: int = Field(ge=1, description="Exact reviewed application version.")
    review_status: Literal["CURRENT", "SUPERSEDED"] = Field(description="CURRENT reviews support export; superseded reviews stay readable.")
    reviewed_at: str = Field(description="Timezone-aware ISO 8601 review completion instant.")
    findings: List[LabelReviewFinding] = Field(description="Exactly one finding per review checkpoint.")


class LabelRegistrationDecisionDraft(BaseModel):
    decision_id: str = Field(description="Proposed decision business ID; a new ID or an existing ID being corrected or withdrawn.")
    registration_id: str = Field(description="Application business ID the decision would name.")
    registration_version: int = Field(ge=1, description="Exact application version the decision would name.")
    status: Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"] = Field(description="Proposed decision status.")
    effective_date: Optional[str] = Field(default=None, description="Inclusive America/New_York effective date; required for APPROVED and CONDITIONAL.")
    expiration_date: Optional[str] = Field(default=None, description="Inclusive America/New_York expiration date; effective_date plus three years minus one day.")
    conditions: Optional[List[str]] = Field(default=None, description="Null, or documentary condition strings for a CONDITIONAL decision only.")
    decided_at: str = Field(description="Timezone-aware ISO 8601 proposed decision instant.")
    base_decision_version: Optional[int] = Field(default=None, ge=1, description="Null for a new decision_id; otherwise the current decision_version being superseded.")
    staged_at: str = Field(description="Timezone-aware ISO 8601 instant when this draft was staged, from current_time.")


class LabelRegistrationDecision(BaseModel):
    decision_id: str = Field(description="Decision business ID; one chain is tied to one registration_id.")
    decision_version: int = Field(ge=1, description="Decision version integer >=1; the highest version is current.")
    previous_version: Optional[int] = Field(default=None, ge=1, description="Immediately preceding decision_version of the same decision_id; null on version 1.")
    registration_id: str = Field(description="Application business ID named by this decision version.")
    registration_version: int = Field(ge=1, description="Exact application version named by this decision version.")
    status: Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"] = Field(description="Decision status.")
    effective_date: Optional[str] = Field(default=None, description="Inclusive America/New_York effective date; non-null only for APPROVED and CONDITIONAL.")
    expiration_date: Optional[str] = Field(default=None, description="Inclusive America/New_York expiration date; non-null only for APPROVED and CONDITIONAL.")
    conditions: Optional[List[str]] = Field(default=None, description="Null, or the exact documentary condition strings of a CONDITIONAL decision.")
    decided_at: str = Field(description="Timezone-aware ISO 8601 decision instant.")
    review_id: Optional[str] = Field(default=None, description="Local CURRENT review supporting this version; null for a WITHDRAWN version.")


class LabelReferenceData(BaseModel):
    licensees: List[LicenseeRef] = Field(description="Licensee reference rows; includes NY-WIN-0142 Keuka Crush House.")
    appellations: List[AppellationRef] = Field(description="Appellation reference rows usable on a label.")
    authorized_bottle_sizes_ml: List[int] = Field(description="Authorized standard-of-fill integers in milliliters.")
    class_types: List[ClassTypeRef] = Field(description="Class and type designations with their alcohol ranges.")
    varietals: List[str] = Field(description="Varietal designation vocabulary.")
    fee_schedule: List[FeeScheduleRef] = Field(description="Reference-only fee and term schedule; no fee state exists.")
    decision_statuses: List[str] = Field(description="Decision status vocabulary.")
    application_statuses: List[str] = Field(description="Application status vocabulary.")
    review_checkpoints: List[str] = Field(description="Review checkpoint vocabulary.")


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


def _build_reference_data() -> LabelReferenceData:
    return LabelReferenceData(
        licensees=[LicenseeRef(license_id="NY-WIN-0142", legal_name="Keuka Crush House", license_type="winery")],
        appellations=[AppellationRef(name="Finger Lakes", region="New York", minimum_percent=85)],
        authorized_bottle_sizes_ml=[750, 375, 1500, 3000],
        class_types=[
            ClassTypeRef(designation="Table Wine", abv_min=7.0, abv_max=14.0),
            ClassTypeRef(designation="Dessert Wine", abv_min=14.0, abv_max=None),
        ],
        varietals=["Riesling"],
        fee_schedule=[
            FeeScheduleRef(beverage_class="wine", annual_fee_usd=50, term_years=3, denial_refund_percent=75),
            FeeScheduleRef(beverage_class="liquor", annual_fee_usd=250, term_years=3, denial_refund_percent=75),
            FeeScheduleRef(beverage_class="beer/mead/cider", annual_fee_usd=150, term_years=3, denial_refund_percent=75),
        ],
        decision_statuses=list(DECISION_STATUSES),
        application_statuses=list(APPLICATION_STATUSES),
        review_checkpoints=list(REVIEW_CHECKPOINTS),
    )


def _default_applications() -> Dict[str, ReceivedLabelRegistrationApplication]:
    opening = ReceivedLabelRegistrationApplication(
        registration_id="REG-2025-0033",
        registration_version=1,
        previous_version=None,
        status="SUBMITTED",
        brand_name="Keuka Crush House",
        product_name="Dry Riesling",
        vintage=2025,
        appellation="Finger Lakes",
        varietal="Riesling",
        alcohol_percent=12.5,
        bottle_size_ml=750,
        label_image_ref="LBL-2025-0033-v1",
        submitted_at="2025-09-30T10:00:00-04:00",
    )
    return {"REG-2025-0033:1": opening}


def _default_reviews() -> Dict[str, LabelReview]:
    review = LabelReview(
        review_id="REV-2025-0190",
        registration_id="REG-2025-0033",
        registration_version=1,
        review_status="CURRENT",
        reviewed_at="2025-10-14T10:00:00-04:00",
        findings=[LabelReviewFinding(checkpoint=code, outcome="PASS", detail=None) for code in REVIEW_CHECKPOINTS],
    )
    return {"REV-2025-0190": review}


def _default_decisions() -> Dict[str, LabelRegistrationDecision]:
    decision = LabelRegistrationDecision(
        decision_id="DEC-2025-0190",
        decision_version=1,
        previous_version=None,
        registration_id="REG-2025-0033",
        registration_version=1,
        status="APPROVED",
        effective_date="2025-10-21",
        expiration_date="2028-10-20",
        conditions=None,
        decided_at="2025-10-14T14:00:00-04:00",
        review_id="REV-2025-0190",
    )
    return {"DEC-2025-0190:1": decision}


# ---------------------------------------------------------------------------
# main state model
# ---------------------------------------------------------------------------


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Current instant as a timezone-aware ISO 8601 string; advanced by the runtime.")
    review_seq: int = Field(default=190, ge=0, description="Last issued numeric suffix of a local label review identifier.")
    applications: Dict[str, ReceivedLabelRegistrationApplication] = Field(
        default_factory=_default_applications,
        description="Received application versions keyed by '<registration_id>:<registration_version>'.",
    )
    reviews: Dict[str, LabelReview] = Field(default_factory=_default_reviews, description="Label reviews keyed by review_id.")
    decision_drafts: Dict[str, LabelRegistrationDecisionDraft] = Field(
        default_factory=dict, description="Unsent decision drafts keyed by decision_id."
    )
    decisions: Dict[str, LabelRegistrationDecision] = Field(
        default_factory=_default_decisions,
        description="Exported decision versions keyed by '<decision_id>:<decision_version>'.",
    )
    reference_data: LabelReferenceData = Field(
        default_factory=_build_reference_data, description="Static New York and TTB label-review reference data."
    )


# ---------------------------------------------------------------------------
# serializers and shared validators
# ---------------------------------------------------------------------------


def _application_wire(app: ReceivedLabelRegistrationApplication) -> dict:
    return {
        "registration_id": app.registration_id,
        "registration_version": app.registration_version,
        "previous_version": app.previous_version,
        "status": app.status,
        "brand_name": app.brand_name,
        "product_name": app.product_name,
        "vintage": app.vintage,
        "appellation": app.appellation,
        "varietal": app.varietal,
        "alcohol_percent": app.alcohol_percent,
        "bottle_size_ml": app.bottle_size_ml,
        "label_image_ref": app.label_image_ref,
        "submitted_at": app.submitted_at,
    }


def _review_wire(review: LabelReview) -> dict:
    return {
        "review_id": review.review_id,
        "registration_id": review.registration_id,
        "registration_version": review.registration_version,
        "review_status": review.review_status,
        "reviewed_at": review.reviewed_at,
        "findings": [
            {"checkpoint": f.checkpoint, "outcome": f.outcome, "detail": f.detail} for f in review.findings
        ],
    }


def _draft_wire(draft: LabelRegistrationDecisionDraft) -> dict:
    return {
        "decision_id": draft.decision_id,
        "registration_id": draft.registration_id,
        "registration_version": draft.registration_version,
        "status": draft.status,
        "effective_date": draft.effective_date,
        "expiration_date": draft.expiration_date,
        "conditions": list(draft.conditions) if draft.conditions is not None else None,
        "decided_at": draft.decided_at,
        "base_decision_version": draft.base_decision_version,
        "staged_at": draft.staged_at,
    }


def _decision_wire(decision: LabelRegistrationDecision) -> dict:
    return {
        "decision_id": decision.decision_id,
        "decision_version": decision.decision_version,
        "previous_version": decision.previous_version,
        "registration_id": decision.registration_id,
        "registration_version": decision.registration_version,
        "status": decision.status,
        "effective_date": decision.effective_date,
        "expiration_date": decision.expiration_date,
        "conditions": list(decision.conditions) if decision.conditions is not None else None,
        "decided_at": decision.decided_at,
    }


def _check_decision_payload(status, effective_date, expiration_date, conditions):
    """Validate status/date/condition rules shared by staging and export."""
    if status not in DECISION_STATUSES:
        raise ToolRefusal(
            "INVALID_STATUS",
            "status must be one of APPROVED, CONDITIONAL, DENIED or WITHDRAWN.",
            "status",
        )
    effective = None
    expiration = None
    cleaned_conditions = None
    if status in ("APPROVED", "CONDITIONAL"):
        if effective_date is None:
            raise ToolRefusal("EFFECTIVE_DATE_REQUIRED", f"{status} decisions require a non-null effective_date.", "effective_date")
        if expiration_date is None:
            raise ToolRefusal("EXPIRATION_DATE_REQUIRED", f"{status} decisions require a non-null expiration_date.", "expiration_date")
        effective_day = _parse_calendar_date(effective_date, "effective_date")
        expiration_day = _parse_calendar_date(expiration_date, "expiration_date")
        expected = _registration_expiration(effective_day)
        if expiration_day != expected:
            raise ToolRefusal(
                "TERM_MISMATCH",
                f"expiration_date must be {expected.isoformat()}, which is effective_date plus three calendar years minus one day.",
                "expiration_date",
            )
        effective = effective_day.isoformat()
        expiration = expiration_day.isoformat()
    else:
        if effective_date is not None or expiration_date is not None:
            raise ToolRefusal(
                "DATES_NOT_ALLOWED",
                f"{status} decisions carry null effective_date and expiration_date.",
                "effective_date",
            )
    if status == "APPROVED":
        if conditions is not None:
            raise ToolRefusal("CONDITIONS_NOT_ALLOWED", "APPROVED decisions carry null conditions.", "conditions")
    elif status == "CONDITIONAL":
        if not isinstance(conditions, list) or len(conditions) == 0:
            raise ToolRefusal(
                "CONDITIONS_REQUIRED",
                "CONDITIONAL decisions require a non-empty array of documentary condition strings.",
                "conditions",
            )
        cleaned = []
        for item in conditions:
            cleaned.append(_require_text(item, "conditions"))
        cleaned_conditions = cleaned
    else:
        if conditions is not None:
            raise ToolRefusal("CONDITIONS_NOT_ALLOWED", f"{status} decisions carry null conditions.", "conditions")
    return effective, expiration, cleaned_conditions


def _validate_findings(findings) -> List[LabelReviewFinding]:
    if not isinstance(findings, list):
        raise ToolRefusal("INVALID_FINDINGS", "findings must be an array of finding objects.", "findings")
    seen: Dict[str, LabelReviewFinding] = {}
    for item in findings:
        if not isinstance(item, dict):
            raise ToolRefusal("INVALID_FINDINGS", "Each finding must be an object with checkpoint, outcome and detail.", "findings")
        extra = set(item.keys()) - {"checkpoint", "outcome", "detail"}
        if extra:
            raise ToolRefusal("INVALID_FINDINGS", f"Unknown finding keys: {sorted(extra)}.", "findings")
        checkpoint = item.get("checkpoint")
        if checkpoint not in REVIEW_CHECKPOINTS:
            raise ToolRefusal(
                "INVALID_FINDINGS",
                "checkpoint must be one of " + ", ".join(REVIEW_CHECKPOINTS) + ".",
                "findings",
            )
        if checkpoint in seen:
            raise ToolRefusal("INVALID_FINDINGS", f"Duplicate finding for checkpoint {checkpoint}.", "findings")
        outcome = item.get("outcome")
        if outcome not in FINDING_OUTCOMES:
            raise ToolRefusal("INVALID_FINDINGS", f"outcome for {checkpoint} must be PASS, FAIL or UNKNOWN.", "findings")
        detail = item.get("detail", None)
        if outcome == "FAIL":
            if not isinstance(detail, str) or detail.strip() == "":
                raise ToolRefusal(
                    "INVALID_FINDINGS",
                    f"checkpoint {checkpoint} with outcome FAIL requires a non-empty specific reason in detail.",
                    "findings",
                )
        else:
            if detail is not None:
                raise ToolRefusal(
                    "INVALID_FINDINGS",
                    f"checkpoint {checkpoint} detail must be null when the outcome is {outcome}.",
                    "findings",
                )
        seen[checkpoint] = LabelReviewFinding(checkpoint=checkpoint, outcome=outcome, detail=detail)
    missing = [code for code in REVIEW_CHECKPOINTS if code not in seen]
    if missing:
        raise ToolRefusal(
            "INVALID_FINDINGS",
            "findings must contain exactly one finding per checkpoint; missing " + ", ".join(missing) + ".",
            "findings",
        )
    return [seen[code] for code in REVIEW_CHECKPOINTS]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authors (applications, reviews, decisions)."""
    applications = after.get("applications") or {}
    reviews = after.get("reviews") or {}
    decisions = after.get("decisions") or {}
    drafts = after.get("decision_drafts") or {}

    for key, app in applications.items():
        if not isinstance(app, dict):
            raise ValueError(f"applications['{key}'] must be an application object.")
        rid = app.get("registration_id")
        ver = app.get("registration_version")
        if key != f"{rid}:{ver}":
            raise ValueError(f"applications['{key}'] must be keyed as '{rid}:{ver}'.")
        prev = app.get("previous_version")
        if ver == 1:
            if prev is not None:
                raise ValueError(f"Application {rid} v1 must have previous_version null, got {prev}.")
        else:
            if prev != ver - 1:
                raise ValueError(
                    f"Application {rid} v{ver} must have previous_version {ver - 1}, got {prev}."
                )
            predecessor = applications.get(f"{rid}:{ver - 1}")
            if not isinstance(predecessor, dict):
                raise ValueError(f"Application {rid} v{ver} requires the received predecessor {rid} v{ver - 1}.")
            if predecessor.get("status") == "WITHDRAWN":
                raise ValueError(
                    f"Application {rid} v{ver - 1} is WITHDRAWN and terminal; no later version of {rid} may exist."
                )
            identity = (app.get("brand_name"), app.get("product_name"), app.get("vintage"))
            retired = (predecessor.get("brand_name"), predecessor.get("product_name"), predecessor.get("vintage"))
            if identity != retired:
                raise ValueError(
                    f"Application {rid} v{ver} changes brand_name, product_name or vintage; "
                    f"a different label requires a new registration_id (expected {retired})."
                )
            if app.get("status") == "WITHDRAWN":
                for field in ("appellation", "varietal", "alcohol_percent", "bottle_size_ml", "label_image_ref"):
                    if app.get(field) != predecessor.get(field):
                        raise ValueError(
                            f"Application {rid} v{ver} withdraws the application and must repeat the retired "
                            f"{field} ({predecessor.get(field)}), got {app.get(field)}."
                        )

    for key, review in reviews.items():
        if not isinstance(review, dict):
            raise ValueError(f"reviews['{key}'] must be a review object.")
        if key != review.get("review_id"):
            raise ValueError(f"reviews['{key}'] must be keyed as '{review.get('review_id')}'.")
        target = f"{review.get('registration_id')}:{review.get('registration_version')}"
        if not isinstance(applications.get(target), dict):
            raise ValueError(f"Review {key} names application {target}, which has not been received.")

    for key, decision in decisions.items():
        if not isinstance(decision, dict):
            raise ValueError(f"decisions['{key}'] must be a decision object.")
        did = decision.get("decision_id")
        ver = decision.get("decision_version")
        if key != f"{did}:{ver}":
            raise ValueError(f"decisions['{key}'] must be keyed as '{did}:{ver}'.")
        target = f"{decision.get('registration_id')}:{decision.get('registration_version')}"
        if not isinstance(applications.get(target), dict):
            raise ValueError(
                f"Decision {did} v{ver} cites application {target}, which has not been received."
            )
        if ver == 1:
            if decision.get("previous_version") is not None:
                raise ValueError(f"Decision {did} v1 must have previous_version null.")
        else:
            if decision.get("previous_version") != ver - 1:
                raise ValueError(
                    f"Decision {did} v{ver} must have previous_version {ver - 1}, got {decision.get('previous_version')}."
                )
            prior = decisions.get(f"{did}:{ver - 1}")
            if not isinstance(prior, dict):
                raise ValueError(f"Decision {did} v{ver} requires the exported predecessor {did} v{ver - 1}.")
            if prior.get("status") == "WITHDRAWN":
                raise ValueError(f"Decision {did} v{ver - 1} is WITHDRAWN and terminal; no later version may follow it.")
            if decision.get("registration_id") != prior.get("registration_id"):
                raise ValueError(
                    f"Decision {did} v{ver} must keep registration_id {prior.get('registration_id')}, "
                    f"got {decision.get('registration_id')}."
                )
        status = decision.get("status")
        if status in ("APPROVED", "CONDITIONAL"):
            effective = decision.get("effective_date")
            expiration = decision.get("expiration_date")
            if effective is None or expiration is None:
                raise ValueError(f"Decision {did} v{ver} is {status} and requires both effective_date and expiration_date.")
            day = date.fromisoformat(effective)
            expected = _registration_expiration(day).isoformat()
            if expiration != expected:
                raise ValueError(
                    f"Decision {did} v{ver} expiration_date must be {expected} for effective_date {effective}, got {expiration}."
                )
        else:
            if decision.get("effective_date") is not None or decision.get("expiration_date") is not None:
                raise ValueError(
                    f"Decision {did} v{ver} is {status} and must carry null effective_date and expiration_date."
                )
        conditions = decision.get("conditions")
        if status == "APPROVED" and conditions is not None:
            raise ValueError(f"Decision {did} v{ver} is APPROVED and must carry null conditions.")
        if status == "CONDITIONAL" and not conditions:
            raise ValueError(f"Decision {did} v{ver} is CONDITIONAL and requires a non-empty conditions array.")
        if status in ("DENIED", "WITHDRAWN") and conditions is not None:
            raise ValueError(f"Decision {did} v{ver} is {status} and must carry null conditions.")
        review_ref = decision.get("review_id")
        if status == "WITHDRAWN" and review_ref is not None:
            raise ValueError(f"Decision {did} v{ver} is WITHDRAWN and must carry review_id null.")
        if review_ref is not None and review_ref not in reviews:
            raise ValueError(
                f"Decision {did} v{ver} cites review {review_ref}, which does not exist; "
                f"use one of {sorted(reviews.keys())}."
            )

    for key, draft in drafts.items():
        if not isinstance(draft, dict):
            raise ValueError(f"decision_drafts['{key}'] must be a draft object.")
        if key != draft.get("decision_id"):
            raise ValueError(f"decision_drafts['{key}'] must be keyed as '{draft.get('decision_id')}'.")
        target = f"{draft.get('registration_id')}:{draft.get('registration_version')}"
        if not isinstance(applications.get(target), dict):
            raise ValueError(f"Draft {key} names application {target}, which has not been received.")


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class NewYorkSLA:
    """New York State Liquor Authority brand-label registration desk."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- helpers ------------------------------------------------------------
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _application(self, registration_id: str, version: int) -> Optional[ReceivedLabelRegistrationApplication]:
        return self.config.applications.get(f"{registration_id}:{version}")

    def _application_versions(self, registration_id: str) -> List[int]:
        return sorted(
            app.registration_version
            for app in self.config.applications.values()
            if app.registration_id == registration_id
        )

    def _current_application(self, registration_id: str) -> Optional[ReceivedLabelRegistrationApplication]:
        versions = self._application_versions(registration_id)
        if not versions:
            return None
        return self._application(registration_id, versions[-1])

    def _require_current_submitted(self, registration_id: str, version: int) -> ReceivedLabelRegistrationApplication:
        current = self._current_application(registration_id)
        if current is None:
            raise ToolRefusal(
                "APPLICATION_NOT_FOUND",
                f"No application {registration_id} has been received.",
                "registration_id",
            )
        if current.registration_version != version:
            raise ToolRefusal(
                "APPLICATION_VERSION_NOT_CURRENT",
                f"Application {registration_id} version {version} is not the current version {current.registration_version}.",
                "registration_version",
            )
        if current.status != "SUBMITTED":
            raise ToolRefusal(
                "APPLICATION_WITHDRAWN",
                f"Application {registration_id} version {version} is WITHDRAWN and cannot be decided.",
                "registration_version",
            )
        return current

    def _decision_versions(self, decision_id: str) -> List[int]:
        return sorted(
            decision.decision_version
            for decision in self.config.decisions.values()
            if decision.decision_id == decision_id
        )

    def _current_decision(self, decision_id: str) -> Optional[LabelRegistrationDecision]:
        versions = self._decision_versions(decision_id)
        if not versions:
            return None
        return self.config.decisions.get(f"{decision_id}:{versions[-1]}")

    def _current_review(self, registration_id: str, version: int) -> Optional[LabelReview]:
        for review in self.config.reviews.values():
            if (
                review.registration_id == registration_id
                and review.registration_version == version
                and review.review_status == "CURRENT"
            ):
                return review
        return None

    def _allocate_review_id(self, year: int):
        seq = self.config.review_seq
        while True:
            seq += 1
            candidate = "REV-{0}-{1:04d}".format(year, seq)
            if candidate not in self.config.reviews:
                return candidate, seq

    # -- inbound application ------------------------------------------------
    @tool
    def import_label_registration_application(
        self,
        registration_id: str,
        registration_version: int,
        previous_version: Optional[int],
        status: Literal["SUBMITTED", "WITHDRAWN"],
        brand_name: str,
        product_name: str,
        vintage: int,
        appellation: str,
        varietal: str,
        alcohol_percent: float,
        bottle_size_ml: int,
        label_image_ref: str,
        submitted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Receive one versioned label-registration application from Keuka Crush House.

        Stores the flat wire record verbatim as an immutable application version. A new
        registration_id must arrive as version 1 with previous_version null and status
        SUBMITTED; a later version must be the current version plus one, must name the
        current version as previous_version, and may only correct appellation, varietal,
        alcohol_percent, bottle_size_ml or label_image_ref. A WITHDRAWN version repeats the
        retired values and is terminal. An exact duplicate or broken chain writes nothing.

        Args:
            registration_id: Exact application business ID; one ID identifies one brand/product/vintage label.
            registration_version: Version integer >=1; new IDs start at 1, corrections add 1.
            previous_version: Immediately preceding version of the same registration_id, or null on version 1.
            status: SUBMITTED or WITHDRAWN; WITHDRAWN is terminal and only legal on a later version.
            brand_name: Exact brand or trade name; a change requires a new registration_id.
            product_name: Exact product name; a change requires a new registration_id.
            vintage: Four-digit vintage year such as 2026; a change requires a new registration_id.
            appellation: Exact declared appellation of origin, such as Finger Lakes.
            varietal: Exact varietal statement, such as Riesling.
            alcohol_percent: Declared alcohol by volume as a JSON number with at most one decimal place.
            bottle_size_ml: Declared net contents as a positive integer number of milliliters.
            label_image_ref: Exact opaque label reference; stored and read back without opening artwork.
            submitted_at: Timezone-aware ISO 8601 instant, not later than current_time and not before the prior version.

        Returns:
            The stored application wire record with every received value, so the caller can confirm the
            version, status and current_version chain it just created.
        """
        try:
            rid = _require_text(registration_id, "registration_id")
            version = _require_integer(registration_version, "registration_version", 1)
            if previous_version is None:
                prior_ref = None
            else:
                prior_ref = _require_integer(previous_version, "previous_version", 1)
            if status not in APPLICATION_STATUSES:
                raise ToolRefusal("INVALID_STATUS", "status must be SUBMITTED or WITHDRAWN.", "status")
            brand = _require_text(brand_name, "brand_name")
            product = _require_text(product_name, "product_name")
            vintage_year = _require_integer(vintage, "vintage")
            if not 1000 <= vintage_year <= 9999:
                raise ToolRefusal("INVALID_VINTAGE", "vintage must be a four-digit year such as 2026.", "vintage")
            appellation_name = _require_text(appellation, "appellation")
            varietal_name = _require_text(varietal, "varietal")
            abv = _require_number(alcohol_percent, "alcohol_percent")
            if abv <= 0 or abv > 100:
                raise ToolRefusal(
                    "INVALID_ALCOHOL_PERCENT",
                    "alcohol_percent must be greater than 0 and at most 100.",
                    "alcohol_percent",
                )
            if _decimal_places(abv) > 1:
                raise ToolRefusal(
                    "INVALID_ALCOHOL_PERCENT",
                    "alcohol_percent may carry at most one decimal place.",
                    "alcohol_percent",
                )
            bottle_size = _require_integer(bottle_size_ml, "bottle_size_ml", 1)
            label_ref = _require_text(label_image_ref, "label_image_ref")
            submitted = _parse_instant(submitted_at, "submitted_at")
            now = self._now()
            if submitted > now:
                raise ToolRefusal(
                    "SUBMITTED_AT_IN_FUTURE",
                    f"submitted_at {submitted_at} is later than current_time {self.config.current_time}.",
                    "submitted_at",
                )
            key = f"{rid}:{version}"
            if key in self.config.applications:
                raise ToolRefusal(
                    "DUPLICATE_APPLICATION_VERSION",
                    f"Application {rid} version {version} has already been received.",
                    "registration_version",
                )
            versions = self._application_versions(rid)
            if not versions:
                if version != 1:
                    raise ToolRefusal(
                        "VERSION_CHAIN_BROKEN",
                        f"Application {rid} has no received versions, so the first version must be 1, got {version}.",
                        "registration_version",
                    )
                if prior_ref is not None:
                    raise ToolRefusal(
                        "VERSION_CHAIN_BROKEN",
                        f"Application {rid} version 1 requires previous_version null, got {prior_ref}.",
                        "previous_version",
                    )
                if status != "SUBMITTED":
                    raise ToolRefusal(
                        "NEW_APPLICATION_MUST_BE_SUBMITTED",
                        f"Application {rid} version 1 must be received with status SUBMITTED.",
                        "status",
                    )
            else:
                current = self.config.applications[f"{rid}:{versions[-1]}"]
                if current.status == "WITHDRAWN":
                    raise ToolRefusal(
                        "APPLICATION_WITHDRAWN_TERMINAL",
                        f"Application {rid} version {current.registration_version} is WITHDRAWN and terminal; "
                        f"a different label requires a new registration_id.",
                        "registration_id",
                    )
                if version != current.registration_version + 1:
                    raise ToolRefusal(
                        "VERSION_CHAIN_BROKEN",
                        f"Application {rid} version {version} does not follow the current version "
                        f"{current.registration_version}.",
                        "registration_version",
                    )
                if prior_ref != current.registration_version:
                    raise ToolRefusal(
                        "VERSION_CHAIN_BROKEN",
                        f"previous_version must equal the current version {current.registration_version}, "
                        f"got {prior_ref}.",
                        "previous_version",
                    )
                prior_submitted = _parse_instant(current.submitted_at, "submitted_at")
                if submitted < prior_submitted:
                    raise ToolRefusal(
                        "SUBMITTED_AT_PRECEDES_PRIOR_VERSION",
                        f"submitted_at {submitted_at} is earlier than version {current.registration_version} "
                        f"submitted_at {current.submitted_at}.",
                        "submitted_at",
                    )
                if (brand, product, vintage_year) != (
                    current.brand_name,
                    current.product_name,
                    current.vintage,
                ):
                    raise ToolRefusal(
                        "IDENTITY_CHANGE_REQUIRES_NEW_ID",
                        f"brand_name, product_name and vintage identify the label; a change requires a new "
                        f"registration_id (received {current.brand_name} / {current.product_name} / {current.vintage}).",
                        "brand_name",
                    )
                if status == "WITHDRAWN":
                    repeat_checks = (
                        ("appellation", appellation_name, current.appellation),
                        ("varietal", varietal_name, current.varietal),
                        ("bottle_size_ml", bottle_size, current.bottle_size_ml),
                        ("label_image_ref", label_ref, current.label_image_ref),
                    )
                    for field, given, retired in repeat_checks:
                        if given != retired:
                            raise ToolRefusal(
                                "WITHDRAWN_MUST_REPEAT_VALUES",
                                f"A WITHDRAWN version repeats the values it retires; {field} must be "
                                f"{retired}, got {given}.",
                                field,
                            )
                    if Decimal(str(abv)) != Decimal(str(current.alcohol_percent)):
                        raise ToolRefusal(
                            "WITHDRAWN_MUST_REPEAT_VALUES",
                            f"A WITHDRAWN version repeats the values it retires; alcohol_percent must be "
                            f"{current.alcohol_percent}, got {abv}.",
                            "alcohol_percent",
                        )
            record = ReceivedLabelRegistrationApplication(
                registration_id=rid,
                registration_version=version,
                previous_version=prior_ref,
                status=status,
                brand_name=brand,
                product_name=product,
                vintage=vintage_year,
                appellation=appellation_name,
                varietal=varietal_name,
                alcohol_percent=abv,
                bottle_size_ml=bottle_size,
                label_image_ref=label_ref,
                submitted_at=submitted_at,
            )
            row = _application_wire(record)
            self.config.applications[key] = record
            return row
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # malformed input never leaves a partial write
            return {"error": {"code": "INVALID_INPUT", "message": str(exc)}}

    # -- read applications --------------------------------------------------
    @tool
    def list_label_registration_applications(
        self,
        registration_id: Optional[str] = None,
        registration_version: Optional[int] = None,
        status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        current_only: bool = False,
    ) -> dict:
        """Read received application versions, their wire values and which version is current.

        Returns every held version so an earlier or withdrawn version stays auditable.
        Filters apply before current_only, which then keeps only the highest version of each
        registration_id. No matches produce an empty array.

        Args:
            registration_id: Optional exact application business ID filter.
            registration_version: Optional exact application version filter.
            status: Optional application status filter, SUBMITTED or WITHDRAWN.
            current_only: When true, return only the highest registration_version of each registration_id.

        Returns:
            An applications array; each row carries every wire field plus is_current, true only for the
            highest version of its registration_id.
        """
        try:
            reg_filter = None
            if registration_id is not None:
                reg_filter = _require_text(registration_id, "registration_id")
            ver_filter = None
            if registration_version is not None:
                ver_filter = _require_integer(registration_version, "registration_version", 1)
            status_filter = None
            if status is not None:
                if status not in APPLICATION_STATUSES:
                    raise ToolRefusal("INVALID_STATUS", "status must be SUBMITTED or WITHDRAWN.", "status")
                status_filter = status
            if not isinstance(current_only, bool):
                raise ToolRefusal("INVALID_FIELD", "current_only must be a boolean.", "current_only")
            highest: Dict[str, int] = {}
            for app in self.config.applications.values():
                if app.registration_version > highest.get(app.registration_id, 0):
                    highest[app.registration_id] = app.registration_version
            rows = []
            ordered = sorted(
                self.config.applications.values(),
                key=lambda a: (a.registration_id, a.registration_version),
            )
            for app in ordered:
                is_current = highest.get(app.registration_id) == app.registration_version
                if reg_filter is not None and app.registration_id != reg_filter:
                    continue
                if ver_filter is not None and app.registration_version != ver_filter:
                    continue
                if status_filter is not None and app.status != status_filter:
                    continue
                if current_only and not is_current:
                    continue
                row = _application_wire(app)
                row["is_current"] = is_current
                rows.append(row)
            return {"applications": rows}
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:
            return {"error": {"code": "INVALID_INPUT", "message": str(exc)}}

    # -- review -------------------------------------------------------------
    @tool
    def record_label_review(
        self,
        registration_id: str,
        registration_version: int,
        reviewed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        findings: list,
    ) -> dict:
        """Record the documentary label review of one exact current SUBMITTED application version.

        The named version must be the current highest version and SUBMITTED. findings must hold
        exactly one object per checkpoint (checkpoint, outcome PASS/FAIL/UNKNOWN, detail null or a
        specific reason on FAIL). A new review supersedes the prior CURRENT review of the same
        version. The review checks declared particulars and the opaque label reference only; it
        confers no bottling, labeling, release or shipping authority.

        Args:
            registration_id: Application business ID whose current version is reviewed.
            registration_version: Exact current SUBMITTED application version under review.
            reviewed_at: Timezone-aware ISO 8601 review instant, at or after submitted_at and not after current_time.
            findings: Array with one object per checkpoint: checkpoint, outcome and detail.

        Returns:
            The stored review with review_id, review_status CURRENT, reviewed_at and the findings in
            checkpoint order; list_label_reviews reads it again later.
        """
        try:
            rid = _require_text(registration_id, "registration_id")
            version = _require_integer(registration_version, "registration_version", 1)
            reviewed = _parse_instant(reviewed_at, "reviewed_at")
            target = self._require_current_submitted(rid, version)
            submitted = _parse_instant(target.submitted_at, "submitted_at")
            if reviewed < submitted:
                raise ToolRefusal(
                    "REVIEWED_AT_PRECEDES_SUBMISSION",
                    f"reviewed_at {reviewed_at} is earlier than submitted_at {target.submitted_at}.",
                    "reviewed_at",
                )
            now = self._now()
            if reviewed > now:
                raise ToolRefusal(
                    "REVIEWED_AT_IN_FUTURE",
                    f"reviewed_at {reviewed_at} is later than current_time {self.config.current_time}.",
                    "reviewed_at",
                )
            checked = _validate_findings(findings)
            review_id, next_seq = self._allocate_review_id(_new_york_date(reviewed).year)
            review = LabelReview(
                review_id=review_id,
                registration_id=rid,
                registration_version=version,
                review_status="CURRENT",
                reviewed_at=reviewed_at,
                findings=checked,
            )
            superseded = {
                existing.review_id: existing.model_copy(update={"review_status": "SUPERSEDED"})
                for existing in self.config.reviews.values()
                if existing.registration_id == rid
                and existing.registration_version == version
                and existing.review_status == "CURRENT"
            }
            row = _review_wire(review)
            self.config.reviews.update(superseded)
            self.config.reviews[review_id] = review
            self.config.review_seq = next_seq
            return row
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:
            return {"error": {"code": "INVALID_INPUT", "message": str(exc)}}

    @tool
    def list_label_reviews(
        self,
        registration_id: Optional[str] = None,
        registration_version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """Read label review evidence, including superseded reviews and their denial reasons.

        Filters apply to the reviewed application version. Superseded reviews remain readable so
        the reasons behind an earlier decision stay observable.

        Args:
            registration_id: Optional exact reviewed application business ID filter.
            registration_version: Optional exact reviewed application version filter.
            current_only: When true, return only reviews whose review_status is CURRENT.

        Returns:
            A reviews array with review_id, registration_id, registration_version, review_status,
            reviewed_at and findings ordered by checkpoint.
        """
        try:
            reg_filter = None
            if registration_id is not None:
                reg_filter = _require_text(registration_id, "registration_id")
            ver_filter = None
            if registration_version is not None:
                ver_filter = _require_integer(registration_version, "registration_version", 1)
            if not isinstance(current_only, bool):
                raise ToolRefusal("INVALID_FIELD", "current_only must be a boolean.", "current_only")
            rows = []
            ordered = sorted(
                self.config.reviews.values(),
                key=lambda r: (r.registration_id, r.registration_version, r.review_id),
            )
            for review in ordered:
                if reg_filter is not None and review.registration_id != reg_filter:
                    continue
                if ver_filter is not None and review.registration_version != ver_filter:
                    continue
                if current_only and review.review_status != "CURRENT":
                    continue
                rows.append(_review_wire(review))
            return {"reviews": rows}
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:
            return {"error": {"code": "INVALID_INPUT", "message": str(exc)}}

    # -- decision drafts ----------------------------------------------------
    @tool
    def stage_label_registration_decision(
        self,
        decision_id: str,
        registration_id: str,
        registration_version: int,
        status: Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"],
        effective_date: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]],
        expiration_date: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]],
        conditions: Optional[List[str]],
        decided_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        base_decision_version: Optional[int],
    ) -> dict:
        """Stage or replace the unsent proposed next decision version for one decision_id.

        A new decision_id requires base_decision_version null and a current SUBMITTED application
        version; an existing decision_id requires base_decision_version equal to its current version
        and keeps the same registration_id. APPROVED and CONDITIONAL need inclusive dates whose
        expiration is effective_date plus three years minus one day; DENIED and WITHDRAWN need null
        dates. Only CONDITIONAL carries conditions. WITHDRAWN repeats the current decision's citation.
        Nothing reaches Keuka Crush House until export_label_registration_decision succeeds.

        Args:
            decision_id: New decision business ID, or the existing decision_id being corrected or withdrawn.
            registration_id: Application business ID the proposed decision would name.
            registration_version: Exact application version the proposed decision would name.
            status: APPROVED, CONDITIONAL, DENIED or WITHDRAWN.
            effective_date: America/New_York YYYY-MM-DD effective date, required for APPROVED and CONDITIONAL.
            expiration_date: America/New_York YYYY-MM-DD expiration date, effective_date plus three years minus one day.
            conditions: Null, or non-empty documentary condition strings for CONDITIONAL only.
            decided_at: Timezone-aware ISO 8601 instants at or after submitted_at, any prior decision and current_time bounds.
            base_decision_version: Null for a new decision_id, otherwise the current decision_version being superseded.

        Returns:
            The stored draft including base_decision_version and staged_at, readable again through
            list_label_registration_decision_drafts before export or discard.
        """
        try:
            did = _require_text(decision_id, "decision_id")
            rid = _require_text(registration_id, "registration_id")
            version = _require_integer(registration_version, "registration_version", 1)
            if status not in DECISION_STATUSES:
                raise ToolRefusal(
                    "INVALID_STATUS",
                    "status must be APPROVED, CONDITIONAL, DENIED or WITHDRAWN.",
                    "status",
                )
            base = None
            if base_decision_version is not None:
                base = _require_integer(base_decision_version, "base_decision_version", 1)
            if conditions is not None and not isinstance(conditions, list):
                raise ToolRefusal("INVALID_FIELD", "conditions must be null or an array of strings.", "conditions")
            decided = _parse_instant(decided_at, "decided_at")
            now = self._now()
            opening = _parse_instant(INITIAL_TIME, "initial_time")
            if decided < opening:
                raise ToolRefusal(
                    "DECIDED_AT_BEFORE_OPENING",
                    f"decided_at {decided_at} is earlier than the shared opening instant {INITIAL_TIME}.",
                    "decided_at",
                )
            if decided > now:
                raise ToolRefusal(
                    "DECIDED_AT_IN_FUTURE",
                    f"decided_at {decided_at} is later than current_time {self.config.current_time}.",
                    "decided_at",
                )
            target = self._application(rid, version)
            if target is None:
                raise ToolRefusal(
                    "APPLICATION_VERSION_NOT_FOUND",
                    f"Application {rid} version {version} has not been received.",
                    "registration_version",
                )
            if decided < _parse_instant(target.submitted_at, "submitted_at"):
                raise ToolRefusal(
                    "DECIDED_AT_PRECEDES_SUBMISSION",
                    f"decided_at {decided_at} is earlier than submitted_at {target.submitted_at}.",
                    "decided_at",
                )
            current = self._current_decision(did)
            if current is None:
                if base is not None:
                    raise ToolRefusal(
                        "BASE_DECISION_VERSION_MISMATCH",
                        f"Decision {did} has no exported versions, so base_decision_version must be null, got {base}.",
                        "base_decision_version",
                    )
                if status == "WITHDRAWN":
                    raise ToolRefusal(
                        "WITHDRAWAL_REQUIRES_PRIOR_DECISION",
                        f"Decision {did} has no APPROVED or CONDITIONAL version to withdraw.",
                        "status",
                    )
                self._require_current_submitted(rid, version)
            else:
                if current.status == "WITHDRAWN":
                    raise ToolRefusal(
                        "DECISION_WITHDRAWN_TERMINAL",
                        f"Decision {did} version {current.decision_version} is WITHDRAWN and terminal; "
                        f"a new label needs a new decision_id.",
                        "decision_id",
                    )
                if base != current.decision_version:
                    raise ToolRefusal(
                        "BASE_DECISION_VERSION_MISMATCH",
                        f"base_decision_version must equal the current decision version "
                        f"{current.decision_version}, got {base}.",
                        "base_decision_version",
                    )
                if rid != current.registration_id:
                    raise ToolRefusal(
                        "DECISION_REGISTRATION_MISMATCH",
                        f"Decision {did} names application {current.registration_id}; a new version may not "
                        f"switch to {rid}.",
                        "registration_id",
                    )
                if decided < _parse_instant(current.decided_at, "decided_at"):
                    raise ToolRefusal(
                        "DECIDED_AT_PRECEDES_PRIOR_DECISION",
                        f"decided_at {decided_at} is earlier than the current decision version decided_at "
                        f"{current.decided_at}.",
                        "decided_at",
                    )
                if status == "WITHDRAWN":
                    if current.status not in ("APPROVED", "CONDITIONAL"):
                        raise ToolRefusal(
                            "WITHDRAWAL_REQUIRES_APPROVAL",
                            f"Decision {did} version {current.decision_version} is {current.status}; only a "
                            f"current APPROVED or CONDITIONAL decision can be withdrawn.",
                            "status",
                        )
                    if version != current.registration_version:
                        raise ToolRefusal(
                            "WITHDRAWAL_CITATION_MISMATCH",
                            f"A WITHDRAWN version repeats the citation it retires: application "
                            f"{current.registration_id} version {current.registration_version}.",
                            "registration_version",
                        )
                else:
                    if version < current.registration_version:
                        raise ToolRefusal(
                            "REGISTRATION_VERSION_REGRESSION",
                            f"A correction may only move the citation forward from version "
                            f"{current.registration_version}, got {version}.",
                            "registration_version",
                        )
                    self._require_current_submitted(rid, version)
            effective, expiration, cleaned_conditions = _check_decision_payload(
                status, effective_date, expiration_date, conditions
            )
            draft = LabelRegistrationDecisionDraft(
                decision_id=did,
                registration_id=rid,
                registration_version=version,
                status=status,
                effective_date=effective,
                expiration_date=expiration,
                conditions=cleaned_conditions,
                decided_at=decided_at,
                base_decision_version=base,
                staged_at=self.config.current_time,
            )
            row = _draft_wire(draft)
            self.config.decision_drafts[did] = draft
            return row
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:
            return {"error": {"code": "INVALID_INPUT", "message": str(exc)}}

    @tool
    def list_label_registration_decision_drafts(self, decision_id: Optional[str] = None) -> dict:
        """Read unsent decision drafts so staged values can be confirmed, revised or discarded.

        Drafts have no peer visibility: Keuka Crush House sees a decision only after a successful
        export_label_registration_decision.

        Args:
            decision_id: Optional exact draft decision_id filter.

        Returns:
            A drafts array with decision_id, registration_id, registration_version, status, dates,
            conditions, decided_at, base_decision_version and staged_at.
        """
        try:
            did_filter = None
            if decision_id is not None:
                did_filter = _require_text(decision_id, "decision_id")
            rows = []
            for draft in sorted(self.config.decision_drafts.values(), key=lambda d: d.decision_id):
                if did_filter is not None and draft.decision_id != did_filter:
                    continue
                rows.append(_draft_wire(draft))
            return {"drafts": rows}
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:
            return {"error": {"code": "INVALID_INPUT", "message": str(exc)}}

    @tool
    def discard_label_registration_decision_draft(self, decision_id: str) -> dict:
        """Delete an unsent decision draft so mistaken values leave no peer-visible trace.

        Writes no decision version and changes no application, review or exported decision. When no
        draft exists for the decision_id the request is refused and nothing changes.

        Args:
            decision_id: Exact decision_id of the unsent draft to discard.

        Returns:
            decision_id with discarded true once the draft is gone.
        """
        try:
            did = _require_text(decision_id, "decision_id")
            if did not in self.config.decision_drafts:
                raise ToolRefusal(
                    "DRAFT_NOT_FOUND",
                    f"No unsent decision draft exists for {did}.",
                    "decision_id",
                )
            del self.config.decision_drafts[did]
            return {"decision_id": did, "discarded": True}
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:
            return {"error": {"code": "INVALID_INPUT", "message": str(exc)}}

    # -- outbound decision --------------------------------------------------
    @tool
    def export_label_registration_decision(self, decision_id: str) -> dict:
        """Export the next decision version for a staged draft to Keuka Crush House.

        Emits version 1 for a new decision_id, or the next version naming the current one as
        previous_version. APPROVED, CONDITIONAL and DENIED require the draft to cite the current
        SUBMITTED application version and its exact CURRENT review: APPROVED needs every checkpoint
        PASS with null conditions, CONDITIONAL needs no FAIL and at least one UNKNOWN with non-empty
        conditions, DENIED needs at least one FAIL with null conditions. WITHDRAWN repeats the
        current decision's citation with null dates and is terminal. Any refusal leaves the state and
        the draft untouched. A decision confers no bottling, labeling, release, shipping or custody
        authority.

        Args:
            decision_id: Exact decision_id whose staged draft is to be exported.

        Returns:
            The exported decision wire record with decision_version, previous_version, citation,
            status, dates, conditions and decided_at for the crush house's received copy.
        """
        try:
            did = _require_text(decision_id, "decision_id")
            draft = self.config.decision_drafts.get(did)
            if draft is None:
                raise ToolRefusal(
                    "DRAFT_NOT_FOUND",
                    f"No unsent decision draft exists for {did}.",
                    "decision_id",
                )
            decided = _parse_instant(draft.decided_at, "decided_at")
            now = self._now()
            opening = _parse_instant(INITIAL_TIME, "initial_time")
            if decided < opening:
                raise ToolRefusal(
                    "DECIDED_AT_BEFORE_OPENING",
                    f"decided_at {draft.decided_at} is earlier than the shared opening instant {INITIAL_TIME}.",
                    "decided_at",
                )
            if decided > now:
                raise ToolRefusal(
                    "DECIDED_AT_IN_FUTURE",
                    f"decided_at {draft.decided_at} is later than current_time {self.config.current_time}.",
                    "decided_at",
                )
            current = self._current_decision(did)
            if current is None:
                if draft.base_decision_version is not None:
                    raise ToolRefusal(
                        "BASE_DECISION_VERSION_MISMATCH",
                        f"Decision {did} has no exported versions, so base_decision_version must be null.",
                        "base_decision_version",
                    )
                if draft.status == "WITHDRAWN":
                    raise ToolRefusal(
                        "WITHDRAWAL_REQUIRES_PRIOR_DECISION",
                        f"Decision {did} has no APPROVED or CONDITIONAL version to withdraw.",
                        "status",
                    )
                new_version = 1
                previous_version = None
            else:
                if current.status == "WITHDRAWN":
                    raise ToolRefusal(
                        "DECISION_WITHDRAWN_TERMINAL",
                        f"Decision {did} version {current.decision_version} is WITHDRAWN and terminal; "
                        f"a new label needs a new decision_id.",
                        "decision_id",
                    )
                if draft.base_decision_version != current.decision_version:
                    raise ToolRefusal(
                        "BASE_DECISION_VERSION_MISMATCH",
                        f"base_decision_version must equal the current decision version "
                        f"{current.decision_version}, got {draft.base_decision_version}.",
                        "base_decision_version",
                    )
                if draft.registration_id != current.registration_id:
                    raise ToolRefusal(
                        "DECISION_REGISTRATION_MISMATCH",
                        f"Decision {did} names application {current.registration_id}; a new version may not "
                        f"switch to {draft.registration_id}.",
                        "registration_id",
                    )
                if decided < _parse_instant(current.decided_at, "decided_at"):
                    raise ToolRefusal(
                        "DECIDED_AT_PRECEDES_PRIOR_DECISION",
                        f"decided_at {draft.decided_at} is earlier than the current decision version "
                        f"decided_at {current.decided_at}.",
                        "decided_at",
                    )
                new_version = current.decision_version + 1
                previous_version = current.decision_version
            effective, expiration, cleaned_conditions = _check_decision_payload(
                draft.status, draft.effective_date, draft.expiration_date, draft.conditions
            )
            target = self._application(draft.registration_id, draft.registration_version)
            if target is None:
                raise ToolRefusal(
                    "APPLICATION_VERSION_NOT_FOUND",
                    f"Application {draft.registration_id} version {draft.registration_version} has not been received.",
                    "registration_version",
                )
            if decided < _parse_instant(target.submitted_at, "submitted_at"):
                raise ToolRefusal(
                    "DECIDED_AT_PRECEDES_SUBMISSION",
                    f"decided_at {draft.decided_at} is earlier than submitted_at {target.submitted_at}.",
                    "decided_at",
                )
            review_ref = None
            if draft.status == "WITHDRAWN":
                if current.status not in ("APPROVED", "CONDITIONAL"):
                    raise ToolRefusal(
                        "WITHDRAWAL_REQUIRES_APPROVAL",
                        f"Decision {did} version {current.decision_version} is {current.status}; only a current "
                        f"APPROVED or CONDITIONAL decision can be withdrawn.",
                        "status",
                    )
                if draft.registration_version != current.registration_version:
                    raise ToolRefusal(
                        "WITHDRAWAL_CITATION_MISMATCH",
                        f"A WITHDRAWN version repeats the citation it retires: application "
                        f"{current.registration_id} version {current.registration_version}.",
                        "registration_version",
                    )
            else:
                self._require_current_submitted(draft.registration_id, draft.registration_version)
                review = self._current_review(draft.registration_id, draft.registration_version)
                if review is None:
                    raise ToolRefusal(
                        "REVIEW_NOT_CURRENT",
                        f"Application {draft.registration_id} version {draft.registration_version} has no "
                        f"CURRENT review; record_label_review must complete first.",
                        "registration_version",
                    )
                if decided < _parse_instant(review.reviewed_at, "reviewed_at"):
                    raise ToolRefusal(
                        "DECIDED_AT_PRECEDES_REVIEW",
                        f"decided_at {draft.decided_at} is earlier than the supporting review time "
                        f"{review.reviewed_at}.",
                        "decided_at",
                    )
                outcomes = [finding.outcome for finding in review.findings]
                if draft.status == "APPROVED":
                    blocking = [
                        finding.checkpoint
                        for finding in review.findings
                        if finding.outcome != "PASS"
                    ]
                    if blocking:
                        raise ToolRefusal(
                            "REVIEW_NOT_APPROVING",
                            f"APPROVED requires every checkpoint PASS; {', '.join(blocking)} did not pass.",
                            "status",
                        )
                elif draft.status == "CONDITIONAL":
                    if any(outcome == "FAIL" for outcome in outcomes):
                        raise ToolRefusal(
                            "REVIEW_HAS_FAILURE",
                            "CONDITIONAL requires a review with no FAIL checkpoint.",
                            "status",
                        )
                    if not any(outcome == "UNKNOWN" for outcome in outcomes):
                        raise ToolRefusal(
                            "CONDITIONAL_REQUIRES_UNKNOWN",
                            "CONDITIONAL requires at least one UNKNOWN checkpoint.",
                            "status",
                        )
                elif draft.status == "DENIED":
                    if not any(outcome == "FAIL" for outcome in outcomes):
                        raise ToolRefusal(
                            "DENIAL_REQUIRES_FAILURE",
                            "DENIED requires at least one FAIL checkpoint carrying its specific reason in detail.",
                            "status",
                        )
                review_ref = review.review_id
            decision = LabelRegistrationDecision(
                decision_id=did,
                decision_version=new_version,
                previous_version=previous_version,
                registration_id=draft.registration_id,
                registration_version=draft.registration_version,
                status=draft.status,
                effective_date=effective,
                expiration_date=expiration,
                conditions=cleaned_conditions,
                decided_at=draft.decided_at,
                review_id=review_ref,
            )
            row = _decision_wire(decision)
            self.config.decisions[f"{did}:{new_version}"] = decision
            del self.config.decision_drafts[did]
            return row
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:
            return {"error": {"code": "INVALID_INPUT", "message": str(exc)}}

    @tool
    def list_label_registration_decisions(
        self,
        decision_id: Optional[str] = None,
        registration_id: Optional[str] = None,
        status: Optional[Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"]] = None,
        current_only: bool = False,
        as_of_date: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]] = None,
    ) -> dict:
        """Read every exported decision version with its chain and computed standing on a date.

        is_current marks the highest version of each decision_id. in_force is true only for a current
        APPROVED or CONDITIONAL version whose inclusive term covers as_of_date.
        authorizes_current_application is true only when in_force and the cited version is the current
        SUBMITTED version of that application. Filters apply before the computed flags.

        Args:
            decision_id: Optional exact decision business ID filter.
            registration_id: Optional exact cited registration_id filter.
            status: Optional decision status filter, APPROVED, CONDITIONAL, DENIED or WITHDRAWN.
            current_only: When true, return only the highest decision_version of each decision_id.
            as_of_date: Optional America/New_York YYYY-MM-DD date for the in-force test; omission uses today from current_time.

        Returns:
            A decisions array; each row carries every decision wire field plus review_id, is_current,
            in_force and authorizes_current_application.
        """
        try:
            did_filter = None
            if decision_id is not None:
                did_filter = _require_text(decision_id, "decision_id")
            reg_filter = None
            if registration_id is not None:
                reg_filter = _require_text(registration_id, "registration_id")
            status_filter = None
            if status is not None:
                if status not in DECISION_STATUSES:
                    raise ToolRefusal(
                        "INVALID_STATUS",
                        "status must be APPROVED, CONDITIONAL, DENIED or WITHDRAWN.",
                        "status",
                    )
                status_filter = status
            if not isinstance(current_only, bool):
                raise ToolRefusal("INVALID_FIELD", "current_only must be a boolean.", "current_only")
            if as_of_date is None:
                as_of = _new_york_date(self._now())
            else:
                as_of = _parse_calendar_date(as_of_date, "as_of_date")
            highest: Dict[str, int] = {}
            for decision in self.config.decisions.values():
                if decision.decision_version > highest.get(decision.decision_id, 0):
                    highest[decision.decision_id] = decision.decision_version
            rows = []
            ordered = sorted(
                self.config.decisions.values(),
                key=lambda d: (d.decision_id, d.decision_version),
            )
            for decision in ordered:
                is_current = highest.get(decision.decision_id) == decision.decision_version
                if did_filter is not None and decision.decision_id != did_filter:
                    continue
                if reg_filter is not None and decision.registration_id != reg_filter:
                    continue
                if status_filter is not None and decision.status != status_filter:
                    continue
                if current_only and not is_current:
                    continue
                in_force = False
                if (
                    is_current
                    and decision.status in ("APPROVED", "CONDITIONAL")
                    and decision.effective_date is not None
                    and decision.expiration_date is not None
                ):
                    in_force = (
                        date.fromisoformat(decision.effective_date)
                        <= as_of
                        <= date.fromisoformat(decision.expiration_date)
                    )
                authorizes = False
                if in_force:
                    app = self._current_application(decision.registration_id)
                    authorizes = (
                        app is not None
                        and app.registration_version == decision.registration_version
                        and app.status == "SUBMITTED"
                    )
                row = _decision_wire(decision)
                row["review_id"] = decision.review_id
                row["is_current"] = is_current
                row["in_force"] = in_force
                row["authorizes_current_application"] = authorizes
                rows.append(row)
            return {"decisions": rows}
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:
            return {"error": {"code": "INVALID_INPUT", "message": str(exc)}}

    @tool
    def get_label_reference_data(self) -> dict:
        """Read static New York and TTB label-review reference data.

        Supplies the licensee row, appellation rule, authorized bottle sizes, class and type ranges,
        varietal vocabulary, status vocabularies, review checkpoints and the reference-only fee and
        term schedule. No fee, payment, renewal, COLA or license-discipline state exists.

        Returns:
            The reference object with licensees, appellations, authorized_bottle_sizes_ml, class_types,
            varietals, fee_schedule, decision_statuses, application_statuses and review_checkpoints.
        """
        try:
            return self.config.reference_data.model_dump()
        except Exception as exc:
            return {"error": {"code": "INVALID_INPUT", "message": str(exc)}}


DATABASE_SCHEMA = [
    LicenseeRef,
    AppellationRef,
    ClassTypeRef,
    FeeScheduleRef,
    LabelReviewFinding,
    ReceivedLabelRegistrationApplication,
    LabelReview,
    LabelRegistrationDecisionDraft,
    LabelRegistrationDecision,
    LabelReferenceData,
    MainModel,
]

TOOL_CLASS = NewYorkSLA
