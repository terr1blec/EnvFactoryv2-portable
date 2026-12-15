"""ClubBylaws - the Cohasset Rowing Club secretary's versioned bylaws and spending-policy console."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------------
# constants
# --------------------------------------------------------------------------------------------

FUND_CODE_LABELS: Dict[str, Tuple[str, bool]] = {
    "GENERAL": ("Unrestricted general fund", False),
    "REGATTA": ("Regatta operations and safety", True),
    "EQUIPMENT": ("Capital equipment", True),
}

ACTION_CODE_LABELS: Dict[str, str] = {
    "VENDOR_PAYMENT": "Payment to a vendor",
    "MEMBER_REIMBURSEMENT": "Reimbursement of a member's expense",
    "FUND_TRANSFER": "Transfer between club funds",
}

EXPENSE_CATEGORY_LABELS: Dict[str, str] = {
    "BUOY_RENTAL": "Buoy rentals",
    "SAFETY_BOAT_FUEL": "Safety-boat fuel",
    "REGATTA_ENTRY_FEE": "Regatta entry fees",
    "OFFICIALS_STIPEND": "Officials' stipends",
    "BOAT_MAINTENANCE": "Boat maintenance",
    "DOCK_REPAIR": "Dock repair",
    "EQUIPMENT_PURCHASE": "Equipment purchase",
    "COACHING": "Coaching",
    "INSURANCE": "Insurance",
    "TRAVEL": "Team travel",
}

OFFICER_ROLE_LABELS: Dict[str, str] = {
    "COMMODORE": "Commodore",
    "VICE_COMMODORE": "Vice Commodore",
    "TREASURER": "Treasurer",
    "SECRETARY": "Secretary",
}

ADOPTING_BODY_LABELS: Dict[str, str] = {
    "BOARD": "Board of directors",
    "MEMBERSHIP": "Annual or special membership meeting",
    "EXECUTIVE_COMMITTEE": "Executive committee",
}

LINE_TYPE_LABELS: Dict[str, str] = {
    "APPROVAL_COUNT": "Minimum number, roles and distinctness of approvals",
    "APPROVAL_AMOUNT_COVERAGE": "Each approval must authorize at least the payment amount",
    "ITEMIZED_INVOICE": "Itemized vendor invoice required",
    "EXPENSE_CATEGORY_ELIGIBLE": "Eligible expense categories",
    "PAYMENT_WINDOW_DAYS": "Maximum number of days allowed to pay",
}

FUND_CODES = tuple(FUND_CODE_LABELS)
ACTION_CODES = tuple(ACTION_CODE_LABELS)
EXPENSE_CATEGORY_CODES = tuple(EXPENSE_CATEGORY_LABELS)
OFFICER_ROLE_CODES = tuple(OFFICER_ROLE_LABELS)
ADOPTING_BODIES = tuple(ADOPTING_BODY_LABELS)
LINE_TYPES = tuple(LINE_TYPE_LABELS)
BASIS_VALUES = ("INVOICE_DATE", "ACTIVITY_END_DATE", "LATER_OF_ACTIVITY_END_AND_INVOICE_DATE")
RESCISSION_REASONS = ("DEFECTIVE_ADOPTION", "INCORRECT_TEXT", "INCORRECT_WINDOW")
VOID_REASONS = ("WRONG_CASE_REFERENCE", "WRONG_CASE_INPUTS", "RESOLVED_IN_ERROR")
VERSION_STATUSES = ("DRAFT", "ADOPTED", "SUPERSEDED", "RESCINDED")

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CASE_RE = re.compile(r"^REQ-\d{4}-\d{4}-[A-Z0-9]+$")
_LABEL_RE = re.compile(r"^RULES-\d{4}\.\d{1,2}[A-Z]?$")
_VOTE_RE = re.compile(r"^\d+-\d+-\d+$")

FundCode = Literal["GENERAL", "REGATTA", "EQUIPMENT"]
ActionCode = Literal["VENDOR_PAYMENT", "MEMBER_REIMBURSEMENT", "FUND_TRANSFER"]
ExpenseCategoryCode = Literal[
    "BUOY_RENTAL",
    "SAFETY_BOAT_FUEL",
    "REGATTA_ENTRY_FEE",
    "OFFICIALS_STIPEND",
    "BOAT_MAINTENANCE",
    "DOCK_REPAIR",
    "EQUIPMENT_PURCHASE",
    "COACHING",
    "INSURANCE",
    "TRAVEL",
]
OfficerRoleCode = Literal["COMMODORE", "VICE_COMMODORE", "TREASURER", "SECRETARY"]
LineTypeCode = Literal[
    "APPROVAL_COUNT",
    "APPROVAL_AMOUNT_COVERAGE",
    "ITEMIZED_INVOICE",
    "EXPENSE_CATEGORY_ELIGIBLE",
    "PAYMENT_WINDOW_DAYS",
]
VersionStatus = Literal["DRAFT", "ADOPTED", "SUPERSEDED", "RESCINDED"]
CatalogKind = Literal[
    "FUND_CODE", "ACTION_CODE", "EXPENSE_CATEGORY", "OFFICER_ROLE", "ADOPTING_BODY", "LINE_TYPE"
]
ResolutionState = Literal["ACTIVE", "SUPERSEDED", "STALE", "VOIDED"]
StateReason = Literal[
    "RESOLVED_AGAIN",
    "SUCCESSOR_VERSION_ADOPTED",
    "VERSION_RESCINDED",
    "WRONG_CASE_REFERENCE",
    "WRONG_CASE_INPUTS",
    "RESOLVED_IN_ERROR",
]
RescissionReason = Literal["DEFECTIVE_ADOPTION", "INCORRECT_TEXT", "INCORRECT_WINDOW"]
BasisCode = Literal["INVOICE_DATE", "ACTIVITY_END_DATE", "LATER_OF_ACTIVITY_END_AND_INVOICE_DATE"]


# --------------------------------------------------------------------------------------------
# refusals
# --------------------------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message, "field": field}}


# --------------------------------------------------------------------------------------------
# low level value helpers
# --------------------------------------------------------------------------------------------


def _parse_date(value: object, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refusal(
            "INVALID_DATE",
            f"{field} must be a local America/New_York calendar date written YYYY-MM-DD, got {value!r}.",
            field,
        )
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} is not a real calendar date: {value!r}.", field)
    if parsed.isoformat() != value:
        raise _Refusal(
            "INVALID_DATE", f"{field} must be written exactly as YYYY-MM-DD, got {value!r}.", field
        )
    return parsed


def _usd_to_cents(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "INVALID_AMOUNT", f"{field} must be a USD amount as a JSON number, got {value!r}.", field
        )
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise _Refusal("INVALID_AMOUNT", f"{field} must be a finite USD amount.", field)
    dec = Decimal(str(value))
    if -dec.as_tuple().exponent > 2:  # type: ignore[operator]
        raise _Refusal(
            "INVALID_AMOUNT",
            f"{field} must have at most 2 decimal places, got {value!r}.",
            field,
        )
    return int(dec.scaleb(2))


def _cents_to_usd(cents: int) -> float:
    return float(Decimal(cents).scaleb(-2))


def _require_text(value: object, field: str, code: str, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(code, f"{field} must be a non-blank {what}, got {value!r}.", field)
    return value


def _case_reference(value: object) -> str:
    if not isinstance(value, str) or not _CASE_RE.match(value):
        raise _Refusal(
            "INVALID_CASE_REFERENCE",
            f"case_reference must look like REQ-2026-0718-BUOYS, got {value!r}.",
            "case_reference",
        )
    return value


def _limit_value(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 20:
        raise _Refusal("INVALID_LIMIT", f"limit must be an integer from 1 to 20, got {value!r}.", "limit")
    return value


def _fund_code(value: object) -> str:
    if not isinstance(value, str) or value not in FUND_CODES:
        raise _Refusal(
            "UNKNOWN_FUND_CODE",
            f"{value!r} is not a fund code; use one of {', '.join(FUND_CODES)}.",
            "fund_code",
        )
    return value


def _action_code(value: object) -> str:
    if not isinstance(value, str) or value not in ACTION_CODES:
        raise _Refusal(
            "UNKNOWN_ACTION_CODE",
            f"{value!r} is not an action code; use one of {', '.join(ACTION_CODES)}.",
            "action_code",
        )
    return value


def _expense_category_list(value: object) -> List[str]:
    if isinstance(value, str) or not isinstance(value, list):
        raise _Refusal(
            "INVALID_EXPENSE_CATEGORIES",
            "expense_categories must be a JSON array of 1 to 5 expense-category codes.",
            "expense_categories",
        )
    if not 1 <= len(value) <= 5:
        raise _Refusal(
            "INVALID_EXPENSE_CATEGORIES",
            f"expense_categories must hold 1 to 5 codes, got {len(value)}.",
            "expense_categories",
        )
    out: List[str] = []
    for index, code in enumerate(value):
        if not isinstance(code, str) or code not in EXPENSE_CATEGORY_CODES:
            raise _Refusal(
                "UNKNOWN_EXPENSE_CATEGORY",
                f"{code!r} is not an expense category.",
                f"expense_categories[{index}]",
            )
        if code in out:
            raise _Refusal(
                "DUPLICATE_EXPENSE_CATEGORY",
                f"{code} appears more than once in expense_categories.",
                f"expense_categories[{index}]",
            )
        out.append(code)
    return out


def _window_covers(start: Optional[str], end: Optional[str], iso_day: str) -> bool:
    """True when the half-open local window [start, end or infinity) contains iso_day."""
    if start is None or iso_day < start:
        return False
    if end is not None and iso_day >= end:
        return False
    return True


def _iso_covers(version: "RuleVersion", iso_day: str) -> bool:
    return _window_covers(version.effective_from, version.effective_to, iso_day)


def _nth_sunday(year: int, month: int, n: int) -> datetime:
    first = datetime(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _ny_offset(instant: datetime) -> timedelta:
    """America/New_York offset for a UTC instant (US DST rules, no wall clock read)."""
    naive = instant.astimezone(timezone.utc).replace(tzinfo=None)
    start = _nth_sunday(naive.year, 3, 2).replace(hour=7)  # 02:00 EST
    end = _nth_sunday(naive.year, 11, 1).replace(hour=6)  # 02:00 EDT
    return timedelta(hours=-4) if start <= naive < end else timedelta(hours=-5)


def _offset_text(offset: timedelta) -> str:
    total = int(offset.total_seconds())
    sign = "-" if total < 0 else "+"
    total = abs(total)
    return f"{sign}{total // 3600:02d}:{(total % 3600) // 60:02d}"


# --------------------------------------------------------------------------------------------
# state models
# --------------------------------------------------------------------------------------------


class PolicyCatalogEntry(BaseModel):
    kind: CatalogKind
    code: str
    label: str
    restricted_fund: Optional[bool] = None


class RuleVersion(BaseModel):
    version_label: str
    title: str
    status: VersionStatus = "DRAFT"
    effective_from: Optional[str] = None
    effective_to: Optional[str] = None
    adopted_on: Optional[str] = None
    adopted_by: Optional[Literal["BOARD", "MEMBERSHIP", "EXECUTIVE_COMMITTEE"]] = None
    adoption_vote: Optional[str] = None
    quorum_confirmed: Optional[bool] = None
    minutes_reference: Optional[str] = None
    supersedes_version_label: Optional[str] = None
    retroactive_reason: Optional[str] = None
    drafted_by: str
    attested_by: Optional[str] = None
    rescinded_on: Optional[str] = None
    rescission_reason: Optional[RescissionReason] = None


class RequirementLine(BaseModel):
    line_id: str
    version_label: str
    line_type: LineTypeCode
    scope_fund_code: Optional[FundCode] = None
    restricted_only: bool = False
    scope_action_codes: List[ActionCode] = Field(default_factory=list)
    threshold_usd: Optional[float] = None
    comparison: Literal["GT", "GTE", "NONE"] = "NONE"
    min_approvals: Optional[int] = Field(default=None, ge=1)
    required_roles: Optional[List[OfficerRoleCode]] = None
    distinct_persons: Optional[bool] = None
    allowed_categories: Optional[List[ExpenseCategoryCode]] = None
    max_days: Optional[int] = Field(default=None, ge=1)
    basis: Optional[BasisCode] = None
    text: str


class RuleResolution(BaseModel):
    resolution_reference: str
    case_reference: str
    request_date: str
    fund_code: FundCode
    action_code: ActionCode
    amount_usd: float
    expense_categories: List[ExpenseCategoryCode] = Field(default_factory=list)
    rule_version_label: str
    version_effective_from: str
    version_effective_to: Optional[str] = None
    requirement_lines: Dict[str, RequirementLine] = Field(default_factory=dict)
    state: ResolutionState = "ACTIVE"
    state_reason: Optional[StateReason] = None
    superseded_by_resolution_reference: Optional[str] = None
    resolved_at: str
    attested_by: Optional[str] = None


# --------------------------------------------------------------------------------------------
# opening fixtures
# --------------------------------------------------------------------------------------------


def _seed_catalog() -> Dict[str, PolicyCatalogEntry]:
    entries: Dict[str, PolicyCatalogEntry] = {}
    for code, (label, restricted) in FUND_CODE_LABELS.items():
        entries[f"FUND_CODE:{code}"] = PolicyCatalogEntry(
            kind="FUND_CODE", code=code, label=label, restricted_fund=restricted
        )
    for code, label in ACTION_CODE_LABELS.items():
        entries[f"ACTION_CODE:{code}"] = PolicyCatalogEntry(kind="ACTION_CODE", code=code, label=label)
    for code, label in EXPENSE_CATEGORY_LABELS.items():
        entries[f"EXPENSE_CATEGORY:{code}"] = PolicyCatalogEntry(
            kind="EXPENSE_CATEGORY", code=code, label=label
        )
    for code, label in OFFICER_ROLE_LABELS.items():
        entries[f"OFFICER_ROLE:{code}"] = PolicyCatalogEntry(kind="OFFICER_ROLE", code=code, label=label)
    for code, label in ADOPTING_BODY_LABELS.items():
        entries[f"ADOPTING_BODY:{code}"] = PolicyCatalogEntry(
            kind="ADOPTING_BODY", code=code, label=label
        )
    for code, label in LINE_TYPE_LABELS.items():
        entries[f"LINE_TYPE:{code}"] = PolicyCatalogEntry(kind="LINE_TYPE", code=code, label=label)
    return entries


def _seed_versions() -> Dict[str, RuleVersion]:
    older = RuleVersion(
        version_label="RULES-2024.1",
        title="Art. VII, 7.3 - Expenditures from Restricted Funds",
        status="SUPERSEDED",
        effective_from="2024-03-01",
        effective_to="2025-09-08",
        adopted_on="2024-02-12",
        adopted_by="MEMBERSHIP",
        adoption_vote="31-2-0",
        quorum_confirmed=True,
        minutes_reference="Annual meeting minutes 2024-02-12, item 5",
        supersedes_version_label=None,
        retroactive_reason=None,
        drafted_by="Marta Ellison, Secretary",
        attested_by="Marta Ellison, Secretary",
        rescinded_on=None,
        rescission_reason=None,
    )
    current = RuleVersion(
        version_label="RULES-2025.2",
        title="Art. VII, 7.3 - Expenditures from Restricted Funds",
        status="ADOPTED",
        effective_from="2025-09-08",
        effective_to=None,
        adopted_on="2025-09-08",
        adopted_by="BOARD",
        adoption_vote="7-0-1",
        quorum_confirmed=True,
        minutes_reference="Board minutes 2025-09-08, item 6",
        supersedes_version_label="RULES-2024.1",
        retroactive_reason=None,
        drafted_by="Marta Ellison, Secretary",
        attested_by="Marta Ellison, Secretary",
        rescinded_on=None,
        rescission_reason=None,
    )
    return {v.version_label: v for v in (older, current)}


def _line(**kwargs: object) -> RequirementLine:
    return RequirementLine(**kwargs)


def _seed_lines() -> Dict[str, RequirementLine]:
    lines = [
        _line(
            line_id="RULES-2024.1/L1",
            version_label="RULES-2024.1",
            line_type="APPROVAL_COUNT",
            restricted_only=True,
            scope_action_codes=["VENDOR_PAYMENT", "MEMBER_REIMBURSEMENT"],
            threshold_usd=500.0,
            comparison="GT",
            min_approvals=1,
            required_roles=["TREASURER"],
            distinct_persons=True,
            text="Payments from a restricted fund over USD 500.00 require the Treasurer's approval.",
        ),
        _line(
            line_id="RULES-2024.1/L2",
            version_label="RULES-2024.1",
            line_type="ITEMIZED_INVOICE",
            restricted_only=True,
            scope_action_codes=["VENDOR_PAYMENT"],
            threshold_usd=500.0,
            comparison="GT",
            text="Payments from a restricted fund over USD 500.00 require an itemized vendor invoice.",
        ),
        _line(
            line_id="RULES-2025.2/L1",
            version_label="RULES-2025.2",
            line_type="APPROVAL_COUNT",
            restricted_only=True,
            scope_action_codes=["VENDOR_PAYMENT"],
            threshold_usd=1000.0,
            comparison="GT",
            min_approvals=2,
            required_roles=["COMMODORE", "TREASURER"],
            distinct_persons=True,
            text=(
                "Payments from a restricted fund over USD 1,000.00 require the approval of two "
                "distinct officers, the Commodore and the Treasurer."
            ),
        ),
        _line(
            line_id="RULES-2025.2/L2",
            version_label="RULES-2025.2",
            line_type="APPROVAL_AMOUNT_COVERAGE",
            restricted_only=True,
            scope_action_codes=["VENDOR_PAYMENT"],
            threshold_usd=1000.0,
            comparison="GT",
            text=(
                "Each officer approval for a restricted-fund payment over USD 1,000.00 must "
                "authorize an amount at least equal to the payment amount."
            ),
        ),
        _line(
            line_id="RULES-2025.2/L3",
            version_label="RULES-2025.2",
            line_type="ITEMIZED_INVOICE",
            restricted_only=True,
            scope_action_codes=["VENDOR_PAYMENT"],
            threshold_usd=1000.0,
            comparison="GT",
            text=(
                "Payments from a restricted fund over USD 1,000.00 require an itemized vendor "
                "invoice describing the goods or services paid for."
            ),
        ),
        _line(
            line_id="RULES-2025.2/L4",
            version_label="RULES-2025.2",
            line_type="EXPENSE_CATEGORY_ELIGIBLE",
            restricted_only=True,
            scope_action_codes=["VENDOR_PAYMENT", "MEMBER_REIMBURSEMENT"],
            threshold_usd=1000.0,
            comparison="GT",
            allowed_categories=[
                "BUOY_RENTAL",
                "SAFETY_BOAT_FUEL",
                "REGATTA_ENTRY_FEE",
                "OFFICIALS_STIPEND",
            ],
            text=(
                "Restricted-fund payments over USD 1,000.00 are eligible only for buoy rental, "
                "safety-boat fuel, regatta entry fees and officials' stipends."
            ),
        ),
        _line(
            line_id="RULES-2025.2/L5",
            version_label="RULES-2025.2",
            line_type="PAYMENT_WINDOW_DAYS",
            restricted_only=True,
            scope_action_codes=["VENDOR_PAYMENT"],
            threshold_usd=1000.0,
            comparison="GT",
            max_days=30,
            basis="LATER_OF_ACTIVITY_END_AND_INVOICE_DATE",
            text="Payment must be made within 30 days.",
        ),
        _line(
            line_id="RULES-2025.2/L6",
            version_label="RULES-2025.2",
            line_type="APPROVAL_COUNT",
            scope_fund_code=None,
            restricted_only=False,
            scope_action_codes=["VENDOR_PAYMENT", "MEMBER_REIMBURSEMENT", "FUND_TRANSFER"],
            threshold_usd=None,
            comparison="NONE",
            min_approvals=1,
            required_roles=["TREASURER"],
            distinct_persons=True,
            text="Every disbursement requires at least the Treasurer's approval.",
        ),
        _line(
            line_id="RULES-2025.2/L7",
            version_label="RULES-2025.2",
            line_type="ITEMIZED_INVOICE",
            scope_fund_code=None,
            restricted_only=False,
            scope_action_codes=["VENDOR_PAYMENT", "MEMBER_REIMBURSEMENT", "FUND_TRANSFER"],
            threshold_usd=None,
            comparison="NONE",
            text="Every disbursement must be supported by an itemized invoice or receipt.",
        ),
    ]
    return {line.line_id: line for line in lines}


# --------------------------------------------------------------------------------------------
# authoring policy
# --------------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/versions", "/requirement_lines"],
    "advance": [],
    "protected": [
        "/current_time",
        "/versions/*/version_label",
        "/requirement_lines/*/line_id",
        "/resolutions",
        "/resolution_seq",
        "/policy_catalog",
    ],
    "collections": {
        "/versions": {"key": "version_label"},
        "/requirement_lines": {"key": "line_id"},
        "/resolutions": {
            "key": "resolution_reference",
            "counter": "/resolution_seq",
            "counter_pattern": "RES-\\d{4}-(\\d+)",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance editing of the policy history."""
    versions_after = after.get("versions", {}) or {}
    lines_before = before.get("requirement_lines", {}) or {}
    lines_after = after.get("requirement_lines", {}) or {}

    for key, line in lines_after.items():
        label = line.get("version_label")
        if label not in versions_after:
            raise ValueError(
                f"requirement line {line.get('line_id', key)}: version_label {label!r} has no rule "
                f"version; accepted values are the existing labels {sorted(versions_after)} or add "
                f"the owning version first."
            )
        if line.get("line_id") != key:
            raise ValueError(
                f"requirement_line {key}: line_id must equal its collection key, got "
                f"{line.get('line_id')!r}."
            )

    for label, old in (before.get("versions", {}) or {}).items():
        new = versions_after.get(label)
        if new is None:
            raise ValueError(
                f"rule version {label}: existing editions cannot be deleted; keep the row and "
                f"record a replacement edition through adopt_rule_version or a rescission."
            )
        if old.get("status") == "DRAFT":
            if new.get("status") != "DRAFT":
                raise ValueError(
                    f"rule version {label}: status {old.get('status')} must not become "
                    f"{new.get('status')} through authoring; adoption belongs to adopt_rule_version "
                    f"with its adoption evidence."
                )
            continue
        for field in (
            "title",
            "status",
            "effective_from",
            "effective_to",
            "adopted_on",
            "adopted_by",
            "adoption_vote",
            "quorum_confirmed",
            "minutes_reference",
            "supersedes_version_label",
            "retroactive_reason",
            "attested_by",
            "rescinded_on",
            "rescission_reason",
        ):
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"rule version {label}.{field}: adopted editions are immutable ({old.get(field)!r} "
                    f"cannot become {new.get(field)!r}); adopt a replacement edition instead."
                )
        old_lines = {
            k: v for k, v in lines_before.items() if v.get("version_label") == label
        }
        new_lines = {
            k: v for k, v in lines_after.items() if v.get("version_label") == label
        }
        if old_lines != new_lines:
            raise ValueError(
                f"rule version {label}: requirement lines of a non-draft edition are immutable; "
                f"the recorded line ids are {sorted(old_lines)} and must stay verbatim."
            )

    if (before.get("resolutions", {}) or {}) != (after.get("resolutions", {}) or {}):
        raise ValueError(
            "resolutions: policy answers are written only by resolve_governing_rule and "
            "void_rule_resolution; Seed and Advance may not author them."
        )


