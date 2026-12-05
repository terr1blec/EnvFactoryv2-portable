"""ServiceBay — maintenance-hold desk for the Alder Commons car-sharing cooperative."""

from datetime import datetime
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

ACTOR = "maintenance coordinator"
OPENING_TIME = "2026-07-24T16:00:00-07:00"
TIME_ZONE_LABEL = "PDT (UTC-7)"

FAULT_CATEGORIES = [
    "brakes",
    "tires_and_wheels",
    "lights_and_electrical",
    "steering_and_suspension",
    "body_and_glass",
    "fluids_and_leaks",
    "battery_and_charging",
    "interior_and_cleanliness",
    "safety_equipment",
    "other",
]

SEVERITY_DEFINITIONS = [
    ("minor", "Cosmetic or convenience defect; does not affect safe operation."),
    ("major", "Affects operation or reliability; repair before next release may be required."),
    ("critical", "Safety system or structural/high-voltage defect; must not be released."),
]

SERVICE_DECISION_DEFINITIONS = [
    ("release_ok", ["minor"]),
    ("monitor_and_repair", ["minor", "major"]),
    ("do_not_release", ["major", "critical"]),
]

HOLD_REASON_CODES = [
    "safety_defect",
    "mechanical_defect",
    "damage_assessment",
    "scheduled_service",
    "cleanliness_hazard",
]

FAULT_DRIVEN_REASONS = [
    "safety_defect",
    "mechanical_defect",
    "damage_assessment",
    "cleanliness_hazard",
]

WORK_STATES = [
    "awaiting_repair",
    "awaiting_parts",
    "in_repair",
    "pending_disposal_review",
]

EVENT_TYPES = [
    "fault_recorded",
    "fault_corrected",
    "fault_voided",
    "classified",
    "reclassified",
    "hold_placed",
    "hold_corrected",
    "repair_progress_recorded",
    "hold_released",
    "hold_voided",
]

SEVERITY_VALUES = [row[0] for row in SEVERITY_DEFINITIONS]
SERVICE_DECISION_VALUES = [row[0] for row in SERVICE_DECISION_DEFINITIONS]
SERVICE_DECISION_SEVERITIES = {row[0]: list(row[1]) for row in SERVICE_DECISION_DEFINITIONS}

FaultCategory = Literal[
    "brakes",
    "tires_and_wheels",
    "lights_and_electrical",
    "steering_and_suspension",
    "body_and_glass",
    "fluids_and_leaks",
    "battery_and_charging",
    "interior_and_cleanliness",
    "safety_equipment",
    "other",
]
Severity = Literal["minor", "major", "critical"]
ServiceDecision = Literal["release_ok", "monitor_and_repair", "do_not_release"]
HoldReasonCode = Literal[
    "safety_defect",
    "mechanical_defect",
    "damage_assessment",
    "scheduled_service",
    "cleanliness_hazard",
]
WorkState = Literal[
    "awaiting_repair",
    "awaiting_parts",
    "in_repair",
    "pending_disposal_review",
]


class FleetVehicle(BaseModel):
    fleet_number: str = Field(description="Opaque fleet number shared with VehicleYard, e.g. AC-01.")
    vehicle_class: Literal["compact", "van", "EV"] = Field(description="Vehicle class: compact, van or EV.")
    make: str = Field(description="Manufacturer.")
    model: str = Field(description="Model name.")
    model_year: int = Field(description="Model year of the vehicle.")
    home_lot: str = Field(description="Yard where the vehicle lives.")
    in_service: bool = Field(default=True, description="Local mirror flag only; never changed by ServiceBay.")


class FaultReport(BaseModel):
    fault_reference: str = Field(description="ServiceBay fault reference, format SB-F-nnnn.")
    return_ticket_reference: str = Field(description="ReturnBay return ticket reference, stored as supplied.")
    booking_reference: str = Field(description="BookingBoard booking reference, stored as supplied.")
    fleet_number: str = Field(description="Fleet number the fault was observed on.")
    observed_at: str = Field(description="Observation instant in PDT.")
    odometer_miles: int = Field(ge=0, description="Odometer in whole miles at observation.")
    reported_by: str = Field(description="Return attendant who reported the fault.")
    fault_category: FaultCategory = Field(description="Closed fault category.")
    description: str = Field(description="Free-text observation of the defect.")
    evidence_references: List[str] = Field(default_factory=list, description="ReturnBay evidence ids.")
    status: Literal["recorded", "classified", "resolved", "voided"] = Field(
        default="recorded", description="Fault lifecycle status."
    )
    void_reason: Optional[str] = Field(default=None, description="Reason supplied when the fault was voided.")
    recorded_at: str = Field(description="ServiceBay intake instant in PDT.")
    recorded_by: str = Field(description="Signed-in maintenance coordinator identity recorded at intake.")


class FaultClassification(BaseModel):
    classification_reference: str = Field(description="ServiceBay classification reference, format SB-C-nnnn.")
    fault_reference: str = Field(description="Fault this judgement applies to.")
    version: int = Field(ge=1, description="Version of the judgement, starting at 1.")
    severity: Severity = Field(description="minor, major or critical.")
    service_decision: ServiceDecision = Field(description="release_ok, monitor_and_repair or do_not_release.")
    rationale: str = Field(description="Written justification from the coordinator.")
    classified_by: str = Field(description="Signed-in maintenance coordinator identity.")
    classified_at: str = Field(description="Judgement instant in PDT.")
    supersedes_classification_reference: Optional[str] = Field(
        default=None, description="Immediately prior version replaced by this judgement, or null."
    )
    override_reason: Optional[str] = Field(
        default=None, description="Reason for a do_not_release decision on repair-superseded evidence."
    )
    evidence_status: Literal["current", "superseded_by_repair"] = Field(
        default="current", description="Whether a verified later repair supersedes the evidence."
    )


class HoldRelease(BaseModel):
    work_order_reference: str = Field(description="Repair work order reference.")
    repaired_at: str = Field(description="When the repair was completed, PDT.")
    verified_at: str = Field(description="When the repair was verified, PDT.")
    verified_by: str = Field(description="Person who verified the repair.")
    repair_odometer_miles: int = Field(ge=0, description="Odometer in whole miles at repair.")
    repair_notes: Optional[str] = Field(default=None, description="Description of the repair performed.")


class HoldVoid(BaseModel):
    reason: str = Field(description="Why the hold was placed in error.")
    voided_at: str = Field(description="Void instant, PDT.")
    voided_by: str = Field(description="Signed-in maintenance coordinator identity.")
    cleared_by_classification_references: List[str] = Field(
        default_factory=list,
        description="Classification references whose reclassification removed the last do_not_release condition.",
    )


class MaintenanceHold(BaseModel):
    hold_reference: str = Field(description="ServiceBay hold reference, format SB-H-nnnn.")
    fleet_number: str = Field(description="The one fleet number the hold is scoped to.")
    reason_code: HoldReasonCode = Field(description="Closed hold reason code.")
    fault_references: List[str] = Field(default_factory=list, description="Linked fault references.")
    status: Literal["active", "released", "voided"] = Field(default="active", description="Hold status.")
    work_state: WorkState = Field(default="awaiting_repair", description="Repair work state.")
    work_order_reference: Optional[str] = Field(default=None, description="Repair work order reference.")
    placed_at: str = Field(description="Placement instant in PDT.")
    placed_by: str = Field(description="Signed-in maintenance coordinator identity that placed the hold.")
    expected_release_at: Optional[str] = Field(default=None, description="Expected release in PDT, or null.")
    note: Optional[str] = Field(default=None, description="Coordinator note describing the work.")
    version: int = Field(default=1, ge=1, description="Hold version, incremented by corrections.")
    release: Optional[HoldRelease] = Field(default=None, description="Release evidence, or null.")
    void: Optional[HoldVoid] = Field(default=None, description="Void record, or null.")


class MaintenanceEvent(BaseModel):
    event_id: str = Field(description="ServiceBay event id, format SB-E-nnnnn.")
    occurred_at: str = Field(description="Append instant in PDT.")
    event_type: Literal[
        "fault_recorded",
        "fault_corrected",
        "fault_voided",
        "classified",
        "reclassified",
        "hold_placed",
        "hold_corrected",
        "repair_progress_recorded",
        "hold_released",
        "hold_voided",
    ] = Field(description="Kind of write that occurred.")
    actor: str = Field(description="Signed-in maintenance coordinator identity.")
    note: str = Field(description="Short description of what changed.")
    references: List[str] = Field(default_factory=list, description="Fault, hold and classification refs touched.")


class FleetMaintenanceStatus(BaseModel):
    fleet_number: str = Field(description="Fleet number the standing applies to.")
    maintenance_status: Literal["clear", "hold_active", "pending_disposal_review"] = Field(
        description="Derived maintenance standing."
    )
    active_hold_reference: Optional[str] = Field(default=None, description="Active hold reference, or null.")
    hold_since: Optional[str] = Field(default=None, description="placed_at of the active hold, or null.")
    expected_release_at: Optional[str] = Field(default=None, description="Expected release of the active hold, or null.")
    open_fault_count: int = Field(default=0, description="Number of recorded or classified faults.")
    open_fault_references: List[str] = Field(default_factory=list, description="Recorded or classified fault refs.")


