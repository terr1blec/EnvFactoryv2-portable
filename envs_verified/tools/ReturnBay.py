"""ReturnBay — the return check-in desk of the Alder Commons car-sharing cooperative."""

import math
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union, get_args

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is stdlib on supported runtimes
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None


TIME_ZONE_NAME = "America/Los_Angeles"
OPENING_TIME = "2026-07-24T16:00:00-07:00"
DEFAULT_YARD = "AC_MAIN"

CleanlinessGrade = Literal["clean", "normal_use", "needs_cleaning", "excessive_soiling"]
ConditionCode = Literal[
    "no_new_damage",
    "scratch",
    "dent",
    "cracked_glass",
    "trim_missing",
    "tire_wear",
    "interior_stain",
    "odor_smoke",
    "pet_hair",
    "trash_left",
    "personal_items_left",
]
ComponentCode = Literal[
    "brakes",
    "tires_wheels",
    "lights",
    "engine",
    "transmission",
    "steering_suspension",
    "high_voltage_battery",
    "climate_control",
    "infotainment",
    "body_damage",
    "safety_system",
    "other",
]

CLEANLINESS_GRADE_CODES = list(get_args(CleanlinessGrade))
CONDITION_CODE_VALUES = list(get_args(ConditionCode))
COMPONENT_CODE_VALUES = list(get_args(ComponentCode))
CASE_STATUSES = ["open", "issued", "discarded", "voided"]
TICKET_STATUSES = ["issued", "superseded", "voided"]
FAULT_STATUSES = ["active", "withdrawn"]

YARD_CATALOGUE = [
    {"code": "AC_MAIN", "label": "Alder Commons main lot, Tacoma"},
    {"code": "AC_SOUTH", "label": "Alder Commons south overflow lot, Tacoma"},
]

CLEANLINESS_CATALOGUE = [
    {
        "code": "clean",
        "label": "Clean",
        "meaning": "Returned as it went out; no cleaning needed.",
    },
    {
        "code": "normal_use",
        "label": "Normal use",
        "meaning": "Ordinary use for the trip; no cleaning fee basis.",
    },
    {
        "code": "needs_cleaning",
        "label": "Needs cleaning",
        "meaning": "Interior or exterior needs a standard cleaning pass before the next rental.",
    },
    {
        "code": "excessive_soiling",
        "label": "Excessive soiling",
        "meaning": "Soiling beyond ordinary use that needs special cleaning before the next rental.",
    },
]


