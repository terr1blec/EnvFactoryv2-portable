"""YardDispatch: WorkshopHire's tool-and-equipment dispatch yard (Troy, New York)."""

from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

AUTHORING_POLICY = {
    "seed": [
        "/booking_versions",
        "/jobs",
        "/vehicles",
        "/drivers",
        "/events",
    ],
    "advance": [
        "/current_time",
        "/jobs",
        "/dispatch_standings",
        "/events",
    ],
    "protected": [
        "/jobs/*/job_ref",
        "/jobs/*/kind",
        "/jobs/*/booking_reference",
        "/jobs/*/short_code",
        "/jobs/*/created_at",
        "/dispatch_standings/*/booking_reference",
        "/dispatch_standings/*/published_at",
        "/job_seq",
        "/standing_seq",
        "/event_seq",
        "/vehicles/*/vehicle_id",
        "/drivers/*/driver_id",
    ],
    "collections": {
        "/booking_versions": {"key": "version_key"},
        "/jobs": {"key": "job_ref", "counter": "/job_seq"},
        "/vehicles": {"key": "vehicle_id"},
        "/drivers": {"key": "driver_id"},
        "/dispatch_standings": {"key": "booking_reference"},
        "/events": {"key": "event_id", "counter": "/event_seq"},
    },
}

CATEGORY_CODES = ("SCAFF", "POWER", "LIGHT")
CONDITION_CODES = ("CLEAN", "WORN", "DAMAGED", "MISSING")
DISPATCH_STATES = ("RELEASED", "DELIVERED", "COLLECTED", "BLOCKED")
BLOCK_REASONS = (
    "SITE_LOCKED",
    "GATE_CODE_REJECTED",
    "NO_SAFE_ACCESS",
    "CONTACT_UNREACHABLE",
    "VEHICLE_BREAKDOWN",
    "DRIVER_UNAVAILABLE",
    "LOAD_REJECTED",
)
VEHICLE_TYPES = ("FLATBED", "BOX", "VAN")

EDT = timezone(timedelta(hours=-4))


def parse_instant(value: str) -> datetime:
    """Parse an RFC 3339 instant and normalise to UTC."""
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{value!r} is not an RFC 3339 date-time.") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{value!r} must include a UTC offset.")
    return parsed.astimezone(timezone.utc)