# --------------------------------------------------------------------------------------------
# main model
# --------------------------------------------------------------------------------------------


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    resolution_seq: int = Field(default=0, ge=0)
    versions: Dict[str, RuleVersion] = Field(default_factory=_seed_versions)
    requirement_lines: Dict[str, RequirementLine] = Field(default_factory=_seed_lines)
    resolutions: Dict[str, RuleResolution] = Field(default_factory=dict)
    policy_catalog: Dict[str, PolicyCatalogEntry] = Field(default_factory=_seed_catalog)


# --------------------------------------------------------------------------------------------
# serializers
# --------------------------------------------------------------------------------------------


def _line_order(line_id: str) -> Tuple[str, int]:
    head, _, tail = line_id.rpartition("/L")
    try:
        return (head, int(tail))
    except ValueError:
        return (head, 0)


def _line_out(line: RequirementLine) -> dict:
    return {
        "line_id": line.line_id,
        "line_type": line.line_type,
        "scope_fund_code": line.scope_fund_code,
        "restricted_only": line.restricted_only,
        "scope_action_codes": list(line.scope_action_codes),
        "threshold_usd": line.threshold_usd,
        "comparison": line.comparison,
        "min_approvals": line.min_approvals,
        "required_roles": list(line.required_roles) if line.required_roles is not None else None,
        "distinct_persons": line.distinct_persons,
        "max_days": line.max_days,
        "basis": line.basis,
        "allowed_categories": (
            list(line.allowed_categories) if line.allowed_categories is not None else None
        ),
        "text": line.text,
    }


