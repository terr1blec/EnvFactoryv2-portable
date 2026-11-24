"""City of Greenville commercial organics program desk for the 2026-27 cycle."""

import calendar
import math
import re
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Tuple
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

NY_TZ = ZoneInfo("America/New_York")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ONE_DECIMAL = Decimal("0.1")

DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]


# --------------------------------------------------------------------------- #
# Refusals
# --------------------------------------------------------------------------- #
class _ToolError(Exception):
    """Controlled refusal returned to the caller as the shared error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None,
                 blockers: Optional[List[str]] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.blockers = blockers

    def to_response(self) -> dict:
        body = {"code": self.code, "message": self.message}
        if self.field is not None:
            body["field"] = self.field
        if self.blockers:
            body["blockers"] = list(self.blockers)
        return {"error": body}


# --------------------------------------------------------------------------- #
# Scalar helpers
# --------------------------------------------------------------------------- #
def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as exc:
        raise _ToolError("INVALID_STATE_TIME",
                         f"current_time {value!r} is not an ISO-8601 instant.") from exc
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def _require_str(value, field_name: str) -> str:
    if not isinstance(value, str) or value == "":
        raise _ToolError("INVALID_ARGUMENT", f"{field_name} must be a non-empty string.", field_name)
    return value


def _optional_str(value, field_name: str) -> Optional[str]:
    if value is None:
        return None
    return _require_str(value, field_name)


def _require_int(value, field_name: str, minimum: Optional[int] = None,
                 maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError("INVALID_ARGUMENT", f"{field_name} must be an integer.", field_name)
    if minimum is not None and value < minimum:
        raise _ToolError("INVALID_ARGUMENT", f"{field_name} must be at least {minimum}.", field_name)
    if maximum is not None and value > maximum:
        raise _ToolError("INVALID_ARGUMENT", f"{field_name} must be at most {maximum}.", field_name)
    return value


def _optional_int(value, field_name: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _require_int(value, field_name, minimum=minimum)


def _require_bool(value, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise _ToolError("INVALID_ARGUMENT", f"{field_name} must be true or false.", field_name)
    return value


def _require_date(value, field_name: str) -> date:
    text = _require_str(value, field_name)
    if not _DATE_RE.match(text):
        raise _ToolError("INVALID_ARGUMENT",
                         f"{field_name} must be a calendar date in YYYY-MM-DD format.", field_name)
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise _ToolError("INVALID_ARGUMENT",
                         f"{field_name} is not a valid calendar date: {text!r}.", field_name) from exc


def _optional_date(value, field_name: str) -> Optional[date]:
    if value is None:
        return None
    return _require_date(value, field_name)


def _require_number(value, field_name: str, places: int = 1,
                    maximum: Optional[Decimal] = None) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _ToolError("INVALID_ARGUMENT", f"{field_name} must be a number.", field_name)
    if isinstance(value, float) and not math.isfinite(value):
        raise _ToolError("INVALID_ARGUMENT", f"{field_name} must be a finite number.", field_name)
    amount = Decimal(str(value))
    step = Decimal(1).scaleb(-places)
    if amount != amount.quantize(step):
        raise _ToolError("INVALID_ARGUMENT",
                         f"{field_name} must have at most {places} decimal place(s).", field_name)
    if amount < 0:
        raise _ToolError("INVALID_ARGUMENT", f"{field_name} must be 0 or greater.", field_name)
    if maximum is not None and amount > maximum:
        raise _ToolError("INVALID_ARGUMENT", f"{field_name} must be at most {maximum}.", field_name)
    return amount


def _require_pct(value, field_name: str) -> Decimal:
    return _require_number(value, field_name, places=1, maximum=Decimal("100"))


def _pct(numerator: int, denominator: int) -> Decimal:
    if denominator == 0:
        return Decimal("0")
    return (Decimal(numerator) * Decimal(100)) / Decimal(denominator)


def _display_pct(value: Optional[Decimal]) -> Optional[float]:
    if value is None:
        return None
    return float(value.quantize(_ONE_DECIMAL, rounding=ROUND_HALF_UP))


def _covers(enrolled_from: str, enrolled_to: Optional[str], period: "ProgramPeriod") -> bool:
    if enrolled_from > period.period_start:
        return False
    if enrolled_to is not None and enrolled_to < period.period_end:
        return False
    return True


def _due_date(period_end: date, day: int) -> date:
    year = period_end.year
    month = period_end.month + 1
    if month == 13:
        year += 1
        month = 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day, last_day))


# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #
class ProgramParticipant(BaseModel):
    participant_id: str = Field(description="Business participant identifier, e.g. BG-0142.")
    legal_name: str = Field(description="Legal display name, e.g. Bellwood Grocers.")
    participant_type: Literal["COMMERCIAL_GROCERY"] = Field(
        description="Participant category registered by the city program desk.")
    agreement_id: str = Field(description="Participant agreement supplying reconciliation terms.")
    enrolled_from: str = Field(description="First program enrollment calendar date (America/New_York).")
    enrolled_to: Optional[str] = Field(
        default=None, description="Last program enrollment calendar date, or null when open-ended.")
    program_status: Literal["ACTIVE", "INACTIVE"] = Field(
        default="ACTIVE", description="INACTIVE blocks new determinations until set back to ACTIVE.")


class EnrolledSite(BaseModel):
    site_id: str = Field(description="Shared store site identifier, e.g. SITE-BG-0142.")
    participant_id: str = Field(description="Participant owning the site enrollment.")
    enrolled_from: str = Field(description="First calendar date the site is enrolled in the city program.")
    enrolled_to: Optional[str] = Field(
        default=None, description="Last enrolled calendar date, or null when open-ended.")
    active: bool = Field(default=True, description="False blocks new determinations for the site.")


class ParticipantAgreement(BaseModel):
    agreement_id: str = Field(description="Agreement identifier, e.g. FR-2026-0142.")
    participant_id: str = Field(description="Participant bound by the agreement.")
    effective_from: str = Field(description="First calendar date the terms apply.")
    effective_to: str = Field(description="Last calendar date the terms apply.")
    contamination_limit_pct: float = Field(
        ge=0.0, le=100.0, description="Rejected-share limit in percent, 0.0-100.0 to one decimal.")
    weight_tolerance_pct: float = Field(
        ge=0.0, le=100.0, description="Allowed overage of reported pounds over facility intake, one decimal.")
    report_due_day: int = Field(
        ge=1, le=31, description="Day of the following month by which both report families are due.")
    credit_basis: Literal["DELIVERED_ACCEPTED_LB"] = Field(
        default="DELIVERED_ACCEPTED_LB", description="Fixed credit basis for this agreement.")


class HaulerContract(BaseModel):
    hauler_id: str = Field(description="City organics contract identifier used on tonnage wires, e.g. RRH-2026.")
    legal_name: str = Field(description="Hauler legal display name, e.g. ReedyRiver Hauling.")
    effective_from: str = Field(description="First calendar date the city contract applies.")
    effective_to: str = Field(description="Last calendar date the city contract applies.")
    status: Literal["ACTIVE", "INACTIVE"] = Field(
        default="ACTIVE", description="INACTIVE blocks new tonnage report imports.")


class ProgramFacility(BaseModel):
    facility_id: str = Field(description="Facility identifier, e.g. FAC-BCC-01.")
    display_name: str = Field(description="Facility display name, e.g. Brushy Creek Compost Facility.")
    permit_ref: str = Field(description="State permit reference for recognition only; confers no authority.")
    active: bool = Field(default=True, description="True when the facility is available for program intake and reporting.")


class ProgramPeriod(BaseModel):
    label: str = Field(description="Program month label, e.g. 2026-07.")
    period_start: str = Field(description="First calendar date of the program month, inclusive.")
    period_end: str = Field(description="Inclusive last calendar date of the program month.")
    reports_due_on: str = Field(description="Calendar date by which both report families are due.")


class ReceivedTonnageReportVersion(BaseModel):
    tonnage_report_id: str = Field(description="Tonnage report business identifier.")
    version: int = Field(ge=1, description="Version integer starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null at version 1, otherwise the immediately preceding version.")
    hauler_id: str = Field(description="City hauler contract identifier, e.g. RRH-2026.")
    participant_id: str = Field(description="Participant identifier, e.g. BG-0142.")
    site_id: str = Field(description="Shared site identifier, e.g. SITE-BG-0142.")
    period_start: str = Field(description="First calendar date of the reported program month.")
    period_end: str = Field(description="Inclusive last calendar date of the reported program month.")
    delivered_weight_lb: int = Field(ge=0, description="Truck-scale accepted pounds net of tare.")
    rejected_weight_lb: int = Field(ge=0, description="Rejected pounds; never credited.")
    delivery_count: int = Field(ge=0, description="Number of deliveries reported for the site-month.")
    destination_facility_id: str = Field(description="Facility receiving the loads, e.g. FAC-BCC-01.")
    received_at: str = Field(description="Instant the city stored this version.")


class ReceivedThroughputReportVersion(BaseModel):
    throughput_report_id: str = Field(description="Throughput report business identifier.")
    version: int = Field(ge=1, description="Version integer starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null at version 1, otherwise the immediately preceding version.")
    facility_id: str = Field(description="Facility identifier, e.g. FAC-BCC-01.")
    period_start: str = Field(description="First calendar date of the reported program month.")
    period_end: str = Field(description="Inclusive last calendar date of the reported program month.")
    intake_weight_lb: int = Field(ge=0, description="Facility platform-scale intake pounds for the month.")
    rejected_weight_lb: int = Field(ge=0, description="Facility rejected pounds for the month; not credited.")
    product_volume_cu_yd: float = Field(ge=0.0, description="Screened product volume in cubic yards, one decimal.")
    batch_count: int = Field(ge=0, description="Number of batches represented by the monthly report.")
    received_at: str = Field(description="Instant the city stored this version.")


DeterminationStatus = Literal["ELIGIBLE", "CREDIT_ADJUSTED", "SUSPENDED"]
DeterminationReason = Literal["CONTAMINATION_EXCESS", "TONNAGE_MISMATCH", "MISSING_REPORT"]


class ParticipationDeterminationVersion(BaseModel):
    determination_id: str = Field(description="Determination business identifier.")
    version: int = Field(ge=1, description="Version integer starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null at version 1, otherwise the immediately preceding version.")
    participant_id: str = Field(description="Participant identifier, e.g. BG-0142.")
    site_id: str = Field(description="Site identifier for the site-month determination.")
    period_start: str = Field(description="First calendar date of the determined program month.")
    period_end: str = Field(description="Inclusive last calendar date of the determined program month.")
    tonnage_report_version: int = Field(ge=1, description="Exact current tonnage report version cited.")
    throughput_report_version: Optional[int] = Field(
        default=None,
        description="Exact current throughput report version cited, or null only for SUSPENDED/MISSING_REPORT.")
    credited_weight_lb: int = Field(ge=0, description="Credited integer pounds; rejected pounds never included.")
    status: DeterminationStatus = Field(description="ELIGIBLE, CREDIT_ADJUSTED or SUSPENDED.")
    reason_code: Optional[DeterminationReason] = Field(
        default=None, description="Null only for ELIGIBLE.")
    issued_at: str = Field(description="Instant the city exported this version.")


class DeterminationBasis(BaseModel):
    """Local snapshot of the terms and enrollment a determination version was computed from."""

    contamination_limit_pct: float
    weight_tolerance_pct: float
    participant_program_status: Literal["ACTIVE", "INACTIVE"]
    participant_enrolled_from: str
    participant_enrolled_to: Optional[str] = None
    site_active: bool
    site_enrolled_from: str
    site_enrolled_to: Optional[str] = None
    status: DeterminationStatus
    reason_code: Optional[DeterminationReason] = None
    credited_weight_lb: int


def _opening_participants() -> Dict[str, ProgramParticipant]:
    return {
        "BG-0142": ProgramParticipant(
            participant_id="BG-0142",
            legal_name="Bellwood Grocers",
            participant_type="COMMERCIAL_GROCERY",
            agreement_id="FR-2026-0142",
            enrolled_from="2026-07-01",
            enrolled_to=None,
            program_status="ACTIVE",
        )
    }


def _opening_sites() -> Dict[str, EnrolledSite]:
    return {
        "SITE-BG-0142": EnrolledSite(
            site_id="SITE-BG-0142", participant_id="BG-0142",
            enrolled_from="2026-07-01", enrolled_to=None, active=True),
        "SITE-BG-0207": EnrolledSite(
            site_id="SITE-BG-0207", participant_id="BG-0142",
            enrolled_from="2026-07-01", enrolled_to=None, active=True),
    }


def _opening_agreements() -> Dict[str, ParticipantAgreement]:
    return {
        "FR-2026-0142": ParticipantAgreement(
            agreement_id="FR-2026-0142",
            participant_id="BG-0142",
            effective_from="2026-07-01",
            effective_to="2027-06-30",
            contamination_limit_pct=5.0,
            weight_tolerance_pct=2.0,
            report_due_day=10,
            credit_basis="DELIVERED_ACCEPTED_LB",
        )
    }


def _opening_haulers() -> Dict[str, HaulerContract]:
    return {
        "RRH-2026": HaulerContract(
            hauler_id="RRH-2026",
            legal_name="ReedyRiver Hauling",
            effective_from="2026-07-01",
            effective_to="2027-06-30",
            status="ACTIVE",
        )
    }


def _opening_facilities() -> Dict[str, ProgramFacility]:
    return {
        "FAC-BCC-01": ProgramFacility(
            facility_id="FAC-BCC-01",
            display_name="Brushy Creek Compost Facility",
            permit_ref="SC-COMP-2026-014",
            active=True,
        )
    }


def _opening_periods() -> Dict[str, ProgramPeriod]:
    rows: Dict[str, ProgramPeriod] = {}
    year, month = 2026, 7
    for _ in range(12):
        last_day = calendar.monthrange(year, month)[1]
        start = date(year, month, 1)
        end = date(year, month, last_day)
        label = f"{year}-{month:02d}"
        rows[label] = ProgramPeriod(
            label=label,
            period_start=start.isoformat(),
            period_end=end.isoformat(),
            reports_due_on=_due_date(end, 10).isoformat(),
        )
        month += 1
        if month == 13:
            year += 1
            month = 1
    return rows


class MainModel(BaseModel):
    """Complete city-desk state for the 2026-27 commercial organics program."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current program-desk instant; the runtime advances it.")
    program_participants: Dict[str, ProgramParticipant] = Field(default_factory=_opening_participants)
    enrolled_sites: Dict[str, EnrolledSite] = Field(default_factory=_opening_sites)
    participant_agreements: Dict[str, ParticipantAgreement] = Field(default_factory=_opening_agreements)
    hauler_contracts: Dict[str, HaulerContract] = Field(default_factory=_opening_haulers)
    program_facilities: Dict[str, ProgramFacility] = Field(default_factory=_opening_facilities)
    program_periods: Dict[str, ProgramPeriod] = Field(default_factory=_opening_periods)
    tonnage_reports: Dict[str, List[ReceivedTonnageReportVersion]] = Field(default_factory=dict)
    throughput_reports: Dict[str, List[ReceivedThroughputReportVersion]] = Field(default_factory=dict)
    determinations: Dict[str, List[ParticipationDeterminationVersion]] = Field(default_factory=dict)
    determination_bases: Dict[str, DeterminationBasis] = Field(default_factory=dict)


