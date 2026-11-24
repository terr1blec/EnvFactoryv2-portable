"""ExpenseReview: MapleAdvisory employee expense auditing console.

The expense auditor's console for MapleAdvisory's employee expense reports. It applies
local policy, approves or returns submissions, splits every report into client-billable,
reimbursable and personal money, prepares versioned billable-expense charges and
reimbursement batches, and exports them to ClientBilling and AccountsPayable.
"""

import math
from datetime import date, datetime, timedelta, timezone, tzinfo
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# America/New_York (every calendar date, cutoff and pay date uses this zone)
# --------------------------------------------------------------------------------------
try:  # pragma: no cover - zoneinfo is the normal path
    from zoneinfo import ZoneInfo

    _NY: tzinfo = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - fallback US Eastern DST rules

    def _nth_sunday(year: int, month: int, n: int) -> date:
        first = date(year, month, 1)
        offset = (6 - first.weekday()) % 7
        return first + timedelta(days=offset + 7 * (n - 1))

    class _Eastern(tzinfo):
        def _is_dst(self, dt: Optional[datetime]) -> bool:
            if dt is None:
                return False
            naive = dt.replace(tzinfo=None)
            start = datetime(dt.year, 3, _nth_sunday(dt.year, 3, 2).day, 2)
            end = datetime(dt.year, 11, _nth_sunday(dt.year, 11, 1).day, 2)
            return start <= naive < end

        def utcoffset(self, dt):  # noqa: D102
            return timedelta(hours=-4) if self._is_dst(dt) else timedelta(hours=-5)

        def dst(self, dt):  # noqa: D102
            return timedelta(hours=1) if self._is_dst(dt) else timedelta(0)

        def tzname(self, dt):  # noqa: D102
            return "EDT" if self._is_dst(dt) else "EST"

    _NY = _Eastern()

# --------------------------------------------------------------------------------------
# small deterministic helpers
# --------------------------------------------------------------------------------------
_CENT = Decimal("0.01")
_UNSET = "__UNSET__"
_INSTITUTION_ID = "MADV-001"
_CATEGORIES = ("TRAVEL", "MEALS", "LODGING", "SUPPLIES", "OTHER")
_PAYMENT_METHODS = ("ACH", "CHECK")
_REPORT_STATUSES = ("IN_REVIEW", "RETURNED", "APPROVED")
_WIRE_STATUSES = ("APPROVED", "VOID")


