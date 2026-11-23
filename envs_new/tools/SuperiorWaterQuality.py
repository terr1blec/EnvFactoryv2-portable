"""SuperiorWaterQuality — municipal industrial-pretreatment compliance desk (NSL-2026)."""

import calendar
import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

try:  # America/Chicago via tzdata when available.
    from zoneinfo import ZoneInfo

    _CHICAGO_TZ = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover - the whole 2026 season is CDT (UTC-5)
    _CHICAGO_TZ = None

_CDT_OFFSET = timedelta(hours=-5)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

FindingCode = Literal[
    "OIL_GREASE_EXCEEDANCE",
    "BOD5_EXCEEDANCE",
    "TSS_EXCEEDANCE",
    "PH_EXCEEDANCE",
]
DeterminationOutcome = Literal["COMPLIANT", "NONCOMPLIANT", "CONDITIONAL"]

_FINDING_CODES = (
    "OIL_GREASE_EXCEEDANCE",
    "BOD5_EXCEEDANCE",
    "TSS_EXCEEDANCE",
    "PH_EXCEEDANCE",
)

REPORT_WIRE_KEYS = (
    "report_id",
    "version",
    "supersedes_version",
    "account_id",
    "facility_name",
    "reporting_period_start",
    "reporting_period_end",
    "sampled_at",
    "flow_mgd",
    "ph",
    "bod5_mg_l",
    "tss_mg_l",
    "oil_grease_mg_l",
    "status",
    "submitted_at",
)
REPORT_LOCAL_KEYS = ("received_at", "is_current", "superseded_by_version")

REVIEW_KEYS = (
    "review_id",
    "report_id",
    "report_version",
    "reviewed_at",
    "reviewer",
    "sample_accepted",
    "period_complete",
    "exceedance_codes",
    "flow_above_reference",
    "notes",
    "voided",
)

DETERMINATION_WIRE_KEYS = (
    "determination_id",
    "version",
    "supersedes_version",
    "report_id",
    "report_version",
    "account_id",
    "facility_name",
    "determination",
    "finding_codes",
    "corrective_action_due_date",
    "status",
    "issued_at",
)
DETERMINATION_LOCAL_KEYS = ("exported_at", "is_current", "review_id", "local_reason")

REVIEWER = "Industrial Pretreatment Compliance Officer"


# --------------------------------------------------------------------------- #
# Refusals and low-level validation helpers
# --------------------------------------------------------------------------- #
class _Refusal(Exception):
    """Native error envelope for a refused (not accepted) request."""

    def __init__(self, code: str, message: str, field: str):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def as_response(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _as_dict(record) -> dict:
    if isinstance(record, BaseModel):
        return record.model_dump()
    return dict(record)


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _require_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_field_type",
            f"{field} must be a JSON string; received {type(value).__name__}.",
            field,
        )
    if not value:
        raise _Refusal("invalid_field", f"{field} must be a non-empty string.", field)
    return value


def _require_int(value, field: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "invalid_field_type",
            f"{field} must be a JSON integer; received {type(value).__name__}.",
            field,
        )
    if value < minimum:
        raise _Refusal(
            "value_out_of_range",
            f"{field} must be an integer of at least {minimum}; received {value}.",
            field,
        )
    return value


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("invalid_field_type", f"{field} must be true or false.", field)
    return value


def _require_number(value, field: str, minimum: float, maximum: float, unit: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "invalid_field_type",
            f"{field} must be a JSON number in {unit} between {minimum} and {maximum}; "
            f"received {type(value).__name__}.",
            field,
        )
    if isinstance(value, float) and not math.isfinite(value):
        raise _Refusal(
            "invalid_number",
            f"{field} must be a finite number in {unit} between {minimum} and {maximum}; "
            f"received {value!r}.",
            field,
        )
    number = _dec(value)
    if number < _dec(minimum) or number > _dec(maximum):
        raise _Refusal(
            "value_out_of_range",
            f"{field} must be between {minimum} and {maximum} {unit}; received {value}.",
            field,
        )
    return float(number)


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_field_type",
            f"{field} must be a YYYY-MM-DD calendar date string; received {type(value).__name__}.",
            field,
        )
    if not _DATE_RE.match(value):
        raise _Refusal(
            "invalid_date",
            f"{field} must be a calendar date in YYYY-MM-DD format (for example 2026-06-30); "
            f"received {value!r}.",
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal(
            "invalid_date",
            f"{field} is not a real calendar date; received {value!r}.",
            field,
        )


def _parse_timestamp(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_field_type",
            f"{field} must be an ISO 8601 UTC timestamp string; received {type(value).__name__}.",
            field,
        )
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 timestamp such as 2026-06-15T13:00:00Z; received {value!r}.",
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must carry an explicit UTC offset (for example a trailing Z); received {value!r}.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _ts(value) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _chicago_local(moment: datetime) -> datetime:
    if _CHICAGO_TZ is not None:
        return moment.astimezone(_CHICAGO_TZ).replace(tzinfo=None)
    return (moment + _CDT_OFFSET).replace(tzinfo=None)


def _local_midnight_utc(day: date) -> datetime:
    naive = datetime(day.year, day.month, day.day)
    if _CHICAGO_TZ is not None:
        return naive.replace(tzinfo=_CHICAGO_TZ).astimezone(timezone.utc)
    return (naive - _CDT_OFFSET).replace(tzinfo=timezone.utc)


def _limits_from(account) -> dict:
    rec = _as_dict(account)
    return {
        "ph_min": rec["ph_min"],
        "ph_max": rec["ph_max"],
        "bod5_limit_mg_l": rec["bod5_limit_mg_l"],
        "tss_limit_mg_l": rec["tss_limit_mg_l"],
        "oil_grease_limit_mg_l": rec["oil_grease_limit_mg_l"],
        "flow_reference_mgd": rec["flow_reference_mgd"],
        "finding_code_order": list(rec["finding_code_order"]),
    }


def _values_from(record) -> tuple:
    rec = _as_dict(record)
    return (
        rec["flow_mgd"],
        rec["ph"],
        rec["bod5_mg_l"],
        rec["tss_mg_l"],
        rec["oil_grease_mg_l"],
    )


def _findings(values: tuple, limits: dict) -> List[str]:
    flow, ph, bod5, tss, oil_grease = values
    hits: List[str] = []
    if _dec(oil_grease) > _dec(limits["oil_grease_limit_mg_l"]):
        hits.append("OIL_GREASE_EXCEEDANCE")
    if _dec(bod5) > _dec(limits["bod5_limit_mg_l"]):
        hits.append("BOD5_EXCEEDANCE")
    if _dec(tss) > _dec(limits["tss_limit_mg_l"]):
        hits.append("TSS_EXCEEDANCE")
    ph_value = _dec(ph)
    if ph_value < _dec(limits["ph_min"]) or ph_value > _dec(limits["ph_max"]):
        hits.append("PH_EXCEEDANCE")
    order = limits["finding_code_order"]
    ordered = [code for code in order if code in hits]
    ordered.extend(code for code in hits if code not in order)
    return ordered


def _flow_above_reference(record, limits: dict) -> bool:
    rec = _as_dict(record)
    return _dec(rec["flow_mgd"]) > _dec(limits["flow_reference_mgd"])


def _free_key(collection: dict, base: str) -> str:
    key = base
    suffix = 1
    while key in collection:
        suffix += 1
        key = f"{base}~{suffix}"
    return key


def _without(record: dict, skip) -> dict:
    return {key: value for key, value in record.items() if key not in skip}


def _same_values(left: dict, right: dict) -> bool:
    for key, value in right.items():
        other = left.get(key)
        if isinstance(value, float) or isinstance(other, float):
            if _dec(other) != _dec(value):
                return False
        elif other != value:
            return False
    return True


def _report_view(record) -> dict:
    rec = _as_dict(record)
    view = {key: rec[key] for key in REPORT_WIRE_KEYS}
    for key in REPORT_LOCAL_KEYS:
        view[key] = rec[key]
    return view


def _review_view(record) -> dict:
    rec = _as_dict(record)
    return {key: rec[key] for key in REVIEW_KEYS}


def _determination_view(record) -> dict:
    rec = _as_dict(record)
    view = {key: rec[key] for key in DETERMINATION_WIRE_KEYS}
    for key in DETERMINATION_LOCAL_KEYS:
        view[key] = rec[key]
    return view


# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #
class PretreatmentAccount(BaseModel):
    """Authority reference record for the industrial user, its limits and the programme calendar."""

    account_id: str = Field(
        default="", description="Fixed pretreatment account identifier ACCT-PRET-0142."
    )
    facility_name: str = Field(
        default="", description="Fixed facility name Northshore Textile Services."
    )
    facility_type: str = Field(default="", description="Facility type; Commercial laundry here.")
    permit_number: str = Field(default="", description="Local permit identifier IPP-2026-0142.")
    discharge_point_id: str = Field(default="", description="Local sampling point OUT-001.")
    reporting_frequency: Literal["MONTHLY"] = Field(
        default="MONTHLY", description="Permit reporting frequency; MONTHLY for this account."
    )
    significant_industrial_user: bool = Field(
        default=True, description="True when the account is designated a significant industrial user."
    )
    status: Literal["ACTIVE"] = Field(default="ACTIVE", description="Account status.")
    ph_min: float = Field(default=5.0, description="Inclusive pH lower limit in standard units.")
    ph_max: float = Field(default=10.0, description="Inclusive pH upper limit in standard units.")
    bod5_limit_mg_l: float = Field(
        default=250.0, ge=0.0, description="Maximum monthly average BOD5 in mg/L."
    )
    tss_limit_mg_l: float = Field(
        default=200.0, ge=0.0, description="Maximum monthly average TSS in mg/L."
    )
    oil_grease_limit_mg_l: float = Field(
        default=10.0, ge=0.0, description="Maximum monthly average oil and grease in mg/L."
    )
    flow_reference_mgd: float = Field(
        default=0.05,
        ge=0.0,
        description="Flow reference in MGD; the wire carries no flow finding code.",
    )
    finding_code_order: List[FindingCode] = Field(
        default_factory=lambda: list(_FINDING_CODES),
        description="Canonical order of finding codes.",
    )
    programme_id: str = Field(default="NSL-2026", description="Programme label; not a wire key.")
    time_zone: str = Field(
        default="America/Chicago",
        description="IANA time zone used for reporting periods, local dates and due dates.",
    )
    season_start: str = Field(default="2026-06-01", description="Earliest reporting period start date.")
    season_end: str = Field(default="2026-09-30", description="Latest reporting period end date.")


class PretreatmentReport(BaseModel):
    """One immutable version of a monitoring report received from NorthshoreLinen."""

    report_id: str = Field(
        default="", description="Producer-owned report business ID, such as PRET-NSL-2026-06."
    )
    version: int = Field(default=1, ge=1, description="Report version; currentness is the highest version.")
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Prior version replaced by this one; null on a first version.",
    )
    account_id: str = Field(default="", description="Must be ACCT-PRET-0142.")
    facility_name: str = Field(default="", description="Must be Northshore Textile Services.")
    reporting_period_start: str = Field(
        default="", description="YYYY-MM-DD America/Chicago start of the calendar-month period."
    )
    reporting_period_end: str = Field(
        default="", description="YYYY-MM-DD America/Chicago end of the calendar-month period."
    )
    sampled_at: str = Field(default="", description="ISO 8601 UTC sample timestamp.")
    flow_mgd: float = Field(
        default=0.0, ge=0.0, description="Reported average daily flow in decimal MGD."
    )
    ph: float = Field(default=0.0, ge=0.0, le=14.0, description="Decimal standard units, 0 through 14.")
    bod5_mg_l: float = Field(default=0.0, ge=0.0, description="Decimal BOD5 in mg/L.")
    tss_mg_l: float = Field(default=0.0, ge=0.0, description="Decimal TSS in mg/L.")
    oil_grease_mg_l: float = Field(default=0.0, ge=0.0, description="Decimal oil and grease in mg/L.")
    status: Literal["SUBMITTED"] = Field(
        default="SUBMITTED", description="SUBMITTED; the only report wire status."
    )
    submitted_at: str = Field(default="", description="ISO 8601 UTC submission timestamp.")
    received_at: str = Field(default="", description="Local receipt timestamp; not a wire key.")
    is_current: bool = Field(
        default=True, description="Local currentness flag; true only for the highest version."
    )
    superseded_by_version: Optional[int] = Field(
        default=None, description="Local link to the replacing version; null while current."
    )


