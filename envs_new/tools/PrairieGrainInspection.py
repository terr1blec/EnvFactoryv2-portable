"""Prairie Grain Inspection: licensed official corn inspection agency desk.

One family grower corridor around Argenta, Piatt County, Illinois. This member holds the
received official-grade requests, its own sample accession / grading evidence, its own
versioned official certificate exports, and read-only inspector, grade-limit and fee rows.
"""

import math
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

try:
    from zoneinfo import ZoneInfo

    AMERICA_CHICAGO = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover - tzdata unavailable
    AMERICA_CHICAGO = timezone(timedelta(hours=-6), "America/Chicago")

from src.utils.decorator import tool


OPERATOR_INSPECTOR_ID = "INS-0142"
ELEVATOR_SITE_ID = "ELEV-IL-0142"
COMMODITY_CODE = "YELLOW_CORN"
INSTANT_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
LOT_ID_PATTERN = re.compile(r"^LOT-2026-\d{4}$")
SAMPLE_ID_PATTERN = re.compile(r"^SMP-2026-\d{5}$")
CERTIFICATE_ID_PATTERN = r"^OGC-2026-\d{4}$"

REQUEST_TESTS = ("MOISTURE", "TEST_WEIGHT", "DAMAGED_KERNELS", "FOREIGN_MATERIAL")
REQUEST_STATUSES = ("SUBMITTED", "WITHDRAWN")
CERTIFICATE_STATUSES = ("FINAL", "CORRECTED", "VOID")
GRADING_STATUSES = ("ACTIVE", "CITED", "DISCARDED")
CORRECTION_BASES = ("FILE_SAMPLE_RECHECK", "DOCUMENTED_ERROR")
CONDITIONS = ("NORMAL", "MUSTY_OR_SOUR", "COMMERCIALLY_OBJECTIONABLE_ODOR", "HEATING")
MOISTURE_METHODS = ("MOISTURE_METER", "AIR_OVEN")
VOID_REASON_CODES = (
    "SAMPLE_IDENTITY_ERROR",
    "LOT_IDENTITY_ERROR",
    "FACTOR_ERROR",
    "INSTRUMENT_ERROR",
    "RECORDING_ERROR",
    "OTHER",
)

GRADE_ONE = "U.S. NO. 1 YELLOW CORN"
GRADE_TWO = "U.S. NO. 2 YELLOW CORN"
GRADE_THREE = "U.S. NO. 3 YELLOW CORN"
GRADE_FOUR = "U.S. NO. 4 YELLOW CORN"
GRADE_FIVE = "U.S. NO. 5 YELLOW CORN"
SAMPLE_GRADE = "U.S. SAMPLE GRADE"

GRADE_ORDER = (GRADE_ONE, GRADE_TWO, GRADE_THREE, GRADE_FOUR, GRADE_FIVE)
EXPRESSIBLE_GRADES = (GRADE_ONE, GRADE_TWO, GRADE_THREE, SAMPLE_GRADE)

SAMPLE_GRADE_CONDITIONS = [
    "Fails U.S. NO. 5 limits on any factor",
    "Musty, sour or commercially objectionable foreign odor",
    "Heating or otherwise distinctly low quality",
    "Stones, glass or another commercially objectionable foreign substance",
]


# --------------------------------------------------------------------------------------
# shared helpers
# --------------------------------------------------------------------------------------
class _ToolError(Exception):
    """Controlled refusal carrying the native error envelope fields."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _error(exc: _ToolError) -> dict:
    payload: Dict[str, str] = {"code": exc.code, "message": exc.message}
    if exc.field is not None:
        payload["field"] = exc.field
    return {"error": payload, "success": False}


def _validation_refusal(exc: ValidationError) -> dict:
    first = exc.errors()[0] if exc.errors() else {}
    message = str(first.get("msg", "invalid record"))
    location = ".".join(str(part) for part in first.get("loc", ())) or "record"
    return {
        "error": {
            "code": "INVALID_ARGUMENT",
            "message": "The resulting record failed schema validation at " + location + ": " + message,
            "field": location,
        },
        "success": False,
    }


def _require_str(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise _ToolError("INVALID_ARGUMENT", field + " must be a string.", field)
    return value


def _require_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError("INVALID_ARGUMENT", field + " must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _ToolError(
            "INVALID_ARGUMENT",
            field + " must be at least " + str(minimum) + "; got " + str(value) + ".",
            field,
        )
    return value


def _require_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _ToolError("INVALID_ARGUMENT", field + " must be a number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _ToolError("INVALID_ARGUMENT", field + " must be a finite number.", field)
    return number


def _require_enum(value: object, allowed, field: str) -> str:
    options = ", ".join(allowed)
    if not isinstance(value, str) or value not in allowed:
        raise _ToolError(
            "INVALID_ARGUMENT",
            field + " must be one of " + options + "; got " + repr(value) + ".",
            field,
        )
    return value


def _parse_instant(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise _ToolError(
            "INVALID_TIMESTAMP",
            field + " must be an ISO 8601 instant with a timezone offset, for example 2026-10-07T13:30:00Z.",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _ToolError(
            "INVALID_TIMESTAMP",
            field + " is not a valid ISO 8601 instant: " + repr(value) + ".",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _ToolError(
            "INVALID_TIMESTAMP",
            field + " must carry a timezone offset (UTC 'Z' or an equivalent offset).",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _fmt_instant(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime(INSTANT_FORMAT)


def _round1(value: float) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _percent_value(value: object, field: str) -> float:
    number = _require_number(value, field)
    if number < 0.0 or number > 100.0:
        raise _ToolError(
            "VALUE_OUT_OF_RANGE",
            field + " must be between 0.0 and 100.0 percent; got " + str(number) + ".",
            field,
        )
    rounded = _round1(number)
    if rounded < 0.0 or rounded > 100.0:
        raise _ToolError(
            "VALUE_OUT_OF_RANGE",
            field + " must be between 0.0 and 100.0 percent after rounding to one decimal; got "
            + str(rounded) + ".",
            field,
        )
    return rounded


def _test_weight_value(value: object, field: str) -> float:
    number = _require_number(value, field)
    if number <= 0.0:
        raise _ToolError(
            "VALUE_OUT_OF_RANGE",
            field + " must be a positive lb/bu test weight; got " + str(number) + ".",
            field,
        )
    rounded = _round1(number)
    if rounded <= 0.0:
        raise _ToolError(
            "VALUE_OUT_OF_RANGE",
            field + " rounds to " + str(rounded) + " lb/bu; a positive one-decimal test weight is required.",
            field,
        )
    return rounded


def _require_tests(value: object) -> List[str]:
    if not isinstance(value, (list, tuple)):
        raise _ToolError(
            "INVALID_ARGUMENT",
            "requested_tests must be an array of MOISTURE, TEST_WEIGHT, DAMAGED_KERNELS, FOREIGN_MATERIAL.",
            "requested_tests",
        )
    if len(value) == 0:
        raise _ToolError(
            "INVALID_ARGUMENT",
            "requested_tests must contain at least one of MOISTURE, TEST_WEIGHT, DAMAGED_KERNELS, FOREIGN_MATERIAL.",
            "requested_tests",
        )
    return [_require_enum(item, REQUEST_TESTS, "requested_tests") for item in value]


def _limit_rows(limits) -> List[tuple]:
    rows: List[tuple] = []
    for grade in GRADE_ORDER:
        row = limits.get(grade)
        if row is None:
            continue
        if isinstance(row, dict):
            rows.append(
                (
                    grade,
                    row.get("min_test_weight_lb_bu"),
                    row.get("max_moisture_percent"),
                    row.get("max_damaged_kernels_percent"),
                    row.get("max_foreign_material_percent"),
                )
            )
        else:
            rows.append(
                (
                    grade,
                    row.min_test_weight_lb_bu,
                    row.max_moisture_percent,
                    row.max_damaged_kernels_percent,
                    row.max_foreign_material_percent,
                )
            )
    return rows


def _grade_from_rows(rows, condition, moisture, test_weight, damaged, foreign) -> str:
    if condition != "NORMAL":
        return SAMPLE_GRADE
    for grade, min_tw, max_moisture, max_damaged, max_foreign in rows:
        if min_tw is None:
            continue
        if (
            test_weight >= min_tw
            and moisture <= max_moisture
            and damaged <= max_damaged
            and foreign <= max_foreign
        ):
            return grade
    return SAMPLE_GRADE


def _is_expressible(grade: str) -> bool:
    return grade in EXPRESSIBLE_GRADES


# --------------------------------------------------------------------------------------
# database schema
# --------------------------------------------------------------------------------------
class ReceivedInspectionRequest(BaseModel):
    """One received version of the elevator's official-grade request, verbatim on the wire."""

    request_id: str = Field(description="Elevator-minted request identifier; groups all versions.")
    request_version: int = Field(ge=1, description="Version number, integer at least 1; highest received version is current.")
    lot_id: str = Field(description="Elevator-minted lot id matching LOT-2026-####; never minted here.")
    sample_id: str = Field(description="Elevator-minted sample id matching SMP-2026-#####; never minted here.")
    commodity: Literal["YELLOW_CORN"] = Field(default="YELLOW_CORN", description="Closed value YELLOW_CORN.")
    requested_tests: List[Literal["MOISTURE", "TEST_WEIGHT", "DAMAGED_KERNELS", "FOREIGN_MATERIAL"]] = Field(
        min_length=1,
        description="Non-empty array of the tests the elevator requested; governs the service requested, not which factors the certificate carries.",
    )
    elevator_site_id: str = Field(description="Shared elevator site reference; ELEV-IL-0142 for this corridor.")
    submitted_at: str = Field(description="ISO 8601 instant the elevator submitted this version.")
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(description="SUBMITTED or WITHDRAWN; the highest version's value is current.")
    predecessor_request_version: Optional[int] = Field(
        default=None,
        description="Previous request_version; null only for version 1 and otherwise the immediately prior received version.",
    )