class _Refusal(Exception):
    """Internal control-flow exception carrying a public refusal envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        self.code = code
        self.message = message
        self.field = field
        self.payload = {"error": {"code": code, "message": message, "field": field}}
        super().__init__(message)


def _refuse(code: str, message: str, field: Optional[str] = None) -> None:
    raise _Refusal(code, message, field)


def _tz(name: str = TIME_ZONE_NAME):
    if ZoneInfo is not None:
        try:
            return ZoneInfo(name)
        except Exception:  # pragma: no cover - fall back to the fixed scope offset
            pass
    return timezone(timedelta(hours=-7))


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_tz())
    return parsed


def _format_instant(moment: datetime, tz_name: str = TIME_ZONE_NAME) -> str:
    return moment.astimezone(_tz(tz_name)).isoformat()


def _is_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, ValueError):  # pragma: no cover
        return False


# --------------------------------------------------------------------------- #
# Reference data
# --------------------------------------------------------------------------- #
class Yard(BaseModel):
    code: str = Field(description="Return point code.")
    label: str = Field(description="Human readable yard label.")


class CleanlinessGradeInfo(BaseModel):
    code: CleanlinessGrade = Field(description="Cleanliness grade code.")
    label: str = Field(description="Human readable grade label.")
    meaning: str = Field(description="One-line meaning that makes the grade defensible.")


class StatusVocabularies(BaseModel):
    case: List[Literal["open", "issued", "discarded", "voided"]] = Field(
        default_factory=lambda: list(CASE_STATUSES), description="Return case statuses."
    )
    ticket: List[Literal["issued", "superseded", "voided"]] = Field(
        default_factory=lambda: list(TICKET_STATUSES), description="Return ticket statuses."
    )
    fault: List[Literal["active", "withdrawn"]] = Field(
        default_factory=lambda: list(FAULT_STATUSES), description="Fault observation statuses."
    )


class OdometerBounds(BaseModel):
    min_miles: float = Field(default=0.0, description="Lowest plausible odometer reading in miles.")
    max_miles: float = Field(default=999999.9, description="Highest plausible odometer reading in miles.")


class ReturnUnits(BaseModel):
    distance: str = Field(default="miles (decimal)", description="Distance unit.")
    fuel_or_charge: str = Field(default="percent 0-100", description="Fuel or charge unit.")
    money: str = Field(default="none recorded by ReturnBay", description="Money handling note.")


class ReturnReferenceData(BaseModel):
    yards: List[Yard] = Field(
        default_factory=lambda: [Yard(**row) for row in YARD_CATALOGUE],
        description="Return point codes with labels.",
    )
    cleanliness_grades: List[CleanlinessGradeInfo] = Field(
        default_factory=lambda: [CleanlinessGradeInfo(**row) for row in CLEANLINESS_CATALOGUE],
        description="Cleanliness grades with meanings.",
    )
    condition_codes: List[ConditionCode] = Field(
        default_factory=lambda: list(CONDITION_CODE_VALUES),
        description="Cosmetic and housekeeping condition codes.",
    )
    fault_component_codes: List[ComponentCode] = Field(
        default_factory=lambda: list(COMPONENT_CODE_VALUES),
        description="Fault component codes handed to ServiceBay.",
    )
    status_vocabularies: StatusVocabularies = Field(
        default_factory=StatusVocabularies, description="Closed status vocabularies."
    )
    odometer_bounds: OdometerBounds = Field(
        default_factory=OdometerBounds, description="Odometer plausibility bounds in miles."
    )
    time_zone: str = Field(default=TIME_ZONE_NAME, description="Presentation time zone.")
    units: ReturnUnits = Field(default_factory=ReturnUnits, description="Units used by this member.")


# --------------------------------------------------------------------------- #
# Records
# --------------------------------------------------------------------------- #
class ChangedField(BaseModel):
    field: str = Field(description="Name of the changed field.")
    prior: Optional[Union[bool, int, float, str, List[str]]] = Field(
        default=None, description="Value before the change."
    )
    new: Optional[Union[bool, int, float, str, List[str]]] = Field(
        default=None, description="Value after the change."
    )


class ReturnCase(BaseModel):
    case_reference: str = Field(description="Local case identifier, RC-000001 style.")
    booking_reference: str = Field(description="Opaque BookingBoard booking reference copied at open.")
    fleet_number: str = Field(description="Opaque VehicleYard fleet number copied at open.")
    status: Literal["open", "issued", "discarded", "voided"] = Field(
        default="open", description="open | issued | discarded | voided."
    )
    return_yard_code: str = Field(default=DEFAULT_YARD, description="Return point code.")
    opened_at: str = Field(description="Receipt instant when the case was opened.")
    updated_at: str = Field(description="Receipt instant of the last accepted change.")
    revision: int = Field(default=1, description="Starts at 1 and increments on every accepted change.")
    returned_at: Optional[str] = Field(default=None, description="Business return time, America/Los_Angeles.")
    odometer_miles: Optional[float] = Field(default=None, description="Return odometer reading in miles.")
    fuel_level_percent: Optional[int] = Field(default=None, description="Fuel or charge level at return, 0-100.")
    cleanliness_grade: Optional[CleanlinessGrade] = Field(default=None, description="Cleanliness grade code.")
    condition_codes: List[ConditionCode] = Field(
        default_factory=list, description="Cosmetic and housekeeping condition codes."
    )
    notes: Optional[str] = Field(default=None, description="Attendant remark about the return.")
    issued_ticket_reference: Optional[str] = Field(default=None, description="Reference of the case's current ticket.")
    discarded_at: Optional[str] = Field(default=None, description="Receipt instant of the discard.")
    discard_reason: Optional[str] = Field(default=None, description="Reason supplied when discarding.")


class ReturnTicket(BaseModel):
    ticket_reference: str = Field(description="New reference on every version, RT-000001 style.")
    ticket_version: int = Field(description="1 for the first issue, incremented per correction version.")
    case_reference: str = Field(description="Return case this version was frozen from.")
    booking_reference: str = Field(description="Copied booking reference; the version grouping key.")
    fleet_number: str = Field(description="Copied fleet number; the odometer baseline key.")
    status: Literal["issued", "superseded", "voided"] = Field(description="issued | superseded | voided.")
    returned_at: str = Field(description="Business return time frozen into this version.")
    received_at: str = Field(description="Immutable system receipt instant for this version.")
    odometer_miles: float = Field(description="Return odometer in miles for this version.")
    fuel_level_percent: int = Field(description="Fuel or charge level at return, 0-100.")
    cleanliness_grade: CleanlinessGrade = Field(description="Cleanliness grade for this version.")
    condition_codes: List[ConditionCode] = Field(
        default_factory=list, description="Condition codes frozen into this version."
    )
    condition_summary: str = Field(description="Derived human readable condition summary.")
    fault_reported: bool = Field(description="True when at least one active fault observation was frozen.")
    fault_summary: str = Field(description="Derived human readable fault summary.")
    fault_references: List[str] = Field(
        default_factory=list, description="Active fault observation references frozen into this version."
    )
    return_yard_code: str = Field(description="Return point code carried from the case.")
    notes: Optional[str] = Field(default=None, description="Attendant remark carried from the case.")
    issued_at: str = Field(description="Receipt instant of this version's issuance.")
    supersedes_ticket_reference: Optional[str] = Field(default=None, description="Version this one replaced.")
    superseded_by_ticket_reference: Optional[str] = Field(default=None, description="Replacement version.")
    correction_reason: Optional[str] = Field(default=None, description="Reason for the correction version.")
    voided_at: Optional[str] = Field(default=None, description="Receipt instant of the terminal void.")
    void_reason: Optional[str] = Field(default=None, description="Reason for the terminal void.")


class FaultObservation(BaseModel):
    fault_reference: str = Field(description="Local fault identifier, FLT-000001 style.")
    case_reference: str = Field(description="Return case the observation belongs to.")
    component_code: ComponentCode = Field(description="Component code from the fault catalogue.")
    description: str = Field(description="What the attendant saw, heard or felt.")
    observed_at: str = Field(description="When the fault was observed, America/Los_Angeles.")
    vehicle_operable: bool = Field(description="Whether the vehicle could still be driven.")
    warning_indicator_lit: bool = Field(description="Whether a warning indicator was lit.")
    recorded_at: str = Field(description="Immutable receipt instant when the observation was recorded.")
    status: Literal["active", "withdrawn"] = Field(description="active | withdrawn.")
    withdrawal_reason: Optional[str] = Field(default=None, description="Reason supplied when withdrawn.")


class ReturnEvent(BaseModel):
    event_reference: str = Field(description="Local event identifier, EV-000001 style.")
    subject_reference: str = Field(description="The case_reference or ticket_reference the event belongs to.")
    subject_type: Literal["case", "ticket"] = Field(description="case | ticket.")
    event_type: Literal[
        "case_opened",
        "case_updated",
        "fault_recorded",
        "fault_withdrawn",
        "case_discarded",
        "ticket_issued",
        "ticket_corrected",
        "ticket_voided",
    ] = Field(description="Kind of change recorded.")
    occurred_at: str = Field(description="Receipt instant of the event.")
    reason: Optional[str] = Field(default=None, description="Reason supplied with the change, when required.")
    changed_fields: List[ChangedField] = Field(
        default_factory=list, description="Field, prior and new values for each changed field."
    )


class ReturnBayState(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Current instant of the simulation clock.")
    case_seq: int = Field(default=0, description="Return case reference counter.")
    ticket_seq: int = Field(default=0, description="Return ticket reference counter.")
    fault_seq: int = Field(default=0, description="Fault observation reference counter.")
    event_seq: int = Field(default=0, description="Return event reference counter.")
    return_cases: Dict[str, ReturnCase] = Field(default_factory=dict, description="Return cases by case_reference.")
    return_tickets: Dict[str, ReturnTicket] = Field(
        default_factory=dict, description="Return ticket versions by ticket_reference."
    )
    fault_observations: Dict[str, FaultObservation] = Field(
        default_factory=dict, description="Fault observations by fault_reference."
    )
    return_events: Dict[str, ReturnEvent] = Field(
        default_factory=dict, description="Append-only events by event_reference."
    )
    reference_data: ReturnReferenceData = Field(
        default_factory=ReturnReferenceData, description="Fixed local catalogues."
    )


DATABASE_SCHEMA = [
    Yard,
    CleanlinessGradeInfo,
    StatusVocabularies,
    OdometerBounds,
    ReturnUnits,
    ReturnReferenceData,
    ChangedField,
    ReturnCase,
    ReturnTicket,
    FaultObservation,
    ReturnEvent,
    ReturnBayState,
]


AUTHORING_POLICY = {
    "seed": [
        "/return_cases",
        "/return_tickets",
        "/fault_observations",
        "/return_events",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/case_seq",
        "/ticket_seq",
        "/fault_seq",
        "/event_seq",
        "/reference_data",
        "/return_cases/*/case_reference",
        "/return_cases/*/booking_reference",
        "/return_cases/*/fleet_number",
        "/return_tickets/*/ticket_reference",
        "/return_tickets/*/booking_reference",
        "/return_tickets/*/fleet_number",
        "/fault_observations/*/fault_reference",
        "/return_events/*/event_reference",
    ],
    "collections": {
        "/return_cases": {
            "key": "case_reference",
            "counter": "/case_seq",
            "counter_prefix": "RC-",
            "counter_offset": 0,
        },
        "/return_tickets": {
            "key": "ticket_reference",
            "counter": "/ticket_seq",
            "counter_prefix": "RT-",
            "counter_offset": 0,
        },
        "/fault_observations": {
            "key": "fault_reference",
            "counter": "/fault_seq",
            "counter_prefix": "FLT-",
            "counter_offset": 0,
        },
        "/return_events": {
            "key": "event_reference",
            "counter": "/event_seq",
            "counter_prefix": "EV-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for Seed/Advance authoring of ReturnBay state."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance', got {mode!r}")
    cases = after.get("return_cases") or {}
    tickets = after.get("return_tickets") or {}
    faults = after.get("fault_observations") or {}
    issued_by_booking: Dict[str, str] = {}
    for key, row in tickets.items():
        case_ref = row.get("case_reference")
        if case_ref not in cases:
            raise ValueError(
                f"return_tickets[{key}].case_reference {case_ref!r} does not match any return case; "
                "use the case_reference of an existing return case."
            )
        if row.get("status") == "issued":
            booking = row.get("booking_reference")
            if booking in issued_by_booking:
                raise ValueError(
                    f"return_tickets[{key}].booking_reference {booking!r} already has current ticket "
                    f"{issued_by_booking[booking]}; a booking may have at most one issued ticket."
                )
            issued_by_booking[booking] = key
    for key, row in faults.items():
        case_ref = row.get("case_reference")
        if case_ref not in cases:
            raise ValueError(
                f"fault_observations[{key}].case_reference {case_ref!r} does not match any return case; "
                "use the case_reference of an existing return case."
            )
    for key, row in cases.items():
        ticket_ref = row.get("issued_ticket_reference")
        if ticket_ref is not None and ticket_ref not in tickets:
            raise ValueError(
                f"return_cases[{key}].issued_ticket_reference {ticket_ref!r} does not match any return ticket; "
                "use the ticket_reference of an existing ticket version or null."
            )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
class ReturnBay:
    """Return check-in desk for the Alder Commons car-sharing cooperative."""

    def __init__(self, config: dict):
        self.config = ReturnBayState(**config)

    # ----------------------------- helpers ----------------------------- #
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_stamp(self) -> str:
        return _format_instant(self._now())

    def _yard_codes(self) -> List[str]:
        return [yard.code for yard in self.config.reference_data.yards]

    def _allocate(self, prefix: str, seq_field: str, taken) -> str:
        number = getattr(self.config, seq_field)
        while True:
            number += 1
            reference = f"{prefix}-{number:06d}"
            if reference not in taken:
                break
        setattr(self.config, seq_field, number)
        return reference

    def _taken_case_refs(self):
        return set(self.config.return_cases.keys())

    def _taken_ticket_refs(self):
        refs = set(self.config.return_tickets.keys())
        for case in self.config.return_cases.values():
            if case.issued_ticket_reference:
                refs.add(case.issued_ticket_reference)
        for ticket in self.config.return_tickets.values():
            if ticket.supersedes_ticket_reference:
                refs.add(ticket.supersedes_ticket_reference)
            if ticket.superseded_by_ticket_reference:
                refs.add(ticket.superseded_by_ticket_reference)
        return refs

    def _taken_fault_refs(self):
        refs = set(self.config.fault_observations.keys())
        for ticket in self.config.return_tickets.values():
            for ref in ticket.fault_references:
                refs.add(ref)
        return refs

    def _taken_event_refs(self):
        return set(self.config.return_events.keys())

    def _make_event(self, subject_reference, subject_type, event_type, occurred_at, reason, changed_fields):
        reference = self._allocate("EV", "event_seq", self._taken_event_refs())
        return ReturnEvent(
            event_reference=reference,
            subject_reference=subject_reference,
            subject_type=subject_type,
            event_type=event_type,
            occurred_at=occurred_at,
            reason=reason,
            changed_fields=list(changed_fields),
        )

    def _require_identifier(self, value, field_name: str) -> str:
        if not isinstance(value, str) or not value.strip():
            _refuse("blank_identifier", f"{field_name} is required and must not be blank.", field_name)
        return value

    def _require_reason(self, value, field_name: str = "reason") -> str:
        if not isinstance(value, str) or not value.strip():
            _refuse("blank_reason", f"{field_name} is required and must not be blank.", field_name)
        return value

    def _business_instant(self, raw, field_name: str, future_code: str) -> str:
        if not isinstance(raw, str):
            _refuse("invalid_parameter", f"{field_name} must be an ISO 8601 date-time string.", field_name)
        try:
            moment = _parse_instant(raw)
        except Exception:
            _refuse(
                "invalid_datetime",
                f"{field_name} {raw!r} is not a valid ISO 8601 date-time.",
                field_name,
            )
        if moment > self._now():
            _refuse(
                future_code,
                f"{field_name} {raw} is later than the current clock {self.config.current_time}.",
                field_name,
            )
        return _format_instant(moment)

    def _yard_value(self, raw, field_name: str = "return_yard_code") -> str:
        if not isinstance(raw, str):
            _refuse("invalid_parameter", f"{field_name} must be a string.", field_name)
        if raw not in self._yard_codes():
            _refuse("unknown_yard_code", f"Unknown return yard code {raw!r}.", field_name)
        return raw

    def _cleanliness_value(self, raw, field_name: str = "cleanliness_grade") -> str:
        if not isinstance(raw, str):
            _refuse("invalid_parameter", f"{field_name} must be a string.", field_name)
        if raw not in CLEANLINESS_GRADE_CODES:
            _refuse("unknown_cleanliness_grade", f"Unknown cleanliness grade {raw!r}.", field_name)
        return raw

    def _component_value(self, raw, field_name: str = "component_code") -> str:
        if not isinstance(raw, str):
            _refuse("invalid_parameter", f"{field_name} must be a string.", field_name)
        if raw not in COMPONENT_CODE_VALUES:
            _refuse("unknown_component_code", f"Unknown fault component code {raw!r}.", field_name)
        return raw

    def _condition_codes_value(self, raw, field_name: str = "condition_codes") -> List[str]:
        if not isinstance(raw, list):
            _refuse("invalid_parameter", f"{field_name} must be an array of condition codes.", field_name)
        values: List[str] = []
        for item in raw:
            if not isinstance(item, str):
                _refuse("invalid_parameter", f"Every entry of {field_name} must be a string code.", field_name)
            if item not in CONDITION_CODE_VALUES:
                _refuse("unknown_condition_code", f"Unknown condition code {item!r}.", field_name)
            if item not in values:
                values.append(item)
        return values

    def _notes_value(self, raw, field_name: str = "notes") -> str:
        if not isinstance(raw, str):
            _refuse("invalid_parameter", f"{field_name} must be a string.", field_name)
        return raw

    def _fuel_value(self, raw, field_name: str = "fuel_level_percent") -> int:
        if isinstance(raw, bool) or not isinstance(raw, int):
            _refuse("invalid_parameter", f"{field_name} must be a whole number from 0 to 100.", field_name)
        if raw < 0 or raw > 100:
            _refuse("fuel_level_out_of_range", f"{field_name} {raw} is outside 0 to 100 percent.", field_name)
        return raw

    def _baseline_ticket(self, fleet_number: str, exclude_ticket_reference: Optional[str] = None):
        best = None
        for ticket in self.config.return_tickets.values():
            if ticket.fleet_number != fleet_number or ticket.status != "issued":
                continue
            if exclude_ticket_reference and ticket.ticket_reference == exclude_ticket_reference:
                continue
            if best is None:
                best = ticket
                continue
            if ticket.odometer_miles > best.odometer_miles:
                best = ticket
            elif ticket.odometer_miles == best.odometer_miles and ticket.ticket_reference > best.ticket_reference:
                best = ticket
        return best

    def _odometer_value(self, raw, fleet_number: str, field_name: str = "odometer_miles",
                        exclude_ticket_reference: Optional[str] = None) -> float:
        if not _is_number(raw):
            _refuse("invalid_parameter", f"{field_name} must be a finite number of miles.", field_name)
        value = float(raw)
        bounds = self.config.reference_data.odometer_bounds
        if value < bounds.min_miles or value > bounds.max_miles:
            _refuse(
                "odometer_out_of_bounds",
                f"{field_name} {value} is outside the plausible range {bounds.min_miles} to "
                f"{bounds.max_miles} miles.",
                field_name,
            )
        best = self._baseline_ticket(fleet_number, exclude_ticket_reference)
        if best is not None and value < best.odometer_miles:
            _refuse(
                "odometer_below_baseline",
                f"{field_name} {value} is below the current baseline {best.odometer_miles} miles for "
                f"fleet number {fleet_number}; correct or void the earlier ticket first.",
                field_name,
            )
        return value

    def _get_case(self, case_reference) -> ReturnCase:
        reference = self._require_identifier(case_reference, "case_reference")
        case = self.config.return_cases.get(reference)
        if case is None:
            _refuse("case_not_found", f"No return case with reference {reference}.", "case_reference")
        return case

    def _get_open_case(self, case_reference) -> ReturnCase:
        case = self._get_case(case_reference)
        if case.status != "open":
            _refuse(
                "case_not_open",
                f"Case {case.case_reference} has status {case.status} and cannot be edited; "
                "issued tickets change only through a correction or void.",
                "case_reference",
            )
        return case

    def _current_ticket_for_booking(self, booking_reference: str):
        for ticket in self.config.return_tickets.values():
            if ticket.booking_reference == booking_reference and ticket.status == "issued":
                return ticket
        return None

    def _active_faults(self, case_reference: str) -> List[FaultObservation]:
        rows = [
            fault
            for fault in self.config.fault_observations.values()
            if fault.case_reference == case_reference and fault.status == "active"
        ]
        rows.sort(key=lambda fault: fault.fault_reference)
        return rows

    def _condition_summary(self, cleanliness: str, codes: List[str]) -> str:
        if codes:
            return f"{cleanliness}; condition: {', '.join(codes)}"
        return f"{cleanliness}; condition: none recorded"

    def _fault_summary(self, faults: List[FaultObservation]) -> str:
        if not faults:
            return "no faults reported"
        components = ", ".join(fault.component_code for fault in faults)
        return f"{len(faults)} fault(s) reported: {components}"

    # ----------------------------- tools ----------------------------- #
    @tool
    def get_return_reference_data(self) -> dict:
        """Returns the closed local catalogues the return attendant fills a check-in from.

        Returns:
            Dict with yards, cleanliness_grades, condition_codes, fault_component_codes,
            status_vocabularies, odometer_bounds, time_zone and units; every validating tool refuses
            values outside these catalogues.
        """
        return self.config.reference_data.model_dump()

    @tool
    def open_return_case(
        self,
        booking_reference: str,
        fleet_number: str,
        return_yard_code: Optional[str] = DEFAULT_YARD,
    ) -> dict:
        """Starts a check-in for a returning vehicle and issues the case reference other tools need.

        Args:
            booking_reference: Opaque BookingBoard booking reference for the trip being checked in.
            fleet_number: Opaque VehicleYard fleet number of the vehicle that was released, e.g. AC-07.
            return_yard_code: Return point code from get_return_reference_data; defaults to AC_MAIN.

        Returns:
            The new ReturnCase with case_reference, status open, return_yard_code, opened_at, revision
            and empty observations; pass case_reference to update_return_case and record_return_fault.
        """
        try:
            booking = self._require_identifier(booking_reference, "booking_reference")
            fleet = self._require_identifier(fleet_number, "fleet_number")
            yard = DEFAULT_YARD if return_yard_code is None else self._yard_value(return_yard_code)

            for case in self.config.return_cases.values():
                if case.status == "open" and case.booking_reference == booking:
                    _refuse(
                        "booking_already_open",
                        f"Booking {booking} already has open return case {case.case_reference}.",
                        "booking_reference",
                    )
            current = self._current_ticket_for_booking(booking)
            if current is not None:
                _refuse(
                    "booking_has_current_ticket",
                    f"Booking {booking} already has current return ticket {current.ticket_reference}; "
                    "correct or void it before opening a new case.",
                    "booking_reference",
                )
            for case in self.config.return_cases.values():
                if case.status == "open" and case.fleet_number == fleet:
                    _refuse(
                        "fleet_already_open",
                        f"Fleet number {fleet} already has open return case {case.case_reference}.",
                        "fleet_number",
                    )

            case_reference = self._allocate("RC", "case_seq", self._taken_case_refs())
            stamp = self._now_stamp()
            case = ReturnCase(
                case_reference=case_reference,
                booking_reference=booking,
                fleet_number=fleet,
                status="open",
                return_yard_code=yard,
                opened_at=stamp,
                updated_at=stamp,
                revision=1,
            )
            event = self._make_event(case_reference, "case", "case_opened", stamp, None, [])
            self.config.return_cases[case_reference] = case
            self.config.return_events[event.event_reference] = event
            return case.model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def update_return_case(
        self,
        case_reference: str,
        returned_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        odometer_miles: Optional[float] = None,
        fuel_level_percent: Optional[int] = None,
        cleanliness_grade: Optional[str] = None,
        condition_codes: Optional[List[str]] = None,
        notes: Optional[str] = None,
        return_yard_code: Optional[str] = None,
    ) -> dict:
        """Records or fixes the observations read off the vehicle during an open check-in.

        Args:
            case_reference: Open case to edit, from open_return_case or list_return_cases.
            returned_at: Actual business return time, ISO 8601 with -07:00 offset; not later than the
                current clock. ReturnBay never judges lateness.
            odometer_miles: Return odometer in miles; at or above the fleet number's current baseline
                and within the reference bounds.
            fuel_level_percent: Fuel or charge level at return, whole percent 0 to 100.
            cleanliness_grade: Grade code from the cleanliness catalogue.
            condition_codes: Full replacement list of catalogue condition codes; [] clears the list.
            notes: Free-text attendant remark, carried onto the issued ticket.
            return_yard_code: Return point code from the yard catalogue, replacing the value set at open.

        Returns:
            The updated ReturnCase with its new revision, updated_at and stored observations; the
            case stays open until issue_return_ticket or discard_return_case.
        """
        try:
            case = self._get_open_case(case_reference)
            changes: Dict[str, Union[str, float, int, List[str]]] = {}
            if returned_at is not None:
                changes["returned_at"] = self._business_instant(
                    returned_at, "returned_at", "returned_at_in_future"
                )
            if odometer_miles is not None:
                changes["odometer_miles"] = self._odometer_value(odometer_miles, case.fleet_number)
            if fuel_level_percent is not None:
                changes["fuel_level_percent"] = self._fuel_value(fuel_level_percent)
            if cleanliness_grade is not None:
                changes["cleanliness_grade"] = self._cleanliness_value(cleanliness_grade)
            if condition_codes is not None:
                changes["condition_codes"] = self._condition_codes_value(condition_codes)
            if notes is not None:
                changes["notes"] = self._notes_value(notes)
            if return_yard_code is not None:
                changes["return_yard_code"] = self._yard_value(return_yard_code)
            if not changes:
                _refuse(
                    "no_fields_supplied",
                    "Supply at least one of returned_at, odometer_miles, fuel_level_percent, "
                    "cleanliness_grade, condition_codes, notes or return_yard_code.",
                    None,
                )

            prior_values = {name: getattr(case, name) for name in changes}
            effective = {
                name: value for name, value in changes.items() if prior_values[name] != value
            }
            if not effective:
                return case.model_dump()

            stamp = self._now_stamp()
            events = []
            for name, value in effective.items():
                events.append(
                    self._make_event(
                        case.case_reference,
                        "case",
                        "case_updated",
                        stamp,
                        None,
                        [ChangedField(field=name, prior=prior_values[name], new=value)],
                    )
                )

            candidate = case.model_copy(update=dict(effective))
            candidate.updated_at = stamp
            candidate.revision = case.revision + 1
            self.config.return_cases[candidate.case_reference] = candidate
            for event in events:
                self.config.return_events[event.event_reference] = event
            return candidate.model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_return_fault(
        self,
        case_reference: str,
        component_code: str,
        description: str,
        observed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        vehicle_operable: bool,
        warning_indicator_lit: bool,
    ) -> dict:
        """Records one observed mechanical or safety fault on an open case for ServiceBay to classify.

        Args:
            case_reference: Open case the observation belongs to.
            component_code: Single component code from the fault component catalogue.
            description: What the attendant saw, heard or felt; must not be blank.
            observed_at: When the fault was observed, ISO 8601 with -07:00 offset; not later than the
                current clock.
            vehicle_operable: Whether the vehicle could still be driven; an observation, not a severity.
            warning_indicator_lit: Whether a warning indicator was lit at the time of observation.

        Returns:
            The FaultObservation with its fault_reference, recorded_at and status active; use the
            reference with withdraw_fault_observation before the case is issued.
        """
        try:
            case = self._get_open_case(case_reference)
            component = self._component_value(component_code)
            if not isinstance(description, str) or not description.strip():
                _refuse("blank_description", "description is required and must not be blank.", "description")
            if not isinstance(vehicle_operable, bool):
                _refuse("invalid_parameter", "vehicle_operable must be true or false.", "vehicle_operable")
            if not isinstance(warning_indicator_lit, bool):
                _refuse(
                    "invalid_parameter",
                    "warning_indicator_lit must be true or false.",
                    "warning_indicator_lit",
                )
            observed = self._business_instant(observed_at, "observed_at", "observed_at_in_future")

            stamp = self._now_stamp()
            fault_reference = self._allocate("FLT", "fault_seq", self._taken_fault_refs())
            fault = FaultObservation(
                fault_reference=fault_reference,
                case_reference=case.case_reference,
                component_code=component,
                description=description,
                observed_at=observed,
                vehicle_operable=vehicle_operable,
                warning_indicator_lit=warning_indicator_lit,
                recorded_at=stamp,
                status="active",
                withdrawal_reason=None,
            )
            event = self._make_event(
                case.case_reference, "case", "fault_recorded", stamp, None, []
            )
            candidate = case.model_copy(update={"updated_at": stamp, "revision": case.revision + 1})
            self.config.fault_observations[fault_reference] = fault
            self.config.return_cases[candidate.case_reference] = candidate
            self.config.return_events[event.event_reference] = event
            return fault.model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def withdraw_fault_observation(self, case_reference: str, fault_reference: str, reason: str) -> dict:
        """Retires a fault entered in error while its case is still open, keeping the row readable.

        Args:
            case_reference: Open case that holds the observation.
            fault_reference: Fault to withdraw, from record_return_fault or get_return_case.
            reason: Why the observation is retracted; must not be blank.

        Returns:
            The FaultObservation with status withdrawn and its withdrawal_reason; withdrawn rows are
            excluded from every later ticket's fault_references and fault_summary.
        """
        try:
            case = self._get_open_case(case_reference)
            reference = self._require_identifier(fault_reference, "fault_reference")
            fault = self.config.fault_observations.get(reference)
            if fault is None or fault.case_reference != case.case_reference:
                _refuse(
                    "fault_not_found",
                    f"No fault observation {reference} on case {case.case_reference}.",
                    "fault_reference",
                )
            if fault.status == "withdrawn":
                _refuse(
                    "fault_already_withdrawn",
                    f"Fault {fault.fault_reference} is already withdrawn.",
                    "fault_reference",
                )
            reason_text = self._require_reason(reason)
            stamp = self._now_stamp()
            withdrawn = fault.model_copy(
                update={"status": "withdrawn", "withdrawal_reason": reason_text}
            )
            event = self._make_event(
                case.case_reference, "case", "fault_withdrawn", stamp, reason_text, []
            )
            candidate = case.model_copy(update={"updated_at": stamp, "revision": case.revision + 1})
            self.config.fault_observations[withdrawn.fault_reference] = withdrawn
            self.config.return_cases[candidate.case_reference] = candidate
            self.config.return_events[event.event_reference] = event
            return withdrawn.model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def discard_return_case(self, case_reference: str, reason: str) -> dict:
        """Abandons an open draft that will never be issued so no ticket reaches other members.

        Args:
            case_reference: Open case to abandon.
            reason: Why the draft is abandoned, e.g. opened against the wrong booking reference;
                must not be blank.

        Returns:
            The ReturnCase with status discarded, discarded_at and discard_reason; it stays readable
            and its booking reference and fleet number are freed for a fresh open_return_case.
        """
        try:
            case = self._get_open_case(case_reference)
            reason_text = self._require_reason(reason)
            stamp = self._now_stamp()
            candidate = case.model_copy(
                update={
                    "status": "discarded",
                    "discarded_at": stamp,
                    "discard_reason": reason_text,
                    "updated_at": stamp,
                    "revision": case.revision + 1,
                }
            )
            event = self._make_event(
                case.case_reference, "case", "case_discarded", stamp, reason_text, []
            )
            self.config.return_cases[candidate.case_reference] = candidate
            self.config.return_events[event.event_reference] = event
            return candidate.model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def issue_return_ticket(self, case_reference: str) -> dict:
        """Freezes a completed open case into the immutable return ticket other members mirror.

        Args:
            case_reference: Open case holding returned_at, odometer_miles, fuel_level_percent and
                cleanliness_grade; its status becomes issued.

        Returns:
            The new ReturnTicket version 1 with ticket_reference, condition_summary, fault_reported,
            fault_summary and fault_references; quote ticket_reference downstream.
        """
        try:
            case = self._get_open_case(case_reference)
            for field_name in ("returned_at", "odometer_miles", "fuel_level_percent", "cleanliness_grade"):
                if getattr(case, field_name) is None:
                    _refuse(
                        "missing_observations",
                        f"Case {case.case_reference} cannot be issued: {field_name} is not recorded.",
                        field_name,
                    )
            current = self._current_ticket_for_booking(case.booking_reference)
            if current is not None:
                _refuse(
                    "booking_has_current_ticket",
                    f"Booking {case.booking_reference} already has current return ticket "
                    f"{current.ticket_reference}; correct or void it first.",
                    "booking_reference",
                )
            odometer = self._odometer_value(case.odometer_miles, case.fleet_number)
            stamp = self._now_stamp()
            active = self._active_faults(case.case_reference)
            ticket_reference = self._allocate("RT", "ticket_seq", self._taken_ticket_refs())
            ticket = ReturnTicket(
                ticket_reference=ticket_reference,
                ticket_version=1,
                case_reference=case.case_reference,
                booking_reference=case.booking_reference,
                fleet_number=case.fleet_number,
                status="issued",
                returned_at=case.returned_at,
                received_at=stamp,
                odometer_miles=odometer,
                fuel_level_percent=case.fuel_level_percent,
                cleanliness_grade=case.cleanliness_grade,
                condition_codes=list(case.condition_codes),
                condition_summary=self._condition_summary(
                    case.cleanliness_grade, list(case.condition_codes)
                ),
                fault_reported=bool(active),
                fault_summary=self._fault_summary(active),
                fault_references=[fault.fault_reference for fault in active],
                return_yard_code=case.return_yard_code,
                notes=case.notes,
                issued_at=stamp,
                supersedes_ticket_reference=None,
                superseded_by_ticket_reference=None,
                correction_reason=None,
                voided_at=None,
                void_reason=None,
            )
            candidate = case.model_copy(
                update={
                    "status": "issued",
                    "issued_ticket_reference": ticket_reference,
                    "updated_at": stamp,
                    "revision": case.revision + 1,
                }
            )
            event = self._make_event(
                ticket_reference, "ticket", "ticket_issued", stamp, None, []
            )
            self.config.return_tickets[ticket_reference] = ticket
            self.config.return_cases[candidate.case_reference] = candidate
            self.config.return_events[event.event_reference] = event
            return ticket.model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def correct_return_ticket(
        self,
        ticket_reference: str,
        reason: str,
        returned_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        odometer_miles: Optional[float] = None,
        fuel_level_percent: Optional[int] = None,
        cleanliness_grade: Optional[str] = None,
        condition_codes: Optional[List[str]] = None,
        notes: Optional[str] = None,
        add_faults: Optional[List[Dict[str, Union[str, bool]]]] = None,
        withdraw_fault_references: Optional[List[str]] = None,
    ) -> dict:
        """Replaces a current ticket with a new version, leaving the superseded version readable.

        Args:
            ticket_reference: The current issued version to replace; superseded and voided versions
                are refused.
            reason: Why the ticket is corrected, e.g. odometer mistyped; must not be blank.
            returned_at: Replacement business return time, ISO 8601 with -07:00 offset; not later than
                the current clock.
            odometer_miles: Replacement return odometer in miles, checked against the fleet baseline
                excluding the version being replaced.
            fuel_level_percent: Replacement fuel or charge level, whole percent 0 to 100.
            cleanliness_grade: Replacement cleanliness grade code from the catalogue.
            condition_codes: Full replacement list of condition codes; [] clears the list.
            notes: Replacement attendant remark.
            add_faults: Faults discovered after issue; each object needs component_code, description,
                observed_at (ISO 8601, not later than the current clock), vehicle_operable and
                warning_indicator_lit.
            withdraw_fault_references: Fault references listed on this ticket to mark withdrawn as
                misstated.

        Returns:
            The replacement ReturnTicket with the incremented ticket_version, its new ticket_reference
            and supersedes_ticket_reference; the superseded version keeps its facts and links.
        """
        try:
            reference = self._require_identifier(ticket_reference, "ticket_reference")
            ticket = self.config.return_tickets.get(reference)
            if ticket is None:
                _refuse("ticket_not_found", f"No return ticket with reference {reference}.", "ticket_reference")
            reason_text = self._require_reason(reason)
            if ticket.status != "issued":
                _refuse(
                    "ticket_not_current",
                    f"Ticket {ticket.ticket_reference} is {ticket.status}; only the current issued version "
                    "can be corrected.",
                    "ticket_reference",
                )
            case = self.config.return_cases.get(ticket.case_reference)
            if case is None:
                _refuse(
                    "case_not_found",
                    f"Ticket {ticket.ticket_reference} refers to missing case {ticket.case_reference}.",
                    "ticket_reference",
                )

            updates: Dict[str, Union[str, float, int, List[str]]] = {}
            if returned_at is not None:
                updates["returned_at"] = self._business_instant(
                    returned_at, "returned_at", "returned_at_in_future"
                )
            if odometer_miles is not None:
                updates["odometer_miles"] = self._odometer_value(
                    odometer_miles, ticket.fleet_number, exclude_ticket_reference=ticket.ticket_reference
                )
            if fuel_level_percent is not None:
                updates["fuel_level_percent"] = self._fuel_value(fuel_level_percent)
            if cleanliness_grade is not None:
                updates["cleanliness_grade"] = self._cleanliness_value(cleanliness_grade)
            if condition_codes is not None:
                updates["condition_codes"] = self._condition_codes_value(condition_codes)
            if notes is not None:
                updates["notes"] = self._notes_value(notes)

            withdrawn_rows: List[FaultObservation] = []
            for raw_reference in withdraw_fault_references or []:
                if not isinstance(raw_reference, str):
                    _refuse(
                        "invalid_parameter",
                        "Every withdraw_fault_references entry must be a fault reference string.",
                        "withdraw_fault_references",
                    )
                if raw_reference not in ticket.fault_references:
                    _refuse(
                        "fault_not_found",
                        f"Fault {raw_reference} is not listed on ticket {ticket.ticket_reference}.",
                        "withdraw_fault_references",
                    )
                fault = self.config.fault_observations.get(raw_reference)
                if fault is None:
                    _refuse(
                        "fault_not_found",
                        f"No fault observation {raw_reference}.",
                        "withdraw_fault_references",
                    )
                if fault.status == "withdrawn":
                    _refuse(
                        "fault_already_withdrawn",
                        f"Fault {fault.fault_reference} is already withdrawn.",
                        "withdraw_fault_references",
                    )
                withdrawn_rows.append(fault)

            new_fault_inputs: List[Dict[str, Union[str, bool]]] = []
            stamp = self._now_stamp()
            for index, raw_item in enumerate(add_faults or []):
                if not isinstance(raw_item, dict):
                    _refuse(
                        "invalid_parameter",
                        f"add_faults[{index}] must be an object with component_code, description, "
                        "observed_at, vehicle_operable and warning_indicator_lit.",
                        "add_faults",
                    )
                item = dict(raw_item)
                component = self._component_value(item.get("component_code"), "component_code")
                description = item.get("description")
                if not isinstance(description, str) or not description.strip():
                    _refuse(
                        "blank_description",
                        f"add_faults[{index}].description is required and must not be blank.",
                        "description",
                    )
                observed = self._business_instant(
                    item.get("observed_at"), "observed_at", "observed_at_in_future"
                )
                operable = item.get("vehicle_operable")
                if not isinstance(operable, bool):
                    _refuse(
                        "invalid_parameter",
                        f"add_faults[{index}].vehicle_operable must be true or false.",
                        "vehicle_operable",
                    )
                indicator = item.get("warning_indicator_lit")
                if not isinstance(indicator, bool):
                    _refuse(
                        "invalid_parameter",
                        f"add_faults[{index}].warning_indicator_lit must be true or false.",
                        "warning_indicator_lit",
                    )
                new_fault_inputs.append(
                    {
                        "component_code": component,
                        "description": description,
                        "observed_at": observed,
                        "vehicle_operable": operable,
                        "warning_indicator_lit": indicator,
                    }
                )

            effective_updates = {
                name: value for name, value in updates.items() if getattr(ticket, name) != value
            }
            if not effective_updates and not withdrawn_rows and not new_fault_inputs:
                _refuse(
                    "no_changes_supplied",
                    "Supply at least one replacement value, added fault or withdrawn fault reference.",
                    None,
                )

            replacement = ticket.model_copy(update=dict(effective_updates))
            replacement.ticket_version = ticket.ticket_version + 1
            replacement.received_at = stamp
            replacement.issued_at = stamp
            replacement.status = "issued"
            replacement.supersedes_ticket_reference = ticket.ticket_reference
            replacement.superseded_by_ticket_reference = None
            replacement.correction_reason = reason_text
            replacement.voided_at = None
            replacement.void_reason = None

            retired = ticket.model_copy(
                update={"status": "superseded", "superseded_by_ticket_reference": ""}
            )
            case_updates: Dict[str, Union[str, int]] = {
                "issued_ticket_reference": "",
                "updated_at": stamp,
                "revision": case.revision + 1,
            }
            candidate_case = case.model_copy(update=case_updates)

            # Fault rows must exist before the ticket that lists them is serialized.
            taken_faults = self._taken_fault_refs()
            pending_faults: List[FaultObservation] = []
            for item in new_fault_inputs:
                fault_reference = self._allocate("FLT", "fault_seq", taken_faults)
                taken_faults.add(fault_reference)
                pending_faults.append(
                    FaultObservation(
                        fault_reference=fault_reference,
                        case_reference=case.case_reference,
                        component_code=item["component_code"],
                        description=item["description"],
                        observed_at=item["observed_at"],
                        vehicle_operable=item["vehicle_operable"],
                        warning_indicator_lit=item["warning_indicator_lit"],
                        recorded_at=stamp,
                        status="active",
                        withdrawal_reason=None,
                    )
                )
            for fault in withdrawn_rows:
                self.config.fault_observations[fault.fault_reference] = fault.model_copy(
                    update={"status": "withdrawn", "withdrawal_reason": reason_text}
                )
            for fault in pending_faults:
                self.config.fault_observations[fault.fault_reference] = fault

            active = self._active_faults(case.case_reference)
            replacement.condition_summary = self._condition_summary(
                replacement.cleanliness_grade, list(replacement.condition_codes)
            )
            replacement.fault_reported = bool(active)
            replacement.fault_summary = self._fault_summary(active)
            replacement.fault_references = [fault.fault_reference for fault in active]

            replacement_reference = self._allocate("RT", "ticket_seq", self._taken_ticket_refs())
            replacement.ticket_reference = replacement_reference
            retired.superseded_by_ticket_reference = replacement_reference
            candidate_case.issued_ticket_reference = replacement_reference

            events = []
            changed = [
                ChangedField(field=name, prior=getattr(ticket, name), new=value)
                for name, value in effective_updates.items()
            ]
            events.append(
                self._make_event(
                    replacement_reference, "ticket", "ticket_corrected", stamp, reason_text, changed
                )
            )
            for fault in pending_faults:
                events.append(
                    self._make_event(case.case_reference, "case", "fault_recorded", stamp, None, [])
                )
            for fault in withdrawn_rows:
                events.append(
                    self._make_event(
                        case.case_reference, "case", "fault_withdrawn", stamp, reason_text, []
                    )
                )

            self.config.return_tickets[retired.ticket_reference] = retired
            self.config.return_tickets[replacement_reference] = replacement
            self.config.return_cases[candidate_case.case_reference] = candidate_case
            for event in events:
                self.config.return_events[event.event_reference] = event
            return replacement.model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def void_return_ticket(self, ticket_reference: str, reason: str) -> dict:
        """Terminally retracts a current ticket recorded against the wrong booking or fleet number.

        Args:
            ticket_reference: The current issued version to retract.
            reason: Why the ticket is retracted, e.g. wrong fleet number; must not be blank.

        Returns:
            The ReturnTicket with status voided, voided_at and void_reason; it stops counting toward
            the fleet odometer baseline and the booking may be checked in again.
        """
        try:
            reference = self._require_identifier(ticket_reference, "ticket_reference")
            ticket = self.config.return_tickets.get(reference)
            if ticket is None:
                _refuse("ticket_not_found", f"No return ticket with reference {reference}.", "ticket_reference")
            if ticket.status == "voided":
                _refuse(
                    "ticket_already_voided",
                    f"Ticket {ticket.ticket_reference} is already voided.",
                    "ticket_reference",
                )
            if ticket.status != "issued":
                _refuse(
                    "ticket_not_current",
                    f"Ticket {ticket.ticket_reference} is superseded by "
                    f"{ticket.superseded_by_ticket_reference}; void the current version instead.",
                    "ticket_reference",
                )
            reason_text = self._require_reason(reason)
            stamp = self._now_stamp()
            voided = ticket.model_copy(
                update={"status": "voided", "voided_at": stamp, "void_reason": reason_text}
            )
            events = [self._make_event(reference, "ticket", "ticket_voided", stamp, reason_text, [])]
            case = self.config.return_cases.get(ticket.case_reference)
            candidate_case = None
            if case is not None:
                candidate_case = case.model_copy(
                    update={"status": "voided", "updated_at": stamp, "revision": case.revision + 1}
                )
            self.config.return_tickets[reference] = voided
            if candidate_case is not None:
                self.config.return_cases[candidate_case.case_reference] = candidate_case
            for event in events:
                self.config.return_events[event.event_reference] = event
            return voided.model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_return_cases(
        self,
        booking_reference: Optional[str] = None,
        fleet_number: Optional[str] = None,
        status: Optional[str] = None,
        returned_from: Optional[str] = None,
        returned_to: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Finds return cases and their case references by booking, fleet number, status or return date.

        Args:
            booking_reference: Exact BookingBoard booking reference to filter on.
            fleet_number: Exact VehicleYard fleet number to filter on.
            status: One case status: open, issued, discarded or voided.
            returned_from: Inclusive lower bound on the case's returned_at date, YYYY-MM-DD.
            returned_to: Inclusive upper bound on the case's returned_at date, YYYY-MM-DD.
            page: 1-based page number, default 1.
            per_page: Rows per page from 1 to 100, default 20.

        Returns:
            Dict with rows (case summaries newest opened_at first, including fault_count), page,
            per_page and total_count.
        """
        try:
            rows = list(self.config.return_cases.values())
            if booking_reference is not None:
                if not isinstance(booking_reference, str):
                    _refuse("invalid_parameter", "booking_reference must be a string.", "booking_reference")
                rows = [row for row in rows if row.booking_reference == booking_reference]
            if fleet_number is not None:
                if not isinstance(fleet_number, str):
                    _refuse("invalid_parameter", "fleet_number must be a string.", "fleet_number")
                rows = [row for row in rows if row.fleet_number == fleet_number]
            if status is not None:
                if not isinstance(status, str) or status not in CASE_STATUSES:
                    _refuse(
                        "unknown_status",
                        "status must be one of open, issued, discarded, voided.",
                        "status",
                    )
                rows = [row for row in rows if row.status == status]
            lower = self._calendar_date(returned_from, "returned_from")
            upper = self._calendar_date(returned_to, "returned_to")
            if lower is not None or upper is not None:
                filtered = []
                for row in rows:
                    if row.returned_at is None:
                        continue
                    local_date = _parse_instant(row.returned_at).astimezone(_tz()).date()
                    if lower is not None and local_date < lower:
                        continue
                    if upper is not None and local_date > upper:
                        continue
                    filtered.append(row)
                rows = filtered
            rows.sort(key=lambda row: (row.opened_at, row.case_reference), reverse=True)
            total = len(rows)
            start, size = self._paging(page, per_page)
            window = rows[start:start + size]
            summaries = []
            for row in window:
                summary = {
                    "case_reference": row.case_reference,
                    "booking_reference": row.booking_reference,
                    "fleet_number": row.fleet_number,
                    "status": row.status,
                    "return_yard_code": row.return_yard_code,
                    "opened_at": row.opened_at,
                    "updated_at": row.updated_at,
                    "returned_at": row.returned_at,
                    "odometer_miles": row.odometer_miles,
                    "fuel_level_percent": row.fuel_level_percent,
                    "cleanliness_grade": row.cleanliness_grade,
                    "issued_ticket_reference": row.issued_ticket_reference,
                    "fault_count": len(self._active_faults(row.case_reference)),
                }
                summaries.append(summary)
            return {
                "rows": summaries,
                "page": page,
                "per_page": per_page,
                "total_count": total,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def get_return_case(self, case_reference: str) -> dict:
        """Reads one case in full: draft observations, every fault row, the current ticket and events.

        Args:
            case_reference: Case to read, from open_return_case or list_return_cases.

        Returns:
            The full ReturnCase plus fault_observations (including withdrawn rows and reasons) and its
            events oldest first; issued_ticket_reference names the current ticket when issued.
        """
        try:
            case = self._get_case(case_reference)
            payload = case.model_dump()
            faults = [
                fault
                for fault in self.config.fault_observations.values()
                if fault.case_reference == case.case_reference
            ]
            faults.sort(key=lambda fault: fault.fault_reference)
            payload["fault_observations"] = [fault.model_dump() for fault in faults]
            payload["events"] = [event.model_dump() for event in self._case_events(case.case_reference)]
            return payload
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def get_return_ticket(
        self,
        ticket_reference: Optional[str] = None,
        booking_reference: Optional[str] = None,
    ) -> dict:
        """Reads issued return tickets by ticket reference or booking reference, with every version.

        Args:
            ticket_reference: Ticket version reference in the form RT-000001.
            booking_reference: BookingBoard booking reference whose ticket versions should be listed.

        Returns:
            Dict with current_ticket_reference (null when the latest version is voided) and versions
            newest version first, each carrying its status, supersession links, void facts and
            total_count.
        """
        try:
            has_ticket = ticket_reference is not None
            has_booking = booking_reference is not None
            if not has_ticket and not has_booking:
                _refuse("missing_selector", "Supply ticket_reference or booking_reference.", "ticket_reference")
            if has_ticket and has_booking:
                _refuse(
                    "ambiguous_selector",
                    "Supply either ticket_reference or booking_reference, not both.",
                    "ticket_reference",
                )
            if has_ticket:
                reference = self._require_identifier(ticket_reference, "ticket_reference")
                ticket = self.config.return_tickets.get(reference)
                if ticket is None:
                    _refuse("ticket_not_found", f"No return ticket with reference {reference}.", "ticket_reference")
                versions = self._ticket_chain(ticket)
                booking = ticket.booking_reference
            else:
                if not isinstance(booking_reference, str) or not booking_reference.strip():
                    _refuse("blank_identifier", "booking_reference must not be blank.", "booking_reference")
                booking = booking_reference
                versions = self._ticket_versions_for_booking(booking)
                if not versions:
                    _refuse(
                        "ticket_not_found",
                        f"No return ticket versions for booking reference {booking}.",
                        "booking_reference",
                    )
            versions.sort(key=lambda row: row.ticket_version, reverse=True)
            current = self._current_ticket_for_booking(booking)
            return {
                "current_ticket_reference": current.ticket_reference if current else None,
                "versions": [row.model_dump() for row in versions],
                "total_count": len(versions),
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def get_fleet_return_history(self, fleet_number: str) -> dict:
        """Shows a fleet number's return history and the current odometer baseline it enforces.

        Args:
            fleet_number: VehicleYard fleet number whose return history is wanted, e.g. AC-07.

        Returns:
            Dict with baseline_odometer_miles, baseline_ticket_reference, version_count and rows (every
            version newest first with status, returned_at, odometer_miles, counts_toward_baseline);
            an unknown fleet number returns a null baseline rather than an error.
        """
        try:
            fleet = self._require_identifier(fleet_number, "fleet_number")
            rows = [
                ticket
                for ticket in self.config.return_tickets.values()
                if ticket.fleet_number == fleet
            ]
            rows.sort(
                key=lambda row: (row.issued_at, row.ticket_reference),
                reverse=True,
            )
            baseline = self._baseline_ticket(fleet)
            return {
                "fleet_number": fleet,
                "baseline_odometer_miles": baseline.odometer_miles if baseline else None,
                "baseline_ticket_reference": baseline.ticket_reference if baseline else None,
                "version_count": len(rows),
                "rows": [
                    {
                        "ticket_reference": row.ticket_reference,
                        "ticket_version": row.ticket_version,
                        "booking_reference": row.booking_reference,
                        "status": row.status,
                        "returned_at": row.returned_at,
                        "odometer_miles": row.odometer_miles,
                        "counts_toward_baseline": row.status == "issued",
                    }
                    for row in rows
                ],
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_return_events(
        self,
        case_reference: Optional[str] = None,
        ticket_reference: Optional[str] = None,
    ) -> dict:
        """Returns the append-only event trail for a case or a ticket version, oldest first.

        Args:
            case_reference: Case whose trail should be listed.
            ticket_reference: Ticket version whose trail should be listed.

        Returns:
            Dict with subject_reference, events (event_reference, event_type, occurred_at, reason and
            changed_fields with prior/new values) and total_count; exactly one selector is required.
        """
        try:
            has_case = case_reference is not None
            has_ticket = ticket_reference is not None
            if not has_case and not has_ticket:
                _refuse("missing_selector", "Supply case_reference or ticket_reference.", "case_reference")
            if has_case and has_ticket:
                _refuse(
                    "ambiguous_selector",
                    "Supply either case_reference or ticket_reference, not both.",
                    "ticket_reference",
                )
            if has_case:
                case = self._get_case(case_reference)
                events = self._case_events(case.case_reference)
                subject = case.case_reference
            else:
                reference = self._require_identifier(ticket_reference, "ticket_reference")
                if reference not in self.config.return_tickets:
                    _refuse("ticket_not_found", f"No return ticket with reference {reference}.", "ticket_reference")
                events = [
                    event
                    for event in self.config.return_events.values()
                    if event.subject_reference == reference
                ]
                events.sort(key=self._event_sort_key)
                subject = reference
            return {
                "subject_reference": subject,
                "events": [event.model_dump() for event in events],
                "total_count": len(events),
            }
        except _Refusal as refusal:
            return refusal.payload

    # ----------------------------- read helpers ----------------------------- #
    def _calendar_date(self, raw, field_name: str) -> Optional[date]:
        if raw is None:
            return None
        if not isinstance(raw, str):
            _refuse("invalid_date", f"{field_name} must be a YYYY-MM-DD date string.", field_name)
        try:
            parsed = date.fromisoformat(raw)
        except ValueError:
            _refuse("invalid_date", f"{field_name} {raw!r} is not a valid YYYY-MM-DD date.", field_name)
        if parsed.isoformat() != raw:
            _refuse("invalid_date", f"{field_name} {raw!r} is not a valid YYYY-MM-DD date.", field_name)
        return parsed

    def _paging(self, page, per_page):
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            _refuse("invalid_parameter", "page must be a whole number of at least 1.", "page")
        if isinstance(per_page, bool) or not isinstance(per_page, int) or per_page < 1 or per_page > 100:
            _refuse("invalid_parameter", "per_page must be a whole number from 1 to 100.", "per_page")
        return (page - 1) * per_page, per_page

    def _event_sort_key(self, event: ReturnEvent):
        try:
            suffix = int(event.event_reference.split("-")[-1])
        except (ValueError, IndexError):
            suffix = 0
        return (event.occurred_at, suffix)

    def _case_events(self, case_reference: str) -> List[ReturnEvent]:
        ticket_refs = {
            ticket.ticket_reference
            for ticket in self.config.return_tickets.values()
            if ticket.case_reference == case_reference
        }
        events = [
            event
            for event in self.config.return_events.values()
            if event.subject_reference == case_reference or event.subject_reference in ticket_refs
        ]
        events.sort(key=self._event_sort_key)
        return events

    def _ticket_versions_for_booking(self, booking_reference: str) -> List[ReturnTicket]:
        return [
            ticket
            for ticket in self.config.return_tickets.values()
            if ticket.booking_reference == booking_reference
        ]

    def _ticket_chain(self, ticket: ReturnTicket) -> List[ReturnTicket]:
        chain: List[ReturnTicket] = [ticket]
        seen = {ticket.ticket_reference}
        cursor = ticket
        while cursor.supersedes_ticket_reference:
            previous = self.config.return_tickets.get(cursor.supersedes_ticket_reference)
            if previous is None or previous.ticket_reference in seen:
                break
            chain.append(previous)
            seen.add(previous.ticket_reference)
            cursor = previous
        cursor = ticket
        while cursor.superseded_by_ticket_reference:
            following = self.config.return_tickets.get(cursor.superseded_by_ticket_reference)
            if following is None or following.ticket_reference in seen:
                break
            chain.append(following)
            seen.add(following.ticket_reference)
            cursor = following
        return chain


def advance(state: dict, new_time: str) -> dict:
    """Applies the runtime clock advance; ReturnBay has no time-driven state transitions."""
    _parse_instant(new_time)
    updated = dict(state)
    updated["current_time"] = _format_instant(_parse_instant(new_time))
    return updated


TOOL_CLASS = ReturnBay