class _Refusal(Exception):
    """A controlled refusal carrying the console's native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None, errors: Optional[List[dict]] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.errors = errors

    def to_dict(self) -> dict:
        body: Dict[str, object] = {"code": self.code, "message": self.message}
        if self.field is not None:
            body["field"] = self.field
        if self.errors is not None:
            body["errors"] = self.errors
        return {"error": body}


def _dec(value) -> Decimal:
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _q(value: Decimal) -> float:
    return float(value.quantize(_CENT, rounding=ROUND_HALF_UP))


def _money_sum(values) -> float:
    total = Decimal("0.00")
    for value in values:
        total += _dec(value)
    return _q(total)


def _parse_money(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_AMOUNT", f"{field} must be a JSON number in USD; received {value!r}", field)
    as_float = float(value)
    if not math.isfinite(as_float):
        raise _Refusal("INVALID_AMOUNT", f"{field} must be a finite number; received {value!r}", field)
    amount = _dec(as_float)
    if amount != amount.quantize(_CENT):
        raise _Refusal("INVALID_AMOUNT", f"{field} must have at most two decimal places; received {value!r}", field)
    if amount <= 0:
        raise _Refusal("INVALID_AMOUNT", f"{field} must be greater than 0.00; received {value!r}", field)
    return float(amount)


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("INVALID_DATE", f"{field} must be a YYYY-MM-DD calendar date string; received {value!r}", field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} must be a valid calendar date in YYYY-MM-DD form; received {value!r}", field)


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must be a timezone-aware ISO 8601 timestamp string; received {value!r}", field)
    text = value
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 instant such as 2026-10-01T13:00:00Z; received {value!r}", field)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must include a timezone offset (Z or +hh:mm); received {value!r}", field)
    return parsed


def _second_friday(year: int, month: int) -> date:
    first = date(year, month, 1)
    offset = (4 - first.weekday()) % 7  # Friday == 4
    return first + timedelta(days=offset + 7)


def _pay_date(current_time: str) -> str:
    now_local = _parse_instant(current_time, "current_time").astimezone(_NY)
    pay = _second_friday(now_local.year, now_local.month)
    if pay < now_local.date():
        year = now_local.year + (1 if now_local.month == 12 else 0)
        month = 1 if now_local.month == 12 else now_local.month + 1
        pay = _second_friday(year, month)
    return pay.isoformat()


def _normalize_line_id(value, field: str) -> str:
    if isinstance(value, bool):
        raise _Refusal("INVALID_LINE_ID", f"{field} must be a two-digit string such as '01'; received {value!r}", field)
    if isinstance(value, int):
        text = str(value)
    elif isinstance(value, str):
        text = value
    else:
        raise _Refusal("INVALID_LINE_ID", f"{field} must be a two-digit string such as '01'; received {value!r}", field)
    if not text.isdigit() or len(text) > 2 or len(text) < 1:
        raise _Refusal("INVALID_LINE_ID", f"{field} must be a two-digit string such as '01'; received {value!r}", field)
    return text.zfill(2)


def _as_int(value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_PARAMETER", f"{field} must be an integer; received {value!r}", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_PARAMETER", f"{field} must be at least {minimum}; received {value}", field)
    if maximum is not None and value > maximum:
        raise _Refusal("INVALID_PARAMETER", f"{field} must be at most {maximum}; received {value}", field)
    return value


def _line_key(report_id: str, line_id: str) -> str:
    return f"{report_id}-{line_id}"


def _charge_key(charge_id: str, version: int) -> str:
    return f"{charge_id}#{version}"


def _batch_key(batch_id: str, version: int) -> str:
    return f"{batch_id}#{version}"


def _report_base(report_id: str) -> str:
    return report_id[3:] if report_id.startswith("ER-") else report_id


def _bex_id(report_id: str, line_id: str) -> str:
    return f"BEX-{_report_base(report_id)}-{line_id}"


def _rb_id(report_id: str) -> str:
    return f"RB-{_report_base(report_id)}"


def _exception(code: str, message: str, line_id: Optional[str] = None, field: Optional[str] = None) -> dict:
    return {"code": code, "message": message, "blocking": True, "line_id": line_id, "field": field}


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------
class Employee(BaseModel):
    employee_id: str = Field(description="Exact reference key, e.g. EMP-0142.")
    name: str = Field(description="Employee display name.")
    reimbursement_method: Literal["ACH", "CHECK"] = Field(
        description="Default reimbursement method copied to a new report payment_method.",
    )


class Client(BaseModel):
    client_id: str = Field(description="Exact reference key, e.g. C-0142.")
    name: str = Field(description="Client display name.")


class Engagement(BaseModel):
    engagement_id: str = Field(description="Exact reference key, e.g. ENG-2026-0142.")
    client_id: str = Field(description="Owning client ID; must match the client on a billable line.")
    name: str = Field(description="Engagement display name.")


class ExpenseReport(BaseModel):
    report_id: str = Field(description="Business key ER-YYYY-NNNN.")
    employee_id: str = Field(description="Employee reference row; report owner and reimbursement payee.")
    client_id: Optional[str] = Field(default=None, description="Optional default client for billable lines.")
    engagement_id: Optional[str] = Field(default=None, description="Optional default engagement for billable lines.")
    currency: Literal["USD"] = Field(default="USD", description="Always USD for this console.")
    submitted_at: str = Field(description="Timezone-aware ISO 8601 instant of first submission.")
    status: Literal["IN_REVIEW", "RETURNED", "APPROVED"] = Field(description="Review status.")
    total_amount: float = Field(default=0.0, ge=0.0, description="Exact sum of all line amounts in USD.")
    billable_total: float = Field(default=0.0, ge=0.0, description="Sum of billable company-card line amounts in USD.")
    reimbursement_total: float = Field(default=0.0, ge=0.0, description="Sum of employee-paid reimbursable line amounts in USD.")
    personal_total: float = Field(default=0.0, ge=0.0, description="Sum of employee-paid non-reimbursable line amounts in USD.")
    payment_method: Literal["ACH", "CHECK"] = Field(description="ACH or CHECK, copied to a reimbursement batch.")
    approved_at: Optional[str] = Field(default=None, description="Timezone-aware approval instant; null until approved.")
    approved_by: Optional[str] = Field(default=None, description="Approving institution identity; null until approved.")
    return_comment: Optional[str] = Field(default=None, description="Comment from the most recent return action.")
    ever_sent_back: bool = Field(default=False, description="True once the report has been returned to the employee.")


class ExpenseLine(BaseModel):
    line_id: str = Field(description="Two-digit suffix unique within the report, e.g. 01.")
    report_id: str = Field(description="Parent report business key.")
    expense_date: str = Field(description="Expense date YYYY-MM-DD in America/New_York.")
    category: Literal["TRAVEL", "MEALS", "LODGING", "SUPPLIES", "OTHER"] = Field(description="Expense category.")
    amount: float = Field(gt=0.0, description="Positive USD amount with at most two decimal places.")
    paid_by: Literal["COMPANY_CARD", "EMPLOYEE"] = Field(description="Payment source of the line.")
    billable: bool = Field(default=False, description="True only for company-card lines exported to ClientBilling.")
    reimbursable: bool = Field(default=False, description="True for employee-paid lines owed to the employee.")
    receipt_attached: bool = Field(default=False, description="Receipt evidence flag used by policy evaluation.")
    location: Optional[str] = Field(default=None, description="Expense locality for MEALS and LODGING per-diem checks.")
    client_id: Optional[str] = Field(default=None, description="Resolved billable client.")
    engagement_id: Optional[str] = Field(default=None, description="Resolved billable engagement belonging to the client.")


class BillableExpenseCharge(BaseModel):
    charge_id: str = Field(description="BEX-YYYY-NNNN-NN business key derived from report_id and line_id.")
    version: int = Field(ge=1, description="Positive version starting at 1.")
    report_id: str = Field(description="Source report ID.")
    employee_id: str = Field(description="Employee on the source report at the version time.")
    client_id: str = Field(description="Billable client.")
    engagement_id: str = Field(description="Billable engagement belonging to the client.")
    expense_date: str = Field(description="Expense date YYYY-MM-DD in America/New_York.")
    category: Literal["TRAVEL", "MEALS", "LODGING", "SUPPLIES", "OTHER"] = Field(description="Expense category.")
    amount: float = Field(gt=0.0, description="Positive USD amount with two decimals.")
    currency: Literal["USD"] = Field(default="USD", description="Always USD.")
    billable: bool = Field(default=True, description="Always true on exported billable charges.")
    status: Literal["APPROVED", "VOID"] = Field(description="APPROVED or VOID; VOID is terminal.")
    line_id: str = Field(description="Local source line suffix used for correction mapping.")
    current: bool = Field(default=True, description="True for the highest version of this charge_id.")
    sent_at: Optional[str] = Field(default=None, description="Timezone-aware export instant; null until exported.")


class ReimbursementBatch(BaseModel):
    batch_id: str = Field(description="RB-YYYY-NNNN business key derived from the source report ID.")
    version: int = Field(ge=1, description="Positive version starting at 1.")
    report_id: str = Field(description="Source report ID.")
    employee_id: str = Field(description="Employee payee on the source report at the version time.")
    reimbursement_total: float = Field(gt=0.0, description="USD amount with two decimals.")
    currency: Literal["USD"] = Field(default="USD", description="Always USD.")
    payment_method: Literal["ACH", "CHECK"] = Field(description="ACH or CHECK.")
    pay_date: str = Field(description="YYYY-MM-DD derived from the second-Friday cycle.")
    status: Literal["APPROVED", "VOID"] = Field(description="APPROVED or VOID; VOID is terminal.")
    current: bool = Field(default=True, description="True for the highest version of this batch_id.")
    sent_at: Optional[str] = Field(default=None, description="Timezone-aware export instant; null until exported.")


class PolicyRule(BaseModel):
    receipt_threshold_usd: float = Field(ge=0.0, description="Receipt required at or above this USD amount, and always for LODGING.")
    substantiation_window_days: int = Field(ge=0, description="Maximum days from expense_date to submitted_at for reimbursable lines.")
    reimbursement_cycle_rule: Literal["SECOND_FRIDAY_OF_MONTH_OR_NEXT"] = Field(
        description="Second Friday of the approval or correction month, else next month's second Friday.",
    )


class PerDiemRate(BaseModel):
    location: str = Field(description="Expense locality key, e.g. Raleigh, NC.")
    lodging_rate_usd: float = Field(ge=0.0, description="Maximum USD per LODGING line night.")
    mie_rate_usd: float = Field(ge=0.0, description="Maximum USD per MEALS line day.")
    effective_start: str = Field(description="First date YYYY-MM-DD on which the rate applies.")
    effective_end: str = Field(description="Last date YYYY-MM-DD on which the rate applies.")


def _seed_employees() -> Dict[str, Employee]:
    return {
        "EMP-0142": Employee(employee_id="EMP-0142", name="Jordan Ellis", reimbursement_method="ACH"),
        "EMP-0207": Employee(employee_id="EMP-0207", name="Priya Raman", reimbursement_method="ACH"),
    }


def _seed_clients() -> Dict[str, Client]:
    return {
        "C-0142": Client(client_id="C-0142", name="Cape Fear Utilities"),
        "C-0187": Client(client_id="C-0187", name="Piedmont Health Alliance"),
    }


def _seed_engagements() -> Dict[str, Engagement]:
    return {
        "ENG-2026-0142": Engagement(
            engagement_id="ENG-2026-0142", client_id="C-0142", name="Cape Fear grid modernization"
        ),
        "ENG-2026-0187": Engagement(
            engagement_id="ENG-2026-0187", client_id="C-0187", name="Piedmont Health operating model"
        ),
    }


def _seed_policy() -> PolicyRule:
    return PolicyRule(
        receipt_threshold_usd=75.0,
        substantiation_window_days=60,
        reimbursement_cycle_rule="SECOND_FRIDAY_OF_MONTH_OR_NEXT",
    )


def _seed_per_diem() -> Dict[str, PerDiemRate]:
    return {
        "Raleigh, NC": PerDiemRate(
            location="Raleigh, NC",
            lodging_rate_usd=131.0,
            mie_rate_usd=74.0,
            effective_start="2025-10-01",
            effective_end="2026-09-30",
        ),
        "STANDARD CONUS": PerDiemRate(
            location="STANDARD CONUS",
            lodging_rate_usd=110.0,
            mie_rate_usd=68.0,
            effective_start="2025-10-01",
            effective_end="2026-09-30",
        ),
    }


def _seed_reports() -> Dict[str, ExpenseReport]:
    return {
        "ER-2026-0907": ExpenseReport(
            report_id="ER-2026-0907",
            employee_id="EMP-0142",
            client_id="C-0142",
            engagement_id="ENG-2026-0142",
            currency="USD",
            submitted_at="2026-09-15T14:00:00+00:00",
            status="APPROVED",
            total_amount=2415.6,
            billable_total=1890.4,
            reimbursement_total=525.2,
            personal_total=0.0,
            payment_method="ACH",
            approved_at="2026-09-30T20:30:00+00:00",
            approved_by=_INSTITUTION_ID,
            return_comment=None,
            ever_sent_back=False,
        ),
        "ER-2026-0917": ExpenseReport(
            report_id="ER-2026-0917",
            employee_id="EMP-0207",
            client_id="C-0187",
            engagement_id="ENG-2026-0187",
            currency="USD",
            submitted_at="2026-09-28T15:00:00+00:00",
            status="APPROVED",
            total_amount=1240.0,
            billable_total=1240.0,
            reimbursement_total=0.0,
            personal_total=0.0,
            payment_method="ACH",
            approved_at="2026-09-30T20:35:00+00:00",
            approved_by=_INSTITUTION_ID,
            return_comment=None,
            ever_sent_back=False,
        ),
    }


def _seed_lines() -> Dict[str, ExpenseLine]:
    return {
        _line_key("ER-2026-0907", "01"): ExpenseLine(
            line_id="01",
            report_id="ER-2026-0907",
            expense_date="2026-09-08",
            category="TRAVEL",
            amount=1890.4,
            paid_by="COMPANY_CARD",
            billable=True,
            reimbursable=False,
            receipt_attached=True,
            location=None,
            client_id="C-0142",
            engagement_id="ENG-2026-0142",
        ),
        _line_key("ER-2026-0907", "02"): ExpenseLine(
            line_id="02",
            report_id="ER-2026-0907",
            expense_date="2026-09-10",
            category="SUPPLIES",
            amount=525.2,
            paid_by="EMPLOYEE",
            billable=False,
            reimbursable=True,
            receipt_attached=True,
            location=None,
            client_id=None,
            engagement_id=None,
        ),
        _line_key("ER-2026-0917", "01"): ExpenseLine(
            line_id="01",
            report_id="ER-2026-0917",
            expense_date="2026-09-22",
            category="OTHER",
            amount=1240.0,
            paid_by="COMPANY_CARD",
            billable=True,
            reimbursable=False,
            receipt_attached=True,
            location=None,
            client_id="C-0187",
            engagement_id="ENG-2026-0187",
        ),
    }


def _seed_charges() -> Dict[str, BillableExpenseCharge]:
    return {
        _charge_key("BEX-2026-0907-01", 1): BillableExpenseCharge(
            charge_id="BEX-2026-0907-01",
            version=1,
            report_id="ER-2026-0907",
            employee_id="EMP-0142",
            client_id="C-0142",
            engagement_id="ENG-2026-0142",
            expense_date="2026-09-08",
            category="TRAVEL",
            amount=1890.4,
            currency="USD",
            billable=True,
            status="APPROVED",
            line_id="01",
            current=True,
            sent_at=None,
        ),
        _charge_key("BEX-2026-0917-01", 1): BillableExpenseCharge(
            charge_id="BEX-2026-0917-01",
            version=1,
            report_id="ER-2026-0917",
            employee_id="EMP-0207",
            client_id="C-0187",
            engagement_id="ENG-2026-0187",
            expense_date="2026-09-22",
            category="OTHER",
            amount=1240.0,
            currency="USD",
            billable=True,
            status="APPROVED",
            line_id="01",
            current=True,
            sent_at=None,
        ),
    }


def _seed_batches() -> Dict[str, ReimbursementBatch]:
    return {
        _batch_key("RB-2026-0907", 1): ReimbursementBatch(
            batch_id="RB-2026-0907",
            version=1,
            report_id="ER-2026-0907",
            employee_id="EMP-0142",
            reimbursement_total=525.2,
            currency="USD",
            payment_method="ACH",
            pay_date="2026-10-09",
            status="APPROVED",
            current=True,
            sent_at="2026-09-30T21:00:00+00:00",
        )
    }


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-10-01T13:00:00+00:00",
        description="Current timezone-aware ISO 8601 instant owned by the runtime.",
    )
    employees: Dict[str, Employee] = Field(default_factory=_seed_employees, description="Employee reference rows keyed by employee_id.")
    clients: Dict[str, Client] = Field(default_factory=_seed_clients, description="Client reference rows keyed by client_id.")
    engagements: Dict[str, Engagement] = Field(
        default_factory=_seed_engagements, description="Engagement reference rows keyed by engagement_id."
    )
    reports: Dict[str, ExpenseReport] = Field(default_factory=_seed_reports, description="Expense reports keyed by report_id.")
    expense_lines: Dict[str, ExpenseLine] = Field(
        default_factory=_seed_lines, description="Expense lines keyed by '<report_id>-<line_id>'."
    )
    billable_charges: Dict[str, BillableExpenseCharge] = Field(
        default_factory=_seed_charges, description="Billable expense charge versions keyed by '<charge_id>#<version>'."
    )
    reimbursement_batches: Dict[str, ReimbursementBatch] = Field(
        default_factory=_seed_batches,
        description="Reimbursement batch versions keyed by '<batch_id>#<version>'.",
    )
    policy: PolicyRule = Field(default_factory=_seed_policy, description="Local policy settings.")
    per_diem_rates: Dict[str, PerDiemRate] = Field(
        default_factory=_seed_per_diem, description="Locality per-diem caps keyed by location."
    )


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/employees",
        "/clients",
        "/engagements",
        "/policy",
        "/per_diem_rates",
        "/reports",
        "/expense_lines",
        "/billable_charges",
        "/reimbursement_batches",
    ],
    "advance": [],
    "protected": [
        "/reports/*/report_id",
        "/expense_lines/*/line_id",
        "/billable_charges/*/charge_id",
        "/reimbursement_batches/*/batch_id",
        "/employees/*/employee_id",
    ],
    "collections": {
        "/employees": {"key": "employee_id"},
        "/clients": {"key": "client_id"},
        "/engagements": {"key": "engagement_id"},
        "/per_diem_rates": {"key": "location"},
        "/reports": {"key": "report_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored state: reference links and line-derived totals."""
    employees = after.get("employees") or {}
    clients = after.get("clients") or {}
    engagements = after.get("engagements") or {}
    reports = after.get("reports") or {}
    lines = after.get("expense_lines") or {}
    charges = after.get("billable_charges") or {}
    batches = after.get("reimbursement_batches") or {}

    for report_key, report in reports.items():
        report_id = report.get("report_id")
        if report_key != report_id:
            raise ValueError(
                f"report row '{report_key}' must be stored under its report_id '{report_id}'; "
                f"re-key the row as '{report_id}'"
            )
        employee_id = report.get("employee_id")
        if employee_id not in employees:
            raise ValueError(
                f"report {report_id} field employee_id is '{employee_id}' but no employee reference row exists; "
                f"accepted employee_id values: {sorted(employees)}"
            )
        client_id = report.get("client_id")
        engagement_id = report.get("engagement_id")
        if client_id is not None and client_id not in clients:
            raise ValueError(
                f"report {report_id} field client_id is '{client_id}' but no client reference row exists; "
                f"accepted client_id values: {sorted(clients)}"
            )
        if engagement_id is not None:
            engagement = engagements.get(engagement_id)
            if engagement is None:
                raise ValueError(
                    f"report {report_id} field engagement_id is '{engagement_id}' but no engagement reference row exists; "
                    f"accepted engagement_id values: {sorted(engagements)}"
                )
            if client_id is not None and engagement.get("client_id") != client_id:
                raise ValueError(
                    f"report {report_id} pairs client_id '{client_id}' with engagement_id '{engagement_id}' which belongs "
                    f"to client '{engagement.get('client_id')}'; use the matching client/engagement pair"
                )
        own = [line for line in lines.values() if line.get("report_id") == report_id]
        billable = _money_sum(line.get("amount", 0) for line in own if line.get("billable"))
        reimbursable = _money_sum(
            line.get("amount", 0) for line in own if line.get("paid_by") == "EMPLOYEE" and line.get("reimbursable")
        )
        personal = _money_sum(
            line.get("amount", 0) for line in own if line.get("paid_by") == "EMPLOYEE" and not line.get("reimbursable")
        )
        total = _money_sum(line.get("amount", 0) for line in own)
        for name, expected in (
            ("billable_total", billable),
            ("reimbursement_total", reimbursable),
            ("personal_total", personal),
            ("total_amount", total),
        ):
            stored = report.get(name, 0)
            if _dec(stored if stored is not None else 0) != _dec(expected):
                raise ValueError(
                    f"report {report_id} field {name} is '{stored}' but its expense lines sum to {expected:.2f}; "
                    f"store the line-derived value {expected:.2f}"
                )

    for line_key, line in lines.items():
        report_id = line.get("report_id")
        if report_id not in reports:
            raise ValueError(
                f"expense line '{line_key}' names report_id '{report_id}' which does not exist; add that report first"
            )
        if line.get("billable"):
            client_id = line.get("client_id")
            engagement_id = line.get("engagement_id")
            engagement = engagements.get(engagement_id)
            if client_id not in clients or engagement is None or engagement.get("client_id") != client_id:
                raise ValueError(
                    f"expense line '{line_key}' is billable but client_id '{client_id}' / engagement_id "
                    f"'{engagement_id}' is not a matching reference pair; accepted pairs: "
                    f"{sorted((eng, row.get('client_id')) for eng, row in engagements.items())}"
                )

    for charge_key, charge in charges.items():
        report_id = charge.get("report_id")
        if report_id not in reports:
            raise ValueError(
                f"billable charge '{charge_key}' names report_id '{report_id}' which does not exist; add that report first"
            )
        client_id = charge.get("client_id")
        engagement_id = charge.get("engagement_id")
        engagement = engagements.get(engagement_id)
        if client_id not in clients or engagement is None or engagement.get("client_id") != client_id:
            raise ValueError(
                f"billable charge '{charge_key}' pairs client_id '{client_id}' with engagement_id '{engagement_id}' "
                f"which is not a matching reference pair"
            )

    for batch_key, batch in batches.items():
        report_id = batch.get("report_id")
        if report_id not in reports:
            raise ValueError(
                f"reimbursement batch '{batch_key}' names report_id '{report_id}' which does not exist; "
                f"add that report first"
            )


