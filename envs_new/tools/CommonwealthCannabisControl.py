"""Commonwealth Cannabis Control compliance desk (Pioneer Valley 2026 harvest cycle).

The Commission's compliance officer receives cultivation reports, laboratory COAs and
retail sales reports from licensees, preserves every version verbatim, and issues
versioned recall notices to the cultivator (CUL-0142) and the dispensary (RET-0311).
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # America/New_York is the evaluation zone named by the shared setting.
    EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - only if the tz database is unavailable
    try:
        from dateutil.tz import gettz

        EASTERN = gettz("America/New_York") or timezone.utc
    except Exception:
        EASTERN = timezone.utc

TZ_NAME = "America/New_York"

REPORT_STATUSES = ("FINAL", "CORRECTED", "VOID")
RESULT_VALUES = ("PASS", "FAIL")
REASON_CODES = ("LABELING_ERROR", "CONTAMINATION", "LICENSE_ACTION")
INSTRUCTION_VALUES = ("QUARANTINE_AND_RETURN", "QUARANTINE_ONLY")
LICENSE_TYPES = (
    "Marijuana Cultivator",
    "Independent Testing Laboratory",
    "Marijuana Transporter",
    "Marijuana Retailer",
)
LICENSE_ORDER = ("CUL-0142", "LAB-0087", "TRA-0214", "RET-0311")
RECIPIENTS = ("CUL-0142", "RET-0311")

IDENTITY_FIELDS = (
    "sample_order_id",
    "sample_order_version",
    "harvest_batch_id",
    "cultivator_license_id",
    "lab_license_id",
    "accession_id",
    "analysis_completed_at",
)

VALID_PERIOD = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
VALID_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
OFFSET_NO_COLON = re.compile(r"([+-]\d{2})(\d{2})$")


# --------------------------------------------------------------------------------------
# Refusals
# --------------------------------------------------------------------------------------
class _Refusal(Exception):
    """Internal carrier for a native error envelope (never mutates state)."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        body: Dict[str, str] = {"code": code, "message": message}
        if field is not None:
            body["field"] = field
        self.payload = {"error": body}


# --------------------------------------------------------------------------------------
# Small validation / time helpers
# --------------------------------------------------------------------------------------
def _parse_instant(value: str, field: Optional[str] = None) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field or 'instant'} must be a string", field)
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    text = OFFSET_NO_COLON.sub(r"\1:\2", text)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_argument",
            f"{field or 'instant'} value '{value}' is not a timezone-aware ISO 8601 instant",
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "invalid_argument",
            f"{field or 'instant'} value '{value}' must include a UTC offset or 'Z'",
            field,
        )
    return parsed


def _now(state: "MainModel") -> datetime:
    return _parse_instant(state.current_time, "current_time")


def _now_local(state: "MainModel") -> datetime:
    return _now(state).astimezone(EASTERN)