class SampleReview(BaseModel):
    """Local desk-review evidence for one exact report version."""

    review_id: str = Field(default="", description="Authority-local review ID, such as REV-SWQ-0001.")
    report_id: str = Field(default="", description="Reviewed report business ID.")
    report_version: int = Field(default=1, ge=1, description="Exact reviewed report version.")
    reviewed_at: str = Field(default="", description="ISO 8601 UTC review timestamp set to current_time.")
    reviewer: str = Field(default="", description="Signed-in officer identity for the authority desk.")
    sample_accepted: bool = Field(
        default=False, description="Whether the reported sample is usable as compliance evidence."
    )
    period_complete: bool = Field(
        default=False, description="Whether the report covers the full reported period."
    )
    exceedance_codes: List[FindingCode] = Field(
        default_factory=list,
        description="Limit exceedances calculated from the report values in canonical order.",
    )
    flow_above_reference: bool = Field(
        default=False, description="True when flow_mgd is strictly above the 0.050 MGD reference."
    )
    notes: Optional[str] = Field(
        default=None, description="Optional method, QA/QC, flow or review text; null when omitted."
    )
    voided: bool = Field(
        default=False, description="True after void_sample_review; a voided review cannot support a determination."
    )


class ComplianceDetermination(BaseModel):
    """One immutable version of an authority decision exported to NorthshoreLinen."""

    determination_id: str = Field(
        default="", description="Authority-owned chain ID, such as DET-SWQ-2026-0042."
    )
    version: int = Field(
        default=1, ge=1, description="Version; currentness is the highest version for the chain."
    )
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior version replaced by this one; null on a first version."
    )
    report_id: str = Field(default="", description="Cited report business ID.")
    report_version: int = Field(default=1, ge=1, description="Exact cited report version evaluated.")
    account_id: str = Field(default="", description="Derived from the cited report; ACCT-PRET-0142.")
    facility_name: str = Field(
        default="", description="Derived from the cited report; Northshore Textile Services."
    )
    determination: DeterminationOutcome = Field(
        default="CONDITIONAL", description="COMPLIANT, NONCOMPLIANT or CONDITIONAL."
    )
    finding_codes: List[FindingCode] = Field(
        default_factory=list, description="Empty when there is no finding; canonical supported codes otherwise."
    )
    corrective_action_due_date: Optional[str] = Field(
        default=None,
        description="YYYY-MM-DD due date for NONCOMPLIANT or CONDITIONAL; null for COMPLIANT and WITHDRAWN.",
    )
    status: Literal["ISSUED", "WITHDRAWN"] = Field(
        default="ISSUED", description="ISSUED or WITHDRAWN."
    )
    issued_at: str = Field(default="", description="ISO 8601 UTC decision timestamp.")
    exported_at: str = Field(default="", description="Local export timestamp; not a wire key.")
    is_current: bool = Field(
        default=True, description="Local currentness flag; true only for the highest version."
    )
    review_id: str = Field(default="", description="Local audit link to the review used as evidence.")
    local_reason: Optional[str] = Field(
        default=None, description="Local correction, withdrawal or reissue reason; not a wire key."
    )


class MainModel(BaseModel):
    """Complete persisted state of the SuperiorWaterQuality compliance desk."""

    current_time: str = Field(
        default="2026-06-15T13:00:00+00:00",
        description="Current wire time in ISO 8601 UTC; the runtime advances it.",
    )
    accounts: Dict[str, PretreatmentAccount] = Field(
        default_factory=dict, description="Reference pretreatment accounts keyed by account_id."
    )
    reports: Dict[str, PretreatmentReport] = Field(
        default_factory=dict, description="Received report versions keyed by report chain and version."
    )
    reviews: Dict[str, SampleReview] = Field(
        default_factory=dict, description="Local sample reviews keyed by review_id."
    )
    determinations: Dict[str, ComplianceDetermination] = Field(
        default_factory=dict, description="Determination versions keyed by chain and version."
    )
    review_seq: int = Field(
        default=0, ge=0, description="Last issued local review sequence number."
    )


DATABASE_SCHEMA = [
    PretreatmentAccount,
    PretreatmentReport,
    SampleReview,
    ComplianceDetermination,
    MainModel,
]


REFERENCE_ACCOUNT = PretreatmentAccount(
    account_id="ACCT-PRET-0142",
    facility_name="Northshore Textile Services",
    facility_type="Commercial laundry",
    permit_number="IPP-2026-0142",
    discharge_point_id="OUT-001",
    reporting_frequency="MONTHLY",
    significant_industrial_user=True,
    status="ACTIVE",
    ph_min=5.0,
    ph_max=10.0,
    bod5_limit_mg_l=250.0,
    tss_limit_mg_l=200.0,
    oil_grease_limit_mg_l=10.0,
    flow_reference_mgd=0.05,
    finding_code_order=list(_FINDING_CODES),
    programme_id="NSL-2026",
    time_zone="America/Chicago",
    season_start="2026-06-01",
    season_end="2026-09-30",
)


AUTHORING_POLICY = {
    "seed": ["/reports", "/reviews", "/determinations"],
    "advance": [],
    "protected": ["/accounts", "/current_time", "/review_seq"],
    "collections": {},
}


