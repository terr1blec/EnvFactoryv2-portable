"""KestrelBuildings — Kestrel City Department of Buildings elevator operating-permit workspace.

The permit officer receives inspection reports from KeystoneInspection, records
permit-status / next-action decisions against the local operating-permit registry, and
issues versioned compliance notices to MorrowProperty through the fixed wire contracts.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata is normally present
    from zoneinfo import ZoneInfo

    _EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _EASTERN = None


# --------------------------------------------------------------------------- vocabularies
PermitStatus = Literal["ACTIVE", "SUSPENDED", "REVOKED"]
NextAction = Literal["NONE", "REPAIR_REQUIRED", "REINSPECTION_REQUIRED", "STOP_OPERATION"]
ReportResult = Literal["PASS", "FAIL", "CONDITIONAL"]
InspectionType = Literal["REINSPECTION", "ANNUAL"]
DefectCode = Literal["DOOR_TRACK", "LEVELING", "BRAKE", "CONTROLLER", "WIRING"]
ReportStatus = Literal["ISSUED", "RETIRED"]
NoticeStatus = Literal["ISSUED", "RETIRED"]
ExportState = Literal["DRAFT", "EXPORTED"]
StaleReason = Literal["NONE", "NEW_DECISION", "REPORT_SUPERSEDED", "REPORT_RETIRED"]

PERMIT_STATUSES: Tuple[str, ...] = ("ACTIVE", "SUSPENDED", "REVOKED")
NEXT_ACTIONS: Tuple[str, ...] = ("NONE", "REPAIR_REQUIRED", "REINSPECTION_REQUIRED", "STOP_OPERATION")
REPORT_RESULTS: Tuple[str, ...] = ("PASS", "FAIL", "CONDITIONAL")
INSPECTION_TYPES: Tuple[str, ...] = ("REINSPECTION", "ANNUAL")
DEFECT_CODES: Tuple[str, ...] = ("DOOR_TRACK", "LEVELING", "BRAKE", "CONTROLLER", "WIRING")
REPORT_STATUSES: Tuple[str, ...] = ("ISSUED", "RETIRED")
NOTICE_STATUSES: Tuple[str, ...] = ("ISSUED", "RETIRED")
EXPORT_STATES: Tuple[str, ...] = ("DRAFT", "EXPORTED")
STALE_REASONS: Tuple[str, ...] = ("NONE", "NEW_DECISION", "REPORT_SUPERSEDED", "REPORT_RETIRED")

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# --------------------------------------------------------------------------- refusals
class _Refusal(Exception):
    """Internal signal carrying a native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


# --------------------------------------------------------------------------- time helpers
def _to_instant(value: str, field: str) -> datetime:
    if not isinstance(value, str) or value == "":
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an ISO 8601 UTC instant.", field)
    text = value.strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} value {value!r} is not an ISO 8601 instant such as 2026-07-23T14:25:00Z.",
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} value {value!r} must carry a UTC offset (for example a trailing Z).",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _eastern_offset_hours(utc_dt: datetime) -> int:
    """US Eastern offset (UTC-4 in DST, UTC-5 standard) without tzdata."""
    year = utc_dt.year
    march_first = datetime(year, 3, 1, tzinfo=timezone.utc)
    first_sunday_march = march_first + timedelta(days=(6 - march_first.weekday()) % 7)
    dst_start = first_sunday_march + timedelta(days=7, hours=7)
    november_first = datetime(year, 11, 1, tzinfo=timezone.utc)
    first_sunday_november = november_first + timedelta(days=(6 - november_first.weekday()) % 7)
    dst_end = first_sunday_november + timedelta(hours=6)
    return -4 if dst_start <= utc_dt < dst_end else -5


def _local_date_of(instant: datetime) -> date:
    utc_dt = instant.astimezone(timezone.utc)
    if _EASTERN is not None:
        return utc_dt.astimezone(_EASTERN).date()
    return (utc_dt + timedelta(hours=_eastern_offset_hours(utc_dt))).date()


def _require_date(value: str, field: str) -> str:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a calendar date formatted YYYY-MM-DD.", field)
    try:
        date.fromisoformat(value)
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} value {value!r} is not a real calendar date.", field)
    return value


def _date(value: str) -> date:
    return date.fromisoformat(value)


# --------------------------------------------------------------------------- argument helpers
def _require_str(value, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _require_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer >= {minimum}.", field)
    return value


def _require_choice(value, allowed: Tuple[str, ...], field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be one of {', '.join(allowed)}.", field)
    return value


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a boolean.", field)
    return value


def _require_defects(value, field: str = "defect_codes") -> List[str]:
    if not isinstance(value, list):
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a list of defect codes ([] means no defects; the key is still required).",
            field,
        )
    collected: List[str] = []
    for item in value:
        if not isinstance(item, str) or item not in DEFECT_CODES:
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"{field} entries must be one of {', '.join(DEFECT_CODES)}.",
                field,
            )
        if item in collected:
            raise _Refusal("DUPLICATE_DEFECT_CODE", f"{field} contains the duplicate code {item}.", field)
        collected.append(item)
    return collected


def _derive_finding(result: str, defect_codes: List[str], next_action: str) -> str:
    """Return the permit status implied by the finding; refusals keep the rule in one place."""
    if result == "PASS":
        if list(defect_codes):
            raise _Refusal(
                "INCONSISTENT_FINDING",
                "A PASS finding with non-empty defect_codes requires an explicit review; defect_codes must be [] when result is PASS.",
                "defect_codes",
            )
        if next_action != "NONE":
            raise _Refusal(
                "INCONSISTENT_FINDING",
                "A PASS finding with no defects requires next_action NONE.",
                "next_action",
            )
        return "ACTIVE"
    if result == "CONDITIONAL":
        if next_action != "REINSPECTION_REQUIRED":
            raise _Refusal(
                "INCONSISTENT_FINDING",
                "A CONDITIONAL finding requires next_action REINSPECTION_REQUIRED.",
                "next_action",
            )
        return "ACTIVE"
    if not list(defect_codes):
        raise _Refusal(
            "INCONSISTENT_FINDING",
            "A FAIL finding requires at least one defect code; [] means no defects.",
            "defect_codes",
        )
    if next_action not in ("REPAIR_REQUIRED", "STOP_OPERATION"):
        raise _Refusal(
            "INCONSISTENT_FINDING",
            "A FAIL finding requires next_action REPAIR_REQUIRED or STOP_OPERATION.",
            "next_action",
        )
    return "SUSPENDED"


# --------------------------------------------------------------------------- schema
class Site(BaseModel):
    site_id: str = Field(default="", description="Shared site identifier, S-0187 or S-0204.")
    name: str = Field(default="", description="Building name.")
    address: str = Field(default="", description="Street address of the building.")


class Unit(BaseModel):
    unit_id: str = Field(default="", description="Shared vertical-transportation unit identifier.")
    site_id: str = Field(default="", description="Site that contains the unit.")
    name: str = Field(default="", description="Unit display name, for example Hollis Tower Car 2.")
    unit_type: str = Field(default="", description="Conveyance type, for example passenger elevator.")


class OperatingPermit(BaseModel):
    permit_id: str = Field(default="", description="Permit business ID such as OP-2026-0118.")
    site_id: str = Field(default="", description="Site containing the permitted unit.")
    unit_id: str = Field(default="", description="Unit covered by the permit.")
    status: PermitStatus = Field(default="ACTIVE", description="ACTIVE, SUSPENDED or REVOKED.")
    valid_from: str = Field(default="", description="Calendar date validity begins, read in America/New_York.")
    valid_until: str = Field(default="", description="Calendar date validity ends, read in America/New_York.")


class InspectionReport(BaseModel):
    report_id: str = Field(default="", description="Report business ID such as RPT-2026-0192.")
    report_version: int = Field(default=1, ge=1, description="Positive business version; currentness is the highest version.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version of the same report_id, or null on v1."
    )
    inspection_request_id: str = Field(default="", description="Inspection request ID carried from the producer.")
    inspection_request_version: int = Field(default=1, ge=1, description="Version of the inspection request carried from the producer.")
    site_id: str = Field(default="", description="Shared site identifier of the inspected unit.")
    unit_id: str = Field(default="", description="Shared unit identifier; must belong to site_id.")
    inspection_type: InspectionType = Field(default="REINSPECTION", description="REINSPECTION or ANNUAL.")
    inspected_at: str = Field(default="", description="ISO 8601 UTC instant of inspection; the fixed event time.")
    result: ReportResult = Field(default="PASS", description="PASS, FAIL or CONDITIONAL.")
    defect_codes: List[DefectCode] = Field(
        default_factory=list, description="Zero or more defect codes; [] means no defects, not unknown."
    )
    inspector_license: str = Field(default="", description="Inspector license string such as OH-EI-20417.")
    status: ReportStatus = Field(default="ISSUED", description="ISSUED or RETIRED; RETIRED is terminal.")


