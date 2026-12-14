"""HydroPlumeCalc — hydrologic-evidence console for the Willamette Basin Water Authority.

One signed-in watershed hydrologist: BASIN-OR-04 station graph, redundant-probe drift
diagnosis, advection/dilution intake projection, exact Decimal formula evaluation,
environmental unit conversion, and numbered save/supersede plume assessments.
No regulatory threshold, valve, privilege or filing state lives here.
"""

import ast
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # IANA tz database; the incident window is PDT (UTC-7).
    from zoneinfo import ZoneInfo

    _PACIFIC = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover - tzdata unavailable on the host
    _PACIFIC = timezone(timedelta(hours=-7), "PDT")


# --------------------------------------------------------------------------------------
# Constants (all scenario-local unless pinned by the shared facts)
# --------------------------------------------------------------------------------------
OPENING_TIME = "2026-08-24T15:00:00+00:00"
INTAKE_STATION_ID = "INTAKE-SALEM-02"
CASE_ID = "MON-2026-0824"
CORRIDOR_ID = "BASIN-OR-04"
MONITORING_ROOT = "/monitoring/2026-08-24/BASIN-OR-04/"

STATION_ROLES = ("upstream_monitor", "redundant_probe", "confluence_monitor", "intake")
ANALYTES = ("DIOXANE_14",)
QUALIFIERS = ("valid", "flagged", "rejected")
ASSESSMENT_STATUSES = ("saved", "superseded")
SUPERSEDE_REASONS = (
    "post_plume_all_clear",
    "input_correction",
    "time_base_correction",
    "station_misidentification",
)

DRIFT_TOLERANCE = Decimal("0.05")          # simulator-local absolute acceptance tolerance (ug/L)
CONCURRENCY_WINDOW = timedelta(minutes=15)  # paired readings must be concurrent
ALL_CLEAR_MAX = Decimal("0.40")             # simulator-local operational all-clear (ug/L)
CONFIRMATION_BOTTLE = "SMP-BTL-0824"
FORMULA_LIMIT = Decimal("1e30")
MAX_CONCENTRATION_UGL = Decimal("1e12")  # magnitude guard for stored/reported concentrations
MAX_MAGNITUDE = Decimal("1e18")          # magnitude guard for velocities and converted quantities
FORMULA_MAX_LENGTH = 512
FORMULA_MAX_EXPONENT = 12
FORMULA_FUNCTIONS = {"sqrt": (1, 1), "abs": (1, 1), "min": (1, 4), "max": (1, 4)}

UNIT_ALIASES = {
    "ug/l": "ug/L",
    "µg/l": "ug/L",
    "μg/l": "ug/L",
    "mcg/l": "ug/L",
    "mg/l": "mg/L",
    "km/hr": "km/hr",
    "km/h": "km/hr",
    "kph": "km/hr",
    "m/s": "m/s",
    "cfs": "cfs",
    "ft3/s": "cfs",
    "ft³/s": "cfs",
    "m3/s": "m3/s",
    "m³/s": "m3/s",
    "cms": "m3/s",
    "psi": "psi",
    "kpa": "kPa",
}
UNIT_DIMENSION = {
    "ug/L": "concentration",
    "mg/L": "concentration",
    "km/hr": "velocity",
    "m/s": "velocity",
    "cfs": "flow",
    "m3/s": "flow",
    "psi": "pressure",
    "kPa": "pressure",
}
# (op, operand): "mul" multiplies, "div" divides by the defined constant.
UNIT_CONVERSIONS = {
    ("ug/L", "mg/L"): ("mul", Decimal("0.001")),
    ("mg/L", "ug/L"): ("mul", Decimal("1000")),
    ("km/hr", "m/s"): ("div", Decimal("3.6")),
    ("m/s", "km/hr"): ("mul", Decimal("3.6")),
    ("cfs", "m3/s"): ("mul", Decimal("0.028316846592")),
    ("m3/s", "cfs"): ("div", Decimal("0.028316846592")),
    ("psi", "kPa"): ("mul", Decimal("6.894757293168361")),
    ("kPa", "psi"): ("div", Decimal("6.894757293168361")),
}


# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------
def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"success": False, "error": body}


def _type_error(field: str, expected: str) -> dict:
    return _err("invalid_argument_type", "{} must be {}.".format(field, expected), field)


def _parse_instant(text: str, field: str):
    """Parse an RFC 3339 instant that carries an explicit UTC offset."""
    if not isinstance(text, str):
        return None, _type_error(field, "an RFC 3339 string")
    raw = text.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None, _err(
            "invalid_instant", "{} {!r} is not an RFC 3339 instant.".format(field, text), field
        )
    if parsed.tzinfo is None:
        return None, _err(
            "missing_timezone",
            "{} {!r} has no UTC offset; supply one such as -07:00 or Z.".format(field, text),
            field,
        )
    return parsed, None


def _fmt_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fmt_local(value: datetime) -> str:
    return value.astimezone(_PACIFIC).isoformat(timespec="seconds")


def _q(value: Decimal, places: int = 2) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 60
        try:
            quantized = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
        except (InvalidOperation, ValueError):
            return value
    if quantized == 0:
        quantized = abs(quantized)
    return quantized


def _f2(value: Decimal) -> str:
    return str(_q(value, 2))


def _hours_delta(hours: Decimal) -> timedelta:
    with localcontext() as ctx:
        ctx.prec = 60
        micros = (hours * Decimal(3600) * Decimal(1000000)).to_integral_value(
            rounding=ROUND_HALF_UP
        )
    return timedelta(microseconds=int(micros))


def _decimal_text(text, field: str, allow_zero: bool = True,
                  max_abs: Optional[Decimal] = None):
    if not isinstance(text, str):
        return None, _type_error(field, "a decimal string")
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError):
        return None, _err("invalid_decimal", "{} {!r} is not a decimal number.".format(field, text), field)
    if not value.is_finite():
        return None, _err("non_finite_value", "{} must be a finite decimal.".format(field), field)
    if not allow_zero and value == 0:
        return None, _err("invalid_value", "{} must not be zero.".format(field), field)
    if max_abs is not None and abs(value) > max_abs:
        return None, _err(
            "value_out_of_range",
            "{} {!r} exceeds the supported magnitude of {}; supply a smaller finite decimal.".format(
                field, text, max_abs
            ),
            field,
        )
    return value, None


def _magnitude_error(field: str, value: Decimal, limit: Decimal) -> dict:
    return _err(
        "value_out_of_range",
        "{} {} exceeds the supported magnitude of {}; supply a smaller finite decimal.".format(
            field, value, limit
        ),
        field,
    )


def _walk_paths(adjacency: dict, start: str):
    """Enumerate every simple downstream (or reversed) path from start."""
    paths: List[list] = []
    cycle = [False]

    def dfs(node, acc, visited):
        outs = adjacency.get(node) or []
        if not outs:
            paths.append(list(acc))
            return
        for nxt, reach in outs:
            if nxt in visited:
                cycle[0] = True
                continue
            visited.add(nxt)
            acc.append((nxt, reach))
            dfs(nxt, acc, visited)
            acc.pop()
            visited.discard(nxt)

    dfs(start, [], {start})
    return paths, cycle[0]


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------
class Station(BaseModel):
    """Authority-authored BASIN-OR-04 monitoring node."""

    station_id: str = Field(description="Canonical station code cited by observations and assessments.")
    name: str = Field(description="Human-readable station name.")
    role: Literal["upstream_monitor", "redundant_probe", "confluence_monitor", "intake"] = Field(
        description="Network role; intake marks the terminal node."
    )
    distance_to_intake_km: str = Field(description="Decimal km along the corridor to INTAKE-SALEM-02.")
    paired_probe_of: Optional[str] = Field(
        default=None, description="Primary station id when this node is a redundant probe."
    )
    lateral_offset_km: str = Field(description="Decimal km offset from the paired primary station.")
    analytes: List[str] = Field(default_factory=list, description="Analyte catalog codes routed here.")


class Reach(BaseModel):
    """Directed downstream segment between two stations."""

    reach_id: str = Field(description="Reach identifier, passed in reach_ids.")
    from_station_id: str = Field(description="Upstream station of the segment.")
    to_station_id: str = Field(description="Downstream station of the segment.")
    length_km: str = Field(description="Decimal segment length in km.")
    velocity_kmh: str = Field(description="Decimal plug-flow velocity in km/hr.")
    travel_hours: str = Field(description="Derived length_km / velocity_kmh kept for citation.")
    dilution_factor_to_intake: Optional[str] = Field(
        default=None, description="Dimensionless dilution applied before the intake; null when none stored."
    )


class SensorObservation(BaseModel):
    """Immutable raw analyte measurement."""

    observation_id: str = Field(description="Observation identifier cited by diagnoses and assessments.")
    case_id: str = Field(description="Incident case the observation belongs to.")
    station_id: str = Field(description="Station that produced the value.")
    analyte: Literal["DIOXANE_14"] = Field(description="Analyte catalog code.")
    value: str = Field(description="Decimal concentration as measured, never corrected in place.")
    unit: Literal["ug/L"] = Field(description="Canonical concentration unit.")
    observed_at_utc: str = Field(description="Measurement instant in UTC.")
    observed_at_local: str = Field(description="Same instant in America/Los_Angeles, display only.")
    qualifier: Literal["valid", "flagged", "rejected"] = Field(
        description="Data qualifier; flagged or rejected values are not transport evidence."
    )
    source_system: str = Field(description="Originating system, ValveSamplerBox.")
    source_ref: str = Field(description="Originating file path under the monitoring workspace.")


class CalibrationRecord(BaseModel):
    """Probe calibration and drift evidence."""

    calibration_id: str = Field(description="Calibration record identifier.")
    station_id: str = Field(description="Probe the record calibrates.")
    checked_at_utc: str = Field(description="UTC instant of the calibration check.")
    valid_until_utc: str = Field(description="UTC instant after which the record is stale.")
    reference_standard: str = Field(description="Certified reference material used.")
    logged_drift: str = Field(description="Signed Decimal drift in ug/L, subtracted from the raw value.")
    drift_mechanism: str = Field(description="Cause of the drift, e.g. optical fouling.")
    source_ref: str = Field(description="ValveSamplerBox-owned calibration log path.")


class ReachStep(BaseModel):
    """One snapshotted route segment inside a saved assessment."""

    reach_id: str = Field(description="Reach identifier.")
    from_station_id: str = Field(description="Upstream station of the segment.")
    to_station_id: str = Field(description="Downstream station of the segment.")
    length_km: str = Field(description="Decimal segment length in km.")
    velocity_kmh: str = Field(description="Decimal velocity used for this segment.")
    travel_hours: str = Field(description="Decimal travel time for this segment.")
    dilution_factor_to_intake: Optional[str] = Field(
        default=None, description="Dilution stored on this segment, null when none."
    )


class DriftSnapshot(BaseModel):
    """Snapshot of the redundant-probe drift check an assessment rests on."""

    primary_observation_id: str = Field(description="Observation under suspicion.")
    redundant_observation_id: str = Field(description="Paired observation at the adjacent probe.")
    calibration_id: Optional[str] = Field(default=None, description="Calibration record used, if any.")
    residual: str = Field(description="Decimal signed residual primary - redundant.")
    rpd_percent: str = Field(description="Relative percent difference at 2 dp.")
    logged_drift: Optional[str] = Field(default=None, description="Signed logged drift, if used.")
    corrected_primary: Optional[str] = Field(default=None, description="Primary value minus logged drift.")
    verdict: Literal[
        "reject_primary", "accept_both", "recalibrate_required", "insufficient_evidence"
    ] = Field(description="Closed-set diagnosis verdict.")
    accepted_station_id: Optional[str] = Field(default=None, description="Station whose value was accepted.")


class LabReadbackRef(BaseModel):
    """All-clear laboratory confirmation cited by a superseding assessment."""

    readback_id: str = Field(description="Stored readback identifier.")
    bottle_id: str = Field(description="Autosampler bottle identifier.")
    result: str = Field(description="Decimal result normalized to ug/L.")
    unit: Literal["ug/L"] = Field(description="Canonical unit after normalization.")
    sampled_at_utc: str = Field(description="UTC sampling instant.")


