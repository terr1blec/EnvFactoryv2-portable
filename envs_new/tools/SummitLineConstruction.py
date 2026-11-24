"""SummitLineConstruction — outside-plant contractor workspace for the North Fork County fiber build.

The construction supervisor imports issued service-drop work orders from NorthForkFiber, schedules
local crews, records installed strand plus the worst-case splice-loss acceptance test, and exports
versioned as-built completion wires (original, correction, withdrawal, replacement). Peer work-order
records are preserved verbatim; only as-built versions and local dispatch/field records are authored here.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import math
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Local policy constants
# ---------------------------------------------------------------------------

SPLICE_PASS_MAX_DB = Decimal("0.30")  # TIA-568.3-D field fusion-splice ceiling used locally
CONSTRUCTION_SEASON_START = date(2026, 4, 1)
CONSTRUCTION_SEASON_END = date(2026, 10, 31)
WORK_TYPES = ("DROP", "SPLICE", "TRENCH")
WORK_ORDER_STATUSES = ("ISSUED", "CORRECTED", "WITHDRAWN")
AS_BUILT_STATUSES = ("COMPLETE", "CORRECTED", "WITHDRAWN")
DRAFT_STATES = ("DRAFT", "EXPORTED", "DISCARDED")
EXPORT_ACTIONS = ("ORIGINAL", "CORRECTION", "WITHDRAWAL", "REPLACEMENT")


# ---------------------------------------------------------------------------
# Refusal envelope and input validation helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled, atomic refusal surfaced as the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.payload: Dict[str, object] = {"error": {"code": code, "message": message}}
        if field is not None:
            self.payload["error"]["field"] = field  # type: ignore[index]


def _fail(code: str, message: str, field: Optional[str] = None):
    raise _Refusal(code, message, field)


def _need_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _fail("invalid_field", f"{field} must be a non-empty string.", field)
    return value


def _need_enum(value, field: str, allowed: tuple) -> str:
    if not isinstance(value, str) or value not in allowed:
        _fail(
            "invalid_field",
            f"{field} must be one of {', '.join(allowed)}; got {value!r}.",
            field,
        )
    return value


def _need_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _fail("invalid_field", f"{field} must be an integer; got {value!r}.", field)
    if minimum is not None and value < minimum:
        _fail("invalid_field", f"{field} must be at least {minimum}; got {value}.", field)
    return value


def _need_optional_int(value, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _need_int(value, field, minimum)


def _need_loss(value, field: str = "splice_loss_db") -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail("invalid_field", f"{field} must be a decimal number of dB; got {value!r}.", field)
    if not math.isfinite(float(value)):
        _fail("invalid_field", f"{field} must be a finite decimal number of dB.", field)
    try:
        dec = Decimal(str(value))
    except InvalidOperation:
        _fail("invalid_field", f"{field} must be a decimal number of dB.", field)
    if dec < 0:
        _fail("invalid_field", f"{field} must be non-negative; got {value}.", field)
    if dec.as_tuple().exponent < -2:
        _fail(
            "invalid_field",
            f"{field} must carry at most two decimal places (0.01 dB resolution); got {value}.",
            field,
        )
    return float(dec)


def _test_result_for(loss: float) -> str:
    return "PASS" if Decimal(str(loss)) <= SPLICE_PASS_MAX_DB else "FAIL"


def _need_date(value, field: str) -> date:
    if not isinstance(value, str):
        _fail("invalid_field", f"{field} must be a calendar date string such as 2026-04-14.", field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        _fail(
            "invalid_field",
            f"{field} must be a valid ISO 8601 calendar date such as 2026-04-14; got {value!r}.",
            field,
        )


def _need_utc(value, field: str) -> datetime:
    if not isinstance(value, str):
        _fail(
            "invalid_field",
            f"{field} must be an ISO 8601 UTC timestamp string such as 2026-04-06T13:00:00Z.",
            field,
        )
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        _fail(
            "invalid_field",
            f"{field} must be an exact ISO 8601 UTC timestamp such as 2026-04-06T13:00:00Z; got {value!r}.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        _fail(
            "invalid_field",
            f"{field} must be an exact ISO 8601 UTC timestamp with a UTC designator; got {value!r}.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _central_utc_offset_hours(utc_dt: datetime) -> int:
    """US Central offset (America/Chicago) for a UTC instant, derived from the statutory rules."""
    year = utc_dt.year
    march_first = date(year, 3, 1)
    first_sunday_march = 1 + (6 - march_first.weekday()) % 7
    dst_start = datetime(year, 3, first_sunday_march + 7, 8, 0, tzinfo=timezone.utc)
    nov_first = date(year, 11, 1)
    first_sunday_november = 1 + (6 - nov_first.weekday()) % 7
    dst_end = datetime(year, 11, first_sunday_november, 7, 0, tzinfo=timezone.utc)
    return -5 if dst_start <= utc_dt < dst_end else -6


def _central_date(utc_dt: datetime) -> date:
    return (utc_dt + timedelta(hours=_central_utc_offset_hours(utc_dt))).date()


def _next_id(taken_keys, prefix: str) -> str:
    """Deterministic scanning allocator that never reuses an existing local identifier."""
    used = set(taken_keys)
    counter = 1
    while f"{prefix}{counter:04d}" in used:
        counter += 1
    return f"{prefix}{counter:04d}"


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class ServiceAddress(BaseModel):
    address_id: str = Field(..., description="Shared address identifier, such as ADDR-1042.")
    display_name: str = Field(..., description="Shared display name, such as 1420 Willow Lane.")


class Crew(BaseModel):
    crew_id: str = Field(..., description="Local crew identifier, such as CRW-01; never travels on a wire.")
    name: str = Field(..., description="Crew display name, for example Alpha line crew.")
    home_base: str = Field(..., description="Local dispatch base label.")
    active: bool = Field(default=True, description="Whether the crew can be newly scheduled or named on a draft.")


class ReceivedWorkOrderVersion(BaseModel):
    version_key: str = Field(..., description="Local storage key '<work_order_id>@v<version>'.")
    work_order_id: str = Field(..., description="Business ID shared by all versions of the work order.")
    service_order_id: str = Field(..., description="NorthForkFiber service-order ID; fixed across versions.")
    service_address_id: str = Field(..., description="Shared address ID; fixed across versions.")
    work_type: Literal["DROP", "SPLICE", "TRENCH"] = Field(..., description="Work type; fixed across versions.")
    fiber_count: int = Field(..., ge=1, description="Fiber count as issued for this version.")
    strand_length_m: int = Field(..., ge=1, description="Planned/ordered strand length in whole meters.")
    scheduled_date: str = Field(..., description="Peer-planned America/Chicago calendar date, stored as received.")
    version: int = Field(..., ge=1, description="Positive work-order version; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null for version 1; otherwise the immediately preceding version."
    )
    status: Literal["ISSUED", "CORRECTED", "WITHDRAWN"] = Field(..., description="Status of this received version.")
    issued_at: str = Field(..., description="Exact ISO 8601 UTC issuance timestamp received from NorthForkFiber.")
    received_at: str = Field(..., description="Local ISO 8601 UTC receipt timestamp; not part of the wire.")


class InstallationDraft(BaseModel):
    draft_id: str = Field(..., description="Local draft identifier generated on creation.")
    work_order_id: str = Field(..., description="Received work-order business ID this draft belongs to.")
    work_order_version: int = Field(..., ge=1, description="Work-order version executed and authorized.")
    crew_id: str = Field(..., description="Local crew that performed the work.")
    strand_length_m: int = Field(..., ge=1, description="As-installed strand length in whole meters.")
    splice_loss_db: float = Field(
        ..., ge=0, description="Worst measured bidirectional-average splice loss in decimal dB (0.01 dB steps)."
    )
    test_result: Literal["PASS", "FAIL"] = Field(..., description="PASS iff splice_loss_db <= 0.30 dB, else FAIL.")
    completed_at: str = Field(..., description="Exact ISO 8601 UTC physical splice/test event time.")
    work_date: str = Field(..., description="America/Chicago calendar date derived from completed_at.")
    state: Literal["DRAFT", "EXPORTED", "DISCARDED"] = Field(..., description="DRAFT, EXPORTED or DISCARDED.")
    exported_version: Optional[int] = Field(
        default=None, description="As-built version created from this draft, or null while unexported."
    )
    created_at: str = Field(..., description="ISO 8601 UTC creation timestamp.")
    updated_at: str = Field(..., description="ISO 8601 UTC last-edit timestamp.")


class AsBuiltVersion(BaseModel):
    version_key: str = Field(..., description="Local storage key '<work_order_id>@v<version>'.")
    work_order_id: str = Field(..., description="As-built business ID; there is no separate as_built_id.")
    work_order_version: int = Field(..., ge=1, description="Upstream work-order version this as-built authorizes.")
    service_address_id: str = Field(..., description="Copied from the authorized work-order version.")
    fiber_count: int = Field(..., ge=1, description="Copied from the authorized work-order version.")
    strand_length_m: int = Field(..., ge=1, description="As-installed strand length in whole meters.")
    splice_loss_db: float = Field(..., ge=0, description="Worst measured bidirectional-average splice loss in dB.")
    test_result: Literal["PASS", "FAIL"] = Field(..., description="Acceptance result recorded with the event.")
    version: int = Field(..., ge=1, description="Positive as-built version; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on the original version; otherwise the immediately prior as-built version."
    )
    status: Literal["COMPLETE", "CORRECTED", "WITHDRAWN"] = Field(..., description="Status of this as-built version.")
    completed_at: str = Field(..., description="Exact ISO 8601 UTC physical splice/test event time.")


class CrewAssignment(BaseModel):
    assignment_id: str = Field(..., description="Local booking identifier generated by schedule_crew.")
    work_order_id: str = Field(..., description="Received work-order business ID being scheduled.")
    work_order_version: int = Field(..., ge=1, description="Work-order version current at scheduling time.")
    crew_id: str = Field(..., description="Scheduled crew identifier.")
    scheduled_date: str = Field(..., description="America/Chicago calendar date within the 2026 construction season.")
    status: Literal["SCHEDULED", "CANCELLED"] = Field(..., description="SCHEDULED or CANCELLED.")
    created_at: str = Field(..., description="ISO 8601 UTC booking timestamp.")
    cancelled_at: Optional[str] = Field(default=None, description="ISO 8601 UTC cancellation timestamp, or null.")


def _opening_work_order_versions() -> Dict[str, ReceivedWorkOrderVersion]:
    opening = ReceivedWorkOrderVersion(
        version_key="WO-2026-0007@v1",
        work_order_id="WO-2026-0007",
        service_order_id="SO-2026-0018",
        service_address_id="ADDR-1042",
        work_type="DROP",
        fiber_count=12,
        strand_length_m=185,
        scheduled_date="2026-04-14",
        version=1,
        supersedes_version=None,
        status="ISSUED",
        issued_at="2026-04-06T13:00:00Z",
        received_at="2026-04-06T13:00:00Z",
    )
    return {opening.version_key: opening}


def _default_crews() -> Dict[str, Crew]:
    rows = [
        Crew(crew_id="CRW-01", name="Alpha line crew", home_base="SummitLine North Fork yard", active=True),
        Crew(crew_id="CRW-02", name="Bravo splice crew", home_base="SummitLine North Fork yard", active=True),
        Crew(crew_id="CRW-03", name="Charlie trench crew", home_base="SummitLine Cedar yard", active=True),
    ]
    return {row.crew_id: row for row in rows}


def _default_service_addresses() -> Dict[str, ServiceAddress]:
    rows = [
        ServiceAddress(address_id="ADDR-1042", display_name="1420 Willow Lane"),
        ServiceAddress(address_id="ADDR-1051", display_name="88 Mill Road"),
    ]
    return {row.address_id: row for row in rows}


class SummitLineConstructionState(BaseModel):
    current_time: str = Field(
        default="2026-04-06T13:00:00+00:00",
        description="Environment clock in ISO 8601 UTC; tools stamp records with it and never advance it.",
    )
    work_order_versions: Dict[str, ReceivedWorkOrderVersion] = Field(
        default_factory=_opening_work_order_versions,
        description="Received peer work-order versions keyed by '<work_order_id>@v<version>'; append-only.",
    )
    as_built_versions: Dict[str, AsBuiltVersion] = Field(
        default_factory=dict,
        description="Transmitted as-built versions keyed by '<work_order_id>@v<version>'; append-only.",
    )
    installation_drafts: Dict[str, InstallationDraft] = Field(
        default_factory=dict, description="Local installation drafts keyed by draft_id."
    )
    crew_assignments: Dict[str, CrewAssignment] = Field(
        default_factory=dict, description="Local crew bookings keyed by assignment_id."
    )
    crews: Dict[str, Crew] = Field(default_factory=_default_crews, description="Local crew reference rows.")
    service_addresses: Dict[str, ServiceAddress] = Field(
        default_factory=_default_service_addresses, description="Shared address reference rows for display names."
    )


DATABASE_SCHEMA = [
    ServiceAddress,
    Crew,
    ReceivedWorkOrderVersion,
    InstallationDraft,
    AsBuiltVersion,
    CrewAssignment,
    SummitLineConstructionState,
]


# ---------------------------------------------------------------------------
# Authoring policy for Seed/Advance
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/work_order_versions", "/crews", "/service_addresses"],
    "advance": [],
    "protected": ["/current_time"],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate SummitLineConstruction domain invariants for authored state edits."""
    before_wos = before.get("work_order_versions") or {}
    after_wos = after.get("work_order_versions") or {}

    for key, row in before_wos.items():
        if key not in after_wos:
            raise ValueError(
                f"work_order_versions[{key!r}] is committed received peer history and cannot be removed; "
                "keep every received work-order version."
            )
        if after_wos[key] != row:
            raise ValueError(
                f"work_order_versions[{key!r}] is a received peer version and cannot be edited; "
                "append a later version through import_work_order instead."
            )

    wo_groups: Dict[str, List[dict]] = {}
    for key, row in after_wos.items():
        wo_id = row.get("work_order_id")
        expected_key = f"{wo_id}@v{row.get('version')}"
        if key != expected_key:
            raise ValueError(
                f"work_order_versions[{key!r}] must be keyed as '<work_order_id>@v<version>'; "
                f"expected key {expected_key!r}."
            )
        wo_groups.setdefault(wo_id, []).append(row)

    for wo_id, rows in wo_groups.items():
        ordered = sorted(rows, key=lambda r: r.get("version") or 0)
        for index, row in enumerate(ordered, start=1):
            if row.get("version") != index:
                raise ValueError(
                    f"work order {wo_id} versions must run 1..n without gaps; got "
                    f"{[r.get('version') for r in ordered]}."
                )
            supersedes = row.get("supersedes_version")
            if index == 1:
                if supersedes is not None:
                    raise ValueError(
                        f"work order {wo_id} version 1 must set supersedes_version to null; got {supersedes}."
                    )
                if row.get("status") != "ISSUED":
                    raise ValueError(
                        f"work order {wo_id} version 1 must have status 'ISSUED'; got {row.get('status')!r}."
                    )
            else:
                if supersedes != index - 1:
                    raise ValueError(
                        f"work order {wo_id} version {index} must set supersedes_version to {index - 1}; "
                        f"got {supersedes}."
                    )
                if row.get("status") not in ("CORRECTED", "WITHDRAWN"):
                    raise ValueError(
                        f"work order {wo_id} version {index} must have status 'CORRECTED' or 'WITHDRAWN'; "
                        f"got {row.get('status')!r}."
                    )
        first = ordered[0]
        for field_name in ("service_order_id", "service_address_id", "work_type"):
            for row in ordered:
                if row.get(field_name) != first.get(field_name):
                    raise ValueError(
                        f"work order {wo_id} keeps {field_name} {first.get(field_name)!r} across every version; "
                        f"version {row.get('version')} carries {row.get(field_name)!r}. A wrong address or work "
                        "type requires a new work_order_id and a WITHDRAWN old record."
                    )

    before_abs = before.get("as_built_versions") or {}
    after_abs = after.get("as_built_versions") or {}

    for key, row in before_abs.items():
        if key not in after_abs:
            raise ValueError(
                f"as_built_versions[{key!r}] is an already transmitted wire and cannot be removed; "
                "append a WITHDRAWN or CORRECTED version instead."
            )
        if after_abs[key] != row:
            raise ValueError(
                f"as_built_versions[{key!r}] is an already transmitted wire and cannot be edited; "
                "append a new as-built version instead."
            )

    ab_groups: Dict[str, List[dict]] = {}
    for key, row in after_abs.items():
        wo_id = row.get("work_order_id")
        expected_key = f"{wo_id}@v{row.get('version')}"
        if key != expected_key:
            raise ValueError(
                f"as_built_versions[{key!r}] must be keyed as '<work_order_id>@v<version>'; "
                f"expected key {expected_key!r}."
            )
        if wo_id not in wo_groups:
            raise ValueError(
                f"as-built {key} references unknown work order {wo_id}; import that work order before "
                "any as-built version exists for it."
            )
        ab_groups.setdefault(wo_id, []).append(row)

    for wo_id, rows in ab_groups.items():
        ordered = sorted(rows, key=lambda r: r.get("version") or 0)
        for index, row in enumerate(ordered, start=1):
            if row.get("version") != index:
                raise ValueError(
                    f"as-built {wo_id} versions must run 1..n without gaps; got "
                    f"{[r.get('version') for r in ordered]}."
                )
            supersedes = row.get("supersedes_version")
            if index == 1:
                if supersedes is not None:
                    raise ValueError(
                        f"as-built {wo_id} version 1 must set supersedes_version to null; got {supersedes}."
                    )
                if row.get("status") != "COMPLETE":
                    raise ValueError(
                        f"as-built {wo_id} version 1 must have status 'COMPLETE'; got {row.get('status')!r}."
                    )
            else:
                if supersedes != index - 1:
                    raise ValueError(
                        f"as-built {wo_id} version {index} must set supersedes_version to {index - 1}; "
                        f"got {supersedes}."
                    )
                if row.get("status") not in ("COMPLETE", "CORRECTED", "WITHDRAWN"):
                    raise ValueError(
                        f"as-built {wo_id} version {index} must have status 'COMPLETE', 'CORRECTED' or "
                        f"'WITHDRAWN'; got {row.get('status')!r}."
                    )
                if row.get("status") == "CORRECTED" and row.get("completed_at") != ordered[index - 2].get("completed_at"):
                    raise ValueError(
                        f"as-built {wo_id} version {index} is a value correction and must preserve completed_at "
                        f"{ordered[index - 2].get('completed_at')!r}; got {row.get('completed_at')!r}. "
                        "Use a WITHDRAWN version plus a COMPLETE replacement to change the event time."
                    )


