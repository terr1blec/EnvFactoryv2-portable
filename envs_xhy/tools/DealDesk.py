"""DealDesk - Marlow Equipment's inside-sales terms-and-close desk."""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_HALF_UP, localcontext
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is stdlib on supported runtimes
    from zoneinfo import ZoneInfo

    _ZONE = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover
    _ZONE = None


DESK_NAME = "DealDesk"
CURRENCY = "USD"
TIME_ZONE = "America/Los_Angeles"
SUBMITTER = "USR-REP-1"
DECIDER = "USR-MGR-1"
SELLING_PERIOD_END = "2026-09-30"
OPENING_TIME = "2026-07-20T16:00:00+00:00"

CENT = Decimal("0.01")

DISCOUNT_BANDS: Dict[str, Dict[str, object]] = {
    "KITCHEN": {
        "discount_band_code": "BAND-KITCHEN-SM",
        "equipment_category_code": "KITCHEN",
        "max_discount_percent": 15.0,
        "max_discount_usd": 25000.0,
    },
    "LAUNDRY": {
        "discount_band_code": "BAND-LAUNDRY-SM",
        "equipment_category_code": "LAUNDRY",
        "max_discount_percent": 12.0,
        "max_discount_usd": 18000.0,
    },
    "MIXED": {
        "discount_band_code": "BAND-MIXED-SM",
        "equipment_category_code": "MIXED",
        "max_discount_percent": 12.0,
        "max_discount_usd": 20000.0,
    },
}

TERMS_VERSION_STATUSES = [
    "SUBMITTED",
    "APPROVED",
    "REFUSED",
    "WITHDRAWN",
    "SUPERSEDED",
    "APPROVAL_WITHDRAWN",
]
BINDING_STATES = [
    "current",
    "lapsed_opportunity_version",
    "lapsed_appointment_evidence",
    "withdrawn",
]
DECISION_CODES = [
    "APPROVED_AS_REQUESTED",
    "APPROVED_AT_REVISED_FIGURE",
    "REFUSED",
    "WITHDRAWN",
]
REFUSAL_REASON_CODES = [
    "MARGIN_TOO_LOW",
    "DISCOUNT_OUT_OF_BAND",
    "TERMS_NOT_ACCEPTABLE",
    "COMPETITIVE_REVIEW_REQUIRED",
    "EVIDENCE_INSUFFICIENT",
    "OTHER_WITH_NOTE",
]
WITHDRAWAL_REASON_CODES = [
    "OPPORTUNITY_VERSION_SUPERSEDED",
    "DEMO_EVIDENCE_LAPSED",
    "APPROVAL_WITHDRAWN",
    "TERMS_CORRECTED",
    "WRONG_REFERENCE",
    "DUPLICATE_CLOSE",
]
TERMS_WITHDRAWAL_REASONS = ["TERMS_CORRECTED", "WRONG_REFERENCE"]
APPROVAL_WITHDRAWAL_REASONS = ["APPROVAL_WITHDRAWN", "TERMS_CORRECTED"]
CLOSE_WITHDRAWAL_REASONS = ["WRONG_REFERENCE", "DUPLICATE_CLOSE"]
BASES = ["INCLUDED", "SEPARATE_CHARGE"]
ENTITY_KINDS = [
    "OPPORTUNITY_STANDING",
    "APPOINTMENT_EVIDENCE",
    "TERMS_VERSION",
    "APPROVAL_DECISION",
    "CLOSE",
    "HANDOFF_PACKAGE",
]

LineInput = Dict[str, Union[str, int, float]]


# --------------------------------------------------------------------------- #
# time helpers
# --------------------------------------------------------------------------- #
def _parse_instant(value: object) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            "must be an ISO 8601 instant such as 2026-07-20T16:00:00+00:00"
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(
            "must be an ISO 8601 instant such as 2026-07-20T16:00:00+00:00"
        )
    if parsed.tzinfo is None:
        raise ValueError("must include a UTC offset, e.g. 2026-07-20T16:00:00+00:00")
    return parsed


def _utc_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _nth_sunday(year: int, month: int, nth: int) -> date:
    day = date(year, month, 1)
    while day.weekday() != 6:
        day += timedelta(days=1)
    return day + timedelta(days=7 * (nth - 1))


def _local_iso(instant: str) -> str:
    moment = _parse_instant(instant).astimezone(timezone.utc)
    if _ZONE is not None:
        return moment.astimezone(_ZONE).isoformat()
    year = moment.year
    start = datetime.combine(_nth_sunday(year, 3, 2), time(10), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(year, 11, 1), time(9), tzinfo=timezone.utc)
    offset = -7 if start <= moment < end else -8
    return (moment + timedelta(hours=offset)).isoformat()


def _now(cfg: "MainModel") -> str:
    return _utc_iso(_parse_instant(cfg.current_time))


def _local_date(cfg: "MainModel") -> date:
    return _parse_instant(_local_iso(cfg.current_time)).date()


def _parse_date(value: object, field: str) -> tuple:
    if not isinstance(value, str):
        return None, _err(
            "INVALID_DATE", f"{field} must be a YYYY-MM-DD calendar date.", field
        )
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None, _err(
            "INVALID_DATE", f"{field} must be a YYYY-MM-DD calendar date.", field
        )
    if parsed.isoformat() != value:
        return None, _err(
            "INVALID_DATE", f"{field} must be a YYYY-MM-DD calendar date.", field
        )
    return parsed, None


# --------------------------------------------------------------------------- #
# money helpers
# --------------------------------------------------------------------------- #
def _dec(value: object) -> Decimal:
    return Decimal(str(value))


def _q(value: Decimal) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 60
        return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _as_float(value: Decimal) -> float:
    return float(_q(value))


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _finite_number(value: object) -> bool:
    """True only for a finite JSON number; NaN, infinity and int overflow fail."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        try:
            return math.isfinite(float(value))
        except (OverflowError, ValueError):
            return False
    if isinstance(value, float):
        return math.isfinite(value)
    return False


def _non_finite_path(value: object, path: str = "") -> Optional[str]:
    """JSON pointer of the first non-finite float in a dumped payload, if any."""
    if isinstance(value, float):
        return None if math.isfinite(value) else (path or "value")
    if isinstance(value, dict):
        for key, item in value.items():
            found = _non_finite_path(item, f"{path}/{key}")
            if found is not None:
                return found
        return None
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            found = _non_finite_path(item, f"{path}/{index}")
            if found is not None:
                return found
        return None
    return None


def _money(
    value: object,
    field: str,
    allow_zero: bool = True,
    code: str = "INVALID_AMOUNT",
) -> tuple:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, _err(code, f"{field} must be a number of USD.", field)
    if not _finite_number(value):
        return None, _err(
            code,
            f"{field} must be a finite number of USD; NaN and infinity are not "
            "accepted.",
            field,
        )
    amount = _dec(value)
    try:
        rounded = _q(amount)
    except (InvalidOperation, ValueError):
        return None, _err(
            code, f"{field} is outside the supported USD range.", field
        )
    if amount != rounded:
        return None, _err(
            code, f"{field} must have at most two decimal places.", field
        )
    if amount < 0:
        return None, _err(code, f"{field} must be zero or greater.", field)
    if amount == 0 and not allow_zero:
        return None, _err(code, f"{field} must be greater than zero.", field)
    return amount, None


def _percent(value: object, field: str) -> tuple:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, _err(
            "INVALID_DISCOUNT_PERCENT", f"{field} must be a number of percent.", field
        )
    if not _finite_number(value):
        return None, _err(
            "INVALID_DISCOUNT_PERCENT",
            f"{field} must be a finite number; NaN and infinity are not accepted.",
            field,
        )
    amount = _dec(value)
    if amount < 0 or amount > Decimal("100"):
        return None, _err(
            "INVALID_DISCOUNT_PERCENT", f"{field} must be between 0 and 100.", field
        )
    try:
        rounded = _q(amount)
    except (InvalidOperation, ValueError):
        return None, _err(
            "INVALID_DISCOUNT_PERCENT",
            f"{field} is outside the supported percent range.",
            field,
        )
    if amount != rounded:
        return None, _err(
            "INVALID_DISCOUNT_PERCENT",
            f"{field} must have at most two decimal places.",
            field,
        )
    return amount, None


def _band_check(percent: Decimal, discount_usd: Decimal, band_code: str) -> str:
    band = DISCOUNT_BANDS_BY_CODE[band_code]
    if percent > _dec(band["max_discount_percent"]):
        return "exceeds_percent_ceiling"
    if discount_usd > _dec(band["max_discount_usd"]):
        return "exceeds_usd_ceiling"
    return "within_band"


DISCOUNT_BANDS_BY_CODE: Dict[str, Dict[str, object]] = {
    str(spec["discount_band_code"]): spec for spec in DISCOUNT_BANDS.values()
}


# --------------------------------------------------------------------------- #
# schema
# --------------------------------------------------------------------------- #
class OpportunityStanding(BaseModel):
    opportunity_standing_reference: str
    opportunity_reference: str
    opportunity_version_number: int
    organization_reference: str
    contact_reference: str
    owner_user_reference: str
    stage_code: str
    deal_state: Literal["open", "closed", "stale"]
    estimated_value_usd: float
    expected_close_date: str
    source_read_at: str
    recorded_at: str
    superseded_by_version_number: Optional[int] = None


class AppointmentEvidence(BaseModel):
    appointment_evidence_reference: str
    appointment_reference: str
    opportunity_reference: str
    contact_reference: str
    appointment_type_code: str
    start_time: str
    attendance_code: Literal["attended", "no_show", "not_held"]
    appointment_status: Literal["scheduled", "rescheduled", "cancelled", "completed"]
    standing: bool = True
    source_read_at: str
    supersedes_read_reference: Optional[str] = None


class TermsLine(BaseModel):
    line_number: int
    item_code: str
    description: str
    quantity: int
    list_unit_price_usd: float
    line_extension_usd: float
    net_line_usd: float


class TermsVersion(BaseModel):
    terms_version_reference: str
    opportunity_reference: str
    opportunity_version_cited: int
    version_number: int
    status: Literal[
        "SUBMITTED",
        "APPROVED",
        "REFUSED",
        "WITHDRAWN",
        "SUPERSEDED",
        "APPROVAL_WITHDRAWN",
    ]
    binding_state: Literal[
        "current",
        "lapsed_opportunity_version",
        "lapsed_appointment_evidence",
        "withdrawn",
    ]
    equipment_category_code: Literal["KITCHEN", "LAUNDRY", "MIXED"]
    discount_band_code: Literal[
        "BAND-KITCHEN-SM", "BAND-LAUNDRY-SM", "BAND-MIXED-SM"
    ]
    lines: List[TermsLine]
    equipment_list_total_usd: float
    requested_discount_percent: float
    requested_discount_usd: float
    net_equipment_usd: float
    freight_basis: Literal["INCLUDED", "SEPARATE_CHARGE"]
    freight_usd: float
    installation_basis: Literal["INCLUDED", "SEPARATE_CHARGE"]
    installation_usd: float
    total_contract_value_usd: float
    payment_terms_code: Literal["NET30"]
    appointment_reference: str
    requested_install_date: Optional[str] = None
    submitted_by_user_reference: str
    submitted_at: str
    supersedes_terms_version_reference: Optional[str] = None
    superseded_by_terms_version_reference: Optional[str] = None
    approval_decision_reference: Optional[str] = None
    currency: Literal["USD"] = "USD"
    note: Optional[str] = None


class ApprovalDecision(BaseModel):
    decision_reference: str
    terms_version_reference: str
    decision_code: Literal[
        "APPROVED_AS_REQUESTED",
        "APPROVED_AT_REVISED_FIGURE",
        "REFUSED",
        "WITHDRAWN",
    ]
    approved_terms_version_reference: Optional[str] = None
    approved_discount_percent: Optional[float] = None
    approved_discount_usd: Optional[float] = None
    approved_total_contract_value_usd: Optional[float] = None
    discount_band_code: Literal[
        "BAND-KITCHEN-SM", "BAND-LAUNDRY-SM", "BAND-MIXED-SM"
    ]
    band_check: Literal[
        "within_band", "exceeds_percent_ceiling", "exceeds_usd_ceiling"
    ]
    refusal_reason_code: Optional[
        Literal[
            "MARGIN_TOO_LOW",
            "DISCOUNT_OUT_OF_BAND",
            "TERMS_NOT_ACCEPTABLE",
            "COMPETITIVE_REVIEW_REQUIRED",
            "EVIDENCE_INSUFFICIENT",
            "OTHER_WITH_NOTE",
        ]
    ] = None
    decision_note: Optional[str] = None
    decided_by_user_reference: str
    decided_at: str
    withdrawal_reason_code: Optional[
        Literal["APPROVAL_WITHDRAWN", "TERMS_CORRECTED"]
    ] = None
    withdrawn_at: Optional[str] = None


class CloseRecord(BaseModel):
    close_reference: str
    opportunity_reference: str
    opportunity_version_cited: int
    terms_version_reference: str
    appointment_reference: str
    close_outcome: Literal["CLOSED_WON"] = "CLOSED_WON"
    total_contract_value_usd: float
    selling_period: Optional[Literal["Q3-2026"]] = None
    closed_at: str
    recorded_by_user_reference: str
    status: Literal["STANDING", "WITHDRAWN"] = "STANDING"
    withdrawal_reason_code: Optional[
        Literal[
            "WRONG_REFERENCE",
            "DUPLICATE_CLOSE",
            "OPPORTUNITY_VERSION_SUPERSEDED",
            "DEMO_EVIDENCE_LAPSED",
            "APPROVAL_WITHDRAWN",
        ]
    ] = None
    withdrawn_at: Optional[str] = None


class HandoffPackage(BaseModel):
    package_reference: str
    close_reference: str
    organization_reference: str
    opportunity_reference: str
    opportunity_version_number: int
    terms_version_reference: str
    approval_decision_reference: str
    currency: Literal["USD"] = "USD"
    equipment_list_total_usd: float
    discount_usd: float
    net_equipment_usd: float
    freight_usd: float
    installation_usd: float
    total_contract_value_usd: float
    payment_terms_code: Literal["NET30"] = "NET30"
    requested_install_date: Optional[str] = None
    approved_at: str
    issued_at: str
    status: Literal["ISSUED", "WITHDRAWN"] = "ISSUED"
    withdrawal_reason_code: Optional[
        Literal[
            "WRONG_REFERENCE",
            "DUPLICATE_CLOSE",
            "OPPORTUNITY_VERSION_SUPERSEDED",
            "DEMO_EVIDENCE_LAPSED",
            "APPROVAL_WITHDRAWN",
        ]
    ] = None


class DeskEvent(BaseModel):
    event_reference: str
    entity_kind: Literal[
        "OPPORTUNITY_STANDING",
        "APPOINTMENT_EVIDENCE",
        "TERMS_VERSION",
        "APPROVAL_DECISION",
        "CLOSE",
        "HANDOFF_PACKAGE",
    ]
    entity_reference: str
    event_type: str
    occurred_at: str
    occurred_at_local: str
    reason_code: Optional[str] = None
    note: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)


class MainModel(BaseModel):
    current_time: str = OPENING_TIME
    time_zone: str = TIME_ZONE
    opportunity_standings: Dict[str, OpportunityStanding] = Field(default_factory=dict)
    appointment_evidences: Dict[str, AppointmentEvidence] = Field(
        default_factory=dict
    )
    terms_versions: Dict[str, TermsVersion] = Field(default_factory=dict)
    approval_decisions: Dict[str, ApprovalDecision] = Field(default_factory=dict)
    closes: Dict[str, CloseRecord] = Field(default_factory=dict)
    handoff_packages: Dict[str, HandoffPackage] = Field(default_factory=dict)
    desk_events: Dict[str, DeskEvent] = Field(default_factory=dict)
    standing_seq: int = 0
    evidence_seq: int = 0
    terms_seq: int = 0
    decision_seq: int = 0
    close_seq: int = 0
    package_seq: int = 0
    event_seq: int = 0


DATABASE_SCHEMA = [
    OpportunityStanding,
    AppointmentEvidence,
    TermsLine,
    TermsVersion,
    ApprovalDecision,
    CloseRecord,
    HandoffPackage,
    DeskEvent,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/opportunity_standings", "/appointment_evidences"],
    "advance": [],
    "protected": [
        "/current_time",
        "/terms_versions",
        "/approval_decisions",
        "/closes",
        "/handoff_packages",
        "/desk_events",
    ],
    "collections": {
        "/opportunity_standings": {
            "key": "opportunity_standing_reference",
            "counter": "/standing_seq",
        },
        "/appointment_evidences": {
            "key": "appointment_evidence_reference",
            "counter": "/evidence_seq",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored state (host owns paths, clocks, counters)."""
    if mode in ("seed", "advance"):
        for field in (
            "terms_versions",
            "approval_decisions",
            "closes",
            "handoff_packages",
            "desk_events",
        ):
            if (before.get(field) or {}) != (after.get(field) or {}):
                raise ValueError(
                    f"/{field} is written only by DealDesk tools; {mode} cannot author it"
                )

    standings = after.get("opportunity_standings") or {}
    seen: Dict[tuple, str] = {}
    current: Dict[str, str] = {}
    for reference, row in standings.items():
        if not isinstance(row, dict):
            continue
        opportunity = row.get("opportunity_reference")
        version = row.get("opportunity_version_number")
        key = (opportunity, version)
        if key in seen:
            raise ValueError(
                f"opportunity standing {reference} repeats version {version} for "
                f"{opportunity}, already recorded as {seen[key]}; "
                f"use version {version} once or a higher version number"
            )
        seen[key] = reference
        if row.get("superseded_by_version_number") is None:
            if opportunity in current:
                raise ValueError(
                    f"opportunity standing {reference} is a second current read for "
                    f"{opportunity} (current is {current[opportunity]}); set "
                    f"superseded_by_version_number on the older read instead"
                )
            current[opportunity] = reference

    evidences = after.get("appointment_evidences") or {}
    standing: Dict[str, str] = {}
    for reference, row in evidences.items():
        if not isinstance(row, dict):
            continue
        appointment = row.get("appointment_reference")
        if row.get("standing"):
            if appointment in standing:
                raise ValueError(
                    f"appointment evidence {reference} is a second standing read for "
                    f"{appointment} (standing read is {standing[appointment]}); set "
                    f"standing=false on the older read instead"
                )
            standing[appointment] = reference