class PermitDecision(BaseModel):
    decision_id: str = Field(default="", description="Local decision ID such as PD-2026-0042.")
    permit_id: str = Field(default="", description="Permit the decision changes.")
    report_id: str = Field(default="", description="Report ID used as evidence.")
    report_version: int = Field(default=1, ge=1, description="Exact report version used as evidence.")
    site_id: str = Field(default="", description="Site of the permit and report.")
    unit_id: str = Field(default="", description="Unit of the permit and report.")
    effective_date: str = Field(default="", description="Calendar date the decision takes effect, America/New_York.")
    next_action: NextAction = Field(default="NONE", description="Required next action for the building.")
    resulting_permit_status: PermitStatus = Field(default="ACTIVE", description="Permit status set by this decision.")
    decided_at: str = Field(default="", description="ISO 8601 UTC instant the decision was recorded.")
    is_current: bool = Field(default=True, description="True while latest for the permit and evidence is current ISSUED.")
    stale_reason: StaleReason = Field(default="NONE", description="Why the decision is no longer usable.")


class ComplianceNotice(BaseModel):
    notice_id: str = Field(default="", description="Notice business ID such as CN-2026-0075.")
    notice_version: int = Field(default=1, ge=1, description="Positive business version; increments by one.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version of the same notice_id, or null on v1."
    )
    site_id: str = Field(default="", description="Site covered by the notice.")
    unit_id: str = Field(default="", description="Unit covered by the notice.")
    report_id: str = Field(default="", description="Supporting inspection report ID.")
    report_version: int = Field(default=1, ge=1, description="Exact supporting inspection report version.")
    permit_id: str = Field(default="", description="Local permit row for the same unit.")
    permit_status: PermitStatus = Field(default="ACTIVE", description="Must equal the permit row status.")
    permit_expires_on: str = Field(default="", description="Equals the permit valid_until, America/New_York date.")
    effective_date: str = Field(default="", description="Calendar date the notice takes effect, America/New_York.")
    next_action: NextAction = Field(default="NONE", description="Required next action for the building.")
    status: NoticeStatus = Field(default="ISSUED", description="ISSUED or RETIRED.")
    export_state: ExportState = Field(default="DRAFT", description="Local DRAFT or EXPORTED marker; never on the wire.")
    decision_id: Optional[str] = Field(default=None, description="Local permit decision supplying the values; null on a retirement draft.")
    replaces_notice_id: Optional[str] = Field(default=None, description="Local link on a replacement v1 identifying the retired notice ID.")
    replaces_notice_version: Optional[int] = Field(default=None, ge=1, description="Local link on a replacement v1 identifying the old notice's RETIRED version.")


class RetirementLink(BaseModel):
    retirement_link_id: str = Field(default="", description="Local link ID such as RL-2026-0007.")
    retired_notice_id: str = Field(default="", description="Old notice business ID that was retired.")
    retired_notice_version: int = Field(default=1, ge=1, description="Terminal RETIRED version of the old notice ID.")
    replacement_notice_id: str = Field(default="", description="New notice business ID that replaces the retired ID.")
    replacement_notice_version: int = Field(default=1, ge=1, description="Replacement version, normally 1.")
    created_at: str = Field(default="", description="ISO 8601 UTC instant the link was created.")


def _default_sites() -> Dict[str, Site]:
    return {
        "S-0187": Site(site_id="S-0187", name="Hollis Tower", address="410 Kestrel Avenue"),
        "S-0204": Site(site_id="S-0204", name="Meridian Arcade", address="77 Kestrel Street"),
    }


def _default_units() -> Dict[str, Unit]:
    return {
        "K-4412": Unit(
            unit_id="K-4412",
            site_id="S-0187",
            name="Hollis Tower Car 2",
            unit_type="passenger elevator",
        ),
        "K-4501": Unit(
            unit_id="K-4501",
            site_id="S-0204",
            name="Meridian Arcade Car 1",
            unit_type="passenger elevator",
        ),
    }


def _default_permits() -> Dict[str, OperatingPermit]:
    return {
        "OP-2026-0118": OperatingPermit(
            permit_id="OP-2026-0118",
            site_id="S-0187",
            unit_id="K-4412",
            status="ACTIVE",
            valid_from="2026-01-15",
            valid_until="2027-01-14",
        )
    }


class KestrelBuildingsState(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current ISO 8601 UTC instant owned by the runtime; every tool stamps records with it.",
    )
    sites: Dict[str, Site] = Field(default_factory=_default_sites, description="Shared building reference rows.")
    units: Dict[str, Unit] = Field(default_factory=_default_units, description="Shared unit reference rows.")
    permits: Dict[str, OperatingPermit] = Field(
        default_factory=_default_permits, description="Local operating-permit registry keyed by permit_id."
    )
    reports: Dict[str, InspectionReport] = Field(
        default_factory=dict,
        description="Received inspection reports keyed by report_id and version.",
    )
    decisions: Dict[str, PermitDecision] = Field(
        default_factory=dict, description="Local permit decisions keyed by decision_id."
    )
    notices: Dict[str, ComplianceNotice] = Field(
        default_factory=dict, description="Compliance notices keyed by notice_id and version."
    )
    retirement_links: Dict[str, RetirementLink] = Field(
        default_factory=dict, description="Local audit links from a retired notice ID to its replacement."
    )
    decision_seq: int = Field(default=0, ge=0, description="Last issued permit-decision sequence number.")
    notice_seq: int = Field(default=0, ge=0, description="Last issued compliance-notice sequence number.")
    retirement_link_seq: int = Field(default=0, ge=0, description="Last issued retirement-link sequence number.")


