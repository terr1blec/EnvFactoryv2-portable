"""SaukValleyRiverFest - festival operations console for the 2026 Sauk Valley RiverFest.

Owns the festival midway site permit and the local ride-opening gate. Site permits
authorize site access and electrical service only; they are never operating authority.
Operating authority arrives as IllinoisRideSafety ride-status snapshots via the declared
handoff and is stored verbatim.
"""

from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError, model_validator

from src.utils.decorator import tool


FIXED_EVENT_ID = "FEST-SV-2026"
FIXED_OPERATOR_ID = "OP-STAR-014"
FIXED_MIDWAY_AREA = "MIDWAY-NORTH"
OPENING_CURRENT_TIME = "2026-07-06T14:00:00+00:00"

SITE_PERMIT_STATUS_VALUES = ("ISSUED", "WITHDRAWN")
RIDE_STATUS_VALUES = ("PASS", "FAIL", "VOID")
OPENING_STATUS_VALUES = ("OPEN", "CLOSED", "VOID")
CLOSURE_REASON_VALUES = (
    "STATE_STATUS_BLOCK",
    "PERMIT_EXPIRED",
    "SITE_PERMIT_AUTHORITY_LOST",
    "OPERATING_WINDOW_CLOSED",
    "OPERATOR_DECISION",
)
VOID_REASON_VALUES = ("MISTAKEN_RIDE", "MISTAKEN_TIME", "WRONG_EVIDENCE", "CREATED_IN_ERROR")

Instant = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


# --------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------
def _parse_instant(value: str) -> datetime:
    """Parse a timezone-aware ISO 8601 instant, preserving the instant in UTC."""
    if not isinstance(value, str):
        raise ValueError("must be an ISO 8601 instant string")
    text = value.strip()
    if not text:
        raise ValueError("must not be empty")
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("must be timezone-aware; naive timestamps are not accepted")
    return parsed.astimezone(timezone.utc)


def _fmt(moment: datetime) -> str:
    """Render an instant deterministically in UTC with a trailing Z."""
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    payload: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


def _short(text: str) -> str:
    return text.replace("\n", " ")[:400]


# --------------------------------------------------------------------------------------
# models
# --------------------------------------------------------------------------------------
class FestivalReference(BaseModel):
    """Static event, operator, midway, timezone and status-vocabulary reference."""

    event_id: Literal["FEST-SV-2026"] = Field(
        default="FEST-SV-2026", description="Shared event identifier; always FEST-SV-2026."
    )
    event_name: str = Field(default="2026 Sauk Valley RiverFest", description="Event name.")
    venue: str = Field(
        default=(
            "Sauk Valley RiverFest grounds along the Rock River, Sterling, "
            "Whiteside County, Illinois, United States"
        ),
        description="Festival grounds used by every calendar reference.",
    )
    timezone: str = Field(
        default="America/Chicago",
        description="IANA time zone for every event calendar date and deadline.",
    )
    event_start_date: str = Field(default="2026-07-14", description="First event day, America/Chicago.")
    event_end_date: str = Field(default="2026-07-19", description="Last event day, America/Chicago.")
    setup_start_date: str = Field(default="2026-07-08", description="First midway setup day, America/Chicago.")
    setup_end_date: str = Field(default="2026-07-13", description="Last midway setup day, America/Chicago.")
    operator_id: Literal["OP-STAR-014"] = Field(
        default="OP-STAR-014", description="Shared operator identifier; always OP-STAR-014."
    )
    operator_name: str = Field(default="Starline Rides", description="Operator legal name.")
    midway_area: Literal["MIDWAY-NORTH"] = Field(
        default="MIDWAY-NORTH", description="Shared midway identifier; always MIDWAY-NORTH."
    )
    midway_name: str = Field(
        default="North Midway at Sauk Valley RiverFest grounds", description="Midway display name."
    )
    state_program: Literal["IL-AMUSEMENT"] = Field(
        default="IL-AMUSEMENT", description="Illinois Amusement Ride Safety program label."
    )
    site_permit_statuses: List[Literal["ISSUED", "WITHDRAWN"]] = Field(
        default_factory=lambda: ["ISSUED", "WITHDRAWN"],
        description="Closed site-permit status vocabulary.",
    )
    ride_status_outcomes: List[Literal["PASS", "FAIL", "VOID"]] = Field(
        default_factory=lambda: ["PASS", "FAIL", "VOID"],
        description="Closed imported ride-status outcome vocabulary.",
    )


class Ride(BaseModel):
    """Local ride-location reference row for the North Midway."""

    ride_id: str = Field(min_length=1, description="Shared ride identifier, e.g. RIDE-101.")
    ride_name: str = Field(min_length=1, description="Ride display name, e.g. Star Flyer.")
    manufacturer: Optional[str] = Field(
        default=None,
        description="Manufacturer name when supplied; null when the value is not supplied.",
    )
    serial_number: str = Field(min_length=1, description="Serial number, e.g. SF-22-0142.")
    midway_area: Literal["MIDWAY-NORTH"] = Field(
        default="MIDWAY-NORTH", description="Midway area for this ride; always MIDWAY-NORTH."
    )


class SitePermit(BaseModel):
    """Festival-owned versioned site permit: site access and electrical service only."""

    permit_key: str = Field(
        min_length=1,
        description="Internal row key, site_permit_id plus '#v' and the version.",
    )
    site_permit_id: str = Field(min_length=1, description="Business site-permit identifier.")
    version: int = Field(ge=1, description="Positive version; highest version per ID is current.")
    event_id: Literal["FEST-SV-2026"] = Field(default="FEST-SV-2026", description="Fixed FEST-SV-2026.")
    operator_id: Literal["OP-STAR-014"] = Field(default="OP-STAR-014", description="Fixed OP-STAR-014.")
    midway_area: Literal["MIDWAY-NORTH"] = Field(default="MIDWAY-NORTH", description="Fixed MIDWAY-NORTH.")
    ride_ids: List[str] = Field(default_factory=list, description="Rides covered by this site permit.")
    setup_start: str = Field(description="Timezone-aware ISO 8601 setup-window start instant.")
    setup_end: str = Field(description="Timezone-aware ISO 8601 setup-window end instant.")
    operating_start: str = Field(description="Timezone-aware ISO 8601 operating-window start instant.")
    operating_end: str = Field(description="Timezone-aware ISO 8601 operating-window end instant.")
    electrical_service: str = Field(min_length=1, description="Descriptive electrical service string.")
    status: Literal["ISSUED", "WITHDRAWN"] = Field(description="ISSUED or WITHDRAWN.")
    issued_at: str = Field(description="Timezone-aware ISO 8601 issuance instant of this version.")

    @model_validator(mode="after")
    def _check_windows(self) -> "SitePermit":
        label = f"site permit {self.site_permit_id} version {self.version}"
        if not self.ride_ids:
            raise ValueError(f"{label}: ride_ids must list at least one covered ride")
        if len(self.ride_ids) != len(dict.fromkeys(self.ride_ids)):
            raise ValueError(f"{label}: ride_ids must not repeat a ride")
        try:
            setup_start = _parse_instant(self.setup_start)
            setup_end = _parse_instant(self.setup_end)
            operating_start = _parse_instant(self.operating_start)
            operating_end = _parse_instant(self.operating_end)
            _parse_instant(self.issued_at)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"{label}: {exc}") from exc
        if setup_start >= setup_end:
            raise ValueError(f"{label}: setup_start must be before setup_end")
        if operating_start >= operating_end:
            raise ValueError(f"{label}: operating_start must be before operating_end")
        return self