# --------------------------------------------------------------------------- #
# state helpers
# --------------------------------------------------------------------------- #
def _alloc(cfg: MainModel, attr: str, prefix: str, width: int, taken: dict) -> str:
    number = getattr(cfg, attr)
    while True:
        number += 1
        reference = f"{prefix}-{number:0{width}d}"
        if reference not in taken:
            setattr(cfg, attr, number)
            return reference


def _event(
    cfg: MainModel,
    entity_kind: str,
    entity_reference: str,
    event_type: str,
    reason_code: Optional[str] = None,
    note: Optional[str] = None,
    changed_fields: Optional[List[str]] = None,
) -> str:
    reference = _alloc(cfg, "event_seq", "EVT", 4, cfg.desk_events)
    cfg.desk_events[reference] = DeskEvent(
        event_reference=reference,
        entity_kind=entity_kind,
        entity_reference=entity_reference,
        event_type=event_type,
        occurred_at=_now(cfg),
        occurred_at_local=_local_iso(cfg.current_time),
        reason_code=reason_code,
        note=note,
        changed_fields=list(changed_fields or []),
    )
    return reference


def _standings_for(cfg: MainModel, opportunity_reference: str) -> List[OpportunityStanding]:
    rows = [
        row
        for row in cfg.opportunity_standings.values()
        if row.opportunity_reference == opportunity_reference
    ]
    return sorted(rows, key=lambda row: row.opportunity_version_number)


def _current_standing(cfg: MainModel, opportunity_reference: str):
    rows = _standings_for(cfg, opportunity_reference)
    return rows[-1] if rows else None


def _standing_evidence(cfg: MainModel, appointment_reference: str):
    for row in cfg.appointment_evidences.values():
        if row.appointment_reference == appointment_reference and row.standing:
            return row
    return None


def _live_terms(cfg: MainModel, opportunity_reference: str, exclude: Optional[str] = None):
    for row in cfg.terms_versions.values():
        if row.opportunity_reference != opportunity_reference:
            continue
        if exclude is not None and row.terms_version_reference == exclude:
            continue
        if row.status in ("SUBMITTED", "APPROVED") and row.binding_state == "current":
            return row
    return None


def _decision_for_approved(cfg: MainModel, terms_reference: str):
    for row in cfg.approval_decisions.values():
        if (
            row.approved_terms_version_reference == terms_reference
            and row.decision_code != "WITHDRAWN"
        ):
            return row
    return None


def _governing_decision(cfg: MainModel, row: TermsVersion):
    for candidate in cfg.approval_decisions.values():
        if candidate.terms_version_reference == row.terms_version_reference:
            return candidate
    return _decision_for_approved(cfg, row.terms_version_reference)


def _standing_close(cfg: MainModel, opportunity_reference: str):
    for row in cfg.closes.values():
        if row.opportunity_reference == opportunity_reference and row.status == "STANDING":
            return row
    return None


def _package_for_close(cfg: MainModel, close_reference: str):
    for row in cfg.handoff_packages.values():
        if row.close_reference == close_reference:
            return row
    return None


def _withdraw_close_and_package(
    cfg: MainModel, close, reason: str
) -> tuple:
    close.status = "WITHDRAWN"
    close.withdrawal_reason_code = reason
    close.withdrawn_at = _now(cfg)
    _event(
        cfg,
        "CLOSE",
        close.close_reference,
        "CLOSE_WITHDRAWN",
        reason,
        f"Close withdrawn with {reason}",
        ["status", "withdrawal_reason_code", "withdrawn_at"],
    )
    package = _package_for_close(cfg, close.close_reference)
    if package is None:
        return close.close_reference, None
    package.status = "WITHDRAWN"
    package.withdrawal_reason_code = reason
    _event(
        cfg,
        "HANDOFF_PACKAGE",
        package.package_reference,
        "PACKAGE_WITHDRAWN",
        reason,
        f"Package withdrawn with {reason}",
        ["status", "withdrawal_reason_code"],
    )
    return close.close_reference, package.package_reference


def _lapse_terms(cfg: MainModel, row: TermsVersion, state: str) -> bool:
    if row.status in ("SUBMITTED", "APPROVED") and row.binding_state == "current":
        row.binding_state = state
        _event(
            cfg,
            "TERMS_VERSION",
            row.terms_version_reference,
            "TERMS_LAPSED",
            state,
            f"Terms lapsed to {state}",
            ["binding_state"],
        )
        return True
    return False


def _standing_payload(row: OpportunityStanding) -> dict:
    return row.model_dump()


def _paginate(rows: List[dict], limit: int, offset: int) -> dict:
    return {
        "total": len(rows),
        "limit": limit,
        "offset": offset,
        "items": rows[offset : offset + limit],
    }


def _page_args(limit: Optional[int], offset: Optional[int]) -> tuple:
    if limit is None:
        limit = 25
    if offset is None:
        offset = 0
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 100:
        return None, None, _err(
            "INVALID_PAGE", "limit must be an integer between 1 and 100.", "limit"
        )
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        return None, None, _err(
            "INVALID_PAGE", "offset must be zero or greater.", "offset"
        )
    return limit, offset, None


SELLING_PERIODS = ["Q3-2026"]
CLOSE_STATUSES = ["STANDING", "WITHDRAWN"]


def _enum_filter(value: object, allowed: List[str], field: str) -> tuple:
    """Refuse a filter value outside the declared closed catalog."""
    if value is None:
        return None, None
    if not isinstance(value, str) or value not in allowed:
        return None, _err(
            "INVALID_FILTER",
            f"{field} must be one of {', '.join(allowed)}.",
            field,
        )
    return value, None


def _window(value: Optional[str], field: str) -> tuple:
    if value is None:
        return None, None
    try:
        return _parse_instant(value), None
    except ValueError as exc:
        return None, _err(
            "INVALID_WINDOW", f"{field} {exc}", field
        )


def _text(value: object, field: str) -> tuple:
    if not isinstance(value, str) or not value.strip():
        return None, _err(
            "INVALID_ARGUMENT", f"{field} must be a non-blank string.", field
        )
    return value, None


def _int_arg(value: object, field: str, minimum: int = 1) -> tuple:
    if isinstance(value, bool) or not isinstance(value, int):
        return None, _err(
            "INVALID_ARGUMENT", f"{field} must be an integer.", field
        )
    if value < minimum:
        return None, _err(
            "INVALID_ARGUMENT", f"{field} must be at least {minimum}.", field
        )
    return value, None


def _copy(cfg: "MainModel") -> "MainModel":
    return MainModel(**cfg.model_dump())


def _basis(value: object, field: str) -> tuple:
    if value not in ("INCLUDED", "SEPARATE_CHARGE"):
        return None, _err(
            "INVALID_BASIS",
            f"{field} must be INCLUDED or SEPARATE_CHARGE.",
            field,
        )
    return value, None


def _parse_lines(lines: object) -> tuple:
    if not isinstance(lines, list) or not lines:
        return None, _err(
            "INVALID_LINES",
            "lines must be a non-empty list of equipment line objects.",
            "lines",
        )
    parsed = []
    for index, raw in enumerate(lines, start=1):
        if not isinstance(raw, dict):
            return None, _err(
                "INVALID_LINES", f"lines[{index}] must be an object.", "lines"
            )
        item_code, problem = _text(raw.get("item_code"), f"lines[{index}].item_code")
        if problem:
            return None, problem
        description = raw.get("description")
        if not isinstance(description, str):
            return None, _err(
                "INVALID_LINES",
                f"lines[{index}].description must be a string.",
                "lines",
            )
        quantity, problem = _int_arg(raw.get("quantity"), f"lines[{index}].quantity")
        if problem:
            return None, problem
        price, problem = _money(
            raw.get("list_unit_price_usd"),
            f"lines[{index}].list_unit_price_usd",
            False,
            "INVALID_LINE_PRICE",
        )
        if problem:
            return None, problem
        try:
            extension = _q(price * quantity)
        except (InvalidOperation, OverflowError, ValueError):
            return None, _err(
                "INVALID_LINE_PRICE",
                f"lines[{index}] quantity x list_unit_price_usd is outside the "
                "supported USD range.",
                "lines",
            )
        parsed.append(
            {
                "line_number": index,
                "item_code": item_code,
                "description": description,
                "quantity": quantity,
                "list_unit_price_usd": price,
                "line_extension_usd": extension,
            }
        )
    return parsed, None