class GradingRecord(BaseModel):
    """Local sample accession and examination evidence behind a certificate."""

    grading_id: str = Field(description="Local identifier GRD-2026-#### minted at creation.")
    request_id: str = Field(description="Request the grading answers.")
    request_version: int = Field(ge=1, description="Request version current when the evidence was recorded.")
    sample_id: str = Field(description="Elevator-minted sample id, echoed verbatim.")
    lot_id: str = Field(description="Elevator-minted lot id, echoed verbatim.")
    commodity: Literal["YELLOW_CORN"] = Field(default="YELLOW_CORN", description="YELLOW_CORN.")
    sample_accessioned_at: str = Field(description="Instant the physical sample was accessioned.")
    retained_sample_location: str = Field(description="Where the file sample is retained for a later re-check.")
    inspector_id: str = Field(description="Licensed inspector who signed; fixed to the signed-in operator INS-0142.")
    performed_at: str = Field(description="Instant the grading or re-check was performed.")
    moisture_percent: float = Field(ge=0.0, le=100.0, description="Moisture percent, one decimal.")
    test_weight_lb_bu: float = Field(gt=0.0, description="Test weight lb/bu, one decimal.")
    damaged_kernels_percent: float = Field(ge=0.0, le=100.0, description="Total damaged kernels percent, one decimal.")
    foreign_material_percent: float = Field(ge=0.0, le=100.0, description="Foreign material percent, one decimal; compared with the BCFM limit.")
    condition: Literal["NORMAL", "MUSTY_OR_SOUR", "COMMERCIALLY_OBJECTIONABLE_ODOR", "HEATING"] = Field(
        description="Condition finding; any non-NORMAL value yields U.S. SAMPLE GRADE."
    )
    moisture_method: Literal["MOISTURE_METER", "AIR_OVEN"] = Field(description="Official moisture method used.")
    official_grade: Literal[
        "U.S. NO. 1 YELLOW CORN",
        "U.S. NO. 2 YELLOW CORN",
        "U.S. NO. 3 YELLOW CORN",
        "U.S. NO. 4 YELLOW CORN",
        "U.S. NO. 5 YELLOW CORN",
        "U.S. SAMPLE GRADE",
    ] = Field(description="Computed grade; No.4 and No.5 are not certificate-expressible.")
    certificate_eligible: bool = Field(default=False, description="True only for U.S. NO. 1-3 and U.S. SAMPLE GRADE.")
    evidence_basis: Literal["ORIGINAL", "FILE_SAMPLE_RECHECK", "DOCUMENTED_ERROR"] = Field(
        description="ORIGINAL, FILE_SAMPLE_RECHECK or DOCUMENTED_ERROR."
    )
    status: Literal["ACTIVE", "CITED", "DISCARDED"] = Field(description="ACTIVE, CITED or DISCARDED.")
    certificate_id: Optional[str] = Field(default=None, description="Certificate that cites this grading; null until export.")


