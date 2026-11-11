"""MorrowProperty building-manager workspace for the KestrelLift safety cycle.

Morrow Property Management owns service requests (drafted locally, exported to
Apex Lift Service) and building-access records, and tracks compliance notices
imported from Kestrel Buildings. Permit decisions stay with Kestrel Buildings.
"""

import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


PRIORITY_VALUES = {"LOW", "NORMAL", "HIGH", "EMERGENCY"}
SYMPTOM_VALUES = {"DOOR_REVERSAL", "LEVELING", "CONTROLLER_FAULT", "ENTRAPMENT", "OTHER"}
REQUEST_STATUS_VALUES = {"SUBMITTED", "WITHDRAWN", "RETIRED"}
PERMIT_STATUS_VALUES = {"ACTIVE", "SUSPENDED", "REVOKED"}
NEXT_ACTION_VALUES = {"NONE", "REPAIR_REQUIRED", "REINSPECTION_REQUIRED", "STOP_OPERATION"}
NOTICE_STATUS_VALUES = {"ISSUED", "RETIRED"}
CHANGE_TYPE_VALUES = {"AMEND", "WITHDRAW", "RETIRE"}

TERMINAL_REQUEST_STATUSES = {"WITHDRAWN", "RETIRED"}

_UTC_INSTANT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# --------------------------------------------------------------------------- #
# small pure helpers
# --------------------------------------------------------------------------- #
def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_utc_second_instant(value):
    """Parse a strict second-precision UTC ISO 8601 instant ending in 'Z'."""
    if not isinstance(value, str) or not _UTC_INSTANT_RE.match(value):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _parse_instant(value):
    """Parse any ISO 8601 instant (with 'Z' or an offset) into aware UTC."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _valid_calendar_date(value) -> bool:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _local_year(instant: datetime, tz_name: str) -> int:
    try:
        tz = ZoneInfo(tz_name)
    except Exception:  # pragma: no cover - tz database unavailable
        tz = timezone.utc
    return instant.astimezone(tz).year


def _profile_key(site_id: str, unit_id: str) -> str:
    return "{}|{}".format(site_id, unit_id)


def _wire_request(row: "ServiceRequestVersion") -> dict:
    return {
        "request_id": row.request_id,
        "request_version": row.request_version,
        "supersedes_version": row.supersedes_version,
        "site_id": row.site_id,
        "unit_id": row.unit_id,
        "reported_at": row.reported_at,
        "priority": row.priority,
        "symptom_code": row.symptom_code,
        "description": row.description,
        "access_contact": row.access_contact,
        "status": row.status,
    }


def _request_view(row: "ServiceRequestVersion") -> dict:
    view = _wire_request(row)
    view["exported_at"] = row.exported_at
    return view


def _wire_notice(row: "ComplianceNoticeVersion") -> dict:
    return {
        "notice_id": row.notice_id,
        "notice_version": row.notice_version,
        "supersedes_version": row.supersedes_version,
        "site_id": row.site_id,
        "unit_id": row.unit_id,
        "report_id": row.report_id,
        "report_version": row.report_version,
        "permit_id": row.permit_id,
        "permit_status": row.permit_status,
        "permit_expires_on": row.permit_expires_on,
        "effective_date": row.effective_date,
        "next_action": row.next_action,
        "status": row.status,
    }


# --------------------------------------------------------------------------- #
# schema
# --------------------------------------------------------------------------- #
class Site(BaseModel):
    site_id: str = Field(description="Shared site key; S-0187 = Hollis Tower, S-0204 = Meridian Arcade.")
    name: str = Field(description="Building name, e.g. Hollis Tower.")
    address: str = Field(description="Street address in Kestrel City, Ohio.")


class Unit(BaseModel):
    unit_id: str = Field(description="Shared unit key; K-4412 = Hollis Tower Car 2, K-4501 = Meridian Arcade Car 1.")
    site_id: str = Field(description="Owning site key; a unit must always be paired with this site_id.")
    label: str = Field(description="Display label, e.g. Hollis Tower Car 2.")
    equipment_kind: str = Field(description="Equipment kind, e.g. passenger elevator.")


class BuildingAccessProfile(BaseModel):
    site_id: str = Field(description="Owning site key of the unit profile.")
    unit_id: str = Field(description="Unit whose access arrangements are described.")
    access_contact: str = Field(
        min_length=1,
        description="Non-empty free-text contact and access instruction snapshotted into a service request at export time.",
    )


class ServiceRequestVersion(BaseModel):
    version_key: str = Field(description="Local storage key, request_id#request_version.")
    request_id: str = Field(description="Business ID such as SR-2026-0017; fixed across versions.")
    request_version: int = Field(ge=1, description="Positive version; currentness is the highest version for the request_id.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version of the same request_id, or null only on v1."
    )
    site_id: str = Field(description="Shared site key; fixed across same-ID versions.")
    unit_id: str = Field(description="Shared unit key; fixed across same-ID versions and must belong to site_id.")
    reported_at: str = Field(description="UTC observation instant, ISO 8601 with Z; fixed across same-ID versions.")
    priority: Literal["LOW", "NORMAL", "HIGH", "EMERGENCY"] = Field(description="Report priority.")
    symptom_code: Literal["DOOR_REVERSAL", "LEVELING", "CONTROLLER_FAULT", "ENTRAPMENT", "OTHER"] = Field(
        description="Reported symptom category."
    )
    description: str = Field(min_length=1, description="Non-empty free-text outage description.")
    access_contact: str = Field(min_length=1, description="Free-text access snapshot carried on this version.")
    status: Literal["SUBMITTED", "WITHDRAWN", "RETIRED"] = Field(description="Request status; WITHDRAWN and RETIRED are terminal.")
    exported_at: Optional[str] = Field(
        default=None, description="Local export timestamp, null while unsent; not a peer delivery or work acknowledgment."
    )


class ComplianceNoticeVersion(BaseModel):
    version_key: str = Field(description="Local storage key, notice_id#notice_version.")
    notice_id: str = Field(description="Business notice ID such as CN-2026-0075; fixed across versions.")
    notice_version: int = Field(ge=1, description="Positive version; currentness is the highest version for the notice_id.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version of the same notice_id, or null only on v1."
    )
    site_id: str = Field(description="Shared site key; fixed across same-ID versions.")
    unit_id: str = Field(description="Shared unit key; fixed across same-ID versions and must belong to site_id.")
    report_id: str = Field(description="Peer-owned inspection report ID; preserved verbatim without local existence.")
    report_version: int = Field(ge=1, description="Peer-owned report version; preserved verbatim.")
    permit_id: str = Field(description="Peer-owned permit ID; preserved verbatim without local permit registry.")
    permit_status: Literal["ACTIVE", "SUSPENDED", "REVOKED"] = Field(description="Permit status stated by Kestrel Buildings.")
    permit_expires_on: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$", description="Permit expiry calendar date read in America/New_York."
    )
    effective_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$", description="Notice effective calendar date read in America/New_York."
    )
    next_action: Literal["NONE", "REPAIR_REQUIRED", "REINSPECTION_REQUIRED", "STOP_OPERATION"] = Field(
        description="Required building-side next action stated by Kestrel Buildings."
    )
    status: Literal["ISSUED", "RETIRED"] = Field(description="Notice status; RETIRED is terminal.")


def _default_sites() -> Dict[str, Site]:
    rows = [
        Site(site_id="S-0187", name="Hollis Tower", address="410 Kestrel Avenue"),
        Site(site_id="S-0204", name="Meridian Arcade", address="77 Kestrel Street"),
    ]
    return {row.site_id: row for row in rows}


def _default_units() -> Dict[str, Unit]:
    rows = [
        Unit(unit_id="K-4412", site_id="S-0187", label="Hollis Tower Car 2", equipment_kind="passenger elevator"),
        Unit(unit_id="K-4501", site_id="S-0204", label="Meridian Arcade Car 1", equipment_kind="passenger elevator"),
    ]
    return {row.unit_id: row for row in rows}


def _default_access_profiles() -> Dict[str, BuildingAccessProfile]:
    rows = [
        BuildingAccessProfile(
            site_id="S-0187",
            unit_id="K-4412",
            access_contact="Morrow Property building manager on duty",
        ),
        BuildingAccessProfile(
            site_id="S-0204",
            unit_id="K-4501",
            access_contact="Meridian Arcade front desk; call 555-0142 on arrival",
        ),
    ]
    return {_profile_key(row.site_id, row.unit_id): row for row in rows}


def _default_service_request_versions() -> Dict[str, ServiceRequestVersion]:
    opening = ServiceRequestVersion(
        version_key="SR-2026-0017#1",
        request_id="SR-2026-0017",
        request_version=1,
        supersedes_version=None,
        site_id="S-0187",
        unit_id="K-4412",
        reported_at="2026-07-20T13:40:00Z",
        priority="HIGH",
        symptom_code="DOOR_REVERSAL",
        description="Car 2 door reverses repeatedly at the lobby landing.",
        access_contact="Morrow Property building manager on duty",
        status="SUBMITTED",
        exported_at="2026-07-20T13:55:00Z",
    )
    return {opening.version_key: opening}


class MorrowPropertyState(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current simulation instant in ISO 8601 UTC; tools read 'now' from it and stamp exports with it.",
    )
    time_zone: str = Field(
        default="America/New_York",
        description="IANA time zone in which calendar dates and business-ID years are read.",
    )
    sites: Dict[str, Site] = Field(default_factory=_default_sites, description="Reference sites keyed by site_id.")
    units: Dict[str, Unit] = Field(default_factory=_default_units, description="Reference units keyed by unit_id.")
    access_profiles: Dict[str, BuildingAccessProfile] = Field(
        default_factory=_default_access_profiles, description="Building access profiles keyed by 'site_id|unit_id'."
    )
    service_request_versions: Dict[str, ServiceRequestVersion] = Field(
        default_factory=_default_service_request_versions,
        description="Service-request versions keyed by 'request_id#request_version'.",
    )
    compliance_notice_versions: Dict[str, ComplianceNoticeVersion] = Field(
        default_factory=dict,
        description="Received compliance-notice versions keyed by 'notice_id#notice_version'.",
    )


DATABASE_SCHEMA = [
    Site,
    Unit,
    BuildingAccessProfile,
    ServiceRequestVersion,
    ComplianceNoticeVersion,
    MorrowPropertyState,
]


AUTHORING_POLICY = {
    "seed": [
        "/sites",
        "/units",
        "/access_profiles",
        "/service_request_versions",
    ],
    "advance": [
        "/compliance_notice_versions",
    ],
    "protected": [
        "/current_time",
        "/time_zone",
        "/sites/*/site_id",
        "/units/*/unit_id",
        "/units/*/site_id",
        "/service_request_versions/*/version_key",
        "/service_request_versions/*/request_id",
        "/service_request_versions/*/request_version",
        "/service_request_versions/*/exported_at",
        "/compliance_notice_versions/*/version_key",
        "/compliance_notice_versions/*/notice_id",
        "/compliance_notice_versions/*/notice_version",
    ],
    "collections": {
        "/service_request_versions": {"key": "version_key"},
        "/compliance_notice_versions": {"key": "version_key"},
    },
}


# --------------------------------------------------------------------------- #
# authoring validation (domain invariants only)
# --------------------------------------------------------------------------- #
def _authoring_pair(row: dict, label: str, sites: dict, units: dict) -> None:
    site_id = row.get("site_id")
    unit_id = row.get("unit_id")
    if site_id not in sites:
        raise ValueError(
            "{}: field site_id is {!r}, which is not a reference site; accepted sites are {}".format(
                label, site_id, sorted(sites)
            )
        )
    unit = units.get(unit_id)
    if unit is None:
        raise ValueError(
            "{}: field unit_id is {!r}, which is not a reference unit; accepted units are {}".format(
                label, unit_id, sorted(units)
            )
        )
    if unit.get("site_id") != site_id:
        raise ValueError(
            "{}: field unit_id {} belongs to site {!r}, not {!r}; supply the matching (site_id, unit_id) pair".format(
                label, unit_id, unit.get("site_id"), site_id
            )
        )


def _authoring_chain(rows: List[dict], label: str, version_field: str, terminal_only_highest: Optional[set]) -> None:
    rows = sorted(rows, key=lambda r: r.get(version_field) or 0)
    versions = [r.get(version_field) for r in rows]
    if versions != list(range(1, len(rows) + 1)):
        raise ValueError(
            "{}: field {} must run contiguously from 1; found {}. Accepted next version is {}".format(
                label, version_field, versions, len(rows) + 1
            )
        )
    first = rows[0]
    for index, row in enumerate(rows):
        expected = None if index == 0 else versions[index - 1]
        if row.get("supersedes_version") != expected:
            raise ValueError(
                "{} v{}: field supersedes_version is {!r}; accepted value is {!r}".format(
                    label, versions[index], row.get("supersedes_version"), expected
                )
            )
        for fixed in ("site_id", "unit_id"):
            if row.get(fixed) != first.get(fixed):
                raise ValueError(
                    "{} v{}: field {} is fixed across versions; expected {!r}, got {!r}".format(
                        label, versions[index], fixed, first.get(fixed), row.get(fixed)
                    )
                )
        if terminal_only_highest and row.get("status") in terminal_only_highest and index != len(rows) - 1:
            raise ValueError(
                "{} v{}: field status is {!r}, which is terminal and may only appear on the highest version; "
                "drop any higher version".format(label, versions[index], row.get("status"))
            )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authoring edits that break MorrowProperty's domain invariants."""
    sites = after.get("sites") or {}
    units = after.get("units") or {}
    requests = after.get("service_request_versions") or {}
    notices = after.get("compliance_notice_versions") or {}

    for key, row in requests.items():
        label = "service request {}".format(key)
        if row.get("version_key") != key:
            raise ValueError("{}: field version_key is {!r}; accepted value is {!r}".format(label, row.get("version_key"), key))
        expected_key = "{}#{}".format(row.get("request_id"), row.get("request_version"))
        if key != expected_key:
            raise ValueError(
                "{}: storage key must be request_id#request_version, i.e. {!r}".format(label, expected_key)
            )
        _authoring_pair(row, label, sites, units)

    for key, row in notices.items():
        label = "compliance notice {}".format(key)
        if row.get("version_key") != key:
            raise ValueError("{}: field version_key is {!r}; accepted value is {!r}".format(label, row.get("version_key"), key))
        expected_key = "{}#{}".format(row.get("notice_id"), row.get("notice_version"))
        if key != expected_key:
            raise ValueError(
                "{}: storage key must be notice_id#notice_version, i.e. {!r}".format(label, expected_key)
            )
        _authoring_pair(row, label, sites, units)

    for key, row in (after.get("access_profiles") or {}).items():
        label = "building access profile {}".format(key)
        if key != _profile_key(row.get("site_id"), row.get("unit_id")):
            raise ValueError(
                "{}: storage key must be site_id|unit_id, i.e. {!r}".format(label, _profile_key(row.get("site_id"), row.get("unit_id")))
            )
        _authoring_pair(row, label, sites, units)
        if not (row.get("access_contact") or "").strip():
            raise ValueError("{}: field access_contact must be non-empty".format(label))

    grouped_requests: Dict[str, List[dict]] = {}
    for row in requests.values():
        grouped_requests.setdefault(row.get("request_id"), []).append(row)
    for request_id, rows in grouped_requests.items():
        _authoring_chain(rows, "service request {}".format(request_id), "request_version", TERMINAL_REQUEST_STATUSES)
        first = sorted(rows, key=lambda r: r.get("request_version"))[0]
        for row in rows:
            if row.get("reported_at") != first.get("reported_at"):
                raise ValueError(
                    "service request {} v{}: field reported_at is fixed across versions; expected {!r}, got {!r}".format(
                        request_id, row.get("request_version"), first.get("reported_at"), row.get("reported_at")
                    )
                )

    grouped_notices: Dict[str, List[dict]] = {}
    for row in notices.values():
        grouped_notices.setdefault(row.get("notice_id"), []).append(row)
    for notice_id, rows in grouped_notices.items():
        _authoring_chain(rows, "compliance notice {}".format(notice_id), "notice_version", {"RETIRED"})

    if mode != "seed":
        for key, old in (before.get("service_request_versions") or {}).items():
            new = requests.get(key)
            if old.get("exported_at") is None:
                continue  # unsent drafts may be edited, discarded or exported
            if new is None:
                raise ValueError(
                    "service request {}: an exported version may not be deleted; restore the record unchanged".format(key)
                )
            if new != old:
                changed = sorted(f for f in set(old) | set(new) if old.get(f) != new.get(f))
                raise ValueError(
                    "service request {}: exported history may not be edited; field(s) {} changed. "
                    "Use a higher version through the export handoff instead".format(key, changed)
                )
        for key, old in (before.get("compliance_notice_versions") or {}).items():
            new = notices.get(key)
            if new is None:
                raise ValueError(
                    "compliance notice {}: a received version may not be deleted; restore the record unchanged".format(key)
                )
            if new != old:
                changed = sorted(f for f in set(old) | set(new) if old.get(f) != new.get(f))
                raise ValueError(
                    "compliance notice {}: a received wire version is retained verbatim; field(s) {} changed. "
                    "A correction must arrive as a higher notice version through import_compliance_notice".format(key, changed)
                )


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class MorrowProperty:
    """Morrow Property Management building-manager workspace for KestrelLift."""

    def __init__(self, config: dict):
        self.config = MorrowPropertyState(**config)

    # -- internal helpers --------------------------------------------------- #
    def _working_copy(self) -> MorrowPropertyState:
        return MorrowPropertyState(**self.config.model_dump())

    def _commit(self, candidate: MorrowPropertyState) -> None:
        validated = MorrowPropertyState(**candidate.model_dump())
        self.config = validated

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
        return parsed

    def _pair_error(self, site_id, unit_id) -> Optional[dict]:
        if not isinstance(site_id, str) or not site_id.strip():
            return _error("INVALID_FIELD", "site_id must be a non-empty string; got {!r}.".format(site_id), "site_id")
        if not isinstance(unit_id, str) or not unit_id.strip():
            return _error("INVALID_FIELD", "unit_id must be a non-empty string; got {!r}.".format(unit_id), "unit_id")
        if site_id not in self.config.sites:
            return _error(
                "UNKNOWN_SITE",
                "site_id {} is not a reference site; accepted sites are {}.".format(site_id, sorted(self.config.sites)),
                "site_id",
            )
        unit = self.config.units.get(unit_id)
        if unit is None:
            return _error(
                "UNKNOWN_UNIT",
                "unit_id {} is not a reference unit; accepted units are {}.".format(unit_id, sorted(self.config.units)),
                "unit_id",
            )
        if unit.site_id != site_id:
            return _error(
                "UNIT_SITE_MISMATCH",
                "unit_id {} belongs to site {}, not {}; supply the matching (site_id, unit_id) pair.".format(
                    unit_id, unit.site_id, site_id
                ),
                "unit_id",
            )
        return None

    def _reported_at_error(self, reported_at) -> Optional[dict]:
        if not isinstance(reported_at, str) or not _UTC_INSTANT_RE.match(reported_at):
            return _error(
                "INVALID_FIELD",
                "reported_at must be an ISO 8601 UTC instant with 'Z' and second precision, "
                "e.g. 2026-07-20T13:40:00Z; got {!r}.".format(reported_at),
                "reported_at",
            )
        parsed = _parse_utc_second_instant(reported_at)
        if parsed is None:
            return _error(
                "INVALID_FIELD",
                "reported_at {!r} is not a real calendar instant.".format(reported_at),
                "reported_at",
            )
        if parsed > self._now():
            return _error(
                "REPORTED_AT_IN_FUTURE",
                "reported_at {} is later than the current time {}; report the observed instant or earlier.".format(
                    reported_at, self.config.current_time
                ),
                "reported_at",
            )
        return None

    def _profile(self, site_id: str, unit_id: str) -> Optional[BuildingAccessProfile]:
        return self.config.access_profiles.get(_profile_key(site_id, unit_id))

    def _request_rows(self, request_id: str) -> List[ServiceRequestVersion]:
        rows = [row for row in self.config.service_request_versions.values() if row.request_id == request_id]
        rows.sort(key=lambda row: row.request_version)
        return rows

    def _notice_rows(self, notice_id: str) -> List[ComplianceNoticeVersion]:
        rows = [row for row in self.config.compliance_notice_versions.values() if row.notice_id == notice_id]
        rows.sort(key=lambda row: row.notice_version)
        return rows

    def _next_request_id(self, state: MorrowPropertyState) -> str:
        year = _local_year(_parse_instant(state.current_time) or self._now(), state.time_zone)
        prefix = "SR-{}-".format(year)
        taken = {row.request_id for row in state.service_request_versions.values()}
        highest = 0
        for request_id in taken:
            if request_id.startswith(prefix):
                suffix = request_id[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        number = highest + 1
        while "{}{:04d}".format(prefix, number) in taken:
            number += 1
        return "{}{:04d}".format(prefix, number)

    # ------------------------------------------------------------------ #
    # reference reads
    # ------------------------------------------------------------------ #
    @tool
    def list_sites(self) -> dict:
        """List the Morrow-managed reference sites with their elevator units.

        Use this first to obtain a valid (site_id, unit_id) pair for service
        requests, building-access records and compliance-notice filters. Read-only.

        Returns:
            Object with a `sites` list; each site carries site_id, name, address and
            a `units` list of unit_id, label and equipment_kind.
        """
        sites = []
        for site in sorted(self.config.sites.values(), key=lambda row: row.site_id):
            units = [
                {
                    "unit_id": unit.unit_id,
                    "label": unit.label,
                    "equipment_kind": unit.equipment_kind,
                }
                for unit in sorted(self.config.units.values(), key=lambda row: row.unit_id)
                if unit.site_id == site.site_id
            ]
            sites.append(
                {
                    "site_id": site.site_id,
                    "name": site.name,
                    "address": site.address,
                    "units": units,
                }
            )
        return {"sites": sites}

    @tool
    def get_building_access(self, site_id: str, unit_id: str) -> dict:
        """Read the maintained building-access contact for a site/unit.

        Read this before drafting or revising a request to see the access_contact
        text that a future active export will snapshot. Read-only.

        Args:
            site_id: Shared site key, e.g. S-0187.
            unit_id: Shared unit key belonging to site_id, e.g. K-4412.

        Returns:
            Object with site_id, unit_id and access_contact, or an `error` envelope
            for an unknown unit/site pair or an unmaintained profile.
        """
        pair_error = self._pair_error(site_id, unit_id)
        if pair_error is not None:
            return pair_error
        profile = self._profile(site_id, unit_id)
        if profile is None:
            return _error(
                "ACCESS_PROFILE_NOT_FOUND",
                "no building access profile is maintained for ({}, {}); create one with "
                "update_building_access.".format(site_id, unit_id),
                "unit_id",
            )
        return {
            "site_id": profile.site_id,
            "unit_id": profile.unit_id,
            "access_contact": profile.access_contact,
        }

    @tool
    def update_building_access(self, site_id: str, unit_id: str, access_contact: str) -> dict:
        """Maintain the access contact that future active service-request exports snapshot.

        Applies to future SUBMITTED exports only: already-exported versions keep the
        snapshot they were sent with. Nothing is sent to Apex Lift Service.

        Args:
            site_id: Shared site key, e.g. S-0204.
            unit_id: Shared unit key belonging to site_id, e.g. K-4501.
            access_contact: Non-empty free-text contact and access instruction.

        Returns:
            Object with the updated site_id, unit_id and access_contact, or an `error`
            envelope for an unknown pair or empty contact text.
        """
        pair_error = self._pair_error(site_id, unit_id)
        if pair_error is not None:
            return pair_error
        if not isinstance(access_contact, str) or not access_contact.strip():
            return _error(
                "INVALID_FIELD",
                "access_contact must be non-empty free text; got {!r}.".format(access_contact),
                "access_contact",
            )
        candidate = self._working_copy()
        candidate.access_profiles[_profile_key(site_id, unit_id)] = BuildingAccessProfile(
            site_id=site_id, unit_id=unit_id, access_contact=access_contact
        )
        result = {"site_id": site_id, "unit_id": unit_id, "access_contact": access_contact}
        self._commit(candidate)
        return result

    # ------------------------------------------------------------------ #
    # service request authoring
    # ------------------------------------------------------------------ #
    @tool
    def create_service_request_draft(
        self,
        site_id: str,
        unit_id: str,
        reported_at: str,
        priority: Literal["LOW", "NORMAL", "HIGH", "EMERGENCY"],
        symptom_code: Literal["DOOR_REVERSAL", "LEVELING", "CONTROLLER_FAULT", "ENTRAPMENT", "OTHER"],
        description: str,
    ) -> dict:
        """Start an unsent service-request draft for a unit outage.

        Allocates a new SR-2026-#### business ID at version 1, snapshots the current
        building-access contact, and leaves the request unsent (exported_at null).
        Nothing reaches Apex Lift Service until export_service_request.

        Args:
            site_id: Shared site key, e.g. S-0204.
            unit_id: Shared unit key belonging to site_id, e.g. K-4501.
            reported_at: Observed UTC instant, strict ISO 8601 with Z, not later than
                the current time, e.g. 2026-07-20T13:55:00Z.
            priority: LOW, NORMAL, HIGH or EMERGENCY.
            symptom_code: DOOR_REVERSAL, LEVELING, CONTROLLER_FAULT, ENTRAPMENT or OTHER.
            description: Non-empty free-text outage description.

        Returns:
            The draft record: all wire fields plus exported_at null. Pass request_id
            and request_version to update_service_request_draft, discard_service_request_draft
            or export_service_request.
        """
        pair_error = self._pair_error(site_id, unit_id)
        if pair_error is not None:
            return pair_error
        reported_error = self._reported_at_error(reported_at)
        if reported_error is not None:
            return reported_error
        if not isinstance(priority, str) or priority not in PRIORITY_VALUES:
            return _error(
                "INVALID_FIELD",
                "priority must be one of {}; got {!r}.".format(sorted(PRIORITY_VALUES), priority),
                "priority",
            )
        if not isinstance(symptom_code, str) or symptom_code not in SYMPTOM_VALUES:
            return _error(
                "INVALID_FIELD",
                "symptom_code must be one of {}; got {!r}.".format(sorted(SYMPTOM_VALUES), symptom_code),
                "symptom_code",
            )
        if not isinstance(description, str) or not description.strip():
            return _error(
                "INVALID_FIELD",
                "description must be non-empty free text; got {!r}.".format(description),
                "description",
            )
        profile = self._profile(site_id, unit_id)
        if profile is None:
            return _error(
                "ACCESS_PROFILE_NOT_FOUND",
                "no building access profile is maintained for ({}, {}); set one with "
                "update_building_access first.".format(site_id, unit_id),
                "unit_id",
            )
        candidate = self._working_copy()
        request_id = self._next_request_id(candidate)
        try:
            row = ServiceRequestVersion(
                version_key="{}#1".format(request_id),
                request_id=request_id,
                request_version=1,
                supersedes_version=None,
                site_id=site_id,
                unit_id=unit_id,
                reported_at=reported_at,
                priority=priority,
                symptom_code=symptom_code,
                description=description,
                access_contact=profile.access_contact,
                status="SUBMITTED",
                exported_at=None,
            )
        except ValidationError as exc:
            return _error("INVALID_FIELD", "draft rejected: {}.".format(exc.errors()[0].get("msg", "invalid value")))
        candidate.service_request_versions[row.version_key] = row
        result = _request_view(row)
        self._commit(candidate)
        return result

    @tool
    def update_service_request_draft(
        self,
        request_id: str,
        request_version: int,
        site_id: Optional[str] = None,
        unit_id: Optional[str] = None,
        reported_at: Optional[str] = None,
        priority: Optional[Literal["LOW", "NORMAL", "HIGH", "EMERGENCY"]] = None,
        symptom_code: Optional[Literal["DOOR_REVERSAL", "LEVELING", "CONTROLLER_FAULT", "ENTRAPMENT", "OTHER"]] = None,
        description: Optional[str] = None,
    ) -> dict:
        """Correct a field of an unsent service-request draft.

        Requires a draft whose exported_at is null, so the wrong values never reach Apex
        Lift Service. A version 1 draft may still have site_id, unit_id and reported_at
        corrected; a higher draft version keeps site_id, unit_id and reported_at fixed to
        the sent versions of the same business ID, so changing them there is refused. A
        post-send identity error needs an exported RETIRED version of the ID followed by a
        new business ID. Omitted fields keep their current value; access_contact is always
        re-snapshotted from the current building-access profile of the resulting
        site/unit.

        Args:
            request_id: Draft business ID, e.g. SR-2026-0042.
            request_version: Draft version to edit; must be unsent.
            site_id: Optional corrected shared site key (version 1 drafts only).
            unit_id: Optional corrected shared unit key belonging to the resulting site_id
                (version 1 drafts only).
            reported_at: Optional corrected UTC instant, strict ISO 8601 with Z, not later
                than the current time (version 1 drafts only).
            priority: Optional corrected priority: LOW, NORMAL, HIGH or EMERGENCY.
            symptom_code: Optional corrected symptom code.
            description: Optional corrected non-empty description.

        Returns:
            The updated draft record with exported_at null, or an `error` envelope when
            the version is unknown, already exported, or a value is invalid.
        """
        if not isinstance(request_id, str) or not request_id.strip():
            return _error("INVALID_FIELD", "request_id must be a non-empty string; got {!r}.".format(request_id), "request_id")
        if not _is_int(request_version) or request_version < 1:
            return _error(
                "INVALID_FIELD",
                "request_version must be a positive integer; got {!r}.".format(request_version),
                "request_version",
            )
        key = "{}#{}".format(request_id, request_version)
        row = self.config.service_request_versions.get(key)
        if row is None:
            return _error(
                "NOT_FOUND",
                "no service request {} version {} is stored; read list_service_requests for known versions.".format(
                    request_id, request_version
                ),
                "request_id",
            )
        if row.exported_at is not None:
            return _error(
                "DRAFT_ALREADY_EXPORTED",
                "service request {} version {} was exported at {} and may no longer be edited; "
                "prepare a higher version with prepare_service_request_version.".format(
                    request_id, request_version, row.exported_at
                ),
                "request_version",
            )
        if row.request_version > 1:
            for name, value in (("site_id", site_id), ("unit_id", unit_id), ("reported_at", reported_at)):
                if value is not None and value != getattr(row, name):
                    return _error(
                        "IDENTITY_FIXED_ACROSS_VERSIONS",
                        "service request {} version {} must keep {} as {!r} because {} is fixed "
                        "across versions of a business ID; only priority, symptom_code and "
                        "description may change here. A wrong site, unit or reported time needs "
                        "an exported RETIRED version of {} followed by a new business ID v1.".format(
                            request_id, row.request_version, name, getattr(row, name), name, request_id
                        ),
                        name,
                    )
        new_site = site_id if site_id is not None else row.site_id
        new_unit = unit_id if unit_id is not None else row.unit_id
        new_reported = reported_at if reported_at is not None else row.reported_at
        new_priority = priority if priority is not None else row.priority
        new_symptom = symptom_code if symptom_code is not None else row.symptom_code
        new_description = description if description is not None else row.description

        pair_error = self._pair_error(new_site, new_unit)
        if pair_error is not None:
            return pair_error
        reported_error = self._reported_at_error(new_reported)
        if reported_error is not None:
            return reported_error
        if not isinstance(new_priority, str) or new_priority not in PRIORITY_VALUES:
            return _error(
                "INVALID_FIELD",
                "priority must be one of {}; got {!r}.".format(sorted(PRIORITY_VALUES), new_priority),
                "priority",
            )
        if not isinstance(new_symptom, str) or new_symptom not in SYMPTOM_VALUES:
            return _error(
                "INVALID_FIELD",
                "symptom_code must be one of {}; got {!r}.".format(sorted(SYMPTOM_VALUES), new_symptom),
                "symptom_code",
            )
        if not isinstance(new_description, str) or not new_description.strip():
            return _error(
                "INVALID_FIELD",
                "description must be non-empty free text; got {!r}.".format(new_description),
                "description",
            )
        profile = self._profile(new_site, new_unit)
        if profile is None:
            return _error(
                "ACCESS_PROFILE_NOT_FOUND",
                "no building access profile is maintained for ({}, {}); set one with "
                "update_building_access first.".format(new_site, new_unit),
                "unit_id",
            )
        candidate = self._working_copy()
        try:
            updated = ServiceRequestVersion(
                version_key=key,
                request_id=row.request_id,
                request_version=row.request_version,
                supersedes_version=row.supersedes_version,
                site_id=new_site,
                unit_id=new_unit,
                reported_at=new_reported,
                priority=new_priority,
                symptom_code=new_symptom,
                description=new_description,
                access_contact=profile.access_contact,
                status=row.status,
                exported_at=None,
            )
        except ValidationError as exc:
            return _error("INVALID_FIELD", "draft rejected: {}.".format(exc.errors()[0].get("msg", "invalid value")))
        candidate.service_request_versions[key] = updated
        result = _request_view(updated)
        self._commit(candidate)
        return result

    @tool
    def discard_service_request_draft(self, request_id: str, request_version: int) -> dict:
        """Discard an unsent service-request draft so no wire record is produced.

        Only an unsent version (exported_at null) may be discarded. Discarding a v1
        releases the business ID for reuse; discarding a later draft version leaves the
        prior exported version current and unchanged. Apex Lift Service is unaffected.

        Args:
            request_id: Draft business ID, e.g. SR-2026-0042.
            request_version: Draft version to discard; must be unsent.

        Returns:
            Object with request_id, request_version and discarded true, or an `error`
            envelope when the version is unknown or already exported.
        """
        if not isinstance(request_id, str) or not request_id.strip():
            return _error("INVALID_FIELD", "request_id must be a non-empty string; got {!r}.".format(request_id), "request_id")
        if not _is_int(request_version) or request_version < 1:
            return _error(
                "INVALID_FIELD",
                "request_version must be a positive integer; got {!r}.".format(request_version),
                "request_version",
            )
        key = "{}#{}".format(request_id, request_version)
        row = self.config.service_request_versions.get(key)
        if row is None:
            return _error(
                "NOT_FOUND",
                "no service request {} version {} is stored; read list_service_requests for known versions.".format(
                    request_id, request_version
                ),
                "request_id",
            )
        if row.exported_at is not None:
            return _error(
                "DRAFT_ALREADY_EXPORTED",
                "service request {} version {} was exported at {} and may not be discarded.".format(
                    request_id, request_version, row.exported_at
                ),
                "request_version",
            )
        candidate = self._working_copy()
        del candidate.service_request_versions[key]
        result = {"request_id": request_id, "request_version": request_version, "discarded": True}
        self._commit(candidate)
        return result

    @tool
    def prepare_service_request_version(
        self,
        request_id: str,
        change_type: Literal["AMEND", "WITHDRAW", "RETIRE"],
        priority: Optional[Literal["LOW", "NORMAL", "HIGH", "EMERGENCY"]] = None,
        symptom_code: Optional[Literal["DOOR_REVERSAL", "LEVELING", "CONTROLLER_FAULT", "ENTRAPMENT", "OTHER"]] = None,
        description: Optional[str] = None,
    ) -> dict:
        """Create an unsent higher version of a sent SUBMITTED service request.

        The current version must already be exported and still SUBMITTED, and no unsent
        draft may exist for the ID. AMEND keeps request_id, site_id, unit_id and
        reported_at, applies the supplied descriptive changes and re-snapshots
        access_contact, refusing a no-op. WITHDRAW and RETIRE accept no descriptive
        arguments, copy the current values and are terminal for the ID. The returned
        version is unsent until export_service_request.

        Args:
            request_id: Sent business ID to revise, e.g. SR-2026-0017.
            change_type: AMEND, WITHDRAW or RETIRE.
            priority: AMEND only: LOW, NORMAL, HIGH or EMERGENCY.
            symptom_code: AMEND only: DOOR_REVERSAL, LEVELING, CONTROLLER_FAULT, ENTRAPMENT or OTHER.
            description: AMEND only: corrected non-empty description.

        Returns:
            The new unsent version (current version + 1) with exported_at null, including
            request_version and supersedes_version for the export call.
        """
        if not isinstance(request_id, str) or not request_id.strip():
            return _error("INVALID_FIELD", "request_id must be a non-empty string; got {!r}.".format(request_id), "request_id")
        if not isinstance(change_type, str) or change_type not in CHANGE_TYPE_VALUES:
            return _error(
                "INVALID_FIELD",
                "change_type must be one of {}; got {!r}.".format(sorted(CHANGE_TYPE_VALUES), change_type),
                "change_type",
            )
        rows = self._request_rows(request_id)
        if not rows:
            return _error(
                "NOT_FOUND",
                "no service request {} is stored; read list_service_requests for known IDs.".format(request_id),
                "request_id",
            )
        current = rows[-1]
        if current.exported_at is None:
            return _error(
                "CURRENT_VERSION_UNSENT",
                "service request {} version {} has not been exported yet; edit or discard it, "
                "then export it before revising.".format(request_id, current.request_version),
                "request_id",
            )
        if current.status in TERMINAL_REQUEST_STATUSES:
            return _error(
                "REQUEST_TERMINAL",
                "service request {} is {} at version {}; that status is terminal, so file a new "
                "business ID for any further report.".format(request_id, current.status, current.request_version),
                "request_id",
            )
        unsent = [row for row in rows if row.exported_at is None]
        if unsent:
            return _error(
                "DRAFT_ALREADY_EXISTS",
                "service request {} already has unsent version {}; export or discard it first.".format(
                    request_id, unsent[-1].request_version
                ),
                "request_version",
            )

        supplied_descriptive = [value for value in (priority, symptom_code, description) if value is not None]
        new_version = current.request_version + 1
        if change_type in ("WITHDRAW", "RETIRE"):
            if supplied_descriptive:
                return _error(
                    "INVALID_ARGUMENT",
                    "change_type {} accepts no priority, symptom_code or description; only AMEND may "
                    "change descriptive values.".format(change_type),
                    "change_type",
                )
            new_priority = current.priority
            new_symptom = current.symptom_code
            new_description = current.description
            new_contact = current.access_contact
            new_status = "WITHDRAWN" if change_type == "WITHDRAW" else "RETIRED"
        else:
            new_priority = priority if priority is not None else current.priority
            new_symptom = symptom_code if symptom_code is not None else current.symptom_code
            new_description = description if description is not None else current.description
            if not isinstance(new_priority, str) or new_priority not in PRIORITY_VALUES:
                return _error(
                    "INVALID_FIELD",
                    "priority must be one of {}; got {!r}.".format(sorted(PRIORITY_VALUES), new_priority),
                    "priority",
                )
            if not isinstance(new_symptom, str) or new_symptom not in SYMPTOM_VALUES:
                return _error(
                    "INVALID_FIELD",
                    "symptom_code must be one of {}; got {!r}.".format(sorted(SYMPTOM_VALUES), new_symptom),
                    "symptom_code",
                )
            if not isinstance(new_description, str) or not new_description.strip():
                return _error(
                    "INVALID_FIELD",
                    "description must be non-empty free text; got {!r}.".format(new_description),
                    "description",
                )
            profile = self._profile(current.site_id, current.unit_id)
            if profile is None:
                return _error(
                    "ACCESS_PROFILE_NOT_FOUND",
                    "no building access profile is maintained for ({}, {}); set one with "
                    "update_building_access first.".format(current.site_id, current.unit_id),
                    "unit_id",
                )
            new_contact = profile.access_contact
            new_status = "SUBMITTED"
            if (
                new_priority == current.priority
                and new_symptom == current.symptom_code
                and new_description == current.description
                and new_contact == current.access_contact
            ):
                return _error(
                    "NO_CHANGES",
                    "AMEND would not change priority, symptom_code, description or the access_contact "
                    "snapshot of {} version {}; change a value or update the building access profile "
                    "before amending.".format(request_id, current.request_version),
                    "change_type",
                )

        candidate = self._working_copy()
        try:
            row = ServiceRequestVersion(
                version_key="{}#{}".format(request_id, new_version),
                request_id=request_id,
                request_version=new_version,
                supersedes_version=current.request_version,
                site_id=current.site_id,
                unit_id=current.unit_id,
                reported_at=current.reported_at,
                priority=new_priority,
                symptom_code=new_symptom,
                description=new_description,
                access_contact=new_contact,
                status=new_status,
                exported_at=None,
            )
        except ValidationError as exc:
            return _error("INVALID_FIELD", "version rejected: {}.".format(exc.errors()[0].get("msg", "invalid value")))
        candidate.service_request_versions[row.version_key] = row
        result = _request_view(row)
        self._commit(candidate)
        return result

    @tool
    def export_service_request(self, request_id: str, request_version: int) -> dict:
        """Export an unsent service-request version to Apex Lift Service.

        Marks the version exported at the current simulated time and returns the fixed
        11-key wire record. A SUBMITTED version re-snapshots access_contact from the
        current building-access profile; WITHDRAWN and RETIRED versions keep the prior
        snapshot. Version chain and fixed identity (site_id, unit_id, reported_at) are
        rechecked here. Export is not delivery, acceptance or a work acknowledgment.

        Args:
            request_id: Business service-request ID to export.
            request_version: Unsent draft version to export; must have exported_at null.

        Returns:
            The complete wire record: request_id, request_version, supersedes_version,
            site_id, unit_id, reported_at, priority, symptom_code, description,
            access_contact and status.
        """
        if not isinstance(request_id, str) or not request_id.strip():
            return _error("INVALID_FIELD", "request_id must be a non-empty string; got {!r}.".format(request_id), "request_id")
        if not _is_int(request_version) or request_version < 1:
            return _error(
                "INVALID_FIELD",
                "request_version must be a positive integer; got {!r}.".format(request_version),
                "request_version",
            )
        key = "{}#{}".format(request_id, request_version)
        row = self.config.service_request_versions.get(key)
        if row is None:
            return _error(
                "NOT_FOUND",
                "no service request {} version {} is stored; read list_service_requests for known versions.".format(
                    request_id, request_version
                ),
                "request_id",
            )
        if row.exported_at is not None:
            return _error(
                "ALREADY_EXPORTED",
                "service request {} version {} was already exported at {}; no acknowledgment field "
                "exists, so read it back with get_service_request.".format(request_id, request_version, row.exported_at),
                "request_version",
            )

        exported_rows = [item for item in self._request_rows(request_id) if item.exported_at is not None]
        exported_rows.sort(key=lambda item: item.request_version)
        if request_version == 1:
            if exported_rows:
                return _error(
                    "VERSION_CHAIN_INVALID",
                    "service request {} already has exported version {}; a new v1 may not be exported "
                    "for this ID.".format(request_id, exported_rows[-1].request_version),
                    "request_version",
                )
            if row.supersedes_version is not None:
                return _error(
                    "VERSION_CHAIN_INVALID",
                    "supersedes_version must be null on v1 of {}; got {!r}.".format(
                        request_id, row.supersedes_version
                    ),
                    "supersedes_version",
                )
            if row.status != "SUBMITTED":
                return _error(
                    "INVALID_TRANSITION",
                    "a new v1 of {} must be SUBMITTED; got {!r}.".format(request_id, row.status),
                    "status",
                )
        else:
            if not exported_rows:
                return _error(
                    "VERSION_CHAIN_INVALID",
                    "service request {} has no exported predecessor, so version {} cannot be exported; "
                    "export version 1 first.".format(request_id, request_version),
                    "request_version",
                )
            prior = exported_rows[-1]
            if prior.request_version != request_version - 1:
                return _error(
                    "VERSION_CHAIN_INVALID",
                    "service request {} version {} must be exported immediately after the current "
                    "exported version {}; got {!r} in the chain.".format(
                        request_id, request_version, prior.request_version, request_version
                    ),
                    "request_version",
                )
            if prior.status in TERMINAL_REQUEST_STATUSES:
                return _error(
                    "REQUEST_TERMINAL",
                    "service request {} is {} at exported version {}; that status is terminal, so no "
                    "higher version may be exported.".format(request_id, prior.status, prior.request_version),
                    "request_id",
                )
            if row.supersedes_version != prior.request_version:
                return _error(
                    "VERSION_CHAIN_INVALID",
                    "supersedes_version must be {} for {} version {}; got {!r}.".format(
                        prior.request_version, request_id, request_version, row.supersedes_version
                    ),
                    "supersedes_version",
                )
            for fixed in ("site_id", "unit_id", "reported_at"):
                if getattr(row, fixed) != getattr(prior, fixed):
                    return _error(
                        "IDENTITY_CHANGED",
                        "{} is fixed across versions of {}; exported version {} has {!r} but version {} "
                        "has {!r}. An identity error needs a RETIRED version of this ID followed by a new "
                        "business ID.".format(
                            fixed, request_id, prior.request_version, getattr(prior, fixed), request_version, getattr(row, fixed)
                        ),
                        fixed,
                    )
            if row.status not in REQUEST_STATUS_VALUES:
                return _error(
                    "INVALID_FIELD",
                    "status must be one of {}; got {!r}.".format(sorted(REQUEST_STATUS_VALUES), row.status),
                    "status",
                )

        pair_error = self._pair_error(row.site_id, row.unit_id)
        if pair_error is not None:
            return pair_error
        reported_error = self._reported_at_error(row.reported_at)
        if reported_error is not None:
            return reported_error
        if not row.description.strip():
            return _error(
                "INVALID_FIELD", "description must be non-empty free text.", "description"
            )

        access_contact = row.access_contact
        if row.status == "SUBMITTED":
            profile = self._profile(row.site_id, row.unit_id)
            if profile is None:
                return _error(
                    "ACCESS_PROFILE_NOT_FOUND",
                    "no building access profile is maintained for ({}, {}); set one with "
                    "update_building_access before exporting.".format(row.site_id, row.unit_id),
                    "unit_id",
                )
            access_contact = profile.access_contact

        candidate = self._working_copy()
        try:
            exported = ServiceRequestVersion(
                version_key=key,
                request_id=row.request_id,
                request_version=row.request_version,
                supersedes_version=row.supersedes_version,
                site_id=row.site_id,
                unit_id=row.unit_id,
                reported_at=row.reported_at,
                priority=row.priority,
                symptom_code=row.symptom_code,
                description=row.description,
                access_contact=access_contact,
                status=row.status,
                exported_at=self.config.current_time,
            )
        except ValidationError as exc:
            return _error("INVALID_FIELD", "export rejected: {}.".format(exc.errors()[0].get("msg", "invalid value")))
        candidate.service_request_versions[key] = exported
        result = _wire_request(exported)
        self._commit(candidate)
        return result

    # ------------------------------------------------------------------ #
    # service request reads
    # ------------------------------------------------------------------ #
    @tool
    def get_service_request(self, request_id: str, request_version: Optional[int] = None) -> dict:
        """Read a stored service-request version with its local export timestamp.

        Defaults to the highest local version for the ID, which may still be an unsent
        draft. Read-only.

        Args:
            request_id: Business service-request ID, e.g. SR-2026-0017.
            request_version: Specific version to read; omit for the highest local version.

        Returns:
            All wire fields plus exported_at, which is null for an unsent draft, or an
            `error` envelope when the request or requested version is not stored.
        """
        if not isinstance(request_id, str) or not request_id.strip():
            return _error("INVALID_FIELD", "request_id must be a non-empty string; got {!r}.".format(request_id), "request_id")
        rows = self._request_rows(request_id)
        if not rows:
            return _error(
                "NOT_FOUND",
                "no service request {} is stored; read list_service_requests for known IDs.".format(request_id),
                "request_id",
            )
        if request_version is None:
            return _request_view(rows[-1])
        if not _is_int(request_version) or request_version < 1:
            return _error(
                "INVALID_FIELD",
                "request_version must be a positive integer; got {!r}.".format(request_version),
                "request_version",
            )
        for row in rows:
            if row.request_version == request_version:
                return _request_view(row)
        return _error(
            "NOT_FOUND",
            "service request {} has no version {}; stored versions are {}.".format(
                request_id, request_version, [row.request_version for row in rows]
            ),
            "request_version",
        )

    @tool
    def list_service_requests(
        self,
        status: Optional[Literal["SUBMITTED", "WITHDRAWN", "RETIRED"]] = None,
        site_id: Optional[str] = None,
        unit_id: Optional[str] = None,
        current_only: bool = True,
        include_drafts: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List service requests by status, site, unit and currentness.

        Returns the highest local version per request_id by default; current_only false
        returns every stored version. Items are ordered by request_id then version.

        Args:
            status: Optional filter: SUBMITTED, WITHDRAWN or RETIRED.
            site_id: Optional shared site key filter.
            unit_id: Optional shared unit key filter; combine with site_id.
            current_only: When true, return only the highest version per request_id.
            include_drafts: When true, include unsent drafts (exported_at null).
            limit: Maximum rows to return; must be at least 1.
            offset: Number of rows to skip; must be 0 or greater.

        Returns:
            Object with `items` (each item carries all wire fields plus exported_at) and
            `total`, `limit`, `offset` for paging; `total` counts rows after filtering.
        """
        if status is not None and (not isinstance(status, str) or status not in REQUEST_STATUS_VALUES):
            return _error(
                "INVALID_FIELD",
                "status must be one of {}; got {!r}.".format(sorted(REQUEST_STATUS_VALUES), status),
                "status",
            )
        if site_id is not None and (not isinstance(site_id, str) or not site_id.strip()):
            return _error("INVALID_FIELD", "site_id must be a non-empty string; got {!r}.".format(site_id), "site_id")
        if site_id is not None and site_id not in self.config.sites:
            return _error(
                "UNKNOWN_SITE",
                "site_id {} is not a reference site; accepted sites are {}.".format(site_id, sorted(self.config.sites)),
                "site_id",
            )
        if unit_id is not None and (not isinstance(unit_id, str) or not unit_id.strip()):
            return _error("INVALID_FIELD", "unit_id must be a non-empty string; got {!r}.".format(unit_id), "unit_id")
        if unit_id is not None and unit_id not in self.config.units:
            return _error(
                "UNKNOWN_UNIT",
                "unit_id {} is not a reference unit; accepted units are {}.".format(unit_id, sorted(self.config.units)),
                "unit_id",
            )
        if not isinstance(current_only, bool):
            return _error(
                "INVALID_FIELD", "current_only must be a boolean; got {!r}.".format(current_only), "current_only"
            )
        if not isinstance(include_drafts, bool):
            return _error(
                "INVALID_FIELD", "include_drafts must be a boolean; got {!r}.".format(include_drafts), "include_drafts"
            )
        if not _is_int(limit) or limit < 1:
            return _error("INVALID_FIELD", "limit must be an integer of at least 1; got {!r}.".format(limit), "limit")
        if not _is_int(offset) or offset < 0:
            return _error("INVALID_FIELD", "offset must be an integer of 0 or greater; got {!r}.".format(offset), "offset")

        rows = list(self.config.service_request_versions.values())
        rows.sort(key=lambda row: (row.request_id, row.request_version))
        if current_only:
            highest: Dict[str, ServiceRequestVersion] = {}
            for row in rows:
                existing = highest.get(row.request_id)
                if existing is None or row.request_version > existing.request_version:
                    highest[row.request_id] = row
            rows = [row for row in rows if highest[row.request_id].version_key == row.version_key]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if site_id is not None:
            rows = [row for row in rows if row.site_id == site_id]
        if unit_id is not None:
            rows = [row for row in rows if row.unit_id == unit_id]
        if not include_drafts:
            rows = [row for row in rows if row.exported_at is not None]

        total = len(rows)
        page = rows[offset: offset + limit]
        return {
            "items": [_request_view(row) for row in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    # ------------------------------------------------------------------ #
    # compliance notice receive / read
    # ------------------------------------------------------------------ #
    @tool
    def import_compliance_notice(
        self,
        notice_id: str,
        notice_version: int,
        supersedes_version: Optional[int],
        site_id: str,
        unit_id: str,
        report_id: str,
        report_version: int,
        permit_id: str,
        permit_status: Literal["ACTIVE", "SUSPENDED", "REVOKED"],
        permit_expires_on: str,
        effective_date: str,
        next_action: Literal["NONE", "REPAIR_REQUIRED", "REINSPECTION_REQUIRED", "STOP_OPERATION"],
        status: Literal["ISSUED", "RETIRED"],
    ) -> dict:
        """Receive one complete compliance-notice version from Kestrel Buildings.

        Stores every wire value verbatim and makes this version current when it is the
        highest for its notice_id. The first receipt must be v1 with supersedes_version
        null; a later version must be current+1 and name the current version, with
        site_id and unit_id unchanged. report_id, report_version and permit_id are
        peer-owned references accepted without any local report or permit record. An
        exact duplicate, a version of a RETIRED notice, or a broken chain is refused
        with no write.

        Args:
            notice_id: Business notice ID, e.g. CN-2026-0075.
            notice_version: Positive version; the first receipt must be 1.
            supersedes_version: Immediately prior notice version, or null on v1.
            site_id: Shared site key; must match unit_id.
            unit_id: Shared unit key belonging to site_id, e.g. K-4412.
            report_id: Peer-owned inspection report ID, e.g. RPT-2026-0192.
            report_version: Positive peer-owned report version.
            permit_id: Peer-owned operating permit ID, e.g. OP-2026-0118.
            permit_status: ACTIVE, SUSPENDED or REVOKED.
            permit_expires_on: Permit expiry calendar date, YYYY-MM-DD.
            effective_date: Notice effective calendar date, YYYY-MM-DD.
            next_action: NONE, REPAIR_REQUIRED, REINSPECTION_REQUIRED or STOP_OPERATION.
            status: ISSUED or RETIRED.

        Returns:
            The stored notice version as the exact 13-key wire record; read it again with
            get_compliance_notice or list_compliance_notices. Duplicate and invalid-chain
            refusals return an `error` envelope and write nothing.
        """
        for name, value in (
            ("notice_id", notice_id),
            ("site_id", site_id),
            ("unit_id", unit_id),
            ("report_id", report_id),
            ("permit_id", permit_id),
        ):
            if not isinstance(value, str) or not value.strip():
                return _error(
                    "INVALID_FIELD", "{} must be a non-empty string; got {!r}.".format(name, value), name
                )
        if not _is_int(notice_version) or notice_version < 1:
            return _error(
                "INVALID_FIELD",
                "notice_version must be a positive integer; got {!r}.".format(notice_version),
                "notice_version",
            )
        if not _is_int(report_version) or report_version < 1:
            return _error(
                "INVALID_FIELD",
                "report_version must be a positive integer; got {!r}.".format(report_version),
                "report_version",
            )
        if supersedes_version is not None and (not _is_int(supersedes_version) or supersedes_version < 1):
            return _error(
                "INVALID_FIELD",
                "supersedes_version must be null or a positive integer; got {!r}.".format(supersedes_version),
                "supersedes_version",
            )
        if not isinstance(permit_status, str) or permit_status not in PERMIT_STATUS_VALUES:
            return _error(
                "INVALID_FIELD",
                "permit_status must be one of {}; got {!r}.".format(sorted(PERMIT_STATUS_VALUES), permit_status),
                "permit_status",
            )
        if not isinstance(next_action, str) or next_action not in NEXT_ACTION_VALUES:
            return _error(
                "INVALID_FIELD",
                "next_action must be one of {}; got {!r}.".format(sorted(NEXT_ACTION_VALUES), next_action),
                "next_action",
            )
        if not isinstance(status, str) or status not in NOTICE_STATUS_VALUES:
            return _error(
                "INVALID_FIELD",
                "status must be one of {}; got {!r}.".format(sorted(NOTICE_STATUS_VALUES), status),
                "status",
            )
        if not _valid_calendar_date(permit_expires_on):
            return _error(
                "INVALID_DATE",
                "permit_expires_on must be a real calendar date in YYYY-MM-DD form; got {!r}.".format(
                    permit_expires_on
                ),
                "permit_expires_on",
            )
        if not _valid_calendar_date(effective_date):
            return _error(
                "INVALID_DATE",
                "effective_date must be a real calendar date in YYYY-MM-DD form; got {!r}.".format(effective_date),
                "effective_date",
            )
        pair_error = self._pair_error(site_id, unit_id)
        if pair_error is not None:
            return pair_error

        existing = self._notice_rows(notice_id)
        if not existing:
            if notice_version != 1:
                return _error(
                    "VERSION_CHAIN_INVALID",
                    "the first received version of notice {} must be 1; got {}.".format(notice_id, notice_version),
                    "notice_version",
                )
            if supersedes_version is not None:
                return _error(
                    "VERSION_CHAIN_INVALID",
                    "supersedes_version must be null on v1 of {}; got {!r}.".format(notice_id, supersedes_version),
                    "supersedes_version",
                )
        else:
            current = existing[-1]
            if any(row.notice_version == notice_version for row in existing):
                return _error(
                    "DUPLICATE_NOTICE_VERSION",
                    "notice_id {} version {} is already stored; no write occurred. Stored versions are "
                    "{}.".format(notice_id, notice_version, [row.notice_version for row in existing]),
                    "notice_version",
                )
            if current.status == "RETIRED":
                return _error(
                    "NOTICE_RETIRED",
                    "notice_id {} is RETIRED at version {}; retirement is terminal and no later version "
                    "can be current.".format(notice_id, current.notice_version),
                    "notice_id",
                )
            if notice_version != current.notice_version + 1:
                return _error(
                    "VERSION_CHAIN_INVALID",
                    "notice_version for {} must be {} immediately after the current version {}; got "
                    "{}.".format(notice_id, current.notice_version + 1, current.notice_version, notice_version),
                    "notice_version",
                )
            if supersedes_version != current.notice_version:
                return _error(
                    "VERSION_CHAIN_INVALID",
                    "supersedes_version must be {} for {} version {}; got {!r}.".format(
                        current.notice_version, notice_id, notice_version, supersedes_version
                    ),
                    "supersedes_version",
                )
            if site_id != current.site_id or unit_id != current.unit_id:
                return _error(
                    "IDENTITY_CHANGED",
                    "site_id and unit_id are fixed across versions of {}; stored version {} has ({}, {}). "
                    "A wrong site or unit needs a RETIRED version followed by a new notice ID.".format(
                        notice_id, current.notice_version, current.site_id, current.unit_id
                    ),
                    "site_id",
                )

        key = "{}#{}".format(notice_id, notice_version)
        candidate = self._working_copy()
        try:
            row = ComplianceNoticeVersion(
                version_key=key,
                notice_id=notice_id,
                notice_version=notice_version,
                supersedes_version=supersedes_version,
                site_id=site_id,
                unit_id=unit_id,
                report_id=report_id,
                report_version=report_version,
                permit_id=permit_id,
                permit_status=permit_status,
                permit_expires_on=permit_expires_on,
                effective_date=effective_date,
                next_action=next_action,
                status=status,
            )
        except ValidationError as exc:
            return _error("INVALID_FIELD", "notice rejected: {}.".format(exc.errors()[0].get("msg", "invalid value")))
        candidate.compliance_notice_versions[key] = row
        result = _wire_notice(row)
        self._commit(candidate)
        return result

    @tool
    def get_compliance_notice(self, notice_id: str, notice_version: Optional[int] = None) -> dict:
        """Read a received compliance-notice version with every wire value verbatim.

        Defaults to the highest received version for the ID, which is the current one.
        Read-only; the notice is the building's only source of permit_status and
        permit_expires_on.

        Args:
            notice_id: Business notice ID, e.g. CN-2026-0075.
            notice_version: Specific version to read; omit for the highest received version.

        Returns:
            The exact 13-key wire record, or an `error` envelope when the notice or the
            requested version has not been received.
        """
        if not isinstance(notice_id, str) or not notice_id.strip():
            return _error("INVALID_FIELD", "notice_id must be a non-empty string; got {!r}.".format(notice_id), "notice_id")
        rows = self._notice_rows(notice_id)
        if not rows:
            return _error(
                "NOT_FOUND",
                "no compliance notice {} has been received; read list_compliance_notices for known IDs.".format(
                    notice_id
                ),
                "notice_id",
            )
        if notice_version is None:
            return _wire_notice(rows[-1])
        if not _is_int(notice_version) or notice_version < 1:
            return _error(
                "INVALID_FIELD",
                "notice_version must be a positive integer; got {!r}.".format(notice_version),
                "notice_version",
            )
        for row in rows:
            if row.notice_version == notice_version:
                return _wire_notice(row)
        return _error(
            "NOT_FOUND",
            "compliance notice {} has no stored version {}; stored versions are {}.".format(
                notice_id, notice_version, [row.notice_version for row in rows]
            ),
            "notice_version",
        )

    @tool
    def list_compliance_notices(
        self,
        site_id: Optional[str] = None,
        unit_id: Optional[str] = None,
        permit_status: Optional[Literal["ACTIVE", "SUSPENDED", "REVOKED"]] = None,
        next_action: Optional[Literal["NONE", "REPAIR_REQUIRED", "REINSPECTION_REQUIRED", "STOP_OPERATION"]] = None,
        status: Optional[Literal["ISSUED", "RETIRED"]] = None,
        current_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received compliance notices for building-side permit tracking.

        Returns the highest received version per notice_id by default; current_only false
        returns every stored version. Only an ISSUED current version is usable for permit
        tracking. Items are ordered by notice_id then version.

        Args:
            site_id: Optional shared site key filter.
            unit_id: Optional shared unit key filter; combine with site_id.
            permit_status: Optional filter: ACTIVE, SUSPENDED or REVOKED.
            next_action: Optional filter: NONE, REPAIR_REQUIRED, REINSPECTION_REQUIRED or
                STOP_OPERATION.
            status: Optional notice-status filter: ISSUED or RETIRED.
            current_only: When true, return only the highest version per notice_id.
            limit: Maximum rows to return; must be at least 1.
            offset: Number of rows to skip; must be 0 or greater.

        Returns:
            Object with `items` (exact 13-key wire records) and `total`, `limit`, `offset`
            for paging; `total` counts rows after filtering.
        """
        if site_id is not None and (not isinstance(site_id, str) or not site_id.strip()):
            return _error("INVALID_FIELD", "site_id must be a non-empty string; got {!r}.".format(site_id), "site_id")
        if site_id is not None and site_id not in self.config.sites:
            return _error(
                "UNKNOWN_SITE",
                "site_id {} is not a reference site; accepted sites are {}.".format(site_id, sorted(self.config.sites)),
                "site_id",
            )
        if unit_id is not None and (not isinstance(unit_id, str) or not unit_id.strip()):
            return _error("INVALID_FIELD", "unit_id must be a non-empty string; got {!r}.".format(unit_id), "unit_id")
        if unit_id is not None and unit_id not in self.config.units:
            return _error(
                "UNKNOWN_UNIT",
                "unit_id {} is not a reference unit; accepted units are {}.".format(unit_id, sorted(self.config.units)),
                "unit_id",
            )
        if permit_status is not None and (not isinstance(permit_status, str) or permit_status not in PERMIT_STATUS_VALUES):
            return _error(
                "INVALID_FIELD",
                "permit_status must be one of {}; got {!r}.".format(sorted(PERMIT_STATUS_VALUES), permit_status),
                "permit_status",
            )
        if next_action is not None and (not isinstance(next_action, str) or next_action not in NEXT_ACTION_VALUES):
            return _error(
                "INVALID_FIELD",
                "next_action must be one of {}; got {!r}.".format(sorted(NEXT_ACTION_VALUES), next_action),
                "next_action",
            )
        if status is not None and (not isinstance(status, str) or status not in NOTICE_STATUS_VALUES):
            return _error(
                "INVALID_FIELD",
                "status must be one of {}; got {!r}.".format(sorted(NOTICE_STATUS_VALUES), status),
                "status",
            )
        if not isinstance(current_only, bool):
            return _error(
                "INVALID_FIELD", "current_only must be a boolean; got {!r}.".format(current_only), "current_only"
            )
        if not _is_int(limit) or limit < 1:
            return _error("INVALID_FIELD", "limit must be an integer of at least 1; got {!r}.".format(limit), "limit")
        if not _is_int(offset) or offset < 0:
            return _error("INVALID_FIELD", "offset must be an integer of 0 or greater; got {!r}.".format(offset), "offset")

        rows = list(self.config.compliance_notice_versions.values())
        rows.sort(key=lambda row: (row.notice_id, row.notice_version))
        if current_only:
            highest: Dict[str, ComplianceNoticeVersion] = {}
            for row in rows:
                existing = highest.get(row.notice_id)
                if existing is None or row.notice_version > existing.notice_version:
                    highest[row.notice_id] = row
            rows = [row for row in rows if highest[row.notice_id].version_key == row.version_key]
        if site_id is not None:
            rows = [row for row in rows if row.site_id == site_id]
        if unit_id is not None:
            rows = [row for row in rows if row.unit_id == unit_id]
        if permit_status is not None:
            rows = [row for row in rows if row.permit_status == permit_status]
        if next_action is not None:
            rows = [row for row in rows if row.next_action == next_action]
        if status is not None:
            rows = [row for row in rows if row.status == status]

        total = len(rows)
        page = rows[offset: offset + limit]
        return {
            "items": [_wire_notice(row) for row in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }


TOOL_CLASS = MorrowProperty
