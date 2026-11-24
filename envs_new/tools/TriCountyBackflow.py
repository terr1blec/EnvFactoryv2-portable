"""TriCountyBackflow: certified backflow testing desk for the City of Brookhaven's
BWD-CC-2026 cross-connection control program.

The desk imports city test orders verbatim, schedules credentialed testers, records
differential-pressure field evidence and exports versioned FINAL / VOID test reports.
"""

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

PROGRAM_ID = "BWD-CC-2026"
TIME_ZONE = "America/New_York"
CURRENCY = "USD"
OPENING_TIME = "2026-09-14T13:00:00+00:00"

ASSEMBLY_TYPE_ORDER = ("RPZ", "DCVA", "DCDA", "PVB")

try:  # pragma: no cover - depends on host tz database
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

_EASTERN_ZONE = None
if ZoneInfo is not None:  # pragma: no cover - depends on host tz database
    try:
        _EASTERN_ZONE = ZoneInfo(TIME_ZONE)
    except Exception:
        _EASTERN_ZONE = None


class _Refusal(Exception):
    """A controlled refusal that leaves the complete state unchanged."""

    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


# ---------------------------------------------------------------------------
# time / parsing helpers
# ---------------------------------------------------------------------------
def _nth_sunday(year: int, month: int, nth: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (nth - 1))


def _fallback_eastern_offset(utc_moment: datetime) -> timedelta:
    start_day = _nth_sunday(utc_moment.year, 3, 2)
    end_day = _nth_sunday(utc_moment.year, 11, 1)
    start = datetime(start_day.year, start_day.month, start_day.day, 7, 0, tzinfo=timezone.utc)
    end = datetime(end_day.year, end_day.month, end_day.day, 6, 0, tzinfo=timezone.utc)
    if start <= utc_moment < end:
        return timedelta(hours=-4)
    return timedelta(hours=-5)


def _eastern_date(moment: datetime) -> date:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    utc_moment = moment.astimezone(timezone.utc)
    if _EASTERN_ZONE is not None:
        return utc_moment.astimezone(_EASTERN_ZONE).date()
    return (utc_moment + _fallback_eastern_offset(utc_moment)).date()


def _require_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_type", field + " must be a string.", field)
    if value.strip() == "":
        raise _Refusal("invalid_value", field + " must not be blank.", field)
    return value


def _require_integer(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "invalid_type",
            field + " must be an integer (a JSON number with no fractional part).",
            field,
        )
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_value", field + " must be " + str(minimum) + " or greater.", field)
    return value


def _require_number(value, field: str, minimum: Optional[float] = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_type", field + " must be a decimal number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("invalid_value", field + " must be a finite decimal number.", field)
    if minimum is not None and number < minimum:
        raise _Refusal("invalid_value", field + " must be " + str(minimum) + " or greater.", field)
    return number


def _require_boolean(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("invalid_type", field + " must be true or false.", field)
    return value


def _require_calendar_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_type", field + " must be a YYYY-MM-DD calendar date string.", field
        )
    if (
        len(value) != 10
        or value[4] != "-"
        or value[7] != "-"
        or not (value[0:4].isdigit() and value[5:7].isdigit() and value[8:10].isdigit())
    ):
        raise _Refusal(
            "invalid_date",
            field + " must be a YYYY-MM-DD calendar date in America/New_York.",
            field,
        )
    try:
        return date(int(value[0:4]), int(value[5:7]), int(value[8:10]))
    except ValueError:
        raise _Refusal(
            "invalid_date", field + " must be a real calendar date; " + repr(value) + " does not exist.", field
        )


def _require_utc_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or value.strip() == "":
        raise _Refusal("invalid_type", field + " must be an ISO 8601 UTC timestamp string.", field)
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_timestamp",
            field + " must be an ISO 8601 UTC timestamp such as 2026-09-14T13:00:00Z.",
            field,
        )
    if moment.tzinfo is None:
        raise _Refusal(
            "invalid_timestamp",
            field + " must carry an explicit UTC designator such as Z or +00:00.",
            field,
        )
    return moment


def _loose_date(text) -> Optional[date]:
    try:
        return _require_calendar_date(text, "value")
    except _Refusal:
        return None


def _build_model(model_cls, **values):
    try:
        return model_cls(**values)
    except ValidationError as exc:
        detail = exc.errors()[0]
        field = ".".join(str(part) for part in detail.get("loc", ())) or "record"
        raise _Refusal(
            "invalid_input",
            "The resulting record failed validation on " + field + ": " + str(detail.get("msg", "invalid value")),
            field,
        )


def _order_key(test_order_id: str, test_order_version: int) -> str:
    return test_order_id + "|" + str(test_order_version)


def _report_key(test_report_id: str, test_report_version: int) -> str:
    return test_report_id + "|" + str(test_report_version)


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------
class ServiceAddress(BaseModel):
    service_address_id: str = Field(default="", description="Stable service-address identifier.")
    service_address: str = Field(default="", description="Single-line address in Brookhaven, Ohio.")


class Assembly(BaseModel):
    assembly_id: str = Field(default="", description="Stable assembly identifier.")
    assembly_type: Literal["RPZ", "DCVA", "DCDA", "PVB"] = Field(
        default="RPZ", description="RPZ, DCVA, DCDA or PVB."
    )
    assembly_size_in: float = Field(default=2.0, gt=0, description="Nominal size in inches.")
    service_address_id: str = Field(default="", description="Service address where the assembly is installed.")


class TesterCredential(BaseModel):
    tester_id: str = Field(default="", description="Stable tester identifier used on schedules and report wires.")
    tester_name: str = Field(default="", description="Tester's display name.")
    credential_ref: str = Field(default="", description="Local credential/registration reference for roster display.")
    status: Literal["ACTIVE", "INACTIVE"] = Field(default="ACTIVE", description="ACTIVE or INACTIVE.")
    valid_from: str = Field(
        default="2026-01-01",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="First YYYY-MM-DD in America/New_York on which the credential is valid.",
    )
    valid_to: str = Field(
        default="2026-12-31",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Last YYYY-MM-DD in America/New_York on which the credential is valid.",
    )


class AssemblyTypeCriteria(BaseModel):
    assembly_type: Literal["RPZ", "DCVA", "DCDA", "PVB"] = Field(
        default="RPZ", description="RPZ, DCVA, DCDA or PVB."
    )
    check_valve_1_min_psid: float = Field(
        default=1.0, ge=0, description="Minimum acceptable first-check (or static-drop) reading in psid."
    )
    check_valve_2_min_psid: Optional[float] = Field(
        default=None, description="Minimum acceptable second-check reading in psid; null when not applicable."
    )
    relief_valve_min_above_check1_psid: Optional[float] = Field(
        default=None,
        description="Required relief-valve opening margin above the first-check reading in psid; null when no relief valve applies.",
    )
    requires_relief_valve: bool = Field(
        default=False, description="True when the relief-valve channel is applicable and must meet its threshold."
    )
    requires_check_valve_2: bool = Field(
        default=False, description="True when the second-check channel is applicable and must meet its threshold."
    )
    requires_atmospheric_port: bool = Field(
        default=False, description="True for DCDA, where the first-check atmospheric port must open."
    )


class GaugeReference(BaseModel):
    gauge_id: str = Field(default="", description="Local gauge identifier selected on evidence.")
    serial_number: str = Field(default="", description="Gauge serial number copied onto evidence.")
    calibration_due_date: str = Field(
        default="2026-12-31",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Last YYYY-MM-DD in America/New_York for which the gauge calibration is valid.",
    )


class ReceivedTestOrder(BaseModel):
    test_order_id: str = Field(default="", description="City business ID, preserved exactly.")
    test_order_version: int = Field(default=1, ge=1, description="City version starting at 1.")
    order_type: Literal["ANNUAL_TEST", "RETEST"] = Field(default="ANNUAL_TEST", description="ANNUAL_TEST or RETEST.")
    assembly_id: str = Field(default="", description="Assembly covered by the order.")
    service_address_id: str = Field(default="", description="Service-address reference ID carried on the wire.")
    service_address: str = Field(default="", description="Single-line service address exactly as received.")
    assembly_type: Literal["RPZ", "DCVA", "DCDA", "PVB"] = Field(
        default="RPZ", description="RPZ, DCVA, DCDA or PVB."
    )
    assembly_size_in: float = Field(default=2.0, gt=0, description="Nominal assembly size in inches, decimal.")
    test_due_date: str = Field(
        default="2026-09-30",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="YYYY-MM-DD in America/New_York, as carried from the city.",
    )
    issued_at: str = Field(default=OPENING_TIME, description="ISO 8601 UTC instant when the city issued the version.")
    status: Literal["ISSUED", "SUPERSEDED", "VOID"] = Field(
        default="ISSUED", description="Wire status as received: ISSUED, SUPERSEDED or VOID."
    )
    received_at: str = Field(default=OPENING_TIME, description="Local receipt timestamp in ISO 8601 UTC; audit-only.")