def _version_fields(version: RuleVersion) -> dict:
    return {
        "version_label": version.version_label,
        "title": version.title,
        "status": version.status,
        "effective_from": version.effective_from,
        "effective_to": version.effective_to,
        "adopted_on": version.adopted_on,
        "adopted_by": version.adopted_by,
        "adoption_vote": version.adoption_vote,
        "quorum_confirmed": version.quorum_confirmed,
        "minutes_reference": version.minutes_reference,
        "supersedes_version_label": version.supersedes_version_label,
        "retroactive_reason": version.retroactive_reason,
        "drafted_by": version.drafted_by,
        "attested_by": version.attested_by,
        "rescinded_on": version.rescinded_on,
        "rescission_reason": version.rescission_reason,
    }


def _version_out(version: RuleVersion, lines: List[RequirementLine]) -> dict:
    out = _version_fields(version)
    out["requirement_lines"] = [_line_out(line) for line in lines]
    return out


def _resolution_out(resolution: RuleResolution) -> dict:
    return {
        "resolution_reference": resolution.resolution_reference,
        "case_reference": resolution.case_reference,
        "state": resolution.state,
        "state_reason": resolution.state_reason,
        "superseded_by_resolution_reference": resolution.superseded_by_resolution_reference,
        "request_date": resolution.request_date,
        "fund_code": resolution.fund_code,
        "action_code": resolution.action_code,
        "amount_usd": resolution.amount_usd,
        "expense_categories": list(resolution.expense_categories),
        "rule_version_label": resolution.rule_version_label,
        "version_effective_from": resolution.version_effective_from,
        "version_effective_to": resolution.version_effective_to,
        "resolved_at": resolution.resolved_at,
        "attested_by": resolution.attested_by,
        "requirement_lines": [
            _line_out(resolution.requirement_lines[key])
            for key in sorted(resolution.requirement_lines, key=_line_order)
        ],
    }