def _price_terms(
    lines: List[dict],
    percent: Decimal,
    freight_basis: str,
    freight_amount: Decimal,
    installation_basis: str,
    installation_amount: Decimal,
) -> dict:
    list_total = _q(sum((line["line_extension_usd"] for line in lines), Decimal("0")))
    discount = _q(list_total * percent / Decimal("100"))
    net_total = _q(list_total - discount)
    freight = Decimal("0.00") if freight_basis == "INCLUDED" else _q(freight_amount)
    installation = (
        Decimal("0.00") if installation_basis == "INCLUDED" else _q(installation_amount)
    )
    total = _q(net_total + freight + installation)

    remaining = net_total
    priced: List[TermsLine] = []
    last = len(lines) - 1
    for position, line in enumerate(lines):
        if position == last:
            net_line = remaining
        else:
            share = _q(line["line_extension_usd"] * net_total / list_total)
            share = share.quantize(CENT, rounding=ROUND_DOWN)
            if share > remaining:
                share = remaining
            net_line = share
            remaining = _q(remaining - share)
        priced.append(
            TermsLine(
                line_number=line["line_number"],
                item_code=line["item_code"],
                description=line["description"],
                quantity=line["quantity"],
                list_unit_price_usd=_as_float(line["list_unit_price_usd"]),
                line_extension_usd=_as_float(line["line_extension_usd"]),
                net_line_usd=_as_float(net_line),
            )
        )
    return {
        "lines": priced,
        "equipment_list_total_usd": list_total,
        "discount_usd": discount,
        "net_equipment_usd": net_total,
        "freight_usd": freight,
        "installation_usd": installation,
        "total_contract_value_usd": total,
    }


def _terms_serialize(cfg: "MainModel", row: TermsVersion) -> dict:
    governing = _governing_decision(cfg, row)
    decision = governing.model_dump() if governing is not None else None
    current = _current_standing(cfg, row.opportunity_reference)
    evidence = _standing_evidence(cfg, row.appointment_reference)
    return {
        "terms_version_reference": row.terms_version_reference,
        "opportunity_reference": row.opportunity_reference,
        "opportunity_version_cited": row.opportunity_version_cited,
        "version_number": row.version_number,
        "status": row.status,
        "binding_state": row.binding_state,
        "equipment_category_code": row.equipment_category_code,
        "discount_band_code": row.discount_band_code,
        "lines": [line.model_dump() for line in row.lines],
        "equipment_list_total_usd": row.equipment_list_total_usd,
        "requested_discount_percent": row.requested_discount_percent,
        "requested_discount_usd": row.requested_discount_usd,
        "net_equipment_usd": row.net_equipment_usd,
        "freight_basis": row.freight_basis,
        "freight_usd": row.freight_usd,
        "installation_basis": row.installation_basis,
        "installation_usd": row.installation_usd,
        "total_contract_value_usd": row.total_contract_value_usd,
        "payment_terms_code": row.payment_terms_code,
        "appointment_reference": row.appointment_reference,
        "requested_install_date": row.requested_install_date,
        "currency": row.currency,
        "submitted_by_user_reference": row.submitted_by_user_reference,
        "submitted_at": row.submitted_at,
        "supersedes_terms_version_reference": row.supersedes_terms_version_reference,
        "superseded_by_terms_version_reference": row.superseded_by_terms_version_reference,
        "approval_decision_reference": row.approval_decision_reference,
        "note": row.note,
        "decision": decision,
        "opportunity_version_current": (
            current is not None
            and current.opportunity_version_number == row.opportunity_version_cited
            and current.deal_state == "open"
        ),
        "appointment_standing_attended": (
            evidence is not None and evidence.attendance_code == "attended"
        ),
    }


def _next_terms_number(cfg: "MainModel", opportunity_reference: str) -> int:
    numbers = [
        row.version_number
        for row in cfg.terms_versions.values()
        if row.opportunity_reference == opportunity_reference
    ]
    return (max(numbers) + 1) if numbers else 1