def _iso_z(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _plus_one_year(moment: datetime) -> datetime:
    try:
        return moment.replace(year=moment.year + 1)
    except ValueError:  # 29 February
        return moment.replace(year=moment.year + 1, day=28)


def _req_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string", field)
    if value == "":
        raise _Refusal("invalid_argument", f"{field} must be a non-empty string", field)
    return value


def _req_int(value, field: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_argument", f"{field} must be an integer", field)
    if value < minimum:
        raise _Refusal("invalid_argument", f"{field} must be >= {minimum}", field)
    return value


def _opt_int(value, field: str, minimum: int = 1) -> Optional[int]:
    if value is None:
        return None
    return _req_int(value, field, minimum)


def _req_number(value, field: str, minimum: Optional[float] = None,
                maximum: Optional[float] = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_argument", f"{field} must be a number", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("invalid_argument", f"{field} must be a finite number", field)
    if minimum is not None and number < minimum:
        raise _Refusal("invalid_argument", f"{field} must be >= {minimum}", field)
    if maximum is not None and number > maximum:
        raise _Refusal("invalid_argument", f"{field} must be <= {maximum}", field)
    return number


def _req_enum(value, allowed, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string", field)
    if value not in allowed:
        raise _Refusal("invalid_argument", f"{field} must be one of {', '.join(allowed)}", field)
    return value


def _opt_bool(value, field: str) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    raise _Refusal("invalid_filter", f"{field} must be true or false", field)


def _month_key(period: str):
    return (int(period[0:4]), int(period[5:7]))


def _ordered_license_ids(licenses: Dict[str, "LicenseReference"]) -> List[str]:
    known = [lid for lid in LICENSE_ORDER if lid in licenses]
    extra = sorted(lid for lid in licenses if lid not in LICENSE_ORDER)
    return known + extra


def _versions(collection, id_field: str, version_field: str, business_id: str) -> list:
    rows = [row for row in collection.values() if getattr(row, id_field) == business_id]
    rows.sort(key=lambda row: getattr(row, version_field))
    return rows


# --------------------------------------------------------------------------------------
# Schema
# --------------------------------------------------------------------------------------
class LicenseReference(BaseModel):
    license_id: str = Field(description="Exact shared Cannabis Control Commission license ID.")
    legal_name: str = Field(description="Exact legal name of the licensee.")
    facility_id: str = Field(description="Exact facility identifier for the license.")
    license_type: Literal[
        "Marijuana Cultivator",
        "Independent Testing Laboratory",
        "Marijuana Transporter",
        "Marijuana Retailer",
    ] = Field(description="License class of the shared reference row.")
    status: Literal["ACTIVE", "SUSPENDED", "REVOKED", "EXPIRED"] = Field(
        description="License status; ACTIVE for all four opening rows."
    )
    valid_until: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Calendar date the license validity ends, evaluated in America/New_York.",
    )


class ReceivedCultivationReport(BaseModel):
    record_id: str = Field(description="Local database key for this received version.")
    cultivation_report_id: str
    cultivation_report_version: int = Field(ge=1)
    cultivator_license_id: str
    reporting_period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    harvest_batch_id: str
    cultivar_name: str
    harvest_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    wet_weight_grams: float = Field(ge=0)
    dry_weight_grams: float = Field(ge=0)
    destroyed_weight_grams: float = Field(ge=0)
    status: Literal["FINAL", "CORRECTED", "VOID"]
    supersedes_version: Optional[int]


class PotencyPanel(BaseModel):
    thca_percent: float
    delta9_thc_percent: float
    total_thc_percent: float


class AnalytePanel(BaseModel):
    status: Literal["PASS", "FAIL"]
    detected_analytes: List[str]


class OrganismPanel(BaseModel):
    status: Literal["PASS", "FAIL"]
    detected_organisms: List[str]


class MetalPanel(BaseModel):
    status: Literal["PASS", "FAIL"]
    detected_metals: List[str]


class ReceivedLabResult(BaseModel):
    record_id: str = Field(description="Local database key for this received COA version.")
    coa_id: str
    coa_version: int = Field(ge=1)
    sample_order_id: str
    sample_order_version: int = Field(ge=1)
    harvest_batch_id: str
    cultivator_license_id: str
    lab_license_id: str
    accession_id: str
    analysis_completed_at: str
    overall_result: Literal["PASS", "FAIL"]
    potency: PotencyPanel
    pesticides: AnalytePanel
    microbials: OrganismPanel
    heavy_metals: MetalPanel
    moisture_percent: float = Field(ge=0)
    water_activity: float = Field(ge=0, le=1)
    status: Literal["FINAL", "CORRECTED", "VOID"]
    supersedes_version: Optional[int]
    identity_conflict: bool = Field(
        default=False,
        description="Local flag set when a later version changes sample, batch, license, "
        "accession or analysis-completion identity; wire values are unchanged.",
    )


class ReceivedSalesReport(BaseModel):
    record_id: str = Field(description="Local database key for this received version.")
    sales_report_id: str
    sales_report_version: int = Field(ge=1)
    retail_license_id: str
    reporting_period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    gross_sales_usd: float = Field(ge=0)
    units_sold: int = Field(ge=0)
    recalled_units_quarantined: int = Field(ge=0)
    status: Literal["FINAL", "CORRECTED", "VOID"]
    supersedes_version: Optional[int]


class RecallNotice(BaseModel):
    record_id: str = Field(description="Local database key for this issued version.")
    recall_notice_id: str
    recall_notice_version: int = Field(ge=1)
    issuing_agency: Literal["CommonwealthCannabisControl"]
    affected_license_ids: List[str]
    harvest_batch_id: str
    coa_id: str
    coa_version: int = Field(ge=1)
    reason_code: Literal["LABELING_ERROR", "CONTAMINATION", "LICENSE_ACTION"]
    instructions: Literal["QUARANTINE_AND_RETURN", "QUARANTINE_ONLY"]
    issued_at: str
    effective_at: str
    status: Literal["FINAL", "CORRECTED", "VOID"]
    supersedes_version: Optional[int]


class RecallDispatch(BaseModel):
    dispatch_id: str = Field(description="Local database key for one dispatched recipient row.")
    recall_notice_id: str
    recall_notice_version: int = Field(ge=1)
    recipient_license_id: Literal["CUL-0142", "RET-0311"]
    dispatched_at: str
    status: Literal["SENT"]


OPENING_LICENSES: List[Dict[str, str]] = [
    {
        "license_id": "CUL-0142",
        "legal_name": "Pioneer Cultivation, LLC",
        "facility_id": "FAC-CUL-0142",
        "license_type": "Marijuana Cultivator",
        "status": "ACTIVE",
        "valid_until": "2027-03-31",
    },
    {
        "license_id": "LAB-0087",
        "legal_name": "Hampden Cannabis Analytical Laboratory",
        "facility_id": "FAC-LAB-0087",
        "license_type": "Independent Testing Laboratory",
        "status": "ACTIVE",
        "valid_until": "2027-01-31",
    },
    {
        "license_id": "TRA-0214",
        "legal_name": "Valley Cannabis Distribution, LLC",
        "facility_id": "FAC-TRA-0214",
        "license_type": "Marijuana Transporter",
        "status": "ACTIVE",
        "valid_until": "2027-02-28",
    },
    {
        "license_id": "RET-0311",
        "legal_name": "Elm Street Cannabis, LLC",
        "facility_id": "FAC-RET-0311",
        "license_type": "Marijuana Retailer",
        "status": "ACTIVE",
        "valid_until": "2027-04-30",
    },
]


def _opening_licenses() -> Dict[str, LicenseReference]:
    return {row["license_id"]: LicenseReference(**row) for row in OPENING_LICENSES}


class MainModel(BaseModel):
    current_time: str = "2026-09-14T13:00:00+00:00"
    licenses: Dict[str, LicenseReference] = Field(default_factory=_opening_licenses)
    cultivation_reports: Dict[str, ReceivedCultivationReport] = Field(default_factory=dict)
    lab_results: Dict[str, ReceivedLabResult] = Field(default_factory=dict)
    sales_reports: Dict[str, ReceivedSalesReport] = Field(default_factory=dict)
    recall_notices: Dict[str, RecallNotice] = Field(default_factory=dict)
    recall_dispatches: Dict[str, RecallDispatch] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    LicenseReference,
    ReceivedCultivationReport,
    PotencyPanel,
    AnalytePanel,
    OrganismPanel,
    MetalPanel,
    ReceivedLabResult,
    ReceivedSalesReport,
    RecallNotice,
    RecallDispatch,
    MainModel,
]


# --------------------------------------------------------------------------------------
# Wire serializers (verbatim wire values, no local fields)
# --------------------------------------------------------------------------------------
def _wire_cultivation(row: ReceivedCultivationReport) -> dict:
    return {
        "cultivation_report_id": row.cultivation_report_id,
        "cultivation_report_version": row.cultivation_report_version,
        "cultivator_license_id": row.cultivator_license_id,
        "reporting_period": row.reporting_period,
        "harvest_batch_id": row.harvest_batch_id,
        "cultivar_name": row.cultivar_name,
        "harvest_date": row.harvest_date,
        "wet_weight_grams": row.wet_weight_grams,
        "dry_weight_grams": row.dry_weight_grams,
        "destroyed_weight_grams": row.destroyed_weight_grams,
        "status": row.status,
        "supersedes_version": row.supersedes_version,
    }


def _wire_lab(row: ReceivedLabResult) -> dict:
    return {
        "coa_id": row.coa_id,
        "coa_version": row.coa_version,
        "sample_order_id": row.sample_order_id,
        "sample_order_version": row.sample_order_version,
        "harvest_batch_id": row.harvest_batch_id,
        "cultivator_license_id": row.cultivator_license_id,
        "lab_license_id": row.lab_license_id,
        "accession_id": row.accession_id,
        "analysis_completed_at": row.analysis_completed_at,
        "overall_result": row.overall_result,
        "potency": row.potency.model_dump(),
        "pesticides": row.pesticides.model_dump(),
        "microbials": row.microbials.model_dump(),
        "heavy_metals": row.heavy_metals.model_dump(),
        "moisture_percent": row.moisture_percent,
        "water_activity": row.water_activity,
        "status": row.status,
        "supersedes_version": row.supersedes_version,
    }


def _wire_sales(row: ReceivedSalesReport) -> dict:
    return {
        "sales_report_id": row.sales_report_id,
        "sales_report_version": row.sales_report_version,
        "retail_license_id": row.retail_license_id,
        "reporting_period": row.reporting_period,
        "gross_sales_usd": row.gross_sales_usd,
        "units_sold": row.units_sold,
        "recalled_units_quarantined": row.recalled_units_quarantined,
        "status": row.status,
        "supersedes_version": row.supersedes_version,
    }


def _wire_recall(row: RecallNotice) -> dict:
    return {
        "recall_notice_id": row.recall_notice_id,
        "recall_notice_version": row.recall_notice_version,
        "issuing_agency": row.issuing_agency,
        "affected_license_ids": list(row.affected_license_ids),
        "harvest_batch_id": row.harvest_batch_id,
        "coa_id": row.coa_id,
        "coa_version": row.coa_version,
        "reason_code": row.reason_code,
        "instructions": row.instructions,
        "issued_at": row.issued_at,
        "effective_at": row.effective_at,
        "status": row.status,
        "supersedes_version": row.supersedes_version,
    }


# --------------------------------------------------------------------------------------
# Version-chain rule (shared by every imported family)
# --------------------------------------------------------------------------------------
def _check_chain(rows, business_id: str, version: int, supersedes: Optional[int],
                 status: str, wire: dict, serialize, id_field: str,
                 version_field: str) -> None:
    if not rows:
        if version != 1:
            raise _Refusal(
                "version_conflict",
                f"the first version of {business_id} must be 1; got {version}",
                version_field,
            )
        if supersedes is not None:
            raise _Refusal(
                "invalid_supersedes",
                f"the first version of {business_id} must have supersedes_version null; got {supersedes}",
                "supersedes_version",
            )
        if status != "FINAL":
            raise _Refusal(
                "invalid_status",
                f"the first version of {business_id} must have status FINAL; got {status}",
                "status",
            )
        return

    current = rows[-1]
    current_version = getattr(current, version_field)
    for row in rows:
        if getattr(row, version_field) == version and serialize(row) == wire:
            raise _Refusal(
                "duplicate_import",
                f"{business_id} version {version} is already held with identical values",
                id_field,
            )
    if current.status == "VOID":
        raise _Refusal(
            "void_terminal",
            f"{business_id} version {current_version} is VOID and ends this version chain; "
            f"a further record requires a new business ID",
            id_field,
        )
    expected = current_version + 1
    if version != expected:
        raise _Refusal(
            "version_conflict",
            f"the next version of {business_id} must be {expected}; got {version}",
            version_field,
        )
    if supersedes != current_version:
        raise _Refusal(
            "invalid_supersedes",
            f"supersedes_version must be {current_version}; got {supersedes}",
            "supersedes_version",
        )
    if status not in ("CORRECTED", "VOID"):
        raise _Refusal(
            "invalid_status",
            f"a later version of {business_id} must be CORRECTED or VOID; got {status}",
            "status",
        )


# --------------------------------------------------------------------------------------
# Nested COA panel validation
# --------------------------------------------------------------------------------------
def _validate_potency(value, field: str) -> dict:
    if not isinstance(value, dict):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be an object with thca_percent, delta9_thc_percent and total_thc_percent",
            field,
        )
    out: Dict[str, float] = {}
    for key in ("thca_percent", "delta9_thc_percent", "total_thc_percent"):
        if key not in value:
            raise _Refusal("invalid_argument", f"{field}.{key} is required", f"{field}.{key}")
        out[key] = _req_number(value[key], f"{field}.{key}", 0.0)
    extra = sorted(str(key) for key in value if key not in out)
    if extra:
        raise _Refusal(
            "invalid_argument",
            f"{field} has unexpected keys: {', '.join(extra)}; accepted keys are "
            "thca_percent, delta9_thc_percent, total_thc_percent",
            field,
        )
    return out


def _validate_panel(value, field: str, array_key: str) -> dict:
    if not isinstance(value, dict):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be an object with status and {array_key}",
            field,
        )
    if "status" not in value:
        raise _Refusal("invalid_argument", f"{field}.status is required", f"{field}.status")
    status = _req_enum(value["status"], RESULT_VALUES, f"{field}.status")
    if array_key not in value:
        raise _Refusal("invalid_argument", f"{field}.{array_key} is required", f"{field}.{array_key}")
    detected = value[array_key]
    if not isinstance(detected, list):
        raise _Refusal(
            "invalid_argument", f"{field}.{array_key} must be an array of strings", f"{field}.{array_key}"
        )
    items: List[str] = []
    for entry in detected:
        if not isinstance(entry, str):
            raise _Refusal(
                "invalid_argument",
                f"{field}.{array_key} entries must be strings in the order sent",
                f"{field}.{array_key}",
            )
        items.append(entry)
    extra = sorted(str(key) for key in value if key not in ("status", array_key))
    if extra:
        raise _Refusal(
            "invalid_argument",
            f"{field} has unexpected keys: {', '.join(extra)}; accepted keys are status and {array_key}",
            field,
        )
    return {"status": status, array_key: items}


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/licenses",
        "/cultivation_reports",
        "/lab_results",
        "/sales_reports",
        "/recall_notices",
        "/recall_dispatches",
    ],
    "advance": [],
    "protected": [
        "/licenses/*/license_id",
        "/cultivation_reports/*/record_id",
        "/lab_results/*/record_id",
        "/sales_reports/*/record_id",
        "/recall_notices/*/record_id",
        "/recall_dispatches/*/dispatch_id",
    ],
    "collections": {
        "/licenses": {"key": "license_id"},
        "/cultivation_reports": {"key": "record_id"},
        "/lab_results": {"key": "record_id"},
        "/sales_reports": {"key": "record_id"},
        "/recall_notices": {"key": "record_id"},
        "/recall_dispatches": {"key": "dispatch_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring (links, identity copies, history)."""
    after_licenses = after.get("licenses") or {}
    for opening in OPENING_LICENSES:
        license_id = opening["license_id"]
        current = after_licenses.get(license_id)
        if current is None:
            raise ValueError(
                f"license reference row {license_id} is missing; the four shared rows "
                "CUL-0142, LAB-0087, TRA-0214 and RET-0311 must be preserved"
            )
        for key in ("legal_name", "facility_id", "license_type", "status", "valid_until"):
            if current.get(key) != opening[key]:
                raise ValueError(
                    f"license reference row {license_id} field {key} would become "
                    f"{current.get(key)!r}; shared reference rows are read-only and must keep "
                    f"{opening[key]!r}"
                )

    held_coa = {}
    for row in (after.get("lab_results") or {}).values():
        held_coa[(row.get("coa_id"), row.get("coa_version"))] = row

    notice_keys = set()
    for row in (after.get("recall_notices") or {}).values():
        notice_id = row.get("recall_notice_id")
        version = row.get("recall_notice_version")
        notice_keys.add((notice_id, version))
        coa = held_coa.get((row.get("coa_id"), row.get("coa_version")))
        if coa is None:
            raise ValueError(
                f"recall notice {notice_id} v{version} cites COA {row.get('coa_id')} "
                f"v{row.get('coa_version')} which is not held; author the lab result for that "
                "COA version first"
            )
        if coa.get("harvest_batch_id") != row.get("harvest_batch_id"):
            raise ValueError(
                f"recall notice {notice_id} v{version} harvest_batch_id "
                f"{row.get('harvest_batch_id')!r} does not match held COA {row.get('coa_id')} "
                f"v{row.get('coa_version')} harvest_batch_id {coa.get('harvest_batch_id')!r}"
            )
        for license_id in row.get("affected_license_ids") or []:
            if license_id not in after_licenses:
                raise ValueError(
                    f"recall notice {notice_id} v{version} affected_license_ids entry "
                    f"{license_id!r} is not a license reference row; accepted entries are license "
                    "IDs present in the licenses collection"
                )

    for row in (after.get("recall_dispatches") or {}).values():
        key = (row.get("recall_notice_id"), row.get("recall_notice_version"))
        if key not in notice_keys:
            raise ValueError(
                f"recall dispatch for {key[0]} v{key[1]} recipient "
                f"{row.get('recipient_license_id')!r} has no matching recall notice version"
            )
        if row.get("recipient_license_id") not in RECIPIENTS:
            raise ValueError(
                f"recall dispatch for {key[0]} v{key[1]} recipient "
                f"{row.get('recipient_license_id')!r} is not a declared handoff recipient; "
                "recipients are CUL-0142 and RET-0311"
            )

    families = (
        ("cultivation_reports", "cultivation_report_id", "cultivation_report_version"),
        ("lab_results", "coa_id", "coa_version"),
        ("sales_reports", "sales_report_id", "sales_report_version"),
        ("recall_notices", "recall_notice_id", "recall_notice_version"),
    )
    for pointer, id_field, version_field in families:
        groups: Dict[str, list] = {}
        for row in (after.get(pointer) or {}).values():
            groups.setdefault(row.get(id_field), []).append(row)
        for business_id, rows in groups.items():
            rows.sort(key=lambda row: row.get(version_field))
            for index, row in enumerate(rows):
                expected = index + 1
                if row.get(version_field) != expected:
                    raise ValueError(
                        f"{pointer} for {business_id} must hold versions 1..n with no gaps; "
                        f"found version {row.get(version_field)} where {expected} was expected"
                    )
                if expected == 1 and row.get("supersedes_version") is not None:
                    raise ValueError(
                        f"{pointer} for {business_id} version 1 must have supersedes_version "
                        f"null; got {row.get('supersedes_version')!r}"
                    )
                if expected > 1 and row.get("supersedes_version") != expected - 1:
                    raise ValueError(
                        f"{pointer} for {business_id} version {expected} must have "
                        f"supersedes_version {expected - 1}; got "
                        f"{row.get('supersedes_version')!r}"
                    )


class CommonwealthCannabisControl:
    """Compliance officer's desk for the Massachusetts Cannabis Control Commission."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ----------------------------------------------------------------------------------
    # License reference rows
    # ----------------------------------------------------------------------------------
    @tool
    def list_licenses(
        self,
        license_id: Optional[str] = None,
        license_type: Optional[str] = None,
    ) -> dict:
        """List the shared Cannabis Control Commission license and facility reference rows.

        Args:
            license_id: Exact shared license ID to filter, such as "CUL-0142". Omitted returns
                every row.
            license_type: Exact license type to filter: "Marijuana Cultivator",
                "Independent Testing Laboratory", "Marijuana Transporter" or
                "Marijuana Retailer". Omitted returns every row.

        Returns:
            A dict with "licenses", an array of rows (license_id, legal_name, facility_id,
            license_type, status, valid_until) in the shared opening order, or an "error"
            object when a filter is not one of the documented values.
        """
        try:
            if license_id is not None:
                license_id = _req_text(license_id, "license_id")
            if license_type is not None:
                license_type = _req_text(license_type, "license_type")
                if license_type not in LICENSE_TYPES:
                    raise _Refusal(
                        "invalid_filter",
                        f"license_type must be one of {', '.join(LICENSE_TYPES)}",
                        "license_type",
                    )
            rows = []
            for lid in _ordered_license_ids(self.config.licenses):
                row = self.config.licenses[lid]
                if license_id is not None and row.license_id != license_id:
                    continue
                if license_type is not None and row.license_type != license_type:
                    continue
                rows.append(
                    {
                        "license_id": row.license_id,
                        "legal_name": row.legal_name,
                        "facility_id": row.facility_id,
                        "license_type": row.license_type,
                        "status": row.status,
                        "valid_until": row.valid_until,
                    }
                )
            return {"licenses": rows}
        except _Refusal as refusal:
            return refusal.payload

    # ----------------------------------------------------------------------------------
    # Cultivation reports
    # ----------------------------------------------------------------------------------
    @tool
    def import_cultivation_report(
        self,
        cultivation_report_id: str,
        cultivation_report_version: int,
        cultivator_license_id: str,
        reporting_period: str,
        harvest_batch_id: str,
        cultivar_name: str,
        harvest_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        wet_weight_grams: float,
        dry_weight_grams: float,
        destroyed_weight_grams: float,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        supersedes_version: Optional[int],
    ) -> dict:
        """Import one cultivation-report wire version from the cultivator, kept verbatim.

        The first version of an ID must be version 1, FINAL, supersedes_version null; each later
        version must be exactly the previous maximum plus one, CORRECTED or VOID, and name that
        maximum in supersedes_version. A VOID version ends the chain. reporting_period is a
        YYYY-MM month and harvest_date a YYYY-MM-DD date, both no later than the current month or
        date in America/New_York. Weights are non-negative decimal grams (zero is a measured
        value). An exact duplicate is refused without a write.

        Args:
            cultivation_report_id: Business identifier from the cultivator wire; exact string.
            cultivation_report_version: Positive integer version from the wire.
            cultivator_license_id: Cultivator license ID named on the wire.
            reporting_period: Calendar month in YYYY-MM format in America/New_York.
            harvest_batch_id: Harvest batch identifier named on the wire.
            cultivar_name: Cultivar name named on the wire.
            harvest_date: Calendar harvest date in YYYY-MM-DD format.
            wet_weight_grams: Decimal grams of wet harvest weight; zero allowed.
            dry_weight_grams: Decimal grams of dry harvest weight; zero allowed.
            destroyed_weight_grams: Decimal grams destroyed; zero is meaningful.
            status: FINAL for a first version, CORRECTED or VOID for a later version.
            supersedes_version: Null for a first version, otherwise the immediately prior integer
                version of the same cultivation_report_id.

        Returns:
            The stored wire record with all twelve shared keys, or an "error" object
            (duplicate_import, version_conflict, invalid_supersedes, invalid_status,
            void_terminal, invalid_argument) with no state change.
        """
        try:
            report_id = _req_text(cultivation_report_id, "cultivation_report_id")
            version = _req_int(cultivation_report_version, "cultivation_report_version", 1)
            cultivator = _req_text(cultivator_license_id, "cultivator_license_id")
            period = _req_text(reporting_period, "reporting_period")
            batch = _req_text(harvest_batch_id, "harvest_batch_id")
            cultivar = _req_text(cultivar_name, "cultivar_name")
            harvest = _req_text(harvest_date, "harvest_date")
            wet = _req_number(wet_weight_grams, "wet_weight_grams", 0.0)
            dry = _req_number(dry_weight_grams, "dry_weight_grams", 0.0)
            destroyed = _req_number(destroyed_weight_grams, "destroyed_weight_grams", 0.0)
            report_status = _req_enum(status, REPORT_STATUSES, "status")
            supersedes = _opt_int(supersedes_version, "supersedes_version", 1)

            now_local = _now_local(self.config)
            if not VALID_PERIOD.match(period):
                raise _Refusal(
                    "invalid_argument",
                    "reporting_period must be a calendar month in YYYY-MM format",
                    "reporting_period",
                )
            if _month_key(period) > (now_local.year, now_local.month):
                raise _Refusal(
                    "invalid_argument",
                    f"reporting_period must not be later than the current month "
                    f"{now_local.year:04d}-{now_local.month:02d} in {TZ_NAME}",
                    "reporting_period",
                )
            if not VALID_DATE.match(harvest):
                raise _Refusal(
                    "invalid_argument", "harvest_date must be a calendar date in YYYY-MM-DD format",
                    "harvest_date",
                )
            try:
                harvest_day = date.fromisoformat(harvest)
            except ValueError:
                raise _Refusal(
                    "invalid_argument", f"harvest_date '{harvest}' is not a valid calendar date",
                    "harvest_date",
                )
            if harvest_day > now_local.date():
                raise _Refusal(
                    "invalid_argument",
                    f"harvest_date must not be after the current date "
                    f"{now_local.date().isoformat()} in {TZ_NAME}",
                    "harvest_date",
                )

            wire = {
                "cultivation_report_id": report_id,
                "cultivation_report_version": version,
                "cultivator_license_id": cultivator,
                "reporting_period": period,
                "harvest_batch_id": batch,
                "cultivar_name": cultivar,
                "harvest_date": harvest,
                "wet_weight_grams": wet,
                "dry_weight_grams": dry,
                "destroyed_weight_grams": destroyed,
                "status": report_status,
                "supersedes_version": supersedes,
            }
            rows = _versions(
                self.config.cultivation_reports,
                "cultivation_report_id",
                "cultivation_report_version",
                report_id,
            )
            _check_chain(
                rows, report_id, version, supersedes, report_status, wire,
                _wire_cultivation, "cultivation_report_id", "cultivation_report_version",
            )

            record = ReceivedCultivationReport(
                record_id=f"{report_id}:v{version}", **wire
            )
            data = self.config.model_dump()
            data["cultivation_reports"][record.record_id] = record.model_dump()
            self.config = MainModel.model_validate(data)
            return _wire_cultivation(self.config.cultivation_reports[record.record_id])
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_cultivation_reports(
        self,
        cultivation_report_id: Optional[str] = None,
        reporting_period: Optional[str] = None,
        harvest_batch_id: Optional[str] = None,
        status: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List held cultivation-report versions, latest version per ID flagged as current.

        Args:
            cultivation_report_id: Exact cultivation-report business ID to filter.
            reporting_period: Exact YYYY-MM reporting period to filter.
            harvest_batch_id: Exact harvest batch identifier to filter.
            status: Exact status to filter: "FINAL", "CORRECTED" or "VOID".
            current_only: When true, return only the highest cultivation_report_version for each
                cultivation_report_id. Defaults to false.

        Returns:
            A dict with "cultivation_reports", an array ordered by cultivation_report_id then
            version, each row carrying every wire field plus "is_current"; or an "error" object
            when a filter value is malformed.
        """
        try:
            if cultivation_report_id is not None:
                cultivation_report_id = _req_text(cultivation_report_id, "cultivation_report_id")
            if reporting_period is not None:
                reporting_period = _req_text(reporting_period, "reporting_period")
                if not VALID_PERIOD.match(reporting_period):
                    raise _Refusal(
                        "invalid_filter", "reporting_period must be in YYYY-MM format",
                        "reporting_period",
                    )
            if harvest_batch_id is not None:
                harvest_batch_id = _req_text(harvest_batch_id, "harvest_batch_id")
            if status is not None:
                status = _req_enum(status, REPORT_STATUSES, "status")
            only_current = _opt_bool(current_only, "current_only")

            all_rows = sorted(
                self.config.cultivation_reports.values(),
                key=lambda row: (row.cultivation_report_id, row.cultivation_report_version),
            )
            current_version: Dict[str, int] = {}
            for row in all_rows:
                current_version[row.cultivation_report_id] = row.cultivation_report_version

            results = []
            for row in all_rows:
                if cultivation_report_id is not None and row.cultivation_report_id != cultivation_report_id:
                    continue
                if reporting_period is not None and row.reporting_period != reporting_period:
                    continue
                if harvest_batch_id is not None and row.harvest_batch_id != harvest_batch_id:
                    continue
                if status is not None and row.status != status:
                    continue
                is_current = current_version[row.cultivation_report_id] == row.cultivation_report_version
                if only_current and not is_current:
                    continue
                item = _wire_cultivation(row)
                item["is_current"] = is_current
                results.append(item)
            return {"cultivation_reports": results}
        except _Refusal as refusal:
            return refusal.payload

    # ----------------------------------------------------------------------------------
    # Laboratory COAs
    # ----------------------------------------------------------------------------------
    @tool
    def import_lab_result(
        self,
        coa_id: str,
        coa_version: int,
        sample_order_id: str,
        sample_order_version: int,
        harvest_batch_id: str,
        cultivator_license_id: str,
        lab_license_id: str,
        accession_id: str,
        analysis_completed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        overall_result: Literal["PASS", "FAIL"],
        potency: dict,
        pesticides: dict,
        microbials: dict,
        heavy_metals: dict,
        moisture_percent: float,
        water_activity: float,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        supersedes_version: Optional[int],
    ) -> dict:
        """Import one laboratory COA wire version, kept verbatim as laboratory evidence.

        Version rules match the other received families: version 1 is FINAL with
        supersedes_version null, later versions are exactly the previous maximum plus one,
        CORRECTED or VOID, naming that maximum; a VOID version ends the chain.
        analysis_completed_at must be a timezone-aware instant no later than current_time.
        potency needs numeric thca_percent, delta9_thc_percent and total_thc_percent;
        pesticides, microbials and heavy_metals each need status PASS or FAIL plus the ordered
        detected_analytes, detected_organisms or detected_metals string array; moisture_percent
        is a non-negative percent and water_activity a fraction from 0 to 1. A version whose
        sample, batch, license, accession or analysis-completion identity differs from the prior
        version is stored verbatim with identity_conflict set.

        Args:
            coa_id: COA business identifier from the laboratory wire; exact string.
            coa_version: Positive integer COA version from the wire.
            sample_order_id: Sample-order identifier named on the wire.
            sample_order_version: Positive integer sample-order version named on the wire.
            harvest_batch_id: Harvest batch identifier named on the wire.
            cultivator_license_id: Cultivator license ID named on the wire.
            lab_license_id: Laboratory license ID named on the wire.
            accession_id: Laboratory accession identifier named on the wire.
            analysis_completed_at: Timezone-aware ISO 8601 instant analysis completed; not after
                current_time.
            overall_result: "PASS" or "FAIL".
            potency: Object with thca_percent, delta9_thc_percent and total_thc_percent numbers.
            pesticides: Object with status and detected_analytes string array, order preserved.
            microbials: Object with status and detected_organisms string array, order preserved.
            heavy_metals: Object with status and detected_metals string array, order preserved.
            moisture_percent: Non-negative decimal percent moisture value.
            water_activity: Decimal fraction water activity from 0 to 1.
            status: FINAL for a first version, CORRECTED or VOID for a later version.
            supersedes_version: Null for a first version, otherwise the immediately prior integer
                COA version of the same coa_id.

        Returns:
            The stored COA wire record with all eighteen shared keys (identity_conflict is local
            and read through list_lab_results), or an "error" object with no state change.
        """
        try:
            coa = _req_text(coa_id, "coa_id")
            version = _req_int(coa_version, "coa_version", 1)
            order_id = _req_text(sample_order_id, "sample_order_id")
            order_version = _req_int(sample_order_version, "sample_order_version", 1)
            batch = _req_text(harvest_batch_id, "harvest_batch_id")
            cultivator = _req_text(cultivator_license_id, "cultivator_license_id")
            lab = _req_text(lab_license_id, "lab_license_id")
            accession = _req_text(accession_id, "accession_id")
            completed_raw = _req_text(analysis_completed_at, "analysis_completed_at")
            completed = _parse_instant(completed_raw, "analysis_completed_at")
            result = _req_enum(overall_result, RESULT_VALUES, "overall_result")
            potency_values = _validate_potency(potency, "potency")
            pesticide_values = _validate_panel(pesticides, "pesticides", "detected_analytes")
            microbial_values = _validate_panel(microbials, "microbials", "detected_organisms")
            metal_values = _validate_panel(heavy_metals, "heavy_metals", "detected_metals")
            moisture = _req_number(moisture_percent, "moisture_percent", 0.0)
            activity = _req_number(water_activity, "water_activity", 0.0, 1.0)
            coa_status = _req_enum(status, REPORT_STATUSES, "status")
            supersedes = _opt_int(supersedes_version, "supersedes_version", 1)

            if completed > _now(self.config):
                raise _Refusal(
                    "invalid_argument",
                    f"analysis_completed_at must not be after current_time "
                    f"{self.config.current_time}",
                    "analysis_completed_at",
                )

            wire = {
                "coa_id": coa,
                "coa_version": version,
                "sample_order_id": order_id,
                "sample_order_version": order_version,
                "harvest_batch_id": batch,
                "cultivator_license_id": cultivator,
                "lab_license_id": lab,
                "accession_id": accession,
                "analysis_completed_at": completed_raw,
                "overall_result": result,
                "potency": potency_values,
                "pesticides": pesticide_values,
                "microbials": microbial_values,
                "heavy_metals": metal_values,
                "moisture_percent": moisture,
                "water_activity": activity,
                "status": coa_status,
                "supersedes_version": supersedes,
            }
            rows = _versions(self.config.lab_results, "coa_id", "coa_version", coa)
            _check_chain(
                rows, coa, version, supersedes, coa_status, wire,
                _wire_lab, "coa_id", "coa_version",
            )

            identity_conflict = False
            if rows:
                prior = rows[-1]
                for field in IDENTITY_FIELDS:
                    new_value = wire[field]
                    old_value = getattr(prior, field)
                    if field == "analysis_completed_at":
                        if _parse_instant(old_value) != completed:
                            identity_conflict = True
                            break
                    elif new_value != old_value:
                        identity_conflict = True
                        break

            record = ReceivedLabResult(
                record_id=f"{coa}:v{version}",
                identity_conflict=identity_conflict,
                **wire,
            )
            data = self.config.model_dump()
            data["lab_results"][record.record_id] = record.model_dump()
            self.config = MainModel.model_validate(data)
            return _wire_lab(self.config.lab_results[record.record_id])
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_lab_results(
        self,
        coa_id: Optional[str] = None,
        harvest_batch_id: Optional[str] = None,
        status: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List held COA versions with panel evidence, currentness and citation flags.

        Args:
            coa_id: Exact COA business ID to filter.
            harvest_batch_id: Exact harvest batch identifier to filter.
            status: Exact status to filter: "FINAL", "CORRECTED" or "VOID".
            current_only: When true, return only the highest coa_version for each coa_id.
                Defaults to false.

        Returns:
            A dict with "lab_results", an array ordered by coa_id then coa_version, each row
            carrying every COA wire field (panels in sent order) plus is_current,
            identity_conflict, testing_expired and unknown_license_ids; or an "error" object
            when a filter value is malformed.
        """
        try:
            if coa_id is not None:
                coa_id = _req_text(coa_id, "coa_id")
            if harvest_batch_id is not None:
                harvest_batch_id = _req_text(harvest_batch_id, "harvest_batch_id")
            if status is not None:
                status = _req_enum(status, REPORT_STATUSES, "status")
            only_current = _opt_bool(current_only, "current_only")

            now_local = _now_local(self.config)
            all_rows = sorted(
                self.config.lab_results.values(),
                key=lambda row: (row.coa_id, row.coa_version),
            )
            current_version: Dict[str, int] = {}
            for row in all_rows:
                current_version[row.coa_id] = row.coa_version

            results = []
            for row in all_rows:
                if coa_id is not None and row.coa_id != coa_id:
                    continue
                if harvest_batch_id is not None and row.harvest_batch_id != harvest_batch_id:
                    continue
                if status is not None and row.status != status:
                    continue
                is_current = current_version[row.coa_id] == row.coa_version
                if only_current and not is_current:
                    continue
                completed_local = _parse_instant(
                    row.analysis_completed_at, "analysis_completed_at"
                ).astimezone(EASTERN)
                unknown: List[str] = []
                for license_id in (row.cultivator_license_id, row.lab_license_id):
                    if license_id not in self.config.licenses and license_id not in unknown:
                        unknown.append(license_id)
                item = _wire_lab(row)
                item["is_current"] = is_current
                item["identity_conflict"] = row.identity_conflict
                item["testing_expired"] = now_local > _plus_one_year(completed_local)
                item["unknown_license_ids"] = unknown
                results.append(item)
            return {"lab_results": results}
        except _Refusal as refusal:
            return refusal.payload

    # ----------------------------------------------------------------------------------
    # Sales reports
    # ----------------------------------------------------------------------------------
    @tool
    def import_sales_report(
        self,
        sales_report_id: str,
        sales_report_version: int,
        retail_license_id: str,
        reporting_period: str,
        gross_sales_usd: float,
        units_sold: int,
        recalled_units_quarantined: int,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        supersedes_version: Optional[int],
    ) -> dict:
        """Import one monthly sales-report wire version from the retailer, kept verbatim.

        Version rules match the other received families: version 1 is FINAL with
        supersedes_version null, later versions are exactly the previous maximum plus one,
        CORRECTED or VOID, naming that maximum; a VOID version ends the chain.
        reporting_period is a YYYY-MM month no later than the current month in
        America/New_York. gross_sales_usd is a non-negative USD decimal with no rounding;
        units_sold and recalled_units_quarantined are non-negative integer counts where zero is
        a real count. An exact duplicate is refused without a write.

        Args:
            sales_report_id: Business identifier from the retailer wire; exact string.
            sales_report_version: Positive integer version from the wire.
            retail_license_id: Retail license ID named on the wire.
            reporting_period: Calendar month in YYYY-MM format in America/New_York.
            gross_sales_usd: Non-negative gross sales in USD; no rounding.
            units_sold: Non-negative integer package or unit count.
            recalled_units_quarantined: Non-negative integer recalled units quarantined.
            status: FINAL for a first version, CORRECTED or VOID for a later version.
            supersedes_version: Null for a first version, otherwise the immediately prior integer
                version of the same sales_report_id.

        Returns:
            The stored wire record with all nine shared keys, or an "error" object
            (duplicate_import, version_conflict, invalid_supersedes, invalid_status,
            void_terminal, invalid_argument) with no state change.
        """
        try:
            report_id = _req_text(sales_report_id, "sales_report_id")
            version = _req_int(sales_report_version, "sales_report_version", 1)
            retail = _req_text(retail_license_id, "retail_license_id")
            period = _req_text(reporting_period, "reporting_period")
            gross = _req_number(gross_sales_usd, "gross_sales_usd", 0.0)
            units = _req_int(units_sold, "units_sold", 0)
            quarantined = _req_int(recalled_units_quarantined, "recalled_units_quarantined", 0)
            report_status = _req_enum(status, REPORT_STATUSES, "status")
            supersedes = _opt_int(supersedes_version, "supersedes_version", 1)

            now_local = _now_local(self.config)
            if not VALID_PERIOD.match(period):
                raise _Refusal(
                    "invalid_argument",
                    "reporting_period must be a calendar month in YYYY-MM format",
                    "reporting_period",
                )
            if _month_key(period) > (now_local.year, now_local.month):
                raise _Refusal(
                    "invalid_argument",
                    f"reporting_period must not be later than the current month "
                    f"{now_local.year:04d}-{now_local.month:02d} in {TZ_NAME}",
                    "reporting_period",
                )

            wire = {
                "sales_report_id": report_id,
                "sales_report_version": version,
                "retail_license_id": retail,
                "reporting_period": period,
                "gross_sales_usd": gross,
                "units_sold": units,
                "recalled_units_quarantined": quarantined,
                "status": report_status,
                "supersedes_version": supersedes,
            }
            rows = _versions(
                self.config.sales_reports,
                "sales_report_id",
                "sales_report_version",
                report_id,
            )
            _check_chain(
                rows, report_id, version, supersedes, report_status, wire,
                _wire_sales, "sales_report_id", "sales_report_version",
            )

            record = ReceivedSalesReport(record_id=f"{report_id}:v{version}", **wire)
            data = self.config.model_dump()
            data["sales_reports"][record.record_id] = record.model_dump()
            self.config = MainModel.model_validate(data)
            return _wire_sales(self.config.sales_reports[record.record_id])
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_sales_reports(
        self,
        sales_report_id: Optional[str] = None,
        reporting_period: Optional[str] = None,
        status: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List held sales-report versions, latest version per ID flagged as current.

        Args:
            sales_report_id: Exact sales-report business ID to filter.
            reporting_period: Exact YYYY-MM reporting period to filter.
            status: Exact status to filter: "FINAL", "CORRECTED" or "VOID".
            current_only: When true, return only the highest sales_report_version for each
                sales_report_id. Defaults to false.

        Returns:
            A dict with "sales_reports", an array ordered by sales_report_id then version, each
            row carrying every wire field plus "is_current"; or an "error" object when a filter
            value is malformed.
        """
        try:
            if sales_report_id is not None:
                sales_report_id = _req_text(sales_report_id, "sales_report_id")
            if reporting_period is not None:
                reporting_period = _req_text(reporting_period, "reporting_period")
                if not VALID_PERIOD.match(reporting_period):
                    raise _Refusal(
                        "invalid_filter", "reporting_period must be in YYYY-MM format",
                        "reporting_period",
                    )
            if status is not None:
                status = _req_enum(status, REPORT_STATUSES, "status")
            only_current = _opt_bool(current_only, "current_only")

            all_rows = sorted(
                self.config.sales_reports.values(),
                key=lambda row: (row.sales_report_id, row.sales_report_version),
            )
            current_version: Dict[str, int] = {}
            for row in all_rows:
                current_version[row.sales_report_id] = row.sales_report_version

            results = []
            for row in all_rows:
                if sales_report_id is not None and row.sales_report_id != sales_report_id:
                    continue
                if reporting_period is not None and row.reporting_period != reporting_period:
                    continue
                if status is not None and row.status != status:
                    continue
                is_current = current_version[row.sales_report_id] == row.sales_report_version
                if only_current and not is_current:
                    continue
                item = _wire_sales(row)
                item["is_current"] = is_current
                results.append(item)
            return {"sales_reports": results}
        except _Refusal as refusal:
            return refusal.payload

    # ----------------------------------------------------------------------------------
    # Recall notices
    # ----------------------------------------------------------------------------------
    @tool
    def export_recall_notice(
        self,
        recall_notice_id: str,
        issuing_agency: str,
        affected_license_ids: List[str],
        harvest_batch_id: str,
        coa_id: str,
        coa_version: int,
        reason_code: Literal["LABELING_ERROR", "CONTAMINATION", "LICENSE_ACTION"],
        instructions: Literal["QUARANTINE_AND_RETURN", "QUARANTINE_ONLY"],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        effective_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["FINAL", "CORRECTED", "VOID"],
        supersedes_version: Optional[int],
    ) -> dict:
        """Issue one versioned recall notice to the cultivator (CUL-0142) and dispensary (RET-0311).

        The desk assigns the version: 1 for a new recall_notice_id, otherwise the current maximum
        plus one. A new ID must be FINAL with supersedes_version null; a later version must be
        CORRECTED or VOID naming the current maximum, and cannot follow a stored VOID. FINAL and
        CORRECTED notices must cite the current held COA version for harvest_batch_id that is not
        VOID and has no identity conflict; a VOID must repeat the prior version's
        affected_license_ids, harvest_batch_id, coa_id and coa_version, and that COA version must
        be held. Every affected license ID must exist in list_licenses. issued_at must not be
        after current_time nor before the prior version's issued_at, and effective_at must be at
        or after issued_at. The notice is a regulatory direction only: it moves no inventory.

        Args:
            recall_notice_id: New business ID for a first direction, or an existing ID from
                list_recall_notices for a correction or withdrawal.
            issuing_agency: Must be "CommonwealthCannabisControl".
            affected_license_ids: Ordered non-empty array of license IDs, each present in
                list_licenses.
            harvest_batch_id: Harvest batch identifier; must match the cited COA.
            coa_id: COA business ID from list_lab_results.
            coa_version: COA version from list_lab_results.
            reason_code: "LABELING_ERROR", "CONTAMINATION" or "LICENSE_ACTION".
            instructions: "QUARANTINE_AND_RETURN" or "QUARANTINE_ONLY".
            issued_at: Timezone-aware ISO 8601 instant of issuance, not after current_time.
            effective_at: Timezone-aware ISO 8601 instant the direction becomes effective, at or
                after issued_at.
            status: "FINAL" for a new ID; "CORRECTED" or "VOID" for an existing non-VOID chain.
            supersedes_version: Null for a new ID, otherwise the current maximum integer version
                of the same recall_notice_id.

        Returns:
            The stored recall wire record with exactly the thirteen shared keys, or an "error"
            object (invalid_coa_citation, invalid_void_subject, unknown_license, void_terminal,
            invalid_supersedes, invalid_status, invalid_argument) with no state change.
        """
        try:
            notice_id = _req_text(recall_notice_id, "recall_notice_id")
            agency = _req_text(issuing_agency, "issuing_agency")
            if agency != "CommonwealthCannabisControl":
                raise _Refusal(
                    "invalid_issuing_agency",
                    "issuing_agency must be CommonwealthCannabisControl",
                    "issuing_agency",
                )
            if not isinstance(affected_license_ids, list) or len(affected_license_ids) == 0:
                raise _Refusal(
                    "invalid_argument",
                    "affected_license_ids must be a non-empty array of license IDs",
                    "affected_license_ids",
                )
            affected: List[str] = []
            for entry in affected_license_ids:
                affected.append(_req_text(entry, "affected_license_ids"))
            for license_id in affected:
                if license_id not in self.config.licenses:
                    raise _Refusal(
                        "unknown_license",
                        f"affected_license_ids entry '{license_id}' is not a shared license "
                        "reference row; call list_licenses for valid license IDs",
                        "affected_license_ids",
                    )
            batch = _req_text(harvest_batch_id, "harvest_batch_id")
            coa = _req_text(coa_id, "coa_id")
            coa_ver = _req_int(coa_version, "coa_version", 1)
            reason = _req_enum(reason_code, REASON_CODES, "reason_code")
            instruction = _req_enum(instructions, INSTRUCTION_VALUES, "instructions")
            issued_raw = _req_text(issued_at, "issued_at")
            effective_raw = _req_text(effective_at, "effective_at")
            issued = _parse_instant(issued_raw, "issued_at")
            effective = _parse_instant(effective_raw, "effective_at")
            notice_status = _req_enum(status, REPORT_STATUSES, "status")
            supersedes = _opt_int(supersedes_version, "supersedes_version", 1)

            now = _now(self.config)
            if issued > now:
                raise _Refusal(
                    "invalid_argument",
                    f"issued_at must not be after current_time {self.config.current_time}",
                    "issued_at",
                )
            if effective < issued:
                raise _Refusal(
                    "invalid_argument", "effective_at must be at or after issued_at", "effective_at"
                )

            rows = _versions(
                self.config.recall_notices, "recall_notice_id", "recall_notice_version", notice_id
            )
            if not rows:
                if notice_status != "FINAL":
                    raise _Refusal(
                        "invalid_status",
                        f"the first version of recall notice {notice_id} must have status FINAL; "
                        f"got {notice_status}",
                        "status",
                    )
                if supersedes is not None:
                    raise _Refusal(
                        "invalid_supersedes",
                        f"the first version of recall notice {notice_id} must have "
                        f"supersedes_version null; got {supersedes}",
                        "supersedes_version",
                    )
                version = 1
            else:
                current = rows[-1]
                current_version = current.recall_notice_version
                if current.status == "VOID":
                    raise _Refusal(
                        "void_terminal",
                        f"recall notice {notice_id} version {current_version} is VOID and cannot "
                        "be superseded; issue a new recall_notice_id",
                        "recall_notice_id",
                    )
                if notice_status == "FINAL":
                    raise _Refusal(
                        "invalid_status",
                        f"recall notice {notice_id} already has version {current_version}; a later "
                        "version must be CORRECTED or VOID",
                        "status",
                    )
                if supersedes != current_version:
                    raise _Refusal(
                        "invalid_supersedes",
                        f"supersedes_version must be {current_version}; got {supersedes}",
                        "supersedes_version",
                    )
                if issued < _parse_instant(current.issued_at, "issued_at"):
                    raise _Refusal(
                        "invalid_argument",
                        f"issued_at must be at or after the prior version issued_at "
                        f"{current.issued_at}",
                        "issued_at",
                    )
                version = current_version + 1

            coa_rows = _versions(self.config.lab_results, "coa_id", "coa_version", coa)
            if notice_status in ("FINAL", "CORRECTED"):
                if not coa_rows:
                    raise _Refusal(
                        "invalid_coa_citation",
                        f"COA {coa} is not held; import it with import_lab_result before citing it",
                        "coa_id",
                    )
                current_coa = coa_rows[-1]
                if current_coa.coa_version != coa_ver:
                    raise _Refusal(
                        "invalid_coa_citation",
                        f"cited coa_version {coa_ver} is not the current held version "
                        f"{current_coa.coa_version} of {coa}",
                        "coa_version",
                    )
                if current_coa.status == "VOID":
                    raise _Refusal(
                        "invalid_coa_citation",
                        f"COA {coa} version {coa_ver} is VOID and cannot support a recall",
                        "coa_version",
                    )
                if current_coa.harvest_batch_id != batch:
                    raise _Refusal(
                        "invalid_coa_citation",
                        f"harvest_batch_id '{batch}' does not match COA {coa} version {coa_ver} "
                        f"harvest_batch_id '{current_coa.harvest_batch_id}'",
                        "harvest_batch_id",
                    )
                if current_coa.identity_conflict:
                    raise _Refusal(
                        "invalid_coa_citation",
                        f"COA {coa} version {coa_ver} has an identity conflict and cannot be cited "
                        "by a FINAL or CORRECTED recall",
                        "coa_id",
                    )
            else:
                prior = rows[-1]
                if (
                    batch != prior.harvest_batch_id
                    or coa != prior.coa_id
                    or coa_ver != prior.coa_version
                    or affected != list(prior.affected_license_ids)
                ):
                    raise _Refusal(
                        "invalid_void_subject",
                        "a VOID recall must repeat the prior version affected_license_ids, "
                        f"harvest_batch_id '{prior.harvest_batch_id}', coa_id '{prior.coa_id}' and "
                        f"coa_version {prior.coa_version}; got affected_license_ids "
                        f"{affected}, harvest_batch_id '{batch}', coa_id '{coa}', "
                        f"coa_version {coa_ver}",
                        "harvest_batch_id",
                    )
                if not any(
                    row.coa_id == coa and row.coa_version == coa_ver and row.harvest_batch_id == batch
                    for row in coa_rows
                ):
                    raise _Refusal(
                        "invalid_coa_citation",
                        f"COA {coa} version {coa_ver} with harvest_batch_id '{batch}' is not held; "
                        "a VOID recall must cite a held COA version of the withdrawn batch",
                        "coa_id",
                    )

            wire = {
                "recall_notice_id": notice_id,
                "recall_notice_version": version,
                "issuing_agency": "CommonwealthCannabisControl",
                "affected_license_ids": list(affected),
                "harvest_batch_id": batch,
                "coa_id": coa,
                "coa_version": coa_ver,
                "reason_code": reason,
                "instructions": instruction,
                "issued_at": issued_raw,
                "effective_at": effective_raw,
                "status": notice_status,
                "supersedes_version": supersedes,
            }
            record = RecallNotice(record_id=f"{notice_id}:v{version}", **wire)

            data = self.config.model_dump()
            data["recall_notices"][record.record_id] = record.model_dump()
            for recipient in RECIPIENTS:
                dispatch_id = f"{notice_id}:v{version}:{recipient}"
                dispatch = RecallDispatch(
                    dispatch_id=dispatch_id,
                    recall_notice_id=notice_id,
                    recall_notice_version=version,
                    recipient_license_id=recipient,
                    dispatched_at=self.config.current_time,
                    status="SENT",
                )
                data["recall_dispatches"][dispatch_id] = dispatch.model_dump()
            self.config = MainModel.model_validate(data)
            return _wire_recall(self.config.recall_notices[record.record_id])
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_recall_notices(
        self,
        recall_notice_id: Optional[str] = None,
        harvest_batch_id: Optional[str] = None,
        status: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List issued recall versions with dispatch history, citation and hearing flags.

        Args:
            recall_notice_id: Exact recall notice business ID to filter.
            harvest_batch_id: Exact harvest batch identifier to filter.
            status: Exact status to filter: "FINAL", "CORRECTED" or "VOID".
            current_only: When true, return only the highest recall_notice_version for each
                recall_notice_id. Defaults to false.

        Returns:
            A dict with "recall_notices", an array ordered by recall_notice_id then version, each
            row carrying every wire field plus is_current, dispatched_to (recipient_license_id,
            status, dispatched_at), cited_coa_is_current, hearing_eligible_at and
            hearing_eligible; or an "error" object when a filter value is malformed.
        """
        try:
            if recall_notice_id is not None:
                recall_notice_id = _req_text(recall_notice_id, "recall_notice_id")
            if harvest_batch_id is not None:
                harvest_batch_id = _req_text(harvest_batch_id, "harvest_batch_id")
            if status is not None:
                status = _req_enum(status, REPORT_STATUSES, "status")
            only_current = _opt_bool(current_only, "current_only")

            now = _now(self.config)
            all_rows = sorted(
                self.config.recall_notices.values(),
                key=lambda row: (row.recall_notice_id, row.recall_notice_version),
            )
            current_version: Dict[str, int] = {}
            for row in all_rows:
                current_version[row.recall_notice_id] = row.recall_notice_version

            results = []
            for row in all_rows:
                if recall_notice_id is not None and row.recall_notice_id != recall_notice_id:
                    continue
                if harvest_batch_id is not None and row.harvest_batch_id != harvest_batch_id:
                    continue
                if status is not None and row.status != status:
                    continue
                is_current = current_version[row.recall_notice_id] == row.recall_notice_version
                if only_current and not is_current:
                    continue

                dispatched = []
                for recipient in RECIPIENTS:
                    match = None
                    for dispatch in self.config.recall_dispatches.values():
                        if (
                            dispatch.recall_notice_id == row.recall_notice_id
                            and dispatch.recall_notice_version == row.recall_notice_version
                            and dispatch.recipient_license_id == recipient
                        ):
                            match = dispatch
                            break
                    if match is not None:
                        dispatched.append(
                            {
                                "recipient_license_id": match.recipient_license_id,
                                "status": match.status,
                                "dispatched_at": match.dispatched_at,
                            }
                        )

                coa_rows = _versions(self.config.lab_results, "coa_id", "coa_version", row.coa_id)
                cited_current = bool(coa_rows) and coa_rows[-1].coa_version == row.coa_version

                if is_current and row.status in ("FINAL", "CORRECTED"):
                    effective_local = _parse_instant(
                        row.effective_at, "effective_at"
                    ).astimezone(EASTERN)
                    eligible_moment = effective_local + timedelta(days=21)
                    hearing_at = _iso_z(eligible_moment)
                    hearing = now > eligible_moment.astimezone(timezone.utc)
                else:
                    hearing_at = None
                    hearing = False

                item = _wire_recall(row)
                item["is_current"] = is_current
                item["dispatched_to"] = dispatched
                item["cited_coa_is_current"] = cited_current
                item["hearing_eligible_at"] = hearing_at
                item["hearing_eligible"] = hearing
                results.append(item)
            return {"recall_notices": results}
        except _Refusal as refusal:
            return refusal.payload


TOOL_CLASS = CommonwealthCannabisControl