def _resolution_summary(resolution: RuleResolution) -> dict:
    return {
        "resolution_reference": resolution.resolution_reference,
        "state": resolution.state,
        "state_reason": resolution.state_reason,
        "superseded_by_resolution_reference": resolution.superseded_by_resolution_reference,
        "request_date": resolution.request_date,
        "fund_code": resolution.fund_code,
        "action_code": resolution.action_code,
        "amount_usd": resolution.amount_usd,
        "expense_categories": list(resolution.expense_categories),
        "rule_version_label": resolution.rule_version_label,
        "line_count": len(resolution.requirement_lines),
        "resolved_at": resolution.resolved_at,
        "attested_by": resolution.attested_by,
    }


# --------------------------------------------------------------------------------------------
# requirement-line authoring
# --------------------------------------------------------------------------------------------


def _build_requirement_lines(label: str, raw_lines: object) -> List[RequirementLine]:
    if not isinstance(raw_lines, list):
        raise _Refusal(
            "INVALID_REQUIREMENT_LINES",
            "requirement_lines must be a JSON array of 1 to 10 line objects.",
            "requirement_lines",
        )
    if not 1 <= len(raw_lines) <= 10:
        raise _Refusal(
            "INVALID_REQUIREMENT_LINES",
            f"requirement_lines must hold 1 to 10 lines, got {len(raw_lines)}.",
            "requirement_lines",
        )
    built: List[RequirementLine] = []
    for index, raw in enumerate(raw_lines):
        base = f"requirement_lines[{index}]"
        if not isinstance(raw, dict):
            raise _Refusal("INVALID_REQUIREMENT_LINES", f"{base} must be an object.", base)
        line_type = raw.get("line_type")
        if not isinstance(line_type, str) or line_type not in LINE_TYPES:
            raise _Refusal(
                "UNKNOWN_LINE_TYPE",
                f"{line_type!r} is not a requirement line type; use one of {', '.join(LINE_TYPES)}.",
                f"{base}.line_type",
            )
        text = _require_text(raw.get("text"), f"{base}.text", "MISSING_LINE_TEXT", "adopted sentence")
        raw_actions = raw.get("scope_action_codes")
        if isinstance(raw_actions, str) or not isinstance(raw_actions, list) or not raw_actions:
            raise _Refusal(
                "INVALID_SCOPE_ACTION_CODES",
                f"{base}.scope_action_codes must be a non-empty array of action codes.",
                f"{base}.scope_action_codes",
            )
        actions: List[str] = []
        for position, action in enumerate(raw_actions):
            if not isinstance(action, str) or action not in ACTION_CODES:
                raise _Refusal(
                    "UNKNOWN_ACTION_CODE",
                    f"{action!r} is not an action code; use one of {', '.join(ACTION_CODES)}.",
                    f"{base}.scope_action_codes[{position}]",
                )
            if action in actions:
                raise _Refusal(
                    "DUPLICATE_ACTION_CODE",
                    f"{action} appears twice in {base}.scope_action_codes.",
                    f"{base}.scope_action_codes[{position}]",
                )
            actions.append(action)
        fund = raw.get("scope_fund_code")
        if fund is not None:
            if not isinstance(fund, str) or fund not in FUND_CODES:
                raise _Refusal(
                    "UNKNOWN_FUND_CODE",
                    f"{fund!r} is not a fund code; use one of {', '.join(FUND_CODES)}.",
                    f"{base}.scope_fund_code",
                )
        restricted = raw.get("restricted_only")
        if restricted is None:
            restricted = False
        if not isinstance(restricted, bool):
            raise _Refusal(
                "INVALID_LINE_SCOPE",
                f"{base}.restricted_only must be true or false.",
                f"{base}.restricted_only",
            )
        if fund is None and not restricted:
            raise _Refusal(
                "INVALID_LINE_SCOPE",
                f"{base} must name a scope_fund_code or set restricted_only true so the line has a fund scope.",
                base,
            )
        threshold = raw.get("threshold_usd")
        comparison = raw.get("comparison")
        threshold_usd: Optional[float] = None
        if threshold is None:
            if comparison is None:
                comparison = "NONE"
            if comparison != "NONE":
                raise _Refusal(
                    "INVALID_COMPARISON",
                    f"{base}.comparison must be NONE when threshold_usd is absent, got {comparison!r}.",
                    f"{base}.comparison",
                )
        else:
            cents = _usd_to_cents(threshold, f"{base}.threshold_usd")
            if cents < 0:
                raise _Refusal(
                    "INVALID_THRESHOLD",
                    f"{base}.threshold_usd must not be negative, got {threshold!r}.",
                    f"{base}.threshold_usd",
                )
            if comparison is None:
                raise _Refusal(
                    "MISSING_COMPARISON",
                    f"{base}.comparison must be GT or GTE when threshold_usd is set.",
                    f"{base}.comparison",
                )
            if comparison not in ("GT", "GTE"):
                raise _Refusal(
                    "INVALID_COMPARISON",
                    f"{base}.comparison must be GT or GTE when threshold_usd is set, got {comparison!r}.",
                    f"{base}.comparison",
                )
            threshold_usd = _cents_to_usd(cents)
        min_approvals: Optional[int] = None
        required_roles: Optional[List[str]] = None
        distinct_persons: Optional[bool] = None
        allowed_categories: Optional[List[str]] = None
        max_days: Optional[int] = None
        basis: Optional[str] = None
        if line_type == "APPROVAL_COUNT":
            value = raw.get("min_approvals")
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise _Refusal(
                    "INVALID_MIN_APPROVALS",
                    f"{base}.min_approvals must be an integer of at least 1, got {value!r}.",
                    f"{base}.min_approvals",
                )
            min_approvals = value
            raw_roles = raw.get("required_roles")
            if isinstance(raw_roles, str) or not isinstance(raw_roles, list) or not raw_roles:
                raise _Refusal(
                    "INVALID_REQUIRED_ROLES",
                    f"{base}.required_roles must be a non-empty array of officer role codes.",
                    f"{base}.required_roles",
                )
            roles: List[str] = []
            for position, role in enumerate(raw_roles):
                if not isinstance(role, str) or role not in OFFICER_ROLE_CODES:
                    raise _Refusal(
                        "UNKNOWN_OFFICER_ROLE",
                        f"{role!r} is not an officer role; use one of {', '.join(OFFICER_ROLE_CODES)}.",
                        f"{base}.required_roles[{position}]",
                    )
                if role in roles:
                    raise _Refusal(
                        "DUPLICATE_OFFICER_ROLE",
                        f"{role} appears twice in {base}.required_roles.",
                        f"{base}.required_roles[{position}]",
                    )
                roles.append(role)
            required_roles = roles
            flag = raw.get("distinct_persons")
            if not isinstance(flag, bool):
                raise _Refusal(
                    "INVALID_DISTINCT_PERSONS",
                    f"{base}.distinct_persons must be true or false for an APPROVAL_COUNT line.",
                    f"{base}.distinct_persons",
                )
            distinct_persons = flag
        elif line_type == "EXPENSE_CATEGORY_ELIGIBLE":
            raw_categories = raw.get("allowed_categories")
            if (
                isinstance(raw_categories, str)
                or not isinstance(raw_categories, list)
                or not raw_categories
            ):
                raise _Refusal(
                    "INVALID_ALLOWED_CATEGORIES",
                    f"{base}.allowed_categories must be a non-empty array of expense-category codes.",
                    f"{base}.allowed_categories",
                )
            categories: List[str] = []
            for position, category in enumerate(raw_categories):
                if not isinstance(category, str) or category not in EXPENSE_CATEGORY_CODES:
                    raise _Refusal(
                        "UNKNOWN_EXPENSE_CATEGORY",
                        f"{category!r} is not an expense category.",
                        f"{base}.allowed_categories[{position}]",
                    )
                if category in categories:
                    raise _Refusal(
                        "DUPLICATE_EXPENSE_CATEGORY",
                        f"{category} appears twice in {base}.allowed_categories.",
                        f"{base}.allowed_categories[{position}]",
                    )
                categories.append(category)
            allowed_categories = categories
        elif line_type == "PAYMENT_WINDOW_DAYS":
            value = raw.get("max_days")
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise _Refusal(
                    "INVALID_MAX_DAYS",
                    f"{base}.max_days must be an integer of at least 1, got {value!r}.",
                    f"{base}.max_days",
                )
            max_days = value
            value = raw.get("basis")
            if not isinstance(value, str) or value not in BASIS_VALUES:
                raise _Refusal(
                    "UNKNOWN_BASIS",
                    f"{value!r} is not a payment-window basis; use one of {', '.join(BASIS_VALUES)}.",
                    f"{base}.basis",
                )
            basis = value
        built.append(
            RequirementLine(
                line_id=f"{label}/L{index + 1}",
                version_label=label,
                line_type=line_type,
                scope_fund_code=fund,
                restricted_only=restricted,
                scope_action_codes=actions,
                threshold_usd=threshold_usd,
                comparison=comparison,
                min_approvals=min_approvals,
                required_roles=required_roles,
                distinct_persons=distinct_persons,
                allowed_categories=allowed_categories,
                max_days=max_days,
                basis=basis,
                text=text,
            )
        )
    return built


