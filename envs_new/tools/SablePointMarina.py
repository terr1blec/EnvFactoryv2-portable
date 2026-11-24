"""SablePointMarina: dockmaster workspace for the 2026 spring commissioning."""

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

UTC = timezone.utc
OPENING_TIME = "2026-04-06T12:00:00+00:00"
SEASON_START = date(2026, 4, 1)
SEASON_END = date(2026, 6, 15)
SEASON_TEXT = "2026-04-01 through 2026-06-15"
READINESS_VALUES = ("READY", "NOT_READY", "WITHDRAWN")
COVERAGE_VALUES = ("BOUND", "BOUND_WITH_REQUIREMENTS", "DECLINED", "WITHDRAWN")
BOUND_STATUSES = ("BOUND", "BOUND_WITH_REQUIREMENTS")
HAULOUT_STATUSES = ("DRAFT", "EXPORTED", "DISCARDED")


# --------------------------------------------------------------------------- #
# generic helpers
# --------------------------------------------------------------------------- #
def _refuse(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_str(value) -> bool:
    return isinstance(value, str)


def _as_utc(value) -> Optional[datetime]:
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
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _parse_ts(value) -> Optional[datetime]:
    if not isinstance(value, str) or not value.endswith("Z"):
        return None
    return _as_utc(value)


def _utc_z(value) -> str:
    parsed = _as_utc(value)
    if parsed is None:
        return ""
    return parsed.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_date(value) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    shift = (6 - first.weekday()) % 7
    return first + timedelta(days=shift + 7 * (n - 1))


def _ny_offset(moment: datetime) -> timedelta:
    """US Eastern offset for an instant, from the statutory DST rules."""
    start = datetime.combine(_nth_sunday(moment.year, 3, 2), datetime.min.time(), tzinfo=UTC) + timedelta(hours=7)
    end = datetime.combine(_nth_sunday(moment.year, 11, 1), datetime.min.time(), tzinfo=UTC) + timedelta(hours=6)
    return timedelta(hours=-4) if start <= moment < end else timedelta(hours=-5)


def _ny_date(value) -> Optional[date]:
    moment = _as_utc(value)
    if moment is None:
        return None
    return (moment + _ny_offset(moment)).date()


def _normalize_prev(value):
    """Return (ok, normalized_previous_revision)."""
    if value is None or (isinstance(value, str) and value == "null"):
        return (True, None)
    if _is_int(value):
        return (True, value)
    return (False, None)


def _limit_value(value, default: int, cap: int) -> Optional[int]:
    if value is None:
        return default
    if not _is_int(value) or value < 1:
        return None
    return min(value, cap)


def _allocate(existing: List[str], prefix: str, width: int = 4) -> str:
    highest = 0
    for ident in existing:
        if ident.startswith(prefix):
            suffix = ident[len(prefix):]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
    number = highest + 1
    while True:
        candidate = f"{prefix}{number:0{width}d}"
        if candidate not in existing:
            return candidate
        number += 1


# --------------------------------------------------------------------------- #
# schema
# --------------------------------------------------------------------------- #
class Vessel(BaseModel):
    vessel_id: str = Field(description="VSL-#### identifier from the shared register.")
    vessel_name: str = Field(description="Display name of the vessel, e.g. Aster.")
    vessel_type: str = Field(description="Local vessel type such as sloop or powerboat.")
    vessel_length_ft: float = Field(description="Vessel length in decimal feet.", gt=0)
    owner_id: str = Field(description="OWN-#### owner reference from the shared register.")
    home_slip_code: str = Field(description="Home slip code such as B-14.")


class Slip(BaseModel):
    slip_code: str = Field(description="Slip code such as B-14 or C-06.")
    dock: str = Field(description="Dock or row letter.")
    max_length_ft: float = Field(description="Maximum vessel length in decimal feet.", gt=0)


class PolicyReference(BaseModel):
    policy_id: str = Field(description="POL-YYYY-#### identity from the shared register.")
    vessel_id: str = Field(description="Vessel covered by the policy reference.")
    owner_id: str = Field(description="Owner named on the policy reference.")
    insurer: str = Field(description="Carrier label, NorthReefMarine.")
    term_start: str = Field(description="America/New_York calendar date the term starts.")
    term_end: str = Field(description="America/New_York calendar date the term ends.")
    renewal_due: bool = Field(default=False, description="True when the term is due for renewal; informational only.")


class HaulOutRequest(BaseModel):
    row_id: str = Field(description="Local row key '<haulout_request_id>#<revision>'.")
    haulout_request_id: str = Field(description="Business ID HO-YYYY-####, fixed across revisions.")
    revision: int = Field(description="Wire revision starting at 1.", ge=1)
    previous_revision: Optional[int] = Field(default=None, description="Immediate prior exported revision, null at revision 1.")
    vessel_id: str = Field(description="VSL-#### from the register.")
    owner_id: str = Field(description="OWN-#### derived from the vessel register.")
    slip_code: str = Field(description="Slip code derived from the vessel home slip.")
    vessel_length_ft: float = Field(description="Vessel length in decimal feet copied from the register.", gt=0)
    requested_haul_date: str = Field(description="America/New_York calendar date requested for the haul-out.")
    work_summary: str = Field(description="Free-text scope from the marina.")
    submitted_at: Optional[str] = Field(default=None, description="ISO 8601 UTC Z export timestamp, null while unsent.")
    status: Literal["DRAFT", "EXPORTED", "DISCARDED"] = Field(description="Local status of this revision.")


class LaunchReadinessReport(BaseModel):
    row_id: str = Field(description="Local row key '<launch_readiness_id>#<revision>'.")
    launch_readiness_id: str = Field(description="Business ID LR-YYYY-####, fixed across revisions.")
    revision: int = Field(description="Revision starting at 1; highest held revision is current.", ge=1)
    previous_revision: Optional[int] = Field(default=None, description="Immediate prior revision of the same business ID, or null at revision 1.")
    vessel_id: str = Field(description="Vessel the yard reports on.")
    haulout_request_id: str = Field(description="Haul-out request the yard worked under.")
    work_order_id: str = Field(description="Opaque yard work-order ID.")
    readiness: Literal["READY", "NOT_READY", "WITHDRAWN"] = Field(description="Yard readiness value.")
    launch_date: str = Field(description="America/New_York calendar date the yard reports the vessel ready for.")
    outstanding_items: List[str] = Field(default_factory=list, description="Outstanding items emitted by the yard, stored verbatim.")
    inspected_at: str = Field(description="ISO 8601 UTC Z inspection timestamp.")


class CoverageConfirmation(BaseModel):
    row_id: str = Field(description="Local row key '<coverage_confirmation_id>#<revision>'.")
    coverage_confirmation_id: str = Field(description="Business ID CC-YYYY-####, fixed across revisions.")
    revision: int = Field(description="Revision starting at 1; highest held revision is current.", ge=1)
    previous_revision: Optional[int] = Field(default=None, description="Immediate prior revision of the same business ID, or null at revision 1.")
    policy_id: str = Field(description="POL-YYYY-#### policy the confirmation authorizes.")
    vessel_id: str = Field(description="Vessel covered by the confirmation.")
    owner_id: str = Field(description="Owner named on the confirmation.")
    status: Literal["BOUND", "BOUND_WITH_REQUIREMENTS", "DECLINED", "WITHDRAWN"] = Field(description="Insurer coverage status.")
    effective_date: str = Field(description="America/New_York inclusive coverage start date.")
    expiration_date: str = Field(description="America/New_York inclusive coverage end date.")
    annual_premium_cents: int = Field(description="Annual premium in integer US cents.", ge=0)
    survey_report_id: str = Field(description="Opaque upstream survey report ID; not required to exist locally.")
    survey_report_revision: int = Field(description="Upstream survey report revision relied on by the insurer.", ge=1)
    issued_at: str = Field(description="ISO 8601 UTC Z issuance timestamp.")


class LaunchEntry(BaseModel):
    launch_entry_id: str = Field(description="Generated local ID LE-YYYY-####.")
    vessel_id: str = Field(description="Launched vessel.")
    slip_code: str = Field(description="Target slip for the launch.")
    launch_date: str = Field(description="America/New_York calendar date of the custody event.")
    recorded_at: str = Field(description="ISO 8601 UTC Z timestamp when the entry was recorded.")
    launch_readiness_id: str = Field(description="Readiness business ID relied on.")
    launch_readiness_revision: int = Field(description="Readiness revision relied on.", ge=1)
    coverage_confirmation_id: str = Field(description="Coverage confirmation business ID relied on.")
    coverage_confirmation_revision: int = Field(description="Coverage confirmation revision relied on.", ge=1)
    policy_id: str = Field(description="Policy ID copied from the coverage confirmation.")
    status: Literal["ACTIVE", "VOIDED"] = Field(description="ACTIVE or VOIDED.")
    voided_at: Optional[str] = Field(default=None, description="ISO 8601 UTC Z void timestamp, null while ACTIVE.")


# --------------------------------------------------------------------------- #
# opening fixtures
# --------------------------------------------------------------------------- #
_DOCKS = (("A", 30.0), ("B", 40.0), ("C", 35.0), ("D", 45.0), ("E", 50.0), ("F", 36.0))


def _seed_vessels() -> Dict[str, Vessel]:
    vessels = [
        Vessel(
            vessel_id="VSL-0107",
            vessel_name="Aster",
            vessel_type="sloop",
            vessel_length_ft=32.5,
            owner_id="OWN-0231",
            home_slip_code="B-14",
        ),
        Vessel(
            vessel_id="VSL-0114",
            vessel_name="Gull",
            vessel_type="powerboat",
            vessel_length_ft=27.0,
            owner_id="OWN-0288",
            home_slip_code="C-06",
        ),
    ]
    return {vessel.vessel_id: vessel for vessel in vessels}


def _seed_slips() -> Dict[str, Slip]:
    slips: Dict[str, Slip] = {}
    for dock, max_length in _DOCKS:
        for number in range(1, 31):
            code = f"{dock}-{number:02d}"
            slips[code] = Slip(slip_code=code, dock=dock, max_length_ft=max_length)
    return slips


def _seed_policies() -> Dict[str, PolicyReference]:
    policy = PolicyReference(
        policy_id="POL-2026-4412",
        vessel_id="VSL-0107",
        owner_id="OWN-0231",
        insurer="NorthReefMarine",
        term_start="2025-06-01",
        term_end="2026-05-31",
        renewal_due=True,
    )
    return {policy.policy_id: policy}


def _seed_haulout_requests() -> Dict[str, HaulOutRequest]:
    row = HaulOutRequest(
        row_id="HO-2026-0019#1",
        haulout_request_id="HO-2026-0019",
        revision=1,
        previous_revision=None,
        vessel_id="VSL-0107",
        owner_id="OWN-0231",
        slip_code="B-14",
        vessel_length_ft=32.5,
        requested_haul_date="2026-04-14",
        work_summary="Annual haul-out: bottom paint, shaft log hose and seal replacement, engine 500-hour service",
        submitted_at="2026-04-05T13:20:00Z",
        status="EXPORTED",
    )
    return {row.row_id: row}


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Marina clock in ISO 8601 UTC; the only source of now.")
    vessels: Dict[str, Vessel] = Field(default_factory=_seed_vessels, description="Vessel register keyed by vessel_id.")
    slips: Dict[str, Slip] = Field(default_factory=_seed_slips, description="Slip register keyed by slip_code.")
    policies: Dict[str, PolicyReference] = Field(default_factory=_seed_policies, description="Policy identity references keyed by policy_id.")
    haulout_requests: Dict[str, HaulOutRequest] = Field(
        default_factory=_seed_haulout_requests,
        description="Marina haul-out request revisions keyed by row_id '<haulout_request_id>#<revision>'.",
    )
    launch_readiness: Dict[str, LaunchReadinessReport] = Field(
        default_factory=dict,
        description="Imported launch-readiness revisions keyed by row_id '<launch_readiness_id>#<revision>'.",
    )
    coverage_confirmations: Dict[str, CoverageConfirmation] = Field(
        default_factory=dict,
        description="Imported coverage confirmation revisions keyed by row_id '<coverage_confirmation_id>#<revision>'.",
    )
    launch_entries: Dict[str, LaunchEntry] = Field(default_factory=dict, description="Marina launch entries keyed by launch_entry_id.")


# --------------------------------------------------------------------------- #
# serializers and domain helpers
# --------------------------------------------------------------------------- #
def _wire_haulout(row: HaulOutRequest) -> dict:
    return {
        "haulout_request_id": row.haulout_request_id,
        "revision": row.revision,
        "previous_revision": row.previous_revision,
        "vessel_id": row.vessel_id,
        "owner_id": row.owner_id,
        "slip_code": row.slip_code,
        "vessel_length_ft": row.vessel_length_ft,
        "requested_haul_date": row.requested_haul_date,
        "work_summary": row.work_summary,
        "submitted_at": row.submitted_at,
    }


def _haulout_view(row: HaulOutRequest) -> dict:
    view = _wire_haulout(row)
    view["status"] = row.status
    return view


def _wire_readiness(row: LaunchReadinessReport) -> dict:
    return {
        "launch_readiness_id": row.launch_readiness_id,
        "revision": row.revision,
        "previous_revision": row.previous_revision,
        "vessel_id": row.vessel_id,
        "haulout_request_id": row.haulout_request_id,
        "work_order_id": row.work_order_id,
        "readiness": row.readiness,
        "launch_date": row.launch_date,
        "outstanding_items": list(row.outstanding_items),
        "inspected_at": row.inspected_at,
    }


def _wire_coverage(row: CoverageConfirmation) -> dict:
    return {
        "coverage_confirmation_id": row.coverage_confirmation_id,
        "revision": row.revision,
        "previous_revision": row.previous_revision,
        "policy_id": row.policy_id,
        "vessel_id": row.vessel_id,
        "owner_id": row.owner_id,
        "status": row.status,
        "effective_date": row.effective_date,
        "expiration_date": row.expiration_date,
        "annual_premium_cents": row.annual_premium_cents,
        "survey_report_id": row.survey_report_id,
        "survey_report_revision": row.survey_report_revision,
        "issued_at": row.issued_at,
    }


def _entry_view(row: LaunchEntry) -> dict:
    return {
        "launch_entry_id": row.launch_entry_id,
        "vessel_id": row.vessel_id,
        "slip_code": row.slip_code,
        "launch_date": row.launch_date,
        "recorded_at": row.recorded_at,
        "launch_readiness_id": row.launch_readiness_id,
        "launch_readiness_revision": row.launch_readiness_revision,
        "coverage_confirmation_id": row.coverage_confirmation_id,
        "coverage_confirmation_revision": row.coverage_confirmation_revision,
        "policy_id": row.policy_id,
        "status": row.status,
        "voided_at": row.voided_at,
    }


def _current_readiness_rows(config: MainModel) -> List[LaunchReadinessReport]:
    best: Dict[str, LaunchReadinessReport] = {}
    for row in config.launch_readiness.values():
        held = best.get(row.launch_readiness_id)
        if held is None or row.revision > held.revision:
            best[row.launch_readiness_id] = row
    return list(best.values())


def _current_coverage_rows(config: MainModel) -> List[CoverageConfirmation]:
    best: Dict[str, CoverageConfirmation] = {}
    for row in config.coverage_confirmations.values():
        held = best.get(row.coverage_confirmation_id)
        if held is None or row.revision > held.revision:
            best[row.coverage_confirmation_id] = row
    return list(best.values())


def _sort_moment(value) -> datetime:
    return _as_utc(value) or datetime(1970, 1, 1, tzinfo=UTC)


def _governing_readiness(config: MainModel, vessel_id: str) -> Optional[LaunchReadinessReport]:
    candidates = [row for row in _current_readiness_rows(config) if row.vessel_id == vessel_id]
    if not candidates:
        return None
    candidates.sort(key=lambda row: (_sort_moment(row.inspected_at), row.launch_readiness_id))
    return candidates[-1]


def _governing_coverage(config: MainModel, vessel_id: str, launch_day: date) -> Optional[CoverageConfirmation]:
    candidates = []
    for row in _current_coverage_rows(config):
        if row.vessel_id != vessel_id:
            continue
        effective = _parse_date(row.effective_date)
        expiration = _parse_date(row.expiration_date)
        if effective is None or expiration is None:
            continue
        if effective <= launch_day <= expiration:
            candidates.append(row)
    if not candidates:
        return None
    candidates.sort(key=lambda row: (_sort_moment(row.issued_at), row.coverage_confirmation_id))
    return candidates[-1]


def _exported_haulout_ids(config: MainModel, vessel_id: str) -> List[str]:
    return [
        row.haulout_request_id
        for row in config.haulout_requests.values()
        if row.status == "EXPORTED" and row.vessel_id == vessel_id
    ]


def _revision_map(rows: dict, id_field: str) -> Dict[str, Dict[int, dict]]:
    grouped: Dict[str, Dict[int, dict]] = {}
    for row in rows.values():
        grouped.setdefault(row.get(id_field), {})[row.get("revision")] = row
    return grouped


# --------------------------------------------------------------------------- #
# authoring policy
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": ["/vessels", "/slips", "/policies", "/haulout_requests"],
    "advance": ["/launch_readiness", "/coverage_confirmations"],
    "protected": [
        "/vessels/*/vessel_id",
        "/vessels/*/owner_id",
        "/slips/*/slip_code",
        "/policies/*/policy_id",
        "/haulout_requests/*/haulout_request_id",
        "/haulout_requests/*/revision",
    ],
    "collections": {
        "/vessels": {"key": "vessel_id"},
        "/slips": {"key": "slip_code"},
        "/policies": {"key": "policy_id"},
        "/haulout_requests": {"key": "row_id"},
        "/launch_readiness": {"key": "row_id"},
        "/coverage_confirmations": {"key": "row_id"},
        "/launch_entries": {"key": "launch_entry_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain links and copies an authored state must keep; never mutates inputs."""
    vessels = after.get("vessels") or {}
    slips = after.get("slips") or {}
    policies = after.get("policies") or {}
    haulouts = after.get("haulout_requests") or {}
    readiness = after.get("launch_readiness") or {}
    coverage = after.get("coverage_confirmations") or {}
    entries = after.get("launch_entries") or {}

    for key, row in haulouts.items():
        ident = row.get("haulout_request_id")
        revision = row.get("revision")
        if key != f"{ident}#{revision}":
            raise ValueError(f"haulout request row key {key!r} must be {ident}#{revision}")
        vessel = vessels.get(row.get("vessel_id"))
        if vessel is None:
            raise ValueError(f"haulout request {ident} revision {revision} names vessel_id {row.get('vessel_id')!r}, which is not in /vessels")
        for field in ("owner_id", "slip_code", "vessel_length_ft"):
            if row.get(field) != vessel.get(field if field != "slip_code" else "home_slip_code"):
                expected = vessel.get(field if field != "slip_code" else "home_slip_code")
                raise ValueError(
                    f"haulout request {ident} revision {revision} field {field} must equal {expected!r} copied from vessel {vessel.get('vessel_id')}"
                )
        previous = row.get("previous_revision")
        if revision == 1 and previous is not None:
            raise ValueError(f"haulout request {ident} revision 1 must have previous_revision null, got {previous!r}")
        if revision != 1 and previous != revision - 1:
            raise ValueError(f"haulout request {ident} revision {revision} must have previous_revision {revision - 1}, got {previous!r}")
        status = row.get("status")
        if status not in HAULOUT_STATUSES:
            raise ValueError(f"haulout request {ident} revision {revision} status must be one of {list(HAULOUT_STATUSES)}")
        if status == "EXPORTED" and not row.get("submitted_at"):
            raise ValueError(f"haulout request {ident} revision {revision} is EXPORTED and needs a submitted_at timestamp")
        if status != "EXPORTED" and row.get("submitted_at") is not None:
            raise ValueError(f"haulout request {ident} revision {revision} is {status} so submitted_at must be null")

    for key, row in readiness.items():
        ident = row.get("launch_readiness_id")
        revision = row.get("revision")
        if key != f"{ident}#{revision}":
            raise ValueError(f"launch readiness row key {key!r} must be {ident}#{revision}")
        if row.get("vessel_id") not in vessels:
            raise ValueError(f"launch readiness {ident} revision {revision} names vessel_id {row.get('vessel_id')!r}, which is not in /vessels")
        if row.get("readiness") not in READINESS_VALUES:
            raise ValueError(f"launch readiness {ident} revision {revision} readiness must be one of {list(READINESS_VALUES)}")
        previous = row.get("previous_revision")
        if revision == 1 and previous is not None:
            raise ValueError(f"launch readiness {ident} revision 1 must have previous_revision null, got {previous!r}")
        if revision != 1 and previous != revision - 1:
            raise ValueError(f"launch readiness {ident} revision {revision} must have previous_revision {revision - 1}, got {previous!r}")

    for ident, revisions in _revision_map(readiness, "launch_readiness_id").items():
        for revision, row in revisions.items():
            predecessor = revisions.get(revision - 1)
            if predecessor is None or predecessor.get("readiness") == "WITHDRAWN":
                continue
            for field in ("vessel_id", "haulout_request_id", "work_order_id"):
                if row.get(field) != predecessor.get(field):
                    raise ValueError(
                        f"launch readiness {ident} revision {revision} changes {field} from {predecessor.get(field)!r} to {row.get(field)!r} but revision {revision - 1} is {predecessor.get('readiness')}; revision {revision - 1} must be WITHDRAWN before the reference changes"
                    )

    for key, row in coverage.items():
        ident = row.get("coverage_confirmation_id")
        revision = row.get("revision")
        if key != f"{ident}#{revision}":
            raise ValueError(f"coverage confirmation row key {key!r} must be {ident}#{revision}")
        vessel = vessels.get(row.get("vessel_id"))
        if vessel is None:
            raise ValueError(f"coverage confirmation {ident} revision {revision} names vessel_id {row.get('vessel_id')!r}, which is not in /vessels")
        if row.get("owner_id") != vessel.get("owner_id"):
            raise ValueError(
                f"coverage confirmation {ident} revision {revision} owner_id must be {vessel.get('owner_id')!r} for vessel {vessel.get('vessel_id')}"
            )
        policy = policies.get(row.get("policy_id"))
        if policy is None:
            raise ValueError(f"coverage confirmation {ident} revision {revision} names policy_id {row.get('policy_id')!r}, which is not in /policies")
        if policy.get("vessel_id") != vessel.get("vessel_id") or policy.get("owner_id") != vessel.get("owner_id"):
            raise ValueError(
                f"coverage confirmation {ident} revision {revision} policy {policy.get('policy_id')} covers vessel {policy.get('vessel_id')} owner {policy.get('owner_id')}, not vessel {vessel.get('vessel_id')}"
            )
        effective = _parse_date(row.get("effective_date"))
        expiration = _parse_date(row.get("expiration_date"))
        if effective is None or expiration is None or effective > expiration:
            raise ValueError(f"coverage confirmation {ident} revision {revision} needs effective_date on or before expiration_date")
        if row.get("status") not in COVERAGE_VALUES:
            raise ValueError(f"coverage confirmation {ident} revision {revision} status must be one of {list(COVERAGE_VALUES)}")
        previous = row.get("previous_revision")
        if revision == 1 and previous is not None:
            raise ValueError(f"coverage confirmation {ident} revision 1 must have previous_revision null, got {previous!r}")
        if revision != 1 and previous != revision - 1:
            raise ValueError(f"coverage confirmation {ident} revision {revision} must have previous_revision {revision - 1}, got {previous!r}")

    for ident, revisions in _revision_map(coverage, "coverage_confirmation_id").items():
        for revision, row in revisions.items():
            predecessor = revisions.get(revision - 1)
            if predecessor is None or predecessor.get("status") == "WITHDRAWN":
                continue
            for field in ("policy_id", "vessel_id", "owner_id"):
                if row.get(field) != predecessor.get(field):
                    raise ValueError(
                        f"coverage confirmation {ident} revision {revision} changes {field} from {predecessor.get(field)!r} to {row.get(field)!r} but revision {revision - 1} is {predecessor.get('status')}; revision {revision - 1} must be WITHDRAWN before the reference changes"
                    )

    for key, row in entries.items():
        vessel = vessels.get(row.get("vessel_id"))
        if vessel is None:
            raise ValueError(f"launch entry {key} names vessel_id {row.get('vessel_id')!r}, which is not in /vessels")
        slip = slips.get(row.get("slip_code"))
        if slip is None:
            raise ValueError(f"launch entry {key} names slip_code {row.get('slip_code')!r}, which is not in /slips")
        if slip.get("max_length_ft") < vessel.get("vessel_length_ft"):
            raise ValueError(
                f"launch entry {key} uses slip {slip.get('slip_code')} limited to {slip.get('max_length_ft')} ft for vessel {vessel.get('vessel_id')} of {vessel.get('vessel_length_ft')} ft"
            )
        readiness_key = f"{row.get('launch_readiness_id')}#{row.get('launch_readiness_revision')}"
        if readiness_key not in readiness:
            raise ValueError(f"launch entry {key} names launch readiness {readiness_key}, which is not held")
        coverage_key = f"{row.get('coverage_confirmation_id')}#{row.get('coverage_confirmation_revision')}"
        if coverage_key not in coverage:
            raise ValueError(f"launch entry {key} names coverage confirmation {coverage_key}, which is not held")
        status = row.get("status")
        if status not in ("ACTIVE", "VOIDED"):
            raise ValueError(f"launch entry {key} status must be ACTIVE or VOIDED")
        if status == "ACTIVE" and row.get("voided_at") is not None:
            raise ValueError(f"launch entry {key} is ACTIVE so voided_at must be null")
        if status == "VOIDED" and not row.get("voided_at"):
            raise ValueError(f"launch entry {key} is VOIDED and needs a voided_at timestamp")

    if mode == "advance":
        for collection, rows_after in (
            ("haulout_requests", haulouts),
            ("launch_entries", entries),
            ("launch_readiness", readiness),
            ("coverage_confirmations", coverage),
        ):
            for key, row in (before.get(collection) or {}).items():
                if rows_after.get(key) != row:
                    raise ValueError(f"{collection} record {key} is committed history and cannot be changed during advance")


def advance(state: dict, new_time: str) -> dict:
    """Move the marina clock forward; no time-driven transitions are stored by this desk."""
    if _as_utc(new_time) is None:
        raise ValueError("new_time must be an ISO 8601 timestamp")
    current = _as_utc(state.get("current_time"))
    if current is not None and _as_utc(new_time) < current:
        raise ValueError("new_time cannot move the marina clock backwards")
    updated = dict(state)
    updated["current_time"] = new_time
    MainModel(**updated)
    return updated


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class SablePointMarina:
    """Dockmaster workspace for the SablePointMarina 180-slip marina."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------
    def _install(self, config: MainModel) -> None:
        self.config = MainModel(**config.model_dump())

    def _now_z(self) -> str:
        return _utc_z(self.config.current_time)

    def _now_ny_date(self) -> Optional[date]:
        return _ny_date(self.config.current_time)

    def _slip_problem(self, vessel: Vessel, slip_code) -> Optional[tuple]:
        if not _is_str(slip_code) or not slip_code:
            return ("SLIP_NOT_FOUND", f"slip_code must name a slip of at least {vessel.vessel_length_ft} ft", "slip_code")
        slip = self.config.slips.get(slip_code)
        if slip is None:
            return ("SLIP_NOT_FOUND", f"slip_code {slip_code} is not in the marina slip register", "slip_code")
        if slip.max_length_ft < vessel.vessel_length_ft:
            return (
                "SLIP_CAPACITY_EXCEEDED",
                f"slip {slip.slip_code} allows {slip.max_length_ft} ft but vessel {vessel.vessel_id} is {vessel.vessel_length_ft} ft",
                "slip_code",
            )
        return None

    def _readiness_satisfied(
        self, row: LaunchReadinessReport, launch_day: Optional[date], check_dates: bool = True
    ) -> tuple:
        """Return (satisfied, reference_consistent, message)."""
        consistent = row.haulout_request_id in _exported_haulout_ids(self.config, row.vessel_id)
        if row.readiness != "READY":
            return (False, consistent, f"current readiness {row.launch_readiness_id} revision {row.revision} is {row.readiness}")
        if not consistent:
            return (
                False,
                False,
                f"readiness {row.launch_readiness_id} revision {row.revision} names haul-out request {row.haulout_request_id}, which is not an exported request for vessel {row.vessel_id}",
            )
        inspected = _ny_date(row.inspected_at)
        if check_dates and launch_day is not None and inspected is not None and launch_day < inspected:
            return (False, True, f"launch date {launch_day.isoformat()} is before the readiness inspection date {inspected.isoformat()}")
        return (True, True, None)

    def _coverage_satisfied(
        self, row: CoverageConfirmation, launch_day: date, check_dates: bool = True
    ) -> tuple:
        """Return (satisfied, message) for a confirmation whose window contains launch_day."""
        if row.status not in BOUND_STATUSES:
            return (False, f"current coverage {row.coverage_confirmation_id} revision {row.revision} is {row.status}")
        issued = _ny_date(row.issued_at)
        if check_dates and issued is not None and launch_day < issued:
            return (False, f"launch date {launch_day.isoformat()} is before the coverage issuance date {issued.isoformat()}")
        return (True, None)

    def _evidence_status(self, entry: LaunchEntry) -> str:
        superseded = False
        held_readiness = [
            row.revision
            for row in self.config.launch_readiness.values()
            if row.launch_readiness_id == entry.launch_readiness_id
        ]
        if max(held_readiness, default=0) != entry.launch_readiness_revision:
            superseded = True
        held_coverage = [
            row.revision
            for row in self.config.coverage_confirmations.values()
            if row.coverage_confirmation_id == entry.coverage_confirmation_id
        ]
        if max(held_coverage, default=0) != entry.coverage_confirmation_revision:
            superseded = True
        launch_day = _parse_date(entry.launch_date)
        governing_readiness = _governing_readiness(self.config, entry.vessel_id)
        if governing_readiness is not None:
            satisfied, _, _ = self._readiness_satisfied(governing_readiness, launch_day)
            if not satisfied:
                superseded = True
        if launch_day is not None:
            governing_coverage = _governing_coverage(self.config, entry.vessel_id, launch_day)
            if governing_coverage is not None:
                satisfied, _ = self._coverage_satisfied(governing_coverage, launch_day)
                if not satisfied:
                    superseded = True
        return "SUPERSEDED" if superseded else "CURRENT"

    # -- reference reads ----------------------------------------------------
    @tool
    def list_vessels(
        self,
        vessel_id: Optional[str] = None,
        home_slip_code: Optional[str] = None,
        limit: int = 50,
    ) -> dict:
        """List marina vessel register entries.

        Pure read of the shared register; wire references never create vessels.

        Args:
            vessel_id: VSL-#### to filter to one vessel; omit for all vessels.
            home_slip_code: Slip code such as B-14 to filter by home slip.
            limit: Maximum rows to return; default 50, maximum 200.

        Returns:
            {"items": [...], "total": n}; items are sorted by vessel_id and carry vessel_id, vessel_name,
            vessel_type, vessel_length_ft, owner_id and home_slip_code.
        """
        if vessel_id is not None and not _is_str(vessel_id):
            return _refuse("INVALID_ARGUMENT", "vessel_id must be a string", "vessel_id")
        if home_slip_code is not None and not _is_str(home_slip_code):
            return _refuse("INVALID_ARGUMENT", "home_slip_code must be a string", "home_slip_code")
        cap = _limit_value(limit, 50, 200)
        if cap is None:
            return _refuse("INVALID_LIMIT", "limit must be an integer of at least 1", "limit")
        rows = [
            vessel
            for vessel in self.config.vessels.values()
            if (vessel_id is None or vessel.vessel_id == vessel_id)
            and (home_slip_code is None or vessel.home_slip_code == home_slip_code)
        ]
        rows.sort(key=lambda vessel: vessel.vessel_id)
        items = [
            {
                "vessel_id": vessel.vessel_id,
                "vessel_name": vessel.vessel_name,
                "vessel_type": vessel.vessel_type,
                "vessel_length_ft": vessel.vessel_length_ft,
                "owner_id": vessel.owner_id,
                "home_slip_code": vessel.home_slip_code,
            }
            for vessel in rows[:cap]
        ]
        return {"items": items, "total": len(rows)}

    @tool
    def list_slips(self, slip_code: Optional[str] = None, limit: int = 200) -> dict:
        """List slip register rows with dock and length capacity.

        Pure read; no tool changes slip occupancy.

        Args:
            slip_code: Slip code such as B-14 to filter to one slip.
            limit: Maximum rows to return; default 200, maximum 500.

        Returns:
            {"items": [...], "total": n}; items are sorted by slip_code and carry slip_code, dock and
            max_length_ft, the capacity a launch target slip must meet.
        """
        if slip_code is not None and not _is_str(slip_code):
            return _refuse("INVALID_ARGUMENT", "slip_code must be a string", "slip_code")
        cap = _limit_value(limit, 200, 500)
        if cap is None:
            return _refuse("INVALID_LIMIT", "limit must be an integer of at least 1", "limit")
        rows = [slip for slip in self.config.slips.values() if slip_code is None or slip.slip_code == slip_code]
        rows.sort(key=lambda slip: slip.slip_code)
        items = [
            {"slip_code": slip.slip_code, "dock": slip.dock, "max_length_ft": slip.max_length_ft}
            for slip in rows[:cap]
        ]
        return {"items": items, "total": len(rows)}

    @tool
    def list_policies(
        self,
        policy_id: Optional[str] = None,
        vessel_id: Optional[str] = None,
        limit: int = 50,
    ) -> dict:
        """List marina-side policy identity and term references.

        Pure read of identity and term awareness only: a policy term is never coverage evidence.

        Args:
            policy_id: POL-YYYY-#### to filter.
            vessel_id: Vessel ID whose policy references should be returned.
            limit: Maximum rows to return; default 50, maximum 200.

        Returns:
            {"items": [...], "total": n}; items are sorted by policy_id and carry policy_id, vessel_id,
            owner_id, insurer, term_start, term_end and renewal_due.
        """
        if policy_id is not None and not _is_str(policy_id):
            return _refuse("INVALID_ARGUMENT", "policy_id must be a string", "policy_id")
        if vessel_id is not None and not _is_str(vessel_id):
            return _refuse("INVALID_ARGUMENT", "vessel_id must be a string", "vessel_id")
        cap = _limit_value(limit, 50, 200)
        if cap is None:
            return _refuse("INVALID_LIMIT", "limit must be an integer of at least 1", "limit")
        rows = [
            policy
            for policy in self.config.policies.values()
            if (policy_id is None or policy.policy_id == policy_id)
            and (vessel_id is None or policy.vessel_id == vessel_id)
        ]
        rows.sort(key=lambda policy: policy.policy_id)
        items = [
            {
                "policy_id": policy.policy_id,
                "vessel_id": policy.vessel_id,
                "owner_id": policy.owner_id,
                "insurer": policy.insurer,
                "term_start": policy.term_start,
                "term_end": policy.term_end,
                "renewal_due": policy.renewal_due,
            }
            for policy in rows[:cap]
        ]
        return {"items": items, "total": len(rows)}

    # -- outbound haul-out requests ----------------------------------------
    @tool
    def draft_haulout_request(
        self,
        vessel_id: str,
        requested_haul_date: str,
        work_summary: str,
        haulout_request_id: Optional[str] = None,
    ) -> dict:
        """Create or edit an unsent haul-out request draft for TidewaterBoatyard.

        Nothing reaches the yard until export_haulout_request is called. Omitting
        haulout_request_id starts a new HO-2026-#### at revision 1; supplying one drafts the revision
        above the highest EXPORTED revision, editing an existing draft in place. Vessel, owner, slip
        and length are copied from the register, and vessel_id is fixed once any revision is exported.

        Args:
            vessel_id: VSL-#### from the register; supplies owner_id, slip_code and vessel_length_ft.
            requested_haul_date: America/New_York calendar date within 2026-04-01 through 2026-06-15.
            work_summary: Non-empty free-text scope for the yard.
            haulout_request_id: Existing HO-YYYY-#### to draft a revision for; omit to create a new one.

        Returns:
            The draft revision with its wire fields plus local status DRAFT and submitted_at null;
            export that exact revision to send it to the yard.
        """
        vessel = self.config.vessels.get(vessel_id) if _is_str(vessel_id) else None
        if vessel is None:
            return _refuse(
                "UNKNOWN_VESSEL",
                f"vessel_id must be a vessel in the marina register; known vessels are {sorted(self.config.vessels)}",
                "vessel_id",
            )
        haul_day = _parse_date(requested_haul_date)
        if haul_day is None:
            return _refuse(
                "INVALID_DATE",
                "requested_haul_date must be an ISO 8601 calendar date such as 2026-04-14",
                "requested_haul_date",
            )
        if not (SEASON_START <= haul_day <= SEASON_END):
            return _refuse(
                "INVALID_SEASON_DATE",
                f"requested_haul_date must fall within the commissioning season {SEASON_TEXT}",
                "requested_haul_date",
            )
        if not _is_str(work_summary) or not work_summary.strip():
            return _refuse("INVALID_WORK_SUMMARY", "work_summary must be a non-empty scope description", "work_summary")

        rows = self.config.haulout_requests
        if haulout_request_id is None:
            business_id = _allocate([row.haulout_request_id for row in rows.values()], "HO-2026-")
            revision = 1
            previous = None
        else:
            if not _is_str(haulout_request_id) or not haulout_request_id:
                return _refuse(
                    "UNKNOWN_HAULOUT_REQUEST",
                    f"haulout_request_id must be an existing business ID; held IDs are {sorted({row.haulout_request_id for row in rows.values()})}",
                    "haulout_request_id",
                )
            siblings = [row for row in rows.values() if row.haulout_request_id == haulout_request_id]
            if not siblings:
                return _refuse(
                    "UNKNOWN_HAULOUT_REQUEST",
                    f"haulout_request_id {haulout_request_id} is not held; omit it to start a new request",
                    "haulout_request_id",
                )
            exported = [row.revision for row in siblings if row.status == "EXPORTED"]
            top = max(exported) if exported else None
            if top is not None:
                fixed = next(row for row in siblings if row.revision == top)
                if vessel_id != fixed.vessel_id:
                    return _refuse(
                        "IMMUTABLE_VESSEL_REFERENCE",
                        f"vessel_id is fixed at {fixed.vessel_id} because revision {top} of {haulout_request_id} is exported; accepted value is {fixed.vessel_id}",
                        "vessel_id",
                    )
            business_id = haulout_request_id
            revision = 1 if top is None else top + 1
            previous = None if top is None else top
            existing = rows.get(f"{business_id}#{revision}")
            if existing is not None and existing.status == "EXPORTED":
                return _refuse(
                    "REVISION_ALREADY_EXPORTED",
                    f"revision {revision} of {business_id} is already exported; the next revision is {revision + 1}",
                    "haulout_request_id",
                )

        row = HaulOutRequest(
            row_id=f"{business_id}#{revision}",
            haulout_request_id=business_id,
            revision=revision,
            previous_revision=previous,
            vessel_id=vessel.vessel_id,
            owner_id=vessel.owner_id,
            slip_code=vessel.home_slip_code,
            vessel_length_ft=vessel.vessel_length_ft,
            requested_haul_date=requested_haul_date,
            work_summary=work_summary,
            submitted_at=None,
            status="DRAFT",
        )
        candidate = self.config.model_copy(deep=True)
        candidate.haulout_requests[row.row_id] = row
        self._install(candidate)
        return _haulout_view(row)

    @tool
    def discard_haulout_request_draft(self, haulout_request_id: str, revision: int) -> dict:
        """Discard an unsent draft revision so it never reaches TidewaterBoatyard.

        Only a DRAFT revision can be discarded; any exported revision of the same business ID stays
        current and continues to be the wire revision the yard holds. The discarded revision number may
        be reused by a later draft_haulout_request call.

        Args:
            haulout_request_id: HO-YYYY-#### business ID.
            revision: Draft revision number to discard.

        Returns:
            The discarded revision with its wire fields plus local status DISCARDED; no wire is emitted.
        """
        if not _is_str(haulout_request_id) or not haulout_request_id:
            return _refuse("UNKNOWN_HAULOUT_REQUEST", "haulout_request_id must be a non-empty business ID", "haulout_request_id")
        if not _is_int(revision):
            return _refuse("INVALID_ARGUMENT", "revision must be an integer revision number", "revision")
        row = self.config.haulout_requests.get(f"{haulout_request_id}#{revision}")
        if row is None:
            held = sorted(
                item.revision for item in self.config.haulout_requests.values() if item.haulout_request_id == haulout_request_id
            )
            if not held:
                return _refuse(
                    "UNKNOWN_HAULOUT_REQUEST",
                    f"haulout_request_id {haulout_request_id} is not held by the marina",
                    "haulout_request_id",
                )
            return _refuse(
                "UNKNOWN_REVISION",
                f"revision {revision} of {haulout_request_id} is not held; held revisions are {held}",
                "revision",
            )
        if row.status == "EXPORTED":
            return _refuse(
                "NOT_A_DRAFT",
                f"revision {revision} of {haulout_request_id} is already exported to the yard; draft a later revision instead",
                "revision",
            )
        if row.status == "DISCARDED":
            return _refuse(
                "ALREADY_DISCARDED",
                f"revision {revision} of {haulout_request_id} is already discarded",
                "revision",
            )
        candidate = self.config.model_copy(deep=True)
        candidate.haulout_requests[row.row_id] = row.model_copy(update={"status": "DISCARDED"})
        self._install(candidate)
        return _haulout_view(candidate.haulout_requests[row.row_id])

    @tool
    def export_haulout_request(self, haulout_request_id: str, revision: int) -> dict:
        """Export a haul-out request draft to TidewaterBoatyard as the fixed handoff payload.

        The revision must currently be a DRAFT and must be the next revision above any exported
        revision of the same business ID. Vessel, owner, slip, length and season are revalidated, then
        submitted_at is stamped from the marina clock and the revision becomes the current wire copy.

        Args:
            haulout_request_id: HO-YYYY-#### business ID to export.
            revision: Draft revision number to export.

        Returns:
            The exact wire object sent to the yard: haulout_request_id, revision, previous_revision,
            vessel_id, owner_id, slip_code, vessel_length_ft, requested_haul_date, work_summary, submitted_at.
        """
        if not _is_str(haulout_request_id) or not haulout_request_id:
            return _refuse("UNKNOWN_HAULOUT_REQUEST", "haulout_request_id must be a non-empty business ID", "haulout_request_id")
        if not _is_int(revision):
            return _refuse("INVALID_ARGUMENT", "revision must be an integer revision number", "revision")
        row = self.config.haulout_requests.get(f"{haulout_request_id}#{revision}")
        if row is None:
            held = sorted(
                item.revision for item in self.config.haulout_requests.values() if item.haulout_request_id == haulout_request_id
            )
            if not held:
                return _refuse(
                    "UNKNOWN_HAULOUT_REQUEST",
                    f"haulout_request_id {haulout_request_id} is not held by the marina",
                    "haulout_request_id",
                )
            return _refuse(
                "UNKNOWN_REVISION",
                f"revision {revision} of {haulout_request_id} is not held; held revisions are {held}",
                "revision",
            )
        if row.status != "DRAFT":
            return _refuse(
                "NOT_A_DRAFT",
                f"revision {revision} of {haulout_request_id} is {row.status}; only an unsent DRAFT can be exported",
                "revision",
            )
        highest_exported = max(
            (
                item.revision
                for item in self.config.haulout_requests.values()
                if item.haulout_request_id == haulout_request_id and item.status == "EXPORTED"
            ),
            default=0,
        )
        if row.revision <= highest_exported:
            return _refuse(
                "SUPERSEDED_REVISION",
                f"revision {row.revision} of {haulout_request_id} is below the exported revision {highest_exported}; draft revision {highest_exported + 1}",
                "revision",
            )
        vessel = self.config.vessels.get(row.vessel_id)
        if vessel is None:
            return _refuse(
                "UNKNOWN_VESSEL",
                f"vessel_id {row.vessel_id} is no longer in the marina register; draft a revision naming a registered vessel",
                "vessel_id",
            )
        if (
            vessel.owner_id != row.owner_id
            or vessel.home_slip_code != row.slip_code
            or vessel.vessel_length_ft != row.vessel_length_ft
        ):
            return _refuse(
                "STALE_VESSEL_REFERENCE",
                f"owner_id {vessel.owner_id}, slip_code {vessel.home_slip_code} and vessel_length_ft {vessel.vessel_length_ft} must be copied from vessel {vessel.vessel_id}; redraft the revision",
                "vessel_id",
            )
        haul_day = _parse_date(row.requested_haul_date)
        if haul_day is None or not (SEASON_START <= haul_day <= SEASON_END):
            return _refuse(
                "INVALID_SEASON_DATE",
                f"requested_haul_date must fall within the commissioning season {SEASON_TEXT}",
                "requested_haul_date",
            )
        if not row.work_summary.strip():
            return _refuse("INVALID_WORK_SUMMARY", "work_summary must be a non-empty scope description", "work_summary")

        exported_row = row.model_copy(update={"submitted_at": self._now_z(), "status": "EXPORTED"})
        candidate = self.config.model_copy(deep=True)
        candidate.haulout_requests[exported_row.row_id] = exported_row
        self._install(candidate)
        return _wire_haulout(exported_row)

    @tool
    def list_haulout_requests(
        self,
        haulout_request_id: Optional[str] = None,
        vessel_id: Optional[str] = None,
        status: Optional[Literal["DRAFT", "EXPORTED", "DISCARDED"]] = None,
        limit: int = 50,
    ) -> dict:
        """List marina-owned haul-out request drafts and exported revisions.

        Pure read. The wire-current revision of a business ID is its highest EXPORTED revision; DRAFT
        revisions are unsent and DISCARDED revisions never reached the yard.

        Args:
            haulout_request_id: HO-YYYY-#### to filter.
            vessel_id: Vessel ID to filter.
            status: Local status filter: DRAFT, EXPORTED or DISCARDED.
            limit: Maximum rows to return; default 50, maximum 200.

        Returns:
            {"items": [...], "total": n}; items are sorted by haulout_request_id then revision and carry
            the wire fields plus local status.
        """
        if haulout_request_id is not None and not _is_str(haulout_request_id):
            return _refuse("INVALID_ARGUMENT", "haulout_request_id must be a string", "haulout_request_id")
        if vessel_id is not None and not _is_str(vessel_id):
            return _refuse("INVALID_ARGUMENT", "vessel_id must be a string", "vessel_id")
        if status is not None and status not in HAULOUT_STATUSES:
            return _refuse("INVALID_STATUS", f"status must be one of {list(HAULOUT_STATUSES)}", "status")
        cap = _limit_value(limit, 50, 200)
        if cap is None:
            return _refuse("INVALID_LIMIT", "limit must be an integer of at least 1", "limit")
        rows = [
            row
            for row in self.config.haulout_requests.values()
            if (haulout_request_id is None or row.haulout_request_id == haulout_request_id)
            and (vessel_id is None or row.vessel_id == vessel_id)
            and (status is None or row.status == status)
        ]
        rows.sort(key=lambda row: (row.haulout_request_id, row.revision))
        return {"items": [_haulout_view(row) for row in rows[:cap]], "total": len(rows)}

    # -- inbound launch readiness ------------------------------------------
    @tool
    def import_launch_readiness(
        self,
        launch_readiness_id: str,
        revision: int,
        previous_revision: Optional[int],
        vessel_id: str,
        haulout_request_id: str,
        work_order_id: str,
        readiness: Literal["READY", "NOT_READY", "WITHDRAWN"],
        launch_date: str,
        outstanding_items: List[str],
        inspected_at: str,
    ) -> dict:
        """Receive a TidewaterBoatyard launch-readiness report verbatim.

        The highest revision held per launch_readiness_id is current regardless of arrival order.
        An exact duplicate and a conflicting same-revision import are both refused without writing.
        vessel_id, haulout_request_id and work_order_id may change only when the preceding revision is
        WITHDRAWN, so a revision arriving below the held highest is refused when that held revision
        changes those references and this one is not WITHDRAWN. An unknown haulout_request_id is stored
        and blocks a launch.

        Args:
            launch_readiness_id: LR-YYYY-#### business ID, fixed across revisions.
            revision: Revision starting at 1.
            previous_revision: null at revision 1, otherwise the immediately preceding revision.
            vessel_id: VSL-#### from the shared register.
            haulout_request_id: HO-YYYY-#### the yard worked under.
            work_order_id: Opaque yard work-order ID.
            readiness: READY, NOT_READY or WITHDRAWN.
            launch_date: America/New_York calendar date the yard reports the vessel ready for.
            outstanding_items: Array of outstanding-item strings; empty array means none.
            inspected_at: ISO 8601 UTC timestamp ending in Z, not later than the marina clock.

        Returns:
            The stored wire object exactly as received (launch_readiness_id, revision, previous_revision,
            vessel_id, haulout_request_id, work_order_id, readiness, launch_date, outstanding_items, inspected_at).
        """
        if not _is_str(launch_readiness_id) or not launch_readiness_id:
            return _refuse("INVALID_ARGUMENT", "launch_readiness_id must be a non-empty business ID", "launch_readiness_id")
        if not _is_int(revision) or revision < 1:
            return _refuse("INVALID_REVISION", "revision must be an integer of at least 1", "revision")
        prev_ok, previous = _normalize_prev(previous_revision)
        if not prev_ok:
            return _refuse("INVALID_REVISION", "previous_revision must be null at revision 1 or an integer", "previous_revision")
        if revision == 1 and previous is not None:
            return _refuse("INVALID_REVISION_CHAIN", "previous_revision must be null when revision is 1", "previous_revision")
        if revision > 1 and previous != revision - 1:
            return _refuse(
                "INVALID_REVISION_CHAIN",
                f"previous_revision must be {revision - 1} for revision {revision} of {launch_readiness_id}",
                "previous_revision",
            )
        if vessel_id not in self.config.vessels:
            return _refuse(
                "UNKNOWN_VESSEL",
                f"vessel_id must be a vessel in the marina register; known vessels are {sorted(self.config.vessels)}",
                "vessel_id",
            )
        if not _is_str(haulout_request_id) or not haulout_request_id:
            return _refuse("INVALID_ARGUMENT", "haulout_request_id must be a non-empty string", "haulout_request_id")
        if not _is_str(work_order_id) or not work_order_id:
            return _refuse("INVALID_ARGUMENT", "work_order_id must be a non-empty string", "work_order_id")
        if readiness not in READINESS_VALUES:
            return _refuse("INVALID_READINESS", f"readiness must be one of {list(READINESS_VALUES)}", "readiness")
        if _parse_date(launch_date) is None:
            return _refuse("INVALID_DATE", "launch_date must be an ISO 8601 calendar date such as 2026-06-02", "launch_date")
        if not isinstance(outstanding_items, list) or any(not _is_str(item) for item in outstanding_items):
            return _refuse("INVALID_OUTSTANDING_ITEMS", "outstanding_items must be an array of strings", "outstanding_items")
        inspected = _parse_ts(inspected_at)
        if inspected is None:
            return _refuse("INVALID_TIMESTAMP", "inspected_at must be an ISO 8601 UTC timestamp ending in Z", "inspected_at")
        now = _as_utc(self.config.current_time)
        if now is not None and inspected > now:
            return _refuse(
                "FUTURE_TIMESTAMP",
                f"inspected_at {inspected_at} is later than the marina clock {self._now_z()}; the report is not held yet",
                "inspected_at",
            )

        payload = {
            "launch_readiness_id": launch_readiness_id,
            "revision": revision,
            "previous_revision": previous,
            "vessel_id": vessel_id,
            "haulout_request_id": haulout_request_id,
            "work_order_id": work_order_id,
            "readiness": readiness,
            "launch_date": launch_date,
            "outstanding_items": list(outstanding_items),
            "inspected_at": inspected_at,
        }
        row_id = f"{launch_readiness_id}#{revision}"
        existing = self.config.launch_readiness.get(row_id)
        if existing is not None:
            if _wire_readiness(existing) == payload:
                return _refuse(
                    "DUPLICATE_IMPORT",
                    f"revision {revision} of {launch_readiness_id} is already held with identical values",
                    "revision",
                )
            return _refuse(
                "REVISION_CONFLICT",
                f"revision {revision} of {launch_readiness_id} is already held with different values; send revision {revision + 1} instead",
                "revision",
            )
        held = [row for row in self.config.launch_readiness.values() if row.launch_readiness_id == launch_readiness_id]
        if held:
            top = max(held, key=lambda row: row.revision)
            if revision > top.revision and top.readiness != "WITHDRAWN":
                for field in ("vessel_id", "haulout_request_id", "work_order_id"):
                    if payload[field] != getattr(top, field):
                        return _refuse(
                            "REFERENCE_CHANGE_NOT_ALLOWED",
                            f"{field} cannot change from {getattr(top, field)} to {payload[field]} without a held WITHDRAWN revision {top.revision} of {launch_readiness_id}",
                            field,
                        )
            higher = [row for row in held if row.revision > revision]
            if higher:
                next_held = min(higher, key=lambda row: row.revision)
                if readiness != "WITHDRAWN":
                    for field in ("vessel_id", "haulout_request_id", "work_order_id"):
                        if payload[field] != getattr(next_held, field):
                            return _refuse(
                                "REFERENCE_CHANGE_NOT_ALLOWED",
                                f"held revision {next_held.revision} of {launch_readiness_id} changes {field} from {payload[field]} to {getattr(next_held, field)}, so revision {revision} must be WITHDRAWN; send revision {revision} with readiness WITHDRAWN to preserve the reference change",
                                field,
                            )

        row = LaunchReadinessReport(row_id=row_id, **payload)
        candidate = self.config.model_copy(deep=True)
        candidate.launch_readiness[row_id] = row
        self._install(candidate)
        return _wire_readiness(row)

    @tool
    def list_launch_readiness(
        self,
        launch_readiness_id: Optional[str] = None,
        vessel_id: Optional[str] = None,
        current_only: bool = True,
        limit: int = 50,
    ) -> dict:
        """List imported launch-readiness reports exactly as received.

        Pure read exposing currentness: the highest revision held per business ID is current.

        Args:
            launch_readiness_id: LR-YYYY-#### to filter.
            vessel_id: Vessel ID to filter.
            current_only: True returns only the highest revision per business ID; false returns history.
            limit: Maximum rows to return; default 50, maximum 200.

        Returns:
            {"items": [...], "total": n}; items are sorted by launch_readiness_id then revision and are
            the exact wire objects including previous_revision and outstanding_items.
        """
        if launch_readiness_id is not None and not _is_str(launch_readiness_id):
            return _refuse("INVALID_ARGUMENT", "launch_readiness_id must be a string", "launch_readiness_id")
        if vessel_id is not None and not _is_str(vessel_id):
            return _refuse("INVALID_ARGUMENT", "vessel_id must be a string", "vessel_id")
        if current_only is None:
            current_only = True
        if not isinstance(current_only, bool):
            return _refuse("INVALID_ARGUMENT", "current_only must be a boolean", "current_only")
        cap = _limit_value(limit, 50, 200)
        if cap is None:
            return _refuse("INVALID_LIMIT", "limit must be an integer of at least 1", "limit")
        rows = [
            row
            for row in self.config.launch_readiness.values()
            if (launch_readiness_id is None or row.launch_readiness_id == launch_readiness_id)
            and (vessel_id is None or row.vessel_id == vessel_id)
        ]
        if current_only:
            current = {row.row_id: row for row in _current_readiness_rows(self.config)}
            rows = [row for row in rows if row.row_id in current]
        rows.sort(key=lambda row: (row.launch_readiness_id, row.revision))
        return {"items": [_wire_readiness(row) for row in rows[:cap]], "total": len(rows)}

    # -- inbound coverage confirmations ------------------------------------
    @tool
    def import_coverage_confirmation(
        self,
        coverage_confirmation_id: str,
        revision: int,
        previous_revision: Optional[int],
        policy_id: str,
        vessel_id: str,
        owner_id: str,
        status: Literal["BOUND", "BOUND_WITH_REQUIREMENTS", "DECLINED", "WITHDRAWN"],
        effective_date: str,
        expiration_date: str,
        annual_premium_cents: int,
        survey_report_id: str,
        survey_report_revision: int,
        issued_at: str,
    ) -> dict:
        """Receive a NorthReefMarine coverage confirmation verbatim.

        The highest revision held per coverage_confirmation_id is current regardless of arrival order.
        An exact duplicate and a conflicting same-revision import are both refused without writing.
        policy_id, vessel_id and owner_id may change only when the preceding revision is WITHDRAWN, so a
        revision arriving below the held highest is refused when that held revision changes those
        references and this one is not WITHDRAWN. The survey report it names need not exist locally.

        Args:
            coverage_confirmation_id: CC-YYYY-#### business ID, fixed across revisions.
            revision: Revision starting at 1.
            previous_revision: null at revision 1, otherwise the immediately preceding revision.
            policy_id: POL-YYYY-#### policy the confirmation authorizes.
            vessel_id: VSL-#### from the shared register.
            owner_id: OWN-#### owner matching the vessel.
            status: BOUND, BOUND_WITH_REQUIREMENTS, DECLINED or WITHDRAWN.
            effective_date: America/New_York inclusive coverage start date.
            expiration_date: America/New_York inclusive coverage end date.
            annual_premium_cents: Annual premium as an integer count of US cents.
            survey_report_id: Opaque upstream survey report ID relied on by the insurer.
            survey_report_revision: Upstream survey report revision relied on, at least 1.
            issued_at: ISO 8601 UTC timestamp ending in Z, not later than the marina clock.

        Returns:
            The stored wire object exactly as received with all thirteen coverage keys, including
            survey_report_id and survey_report_revision.
        """
        if not _is_str(coverage_confirmation_id) or not coverage_confirmation_id:
            return _refuse("INVALID_ARGUMENT", "coverage_confirmation_id must be a non-empty business ID", "coverage_confirmation_id")
        if not _is_int(revision) or revision < 1:
            return _refuse("INVALID_REVISION", "revision must be an integer of at least 1", "revision")
        prev_ok, previous = _normalize_prev(previous_revision)
        if not prev_ok:
            return _refuse("INVALID_REVISION", "previous_revision must be null at revision 1 or an integer", "previous_revision")
        if revision == 1 and previous is not None:
            return _refuse("INVALID_REVISION_CHAIN", "previous_revision must be null when revision is 1", "previous_revision")
        if revision > 1 and previous != revision - 1:
            return _refuse(
                "INVALID_REVISION_CHAIN",
                f"previous_revision must be {revision - 1} for revision {revision} of {coverage_confirmation_id}",
                "previous_revision",
            )
        vessel = self.config.vessels.get(vessel_id) if _is_str(vessel_id) else None
        if vessel is None:
            return _refuse(
                "UNKNOWN_VESSEL",
                f"vessel_id must be a vessel in the marina register; known vessels are {sorted(self.config.vessels)}",
                "vessel_id",
            )
        if not _is_str(owner_id) or owner_id != vessel.owner_id:
            return _refuse("OWNER_MISMATCH", f"owner_id must be {vessel.owner_id} for vessel {vessel.vessel_id}", "owner_id")
        policy = self.config.policies.get(policy_id) if _is_str(policy_id) else None
        if policy is None:
            return _refuse(
                "UNKNOWN_POLICY",
                f"policy_id must be a policy reference held by the marina; known policies are {sorted(self.config.policies)}",
                "policy_id",
            )
        if policy.vessel_id != vessel.vessel_id or policy.owner_id != vessel.owner_id:
            return _refuse(
                "POLICY_REFERENCE_MISMATCH",
                f"policy_id {policy.policy_id} covers vessel {policy.vessel_id} owner {policy.owner_id}, not vessel {vessel.vessel_id} owner {vessel.owner_id}",
                "policy_id",
            )
        if status not in COVERAGE_VALUES:
            return _refuse("INVALID_STATUS", f"status must be one of {list(COVERAGE_VALUES)}", "status")
        effective = _parse_date(effective_date)
        expiration = _parse_date(expiration_date)
        if effective is None:
            return _refuse("INVALID_DATE", "effective_date must be an ISO 8601 calendar date such as 2026-06-01", "effective_date")
        if expiration is None:
            return _refuse("INVALID_DATE", "expiration_date must be an ISO 8601 calendar date such as 2027-05-31", "expiration_date")
        if effective > expiration:
            return _refuse(
                "INVALID_COVERAGE_WINDOW",
                f"effective_date {effective_date} must not be after expiration_date {expiration_date}",
                "effective_date",
            )
        if not _is_int(annual_premium_cents) or annual_premium_cents < 0:
            return _refuse(
                "INVALID_PREMIUM",
                "annual_premium_cents must be an integer count of US cents that is zero or greater",
                "annual_premium_cents",
            )
        if not _is_str(survey_report_id) or not survey_report_id:
            return _refuse("INVALID_ARGUMENT", "survey_report_id must be a non-empty string", "survey_report_id")
        if not _is_int(survey_report_revision) or survey_report_revision < 1:
            return _refuse("INVALID_ARGUMENT", "survey_report_revision must be an integer of at least 1", "survey_report_revision")
        issued = _parse_ts(issued_at)
        if issued is None:
            return _refuse("INVALID_TIMESTAMP", "issued_at must be an ISO 8601 UTC timestamp ending in Z", "issued_at")
        now = _as_utc(self.config.current_time)
        if now is not None and issued > now:
            return _refuse(
                "FUTURE_TIMESTAMP",
                f"issued_at {issued_at} is later than the marina clock {self._now_z()}; the confirmation is not held yet",
                "issued_at",
            )

        payload = {
            "coverage_confirmation_id": coverage_confirmation_id,
            "revision": revision,
            "previous_revision": previous,
            "policy_id": policy_id,
            "vessel_id": vessel_id,
            "owner_id": owner_id,
            "status": status,
            "effective_date": effective_date,
            "expiration_date": expiration_date,
            "annual_premium_cents": annual_premium_cents,
            "survey_report_id": survey_report_id,
            "survey_report_revision": survey_report_revision,
            "issued_at": issued_at,
        }
        row_id = f"{coverage_confirmation_id}#{revision}"
        existing = self.config.coverage_confirmations.get(row_id)
        if existing is not None:
            if _wire_coverage(existing) == payload:
                return _refuse(
                    "DUPLICATE_IMPORT",
                    f"revision {revision} of {coverage_confirmation_id} is already held with identical values",
                    "revision",
                )
            return _refuse(
                "REVISION_CONFLICT",
                f"revision {revision} of {coverage_confirmation_id} is already held with different values; send revision {revision + 1} instead",
                "revision",
            )
        held = [row for row in self.config.coverage_confirmations.values() if row.coverage_confirmation_id == coverage_confirmation_id]
        if held:
            top = max(held, key=lambda row: row.revision)
            if revision > top.revision and top.status != "WITHDRAWN":
                for field in ("policy_id", "vessel_id", "owner_id"):
                    if payload[field] != getattr(top, field):
                        return _refuse(
                            "REFERENCE_CHANGE_NOT_ALLOWED",
                            f"{field} cannot change from {getattr(top, field)} to {payload[field]} without a held WITHDRAWN revision {top.revision} of {coverage_confirmation_id}",
                            field,
                        )
            higher = [row for row in held if row.revision > revision]
            if higher:
                next_held = min(higher, key=lambda row: row.revision)
                if status != "WITHDRAWN":
                    for field in ("policy_id", "vessel_id", "owner_id"):
                        if payload[field] != getattr(next_held, field):
                            return _refuse(
                                "REFERENCE_CHANGE_NOT_ALLOWED",
                                f"held revision {next_held.revision} of {coverage_confirmation_id} changes {field} from {payload[field]} to {getattr(next_held, field)}, so revision {revision} must be WITHDRAWN; send revision {revision} with status WITHDRAWN to preserve the reference change",
                                field,
                            )

        row = CoverageConfirmation(row_id=row_id, **payload)
        candidate = self.config.model_copy(deep=True)
        candidate.coverage_confirmations[row_id] = row
        self._install(candidate)
        return _wire_coverage(row)

    @tool
    def list_coverage_confirmations(
        self,
        coverage_confirmation_id: Optional[str] = None,
        vessel_id: Optional[str] = None,
        policy_id: Optional[str] = None,
        current_only: bool = True,
        limit: int = 50,
    ) -> dict:
        """List imported coverage confirmations exactly as received.

        Pure read exposing currentness: the highest revision held per business ID is current.

        Args:
            coverage_confirmation_id: CC-YYYY-#### to filter.
            vessel_id: Vessel ID to filter.
            policy_id: Policy ID to filter.
            current_only: True returns only the highest revision per business ID; false returns history.
            limit: Maximum rows to return; default 50, maximum 200.

        Returns:
            {"items": [...], "total": n}; items are sorted by coverage_confirmation_id then revision and
            carry every wire key including status, dates, premium cents and survey references.
        """
        if coverage_confirmation_id is not None and not _is_str(coverage_confirmation_id):
            return _refuse("INVALID_ARGUMENT", "coverage_confirmation_id must be a string", "coverage_confirmation_id")
        if vessel_id is not None and not _is_str(vessel_id):
            return _refuse("INVALID_ARGUMENT", "vessel_id must be a string", "vessel_id")
        if policy_id is not None and not _is_str(policy_id):
            return _refuse("INVALID_ARGUMENT", "policy_id must be a string", "policy_id")
        if current_only is None:
            current_only = True
        if not isinstance(current_only, bool):
            return _refuse("INVALID_ARGUMENT", "current_only must be a boolean", "current_only")
        cap = _limit_value(limit, 50, 200)
        if cap is None:
            return _refuse("INVALID_LIMIT", "limit must be an integer of at least 1", "limit")
        rows = [
            row
            for row in self.config.coverage_confirmations.values()
            if (coverage_confirmation_id is None or row.coverage_confirmation_id == coverage_confirmation_id)
            and (vessel_id is None or row.vessel_id == vessel_id)
            and (policy_id is None or row.policy_id == policy_id)
        ]
        if current_only:
            current = {row.row_id: row for row in _current_coverage_rows(self.config)}
            rows = [row for row in rows if row.row_id in current]
        rows.sort(key=lambda row: (row.coverage_confirmation_id, row.revision))
        return {"items": [_wire_coverage(row) for row in rows[:cap]], "total": len(rows)}

    # -- launch gate --------------------------------------------------------
    @tool
    def preview_launch_eligibility(self, vessel_id: str, proposed_launch_date: str, slip_code: str) -> dict:
        """Preview the two-evidence launch gate without writing anything.

        Reports whether the season window, the target slip capacity, the current yard readiness and the
        current insurer coverage would all pass for the proposed America/New_York launch date. A policy
        term alone never satisfies coverage, and no state is changed.

        Args:
            vessel_id: VSL-#### to evaluate.
            proposed_launch_date: America/New_York calendar date to test against season and coverage bounds.
            slip_code: Target slip code such as B-14; must exist with enough length capacity.

        Returns:
            vessel_id, proposed_launch_date, slip_code, eligible, season_ok, slip_ok, readiness and coverage
            detail objects naming the governing records, and reason_codes explaining each failure.
        """
        vessel = self.config.vessels.get(vessel_id) if _is_str(vessel_id) else None
        if vessel is None:
            return _refuse(
                "UNKNOWN_VESSEL",
                f"vessel_id must be a vessel in the marina register; known vessels are {sorted(self.config.vessels)}",
                "vessel_id",
            )
        launch_day = _parse_date(proposed_launch_date)
        if launch_day is None:
            return _refuse(
                "INVALID_DATE",
                "proposed_launch_date must be an ISO 8601 calendar date such as 2026-06-02",
                "proposed_launch_date",
            )

        reason_codes: List[str] = []
        season_ok = SEASON_START <= launch_day <= SEASON_END
        if not season_ok:
            reason_codes.append("OUT_OF_SEASON")

        slip_problem = self._slip_problem(vessel, slip_code)
        slip_ok = slip_problem is None
        if slip_problem is not None:
            reason_codes.append(slip_problem[0])

        governing_readiness = _governing_readiness(self.config, vessel.vessel_id)
        if governing_readiness is None:
            readiness_detail = {
                "satisfied": False,
                "launch_readiness_id": None,
                "revision": None,
                "readiness": None,
                "inspected_at": None,
                "reference_consistent": False,
                "message": f"no current launch-readiness report is held for vessel {vessel.vessel_id}",
            }
            reason_codes.append("NO_CURRENT_READINESS")
        else:
            satisfied, consistent, message = self._readiness_satisfied(governing_readiness, launch_day, check_dates=False)
            readiness_detail = {
                "satisfied": satisfied,
                "launch_readiness_id": governing_readiness.launch_readiness_id,
                "revision": governing_readiness.revision,
                "readiness": governing_readiness.readiness,
                "inspected_at": governing_readiness.inspected_at,
                "reference_consistent": consistent,
                "message": message,
            }
            if not satisfied:
                if governing_readiness.readiness != "READY":
                    reason_codes.append("READINESS_NOT_READY")
                elif not consistent:
                    reason_codes.append("HAULOUT_REFERENCE_MISMATCH")
                else:
                    reason_codes.append("READINESS_NOT_READY")

        governing_coverage = _governing_coverage(self.config, vessel.vessel_id, launch_day)
        if governing_coverage is None:
            coverage_detail = {
                "satisfied": False,
                "coverage_confirmation_id": None,
                "revision": None,
                "policy_id": None,
                "status": None,
                "effective_date": None,
                "expiration_date": None,
                "issued_at": None,
                "message": f"no current coverage confirmation covers vessel {vessel.vessel_id} on {proposed_launch_date}",
            }
            reason_codes.append("NO_COVERAGE_FOR_DATE")
        else:
            satisfied, message = self._coverage_satisfied(governing_coverage, launch_day, check_dates=False)
            coverage_detail = {
                "satisfied": satisfied,
                "coverage_confirmation_id": governing_coverage.coverage_confirmation_id,
                "revision": governing_coverage.revision,
                "policy_id": governing_coverage.policy_id,
                "status": governing_coverage.status,
                "effective_date": governing_coverage.effective_date,
                "expiration_date": governing_coverage.expiration_date,
                "issued_at": governing_coverage.issued_at,
                "message": message,
            }
            if not satisfied:
                reason_codes.append("COVERAGE_NOT_BOUND")

        return {
            "vessel_id": vessel.vessel_id,
            "proposed_launch_date": proposed_launch_date,
            "slip_code": slip_code,
            "eligible": not reason_codes,
            "season_ok": season_ok,
            "slip_ok": slip_ok,
            "readiness": readiness_detail,
            "coverage": coverage_detail,
            "reason_codes": reason_codes,
        }

    @tool
    def record_launch_entry(
        self,
        vessel_id: str,
        launch_date: str,
        slip_code: str,
        launch_readiness_id: str,
        launch_readiness_revision: int,
        coverage_confirmation_id: str,
        coverage_confirmation_revision: int,
    ) -> dict:
        """Record the marina launch entry that moves a vessel from the yard to its slip.

        The named readiness report and coverage confirmation must each be the highest revision held
        and the governing evidence for this vessel and date; readiness must be READY, its haul-out
        request must be an exported request for this vessel, and coverage must be BOUND or
        BOUND_WITH_REQUIREMENTS with a window containing the launch date. One ACTIVE entry per vessel.

        Args:
            vessel_id: VSL-#### to launch.
            launch_date: America/New_York calendar date within the season and not after today.
            slip_code: Target slip code; must exist with enough length capacity.
            launch_readiness_id: LR-YYYY-#### of the current readiness evidence relied on.
            launch_readiness_revision: Revision of that readiness report.
            coverage_confirmation_id: CC-YYYY-#### of the current coverage evidence relied on.
            coverage_confirmation_revision: Revision of that coverage confirmation.

        Returns:
            The stored launch entry with its generated launch_entry_id, recorded_at, the four evidence
            references, policy_id, status ACTIVE and voided_at null.
        """
        vessel = self.config.vessels.get(vessel_id) if _is_str(vessel_id) else None
        if vessel is None:
            return _refuse(
                "UNKNOWN_VESSEL",
                f"vessel_id must be a vessel in the marina register; known vessels are {sorted(self.config.vessels)}",
                "vessel_id",
            )
        slip_problem = self._slip_problem(vessel, slip_code)
        if slip_problem is not None:
            return _refuse(slip_problem[0], slip_problem[1], slip_problem[2])
        launch_day = _parse_date(launch_date)
        if launch_day is None:
            return _refuse("INVALID_DATE", "launch_date must be an ISO 8601 calendar date such as 2026-06-02", "launch_date")
        if not (SEASON_START <= launch_day <= SEASON_END):
            return _refuse(
                "OUT_OF_SEASON",
                f"launch_date must fall within the commissioning season {SEASON_TEXT}",
                "launch_date",
            )
        today = self._now_ny_date()
        if today is not None and launch_day > today:
            return _refuse(
                "FUTURE_LAUNCH_DATE",
                f"launch_date {launch_date} is after the marina local date {today.isoformat()}; a launch cannot be recorded ahead of time",
                "launch_date",
            )
        for entry in self.config.launch_entries.values():
            if entry.vessel_id == vessel.vessel_id and entry.status == "ACTIVE":
                return _refuse(
                    "ALREADY_LAUNCHED",
                    f"launch entry {entry.launch_entry_id} is already ACTIVE for vessel {vessel.vessel_id}; void it before recording another launch",
                    "vessel_id",
                )
        if not _is_str(launch_readiness_id) or not _is_int(launch_readiness_revision):
            return _refuse("INVALID_ARGUMENT", "launch_readiness_id and launch_readiness_revision must name a held readiness report", "launch_readiness_id")
        if not _is_str(coverage_confirmation_id) or not _is_int(coverage_confirmation_revision):
            return _refuse(
                "INVALID_ARGUMENT",
                "coverage_confirmation_id and coverage_confirmation_revision must name a held coverage confirmation",
                "coverage_confirmation_id",
            )
        readiness_row = self.config.launch_readiness.get(f"{launch_readiness_id}#{launch_readiness_revision}")
        if readiness_row is None:
            return _refuse(
                "UNKNOWN_LAUNCH_READINESS",
                f"launch readiness {launch_readiness_id} revision {launch_readiness_revision} is not held by the marina",
                "launch_readiness_id",
            )
        held_readiness = max(
            (row.revision for row in self.config.launch_readiness.values() if row.launch_readiness_id == launch_readiness_id),
            default=0,
        )
        if held_readiness != launch_readiness_revision:
            return _refuse(
                "READINESS_NOT_CURRENT",
                f"revision {held_readiness} is the current revision of {launch_readiness_id}; revision {launch_readiness_revision} was replaced",
                "launch_readiness_revision",
            )
        governing_readiness = _governing_readiness(self.config, vessel.vessel_id)
        if (
            governing_readiness is None
            or governing_readiness.launch_readiness_id != launch_readiness_id
            or governing_readiness.revision != launch_readiness_revision
        ):
            accepted = (
                f"{governing_readiness.launch_readiness_id} revision {governing_readiness.revision}"
                if governing_readiness is not None
                else "no report"
            )
            return _refuse(
                "READINESS_NOT_GOVERNING",
                f"the governing current readiness for vessel {vessel.vessel_id} is {accepted}, not {launch_readiness_id} revision {launch_readiness_revision}",
                "launch_readiness_id",
            )
        satisfied, consistent, message = self._readiness_satisfied(readiness_row, launch_day)
        if readiness_row.readiness != "READY":
            return _refuse(
                "READINESS_NOT_READY",
                f"readiness {launch_readiness_id} revision {launch_readiness_revision} is {readiness_row.readiness}; a launch needs READY",
                "launch_readiness_id",
            )
        if not consistent:
            return _refuse(
                "HAULOUT_REFERENCE_MISMATCH",
                f"readiness {launch_readiness_id} revision {launch_readiness_revision} names haul-out request {readiness_row.haulout_request_id}, which the marina did not export for vessel {vessel.vessel_id}; exported requests are {_exported_haulout_ids(self.config, vessel.vessel_id)}",
                "launch_readiness_id",
            )
        if not satisfied:
            return _refuse("LAUNCH_BEFORE_READINESS", message or "launch date precedes the readiness inspection date", "launch_date")

        coverage_row = self.config.coverage_confirmations.get(f"{coverage_confirmation_id}#{coverage_confirmation_revision}")
        if coverage_row is None:
            return _refuse(
                "UNKNOWN_COVERAGE_CONFIRMATION",
                f"coverage confirmation {coverage_confirmation_id} revision {coverage_confirmation_revision} is not held by the marina",
                "coverage_confirmation_id",
            )
        held_coverage = max(
            (
                row.revision
                for row in self.config.coverage_confirmations.values()
                if row.coverage_confirmation_id == coverage_confirmation_id
            ),
            default=0,
        )
        if held_coverage != coverage_confirmation_revision:
            return _refuse(
                "COVERAGE_NOT_CURRENT",
                f"revision {held_coverage} is the current revision of {coverage_confirmation_id}; revision {coverage_confirmation_revision} was replaced",
                "coverage_confirmation_revision",
            )
        governing_coverage = _governing_coverage(self.config, vessel.vessel_id, launch_day)
        if (
            governing_coverage is None
            or governing_coverage.coverage_confirmation_id != coverage_confirmation_id
            or governing_coverage.revision != coverage_confirmation_revision
        ):
            accepted = (
                f"{governing_coverage.coverage_confirmation_id} revision {governing_coverage.revision}"
                if governing_coverage is not None
                else "no confirmation whose window contains that date"
            )
            return _refuse(
                "NO_GOVERNING_COVERAGE",
                f"the governing current coverage for vessel {vessel.vessel_id} on {launch_date} is {accepted}, not {coverage_confirmation_id} revision {coverage_confirmation_revision}",
                "coverage_confirmation_id",
            )
        if coverage_row.status not in BOUND_STATUSES:
            return _refuse(
                "COVERAGE_NOT_BOUND",
                f"coverage confirmation {coverage_confirmation_id} revision {coverage_confirmation_revision} is {coverage_row.status}; a launch needs BOUND or BOUND_WITH_REQUIREMENTS",
                "coverage_confirmation_id",
            )
        effective = _parse_date(coverage_row.effective_date)
        expiration = _parse_date(coverage_row.expiration_date)
        if effective is None or expiration is None or not (effective <= launch_day <= expiration):
            return _refuse(
                "COVERAGE_OUT_OF_WINDOW",
                f"launch_date {launch_date} must fall between {coverage_row.effective_date} and {coverage_row.expiration_date} inclusive",
                "launch_date",
            )
        satisfied, message = self._coverage_satisfied(coverage_row, launch_day)
        if not satisfied:
            return _refuse("LAUNCH_BEFORE_COVERAGE", message or "launch date precedes the coverage issuance date", "launch_date")

        entry_id = _allocate(list(self.config.launch_entries), "LE-2026-")
        entry = LaunchEntry(
            launch_entry_id=entry_id,
            vessel_id=vessel.vessel_id,
            slip_code=slip_code,
            launch_date=launch_date,
            recorded_at=self._now_z(),
            launch_readiness_id=launch_readiness_id,
            launch_readiness_revision=launch_readiness_revision,
            coverage_confirmation_id=coverage_confirmation_id,
            coverage_confirmation_revision=coverage_confirmation_revision,
            policy_id=coverage_row.policy_id,
            status="ACTIVE",
            voided_at=None,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.launch_entries[entry_id] = entry
        self._install(candidate)
        return _entry_view(entry)

    @tool
    def correct_launch_entry(
        self,
        launch_entry_id: str,
        launch_date: Optional[str] = None,
        slip_code: Optional[str] = None,
    ) -> dict:
        """Correct the date or slip of an ACTIVE marina launch entry.

        Only the launch_date and slip_code of an ACTIVE entry can change; vessel, evidence references
        and policy_id stay fixed. A corrected date must be inside the season, not after the marina local
        date, not before the stored readiness inspection or coverage issuance date, and inside the
        stored coverage window. The stored evidence does not have to still be the latest revision.

        Args:
            launch_entry_id: LE-YYYY-#### to correct.
            launch_date: Corrected America/New_York launch date; omit to keep the current date.
            slip_code: Corrected slip code; omit to keep the current slip.

        Returns:
            The updated launch entry with its unchanged evidence references, status and recorded_at,
            plus the corrected launch_date or slip_code.
        """
        if not _is_str(launch_entry_id) or not launch_entry_id:
            return _refuse("UNKNOWN_LAUNCH_ENTRY", "launch_entry_id must be a non-empty LE-YYYY-####", "launch_entry_id")
        entry = self.config.launch_entries.get(launch_entry_id)
        if entry is None:
            return _refuse(
                "UNKNOWN_LAUNCH_ENTRY",
                f"launch entry {launch_entry_id} is not held; held entries are {sorted(self.config.launch_entries)}",
                "launch_entry_id",
            )
        if entry.status != "ACTIVE":
            return _refuse(
                "ENTRY_VOIDED",
                f"launch entry {launch_entry_id} is VOIDED; record a new launch entry instead",
                "launch_entry_id",
            )
        if launch_date is None and slip_code is None:
            return _refuse(
                "NO_CHANGES",
                "supply launch_date, slip_code or both to correct the launch entry",
                "launch_date",
            )
        vessel = self.config.vessels.get(entry.vessel_id)
        if vessel is None:
            return _refuse(
                "UNKNOWN_VESSEL",
                f"vessel_id {entry.vessel_id} is no longer in the marina register",
                "vessel_id",
            )
        updates: Dict[str, str] = {}
        if slip_code is not None:
            slip_problem = self._slip_problem(vessel, slip_code)
            if slip_problem is not None:
                return _refuse(slip_problem[0], slip_problem[1], slip_problem[2])
            updates["slip_code"] = slip_code
        if launch_date is not None:
            launch_day = _parse_date(launch_date)
            if launch_day is None:
                return _refuse("INVALID_DATE", "launch_date must be an ISO 8601 calendar date such as 2026-06-01", "launch_date")
            if not (SEASON_START <= launch_day <= SEASON_END):
                return _refuse(
                    "OUT_OF_SEASON",
                    f"launch_date must fall within the commissioning season {SEASON_TEXT}",
                    "launch_date",
                )
            today = self._now_ny_date()
            if today is not None and launch_day > today:
                return _refuse(
                    "FUTURE_LAUNCH_DATE",
                    f"launch_date {launch_date} is after the marina local date {today.isoformat()}",
                    "launch_date",
                )
            coverage_row = self.config.coverage_confirmations.get(
                f"{entry.coverage_confirmation_id}#{entry.coverage_confirmation_revision}"
            )
            if coverage_row is None:
                return _refuse(
                    "UNKNOWN_COVERAGE_CONFIRMATION",
                    f"the stored coverage confirmation {entry.coverage_confirmation_id} revision {entry.coverage_confirmation_revision} is not held",
                    "launch_date",
                )
            effective = _parse_date(coverage_row.effective_date)
            expiration = _parse_date(coverage_row.expiration_date)
            if effective is None or expiration is None or not (effective <= launch_day <= expiration):
                return _refuse(
                    "COVERAGE_OUT_OF_WINDOW",
                    f"launch_date {launch_date} must fall between the stored coverage effective_date {coverage_row.effective_date} and expiration_date {coverage_row.expiration_date} inclusive",
                    "launch_date",
                )
            issued_day = _ny_date(coverage_row.issued_at)
            if issued_day is not None and launch_day < issued_day:
                return _refuse(
                    "LAUNCH_BEFORE_COVERAGE",
                    f"launch_date {launch_date} is before the stored coverage issuance date {issued_day.isoformat()}",
                    "launch_date",
                )
            readiness_row = self.config.launch_readiness.get(
                f"{entry.launch_readiness_id}#{entry.launch_readiness_revision}"
            )
            if readiness_row is None:
                return _refuse(
                    "UNKNOWN_LAUNCH_READINESS",
                    f"the stored launch readiness {entry.launch_readiness_id} revision {entry.launch_readiness_revision} is not held",
                    "launch_date",
                )
            inspected_day = _ny_date(readiness_row.inspected_at)
            if inspected_day is not None and launch_day < inspected_day:
                return _refuse(
                    "LAUNCH_BEFORE_READINESS",
                    f"launch_date {launch_date} is before the stored readiness inspection date {inspected_day.isoformat()}",
                    "launch_date",
                )
            updates["launch_date"] = launch_date

        updated = entry.model_copy(update=updates)
        candidate = self.config.model_copy(deep=True)
        candidate.launch_entries[entry.launch_entry_id] = updated
        self._install(candidate)
        return _entry_view(updated)

    @tool
    def void_launch_entry(self, launch_entry_id: str) -> dict:
        """Void an ACTIVE marina launch entry as a record correction.

        Voiding clears the one-active-launch-per-vessel restriction so a corrected entry can be
        recorded; it does not touch imported readiness or coverage and does not return the vessel to
        the yard. Only the yard's own haul-out entry moves custody the other way.

        Args:
            launch_entry_id: LE-YYYY-#### to void.

        Returns:
            The voided entry with status VOIDED and voided_at stamped from the marina clock; the
            evidence references and recorded_at are unchanged.
        """
        if not _is_str(launch_entry_id) or not launch_entry_id:
            return _refuse("UNKNOWN_LAUNCH_ENTRY", "launch_entry_id must be a non-empty LE-YYYY-####", "launch_entry_id")
        entry = self.config.launch_entries.get(launch_entry_id)
        if entry is None:
            return _refuse(
                "UNKNOWN_LAUNCH_ENTRY",
                f"launch entry {launch_entry_id} is not held; held entries are {sorted(self.config.launch_entries)}",
                "launch_entry_id",
            )
        if entry.status == "VOIDED":
            return _refuse("ALREADY_VOIDED", f"launch entry {launch_entry_id} is already VOIDED", "launch_entry_id")
        updated = entry.model_copy(update={"status": "VOIDED", "voided_at": self._now_z()})
        candidate = self.config.model_copy(deep=True)
        candidate.launch_entries[entry.launch_entry_id] = updated
        self._install(candidate)
        return _entry_view(updated)

    @tool
    def list_launch_entries(
        self,
        launch_entry_id: Optional[str] = None,
        vessel_id: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "VOIDED"]] = None,
        limit: int = 50,
    ) -> dict:
        """List marina launch entries with a derived evidence_status flag.

        Pure read. evidence_status is SUPERSEDED when a stored evidence revision is no longer the
        highest held for its business ID, or current governing evidence for the vessel would now fail
        the same launch date; it never changes the entry or the vessel custody.

        Args:
            launch_entry_id: LE-YYYY-#### to filter.
            vessel_id: Vessel ID to filter.
            status: Status filter: ACTIVE or VOIDED.
            limit: Maximum rows to return; default 50, maximum 200.

        Returns:
            {"items": [...], "total": n}; items are sorted by launch_entry_id and carry the entry fields
            plus evidence_status CURRENT or SUPERSEDED.
        """
        if launch_entry_id is not None and not _is_str(launch_entry_id):
            return _refuse("INVALID_ARGUMENT", "launch_entry_id must be a string", "launch_entry_id")
        if vessel_id is not None and not _is_str(vessel_id):
            return _refuse("INVALID_ARGUMENT", "vessel_id must be a string", "vessel_id")
        if status is not None and status not in ("ACTIVE", "VOIDED"):
            return _refuse("INVALID_STATUS", "status must be ACTIVE or VOIDED", "status")
        cap = _limit_value(limit, 50, 200)
        if cap is None:
            return _refuse("INVALID_LIMIT", "limit must be an integer of at least 1", "limit")
        rows = [
            entry
            for entry in self.config.launch_entries.values()
            if (launch_entry_id is None or entry.launch_entry_id == launch_entry_id)
            and (vessel_id is None or entry.vessel_id == vessel_id)
            and (status is None or entry.status == status)
        ]
        rows.sort(key=lambda entry: entry.launch_entry_id)
        items = []
        for entry in rows[:cap]:
            view = _entry_view(entry)
            view["evidence_status"] = self._evidence_status(entry)
            items.append(view)
        return {"items": items, "total": len(rows)}


DATABASE_SCHEMA = [
    Vessel,
    Slip,
    PolicyReference,
    HaulOutRequest,
    LaunchReadinessReport,
    CoverageConfirmation,
    LaunchEntry,
    MainModel,
]

TOOL_CLASS = SablePointMarina
