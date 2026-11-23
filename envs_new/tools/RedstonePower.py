"""Redstone Power & Light locate-desk console (utility_code ELEC).

State module and agent tools for the electric member utility of the Redstone
County, Utah one-call ecosystem: it imports ELEC locate notifications routed by
RedstoneOneCall, schedules locating crews, records plant checks and exports
versioned positive responses.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------

NOTIFICATION_RE = re.compile(r"^NTF-(\d{4})-(\d{4})-ELEC$")
TICKET_RE = re.compile(r"^LOC-(\d{4})-(\d{4})$")
RESPONSE_RE = re.compile(r"^RSP-(\d{4})-(\d{4})-ELEC$")

RESPONSE_STATUSES = ("MARKED", "NO_CONFLICT", "DELAYED", "NOT_MARKED", "CANCELLED")


def _key(business_id: str, version: int) -> str:
    """Composite state key for one version of a versioned business record."""
    return "%s#%s" % (business_id, version)


def _err(code: str, message: str, field: str) -> dict:
    """Build the native error envelope."""
    return {"error": code, "message": message, "field": field}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _non_empty_str(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _parse_utc(value, field: str):
    """Parse an ISO 8601 UTC timestamp; returns (datetime|None, error|None)."""
    if not isinstance(value, str):
        return None, _err(
            "invalid_timestamp",
            "%s must be an ISO 8601 UTC timestamp string." % field,
            field,
        )
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None, _err(
            "invalid_timestamp",
            "%s must be an ISO 8601 UTC timestamp such as 2026-04-09T14:00:00Z." % field,
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        return None, _err(
            "invalid_timestamp",
            "%s must be timezone-aware UTC (suffix Z or +00:00)." % field,
            field,
        )
    return parsed.astimezone(timezone.utc), None


def _parse_date_value(value, field: str):
    """Parse a local YYYY-MM-DD calendar date; returns (date|None, error|None)."""
    if not isinstance(value, str):
        return None, _err("invalid_date", "%s must be a YYYY-MM-DD date string." % field, field)
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date(), None
    except ValueError:
        return None, _err(
            "invalid_date",
            "%s must be a valid YYYY-MM-DD local calendar date; received %r." % (field, value),
            field,
        )


def _nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> int:
    first = date(year, month, 1)
    delta = (weekday - first.weekday()) % 7
    return 1 + delta + 7 * (n - 1)


try:  # pragma: no cover - depends on tzdata availability
    from zoneinfo import ZoneInfo

    DENVER_TZ = ZoneInfo("America/Denver")
except Exception:  # pragma: no cover
    DENVER_TZ = None


def _denver_date(dt_utc: datetime) -> date:
    """Local America/Denver calendar date for an aware UTC instant."""
    if DENVER_TZ is not None:
        return dt_utc.astimezone(DENVER_TZ).date()
    year = dt_utc.year
    dst_start = datetime(year, 3, _nth_weekday_of_month(year, 3, 6, 2), 9, 0)
    dst_end = datetime(year, 11, _nth_weekday_of_month(year, 11, 6, 1), 9, 0)
    naive = dt_utc.replace(tzinfo=None)
    offset_hours = -6 if dst_start <= naive < dst_end else -7
    return (naive + timedelta(hours=offset_hours)).date()


def _row_num(row_id: str) -> int:
    """Numeric suffix of a local record id such as PC-0007 or ASN-0003."""
    try:
        return int(str(row_id).split("-")[-1])
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------------------
# Entity models
# ---------------------------------------------------------------------------


class ReceivedLocateNotification(BaseModel):
    """One verbatim ELEC notification version routed by RedstoneOneCall."""

    notification_id: str = Field(
        default="",
        description="Business ID NTF-YYYY-NNNN-ELEC; with the version it identifies one received notice.",
    )
    notification_version: int = Field(
        default=1, ge=1, description="Positive integer version; highest received version is current."
    )
    ticket_id: str = Field(
        default="", description="Business ticket ID LOC-YYYY-NNNN matching notification_id's year and number."
    )
    ticket_version: int = Field(
        default=1, ge=1, description="Positive integer paired ticket version."
    )
    request_type: Literal["NEW", "REVISION", "CANCELLATION"] = Field(
        default="NEW", description="NEW for the first version, then REVISION or CANCELLATION."
    )
    utility_code: Literal["ELEC"] = Field(
        default="ELEC", description="Literal ELEC; GAS and WATER notices are refused on import."
    )
    site_address: str = Field(default="", description="Free-text address preserved verbatim.")
    county: Literal["Redstone County"] = Field(
        default="Redstone County", description="Literal Redstone County."
    )
    work_type: Literal[
        "WATER_LINE_REPAIR",
        "FIBER_CONDUIT_INSTALL",
        "GAS_SERVICE_REPLACEMENT",
        "ROAD_REPAIR",
        "OTHER",
    ] = Field(default="OTHER", description="Excavation work type supplied by the center.")
    dig_start_date: str = Field(default="2026-01-01", description="Local YYYY-MM-DD excavation start date.")
    dig_duration_days: int = Field(
        default=1, ge=1, description="Integer calendar-day count of the work window, at least 1."
    )
    dig_area_description: str = Field(default="", description="Free-text proposed excavation area.")
    contact_name: str = Field(default="", description="Excavator contact name.")
    contact_phone: str = Field(default="", description="Excavator contact phone.")
    issued_at: str = Field(default="", description="ISO 8601 UTC center issue timestamp, stored verbatim.")
    must_be_located_by: str = Field(
        default="2026-01-01", description="Center-computed local YYYY-MM-DD locate deadline, stored as received."
    )
    priority: Literal["NORMAL", "EMERGENCY"] = Field(
        default="NORMAL", description="Notification priority supplied by the center."
    )
    remarks: Optional[str] = Field(default=None, description="Center remarks string or null.")
    status: Literal["SENT", "CANCELLED"] = Field(
        default="SENT", description="SENT or CANCELLED; CANCELLED is terminal for that version."
    )


class LocateCrew(BaseModel):
    """Local reference roster of locating crews."""

    crew_id: str = Field(default="", description="Local crew identifier used by schedule_locate_crew.")
    crew_name: str = Field(default="", description="Crew display name, for example Crew 2.")
    lead_name: str = Field(default="", description="Crew lead name, for example R. Singh.")
    coverage_area: str = Field(default="", description="Free-text home zone or coverage area.")
    active: bool = Field(default=True, description="Whether the crew may be assigned; inactive crews are refused.")


class LocateAssignment(BaseModel):
    """The desk's local scheduling record for one received notification version."""

    assignment_id: str = Field(default="", description="Local identifier such as ASN-0001, preserved across reassignment.")
    notification_id: str = Field(default="", description="The received notification_id being scheduled.")
    notification_version: int = Field(default=1, ge=1, description="The exact notification version being scheduled.")
    crew_id: str = Field(default="", description="Assigned LocateCrew.crew_id.")
    planned_locate_date: str = Field(
        default="2026-01-01", description="Local YYYY-MM-DD planned locate date, on or after issued_at's Denver date."
    )


class PlantCheck(BaseModel):
    """Local plant-review evidence gating MARKED and NO_CONFLICT responses."""

    check_id: str = Field(default="", description="Local identifier such as PC-0001; highest check_id is current.")
    notification_id: str = Field(default="", description="The received notification_id reviewed.")
    notification_version: int = Field(default=1, ge=1, description="The exact notification version reviewed.")
    determination: Literal["FACILITY_PRESENT", "NO_FACILITY", "NOT_DETERMINABLE"] = Field(
        default="NOT_DETERMINABLE", description="Plant-review determination for the described dig area."
    )
    plant_record_ids: List[str] = Field(
        default_factory=list, description="Reviewed ElectricPlantRecord.plant_id values; non-empty for FACILITY_PRESENT."
    )
    reviewer: str = Field(default="", description="Person or crew that performed the plant review.")
    checked_at: str = Field(default="", description="ISO 8601 UTC timestamp set to current_time when recorded.")


