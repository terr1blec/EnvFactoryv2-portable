"""FulfillmentDesk: the fulfillment coordinator's closed-deal intake desk for Marlow Equipment.

The desk mirrors DealDesk handoff packages and the peer standings they must be checked
against, verifies account / opportunity version / approved terms version independently,
accepts or rejects with a coded reason, and runs the resulting fulfillment case with
target and actual delivery and installation dates.
"""

import functools
import inspect
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata fallback keeps comparisons deterministic
    from zoneinfo import ZoneInfo

    _LOCAL_TZ = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover
    _LOCAL_TZ = timezone(timedelta(hours=-7))

INITIAL_TIME = "2026-07-20T16:00:00+00:00"
COORDINATOR = "fulfillment_coordinator"

PACKAGE_STATUSES = ["received", "verified", "accepted", "rejected"]
CASE_STATUSES = ["open", "on_hold", "closed", "cancelled"]
REJECTION_REASON_CODES = [
    "terms_version_superseded",
    "terms_approval_withdrawn",
    "opportunity_version_stale",
    "deal_not_closed_won",
    "amount_mismatch",
    "account_mismatch",
    "duplicate_case_exists",
    "evidence_missing",
    "package_incomplete",
    "other",
]
HOLD_REASON_CODES = [
    "awaiting_stock",
    "site_not_ready",
    "customer_request",
    "credit_review",
    "permit_pending",
    "other",
]
CANCEL_REASON_CODES = [
    "customer_cancelled",
    "terms_withdrawn",
    "duplicate_case",
    "mis_keyed_package",
    "unable_to_schedule",
    "other",
]
CHANGE_REASON_CODES = [
    "customer_request",
    "stock_delay",
    "site_not_ready",
    "permit_delay",
    "other",
]
TERMS_STATUSES = ["submitted", "approved", "refused", "withdrawn", "superseded"]
TERMS_TRANSITIONS = {
    "submitted": ["approved", "refused", "withdrawn"],
    "approved": ["withdrawn", "superseded"],
    "refused": [],
    "withdrawn": [],
    "superseded": [],
}
AMOUNT_FIELDS = [
    "usd_list_price",
    "usd_discount",
    "usd_freight",
    "usd_installation",
    "usd_net_total",
]
MIN_DELIVERY_LEAD_BUSINESS_DAYS = 3
MIN_INSTALL_LAG_DAYS = 1


class ToolError(Exception):
    """Raised for a refused request; rendered as the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None, **extra):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.extra = extra

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        for key, value in self.extra.items():
            error[key] = value
        return {"success": False, "error": error}


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    return ToolError(code, message, field).envelope()


def tool_guarded(func):
    """Mark a method as an agent tool and render refusals as the native error envelope."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except ToolError as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _error("invalid_argument", _validation_message(exc))

    try:
        wrapper.__signature__ = inspect.signature(func)
    except (TypeError, ValueError):  # pragma: no cover - defensive only
        pass
    return tool(wrapper)