# --------------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------------


class ClubBylaws:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------ clock ------------------------------

    def _local_now(self) -> datetime:
        instant = datetime.fromisoformat(str(self.config.current_time).replace("Z", "+00:00"))
        if instant.tzinfo is None:
            instant = instant.replace(tzinfo=timezone.utc)
        instant = instant.astimezone(timezone.utc)
        return instant + _ny_offset(instant)

    def _local_today(self) -> date:
        return self._local_now().date()

    def _local_now_iso(self) -> str:
        instant = datetime.fromisoformat(str(self.config.current_time).replace("Z", "+00:00"))
        if instant.tzinfo is None:
            instant = instant.replace(tzinfo=timezone.utc)
        instant = instant.astimezone(timezone.utc)
        offset = _ny_offset(instant)
        return (instant + offset).strftime("%Y-%m-%dT%H:%M:%S") + _offset_text(offset)

    # ------------------------------ policy helpers ------------------------------

    def _fund_is_restricted(self, fund_code: str) -> bool:
        entry = self.config.policy_catalog.get(f"FUND_CODE:{fund_code}")
        return bool(entry.restricted_fund) if entry is not None else False

    def _lines_for(self, version_label: str) -> List[RequirementLine]:
        return sorted(
            (
                line
                for line in self.config.requirement_lines.values()
                if line.version_label == version_label
            ),
            key=lambda line: _line_order(line.line_id),
        )

    def _version_by_label(self, version_label: object) -> RuleVersion:
        if not isinstance(version_label, str) or version_label not in self.config.versions:
            raise _Refusal(
                "UNKNOWN_VERSION",
                f"No rule version {version_label!r} exists.",
                "version_label",
            )
        return self.config.versions[version_label]

    def _governing_version(self, iso_day: str) -> RuleVersion:
        """The one edition in force on a local date: the ADOPTED edition whose half-open window
        contains the date, or a closed predecessor (SUPERSEDED) whose recorded window still
        contains that earlier period. RESCINDED editions occupy no dates; DRAFT editions govern
        nothing."""
        candidates = sorted(
            (
                version
                for version in self.config.versions.values()
                if version.status in ("ADOPTED", "SUPERSEDED") and _iso_covers(version, iso_day)
            ),
            key=lambda version: (version.effective_from or "", version.version_label),
        )
        if not candidates:
            raise _Refusal(
                "NO_RULE_IN_FORCE",
                f"No adopted rule version is in force on {iso_day}.",
                "request_date",
            )
        adopted = [version for version in candidates if version.status == "ADOPTED"]
        if len(adopted) == 1:
            return adopted[0]
        if len(adopted) > 1:
            labels = ", ".join(version.version_label for version in adopted)
            raise _Refusal(
                "AMBIGUOUS_RULE_WINDOW",
                f"Two adopted rule versions are in force on {iso_day}: {labels}; the secretary must "
                f"correct the effective windows.",
                "request_date",
            )
        return candidates[-1]

    def _line_applies(
        self, line: RequirementLine, fund_code: str, action_code: str, amount_cents: int
    ) -> bool:
        if line.restricted_only:
            if not self._fund_is_restricted(fund_code):
                return False
        elif line.scope_fund_code is not None:
            if line.scope_fund_code != fund_code:
                return False
        if action_code not in line.scope_action_codes:
            return False
        if line.comparison == "NONE" or line.threshold_usd is None:
            return True
        threshold = _usd_to_cents(line.threshold_usd, "threshold_usd")
        return amount_cents > threshold if line.comparison == "GT" else amount_cents >= threshold

    def _next_resolution_reference(self) -> Tuple[str, int]:
        year = self._local_today().year
        seq = int(self.config.resolution_seq)
        while True:
            seq += 1
            reference = f"RES-{year}-{seq:04d}"
            if reference not in self.config.resolutions:
                return reference, seq

    def _stale_on_rescission(
        self, resolutions: Dict[str, RuleResolution], version_label: str
    ) -> List[str]:
        """Every ACTIVE or SUPERSEDED resolution citing the voided edition becomes STALE."""
        stale: List[str] = []
        for reference in sorted(resolutions):
            resolution = resolutions[reference]
            if resolution.rule_version_label != version_label:
                continue
            if resolution.state not in ("ACTIVE", "SUPERSEDED"):
                continue
            updated = resolution.model_copy(deep=True)
            updated.state = "STALE"
            updated.state_reason = "VERSION_RESCINDED"
            resolutions[reference] = updated
            stale.append(reference)
        return stale

    def _stale_on_adoption(
        self,
        resolutions: Dict[str, RuleResolution],
        versions: Dict[str, RuleVersion],
        effective_from: str,
    ) -> List[str]:
        """Stale only citations at or after the successor's boundary whose cited edition (with the
        window it recorded) no longer covers the request date, so a still-correct answer for an
        earlier period stays ACTIVE."""
        stale: List[str] = []
        for reference in sorted(resolutions):
            resolution = resolutions[reference]
            if resolution.state != "ACTIVE":
                continue
            if resolution.request_date < effective_from:
                continue
            cited = versions.get(resolution.rule_version_label)
            still_covers = (
                cited is not None
                and cited.status in ("ADOPTED", "SUPERSEDED")
                and _iso_covers(cited, resolution.request_date)
                and _window_covers(
                    resolution.version_effective_from,
                    resolution.version_effective_to,
                    resolution.request_date,
                )
            )
            if still_covers:
                continue
            updated = resolution.model_copy(deep=True)
            updated.state = "STALE"
            updated.state_reason = "SUCCESSOR_VERSION_ADOPTED"
            resolutions[reference] = updated
            stale.append(reference)
        return stale

    # ------------------------------ vocabulary ------------------------------

    @tool
    def list_policy_codes(
        self,
        kind: Optional[
            Literal[
                "FUND_CODE",
                "ACTION_CODE",
                "EXPENSE_CATEGORY",
                "OFFICER_ROLE",
                "ADOPTING_BODY",
                "LINE_TYPE",
            ]
        ] = None,
    ) -> dict:
        """Return the club's fixed policy vocabulary so callers use exact codes.

        Args:
            kind: Optional catalog to keep: FUND_CODE, ACTION_CODE, EXPENSE_CATEGORY,
                OFFICER_ROLE, ADOPTING_BODY or LINE_TYPE; omit to return every catalog.

        Returns:
            A dict keyed fund_codes, action_codes, expense_categories, officer_roles,
            adopting_bodies and line_types; each entry carries code, label and restricted_fund
            (true only for the purpose-restricted funds REGATTA and EQUIPMENT). Catalogs other
            than the requested kind are empty lists.
        """
        try:
            kinds = ("FUND_CODE", "ACTION_CODE", "EXPENSE_CATEGORY", "OFFICER_ROLE", "ADOPTING_BODY", "LINE_TYPE")
            if kind is not None:
                if not isinstance(kind, str) or kind not in kinds:
                    raise _Refusal(
                        "UNKNOWN_CATALOG_KIND",
                        f"{kind!r} is not a catalog kind; use one of {', '.join(kinds)}.",
                        "kind",
                    )
            wanted = [kind] if kind is not None else list(kinds)

            def entries(catalog_kind: str) -> List[dict]:
                if catalog_kind not in wanted:
                    return []
                rows = [
                    entry
                    for entry in self.config.policy_catalog.values()
                    if entry.kind == catalog_kind
                ]
                rows.sort(key=lambda entry: entry.code)
                return [
                    {
                        "code": entry.code,
                        "label": entry.label,
                        "restricted_fund": entry.restricted_fund,
                    }
                    for entry in rows
                ]

            return {
                "fund_codes": entries("FUND_CODE"),
                "action_codes": entries("ACTION_CODE"),
                "expense_categories": entries("EXPENSE_CATEGORY"),
                "officer_roles": entries("OFFICER_ROLE"),
                "adopting_bodies": entries("ADOPTING_BODY"),
                "line_types": entries("LINE_TYPE"),
            }
        except _Refusal as exc:
            return exc.payload

    # ------------------------------ editions ------------------------------

    @tool
    def get_rule_version(self, version_label: str, as_of_date: Optional[str] = None) -> dict:
        """Read one policy edition by exact label with its verbatim requirement lines.

        Args:
            version_label: Exact edition label such as RULES-2025.2, as pinned on a case or
                listed by list_rule_versions.
            as_of_date: Optional local America/New_York date, YYYY-MM-DD, to test whether the
                edition was in force then; omit to test against the current local date.

        Returns:
            The edition with its adoption evidence, effective window, in_force_as_of flag and
            requirement_lines in line_id order; in_force_as_of is true only for an ADOPTED
            edition whose half-open window contains the tested date.
        """
        try:
            version = self._version_by_label(version_label)
            if as_of_date is None:
                tested = self._local_today().isoformat()
            else:
                tested = _parse_date(as_of_date, "as_of_date").isoformat()
            in_force = version.status == "ADOPTED" and _iso_covers(version, tested)
            out = _version_fields(version)
            out["in_force_as_of"] = in_force
            out["requirement_lines"] = [
                _line_out(line) for line in self._lines_for(version.version_label)
            ]
            return out
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_rule_versions(
        self,
        status: Optional[Literal["DRAFT", "ADOPTED", "SUPERSEDED", "RESCINDED"]] = None,
        effective_on: Optional[str] = None,
        fund_code: Optional[str] = None,
        limit: int = 20,
    ) -> dict:
        """List policy editions scoped by status, effective date or fund coverage.

        Args:
            status: Optional edition status to keep: DRAFT, ADOPTED, SUPERSEDED or RESCINDED.
            effective_on: Optional local date YYYY-MM-DD; keeps editions of any status whose
                half-open window contains that date, including a future-effective edition.
            fund_code: Optional fund code (GENERAL, REGATTA, EQUIPMENT); keeps editions having a
                line scoped to that fund or a restricted-only line for a restricted fund.
            limit: Maximum rows to return, 1-20; defaults to 20.

        Returns:
            An object with items (newest effective window first: version_label, title, status,
            window, adoption facts, supersedes_version_label and line_count) and count. Supply at
            least one filter; an empty result is an empty items array.
        """
        try:
            if status is None and effective_on is None and fund_code is None:
                raise _Refusal(
                    "MISSING_FILTER",
                    "Supply status, effective_on or fund_code to scope the listing.",
                    "status",
                )
            if status is not None and (not isinstance(status, str) or status not in VERSION_STATUSES):
                raise _Refusal(
                    "UNKNOWN_VERSION_STATUS",
                    f"{status!r} is not a version status; use one of {', '.join(VERSION_STATUSES)}.",
                    "status",
                )
            day: Optional[str] = None
            if effective_on is not None:
                day = _parse_date(effective_on, "effective_on").isoformat()
            fund: Optional[str] = None
            if fund_code is not None:
                fund = _fund_code(fund_code)
            capped = _limit_value(limit)

            rows: List[RuleVersion] = []
            for version in self.config.versions.values():
                if status is not None and version.status != status:
                    continue
                if day is not None and not _iso_covers(version, day):
                    continue
                if fund is not None:
                    restricted = self._fund_is_restricted(fund)
                    matched = False
                    for line in self._lines_for(version.version_label):
                        if line.scope_fund_code == fund:
                            matched = True
                            break
                        if line.restricted_only and restricted:
                            matched = True
                            break
                    if not matched:
                        continue
                rows.append(version)
            rows.sort(key=lambda version: (version.effective_from or "", version.version_label), reverse=True)
            items = [
                {
                    "version_label": version.version_label,
                    "title": version.title,
                    "status": version.status,
                    "effective_from": version.effective_from,
                    "effective_to": version.effective_to,
                    "adopted_on": version.adopted_on,
                    "adopted_by": version.adopted_by,
                    "supersedes_version_label": version.supersedes_version_label,
                    "line_count": len(self._lines_for(version.version_label)),
                }
                for version in rows[:capped]
            ]
            return {"items": items, "count": len(items)}
        except _Refusal as exc:
            return exc.payload

    # ------------------------------ drafting ------------------------------

    @tool
    def create_rule_draft(
        self,
        version_label: str,
        title: str,
        requirement_lines: List[
            Dict[str, Union[str, int, float, bool, List[str], None]]
        ],
        drafted_by: str,
    ) -> dict:
        """Record a new DRAFT policy edition with its requirement lines.

        A draft is invisible to case resolution and to peer lookups until adopt_rule_version
        publishes it. Line ids are assigned as <version_label>/L1..Ln in array order.

        Args:
            version_label: New edition label such as RULES-2026.3, format RULES-<year>.<n>[A-Z];
                must not already exist.
            title: Article and section caption of the edition, non-blank.
            requirement_lines: 1 to 10 line objects; each needs line_type, non-blank text and
                scope_action_codes, a scope of either scope_fund_code or restricted_only true,
                optional threshold_usd with comparison GT|GTE (NONE when absent), and the fields
                its type uses: APPROVAL_COUNT needs min_approvals, required_roles and
                distinct_persons; EXPENSE_CATEGORY_ELIGIBLE needs allowed_categories;
                PAYMENT_WINDOW_DAYS needs max_days and basis.
            drafted_by: Free-text claim of the officer writing the text.

        Returns:
            The created edition with status DRAFT, null adoption evidence and window, and its
            requirement_lines; use update_rule_draft to revise it or adopt_rule_version to publish.
        """
        try:
            label = version_label
            if not isinstance(label, str) or not _LABEL_RE.match(label):
                raise _Refusal(
                    "INVALID_VERSION_LABEL",
                    f"version_label must look like RULES-2026.3, got {version_label!r}.",
                    "version_label",
                )
            if label in self.config.versions:
                raise _Refusal(
                    "DUPLICATE_VERSION_LABEL",
                    f"Rule version {label} already exists with status "
                    f"{self.config.versions[label].status}; choose a new edition label.",
                    "version_label",
                )
            clean_title = _require_text(title, "title", "MISSING_TITLE", "article caption")
            author = _require_text(drafted_by, "drafted_by", "MISSING_DRAFTED_BY", "drafted_by claim")
            lines = _build_requirement_lines(label, requirement_lines)
            version = RuleVersion(
                version_label=label,
                title=clean_title,
                status="DRAFT",
                drafted_by=author,
            )
            new_lines = dict(self.config.requirement_lines)
            for line in lines:
                new_lines[line.line_id] = line
            new_versions = dict(self.config.versions)
            new_versions[label] = version
            payload = _version_out(version, lines)
            self.config.versions = new_versions
            self.config.requirement_lines = new_lines
            return payload
        except _Refusal as exc:
            return exc.payload

    @tool
    def update_rule_draft(
        self,
        version_label: str,
        requirement_lines: List[
            Dict[str, Union[str, int, float, bool, List[str], None]]
        ],
        drafted_by: str,
        title: Optional[str] = None,
    ) -> dict:
        """Replace the requirement lines of a DRAFT edition before it is adopted.

        Adopted editions are immutable and refused as DRAFT_ONLY; correct one by adopting a
        successor edition instead.

        Args:
            version_label: Label of the existing DRAFT edition to revise.
            requirement_lines: Complete replacement line set, 1 to 10 objects with the same nested
                keys and validation as create_rule_draft; old lines are not carried over.
            drafted_by: Free-text claim of the officer making this revision.
            title: Optional replacement caption; omit to keep the current title.

        Returns:
            The revised edition with its new requirement_lines renumbered L1..Ln; adoption evidence
            and the effective window stay null until adopt_rule_version is called.
        """
        try:
            version = self._version_by_label(version_label)
            if version.status != "DRAFT":
                raise _Refusal(
                    "DRAFT_ONLY",
                    f"{version.version_label} is {version.status}; adopt a successor edition instead "
                    f"of editing it.",
                    "version_label",
                )
            author = _require_text(drafted_by, "drafted_by", "MISSING_DRAFTED_BY", "drafted_by claim")
            new_title = version.title
            if title is not None:
                new_title = _require_text(title, "title", "MISSING_TITLE", "article caption")
            lines = _build_requirement_lines(version.version_label, requirement_lines)
            updated = version.model_copy(deep=True)
            updated.title = new_title
            updated.drafted_by = author
            new_lines = {
                key: line
                for key, line in self.config.requirement_lines.items()
                if line.version_label != version.version_label
            }
            for line in lines:
                new_lines[line.line_id] = line
            new_versions = dict(self.config.versions)
            new_versions[version.version_label] = updated
            payload = _version_out(updated, lines)
            self.config.versions = new_versions
            self.config.requirement_lines = new_lines
            return payload
        except _Refusal as exc:
            return exc.payload

    # ------------------------------ adoption and rescission ------------------------------

    @tool
    def adopt_rule_version(
        self,
        version_label: str,
        effective_from: str,
        adopted_on: str,
        adopted_by: Literal["BOARD", "MEMBERSHIP", "EXECUTIVE_COMMITTEE"],
        adoption_vote: str,
        quorum_confirmed: bool,
        minutes_reference: str,
        attested_by: str,
        effective_to: Optional[str] = None,
        correction_reason: Optional[str] = None,
    ) -> dict:
        """Publish a DRAFT edition as the policy that governs from a local effective date.

        Adoption records the vote evidence, makes the edition resolvable and, when the only
        overlap is the single open-ended adopted predecessor, closes that predecessor at
        effective_from and marks it SUPERSEDED; the closed predecessor stays citable for request
        dates inside its recorded window. Only ACTIVE resolutions whose request_date is at or after
        effective_from and whose cited edition no longer covers that date become STALE.

        Args:
            version_label: Label of the DRAFT edition to adopt.
            effective_from: Local date YYYY-MM-DD the edition starts to govern, inclusive.
            adopted_on: Local date of the adopting vote, not after the current local date.
            adopted_by: Admitting body: BOARD, MEMBERSHIP or EXECUTIVE_COMMITTEE.
            adoption_vote: Vote tally as digits-hyphen-digits, e.g. 7-0-1.
            quorum_confirmed: Whether quorum was present; must be true.
            minutes_reference: Where the adoption is minuted, non-blank.
            attested_by: Free-text attestation of the officer recording the adoption.
            effective_to: Optional exclusive local end date; omit for an open-ended edition.
            correction_reason: Required only when effective_from precedes adopted_on; stored as
                the edition's retroactive_reason.

        Returns:
            The adopted edition with its lines, closed_predecessor (label, effective_to, status or
            null) and stale_resolution_references for references the new window invalidated.
        """
        try:
            version = self._version_by_label(version_label)
            if version.status != "DRAFT":
                raise _Refusal(
                    "NOT_DRAFT",
                    f"{version.version_label} is {version.status}; only a DRAFT edition can be adopted.",
                    "version_label",
                )
            ef_day = _parse_date(effective_from, "effective_from")
            et_day = _parse_date(effective_to, "effective_to") if effective_to is not None else None
            ef_iso = ef_day.isoformat()
            et_iso = et_day.isoformat() if et_day is not None else None
            if et_day is not None and et_day <= ef_day:
                raise _Refusal(
                    "INVALID_WINDOW",
                    f"effective_to {et_iso} must be later than effective_from {ef_iso}.",
                    "effective_to",
                )
            vote_day = _parse_date(adopted_on, "adopted_on")
            today = self._local_today()
            if vote_day > today:
                raise _Refusal(
                    "ADOPTION_DATE_IN_FUTURE",
                    f"adopted_on {vote_day.isoformat()} is after the current local date "
                    f"{today.isoformat()}.",
                    "adopted_on",
                )
            if not isinstance(adopted_by, str) or adopted_by not in ADOPTING_BODIES:
                raise _Refusal(
                    "UNKNOWN_ADOPTING_BODY",
                    f"{adopted_by!r} is not an admitting body; use one of "
                    f"{', '.join(ADOPTING_BODIES)}.",
                    "adopted_by",
                )
            if not isinstance(adoption_vote, str) or not _VOTE_RE.match(adoption_vote):
                raise _Refusal(
                    "INVALID_ADOPTION_VOTE",
                    f"adoption_vote must be a tally such as 7-0-1, got {adoption_vote!r}.",
                    "adoption_vote",
                )
            if quorum_confirmed is not True:
                raise _Refusal(
                    "QUORUM_NOT_CONFIRMED",
                    "quorum_confirmed must be true; an edition adopted without quorum cannot be "
                    "published.",
                    "quorum_confirmed",
                )
            minutes = _require_text(
                minutes_reference, "minutes_reference", "MISSING_MINUTES_REFERENCE", "minutes reference"
            )
            attestation = _require_text(
                attested_by, "attested_by", "MISSING_ATTESTATION", "attesting officer claim"
            )
            retroactive: Optional[str] = None
            if ef_day < vote_day:
                if not isinstance(correction_reason, str) or not correction_reason.strip():
                    raise _Refusal(
                        "RETROACTIVE_REASON_REQUIRED",
                        f"effective_from {ef_iso} precedes adopted_on {vote_day.isoformat()}; supply "
                        f"correction_reason to adopt retroactively.",
                        "effective_from",
                    )
                retroactive = correction_reason
            lines = self._lines_for(version.version_label)
            if not lines:
                raise _Refusal(
                    "EMPTY_DRAFT",
                    f"{version.version_label} has no requirement lines; add them with "
                    f"update_rule_draft before adopting.",
                    "version_label",
                )

            def overlaps(other: RuleVersion) -> bool:
                if other.effective_from is None:
                    return False
                if other.version_label == version.version_label:
                    return False
                other_end = other.effective_to or "9999-12-31"
                new_end = et_iso or "9999-12-31"
                return ef_iso < other_end and other.effective_from < new_end

            candidates = sorted(
                (
                    other
                    for other in self.config.versions.values()
                    if other.status in ("ADOPTED", "SUPERSEDED") and overlaps(other)
                ),
                key=lambda other: other.version_label,
            )
            predecessor: Optional[RuleVersion] = None
            if candidates:
                closable = (
                    len(candidates) == 1
                    and et_iso is None
                    and candidates[0].status == "ADOPTED"
                    and candidates[0].effective_to is None
                    and candidates[0].effective_from is not None
                    and candidates[0].effective_from < ef_iso
                )
                if closable:
                    predecessor = candidates[0]
                else:
                    blocker = candidates[0]
                    raise _Refusal(
                        "WINDOW_OVERLAP",
                        f"{ef_iso} overlaps the {blocker.status} window of "
                        f"{blocker.version_label} ({blocker.effective_from} to "
                        f"{blocker.effective_to or 'open-ended'}); rescind that edition or choose "
                        f"dates outside its window.",
                        "effective_from",
                    )

            new_versions = dict(self.config.versions)
            closed: Optional[dict] = None
            if predecessor is not None:
                closed_version = predecessor.model_copy(deep=True)
                closed_version.status = "SUPERSEDED"
                closed_version.effective_to = ef_iso
                new_versions[closed_version.version_label] = closed_version
                closed = {
                    "version_label": closed_version.version_label,
                    "effective_to": closed_version.effective_to,
                    "status": closed_version.status,
                }
            adopted = version.model_copy(deep=True)
            adopted.status = "ADOPTED"
            adopted.effective_from = ef_iso
            adopted.effective_to = et_iso
            adopted.adopted_on = vote_day.isoformat()
            adopted.adopted_by = adopted_by
            adopted.adoption_vote = adoption_vote
            adopted.quorum_confirmed = True
            adopted.minutes_reference = minutes
            adopted.supersedes_version_label = (
                predecessor.version_label if predecessor is not None else None
            )
            adopted.retroactive_reason = retroactive
            adopted.attested_by = attestation
            new_versions[adopted.version_label] = adopted
            new_resolutions = dict(self.config.resolutions)
            stale = self._stale_on_adoption(new_resolutions, new_versions, ef_iso)
            payload = _version_out(adopted, lines)
            payload["closed_predecessor"] = closed
            payload["stale_resolution_references"] = stale
            self.config.versions = new_versions
            self.config.resolutions = new_resolutions
            return payload
        except _Refusal as exc:
            return exc.payload

    @tool
    def rescind_rule_version(
        self,
        version_label: str,
        rescinded_on: str,
        reason: Literal["DEFECTIVE_ADOPTION", "INCORRECT_TEXT", "INCORRECT_WINDOW"],
        attested_by: str,
    ) -> dict:
        """Void a defective adopted or superseded edition so its dates can host a replacement.

        The recorded window stays readable for history but stops occupying the policy timeline,
        and every resolution citing the edition becomes STALE with reason VERSION_RESCINDED.

        Args:
            version_label: Label of the ADOPTED or SUPERSEDED edition to void.
            rescinded_on: Local date YYYY-MM-DD of the rescission, not in the future and not before
                the edition's effective_from.
            reason: DEFECTIVE_ADOPTION, INCORRECT_TEXT or INCORRECT_WINDOW.
            attested_by: Free-text attestation of the officer recording the rescission.

        Returns:
            The rescinded edition with status RESCINDED, rescinded_on, rescission_reason,
            attested_by, its lines and stale_resolution_references for references it invalidated.
        """
        try:
            version = self._version_by_label(version_label)
            if version.status not in ("ADOPTED", "SUPERSEDED"):
                raise _Refusal(
                    "NOT_RESCINDABLE",
                    f"{version.version_label} is {version.status}; only an ADOPTED or SUPERSEDED "
                    f"edition can be rescinded.",
                    "version_label",
                )
            day = _parse_date(rescinded_on, "rescinded_on")
            today = self._local_today()
            if day > today:
                raise _Refusal(
                    "FUTURE_RESCISSION_DATE",
                    f"rescinded_on {day.isoformat()} is after the current local date "
                    f"{today.isoformat()}.",
                    "rescinded_on",
                )
            if version.effective_from is not None and day.isoformat() < version.effective_from:
                raise _Refusal(
                    "RESCISSION_BEFORE_EFFECTIVE_FROM",
                    f"rescinded_on {day.isoformat()} precedes the edition's effective_from "
                    f"{version.effective_from}.",
                    "rescinded_on",
                )
            if not isinstance(reason, str) or reason not in RESCISSION_REASONS:
                raise _Refusal(
                    "UNKNOWN_RESCISSION_REASON",
                    f"{reason!r} is not a rescission reason; use one of "
                    f"{', '.join(RESCISSION_REASONS)}.",
                    "reason",
                )
            attestation = _require_text(
                attested_by, "attested_by", "MISSING_ATTESTATION", "attesting officer claim"
            )
            updated = version.model_copy(deep=True)
            updated.status = "RESCINDED"
            updated.rescinded_on = day.isoformat()
            updated.rescission_reason = reason
            updated.attested_by = attestation
            new_versions = dict(self.config.versions)
            new_versions[updated.version_label] = updated
            new_resolutions = dict(self.config.resolutions)
            stale = self._stale_on_rescission(new_resolutions, updated.version_label)
            payload = _version_out(updated, self._lines_for(updated.version_label))
            payload["stale_resolution_references"] = stale
            self.config.versions = new_versions
            self.config.resolutions = new_resolutions
            return payload
        except _Refusal as exc:
            return exc.payload

    # ------------------------------ case resolutions ------------------------------

    def _resolution_by_reference(self, reference: object) -> RuleResolution:
        if not isinstance(reference, str) or reference not in self.config.resolutions:
            raise _Refusal(
                "UNKNOWN_RESOLUTION",
                f"No resolution {reference!r} exists.",
                "resolution_reference",
            )
        return self.config.resolutions[reference]

    @tool
    def resolve_governing_rule(
        self,
        case_reference: str,
        request_date: str,
        fund_code: str,
        action_code: str,
        amount_usd: float,
        expense_categories: List[str],
    ) -> dict:
        """Resolve the single governing rule edition and its verbatim lines for one case.

        The edition is chosen by the caller's request_date, not by today's date: the adopted
        edition whose half-open local window contains that date, or the closed predecessor whose
        recorded window still covers that earlier period. Requirement lines are filtered by fund
        scope, action code and amount threshold (GT in integer cents).
        This returns policy requirements only, never a compliance verdict, and holds no expiry.

        Args:
            case_reference: TreasuryDesk business key such as REQ-2026-0718-BUOYS; a caller claim,
                not verified here.
            request_date: Local America/New_York date the case was recorded, YYYY-MM-DD, not later
                than the current local date.
            fund_code: Fund the case spends from: GENERAL, REGATTA or EQUIPMENT.
            action_code: Action the case asks for: VENDOR_PAYMENT, MEMBER_REIMBURSEMENT or
                FUND_TRANSFER.
            amount_usd: USD amount of the case, greater than 0 with at most 2 decimals.
            expense_categories: One to five distinct expense-category codes, e.g. BUOY_RENTAL and
                SAFETY_BOAT_FUEL.

        Returns:
            The appended or replayed resolution: resolution_reference and rule_version_label to pin
            on the case, version window, resolved_at, and requirement_lines quoted verbatim. Any
            earlier ACTIVE resolution for the case becomes SUPERSEDED.
        """
        try:
            case = _case_reference(case_reference)
            day = _parse_date(request_date, "request_date")
            today = self._local_today()
            if day > today:
                raise _Refusal(
                    "FUTURE_REQUEST_DATE",
                    f"request_date {day.isoformat()} is after the current local date "
                    f"{today.isoformat()}; ClubBylaws resolves dates that have already occurred.",
                    "request_date",
                )
            fund = _fund_code(fund_code)
            action = _action_code(action_code)
            cents = _usd_to_cents(amount_usd, "amount_usd")
            if cents <= 0:
                raise _Refusal(
                    "INVALID_AMOUNT",
                    f"amount_usd must be greater than 0, got {amount_usd!r}.",
                    "amount_usd",
                )
            categories = _expense_category_list(expense_categories)
            version = self._governing_version(day.isoformat())
            matched = sorted(
                (
                    line
                    for line in self._lines_for(version.version_label)
                    if self._line_applies(line, fund, action, cents)
                ),
                key=lambda line: _line_order(line.line_id),
            )
            if not matched:
                raise _Refusal(
                    "NO_COVERING_LINE",
                    f"{version.version_label} has no requirement line covering {action} for the "
                    f"{fund} fund at USD {_cents_to_usd(cents):.2f}; the edition does not govern "
                    f"that request.",
                    "action_code",
                )
            for existing in self.config.resolutions.values():
                if existing.state != "ACTIVE" or existing.case_reference != case:
                    continue
                if (
                    existing.request_date == day.isoformat()
                    and existing.fund_code == fund
                    and existing.action_code == action
                    and _usd_to_cents(existing.amount_usd, "amount_usd") == cents
                    and sorted(existing.expense_categories) == sorted(categories)
                    and existing.rule_version_label == version.version_label
                ):
                    return _resolution_out(existing)
            reference, sequence = self._next_resolution_reference()
            resolved_at = self._local_now_iso()
            resolution = RuleResolution(
                resolution_reference=reference,
                case_reference=case,
                request_date=day.isoformat(),
                fund_code=fund,
                action_code=action,
                amount_usd=_cents_to_usd(cents),
                expense_categories=categories,
                rule_version_label=version.version_label,
                version_effective_from=version.effective_from or "",
                version_effective_to=version.effective_to,
                requirement_lines={
                    line.line_id: line.model_copy(deep=True) for line in matched
                },
                state="ACTIVE",
                state_reason=None,
                superseded_by_resolution_reference=None,
                resolved_at=resolved_at,
            )
            new_resolutions = dict(self.config.resolutions)
            for key, other in list(new_resolutions.items()):
                if other.case_reference == case and other.state == "ACTIVE":
                    superseded = other.model_copy(deep=True)
                    superseded.state = "SUPERSEDED"
                    superseded.state_reason = "RESOLVED_AGAIN"
                    superseded.superseded_by_resolution_reference = reference
                    new_resolutions[key] = superseded
            new_resolutions[reference] = resolution
            payload = _resolution_out(resolution)
            self.config.resolutions = new_resolutions
            self.config.resolution_seq = sequence
            return payload
        except _Refusal as exc:
            return exc.payload

    @tool
    def get_rule_resolution(self, resolution_reference: str) -> dict:
        """Re-read one recorded policy answer by its reference without recomputing it.

        Args:
            resolution_reference: Reference such as RES-2026-0001 returned by
                resolve_governing_rule and pinned on the TreasuryDesk case.

        Returns:
            The resolution as recorded: reference, case_reference, state (ACTIVE, SUPERSEDED,
            STALE or VOIDED), state_reason, superseded_by_resolution_reference, the input facts,
            the cited rule_version_label with its window, resolved_at, attested_by (the void
            attestation once recorded) and the requirement_lines snapshot.
        """
        try:
            return _resolution_out(self._resolution_by_reference(resolution_reference))
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_case_resolutions(self, case_reference: str, limit: int = 20) -> dict:
        """List the policy answers recorded for one case, newest resolved_at first.

        Args:
            case_reference: TreasuryDesk business key such as REQ-2026-0718-BUOYS.
            limit: Maximum rows to return, 1-20; defaults to 20.

        Returns:
            An object with case_reference, items (resolution_reference, state, state_reason,
            superseded_by_resolution_reference, the input facts, rule_version_label, line_count,
            resolved_at and attested_by) and count. An unknown case returns an empty items array.
        """
        try:
            case = _case_reference(case_reference)
            capped = _limit_value(limit)
            rows = [
                resolution
                for resolution in self.config.resolutions.values()
                if resolution.case_reference == case
            ]
            rows.sort(
                key=lambda resolution: (resolution.resolved_at, resolution.resolution_reference),
                reverse=True,
            )
            items = [_resolution_summary(resolution) for resolution in rows[:capped]]
            return {"case_reference": case, "items": items, "count": len(items)}
        except _Refusal as exc:
            return exc.payload

    @tool
    def void_rule_resolution(
        self,
        resolution_reference: str,
        reason: Literal["WRONG_CASE_REFERENCE", "WRONG_CASE_INPUTS", "RESOLVED_IN_ERROR"],
        attested_by: str,
    ) -> dict:
        """Retire a mis-keyed or erroneous policy answer without erasing what it recorded.

        The resolution becomes VOIDED with the stated reason and stops being citable; if it was
        ACTIVE the case is left with no ACTIVE resolution until resolve_governing_rule is called
        again with corrected inputs. No rule version or requirement line is touched.

        Args:
            resolution_reference: Reference of the resolution to void, e.g. RES-2026-0001.
            reason: WRONG_CASE_REFERENCE, WRONG_CASE_INPUTS or RESOLVED_IN_ERROR.
            attested_by: Free-text attestation of the officer recording the void.

        Returns:
            The voided resolution with state VOIDED, its state_reason, the attested_by you
            recorded, the version and amount it originally recorded and its requirement_lines
            snapshot.
        """
        try:
            resolution = self._resolution_by_reference(resolution_reference)
            if resolution.state == "VOIDED":
                raise _Refusal(
                    "ALREADY_VOIDED",
                    f"{resolution.resolution_reference} is already VOIDED.",
                    "resolution_reference",
                )
            if not isinstance(reason, str) or reason not in VOID_REASONS:
                raise _Refusal(
                    "UNKNOWN_VOID_REASON",
                    f"{reason!r} is not a void reason; use one of {', '.join(VOID_REASONS)}.",
                    "reason",
                )
            attestation = _require_text(
                attested_by, "attested_by", "MISSING_ATTESTATION", "attesting officer claim"
            )
            updated = resolution.model_copy(deep=True)
            updated.state = "VOIDED"
            updated.state_reason = reason
            updated.attested_by = attestation
            new_resolutions = dict(self.config.resolutions)
            new_resolutions[updated.resolution_reference] = updated
            payload = _resolution_out(updated)
            self.config.resolutions = new_resolutions
            return payload
        except _Refusal as exc:
            return exc.payload


DATABASE_SCHEMA = [PolicyCatalogEntry, RuleVersion, RequirementLine, RuleResolution, MainModel]

TOOL_CLASS = ClubBylaws
