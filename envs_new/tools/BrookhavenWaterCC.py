"""City of Brookhaven Water Department cross-connection control console (BWD-CC-2026).

Single-member environment for the city cross-connection coordinator: assembly registry,
versioned test orders, imported test reports and repair evidence, compliance notices and
local compliance clearance.
"""

import copy
import math
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # IANA database is present on normal hosts.
    from zoneinfo import ZoneInfo

    _NY_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - deterministic fallback below
    ZoneInfo = None  # type: ignore
    _NY_TZ = None


# ---------------------------------------------------------------------------
# time and value helpers
# ---------------------------------------------------------------------------
class _Refusal(Exception):
    """A controlled, state-preserving refusal."""

    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _refuse(code: str, message: str, field: str) -> None:
    raise _Refusal(code, message, field)


def _err(exc: _Refusal) -> dict:
    return {
        "success": False,
        "error": {"code": exc.code, "message": exc.message, "field": exc.field},
    }


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    shift = (6 - first.weekday()) % 7
    return first + timedelta(days=shift + 7 * (n - 1))


def _ny_utc_offset(dt_utc: datetime) -> int:
    """UTC offset hours for America/New_York under post-2007 US DST rules."""
    start = datetime.combine(_nth_sunday(dt_utc.year, 3, 2), time(7, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(dt_utc.year, 11, 1), time(6, 0), tzinfo=timezone.utc)
    return -4 if start <= dt_utc < end else -5


def _read_ts(value: object) -> datetime:
    text = str(value).strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _fmt_ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _tool_ts(value: object, field: str) -> datetime:
    try:
        return _read_ts(value)
    except Exception:
        _refuse("VALIDATION_ERROR", f"{field} must be an ISO 8601 timestamp.", field)
    raise AssertionError("unreachable")


def _req_str(value: object, field: str) -> str:
    if not isinstance(value, str):
        _refuse("VALIDATION_ERROR", f"{field} must be a string.", field)
    if not value.strip():
        _refuse("VALIDATION_ERROR", f"{field} must not be empty.", field)
    return value


def _opt_str(value: object, field: str) -> Optional[str]:
    if value is None:
        return None
    return _req_str(value, field)


def _req_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _refuse("VALIDATION_ERROR", f"{field} must be an integer.", field)
    return value


def _opt_int(value: object, field: str) -> Optional[int]:
    if value is None:
        return None
    return _req_int(value, field)


def _req_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        _refuse("VALIDATION_ERROR", f"{field} must be a boolean.", field)
    return value


def _opt_bool(value: object, field: str) -> Optional[bool]:
    if value is None:
        return None
    return _req_bool(value, field)


def _req_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _refuse("VALIDATION_ERROR", f"{field} must be a decimal number.", field)
    number = float(value)
    if not math.isfinite(number):
        _refuse("VALIDATION_ERROR", f"{field} must be a finite decimal number.", field)
    return number


def _opt_number(value: object, field: str) -> Optional[float]:
    if value is None:
        return None
    return _req_number(value, field)


def _cal_date(value: object, field: str) -> date:
    if not isinstance(value, str):
        _refuse("VALIDATION_ERROR", f"{field} must be a calendar date of the form YYYY-MM-DD.", field)
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        _refuse("VALIDATION_ERROR", f"{field} must be a calendar date of the form YYYY-MM-DD.", field)
    try:
        return date.fromisoformat(text)
    except ValueError:
        _refuse("VALIDATION_ERROR", f"{field} is not a valid calendar date: {value!r}.", field)
    raise AssertionError("unreachable")


def _enum(value: object, field: str, allowed: tuple) -> str:
    if not isinstance(value, str) or value not in allowed:
        _refuse("VALIDATION_ERROR", f"{field} must be one of {', '.join(allowed)}.", field)
    return value


def _paging(limit: object, offset: object) -> tuple:
    lim = _req_int(limit, "limit")
    off = _req_int(offset, "offset")
    if lim < 1:
        _refuse("VALIDATION_ERROR", "limit must be at least 1.", "limit")
    if off < 0:
        _refuse("VALIDATION_ERROR", "offset must be zero or greater.", "offset")
    return lim, off


def _dec(value: Optional[float]) -> Decimal:
    return Decimal(str(value))


def _clearance_number(clearance_id: str) -> int:
    try:
        return int(str(clearance_id).rsplit("-", 1)[-1])
    except ValueError:
        return 0


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------
ASSEMBLY_TYPES = ("RPZ", "DCVA", "DCDA", "PVB")


class ServiceAddress(BaseModel):
    service_address_id: str = Field(..., description="Business key, e.g. SA-4001.")
    service_address: str = Field(..., description="Formatted address used verbatim on wires.")
    street: str = Field(..., description="Street component of the reference address.")
    city: str = Field(..., description="City component, Brookhaven.")
    state: str = Field(..., description="State component, OH.")
    postal_code: str = Field(..., description="Postal code component, 44122.")
    active: bool = Field(True, description="Only active addresses can be used on new wires.")


class Assembly(BaseModel):
    assembly_id: str = Field(..., description="Business key, e.g. BF-1042.")
    service_address_id: str = Field(..., description="Reference service address of the assembly.")
    assembly_type: Literal["RPZ", "DCVA", "DCDA", "PVB"] = Field(..., description="Closed assembly type set.")
    assembly_size_in: float = Field(..., ge=0, description="Nominal assembly size in decimal inches.")
    test_due_date: str = Field(..., description="Program due date YYYY-MM-DD in America/New_York.")
    active: bool = Field(True, description="Only active assemblies can receive new orders or notices.")
    compliance_state: Literal["ORDERED", "RETEST_ORDERED", "NOTICE_ISSUED", "COMPLIANT"] = Field(
        "COMPLIANT", description="Computed current city compliance state of the assembly."
    )


class Tester(BaseModel):
    tester_id: str = Field(..., description="Business key, e.g. TST-07.")
    name: str = Field(..., description="Tester name.")
    active: bool = Field(True, description="Only active testers can produce acceptable reports.")
    credential_expires_on: str = Field(..., description="Last local date the tester credential is valid.")


class TestOrder(BaseModel):
    test_order_id: str = Field(..., description="Business key, e.g. TO-2026-0142.")
    test_order_version: int = Field(..., ge=1, description="Integer version starting at 1.")
    order_type: Literal["ANNUAL_TEST", "RETEST"] = Field(..., description="ANNUAL_TEST or RETEST.")
    assembly_id: str = Field(..., description="Registry assembly authorized for the test.")
    service_address_id: str = Field(..., description="Service address copied from the assembly registry.")
    service_address: str = Field(..., description="Formatted service address copied from the registry.")
    assembly_type: Literal["RPZ", "DCVA", "DCDA", "PVB"] = Field(..., description="Assembly type copied from registry.")
    assembly_size_in: float = Field(..., ge=0, description="Nominal inches copied from the registry.")
    test_due_date: str = Field(..., description="YYYY-MM-DD in America/New_York.")
    issued_at: str = Field(..., description="ISO 8601 UTC issue time.")
    status: Literal["ISSUED", "VOID"] = Field(..., description="Wire status ISSUED or VOID.")
    effective_status: Literal["ISSUED", "VOID", "SUPERSEDED"] = Field(
        "ISSUED", description="Computed ISSUED, VOID or SUPERSEDED from status and currentness."
    )
    recorded_at: str = Field("", description="UTC time this version entered the city database.")
    replaces_version: Optional[int] = Field(None, description="Prior version replaced by this version.")
    superseded_by_version: Optional[int] = Field(None, description="Higher version that superseded this one.")
    superseded_at: Optional[str] = Field(None, description="UTC time this version was retired.")
    basis_test_report_id: Optional[str] = Field(None, description="Accepted PASS report basis for a RETEST.")
    basis_test_report_version: Optional[int] = Field(None, description="Version of the basis report.")
    basis_repair_evidence_id: Optional[str] = Field(None, description="Accepted repair evidence basis for a RETEST.")
    basis_repair_evidence_version: Optional[int] = Field(None, description="Version of the basis evidence.")
    is_current: bool = Field(False, description="True only for the highest active non-VOID version.")
    basis_valid: Optional[bool] = Field(None, description="Computed; true when the RETEST basis is current and accepted.")


class TestReport(BaseModel):
    test_report_id: str = Field(..., description="Business key, e.g. TR-2026-0142.")
    test_report_version: int = Field(..., ge=1, description="Integer version starting at 1.")
    test_order_id: str = Field(..., description="Cited city test order ID.")
    test_order_version: int = Field(..., ge=1, description="Cited order version.")
    assembly_id: str = Field(..., description="Tested assembly; must match the cited order version.")
    test_date: str = Field(..., description="YYYY-MM-DD in America/New_York.")
    tester_id: str = Field(..., description="Roster tester ID, e.g. TST-07.")
    check_valve_1_psid: float = Field(..., description="Decimal psid; required for all assembly types.")
    check_valve_2_psid: Optional[float] = Field(None, description="Decimal psid; null for PVB.")
    relief_valve_psid: Optional[float] = Field(None, description="Decimal psid; RPZ relief or PVB air-inlet opening.")
    result: Literal["PASS", "FAIL"] = Field(..., description="PASS or FAIL tester determination.")
    status: Literal["FINAL", "VOID", "SUPERSEDED"] = Field(..., description="Wire status FINAL, VOID or SUPERSEDED.")
    effective_status: Literal["FINAL", "VOID", "SUPERSEDED"] = Field(
        "FINAL", description="Computed FINAL, VOID or SUPERSEDED from status and currentness."
    )
    received_at: str = Field("", description="UTC import time; local audit only.")
    superseded_by_version: Optional[int] = Field(None, description="Higher version that superseded this one.")
    is_current: bool = Field(False, description="True only for the highest active FINAL version.")
    review_status: Literal["PENDING", "ACCEPTED", "REJECTED"] = Field(
        "PENDING", description="Computed review status of the current review."
    )


class ComplianceNotice(BaseModel):
    notice_id: str = Field(..., description="Business key, e.g. CN-2026-0033.")
    notice_version: int = Field(..., ge=1, description="Integer version starting at 1.")
    assembly_id: str = Field(..., description="Noticed assembly.")
    service_address_id: str = Field(..., description="Service address copied from the assembly registry.")
    service_address: str = Field(..., description="Formatted service address copied from the registry.")
    notice_type: Literal["TEST_OVERDUE", "TEST_FAILED", "REPAIR_REQUIRED"] = Field(
        ..., description="TEST_OVERDUE, TEST_FAILED or REPAIR_REQUIRED."
    )
    test_report_id: Optional[str] = Field(None, description="Cited current report; null when not applicable.")
    test_report_version: Optional[int] = Field(None, description="Version of the cited report.")
    due_date: str = Field(..., description="YYYY-MM-DD in America/New_York; on or after the local issue date.")
    issued_at: str = Field(..., description="ISO 8601 UTC issue time.")
    status: Literal["ISSUED", "VOID"] = Field(..., description="Wire status ISSUED or VOID.")
    effective_status: Literal["ISSUED", "VOID", "SUPERSEDED"] = Field(
        "ISSUED", description="Computed ISSUED, VOID or SUPERSEDED from status and currentness."
    )
    recorded_at: str = Field("", description="UTC time this version entered the city database.")
    replaces_version: Optional[int] = Field(None, description="Prior version replaced by this version.")
    superseded_by_version: Optional[int] = Field(None, description="Higher version that superseded this one.")
    superseded_at: Optional[str] = Field(None, description="UTC time this version was retired.")
    is_current: bool = Field(False, description="True only for the highest active non-VOID version.")
    is_stale: bool = Field(False, description="Computed; true when the cited report is no longer current and accepted.")
    stale_reason: Optional[str] = Field(None, description="Computed reason the notice citation is no longer valid.")


class RepairEvidence(BaseModel):
    evidence_id: str = Field(..., description="Business key, e.g. RE-2026-0071.")
    evidence_version: int = Field(..., ge=1, description="Integer version starting at 1.")
    repair_completion_id: str = Field(..., description="Peer repair completion ID as cited.")
    repair_completion_version: int = Field(..., ge=1, description="Peer repair completion version as cited.")
    assembly_id: str = Field(..., description="Repaired assembly.")
    service_address_id: str = Field(..., description="Service address; must match the assembly.")
    repair_result: Literal["REPAIRED", "REPLACED"] = Field(..., description="REPAIRED or REPLACED.")
    retest_requested: bool = Field(..., description="True when a retest is requested.")
    requested_retest_date: Optional[str] = Field(None, description="YYYY-MM-DD; present only when a retest is requested.")
    status: Literal["SUBMITTED", "VOID", "SUPERSEDED"] = Field(..., description="Wire status SUBMITTED, VOID or SUPERSEDED.")
    effective_status: Literal["SUBMITTED", "VOID", "SUPERSEDED"] = Field(
        "SUBMITTED", description="Computed SUBMITTED, VOID or SUPERSEDED from status and currentness."
    )
    received_at: str = Field("", description="UTC import time; local audit only.")
    superseded_by_version: Optional[int] = Field(None, description="Higher version that superseded this one.")
    matched_notice_id: Optional[str] = Field(None, description="Current notice matched on ACCEPTED review.")
    matched_notice_version: Optional[int] = Field(None, description="Version of the matched notice.")
    is_current: bool = Field(False, description="True only for the highest active SUBMITTED version.")
    review_status: Literal["PENDING", "ACCEPTED", "REJECTED"] = Field(
        "PENDING", description="Computed review status of the current review."
    )


class TestReportReview(BaseModel):
    test_report_id: str = Field(..., description="Reviewed report ID.")
    test_report_version: int = Field(..., ge=1, description="Reviewed report version.")
    review_version: int = Field(..., ge=1, description="Integer review version starting at 1.")
    decision: Literal["ACCEPTED", "REJECTED"] = Field(..., description="ACCEPTED or REJECTED.")
    reason_codes: List[str] = Field(default_factory=list, description="Validation reason codes behind the decision.")
    reviewed_at: str = Field(..., description="UTC review time.")
    supersedes_review_version: Optional[int] = Field(None, description="Prior review version replaced by this review.")
    is_current: bool = Field(True, description="True only for the highest review version of the report version.")


class RepairEvidenceReview(BaseModel):
    evidence_id: str = Field(..., description="Reviewed evidence ID.")
    evidence_version: int = Field(..., ge=1, description="Reviewed evidence version.")
    review_version: int = Field(..., ge=1, description="Integer review version starting at 1.")
    decision: Literal["ACCEPTED", "REJECTED"] = Field(..., description="ACCEPTED or REJECTED.")
    reason_codes: List[str] = Field(default_factory=list, description="Validation reason codes behind the decision.")
    reviewed_at: str = Field(..., description="UTC review time.")
    matched_notice_id: Optional[str] = Field(None, description="Current notice matched on ACCEPTED review.")
    matched_notice_version: Optional[int] = Field(None, description="Version of the matched notice.")
    supersedes_review_version: Optional[int] = Field(None, description="Prior review version replaced by this review.")
    is_current: bool = Field(True, description="True only for the highest review version of the evidence version.")


class ComplianceClearance(BaseModel):
    clearance_id: str = Field(..., description="Local clearance key, e.g. CL-2026-0001.")
    assembly_id: str = Field(..., description="Cleared assembly.")
    retest_order_id: str = Field(..., description="Current RETEST order cited by the clearance.")
    retest_order_version: int = Field(..., ge=1, description="Version of the cited RETEST order.")
    test_report_id: str = Field(..., description="Current PASS report cited by the clearance.")
    test_report_version: int = Field(..., ge=1, description="Version of the cited PASS report.")
    recorded_at: str = Field(..., description="UTC clearance time.")
    status: Literal["ACTIVE", "STALE"] = Field("ACTIVE", description="Computed ACTIVE or STALE.")
    stale_reason: Optional[str] = Field(None, description="Computed reason when the cited evidence is no longer valid.")


class BrookhavenWaterCCDatabase(BaseModel):
    current_time: str = Field("2026-09-14T13:00:00+00:00", description="City clock, ISO 8601 UTC.")
    time_zone: str = Field("America/New_York", description="IANA time zone for every calendar date.")
    service_addresses: Dict[str, ServiceAddress] = Field(default_factory=dict, description="Address reference rows.")
    testers: Dict[str, Tester] = Field(default_factory=dict, description="Certified tester roster.")
    assemblies: Dict[str, Assembly] = Field(default_factory=dict, description="Backflow assembly registry.")
    test_orders: Dict[str, TestOrder] = Field(default_factory=dict, description="Exported test-order versions.")
    test_reports: Dict[str, TestReport] = Field(default_factory=dict, description="Imported test-report versions.")
    compliance_notices: Dict[str, ComplianceNotice] = Field(default_factory=dict, description="Exported notice versions.")
    repair_evidence: Dict[str, RepairEvidence] = Field(default_factory=dict, description="Imported repair-evidence versions.")
    test_report_reviews: Dict[str, TestReportReview] = Field(default_factory=dict, description="Local report reviews.")
    repair_evidence_reviews: Dict[str, RepairEvidenceReview] = Field(default_factory=dict, description="Local evidence reviews.")
    compliance_clearances: Dict[str, ComplianceClearance] = Field(default_factory=dict, description="Local clearances.")
    test_order_seq: int = Field(0, ge=0, description="Last issued test-order number.")
    notice_seq: int = Field(0, ge=0, description="Last issued compliance-notice number.")
    clearance_seq: int = Field(0, ge=0, description="Last issued clearance number.")


DATABASE_SCHEMA = [
    ServiceAddress,
    Assembly,
    Tester,
    TestOrder,
    TestReport,
    ComplianceNotice,
    RepairEvidence,
    TestReportReview,
    RepairEvidenceReview,
    ComplianceClearance,
    BrookhavenWaterCCDatabase,
]

AUTHORING_POLICY = {
    "seed": [
        "/service_addresses",
        "/testers",
        "/assemblies",
        "/test_orders",
        "/test_reports",
        "/compliance_notices",
        "/repair_evidence",
        "/test_report_reviews",
        "/repair_evidence_reviews",
        "/compliance_clearances",
    ],
    "advance": [],
    "protected": [
        "/service_addresses/*/service_address_id",
        "/testers/*/tester_id",
        "/assemblies/*/assembly_id",
        "/test_orders/*/test_order_id",
        "/test_orders/*/test_order_version",
        "/test_reports/*/test_report_id",
        "/test_reports/*/test_report_version",
        "/compliance_notices/*/notice_id",
        "/compliance_notices/*/notice_version",
        "/repair_evidence/*/evidence_id",
        "/repair_evidence/*/evidence_version",
        "/compliance_clearances/*/clearance_id",
    ],
    "collections": {
        "/service_addresses": {"key": "service_address_id"},
        "/testers": {"key": "tester_id"},
        "/assemblies": {"key": "assembly_id"},
    },
}


# ---------------------------------------------------------------------------
# authoring validation
# ---------------------------------------------------------------------------
_WIRE_FIELDS = {
    "service_addresses": ("service_address_id", "service_address", "street", "city", "state", "postal_code", "active"),
    "testers": ("tester_id", "name", "active", "credential_expires_on"),
    "assemblies": ("assembly_id", "service_address_id", "assembly_type", "assembly_size_in", "test_due_date", "active"),
    "test_orders": (
        "test_order_id", "test_order_version", "order_type", "assembly_id", "service_address_id",
        "service_address", "assembly_type", "assembly_size_in", "test_due_date", "issued_at", "status",
    ),
    "test_reports": (
        "test_report_id", "test_report_version", "test_order_id", "test_order_version", "assembly_id",
        "test_date", "tester_id", "check_valve_1_psid", "check_valve_2_psid", "relief_valve_psid",
        "result", "status",
    ),
    "compliance_notices": (
        "notice_id", "notice_version", "assembly_id", "service_address_id", "service_address", "notice_type",
        "test_report_id", "test_report_version", "due_date", "issued_at", "status",
    ),
    "repair_evidence": (
        "evidence_id", "evidence_version", "repair_completion_id", "repair_completion_version",
        "assembly_id", "service_address_id", "repair_result", "retest_requested", "requested_retest_date",
        "status",
    ),
}


def _versions_of(rows: dict, id_field: str, id_value: str, version_field: str) -> dict:
    found = {}
    for row in rows.values():
        if row.get(id_field) == id_value:
            found[row.get(version_field)] = row
    return found


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state whose links, copied identities or committed wires are invalid."""
    for name, fields in _WIRE_FIELDS.items():
        prior = before.get(name) or {}
        current = after.get(name) or {}
        for key, row in current.items():
            old = prior.get(key)
            if old is not None:
                for field in fields:
                    if old.get(field) != row.get(field):
                        raise ValueError(
                            f"{name}[{key}].{field} is committed history and cannot change "
                            f"from {old.get(field)!r} to {row.get(field)!r}."
                        )

    addresses = after.get("service_addresses") or {}
    assemblies = after.get("assemblies") or {}
    for key, asm in assemblies.items():
        if asm.get("service_address_id") not in addresses:
            raise ValueError(
                f"assemblies[{key}].service_address_id {asm.get('service_address_id')!r} must be one of "
                f"{sorted(addresses)}."
            )
    for key, order in (after.get("test_orders") or {}).items():
        asm = assemblies.get(order.get("assembly_id"))
        addr = addresses.get(order.get("service_address_id"))
        if asm is None:
            raise ValueError(f"test_orders[{key}].assembly_id {order.get('assembly_id')!r} must be one of {sorted(assemblies)}.")
        if addr is None:
            raise ValueError(f"test_orders[{key}].service_address_id {order.get('service_address_id')!r} must be one of {sorted(addresses)}.")
        if order.get("service_address_id") != asm.get("service_address_id"):
            raise ValueError(f"test_orders[{key}].service_address_id must copy the registry value {asm.get('service_address_id')!r}.")
        if order.get("service_address") != addr.get("service_address"):
            raise ValueError(f"test_orders[{key}].service_address must copy the registry value {addr.get('service_address')!r}.")
        if order.get("assembly_type") != asm.get("assembly_type") or order.get("assembly_size_in") != asm.get("assembly_size_in"):
            raise ValueError(f"test_orders[{key}] assembly_type/assembly_size_in must copy assembly {asm.get('assembly_id')!r}.")
    for key, report in (after.get("test_reports") or {}).items():
        if report.get("assembly_id") not in assemblies:
            raise ValueError(f"test_reports[{key}].assembly_id {report.get('assembly_id')!r} must be one of {sorted(assemblies)}.")
        order_versions = _versions_of(after.get("test_orders") or {}, "test_order_id",
                                     report.get("test_order_id"), "test_order_version")
        if report.get("test_order_version") not in order_versions:
            raise ValueError(
                f"test_reports[{key}] cites {report.get('test_order_id')!r} v{report.get('test_order_version')!r}, "
                f"which must exist with versions {sorted(v for v in order_versions if v is not None)}."
            )
        cited = order_versions[report.get("test_order_version")]
        if cited.get("assembly_id") != report.get("assembly_id"):
            raise ValueError(f"test_reports[{key}].assembly_id must match the cited order assembly {cited.get('assembly_id')!r}.")
    for key, notice in (after.get("compliance_notices") or {}).items():
        asm = assemblies.get(notice.get("assembly_id"))
        addr = addresses.get(notice.get("service_address_id"))
        if asm is None:
            raise ValueError(f"compliance_notices[{key}].assembly_id {notice.get('assembly_id')!r} must be one of {sorted(assemblies)}.")
        if addr is None or notice.get("service_address_id") != asm.get("service_address_id"):
            raise ValueError(f"compliance_notices[{key}].service_address_id must copy the registry value {asm.get('service_address_id')!r}.")
        if notice.get("service_address") != addr.get("service_address"):
            raise ValueError(f"compliance_notices[{key}].service_address must copy the registry value {addr.get('service_address')!r}.")
        if notice.get("test_report_id") is not None:
            report_versions = _versions_of(after.get("test_reports") or {}, "test_report_id",
                                          notice.get("test_report_id"), "test_report_version")
            if notice.get("test_report_version") not in report_versions:
                raise ValueError(
                    f"compliance_notices[{key}] cites {notice.get('test_report_id')!r} "
                    f"v{notice.get('test_report_version')!r}, which must exist."
                )
    for key, evidence in (after.get("repair_evidence") or {}).items():
        asm = assemblies.get(evidence.get("assembly_id"))
        if asm is None:
            raise ValueError(f"repair_evidence[{key}].assembly_id {evidence.get('assembly_id')!r} must be one of {sorted(assemblies)}.")
        if evidence.get("service_address_id") != asm.get("service_address_id"):
            raise ValueError(f"repair_evidence[{key}].service_address_id must match assembly {asm.get('assembly_id')!r}.")
    for key, review in (after.get("test_report_reviews") or {}).items():
        report_versions = _versions_of(after.get("test_reports") or {}, "test_report_id",
                                      review.get("test_report_id"), "test_report_version")
        if review.get("test_report_version") not in report_versions:
            raise ValueError(f"test_report_reviews[{key}] must reference an imported report version.")
    for key, review in (after.get("repair_evidence_reviews") or {}).items():
        evidence_versions = _versions_of(after.get("repair_evidence") or {}, "evidence_id",
                                        review.get("evidence_id"), "evidence_version")
        if review.get("evidence_version") not in evidence_versions:
            raise ValueError(f"repair_evidence_reviews[{key}] must reference an imported evidence version.")
    for key, clearance in (after.get("compliance_clearances") or {}).items():
        order_versions = _versions_of(after.get("test_orders") or {}, "test_order_id",
                                     clearance.get("retest_order_id"), "test_order_version")
        report_versions = _versions_of(after.get("test_reports") or {}, "test_report_id",
                                      clearance.get("test_report_id"), "test_report_version")
        if clearance.get("retest_order_version") not in order_versions:
            raise ValueError(f"compliance_clearances[{key}] must cite an existing RETEST order version.")
        if clearance.get("test_report_version") not in report_versions:
            raise ValueError(f"compliance_clearances[{key}] must cite an existing test report version.")
        if clearance.get("assembly_id") != order_versions[clearance.get("retest_order_version")].get("assembly_id"):
            raise ValueError(f"compliance_clearances[{key}].assembly_id must match the cited RETEST order.")


def advance(state: dict, new_time: str) -> dict:
    """Move the city clock forward. No store-level time-driven transition exists."""
    try:
        target = _read_ts(new_time)
    except Exception:
        raise ValueError(f"new_time {new_time!r} is not an ISO 8601 timestamp.")
    data = copy.deepcopy(state)
    current = data.get("current_time")
    if current:
        try:
            if target < _read_ts(current):
                raise ValueError("current_time cannot move backwards.")
        except ValueError:
            raise
        except Exception:
            pass
    data["current_time"] = _fmt_ts(target)
    return data


# ---------------------------------------------------------------------------
# opening state
# ---------------------------------------------------------------------------
def _opening_state() -> dict:
    return {
        "current_time": "2026-09-14T13:00:00+00:00",
        "time_zone": "America/New_York",
        "service_addresses": {
            "SA-4001": {
                "service_address_id": "SA-4001",
                "service_address": "400 Market Street, Brookhaven, OH 44122",
                "street": "400 Market Street",
                "city": "Brookhaven",
                "state": "OH",
                "postal_code": "44122",
                "active": True,
            }
        },
        "testers": {
            "TST-07": {
                "tester_id": "TST-07",
                "name": "Dana Whitfield",
                "active": True,
                "credential_expires_on": "2027-05-31",
            }
        },
        "assemblies": {
            "BF-1042": {
                "assembly_id": "BF-1042",
                "service_address_id": "SA-4001",
                "assembly_type": "RPZ",
                "assembly_size_in": 2.0,
                "test_due_date": "2026-09-30",
                "active": True,
                "compliance_state": "ORDERED",
            }
        },
        "test_orders": {
            "TO-2026-0142#1": {
                "test_order_id": "TO-2026-0142",
                "test_order_version": 1,
                "order_type": "ANNUAL_TEST",
                "assembly_id": "BF-1042",
                "service_address_id": "SA-4001",
                "service_address": "400 Market Street, Brookhaven, OH 44122",
                "assembly_type": "RPZ",
                "assembly_size_in": 2.0,
                "test_due_date": "2026-09-30",
                "issued_at": "2026-09-14T13:00:00Z",
                "status": "ISSUED",
                "effective_status": "ISSUED",
                "recorded_at": "2026-09-14T13:00:00Z",
                "replaces_version": None,
                "superseded_by_version": None,
                "superseded_at": None,
                "basis_test_report_id": None,
                "basis_test_report_version": None,
                "basis_repair_evidence_id": None,
                "basis_repair_evidence_version": None,
                "is_current": True,
                "basis_valid": None,
            }
        },
        "test_reports": {},
        "compliance_notices": {},
        "repair_evidence": {},
        "test_report_reviews": {},
        "repair_evidence_reviews": {},
        "compliance_clearances": {},
        "test_order_seq": 142,
        "notice_seq": 32,
        "clearance_seq": 0,
    }


_VERSION_FIELDS = {
    "test_order_id": "test_order_version",
    "test_report_id": "test_report_version",
    "notice_id": "notice_version",
    "evidence_id": "evidence_version",
}


class BrookhavenWaterCC:
    """City of Brookhaven Water Department cross-connection control console."""

    def __init__(self, config: dict):
        data = dict(config or {})
        if not data:
            data = _opening_state()
        self.config = BrookhavenWaterCCDatabase(**data)
        self._sync_derived()

    # ---------------- clock and calendar ----------------
    def _now(self) -> datetime:
        return _read_ts(self.config.current_time)

    def _now_str(self) -> str:
        return _fmt_ts(self._now())

    def _local(self, dt_utc: datetime) -> datetime:
        name = self.config.time_zone or "America/New_York"
        if ZoneInfo is not None:
            try:
                return dt_utc.astimezone(ZoneInfo(name))
            except Exception:
                if _NY_TZ is not None:
                    return dt_utc.astimezone(_NY_TZ)
        return dt_utc.astimezone(timezone(timedelta(hours=_ny_utc_offset(dt_utc))))

    def _local_date(self, dt_utc: datetime) -> date:
        return self._local(dt_utc).date()

    def _today(self) -> date:
        return self._local_date(self._now())

    # ---------------- lookups ----------------
    def _rows(self, collection: dict, id_field: str, id_value: str) -> list:
        rows = [row for row in collection.values() if getattr(row, id_field) == id_value]
        rows.sort(key=lambda row: getattr(row, _VERSION_FIELDS[id_field]))
        return rows

    def _order_rows(self, order_id: str) -> list:
        return self._rows(self.config.test_orders, "test_order_id", order_id)

    def _report_rows(self, report_id: str) -> list:
        return self._rows(self.config.test_reports, "test_report_id", report_id)

    def _notice_rows(self, notice_id: str) -> list:
        return self._rows(self.config.compliance_notices, "notice_id", notice_id)

    def _evidence_rows(self, evidence_id: str) -> list:
        return self._rows(self.config.repair_evidence, "evidence_id", evidence_id)

    def _current_order_row(self, order_id: str) -> Optional[TestOrder]:
        rows = self._order_rows(order_id)
        if not rows:
            return None
        return rows[-1] if rows[-1].status == "ISSUED" else None

    def _current_report_row(self, report_id: str) -> Optional[TestReport]:
        rows = self._report_rows(report_id)
        if not rows:
            return None
        return rows[-1] if rows[-1].status == "FINAL" else None

    def _current_notice_row(self, notice_id: str) -> Optional[ComplianceNotice]:
        rows = self._notice_rows(notice_id)
        if not rows:
            return None
        return rows[-1] if rows[-1].status == "ISSUED" else None

    def _current_evidence_row(self, evidence_id: str) -> Optional[RepairEvidence]:
        rows = self._evidence_rows(evidence_id)
        if not rows:
            return None
        return rows[-1] if rows[-1].status == "SUBMITTED" else None

    def _order_at(self, order_id: str, version: int) -> Optional[TestOrder]:
        for row in self._order_rows(order_id):
            if row.test_order_version == version:
                return row
        return None

    def _report_at(self, report_id: str, version: int) -> Optional[TestReport]:
        for row in self._report_rows(report_id):
            if row.test_report_version == version:
                return row
        return None

    def _notice_at(self, notice_id: str, version: int) -> Optional[ComplianceNotice]:
        for row in self._notice_rows(notice_id):
            if row.notice_version == version:
                return row
        return None

    def _evidence_at(self, evidence_id: str, version: int) -> Optional[RepairEvidence]:
        for row in self._evidence_rows(evidence_id):
            if row.evidence_version == version:
                return row
        return None

    def _current_order_for(self, assembly_id: str, order_type: str,
                           exclude_id: Optional[str] = None) -> Optional[TestOrder]:
        seen = sorted({row.test_order_id for row in self.config.test_orders.values()})
        for order_id in seen:
            if exclude_id is not None and order_id == exclude_id:
                continue
            current = self._current_order_row(order_id)
            if current is not None and current.assembly_id == assembly_id and current.order_type == order_type:
                return current
        return None

    def _current_notice_for(self, assembly_id: str,
                            service_address_id: Optional[str] = None,
                            exclude_id: Optional[str] = None) -> Optional[ComplianceNotice]:
        seen = sorted({row.notice_id for row in self.config.compliance_notices.values()})
        for notice_id in seen:
            if exclude_id is not None and notice_id == exclude_id:
                continue
            current = self._current_notice_row(notice_id)
            if current is None or current.assembly_id != assembly_id:
                continue
            if service_address_id is not None and current.service_address_id != service_address_id:
                continue
            return current
        return None

    def _report_reviews(self, report_id: str, version: int) -> list:
        rows = [row for row in self.config.test_report_reviews.values()
                if row.test_report_id == report_id and row.test_report_version == version]
        rows.sort(key=lambda row: row.review_version)
        return rows

    def _evidence_reviews(self, evidence_id: str, version: int) -> list:
        rows = [row for row in self.config.repair_evidence_reviews.values()
                if row.evidence_id == evidence_id and row.evidence_version == version]
        rows.sort(key=lambda row: row.review_version)
        return rows

    def _current_report_review(self, report_id: str, version: int) -> Optional[TestReportReview]:
        rows = self._report_reviews(report_id, version)
        return rows[-1] if rows else None

    def _current_evidence_review(self, evidence_id: str, version: int) -> Optional[RepairEvidenceReview]:
        rows = self._evidence_reviews(evidence_id, version)
        return rows[-1] if rows else None

    # ---------------- derived values ----------------
    def _version_meta(self, rows: list, row, ver_field: str, active: tuple) -> tuple:
        version = getattr(row, ver_field)
        versions = [getattr(item, ver_field) for item in rows]
        nxt = min((value for value in versions if value > version), default=None)
        last = rows[-1]
        is_current = getattr(last, ver_field) == version and last.status in active
        return nxt, is_current

    def _notice_staleness(self, notice: ComplianceNotice) -> tuple:
        if notice.test_report_id is None:
            return False, None
        cited = self._report_at(notice.test_report_id, notice.test_report_version or 0)
        if cited is None:
            return True, "REPORT_NOT_FOUND"
        current = self._current_report_row(notice.test_report_id)
        if current is None or current.test_report_version != cited.test_report_version:
            return True, "REPORT_SUPERSEDED"
        review = self._current_report_review(cited.test_report_id, cited.test_report_version)
        if review is None:
            return True, "REPORT_REVIEW_PENDING"
        if review.decision != "ACCEPTED":
            return True, "REPORT_REVIEW_REJECTED"
        return False, None

    def _basis_valid(self, order: TestOrder) -> Optional[bool]:
        if order.order_type != "RETEST":
            return None
        if order.basis_test_report_id and order.basis_test_report_version:
            report = self._report_at(order.basis_test_report_id, order.basis_test_report_version)
            if report is None or report.result != "PASS":
                return False
            current = self._current_report_row(report.test_report_id)
            if current is None or current.test_report_version != report.test_report_version:
                return False
            review = self._current_report_review(report.test_report_id, report.test_report_version)
            return review is not None and review.decision == "ACCEPTED"
        if order.basis_repair_evidence_id and order.basis_repair_evidence_version:
            evidence = self._evidence_at(order.basis_repair_evidence_id, order.basis_repair_evidence_version)
            if evidence is None or not evidence.retest_requested:
                return False
            current = self._current_evidence_row(evidence.evidence_id)
            if current is None or current.evidence_version != evidence.evidence_version:
                return False
            review = self._current_evidence_review(evidence.evidence_id, evidence.evidence_version)
            return review is not None and review.decision == "ACCEPTED"
        return False

    def _clearance_state(self, clearance: ComplianceClearance) -> tuple:
        reasons = []
        order = self._order_at(clearance.retest_order_id, clearance.retest_order_version)
        current_order = self._current_order_row(clearance.retest_order_id)
        if order is None or current_order is None or current_order.test_order_version != clearance.retest_order_version:
            reasons.append("RETEST_ORDER_NOT_CURRENT")
        report = self._report_at(clearance.test_report_id, clearance.test_report_version)
        current_report = self._current_report_row(clearance.test_report_id)
        if report is None or current_report is None or current_report.test_report_version != clearance.test_report_version:
            reasons.append("REPORT_SUPERSEDED")
        else:
            review = self._current_report_review(report.test_report_id, report.test_report_version)
            if review is None:
                reasons.append("REPORT_REVIEW_PENDING")
            elif review.decision != "ACCEPTED":
                reasons.append("REPORT_REVIEW_REJECTED")
        if self._current_notice_for(clearance.assembly_id) is not None:
            reasons.append("NOTICE_ISSUED")
        if reasons:
            return "STALE", reasons[0]
        return "ACTIVE", None

    def _active_clearance(self, assembly_id: str) -> Optional[ComplianceClearance]:
        rows = sorted((row for row in self.config.compliance_clearances.values()
                       if row.assembly_id == assembly_id), key=lambda row: row.clearance_id)
        for row in reversed(rows):
            status, _ = self._clearance_state(row)
            if status == "ACTIVE":
                return row
        return None

    def _latest_clearance(self, assembly_id: str) -> Optional[ComplianceClearance]:
        rows = sorted((row for row in self.config.compliance_clearances.values()
                       if row.assembly_id == assembly_id), key=lambda row: _clearance_number(row.clearance_id))
        return rows[-1] if rows else None

    def _compliance_state(self, assembly: Assembly) -> str:
        if self._active_clearance(assembly.assembly_id) is not None:
            return "COMPLIANT"
        if self._current_notice_for(assembly.assembly_id) is not None:
            return "NOTICE_ISSUED"
        if self._current_order_for(assembly.assembly_id, "RETEST") is not None:
            return "RETEST_ORDERED"
        if self._current_order_for(assembly.assembly_id, "ANNUAL_TEST") is not None:
            return "ORDERED"
        return "COMPLIANT"

    def _sync_derived(self) -> None:
        """Refresh stored derived fields after a successful write."""
        cfg = self.config
        specs = (
            (cfg.test_orders, "test_order_id", "test_order_version", ("ISSUED",), True),
            (cfg.test_reports, "test_report_id", "test_report_version", ("FINAL",), False),
            (cfg.compliance_notices, "notice_id", "notice_version", ("ISSUED",), True),
            (cfg.repair_evidence, "evidence_id", "evidence_version", ("SUBMITTED",), False),
        )
        for collection, id_field, ver_field, active, has_superseded_at in specs:
            groups = {}
            for row in collection.values():
                groups.setdefault(getattr(row, id_field), []).append(row)
            for rows in groups.values():
                rows.sort(key=lambda row: getattr(row, ver_field))
                for index, row in enumerate(rows):
                    nxt = rows[index + 1] if index + 1 < len(rows) else None
                    row.superseded_by_version = getattr(nxt, ver_field) if nxt is not None else None
                    if has_superseded_at:
                        row.superseded_at = nxt.recorded_at if nxt is not None else None
                last = rows[-1]
                for row in rows:
                    is_current = row is last and last.status in active
                    row.is_current = is_current
                    if row.status == "VOID" or row.status == "SUPERSEDED":
                        row.effective_status = row.status
                    elif is_current:
                        row.effective_status = row.status
                    else:
                        row.effective_status = "SUPERSEDED"
        for review in cfg.test_report_reviews.values():
            rows = self._report_reviews(review.test_report_id, review.test_report_version)
            review.is_current = bool(rows) and rows[-1] is review
        for review in cfg.repair_evidence_reviews.values():
            rows = self._evidence_reviews(review.evidence_id, review.evidence_version)
            review.is_current = bool(rows) and rows[-1] is review
        for report in cfg.test_reports.values():
            review = self._current_report_review(report.test_report_id, report.test_report_version)
            report.review_status = review.decision if review is not None else "PENDING"
        for evidence in cfg.repair_evidence.values():
            review = self._current_evidence_review(evidence.evidence_id, evidence.evidence_version)
            evidence.review_status = review.decision if review is not None else "PENDING"
        for order in cfg.test_orders.values():
            order.basis_valid = self._basis_valid(order)
        for notice in cfg.compliance_notices.values():
            stale, reason = self._notice_staleness(notice)
            notice.is_stale = stale
            notice.stale_reason = reason
        for clearance in cfg.compliance_clearances.values():
            status, reason = self._clearance_state(clearance)
            clearance.status = status
            clearance.stale_reason = reason
        for assembly in cfg.assemblies.values():
            assembly.compliance_state = self._compliance_state(assembly)

    # ---------------- serializers ----------------
    def _order_wire(self, order: TestOrder) -> dict:
        return {
            "test_order_id": order.test_order_id,
            "test_order_version": order.test_order_version,
            "order_type": order.order_type,
            "assembly_id": order.assembly_id,
            "service_address_id": order.service_address_id,
            "service_address": order.service_address,
            "assembly_type": order.assembly_type,
            "assembly_size_in": order.assembly_size_in,
            "test_due_date": order.test_due_date,
            "issued_at": order.issued_at,
            "status": order.status,
        }

    def _order_out(self, order: TestOrder) -> dict:
        rows = self._order_rows(order.test_order_id)
        nxt, is_current = self._version_meta(rows, order, "test_order_version", ("ISSUED",))
        superseded_at = None
        if nxt is not None:
            for row in rows:
                if row.test_order_version == nxt:
                    superseded_at = row.recorded_at
                    break
        effective = "VOID" if order.status == "VOID" else ("SUPERSEDED" if not is_current else "ISSUED")
        out = self._order_wire(order)
        out.update({
            "effective_status": effective,
            "recorded_at": order.recorded_at,
            "replaces_version": order.replaces_version,
            "superseded_by_version": nxt,
            "superseded_at": superseded_at,
            "basis_test_report_id": order.basis_test_report_id,
            "basis_test_report_version": order.basis_test_report_version,
            "basis_repair_evidence_id": order.basis_repair_evidence_id,
            "basis_repair_evidence_version": order.basis_repair_evidence_version,
            "is_current": is_current,
            "basis_valid": self._basis_valid(order),
        })
        return out

    def _report_wire(self, report: TestReport) -> dict:
        return {
            "test_report_id": report.test_report_id,
            "test_report_version": report.test_report_version,
            "test_order_id": report.test_order_id,
            "test_order_version": report.test_order_version,
            "assembly_id": report.assembly_id,
            "test_date": report.test_date,
            "tester_id": report.tester_id,
            "check_valve_1_psid": report.check_valve_1_psid,
            "check_valve_2_psid": report.check_valve_2_psid,
            "relief_valve_psid": report.relief_valve_psid,
            "result": report.result,
            "status": report.status,
        }

    def _report_out(self, report: TestReport) -> dict:
        rows = self._report_rows(report.test_report_id)
        nxt, is_current = self._version_meta(rows, report, "test_report_version", ("FINAL",))
        if report.status in ("VOID", "SUPERSEDED"):
            effective = report.status
        else:
            effective = "FINAL" if is_current else "SUPERSEDED"
        review = self._current_report_review(report.test_report_id, report.test_report_version)
        out = self._report_wire(report)
        out.update({
            "effective_status": effective,
            "received_at": report.received_at,
            "superseded_by_version": nxt,
            "is_current": is_current,
            "review_status": review.decision if review is not None else "PENDING",
        })
        return out

    def _notice_wire(self, notice: ComplianceNotice) -> dict:
        return {
            "notice_id": notice.notice_id,
            "notice_version": notice.notice_version,
            "assembly_id": notice.assembly_id,
            "service_address_id": notice.service_address_id,
            "service_address": notice.service_address,
            "notice_type": notice.notice_type,
            "test_report_id": notice.test_report_id,
            "test_report_version": notice.test_report_version,
            "due_date": notice.due_date,
            "issued_at": notice.issued_at,
            "status": notice.status,
        }

    def _notice_out(self, notice: ComplianceNotice) -> dict:
        rows = self._notice_rows(notice.notice_id)
        nxt, is_current = self._version_meta(rows, notice, "notice_version", ("ISSUED",))
        superseded_at = None
        if nxt is not None:
            for row in rows:
                if row.notice_version == nxt:
                    superseded_at = row.recorded_at
                    break
        effective = "VOID" if notice.status == "VOID" else ("SUPERSEDED" if not is_current else "ISSUED")
        stale, reason = self._notice_staleness(notice)
        out = self._notice_wire(notice)
        out.update({
            "effective_status": effective,
            "recorded_at": notice.recorded_at,
            "replaces_version": notice.replaces_version,
            "superseded_by_version": nxt,
            "superseded_at": superseded_at,
            "is_current": is_current,
            "is_stale": stale,
            "stale_reason": reason,
        })
        return out

    def _evidence_wire(self, evidence: RepairEvidence) -> dict:
        return {
            "evidence_id": evidence.evidence_id,
            "evidence_version": evidence.evidence_version,
            "repair_completion_id": evidence.repair_completion_id,
            "repair_completion_version": evidence.repair_completion_version,
            "assembly_id": evidence.assembly_id,
            "service_address_id": evidence.service_address_id,
            "repair_result": evidence.repair_result,
            "retest_requested": evidence.retest_requested,
            "requested_retest_date": evidence.requested_retest_date,
            "status": evidence.status,
        }

    def _evidence_out(self, evidence: RepairEvidence) -> dict:
        rows = self._evidence_rows(evidence.evidence_id)
        nxt, is_current = self._version_meta(rows, evidence, "evidence_version", ("SUBMITTED",))
        if evidence.status in ("VOID", "SUPERSEDED"):
            effective = evidence.status
        else:
            effective = "SUBMITTED" if is_current else "SUPERSEDED"
        review = self._current_evidence_review(evidence.evidence_id, evidence.evidence_version)
        out = self._evidence_wire(evidence)
        out.update({
            "effective_status": effective,
            "received_at": evidence.received_at,
            "superseded_by_version": nxt,
            "is_current": is_current,
            "review_status": review.decision if review is not None else "PENDING",
            "matched_notice_id": evidence.matched_notice_id,
            "matched_notice_version": evidence.matched_notice_version,
        })
        return out

    def _report_review_out(self, review: TestReportReview) -> dict:
        rows = self._report_reviews(review.test_report_id, review.test_report_version)
        return {
            "test_report_id": review.test_report_id,
            "test_report_version": review.test_report_version,
            "review_version": review.review_version,
            "decision": review.decision,
            "reason_codes": list(review.reason_codes),
            "reviewed_at": review.reviewed_at,
            "supersedes_review_version": review.supersedes_review_version,
            "is_current": bool(rows) and rows[-1] is review,
        }

    def _evidence_review_out(self, review: RepairEvidenceReview) -> dict:
        rows = self._evidence_reviews(review.evidence_id, review.evidence_version)
        return {
            "evidence_id": review.evidence_id,
            "evidence_version": review.evidence_version,
            "review_version": review.review_version,
            "decision": review.decision,
            "reason_codes": list(review.reason_codes),
            "reviewed_at": review.reviewed_at,
            "matched_notice_id": review.matched_notice_id,
            "matched_notice_version": review.matched_notice_version,
            "supersedes_review_version": review.supersedes_review_version,
            "is_current": bool(rows) and rows[-1] is review,
        }

    def _clearance_out(self, clearance: ComplianceClearance) -> dict:
        status, reason = self._clearance_state(clearance)
        return {
            "clearance_id": clearance.clearance_id,
            "assembly_id": clearance.assembly_id,
            "retest_order_id": clearance.retest_order_id,
            "retest_order_version": clearance.retest_order_version,
            "test_report_id": clearance.test_report_id,
            "test_report_version": clearance.test_report_version,
            "recorded_at": clearance.recorded_at,
            "status": status,
            "stale_reason": reason,
        }

    # ---------------- id allocation ----------------
    def _next_id(self, prefix: str, seq_attr: str, taken: set) -> str:
        seq = getattr(self.config, seq_attr)
        while True:
            seq += 1
            candidate = f"{prefix}-2026-{seq:04d}"
            if candidate not in taken:
                setattr(self.config, seq_attr, seq)
                return candidate

    # ---------------- pressure validation ----------------
    def _pressure_problems(self, report: TestReport, assembly: Optional[Assembly]) -> List[str]:
        if assembly is None:
            return []
        kind = assembly.assembly_type
        cv1, cv2, relief = report.check_valve_1_psid, report.check_valve_2_psid, report.relief_valve_psid
        if kind == "RPZ":
            if cv1 is None or cv2 is None or relief is None:
                return ["INVALID_PRESSURE"]
        elif kind in ("DCVA", "DCDA"):
            if cv1 is None or cv2 is None or relief is not None:
                return ["INVALID_PRESSURE"]
        else:
            if cv1 is None or relief is None or cv2 is not None:
                return ["INVALID_PRESSURE"]
        for value in (cv1, cv2, relief):
            if value is not None and value < 0:
                return ["INVALID_PRESSURE"]
        if report.result != "PASS":
            return []
        if kind == "RPZ":
            ok = (_dec(cv1) >= Decimal("5.0") and _dec(cv2) >= Decimal("1.0")
                  and _dec(relief) >= Decimal("2.0") and _dec(relief) <= _dec(cv1) - Decimal("2.0"))
        elif kind in ("DCVA", "DCDA"):
            ok = _dec(cv1) >= Decimal("1.0") and _dec(cv2) >= Decimal("1.0")
        else:
            ok = _dec(cv1) >= Decimal("1.0") and _dec(relief) >= Decimal("1.0")
        return [] if ok else ["PASS_THRESHOLD_NOT_MET"]

    def _report_problems(self, report: TestReport) -> List[str]:
        problems: List[str] = []
        assembly = self.config.assemblies.get(report.assembly_id)
        if assembly is None:
            problems.append("ASSEMBLY_MISMATCH")
        order = self._order_at(report.test_order_id, report.test_order_version)
        test_day = None
        try:
            test_day = date.fromisoformat(report.test_date)
        except ValueError:
            problems.append("INVALID_TEST_DATE")
        if order is None:
            problems.append("ORDER_NOT_FOUND")
        else:
            if order.status != "ISSUED":
                problems.append("ORDER_STALE")
            if order.assembly_id != report.assembly_id:
                problems.append("ASSEMBLY_MISMATCH")
            if test_day is not None:
                if test_day > self._today():
                    problems.append("FUTURE_TEST_DATE")
                issued_day = self._local_date(_read_ts(order.issued_at))
                if test_day < issued_day:
                    problems.append("TEST_BEFORE_ORDER")
                if order.superseded_at:
                    if test_day >= self._local_date(_read_ts(order.superseded_at)):
                        problems.append("ORDER_STALE")
        tester = self.config.testers.get(report.tester_id)
        if tester is None or not tester.active:
            problems.append("UNKNOWN_TESTER")
        elif test_day is not None:
            try:
                if test_day > date.fromisoformat(tester.credential_expires_on):
                    problems.append("TESTER_CREDENTIAL_EXPIRED")
            except ValueError:
                problems.append("UNKNOWN_TESTER")
        problems.extend(self._pressure_problems(report, assembly))
        unique: List[str] = []
        for code in problems:
            if code not in unique:
                unique.append(code)
        return unique

    def _evidence_problems(self, evidence: RepairEvidence) -> List[str]:
        problems: List[str] = []
        notice = self._current_notice_for(evidence.assembly_id, evidence.service_address_id)
        if notice is None:
            problems.append("NO_CURRENT_NOTICE")
        else:
            stale, _ = self._notice_staleness(notice)
            if stale:
                problems.append("STALE_NOTICE")
            if notice.assembly_id != evidence.assembly_id or notice.service_address_id != evidence.service_address_id:
                problems.append("ADDRESS_MISMATCH")
        if evidence.retest_requested:
            if not evidence.requested_retest_date:
                problems.append("REQUESTED_DATE_IN_PAST")
            else:
                try:
                    if date.fromisoformat(evidence.requested_retest_date) < self._today():
                        problems.append("REQUESTED_DATE_IN_PAST")
                except ValueError:
                    problems.append("REQUESTED_DATE_IN_PAST")
        unique: List[str] = []
        for code in problems:
            if code not in unique:
                unique.append(code)
        return unique

    # ---------------- basis validation ----------------
    def _check_report_basis(self, report_id: str, version: int, assembly_id: str) -> TestReport:
        report = self._report_at(report_id, version)
        if report is None:
            _refuse("VALIDATION_ERROR", f"Basis test report {report_id} v{version} has not been imported.", "basis_test_report_id")
        current = self._current_report_row(report_id)
        if current is None or current.test_report_version != version:
            _refuse("VALIDATION_ERROR",
                    f"Basis test report {report_id} v{version} is not the current version; "
                    f"current is {None if current is None else current.test_report_version}.",
                    "basis_test_report_id")
        if report.status != "FINAL":
            _refuse("VALIDATION_ERROR", f"Basis test report {report_id} v{version} is not FINAL.", "basis_test_report_id")
        if report.result != "PASS":
            _refuse("VALIDATION_ERROR", f"Basis test report {report_id} v{version} is {report.result}, not PASS.", "basis_test_report_id")
        if report.assembly_id != assembly_id:
            _refuse("VALIDATION_ERROR",
                    f"Basis test report {report_id} v{version} tests assembly {report.assembly_id}, not {assembly_id}.",
                    "basis_test_report_id")
        order = self._order_at(report.test_order_id, report.test_order_version)
        if order is None or order.order_type != "ANNUAL_TEST":
            _refuse("VALIDATION_ERROR",
                    f"Basis test report {report_id} v{version} must cite an ANNUAL_TEST order.",
                    "basis_test_report_id")
        review = self._current_report_review(report_id, version)
        if review is None or review.decision != "ACCEPTED":
            _refuse("VALIDATION_ERROR",
                    f"Basis test report {report_id} v{version} has no current ACCEPTED review.",
                    "basis_test_report_id")
        return report

    def _check_evidence_basis(self, evidence_id: str, version: int, assembly_id: str) -> RepairEvidence:
        evidence = self._evidence_at(evidence_id, version)
        if evidence is None:
            _refuse("VALIDATION_ERROR", f"Basis repair evidence {evidence_id} v{version} has not been imported.",
                    "basis_repair_evidence_id")
        current = self._current_evidence_row(evidence_id)
        if current is None or current.evidence_version != version:
            _refuse("VALIDATION_ERROR",
                    f"Basis repair evidence {evidence_id} v{version} is not the current version.",
                    "basis_repair_evidence_id")
        if evidence.status != "SUBMITTED":
            _refuse("VALIDATION_ERROR", f"Basis repair evidence {evidence_id} v{version} is not SUBMITTED.",
                    "basis_repair_evidence_id")
        if evidence.assembly_id != assembly_id:
            _refuse("VALIDATION_ERROR",
                    f"Basis repair evidence {evidence_id} v{version} is for assembly {evidence.assembly_id}, not {assembly_id}.",
                    "basis_repair_evidence_id")
        if not evidence.retest_requested:
            _refuse("VALIDATION_ERROR",
                    f"Basis repair evidence {evidence_id} v{version} does not request a retest.",
                    "basis_repair_evidence_id")
        review = self._current_evidence_review(evidence_id, version)
        if review is None or review.decision != "ACCEPTED":
            _refuse("VALIDATION_ERROR",
                    f"Basis repair evidence {evidence_id} v{version} has no current ACCEPTED review.",
                    "basis_repair_evidence_id")
        return evidence

    def _resolve_basis(self, assembly_id: str,
                       report_id: Optional[str], report_version: Optional[int],
                       evidence_id: Optional[str], evidence_version: Optional[int]) -> dict:
        if (report_id is None) != (report_version is None):
            _refuse("VALIDATION_ERROR", "basis_test_report_id and basis_test_report_version must be supplied together.",
                    "basis_test_report_version")
        if (evidence_id is None) != (evidence_version is None):
            _refuse("VALIDATION_ERROR",
                    "basis_repair_evidence_id and basis_repair_evidence_version must be supplied together.",
                    "basis_repair_evidence_version")
        if report_id is not None and evidence_id is not None:
            _refuse("VALIDATION_ERROR", "Supply exactly one RETEST basis, not both a report and repair evidence.",
                    "basis_test_report_id")
        basis = {
            "basis_test_report_id": None,
            "basis_test_report_version": None,
            "basis_repair_evidence_id": None,
            "basis_repair_evidence_version": None,
            "requested_retest_date": None,
        }
        if report_id is not None:
            report = self._check_report_basis(report_id, int(report_version), assembly_id)
            basis["basis_test_report_id"] = report.test_report_id
            basis["basis_test_report_version"] = report.test_report_version
        elif evidence_id is not None:
            evidence = self._check_evidence_basis(evidence_id, int(evidence_version), assembly_id)
            basis["basis_repair_evidence_id"] = evidence.evidence_id
            basis["basis_repair_evidence_version"] = evidence.evidence_version
            basis["requested_retest_date"] = evidence.requested_retest_date
        else:
            _refuse("VALIDATION_ERROR",
                    "A RETEST order requires exactly one current accepted basis: a PASS report or accepted repair evidence.",
                    "basis_test_report_id")
        return basis

    # =====================================================================
    # read tools
    # =====================================================================
    @tool
    def list_reference_data(self) -> dict:
        """Return the city reference rows used to issue orders and validate test reports.

        Args:
            None.

        Returns:
            dict with service_addresses (service_address_id, service_address, street, city, state, postal_code,
            active) and testers (tester_id, name, active, credential_expires_on), both sorted by business key.
        """
        addresses = [
            {
                "service_address_id": row.service_address_id,
                "service_address": row.service_address,
                "street": row.street,
                "city": row.city,
                "state": row.state,
                "postal_code": row.postal_code,
                "active": row.active,
            }
            for _, row in sorted(self.config.service_addresses.items())
        ]
        testers = [
            {
                "tester_id": row.tester_id,
                "name": row.name,
                "active": row.active,
                "credential_expires_on": row.credential_expires_on,
            }
            for _, row in sorted(self.config.testers.items())
        ]
        return {"service_addresses": addresses, "testers": testers}

    @tool
    def list_assemblies(self, service_address_id: Optional[str] = None, active: Optional[bool] = None,
                        limit: int = 50, offset: int = 0) -> dict:
        """List the city assembly registry with each assembly's computed compliance state.

        Args:
            service_address_id: Optional service address filter, e.g. SA-4001.
            active: Optional active flag filter; omit to include both active and inactive assemblies.
            limit: Page size, at least 1. Default 50.
            offset: Zero-based page offset. Default 0.

        Returns:
            dict with items (assembly_id, service_address_id, assembly_type, assembly_size_in, test_due_date,
            active, compliance_state), total, limit and offset.
        """
        try:
            addr_filter = _opt_str(service_address_id, "service_address_id")
            active_filter = _opt_bool(active, "active")
            lim, off = _paging(limit, offset)
        except _Refusal as exc:
            return _err(exc)
        rows = []
        for key in sorted(self.config.assemblies):
            row = self.config.assemblies[key]
            if addr_filter is not None and row.service_address_id != addr_filter:
                continue
            if active_filter is not None and row.active != active_filter:
                continue
            rows.append({
                "assembly_id": row.assembly_id,
                "service_address_id": row.service_address_id,
                "assembly_type": row.assembly_type,
                "assembly_size_in": row.assembly_size_in,
                "test_due_date": row.test_due_date,
                "active": row.active,
                "compliance_state": self._compliance_state(row),
            })
        return {"items": rows[off:off + lim], "total": len(rows), "limit": lim, "offset": off}

    @tool
    def get_assembly(self, assembly_id: str) -> dict:
        """Read one registry assembly with its computed compliance state and active clearance.

        Args:
            assembly_id: Registry assembly ID, e.g. BF-1042.

        Returns:
            dict with assembly_id, service_address_id, assembly_type, assembly_size_in, test_due_date, active,
            compliance_state, current_clearance (the ACTIVE clearance object, or null) and latest_clearance
            (the most recently recorded clearance for the assembly, ACTIVE or STALE with its stale_reason,
            or null when none was ever recorded).
        """
        try:
            key = _req_str(assembly_id, "assembly_id")
        except _Refusal as exc:
            return _err(exc)
        row = self.config.assemblies.get(key)
        if row is None:
            return _err(_Refusal("NOT_FOUND", f"Assembly {assembly_id} is not in the registry.", "assembly_id"))
        clearance = self._active_clearance(row.assembly_id)
        latest = self._latest_clearance(row.assembly_id)
        return {
            "assembly_id": row.assembly_id,
            "service_address_id": row.service_address_id,
            "assembly_type": row.assembly_type,
            "assembly_size_in": row.assembly_size_in,
            "test_due_date": row.test_due_date,
            "active": row.active,
            "compliance_state": self._compliance_state(row),
            "current_clearance": self._clearance_out(clearance) if clearance is not None else None,
            "latest_clearance": self._clearance_out(latest) if latest is not None else None,
        }

    @tool
    def list_test_orders(self, assembly_id: Optional[str] = None,
                         order_type: Optional[Literal["ANNUAL_TEST", "RETEST"]] = None,
                         current_only: bool = False, limit: int = 50, offset: int = 0) -> dict:
        """List every exported test-order version, current and historical, for audit and discovery.

        Args:
            assembly_id: Optional assembly filter, e.g. BF-1042.
            order_type: Optional ANNUAL_TEST or RETEST filter.
            current_only: When true, return only the current non-VOID version of each order ID. Default false.
            limit: Page size, at least 1. Default 50.
            offset: Zero-based page offset. Default 0.

        Returns:
            dict with items (all wire fields plus effective_status, recorded_at, replaces_version,
            superseded_by_version, superseded_at, basis fields, is_current, basis_valid), total, limit, offset.
        """
        try:
            asm_filter = _opt_str(assembly_id, "assembly_id")
            type_filter = None if order_type is None else _enum(order_type, "order_type", ("ANNUAL_TEST", "RETEST"))
            only_current = _req_bool(current_only, "current_only")
            lim, off = _paging(limit, offset)
        except _Refusal as exc:
            return _err(exc)
        items = []
        for key in sorted(self.config.test_orders):
            row = self.config.test_orders[key]
            if asm_filter is not None and row.assembly_id != asm_filter:
                continue
            if type_filter is not None and row.order_type != type_filter:
                continue
            out = self._order_out(row)
            if only_current and not out["is_current"]:
                continue
            items.append(out)
        items.sort(key=lambda item: (item["test_order_id"], item["test_order_version"]))
        return {"items": items[off:off + lim], "total": len(items), "limit": lim, "offset": off}

    @tool
    def get_test_order(self, test_order_id: str, test_order_version: Optional[int] = None) -> dict:
        """Read one test-order business ID at a specified or current version with all wire and audit fields.

        Args:
            test_order_id: Business ID, e.g. TO-2026-0142.
            test_order_version: Optional exact integer version; omit for the current non-VOID version, otherwise
                the highest stored version.

        Returns:
            dict with every wire field plus effective_status, recorded_at, replaces_version,
            superseded_by_version, superseded_at, basis fields, is_current and basis_valid.
        """
        try:
            order_id = _req_str(test_order_id, "test_order_id")
            version = _opt_int(test_order_version, "test_order_version")
        except _Refusal as exc:
            return _err(exc)
        rows = self._order_rows(order_id)
        if not rows:
            return _err(_Refusal("NOT_FOUND", f"Test order {test_order_id} has no stored version.", "test_order_id"))
        if version is not None:
            row = self._order_at(order_id, version)
            if row is None:
                return _err(_Refusal("NOT_FOUND",
                                     f"Test order {test_order_id} has no version {version}; "
                                     f"stored versions {[r.test_order_version for r in rows]}.",
                                     "test_order_version"))
        else:
            row = self._current_order_row(order_id) or rows[-1]
        return self._order_out(row)

    @tool
    def list_test_reports(self, assembly_id: Optional[str] = None, test_order_id: Optional[str] = None,
                          result: Optional[Literal["PASS", "FAIL"]] = None, current_only: bool = False,
                          test_date_from: Optional[str] = None, test_date_to: Optional[str] = None,
                          limit: int = 50, offset: int = 0) -> dict:
        """List imported test-report versions, current and historical, with their review status.

        Args:
            assembly_id: Optional assembly filter, e.g. BF-1042.
            test_order_id: Optional cited test-order filter, e.g. TO-2026-0142.
            result: Optional PASS or FAIL filter.
            current_only: When true, return only the current FINAL version of each report ID. Default false.
            test_date_from: Optional inclusive test-date lower bound, YYYY-MM-DD.
            test_date_to: Optional inclusive test-date upper bound, YYYY-MM-DD.
            limit: Page size, at least 1. Default 50.
            offset: Zero-based page offset. Default 0.

        Returns:
            dict with items (all wire fields plus effective_status, received_at, superseded_by_version,
            is_current, review_status), total, limit and offset.
        """
        try:
            asm_filter = _opt_str(assembly_id, "assembly_id")
            order_filter = _opt_str(test_order_id, "test_order_id")
            result_filter = None if result is None else _enum(result, "result", ("PASS", "FAIL"))
            only_current = _req_bool(current_only, "current_only")
            date_from = None if test_date_from is None else _cal_date(test_date_from, "test_date_from")
            date_to = None if test_date_to is None else _cal_date(test_date_to, "test_date_to")
            lim, off = _paging(limit, offset)
        except _Refusal as exc:
            return _err(exc)
        items = []
        for key in sorted(self.config.test_reports):
            row = self.config.test_reports[key]
            if asm_filter is not None and row.assembly_id != asm_filter:
                continue
            if order_filter is not None and row.test_order_id != order_filter:
                continue
            if result_filter is not None and row.result != result_filter:
                continue
            try:
                test_day = date.fromisoformat(row.test_date)
            except ValueError:
                test_day = None
            if date_from is not None and (test_day is None or test_day < date_from):
                continue
            if date_to is not None and (test_day is None or test_day > date_to):
                continue
            out = self._report_out(row)
            if only_current and not out["is_current"]:
                continue
            items.append(out)
        items.sort(key=lambda item: (item["test_report_id"], item["test_report_version"]))
        return {"items": items[off:off + lim], "total": len(items), "limit": lim, "offset": off}

    @tool
    def get_test_report(self, test_report_id: str, test_report_version: Optional[int] = None) -> dict:
        """Read one imported test-report business ID with all wire values and every review version.

        Args:
            test_report_id: Business ID, e.g. TR-2026-0142.
            test_report_version: Optional exact integer version; omit for the current FINAL version, otherwise
                the highest stored version.

        Returns:
            dict with every wire field plus effective_status, received_at, superseded_by_version, is_current,
            review_status, reviews (all review versions) and current_review.
        """
        try:
            report_id = _req_str(test_report_id, "test_report_id")
            version = _opt_int(test_report_version, "test_report_version")
        except _Refusal as exc:
            return _err(exc)
        rows = self._report_rows(report_id)
        if not rows:
            return _err(_Refusal("NOT_FOUND", f"Test report {test_report_id} has no stored version.", "test_report_id"))
        if version is not None:
            row = self._report_at(report_id, version)
            if row is None:
                return _err(_Refusal("NOT_FOUND",
                                     f"Test report {test_report_id} has no version {version}; "
                                     f"stored versions {[r.test_report_version for r in rows]}.",
                                     "test_report_version"))
        else:
            row = self._current_report_row(report_id) or rows[-1]
        out = self._report_out(row)
        reviews = [self._report_review_out(item) for item in self._report_reviews(report_id, row.test_report_version)]
        out["reviews"] = reviews
        out["current_review"] = reviews[-1] if reviews else None
        return out

    @tool
    def list_compliance_notices(self, assembly_id: Optional[str] = None,
                                notice_type: Optional[Literal["TEST_OVERDUE", "TEST_FAILED", "REPAIR_REQUIRED"]] = None,
                                current_only: bool = False, limit: int = 50, offset: int = 0) -> dict:
        """List exported compliance-notice versions, including superseded and void history.

        Args:
            assembly_id: Optional assembly filter, e.g. BF-1042.
            notice_type: Optional TEST_OVERDUE, TEST_FAILED or REPAIR_REQUIRED filter.
            current_only: When true, return only the current non-VOID version of each notice ID. Default false.
            limit: Page size, at least 1. Default 50.
            offset: Zero-based page offset. Default 0.

        Returns:
            dict with items (all wire fields plus effective_status, recorded_at, replaces_version,
            superseded_by_version, superseded_at, is_current, is_stale, stale_reason), total, limit and offset.
        """
        try:
            asm_filter = _opt_str(assembly_id, "assembly_id")
            type_filter = None if notice_type is None else _enum(
                notice_type, "notice_type", ("TEST_OVERDUE", "TEST_FAILED", "REPAIR_REQUIRED"))
            only_current = _req_bool(current_only, "current_only")
            lim, off = _paging(limit, offset)
        except _Refusal as exc:
            return _err(exc)
        items = []
        for key in sorted(self.config.compliance_notices):
            row = self.config.compliance_notices[key]
            if asm_filter is not None and row.assembly_id != asm_filter:
                continue
            if type_filter is not None and row.notice_type != type_filter:
                continue
            out = self._notice_out(row)
            if only_current and not out["is_current"]:
                continue
            items.append(out)
        items.sort(key=lambda item: (item["notice_id"], item["notice_version"]))
        return {"items": items[off:off + lim], "total": len(items), "limit": lim, "offset": off}

    @tool
    def get_compliance_notice(self, notice_id: str, notice_version: Optional[int] = None) -> dict:
        """Read one compliance-notice business ID with full wire values and citation staleness metadata.

        Args:
            notice_id: Business ID, e.g. CN-2026-0033.
            notice_version: Optional exact integer version; omit for the current non-VOID version, otherwise
                the highest stored version.

        Returns:
            dict with every wire field plus effective_status, recorded_at, replaces_version,
            superseded_by_version, superseded_at, is_current, is_stale and stale_reason.
        """
        try:
            key = _req_str(notice_id, "notice_id")
            version = _opt_int(notice_version, "notice_version")
        except _Refusal as exc:
            return _err(exc)
        rows = self._notice_rows(key)
        if not rows:
            return _err(_Refusal("NOT_FOUND", f"Compliance notice {notice_id} has no stored version.", "notice_id"))
        if version is not None:
            row = self._notice_at(key, version)
            if row is None:
                return _err(_Refusal("NOT_FOUND",
                                     f"Compliance notice {notice_id} has no version {version}; "
                                     f"stored versions {[r.notice_version for r in rows]}.",
                                     "notice_version"))
        else:
            row = self._current_notice_row(key) or rows[-1]
        return self._notice_out(row)

    @tool
    def list_repair_evidence(self, assembly_id: Optional[str] = None, current_only: bool = False,
                             limit: int = 50, offset: int = 0) -> dict:
        """List imported repair-evidence versions with review status and matched notice.

        Args:
            assembly_id: Optional assembly filter, e.g. BF-1042.
            current_only: When true, return only the current SUBMITTED version of each evidence ID. Default false.
            limit: Page size, at least 1. Default 50.
            offset: Zero-based page offset. Default 0.

        Returns:
            dict with items (all wire fields plus effective_status, received_at, superseded_by_version,
            is_current, review_status, matched_notice_id, matched_notice_version), total, limit and offset.
        """
        try:
            asm_filter = _opt_str(assembly_id, "assembly_id")
            only_current = _req_bool(current_only, "current_only")
            lim, off = _paging(limit, offset)
        except _Refusal as exc:
            return _err(exc)
        items = []
        for key in sorted(self.config.repair_evidence):
            row = self.config.repair_evidence[key]
            if asm_filter is not None and row.assembly_id != asm_filter:
                continue
            out = self._evidence_out(row)
            if only_current and not out["is_current"]:
                continue
            items.append(out)
        items.sort(key=lambda item: (item["evidence_id"], item["evidence_version"]))
        return {"items": items[off:off + lim], "total": len(items), "limit": lim, "offset": off}

    @tool
    def get_repair_evidence(self, evidence_id: str, evidence_version: Optional[int] = None) -> dict:
        """Read one repair-evidence business ID with all wire values and every review version.

        Args:
            evidence_id: Business ID, e.g. RE-2026-0071.
            evidence_version: Optional exact integer version; omit for the current SUBMITTED version,
                otherwise the highest stored version.

        Returns:
            dict with every wire field plus effective_status, received_at, superseded_by_version, is_current,
            review_status, matched_notice_id, matched_notice_version, reviews and current_review.
        """
        try:
            key = _req_str(evidence_id, "evidence_id")
            version = _opt_int(evidence_version, "evidence_version")
        except _Refusal as exc:
            return _err(exc)
        rows = self._evidence_rows(key)
        if not rows:
            return _err(_Refusal("NOT_FOUND", f"Repair evidence {evidence_id} has no stored version.", "evidence_id"))
        if version is not None:
            row = self._evidence_at(key, version)
            if row is None:
                return _err(_Refusal("NOT_FOUND",
                                     f"Repair evidence {evidence_id} has no version {version}; "
                                     f"stored versions {[r.evidence_version for r in rows]}.",
                                     "evidence_version"))
        else:
            row = self._current_evidence_row(key) or rows[-1]
        out = self._evidence_out(row)
        reviews = [self._evidence_review_out(item) for item in self._evidence_reviews(key, row.evidence_version)]
        out["reviews"] = reviews
        out["current_review"] = reviews[-1] if reviews else None
        return out

    # =====================================================================
    # write tools
    # =====================================================================
    @tool
    def export_test_order(self, order_type: Literal["ANNUAL_TEST", "RETEST"], assembly_id: str,
                          test_due_date: str, void: bool,
                          test_order_id: Optional[str] = None, base_version: Optional[int] = None,
                          corrected_issued_at: Optional[str] = None,
                          basis_test_report_id: Optional[str] = None,
                          basis_test_report_version: Optional[int] = None,
                          basis_repair_evidence_id: Optional[str] = None,
                          basis_repair_evidence_version: Optional[int] = None) -> dict:
        """Issue, correct or void a city test order through the BrookhavenWaterCC to TriCountyBackflow handoff.

        A new order (no test_order_id) is version 1 in ISSUED status issued at the current UTC time; a RETEST is a
        new business ID and requires exactly one current accepted basis. A correction or void requires
        test_order_id plus the current base_version, creates the next version and retires the prior version.

        Args:
            order_type: ANNUAL_TEST or RETEST.
            assembly_id: Registry assembly ID; type, size and address are copied from the registry.
            test_due_date: YYYY-MM-DD in America/New_York; for a new order on or after the local current date, and
                equal to an accepted requested_retest_date when that basis supplies one.
            void: True creates the next version with status VOID and retires the order ID; false issues or corrects
                an ISSUED version. New orders require false.
            test_order_id: Existing business ID to correct or void; omit to issue a new order.
            base_version: Current version of test_order_id being replaced; required with test_order_id.
            corrected_issued_at: ISO 8601 UTC replacement issue time for a correction, at most the current UTC time.
            basis_test_report_id: Current accepted PASS report ID against an ANNUAL_TEST order (RETEST basis).
            basis_test_report_version: Version of basis_test_report_id; required with it.
            basis_repair_evidence_id: Current accepted repair evidence ID with retest_requested=true (RETEST basis).
            basis_repair_evidence_version: Version of basis_repair_evidence_id; required with it.

        Returns:
            The new wire version with exactly test_order_id, test_order_version, order_type, assembly_id,
            service_address_id, service_address, assembly_type, assembly_size_in, test_due_date, issued_at and
            status; refusals leave the database unchanged.
        """
        backup = self.config.model_copy(deep=True)
        try:
            return self._export_test_order(
                order_type, assembly_id, test_due_date, void, test_order_id, base_version,
                corrected_issued_at, basis_test_report_id, basis_test_report_version,
                basis_repair_evidence_id, basis_repair_evidence_version)
        except _Refusal as exc:
            self.config = backup
            return _err(exc)
        except Exception as exc:  # pragma: no cover - defensive atomicity guard
            self.config = backup
            return _err(_Refusal("VALIDATION_ERROR", f"Test order export rejected: {exc}", "test_order_id"))

    def _export_test_order(self, order_type, assembly_id, test_due_date, void, test_order_id, base_version,
                           corrected_issued_at, basis_report_id, basis_report_version,
                           basis_evidence_id, basis_evidence_version) -> dict:
        order_type = _enum(order_type, "order_type", ("ANNUAL_TEST", "RETEST"))
        assembly_key = _req_str(assembly_id, "assembly_id")
        due = _cal_date(test_due_date, "test_due_date")
        void_flag = _req_bool(void, "void")
        existing_id = _opt_str(test_order_id, "test_order_id")
        base = _opt_int(base_version, "base_version")
        corrected = None if corrected_issued_at is None else _tool_ts(corrected_issued_at, "corrected_issued_at")
        report_id = _opt_str(basis_report_id, "basis_test_report_id")
        report_version = _opt_int(basis_report_version, "basis_test_report_version")
        evidence_id = _opt_str(basis_evidence_id, "basis_repair_evidence_id")
        evidence_version = _opt_int(basis_evidence_version, "basis_repair_evidence_version")
        now = self._now()
        now_text = _fmt_ts(now)
        assembly = self.config.assemblies.get(assembly_key)
        if assembly is None:
            _refuse("NOT_FOUND", f"Assembly {assembly_id} is not in the registry.", "assembly_id")
        address = self.config.service_addresses.get(assembly.service_address_id)

        if existing_id is None:
            if base is not None:
                _refuse("VALIDATION_ERROR", "base_version is only valid with test_order_id.", "base_version")
            if corrected is not None:
                _refuse("VALIDATION_ERROR", "corrected_issued_at is only valid for an existing order.", "corrected_issued_at")
            if void_flag:
                _refuse("VALIDATION_ERROR", "A new test order must be issued with void=false.", "void")
            if not assembly.active:
                _refuse("VALIDATION_ERROR", f"Assembly {assembly_key} is inactive and cannot receive a new order.", "assembly_id")
            if address is None or not address.active:
                _refuse("VALIDATION_ERROR",
                        f"Service address {assembly.service_address_id} is missing or inactive.", "assembly_id")
            if due < self._today():
                _refuse("VALIDATION_ERROR",
                        f"test_due_date {due.isoformat()} is before the current local date {self._today().isoformat()}.",
                        "test_due_date")
            if self._current_order_for(assembly_key, order_type) is not None:
                _refuse("CONFLICT",
                        f"Assembly {assembly_key} already has a current non-VOID {order_type} order; "
                        f"correct or void it first.",
                        "assembly_id")
            basis = {
                "basis_test_report_id": None,
                "basis_test_report_version": None,
                "basis_repair_evidence_id": None,
                "basis_repair_evidence_version": None,
            }
            if order_type == "RETEST":
                resolved = self._resolve_basis(assembly_key, report_id, report_version, evidence_id, evidence_version)
                if resolved["requested_retest_date"]:
                    if resolved["requested_retest_date"] != due.isoformat():
                        _refuse("VALIDATION_ERROR",
                                f"test_due_date must equal the accepted requested_retest_date "
                                f"{resolved['requested_retest_date']}.",
                                "test_due_date")
                for key in basis:
                    basis[key] = resolved[key]
            else:
                if report_id is not None or evidence_id is not None:
                    _refuse("VALIDATION_ERROR", "An ANNUAL_TEST order cannot cite a RETEST basis.",
                            "basis_test_report_id")
            taken = {row.test_order_id for row in self.config.test_orders.values()}
            new_id = self._next_id("TO", "test_order_seq", taken)
            row = TestOrder(
                test_order_id=new_id,
                test_order_version=1,
                order_type=order_type,
                assembly_id=assembly.assembly_id,
                service_address_id=assembly.service_address_id,
                service_address=address.service_address,
                assembly_type=assembly.assembly_type,
                assembly_size_in=assembly.assembly_size_in,
                test_due_date=due.isoformat(),
                issued_at=now_text,
                status="ISSUED",
                effective_status="ISSUED",
                recorded_at=now_text,
                replaces_version=None,
                is_current=True,
                **basis,
            )
            self.config.test_orders[f"{new_id}#1"] = row
            self._sync_derived()
            return self._order_wire(row)

        rows = self._order_rows(existing_id)
        if not rows:
            _refuse("NOT_FOUND", f"Test order {existing_id} has no stored version.", "test_order_id")
        if base is None:
            _refuse("VALIDATION_ERROR", "base_version is required when test_order_id is supplied.", "base_version")
        current = rows[-1]
        if current.status == "VOID":
            _refuse("CONFLICT",
                    f"Test order {existing_id} was retired by VOID version {current.test_order_version}; "
                    f"later versions are refused.",
                    "test_order_id")
        if current.test_order_version != base:
            _refuse("VERSION_CONFLICT",
                    f"base_version {base} does not match the current version "
                    f"{current.test_order_version} of {existing_id}.",
                    "base_version")
        if corrected is not None and corrected > now:
            _refuse("VALIDATION_ERROR", "corrected_issued_at cannot be later than the current UTC time.",
                    "corrected_issued_at")
        issued = corrected if corrected is not None else _read_ts(current.issued_at)
        basis = {
            "basis_test_report_id": current.basis_test_report_id,
            "basis_test_report_version": current.basis_test_report_version,
            "basis_repair_evidence_id": current.basis_repair_evidence_id,
            "basis_repair_evidence_version": current.basis_repair_evidence_version,
        }
        if void_flag:
            if report_id is not None or evidence_id is not None:
                _refuse("VALIDATION_ERROR", "A void version cannot carry a new RETEST basis.", "basis_test_report_id")
            if order_type != current.order_type:
                _refuse("VALIDATION_ERROR",
                        f"order_type must stay {current.order_type} on a void version of {existing_id}.",
                        "order_type")
            if assembly_key != current.assembly_id:
                _refuse("VALIDATION_ERROR",
                        f"assembly_id must stay {current.assembly_id} on a void version of {existing_id}.",
                        "assembly_id")
            status = "VOID"
        else:
            if not assembly.active:
                _refuse("VALIDATION_ERROR", f"Assembly {assembly_key} is inactive; only a void version is allowed.",
                        "assembly_id")
            if address is None or not address.active:
                _refuse("VALIDATION_ERROR",
                        f"Service address {assembly.service_address_id} is missing or inactive.", "assembly_id")
            if due < self._local_date(issued):
                _refuse("VALIDATION_ERROR",
                        f"test_due_date {due.isoformat()} is before the local issue date "
                        f"{self._local_date(issued).isoformat()}.",
                        "test_due_date")
            if self._current_order_for(assembly_key, order_type, exclude_id=existing_id) is not None:
                _refuse("CONFLICT",
                        f"Assembly {assembly_key} already has another current {order_type} order; "
                        f"correct or void it first.",
                        "assembly_id")
            if order_type == "RETEST":
                if report_id is not None or evidence_id is not None:
                    resolved = self._resolve_basis(assembly_key, report_id, report_version, evidence_id, evidence_version)
                    for key in basis:
                        basis[key] = resolved[key]
                    if resolved["requested_retest_date"] and resolved["requested_retest_date"] != due.isoformat():
                        _refuse("VALIDATION_ERROR",
                                f"test_due_date must equal the accepted requested_retest_date "
                                f"{resolved['requested_retest_date']}.",
                                "test_due_date")
                elif basis["basis_test_report_id"] or basis["basis_repair_evidence_id"]:
                    self._resolve_basis(assembly_key, basis["basis_test_report_id"],
                                        basis["basis_test_report_version"],
                                        basis["basis_repair_evidence_id"],
                                        basis["basis_repair_evidence_version"])
                else:
                    _refuse("VALIDATION_ERROR",
                            f"RETEST order {existing_id} has no basis; supply a current accepted basis.",
                            "basis_test_report_id")
            else:
                if report_id is not None or evidence_id is not None:
                    _refuse("VALIDATION_ERROR", "An ANNUAL_TEST order cannot cite a RETEST basis.",
                            "basis_test_report_id")
                for key in basis:
                    basis[key] = None
            status = "ISSUED"
        new_version = current.test_order_version + 1
        row = TestOrder(
            test_order_id=existing_id,
            test_order_version=new_version,
            order_type=order_type,
            assembly_id=assembly.assembly_id,
            service_address_id=assembly.service_address_id,
            service_address=address.service_address if address is not None else current.service_address,
            assembly_type=assembly.assembly_type,
            assembly_size_in=assembly.assembly_size_in,
            test_due_date=due.isoformat(),
            issued_at=_fmt_ts(issued),
            status=status,
            effective_status=status,
            recorded_at=now_text,
            replaces_version=current.test_order_version,
            is_current=status == "ISSUED",
            **basis,
        )
        self.config.test_orders[f"{existing_id}#{new_version}"] = row
        self._sync_derived()
        return self._order_wire(row)

    @tool
    def import_test_report(self, test_report_id: str, test_report_version: int, test_order_id: str,
                           test_order_version: int, assembly_id: str, test_date: str, tester_id: str,
                           check_valve_1_psid: float, check_valve_2_psid: Optional[float],
                           relief_valve_psid: Optional[float], result: Literal["PASS", "FAIL"],
                           status: Literal["FINAL", "VOID", "SUPERSEDED"]) -> dict:
        """Receive one TriCountyBackflow test report through the fixed handoff and set its currentness.

        Every wire value is stored unchanged; business validation happens in review_test_report. An exact duplicate
        of the same ID, version and values is refused without a write, a lower unseen version is stored as history,
        and a highest VOID or SUPERSEDED version retires the business ID.

        Args:
            test_report_id: Test report business ID, e.g. TR-2026-0142.
            test_report_version: Integer version starting at 1.
            test_order_id: Cited city test order ID.
            test_order_version: Cited city test order version.
            assembly_id: Tested assembly ID.
            test_date: Test date YYYY-MM-DD in America/New_York.
            tester_id: Roster tester ID, e.g. TST-07.
            check_valve_1_psid: Decimal psid, required for every assembly type.
            check_valve_2_psid: Decimal psid; null only for PVB.
            relief_valve_psid: Decimal psid; RPZ relief opening, or PVB air-inlet opening; null for DCVA/DCDA.
            result: PASS or FAIL.
            status: FINAL, VOID or SUPERSEDED.

        Returns:
            The stored wire object plus received_at, is_current, effective_status and review_status PENDING;
            refusals leave the database unchanged.
        """
        backup = self.config.model_copy(deep=True)
        try:
            return self._import_test_report(
                test_report_id, test_report_version, test_order_id, test_order_version, assembly_id,
                test_date, tester_id, check_valve_1_psid, check_valve_2_psid, relief_valve_psid,
                result, status)
        except _Refusal as exc:
            self.config = backup
            return _err(exc)
        except Exception as exc:  # pragma: no cover - defensive atomicity guard
            self.config = backup
            return _err(_Refusal("VALIDATION_ERROR", f"Test report import rejected: {exc}", "test_report_id"))

    def _import_test_report(self, report_id, version, order_id, order_version, assembly_key, test_day,
                            tester, cv1, cv2, relief, result, status) -> dict:
        report_key = _req_str(report_id, "test_report_id")
        report_version = _req_int(version, "test_report_version")
        if report_version < 1:
            _refuse("VALIDATION_ERROR", "test_report_version must be an integer at least 1.", "test_report_version")
        cited_order = _req_str(order_id, "test_order_id")
        cited_version = _req_int(order_version, "test_order_version")
        if cited_version < 1:
            _refuse("VALIDATION_ERROR", "test_order_version must be an integer at least 1.", "test_order_version")
        assembly_id = _req_str(assembly_key, "assembly_id")
        day = _cal_date(test_day, "test_date").isoformat()
        tester_id = _req_str(tester, "tester_id")
        cv1_value = _req_number(cv1, "check_valve_1_psid")
        cv2_value = _opt_number(cv2, "check_valve_2_psid")
        relief_value = _opt_number(relief, "relief_valve_psid")
        result_value = _enum(result, "result", ("PASS", "FAIL"))
        status_value = _enum(status, "status", ("FINAL", "VOID", "SUPERSEDED"))
        if assembly_id not in self.config.assemblies:
            _refuse("NOT_FOUND", f"Assembly {assembly_id} is not in the registry.", "assembly_id")
        if not self._order_rows(cited_order):
            _refuse("NOT_FOUND", f"Test order {cited_order} does not exist.", "test_order_id")
        if self._order_at(cited_order, cited_version) is None:
            _refuse("NOT_FOUND",
                    f"Test order {cited_order} has no version {cited_version}.", "test_order_version")
        payload = {
            "test_report_id": report_key,
            "test_report_version": report_version,
            "test_order_id": cited_order,
            "test_order_version": cited_version,
            "assembly_id": assembly_id,
            "test_date": day,
            "tester_id": tester_id,
            "check_valve_1_psid": cv1_value,
            "check_valve_2_psid": cv2_value,
            "relief_valve_psid": relief_value,
            "result": result_value,
            "status": status_value,
        }
        existing = self._report_at(report_key, report_version)
        if existing is not None:
            if self._report_wire(existing) == payload:
                _refuse("DUPLICATE_IMPORT",
                        f"Test report {report_key} v{report_version} is already imported with these values; "
                        f"no write occurred.",
                        "test_report_version")
            _refuse("VERSION_CONFLICT",
                    f"Test report {report_key} v{report_version} is already imported with different values; "
                    f"a correction requires the next version.",
                    "test_report_version")
        stored = self._report_rows(report_key)
        if stored and stored[-1].status in ("VOID", "SUPERSEDED"):
            _refuse("CONFLICT",
                    f"Test report {report_key} was retired by {stored[-1].status} version "
                    f"{stored[-1].test_report_version}; later versions are refused.",
                    "test_report_version")
        now_text = self._now_str()
        row = TestReport(received_at=now_text, **payload)
        self.config.test_reports[f"{report_key}#{report_version}"] = row
        self._sync_derived()
        out = self._report_out(row)
        return {
            "test_report_id": out["test_report_id"],
            "test_report_version": out["test_report_version"],
            "test_order_id": out["test_order_id"],
            "test_order_version": out["test_order_version"],
            "assembly_id": out["assembly_id"],
            "test_date": out["test_date"],
            "tester_id": out["tester_id"],
            "check_valve_1_psid": out["check_valve_1_psid"],
            "check_valve_2_psid": out["check_valve_2_psid"],
            "relief_valve_psid": out["relief_valve_psid"],
            "result": out["result"],
            "status": out["status"],
            "received_at": out["received_at"],
            "is_current": out["is_current"],
            "effective_status": out["effective_status"],
            "review_status": out["review_status"],
        }

    @tool
    def review_test_report(self, test_report_id: str, test_report_version: int,
                           decision: Literal["ACCEPTED", "REJECTED"]) -> dict:
        """Record the city review decision on a current FINAL test report.

        ACCEPTED requires the cited order version to have been ISSUED on the test date, a non-future test date, a
        matching assembly, an active credentialed tester, complete non-negative pressures for the assembly type and,
        for a PASS, pressures meeting the type thresholds. REJECTED records the computed reason codes, or
        REVIEWER_REJECTED when no validation failure exists.

        Args:
            test_report_id: Report business ID, e.g. TR-2026-0142.
            test_report_version: Exact report version to review.
            decision: ACCEPTED or REJECTED.

        Returns:
            The review object with test_report_id, test_report_version, review_version, decision, reason_codes,
            reviewed_at, supersedes_review_version and is_current.
        """
        backup = self.config.model_copy(deep=True)
        try:
            return self._review_test_report(test_report_id, test_report_version, decision)
        except _Refusal as exc:
            self.config = backup
            return _err(exc)
        except Exception as exc:  # pragma: no cover - defensive atomicity guard
            self.config = backup
            return _err(_Refusal("VALIDATION_ERROR", f"Test report review rejected: {exc}", "test_report_id"))

    def _review_test_report(self, report_id, version, decision) -> dict:
        key = _req_str(report_id, "test_report_id")
        ver = _req_int(version, "test_report_version")
        verdict = _enum(decision, "decision", ("ACCEPTED", "REJECTED"))
        report = self._report_at(key, ver)
        if report is None:
            _refuse("NOT_FOUND", f"Test report {key} v{ver} has not been imported.", "test_report_id")
        current = self._current_report_row(key)
        if current is None or current.test_report_version != ver:
            _refuse("REPORT_NOT_CURRENT",
                    f"Test report {key} v{ver} is not the current FINAL version and cannot be reviewed.",
                    "test_report_version")
        problems = self._report_problems(report)
        if verdict == "ACCEPTED" and problems:
            _refuse("REPORT_VALIDATION_FAILED",
                    f"Test report {key} v{ver} cannot be accepted: {', '.join(problems)}.",
                    "decision")
        codes = problems if problems else (["REVIEWER_REJECTED"] if verdict == "REJECTED" else [])
        prior = self._current_report_review(key, ver)
        review_version = (prior.review_version + 1) if prior is not None else 1
        now_text = self._now_str()
        review = TestReportReview(
            test_report_id=key,
            test_report_version=ver,
            review_version=review_version,
            decision=verdict,
            reason_codes=codes,
            reviewed_at=now_text,
            supersedes_review_version=prior.review_version if prior is not None else None,
            is_current=True,
        )
        self.config.test_report_reviews[f"{key}#{ver}#r{review_version}"] = review
        self._sync_derived()
        return self._report_review_out(review)

    @tool
    def export_compliance_notice(self, assembly_id: str,
                                 notice_type: Literal["TEST_OVERDUE", "TEST_FAILED", "REPAIR_REQUIRED"],
                                 due_date: str, void: bool,
                                 notice_id: Optional[str] = None, base_version: Optional[int] = None,
                                 test_report_id: Optional[str] = None,
                                 test_report_version: Optional[int] = None,
                                 corrected_issued_at: Optional[str] = None) -> dict:
        """Issue, correct or void a city compliance notice through the BrookhavenWaterCC to MarketStreetProperties handoff.

        A new notice is version 1 in ISSUED status issued at the current UTC time, with at most one current non-VOID
        notice per assembly and address. TEST_FAILED requires a current ACCEPTED FAIL report citation; TEST_OVERDUE
        requires a past assembly due date, null citation and no active clearance; REPAIR_REQUIRED cites a current
        accepted FAIL report or rests on a current REJECTED repair-evidence review.

        Args:
            assembly_id: Registry assembly ID, e.g. BF-1042.
            notice_type: TEST_OVERDUE, TEST_FAILED or REPAIR_REQUIRED.
            due_date: YYYY-MM-DD in America/New_York, on or after the local issue date of the version.
            void: True creates the next version with status VOID and retires the notice ID; false issues or corrects
                an ISSUED version. New notices require false.
            notice_id: Existing business ID to correct or void; omit to issue a new notice.
            base_version: Current version of notice_id being replaced; required with notice_id.
            test_report_id: Cited current report ID; required for TEST_FAILED, optional for REPAIR_REQUIRED,
                null for TEST_OVERDUE.
            test_report_version: Version of test_report_id; required with it.
            corrected_issued_at: ISO 8601 UTC replacement issue time for a correction, at most the current UTC time.

        Returns:
            The new wire version with exactly notice_id, notice_version, assembly_id, service_address_id,
            service_address, notice_type, test_report_id, test_report_version, due_date, issued_at and status;
            refusals leave the database unchanged.
        """
        backup = self.config.model_copy(deep=True)
        try:
            return self._export_compliance_notice(
                assembly_id, notice_type, due_date, void, notice_id, base_version, test_report_id,
                test_report_version, corrected_issued_at)
        except _Refusal as exc:
            self.config = backup
            return _err(exc)
        except Exception as exc:  # pragma: no cover - defensive atomicity guard
            self.config = backup
            return _err(_Refusal("VALIDATION_ERROR", f"Compliance notice export rejected: {exc}", "notice_id"))

    def _export_compliance_notice(self, assembly_key, notice_type, due_date, void, notice_id, base_version,
                                  report_id, report_version, corrected_issued_at) -> dict:
        assembly_id = _req_str(assembly_key, "assembly_id")
        kind = _enum(notice_type, "notice_type", ("TEST_OVERDUE", "TEST_FAILED", "REPAIR_REQUIRED"))
        due = _cal_date(due_date, "due_date")
        void_flag = _req_bool(void, "void")
        existing_id = _opt_str(notice_id, "notice_id")
        base = _opt_int(base_version, "base_version")
        cited_id = _opt_str(report_id, "test_report_id")
        cited_version = _opt_int(report_version, "test_report_version")
        corrected = None if corrected_issued_at is None else _tool_ts(corrected_issued_at, "corrected_issued_at")
        if (cited_id is None) != (cited_version is None):
            _refuse("VALIDATION_ERROR",
                    "test_report_id and test_report_version must be supplied together or both left null.",
                    "test_report_version")
        now = self._now()
        now_text = _fmt_ts(now)
        assembly = self.config.assemblies.get(assembly_id)
        if assembly is None:
            _refuse("NOT_FOUND", f"Assembly {assembly_id} is not in the registry.", "assembly_id")
        address = self.config.service_addresses.get(assembly.service_address_id)

        if existing_id is None:
            if base is not None:
                _refuse("VALIDATION_ERROR", "base_version is only valid with notice_id.", "base_version")
            if corrected is not None:
                _refuse("VALIDATION_ERROR", "corrected_issued_at is only valid for an existing notice.",
                        "corrected_issued_at")
            if void_flag:
                _refuse("VALIDATION_ERROR", "A new compliance notice must be issued with void=false.", "void")
            if not assembly.active:
                _refuse("VALIDATION_ERROR", f"Assembly {assembly_id} is inactive and cannot receive a new notice.",
                        "assembly_id")
            if address is None or not address.active:
                _refuse("VALIDATION_ERROR",
                        f"Service address {assembly.service_address_id} is missing or inactive.", "assembly_id")
            if due < self._today():
                _refuse("VALIDATION_ERROR",
                        f"due_date {due.isoformat()} is before the local issue date {self._today().isoformat()}.",
                        "due_date")
            if self._current_notice_for(assembly_id, assembly.service_address_id) is not None:
                _refuse("CONFLICT",
                        f"Assembly {assembly_id} already has a current non-VOID notice; correct or void it first.",
                        "assembly_id")
            citation = self._notice_citation(kind, assembly_id, cited_id, cited_version)
            taken = {row.notice_id for row in self.config.compliance_notices.values()}
            new_id = self._next_id("CN", "notice_seq", taken)
            row = ComplianceNotice(
                notice_id=new_id,
                notice_version=1,
                assembly_id=assembly.assembly_id,
                service_address_id=assembly.service_address_id,
                service_address=address.service_address,
                notice_type=kind,
                test_report_id=citation[0],
                test_report_version=citation[1],
                due_date=due.isoformat(),
                issued_at=now_text,
                status="ISSUED",
                effective_status="ISSUED",
                recorded_at=now_text,
                replaces_version=None,
                is_current=True,
            )
            self.config.compliance_notices[f"{new_id}#1"] = row
            self._sync_derived()
            return self._notice_wire(row)

        rows = self._notice_rows(existing_id)
        if not rows:
            _refuse("NOT_FOUND", f"Compliance notice {existing_id} has no stored version.", "notice_id")
        if base is None:
            _refuse("VALIDATION_ERROR", "base_version is required when notice_id is supplied.", "base_version")
        current = rows[-1]
        if current.status == "VOID":
            _refuse("CONFLICT",
                    f"Compliance notice {existing_id} was retired by VOID version {current.notice_version}; "
                    f"later versions are refused.",
                    "notice_id")
        if current.notice_version != base:
            _refuse("VERSION_CONFLICT",
                    f"base_version {base} does not match the current version "
                    f"{current.notice_version} of {existing_id}.",
                    "base_version")
        if corrected is not None and corrected > now:
            _refuse("VALIDATION_ERROR", "corrected_issued_at cannot be later than the current UTC time.",
                    "corrected_issued_at")
        issued = corrected if corrected is not None else _read_ts(current.issued_at)
        if void_flag:
            if kind != current.notice_type:
                _refuse("VALIDATION_ERROR",
                        f"notice_type must stay {current.notice_type} on a void version of {existing_id}.",
                        "notice_type")
            if assembly_id != current.assembly_id:
                _refuse("VALIDATION_ERROR",
                        f"assembly_id must stay {current.assembly_id} on a void version of {existing_id}.",
                        "assembly_id")
            status = "VOID"
            citation_id = cited_id if cited_id is not None else current.test_report_id
            citation_version = cited_version if cited_id is not None else current.test_report_version
            if kind == "TEST_OVERDUE":
                citation_id, citation_version = None, None
        else:
            if not assembly.active:
                _refuse("VALIDATION_ERROR", f"Assembly {assembly_id} is inactive; only a void version is allowed.",
                        "assembly_id")
            if address is None or not address.active:
                _refuse("VALIDATION_ERROR",
                        f"Service address {assembly.service_address_id} is missing or inactive.", "assembly_id")
            if due < self._local_date(issued):
                _refuse("VALIDATION_ERROR",
                        f"due_date {due.isoformat()} is before the local issue date "
                        f"{self._local_date(issued).isoformat()}.",
                        "due_date")
            if self._current_notice_for(assembly_id, assembly.service_address_id,
                                        exclude_id=existing_id) is not None:
                _refuse("CONFLICT",
                        f"Assembly {assembly_id} already has a current non-VOID notice; correct or void it first.",
                        "assembly_id")
            citation_id, citation_version = self._notice_citation(kind, assembly_id, cited_id, cited_version)
            status = "ISSUED"
        new_version = current.notice_version + 1
        row = ComplianceNotice(
            notice_id=existing_id,
            notice_version=new_version,
            assembly_id=assembly.assembly_id,
            service_address_id=assembly.service_address_id,
            service_address=address.service_address if address is not None else current.service_address,
            notice_type=kind,
            test_report_id=citation_id,
            test_report_version=citation_version,
            due_date=due.isoformat(),
            issued_at=_fmt_ts(issued),
            status=status,
            effective_status=status,
            recorded_at=now_text,
            replaces_version=current.notice_version,
            is_current=status == "ISSUED",
        )
        self.config.compliance_notices[f"{existing_id}#{new_version}"] = row
        self._sync_derived()
        return self._notice_wire(row)

    def _notice_citation(self, kind: str, assembly_id: str,
                         cited_id: Optional[str], cited_version: Optional[int]) -> tuple:
        if kind == "TEST_OVERDUE":
            if cited_id is not None:
                _refuse("VALIDATION_ERROR", "A TEST_OVERDUE notice must not cite a test report.", "test_report_id")
            assembly = self.config.assemblies[assembly_id]
            if self._today() <= date.fromisoformat(assembly.test_due_date):
                _refuse("VALIDATION_ERROR",
                        f"Assembly {assembly_id} is not overdue: its due date {assembly.test_due_date} has not passed.",
                        "notice_type")
            if self._active_clearance(assembly_id) is not None:
                _refuse("VALIDATION_ERROR",
                        f"Assembly {assembly_id} already holds an ACTIVE compliance clearance.", "notice_type")
            return None, None
        if kind == "TEST_FAILED":
            if cited_id is None:
                _refuse("VALIDATION_ERROR", "A TEST_FAILED notice must cite a current FAIL test report.",
                        "test_report_id")
            self._require_accepted_fail_report(cited_id, int(cited_version), assembly_id)
            return cited_id, int(cited_version)
        if cited_id is not None:
            self._require_accepted_fail_report(cited_id, int(cited_version), assembly_id)
            return cited_id, int(cited_version)
        has_rejected = False
        for evidence in self.config.repair_evidence.values():
            if evidence.assembly_id != assembly_id:
                continue
            current = self._current_evidence_row(evidence.evidence_id)
            if current is None or current.evidence_version != evidence.evidence_version:
                continue
            review = self._current_evidence_review(evidence.evidence_id, evidence.evidence_version)
            if review is not None and review.decision == "REJECTED":
                has_rejected = True
                break
        if not has_rejected:
            _refuse("VALIDATION_ERROR",
                    f"A REPAIR_REQUIRED notice for {assembly_id} requires a current ACCEPTED FAIL report citation "
                    f"or a current REJECTED repair-evidence review.",
                    "test_report_id")
        return None, None

    def _require_accepted_fail_report(self, report_id: str, version: int, assembly_id: str) -> TestReport:
        report = self._report_at(report_id, version)
        if report is None:
            _refuse("NOT_FOUND", f"Test report {report_id} v{version} has not been imported.", "test_report_id")
        current = self._current_report_row(report_id)
        if current is None or current.test_report_version != version:
            _refuse("VALIDATION_ERROR",
                    f"Test report {report_id} v{version} is not the current version.", "test_report_id")
        if report.assembly_id != assembly_id:
            _refuse("VALIDATION_ERROR",
                    f"Test report {report_id} v{version} tests assembly {report.assembly_id}, not {assembly_id}.",
                    "test_report_id")
        if report.result != "FAIL":
            _refuse("VALIDATION_ERROR",
                    f"Test report {report_id} v{version} result is {report.result}; the notice requires FAIL.",
                    "test_report_id")
        review = self._current_report_review(report_id, version)
        if review is None or review.decision != "ACCEPTED":
            _refuse("VALIDATION_ERROR",
                    f"Test report {report_id} v{version} has no current ACCEPTED review.", "test_report_id")
        cited_order = self._order_at(report.test_order_id, report.test_order_version)
        if cited_order is not None and cited_order.order_type == "RETEST":
            current_cited = self._current_order_row(cited_order.test_order_id)
            if (current_cited is not None
                    and current_cited.test_order_version == cited_order.test_order_version
                    and not self._basis_valid(cited_order)):
                _refuse("VALIDATION_ERROR",
                        f"Test report {report_id} v{version} cites RETEST order {cited_order.test_order_id} "
                        f"v{cited_order.test_order_version}, whose accepted basis is no longer valid "
                        f"(ORDER_BASIS_INVALID); correct or void that RETEST order before citing this report.",
                        "test_report_id")
        return report

    @tool
    def import_repair_evidence(self, evidence_id: str, evidence_version: int, repair_completion_id: str,
                               repair_completion_version: int, assembly_id: str, service_address_id: str,
                               repair_result: Literal["REPAIRED", "REPLACED"], retest_requested: bool,
                               requested_retest_date: Optional[str],
                               status: Literal["SUBMITTED", "VOID", "SUPERSEDED"]) -> dict:
        """Receive one MarketStreetProperties repair-evidence wire through the fixed handoff.

        Every wire value is stored unchanged, including the cited repair_completion_id and version that the city
        cannot independently verify. An exact duplicate of the same ID, version and values is refused without a
        write; a lower unseen version is stored as history; a highest VOID or SUPERSEDED version retires the ID.
        Acceptance into a compliance decision happens only in review_repair_evidence.

        Args:
            evidence_id: Repair evidence business ID, e.g. RE-2026-0071.
            evidence_version: Integer version starting at 1.
            repair_completion_id: Peer repair completion ID as cited.
            repair_completion_version: Peer repair completion version as cited.
            assembly_id: Repaired assembly ID.
            service_address_id: Service address ID; must match the assembly.
            repair_result: REPAIRED or REPLACED.
            retest_requested: True when a retest is requested.
            requested_retest_date: YYYY-MM-DD in America/New_York; required when retest_requested is true and
                null when false.
            status: SUBMITTED, VOID or SUPERSEDED.

        Returns:
            The stored wire object plus received_at, is_current, effective_status, review_status PENDING,
            matched_notice_id and matched_notice_version; refusals leave the database unchanged.
        """
        backup = self.config.model_copy(deep=True)
        try:
            return self._import_repair_evidence(
                evidence_id, evidence_version, repair_completion_id, repair_completion_version, assembly_id,
                service_address_id, repair_result, retest_requested, requested_retest_date, status)
        except _Refusal as exc:
            self.config = backup
            return _err(exc)
        except Exception as exc:  # pragma: no cover - defensive atomicity guard
            self.config = backup
            return _err(_Refusal("VALIDATION_ERROR", f"Repair evidence import rejected: {exc}", "evidence_id"))

    def _import_repair_evidence(self, evidence_key, version, completion_id, completion_version, assembly_key,
                                address_key, result, retest, requested_date, status) -> dict:
        key = _req_str(evidence_key, "evidence_id")
        ver = _req_int(version, "evidence_version")
        if ver < 1:
            _refuse("VALIDATION_ERROR", "evidence_version must be an integer at least 1.", "evidence_version")
        cited_completion = _req_str(completion_id, "repair_completion_id")
        cited_completion_version = _req_int(completion_version, "repair_completion_version")
        if cited_completion_version < 1:
            _refuse("VALIDATION_ERROR", "repair_completion_version must be an integer at least 1.",
                    "repair_completion_version")
        assembly_id = _req_str(assembly_key, "assembly_id")
        address_id = _req_str(address_key, "service_address_id")
        result_value = _enum(result, "repair_result", ("REPAIRED", "REPLACED"))
        retest_flag = _req_bool(retest, "retest_requested")
        status_value = _enum(status, "status", ("SUBMITTED", "VOID", "SUPERSEDED"))
        assembly = self.config.assemblies.get(assembly_id)
        if assembly is None:
            _refuse("NOT_FOUND", f"Assembly {assembly_id} is not in the registry.", "assembly_id")
        if address_id not in self.config.service_addresses:
            _refuse("NOT_FOUND", f"Service address {address_id} is not in the registry.", "service_address_id")
        if assembly.service_address_id != address_id:
            _refuse("VALIDATION_ERROR",
                    f"Assembly {assembly_id} is at service address {assembly.service_address_id}, not {address_id}.",
                    "service_address_id")
        if retest_flag:
            if requested_date is None:
                _refuse("VALIDATION_ERROR",
                        "requested_retest_date is required when retest_requested is true.", "requested_retest_date")
            day = _cal_date(requested_date, "requested_retest_date").isoformat()
        else:
            if requested_date is not None:
                _refuse("VALIDATION_ERROR",
                        "requested_retest_date must be null when retest_requested is false.", "requested_retest_date")
            day = None
        payload = {
            "evidence_id": key,
            "evidence_version": ver,
            "repair_completion_id": cited_completion,
            "repair_completion_version": cited_completion_version,
            "assembly_id": assembly_id,
            "service_address_id": address_id,
            "repair_result": result_value,
            "retest_requested": retest_flag,
            "requested_retest_date": day,
            "status": status_value,
        }
        existing = self._evidence_at(key, ver)
        if existing is not None:
            if self._evidence_wire(existing) == payload:
                _refuse("DUPLICATE_IMPORT",
                        f"Repair evidence {key} v{ver} is already imported with these values; no write occurred.",
                        "evidence_version")
            _refuse("VERSION_CONFLICT",
                    f"Repair evidence {key} v{ver} is already imported with different values; "
                    f"a correction requires the next version.",
                    "evidence_version")
        stored = self._evidence_rows(key)
        if stored and stored[-1].status in ("VOID", "SUPERSEDED"):
            _refuse("CONFLICT",
                    f"Repair evidence {key} was retired by {stored[-1].status} version "
                    f"{stored[-1].evidence_version}; later versions are refused.",
                    "evidence_version")
        row = RepairEvidence(received_at=self._now_str(), matched_notice_id=None,
                             matched_notice_version=None, **payload)
        self.config.repair_evidence[f"{key}#{ver}"] = row
        self._sync_derived()
        out = self._evidence_out(row)
        return {
            "evidence_id": out["evidence_id"],
            "evidence_version": out["evidence_version"],
            "repair_completion_id": out["repair_completion_id"],
            "repair_completion_version": out["repair_completion_version"],
            "assembly_id": out["assembly_id"],
            "service_address_id": out["service_address_id"],
            "repair_result": out["repair_result"],
            "retest_requested": out["retest_requested"],
            "requested_retest_date": out["requested_retest_date"],
            "status": out["status"],
            "received_at": out["received_at"],
            "is_current": out["is_current"],
            "effective_status": out["effective_status"],
            "review_status": out["review_status"],
            "matched_notice_id": out["matched_notice_id"],
            "matched_notice_version": out["matched_notice_version"],
        }

    @tool
    def review_repair_evidence(self, evidence_id: str, evidence_version: int,
                               decision: Literal["ACCEPTED", "REJECTED"]) -> dict:
        """Record the city review decision on current repair evidence.

        ACCEPTED requires a current non-VOID, non-stale compliance notice for the same assembly and service
        address and a requested retest date that is null or not in the past; the matched notice ID and version are
        recorded. REJECTED records the computed reason codes, or REVIEWER_REJECTED when no validation failure exists.
        A later review that is not ACCEPTED makes any RETEST order citing this evidence invalid until corrected.

        Args:
            evidence_id: Repair evidence business ID, e.g. RE-2026-0071.
            evidence_version: Exact evidence version to review.
            decision: ACCEPTED or REJECTED.

        Returns:
            The review object with evidence_id, evidence_version, review_version, decision, reason_codes,
            reviewed_at, matched_notice_id, matched_notice_version, supersedes_review_version and is_current.
        """
        backup = self.config.model_copy(deep=True)
        try:
            return self._review_repair_evidence(evidence_id, evidence_version, decision)
        except _Refusal as exc:
            self.config = backup
            return _err(exc)
        except Exception as exc:  # pragma: no cover - defensive atomicity guard
            self.config = backup
            return _err(_Refusal("VALIDATION_ERROR", f"Repair evidence review rejected: {exc}", "evidence_id"))

    def _review_repair_evidence(self, evidence_key, version, decision) -> dict:
        key = _req_str(evidence_key, "evidence_id")
        ver = _req_int(version, "evidence_version")
        verdict = _enum(decision, "decision", ("ACCEPTED", "REJECTED"))
        evidence = self._evidence_at(key, ver)
        if evidence is None:
            _refuse("NOT_FOUND", f"Repair evidence {key} v{ver} has not been imported.", "evidence_id")
        current = self._current_evidence_row(key)
        if current is None or current.evidence_version != ver:
            _refuse("EVIDENCE_NOT_CURRENT",
                    f"Repair evidence {key} v{ver} is not the current SUBMITTED version and cannot be reviewed.",
                    "evidence_version")
        problems = self._evidence_problems(evidence)
        if verdict == "ACCEPTED" and problems:
            _refuse("REPAIR_EVIDENCE_VALIDATION_FAILED",
                    f"Repair evidence {key} v{ver} cannot be accepted: {', '.join(problems)}.",
                    "decision")
        notice = self._current_notice_for(evidence.assembly_id, evidence.service_address_id)
        matched_id = None
        matched_version = None
        if verdict == "ACCEPTED" and notice is not None:
            matched_id = notice.notice_id
            matched_version = notice.notice_version
        codes = problems if problems else (["REVIEWER_REJECTED"] if verdict == "REJECTED" else [])
        prior = self._current_evidence_review(key, ver)
        review_version = (prior.review_version + 1) if prior is not None else 1
        review = RepairEvidenceReview(
            evidence_id=key,
            evidence_version=ver,
            review_version=review_version,
            decision=verdict,
            reason_codes=codes,
            reviewed_at=self._now_str(),
            matched_notice_id=matched_id,
            matched_notice_version=matched_version,
            supersedes_review_version=prior.review_version if prior is not None else None,
            is_current=True,
        )
        self.config.repair_evidence_reviews[f"{key}#{ver}#r{review_version}"] = review
        evidence.matched_notice_id = matched_id
        evidence.matched_notice_version = matched_version
        self._sync_derived()
        return self._evidence_review_out(review)

    @tool
    def record_compliance_clearance(self, assembly_id: str, retest_order_id: str, retest_order_version: int,
                                    test_report_id: str, test_report_version: int) -> dict:
        """Record city compliance clearance after a passing retest, which never clears compliance by itself.

        All preconditions are required: the assembly is active, the cited order is its current non-VOID RETEST
        order with a valid basis, the cited report is a current FINAL PASS report for the same assembly that cites
        that exact order version and holds a current ACCEPTED review, no current non-VOID notice exists, and no
        ACTIVE clearance already exists.

        Args:
            assembly_id: Assembly to clear, e.g. BF-1042.
            retest_order_id: Current RETEST order ID to cite, e.g. TO-2026-0143.
            retest_order_version: Exact RETEST order version to cite.
            test_report_id: Current PASS report ID to cite.
            test_report_version: Exact PASS report version to cite.

        Returns:
            The clearance object with clearance_id, assembly_id, retest_order_id, retest_order_version,
            test_report_id, test_report_version, recorded_at, status and stale_reason.
        """
        backup = self.config.model_copy(deep=True)
        try:
            return self._record_compliance_clearance(
                assembly_id, retest_order_id, retest_order_version, test_report_id, test_report_version)
        except _Refusal as exc:
            self.config = backup
            return _err(exc)
        except Exception as exc:  # pragma: no cover - defensive atomicity guard
            self.config = backup
            return _err(_Refusal("VALIDATION_ERROR", f"Compliance clearance rejected: {exc}", "test_report_id"))

    def _record_compliance_clearance(self, assembly_key, order_id, order_version, report_id, report_version) -> dict:
        assembly_id = _req_str(assembly_key, "assembly_id")
        retest_id = _req_str(order_id, "retest_order_id")
        retest_version = _req_int(order_version, "retest_order_version")
        report_key = _req_str(report_id, "test_report_id")
        report_ver = _req_int(report_version, "test_report_version")
        assembly = self.config.assemblies.get(assembly_id)
        if assembly is None:
            _refuse("NOT_FOUND", f"Assembly {assembly_id} is not in the registry.", "assembly_id")
        if not assembly.active:
            _refuse("VALIDATION_ERROR", f"Assembly {assembly_id} is inactive and cannot be cleared.", "assembly_id")
        if self._active_clearance(assembly_id) is not None:
            _refuse("ALREADY_COMPLIANT",
                    f"Assembly {assembly_id} already holds an ACTIVE compliance clearance.", "assembly_id")
        order = self._order_at(retest_id, retest_version)
        if order is None:
            _refuse("NOT_FOUND", f"Test order {retest_id} v{retest_version} does not exist.", "retest_order_id")
        current_order = self._current_order_row(retest_id)
        if current_order is None or current_order.test_order_version != retest_version:
            _refuse("VALIDATION_ERROR",
                    f"Test order {retest_id} v{retest_version} is not the current non-VOID version.",
                    "retest_order_version")
        if order.order_type != "RETEST":
            _refuse("VALIDATION_ERROR",
                    f"Test order {retest_id} v{retest_version} is {order.order_type}, not RETEST.", "retest_order_id")
        if order.assembly_id != assembly_id:
            _refuse("VALIDATION_ERROR",
                    f"Test order {retest_id} v{retest_version} authorizes assembly {order.assembly_id}, not {assembly_id}.",
                    "assembly_id")
        if not self._basis_valid(order):
            _refuse("VALIDATION_ERROR",
                    f"Test order {retest_id} v{retest_version} has no valid current accepted basis.",
                    "retest_order_id")
        report = self._report_at(report_key, report_ver)
        if report is None:
            _refuse("NOT_FOUND", f"Test report {report_key} v{report_ver} does not exist.", "test_report_id")
        current_report = self._current_report_row(report_key)
        if current_report is None or current_report.test_report_version != report_ver:
            _refuse("VALIDATION_ERROR",
                    f"Test report {report_key} v{report_ver} is not the current FINAL version.", "test_report_version")
        if report.result != "PASS":
            _refuse("VALIDATION_ERROR",
                    f"Test report {report_key} v{report_ver} result is {report.result}, not PASS.", "test_report_id")
        if report.assembly_id != assembly_id:
            _refuse("VALIDATION_ERROR",
                    f"Test report {report_key} v{report_ver} tests assembly {report.assembly_id}, not {assembly_id}.",
                    "test_report_id")
        if report.test_order_id != retest_id or report.test_order_version != retest_version:
            _refuse("VALIDATION_ERROR",
                    f"Test report {report_key} v{report_ver} cites {report.test_order_id} "
                    f"v{report.test_order_version}, not {retest_id} v{retest_version}.",
                    "test_report_id")
        review = self._current_report_review(report_key, report_ver)
        if review is None or review.decision != "ACCEPTED":
            _refuse("VALIDATION_ERROR",
                    f"Test report {report_key} v{report_ver} has no current ACCEPTED review.", "test_report_id")
        notice = self._current_notice_for(assembly_id)
        if notice is not None:
            _refuse("NOTICE_OPEN",
                    f"Assembly {assembly_id} still has current notice {notice.notice_id} "
                    f"v{notice.notice_version}; void it through export_compliance_notice first.",
                    "assembly_id")
        taken = {row.clearance_id for row in self.config.compliance_clearances.values()}
        clearance_id = self._next_id("CL", "clearance_seq", taken)
        row = ComplianceClearance(
            clearance_id=clearance_id,
            assembly_id=assembly_id,
            retest_order_id=retest_id,
            retest_order_version=retest_version,
            test_report_id=report_key,
            test_report_version=report_ver,
            recorded_at=self._now_str(),
            status="ACTIVE",
            stale_reason=None,
        )
        self.config.compliance_clearances[clearance_id] = row
        self._sync_derived()
        return self._clearance_out(row)


TOOL_CLASS = BrookhavenWaterCC