class FieldTestAssignment(BaseModel):
    assignment_id: str = Field(default="", description="Local assignment identifier.")
    test_order_id: str = Field(default="", description="Received order business ID being scheduled.")
    test_order_version: int = Field(default=1, ge=1, description="Exact received order version being scheduled.")
    assembly_id: str = Field(default="", description="Assembly copied from the order.")
    tester_id: str = Field(default="", description="Credentialed tester assigned to the field test.")
    planned_test_date: str = Field(
        default="2026-09-18",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Planned YYYY-MM-DD test date in America/New_York.",
    )
    status: Literal["SCHEDULED", "CANCELLED", "COMPLETED"] = Field(
        default="SCHEDULED", description="SCHEDULED, CANCELLED or COMPLETED."
    )
    created_at: str = Field(default=OPENING_TIME, description="ISO 8601 UTC creation timestamp.")
    cancelled_at: Optional[str] = Field(default=None, description="ISO 8601 UTC cancellation timestamp, or null.")
    completed_at: Optional[str] = Field(default=None, description="ISO 8601 UTC completion timestamp, or null.")


class FieldTestEvidence(BaseModel):
    evidence_id: str = Field(default="", description="Local evidence identifier.")
    test_order_id: str = Field(default="", description="Order business ID that authorized the test.")
    test_order_version: int = Field(default=1, ge=1, description="Exact order version that authorized the test.")
    assembly_id: str = Field(default="", description="Assembly derived from the authorizing order.")
    test_date: str = Field(
        default="2026-09-18",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Actual YYYY-MM-DD test date in America/New_York.",
    )
    tester_id: str = Field(default="", description="Credentialed tester who performed the test.")
    check_valve_1_psid: float = Field(default=0.0, description="First-check differential pressure in psid.")
    check_valve_2_psid: float = Field(
        default=0.0, description="Second-check differential pressure in psid; 0.0 when not applicable."
    )
    relief_valve_psid: float = Field(
        default=0.0, description="Relief-valve differential pressure in psid; 0.0 when not applicable."
    )
    atmospheric_port_opened: Optional[bool] = Field(
        default=None, description="DCDA atmospheric-port result; null for other assembly types."
    )
    gauge_id: str = Field(default="", description="Gauge used for the readings.")
    gauge_serial_number: str = Field(default="", description="Serial number copied from the gauge reference.")
    gauge_calibration_due_date: str = Field(
        default="2026-12-31", description="Calibration due date copied from the gauge reference."
    )
    result: Literal["PASS", "FAIL"] = Field(default="FAIL", description="PASS or FAIL, derived from readings.")
    status: Literal["ACTIVE", "VOID"] = Field(default="ACTIVE", description="ACTIVE or VOID.")
    created_at: str = Field(default=OPENING_TIME, description="ISO 8601 UTC creation timestamp.")
    void_reason: Optional[str] = Field(default=None, description="Stated reason when voided or corrected, or null.")
    voided_at: Optional[str] = Field(default=None, description="ISO 8601 UTC void timestamp, or null.")
    replaces_evidence_id: Optional[str] = Field(
        default=None, description="Voided predecessor evidence ID when this record is a correction, or null."
    )
    superseded_by_evidence_id: Optional[str] = Field(
        default=None, description="Replacement evidence ID when this record was corrected, or null."
    )


class TestReportVersion(BaseModel):
    test_report_id: str = Field(default="", description="Report business ID retained across versions.")
    test_report_version: int = Field(default=1, ge=1, description="Report version starting at 1.")
    test_order_id: str = Field(default="", description="Order business ID cited by the report.")
    test_order_version: int = Field(default=1, ge=1, description="Exact order version cited by the report.")
    assembly_id: str = Field(default="", description="Assembly cited by the report.")
    test_date: str = Field(default="2026-09-18", description="YYYY-MM-DD test date in America/New_York.")
    tester_id: str = Field(default="", description="Tester who signed the report.")
    check_valve_1_psid: float = Field(default=0.0, description="First-check pressure in psid, copied from evidence.")
    check_valve_2_psid: float = Field(default=0.0, description="Second-check pressure in psid; 0.0 when not applicable.")
    relief_valve_psid: float = Field(default=0.0, description="Relief-valve pressure in psid; 0.0 when not applicable.")
    result: Literal["PASS", "FAIL"] = Field(default="FAIL", description="PASS or FAIL, copied from evidence.")
    status: Literal["FINAL", "VOID"] = Field(default="FINAL", description="Wire status sent: FINAL or VOID.")
    evidence_id: Optional[str] = Field(default=None, description="Local evidence identifier cited; audit-only.")
    exported_at: str = Field(default=OPENING_TIME, description="ISO 8601 UTC export timestamp; audit-only.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior report version replaced by this version, or null; audit-only."
    )


# ---------------------------------------------------------------------------
# seeded reference / opening records
# ---------------------------------------------------------------------------
def _seed_service_addresses() -> Dict[str, ServiceAddress]:
    row = ServiceAddress(
        service_address_id="SA-4001",
        service_address="400 Market Street, Brookhaven, OH 44122",
    )
    return {row.service_address_id: row}


def _seed_assemblies() -> Dict[str, Assembly]:
    row = Assembly(
        assembly_id="BF-1042",
        assembly_type="RPZ",
        assembly_size_in=2.0,
        service_address_id="SA-4001",
    )
    return {row.assembly_id: row}


def _seed_tester_credentials() -> Dict[str, TesterCredential]:
    row = TesterCredential(
        tester_id="TST-07",
        tester_name="Dana Whitfield",
        credential_ref="TST-07-CERT",
        status="ACTIVE",
        valid_from="2026-01-01",
        valid_to="2026-12-31",
    )
    return {row.tester_id: row}


def _seed_assembly_type_criteria() -> Dict[str, AssemblyTypeCriteria]:
    rows = [
        AssemblyTypeCriteria(
            assembly_type="RPZ",
            check_valve_1_min_psid=5.0,
            check_valve_2_min_psid=1.0,
            relief_valve_min_above_check1_psid=2.0,
            requires_relief_valve=True,
            requires_check_valve_2=True,
            requires_atmospheric_port=False,
        ),
        AssemblyTypeCriteria(
            assembly_type="DCVA",
            check_valve_1_min_psid=1.0,
            check_valve_2_min_psid=1.0,
            relief_valve_min_above_check1_psid=None,
            requires_relief_valve=False,
            requires_check_valve_2=True,
            requires_atmospheric_port=False,
        ),
        AssemblyTypeCriteria(
            assembly_type="DCDA",
            check_valve_1_min_psid=1.0,
            check_valve_2_min_psid=1.0,
            relief_valve_min_above_check1_psid=None,
            requires_relief_valve=False,
            requires_check_valve_2=True,
            requires_atmospheric_port=True,
        ),
        AssemblyTypeCriteria(
            assembly_type="PVB",
            check_valve_1_min_psid=1.0,
            check_valve_2_min_psid=None,
            relief_valve_min_above_check1_psid=None,
            requires_relief_valve=False,
            requires_check_valve_2=False,
            requires_atmospheric_port=False,
        ),
    ]
    return {row.assembly_type: row for row in rows}


def _seed_gauges() -> Dict[str, GaugeReference]:
    row = GaugeReference(
        gauge_id="DG-07",
        serial_number="DG-07-2025",
        calibration_due_date="2026-12-31",
    )
    return {row.gauge_id: row}


def _seed_test_orders() -> Dict[str, ReceivedTestOrder]:
    row = ReceivedTestOrder(
        test_order_id="TO-2026-0142",
        test_order_version=1,
        order_type="ANNUAL_TEST",
        assembly_id="BF-1042",
        service_address_id="SA-4001",
        service_address="400 Market Street, Brookhaven, OH 44122",
        assembly_type="RPZ",
        assembly_size_in=2.0,
        test_due_date="2026-09-30",
        issued_at="2026-09-14T13:00:00Z",
        status="ISSUED",
        received_at="2026-09-14T13:00:00Z",
    )
    return {_order_key(row.test_order_id, row.test_order_version): row}