def _validation_message(exc: ValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "invalid input"
    first = errors[0]
    location = ".".join(str(part) for part in first.get("loc", ())) or "input"
    return "%s: %s" % (location, first.get("msg", "invalid value"))


def _to_dt(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_LOCAL_TZ)
    return parsed


def _local_date(value: str) -> date:
    return _to_dt(value).astimezone(_LOCAL_TZ).date()


def _cents(value: float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


def _money(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolError(
            "invalid_amount",
            "%s must be a number with at most 2 decimal places" % field,
            field,
        )
    if value != value or value in (float("inf"), float("-inf")):
        raise ToolError("invalid_amount", "%s must be finite" % field, field)
    dec = Decimal(str(value))
    if dec.as_tuple().exponent < -2:
        raise ToolError(
            "invalid_amount",
            "%s must have at most 2 decimal places" % field,
            field,
        )
    if dec < 0:
        raise ToolError("invalid_amount", "%s must not be negative" % field, field)
    return float(dec.quantize(Decimal("0.01")))


def _require_int(value, field: str, code: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError(code, "%s must be an integer" % field, field)
    if minimum is not None and value < minimum:
        raise ToolError(code, "%s must be at least %d" % (field, minimum), field)
    return value


def _require_bool(value, field: str, code: str) -> bool:
    if not isinstance(value, bool):
        raise ToolError(code, "%s must be a boolean" % field, field)
    return value


def _require_text(value, field: str, code: str = "invalid_argument") -> str:
    if not isinstance(value, str) or not value.strip():
        raise ToolError(code, "%s must be a non-empty string" % field, field)
    return value


def _require_string(value, field: str, code: str) -> str:
    if not isinstance(value, str):
        raise ToolError(code, "%s must be a string" % field, field)
    return value


def _require_date(value, field: str, code: str) -> date:
    if not isinstance(value, str):
        raise ToolError(code, "%s must be a YYYY-MM-DD date" % field, field)
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise ToolError(code, "%s must be a valid YYYY-MM-DD date" % field, field)
    if parsed.isoformat() != text:
        raise ToolError(
            code, "%s must be a zero-padded YYYY-MM-DD date" % field, field
        )
    return parsed


def _normalize_stage(stage: str) -> str:
    text = stage.strip().lower()
    for char in (" ", "-", "."):
        text = text.replace(char, "_")
    while "__" in text:
        text = text.replace("__", "_")
    return text


def _add_business_days(start: date, count: int) -> date:
    current = start
    added = 0
    while added < count:
        current = current + timedelta(days=1)
        if current.weekday() < 5:
            added += 1
    return current


def _is_weekday(value: date) -> bool:
    return value.weekday() < 5


EventDetailValue = Union[str, int, float, bool, None, List[str], Dict[str, str]]


class VerificationCheck(BaseModel):
    """One named standing comparison with its evidence."""

    code: str = Field(description="Verification check code.")
    passed: bool = Field(description="Whether the check passed.")
    detail: str = Field(description="Human readable outcome of the comparison.")
    evidence_refs: List[str] = Field(
        default_factory=list, description="Standing references the check compared."
    )


class VerificationResult(BaseModel):
    """Point-in-time result of the seven-check standing comparison."""

    checked_at: str = Field(description="Local instant the checks ran.")
    passed: bool = Field(description="True only when every check passed.")
    checks: List[VerificationCheck] = Field(
        default_factory=list, description="Per-check outcomes in catalog order."
    )


class PackageDecision(BaseModel):
    """Accept or reject decision recorded on a handoff package."""

    outcome: Literal["accepted", "rejected"] = Field(description="Decision outcome.")
    reason_code: Optional[str] = Field(
        default=None, description="Rejection reason code; null when accepted."
    )
    note: Optional[str] = Field(default=None, description="Free-text note.")
    decided_at: str = Field(description="Local instant of the decision.")
    case_reference: Optional[str] = Field(
        default=None, description="Fulfillment case opened by an acceptance."
    )


class PackageCorrection(BaseModel):
    """Append-only record of one corrected package field."""

    field: str = Field(description="Corrected field name.")
    previous_value: Union[str, int, float, bool, None] = Field(
        default=None, description="Value before the correction."
    )
    new_value: Union[str, int, float, bool, None] = Field(
        default=None, description="Value after the correction."
    )
    reason: str = Field(description="Why the correction was made.")
    corrected_at: str = Field(description="Local instant of the correction.")
    corrected_by: str = Field(description="Coordinator who made the correction.")


class OpportunityStanding(BaseModel):
    """Local mirror of one AccountBook opportunity version standing."""

    standing_reference: str = Field(description="Local key: opportunity reference at version.")
    opportunity_reference: str = Field(description="AccountBook opportunity identifier.")
    organization_reference: str = Field(description="AccountBook organization identifier.")
    contact_reference: str = Field(description="AccountBook contact identifier.")
    stage: str = Field(description="Peer stage label.")
    version_number: int = Field(ge=1, description="Opportunity version number.")
    usd_estimate: float = Field(ge=0, description="USD opportunity estimate.")
    account_standing: Literal["active", "credit_hold", "inactive"] = Field(
        description="Account condition on file."
    )
    as_of: str = Field(description="Peer instant the standing was read.")
    recorded_at: str = Field(description="Local instant this desk recorded it.")
    recorded_by: str = Field(description="Coordinator who recorded it.")


class TermsStanding(BaseModel):
    """Local mirror of one DealDesk terms version and its current decision."""

    standing_reference: str = Field(description="Local key for this recorded reading.")
    record_order: int = Field(ge=1, description="Global record order of this reading.")
    terms_version_reference: str = Field(description="DealDesk terms version identifier.")
    opportunity_reference: str = Field(description="Opportunity the terms belong to.")
    bound_opportunity_version: int = Field(
        ge=1, description="Opportunity version the terms version is bound to."
    )
    status: Literal["submitted", "approved", "refused", "withdrawn", "superseded"] = Field(
        description="Peer decision status."
    )
    decided_at: Optional[str] = Field(default=None, description="Peer decision instant.")
    decided_by: Optional[str] = Field(default=None, description="Peer decision maker.")
    usd_list_price: float = Field(ge=0, description="USD list price.")
    usd_discount: float = Field(ge=0, description="USD discount.")
    usd_freight: float = Field(ge=0, description="USD freight.")
    usd_installation: float = Field(ge=0, description="USD installation.")
    usd_net_total: float = Field(ge=0, description="USD net total as supplied by DealDesk.")
    payment_terms: str = Field(description="Payment terms label, e.g. Net 30.")
    freight_included: bool = Field(description="Whether freight is included.")
    installation_included: bool = Field(description="Whether installation is included.")
    superseded_by_terms_version: Optional[str] = Field(
        default=None, description="Replacement terms version when superseded."
    )
    as_of: str = Field(description="Peer instant the standing was read.")
    recorded_at: str = Field(description="Local instant this desk recorded it.")
    recorded_by: str = Field(description="Coordinator who recorded it.")


class HandoffPackage(BaseModel):
    """Local intake mirror of a DealDesk handoff package."""

    package_reference: str = Field(description="Peer-issued package identifier.")
    account_reference: str = Field(description="Account reference named by the package.")
    opportunity_reference: str = Field(description="Opportunity reference named by the package.")
    opportunity_version: int = Field(ge=1, description="Opportunity version closed against.")
    terms_version_reference: str = Field(description="Approved terms version reference.")
    usd_list_price: float = Field(ge=0, description="USD list price named by the package.")
    usd_discount: float = Field(ge=0, description="USD discount named by the package.")
    usd_freight: float = Field(ge=0, description="USD freight named by the package.")
    usd_installation: float = Field(ge=0, description="USD installation named by the package.")
    usd_net_total: float = Field(ge=0, description="USD net total named by the package.")
    attended_appointment_reference: str = Field(
        description="Cited attended demo appointment reference; may be empty."
    )
    closed_won_at: str = Field(description="Peer close-won instant or date.")
    issued_at: str = Field(description="Peer instant DealDesk issued the package.")
    received_at: str = Field(description="Local instant the package was recorded.")
    site_count: int = Field(ge=1, description="Number of deal sites.")
    coordinator: str = Field(description="Coordinator who recorded the package.")
    status: Literal["received", "verified", "accepted", "rejected"] = Field(
        description="Package intake status."
    )
    record_order: int = Field(default=0, description="Global record order of this intake.")
    verification: Optional[VerificationResult] = Field(
        default=None, description="Latest stored verification result."
    )
    decision: Optional[PackageDecision] = Field(
        default=None, description="Decision recorded on the package."
    )
    corrections: List[PackageCorrection] = Field(
        default_factory=list, description="Append-only corrections."
    )
    case_reference: Optional[str] = Field(
        default=None, description="Fulfillment case opened on acceptance."
    )


class HoldRecord(BaseModel):
    """Active or most recent hold on a fulfillment case."""

    reason_code: str = Field(description="Hold reason code.")
    note: Optional[str] = Field(default=None, description="Free-text note.")
    held_at: str = Field(description="Local instant the case was held.")


class CancelRecord(BaseModel):
    """Cancellation record for a fulfillment case."""

    reason_code: str = Field(description="Cancel reason code.")
    note: Optional[str] = Field(default=None, description="Free-text note.")
    cancelled_at: str = Field(description="Local instant the case was cancelled.")


class FulfillmentCase(BaseModel):
    """Executable fulfillment record opened on acceptance of a handoff package."""

    case_reference: str = Field(description="Local stable case identifier.")
    package_reference: str = Field(description="Accepted handoff package.")
    account_reference: str = Field(description="Account copied from the accepted package.")
    opportunity_reference: str = Field(description="Opportunity copied from the package.")
    opportunity_version: int = Field(ge=1, description="Opportunity version copied.")
    terms_version_reference: str = Field(description="Approved terms version copied.")
    usd_list_price: float = Field(ge=0, description="USD list price copied.")
    usd_discount: float = Field(ge=0, description="USD discount copied.")
    usd_freight: float = Field(ge=0, description="USD freight copied.")
    usd_installation: float = Field(ge=0, description="USD installation copied.")
    usd_net_total: float = Field(ge=0, description="USD net total copied, never recomputed.")
    payment_terms: str = Field(description="Payment terms copied from the terms standing.")
    target_delivery_date: date = Field(description="Planned delivery date.")
    target_install_date: date = Field(description="Planned installation date.")
    install_duration_minutes: Optional[int] = Field(
        default=None, description="Planned installation duration in minutes."
    )
    site_note: Optional[str] = Field(default=None, description="Free-text install site note.")
    status: Literal["open", "on_hold", "closed", "cancelled"] = Field(
        description="Case status."
    )
    hold: Optional[HoldRecord] = Field(default=None, description="Most recent hold record.")
    released_at: Optional[str] = Field(
        default=None, description="Local instant the last hold was released."
    )
    actual_delivery_date: Optional[date] = Field(
        default=None, description="Actual delivery date recorded on close."
    )
    actual_install_date: Optional[date] = Field(
        default=None, description="Actual installation date recorded on close."
    )
    closed_at: Optional[str] = Field(default=None, description="Local instant of closure.")
    cancel: Optional[CancelRecord] = Field(
        default=None, description="Cancellation record when cancelled."
    )
    created_at: str = Field(description="Local instant the case was opened.")
    coordinator: str = Field(description="Coordinator who opened the case.")


class CaseEvent(BaseModel):
    """Append-only package and case event trail entry."""

    event_reference: str = Field(description="Sequential local event identifier.")
    subject_type: Literal[
        "package", "case", "opportunity_standing", "terms_standing"
    ] = Field(description="Record type the event belongs to.")
    subject_reference: str = Field(description="Package or case reference.")
    event_type: Literal[
        "recorded",
        "corrected",
        "verified",
        "verification_failed",
        "accepted",
        "rejected",
        "case_opened",
        "rescheduled",
        "held",
        "released",
        "closed",
        "cancelled",
    ] = Field(description="What happened.")
    detail: Dict[str, EventDetailValue] = Field(
        default_factory=dict, description="Event payload."
    )
    occurred_at: str = Field(description="Local instant of the event.")
    actor: str = Field(description="Coordinator who caused the event.")


class MainModel(BaseModel):
    """Complete FulfillmentDesk state."""

    current_time: str = Field(default=INITIAL_TIME, description="Current local office instant.")
    time_zone: str = Field(
        default="America/Los_Angeles", description="Scheduling time zone for this desk."
    )
    opportunity_standings: Dict[str, OpportunityStanding] = Field(default_factory=dict)
    terms_standings: Dict[str, TermsStanding] = Field(default_factory=dict)
    handoff_packages: Dict[str, HandoffPackage] = Field(default_factory=dict)
    fulfillment_cases: Dict[str, FulfillmentCase] = Field(default_factory=dict)
    events: Dict[str, CaseEvent] = Field(default_factory=dict)
    case_seq: int = Field(default=1000, description="Last issued fulfillment case number.")
    event_seq: int = Field(default=0, description="Last issued event number.")
    terms_standing_seq: int = Field(default=0, description="Terms standing record order.")
    package_order_seq: int = Field(default=0, description="Package intake record order.")


DATABASE_SCHEMA = [
    OpportunityStanding,
    TermsStanding,
    HandoffPackage,
    FulfillmentCase,
    CaseEvent,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/opportunity_standings",
        "/terms_standings",
        "/handoff_packages",
        "/fulfillment_cases",
        "/events",
    ],
    "advance": [],
    "protected": [],
    "collections": {
        "/opportunity_standings": {"key": "standing_reference"},
        "/terms_standings": {"key": "standing_reference"},
        "/handoff_packages": {"key": "package_reference"},
        "/fulfillment_cases": {
            "key": "case_reference",
            "counter": "/case_seq",
            "counter_prefix": "FC-",
            "counter_offset": 0,
        },
        "/events": {
            "key": "event_reference",
            "counter": "/event_seq",
            "counter_prefix": "EVT-",
            "counter_offset": 0,
        },
    },
}


class FulfillmentDesk:
    """Closed-deal intake and fulfillment case desk for Marlow Equipment."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return _to_dt(self.config.current_time)

    def _today(self) -> date:
        return _local_date(self.config.current_time)

    def _next_event_reference(self) -> str:
        taken = set(self.config.events.keys())
        number = max(self.config.event_seq, 0)
        while True:
            number += 1
            reference = "EVT-%04d" % number
            if reference not in taken:
                self.config.event_seq = number
                return reference

    def _append_event(
        self,
        subject_type: str,
        subject_reference: str,
        event_type: str,
        detail: Dict[str, EventDetailValue],
        actor: str = COORDINATOR,
    ) -> str:
        reference = self._next_event_reference()
        self.config.events[reference] = CaseEvent(
            event_reference=reference,
            subject_type=subject_type,
            subject_reference=subject_reference,
            event_type=event_type,
            detail=detail,
            occurred_at=self._now(),
            actor=actor,
        )
        return reference

    def _next_case_reference(self) -> str:
        taken = set(self.config.fulfillment_cases.keys())
        number = max(self.config.case_seq, 1000)
        while True:
            number += 1
            reference = "FC-%d" % number
            if reference not in taken:
                self.config.case_seq = number
                return reference

    @staticmethod
    def _event_sort_key(event: CaseEvent) -> tuple:
        digits = "".join(char for char in event.event_reference if char.isdigit())
        return (int(digits) if digits else 0, event.occurred_at)

    def _events_for(self, subject_type: str, subject_reference: str) -> List[CaseEvent]:
        rows = [
            event
            for event in self.config.events.values()
            if event.subject_type == subject_type
            and event.subject_reference == subject_reference
        ]
        rows.sort(key=self._event_sort_key)
        return rows

    def _terms_readings(self, terms_reference: str) -> List[TermsStanding]:
        rows = [
            row
            for row in self.config.terms_standings.values()
            if row.terms_version_reference == terms_reference
        ]
        rows.sort(key=lambda row: (row.record_order, row.recorded_at))
        return rows

    def _latest_terms(self, terms_reference: str) -> Optional[TermsStanding]:
        rows = self._terms_readings(terms_reference)
        return rows[-1] if rows else None

    def _opportunity_terms_readings(
        self, opportunity_reference: str
    ) -> List[TermsStanding]:
        rows = [
            row
            for row in self.config.terms_standings.values()
            if row.opportunity_reference == opportunity_reference
        ]
        rows.sort(key=lambda row: (row.record_order, row.recorded_at))
        return rows

    def _current_terms_reference(self, opportunity_reference: str) -> Optional[str]:
        rows = self._opportunity_terms_readings(opportunity_reference)
        return rows[-1].terms_version_reference if rows else None

    def _superseded_replacements(self) -> Dict[str, str]:
        replacements: Dict[str, str] = {}
        for row in self.config.terms_standings.values():
            replacement = row.superseded_by_terms_version
            if replacement:
                replacements[row.terms_version_reference] = replacement
        return replacements

    def _current_opportunity(
        self, opportunity_reference: str
    ) -> Optional[OpportunityStanding]:
        rows = [
            row
            for row in self.config.opportunity_standings.values()
            if row.opportunity_reference == opportunity_reference
        ]
        if not rows:
            return None
        rows.sort(key=lambda row: (row.version_number, row.recorded_at))
        return rows[-1]

    def _terms_state(self, terms_reference: str) -> dict:
        latest = self._latest_terms(terms_reference)
        if latest is None:
            return {
                "state": "not_current",
                "terms_version_reference": terms_reference,
                "status": None,
                "as_of": None,
                "blocking_reason": "no terms standing is on file for this terms version",
            }
        replacement = self._superseded_replacements().get(terms_reference)
        if latest.status == "approved" and not replacement:
            return {
                "state": "current",
                "terms_version_reference": terms_reference,
                "status": latest.status,
                "as_of": latest.as_of,
            }
        if latest.status == "superseded":
            reason = "status superseded"
            if latest.superseded_by_terms_version:
                reason = "superseded by %s" % latest.superseded_by_terms_version
        elif replacement and latest.status != "approved":
            reason = "superseded by %s" % replacement
        else:
            reason = "status %s" % latest.status
        return {
            "state": "not_current",
            "terms_version_reference": terms_reference,
            "status": latest.status,
            "as_of": latest.as_of,
            "blocking_reason": reason,
        }

    def _package_events(self, package_reference: str) -> List[dict]:
        return [
            {
                "event_reference": event.event_reference,
                "event_type": event.event_type,
                "occurred_at": event.occurred_at,
                "actor": event.actor,
                "detail": event.detail,
            }
            for event in self._events_for("package", package_reference)
        ]

    def _case_events(self, case_reference: str) -> List[dict]:
        return [
            {
                "event_reference": event.event_reference,
                "event_type": event.event_type,
                "occurred_at": event.occurred_at,
                "actor": event.actor,
                "detail": event.detail,
            }
            for event in self._events_for("case", case_reference)
        ]

    @staticmethod
    def _package_fields(package: HandoffPackage) -> dict:
        return {
            "package_reference": package.package_reference,
            "account_reference": package.account_reference,
            "opportunity_reference": package.opportunity_reference,
            "opportunity_version": package.opportunity_version,
            "terms_version_reference": package.terms_version_reference,
            "usd_list_price": package.usd_list_price,
            "usd_discount": package.usd_discount,
            "usd_freight": package.usd_freight,
            "usd_installation": package.usd_installation,
            "usd_net_total": package.usd_net_total,
            "attended_appointment_reference": package.attended_appointment_reference,
            "closed_won_at": package.closed_won_at,
            "issued_at": package.issued_at,
            "received_at": package.received_at,
            "site_count": package.site_count,
            "coordinator": package.coordinator,
        }

    def _package_public(self, package: HandoffPackage, unchanged: bool = False) -> dict:
        payload = self._package_fields(package)
        payload.update(
            {
                "status": package.status,
                "verification": (
                    package.verification.model_dump() if package.verification else None
                ),
                "decision": (
                    package.decision.model_dump() if package.decision else None
                ),
                "corrections": [row.model_dump() for row in package.corrections],
                "case_reference": package.case_reference,
                "unchanged": unchanged,
            }
        )
        return payload

    @staticmethod
    def _case_fields(case: FulfillmentCase) -> dict:
        return {
            "case_reference": case.case_reference,
            "package_reference": case.package_reference,
            "account_reference": case.account_reference,
            "opportunity_reference": case.opportunity_reference,
            "opportunity_version": case.opportunity_version,
            "terms_version_reference": case.terms_version_reference,
            "usd_list_price": case.usd_list_price,
            "usd_discount": case.usd_discount,
            "usd_freight": case.usd_freight,
            "usd_installation": case.usd_installation,
            "usd_net_total": case.usd_net_total,
            "payment_terms": case.payment_terms,
            "target_delivery_date": case.target_delivery_date.isoformat(),
            "target_install_date": case.target_install_date.isoformat(),
            "install_duration_minutes": case.install_duration_minutes,
            "site_note": case.site_note,
            "status": case.status,
            "hold": case.hold.model_dump() if case.hold else None,
            "released_at": case.released_at,
            "actual_delivery_date": (
                case.actual_delivery_date.isoformat() if case.actual_delivery_date else None
            ),
            "actual_install_date": (
                case.actual_install_date.isoformat() if case.actual_install_date else None
            ),
            "closed_at": case.closed_at,
            "cancel": case.cancel.model_dump() if case.cancel else None,
            "created_at": case.created_at,
            "coordinator": case.coordinator,
        }

    def _case_public(self, case: FulfillmentCase, with_events: bool = True) -> dict:
        payload = self._case_fields(case)
        payload["terms_standing"] = self._terms_state(case.terms_version_reference)
        if with_events:
            payload["events"] = self._case_events(case.case_reference)
        return payload

    def _get_package(self, package_reference: str) -> HandoffPackage:
        package = self.config.handoff_packages.get(package_reference)
        if package is None:
            raise ToolError(
                "unknown_package",
                "No handoff package %s is on file" % package_reference,
                "package_reference",
            )
        return package

    def _get_case(self, case_reference: str) -> FulfillmentCase:
        case = self.config.fulfillment_cases.get(case_reference)
        if case is None:
            raise ToolError(
                "unknown_case",
                "No fulfillment case %s is on file" % case_reference,
                "case_reference",
            )
        return case

    def _run_checks(self, package: HandoffPackage) -> VerificationResult:
        checks: List[VerificationCheck] = []
        opportunity = self._current_opportunity(package.opportunity_reference)
        opportunity_ref = package.opportunity_reference
        if opportunity is None:
            evidence: List[str] = []
        else:
            evidence = ["%s@v%d" % (opportunity_ref, opportunity.version_number)]

        if opportunity is None:
            checks.append(
                VerificationCheck(
                    code="account_standing",
                    passed=False,
                    detail="no opportunity standing is on file for %s" % opportunity_ref,
                    evidence_refs=evidence,
                )
            )
        else:
            passed = (
                package.account_reference == opportunity.organization_reference
                and opportunity.account_standing == "active"
            )
            checks.append(
                VerificationCheck(
                    code="account_standing",
                    passed=passed,
                    detail=(
                        "%s matches current organization %s and standing is %s"
                        % (
                            package.account_reference,
                            opportunity.organization_reference,
                            opportunity.account_standing,
                        )
                        if passed
                        else "package account %s vs current organization %s with standing %s"
                        % (
                            package.account_reference,
                            opportunity.organization_reference,
                            opportunity.account_standing,
                        )
                    ),
                    evidence_refs=evidence,
                )
            )

        if opportunity is None:
            checks.append(
                VerificationCheck(
                    code="opportunity_current",
                    passed=False,
                    detail="no opportunity standing is on file for %s" % opportunity_ref,
                    evidence_refs=evidence,
                )
            )
            checks.append(
                VerificationCheck(
                    code="opportunity_closed_won",
                    passed=False,
                    detail="no opportunity standing is on file for %s" % opportunity_ref,
                    evidence_refs=evidence,
                )
            )
        else:
            checks.append(
                VerificationCheck(
                    code="opportunity_current",
                    passed=package.opportunity_version == opportunity.version_number,
                    detail="package version %d vs current version %d"
                    % (package.opportunity_version, opportunity.version_number),
                    evidence_refs=evidence,
                )
            )
            normalized = _normalize_stage(opportunity.stage)
            checks.append(
                VerificationCheck(
                    code="opportunity_closed_won",
                    passed=normalized == "closed_won",
                    detail="current stage %s" % opportunity.stage,
                    evidence_refs=evidence,
                )
            )

        latest_terms = self._latest_terms(package.terms_version_reference)
        terms_evidence = [package.terms_version_reference]
        current_terms_ref = self._current_terms_reference(opportunity_ref)
        if latest_terms is None:
            checks.append(
                VerificationCheck(
                    code="terms_current",
                    passed=False,
                    detail="no terms standing is on file for %s"
                    % package.terms_version_reference,
                    evidence_refs=terms_evidence,
                )
            )
            checks.append(
                VerificationCheck(
                    code="terms_approved",
                    passed=False,
                    detail="no terms standing is on file for %s"
                    % package.terms_version_reference,
                    evidence_refs=terms_evidence,
                )
            )
            checks.append(
                VerificationCheck(
                    code="totals_match",
                    passed=False,
                    detail="no terms standing is on file for %s"
                    % package.terms_version_reference,
                    evidence_refs=terms_evidence,
                )
            )
        else:
            terms_current = (
                current_terms_ref == package.terms_version_reference
                and latest_terms.status != "superseded"
                and latest_terms.bound_opportunity_version == package.opportunity_version
            )
            if latest_terms.status == "superseded":
                detail = "%s is superseded" % package.terms_version_reference
                if latest_terms.superseded_by_terms_version:
                    detail += " by %s" % latest_terms.superseded_by_terms_version
            elif current_terms_ref != package.terms_version_reference:
                detail = "%s is not the current terms version; %s was recorded later" % (
                    package.terms_version_reference,
                    current_terms_ref,
                )
            else:
                detail = "bound to opportunity version %d vs package version %d" % (
                    latest_terms.bound_opportunity_version,
                    package.opportunity_version,
                )
            if terms_current:
                detail = "%s is the current terms version and bound to version %d" % (
                    package.terms_version_reference,
                    package.opportunity_version,
                )
            checks.append(
                VerificationCheck(
                    code="terms_current",
                    passed=terms_current,
                    detail=detail,
                    evidence_refs=terms_evidence,
                )
            )
            checks.append(
                VerificationCheck(
                    code="terms_approved",
                    passed=latest_terms.status == "approved",
                    detail="status %s" % latest_terms.status,
                    evidence_refs=terms_evidence,
                )
            )
            mismatched = [
                field
                for field in AMOUNT_FIELDS
                if _cents(getattr(package, field)) != _cents(getattr(latest_terms, field))
            ]
            checks.append(
                VerificationCheck(
                    code="totals_match",
                    passed=not mismatched,
                    detail=(
                        "all five USD amounts match"
                        if not mismatched
                        else "mismatched amounts: %s" % ", ".join(mismatched)
                    ),
                    evidence_refs=terms_evidence,
                )
            )

        evidence_ok = bool(package.attended_appointment_reference.strip())
        evidence_detail = ""
        try:
            closed_won_instant = _to_dt(package.closed_won_at)
        except Exception:
            closed_won_instant = None
        if not evidence_ok:
            evidence_detail = "no attended appointment reference cited"
        elif closed_won_instant is None:
            evidence_ok = False
            evidence_detail = "closed_won_at %s is not a valid instant" % package.closed_won_at
        elif closed_won_instant > self._now_dt():
            evidence_ok = False
            evidence_detail = "closed_won_at %s is in the future" % package.closed_won_at
        else:
            evidence_detail = "%s cited; closed_won_at %s" % (
                package.attended_appointment_reference,
                package.closed_won_at,
            )
        checks.append(
            VerificationCheck(
                code="evidence_cited",
                passed=evidence_ok,
                detail=evidence_detail,
                evidence_refs=(
                    [package.attended_appointment_reference] if evidence_ok else []
                ),
            )
        )

        return VerificationResult(
            checked_at=self._now(),
            passed=all(check.passed for check in checks),
            checks=checks,
        )

    def _delivery_date_bounds(self, package: HandoffPackage) -> tuple:
        earliest = _add_business_days(
            self._today(), MIN_DELIVERY_LEAD_BUSINESS_DAYS
        )
        try:
            close_date = _local_date(package.closed_won_at)
        except Exception:
            close_date = None
        return earliest, close_date

    def _check_target_dates(
        self,
        package: HandoffPackage,
        delivery: date,
        install: date,
    ) -> None:
        earliest, close_date = self._delivery_date_bounds(package)
        if not _is_weekday(delivery):
            raise ToolError(
                "invalid_target_delivery_date",
                "target_delivery_date %s is a weekend day; delivery runs Monday-Friday"
                % delivery.isoformat(),
                "target_delivery_date",
            )
        if delivery < earliest:
            raise ToolError(
                "invalid_target_delivery_date",
                "target_delivery_date %s is before the earliest allowed %s (%d business days after acceptance)"
                % (delivery.isoformat(), earliest.isoformat(), MIN_DELIVERY_LEAD_BUSINESS_DAYS),
                "target_delivery_date",
            )
        if close_date is not None and delivery < close_date:
            raise ToolError(
                "invalid_target_delivery_date",
                "target_delivery_date %s is before the close-won date %s"
                % (delivery.isoformat(), close_date.isoformat()),
                "target_delivery_date",
            )
        if not _is_weekday(install):
            raise ToolError(
                "invalid_target_install_date",
                "target_install_date %s is a weekend day; installation runs Monday-Friday"
                % install.isoformat(),
                "target_install_date",
            )
        if install <= delivery:
            raise ToolError(
                "invalid_target_install_date",
                "target_install_date %s must be at least %d day after target_delivery_date %s"
                % (install.isoformat(), MIN_INSTALL_LAG_DAYS, delivery.isoformat()),
                "target_install_date",
            )

    @tool_guarded
    def get_reference_data(self) -> dict:
        """Return the closed catalogs and scheduling policy this desk enforces.

        Args:
            None.

        Returns:
            Package and case statuses, the seven verification check codes, rejection, hold,
            cancel and change reason codes, and the scheduling policy with time zone, lead
            days and USD precision. Read-only.
        """
        return {
            "package_statuses": list(PACKAGE_STATUSES),
            "case_statuses": list(CASE_STATUSES),
            "verification_check_codes": [
                {
                    "code": "account_standing",
                    "label": "Package account equals the current opportunity's organization and that account standing is active",
                },
                {
                    "code": "opportunity_current",
                    "label": "Package opportunity version equals the current opportunity version",
                },
                {
                    "code": "opportunity_closed_won",
                    "label": "Current opportunity stage is closed_won",
                },
                {
                    "code": "terms_current",
                    "label": "Package terms version is the opportunity's current terms version, is not superseded, and is bound to the package opportunity version",
                },
                {
                    "code": "terms_approved",
                    "label": "Current status of that terms version is approved",
                },
                {
                    "code": "totals_match",
                    "label": "Package USD amounts equal the approved terms version amounts field-for-field",
                },
                {
                    "code": "evidence_cited",
                    "label": "Package cites an attended appointment reference and a closed-won instant not in the future",
                },
            ],
            "rejection_reason_codes": list(REJECTION_REASON_CODES),
            "hold_reason_codes": list(HOLD_REASON_CODES),
            "cancel_reason_codes": list(CANCEL_REASON_CODES),
            "change_reason_codes": list(CHANGE_REASON_CODES),
            "scheduling_policy": {
                "time_zone": self.config.time_zone,
                "office_hours": "08:00-17:30 local, Monday-Friday",
                "delivery_install_weekdays": [
                    "Monday",
                    "Tuesday",
                    "Wednesday",
                    "Thursday",
                    "Friday",
                ],
                "min_delivery_lead_business_days": MIN_DELIVERY_LEAD_BUSINESS_DAYS,
                "min_install_lag_days": MIN_INSTALL_LAG_DAYS,
                "currency": "USD",
                "amount_precision_decimals": 2,
                "duration_unit": "minutes",
            },
        }

    @tool_guarded
    def record_opportunity_standing(
        self,
        opportunity_reference: str,
        organization_reference: str,
        contact_reference: str,
        stage: str,
        version_number: int,
        usd_estimate: float,
        account_standing: Literal["active", "credit_hold", "inactive"],
        as_of: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Mirror one AccountBook opportunity version standing into this desk.

        Appends the standing version; a version greater than or equal to the recorded current
        version becomes current, a lower version is refused. The mirror is read-only evidence
        for verification and is never a way to change peer-owned facts.

        Args:
            opportunity_reference: AccountBook opportunity identifier.
            organization_reference: AccountBook organization (account) identifier.
            contact_reference: AccountBook contact identifier.
            stage: Peer stage label; only a label normalizing to closed_won passes.
            version_number: Opportunity version number, 1 or greater.
            usd_estimate: USD estimate, non-negative, at most 2 decimals.
            account_standing: active, credit_hold or inactive; only active passes.
            as_of: ISO-8601 instant the peer standing was read; not after current_time.

        Returns:
            The recorded standing with recorded_at, recorded_by and is_current.
        """
        opportunity_reference = _require_string(
            opportunity_reference, "opportunity_reference", "invalid_argument"
        )
        organization_reference = _require_string(
            organization_reference, "organization_reference", "invalid_argument"
        )
        contact_reference = _require_string(
            contact_reference, "contact_reference", "invalid_argument"
        )
        stage = _require_string(stage, "stage", "invalid_argument")
        version_number = _require_int(
            version_number, "version_number", "invalid_version_number", 1
        )
        usd_estimate = _money(usd_estimate, "usd_estimate")
        if account_standing not in ("active", "credit_hold", "inactive"):
            raise ToolError(
                "invalid_account_standing",
                "account_standing must be active, credit_hold or inactive",
                "account_standing",
            )
        as_of_text = _require_string(as_of, "as_of", "invalid_as_of")
        try:
            as_of_dt = _to_dt(as_of_text)
        except Exception:
            raise ToolError(
                "invalid_as_of",
                "as_of must be an ISO-8601 instant, e.g. 2026-07-20T15:40:00+00:00",
                "as_of",
            )
        if as_of_dt > self._now_dt():
            raise ToolError(
                "as_of_in_future",
                "as_of %s is later than current_time %s" % (as_of_text, self._now()),
                "as_of",
            )

        current = self._current_opportunity(opportunity_reference)
        if current is not None and version_number < current.version_number:
            raise ToolError(
                "stale_opportunity_version",
                "Version %d is lower than the recorded current version %d for %s"
                % (version_number, current.version_number, opportunity_reference),
                "version_number",
            )

        standing = OpportunityStanding(
            standing_reference="%s@v%d" % (opportunity_reference, version_number),
            opportunity_reference=opportunity_reference,
            organization_reference=organization_reference,
            contact_reference=contact_reference,
            stage=stage,
            version_number=version_number,
            usd_estimate=usd_estimate,
            account_standing=account_standing,
            as_of=as_of_text,
            recorded_at=self._now(),
            recorded_by=COORDINATOR,
        )
        self._append_event(
            "opportunity_standing",
            standing.standing_reference,
            "recorded",
            {
                "version_number": version_number,
                "stage": stage,
                "account_standing": account_standing,
                "as_of": as_of_text,
            },
        )
        self.config.opportunity_standings[standing.standing_reference] = standing
        is_current = (
            self._current_opportunity(opportunity_reference) is not None
            and self._current_opportunity(opportunity_reference).standing_reference
            == standing.standing_reference
        )
        return {
            "opportunity_reference": standing.opportunity_reference,
            "organization_reference": standing.organization_reference,
            "contact_reference": standing.contact_reference,
            "stage": standing.stage,
            "version_number": standing.version_number,
            "usd_estimate": standing.usd_estimate,
            "account_standing": standing.account_standing,
            "as_of": standing.as_of,
            "recorded_at": standing.recorded_at,
            "recorded_by": standing.recorded_by,
            "is_current": is_current,
        }

    @tool_guarded
    def record_terms_standing(
        self,
        terms_version_reference: str,
        opportunity_reference: str,
        bound_opportunity_version: int,
        status: Literal["submitted", "approved", "refused", "withdrawn", "superseded"],
        usd_list_price: float,
        usd_discount: float,
        usd_freight: float,
        usd_installation: float,
        usd_net_total: float,
        payment_terms: str,
        freight_included: bool,
        installation_included: bool,
        as_of: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        decided_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        decided_by: Optional[str] = None,
        superseded_by_terms_version: Optional[str] = None,
    ) -> dict:
        """Mirror one DealDesk terms version and its current decision into this desk.

        Status only advances (submitted to approved, refused or withdrawn; approved to
        withdrawn or superseded); the bound opportunity version and the five USD amounts are
        immutable per terms version. A later record for the same version replaces it as current.

        Args:
            terms_version_reference: DealDesk terms version identifier.
            opportunity_reference: Opportunity the terms version belongs to.
            bound_opportunity_version: Opportunity version the terms version is bound to.
            status: submitted, approved, refused, withdrawn or superseded.
            usd_list_price: List price in USD, at most 2 decimals.
            usd_discount: Discount in USD, at most 2 decimals.
            usd_freight: Freight in USD, at most 2 decimals.
            usd_installation: Installation in USD, at most 2 decimals.
            usd_net_total: Net total in USD as supplied by DealDesk, never recomputed.
            payment_terms: Payment terms label, e.g. Net 30.
            freight_included: Whether freight is included in the deal.
            installation_included: Whether installation is included in the deal.
            as_of: ISO-8601 instant the peer standing was read; not after current_time.
            decided_at: Peer decision instant; required once a decision status is supplied.
            decided_by: Peer decision maker; required once a decision status is supplied.
            superseded_by_terms_version: Replacement version; required only when superseded.

        Returns:
            The recorded terms standing with recorded_at and is_current_for_opportunity.
        """
        terms_version_reference = _require_string(
            terms_version_reference, "terms_version_reference", "invalid_argument"
        )
        opportunity_reference = _require_string(
            opportunity_reference, "opportunity_reference", "invalid_argument"
        )
        bound_opportunity_version = _require_int(
            bound_opportunity_version, "bound_opportunity_version", "invalid_argument", 1
        )
        if status not in TERMS_STATUSES:
            raise ToolError(
                "invalid_status",
                "status must be one of %s" % ", ".join(TERMS_STATUSES),
                "status",
            )
        amounts = {}
        for field, value in (
            ("usd_list_price", usd_list_price),
            ("usd_discount", usd_discount),
            ("usd_freight", usd_freight),
            ("usd_installation", usd_installation),
            ("usd_net_total", usd_net_total),
        ):
            amounts[field] = _money(value, field)
        payment_terms = _require_string(payment_terms, "payment_terms", "invalid_argument")
        freight_included = _require_bool(
            freight_included, "freight_included", "invalid_argument"
        )
        installation_included = _require_bool(
            installation_included, "installation_included", "invalid_argument"
        )
        as_of_text = _require_string(as_of, "as_of", "invalid_as_of")
        try:
            as_of_dt = _to_dt(as_of_text)
        except Exception:
            raise ToolError(
                "invalid_as_of",
                "as_of must be an ISO-8601 instant, e.g. 2026-07-20T15:53:00+00:00",
                "as_of",
            )
        if as_of_dt > self._now_dt():
            raise ToolError(
                "as_of_in_future",
                "as_of %s is later than current_time %s" % (as_of_text, self._now()),
                "as_of",
            )

        if status == "submitted":
            if decided_at is not None or decided_by is not None:
                decided_at = None
                decided_by = None
            if superseded_by_terms_version is not None:
                raise ToolError(
                    "invalid_status_transition",
                    "superseded_by_terms_version is only allowed when status is superseded",
                    "superseded_by_terms_version",
                )
        else:
            decided_at = _require_string(
                decided_at or "", "decided_at", "decided_fields_required"
            )
            decided_by = _require_string(
                decided_by or "", "decided_by", "decided_fields_required"
            )
            try:
                _to_dt(decided_at)
            except Exception:
                raise ToolError(
                    "invalid_as_of",
                    "decided_at must be an ISO-8601 instant",
                    "decided_at",
                )
            if status == "superseded":
                superseded_by_terms_version = _require_string(
                    superseded_by_terms_version or "",
                    "superseded_by_terms_version",
                    "invalid_status_transition",
                )
            elif superseded_by_terms_version is not None:
                raise ToolError(
                    "invalid_status_transition",
                    "superseded_by_terms_version is only allowed when status is superseded",
                    "superseded_by_terms_version",
                )

        previous = self._latest_terms(terms_version_reference)
        if previous is not None:
            immutable = [
                ("opportunity_reference", previous.opportunity_reference, opportunity_reference),
                (
                    "bound_opportunity_version",
                    previous.bound_opportunity_version,
                    bound_opportunity_version,
                ),
                ("payment_terms", previous.payment_terms, payment_terms),
                ("freight_included", previous.freight_included, freight_included),
                ("installation_included", previous.installation_included, installation_included),
            ]
            for field in AMOUNT_FIELDS:
                immutable.append((field, getattr(previous, field), amounts[field]))
            for field, old_value, new_value in immutable:
                same = old_value == new_value
                if field in AMOUNT_FIELDS:
                    same = _cents(old_value) == _cents(new_value)
                if not same:
                    raise ToolError(
                        "terms_version_conflict",
                        "%s is already recorded for %s with %s=%s, not %s"
                        % (field, terms_version_reference, field, old_value, new_value),
                        field,
                    )
            if status != previous.status and status not in TERMS_TRANSITIONS.get(
                previous.status, []
            ):
                raise ToolError(
                    "invalid_status_transition",
                    "%s cannot move to %s for %s"
                    % (previous.status, status, terms_version_reference),
                    "status",
                )

        seq = self.config.terms_standing_seq + 1
        standing = TermsStanding(
            standing_reference="%s#%04d" % (terms_version_reference, seq),
            record_order=seq,
            terms_version_reference=terms_version_reference,
            opportunity_reference=opportunity_reference,
            bound_opportunity_version=bound_opportunity_version,
            status=status,
            decided_at=decided_at,
            decided_by=decided_by,
            usd_list_price=amounts["usd_list_price"],
            usd_discount=amounts["usd_discount"],
            usd_freight=amounts["usd_freight"],
            usd_installation=amounts["usd_installation"],
            usd_net_total=amounts["usd_net_total"],
            payment_terms=payment_terms,
            freight_included=freight_included,
            installation_included=installation_included,
            superseded_by_terms_version=superseded_by_terms_version,
            as_of=as_of_text,
            recorded_at=self._now(),
            recorded_by=COORDINATOR,
        )
        self.config.terms_standing_seq = seq
        self.config.terms_standings[standing.standing_reference] = standing
        self._append_event(
            "terms_standing",
            standing.standing_reference,
            "recorded",
            {
                "terms_version_reference": terms_version_reference,
                "status": status,
                "as_of": as_of_text,
            },
        )
        return {
            "terms_version_reference": standing.terms_version_reference,
            "opportunity_reference": standing.opportunity_reference,
            "bound_opportunity_version": standing.bound_opportunity_version,
            "status": standing.status,
            "decided_at": standing.decided_at,
            "decided_by": standing.decided_by,
            "usd_list_price": standing.usd_list_price,
            "usd_discount": standing.usd_discount,
            "usd_freight": standing.usd_freight,
            "usd_installation": standing.usd_installation,
            "usd_net_total": standing.usd_net_total,
            "payment_terms": standing.payment_terms,
            "freight_included": standing.freight_included,
            "installation_included": standing.installation_included,
            "superseded_by_terms_version": standing.superseded_by_terms_version,
            "as_of": standing.as_of,
            "recorded_at": standing.recorded_at,
            "recorded_by": standing.recorded_by,
            "is_current_for_opportunity": self._current_terms_reference(
                opportunity_reference
            )
            == terms_version_reference,
        }

    @tool_guarded
    def get_deal_standing(self, opportunity_reference: str) -> dict:
        """Show the standings verification will compare a package against.

        Args:
            opportunity_reference: Opportunity to inspect, as carried on a handoff package.

        Returns:
            The current opportunity standing, every recorded opportunity version newest
            first, and every recorded terms version for the opportunity newest first with
            current_for_opportunity and superseded flags. Read-only.
        """
        opportunity_reference = _require_string(
            opportunity_reference, "opportunity_reference", "invalid_argument"
        )
        current = self._current_opportunity(opportunity_reference)
        if current is None:
            raise ToolError(
                "unknown_opportunity",
                "No opportunity standing is on file for %s" % opportunity_reference,
                "opportunity_reference",
            )
        versions = [
            row
            for row in self.config.opportunity_standings.values()
            if row.opportunity_reference == opportunity_reference
        ]
        versions.sort(key=lambda row: (row.version_number, row.recorded_at), reverse=True)
        replacements = self._superseded_replacements()
        terms_rows = self._opportunity_terms_readings(opportunity_reference)
        seen: List[str] = []
        latest_by_reference: List[TermsStanding] = []
        for row in terms_rows:
            if row.terms_version_reference in seen:
                continue
            seen.append(row.terms_version_reference)
            latest_by_reference.append(row)
        latest_by_reference.reverse()
        current_terms_ref = (
            latest_by_reference[0].terms_version_reference if latest_by_reference else None
        )
        terms_payload = []
        for row in latest_by_reference:
            terms_payload.append(
                {
                    "terms_version_reference": row.terms_version_reference,
                    "status": row.status,
                    "bound_opportunity_version": row.bound_opportunity_version,
                    "usd_list_price": row.usd_list_price,
                    "usd_discount": row.usd_discount,
                    "usd_freight": row.usd_freight,
                    "usd_installation": row.usd_installation,
                    "usd_net_total": row.usd_net_total,
                    "payment_terms": row.payment_terms,
                    "decided_at": row.decided_at,
                    "decided_by": row.decided_by,
                    "superseded_by_terms_version": row.superseded_by_terms_version,
                    "as_of": row.as_of,
                    "recorded_at": row.recorded_at,
                    "current_for_opportunity": (
                        row.terms_version_reference == current_terms_ref
                    ),
                    "superseded": (
                        row.status == "superseded"
                        or row.terms_version_reference in replacements
                    ),
                }
            )
        return {
            "opportunity_reference": opportunity_reference,
            "current_opportunity": {
                "version_number": current.version_number,
                "organization_reference": current.organization_reference,
                "contact_reference": current.contact_reference,
                "stage": current.stage,
                "usd_estimate": current.usd_estimate,
                "account_standing": current.account_standing,
                "as_of": current.as_of,
                "recorded_at": current.recorded_at,
            },
            "opportunity_versions": [
                {
                    "version_number": row.version_number,
                    "organization_reference": row.organization_reference,
                    "stage": row.stage,
                    "usd_estimate": row.usd_estimate,
                    "account_standing": row.account_standing,
                    "as_of": row.as_of,
                    "recorded_at": row.recorded_at,
                    "is_current": row.standing_reference == current.standing_reference,
                }
                for row in versions
            ],
            "terms_versions": terms_payload,
        }

    # --------------------------------------------------------------- package intake
    @staticmethod
    def _instant_or_date(value, field: str) -> str:
        text = _require_string(value, field, "invalid_%s" % field)
        stripped = text.strip()
        try:
            date.fromisoformat(stripped)
        except ValueError:
            try:
                _to_dt(stripped)
            except Exception:
                raise ToolError(
                    "invalid_%s" % field,
                    "%s must be an ISO-8601 instant or date, e.g. 2026-07-17T22:45:00+00:00"
                    % field,
                    field,
                )
        return text

    @staticmethod
    def _instant(value, field: str) -> str:
        text = _require_string(value, field, "invalid_%s" % field)
        try:
            _to_dt(text.strip())
        except Exception:
            raise ToolError(
                "invalid_%s" % field,
                "%s must be an ISO-8601 instant with offset" % field,
                field,
            )
        return text

    def _clean_package_values(self, values: dict) -> dict:
        cleaned = {}
        for field in (
            "account_reference",
            "opportunity_reference",
            "terms_version_reference",
            "attended_appointment_reference",
        ):
            cleaned[field] = _require_string(values[field], field, "invalid_%s" % field)
        cleaned["opportunity_version"] = _require_int(
            values["opportunity_version"],
            "opportunity_version",
            "invalid_opportunity_version",
            1,
        )
        cleaned["site_count"] = _require_int(
            values["site_count"], "site_count", "invalid_site_count", 1
        )
        for field in AMOUNT_FIELDS:
            cleaned[field] = _money(values[field], field)
        cleaned["closed_won_at"] = self._instant_or_date(
            values["closed_won_at"], "closed_won_at"
        )
        cleaned["issued_at"] = self._instant(values["issued_at"], "issued_at")
        if _to_dt(cleaned["issued_at"].strip()) > self._now_dt():
            raise ToolError(
                "issued_at_in_future",
                "issued_at %s is later than current_time %s"
                % (cleaned["issued_at"], self._now()),
                "issued_at",
            )
        return cleaned

    @tool_guarded
    def record_handoff_package(
        self,
        package_reference: str,
        account_reference: str,
        opportunity_reference: str,
        opportunity_version: int,
        terms_version_reference: str,
        usd_list_price: float,
        usd_discount: float,
        usd_freight: float,
        usd_installation: float,
        usd_net_total: float,
        attended_appointment_reference: str,
        closed_won_at: str,
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        site_count: int,
    ) -> dict:
        """Record a DealDesk handoff package by its peer reference for verification and decision.

        Idempotent on package_reference: an identical re-record returns the existing package
        with unchanged true and writes nothing; differing peer-named values are refused, so a
        transcription error must go through correct_handoff_package before any decision.

        Args:
            package_reference: Peer-issued package identifier; the sole lookup key.
            account_reference: Account reference named by the package.
            opportunity_reference: Opportunity reference named by the package.
            opportunity_version: Opportunity version the deal closed against, 1 or greater.
            terms_version_reference: Approved terms version reference named by the package.
            usd_list_price: USD list price, non-negative, at most 2 decimals.
            usd_discount: USD discount, non-negative, at most 2 decimals.
            usd_freight: USD freight, non-negative, at most 2 decimals.
            usd_installation: USD installation, non-negative, at most 2 decimals.
            usd_net_total: USD net total as issued, never re-priced here.
            attended_appointment_reference: Cited attended demo reference; may be empty, which
                fails the evidence_cited check.
            closed_won_at: Close-won ISO-8601 instant or date; a future value fails evidence.
            issued_at: ISO-8601 instant DealDesk issued the package; not after current_time.
            site_count: Number of deal sites, at least 1.

        Returns:
            The full package record in status received with verification, decision and
            corrections, plus unchanged (true when an identical package already existed).
        """
        package_reference = _require_string(
            package_reference, "package_reference", "invalid_argument"
        )
        cleaned = self._clean_package_values(
            {
                "account_reference": account_reference,
                "opportunity_reference": opportunity_reference,
                "opportunity_version": opportunity_version,
                "terms_version_reference": terms_version_reference,
                "usd_list_price": usd_list_price,
                "usd_discount": usd_discount,
                "usd_freight": usd_freight,
                "usd_installation": usd_installation,
                "usd_net_total": usd_net_total,
                "attended_appointment_reference": attended_appointment_reference,
                "closed_won_at": closed_won_at,
                "issued_at": issued_at,
                "site_count": site_count,
            }
        )
        existing = self.config.handoff_packages.get(package_reference)
        if existing is not None:
            differing = None
            for field, new_value in cleaned.items():
                old_value = getattr(existing, field)
                if field in AMOUNT_FIELDS:
                    if _cents(old_value) != _cents(new_value):
                        differing = field
                        break
                elif old_value != new_value:
                    differing = field
                    break
            if differing is None:
                return self._package_public(existing, unchanged=True)
            raise ToolError(
                "package_reference_conflict",
                "%s is already recorded with different %s; correct it before a decision or "
                "request a new package" % (package_reference, differing),
                "package_reference",
            )

        order = self.config.package_order_seq + 1
        package = HandoffPackage(
            package_reference=package_reference,
            account_reference=cleaned["account_reference"],
            opportunity_reference=cleaned["opportunity_reference"],
            opportunity_version=cleaned["opportunity_version"],
            terms_version_reference=cleaned["terms_version_reference"],
            usd_list_price=cleaned["usd_list_price"],
            usd_discount=cleaned["usd_discount"],
            usd_freight=cleaned["usd_freight"],
            usd_installation=cleaned["usd_installation"],
            usd_net_total=cleaned["usd_net_total"],
            attended_appointment_reference=cleaned["attended_appointment_reference"],
            closed_won_at=cleaned["closed_won_at"],
            issued_at=cleaned["issued_at"],
            received_at=self._now(),
            site_count=cleaned["site_count"],
            coordinator=COORDINATOR,
            status="received",
            record_order=order,
        )
        self.config.package_order_seq = order
        self.config.handoff_packages[package_reference] = package
        self._append_event(
            "package",
            package_reference,
            "recorded",
            {"status": "received", "opportunity_version": package.opportunity_version},
        )
        return self._package_public(package)

    @tool_guarded
    def correct_handoff_package(
        self,
        package_reference: str,
        reason: str,
        new_package_reference: Optional[str] = None,
        new_account_reference: Optional[str] = None,
        new_opportunity_reference: Optional[str] = None,
        new_opportunity_version: Optional[int] = None,
        new_terms_version_reference: Optional[str] = None,
        new_usd_list_price: Optional[float] = None,
        new_usd_discount: Optional[float] = None,
        new_usd_freight: Optional[float] = None,
        new_usd_installation: Optional[float] = None,
        new_usd_net_total: Optional[float] = None,
        new_attended_appointment_reference: Optional[str] = None,
        new_closed_won_at: Optional[str] = None,
        new_site_count: Optional[int] = None,
    ) -> dict:
        """Repair a transcription error in a recorded package before any decision.

        Allowed only while the package is received or verified; once a decision exists the only
        repair is cancel_fulfillment_case with reason mis_keyed_package and a fresh intake. The
        stored verification is cleared because it was computed from superseded values.

        Args:
            package_reference: Package to correct, from list_handoff_packages.
            reason: Why the correction is needed; stored on every correction entry.
            new_package_reference: Corrected peer package reference when mis-keyed.
            new_account_reference: Corrected account reference.
            new_opportunity_reference: Corrected opportunity reference.
            new_opportunity_version: Corrected opportunity version, 1 or greater.
            new_terms_version_reference: Corrected terms version reference.
            new_usd_list_price: Corrected USD list price, at most 2 decimals.
            new_usd_discount: Corrected USD discount, at most 2 decimals.
            new_usd_freight: Corrected USD freight, at most 2 decimals.
            new_usd_installation: Corrected USD installation, at most 2 decimals.
            new_usd_net_total: Corrected USD net total, at most 2 decimals.
            new_attended_appointment_reference: Corrected attended appointment reference.
            new_closed_won_at: Corrected close-won ISO-8601 instant or date.
            new_site_count: Corrected site count, at least 1.

        Returns:
            The updated package record in status received with the appended correction entries
            and verification cleared.
        """
        package_reference = _require_string(
            package_reference, "package_reference", "invalid_argument"
        )
        reason = _require_text(reason, "reason", "reason_required")
        package = self._get_package(package_reference)
        if package.status in ("accepted", "rejected"):
            raise ToolError(
                "package_already_decided",
                "%s is %s; changes must go through the fulfillment case"
                % (package_reference, package.status),
                "package_reference",
            )

        supplied = {
            "account_reference": new_account_reference,
            "opportunity_reference": new_opportunity_reference,
            "opportunity_version": new_opportunity_version,
            "terms_version_reference": new_terms_version_reference,
            "usd_list_price": new_usd_list_price,
            "usd_discount": new_usd_discount,
            "usd_freight": new_usd_freight,
            "usd_installation": new_usd_installation,
            "usd_net_total": new_usd_net_total,
            "attended_appointment_reference": new_attended_appointment_reference,
            "closed_won_at": new_closed_won_at,
            "site_count": new_site_count,
        }
        # issued_at is not correctable here, so carry the stored value into validation.
        merged = {"issued_at": package.issued_at}
        for field in supplied:
            merged[field] = (
                getattr(package, field) if supplied[field] is None else supplied[field]
            )
        cleaned = self._clean_package_values(merged)
        target_reference = (
            package_reference
            if new_package_reference is None
            else _require_string(
                new_package_reference, "new_package_reference", "invalid_argument"
            )
        )
        if target_reference != package_reference:
            if target_reference in self.config.handoff_packages:
                raise ToolError(
                    "package_reference_conflict",
                    "%s is already recorded; choose a package reference that is not in use"
                    % target_reference,
                    "new_package_reference",
                )

        changed: List[PackageCorrection] = []
        for field, new_value in cleaned.items():
            old_value = getattr(package, field)
            same = old_value == new_value
            if field in AMOUNT_FIELDS:
                same = _cents(old_value) == _cents(new_value)
            if same:
                continue
            changed.append(
                PackageCorrection(
                    field=field,
                    previous_value=old_value,
                    new_value=new_value,
                    reason=reason,
                    corrected_at=self._now(),
                    corrected_by=COORDINATOR,
                )
            )
        if target_reference != package_reference:
            changed.append(
                PackageCorrection(
                    field="package_reference",
                    previous_value=package_reference,
                    new_value=target_reference,
                    reason=reason,
                    corrected_at=self._now(),
                    corrected_by=COORDINATOR,
                )
            )
        if not changed:
            return self._package_public(package, unchanged=True)

        if target_reference != package_reference:
            del self.config.handoff_packages[package_reference]
            package.package_reference = target_reference
            self.config.handoff_packages[target_reference] = package
            # The trail must keep resolving: re-point this package's existing events at the
            # corrected reference so no event names a package that is no longer on file.
            for event in self.config.events.values():
                if (
                    event.subject_type == "package"
                    and event.subject_reference == package_reference
                ):
                    event.subject_reference = target_reference
        for field, new_value in cleaned.items():
            setattr(package, field, new_value)
        package.corrections = list(package.corrections) + changed
        package.verification = None
        package.status = "received"
        self._append_event(
            "package",
            target_reference,
            "corrected",
            {
                "reason": reason,
                "fields": [row.field for row in changed],
            },
        )
        return self._package_public(package)

    @tool_guarded
    def list_handoff_packages(
        self,
        status: Optional[Literal["received", "verified", "accepted", "rejected"]] = None,
        opportunity_reference: Optional[str] = None,
        received_from: Optional[str] = None,
        received_to: Optional[str] = None,
    ) -> dict:
        """List recorded handoff packages with the filters needed to pick one for intake work.

        Args:
            status: Keep only packages in this status.
            opportunity_reference: Keep only packages naming this opportunity.
            received_from: Earliest local received date, inclusive, as YYYY-MM-DD.
            received_to: Latest local received date, inclusive, as YYYY-MM-DD.

        Returns:
            packages ordered by received_at descending, each with package_reference, status,
            opportunity_reference, account_reference, terms_version_reference, received_at and
            case_reference, plus count. Read-only.
        """
        if status is not None and status not in PACKAGE_STATUSES:
            raise ToolError(
                "invalid_argument",
                "status must be one of %s" % ", ".join(PACKAGE_STATUSES),
                "status",
            )
        if opportunity_reference is not None:
            opportunity_reference = _require_string(
                opportunity_reference, "opportunity_reference", "invalid_argument"
            )
        start = (
            None
            if received_from is None
            else _require_date(received_from, "received_from", "invalid_date")
        )
        end = (
            None
            if received_to is None
            else _require_date(received_to, "received_to", "invalid_date")
        )
        rows = []
        for package in self.config.handoff_packages.values():
            if status is not None and package.status != status:
                continue
            if (
                opportunity_reference is not None
                and package.opportunity_reference != opportunity_reference
            ):
                continue
            try:
                received_date = _local_date(package.received_at)
            except Exception:
                received_date = None
            if start is not None and (received_date is None or received_date < start):
                continue
            if end is not None and (received_date is None or received_date > end):
                continue
            rows.append(package)
        rows.sort(key=lambda row: (row.received_at, row.record_order), reverse=True)
        return {
            "packages": [
                {
                    "package_reference": row.package_reference,
                    "status": row.status,
                    "opportunity_reference": row.opportunity_reference,
                    "account_reference": row.account_reference,
                    "terms_version_reference": row.terms_version_reference,
                    "received_at": row.received_at,
                    "case_reference": row.case_reference,
                }
                for row in rows
            ],
            "count": len(rows),
        }

    @tool_guarded
    def get_handoff_package(self, package_reference: str) -> dict:
        """Read one handoff package in full, including its verification, decision and events.

        Args:
            package_reference: Package to read, from list_handoff_packages or a prior write.

        Returns:
            Peer-named contents, status, the latest verification with per-check detail,
            decision, corrections, case_reference once accepted, and the package event trail.
            Read-only.
        """
        package_reference = _require_string(
            package_reference, "package_reference", "invalid_argument"
        )
        package = self._get_package(package_reference)
        payload = self._package_public(package)
        payload.pop("unchanged", None)
        payload["events"] = self._package_events(package.package_reference)
        return payload

    # -------------------------------------------------------------- decision
    @tool_guarded
    def verify_handoff_package(self, package_reference: str) -> dict:
        """Run the seven-check standing comparison for a package and store the result.

        Allowed while the package is received or verified; a point-in-time read of the current
        opportunity and terms standings that makes no accept or reject decision. Acceptance
        re-runs the whole check set, so a stored pass never carries a package through a later
        standing change.

        Args:
            package_reference: Package to verify, from list_handoff_packages.

        Returns:
            package_reference, resulting status (verified when every check passed, otherwise
            received), the stored verification with per-check detail, and failing_check_codes.
        """
        package_reference = _require_string(
            package_reference, "package_reference", "invalid_argument"
        )
        package = self._get_package(package_reference)
        if package.status in ("accepted", "rejected"):
            raise ToolError(
                "package_already_decided",
                "%s is %s and can no longer be verified"
                % (package_reference, package.status),
                "package_reference",
            )
        verification = self._run_checks(package)
        package.verification = verification
        package.status = "verified" if verification.passed else "received"
        failing = [check.code for check in verification.checks if not check.passed]
        self._append_event(
            "package",
            package.package_reference,
            "verified" if verification.passed else "verification_failed",
            {
                "passed": verification.passed,
                "failing_check_codes": failing,
            },
        )
        return {
            "package_reference": package.package_reference,
            "status": package.status,
            "verification": verification.model_dump(),
            "failing_check_codes": failing,
        }

    @tool_guarded
    def accept_handoff_package(
        self,
        package_reference: str,
        target_delivery_date: str,
        target_install_date: str,
        install_duration_minutes: Optional[int] = None,
        site_note: Optional[str] = None,
    ) -> dict:
        """Accept a verified-in-place package and open its single fulfillment case.

        Re-runs all seven checks against the current standings, so a package verified before a
        standing changed is refused. On success the package becomes accepted and one open case
        is opened carrying the approved terms version, USD totals and target dates; a repeat
        call on an accepted package returns the same case.

        Args:
            package_reference: Package being accepted, from list_handoff_packages.
            target_delivery_date: Planned delivery date, YYYY-MM-DD weekday, at least three
                business days after acceptance and not before the close-won date.
            target_install_date: Planned installation date, YYYY-MM-DD weekday, at least one
                day after target_delivery_date.
            install_duration_minutes: Planned installation duration in minutes; positive when
                supplied.
            site_note: Free-text note naming the install sites.

        Returns:
            package_reference, package_status, the decision, the opened case and unchanged
            (true when the package was already accepted and the same case is returned).
        """
        package_reference = _require_string(
            package_reference, "package_reference", "invalid_argument"
        )
        package = self._get_package(package_reference)
        if package.status == "rejected":
            raise ToolError(
                "package_already_rejected",
                "%s is rejected; recovery needs a fresh package from DealDesk"
                % package_reference,
                "package_reference",
            )
        if package.status == "accepted":
            case = self.config.fulfillment_cases.get(package.case_reference or "")
            if case is None:
                raise ToolError(
                    "package_already_decided",
                    "%s is accepted but its case record is missing" % package_reference,
                    "package_reference",
                )
            return {
                "package_reference": package.package_reference,
                "package_status": package.status,
                "decision": (
                    package.decision.model_dump() if package.decision else None
                ),
                "case": self._case_public(case, with_events=False),
                "unchanged": True,
            }

        if install_duration_minutes is not None:
            install_duration_minutes = _require_int(
                install_duration_minutes, "install_duration_minutes", "invalid_duration", 1
            )
        if site_note is not None:
            site_note = _require_string(site_note, "site_note", "invalid_argument")

        verification = self._run_checks(package)
        if not verification.passed:
            failing = [check.code for check in verification.checks if not check.passed]
            raise ToolError(
                "verification_failed",
                "Verification failed for %s on %s"
                % (package_reference, ", ".join(failing)),
                "package_reference",
                failing_check_codes=failing,
            )

        delivery = _require_date(
            target_delivery_date, "target_delivery_date", "invalid_target_delivery_date"
        )
        install = _require_date(
            target_install_date, "target_install_date", "invalid_target_install_date"
        )
        self._check_target_dates(package, delivery, install)

        for existing in self.config.fulfillment_cases.values():
            if (
                existing.opportunity_reference == package.opportunity_reference
                and existing.terms_version_reference == package.terms_version_reference
                and existing.status != "cancelled"
            ):
                raise ToolError(
                    "duplicate_case_exists",
                    "%s already holds a %s case for %s with terms version %s"
                    % (
                        existing.case_reference,
                        existing.status,
                        package.opportunity_reference,
                        package.terms_version_reference,
                    ),
                    "package_reference",
                )

        latest_terms = self._latest_terms(package.terms_version_reference)
        if latest_terms is None:
            raise ToolError(
                "verification_failed",
                "No terms standing is on file for %s" % package.terms_version_reference,
                "package_reference",
            )

        case_reference = self._next_case_reference()
        case = FulfillmentCase(
            case_reference=case_reference,
            package_reference=package.package_reference,
            account_reference=package.account_reference,
            opportunity_reference=package.opportunity_reference,
            opportunity_version=package.opportunity_version,
            terms_version_reference=package.terms_version_reference,
            usd_list_price=package.usd_list_price,
            usd_discount=package.usd_discount,
            usd_freight=package.usd_freight,
            usd_installation=package.usd_installation,
            usd_net_total=package.usd_net_total,
            payment_terms=latest_terms.payment_terms,
            target_delivery_date=delivery,
            target_install_date=install,
            install_duration_minutes=install_duration_minutes,
            site_note=site_note,
            status="open",
            created_at=self._now(),
            coordinator=COORDINATOR,
        )
        self.config.fulfillment_cases[case_reference] = case
        package.verification = verification
        package.status = "accepted"
        package.case_reference = case_reference
        package.decision = PackageDecision(
            outcome="accepted",
            reason_code=None,
            note=None,
            decided_at=self._now(),
            case_reference=case_reference,
        )
        self._append_event(
            "package",
            package.package_reference,
            "accepted",
            {"case_reference": case_reference, "passed": True},
        )
        self._append_event(
            "case",
            case_reference,
            "case_opened",
            {
                "package_reference": package.package_reference,
                "target_delivery_date": delivery.isoformat(),
                "target_install_date": install.isoformat(),
            },
        )
        return {
            "package_reference": package.package_reference,
            "package_status": package.status,
            "decision": package.decision.model_dump(),
            "case": self._case_public(case, with_events=False),
            "unchanged": False,
        }

    @tool_guarded
    def reject_handoff_package(
        self,
        package_reference: str,
        reason_code: Literal[
            "terms_version_superseded",
            "terms_approval_withdrawn",
            "opportunity_version_stale",
            "deal_not_closed_won",
            "amount_mismatch",
            "account_mismatch",
            "duplicate_case_exists",
            "evidence_missing",
            "package_incomplete",
            "other",
        ],
        note: Optional[str] = None,
    ) -> dict:
        """Record a coded rejection of a package that cannot be fulfilled as issued.

        No case is opened and the package stays readable with any prior verification detail. A
        rejected reference is never revived: recovery is a fresh package from DealDesk naming
        the now-standing terms version. A repeat rejection with the same reason is a no-op.

        Args:
            package_reference: Package being rejected, from list_handoff_packages.
            reason_code: Rejection reason from the closed catalog; other requires a note.
            note: Free-text explanation of the rejection.

        Returns:
            package_reference, status rejected, the decision, the retained verification,
            case_reference null and unchanged (true for an identical repeat rejection).
        """
        package_reference = _require_string(
            package_reference, "package_reference", "invalid_argument"
        )
        if reason_code not in REJECTION_REASON_CODES:
            raise ToolError(
                "unknown_reason_code",
                "reason_code must be one of %s" % ", ".join(REJECTION_REASON_CODES),
                "reason_code",
            )
        if note is not None:
            note = _require_string(note, "note", "invalid_argument")
        if reason_code == "other" and not (note or "").strip():
            raise ToolError(
                "note_required",
                "note is required when reason_code is other",
                "note",
            )
        package = self._get_package(package_reference)
        if package.status == "accepted":
            raise ToolError(
                "package_already_accepted",
                "%s is accepted and opened case %s; cancel the case instead"
                % (package_reference, package.case_reference),
                "package_reference",
            )
        if package.status == "rejected":
            previous = package.decision
            if previous is not None and previous.reason_code == reason_code:
                return {
                    "package_reference": package.package_reference,
                    "status": package.status,
                    "decision": previous.model_dump(),
                    "verification": (
                        package.verification.model_dump()
                        if package.verification
                        else None
                    ),
                    "case_reference": package.case_reference,
                    "unchanged": True,
                }
            raise ToolError(
                "package_already_decided",
                "%s is already rejected with reason %s"
                % (package_reference, previous.reason_code if previous else None),
                "package_reference",
            )
        package.status = "rejected"
        package.decision = PackageDecision(
            outcome="rejected",
            reason_code=reason_code,
            note=note,
            decided_at=self._now(),
            case_reference=None,
        )
        self._append_event(
            "package",
            package.package_reference,
            "rejected",
            {"reason_code": reason_code, "note": note or ""},
        )
        return {
            "package_reference": package.package_reference,
            "status": package.status,
            "decision": package.decision.model_dump(),
            "verification": (
                package.verification.model_dump() if package.verification else None
            ),
            "case_reference": package.case_reference,
            "unchanged": False,
        }

    # ---------------------------------------------------------------- cases
    def _check_case_target_dates(
        self, case: FulfillmentCase, delivery: date, install: date
    ) -> None:
        try:
            accepted_on = _local_date(case.created_at)
        except Exception:
            accepted_on = self._today()
        earliest = _add_business_days(accepted_on, MIN_DELIVERY_LEAD_BUSINESS_DAYS)
        close_date = None
        package = self.config.handoff_packages.get(case.package_reference)
        if package is not None:
            try:
                close_date = _local_date(package.closed_won_at)
            except Exception:
                close_date = None
        if not _is_weekday(delivery):
            raise ToolError(
                "invalid_target_delivery_date",
                "target_delivery_date %s is a weekend day; delivery runs Monday-Friday"
                % delivery.isoformat(),
                "target_delivery_date",
            )
        if delivery < earliest:
            raise ToolError(
                "invalid_target_delivery_date",
                "target_delivery_date %s is before the earliest allowed %s (%d business days after acceptance on %s)"
                % (
                    delivery.isoformat(),
                    earliest.isoformat(),
                    MIN_DELIVERY_LEAD_BUSINESS_DAYS,
                    accepted_on.isoformat(),
                ),
                "target_delivery_date",
            )
        if close_date is not None and delivery < close_date:
            raise ToolError(
                "invalid_target_delivery_date",
                "target_delivery_date %s is before the close-won date %s"
                % (delivery.isoformat(), close_date.isoformat()),
                "target_delivery_date",
            )
        if not _is_weekday(install):
            raise ToolError(
                "invalid_target_install_date",
                "target_install_date %s is a weekend day; installation runs Monday-Friday"
                % install.isoformat(),
                "target_install_date",
            )
        if install <= delivery:
            raise ToolError(
                "invalid_target_install_date",
                "target_install_date %s must be at least %d day after target_delivery_date %s"
                % (install.isoformat(), MIN_INSTALL_LAG_DAYS, delivery.isoformat()),
                "target_install_date",
            )

    @tool_guarded
    def list_fulfillment_cases(
        self,
        status: Optional[Literal["open", "on_hold", "closed", "cancelled"]] = None,
        account_reference: Optional[str] = None,
        opportunity_reference: Optional[str] = None,
    ) -> dict:
        """List fulfillment cases so a case reference can be carried into the next action.

        Args:
            status: Keep only cases in this status.
            account_reference: Keep only cases shipping against this account.
            opportunity_reference: Keep only cases accepted from this opportunity.

        Returns:
            cases ordered by created_at descending, each with case_reference, status,
            package_reference, account_reference, opportunity_reference,
            terms_version_reference, target dates and usd_net_total, plus count. Read-only.
        """
        if status is not None and status not in CASE_STATUSES:
            raise ToolError(
                "invalid_argument",
                "status must be one of %s" % ", ".join(CASE_STATUSES),
                "status",
            )
        if account_reference is not None:
            account_reference = _require_string(
                account_reference, "account_reference", "invalid_argument"
            )
        if opportunity_reference is not None:
            opportunity_reference = _require_string(
                opportunity_reference, "opportunity_reference", "invalid_argument"
            )
        rows = []
        for case in self.config.fulfillment_cases.values():
            if status is not None and case.status != status:
                continue
            if (
                account_reference is not None
                and case.account_reference != account_reference
            ):
                continue
            if (
                opportunity_reference is not None
                and case.opportunity_reference != opportunity_reference
            ):
                continue
            rows.append(case)
        rows.sort(key=lambda row: (row.created_at, row.case_reference), reverse=True)
        return {
            "cases": [
                {
                    "case_reference": row.case_reference,
                    "status": row.status,
                    "package_reference": row.package_reference,
                    "account_reference": row.account_reference,
                    "opportunity_reference": row.opportunity_reference,
                    "terms_version_reference": row.terms_version_reference,
                    "target_delivery_date": row.target_delivery_date.isoformat(),
                    "target_install_date": row.target_install_date.isoformat(),
                    "usd_net_total": row.usd_net_total,
                }
                for row in rows
            ],
            "count": len(rows),
        }

    @tool_guarded
    def get_fulfillment_case(self, case_reference: str) -> dict:
        """Read one fulfillment case in full with its derived terms standing.

        Args:
            case_reference: Case to read, from list_fulfillment_cases or an acceptance result.

        Returns:
            The accepted package references, approved terms version and USD totals, target and
            actual dates, hold and cancel records, event trail, and a derived terms_standing of
            current or not_current with its blocking reason. Read-only.
        """
        case_reference = _require_string(
            case_reference, "case_reference", "invalid_argument"
        )
        case = self._get_case(case_reference)
        return self._case_public(case)

    @tool_guarded
    def correct_fulfillment_case(
        self,
        case_reference: str,
        change_reason_code: Literal[
            "customer_request", "stock_delay", "site_not_ready", "permit_delay", "other"
        ],
        note: Optional[str] = None,
        new_target_delivery_date: Optional[str] = None,
        new_target_install_date: Optional[str] = None,
        new_install_duration_minutes: Optional[int] = None,
        new_site_note: Optional[str] = None,
    ) -> dict:
        """Reschedule or amend a case's target dates, install duration or site note.

        Allowed while the case is open or on hold; earlier targets stay readable in the event
        trail. Amounts, payment terms and references are never caller-supplied here.

        Args:
            case_reference: Case to amend, from list_fulfillment_cases.
            change_reason_code: customer_request, stock_delay, site_not_ready, permit_delay or
                other.
            note: Explanation of the change; required when change_reason_code is other.
            new_target_delivery_date: Replacement delivery date, YYYY-MM-DD weekday, at least
                three business days after acceptance and not before the close-won date.
            new_target_install_date: Replacement install date, YYYY-MM-DD weekday, at least one
                day after the resulting delivery date.
            new_install_duration_minutes: Replacement install duration in minutes, positive.
            new_site_note: Replacement site note.

        Returns:
            The updated case with status, resulting targets, the recorded change (reason, note,
            from and to values) and terms_standing.
        """
        case_reference = _require_string(
            case_reference, "case_reference", "invalid_argument"
        )
        if change_reason_code not in CHANGE_REASON_CODES:
            raise ToolError(
                "unknown_reason_code",
                "change_reason_code must be one of %s" % ", ".join(CHANGE_REASON_CODES),
                "change_reason_code",
            )
        if note is not None:
            note = _require_string(note, "note", "invalid_argument")
        if change_reason_code == "other" and not (note or "").strip():
            raise ToolError(
                "note_required",
                "note is required when change_reason_code is other",
                "note",
            )
        case = self._get_case(case_reference)
        if case.status not in ("open", "on_hold"):
            raise ToolError(
                "case_not_amendable",
                "%s is %s and its targets can no longer change"
                % (case_reference, case.status),
                "case_reference",
            )
        if (
            new_target_delivery_date is None
            and new_target_install_date is None
            and new_install_duration_minutes is None
            and new_site_note is None
        ):
            raise ToolError(
                "no_changes_supplied",
                "Supply at least one of new_target_delivery_date, new_target_install_date, "
                "new_install_duration_minutes or new_site_note",
                "case_reference",
            )

        delivery = case.target_delivery_date
        if new_target_delivery_date is not None:
            delivery = _require_date(
                new_target_delivery_date,
                "new_target_delivery_date",
                "invalid_target_delivery_date",
            )
        install = case.target_install_date
        if new_target_install_date is not None:
            install = _require_date(
                new_target_install_date,
                "new_target_install_date",
                "invalid_target_install_date",
            )
        duration = case.install_duration_minutes
        if new_install_duration_minutes is not None:
            duration = _require_int(
                new_install_duration_minutes,
                "new_install_duration_minutes",
                "invalid_duration",
                1,
            )
        site_note = case.site_note
        if new_site_note is not None:
            site_note = _require_string(new_site_note, "new_site_note", "invalid_argument")

        self._check_case_target_dates(case, delivery, install)

        previous = {
            "target_delivery_date": case.target_delivery_date.isoformat(),
            "target_install_date": case.target_install_date.isoformat(),
            "install_duration_minutes": case.install_duration_minutes,
            "site_note": case.site_note,
        }
        case.target_delivery_date = delivery
        case.target_install_date = install
        case.install_duration_minutes = duration
        case.site_note = site_note
        current = {
            "target_delivery_date": delivery.isoformat(),
            "target_install_date": install.isoformat(),
            "install_duration_minutes": duration,
            "site_note": site_note,
        }
        changed = [
            field for field in previous if previous[field] != current[field]
        ]
        self._append_event(
            "case",
            case.case_reference,
            "rescheduled",
            {
                "reason_code": change_reason_code,
                "note": note or "",
                "fields": changed,
                "from_delivery": previous["target_delivery_date"],
                "to_delivery": current["target_delivery_date"],
                "from_install": previous["target_install_date"],
                "to_install": current["target_install_date"],
            },
        )
        payload = self._case_public(case, with_events=False)
        payload["change"] = {
            "reason_code": change_reason_code,
            "note": note,
            "changed_at": self._now(),
            "from": previous,
            "to": current,
        }
        return payload

    @tool_guarded
    def hold_fulfillment_case(
        self,
        case_reference: str,
        reason_code: Literal[
            "awaiting_stock",
            "site_not_ready",
            "customer_request",
            "credit_review",
            "permit_pending",
            "other",
        ],
        note: Optional[str] = None,
    ) -> dict:
        """Put an open case on hold with a coded reason, keeping its targets and terms.

        Used to park fulfillment pending stock, site readiness, permits, credit review or a
        fresh package after an approval was withdrawn. Only an open case can be held.

        Args:
            case_reference: Case to hold, from list_fulfillment_cases.
            reason_code: awaiting_stock, site_not_ready, customer_request, credit_review,
                permit_pending or other.
            note: Explanation of the hold; required when reason_code is other.

        Returns:
            The case with status on_hold, the stored hold record, unchanged targets and the
            derived terms_standing.
        """
        case_reference = _require_string(
            case_reference, "case_reference", "invalid_argument"
        )
        if reason_code not in HOLD_REASON_CODES:
            raise ToolError(
                "unknown_reason_code",
                "reason_code must be one of %s" % ", ".join(HOLD_REASON_CODES),
                "reason_code",
            )
        if note is not None:
            note = _require_string(note, "note", "invalid_argument")
        if reason_code == "other" and not (note or "").strip():
            raise ToolError(
                "note_required",
                "note is required when reason_code is other",
                "note",
            )
        case = self._get_case(case_reference)
        if case.status != "open":
            raise ToolError(
                "invalid_case_status",
                "%s is %s; only an open case can be held"
                % (case_reference, case.status),
                "case_reference",
            )
        case.status = "on_hold"
        case.hold = HoldRecord(
            reason_code=reason_code, note=note, held_at=self._now()
        )
        self._append_event(
            "case",
            case.case_reference,
            "held",
            {"reason_code": reason_code, "note": note or ""},
        )
        return self._case_public(case, with_events=False)

    @tool_guarded
    def release_fulfillment_case(self, case_reference: str, note: str) -> dict:
        """Return a held case to open once the blocking condition clears.

        The hold record is retained for history and the note explains what cleared it.

        Args:
            case_reference: Held case to release, from list_fulfillment_cases.
            note: What cleared the hold, e.g. stock received or site ready; must not be blank.

        Returns:
            The case with status open, released_at, the retained hold record, unchanged targets
            and the derived terms_standing.
        """
        case_reference = _require_string(
            case_reference, "case_reference", "invalid_argument"
        )
        note = _require_text(note, "note", "note_required")
        case = self._get_case(case_reference)
        if case.status != "on_hold":
            raise ToolError(
                "invalid_case_status",
                "%s is %s, not on_hold" % (case_reference, case.status),
                "case_reference",
            )
        case.status = "open"
        case.released_at = self._now()
        self._append_event(
            "case", case.case_reference, "released", {"note": note}
        )
        return self._case_public(case, with_events=False)

    @tool_guarded
    def close_fulfillment_case(
        self,
        case_reference: str,
        actual_delivery_date: str,
        actual_install_date: str,
    ) -> dict:
        """Close a delivered case with its actual delivery and installation dates.

        Refused while the case is on hold and when the deal's terms approval is no longer
        current, so a withdrawn or superseded approval cannot be fulfilled silently; hold or
        cancel is the supported path then. Actual dates need not equal the targets, which stay
        on record.

        Args:
            case_reference: Case being closed, from list_fulfillment_cases.
            actual_delivery_date: Date delivered, YYYY-MM-DD weekday, not in the future.
            actual_install_date: Date installation completed, YYYY-MM-DD weekday, not in the
                future and not before actual_delivery_date.

        Returns:
            The closed case with actual and target dates, closed_at, terms version, USD net
            total and the derived terms_standing.
        """
        case_reference = _require_string(
            case_reference, "case_reference", "invalid_argument"
        )
        case = self._get_case(case_reference)
        if case.status != "open":
            raise ToolError(
                "invalid_case_status",
                "%s is %s; only an open case can be closed"
                % (case_reference, case.status),
                "case_reference",
            )
        terms_state = self._terms_state(case.terms_version_reference)
        if terms_state.get("state") != "current":
            raise ToolError(
                "terms_not_current",
                "%s is not current (%s); hold or cancel the case instead of closing"
                % (case.terms_version_reference, terms_state.get("blocking_reason")),
                "case_reference",
            )
        delivery = _require_date(
            actual_delivery_date, "actual_delivery_date", "invalid_actual_delivery_date"
        )
        install = _require_date(
            actual_install_date, "actual_install_date", "invalid_actual_install_date"
        )
        today = self._today()
        if not _is_weekday(delivery):
            raise ToolError(
                "invalid_actual_delivery_date",
                "actual_delivery_date %s is a weekend day; delivery runs Monday-Friday"
                % delivery.isoformat(),
                "actual_delivery_date",
            )
        if delivery > today:
            raise ToolError(
                "actual_date_in_future",
                "actual_delivery_date %s is after today %s"
                % (delivery.isoformat(), today.isoformat()),
                "actual_delivery_date",
            )
        if not _is_weekday(install):
            raise ToolError(
                "invalid_actual_install_date",
                "actual_install_date %s is a weekend day; installation runs Monday-Friday"
                % install.isoformat(),
                "actual_install_date",
            )
        if install > today:
            raise ToolError(
                "actual_date_in_future",
                "actual_install_date %s is after today %s"
                % (install.isoformat(), today.isoformat()),
                "actual_install_date",
            )
        if install < delivery:
            raise ToolError(
                "invalid_actual_install_date",
                "actual_install_date %s precedes actual_delivery_date %s"
                % (install.isoformat(), delivery.isoformat()),
                "actual_install_date",
            )
        case.status = "closed"
        case.actual_delivery_date = delivery
        case.actual_install_date = install
        case.closed_at = self._now()
        self._append_event(
            "case",
            case.case_reference,
            "closed",
            {
                "actual_delivery_date": delivery.isoformat(),
                "actual_install_date": install.isoformat(),
            },
        )
        return self._case_public(case, with_events=False)

    @tool_guarded
    def cancel_fulfillment_case(
        self,
        case_reference: str,
        reason_code: Literal[
            "customer_cancelled",
            "terms_withdrawn",
            "duplicate_case",
            "mis_keyed_package",
            "unable_to_schedule",
            "other",
        ],
        note: Optional[str] = None,
    ) -> dict:
        """Cancel an open or held case with a coded reason, freeing the deal pair for intake.

        Terminal. The accepted package stays accepted and readable; a later package naming the
        same opportunity and terms version may then be accepted.

        Args:
            case_reference: Case to cancel, from list_fulfillment_cases.
            reason_code: customer_cancelled, terms_withdrawn, duplicate_case,
                mis_keyed_package, unable_to_schedule or other.
            note: Explanation of the cancellation; required when reason_code is other.

        Returns:
            The cancelled case with its cancel record, retained targets and terms version, and
            the derived terms_standing.
        """
        case_reference = _require_string(
            case_reference, "case_reference", "invalid_argument"
        )
        if reason_code not in CANCEL_REASON_CODES:
            raise ToolError(
                "unknown_reason_code",
                "reason_code must be one of %s" % ", ".join(CANCEL_REASON_CODES),
                "reason_code",
            )
        if note is not None:
            note = _require_string(note, "note", "invalid_argument")
        if reason_code == "other" and not (note or "").strip():
            raise ToolError(
                "note_required",
                "note is required when reason_code is other",
                "note",
            )
        case = self._get_case(case_reference)
        if case.status not in ("open", "on_hold"):
            raise ToolError(
                "invalid_case_status",
                "%s is %s and cannot be cancelled"
                % (case_reference, case.status),
                "case_reference",
            )
        case.status = "cancelled"
        case.cancel = CancelRecord(
            reason_code=reason_code, note=note, cancelled_at=self._now()
        )
        self._append_event(
            "case",
            case.case_reference,
            "cancelled",
            {"reason_code": reason_code, "note": note or ""},
        )
        return self._case_public(case, with_events=False)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for Seed/Advance authoring of this state."""
    packages = after.get("handoff_packages") or {}
    cases = after.get("fulfillment_cases") or {}
    events = after.get("events") or {}
    for case_ref, case in cases.items():
        package_ref = case.get("package_reference")
        if package_ref not in packages:
            raise ValueError(
                "fulfillment case %s names unknown package %s; record the accepted package first"
                % (case_ref, package_ref)
            )
        package = packages[package_ref]
        if package.get("status") != "accepted" or package.get("case_reference") != case_ref:
            raise ValueError(
                "fulfillment case %s must come from package %s marked accepted with "
                "case_reference %s (found status %s, case_reference %s)"
                % (
                    case_ref,
                    package_ref,
                    case_ref,
                    package.get("status"),
                    package.get("case_reference"),
                )
            )
    for event_ref, event in events.items():
        subject_type = event.get("subject_type")
        subject_ref = event.get("subject_reference")
        if subject_type == "package" and subject_ref not in packages:
            raise ValueError(
                "event %s names unknown package %s" % (event_ref, subject_ref)
            )
        if subject_type == "case" and subject_ref not in cases:
            raise ValueError("event %s names unknown case %s" % (event_ref, subject_ref))
    for event_ref, old_event in (before.get("events") or {}).items():
        if events.get(event_ref) != old_event:
            raise ValueError(
                "event %s is committed history and cannot be changed or removed" % event_ref
            )
    for package_ref, old_package in (before.get("handoff_packages") or {}).items():
        new_package = packages.get(package_ref)
        if new_package is None:
            continue
        if old_package.get("status") in ("accepted", "rejected") and new_package.get(
            "status"
        ) != old_package.get("status"):
            raise ValueError(
                "package %s is %s and its decision is terminal"
                % (package_ref, old_package.get("status"))
            )


TOOL_CLASS = FulfillmentDesk