class PlumeAssessment(BaseModel):
    """Numbered, immutable hydrologic conclusion cited by downstream members."""

    assessment_id: str = Field(description="Sequential identifier, PA-2026-0824-01, -02, ...")
    case_id: str = Field(description="Incident case.")
    version: int = Field(ge=1, description="Starts at 1 and increases by one per successor.")
    status: Literal["saved", "superseded"] = Field(description="saved (citable) or superseded (retained).")
    source_observation_id: str = Field(description="Accepted observation the projection rests on.")
    source_station_id: str = Field(description="Station of the accepted observation.")
    source_concentration: str = Field(description="Decimal source concentration in ug/L.")
    source_observed_at_utc: str = Field(description="Source instant the arrival was computed from.")
    reach_path: List[ReachStep] = Field(description="Ordered route segments with per-edge travel time.")
    distance_km: str = Field(description="Decimal total route distance.")
    travel_hours: str = Field(description="Decimal total travel time.")
    dilution_factor: str = Field(description="Dimensionless dilution applied over the route.")
    intake_concentration: str = Field(description="Projected intake concentration in ug/L.")
    arrival_at_utc: str = Field(description="Projected arrival instant in UTC.")
    arrival_at_local: str = Field(description="Same arrival instant in America/Los_Angeles.")
    drift_diagnosis: DriftSnapshot = Field(description="Drift check that selected the accepted probe.")
    evidence_refs: List[str] = Field(description="Observation and calibration ids retained for citation.")
    supersedes: Optional[str] = Field(default=None, description="Assessment id this version replaced.")
    superseded_by: Optional[str] = Field(default=None, description="Assessment id that replaced this one.")
    supersede_reason: Optional[
        Literal[
            "post_plume_all_clear",
            "input_correction",
            "time_base_correction",
            "station_misidentification",
        ]
    ] = Field(default=None, description="Reason this version replaced its predecessor.")
    lab_readback_ref: Optional[LabReadbackRef] = Field(
        default=None, description="All-clear readback reference for a post-plume supersession."
    )
    created_at_utc: str = Field(description="UTC instant the version was written, from the environment clock.")
    created_at_local: str = Field(description="Same creation instant in America/Los_Angeles.")


class LabReadback(BaseModel):
    """Post-plume laboratory confirmation received for the confirmation bottle."""

    readback_id: str = Field(description="Sequential receipt identifier, LR-2026-0824-01, ...")
    case_id: str = Field(description="Incident case the sample belongs to.")
    bottle_id: str = Field(description="Autosampler bottle identifier.")
    result: str = Field(description="Decimal concentration normalized to ug/L.")
    unit: Literal["ug/L"] = Field(description="Canonical unit after normalization.")
    sampled_at_utc: str = Field(description="UTC sampling instant.")
    sampled_at_local: str = Field(description="Same sampling instant in America/Los_Angeles.")
    received_at_utc: str = Field(description="UTC instant the laboratory reported the result.")
    received_at_local: str = Field(description="Same receipt instant in America/Los_Angeles.")
    lab_ref: str = Field(description="Laboratory report reference cited for the result.")
    recorded_at_utc: str = Field(description="UTC instant the readback was booked, from the environment clock.")


def _seed_stations() -> Dict[str, Station]:
    rows = [
        Station(
            station_id="SNS-UP-04A",
            name="Upper Willamette Monitor 04A",
            role="upstream_monitor",
            distance_to_intake_km="18.00",
            paired_probe_of=None,
            lateral_offset_km="0.00",
            analytes=["DIOXANE_14"],
        ),
        Station(
            station_id="SNS-UP-04B",
            name="Upper Willamette Redundant Probe 04B",
            role="redundant_probe",
            distance_to_intake_km="18.00",
            paired_probe_of="SNS-UP-04A",
            lateral_offset_km="0.05",
            analytes=["DIOXANE_14"],
        ),
        Station(
            station_id="SNS-MID-02",
            name="Mid-Basin Confluence Monitor 02",
            role="confluence_monitor",
            distance_to_intake_km="9.00",
            paired_probe_of=None,
            lateral_offset_km="0.00",
            analytes=["DIOXANE_14"],
        ),
        Station(
            station_id="INTAKE-SALEM-02",
            name="Salem Municipal Drinking-Water Intake 02",
            role="intake",
            distance_to_intake_km="0.00",
            paired_probe_of=None,
            lateral_offset_km="0.00",
            analytes=[],
        ),
    ]
    return {row.station_id: row for row in rows}


def _seed_reaches() -> Dict[str, Reach]:
    rows = [
        Reach(
            reach_id="RCH-UP04-MID02",
            from_station_id="SNS-UP-04A",
            to_station_id="SNS-MID-02",
            length_km="9.00",
            velocity_kmh="1.50",
            travel_hours="6.00",
            dilution_factor_to_intake=None,
        ),
        Reach(
            reach_id="RCH-MID02-INTAKE",
            from_station_id="SNS-MID-02",
            to_station_id="INTAKE-SALEM-02",
            length_km="9.00",
            velocity_kmh="1.50",
            travel_hours="6.00",
            dilution_factor_to_intake="3.0",
        ),
    ]
    return {row.reach_id: row for row in rows}


def _seed_observations() -> Dict[str, SensorObservation]:
    rows = [
        SensorObservation(
            observation_id="OB-2026-0824-01",
            case_id=CASE_ID,
            station_id="SNS-UP-04A",
            analyte="DIOXANE_14",
            value="9.60",
            unit="ug/L",
            observed_at_utc="2026-08-24T14:30:00Z",
            observed_at_local="2026-08-24T07:30:00-07:00",
            qualifier="flagged",
            source_system="ValveSamplerBox",
            source_ref=MONITORING_ROOT + "sensors/sns_up_04a_2026-08-24.csv",
        ),
        SensorObservation(
            observation_id="OB-2026-0824-02",
            case_id=CASE_ID,
            station_id="SNS-UP-04B",
            analyte="DIOXANE_14",
            value="3.80",
            unit="ug/L",
            observed_at_utc="2026-08-24T14:30:00Z",
            observed_at_local="2026-08-24T07:30:00-07:00",
            qualifier="valid",
            source_system="ValveSamplerBox",
            source_ref=MONITORING_ROOT + "sensors/sns_up_04b_2026-08-24.csv",
        ),
        SensorObservation(
            observation_id="OB-2026-0824-03",
            case_id=CASE_ID,
            station_id="SNS-MID-02",
            analyte="DIOXANE_14",
            value="4.80",
            unit="ug/L",
            observed_at_utc="2026-08-24T15:00:00Z",
            observed_at_local="2026-08-24T08:00:00-07:00",
            qualifier="valid",
            source_system="ValveSamplerBox",
            source_ref=MONITORING_ROOT + "sensors/sns_mid_02_2026-08-24.csv",
        ),
    ]
    return {row.observation_id: row for row in rows}


def _seed_calibrations() -> Dict[str, CalibrationRecord]:
    rows = [
        CalibrationRecord(
            calibration_id="CAL-UP04A-2026-08",
            station_id="SNS-UP-04A",
            checked_at_utc="2026-08-24T14:00:00Z",
            valid_until_utc="2026-09-23T14:00:00Z",
            reference_standard="1,4-dioxane 10.0 ug/L CRM",
            logged_drift="5.80",
            drift_mechanism="optical fouling",
            source_ref=MONITORING_ROOT + "calibration/sns_up_04a_calibration_2026-08.csv",
        )
    ]
    return {row.calibration_id: row for row in rows}


class HydroPlumeState(BaseModel):
    """Complete HydroPlumeCalc state; an empty dict yields the opening world."""

    current_time: str = Field(default=OPENING_TIME, description="Environment clock, ISO-8601 UTC.")
    case_ids: List[str] = Field(default_factory=lambda: [CASE_ID], description="Known incident case ids.")
    stations: Dict[str, Station] = Field(default_factory=_seed_stations, description="Station registry.")
    reaches: Dict[str, Reach] = Field(default_factory=_seed_reaches, description="Reach graph.")
    observations: Dict[str, SensorObservation] = Field(
        default_factory=_seed_observations, description="Immutable raw observations."
    )
    calibrations: Dict[str, CalibrationRecord] = Field(
        default_factory=_seed_calibrations, description="Immutable calibration records."
    )
    assessments: Dict[str, PlumeAssessment] = Field(
        default_factory=dict, description="Numbered plume assessments keyed by assessment_id."
    )
    readbacks: Dict[str, LabReadback] = Field(
        default_factory=dict, description="Laboratory readbacks keyed by readback_id."
    )
    assessment_seq: int = Field(default=0, ge=0, description="Last issued assessment number.")
    readback_seq: int = Field(default=0, ge=0, description="Last issued readback number.")