# ---------------------------------------------------------------------------
# Serializers (public response contract only)
# ---------------------------------------------------------------------------


def _wo_wire(row: ReceivedWorkOrderVersion) -> Dict[str, object]:
    return {
        "work_order_id": row.work_order_id,
        "service_order_id": row.service_order_id,
        "service_address_id": row.service_address_id,
        "work_type": row.work_type,
        "fiber_count": row.fiber_count,
        "strand_length_m": row.strand_length_m,
        "scheduled_date": row.scheduled_date,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "status": row.status,
        "issued_at": row.issued_at,
    }


def _ab_wire(row: AsBuiltVersion) -> Dict[str, object]:
    return {
        "work_order_id": row.work_order_id,
        "work_order_version": row.work_order_version,
        "service_address_id": row.service_address_id,
        "fiber_count": row.fiber_count,
        "strand_length_m": row.strand_length_m,
        "splice_loss_db": row.splice_loss_db,
        "test_result": row.test_result,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "status": row.status,
        "completed_at": row.completed_at,
    }


def _draft_out(row: InstallationDraft) -> Dict[str, object]:
    return {
        "draft_id": row.draft_id,
        "work_order_id": row.work_order_id,
        "work_order_version": row.work_order_version,
        "crew_id": row.crew_id,
        "strand_length_m": row.strand_length_m,
        "splice_loss_db": row.splice_loss_db,
        "test_result": row.test_result,
        "completed_at": row.completed_at,
        "work_date": row.work_date,
        "state": row.state,
        "exported_version": row.exported_version,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _assignment_out(row: CrewAssignment) -> Dict[str, object]:
    return {
        "assignment_id": row.assignment_id,
        "work_order_id": row.work_order_id,
        "work_order_version": row.work_order_version,
        "crew_id": row.crew_id,
        "scheduled_date": row.scheduled_date,
        "status": row.status,
        "created_at": row.created_at,
        "cancelled_at": row.cancelled_at,
    }


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class SummitLineConstruction:
    """Outside-plant contractor workspace for the North Fork County fiber build."""

    def __init__(self, config: dict):
        self.config = SummitLineConstructionState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _need_utc(self.config.current_time, "current_time")

    def _wo_versions(self, work_order_id: str) -> List[ReceivedWorkOrderVersion]:
        rows = [r for r in self.config.work_order_versions.values() if r.work_order_id == work_order_id]
        return sorted(rows, key=lambda r: r.version)

    def _current_wo(self, work_order_id: str) -> Optional[ReceivedWorkOrderVersion]:
        rows = self._wo_versions(work_order_id)
        return rows[-1] if rows else None

    def _ab_versions(self, work_order_id: str) -> List[AsBuiltVersion]:
        rows = [r for r in self.config.as_built_versions.values() if r.work_order_id == work_order_id]
        return sorted(rows, key=lambda r: r.version)

    def _address_name(self, address_id: str) -> Optional[str]:
        row = self.config.service_addresses.get(address_id)
        return row.display_name if row is not None else None

    def _crew(self, crew_id: str) -> Crew:
        row = self.config.crews.get(crew_id)
        if row is None:
            _fail(
                "crew_not_found",
                f"Crew {crew_id} is not a known crew; use list_crews to pick an existing crew_id.",
                "crew_id",
            )
        return row

    def _active_crew(self, crew_id: str) -> Crew:
        crew = self._crew(crew_id)
        if not crew.active:
            _fail(
                "crew_inactive",
                f"Crew {crew_id} ({crew.name}) is inactive and cannot be scheduled or named on a draft; "
                "use list_crews to pick an active crew_id.",
                "crew_id",
            )
        return crew

    def _wo_out(self, row: ReceivedWorkOrderVersion, is_current: bool) -> Dict[str, object]:
        payload = _wo_wire(row)
        payload["received_at"] = row.received_at
        payload["is_current"] = is_current
        payload["service_address_name"] = self._address_name(row.service_address_id)
        return payload

    def _ab_out(self, row: AsBuiltVersion, is_current: bool) -> Dict[str, object]:
        payload = _ab_wire(row)
        current_wo = self._current_wo(row.work_order_id)
        stale = (
            current_wo is None
            or row.work_order_version != current_wo.version
            or current_wo.status == "WITHDRAWN"
        )
        payload["is_current"] = is_current
        payload["stale"] = stale
        return payload

    # -- received work orders ----------------------------------------------

    @tool
    def import_work_order(
        self,
        work_order_id: str,
        service_order_id: str,
        service_address_id: str,
        work_type: Literal["DROP", "SPLICE", "TRENCH"],
        fiber_count: int,
        strand_length_m: int,
        scheduled_date: str,
        version: int,
        supersedes_version: Optional[int],
        status: Literal["ISSUED", "CORRECTED", "WITHDRAWN"],
        issued_at: str,
    ) -> dict:
        """Append a versioned service-drop work order received from NorthForkFiber, preserving every wire value verbatim.

        The eleven arguments are the complete flat handoff payload. Every received version is retained and
        never edited; the highest version is current regardless of timestamp. An exact duplicate of
        work_order_id plus version is refused without a write, service_order_id, service_address_id and
        work_type must match earlier versions of the same work_order_id, and issued_at must be an exact
        ISO 8601 UTC timestamp not later than current_time.

        Args:
            work_order_id: Business ID shared by all versions; unchanged across corrections.
            service_order_id: NorthForkFiber service-order identifier, fixed across versions.
            service_address_id: Shared address identifier such as ADDR-1042; fixed across versions.
            work_type: DROP, SPLICE or TRENCH; fixed across versions.
            fiber_count: Positive integer fiber count for this version.
            strand_length_m: Planned/ordered strand length in whole meters, a positive integer.
            scheduled_date: Peer-planned America/Chicago calendar date (YYYY-MM-DD), stored as received.
            version: Positive integer version; later versions must be the next integer.
            supersedes_version: Null for version 1, otherwise the immediately preceding version.
            status: ISSUED for version 1; CORRECTED or WITHDRAWN for later versions.
            issued_at: Exact ISO 8601 UTC issuance timestamp such as 2026-04-07T14:30:00Z.

        Returns:
            The stored work-order wire object with the eleven payload keys; use work_order_id and version
            with get_work_order, schedule_crew or create_installation_draft. Refusals return an error object.
        """
        try:
            wid = _need_str(work_order_id, "work_order_id")
            soid = _need_str(service_order_id, "service_order_id")
            addr = _need_str(service_address_id, "service_address_id")
            wtype = _need_enum(work_type, "work_type", WORK_TYPES)
            fibers = _need_int(fiber_count, "fiber_count", 1)
            planned = _need_int(strand_length_m, "strand_length_m", 1)
            _need_date(scheduled_date, "scheduled_date")
            ver = _need_int(version, "version", 1)
            supersedes = _need_optional_int(supersedes_version, "supersedes_version", 1)
            wstatus = _need_enum(status, "status", WORK_ORDER_STATUSES)
            issued_dt = _need_utc(issued_at, "issued_at")
            now = self._now()
            if issued_dt > now:
                _fail(
                    "issued_at_in_future",
                    f"issued_at {issued_at} is later than current_time {self.config.current_time}; "
                    "the work order cannot be received before it was issued.",
                    "issued_at",
                )

            if ver == 1:
                if supersedes is not None:
                    _fail(
                        "invalid_field",
                        f"Version 1 of {wid} must set supersedes_version to null; got {supersedes}.",
                        "supersedes_version",
                    )
                if wstatus != "ISSUED":
                    _fail(
                        "invalid_field",
                        f"Version 1 of {wid} must have status ISSUED; got {wstatus}.",
                        "status",
                    )
            else:
                if supersedes != ver - 1:
                    _fail(
                        "invalid_field",
                        f"Version {ver} of {wid} must set supersedes_version to {ver - 1}; got {supersedes}.",
                        "supersedes_version",
                    )
                if wstatus not in ("CORRECTED", "WITHDRAWN"):
                    _fail(
                        "invalid_field",
                        f"Version {ver} of {wid} must have status CORRECTED or WITHDRAWN; got {wstatus}.",
                        "status",
                    )

            held = self._wo_versions(wid)
            if not held and ver != 1:
                _fail(
                    "version_out_of_sequence",
                    f"Work order {wid} has not been received before; the first received version must be 1, not "
                    f"{ver}. Versions must run 1..n without gaps.",
                    "version",
                )
            if held:
                for existing in held:
                    if existing.version == ver:
                        candidate = {
                            "work_order_id": wid,
                            "service_order_id": soid,
                            "service_address_id": addr,
                            "work_type": wtype,
                            "fiber_count": fibers,
                            "strand_length_m": planned,
                            "scheduled_date": scheduled_date,
                            "version": ver,
                            "supersedes_version": supersedes,
                            "status": wstatus,
                            "issued_at": issued_at,
                        }
                        if _wo_wire(existing) == candidate:
                            _fail(
                                "duplicate_import",
                                f"Work order {wid} version {ver} is already held with identical values.",
                                "version",
                            )
                        _fail(
                            "version_conflict",
                            f"Work order {wid} version {ver} is already held with different values; "
                            "a received version is never edited, so import the next version instead.",
                            "version",
                        )
                highest = held[-1].version
                if ver != highest + 1:
                    _fail(
                        "version_out_of_sequence",
                        f"Work order {wid} currently holds version {highest}; the next acceptable version is "
                        f"{highest + 1}, not {ver}. Versions must be the immediately following integer.",
                        "version",
                    )
                first = held[0]
                for field_name, supplied in (
                    ("service_order_id", soid),
                    ("service_address_id", addr),
                    ("work_type", wtype),
                ):
                    if getattr(first, field_name) != supplied:
                        _fail(
                            "fixed_field_conflict",
                            f"Work order {wid} keeps {field_name} {getattr(first, field_name)!r} across versions; "
                            f"version {ver} carries {supplied!r}. A wrong address or work type requires a new "
                            "work_order_id and a WITHDRAWN old record.",
                            field_name,
                        )

            key = f"{wid}@v{ver}"
            row = ReceivedWorkOrderVersion(
                version_key=key,
                work_order_id=wid,
                service_order_id=soid,
                service_address_id=addr,
                work_type=wtype,
                fiber_count=fibers,
                strand_length_m=planned,
                scheduled_date=scheduled_date,
                version=ver,
                supersedes_version=supersedes,
                status=wstatus,
                issued_at=issued_at,
                received_at=self.config.current_time,
            )
            committed = {
                existing.version_key: existing.model_dump()
                for existing in self.config.work_order_versions.values()
            }
            candidate_versions = dict(committed)
            candidate_versions[key] = row.model_dump()
            try:
                validate_authoring(
                    {"work_order_versions": committed},
                    {"work_order_versions": candidate_versions},
                    "seed",
                )
            except ValueError as exc:
                _fail(
                    "invalid_state",
                    f"Importing work order {wid} version {ver} would break the received version history: {exc}",
                    "version",
                )
            self.config.work_order_versions[key] = row
            return _wo_wire(row)
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_work_orders(self, current_only: bool = False) -> dict:
        """List received work-order versions with currentness, receipt time and shared address display name.

        Rows are ordered by work_order_id then version ascending and are not paginated. Reads never change state.

        Args:
            current_only: When true, return only the highest version per work_order_id; default false.

        Returns:
            An object with a work_orders array; each row carries every wire field plus received_at, is_current
            and service_address_name (null when the address has no local reference row).
        """
        try:
            if current_only is None:
                current_only = False
            if not isinstance(current_only, bool):
                _fail("invalid_field", "current_only must be true or false.", "current_only")
            rows = sorted(
                self.config.work_order_versions.values(), key=lambda r: (r.work_order_id, r.version)
            )
            current_map: Dict[str, int] = {}
            for row in rows:
                current_map[row.work_order_id] = max(current_map.get(row.work_order_id, 0), row.version)
            out: List[Dict[str, object]] = []
            for row in rows:
                is_current = current_map.get(row.work_order_id) == row.version
                if current_only and not is_current:
                    continue
                out.append(self._wo_out(row, is_current))
            return {"work_orders": out}
        except _Refusal as exc:
            return exc.payload

    @tool
    def get_work_order(self, work_order_id: str) -> dict:
        """Read the full received version history of one work order, newest last, with currentness flags.

        Args:
            work_order_id: Business ID from list_work_orders, import_work_order or a previously received record.

        Returns:
            An object with work_order_id, service_address_name (null when unknown), current_version and a
            versions array ordered by version ascending, each row holding every wire field plus received_at
            and is_current.
        """
        try:
            wid = _need_str(work_order_id, "work_order_id")
            rows = self._wo_versions(wid)
            if not rows:
                _fail(
                    "work_order_not_found",
                    f"Work order {wid} has not been received; import it or use list_work_orders.",
                    "work_order_id",
                )
            current = rows[-1]
            return {
                "work_order_id": wid,
                "service_address_name": self._address_name(current.service_address_id),
                "current_version": current.version,
                "versions": [self._wo_out(row, row.version == current.version) for row in rows],
            }
        except _Refusal as exc:
            return exc.payload

    # -- crews and dispatch -------------------------------------------------

    @tool
    def list_crews(self) -> dict:
        """List local crews available for scheduling and draft attribution, ordered by crew_id.

        Returns:
            An object with a crews array; each row carries crew_id, name, home_base and active. Crews never
            travel on a wire.
        """
        try:
            rows = sorted(self.config.crews.values(), key=lambda r: r.crew_id)
            return {
                "crews": [
                    {
                        "crew_id": row.crew_id,
                        "name": row.name,
                        "home_base": row.home_base,
                        "active": row.active,
                    }
                    for row in rows
                ]
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def schedule_crew(self, work_order_id: str, crew_id: str, scheduled_date: str) -> dict:
        """Book an active crew against the current non-withdrawn work-order version for one America/Chicago date.

        The booking is local: it has no wire effect and does not complete construction. A crew may hold only one
        SCHEDULED assignment per date and a work order only one SCHEDULED assignment at a time.

        Args:
            work_order_id: Received work-order business ID; its current version is booked.
            crew_id: Active crew identifier from list_crews.
            scheduled_date: America/Chicago calendar date (YYYY-MM-DD) within 2026-04-01..2026-10-31 and not
                before the current local date.

        Returns:
            The created assignment object with assignment_id, work_order_id, work_order_version, crew_id,
            scheduled_date, status SCHEDULED, created_at and cancelled_at null.
        """
        try:
            wid = _need_str(work_order_id, "work_order_id")
            cid = _need_str(crew_id, "crew_id")
            current = self._current_wo(wid)
            if current is None:
                _fail(
                    "work_order_not_found",
                    f"Work order {wid} has not been received; import it before scheduling a crew.",
                    "work_order_id",
                )
            if current.status == "WITHDRAWN":
                _fail(
                    "work_order_withdrawn",
                    f"Work order {wid} version {current.version} is WITHDRAWN and cannot be scheduled.",
                    "work_order_id",
                )
            self._active_crew(cid)
            day = _need_date(scheduled_date, "scheduled_date")
            if day < CONSTRUCTION_SEASON_START or day > CONSTRUCTION_SEASON_END:
                _fail(
                    "date_out_of_season",
                    f"scheduled_date {scheduled_date} is outside the 2026 construction season "
                    f"{CONSTRUCTION_SEASON_START.isoformat()}..{CONSTRUCTION_SEASON_END.isoformat()}.",
                    "scheduled_date",
                )
            today = _central_date(self._now())
            if day < today:
                _fail(
                    "date_in_past",
                    f"scheduled_date {scheduled_date} is before the current America/Chicago date "
                    f"{today.isoformat()}.",
                    "scheduled_date",
                )
            for assignment in self.config.crew_assignments.values():
                if assignment.status != "SCHEDULED":
                    continue
                if assignment.crew_id == cid and assignment.scheduled_date == scheduled_date:
                    _fail(
                        "crew_date_conflict",
                        f"Crew {cid} already holds SCHEDULED assignment {assignment.assignment_id} on "
                        f"{scheduled_date}; cancel it or pick another date.",
                        "scheduled_date",
                    )
                if assignment.work_order_id == wid:
                    _fail(
                        "work_order_already_scheduled",
                        f"Work order {wid} already has SCHEDULED assignment {assignment.assignment_id} "
                        f"on {assignment.scheduled_date}; cancel it before booking again.",
                        "work_order_id",
                    )
            assignment_id = _next_id(self.config.crew_assignments.keys(), "ASG-")
            row = CrewAssignment(
                assignment_id=assignment_id,
                work_order_id=wid,
                work_order_version=current.version,
                crew_id=cid,
                scheduled_date=scheduled_date,
                status="SCHEDULED",
                created_at=self.config.current_time,
                cancelled_at=None,
            )
            self.config.crew_assignments[assignment_id] = row
            return _assignment_out(row)
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_crew_assignments(
        self,
        work_order_id: Optional[str] = None,
        crew_id: Optional[str] = None,
        status: Optional[Literal["SCHEDULED", "CANCELLED"]] = None,
    ) -> dict:
        """List local crew bookings, optionally filtered, ordered by scheduled_date then assignment_id.

        Args:
            work_order_id: Optional work-order business ID filter.
            crew_id: Optional crew identifier filter.
            status: Optional status filter, SCHEDULED or CANCELLED.

        Returns:
            An object with an assignments array; each row carries assignment_id, work_order_id,
            work_order_version, crew_id, scheduled_date, status, created_at and cancelled_at.
        """
        try:
            if work_order_id is not None:
                work_order_id = _need_str(work_order_id, "work_order_id")
            if crew_id is not None:
                crew_id = _need_str(crew_id, "crew_id")
            if status is not None:
                status = _need_enum(status, "status", ("SCHEDULED", "CANCELLED"))
            rows = [r for r in self.config.crew_assignments.values()]
            if work_order_id is not None:
                rows = [r for r in rows if r.work_order_id == work_order_id]
            if crew_id is not None:
                rows = [r for r in rows if r.crew_id == crew_id]
            if status is not None:
                rows = [r for r in rows if r.status == status]
            rows.sort(key=lambda r: (r.scheduled_date, r.assignment_id))
            return {"assignments": [_assignment_out(row) for row in rows]}
        except _Refusal as exc:
            return exc.payload

    @tool
    def cancel_crew_assignment(self, assignment_id: str) -> dict:
        """Cancel a SCHEDULED local crew booking, freeing the crew/date and the work-order slot.

        Args:
            assignment_id: Local assignment identifier from schedule_crew or list_crew_assignments.

        Returns:
            The updated assignment object with status CANCELLED and cancelled_at set to current_time; the
            booking remains readable through list_crew_assignments.
        """
        try:
            aid = _need_str(assignment_id, "assignment_id")
            row = self.config.crew_assignments.get(aid)
            if row is None:
                _fail(
                    "assignment_not_found",
                    f"Assignment {aid} does not exist; use list_crew_assignments to find assignment_id values.",
                    "assignment_id",
                )
            if row.status != "SCHEDULED":
                _fail(
                    "assignment_already_cancelled",
                    f"Assignment {aid} is already CANCELLED (cancelled_at {row.cancelled_at}); only a SCHEDULED "
                    "assignment can be cancelled.",
                    "assignment_id",
                )
            row.status = "CANCELLED"
            row.cancelled_at = self.config.current_time
            return _assignment_out(row)
        except _Refusal as exc:
            return exc.payload

    # -- installation drafts ------------------------------------------------

    @tool
    def create_installation_draft(
        self,
        work_order_id: str,
        work_order_version: int,
        crew_id: str,
        strand_length_m: int,
        splice_loss_db: float,
        completed_at: str,
    ) -> dict:
        """Record the crew's installed strand, worst-case splice loss and physical splice/test event as a local draft.

        The draft is never transmitted. splice_loss_db is the worst measured bidirectional-average splice loss
        for the drop (decimal dB, non-negative, at most two decimals); test_result is derived as PASS iff the
        value is at most 0.30 dB, otherwise FAIL. completed_at must be an exact ISO 8601 UTC event time not later
        than current_time; work_date is its America/Chicago calendar date. Export enforces causal issuance against
        the work order's issued_at.

        Args:
            work_order_id: Received work-order business ID.
            work_order_version: Current non-withdrawn work-order version from get_work_order.
            crew_id: Active crew identifier from list_crews.
            strand_length_m: As-installed strand length in whole meters, a positive integer.
            splice_loss_db: Worst measured splice loss in decimal dB (for example 0.18).
            completed_at: Exact ISO 8601 UTC physical splice/test event time, not later than current_time.

        Returns:
            The draft object with draft_id, derived test_result and work_date, state DRAFT, exported_version null
            and its timestamps; use draft_id with update_installation_draft or export_as_built.
        """
        try:
            wid = _need_str(work_order_id, "work_order_id")
            wver = _need_int(work_order_version, "work_order_version", 1)
            cid = _need_str(crew_id, "crew_id")
            installed = _need_int(strand_length_m, "strand_length_m", 1)
            loss = _need_loss(splice_loss_db, "splice_loss_db")
            completed_dt = _need_utc(completed_at, "completed_at")

            current = self._current_wo(wid)
            if current is None:
                _fail(
                    "work_order_not_found",
                    f"Work order {wid} has not been received; import it before recording an installation.",
                    "work_order_id",
                )
            if current.status == "WITHDRAWN":
                _fail(
                    "work_order_withdrawn",
                    f"Work order {wid} version {current.version} is WITHDRAWN; no installation can be recorded "
                    "against it.",
                    "work_order_id",
                )
            if wver != current.version:
                _fail(
                    "stale_work_order_version",
                    f"Work order {wid} current version is {current.version}; record installations against "
                    f"version {current.version}, not {wver}.",
                    "work_order_version",
                )
            self._active_crew(cid)
            now = self._now()
            if completed_dt > now:
                _fail(
                    "completed_at_in_future",
                    f"completed_at {completed_at} is later than current_time {self.config.current_time}; the "
                    "splice/test event cannot postdate the clock.",
                    "completed_at",
                )

            draft_id = _next_id(self.config.installation_drafts.keys(), "DFT-")
            row = InstallationDraft(
                draft_id=draft_id,
                work_order_id=wid,
                work_order_version=wver,
                crew_id=cid,
                strand_length_m=installed,
                splice_loss_db=loss,
                test_result=_test_result_for(loss),
                completed_at=completed_at,
                work_date=_central_date(completed_dt).isoformat(),
                state="DRAFT",
                exported_version=None,
                created_at=self.config.current_time,
                updated_at=self.config.current_time,
            )
            self.config.installation_drafts[draft_id] = row
            return _draft_out(row)
        except _Refusal as exc:
            return exc.payload

    @tool
    def update_installation_draft(
        self,
        draft_id: str,
        crew_id: Optional[str] = None,
        strand_length_m: Optional[int] = None,
        splice_loss_db: Optional[float] = None,
        completed_at: Optional[str] = None,
    ) -> dict:
        """Edit an unsent draft's crew, installed length, splice loss or event time, recomputing its acceptance result.

        At least one editable field must be supplied. test_result is recomputed from the stored splice_loss_db
        (PASS iff at most 0.30 dB) and work_date from the stored completed_at. work_order_id and
        work_order_version cannot be changed here; discard the draft and create a new one instead.

        Args:
            draft_id: Draft identifier from create_installation_draft or list_installation_drafts.
            crew_id: Optional replacement active crew identifier from list_crews.
            strand_length_m: Optional replacement as-installed length in whole meters, a positive integer.
            splice_loss_db: Optional replacement worst measured splice loss in decimal dB, non-negative, at most
                two decimals.
            completed_at: Optional replacement exact ISO 8601 UTC event time, not later than current_time.

        Returns:
            The updated draft object with recomputed test_result, work_date and updated_at, still in state DRAFT.
        """
        try:
            did = _need_str(draft_id, "draft_id")
            if crew_id is None and strand_length_m is None and splice_loss_db is None and completed_at is None:
                _fail(
                    "no_fields_to_update",
                    "Supply at least one of crew_id, strand_length_m, splice_loss_db or completed_at.",
                    "draft_id",
                )
            row = self.config.installation_drafts.get(did)
            if row is None:
                _fail(
                    "draft_not_found",
                    f"Draft {did} does not exist; use list_installation_drafts to find draft_id values.",
                    "draft_id",
                )
            if row.state != "DRAFT":
                _fail(
                    "draft_not_editable",
                    f"Draft {did} is {row.state} and cannot be edited; only a DRAFT can be updated. Create a new "
                    "draft for further work.",
                    "draft_id",
                )
            new_crew = row.crew_id
            if crew_id is not None:
                new_crew = self._active_crew(_need_str(crew_id, "crew_id")).crew_id
            new_length = row.strand_length_m
            if strand_length_m is not None:
                new_length = _need_int(strand_length_m, "strand_length_m", 1)
            new_loss = row.splice_loss_db
            if splice_loss_db is not None:
                new_loss = _need_loss(splice_loss_db, "splice_loss_db")
            new_completed = row.completed_at
            if completed_at is not None:
                completed_dt = _need_utc(completed_at, "completed_at")
                if completed_dt > self._now():
                    _fail(
                        "completed_at_in_future",
                        f"completed_at {completed_at} is later than current_time {self.config.current_time}; the "
                        "splice/test event cannot postdate the clock.",
                        "completed_at",
                    )
                new_completed = completed_at

            row.crew_id = new_crew
            row.strand_length_m = new_length
            row.splice_loss_db = new_loss
            row.test_result = _test_result_for(new_loss)
            row.completed_at = new_completed
            row.work_date = _central_date(_need_utc(new_completed, "completed_at")).isoformat()
            row.updated_at = self.config.current_time
            return _draft_out(row)
        except _Refusal as exc:
            return exc.payload

    @tool
    def discard_installation_draft(self, draft_id: str) -> dict:
        """Void an unsent draft so known-wrong values never travel on an as-built wire.

        Args:
            draft_id: Draft identifier from create_installation_draft or list_installation_drafts.

        Returns:
            The discarded draft object with state DISCARDED, exported_version null and updated_at set to
            current_time; it stays readable through list_installation_drafts.
        """
        try:
            did = _need_str(draft_id, "draft_id")
            row = self.config.installation_drafts.get(did)
            if row is None:
                _fail(
                    "draft_not_found",
                    f"Draft {did} does not exist; use list_installation_drafts to find draft_id values.",
                    "draft_id",
                )
            if row.state != "DRAFT":
                _fail(
                    "draft_not_discardable",
                    f"Draft {did} is {row.state} and cannot be discarded; only a DRAFT can be discarded.",
                    "draft_id",
                )
            row.state = "DISCARDED"
            row.updated_at = self.config.current_time
            return _draft_out(row)
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_installation_drafts(
        self,
        work_order_id: Optional[str] = None,
        state: Optional[Literal["DRAFT", "EXPORTED", "DISCARDED"]] = None,
    ) -> dict:
        """List local installation drafts, optionally filtered, ordered by created_at then draft_id.

        Args:
            work_order_id: Optional received work-order business ID filter.
            state: Optional draft state filter, DRAFT, EXPORTED or DISCARDED.

        Returns:
            An object with a drafts array; each row carries draft_id, work_order_id, work_order_version, crew_id,
            strand_length_m, splice_loss_db, test_result, completed_at, work_date, state, exported_version and
            timestamps.
        """
        try:
            if work_order_id is not None:
                work_order_id = _need_str(work_order_id, "work_order_id")
            if state is not None:
                state = _need_enum(state, "state", DRAFT_STATES)
            rows = list(self.config.installation_drafts.values())
            if work_order_id is not None:
                rows = [r for r in rows if r.work_order_id == work_order_id]
            if state is not None:
                rows = [r for r in rows if r.state == state]
            rows.sort(key=lambda r: (r.created_at, r.draft_id))
            return {"drafts": [_draft_out(row) for row in rows]}
        except _Refusal as exc:
            return exc.payload

    # -- as-built wire ------------------------------------------------------

    @tool
    def export_as_built(
        self,
        work_order_id: str,
        action: Literal["ORIGINAL", "CORRECTION", "WITHDRAWAL", "REPLACEMENT"],
        draft_id: Optional[str] = None,
    ) -> dict:
        """Emit the next versioned as-built wire to NorthForkFiber: original completion, value correction, withdrawal or replacement.

        ORIGINAL appends version 1 COMPLETE with supersedes_version null. CORRECTION appends CORRECTED with
        supersedes_version set to the prior version and requires the draft's completed_at to equal the current
        as-built event time byte-for-byte. WITHDRAWAL appends WITHDRAWN copying the current as-built values and
        takes no draft. REPLACEMENT appends COMPLETE after a withdrawal and may carry a new completed_at. Every
        exported version requires a DRAFT whose work_order_version equals the current non-withdrawn work-order
        version and whose test_result is PASS; service_address_id and fiber_count are copied from that work-order
        version and are never caller-set.

        Args:
            work_order_id: Received work-order business ID; also the as-built business ID.
            action: ORIGINAL, CORRECTION, WITHDRAWAL or REPLACEMENT.
            draft_id: Draft identifier required for ORIGINAL, CORRECTION and REPLACEMENT; omitted or null for
                WITHDRAWAL.

        Returns:
            The exact as-built wire object with work_order_id, work_order_version, service_address_id,
            fiber_count, strand_length_m, splice_loss_db, test_result, version, supersedes_version, status and
            completed_at. The used draft becomes EXPORTED with exported_version set.
        """
        try:
            wid = _need_str(work_order_id, "work_order_id")
            act = _need_enum(action, "action", EXPORT_ACTIONS)
            if draft_id is not None:
                draft_id = _need_str(draft_id, "draft_id")

            wo_versions = self._wo_versions(wid)
            if not wo_versions:
                _fail(
                    "work_order_not_found",
                    f"Work order {wid} has not been received; no as-built can be exported for it.",
                    "work_order_id",
                )
            current_wo = wo_versions[-1]
            ab_versions = self._ab_versions(wid)
            current_ab = ab_versions[-1] if ab_versions else None

            if act == "WITHDRAWAL":
                if draft_id is not None:
                    _fail(
                        "draft_not_allowed_for_withdrawal",
                        f"A WITHDRAWAL retires the current as-built and takes no draft; drop draft_id {draft_id}.",
                        "draft_id",
                    )
                if current_ab is None:
                    _fail(
                        "as_built_not_found",
                        f"Work order {wid} has no as-built version to withdraw; export an ORIGINAL first.",
                        "work_order_id",
                    )
                if current_ab.status not in ("COMPLETE", "CORRECTED"):
                    _fail(
                        "as_built_already_withdrawn",
                        f"As-built {wid} version {current_ab.version} is already WITHDRAWN; export a REPLACEMENT "
                        "to reissue a COMPLETE version.",
                        "work_order_id",
                    )
                new_version = current_ab.version + 1
                key = f"{wid}@v{new_version}"
                row = AsBuiltVersion(
                    version_key=key,
                    work_order_id=wid,
                    work_order_version=current_ab.work_order_version,
                    service_address_id=current_ab.service_address_id,
                    fiber_count=current_ab.fiber_count,
                    strand_length_m=current_ab.strand_length_m,
                    splice_loss_db=current_ab.splice_loss_db,
                    test_result=current_ab.test_result,
                    version=new_version,
                    supersedes_version=current_ab.version,
                    status="WITHDRAWN",
                    completed_at=current_ab.completed_at,
                )
                self.config.as_built_versions[key] = row
                return _ab_wire(row)

            if draft_id is None:
                _fail(
                    "draft_required",
                    f"{act} is exported from a validated installation draft; supply draft_id from "
                    "list_installation_drafts.",
                    "draft_id",
                )
            draft = self.config.installation_drafts.get(draft_id)
            if draft is None:
                _fail(
                    "draft_not_found",
                    f"Draft {draft_id} does not exist; use list_installation_drafts to find draft_id values.",
                    "draft_id",
                )
            if draft.state != "DRAFT":
                _fail(
                    "draft_not_exportable",
                    f"Draft {draft_id} is {draft.state}; only a DRAFT can be exported. Create a new draft with the "
                    "values you want to transmit.",
                    "draft_id",
                )
            if draft.work_order_id != wid:
                _fail(
                    "draft_work_order_mismatch",
                    f"Draft {draft_id} belongs to work order {draft.work_order_id}, not {wid}; export it against "
                    f"{draft.work_order_id}.",
                    "draft_id",
                )

            if act == "ORIGINAL":
                if ab_versions:
                    _fail(
                        "as_built_already_exists",
                        f"Work order {wid} already holds as-built version {current_ab.version} "
                        f"({current_ab.status}); use CORRECTION for value changes or WITHDRAWAL then REPLACEMENT "
                        "for a new event time.",
                        "work_order_id",
                    )
            elif act == "CORRECTION":
                if current_ab is None:
                    _fail(
                        "as_built_not_found",
                        f"Work order {wid} has no as-built version to correct; export an ORIGINAL first.",
                        "work_order_id",
                    )
                if current_ab.status == "WITHDRAWN":
                    _fail(
                        "as_built_not_correctable",
                        f"As-built {wid} version {current_ab.version} is WITHDRAWN; export a REPLACEMENT instead "
                        "of a CORRECTION.",
                        "work_order_id",
                    )
            else:  # REPLACEMENT
                if current_ab is None:
                    _fail(
                        "as_built_not_found",
                        f"Work order {wid} has no as-built version to replace; export an ORIGINAL first.",
                        "work_order_id",
                    )
                if current_ab.status != "WITHDRAWN":
                    _fail(
                        "replacement_requires_withdrawal",
                        f"As-built {wid} version {current_ab.version} is {current_ab.status}; withdraw it before "
                        "exporting a replacement.",
                        "work_order_id",
                    )

            if current_wo.status == "WITHDRAWN":
                _fail(
                    "work_order_withdrawn",
                    f"Work order {wid} current version {current_wo.version} is WITHDRAWN; no as-built can be "
                    "exported against it.",
                    "work_order_id",
                )
            if draft.work_order_version != current_wo.version:
                _fail(
                    "stale_work_order_version",
                    f"Draft {draft_id} authorizes work-order version {draft.work_order_version}, but {wid} current "
                    f"version is {current_wo.version}; record the installed values against the current version.",
                    "draft_id",
                )
            if _test_result_for(draft.splice_loss_db) != "PASS":
                _fail(
                    "test_result_failed",
                    f"Draft {draft_id} records a FAIL splice test ({draft.splice_loss_db} dB above the 0.30 dB "
                    "ceiling); only a PASS draft can be certified on an as-built wire. Re-splice, retest and edit "
                    "the draft.",
                    "draft_id",
                )

            if act == "CORRECTION":
                if draft.completed_at != current_ab.completed_at:
                    _fail(
                        "completed_at_requires_replacement",
                        f"A correction must preserve completed_at {current_ab.completed_at} byte-for-byte, but the "
                        f"draft carries {draft.completed_at}. A wrong event time requires a WITHDRAWAL then a "
                        "REPLACEMENT.",
                        "completed_at",
                    )
                new_version = current_ab.version + 1
                new_status = "CORRECTED"
            else:
                completed_dt = _need_utc(draft.completed_at, "completed_at")
                if completed_dt > self._now():
                    _fail(
                        "completed_at_in_future",
                        f"Draft {draft_id} completed_at {draft.completed_at} is later than current_time "
                        f"{self.config.current_time}.",
                        "completed_at",
                    )
                earliest = min(_need_utc(row.issued_at, "issued_at") for row in wo_versions)
                if completed_dt < earliest:
                    _fail(
                        "completed_at_before_issuance",
                        f"Draft {draft_id} completed_at {draft.completed_at} precedes the first issuance of {wid} "
                        f"({earliest.strftime('%Y-%m-%dT%H:%M:%SZ')}); the work cannot complete before it was "
                        "issued.",
                        "completed_at",
                    )
                new_version = (current_ab.version if current_ab is not None else 0) + 1
                new_status = "COMPLETE"

            key = f"{wid}@v{new_version}"
            row = AsBuiltVersion(
                version_key=key,
                work_order_id=wid,
                work_order_version=current_wo.version,
                service_address_id=current_wo.service_address_id,
                fiber_count=current_wo.fiber_count,
                strand_length_m=draft.strand_length_m,
                splice_loss_db=draft.splice_loss_db,
                test_result=draft.test_result,
                version=new_version,
                supersedes_version=current_ab.version if current_ab is not None else None,
                status=new_status,
                completed_at=draft.completed_at,
            )
            self.config.as_built_versions[key] = row
            draft.state = "EXPORTED"
            draft.exported_version = new_version
            draft.updated_at = self.config.current_time
            return _ab_wire(row)
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_as_builts(
        self,
        work_order_id: Optional[str] = None,
        status: Optional[Literal["COMPLETE", "CORRECTED", "WITHDRAWN"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List transmitted as-built versions with currentness and stale-authorization flags.

        A version is stale when its work_order_version is not the current work-order version, or when the current
        work-order version is WITHDRAWN; the peer's highest-version-is-current rule can be verified from these rows.
        Rows are ordered by work_order_id then version ascending and are not paginated; reads never change state.

        Args:
            work_order_id: Optional work-order business ID filter.
            status: Optional as-built status filter, COMPLETE, CORRECTED or WITHDRAWN.
            current_only: When true, return only the highest as-built version per work_order_id; default false.

        Returns:
            An object with an as_builts array; each row carries every as-built wire field plus is_current and stale.
        """
        try:
            if work_order_id is not None:
                work_order_id = _need_str(work_order_id, "work_order_id")
            if status is not None:
                status = _need_enum(status, "status", AS_BUILT_STATUSES)
            if current_only is None:
                current_only = False
            if not isinstance(current_only, bool):
                _fail("invalid_field", "current_only must be true or false.", "current_only")
            rows = sorted(
                self.config.as_built_versions.values(), key=lambda r: (r.work_order_id, r.version)
            )
            current_map: Dict[str, int] = {}
            for row in rows:
                current_map[row.work_order_id] = max(current_map.get(row.work_order_id, 0), row.version)
            out: List[Dict[str, object]] = []
            for row in rows:
                is_current = current_map.get(row.work_order_id) == row.version
                if current_only and not is_current:
                    continue
                if work_order_id is not None and row.work_order_id != work_order_id:
                    continue
                if status is not None and row.status != status:
                    continue
                out.append(self._ab_out(row, is_current))
            return {"as_builts": out}
        except _Refusal as exc:
            return exc.payload

    @tool
    def get_as_built(self, work_order_id: str) -> dict:
        """Read the full as-built version history for one work order, oldest first, with currentness flags.

        Args:
            work_order_id: Received work-order business ID; also the as-built business ID.

        Returns:
            An object with work_order_id, current_version (null when no as-builts exist) and a versions array
            ordered by version ascending, each row holding every as-built wire field plus is_current and stale.
        """
        try:
            wid = _need_str(work_order_id, "work_order_id")
            if not self._wo_versions(wid):
                _fail(
                    "work_order_not_found",
                    f"Work order {wid} has not been received; use list_work_orders to find work_order_id values.",
                    "work_order_id",
                )
            rows = self._ab_versions(wid)
            current_version = rows[-1].version if rows else None
            return {
                "work_order_id": wid,
                "current_version": current_version,
                "versions": [self._ab_out(row, row.version == current_version) for row in rows],
            }
        except _Refusal as exc:
            return exc.payload


TOOL_CLASS = SummitLineConstruction