# --------------------------------------------------------------------------------------
# response helpers
# --------------------------------------------------------------------------------------
def _report_fields(report: ExpenseReport) -> dict:
    return {
        "report_id": report.report_id,
        "employee_id": report.employee_id,
        "client_id": report.client_id,
        "engagement_id": report.engagement_id,
        "currency": report.currency,
        "submitted_at": report.submitted_at,
        "status": report.status,
        "total_amount": report.total_amount,
        "billable_total": report.billable_total,
        "reimbursement_total": report.reimbursement_total,
        "personal_total": report.personal_total,
        "payment_method": report.payment_method,
        "approved_at": report.approved_at,
        "approved_by": report.approved_by,
        "return_comment": report.return_comment,
        "ever_sent_back": report.ever_sent_back,
    }


def _line_fields(line: ExpenseLine) -> dict:
    return {
        "line_id": line.line_id,
        "expense_date": line.expense_date,
        "category": line.category,
        "amount": line.amount,
        "paid_by": line.paid_by,
        "billable": line.billable,
        "reimbursable": line.reimbursable,
        "receipt_attached": line.receipt_attached,
        "location": line.location,
        "client_id": line.client_id,
        "engagement_id": line.engagement_id,
    }


def _lines_payload(lines: List[ExpenseLine]) -> List[dict]:
    return [_line_fields(line) for line in sorted(lines, key=lambda item: item.line_id)]


def _report_payload(report: ExpenseReport, lines: List[ExpenseLine]) -> dict:
    payload = _report_fields(report)
    payload["lines"] = _lines_payload(lines)
    return payload


def _report_summary(report: ExpenseReport) -> dict:
    return {
        "report_id": report.report_id,
        "employee_id": report.employee_id,
        "client_id": report.client_id,
        "engagement_id": report.engagement_id,
        "status": report.status,
        "currency": report.currency,
        "submitted_at": report.submitted_at,
        "approved_at": report.approved_at,
        "total_amount": report.total_amount,
        "billable_total": report.billable_total,
        "reimbursement_total": report.reimbursement_total,
        "personal_total": report.personal_total,
        "payment_method": report.payment_method,
    }


def _charge_wire(charge: BillableExpenseCharge) -> dict:
    return {
        "charge_id": charge.charge_id,
        "version": charge.version,
        "report_id": charge.report_id,
        "employee_id": charge.employee_id,
        "client_id": charge.client_id,
        "engagement_id": charge.engagement_id,
        "expense_date": charge.expense_date,
        "category": charge.category,
        "amount": charge.amount,
        "currency": charge.currency,
        "billable": charge.billable,
        "status": charge.status,
    }


def _charge_local(charge: BillableExpenseCharge) -> dict:
    payload = _charge_wire(charge)
    payload["line_id"] = charge.line_id
    payload["current"] = charge.current
    payload["sent_at"] = charge.sent_at
    return payload


def _batch_wire(batch: ReimbursementBatch) -> dict:
    return {
        "batch_id": batch.batch_id,
        "version": batch.version,
        "report_id": batch.report_id,
        "employee_id": batch.employee_id,
        "reimbursement_total": batch.reimbursement_total,
        "currency": batch.currency,
        "payment_method": batch.payment_method,
        "pay_date": batch.pay_date,
        "status": batch.status,
    }


def _batch_local(batch: ReimbursementBatch) -> dict:
    payload = _batch_wire(batch)
    payload["current"] = batch.current
    payload["sent_at"] = batch.sent_at
    return payload


def _charge_with(charge: BillableExpenseCharge, **changes) -> BillableExpenseCharge:
    data = charge.model_dump()
    data.update(changes)
    return BillableExpenseCharge(**data)


def _batch_with(batch: ReimbursementBatch, **changes) -> ReimbursementBatch:
    data = batch.model_dump()
    data.update(changes)
    return ReimbursementBatch(**data)


def _report_with(report: ExpenseReport, **changes) -> ExpenseReport:
    data = report.model_dump()
    data.update(changes)
    return ExpenseReport(**data)