class InspectionCertificateVersion(BaseModel):
    """One exported official certificate version; the complete inspection_certificate wire record."""

    certificate_id: str = Field(pattern=CERTIFICATE_ID_PATTERN, description="Agency-minted OGC-2026-####; one certificate_id grades one sample.")
    certificate_version: int = Field(ge=1, description="Version number at least 1; each correction or void increments by one.")
    request_id: str = Field(description="Request named by the certificate.")
    sample_id: str = Field(description="Elevator-minted sample id; one certificate_id grades exactly one sample.")
    lot_id: str = Field(description="Elevator-minted lot id.")
    commodity: Literal["YELLOW_CORN"] = Field(default="YELLOW_CORN", description="YELLOW_CORN.")
    official_grade: Literal[
        "U.S. NO. 1 YELLOW CORN",
        "U.S. NO. 2 YELLOW CORN",
        "U.S. NO. 3 YELLOW CORN",
        "U.S. SAMPLE GRADE",
    ] = Field(description="Closed official grade carried on the wire.")
    moisture_percent: float = Field(ge=0.0, le=100.0, description="Moisture percent, one decimal.")
    test_weight_lb_bu: float = Field(gt=0.0, description="Test weight lb/bu, one decimal.")
    damaged_kernels_percent: float = Field(ge=0.0, le=100.0, description="Total damaged kernels percent, one decimal.")
    foreign_material_percent: float = Field(ge=0.0, le=100.0, description="Foreign material percent, one decimal.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="FINAL, CORRECTED or VOID; VOID is terminal.")
    predecessor_certificate_version: Optional[int] = Field(
        default=None, description="Previous certificate_version; null only for version 1."
    )
    issued_at: str = Field(description="Instant the original grading was performed; unchanged on every later version.")
    source_grading_id: str = Field(description="Local grading that supplied this version's factors; not exported.")
    void_reason_code: Optional[
        Literal[
            "SAMPLE_IDENTITY_ERROR",
            "LOT_IDENTITY_ERROR",
            "FACTOR_ERROR",
            "INSTRUMENT_ERROR",
            "RECORDING_ERROR",
            "OTHER",
        ]
    ] = Field(default=None, description="Local reason for a VOID version; not part of the wire payload.")


class LicensedInspector(BaseModel):
    """Reference roster row for an inspector licensed to sign official corn grades."""

    inspector_id: str = Field(description="License id; INS-0142 is the signed-in operator.")
    name: str = Field(description="Inspector name.")
    licensed_grains: List[str] = Field(default_factory=list, description="Commodity codes the inspector may grade.")
    license_expires_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Last licensed date in America/Chicago.")
    status: Literal["ACTIVE", "INACTIVE"] = Field(description="ACTIVE or INACTIVE.")


class CornGradeLimit(BaseModel):
    """Reference grade-limit row for shelled yellow corn."""

    grade: Literal[
        "U.S. NO. 1 YELLOW CORN",
        "U.S. NO. 2 YELLOW CORN",
        "U.S. NO. 3 YELLOW CORN",
        "U.S. NO. 4 YELLOW CORN",
        "U.S. NO. 5 YELLOW CORN",
    ] = Field(description="Grade described by this row.")
    min_test_weight_lb_bu: float = Field(gt=0.0, description="Minimum test weight lb/bu; inclusive lower limit.")
    max_moisture_percent: float = Field(ge=0.0, le=100.0, description="Maximum moisture percent; inclusive upper limit.")
    max_damaged_kernels_percent: float = Field(ge=0.0, le=100.0, description="Maximum total damaged kernels percent; inclusive.")
    max_foreign_material_percent: float = Field(ge=0.0, le=100.0, description="Maximum foreign material / BCFM percent used here; inclusive.")
    certificate_expressible: bool = Field(default=False, description="True for U.S. NO. 1-3 YELLOW CORN and false for U.S. NO. 4-5.")


class FeeScheduleRow(BaseModel):
    """Read-only official-service fee reference row; never a wire field."""

    service_code: Literal["MOISTURE", "TEST_WEIGHT", "FULL_GRADE"] = Field(description="MOISTURE, TEST_WEIGHT or FULL_GRADE.")
    description: str = Field(description="Human-readable service name.")
    fee_usd: float = Field(ge=0.0, description="Fee in USD with two decimal places.")


def _seed_inspectors() -> Dict[str, LicensedInspector]:
    return {
        "INS-0142": LicensedInspector(
            inspector_id="INS-0142",
            name="D. Whitcomb",
            licensed_grains=["YELLOW_CORN", "SOYBEAN"],
            license_expires_on="2027-06-30",
            status="ACTIVE",
        ),
        "INS-0187": LicensedInspector(
            inspector_id="INS-0187",
            name="M. Kessler",
            licensed_grains=["YELLOW_CORN"],
            license_expires_on="2026-12-31",
            status="ACTIVE",
        ),
    }


def _seed_grade_limits() -> Dict[str, CornGradeLimit]:
    return {
        GRADE_ONE: CornGradeLimit(
            grade=GRADE_ONE,
            min_test_weight_lb_bu=56.0,
            max_moisture_percent=14.0,
            max_damaged_kernels_percent=3.0,
            max_foreign_material_percent=2.0,
            certificate_expressible=True,
        ),
        GRADE_TWO: CornGradeLimit(
            grade=GRADE_TWO,
            min_test_weight_lb_bu=54.0,
            max_moisture_percent=15.0,
            max_damaged_kernels_percent=5.0,
            max_foreign_material_percent=3.0,
            certificate_expressible=True,
        ),
        GRADE_THREE: CornGradeLimit(
            grade=GRADE_THREE,
            min_test_weight_lb_bu=52.0,
            max_moisture_percent=15.5,
            max_damaged_kernels_percent=7.0,
            max_foreign_material_percent=4.0,
            certificate_expressible=True,
        ),
        GRADE_FOUR: CornGradeLimit(
            grade=GRADE_FOUR,
            min_test_weight_lb_bu=49.0,
            max_moisture_percent=16.0,
            max_damaged_kernels_percent=10.0,
            max_foreign_material_percent=5.0,
            certificate_expressible=False,
        ),
        GRADE_FIVE: CornGradeLimit(
            grade=GRADE_FIVE,
            min_test_weight_lb_bu=46.0,
            max_moisture_percent=16.5,
            max_damaged_kernels_percent=15.0,
            max_foreign_material_percent=7.0,
            certificate_expressible=False,
        ),
    }


def _seed_fees() -> Dict[str, FeeScheduleRow]:
    return {
        "MOISTURE": FeeScheduleRow(service_code="MOISTURE", description="Moisture determination", fee_usd=12.00),
        "TEST_WEIGHT": FeeScheduleRow(service_code="TEST_WEIGHT", description="Test weight determination", fee_usd=8.00),
        "FULL_GRADE": FeeScheduleRow(service_code="FULL_GRADE", description="Full official grade determination", fee_usd=34.00),
    }


class PrairieGrainInspectionState(BaseModel):
    """Complete state of the Prairie Grain Inspection desk."""

    current_time: str = Field(default="2026-10-05T13:00:00+00:00", description="Current instant, ISO 8601, stamped by the runtime.")
    requests: Dict[str, ReceivedInspectionRequest] = Field(
        default_factory=dict, description="Received request versions keyed by request_id#vN."
    )
    gradings: Dict[str, GradingRecord] = Field(default_factory=dict, description="Local grading and accession records keyed by grading_id.")
    certificates: Dict[str, InspectionCertificateVersion] = Field(
        default_factory=dict, description="Exported certificate versions keyed by certificate_id#vN."
    )
    inspectors: Dict[str, LicensedInspector] = Field(default_factory=_seed_inspectors, description="Licensed-inspector roster keyed by license id.")
    grade_limits: Dict[str, CornGradeLimit] = Field(default_factory=_seed_grade_limits, description="Corn grade-limit table keyed by grade.")
    fees: Dict[str, FeeScheduleRow] = Field(default_factory=_seed_fees, description="Official-service fee roster keyed by service code.")
    grading_seq: int = Field(default=0, ge=0, description="Counter behind local GRD-2026-#### identifiers.")
    certificate_seq: int = Field(default=0, ge=0, description="Counter behind OGC-2026-#### certificate identifiers.")


DATABASE_SCHEMA = [
    ReceivedInspectionRequest,
    GradingRecord,
    InspectionCertificateVersion,
    LicensedInspector,
    CornGradeLimit,
    FeeScheduleRow,
    PrairieGrainInspectionState,
]


AUTHORING_POLICY = {
    "seed": ["/inspectors", "/grade_limits", "/fees"],
    "advance": [],
    "protected": [
        "/requests/*/request_id",
        "/requests/*/request_version",
        "/gradings/*/grading_id",
        "/certificates/*/certificate_id",
        "/certificates/*/certificate_version",
        "/certificates/*/issued_at",
    ],
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants Seed/Advance must not break. Never mutates its inputs."""
    requests = after.get("requests") or {}
    gradings = after.get("gradings") or {}
    certificates = after.get("certificates") or {}
    limits = after.get("grade_limits") or {}

    for key, row in (before.get("requests") or {}).items():
        if requests.get(key) != row:
            raise ValueError("request version '" + str(key) + "' was changed or removed; sent request versions are immutable.")
    for key, row in (before.get("certificates") or {}).items():
        if certificates.get(key) != row:
            raise ValueError("certificate version '" + str(key) + "' was changed or removed; sent certificate versions are immutable.")

    by_request: Dict[str, List[dict]] = {}
    for row in requests.values():
        by_request.setdefault(row.get("request_id"), []).append(row)
    for request_id in sorted(by_request):
        rows = sorted(by_request[request_id], key=lambda item: item.get("request_version") or 0)
        for index, row in enumerate(rows, start=1):
            if row.get("request_version") != index:
                raise ValueError(
                    "request '" + str(request_id) + "' has non-contiguous versions; expected request_version " + str(index)
                    + " but found " + str(row.get("request_version")) + "."
                )
            expected_pred = None if index == 1 else index - 1
            if row.get("predecessor_request_version") != expected_pred:
                raise ValueError(
                    "request '" + str(request_id) + "' version " + str(index) + " has predecessor_request_version "
                    + str(row.get("predecessor_request_version")) + "; expected " + str(expected_pred) + "."
                )

    certificate_ids = {row.get("certificate_id") for row in certificates.values()}
    limit_rows = _limit_rows(limits)
    for key, grading in gradings.items():
        request_id = grading.get("request_id")
        versions = by_request.get(request_id)
        if not versions:
            raise ValueError(
                "grading '" + str(key) + "' cites request_id '" + str(request_id)
                + "', which has no received request versions; import that request first."
            )
        if grading.get("sample_id") not in {row.get("sample_id") for row in versions}:
            raise ValueError(
                "grading '" + str(key) + "' names sample_id '" + str(grading.get("sample_id"))
                + "', which request '" + str(request_id) + "' never named."
            )
        cert_id = grading.get("certificate_id")
        if cert_id is not None:
            if grading.get("status") != "CITED":
                raise ValueError(
                    "grading '" + str(key) + "' has certificate_id '" + str(cert_id) + "' but status '"
                    + str(grading.get("status")) + "'; a cited grading must have status CITED."
                )
            if cert_id not in certificate_ids:
                raise ValueError(
                    "grading '" + str(key) + "' cites certificate_id '" + str(cert_id) + "', which does not exist in /certificates."
                )
        elif grading.get("status") == "CITED":
            raise ValueError("grading '" + str(key) + "' has status CITED but certificate_id null.")
        factors = (
            grading.get("moisture_percent"),
            grading.get("test_weight_lb_bu"),
            grading.get("damaged_kernels_percent"),
            grading.get("foreign_material_percent"),
        )
        if any(value is None for value in factors):
            raise ValueError("grading '" + str(key) + "' is missing one of the four grade factors.")
        expected = _grade_from_rows(limit_rows, grading.get("condition"), factors[0], factors[1], factors[2], factors[3])
        if expected != grading.get("official_grade"):
            raise ValueError(
                "grading '" + str(key) + "' stores official_grade '" + str(grading.get("official_grade"))
                + "' but its factors and condition recompute to '" + str(expected) + "'."
            )

    groups: Dict[str, List[dict]] = {}
    for row in certificates.values():
        groups.setdefault(row.get("certificate_id"), []).append(row)
    for certificate_id in sorted(groups):
        rows = sorted(groups[certificate_id], key=lambda item: item.get("certificate_version") or 0)
        first = rows[0]
        if first.get("request_id") not in by_request:
            raise ValueError(
                "certificate '" + str(certificate_id) + "' cites request_id '" + str(first.get("request_id"))
                + "', which has no received request versions."
            )
        for index, row in enumerate(rows, start=1):
            version = row.get("certificate_version")
            if version != index:
                raise ValueError(
                    "certificate '" + str(certificate_id) + "' has non-contiguous versions; expected certificate_version "
                    + str(index) + " but found " + str(version) + "."
                )
            expected_pred = None if index == 1 else index - 1
            if row.get("predecessor_certificate_version") != expected_pred:
                raise ValueError(
                    "certificate '" + str(certificate_id) + "' version " + str(index) + " has predecessor_certificate_version "
                    + str(row.get("predecessor_certificate_version")) + "; expected " + str(expected_pred) + "."
                )
            for field_name in ("request_id", "sample_id", "lot_id", "commodity"):
                if row.get(field_name) != first.get(field_name):
                    raise ValueError(
                        "certificate '" + str(certificate_id) + "' version " + str(version) + " changes " + field_name
                        + "; every version must keep the identity of version 1."
                    )
            if row.get("issued_at") != first.get("issued_at"):
                raise ValueError(
                    "certificate '" + str(certificate_id) + "' version " + str(version) + " has issued_at '"
                    + str(row.get("issued_at")) + "' but version 1 issued_at is '" + str(first.get("issued_at")) + "'."
                )
            if index == 1 and row.get("status") != "FINAL":
                raise ValueError("certificate '" + str(certificate_id) + "' version 1 must have status FINAL.")
            if index > 1 and row.get("status") == "FINAL":
                raise ValueError("certificate '" + str(certificate_id) + "' version " + str(version) + " must be CORRECTED or VOID.")
            if index > 1 and rows[index - 2].get("status") == "VOID":
                raise ValueError(
                    "certificate '" + str(certificate_id) + "' version " + str(version) + " follows a VOID version; VOID is terminal."
                )
            source = gradings.get(row.get("source_grading_id"))
            if source is None:
                raise ValueError(
                    "certificate '" + str(certificate_id) + "' version " + str(version) + " cites source_grading_id '"
                    + str(row.get("source_grading_id")) + "', which does not exist in /gradings."
                )
            if source.get("sample_id") != row.get("sample_id") or source.get("lot_id") != row.get("lot_id"):
                raise ValueError(
                    "certificate '" + str(certificate_id) + "' version " + str(version) + " cites grading '"
                    + str(row.get("source_grading_id")) + "' for sample '" + str(source.get("sample_id")) + "' lot '"
                    + str(source.get("lot_id")) + "'; expected sample '" + str(row.get("sample_id")) + "' lot '"
                    + str(row.get("lot_id")) + "'."
                )
            if row.get("status") != "VOID" and source.get("official_grade") != row.get("official_grade"):
                raise ValueError(
                    "certificate '" + str(certificate_id) + "' version " + str(version) + " grade '"
                    + str(row.get("official_grade")) + "' differs from its source grading grade '"
                    + str(source.get("official_grade")) + "'."
                )


# --------------------------------------------------------------------------------------
# serializers
# --------------------------------------------------------------------------------------
def _request_wire(row: ReceivedInspectionRequest) -> dict:
    return {
        "request_id": row.request_id,
        "request_version": row.request_version,
        "lot_id": row.lot_id,
        "sample_id": row.sample_id,
        "commodity": row.commodity,
        "requested_tests": list(row.requested_tests),
        "elevator_site_id": row.elevator_site_id,
        "submitted_at": row.submitted_at,
        "status": row.status,
        "predecessor_request_version": row.predecessor_request_version,
    }


def _grading_view(row: GradingRecord) -> dict:
    return {
        "grading_id": row.grading_id,
        "request_id": row.request_id,
        "request_version": row.request_version,
        "sample_id": row.sample_id,
        "lot_id": row.lot_id,
        "commodity": row.commodity,
        "sample_accessioned_at": row.sample_accessioned_at,
        "retained_sample_location": row.retained_sample_location,
        "inspector_id": row.inspector_id,
        "performed_at": row.performed_at,
        "moisture_percent": row.moisture_percent,
        "test_weight_lb_bu": row.test_weight_lb_bu,
        "damaged_kernels_percent": row.damaged_kernels_percent,
        "foreign_material_percent": row.foreign_material_percent,
        "condition": row.condition,
        "moisture_method": row.moisture_method,
        "official_grade": row.official_grade,
        "certificate_eligible": _is_expressible(row.official_grade),
        "evidence_basis": row.evidence_basis,
        "status": row.status,
        "certificate_id": row.certificate_id,
    }


def _certificate_wire(row: InspectionCertificateVersion) -> dict:
    return {
        "certificate_id": row.certificate_id,
        "certificate_version": row.certificate_version,
        "request_id": row.request_id,
        "sample_id": row.sample_id,
        "lot_id": row.lot_id,
        "commodity": row.commodity,
        "official_grade": row.official_grade,
        "moisture_percent": row.moisture_percent,
        "test_weight_lb_bu": row.test_weight_lb_bu,
        "damaged_kernels_percent": row.damaged_kernels_percent,
        "foreign_material_percent": row.foreign_material_percent,
        "status": row.status,
        "predecessor_certificate_version": row.predecessor_certificate_version,
        "issued_at": row.issued_at,
    }


# --------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------
class PrairieGrainInspection:
    """Licensed official-inspection agency desk for the Piatt County corn corridor."""

    def __init__(self, config: dict):
        self.config = PrairieGrainInspectionState(**config)

    # ---------------------------------------------------------------- private helpers
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _request_versions(self, request_id: str) -> List[ReceivedInspectionRequest]:
        rows = [row for row in self.config.requests.values() if row.request_id == request_id]
        rows.sort(key=lambda row: row.request_version)
        return rows

    def _current_request(self, request_id: str) -> Optional[ReceivedInspectionRequest]:
        rows = self._request_versions(request_id)
        return rows[-1] if rows else None

    def _certificate_versions(self, certificate_id: str) -> List[InspectionCertificateVersion]:
        rows = [row for row in self.config.certificates.values() if row.certificate_id == certificate_id]
        rows.sort(key=lambda row: row.certificate_version)
        return rows

    def _current_certificate(self, certificate_id: str) -> Optional[InspectionCertificateVersion]:
        rows = self._certificate_versions(certificate_id)
        return rows[-1] if rows else None

    def _live_certificate_for_sample(self, sample_id: str) -> Optional[InspectionCertificateVersion]:
        for certificate_id in sorted({row.certificate_id for row in self.config.certificates.values() if row.sample_id == sample_id}):
            current = self._current_certificate(certificate_id)
            if current is not None and current.status != "VOID":
                return current
        return None

    def _compute_grade(self, moisture: float, test_weight: float, damaged: float, foreign: float, condition: str) -> str:
        return _grade_from_rows(_limit_rows(self.config.grade_limits), condition, moisture, test_weight, damaged, foreign)

    def _check_operator(self) -> None:
        inspector = self.config.inspectors.get(OPERATOR_INSPECTOR_ID)
        if inspector is None:
            raise _ToolError(
                "INSPECTOR_NOT_LICENSED",
                "The signed-in inspector " + OPERATOR_INSPECTOR_ID + " is not on the licensed-inspector roster; no grading was recorded.",
                "inspector_id",
            )
        if inspector.status != "ACTIVE":
            raise _ToolError(
                "INSPECTOR_NOT_LICENSED",
                "Inspector " + OPERATOR_INSPECTOR_ID + " has status " + inspector.status + "; only an ACTIVE licence may sign a corn grade.",
                "inspector_id",
            )
        if COMMODITY_CODE not in list(inspector.licensed_grains):
            raise _ToolError(
                "INSPECTOR_NOT_LICENSED",
                "Inspector " + OPERATOR_INSPECTOR_ID + " is not licensed for " + COMMODITY_CODE + "; no grading was recorded.",
                "inspector_id",
            )
        today = self._now().astimezone(AMERICA_CHICAGO).date()
        expires_on = datetime.strptime(inspector.license_expires_on, "%Y-%m-%d").date()
        if today > expires_on:
            raise _ToolError(
                "INSPECTOR_LICENSE_EXPIRED",
                "Inspector " + OPERATOR_INSPECTOR_ID + " licence expired on " + inspector.license_expires_on
                + " (America/Chicago); today is " + today.isoformat() + ", so no grading was recorded.",
                "inspector_id",
            )

    def _assert_grade_consistent(self, grading: GradingRecord) -> None:
        expected = self._compute_grade(
            grading.moisture_percent,
            grading.test_weight_lb_bu,
            grading.damaged_kernels_percent,
            grading.foreign_material_percent,
            grading.condition,
        )
        if expected != grading.official_grade:
            raise _ToolError(
                "GRADE_MISMATCH",
                "Grading " + grading.grading_id + " stores " + grading.official_grade
                + " but its factors and condition recompute to " + expected + "; no certificate was issued.",
                "official_grade",
            )

    def _alloc_grading_id(self):
        taken = set(self.config.gradings)
        sequence = self.config.grading_seq
        while True:
            sequence += 1
            candidate = "GRD-2026-" + str(sequence).zfill(4)
            if candidate not in taken:
                return candidate, sequence

    def _alloc_certificate_id(self):
        taken = {row.certificate_id for row in self.config.certificates.values()}
        sequence = self.config.certificate_seq
        while True:
            sequence += 1
            candidate = "OGC-2026-" + str(sequence).zfill(4)
            if candidate not in taken:
                return candidate, sequence

    def _cert_key(self, certificate_id: str, version: int) -> str:
        return certificate_id + "#v" + str(version)

    def _create_grading(
        self,
        request_id: str,
        request_version: int,
        sample_id: str,
        lot_id: str,
        sample_accessioned_at: str,
        retained_sample_location: str,
        performed_at: str,
        moisture_percent: float,
        test_weight_lb_bu: float,
        damaged_kernels_percent: float,
        foreign_material_percent: float,
        condition: str,
        moisture_method: str,
        evidence_basis: str,
    ) -> GradingRecord:
        grade = self._compute_grade(
            moisture_percent, test_weight_lb_bu, damaged_kernels_percent, foreign_material_percent, condition
        )
        grading_id, sequence = self._alloc_grading_id()
        row = GradingRecord(
            grading_id=grading_id,
            request_id=request_id,
            request_version=request_version,
            sample_id=sample_id,
            lot_id=lot_id,
            commodity=COMMODITY_CODE,
            sample_accessioned_at=sample_accessioned_at,
            retained_sample_location=retained_sample_location,
            inspector_id=OPERATOR_INSPECTOR_ID,
            performed_at=performed_at,
            moisture_percent=moisture_percent,
            test_weight_lb_bu=test_weight_lb_bu,
            damaged_kernels_percent=damaged_kernels_percent,
            foreign_material_percent=foreign_material_percent,
            condition=condition,
            moisture_method=moisture_method,
            official_grade=grade,
            certificate_eligible=_is_expressible(grade),
            evidence_basis=evidence_basis,
            status="ACTIVE",
            certificate_id=None,
        )
        self.config.grading_seq = sequence
        self.config.gradings[row.grading_id] = row
        return row

    # ---------------------------------------------------------------------- tools
    @tool
    def import_inspection_request(
        self,
        request_id: str,
        request_version: int,
        lot_id: str,
        sample_id: str,
        commodity: Literal["YELLOW_CORN"],
        requested_tests: List[Literal["MOISTURE", "TEST_WEIGHT", "DAMAGED_KERNELS", "FOREIGN_MATERIAL"]],
        elevator_site_id: str,
        submitted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["SUBMITTED", "WITHDRAWN"],
        predecessor_request_version: Optional[int],
    ) -> dict:
        """Receive one version of the elevator's official-grade request and make it current.

        The wire payload is supplied as the flat arguments; the first version for a
        request_id must be request_version 1 with a null predecessor, and every later
        version must be exactly the next number naming the prior high version as its
        predecessor. submitted_at must be a timezone-aware instant not later than
        current_time and not earlier than the version it supersedes. An exact duplicate
        of a stored version is refused with no write. Imports never create a grading or
        a certificate.

        Args:
            request_id: Elevator-minted request identifier, echoed verbatim.
            request_version: Integer version at least 1; must be contiguous for this request_id.
            lot_id: Elevator-minted lot id matching LOT-2026-####.
            sample_id: Elevator-minted sample id matching SMP-2026-#####.
            commodity: Closed value YELLOW_CORN.
            requested_tests: Non-empty array of MOISTURE, TEST_WEIGHT, DAMAGED_KERNELS, FOREIGN_MATERIAL.
            elevator_site_id: Shared elevator site reference; must be ELEV-IL-0142.
            submitted_at: ISO 8601 instant the elevator submitted this version.
            status: SUBMITTED or WITHDRAWN.
            predecessor_request_version: Prior request_version; null only for version 1.

        Returns:
            Dict with request (the stored wire object) and is_current true; refusals return
            error.code such as DUPLICATE_IMPORT, VERSION_CONFLICT or REQUEST_VERSION_SEQUENCE
            with success false and no state change.
        """
        try:
            rid = _require_str(request_id, "request_id")
            version = _require_int(request_version, "request_version", minimum=1)
            lot = _require_str(lot_id, "lot_id")
            if LOT_ID_PATTERN.match(lot) is None:
                raise _ToolError(
                    "INVALID_LOT_ID",
                    "lot_id must be an elevator-minted lot id of the form LOT-2026-####; got " + repr(lot) + ".",
                    "lot_id",
                )
            sample = _require_str(sample_id, "sample_id")
            if SAMPLE_ID_PATTERN.match(sample) is None:
                raise _ToolError(
                    "INVALID_SAMPLE_ID",
                    "sample_id must be an elevator-minted sample id of the form SMP-2026-#####; got " + repr(sample) + ".",
                    "sample_id",
                )
            commodity_value = _require_enum(commodity, (COMMODITY_CODE,), "commodity")
            tests = _require_tests(requested_tests)
            site = _require_str(elevator_site_id, "elevator_site_id")
            if site != ELEVATOR_SITE_ID:
                raise _ToolError(
                    "UNKNOWN_ELEVATOR_SITE",
                    "elevator_site_id must be " + ELEVATOR_SITE_ID + " for this corridor; got " + repr(site) + ".",
                    "elevator_site_id",
                )
            submitted = _parse_instant(submitted_at, "submitted_at")
            status_value = _require_enum(status, REQUEST_STATUSES, "status")
            if predecessor_request_version is None:
                predecessor = None
            else:
                predecessor = _require_int(predecessor_request_version, "predecessor_request_version", minimum=1)
            now = self._now()
            if submitted > now:
                raise _ToolError(
                    "TIMESTAMP_IN_FUTURE",
                    "submitted_at " + _fmt_instant(submitted) + " is later than current_time " + self.config.current_time + ".",
                    "submitted_at",
                )

            wire = {
                "request_id": rid,
                "request_version": version,
                "lot_id": lot,
                "sample_id": sample,
                "commodity": commodity_value,
                "requested_tests": tests,
                "elevator_site_id": site,
                "submitted_at": _fmt_instant(submitted),
                "status": status_value,
                "predecessor_request_version": predecessor,
            }

            existing = self._request_versions(rid)
            same = next((row for row in existing if row.request_version == version), None)
            if same is not None:
                if _request_wire(same) == wire:
                    raise _ToolError(
                        "DUPLICATE_IMPORT",
                        "Request " + rid + " version " + str(version) + " is already stored with identical values; no write was made.",
                        "request_version",
                    )
                raise _ToolError(
                    "VERSION_CONFLICT",
                    "Request " + rid + " version " + str(version) + " is already stored with different values; sent versions are never edited.",
                    "request_version",
                )
            if existing:
                high = existing[-1]
                if version != high.request_version + 1:
                    raise _ToolError(
                        "REQUEST_VERSION_SEQUENCE",
                        "Request " + rid + " is at version " + str(high.request_version)
                        + "; the next accepted request_version is " + str(high.request_version + 1)
                        + " (got " + str(version) + ").",
                        "request_version",
                    )
                if predecessor != high.request_version:
                    raise _ToolError(
                        "REQUEST_VERSION_SEQUENCE",
                        "predecessor_request_version must be " + str(high.request_version)
                        + " for request_version " + str(version) + ".",
                        "predecessor_request_version",
                    )
                if submitted < _parse_instant(high.submitted_at, "submitted_at"):
                    raise _ToolError(
                        "TIMESTAMP_ORDER",
                        "submitted_at must not precede the stored version " + str(high.request_version)
                        + " submitted_at " + high.submitted_at + ".",
                        "submitted_at",
                    )
            else:
                if version != 1:
                    raise _ToolError(
                        "REQUEST_NOT_FOUND",
                        "Request " + rid + " has no received versions; the first imported request_version must be 1 (got "
                        + str(version) + ").",
                        "request_version",
                    )
                if predecessor is not None:
                    raise _ToolError(
                        "REQUEST_VERSION_SEQUENCE",
                        "predecessor_request_version must be null for request_version 1.",
                        "predecessor_request_version",
                    )

            row = ReceivedInspectionRequest(**wire)
            self.config.requests[rid + "#v" + str(version)] = row
            return {"request": _request_wire(row), "is_current": True}
        except _ToolError as exc:
            return _error(exc)
        except ValidationError as exc:
            return _validation_refusal(exc)

    @tool
    def list_inspection_requests(
        self,
        request_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        sample_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
    ) -> dict:
        """List every received request version with a current-version flag.

        Filters combine with AND; no match returns an empty array. The flag is_current is
        true only for the highest request_version received for that request_id, so grading
        must use the flagged version. Reading never changes currentness or any other state.

        Args:
            request_id: If supplied, return all versions for this request id.
            lot_id: If supplied, return versions naming this lot id.
            sample_id: If supplied, return versions naming this sample id.
            status: If supplied, SUBMITTED or WITHDRAWN, filtering the version status.

        Returns:
            Dict with requests, an array of {request (complete wire object), is_current},
            ordered by request_id then request_version.
        """
        try:
            filters: Dict[str, str] = {}
            if request_id is not None:
                filters["request_id"] = _require_str(request_id, "request_id")
            if lot_id is not None:
                filters["lot_id"] = _require_str(lot_id, "lot_id")
            if sample_id is not None:
                filters["sample_id"] = _require_str(sample_id, "sample_id")
            if status is not None:
                filters["status"] = _require_enum(status, REQUEST_STATUSES, "status")

            rows = sorted(self.config.requests.values(), key=lambda row: (row.request_id, row.request_version))
            current_version: Dict[str, int] = {}
            for row in rows:
                current_version[row.request_id] = max(current_version.get(row.request_id, 0), row.request_version)

            results = []
            for row in rows:
                matched = True
                for field_name, wanted in filters.items():
                    if getattr(row, field_name) != wanted:
                        matched = False
                        break
                if not matched:
                    continue
                results.append(
                    {
                        "request": _request_wire(row),
                        "is_current": current_version.get(row.request_id) == row.request_version,
                    }
                )
            return {"requests": results}
        except _ToolError as exc:
            return _error(exc)

    @tool
    def grade_sample(
        self,
        request_id: str,
        sample_accessioned_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        retained_sample_location: str,
        performed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        moisture_percent: float,
        test_weight_lb_bu: float,
        damaged_kernels_percent: float,
        foreign_material_percent: float,
        condition: Literal["NORMAL", "MUSTY_OR_SOUR", "COMMERCIALLY_OBJECTIONABLE_ODOR", "HEATING"],
        moisture_method: Literal["MOISTURE_METER", "AIR_OVEN"],
    ) -> dict:
        """Accession the requested sample and record one official corn grading.

        Grading works only from the current request version, which must be SUBMITTED; a
        current WITHDRAWN version is refused. The signed-in inspector INS-0142 must be
        ACTIVE, licensed for YELLOW_CORN and unexpired on the current America/Chicago
        date. sample_accessioned_at must fall between the request submitted_at and
        performed_at, and performed_at must not be later than current_time. All four
        factors are required even when requested_tests is a subset; percent values and
        test weight are stored rounded half-up to one decimal, and the grade is computed
        from the stored factors and condition with inclusive limits. A U.S. NO. 4 or
        NO. 5 result is recorded with certificate_eligible false and cannot be certified.

        Args:
            request_id: Request whose current version is graded; from list_inspection_requests.
            sample_accessioned_at: ISO 8601 instant the physical sample was accessioned.
            retained_sample_location: Where the file sample is retained for a later re-check.
            performed_at: ISO 8601 instant the grading was performed.
            moisture_percent: Moisture percent 0-100, stored to one decimal.
            test_weight_lb_bu: Test weight lb/bu, positive, stored to one decimal.
            damaged_kernels_percent: Total damaged kernels percent 0-100, stored to one decimal.
            foreign_material_percent: Foreign material percent 0-100, compared with the BCFM limit.
            condition: NORMAL, MUSTY_OR_SOUR, COMMERCIALLY_OBJECTIONABLE_ODOR or HEATING.
            moisture_method: MOISTURE_METER or AIR_OVEN.

        Returns:
            Dict of the created grading (grading_id, factors, official_grade,
            certificate_eligible, evidence_basis ORIGINAL, status ACTIVE, certificate_id
            null); export_inspection_certificate consumes grading_id. Refusals set success
            false and write nothing.
        """
        try:
            rid = _require_str(request_id, "request_id")
            location = _require_str(retained_sample_location, "retained_sample_location")
            accessioned = _parse_instant(sample_accessioned_at, "sample_accessioned_at")
            performed = _parse_instant(performed_at, "performed_at")
            moisture = _percent_value(moisture_percent, "moisture_percent")
            test_weight = _test_weight_value(test_weight_lb_bu, "test_weight_lb_bu")
            damaged = _percent_value(damaged_kernels_percent, "damaged_kernels_percent")
            foreign = _percent_value(foreign_material_percent, "foreign_material_percent")
            condition_value = _require_enum(condition, CONDITIONS, "condition")
            method_value = _require_enum(moisture_method, MOISTURE_METHODS, "moisture_method")

            current = self._current_request(rid)
            if current is None:
                raise _ToolError(
                    "REQUEST_NOT_FOUND",
                    "No inspection request " + rid + " has been received; import it with import_inspection_request first.",
                    "request_id",
                )
            if current.status == "WITHDRAWN":
                raise _ToolError(
                    "REQUEST_WITHDRAWN",
                    "Current request " + rid + " version " + str(current.request_version)
                    + " is WITHDRAWN, so no grading may be recorded for it.",
                    "request_id",
                )
            now = self._now()
            if performed > now:
                raise _ToolError(
                    "TIMESTAMP_IN_FUTURE",
                    "performed_at " + _fmt_instant(performed) + " is later than current_time " + self.config.current_time + ".",
                    "performed_at",
                )
            if accessioned > performed:
                raise _ToolError(
                    "TIMESTAMP_ORDER",
                    "sample_accessioned_at " + _fmt_instant(accessioned) + " is later than performed_at "
                    + _fmt_instant(performed) + ".",
                    "sample_accessioned_at",
                )
            if accessioned < _parse_instant(current.submitted_at, "submitted_at"):
                raise _ToolError(
                    "TIMESTAMP_ORDER",
                    "sample_accessioned_at must not precede the request submitted_at " + current.submitted_at + ".",
                    "sample_accessioned_at",
                )
            self._check_operator()
            for row in self.config.gradings.values():
                if (
                    row.request_id == rid
                    and row.request_version == current.request_version
                    and row.status == "ACTIVE"
                ):
                    raise _ToolError(
                        "GRADING_ALREADY_EXISTS",
                        "Grading " + row.grading_id + " is already ACTIVE for request " + rid + " version "
                        + str(current.request_version) + "; export, discard or re-check it instead.",
                        "request_id",
                    )
            live = self._live_certificate_for_sample(current.sample_id)
            if live is not None:
                raise _ToolError(
                    "CERTIFICATE_EXISTS_FOR_SAMPLE",
                    "Sample " + current.sample_id + " already has live certificate " + live.certificate_id
                    + " version " + str(live.certificate_version) + "; correct or void that certificate instead of re-grading.",
                    "sample_id",
                )

            row = self._create_grading(
                request_id=rid,
                request_version=current.request_version,
                sample_id=current.sample_id,
                lot_id=current.lot_id,
                sample_accessioned_at=_fmt_instant(accessioned),
                retained_sample_location=location,
                performed_at=_fmt_instant(performed),
                moisture_percent=moisture,
                test_weight_lb_bu=test_weight,
                damaged_kernels_percent=damaged,
                foreign_material_percent=foreign,
                condition=condition_value,
                moisture_method=method_value,
                evidence_basis="ORIGINAL",
            )
            return _grading_view(row)
        except _ToolError as exc:
            return _error(exc)
        except ValidationError as exc:
            return _validation_refusal(exc)

    @tool
    def record_recheck(
        self,
        certificate_id: str,
        performed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        moisture_percent: float,
        test_weight_lb_bu: float,
        damaged_kernels_percent: float,
        foreign_material_percent: float,
        condition: Literal["NORMAL", "MUSTY_OR_SOUR", "COMMERCIALLY_OBJECTIONABLE_ODOR", "HEATING"],
        moisture_method: Literal["MOISTURE_METER", "AIR_OVEN"],
        evidence_basis: Literal["FILE_SAMPLE_RECHECK", "DOCUMENTED_ERROR"],
    ) -> dict:
        """Record new examination evidence against a live certificate for a later CORRECTED version.

        The certificate's current version must not be VOID. The new grading copies the
        request, sample, lot, accession instant and retained location from the grading the
        current certificate version cites, and performed_at must be later than that
        grading's performed_at and not later than current_time. The signed-in inspector
        INS-0142 must be eligible. The four factors, condition and method are required and
        the grade is recomputed. No certificate version is created here; a U.S. NO. 4 or
        NO. 5 result is stored with certificate_eligible false and a later CORRECT refuses.

        Args:
            certificate_id: Existing non-VOID certificate id from list_certificates.
            performed_at: ISO 8601 instant the re-check or documented-error examination was performed.
            moisture_percent: Moisture percent 0-100, stored to one decimal.
            test_weight_lb_bu: Test weight lb/bu, positive, stored to one decimal.
            damaged_kernels_percent: Total damaged kernels percent 0-100, stored to one decimal.
            foreign_material_percent: Foreign material percent 0-100, compared with the BCFM limit.
            condition: NORMAL, MUSTY_OR_SOUR, COMMERCIALLY_OBJECTIONABLE_ODOR or HEATING.
            moisture_method: MOISTURE_METER or AIR_OVEN.
            evidence_basis: FILE_SAMPLE_RECHECK or DOCUMENTED_ERROR.

        Returns:
            Dict of the new ACTIVE grading (grading_id, evidence_basis, official_grade,
            certificate_eligible, certificate_id null); pass grading_id to
            export_inspection_certificate with operation CORRECT. Refusals write nothing.
        """
        try:
            cid = _require_str(certificate_id, "certificate_id")
            performed = _parse_instant(performed_at, "performed_at")
            moisture = _percent_value(moisture_percent, "moisture_percent")
            test_weight = _test_weight_value(test_weight_lb_bu, "test_weight_lb_bu")
            damaged = _percent_value(damaged_kernels_percent, "damaged_kernels_percent")
            foreign = _percent_value(foreign_material_percent, "foreign_material_percent")
            condition_value = _require_enum(condition, CONDITIONS, "condition")
            method_value = _require_enum(moisture_method, MOISTURE_METHODS, "moisture_method")
            basis_value = _require_enum(evidence_basis, CORRECTION_BASES, "evidence_basis")

            current = self._current_certificate(cid)
            if current is None:
                raise _ToolError(
                    "CERTIFICATE_NOT_FOUND",
                    "No certificate " + cid + " has been exported; use list_certificates.",
                    "certificate_id",
                )
            if current.status == "VOID":
                raise _ToolError(
                    "CERTIFICATE_VOIDED",
                    "Certificate " + cid + " version " + str(current.certificate_version)
                    + " is VOID; a voided certificate is terminal and cannot be re-checked.",
                    "certificate_id",
                )
            source = self.config.gradings.get(current.source_grading_id)
            if source is None:
                raise _ToolError(
                    "GRADING_NOT_FOUND",
                    "Certificate " + cid + " cites grading " + current.source_grading_id
                    + ", which is not in local records; the file is inconsistent.",
                    "source_grading_id",
                )
            now = self._now()
            if performed > now:
                raise _ToolError(
                    "TIMESTAMP_IN_FUTURE",
                    "performed_at " + _fmt_instant(performed) + " is later than current_time " + self.config.current_time + ".",
                    "performed_at",
                )
            if performed <= _parse_instant(source.performed_at, "performed_at"):
                raise _ToolError(
                    "TIMESTAMP_ORDER",
                    "performed_at must be later than the source grading " + source.grading_id
                    + " performed_at " + source.performed_at + ".",
                    "performed_at",
                )
            self._check_operator()

            row = self._create_grading(
                request_id=source.request_id,
                request_version=source.request_version,
                sample_id=source.sample_id,
                lot_id=source.lot_id,
                sample_accessioned_at=source.sample_accessioned_at,
                retained_sample_location=source.retained_sample_location,
                performed_at=_fmt_instant(performed),
                moisture_percent=moisture,
                test_weight_lb_bu=test_weight,
                damaged_kernels_percent=damaged,
                foreign_material_percent=foreign,
                condition=condition_value,
                moisture_method=method_value,
                evidence_basis=basis_value,
            )
            return _grading_view(row)
        except _ToolError as exc:
            return _error(exc)
        except ValidationError as exc:
            return _validation_refusal(exc)

    @tool
    def discard_grading(self, grading_id: str) -> dict:
        """Discard an uncited ACTIVE grading so a mistaken examination can be replaced.

        Only a grading with status ACTIVE and certificate_id null can be discarded; a
        grading already cited by a certificate is refused, and a discarded grading cannot
        be discarded again. No certificate version is created or changed.

        Args:
            grading_id: ACTIVE uncited grading id from list_gradings.

        Returns:
            Dict with grading_id, status DISCARDED and certificate_id null. Refusals return
            success false with error.code GRADING_NOT_FOUND,
            GRADING_CITED_BY_CERTIFICATE or GRADING_NOT_ACTIVE.
        """
        try:
            gid = _require_str(grading_id, "grading_id")
            row = self.config.gradings.get(gid)
            if row is None:
                raise _ToolError(
                    "GRADING_NOT_FOUND",
                    "No grading " + gid + " exists; use list_gradings.",
                    "grading_id",
                )
            if row.status == "CITED" or row.certificate_id is not None:
                raise _ToolError(
                    "GRADING_CITED_BY_CERTIFICATE",
                    "Grading " + gid + " is cited by certificate " + str(row.certificate_id)
                    + " and cannot be discarded; correct or void that certificate instead.",
                    "grading_id",
                )
            if row.status != "ACTIVE":
                raise _ToolError(
                    "GRADING_NOT_ACTIVE",
                    "Grading " + gid + " has status " + row.status + "; only an ACTIVE, uncited grading can be discarded.",
                    "grading_id",
                )
            row.status = "DISCARDED"
            return {"grading_id": row.grading_id, "status": row.status, "certificate_id": row.certificate_id}
        except _ToolError as exc:
            return _error(exc)
        except ValidationError as exc:
            return _validation_refusal(exc)

    @tool
    def list_gradings(
        self,
        grading_id: Optional[str] = None,
        request_id: Optional[str] = None,
        sample_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        certificate_id: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "CITED", "DISCARDED"]] = None,
    ) -> dict:
        """List local grading and sample-accession records with computed grade and citation.

        Filters combine with AND and no match returns an empty array. certificate_eligible
        is derived from the stored grade, and certificate_id names the certificate that
        cites the grading. Reading never alters grading or certificate state.

        Args:
            grading_id: If supplied, return this grading.
            request_id: If supplied, return gradings for this request.
            sample_id: If supplied, return gradings for this sample.
            lot_id: If supplied, return gradings for this lot.
            certificate_id: If supplied, return gradings cited by this certificate.
            status: If supplied, ACTIVE, CITED or DISCARDED.

        Returns:
            Dict with gradings, an array of complete grading objects (grading_id,
            factors, official_grade, certificate_eligible, evidence_basis, status,
            certificate_id), ordered by grading_id.
        """
        try:
            filters: Dict[str, str] = {}
            if grading_id is not None:
                filters["grading_id"] = _require_str(grading_id, "grading_id")
            if request_id is not None:
                filters["request_id"] = _require_str(request_id, "request_id")
            if sample_id is not None:
                filters["sample_id"] = _require_str(sample_id, "sample_id")
            if lot_id is not None:
                filters["lot_id"] = _require_str(lot_id, "lot_id")
            if certificate_id is not None:
                filters["certificate_id"] = _require_str(certificate_id, "certificate_id")
            if status is not None:
                filters["status"] = _require_enum(status, GRADING_STATUSES, "status")

            results = []
            for row in sorted(self.config.gradings.values(), key=lambda item: item.grading_id):
                matched = True
                for field_name, wanted in filters.items():
                    if getattr(row, field_name) != wanted:
                        matched = False
                        break
                if matched:
                    results.append(_grading_view(row))
            return {"gradings": results}
        except _ToolError as exc:
            return _error(exc)

    @tool
    def export_inspection_certificate(
        self,
        operation: Literal["ISSUE_FINAL", "CORRECT", "VOID"],
        certificate_id: Optional[str] = None,
        grading_id: Optional[str] = None,
        void_reason_code: Optional[str] = None,
    ) -> dict:
        """Produce the inspection_certificate handoff: a FINAL, CORRECTED or VOID version.

        ISSUE_FINAL mints one OGC-2026-#### certificate for an ACTIVE, uncited ORIGINAL
        grading whose sample has no live certificate, sets certificate_version 1, FINAL,
        predecessor null and issued_at equal to the grading performed_at. CORRECT appends
        the next version CORRECTED from an ACTIVE uncited FILE_SAMPLE_RECHECK or
        DOCUMENTED_ERROR grading with the same request, sample, lot and commodity,
        performed after the grading the superseded version cites; issued_at is unchanged.
        VOID appends a terminal version copying the current factors and grade with the
        same issued_at. A cited grading becomes CITED and cannot be discarded; prior
        versions stay readable. No. 4 / No. 5 grades are refused.

        Args:
            operation: ISSUE_FINAL, CORRECT or VOID.
            certificate_id: Existing certificate id; required for CORRECT and VOID, omitted for ISSUE_FINAL.
            grading_id: Grading id from list_gradings; required for ISSUE_FINAL and CORRECT, omitted for VOID.
            void_reason_code: Required for VOID and omitted otherwise; SAMPLE_IDENTITY_ERROR, LOT_IDENTITY_ERROR, FACTOR_ERROR, INSTRUMENT_ERROR, RECORDING_ERROR or OTHER.

        Returns:
            The complete wire certificate object (certificate_id, certificate_version,
            request_id, sample_id, lot_id, commodity, official_grade, the four factors,
            status, predecessor_certificate_version, issued_at). Refusals write nothing and
            return success false with error.code.
        """
        try:
            op = _require_enum(operation, ("ISSUE_FINAL", "CORRECT", "VOID"), "operation")

            if op == "ISSUE_FINAL":
                if certificate_id is not None:
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        "certificate_id must be omitted for ISSUE_FINAL; the agency mints it.",
                        "certificate_id",
                    )
                if grading_id is None:
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        "grading_id is required for ISSUE_FINAL; use list_gradings to find an ACTIVE, uncited ORIGINAL grading.",
                        "grading_id",
                    )
                if void_reason_code is not None:
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        "void_reason_code is only accepted with operation VOID.",
                        "void_reason_code",
                    )
                gid = _require_str(grading_id, "grading_id")
                grading = self.config.gradings.get(gid)
                if grading is None:
                    raise _ToolError(
                        "GRADING_NOT_FOUND",
                        "No grading " + gid + " exists; use list_gradings.",
                        "grading_id",
                    )
                if grading.status != "ACTIVE" or grading.certificate_id is not None:
                    raise _ToolError(
                        "GRADING_NOT_ACTIVE",
                        "Grading " + gid + " has status " + grading.status
                        + " and cannot issue a FINAL certificate; only an ACTIVE, uncited grading can.",
                        "grading_id",
                    )
                if grading.evidence_basis != "ORIGINAL":
                    raise _ToolError(
                        "EVIDENCE_BASIS_MISMATCH",
                        "Grading " + gid + " has evidence_basis " + grading.evidence_basis
                        + "; ISSUE_FINAL requires ORIGINAL evidence. Use CORRECT with a re-check grading.",
                        "grading_id",
                    )
                live = self._live_certificate_for_sample(grading.sample_id)
                if live is not None:
                    raise _ToolError(
                        "CERTIFICATE_EXISTS_FOR_SAMPLE",
                        "Sample " + grading.sample_id + " already has live certificate " + live.certificate_id
                        + " version " + str(live.certificate_version)
                        + "; correct or void that certificate instead of issuing a new one.",
                        "sample_id",
                    )
                self._assert_grade_consistent(grading)
                if not _is_expressible(grading.official_grade):
                    raise _ToolError(
                        "GRADE_NOT_EXPRESSIBLE",
                        "Grading " + gid + " computed " + grading.official_grade
                        + ", which the inspection_certificate schema cannot carry; no certificate was issued.",
                        "official_grade",
                    )
                new_id, sequence = self._alloc_certificate_id()
                row = InspectionCertificateVersion(
                    certificate_id=new_id,
                    certificate_version=1,
                    request_id=grading.request_id,
                    sample_id=grading.sample_id,
                    lot_id=grading.lot_id,
                    commodity=grading.commodity,
                    official_grade=grading.official_grade,
                    moisture_percent=grading.moisture_percent,
                    test_weight_lb_bu=grading.test_weight_lb_bu,
                    damaged_kernels_percent=grading.damaged_kernels_percent,
                    foreign_material_percent=grading.foreign_material_percent,
                    status="FINAL",
                    predecessor_certificate_version=None,
                    issued_at=grading.performed_at,
                    source_grading_id=grading.grading_id,
                    void_reason_code=None,
                )
                self.config.certificate_seq = sequence
                self.config.certificates[self._cert_key(new_id, 1)] = row
                grading.status = "CITED"
                grading.certificate_id = new_id
                return _certificate_wire(row)

            cid_value = _require_str(certificate_id, "certificate_id") if certificate_id is not None else None
            if cid_value is None:
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "certificate_id is required for operation " + op + "; use list_certificates.",
                    "certificate_id",
                )
            current = self._current_certificate(cid_value)
            if current is None:
                raise _ToolError(
                    "CERTIFICATE_NOT_FOUND",
                    "No certificate " + cid_value + " has been exported; use list_certificates.",
                    "certificate_id",
                )
            if current.status == "VOID":
                raise _ToolError(
                    "CERTIFICATE_VOIDED",
                    "Certificate " + cid_value + " version " + str(current.certificate_version)
                    + " is VOID; VOID is terminal and no further version is permitted.",
                    "certificate_id",
                )

            if op == "CORRECT":
                if grading_id is None:
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        "grading_id is required for CORRECT; record_recheck produces the re-check grading.",
                        "grading_id",
                    )
                if void_reason_code is not None:
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        "void_reason_code is only accepted with operation VOID.",
                        "void_reason_code",
                    )
                gid = _require_str(grading_id, "grading_id")
                grading = self.config.gradings.get(gid)
                if grading is None:
                    raise _ToolError(
                        "GRADING_NOT_FOUND",
                        "No grading " + gid + " exists; use list_gradings.",
                        "grading_id",
                    )
                if grading.status != "ACTIVE" or grading.certificate_id is not None:
                    raise _ToolError(
                        "GRADING_NOT_ACTIVE",
                        "Grading " + gid + " has status " + grading.status
                        + " and cannot be cited by a CORRECTED version; only an ACTIVE, uncited grading can.",
                        "grading_id",
                    )
                if grading.evidence_basis not in CORRECTION_BASES:
                    raise _ToolError(
                        "EVIDENCE_BASIS_MISMATCH",
                        "Grading " + gid + " has evidence_basis " + grading.evidence_basis
                        + "; CORRECT requires FILE_SAMPLE_RECHECK or DOCUMENTED_ERROR evidence.",
                        "grading_id",
                    )
                if (
                    grading.request_id != current.request_id
                    or grading.sample_id != current.sample_id
                    or grading.lot_id != current.lot_id
                    or grading.commodity != current.commodity
                ):
                    raise _ToolError(
                        "IDENTITY_MISMATCH",
                        "Grading " + gid + " names request " + grading.request_id + ", sample " + grading.sample_id
                        + ", lot " + grading.lot_id + "; certificate " + cid_value + " version "
                        + str(current.certificate_version) + " names request " + current.request_id
                        + ", sample " + current.sample_id + ", lot " + current.lot_id
                        + ". Void the certificate and re-grade under the correct identity instead.",
                        "grading_id",
                    )
                source = self.config.gradings.get(current.source_grading_id)
                if source is None:
                    raise _ToolError(
                        "GRADING_NOT_FOUND",
                        "Certificate " + cid_value + " cites grading " + current.source_grading_id
                        + ", which is not in local records; the file is inconsistent.",
                        "source_grading_id",
                    )
                if _parse_instant(grading.performed_at, "performed_at") <= _parse_instant(source.performed_at, "performed_at"):
                    raise _ToolError(
                        "EVIDENCE_NOT_LATER",
                        "Grading " + gid + " performed_at " + grading.performed_at
                        + " must be later than source grading " + source.grading_id + " performed_at "
                        + source.performed_at + ".",
                        "grading_id",
                    )
                self._assert_grade_consistent(grading)
                if not _is_expressible(grading.official_grade):
                    raise _ToolError(
                        "GRADE_NOT_EXPRESSIBLE",
                        "Grading " + gid + " computed " + grading.official_grade
                        + ", which the inspection_certificate schema cannot carry; no certificate version was written.",
                        "official_grade",
                    )
                version = current.certificate_version + 1
                row = InspectionCertificateVersion(
                    certificate_id=cid_value,
                    certificate_version=version,
                    request_id=current.request_id,
                    sample_id=current.sample_id,
                    lot_id=current.lot_id,
                    commodity=current.commodity,
                    official_grade=grading.official_grade,
                    moisture_percent=grading.moisture_percent,
                    test_weight_lb_bu=grading.test_weight_lb_bu,
                    damaged_kernels_percent=grading.damaged_kernels_percent,
                    foreign_material_percent=grading.foreign_material_percent,
                    status="CORRECTED",
                    predecessor_certificate_version=current.certificate_version,
                    issued_at=current.issued_at,
                    source_grading_id=grading.grading_id,
                    void_reason_code=None,
                )
                self.config.certificates[self._cert_key(cid_value, version)] = row
                grading.status = "CITED"
                grading.certificate_id = cid_value
                return _certificate_wire(row)

            if grading_id is not None:
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "grading_id is not accepted with operation VOID; the factors and grade are copied from the current version.",
                    "grading_id",
                )
            if void_reason_code is None:
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "void_reason_code is required for VOID: SAMPLE_IDENTITY_ERROR, LOT_IDENTITY_ERROR, "
                    "FACTOR_ERROR, INSTRUMENT_ERROR, RECORDING_ERROR or OTHER.",
                    "void_reason_code",
                )
            reason = _require_enum(void_reason_code, VOID_REASON_CODES, "void_reason_code")
            version = current.certificate_version + 1
            row = InspectionCertificateVersion(
                certificate_id=cid_value,
                certificate_version=version,
                request_id=current.request_id,
                sample_id=current.sample_id,
                lot_id=current.lot_id,
                commodity=current.commodity,
                official_grade=current.official_grade,
                moisture_percent=current.moisture_percent,
                test_weight_lb_bu=current.test_weight_lb_bu,
                damaged_kernels_percent=current.damaged_kernels_percent,
                foreign_material_percent=current.foreign_material_percent,
                status="VOID",
                predecessor_certificate_version=current.certificate_version,
                issued_at=current.issued_at,
                source_grading_id=current.source_grading_id,
                void_reason_code=reason,
            )
            self.config.certificates[self._cert_key(cid_value, version)] = row
            return _certificate_wire(row)
        except _ToolError as exc:
            return _error(exc)
        except ValidationError as exc:
            return _validation_refusal(exc)

    @tool
    def list_certificates(
        self,
        certificate_id: Optional[str] = None,
        request_id: Optional[str] = None,
        sample_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
    ) -> dict:
        """List every certificate version with current and evidentially-live state.

        Filters combine with AND and no match returns an empty array. is_current is true
        only for the highest certificate_version of that certificate_id;
        is_evidentially_live is true only for that same highest version while it is not
        VOID, so every superseded version is readable but neither current nor evidentially
        live; void_reason_code is local metadata outside the wire object. Reading never
        changes currentness or validity.

        Args:
            certificate_id: If supplied, return all versions for this certificate id.
            request_id: If supplied, return versions naming this request id.
            sample_id: If supplied, return versions naming this sample id.
            lot_id: If supplied, return versions naming this lot id.
            status: If supplied, FINAL, CORRECTED or VOID.

        Returns:
            Dict with certificates, an array of {certificate (complete wire object),
            is_current, is_evidentially_live, void_reason_code}, ordered by certificate_id
            then certificate_version.
        """
        try:
            filters: Dict[str, str] = {}
            if certificate_id is not None:
                filters["certificate_id"] = _require_str(certificate_id, "certificate_id")
            if request_id is not None:
                filters["request_id"] = _require_str(request_id, "request_id")
            if sample_id is not None:
                filters["sample_id"] = _require_str(sample_id, "sample_id")
            if lot_id is not None:
                filters["lot_id"] = _require_str(lot_id, "lot_id")
            if status is not None:
                filters["status"] = _require_enum(status, CERTIFICATE_STATUSES, "status")

            rows = sorted(
                self.config.certificates.values(),
                key=lambda row: (row.certificate_id, row.certificate_version),
            )
            high_version: Dict[str, int] = {}
            current_status: Dict[str, str] = {}
            for row in rows:
                if row.certificate_version >= high_version.get(row.certificate_id, 0):
                    high_version[row.certificate_id] = row.certificate_version
                    current_status[row.certificate_id] = row.status

            results = []
            for row in rows:
                matched = True
                for field_name, wanted in filters.items():
                    if getattr(row, field_name) != wanted:
                        matched = False
                        break
                if not matched:
                    continue
                is_current = high_version.get(row.certificate_id) == row.certificate_version
                results.append(
                    {
                        "certificate": _certificate_wire(row),
                        "is_current": is_current,
                        "is_evidentially_live": is_current
                        and current_status.get(row.certificate_id) != "VOID",
                        "void_reason_code": row.void_reason_code,
                    }
                )
            return {"certificates": results}
        except _ToolError as exc:
            return _error(exc)

    @tool
    def list_inspectors(self) -> dict:
        """List the licensed-inspector roster used to authorize the signing inspector.

        Read-only; it never changes license state. The signed-in operator is INS-0142, and
        grading requires that row to be ACTIVE, licensed for YELLOW_CORN and unexpired on
        the current America/Chicago date.

        Args:
            None.

        Returns:
            Dict with inspectors, an array of inspector_id, name, licensed_grains,
            license_expires_on (YYYY-MM-DD) and status, ordered by inspector_id.
        """
        inspectors = []
        for inspector_id in sorted(self.config.inspectors):
            row = self.config.inspectors[inspector_id]
            inspectors.append(
                {
                    "inspector_id": row.inspector_id,
                    "name": row.name,
                    "licensed_grains": list(row.licensed_grains),
                    "license_expires_on": row.license_expires_on,
                    "status": row.status,
                }
            )
        return {"inspectors": inspectors}

    @tool
    def list_grade_limits(self) -> dict:
        """List the corn grade-limit table and the Sample Grade conditions.

        Read-only; it never changes grading or certificate state. Grades are assigned as
        the highest row whose minimum test weight is met and whose moisture, damaged
        kernel and foreign material maxima are not exceeded, with inclusive limits; a
        non-NORMAL condition finding yields U.S. SAMPLE GRADE. certificate_expressible
        is false for U.S. NO. 4 and NO. 5 YELLOW CORN.

        Args:
            None.

        Returns:
            Dict with limits, an array of grade, min_test_weight_lb_bu,
            max_moisture_percent, max_damaged_kernels_percent,
            max_foreign_material_percent and certificate_expressible in grade order, plus
            sample_grade_conditions.
        """
        limits = []
        for grade in GRADE_ORDER:
            row = self.config.grade_limits.get(grade)
            if row is None:
                continue
            limits.append(
                {
                    "grade": row.grade,
                    "min_test_weight_lb_bu": row.min_test_weight_lb_bu,
                    "max_moisture_percent": row.max_moisture_percent,
                    "max_damaged_kernels_percent": row.max_damaged_kernels_percent,
                    "max_foreign_material_percent": row.max_foreign_material_percent,
                    "certificate_expressible": row.certificate_expressible,
                }
            )
        return {"limits": limits, "sample_grade_conditions": list(SAMPLE_GRADE_CONDITIONS)}

    @tool
    def list_fees(self) -> dict:
        """List the local official-service fee reference rows.

        Read-only; fees are reference rows only and never change a grade, a certificate
        status or any wire payload.

        Args:
            None.

        Returns:
            Dict with fees, an array of service_code (MOISTURE, TEST_WEIGHT or FULL_GRADE),
            description and fee_usd, ordered by service_code.
        """
        fees = []
        for service_code in sorted(self.config.fees):
            row = self.config.fees[service_code]
            fees.append(
                {
                    "service_code": row.service_code,
                    "description": row.description,
                    "fee_usd": row.fee_usd,
                }
            )
        return {"fees": fees}


TOOL_CLASS = PrairieGrainInspection