# --------------------------------------------------------------------------- #
# Authoring policy and invariants
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": [
        "/program_participants",
        "/enrolled_sites",
        "/participant_agreements",
        "/hauler_contracts",
        "/program_facilities",
        "/program_periods",
    ],
    "advance": [
        "/tonnage_reports",
        "/throughput_reports",
    ],
    "protected": [
        "/program_participants/*/participant_id",
        "/program_participants/*/agreement_id",
        "/enrolled_sites/*/site_id",
        "/enrolled_sites/*/participant_id",
        "/hauler_contracts/*/hauler_id",
        "/program_facilities/*/facility_id",
        "/participant_agreements/*/agreement_id",
        "/participant_agreements/*/participant_id",
        "/tonnage_reports/*/*/tonnage_report_id",
        "/tonnage_reports/*/*/version",
        "/throughput_reports/*/*/throughput_report_id",
        "/throughput_reports/*/*/version",
        "/determinations/*/*/determination_id",
        "/determinations/*/*/version",
    ],
    "collections": {},
}


def _check_version_chain(rows: List[dict], kind: str, business_id: str, id_field: str) -> None:
    seen: List[int] = []
    for row in rows:
        if row.get(id_field) != business_id:
            raise ValueError(
                f"{kind} {business_id} holds a row whose {id_field} is {row.get(id_field)!r}; "
                f"every version must carry the same business id {business_id!r}.")
        version = row.get("version")
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise ValueError(
                f"{kind} {business_id} has version {version!r}; accepted values are integers starting at 1.")
        if version in seen:
            raise ValueError(f"{kind} {business_id} repeats version {version}; each version is stored once.")
        seen.append(version)
    for version in sorted(seen):
        row = next(r for r in rows if r.get("version") == version)
        expected = None if version == 1 else version - 1
        if row.get("supersedes_version") != expected:
            raise ValueError(
                f"{kind} {business_id} version {version} has supersedes_version "
                f"{row.get('supersedes_version')!r}; accepted value is {expected!r}.")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check city-desk links and committed history for Seed/Advance authored state."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance', got {mode!r}")

    participants = after.get("program_participants") or {}
    sites = after.get("enrolled_sites") or {}
    agreements = after.get("participant_agreements") or {}
    haulers = after.get("hauler_contracts") or {}
    facilities = after.get("program_facilities") or {}
    periods = after.get("program_periods") or {}
    tonnage = after.get("tonnage_reports") or {}
    throughput = after.get("throughput_reports") or {}
    determinations = after.get("determinations") or {}
    period_keys = [(row.get("period_start"), row.get("period_end")) for row in periods.values()]

    for pid in sorted(participants):
        aid = participants[pid].get("agreement_id")
        if aid not in agreements:
            raise ValueError(
                f"participant {pid} field agreement_id is {aid!r}, which is not a registered agreement; "
                f"accepted values are {sorted(agreements)}.")
    for sid in sorted(sites):
        pid = sites[sid].get("participant_id")
        if pid not in participants:
            raise ValueError(
                f"enrolled site {sid} field participant_id is {pid!r}, which is not registered; "
                f"accepted values are {sorted(participants)}.")
    for aid in sorted(agreements):
        pid = agreements[aid].get("participant_id")
        if pid not in participants:
            raise ValueError(
                f"agreement {aid} field participant_id is {pid!r}, which is not registered; "
                f"accepted values are {sorted(participants)}.")

    for rid in sorted(tonnage):
        rows = tonnage[rid] or []
        _check_version_chain(rows, "tonnage report", rid, "tonnage_report_id")
        for row in rows:
            hid = row.get("hauler_id")
            if hid not in haulers:
                raise ValueError(
                    f"tonnage report {rid} version {row.get('version')} field hauler_id is {hid!r}, "
                    f"which is not a registered contract; accepted values are {sorted(haulers)}.")
            pid = row.get("participant_id")
            sid = row.get("site_id")
            if pid not in participants:
                raise ValueError(
                    f"tonnage report {rid} version {row.get('version')} field participant_id is {pid!r}, "
                    f"which is not registered; accepted values are {sorted(participants)}.")
            site = sites.get(sid)
            if site is None:
                raise ValueError(
                    f"tonnage report {rid} version {row.get('version')} field site_id is {sid!r}, "
                    f"which is not enrolled; accepted values are {sorted(sites)}.")
            if site.get("participant_id") != pid:
                raise ValueError(
                    f"tonnage report {rid} version {row.get('version')} names site {sid!r} enrolled under "
                    f"participant {site.get('participant_id')!r}, not {pid!r}.")
            fid = row.get("destination_facility_id")
            if fid not in facilities:
                raise ValueError(
                    f"tonnage report {rid} version {row.get('version')} field destination_facility_id is "
                    f"{fid!r}, which is not registered; accepted values are {sorted(facilities)}.")
            if (row.get("period_start"), row.get("period_end")) not in period_keys:
                raise ValueError(
                    f"tonnage report {rid} version {row.get('version')} period "
                    f"{row.get('period_start')!r}..{row.get('period_end')!r} is not a stored program period.")

    for rid in sorted(throughput):
        rows = throughput[rid] or []
        _check_version_chain(rows, "throughput report", rid, "throughput_report_id")
        for row in rows:
            fid = row.get("facility_id")
            if fid not in facilities:
                raise ValueError(
                    f"throughput report {rid} version {row.get('version')} field facility_id is {fid!r}, "
                    f"which is not registered; accepted values are {sorted(facilities)}.")
            if (row.get("period_start"), row.get("period_end")) not in period_keys:
                raise ValueError(
                    f"throughput report {rid} version {row.get('version')} period "
                    f"{row.get('period_start')!r}..{row.get('period_end')!r} is not a stored program period.")

    for did in sorted(determinations):
        rows = determinations[did] or []
        _check_version_chain(rows, "determination", did, "determination_id")
        for row in rows:
            pid = row.get("participant_id")
            sid = row.get("site_id")
            if pid not in participants:
                raise ValueError(
                    f"determination {did} version {row.get('version')} field participant_id is {pid!r}, "
                    f"which is not registered; accepted values are {sorted(participants)}.")
            site = sites.get(sid)
            if site is None or site.get("participant_id") != pid:
                raise ValueError(
                    f"determination {did} version {row.get('version')} field site_id is {sid!r}, which is not "
                    f"an active enrollment of participant {pid!r}; accepted values are "
                    f"{sorted(s for s in sites if sites[s].get('participant_id') == pid)}.")
            if (row.get("period_start"), row.get("period_end")) not in period_keys:
                raise ValueError(
                    f"determination {did} version {row.get('version')} period "
                    f"{row.get('period_start')!r}..{row.get('period_end')!r} is not a stored program period.")
            cited_t = row.get("tonnage_report_version")
            cited_t_ok = any(
                tv.get("version") == cited_t
                and tv.get("participant_id") == pid
                and tv.get("site_id") == sid
                and (tv.get("period_start"), tv.get("period_end"))
                == (row.get("period_start"), row.get("period_end"))
                for rows_t in tonnage.values() for tv in rows_t
            )
            if not cited_t_ok:
                raise ValueError(
                    f"determination {did} version {row.get('version')} cites tonnage_report_version "
                    f"{cited_t!r} for site {sid!r} in that period; accepted values are received versions "
                    f"of that site-month.")
            cited_th = row.get("throughput_report_version")
            if cited_th is None:
                if row.get("status") != "SUSPENDED" or row.get("reason_code") != "MISSING_REPORT":
                    raise ValueError(
                        f"determination {did} version {row.get('version')} has throughput_report_version null "
                        f"but status {row.get('status')!r}/{row.get('reason_code')!r}; a null throughput "
                        f"version is accepted only for SUSPENDED/MISSING_REPORT.")
            else:
                cited_th_ok = any(
                    tv.get("version") == cited_th
                    and (tv.get("period_start"), tv.get("period_end"))
                    == (row.get("period_start"), row.get("period_end"))
                    for rows_th in throughput.values() for tv in rows_th
                )
                if not cited_th_ok:
                    raise ValueError(
                        f"determination {did} version {row.get('version')} cites throughput_report_version "
                        f"{cited_th!r} for that period; accepted values are received throughput versions "
                        f"of that month.")

    if mode == "advance":
        for key in ("program_participants", "enrolled_sites", "participant_agreements",
                    "hauler_contracts", "program_facilities", "program_periods",
                    "determinations", "determination_bases"):
            if (before.get(key) or {}) != (after.get(key) or {}):
                raise ValueError(
                    f"{key} is city-owned and cannot be rewritten by an Advance receipt; only received "
                    f"tonnage_reports and throughput_reports may be appended.")
        for key in ("tonnage_reports", "throughput_reports"):
            prior = before.get(key) or {}
            now = after.get(key) or {}
            for rid in sorted(prior):
                now_rows = now.get(rid) or []
                for row in prior[rid]:
                    if row not in now_rows:
                        raise ValueError(
                            f"received {key} {rid} version {row.get('version')} was removed or rewritten; "
                            f"received peer versions are immutable.")


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
class GreenvilleOrganics:
    """City of Greenville commercial organics program coordinator desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------- internal helpers ----------------
    def _today(self) -> date:
        return _parse_instant(self.config.current_time).astimezone(NY_TZ).date()

    def _commit(self, state: dict) -> None:
        self.config = MainModel(**state)

    def _period_by_start(self, period_start: str) -> Optional[ProgramPeriod]:
        for label in sorted(self.config.program_periods):
            row = self.config.program_periods[label]
            if row.period_start == period_start:
                return row
        return None

    def _require_period(self, period_start: str, period_end: Optional[str] = None) -> ProgramPeriod:
        period = self._period_by_start(period_start)
        if period is None:
            raise _ToolError(
                "UNKNOWN_PERIOD",
                f"No program period starts on {period_start}; read_program_register lists the stored periods.",
                "period_start")
        if period_end is not None and period.period_end != period_end:
            raise _ToolError(
                "UNKNOWN_PERIOD",
                f"Program period {period.label} ends on {period.period_end}, not {period_end}.",
                "period_end")
        return period

    def _require_closed(self, period: ProgramPeriod) -> None:
        if self._today() <= date.fromisoformat(period.period_end):
            raise _ToolError(
                "PERIOD_OPEN",
                f"Program period {period.label} ends on {period.period_end}; receipts and determinations "
                f"are refused until the first instant after that date.",
                "period_end")

    def _current_tonnage(self, participant_id: str, site_id: str,
                         period: ProgramPeriod) -> Optional[ReceivedTonnageReportVersion]:
        matches: List[ReceivedTonnageReportVersion] = []
        for rid in sorted(self.config.tonnage_reports):
            versions = self.config.tonnage_reports[rid]
            if not versions:
                continue
            current = max(versions, key=lambda v: v.version)
            if (current.participant_id == participant_id
                    and current.site_id == site_id
                    and current.period_start == period.period_start
                    and current.period_end == period.period_end):
                matches.append(current)
        if not matches:
            return None
        matches.sort(key=lambda v: (_parse_instant(v.received_at), v.tonnage_report_id))
        return matches[-1]

    def _current_throughput(self, facility_id: str,
                            period: ProgramPeriod) -> Optional[ReceivedThroughputReportVersion]:
        matches: List[ReceivedThroughputReportVersion] = []
        for rid in sorted(self.config.throughput_reports):
            versions = self.config.throughput_reports[rid]
            if not versions:
                continue
            current = max(versions, key=lambda v: v.version)
            if (current.facility_id == facility_id
                    and current.period_start == period.period_start
                    and current.period_end == period.period_end):
                matches.append(current)
        if not matches:
            return None
        matches.sort(key=lambda v: (_parse_instant(v.received_at), v.throughput_report_id))
        return matches[-1]

    def _facility_delivered_total(self, facility_id: str, period: ProgramPeriod) -> int:
        total = 0
        for rid in sorted(self.config.tonnage_reports):
            versions = self.config.tonnage_reports[rid]
            if not versions:
                continue
            current = max(versions, key=lambda v: v.version)
            if (current.destination_facility_id == facility_id
                    and current.period_start == period.period_start
                    and current.period_end == period.period_end):
                total += current.delivered_weight_lb + current.rejected_weight_lb
        return total

    def _reconcile(self, participant_id: str, site_id: str,
                   period_start: str) -> Tuple[dict, dict]:
        period = self._require_period(period_start)
        participant = self.config.program_participants.get(participant_id)
        if participant is None:
            raise _ToolError(
                "UNKNOWN_PARTICIPANT",
                f"Participant {participant_id} is not in the city register; read_program_register lists "
                f"enrolled participants.",
                "participant_id")
        site = self.config.enrolled_sites.get(site_id)
        if site is None:
            raise _ToolError(
                "UNKNOWN_SITE",
                f"Site {site_id} is not enrolled in the city program; read_program_register lists "
                f"enrolled sites.",
                "site_id")
        if site.participant_id != participant_id:
            raise _ToolError(
                "SITE_PARTICIPANT_MISMATCH",
                f"Site {site_id} is enrolled under participant {site.participant_id}, not {participant_id}.",
                "site_id")
        agreement = self.config.participant_agreements.get(participant.agreement_id)
        if agreement is None:
            raise _ToolError(
                "UNKNOWN_AGREEMENT",
                f"Participant {participant_id} names agreement {participant.agreement_id}, which is not "
                f"registered.",
                "participant_id")

        closed = self._today() > date.fromisoformat(period.period_end)
        blockers: List[str] = []
        if not closed:
            blockers.append("PERIOD_OPEN")
        if participant.program_status != "ACTIVE":
            blockers.append("PARTICIPANT_INACTIVE")
        if (not _covers(participant.enrolled_from, participant.enrolled_to, period)
                or not _covers(site.enrolled_from, site.enrolled_to, period)
                or not site.active):
            blockers.append("SITE_NOT_ENROLLED_FOR_PERIOD")

        tonnage = self._current_tonnage(participant_id, site_id, period)
        throughput: Optional[ReceivedThroughputReportVersion] = None
        if tonnage is not None:
            facility = self.config.program_facilities.get(tonnage.destination_facility_id)
            if facility is None or not facility.active:
                blockers.append("FACILITY_MISMATCH")
            else:
                throughput = self._current_throughput(facility.facility_id, period)
        reported_total = 0
        if tonnage is None:
            blockers.append("MISSING_TONNAGE_REPORT")
        else:
            reported_total = tonnage.delivered_weight_lb + tonnage.rejected_weight_lb
            if reported_total == 0:
                blockers.append("NO_REPORTED_POUNDS")
            if (tonnage.delivery_count == 0) != (reported_total == 0):
                blockers.append("DELIVERY_COUNT_INCOHERENT")

        delivered = tonnage.delivered_weight_lb if tonnage is not None else 0
        rejected = tonnage.rejected_weight_lb if tonnage is not None else 0
        share = _pct(rejected, reported_total)
        limit = Decimal(str(agreement.contamination_limit_pct))
        within_contamination = (share <= limit) if tonnage is not None else None

        facility_total = (self._facility_delivered_total(tonnage.destination_facility_id, period)
                          if tonnage is not None else 0)
        intake = throughput.intake_weight_lb if throughput is not None else None
        facility_rejected = throughput.rejected_weight_lb if throughput is not None else None
        overage: Optional[int] = None
        overage_pct: Optional[Decimal] = None
        within_tolerance: Optional[bool] = None
        if intake is not None:
            overage = max(0, facility_total - intake)
            if intake > 0:
                overage_pct = _pct(overage, intake)
            else:
                overage_pct = Decimal("0") if overage == 0 else Decimal("100")
            within_tolerance = overage_pct <= Decimal(str(agreement.weight_tolerance_pct))

        status: Optional[str] = None
        reason: Optional[str] = None
        credit: Optional[int] = None
        if not blockers:
            if throughput is None:
                status, reason, credit = "SUSPENDED", "MISSING_REPORT", 0
            elif rejected > facility_rejected:
                status, reason, credit = "SUSPENDED", "TONNAGE_MISMATCH", 0
            elif not within_tolerance:
                cap = intake - facility_rejected
                status, reason, credit = "CREDIT_ADJUSTED", "TONNAGE_MISMATCH", max(0, min(delivered, cap))
            elif not within_contamination:
                status, reason, credit = "CREDIT_ADJUSTED", "CONTAMINATION_EXCESS", delivered
            else:
                status, reason, credit = "ELIGIBLE", None, delivered

        payload = {
            "participant_id": participant_id,
            "site_id": site_id,
            "period_start": period.period_start,
            "period_end": period.period_end,
            "period_closed": closed,
            "reports_due_on": period.reports_due_on,
            "tonnage_report": tonnage.model_dump() if tonnage is not None else None,
            "throughput_report": throughput.model_dump() if throughput is not None else None,
            "facility_delivered_total_lb": facility_total,
            "facility_intake_weight_lb": intake,
            "overage_lb": overage,
            "overage_pct": _display_pct(overage_pct),
            "within_weight_tolerance": within_tolerance,
            "rejected_share_pct": _display_pct(share),
            "contamination_limit_pct": agreement.contamination_limit_pct,
            "within_contamination_limit": within_contamination,
            "count_coherent": None if tonnage is None else (tonnage.delivery_count == 0) == (reported_total == 0),
            "blockers": blockers,
            "proposed_status": status,
            "proposed_reason_code": reason,
            "proposed_credited_weight_lb": credit,
        }
        context = {
            "participant": participant,
            "site": site,
            "agreement": agreement,
            "period": period,
            "tonnage": tonnage,
            "throughput": throughput,
        }
        return payload, context

    def _allocate_determination_id(self, participant_id: str, site_id: str, label: str) -> str:
        base = f"PD-{participant_id.replace('-', '')}-{label}"
        if base not in self.config.determinations:
            return base
        candidate = f"{base}-{site_id}"
        if candidate not in self.config.determinations:
            return candidate
        suffix = 2
        while f"{candidate}-{suffix}" in self.config.determinations:
            suffix += 1
        return f"{candidate}-{suffix}"

    def _stale_reasons(self, det: ParticipationDeterminationVersion) -> List[str]:
        try:
            payload, context = self._reconcile(det.participant_id, det.site_id, det.period_start)
        except _ToolError:
            return ["CURRENT_RECONCILIATION_DIFFERS"]
        reasons: List[str] = []
        current_tonnage = context["tonnage"]
        current_throughput = context["throughput"]
        if current_tonnage is None or current_tonnage.version != det.tonnage_report_version:
            reasons.append("REPORT_VERSION_NOT_CURRENT")
        if det.throughput_report_version is None:
            if current_throughput is not None:
                reasons.append("MISSING_REPORT_NOW_PRESENT")
        elif current_throughput is None or current_throughput.version != det.throughput_report_version:
            if "REPORT_VERSION_NOT_CURRENT" not in reasons:
                reasons.append("REPORT_VERSION_NOT_CURRENT")

        basis = self.config.determination_bases.get(f"{det.determination_id}#v{det.version}")
        if basis is None:
            reasons.append("CURRENT_RECONCILIATION_DIFFERS")
        else:
            agreement = context["agreement"]
            participant = context["participant"]
            site = context["site"]
            if (basis.contamination_limit_pct != agreement.contamination_limit_pct
                    or basis.weight_tolerance_pct != agreement.weight_tolerance_pct):
                reasons.append("AGREEMENT_TERMS_CHANGED")
            if (basis.participant_program_status != participant.program_status
                    or basis.participant_enrolled_from != participant.enrolled_from
                    or basis.participant_enrolled_to != participant.enrolled_to
                    or basis.site_active != site.active
                    or basis.site_enrolled_from != site.enrolled_from
                    or basis.site_enrolled_to != site.enrolled_to):
                reasons.append("ENROLLMENT_CHANGED")
            if payload["blockers"]:
                reasons.append("CURRENT_RECONCILIATION_DIFFERS")
            elif (payload["proposed_status"], payload["proposed_reason_code"],
                  payload["proposed_credited_weight_lb"]) != (
                    det.status, det.reason_code, det.credited_weight_lb):
                reasons.append("CURRENT_RECONCILIATION_DIFFERS")
        ordered: List[str] = []
        for reason in reasons:
            if reason not in ordered:
                ordered.append(reason)
        return ordered

    # ---------------- import tools ----------------
    @tool
    def import_tonnage_report(
        self,
        tonnage_report_id: str,
        version: int,
        supersedes_version: Optional[int],
        hauler_id: str,
        participant_id: str,
        site_id: str,
        period_start: DateStr,
        period_end: DateStr,
        delivered_weight_lb: int,
        rejected_weight_lb: int,
        delivery_count: int,
        destination_facility_id: str,
    ) -> dict:
        """Import one hauler tonnage report version from ReedyRiver Hauling.

        Args:
            tonnage_report_id: Hauler business ID for the site-month, e.g. TR-RRH-BG0142-2026-07; a new ID must arrive at version 1.
            version: Version integer starting at 1; for an existing ID it must be the stored highest plus one.
            supersedes_version: Null at version 1, otherwise the immediately preceding stored version of the same ID.
            hauler_id: City organics contract ID from read_program_register, e.g. RRH-2026; ACTIVE and covering the period.
            participant_id: Participant ID from read_program_register, e.g. BG-0142.
            site_id: Shared site ID from read_program_register that must be enrolled under participant_id.
            period_start: First calendar date of a stored program period, YYYY-MM-DD in America/New_York.
            period_end: Inclusive last calendar date of that same stored program period.
            delivered_weight_lb: Truck-scale accepted pounds net of tare, integer >= 0.
            rejected_weight_lb: Rejected pounds, integer >= 0; never credited.
            delivery_count: Deliveries reported for the site-month, integer >= 0.
            destination_facility_id: Receiving facility ID from read_program_register, e.g. FAC-BCC-01.

        Returns:
            The stored version with every wire value plus received_at and is_current, or an error envelope with no state written for an open period, duplicate or out-of-sequence version, or unknown reference.
        """
        try:
            rid = _require_str(tonnage_report_id, "tonnage_report_id")
            ver = _require_int(version, "version", minimum=1)
            supersedes = _optional_int(supersedes_version, "supersedes_version", minimum=1)
            hid = _require_str(hauler_id, "hauler_id")
            pid = _require_str(participant_id, "participant_id")
            sid = _require_str(site_id, "site_id")
            p_start = _require_date(period_start, "period_start").isoformat()
            p_end = _require_date(period_end, "period_end").isoformat()
            delivered = _require_int(delivered_weight_lb, "delivered_weight_lb", minimum=0)
            rejected = _require_int(rejected_weight_lb, "rejected_weight_lb", minimum=0)
            count = _require_int(delivery_count, "delivery_count", minimum=0)
            fid = _require_str(destination_facility_id, "destination_facility_id")

            period = self._require_period(p_start, p_end)
            self._require_closed(period)

            contract = self.config.hauler_contracts.get(hid)
            if contract is None:
                raise _ToolError(
                    "UNKNOWN_HAULER_CONTRACT",
                    f"Hauler contract {hid} is not registered; read_program_register lists "
                    f"{sorted(self.config.hauler_contracts)}.",
                    "hauler_id")
            if contract.status != "ACTIVE":
                raise _ToolError(
                    "HAULER_CONTRACT_INACTIVE",
                    f"Hauler contract {hid} is INACTIVE; new tonnage receipts are refused until the city "
                    f"row is set back to ACTIVE.",
                    "hauler_id")
            if contract.effective_from > p_start or contract.effective_to < p_end:
                raise _ToolError(
                    "HAULER_CONTRACT_NOT_IN_EFFECT",
                    f"Hauler contract {hid} runs {contract.effective_from} to {contract.effective_to}, which "
                    f"does not cover {p_start} through {p_end}.",
                    "period_start")
            if pid not in self.config.program_participants:
                raise _ToolError(
                    "UNKNOWN_PARTICIPANT",
                    f"Participant {pid} is not in the city register; read_program_register lists "
                    f"{sorted(self.config.program_participants)}.",
                    "participant_id")
            site = self.config.enrolled_sites.get(sid)
            if site is None:
                raise _ToolError(
                    "UNKNOWN_SITE",
                    f"Site {sid} is not enrolled; read_program_register lists "
                    f"{sorted(self.config.enrolled_sites)}.",
                    "site_id")
            if site.participant_id != pid:
                raise _ToolError(
                    "SITE_PARTICIPANT_MISMATCH",
                    f"Site {sid} is enrolled under participant {site.participant_id}, not {pid}.",
                    "site_id")
            facility = self.config.program_facilities.get(fid)
            if facility is None:
                raise _ToolError(
                    "UNKNOWN_FACILITY",
                    f"Facility {fid} is not registered; read_program_register lists "
                    f"{sorted(self.config.program_facilities)}.",
                    "destination_facility_id")
            if not facility.active:
                raise _ToolError(
                    "FACILITY_INACTIVE",
                    f"Facility {fid} is not active; tonnage receipts naming it are refused.",
                    "destination_facility_id")

            versions = self.config.tonnage_reports.get(rid, [])
            if any(v.version == ver for v in versions):
                raise _ToolError(
                    "DUPLICATE_REPORT_VERSION",
                    f"Tonnage report {rid} version {ver} is already received.",
                    "version")
            if not versions:
                if ver != 1:
                    raise _ToolError(
                        "VERSION_OUT_OF_SEQUENCE",
                        f"Tonnage report {rid} has no received version; the first receipt must be version 1, "
                        f"not {ver}.",
                        "version")
                if supersedes is not None:
                    raise _ToolError(
                        "INVALID_SUPERSEDES_VERSION",
                        f"Tonnage report {rid} version 1 must have supersedes_version null, not {supersedes}.",
                        "supersedes_version")
            else:
                highest = max(v.version for v in versions)
                if ver != highest + 1:
                    raise _ToolError(
                        "VERSION_OUT_OF_SEQUENCE",
                        f"Tonnage report {rid} currently holds version {highest}; the next accepted version "
                        f"is {highest + 1}, not {ver}.",
                        "version")
                if supersedes != highest:
                    raise _ToolError(
                        "INVALID_SUPERSEDES_VERSION",
                        f"Tonnage report {rid} version {ver} must have supersedes_version {highest}, not "
                        f"{supersedes}.",
                        "supersedes_version")

            record = ReceivedTonnageReportVersion(
                tonnage_report_id=rid,
                version=ver,
                supersedes_version=supersedes,
                hauler_id=hid,
                participant_id=pid,
                site_id=sid,
                period_start=p_start,
                period_end=p_end,
                delivered_weight_lb=delivered,
                rejected_weight_lb=rejected,
                delivery_count=count,
                destination_facility_id=fid,
                received_at=self.config.current_time,
            )
            state = self.config.model_dump()
            state["tonnage_reports"].setdefault(rid, []).append(record.model_dump())
            self._commit(state)
            result = record.model_dump()
            result["is_current"] = True
            return result
        except _ToolError as exc:
            return exc.to_response()

    @tool
    def import_throughput_report(
        self,
        throughput_report_id: str,
        version: int,
        supersedes_version: Optional[int],
        facility_id: str,
        period_start: DateStr,
        period_end: DateStr,
        intake_weight_lb: int,
        rejected_weight_lb: int,
        product_volume_cu_yd: float,
        batch_count: int,
    ) -> dict:
        """Import one facility throughput report version from Brushy Creek Compost.

        Args:
            throughput_report_id: Facility business ID for the month, e.g. TH-FAC-BCC-01-2026-07; a new ID must arrive at version 1.
            version: Version integer starting at 1; for an existing ID it must be the stored highest plus one.
            supersedes_version: Null at version 1, otherwise the immediately preceding stored version of the same ID.
            facility_id: Facility ID from read_program_register, e.g. FAC-BCC-01; must exist and be active.
            period_start: First calendar date of a stored program period, YYYY-MM-DD in America/New_York.
            period_end: Inclusive last calendar date of that same stored program period.
            intake_weight_lb: Platform-scale intake pounds for the whole facility-month, integer >= 0.
            rejected_weight_lb: Facility rejected pounds, integer >= 0 and not above intake_weight_lb.
            product_volume_cu_yd: Screened product volume in cubic yards, >= 0 with at most one decimal.
            batch_count: Batches represented by the monthly report, integer >= 0.

        Returns:
            The stored version with every wire value plus received_at and is_current, or an error envelope with no state written for an open period, duplicate or out-of-sequence version, or an unknown facility.
        """
        try:
            rid = _require_str(throughput_report_id, "throughput_report_id")
            ver = _require_int(version, "version", minimum=1)
            supersedes = _optional_int(supersedes_version, "supersedes_version", minimum=1)
            fid = _require_str(facility_id, "facility_id")
            p_start = _require_date(period_start, "period_start").isoformat()
            p_end = _require_date(period_end, "period_end").isoformat()
            intake = _require_int(intake_weight_lb, "intake_weight_lb", minimum=0)
            rejected = _require_int(rejected_weight_lb, "rejected_weight_lb", minimum=0)
            volume = _require_number(product_volume_cu_yd, "product_volume_cu_yd", places=1)
            batches = _require_int(batch_count, "batch_count", minimum=0)
            if rejected > intake:
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    f"rejected_weight_lb ({rejected}) cannot exceed intake_weight_lb ({intake}).",
                    "rejected_weight_lb")

            period = self._require_period(p_start, p_end)
            self._require_closed(period)

            facility = self.config.program_facilities.get(fid)
            if facility is None:
                raise _ToolError(
                    "UNKNOWN_FACILITY",
                    f"Facility {fid} is not registered; read_program_register lists "
                    f"{sorted(self.config.program_facilities)}.",
                    "facility_id")
            if not facility.active:
                raise _ToolError(
                    "FACILITY_INACTIVE",
                    f"Facility {fid} is not active; throughput receipts naming it are refused.",
                    "facility_id")

            versions = self.config.throughput_reports.get(rid, [])
            if any(v.version == ver for v in versions):
                raise _ToolError(
                    "DUPLICATE_REPORT_VERSION",
                    f"Throughput report {rid} version {ver} is already received.",
                    "version")
            if not versions:
                if ver != 1:
                    raise _ToolError(
                        "VERSION_OUT_OF_SEQUENCE",
                        f"Throughput report {rid} has no received version; the first receipt must be "
                        f"version 1, not {ver}.",
                        "version")
                if supersedes is not None:
                    raise _ToolError(
                        "INVALID_SUPERSEDES_VERSION",
                        f"Throughput report {rid} version 1 must have supersedes_version null, not "
                        f"{supersedes}.",
                        "supersedes_version")
            else:
                highest = max(v.version for v in versions)
                if ver != highest + 1:
                    raise _ToolError(
                        "VERSION_OUT_OF_SEQUENCE",
                        f"Throughput report {rid} currently holds version {highest}; the next accepted "
                        f"version is {highest + 1}, not {ver}.",
                        "version")
                if supersedes != highest:
                    raise _ToolError(
                        "INVALID_SUPERSEDES_VERSION",
                        f"Throughput report {rid} version {ver} must have supersedes_version {highest}, "
                        f"not {supersedes}.",
                        "supersedes_version")

            record = ReceivedThroughputReportVersion(
                throughput_report_id=rid,
                version=ver,
                supersedes_version=supersedes,
                facility_id=fid,
                period_start=p_start,
                period_end=p_end,
                intake_weight_lb=intake,
                rejected_weight_lb=rejected,
                product_volume_cu_yd=float(volume),
                batch_count=batches,
                received_at=self.config.current_time,
            )
            state = self.config.model_dump()
            state["throughput_reports"].setdefault(rid, []).append(record.model_dump())
            self._commit(state)
            result = record.model_dump()
            result["is_current"] = True
            return result
        except _ToolError as exc:
            return exc.to_response()

    # ---------------- read tools ----------------
    @tool
    def list_tonnage_reports(
        self,
        tonnage_report_id: Optional[str] = None,
        site_id: Optional[str] = None,
        period_start: Optional[DateStr] = None,
        period_end: Optional[DateStr] = None,
        current_only: bool = False,
    ) -> dict:
        """List received hauler tonnage report versions with every wire value and currentness.

        Args:
            tonnage_report_id: Optional exact business ID filter; omit to search all reports.
            site_id: Optional exact site ID filter.
            period_start: Optional exact period_start calendar date (YYYY-MM-DD).
            period_end: Optional exact period_end calendar date (YYYY-MM-DD).
            current_only: When true, only the highest version per tonnage_report_id is returned; default false.

        Returns:
            A tonnage_reports array ordered by business ID then version, each row carrying every wire field plus received_at and is_current, so the coordinator can pick the version to cite.
        """
        try:
            rid_filter = _optional_str(tonnage_report_id, "tonnage_report_id")
            site_filter = _optional_str(site_id, "site_id")
            start_filter = (_require_date(period_start, "period_start").isoformat()
                            if period_start is not None else None)
            end_filter = (_require_date(period_end, "period_end").isoformat()
                          if period_end is not None else None)
            only_current = _require_bool(current_only, "current_only")
            rows = []
            for rid in sorted(self.config.tonnage_reports):
                versions = sorted(self.config.tonnage_reports[rid], key=lambda v: v.version)
                if not versions:
                    continue
                highest = versions[-1].version
                for version in versions:
                    is_current = version.version == highest
                    if only_current and not is_current:
                        continue
                    if rid_filter is not None and rid != rid_filter:
                        continue
                    if site_filter is not None and version.site_id != site_filter:
                        continue
                    if start_filter is not None and version.period_start != start_filter:
                        continue
                    if end_filter is not None and version.period_end != end_filter:
                        continue
                    row = version.model_dump()
                    row["is_current"] = is_current
                    rows.append(row)
            return {"tonnage_reports": rows}
        except _ToolError as exc:
            return exc.to_response()

    @tool
    def list_throughput_reports(
        self,
        throughput_report_id: Optional[str] = None,
        facility_id: Optional[str] = None,
        period_start: Optional[DateStr] = None,
        period_end: Optional[DateStr] = None,
        current_only: bool = False,
    ) -> dict:
        """List received facility throughput report versions with every wire value and currentness.

        Args:
            throughput_report_id: Optional exact business ID filter; omit to search all reports.
            facility_id: Optional exact facility ID filter.
            period_start: Optional exact period_start calendar date (YYYY-MM-DD).
            period_end: Optional exact period_end calendar date (YYYY-MM-DD).
            current_only: When true, only the highest version per throughput_report_id is returned; default false.

        Returns:
            A throughput_reports array ordered by business ID then version, each row carrying every wire field plus received_at and is_current, so the coordinator can pick the version to cite.
        """
        try:
            rid_filter = _optional_str(throughput_report_id, "throughput_report_id")
            facility_filter = _optional_str(facility_id, "facility_id")
            start_filter = (_require_date(period_start, "period_start").isoformat()
                            if period_start is not None else None)
            end_filter = (_require_date(period_end, "period_end").isoformat()
                          if period_end is not None else None)
            only_current = _require_bool(current_only, "current_only")
            rows = []
            for rid in sorted(self.config.throughput_reports):
                versions = sorted(self.config.throughput_reports[rid], key=lambda v: v.version)
                if not versions:
                    continue
                highest = versions[-1].version
                for version in versions:
                    is_current = version.version == highest
                    if only_current and not is_current:
                        continue
                    if rid_filter is not None and rid != rid_filter:
                        continue
                    if facility_filter is not None and version.facility_id != facility_filter:
                        continue
                    if start_filter is not None and version.period_start != start_filter:
                        continue
                    if end_filter is not None and version.period_end != end_filter:
                        continue
                    row = version.model_dump()
                    row["is_current"] = is_current
                    rows.append(row)
            return {"throughput_reports": rows}
        except _ToolError as exc:
            return exc.to_response()

    @tool
    def read_program_register(self) -> dict:
        """Read the city register used to validate imports and derive determinations.

        Args:
            None.

        Returns:
            Participants, enrolled sites, participant agreements, hauler contracts, facilities and the twelve program periods for 2026-07 through 2027-06, each ordered by identifier, including each period's reports_due_on date.
        """
        try:
            return {
                "participants": [self.config.program_participants[key].model_dump()
                                 for key in sorted(self.config.program_participants)],
                "sites": [self.config.enrolled_sites[key].model_dump()
                          for key in sorted(self.config.enrolled_sites)],
                "agreements": [self.config.participant_agreements[key].model_dump()
                               for key in sorted(self.config.participant_agreements)],
                "hauler_contracts": [self.config.hauler_contracts[key].model_dump()
                                     for key in sorted(self.config.hauler_contracts)],
                "facilities": [self.config.program_facilities[key].model_dump()
                               for key in sorted(self.config.program_facilities)],
                "periods": [self.config.program_periods[key].model_dump()
                            for key in sorted(self.config.program_periods,
                                              key=lambda label: self.config.program_periods[label].period_start)],
            }
        except _ToolError as exc:
            return exc.to_response()

    @tool
    def preview_period_reconciliation(
        self,
        participant_id: str,
        site_id: str,
        period_start: DateStr,
    ) -> dict:
        """Preview the current reconciliation for one participant site-month before any determination is sent.

        Args:
            participant_id: Participant ID from read_program_register, e.g. BG-0142.
            site_id: Site ID from read_program_register that is enrolled under participant_id.
            period_start: First calendar date of the stored program period to preview, YYYY-MM-DD.

        Returns:
            The cited current report versions, delivered and rejected pounds, the facility-wide delivered total and intake, overage and rejected-share percentages, threshold results, hard blockers, and the proposed status, reason code and credited pounds (null when blocked). Read-only.
        """
        try:
            pid = _require_str(participant_id, "participant_id")
            sid = _require_str(site_id, "site_id")
            p_start = _require_date(period_start, "period_start").isoformat()
            payload, _context = self._reconcile(pid, sid, p_start)
            return payload
        except _ToolError as exc:
            return exc.to_response()

    @tool
    def read_determinations(
        self,
        determination_id: Optional[str] = None,
        participant_id: Optional[str] = None,
        site_id: Optional[str] = None,
        period_start: Optional[DateStr] = None,
        current_only: bool = False,
    ) -> dict:
        """Read every exported determination version with wire values, currentness and staleness.

        Args:
            determination_id: Optional exact determination business ID filter; omit to search all.
            participant_id: Optional exact participant ID filter.
            site_id: Optional exact site ID filter.
            period_start: Optional exact period_start calendar date (YYYY-MM-DD).
            current_only: When true, only the highest version per determination_id is returned; default false.

        Returns:
            A determinations array ordered by business ID then version, each row carrying the exported wire values plus is_current, is_stale and stale_reasons, so the coordinator can prove what was sent and correct it.
        """
        try:
            id_filter = _optional_str(determination_id, "determination_id")
            pid_filter = _optional_str(participant_id, "participant_id")
            sid_filter = _optional_str(site_id, "site_id")
            start_filter = (_require_date(period_start, "period_start").isoformat()
                            if period_start is not None else None)
            only_current = _require_bool(current_only, "current_only")
            rows = []
            for did in sorted(self.config.determinations):
                versions = sorted(self.config.determinations[did], key=lambda v: v.version)
                if not versions:
                    continue
                highest = versions[-1].version
                for version in versions:
                    is_current = version.version == highest
                    if only_current and not is_current:
                        continue
                    if id_filter is not None and did != id_filter:
                        continue
                    if pid_filter is not None and version.participant_id != pid_filter:
                        continue
                    if sid_filter is not None and version.site_id != sid_filter:
                        continue
                    if start_filter is not None and version.period_start != start_filter:
                        continue
                    reasons = self._stale_reasons(version)
                    row = version.model_dump()
                    row["is_current"] = is_current
                    row["is_stale"] = bool(reasons)
                    row["stale_reasons"] = reasons
                    rows.append(row)
            return {"determinations": rows}
        except _ToolError as exc:
            return exc.to_response()

    # ---------------- register maintenance ----------------
    @tool
    def update_participant_enrollment(
        self,
        participant_id: str,
        enrolled_from: DateStr,
        enrolled_to: Optional[DateStr],
        program_status: Literal["ACTIVE", "INACTIVE"],
    ) -> dict:
        """Correct city-owned participant enrollment dates or program status.

        Args:
            participant_id: Participant ID from read_program_register, e.g. BG-0142.
            enrolled_from: First program enrollment calendar date, YYYY-MM-DD in America/New_York.
            enrolled_to: Last enrollment calendar date, or null when open-ended; must not precede enrolled_from.
            program_status: ACTIVE or INACTIVE; INACTIVE blocks new determinations until set back to ACTIVE.

        Returns:
            The updated participant row. legal_name, participant_type and agreement_id are unchanged; a window not covering a period blocks that period's determinations until cleared.
        """
        try:
            pid = _require_str(participant_id, "participant_id")
            start = _require_date(enrolled_from, "enrolled_from")
            end = _optional_date(enrolled_to, "enrolled_to")
            if end is not None and end < start:
                raise _ToolError("INVALID_ARGUMENT",
                                 "enrolled_to must be on or after enrolled_from.", "enrolled_to")
            if program_status not in ("ACTIVE", "INACTIVE"):
                raise _ToolError("INVALID_ARGUMENT",
                                 "program_status must be ACTIVE or INACTIVE.", "program_status")
            if pid not in self.config.program_participants:
                raise _ToolError(
                    "UNKNOWN_PARTICIPANT",
                    f"Participant {pid} is not in the city register; read_program_register lists "
                    f"{sorted(self.config.program_participants)}.",
                    "participant_id")
            state = self.config.model_dump()
            row = state["program_participants"][pid]
            row["enrolled_from"] = start.isoformat()
            row["enrolled_to"] = end.isoformat() if end is not None else None
            row["program_status"] = program_status
            self._commit(state)
            return self.config.program_participants[pid].model_dump()
        except _ToolError as exc:
            return exc.to_response()

    @tool
    def update_site_enrollment(
        self,
        site_id: str,
        enrolled_from: DateStr,
        enrolled_to: Optional[DateStr],
        active: bool,
    ) -> dict:
        """Correct the city-side program enrollment for one shared store site.

        Args:
            site_id: Site ID from read_program_register, e.g. SITE-BG-0142.
            enrolled_from: First calendar date the site is enrolled, YYYY-MM-DD in America/New_York.
            enrolled_to: Last enrolled calendar date, or null when open-ended; must not precede enrolled_from.
            active: True when the enrollment is active; false blocks new determinations for the site.

        Returns:
            The updated site enrollment row. site_id and participant_id are unchanged; imports still validate against the participant that owns the site.
        """
        try:
            sid = _require_str(site_id, "site_id")
            start = _require_date(enrolled_from, "enrolled_from")
            end = _optional_date(enrolled_to, "enrolled_to")
            if end is not None and end < start:
                raise _ToolError("INVALID_ARGUMENT",
                                 "enrolled_to must be on or after enrolled_from.", "enrolled_to")
            is_active = _require_bool(active, "active")
            if sid not in self.config.enrolled_sites:
                raise _ToolError(
                    "UNKNOWN_SITE",
                    f"Site {sid} is not enrolled; read_program_register lists "
                    f"{sorted(self.config.enrolled_sites)}.",
                    "site_id")
            state = self.config.model_dump()
            row = state["enrolled_sites"][sid]
            row["enrolled_from"] = start.isoformat()
            row["enrolled_to"] = end.isoformat() if end is not None else None
            row["active"] = is_active
            self._commit(state)
            return self.config.enrolled_sites[sid].model_dump()
        except _ToolError as exc:
            return exc.to_response()

    @tool
    def update_agreement_terms(
        self,
        agreement_id: str,
        effective_from: DateStr,
        effective_to: DateStr,
        contamination_limit_pct: float,
        weight_tolerance_pct: float,
        report_due_day: int,
    ) -> dict:
        """Correct the participant agreement terms used in reconciliation and credit.

        Args:
            agreement_id: Agreement ID from read_program_register, e.g. FR-2026-0142.
            effective_from: First calendar date the terms apply, YYYY-MM-DD.
            effective_to: Last calendar date the terms apply, YYYY-MM-DD; not before effective_from.
            contamination_limit_pct: Rejected-share limit in percent, 0.0-100.0 with at most one decimal.
            weight_tolerance_pct: Allowed overage of reported pounds over facility intake, 0.0-100.0 one decimal.
            report_due_day: Day of the following month by which both report families are due, 1-31.

        Returns:
            The updated agreement row. credit_basis stays DELIVERED_ACCEPTED_LB and every program period's reports_due_on is rederived from report_due_day; issued determinations that no longer match become stale.
        """
        try:
            aid = _require_str(agreement_id, "agreement_id")
            start = _require_date(effective_from, "effective_from")
            end = _require_date(effective_to, "effective_to")
            if end < start:
                raise _ToolError("INVALID_ARGUMENT",
                                 "effective_to must be on or after effective_from.", "effective_to")
            contamination = _require_pct(contamination_limit_pct, "contamination_limit_pct")
            tolerance = _require_pct(weight_tolerance_pct, "weight_tolerance_pct")
            due_day = _require_int(report_due_day, "report_due_day", minimum=1, maximum=31)
            if aid not in self.config.participant_agreements:
                raise _ToolError(
                    "UNKNOWN_AGREEMENT",
                    f"Agreement {aid} is not registered; read_program_register lists "
                    f"{sorted(self.config.participant_agreements)}.",
                    "agreement_id")
            state = self.config.model_dump()
            row = state["participant_agreements"][aid]
            row["effective_from"] = start.isoformat()
            row["effective_to"] = end.isoformat()
            row["contamination_limit_pct"] = float(contamination)
            row["weight_tolerance_pct"] = float(tolerance)
            row["report_due_day"] = due_day
            for label in state["program_periods"]:
                period_row = state["program_periods"][label]
                period_end = date.fromisoformat(period_row["period_end"])
                period_row["reports_due_on"] = _due_date(period_end, due_day).isoformat()
            self._commit(state)
            return self.config.participant_agreements[aid].model_dump()
        except _ToolError as exc:
            return exc.to_response()

    @tool
    def update_hauler_contract(
        self,
        hauler_id: str,
        effective_from: DateStr,
        effective_to: DateStr,
        status: Literal["ACTIVE", "INACTIVE"],
    ) -> dict:
        """Correct the city franchise contract dates or status that gate tonnage report imports.

        Args:
            hauler_id: City hauler contract ID from read_program_register, e.g. RRH-2026.
            effective_from: First calendar date the city contract applies, YYYY-MM-DD.
            effective_to: Last calendar date the city contract applies, YYYY-MM-DD; not before effective_from.
            status: ACTIVE or INACTIVE; INACTIVE blocks new tonnage imports until set back to ACTIVE.

        Returns:
            The updated contract row. legal_name is unchanged; already received report versions and issued determinations stay readable.
        """
        try:
            hid = _require_str(hauler_id, "hauler_id")
            start = _require_date(effective_from, "effective_from")
            end = _require_date(effective_to, "effective_to")
            if end < start:
                raise _ToolError("INVALID_ARGUMENT",
                                 "effective_to must be on or after effective_from.", "effective_to")
            if status not in ("ACTIVE", "INACTIVE"):
                raise _ToolError("INVALID_ARGUMENT",
                                 "status must be ACTIVE or INACTIVE.", "status")
            if hid not in self.config.hauler_contracts:
                raise _ToolError(
                    "UNKNOWN_HAULER_CONTRACT",
                    f"Hauler contract {hid} is not registered; read_program_register lists "
                    f"{sorted(self.config.hauler_contracts)}.",
                    "hauler_id")
            state = self.config.model_dump()
            row = state["hauler_contracts"][hid]
            row["effective_from"] = start.isoformat()
            row["effective_to"] = end.isoformat()
            row["status"] = status
            self._commit(state)
            return self.config.hauler_contracts[hid].model_dump()
        except _ToolError as exc:
            return exc.to_response()

    # ---------------- determination export ----------------
    @tool
    def export_participation_determination(
        self,
        participant_id: str,
        site_id: str,
        period_start: DateStr,
        determination_id: Optional[str] = None,
    ) -> dict:
        """Issue a versioned participation determination to Bellwood Grocers, or correct an existing one.

        Args:
            participant_id: Participant ID from read_program_register, e.g. BG-0142.
            site_id: Site ID from read_program_register enrolled under participant_id.
            period_start: First calendar date of a stored, already closed program period, YYYY-MM-DD.
            determination_id: Omit to create a new determination; pass an existing ID from read_determinations to export its next version superseding the current one.

        Returns:
            The exported determination wire record: version, supersedes_version, cited report versions, credited pounds, status, reason code and issued_at, or an error envelope listing reconciliation blockers with no state written.
        """
        try:
            pid = _require_str(participant_id, "participant_id")
            sid = _require_str(site_id, "site_id")
            p_start = _require_date(period_start, "period_start").isoformat()
            did = _optional_str(determination_id, "determination_id")

            payload, context = self._reconcile(pid, sid, p_start)
            if payload["blockers"]:
                raise _ToolError(
                    "RECONCILIATION_BLOCKED",
                    f"Determination for {sid} in {payload['period_start']}..{payload['period_end']} is "
                    f"blocked by {', '.join(payload['blockers'])}.",
                    None,
                    blockers=list(payload["blockers"]))

            determinations = self.config.determinations
            if did is None:
                for existing_id in sorted(determinations):
                    versions = determinations[existing_id]
                    if not versions:
                        continue
                    current = max(versions, key=lambda v: v.version)
                    if (current.participant_id == pid
                            and current.site_id == sid
                            and current.period_start == payload["period_start"]
                            and current.period_end == payload["period_end"]):
                        raise _ToolError(
                            "DETERMINATION_EXISTS",
                            f"Determination {existing_id} version {current.version} already covers site {sid} "
                            f"for {payload['period_start']} through {payload['period_end']}; pass that "
                            f"determination_id to export a corrected version.",
                            "determination_id")
                new_id = self._allocate_determination_id(pid, sid, context["period"].label)
                version = 1
                supersedes = None
            else:
                versions = determinations.get(did)
                if not versions:
                    raise _ToolError(
                        "UNKNOWN_DETERMINATION",
                        f"Determination {did} has no exported version; omit determination_id to create a "
                        f"new one.",
                        "determination_id")
                current = max(versions, key=lambda v: v.version)
                for other_id in sorted(determinations):
                    if other_id == did:
                        continue
                    other_versions = determinations[other_id]
                    if not other_versions:
                        continue
                    other = max(other_versions, key=lambda v: v.version)
                    if (other.participant_id == pid
                            and other.site_id == sid
                            and other.period_start == payload["period_start"]
                            and other.period_end == payload["period_end"]):
                        raise _ToolError(
                            "DETERMINATION_IDENTITY_CONFLICT",
                            f"Site {sid} for {payload['period_start']} through {payload['period_end']} is "
                            f"already determined by {other_id}; a correction cannot take over another "
                            f"determination's identity.",
                            "determination_id")
                new_id = did
                version = current.version + 1
                supersedes = current.version

            throughput_version = (payload["throughput_report"]["version"]
                                  if payload["throughput_report"] is not None else None)
            record = ParticipationDeterminationVersion(
                determination_id=new_id,
                version=version,
                supersedes_version=supersedes,
                participant_id=pid,
                site_id=sid,
                period_start=payload["period_start"],
                period_end=payload["period_end"],
                tonnage_report_version=payload["tonnage_report"]["version"],
                throughput_report_version=throughput_version,
                credited_weight_lb=payload["proposed_credited_weight_lb"],
                status=payload["proposed_status"],
                reason_code=payload["proposed_reason_code"],
                issued_at=self.config.current_time,
            )
            agreement = context["agreement"]
            participant = context["participant"]
            site = context["site"]
            basis = DeterminationBasis(
                contamination_limit_pct=agreement.contamination_limit_pct,
                weight_tolerance_pct=agreement.weight_tolerance_pct,
                participant_program_status=participant.program_status,
                participant_enrolled_from=participant.enrolled_from,
                participant_enrolled_to=participant.enrolled_to,
                site_active=site.active,
                site_enrolled_from=site.enrolled_from,
                site_enrolled_to=site.enrolled_to,
                status=record.status,
                reason_code=record.reason_code,
                credited_weight_lb=record.credited_weight_lb,
            )
            state = self.config.model_dump()
            state["determinations"].setdefault(new_id, []).append(record.model_dump())
            state["determination_bases"][f"{new_id}#v{version}"] = basis.model_dump()
            self._commit(state)
            return record.model_dump()
        except _ToolError as exc:
            return exc.to_response()


DATABASE_SCHEMA = [
    ProgramParticipant,
    EnrolledSite,
    ParticipantAgreement,
    HaulerContract,
    ProgramFacility,
    ProgramPeriod,
    ReceivedTonnageReportVersion,
    ReceivedThroughputReportVersion,
    ParticipationDeterminationVersion,
    DeterminationBasis,
    MainModel,
]

TOOL_CLASS = GreenvilleOrganics