def _default_fleet() -> Dict[str, FleetVehicle]:
    rows = [
        ("AC-01", "compact", "Kia", "Niro", 2022),
        ("AC-02", "compact", "Honda", "Fit", 2021),
        ("AC-03", "van", "Chrysler", "Pacifica", 2022),
        ("AC-04", "van", "Toyota", "Sienna", 2021),
        ("AC-05", "EV", "Nissan", "Leaf", 2022),
        ("AC-06", "EV", "Chevrolet", "Bolt EUV", 2023),
        ("AC-07", "EV", "Hyundai", "Kona Electric", 2024),
        ("AC-08", "compact", "Honda", "Civic", 2020),
    ]
    fleet: Dict[str, FleetVehicle] = {}
    for fleet_number, vehicle_class, make, model, model_year in rows:
        fleet[fleet_number] = FleetVehicle(
            fleet_number=fleet_number,
            vehicle_class=vehicle_class,
            make=make,
            model=model,
            model_year=model_year,
            home_lot="Alder Commons North Lot",
            in_service=True,
        )
    return fleet


class ServiceBayState(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Current instant in PDT; runtime-owned.")
    fleet: Dict[str, FleetVehicle] = Field(
        default_factory=_default_fleet, description="Fleet reference roster keyed by fleet number."
    )
    faults: Dict[str, FaultReport] = Field(default_factory=dict, description="Fault reports keyed by fault reference.")
    classifications: Dict[str, FaultClassification] = Field(
        default_factory=dict, description="Versioned classifications keyed by classification reference."
    )
    holds: Dict[str, MaintenanceHold] = Field(default_factory=dict, description="Maintenance holds keyed by hold reference.")
    events: Dict[str, MaintenanceEvent] = Field(default_factory=dict, description="Append-only audit events keyed by event id.")
    fault_seq: int = Field(default=0, description="Last issued fault sequence number.")
    classification_seq: int = Field(default=0, description="Last issued classification sequence number.")
    hold_seq: int = Field(default=0, description="Last issued hold sequence number.")
    event_seq: int = Field(default=0, description="Last issued event sequence number.")


AUTHORING_POLICY = {
    "seed": ["/fleet"],
    "advance": [],
    "protected": ["/fleet/*/fleet_number"],
    "collections": {
        "/faults": {
            "key": "fault_reference",
            "counter": "/fault_seq",
            "counter_prefix": "SB-F-",
            "counter_offset": 0,
            "counter_pattern": r"SB-F-(\d+)",
        },
        "/classifications": {
            "key": "classification_reference",
            "counter": "/classification_seq",
            "counter_prefix": "SB-C-",
            "counter_offset": 0,
            "counter_pattern": r"SB-C-(\d+)",
        },
        "/holds": {
            "key": "hold_reference",
            "counter": "/hold_seq",
            "counter_prefix": "SB-H-",
            "counter_offset": 0,
            "counter_pattern": r"SB-H-(\d+)",
        },
        "/events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "SB-E-",
            "counter_offset": 0,
            "counter_pattern": r"SB-E-(\d+)",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring; path permissions stay with the host."""
    fleet = after.get("fleet") or {}
    faults = after.get("faults") or {}
    classifications = after.get("classifications") or {}
    holds = after.get("holds") or {}

    for ref, row in faults.items():
        if row.get("fault_reference") != ref:
            raise ValueError(
                "Fault %s must store its own reference in fault_reference; got %r." % (ref, row.get("fault_reference"))
            )
        if row.get("fleet_number") not in fleet:
            raise ValueError(
                "Fault %s names fleet_number %r which is not in /fleet; add that vehicle to /fleet first."
                % (ref, row.get("fleet_number"))
            )

    for ref, row in classifications.items():
        if row.get("fault_reference") not in faults:
            raise ValueError(
                "Classification %s names fault_reference %r which does not exist in /faults." % (ref, row.get("fault_reference"))
            )

    active: Dict[str, str] = {}
    for ref, row in holds.items():
        if row.get("hold_reference") != ref:
            raise ValueError(
                "Hold %s must store its own reference in hold_reference; got %r." % (ref, row.get("hold_reference"))
            )
        fleet_number = row.get("fleet_number")
        if fleet_number not in fleet:
            raise ValueError("Hold %s names fleet_number %r which is not in /fleet." % (ref, fleet_number))
        linked = row.get("fault_references") or []
        if row.get("reason_code") != "scheduled_service" and not linked:
            raise ValueError(
                "Hold %s uses reason_code %r, which requires at least one fault reference." % (ref, row.get("reason_code"))
            )
        for fault_ref in linked:
            fault = faults.get(fault_ref)
            if fault is None:
                raise ValueError("Hold %s links fault %r which does not exist in /faults." % (ref, fault_ref))
            if fault.get("fleet_number") != fleet_number:
                raise ValueError(
                    "Hold %s is scoped to %s but links fault %s observed on %s; a hold links only faults on its own fleet number."
                    % (ref, fleet_number, fault_ref, fault.get("fleet_number"))
                )
        if row.get("status") == "active":
            if fleet_number in active:
                raise ValueError(
                    "Fleet %s already has active hold %s; correct that hold instead of adding %s."
                    % (fleet_number, active[fleet_number], ref)
                )
            active[fleet_number] = ref

    current_by_fault: Dict[str, dict] = {}
    for ref, row in classifications.items():
        fault_ref = row.get("fault_reference")
        prior = current_by_fault.get(fault_ref)
        if prior is None or (row.get("version") or 0) >= (prior.get("version") or 0):
            current_by_fault[fault_ref] = row
    for fault_ref, row in faults.items():
        if row.get("status") != "classified":
            continue
        current = current_by_fault.get(fault_ref)
        if current is None or current.get("service_decision") != "do_not_release":
            continue
        fleet_number = row.get("fleet_number")
        hold_ref = active.get(fleet_number)
        if hold_ref is None:
            raise ValueError(
                "Fault %s carries a current do_not_release classification but fleet %s has no active hold; add an active hold for that fleet number."
                % (fault_ref, fleet_number)
            )
        linked = holds.get(hold_ref, {}).get("fault_references") or []
        if fault_ref not in linked:
            raise ValueError(
                "Active hold %s on %s must link do_not_release fault %s in fault_references."
                % (hold_ref, fleet_number, fault_ref)
            )


class ServiceBay:
    """Maintenance-hold desk for the Alder Commons car-sharing cooperative."""

    def __init__(self, config: dict):
        self.config = ServiceBayState(**config)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _err(code: str, message: str, field: Optional[str] = None) -> dict:
        return {"success": False, "error": {"code": code, "message": message, "field": field}}

    @staticmethod
    def _is_int(value) -> bool:
        return isinstance(value, int) and not isinstance(value, bool)

    @staticmethod
    def _str_list(value):
        if not isinstance(value, list):
            return None
        out: List[str] = []
        for item in value:
            if not isinstance(item, str):
                return None
            out.append(item)
        return out

    @staticmethod
    def _ref_order(reference: str) -> int:
        if not isinstance(reference, str):
            return 0
        tail = reference.rsplit("-", 1)[-1]
        return int(tail) if tail.isdigit() else 0

    def _now(self) -> datetime:
        return datetime.fromisoformat(self.config.current_time)

    def _tz(self):
        return self._now().tzinfo

    def _opening(self) -> datetime:
        return datetime.fromisoformat(OPENING_TIME).astimezone(self._tz())

    def _fmt(self, moment: datetime) -> str:
        return moment.astimezone(self._tz()).isoformat()

    def _parse_dt(self, value):
        if not isinstance(value, str):
            return None
        try:
            parsed = datetime.fromisoformat(value)
        except (TypeError, ValueError):
            return None
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed.astimezone(self._tz())

    def _check_pair(self, severity, service_decision):
        if not isinstance(severity, str) or severity not in SEVERITY_VALUES:
            return self._err("validation_failed", "severity must be one of minor, major, critical.", "severity")
        if not isinstance(service_decision, str) or service_decision not in SERVICE_DECISION_VALUES:
            return self._err(
                "validation_failed",
                "service_decision must be one of release_ok, monitor_and_repair, do_not_release.",
                "service_decision",
            )
        if severity not in SERVICE_DECISION_SEVERITIES[service_decision]:
            if severity == "critical":
                return self._err(
                    "validation_failed", "critical severity must carry the do_not_release service decision.", "service_decision"
                )
            return self._err(
                "validation_failed",
                "%s severity cannot carry the %s service decision." % (severity, service_decision),
                "service_decision",
            )
        return None

    def _current_classification(self, fault_reference: str):
        rows = [c for c in self.config.classifications.values() if c.fault_reference == fault_reference]
        if not rows:
            return None
        return sorted(rows, key=lambda c: (c.version, c.classification_reference))[-1]

    def _classifications_for(self, fault_reference: str):
        rows = [c for c in self.config.classifications.values() if c.fault_reference == fault_reference]
        return sorted(rows, key=lambda c: (c.version, c.classification_reference), reverse=True)

    def _active_hold(self, fleet_number: str, exclude: Optional[str] = None):
        rows = [
            h
            for h in self.config.holds.values()
            if h.fleet_number == fleet_number and h.status == "active" and h.hold_reference != exclude
        ]
        if not rows:
            return None
        return sorted(rows, key=lambda h: h.hold_reference)[-1]

    def _holds_for_fault(self, fault_reference: str):
        rows = [h for h in self.config.holds.values() if fault_reference in h.fault_references]
        return sorted(rows, key=lambda h: h.hold_reference)

    def _highest_odometer(self, fleet_number: str, exclude_fault: Optional[str] = None) -> int:
        values = [
            f.odometer_miles
            for f in self.config.faults.values()
            if f.fleet_number == fleet_number and f.status != "voided" and f.fault_reference != exclude_fault
        ]
        return max(values) if values else 0

    def _superseded_evidence(self, fleet_number: str, category: str, observed) -> bool:
        if observed is None:
            return False
        for hold in self.config.holds.values():
            if hold.status != "released" or hold.release is None or hold.fleet_number != fleet_number:
                continue
            repaired = self._parse_dt(hold.release.repaired_at)
            if repaired is None or repaired < observed:
                continue
            for fault_ref in hold.fault_references:
                fault = self.config.faults.get(fault_ref)
                if fault is not None and fault.fault_category == category:
                    return True
        return False

    def _fleet_status(self, fleet_number: str) -> dict:
        active = self._active_hold(fleet_number)
        if active is None:
            status = "clear"
        elif active.work_state == "pending_disposal_review":
            status = "pending_disposal_review"
        else:
            status = "hold_active"
        open_faults = sorted(
            [
                f.fault_reference
                for f in self.config.faults.values()
                if f.fleet_number == fleet_number and f.status in ("recorded", "classified")
            ],
            key=self._ref_order,
        )
        return FleetMaintenanceStatus(
            fleet_number=fleet_number,
            maintenance_status=status,
            active_hold_reference=active.hold_reference if active is not None else None,
            hold_since=active.placed_at if active is not None else None,
            expected_release_at=active.expected_release_at if active is not None else None,
            open_fault_count=len(open_faults),
            open_fault_references=open_faults,
        ).model_dump()

    def _next_ref(self, cand: dict, collection: str, seq_key: str, prefix: str, width: int) -> str:
        seq = cand[seq_key]
        while True:
            seq += 1
            ref = prefix + str(seq).zfill(width)
            if ref not in cand[collection]:
                break
        cand[seq_key] = seq
        return ref

    def _append_event(self, cand: dict, event_type: str, note: str, references: List[str]) -> None:
        ref = self._next_ref(cand, "events", "event_seq", "SB-E-", 5)
        cand["events"][ref] = {
            "event_id": ref,
            "occurred_at": cand["current_time"],
            "event_type": event_type,
            "actor": ACTOR,
            "note": note,
            "references": list(references),
        }

    def _try_commit(self, cand: dict):
        try:
            model = ServiceBayState(**cand)
        except Exception as exc:  # noqa: BLE001 - reported as a controlled refusal
            return None, self._err("validation_failed", "Resulting record is invalid: %s" % str(exc)[:180])
        self.config = model
        return model, None

    def _page(self, rows: List[dict], page, page_size):
        if page is None:
            page = 1
        if page_size is None:
            page_size = 20
        if not self._is_int(page) or page < 1:
            return None, self._err("validation_failed", "page must be an integer of at least 1.", "page")
        if not self._is_int(page_size) or page_size < 1 or page_size > 100:
            return None, self._err("validation_failed", "page_size must be an integer from 1 to 100.", "page_size")
        start = (page - 1) * page_size
        return {
            "rows": rows[start : start + page_size],
            "page": page,
            "page_size": page_size,
            "total": len(rows),
        }, None

    # -------------------------------------------------------------------- tools
    @tool
    def get_maintenance_catalogs(self) -> dict:
        """Read the closed ServiceBay catalogs and the fleet reference roster.

        Returns:
            A dict with fault_categories, severities, service_decisions, hold_reason_codes, work_states,
            fleet_roster (static reference fields only) and time_zone; every write accepts only these values.
        """
        roster = [
            vehicle.model_dump()
            for vehicle in sorted(self.config.fleet.values(), key=lambda v: v.fleet_number)
        ]
        return {
            "fault_categories": list(FAULT_CATEGORIES),
            "severities": [{"value": value, "definition": text} for value, text in SEVERITY_DEFINITIONS],
            "service_decisions": [
                {"value": value, "permitted_severities": list(severities)}
                for value, severities in SERVICE_DECISION_DEFINITIONS
            ],
            "hold_reason_codes": list(HOLD_REASON_CODES),
            "work_states": list(WORK_STATES),
            "fleet_roster": roster,
            "time_zone": TIME_ZONE_LABEL,
        }

    @tool
    def get_fleet_maintenance_status(self, fleet_number: Optional[str] = None) -> dict:
        """Read the derived maintenance standing that VehicleYard mirrors into availability.

        Args:
            fleet_number: Fleet number from get_maintenance_catalogs, e.g. AC-01; omit for the whole roster.

        Returns:
            A dict with as_of and fleet_statuses, each carrying fleet_number, maintenance_status,
            active_hold_reference, hold_since, expected_release_at and the open fault references. It never
            reports reservation or live availability state.
        """
        if fleet_number is not None:
            if not isinstance(fleet_number, str):
                return self._err("validation_failed", "fleet_number must be a string.", "fleet_number")
            if fleet_number not in self.config.fleet:
                return self._err("not_found", "Fleet number is not in the ServiceBay fleet reference.", "fleet_number")
            targets = [fleet_number]
        else:
            targets = sorted(self.config.fleet)
        return {
            "as_of": self.config.current_time,
            "fleet_statuses": [self._fleet_status(target) for target in targets],
        }


    @tool
    def record_fault(
        self,
        return_ticket_reference: str,
        booking_reference: str,
        fleet_number: str,
        observed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        odometer_miles: int,
        reported_by: str,
        fault_category: FaultCategory,
        description: str,
        evidence_references: Optional[List[str]] = None,
    ) -> dict:
        """Record a return check-in's observed fault so it can be classified and held.

        Args:
            return_ticket_reference: ReturnBay return ticket reference, stored exactly as supplied.
            booking_reference: BookingBoard booking reference, stored exactly as supplied.
            fleet_number: Fleet number from get_maintenance_catalogs, e.g. AC-01.
            observed_at: Observation instant in PDT with -07:00 offset, not in the future and not before opening.
            odometer_miles: Odometer at observation in whole miles; not below the highest non-voided reading for the fleet number.
            reported_by: Name of the return attendant who reported the fault.
            fault_category: One of the ten fault_categories from get_maintenance_catalogs.
            description: Non-empty free-text observation of the defect.
            evidence_references: Optional ReturnBay photo or attachment ids; defaults to an empty list.

        Returns:
            The created fault record including fault_reference, status recorded, recorded_at and recorded_by.
            A duplicate return ticket, fleet number and category is refused.
        """
        if not isinstance(return_ticket_reference, str) or not return_ticket_reference.strip():
            return self._err("validation_failed", "return_ticket_reference is required.", "return_ticket_reference")
        if not isinstance(booking_reference, str) or not booking_reference.strip():
            return self._err("validation_failed", "booking_reference is required.", "booking_reference")
        if not isinstance(fleet_number, str) or fleet_number not in self.config.fleet:
            return self._err("not_found", "Fleet number is not in the ServiceBay fleet reference.", "fleet_number")
        observed = self._parse_dt(observed_at)
        if observed is None:
            return self._err("validation_failed", "observed_at must be an ISO-8601 timestamp with an offset.", "observed_at")
        if observed > self._now():
            return self._err("validation_failed", "observed_at cannot be in the future.", "observed_at")
        if observed < self._opening():
            return self._err("validation_failed", "observed_at cannot precede the opening instant.", "observed_at")
        if not self._is_int(odometer_miles) or odometer_miles < 0:
            return self._err("validation_failed", "odometer_miles must be a whole number of miles.", "odometer_miles")
        if not isinstance(reported_by, str) or not reported_by.strip():
            return self._err("validation_failed", "reported_by is required.", "reported_by")
        if not isinstance(fault_category, str) or fault_category not in FAULT_CATEGORIES:
            return self._err("validation_failed", "fault_category is not in the fault category catalog.", "fault_category")
        if not isinstance(description, str) or not description.strip():
            return self._err("validation_failed", "description is required and must be non-empty.", "description")
        evidence = self._str_list(evidence_references) if evidence_references is not None else []
        if evidence is None:
            return self._err("validation_failed", "evidence_references must be a list of text ids.", "evidence_references")
        highest = self._highest_odometer(fleet_number)
        if odometer_miles < highest:
            return self._err(
                "validation_failed",
                "odometer_miles cannot be below %d, the highest non-voided reading on %s." % (highest, fleet_number),
                "odometer_miles",
            )
        for fault in self.config.faults.values():
            if (
                fault.status != "voided"
                and fault.return_ticket_reference == return_ticket_reference
                and fault.fleet_number == fleet_number
                and fault.fault_category == fault_category
            ):
                return self._err(
                    "conflict",
                    "A fault for this return ticket, fleet number and category already exists as %s."
                    % fault.fault_reference,
                    "fault_category",
                )
        cand = self.config.model_dump()
        ref = self._next_ref(cand, "faults", "fault_seq", "SB-F-", 4)
        cand["faults"][ref] = {
            "fault_reference": ref,
            "return_ticket_reference": return_ticket_reference,
            "booking_reference": booking_reference,
            "fleet_number": fleet_number,
            "observed_at": observed.isoformat(),
            "odometer_miles": odometer_miles,
            "reported_by": reported_by,
            "fault_category": fault_category,
            "description": description,
            "evidence_references": evidence,
            "status": "recorded",
            "void_reason": None,
            "recorded_at": cand["current_time"],
            "recorded_by": ACTOR,
        }
        self._append_event(
            cand, "fault_recorded", "Recorded fault %s on %s from return ticket %s." % (ref, fleet_number, return_ticket_reference), [ref, fleet_number]
        )
        model, error = self._try_commit(cand)
        if error is not None:
            return error
        return model.faults[ref].model_dump()

    @tool
    def correct_fault(
        self,
        fault_reference: str,
        correction_reason: str,
        fleet_number: Optional[str] = None,
        observed_at: Annotated[Optional[str], Field(json_schema_extra={"format": "date-time"})] = None,
        odometer_miles: Optional[int] = None,
        fault_category: Optional[FaultCategory] = None,
        description: Optional[str] = None,
        evidence_references: Optional[List[str]] = None,
    ) -> dict:
        """Correct a mis-keyed fault report that has not yet been classified.

        Args:
            fault_reference: Fault reference from record_fault or list_faults, e.g. SB-F-0001.
            correction_reason: Why the intake is being corrected; stored on the audit event.
            fleet_number: Corrected fleet number from the roster.
            observed_at: Corrected observation instant in PDT, not in the future and not before opening.
            odometer_miles: Corrected odometer in whole miles.
            fault_category: Corrected category from the catalog.
            description: Corrected non-empty free-text observation.
            evidence_references: Replacement evidence id list; an empty list clears the stored list.

        Returns:
            The corrected fault record with the same fault_reference and status recorded. A classified,
            resolved or voided fault is refused; use reclassify_fault or void_fault instead.
        """
        if not isinstance(fault_reference, str):
            return self._err("validation_failed", "fault_reference must be a string.", "fault_reference")
        fault = self.config.faults.get(fault_reference)
        if fault is None:
            return self._err("not_found", "Fault reference does not exist.", "fault_reference")
        if fault.status != "recorded":
            return self._err(
                "precondition_failed", "Only a fault with status recorded can be corrected.", "fault_reference"
            )
        if not isinstance(correction_reason, str) or not correction_reason.strip():
            return self._err("validation_failed", "correction_reason is required.", "correction_reason")
        new_fleet = fault.fleet_number
        if fleet_number is not None:
            if not isinstance(fleet_number, str) or fleet_number not in self.config.fleet:
                return self._err("not_found", "Fleet number is not in the ServiceBay fleet reference.", "fleet_number")
            new_fleet = fleet_number
        new_observed = self._parse_dt(fault.observed_at)
        if observed_at is not None:
            parsed = self._parse_dt(observed_at)
            if parsed is None:
                return self._err("validation_failed", "observed_at must be an ISO-8601 timestamp with an offset.", "observed_at")
            if parsed > self._now():
                return self._err("validation_failed", "observed_at cannot be in the future.", "observed_at")
            if parsed < self._opening():
                return self._err("validation_failed", "observed_at cannot precede the opening instant.", "observed_at")
            new_observed = parsed
        new_odo = fault.odometer_miles
        if odometer_miles is not None:
            if not self._is_int(odometer_miles) or odometer_miles < 0:
                return self._err("validation_failed", "odometer_miles must be a whole number of miles.", "odometer_miles")
            new_odo = odometer_miles
        new_category = fault.fault_category
        if fault_category is not None:
            if not isinstance(fault_category, str) or fault_category not in FAULT_CATEGORIES:
                return self._err("validation_failed", "fault_category is not in the fault category catalog.", "fault_category")
            new_category = fault_category
        new_description = fault.description
        if description is not None:
            if not isinstance(description, str) or not description.strip():
                return self._err("validation_failed", "description is required and must be non-empty.", "description")
            new_description = description
        new_evidence = list(fault.evidence_references)
        if evidence_references is not None:
            parsed_evidence = self._str_list(evidence_references)
            if parsed_evidence is None:
                return self._err("validation_failed", "evidence_references must be a list of text ids.", "evidence_references")
            new_evidence = parsed_evidence
        highest = self._highest_odometer(new_fleet, exclude_fault=fault.fault_reference)
        if new_odo < highest:
            return self._err(
                "validation_failed",
                "odometer_miles cannot be below %d, the highest non-voided reading on %s." % (highest, new_fleet),
                "odometer_miles",
            )
        for other in self.config.faults.values():
            if other.fault_reference == fault.fault_reference or other.status == "voided":
                continue
            if (
                other.return_ticket_reference == fault.return_ticket_reference
                and other.fleet_number == new_fleet
                and other.fault_category == new_category
            ):
                return self._err(
                    "conflict",
                    "Another fault already exists for this return ticket, fleet number and category: %s."
                    % other.fault_reference,
                    "fault_category",
                )
        cand = self.config.model_dump()
        row = cand["faults"][fault.fault_reference]
        row["fleet_number"] = new_fleet
        row["observed_at"] = new_observed.isoformat()
        row["odometer_miles"] = new_odo
        row["fault_category"] = new_category
        row["description"] = new_description
        row["evidence_references"] = new_evidence
        self._append_event(
            cand,
            "fault_corrected",
            "Corrected fault %s: %s" % (fault.fault_reference, correction_reason.strip()),
            [fault.fault_reference, new_fleet],
        )
        model, error = self._try_commit(cand)
        if error is not None:
            return error
        return model.faults[fault.fault_reference].model_dump()

    @tool
    def void_fault(self, fault_reference: str, reason: str) -> dict:
        """Void a fault report that is a duplicate, names the wrong vehicle or is not a fault.

        Args:
            fault_reference: Fault reference to void, e.g. SB-F-0002.
            reason: Non-empty reason such as duplicate, wrong vehicle or not a fault; stored as void_reason.

        Returns:
            The voided fault record with status voided and void_reason set. Refused while any active hold
            links the fault; classification versions stay readable and the intake key is freed.
        """
        if not isinstance(fault_reference, str):
            return self._err("validation_failed", "fault_reference must be a string.", "fault_reference")
        fault = self.config.faults.get(fault_reference)
        if fault is None:
            return self._err("not_found", "Fault reference does not exist.", "fault_reference")
        if fault.status not in ("recorded", "classified"):
            return self._err(
                "precondition_failed", "Only a recorded or classified fault can be voided.", "fault_reference"
            )
        if not isinstance(reason, str) or not reason.strip():
            return self._err("validation_failed", "reason is required.", "reason")
        for hold in self.config.holds.values():
            if hold.status == "active" and fault_reference in hold.fault_references:
                return self._err(
                    "precondition_failed",
                    "An active maintenance hold references this fault; release or void the hold first.",
                    "fault_reference",
                )
        cand = self.config.model_dump()
        row = cand["faults"][fault_reference]
        row["status"] = "voided"
        row["void_reason"] = reason.strip()
        self._append_event(
            cand, "fault_voided", "Voided fault %s: %s" % (fault_reference, reason.strip()), [fault_reference, fault.fleet_number]
        )
        model, error = self._try_commit(cand)
        if error is not None:
            return error
        return model.faults[fault_reference].model_dump()

    def _classify(
        self,
        reclassify: bool,
        fault_reference,
        severity,
        service_decision,
        rationale,
        classified_at,
        override_reason,
        hold_reason_code,
        expected_release_at,
        hold_note,
    ) -> dict:
        if not isinstance(fault_reference, str):
            return self._err("validation_failed", "fault_reference must be a string.", "fault_reference")
        fault = self.config.faults.get(fault_reference)
        if fault is None:
            return self._err("not_found", "Fault reference does not exist.", "fault_reference")
        if reclassify:
            if fault.status != "classified":
                return self._err(
                    "precondition_failed", "Only a fault with status classified can be reclassified.", "fault_reference"
                )
            prior = self._current_classification(fault_reference)
            if prior is None:
                return self._err(
                    "precondition_failed", "Fault has no current classification to supersede.", "fault_reference"
                )
        else:
            if fault.status != "recorded":
                return self._err(
                    "precondition_failed",
                    "Only a fault with status recorded can be classified; use reclassify_fault for a classified fault.",
                    "fault_reference",
                )
            prior = None
        pair_error = self._check_pair(severity, service_decision)
        if pair_error is not None:
            return pair_error
        if not isinstance(rationale, str) or not rationale.strip():
            return self._err("validation_failed", "rationale is required and must be non-empty.", "rationale")
        observed = self._parse_dt(fault.observed_at)
        if classified_at is None:
            judged = self._now()
        else:
            judged = self._parse_dt(classified_at)
            if judged is None:
                return self._err("validation_failed", "classified_at must be an ISO-8601 timestamp with an offset.", "classified_at")
        if judged > self._now():
            return self._err("validation_failed", "classified_at cannot be in the future.", "classified_at")
        if observed is not None and judged < observed:
            return self._err(
                "validation_failed", "classified_at cannot precede the fault's observed_at.", "classified_at"
            )
        superseded = self._superseded_evidence(fault.fleet_number, fault.fault_category, observed)
        evidence_status = "superseded_by_repair" if superseded else "current"
        if superseded and service_decision == "do_not_release":
            if not isinstance(override_reason, str) or not override_reason.strip():
                return self._err(
                    "validation_failed",
                    "ServiceBay's own release record shows a verified later repair; a do_not_release decision requires override_reason.",
                    "override_reason",
                )
        if hold_reason_code is not None:
            if not isinstance(hold_reason_code, str) or hold_reason_code not in FAULT_DRIVEN_REASONS:
                return self._err(
                    "validation_failed",
                    "hold_reason_code must be one of safety_defect, mechanical_defect, damage_assessment, cleanliness_hazard.",
                    "hold_reason_code",
                )
        if hold_note is not None and not isinstance(hold_note, str):
            return self._err("validation_failed", "hold_note must be text.", "hold_note")
        active = self._active_hold(fault.fleet_number)
        new_hold_reason = None
        expected = None
        attach_expected = None
        if service_decision == "do_not_release" and active is not None:
            if hold_reason_code is not None:
                return self._err(
                    "conflict",
                    "Fleet number already has active maintenance hold %s; the fault is attached to it instead of a new hold."
                    % active.hold_reference,
                    "hold_reason_code",
                )
            if expected_release_at is not None:
                if active.work_state == "pending_disposal_review":
                    return self._err(
                        "validation_failed",
                        "Active hold %s is under disposal review, so its expected release is cleared." % active.hold_reference,
                        "expected_release_at",
                    )
                attach_expected = self._parse_dt(expected_release_at)
                if attach_expected is None:
                    return self._err(
                        "validation_failed", "expected_release_at must be an ISO-8601 timestamp with an offset.", "expected_release_at"
                    )
                placed = self._parse_dt(active.placed_at)
                if placed is not None and attach_expected < placed:
                    return self._err(
                        "validation_failed", "expected_release_at cannot precede the hold's placed_at.", "expected_release_at"
                    )
        if service_decision == "do_not_release" and active is None:
            if hold_reason_code is None:
                return self._err(
                    "validation_failed",
                    "A do_not_release decision with no active hold requires hold_reason_code (one of safety_defect, mechanical_defect, damage_assessment, cleanliness_hazard).",
                    "hold_reason_code",
                )
            new_hold_reason = hold_reason_code
            if expected_release_at is not None:
                expected = self._parse_dt(expected_release_at)
                if expected is None:
                    return self._err(
                        "validation_failed", "expected_release_at must be an ISO-8601 timestamp with an offset.", "expected_release_at"
                    )
                if expected < judged:
                    return self._err(
                        "validation_failed", "expected_release_at cannot precede the placement instant.", "expected_release_at"
                    )
        cand = self.config.model_dump()
        ref = self._next_ref(cand, "classifications", "classification_seq", "SB-C-", 4)
        version = (prior.version + 1) if prior is not None else 1
        cand["classifications"][ref] = {
            "classification_reference": ref,
            "fault_reference": fault_reference,
            "version": version,
            "severity": severity,
            "service_decision": service_decision,
            "rationale": rationale.strip(),
            "classified_by": ACTOR,
            "classified_at": judged.isoformat(),
            "supersedes_classification_reference": prior.classification_reference if prior is not None else None,
            "override_reason": override_reason.strip() if (superseded and isinstance(override_reason, str) and override_reason.strip()) else None,
            "evidence_status": evidence_status,
        }
        cand["faults"][fault_reference]["status"] = "classified"
        refs = [fault_reference, ref] + ([prior.classification_reference] if prior is not None else [])
        if reclassify:
            note = "Superseded %s with %s (v%d, %s/%s)." % (
                prior.classification_reference,
                ref,
                version,
                severity,
                service_decision,
            )
            self._append_event(cand, "reclassified", note, refs)
        else:
            self._append_event(
                cand,
                "classified",
                "Classified fault %s as %s/%s in %s." % (fault_reference, severity, service_decision, ref),
                refs,
            )
        hold_ref = None
        if new_hold_reason is not None:
            hold_ref = self._next_ref(cand, "holds", "hold_seq", "SB-H-", 4)
            cand["holds"][hold_ref] = {
                "hold_reference": hold_ref,
                "fleet_number": fault.fleet_number,
                "reason_code": new_hold_reason,
                "fault_references": [fault_reference],
                "status": "active",
                "work_state": "awaiting_repair",
                "work_order_reference": None,
                "placed_at": judged.isoformat(),
                "placed_by": ACTOR,
                "expected_release_at": expected.isoformat() if expected is not None else None,
                "note": hold_note.strip() if isinstance(hold_note, str) and hold_note.strip() else None,
                "version": 1,
                "release": None,
                "void": None,
            }
            self._append_event(
                cand,
                "hold_placed",
                "Placed hold %s on %s (%s) for fault %s." % (hold_ref, fault.fleet_number, new_hold_reason, fault_reference),
                [hold_ref, fault.fleet_number, fault_reference],
            )
        elif service_decision == "do_not_release" and active is not None:
            hold_ref = active.hold_reference
            changed = fault_reference not in active.fault_references
            row = cand["holds"][hold_ref]
            if changed:
                row["fault_references"] = list(active.fault_references) + [fault_reference]
            if attach_expected is not None:
                row["expected_release_at"] = attach_expected.isoformat()
                changed = True
            if isinstance(hold_note, str) and hold_note.strip():
                row["note"] = hold_note.strip()
                changed = True
            if changed:
                row["version"] = active.version + 1
                self._append_event(
                    cand,
                    "hold_corrected",
                    "Attached %s to %s after do_not_release classification (%s); version %d."
                    % (fault_reference, hold_ref, ref, row["version"]),
                    [hold_ref, fault_reference, ref],
                )
        model, error = self._try_commit(cand)
        if error is not None:
            return error
        return {
            "classification": model.classifications[ref].model_dump(),
            "fault_status": model.faults[fault_reference].status,
            "hold": model.holds[hold_ref].model_dump() if hold_ref is not None else None,
        }

    @tool
    def classify_fault(
        self,
        fault_reference: str,
        severity: Severity,
        service_decision: ServiceDecision,
        rationale: str,
        classified_at: Annotated[Optional[str], Field(json_schema_extra={"format": "date-time"})] = None,
        override_reason: Optional[str] = None,
        hold_reason_code: Optional[HoldReasonCode] = None,
        expected_release_at: Annotated[Optional[str], Field(json_schema_extra={"format": "date-time"})] = None,
        hold_note: Optional[str] = None,
    ) -> dict:
        """Record the maintenance coordinator's severity and service judgement on a recorded fault.

        Args:
            fault_reference: Recorded fault to judge, e.g. SB-F-0001.
            severity: minor, major or critical; critical must carry do_not_release.
            service_decision: release_ok (minor only), monitor_and_repair (minor or major) or do_not_release (major or critical).
            rationale: Non-empty written justification of the judgement.
            classified_at: Judgement instant in PDT, at or after observed_at and not after the current instant; defaults to now.
            override_reason: Required when ServiceBay's own release record shows a verified later repair and the decision is do_not_release.
            hold_reason_code: Required for do_not_release when the fleet number has no active hold, which places the hold
                atomically; refused as a conflict when an active hold already exists because the fault is attached to it.
            expected_release_at: Optional expected release in PDT for a hold placed with this judgement.
            hold_note: Optional note stored on a hold placed with this judgement.

        Returns:
            A dict with the classification, the updated fault_status and the active hold (the one placed here or the
            fleet number's existing hold that now links the fault); a do_not_release judgement never returns hold null.
        """
        return self._classify(
            False,
            fault_reference,
            severity,
            service_decision,
            rationale,
            classified_at,
            override_reason,
            hold_reason_code,
            expected_release_at,
            hold_note,
        )

    @tool
    def reclassify_fault(
        self,
        fault_reference: str,
        severity: Severity,
        service_decision: ServiceDecision,
        rationale: str,
        classified_at: Annotated[Optional[str], Field(json_schema_extra={"format": "date-time"})] = None,
        override_reason: Optional[str] = None,
        hold_reason_code: Optional[HoldReasonCode] = None,
        expected_release_at: Annotated[Optional[str], Field(json_schema_extra={"format": "date-time"})] = None,
        hold_note: Optional[str] = None,
    ) -> dict:
        """Replace a classified fault's current judgement with a new version, keeping the prior one readable.

        Args:
            fault_reference: Classified fault whose current judgement is being replaced.
            severity: minor, major or critical; critical must carry do_not_release.
            service_decision: release_ok, monitor_and_repair or do_not_release, paired with severity per the catalog.
            rationale: Non-empty justification, including what changed since the prior version.
            classified_at: Judgement instant in PDT, at or after observed_at and not after the current instant; defaults to now.
            override_reason: Required when a verified later repair supersedes the evidence and the decision is do_not_release.
            hold_reason_code: Required for do_not_release when the fleet number has no active hold, which places the hold
                atomically; refused as a conflict when an active hold already exists because the fault is attached to it.
            expected_release_at: Optional expected release in PDT for a hold placed with this judgement.
            hold_note: Optional note stored on a hold placed with this judgement.

        Returns:
            A dict with the new classification (version incremented, supersedes_classification_reference set), the
            fault_status and the active hold (newly placed or the existing hold that now links the fault). Prior
            versions are never edited.
        """
        return self._classify(
            True,
            fault_reference,
            severity,
            service_decision,
            rationale,
            classified_at,
            override_reason,
            hold_reason_code,
            expected_release_at,
            hold_note,
        )
    def _check_fault_links(
        self, fleet_number: str, reason_code: str, fault_references, allow_scheduled_links: bool = False
    ):
        if not isinstance(reason_code, str) or reason_code not in HOLD_REASON_CODES:
            return None, self._err("validation_failed", "reason_code is not in the hold reason catalog.", "reason_code")
        links = self._str_list(fault_references) if fault_references is not None else []
        if links is None:
            return None, self._err("validation_failed", "fault_references must be a list of fault references.", "fault_references")
        unique: List[str] = []
        for ref in links:
            if ref not in unique:
                unique.append(ref)
        if reason_code == "scheduled_service" and unique and not allow_scheduled_links:
            return None, self._err(
                "validation_failed", "reason_code scheduled_service must link no fault references.", "fault_references"
            )
        if reason_code != "scheduled_service" and not unique:
            return None, self._err(
                "validation_failed", "A fault-driven hold requires at least one fault reference.", "fault_references"
            )
        for ref in unique:
            fault = self.config.faults.get(ref)
            if fault is None:
                return None, self._err("not_found", "Fault reference %s does not exist." % ref, "fault_references")
            if fault.status != "classified":
                return None, self._err(
                    "precondition_failed", "Fault %s is not classified; only classified faults can drive a hold." % ref, "fault_references"
                )
            if fault.fleet_number != fleet_number:
                return None, self._err(
                    "validation_failed",
                    "Fault %s was observed on %s, not on %s; a hold links only faults on its own fleet number."
                    % (ref, fault.fleet_number, fleet_number),
                    "fault_references",
                )
            current = self._current_classification(ref)
            if current is None or current.service_decision not in ("monitor_and_repair", "do_not_release"):
                return None, self._err(
                    "precondition_failed",
                    "Fault %s has no current classification of monitor_and_repair or do_not_release." % ref,
                    "fault_references",
                )
        return unique, None

    @tool
    def place_hold(
        self,
        fleet_number: str,
        reason_code: HoldReasonCode,
        fault_references: Optional[List[str]] = None,
        placed_at: Annotated[Optional[str], Field(json_schema_extra={"format": "date-time"})] = None,
        expected_release_at: Annotated[Optional[str], Field(json_schema_extra={"format": "date-time"})] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Place the single active maintenance hold that makes a fleet number unavailable.

        Args:
            fleet_number: Fleet number from the roster with no active hold, e.g. AC-01.
            reason_code: safety_defect, mechanical_defect, damage_assessment, scheduled_service or cleanliness_hazard.
            fault_references: Classified faults on this fleet number driving the hold; required unless reason_code is
                scheduled_service, which must link none.
            placed_at: Placement instant in PDT, not after the current instant; defaults to now.
            expected_release_at: Optional expected release in PDT; must not precede placed_at.
            note: Optional coordinator note describing the work.

        Returns:
            The created hold with hold_reference, status active, work_state awaiting_repair and version 1.
            A second concurrent hold on the same fleet number is refused; attach the fault to the existing hold instead.
        """
        if not isinstance(fleet_number, str) or fleet_number not in self.config.fleet:
            return self._err("not_found", "Fleet number is not in the ServiceBay fleet reference.", "fleet_number")
        existing = self._active_hold(fleet_number)
        if existing is not None:
            return self._err(
                "conflict",
                "Fleet number already has active maintenance hold %s; correct that hold to attach the additional fault."
                % existing.hold_reference,
                "fleet_number",
            )
        links, link_error = self._check_fault_links(fleet_number, reason_code, fault_references)
        if link_error is not None:
            return link_error
        if note is not None and not isinstance(note, str):
            return self._err("validation_failed", "note must be text.", "note")
        if placed_at is None:
            placed = self._now()
        else:
            placed = self._parse_dt(placed_at)
            if placed is None:
                return self._err("validation_failed", "placed_at must be an ISO-8601 timestamp with an offset.", "placed_at")
        if placed > self._now():
            return self._err("validation_failed", "placed_at cannot be in the future.", "placed_at")
        expected = None
        if expected_release_at is not None:
            expected = self._parse_dt(expected_release_at)
            if expected is None:
                return self._err(
                    "validation_failed", "expected_release_at must be an ISO-8601 timestamp with an offset.", "expected_release_at"
                )
            if expected < placed:
                return self._err("validation_failed", "expected_release_at cannot precede placed_at.", "expected_release_at")
        cand = self.config.model_dump()
        ref = self._next_ref(cand, "holds", "hold_seq", "SB-H-", 4)
        cand["holds"][ref] = {
            "hold_reference": ref,
            "fleet_number": fleet_number,
            "reason_code": reason_code,
            "fault_references": links,
            "status": "active",
            "work_state": "awaiting_repair",
            "work_order_reference": None,
            "placed_at": placed.isoformat(),
            "placed_by": ACTOR,
            "expected_release_at": expected.isoformat() if expected is not None else None,
            "note": note.strip() if isinstance(note, str) and note.strip() else None,
            "version": 1,
            "release": None,
            "void": None,
        }
        self._append_event(
            cand,
            "hold_placed",
            "Placed hold %s on %s (%s)." % (ref, fleet_number, reason_code),
            [ref, fleet_number] + links,
        )
        model, error = self._try_commit(cand)
        if error is not None:
            return error
        return model.holds[ref].model_dump()

    @tool
    def correct_hold(
        self,
        hold_reference: str,
        correction_reason: str,
        fleet_number: Optional[str] = None,
        expected_release_at: Annotated[Optional[str], Field(json_schema_extra={"format": "date-time"})] = None,
        note: Optional[str] = None,
        work_state: Optional[WorkState] = None,
        fault_references: Optional[List[str]] = None,
    ) -> dict:
        """Amend an active hold in place, keeping the same hold reference and incrementing its version.

        Args:
            hold_reference: Active hold to amend, e.g. SB-H-0001.
            correction_reason: Why the hold is being corrected; stored on the audit event.
            fleet_number: Corrected fleet number; must exist and have no other active hold.
            expected_release_at: Corrected expected release in PDT, not before placed_at; ignored and cleared when the
                resulting work_state is pending_disposal_review.
            note: Replacement note text.
            work_state: awaiting_repair, awaiting_parts, in_repair or pending_disposal_review; pending_disposal_review
                clears the expected release and keeps the hold active.
            fault_references: Replacement complete list of linked classified faults, including any newly attached one.

        Returns:
            The updated active hold with version incremented, its fault links and its expected release. A released or
            voided hold, a fleet number with another active hold, or an invalid fault link is refused.
        """
        if not isinstance(hold_reference, str):
            return self._err("validation_failed", "hold_reference must be a string.", "hold_reference")
        hold = self.config.holds.get(hold_reference)
        if hold is None:
            return self._err("not_found", "Hold reference does not exist.", "hold_reference")
        if hold.status != "active":
            return self._err("precondition_failed", "Only an active hold can be corrected.", "hold_reference")
        if not isinstance(correction_reason, str) or not correction_reason.strip():
            return self._err("validation_failed", "correction_reason is required.", "correction_reason")
        new_fleet = hold.fleet_number
        if fleet_number is not None:
            if not isinstance(fleet_number, str) or fleet_number not in self.config.fleet:
                return self._err("not_found", "Fleet number is not in the ServiceBay fleet reference.", "fleet_number")
            other = self._active_hold(fleet_number, exclude=hold_reference)
            if other is not None:
                return self._err(
                    "conflict",
                    "Fleet number %s already has active hold %s." % (fleet_number, other.hold_reference),
                    "fleet_number",
                )
            new_fleet = fleet_number
        new_links = list(hold.fault_references)
        if fault_references is not None:
            links, link_error = self._check_fault_links(
                new_fleet, hold.reason_code, fault_references, allow_scheduled_links=True
            )
            if link_error is not None:
                return link_error
            new_links = links
        elif new_fleet != hold.fleet_number:
            links, link_error = self._check_fault_links(
                new_fleet, hold.reason_code, hold.fault_references, allow_scheduled_links=True
            )
            if link_error is not None:
                return link_error
            new_links = links
        for fault in self.config.faults.values():
            if fault.status != "classified":
                continue
            current = self._current_classification(fault.fault_reference)
            if current is None or current.service_decision != "do_not_release":
                continue
            if fault.fleet_number in (hold.fleet_number, new_fleet) and fault.fault_reference not in new_links:
                return self._err(
                    "precondition_failed",
                    "This correction would leave open do_not_release fault %s without an active hold; reclassify that fault first."
                    % fault.fault_reference,
                    "fault_references",
                )
        new_state = hold.work_state
        if work_state is not None:
            if not isinstance(work_state, str) or work_state not in WORK_STATES:
                return self._err("validation_failed", "work_state is not in the work state catalog.", "work_state")
            new_state = work_state
        placed = self._parse_dt(hold.placed_at)
        new_expected = self._parse_dt(hold.expected_release_at) if hold.expected_release_at is not None else None
        if new_state == "pending_disposal_review":
            new_expected = None
        elif expected_release_at is not None:
            new_expected = self._parse_dt(expected_release_at)
            if new_expected is None:
                return self._err(
                    "validation_failed", "expected_release_at must be an ISO-8601 timestamp with an offset.", "expected_release_at"
                )
            if placed is not None and new_expected < placed:
                return self._err("validation_failed", "expected_release_at cannot precede placed_at.", "expected_release_at")
        new_note = hold.note
        if note is not None:
            if not isinstance(note, str):
                return self._err("validation_failed", "note must be text.", "note")
            new_note = note.strip() or None
        cand = self.config.model_dump()
        row = cand["holds"][hold_reference]
        row["fleet_number"] = new_fleet
        row["fault_references"] = new_links
        row["work_state"] = new_state
        row["expected_release_at"] = new_expected.isoformat() if new_expected is not None else None
        row["note"] = new_note
        row["version"] = hold.version + 1
        self._append_event(
            cand,
            "hold_corrected",
            "Corrected hold %s (v%d): %s" % (hold_reference, hold.version + 1, correction_reason.strip()),
            [hold_reference, new_fleet] + new_links,
        )
        model, error = self._try_commit(cand)
        if error is not None:
            return error
        return model.holds[hold_reference].model_dump()

    @tool
    def record_repair_progress(
        self,
        hold_reference: str,
        work_state: WorkState,
        work_order_reference: str,
        progress_note: Optional[str] = None,
        expected_release_at: Annotated[Optional[str], Field(json_schema_extra={"format": "date-time"})] = None,
    ) -> dict:
        """Record repair progress and the work order reference on an active hold without releasing it.

        Args:
            hold_reference: Active hold receiving the progress update.
            work_state: awaiting_repair, awaiting_parts or in_repair; pending_disposal_review is refused here (use correct_hold).
            work_order_reference: Non-empty repair work order reference, copied into release evidence on release.
            progress_note: Short note on parts, technician or ETA.
            expected_release_at: Revised expected release in PDT, not before placed_at.

        Returns:
            The updated hold, still active and at version incremented, so the fleet number's maintenance_status
            stays hold_active and the vehicle stays unavailable.
        """
        if not isinstance(hold_reference, str):
            return self._err("validation_failed", "hold_reference must be a string.", "hold_reference")
        hold = self.config.holds.get(hold_reference)
        if hold is None:
            return self._err("not_found", "Hold reference does not exist.", "hold_reference")
        if hold.status != "active":
            return self._err("precondition_failed", "Only an active hold can receive repair progress.", "hold_reference")
        if not isinstance(work_state, str) or work_state not in WORK_STATES:
            return self._err("validation_failed", "work_state is not in the work state catalog.", "work_state")
        if work_state == "pending_disposal_review":
            return self._err(
                "validation_failed", "pending_disposal_review is set through correct_hold, not repair progress.", "work_state"
            )
        if not isinstance(work_order_reference, str) or not work_order_reference.strip():
            return self._err(
                "validation_failed", "work_order_reference is required to record repair progress.", "work_order_reference"
            )
        placed = self._parse_dt(hold.placed_at)
        new_expected = self._parse_dt(hold.expected_release_at) if hold.expected_release_at is not None else None
        if expected_release_at is not None:
            new_expected = self._parse_dt(expected_release_at)
            if new_expected is None:
                return self._err(
                    "validation_failed", "expected_release_at must be an ISO-8601 timestamp with an offset.", "expected_release_at"
                )
            if placed is not None and new_expected < placed:
                return self._err("validation_failed", "expected_release_at cannot precede placed_at.", "expected_release_at")
        cand = self.config.model_dump()
        row = cand["holds"][hold_reference]
        row["work_state"] = work_state
        row["work_order_reference"] = work_order_reference.strip()
        row["expected_release_at"] = new_expected.isoformat() if new_expected is not None else None
        if isinstance(progress_note, str) and progress_note.strip():
            row["note"] = progress_note.strip()
        row["version"] = hold.version + 1
        self._append_event(
            cand,
            "repair_progress_recorded",
            "Hold %s moved to %s on work order %s." % (hold_reference, work_state, work_order_reference.strip()),
            [hold_reference, hold.fleet_number] + list(hold.fault_references),
        )
        model, error = self._try_commit(cand)
        if error is not None:
            return error
        return model.holds[hold_reference].model_dump()

    @tool
    def release_hold(
        self,
        hold_reference: str,
        repaired_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        verified_by: str,
        repair_odometer_miles: int,
        work_order_reference: Optional[str] = None,
        verified_at: Annotated[Optional[str], Field(json_schema_extra={"format": "date-time"})] = None,
        repair_notes: Optional[str] = None,
    ) -> dict:
        """Release an active hold against complete verified repair evidence and resolve its faults.

        Args:
            hold_reference: Active hold being released.
            repaired_at: When the repair was completed, PDT, at or after every linked fault's observed_at and not in the future.
            verified_by: Non-empty name of the person who verified the repair.
            repair_odometer_miles: Odometer in whole miles at repair, not below the linked faults' highest odometer.
            work_order_reference: Repair work order reference; required when the hold does not already store one.
            verified_at: When the repair was verified, PDT, at or after repaired_at and not in the future; defaults to now.
            repair_notes: Optional description of the repair performed.

        Returns:
            The released hold with its release evidence, version incremented and status released. Linked faults become
            resolved; the fleet number reads clear only when no other active hold exists.
        """
        if not isinstance(hold_reference, str):
            return self._err("validation_failed", "hold_reference must be a string.", "hold_reference")
        hold = self.config.holds.get(hold_reference)
        if hold is None:
            return self._err("not_found", "Hold reference does not exist.", "hold_reference")
        if hold.status != "active":
            return self._err("precondition_failed", "Only an active hold can be released.", "hold_reference")
        stored_order = hold.work_order_reference
        order = stored_order
        if work_order_reference is not None:
            if not isinstance(work_order_reference, str) or not work_order_reference.strip():
                return self._err("validation_failed", "work_order_reference must be non-empty text.", "work_order_reference")
            order = work_order_reference.strip()
        if not isinstance(order, str) or not order.strip():
            return self._err(
                "validation_failed", "work_order_reference is required to release a hold that stores none.", "work_order_reference"
            )
        repaired = self._parse_dt(repaired_at)
        if repaired is None:
            return self._err("validation_failed", "repaired_at must be an ISO-8601 timestamp with an offset.", "repaired_at")
        if repaired > self._now():
            return self._err("validation_failed", "repaired_at cannot be in the future.", "repaired_at")
        if verified_at is None:
            verified = self._now()
        else:
            verified = self._parse_dt(verified_at)
            if verified is None:
                return self._err("validation_failed", "verified_at must be an ISO-8601 timestamp with an offset.", "verified_at")
        if verified > self._now():
            return self._err("validation_failed", "verified_at cannot be in the future.", "verified_at")
        if verified < repaired:
            return self._err("validation_failed", "verified_at cannot precede repaired_at.", "verified_at")
        if not isinstance(verified_by, str) or not verified_by.strip():
            return self._err("validation_failed", "verified_by is required.", "verified_by")
        if not self._is_int(repair_odometer_miles) or repair_odometer_miles < 0:
            return self._err("validation_failed", "repair_odometer_miles must be a whole number of miles.", "repair_odometer_miles")
        for fault_ref in hold.fault_references:
            fault = self.config.faults.get(fault_ref)
            if fault is None:
                continue
            observed = self._parse_dt(fault.observed_at)
            if observed is not None and repaired < observed:
                return self._err(
                    "validation_failed",
                    "repaired_at cannot precede the observed_at of linked fault %s." % fault_ref,
                    "repaired_at",
                )
            if repair_odometer_miles < fault.odometer_miles:
                return self._err(
                    "validation_failed",
                    "repair_odometer_miles cannot be below the odometer of linked fault %s (%d)."
                    % (fault_ref, fault.odometer_miles),
                    "repair_odometer_miles",
                )
        if not hold.fault_references:
            highest = self._highest_odometer(hold.fleet_number)
            if repair_odometer_miles < highest:
                return self._err(
                    "validation_failed",
                    "repair_odometer_miles cannot be below %d, the last recorded odometer on %s." % (highest, hold.fleet_number),
                    "repair_odometer_miles",
                )
        cand = self.config.model_dump()
        row = cand["holds"][hold_reference]
        row["status"] = "released"
        row["work_order_reference"] = order
        row["version"] = hold.version + 1
        row["release"] = {
            "work_order_reference": order,
            "repaired_at": repaired.isoformat(),
            "verified_at": verified.isoformat(),
            "verified_by": verified_by.strip(),
            "repair_odometer_miles": repair_odometer_miles,
            "repair_notes": repair_notes.strip() if isinstance(repair_notes, str) and repair_notes.strip() else None,
        }
        for fault_ref in hold.fault_references:
            if fault_ref in cand["faults"]:
                cand["faults"][fault_ref]["status"] = "resolved"
        self._append_event(
            cand,
            "hold_released",
            "Released hold %s on %s against work order %s; linked faults resolved." % (hold_reference, hold.fleet_number, order),
            [hold_reference, hold.fleet_number] + list(hold.fault_references),
        )
        model, error = self._try_commit(cand)
        if error is not None:
            return error
        return model.holds[hold_reference].model_dump()

    @tool
    def void_hold(self, hold_reference: str, reason: str) -> dict:
        """Void an active hold that was placed in error, never leaving a do_not_release fault unheld.

        Args:
            hold_reference: Active hold being voided as a placement error.
            reason: Non-empty reason such as wrong fleet number, duplicate or mis-keyed reason; stored as void.reason.

        Returns:
            The voided hold with its void record, its cleared_by_classification_references and version incremented; its
            faults stay classified and open. The void is refused while any fault on that fleet number still carries a
            current do_not_release judgement.
        """
        if not isinstance(hold_reference, str):
            return self._err("validation_failed", "hold_reference must be a string.", "hold_reference")
        hold = self.config.holds.get(hold_reference)
        if hold is None:
            return self._err("not_found", "Hold reference does not exist.", "hold_reference")
        if hold.status != "active":
            return self._err("precondition_failed", "Only an active hold can be voided.", "hold_reference")
        if not isinstance(reason, str) or not reason.strip():
            return self._err("validation_failed", "reason is required.", "reason")
        cleared_references: List[str] = []
        for fault in self.config.faults.values():
            if fault.fleet_number != hold.fleet_number or fault.status != "classified":
                continue
            current = self._current_classification(fault.fault_reference)
            if current is None:
                continue
            if current.service_decision == "do_not_release":
                return self._err(
                    "precondition_failed",
                    "Voiding would leave open do_not_release fault %s on %s without an active hold; reclassify that "
                    "fault first." % (fault.fault_reference, hold.fleet_number),
                    "hold_reference",
                )
            if any(c.service_decision == "do_not_release" for c in self._classifications_for(fault.fault_reference)):
                cleared_references.append(current.classification_reference)
        cleared_references.sort(key=self._ref_order)
        cand = self.config.model_dump()
        row = cand["holds"][hold_reference]
        row["status"] = "voided"
        row["version"] = hold.version + 1
        row["void"] = {
            "reason": reason.strip(),
            "voided_at": cand["current_time"],
            "voided_by": ACTOR,
            "cleared_by_classification_references": cleared_references,
        }
        self._append_event(
            cand,
            "hold_voided",
            "Voided hold %s: %s" % (hold_reference, reason.strip()),
            [hold_reference, hold.fleet_number] + list(hold.fault_references),
        )
        model, error = self._try_commit(cand)
        if error is not None:
            return error
        return model.holds[hold_reference].model_dump()
    def _fault_row(self, fault: FaultReport) -> dict:
        current = self._current_classification(fault.fault_reference)
        summary = None
        if current is not None:
            summary = {
                "classification_reference": current.classification_reference,
                "version": current.version,
                "severity": current.severity,
                "service_decision": current.service_decision,
                "evidence_status": current.evidence_status,
                "classified_at": current.classified_at,
            }
        row = fault.model_dump()
        row["current_classification"] = summary
        row["hold_references"] = [h.hold_reference for h in self._holds_for_fault(fault.fault_reference)]
        return row

    @tool
    def list_faults(
        self,
        fleet_number: Optional[str] = None,
        status: Optional[Literal["recorded", "classified", "resolved", "voided"]] = None,
        return_ticket_reference: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """List fault reports newest first, with each fault's current judgement and hold linkage.

        Args:
            fleet_number: Restrict to one fleet number from the roster.
            status: Restrict to recorded, classified, resolved or voided.
            return_ticket_reference: Restrict to faults from one ReturnBay return ticket.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page from 1 to 100; defaults to 20.

        Returns:
            A dict with faults (each carrying the stored observation, status, current_classification summary or null,
            and hold_references), plus page, page_size and total. Nothing is persisted.
        """
        if fleet_number is not None:
            if not isinstance(fleet_number, str):
                return self._err("validation_failed", "fleet_number must be a string.", "fleet_number")
            if fleet_number not in self.config.fleet:
                return self._err("not_found", "Fleet number is not in the ServiceBay fleet reference.", "fleet_number")
        if status is not None and status not in ("recorded", "classified", "resolved", "voided"):
            return self._err("validation_failed", "status must be one of recorded, classified, resolved, voided.", "status")
        rows = sorted(self.config.faults.values(), key=lambda f: self._ref_order(f.fault_reference), reverse=True)
        selected = []
        for fault in rows:
            if fleet_number is not None and fault.fleet_number != fleet_number:
                continue
            if status is not None and fault.status != status:
                continue
            if return_ticket_reference is not None and fault.return_ticket_reference != return_ticket_reference:
                continue
            selected.append(self._fault_row(fault))
        paged, error = self._page(selected, page, page_size)
        if error is not None:
            return error
        return {
            "faults": paged["rows"],
            "page": paged["page"],
            "page_size": paged["page_size"],
            "total": paged["total"],
        }

    @tool
    def get_fault(self, fault_reference: str) -> dict:
        """Read one fault with every classification version and the holds that link it.

        Args:
            fault_reference: Fault reference from record_fault or list_faults, e.g. SB-F-0001.

        Returns:
            The stored observation with status and void_reason, classifications newest version first, and the linked
            holds with status, version, release and void objects. Superseded judgements stay readable.
        """
        if not isinstance(fault_reference, str):
            return self._err("validation_failed", "fault_reference must be a string.", "fault_reference")
        fault = self.config.faults.get(fault_reference)
        if fault is None:
            return self._err("not_found", "Fault reference does not exist.", "fault_reference")
        row = fault.model_dump()
        row["classifications"] = [c.model_dump() for c in self._classifications_for(fault_reference)]
        row["holds"] = [
            {
                "hold_reference": h.hold_reference,
                "status": h.status,
                "version": h.version,
                "release": h.release.model_dump() if h.release is not None else None,
                "void": h.void.model_dump() if h.void is not None else None,
            }
            for h in self._holds_for_fault(fault_reference)
        ]
        return row

    @tool
    def list_holds(
        self,
        fleet_number: Optional[str] = None,
        status: Optional[Literal["active", "released", "voided"]] = None,
        reason_code: Optional[HoldReasonCode] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """List maintenance holds newest first so the active hold can be found and released or voided.

        Args:
            fleet_number: Restrict to one fleet number from the roster.
            status: Restrict to active, released or voided.
            reason_code: Restrict to one hold reason code from the catalog.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page from 1 to 100; defaults to 20.

        Returns:
            A dict with holds (complete hold records including fault_references, status, work_state, version, release
            and void), plus page, page_size and total.
        """
        if fleet_number is not None:
            if not isinstance(fleet_number, str):
                return self._err("validation_failed", "fleet_number must be a string.", "fleet_number")
            if fleet_number not in self.config.fleet:
                return self._err("not_found", "Fleet number is not in the ServiceBay fleet reference.", "fleet_number")
        if status is not None and status not in ("active", "released", "voided"):
            return self._err("validation_failed", "status must be one of active, released, voided.", "status")
        if reason_code is not None and reason_code not in HOLD_REASON_CODES:
            return self._err("validation_failed", "reason_code is not in the hold reason catalog.", "reason_code")
        rows = sorted(self.config.holds.values(), key=lambda h: self._ref_order(h.hold_reference), reverse=True)
        selected = []
        for hold in rows:
            if fleet_number is not None and hold.fleet_number != fleet_number:
                continue
            if status is not None and hold.status != status:
                continue
            if reason_code is not None and hold.reason_code != reason_code:
                continue
            selected.append(hold.model_dump())
        paged, error = self._page(selected, page, page_size)
        if error is not None:
            return error
        return {
            "holds": paged["rows"],
            "page": paged["page"],
            "page_size": paged["page_size"],
            "total": paged["total"],
        }

    @tool
    def list_maintenance_events(
        self,
        fault_reference: Optional[str] = None,
        hold_reference: Optional[str] = None,
        fleet_number: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """List the append-only maintenance event trail newest first, filtered by fault, hold or fleet number.

        Args:
            fault_reference: Restrict to events touching this fault reference.
            hold_reference: Restrict to events touching this hold reference.
            fleet_number: Restrict to events touching this fleet number; must exist in the roster.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page from 1 to 100; defaults to 20.

        Returns:
            A dict with events (event_id, occurred_at, event_type, actor, note and references), plus page, page_size
            and total. At least one filter is required.
        """
        if fault_reference is None and hold_reference is None and fleet_number is None:
            return self._err(
                "validation_failed",
                "Provide at least one of fault_reference, hold_reference or fleet_number.",
                "fleet_number",
            )
        for name, value in (
            ("fault_reference", fault_reference),
            ("hold_reference", hold_reference),
            ("fleet_number", fleet_number),
        ):
            if value is not None and not isinstance(value, str):
                return self._err("validation_failed", "%s must be a string." % name, name)
        if fleet_number is not None and fleet_number not in self.config.fleet:
            return self._err("not_found", "Fleet number is not in the ServiceBay fleet reference.", "fleet_number")
        rows = sorted(self.config.events.values(), key=lambda e: self._ref_order(e.event_id), reverse=True)
        selected = []
        for event in rows:
            if fault_reference is not None and fault_reference not in event.references:
                continue
            if hold_reference is not None and hold_reference not in event.references:
                continue
            if fleet_number is not None and fleet_number not in event.references:
                continue
            selected.append(event.model_dump())
        paged, error = self._page(selected, page, page_size)
        if error is not None:
            return error
        return {
            "events": paged["rows"],
            "page": paged["page"],
            "page_size": paged["page_size"],
            "total": paged["total"],
        }
def advance(state: dict, new_time: str) -> dict:
    """Move the runtime clock forward; ServiceBay applies no time-driven maintenance effect."""
    try:
        parsed = datetime.fromisoformat(new_time)
    except (TypeError, ValueError):
        return state
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return state
    current = datetime.fromisoformat(state["current_time"])
    if parsed < current:
        return state
    state["current_time"] = parsed.isoformat()
    return state


DATABASE_SCHEMA = [
    FleetVehicle,
    FaultReport,
    FaultClassification,
    HoldRelease,
    HoldVoid,
    MaintenanceHold,
    MaintenanceEvent,
    FleetMaintenanceStatus,
    ServiceBayState,
]

TOOL_CLASS = ServiceBay