def _terms_inputs(
    cfg: "MainModel",
    opportunity_reference: object,
    opportunity_version_cited: object,
    equipment_category_code: object,
    lines: object,
    requested_discount_percent: object,
    freight_basis: object,
    freight_usd: object,
    installation_basis: object,
    installation_usd: object,
    payment_terms_code: object,
    appointment_reference: object,
    requested_install_date: object,
    note: object,
) -> tuple:
    _, problem = _text(opportunity_reference, "opportunity_reference")
    if problem:
        return None, problem
    version, problem = _int_arg(opportunity_version_cited, "opportunity_version_cited")
    if problem:
        return None, problem
    if equipment_category_code not in DISCOUNT_BANDS:
        return None, _err(
            "INVALID_EQUIPMENT_CATEGORY",
            "equipment_category_code must be KITCHEN, LAUNDRY or MIXED.",
            "equipment_category_code",
        )
    parsed_lines, problem = _parse_lines(lines)
    if problem:
        return None, problem
    percent, problem = _percent(requested_discount_percent, "requested_discount_percent")
    if problem:
        return None, problem
    _, problem = _basis(freight_basis, "freight_basis")
    if problem:
        return None, problem
    freight_amount, problem = _money(
        freight_usd, "freight_usd", True, "INVALID_FREIGHT"
    )
    if problem:
        return None, problem
    _, problem = _basis(installation_basis, "installation_basis")
    if problem:
        return None, problem
    installation_amount, problem = _money(
        installation_usd, "installation_usd", True, "INVALID_INSTALLATION"
    )
    if problem:
        return None, problem
    if freight_basis == "INCLUDED" and freight_amount != 0:
        return None, _err(
            "FREIGHT_BASIS_MISMATCH",
            "freight_usd must be 0.00 when freight_basis is INCLUDED.",
            "freight_usd",
        )
    if installation_basis == "INCLUDED" and installation_amount != 0:
        return None, _err(
            "INSTALLATION_BASIS_MISMATCH",
            "installation_usd must be 0.00 when installation_basis is INCLUDED.",
            "installation_usd",
        )
    if payment_terms_code != "NET30":
        return None, _err(
            "UNSUPPORTED_PAYMENT_TERMS",
            "payment_terms_code must be NET30; it is the only supported terms.",
            "payment_terms_code",
        )
    _, problem = _text(appointment_reference, "appointment_reference")
    if problem:
        return None, problem
    install_date: Optional[str] = None
    if requested_install_date is not None:
        parsed, problem = _parse_date(requested_install_date, "requested_install_date")
        if problem:
            return None, problem
        if parsed <= _local_date(cfg):
            return None, _err(
                "INSTALL_DATE_NOT_FUTURE",
                f"requested_install_date {requested_install_date} must be after "
                f"{_local_date(cfg).isoformat()}, the desk's local date.",
                "requested_install_date",
            )
        install_date = parsed.isoformat()
    note_value: Optional[str] = None
    if note is not None:
        if not isinstance(note, str):
            return None, _err(
                "INVALID_ARGUMENT", "note must be a string.", "note"
            )
        note_value = note

    standing = _current_standing(cfg, opportunity_reference)
    if standing is None:
        return None, _err(
            "OPPORTUNITY_NOT_FOUND",
            f"No opportunity standing recorded for {opportunity_reference}; record "
            "AccountBook's standing read first.",
            "opportunity_reference",
        )
    if standing.opportunity_version_number != version:
        return None, _err(
            "OPPORTUNITY_VERSION_NOT_CURRENT",
            f"Opportunity version {version} is superseded; cite current version "
            f"{standing.opportunity_version_number}.",
            "opportunity_version_cited",
        )
    if standing.deal_state != "open":
        return None, _err(
            "DEAL_NOT_OPEN",
            f"Opportunity {opportunity_reference} is {standing.deal_state} upstream; "
            "only an open deal may carry terms.",
            "opportunity_reference",
        )
    evidence = _standing_evidence(cfg, appointment_reference)
    if evidence is None:
        return None, _err(
            "EVIDENCE_NOT_FOUND",
            f"No standing appointment evidence recorded for {appointment_reference}.",
            "appointment_reference",
        )
    if evidence.attendance_code != "attended":
        return None, _err(
            "DEMO_NOT_ATTENDED",
            f"Appointment {appointment_reference} standing read is "
            f"{evidence.attendance_code}; only an attended demo can justify terms.",
            "appointment_reference",
        )
    if (
        evidence.opportunity_reference != opportunity_reference
        or evidence.contact_reference != standing.contact_reference
    ):
        return None, _err(
            "EVIDENCE_MISMATCH",
            f"Appointment {appointment_reference} is recorded for "
            f"{evidence.opportunity_reference}/{evidence.contact_reference}, not "
            f"{opportunity_reference}/{standing.contact_reference}.",
            "appointment_reference",
        )
    if _parse_instant(evidence.source_read_at) >= _parse_instant(cfg.current_time):
        return None, _err(
            "EVIDENCE_NOT_BEFORE_SUBMISSION",
            "The cited appointment read must be taken before this submission.",
            "appointment_reference",
        )

    try:
        pricing = _price_terms(
            parsed_lines,
            percent,
            freight_basis,
            freight_amount,
            installation_basis,
            installation_amount,
        )
    except (InvalidOperation, OverflowError, ValueError):
        return None, _err(
            "AMOUNT_OUT_OF_RANGE",
            "The submitted amounts are outside the supported USD range.",
            "lines",
        )
    return (
        {
            "opportunity_reference": opportunity_reference,
            "opportunity_version_cited": version,
            "contact_reference": standing.contact_reference,
            "equipment_category_code": equipment_category_code,
            "discount_band_code": DISCOUNT_BANDS[equipment_category_code][
                "discount_band_code"
            ],
            "percent": percent,
            "pricing": pricing,
            "freight_basis": freight_basis,
            "installation_basis": installation_basis,
            "payment_terms_code": "NET30",
            "appointment_reference": appointment_reference,
            "requested_install_date": install_date,
            "note": note_value,
        },
        None,
    )


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class DealDesk:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    def _save(self, cfg: "MainModel") -> Optional[dict]:
        """Install a candidate state only when every stored number is finite."""
        found = _non_finite_path(cfg.model_dump())
        if found is not None:
            return _err(
                "NON_FINITE_VALUE",
                f"{found} must be a finite number; NaN and infinity are not "
                "accepted, so nothing was written.",
                None,
            )
        setattr(self, "config", cfg)
        return None

    # ------------------------------------------------------------------ #
    # opportunity standings
    # ------------------------------------------------------------------ #
    @tool
    def record_opportunity_standing(
        self,
        opportunity_reference: str,
        opportunity_version_number: int,
        organization_reference: str,
        contact_reference: str,
        owner_user_reference: str,
        stage_code: str,
        deal_state: Literal["open", "closed", "stale"],
        estimated_value_usd: float,
        expected_close_date: str,
        source_read_at: str,
    ) -> dict:
        """Mirrors AccountBook's standing read for one opportunity version.

        The highest version number recorded for an opportunity becomes current and
        earlier reads are retired; any SUBMITTED or APPROVED version citing an older
        opportunity version lapses and that opportunity's standing close and issued
        package are withdrawn with OPPORTUNITY_VERSION_SUPERSEDED.

        Args:
            opportunity_reference: AccountBook opportunity reference, e.g. OPP-1042.
            opportunity_version_number: Version reported upstream; must exceed the
                highest already recorded for this opportunity.
            organization_reference: AccountBook organization reference.
            contact_reference: AccountBook contact reference for this opportunity.
            owner_user_reference: Opportunity owner as reported upstream.
            stage_code: Opaque AccountBook stage value, stored as reported.
            deal_state: open, closed or stale; only open permits terms and closes.
            estimated_value_usd: USD estimate, 2dp.
            expected_close_date: Upstream expected close date, YYYY-MM-DD.
            source_read_at: ISO 8601 instant the upstream read was taken; must not
                be later than the desk clock.

        Returns:
            The standing reference, whether it is current, the superseded version
            numbers, lapsed terms version references and withdrawn close references.
        """
        cfg = _copy(self.config)
        for field, value in (
            ("opportunity_reference", opportunity_reference),
            ("organization_reference", organization_reference),
            ("contact_reference", contact_reference),
            ("owner_user_reference", owner_user_reference),
            ("stage_code", stage_code),
        ):
            _, problem = _text(value, field)
            if problem:
                return problem
        version, problem = _int_arg(
            opportunity_version_number, "opportunity_version_number"
        )
        if problem:
            return problem
        if deal_state not in ("open", "closed", "stale"):
            return _err(
                "INVALID_DEAL_STATE",
                "deal_state must be open, closed or stale.",
                "deal_state",
            )
        estimate, problem = _money(
            estimated_value_usd, "estimated_value_usd", True, "INVALID_ESTIMATE"
        )
        if problem:
            return problem
        _, problem = _parse_date(expected_close_date, "expected_close_date")
        if problem:
            return problem
        try:
            read_at = _parse_instant(source_read_at)
        except ValueError as exc:
            return _err("INVALID_INSTANT", f"source_read_at {exc}", "source_read_at")
        now = _parse_instant(cfg.current_time)
        if read_at > now:
            return _err(
                "READ_IN_FUTURE",
                f"source_read_at {source_read_at} is later than the desk clock "
                f"{_utc_iso(now)}.",
                "source_read_at",
            )

        existing = _standings_for(cfg, opportunity_reference)
        if existing:
            top = existing[-1]
            if version <= top.opportunity_version_number:
                return _err(
                    "VERSION_NOT_NEWER",
                    f"Version {version} is not newer than the recorded current "
                    f"version {top.opportunity_version_number} for "
                    f"{opportunity_reference}.",
                    "opportunity_version_number",
                )

        reference = _alloc(
            cfg,
            "standing_seq",
            "OST",
            4,
            cfg.opportunity_standings,
        )
        cfg.opportunity_standings[reference] = OpportunityStanding(
            opportunity_standing_reference=reference,
            opportunity_reference=opportunity_reference,
            opportunity_version_number=version,
            organization_reference=organization_reference,
            contact_reference=contact_reference,
            owner_user_reference=owner_user_reference,
            stage_code=stage_code,
            deal_state=deal_state,
            estimated_value_usd=_as_float(estimate),
            expected_close_date=expected_close_date,
            source_read_at=_utc_iso(read_at),
            recorded_at=_now(cfg),
        )
        retired: List[int] = []
        for row in existing:
            if row.superseded_by_version_number is None:
                row.superseded_by_version_number = version
                retired.append(row.opportunity_version_number)
        _event(
            cfg,
            "OPPORTUNITY_STANDING",
            reference,
            "STANDING_RECORDED",
            deal_state,
            f"Version {version} recorded for {opportunity_reference}",
            ["opportunity_version_number", "deal_state"],
        )

        lapsed: List[str] = []
        for row in cfg.terms_versions.values():
            if row.opportunity_reference != opportunity_reference:
                continue
            if row.opportunity_version_cited >= version:
                continue
            if _lapse_terms(cfg, row, "lapsed_opportunity_version"):
                lapsed.append(row.terms_version_reference)

        withdrawn: List[str] = []
        standing_close = _standing_close(cfg, opportunity_reference)
        if standing_close is not None:
            close_ref, _ = _withdraw_close_and_package(
                cfg, standing_close, "OPPORTUNITY_VERSION_SUPERSEDED"
            )
            withdrawn.append(close_ref)

        problem = self._save(cfg)
        if problem:
            return problem
        return {
            "opportunity_standing_reference": reference,
            "opportunity_reference": opportunity_reference,
            "opportunity_version_number": version,
            "is_current": True,
            "superseded_version_numbers": sorted(retired),
            "lapsed_terms_version_references": sorted(lapsed),
            "withdrawn_close_references": sorted(withdrawn),
            "recorded_at": _now(cfg),
        }

    @tool
    def get_opportunity_standing(self, opportunity_reference: str) -> dict:
        """Reports whether a cited opportunity version is still current and the deal open.

        Args:
            opportunity_reference: AccountBook opportunity reference to inspect.

        Returns:
            The current standing, the retired predecessor reads, every terms version
            that lapsed because of a newer standing, and any withdrawn close and
            package references for the opportunity.
        """
        _, problem = _text(opportunity_reference, "opportunity_reference")
        if problem:
            return problem
        rows = _standings_for(self.config, opportunity_reference)
        if not rows:
            return _err(
                "OPPORTUNITY_NOT_FOUND",
                f"No opportunity standing recorded for {opportunity_reference}.",
                "opportunity_reference",
            )
        current = rows[-1]
        superseded = []
        for row in rows[:-1]:
            superseded.append(
                {
                    "opportunity_standing_reference": row.opportunity_standing_reference,
                    "opportunity_version_number": row.opportunity_version_number,
                    "deal_state": row.deal_state,
                    "source_read_at": row.source_read_at,
                    "superseded_by_version_number": row.superseded_by_version_number,
                }
            )
        lapsed = sorted(
            row.terms_version_reference
            for row in self.config.terms_versions.values()
            if row.opportunity_reference == opportunity_reference
            and row.binding_state == "lapsed_opportunity_version"
        )
        withdrawn_closes = []
        withdrawn_packages = []
        for close in self.config.closes.values():
            if close.opportunity_reference != opportunity_reference:
                continue
            if close.status != "WITHDRAWN":
                continue
            withdrawn_closes.append(close.close_reference)
            package = _package_for_close(self.config, close.close_reference)
            if package is not None and package.status == "WITHDRAWN":
                withdrawn_packages.append(package.package_reference)
        return {
            "opportunity_reference": opportunity_reference,
            "current": {
                "opportunity_standing_reference": current.opportunity_standing_reference,
                "opportunity_version_number": current.opportunity_version_number,
                "deal_state": current.deal_state,
                "organization_reference": current.organization_reference,
                "contact_reference": current.contact_reference,
                "owner_user_reference": current.owner_user_reference,
                "stage_code": current.stage_code,
                "estimated_value_usd": current.estimated_value_usd,
                "expected_close_date": current.expected_close_date,
                "source_read_at": current.source_read_at,
                "recorded_at": current.recorded_at,
            },
            "superseded": sorted(
                superseded,
                key=lambda row: row["opportunity_version_number"],
                reverse=True,
            ),
            "lapsed_terms_version_references": lapsed,
            "withdrawn_close_references": sorted(withdrawn_closes),
            "withdrawn_package_references": sorted(withdrawn_packages),
        }

    # ------------------------------------------------------------------ #
    # appointment evidence
    # ------------------------------------------------------------------ #
    @tool
    def record_appointment_evidence(
        self,
        appointment_reference: str,
        opportunity_reference: str,
        contact_reference: str,
        appointment_type_code: str,
        start_time: str,
        attendance_code: Literal["attended", "no_show", "not_held"],
        appointment_status: Literal[
            "scheduled", "rescheduled", "cancelled", "completed"
        ],
        source_read_at: str,
    ) -> dict:
        """Mirrors DemoCalendar's standing read for one demo appointment.

        Each new read supersedes the previous read for the same appointment. When a
        previously attended appointment is corrected to no_show or not_held, every
        SUBMITTED or APPROVED version citing it lapses and that opportunity's standing
        close and issued package are withdrawn with DEMO_EVIDENCE_LAPSED.

        Args:
            appointment_reference: DemoCalendar appointment reference, e.g. APT-0031.
            opportunity_reference: Opportunity the appointment was booked against.
            contact_reference: Contact the appointment was booked for.
            appointment_type_code: DemoCalendar type code, e.g. SHOWROOM_60.
            start_time: Appointment start instant, ISO 8601 with offset.
            attendance_code: attended, no_show or not_held; only attended is citable.
            appointment_status: scheduled, rescheduled, cancelled or completed.
            source_read_at: ISO 8601 instant of the upstream read; at or after
                start_time and not later than the desk clock.

        Returns:
            The evidence reference, the superseded read reference, lapse and withdrawal
            results, and the standing flag for the new read.
        """
        cfg = _copy(self.config)
        for field, value in (
            ("appointment_reference", appointment_reference),
            ("opportunity_reference", opportunity_reference),
            ("contact_reference", contact_reference),
            ("appointment_type_code", appointment_type_code),
        ):
            _, problem = _text(value, field)
            if problem:
                return problem
        if attendance_code not in ("attended", "no_show", "not_held"):
            return _err(
                "INVALID_ATTENDANCE_CODE",
                "attendance_code must be attended, no_show or not_held.",
                "attendance_code",
            )
        if appointment_status not in (
            "scheduled",
            "rescheduled",
            "cancelled",
            "completed",
        ):
            return _err(
                "INVALID_APPOINTMENT_STATUS",
                "appointment_status must be scheduled, rescheduled, cancelled or "
                "completed.",
                "appointment_status",
            )
        try:
            start = _parse_instant(start_time)
        except ValueError as exc:
            return _err("INVALID_INSTANT", f"start_time {exc}", "start_time")
        try:
            read_at = _parse_instant(source_read_at)
        except ValueError as exc:
            return _err("INVALID_INSTANT", f"source_read_at {exc}", "source_read_at")
        if read_at < start:
            return _err(
                "READ_PRECEDES_APPOINTMENT",
                "The standing read must not predate the appointment start_time.",
                "source_read_at",
            )
        now = _parse_instant(cfg.current_time)
        if read_at > now:
            return _err(
                "READ_IN_FUTURE",
                f"source_read_at {source_read_at} is later than the desk clock "
                f"{_utc_iso(now)}.",
                "source_read_at",
            )
        prior = _standing_evidence(cfg, appointment_reference)
        if (
            attendance_code == "attended"
            and appointment_status == "cancelled"
            and prior is None
        ):
            return _err(
                "ATTENDED_ON_CANCELLED",
                f"Appointment {appointment_reference} is cancelled upstream; a "
                "cancelled appointment cannot be reported attended.",
                "attendance_code",
            )

        reference = _alloc(
            cfg, "evidence_seq", "APTE", 4, cfg.appointment_evidences
        )
        superseded_ref: Optional[str] = None
        if prior is not None:
            prior.standing = False
            superseded_ref = prior.appointment_evidence_reference
        cfg.appointment_evidences[reference] = AppointmentEvidence(
            appointment_evidence_reference=reference,
            appointment_reference=appointment_reference,
            opportunity_reference=opportunity_reference,
            contact_reference=contact_reference,
            appointment_type_code=appointment_type_code,
            start_time=_utc_iso(start),
            attendance_code=attendance_code,
            appointment_status=appointment_status,
            standing=True,
            source_read_at=_utc_iso(read_at),
            supersedes_read_reference=superseded_ref,
        )
        _event(
            cfg,
            "APPOINTMENT_EVIDENCE",
            reference,
            "EVIDENCE_RECORDED",
            attendance_code,
            f"{appointment_status} read for {appointment_reference}",
            ["attendance_code", "appointment_status", "standing"],
        )

        lapsed: List[str] = []
        withdrawn: List[str] = []
        corrected = prior is not None and prior.attendance_code == "attended"
        if corrected and attendance_code != "attended":
            affected = [
                row
                for row in cfg.terms_versions.values()
                if row.appointment_reference == appointment_reference
            ]
            for row in affected:
                if _lapse_terms(cfg, row, "lapsed_appointment_evidence"):
                    lapsed.append(row.terms_version_reference)
            for close in cfg.closes.values():
                if close.status != "STANDING":
                    continue
                if close.appointment_reference != appointment_reference:
                    continue
                close_ref, _ = _withdraw_close_and_package(
                    cfg, close, "DEMO_EVIDENCE_LAPSED"
                )
                withdrawn.append(close_ref)

        problem = self._save(cfg)
        if problem:
            return problem
        return {
            "appointment_evidence_reference": reference,
            "appointment_reference": appointment_reference,
            "opportunity_reference": opportunity_reference,
            "contact_reference": contact_reference,
            "appointment_type_code": appointment_type_code,
            "attendance_code": attendance_code,
            "appointment_status": appointment_status,
            "start_time": _utc_iso(start),
            "source_read_at": _utc_iso(read_at),
            "standing": True,
            "citable": attendance_code == "attended",
            "supersedes_read_reference": superseded_ref,
            "lapsed_terms_version_references": sorted(lapsed),
            "withdrawn_close_references": sorted(withdrawn),
        }

    @tool
    def get_appointment_evidence(self, appointment_reference: str) -> dict:
        """Reads the current and superseded DemoCalendar evidence for one appointment.

        Args:
            appointment_reference: DemoCalendar appointment reference to inspect.

        Returns:
            The standing evidence read with its citable flag, the superseded reads
            newest first, and every terms version citing the appointment with its
            status and binding state.
        """
        _, problem = _text(appointment_reference, "appointment_reference")
        if problem:
            return problem
        rows = [
            row
            for row in self.config.appointment_evidences.values()
            if row.appointment_reference == appointment_reference
        ]
        if not rows:
            return _err(
                "APPOINTMENT_NOT_FOUND",
                f"No appointment evidence recorded for {appointment_reference}.",
                "appointment_reference",
            )
        rows.sort(key=lambda row: row.appointment_evidence_reference, reverse=True)
        standing = next((row for row in rows if row.standing), None)
        citing = sorted(
            (
                {
                    "terms_version_reference": row.terms_version_reference,
                    "status": row.status,
                    "binding_state": row.binding_state,
                }
                for row in self.config.terms_versions.values()
                if row.appointment_reference == appointment_reference
            ),
            key=lambda row: row["terms_version_reference"],
        )
        payload = None
        if standing is not None:
            payload = {
                "appointment_evidence_reference": standing.appointment_evidence_reference,
                "appointment_reference": standing.appointment_reference,
                "opportunity_reference": standing.opportunity_reference,
                "contact_reference": standing.contact_reference,
                "appointment_type_code": standing.appointment_type_code,
                "attendance_code": standing.attendance_code,
                "appointment_status": standing.appointment_status,
                "start_time": standing.start_time,
                "source_read_at": standing.source_read_at,
                "citable": standing.attendance_code == "attended",
            }
        return {
            "appointment_reference": appointment_reference,
            "standing_evidence": payload,
            "superseded_reads": [
                {
                    "appointment_evidence_reference": row.appointment_evidence_reference,
                    "attendance_code": row.attendance_code,
                    "appointment_status": row.appointment_status,
                    "source_read_at": row.source_read_at,
                    "supersedes_read_reference": row.supersedes_read_reference,
                }
                for row in rows
                if not row.standing
            ],
            "citing_terms_versions": citing,
        }

    # ------------------------------------------------------------------ #
    # terms versions
    # ------------------------------------------------------------------ #
    def _build_terms(
        self,
        cfg: MainModel,
        data: dict,
        number: int,
        supersedes: Optional[str],
    ) -> TermsVersion:
        reference = _alloc(cfg, "terms_seq", "TV", 4, cfg.terms_versions)
        pricing = data["pricing"]
        row = TermsVersion(
            terms_version_reference=reference,
            opportunity_reference=data["opportunity_reference"],
            opportunity_version_cited=data["opportunity_version_cited"],
            version_number=number,
            status="SUBMITTED",
            binding_state="current",
            equipment_category_code=data["equipment_category_code"],
            discount_band_code=data["discount_band_code"],
            lines=pricing["lines"],
            equipment_list_total_usd=_as_float(pricing["equipment_list_total_usd"]),
            requested_discount_percent=_as_float(data["percent"]),
            requested_discount_usd=_as_float(pricing["discount_usd"]),
            net_equipment_usd=_as_float(pricing["net_equipment_usd"]),
            freight_basis=data["freight_basis"],
            freight_usd=_as_float(pricing["freight_usd"]),
            installation_basis=data["installation_basis"],
            installation_usd=_as_float(pricing["installation_usd"]),
            total_contract_value_usd=_as_float(pricing["total_contract_value_usd"]),
            payment_terms_code="NET30",
            appointment_reference=data["appointment_reference"],
            requested_install_date=data["requested_install_date"],
            submitted_by_user_reference=SUBMITTER,
            submitted_at=_now(cfg),
            supersedes_terms_version_reference=supersedes,
            note=data["note"],
        )
        cfg.terms_versions[reference] = row
        return row

    @tool
    def submit_terms(
        self,
        opportunity_reference: str,
        opportunity_version_cited: int,
        equipment_category_code: Literal["KITCHEN", "LAUNDRY", "MIXED"],
        lines: List[LineInput],
        requested_discount_percent: float,
        freight_basis: Literal["INCLUDED", "SEPARATE_CHARGE"],
        freight_usd: float,
        installation_basis: Literal["INCLUDED", "SEPARATE_CHARGE"],
        installation_usd: float,
        payment_terms_code: Literal["NET30"],
        appointment_reference: str,
        requested_install_date: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Binds requested USD terms to the current opportunity version for a manager decision.

        All totals and the discount band are computed by the desk; the cited
        opportunity version must still be current and open, and the cited appointment
        must have a standing attended read taken before this submission.

        Args:
            opportunity_reference: AccountBook opportunity reference the terms bind.
            opportunity_version_cited: Current opportunity version from
                get_opportunity_standing.
            equipment_category_code: KITCHEN, LAUNDRY or MIXED; selects the band.
            lines: Non-empty list of objects with item_code, description, quantity
                (integer >= 1) and list_unit_price_usd (> 0, 2dp).
            requested_discount_percent: Version-level discount percent, 0-100, 2dp.
            freight_basis: INCLUDED or SEPARATE_CHARGE.
            freight_usd: Freight in USD; must be 0.00 when INCLUDED.
            installation_basis: INCLUDED or SEPARATE_CHARGE.
            installation_usd: Installation in USD; must be 0.00 when INCLUDED.
            payment_terms_code: NET30, the only supported terms.
            appointment_reference: Attended DemoCalendar appointment justifying the deal.
            requested_install_date: Optional future install date, YYYY-MM-DD.
            note: Optional free-text note.

        Returns:
            The new SUBMITTED version with its lines, band and every USD total; when a
            live version already stands for the opportunity, that existing version is
            returned with duplicate_submission true and nothing is written.
        """
        cfg = _copy(self.config)
        data, problem = _terms_inputs(
            cfg,
            opportunity_reference,
            opportunity_version_cited,
            equipment_category_code,
            lines,
            requested_discount_percent,
            freight_basis,
            freight_usd,
            installation_basis,
            installation_usd,
            payment_terms_code,
            appointment_reference,
            requested_install_date,
            note,
        )
        if problem:
            return problem
        live = _live_terms(cfg, data["opportunity_reference"])
        if live is not None:
            payload = _terms_serialize(cfg, live)
            payload["duplicate_submission"] = True
            return payload
        row = self._build_terms(
            cfg, data, _next_terms_number(cfg, data["opportunity_reference"]), None
        )
        _event(
            cfg,
            "TERMS_VERSION",
            row.terms_version_reference,
            "TERMS_SUBMITTED",
            row.discount_band_code,
            f"Version {row.version_number} submitted for "
            f"{row.opportunity_reference}",
            ["status", "binding_state"],
        )
        problem = self._save(cfg)
        if problem:
            return problem
        payload = _terms_serialize(cfg, row)
        payload["duplicate_submission"] = False
        return payload

    @tool
    def revise_terms(
        self,
        terms_version_reference: str,
        opportunity_reference: str,
        opportunity_version_cited: int,
        equipment_category_code: Literal["KITCHEN", "LAUNDRY", "MIXED"],
        lines: List[LineInput],
        requested_discount_percent: float,
        freight_basis: Literal["INCLUDED", "SEPARATE_CHARGE"],
        freight_usd: float,
        installation_basis: Literal["INCLUDED", "SEPARATE_CHARGE"],
        installation_usd: float,
        payment_terms_code: Literal["NET30"],
        appointment_reference: str,
        requested_install_date: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Corrects a submitted, refused or withdrawn version by superseding it with the next one.

        The replacement must satisfy every submit_terms precondition and no other live
        version may stand for the opportunity. An APPROVED version cannot be revised;
        withdraw its approval first.

        Args:
            terms_version_reference: The version being corrected, e.g. TV-0002.
            opportunity_reference: Corrected AccountBook opportunity reference.
            opportunity_version_cited: Current opportunity version at revision time.
            equipment_category_code: KITCHEN, LAUNDRY or MIXED; re-resolves the band.
            lines: Corrected lines with item_code, description, quantity and
                list_unit_price_usd.
            requested_discount_percent: Corrected discount percent, 0-100, 2dp.
            freight_basis: INCLUDED or SEPARATE_CHARGE.
            freight_usd: Freight in USD; 0.00 when INCLUDED.
            installation_basis: INCLUDED or SEPARATE_CHARGE.
            installation_usd: Installation in USD; 0.00 when INCLUDED.
            payment_terms_code: NET30, the only supported terms.
            appointment_reference: Corrected attended appointment reference.
            requested_install_date: Optional future install date, YYYY-MM-DD.
            note: Optional note recorded on the new version.

        Returns:
            The new SUBMITTED version reference and number, the prior version's new
            status, and the recomputed band and USD totals.
        """
        _, problem = _text(terms_version_reference, "terms_version_reference")
        if problem:
            return problem
        cfg = _copy(self.config)
        prior = cfg.terms_versions.get(terms_version_reference)
        if prior is None:
            return _err(
                "TERMS_VERSION_NOT_FOUND",
                f"No terms version {terms_version_reference}.",
                "terms_version_reference",
            )
        if prior.status not in (
            "SUBMITTED",
            "REFUSED",
            "WITHDRAWN",
            "APPROVAL_WITHDRAWN",
        ):
            if prior.status == "APPROVED":
                return _err(
                    "TERMS_NOT_REVISABLE",
                    f"{terms_version_reference} is APPROVED; withdraw the approval "
                    "before revising.",
                    "terms_version_reference",
                )
            return _err(
                "TERMS_NOT_REVISABLE",
                f"{terms_version_reference} is {prior.status} and can no longer be "
                "revised.",
                "terms_version_reference",
            )
        data, problem = _terms_inputs(
            cfg,
            opportunity_reference,
            opportunity_version_cited,
            equipment_category_code,
            lines,
            requested_discount_percent,
            freight_basis,
            freight_usd,
            installation_basis,
            installation_usd,
            payment_terms_code,
            appointment_reference,
            requested_install_date,
            note,
        )
        if problem:
            return problem
        live = _live_terms(
            cfg, data["opportunity_reference"], exclude=terms_version_reference
        )
        if live is not None:
            return _err(
                "LIVE_VERSION_EXISTS",
                f"{live.terms_version_reference} is already "
                f"{live.status} for {data['opportunity_reference']}; decide or "
                "withdraw it before revising.",
                "opportunity_reference",
            )
        row = self._build_terms(
            cfg,
            data,
            _next_terms_number(cfg, data["opportunity_reference"]),
            terms_version_reference,
        )
        prior.status = "SUPERSEDED"
        prior.superseded_by_terms_version_reference = row.terms_version_reference
        if prior.binding_state == "current":
            prior.binding_state = "withdrawn"
        _event(
            cfg,
            "TERMS_VERSION",
            row.terms_version_reference,
            "TERMS_REVISED",
            "TERMS_CORRECTED",
            f"Version {row.version_number} supersedes {terms_version_reference}",
            ["status", "supersedes_terms_version_reference"],
        )
        problem = self._save(cfg)
        if problem:
            return problem
        return {
            "terms_version_reference": row.terms_version_reference,
            "opportunity_reference": row.opportunity_reference,
            "version_number": row.version_number,
            "status": row.status,
            "binding_state": row.binding_state,
            "supersedes_terms_version_reference": terms_version_reference,
            "previous_version_status": prior.status,
            "equipment_list_total_usd": row.equipment_list_total_usd,
            "requested_discount_percent": row.requested_discount_percent,
            "requested_discount_usd": row.requested_discount_usd,
            "net_equipment_usd": row.net_equipment_usd,
            "total_contract_value_usd": row.total_contract_value_usd,
            "discount_band_code": row.discount_band_code,
            "submitted_at": row.submitted_at,
        }

    @tool
    def withdraw_terms(
        self,
        terms_version_reference: str,
        withdrawal_reason_code: Literal["TERMS_CORRECTED", "WRONG_REFERENCE"],
    ) -> dict:
        """Retires a submitted or refused version built in error so it can never be approved.

        Args:
            terms_version_reference: Version to retire, e.g. TV-0002.
            withdrawal_reason_code: TERMS_CORRECTED or WRONG_REFERENCE.

        Returns:
            The version reference with its new WITHDRAWN status, withdrawn binding
            state, reason and withdrawal instant.
        """
        _, problem = _text(terms_version_reference, "terms_version_reference")
        if problem:
            return problem
        if withdrawal_reason_code not in TERMS_WITHDRAWAL_REASONS:
            return _err(
                "INVALID_WITHDRAWAL_REASON",
                "withdrawal_reason_code must be TERMS_CORRECTED or WRONG_REFERENCE.",
                "withdrawal_reason_code",
            )
        cfg = _copy(self.config)
        row = cfg.terms_versions.get(terms_version_reference)
        if row is None:
            return _err(
                "TERMS_VERSION_NOT_FOUND",
                f"No terms version {terms_version_reference}.",
                "terms_version_reference",
            )
        if row.status not in ("SUBMITTED", "REFUSED"):
            return _err(
                "TERMS_NOT_WITHDRAWABLE",
                "Only SUBMITTED or REFUSED versions can be withdrawn; "
                f"{terms_version_reference} is {row.status}.",
                "terms_version_reference",
            )
        row.status = "WITHDRAWN"
        row.binding_state = "withdrawn"
        _event(
            cfg,
            "TERMS_VERSION",
            terms_version_reference,
            "TERMS_WITHDRAWN",
            withdrawal_reason_code,
            f"Terms withdrawn with {withdrawal_reason_code}",
            ["status", "binding_state"],
        )
        problem = self._save(cfg)
        if problem:
            return problem
        return {
            "terms_version_reference": terms_version_reference,
            "status": row.status,
            "binding_state": row.binding_state,
            "withdrawal_reason_code": withdrawal_reason_code,
            "withdrawn_at": _now(cfg),
        }

    @tool
    def decide_terms(
        self,
        terms_version_reference: str,
        decision: Literal["approve", "refuse"],
        approved_discount_percent: Optional[float] = None,
        refusal_reason_code: Optional[
            Literal[
                "MARGIN_TOO_LOW",
                "DISCOUNT_OUT_OF_BAND",
                "TERMS_NOT_ACCEPTABLE",
                "COMPETITIVE_REVIEW_REQUIRED",
                "EVIDENCE_INSUFFICIENT",
                "OTHER_WITH_NOTE",
            ]
        ] = None,
        decision_note: Optional[str] = None,
    ) -> dict:
        """Records the sales manager's approval or refusal of one submitted terms version.

        An approval at the requested figure approves that version; an approval at a
        lower figure supersedes it with the next numbered APPROVED version, which is
        the version a close must cite. Either band ceiling blocks an approval.

        Args:
            terms_version_reference: The SUBMITTED version being decided.
            decision: approve or refuse.
            approved_discount_percent: For approve only; effective percent, 2dp, not
                above the requested percent and inside the band. Omit to approve as
                requested.
            refusal_reason_code: For refuse only; required, and OTHER_WITH_NOTE also
                requires decision_note. A supplied value outside the reference
                catalog is refused whatever the decision.
            decision_note: Optional manager note.

        Returns:
            The decision record with its band check and approved USD figures, the
            requested version's resulting status, and the standing approved version.
        """
        _, problem = _text(terms_version_reference, "terms_version_reference")
        if problem:
            return problem
        if decision not in ("approve", "refuse"):
            return _err(
                "INVALID_DECISION", "decision must be approve or refuse.", "decision"
            )
        if (
            refusal_reason_code is not None
            and refusal_reason_code not in REFUSAL_REASON_CODES
        ):
            return _err(
                "INVALID_REFUSAL_REASON",
                "refusal_reason_code must be one of "
                f"{', '.join(REFUSAL_REASON_CODES)} when supplied.",
                "refusal_reason_code",
            )
        if decision_note is not None and not isinstance(decision_note, str):
            return _err(
                "INVALID_ARGUMENT", "decision_note must be a string.", "decision_note"
            )
        if approved_discount_percent is not None:
            _, problem = _percent(
                approved_discount_percent, "approved_discount_percent"
            )
            if problem:
                return problem
        cfg = _copy(self.config)
        row = cfg.terms_versions.get(terms_version_reference)
        if row is None:
            return _err(
                "TERMS_VERSION_NOT_FOUND",
                f"No terms version {terms_version_reference}.",
                "terms_version_reference",
            )
        if row.status != "SUBMITTED":
            return _err(
                "TERMS_NOT_SUBMITTED",
                f"{terms_version_reference} is {row.status}; only a SUBMITTED version "
                "can be decided.",
                "terms_version_reference",
            )
        if row.binding_state != "current":
            return _err(
                "TERMS_LAPSED",
                f"{terms_version_reference} has binding_state {row.binding_state}; a "
                "lapsed version cannot be decided. Record the current standing, then "
                "revise the terms.",
                "terms_version_reference",
            )
        standing = _current_standing(cfg, row.opportunity_reference)
        if (
            standing is None
            or standing.opportunity_version_number != row.opportunity_version_cited
            or standing.deal_state != "open"
        ):
            return _err(
                "OPPORTUNITY_VERSION_NOT_CURRENT",
                f"The opportunity version cited by {terms_version_reference} is no "
                "longer the current open version upstream.",
                "terms_version_reference",
            )
        if row.submitted_by_user_reference == DECIDER:
            return _err(
                "SELF_APPROVAL_REFUSED",
                "The operator who submitted a version cannot decide it.",
                "terms_version_reference",
            )

        band = DISCOUNT_BANDS_BY_CODE[row.discount_band_code]
        requested_percent = _dec(row.requested_discount_percent)
        requested_discount = _dec(row.requested_discount_usd)
        check = _band_check(requested_percent, requested_discount, row.discount_band_code)

        if decision == "refuse":
            if refusal_reason_code is None:
                return _err(
                    "REFUSAL_REASON_REQUIRED",
                    "refusal_reason_code is required when refusing terms.",
                    "refusal_reason_code",
                )
            if refusal_reason_code not in REFUSAL_REASON_CODES:
                return _err(
                    "INVALID_REFUSAL_REASON",
                    "refusal_reason_code is not a supported refusal reason.",
                    "refusal_reason_code",
                )
            if refusal_reason_code == "OTHER_WITH_NOTE" and not (
                isinstance(decision_note, str) and decision_note.strip()
            ):
                return _err(
                    "NOTE_REQUIRED",
                    "decision_note is required when the refusal reason is "
                    "OTHER_WITH_NOTE.",
                    "decision_note",
                )
            reference = _alloc(
                cfg, "decision_seq", "DEC", 4, cfg.approval_decisions
            )
            cfg.approval_decisions[reference] = ApprovalDecision(
                decision_reference=reference,
                terms_version_reference=terms_version_reference,
                decision_code="REFUSED",
                discount_band_code=row.discount_band_code,
                band_check=check,
                refusal_reason_code=refusal_reason_code,
                decision_note=decision_note,
                decided_by_user_reference=DECIDER,
                decided_at=_now(cfg),
            )
            row.status = "REFUSED"
            row.binding_state = "withdrawn"
            _event(
                cfg,
                "APPROVAL_DECISION",
                reference,
                "DECISION_RECORDED",
                "REFUSED",
                f"{terms_version_reference} refused: {refusal_reason_code}",
                ["decision_code"],
            )
            problem = self._save(cfg)
            if problem:
                return problem
            return {
                "decision_reference": reference,
                "terms_version_reference": terms_version_reference,
                "decision_code": "REFUSED",
                "band_check": check,
                "discount_band_code": row.discount_band_code,
                "approved_discount_percent": None,
                "approved_discount_usd": None,
                "approved_total_contract_value_usd": None,
                "approved_terms_version_reference": None,
                "refusal_reason_code": refusal_reason_code,
                "decision_note": decision_note,
                "decided_by_user_reference": DECIDER,
                "decided_at": _now(cfg),
                "requested_version_status": row.status,
                "approved_version": None,
            }

        if approved_discount_percent is None:
            effective = requested_percent
        else:
            effective, problem = _percent(
                approved_discount_percent, "approved_discount_percent"
            )
            if problem:
                return problem
        if effective > requested_percent:
            return _err(
                "APPROVAL_EXCEEDS_REQUEST",
                f"Approved figure {effective}% is above the requested "
                f"{requested_percent}% on {terms_version_reference}.",
                "approved_discount_percent",
            )
        effective_discount = _q(
            _dec(row.equipment_list_total_usd) * effective / Decimal("100")
        )
        approved_check = _band_check(
            effective, effective_discount, row.discount_band_code
        )
        if approved_check != "within_band":
            ceiling = (
                f"{band['max_discount_percent']}%"
                if approved_check == "exceeds_percent_ceiling"
                else f"USD {band['max_discount_usd']:.2f}"
            )
            return _err(
                "EXCEEDS_APPROVAL_BAND",
                f"{effective}% exceeds the {ceiling} ceiling for "
                f"{row.discount_band_code}; approve a lower figure or refuse.",
                "approved_discount_percent",
            )

        reference = _alloc(cfg, "decision_seq", "DEC", 4, cfg.approval_decisions)
        if effective == requested_percent:
            row.status = "APPROVED"
            row.approval_decision_reference = reference
            approved_reference = row.terms_version_reference
            approved_row = row
            code = "APPROVED_AS_REQUESTED"
            approved_discount_value = requested_discount
        else:
            approved_reference = _alloc(cfg, "terms_seq", "TV", 4, cfg.terms_versions)
            try:
                pricing = _price_terms(
                    [
                        {
                            "line_number": line.line_number,
                            "item_code": line.item_code,
                            "description": line.description,
                            "quantity": line.quantity,
                            "list_unit_price_usd": _dec(line.list_unit_price_usd),
                            "line_extension_usd": _dec(line.line_extension_usd),
                        }
                        for line in row.lines
                    ],
                    effective,
                    row.freight_basis,
                    _dec(row.freight_usd),
                    row.installation_basis,
                    _dec(row.installation_usd),
                )
            except (InvalidOperation, OverflowError, ValueError):
                return _err(
                    "AMOUNT_OUT_OF_RANGE",
                    "The terms amounts are outside the supported USD range.",
                    "terms_version_reference",
                )
            approved_row = TermsVersion(
                terms_version_reference=approved_reference,
                opportunity_reference=row.opportunity_reference,
                opportunity_version_cited=row.opportunity_version_cited,
                version_number=_next_terms_number(cfg, row.opportunity_reference),
                status="APPROVED",
                binding_state="current",
                equipment_category_code=row.equipment_category_code,
                discount_band_code=row.discount_band_code,
                lines=pricing["lines"],
                equipment_list_total_usd=_as_float(pricing["equipment_list_total_usd"]),
                requested_discount_percent=_as_float(effective),
                requested_discount_usd=_as_float(pricing["discount_usd"]),
                net_equipment_usd=_as_float(pricing["net_equipment_usd"]),
                freight_basis=row.freight_basis,
                freight_usd=_as_float(pricing["freight_usd"]),
                installation_basis=row.installation_basis,
                installation_usd=_as_float(pricing["installation_usd"]),
                total_contract_value_usd=_as_float(
                    pricing["total_contract_value_usd"]
                ),
                payment_terms_code="NET30",
                appointment_reference=row.appointment_reference,
                requested_install_date=row.requested_install_date,
                submitted_by_user_reference=row.submitted_by_user_reference,
                submitted_at=_now(cfg),
                supersedes_terms_version_reference=row.terms_version_reference,
                approval_decision_reference=reference,
                note=row.note,
            )
            cfg.terms_versions[approved_reference] = approved_row
            row.status = "SUPERSEDED"
            row.binding_state = "withdrawn"
            row.superseded_by_terms_version_reference = approved_reference
            approved_discount_value = _dec(approved_row.requested_discount_usd)
            code = "APPROVED_AT_REVISED_FIGURE"

        cfg.approval_decisions[reference] = ApprovalDecision(
            decision_reference=reference,
            terms_version_reference=terms_version_reference,
            decision_code=code,
            approved_terms_version_reference=approved_reference,
            approved_discount_percent=_as_float(effective),
            approved_discount_usd=_as_float(approved_discount_value),
            approved_total_contract_value_usd=approved_row.total_contract_value_usd,
            discount_band_code=row.discount_band_code,
            band_check=check,
            decision_note=decision_note,
            decided_by_user_reference=DECIDER,
            decided_at=_now(cfg),
        )
        _event(
            cfg,
            "APPROVAL_DECISION",
            reference,
            "DECISION_RECORDED",
            code,
            f"{terms_version_reference} {code} as {approved_reference}",
            ["decision_code", "approved_terms_version_reference"],
        )
        problem = self._save(cfg)
        if problem:
            return problem
        return {
            "decision_reference": reference,
            "terms_version_reference": terms_version_reference,
            "decision_code": code,
            "band_check": check,
            "discount_band_code": row.discount_band_code,
            "approved_discount_percent": _as_float(effective),
            "approved_discount_usd": _as_float(approved_discount_value),
            "approved_total_contract_value_usd": approved_row.total_contract_value_usd,
            "approved_terms_version_reference": approved_reference,
            "refusal_reason_code": None,
            "decision_note": decision_note,
            "decided_by_user_reference": DECIDER,
            "decided_at": _now(cfg),
            "requested_version_status": row.status,
            "approved_version": {
                "terms_version_reference": approved_row.terms_version_reference,
                "version_number": approved_row.version_number,
                "status": approved_row.status,
                "binding_state": approved_row.binding_state,
                "requested_discount_percent": approved_row.requested_discount_percent,
                "requested_discount_usd": approved_row.requested_discount_usd,
                "net_equipment_usd": approved_row.net_equipment_usd,
                "freight_usd": approved_row.freight_usd,
                "installation_usd": approved_row.installation_usd,
                "total_contract_value_usd": approved_row.total_contract_value_usd,
            },
        }

    @tool
    def withdraw_approval(
        self,
        terms_version_reference: str,
        withdrawal_reason_code: Literal["APPROVAL_WITHDRAWN", "TERMS_CORRECTED"],
    ) -> dict:
        """Retires an approval recorded in error, together with any close and package resting on it.

        Args:
            terms_version_reference: The APPROVED version whose approval is retired.
            withdrawal_reason_code: APPROVAL_WITHDRAWN or TERMS_CORRECTED.

        Returns:
            The version reference with its APPROVAL_WITHDRAWN status, the retired
            decision reference, and the withdrawn close and package references when
            they existed.
        """
        _, problem = _text(terms_version_reference, "terms_version_reference")
        if problem:
            return problem
        if withdrawal_reason_code not in APPROVAL_WITHDRAWAL_REASONS:
            return _err(
                "INVALID_WITHDRAWAL_REASON",
                "withdrawal_reason_code must be APPROVAL_WITHDRAWN or "
                "TERMS_CORRECTED.",
                "withdrawal_reason_code",
            )
        cfg = _copy(self.config)
        row = cfg.terms_versions.get(terms_version_reference)
        if row is None:
            return _err(
                "TERMS_VERSION_NOT_FOUND",
                f"No terms version {terms_version_reference}.",
                "terms_version_reference",
            )
        if row.status != "APPROVED":
            return _err(
                "NO_APPROVAL_TO_WITHDRAW",
                f"{terms_version_reference} is {row.status}, not APPROVED.",
                "terms_version_reference",
            )
        decision = _decision_for_approved(cfg, terms_version_reference)
        if decision is None:
            return _err(
                "NO_APPROVAL_TO_WITHDRAW",
                f"No live approval decision found for {terms_version_reference}.",
                "terms_version_reference",
            )
        now = _now(cfg)
        decision.decision_code = "WITHDRAWN"
        decision.withdrawal_reason_code = withdrawal_reason_code
        decision.withdrawn_at = now
        row.status = "APPROVAL_WITHDRAWN"
        row.binding_state = "withdrawn"
        _event(
            cfg,
            "APPROVAL_DECISION",
            decision.decision_reference,
            "APPROVAL_WITHDRAWN",
            withdrawal_reason_code,
            f"Approval of {terms_version_reference} withdrawn",
            ["decision_code", "withdrawal_reason_code", "withdrawn_at"],
        )
        close_ref = None
        package_ref = None
        standing_close = _standing_close(cfg, row.opportunity_reference)
        if standing_close is not None:
            close_ref, package_ref = _withdraw_close_and_package(
                cfg, standing_close, "APPROVAL_WITHDRAWN"
            )
        problem = self._save(cfg)
        if problem:
            return problem
        return {
            "terms_version_reference": terms_version_reference,
            "status": row.status,
            "binding_state": row.binding_state,
            "decision_reference": decision.decision_reference,
            "decision_code": decision.decision_code,
            "withdrawal_reason_code": withdrawal_reason_code,
            "withdrawn_at": now,
            "withdrawn_close_reference": close_ref,
            "withdrawn_package_reference": package_ref,
        }

    # ------------------------------------------------------------------ #
    # closes and handoff packages
    # ------------------------------------------------------------------ #
    @tool
    def record_close_won(
        self,
        opportunity_reference: str,
        terms_version_reference: str,
        opportunity_version_cited: int,
        appointment_reference: str,
    ) -> dict:
        """Records closed-won against an approved version and attended demo, issuing the handoff.

        Every check runs before any write: the terms version must be APPROVED and
        current, its opportunity version must still be the current open version, the
        appointment must have standing attended evidence for the same opportunity and
        contact, and the opportunity must not already have a standing close.

        Args:
            opportunity_reference: Opportunity being closed.
            terms_version_reference: The APPROVED current version to close against.
            opportunity_version_cited: Opportunity version being closed; must equal the
                current standing version.
            appointment_reference: The attended DemoCalendar appointment justifying the
                close.

        Returns:
            The close reference with its status, selling period and total, plus the
            issued handoff package with every identifier and USD total fulfillment needs.
        """
        for field, value in (
            ("opportunity_reference", opportunity_reference),
            ("terms_version_reference", terms_version_reference),
            ("appointment_reference", appointment_reference),
        ):
            _, problem = _text(value, field)
            if problem:
                return problem
        version, problem = _int_arg(opportunity_version_cited, "opportunity_version_cited")
        if problem:
            return problem
        cfg = _copy(self.config)
        row = cfg.terms_versions.get(terms_version_reference)
        if row is None:
            return _err(
                "TERMS_VERSION_NOT_FOUND",
                f"No terms version {terms_version_reference}.",
                "terms_version_reference",
            )
        if row.status != "APPROVED":
            return _err(
                "TERMS_NOT_APPROVED",
                f"{terms_version_reference} is {row.status} and cannot carry a close.",
                "terms_version_reference",
            )
        if row.binding_state != "current":
            return _err(
                "TERMS_LAPSED",
                f"{terms_version_reference} has binding_state {row.binding_state}; a "
                "lapsed version cannot carry a close.",
                "terms_version_reference",
            )
        if row.opportunity_reference != opportunity_reference:
            return _err(
                "OPPORTUNITY_MISMATCH",
                f"{terms_version_reference} binds {row.opportunity_reference}, not "
                f"{opportunity_reference}.",
                "opportunity_reference",
            )
        if row.opportunity_version_cited != version:
            return _err(
                "OPPORTUNITY_VERSION_MISMATCH",
                f"{terms_version_reference} was approved against opportunity version "
                f"{row.opportunity_version_cited}, not {version}.",
                "opportunity_version_cited",
            )
        standing = _current_standing(cfg, opportunity_reference)
        if standing is None:
            return _err(
                "OPPORTUNITY_NOT_FOUND",
                f"No opportunity standing recorded for {opportunity_reference}.",
                "opportunity_reference",
            )
        if standing.opportunity_version_number != version:
            return _err(
                "OPPORTUNITY_VERSION_NOT_CURRENT",
                f"Opportunity version {version} is superseded; the current version is "
                f"{standing.opportunity_version_number}.",
                "opportunity_version_cited",
            )
        if standing.deal_state != "open":
            return _err(
                "DEAL_NOT_OPEN",
                f"Opportunity {opportunity_reference} is {standing.deal_state} upstream; "
                "only an open deal can be closed here.",
                "opportunity_reference",
            )
        evidence = _standing_evidence(cfg, appointment_reference)
        if evidence is None:
            return _err(
                "EVIDENCE_NOT_FOUND",
                f"No standing appointment evidence recorded for "
                f"{appointment_reference}.",
                "appointment_reference",
            )
        if evidence.attendance_code != "attended":
            return _err(
                "DEMO_NOT_ATTENDED",
                f"Appointment {appointment_reference} standing read is "
                f"{evidence.attendance_code}; only an attended demo can carry a close.",
                "appointment_reference",
            )
        if (
            evidence.opportunity_reference != opportunity_reference
            or evidence.contact_reference != standing.contact_reference
        ):
            return _err(
                "EVIDENCE_MISMATCH",
                f"Appointment {appointment_reference} is recorded for "
                f"{evidence.opportunity_reference}/{evidence.contact_reference}, not "
                f"{opportunity_reference}/{standing.contact_reference}.",
                "appointment_reference",
            )
        decision = _decision_for_approved(cfg, terms_version_reference)
        if decision is None:
            return _err(
                "APPROVAL_NOT_STANDING",
                f"No standing approval decision governs {terms_version_reference}.",
                "terms_version_reference",
            )
        if _dec(decision.approved_total_contract_value_usd or 0) != _dec(
            row.total_contract_value_usd
        ):
            return _err(
                "TOTALS_INCONSISTENT",
                f"The approval for {terms_version_reference} totals USD "
                f"{decision.approved_total_contract_value_usd} but the version totals "
                f"USD {row.total_contract_value_usd}.",
                "terms_version_reference",
            )
        existing = _standing_close(cfg, opportunity_reference)
        if existing is not None:
            return _err(
                "CLOSE_ALREADY_STANDING",
                f"{existing.close_reference} is already STANDING for "
                f"{opportunity_reference}; withdraw it before recording another close.",
                "opportunity_reference",
            )

        now = _now(cfg)
        close_reference = _alloc(cfg, "close_seq", "CLS", 4, cfg.closes)
        local_day = _local_date(cfg).isoformat()
        cfg.closes[close_reference] = CloseRecord(
            close_reference=close_reference,
            opportunity_reference=opportunity_reference,
            opportunity_version_cited=version,
            terms_version_reference=terms_version_reference,
            appointment_reference=appointment_reference,
            total_contract_value_usd=row.total_contract_value_usd,
            selling_period=(
                "Q3-2026" if local_day <= SELLING_PERIOD_END else None
            ),
            closed_at=now,
            recorded_by_user_reference=SUBMITTER,
        )
        package_reference = _alloc(
            cfg, "package_seq", "HOP", 4, cfg.handoff_packages
        )
        cfg.handoff_packages[package_reference] = HandoffPackage(
            package_reference=package_reference,
            close_reference=close_reference,
            organization_reference=standing.organization_reference,
            opportunity_reference=opportunity_reference,
            opportunity_version_number=version,
            terms_version_reference=terms_version_reference,
            approval_decision_reference=decision.decision_reference,
            equipment_list_total_usd=row.equipment_list_total_usd,
            discount_usd=row.requested_discount_usd,
            net_equipment_usd=row.net_equipment_usd,
            freight_usd=row.freight_usd,
            installation_usd=row.installation_usd,
            total_contract_value_usd=row.total_contract_value_usd,
            payment_terms_code="NET30",
            requested_install_date=row.requested_install_date,
            approved_at=decision.decided_at,
            issued_at=now,
        )
        _event(
            cfg,
            "CLOSE",
            close_reference,
            "CLOSE_RECORDED",
            "CLOSED_WON",
            f"Closed won against {terms_version_reference}",
            ["status", "total_contract_value_usd"],
        )
        _event(
            cfg,
            "HANDOFF_PACKAGE",
            package_reference,
            "PACKAGE_ISSUED",
            "ISSUED",
            f"Issued from close {close_reference}",
            ["status"],
        )
        problem = self._save(cfg)
        if problem:
            return problem
        package = cfg.handoff_packages[package_reference]
        return {
            "close_reference": close_reference,
            "opportunity_reference": opportunity_reference,
            "opportunity_version_cited": version,
            "terms_version_reference": terms_version_reference,
            "appointment_reference": appointment_reference,
            "close_outcome": "CLOSED_WON",
            "status": "STANDING",
            "total_contract_value_usd": row.total_contract_value_usd,
            "selling_period": cfg.closes[close_reference].selling_period,
            "closed_at": now,
            "handoff_package": package.model_dump(),
        }

    @tool
    def withdraw_close(
        self,
        close_reference: str,
        withdrawal_reason_code: Literal["WRONG_REFERENCE", "DUPLICATE_CLOSE"],
    ) -> dict:
        """Retires a standing close and its issued handoff package so the deal can be re-closed.

        Args:
            close_reference: The STANDING close to retire, e.g. CLS-0002.
            withdrawal_reason_code: WRONG_REFERENCE or DUPLICATE_CLOSE.

        Returns:
            The close reference with its WITHDRAWN status and reason, and the package
            reference now also WITHDRAWN.
        """
        _, problem = _text(close_reference, "close_reference")
        if problem:
            return problem
        if withdrawal_reason_code not in CLOSE_WITHDRAWAL_REASONS:
            return _err(
                "INVALID_WITHDRAWAL_REASON",
                "withdrawal_reason_code must be WRONG_REFERENCE or DUPLICATE_CLOSE.",
                "withdrawal_reason_code",
            )
        cfg = _copy(self.config)
        close = cfg.closes.get(close_reference)
        if close is None:
            return _err(
                "CLOSE_NOT_FOUND",
                f"No close {close_reference}.",
                "close_reference",
            )
        if close.status != "STANDING":
            return _err(
                "CLOSE_NOT_STANDING",
                f"{close_reference} is already {close.status}.",
                "close_reference",
            )
        _, package_reference = _withdraw_close_and_package(
            cfg, close, withdrawal_reason_code
        )
        problem = self._save(cfg)
        if problem:
            return problem
        package = (
            cfg.handoff_packages.get(package_reference)
            if package_reference is not None
            else None
        )
        return {
            "close_reference": close_reference,
            "status": close.status,
            "withdrawal_reason_code": withdrawal_reason_code,
            "withdrawn_at": close.withdrawn_at,
            "package_reference": package_reference,
            "package_status": package.status if package is not None else None,
        }

    # ------------------------------------------------------------------ #
    # reference data
    # ------------------------------------------------------------------ #
    @tool
    def get_reference_data(self) -> dict:
        """Returns the desk identity, clock projection and the closed reference catalogs.

        Args:
            None.

        Returns:
            A dict with desk_name, current_time (UTC) and current_time_local
            (America/Los_Angeles), office_hours, currency, the operator references,
            discount_bands carrying both percent and USD ceilings, and every closed
            code set the other tools accept.
        """
        return {
            "desk_name": DESK_NAME,
            "current_time": _now(self.config),
            "current_time_local": _local_iso(self.config.current_time),
            "office_hours": "08:00-17:30 America/Los_Angeles, Mon-Fri",
            "currency": CURRENCY,
            "time_zone": self.config.time_zone,
            "operator": {
                "submitter_user_reference": SUBMITTER,
                "decider_user_reference": DECIDER,
            },
            "discount_bands": [
                {
                    "discount_band_code": DISCOUNT_BANDS[code]["discount_band_code"],
                    "equipment_category_code": code,
                    "max_discount_percent": DISCOUNT_BANDS[code][
                        "max_discount_percent"
                    ],
                    "max_discount_usd": DISCOUNT_BANDS[code]["max_discount_usd"],
                }
                for code in ("KITCHEN", "LAUNDRY", "MIXED")
            ],
            "payment_terms_codes": ["NET30"],
            "terms_version_statuses": list(TERMS_VERSION_STATUSES),
            "binding_states": list(BINDING_STATES),
            "decision_codes": list(DECISION_CODES),
            "refusal_reason_codes": list(REFUSAL_REASON_CODES),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "freight_and_installation_bases": list(BASES),
            "equipment_category_codes": ["KITCHEN", "LAUNDRY", "MIXED"],
            "selling_period_end": SELLING_PERIOD_END,
        }


    # ------------------------------------------------------------------ #
    # terms, close and package reads
    # ------------------------------------------------------------------ #
    @tool
    def get_terms_version(self, terms_version_reference: str) -> dict:
        """Reads one terms version in full: lines, band, totals, decision and chain.

        Args:
            terms_version_reference: Version reference, e.g. TV-0003.

        Returns:
            The version with nested lines, its approval decision, the supersedes and
            superseded-by references, and whether the cited opportunity version and
            attended demo still stand.
        """
        _, problem = _text(terms_version_reference, "terms_version_reference")
        if problem:
            return problem
        row = self.config.terms_versions.get(terms_version_reference)
        if row is None:
            return _err(
                "TERMS_VERSION_NOT_FOUND",
                f"No terms version {terms_version_reference}.",
                "terms_version_reference",
            )
        return _terms_serialize(self.config, row)

    @tool
    def list_terms_versions(
        self,
        opportunity_reference: Optional[str] = None,
        status: Optional[
            Literal[
                "SUBMITTED",
                "APPROVED",
                "REFUSED",
                "WITHDRAWN",
                "SUPERSEDED",
                "APPROVAL_WITHDRAWN",
            ]
        ] = None,
        binding_state: Optional[
            Literal[
                "current",
                "lapsed_opportunity_version",
                "lapsed_appointment_evidence",
                "withdrawn",
            ]
        ] = None,
        decision_code: Optional[
            Literal[
                "APPROVED_AS_REQUESTED",
                "APPROVED_AT_REVISED_FIGURE",
                "REFUSED",
                "WITHDRAWN",
            ]
        ] = None,
        submitted_from: Optional[str] = None,
        submitted_to: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Finds terms versions by opportunity, status, binding state, decision or window.

        Filters combine with AND and rows are ordered newest submission first; a
        filter value outside its catalog is refused, while a catalog value matching no
        row yields an empty page.

        Args:
            opportunity_reference: Restrict to one opportunity.
            status: SUBMITTED, APPROVED, REFUSED, WITHDRAWN, SUPERSEDED or
                APPROVAL_WITHDRAWN.
            binding_state: current, lapsed_opportunity_version,
                lapsed_appointment_evidence or withdrawn.
            decision_code: APPROVED_AS_REQUESTED, APPROVED_AT_REVISED_FIGURE, REFUSED
                or WITHDRAWN.
            submitted_from: Inclusive ISO 8601 lower bound on submitted_at.
            submitted_to: Inclusive ISO 8601 upper bound on submitted_at.
            limit: Page size, 1-100; defaults to 25.
            offset: Rows to skip; defaults to 0.

        Returns:
            total, limit, offset and items, each item carrying the reference, version
            number, status, binding state, band, discount percent, total and submission
            instant to read with get_terms_version.
        """
        limit, offset, problem = _page_args(limit, offset)
        if problem:
            return problem
        status, problem = _enum_filter(status, TERMS_VERSION_STATUSES, "status")
        if problem:
            return problem
        binding_state, problem = _enum_filter(
            binding_state, BINDING_STATES, "binding_state"
        )
        if problem:
            return problem
        decision_code, problem = _enum_filter(
            decision_code, DECISION_CODES, "decision_code"
        )
        if problem:
            return problem
        low, problem = _window(submitted_from, "submitted_from")
        if problem:
            return problem
        high, problem = _window(submitted_to, "submitted_to")
        if problem:
            return problem
        rows = []
        for row in self.config.terms_versions.values():
            if opportunity_reference is not None and row.opportunity_reference != opportunity_reference:
                continue
            if status is not None and row.status != status:
                continue
            if binding_state is not None and row.binding_state != binding_state:
                continue
            if decision_code is not None:
                decision = _governing_decision(self.config, row)
                if decision is None or decision.decision_code != decision_code:
                    continue
            submitted = _parse_instant(row.submitted_at)
            if low is not None and submitted < low:
                continue
            if high is not None and submitted > high:
                continue
            rows.append(
                {
                    "terms_version_reference": row.terms_version_reference,
                    "opportunity_reference": row.opportunity_reference,
                    "version_number": row.version_number,
                    "status": row.status,
                    "binding_state": row.binding_state,
                    "discount_band_code": row.discount_band_code,
                    "requested_discount_percent": row.requested_discount_percent,
                    "total_contract_value_usd": row.total_contract_value_usd,
                    "submitted_at": row.submitted_at,
                }
            )
        rows.sort(
            key=lambda row: (row["submitted_at"], row["terms_version_reference"]),
            reverse=True,
        )
        return _paginate(rows, limit, offset)

    @tool
    def get_close(self, close_reference: str) -> dict:
        """Reads one close with its handoff package and withdrawal state.

        Args:
            close_reference: Close reference, e.g. CLS-0002.

        Returns:
            The close with its total, selling period and status, the cited terms
            version's status and binding state, and the package issued from it.
        """
        _, problem = _text(close_reference, "close_reference")
        if problem:
            return problem
        close = self.config.closes.get(close_reference)
        if close is None:
            return _err(
                "CLOSE_NOT_FOUND",
                f"No close {close_reference}.",
                "close_reference",
            )
        terms = self.config.terms_versions.get(close.terms_version_reference)
        package = _package_for_close(self.config, close_reference)
        return {
            "close_reference": close.close_reference,
            "opportunity_reference": close.opportunity_reference,
            "opportunity_version_cited": close.opportunity_version_cited,
            "terms_version_reference": close.terms_version_reference,
            "appointment_reference": close.appointment_reference,
            "close_outcome": close.close_outcome,
            "status": close.status,
            "total_contract_value_usd": close.total_contract_value_usd,
            "selling_period": close.selling_period,
            "closed_at": close.closed_at,
            "recorded_by_user_reference": close.recorded_by_user_reference,
            "withdrawal_reason_code": close.withdrawal_reason_code,
            "withdrawn_at": close.withdrawn_at,
            "terms_version_status": terms.status if terms is not None else None,
            "terms_version_binding_state": (
                terms.binding_state if terms is not None else None
            ),
            "handoff_package": (
                {
                    "package_reference": package.package_reference,
                    "status": package.status,
                    "total_contract_value_usd": package.total_contract_value_usd,
                    "issued_at": package.issued_at,
                    "withdrawal_reason_code": package.withdrawal_reason_code,
                }
                if package is not None
                else None
            ),
        }

    @tool
    def list_closes(
        self,
        opportunity_reference: Optional[str] = None,
        status: Optional[Literal["STANDING", "WITHDRAWN"]] = None,
        closed_from: Optional[str] = None,
        closed_to: Optional[str] = None,
        selling_period: Optional[Literal["Q3-2026"]] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Finds closes by opportunity, standing status, closed window or selling period.

        Filters combine with AND and rows are ordered newest close first; a filter
        value outside its catalog is refused, while a catalog value matching no row
        yields an empty page.

        Args:
            opportunity_reference: Restrict to one opportunity.
            status: STANDING or WITHDRAWN.
            closed_from: Inclusive ISO 8601 lower bound on closed_at.
            closed_to: Inclusive ISO 8601 upper bound on closed_at.
            selling_period: Q3-2026 to restrict to closes on or before 2026-09-30.
            limit: Page size, 1-100; defaults to 25.
            offset: Rows to skip; defaults to 0.

        Returns:
            total, limit, offset and items, each carrying the close reference, terms
            version, status, total, selling period and its package reference and status.
        """
        limit, offset, problem = _page_args(limit, offset)
        if problem:
            return problem
        status, problem = _enum_filter(status, CLOSE_STATUSES, "status")
        if problem:
            return problem
        selling_period, problem = _enum_filter(
            selling_period, SELLING_PERIODS, "selling_period"
        )
        if problem:
            return problem
        low, problem = _window(closed_from, "closed_from")
        if problem:
            return problem
        high, problem = _window(closed_to, "closed_to")
        if problem:
            return problem
        rows = []
        for close in self.config.closes.values():
            if opportunity_reference is not None and close.opportunity_reference != opportunity_reference:
                continue
            if status is not None and close.status != status:
                continue
            if selling_period is not None and close.selling_period != selling_period:
                continue
            closed = _parse_instant(close.closed_at)
            if low is not None and closed < low:
                continue
            if high is not None and closed > high:
                continue
            package = _package_for_close(self.config, close.close_reference)
            rows.append(
                {
                    "close_reference": close.close_reference,
                    "opportunity_reference": close.opportunity_reference,
                    "terms_version_reference": close.terms_version_reference,
                    "status": close.status,
                    "total_contract_value_usd": close.total_contract_value_usd,
                    "selling_period": close.selling_period,
                    "closed_at": close.closed_at,
                    "package_reference": (
                        package.package_reference if package is not None else None
                    ),
                    "package_status": package.status if package is not None else None,
                }
            )
        rows.sort(
            key=lambda row: (row["closed_at"], row["close_reference"]), reverse=True
        )
        return _paginate(rows, limit, offset)

    @tool
    def get_handoff_package(self, package_reference: str) -> dict:
        """Reads one handoff package so a fulfillment desk can verify it independently.

        Args:
            package_reference: Package reference, e.g. HOP-0002.

        Returns:
            The package with every identifier and USD total, its governing approval
            decision, the close it came from, and a verification block stating whether
            the terms version, opportunity version, close and totals still hold. A
            withdrawn package still returns with its reason.
        """
        _, problem = _text(package_reference, "package_reference")
        if problem:
            return problem
        package = self.config.handoff_packages.get(package_reference)
        if package is None:
            return _err(
                "PACKAGE_NOT_FOUND",
                f"No handoff package {package_reference}.",
                "package_reference",
            )
        close = self.config.closes.get(package.close_reference)
        terms = self.config.terms_versions.get(package.terms_version_reference)
        standing = _current_standing(self.config, package.opportunity_reference)
        approved_and_current = (
            terms is not None
            and terms.status == "APPROVED"
            and terms.binding_state == "current"
        )
        version_current = (
            standing is not None
            and standing.opportunity_version_number == package.opportunity_version_number
        )
        totals_consistent = False
        if terms is not None:
            totals_consistent = (
                _dec(terms.equipment_list_total_usd) == _dec(package.equipment_list_total_usd)
                and _dec(terms.requested_discount_usd) == _dec(package.discount_usd)
                and _dec(terms.net_equipment_usd) == _dec(package.net_equipment_usd)
                and _dec(terms.freight_usd) == _dec(package.freight_usd)
                and _dec(terms.installation_usd) == _dec(package.installation_usd)
                and _dec(terms.total_contract_value_usd)
                == _dec(package.total_contract_value_usd)
            )
        return {
            "package_reference": package.package_reference,
            "status": package.status,
            "close_reference": package.close_reference,
            "organization_reference": package.organization_reference,
            "opportunity_reference": package.opportunity_reference,
            "opportunity_version_number": package.opportunity_version_number,
            "terms_version_reference": package.terms_version_reference,
            "approval_decision_reference": package.approval_decision_reference,
            "currency": package.currency,
            "equipment_list_total_usd": package.equipment_list_total_usd,
            "discount_usd": package.discount_usd,
            "net_equipment_usd": package.net_equipment_usd,
            "freight_usd": package.freight_usd,
            "installation_usd": package.installation_usd,
            "total_contract_value_usd": package.total_contract_value_usd,
            "payment_terms_code": package.payment_terms_code,
            "requested_install_date": package.requested_install_date,
            "approved_at": package.approved_at,
            "issued_at": package.issued_at,
            "withdrawal_reason_code": package.withdrawal_reason_code,
            "verification": {
                "terms_version_approved_and_current": approved_and_current,
                "opportunity_version_current": version_current,
                "close_standing": close is not None and close.status == "STANDING",
                "totals_consistent": totals_consistent,
                "package_issued": package.status == "ISSUED",
            },
        }

    @tool
    def list_terms_events(
        self,
        entity_kind: Optional[
            Literal[
                "OPPORTUNITY_STANDING",
                "APPOINTMENT_EVIDENCE",
                "TERMS_VERSION",
                "APPROVAL_DECISION",
                "CLOSE",
                "HANDOFF_PACKAGE",
            ]
        ] = None,
        entity_reference: Optional[str] = None,
        event_type: Optional[str] = None,
        occurred_from: Optional[str] = None,
        occurred_to: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Reads the append-only desk trail so lapses, withdrawals and re-issues are visible.

        Filters combine with AND and events are ordered newest first; a filter value
        outside its catalog is refused, while a catalog value matching no row yields an
        empty page.

        Args:
            entity_kind: OPPORTUNITY_STANDING, APPOINTMENT_EVIDENCE, TERMS_VERSION,
                APPROVAL_DECISION, CLOSE or HANDOFF_PACKAGE.
            entity_reference: Restrict to one record reference.
            event_type: Event type such as TERMS_LAPSED, CLOSE_WITHDRAWN or
                PACKAGE_ISSUED.
            occurred_from: Inclusive ISO 8601 lower bound on occurred_at.
            occurred_to: Inclusive ISO 8601 upper bound on occurred_at.
            limit: Page size, 1-100; defaults to 25.
            offset: Rows to skip; defaults to 0.

        Returns:
            total, limit, offset and items, each carrying its reference, entity, event
            type, UTC instant and America/Los_Angeles projection, reason and note.
        """
        limit, offset, problem = _page_args(limit, offset)
        if problem:
            return problem
        entity_kind, problem = _enum_filter(entity_kind, ENTITY_KINDS, "entity_kind")
        if problem:
            return problem
        low, problem = _window(occurred_from, "occurred_from")
        if problem:
            return problem
        high, problem = _window(occurred_to, "occurred_to")
        if problem:
            return problem
        rows = []
        for event in self.config.desk_events.values():
            if entity_kind is not None and event.entity_kind != entity_kind:
                continue
            if entity_reference is not None and event.entity_reference != entity_reference:
                continue
            if event_type is not None and event.event_type != event_type:
                continue
            occurred = _parse_instant(event.occurred_at)
            if low is not None and occurred < low:
                continue
            if high is not None and occurred > high:
                continue
            rows.append(event.model_dump())
        rows.sort(
            key=lambda row: (row["occurred_at"], row["event_reference"]), reverse=True
        )
        return _paginate(rows, limit, offset)


TOOL_CLASS = DealDesk