class ElectricPlantRecord(BaseModel):
    """One buried electric plant reference record for human review."""

    plant_id: str = Field(default="", description="Local plant asset identifier cited in PlantCheck.plant_record_ids.")
    facility_type: Literal[
        "PRIMARY_DUCT_BANK",
        "PAD_MOUNTED_TRANSFORMER",
        "SERVICE_LATERAL",
        "STREETLIGHT_CIRCUIT",
        "OTHER",
    ] = Field(default="OTHER", description="Kind of buried electric plant.")
    voltage_class: str = Field(default="", description="Free-text voltage class, for example 12 kV or 240 V.")
    street_reference: str = Field(default="", description="Free-text street or block reference.")
    location_note: str = Field(default="", description="Free-text descriptive location note.")
    status: Literal["IN_SERVICE", "ABANDONED"] = Field(
        default="IN_SERVICE", description="IN_SERVICE or ABANDONED."
    )


class PositiveResponse(BaseModel):
    """One version of a utility-owned positive response (or an unsent draft)."""

    response_id: str = Field(default="", description="RSP-YYYY-NNNN-ELEC derived from the notification_id.")
    response_version: int = Field(default=1, ge=1, description="Positive integer version; drafts are edited in place.")
    notification_id: str = Field(default="", description="The notification_id this response is bound to.")
    notification_version: int = Field(default=1, ge=1, description="The exact notification version asserted.")
    ticket_id: str = Field(default="", description="The ticket_id paired with the notification version.")
    ticket_version: int = Field(default=1, ge=1, description="The ticket_version paired with the notification version.")
    utility_code: Literal["ELEC"] = Field(default="ELEC", description="Literal ELEC.")
    status: Literal["MARKED", "NO_CONFLICT", "DELAYED", "NOT_MARKED", "CANCELLED"] = Field(
        default="MARKED", description="Positive-response status."
    )
    completed_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC completion or determination timestamp; null for DELAYED and CANCELLED."
    )
    expected_completion_date: Optional[str] = Field(
        default=None, description="Local YYYY-MM-DD expected completion date; non-null only for DELAYED."
    )
    marked_by: Optional[str] = Field(default=None, description="String naming the marking crew/person; required for MARKED.")
    remarks: Optional[str] = Field(default=None, description="Remarks string or null.")
    responded_at: Optional[str] = Field(default=None, description="ISO 8601 UTC export timestamp; null while a draft.")
    plant_check_id: Optional[str] = Field(
        default=None, description="Local PlantCheck used for a MARKED or NO_CONFLICT export; null otherwise."
    )


# ---------------------------------------------------------------------------
# Opening fixtures and reference data
# ---------------------------------------------------------------------------


def _seed_received_notifications() -> Dict[str, ReceivedLocateNotification]:
    opening = ReceivedLocateNotification(
        notification_id="NTF-2026-0042-ELEC",
        notification_version=1,
        ticket_id="LOC-2026-0042",
        ticket_version=1,
        request_type="NEW",
        utility_code="ELEC",
        site_address="1845 West Granite Avenue, Redstone, UT 84701",
        county="Redstone County",
        work_type="WATER_LINE_REPAIR",
        dig_start_date="2026-04-14",
        dig_duration_days=5,
        dig_area_description="25 ft by 40 ft trench along the north curb",
        contact_name="Dana Whitlock",
        contact_phone="+1-435-555-0148",
        issued_at="2026-04-08T16:20:00Z",
        must_be_located_by="2026-04-10",
        priority="NORMAL",
        remarks="Replace failing 8-inch cast-iron service lateral.",
        status="SENT",
    )
    return {_key(opening.notification_id, opening.notification_version): opening}


def _seed_locate_crews() -> Dict[str, LocateCrew]:
    crews = [
        LocateCrew(
            crew_id="CR-01",
            crew_name="Crew 1",
            lead_name="A. Ortega",
            coverage_area="Central Redstone / downtown grid",
            active=True,
        ),
        LocateCrew(
            crew_id="CR-02",
            crew_name="Crew 2",
            lead_name="R. Singh",
            coverage_area="West Redstone / Granite Avenue corridor",
            active=True,
        ),
        LocateCrew(
            crew_id="CR-03",
            crew_name="Crew 3",
            lead_name="M. Yazzie",
            coverage_area="South Redstone / Carbon Street corridor",
            active=True,
        ),
    ]
    return {crew.crew_id: crew for crew in crews}


def _seed_electric_plant_records() -> Dict[str, ElectricPlantRecord]:
    plants = [
        ElectricPlantRecord(
            plant_id="PLT-ELEC-1001",
            facility_type="PRIMARY_DUCT_BANK",
            voltage_class="12 kV",
            street_reference="West Granite Avenue",
            location_note="North curb between 1800 and 1900 West; 3 ft south of curb line",
            status="IN_SERVICE",
        ),
        ElectricPlantRecord(
            plant_id="PLT-ELEC-1002",
            facility_type="PAD_MOUNTED_TRANSFORMER",
            voltage_class="12 kV / 240 V",
            street_reference="West Granite Avenue",
            location_note="Pad-mounted transformer on the north side of West Granite Avenue near 1851 West",
            status="IN_SERVICE",
        ),
        ElectricPlantRecord(
            plant_id="PLT-ELEC-1003",
            facility_type="SERVICE_LATERAL",
            voltage_class="240 V",
            street_reference="1845 West Granite Avenue",
            location_note="Service lateral running from the pad transformer to the building at 1845 West Granite Avenue",
            status="IN_SERVICE",
        ),
        ElectricPlantRecord(
            plant_id="PLT-ELEC-1004",
            facility_type="PRIMARY_DUCT_BANK",
            voltage_class="12 kV",
            street_reference="West Granite Avenue",
            location_note="Abandoned duct along the south curb of West Granite Avenue between 1800 and 1900 West",
            status="ABANDONED",
        ),
        ElectricPlantRecord(
            plant_id="PLT-ELEC-1005",
            facility_type="STREETLIGHT_CIRCUIT",
            voltage_class="240 V",
            street_reference="Carbon Street",
            location_note="Streetlight circuit serving the 900 South Carbon Street block",
            status="IN_SERVICE",
        ),
        ElectricPlantRecord(
            plant_id="PLT-ELEC-1006",
            facility_type="PRIMARY_DUCT_BANK",
            voltage_class="12 kV",
            street_reference="Carbon Street",
            location_note="12 kV duct bank 4 ft east of the Carbon Street curb line at the 900 South block",
            status="IN_SERVICE",
        ),
    ]
    return {plant.plant_id: plant for plant in plants}


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------


class RedstonePowerState(BaseModel):
    """Complete persisted state of the Redstone Power & Light locate desk."""

    current_time: str = Field(
        default="2026-04-09T14:00:00+00:00",
        description="Authoritative current instant as an ISO 8601 UTC timestamp; runtime-owned.",
    )
    received_notifications: Dict[str, ReceivedLocateNotification] = Field(
        default_factory=_seed_received_notifications,
        description="Received ELEC notification versions keyed by notification_id#notification_version.",
    )
    locate_crews: Dict[str, LocateCrew] = Field(
        default_factory=_seed_locate_crews, description="Locating crew reference roster keyed by crew_id."
    )
    electric_plant_records: Dict[str, ElectricPlantRecord] = Field(
        default_factory=_seed_electric_plant_records,
        description="Buried electric plant reference inventory keyed by plant_id.",
    )
    assignments: Dict[str, LocateAssignment] = Field(
        default_factory=dict, description="Local locate assignments keyed by assignment_id."
    )
    plant_checks: Dict[str, PlantCheck] = Field(
        default_factory=dict, description="Local plant checks keyed by check_id."
    )
    positive_responses: Dict[str, PositiveResponse] = Field(
        default_factory=dict,
        description="Response versions keyed by response_id#response_version.",
    )
    assignment_seq: int = Field(default=0, ge=0, description="Next local assignment number counter.")
    plant_check_seq: int = Field(default=0, ge=0, description="Next local plant check number counter.")


DATABASE_SCHEMA = [
    ReceivedLocateNotification,
    LocateCrew,
    LocateAssignment,
    PlantCheck,
    ElectricPlantRecord,
    PositiveResponse,
    RedstonePowerState,
]