class TriCountyBackflowConfig(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Current ISO 8601 UTC instant owned by the runtime.")
    program_id: str = Field(default=PROGRAM_ID, description="Shared program identifier.")
    time_zone: str = Field(default=TIME_ZONE, description="IANA time zone used for every calendar date.")
    currency: str = Field(default=CURRENCY, description="Currency of record.")
    service_addresses: Dict[str, ServiceAddress] = Field(
        default_factory=_seed_service_addresses, description="Shared service-address reference rows keyed by ID."
    )
    assemblies: Dict[str, Assembly] = Field(
        default_factory=_seed_assemblies, description="Shared assembly reference rows keyed by assembly ID."
    )
    tester_credentials: Dict[str, TesterCredential] = Field(
        default_factory=_seed_tester_credentials, description="Local tester roster keyed by tester ID."
    )
    assembly_type_criteria: Dict[str, AssemblyTypeCriteria] = Field(
        default_factory=_seed_assembly_type_criteria,
        description="PASS/FAIL thresholds and applicable pressure channels keyed by assembly type.",
    )
    gauges: Dict[str, GaugeReference] = Field(
        default_factory=_seed_gauges, description="Local differential-pressure gauge inventory keyed by gauge ID."
    )
    received_test_orders: Dict[str, ReceivedTestOrder] = Field(
        default_factory=_seed_test_orders,
        description="City test-order wire versions stored verbatim, keyed by business ID and version.",
    )
    field_test_assignments: Dict[str, FieldTestAssignment] = Field(
        default_factory=dict, description="Local field-test schedules keyed by assignment ID."
    )
    field_test_evidence: Dict[str, FieldTestEvidence] = Field(
        default_factory=dict, description="Local field pressure evidence records keyed by evidence ID."
    )
    test_report_versions: Dict[str, TestReportVersion] = Field(
        default_factory=dict, description="Exported test report versions keyed by report business ID and version."
    )
    assignment_seq: int = Field(default=0, ge=0, description="Assignment ID counter (runtime-owned).")
    evidence_seq: int = Field(default=0, ge=0, description="Evidence ID counter (runtime-owned).")


AUTHORING_POLICY = {
    "seed": [
        "/service_addresses",
        "/assemblies",
        "/tester_credentials",
        "/assembly_type_criteria",
        "/gauges",
        "/received_test_orders",
        "/field_test_assignments",
        "/field_test_evidence",
        "/test_report_versions",
        "/assignment_seq",
        "/evidence_seq",
    ],
    "advance": [
        "/received_test_orders",
    ],
    "protected": [
        "/received_test_orders/*/test_order_id",
        "/received_test_orders/*/test_order_version",
        "/field_test_evidence/*/evidence_id",
        "/test_report_versions/*/test_report_version",
    ],
    "collections": {
        "/field_test_assignments": {
            "key": "assignment_id",
            "counter": "/assignment_seq",
            "counter_prefix": "FTA-2026-",
        },
        "/field_test_evidence": {
            "key": "evidence_id",
            "counter": "/evidence_seq",
            "counter_prefix": "FE-2026-",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain checks for authored seed/advance states. Never mutates its inputs."""
    orders = (after.get("received_test_orders") or {})
    testers = (after.get("tester_credentials") or {})
    gauges = (after.get("gauges") or {})
    evidence = (after.get("field_test_evidence") or {})
    assignments = (after.get("field_test_assignments") or {})
    reports = (after.get("test_report_versions") or {})

    def order_for(order_id, order_version):
        for row in orders.values():
            if row.get("test_order_id") == order_id and row.get("test_order_version") == order_version:
                return row
        return None

    for key, ev in evidence.items():
        order = order_for(ev.get("test_order_id"), ev.get("test_order_version"))
        if order is None:
            raise ValueError(
                "field_test_evidence " + repr(key) + ": test_order_id/test_order_version "
                + repr(ev.get("test_order_id")) + "/" + repr(ev.get("test_order_version"))
                + " matches no received test order version; add that order version first."
            )
        if ev.get("assembly_id") != order.get("assembly_id"):
            raise ValueError(
                "field_test_evidence " + repr(key) + ": assembly_id " + repr(ev.get("assembly_id"))
                + " must equal the assembly_id " + repr(order.get("assembly_id")) + " of the authorizing order version."
            )
        if ev.get("tester_id") not in testers:
            raise ValueError(
                "field_test_evidence " + repr(key) + ": tester_id " + repr(ev.get("tester_id"))
                + " is not on the tester roster; add that tester credential first."
            )
        if ev.get("gauge_id") not in gauges:
            raise ValueError(
                "field_test_evidence " + repr(key) + ": gauge_id " + repr(ev.get("gauge_id"))
                + " is not in the gauge inventory; add that gauge reference first."
            )
        previous = (before.get("field_test_evidence") or {}).get(key)
        if previous is not None:
            for field_name in (
                "evidence_id",
                "test_order_id",
                "test_order_version",
                "assembly_id",
                "test_date",
                "tester_id",
                "check_valve_1_psid",
                "check_valve_2_psid",
                "relief_valve_psid",
                "result",
                "created_at",
            ):
                if previous.get(field_name) != ev.get(field_name):
                    raise ValueError(
                        "field_test_evidence " + repr(key) + ": committed field " + repr(field_name)
                        + " cannot change from " + repr(previous.get(field_name)) + " to "
                        + repr(ev.get(field_name)) + "; record a new replacement evidence row instead."
                    )

    for key, assignment in assignments.items():
        order = order_for(assignment.get("test_order_id"), assignment.get("test_order_version"))
        if order is None:
            raise ValueError(
                "field_test_assignment " + repr(key) + ": test_order_id/test_order_version "
                + repr(assignment.get("test_order_id")) + "/" + repr(assignment.get("test_order_version"))
                + " matches no received test order version; add that order version first."
            )
        if assignment.get("assembly_id") != order.get("assembly_id"):
            raise ValueError(
                "field_test_assignment " + repr(key) + ": assembly_id " + repr(assignment.get("assembly_id"))
                + " must equal the assembly_id " + repr(order.get("assembly_id")) + " of the scheduled order version."
            )

    for key, report in reports.items():
        cited = report.get("evidence_id")
        if cited is not None and cited not in evidence:
            raise ValueError(
                "test_report_version " + repr(key) + ": evidence_id " + repr(cited)
                + " does not exist in field_test_evidence; export the report from a live evidence record."
            )
        previous = (before.get("test_report_versions") or {}).get(key)
        if previous is not None:
            for field_name in (
                "test_report_id",
                "test_report_version",
                "test_order_id",
                "test_order_version",
                "assembly_id",
                "test_date",
                "tester_id",
                "check_valve_1_psid",
                "check_valve_2_psid",
                "relief_valve_psid",
                "result",
                "status",
                "exported_at",
            ):
                if previous.get(field_name) != report.get(field_name):
                    raise ValueError(
                        "test_report_version " + repr(key) + ": committed wire field " + repr(field_name)
                        + " cannot change from " + repr(previous.get(field_name)) + " to "
                        + repr(report.get(field_name)) + "; export a later version instead."
                    )

    if mode == "advance":
        previous_orders = before.get("received_test_orders") or {}
        for key, order in orders.items():
            previous = previous_orders.get(key)
            if previous is None:
                continue
            for field_name, value in previous.items():
                if order.get(field_name) != value:
                    raise ValueError(
                        "received_test_order " + repr(key) + ": received wire field " + repr(field_name)
                        + " cannot change from " + repr(value) + " to " + repr(order.get(field_name))
                        + "; a later city version must be added as a new version."
                    )


DATABASE_SCHEMA = [
    ServiceAddress,
    Assembly,
    TesterCredential,
    AssemblyTypeCriteria,
    GaugeReference,
    ReceivedTestOrder,
    FieldTestAssignment,
    FieldTestEvidence,
    TestReportVersion,
    TriCountyBackflowConfig,
]


# ---------------------------------------------------------------------------
# tool class
# ---------------------------------------------------------------------------
class TriCountyBackflow:
    """Certified backflow testing desk for the Brookhaven BWD-CC-2026 cycle."""

    def __init__(self, config: dict) -> None:
        self.config = TriCountyBackflowConfig(**config)

    # ---------------------------- helpers ----------------------------
    def _now(self) -> datetime:
        return _require_utc_instant(self.config.current_time, "current_time")

    def _today(self) -> date:
        return _eastern_date(self._now())

    def _order_versions(self, test_order_id: str) -> List[ReceivedTestOrder]:
        rows = [
            order
            for order in self.config.received_test_orders.values()
            if order.test_order_id == test_order_id
        ]
        rows.sort(key=lambda order: order.test_order_version)
        return rows

    def _find_order(self, test_order_id: str, test_order_version: int) -> Optional[ReceivedTestOrder]:
        for order in self.config.received_test_orders.values():
            if order.test_order_id == test_order_id and order.test_order_version == test_order_version:
                return order
        return None

    def _current_order(self, test_order_id: str) -> Optional[ReceivedTestOrder]:
        rows = self._order_versions(test_order_id)
        if not rows:
            return None
        return rows[-1]

    def _order_is_current_actionable(self, test_order_id: str, test_order_version: int) -> bool:
        current = self._current_order(test_order_id)
        if current is None:
            return False
        return current.test_order_version == test_order_version and current.status == "ISSUED"

    def _issued_day(self, order: ReceivedTestOrder) -> date:
        return _eastern_date(_require_utc_instant(order.issued_at, "issued_at"))

    def _tester_authorized(self, tester_id: str, day: date) -> bool:
        tester = self.config.tester_credentials.get(tester_id)
        if tester is None or tester.status != "ACTIVE":
            return False
        valid_from = _loose_date(tester.valid_from)
        valid_to = _loose_date(tester.valid_to)
        if valid_from is None or valid_to is None:
            return False
        return valid_from <= day <= valid_to

    def _derive_result(
        self,
        criteria: AssemblyTypeCriteria,
        check1: float,
        check2: float,
        relief: float,
        atmospheric_port: Optional[bool],
    ) -> str:
        first = Decimal(str(check1))
        if first < Decimal(str(criteria.check_valve_1_min_psid)):
            return "FAIL"
        if criteria.requires_check_valve_2:
            minimum = criteria.check_valve_2_min_psid
            if minimum is None or Decimal(str(check2)) < Decimal(str(minimum)):
                return "FAIL"
        if criteria.requires_relief_valve:
            margin = criteria.relief_valve_min_above_check1_psid
            if margin is None or Decimal(str(relief)) < first + Decimal(str(margin)):
                return "FAIL"
        if criteria.requires_atmospheric_port and atmospheric_port is not True:
            return "FAIL"
        return "PASS"

    def _validate_evidence_values(
        self,
        assembly_type: str,
        check1: float,
        check2: float,
        relief: float,
        atmospheric_port: Optional[bool],
    ) -> str:
        criteria = self.config.assembly_type_criteria.get(assembly_type)
        if criteria is None:
            raise _Refusal(
                "criteria_unavailable",
                "No assembly-type criteria are configured for assembly_type " + repr(assembly_type) + ".",
                "assembly_type",
            )
        if not criteria.requires_check_valve_2 and check2 != 0.0:
            raise _Refusal(
                "channel_not_applicable",
                "check_valve_2_psid must be 0.0 for assembly_type " + repr(assembly_type)
                + "; that channel is not applicable.",
                "check_valve_2_psid",
            )
        if not criteria.requires_relief_valve and relief != 0.0:
            raise _Refusal(
                "channel_not_applicable",
                "relief_valve_psid must be 0.0 for assembly_type " + repr(assembly_type)
                + "; that channel is not applicable.",
                "relief_valve_psid",
            )
        if criteria.requires_atmospheric_port:
            if atmospheric_port is None:
                raise _Refusal(
                    "atmospheric_port_required",
                    "atmospheric_port_opened is required for assembly_type " + repr(assembly_type) + ".",
                    "atmospheric_port_opened",
                )
        elif atmospheric_port is not None:
            raise _Refusal(
                "atmospheric_port_not_applicable",
                "atmospheric_port_opened applies only to DCDA assemblies; omit it for assembly_type "
                + repr(assembly_type) + ".",
                "atmospheric_port_opened",
            )
        return self._derive_result(criteria, check1, check2, relief, atmospheric_port)

    def _allocate_assignment_id(self) -> tuple:
        taken = set(self.config.field_test_assignments.keys())
        sequence = int(self.config.assignment_seq)
        while True:
            sequence += 1
            candidate = "FTA-2026-" + str(sequence).zfill(4)
            if candidate not in taken:
                return sequence, candidate

    def _allocate_evidence_id(self) -> tuple:
        taken = set(self.config.field_test_evidence.keys())
        for report in self.config.test_report_versions.values():
            if report.evidence_id:
                taken.add(report.evidence_id)
        sequence = int(self.config.evidence_seq)
        while True:
            sequence += 1
            candidate = "FE-2026-" + str(sequence).zfill(4)
            if candidate not in taken:
                return sequence, candidate

    # ---------------------------- serializers ----------------------------
    def _order_payload(self, order: ReceivedTestOrder, is_current: bool) -> dict:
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
            "received_at": order.received_at,
            "is_current": is_current,
        }

    def _assignment_payload(self, assignment: FieldTestAssignment, include_stale: bool = False) -> dict:
        payload = {
            "assignment_id": assignment.assignment_id,
            "test_order_id": assignment.test_order_id,
            "test_order_version": assignment.test_order_version,
            "assembly_id": assignment.assembly_id,
            "tester_id": assignment.tester_id,
            "planned_test_date": assignment.planned_test_date,
            "status": assignment.status,
            "created_at": assignment.created_at,
            "cancelled_at": assignment.cancelled_at,
            "completed_at": assignment.completed_at,
        }
        if include_stale:
            payload["is_stale"] = assignment.status == "SCHEDULED" and not self._order_is_current_actionable(
                assignment.test_order_id, assignment.test_order_version
            )
        return payload

    def _evidence_payload(self, evidence: FieldTestEvidence) -> dict:
        return {
            "evidence_id": evidence.evidence_id,
            "test_order_id": evidence.test_order_id,
            "test_order_version": evidence.test_order_version,
            "assembly_id": evidence.assembly_id,
            "test_date": evidence.test_date,
            "tester_id": evidence.tester_id,
            "check_valve_1_psid": evidence.check_valve_1_psid,
            "check_valve_2_psid": evidence.check_valve_2_psid,
            "relief_valve_psid": evidence.relief_valve_psid,
            "atmospheric_port_opened": evidence.atmospheric_port_opened,
            "gauge_id": evidence.gauge_id,
            "gauge_serial_number": evidence.gauge_serial_number,
            "gauge_calibration_due_date": evidence.gauge_calibration_due_date,
            "result": evidence.result,
            "status": evidence.status,
            "created_at": evidence.created_at,
            "void_reason": evidence.void_reason,
            "voided_at": evidence.voided_at,
            "replaces_evidence_id": evidence.replaces_evidence_id,
            "superseded_by_evidence_id": evidence.superseded_by_evidence_id,
        }

    def _report_wire(self, report: TestReportVersion) -> dict:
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

    def _report_versions(self, test_report_id: str) -> List[TestReportVersion]:
        rows = [
            report
            for report in self.config.test_report_versions.values()
            if report.test_report_id == test_report_id
        ]
        rows.sort(key=lambda report: report.test_report_version)
        return rows

    # ---------------------------- tools ----------------------------
    @tool
    def import_test_order(
        self,
        test_order_id: str,
        test_order_version: int,
        order_type: Literal["ANNUAL_TEST", "RETEST"],
        assembly_id: str,
        service_address_id: str,
        service_address: str,
        assembly_type: Literal["RPZ", "DCVA", "DCDA", "PVB"],
        assembly_size_in: float,
        test_due_date: str,
        issued_at: str,
        status: Literal["ISSUED", "SUPERSEDED", "VOID"],
    ) -> dict:
        """Receive one BrookhavenWaterCC test-order wire verbatim.

        Stores the version exactly as received so this desk can schedule a field test
        against that specific order version; earlier versions are never edited.

        Args:
            test_order_id: City business ID, preserved exactly.
            test_order_version: City version, integer >= 1 and greater than any version
                already stored for this test_order_id.
            order_type: ANNUAL_TEST or RETEST.
            assembly_id: Assembly covered by the order.
            service_address_id: Service-address reference ID carried on the wire.
            service_address: Single-line service address exactly as received.
            assembly_type: RPZ, DCVA, DCDA or PVB.
            assembly_size_in: Nominal assembly size in inches, decimal and greater than 0.
            test_due_date: Test due date as YYYY-MM-DD in America/New_York.
            issued_at: ISO 8601 UTC instant the city issued this version.
            status: ISSUED, SUPERSEDED or VOID exactly as sent by the city.

        Returns:
            dict: The stored wire values plus received_at and is_current, or an error
            envelope when the version is a duplicate, not advancing, or belongs to a
            retired order.
        """
        try:
            order_id = _require_text(test_order_id, "test_order_id")
            version = _require_integer(test_order_version, "test_order_version", 1)
            if order_type not in ("ANNUAL_TEST", "RETEST"):
                raise _Refusal("invalid_value", "order_type must be ANNUAL_TEST or RETEST.", "order_type")
            assembly = _require_text(assembly_id, "assembly_id")
            address_id = _require_text(service_address_id, "service_address_id")
            address = _require_text(service_address, "service_address")
            if assembly_type not in ("RPZ", "DCVA", "DCDA", "PVB"):
                raise _Refusal(
                    "invalid_value", "assembly_type must be RPZ, DCVA, DCDA or PVB.", "assembly_type"
                )
            size = _require_number(assembly_size_in, "assembly_size_in")
            if size <= 0:
                raise _Refusal(
                    "invalid_value", "assembly_size_in must be greater than 0 inches.", "assembly_size_in"
                )
            _require_calendar_date(test_due_date, "test_due_date")
            _require_utc_instant(issued_at, "issued_at")
            if status not in ("ISSUED", "SUPERSEDED", "VOID"):
                raise _Refusal("invalid_value", "status must be ISSUED, SUPERSEDED or VOID.", "status")

            existing = self._order_versions(order_id)
            highest = existing[-1] if existing else None
            if highest is not None and highest.status == "VOID":
                raise _Refusal(
                    "order_retired",
                    "test_order_id " + repr(order_id) + " is retired by the VOID version "
                    + str(highest.test_order_version) + "; no later version can be received.",
                    "test_order_id",
                )
            if highest is not None:
                if any(row.test_order_version == version for row in existing):
                    raise _Refusal(
                        "duplicate_version", "The test order version is already stored.", "test_order_version"
                    )
                if version < highest.test_order_version:
                    raise _Refusal(
                        "version_not_advancing",
                        "test_order_version must be greater than the stored version "
                        + str(highest.test_order_version) + " for test_order_id " + repr(order_id) + ".",
                        "test_order_version",
                    )

            record = _build_model(
                ReceivedTestOrder,
                test_order_id=order_id,
                test_order_version=version,
                order_type=order_type,
                assembly_id=assembly,
                service_address_id=address_id,
                service_address=address,
                assembly_type=assembly_type,
                assembly_size_in=size,
                test_due_date=test_due_date,
                issued_at=issued_at,
                status=status,
                received_at=self.config.current_time,
            )
            candidate = dict(self.config.received_test_orders)
            candidate[_order_key(order_id, version)] = record
            self.config.received_test_orders = candidate
            return self._order_payload(record, record.status != "VOID")
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_test_orders(
        self,
        test_order_id: Optional[str] = None,
        current_only: Optional[bool] = None,
    ) -> dict:
        """List received city test orders and every stored version, newest first.

        Use it to find actionable work and to prove which exact order version
        authorized a test. It never writes state.

        Args:
            test_order_id: Optional city business ID to filter on; an unknown ID
                returns an empty list.
            current_only: When true, return only the effective current version of each
                business ID and omit IDs whose highest version is VOID; default false.

        Returns:
            dict: items (each with every wire key plus received_at and is_current) and
            total, or an error envelope if a filter has the wrong type.
        """
        try:
            if test_order_id is not None and not isinstance(test_order_id, str):
                raise _Refusal(
                    "invalid_filter", "test_order_id must be a string business ID or omitted.", "test_order_id"
                )
            if current_only is not None and not isinstance(current_only, bool):
                raise _Refusal("invalid_filter", "current_only must be true or false.", "current_only")
            only_current = bool(current_only)

            rows = list(self.config.received_test_orders.values())
            if test_order_id is not None:
                rows = [order for order in rows if order.test_order_id == test_order_id]

            highest_by_id: Dict[str, int] = {}
            void_by_id: Dict[str, bool] = {}
            for order in rows:
                known = highest_by_id.get(order.test_order_id)
                if known is None or order.test_order_version > known:
                    highest_by_id[order.test_order_id] = order.test_order_version
                    void_by_id[order.test_order_id] = order.status == "VOID"

            items = []
            for order in rows:
                is_current = (
                    highest_by_id[order.test_order_id] == order.test_order_version
                    and not void_by_id[order.test_order_id]
                )
                if only_current and not is_current:
                    continue
                items.append(self._order_payload(order, is_current))
            items.sort(
                key=lambda item: (item["received_at"], item["test_order_id"], item["test_order_version"]),
                reverse=True,
            )
            return {"items": items, "total": len(items)}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_reference_data(self) -> dict:
        """Read the local reference rows needed to compare orders and build evidence.

        Returns program identity plus assemblies, service addresses, tester
        credentials, assembly-type acceptance criteria and the gauge inventory.

        Returns:
            dict: program_id, time_zone, currency and the seeded reference arrays used to
            choose a credentialed tester, select a calibrated gauge and interpret the
            applicable pressure channels. No state changes.
        """
        try:
            assemblies = [
                {
                    "assembly_id": row.assembly_id,
                    "assembly_type": row.assembly_type,
                    "assembly_size_in": row.assembly_size_in,
                    "service_address_id": row.service_address_id,
                }
                for row in sorted(self.config.assemblies.values(), key=lambda row: row.assembly_id)
            ]
            addresses = [
                {
                    "service_address_id": row.service_address_id,
                    "service_address": row.service_address,
                }
                for row in sorted(self.config.service_addresses.values(), key=lambda row: row.service_address_id)
            ]
            testers = [
                {
                    "tester_id": row.tester_id,
                    "tester_name": row.tester_name,
                    "credential_ref": row.credential_ref,
                    "status": row.status,
                    "valid_from": row.valid_from,
                    "valid_to": row.valid_to,
                }
                for row in sorted(self.config.tester_credentials.values(), key=lambda row: row.tester_id)
            ]
            criteria = []
            for assembly_type in ASSEMBLY_TYPE_ORDER:
                row = self.config.assembly_type_criteria.get(assembly_type)
                if row is None:
                    continue
                criteria.append(
                    {
                        "assembly_type": row.assembly_type,
                        "check_valve_1_min_psid": row.check_valve_1_min_psid,
                        "check_valve_2_min_psid": row.check_valve_2_min_psid,
                        "relief_valve_min_above_check1_psid": row.relief_valve_min_above_check1_psid,
                        "requires_relief_valve": row.requires_relief_valve,
                        "requires_check_valve_2": row.requires_check_valve_2,
                        "requires_atmospheric_port": row.requires_atmospheric_port,
                    }
                )
            gauges = [
                {
                    "gauge_id": row.gauge_id,
                    "serial_number": row.serial_number,
                    "calibration_due_date": row.calibration_due_date,
                }
                for row in sorted(self.config.gauges.values(), key=lambda row: row.gauge_id)
            ]
            return {
                "program_id": self.config.program_id,
                "time_zone": self.config.time_zone,
                "currency": self.config.currency,
                "assemblies": assemblies,
                "service_addresses": addresses,
                "tester_credentials": testers,
                "assembly_type_criteria": criteria,
                "gauges": gauges,
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def schedule_field_test(
        self,
        test_order_id: str,
        test_order_version: int,
        tester_id: str,
        planned_test_date: str,
    ) -> dict:
        """Schedule a credentialed tester against the current city order version.

        The order version must exist, be the highest stored version, carry status
        ISSUED and have no live evidence yet. An existing SCHEDULED assignment for the
        same order version is cancelled and replaced.

        Args:
            test_order_id: Received order business ID from list_test_orders.
            test_order_version: Exact current order version to schedule.
            tester_id: Tester ID from list_reference_data, ACTIVE and valid on the date.
            planned_test_date: Planned YYYY-MM-DD date in America/New_York, on or after
                the order issue date; backfill before the current date is allowed.

        Returns:
            dict: The assignment (assignment_id, order ID/version, assembly_id, tester,
            planned date, status, created_at and null timestamps) or an error envelope
            naming the offending field.
        """
        try:
            order_id = _require_text(test_order_id, "test_order_id")
            version = _require_integer(test_order_version, "test_order_version", 1)
            tester = _require_text(tester_id, "tester_id")
            planned = _require_calendar_date(planned_test_date, "planned_test_date")

            order = self._find_order(order_id, version)
            if order is None:
                raise _Refusal(
                    "order_not_found",
                    "No received test order version " + str(version) + " exists for test_order_id "
                    + repr(order_id) + "; import the city wire first.",
                    "test_order_id",
                )
            if not self._order_is_current_actionable(order_id, version):
                raise _Refusal(
                    "order_not_current",
                    "The test order version cannot authorize this schedule.",
                    "test_order_version",
                )
            credential = self.config.tester_credentials.get(tester)
            if credential is None:
                raise _Refusal(
                    "tester_not_found",
                    "tester_id " + repr(tester) + " is not on the roster; read list_reference_data.",
                    "tester_id",
                )
            valid_from = _loose_date(credential.valid_from)
            valid_to = _loose_date(credential.valid_to)
            if credential.status != "ACTIVE" or valid_from is None or valid_to is None or not (
                valid_from <= planned <= valid_to
            ):
                raise _Refusal(
                    "tester_not_credentialed",
                    "tester_id " + repr(tester) + " is not ACTIVE and valid on " + planned.isoformat()
                    + " (roster window " + credential.valid_from + " to " + credential.valid_to + ").",
                    "tester_id",
                )
            issued_day = self._issued_day(order)
            if planned < issued_day:
                raise _Refusal(
                    "date_before_order",
                    "planned_test_date " + planned.isoformat() + " precedes the order issue date "
                    + issued_day.isoformat() + " in America/New_York.",
                    "planned_test_date",
                )
            for evidence in self.config.field_test_evidence.values():
                if (
                    evidence.test_order_id == order_id
                    and evidence.test_order_version == version
                    and evidence.status == "ACTIVE"
                ):
                    raise _Refusal(
                        "evidence_already_recorded",
                        "A live evidence record already exists for this order version.",
                        "test_order_id",
                    )

            assignments = dict(self.config.field_test_assignments)
            for key, existing in list(assignments.items()):
                if (
                    existing.test_order_id == order_id
                    and existing.test_order_version == version
                    and existing.status == "SCHEDULED"
                ):
                    assignments[key] = existing.model_copy(
                        update={"status": "CANCELLED", "cancelled_at": self.config.current_time}
                    )
            sequence, assignment_id = self._allocate_assignment_id()
            assignment = _build_model(
                FieldTestAssignment,
                assignment_id=assignment_id,
                test_order_id=order_id,
                test_order_version=version,
                assembly_id=order.assembly_id,
                tester_id=tester,
                planned_test_date=planned_test_date,
                status="SCHEDULED",
                created_at=self.config.current_time,
                cancelled_at=None,
                completed_at=None,
            )
            assignments[assignment_id] = assignment
            self.config.assignment_seq = sequence
            self.config.field_test_assignments = assignments
            return self._assignment_payload(assignment)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def cancel_field_test(self, assignment_id: str) -> dict:
        """Cancel a SCHEDULED field test without consuming the order or evidence.

        Only a SCHEDULED assignment can be cancelled; the order, any evidence and other
        assignments are left untouched, and a new schedule may be created afterwards.

        Args:
            assignment_id: SCHEDULED assignment ID from list_field_test_assignments.

        Returns:
            dict: The cancelled assignment with status CANCELLED and cancelled_at set, or
            an error envelope when the assignment is missing, completed or already
            cancelled.
        """
        try:
            identifier = _require_text(assignment_id, "assignment_id")
            assignment = self.config.field_test_assignments.get(identifier)
            if assignment is None:
                raise _Refusal(
                    "assignment_not_found",
                    "No field test assignment " + repr(identifier) + " exists; read list_field_test_assignments.",
                    "assignment_id",
                )
            if assignment.status != "SCHEDULED":
                raise _Refusal(
                    "assignment_not_cancellable", "Only a SCHEDULED assignment can be cancelled.", "assignment_id"
                )
            updated = assignment.model_copy(
                update={"status": "CANCELLED", "cancelled_at": self.config.current_time}
            )
            candidate = dict(self.config.field_test_assignments)
            candidate[identifier] = updated
            self.config.field_test_assignments = candidate
            return self._assignment_payload(updated)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_field_test_assignments(
        self,
        test_order_id: Optional[str] = None,
        test_order_version: Optional[int] = None,
        status: Optional[Literal["SCHEDULED", "CANCELLED", "COMPLETED"]] = None,
    ) -> dict:
        """List field test schedules, newest first, with a stale-schedule flag.

        A SCHEDULED assignment is stale when its order version is no longer the current
        ISSUED version; cancel it and schedule against the current version.

        Args:
            test_order_id: Optional order business ID filter.
            test_order_version: Optional order version filter.
            status: Optional status filter, SCHEDULED, CANCELLED or COMPLETED.

        Returns:
            dict: items (assignment fields plus is_stale) and total, or an error envelope
            when a filter value is not accepted.
        """
        try:
            if test_order_id is not None and not isinstance(test_order_id, str):
                raise _Refusal(
                    "invalid_filter", "test_order_id must be a string business ID or omitted.", "test_order_id"
                )
            if test_order_version is not None:
                _require_integer(test_order_version, "test_order_version", 1)
            if status is not None and status not in ("SCHEDULED", "CANCELLED", "COMPLETED"):
                raise _Refusal(
                    "invalid_filter", "status must be SCHEDULED, CANCELLED or COMPLETED.", "status"
                )

            rows = list(self.config.field_test_assignments.values())
            if test_order_id is not None:
                rows = [row for row in rows if row.test_order_id == test_order_id]
            if test_order_version is not None:
                rows = [row for row in rows if row.test_order_version == test_order_version]
            if status is not None:
                rows = [row for row in rows if row.status == status]

            items = [self._assignment_payload(row, include_stale=True) for row in rows]
            items.sort(key=lambda item: (item["created_at"], item["assignment_id"]), reverse=True)
            return {"items": items, "total": len(items)}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def record_field_test_evidence(
        self,
        assignment_id: str,
        test_date: str,
        check_valve_1_psid: float,
        check_valve_2_psid: float,
        relief_valve_psid: float,
        gauge_id: str,
        atmospheric_port_opened: Optional[bool] = None,
    ) -> dict:
        """Record field pressure evidence for a scheduled current order and derive PASS/FAIL.

        Records the three psid channels with the gauge detail, derives the result from the
        assembly-type criteria and marks the assignment COMPLETED. A FAIL result is a
        normal, complete outcome.

        Args:
            assignment_id: SCHEDULED assignment ID from list_field_test_assignments.
            test_date: Actual YYYY-MM-DD test date in America/New_York, on or after the
                order issue date and not after the current local date.
            check_valve_1_psid: First-check (or PVB static-drop) pressure in psid, >= 0.
            check_valve_2_psid: Second-check pressure in psid; use 0.0 when the channel is
                not applicable for the assembly type.
            relief_valve_psid: Relief-valve pressure in psid; use 0.0 when the channel is
                not applicable for the assembly type.
            gauge_id: Calibrated gauge ID from list_reference_data.
            atmospheric_port_opened: Required only for DCDA assemblies; omit otherwise.

        Returns:
            dict: The evidence record with readings, derived result, gauge detail and
            status ACTIVE, or an error envelope naming the field that failed.
        """
        try:
            identifier = _require_text(assignment_id, "assignment_id")
            day_text = test_date
            day = _require_calendar_date(day_text, "test_date")
            check1 = _require_number(check_valve_1_psid, "check_valve_1_psid", 0.0)
            check2 = _require_number(check_valve_2_psid, "check_valve_2_psid", 0.0)
            relief = _require_number(relief_valve_psid, "relief_valve_psid", 0.0)
            gauge = _require_text(gauge_id, "gauge_id")
            if atmospheric_port_opened is not None:
                _require_boolean(atmospheric_port_opened, "atmospheric_port_opened")

            assignment = self.config.field_test_assignments.get(identifier)
            if assignment is None:
                raise _Refusal(
                    "assignment_not_found",
                    "No field test assignment " + repr(identifier) + " exists; read list_field_test_assignments.",
                    "assignment_id",
                )
            if assignment.status != "SCHEDULED":
                raise _Refusal(
                    "assignment_not_scheduled",
                    "Only a SCHEDULED assignment can produce field evidence.",
                    "assignment_id",
                )
            order = self._find_order(assignment.test_order_id, assignment.test_order_version)
            if order is None:
                raise _Refusal(
                    "order_not_found",
                    "The scheduled order version is no longer stored; import the city wire again.",
                    "assignment_id",
                )
            if not self._order_is_current_actionable(order.test_order_id, order.test_order_version):
                raise _Refusal(
                    "order_not_current",
                    "The scheduled test order version is not the current ISSUED version; schedule against the current version.",
                    "assignment_id",
                )
            issued_day = self._issued_day(order)
            if day < issued_day:
                raise _Refusal(
                    "date_before_order",
                    "test_date " + day.isoformat() + " precedes the order issue date "
                    + issued_day.isoformat() + " in America/New_York.",
                    "test_date",
                )
            today = self._today()
            if day > today:
                raise _Refusal(
                    "future_test_date",
                    "test_date " + day.isoformat() + " is later than the current date " + today.isoformat()
                    + " in America/New_York.",
                    "test_date",
                )
            if not self._tester_authorized(assignment.tester_id, day):
                raise _Refusal(
                    "tester_not_credentialed",
                    "tester_id " + repr(assignment.tester_id) + " is not ACTIVE and valid on " + day.isoformat() + ".",
                    "assignment_id",
                )
            gauge_row = self.config.gauges.get(gauge)
            if gauge_row is None:
                raise _Refusal(
                    "gauge_not_found",
                    "gauge_id " + repr(gauge) + " is not in the gauge inventory; read list_reference_data.",
                    "gauge_id",
                )
            calibrated_to = _loose_date(gauge_row.calibration_due_date)
            if calibrated_to is None or calibrated_to < day:
                raise _Refusal(
                    "gauge_not_calibrated",
                    "gauge_id " + repr(gauge) + " calibration expires " + gauge_row.calibration_due_date
                    + ", before the test date " + day.isoformat() + ".",
                    "gauge_id",
                )
            for evidence in self.config.field_test_evidence.values():
                if (
                    evidence.test_order_id == order.test_order_id
                    and evidence.test_order_version == order.test_order_version
                    and evidence.status == "ACTIVE"
                ):
                    raise _Refusal(
                        "evidence_already_recorded",
                        "A live evidence record already exists for this order version.",
                        "assignment_id",
                    )

            result = self._validate_evidence_values(
                order.assembly_type, check1, check2, relief, atmospheric_port_opened
            )
            sequence, evidence_id = self._allocate_evidence_id()
            evidence = _build_model(
                FieldTestEvidence,
                evidence_id=evidence_id,
                test_order_id=order.test_order_id,
                test_order_version=order.test_order_version,
                assembly_id=order.assembly_id,
                test_date=day_text,
                tester_id=assignment.tester_id,
                check_valve_1_psid=check1,
                check_valve_2_psid=check2,
                relief_valve_psid=relief,
                atmospheric_port_opened=atmospheric_port_opened,
                gauge_id=gauge,
                gauge_serial_number=gauge_row.serial_number,
                gauge_calibration_due_date=gauge_row.calibration_due_date,
                result=result,
                status="ACTIVE",
                created_at=self.config.current_time,
                void_reason=None,
                voided_at=None,
                replaces_evidence_id=None,
                superseded_by_evidence_id=None,
            )
            evidence_map = dict(self.config.field_test_evidence)
            evidence_map[evidence_id] = evidence
            assignments = dict(self.config.field_test_assignments)
            assignments[identifier] = assignment.model_copy(
                update={"status": "COMPLETED", "completed_at": self.config.current_time}
            )
            self.config.evidence_seq = sequence
            self.config.field_test_evidence = evidence_map
            self.config.field_test_assignments = assignments
            return self._evidence_payload(evidence)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def correct_field_test_evidence(
        self,
        evidence_id: str,
        reason: str,
        test_order_id: Optional[str] = None,
        test_order_version: Optional[int] = None,
        test_date: Optional[str] = None,
        tester_id: Optional[str] = None,
        check_valve_1_psid: Optional[float] = None,
        check_valve_2_psid: Optional[float] = None,
        relief_valve_psid: Optional[float] = None,
        atmospheric_port_opened: Optional[bool] = None,
        gauge_id: Optional[str] = None,
    ) -> dict:
        """Correct wrong or mis-keyed evidence by voiding it and creating a replacement.

        Omitted replacement fields are taken from the predecessor. The predecessor is
        kept as VOID with the stated reason and the new ACTIVE record sets
        replaces_evidence_id; any report version citing the predecessor becomes
        visibly evidence_invalidated.

        Args:
            evidence_id: ACTIVE evidence ID from list_field_test_evidence.
            reason: Stated correction reason stored on the voided predecessor.
            test_order_id: Optional replacement order business ID.
            test_order_version: Optional replacement order version, must be current and ISSUED.
            test_date: Optional replacement YYYY-MM-DD date in America/New_York.
            tester_id: Optional replacement tester ID, credentialed on the resulting date.
            check_valve_1_psid: Optional replacement first-check pressure in psid, >= 0.
            check_valve_2_psid: Optional replacement second-check pressure; 0.0 when not applicable.
            relief_valve_psid: Optional replacement relief-valve pressure; 0.0 when not applicable.
            atmospheric_port_opened: Optional DCDA atmospheric-port result; required for DCDA.
            gauge_id: Optional replacement gauge ID, calibrated on the resulting date.

        Returns:
            dict: The new ACTIVE evidence with its derived result and replaces_evidence_id,
            or an error envelope when no change was supplied or the result is invalid.
        """
        try:
            identifier = _require_text(evidence_id, "evidence_id")
            why = _require_text(reason, "reason")
            replacements = (
                test_order_id,
                test_order_version,
                test_date,
                tester_id,
                check_valve_1_psid,
                check_valve_2_psid,
                relief_valve_psid,
                atmospheric_port_opened,
                gauge_id,
            )
            if all(value is None for value in replacements):
                raise _Refusal("no_changes", "At least one replacement value is required.", "evidence_id")

            predecessor = self.config.field_test_evidence.get(identifier)
            if predecessor is None:
                raise _Refusal(
                    "evidence_not_found",
                    "No evidence record " + repr(identifier) + " exists; read list_field_test_evidence.",
                    "evidence_id",
                )
            if predecessor.status != "ACTIVE":
                raise _Refusal(
                    "evidence_not_active", "Only ACTIVE evidence can be corrected.", "evidence_id"
                )

            order_id = (
                predecessor.test_order_id
                if test_order_id is None
                else _require_text(test_order_id, "test_order_id")
            )
            version = (
                predecessor.test_order_version
                if test_order_version is None
                else _require_integer(test_order_version, "test_order_version", 1)
            )
            day_text = predecessor.test_date if test_date is None else test_date
            day = _require_calendar_date(day_text, "test_date")
            tester = (
                predecessor.tester_id if tester_id is None else _require_text(tester_id, "tester_id")
            )
            check1 = (
                predecessor.check_valve_1_psid
                if check_valve_1_psid is None
                else _require_number(check_valve_1_psid, "check_valve_1_psid", 0.0)
            )
            check2 = (
                predecessor.check_valve_2_psid
                if check_valve_2_psid is None
                else _require_number(check_valve_2_psid, "check_valve_2_psid", 0.0)
            )
            relief = (
                predecessor.relief_valve_psid
                if relief_valve_psid is None
                else _require_number(relief_valve_psid, "relief_valve_psid", 0.0)
            )
            port = (
                predecessor.atmospheric_port_opened
                if atmospheric_port_opened is None
                else _require_boolean(atmospheric_port_opened, "atmospheric_port_opened")
            )
            gauge = predecessor.gauge_id if gauge_id is None else _require_text(gauge_id, "gauge_id")

            order = self._find_order(order_id, version)
            if order is None:
                raise _Refusal(
                    "order_not_found",
                    "No received test order version " + str(version) + " exists for test_order_id "
                    + repr(order_id) + "; import the city wire first.",
                    "test_order_id",
                )
            if not self._order_is_current_actionable(order_id, version):
                raise _Refusal(
                    "order_not_current",
                    "The test order version cannot authorize this evidence.",
                    "test_order_version",
                )
            issued_day = self._issued_day(order)
            if day < issued_day:
                raise _Refusal(
                    "date_before_order",
                    "test_date " + day.isoformat() + " precedes the order issue date "
                    + issued_day.isoformat() + " in America/New_York.",
                    "test_date",
                )
            today = self._today()
            if day > today:
                raise _Refusal(
                    "future_test_date",
                    "test_date " + day.isoformat() + " is later than the current date " + today.isoformat()
                    + " in America/New_York.",
                    "test_date",
                )
            if not self._tester_authorized(tester, day):
                raise _Refusal(
                    "tester_not_credentialed",
                    "tester_id " + repr(tester) + " is not ACTIVE and valid on " + day.isoformat() + ".",
                    "tester_id",
                )
            gauge_row = self.config.gauges.get(gauge)
            if gauge_row is None:
                raise _Refusal(
                    "gauge_not_found",
                    "gauge_id " + repr(gauge) + " is not in the gauge inventory; read list_reference_data.",
                    "gauge_id",
                )
            calibrated_to = _loose_date(gauge_row.calibration_due_date)
            if calibrated_to is None or calibrated_to < day:
                raise _Refusal(
                    "gauge_not_calibrated",
                    "gauge_id " + repr(gauge) + " calibration expires " + gauge_row.calibration_due_date
                    + ", before the test date " + day.isoformat() + ".",
                    "gauge_id",
                )
            for evidence in self.config.field_test_evidence.values():
                if evidence.evidence_id == predecessor.evidence_id:
                    continue
                if (
                    evidence.test_order_id == order_id
                    and evidence.test_order_version == version
                    and evidence.status == "ACTIVE"
                ):
                    raise _Refusal(
                        "evidence_already_recorded",
                        "A live evidence record already exists for this order version.",
                        "test_order_id",
                    )

            result = self._validate_evidence_values(order.assembly_type, check1, check2, relief, port)
            sequence, new_id = self._allocate_evidence_id()
            replacement = _build_model(
                FieldTestEvidence,
                evidence_id=new_id,
                test_order_id=order.test_order_id,
                test_order_version=order.test_order_version,
                assembly_id=order.assembly_id,
                test_date=day_text,
                tester_id=tester,
                check_valve_1_psid=check1,
                check_valve_2_psid=check2,
                relief_valve_psid=relief,
                atmospheric_port_opened=port,
                gauge_id=gauge,
                gauge_serial_number=gauge_row.serial_number,
                gauge_calibration_due_date=gauge_row.calibration_due_date,
                result=result,
                status="ACTIVE",
                created_at=self.config.current_time,
                void_reason=None,
                voided_at=None,
                replaces_evidence_id=predecessor.evidence_id,
                superseded_by_evidence_id=None,
            )
            voided = predecessor.model_copy(
                update={
                    "status": "VOID",
                    "void_reason": why,
                    "voided_at": self.config.current_time,
                    "superseded_by_evidence_id": new_id,
                }
            )
            evidence_map = dict(self.config.field_test_evidence)
            evidence_map[predecessor.evidence_id] = voided
            evidence_map[new_id] = replacement
            self.config.evidence_seq = sequence
            self.config.field_test_evidence = evidence_map
            return self._evidence_payload(replacement)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def void_field_test_evidence(self, evidence_id: str, reason: str) -> dict:
        """Retire bad evidence with a stated reason and no replacement.

        The readings and gauge values are preserved, the record becomes VOID, and any
        report version citing it is flagged as evidence_invalidated for a later
        correction or retirement through export_test_report.

        Args:
            evidence_id: ACTIVE evidence ID from list_field_test_evidence.
            reason: Stated reason for retiring the evidence.

        Returns:
            dict: The VOID evidence record with void_reason and voided_at set, or an error
            envelope when the evidence is missing or already VOID.
        """
        try:
            identifier = _require_text(evidence_id, "evidence_id")
            why = _require_text(reason, "reason")
            evidence = self.config.field_test_evidence.get(identifier)
            if evidence is None:
                raise _Refusal(
                    "evidence_not_found",
                    "No evidence record " + repr(identifier) + " exists; read list_field_test_evidence.",
                    "evidence_id",
                )
            if evidence.status != "ACTIVE":
                raise _Refusal(
                    "evidence_not_active", "Only ACTIVE evidence can be voided.", "evidence_id"
                )
            voided = evidence.model_copy(
                update={
                    "status": "VOID",
                    "void_reason": why,
                    "voided_at": self.config.current_time,
                }
            )
            candidate = dict(self.config.field_test_evidence)
            candidate[identifier] = voided
            self.config.field_test_evidence = candidate
            return self._evidence_payload(voided)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_field_test_evidence(
        self,
        test_order_id: Optional[str] = None,
        test_order_version: Optional[int] = None,
        status: Optional[Literal["ACTIVE", "VOID"]] = None,
    ) -> dict:
        """List field evidence, derived results and void/correction history, newest first.

        Use it to confirm which live evidence record may back a report and which records
        were replaced or retired.

        Args:
            test_order_id: Optional order business ID filter.
            test_order_version: Optional order version filter.
            status: Optional status filter, ACTIVE or VOID.

        Returns:
            dict: items (readings, gauge detail, derived result, status, void reason and
            correction links) and total, or an error envelope when a filter is not
            accepted.
        """
        try:
            if test_order_id is not None and not isinstance(test_order_id, str):
                raise _Refusal(
                    "invalid_filter", "test_order_id must be a string business ID or omitted.", "test_order_id"
                )
            if test_order_version is not None:
                _require_integer(test_order_version, "test_order_version", 1)
            if status is not None and status not in ("ACTIVE", "VOID"):
                raise _Refusal("invalid_filter", "status must be ACTIVE or VOID.", "status")

            rows = list(self.config.field_test_evidence.values())
            if test_order_id is not None:
                rows = [row for row in rows if row.test_order_id == test_order_id]
            if test_order_version is not None:
                rows = [row for row in rows if row.test_order_version == test_order_version]
            if status is not None:
                rows = [row for row in rows if row.status == status]

            items = [self._evidence_payload(row) for row in rows]
            items.sort(key=lambda item: (item["created_at"], item["evidence_id"]), reverse=True)
            return {"items": items, "total": len(items)}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def export_test_report(
        self,
        test_report_id: str,
        test_report_version: int,
        status: Literal["FINAL", "VOID"],
        evidence_id: Optional[str] = None,
    ) -> dict:
        """Export a versioned flat test-report wire to BrookhavenWaterCC.

        Version 1 starts a report from live ACTIVE evidence whose order version is still
        the current ISSUED version; a later version corrects the same business ID, and a
        VOID version retires it terminally. A FINAL report never clears compliance.

        Args:
            test_report_id: Report business ID; reuse the same ID for corrections or
                retirement.
            test_report_version: 1 for a new ID, otherwise exactly one more than the
                highest stored version.
            status: FINAL to issue a report from evidence, VOID to retire the current
                version without any evidence or order check.
            evidence_id: Required for FINAL, must be omitted for VOID.

        Returns:
            dict: Exactly the twelve wire keys (report and order IDs/versions, assembly,
            test date, tester, three psid readings, result, status) or an error envelope
            naming the rejecting field.
        """
        try:
            report_id = _require_text(test_report_id, "test_report_id")
            version = _require_integer(test_report_version, "test_report_version", 1)
            if status not in ("FINAL", "VOID"):
                raise _Refusal("invalid_value", "status must be FINAL or VOID.", "status")

            existing = self._report_versions(report_id)
            highest = existing[-1] if existing else None
            if highest is not None and highest.status == "VOID":
                raise _Refusal(
                    "report_retired",
                    "test_report_id " + repr(report_id) + " is retired by the VOID version "
                    + str(highest.test_report_version) + "; no later version may be exported.",
                    "test_report_version",
                )
            expected = 1 if highest is None else highest.test_report_version + 1
            if version != expected:
                raise _Refusal(
                    "report_version_not_advancing",
                    "test_report_version must be " + str(expected) + " for test_report_id "
                    + repr(report_id) + ".",
                    "test_report_version",
                )

            if status == "VOID":
                if evidence_id is not None:
                    raise _Refusal(
                        "evidence_not_allowed",
                        "evidence_id must be omitted when retiring a report with a VOID version.",
                        "evidence_id",
                    )
                if highest is None:
                    raise _Refusal(
                        "report_not_found",
                        "No report versions exist for test_report_id " + repr(report_id)
                        + ", so there is nothing to retire.",
                        "test_report_id",
                    )
                retired = _build_model(
                    TestReportVersion,
                    test_report_id=report_id,
                    test_report_version=version,
                    test_order_id=highest.test_order_id,
                    test_order_version=highest.test_order_version,
                    assembly_id=highest.assembly_id,
                    test_date=highest.test_date,
                    tester_id=highest.tester_id,
                    check_valve_1_psid=highest.check_valve_1_psid,
                    check_valve_2_psid=highest.check_valve_2_psid,
                    relief_valve_psid=highest.relief_valve_psid,
                    result=highest.result,
                    status="VOID",
                    evidence_id=highest.evidence_id,
                    exported_at=self.config.current_time,
                    supersedes_version=highest.test_report_version,
                )
                candidate = dict(self.config.test_report_versions)
                candidate[_report_key(report_id, version)] = retired
                self.config.test_report_versions = candidate
                return self._report_wire(retired)

            if evidence_id is None:
                raise _Refusal(
                    "evidence_required", "evidence_id is required to export a FINAL report.", "evidence_id"
                )
            identifier = _require_text(evidence_id, "evidence_id")
            evidence = self.config.field_test_evidence.get(identifier)
            if evidence is None:
                raise _Refusal(
                    "evidence_not_found",
                    "No evidence record " + repr(identifier) + " exists; read list_field_test_evidence.",
                    "evidence_id",
                )
            if evidence.status != "ACTIVE":
                raise _Refusal(
                    "evidence_not_active",
                    "The report cannot be exported from the selected evidence.",
                    "evidence_id",
                )
            order = self._find_order(evidence.test_order_id, evidence.test_order_version)
            if order is None:
                raise _Refusal(
                    "order_not_found",
                    "The evidence cites order version " + str(evidence.test_order_version) + " of "
                    + repr(evidence.test_order_id) + ", which is not stored; import the city wire first.",
                    "evidence_id",
                )
            if not self._order_is_current_actionable(order.test_order_id, order.test_order_version):
                raise _Refusal(
                    "order_not_current",
                    "The evidence cites a test order version that is not the current ISSUED version.",
                    "evidence_id",
                )
            if evidence.assembly_id != order.assembly_id:
                raise _Refusal(
                    "assembly_mismatch",
                    "evidence assembly_id " + repr(evidence.assembly_id) + " does not match the order assembly_id "
                    + repr(order.assembly_id) + ".",
                    "evidence_id",
                )
            test_day = _loose_date(evidence.test_date)
            if test_day is None or not self._tester_authorized(evidence.tester_id, test_day):
                raise _Refusal(
                    "tester_not_credentialed",
                    "tester_id " + repr(evidence.tester_id) + " is not ACTIVE and valid on "
                    + repr(evidence.test_date) + ".",
                    "evidence_id",
                )
            criteria = self.config.assembly_type_criteria.get(order.assembly_type)
            if criteria is None:
                raise _Refusal(
                    "criteria_unavailable",
                    "No assembly-type criteria are configured for assembly_type "
                    + repr(order.assembly_type) + ".",
                    "evidence_id",
                )
            derived = self._derive_result(
                criteria,
                evidence.check_valve_1_psid,
                evidence.check_valve_2_psid,
                evidence.relief_valve_psid,
                evidence.atmospheric_port_opened,
            )
            if derived != evidence.result:
                raise _Refusal(
                    "result_inconsistent",
                    "The evidence result " + repr(evidence.result) + " disagrees with the criteria-derived result "
                    + repr(derived) + "; correct the evidence before exporting a report.",
                    "evidence_id",
                )
            for other in self.config.test_report_versions.values():
                if other.evidence_id == evidence.evidence_id and other.status == "FINAL":
                    raise _Refusal(
                        "evidence_already_reported",
                        "This evidence already supports FINAL report version " + str(other.test_report_version)
                        + " of " + repr(other.test_report_id) + "; correct the evidence or retire that report first.",
                        "evidence_id",
                    )

            report = _build_model(
                TestReportVersion,
                test_report_id=report_id,
                test_report_version=version,
                test_order_id=order.test_order_id,
                test_order_version=order.test_order_version,
                assembly_id=order.assembly_id,
                test_date=evidence.test_date,
                tester_id=evidence.tester_id,
                check_valve_1_psid=evidence.check_valve_1_psid,
                check_valve_2_psid=evidence.check_valve_2_psid,
                relief_valve_psid=evidence.relief_valve_psid,
                result=evidence.result,
                status="FINAL",
                evidence_id=evidence.evidence_id,
                exported_at=self.config.current_time,
                supersedes_version=highest.test_report_version if highest is not None else None,
            )
            candidate = dict(self.config.test_report_versions)
            candidate[_report_key(report_id, version)] = report
            self.config.test_report_versions = candidate
            return self._report_wire(report)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_test_reports(
        self,
        test_report_id: Optional[str] = None,
        current_only: Optional[bool] = None,
    ) -> dict:
        """List every exported report version with currentness and evidence flags.

        Prior FINAL versions are retained with effective_status SUPERSEDED, a VOID version
        is terminal for its business ID, and any version whose cited evidence was voided
        is flagged evidence_invalidated.

        Args:
            test_report_id: Optional report business ID filter.
            current_only: When true, return only the effective current FINAL version of
                each report ID and omit IDs retired by a VOID version; default false.

        Returns:
            dict: items (all twelve wire keys plus evidence_id, exported_at,
            supersedes_version, effective_status, is_current, superseded_by_version,
            supporting_evidence_status, evidence_invalidated) and total, or an error
            envelope for a bad filter.
        """
        try:
            if test_report_id is not None and not isinstance(test_report_id, str):
                raise _Refusal(
                    "invalid_filter", "test_report_id must be a string business ID or omitted.", "test_report_id"
                )
            if current_only is not None and not isinstance(current_only, bool):
                raise _Refusal("invalid_filter", "current_only must be true or false.", "current_only")
            only_current = bool(current_only)

            rows = list(self.config.test_report_versions.values())
            if test_report_id is not None:
                rows = [row for row in rows if row.test_report_id == test_report_id]

            grouped: Dict[str, List[TestReportVersion]] = {}
            for row in rows:
                grouped.setdefault(row.test_report_id, []).append(row)

            items = []
            for report_id in sorted(grouped.keys()):
                versions = sorted(grouped[report_id], key=lambda row: row.test_report_version)
                retired = versions[-1].status == "VOID"
                for index, row in enumerate(versions):
                    next_version = versions[index + 1].test_report_version if index + 1 < len(versions) else None
                    if row.status == "VOID":
                        effective_status = "VOID"
                        is_current = False
                    elif retired:
                        effective_status = "SUPERSEDED"
                        is_current = False
                    elif next_version is None:
                        effective_status = "FINAL"
                        is_current = True
                    else:
                        effective_status = "SUPERSEDED"
                        is_current = False
                    if only_current and not is_current:
                        continue
                    cited = self.config.field_test_evidence.get(row.evidence_id) if row.evidence_id else None
                    supporting_status = cited.status if cited is not None else None
                    item = self._report_wire(row)
                    item.update(
                        {
                            "evidence_id": row.evidence_id,
                            "exported_at": row.exported_at,
                            "supersedes_version": row.supersedes_version,
                            "effective_status": effective_status,
                            "is_current": is_current,
                            "superseded_by_version": next_version,
                            "supporting_evidence_status": supporting_status,
                            "evidence_invalidated": supporting_status == "VOID",
                        }
                    )
                    items.append(item)
            items.sort(
                key=lambda item: (item["exported_at"], item["test_report_id"], item["test_report_version"]),
                reverse=True,
            )
            return {"items": items, "total": len(items)}
        except _Refusal as exc:
            return exc.payload()


TOOL_CLASS = TriCountyBackflow