class RideOperatingStatus(BaseModel):
    """IllinoisRideSafety ride-status snapshot, stored verbatim."""

    ride_status_id: str = Field(min_length=1, description="State snapshot identifier, preserved verbatim.")
    event_id: Literal["FEST-SV-2026"] = Field(default="FEST-SV-2026", description="Must be FEST-SV-2026.")
    operator_id: Literal["OP-STAR-014"] = Field(default="OP-STAR-014", description="Must be OP-STAR-014.")
    ride_id: str = Field(min_length=1, description="Ride covered by the snapshot.")
    ride_name: str = Field(min_length=1, description="Ride name as received; must match the ride reference.")
    permit_id: str = Field(min_length=1, description="Stable Illinois operating-permit identity for the ride.")
    permit_version: int = Field(ge=1, description="Positive version; highest received version is current.")
    status: Literal["PASS", "FAIL", "VOID"] = Field(description="PASS, FAIL or VOID.")
    permit_expires_at: Optional[str] = Field(
        default=None, description="Timezone-aware expiry for PASS; null for FAIL and VOID."
    )
    as_of: str = Field(description="Timezone-aware ISO 8601 state decision instant.")

    @model_validator(mode="after")
    def _check_expiry(self) -> "RideOperatingStatus":
        label = f"ride status {self.ride_status_id}"
        if self.status == "PASS":
            if self.permit_expires_at is None:
                raise ValueError(f"{label}: permit_expires_at is required for PASS")
        elif self.permit_expires_at is not None:
            raise ValueError(f"{label}: permit_expires_at must be null for {self.status}")
        try:
            _parse_instant(self.as_of)
            if self.permit_expires_at is not None:
                _parse_instant(self.permit_expires_at)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"{label}: {exc}") from exc
        return self


class RideOpening(BaseModel):
    """Local festival record of an opening decision, citing the evidence used."""

    opening_id: str = Field(min_length=1, description="Local opening record identifier.")
    ride_id: str = Field(min_length=1, description="Ride that was opened.")
    opened_at: str = Field(description="Timezone-aware ISO 8601 opening instant.")
    status: Literal["OPEN", "CLOSED", "VOID"] = Field(description="OPEN, CLOSED or VOID.")
    site_permit_id: str = Field(min_length=1, description="Site permit ID cited from the gate.")
    site_permit_version: int = Field(ge=1, description="Site permit version cited from the gate.")
    ride_status_id: str = Field(min_length=1, description="Imported ride-status snapshot cited from the gate.")
    permit_id: str = Field(min_length=1, description="Illinois operating-permit identity cited from that snapshot.")
    permit_version: int = Field(ge=1, description="Operating-permit version cited from that snapshot.")
    closed_at: Optional[str] = Field(default=None, description="Closure instant; null unless CLOSED.")
    closure_reason: Optional[
        Literal[
            "STATE_STATUS_BLOCK",
            "PERMIT_EXPIRED",
            "SITE_PERMIT_AUTHORITY_LOST",
            "OPERATING_WINDOW_CLOSED",
            "OPERATOR_DECISION",
        ]
    ] = Field(default=None, description="Closure reason; null unless CLOSED.")
    voided_at: Optional[str] = Field(default=None, description="Void instant; null unless VOID.")
    void_reason: Optional[
        Literal["MISTAKEN_RIDE", "MISTAKEN_TIME", "WRONG_EVIDENCE", "CREATED_IN_ERROR"]
    ] = Field(default=None, description="Void reason; null unless VOID.")

    @model_validator(mode="after")
    def _check_lifecycle(self) -> "RideOpening":
        label = f"ride opening {self.opening_id}"
        try:
            opened_at = _parse_instant(self.opened_at)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"{label}: {exc}") from exc
        if self.status == "OPEN":
            if self.closed_at is not None or self.closure_reason is not None:
                raise ValueError(f"{label}: an OPEN record must not carry closure values")
            if self.voided_at is not None or self.void_reason is not None:
                raise ValueError(f"{label}: an OPEN record must not carry void values")
        elif self.status == "CLOSED":
            if self.closed_at is None or self.closure_reason is None:
                raise ValueError(f"{label}: a CLOSED record requires closed_at and closure_reason")
            if self.voided_at is not None or self.void_reason is not None:
                raise ValueError(f"{label}: a CLOSED record must not carry void values")
            try:
                if _parse_instant(self.closed_at) < opened_at:
                    raise ValueError(f"{label}: closed_at must not precede opened_at")
            except (ValueError, TypeError) as exc:
                raise ValueError(f"{label}: closed_at {exc}") from exc
        else:
            if self.voided_at is None or self.void_reason is None:
                raise ValueError(f"{label}: a VOID record requires voided_at and void_reason")
            if self.closed_at is not None or self.closure_reason is not None:
                raise ValueError(f"{label}: a VOID record must not carry closure values")
            try:
                if _parse_instant(self.voided_at) < opened_at:
                    raise ValueError(f"{label}: voided_at must not precede opened_at")
            except (ValueError, TypeError) as exc:
                raise ValueError(f"{label}: voided_at {exc}") from exc
        return self


def _default_rides() -> Dict[str, Ride]:
    rows = [
        Ride(
            ride_id="RIDE-101",
            ride_name="Star Flyer",
            manufacturer="Starline Amusements",
            serial_number="SF-22-0142",
            midway_area=FIXED_MIDWAY_AREA,
        ),
        Ride(
            ride_id="RIDE-102",
            ride_name="Kiddie Carousel",
            manufacturer=None,
            serial_number="KC-19-0088",
            midway_area=FIXED_MIDWAY_AREA,
        ),
        Ride(
            ride_id="RIDE-103",
            ride_name="Drop Tower",
            manufacturer=None,
            serial_number="DT-21-0311",
            midway_area=FIXED_MIDWAY_AREA,
        ),
    ]
    return {row.ride_id: row for row in rows}


def _default_site_permits() -> Dict[str, SitePermit]:
    row = SitePermit(
        permit_key="SVP-2026-0014#v1",
        site_permit_id="SVP-2026-0014",
        version=1,
        event_id=FIXED_EVENT_ID,
        operator_id=FIXED_OPERATOR_ID,
        midway_area=FIXED_MIDWAY_AREA,
        ride_ids=["RIDE-101", "RIDE-102", "RIDE-103"],
        setup_start="2026-07-08T13:00:00Z",
        setup_end="2026-07-14T04:00:00Z",
        operating_start="2026-07-14T15:00:00Z",
        operating_end="2026-07-20T04:00:00Z",
        electrical_service="480V 3-phase 200A",
        status="ISSUED",
        issued_at="2026-07-06T14:00:00Z",
    )
    return {row.permit_key: row}


class SaukValleyRiverFestState(BaseModel):
    """Complete festival operations state."""

    festival: FestivalReference = Field(
        default_factory=FestivalReference, description="Static event, operator and midway reference."
    )
    rides: Dict[str, Ride] = Field(
        default_factory=_default_rides, description="Ride reference rows keyed by ride_id."
    )
    site_permits: Dict[str, SitePermit] = Field(
        default_factory=_default_site_permits,
        description="Every site-permit version, keyed by permit_key (site_permit_id plus version).",
    )
    ride_statuses: Dict[str, RideOperatingStatus] = Field(
        default_factory=dict,
        description="Imported IllinoisRideSafety snapshots keyed by ride_status_id.",
    )
    ride_openings: Dict[str, RideOpening] = Field(
        default_factory=dict, description="Local ride-opening records keyed by opening_id."
    )
    current_time: str = Field(
        default=OPENING_CURRENT_TIME,
        description="Festival clock as a timezone-aware ISO 8601 instant; runtime-owned.",
    )