AUTHORING_POLICY = {
    "seed": [
        "/received_notifications",
        "/locate_crews",
        "/electric_plant_records",
        "/assignments",
        "/plant_checks",
        "/positive_responses",
    ],
    "advance": [],
    "protected": ["/current_time", "/assignment_seq", "/plant_check_seq"],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored state: identity copies and references."""

    received = after.get("received_notifications") or {}
    plants = after.get("electric_plant_records") or {}
    crews = after.get("locate_crews") or {}

    by_notification: Dict[str, List[dict]] = {}
    for key, row in received.items():
        notification_id = row.get("notification_id") or ""
        if row.get("utility_code") != "ELEC":
            raise ValueError(
                "received notification %s: utility_code must be ELEC, got %r" % (key, row.get("utility_code"))
            )
        match = NOTIFICATION_RE.match(notification_id)
        if match is None:
            raise ValueError(
                "received notification %s: notification_id must match NTF-YYYY-NNNN-ELEC, got %r"
                % (key, notification_id)
            )
        ticket_match = TICKET_RE.match(row.get("ticket_id") or "")
        if ticket_match is None or (
            ticket_match.group(1),
            ticket_match.group(2),
        ) != (match.group(1), match.group(2)):
            raise ValueError(
                "received notification %s: ticket_id %r must match LOC-%s-%s"
                % (key, row.get("ticket_id"), match.group(1), match.group(2))
            )
        if key != _key(notification_id, row.get("notification_version")):
            raise ValueError(
                "received notification key %s must equal notification_id#notification_version for %r"
                % (key, notification_id)
            )
        by_notification.setdefault(notification_id, []).append(row)

    for notification_id, rows in by_notification.items():
        rows.sort(key=lambda item: item.get("notification_version") or 0)
        previous_ticket_version = 0
        for index, row in enumerate(rows, start=1):
            if row.get("notification_version") != index:
                raise ValueError(
                    "received notification %s: versions must run 1..N without gaps, found version %r at position %d"
                    % (notification_id, row.get("notification_version"), index)
                )
            if row.get("ticket_version") != previous_ticket_version + 1:
                raise ValueError(
                    "received notification %s v%d: ticket_version must be %d, got %r"
                    % (notification_id, index, previous_ticket_version + 1, row.get("ticket_version"))
                )
            previous_ticket_version = row.get("ticket_version")

    for key, row in (after.get("assignments") or {}).items():
        if row.get("crew_id") not in crews:
            raise ValueError(
                "assignment %s: crew_id %r is not in the locate crew roster" % (key, row.get("crew_id"))
            )
        if key != row.get("assignment_id"):
            raise ValueError("assignment key %s must equal assignment_id %r" % (key, row.get("assignment_id")))
        if _key(row.get("notification_id"), row.get("notification_version")) not in received:
            raise ValueError(
                "assignment %s: notification %s v%s has not been received"
                % (key, row.get("notification_id"), row.get("notification_version"))
            )

    for key, row in (after.get("plant_checks") or {}).items():
        if key != row.get("check_id"):
            raise ValueError("plant check key %s must equal check_id %r" % (key, row.get("check_id")))
        if _key(row.get("notification_id"), row.get("notification_version")) not in received:
            raise ValueError(
                "plant check %s: notification %s v%s has not been received"
                % (key, row.get("notification_id"), row.get("notification_version"))
            )
        for plant_id in row.get("plant_record_ids") or []:
            if plant_id not in plants:
                raise ValueError(
                    "plant check %s: plant_record_id %r is not in the electric plant inventory" % (key, plant_id)
                )

    drafts_seen = {}
    for key, row in (after.get("positive_responses") or {}).items():
        response_id = row.get("response_id") or ""
        if RESPONSE_RE.match(response_id) is None:
            raise ValueError(
                "positive response %s: response_id must match RSP-YYYY-NNNN-ELEC, got %r" % (key, response_id)
            )
        if key != _key(response_id, row.get("response_version")):
            raise ValueError(
                "positive response key %s must equal response_id#response_version for %r" % (key, response_id)
            )
        notification = received.get(_key(row.get("notification_id"), row.get("notification_version")))
        if notification is None:
            raise ValueError(
                "positive response %s: notification %s v%s has not been received"
                % (key, row.get("notification_id"), row.get("notification_version"))
            )
        if (row.get("ticket_id"), row.get("ticket_version")) != (
            notification.get("ticket_id"),
            notification.get("ticket_version"),
        ):
            raise ValueError(
                "positive response %s: ticket %s v%s must equal the received notification's ticket %s v%s"
                % (
                    key,
                    row.get("ticket_id"),
                    row.get("ticket_version"),
                    notification.get("ticket_id"),
                    notification.get("ticket_version"),
                )
            )
        if response_id != "RSP-" + str(row.get("notification_id"))[4:]:
            raise ValueError(
                "positive response %s: response_id must derive from notification_id %r"
                % (key, row.get("notification_id"))
            )
        if row.get("responded_at") is None:
            if response_id in drafts_seen:
                raise ValueError(
                    "positive response %s: only one unsent draft may exist per response_id (also %s)"
                    % (key, drafts_seen[response_id])
                )
            drafts_seen[response_id] = key


# ---------------------------------------------------------------------------
# Environment / tools
# ---------------------------------------------------------------------------


class RedstonePower:
    """Redstone Power & Light locate-desk console for utility_code ELEC."""

    def __init__(self, config: dict):
        self.config = RedstonePowerState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00")).astimezone(timezone.utc)

    def _commit(self, candidate: RedstonePowerState) -> None:
        self.config = RedstonePowerState(**candidate.model_dump())

    def _current_notification(self, notification_id, notification_version):
        """Return (record, error) for the current highest received notification version."""
        if not _non_empty_str(notification_id):
            return None, _err(
                "invalid_field", "notification_id must be a non-empty string.", "notification_id"
            )
        if not _is_int(notification_version) or notification_version < 1:
            return None, _err(
                "invalid_field", "notification_version must be a positive integer.", "notification_version"
            )
        record = self.config.received_notifications.get(_key(notification_id, notification_version))
        if record is None:
            return None, _err(
                "not_found",
                "No received notification exists for %s v%s." % (notification_id, notification_version),
                "notification_version",
            )
        latest = max(
            (
                item.notification_version
                for item in self.config.received_notifications.values()
                if item.notification_id == notification_id
            ),
            default=0,
        )
        if notification_version != latest:
            return None, _err(
                "stale_notification",
                "notification_version %s is superseded; the current highest received version of %s is %s."
                % (notification_version, notification_id, latest),
                "notification_version",
            )
        return record, None

    def _current_check(self, notification_id: str, notification_version: int):
        checks = [
            check
            for check in self.config.plant_checks.values()
            if check.notification_id == notification_id
            and check.notification_version == notification_version
        ]
        if not checks:
            return None
        return max(checks, key=lambda check: _row_num(check.check_id))

    def _responses_for(self, notification_id: str, notification_version: int):
        return sorted(
            (
                resp
                for resp in self.config.positive_responses.values()
                if resp.notification_id == notification_id
                and resp.notification_version == notification_version
            ),
            key=lambda resp: resp.response_version,
        )

    def _validate_response_fields(
        self,
        notification: ReceivedLocateNotification,
        status,
        completed_at,
        expected_completion_date,
        marked_by,
        remarks,
    ):
        """Validate status-specific field rules; returns an error dict or None."""
        if status not in RESPONSE_STATUSES:
            return _err(
                "invalid_status",
                "status must be one of MARKED, NO_CONFLICT, DELAYED, NOT_MARKED, CANCELLED.",
                "status",
            )
        if remarks is not None and not isinstance(remarks, str):
            return _err("invalid_field", "remarks must be a string or null.", "remarks")

        issued_dt, issued_err = _parse_utc(notification.issued_at, "issued_at")
        if issued_err is not None:
            return issued_err
        now_dt = self._now()
        deadline, deadline_err = _parse_date_value(notification.must_be_located_by, "must_be_located_by")
        if deadline_err is not None:
            return deadline_err

        if completed_at is None:
            if status in ("MARKED", "NO_CONFLICT", "NOT_MARKED"):
                return _err(
                    "completed_at_required",
                    "completed_at is required when status is %s." % status,
                    "completed_at",
                )
        else:
            completed_dt, completed_err = _parse_utc(completed_at, "completed_at")
            if completed_err is not None:
                return completed_err
            if status in ("DELAYED", "CANCELLED"):
                return _err(
                    "completed_at_forbidden",
                    "completed_at must be null when status is %s." % status,
                    "completed_at",
                )
            if completed_dt < issued_dt:
                return _err(
                    "invalid_completed_at",
                    "completed_at must be at or after the notification issued_at %s." % notification.issued_at,
                    "completed_at",
                )
            if completed_dt > now_dt:
                return _err(
                    "invalid_completed_at",
                    "completed_at must be at or before the current time %s." % self.config.current_time,
                    "completed_at",
                )

        if status == "MARKED":
            if not _non_empty_str(marked_by):
                return _err(
                    "marked_by_required",
                    "marked_by is required when status is MARKED; use crew_name + \" / \" + lead_name.",
                    "marked_by",
                )
        elif marked_by is not None:
            return _err(
                "marked_by_forbidden",
                "marked_by must be null when status is %s." % status,
                "marked_by",
            )

        if status == "DELAYED":
            if expected_completion_date is None:
                return _err(
                    "expected_completion_date_required",
                    "expected_completion_date is required when status is DELAYED.",
                    "expected_completion_date",
                )
            expected, expected_err = _parse_date_value(
                expected_completion_date, "expected_completion_date"
            )
            if expected_err is not None:
                return expected_err
            if expected <= deadline:
                return _err(
                    "invalid_expected_completion_date",
                    "expected_completion_date must be strictly after must_be_located_by %s."
                    % notification.must_be_located_by,
                    "expected_completion_date",
                )
            today = _denver_date(now_dt)
            if expected < today:
                return _err(
                    "invalid_expected_completion_date",
                    "expected_completion_date must not be before the current America/Denver date %s."
                    % today.isoformat(),
                    "expected_completion_date",
                )
        elif expected_completion_date is not None:
            return _err(
                "expected_completion_date_forbidden",
                "expected_completion_date must be null when status is %s." % status,
                "expected_completion_date",
            )
        return None

    @staticmethod
    def _wire_payload(resp: PositiveResponse) -> dict:
        return {
            "response_id": resp.response_id,
            "response_version": resp.response_version,
            "notification_id": resp.notification_id,
            "notification_version": resp.notification_version,
            "ticket_id": resp.ticket_id,
            "ticket_version": resp.ticket_version,
            "utility_code": resp.utility_code,
            "status": resp.status,
            "completed_at": resp.completed_at,
            "expected_completion_date": resp.expected_completion_date,
            "marked_by": resp.marked_by,
            "remarks": resp.remarks,
            "responded_at": resp.responded_at,
        }

    # -- notification intake ------------------------------------------------

    @tool
    def import_locate_notification(
        self,
        notification_id: str,
        notification_version: int,
        ticket_id: str,
        ticket_version: int,
        request_type: str,
        utility_code: str,
        site_address: str,
        county: str,
        work_type: str,
        dig_start_date: str,
        dig_duration_days: int,
        dig_area_description: str,
        contact_name: str,
        contact_phone: str,
        issued_at: str,
        must_be_located_by: str,
        priority: str,
        remarks: Optional[str],
        status: str,
    ) -> dict:
        """Import one ELEC locate notification version routed by RedstoneOneCall.

        Stores every supplied wire value verbatim. Only utility_code ELEC is accepted; the
        notification_id must be NTF-YYYY-NNNN-ELEC with the same year and number as ticket_id
        LOC-YYYY-NNNN. The first version must be notification_version 1 / ticket_version 1 with
        request_type NEW and status SENT; each later version must be exactly the next notification
        version and the next ticket version with request_type REVISION or CANCELLATION, and a
        CANCELLATION must carry status CANCELLED. issued_at must be at or before the current time
        and nothing may follow a cancelled version. An exact duplicate is refused with
        duplicate_import and a changed payload for the same version with conflicting_import; both
        leave state untouched. Refusals write nothing.

        Args:
            notification_id: Business ID NTF-YYYY-NNNN-ELEC from RedstoneOneCall.
            notification_version: Positive integer; 1 for the first version, then previous+1.
            ticket_id: Business ticket ID LOC-YYYY-NNNN paired with the notification_id.
            ticket_version: Positive integer; 1 for the first version, then previous+1.
            request_type: NEW, REVISION, or CANCELLATION; NEW only for version 1.
            utility_code: Literal ELEC; GAS and WATER notices are refused.
            site_address: Free-text site address, preserved verbatim.
            county: Literal Redstone County.
            work_type: WATER_LINE_REPAIR, FIBER_CONDUIT_INSTALL, GAS_SERVICE_REPLACEMENT, ROAD_REPAIR, or OTHER.
            dig_start_date: Local excavation start date as YYYY-MM-DD.
            dig_duration_days: Integer calendar-day count, at least 1.
            dig_area_description: Free-text description of the proposed excavation area.
            contact_name: Excavator contact name.
            contact_phone: Excavator contact phone.
            issued_at: ISO 8601 UTC center issue timestamp, for example 2026-04-15T15:12:00Z.
            must_be_located_by: Center-computed local YYYY-MM-DD locate deadline, stored as received.
            priority: NORMAL or EMERGENCY.
            remarks: Center remarks string, or null when there is no remark.
            status: SENT or CANCELLED.

        Returns:
            The stored received notification with all wire fields; its notification_id and
            notification_version are the keys for the scheduling, plant-check, and response tools.
        """
        if utility_code != "ELEC":
            return _err(
                "invalid_utility_code",
                "Redstone Power accepts only utility_code ELEC; received %r." % (utility_code,),
                "utility_code",
            )
        text_fields = (
            ("notification_id", notification_id),
            ("ticket_id", ticket_id),
            ("site_address", site_address),
            ("county", county),
            ("dig_area_description", dig_area_description),
            ("contact_name", contact_name),
            ("contact_phone", contact_phone),
            ("issued_at", issued_at),
        )
        for field_name, value in text_fields:
            if not _non_empty_str(value):
                return _err("invalid_field", "%s must be a non-empty string." % field_name, field_name)
        if remarks is not None and not isinstance(remarks, str):
            return _err("invalid_field", "remarks must be a string or null.", "remarks")
        if request_type not in ("NEW", "REVISION", "CANCELLATION"):
            return _err(
                "invalid_request_type", "request_type must be NEW, REVISION, or CANCELLATION.", "request_type"
            )
        if status not in ("SENT", "CANCELLED"):
            return _err("invalid_status", "status must be SENT or CANCELLED.", "status")
        if work_type not in (
            "WATER_LINE_REPAIR",
            "FIBER_CONDUIT_INSTALL",
            "GAS_SERVICE_REPLACEMENT",
            "ROAD_REPAIR",
            "OTHER",
        ):
            return _err(
                "invalid_work_type",
                "work_type must be WATER_LINE_REPAIR, FIBER_CONDUIT_INSTALL, GAS_SERVICE_REPLACEMENT, ROAD_REPAIR, or OTHER.",
                "work_type",
            )
        if priority not in ("NORMAL", "EMERGENCY"):
            return _err("invalid_priority", "priority must be NORMAL or EMERGENCY.", "priority")
        if county != "Redstone County":
            return _err("invalid_county", "county must be the literal Redstone County.", "county")
        for field_name, value in (
            ("notification_version", notification_version),
            ("ticket_version", ticket_version),
        ):
            if not _is_int(value) or value < 1:
                return _err("invalid_field", "%s must be a positive integer." % field_name, field_name)
        if not _is_int(dig_duration_days) or dig_duration_days < 1:
            return _err(
                "invalid_field", "dig_duration_days must be an integer of at least 1.", "dig_duration_days"
            )
        _, date_err = _parse_date_value(dig_start_date, "dig_start_date")
        if date_err is not None:
            return date_err
        _, deadline_err = _parse_date_value(must_be_located_by, "must_be_located_by")
        if deadline_err is not None:
            return deadline_err
        issued_dt, issued_err = _parse_utc(issued_at, "issued_at")
        if issued_err is not None:
            return issued_err
        if issued_dt > self._now():
            return _err(
                "future_issued_at",
                "issued_at %s must not be later than the current time %s."
                % (issued_at, self.config.current_time),
                "issued_at",
            )

        match = NOTIFICATION_RE.match(notification_id)
        if match is None:
            return _err(
                "invalid_notification_id",
                "notification_id must match NTF-YYYY-NNNN-ELEC.",
                "notification_id",
            )
        ticket_match = TICKET_RE.match(ticket_id)
        if ticket_match is None or (ticket_match.group(1), ticket_match.group(2)) != (
            match.group(1),
            match.group(2),
        ):
            return _err(
                "invalid_ticket_id",
                "ticket_id must match LOC-%s-%s to pair with %s." % (match.group(1), match.group(2), notification_id),
                "ticket_id",
            )

        payload = {
            "notification_id": notification_id,
            "notification_version": notification_version,
            "ticket_id": ticket_id,
            "ticket_version": ticket_version,
            "request_type": request_type,
            "utility_code": utility_code,
            "site_address": site_address,
            "county": county,
            "work_type": work_type,
            "dig_start_date": dig_start_date,
            "dig_duration_days": dig_duration_days,
            "dig_area_description": dig_area_description,
            "contact_name": contact_name,
            "contact_phone": contact_phone,
            "issued_at": issued_at,
            "must_be_located_by": must_be_located_by,
            "priority": priority,
            "remarks": remarks,
            "status": status,
        }

        key = _key(notification_id, notification_version)
        existing = self.config.received_notifications.get(key)
        if existing is not None:
            if existing.model_dump() == payload:
                return _err(
                    "duplicate_import",
                    "Notification %s v%s already exists with identical values."
                    % (notification_id, notification_version),
                    "notification_id",
                )
            return _err(
                "conflicting_import",
                "Notification %s v%s already exists with different values; received records are immutable."
                % (notification_id, notification_version),
                "notification_id",
            )

        same_id = [
            notice
            for notice in self.config.received_notifications.values()
            if notice.notification_id == notification_id
        ]
        if any(notice.status == "CANCELLED" for notice in same_id):
            return _err(
                "notification_cancelled_terminal",
                "Notification %s has a cancelled version; no later version may be imported." % notification_id,
                "notification_id",
            )
        if not same_id:
            if notification_version != 1:
                return _err(
                    "invalid_version_sequence",
                    "The first received version of %s must be notification_version 1." % notification_id,
                    "notification_version",
                )
            if ticket_version != 1 or request_type != "NEW":
                return _err(
                    "invalid_version_sequence",
                    "Version 1 of %s must be request_type NEW with ticket_version 1." % notification_id,
                    "ticket_version",
                )
        else:
            latest = max(same_id, key=lambda notice: notice.notification_version)
            if notification_version != latest.notification_version + 1:
                return _err(
                    "out_of_order_version",
                    "notification_version must be %d, the next version after the highest received %d."
                    % (latest.notification_version + 1, latest.notification_version),
                    "notification_version",
                )
            if ticket_version != latest.ticket_version + 1:
                return _err(
                    "out_of_order_version",
                    "ticket_version must be %d, exactly one more than the preceding version's %d."
                    % (latest.ticket_version + 1, latest.ticket_version),
                    "ticket_version",
                )
            if request_type == "NEW":
                return _err(
                    "invalid_request_type",
                    "request_type NEW is only valid for notification_version 1; a later version must be REVISION or CANCELLATION.",
                    "request_type",
                )
        if request_type == "NEW" and status != "SENT":
            return _err("invalid_status", "A NEW notification must carry status SENT.", "status")
        if request_type == "CANCELLATION" and status != "CANCELLED":
            return _err("invalid_status", "A CANCELLATION notification must carry status CANCELLED.", "status")

        record = ReceivedLocateNotification(**payload)
        candidate = self.config.model_copy(deep=True)
        candidate.received_notifications[key] = record
        self._commit(candidate)
        return self.config.received_notifications[key].model_dump()

    @tool
    def list_received_notifications(
        self, status: Optional[Literal["SENT", "CANCELLED"]] = None, current_only: bool = False
    ) -> dict:
        """List received ELEC notification versions with their currentness.

        Read-only inbox discovery: rows carry the notification_id and notification_version that the
        scheduling, plant-check, and response tools require.

        Args:
            status: Optional filter, SENT or CANCELLED; omit or null to return both.
            current_only: When true, return only the highest notification_version per notification_id.

        Returns:
            A dict with a notifications list ordered by notification_id then notification_version;
            each row has notification_id, notification_version, ticket_id, ticket_version, status,
            priority, dig_start_date, must_be_located_by, and is_current.
        """
        if status is not None and status not in ("SENT", "CANCELLED"):
            return _err("invalid_filter", "status must be SENT or CANCELLED.", "status")
        if not isinstance(current_only, bool):
            return _err("invalid_filter", "current_only must be a boolean.", "current_only")

        latest_by_id: Dict[str, int] = {}
        for notice in self.config.received_notifications.values():
            latest_by_id[notice.notification_id] = max(
                latest_by_id.get(notice.notification_id, 0), notice.notification_version
            )

        notices = sorted(
            self.config.received_notifications.values(),
            key=lambda notice: (notice.notification_id, notice.notification_version),
        )
        rows = []
        for notice in notices:
            is_current = notice.notification_version == latest_by_id.get(notice.notification_id)
            if current_only and not is_current:
                continue
            if status is not None and notice.status != status:
                continue
            rows.append(
                {
                    "notification_id": notice.notification_id,
                    "notification_version": notice.notification_version,
                    "ticket_id": notice.ticket_id,
                    "ticket_version": notice.ticket_version,
                    "status": notice.status,
                    "priority": notice.priority,
                    "dig_start_date": notice.dig_start_date,
                    "must_be_located_by": notice.must_be_located_by,
                    "is_current": is_current,
                }
            )
        return {"notifications": rows}

    @tool
    def get_received_notification(self, notification_id: str) -> dict:
        """Read every received version of one notification_id with all wire fields.

        Read-only: returns the stored center values verbatim plus currentness, so the operator can
        verify the exact routed facts and deadline.

        Args:
            notification_id: Business ID NTF-YYYY-NNNN-ELEC to read.

        Returns:
            A dict with notification_id, current_notification_version, and versions ordered ascending;
            each version holds every stored wire field plus is_current.
        """
        if not _non_empty_str(notification_id):
            return _err("invalid_field", "notification_id must be a non-empty string.", "notification_id")
        versions = sorted(
            (
                notice
                for notice in self.config.received_notifications.values()
                if notice.notification_id == notification_id
            ),
            key=lambda notice: notice.notification_version,
        )
        if not versions:
            return _err(
                "not_found",
                "No received notification exists with notification_id %r." % (notification_id,),
                "notification_id",
            )
        current_version = versions[-1].notification_version
        rows = []
        for notice in versions:
            row = notice.model_dump()
            row["is_current"] = notice.notification_version == current_version
            rows.append(row)
        return {
            "notification_id": notification_id,
            "current_notification_version": current_version,
            "versions": rows,
        }

    # -- reference data -----------------------------------------------------

    @tool
    def list_locate_crews(self) -> dict:
        """List the locating crew roster used by schedule_locate_crew.

        Read-only reference data. The marked_by field of a MARKED response conventionally uses
        crew_name + " / " + lead_name.

        Returns:
            A dict with a crews list ordered by crew_id; each record has crew_id, crew_name,
            lead_name, coverage_area, and active.
        """
        crews = sorted(self.config.locate_crews.values(), key=lambda crew: crew.crew_id)
        return {"crews": [crew.model_dump() for crew in crews]}

    @tool
    def list_electric_plant_records(self, street_contains: Optional[str] = None) -> dict:
        """List or search the buried electric plant reference inventory.

        Read-only reference data with no GIS or spatial join: matching is a plain case-insensitive
        text search over street_reference and location_note.

        Args:
            street_contains: Optional case-insensitive text matched against street_reference or
                location_note; omit or null to return every plant record.

        Returns:
            A dict with a plant_records list ordered by plant_id; each record has plant_id,
            facility_type, voltage_class, street_reference, location_note, and status.
        """
        if street_contains is not None and not isinstance(street_contains, str):
            return _err(
                "invalid_filter", "street_contains must be a string or null.", "street_contains"
            )
        needle = street_contains.lower() if street_contains is not None else None
        records = []
        for plant in sorted(self.config.electric_plant_records.values(), key=lambda item: item.plant_id):
            if needle is not None:
                haystack = (plant.street_reference + " " + plant.location_note).lower()
                if needle not in haystack:
                    continue
            records.append(plant.model_dump())
        return {"plant_records": records}

    # -- scheduling ---------------------------------------------------------

    @tool
    def schedule_locate_crew(
        self, notification_id: str, notification_version: int, crew_id: str, planned_locate_date: str
    ) -> dict:
        """Assign or reassign a locating crew and planned local locate date.

        The assignment is local and never exported. The cited notification_version must be the
        highest received version for the notification_id and must still be status SENT; the
        planned_locate_date must not be earlier than the America/Denver local date of the
        notification's issued_at. A date after must_be_located_by is allowed (the delayed path).
        Reassignment overwrites crew_id and planned_locate_date while preserving assignment_id.

        Args:
            notification_id: Received notification_id to schedule.
            notification_version: Must be the current highest received version for the notification_id.
            crew_id: LocateCrew.crew_id from list_locate_crews; the crew must be active.
            planned_locate_date: Local YYYY-MM-DD planned locate date.

        Returns:
            The assignment dict with assignment_id, notification_id, notification_version, crew_id,
            and planned_locate_date; assignment_id is stable across reassignment.
        """
        notice, error = self._current_notification(notification_id, notification_version)
        if error is not None:
            return error
        if notice.status != "SENT":
            return _err(
                "notification_cancelled",
                "Notification %s v%s is CANCELLED; no locating work may be scheduled."
                % (notification_id, notification_version),
                "status",
            )
        if not _non_empty_str(crew_id):
            return _err("invalid_field", "crew_id must be a non-empty string.", "crew_id")
        crew = self.config.locate_crews.get(crew_id)
        if crew is None:
            return _err("unknown_crew", "crew_id %r is not in the locate crew roster." % (crew_id,), "crew_id")
        if not crew.active:
            return _err("inactive_crew", "crew_id must identify an active locating crew.", "crew_id")
        planned, date_err = _parse_date_value(planned_locate_date, "planned_locate_date")
        if date_err is not None:
            return date_err
        issued_dt, issued_err = _parse_utc(notice.issued_at, "issued_at")
        if issued_err is not None:
            return issued_err
        earliest = _denver_date(issued_dt)
        if planned < earliest:
            return _err(
                "invalid_planned_date",
                "planned_locate_date must be on or after %s, the America/Denver date of issued_at."
                % earliest.isoformat(),
                "planned_locate_date",
            )

        candidate = self.config.model_copy(deep=True)
        existing = None
        for assignment in candidate.assignments.values():
            if (
                assignment.notification_id == notification_id
                and assignment.notification_version == notification_version
            ):
                existing = assignment
                break
        if existing is not None:
            existing.crew_id = crew_id
            existing.planned_locate_date = planned_locate_date
            assignment_id = existing.assignment_id
        else:
            seq = candidate.assignment_seq + 1
            while "ASN-%04d" % seq in candidate.assignments:
                seq += 1
            assignment_id = "ASN-%04d" % seq
            candidate.assignment_seq = seq
            candidate.assignments[assignment_id] = LocateAssignment(
                assignment_id=assignment_id,
                notification_id=notification_id,
                notification_version=notification_version,
                crew_id=crew_id,
                planned_locate_date=planned_locate_date,
            )
        self._commit(candidate)
        return self.config.assignments[assignment_id].model_dump()

    @tool
    def clear_locate_assignment(self, notification_id: str, notification_version: int) -> dict:
        """Remove the local assignment for one notification version.

        Deletes a local scheduling record only, including one for a stale or cancelled notification;
        no wire record is touched. If no assignment exists for that exact version, nothing is written.

        Args:
            notification_id: Received notification_id of the assignment to clear.
            notification_version: Exact notification version of the assignment to clear.

        Returns:
            A dict with notification_id, notification_version, and cleared true.
        """
        if not _non_empty_str(notification_id):
            return _err("invalid_field", "notification_id must be a non-empty string.", "notification_id")
        if not _is_int(notification_version) or notification_version < 1:
            return _err(
                "invalid_field", "notification_version must be a positive integer.", "notification_version"
            )
        candidate = self.config.model_copy(deep=True)
        target = None
        for key, assignment in candidate.assignments.items():
            if (
                assignment.notification_id == notification_id
                and assignment.notification_version == notification_version
            ):
                target = key
                break
        if target is None:
            return _err(
                "not_found",
                "No assignment exists for %s v%s." % (notification_id, notification_version),
                "notification_version",
            )
        del candidate.assignments[target]
        self._commit(candidate)
        return {
            "notification_id": notification_id,
            "notification_version": notification_version,
            "cleared": True,
        }

    # -- plant review -------------------------------------------------------

    @tool
    def record_plant_check(
        self,
        notification_id: str,
        notification_version: int,
        determination: Literal["FACILITY_PRESENT", "NO_FACILITY", "NOT_DETERMINABLE"],
        plant_record_ids: List[str],
        reviewer: str,
    ) -> dict:
        """Record plant-review evidence for one current notification version.

        The cited version must be the highest received version for the notification_id and must
        still be status SENT. The new check becomes the current check for that version, which gates
        MARKED and NO_CONFLICT exports and makes an earlier exported MARKED or NO_CONFLICT response
        stale. checked_at is stamped with the current time.

        Args:
            notification_id: Received ELEC notification_id being reviewed.
            notification_version: Must be the current highest received version for the notification_id.
            determination: FACILITY_PRESENT, NO_FACILITY, or NOT_DETERMINABLE.
            plant_record_ids: List of ElectricPlantRecord.plant_id strings reviewed; must be
                non-empty when determination is FACILITY_PRESENT (may be empty otherwise).
            reviewer: Person or crew that performed the review.

        Returns:
            The appended plant check dict with check_id, notification_id, notification_version,
            determination, plant_record_ids, reviewer, and checked_at.
        """
        notice, error = self._current_notification(notification_id, notification_version)
        if error is not None:
            return error
        if notice.status != "SENT":
            return _err(
                "notification_cancelled",
                "Notification %s v%s is CANCELLED; no plant review may be recorded."
                % (notification_id, notification_version),
                "status",
            )
        if determination not in ("FACILITY_PRESENT", "NO_FACILITY", "NOT_DETERMINABLE"):
            return _err(
                "invalid_determination",
                "determination must be FACILITY_PRESENT, NO_FACILITY, or NOT_DETERMINABLE.",
                "determination",
            )
        if not isinstance(plant_record_ids, list) or not all(
            isinstance(plant_id, str) for plant_id in plant_record_ids
        ):
            return _err(
                "invalid_field",
                "plant_record_ids must be a list of plant_id strings.",
                "plant_record_ids",
            )
        unique_ids: List[str] = []
        for plant_id in plant_record_ids:
            if plant_id not in unique_ids:
                unique_ids.append(plant_id)
        for plant_id in unique_ids:
            if plant_id not in self.config.electric_plant_records:
                return _err(
                    "unknown_plant_record",
                    "plant_record_id %r is not in the electric plant inventory." % (plant_id,),
                    "plant_record_ids",
                )
        if determination == "FACILITY_PRESENT" and not unique_ids:
            return _err(
                "plant_record_required",
                "FACILITY_PRESENT requires at least one plant_record_id.",
                "plant_record_ids",
            )
        if not _non_empty_str(reviewer):
            return _err("invalid_field", "reviewer must be a non-empty string.", "reviewer")

        candidate = self.config.model_copy(deep=True)
        seq = candidate.plant_check_seq + 1
        while "PC-%04d" % seq in candidate.plant_checks:
            seq += 1
        check_id = "PC-%04d" % seq
        candidate.plant_check_seq = seq
        check = PlantCheck(
            check_id=check_id,
            notification_id=notification_id,
            notification_version=notification_version,
            determination=determination,
            plant_record_ids=unique_ids,
            reviewer=reviewer,
            checked_at=self.config.current_time,
        )
        candidate.plant_checks[check_id] = check
        self._commit(candidate)
        return self.config.plant_checks[check_id].model_dump()

    @tool
    def get_locate_work(self, notification_id: str, notification_version: int) -> dict:
        """Read the local assignment, plant checks, and response summary for one notification version.

        Read-only; the notification version must exist even if it has been superseded.

        Args:
            notification_id: Received notification_id whose local work is read.
            notification_version: Exact notification version whose local work is read.

        Returns:
            A dict with notification_id, notification_version, assignment (or null), plant_checks
            ordered by check_id with is_current on the highest, and a response summary
            {response_id, latest_response_version, latest_status, exported, is_stale} or null.
        """
        if not _non_empty_str(notification_id):
            return _err("invalid_field", "notification_id must be a non-empty string.", "notification_id")
        if not _is_int(notification_version) or notification_version < 1:
            return _err(
                "invalid_field", "notification_version must be a positive integer.", "notification_version"
            )
        notice = self.config.received_notifications.get(_key(notification_id, notification_version))
        if notice is None:
            return _err(
                "not_found",
                "No received notification exists for %s v%s." % (notification_id, notification_version),
                "notification_version",
            )

        assignment_row = None
        for assignment in self.config.assignments.values():
            if (
                assignment.notification_id == notification_id
                and assignment.notification_version == notification_version
            ):
                assignment_row = assignment.model_dump()
                break

        checks = sorted(
            (
                check
                for check in self.config.plant_checks.values()
                if check.notification_id == notification_id
                and check.notification_version == notification_version
            ),
            key=lambda check: _row_num(check.check_id),
        )
        current_check_id = checks[-1].check_id if checks else None
        check_rows = []
        for check in checks:
            row = check.model_dump()
            row["is_current"] = check.check_id == current_check_id
            check_rows.append(row)

        responses = self._responses_for(notification_id, notification_version)
        response_summary = None
        if responses:
            latest = responses[-1]
            stale = (
                latest.responded_at is not None
                and latest.status in ("MARKED", "NO_CONFLICT")
                and latest.plant_check_id != current_check_id
            )
            response_summary = {
                "response_id": latest.response_id,
                "latest_response_version": latest.response_version,
                "latest_status": latest.status,
                "exported": latest.responded_at is not None,
                "is_stale": stale,
            }

        return {
            "notification_id": notification_id,
            "notification_version": notification_version,
            "assignment": assignment_row,
            "plant_checks": check_rows,
            "response": response_summary,
        }

    # -- response authoring -------------------------------------------------

    @tool
    def save_response_draft(
        self,
        notification_id: str,
        notification_version: int,
        status: Literal["MARKED", "NO_CONFLICT", "DELAYED", "NOT_MARKED", "CANCELLED"],
        completed_at: Optional[str],
        expected_completion_date: Optional[str],
        marked_by: Optional[str],
        remarks: Optional[str],
    ) -> dict:
        """Create or update the unsent positive-response draft for the current notification version.

        The draft is invisible to RedstoneOneCall until export_positive_response. response_id is
        derived from the notification_id by replacing NTF with RSP. The cited notification_version
        must be the highest received version; when it is status SENT the response status must be
        MARKED, NO_CONFLICT, DELAYED, or NOT_MARKED, and when it is CANCELLED the response status
        must be CANCELLED. Status fields are fixed: MARKED needs marked_by and completed_at with
        expected_completion_date null; NO_CONFLICT and NOT_MARKED need completed_at with marked_by
        and expected_completion_date null; DELAYED needs completed_at and marked_by null and
        expected_completion_date strictly after must_be_located_by and not before the current
        America/Denver date; CANCELLED needs all three null. completed_at must be ISO 8601 UTC at or
        after the notification's issued_at and at or before the current time. An existing draft for
        this notification version is edited in place and keeps its response_version; a draft for a
        different notification version must be discarded first. Plant-check evidence is enforced at
        export.

        Args:
            notification_id: Received notification_id for which the response is authored.
            notification_version: Must be the current highest received version for the notification_id.
            status: MARKED, NO_CONFLICT, DELAYED, NOT_MARKED, or CANCELLED.
            completed_at: ISO 8601 UTC completion or determination timestamp, for example
                2026-04-09T20:15:00Z; null only for DELAYED and CANCELLED.
            expected_completion_date: Local YYYY-MM-DD expected completion date; required only for
                DELAYED, otherwise null.
            marked_by: Required for MARKED, conventionally crew_name + " / " + lead_name; null for
                every other status.
            remarks: Free-text remarks string, or null for no remark.

        Returns:
            The saved draft with its wire fields and responded_at null; response_id and
            response_version identify it for export_positive_response.
        """
        notice, error = self._current_notification(notification_id, notification_version)
        if error is not None:
            return error
        if status not in RESPONSE_STATUSES:
            return _err(
                "invalid_status",
                "status must be one of MARKED, NO_CONFLICT, DELAYED, NOT_MARKED, CANCELLED.",
                "status",
            )
        response_id = "RSP-" + notification_id[4:]

        if notice.status == "CANCELLED" and status != "CANCELLED":
            return _err(
                "notification_cancelled",
                "Notification %s v%s is CANCELLED; the response status must be CANCELLED."
                % (notification_id, notification_version),
                "status",
            )
        if notice.status == "SENT" and status == "CANCELLED":
            return _err(
                "invalid_status",
                "status CANCELLED is only valid for a notification version whose status is CANCELLED.",
                "status",
            )
        for resp in self._responses_for(notification_id, notification_version):
            if resp.status == "CANCELLED" and resp.responded_at is not None:
                return _err(
                    "response_cancelled_terminal",
                    "A CANCELLED response has already been exported for %s v%s; no later version may be authored."
                    % (notification_id, notification_version),
                    "notification_version",
                )

        field_error = self._validate_response_fields(
            notice, status, completed_at, expected_completion_date, marked_by, remarks
        )
        if field_error is not None:
            return field_error

        existing_versions = sorted(
            (
                resp
                for resp in self.config.positive_responses.values()
                if resp.response_id == response_id
            ),
            key=lambda resp: resp.response_version,
        )
        drafts = [resp for resp in existing_versions if resp.responded_at is None]
        if drafts:
            draft = drafts[0]
            if draft.notification_version != notification_version:
                return _err(
                    "draft_exists_for_other_version",
                    "Draft %s v%s is bound to notification version %s; discard it before authoring %s."
                    % (response_id, draft.response_version, draft.notification_version, notification_version),
                    "notification_id",
                )
            target_version = draft.response_version
        else:
            target_version = existing_versions[-1].response_version + 1 if existing_versions else 1
            while _key(response_id, target_version) in self.config.positive_responses:
                target_version += 1

        candidate = self.config.model_copy(deep=True)
        candidate.positive_responses[_key(response_id, target_version)] = PositiveResponse(
            response_id=response_id,
            response_version=target_version,
            notification_id=notification_id,
            notification_version=notification_version,
            ticket_id=notice.ticket_id,
            ticket_version=notice.ticket_version,
            utility_code="ELEC",
            status=status,
            completed_at=completed_at,
            expected_completion_date=expected_completion_date,
            marked_by=marked_by,
            remarks=remarks,
            responded_at=None,
            plant_check_id=None,
        )
        self._commit(candidate)
        return self._wire_payload(self.config.positive_responses[_key(response_id, target_version)])

    @tool
    def discard_response_draft(self, response_id: str, response_version: int) -> dict:
        """Discard an unsent response draft so it never reaches RedstoneOneCall.

        Only a version whose responded_at is null may be discarded; an exported version is refused
        and no wire record is touched. The discarded response_version may be reused by a later
        save_response_draft.

        Args:
            response_id: RSP-YYYY-NNNN-ELEC of the unsent draft.
            response_version: Exact positive response_version to discard.

        Returns:
            A dict with response_id, response_version, and discarded true.
        """
        if not _non_empty_str(response_id):
            return _err("invalid_field", "response_id must be a non-empty string.", "response_id")
        if not _is_int(response_version) or response_version < 1:
            return _err(
                "invalid_field", "response_version must be a positive integer.", "response_version"
            )
        key = _key(response_id, response_version)
        draft = self.config.positive_responses.get(key)
        if draft is None:
            return _err(
                "not_found",
                "No positive response exists for %s v%s." % (response_id, response_version),
                "response_version",
            )
        if draft.responded_at is not None:
            return _err(
                "already_exported",
                "Only an unsent draft with responded_at null may be discarded.",
                "response_version",
            )
        candidate = self.config.model_copy(deep=True)
        del candidate.positive_responses[key]
        self._commit(candidate)
        return {
            "response_id": response_id,
            "response_version": response_version,
            "discarded": True,
        }

    @tool
    def export_positive_response(self, response_id: str, response_version: int) -> dict:
        """Export a saved positive-response draft through the RedstonePower to RedstoneOneCall handoff.

        The draft must be unsent (responded_at null) and its notification_version must still be the
        highest received version for the notification_id with the matching ticket_version.
        utility_code is ELEC. When the notification version is SENT the response status must be
        MARKED, NO_CONFLICT, DELAYED, or NOT_MARKED; when it is CANCELLED the status must be
        CANCELLED, and an exported CANCELLED response is terminal for that notification version.
        MARKED requires the current plant check for that notification version to be
        FACILITY_PRESENT and NO_CONFLICT requires NO_FACILITY. A completed_at later than
        must_be_located_by is allowed and flagged as late on read. Export stamps responded_at with
        the current time and stores the plant check used; exported versions are immutable and a
        correction is a new response_version for the same response_id.

        Args:
            response_id: RSP-YYYY-NNNN-ELEC of the saved draft to export.
            response_version: Exact positive response_version of the unsent draft.

        Returns:
            Exactly the flat wire payload with response_id, response_version, notification_id,
            notification_version, ticket_id, ticket_version, utility_code, status, completed_at,
            expected_completion_date, marked_by, remarks, and responded_at.
        """
        if not _non_empty_str(response_id):
            return _err("invalid_field", "response_id must be a non-empty string.", "response_id")
        if not _is_int(response_version) or response_version < 1:
            return _err(
                "invalid_field", "response_version must be a positive integer.", "response_version"
            )
        key = _key(response_id, response_version)
        draft = self.config.positive_responses.get(key)
        if draft is None:
            return _err(
                "not_found",
                "No positive response exists for %s v%s." % (response_id, response_version),
                "response_version",
            )
        if draft.responded_at is not None:
            return _err(
                "already_exported",
                "Response %s v%s was already exported at %s." % (response_id, response_version, draft.responded_at),
                "response_version",
            )
        if draft.utility_code != "ELEC":
            return _err("invalid_utility_code", "Only utility_code ELEC may be exported.", "utility_code")

        notice, error = self._current_notification(draft.notification_id, draft.notification_version)
        if error is not None:
            return error
        if notice.ticket_version != draft.ticket_version:
            return _err(
                "ticket_version_mismatch",
                "Response %s v%s cites ticket_version %s but notification %s v%s carries ticket_version %s."
                % (
                    response_id,
                    response_version,
                    draft.ticket_version,
                    draft.notification_id,
                    draft.notification_version,
                    notice.ticket_version,
                ),
                "ticket_version",
            )

        for resp in self._responses_for(draft.notification_id, draft.notification_version):
            if (
                resp.status == "CANCELLED"
                and resp.responded_at is not None
                and resp.response_version != draft.response_version
            ):
                return _err(
                    "response_cancelled_terminal",
                    "A CANCELLED response was already exported for %s v%s; no later version may be exported."
                    % (draft.notification_id, draft.notification_version),
                    "notification_version",
                )

        if notice.status == "CANCELLED" and draft.status != "CANCELLED":
            return _err(
                "notification_cancelled",
                "Notification %s v%s is CANCELLED; only status CANCELLED may be exported."
                % (draft.notification_id, draft.notification_version),
                "status",
            )
        if notice.status == "SENT" and draft.status == "CANCELLED":
            return _err(
                "invalid_status",
                "status CANCELLED may only be exported for a notification version whose status is CANCELLED.",
                "status",
            )

        field_error = self._validate_response_fields(
            notice,
            draft.status,
            draft.completed_at,
            draft.expected_completion_date,
            draft.marked_by,
            draft.remarks,
        )
        if field_error is not None:
            return field_error

        current_check = self._current_check(draft.notification_id, draft.notification_version)
        if draft.status == "MARKED":
            if current_check is None or current_check.determination != "FACILITY_PRESENT":
                return _err(
                    "plant_check_required",
                    "MARKED export requires the current plant check for %s v%s to be FACILITY_PRESENT."
                    % (draft.notification_id, draft.notification_version),
                    "status",
                )
        elif draft.status == "NO_CONFLICT":
            if current_check is None or current_check.determination != "NO_FACILITY":
                return _err(
                    "plant_check_required",
                    "NO_CONFLICT export requires the current plant check for %s v%s to be NO_FACILITY."
                    % (draft.notification_id, draft.notification_version),
                    "status",
                )

        candidate = self.config.model_copy(deep=True)
        exported = candidate.positive_responses[key]
        exported.responded_at = self.config.current_time
        exported.plant_check_id = (
            current_check.check_id if draft.status in ("MARKED", "NO_CONFLICT") and current_check else None
        )
        self._commit(candidate)
        return self._wire_payload(self.config.positive_responses[key])

    @tool
    def get_positive_response(self, response_id: str) -> dict:
        """Read every version of one response_id with currentness, staleness, and lateness.

        Read-only; earlier versions remain audit history. A version is current only when it is bound
        to the highest received notification_version for its notification_id and is the highest
        response_version for that notification version. A current exported MARKED or NO_CONFLICT is
        stale when the current plant check for that notification version differs from the one used.
        Lateness compares completed_at's America/Denver date against the notification's
        must_be_located_by.

        Args:
            response_id: RSP-YYYY-NNNN-ELEC whose versions are read.

        Returns:
            A dict with response_id and versions ordered ascending; each version holds every wire
            field plus plant_check_id, responded_at, is_current, is_stale, and is_late.
        """
        if not _non_empty_str(response_id):
            return _err("invalid_field", "response_id must be a non-empty string.", "response_id")
        versions = sorted(
            (
                resp
                for resp in self.config.positive_responses.values()
                if resp.response_id == response_id
            ),
            key=lambda resp: resp.response_version,
        )
        if not versions:
            return _err(
                "not_found",
                "No positive response exists with response_id %r." % (response_id,),
                "response_id",
            )

        rows = []
        for resp in versions:
            notification_id = resp.notification_id
            latest_versions = [
                item.notification_version
                for item in self.config.received_notifications.values()
                if item.notification_id == notification_id
            ]
            current_notification_version = max(latest_versions) if latest_versions else None
            bound_versions = [
                item.response_version
                for item in self.config.positive_responses.values()
                if item.response_id == response_id
                and item.notification_version == current_notification_version
            ]
            is_current = (
                current_notification_version is not None
                and resp.notification_version == current_notification_version
                and resp.response_version == max(bound_versions)
            )
            current_check = self._current_check(notification_id, resp.notification_version)
            current_check_id = current_check.check_id if current_check is not None else None
            is_stale = (
                resp.responded_at is not None
                and resp.status in ("MARKED", "NO_CONFLICT")
                and resp.plant_check_id != current_check_id
            )

            is_late = False
            notice = self.config.received_notifications.get(
                _key(notification_id, resp.notification_version)
            )
            if notice is not None and resp.completed_at is not None:
                completed_dt, completed_err = _parse_utc(resp.completed_at, "completed_at")
                deadline, deadline_err = _parse_date_value(
                    notice.must_be_located_by, "must_be_located_by"
                )
                if completed_err is None and deadline_err is None:
                    is_late = _denver_date(completed_dt) > deadline

            row = self._wire_payload(resp)
            row["plant_check_id"] = resp.plant_check_id
            row["is_current"] = is_current
            row["is_stale"] = is_stale
            row["is_late"] = is_late
            rows.append(row)
        return {"response_id": response_id, "versions": rows}


TOOL_CLASS = RedstonePower