def format_instant(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def local_instant(moment: datetime) -> str:
    """Render an instant in America/New_York (EDT, UTC-4) with its offset."""
    return moment.astimezone(EDT).isoformat()


class Completion(BaseModel):
    completed_at: str = Field(description="Completion instant in UTC RFC 3339.")
    outcome: Literal["DELIVERED", "COLLECTED"] = Field(description="Movement outcome.")
    condition_code: Optional[
        Literal["CLEAN", "WORN", "DAMAGED", "MISSING"]
    ] = Field(default=None, description="Return condition code; null for delivery.")
    recorded_by: str = Field(default="dispatch_coordinator", description="Recording operator role.")


class BookingVersion(BaseModel):
    version_key: str = Field(description="Composite key booking_reference@version.")
    booking_reference: str = Field(description="Business booking reference, e.g. WH-2026-0718.")
    version: int = Field(ge=1, description="BenchBook version number, strictly increasing per booking.")
    is_current: bool = Field(default=True, description="True only for the latest confirmed version.")
    superseded_by: Optional[int] = Field(default=None, description="Version that replaced this one.")
    client_name: str = Field(description="Hiring client name.")
    site_name: str = Field(description="Site name.")
    site_address: str = Field(description="Delivery and collection address.")
    site_contact_name: Optional[str] = Field(default=None, description="Site access contact name.")
    site_contact_phone: Optional[str] = Field(default=None, description="Site access contact phone.")
    gate_code: Optional[str] = Field(default=None, description="Restricted site gate code.")
    hire_start: str = Field(description="Hire window start instant in UTC RFC 3339.")
    hire_end: str = Field(description="Hire window end instant in UTC RFC 3339.")
    category_codes: List[Literal["SCAFF", "POWER", "LIGHT"]] = Field(
        description="Equipment categories copied for load planning."
    )
    deposit_amount: float = Field(ge=0, description="Refundable deposit basis in USD.")
    hire_charge_amount: float = Field(ge=0, description="Agreed hire charge basis in USD.")
    currency: Literal["USD"] = Field(default="USD", description="Always USD.")
    received_at: str = Field(description="Instant this version was accepted, UTC RFC 3339.")


class DispatchJob(BaseModel):
    job_ref: str = Field(description="Local public job identifier, e.g. YD-J-0001.")
    short_code: str = Field(description="Short human-quotable code, e.g. D0001.")
    kind: Literal["DELIVERY", "COLLECTION"] = Field(description="Movement kind.")
    booking_reference: str = Field(description="External business key.")
    scheduled_version: int = Field(ge=1, description="BenchBook version governing this job now.")
    window_start: str = Field(description="Window start instant in UTC RFC 3339.")
    window_end: str = Field(description="Window end instant in UTC RFC 3339.")
    site_name: str = Field(description="Site name copied from the booking version.")
    site_address: str = Field(description="Site address copied from the booking version.")
    site_contact_name: Optional[str] = Field(default=None, description="Site access contact name.")
    site_contact_phone: Optional[str] = Field(default=None, description="Site access contact phone.")
    gate_code: Optional[str] = Field(default=None, description="Restricted gate code; get_job only.")
    category_codes: List[Literal["SCAFF", "POWER", "LIGHT"]] = Field(
        description="Equipment categories for load planning."
    )
    vehicle_id: Optional[str] = Field(default=None, description="Assigned yard vehicle or null.")
    driver_id: Optional[str] = Field(default=None, description="Assigned yard driver or null.")
    job_state: Literal["SCHEDULED", "ASSIGNED", "COMPLETED", "BLOCKED"] = Field(
        description="Local job state."
    )
    depends_on_job_ref: Optional[str] = Field(default=None, description="Delivery job_ref for collections.")
    completion: Optional[Completion] = Field(default=None, description="Null until completed.")
    created_at: str = Field(description="Creation instant in UTC RFC 3339.")
    updated_at: str = Field(description="Last mutation instant in UTC RFC 3339.")
    revision: int = Field(default=1, ge=1, description="Monotonic per-job revision.")


class DispatchStanding(BaseModel):
    booking_reference: str = Field(description="Business booking reference.")
    benchbook_version: int = Field(ge=1, description="Current BenchBook version this publication keys to.")
    dispatch_state: Literal["RELEASED", "DELIVERED", "COLLECTED", "BLOCKED"] = Field(
        description="Published dispatch state."
    )
    condition_code: Optional[
        Literal["CLEAN", "WORN", "DAMAGED", "MISSING"]
    ] = Field(default=None, description="Return condition code; only when COLLECTED.")
    delivery_job_ref: Optional[str] = Field(default=None, description="Delivery job reference.")
    collection_job_ref: Optional[str] = Field(default=None, description="Collection job reference.")
    delivery_completed_at: Optional[str] = Field(default=None, description="Delivery completion instant.")
    collection_completed_at: Optional[str] = Field(default=None, description="Collection completion instant.")
    block_reason: Optional[
        Literal[
            "SITE_LOCKED",
            "GATE_CODE_REJECTED",
            "NO_SAFE_ACCESS",
            "CONTACT_UNREACHABLE",
            "VEHICLE_BREAKDOWN",
            "DRIVER_UNAVAILABLE",
            "LOAD_REJECTED",
        ]
    ] = Field(default=None, description="Block reason code; only when BLOCKED.")
    last_change_reason: Optional[str] = Field(
        default=None, description="Reason supplied for the latest correction."
    )
    published_at: str = Field(description="Instant this revision was published, UTC RFC 3339.")
    standing_revision: int = Field(ge=1, description="Local monotonic publication order.")


class Vehicle(BaseModel):
    vehicle_id: str = Field(description="Local fleet identifier, e.g. YD-V-01.")
    registration_plate: str = Field(description="New York registration plate.")
    vehicle_type: Literal["FLATBED", "BOX", "VAN"] = Field(description="Vehicle class.")
    load_bed_length_m: Optional[float] = Field(default=None, description="Load bed length in metres.")
    payload_kg: int = Field(ge=0, description="Maximum payload in kilograms.")
    tail_lift: bool = Field(default=False, description="Whether the vehicle has a tail lift.")
    status: Literal["AVAILABLE", "OUT", "MAINTENANCE"] = Field(description="Fleet status.")
    home_yard: str = Field(default="14 Water Street, Troy, New York", description="Depot address.")


class Driver(BaseModel):
    driver_id: str = Field(description="Local driver identifier, e.g. D-01.")
    name: str = Field(description="Driver name.")
    mobile: str = Field(description="Driver mobile number.")
    authorised_vehicle_types: List[Literal["FLATBED", "BOX", "VAN"]] = Field(
        description="Vehicle types this yard driver may operate."
    )
    shift: str = Field(default="07:30-17:00 Monday-Saturday", description="Yard shift.")
    status: Literal["AVAILABLE", "OFF", "SICK"] = Field(description="Duty status.")


class DispatchEvent(BaseModel):
    event_id: str = Field(description="Monotonic local event identifier.")
    booking_reference: str = Field(description="Booking the event belongs to.")
    benchbook_version: int = Field(ge=1, description="BenchBook version in effect.")
    job_ref: Optional[str] = Field(default=None, description="Job affected, or null.")
    event_type: Literal[
        "VERSION_RECEIVED",
        "JOB_SCHEDULED",
        "JOB_ASSIGNED",
        "STANDING_RELEASED",
        "DELIVERY_RECORDED",
        "COLLECTION_RECORDED",
        "DISPATCH_BLOCKED",
        "BLOCK_VOIDED",
        "CONDITION_AMENDED",
        "COLLECTION_RESCHEDULED",
        "JOBS_RETIMED",
    ] = Field(description="Transition kind.")
    from_state: Optional[str] = Field(default=None, description="Prior state or null.")
    to_state: Optional[str] = Field(default=None, description="Resulting state.")
    reason_code: Optional[str] = Field(default=None, description="Block reason code when applicable.")
    reason_text: Optional[str] = Field(default=None, description="Correction or void reason text.")
    occurred_at: str = Field(description="Event instant in UTC RFC 3339.")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T13:00:00+00:00", description="Clock instant.")
    booking_versions: Dict[str, BookingVersion] = Field(
        default_factory=dict, description="Read-only BenchBook version projections keyed by reference@version."
    )
    jobs: Dict[str, DispatchJob] = Field(default_factory=dict, description="Dispatch jobs keyed by job_ref.")
    dispatch_standings: Dict[str, DispatchStanding] = Field(
        default_factory=dict, description="Published standings keyed by booking_reference."
    )
    vehicles: Dict[str, Vehicle] = Field(default_factory=dict, description="Yard fleet keyed by vehicle_id.")
    drivers: Dict[str, Driver] = Field(default_factory=dict, description="Yard drivers keyed by driver_id.")
    events: Dict[str, DispatchEvent] = Field(default_factory=dict, description="Append-only audit keyed by event_id.")
    job_seq: int = Field(default=0, ge=0, description="Job identifier counter.")
    standing_seq: int = Field(default=0, ge=0, description="Standing revision counter.")
    event_seq: int = Field(default=0, ge=0, description="Event identifier counter.")


DATABASE_SCHEMA = [
    Completion,
    BookingVersion,
    DispatchJob,
    DispatchStanding,
    Vehicle,
    Driver,
    DispatchEvent,
    MainModel,
]


def opening_config() -> dict:
    vehicles = {
        "YD-V-01": Vehicle(
            vehicle_id="YD-V-01",
            registration_plate="YD-1042",
            vehicle_type="FLATBED",
            load_bed_length_m=4.5,
            payload_kg=3500,
            tail_lift=False,
            status="AVAILABLE",
        ),
        "YD-V-02": Vehicle(
            vehicle_id="YD-V-02",
            registration_plate="YD-4488",
            vehicle_type="FLATBED",
            load_bed_length_m=3.6,
            payload_kg=2500,
            tail_lift=True,
            status="AVAILABLE",
        ),
        "YD-V-03": Vehicle(
            vehicle_id="YD-V-03",
            registration_plate="YD-2077",
            vehicle_type="BOX",
            load_bed_length_m=3.0,
            payload_kg=1800,
            tail_lift=True,
            status="AVAILABLE",
        ),
        "YD-V-04": Vehicle(
            vehicle_id="YD-V-04",
            registration_plate="YD-3310",
            vehicle_type="VAN",
            load_bed_length_m=None,
            payload_kg=900,
            tail_lift=False,
            status="MAINTENANCE",
        ),
    }
    drivers = {
        "D-01": Driver(
            driver_id="D-01",
            name="Marcus Bell",
            mobile="+1 518 555 0142",
            authorised_vehicle_types=["FLATBED", "BOX"],
            status="AVAILABLE",
        ),
        "D-02": Driver(
            driver_id="D-02",
            name="Dale Ortiz",
            mobile="+1 518 555 0177",
            authorised_vehicle_types=["FLATBED", "BOX", "VAN"],
            status="AVAILABLE",
        ),
        "D-03": Driver(
            driver_id="D-03",
            name="Rosa Nguyen",
            mobile="+1 518 555 0193",
            authorised_vehicle_types=["BOX", "VAN"],
            status="AVAILABLE",
        ),
    }
    # BenchBook has not issued a confirmed version at opening. The first handoff owns V1.
    return {
        "current_time": "2026-07-20T13:00:00+00:00",
        "booking_versions": {},
        "jobs": {},
        "dispatch_standings": {},
        "vehicles": vehicles,
        "drivers": drivers,
        "events": {},
        "job_seq": 0,
        "standing_seq": 0,
        "event_seq": 0,
    }


class YardDispatch:
    """Dispatch yard for WorkshopHire equipment hires in Troy, New York."""

    def __init__(self, config: dict):
        merged = opening_config()
        merged.update(config or {})
        self.config = MainModel(**merged)

    # ------------------------------------------------------------------
    # internal helpers (not agent-facing)
    # ------------------------------------------------------------------
    def _now(self) -> str:
        return format_instant(parse_instant(self.config.current_time))

    def _parse_service_date(self, value: str) -> Optional[date]:
        """Parse a strict YYYY-MM-DD America/New_York service date."""
        if not isinstance(value, str):
            return None
        try:
            parsed = datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError:
            return None
        if parsed.strftime("%Y-%m-%d") != value:
            return None
        return parsed

    def _error(self, code: str, message: str, field: Optional[str] = None) -> dict:
        err = {"code": code, "message": message}
        if field is not None:
            err["field"] = field
        return {"error": err}

    def _current_version(self, booking_reference: str) -> Optional[BookingVersion]:
        found: Optional[BookingVersion] = None
        for key in sorted(self.config.booking_versions):
            row = self.config.booking_versions[key]
            if row.booking_reference == booking_reference and row.is_current:
                if found is None or row.version > found.version:
                    found = row
        return found

    def _version_for(self, booking_reference: str, version: int) -> Optional[BookingVersion]:
        return self.config.booking_versions.get(f"{booking_reference}@{version}")

    def _jobs_for(self, booking_reference: str) -> List[DispatchJob]:
        rows = [j for j in self.config.jobs.values() if j.booking_reference == booking_reference]
        return sorted(rows, key=lambda j: (j.kind != "DELIVERY", j.job_ref))

    def _job_of_kind(self, booking_reference: str, kind: str) -> Optional[DispatchJob]:
        for job in self._jobs_for(booking_reference):
            if job.kind == kind:
                return job
        return None

    def _known_booking(self, booking_reference: str) -> bool:
        return any(
            v.booking_reference == booking_reference for v in self.config.booking_versions.values()
        )

    def _standing_of(self, booking_reference: str) -> Optional[DispatchStanding]:
        return self.config.dispatch_standings.get(booking_reference)

    def _next_job_ref(self) -> Tuple[str, str]:
        taken = set(self.config.jobs)
        seq = self.config.job_seq
        while True:
            seq += 1
            ref = f"YD-J-{seq:04d}"
            if ref not in taken:
                self.config.job_seq = seq
                return ref, f"J{seq:04d}"

    def _short_code(self, job_ref: str, kind: str) -> str:
        digits = job_ref.rsplit("-", 1)[-1]
        return f"{'D' if kind == 'DELIVERY' else 'C'}{digits}"

    def _append_event(
        self,
        booking_reference: str,
        version: int,
        event_type: str,
        job_ref: Optional[str] = None,
        from_state: Optional[str] = None,
        to_state: Optional[str] = None,
        reason_code: Optional[str] = None,
        reason_text: Optional[str] = None,
    ) -> None:
        seq = self.config.event_seq + 1
        self.config.event_seq = seq
        event_id = f"YDE-{seq:05d}"
        while event_id in self.config.events:
            seq += 1
            self.config.event_seq = seq
            event_id = f"YDE-{seq:05d}"
        self.config.events[event_id] = DispatchEvent(
            event_id=event_id,
            booking_reference=booking_reference,
            benchbook_version=version,
            job_ref=job_ref,
            event_type=event_type,
            from_state=from_state,
            to_state=to_state,
            reason_code=reason_code,
            reason_text=reason_text,
            occurred_at=self._now(),
        )

    def _vehicle_summary(self, vehicle_id: Optional[str]) -> Optional[dict]:
        if not vehicle_id:
            return None
        row = self.config.vehicles.get(vehicle_id)
        if row is None:
            return None
        return {
            "vehicle_id": row.vehicle_id,
            "registration_plate": row.registration_plate,
            "vehicle_type": row.vehicle_type,
            "load_bed_length_m": row.load_bed_length_m,
            "payload_kg": row.payload_kg,
            "tail_lift": row.tail_lift,
            "status": row.status,
        }

    def _driver_summary(self, driver_id: Optional[str]) -> Optional[dict]:
        if not driver_id:
            return None
        row = self.config.drivers.get(driver_id)
        if row is None:
            return None
        return {
            "driver_id": row.driver_id,
            "name": row.name,
            "mobile": row.mobile,
            "authorised_vehicle_types": list(row.authorised_vehicle_types),
            "status": row.status,
        }

    def _overdue(self, job: DispatchJob) -> bool:
        if job.job_state == "COMPLETED":
            return False
        return parse_instant(self.config.current_time) > parse_instant(job.window_end)

    def _job_public(self, job: DispatchJob, restrict: bool = False) -> dict:
        payload = {
            "job_ref": job.job_ref,
            "short_code": job.short_code,
            "kind": job.kind,
            "booking_reference": job.booking_reference,
            "scheduled_version": job.scheduled_version,
            "window_start": job.window_start,
            "window_end": job.window_end,
            "window_start_local": local_instant(parse_instant(job.window_start)),
            "window_end_local": local_instant(parse_instant(job.window_end)),
            "site_name": job.site_name,
            "site_address": job.site_address,
            "category_codes": list(job.category_codes),
            "vehicle_id": job.vehicle_id,
            "driver_id": job.driver_id,
            "job_state": job.job_state,
            "depends_on_job_ref": job.depends_on_job_ref,
            "completion": job.completion.model_dump() if job.completion else None,
            "created_at": job.created_at,
            "updated_at": job.updated_at,
            "revision": job.revision,
            "overdue": self._overdue(job),
        }
        if not restrict:
            payload["site_contact_name"] = job.site_contact_name
            payload["site_contact_phone"] = job.site_contact_phone
            payload["gate_code"] = job.gate_code
        return payload

    def _job_full(self, job: DispatchJob) -> dict:
        payload = self._job_public(job)
        payload["vehicle"] = self._vehicle_summary(job.vehicle_id)
        payload["driver"] = self._driver_summary(job.driver_id)
        return payload

    def _standing_public(self, standing: DispatchStanding) -> dict:
        return standing.model_dump()

    def _version_public(self, version: BookingVersion) -> dict:
        return {
            "booking_reference": version.booking_reference,
            "version": version.version,
            "is_current": version.is_current,
            "superseded_by": version.superseded_by,
            "client_name": version.client_name,
            "site_name": version.site_name,
            "site_address": version.site_address,
            "site_contact_name": version.site_contact_name,
            "site_contact_phone": version.site_contact_phone,
            "gate_code": version.gate_code,
            "hire_start": version.hire_start,
            "hire_end": version.hire_end,
            "category_codes": list(version.category_codes),
            "deposit_amount": version.deposit_amount,
            "hire_charge_amount": version.hire_charge_amount,
            "currency": version.currency,
            "received_at": version.received_at,
        }

    def _yard_open_window(self, start: datetime, minutes: int) -> Tuple[bool, str]:
        """Validate a derived window fits 07:30-17:00 local, Monday-Saturday."""
        local_start = start.astimezone(EDT)
        local_end = (start + timedelta(minutes=minutes)).astimezone(EDT)
        if local_start.weekday() == 6:
            return False, "The yard is closed on Sunday."
        if local_end.weekday() == 6:
            return False, "The window would end on Sunday, when the yard is closed."
        open_at = local_start.replace(hour=7, minute=30, second=0, microsecond=0)
        close_at = local_start.replace(hour=17, minute=0, second=0, microsecond=0)
        if local_start < open_at or local_end > close_at:
            return False, "The window must lie entirely within yard hours 07:30-17:00 America/New_York."
        return True, ""

    def _window_rules_error(
        self, version: BookingVersion, d_start: datetime, c_start: datetime
    ) -> Optional[Tuple[str, str, str]]:
        """Validate a delivery/collection start pair against yard hours and one hire window."""
        d_end = d_start + timedelta(minutes=90)
        for label, start, minutes in (
            ("delivery", d_start, 90),
            ("collection", c_start, 120),
        ):
            ok, reason = self._yard_open_window(start, minutes)
            if not ok:
                return (
                    "window_outside_yard_hours",
                    f"The {label} window is invalid: {reason}",
                    f"{label}_start",
                )
        hire_start = parse_instant(version.hire_start)
        hire_end = parse_instant(version.hire_end)
        if not (hire_start - timedelta(hours=4) <= d_start <= hire_start + timedelta(hours=4)):
            return (
                "window_not_anchored",
                "delivery_start must fall between the hire start minus 4 hours and the hire start "
                f"plus 4 hours ({format_instant(hire_start)} UTC).",
                "delivery_start",
            )
        if not (hire_end - timedelta(hours=4) <= c_start <= hire_end + timedelta(hours=4)):
            return (
                "window_not_anchored",
                "collection_start must fall between the hire end minus 4 hours and the hire end "
                f"plus 4 hours ({format_instant(hire_end)} UTC).",
                "collection_start",
            )
        if c_start <= d_end:
            return (
                "window_order_invalid",
                "collection_start must be after the delivery window ends "
                f"({format_instant(d_end)} UTC).",
                "collection_start",
            )
        return None

    def _capacity_check(self, vehicle: Vehicle, categories: List[str]) -> Optional[str]:
        bed_needed = 0.0
        payload_needed = 0
        if "SCAFF" in categories:
            bed_needed = max(bed_needed, 4.0)
            payload_needed += 1200
        if "POWER" in categories:
            payload_needed += 500
        if "LIGHT" in categories:
            payload_needed += 100
        if bed_needed:
            bed = vehicle.load_bed_length_m or 0.0
            if bed < bed_needed:
                return (
                    f"{vehicle.vehicle_id} has a {bed} m bed but the SCAFF category requires "
                    f"at least {bed_needed} m."
                )
        if vehicle.payload_kg < payload_needed:
            return (
                f"{vehicle.vehicle_id} has a {vehicle.payload_kg} kg payload but this job's "
                f"categories require {payload_needed} kg."
            )
        return None

    def _overlaps(self, a_start: str, a_end: str, b_start: str, b_end: str) -> bool:
        return parse_instant(a_start) < parse_instant(b_end) and parse_instant(b_start) < parse_instant(a_end)

    def _resource_conflict(
        self,
        vehicle_id: Optional[str],
        driver_id: Optional[str],
        window_start: str,
        window_end: str,
        ignore_job_ref: Optional[str] = None,
    ) -> Optional[str]:
        for job in self.config.jobs.values():
            if job.job_ref == ignore_job_ref:
                continue
            if job.job_state in ("COMPLETED", "BLOCKED"):
                continue
            if not self._overlaps(window_start, window_end, job.window_start, job.window_end):
                continue
            if vehicle_id and job.vehicle_id == vehicle_id:
                return f"Vehicle {vehicle_id} is already committed to {job.job_ref} in an overlapping window."
            if driver_id and job.driver_id == driver_id:
                return f"Driver {driver_id} is already committed to {job.job_ref} in an overlapping window."
        return None

    def _site_access_errors(self, version: BookingVersion) -> List[str]:
        missing = []
        if not version.site_contact_name:
            missing.append("site_contact_name")
        if not version.site_contact_phone:
            missing.append("site_contact_phone")
        if not version.gate_code:
            missing.append("gate_code")
        return missing

    def _text_field(
        self, payload: Dict[str, Union[str, int, float, bool, List[str], None]], key: str
    ) -> Optional[str]:
        value = payload.get(key)
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError(f"payload.{key} must be a string or null.")
        return value

    # ------------------------------------------------------------------
    # public tools
    # ------------------------------------------------------------------
    @tool
    def receive_booking_version(
        self,
        payload: Dict[str, Union[str, int, float, bool, List[str], None]],
    ) -> dict:
        """Accept one already-issued confirmed BenchBook booking version into the read-only local projection.

        The payload must carry keys booking_reference, version, status ('CONFIRMED'), client_name,
        site_name, site_address, site_contact_name, site_contact_phone, gate_code (the three site
        access values are nullable), hire_start and hire_end (RFC 3339 instants with offset,
        hire_end after hire_start), category_codes (non-empty subset of SCAFF, POWER, LIGHT),
        deposit_amount and hire_charge_amount (non-negative numbers) and currency ('USD').
        The version must be strictly greater than the latest stored version for that reference;
        earlier versions become non-current and point at the new one. No job or standing is created.

        Args:
            payload: Confirmed BenchBook booking-version payload described above.

        Returns:
            The stored booking version, including booking_reference, version, is_current,
            site access fields, hire window, category_codes, deposit and hire-charge basis.
        """
        if not isinstance(payload, dict):
            return self._error("invalid_payload", "payload must be an object.", "payload")
        reference = payload.get("booking_reference")
        if not isinstance(reference, str) or not reference.strip():
            return self._error(
                "invalid_payload",
                "payload.booking_reference must be a non-empty string.",
                "payload.booking_reference",
            )
        version = payload.get("version")
        if isinstance(version, bool) or not isinstance(version, int):
            return self._error(
                "invalid_payload", "payload.version must be an integer.", "payload.version"
            )
        if version < 1:
            return self._error(
                "invalid_payload", "payload.version must be at least 1.", "payload.version"
            )
        status = payload.get("status")
        if status != "CONFIRMED":
            return self._error(
                "unsupported_status",
                f"payload.status must be CONFIRMED, received {status!r}.",
                "payload.status",
            )
        try:
            client_name = self._text_field(payload, "client_name")
            site_name = self._text_field(payload, "site_name")
            site_address = self._text_field(payload, "site_address")
            contact_name = self._text_field(payload, "site_contact_name")
            contact_phone = self._text_field(payload, "site_contact_phone")
            gate_code = self._text_field(payload, "gate_code")
        except ValueError as exc:
            return self._error("invalid_payload", str(exc), "payload")
        for key, value in (
            ("client_name", client_name),
            ("site_name", site_name),
            ("site_address", site_address),
        ):
            if not value or not value.strip():
                return self._error(
                    "invalid_payload",
                    f"payload.{key} must be a non-empty string.",
                    f"payload.{key}",
                )
        hire_start = payload.get("hire_start")
        hire_end = payload.get("hire_end")
        if not isinstance(hire_start, str) or not isinstance(hire_end, str):
            return self._error(
                "invalid_payload",
                "payload.hire_start and payload.hire_end must be RFC 3339 date-time strings.",
                "payload.hire_start",
            )
        try:
            start_instant = parse_instant(hire_start)
            end_instant = parse_instant(hire_end)
        except ValueError as exc:
            return self._error("invalid_window", str(exc), "payload.hire_start")
        if end_instant <= start_instant:
            return self._error(
                "invalid_window",
                "payload.hire_end must be after payload.hire_start.",
                "payload.hire_end",
            )
        categories = payload.get("category_codes")
        if not isinstance(categories, list) or not categories:
            return self._error(
                "invalid_payload",
                "payload.category_codes must be a non-empty array of SCAFF, POWER or LIGHT.",
                "payload.category_codes",
            )
        for category in categories:
            if not isinstance(category, str) or category not in CATEGORY_CODES:
                return self._error(
                    "unknown_category",
                    f"{category!r} is not one of SCAFF, POWER or LIGHT.",
                    "payload.category_codes",
                )
        for key in ("deposit_amount", "hire_charge_amount"):
            value = payload.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return self._error(
                    "invalid_payload", f"payload.{key} must be a number.", f"payload.{key}"
                )
            if value < 0:
                return self._error(
                    "invalid_payload",
                    f"payload.{key} must not be negative.",
                    f"payload.{key}",
                )
        currency = payload.get("currency")
        if currency != "USD":
            return self._error(
                "invalid_payload", "payload.currency must be USD.", "payload.currency"
            )
        latest = 0
        for row in self.config.booking_versions.values():
            if row.booking_reference == reference and row.version > latest:
                latest = row.version
        if version <= latest:
            return self._error(
                "version_not_increasing",
                f"Version {version} must be greater than the latest stored version {latest} for {reference}.",
                "payload.version",
            )
        received = BookingVersion(
            version_key=f"{reference}@{version}",
            booking_reference=reference,
            version=version,
            is_current=True,
            superseded_by=None,
            client_name=client_name or "",
            site_name=site_name or "",
            site_address=site_address or "",
            site_contact_name=contact_name,
            site_contact_phone=contact_phone,
            gate_code=gate_code,
            hire_start=format_instant(start_instant),
            hire_end=format_instant(end_instant),
            category_codes=list(categories),
            deposit_amount=float(payload["deposit_amount"]),
            hire_charge_amount=float(payload["hire_charge_amount"]),
            currency="USD",
            received_at=self._now(),
        )
        for key, row in list(self.config.booking_versions.items()):
            if row.booking_reference == reference and row.version < version and row.is_current:
                self.config.booking_versions[key] = row.model_copy(
                    update={"is_current": False, "superseded_by": version}
                )
        self.config.booking_versions[received.version_key] = received
        self._append_event(
            reference, version, "VERSION_RECEIVED", to_state="CONFIRMED"
        )
        return self._version_public(received)

    @tool
    def list_ready_bookings(self) -> dict:
        """List confirmed booking versions in the near-term horizon that have no yard jobs yet.

        Covers current confirmed versions whose hire start falls between now and 14 days ahead.
        Each row reports booking reference, version, client, site address, hire window, category
        codes and the readiness flags has_site_contact and has_gate_code. Gate codes, contact
        phones and money amounts are never returned by this scoped list.

        Returns:
            An object with as_of, horizon_end and a bookings array (empty when nothing qualifies),
            ordered by hire start then booking reference.
        """
        now = parse_instant(self.config.current_time)
        horizon = now + timedelta(days=14)
        rows = []
        for version in self.config.booking_versions.values():
            if not version.is_current:
                continue
            if self._jobs_for(version.booking_reference):
                continue
            start = parse_instant(version.hire_start)
            if start < now or start > horizon:
                continue
            rows.append(version)
        rows.sort(key=lambda v: (parse_instant(v.hire_start), v.booking_reference))
        bookings = [
            {
                "booking_reference": v.booking_reference,
                "benchbook_version": v.version,
                "client_name": v.client_name,
                "site_address": v.site_address,
                "hire_start": v.hire_start,
                "hire_end": v.hire_end,
                "category_codes": list(v.category_codes),
                "has_site_contact": bool(v.site_contact_name and v.site_contact_phone),
                "has_gate_code": bool(v.gate_code),
            }
            for v in rows
        ]
        return {
            "as_of": format_instant(now),
            "horizon_end": format_instant(horizon),
            "bookings": bookings,
        }

    @tool
    def get_booking(self, booking_reference: str) -> dict:
        """Read the current confirmed BenchBook version for one exact booking reference.

        First use receive_booking_version with the confirmed BenchBook handoff. No version is
        stored until it has been received.
        The result includes the complete site access values (contact name, phone, gate code) for
        the current version only, plus superseded_versions listing earlier version numbers newest
        first so a stale print-out is detectable. Reads never change state.

        Args:
            booking_reference: Exact business booking reference, e.g. WH-2026-0718, from
                list_ready_bookings or the upstream BenchBook handoff.

        Returns:
            The current booking version object with superseded_versions, or an error object when
            the reference is unknown to YardDispatch.
        """
        if not isinstance(booking_reference, str) or not booking_reference.strip():
            return self._error(
                "invalid_booking_reference",
                "booking_reference must be a non-empty string.",
                "booking_reference",
            )
        current = self._current_version(booking_reference)
        if current is None:
            return self._error(
                "unknown_booking",
                f"No BenchBook version is stored for booking reference {booking_reference}. "
                "Receive the issued version with receive_booking_version first.",
                "booking_reference",
            )
        earlier = sorted(
            (
                v.version
                for v in self.config.booking_versions.values()
                if v.booking_reference == booking_reference and v.version < current.version
            ),
            reverse=True,
        )
        payload = self._version_public(current)
        payload["superseded_versions"] = earlier
        return payload

    @tool
    def schedule_jobs(
        self,
        booking_reference: str,
        delivery_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        collection_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Create the one delivery job and one collection job for a confirmed booking reference.

        The current BenchBook version is re-read inside the call, so no caller-supplied version is
        accepted. Delivery window is 90 minutes from delivery_start and collection window 120
        minutes from collection_start; both must lie entirely inside yard hours 07:30-17:00
        America/New_York Monday-Saturday. delivery_start must fall between hire start -4 h and
        +4 h, collection_start between hire end -4 h and +4 h, and collection must start after the
        delivery window ends. Site contact, gate code, address and category codes are copied from
        the current version; nothing is published to peers yet. No standing or money is created and
        a refusal creates neither job.

        Args:
            booking_reference: Exact confirmed booking reference, e.g. WH-2026-0718.
            delivery_start: Delivery window start, RFC 3339 with offset, e.g.
                2026-07-21T07:30:00-04:00.
            collection_start: Collection window start, RFC 3339 with offset, e.g.
                2026-07-24T15:00:00-04:00.

        Returns:
            booking_reference, benchbook_version, standing_published=false and the full
            delivery_job and collection_job objects with their job_ref values for later calls.
        """
        if not isinstance(booking_reference, str) or not booking_reference.strip():
            return self._error(
                "invalid_booking_reference",
                "booking_reference must be a non-empty string.",
                "booking_reference",
            )
        if not self._known_booking(booking_reference):
            return self._error(
                "unknown_booking",
                f"No BenchBook version is stored for booking reference {booking_reference}.",
                "booking_reference",
            )
        version = self._current_version(booking_reference)
        if version is None:
            return self._error(
                "no_current_version",
                f"{booking_reference} has no current confirmed BenchBook version.",
                "booking_reference",
            )
        standing = self._standing_of(booking_reference)
        if standing is not None and standing.dispatch_state == "BLOCKED":
            return self._error(
                "dispatch_blocked",
                f"Dispatch for {booking_reference} is BLOCKED; void the block before changing jobs.",
                "booking_reference",
            )
        if self._jobs_for(booking_reference):
            existing = self._jobs_for(booking_reference)
            return self._error(
                "jobs_already_exist",
                f"Jobs already exist for {booking_reference}: "
                + ", ".join(j.job_ref for j in existing)
                + ". Exactly one delivery and one collection job are allowed per booking.",
                "booking_reference",
            )
        missing = self._site_access_errors(version)
        if missing:
            return self._error(
                "missing_site_access",
                f"Cannot schedule {booking_reference} until "
                + ", ".join(missing)
                + " are present on the current version.",
                missing[0],
            )
        if not isinstance(delivery_start, str) or not isinstance(collection_start, str):
            return self._error(
                "invalid_window",
                "delivery_start and collection_start must be RFC 3339 date-time strings.",
                "delivery_start",
            )
        try:
            d_start = parse_instant(delivery_start)
            c_start = parse_instant(collection_start)
        except ValueError as exc:
            return self._error("invalid_window", str(exc), "delivery_start")
        d_end = d_start + timedelta(minutes=90)
        c_end = c_start + timedelta(minutes=120)
        rule_error = self._window_rules_error(version, d_start, c_start)
        if rule_error is not None:
            code, message, field = rule_error
            return self._error(code, message, field)
        now = self._now()
        delivery_ref, _ = self._next_job_ref()
        collection_ref, _ = self._next_job_ref()
        common = {
            "booking_reference": version.booking_reference,
            "scheduled_version": version.version,
            "site_name": version.site_name,
            "site_address": version.site_address,
            "site_contact_name": version.site_contact_name,
            "site_contact_phone": version.site_contact_phone,
            "gate_code": version.gate_code,
            "category_codes": list(version.category_codes),
            "created_at": now,
            "updated_at": now,
            "revision": 1,
        }
        delivery_job = DispatchJob(
            job_ref=delivery_ref,
            short_code=self._short_code(delivery_ref, "DELIVERY"),
            kind="DELIVERY",
            window_start=format_instant(d_start),
            window_end=format_instant(d_end),
            job_state="SCHEDULED",
            depends_on_job_ref=None,
            **common,
        )
        collection_job = DispatchJob(
            job_ref=collection_ref,
            short_code=self._short_code(collection_ref, "COLLECTION"),
            kind="COLLECTION",
            window_start=format_instant(c_start),
            window_end=format_instant(c_end),
            job_state="SCHEDULED",
            depends_on_job_ref=delivery_ref,
            **common,
        )
        self.config.jobs[delivery_job.job_ref] = delivery_job
        self.config.jobs[collection_job.job_ref] = collection_job
        self._append_event(
            booking_reference, version.version, "JOB_SCHEDULED", job_ref=delivery_ref,
            to_state="SCHEDULED",
        )
        self._append_event(
            booking_reference, version.version, "JOB_SCHEDULED", job_ref=collection_ref,
            to_state="SCHEDULED",
        )
        return {
            "booking_reference": booking_reference,
            "benchbook_version": version.version,
            "standing_published": False,
            "delivery_job": self._job_public(delivery_job),
            "collection_job": self._job_public(collection_job),
        }

    @tool
    def assign_job(self, job_reference: str, vehicle_id: str, driver_id: str) -> dict:
        """Assign one available, authorised and capable vehicle plus driver to a scheduled job.

        The vehicle must be AVAILABLE and meet the local capacity policy for the job's categories
        (SCAFF needs a 4.0 m bed and 1200 kg payload, POWER adds 500 kg, LIGHT adds 100 kg). The
        driver must be AVAILABLE and authorised for the vehicle type. Neither resource may already
        be committed to an overlapping window on a job that is neither COMPLETED nor BLOCKED.
        Reassignment is allowed when the new pair passes every check. No standing is published and
        a refusal changes nothing.

        Args:
            job_reference: Exact job_ref, e.g. YD-J-0001, from schedule_jobs, list_board or get_job.
            vehicle_id: Yard vehicle identifier from list_resources, e.g. YD-V-01.
            driver_id: Yard driver identifier from list_resources, e.g. D-01.

        Returns:
            The full job object including site access, job_state ASSIGNED and the vehicle and driver
            summaries now committed to it.
        """
        job = self.config.jobs.get(job_reference) if isinstance(job_reference, str) else None
        if job is None:
            return self._error(
                "unknown_job", f"No job exists for {job_reference}.", "job_reference"
            )
        if job.job_state in ("COMPLETED", "BLOCKED"):
            return self._error(
                "job_not_assignable",
                f"Job {job.job_ref} is {job.job_state} and cannot be assigned.",
                "job_reference",
            )
        standing = self._standing_of(job.booking_reference)
        if standing is not None and standing.dispatch_state == "BLOCKED":
            return self._error(
                "dispatch_blocked",
                f"Dispatch for {job.booking_reference} is BLOCKED; void the block before assigning.",
                "job_reference",
            )
        vehicle = self.config.vehicles.get(vehicle_id) if isinstance(vehicle_id, str) else None
        if vehicle is None:
            return self._error(
                "unknown_vehicle", f"No yard vehicle exists for {vehicle_id}.", "vehicle_id"
            )
        driver = self.config.drivers.get(driver_id) if isinstance(driver_id, str) else None
        if driver is None:
            return self._error(
                "unknown_driver", f"No yard driver exists for {driver_id}.", "driver_id"
            )
        if vehicle.status != "AVAILABLE":
            return self._error(
                "vehicle_unavailable",
                f"Vehicle {vehicle.vehicle_id} is {vehicle.status} and cannot be assigned.",
                "vehicle_id",
            )
        if driver.status != "AVAILABLE":
            return self._error(
                "driver_unavailable",
                f"Driver {driver.driver_id} is {driver.status} and cannot be assigned.",
                "driver_id",
            )
        capacity = self._capacity_check(vehicle, list(job.category_codes))
        if capacity:
            return self._error("vehicle_capacity_insufficient", capacity, "vehicle_id")
        if vehicle.vehicle_type not in driver.authorised_vehicle_types:
            return self._error(
                "driver_not_authorised",
                f"Driver {driver.driver_id} is not authorised for {vehicle.vehicle_type} vehicles.",
                "driver_id",
            )
        conflict = self._resource_conflict(
            vehicle.vehicle_id, driver.driver_id, job.window_start, job.window_end,
            ignore_job_ref=job.job_ref,
        )
        if conflict:
            return self._error("resource_conflict", conflict, "vehicle_id")
        updated = job.model_copy(
            update={
                "vehicle_id": vehicle.vehicle_id,
                "driver_id": driver.driver_id,
                "job_state": "ASSIGNED",
                "updated_at": self._now(),
                "revision": job.revision + 1,
            }
        )
        self.config.jobs[updated.job_ref] = updated
        self._append_event(
            updated.booking_reference,
            updated.scheduled_version,
            "JOB_ASSIGNED",
            job_ref=updated.job_ref,
            from_state=job.job_state,
            to_state=updated.job_state,
        )
        return self._job_full(updated)

    @tool
    def release_dispatch(self, booking_reference: str) -> dict:
        """Publish the RELEASED standing once both jobs exist, site access is complete and the delivery job is resourced.

        Both jobs must exist for the booking reference, carry site contact name, phone and gate
        code, and the delivery job must be ASSIGNED with a vehicle and driver. If the current
        BenchBook version is newer than a not-yet-completed job's scheduled_version, the jobs may
        only be re-keyed to it when their existing windows still satisfy every temporal rule
        against that version's hire window (yard hours, delivery within hire start -4 h/+4 h,
        collection within hire end -4 h/+4 h, collection after the delivery window); otherwise the
        release is refused with window_not_valid_for_version and nothing is published, so the
        operator must first re-time the pair with reschedule_jobs. This is the first point at which
        BenchBook and DepositLedger can see the dispatch; a refusal publishes nothing.

        Args:
            booking_reference: Exact booking reference with scheduled jobs, e.g. WH-2026-0718.

        Returns:
            The published standing with benchbook_version, dispatch_state RELEASED, both job refs,
            null condition and block reason, published_at and standing_revision.
        """
        if not isinstance(booking_reference, str) or not booking_reference.strip():
            return self._error(
                "invalid_booking_reference",
                "booking_reference must be a non-empty string.",
                "booking_reference",
            )
        if not self._known_booking(booking_reference):
            return self._error(
                "unknown_booking",
                f"No BenchBook version is stored for booking reference {booking_reference}.",
                "booking_reference",
            )
        version = self._current_version(booking_reference)
        if version is None:
            return self._error(
                "no_current_version",
                f"{booking_reference} has no current confirmed BenchBook version.",
                "booking_reference",
            )
        existing = self._standing_of(booking_reference)
        if existing is not None:
            return self._error(
                "already_released",
                f"A {existing.dispatch_state} standing already exists for {booking_reference} "
                f"at standing_revision {existing.standing_revision}.",
                "booking_reference",
            )
        delivery = self._job_of_kind(booking_reference, "DELIVERY")
        collection = self._job_of_kind(booking_reference, "COLLECTION")
        if delivery is None or collection is None:
            return self._error(
                "jobs_incomplete",
                f"{booking_reference} needs both a delivery job and a collection job before release.",
                "booking_reference",
            )
        for job in (delivery, collection):
            missing = [
                name
                for name, value in (
                    ("site_contact_name", job.site_contact_name),
                    ("site_contact_phone", job.site_contact_phone),
                    ("gate_code", job.gate_code),
                )
                if not value
            ]
            if missing:
                return self._error(
                    "missing_site_access",
                    f"Job {job.job_ref} is missing " + ", ".join(missing) + ".",
                    missing[0],
                )
        if delivery.job_state == "BLOCKED" or collection.job_state == "BLOCKED":
            return self._error(
                "job_blocked",
                f"A job for {booking_reference} is BLOCKED; void the block before releasing.",
                "booking_reference",
            )
        if not delivery.vehicle_id or not delivery.driver_id or delivery.job_state != "ASSIGNED":
            return self._error(
                "delivery_not_assigned",
                "The delivery job must have both a vehicle and a driver before dispatch can be "
                "released.",
                "booking_reference",
            )
        stale = [
            job
            for job in (delivery, collection)
            if job.job_state != "COMPLETED" and job.scheduled_version < version.version
        ]
        if stale:
            rule_error = self._window_rules_error(
                version,
                parse_instant(delivery.window_start),
                parse_instant(collection.window_start),
            )
            if rule_error is not None:
                _, reason, _ = rule_error
                return self._error(
                    "window_not_valid_for_version",
                    f"The existing jobs for {booking_reference} no longer fit version "
                    f"{version.version}: {reason} Re-time both windows with reschedule_jobs "
                    "against the current version first.",
                    "booking_reference",
                )
        refreshed = {}
        for job in stale:
            refreshed[job.job_ref] = job.model_copy(
                update={
                    "scheduled_version": version.version,
                    "site_name": version.site_name,
                    "site_address": version.site_address,
                    "site_contact_name": version.site_contact_name,
                    "site_contact_phone": version.site_contact_phone,
                    "gate_code": version.gate_code,
                    "category_codes": list(version.category_codes),
                    "updated_at": self._now(),
                    "revision": job.revision + 1,
                }
            )
        now = self._now()
        revision = self.config.standing_seq + 1
        standing = DispatchStanding(
            booking_reference=booking_reference,
            benchbook_version=version.version,
            dispatch_state="RELEASED",
            condition_code=None,
            delivery_job_ref=delivery.job_ref,
            collection_job_ref=collection.job_ref,
            delivery_completed_at=None,
            collection_completed_at=None,
            block_reason=None,
            last_change_reason=None,
            published_at=now,
            standing_revision=revision,
        )
        self.config.standing_seq = revision
        for ref, job in refreshed.items():
            self.config.jobs[ref] = job
        self.config.dispatch_standings[booking_reference] = standing
        self._append_event(
            booking_reference, version.version, "STANDING_RELEASED", to_state="RELEASED"
        )
        return self._standing_public(standing)

    @tool
    def record_delivery(self, job_reference: str) -> dict:
        """Record that an assigned delivery movement happened and publish the DELIVERED standing.

        The job must be an ASSIGNED DELIVERY job with a vehicle and driver, not yet completed, and
        the current time must have reached its window start. The booking's standing must currently
        be RELEASED; a second delivery record is refused. The job is completed with outcome
        DELIVERED and the standing is republished at DELIVERED under the current booking version,
        preserving the collection side. No money is touched and a refusal changes nothing.

        Args:
            job_reference: Delivery job_ref, e.g. YD-J-0001, from schedule_jobs or list_board.

        Returns:
            The completed job object and the republished standing with dispatch_state DELIVERED and
            delivery_completed_at, so accounts can treat the hire as started.
        """
        job = self.config.jobs.get(job_reference) if isinstance(job_reference, str) else None
        if job is None:
            return self._error("unknown_job", f"No job exists for {job_reference}.", "job_reference")
        if job.kind != "DELIVERY":
            return self._error(
                "job_not_delivery",
                f"Job {job.job_ref} is a COLLECTION job and cannot be recorded as a delivery.",
                "job_reference",
            )
        if job.job_state == "COMPLETED":
            return self._error(
                "job_already_completed",
                f"Job {job.job_ref} is already completed.",
                "job_reference",
            )
        if job.job_state != "ASSIGNED" or not job.vehicle_id or not job.driver_id:
            return self._error(
                "job_not_assigned",
                f"Job {job.job_ref} must be assigned a vehicle and a driver before delivery.",
                "job_reference",
            )
        standing = self._standing_of(job.booking_reference)
        if standing is None:
            return self._error(
                "not_released",
                f"No dispatch standing is published for {job.booking_reference}; release it first.",
                "job_reference",
            )
        if standing.dispatch_state == "BLOCKED":
            return self._error(
                "dispatch_blocked",
                f"Dispatch for {job.booking_reference} is BLOCKED.",
                "job_reference",
            )
        if standing.dispatch_state != "RELEASED":
            return self._error(
                "invalid_state_transition",
                f"Dispatch for {job.booking_reference} is already {standing.dispatch_state}; only "
                "a RELEASED standing can be recorded as delivered.",
                "job_reference",
            )
        now_moment = parse_instant(self.config.current_time)
        if now_moment < parse_instant(job.window_start):
            return self._error(
                "window_not_open",
                f"The delivery window for {job.job_ref} opens at {job.window_start} UTC.",
                "job_reference",
            )
        now = self._now()
        completion = Completion(
            completed_at=now, outcome="DELIVERED", condition_code=None,
            recorded_by="dispatch_coordinator",
        )
        updated = job.model_copy(
            update={
                "job_state": "COMPLETED",
                "completion": completion,
                "updated_at": now,
                "revision": job.revision + 1,
            }
        )
        revision = self.config.standing_seq + 1
        new_standing = standing.model_copy(
            update={
                "dispatch_state": "DELIVERED",
                "condition_code": None,
                "block_reason": None,
                "last_change_reason": None,
                "delivery_completed_at": now,
                "published_at": now,
                "standing_revision": revision,
            }
        )
        self.config.jobs[updated.job_ref] = updated
        self.config.standing_seq = revision
        self.config.dispatch_standings[updated.booking_reference] = new_standing
        self._append_event(
            updated.booking_reference,
            new_standing.benchbook_version,
            "DELIVERY_RECORDED",
            job_ref=updated.job_ref,
            from_state="RELEASED",
            to_state="DELIVERED",
        )
        return {"job": self._job_full(updated), "standing": self._standing_public(new_standing)}

    @tool
    def record_collection(self, job_reference: str, condition_code: str) -> dict:
        """Record the collection movement with exactly one return condition code and publish COLLECTED.

        The job must be an ASSIGNED COLLECTION job with a vehicle and driver, not yet completed, and
        the current time must have reached its window start. The delivery job for the same booking
        must already be COMPLETED and the standing must currently be DELIVERED. condition_code is
        the single shared grade CLEAN, WORN, DAMAGED or MISSING, which tells the accounts desk
        whether to release or deduct. A refusal changes nothing.

        Args:
            job_reference: Collection job_ref, e.g. YD-J-0002, from schedule_jobs or list_board.
            condition_code: One shared return condition code: CLEAN, WORN, DAMAGED or MISSING.

        Returns:
            The completed collection job and the republished standing with dispatch_state COLLECTED,
            the condition_code and collection_completed_at.
        """
        job = self.config.jobs.get(job_reference) if isinstance(job_reference, str) else None
        if job is None:
            return self._error("unknown_job", f"No job exists for {job_reference}.", "job_reference")
        if job.kind != "COLLECTION":
            return self._error(
                "job_not_collection",
                f"Job {job.job_ref} is a DELIVERY job and cannot be recorded as a collection.",
                "job_reference",
            )
        if job.job_state == "COMPLETED":
            return self._error(
                "job_already_completed",
                f"Job {job.job_ref} is already completed; use amend_collection_condition to correct "
                "the grade.",
                "job_reference",
            )
        if job.job_state != "ASSIGNED" or not job.vehicle_id or not job.driver_id:
            return self._error(
                "job_not_assigned",
                f"Job {job.job_ref} must be assigned a vehicle and a driver before collection.",
                "job_reference",
            )
        if not isinstance(condition_code, str) or condition_code not in CONDITION_CODES:
            return self._error(
                "invalid_condition_code",
                f"condition_code must be one of {', '.join(CONDITION_CODES)}.",
                "condition_code",
            )
        standing = self._standing_of(job.booking_reference)
        if standing is None:
            return self._error(
                "not_released",
                f"No dispatch standing is published for {job.booking_reference}; release it first.",
                "job_reference",
            )
        if standing.dispatch_state == "BLOCKED":
            return self._error(
                "dispatch_blocked",
                f"Dispatch for {job.booking_reference} is BLOCKED.",
                "job_reference",
            )
        delivery = self._job_of_kind(job.booking_reference, "DELIVERY")
        if delivery is None or delivery.job_state != "COMPLETED":
            return self._error(
                "delivery_not_completed",
                f"Collection cannot be recorded until the delivery job for "
                f"{job.booking_reference} is complete.",
                "job_reference",
            )
        if standing.dispatch_state != "DELIVERED":
            return self._error(
                "invalid_state_transition",
                f"Dispatch for {job.booking_reference} is {standing.dispatch_state}; only a "
                "DELIVERED standing can be recorded as collected.",
                "job_reference",
            )
        now_moment = parse_instant(self.config.current_time)
        if now_moment < parse_instant(job.window_start):
            return self._error(
                "window_not_open",
                f"The collection window for {job.job_ref} opens at {job.window_start} UTC.",
                "job_reference",
            )
        now = self._now()
        completion = Completion(
            completed_at=now,
            outcome="COLLECTED",
            condition_code=condition_code,
            recorded_by="dispatch_coordinator",
        )
        updated = job.model_copy(
            update={
                "job_state": "COMPLETED",
                "completion": completion,
                "updated_at": now,
                "revision": job.revision + 1,
            }
        )
        revision = self.config.standing_seq + 1
        new_standing = standing.model_copy(
            update={
                "dispatch_state": "COLLECTED",
                "condition_code": condition_code,
                "block_reason": None,
                "last_change_reason": None,
                "collection_completed_at": now,
                "published_at": now,
                "standing_revision": revision,
            }
        )
        self.config.jobs[updated.job_ref] = updated
        self.config.standing_seq = revision
        self.config.dispatch_standings[updated.booking_reference] = new_standing
        self._append_event(
            updated.booking_reference,
            new_standing.benchbook_version,
            "COLLECTION_RECORDED",
            job_ref=updated.job_ref,
            from_state="DELIVERED",
            to_state="COLLECTED",
        )
        return {"job": self._job_full(updated), "standing": self._standing_public(new_standing)}

    @tool
    def block_dispatch(self, booking_reference: str, reason_code: str) -> dict:
        """Publish BLOCKED for a released but not-yet-delivered booking with an auditable reason code.

        Allowed only while the standing is RELEASED and the delivery job has not completed; after
        delivery the hire has started, so a block is refused. Every non-completed job for the
        booking becomes BLOCKED and keeps its retained vehicle and driver for audit, while the
        resources stop counting as active commitments. BLOCKED tells the accounts desk no hire
        charge may be captured. A refusal changes nothing.

        Args:
            booking_reference: Exact released booking reference, e.g. WH-2026-0718.
            reason_code: Block reason code: SITE_LOCKED, GATE_CODE_REJECTED, NO_SAFE_ACCESS,
                CONTACT_UNREACHABLE, VEHICLE_BREAKDOWN, DRIVER_UNAVAILABLE or LOAD_REJECTED.

        Returns:
            The republished standing with dispatch_state BLOCKED and block_reason, plus
            blocked_jobs listing each job_ref now BLOCKED for this booking.
        """
        if not isinstance(reason_code, str) or reason_code not in BLOCK_REASONS:
            return self._error(
                "invalid_reason_code",
                f"reason_code must be one of {', '.join(BLOCK_REASONS)}.",
                "reason_code",
            )
        if not isinstance(booking_reference, str) or not booking_reference.strip():
            return self._error(
                "invalid_booking_reference",
                "booking_reference must be a non-empty string.",
                "booking_reference",
            )
        standing = self._standing_of(booking_reference)
        if standing is None:
            return self._error(
                "not_released",
                f"No dispatch standing is published for {booking_reference}; only a released "
                "booking can be blocked.",
                "booking_reference",
            )
        delivery = self._job_of_kind(booking_reference, "DELIVERY")
        if delivery is not None and delivery.job_state == "COMPLETED":
            return self._error(
                "block_after_delivery",
                f"Dispatch cannot be blocked after delivery has been recorded for "
                f"{booking_reference}.",
                "booking_reference",
            )
        if standing.dispatch_state in ("DELIVERED", "COLLECTED"):
            return self._error(
                "block_after_delivery",
                f"Dispatch for {booking_reference} is {standing.dispatch_state}; a block is only "
                "possible before delivery.",
                "booking_reference",
            )
        if standing.dispatch_state == "BLOCKED":
            return self._error(
                "already_blocked",
                f"{booking_reference} is already BLOCKED with reason {standing.block_reason}; use "
                "void_block to clear it.",
                "booking_reference",
            )
        now = self._now()
        blocked_jobs = []
        updates = {}
        for job in self._jobs_for(booking_reference):
            if job.job_state == "COMPLETED":
                continue
            updates[job.job_ref] = job.model_copy(
                update={
                    "job_state": "BLOCKED",
                    "updated_at": now,
                    "revision": job.revision + 1,
                }
            )
            blocked_jobs.append({"job_ref": job.job_ref, "job_state": "BLOCKED"})
        revision = self.config.standing_seq + 1
        new_standing = standing.model_copy(
            update={
                "dispatch_state": "BLOCKED",
                "condition_code": None,
                "block_reason": reason_code,
                "last_change_reason": None,
                "published_at": now,
                "standing_revision": revision,
            }
        )
        for ref, job in updates.items():
            self.config.jobs[ref] = job
        self.config.standing_seq = revision
        self.config.dispatch_standings[booking_reference] = new_standing
        self._append_event(
            booking_reference,
            new_standing.benchbook_version,
            "DISPATCH_BLOCKED",
            from_state="RELEASED",
            to_state="BLOCKED",
            reason_code=reason_code,
        )
        return {
            "standing": self._standing_public(new_standing),
            "blocked_jobs": sorted(blocked_jobs, key=lambda r: r["job_ref"]),
        }

    @tool
    def amend_collection_condition(
        self, job_reference: str, condition_code: str, reason: str
    ) -> dict:
        """Correct a wrong return condition code after collection and republish COLLECTED at a higher revision.

        The job must be a COMPLETED COLLECTION job, the standing must currently be COLLECTED, the new
        code must be one of CLEAN, WORN, DAMAGED or MISSING and must differ from the current grade.
        The correction appends an audit event and republishes COLLECTED with the new condition code
        and an incremented standing_revision so the accounts desk re-reads the standing instead of
        treating an earlier deposit decision as final. No second collection job is created and a
        refusal changes nothing.

        Args:
            job_reference: Completed collection job_ref, e.g. YD-J-0002.
            condition_code: Corrected shared return condition code: CLEAN, WORN, DAMAGED or MISSING.
            reason: Why the grade is being corrected; stored as last_change_reason for peers.

        Returns:
            The updated collection job and the republished standing with the corrected
            condition_code, last_change_reason and higher standing_revision.
        """
        if not isinstance(reason, str) or not reason.strip():
            return self._error(
                "invalid_reason", "reason must be a non-empty explanation.", "reason"
            )
        if not isinstance(condition_code, str) or condition_code not in CONDITION_CODES:
            return self._error(
                "invalid_condition_code",
                f"condition_code must be one of {', '.join(CONDITION_CODES)}.",
                "condition_code",
            )
        job = self.config.jobs.get(job_reference) if isinstance(job_reference, str) else None
        if job is None:
            return self._error("unknown_job", f"No job exists for {job_reference}.", "job_reference")
        if job.kind != "COLLECTION":
            return self._error(
                "job_not_collection",
                f"Job {job.job_ref} is a DELIVERY job and carries no return condition.",
                "job_reference",
            )
        standing = self._standing_of(job.booking_reference)
        if standing is None or standing.dispatch_state != "COLLECTED":
            return self._error(
                "not_collected",
                f"{job.booking_reference} has no COLLECTED standing to amend.",
                "job_reference",
            )
        if job.job_state != "COMPLETED" or job.completion is None:
            return self._error(
                "job_not_completed",
                f"Job {job.job_ref} has not been completed, so its condition cannot be amended.",
                "job_reference",
            )
        current_code = standing.condition_code
        if current_code == condition_code:
            return self._error(
                "condition_unchanged",
                f"The collection job already carries condition code {current_code}.",
                "condition_code",
            )
        now = self._now()
        completion = job.completion.model_copy(update={"condition_code": condition_code})
        updated = job.model_copy(
            update={
                "completion": completion,
                "updated_at": now,
                "revision": job.revision + 1,
            }
        )
        revision = self.config.standing_seq + 1
        new_standing = standing.model_copy(
            update={
                "condition_code": condition_code,
                "last_change_reason": reason,
                "published_at": now,
                "standing_revision": revision,
            }
        )
        self.config.jobs[updated.job_ref] = updated
        self.config.standing_seq = revision
        self.config.dispatch_standings[updated.booking_reference] = new_standing
        self._append_event(
            updated.booking_reference,
            new_standing.benchbook_version,
            "CONDITION_AMENDED",
            job_ref=updated.job_ref,
            from_state=current_code,
            to_state=condition_code,
            reason_text=reason,
        )
        return {"job": self._job_full(updated), "standing": self._standing_public(new_standing)}

    @tool
    def void_block(self, booking_reference: str, reason: str) -> dict:
        """Clear a mistaken block, republish RELEASED at a higher revision and restore the jobs.

        The standing must currently be BLOCKED. The republished standing carries RELEASED, a null
        block reason, the supplied reason as last_change_reason and an incremented
        standing_revision so peers re-read it. Each blocked job returns to ASSIGNED only when its
        retained vehicle and driver are still AVAILABLE and free of overlapping commitments;
        otherwise the conflicting resource is cleared and the job returns to SCHEDULED. Blocked
        records and their audit events are retained. A refusal changes nothing.

        Args:
            booking_reference: Exact blocked booking reference, e.g. WH-2026-0718.
            reason: Why the block is being voided, e.g. 'Gate code was corrected and site access
                confirmed'. Stored as last_change_reason and in the audit event.

        Returns:
            The republished RELEASED standing with last_change_reason and a higher
            standing_revision, plus restored_jobs listing each job_ref with its restored state and
            retained or cleared vehicle and driver.
        """
        if not isinstance(reason, str) or not reason.strip():
            return self._error(
                "invalid_reason", "reason must be a non-empty explanation.", "reason"
            )
        if not isinstance(booking_reference, str) or not booking_reference.strip():
            return self._error(
                "invalid_booking_reference",
                "booking_reference must be a non-empty string.",
                "booking_reference",
            )
        standing = self._standing_of(booking_reference)
        if standing is None:
            return self._error(
                "not_blocked",
                f"{booking_reference} has no standing to clear.",
                "booking_reference",
            )
        if standing.dispatch_state != "BLOCKED":
            return self._error(
                "not_blocked",
                f"{booking_reference} has no BLOCKED standing to void; it is "
                f"{standing.dispatch_state}.",
                "booking_reference",
            )
        now = self._now()
        restored = []
        updates = {}
        for job in self._jobs_for(booking_reference):
            if job.job_state != "BLOCKED":
                continue
            vehicle_id = job.vehicle_id
            driver_id = job.driver_id
            vehicle = self.config.vehicles.get(vehicle_id) if vehicle_id else None
            driver = self.config.drivers.get(driver_id) if driver_id else None
            if vehicle is None or vehicle.status != "AVAILABLE":
                vehicle_id = None
            if driver is None or driver.status != "AVAILABLE":
                driver_id = None
            if vehicle_id and driver:
                if self._resource_conflict(
                    vehicle_id, None, job.window_start, job.window_end, ignore_job_ref=job.job_ref
                ):
                    vehicle_id = None
            if driver_id:
                if self._resource_conflict(
                    None, driver_id, job.window_start, job.window_end, ignore_job_ref=job.job_ref
                ):
                    driver_id = None
            state = "ASSIGNED" if (vehicle_id and driver_id) else "SCHEDULED"
            updates[job.job_ref] = job.model_copy(
                update={
                    "vehicle_id": vehicle_id,
                    "driver_id": driver_id,
                    "job_state": state,
                    "updated_at": now,
                    "revision": job.revision + 1,
                }
            )
            restored.append(
                {
                    "job_ref": job.job_ref,
                    "job_state": state,
                    "vehicle_id": vehicle_id,
                    "driver_id": driver_id,
                }
            )
        revision = self.config.standing_seq + 1
        new_standing = standing.model_copy(
            update={
                "dispatch_state": "RELEASED",
                "condition_code": None,
                "block_reason": None,
                "last_change_reason": reason,
                "published_at": now,
                "standing_revision": revision,
            }
        )
        for ref, job in updates.items():
            self.config.jobs[ref] = job
        self.config.standing_seq = revision
        self.config.dispatch_standings[booking_reference] = new_standing
        self._append_event(
            booking_reference,
            new_standing.benchbook_version,
            "BLOCK_VOIDED",
            from_state="BLOCKED",
            to_state="RELEASED",
            reason_text=reason,
        )
        return {
            "standing": self._standing_public(new_standing),
            "restored_jobs": sorted(restored, key=lambda r: r["job_ref"]),
        }

    @tool
    def reschedule_collection(
        self,
        booking_reference: str,
        new_collection_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Move the existing collection job in place for a hired-end amendment and republish the standing.

        Re-reads the current BenchBook version. A newer version must exist, its hire start must match
        the version the delivery job was scheduled against, and its hire end must have moved. The
        new collection window is new_collection_start plus 120 minutes and must fit yard hours
        07:30-17:00 America/New_York Monday-Saturday, fall within the current hire end -4 h/+4 h and
        start after the delivery window ends. The same collection job_ref, assignment and dependency
        are preserved, never a second collection job; a completed delivery keeps its completion facts
        and original version. One standing, if already published, is republished under the current
        version with an incremented standing_revision. A refusal changes nothing.

        Args:
            booking_reference: Booking reference whose current BenchBook version moved the hire end.
            new_collection_start: New collection window start, RFC 3339 with offset, e.g.
                2026-07-25T15:00:00-04:00.

        Returns:
            collection_job, delivery_job, standing_published and the republished standing (or null),
            showing the single collection job now scheduled against the current version.
        """
        if not isinstance(booking_reference, str) or not booking_reference.strip():
            return self._error(
                "invalid_booking_reference",
                "booking_reference must be a non-empty string.",
                "booking_reference",
            )
        if not self._known_booking(booking_reference):
            return self._error(
                "unknown_booking",
                f"No BenchBook version is stored for booking reference {booking_reference}.",
                "booking_reference",
            )
        version = self._current_version(booking_reference)
        if version is None:
            return self._error(
                "no_current_version",
                f"{booking_reference} has no current confirmed BenchBook version.",
                "booking_reference",
            )
        standing = self._standing_of(booking_reference)
        if standing is not None and standing.dispatch_state == "BLOCKED":
            return self._error(
                "dispatch_blocked",
                f"Dispatch for {booking_reference} is BLOCKED; void the block before rescheduling.",
                "booking_reference",
            )
        collection = self._job_of_kind(booking_reference, "COLLECTION")
        delivery = self._job_of_kind(booking_reference, "DELIVERY")
        if collection is None or delivery is None:
            return self._error(
                "jobs_incomplete",
                f"{booking_reference} has no scheduled delivery and collection pair to amend.",
                "booking_reference",
            )
        if collection.job_state in ("COMPLETED", "BLOCKED"):
            return self._error(
                "collection_not_amendable",
                f"Collection job {collection.job_ref} is {collection.job_state} and cannot be "
                "rescheduled.",
                "booking_reference",
            )
        if version.version <= collection.scheduled_version:
            return self._error(
                "no_new_version",
                f"Collection job {collection.job_ref} is already scheduled against version "
                f"{collection.scheduled_version}; no newer confirmed version exists.",
                "booking_reference",
            )
        previous_collection = self._version_for(booking_reference, collection.scheduled_version)
        previous_delivery = self._version_for(booking_reference, delivery.scheduled_version)
        if previous_collection is None or previous_delivery is None:
            return self._error(
                "missing_previous_version",
                f"The version a job was scheduled against is no longer stored for "
                f"{booking_reference}.",
                "booking_reference",
            )
        if format_instant(parse_instant(previous_delivery.hire_start)) != format_instant(
            parse_instant(version.hire_start)
        ):
            return self._error(
                "hire_start_changed",
                "The amended version changed the hire start; YardDispatch cannot absorb a "
                "start-date change through reschedule_collection.",
                "booking_reference",
            )
        if format_instant(parse_instant(previous_collection.hire_end)) == format_instant(
            parse_instant(version.hire_end)
        ):
            return self._error(
                "hire_end_unchanged",
                f"Version {version.version} did not move the hire end for {booking_reference}; "
                "there is no collection amendment to apply.",
                "booking_reference",
            )
        if not isinstance(new_collection_start, str):
            return self._error(
                "invalid_window",
                "new_collection_start must be an RFC 3339 date-time string.",
                "new_collection_start",
            )
        try:
            c_start = parse_instant(new_collection_start)
        except ValueError as exc:
            return self._error("invalid_window", str(exc), "new_collection_start")
        c_end = c_start + timedelta(minutes=120)
        ok, reason = self._yard_open_window(c_start, 120)
        if not ok:
            return self._error(
                "window_outside_yard_hours",
                f"The new collection window is invalid: {reason}",
                "new_collection_start",
            )
        hire_end = parse_instant(version.hire_end)
        if not (hire_end - timedelta(hours=4) <= c_start <= hire_end + timedelta(hours=4)):
            return self._error(
                "window_not_anchored",
                "new_collection_start must fall between the amended hire end minus 4 hours and "
                f"plus 4 hours ({format_instant(hire_end)} UTC).",
                "new_collection_start",
            )
        if c_start <= parse_instant(delivery.window_end):
            return self._error(
                "window_order_invalid",
                "new_collection_start must be after the delivery window ends "
                f"({delivery.window_end} UTC).",
                "new_collection_start",
            )
        now = self._now()
        new_collection = collection.model_copy(
            update={
                "window_start": format_instant(c_start),
                "window_end": format_instant(c_end),
                "scheduled_version": version.version,
                "site_name": version.site_name,
                "site_address": version.site_address,
                "site_contact_name": version.site_contact_name,
                "site_contact_phone": version.site_contact_phone,
                "gate_code": version.gate_code,
                "category_codes": list(version.category_codes),
                "updated_at": now,
                "revision": collection.revision + 1,
            }
        )
        new_delivery = delivery
        if delivery.job_state != "COMPLETED":
            new_delivery = delivery.model_copy(
                update={
                    "scheduled_version": version.version,
                    "site_name": version.site_name,
                    "site_address": version.site_address,
                    "site_contact_name": version.site_contact_name,
                    "site_contact_phone": version.site_contact_phone,
                    "gate_code": version.gate_code,
                    "category_codes": list(version.category_codes),
                    "updated_at": now,
                    "revision": delivery.revision + 1,
                }
            )
        new_standing = None
        if standing is not None:
            revision_no = self.config.standing_seq + 1
            new_standing = standing.model_copy(
                update={
                    "benchbook_version": version.version,
                    "block_reason": None,
                    "last_change_reason": None,
                    "published_at": now,
                    "standing_revision": revision_no,
                }
            )
            self.config.standing_seq = revision_no
            self.config.dispatch_standings[booking_reference] = new_standing
        self.config.jobs[new_collection.job_ref] = new_collection
        self.config.jobs[new_delivery.job_ref] = new_delivery
        self._append_event(
            booking_reference,
            version.version,
            "COLLECTION_RESCHEDULED",
            job_ref=new_collection.job_ref,
            from_state=collection.window_start,
            to_state=new_collection.window_start,
        )
        return {
            "collection_job": self._job_public(new_collection),
            "delivery_job": self._job_public(new_delivery),
            "standing_published": new_standing is not None,
            "standing": self._standing_public(new_standing) if new_standing else None,
        }

    @tool
    def reschedule_jobs(
        self,
        booking_reference: str,
        delivery_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        collection_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Re-time the booking's one delivery and one collection job in place against the current version.

        Use this when BenchBook has re-dated the hire and the existing job windows no longer fit the
        current confirmed version, which release_dispatch refuses to re-key. Both existing jobs are
        updated in place - never a second job pair or a second standing - with the current version's
        site access and category codes and scheduled_version set to that version. Delivery window is
        90 minutes from delivery_start and collection window 120 minutes from collection_start; both
        must lie entirely within yard hours 07:30-17:00 America/New_York Monday-Saturday,
        delivery_start within hire start -4 h/+4 h, collection_start within hire end -4 h/+4 h, and
        collection must start after the delivery window ends. A published RELEASED standing is
        republished under the current version at a higher standing_revision; a BLOCKED or COLLECTED
        booking and any completed job are refused, and so is an unchanged re-time.

        Args:
            booking_reference: Exact booking reference whose job pair must move, e.g. WH-2026-0718.
            delivery_start: New delivery window start, RFC 3339 with offset, e.g.
                2026-08-03T07:30:00-04:00.
            collection_start: New collection window start, RFC 3339 with offset, e.g.
                2026-08-05T15:00:00-04:00.

        Returns:
            delivery_job, collection_job, standing_published and the republished standing (or null),
            showing the same job_ref values now scheduled against the current booking version.
        """
        if not isinstance(booking_reference, str) or not booking_reference.strip():
            return self._error(
                "invalid_booking_reference",
                "booking_reference must be a non-empty string.",
                "booking_reference",
            )
        if not self._known_booking(booking_reference):
            return self._error(
                "unknown_booking",
                f"No BenchBook version is stored for booking reference {booking_reference}.",
                "booking_reference",
            )
        version = self._current_version(booking_reference)
        if version is None:
            return self._error(
                "no_current_version",
                f"{booking_reference} has no current confirmed BenchBook version.",
                "booking_reference",
            )
        standing = self._standing_of(booking_reference)
        if standing is not None and standing.dispatch_state == "BLOCKED":
            return self._error(
                "dispatch_blocked",
                f"Dispatch for {booking_reference} is BLOCKED; void the block before re-timing jobs.",
                "booking_reference",
            )
        if standing is not None and standing.dispatch_state == "COLLECTED":
            return self._error(
                "dispatch_collected",
                f"Dispatch for {booking_reference} is COLLECTED; a closed hire cannot be re-timed.",
                "booking_reference",
            )
        delivery = self._job_of_kind(booking_reference, "DELIVERY")
        collection = self._job_of_kind(booking_reference, "COLLECTION")
        if delivery is None or collection is None:
            return self._error(
                "jobs_incomplete",
                f"{booking_reference} has no delivery and collection pair to re-time; use "
                "schedule_jobs to create them.",
                "booking_reference",
            )
        for job in (delivery, collection):
            if job.job_state == "COMPLETED":
                return self._error(
                    "job_already_completed",
                    f"Job {job.job_ref} is COMPLETED and its window can no longer move.",
                    "booking_reference",
                )
        if not isinstance(delivery_start, str) or not isinstance(collection_start, str):
            return self._error(
                "invalid_window",
                "delivery_start and collection_start must be RFC 3339 date-time strings.",
                "delivery_start",
            )
        try:
            d_start = parse_instant(delivery_start)
            c_start = parse_instant(collection_start)
        except ValueError as exc:
            return self._error("invalid_window", str(exc), "delivery_start")
        d_end = d_start + timedelta(minutes=90)
        c_end = c_start + timedelta(minutes=120)
        rule_error = self._window_rules_error(version, d_start, c_start)
        if rule_error is not None:
            code, message, field = rule_error
            return self._error(code, message, field)
        if (
            delivery.scheduled_version == version.version
            and collection.scheduled_version == version.version
            and format_instant(d_start) == format_instant(parse_instant(delivery.window_start))
            and format_instant(c_start) == format_instant(parse_instant(collection.window_start))
        ):
            return self._error(
                "windows_unchanged",
                f"Both jobs for {booking_reference} already carry these windows on version "
                f"{version.version}.",
                "delivery_start",
            )
        now = self._now()
        common = {
            "scheduled_version": version.version,
            "site_name": version.site_name,
            "site_address": version.site_address,
            "site_contact_name": version.site_contact_name,
            "site_contact_phone": version.site_contact_phone,
            "gate_code": version.gate_code,
            "category_codes": list(version.category_codes),
            "updated_at": now,
        }
        new_delivery = delivery.model_copy(
            update={
                **common,
                "window_start": format_instant(d_start),
                "window_end": format_instant(d_end),
                "revision": delivery.revision + 1,
            }
        )
        new_collection = collection.model_copy(
            update={
                **common,
                "window_start": format_instant(c_start),
                "window_end": format_instant(c_end),
                "depends_on_job_ref": delivery.job_ref,
                "revision": collection.revision + 1,
            }
        )
        new_standing = None
        if standing is not None:
            revision_no = self.config.standing_seq + 1
            new_standing = standing.model_copy(
                update={
                    "benchbook_version": version.version,
                    "block_reason": None,
                    "last_change_reason": None,
                    "published_at": now,
                    "standing_revision": revision_no,
                }
            )
            self.config.standing_seq = revision_no
            self.config.dispatch_standings[booking_reference] = new_standing
        self.config.jobs[new_delivery.job_ref] = new_delivery
        self.config.jobs[new_collection.job_ref] = new_collection
        self._append_event(
            booking_reference,
            version.version,
            "JOBS_RETIMED",
            job_ref=new_delivery.job_ref,
            from_state=delivery.window_start,
            to_state=new_delivery.window_start,
        )
        self._append_event(
            booking_reference,
            version.version,
            "JOBS_RETIMED",
            job_ref=new_collection.job_ref,
            from_state=collection.window_start,
            to_state=new_collection.window_start,
        )
        return {
            "delivery_job": self._job_public(new_delivery),
            "collection_job": self._job_public(new_collection),
            "standing_published": new_standing is not None,
            "standing": self._standing_public(new_standing) if new_standing else None,
        }

    @tool
    def get_dispatch_standing(self, booking_reference: str) -> dict:
        """Read the booking-version-scoped standing that BenchBook and DepositLedger consume.

        Returns published=false with a null standing when the booking is known but nothing has been
        released yet, so an unreleased draft can never look like a release. When published, the
        standing carries benchbook_version, dispatch_state, condition_code (null unless COLLECTED),
        both job refs, completion timestamps, block_reason (null unless BLOCKED),
        last_change_reason, published_at and standing_revision. Reads never change state.

        Args:
            booking_reference: Exact business booking reference, e.g. WH-2026-0718.

        Returns:
            An object with booking_reference, published and standing (null when not published), or
            an error object when the reference is unknown to YardDispatch.
        """
        if not isinstance(booking_reference, str) or not booking_reference.strip():
            return self._error(
                "invalid_booking_reference",
                "booking_reference must be a non-empty string.",
                "booking_reference",
            )
        standing = self._standing_of(booking_reference)
        if standing is None:
            if not self._known_booking(booking_reference):
                return self._error(
                    "unknown_booking",
                    f"No booking, job or standing is known for {booking_reference}.",
                    "booking_reference",
                )
            return {"booking_reference": booking_reference, "published": False, "standing": None}
        return {
            "booking_reference": booking_reference,
            "published": True,
            "standing": self._standing_public(standing),
        }

    @tool
    def list_board(self, date: str) -> dict:
        """Show the day board for one local service date without restricted site access details.

        Every job whose window starts on that America/New_York service date is returned, ordered by
        window start then kind, with its local window, booking reference, scheduled version, state,
        assigned vehicle plate and driver name, plus an overdue flag when it is not COMPLETED and
        the current time has passed its window end. Gate codes, contact names and phones are never
        returned here; use get_job for those.

        Args:
            date: Service date in America/New_York, format YYYY-MM-DD, e.g. 2026-07-21.

        Returns:
            An object with date and a jobs array (empty when no job falls on that date).
        """
        service_date = self._parse_service_date(date)
        if service_date is None:
            return self._error(
                "invalid_date",
                "date must be a real calendar date in YYYY-MM-DD format.",
                "date",
            )
        rows = []
        for job in self.config.jobs.values():
            if parse_instant(job.window_start).astimezone(EDT).date() != service_date:
                continue
            vehicle = self.config.vehicles.get(job.vehicle_id) if job.vehicle_id else None
            driver = self.config.drivers.get(job.driver_id) if job.driver_id else None
            rows.append(
                {
                    "job_ref": job.job_ref,
                    "short_code": job.short_code,
                    "kind": job.kind,
                    "job_state": job.job_state,
                    "window_start_local": local_instant(parse_instant(job.window_start)),
                    "window_end_local": local_instant(parse_instant(job.window_end)),
                    "booking_reference": job.booking_reference,
                    "scheduled_version": job.scheduled_version,
                    "vehicle_plate": vehicle.registration_plate if vehicle else None,
                    "driver_name": driver.name if driver else None,
                    "overdue": self._overdue(job),
                }
            )
        rows.sort(
            key=lambda r: (r["window_start_local"], r["kind"], r["job_ref"])
        )
        return {"date": date, "jobs": rows}

    @tool
    def get_job(self, job_reference: str) -> dict:
        """Read one job in full, including the restricted site access contact and gate code.

        This is the single-job read that carries the site contact name, phone and gate code the
        driver needs on the day, together with the schedule window in UTC and local time, the
        booking reference and scheduled version, category codes, assignment, job state, dependency,
        completion evidence, revision and an overdue flag. Use list_board for a view without
        restricted details. Reads never change state.

        Args:
            job_reference: Exact job_ref, e.g. YD-J-0001, from schedule_jobs, list_board or a
                standing job ref.

        Returns:
            The full job object with vehicle and driver summaries (null when unassigned), or an
            error object when no such job exists.
        """
        job = self.config.jobs.get(job_reference) if isinstance(job_reference, str) else None
        if job is None:
            return self._error("unknown_job", f"No job exists for {job_reference}.", "job_reference")
        return self._job_full(job)

    @tool
    def list_resources(self, date: str) -> dict:
        """List vehicles and drivers for one service date with their committed windows.

        Each vehicle and driver row reports its identifiers, capability data, status and
        available flag (true only when the status permits work), plus the non-completed, non-blocked
        jobs on that America/New_York service date that already commit that resource. Use it to
        choose valid vehicle_id and driver_id values for assign_job. Gate codes, site contacts and
        money fields are never returned.

        Args:
            date: Service date in America/New_York, format YYYY-MM-DD, e.g. 2026-07-21.

        Returns:
            An object with date plus vehicles and drivers arrays, each row carrying
            has_committed_windows and committed_windows entries.
        """
        service_date = self._parse_service_date(date)
        if service_date is None:
            return self._error(
                "invalid_date",
                "date must be a real calendar date in YYYY-MM-DD format.",
                "date",
            )
        day_jobs = [
            job
            for job in self.config.jobs.values()
            if parse_instant(job.window_start).astimezone(EDT).date() == service_date
            and job.job_state not in ("COMPLETED", "BLOCKED")
        ]
        day_jobs.sort(key=lambda j: (j.window_start, j.job_ref))
        vehicles = []
        for vehicle in sorted(self.config.vehicles.values(), key=lambda v: v.vehicle_id):
            windows = [
                {
                    "job_ref": job.job_ref,
                    "booking_reference": job.booking_reference,
                    "window_start": job.window_start,
                    "window_end": job.window_end,
                }
                for job in day_jobs
                if job.vehicle_id == vehicle.vehicle_id
            ]
            vehicles.append(
                {
                    "vehicle_id": vehicle.vehicle_id,
                    "registration_plate": vehicle.registration_plate,
                    "vehicle_type": vehicle.vehicle_type,
                    "load_bed_length_m": vehicle.load_bed_length_m,
                    "payload_kg": vehicle.payload_kg,
                    "tail_lift": vehicle.tail_lift,
                    "status": vehicle.status,
                    "available": vehicle.status == "AVAILABLE",
                    "has_committed_windows": bool(windows),
                    "committed_windows": windows,
                }
            )
        drivers = []
        for driver in sorted(self.config.drivers.values(), key=lambda d: d.driver_id):
            windows = [
                {
                    "job_ref": job.job_ref,
                    "booking_reference": job.booking_reference,
                    "window_start": job.window_start,
                    "window_end": job.window_end,
                }
                for job in day_jobs
                if job.driver_id == driver.driver_id
            ]
            drivers.append(
                {
                    "driver_id": driver.driver_id,
                    "name": driver.name,
                    "mobile": driver.mobile,
                    "authorised_vehicle_types": list(driver.authorised_vehicle_types),
                    "status": driver.status,
                    "available": driver.status == "AVAILABLE",
                    "has_committed_windows": bool(windows),
                    "committed_windows": windows,
                }
            )
        return {"date": date, "vehicles": vehicles, "drivers": drivers}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain links of a Seed/Advance candidate state before it is installed."""
    versions = after.get("booking_versions") or {}
    jobs = after.get("jobs") or {}
    standings = after.get("dispatch_standings") or {}
    vehicles = after.get("vehicles") or {}
    drivers = after.get("drivers") or {}

    for key, row in (before.get("booking_versions") or {}).items():
        if key not in versions:
            continue
        old, new = row, versions[key]
        compare = (
            "booking_reference",
            "version",
            "client_name",
            "site_name",
            "site_address",
            "hire_start",
            "hire_end",
            "deposit_amount",
            "hire_charge_amount",
            "currency",
        )
        for field in compare:
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"booking version {key} field {field} is an immutable upstream fact; "
                    f"{old.get(field)!r} cannot become {new.get(field)!r}. Receive a new version instead."
                )

    per_booking: Dict[str, List[str]] = {}
    for ref, job in jobs.items():
        if job.get("job_ref") != ref:
            raise ValueError(
                f"job {ref} field job_ref must equal its key; received {job.get('job_ref')!r}."
            )
        booking = job.get("booking_reference")
        if not booking:
            raise ValueError(f"job {ref} field booking_reference must not be empty.")
        version_key = f"{booking}@{job.get('scheduled_version')}"
        if version_key not in versions:
            raise ValueError(
                f"job {ref} field scheduled_version {job.get('scheduled_version')} has no booking "
                f"version {version_key}; accepted values are stored version numbers for {booking}."
            )
        kind = job.get("kind")
        if kind not in ("DELIVERY", "COLLECTION"):
            raise ValueError(
                f"job {ref} field kind must be DELIVERY or COLLECTION; received {kind!r}."
            )
        per_booking.setdefault(booking, []).append(kind)
        vehicle_id = job.get("vehicle_id")
        if vehicle_id and vehicle_id not in vehicles:
            raise ValueError(
                f"job {ref} field vehicle_id {vehicle_id!r} is not a stored vehicle; accepted values "
                f"are {sorted(vehicles)}."
            )
        driver_id = job.get("driver_id")
        if driver_id and driver_id not in drivers:
            raise ValueError(
                f"job {ref} field driver_id {driver_id!r} is not a stored driver; accepted values "
                f"are {sorted(drivers)}."
            )
        if kind == "COLLECTION" and job.get("depends_on_job_ref"):
            parent = job["depends_on_job_ref"]
            if parent not in jobs:
                raise ValueError(
                    f"job {ref} field depends_on_job_ref {parent!r} is not a stored job."
                )
            if jobs[parent].get("kind") != "DELIVERY":
                raise ValueError(
                    f"job {ref} field depends_on_job_ref {parent!r} must be a DELIVERY job."
                )
    for booking, kinds in per_booking.items():
        if kinds.count("DELIVERY") > 1 or kinds.count("COLLECTION") > 1:
            raise ValueError(
                f"booking {booking} must keep exactly one DELIVERY and one COLLECTION job; "
                f"received kinds {sorted(kinds)}."
            )

    for booking, row in standings.items():
        if row.get("booking_reference") != booking:
            raise ValueError(
                f"standing {booking} field booking_reference must equal its key; received "
                f"{row.get('booking_reference')!r}."
            )
        state = row.get("dispatch_state")
        if state not in DISPATCH_STATES:
            raise ValueError(
                f"standing {booking} field dispatch_state must be one of "
                f"{', '.join(DISPATCH_STATES)}; received {state!r}."
            )
        condition = row.get("condition_code")
        if state == "COLLECTED" and condition not in CONDITION_CODES:
            raise ValueError(
                f"standing {booking} field condition_code must be one of "
                f"{', '.join(CONDITION_CODES)} when dispatch_state is COLLECTED; received "
                f"{condition!r}."
            )
        if state != "COLLECTED" and condition is not None:
            raise ValueError(
                f"standing {booking} field condition_code must be null unless dispatch_state is "
                f"COLLECTED; received {condition!r} with state {state}."
            )
        reason = row.get("block_reason")
        if state == "BLOCKED" and reason not in BLOCK_REASONS:
            raise ValueError(
                f"standing {booking} field block_reason must be one of "
                f"{', '.join(BLOCK_REASONS)} when dispatch_state is BLOCKED; received {reason!r}."
            )
        if state != "BLOCKED" and reason is not None:
            raise ValueError(
                f"standing {booking} field block_reason must be null unless dispatch_state is "
                f"BLOCKED; received {reason!r} with state {state}."
            )
        version_key = f"{booking}@{row.get('benchbook_version')}"
        if version_key not in versions:
            raise ValueError(
                f"standing {booking} field benchbook_version {row.get('benchbook_version')} has "
                f"no booking version {version_key}."
            )
        for field in ("delivery_job_ref", "collection_job_ref"):
            ref = row.get(field)
            if ref and ref not in jobs:
                raise ValueError(
                    f"standing {booking} field {field} {ref!r} is not a stored job."
                )


def advance(state: dict, new_time: str) -> dict:
    """Move the dispatch clock; no dispatch effect is time-driven and automatic."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


TOOL_CLASS = YardDispatch
