"""KeystoneInspection - KestrelLift elevator-inspection member.

KeystoneInspection receives versioned reinspection requests from ApexLiftService,
records the inspector's finding (result, defect codes, signing license) and issues
versioned inspection reports to KestrelBuildings. It never decides operating-permit
status, never issues a compliance notice, and never touches parts, shipments or
work-order ownership.
"""

import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


INSPECTION_TYPES = ("REINSPECTION", "ANNUAL")
REQUEST_STATUSES = ("REQUESTED", "WITHDRAWN", "RETIRED")
REPORT_STATUSES = ("ISSUED", "RETIRED")
RESULTS = ("PASS", "FAIL", "CONDITIONAL")
DEFECT_CODES = ("DOOR_TRACK", "LEVELING", "BRAKE", "CONTROLLER", "WIRING")

DefectCode = Literal["DOOR_TRACK", "LEVELING", "BRAKE", "CONTROLLER", "WIRING"]

_INSTANT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_REPORT_ID_RE = re.compile(r"^RPT-(\d{4})-(\d+)$")


# --------------------------------------------------------------------------- #
# Refusals
# --------------------------------------------------------------------------- #
class Refusal(Exception):
    """A controlled refusal: nothing is written to state."""

    def __init__(self, error: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.error = error
        self.message = message
        self.field = field


def _refusal_payload(err: Refusal) -> dict:
    payload = {"success": False, "error": err.error, "message": err.message}
    if err.field is not None:
        payload["field"] = err.field
    return payload


# --------------------------------------------------------------------------- #
# Primitive parsing / validation helpers
# --------------------------------------------------------------------------- #
def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or not _INSTANT_RE.match(value):
        raise Refusal(
            "invalid_timestamp",
            f"{field} must be an ISO-8601 UTC instant such as 2026-07-23T14:25:00Z; got {value!r}.",
            field,
        )
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise Refusal(
            "invalid_timestamp",
            f"{field} {value!r} is not a real ISO-8601 instant.",
            field,
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None or parsed.utcoffset().total_seconds() != 0:
        raise Refusal(
            "invalid_timestamp",
            f"{field} must be a UTC instant (trailing Z or +00:00); got {value!r}.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _instant_of(text: str) -> datetime:
    return _parse_instant(text, "stored instant")


def _canonical_instant(value: datetime) -> str:
    text = value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    if value.microsecond:
        text += f".{value.microsecond:06d}"
    return text + "Z"


def _parse_calendar_date(value, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise Refusal(
            "invalid_date",
            f"{field} must be a calendar date in YYYY-MM-DD form, read in America/New_York; got {value!r}.",
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise Refusal("invalid_date", f"{field} {value!r} is not a real calendar date.", field) from exc


def _require_str(value, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise Refusal("invalid_argument", f"{field} must be a non-empty string; got {value!r}.", field)
    return value


def _require_positive_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise Refusal("invalid_argument", f"{field} must be a positive integer; got {value!r}.", field)
    if value < 1:
        raise Refusal("invalid_argument", f"{field} must be a positive integer; got {value!r}.", field)
    return value


def _require_enum(value, field: str, allowed) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str) or value not in allowed:
        raise Refusal(
            "unknown_value",
            f"{field} must be one of {', '.join(allowed)}; got {value!r}.",
            field,
        )
    return value


def _ny_date(tz_name: str, instant: datetime) -> date:
    return instant.astimezone(ZoneInfo(tz_name)).date()


def _credential_usable(cred: "InspectorCredential", day: date) -> bool:
    return cred.status == "ACTIVE" and cred.issued_on <= day.isoformat() <= cred.expires_on


# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #
class ReceivedInspectionRequest(BaseModel):
    """ApexLiftService inspection-request version, stored exactly as received."""

    row_key: str = Field(description="Storage key '<inspection_request_id>@v<version>' for this received version.")
    inspection_request_id: str = Field(description="Peer business ID, e.g. IR-2026-0068; fixed across versions.")
    inspection_request_version: int = Field(ge=1, description="Positive version number; the highest received version is current.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior version of the same ID; null only on version 1.")
    work_order_id: str = Field(description="ApexLiftService work-order business ID this request belongs to.")
    site_id: str = Field(description="Shared site code, e.g. S-0187.")
    unit_id: str = Field(description="Shared unit code of the same site/unit pair, e.g. K-4412.")
    repair_completed_at: str = Field(description="UTC instant ApexLiftService recorded repair completion; earliest allowed inspected_at.")
    requested_date: str = Field(description="Requested visit date, YYYY-MM-DD, read in America/New_York.")
    inspection_type: Literal["REINSPECTION", "ANNUAL"] = Field(description="REINSPECTION or ANNUAL.")
    status: Literal["REQUESTED", "WITHDRAWN", "RETIRED"] = Field(description="REQUESTED, WITHDRAWN, or RETIRED; RETIRED is terminal.")


class InspectionReport(BaseModel):
    """Keystone-owned inspection finding version issued to KestrelBuildings."""

    row_key: str = Field(description="Storage key '<report_id>@v<report_version>' for this exported version.")
    report_id: str = Field(description="Keystone business ID, RPT-YYYY-NNNN; fixed across versions.")
    report_version: int = Field(ge=1, description="Positive version; increments by one on each same-ID export.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior report_version of the same ID; null only on version 1.")
    inspection_request_id: str = Field(description="Received request business ID this report answers.")
    inspection_request_version: int = Field(ge=1, description="Exact received request version this report answers.")
    site_id: str = Field(description="Copied from the answered request version.")
    unit_id: str = Field(description="Copied from the answered request version.")
    inspection_type: Literal["REINSPECTION", "ANNUAL"] = Field(description="Copied from the answered request version.")
    inspected_at: str = Field(description="UTC instant of the inspection; fixed across same-ID corrections.")
    result: Literal["PASS", "FAIL", "CONDITIONAL"] = Field(description="The inspector's finding.")
    defect_codes: List[DefectCode] = Field(default_factory=list, description="Zero or more defect codes; [] means no defects found.")
    inspector_license: str = Field(description="License number of the signing inspector, e.g. OH-EI-20417.")
    status: Literal["ISSUED", "RETIRED"] = Field(description="ISSUED or RETIRED; RETIRED is terminal.")


class InspectorCredential(BaseModel):
    """Local roster row for a license that may sign inspection reports."""

    license_number: str = Field(description="License identifier used in the report wire, e.g. OH-EI-20417.")
    inspector_name: str = Field(description="Local display name for the roster.")
    status: Literal["ACTIVE", "INACTIVE"] = Field(description="ACTIVE or INACTIVE; INACTIVE cannot sign any report.")
    issued_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="First date the license is valid, read in America/New_York.")
    expires_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Last date the license is valid, inclusive, read in America/New_York.")


class RetirementRecord(BaseModel):
    """Internal audit link recording the terminal retirement of one report business ID."""

    report_id: str = Field(description="The retired report business ID.")
    retired_version: int = Field(ge=1, description="The report_version that carried status RETIRED.")
    retired_at: str = Field(description="UTC instant of the retirement export, taken from current_time.")
    replacement_report_id: Optional[str] = Field(default=None, description="New report business ID later issued for the same request or site/unit; null until then.")


class ReferenceSiteUnit(BaseModel):
    """Shared read-only site/unit reference row."""

    site_id: str = Field(description="Shared site code, e.g. S-0187.")
    site_name: str = Field(description="Shared site name, e.g. Hollis Tower.")
    address: str = Field(description="Shared street address.")
    unit_id: str = Field(description="Shared unit code, e.g. K-4412.")
    unit_name: str = Field(description="Shared unit name, e.g. Hollis Tower Car 2.")
    unit_type: str = Field(description="Shared unit description, e.g. passenger elevator.")


def _seed_credentials() -> Dict[str, InspectorCredential]:
    rows = [
        InspectorCredential(
            license_number="OH-EI-20417",
            inspector_name="A. Rivera",
            status="ACTIVE",
            issued_on="2024-02-01",
            expires_on="2027-01-31",
        ),
        InspectorCredential(
            license_number="OH-EI-18822",
            inspector_name="M. Okafor",
            status="INACTIVE",
            issued_on="2019-03-15",
            expires_on="2027-03-14",
        ),
        InspectorCredential(
            license_number="OH-EI-17103",
            inspector_name="D. Whitmore",
            status="ACTIVE",
            issued_on="2020-01-01",
            expires_on="2026-06-30",
        ),
    ]
    return {row.license_number: row for row in rows}


def _seed_reference_units() -> Dict[str, ReferenceSiteUnit]:
    rows = [
        ReferenceSiteUnit(
            site_id="S-0187",
            site_name="Hollis Tower",
            address="410 Kestrel Avenue",
            unit_id="K-4412",
            unit_name="Hollis Tower Car 2",
            unit_type="passenger elevator",
        ),
        ReferenceSiteUnit(
            site_id="S-0204",
            site_name="Meridian Arcade",
            address="77 Kestrel Street",
            unit_id="K-4501",
            unit_name="Meridian Arcade Car 1",
            unit_type="passenger elevator",
        ),
    ]
    return {row.unit_id: row for row in rows}


class MainModel(BaseModel):
    """Complete KeystoneInspection state."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current UTC instant, owned by the runtime; every tool stamps new records from it and never advances it.",
    )
    time_zone: Literal["America/New_York"] = Field(
        default="America/New_York",
        description="IANA time zone used to read calendar dates and license validity dates.",
    )
    inspection_requests: Dict[str, ReceivedInspectionRequest] = Field(
        default_factory=dict,
        description="Every received ApexLiftService request version, keyed by '<inspection_request_id>@v<version>'.",
    )
    inspection_reports: Dict[str, InspectionReport] = Field(
        default_factory=dict,
        description="Every exported Keystone report version, keyed by '<report_id>@v<report_version>'.",
    )
    inspector_credentials: Dict[str, InspectorCredential] = Field(
        default_factory=_seed_credentials,
        description="Local inspector roster keyed by license_number.",
    )
    reference_units: Dict[str, ReferenceSiteUnit] = Field(
        default_factory=_seed_reference_units,
        description="Shared read-only site/unit reference rows keyed by unit_id.",
    )
    retirement_records: Dict[str, RetirementRecord] = Field(
        default_factory=dict,
        description="Internal retirement register keyed by retired report_id; never part of the wire.",
    )


# --------------------------------------------------------------------------- #
# Wire serializers (public response contract only)
# --------------------------------------------------------------------------- #
def _request_wire(row: ReceivedInspectionRequest) -> dict:
    return {
        "inspection_request_id": row.inspection_request_id,
        "inspection_request_version": row.inspection_request_version,
        "supersedes_version": row.supersedes_version,
        "work_order_id": row.work_order_id,
        "site_id": row.site_id,
        "unit_id": row.unit_id,
        "repair_completed_at": row.repair_completed_at,
        "requested_date": row.requested_date,
        "inspection_type": row.inspection_type,
        "status": row.status,
    }


def _report_wire(row: InspectionReport) -> dict:
    return {
        "report_id": row.report_id,
        "report_version": row.report_version,
        "supersedes_version": row.supersedes_version,
        "inspection_request_id": row.inspection_request_id,
        "inspection_request_version": row.inspection_request_version,
        "site_id": row.site_id,
        "unit_id": row.unit_id,
        "inspection_type": row.inspection_type,
        "inspected_at": row.inspected_at,
        "result": row.result,
        "defect_codes": list(row.defect_codes),
        "inspector_license": row.inspector_license,
        "status": row.status,
    }


def _current_rows(container, id_attr: str, version_attr: str):
    """Highest-version row per business ID (currentness never uses timestamps)."""
    best = {}
    for row in container.values():
        key = getattr(row, id_attr)
        current = best.get(key)
        if current is None or getattr(row, version_attr) > getattr(current, version_attr):
            best[key] = row
    return best


def _normalize_defect_codes(defect_codes_raw) -> List[str]:
    if not isinstance(defect_codes_raw, list):
        raise Refusal(
            "invalid_argument",
            "defect_codes must be an array of zero or more DOOR_TRACK, LEVELING, BRAKE, CONTROLLER, WIRING values; [] means no defects found.",
            "defect_codes",
        )
    seen: List[str] = []
    for code in defect_codes_raw:
        if not isinstance(code, str) or code not in DEFECT_CODES:
            raise Refusal(
                "unknown_defect_code",
                f"defect_codes entry {code!r} is not one of DOOR_TRACK, LEVELING, BRAKE, CONTROLLER, WIRING.",
                "defect_codes",
            )
        if code in seen:
            raise Refusal("duplicate_defect_code", f"defect_codes lists {code} more than once; list each code once.", "defect_codes")
        seen.append(code)
    return seen


def _validate_finding(result_raw, defect_codes_raw):
    result_value = _require_str(result_raw, "result")
    if result_value not in RESULTS:
        raise Refusal("unknown_result", f"result must be PASS, FAIL or CONDITIONAL; got {result_value!r}.", "result")
    seen = _normalize_defect_codes(defect_codes_raw)
    if result_value == "PASS" and seen:
        raise Refusal(
            "contradictory_finding",
            f"result PASS with defect_codes {seen} is contradictory; use CONDITIONAL or FAIL, or report [] when no defects were found.",
            "defect_codes",
        )
    if result_value == "FAIL" and not seen:
        raise Refusal(
            "contradictory_finding",
            "result FAIL requires at least one defect code; [] means no defects were found.",
            "defect_codes",
        )
    return result_value, seen


# --------------------------------------------------------------------------- #
# Authoring policy and invariants
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": [
        "/inspector_credentials",
        "/reference_units",
        "/inspection_requests",
        "/inspection_reports",
        "/retirement_records",
    ],
    "advance": ["/inspection_requests"],
    "protected": [
        "/inspection_requests/*/inspection_request_id",
        "/inspection_requests/*/inspection_request_version",
        "/inspection_reports/*/report_id",
        "/inspection_reports/*/report_version",
        "/reference_units/*/unit_id",
        "/inspector_credentials/*/license_number",
        "/retirement_records/*/report_id",
    ],
    "collections": {
        "/inspection_requests": {"key": "row_key"},
        "/inspection_reports": {"key": "row_key"},
        "/inspector_credentials": {"key": "license_number"},
        "/reference_units": {"key": "unit_id"},
        "/retirement_records": {"key": "report_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored state; never mutates its inputs."""

    def rows(state, name: str) -> dict:
        value = state.get(name)
        if value is None:
            return {}
        if not isinstance(value, dict):
            raise ValueError(f"{name} must be an object keyed by row key, got {type(value).__name__}.")
        return value

    units = rows(after, "reference_units")
    credentials = rows(after, "inspector_credentials")
    requests = rows(after, "inspection_requests")
    reports = rows(after, "inspection_reports")
    retirements = rows(after, "retirement_records")
    tz_name = after.get("time_zone") or "America/New_York"

    for name in ("inspection_requests", "inspection_reports"):
        old = rows(before, name)
        new = rows(after, name)
        for key, row in old.items():
            if key not in new:
                raise ValueError(
                    f"{name}[{key}] would be removed during {mode} authoring; received and issued versions are retained history, so add a new version row instead."
                )
            if new[key] != row:
                raise ValueError(
                    f"{name}[{key}] would be rewritten from {row!r} to {new[key]!r} during {mode} authoring; existing versions are immutable, so add a new version row with supersedes_version set."
                )

    for key, row in units.items():
        if key != row.get("unit_id"):
            raise ValueError(f"reference_units[{key}] must be keyed by its unit_id {row.get('unit_id')!r}.")
    pair_codes = sorted(
        (row.get("site_id"), row.get("unit_id")) for row in units.values()
    )

    answered: Dict[tuple, dict] = {}
    for key, row in requests.items():
        rid = row.get("inspection_request_id")
        ver = row.get("inspection_request_version")
        if key != f"{rid}@v{ver}":
            raise ValueError(
                f"inspection_requests[{key}] must be stored under '<inspection_request_id>@v<version>', i.e. {rid}@v{ver}."
            )
        expected = None if ver == 1 else ver - 1
        if row.get("supersedes_version") != expected:
            raise ValueError(
                f"inspection_requests[{key}].supersedes_version is {row.get('supersedes_version')!r}; version {ver} of {rid} must supersede {expected!r}."
            )
        if (row.get("site_id"), row.get("unit_id")) not in pair_codes:
            raise ValueError(
                f"inspection_requests[{key}] names site_id {row.get('site_id')!r} / unit_id {row.get('unit_id')!r}, which is not a seeded site/unit pair; accepted pairs are {pair_codes}."
            )
        answered[(rid, ver)] = row

    for key, row in reports.items():
        rid = row.get("report_id")
        ver = row.get("report_version")
        if key != f"{rid}@v{ver}":
            raise ValueError(
                f"inspection_reports[{key}] must be stored under '<report_id>@v<version>', i.e. {rid}@v{ver}."
            )
        expected = None if ver == 1 else ver - 1
        if row.get("supersedes_version") != expected:
            raise ValueError(
                f"inspection_reports[{key}].supersedes_version is {row.get('supersedes_version')!r}; version {ver} of {rid} must supersede {expected!r}."
            )
        request_row = answered.get((row.get("inspection_request_id"), row.get("inspection_request_version")))
        if request_row is None:
            raise ValueError(
                f"inspection_reports[{key}] answers inspection request {row.get('inspection_request_id')!r} version {row.get('inspection_request_version')!r}, which is not received; import that request version first."
            )
        for field in ("site_id", "unit_id", "inspection_type"):
            if row.get(field) != request_row.get(field):
                raise ValueError(
                    f"inspection_reports[{key}].{field} is {row.get(field)!r} but the answered request {request_row.get('inspection_request_id')}@v{request_row.get('inspection_request_version')} has {request_row.get(field)!r}; copy the answered request value."
                )
        try:
            inspected = _instant_of(row.get("inspected_at"))
            repaired = _instant_of(request_row.get("repair_completed_at"))
        except Refusal as exc:
            raise ValueError(f"inspection_reports[{key}]: {exc.message}") from exc
        if inspected < repaired:
            raise ValueError(
                f"inspection_reports[{key}].inspected_at {row.get('inspected_at')!r} is earlier than repair_completed_at {request_row.get('repair_completed_at')!r}; use an instant at or after the recorded repair completion."
            )
        defects = row.get("defect_codes")
        if not isinstance(defects, list):
            raise ValueError(f"inspection_reports[{key}].defect_codes must be a list; [] means no defects found.")
        unknown = sorted({code for code in defects if code not in DEFECT_CODES})
        if unknown:
            raise ValueError(
                f"inspection_reports[{key}].defect_codes contains {unknown}; accepted codes are {list(DEFECT_CODES)} or [] for no defects."
            )
        if len(set(defects)) != len(defects):
            raise ValueError(f"inspection_reports[{key}].defect_codes lists a code twice; list each code once.")
        result_value = row.get("result")
        if result_value not in RESULTS:
            raise ValueError(f"inspection_reports[{key}].result is {result_value!r}; accepted values are {list(RESULTS)}.")
        if result_value == "PASS" and defects:
            raise ValueError(f"inspection_reports[{key}] combines result PASS with defect_codes {defects}; use CONDITIONAL or FAIL, or [] for no defects.")
        if result_value == "FAIL" and not defects:
            raise ValueError(f"inspection_reports[{key}] reports FAIL with defect_codes []; FAIL needs at least one defect code.")
        license_number = row.get("inspector_license")
        credential = credentials.get(license_number)
        if credential is None:
            raise ValueError(
                f"inspection_reports[{key}].inspector_license {license_number!r} is not on the roster; accepted licenses are {sorted(credentials)}."
            )
        inspection_day = _ny_date(tz_name, inspected).isoformat()
        issued_on = credential.get("issued_on") or ""
        expires_on = credential.get("expires_on") or ""
        if credential.get("status") != "ACTIVE" or not (issued_on <= inspection_day <= expires_on):
            raise ValueError(
                f"inspection_reports[{key}].inspector_license {license_number!r} has status {credential.get('status')!r} and validity {issued_on}..{expires_on}; it cannot sign an inspection dated {inspection_day} (America/New_York)."
            )

    current_reports: Dict[str, dict] = {}
    for row in reports.values():
        existing_current = current_reports.get(row.get("report_id"))
        if existing_current is None or row.get("report_version") > existing_current.get("report_version"):
            current_reports[row.get("report_id")] = row

    for report_id, row in current_reports.items():
        if row.get("status") == "RETIRED" and report_id not in retirements:
            raise ValueError(
                f"report {report_id} version {row.get('report_version')} is RETIRED but retirement_records has no entry for it; add one with retired_version {row.get('report_version')} and retired_at taken from current_time."
            )

    for key, rec in retirements.items():
        rid = rec.get("report_id")
        if key != rid:
            raise ValueError(f"retirement_records[{key}] must be keyed by its report_id {rid!r}.")
        version = rec.get("retired_version")
        row = reports.get(f"{rid}@v{version}")
        if row is None or row.get("status") != "RETIRED":
            raise ValueError(
                f"retirement_records[{key}].retired_version is {version!r}; there is no report version {rid}@v{version} with status RETIRED."
            )
        highest = max(v.get("report_version") for v in reports.values() if v.get("report_id") == rid)
        if version != highest:
            raise ValueError(
                f"retirement_records[{key}].retired_version is {version!r} but the current version of {rid} is {highest}; retirement is terminal, so it must name the highest version."
            )
        replacement = rec.get("replacement_report_id")
        if replacement is not None and not any(r.get("report_id") == replacement for r in reports.values()):
            raise ValueError(
                f"retirement_records[{key}].replacement_report_id is {replacement!r}, which is not an issued report ID."
            )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
class KeystoneInspection:
    """Licensed elevator-inspection agency for Kestrel City's central business district."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- private helpers ---------------------------------------------------- #
    def _install(self, candidate: dict) -> MainModel:
        try:
            new_config = MainModel(**candidate)
        except ValidationError as exc:
            detail = exc.errors()[0]
            location = ".".join(str(part) for part in detail.get("loc", ()))
            raise Refusal(
                "invalid_state",
                f"The resulting record would be invalid ({location}: {detail.get('msg')}); no change was made.",
            ) from exc
        self.config = new_config
        return new_config

    def _resolve_license(self, cfg: MainModel, license_raw, instant: datetime) -> str:
        day = _ny_date(cfg.time_zone, instant)
        if license_raw is None:
            usable = sorted(
                (c for c in cfg.inspector_credentials.values() if _credential_usable(c, day)),
                key=lambda c: c.license_number,
            )
            if not usable:
                raise Refusal(
                    "license_required",
                    f"No ACTIVE inspector credential is valid on {day.isoformat()} (America/New_York); supply inspector_license of a credential that is valid on that date.",
                    "inspector_license",
                )
            if len(usable) > 1:
                raise Refusal(
                    "license_required",
                    f"Several ACTIVE credentials are valid on {day.isoformat()}: {[c.license_number for c in usable]}; supply inspector_license explicitly.",
                    "inspector_license",
                )
            return usable[0].license_number
        license_number = _require_str(license_raw, "inspector_license")
        credential = cfg.inspector_credentials.get(license_number)
        if credential is None:
            raise Refusal(
                "unknown_inspector_license",
                f"inspector_license {license_number!r} is not on the roster; accepted licenses are {sorted(cfg.inspector_credentials)}.",
                "inspector_license",
            )
        if not _credential_usable(credential, day):
            raise Refusal(
                "inspector_license_not_active",
                f"Credential {license_number} has status {credential.status} and is valid {credential.issued_on}..{credential.expires_on}; it cannot sign an inspection dated {day.isoformat()} (America/New_York).",
                "inspector_license",
            )
        return license_number

    def _next_report_id(self, cfg: MainModel) -> str:
        year = _instant_of(cfg.current_time).astimezone(ZoneInfo(cfg.time_zone)).year
        taken = {row.report_id for row in cfg.inspection_reports.values()}
        highest = 0
        for report_id in taken:
            match = _REPORT_ID_RE.match(report_id)
            if match:
                highest = max(highest, int(match.group(2)))
        sequence = highest + 1
        while f"RPT-{year}-{sequence:04d}" in taken:
            sequence += 1
        return f"RPT-{year}-{sequence:04d}"

    def _issue_new_report(self, request_id_raw, request_version_raw, inspected_at_raw, result_raw, defect_codes_raw, license_raw) -> dict:
        cfg = self.config
        request_id = _require_str(request_id_raw, "inspection_request_id")
        request_version = _require_positive_int(request_version_raw, "inspection_request_version")

        answered = cfg.inspection_requests.get(f"{request_id}@v{request_version}")
        if answered is None:
            raise Refusal(
                "unknown_inspection_request",
                f"No received inspection request {request_id} version {request_version} exists; import that request version before issuing a report.",
                "inspection_request_id",
            )
        current_request = _current_rows(
            cfg.inspection_requests, "inspection_request_id", "inspection_request_version"
        )[request_id]
        if current_request.inspection_request_version != request_version:
            raise Refusal(
                "request_version_not_current",
                f"Inspection request {request_id} version {request_version} has been superseded by version {current_request.inspection_request_version}; answer the current version.",
                "inspection_request_version",
            )
        if answered.status != "REQUESTED":
            raise Refusal(
                "request_not_actionable",
                f"Inspection request {request_id} version {request_version} has status {answered.status}; only a current REQUESTED version can support a new report.",
                "status",
            )

        inspected = _parse_instant(inspected_at_raw, "inspected_at")
        repaired = _instant_of(answered.repair_completed_at)
        if inspected < repaired:
            raise Refusal(
                "inspected_before_repair",
                f"inspected_at {_canonical_instant(inspected)} is earlier than repair_completed_at {answered.repair_completed_at} on {request_id} version {request_version}; use an instant at or after the recorded repair completion.",
                "inspected_at",
            )
        now = _instant_of(cfg.current_time)
        if inspected > now:
            raise Refusal(
                "inspected_at_in_future",
                f"inspected_at {_canonical_instant(inspected)} is later than the current instant {cfg.current_time}; record the inspection after it has happened.",
                "inspected_at",
            )

        result_value, defects = _validate_finding(result_raw, defect_codes_raw)
        license_number = self._resolve_license(cfg, license_raw, inspected)

        current_reports = _current_rows(cfg.inspection_reports, "report_id", "report_version")
        current_requests = _current_rows(cfg.inspection_requests, "inspection_request_id", "inspection_request_version")
        for row in current_reports.values():
            if row.status != "ISSUED":
                continue
            if row.inspection_request_id == request_id:
                raise Refusal(
                    "report_already_issued",
                    f"Report {row.report_id} version {row.report_version} already answers inspection request {request_id}; rework needs a new inspection request ID, or retire {row.report_id} first.",
                    "inspection_request_id",
                )
        for row in current_reports.values():
            if row.status != "ISSUED":
                continue
            if row.site_id != answered.site_id or row.unit_id != answered.unit_id:
                continue
            answering_current = current_requests.get(row.inspection_request_id)
            if answering_current is not None and answering_current.status == "RETIRED":
                raise Refusal(
                    "stale_report_outstanding",
                    f"Report {row.report_id} answers inspection request {row.inspection_request_id}, whose current version is RETIRED; export a RETIRED version of {row.report_id} before issuing a new report for {answered.site_id}/{answered.unit_id}.",
                    "report_id",
                )

        new_id = self._next_report_id(cfg)
        report = InspectionReport(
            row_key=f"{new_id}@v1",
            report_id=new_id,
            report_version=1,
            supersedes_version=None,
            inspection_request_id=request_id,
            inspection_request_version=request_version,
            site_id=answered.site_id,
            unit_id=answered.unit_id,
            inspection_type=answered.inspection_type,
            inspected_at=_canonical_instant(inspected),
            result=result_value,
            defect_codes=list(defects),
            inspector_license=license_number,
            status="ISSUED",
        )

        candidate = cfg.model_dump()
        candidate["inspection_reports"][report.row_key] = report.model_dump()
        for key, record in cfg.retirement_records.items():
            if record.replacement_report_id is not None:
                continue
            retired_row = cfg.inspection_reports.get(f"{record.report_id}@v{record.retired_version}")
            if retired_row is None:
                continue
            if retired_row.inspection_request_id == request_id or (
                retired_row.site_id == answered.site_id and retired_row.unit_id == answered.unit_id
            ):
                candidate["retirement_records"][key]["replacement_report_id"] = new_id
        new_config = self._install(candidate)
        return _report_wire(new_config.inspection_reports[report.row_key])

    def _correct_report(self, report_id, request_id_raw, request_version_raw, inspected_at_raw, result_raw, defect_codes_raw, license_raw) -> dict:
        cfg = self.config
        current = _current_rows(cfg.inspection_reports, "report_id", "report_version").get(report_id)
        if current is None:
            raise Refusal(
                "unknown_report",
                f"No report {report_id} has been exported; omit report_id to issue a new report.",
                "report_id",
            )
        if current.status == "RETIRED" or report_id in cfg.retirement_records:
            raise Refusal(
                "report_retired",
                f"Report {report_id} version {current.report_version} is RETIRED and retirement is terminal; no later version of {report_id} can be exported. Issue a new report ID instead.",
                "report_id",
            )
        if request_id_raw is not None:
            if _require_str(request_id_raw, "inspection_request_id") != current.inspection_request_id:
                raise Refusal(
                    "fixed_field_change",
                    f"inspection_request_id is fixed at {current.inspection_request_id} for report {report_id}; retire {report_id} and issue a new report ID to answer another request.",
                    "inspection_request_id",
                )
        if request_version_raw is not None:
            if _require_positive_int(request_version_raw, "inspection_request_version") != current.inspection_request_version:
                raise Refusal(
                    "fixed_field_change",
                    f"inspection_request_version is fixed at {current.inspection_request_version} for report {report_id}; retire {report_id} and issue a new report ID to answer another request version.",
                    "inspection_request_version",
                )
        if inspected_at_raw is not None:
            if _parse_instant(inspected_at_raw, "inspected_at") != _instant_of(current.inspected_at):
                raise Refusal(
                    "fixed_field_change",
                    f"inspected_at is fixed at {current.inspected_at} for report {report_id}; a different inspection instant needs a RETIRED version of {report_id} followed by a new report ID.",
                    "inspected_at",
                )

        answering_current = _current_rows(
            cfg.inspection_requests, "inspection_request_id", "inspection_request_version"
        ).get(current.inspection_request_id)
        if answering_current is not None and answering_current.status == "RETIRED":
            raise Refusal(
                "report_stale",
                f"Inspection request {current.inspection_request_id} is now RETIRED, so report {report_id} can only be exported with status RETIRED.",
                "status",
            )

        result_value, defects = _validate_finding(result_raw, defect_codes_raw)
        if license_raw is None:
            license_number = current.inspector_license
        else:
            license_number = self._resolve_license(cfg, license_raw, _instant_of(current.inspected_at))

        new_version = current.report_version + 1
        report = current.model_copy(
            update={
                "row_key": f"{report_id}@v{new_version}",
                "report_version": new_version,
                "supersedes_version": current.report_version,
                "result": result_value,
                "defect_codes": list(defects),
                "inspector_license": license_number,
            }
        )
        candidate = cfg.model_dump()
        candidate["inspection_reports"][report.row_key] = report.model_dump()
        new_config = self._install(candidate)
        return _report_wire(new_config.inspection_reports[report.row_key])

    def _retire_report(self, report_id: str) -> dict:
        cfg = self.config
        current = _current_rows(cfg.inspection_reports, "report_id", "report_version").get(report_id)
        if current is None:
            raise Refusal(
                "unknown_report",
                f"No report {report_id} has been exported; omission of report_id issues a new report instead.",
                "report_id",
            )
        if current.status == "RETIRED":
            raise Refusal(
                "report_retired",
                f"Report {report_id} version {current.report_version} is already RETIRED and retirement is terminal.",
                "report_id",
            )
        new_version = current.report_version + 1
        report = current.model_copy(
            update={
                "row_key": f"{report_id}@v{new_version}",
                "report_version": new_version,
                "supersedes_version": current.report_version,
                "status": "RETIRED",
            }
        )
        existing = cfg.retirement_records.get(report_id)
        candidate = cfg.model_dump()
        candidate["inspection_reports"][report.row_key] = report.model_dump()
        candidate["retirement_records"][report_id] = RetirementRecord(
            report_id=report_id,
            retired_version=new_version,
            retired_at=cfg.current_time,
            replacement_report_id=existing.replacement_report_id if existing is not None else None,
        ).model_dump()
        new_config = self._install(candidate)
        return _report_wire(new_config.inspection_reports[report.row_key])

    # -- tools -------------------------------------------------------------- #
    @tool
    def import_inspection_request(
        self,
        inspection_request_id: str,
        inspection_request_version: int,
        supersedes_version: Optional[int],
        work_order_id: str,
        site_id: str,
        unit_id: str,
        repair_completed_at: str,
        requested_date: str,
        inspection_type: Literal["REINSPECTION", "ANNUAL"],
        status: Literal["REQUESTED", "WITHDRAWN", "RETIRED"],
    ) -> dict:
        """Receive one ApexLiftService inspection-request export and store it verbatim.

        A first receipt must be version 1 with supersedes_version null; a successor must be
        exactly the current received version plus one, name that version in supersedes_version,
        and keep the same site_id, unit_id and repair_completed_at. An exact duplicate, a version
        gap, a wrong predecessor, an identity or event-time change and any version after a RETIRED
        request are refused without changing state.

        Args:
            inspection_request_id: ApexLiftService business ID, e.g. IR-2026-0068; fixed across versions.
            inspection_request_version: Positive version; 1 for first receipt, otherwise the current received version plus one.
            supersedes_version: Immediately prior version of the same ID; null only on version 1.
            work_order_id: ApexLiftService work-order business ID this request belongs to.
            site_id: Shared site code; must pair with unit_id in a known reference row such as S-0187/K-4412.
            unit_id: Shared unit code of that same pair.
            repair_completed_at: ISO-8601 UTC instant ApexLiftService recorded repair completion; fixed across versions of this ID.
            requested_date: Requested visit date, YYYY-MM-DD, read in America/New_York.
            inspection_type: REINSPECTION or ANNUAL, fixed for this reported version.
            status: REQUESTED, WITHDRAWN or RETIRED; a RETIRED version is terminal for the ID.

        Returns:
            The stored request wire object with all ten keys (inspection_request_id, inspection_request_version, supersedes_version, work_order_id, site_id, unit_id, repair_completed_at, requested_date, inspection_type, status); use the ID and version to issue a report.
        """
        try:
            request_id = _require_str(inspection_request_id, "inspection_request_id")
            version = _require_positive_int(inspection_request_version, "inspection_request_version")
            if supersedes_version is None:
                supersedes = None
            else:
                supersedes = _require_positive_int(supersedes_version, "supersedes_version")
            work_order = _require_str(work_order_id, "work_order_id")
            site = _require_str(site_id, "site_id")
            unit = _require_str(unit_id, "unit_id")
            repaired = _parse_instant(repair_completed_at, "repair_completed_at")
            visit_date = _parse_calendar_date(requested_date, "requested_date")
            if inspection_type not in INSPECTION_TYPES:
                raise Refusal(
                    "unknown_inspection_type",
                    f"inspection_type must be REINSPECTION or ANNUAL; got {inspection_type!r}.",
                    "inspection_type",
                )
            if status not in REQUEST_STATUSES:
                raise Refusal(
                    "unknown_status",
                    f"status must be REQUESTED, WITHDRAWN or RETIRED; got {status!r}.",
                    "status",
                )

            cfg = self.config
            known_pairs = sorted((row.site_id, row.unit_id) for row in cfg.reference_units.values())
            if (site, unit) not in known_pairs:
                raise Refusal(
                    "unknown_site_unit",
                    f"site_id {site!r} / unit_id {unit!r} is not a known site/unit pair; accepted pairs are {known_pairs}.",
                    "site_id",
                )

            existing = [row for row in cfg.inspection_requests.values() if row.inspection_request_id == request_id]
            if existing:
                versions = {row.inspection_request_version for row in existing}
                if version in versions:
                    raise Refusal(
                        "duplicate_version",
                        f"Inspection request {request_id} version {version} has already been received; a correction must use the next version number.",
                        "inspection_request_version",
                    )
                current = max(existing, key=lambda row: row.inspection_request_version)
                if current.status == "RETIRED":
                    raise Refusal(
                        "request_retired",
                        f"Inspection request {request_id} version {current.inspection_request_version} is RETIRED and retirement is terminal; no later version of {request_id} is accepted.",
                        "inspection_request_id",
                    )
                if version <= current.inspection_request_version:
                    raise Refusal(
                        "stale_version",
                        f"Inspection request {request_id} version {version} is older than the current version {current.inspection_request_version}; the next accepted version is {current.inspection_request_version + 1}.",
                        "inspection_request_version",
                    )
                if version != current.inspection_request_version + 1:
                    raise Refusal(
                        "version_gap",
                        f"Inspection request {request_id} is at version {current.inspection_request_version}; the next accepted version is {current.inspection_request_version + 1}, not {version}.",
                        "inspection_request_version",
                    )
                if supersedes != current.inspection_request_version:
                    raise Refusal(
                        "wrong_supersedes_version",
                        f"supersedes_version must be {current.inspection_request_version!r} for version {version} of {request_id}; got {supersedes!r}.",
                        "supersedes_version",
                    )
                if site != current.site_id or unit != current.unit_id:
                    raise Refusal(
                        "identity_change_not_correctable",
                        f"site_id/unit_id must stay {current.site_id}/{current.unit_id} for {request_id}; a wrong site or unit is exported as a RETIRED version of {request_id} followed by a new business ID.",
                        "site_id",
                    )
                if repaired != _instant_of(current.repair_completed_at):
                    raise Refusal(
                        "event_time_change_not_correctable",
                        f"repair_completed_at must stay {current.repair_completed_at} for {request_id}; a wrong repair time is exported as a RETIRED version of {request_id} followed by a new business ID.",
                        "repair_completed_at",
                    )
            else:
                if version != 1 or supersedes is not None:
                    raise Refusal(
                        "wrong_supersedes_version",
                        f"First receipt of {request_id} must be version 1 with supersedes_version null; got version {version} superseding {supersedes!r}.",
                        "supersedes_version",
                    )

            request = ReceivedInspectionRequest(
                row_key=f"{request_id}@v{version}",
                inspection_request_id=request_id,
                inspection_request_version=version,
                supersedes_version=supersedes,
                work_order_id=work_order,
                site_id=site,
                unit_id=unit,
                repair_completed_at=_canonical_instant(repaired),
                requested_date=visit_date.isoformat(),
                inspection_type=inspection_type,
                status=status,
            )
            candidate = cfg.model_dump()
            candidate["inspection_requests"][request.row_key] = request.model_dump()
            new_config = self._install(candidate)
            return _request_wire(new_config.inspection_requests[request.row_key])
        except Refusal as err:
            return _refusal_payload(err)

    @tool
    def export_inspection_report(
        self,
        status: Literal["ISSUED", "RETIRED"],
        report_id: Optional[str] = None,
        inspection_request_id: Optional[str] = None,
        inspection_request_version: Optional[int] = None,
        inspected_at: Optional[str] = None,
        result: Optional[Literal["PASS", "FAIL", "CONDITIONAL"]] = None,
        defect_codes: Optional[List[str]] = None,
        inspector_license: Optional[str] = None,
    ) -> dict:
        """Issue, correct, or retire one versioned inspection report to KestrelBuildings.

        Omit report_id to issue a new report against the current received REQUESTED request;
        site_id, unit_id and inspection_type are copied from that request version and inspected_at
        must fall between its repair_completed_at and the current instant. Supply report_id with
        status ISSUED to correct the current version of that report (version plus one, same binding
        and inspected_at), or with status RETIRED to export a terminal retirement version. A retired
        report ID never accepts a later version.

        Args:
            status: ISSUED to create or correct, RETIRED to export the terminal retirement version.
            report_id: Existing Keystone report ID to correct or retire; omit to allocate a new RPT-YYYY-NNNN.
            inspection_request_id: Received request ID being answered; required for a new report, must match the stored binding on a correction.
            inspection_request_version: Exact received request version being answered; required for a new report, must match the stored binding on a correction.
            inspected_at: ISO-8601 UTC inspection instant; required for a new report, must equal the stored instant if supplied on a correction, ignored for retirement.
            result: PASS, FAIL or CONDITIONAL; required for a new report or correction, not applied on retirement but still refused if outside that set.
            defect_codes: Zero or more distinct DOOR_TRACK, LEVELING, BRAKE, CONTROLLER, WIRING values, [] meaning no defects; PASS with defects and FAIL with [] are refused; required for a new report or correction, not applied on retirement.
            inspector_license: Signing license number; on a new report omit to use the sole ACTIVE credential valid on the America/New_York date of inspected_at; on a correction omit to keep the current signer.

        Returns:
            The exported report wire object with all thirteen keys (report_id, report_version, supersedes_version, inspection_request_id, inspection_request_version, site_id, unit_id, inspection_type, inspected_at, result, defect_codes, inspector_license, status); pass report_id and report_version to later corrections.
        """
        try:
            if not isinstance(status, str) or status not in REPORT_STATUSES:
                raise Refusal("unknown_status", f"status must be ISSUED or RETIRED; got {status!r}.", "status")
            # Every supplied closed-vocabulary argument is checked even on a path that ignores it,
            # so a value outside the declared set is always refused.
            if result is not None and _require_str(result, "result") not in RESULTS:
                raise Refusal("unknown_result", f"result must be PASS, FAIL or CONDITIONAL; got {result!r}.", "result")
            if defect_codes is not None:
                _normalize_defect_codes(defect_codes)
            if inspector_license is not None:
                _require_str(inspector_license, "inspector_license")
            if report_id is None:
                if status != "ISSUED":
                    raise Refusal("unknown_report", "status RETIRED needs the report_id of an existing report; omit report_id only to issue a new ISSUED report.", "report_id")
                if inspection_request_id is None:
                    raise Refusal("missing_argument", "inspection_request_id is required when issuing a new report.", "inspection_request_id")
                if inspection_request_version is None:
                    raise Refusal("missing_argument", "inspection_request_version is required when issuing a new report.", "inspection_request_version")
                if inspected_at is None:
                    raise Refusal("missing_argument", "inspected_at is required when issuing a new report.", "inspected_at")
                if result is None:
                    raise Refusal("missing_argument", "result is required when issuing a new report.", "result")
                if defect_codes is None:
                    raise Refusal("missing_argument", "defect_codes is required; send [] when no defects were found.", "defect_codes")
                return self._issue_new_report(
                    inspection_request_id,
                    inspection_request_version,
                    inspected_at,
                    result,
                    defect_codes,
                    inspector_license,
                )

            existing_id = _require_str(report_id, "report_id")
            if status == "RETIRED":
                return self._retire_report(existing_id)
            if result is None:
                raise Refusal("missing_argument", "result is required when correcting a report.", "result")
            if defect_codes is None:
                raise Refusal("missing_argument", "defect_codes is required when correcting a report; send [] when no defects were found.", "defect_codes")
            return self._correct_report(
                existing_id,
                inspection_request_id,
                inspection_request_version,
                inspected_at,
                result,
                defect_codes,
                inspector_license,
            )
        except Refusal as err:
            return _refusal_payload(err)

    @tool
    def list_inspection_requests(
        self,
        inspection_request_id: Optional[str] = None,
        status: Optional[Literal["REQUESTED", "WITHDRAWN", "RETIRED"]] = None,
        site_id: Optional[str] = None,
        unit_id: Optional[str] = None,
        inspection_type: Optional[Literal["REINSPECTION", "ANNUAL"]] = None,
        requested_date: Optional[str] = None,
        include_history: bool = False,
    ) -> dict:
        """Read received inspection requests with every stored wire value.

        By default one current row per business ID (the highest received version) is returned;
        include_history true returns every received version in ascending version order. Filters
        match exactly; an unknown status or inspection_type value is refused, while an unknown
        identifier or date filter returns an empty list.

        Args:
            inspection_request_id: Peer business ID; with include_history true returns all its received versions.
            status: REQUESTED, WITHDRAWN or RETIRED filter.
            site_id: Shared site code filter, e.g. S-0187.
            unit_id: Shared unit code filter, e.g. K-4412.
            inspection_type: REINSPECTION or ANNUAL filter.
            requested_date: Exact requested visit date filter, YYYY-MM-DD, read in America/New_York.
            include_history: true to include superseded versions instead of only the current one.

        Returns:
            {"requests": [ ... ]} where each row carries the ten wire keys with supersedes_version present (null on version 1); use inspection_request_id and inspection_request_version to issue a report.
        """
        try:
            if not isinstance(include_history, bool):
                raise Refusal("invalid_argument", "include_history must be true or false.", "include_history")
            for name, value in (
                ("inspection_request_id", inspection_request_id),
                ("status", status),
                ("site_id", site_id),
                ("unit_id", unit_id),
                ("inspection_type", inspection_type),
                ("requested_date", requested_date),
            ):
                if value is not None and not isinstance(value, str):
                    raise Refusal("invalid_argument", f"{name} must be a string; got {value!r}.", name)
            _require_enum(status, "status", REQUEST_STATUSES)
            _require_enum(inspection_type, "inspection_type", INSPECTION_TYPES)

            cfg = self.config
            if include_history:
                candidate_rows = sorted(
                    cfg.inspection_requests.values(),
                    key=lambda row: (row.inspection_request_id, row.inspection_request_version),
                )
            else:
                current = _current_rows(cfg.inspection_requests, "inspection_request_id", "inspection_request_version")
                candidate_rows = [current[key] for key in sorted(current)]

            selected = []
            for row in candidate_rows:
                if inspection_request_id is not None and row.inspection_request_id != inspection_request_id:
                    continue
                if status is not None and row.status != status:
                    continue
                if site_id is not None and row.site_id != site_id:
                    continue
                if unit_id is not None and row.unit_id != unit_id:
                    continue
                if inspection_type is not None and row.inspection_type != inspection_type:
                    continue
                if requested_date is not None and row.requested_date != requested_date:
                    continue
                selected.append(_request_wire(row))
            return {"requests": selected}
        except Refusal as err:
            return _refusal_payload(err)

    @tool
    def list_inspection_reports(
        self,
        report_id: Optional[str] = None,
        result: Optional[Literal["PASS", "FAIL", "CONDITIONAL"]] = None,
        defect_code: Optional[Literal["DOOR_TRACK", "LEVELING", "BRAKE", "CONTROLLER", "WIRING"]] = None,
        status: Optional[Literal["ISSUED", "RETIRED"]] = None,
        site_id: Optional[str] = None,
        unit_id: Optional[str] = None,
        inspection_request_id: Optional[str] = None,
        inspection_request_version: Optional[int] = None,
        include_history: bool = False,
    ) -> dict:
        """Read exported inspection reports with every stored wire value.

        By default one current row per report ID (the highest exported version) is returned;
        include_history true returns every exported version in ascending version order.
        defect_code matches reports whose defect_codes contain that value; an unknown result,
        defect_code or status value is refused, while an unknown identifier filter returns an
        empty list.

        Args:
            report_id: Keystone report ID; with include_history true returns all its versions.
            result: PASS, FAIL or CONDITIONAL filter.
            defect_code: DOOR_TRACK, LEVELING, BRAKE, CONTROLLER or WIRING; matches reports containing it.
            status: ISSUED or RETIRED filter.
            site_id: Shared site code filter.
            unit_id: Shared unit code filter.
            inspection_request_id: Answered request business ID filter.
            inspection_request_version: Answered request version filter.
            include_history: true to include superseded versions instead of only the current one.

        Returns:
            {"reports": [ ... ]} where each row carries the thirteen wire keys with supersedes_version present (null on version 1) and defect_codes always an array ([] for none); use report_id and report_version to correct or retire.
        """
        try:
            if not isinstance(include_history, bool):
                raise Refusal("invalid_argument", "include_history must be true or false.", "include_history")
            for name, value in (
                ("report_id", report_id),
                ("result", result),
                ("defect_code", defect_code),
                ("status", status),
                ("site_id", site_id),
                ("unit_id", unit_id),
                ("inspection_request_id", inspection_request_id),
            ):
                if value is not None and not isinstance(value, str):
                    raise Refusal("invalid_argument", f"{name} must be a string; got {value!r}.", name)
            if inspection_request_version is not None:
                _require_positive_int(inspection_request_version, "inspection_request_version")
            _require_enum(result, "result", RESULTS)
            _require_enum(defect_code, "defect_code", DEFECT_CODES)
            _require_enum(status, "status", REPORT_STATUSES)

            cfg = self.config
            if include_history:
                candidate_rows = sorted(
                    cfg.inspection_reports.values(),
                    key=lambda row: (row.report_id, row.report_version),
                )
            else:
                current = _current_rows(cfg.inspection_reports, "report_id", "report_version")
                candidate_rows = [current[key] for key in sorted(current)]

            selected = []
            for row in candidate_rows:
                if report_id is not None and row.report_id != report_id:
                    continue
                if result is not None and row.result != result:
                    continue
                if defect_code is not None and defect_code not in row.defect_codes:
                    continue
                if status is not None and row.status != status:
                    continue
                if site_id is not None and row.site_id != site_id:
                    continue
                if unit_id is not None and row.unit_id != unit_id:
                    continue
                if inspection_request_id is not None and row.inspection_request_id != inspection_request_id:
                    continue
                if inspection_request_version is not None and row.inspection_request_version != inspection_request_version:
                    continue
                selected.append(_report_wire(row))
            return {"reports": selected}
        except Refusal as err:
            return _refusal_payload(err)

    @tool
    def list_inspector_credentials(self, status: Optional[Literal["ACTIVE", "INACTIVE"]] = None) -> dict:
        """Read the local inspector roster used to sign reports.

        A credential can sign only when its status is ACTIVE and the America/New_York date of
        the inspection falls between issued_on and expires_on inclusive. An unknown status filter
        is refused.

        Args:
            status: ACTIVE or INACTIVE filter; omit for every roster row.

        Returns:
            {"credentials": [ ... ]} with license_number, inspector_name, status, issued_on and expires_on per row, sorted by license_number; pass license_number as inspector_license when signing a report.
        """
        try:
            if status is not None and not isinstance(status, str):
                raise Refusal("invalid_argument", f"status must be a string; got {status!r}.", "status")
            _require_enum(status, "status", ("ACTIVE", "INACTIVE"))
            rows = sorted(self.config.inspector_credentials.values(), key=lambda row: row.license_number)
            selected = []
            for row in rows:
                if status is not None and row.status != status:
                    continue
                selected.append(
                    {
                        "license_number": row.license_number,
                        "inspector_name": row.inspector_name,
                        "status": row.status,
                        "issued_on": row.issued_on,
                        "expires_on": row.expires_on,
                    }
                )
            return {"credentials": selected}
        except Refusal as err:
            return _refusal_payload(err)

    @tool
    def list_reference_locations(self, site_id: Optional[str] = None, unit_id: Optional[str] = None) -> dict:
        """Read the shared site/unit reference rows the inspection wire refers to.

        These rows are the only site_id/unit_id pairs accepted when an inspection request is
        imported. Unknown filters return an empty list.

        Args:
            site_id: Shared site code filter, e.g. S-0187.
            unit_id: Shared unit code filter, e.g. K-4412.

        Returns:
            {"locations": [ ... ]} with site_id, site_name, address, unit_id, unit_name and unit_type per row, sorted by unit_id.
        """
        try:
            for name, value in (("site_id", site_id), ("unit_id", unit_id)):
                if value is not None and not isinstance(value, str):
                    raise Refusal("invalid_argument", f"{name} must be a string; got {value!r}.", name)
            rows = sorted(self.config.reference_units.values(), key=lambda row: row.unit_id)
            selected = []
            for row in rows:
                if site_id is not None and row.site_id != site_id:
                    continue
                if unit_id is not None and row.unit_id != unit_id:
                    continue
                selected.append(
                    {
                        "site_id": row.site_id,
                        "site_name": row.site_name,
                        "address": row.address,
                        "unit_id": row.unit_id,
                        "unit_name": row.unit_name,
                        "unit_type": row.unit_type,
                    }
                )
            return {"locations": selected}
        except Refusal as err:
            return _refusal_payload(err)


DATABASE_SCHEMA = [
    ReceivedInspectionRequest,
    InspectionReport,
    InspectorCredential,
    RetirementRecord,
    ReferenceSiteUnit,
    MainModel,
]

TOOL_CLASS = KeystoneInspection