# --------------------------------------------------------------------------- authoring policy
AUTHORING_POLICY = {
    "seed": [
        "/sites",
        "/units",
        "/permits",
        "/reports",
    ],
    "advance": [
        "/reports",
    ],
    "protected": [
        "/permits/*/valid_from",
        "/permits/*/valid_until",
        "/decisions",
        "/notices",
        "/retirement_links",
    ],
    "collections": {
        "/permits": {"key": "permit_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot check: reference links between authored records."""
    sites = after.get("sites") or {}
    units = after.get("units") or {}

    for unit_id, unit in units.items():
        if unit.get("site_id") not in sites:
            raise ValueError(
                f"unit {unit_id} field site_id: {unit.get('site_id')!r} is not a known site; "
                f"accepted site_ids are {sorted(sites)}."
            )

    permits = after.get("permits") or {}
    for permit_id, permit in permits.items():
        site_id = permit.get("site_id")
        unit_id = permit.get("unit_id")
        if site_id not in sites:
            raise ValueError(
                f"permit {permit_id} field site_id: {site_id!r} is not a known site; "
                f"accepted site_ids are {sorted(sites)}."
            )
        unit = units.get(unit_id)
        if unit is None:
            raise ValueError(
                f"permit {permit_id} field unit_id: {unit_id!r} is not a known unit; "
                f"accepted unit_ids are {sorted(units)}."
            )
        if unit.get("site_id") != site_id:
            raise ValueError(
                f"permit {permit_id} field site_id: unit {unit_id} belongs to site "
                f"{unit.get('site_id')!r}, so site_id must be {unit.get('site_id')!r} not {site_id!r}."
            )
        if str(permit.get("valid_from", "")) > str(permit.get("valid_until", "")):
            raise ValueError(
                f"permit {permit_id} field valid_from: {permit.get('valid_from')!r} is after valid_until "
                f"{permit.get('valid_until')!r}."
            )

    reports = after.get("reports") or {}
    seen = set()
    for key, report in reports.items():
        identity = (report.get("report_id"), report.get("report_version"))
        if identity in seen:
            raise ValueError(
                f"report {identity[0]} field report_version: version {identity[1]} appears more than once."
            )
        seen.add(identity)
        version = report.get("report_version")
        supersedes = report.get("supersedes_version")
        if version == 1 and supersedes is not None:
            raise ValueError(
                f"report {identity[0]} field supersedes_version: version 1 requires null, not {supersedes!r}."
            )
        if isinstance(version, int) and version > 1 and supersedes != version - 1:
            raise ValueError(
                f"report {identity[0]} field supersedes_version: version {version} requires "
                f"{version - 1}, not {supersedes!r}."
            )
        unit = units.get(report.get("unit_id"))
        if unit is None:
            raise ValueError(
                f"report {identity[0]} field unit_id: {report.get('unit_id')!r} is not a known unit; "
                f"accepted unit_ids are {sorted(units)}."
            )
        if unit.get("site_id") != report.get("site_id"):
            raise ValueError(
                f"report {identity[0]} field site_id: unit {report.get('unit_id')} belongs to site "
                f"{unit.get('site_id')!r}, so site_id must be {unit.get('site_id')!r} not {report.get('site_id')!r}."
            )

    notices = after.get("notices") or {}
    for notice_key, notice in notices.items():
        permit = permits.get(notice.get("permit_id"))
        if permit is None:
            raise ValueError(
                f"notice {notice.get('notice_id')} field permit_id: {notice.get('permit_id')!r} is not a "
                f"known permit; accepted permit_ids are {sorted(permits)}."
            )
        if permit.get("unit_id") != notice.get("unit_id") or permit.get("site_id") != notice.get("site_id"):
            raise ValueError(
                f"notice {notice.get('notice_id')} field unit_id: permit {permit.get('permit_id')} covers "
                f"{permit.get('site_id')}/{permit.get('unit_id')}, so the notice must use those values."
            )
        if (notice.get("report_id"), notice.get("report_version")) not in seen:
            raise ValueError(
                f"notice {notice.get('notice_id')} field report_id: report {notice.get('report_id')} v"
                f"{notice.get('report_version')} has not been received."
            )


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock hook: the department has no time-driven state transitions."""
    try:
        _to_instant(new_time, "current_time")
    except _Refusal as exc:
        raise ValueError(exc.message)
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


# --------------------------------------------------------------------------- environment
class KestrelBuildings:
    """Kestrel City Department of Buildings operating-permit workspace."""

    def __init__(self, config: dict):
        self.config = KestrelBuildingsState(**config)

    # ------------------------------------------------------------- internal helpers
    def _now(self) -> datetime:
        try:
            return _to_instant(self.config.current_time, "current_time")
        except _Refusal:
            return datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)

    def _today(self) -> date:
        return _local_date_of(self._now())

    @staticmethod
    def _report_key(report_id: str, version: int) -> str:
        return f"{report_id}|v{version}"

    @staticmethod
    def _notice_key(notice_id: str, version: int) -> str:
        return f"{notice_id}|v{version}"

    def _highest_report_version(self, report_id: str) -> Optional[int]:
        versions = [r.report_version for r in self.config.reports.values() if r.report_id == report_id]
        return max(versions) if versions else None

    def _current_report(self, report_id: str) -> Optional[InspectionReport]:
        highest = self._highest_report_version(report_id)
        if highest is None:
            return None
        return self.config.reports.get(self._report_key(report_id, highest))

    def _highest_notice_version(self, notice_id: str) -> Optional[int]:
        versions = [n.notice_version for n in self.config.notices.values() if n.notice_id == notice_id]
        return max(versions) if versions else None

    def _require_unit_site(self, site_id: str, unit_id: str) -> None:
        if site_id not in self.config.sites:
            raise _Refusal(
                "UNKNOWN_SITE",
                f"site_id {site_id!r} is not a known site; accepted site_ids are {sorted(self.config.sites)}.",
                "site_id",
            )
        unit = self.config.units.get(unit_id)
        if unit is None:
            raise _Refusal(
                "UNKNOWN_UNIT",
                f"unit_id {unit_id!r} is not a known unit; accepted unit_ids are {sorted(self.config.units)}.",
                "unit_id",
            )
        if unit.site_id != site_id:
            raise _Refusal(
                "UNIT_SITE_MISMATCH",
                f"unit_id {unit_id} belongs to site {unit.site_id}, so site_id must be {unit.site_id} not {site_id}.",
                "site_id",
            )

    def _is_expired(self, permit: OperatingPermit) -> bool:
        return _date(permit.valid_until) < self._today()

    def _permit_summary(self, permit: OperatingPermit) -> dict:
        return {
            "permit_id": permit.permit_id,
            "status": permit.status,
            "valid_from": permit.valid_from,
            "valid_until": permit.valid_until,
        }

    def _decision_out(self, decision: PermitDecision) -> dict:
        return {
            "decision_id": decision.decision_id,
            "permit_id": decision.permit_id,
            "report_id": decision.report_id,
            "report_version": decision.report_version,
            "site_id": decision.site_id,
            "unit_id": decision.unit_id,
            "effective_date": decision.effective_date,
            "next_action": decision.next_action,
            "resulting_permit_status": decision.resulting_permit_status,
            "decided_at": decision.decided_at,
            "is_current": decision.is_current,
            "stale_reason": decision.stale_reason,
        }

    def _notice_wire(self, notice: ComplianceNotice) -> dict:
        return {
            "notice_id": notice.notice_id,
            "notice_version": notice.notice_version,
            "supersedes_version": notice.supersedes_version,
            "site_id": notice.site_id,
            "unit_id": notice.unit_id,
            "report_id": notice.report_id,
            "report_version": notice.report_version,
            "permit_id": notice.permit_id,
            "permit_status": notice.permit_status,
            "permit_expires_on": notice.permit_expires_on,
            "effective_date": notice.effective_date,
            "next_action": notice.next_action,
            "status": notice.status,
        }

    def _draft_out(self, notice: ComplianceNotice) -> dict:
        out = self._notice_wire(notice)
        out["export_state"] = notice.export_state
        out["decision_id"] = notice.decision_id
        return out

    def _notice_row_out(self, notice: ComplianceNotice) -> dict:
        out = self._notice_wire(notice)
        out["export_state"] = notice.export_state
        return out

    def _require_usable_decision(self, decision: PermitDecision) -> Tuple[PermitDecision, OperatingPermit, InspectionReport]:
        if not decision.is_current or decision.stale_reason != "NONE":
            raise _Refusal(
                "DECISION_NOT_CURRENT",
                f"permit decision {decision.decision_id} is not current (stale_reason {decision.stale_reason}); "
                "record a new permit decision from the current ISSUED inspection report.",
                "decision_id",
            )
        permit = self.config.permits.get(decision.permit_id)
        if permit is None:
            raise _Refusal(
                "PERMIT_NOT_FOUND",
                f"permit_id {decision.permit_id!r} referenced by decision {decision.decision_id} is not in the registry.",
                "permit_id",
            )
        report = self.config.reports.get(self._report_key(decision.report_id, decision.report_version))
        if report is None:
            raise _Refusal(
                "REPORT_NOT_RECEIVED",
                f"inspection report {decision.report_id} v{decision.report_version} has not been received.",
                "report_id",
            )
        if report.status != "ISSUED":
            raise _Refusal(
                "REPORT_RETIRED",
                f"inspection report {decision.report_id} v{decision.report_version} is RETIRED and cannot support a notice.",
                "report_version",
            )
        current = self._current_report(decision.report_id)
        if current is None or current.report_version != decision.report_version:
            raise _Refusal(
                "REPORT_NOT_CURRENT",
                f"inspection report {decision.report_id} v{decision.report_version} has been superseded; "
                f"record a new decision from v{current.report_version if current else '?'}.",
                "report_version",
            )
        if report.site_id != permit.site_id or report.unit_id != permit.unit_id:
            raise _Refusal(
                "UNIT_MISMATCH",
                f"inspection report {decision.report_id} covers {report.site_id}/{report.unit_id} but permit "
                f"{permit.permit_id} covers {permit.site_id}/{permit.unit_id}.",
                "report_id",
            )
        if decision.site_id != permit.site_id or decision.unit_id != permit.unit_id:
            raise _Refusal(
                "UNIT_MISMATCH",
                f"decision {decision.decision_id} covers {decision.site_id}/{decision.unit_id} but permit "
                f"{permit.permit_id} covers {permit.site_id}/{permit.unit_id}.",
                "permit_id",
            )
        return decision, permit, report

    def _check_effective_date(self, effective_date: str, report: InspectionReport) -> str:
        report_local = _local_date_of(_to_instant(report.inspected_at, "inspected_at"))
        today = self._today()
        effective = _date(_require_date(effective_date, "effective_date"))
        if effective < report_local or effective > today:
            raise _Refusal(
                "INVALID_EFFECTIVE_DATE",
                f"effective_date {effective_date} must fall between the supporting report's local date "
                f"{report_local.isoformat()} and the current local date {today.isoformat()}.",
                "effective_date",
            )
        return effective_date

    def _next_decision_id(self) -> Tuple[str, int]:
        year = self._now().year
        taken = set(self.config.decisions)
        seq = self.config.decision_seq + 1
        while f"PD-{year}-{seq:04d}" in taken:
            seq += 1
        return f"PD-{year}-{seq:04d}", seq

    def _next_notice_id(self) -> Tuple[str, int]:
        year = self._now().year
        taken = {n.notice_id for n in self.config.notices.values()}
        seq = self.config.notice_seq + 1
        while f"CN-{year}-{seq:04d}" in taken:
            seq += 1
        return f"CN-{year}-{seq:04d}", seq

    def _next_retirement_link_id(self) -> Tuple[str, int]:
        year = self._now().year
        taken = set(self.config.retirement_links)
        seq = self.config.retirement_link_seq + 1
        while f"RL-{year}-{seq:04d}" in taken:
            seq += 1
        return f"RL-{year}-{seq:04d}", seq

    # =========================================================== receive inspection reports
    @tool
    def import_inspection_report(
        self,
        report_id: str,
        report_version: int,
        supersedes_version: Optional[int],
        inspection_request_id: str,
        inspection_request_version: int,
        site_id: str,
        unit_id: str,
        inspection_type: str,
        inspected_at: str,
        result: str,
        defect_codes: list,
        inspector_license: str,
        status: str,
    ) -> dict:
        """Receive a KeystoneInspection inspection report and hold it as received; only stored reports can support a permit decision.

        Args:
            report_id: Report business ID such as RPT-2026-0192.
            report_version: Positive business version; currentness is the highest version for the ID.
            supersedes_version: The immediately prior version for v>1, or None on v1; the only nullable wire field.
            inspection_request_id: Inspection request ID carried from the producer; not verified locally.
            inspection_request_version: Version of the inspection request carried from the producer.
            site_id: Shared site identifier, S-0187 or S-0204.
            unit_id: Shared unit identifier; must belong to site_id.
            inspection_type: REINSPECTION or ANNUAL.
            inspected_at: ISO 8601 UTC inspection instant; must not be after the current time.
            result: PASS, FAIL or CONDITIONAL.
            defect_codes: List of DOOR_TRACK, LEVELING, BRAKE, CONTROLLER, WIRING; [] means no defects and the key is required.
            inspector_license: Inspector license string such as OH-EI-20417.
            status: ISSUED or RETIRED; RETIRED is terminal for that report ID.

        Returns:
            The stored report with all thirteen wire keys unchanged, or an error envelope with code DUPLICATE_IMPORT,
            VERSION_CONFLICT, PREDECESSOR_MISMATCH, RETIRED_TERMINAL, FUTURE_EVENT, UNKNOWN_SITE, UNKNOWN_UNIT or
            UNIT_SITE_MISMATCH when nothing is written.
        """
        try:
            return self._import_inspection_report(
                report_id,
                report_version,
                supersedes_version,
                inspection_request_id,
                inspection_request_version,
                site_id,
                unit_id,
                inspection_type,
                inspected_at,
                result,
                defect_codes,
                inspector_license,
                status,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _import_inspection_report(
        self,
        report_id,
        report_version,
        supersedes_version,
        inspection_request_id,
        inspection_request_version,
        site_id,
        unit_id,
        inspection_type,
        inspected_at,
        result,
        defect_codes,
        inspector_license,
        status,
    ) -> dict:
        report_id = _require_str(report_id, "report_id")
        report_version = _require_int(report_version, "report_version", minimum=1)
        if supersedes_version is not None:
            supersedes_version = _require_int(supersedes_version, "supersedes_version", minimum=1)
        inspection_request_id = _require_str(inspection_request_id, "inspection_request_id")
        inspection_request_version = _require_int(
            inspection_request_version, "inspection_request_version", minimum=1
        )
        site_id = _require_str(site_id, "site_id")
        unit_id = _require_str(unit_id, "unit_id")
        inspection_type = _require_choice(inspection_type, INSPECTION_TYPES, "inspection_type")
        result = _require_choice(result, REPORT_RESULTS, "result")
        status = _require_choice(status, REPORT_STATUSES, "status")
        inspector_license = _require_str(inspector_license, "inspector_license")
        checked_defects = _require_defects(defect_codes)
        inspected = _to_instant(inspected_at, "inspected_at")
        if inspected > self._now():
            raise _Refusal(
                "FUTURE_EVENT",
                f"inspected_at {inspected_at} is after current_time {self.config.current_time}; "
                "an inspection cannot be received before it happens.",
                "inspected_at",
            )

        if report_version == 1:
            if supersedes_version is not None:
                raise _Refusal(
                    "PREDECESSOR_MISMATCH",
                    f"report_version 1 of {report_id} requires supersedes_version null, not {supersedes_version}.",
                    "supersedes_version",
                )
        elif supersedes_version != report_version - 1:
            raise _Refusal(
                "PREDECESSOR_MISMATCH",
                f"report_version {report_version} of {report_id} requires supersedes_version "
                f"{report_version - 1}, not {supersedes_version!r}.",
                "supersedes_version",
            )

        self._require_unit_site(site_id, unit_id)

        key = self._report_key(report_id, report_version)
        existing = self.config.reports.get(key)
        if existing is not None:
            same = (
                existing.report_id == report_id
                and existing.report_version == report_version
                and existing.supersedes_version == supersedes_version
                and existing.inspection_request_id == inspection_request_id
                and existing.inspection_request_version == inspection_request_version
                and existing.site_id == site_id
                and existing.unit_id == unit_id
                and existing.inspection_type == inspection_type
                and existing.inspected_at == inspected_at
                and existing.result == result
                and list(existing.defect_codes) == list(checked_defects)
                and existing.inspector_license == inspector_license
                and existing.status == status
            )
            if same:
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"Inspection report {report_id} v{report_version} has already been received.",
                    "report_version",
                )
            raise _Refusal(
                "VERSION_CONFLICT",
                f"Inspection report {report_id} v{report_version} has already been received with different "
                "values; send a higher report_version instead.",
                "report_version",
            )

        highest = self._highest_report_version(report_id)
        if highest is not None:
            top = self.config.reports.get(self._report_key(report_id, highest))
            if top is not None and top.status == "RETIRED":
                raise _Refusal(
                    "RETIRED_TERMINAL",
                    f"Inspection report {report_id} v{highest} is RETIRED and retirement is terminal; no later "
                    f"version of {report_id} can be received. The producer must issue a new report_id.",
                    "status",
                )

        record = InspectionReport(
            report_id=report_id,
            report_version=report_version,
            supersedes_version=supersedes_version,
            inspection_request_id=inspection_request_id,
            inspection_request_version=inspection_request_version,
            site_id=site_id,
            unit_id=unit_id,
            inspection_type=inspection_type,
            inspected_at=inspected_at,
            result=result,
            defect_codes=checked_defects,
            inspector_license=inspector_license,
            status=status,
        )

        self.config.reports[key] = record
        self._refresh_report_dependents(report_id, report_version, status)
        return self._report_wire(record)

    def _refresh_report_dependents(self, report_id: str, report_version: int, status: str) -> None:
        for decision in self.config.decisions.values():
            if not decision.is_current or decision.report_id != report_id:
                continue
            if status == "RETIRED":
                if decision.report_version <= report_version:
                    decision.is_current = False
                    decision.stale_reason = "REPORT_RETIRED"
            elif decision.report_version < report_version:
                decision.is_current = False
                decision.stale_reason = "REPORT_SUPERSEDED"

    @staticmethod
    def _report_wire(report: InspectionReport) -> dict:
        return {
            "report_id": report.report_id,
            "report_version": report.report_version,
            "supersedes_version": report.supersedes_version,
            "inspection_request_id": report.inspection_request_id,
            "inspection_request_version": report.inspection_request_version,
            "site_id": report.site_id,
            "unit_id": report.unit_id,
            "inspection_type": report.inspection_type,
            "inspected_at": report.inspected_at,
            "result": report.result,
            "defect_codes": list(report.defect_codes),
            "inspector_license": report.inspector_license,
            "status": report.status,
        }

    @tool
    def list_inspection_reports(
        self,
        report_id: Optional[str] = None,
        report_version: Optional[int] = None,
        site_id: Optional[str] = None,
        unit_id: Optional[str] = None,
        status: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """Read received inspection reports with every wire value, including superseded versions.

        Args:
            report_id: Optional report business ID filter.
            report_version: Optional exact version filter; combine with report_id for historical readback.
            site_id: Optional site filter.
            unit_id: Optional unit filter.
            status: Optional ISSUED or RETIRED filter.
            current_only: When True, return only the highest report_version for each report_id.

        Returns:
            An object with reports (each carrying the thirteen wire keys unchanged, newest version last per report_id)
            and count; use report_id plus report_version from a row when recording a permit decision.
        """
        try:
            wanted_id = None if report_id is None else _require_str(report_id, "report_id")
            wanted_version = (
                None if report_version is None else _require_int(report_version, "report_version", minimum=1)
            )
            wanted_site = None if site_id is None else _require_str(site_id, "site_id")
            wanted_unit = None if unit_id is None else _require_str(unit_id, "unit_id")
            wanted_status = None if status is None else _require_choice(status, REPORT_STATUSES, "status")
            only_current = _require_bool(current_only, "current_only")
        except _Refusal as exc:
            return exc.envelope()

        rows = []
        for report in self.config.reports.values():
            if wanted_id is not None and report.report_id != wanted_id:
                continue
            if wanted_version is not None and report.report_version != wanted_version:
                continue
            if wanted_site is not None and report.site_id != wanted_site:
                continue
            if wanted_unit is not None and report.unit_id != wanted_unit:
                continue
            if wanted_status is not None and report.status != wanted_status:
                continue
            if only_current and report.report_version != self._highest_report_version(report.report_id):
                continue
            rows.append(report)
        rows.sort(key=lambda item: (item.report_id, item.report_version))
        return {"reports": [self._report_wire(item) for item in rows], "count": len(rows)}

    # =============================================================== operating permits
    @tool
    def list_operating_permits(
        self,
        permit_id: Optional[str] = None,
        site_id: Optional[str] = None,
        unit_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Read the local operating-permit registry with the site and unit descriptions joined in.

        Args:
            permit_id: Optional permit business ID filter such as OP-2026-0118.
            site_id: Optional site filter.
            unit_id: Optional unit filter.
            status: Optional ACTIVE, SUSPENDED or REVOKED filter.

        Returns:
            An object with permits (permit_id, site_id, unit_id, status, valid_from, valid_until, site_name,
            site_address, unit_name, unit_type, is_expired computed against the current local date) and count.
        """
        try:
            wanted_permit = None if permit_id is None else _require_str(permit_id, "permit_id")
            wanted_site = None if site_id is None else _require_str(site_id, "site_id")
            wanted_unit = None if unit_id is None else _require_str(unit_id, "unit_id")
            wanted_status = None if status is None else _require_choice(status, PERMIT_STATUSES, "status")
        except _Refusal as exc:
            return exc.envelope()

        rows = []
        for permit in self.config.permits.values():
            if wanted_permit is not None and permit.permit_id != wanted_permit:
                continue
            if wanted_site is not None and permit.site_id != wanted_site:
                continue
            if wanted_unit is not None and permit.unit_id != wanted_unit:
                continue
            if wanted_status is not None and permit.status != wanted_status:
                continue
            site = self.config.sites.get(permit.site_id)
            unit = self.config.units.get(permit.unit_id)
            rows.append(
                {
                    "permit_id": permit.permit_id,
                    "site_id": permit.site_id,
                    "unit_id": permit.unit_id,
                    "status": permit.status,
                    "valid_from": permit.valid_from,
                    "valid_until": permit.valid_until,
                    "site_name": site.name if site else "",
                    "site_address": site.address if site else "",
                    "unit_name": unit.name if unit else "",
                    "unit_type": unit.unit_type if unit else "",
                    "is_expired": self._is_expired(permit),
                }
            )
        rows.sort(key=lambda item: item["permit_id"])
        return {"permits": rows, "count": len(rows)}

    # ==================================================================== decisions
    @tool
    def record_permit_decision(
        self,
        permit_id: str,
        report_id: str,
        report_version: int,
        effective_date: str,
        next_action: str,
    ) -> dict:
        """Record the officer's permit-status and next-action decision from a current ISSUED report; the only path that changes permit status.

        Args:
            permit_id: Permit row to update, from list_operating_permits.
            report_id: Current report ID used as evidence, from list_inspection_reports or import_inspection_report.
            report_version: Exact current report version used as evidence.
            effective_date: Date the decision takes effect, formatted YYYY-MM-DD and read in America/New_York; it must fall between the report's local date and the current local date.
            next_action: NONE, REPAIR_REQUIRED, REINSPECTION_REQUIRED or STOP_OPERATION; allowed values follow the report result and defect codes.

        Returns:
            An object with decision (decision_id and the recorded fields, is_current true) and permit (permit_id, status,
            valid_from, valid_until). Use decision_id with create_compliance_notice_draft; refusals write nothing.
        """
        try:
            return self._record_permit_decision(permit_id, report_id, report_version, effective_date, next_action)
        except _Refusal as exc:
            return exc.envelope()

    def _record_permit_decision(self, permit_id, report_id, report_version, effective_date, next_action) -> dict:
        permit_id = _require_str(permit_id, "permit_id")
        report_id = _require_str(report_id, "report_id")
        report_version = _require_int(report_version, "report_version", minimum=1)
        effective_date = _require_date(effective_date, "effective_date")
        next_action = _require_choice(next_action, NEXT_ACTIONS, "next_action")

        permit = self.config.permits.get(permit_id)
        if permit is None:
            raise _Refusal(
                "PERMIT_NOT_FOUND",
                f"permit_id {permit_id!r} is not in the operating-permit registry; "
                f"known permit_ids are {sorted(self.config.permits)}.",
                "permit_id",
            )
        if permit.status == "REVOKED":
            raise _Refusal(
                "PERMIT_REVOKED",
                f"permit {permit_id} is REVOKED; an inspection report cannot reinstate a revoked operating permit.",
                "permit_id",
            )

        report = self.config.reports.get(self._report_key(report_id, report_version))
        if report is None:
            raise _Refusal(
                "REPORT_NOT_RECEIVED",
                f"inspection report {report_id} v{report_version} has not been received.",
                "report_id",
            )
        if report.status != "ISSUED":
            raise _Refusal(
                "REPORT_RETIRED",
                f"inspection report {report_id} v{report_version} is RETIRED and cannot support a new permit decision.",
                "report_version",
            )
        current = self._current_report(report_id)
        if current is None or current.report_version != report_version:
            raise _Refusal(
                "REPORT_NOT_CURRENT",
                f"inspection report {report_id} v{report_version} is not the current version "
                f"(current is v{current.report_version if current else '?'}); record the decision from the current version.",
                "report_version",
            )
        if report.site_id != permit.site_id or report.unit_id != permit.unit_id:
            raise _Refusal(
                "UNIT_MISMATCH",
                f"inspection report {report_id} covers {report.site_id}/{report.unit_id} but permit "
                f"{permit_id} covers {permit.site_id}/{permit.unit_id}.",
                "report_id",
            )
        if _to_instant(report.inspected_at, "inspected_at") > self._now():
            raise _Refusal(
                "FUTURE_EVENT",
                f"inspected_at {report.inspected_at} is after current_time {self.config.current_time}.",
                "report_id",
            )
        self._check_effective_date(effective_date, report)
        resulting_status = _derive_finding(report.result, list(report.defect_codes), next_action)

        if resulting_status == "ACTIVE" and self._is_expired(permit):
            raise _Refusal(
                "PERMIT_LAPSED",
                f"permit {permit_id} expired on {permit.valid_until}; an ACTIVE permit status cannot be "
                "recorded for a lapsed permit.",
                "permit_id",
            )

        decision_id, seq = self._next_decision_id()
        decision = PermitDecision(
            decision_id=decision_id,
            permit_id=permit_id,
            report_id=report_id,
            report_version=report_version,
            site_id=permit.site_id,
            unit_id=permit.unit_id,
            effective_date=effective_date,
            next_action=next_action,
            resulting_permit_status=resulting_status,
            decided_at=self.config.current_time,
            is_current=True,
            stale_reason="NONE",
        )

        for other in self.config.decisions.values():
            if other.permit_id == permit_id and other.is_current:
                other.is_current = False
                other.stale_reason = "NEW_DECISION"
        permit.status = resulting_status
        self.config.decision_seq = seq
        self.config.decisions[decision_id] = decision
        return {"decision": self._decision_out(decision), "permit": self._permit_summary(permit)}

    @tool
    def list_permit_decisions(
        self,
        permit_id: Optional[str] = None,
        report_id: Optional[str] = None,
        is_current: Optional[bool] = None,
        stale_reason: Optional[str] = None,
    ) -> dict:
        """Read recorded permit decisions and whether each is current or stale.

        Args:
            permit_id: Optional permit filter.
            report_id: Optional supporting report filter.
            is_current: Optional currentness filter.
            stale_reason: Optional NONE, NEW_DECISION, REPORT_SUPERSEDED or REPORT_RETIRED filter.

        Returns:
            An object with decisions (decision_id, permit_id, report_id, report_version, site_id, unit_id,
            effective_date, next_action, resulting_permit_status, decided_at, is_current, stale_reason) and count;
            use a current decision_id with create_compliance_notice_draft.
        """
        try:
            wanted_permit = None if permit_id is None else _require_str(permit_id, "permit_id")
            wanted_report = None if report_id is None else _require_str(report_id, "report_id")
            wanted_current = None if is_current is None else _require_bool(is_current, "is_current")
            wanted_reason = None if stale_reason is None else _require_choice(stale_reason, STALE_REASONS, "stale_reason")
        except _Refusal as exc:
            return exc.envelope()

        rows = []
        for decision in self.config.decisions.values():
            if wanted_permit is not None and decision.permit_id != wanted_permit:
                continue
            if wanted_report is not None and decision.report_id != wanted_report:
                continue
            if wanted_current is not None and decision.is_current != wanted_current:
                continue
            if wanted_reason is not None and decision.stale_reason != wanted_reason:
                continue
            rows.append(self._decision_out(decision))
        rows.sort(key=lambda item: (item["decided_at"], item["decision_id"]))
        return {"decisions": rows, "count": len(rows)}

    # ====================================================================== notices
    @tool
    def create_compliance_notice_draft(self, decision_id: str) -> dict:
        """Materialize a new v1 compliance-notice draft from a current permit decision; the draft stays local until exported.

        Args:
            decision_id: Current decision from list_permit_decisions whose report is still the current ISSUED version.

        Returns:
            The full draft: the thirteen wire fields plus export_state DRAFT and decision_id. Pass notice_id and
            notice_version to update_notice_draft, discard_notice_draft or export_compliance_notice.
        """
        try:
            return self._create_compliance_notice_draft(decision_id)
        except _Refusal as exc:
            return exc.envelope()

    def _create_compliance_notice_draft(self, decision_id) -> dict:
        decision_id = _require_str(decision_id, "decision_id")
        decision = self.config.decisions.get(decision_id)
        if decision is None:
            raise _Refusal(
                "DECISION_NOT_FOUND",
                f"decision_id {decision_id!r} is not a recorded permit decision; "
                f"known decision_ids are {sorted(self.config.decisions)}.",
                "decision_id",
            )
        usable, permit, _report = self._require_usable_decision(decision)
        for existing in self.config.notices.values():
            if existing.decision_id == decision_id:
                raise _Refusal(
                    "DECISION_ALREADY_NOTICED",
                    f"decision {decision_id} already supports notice {existing.notice_id} v{existing.notice_version}; "
                    "record a new permit decision for a further notice.",
                    "decision_id",
                )
        notice_id, seq = self._next_notice_id()
        draft = ComplianceNotice(
            notice_id=notice_id,
            notice_version=1,
            supersedes_version=None,
            site_id=usable.site_id,
            unit_id=usable.unit_id,
            report_id=usable.report_id,
            report_version=usable.report_version,
            permit_id=permit.permit_id,
            permit_status=permit.status,
            permit_expires_on=permit.valid_until,
            effective_date=usable.effective_date,
            next_action=usable.next_action,
            status="ISSUED",
            export_state="DRAFT",
            decision_id=decision_id,
            replaces_notice_id=None,
            replaces_notice_version=None,
        )
        self.config.notice_seq = seq
        self.config.notices[self._notice_key(notice_id, 1)] = draft
        return self._draft_out(draft)

    @tool
    def update_notice_draft(
        self,
        notice_id: str,
        notice_version: int,
        site_id: Optional[str] = None,
        unit_id: Optional[str] = None,
        report_id: Optional[str] = None,
        report_version: Optional[int] = None,
        permit_id: Optional[str] = None,
        permit_status: Optional[str] = None,
        permit_expires_on: Optional[str] = None,
        effective_date: Optional[str] = None,
        next_action: Optional[str] = None,
    ) -> dict:
        """Correct an unsent compliance-notice draft so known-wrong values are never transmitted.

        Args:
            notice_id: Draft notice business ID.
            notice_version: Draft version to edit.
            site_id: Optional corrected site ID.
            unit_id: Optional corrected unit ID.
            report_id: Optional corrected supporting report ID.
            report_version: Optional corrected supporting report version.
            permit_id: Optional corrected permit ID; it must resolve to a permit for the same site and unit.
            permit_status: Optional ACTIVE, SUSPENDED or REVOKED; it must equal the permit row status.
            permit_expires_on: Optional corrected expiry date, YYYY-MM-DD; it must equal the permit valid_until.
            effective_date: Optional corrected effective date, YYYY-MM-DD, read in America/New_York.
            next_action: Optional NONE, REPAIR_REQUIRED, REINSPECTION_REQUIRED or STOP_OPERATION.

        Returns:
            The corrected draft: the thirteen wire fields plus export_state DRAFT and decision_id. The linked current
            decision is realigned to the corrected values; refusals write nothing.
        """
        try:
            return self._update_notice_draft(
                notice_id,
                notice_version,
                site_id,
                unit_id,
                report_id,
                report_version,
                permit_id,
                permit_status,
                permit_expires_on,
                effective_date,
                next_action,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _update_notice_draft(
        self,
        notice_id,
        notice_version,
        site_id,
        unit_id,
        report_id,
        report_version,
        permit_id,
        permit_status,
        permit_expires_on,
        effective_date,
        next_action,
    ) -> dict:
        notice_id = _require_str(notice_id, "notice_id")
        notice_version = _require_int(notice_version, "notice_version", minimum=1)
        draft = self.config.notices.get(self._notice_key(notice_id, notice_version))
        if draft is None:
            raise _Refusal(
                "NOTICE_NOT_FOUND",
                f"compliance notice {notice_id} v{notice_version} does not exist.",
                "notice_version",
            )
        if draft.export_state != "DRAFT":
            raise _Refusal(
                "NOTICE_IMMUTABLE",
                f"compliance notice {notice_id} v{notice_version} has already been exported and cannot be edited; "
                "use revise_compliance_notice or replace_compliance_notice.",
                "notice_version",
            )
        if draft.status != "ISSUED":
            raise _Refusal(
                "NOTICE_IMMUTABLE",
                f"compliance notice {notice_id} v{notice_version} is a RETIRED retirement record and cannot be edited.",
                "status",
            )
        if not draft.decision_id:
            raise _Refusal(
                "DECISION_NOT_FOUND",
                f"compliance notice {notice_id} v{notice_version} has no linked permit decision.",
                "notice_version",
            )
        decision = self.config.decisions.get(draft.decision_id)
        if decision is None:
            raise _Refusal(
                "DECISION_NOT_FOUND",
                f"permit decision {draft.decision_id} linked to notice {notice_id} v{notice_version} does not exist.",
                "notice_version",
            )
        self._require_usable_decision(decision)

        candidate = self._notice_wire(draft)
        supplied = False
        if site_id is not None:
            candidate["site_id"] = _require_str(site_id, "site_id")
            supplied = True
        if unit_id is not None:
            candidate["unit_id"] = _require_str(unit_id, "unit_id")
            supplied = True
        if report_id is not None:
            candidate["report_id"] = _require_str(report_id, "report_id")
            supplied = True
        if report_version is not None:
            candidate["report_version"] = _require_int(report_version, "report_version", minimum=1)
            supplied = True
        if permit_id is not None:
            candidate["permit_id"] = _require_str(permit_id, "permit_id")
            supplied = True
        if permit_status is not None:
            candidate["permit_status"] = _require_choice(permit_status, PERMIT_STATUSES, "permit_status")
            supplied = True
        if permit_expires_on is not None:
            candidate["permit_expires_on"] = _require_date(permit_expires_on, "permit_expires_on")
            supplied = True
        if effective_date is not None:
            candidate["effective_date"] = _require_date(effective_date, "effective_date")
            supplied = True
        if next_action is not None:
            candidate["next_action"] = _require_choice(next_action, NEXT_ACTIONS, "next_action")
            supplied = True
        if not supplied:
            raise _Refusal(
                "NO_EDIT_FIELDS",
                "At least one editable notice field must be supplied: site_id, unit_id, report_id, report_version, "
                "permit_id, permit_status, permit_expires_on, effective_date or next_action.",
                None,
            )

        self._require_unit_site(candidate["site_id"], candidate["unit_id"])
        permit = self.config.permits.get(candidate["permit_id"])
        if permit is None:
            raise _Refusal(
                "PERMIT_NOT_FOUND",
                f"permit_id {candidate['permit_id']!r} is not in the operating-permit registry; "
                f"known permit_ids are {sorted(self.config.permits)}.",
                "permit_id",
            )
        if permit.site_id != candidate["site_id"] or permit.unit_id != candidate["unit_id"]:
            raise _Refusal(
                "UNIT_MISMATCH",
                f"permit {permit.permit_id} covers {permit.site_id}/{permit.unit_id}, so the notice cannot cover "
                f"{candidate['site_id']}/{candidate['unit_id']}.",
                "permit_id",
            )
        if candidate["permit_status"] != permit.status:
            raise _Refusal(
                "PERMIT_STATUS_MISMATCH",
                f"permit_status must equal the registry value {permit.status} for permit {permit.permit_id}.",
                "permit_status",
            )
        if candidate["permit_expires_on"] != permit.valid_until:
            raise _Refusal(
                "PERMIT_EXPIRY_MISMATCH",
                f"permit_expires_on must equal permit {permit.permit_id} valid_until {permit.valid_until}.",
                "permit_expires_on",
            )

        report = self.config.reports.get(self._report_key(candidate["report_id"], candidate["report_version"]))
        if report is None:
            raise _Refusal(
                "REPORT_NOT_RECEIVED",
                f"inspection report {candidate['report_id']} v{candidate['report_version']} has not been received.",
                "report_id",
            )
        if report.status != "ISSUED":
            raise _Refusal(
                "REPORT_RETIRED",
                f"inspection report {report.report_id} v{report.report_version} is RETIRED and cannot support a notice.",
                "report_version",
            )
        current = self._current_report(report.report_id)
        if current is None or current.report_version != report.report_version:
            raise _Refusal(
                "REPORT_NOT_CURRENT",
                f"inspection report {report.report_id} v{report.report_version} is not the current version "
                f"(current is v{current.report_version if current else '?'}).",
                "report_version",
            )
        if report.site_id != candidate["site_id"] or report.unit_id != candidate["unit_id"]:
            raise _Refusal(
                "UNIT_MISMATCH",
                f"inspection report {report.report_id} covers {report.site_id}/{report.unit_id}, so the notice "
                f"cannot cover {candidate['site_id']}/{candidate['unit_id']}.",
                "report_id",
            )
        self._check_effective_date(candidate["effective_date"], report)
        _derive_finding(report.result, list(report.defect_codes), candidate["next_action"])
        if candidate["permit_status"] == "ACTIVE" and _date(candidate["permit_expires_on"]) < _date(candidate["effective_date"]):
            raise _Refusal(
                "INVALID_PERMIT_EXPIRY",
                f"permit_expires_on {candidate['permit_expires_on']} precedes effective_date "
                f"{candidate['effective_date']} for an ACTIVE permit.",
                "permit_expires_on",
            )

        draft.site_id = candidate["site_id"]
        draft.unit_id = candidate["unit_id"]
        draft.report_id = candidate["report_id"]
        draft.report_version = candidate["report_version"]
        draft.permit_id = candidate["permit_id"]
        draft.permit_status = candidate["permit_status"]
        draft.permit_expires_on = candidate["permit_expires_on"]
        draft.effective_date = candidate["effective_date"]
        draft.next_action = candidate["next_action"]

        decision.permit_id = candidate["permit_id"]
        decision.site_id = candidate["site_id"]
        decision.unit_id = candidate["unit_id"]
        decision.report_id = candidate["report_id"]
        decision.report_version = candidate["report_version"]
        decision.effective_date = candidate["effective_date"]
        decision.next_action = candidate["next_action"]
        decision.resulting_permit_status = candidate["permit_status"]
        return self._draft_out(draft)

    @tool
    def discard_notice_draft(self, notice_id: str, notice_version: int) -> dict:
        """Void an unsent compliance-notice draft without creating any wire record and release its notice ID.

        Args:
            notice_id: Draft notice business ID.
            notice_version: Draft version to discard.

        Returns:
            An object with discarded true, notice_id and notice_version. The permit row and any permit decision are
            left unchanged; a missing or already exported version is refused and writes nothing.
        """
        try:
            notice_id = _require_str(notice_id, "notice_id")
            notice_version = _require_int(notice_version, "notice_version", minimum=1)
            key = self._notice_key(notice_id, notice_version)
            draft = self.config.notices.get(key)
            if draft is None:
                raise _Refusal(
                    "NOTICE_NOT_FOUND",
                    f"compliance notice {notice_id} v{notice_version} does not exist.",
                    "notice_version",
                )
            if draft.export_state != "DRAFT":
                raise _Refusal(
                    "NOTICE_IMMUTABLE",
                    f"compliance notice {notice_id} v{notice_version} has already been exported and cannot be discarded; "
                    "use revise_compliance_notice or replace_compliance_notice.",
                    "notice_version",
                )
            del self.config.notices[key]
            return {"discarded": True, "notice_id": notice_id, "notice_version": notice_version}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def export_compliance_notice(self, notice_id: str, notice_version: int) -> dict:
        """Send a prepared compliance-notice draft to MorrowProperty through the fixed wire contract; the only producing edge for compliance notices.

        Args:
            notice_id: Draft notice business ID.
            notice_version: Exact draft version to export; it must be the highest version for the ID.

        Returns:
            Exactly the thirteen compliance-notice wire keys (notice_id, notice_version, supersedes_version, site_id,
            unit_id, report_id, report_version, permit_id, permit_status, permit_expires_on, effective_date,
            next_action, status). Ownership passes only when MorrowProperty imports it.
        """
        try:
            return self._export_compliance_notice(notice_id, notice_version)
        except _Refusal as exc:
            return exc.envelope()

    def _export_compliance_notice(self, notice_id, notice_version) -> dict:
        notice_id = _require_str(notice_id, "notice_id")
        notice_version = _require_int(notice_version, "notice_version", minimum=1)
        notice = self.config.notices.get(self._notice_key(notice_id, notice_version))
        if notice is None:
            raise _Refusal(
                "NOTICE_NOT_FOUND",
                f"compliance notice {notice_id} v{notice_version} does not exist.",
                "notice_version",
            )
        if notice.export_state != "DRAFT":
            raise _Refusal(
                "ALREADY_EXPORTED",
                f"compliance notice {notice_id} v{notice_version} has already been exported; export the next draft version.",
                "notice_version",
            )
        highest = self._highest_notice_version(notice_id)
        if highest != notice_version:
            raise _Refusal(
                "NOT_CURRENT_VERSION",
                f"compliance notice {notice_id} v{notice_version} is not the highest version (v{highest}); "
                "export the latest draft.",
                "notice_version",
            )

        if notice_version == 1:
            if notice.supersedes_version is not None:
                raise _Refusal(
                    "PREDECESSOR_MISMATCH",
                    f"notice_version 1 of {notice_id} requires supersedes_version null.",
                    "supersedes_version",
                )
        else:
            if notice.supersedes_version != notice_version - 1:
                raise _Refusal(
                    "PREDECESSOR_MISMATCH",
                    f"notice_version {notice_version} of {notice_id} requires supersedes_version {notice_version - 1}.",
                    "supersedes_version",
                )
            prior = self.config.notices.get(self._notice_key(notice_id, notice_version - 1))
            if prior is None or prior.export_state != "EXPORTED":
                raise _Refusal(
                    "PRIOR_VERSION_NOT_EXPORTED",
                    f"compliance notice {notice_id} v{notice_version - 1} has not been exported; export it first.",
                    "notice_version",
                )

        if notice.status == "ISSUED":
            if not notice.decision_id:
                raise _Refusal(
                    "DECISION_NOT_FOUND",
                    f"compliance notice {notice_id} v{notice_version} has no linked permit decision.",
                    "notice_version",
                )
            decision = self.config.decisions.get(notice.decision_id)
            if decision is None:
                raise _Refusal(
                    "DECISION_NOT_FOUND",
                    f"permit decision {notice.decision_id} linked to notice {notice_id} v{notice_version} does not exist.",
                    "notice_version",
                )
            usable, permit, report = self._require_usable_decision(decision)
            if (
                notice.site_id != usable.site_id
                or notice.unit_id != usable.unit_id
                or notice.report_id != usable.report_id
                or notice.report_version != usable.report_version
                or notice.permit_id != usable.permit_id
            ):
                raise _Refusal(
                    "DECISION_MISMATCH",
                    f"compliance notice {notice_id} v{notice_version} does not match its supporting decision "
                    f"{usable.decision_id}; update the draft so site, unit, permit and report reference agree.",
                    "notice_id",
                )
            if notice.permit_status != permit.status:
                raise _Refusal(
                    "PERMIT_STATUS_MISMATCH",
                    f"permit_status must equal the registry value {permit.status} for permit {permit.permit_id}.",
                    "permit_status",
                )
            if notice.permit_expires_on != permit.valid_until:
                raise _Refusal(
                    "PERMIT_EXPIRY_MISMATCH",
                    f"permit_expires_on must equal permit {permit.permit_id} valid_until {permit.valid_until}.",
                    "permit_expires_on",
                )
            self._check_effective_date(notice.effective_date, report)
            _derive_finding(report.result, list(report.defect_codes), notice.next_action)
            if notice.permit_status == "ACTIVE" and _date(notice.permit_expires_on) < _date(notice.effective_date):
                raise _Refusal(
                    "INVALID_PERMIT_EXPIRY",
                    f"permit_expires_on {notice.permit_expires_on} precedes effective_date {notice.effective_date} "
                    "for an ACTIVE permit.",
                    "permit_expires_on",
                )

        if notice.replaces_notice_id and notice.replaces_notice_version:
            retired = self.config.notices.get(
                self._notice_key(notice.replaces_notice_id, notice.replaces_notice_version)
            )
            if retired is None or retired.export_state != "EXPORTED" or retired.status != "RETIRED":
                raise _Refusal(
                    "RETIREMENT_NOT_EXPORTED",
                    f"the RETIRED version of compliance notice {notice.replaces_notice_id} has not been exported; "
                    "export it before the replacement notice.",
                    "notice_version",
                )

        notice.export_state = "EXPORTED"
        return self._notice_wire(notice)

    @tool
    def revise_compliance_notice(self, notice_id: str, decision_id: str) -> dict:
        """Create a higher-version draft of an exported notice for a descriptive or permit-status correction that keeps the same evidence reference.

        Args:
            notice_id: Exported notice business ID to revise; its highest version must be exported with status ISSUED.
            decision_id: Current decision supplying the corrected permit status, effective date and next action.

        Returns:
            The new draft: the thirteen wire fields plus export_state DRAFT and decision_id, with notice_version one
            higher than the exported version. Export it with export_compliance_notice; refusals write nothing.
        """
        try:
            return self._revise_compliance_notice(notice_id, decision_id)
        except _Refusal as exc:
            return exc.envelope()

    def _revise_compliance_notice(self, notice_id, decision_id) -> dict:
        notice_id = _require_str(notice_id, "notice_id")
        decision_id = _require_str(decision_id, "decision_id")
        highest = self._highest_notice_version(notice_id)
        if highest is None:
            raise _Refusal(
                "NOTICE_NOT_FOUND",
                f"compliance notice {notice_id!r} does not exist.",
                "notice_id",
            )
        top = self.config.notices[self._notice_key(notice_id, highest)]
        if top.export_state != "EXPORTED":
            raise _Refusal(
                "NOT_EXPORTED",
                f"compliance notice {notice_id} v{highest} has not been exported; export it before revising.",
                "notice_id",
            )
        if top.status != "ISSUED":
            raise _Refusal(
                "NOTICE_RETIRED",
                f"compliance notice {notice_id} v{highest} is RETIRED and retirement is terminal; issue a new "
                "compliance notice instead.",
                "notice_id",
            )
        decision = self.config.decisions.get(decision_id)
        if decision is None:
            raise _Refusal(
                "DECISION_NOT_FOUND",
                f"decision_id {decision_id!r} is not a recorded permit decision; "
                f"known decision_ids are {sorted(self.config.decisions)}.",
                "decision_id",
            )
        usable, permit, _report = self._require_usable_decision(decision)
        if (
            usable.site_id,
            usable.unit_id,
            usable.report_id,
            usable.report_version,
            usable.permit_id,
        ) != (
            top.site_id,
            top.unit_id,
            top.report_id,
            top.report_version,
            top.permit_id,
        ):
            raise _Refusal(
                "REPLACEMENT_REQUIRED",
                f"decision {decision_id} changes the site, unit, permit or supporting inspection report reference of "
                f"notice {notice_id}; use replace_compliance_notice instead.",
                "decision_id",
            )
        for existing in self.config.notices.values():
            if existing.decision_id == decision_id:
                raise _Refusal(
                    "DECISION_ALREADY_NOTICED",
                    f"decision {decision_id} already supports notice {existing.notice_id} v{existing.notice_version}; "
                    "record a new permit decision for this revision.",
                    "decision_id",
                )
        self._check_effective_date(usable.effective_date, _report)
        if permit.status == "ACTIVE" and _date(permit.valid_until) < _date(usable.effective_date):
            raise _Refusal(
                "INVALID_PERMIT_EXPIRY",
                f"permit_expires_on {permit.valid_until} precedes effective_date {usable.effective_date} "
                "for an ACTIVE permit.",
                "permit_expires_on",
            )

        draft = ComplianceNotice(
            notice_id=notice_id,
            notice_version=highest + 1,
            supersedes_version=highest,
            site_id=top.site_id,
            unit_id=top.unit_id,
            report_id=top.report_id,
            report_version=top.report_version,
            permit_id=top.permit_id,
            permit_status=permit.status,
            permit_expires_on=permit.valid_until,
            effective_date=usable.effective_date,
            next_action=usable.next_action,
            status="ISSUED",
            export_state="DRAFT",
            decision_id=decision_id,
            replaces_notice_id=None,
            replaces_notice_version=None,
        )
        self.config.notices[self._notice_key(notice_id, highest + 1)] = draft
        return self._draft_out(draft)

    @tool
    def replace_compliance_notice(self, retired_notice_id: str, decision_id: str) -> dict:
        """Retire an exported notice terminally and prepare its replacement under a new notice ID when site, unit, permit or the report reference changes.

        Args:
            retired_notice_id: Exported notice business ID to retire; its highest version must be exported with status ISSUED.
            decision_id: Current decision supplying the replacement notice values, including the new reference.

        Returns:
            An object with retired_notice_id, retired_notice_version, replacement_notice_id, replacement_notice_version
            and retirement_link_id. Both drafts are local; export the RETIRED version before the replacement v1.
        """
        try:
            return self._replace_compliance_notice(retired_notice_id, decision_id)
        except _Refusal as exc:
            return exc.envelope()

    def _replace_compliance_notice(self, retired_notice_id, decision_id) -> dict:
        retired_notice_id = _require_str(retired_notice_id, "retired_notice_id")
        decision_id = _require_str(decision_id, "decision_id")
        highest = self._highest_notice_version(retired_notice_id)
        if highest is None:
            raise _Refusal(
                "NOTICE_NOT_FOUND",
                f"compliance notice {retired_notice_id!r} does not exist.",
                "retired_notice_id",
            )
        top = self.config.notices[self._notice_key(retired_notice_id, highest)]
        if top.export_state != "EXPORTED":
            raise _Refusal(
                "NOT_EXPORTED",
                f"compliance notice {retired_notice_id} v{highest} has not been exported; export it before retiring it.",
                "retired_notice_id",
            )
        if top.status != "ISSUED":
            raise _Refusal(
                "NOTICE_RETIRED",
                f"compliance notice {retired_notice_id} v{highest} is already RETIRED and retirement is terminal.",
                "retired_notice_id",
            )
        decision = self.config.decisions.get(decision_id)
        if decision is None:
            raise _Refusal(
                "DECISION_NOT_FOUND",
                f"decision_id {decision_id!r} is not a recorded permit decision; "
                f"known decision_ids are {sorted(self.config.decisions)}.",
                "decision_id",
            )
        usable, permit, report = self._require_usable_decision(decision)
        for existing in self.config.notices.values():
            if existing.decision_id == decision_id:
                raise _Refusal(
                    "DECISION_ALREADY_NOTICED",
                    f"decision {decision_id} already supports notice {existing.notice_id} v{existing.notice_version}; "
                    "record a new permit decision for the replacement notice.",
                    "decision_id",
                )
        self._check_effective_date(usable.effective_date, report)
        if permit.status == "ACTIVE" and _date(permit.valid_until) < _date(usable.effective_date):
            raise _Refusal(
                "INVALID_PERMIT_EXPIRY",
                f"permit_expires_on {permit.valid_until} precedes effective_date {usable.effective_date} "
                "for an ACTIVE permit.",
                "permit_expires_on",
            )

        retirement_version = highest + 1
        retirement = ComplianceNotice(
            notice_id=retired_notice_id,
            notice_version=retirement_version,
            supersedes_version=highest,
            site_id=top.site_id,
            unit_id=top.unit_id,
            report_id=top.report_id,
            report_version=top.report_version,
            permit_id=top.permit_id,
            permit_status=top.permit_status,
            permit_expires_on=top.permit_expires_on,
            effective_date=top.effective_date,
            next_action=top.next_action,
            status="RETIRED",
            export_state="DRAFT",
            decision_id=None,
            replaces_notice_id=None,
            replaces_notice_version=None,
        )
        replacement_id, notice_seq = self._next_notice_id()
        replacement = ComplianceNotice(
            notice_id=replacement_id,
            notice_version=1,
            supersedes_version=None,
            site_id=usable.site_id,
            unit_id=usable.unit_id,
            report_id=usable.report_id,
            report_version=usable.report_version,
            permit_id=permit.permit_id,
            permit_status=permit.status,
            permit_expires_on=permit.valid_until,
            effective_date=usable.effective_date,
            next_action=usable.next_action,
            status="ISSUED",
            export_state="DRAFT",
            decision_id=decision_id,
            replaces_notice_id=retired_notice_id,
            replaces_notice_version=retirement_version,
        )
        link_id, link_seq = self._next_retirement_link_id()
        link = RetirementLink(
            retirement_link_id=link_id,
            retired_notice_id=retired_notice_id,
            retired_notice_version=retirement_version,
            replacement_notice_id=replacement_id,
            replacement_notice_version=1,
            created_at=self.config.current_time,
        )

        self.config.notice_seq = notice_seq
        self.config.retirement_link_seq = link_seq
        self.config.notices[self._notice_key(retired_notice_id, retirement_version)] = retirement
        self.config.notices[self._notice_key(replacement_id, 1)] = replacement
        self.config.retirement_links[link_id] = link
        return {
            "retired_notice_id": retired_notice_id,
            "retired_notice_version": retirement_version,
            "replacement_notice_id": replacement_id,
            "replacement_notice_version": 1,
            "retirement_link_id": link_id,
        }

    @tool
    def list_compliance_notices(
        self,
        notice_id: Optional[str] = None,
        notice_version: Optional[int] = None,
        site_id: Optional[str] = None,
        unit_id: Optional[str] = None,
        report_id: Optional[str] = None,
        status: Optional[str] = None,
        export_state: Optional[str] = None,
    ) -> dict:
        """Read compliance-notice drafts and exported notices with every wire field, including superseded and retired versions.

        Args:
            notice_id: Optional notice business ID filter.
            notice_version: Optional exact version filter; combine with notice_id for historical readback.
            site_id: Optional site filter.
            unit_id: Optional unit filter.
            report_id: Optional supporting report ID filter.
            status: Optional ISSUED or RETIRED filter.
            export_state: Optional DRAFT or EXPORTED filter.

        Returns:
            An object with notices (the thirteen wire keys unchanged plus export_state DRAFT or EXPORTED) and count;
            use notice_id and notice_version to export, revise or discard a draft.
        """
        try:
            wanted_id = None if notice_id is None else _require_str(notice_id, "notice_id")
            wanted_version = (
                None if notice_version is None else _require_int(notice_version, "notice_version", minimum=1)
            )
            wanted_site = None if site_id is None else _require_str(site_id, "site_id")
            wanted_unit = None if unit_id is None else _require_str(unit_id, "unit_id")
            wanted_report = None if report_id is None else _require_str(report_id, "report_id")
            wanted_status = None if status is None else _require_choice(status, NOTICE_STATUSES, "status")
            wanted_export = None if export_state is None else _require_choice(export_state, EXPORT_STATES, "export_state")
        except _Refusal as exc:
            return exc.envelope()

        rows = []
        for notice in self.config.notices.values():
            if wanted_id is not None and notice.notice_id != wanted_id:
                continue
            if wanted_version is not None and notice.notice_version != wanted_version:
                continue
            if wanted_site is not None and notice.site_id != wanted_site:
                continue
            if wanted_unit is not None and notice.unit_id != wanted_unit:
                continue
            if wanted_report is not None and notice.report_id != wanted_report:
                continue
            if wanted_status is not None and notice.status != wanted_status:
                continue
            if wanted_export is not None and notice.export_state != wanted_export:
                continue
            rows.append(self._notice_row_out(notice))
        rows.sort(key=lambda item: (item["notice_id"], item["notice_version"]))
        return {"notices": rows, "count": len(rows)}


DATABASE_SCHEMA = [
    Site,
    Unit,
    OperatingPermit,
    InspectionReport,
    PermitDecision,
    ComplianceNotice,
    RetirementLink,
    KestrelBuildingsState,
]

TOOL_CLASS = KestrelBuildings