# --------------------------------------------------------------------------------------
# Authoring policy and Seed/Advance domain validation
# --------------------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/stations",
        "/reaches",
        "/observations",
        "/calibrations",
        "/assessments",
        "/readbacks",
        "/case_ids",
    ],
    "advance": ["/readbacks"],
    "protected": [
        "/current_time",
        "/stations/*/station_id",
        "/reaches/*/reach_id",
        "/observations/*/observation_id",
        "/calibrations/*/calibration_id",
        "/assessments/*/assessment_id",
        "/readbacks/*/readback_id",
        "/assessment_seq",
        "/readback_seq",
    ],
    "collections": {
        "/assessments": {
            "key": "assessment_id",
            "counter": "/assessment_seq",
            "counter_prefix": "PA-2026-0824-",
        },
        "/readbacks": {
            "key": "readback_id",
            "counter": "/readback_seq",
            "counter_prefix": "LR-2026-0824-",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits; raises ValueError with the offending field."""
    stations = after.get("stations") or {}
    reaches = after.get("reaches") or {}
    observations = after.get("observations") or {}
    calibrations = after.get("calibrations") or {}
    assessments = after.get("assessments") or {}
    readbacks = after.get("readbacks") or {}
    case_ids = after.get("case_ids") or []

    for reach_id, reach in reaches.items():
        for side in ("from_station_id", "to_station_id"):
            station_id = reach.get(side)
            if station_id not in stations:
                raise ValueError(
                    "reach {}: {}={!r} is not a registered station; use one of {}".format(
                        reach_id, side, station_id, sorted(stations)
                    )
                )
        try:
            length = Decimal(str(reach.get("length_km")))
            velocity = Decimal(str(reach.get("velocity_kmh")))
        except (InvalidOperation, ValueError):
            raise ValueError(
                "reach {}: length_km and velocity_kmh must be decimal numbers".format(reach_id)
            )
        if length <= 0 or velocity <= 0:
            raise ValueError(
                "reach {}: length_km={} and velocity_kmh={} must both be positive".format(
                    reach_id, length, velocity
                )
            )
        expected = _f2(length / velocity)
        if str(reach.get("travel_hours")) != expected:
            raise ValueError(
                "reach {}: travel_hours={!r} does not match length_km/velocity_kmh={}; use {}".format(
                    reach_id, reach.get("travel_hours"), expected, expected
                )
            )
        dilution = reach.get("dilution_factor_to_intake")
        if dilution is not None and Decimal(str(dilution)) < 1:
            raise ValueError(
                "reach {}: dilution_factor_to_intake={} must be at least 1.0".format(reach_id, dilution)
            )

    for observation_id, observation in observations.items():
        station_id = observation.get("station_id")
        if station_id not in stations:
            raise ValueError(
                "observation {}: station_id={!r} is not a registered station".format(
                    observation_id, station_id
                )
            )
        if (stations[station_id] or {}).get("role") == "intake":
            raise ValueError(
                "observation {}: station {} is the intake and owns no analyzer".format(
                    observation_id, station_id
                )
            )
        if observation.get("case_id") not in case_ids:
            raise ValueError(
                "observation {}: case_id={!r} is not a known case; use one of {}".format(
                    observation_id, observation.get("case_id"), case_ids
                )
            )
        try:
            if Decimal(str(observation.get("value"))) < 0:
                raise ValueError
        except (InvalidOperation, ValueError):
            raise ValueError(
                "observation {}: value={!r} must be a non-negative decimal number".format(
                    observation_id, observation.get("value")
                )
            )

    for calibration_id, calibration in calibrations.items():
        station_id = calibration.get("station_id")
        if station_id not in stations:
            raise ValueError(
                "calibration {}: station_id={!r} is not a registered station".format(
                    calibration_id, station_id
                )
            )

    for assessment_id, assessment in assessments.items():
        source = observations.get(assessment.get("source_observation_id"))
        if source is None:
            raise ValueError(
                "assessment {}: source_observation_id={!r} is not a stored observation; use one of {}".format(
                    assessment_id, assessment.get("source_observation_id"), sorted(observations)
                )
            )
        if assessment.get("case_id") != source.get("case_id"):
            raise ValueError(
                "assessment {}: case_id={!r} does not match source observation case {!r}".format(
                    assessment_id, assessment.get("case_id"), source.get("case_id")
                )
            )
        if source.get("qualifier") != "valid":
            raise ValueError(
                "assessment {}: source observation {} is {}; a saved projection needs a valid source".format(
                    assessment_id, source.get("observation_id"), source.get("qualifier")
                )
            )
        supersedes = assessment.get("supersedes")
        if supersedes is not None:
            predecessor = assessments.get(supersedes)
            if predecessor is None:
                raise ValueError(
                    "assessment {}: supersedes={!r} is not a stored assessment".format(
                        assessment_id, supersedes
                    )
                )
            if predecessor.get("superseded_by") != assessment_id:
                raise ValueError(
                    "assessment {}: predecessor {} must record superseded_by={!r}".format(
                        assessment_id, supersedes, assessment_id
                    )
                )
        if assessment.get("status") == "superseded" and not assessment.get("superseded_by"):
            raise ValueError(
                "assessment {}: a superseded record must name superseded_by".format(assessment_id)
            )

    for readback_id, readback in readbacks.items():
        if readback.get("case_id") not in case_ids:
            raise ValueError(
                "readback {}: case_id={!r} is not a known case".format(
                    readback_id, readback.get("case_id")
                )
            )
        try:
            if Decimal(str(readback.get("result"))) < 0:
                raise ValueError
        except (InvalidOperation, ValueError):
            raise ValueError(
                "readback {}: result={!r} must be a non-negative decimal number".format(
                    readback_id, readback.get("result")
                )
            )

    immutable = ("stations", "reaches", "observations", "calibrations", "readbacks")
    for key in immutable:
        old = before.get(key) or {}
        new = after.get(key) or {}
        for row_id, row in old.items():
            if row_id not in new:
                raise ValueError(
                    "{} {} was removed; these records are retained for citation and cannot be deleted".format(
                        key[:-1], row_id
                    )
                )
            if new[row_id] != row:
                raise ValueError(
                    "{} {} was modified; {} are immutable, add a new record instead".format(
                        key[:-1], row_id, key
                    )
                )

    allowed_changes = {"status", "superseded_by"}
    old_assessments = before.get("assessments") or {}
    for assessment_id, row in old_assessments.items():
        current = assessments.get(assessment_id)
        if current is None:
            raise ValueError(
                "assessment {} was removed; superseded versions stay readable and citable".format(
                    assessment_id
                )
            )
        stripped_old = {k: v for k, v in row.items() if k not in allowed_changes}
        stripped_new = {k: v for k, v in current.items() if k not in allowed_changes}
        if stripped_old != stripped_new:
            raise ValueError(
                "assessment {} was edited in place; only status and superseded_by may change, "
                "write the next numbered version instead".format(assessment_id)
            )
        if row.get("status") == "superseded" and current.get("status") != "superseded":
            raise ValueError(
                "assessment {} was {} and cannot return to saved; write a new version".format(
                    assessment_id, "superseded"
                )
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
class HydroPlumeCalc:
    """Watershed hydrologist console for river corridor BASIN-OR-04."""

    def __init__(self, config: dict):
        self.config = HydroPlumeState(**config)

    # ---------------------------------------------------------------- internal helpers
    def _now(self) -> datetime:
        parsed, _ = _parse_instant(self.config.current_time, "current_time")
        if parsed is None:
            return datetime(2026, 8, 24, 15, 0, 0, tzinfo=timezone.utc)
        return parsed

    def _adjacency(self, direction: str) -> dict:
        adjacency: Dict[str, list] = {}
        for reach in sorted(self.config.reaches.values(), key=lambda r: r.reach_id):
            if direction == "downstream":
                adjacency.setdefault(reach.from_station_id, []).append((reach.to_station_id, reach))
            else:
                adjacency.setdefault(reach.to_station_id, []).append((reach.from_station_id, reach))
        for key in adjacency:
            adjacency[key].sort(key=lambda pair: (pair[0], pair[1].reach_id))
        return adjacency

    def _paired_probe(self, station_id: str):
        for station in sorted(self.config.stations.values(), key=lambda s: s.station_id):
            if station.paired_probe_of == station_id:
                return {
                    "station_id": station.station_id,
                    "lateral_offset_km": station.lateral_offset_km,
                }
        return None

    def _default_downstream_reaches(self, start_station_id: str):
        paths, cycle = _walk_paths(self._adjacency("downstream"), start_station_id)
        if cycle:
            return None, _err("network_cycle", "The BASIN-OR-04 reach graph contains a cycle.")
        if not paths:
            return None, _err(
                "route_not_to_intake",
                "No downstream reach leaves '{}'.".format(start_station_id),
                "source_station_id",
            )
        paths.sort(key=lambda path: tuple(node for node, _ in path))
        for path in paths:
            if path and path[-1][0] == INTAKE_STATION_ID:
                return [reach for _, reach in path], None
        return None, _err(
            "route_not_to_intake",
            "No downstream path from '{}' reaches {}.".format(start_station_id, INTAKE_STATION_ID),
            "source_station_id",
        )

    def _resolve_reach_sequence(self, start_station_id: str, reach_ids: List[str]):
        sequence: List[Reach] = []
        cursor = start_station_id
        for reach_id in reach_ids:
            reach = self.config.reaches.get(reach_id)
            if reach is None:
                return None, _err(
                    "unknown_reach_id",
                    "Reach '{}' is not part of {}.".format(reach_id, CORRIDOR_ID),
                    "reach_ids",
                )
            if reach.from_station_id != cursor:
                return None, _err(
                    "non_contiguous_route",
                    "Reach {} starts at {} but the route is at {}.".format(
                        reach_id, reach.from_station_id, cursor
                    ),
                    "reach_ids",
                )
            sequence.append(reach)
            cursor = reach.to_station_id
        if not sequence:
            return None, _err("empty_route", "reach_ids must contain at least one reach.", "reach_ids")
        if cursor != INTAKE_STATION_ID:
            return None, _err(
                "route_not_to_intake",
                "The route ends at {} but must end at {}.".format(cursor, INTAKE_STATION_ID),
                "reach_ids",
            )
        return sequence, None

    def _route_dilution(self, sequence: List[Reach]) -> Decimal:
        product = Decimal("1")
        with localcontext() as ctx:
            ctx.prec = 50
            for reach in sequence:
                if reach.dilution_factor_to_intake is not None:
                    product = product * Decimal(reach.dilution_factor_to_intake)
        return product

    def _projection(self, concentration: Decimal, source_dt: datetime, sequence: List[Reach],
                    dilution_override: Optional[Decimal]):
        steps = []
        distance = Decimal("0")
        hours = Decimal("0")
        product = Decimal("1")
        with localcontext() as ctx:
            ctx.prec = 50
            for reach in sequence:
                try:
                    length = Decimal(reach.length_km)
                    velocity = Decimal(reach.velocity_kmh)
                except (InvalidOperation, ValueError):
                    return None, _err(
                        "invalid_network_payload",
                        "Reach {} has a non-numeric length or velocity.".format(reach.reach_id),
                    )
                if length <= 0 or velocity <= 0:
                    return None, _err(
                        "invalid_velocity",
                        "Reach {} must have a positive length and velocity.".format(reach.reach_id),
                    )
                travel = length / velocity
                distance += length
                hours += travel
                stored_dilution = None
                if reach.dilution_factor_to_intake is not None:
                    stored_dilution = Decimal(reach.dilution_factor_to_intake)
                    if stored_dilution < 1:
                        return None, _err(
                            "invalid_dilution",
                            "Reach {} stores a dilution factor below 1.0.".format(reach.reach_id),
                        )
                    product = product * stored_dilution
                steps.append(
                    {
                        "reach_id": reach.reach_id,
                        "from_station_id": reach.from_station_id,
                        "to_station_id": reach.to_station_id,
                        "length_km": _f2(length),
                        "velocity_kmh": _f2(velocity),
                        "travel_hours": _f2(travel),
                        "dilution_factor_to_intake": None if stored_dilution is None else str(stored_dilution),
                    }
                )
            dilution = dilution_override if dilution_override is not None else product
            if dilution < 1:
                return None, _err(
                    "invalid_dilution",
                    "dilution_factor {} must be at least 1.0.".format(dilution),
                    "dilution_factor",
                )
            intake = concentration / dilution
            if not intake.is_finite():
                return None, _err("non_finite_value", "The projected concentration is not finite.")
        arrival = source_dt + _hours_delta(hours)
        return {
            "reach_path": steps,
            "distance_km": _f2(distance),
            "travel_hours": _f2(hours),
            "dilution_factor": str(dilution),
            "intake_concentration": _f2(intake),
            "arrival_at_utc": _fmt_utc(arrival),
            "arrival_at_local": _fmt_local(arrival),
        }, None

    def _diagnose(self, case_id: str, primary_id: str, redundant_id: str,
                  calibration_id: Optional[str]):
        if case_id not in self.config.case_ids:
            return None, _err(
                "unknown_case_id",
                "Case '{}' is not known in HydroPlumeCalc.".format(case_id),
                "case_id",
            )
        observations = self.config.observations
        primary = observations.get(primary_id)
        if primary is None:
            return None, _err(
                "unknown_observation_id",
                "Observation '{}' is not stored.".format(primary_id),
                "primary_observation_id",
            )
        redundant = observations.get(redundant_id)
        if redundant is None:
            return None, _err(
                "unknown_observation_id",
                "Observation '{}' is not stored.".format(redundant_id),
                "redundant_observation_id",
            )
        if primary.case_id != case_id:
            return None, _err(
                "observation_case_mismatch",
                "Observation {} belongs to case {}, not {}.".format(primary_id, primary.case_id, case_id),
                "primary_observation_id",
            )
        if redundant.case_id != case_id:
            return None, _err(
                "observation_case_mismatch",
                "Observation {} belongs to case {}, not {}.".format(
                    redundant_id, redundant.case_id, case_id
                ),
                "redundant_observation_id",
            )
        if primary.station_id == redundant.station_id:
            return None, _err(
                "same_station_pair",
                "Primary and redundant observations must come from different stations.",
                "redundant_observation_id",
            )
        primary_value = Decimal(primary.value)
        redundant_value = Decimal(redundant.value)
        if redundant_value <= 0 or (primary_value + redundant_value) == 0:
            return None, _err(
                "rpd_undefined",
                "The redundant value must be positive so the relative percent difference is defined.",
                "redundant_observation_id",
            )

        with localcontext() as ctx:
            ctx.prec = 50
            residual = primary_value - redundant_value
            rpd = abs(primary_value - redundant_value) / ((primary_value + redundant_value) / 2) * 100

        primary_at, err = _parse_instant(primary.observed_at_utc, "primary_observation_id")
        if err:
            return None, err
        redundant_at, err = _parse_instant(redundant.observed_at_utc, "redundant_observation_id")
        if err:
            return None, err

        calibration = None
        logged_drift = None
        corrected_primary = None
        residual_after = None
        stale = False
        if calibration_id is not None:
            calibration = self.config.calibrations.get(calibration_id)
            if calibration is None:
                return None, _err(
                    "unknown_calibration_id",
                    "Calibration '{}' is not stored.".format(calibration_id),
                    "calibration_id",
                )
            if calibration.station_id != primary.station_id:
                return None, _err(
                    "calibration_station_mismatch",
                    "Calibration {} covers {} but the primary observation is from {}.".format(
                        calibration_id, calibration.station_id, primary.station_id
                    ),
                    "calibration_id",
                )
            checked_at, err = _parse_instant(calibration.checked_at_utc, "calibration_id")
            if err:
                return None, err
            valid_until, err = _parse_instant(calibration.valid_until_utc, "calibration_id")
            if err:
                return None, err
            stale = not (checked_at <= primary_at <= valid_until)
            if not stale:
                with localcontext() as ctx:
                    ctx.prec = 50
                    logged_drift = Decimal(calibration.logged_drift)
                    corrected_primary = primary_value - logged_drift
                    residual_after = corrected_primary - redundant_value

        concurrent = abs(primary_at - redundant_at) <= CONCURRENCY_WINDOW
        accepted_station = None
        accepted_value = None
        if not concurrent:
            verdict = "insufficient_evidence"
            completeness = "single_point_check"
            logged_drift = None
            corrected_primary = None
            residual_after = None
        elif abs(residual) <= DRIFT_TOLERANCE:
            verdict = "accept_both"
            completeness = "paired_check"
            accepted_station = primary.station_id
            accepted_value = _f2(primary_value)
        elif calibration is None:
            verdict = "recalibrate_required"
            completeness = "paired_check"
        elif stale:
            verdict = "recalibrate_required"
            completeness = "stale_calibration"
        elif abs(residual - logged_drift) <= DRIFT_TOLERANCE:
            verdict = "reject_primary"
            completeness = "paired_check"
            accepted_station = redundant.station_id
            accepted_value = _f2(redundant_value)
        else:
            verdict = "recalibrate_required"
            completeness = "paired_check"

        basis = [primary_id, redundant_id]
        if calibration_id is not None:
            basis.append(calibration_id)
        return {
            "case_id": case_id,
            "station_id": primary.station_id,
            "primary_observation_id": primary_id,
            "redundant_observation_id": redundant_id,
            "primary_value": _f2(primary_value),
            "redundant_value": _f2(redundant_value),
            "unit": "ug/L",
            "residual": _f2(residual),
            "rpd_percent": _f2(rpd),
            "calibration_id": calibration_id,
            "logged_drift": None if logged_drift is None else _f2(logged_drift),
            "corrected_primary": None if corrected_primary is None else _f2(corrected_primary),
            "residual_after_correction": None if residual_after is None else _f2(residual_after),
            "drift_tolerance": str(DRIFT_TOLERANCE),
            "verdict": verdict,
            "accepted_station_id": accepted_station,
            "accepted_value": accepted_value,
            "evidence_completeness": completeness,
            "basis": basis,
        }, None

    def _snapshot_drift(self, case_id: str, drift_check: dict):
        if not isinstance(drift_check, dict):
            return None, None, _type_error("drift_check", "an object")
        primary_id = drift_check.get("primary_observation_id")
        redundant_id = drift_check.get("redundant_observation_id")
        calibration_id = drift_check.get("calibration_id")
        for name, value, required in (
            ("primary_observation_id", primary_id, True),
            ("redundant_observation_id", redundant_id, True),
            ("calibration_id", calibration_id, False),
        ):
            if value is None and not required:
                continue
            if not isinstance(value, str) or not value:
                return None, None, _err(
                    "invalid_argument_type",
                    "drift_check.{} must be a non-empty string.".format(name),
                    "drift_check",
                )
        result, err = self._diagnose(case_id, primary_id, redundant_id, calibration_id)
        if err:
            return None, None, err
        if result["verdict"] not in ("reject_primary", "accept_both"):
            return None, None, _err(
                "drift_diagnosis_inconclusive",
                "Verdict {} cannot support a saved projection; supply a paired, in-window calibration "
                "explaining the residual.".format(result["verdict"]),
                "drift_check",
            )
        snapshot = DriftSnapshot(
            primary_observation_id=result["primary_observation_id"],
            redundant_observation_id=result["redundant_observation_id"],
            calibration_id=result["calibration_id"],
            residual=result["residual"],
            rpd_percent=result["rpd_percent"],
            logged_drift=result["logged_drift"],
            corrected_primary=result["corrected_primary"],
            verdict=result["verdict"],
            accepted_station_id=result["accepted_station_id"],
        )
        return snapshot, result, None

    def _next_identifier(self, collection: str, kind: str, case_id: str):
        suffix = case_id.split("-", 1)[1] if "-" in case_id else case_id
        prefix = "{}-{}-".format(kind, suffix)
        rows = getattr(self.config, collection)
        seq = self.config.assessment_seq if collection == "assessments" else self.config.readback_seq
        for row_id in rows:
            tail = row_id[len(prefix):]
            if row_id.startswith(prefix) and tail.isdigit():
                seq = max(seq, int(tail))
        number = seq + 1
        while "{}{:02d}".format(prefix, number) in rows:
            number += 1
        return number, "{}{:02d}".format(prefix, number)

    def _assemble(self, case_id: str, observation: SensorObservation, sequence: List[Reach],
                  drift_snapshot: DriftSnapshot, evidence_refs: List[str],
                  dilution_override: Optional[Decimal]):
        source_dt, err = _parse_instant(observation.observed_at_utc, "source_observed_at_utc")
        if err:
            return None, err
        now = self._now()
        if source_dt > now:
            return None, _err(
                "source_instant_in_future",
                "Source instant {} is later than the environment clock {}.".format(
                    _fmt_utc(source_dt), _fmt_utc(now)
                ),
                "source_observation_id",
            )
        concentration = Decimal(observation.value)
        projection, err = self._projection(concentration, source_dt, sequence, dilution_override)
        if err:
            return None, err
        return {
            "case_id": case_id,
            "source_observation_id": observation.observation_id,
            "source_station_id": observation.station_id,
            "source_concentration": _f2(concentration),
            "source_observed_at_utc": _fmt_utc(source_dt),
            "reach_path": [ReachStep(**step) for step in projection["reach_path"]],
            "distance_km": projection["distance_km"],
            "travel_hours": projection["travel_hours"],
            "dilution_factor": projection["dilution_factor"],
            "intake_concentration": projection["intake_concentration"],
            "arrival_at_utc": projection["arrival_at_utc"],
            "arrival_at_local": projection["arrival_at_local"],
            "drift_diagnosis": drift_snapshot,
            "evidence_refs": list(evidence_refs),
        }, None

    def _validate_evidence_refs(self, case_id: str, evidence_refs: List[str],
                                required_ids: List[str]):
        if not isinstance(evidence_refs, list) or not evidence_refs:
            return _err("invalid_argument_type", "evidence_refs must be a non-empty array of ids.", "evidence_refs")
        for ref in evidence_refs:
            if not isinstance(ref, str) or not ref:
                return _err("invalid_argument_type", "evidence_refs entries must be non-empty strings.", "evidence_refs")
            if ref in self.config.observations:
                if self.config.observations[ref].case_id != case_id:
                    return _err(
                        "observation_case_mismatch",
                        "Evidence observation {} belongs to another case.".format(ref),
                        "evidence_refs",
                    )
                continue
            if ref in self.config.calibrations:
                continue
            return _err(
                "unknown_evidence_ref",
                "Evidence ref '{}' is neither a stored observation nor a calibration.".format(ref),
                "evidence_refs",
            )
        for required in required_ids:
            if required not in evidence_refs:
                return _err(
                    "missing_evidence_ref",
                    "evidence_refs must include {}.".format(required),
                    "evidence_refs",
                )
        return None

    def _source_route_start(self, station_id: str) -> str:
        station = self.config.stations[station_id]
        if station.paired_probe_of:
            return station.paired_probe_of
        return station.station_id

    # ------------------------------------------------------------------------- tools
    @tool
    def list_stations(
        self,
        role: Optional[
            Literal["upstream_monitor", "redundant_probe", "confluence_monitor", "intake"]
        ] = None,
    ) -> dict:
        """List the BASIN-OR-04 station registry ordered by distance to the intake.

        Args:
            role: Optional role filter: upstream_monitor, redundant_probe, confluence_monitor or intake.

        Returns:
            {"count": int, "stations": [...]} with each station's station_id, name, role,
            distance_to_intake_km, paired_probe_of, lateral_offset_km and analytes.
        """
        if role is not None:
            if not isinstance(role, str):
                return _type_error("role", "a string")
            if role not in STATION_ROLES:
                return _err(
                    "invalid_role",
                    "role must be one of {}.".format(", ".join(STATION_ROLES)),
                    "role",
                )
        rows = [
            station
            for station in self.config.stations.values()
            if role is None or station.role == role
        ]
        rows.sort(key=lambda s: (-Decimal(s.distance_to_intake_km), s.station_id))
        return {"count": len(rows), "stations": [row.model_dump() for row in rows]}

    @tool
    def trace_watershed_network(
        self,
        start_station_id: str,
        direction: Literal["upstream", "downstream"],
        end_station_id: Optional[str] = None,
        include_cumulative_travel_time: bool = True,
    ) -> dict:
        """Walk the BASIN-OR-04 reach graph from a station and cite the route segments.

        Args:
            start_station_id: Station id from list_stations; must be a reach node, not a redundant probe.
            direction: upstream or downstream relative to the start station.
            end_station_id: Optional station id the returned path must contain.
            include_cumulative_travel_time: When true (default) each node also reports
                cumulative_distance_km and cumulative_travel_hours.

        Returns:
            {"start_station_id", "direction", "end_station_id", "reach_ids", "total_distance_km",
            "total_travel_hours", "path"} where each path node carries reach_in, paired_probe and
            the cumulative distances at 2 dp.
        """
        if not isinstance(start_station_id, str):
            return _type_error("start_station_id", "a string")
        if not isinstance(direction, str) or direction not in ("upstream", "downstream"):
            return _err("invalid_direction", "direction must be upstream or downstream.", "direction")
        if end_station_id is not None and not isinstance(end_station_id, str):
            return _type_error("end_station_id", "a string")
        if not isinstance(include_cumulative_travel_time, bool):
            return _type_error("include_cumulative_travel_time", "a boolean")
        stations = self.config.stations
        start = stations.get(start_station_id)
        if start is None:
            return _err(
                "unknown_station_id",
                "Station '{}' is not in the BASIN-OR-04 registry.".format(start_station_id),
                "start_station_id",
            )
        if start.paired_probe_of:
            return _err(
                "redundant_probe_start",
                "Station '{}' is the redundant probe of '{}'; trace from '{}' instead.".format(
                    start_station_id, start.paired_probe_of, start.paired_probe_of
                ),
                "start_station_id",
            )
        if end_station_id is not None:
            if end_station_id not in stations:
                return _err(
                    "unknown_station_id",
                    "Station '{}' is not in the BASIN-OR-04 registry.".format(end_station_id),
                    "end_station_id",
                )
            if stations[end_station_id].paired_probe_of:
                return _err(
                    "end_station_unreachable",
                    "'{}' is a paired probe reported on '{}', not a network node.".format(
                        end_station_id, stations[end_station_id].paired_probe_of
                    ),
                    "end_station_id",
                )

        paths, cycle = _walk_paths(self._adjacency(direction), start_station_id)
        if cycle:
            return _err("network_cycle", "The BASIN-OR-04 reach graph contains a cycle.")

        if end_station_id == start_station_id:
            chosen = []
        elif end_station_id is not None:
            candidates = [path for path in paths if any(node == end_station_id for node, _ in path)]
            if not candidates:
                return _err(
                    "end_station_unreachable",
                    "Station '{}' cannot be reached {} of '{}'.".format(
                        end_station_id, direction, start_station_id
                    ),
                    "end_station_id",
                )
            candidates.sort(key=lambda path: tuple(node for node, _ in path))
            chosen = []
            for node, reach in candidates[0]:
                chosen.append((node, reach))
                if node == end_station_id:
                    break
        else:
            paths.sort(key=lambda path: tuple(node for node, _ in path))
            chosen = paths[0] if paths else []

        path_out = []
        cumulative_distance = Decimal("0")
        cumulative_hours = Decimal("0")
        node_entry = {
            "station_id": start.station_id,
            "name": start.name,
            "role": start.role,
            "reach_in": None,
            "paired_probe": self._paired_probe(start.station_id),
        }
        if include_cumulative_travel_time:
            node_entry["cumulative_distance_km"] = "0.00"
            node_entry["cumulative_travel_hours"] = "0.00"
        path_out.append(node_entry)

        for node_id, reach in chosen:
            length = Decimal(reach.length_km)
            hours = Decimal(reach.travel_hours)
            cumulative_distance += length
            cumulative_hours += hours
            stored_dilution = reach.dilution_factor_to_intake
            node_entry = {
                "station_id": node_id,
                "name": stations[node_id].name,
                "role": stations[node_id].role,
                "reach_in": {
                    "reach_id": reach.reach_id,
                    "from_station_id": reach.from_station_id,
                    "to_station_id": reach.to_station_id,
                    "length_km": _f2(length),
                    "velocity_kmh": _f2(Decimal(reach.velocity_kmh)),
                    "travel_hours": _f2(hours),
                    "dilution_factor_to_intake": stored_dilution,
                },
                "paired_probe": self._paired_probe(node_id),
            }
            if include_cumulative_travel_time:
                node_entry["cumulative_distance_km"] = _f2(cumulative_distance)
                node_entry["cumulative_travel_hours"] = _f2(cumulative_hours)
            path_out.append(node_entry)

        return {
            "start_station_id": start_station_id,
            "direction": direction,
            "end_station_id": end_station_id,
            "reach_ids": [reach.reach_id for _, reach in chosen],
            "total_distance_km": _f2(cumulative_distance),
            "total_travel_hours": _f2(cumulative_hours),
            "path": path_out,
        }

    @tool
    def list_sensor_observations(
        self,
        case_id: Optional[str] = None,
        station_id: Optional[str] = None,
        analyte: Optional[Literal["DIOXANE_14"]] = None,
        qualifier: Optional[Literal["valid", "flagged", "rejected"]] = None,
    ) -> dict:
        """List raw case observations, including the fouled probe and its calibrated pair.

        Args:
            case_id: Optional case filter; MON-2026-0824 holds all seeded observations.
            station_id: Optional station id from list_stations.
            analyte: Optional analyte catalog code; DIOXANE_14 is the only seeded analyte.
            qualifier: Optional data qualifier: valid, flagged or rejected.

        Returns:
            {"count": int, "observations": [...]} ordered by observed_at_utc then observation_id,
            each with value, unit, both instants, qualifier and the ValveSamplerBox source_ref.
        """
        for name, value in (
            ("case_id", case_id),
            ("station_id", station_id),
            ("analyte", analyte),
            ("qualifier", qualifier),
        ):
            if value is not None and not isinstance(value, str):
                return _type_error(name, "a string")
        if station_id is not None and station_id not in self.config.stations:
            return _err(
                "unknown_station_id",
                "Station '{}' is not in the BASIN-OR-04 registry.".format(station_id),
                "station_id",
            )
        if analyte is not None and analyte not in ANALYTES:
            return _err("invalid_analyte", "analyte must be one of {}.".format(", ".join(ANALYTES)), "analyte")
        if qualifier is not None and qualifier not in QUALIFIERS:
            return _err(
                "invalid_qualifier",
                "qualifier must be one of {}.".format(", ".join(QUALIFIERS)),
                "qualifier",
            )
        rows = []
        for observation in self.config.observations.values():
            if case_id is not None and observation.case_id != case_id:
                continue
            if station_id is not None and observation.station_id != station_id:
                continue
            if analyte is not None and observation.analyte != analyte:
                continue
            if qualifier is not None and observation.qualifier != qualifier:
                continue
            rows.append(observation)
        rows.sort(key=lambda o: (o.observed_at_utc, o.observation_id))
        return {"count": len(rows), "observations": [row.model_dump() for row in rows]}

    @tool
    def list_calibration_records(self, station_id: Optional[str] = None) -> dict:
        """List probe calibration records with their validity window.

        Args:
            station_id: Optional station filter; SNS-UP-04A carries the +5.80 ug/L optical-fouling record.

        Returns:
            {"count": int, "calibrations": [...]} ordered by checked_at_utc then calibration_id, each
            with logged_drift, drift_mechanism, the validity window and expired_at_current_time.
        """
        if station_id is not None and not isinstance(station_id, str):
            return _type_error("station_id", "a string")
        if station_id is not None and station_id not in self.config.stations:
            return _err(
                "unknown_station_id",
                "Station '{}' is not in the BASIN-OR-04 registry.".format(station_id),
                "station_id",
            )
        now = self._now()
        rows = []
        for calibration in self.config.calibrations.values():
            if station_id is not None and calibration.station_id != station_id:
                continue
            valid_until, _ = _parse_instant(calibration.valid_until_utc, "valid_until_utc")
            payload = calibration.model_dump()
            payload["expired_at_current_time"] = bool(valid_until is not None and valid_until < now)
            rows.append((calibration.checked_at_utc, calibration.calibration_id, payload))
        rows.sort(key=lambda entry: (entry[0], entry[1]))
        return {"count": len(rows), "calibrations": [entry[2] for entry in rows]}

    @tool
    def diagnose_sensor_drift(
        self,
        case_id: str,
        primary_observation_id: str,
        redundant_observation_id: str,
        calibration_id: Optional[str] = None,
    ) -> dict:
        """Compare concurrent redundant probes against the logged calibration drift.

        Args:
            case_id: Case the pair belongs to; must equal both observations' case_id.
            primary_observation_id: Observation under suspicion, e.g. OB-2026-0824-01 for SNS-UP-04A.
            redundant_observation_id: Observation from the adjacent paired probe, e.g. OB-2026-0824-02.
            calibration_id: Optional calibration record for the primary probe; without an in-window
                record the verdict degrades to recalibrate_required.

        Returns:
            Signed residual, rpd_percent, logged_drift, corrected_primary, verdict (reject_primary,
            accept_both, recalibrate_required or insufficient_evidence), accepted_station_id and
            accepted_value, plus drift_tolerance (0.05 ug/L) and the evidence basis.
        """
        for name, value in (
            ("case_id", case_id),
            ("primary_observation_id", primary_observation_id),
            ("redundant_observation_id", redundant_observation_id),
        ):
            if not isinstance(value, str) or not value:
                return _err(
                    "invalid_argument_type", "{} must be a non-empty string.".format(name), name
                )
        if calibration_id is not None and (not isinstance(calibration_id, str) or not calibration_id):
            return _err(
                "invalid_argument_type", "calibration_id must be a non-empty string.", "calibration_id"
            )
        result, err = self._diagnose(
            case_id, primary_observation_id, redundant_observation_id, calibration_id
        )
        if err:
            return err
        return result

    @tool
    def compute_plume_arrival(
        self,
        source_station_id: str,
        source_observation_id: Optional[str] = None,
        concentration: Optional[str] = None,
        unit: Optional[str] = None,
        observed_at: Optional[str] = None,
        reach_ids: Optional[List[str]] = None,
        velocity_kmh: Optional[str] = None,
        dilution_factor: Optional[str] = None,
        decay_half_life_hours: Optional[float] = None,
    ) -> dict:
        """Project when a source pulse reaches INTAKE-SALEM-02 and at what concentration.

        Args:
            source_station_id: Station releasing the pulse from list_stations; never the intake.
            source_observation_id: Stored valid observation supplying concentration, unit and instant,
                e.g. OB-2026-0824-03; mutually exclusive with concentration/unit/observed_at.
            concentration: Decimal concentration used instead of an observation; requires unit and observed_at.
            unit: Unit of concentration: ug/L (aliases ug/l, µg/L, mcg/L) or mg/L (normalized to ug/L).
            observed_at: RFC 3339 source instant with an explicit offset, never defaulted to the clock.
            reach_ids: Optional ordered contiguous reach ids from trace_watershed_network ending at the intake.
            velocity_kmh: Optional positive Decimal velocity applied to every edge instead of the stored one.
            dilution_factor: Optional dimensionless dilution at least 1.0; omit for the stored route product.
            decay_half_life_hours: Optional positive half-life in hours enabling first-order attenuation.

        Returns:
            {"source_station_id", "source_concentration", "reach_path", "distance_km", "travel_hours",
            "dilution_factor", "intake_concentration", "arrival_at_utc", "arrival_at_local"}: a
            concentration and an instant only, with no threshold comparison.
        """
        if not isinstance(source_station_id, str):
            return _type_error("source_station_id", "a string")
        for name, value in (
            ("source_observation_id", source_observation_id),
            ("concentration", concentration),
            ("unit", unit),
            ("observed_at", observed_at),
            ("velocity_kmh", velocity_kmh),
            ("dilution_factor", dilution_factor),
        ):
            if value is not None and not isinstance(value, str):
                return _type_error(name, "a string")
        if reach_ids is not None:
            if not isinstance(reach_ids, list) or not all(isinstance(item, str) for item in reach_ids):
                return _type_error("reach_ids", "an array of reach id strings")
        if decay_half_life_hours is not None:
            if isinstance(decay_half_life_hours, bool) or not isinstance(decay_half_life_hours, (int, float)):
                return _type_error("decay_half_life_hours", "a number")

        station = self.config.stations.get(source_station_id)
        if station is None:
            return _err(
                "unknown_station_id",
                "Station '{}' is not in the BASIN-OR-04 registry.".format(source_station_id),
                "source_station_id",
            )
        if station.role == "intake":
            return _err(
                "source_is_intake",
                "INTAKE-SALEM-02 is the arrival node and cannot release a pulse.",
                "source_station_id",
            )
        if source_observation_id is not None and (
            concentration is not None or unit is not None or observed_at is not None
        ):
            return _err(
                "conflicting_inputs",
                "Supply either source_observation_id or concentration + unit + observed_at, not both.",
                "source_observation_id",
            )

        source_instant = None
        source_value = None
        if source_observation_id is not None:
            observation = self.config.observations.get(source_observation_id)
            if observation is None:
                return _err(
                    "unknown_observation_id",
                    "Observation '{}' is not stored.".format(source_observation_id),
                    "source_observation_id",
                )
            if observation.station_id != source_station_id:
                return _err(
                    "observation_station_mismatch",
                    "Observation {} was produced at {} not {}.".format(
                        source_observation_id, observation.station_id, source_station_id
                    ),
                    "source_observation_id",
                )
            if observation.qualifier != "valid":
                return _err(
                    "observation_not_transport_evidence",
                    "Observation {} is {}; use the calibrated paired probe SNS-UP-04B or the "
                    "confluence monitor instead.".format(source_observation_id, observation.qualifier),
                    "source_observation_id",
                )
            source_value = Decimal(observation.value)
            source_instant, err = _parse_instant(observation.observed_at_utc, "source_observation_id")
            if err:
                return err
        else:
            if concentration is None or unit is None or observed_at is None:
                return _err(
                    "missing_inputs",
                    "Supply source_observation_id, or concentration + unit + observed_at.",
                    "source_observation_id",
                )
            source_value, err = _decimal_text(
                concentration, "concentration", max_abs=MAX_CONCENTRATION_UGL
            )
            if err:
                return err
            if source_value < 0:
                return _err(
                    "negative_concentration", "concentration must not be negative.", "concentration"
                )
            normalized = UNIT_ALIASES.get(unit.strip().lower())
            if normalized not in ("ug/L", "mg/L"):
                return _err(
                    "invalid_unit", "unit must be ug/L or mg/L (and their aliases).", "unit"
                )
            if normalized == "mg/L":
                with localcontext() as ctx:
                    ctx.prec = 50
                    source_value = source_value * Decimal("1000")
            if not source_value.is_finite() or abs(source_value) > MAX_CONCENTRATION_UGL:
                return _magnitude_error("concentration", source_value, MAX_CONCENTRATION_UGL)
            source_instant, err = _parse_instant(observed_at, "observed_at")
            if err:
                return err

        now = self._now()
        if source_instant > now:
            return _err(
                "source_instant_in_future",
                "Source instant {} is later than the environment clock {}.".format(
                    _fmt_utc(source_instant), _fmt_utc(now)
                ),
                "observed_at",
            )

        route_start = self._source_route_start(source_station_id)
        if reach_ids is not None:
            sequence, err = self._resolve_reach_sequence(route_start, reach_ids)
            if err:
                return err
        else:
            sequence, err = self._default_downstream_reaches(route_start)
            if err:
                return err

        velocity_override = None
        if velocity_kmh is not None:
            velocity_override, err = _decimal_text(
                velocity_kmh, "velocity_kmh", max_abs=MAX_MAGNITUDE
            )
            if err:
                return err
            if velocity_override <= 0:
                return _err("invalid_velocity", "velocity_kmh must be greater than zero.", "velocity_kmh")
            sequence = [
                reach.model_copy(update={"velocity_kmh": _f2(velocity_override)}) for reach in sequence
            ]

        dilution_override = None
        if dilution_factor is not None:
            dilution_override, err = _decimal_text(
                dilution_factor, "dilution_factor", max_abs=MAX_MAGNITUDE
            )
            if err:
                return err
            if dilution_override < 1:
                return _err(
                    "invalid_dilution", "dilution_factor must be at least 1.0.", "dilution_factor"
                )

        decay_text = None
        effective_concentration = source_value
        if decay_half_life_hours is not None:
            half_life = Decimal(str(decay_half_life_hours))
            if not half_life.is_finite() or half_life <= 0:
                return _err(
                    "invalid_decay",
                    "decay_half_life_hours must be a positive finite number.",
                    "decay_half_life_hours",
                )
            decay_text = str(half_life)
            probe, err = self._projection(source_value, source_instant, sequence, dilution_override)
            if err:
                return err
            travel = Decimal(probe["travel_hours"])
            with localcontext() as ctx:
                ctx.prec = 50
                factor = Decimal("0.5") ** (travel / half_life)
                effective_concentration = source_value * factor
            if not effective_concentration.is_finite():
                return _err("non_finite_value", "The attenuated concentration is not finite.")

        projection, err = self._projection(
            effective_concentration, source_instant, sequence, dilution_override
        )
        if err:
            return err

        return {
            "source_station_id": source_station_id,
            "source_observation_id": source_observation_id,
            "source_concentration": _f2(source_value),
            "unit": "ug/L",
            "source_observed_at_utc": _fmt_utc(source_instant),
            "source_observed_at_local": _fmt_local(source_instant),
            "reach_ids": [reach.reach_id for reach in sequence],
            "reach_path": projection["reach_path"],
            "distance_km": projection["distance_km"],
            "travel_hours": projection["travel_hours"],
            "dilution_factor": projection["dilution_factor"],
            "decay_half_life_hours": decay_text,
            "intake_concentration": projection["intake_concentration"],
            "arrival_at_utc": projection["arrival_at_utc"],
            "arrival_at_local": projection["arrival_at_local"],
            "precision": 2,
        }

    @tool
    def evaluate_hydro_formula(
        self, expression: str, variables: Optional[Dict[str, str]] = None, precision: int = 6
    ) -> dict:
        """Evaluate a hydrological arithmetic expression in exact Decimal arithmetic.

        Args:
            expression: Arithmetic expression up to 512 characters, e.g. "4.80 / 3.0" or "sqrt(h * 2)".
            variables: Optional name-to-decimal-string map; each value is parsed as a Decimal string.
            precision: Decimal places of the returned result, 0 to 12; default 6.

        Returns:
            {"expression", "normalized_expression", "result", "precision", "variables_used"} with the
            exact result quantized at the requested precision using ROUND_HALF_UP.
        """
        if not isinstance(expression, str):
            return _type_error("expression", "a string")
        if not isinstance(precision, int) or isinstance(precision, bool):
            return _type_error("precision", "an integer")
        if precision < 0 or precision > 12:
            return _err("invalid_precision", "precision must be between 0 and 12.", "precision")
        if variables is not None and not isinstance(variables, dict):
            return _type_error("variables", "an object of name to decimal string")

        environment: Dict[str, Decimal] = {}
        for name, text in (variables or {}).items():
            if not isinstance(name, str) or not isinstance(text, str):
                return _err(
                    "invalid_argument_type",
                    "variables must map string names to decimal strings.",
                    "variables",
                )
            value, err = _decimal_text(text, "variables.{}".format(name))
            if err:
                return err
            environment[name] = value

        source = expression.strip()
        if not source:
            return _err("empty_expression", "expression must not be empty.", "expression")
        if len(source) > FORMULA_MAX_LENGTH:
            return _err(
                "expression_too_long",
                "expression must be at most {} characters.".format(FORMULA_MAX_LENGTH),
                "expression",
            )
        canonical = (
            source.replace("×", "*")
            .replace("÷", "/")
            .replace("−", "-")
            .replace("**", "^")
        )
        parsed_text = canonical.replace("^", "**")
        try:
            tree = ast.parse(parsed_text, mode="eval")
        except SyntaxError:
            return _err("unsupported_syntax", "expression is not valid arithmetic syntax.", "expression")

        used: List[str] = []

        def fail(code: str, message: str):
            raise _FormulaError(code, message)

        def evaluate(node, depth: int) -> Decimal:
            if depth > 40:
                fail("expression_too_deep", "expression is nested too deeply.")
            if isinstance(node, ast.Expression):
                return evaluate(node.body, depth + 1)
            if isinstance(node, ast.Constant):
                if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                    fail("unsupported_syntax", "only numeric literals are allowed.")
                return Decimal(str(node.value))
            if isinstance(node, ast.Name):
                if node.id not in environment:
                    fail("unknown_variable", "unknown variable '{}'.".format(node.id))
                if node.id not in used:
                    used.append(node.id)
                return environment[node.id]
            if isinstance(node, ast.UnaryOp):
                operand = evaluate(node.operand, depth + 1)
                if isinstance(node.op, ast.UAdd):
                    return operand
                if isinstance(node.op, ast.USub):
                    return -operand
                fail("unsupported_syntax", "only unary + and - are allowed.")
            if isinstance(node, ast.BinOp):
                left = evaluate(node.left, depth + 1)
                right = evaluate(node.right, depth + 1)
                if isinstance(node.op, ast.Add):
                    result = left + right
                elif isinstance(node.op, ast.Sub):
                    result = left - right
                elif isinstance(node.op, ast.Mult):
                    result = left * right
                elif isinstance(node.op, ast.Div):
                    if right == 0:
                        fail("division_by_zero", "division by zero is not allowed.")
                    result = left / right
                elif isinstance(node.op, ast.Pow):
                    if right != right.to_integral_value():
                        fail("invalid_exponent", "the exponent must be an integer.")
                    if abs(right) > FORMULA_MAX_EXPONENT:
                        fail(
                            "invalid_exponent",
                            "the exponent must be between -{} and {}.".format(
                                FORMULA_MAX_EXPONENT, FORMULA_MAX_EXPONENT
                            ),
                        )
                    result = left ** int(right)
                else:
                    fail("unsupported_syntax", "only + - * / and ** are allowed.")
                if not result.is_finite() or abs(result) > FORMULA_LIMIT:
                    fail("resource_guard", "an intermediate value exceeded the supported magnitude.")
                return result
            if isinstance(node, ast.Call):
                if not isinstance(node.func, ast.Name) or node.func.id not in FORMULA_FUNCTIONS:
                    fail("unsupported_syntax", "only sqrt, abs, min and max may be called.")
                if node.keywords:
                    fail("unsupported_syntax", "keyword arguments are not allowed.")
                low, high = FORMULA_FUNCTIONS[node.func.id]
                if not (low <= len(node.args) <= high):
                    fail("unsupported_syntax", "wrong number of arguments for {}.".format(node.func.id))
                args = [evaluate(arg, depth + 1) for arg in node.args]
                if node.func.id == "sqrt":
                    if args[0] < 0:
                        fail("domain_error", "sqrt requires a non-negative argument.")
                    result = args[0].sqrt()
                elif node.func.id == "abs":
                    result = abs(args[0])
                elif node.func.id == "min":
                    result = min(args)
                else:
                    result = max(args)
                if not result.is_finite() or abs(result) > FORMULA_LIMIT:
                    fail("resource_guard", "an intermediate value exceeded the supported magnitude.")
                return result
            fail("unsupported_syntax", "only numeric literals, supplied variables, arithmetic and "
                                       "sqrt/abs/min/max are allowed.")
            return Decimal("0")

        try:
            with localcontext() as ctx:
                ctx.prec = 50
                exact = evaluate(tree, 0)
                rounded = exact.quantize(Decimal(1).scaleb(-precision), rounding=ROUND_HALF_UP)
        except _FormulaError as exc:
            return _err(exc.code, exc.message, "expression")
        except (InvalidOperation, ZeroDivisionError):
            return _err("invalid_operation", "the expression could not be evaluated exactly.", "expression")
        except RecursionError:
            return _err("expression_too_deep", "expression is nested too deeply.", "expression")

        if not rounded.is_finite() or abs(rounded) > FORMULA_LIMIT:
            return _err("non_finite_value", "the result is outside the supported magnitude.", "expression")
        if rounded == 0:
            rounded = abs(rounded)

        normalized = "".join(canonical.split())
        return {
            "expression": expression,
            "normalized_expression": normalized,
            "result": str(rounded),
            "precision": precision,
            "variables_used": {name: variables[name] for name in sorted(used)},
        }

    @tool
    def convert_environmental_units(
        self, value: str, from_unit: str, to_unit: str, precision: int = 6
    ) -> dict:
        """Convert a concentration, velocity, flow or pressure between supported units exactly.

        Args:
            value: Decimal quantity to convert, e.g. "46.5"; parsed as a Decimal, not a float.
            from_unit: Source unit code or alias, e.g. psi, ug/L, km/hr, cfs.
            to_unit: Target unit code or alias in the same dimension, e.g. kPa, mg/L, m/s, m3/s.
            precision: Decimal places of the returned result, 0 to 12; default 6.

        Returns:
            {"value", "from_unit", "to_unit", "result", "factor", "exact", "precision"} with
            canonical unit codes and the decimal factor applied.
        """
        for name, text in (("value", value), ("from_unit", from_unit), ("to_unit", to_unit)):
            if not isinstance(text, str):
                return _type_error(name, "a string")
        if not isinstance(precision, int) or isinstance(precision, bool):
            return _type_error("precision", "an integer")
        if precision < 0 or precision > 12:
            return _err("invalid_precision", "precision must be between 0 and 12.", "precision")

        amount, err = _decimal_text(value, "value", max_abs=MAX_MAGNITUDE)
        if err:
            return err
        if amount < 0:
            return _err(
                "negative_value",
                "This quantity cannot be negative; supply a non-negative decimal.",
                "value",
            )

        source = UNIT_ALIASES.get(from_unit.strip().lower())
        if source is None:
            return _err("unknown_unit", "Unknown unit {!r}.".format(from_unit), "from_unit")
        target = UNIT_ALIASES.get(to_unit.strip().lower())
        if target is None:
            return _err("unknown_unit", "Unknown unit {!r}.".format(to_unit), "to_unit")
        if UNIT_DIMENSION[source] != UNIT_DIMENSION[target]:
            return _err(
                "cross_dimension_conversion",
                "{} and {} measure different dimensions and cannot be converted.".format(source, target),
                "to_unit",
            )

        with localcontext() as ctx:
            ctx.prec = 50
            if source == target:
                operation, factor = "mul", Decimal("1")
                raw = amount
                factor_text = "1"
            else:
                operation, factor = UNIT_CONVERSIONS[(source, target)]
                raw = amount * factor if operation == "mul" else amount / factor
                if operation == "mul":
                    factor_text = str(factor)
                else:
                    ctx.prec = 18
                    factor_text = str(Decimal("1") / factor)
            ctx.prec = 50
            if not raw.is_finite() or abs(raw) > MAX_MAGNITUDE:
                return _magnitude_error("value", raw, MAX_MAGNITUDE)
            try:
                result = raw.quantize(Decimal(1).scaleb(-precision), rounding=ROUND_HALF_UP)
            except (InvalidOperation, ValueError):
                return _err("non_finite_value", "The converted value is not representable.", "value")
        if not result.is_finite():
            return _err("non_finite_value", "The converted value is not finite.", "value")
        if result == 0:
            result = abs(result)

        return {
            "value": value,
            "from_unit": source,
            "to_unit": target,
            "result": str(result),
            "factor": factor_text,
            "exact": True,
            "precision": precision,
        }

    @tool
    def save_plume_assessment(
        self,
        case_id: str,
        source_observation_id: str,
        reach_ids: List[str],
        drift_check: Dict[str, Optional[str]],
        evidence_refs: List[str],
        dilution_factor: Optional[str] = None,
    ) -> dict:
        """Freeze the accepted observation, route, dilution and arrival as the next numbered assessment.

        Args:
            case_id: Incident case, MON-2026-0824; must equal the source observation's case_id.
            source_observation_id: Accepted observation with qualifier valid, e.g. OB-2026-0824-03.
            reach_ids: Ordered contiguous reach ids from trace_watershed_network ending at the intake.
            drift_check: Object {primary_observation_id, redundant_observation_id, calibration_id}
                whose diagnosis is re-verified and snapshotted.
            evidence_refs: Stored observation and calibration ids; must include the source observation
                and the drift check's redundant observation.
            dilution_factor: Optional dimensionless dilution at least 1.0; must match the stored route
                product or the call is refused.

        Returns:
            The full saved record: assessment_id (PA-2026-0824-NN), version 1, status saved,
            source_concentration, reach_path, distance_km, travel_hours, dilution_factor,
            intake_concentration, arrival_at_utc, arrival_at_local and the drift snapshot.
        """
        if not isinstance(case_id, str):
            return _type_error("case_id", "a string")
        if not isinstance(source_observation_id, str):
            return _type_error("source_observation_id", "a string")
        if not isinstance(reach_ids, list) or not all(isinstance(item, str) for item in reach_ids):
            return _type_error("reach_ids", "an array of reach id strings")
        if not isinstance(drift_check, dict):
            return _type_error("drift_check", "an object")
        if not isinstance(evidence_refs, list):
            return _type_error("evidence_refs", "an array of id strings")
        if dilution_factor is not None and not isinstance(dilution_factor, str):
            return _type_error("dilution_factor", "a string")

        if case_id not in self.config.case_ids:
            return _err(
                "unknown_case_id",
                "Case '{}' is not known in HydroPlumeCalc.".format(case_id),
                "case_id",
            )
        observation = self.config.observations.get(source_observation_id)
        if observation is None:
            return _err(
                "unknown_observation_id",
                "Observation '{}' is not stored.".format(source_observation_id),
                "source_observation_id",
            )
        if observation.case_id != case_id:
            return _err(
                "observation_case_mismatch",
                "Observation {} belongs to case {}, not {}.".format(
                    source_observation_id, observation.case_id, case_id
                ),
                "source_observation_id",
            )
        if observation.qualifier != "valid":
            return _err(
                "observation_not_transport_evidence",
                "Observation {} is {}; a flagged or rejected probe can never be a saved source.".format(
                    source_observation_id, observation.qualifier
                ),
                "source_observation_id",
            )
        if self.config.stations[observation.station_id].role == "intake":
            return _err(
                "source_is_intake",
                "INTAKE-SALEM-02 is the arrival node and cannot release a pulse.",
                "source_observation_id",
            )

        snapshot, diagnosis, err = self._snapshot_drift(case_id, drift_check)
        if err:
            return err
        if diagnosis["verdict"] == "reject_primary" and source_observation_id == diagnosis[
            "primary_observation_id"
        ]:
            return _err(
                "source_not_accepted_probe",
                "The drift check rejects {} in favour of {}; use the accepted probe or a downstream "
                "calibrated observation.".format(
                    diagnosis["primary_observation_id"], diagnosis["redundant_observation_id"]
                ),
                "source_observation_id",
            )

        route_start = self._source_route_start(observation.station_id)
        sequence, err = self._resolve_reach_sequence(route_start, reach_ids)
        if err:
            return err

        dilution_override = None
        if dilution_factor is not None:
            declared, err = _decimal_text(
                dilution_factor, "dilution_factor", max_abs=MAX_MAGNITUDE
            )
            if err:
                return err
            stored_product = self._route_dilution(sequence)
            if abs(declared - stored_product) > Decimal("0.000001"):
                return _err(
                    "inconsistent_input",
                    "dilution_factor {} does not match the stored route product {}; omit it to use "
                    "the stored reaches.".format(declared, stored_product),
                    "dilution_factor",
                )
            dilution_override = declared

        err = self._validate_evidence_refs(
            case_id,
            evidence_refs,
            [source_observation_id, diagnosis["redundant_observation_id"]],
        )
        if err:
            return err

        for existing in self.config.assessments.values():
            if (
                existing.case_id == case_id
                and existing.source_observation_id == source_observation_id
                and existing.status == "saved"
            ):
                return _err(
                    "active_assessment_exists",
                    "{} is already current for this source observation; use "
                    "supersede_plume_assessment.".format(existing.assessment_id),
                    "source_observation_id",
                )

        fields, err = self._assemble(
            case_id, observation, sequence, snapshot, evidence_refs, dilution_override
        )
        if err:
            return err

        now = self._now()
        number, assessment_id = self._next_identifier("assessments", "PA", case_id)
        record = PlumeAssessment(
            assessment_id=assessment_id,
            version=1,
            status="saved",
            supersedes=None,
            superseded_by=None,
            supersede_reason=None,
            lab_readback_ref=None,
            created_at_utc=_fmt_utc(now),
            created_at_local=_fmt_local(now),
            **fields,
        )
        self.config.assessments[assessment_id] = record
        self.config.assessment_seq = number
        return record.model_dump()

    @tool
    def supersede_plume_assessment(
        self,
        assessment_id: str,
        reason: Literal[
            "post_plume_all_clear",
            "input_correction",
            "time_base_correction",
            "station_misidentification",
        ],
        lab_readback_id: Optional[str] = None,
        source_observation_id: Optional[str] = None,
        observed_at: Optional[str] = None,
        dilution_factor: Optional[str] = None,
        reach_ids: Optional[List[str]] = None,
        drift_check: Optional[Dict[str, Optional[str]]] = None,
    ) -> dict:
        """Retire a current assessment and write its numbered successor.

        Args:
            assessment_id: Current saved assessment to retire, e.g. PA-2026-0824-01.
            reason: post_plume_all_clear, input_correction, time_base_correction or
                station_misidentification; each requires a specific correction input.
            lab_readback_id: Required for post_plume_all_clear; a stored SMP-BTL-0824 result below
                0.40 ug/L sampled at or after the predecessor's arrival.
            source_observation_id: Replacement valid observation for station_misidentification.
            observed_at: Replacement source instant with an explicit offset for time_base_correction.
            dilution_factor: Corrected dilution of at least 1.0 for input_correction.
            reach_ids: Corrected contiguous reach path for input_correction.
            drift_check: Optional replacement drift check re-diagnosed onto the successor.

        Returns:
            The new saved record (PA-2026-0824-NN, version = predecessor version + 1) with supersedes,
            supersede_reason, lab_readback_ref, recomputed intake_concentration and arrival; the
            predecessor stays readable with status superseded.
        """
        if not isinstance(assessment_id, str):
            return _type_error("assessment_id", "a string")
        if not isinstance(reason, str) or reason not in SUPERSEDE_REASONS:
            return _err(
                "invalid_reason",
                "reason must be one of {}.".format(", ".join(SUPERSEDE_REASONS)),
                "reason",
            )
        for name, value in (
            ("lab_readback_id", lab_readback_id),
            ("source_observation_id", source_observation_id),
            ("observed_at", observed_at),
            ("dilution_factor", dilution_factor),
        ):
            if value is not None and not isinstance(value, str):
                return _type_error(name, "a string")
        if reach_ids is not None:
            if not isinstance(reach_ids, list) or not all(isinstance(item, str) for item in reach_ids):
                return _type_error("reach_ids", "an array of reach id strings")
        if drift_check is not None and not isinstance(drift_check, dict):
            return _type_error("drift_check", "an object")

        predecessor = self.config.assessments.get(assessment_id)
        if predecessor is None:
            return _err(
                "unknown_assessment_id",
                "Assessment '{}' is not stored.".format(assessment_id),
                "assessment_id",
            )
        if predecessor.status != "saved":
            current = self._current_assessment(predecessor.case_id)
            return _err(
                "already_superseded",
                "{} is already superseded; {} is the current version.".format(
                    assessment_id, current if current else "no later version"
                ),
                "assessment_id",
            )

        case_id = predecessor.case_id
        observation = self.config.observations[predecessor.source_observation_id]
        sequence = list(predecessor.reach_path)
        reach_objects = [self.config.reaches[step.reach_id] for step in predecessor.reach_path]
        snapshot = predecessor.drift_diagnosis
        dilution_override = Decimal(predecessor.dilution_factor)
        lab_ref = None
        now = self._now()

        if reason == "post_plume_all_clear":
            if not lab_readback_id:
                return _err(
                    "reason_input_mismatch",
                    "post_plume_all_clear requires lab_readback_id from list_lab_readbacks.",
                    "lab_readback_id",
                )
            readback = self.config.readbacks.get(lab_readback_id)
            if readback is None:
                return _err(
                    "unknown_lab_readback_id",
                    "Readback '{}' is not stored.".format(lab_readback_id),
                    "lab_readback_id",
                )
            if readback.case_id != case_id:
                return _err(
                    "readback_case_mismatch",
                    "Readback {} belongs to case {}, not {}.".format(
                        lab_readback_id, readback.case_id, case_id
                    ),
                    "lab_readback_id",
                )
            if readback.bottle_id != CONFIRMATION_BOTTLE:
                return _err(
                    "unexpected_bottle",
                    "The all-clear path requires the confirmation bottle {}.".format(
                        CONFIRMATION_BOTTLE
                    ),
                    "lab_readback_id",
                )
            if Decimal(readback.result) >= ALL_CLEAR_MAX:
                return _err(
                    "all_clear_threshold_not_met",
                    "Readback result {} ug/L is not below the {} ug/L all-clear value; the current "
                    "assessment stays in force.".format(readback.result, ALL_CLEAR_MAX),
                    "lab_readback_id",
                )
            sampled_at, err = _parse_instant(readback.sampled_at_utc, "lab_readback_id")
            if err:
                return err
            arrival, err = _parse_instant(predecessor.arrival_at_utc, "lab_readback_id")
            if err:
                return err
            if sampled_at < arrival:
                return _err(
                    "readback_sampled_before_arrival",
                    "Readback {} was sampled at {} before the predecessor arrival {}.".format(
                        lab_readback_id, _fmt_utc(sampled_at), _fmt_utc(arrival)
                    ),
                    "lab_readback_id",
                )
            received_at, err = _parse_instant(readback.received_at_utc, "lab_readback_id")
            if err:
                return err
            if received_at > now:
                return _err(
                    "readback_not_yet_received",
                    "Readback {} was received at {}, later than the environment clock {}.".format(
                        lab_readback_id, _fmt_utc(received_at), _fmt_utc(now)
                    ),
                    "lab_readback_id",
                )
            lab_ref = LabReadbackRef(
                readback_id=readback.readback_id,
                bottle_id=readback.bottle_id,
                result=readback.result,
                unit=readback.unit,
                sampled_at_utc=readback.sampled_at_utc,
            )
        elif reason == "station_misidentification":
            if not source_observation_id:
                return _err(
                    "reason_input_mismatch",
                    "station_misidentification requires a different source_observation_id.",
                    "source_observation_id",
                )
            replacement = self.config.observations.get(source_observation_id)
            if replacement is None:
                return _err(
                    "unknown_observation_id",
                    "Observation '{}' is not stored.".format(source_observation_id),
                    "source_observation_id",
                )
            if replacement.observation_id == predecessor.source_observation_id:
                return _err(
                    "reason_input_mismatch",
                    "source_observation_id must differ from the predecessor's source observation.",
                    "source_observation_id",
                )
            if replacement.case_id != case_id:
                return _err(
                    "observation_case_mismatch",
                    "Observation {} belongs to another case.".format(source_observation_id),
                    "source_observation_id",
                )
            if replacement.qualifier != "valid":
                return _err(
                    "observation_not_transport_evidence",
                    "Observation {} is {}; a corrected source must be valid.".format(
                        source_observation_id, replacement.qualifier
                    ),
                    "source_observation_id",
                )
            observation = replacement
            route_start = self._source_route_start(replacement.station_id)
            if reach_ids is not None:
                reach_objects, err = self._resolve_reach_sequence(route_start, reach_ids)
            else:
                reach_objects, err = self._default_downstream_reaches(route_start)
            if err:
                return err
            sequence = reach_objects
            dilution_override = None
            if dilution_factor is not None:
                declared, err = _decimal_text(dilution_factor, "dilution_factor")
                if err:
                    return err
                dilution_override = declared
        elif reason == "time_base_correction":
            if not observed_at:
                return _err(
                    "reason_input_mismatch",
                    "time_base_correction requires a replacement observed_at with an explicit offset.",
                    "observed_at",
                )
            new_instant, err = _parse_instant(observed_at, "observed_at")
            if err:
                return err
            if new_instant > now:
                return _err(
                    "source_instant_in_future",
                    "observed_at {} is later than the environment clock {}.".format(
                        _fmt_utc(new_instant), _fmt_utc(now)
                    ),
                    "observed_at",
                )
            previous_instant, err = _parse_instant(
                predecessor.source_observed_at_utc, "observed_at"
            )
            if err:
                return err
            if new_instant == previous_instant:
                return _err(
                    "reason_input_mismatch",
                    "observed_at must differ from the predecessor's source instant {}.".format(
                        predecessor.source_observed_at_utc
                    ),
                    "observed_at",
                )
            observation = observation.model_copy(update={"observed_at_utc": _fmt_utc(new_instant)})
        else:  # input_correction
            changed = False
            if dilution_factor is not None:
                declared, err = _decimal_text(
                    dilution_factor, "dilution_factor", max_abs=MAX_MAGNITUDE
                )
                if err:
                    return err
                if declared < 1:
                    return _err(
                        "invalid_dilution", "dilution_factor must be at least 1.0.", "dilution_factor"
                    )
                if declared == Decimal(predecessor.dilution_factor):
                    return _err(
                        "reason_input_mismatch",
                        "dilution_factor must differ from the predecessor's stored {}.".format(
                            predecessor.dilution_factor
                        ),
                        "dilution_factor",
                    )
                dilution_override = declared
                changed = True
            if reach_ids is not None:
                route_start = self._source_route_start(observation.station_id)
                reach_objects, err = self._resolve_reach_sequence(route_start, reach_ids)
                if err:
                    return err
                if [reach.reach_id for reach in reach_objects] == [
                    step.reach_id for step in predecessor.reach_path
                ]:
                    return _err(
                        "reason_input_mismatch",
                        "reach_ids must differ from the predecessor's stored route.",
                        "reach_ids",
                    )
                if dilution_factor is None:
                    dilution_override = None
                changed = True
            if not changed:
                return _err(
                    "reason_input_mismatch",
                    "input_correction requires a corrected dilution_factor or reach_ids that differs "
                    "from the predecessor.",
                    "dilution_factor",
                )

        if drift_check is not None:
            snapshot, diagnosis, err = self._snapshot_drift(case_id, drift_check)
            if err:
                return err
            if diagnosis["verdict"] == "reject_primary" and observation.observation_id == diagnosis[
                "primary_observation_id"
            ]:
                return _err(
                    "source_not_accepted_probe",
                    "The drift check rejects {} in favour of {}.".format(
                        diagnosis["primary_observation_id"],
                        diagnosis["redundant_observation_id"],
                    ),
                    "drift_check",
                )

        evidence_refs = list(predecessor.evidence_refs)
        if observation.observation_id not in evidence_refs:
            evidence_refs.append(observation.observation_id)

        fields, err = self._assemble(
            case_id, observation, reach_objects, snapshot, evidence_refs, dilution_override
        )
        if err:
            return err

        number, new_id = self._next_identifier("assessments", "PA", case_id)
        successor = PlumeAssessment(
            assessment_id=new_id,
            version=predecessor.version + 1,
            status="saved",
            supersedes=predecessor.assessment_id,
            superseded_by=None,
            supersede_reason=reason,
            lab_readback_ref=lab_ref,
            created_at_utc=_fmt_utc(now),
            created_at_local=_fmt_local(now),
            **fields,
        )
        self.config.assessments[new_id] = successor
        self.config.assessment_seq = number
        predecessor.status = "superseded"
        predecessor.superseded_by = new_id
        return successor.model_dump()

    @tool
    def list_plume_assessments(
        self,
        case_id: str,
        status: Optional[Literal["saved", "superseded"]] = None,
        assessment_id: Optional[str] = None,
    ) -> dict:
        """Read the numbered assessment history, including superseded versions.

        Args:
            case_id: Incident case whose assessment chain is returned, MON-2026-0824.
            status: Optional filter: saved (current) or superseded (retained for citation).
            assessment_id: Optional single-record filter, e.g. PA-2026-0824-01.

        Returns:
            {"count": int, "assessments": [...]} ordered by version ascending; each record carries the
            full reach path, dilution, intake_concentration, arrival instants, drift diagnosis,
            evidence_refs and the supersedes / superseded_by links.
        """
        if not isinstance(case_id, str):
            return _type_error("case_id", "a string")
        if status is not None:
            if not isinstance(status, str):
                return _type_error("status", "a string")
            if status not in ASSESSMENT_STATUSES:
                return _err(
                    "invalid_status",
                    "status must be saved or superseded.",
                    "status",
                )
        if assessment_id is not None and not isinstance(assessment_id, str):
            return _type_error("assessment_id", "a string")
        if case_id not in self.config.case_ids:
            return _err(
                "unknown_case_id",
                "Case '{}' is not known in HydroPlumeCalc.".format(case_id),
                "case_id",
            )
        if assessment_id is not None and assessment_id not in self.config.assessments:
            return _err(
                "unknown_assessment_id",
                "Assessment '{}' is not stored.".format(assessment_id),
                "assessment_id",
            )
        rows = []
        for assessment in self.config.assessments.values():
            if assessment.case_id != case_id:
                continue
            if status is not None and assessment.status != status:
                continue
            if assessment_id is not None and assessment.assessment_id != assessment_id:
                continue
            rows.append(assessment)
        rows.sort(key=lambda a: (a.version, a.assessment_id))
        return {"count": len(rows), "assessments": [row.model_dump() for row in rows]}

    @tool
    def record_lab_readback(
        self,
        case_id: str,
        bottle_id: str,
        result: str,
        unit: str,
        sampled_at: str,
        received_at: str,
        lab_ref: str,
    ) -> dict:
        """Book the field laboratory's confirmation result for an autosampler bottle.

        Args:
            case_id: Case the sample belongs to, MON-2026-0824.
            bottle_id: Autosampler bottle identifier; SMP-BTL-0824 is the confirmation bottle.
            result: Decimal 1,4-dioxane result as reported by the laboratory.
            unit: Reported unit: ug/L (aliases ug/l, µg/L, mcg/L) or mg/L; normalized to ug/L.
            sampled_at: RFC 3339 sampling instant with an explicit offset.
            received_at: RFC 3339 instant the laboratory reported the result; must be at or after
                sampled_at and no later than the environment clock.
            lab_ref: Laboratory report reference for this result.

        Returns:
            The stored readback: readback_id (LR-2026-0824-NN), bottle_id, result and unit normalized
            to ug/L, both instants in UTC and PDT, lab_ref and recorded_at_utc.
        """
        for name, value in (
            ("case_id", case_id),
            ("bottle_id", bottle_id),
            ("result", result),
            ("unit", unit),
            ("sampled_at", sampled_at),
            ("received_at", received_at),
            ("lab_ref", lab_ref),
        ):
            if not isinstance(value, str) or not value:
                return _err(
                    "invalid_argument_type", "{} must be a non-empty string.".format(name), name
                )
        if case_id not in self.config.case_ids:
            return _err(
                "unknown_case_id",
                "Case '{}' is not known in HydroPlumeCalc.".format(case_id),
                "case_id",
            )
        amount, err = _decimal_text(result, "result", max_abs=MAX_CONCENTRATION_UGL)
        if err:
            return err
        if amount < 0:
            return _err("negative_result", "result must not be negative.", "result")
        normalized = UNIT_ALIASES.get(unit.strip().lower())
        if normalized not in ("ug/L", "mg/L"):
            return _err("invalid_unit", "unit must be ug/L or mg/L (and their aliases).", "unit")
        if normalized == "mg/L":
            with localcontext() as ctx:
                ctx.prec = 50
                amount = amount * Decimal("1000")
        if not amount.is_finite() or abs(amount) > MAX_CONCENTRATION_UGL:
            return _magnitude_error("result", amount, MAX_CONCENTRATION_UGL)

        sampled_instant, err = _parse_instant(sampled_at, "sampled_at")
        if err:
            return err
        received_instant, err = _parse_instant(received_at, "received_at")
        if err:
            return err
        now = self._now()
        if received_instant > now:
            return _err(
                "readback_not_yet_received",
                "received_at {} is later than the current clock {}.".format(
                    _fmt_utc(received_instant), _fmt_utc(now)
                ),
                "received_at",
            )
        if received_instant < sampled_instant:
            return _err(
                "invalid_argument_value",
                "received_at {} precedes sampled_at {}.".format(
                    _fmt_utc(received_instant), _fmt_utc(sampled_instant)
                ),
                "received_at",
            )

        for existing in self.config.readbacks.values():
            if (
                existing.case_id == case_id
                and existing.bottle_id == bottle_id
                and existing.sampled_at_utc == _fmt_utc(sampled_instant)
            ):
                return _err(
                    "duplicate_readback",
                    "Readback {} already records this bottle and sampling instant.".format(
                        existing.readback_id
                    ),
                    "sampled_at",
                )

        number, readback_id = self._next_identifier("readbacks", "LR", case_id)
        record = LabReadback(
            readback_id=readback_id,
            case_id=case_id,
            bottle_id=bottle_id,
            result=_f2(amount),
            unit="ug/L",
            sampled_at_utc=_fmt_utc(sampled_instant),
            sampled_at_local=_fmt_local(sampled_instant),
            received_at_utc=_fmt_utc(received_instant),
            received_at_local=_fmt_local(received_instant),
            lab_ref=lab_ref,
            recorded_at_utc=_fmt_utc(now),
        )
        self.config.readbacks[readback_id] = record
        self.config.readback_seq = number
        return record.model_dump()

    @tool
    def list_lab_readbacks(self, case_id: Optional[str] = None, bottle_id: Optional[str] = None) -> dict:
        """List stored laboratory readbacks so the all-clear supersession can cite one.

        Args:
            case_id: Optional case filter, MON-2026-0824.
            bottle_id: Optional bottle filter, SMP-BTL-0824.

        Returns:
            {"count": int, "readbacks": [...]} ordered by sampled_at_utc then readback_id, with the
            result normalized to ug/L, both instants in UTC and PDT, lab_ref and recorded_at_utc.
        """
        for name, value in (("case_id", case_id), ("bottle_id", bottle_id)):
            if value is not None and not isinstance(value, str):
                return _type_error(name, "a string")
        if case_id is not None and case_id not in self.config.case_ids:
            return _err(
                "unknown_case_id",
                "Case '{}' is not known in HydroPlumeCalc.".format(case_id),
                "case_id",
            )
        rows = []
        for readback in self.config.readbacks.values():
            if case_id is not None and readback.case_id != case_id:
                continue
            if bottle_id is not None and readback.bottle_id != bottle_id:
                continue
            rows.append(readback)
        rows.sort(key=lambda r: (r.sampled_at_utc, r.readback_id))
        return {"count": len(rows), "readbacks": [row.model_dump() for row in rows]}

    # ------------------------------------------------------------------ private extras
    def _current_assessment(self, case_id: str) -> Optional[str]:
        for assessment in sorted(
            self.config.assessments.values(), key=lambda a: (a.version, a.assessment_id)
        ):
            if assessment.case_id == case_id and assessment.status == "saved":
                return assessment.assessment_id
        return None


class _FormulaError(Exception):
    """Internal control-flow error for the safe formula evaluator."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


DATABASE_SCHEMA = [
    Station,
    Reach,
    SensorObservation,
    CalibrationRecord,
    ReachStep,
    DriftSnapshot,
    LabReadbackRef,
    PlumeAssessment,
    LabReadback,
    HydroPlumeState,
]

TOOL_CLASS = HydroPlumeCalc