# --------------------------------------------------------------------------- #
# Authoring invariants (host hook; pure)
# --------------------------------------------------------------------------- #
_MUTABLE_LOCAL = {
    "reports": ("is_current", "superseded_by_version"),
    "reviews": ("voided",),
    "determinations": ("is_current",),
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for authored state without mutating either input."""
    previous = before or {}
    current = after or {}

    for name, mutable in _MUTABLE_LOCAL.items():
        old_rows = previous.get(name) or {}
        new_rows = current.get(name) or {}
        for key, record in old_rows.items():
            if key not in new_rows:
                raise ValueError(
                    f"{name}[{key}] was deleted; received and exported records are immutable, "
                    f"add a new version instead."
                )
            if _without(new_rows[key], mutable) != _without(record, mutable):
                changed = sorted(
                    field
                    for field in record
                    if field not in mutable and new_rows[key].get(field) != record.get(field)
                )
                raise ValueError(
                    f"{name}[{key}] field {changed[0] if changed else 'values'} was rewritten; "
                    f"records are immutable, add a new version instead."
                )

    accounts = current.get("accounts") or {}
    account = accounts.get("ACCT-PRET-0142")
    if account is None:
        raise ValueError(
            "accounts must contain reference account ACCT-PRET-0142 with the local limits and "
            "programme calendar used to validate imports and calculate findings."
        )
    limits = _limits_from(account)

    reports = current.get("reports") or {}
    determinations = current.get("determinations") or {}
    by_id_version: Dict[tuple, dict] = {}
    chains: Dict[str, List[tuple]] = {}
    for key, record in reports.items():
        report_id = record.get("report_id")
        version = record.get("version")
        if (report_id, version) in by_id_version:
            raise ValueError(f"reports[{key}] duplicates report {report_id} version {version}.")
        by_id_version[(report_id, version)] = record
        chains.setdefault(report_id, []).append((key, record))
        if record.get("account_id") != account.get("account_id"):
            raise ValueError(
                f"reports[{key}].account_id must be {account.get('account_id')}; "
                f"received {record.get('account_id')!r}."
            )
        if record.get("facility_name") != account.get("facility_name"):
            raise ValueError(
                f"reports[{key}].facility_name must be {account.get('facility_name')!r}; "
                f"received {record.get('facility_name')!r}."
            )

    old_reports = previous.get("reports") or {}
    for key, record in reports.items():
        if key in old_reports:
            continue
        if record.get("version", 1) > 1 and any(
            item.get("report_id") == record.get("report_id") for item in determinations.values()
        ):
            raise ValueError(
                f"reports[{key}] adds version {record.get('version')} to report "
                f"{record.get('report_id')} after determination versions exist; report corrections "
                f"are accepted only before any determination version (withdrawal does not reopen the window)."
            )

    for report_id, rows in chains.items():
        rows.sort(key=lambda item: item[1].get("version") or 0)
        versions = [record.get("version") for _, record in rows]
        if versions != list(range(1, len(rows) + 1)):
            raise ValueError(
                f"report {report_id} versions must be consecutive from 1; found {versions}."
            )
        period = (rows[0][1].get("reporting_period_start"), rows[0][1].get("reporting_period_end"))
        previous_submitted = None
        for index, (key, record) in enumerate(rows):
            expected_supersedes = None if index == 0 else index
            if record.get("supersedes_version") != expected_supersedes:
                raise ValueError(
                    f"reports[{key}].supersedes_version must be {expected_supersedes} for version "
                    f"{record.get('version')} of report {report_id}; received "
                    f"{record.get('supersedes_version')!r}."
                )
            if (record.get("reporting_period_start"), record.get("reporting_period_end")) != period:
                raise ValueError(
                    f"reports[{key}] reporting period must match the chain period {period}; "
                    f"received ({record.get('reporting_period_start')}, {record.get('reporting_period_end')})."
                )
            is_last = index == len(rows) - 1
            if is_last:
                if not record.get("is_current") or record.get("superseded_by_version") is not None:
                    raise ValueError(
                        f"reports[{key}] is the highest version of report {report_id}, so is_current "
                        f"must be true and superseded_by_version null."
                    )
            else:
                if record.get("is_current") or record.get("superseded_by_version") != index + 2:
                    raise ValueError(
                        f"reports[{key}] version {record.get('version')} was superseded by version "
                        f"{index + 2}: is_current must be false and superseded_by_version {index + 2}."
                    )
            submitted = _ts(record.get("submitted_at"))
            if submitted is None:
                raise ValueError(
                    f"reports[{key}].submitted_at must be an ISO 8601 timestamp; received "
                    f"{record.get('submitted_at')!r}."
                )
            if previous_submitted is not None and submitted <= previous_submitted:
                raise ValueError(
                    f"reports[{key}].submitted_at must be later than the prior version submitted_at "
                    f"{rows[index - 1][1].get('submitted_at')}; received {record.get('submitted_at')}."
                )
            previous_submitted = submitted

    reviews = current.get("reviews") or {}
    reviews_by_id: Dict[str, dict] = {}
    for key, record in reviews.items():
        review_id = record.get("review_id")
        if not review_id:
            raise ValueError(f"reviews[{key}].review_id is required.")
        reviews_by_id[review_id] = record
        target = by_id_version.get((record.get("report_id"), record.get("report_version")))
        if target is None:
            raise ValueError(
                f"reviews[{key}] cites report {record.get('report_id')} version "
                f"{record.get('report_version')}, which does not exist; review an imported report version."
            )
        expected_codes = _findings(_values_from(target), limits)
        if list(record.get("exceedance_codes") or []) != expected_codes:
            raise ValueError(
                f"reviews[{key}].exceedance_codes must be {expected_codes} calculated from the report "
                f"values and account limits; received {record.get('exceedance_codes')}."
            )
        expected_flow = _flow_above_reference(target, limits)
        if bool(record.get("flow_above_reference")) != expected_flow:
            raise ValueError(
                f"reviews[{key}].flow_above_reference must be {expected_flow} for flow_mgd "
                f"{target.get('flow_mgd')} against the {limits['flow_reference_mgd']} MGD reference."
            )

    determination_chains: Dict[str, List[tuple]] = {}
    for key, record in determinations.items():
        report = by_id_version.get((record.get("report_id"), record.get("report_version")))
        if report is None:
            raise ValueError(
                f"determinations[{key}] cites report {record.get('report_id')} version "
                f"{record.get('report_version')}, which does not exist; cite the current imported report version."
            )
        report_chain = chains.get(record.get("report_id")) or []
        if report_chain and record.get("report_version") != report_chain[-1][1].get("version"):
            raise ValueError(
                f"determinations[{key}] cites report {record.get('report_id')} version "
                f"{record.get('report_version')}, but the current version is "
                f"{report_chain[-1][1].get('version')}; cite the current report version."
            )
        if (
            record.get("account_id") != report.get("account_id")
            or record.get("facility_name") != report.get("facility_name")
        ):
            raise ValueError(
                f"determinations[{key}] account_id and facility_name must be "
                f"{report.get('account_id')} and {report.get('facility_name')!r} from the cited report."
            )
        if record.get("review_id") not in reviews_by_id:
            raise ValueError(
                f"determinations[{key}].review_id must name an existing sample review; received "
                f"{record.get('review_id')!r}."
            )
        codes = list(record.get("finding_codes") or [])
        outcome = record.get("determination")
        due = record.get("corrective_action_due_date")
        if outcome in ("COMPLIANT", "CONDITIONAL") and codes:
            raise ValueError(
                f"determinations[{key}].finding_codes must be empty for a {outcome} determination; "
                f"received {codes}."
            )
        if outcome == "NONCOMPLIANT":
            if not codes:
                raise ValueError(
                    f"determinations[{key}].finding_codes must list at least one supported exceedance "
                    f"for a NONCOMPLIANT determination."
                )
            supported = _findings(_values_from(report), limits)
            unsupported = [code for code in codes if code not in supported]
            if unsupported:
                raise ValueError(
                    f"determinations[{key}].finding_codes contains {unsupported}, not supported by the "
                    f"cited report values (supported: {supported})."
                )
        if record.get("status") == "ISSUED":
            if outcome in ("NONCOMPLIANT", "CONDITIONAL") and due is None:
                raise ValueError(
                    f"determinations[{key}].corrective_action_due_date is required for an ISSUED "
                    f"{outcome} determination."
                )
            if outcome == "COMPLIANT" and due is not None:
                raise ValueError(
                    f"determinations[{key}].corrective_action_due_date must be null for a COMPLIANT "
                    f"determination; received {due!r}."
                )
        else:
            if due is not None:
                raise ValueError(
                    f"determinations[{key}].corrective_action_due_date must be null for a WITHDRAWN "
                    f"version; received {due!r}."
                )
        issued = _ts(record.get("issued_at"))
        if issued is None:
            raise ValueError(
                f"determinations[{key}].issued_at must be an ISO 8601 timestamp; received "
                f"{record.get('issued_at')!r}."
            )
        if due is not None and due <= _chicago_local(issued).date().isoformat():
            raise ValueError(
                f"determinations[{key}].corrective_action_due_date must be later than the "
                f"America/Chicago date of issued_at ({_chicago_local(issued).date().isoformat()}); "
                f"received {due}."
            )
        determination_chains.setdefault(record.get("determination_id"), []).append((key, record))

    operative: Dict[str, str] = {}
    for determination_id, rows in determination_chains.items():
        rows.sort(key=lambda item: item[1].get("version") or 0)
        versions = [record.get("version") for _, record in rows]
        if versions != list(range(1, len(rows) + 1)):
            raise ValueError(
                f"determination {determination_id} versions must be consecutive from 1; found {versions}."
            )
        previous_issued = None
        for index, (key, record) in enumerate(rows):
            expected_supersedes = None if index == 0 else index
            if record.get("supersedes_version") != expected_supersedes:
                raise ValueError(
                    f"determinations[{key}].supersedes_version must be {expected_supersedes} for "
                    f"version {record.get('version')} of {determination_id}; received "
                    f"{record.get('supersedes_version')!r}."
                )
            issued = _ts(record.get("issued_at"))
            if issued is not None:
                if previous_issued is not None and issued <= previous_issued:
                    raise ValueError(
                        f"determinations[{key}].issued_at must be later than the prior version "
                        f"issued_at {rows[index - 1][1].get('issued_at')}; received "
                        f"{record.get('issued_at')}."
                    )
                previous_issued = issued
            is_last = index == len(rows) - 1
            if bool(record.get("is_current")) != is_last:
                raise ValueError(
                    f"determinations[{key}] is_current must be {is_last} for version "
                    f"{record.get('version')} of {determination_id}."
                )
        last = rows[-1][1]
        if last.get("status") == "ISSUED":
            cited = last.get("report_id")
            if cited in operative:
                raise ValueError(
                    f"report {cited} has two operative ISSUED determination chains "
                    f"({operative[cited]} and {determination_id}); withdraw one first."
                )
            operative[cited] = determination_id


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
class SuperiorWaterQuality:
    """Municipal industrial-pretreatment compliance desk for account ACCT-PRET-0142."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        if REFERENCE_ACCOUNT.account_id not in self.config.accounts:
            self.config.accounts[REFERENCE_ACCOUNT.account_id] = REFERENCE_ACCOUNT.model_copy(
                deep=True
            )

    # ---------------------------- helpers ---------------------------- #
    def _account(self) -> PretreatmentAccount:
        account = self.config.accounts.get("ACCT-PRET-0142")
        if account is None:
            raise _Refusal(
                "account_not_found",
                "Reference account ACCT-PRET-0142 is not configured, so reports and findings "
                "cannot be validated.",
                "account_id",
            )
        return account

    def _report_chain(self, report_id: str) -> List[PretreatmentReport]:
        rows = [rec for rec in self.config.reports.values() if rec.report_id == report_id]
        rows.sort(key=lambda rec: rec.version)
        return rows

    def _determination_chain(self, determination_id: str) -> List[ComplianceDetermination]:
        rows = [
            rec
            for rec in self.config.determinations.values()
            if rec.determination_id == determination_id
        ]
        rows.sort(key=lambda rec: rec.version)
        return rows

    def _install(self, data: dict) -> None:
        try:
            candidate = MainModel(**data)
        except ValidationError as exc:
            first = exc.errors()[0]
            raise _Refusal(
                "invalid_state",
                f"The change would produce an invalid compliance record: {first.get('msg', 'invalid value')}.",
                "state",
            )
        try:
            validate_authoring(self.config.model_dump(), candidate.model_dump(), "tool")
        except ValueError as exc:
            raise _Refusal("invalid_state", str(exc), "state")
        self.config = candidate

    # ---------------------------- tools ---------------------------- #
    @tool
    def import_pretreatment_report(
        self,
        report_id: str,
        version: int,
        supersedes_version: Optional[int],
        account_id: str,
        facility_name: str,
        reporting_period_start: str,
        reporting_period_end: str,
        sampled_at: str,
        flow_mgd: float,
        ph: float,
        bod5_mg_l: float,
        tss_mg_l: float,
        oil_grease_mg_l: float,
        status: Literal["SUBMITTED"],
        submitted_at: str,
    ) -> dict:
        """Import one versioned pretreatment monitoring report wire from NorthshoreLinen.

        Args:
            report_id: Producer-owned report business ID from the handoff, such as PRET-NSL-2026-06.
            version: Report version; a first version is 1 and later versions increment by exactly one.
            supersedes_version: Prior version replaced by this one; null on a first version.
            account_id: Must be ACCT-PRET-0142.
            facility_name: Must be Northshore Textile Services.
            reporting_period_start: America/Chicago YYYY-MM-DD first date of one calendar-month period in the 2026 season.
            reporting_period_end: America/Chicago YYYY-MM-DD last date of that same calendar month.
            sampled_at: ISO 8601 UTC sample timestamp inside the reporting period and not after submitted_at.
            flow_mgd: Average daily flow in decimal MGD, 0 to 1000.
            ph: Decimal standard units, 0 through 14 inclusive.
            bod5_mg_l: BOD5 in mg/L, 0 to 100000.
            tss_mg_l: TSS in mg/L, 0 to 100000.
            oil_grease_mg_l: Oil and grease in mg/L, 0 to 100000.
            status: SUBMITTED; the only report wire status.
            submitted_at: ISO 8601 UTC submission timestamp, not before the local period start and not after current_time.

        Returns:
            The stored report version: the 15 wire keys plus received_at, is_current and superseded_by_version, or an {"error": {...}} envelope with no write.
        """
        try:
            return self._import_report(
                report_id,
                version,
                supersedes_version,
                account_id,
                facility_name,
                reporting_period_start,
                reporting_period_end,
                sampled_at,
                flow_mgd,
                ph,
                bod5_mg_l,
                tss_mg_l,
                oil_grease_mg_l,
                status,
                submitted_at,
            )
        except _Refusal as exc:
            return exc.as_response()

    def _import_report(
        self,
        report_id,
        version,
        supersedes_version,
        account_id,
        facility_name,
        reporting_period_start,
        reporting_period_end,
        sampled_at,
        flow_mgd,
        ph,
        bod5_mg_l,
        tss_mg_l,
        oil_grease_mg_l,
        status,
        submitted_at,
    ) -> dict:
        account = self._account()
        rid = _require_text(report_id, "report_id")
        ver = _require_int(version, "version", 1)
        sup = (
            None
            if supersedes_version is None
            else _require_int(supersedes_version, "supersedes_version", 1)
        )
        acct_id = _require_text(account_id, "account_id")
        fac = _require_text(facility_name, "facility_name")
        if acct_id != account.account_id:
            raise _Refusal(
                "unknown_account",
                f"account_id must be {account.account_id} for this desk; received {acct_id!r}.",
                "account_id",
            )
        if fac != account.facility_name:
            raise _Refusal(
                "facility_mismatch",
                f"facility_name must be {account.facility_name!r} for {account.account_id}; "
                f"received {fac!r}.",
                "facility_name",
            )
        if status != "SUBMITTED":
            raise _Refusal(
                "invalid_status",
                f"status must be SUBMITTED for a received report; received {status!r}.",
                "status",
            )
        p_start = _parse_date(reporting_period_start, "reporting_period_start")
        p_end = _parse_date(reporting_period_end, "reporting_period_end")
        season_start = _parse_date(account.season_start, "season_start")
        season_end = _parse_date(account.season_end, "season_end")
        month_end = date(p_start.year, p_start.month, calendar.monthrange(p_start.year, p_start.month)[1])
        if p_start.day != 1 or p_end != month_end:
            raise _Refusal(
                "invalid_reporting_period",
                f"reporting_period_start and reporting_period_end must be the first and last dates "
                f"of one calendar month, for example 2026-06-01 and 2026-06-30; received "
                f"{reporting_period_start!r} and {reporting_period_end!r}.",
                "reporting_period_start",
            )
        if p_start < season_start or p_end > season_end:
            raise _Refusal(
                "period_out_of_season",
                f"The reporting period must fall inside the NSL-2026 season "
                f"{season_start.isoformat()} through {season_end.isoformat()}; received "
                f"{p_start.isoformat()} through {p_end.isoformat()}.",
                "reporting_period_start",
            )
        sampled_dt = _parse_timestamp(sampled_at, "sampled_at")
        submitted_dt = _parse_timestamp(submitted_at, "submitted_at")
        sampled_local = _chicago_local(sampled_dt).date()
        if not (p_start <= sampled_local <= p_end):
            raise _Refusal(
                "sampled_at_outside_period",
                f"sampled_at {sampled_at!r} converts to {sampled_local.isoformat()} America/Chicago, "
                f"outside the reporting period {p_start.isoformat()} through {p_end.isoformat()}.",
                "sampled_at",
            )
        if sampled_dt > submitted_dt:
            raise _Refusal(
                "sampled_after_submission",
                f"sampled_at {sampled_at!r} must not be after submitted_at {submitted_at!r}.",
                "sampled_at",
            )
        period_open = _local_midnight_utc(p_start)
        if submitted_dt < period_open:
            raise _Refusal(
                "submitted_before_period",
                f"submitted_at must not be before the America/Chicago start of the reporting period "
                f"({period_open.strftime('%Y-%m-%dT%H:%M:%SZ')}); received {submitted_at!r}.",
                "submitted_at",
            )
        now_dt = _parse_timestamp(self.config.current_time, "current_time")
        if submitted_dt > now_dt:
            raise _Refusal(
                "future_submission",
                f"submitted_at {submitted_at!r} is after current_time {self.config.current_time!r}; "
                f"a report can only be imported once it has actually been submitted.",
                "submitted_at",
            )
        flow = _require_number(flow_mgd, "flow_mgd", 0, 1000, "MGD")
        ph_value = _require_number(ph, "ph", 0, 14, "standard units")
        bod5 = _require_number(bod5_mg_l, "bod5_mg_l", 0, 100000, "mg/L")
        tss = _require_number(tss_mg_l, "tss_mg_l", 0, 100000, "mg/L")
        oil_grease = _require_number(oil_grease_mg_l, "oil_grease_mg_l", 0, 100000, "mg/L")

        for other in self.config.reports.values():
            if other.report_id == rid:
                continue
            if (
                other.account_id == acct_id
                and _parse_date(other.reporting_period_start, "reporting_period_start") == p_start
                and _parse_date(other.reporting_period_end, "reporting_period_end") == p_end
            ):
                raise _Refusal(
                    "duplicate_period_report",
                    f"Report {other.report_id} already covers {p_start.isoformat()} through "
                    f"{p_end.isoformat()} for {acct_id}; corrections must reuse that report_id with a "
                    f"new version.",
                    "report_id",
                )

        incoming = {
            "report_id": rid,
            "version": ver,
            "supersedes_version": sup,
            "account_id": acct_id,
            "facility_name": fac,
            "reporting_period_start": reporting_period_start,
            "reporting_period_end": reporting_period_end,
            "sampled_at": sampled_at,
            "flow_mgd": flow,
            "ph": ph_value,
            "bod5_mg_l": bod5,
            "tss_mg_l": tss,
            "oil_grease_mg_l": oil_grease,
            "status": status,
            "submitted_at": submitted_at,
        }

        chain = self._report_chain(rid)
        for existing in chain:
            if existing.version != ver:
                continue
            stored = {key: getattr(existing, key) for key in REPORT_WIRE_KEYS}
            if _same_values(stored, incoming):
                raise _Refusal(
                    "duplicate_version",
                    f"Report {rid} version {ver} already exists with identical values; the exact "
                    f"duplicate was not stored again.",
                    "version",
                )
            raise _Refusal(
                "conflicting_duplicate",
                f"Report {rid} version {ver} already exists with different values; a conflicting "
                f"duplicate is refused, so submit the correction as version {chain[-1].version + 1}.",
                "version",
            )

        if not chain:
            if ver != 1:
                raise _Refusal(
                    "version_gap",
                    f"A first version of report {rid} must be version 1 with supersedes_version null; "
                    f"received version {ver}.",
                    "version",
                )
            if sup is not None:
                raise _Refusal(
                    "wrong_predecessor",
                    f"A first version of report {rid} must carry supersedes_version null; received {sup}.",
                    "supersedes_version",
                )
        else:
            current = chain[-1]
            for record in self.config.determinations.values():
                if record.report_id == rid:
                    raise _Refusal(
                        "report_frozen_by_determination",
                        f"Report {rid} is frozen: determination {record.determination_id} version "
                        f"{record.version} already covers this report and period, and corrections are "
                        f"accepted only before any determination version exists (withdrawal does not "
                        f"reopen the window).",
                        "report_id",
                    )
            if ver != current.version + 1:
                raise _Refusal(
                    "version_gap",
                    f"Report {rid} is at version {current.version}; the next accepted version is "
                    f"{current.version + 1} with supersedes_version {current.version}; received version "
                    f"{ver}.",
                    "version",
                )
            if sup != current.version:
                raise _Refusal(
                    "wrong_predecessor",
                    f"Report {rid} version {ver} must carry supersedes_version {current.version}; "
                    f"received {sup}.",
                    "supersedes_version",
                )
            current_period = (
                _parse_date(current.reporting_period_start, "reporting_period_start"),
                _parse_date(current.reporting_period_end, "reporting_period_end"),
            )
            if current_period != (p_start, p_end):
                raise _Refusal(
                    "period_mismatch",
                    f"Report {rid} version {ver} must keep the reporting period "
                    f"{current_period[0].isoformat()} through {current_period[1].isoformat()}; received "
                    f"{p_start.isoformat()} through {p_end.isoformat()}.",
                    "reporting_period_start",
                )
            latest_submitted = max(
                _parse_timestamp(item.submitted_at, "submitted_at") for item in chain
            )
            if submitted_dt <= latest_submitted:
                raise _Refusal(
                    "submitted_at_not_later",
                    f"submitted_at must be later than the prior version submitted_at "
                    f"{latest_submitted.strftime('%Y-%m-%dT%H:%M:%SZ')}; received {submitted_at!r}.",
                    "submitted_at",
                )

        data = self.config.model_dump()
        for key, record in data["reports"].items():
            if record["report_id"] == rid and record["is_current"]:
                record["is_current"] = False
                record["superseded_by_version"] = ver
        record = dict(incoming)
        record["received_at"] = self.config.current_time
        record["is_current"] = True
        record["superseded_by_version"] = None
        data["reports"][_free_key(data["reports"], f"{rid}#v{ver}")] = record
        self._install(data)
        return _report_view(record)

    @tool
    def record_sample_review(
        self,
        report_id: str,
        report_version: int,
        sample_accepted: bool,
        period_complete: bool,
        notes: Optional[str] = None,
    ) -> dict:
        """Record the officer's desk review of one exact report version and calculate its exceedances.

        The exceedance codes are computed from the received values against the account limits in
        canonical order, so they cannot be chosen by the caller. reviewed_at is current_time.

        Args:
            report_id: Report business ID from import_pretreatment_report or list_pretreatment_reports.
            report_version: Exact report version to review, as returned by import or list.
            sample_accepted: Whether the reported sample is usable as compliance evidence.
            period_complete: Whether the report covers a closed reporting period; true is refused when submitted_at precedes the first instant after the America/Chicago period end.
            notes: Optional method, QA/QC, flow or review text; stored as null when omitted.

        Returns:
            The stored review with review_id, calculated exceedance_codes, flow_above_reference and voided false, or an {"error": {...}} envelope with no write.
        """
        try:
            return self._record_review(
                report_id, report_version, sample_accepted, period_complete, notes
            )
        except _Refusal as exc:
            return exc.as_response()

    def _record_review(self, report_id, report_version, sample_accepted, period_complete, notes) -> dict:
        account = self._account()
        rid = _require_text(report_id, "report_id")
        ver = _require_int(report_version, "report_version", 1)
        accepted = _require_bool(sample_accepted, "sample_accepted")
        complete = _require_bool(period_complete, "period_complete")
        note = None
        if notes is not None:
            if not isinstance(notes, str):
                raise _Refusal(
                    "invalid_field_type",
                    f"notes must be a JSON string or null; received {type(notes).__name__}.",
                    "notes",
                )
            note = notes
        report = next(
            (rec for rec in self._report_chain(rid) if rec.version == ver), None
        )
        if report is None:
            raise _Refusal(
                "report_not_found",
                f"Report {rid} version {ver} has not been received; import_pretreatment_report it "
                f"first.",
                "report_id",
            )
        for record in self.config.determinations.values():
            if (
                record.is_current
                and record.status == "ISSUED"
                and record.report_id == rid
                and record.report_version == ver
            ):
                raise _Refusal(
                    "review_blocked_by_current_determination",
                    f"Report {rid} version {ver} is subject to current ISSUED determination "
                    f"{record.determination_id} version {record.version}; withdraw or correct it before "
                    f"recording another review.",
                    "report_version",
                )
        if complete:
            period_end = _parse_date(report.reporting_period_end, "reporting_period_end")
            first_after = _local_midnight_utc(period_end + timedelta(days=1))
            submitted_dt = _parse_timestamp(report.submitted_at, "submitted_at")
            if submitted_dt < first_after:
                raise _Refusal(
                    "period_incomplete",
                    f"period_complete can be true only when submitted_at is at or after the first "
                    f"instant after the America/Chicago period end "
                    f"({first_after.strftime('%Y-%m-%dT%H:%M:%SZ')}); report {rid} version {ver} was "
                    f"submitted {report.submitted_at}, so record period_complete false.",
                    "period_complete",
                )
        limits = _limits_from(account)
        codes = _findings(_values_from(report), limits)
        flow_flag = _flow_above_reference(report, limits)

        data = self.config.model_dump()
        seq = int(data.get("review_seq") or 0)
        taken = {item["review_id"] for item in data["reviews"].values()}
        seq += 1
        while f"REV-SWQ-{seq:04d}" in taken:
            seq += 1
        review_id = f"REV-SWQ-{seq:04d}"
        record = {
            "review_id": review_id,
            "report_id": rid,
            "report_version": ver,
            "reviewed_at": self.config.current_time,
            "reviewer": REVIEWER,
            "sample_accepted": accepted,
            "period_complete": complete,
            "exceedance_codes": codes,
            "flow_above_reference": flow_flag,
            "notes": note,
            "voided": False,
        }
        data["review_seq"] = seq
        data["reviews"][_free_key(data["reviews"], review_id)] = record
        self._install(data)
        return _review_view(record)

    @tool
    def void_sample_review(self, review_id: str) -> dict:
        """Void a local sample review so it can no longer support a determination.

        The voided review stays readable for audit. A review cited by a current ISSUED
        determination cannot be voided until that determination is corrected or withdrawn;
        voiding an already voided review returns it unchanged.

        Args:
            review_id: Review business ID returned by record_sample_review or listed by list_sample_reviews.

        Returns:
            The review with voided true (or unchanged when already voided), or an {"error": {...}} envelope with no write.
        """
        try:
            rid = _require_text(review_id, "review_id")
            target_key = None
            target = None
            for key, review in self.config.reviews.items():
                if review.review_id == rid:
                    target_key, target = key, review
                    break
            if target is None:
                raise _Refusal(
                    "review_not_found",
                    f"Review {rid!r} was not found; use a review_id from record_sample_review or "
                    f"list_sample_reviews.",
                    "review_id",
                )
            for record in self.config.determinations.values():
                if record.is_current and record.status == "ISSUED" and record.review_id == rid:
                    raise _Refusal(
                        "review_cited_by_current_determination",
                        f"Review {rid} is cited by current ISSUED determination "
                        f"{record.determination_id} version {record.version}; correct or withdraw that "
                        f"determination first.",
                        "review_id",
                    )
            if target.voided:
                return _review_view(target)
            data = self.config.model_dump()
            data["reviews"][target_key]["voided"] = True
            self._install(data)
            return _review_view(data["reviews"][target_key])
        except _Refusal as exc:
            return exc.as_response()

    @tool
    def export_compliance_determination(
        self,
        determination_id: str,
        report_id: str,
        report_version: int,
        status: Literal["ISSUED", "WITHDRAWN"],
        determination: Optional[DeterminationOutcome] = None,
        finding_codes: Optional[List[FindingCode]] = None,
        corrective_action_due_date: Optional[str] = None,
        local_reason: Optional[str] = None,
    ) -> dict:
        """Issue, correct, withdraw or reissue a versioned compliance determination for NorthshoreLinen.

        The returned body is the handoff wire; account_id and facility_name come from the cited
        report, version and supersedes_version from the chain, and issued_at is current_time.

        Args:
            determination_id: Authority-owned chain ID; a new ID starts a chain, an existing ID corrects, withdraws or reissues it.
            report_id: Cited report business ID from import or list readback.
            report_version: Cited report version, which must be the current version of report_id.
            status: ISSUED for a first issuance, correction or reissue; WITHDRAWN for a withdrawal version.
            determination: COMPLIANT, NONCOMPLIANT or CONDITIONAL; required when status is ISSUED and must follow the cited review.
            finding_codes: Required when status is ISSUED; exactly the review's exceedance codes in canonical order, empty for COMPLIANT and CONDITIONAL.
            corrective_action_due_date: YYYY-MM-DD later than the America/Chicago date of issued_at; required for NONCOMPLIANT and CONDITIONAL, null for COMPLIANT, omitted or null for WITHDRAWN.
            local_reason: Local audit reason required for a correction, withdrawal or reissue; never part of the wire payload.

        Returns:
            The 12 wire keys written for this version (determination_id, version, supersedes_version, report_id, report_version, account_id, facility_name, determination, finding_codes, corrective_action_due_date, status, issued_at), or an {"error": {...}} envelope with no write.
        """
        try:
            return self._export_determination(
                determination_id,
                report_id,
                report_version,
                status,
                determination,
                finding_codes,
                corrective_action_due_date,
                local_reason,
            )
        except _Refusal as exc:
            return exc.as_response()

    def _export_determination(
        self,
        determination_id,
        report_id,
        report_version,
        status,
        determination,
        finding_codes,
        corrective_action_due_date,
        local_reason,
    ) -> dict:
        self._account()
        did = _require_text(determination_id, "determination_id")
        rid = _require_text(report_id, "report_id")
        ver = _require_int(report_version, "report_version", 1)
        if status not in ("ISSUED", "WITHDRAWN"):
            raise _Refusal(
                "invalid_status",
                f"status must be ISSUED or WITHDRAWN; received {status!r}.",
                "status",
            )
        if determination is not None and determination not in (
            "COMPLIANT",
            "NONCOMPLIANT",
            "CONDITIONAL",
        ):
            raise _Refusal(
                "invalid_determination",
                f"determination must be COMPLIANT, NONCOMPLIANT or CONDITIONAL when status is ISSUED; "
                f"received {determination!r}.",
                "determination",
            )
        codes: Optional[List[str]] = None
        if finding_codes is not None:
            if not isinstance(finding_codes, list) or any(
                not isinstance(item, str) for item in finding_codes
            ):
                raise _Refusal(
                    "invalid_field_type",
                    "finding_codes must be a JSON array of finding-code strings.",
                    "finding_codes",
                )
            codes = list(finding_codes)
        due = None
        if corrective_action_due_date is not None:
            due = _parse_date(corrective_action_due_date, "corrective_action_due_date")
        reason = None
        if local_reason is not None:
            if not isinstance(local_reason, str) or not local_reason:
                raise _Refusal(
                    "invalid_local_reason",
                    "local_reason must be a non-empty string when supplied.",
                    "local_reason",
                )
            reason = local_reason

        chain_reports = self._report_chain(rid)
        if not chain_reports:
            raise _Refusal(
                "report_not_found",
                f"No received report {rid!r} exists; import_pretreatment_report it before issuing a "
                f"determination.",
                "report_id",
            )
        current_report = chain_reports[-1]
        if ver != current_report.version:
            if any(rec.version == ver for rec in chain_reports):
                raise _Refusal(
                    "report_version_not_current",
                    f"Report {rid} version {ver} is superseded; the current version is "
                    f"{current_report.version}.",
                    "report_version",
                )
            raise _Refusal(
                "report_version_not_found",
                f"Report {rid} has no version {ver}; existing versions are "
                f"{[rec.version for rec in chain_reports]}.",
                "report_version",
            )

        now = self.config.current_time
        now_dt = _parse_timestamp(now, "current_time")
        chain = self._determination_chain(did)
        reissue = False
        previous: Optional[ComplianceDetermination] = None
        supersedes: Optional[int] = None
        new_version = 1

        if not chain:
            if status != "ISSUED":
                raise _Refusal(
                    "invalid_status",
                    f"A first version of determination chain {did} must be ISSUED; WITHDRAWN is only "
                    f"a version of an existing chain.",
                    "status",
                )
            for other in self.config.determinations.values():
                if other.report_id == rid and other.is_current and other.status == "ISSUED":
                    raise _Refusal(
                        "conflicting_operative_chain",
                        f"Report {rid} already has operative determination {other.determination_id} "
                        f"version {other.version}; correct or withdraw that chain instead of starting a "
                        f"new one.",
                        "report_id",
                    )
            for other in self.config.determinations.values():
                if other.report_id == rid and other.is_current:
                    other_issued = _parse_timestamp(other.issued_at, "issued_at")
                    if now_dt <= other_issued:
                        raise _Refusal(
                            "premature_issued_at",
                            f"issued_at would be {now}, which is not later than withdrawn determination "
                            f"{other.determination_id} version {other.version} issued_at "
                            f"{other.issued_at}; advance the clock before starting a recovery chain.",
                            "determination_id",
                        )
        else:
            previous = chain[-1]
            if previous.report_id != rid:
                raise _Refusal(
                    "report_identity_mismatch",
                    f"Determination {did} cites report {previous.report_id}; a correction cannot change "
                    f"report_id, so withdraw {did} and start a new chain for {rid}.",
                    "report_id",
                )
            new_version = previous.version + 1
            supersedes = previous.version
            if not reason:
                raise _Refusal(
                    "local_reason_required",
                    f"local_reason is required to correct, withdraw or reissue determination {did} "
                    f"version {previous.version}.",
                    "local_reason",
                )
            previous_issued = _parse_timestamp(previous.issued_at, "issued_at")
            if now_dt <= previous_issued:
                raise _Refusal(
                    "premature_issued_at",
                    f"issued_at would be {now}, which is not later than determination {did} version "
                    f"{previous.version} issued_at {previous.issued_at}; advance the clock first.",
                    "issued_at",
                )
            if previous.status == "WITHDRAWN" and status == "WITHDRAWN":
                raise _Refusal(
                    "already_withdrawn",
                    f"Determination {did} version {previous.version} is already WITHDRAWN; a WITHDRAWN "
                    f"current version cannot be withdrawn again.",
                    "status",
                )
            if previous.status == "ISSUED" and status == "WITHDRAWN":
                if ver != previous.report_version:
                    raise _Refusal(
                        "report_identity_mismatch",
                        f"A withdrawal must keep report_version {previous.report_version} of "
                        f"determination {did}; received {ver}.",
                        "report_version",
                    )
                if determination is not None and determination != previous.determination:
                    raise _Refusal(
                        "retained_outcome",
                        f"A withdrawal retains the prior determination {previous.determination}; "
                        f"received {determination!r}.",
                        "determination",
                    )
                if codes is not None and codes != list(previous.finding_codes):
                    raise _Refusal(
                        "retained_outcome",
                        f"A withdrawal retains the prior finding_codes "
                        f"{list(previous.finding_codes)}; received {codes}.",
                        "finding_codes",
                    )
                if due is not None:
                    raise _Refusal(
                        "invalid_due_date",
                        "A WITHDRAWN version carries corrective_action_due_date null; omit it or pass "
                        "null.",
                        "corrective_action_due_date",
                    )
            if previous.status == "WITHDRAWN" and status == "ISSUED":
                reissue = True
                for other in self.config.determinations.values():
                    if (
                        other.determination_id != did
                        and other.report_id == rid
                        and other.is_current
                        and other.status == "ISSUED"
                    ):
                        raise _Refusal(
                            "conflicting_operative_chain",
                            f"Report {rid} already has operative determination "
                            f"{other.determination_id} version {other.version}; withdraw it before "
                            f"reissuing {did}.",
                            "report_id",
                        )

        final_determination: str
        final_codes: List[str]
        final_due: Optional[str]
        review_link: str
        if status == "WITHDRAWN":
            final_determination = previous.determination
            final_codes = list(previous.finding_codes)
            final_due = None
            review_link = previous.review_id
        else:
            if determination is None:
                raise _Refusal(
                    "missing_determination",
                    f"determination is required when status is ISSUED; pass COMPLIANT, NONCOMPLIANT or "
                    f"CONDITIONAL for report {rid} version {ver}.",
                    "determination",
                )
            if codes is None:
                raise _Refusal(
                    "missing_finding_codes",
                    "finding_codes is required when status is ISSUED; pass [] for COMPLIANT or "
                    "CONDITIONAL and the review's exceedance codes for NONCOMPLIANT.",
                    "finding_codes",
                )
            candidates = [
                review
                for review in self.config.reviews.values()
                if review.report_id == rid
                and review.report_version == ver
                and not review.voided
            ]
            if reissue and previous is not None:
                withdrawal_dt = _parse_timestamp(previous.issued_at, "issued_at")
                candidates = [
                    review
                    for review in candidates
                    if (_ts(review.reviewed_at) or withdrawal_dt) > withdrawal_dt
                ]
            if not candidates:
                hint = (
                    f"a usable sample review recorded after the withdrawal at {previous.issued_at}"
                    if reissue and previous is not None
                    else "a usable (non-voided) sample review for that exact report version"
                )
                raise _Refusal(
                    "no_usable_review",
                    f"No {hint} exists for report {rid} version {ver}; record_sample_review first.",
                    "report_id",
                )
            candidates.sort(key=lambda review: ((_ts(review.reviewed_at) or now_dt), review.review_id))
            review = candidates[-1]
            review_link = review.review_id
            report_submitted = _parse_timestamp(current_report.submitted_at, "submitted_at")
            review_at = _parse_timestamp(review.reviewed_at, "reviewed_at")
            if now_dt < report_submitted:
                raise _Refusal(
                    "premature_issued_at",
                    f"issued_at would be {now}, before report {rid} version {ver} submitted_at "
                    f"{current_report.submitted_at}.",
                    "issued_at",
                )
            if now_dt < review_at:
                raise _Refusal(
                    "premature_issued_at",
                    f"issued_at would be {now}, before review {review.review_id} reviewed_at "
                    f"{review.reviewed_at}.",
                    "issued_at",
                )
            final_codes = _check_finding_codes(codes, review, determination)
            final_determination = determination
            issued_local = _chicago_local(now_dt).date()
            if determination in ("NONCOMPLIANT", "CONDITIONAL"):
                if due is None:
                    raise _Refusal(
                        "missing_due_date",
                        f"corrective_action_due_date is required for a {determination} determination; "
                        f"pass a YYYY-MM-DD date later than {issued_local.isoformat()}.",
                        "corrective_action_due_date",
                    )
                if due <= issued_local:
                    raise _Refusal(
                        "premature_due_date",
                        f"corrective_action_due_date must be later than the America/Chicago date of "
                        f"issued_at ({issued_local.isoformat()}); received {due.isoformat()}.",
                        "corrective_action_due_date",
                    )
                final_due = due.isoformat()
            else:
                if due is not None:
                    raise _Refusal(
                        "invalid_due_date",
                        f"corrective_action_due_date must be null for a COMPLIANT determination; "
                        f"received {due.isoformat()}.",
                        "corrective_action_due_date",
                    )
                final_due = None

        data = self.config.model_dump()
        for key, record in data["determinations"].items():
            if record["determination_id"] == did and record["is_current"]:
                record["is_current"] = False
        record = {
            "determination_id": did,
            "version": new_version,
            "supersedes_version": supersedes,
            "report_id": rid,
            "report_version": ver,
            "account_id": current_report.account_id,
            "facility_name": current_report.facility_name,
            "determination": final_determination,
            "finding_codes": final_codes,
            "corrective_action_due_date": final_due,
            "status": status,
            "issued_at": now,
            "exported_at": now,
            "is_current": True,
            "review_id": review_link,
            "local_reason": reason,
        }
        data["determinations"][_free_key(data["determinations"], f"{did}#v{new_version}")] = record
        self._install(data)
        return {key: record[key] for key in DETERMINATION_WIRE_KEYS}

    @tool
    def get_pretreatment_report(self, report_id: str, version: Optional[int] = None) -> dict:
        """Read a received pretreatment report version with its local receipt metadata.

        Args:
            report_id: Report business ID from import or list_pretreatment_reports.
            version: Optional exact version; omitted returns the current highest version.

        Returns:
            The 15 wire keys plus received_at, is_current and superseded_by_version, or an {"error": {...}} envelope.
        """
        try:
            rid = _require_text(report_id, "report_id")
            chain = self._report_chain(rid)
            if not chain:
                raise _Refusal(
                    "report_not_found",
                    f"Report {rid!r} was not found; use a report_id from import_pretreatment_report or "
                    f"list_pretreatment_reports.",
                    "report_id",
                )
            if version is None:
                return _report_view(chain[-1])
            ver = _require_int(version, "version", 1)
            for record in chain:
                if record.version == ver:
                    return _report_view(record)
            raise _Refusal(
                "report_version_not_found",
                f"Report {rid} has no version {ver}; existing versions are "
                f"{[record.version for record in chain]}.",
                "version",
            )
        except _Refusal as exc:
            return exc.as_response()

    @tool
    def list_pretreatment_reports(self, report_id: Optional[str] = None, current_only: bool = False) -> dict:
        """List received report versions for discovery and audit, including superseded versions.

        Args:
            report_id: Optional report business ID filter for one report chain.
            current_only: When true, return only current highest versions; default false returns every version.

        Returns:
            An items array (each with the 15 wire keys plus received_at, is_current and superseded_by_version) sorted by report_id then version, plus total.
        """
        try:
            rid = None if report_id is None else _require_text(report_id, "report_id")
            only_current = _require_bool(current_only, "current_only")
            items = [
                record
                for record in self.config.reports.values()
                if (rid is None or record.report_id == rid) and (not only_current or record.is_current)
            ]
            items.sort(key=lambda record: (record.report_id, record.version))
            return {"items": [_report_view(record) for record in items], "total": len(items)}
        except _Refusal as exc:
            return exc.as_response()

    @tool
    def get_sample_review(self, review_id: str) -> dict:
        """Read one local sample review by review_id for evidence and audit.

        Args:
            review_id: Review business ID from record_sample_review or list_sample_reviews.

        Returns:
            The review fields review_id, report_id, report_version, reviewed_at, reviewer, sample_accepted, period_complete, exceedance_codes, flow_above_reference, notes and voided, or an {"error": {...}} envelope.
        """
        try:
            rid = _require_text(review_id, "review_id")
            for review in self.config.reviews.values():
                if review.review_id == rid:
                    return _review_view(review)
            raise _Refusal(
                "review_not_found",
                f"Review {rid!r} was not found; use a review_id from record_sample_review or "
                f"list_sample_reviews.",
                "review_id",
            )
        except _Refusal as exc:
            return exc.as_response()

    @tool
    def list_sample_reviews(
        self,
        report_id: str,
        report_version: Optional[int] = None,
        include_voided: bool = False,
    ) -> dict:
        """List sample reviews for a report chain, including voided reviews when requested.

        Args:
            report_id: Report business ID whose reviews are listed.
            report_version: Optional exact report version filter.
            include_voided: When true, include voided reviews; default false excludes them.

        Returns:
            An items array of review records sorted by reviewed_at then review_id, plus total; unknown filters give an empty list.
        """
        try:
            rid = _require_text(report_id, "report_id")
            ver = None if report_version is None else _require_int(report_version, "report_version", 1)
            with_voided = _require_bool(include_voided, "include_voided")
            items = [
                review
                for review in self.config.reviews.values()
                if review.report_id == rid
                and (ver is None or review.report_version == ver)
                and (with_voided or not review.voided)
            ]
            items.sort(
                key=lambda review: (
                    (_ts(review.reviewed_at) or datetime.min.replace(tzinfo=timezone.utc)),
                    review.review_id,
                )
            )
            return {"items": [_review_view(review) for review in items], "total": len(items)}
        except _Refusal as exc:
            return exc.as_response()

    @tool
    def get_compliance_determination(
        self, determination_id: str, version: Optional[int] = None
    ) -> dict:
        """Read an exported determination version with its local export metadata.

        Args:
            determination_id: Determination chain business ID from export or list_compliance_determinations.
            version: Optional exact version; omitted returns the current highest version.

        Returns:
            The 12 wire keys plus exported_at, is_current, review_id and local_reason, or an {"error": {...}} envelope.
        """
        try:
            did = _require_text(determination_id, "determination_id")
            chain = self._determination_chain(did)
            if not chain:
                raise _Refusal(
                    "determination_not_found",
                    f"Determination {did!r} was not found; use a determination_id from "
                    f"export_compliance_determination or list_compliance_determinations.",
                    "determination_id",
                )
            if version is None:
                return _determination_view(chain[-1])
            ver = _require_int(version, "version", 1)
            for record in chain:
                if record.version == ver:
                    return _determination_view(record)
            raise _Refusal(
                "determination_version_not_found",
                f"Determination {did} has no version {ver}; existing versions are "
                f"{[record.version for record in chain]}.",
                "version",
            )
        except _Refusal as exc:
            return exc.as_response()

    @tool
    def list_compliance_determinations(
        self,
        determination_id: Optional[str] = None,
        report_id: Optional[str] = None,
        status: Optional[Literal["ISSUED", "WITHDRAWN"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List determination versions for audit, including withdrawn and superseded versions.

        Args:
            determination_id: Optional determination chain ID filter.
            report_id: Optional cited report ID filter.
            status: Optional status filter, ISSUED or WITHDRAWN.
            current_only: When true, return only current highest versions; default false returns every version.

        Returns:
            An items array of determination records sorted by determination_id then version, plus total; unknown filters give an empty list.
        """
        try:
            did = None if determination_id is None else _require_text(determination_id, "determination_id")
            rid = None if report_id is None else _require_text(report_id, "report_id")
            if status is not None and status not in ("ISSUED", "WITHDRAWN"):
                raise _Refusal(
                    "invalid_status",
                    f"status filter must be ISSUED or WITHDRAWN; received {status!r}.",
                    "status",
                )
            only_current = _require_bool(current_only, "current_only")
            items = [
                record
                for record in self.config.determinations.values()
                if (did is None or record.determination_id == did)
                and (rid is None or record.report_id == rid)
                and (status is None or record.status == status)
                and (not only_current or record.is_current)
            ]
            items.sort(key=lambda record: (record.determination_id, record.version))
            return {
                "items": [_determination_view(record) for record in items],
                "total": len(items),
            }
        except _Refusal as exc:
            return exc.as_response()

    @tool
    def get_account_reference(self, account_id: str) -> dict:
        """Read the pretreatment account, its local limits and the programme calendar.

        Args:
            account_id: Fixed pretreatment account ID ACCT-PRET-0142; no other account exists.

        Returns:
            Account fields, a limits object (ph range, BOD5, TSS, oil and grease, flow reference, finding order) and a programme object (programme_id, time_zone, season dates), or an {"error": {...}} envelope.
        """
        try:
            aid = _require_text(account_id, "account_id")
            account = self.config.accounts.get(aid)
            if account is None:
                raise _Refusal(
                    "account_not_found",
                    f"Pretreatment account {aid!r} was not found; this desk serves only ACCT-PRET-0142.",
                    "account_id",
                )
            return {
                "account_id": account.account_id,
                "facility_name": account.facility_name,
                "facility_type": account.facility_type,
                "permit_number": account.permit_number,
                "discharge_point_id": account.discharge_point_id,
                "reporting_frequency": account.reporting_frequency,
                "significant_industrial_user": account.significant_industrial_user,
                "status": account.status,
                "limits": {
                    "ph_min": account.ph_min,
                    "ph_max": account.ph_max,
                    "bod5_limit_mg_l": account.bod5_limit_mg_l,
                    "tss_limit_mg_l": account.tss_limit_mg_l,
                    "oil_grease_limit_mg_l": account.oil_grease_limit_mg_l,
                    "flow_reference_mgd": account.flow_reference_mgd,
                    "finding_code_order": list(account.finding_code_order),
                },
                "programme": {
                    "programme_id": account.programme_id,
                    "time_zone": account.time_zone,
                    "season_start": account.season_start,
                    "season_end": account.season_end,
                },
            }
        except _Refusal as exc:
            return exc.as_response()


def _check_finding_codes(codes: List[str], review: SampleReview, determination: str) -> List[str]:
    known = list(_FINDING_CODES)
    for code in codes:
        if code not in known:
            raise _Refusal(
                "unknown_finding_code",
                f"finding_codes entry {code!r} is not one of {known}.",
                "finding_codes",
            )
    if len(set(codes)) != len(codes):
        raise _Refusal(
            "duplicate_finding_code",
            f"finding_codes must not repeat a code; received {codes}.",
            "finding_codes",
        )
    order_index = {code: index for index, code in enumerate(known)}
    indexes = [order_index[code] for code in codes]
    if indexes != sorted(indexes):
        raise _Refusal(
            "invalid_finding_order",
            f"finding_codes must use the canonical order {known}; received {codes}.",
            "finding_codes",
        )
    supported = list(review.exceedance_codes)
    accepted = bool(review.sample_accepted)
    if determination == "NONCOMPLIANT":
        if not accepted:
            raise _Refusal(
                "determination_inconsistent",
                f"Review {review.review_id} has sample_accepted false, so it cannot support "
                f"NONCOMPLIANT; issue CONDITIONAL or wait for a corrected report version.",
                "determination",
            )
        if not supported:
            raise _Refusal(
                "determination_inconsistent",
                f"Review {review.review_id} found no exceedance against the account limits, so "
                f"NONCOMPLIANT is not supported; COMPLIANT or CONDITIONAL applies.",
                "determination",
            )
        unsupported = [code for code in codes if code not in supported]
        if unsupported:
            raise _Refusal(
                "unsupported_finding",
                f"Finding {unsupported[0]} is not supported by the cited report values; review "
                f"{review.review_id} supports exactly {supported}.",
                "finding_codes",
            )
        missing = [code for code in supported if code not in codes]
        if missing:
            raise _Refusal(
                "missing_finding",
                f"Finding {missing[0]} is calculated from the cited report values but absent from "
                f"finding_codes; a NONCOMPLIANT determination must carry exactly {supported}.",
                "finding_codes",
            )
        return supported
    if codes:
        raise _Refusal(
            "invalid_finding",
            f"A {determination} determination carries an empty finding_codes array; received {codes}.",
            "finding_codes",
        )
    if determination == "COMPLIANT":
        deficiencies = []
        if not accepted:
            deficiencies.append("sample_accepted is false")
        if not review.period_complete:
            deficiencies.append("period_complete is false")
        if supported:
            deficiencies.append(f"the sample shows {supported}")
        if review.flow_above_reference:
            deficiencies.append("flow_mgd is above the 0.050 MGD reference")
        if deficiencies:
            raise _Refusal(
                "determination_inconsistent",
                f"COMPLIANT is not supported by review {review.review_id}: {'; '.join(deficiencies)}. "
                f"Issue CONDITIONAL or NONCOMPLIANT as the evidence allows.",
                "determination",
            )
        return []
    if accepted and supported:
        raise _Refusal(
            "determination_inconsistent",
            f"A confirmed exceedance {supported} on an accepted sample must be NONCOMPLIANT, not "
            f"CONDITIONAL.",
            "determination",
        )
    if accepted and review.period_complete and not review.flow_above_reference:
        raise _Refusal(
            "determination_inconsistent",
            f"Review {review.review_id} is accepted, covers a complete period, shows no exceedance and "
            f"flow at or below the 0.050 MGD reference, so COMPLIANT applies rather than CONDITIONAL.",
            "determination",
        )
    return []


TOOL_CLASS = SuperiorWaterQuality