AUTHORING_POLICY = {
    "seed": ["/festival", "/rides", "/site_permits", "/ride_statuses", "/ride_openings"],
    "advance": ["/ride_statuses"],
    "protected": [
        "/current_time",
        "/festival/event_id",
        "/festival/operator_id",
        "/festival/midway_area",
        "/festival/timezone",
        "/rides/*/ride_id",
        "/site_permits/*/permit_key",
        "/site_permits/*/site_permit_id",
        "/ride_statuses/*/ride_status_id",
        "/ride_openings/*/opening_id",
    ],
    "collections": {
        "/site_permits": {"key": "permit_key"},
        "/ride_statuses": {"key": "ride_status_id"},
        "/ride_openings": {"key": "opening_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored state; raises ValueError without mutating inputs."""
    rides = after.get("rides") or {}
    if not isinstance(rides, dict) or not rides:
        raise ValueError("/rides must be a non-empty object keyed by ride_id")
    festival = after.get("festival") or {}
    for field_name, expected in (
        ("event_id", FIXED_EVENT_ID),
        ("operator_id", FIXED_OPERATOR_ID),
        ("midway_area", FIXED_MIDWAY_AREA),
    ):
        actual = festival.get(field_name)
        if actual != expected:
            raise ValueError(f"/festival/{field_name} must remain {expected!r}; got {actual!r}")

    permit_rows = after.get("site_permits") or {}
    status_rows = after.get("ride_statuses") or {}
    opening_rows = after.get("ride_openings") or {}
    accepted_ride_ids = sorted(rides.keys())

    versions_by_id: Dict[str, List[int]] = {}
    for key, row in permit_rows.items():
        sid = row.get("site_permit_id")
        version = row.get("version")
        label = f"site permit {sid!r} version {version!r}"
        if key != row.get("permit_key"):
            raise ValueError(f"/site_permits/{key} must be stored under its permit_key {row.get('permit_key')!r}")
        if row.get("event_id") != FIXED_EVENT_ID:
            raise ValueError(f"{label}: event_id must be {FIXED_EVENT_ID!r}, got {row.get('event_id')!r}")
        if row.get("operator_id") != FIXED_OPERATOR_ID:
            raise ValueError(f"{label}: operator_id must be {FIXED_OPERATOR_ID!r}, got {row.get('operator_id')!r}")
        if row.get("midway_area") != FIXED_MIDWAY_AREA:
            raise ValueError(f"{label}: midway_area must be {FIXED_MIDWAY_AREA!r}, got {row.get('midway_area')!r}")
        if row.get("status") not in SITE_PERMIT_STATUS_VALUES:
            raise ValueError(f"{label}: status must be ISSUED or WITHDRAWN, got {row.get('status')!r}")
        if not isinstance(version, int) or version < 1:
            raise ValueError(f"{label}: version must be a positive integer, got {version!r}")
        ride_ids = row.get("ride_ids") or []
        if not ride_ids:
            raise ValueError(f"{label}: ride_ids must list at least one ride from {accepted_ride_ids}")
        for ride_id in ride_ids:
            if ride_id not in rides:
                raise ValueError(
                    f"{label}: ride_ids entry {ride_id!r} is not in /rides; accepted ride IDs are {accepted_ride_ids}"
                )
        if len(ride_ids) != len(dict.fromkeys(ride_ids)):
            raise ValueError(f"{label}: ride_ids repeats a ride; accepted ride IDs are {accepted_ride_ids}")
        try:
            setup_start = _parse_instant(row.get("setup_start"))
            setup_end = _parse_instant(row.get("setup_end"))
            operating_start = _parse_instant(row.get("operating_start"))
            operating_end = _parse_instant(row.get("operating_end"))
        except (ValueError, TypeError) as exc:
            raise ValueError(f"{label}: window instants {exc}") from exc
        if setup_start >= setup_end:
            raise ValueError(f"{label}: setup_start {row.get('setup_start')!r} must be before setup_end {row.get('setup_end')!r}")
        if operating_start >= operating_end:
            raise ValueError(
                f"{label}: operating_start {row.get('operating_start')!r} must be before operating_end {row.get('operating_end')!r}"
            )
        versions_by_id.setdefault(sid, []).append(version)

    active_ids: List[str] = []
    for sid, versions in versions_by_id.items():
        ordered = sorted(versions)
        if len(ordered) != len(dict.fromkeys(ordered)):
            raise ValueError(f"site permit {sid!r}: two rows share one version number; versions must be unique")
        highest = ordered[-1]
        for version in ordered[:-1]:
            match = [r for r in permit_rows.values() if r.get("site_permit_id") == sid and r.get("version") == version]
            if match and match[0].get("status") == "WITHDRAWN":
                raise ValueError(
                    f"site permit {sid!r}: version {version} is WITHDRAWN but version {highest} exists; "
                    f"a withdrawn site permit ID cannot receive a later version - use a new site_permit_id"
                )
        top = [r for r in permit_rows.values() if r.get("site_permit_id") == sid and r.get("version") == highest]
        if top and top[0].get("status") == "ISSUED":
            active_ids.append(sid)
    if len(active_ids) > 1:
        raise ValueError(
            f"only one site_permit_id may have an ISSUED highest version; found {sorted(active_ids)}"
        )

    ride_versions: Dict[str, Dict[int, str]] = {}
    permit_id_by_ride: Dict[str, str] = {}
    for key, row in status_rows.items():
        rid = row.get("ride_status_id")
        label = f"ride status {rid!r}"
        if key != rid:
            raise ValueError(f"/ride_statuses/{key} must be stored under its ride_status_id {rid!r}")
        if row.get("event_id") != FIXED_EVENT_ID:
            raise ValueError(f"{label}: event_id must be {FIXED_EVENT_ID!r}, got {row.get('event_id')!r}")
        if row.get("operator_id") != FIXED_OPERATOR_ID:
            raise ValueError(f"{label}: operator_id must be {FIXED_OPERATOR_ID!r}, got {row.get('operator_id')!r}")
        ride = rides.get(row.get("ride_id"))
        if ride is None:
            raise ValueError(
                f"{label}: ride_id {row.get('ride_id')!r} is not in /rides; accepted ride IDs are {accepted_ride_ids}"
            )
        if row.get("ride_name") != ride.get("ride_name"):
            raise ValueError(
                f"{label}: ride_name {row.get('ride_name')!r} must match the ride reference name {ride.get('ride_name')!r}"
            )
        version = row.get("permit_version")
        if not isinstance(version, int) or version < 1:
            raise ValueError(f"{label}: permit_version must be a positive integer, got {version!r}")
        outcome = row.get("status")
        if outcome not in RIDE_STATUS_VALUES:
            raise ValueError(f"{label}: status must be PASS, FAIL or VOID, got {outcome!r}")
        expires = row.get("permit_expires_at")
        if outcome == "PASS" and expires is None:
            raise ValueError(f"{label}: permit_expires_at is required for PASS")
        if outcome != "PASS" and expires is not None:
            raise ValueError(f"{label}: permit_expires_at must be null for {outcome}, got {expires!r}")
        try:
            _parse_instant(row.get("as_of"))
            if expires is not None:
                _parse_instant(expires)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"{label}: instant {exc}") from exc
        seen = ride_versions.setdefault(row.get("ride_id"), {})
        if version in seen:
            raise ValueError(
                f"{label}: permit_version {version} for ride {row.get('ride_id')} is already stored as "
                f"{seen[version]!r}; one record per permit version - use a higher version or a VOID"
            )
        seen[version] = rid
        previous = permit_id_by_ride.setdefault(row.get("ride_id"), row.get("permit_id"))
        if previous != row.get("permit_id"):
            raise ValueError(
                f"{label}: permit_id {row.get('permit_id')!r} does not match {previous!r} already used for "
                f"ride {row.get('ride_id')}; permit_id is stable across versions"
            )

    open_by_ride: List[str] = []
    for key, row in opening_rows.items():
        oid = row.get("opening_id")
        label = f"ride opening {oid!r}"
        if key != oid:
            raise ValueError(f"/ride_openings/{key} must be stored under its opening_id {oid!r}")
        ride_id = row.get("ride_id")
        if ride_id not in rides:
            raise ValueError(f"{label}: ride_id {ride_id!r} is not in /rides; accepted ride IDs are {accepted_ride_ids}")
        if row.get("status") not in OPENING_STATUS_VALUES:
            raise ValueError(f"{label}: status must be OPEN, CLOSED or VOID, got {row.get('status')!r}")
        cited_permit = None
        for candidate in permit_rows.values():
            if (
                candidate.get("site_permit_id") == row.get("site_permit_id")
                and candidate.get("version") == row.get("site_permit_version")
            ):
                cited_permit = candidate
                break
        if cited_permit is None:
            raise ValueError(
                f"{label}: cites site permit {row.get('site_permit_id')!r} version "
                f"{row.get('site_permit_version')!r} which does not exist in /site_permits"
            )
        cited_status = status_rows.get(row.get("ride_status_id"))
        if cited_status is None:
            raise ValueError(
                f"{label}: cites ride status {row.get('ride_status_id')!r} which has not been imported"
            )
        if cited_status.get("ride_id") != ride_id:
            raise ValueError(
                f"{label}: cites ride status {row.get('ride_status_id')!r} for ride {cited_status.get('ride_id')!r}, "
                f"not {ride_id!r}"
            )
        if (
            cited_status.get("permit_id") != row.get("permit_id")
            or cited_status.get("permit_version") != row.get("permit_version")
        ):
            raise ValueError(
                f"{label}: cited permit {row.get('permit_id')!r} version {row.get('permit_version')!r} does not match "
                f"ride status {row.get('ride_status_id')!r} ({cited_status.get('permit_id')!r} version "
                f"{cited_status.get('permit_version')!r})"
            )
        try:
            opened_at = _parse_instant(row.get("opened_at"))
            permit_issued = _parse_instant(cited_permit.get("issued_at"))
            status_as_of = _parse_instant(cited_status.get("as_of"))
        except (ValueError, TypeError) as exc:
            raise ValueError(f"{label}: instant {exc}") from exc
        if opened_at < permit_issued:
            raise ValueError(
                f"{label}: opened_at {row.get('opened_at')!r} precedes the cited site permit issued_at "
                f"{cited_permit.get('issued_at')!r}; use an opening instant at or after issuance"
            )
        if opened_at < status_as_of:
            raise ValueError(
                f"{label}: opened_at {row.get('opened_at')!r} precedes the cited ride status as_of "
                f"{cited_status.get('as_of')!r}; use an opening instant at or after the state decision"
            )
        if row.get("status") == "OPEN":
            open_by_ride.append(ride_id)
    if len(open_by_ride) != len(dict.fromkeys(open_by_ride)):
        raise ValueError(f"a ride may have at most one OPEN ride opening; OPEN records found for {sorted(open_by_ride)}")

    if mode == "advance":
        for collection in ("site_permits", "ride_openings", "ride_statuses"):
            prior = before.get(collection) or {}
            current = after.get(collection) or {}
            for key, row in prior.items():
                if current.get(key) != row:
                    raise ValueError(
                        f"/{collection}/{key} is committed history and cannot be rewritten; imported ride "
                        f"statuses are stored verbatim, so send a higher permit_version or a VOID instead"
                    )


# --------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------
class SaukValleyRiverFest:
    """Festival operations console for the 2026 Sauk Valley RiverFest."""

    def __init__(self, config: dict) -> None:
        self.config = SaukValleyRiverFestState(**config)

    # ---------------------------------------------------------------- internals
    def _now_text(self) -> str:
        return _fmt(_parse_instant(self.config.current_time))

    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _permit_groups(self) -> Dict[str, List[SitePermit]]:
        groups: Dict[str, List[SitePermit]] = {}
        for row in self.config.site_permits.values():
            groups.setdefault(row.site_permit_id, []).append(row)
        for sid in groups:
            groups[sid].sort(key=lambda r: (r.version, r.permit_key))
        return groups

    def _active_permit(self) -> Optional[SitePermit]:
        active: Optional[SitePermit] = None
        for sid in sorted(self._permit_groups()):
            rows = self._permit_groups()[sid]
            top = rows[-1]
            if top.status != "ISSUED":
                continue
            if active is None:
                active = top
                continue
            candidate_key = (_parse_instant(top.issued_at), top.version, top.site_permit_id)
            active_key = (_parse_instant(active.issued_at), active.version, active.site_permit_id)
            if candidate_key > active_key:
                active = top
        return active

    def _latest_permit(self) -> Optional[SitePermit]:
        rows = list(self.config.site_permits.values())
        if not rows:
            return None
        rows.sort(key=lambda r: (_parse_instant(r.issued_at), r.version, r.site_permit_id))
        return rows[-1]

    def _current_ride_status(self, ride_id: str) -> Optional[RideOperatingStatus]:
        current: Optional[RideOperatingStatus] = None
        for row in self.config.ride_statuses.values():
            if row.ride_id != ride_id:
                continue
            if current is None:
                current = row
                continue
            if row.permit_version > current.permit_version:
                current = row
            elif row.permit_version == current.permit_version and row.ride_status_id > current.ride_status_id:
                current = row
        return current

    def _wire_site_permit(self, row: SitePermit) -> dict:
        return {
            "site_permit_id": row.site_permit_id,
            "version": row.version,
            "event_id": row.event_id,
            "operator_id": row.operator_id,
            "midway_area": row.midway_area,
            "ride_ids": list(row.ride_ids),
            "setup_start": row.setup_start,
            "setup_end": row.setup_end,
            "operating_start": row.operating_start,
            "operating_end": row.operating_end,
            "electrical_service": row.electrical_service,
            "status": row.status,
            "issued_at": row.issued_at,
        }

    def _wire_ride_status(self, row: RideOperatingStatus) -> dict:
        return {
            "ride_status_id": row.ride_status_id,
            "event_id": row.event_id,
            "operator_id": row.operator_id,
            "ride_id": row.ride_id,
            "ride_name": row.ride_name,
            "permit_id": row.permit_id,
            "permit_version": row.permit_version,
            "status": row.status,
            "permit_expires_at": row.permit_expires_at,
            "as_of": row.as_of,
        }

    def _wire_opening(self, row: RideOpening) -> dict:
        return {
            "opening_id": row.opening_id,
            "ride_id": row.ride_id,
            "opened_at": row.opened_at,
            "status": row.status,
            "site_permit_id": row.site_permit_id,
            "site_permit_version": row.site_permit_version,
            "ride_status_id": row.ride_status_id,
            "permit_id": row.permit_id,
            "permit_version": row.permit_version,
            "closed_at": row.closed_at,
            "closure_reason": row.closure_reason,
            "voided_at": row.voided_at,
            "void_reason": row.void_reason,
        }

    def _ride_out(self, row: Ride) -> dict:
        return {
            "ride_id": row.ride_id,
            "ride_name": row.ride_name,
            "manufacturer": row.manufacturer,
            "serial_number": row.serial_number,
            "midway_area": row.midway_area,
        }

    def _evaluate_ride(self, ride_id: str, at_dt: datetime, permit: Optional[SitePermit]) -> dict:
        ride = self.config.rides[ride_id]
        reasons: List[str] = []
        covered = False
        in_setup = False
        in_operating = False
        if permit is None:
            reasons.append("SITE_PERMIT_MISSING")
        else:
            covered = ride_id in permit.ride_ids
            in_setup = _parse_instant(permit.setup_start) <= at_dt < _parse_instant(permit.setup_end)
            in_operating = (
                _parse_instant(permit.operating_start) <= at_dt < _parse_instant(permit.operating_end)
            )
            if permit.status != "ISSUED":
                reasons.append("SITE_PERMIT_WITHDRAWN")
            if not covered:
                reasons.append("RIDE_NOT_COVERED")
            if _parse_instant(permit.issued_at) > at_dt:
                reasons.append("SITE_PERMIT_NOT_YET_ISSUED")
            if not in_operating:
                reasons.append("OPERATING_WINDOW_CLOSED")
        status = self._current_ride_status(ride_id)
        if status is None:
            reasons.append("NO_CURRENT_RIDE_STATUS")
        else:
            if _parse_instant(status.as_of) > at_dt:
                reasons.append("RIDE_STATUS_NOT_YET_EFFECTIVE")
            if status.status != "PASS":
                reasons.append("RIDE_STATUS_NOT_PASS")
            elif status.permit_expires_at is None or at_dt >= _parse_instant(status.permit_expires_at):
                reasons.append("PERMIT_EXPIRED")
        return {
            "ride_id": ride_id,
            "ride_name": ride.ride_name,
            "covered_by_site_permit": covered,
            "in_setup_window": in_setup,
            "in_operating_window": in_operating,
            "current_ride_status": self._wire_ride_status(status) if status is not None else None,
            "opening_authorized": not reasons,
            "blocking_reasons": reasons,
        }

    def _gate_response(self, at_dt: datetime, ride_ids: List[str], permit: Optional[SitePermit]) -> dict:
        permit_block = None
        if permit is not None:
            permit_block = {
                "site_permit_id": permit.site_permit_id,
                "version": permit.version,
                "status": permit.status,
                "issued_at": permit.issued_at,
                "operating_start": permit.operating_start,
                "operating_end": permit.operating_end,
                "ride_ids": list(permit.ride_ids),
            }
        return {
            "evaluated_at": _fmt(at_dt),
            "site_permit": permit_block,
            "rides": [self._evaluate_ride(ride_id, at_dt, permit) for ride_id in ride_ids],
        }

    def _commit(self, candidate: dict, mode: str, field: Optional[str] = None) -> Optional[dict]:
        before = self.config.model_dump()
        try:
            validate_authoring(before, candidate, mode)
            new_state = SaukValleyRiverFestState(**candidate)
        except (ValueError, ValidationError) as exc:
            return _error("VALIDATION_FAILED", _short(str(exc)), field)
        self.config = new_state
        return None

    def _next_opening_id(self) -> str:
        year = str(self.config.festival.event_start_date)[:4] or "2026"
        prefix = f"OPEN-{year}-"
        highest = 0
        for key in self.config.ride_openings:
            if key.startswith(prefix):
                suffix = key[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        candidate_number = highest + 1
        while f"{prefix}{candidate_number:04d}" in self.config.ride_openings:
            candidate_number += 1
        return f"{prefix}{candidate_number:04d}"

    # ---------------------------------------------------------------- tools
    @tool
    def get_festival_context(self) -> dict:
        """Return the fixed event, operator, midway, time zone, status vocabularies and ride reference rows.

        Read-only reference discovery used before issuing a site permit or interpreting gate results.

        Returns:
            An object with event, operator, midway, state_program, site_permit_statuses, ride_status_outcomes
            and rides (three rows with ride_id, ride_name, manufacturer, serial_number, midway_area).
        """
        festival = self.config.festival
        return {
            "event": {
                "event_id": festival.event_id,
                "event_name": festival.event_name,
                "venue": festival.venue,
                "timezone": festival.timezone,
                "event_start_date": festival.event_start_date,
                "event_end_date": festival.event_end_date,
                "setup_start_date": festival.setup_start_date,
                "setup_end_date": festival.setup_end_date,
            },
            "operator": {
                "operator_id": festival.operator_id,
                "operator_name": festival.operator_name,
            },
            "midway": {
                "midway_area": festival.midway_area,
                "midway_name": festival.midway_name,
            },
            "state_program": festival.state_program,
            "site_permit_statuses": list(festival.site_permit_statuses),
            "ride_status_outcomes": list(festival.ride_status_outcomes),
            "rides": [
                self._ride_out(row)
                for row in sorted(self.config.rides.values(), key=lambda r: r.ride_id)
            ],
        }

    @tool
    def list_site_permits(
        self,
        site_permit_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["ISSUED", "WITHDRAWN"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List site-permit versions, including superseded audit versions, with a current-version marker.

        Filters are ANDed; results are ordered by site_permit_id then version ascending. Read-only.

        Args:
            site_permit_id: Optional exact site-permit business ID filter.
            version: Optional positive version filter.
            status: Optional status filter, ISSUED or WITHDRAWN.
            current_only: When true, return only the highest version of each site_permit_id.

        Returns:
            An object with site_permits: every matching version carrying all wire fields plus is_current,
            true for the highest version of its site_permit_id. Filter errors return an error envelope.
        """
        if site_permit_id is not None and (
            not isinstance(site_permit_id, str) or site_permit_id.strip() == ""
        ):
            return _error("INVALID_FILTER", "site_permit_id must be a non-empty string.", "site_permit_id")
        if version is not None:
            if not isinstance(version, int) or isinstance(version, bool) or version < 1:
                return _error("INVALID_FILTER", "version must be a positive integer.", "version")
        if status is not None and status not in SITE_PERMIT_STATUS_VALUES:
            return _error("INVALID_FILTER", "status must be ISSUED or WITHDRAWN.", "status")
        if current_only is None:
            current_only = False
        if not isinstance(current_only, bool):
            return _error("INVALID_FILTER", "current_only must be a boolean.", "current_only")

        groups = self._permit_groups()
        current_versions = {sid: rows[-1].version for sid, rows in groups.items()}
        rows = sorted(
            self.config.site_permits.values(), key=lambda r: (r.site_permit_id, r.version, r.permit_key)
        )
        results: List[dict] = []
        for row in rows:
            if site_permit_id is not None and row.site_permit_id != site_permit_id:
                continue
            if version is not None and row.version != version:
                continue
            if status is not None and row.status != status:
                continue
            is_current = current_versions.get(row.site_permit_id) == row.version
            if current_only and not is_current:
                continue
            payload = self._wire_site_permit(row)
            payload["is_current"] = is_current
            results.append(payload)
        return {"site_permits": results}

    @tool
    def export_midway_site_permit(
        self,
        action: Literal["ISSUE", "WITHDRAW"],
        site_permit_id: str,
        ride_ids: Optional[List[str]] = None,
        setup_start: Optional[Instant] = None,
        setup_end: Optional[Instant] = None,
        operating_start: Optional[Instant] = None,
        operating_end: Optional[Instant] = None,
        electrical_service: Optional[str] = None,
    ) -> dict:
        """Issue a new or corrected midway site permit, or withdraw the active one, for Starline Rides.

        ISSUE appends version 1 for a new site_permit_id (only while no ISSUED site permit is active) or the
        next ISSUED version of the active ID, revalidating every business field. WITHDRAW copies the active
        permit's values and appends the terminal WITHDRAWN version. issued_at is the festival clock. A site
        permit authorizes site access and electrical service only and never opens a ride.

        Args:
            action: ISSUE or WITHDRAW.
            site_permit_id: Site-permit business ID; for WITHDRAW it must be the active ISSUED ID.
            ride_ids: ISSUE only; non-empty array of distinct ride IDs from RIDE-101, RIDE-102, RIDE-103.
            setup_start: ISSUE only; timezone-aware ISO 8601 setup-window start.
            setup_end: ISSUE only; timezone-aware ISO 8601 setup-window end, after setup_start.
            operating_start: ISSUE only; timezone-aware ISO 8601 operating-window start.
            operating_end: ISSUE only; timezone-aware ISO 8601 operating-window end, after operating_start.
            electrical_service: ISSUE only; non-empty descriptive string such as "480V 3-phase 200A".

        Returns:
            The stored version with all thirteen wire fields (site_permit_id, version, event_id, operator_id,
            midway_area, ride_ids, the four window instants, electrical_service, status, issued_at), or an
            error envelope with no write.
        """
        if action not in ("ISSUE", "WITHDRAW"):
            return _error("INVALID_ACTION", "action must be ISSUE or WITHDRAW.", "action")
        if not isinstance(site_permit_id, str) or site_permit_id.strip() == "":
            return _error(
                "INVALID_SITE_PERMIT_ID", "site_permit_id must be a non-empty string.", "site_permit_id"
            )

        groups = self._permit_groups()
        rows = groups.get(site_permit_id, [])
        active = self._active_permit()
        festival = self.config.festival

        if action == "WITHDRAW":
            if not rows:
                return _error(
                    "SITE_PERMIT_NOT_FOUND",
                    f"No site permit {site_permit_id} exists; WITHDRAW requires the active ISSUED site permit ID.",
                    "site_permit_id",
                )
            top = rows[-1]
            if top.status == "WITHDRAWN":
                return _error(
                    "SITE_PERMIT_TERMINAL",
                    f"Site permit {site_permit_id} version {top.version} is already WITHDRAWN; a withdrawn site "
                    f"permit ID cannot receive another version - issue a new site_permit_id instead.",
                    "site_permit_id",
                )
            if active is None or active.site_permit_id != site_permit_id or active.version != top.version:
                return _error(
                    "SITE_PERMIT_NOT_ACTIVE",
                    f"Site permit {site_permit_id} version {top.version} is not the active ISSUED site permit.",
                    "site_permit_id",
                )
            next_version = top.version + 1
            record = top.model_copy(
                update={
                    "permit_key": f"{site_permit_id}#v{next_version}",
                    "version": next_version,
                    "status": "WITHDRAWN",
                    "issued_at": self._now_text(),
                }
            )
            candidate = self.config.model_dump()
            candidate["site_permits"][record.permit_key] = record.model_dump()
            failure = self._commit(candidate, "tool", "site_permit_id")
            if failure is not None:
                return failure
            return self._wire_site_permit(record)

        # action == ISSUE
        if not isinstance(ride_ids, list) or not ride_ids:
            return _error(
                "INVALID_RIDE_IDS",
                "ride_ids must be a non-empty array of distinct ride IDs from RIDE-101, RIDE-102, RIDE-103.",
                "ride_ids",
            )
        accepted = sorted(self.config.rides.keys())
        seen: List[str] = []
        for ride_id in ride_ids:
            if not isinstance(ride_id, str):
                return _error("INVALID_RIDE_IDS", "Every ride_ids entry must be a string ride ID.", "ride_ids")
            if ride_id not in self.config.rides:
                return _error(
                    "UNKNOWN_RIDE",
                    f"Ride {ride_id} is not in the festival ride reference; accepted ride IDs are {accepted}.",
                    "ride_ids",
                )
            if ride_id in seen:
                return _error("DUPLICATE_RIDE", f"Ride {ride_id} appears more than once in ride_ids.", "ride_ids")
            seen.append(ride_id)

        parsed: Dict[str, datetime] = {}
        for field_name, raw in (
            ("setup_start", setup_start),
            ("setup_end", setup_end),
            ("operating_start", operating_start),
            ("operating_end", operating_end),
        ):
            if raw is None:
                return _error("MISSING_FIELD", f"{field_name} is required for action ISSUE.", field_name)
            try:
                parsed[field_name] = _parse_instant(raw)
            except (ValueError, TypeError):
                return _error(
                    "INVALID_INSTANT",
                    f"{field_name} must be a timezone-aware ISO 8601 instant.",
                    field_name,
                )
        if parsed["setup_start"] >= parsed["setup_end"]:
            return _error(
                "INVALID_WINDOW", "setup_start must be before setup_end.", "setup_start"
            )
        if parsed["operating_start"] >= parsed["operating_end"]:
            return _error(
                "INVALID_WINDOW", "operating_start must be before operating_end.", "operating_start"
            )
        if not isinstance(electrical_service, str) or electrical_service.strip() == "":
            return _error(
                "INVALID_ELECTRICAL_SERVICE",
                "electrical_service must be a non-empty descriptive string such as '480V 3-phase 200A'.",
                "electrical_service",
            )

        if rows:
            top = rows[-1]
            if top.status == "WITHDRAWN":
                return _error(
                    "SITE_PERMIT_TERMINAL",
                    f"Site permit {site_permit_id} version {top.version} is WITHDRAWN; a withdrawn site permit ID "
                    f"cannot receive another version - issue a new site_permit_id instead.",
                    "site_permit_id",
                )
            if active is None or active.site_permit_id != site_permit_id or active.version != top.version:
                return _error(
                    "SITE_PERMIT_NOT_ACTIVE",
                    f"Site permit {site_permit_id} version {top.version} is not the active ISSUED site permit; "
                    f"a correction must version the active permit ID.",
                    "site_permit_id",
                )
            next_version = top.version + 1
        else:
            if active is not None:
                return _error(
                    "ACTIVE_SITE_PERMIT_EXISTS",
                    f"Site permit {active.site_permit_id} version {active.version} is the active ISSUED site permit; "
                    f"withdraw it before issuing a new site permit ID.",
                    "site_permit_id",
                )
            next_version = 1

        record = SitePermit(
            permit_key=f"{site_permit_id}#v{next_version}",
            site_permit_id=site_permit_id,
            version=next_version,
            event_id=festival.event_id,
            operator_id=festival.operator_id,
            midway_area=festival.midway_area,
            ride_ids=list(seen),
            setup_start=_fmt(parsed["setup_start"]),
            setup_end=_fmt(parsed["setup_end"]),
            operating_start=_fmt(parsed["operating_start"]),
            operating_end=_fmt(parsed["operating_end"]),
            electrical_service=electrical_service,
            status="ISSUED",
            issued_at=self._now_text(),
        )
        candidate = self.config.model_dump()
        candidate["site_permits"][record.permit_key] = record.model_dump()
        failure = self._commit(candidate, "tool", "site_permit_id")
        if failure is not None:
            return failure
        return self._wire_site_permit(record)

    @tool
    def import_ride_operating_status(
        self,
        ride_status_id: str,
        event_id: str,
        operator_id: str,
        ride_id: str,
        ride_name: str,
        permit_id: str,
        permit_version: int,
        status: Literal["PASS", "FAIL", "VOID"],
        permit_expires_at: Optional[Instant],
        as_of: Instant,
    ) -> dict:
        """Receive and store IllinoisRideSafety's ride-status snapshot verbatim for the named ride.

        The snapshot is stored unchanged; the highest received permit_version for a ride becomes its current
        decision and lower versions stay as audit. PASS must carry permit_expires_at and authorizes only the
        named ride until then; FAIL and VOID must carry null. as_of must not be later than the festival clock.

        Args:
            ride_status_id: State snapshot identifier from IllinoisRideSafety.
            event_id: Must be FEST-SV-2026.
            operator_id: Must be OP-STAR-014.
            ride_id: RIDE-101, RIDE-102 or RIDE-103.
            ride_name: Must match the festival ride reference for ride_id.
            permit_id: Stable Illinois operating-permit identity for the ride.
            permit_version: Positive permit version; the highest received version is current.
            status: PASS, FAIL or VOID.
            permit_expires_at: Timezone-aware ISO 8601 expiry for PASS; null for FAIL or VOID.
            as_of: Timezone-aware ISO 8601 state decision instant.

        Returns:
            The stored snapshot with its ten wire fields, or an error envelope (DUPLICATE_IMPORT,
            CONFLICTING_VERSION, PERMIT_ID_MISMATCH and validation refusals) with no write.
        """
        for field_name, value in (
            ("ride_status_id", ride_status_id),
            ("event_id", event_id),
            ("operator_id", operator_id),
            ("ride_id", ride_id),
            ("ride_name", ride_name),
            ("permit_id", permit_id),
        ):
            if not isinstance(value, str) or value.strip() == "":
                return _error("INVALID_FIELD", f"{field_name} must be a non-empty string.", field_name)

        festival = self.config.festival
        if event_id != festival.event_id:
            return _error(
                "EVENT_SCOPE_MISMATCH", f"event_id must be {festival.event_id}.", "event_id"
            )
        if operator_id != festival.operator_id:
            return _error(
                "OPERATOR_SCOPE_MISMATCH", f"operator_id must be {festival.operator_id}.", "operator_id"
            )
        ride = self.config.rides.get(ride_id)
        if ride is None:
            return _error(
                "UNKNOWN_RIDE",
                f"Ride {ride_id} is not in the festival ride reference; accepted ride IDs are "
                f"{sorted(self.config.rides.keys())}.",
                "ride_id",
            )
        if ride_name != ride.ride_name:
            return _error(
                "RIDE_NAME_MISMATCH",
                f"ride_name {ride_name} does not match the ride reference name {ride.ride_name} for {ride_id}.",
                "ride_name",
            )
        if not isinstance(permit_version, int) or isinstance(permit_version, bool) or permit_version < 1:
            return _error(
                "INVALID_PERMIT_VERSION", "permit_version must be a positive integer.", "permit_version"
            )
        if status not in RIDE_STATUS_VALUES:
            return _error("INVALID_STATUS", "status must be PASS, FAIL or VOID.", "status")
        try:
            as_of_dt = _parse_instant(as_of)
        except (ValueError, TypeError):
            return _error("INVALID_INSTANT", "as_of must be a timezone-aware ISO 8601 instant.", "as_of")
        if as_of_dt > self._now_dt():
            return _error(
                "AS_OF_IN_FUTURE",
                f"as_of {as_of} is later than the festival clock {self._now_text()}; a decision cannot predate "
                f"its own issuance.",
                "as_of",
            )
        if status == "PASS":
            if permit_expires_at is None:
                return _error(
                    "MISSING_FIELD", "permit_expires_at is required when status is PASS.", "permit_expires_at"
                )
            try:
                expires_text = _fmt(_parse_instant(permit_expires_at))
            except (ValueError, TypeError):
                return _error(
                    "INVALID_INSTANT",
                    "permit_expires_at must be a timezone-aware ISO 8601 instant.",
                    "permit_expires_at",
                )
        else:
            if permit_expires_at is not None:
                return _error(
                    "INVALID_EXPIRY",
                    f"permit_expires_at must be null when status is {status}.",
                    "permit_expires_at",
                )
            expires_text = None

        record = {
            "ride_status_id": ride_status_id,
            "event_id": event_id,
            "operator_id": operator_id,
            "ride_id": ride_id,
            "ride_name": ride_name,
            "permit_id": permit_id,
            "permit_version": permit_version,
            "status": status,
            "permit_expires_at": expires_text,
            "as_of": _fmt(as_of_dt),
        }
        existing_rows = list(self.config.ride_statuses.values())
        for existing in existing_rows:
            if self._wire_ride_status(existing) == record:
                return _error(
                    "DUPLICATE_IMPORT",
                    f"Ride status {ride_status_id} has already been imported with identical wire values.",
                    "ride_status_id",
                )
        for existing in existing_rows:
            same_version = (
                existing.ride_id == ride_id
                and existing.permit_id == permit_id
                and existing.permit_version == permit_version
            )
            if same_version:
                return _error(
                    "CONFLICTING_VERSION",
                    f"Ride {ride_id} permit {permit_id} version {permit_version} is already stored as "
                    f"{existing.ride_status_id}; a different record with the same version is refused - send a "
                    f"higher permit_version or a VOID.",
                    "permit_version",
                )
            if existing.ride_status_id == ride_status_id:
                return _error(
                    "CONFLICTING_VERSION",
                    f"ride_status_id {ride_status_id} is already stored with different values; import the "
                    f"corrected decision under a new ride_status_id.",
                    "ride_status_id",
                )
        for existing in existing_rows:
            if existing.ride_id == ride_id and existing.permit_id != permit_id:
                return _error(
                    "PERMIT_ID_MISMATCH",
                    f"Ride {ride_id} already carries permit_id {existing.permit_id}; permit_id is stable across "
                    f"versions for a ride.",
                    "permit_id",
                )

        candidate = self.config.model_dump()
        candidate["ride_statuses"][ride_status_id] = dict(record)
        failure = self._commit(candidate, "advance", "ride_status_id")
        if failure is not None:
            return failure
        stored = self.config.ride_statuses[ride_status_id]
        return self._wire_ride_status(stored)

    @tool
    def list_ride_operating_statuses(
        self,
        ride_id: Optional[str] = None,
        permit_id: Optional[str] = None,
        permit_version: Optional[int] = None,
        status: Optional[Literal["PASS", "FAIL", "VOID"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List imported ride-status snapshots, including audit versions, with a current-decision marker.

        Filters are ANDed; results are ordered by ride_id then permit_version ascending. Read-only.

        Args:
            ride_id: Optional exact ride ID filter.
            permit_id: Optional exact Illinois operating-permit ID filter.
            permit_version: Optional positive permit-version filter.
            status: Optional status filter, PASS, FAIL or VOID.
            current_only: When true, return only the highest permit_version for each ride.

        Returns:
            An object with ride_statuses: every matching snapshot carrying all ten received wire fields plus
            is_current, true for the highest permit_version of its ride.
        """
        for field_name, value in (("ride_id", ride_id), ("permit_id", permit_id)):
            if value is not None and (not isinstance(value, str) or value.strip() == ""):
                return _error("INVALID_FILTER", f"{field_name} must be a non-empty string.", field_name)
        if permit_version is not None:
            if (
                not isinstance(permit_version, int)
                or isinstance(permit_version, bool)
                or permit_version < 1
            ):
                return _error(
                    "INVALID_FILTER", "permit_version must be a positive integer.", "permit_version"
                )
        if status is not None and status not in RIDE_STATUS_VALUES:
            return _error("INVALID_FILTER", "status must be PASS, FAIL or VOID.", "status")
        if current_only is None:
            current_only = False
        if not isinstance(current_only, bool):
            return _error("INVALID_FILTER", "current_only must be a boolean.", "current_only")

        current_by_ride: Dict[str, int] = {}
        for row in self.config.ride_statuses.values():
            best = current_by_ride.get(row.ride_id)
            if best is None or row.permit_version > best:
                current_by_ride[row.ride_id] = row.permit_version
        rows = sorted(
            self.config.ride_statuses.values(),
            key=lambda r: (r.ride_id, r.permit_version, r.ride_status_id),
        )
        results: List[dict] = []
        for row in rows:
            if ride_id is not None and row.ride_id != ride_id:
                continue
            if permit_id is not None and row.permit_id != permit_id:
                continue
            if permit_version is not None and row.permit_version != permit_version:
                continue
            if status is not None and row.status != status:
                continue
            is_current = current_by_ride.get(row.ride_id) == row.permit_version
            if current_only and not is_current:
                continue
            payload = self._wire_ride_status(row)
            payload["is_current"] = is_current
            results.append(payload)
        return {"ride_statuses": results}

    @tool
    def get_ride_opening_gate(self, at: Instant, ride_id: Optional[str] = None) -> dict:
        """Evaluate each ride's opening authorization at an instant without writing state.

        The gate is per ride: it requires the active ISSUED site permit to cover the ride and to have been
        issued no later than `at`, `at` inside [operating_start, operating_end), and the ride's current
        received status to be PASS with as_of at or before `at` and `at` before permit_expires_at.

        Args:
            at: Timezone-aware ISO 8601 instant at which to evaluate the gate.
            ride_id: Optional exact ride ID; omit to evaluate all three rides.

        Returns:
            An object with evaluated_at, site_permit (site_permit_id, version, status, issued_at,
            operating_start, operating_end, ride_ids, or null when none exists), and rides: one row per ride
            with covered_by_site_permit, in_setup_window, in_operating_window, current_ride_status,
            opening_authorized and blocking_reasons (empty when authorized).
        """
        try:
            at_dt = _parse_instant(at)
        except (ValueError, TypeError):
            return _error("INVALID_INSTANT", "at must be a timezone-aware ISO 8601 instant.", "at")
        if ride_id is not None:
            if not isinstance(ride_id, str) or ride_id not in self.config.rides:
                return _error(
                    "UNKNOWN_RIDE",
                    f"Ride {ride_id!r} is not in the festival ride reference; accepted ride IDs are "
                    f"{sorted(self.config.rides.keys())}.",
                    "ride_id",
                )
            wanted = [ride_id]
        else:
            wanted = sorted(self.config.rides.keys())
        permit = self._active_permit()
        if permit is None:
            permit = self._latest_permit()
        return self._gate_response(at_dt, wanted, permit)

    @tool
    def record_ride_opening(self, ride_id: str, opened_at: Instant) -> dict:
        """Record a local ride opening after recomputing the gate at opened_at.

        The gate is recomputed from state, never from caller assertions, and the record cites the exact
        site-permit version and ride-status snapshot used. Refused when the gate is blocked or the ride
        already has an OPEN record.

        Args:
            ride_id: Ride to open; RIDE-101, RIDE-102 or RIDE-103.
            opened_at: Timezone-aware ISO 8601 opening instant; must not be later than the festival clock and
                must pass the gate at that instant.

        Returns:
            The created record with opening_id, ride_id, opened_at, status OPEN, site_permit_id,
            site_permit_version, ride_status_id, permit_id, permit_version and null closure/void fields, or an
            error envelope with no write.
        """
        if not isinstance(ride_id, str) or ride_id not in self.config.rides:
            return _error(
                "UNKNOWN_RIDE",
                f"Ride {ride_id!r} is not in the festival ride reference; accepted ride IDs are "
                f"{sorted(self.config.rides.keys())}.",
                "ride_id",
            )
        try:
            opened_dt = _parse_instant(opened_at)
        except (ValueError, TypeError):
            return _error(
                "INVALID_INSTANT", "opened_at must be a timezone-aware ISO 8601 instant.", "opened_at"
            )
        if opened_dt > self._now_dt():
            return _error(
                "FUTURE_OPENED_AT",
                f"opened_at {opened_at} is later than the festival clock {self._now_text()}; a ride cannot be "
                f"recorded as opened in the future.",
                "opened_at",
            )
        permit = self._active_permit()
        evaluation = self._evaluate_ride(ride_id, opened_dt, permit)
        if evaluation["blocking_reasons"]:
            return _error(
                "GATE_BLOCKED",
                f"{ride_id} is not authorized to open at {_fmt(opened_dt)}: "
                f"{', '.join(evaluation['blocking_reasons'])}.",
                "ride_id",
            )
        for existing in self.config.ride_openings.values():
            if existing.ride_id == ride_id and existing.status == "OPEN":
                return _error(
                    "OPENING_ALREADY_OPEN",
                    f"Ride {ride_id} already has open record {existing.opening_id}; close or void it before "
                    f"recording another opening.",
                    "ride_id",
                )
        if permit is None:
            return _error(
                "GATE_BLOCKED", f"{ride_id} has no active site permit authorization.", "ride_id"
            )
        ride_status = self._current_ride_status(ride_id)
        if ride_status is None:
            return _error(
                "GATE_BLOCKED", f"{ride_id} has no current ride operating status.", "ride_id"
            )
        opening_id = self._next_opening_id()
        record = RideOpening(
            opening_id=opening_id,
            ride_id=ride_id,
            opened_at=_fmt(opened_dt),
            status="OPEN",
            site_permit_id=permit.site_permit_id,
            site_permit_version=permit.version,
            ride_status_id=ride_status.ride_status_id,
            permit_id=ride_status.permit_id,
            permit_version=ride_status.permit_version,
            closed_at=None,
            closure_reason=None,
            voided_at=None,
            void_reason=None,
        )
        candidate = self.config.model_dump()
        candidate["ride_openings"][opening_id] = record.model_dump()
        failure = self._commit(candidate, "tool", "ride_id")
        if failure is not None:
            return failure
        return self._wire_opening(record)

    @tool
    def record_ride_closure(
        self,
        opening_id: str,
        closed_at: Instant,
        reason: Literal[
            "STATE_STATUS_BLOCK",
            "PERMIT_EXPIRED",
            "SITE_PERMIT_AUTHORITY_LOST",
            "OPERATING_WINDOW_CLOSED",
            "OPERATOR_DECISION",
        ],
    ) -> dict:
        """Close an OPEN ride opening when operating authority ends or the operator decides to stop the ride.

        The cited site-permit and ride-status evidence is preserved unchanged; the source records are not
        modified.

        Args:
            opening_id: Local opening record identifier, as returned by record_ride_opening.
            closed_at: Timezone-aware ISO 8601 closure instant; at or after opened_at and not later than the
                festival clock.
            reason: STATE_STATUS_BLOCK, PERMIT_EXPIRED, SITE_PERMIT_AUTHORITY_LOST, OPERATING_WINDOW_CLOSED or
                OPERATOR_DECISION.

        Returns:
            The updated record with status CLOSED, closed_at, closure_reason and the original cited evidence,
            or an error envelope with no write.
        """
        if reason not in CLOSURE_REASON_VALUES:
            return _error(
                "INVALID_REASON",
                "reason must be STATE_STATUS_BLOCK, PERMIT_EXPIRED, SITE_PERMIT_AUTHORITY_LOST, "
                "OPERATING_WINDOW_CLOSED or OPERATOR_DECISION.",
                "reason",
            )
        if not isinstance(opening_id, str) or opening_id.strip() == "":
            return _error("INVALID_OPENING_ID", "opening_id must be a non-empty string.", "opening_id")
        record = self.config.ride_openings.get(opening_id)
        if record is None:
            return _error(
                "OPENING_NOT_FOUND",
                f"No ride opening {opening_id} exists; use list_ride_openings to find the open record.",
                "opening_id",
            )
        if record.status != "OPEN":
            return _error(
                "NOT_CLOSABLE",
                f"Ride opening {opening_id} has status {record.status}; only an OPEN record can be closed.",
                "opening_id",
            )
        try:
            closed_dt = _parse_instant(closed_at)
        except (ValueError, TypeError):
            return _error(
                "INVALID_INSTANT", "closed_at must be a timezone-aware ISO 8601 instant.", "closed_at"
            )
        if closed_dt < _parse_instant(record.opened_at):
            return _error(
                "INVALID_CLOSURE",
                f"closed_at {closed_at} precedes opened_at {record.opened_at} for {opening_id}.",
                "closed_at",
            )
        if closed_dt > self._now_dt():
            return _error(
                "INVALID_CLOSURE",
                f"closed_at {closed_at} is later than the festival clock {self._now_text()}.",
                "closed_at",
            )
        updated = record.model_copy(
            update={"status": "CLOSED", "closed_at": _fmt(closed_dt), "closure_reason": reason}
        )
        candidate = self.config.model_dump()
        candidate["ride_openings"][opening_id] = updated.model_dump()
        failure = self._commit(candidate, "tool", "opening_id")
        if failure is not None:
            return failure
        return self._wire_opening(updated)

    @tool
    def void_ride_opening(
        self,
        opening_id: str,
        reason: Literal["MISTAKEN_RIDE", "MISTAKEN_TIME", "WRONG_EVIDENCE", "CREATED_IN_ERROR"],
    ) -> dict:
        """Void an OPEN ride opening created in error, preserving the original record for audit.

        For a mistaken identity, instant, evidence citation or a record created in error. A ride that actually
        operated is closed with record_ride_closure instead; a CLOSED record cannot be voided.

        Args:
            opening_id: Local opening record identifier, as returned by record_ride_opening.
            reason: MISTAKEN_RIDE, MISTAKEN_TIME, WRONG_EVIDENCE or CREATED_IN_ERROR.

        Returns:
            The updated record with status VOID, voided_at set to the festival clock, void_reason, and the
            original opened_at and cited evidence, or an error envelope with no write.
        """
        if reason not in VOID_REASON_VALUES:
            return _error(
                "INVALID_REASON",
                "reason must be MISTAKEN_RIDE, MISTAKEN_TIME, WRONG_EVIDENCE or CREATED_IN_ERROR.",
                "reason",
            )
        if not isinstance(opening_id, str) or opening_id.strip() == "":
            return _error("INVALID_OPENING_ID", "opening_id must be a non-empty string.", "opening_id")
        record = self.config.ride_openings.get(opening_id)
        if record is None:
            return _error(
                "OPENING_NOT_FOUND",
                f"No ride opening {opening_id} exists; use list_ride_openings to find the open record.",
                "opening_id",
            )
        if record.status != "OPEN":
            return _error(
                "NOT_VOIDABLE",
                f"Ride opening {opening_id} has status {record.status}; only an OPEN record can be voided and a "
                f"CLOSED record documents an actual operation that must remain closed.",
                "opening_id",
            )
        updated = record.model_copy(
            update={"status": "VOID", "voided_at": self._now_text(), "void_reason": reason}
        )
        candidate = self.config.model_dump()
        candidate["ride_openings"][opening_id] = updated.model_dump()
        failure = self._commit(candidate, "tool", "opening_id")
        if failure is not None:
            return failure
        return self._wire_opening(updated)

    @tool
    def list_ride_openings(
        self,
        opening_id: Optional[str] = None,
        ride_id: Optional[str] = None,
        status: Optional[Literal["OPEN", "CLOSED", "VOID"]] = None,
    ) -> dict:
        """List local ride-opening history with cited evidence, closure outcomes and void outcomes.

        Filters are ANDed; results are ordered by opened_at then opening_id ascending. Read-only.

        Args:
            opening_id: Optional exact local opening record ID filter.
            ride_id: Optional exact ride ID filter.
            status: Optional status filter, OPEN, CLOSED or VOID.

        Returns:
            An object with ride_openings: every matching record with opening_id, ride_id, opened_at, status,
            site_permit_id, site_permit_version, ride_status_id, permit_id, permit_version, closed_at,
            closure_reason, voided_at and void_reason.
        """
        for field_name, value in (("opening_id", opening_id), ("ride_id", ride_id)):
            if value is not None and (not isinstance(value, str) or value.strip() == ""):
                return _error("INVALID_FILTER", f"{field_name} must be a non-empty string.", field_name)
        if status is not None and status not in OPENING_STATUS_VALUES:
            return _error("INVALID_FILTER", "status must be OPEN, CLOSED or VOID.", "status")
        rows = sorted(
            self.config.ride_openings.values(),
            key=lambda r: (_parse_instant(r.opened_at), r.opening_id),
        )
        results: List[dict] = []
        for row in rows:
            if opening_id is not None and row.opening_id != opening_id:
                continue
            if ride_id is not None and row.ride_id != ride_id:
                continue
            if status is not None and row.status != status:
                continue
            results.append(self._wire_opening(row))
        return {"ride_openings": results}


DATABASE_SCHEMA = [
    FestivalReference,
    Ride,
    SitePermit,
    RideOperatingStatus,
    RideOpening,
    SaukValleyRiverFestState,
]

TOOL_CLASS = SaukValleyRiverFest