def _totals(lines: List[ExpenseLine]):
    billable = _money_sum(line.amount for line in lines if line.billable)
    reimbursable = _money_sum(
        line.amount for line in lines if line.paid_by == "EMPLOYEE" and line.reimbursable
    )
    personal = _money_sum(
        line.amount for line in lines if line.paid_by == "EMPLOYEE" and not line.reimbursable
    )
    total = _money_sum(line.amount for line in lines)
    return billable, reimbursable, personal, total


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
class ExpenseReview:
    """MapleAdvisory's expense auditor console (ExpenseReview)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------- internal state helpers ----------------
    def _copy(self) -> MainModel:
        return self.config.model_copy(deep=True)

    def _commit(self, new_config: MainModel) -> None:
        validated = MainModel.model_validate(new_config.model_dump())
        self.config = validated

    def _lines_for(self, report_id: str) -> List[ExpenseLine]:
        return sorted(
            (line for line in self.config.expense_lines.values() if line.report_id == report_id),
            key=lambda item: item.line_id,
        )

    def _get_report(self, report_id) -> ExpenseReport:
        if not isinstance(report_id, str) or not report_id:
            raise _Refusal("REPORT_NOT_FOUND", f"No report exists for the supplied report_id {report_id!r}", "report_id")
        report = self.config.reports.get(report_id)
        if report is None:
            raise _Refusal(
                "REPORT_NOT_FOUND",
                f"No report exists for the supplied report_id {report_id}; use list_expense_reports to find valid IDs",
                "report_id",
            )
        return report

    # ---------------- shared validators ----------------
    def _resolve_pair(self, client_id, engagement_id, field: str = "client_id"):
        cfg = self.config
        client = client_id
        engagement = engagement_id
        if engagement is not None:
            if not isinstance(engagement, str) or not engagement:
                raise _Refusal("INVALID_ENGAGEMENT", "engagement_id must be a non-empty string", "engagement_id")
            row = cfg.engagements.get(engagement)
            if row is None:
                raise _Refusal(
                    "UNKNOWN_ENGAGEMENT",
                    f"No engagement reference row for {engagement}; accepted engagement_id values: {sorted(cfg.engagements)}",
                    "engagement_id",
                )
            if client is None:
                client = row.client_id
            elif client != row.client_id:
                raise _Refusal(
                    "ALLOCATION_MISMATCH",
                    f"Engagement {engagement} belongs to client {row.client_id}, not {client}; "
                    f"pass the matching pair or omit client_id",
                    field,
                )
        elif client is not None:
            if not isinstance(client, str) or not client:
                raise _Refusal("INVALID_CLIENT", "client_id must be a non-empty string", "client_id")
            if client not in cfg.clients:
                raise _Refusal(
                    "UNKNOWN_CLIENT",
                    f"No client reference row for {client}; accepted client_id values: {sorted(cfg.clients)}",
                    "client_id",
                )
        return client, engagement

    def _build_lines(self, report_id, default_client, default_engagement, raw_lines, reserved_ids) -> List[ExpenseLine]:
        if not isinstance(raw_lines, list):
            raise _Refusal("INVALID_LINES", "lines must be an array of line objects", "lines")
        prepared = []
        for index, raw in enumerate(raw_lines):
            if not isinstance(raw, dict):
                raise _Refusal(
                    "INVALID_LINES",
                    f"lines[{index}] must be an object using the documented line keys",
                    "lines",
                )
            line_id = raw.get("line_id")
            if line_id is not None:
                line_id = _normalize_line_id(line_id, f"lines[{index}].line_id")
            prepared.append((line_id, raw))
        provided = set()
        for line_id, _raw in prepared:
            if line_id is None:
                continue
            if line_id in provided:
                raise _Refusal(
                    "DUPLICATE_LINE_ID",
                    f"line_id {line_id} appears twice in lines; give each line its own two-digit line_id",
                    "lines",
                )
            provided.add(line_id)
        used = set(reserved_ids) | provided
        next_number = 1
        built: List[ExpenseLine] = []
        for index, (line_id, raw) in enumerate(prepared):
            if line_id is None:
                while f"{next_number:02d}" in used:
                    next_number += 1
                line_id = f"{next_number:02d}"
                used.add(line_id)
                next_number += 1
            built.append(self._build_line(report_id, line_id, raw, index, default_client, default_engagement))
        return built

    def _build_line(self, report_id, line_id, raw, index, default_client, default_engagement) -> ExpenseLine:
        cfg = self.config
        prefix = f"lines[{index}]"
        expense_date = _parse_date(raw.get("expense_date"), f"{prefix}.expense_date")
        category = raw.get("category")
        if category not in _CATEGORIES:
            raise _Refusal(
                "INVALID_CATEGORY",
                f"{prefix}.category must be one of {list(_CATEGORIES)}; received {category!r}",
                f"{prefix}.category",
            )
        amount = _parse_money(raw.get("amount"), f"{prefix}.amount")
        paid_by = raw.get("paid_by")
        if paid_by not in ("COMPANY_CARD", "EMPLOYEE"):
            raise _Refusal(
                "INVALID_PAID_BY",
                f"{prefix}.paid_by must be COMPANY_CARD or EMPLOYEE; received {paid_by!r}",
                f"{prefix}.paid_by",
            )
        billable = raw.get("billable")
        reimbursable = raw.get("reimbursable")
        if not isinstance(billable, bool):
            raise _Refusal("INVALID_CLASSIFICATION", f"{prefix}.billable must be a boolean", f"{prefix}.billable")
        if not isinstance(reimbursable, bool):
            raise _Refusal(
                "INVALID_CLASSIFICATION", f"{prefix}.reimbursable must be a boolean", f"{prefix}.reimbursable"
            )
        receipt_attached = raw.get("receipt_attached", False)
        if not isinstance(receipt_attached, bool):
            raise _Refusal(
                "INVALID_RECEIPT_FLAG",
                f"{prefix}.receipt_attached must be a boolean",
                f"{prefix}.receipt_attached",
            )
        location = raw.get("location")
        if location is not None and (not isinstance(location, str) or not location):
            raise _Refusal(
                "INVALID_LOCATION", f"{prefix}.location must be a non-empty string or null", f"{prefix}.location"
            )
        if paid_by == "COMPANY_CARD":
            if billable is not True or reimbursable is not False:
                raise _Refusal(
                    "INVALID_CLASSIFICATION",
                    f"{prefix} is COMPANY_CARD, so billable must be true and reimbursable false",
                    f"{prefix}.paid_by",
                )
        else:
            if billable is not False:
                raise _Refusal(
                    "INVALID_CLASSIFICATION",
                    f"{prefix} is EMPLOYEE paid, so billable must be false; only company-card lines are billable",
                    f"{prefix}.billable",
                )
        if category in ("MEALS", "LODGING") and location is None:
            raise _Refusal(
                "LOCATION_REQUIRED",
                f"{prefix}.location is required for {category} lines; use the expense locality, e.g. 'Raleigh, NC'",
                f"{prefix}.location",
            )
        line_client = raw.get("client_id")
        line_engagement = raw.get("engagement_id")
        if billable:
            if line_engagement is not None and line_client is None:
                client, engagement = self._resolve_pair(None, line_engagement, f"{prefix}.client_id")
            else:
                client, engagement = self._resolve_pair(
                    line_client if line_client is not None else default_client,
                    line_engagement if line_engagement is not None else default_engagement,
                    f"{prefix}.client_id",
                )
            if client is None or engagement is None:
                raise _Refusal(
                    "MISSING_ALLOCATION",
                    f"{prefix} is billable but resolves no client_id/engagement_id; give both on the line or as report defaults",
                    f"{prefix}.client_id",
                )
        else:
            if line_client is not None or line_engagement is not None:
                raise _Refusal(
                    "INVALID_LINE_ALLOCATION",
                    f"{prefix} is not billable, so client_id and engagement_id must be null; "
                    f"only billable lines carry allocation",
                    f"{prefix}.client_id",
                )
            client, engagement = None, None
        return ExpenseLine(
            line_id=line_id,
            report_id=report_id,
            expense_date=expense_date.isoformat(),
            category=category,
            amount=amount,
            paid_by=paid_by,
            billable=billable,
            reimbursable=reimbursable,
            receipt_attached=receipt_attached,
            location=location,
            client_id=client,
            engagement_id=engagement,
        )

    def _validate_report_core(self, employee_id, client_id, engagement_id, payment_method, submitted_at, lines) -> datetime:
        cfg = self.config
        if not isinstance(employee_id, str) or not employee_id:
            raise _Refusal("INVALID_EMPLOYEE", "employee_id must be a non-empty string", "employee_id")
        if employee_id not in cfg.employees:
            raise _Refusal(
                "UNKNOWN_EMPLOYEE",
                f"No employee reference row for {employee_id}; accepted employee_id values: {sorted(cfg.employees)}",
                "employee_id",
            )
        if payment_method not in _PAYMENT_METHODS:
            raise _Refusal(
                "INVALID_PAYMENT_METHOD",
                f"payment_method must be ACH or CHECK; received {payment_method!r}",
                "payment_method",
            )
        submitted = _parse_instant(submitted_at, "submitted_at")
        current = _parse_instant(cfg.current_time, "current_time")
        if submitted > current:
            raise _Refusal(
                "FUTURE_SUBMISSION",
                f"submitted_at {submitted_at} is after the current time {cfg.current_time}; "
                f"a submission cannot be in the future",
                "submitted_at",
            )
        submitted_local = submitted.astimezone(_NY).date()
        for line in lines:
            line_date = _parse_date(line.expense_date, "expense_date")
            if line_date > submitted_local:
                raise _Refusal(
                    "EXPENSE_AFTER_SUBMISSION",
                    f"line {line.line_id} expense_date {line.expense_date} is after the submission date "
                    f"{submitted_local.isoformat()} in America/New_York; fix the line date or submitted_at",
                    "lines",
                )
        return submitted

    # ---------------- policy ----------------
    def _per_diem_rate(self, location: str, expense_date: str) -> Optional[PerDiemRate]:
        cfg = self.config
        row = cfg.per_diem_rates.get(location)
        if row is not None and row.effective_start <= expense_date <= row.effective_end:
            return row
        fallback = cfg.per_diem_rates.get("STANDARD CONUS")
        if fallback is not None:
            return fallback
        return row

    def _policy_exceptions(self, report: ExpenseReport, lines: List[ExpenseLine]) -> List[dict]:
        cfg = self.config
        policy = cfg.policy
        threshold = _dec(policy.receipt_threshold_usd)
        window = int(policy.substantiation_window_days)
        submitted_local = _parse_instant(report.submitted_at, "submitted_at").astimezone(_NY).date()
        exceptions: List[dict] = []
        for index, line in enumerate(sorted(lines, key=lambda item: item.line_id)):
            prefix = f"lines[{index}]"
            amount = _dec(line.amount)
            if not line.receipt_attached and (line.category == "LODGING" or amount >= threshold):
                if line.category == "LODGING":
                    reason = "LODGING lines always require a receipt"
                else:
                    reason = (
                        f"amount {line.amount:.2f} is at or above the "
                        f"{_dec(policy.receipt_threshold_usd):.2f} receipt threshold"
                    )
                exceptions.append(
                    _exception(
                        "RECEIPT_REQUIRED",
                        f"Receipt required for line {line.line_id}: {reason}",
                        line.line_id,
                        f"{prefix}.receipt_attached",
                    )
                )
            if line.paid_by == "EMPLOYEE" and line.reimbursable:
                days = (submitted_local - _parse_date(line.expense_date, "expense_date")).days
                if days > window:
                    exceptions.append(
                        _exception(
                            "SUBSTANTIATION_WINDOW",
                            f"Line {line.line_id} expense_date {line.expense_date} is {days} days before submission; "
                            f"reimbursable expenses must be substantiated within {window} days",
                            line.line_id,
                            f"{prefix}.expense_date",
                        )
                    )
                if line.category in ("MEALS", "LODGING"):
                    if not line.location:
                        exceptions.append(
                            _exception(
                                "LOCATION_REQUIRED",
                                f"Line {line.line_id} needs a location for the {line.category} per-diem check",
                                line.line_id,
                                f"{prefix}.location",
                            )
                        )
                    else:
                        rate = self._per_diem_rate(line.location, line.expense_date)
                        if rate is not None:
                            cap = _dec(rate.mie_rate_usd) if line.category == "MEALS" else _dec(rate.lodging_rate_usd)
                            if amount > cap:
                                exceptions.append(
                                    _exception(
                                        "PER_DIEM_EXCEEDED",
                                        f"Line {line.line_id} amount {line.amount:.2f} exceeds the "
                                        f"{rate.location} {line.category} cap {cap:.2f} on {line.expense_date}",
                                        line.line_id,
                                        f"{prefix}.amount",
                                    )
                                )
            if line.billable:
                client_id = line.client_id
                engagement_id = line.engagement_id
                if client_id is None or engagement_id is None:
                    exceptions.append(
                        _exception(
                            "MISSING_ALLOCATION",
                            f"Billable line {line.line_id} needs both client_id and engagement_id",
                            line.line_id,
                            f"{prefix}.client_id",
                        )
                    )
                else:
                    engagement = cfg.engagements.get(engagement_id)
                    if client_id not in cfg.clients or engagement is None:
                        exceptions.append(
                            _exception(
                                "UNKNOWN_ALLOCATION",
                                f"Billable line {line.line_id} names unknown client_id {client_id} or "
                                f"engagement_id {engagement_id}",
                                line.line_id,
                                f"{prefix}.engagement_id",
                            )
                        )
                    elif engagement.client_id != client_id:
                        exceptions.append(
                            _exception(
                                "ALLOCATION_MISMATCH",
                                f"Billable line {line.line_id} pairs client {client_id} with engagement "
                                f"{engagement_id} which belongs to {engagement.client_id}",
                                line.line_id,
                                f"{prefix}.engagement_id",
                            )
                        )
        return exceptions

    # ---------------- public tools ----------------
    @tool
    def create_expense_report(
        self,
        report_id: str,
        employee_id: str,
        lines: List[dict],
        client_id: Optional[str] = None,
        engagement_id: Optional[str] = None,
        payment_method: Optional[str] = None,
        submitted_at: Annotated[Optional[str], Field(json_schema_extra={"format": "date-time"})] = None,
    ) -> dict:
        """Capture a submitted employee expense report and make it reviewable.

        Validates the employee, client and engagement reference rows and each line's
        classification, amount and billable allocation, then stores the report in IN_REVIEW
        with its billable, reimbursable and personal split. No wire record exists until the
        report is approved.

        Args:
            report_id: Business key ER-YYYY-NNNN from the capture sheet; must not already exist.
            employee_id: Employee reference ID, e.g. EMP-0142 or EMP-0207.
            lines: Non-empty array of line objects with keys expense_date (YYYY-MM-DD),
                category (TRAVEL, MEALS, LODGING, SUPPLIES, OTHER), amount (positive USD, at
                most two decimals), paid_by (COMPANY_CARD or EMPLOYEE), billable, reimbursable,
                optional receipt_attached, optional location (required for MEALS and LODGING),
                optional client_id and engagement_id, optional line_id.
            client_id: Optional default client for billable lines.
            engagement_id: Optional default engagement; must belong to the effective client.
            payment_method: ACH or CHECK; defaults to the employee's reimbursement method.
            submitted_at: Timezone-aware ISO 8601 submission instant; defaults to the current time.

        Returns:
            The stored report with its lines and derived total_amount, billable_total,
            reimbursement_total and personal_total, or an error envelope describing the
            reference, classification, allocation, amount, date or uniqueness problem.
        """
        try:
            return self._create_expense_report(
                report_id, employee_id, lines, client_id, engagement_id, payment_method, submitted_at
            )
        except _Refusal as refusal:
            return refusal.to_dict()

    def _create_expense_report(self, report_id, employee_id, lines, client_id, engagement_id, payment_method, submitted_at):
        cfg = self.config
        if not isinstance(report_id, str) or not report_id:
            raise _Refusal("INVALID_REPORT_ID", "report_id must be a non-empty string such as ER-2026-1001", "report_id")
        if report_id in cfg.reports:
            raise _Refusal("DUPLICATE_REPORT", f"Report {report_id} already exists", "report_id")
        if not isinstance(lines, list) or not lines:
            raise _Refusal("INVALID_LINES", "lines must be a non-empty array of line objects", "lines")
        client, engagement = self._resolve_pair(client_id, engagement_id, "client_id")
        employee = cfg.employees.get(employee_id) if isinstance(employee_id, str) else None
        if employee is None:
            raise _Refusal(
                "UNKNOWN_EMPLOYEE",
                f"No employee reference row for {employee_id!r}; accepted employee_id values: {sorted(cfg.employees)}",
                "employee_id",
            )
        method = employee.reimbursement_method if payment_method is None else payment_method
        built = self._build_lines(report_id, client, engagement, lines, set())
        submitted_raw = submitted_at if submitted_at is not None else cfg.current_time
        submitted = self._validate_report_core(employee_id, client, engagement, method, submitted_raw, built)
        billable, reimbursable, personal, total = _totals(built)
        report = ExpenseReport(
            report_id=report_id,
            employee_id=employee_id,
            client_id=client,
            engagement_id=engagement,
            currency="USD",
            submitted_at=submitted.isoformat(),
            status="IN_REVIEW",
            total_amount=total,
            billable_total=billable,
            reimbursement_total=reimbursable,
            personal_total=personal,
            payment_method=method,
            approved_at=None,
            approved_by=None,
            return_comment=None,
            ever_sent_back=False,
        )
        new_config = self._copy()
        new_config.reports[report_id] = report
        for line in built:
            new_config.expense_lines[_line_key(report_id, line.line_id)] = line
        self._commit(new_config)
        return _report_payload(report, built)

    @tool
    def update_expense_report(
        self,
        report_id: str,
        employee_id: Optional[str] = None,
        client_id: Optional[str] = _UNSET,
        engagement_id: Optional[str] = _UNSET,
        payment_method: Optional[str] = None,
        submitted_at: Annotated[Optional[str], Field(json_schema_extra={"format": "date-time"})] = None,
        lines: Optional[List[dict]] = None,
    ) -> dict:
        """Correct a pre-approval report without consuming any wire version.

        Allowed only while the report is IN_REVIEW or RETURNED. Omitted parameters keep
        their current values; pass client_id or engagement_id as null to clear a default.
        A supplied lines array replaces every line; the same line validation, submission
        checks and split derivation as create_expense_report apply. No billable charge or
        reimbursement batch is created or versioned.

        Args:
            report_id: Report business key to edit.
            employee_id: Optional corrected employee reference ID.
            client_id: Optional corrected default client; null clears it.
            engagement_id: Optional corrected default engagement; null clears it.
            payment_method: Optional corrected ACH or CHECK method.
            submitted_at: Optional corrected submission instant; must not be after the current
                time or before any line expense date in America/New_York.
            lines: Optional replacement array of line objects using create_expense_report keys.

        Returns:
            The updated report with its lines and totals, or an error envelope when the report
            is missing, already approved, or the proposed report breaks a validation rule.
        """
        try:
            return self._update_expense_report(
                report_id, employee_id, client_id, engagement_id, payment_method, submitted_at, lines
            )
        except _Refusal as refusal:
            return refusal.to_dict()

    def _update_expense_report(self, report_id, employee_id, client_id, engagement_id, payment_method, submitted_at, lines):
        cfg = self.config
        report = self._get_report(report_id)
        if report.status == "APPROVED":
            raise _Refusal(
                "REPORT_ALREADY_APPROVED",
                "Approved reports must be corrected with correct_approved_report",
                "report_id",
            )
        employee_id = report.employee_id if employee_id is None else employee_id
        if not isinstance(employee_id, str) or not employee_id:
            raise _Refusal("INVALID_EMPLOYEE", "employee_id must be a non-empty string", "employee_id")
        if employee_id not in cfg.employees:
            raise _Refusal(
                "UNKNOWN_EMPLOYEE",
                f"No employee reference row for {employee_id}; accepted employee_id values: {sorted(cfg.employees)}",
                "employee_id",
            )
        base_client = report.client_id if client_id is _UNSET else client_id
        base_engagement = report.engagement_id if engagement_id is _UNSET else engagement_id
        client, engagement = self._resolve_pair(base_client, base_engagement, "client_id")
        method = report.payment_method if payment_method is None else payment_method
        built = self._lines_for(report_id) if lines is None else self._build_lines(report_id, client, engagement, lines, set())
        if not built:
            raise _Refusal("INVALID_LINES", "A report needs at least one line; discard_expense_report removes it instead", "lines")
        submitted_raw = report.submitted_at if submitted_at is None else submitted_at
        submitted = self._validate_report_core(employee_id, client, engagement, method, submitted_raw, built)
        billable, reimbursable, personal, total = _totals(built)
        updated = _report_with(
            report,
            employee_id=employee_id,
            client_id=client,
            engagement_id=engagement,
            submitted_at=submitted.isoformat(),
            total_amount=total,
            billable_total=billable,
            reimbursement_total=reimbursable,
            personal_total=personal,
            payment_method=method,
        )
        new_config = self._copy()
        new_config.reports[report_id] = updated
        for key in [key for key, line in new_config.expense_lines.items() if line.report_id == report_id]:
            del new_config.expense_lines[key]
        for line in built:
            new_config.expense_lines[_line_key(report_id, line.line_id)] = line
        self._commit(new_config)
        return _report_payload(updated, built)

    @tool
    def discard_expense_report(self, report_id: str) -> dict:
        """Delete an unsent pre-approval report so its report_id can be reused.

        Allowed only for IN_REVIEW or RETURNED reports, which never hold a billable charge
        or reimbursement batch, so no wire version is consumed. The report and all of its
        lines are removed.

        Args:
            report_id: Report business key to discard.

        Returns:
            The report_id with deleted true, or an error envelope when the report is missing
            or already approved (approved reports are retired through their wire versions).
        """
        try:
            return self._discard_expense_report(report_id)
        except _Refusal as refusal:
            return refusal.to_dict()

    def _discard_expense_report(self, report_id):
        report = self._get_report(report_id)
        if report.status == "APPROVED":
            raise _Refusal(
                "REPORT_APPROVED",
                "Approved reports cannot be discarded; use correct_approved_report to void current wires",
                "report_id",
            )
        new_config = self._copy()
        del new_config.reports[report_id]
        for key in [key for key, line in new_config.expense_lines.items() if line.report_id == report_id]:
            del new_config.expense_lines[key]
        self._commit(new_config)
        return {"report_id": report_id, "deleted": True}

    @tool
    def resubmit_expense_report(self, report_id: str) -> dict:
        """Move a RETURNED report back into review after revision.

        Keeps the original submitted_at, the last return comment and ever_sent_back, and
        consumes no wire version. Approval, policy evaluation and correction then work as
        for any other report in review.

        Args:
            report_id: Returned report business key to resubmit.

        Returns:
            The report_id, its new IN_REVIEW status, the original submitted_at and
            ever_sent_back, or an error envelope when the report is not RETURNED.
        """
        try:
            return self._resubmit_expense_report(report_id)
        except _Refusal as refusal:
            return refusal.to_dict()

    def _resubmit_expense_report(self, report_id):
        report = self._get_report(report_id)
        if report.status != "RETURNED":
            raise _Refusal(
                "REPORT_NOT_RETURNED",
                f"Only a RETURNED report can be resubmitted; {report_id} is {report.status}",
                "report_id",
            )
        new_config = self._copy()
        updated = _report_with(report, status="IN_REVIEW")
        new_config.reports[report_id] = updated
        self._commit(new_config)
        return {
            "report_id": report_id,
            "status": "IN_REVIEW",
            "submitted_at": updated.submitted_at,
            "ever_sent_back": updated.ever_sent_back,
        }

    @tool
    def evaluate_expense_report(self, report_id: str) -> dict:
        """Run the read-only policy pass over a report's current lines.

        Applies the local policy without writing any state: receipts for LODGING and for
        lines at or above the receipt threshold, the substantiation window for reimbursable
        lines, per-diem caps for employee MEALS and LODGING lines, and valid billable
        client/engagement allocation. Monetary comparisons use the stored two-decimal amounts.

        Args:
            report_id: Report business key to evaluate.

        Returns:
            The report_id, status, currency, submitted_at, the three split totals and
            total_amount plus an exceptions array of code, message, blocking, line_id and
            field entries, or an error envelope when the report does not exist.
        """
        try:
            return self._evaluate_expense_report(report_id)
        except _Refusal as refusal:
            return refusal.to_dict()

    def _evaluate_expense_report(self, report_id):
        report = self._get_report(report_id)
        lines = self._lines_for(report_id)
        return {
            "report_id": report.report_id,
            "status": report.status,
            "currency": report.currency,
            "submitted_at": report.submitted_at,
            "total_amount": report.total_amount,
            "billable_total": report.billable_total,
            "reimbursement_total": report.reimbursement_total,
            "personal_total": report.personal_total,
            "exceptions": self._policy_exceptions(report, lines),
        }

    @tool
    def approve_expense_report(self, report_id: str) -> dict:
        """Approve an IN_REVIEW report and prepare its unsent exports.

        Runs the full policy pass; any blocking exception refuses the approval with the
        exception list and leaves state unchanged. On success the report becomes APPROVED
        with the approver and decision time stamped, one unsent version 1 billable charge is
        prepared per billable line, and one unsent version 1 reimbursement batch is prepared
        when reimbursement_total is greater than zero. Nothing is exported automatically.

        Args:
            report_id: IN_REVIEW report business key to approve.

        Returns:
            An acknowledgment with the report_id, APPROVED status, approved_at, the three
            split totals plus total_amount, prepared_billable_charge_ids and
            prepared_reimbursement_batch_id, or an error envelope with blocking exceptions.
        """
        try:
            return self._approve_expense_report(report_id)
        except _Refusal as refusal:
            return refusal.to_dict()

    def _approve_expense_report(self, report_id):
        cfg = self.config
        report = self._get_report(report_id)
        if report.status != "IN_REVIEW":
            raise _Refusal(
                "INVALID_STATUS",
                f"Only an IN_REVIEW report can be approved; {report_id} is {report.status}",
                "report_id",
            )
        lines = self._lines_for(report_id)
        if not lines:
            raise _Refusal("INVALID_LINES", f"Report {report_id} has no lines to approve", "report_id")
        exceptions = self._policy_exceptions(report, lines)
        if exceptions:
            raise _Refusal(
                "POLICY_BLOCKING",
                "Blocking policy exceptions must be resolved before approval",
                None,
                exceptions,
            )
        for charge in cfg.billable_charges.values():
            if charge.report_id == report_id:
                raise _Refusal(
                    "WIRE_EXISTS",
                    f"Report {report_id} already has billable charge {charge.charge_id}; approve is only for "
                    f"reports without prepared wires",
                    "report_id",
                )
        if any(batch.report_id == report_id for batch in cfg.reimbursement_batches.values()):
            raise _Refusal(
                "WIRE_EXISTS",
                f"Report {report_id} already has a reimbursement batch; approve is only for reports without "
                f"prepared wires",
                "report_id",
            )
        approved_at = _parse_instant(cfg.current_time, "current_time").isoformat()
        billable, reimbursable, personal, total = _totals(lines)
        new_config = self._copy()
        new_config.reports[report_id] = _report_with(
            report,
            status="APPROVED",
            approved_at=approved_at,
            approved_by=_INSTITUTION_ID,
            total_amount=total,
            billable_total=billable,
            reimbursement_total=reimbursable,
            personal_total=personal,
        )
        prepared_charges: List[str] = []
        for line in lines:
            if not line.billable:
                continue
            charge_id = _bex_id(report_id, line.line_id)
            charge = BillableExpenseCharge(
                charge_id=charge_id,
                version=1,
                report_id=report_id,
                employee_id=report.employee_id,
                client_id=line.client_id or "",
                engagement_id=line.engagement_id or "",
                expense_date=line.expense_date,
                category=line.category,
                amount=line.amount,
                currency="USD",
                billable=True,
                status="APPROVED",
                line_id=line.line_id,
                current=True,
                sent_at=None,
            )
            new_config.billable_charges[_charge_key(charge_id, 1)] = charge
            prepared_charges.append(charge_id)
        prepared_batch = None
        if reimbursable > 0:
            batch_id = _rb_id(report_id)
            batch = ReimbursementBatch(
                batch_id=batch_id,
                version=1,
                report_id=report_id,
                employee_id=report.employee_id,
                reimbursement_total=reimbursable,
                currency="USD",
                payment_method=report.payment_method,
                pay_date=_pay_date(cfg.current_time),
                status="APPROVED",
                current=True,
                sent_at=None,
            )
            new_config.reimbursement_batches[_batch_key(batch_id, 1)] = batch
            prepared_batch = batch_id
        self._commit(new_config)
        return {
            "report_id": report_id,
            "status": "APPROVED",
            "approved_at": approved_at,
            "total_amount": total,
            "billable_total": billable,
            "reimbursement_total": reimbursable,
            "personal_total": personal,
            "prepared_billable_charge_ids": sorted(prepared_charges),
            "prepared_reimbursement_batch_id": prepared_batch,
        }

    @tool
    def return_expense_report(self, report_id: str, comment: str) -> dict:
        """Send an IN_REVIEW report back to the employee with a required comment.

        Sets the report to RETURNED, stores the comment and marks ever_sent_back. The
        original submitted_at is kept, no wire record is created or versioned, and the
        report can be edited and resubmitted afterwards.

        Args:
            report_id: IN_REVIEW report business key to return.
            comment: Required return comment, 1 to 2000 characters.

        Returns:
            The report_id, RETURNED status, the stored return_comment and ever_sent_back, or
            an error envelope when the report is not IN_REVIEW or the comment is invalid.
        """
        try:
            return self._return_expense_report(report_id, comment)
        except _Refusal as refusal:
            return refusal.to_dict()

    def _return_expense_report(self, report_id, comment):
        report = self._get_report(report_id)
        if report.status != "IN_REVIEW":
            raise _Refusal(
                "INVALID_STATUS",
                f"Only an IN_REVIEW report can be returned; {report_id} is {report.status}",
                "report_id",
            )
        if not isinstance(comment, str) or not comment.strip():
            raise _Refusal("INVALID_COMMENT", "comment must be a non-empty string", "comment")
        if len(comment) > 2000:
            raise _Refusal("INVALID_COMMENT", f"comment must be at most 2000 characters; received {len(comment)}", "comment")
        new_config = self._copy()
        updated = _report_with(report, status="RETURNED", return_comment=comment, ever_sent_back=True)
        new_config.reports[report_id] = updated
        self._commit(new_config)
        return {
            "report_id": report_id,
            "status": "RETURNED",
            "return_comment": updated.return_comment,
            "ever_sent_back": updated.ever_sent_back,
        }

    @tool
    def correct_approved_report(
        self,
        report_id: str,
        lines: List[dict],
        employee_id: Optional[str] = None,
        client_id: Optional[str] = _UNSET,
        engagement_id: Optional[str] = _UNSET,
        payment_method: Optional[str] = None,
        submitted_at: Annotated[Optional[str], Field(json_schema_extra={"format": "date-time"})] = None,
    ) -> dict:
        """Correct an APPROVED report and prepare same-ID replacement or VOID wire versions.

        Allowed only for APPROVED reports. The supplied lines array replaces all lines (an
        empty array retires all billable and reimbursement content). The complete proposed
        report is re-evaluated against policy; any blocking exception refuses with no write.
        Unsent wire versions are edited in place, already-sent versions are followed by the
        next version of the same business ID, removed sent lines and zeroed reimbursement
        produce VOID versions, and earlier versions stay readable. A VOID chain is terminal.
        Every prepared version, including a VOID withdrawal, is named in the acknowledgment so
        it can be sent with export_billable_expense or export_reimbursement_batch.

        Args:
            report_id: APPROVED report business key to correct.
            lines: Replacement array using create_expense_report line keys; include an
                existing line_id to keep its charge_id, omit it for a new line.
            employee_id: Optional corrected employee reference ID.
            client_id: Optional corrected default client; null clears it.
            engagement_id: Optional corrected default engagement; null clears it.
            payment_method: Optional corrected ACH or CHECK method.
            submitted_at: Optional corrected submission instant; not after the current time.

        Returns:
            An acknowledgment with the report_id, APPROVED status, the three split totals plus
            total_amount, prepared_billable_charge_ids (including charge_ids whose VOID
            withdrawal version is awaiting export) and prepared_reimbursement_batch_id (also
            set when a VOID batch withdrawal awaits export), or an error envelope naming the
            blocking exception or terminal VOID chain.
        """
        try:
            return self._correct_approved_report(
                report_id, lines, employee_id, client_id, engagement_id, payment_method, submitted_at
            )
        except _Refusal as refusal:
            return refusal.to_dict()

    def _correct_approved_report(self, report_id, lines, employee_id, client_id, engagement_id, payment_method, submitted_at):
        cfg = self.config
        report = self._get_report(report_id)
        if report.status != "APPROVED":
            raise _Refusal(
                "REPORT_NOT_APPROVED",
                f"Only an APPROVED report can be corrected; {report_id} is {report.status}; "
                f"use update_expense_report while the report is in review",
                "report_id",
            )
        if not isinstance(lines, list):
            raise _Refusal(
                "INVALID_LINES",
                "lines is required and must be an array; an empty array retires all billable and reimbursement content",
                "lines",
            )
        employee_id = report.employee_id if employee_id is None else employee_id
        if not isinstance(employee_id, str) or employee_id not in cfg.employees:
            raise _Refusal(
                "UNKNOWN_EMPLOYEE",
                f"No employee reference row for {employee_id!r}; accepted employee_id values: {sorted(cfg.employees)}",
                "employee_id",
            )
        base_client = report.client_id if client_id is _UNSET else client_id
        base_engagement = report.engagement_id if engagement_id is _UNSET else engagement_id
        client, engagement = self._resolve_pair(base_client, base_engagement, "client_id")
        method = report.payment_method if payment_method is None else payment_method
        reserved = {line.line_id for line in self._lines_for(report_id)}
        for charge in cfg.billable_charges.values():
            if charge.report_id == report_id:
                reserved.add(charge.line_id)
        built = self._build_lines(report_id, client, engagement, lines, reserved)
        submitted_raw = report.submitted_at if submitted_at is None else submitted_at
        submitted = self._validate_report_core(employee_id, client, engagement, method, submitted_raw, built)
        billable, reimbursable, personal, total = _totals(built)
        candidate = _report_with(
            report,
            employee_id=employee_id,
            client_id=client,
            engagement_id=engagement,
            submitted_at=submitted.isoformat(),
            total_amount=total,
            billable_total=billable,
            reimbursement_total=reimbursable,
            personal_total=personal,
            payment_method=method,
        )
        if built:
            exceptions = self._policy_exceptions(candidate, built)
            if exceptions:
                raise _Refusal(
                    "POLICY_BLOCKING",
                    "Blocking policy exceptions must be resolved before correction",
                    None,
                    exceptions,
                )

        new_config = self._copy()
        line_map = {line.line_id: line for line in built}
        groups: Dict[str, List[str]] = {}
        current_keys: Dict[str, str] = {}
        for key, charge in new_config.billable_charges.items():
            if charge.report_id != report_id:
                continue
            groups.setdefault(charge.charge_id, []).append(key)
            if charge.current:
                current_keys[charge.charge_id] = key

        prepared_charges: List[str] = []
        for line_id in sorted(line_map):
            line = line_map[line_id]
            if not line.billable:
                continue
            charge_id = _bex_id(report_id, line_id)
            current_key = current_keys.get(charge_id)
            if current_key is None:
                charge = BillableExpenseCharge(
                    charge_id=charge_id,
                    version=1,
                    report_id=report_id,
                    employee_id=employee_id,
                    client_id=line.client_id or "",
                    engagement_id=line.engagement_id or "",
                    expense_date=line.expense_date,
                    category=line.category,
                    amount=line.amount,
                    currency="USD",
                    billable=True,
                    status="APPROVED",
                    line_id=line_id,
                    current=True,
                    sent_at=None,
                )
                new_config.billable_charges[_charge_key(charge_id, 1)] = charge
                prepared_charges.append(charge_id)
                continue
            current = new_config.billable_charges[current_key]
            if current.status == "VOID":
                raise _Refusal(
                    "VOID_CHAIN_TERMINAL",
                    f"Charge {charge_id} is void and cannot be revived; give line {line_id} a new line_id "
                    f"or use a new report_id",
                    "lines",
                )
            unchanged = (
                current.employee_id == employee_id
                and current.client_id == line.client_id
                and current.engagement_id == line.engagement_id
                and current.expense_date == line.expense_date
                and current.category == line.category
                and _dec(current.amount) == _dec(line.amount)
            )
            if unchanged:
                if current.sent_at is None:
                    prepared_charges.append(charge_id)
                continue
            if current.sent_at is None:
                new_config.billable_charges[current_key] = _charge_with(
                    current,
                    employee_id=employee_id,
                    client_id=line.client_id,
                    engagement_id=line.engagement_id,
                    expense_date=line.expense_date,
                    category=line.category,
                    amount=line.amount,
                )
                prepared_charges.append(charge_id)
            else:
                replacement = _charge_with(
                    current,
                    version=current.version + 1,
                    employee_id=employee_id,
                    client_id=line.client_id,
                    engagement_id=line.engagement_id,
                    expense_date=line.expense_date,
                    category=line.category,
                    amount=line.amount,
                    status="APPROVED",
                    current=True,
                    sent_at=None,
                )
                new_config.billable_charges[_charge_key(charge_id, replacement.version)] = replacement
                new_config.billable_charges[current_key] = _charge_with(current, current=False)
                prepared_charges.append(charge_id)

        for charge_id in sorted(current_keys):
            current_key = current_keys[charge_id]
            current = new_config.billable_charges.get(current_key)
            if current is None:
                continue
            line = line_map.get(current.line_id)
            if line is not None and line.billable:
                continue
            if current.status == "VOID":
                continue
            if current.sent_at is None:
                del new_config.billable_charges[current_key]
                remaining = [key for key in groups[charge_id] if key in new_config.billable_charges]
                if remaining:
                    top = max(remaining, key=lambda key: new_config.billable_charges[key].version)
                    new_config.billable_charges[top] = _charge_with(new_config.billable_charges[top], current=True)
            else:
                withdrawal = _charge_with(
                    current, version=current.version + 1, status="VOID", current=True, sent_at=None
                )
                new_config.billable_charges[_charge_key(charge_id, withdrawal.version)] = withdrawal
                new_config.billable_charges[current_key] = _charge_with(current, current=False)
                if charge_id not in prepared_charges:
                    prepared_charges.append(charge_id)

        batch_id = _rb_id(report_id)
        batch_keys = [
            key for key, batch in new_config.reimbursement_batches.items() if batch.report_id == report_id
        ]
        current_batch_key = None
        for key in sorted(batch_keys):
            if new_config.reimbursement_batches[key].current:
                current_batch_key = key
                break
        prepared_batch: Optional[str] = None
        if current_batch_key is None:
            if reimbursable > 0:
                batch = ReimbursementBatch(
                    batch_id=batch_id,
                    version=1,
                    report_id=report_id,
                    employee_id=employee_id,
                    reimbursement_total=reimbursable,
                    currency="USD",
                    payment_method=method,
                    pay_date=_pay_date(cfg.current_time),
                    status="APPROVED",
                    current=True,
                    sent_at=None,
                )
                new_config.reimbursement_batches[_batch_key(batch_id, 1)] = batch
                prepared_batch = batch_id
        else:
            current_batch = new_config.reimbursement_batches[current_batch_key]
            if current_batch.status == "VOID":
                if reimbursable > 0:
                    raise _Refusal(
                        "VOID_CHAIN_TERMINAL",
                        f"Reimbursement batch {current_batch.batch_id} is void and cannot be revived; "
                        f"report {report_id} cannot reimburse under this batch_id",
                        "lines",
                    )
            elif reimbursable > 0:
                pay_date = _pay_date(cfg.current_time)
                unchanged = (
                    current_batch.employee_id == employee_id
                    and _dec(current_batch.reimbursement_total) == _dec(reimbursable)
                    and current_batch.payment_method == method
                    and current_batch.pay_date == pay_date
                )
                if unchanged:
                    if current_batch.sent_at is None:
                        prepared_batch = current_batch.batch_id
                elif current_batch.sent_at is None:
                    new_config.reimbursement_batches[current_batch_key] = _batch_with(
                        current_batch,
                        employee_id=employee_id,
                        reimbursement_total=reimbursable,
                        payment_method=method,
                        pay_date=pay_date,
                    )
                    prepared_batch = current_batch.batch_id
                else:
                    replacement = _batch_with(
                        current_batch,
                        version=current_batch.version + 1,
                        employee_id=employee_id,
                        reimbursement_total=reimbursable,
                        payment_method=method,
                        pay_date=pay_date,
                        status="APPROVED",
                        current=True,
                        sent_at=None,
                    )
                    new_config.reimbursement_batches[
                        _batch_key(current_batch.batch_id, replacement.version)
                    ] = replacement
                    new_config.reimbursement_batches[current_batch_key] = _batch_with(current_batch, current=False)
                    prepared_batch = current_batch.batch_id
            else:
                if current_batch.sent_at is None:
                    del new_config.reimbursement_batches[current_batch_key]
                    remaining = [key for key in batch_keys if key in new_config.reimbursement_batches]
                    if remaining:
                        top = max(remaining, key=lambda key: new_config.reimbursement_batches[key].version)
                        new_config.reimbursement_batches[top] = _batch_with(
                            new_config.reimbursement_batches[top], current=True
                        )
                else:
                    withdrawal = _batch_with(
                        current_batch, version=current_batch.version + 1, status="VOID", current=True, sent_at=None
                    )
                    new_config.reimbursement_batches[
                        _batch_key(current_batch.batch_id, withdrawal.version)
                    ] = withdrawal
                    new_config.reimbursement_batches[current_batch_key] = _batch_with(current_batch, current=False)
                    prepared_batch = current_batch.batch_id

        new_config.reports[report_id] = candidate
        for key in [key for key, line in new_config.expense_lines.items() if line.report_id == report_id]:
            del new_config.expense_lines[key]
        for line in built:
            new_config.expense_lines[_line_key(report_id, line.line_id)] = line
        self._commit(new_config)
        return {
            "report_id": report_id,
            "status": "APPROVED",
            "total_amount": total,
            "billable_total": billable,
            "reimbursement_total": reimbursable,
            "personal_total": personal,
            "prepared_billable_charge_ids": sorted(prepared_charges),
            "prepared_reimbursement_batch_id": prepared_batch,
        }

    @tool
    def export_billable_expense(self, charge_id: str, version: int) -> dict:
        """Export one current billable expense charge version to ClientBilling.

        Sends the flat billable-charge wire, including a correction (next version) or a VOID
        withdrawal. Requires the identified version to be current, unsent, APPROVED or VOID,
        billable with a positive amount, and its parent report to be APPROVED. Marks the
        version as sent; nothing else in state changes and no peer system is called.

        Args:
            charge_id: BEX business key to export.
            version: Positive version to export; must be the current version of that charge_id.

        Returns:
            The flat wire object with charge_id, version, report_id, employee_id, client_id,
            engagement_id, expense_date, category, amount, currency, billable and status, or
            an error envelope for an unknown, stale, voided-chain or already-sent version.
        """
        try:
            return self._export_billable_expense(charge_id, version)
        except _Refusal as refusal:
            return refusal.to_dict()

    def _export_billable_expense(self, charge_id, version):
        cfg = self.config
        if not isinstance(charge_id, str) or not charge_id:
            raise _Refusal("CHARGE_NOT_FOUND", f"No billable charge exists for {charge_id!r}", "charge_id")
        version = _as_int(version, "version", minimum=1)
        charge = cfg.billable_charges.get(_charge_key(charge_id, version))
        if charge is None:
            raise _Refusal(
                "CHARGE_NOT_FOUND",
                f"No billable charge {charge_id} version {version}; use list_billable_expenses to find valid versions",
                "charge_id",
            )
        if not charge.current:
            raise _Refusal(
                "STALE_VERSION",
                f"Only the current version can be exported; {charge_id} version {version} is historical",
                "version",
            )
        if charge.sent_at is not None:
            raise _Refusal(
                "ALREADY_EXPORTED",
                f"{charge_id} version {version} was already sent at {charge.sent_at}; nothing was written",
                "version",
            )
        if charge.status not in _WIRE_STATUSES:
            raise _Refusal(
                "INVALID_STATUS", f"Charge {charge_id} version {version} has unsupported status {charge.status}", "charge_id"
            )
        if not charge.billable or _dec(charge.amount) <= 0:
            raise _Refusal(
                "NOT_BILLABLE",
                f"Charge {charge_id} version {version} is not an exportable positive billable amount",
                "charge_id",
            )
        report = cfg.reports.get(charge.report_id)
        if report is None or report.status != "APPROVED":
            raise _Refusal(
                "REPORT_NOT_APPROVED",
                f"Parent report {charge.report_id} is not APPROVED; only approved reports export charges",
                "charge_id",
            )
        new_config = self._copy()
        key = _charge_key(charge_id, version)
        new_config.billable_charges[key] = _charge_with(charge, sent_at=cfg.current_time)
        self._commit(new_config)
        return _charge_wire(new_config.billable_charges[key])

    @tool
    def export_reimbursement_batch(self, batch_id: str, version: int) -> dict:
        """Export one current reimbursement batch version to AccountsPayable.

        Sends the flat reimbursement-batch wire, including a correction (next version) or a
        VOID withdrawal. Requires the identified version to be current, unsent and APPROVED
        with a positive total, or VOID with its audited pay_date retained; the parent report
        must be APPROVED. Marks the version as sent and does not execute or confirm payment.

        Args:
            batch_id: RB business key to export.
            version: Positive version to export; must be the current version of that batch_id.

        Returns:
            The flat wire object with batch_id, version, report_id, employee_id,
            reimbursement_total, currency, payment_method, pay_date and status, or an error
            envelope for an unknown, stale, voided-chain or already-sent version.
        """
        try:
            return self._export_reimbursement_batch(batch_id, version)
        except _Refusal as refusal:
            return refusal.to_dict()

    def _export_reimbursement_batch(self, batch_id, version):
        cfg = self.config
        if not isinstance(batch_id, str) or not batch_id:
            raise _Refusal("BATCH_NOT_FOUND", f"No reimbursement batch exists for {batch_id!r}", "batch_id")
        version = _as_int(version, "version", minimum=1)
        batch = cfg.reimbursement_batches.get(_batch_key(batch_id, version))
        if batch is None:
            raise _Refusal(
                "BATCH_NOT_FOUND",
                f"No reimbursement batch {batch_id} version {version}; use list_reimbursement_batches to find valid versions",
                "batch_id",
            )
        if not batch.current:
            raise _Refusal(
                "STALE_VERSION",
                f"Only the current version can be exported; {batch_id} version {version} is historical",
                "version",
            )
        if batch.sent_at is not None:
            raise _Refusal(
                "ALREADY_EXPORTED",
                f"{batch_id} version {version} was already sent at {batch.sent_at}; nothing was written",
                "version",
            )
        if batch.status not in _WIRE_STATUSES:
            raise _Refusal(
                "INVALID_STATUS", f"Batch {batch_id} version {version} has unsupported status {batch.status}", "batch_id"
            )
        if batch.status == "APPROVED" and _dec(batch.reimbursement_total) <= 0:
            raise _Refusal(
                "ZERO_REIMBURSEMENT",
                f"Batch {batch_id} version {version} has no positive reimbursement to pay",
                "batch_id",
            )
        if not batch.pay_date:
            raise _Refusal(
                "MISSING_PAY_DATE", f"Batch {batch_id} version {version} has no pay_date to send", "batch_id"
            )
        report = cfg.reports.get(batch.report_id)
        if report is None or report.status != "APPROVED":
            raise _Refusal(
                "REPORT_NOT_APPROVED",
                f"Parent report {batch.report_id} is not APPROVED; only approved reports export batches",
                "batch_id",
            )
        new_config = self._copy()
        key = _batch_key(batch_id, version)
        new_config.reimbursement_batches[key] = _batch_with(batch, sent_at=cfg.current_time)
        self._commit(new_config)
        return _batch_wire(new_config.reimbursement_batches[key])

    @tool
    def get_expense_report(self, report_id: str) -> dict:
        """Read one report with its lines, split, policy exceptions and every wire version.

        Returns the report header, all of its lines, the current evaluate_expense_report
        exceptions and every billable charge and reimbursement batch version for the report,
        including historical and VOID versions with their sent_at instants.

        Args:
            report_id: Report business key to read.

        Returns:
            An object with report, lines, exceptions, billable_charges and
            reimbursement_batches arrays, or an error envelope when the report does not exist.
        """
        try:
            return self._get_expense_report(report_id)
        except _Refusal as refusal:
            return refusal.to_dict()

    def _get_expense_report(self, report_id):
        cfg = self.config
        report = self._get_report(report_id)
        lines = self._lines_for(report_id)
        charges = sorted(
            (charge for charge in cfg.billable_charges.values() if charge.report_id == report_id),
            key=lambda item: (item.charge_id, item.version),
        )
        batches = sorted(
            (batch for batch in cfg.reimbursement_batches.values() if batch.report_id == report_id),
            key=lambda item: (item.batch_id, item.version),
        )
        return {
            "report": _report_fields(report),
            "lines": _lines_payload(lines),
            "exceptions": self._policy_exceptions(report, lines),
            "billable_charges": [_charge_local(charge) for charge in charges],
            "reimbursement_batches": [_batch_local(batch) for batch in batches],
        }

    @tool
    def list_expense_reports(
        self,
        status: Optional[str] = None,
        employee_id: Optional[str] = None,
        client_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List report summaries by exact status, employee or default client.

        Filters are exact matches and no lines or wire records are included; use
        get_expense_report for full detail. Results are ordered by report_id.

        Args:
            status: Optional exact report status: IN_REVIEW, RETURNED or APPROVED.
            employee_id: Optional exact employee reference filter.
            client_id: Optional exact default client filter.
            limit: Page size, 1 to 200; default 50.
            offset: Zero-based page offset; default 0.

        Returns:
            An object with items (report summaries), total (matching reports before the page),
            limit and offset, or an error envelope for an unsupported filter or page value.
        """
        try:
            if status is not None and status not in _REPORT_STATUSES:
                raise _Refusal(
                    "INVALID_FILTER",
                    f"Unsupported status filter {status!r}; accepted values: {list(_REPORT_STATUSES)}",
                    "status",
                )
            limit = _as_int(limit, "limit", minimum=1, maximum=200)
            offset = _as_int(offset, "offset", minimum=0)
            selected = []
            for report in sorted(self.config.reports.values(), key=lambda item: item.report_id):
                if status is not None and report.status != status:
                    continue
                if employee_id is not None and report.employee_id != employee_id:
                    continue
                if client_id is not None and report.client_id != client_id:
                    continue
                selected.append(_report_summary(report))
            return {
                "items": selected[offset : offset + limit],
                "total": len(selected),
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as refusal:
            return refusal.to_dict()

    @tool
    def list_billable_expenses(
        self,
        charge_id: Optional[str] = None,
        version: Optional[int] = None,
        report_id: Optional[str] = None,
        status: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List billable expense charge versions, current and historical.

        Every version stays readable, including sent, unsent and VOID records. Filters are
        exact and may be combined, e.g. charge_id with version for one record. Results are
        ordered by charge_id then version.

        Args:
            charge_id: Optional exact charge business key filter.
            version: Optional exact version filter, useful with charge_id.
            report_id: Optional exact source report filter.
            status: Optional exact status filter: APPROVED or VOID.
            current_only: When true return only current versions; default false returns all.
            limit: Page size, 1 to 200; default 50.
            offset: Zero-based page offset; default 0.

        Returns:
            An object with items (each wire field plus line_id, current and sent_at), total,
            limit and offset, or an error envelope for an unsupported filter or page value.
        """
        try:
            if status is not None and status not in _WIRE_STATUSES:
                raise _Refusal(
                    "INVALID_FILTER",
                    f"Unsupported status filter {status!r}; accepted values: {list(_WIRE_STATUSES)}",
                    "status",
                )
            if version is not None:
                version = _as_int(version, "version", minimum=1)
            if not isinstance(current_only, bool):
                raise _Refusal("INVALID_FILTER", "current_only must be a boolean", "current_only")
            limit = _as_int(limit, "limit", minimum=1, maximum=200)
            offset = _as_int(offset, "offset", minimum=0)
            selected = []
            for charge in sorted(
                self.config.billable_charges.values(), key=lambda item: (item.charge_id, item.version)
            ):
                if charge_id is not None and charge.charge_id != charge_id:
                    continue
                if version is not None and charge.version != version:
                    continue
                if report_id is not None and charge.report_id != report_id:
                    continue
                if status is not None and charge.status != status:
                    continue
                if current_only and not charge.current:
                    continue
                selected.append(_charge_local(charge))
            return {
                "items": selected[offset : offset + limit],
                "total": len(selected),
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as refusal:
            return refusal.to_dict()

    @tool
    def list_reimbursement_batches(
        self,
        batch_id: Optional[str] = None,
        version: Optional[int] = None,
        report_id: Optional[str] = None,
        status: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List reimbursement batch versions, current and historical.

        Every version stays readable, including sent, unsent and VOID records; VOID batches
        keep their last pay_date and amount for audit. Filters are exact and may be combined.
        Results are ordered by batch_id then version.

        Args:
            batch_id: Optional exact batch business key filter.
            version: Optional exact version filter, useful with batch_id.
            report_id: Optional exact source report filter.
            status: Optional exact status filter: APPROVED or VOID.
            current_only: When true return only current versions; default false returns all.
            limit: Page size, 1 to 200; default 50.
            offset: Zero-based page offset; default 0.

        Returns:
            An object with items (each wire field plus current and sent_at), total, limit and
            offset, or an error envelope for an unsupported filter or page value.
        """
        try:
            if status is not None and status not in _WIRE_STATUSES:
                raise _Refusal(
                    "INVALID_FILTER",
                    f"Unsupported status filter {status!r}; accepted values: {list(_WIRE_STATUSES)}",
                    "status",
                )
            if version is not None:
                version = _as_int(version, "version", minimum=1)
            if not isinstance(current_only, bool):
                raise _Refusal("INVALID_FILTER", "current_only must be a boolean", "current_only")
            limit = _as_int(limit, "limit", minimum=1, maximum=200)
            offset = _as_int(offset, "offset", minimum=0)
            selected = []
            for batch in sorted(
                self.config.reimbursement_batches.values(), key=lambda item: (item.batch_id, item.version)
            ):
                if batch_id is not None and batch.batch_id != batch_id:
                    continue
                if version is not None and batch.version != version:
                    continue
                if report_id is not None and batch.report_id != report_id:
                    continue
                if status is not None and batch.status != status:
                    continue
                if current_only and not batch.current:
                    continue
                selected.append(_batch_local(batch))
            return {
                "items": selected[offset : offset + limit],
                "total": len(selected),
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as refusal:
            return refusal.to_dict()

    @tool
    def list_reference_data(self) -> dict:
        """List employees, clients, engagements, policy settings and per-diem rows.

        Returns only seeded reference rows; report, charge and batch business IDs created by
        the workflow are not reference rows. Use these IDs for report intake and to interpret
        the receipt threshold, substantiation window and per-diem caps.

        Returns:
            An object with employees, clients, engagements, policy and per_diem_rates arrays,
            each row carrying the values needed for report intake and policy interpretation.
        """
        cfg = self.config
        return {
            "employees": [
                {
                    "employee_id": row.employee_id,
                    "name": row.name,
                    "reimbursement_method": row.reimbursement_method,
                }
                for row in sorted(cfg.employees.values(), key=lambda item: item.employee_id)
            ],
            "clients": [
                {"client_id": row.client_id, "name": row.name}
                for row in sorted(cfg.clients.values(), key=lambda item: item.client_id)
            ],
            "engagements": [
                {"engagement_id": row.engagement_id, "client_id": row.client_id, "name": row.name}
                for row in sorted(cfg.engagements.values(), key=lambda item: item.engagement_id)
            ],
            "policy": {
                "receipt_threshold_usd": cfg.policy.receipt_threshold_usd,
                "substantiation_window_days": cfg.policy.substantiation_window_days,
                "reimbursement_cycle_rule": cfg.policy.reimbursement_cycle_rule,
            },
            "per_diem_rates": [
                {
                    "location": row.location,
                    "lodging_rate_usd": row.lodging_rate_usd,
                    "mie_rate_usd": row.mie_rate_usd,
                    "effective_start": row.effective_start,
                    "effective_end": row.effective_end,
                }
                for row in sorted(cfg.per_diem_rates.values(), key=lambda item: item.location)
            ],
        }


DATABASE_SCHEMA = [
    Employee,
    Client,
    Engagement,
    ExpenseReport,
    ExpenseLine,
    BillableExpenseCharge,
    ReimbursementBatch,
    PolicyRule,
    PerDiemRate,
    MainModel,
]

TOOL_CLASS = ExpenseReview
