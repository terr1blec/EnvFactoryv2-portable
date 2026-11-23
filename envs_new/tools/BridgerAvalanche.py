"""BridgerAvalanche — the avalanche forecaster's desk for the Tamarack Pass zone (BR-07).

Owns versioned daily avalanche forecasts and the intake view of Tamarack Mountain's
versioned field snow observations. It never closes terrain, dispatches aircraft or
closes roads.
"""

import math
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.utils.decorator import tool

HAZARD_RATINGS: Tuple[str, ...] = ("LOW", "MODERATE", "CONSIDERABLE", "HIGH", "EXTREME")
AVALANCHE_PROBLEMS: Tuple[str, ...] = (
    "WIND_SLAB",
    "STORM_SLAB",
    "WET_SLAB",
    "PERSISTENT_SLAB",
)
FORECAST_STATUSES: Tuple[str, ...] = ("ISSUED", "CANCELLED")
OBSERVATION_STATUSES: Tuple[str, ...] = ("SUBMITTED", "CANCELLED")
DRAFT_KINDS: Tuple[str, ...] = ("NEW", "CORRECTION", "CANCELLATION")

HazardRating = Literal["LOW", "MODERATE", "CONSIDERABLE", "HIGH", "EXTREME"]
AvalancheProblem = Literal["WIND_SLAB", "STORM_SLAB", "WET_SLAB", "PERSISTENT_SLAB"]
ForecastStatus = Literal["ISSUED", "CANCELLED"]
ObservationStatus = Literal["SUBMITTED", "CANCELLED"]
DraftKind = Literal["NEW", "CORRECTION", "CANCELLATION"]
Numeric = Union[int, float]

OPENING_TIME = "2026-01-15T13:00:00+00:00"


# --------------------------------------------------------------------------------------
# internal control flow / small helpers
# --------------------------------------------------------------------------------------
class _Refusal(Exception):
    """Internal signal carrying a public error envelope; never escapes a tool."""

    def __init__(self, envelope: dict):
        super().__init__(envelope["error"]["message"])
        self.envelope = envelope


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _refuse(code: str, message: str, field: Optional[str] = None):
    raise _Refusal(_error(code, message, field))


def _parse_instant(value) -> datetime:
    """Parse an ISO 8601 UTC timestamp into an aware datetime."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{value!r} is not an ISO 8601 UTC date-time string")
    text = value.strip()
    if text[-1] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{value!r} is not an ISO 8601 UTC date-time string") from None
    if parsed.tzinfo is None:
        raise ValueError(
            f"{value!r} carries no UTC offset; wire timestamps are ISO 8601 UTC "
            f"such as 2026-01-15T13:00:00Z"
        )
    return parsed.astimezone(timezone.utc)


def _parse_field(value, field: str) -> datetime:
    try:
        return _parse_instant(value)
    except ValueError as exc:
        _refuse("INVALID_TIMESTAMP", f"{field}: {exc}", field)


def _require_text(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _refuse("INVALID_INPUT", f"{field} must be a non-empty string.", field)
    return value


def _check_confidence(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _refuse("INVALID_CONFIDENCE", "confidence must be an integer from 1 to 5.", "confidence")
    if not 1 <= value <= 5:
        _refuse(
            "INVALID_CONFIDENCE",
            f"confidence must be an integer from 1 to 5; received {value!r}.",
            "confidence",
        )
    return value


def _check_enums(hazard_rating, avalanche_problem) -> None:
    if hazard_rating not in HAZARD_RATINGS:
        _refuse(
            "INVALID_HAZARD_RATING",
            f"hazard_rating must be one of {', '.join(HAZARD_RATINGS)}; received {hazard_rating!r}.",
            "hazard_rating",
        )
    if avalanche_problem not in AVALANCHE_PROBLEMS:
        _refuse(
            "INVALID_AVALANCHE_PROBLEM",
            "avalanche_problem must be one of "
            f"{', '.join(AVALANCHE_PROBLEMS)}; received {avalanche_problem!r}.",
            "avalanche_problem",
        )


def _check_number(value, field: str, non_negative: bool) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _refuse(
            "INVALID_NUMBER",
            f"{field} must be a number in its fixed unit (numeric strings are refused); "
            f"received {value!r}.",
            field,
        )
    try:
        finite = math.isfinite(value)
    except (TypeError, OverflowError):
        finite = False
    if not finite:
        _refuse("INVALID_NUMBER", f"{field} must be a finite number; received {value!r}.", field)
    if non_negative and value < 0:
        _refuse("NEGATIVE_VALUE", f"{field} must be zero or greater; received {value!r}.", field)


def _forecast_key(forecast_id: str, forecast_version: int) -> str:
    return f"{forecast_id}#{forecast_version}"


def _observation_key(observation_id: str, observation_version: int) -> str:
    return f"{observation_id}#{observation_version}"


def _forecast_wire(row: "Forecast") -> dict:
    return {
        "forecast_id": row.forecast_id,
        "forecast_version": row.forecast_version,
        "supersedes_version": row.supersedes_version,
        "issued_at": row.issued_at,
        "valid_from": row.valid_from,
        "valid_to": row.valid_to,
        "zone_id": row.zone_id,
        "hazard_rating": row.hazard_rating,
        "avalanche_problem": row.avalanche_problem,
        "confidence": row.confidence,
        "status": row.status,
    }


def _observation_wire(row: "SnowObservation") -> dict:
    return {
        "observation_id": row.observation_id,
        "observation_version": row.observation_version,
        "supersedes_version": row.supersedes_version,
        "observed_at": row.observed_at,
        "zone_id": row.zone_id,
        "location_id": row.location_id,
        "elevation_m": row.elevation_m,
        "new_snow_cm": row.new_snow_cm,
        "snow_depth_cm": row.snow_depth_cm,
        "wind_speed_kmh": row.wind_speed_kmh,
        "test_result": row.test_result,
        "observer": row.observer,
        "status": row.status,
    }


def _draft_wire(row: "ForecastDraft") -> dict:
    return {
        "draft_id": row.draft_id,
        "draft_kind": row.draft_kind,
        "forecast_id": row.forecast_id,
        "expected_current_version": row.expected_current_version,
        "zone_id": row.zone_id,
        "valid_from": row.valid_from,
        "valid_to": row.valid_to,
        "hazard_rating": row.hazard_rating,
        "avalanche_problem": row.avalanche_problem,
        "confidence": row.confidence,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


# --------------------------------------------------------------------------------------
# database schema
# --------------------------------------------------------------------------------------
class Forecast(BaseModel):
    """One immutable wire version of an avalanche forecast series."""

    model_config = ConfigDict(extra="forbid")

    forecast_id: str = Field(
        description="Business ID shared by all versions of the series, e.g. FC-2026-0115."
    )
    forecast_version: int = Field(
        ge=1, description="Version number; the highest version of a series is the current one."
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Immediately prior forecast_version; null for version 1, otherwise version - 1.",
    )
    issued_at: str = Field(description="Actual issuance or cancellation instant, ISO 8601 UTC.")
    valid_from: str = Field(
        description="Inclusive start of the half-open validity interval, ISO 8601 UTC."
    )
    valid_to: str = Field(
        description="Exclusive end of the half-open validity interval, ISO 8601 UTC."
    )
    zone_id: str = Field(
        description="Forecast zone reference such as BR-07; identity-bearing for the series."
    )
    hazard_rating: HazardRating = Field(
        description="One of LOW, MODERATE, CONSIDERABLE, HIGH, EXTREME."
    )
    avalanche_problem: AvalancheProblem = Field(
        description="One of WIND_SLAB, STORM_SLAB, WET_SLAB, PERSISTENT_SLAB."
    )
    confidence: int = Field(
        ge=1, le=5, description="Integer 1-5; higher values represent greater confidence."
    )
    status: ForecastStatus = Field(
        description="ISSUED or CANCELLED; a cancellation is a new version that keeps every field."
    )


class ForecastDraft(BaseModel):
    """Unsent, editable staging record for a new forecast, correction or cancellation."""

    model_config = ConfigDict(extra="forbid")

    draft_id: str = Field(description="Local staging ID such as DRF-0001.")
    draft_kind: DraftKind = Field(
        description="NEW for a version 1 forecast, CORRECTION for a new ISSUED version, "
        "CANCELLATION for a new CANCELLED version."
    )
    forecast_id: str = Field(description="Target forecast series business ID; fixed after creation.")
    expected_current_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Current forecast_version a CORRECTION or CANCELLATION is based on; null for NEW.",
    )
    zone_id: str = Field(
        description="Target zone; editable for NEW, copied from the base for CORRECTION/CANCELLATION."
    )
    valid_from: str = Field(description="Validity start, ISO 8601 UTC.")
    valid_to: str = Field(description="Exclusive validity end, ISO 8601 UTC; after valid_from.")
    hazard_rating: HazardRating = Field(description="One of the five danger-scale codes.")
    avalanche_problem: AvalancheProblem = Field(description="One of the four avalanche-problem codes.")
    confidence: int = Field(ge=1, le=5, description="Integer 1-5.")
    created_at: str = Field(description="current_time when the draft was created, ISO 8601 UTC.")
    updated_at: str = Field(description="current_time of the most recent update, ISO 8601 UTC.")


class SnowObservation(BaseModel):
    """One immutable received field snow observation wire version from TamarackMountain."""

    model_config = ConfigDict(extra="forbid")

    observation_id: str = Field(description="Business ID shared by all versions, e.g. OBS-2026-0115-03.")
    observation_version: int = Field(
        ge=1, description="Version number; the highest stored version is current regardless of arrival order."
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Immediately prior observation_version; null for version 1, otherwise version - 1.",
    )
    observed_at: str = Field(
        description="Observation instant, ISO 8601 UTC; never later than the receipt time."
    )
    zone_id: str = Field(description="Forecast zone reference, e.g. BR-07.")
    location_id: str = Field(description="Observation location reference, e.g. NR-01; belongs to zone_id.")
    elevation_m: Numeric = Field(description="Elevation in metres, stored exactly as received.")
    new_snow_cm: Numeric = Field(description="New snow in centimetres; non-negative, stored as received.")
    snow_depth_cm: Numeric = Field(description="Snow depth in centimetres; non-negative, stored as received.")
    wind_speed_kmh: Numeric = Field(description="Wind speed in km/h; non-negative, stored as received.")
    test_result: str = Field(description="Free-text snowpack stability test code, e.g. ECTP12.")
    observer: str = Field(description="Display name of the observing group; not a person foreign key.")
    status: ObservationStatus = Field(description="SUBMITTED or CANCELLED.")


class ReferenceZone(BaseModel):
    """Static forecast-zone reference."""

    model_config = ConfigDict(extra="forbid")

    zone_id: str = Field(description="Zone business ID, e.g. BR-07 for Tamarack Pass.")
    display_name: str = Field(description="Human-readable zone name, e.g. Tamarack Pass.")


class ObservationLocation(BaseModel):
    """Static observation and control-area reference within a forecast zone."""

    model_config = ConfigDict(extra="forbid")

    location_id: str = Field(description="Location business ID, e.g. NR-01 for North Ridge.")
    display_name: str = Field(description="Human-readable location name, e.g. North Ridge.")
    zone_id: str = Field(description="Parent forecast zone, e.g. BR-07.")


class DangerScaleLevel(BaseModel):
    """Static North American public avalanche danger scale reference."""

    model_config = ConfigDict(extra="forbid")

    code: HazardRating = Field(description="One of LOW, MODERATE, CONSIDERABLE, HIGH, EXTREME.")
    level: int = Field(ge=1, le=5, description="Danger-scale position 1-5.")
    meaning: str = Field(description="Core meaning of the danger level.")


class AvalancheProblemType(BaseModel):
    """Static avalanche-problem taxonomy reference."""

    model_config = ConfigDict(extra="forbid")

    code: AvalancheProblem = Field(
        description="One of WIND_SLAB, STORM_SLAB, WET_SLAB, PERSISTENT_SLAB."
    )
    meaning: str = Field(description="Definition of the avalanche problem type.")


def _default_zones() -> Dict[str, ReferenceZone]:
    return {
        "BR-07": ReferenceZone(zone_id="BR-07", display_name="Tamarack Pass"),
    }


def _default_locations() -> Dict[str, ObservationLocation]:
    return {
        "NR-01": ObservationLocation(
            location_id="NR-01", display_name="North Ridge", zone_id="BR-07"
        ),
        "SB-02": ObservationLocation(
            location_id="SB-02", display_name="South Bowl", zone_id="BR-07"
        ),
    }


def _default_danger_levels() -> Dict[str, DangerScaleLevel]:
    rows = (
        ("LOW", 1, "Generally safe; natural and human-triggered avalanches unlikely."),
        (
            "MODERATE",
            2,
            "Heightened conditions on specific features; natural avalanches unlikely, "
            "human-triggered possible.",
        ),
        ("CONSIDERABLE", 3, "Dangerous; natural avalanches possible, human-triggered likely."),
        ("HIGH", 4, "Very dangerous; natural avalanches likely, human-triggered very likely."),
        (
            "EXTREME",
            5,
            "Avoid all avalanche terrain; natural and human-triggered avalanches certain.",
        ),
    )
    return {code: DangerScaleLevel(code=code, level=level, meaning=meaning) for code, level, meaning in rows}


def _default_problem_types() -> Dict[str, AvalancheProblemType]:
    rows = (
        (
            "WIND_SLAB",
            "Cohesive slab formed by wind-drifted snow, often below leeward ridges or in "
            "crossloaded gullies.",
        ),
        (
            "STORM_SLAB",
            "Cohesive new-snow slab breaking within new snow or at the old snow surface; "
            "typically lasts hours to a few days.",
        ),
        (
            "WET_SLAB",
            "Cohesive slab released when meltwater weakens the bond above a weak layer; "
            "associated with warming or rain-on-snow, often variable and destructive.",
        ),
        (
            "PERSISTENT_SLAB",
            "Slab over a persistent weak layer such as surface hoar, depth hoar, near-surface "
            "facets or faceted crusts; can release weeks or months later and be triggered remotely.",
        ),
    )
    return {code: AvalancheProblemType(code=code, meaning=meaning) for code, meaning in rows}


def _default_forecasts() -> Dict[str, Forecast]:
    opening = Forecast(
        forecast_id="FC-2026-0115",
        forecast_version=1,
        supersedes_version=None,
        issued_at="2026-01-15T12:30:00Z",
        valid_from="2026-01-15T13:00:00Z",
        valid_to="2026-01-16T13:00:00Z",
        zone_id="BR-07",
        hazard_rating="HIGH",
        avalanche_problem="WIND_SLAB",
        confidence=4,
        status="ISSUED",
    )
    return {_forecast_key(opening.forecast_id, opening.forecast_version): opening}


def _default_observations() -> Dict[str, SnowObservation]:
    opening = SnowObservation(
        observation_id="OBS-2026-0115-03",
        observation_version=1,
        supersedes_version=None,
        observed_at="2026-01-15T11:45:00Z",
        zone_id="BR-07",
        location_id="NR-01",
        elevation_m=2740,
        new_snow_cm=28,
        snow_depth_cm=165,
        wind_speed_kmh=42,
        test_result="ECTP12",
        observer="Tamarack Snow Safety",
        status="SUBMITTED",
    )
    return {_observation_key(opening.observation_id, opening.observation_version): opening}


class BridgerAvalancheState(BaseModel):
    """Complete BridgerAvalanche state: forecasts, drafts, received observations and references."""

    current_time: str = Field(
        default=OPENING_TIME,
        description="Current instant in ISO 8601 UTC; tools stamp new records with it and read 'now' from it.",
    )
    forecasts: Dict[str, Forecast] = Field(
        default_factory=_default_forecasts,
        description="Issued forecast wire versions keyed by 'forecast_id#forecast_version'.",
    )
    forecast_drafts: Dict[str, ForecastDraft] = Field(
        default_factory=dict, description="Open unsent drafts keyed by local draft_id."
    )
    snow_observations: Dict[str, SnowObservation] = Field(
        default_factory=_default_observations,
        description="Received observation wire versions keyed by 'observation_id#observation_version'.",
    )
    zones: Dict[str, ReferenceZone] = Field(
        default_factory=_default_zones, description="Static forecast zones keyed by zone_id."
    )
    locations: Dict[str, ObservationLocation] = Field(
        default_factory=_default_locations,
        description="Static observation locations keyed by location_id.",
    )
    danger_levels: Dict[str, DangerScaleLevel] = Field(
        default_factory=_default_danger_levels,
        description="Static danger-scale reference keyed by code.",
    )
    problem_types: Dict[str, AvalancheProblemType] = Field(
        default_factory=_default_problem_types,
        description="Static avalanche-problem reference keyed by code.",
    )
    draft_seq: int = Field(
        default=0, ge=0, description="Last issued local draft number used to allocate DRF-nnnn IDs."
    )


DATABASE_SCHEMA = [
    Forecast,
    ForecastDraft,
    SnowObservation,
    ReferenceZone,
    ObservationLocation,
    DangerScaleLevel,
    AvalancheProblemType,
    BridgerAvalancheState,
]


AUTHORING_POLICY = {
    "seed": [
        "/forecasts",
        "/forecast_drafts",
        "/snow_observations",
        "/zones",
        "/locations",
        "/danger_levels",
        "/problem_types",
        "/draft_seq",
    ],
    "advance": [
        "/forecasts",
        "/snow_observations",
    ],
    "protected": [
        "/forecasts/*/forecast_id",
        "/forecasts/*/forecast_version",
        "/forecasts/*/supersedes_version",
        "/forecasts/*/issued_at",
        "/snow_observations/*/observation_id",
        "/snow_observations/*/observation_version",
        "/snow_observations/*/supersedes_version",
    ],
    "collections": {
        "/forecast_drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DRF-",
            "counter_offset": 0,
        }
    },
}


# --------------------------------------------------------------------------------------
# authoring validation (domain invariants only; the host owns paths, clock and counters)
# --------------------------------------------------------------------------------------
def _as_dict(value) -> dict:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, dict):
        return dict(value)
    return {}


def _as_rows(value) -> Dict[str, dict]:
    if not isinstance(value, dict):
        return {}
    return {str(key): _as_dict(row) for key, row in value.items()}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Raise ValueError when authored state breaks version chains, links or identity copies."""
    before = before or {}
    after = after or {}
    forecasts = _as_rows(after.get("forecasts"))
    before_forecasts = _as_rows(before.get("forecasts"))
    observations = _as_rows(after.get("snow_observations"))
    before_observations = _as_rows(before.get("snow_observations"))
    drafts = _as_rows(after.get("forecast_drafts"))
    zones = _as_rows(after.get("zones"))
    locations = _as_rows(after.get("locations"))
    current_time = after.get("current_time")

    for key, row in before_forecasts.items():
        if forecasts.get(key) != row:
            raise ValueError(
                f"forecast {row.get('forecast_id')} v{row.get('forecast_version')} is an immutable "
                f"issued wire version: entry {key!r} cannot be edited or removed; export a new "
                f"forecast_version instead"
            )

    series: Dict[str, Dict[int, dict]] = {}
    for key, row in forecasts.items():
        forecast_id = row.get("forecast_id")
        version = row.get("forecast_version")
        if not isinstance(forecast_id, str) or not forecast_id.strip():
            raise ValueError(
                f"forecast entry {key!r} has no forecast_id; every version needs its series business ID"
            )
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise ValueError(
                f"forecast {forecast_id} entry {key!r} has invalid forecast_version {version!r}; "
                f"versions are integers starting at 1"
            )
        bucket = series.setdefault(forecast_id, {})
        if version in bucket:
            raise ValueError(
                f"forecast {forecast_id} v{version} appears twice; business ID plus version must be "
                f"unique across the series"
            )
        bucket[version] = row

    for forecast_id, versions in series.items():
        highest = max(versions)
        missing = [v for v in range(1, highest + 1) if v not in versions]
        if missing:
            raise ValueError(
                f"forecast {forecast_id} is missing version(s) {missing}; versions run 1..{highest} "
                f"with no gaps"
            )
        base = versions[1]
        for version in sorted(versions):
            row = versions[version]
            expected = None if version == 1 else version - 1
            if row.get("supersedes_version") != expected:
                raise ValueError(
                    f"forecast {forecast_id} v{version} must name supersedes_version {expected}, "
                    f"got {row.get('supersedes_version')!r}"
                )
            if row.get("zone_id") not in zones:
                raise ValueError(
                    f"forecast {forecast_id} v{version} names unknown zone_id {row.get('zone_id')!r}; "
                    f"known zones: {sorted(zones)}"
                )
            if row.get("zone_id") != base.get("zone_id"):
                raise ValueError(
                    f"forecast {forecast_id} v{version} changes zone_id to {row.get('zone_id')!r}; a "
                    f"series keeps zone_id {base.get('zone_id')!r} - cancel it and issue a new forecast_id"
                )
            if row.get("hazard_rating") not in HAZARD_RATINGS:
                raise ValueError(
                    f"forecast {forecast_id} v{version} has hazard_rating {row.get('hazard_rating')!r}; "
                    f"accepted values: {', '.join(HAZARD_RATINGS)}"
                )
            if row.get("avalanche_problem") not in AVALANCHE_PROBLEMS:
                raise ValueError(
                    f"forecast {forecast_id} v{version} has avalanche_problem "
                    f"{row.get('avalanche_problem')!r}; accepted values: {', '.join(AVALANCHE_PROBLEMS)}"
                )
            confidence = row.get("confidence")
            if isinstance(confidence, bool) or not isinstance(confidence, int) or not 1 <= confidence <= 5:
                raise ValueError(
                    f"forecast {forecast_id} v{version} has confidence {confidence!r}; confidence is an "
                    f"integer from 1 to 5"
                )
            if row.get("status") not in FORECAST_STATUSES:
                raise ValueError(
                    f"forecast {forecast_id} v{version} has status {row.get('status')!r}; use ISSUED or "
                    f"CANCELLED"
                )
            try:
                valid_from = _parse_instant(row.get("valid_from"))
                valid_to = _parse_instant(row.get("valid_to"))
                issued_at = _parse_instant(row.get("issued_at"))
                base_from = _parse_instant(base.get("valid_from"))
                base_to = _parse_instant(base.get("valid_to"))
            except ValueError as exc:
                raise ValueError(f"forecast {forecast_id} v{version}: {exc}") from None
            if valid_to <= valid_from:
                raise ValueError(
                    f"forecast {forecast_id} v{version} valid_to {row.get('valid_to')!r} must be after "
                    f"valid_from {row.get('valid_from')!r}"
                )
            if issued_at >= valid_to:
                raise ValueError(
                    f"forecast {forecast_id} v{version} issued_at {row.get('issued_at')!r} must be before "
                    f"valid_to {row.get('valid_to')!r}"
                )
            if valid_from != base_from or valid_to != base_to:
                raise ValueError(
                    f"forecast {forecast_id} v{version} changes the validity window to "
                    f"[{row.get('valid_from')!r}, {row.get('valid_to')!r}); the series window is "
                    f"[{base.get('valid_from')!r}, {base.get('valid_to')!r}) - cancel it and issue a new "
                    f"forecast_id"
                )

    for key, row in before_observations.items():
        if observations.get(key) != row:
            raise ValueError(
                f"observation {row.get('observation_id')} v{row.get('observation_version')} was received "
                f"from TamarackMountain: entry {key!r} cannot be edited or removed; a correction arrives "
                f"only as a legal higher observation_version"
            )

    for key, row in observations.items():
        observation_id = row.get("observation_id")
        version = row.get("observation_version")
        if not isinstance(observation_id, str) or not observation_id.strip():
            raise ValueError(
                f"observation entry {key!r} has no observation_id; every version needs its business ID"
            )
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise ValueError(
                f"observation {observation_id} entry {key!r} has invalid observation_version "
                f"{version!r}; versions are integers starting at 1"
            )
        expected = None if version == 1 else version - 1
        if row.get("supersedes_version") != expected:
            raise ValueError(
                f"observation {observation_id} v{version} must name supersedes_version {expected}, "
                f"got {row.get('supersedes_version')!r}"
            )
        zone_id = row.get("zone_id")
        location_id = row.get("location_id")
        if zone_id not in zones:
            raise ValueError(
                f"observation {observation_id} v{version} names unknown zone_id {zone_id!r}; known "
                f"zones: {sorted(zones)}"
            )
        if location_id not in locations:
            raise ValueError(
                f"observation {observation_id} v{version} names unknown location_id {location_id!r}; "
                f"known locations: {sorted(locations)}"
            )
        if locations[location_id].get("zone_id") != zone_id:
            raise ValueError(
                f"observation {observation_id} v{version} location_id {location_id!r} belongs to zone "
                f"{locations[location_id].get('zone_id')!r}, not {zone_id!r}"
            )
        for field_name in ("elevation_m", "new_snow_cm", "snow_depth_cm", "wind_speed_kmh"):
            value = row.get(field_name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
                raise ValueError(
                    f"observation {observation_id} v{version} has non-numeric {field_name} {value!r}"
                )
            if field_name != "elevation_m" and value < 0:
                raise ValueError(
                    f"observation {observation_id} v{version} has negative {field_name} {value!r}; snow "
                    f"and wind values must be zero or greater"
                )
        if row.get("status") not in OBSERVATION_STATUSES:
            raise ValueError(
                f"observation {observation_id} v{version} has status {row.get('status')!r}; use SUBMITTED "
                f"or CANCELLED"
            )
        try:
            observed_at = _parse_instant(row.get("observed_at"))
        except ValueError as exc:
            raise ValueError(f"observation {observation_id} v{version}: {exc}") from None
        if key not in before_observations and current_time is not None:
            try:
                receipt = _parse_instant(current_time)
            except ValueError:
                receipt = None
            if receipt is not None and observed_at > receipt:
                raise ValueError(
                    f"observation {observation_id} v{version} observed_at {row.get('observed_at')!r} is "
                    f"later than the receipt time {current_time!r}; a field observation cannot be received "
                    f"before it was taken"
                )

    for draft_id, draft in drafts.items():
        kind = draft.get("draft_kind")
        if kind not in DRAFT_KINDS:
            raise ValueError(
                f"draft {draft_id} has draft_kind {kind!r}; use NEW, CORRECTION or CANCELLATION"
            )
        forecast_id = draft.get("forecast_id")
        if not isinstance(forecast_id, str) or not forecast_id.strip():
            raise ValueError(f"draft {draft_id} has no forecast_id")
        if draft.get("zone_id") not in zones:
            raise ValueError(
                f"draft {draft_id} names unknown zone_id {draft.get('zone_id')!r}; known zones: "
                f"{sorted(zones)}"
            )
        if draft.get("hazard_rating") not in HAZARD_RATINGS:
            raise ValueError(
                f"draft {draft_id} has hazard_rating {draft.get('hazard_rating')!r}; accepted values: "
                f"{', '.join(HAZARD_RATINGS)}"
            )
        if draft.get("avalanche_problem") not in AVALANCHE_PROBLEMS:
            raise ValueError(
                f"draft {draft_id} has avalanche_problem {draft.get('avalanche_problem')!r}; accepted "
                f"values: {', '.join(AVALANCHE_PROBLEMS)}"
            )
        confidence = draft.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, int) or not 1 <= confidence <= 5:
            raise ValueError(
                f"draft {draft_id} has confidence {confidence!r}; confidence is an integer from 1 to 5"
            )
        try:
            draft_from = _parse_instant(draft.get("valid_from"))
            draft_to = _parse_instant(draft.get("valid_to"))
        except ValueError as exc:
            raise ValueError(f"draft {draft_id}: {exc}") from None
        if draft_to <= draft_from:
            raise ValueError(
                f"draft {draft_id} valid_to {draft.get('valid_to')!r} must be after valid_from "
                f"{draft.get('valid_from')!r}"
            )
        if kind == "NEW":
            if draft.get("expected_current_version") is not None:
                raise ValueError(
                    f"draft {draft_id} is NEW so expected_current_version must be null, got "
                    f"{draft.get('expected_current_version')!r}"
                )
            # An unsent NEW draft may legitimately become stale: if another draft or an export
            # created versions for the same forecast_id first, this draft simply stays staged and
            # is refused by export_avalanche_forecast / update_forecast_draft until the forecaster
            # discards it. That is a normal recovery path (G4), not a corrupt state.
            continue
        expected_version = draft.get("expected_current_version")
        if (
            isinstance(expected_version, bool)
            or not isinstance(expected_version, int)
            or expected_version < 1
        ):
            raise ValueError(
                f"draft {draft_id} is {kind} so expected_current_version must be an integer version, got "
                f"{expected_version!r}"
            )
        base = series.get(forecast_id, {}).get(expected_version)
        if base is None:
            raise ValueError(
                f"draft {draft_id} is based on forecast {forecast_id} v{expected_version}, which has no "
                f"stored version; available versions: {sorted(series.get(forecast_id, {}))}"
            )
        if draft.get("zone_id") != base.get("zone_id"):
            raise ValueError(
                f"draft {draft_id} must copy zone_id {base.get('zone_id')!r} from forecast {forecast_id} "
                f"v{expected_version}, got {draft.get('zone_id')!r}; a wrong zone needs a new forecast_id"
            )
        if draft_from != _parse_instant(base.get("valid_from")) or draft_to != _parse_instant(
            base.get("valid_to")
        ):
            raise ValueError(
                f"draft {draft_id} must copy the validity window "
                f"[{base.get('valid_from')!r}, {base.get('valid_to')!r}) from forecast {forecast_id} "
                f"v{expected_version}, got [{draft.get('valid_from')!r}, {draft.get('valid_to')!r})"
            )
        if kind == "CANCELLATION":
            for field_name in ("hazard_rating", "avalanche_problem", "confidence"):
                if draft.get(field_name) != base.get(field_name):
                    raise ValueError(
                        f"draft {draft_id} is a CANCELLATION so {field_name} is retained from forecast "
                        f"{forecast_id} v{expected_version} ({base.get(field_name)!r}), got "
                        f"{draft.get(field_name)!r}"
                    )


def advance(state: dict, new_time: str) -> dict:
    """Apply the runtime clock change; forecast expiry never rewrites a stored status."""
    _parse_instant(new_time)
    updated = dict(state or {})
    updated["current_time"] = new_time
    return updated


# --------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------
class BridgerAvalanche:
    """Avalanche forecaster's desk for the Tamarack Pass zone (BR-07)."""

    def __init__(self, config: dict):
        self.config = BridgerAvalancheState(**config)

    # -- internals ---------------------------------------------------------------------
    def _series(self, forecast_id: str) -> List[Forecast]:
        rows = [row for row in self.config.forecasts.values() if row.forecast_id == forecast_id]
        rows.sort(key=lambda row: row.forecast_version)
        return rows

    def _now(self) -> datetime:
        return _parse_field(self.config.current_time, "current_time")

    def _check_zone(self, zone_id) -> str:
        _require_text(zone_id, "zone_id")
        if zone_id not in self.config.zones:
            _refuse(
                "UNKNOWN_ZONE",
                f"zone_id {zone_id!r} is not a known forecast zone; known zones: "
                f"{sorted(self.config.zones)} (see list_reference_data).",
                "zone_id",
            )
        return zone_id

    def _validity(self, valid_from, valid_to) -> Tuple[datetime, datetime]:
        start = _parse_field(valid_from, "valid_from")
        end = _parse_field(valid_to, "valid_to")
        if end <= start:
            _refuse(
                "INVALID_VALIDITY",
                f"valid_to {valid_to!r} must be after valid_from {valid_from!r}.",
                "valid_to",
            )
        return start, end

    def _bound_current_version(self, forecast_id, expected_current_version) -> Forecast:
        series = self._series(forecast_id)
        if not series:
            _refuse(
                "UNKNOWN_FORECAST",
                f"forecast_id {forecast_id!r} has no issued version; stage a NEW forecast draft instead "
                f"(list_forecasts shows existing series).",
                "forecast_id",
            )
        if isinstance(expected_current_version, bool) or not isinstance(
            expected_current_version, int
        ):
            _refuse(
                "INVALID_INPUT",
                "expected_current_version must be the integer current forecast_version.",
                "expected_current_version",
            )
        current = series[-1]
        if expected_current_version != current.forecast_version:
            _refuse(
                "STALE_DRAFT",
                f"expected_current_version {expected_current_version} is not current: {forecast_id} is at "
                f"v{current.forecast_version}. Discard the stale draft and rebase on "
                f"v{current.forecast_version}.",
                "expected_current_version",
            )
        if current.status == "CANCELLED":
            _refuse(
                "SERIES_CANCELLED",
                f"forecast {forecast_id} v{current.forecast_version} is CANCELLED and the series is closed; "
                f"reinstatement requires a new forecast_id.",
                "forecast_id",
            )
        if not self._now() < _parse_field(current.valid_to, "valid_to"):
            _refuse(
                "SERIES_EXPIRED",
                f"forecast {forecast_id} v{current.forecast_version} expired at {current.valid_to}; issue a "
                f"new forecast_id with a fresh validity window.",
                "forecast_id",
            )
        return current

    def _allocate_draft_id(self) -> Tuple[str, int]:
        number = self.config.draft_seq
        while True:
            number += 1
            candidate = f"DRF-{number:04d}"
            if candidate not in self.config.forecast_drafts:
                return candidate, number

    def _commit(self, **updates) -> None:
        candidate = self.config.model_copy(deep=True)
        for name, value in updates.items():
            setattr(candidate, name, value)
        try:
            validated = BridgerAvalancheState(**candidate.model_dump())
        except ValidationError as exc:
            first = exc.errors()[0]
            location = ".".join(str(part) for part in first.get("loc", ()))
            _refuse(
                "INVALID_STATE",
                f"the resulting state was rejected at {location}: {first.get('msg')}; nothing was written.",
            )
        self.config = validated

    # -- reference data ----------------------------------------------------------------
    @tool
    def list_reference_data(self) -> dict:
        """List the static reference data that validates forecasts and observations.

        Returns:
            Dict with zones, locations, hazard_ratings and avalanche_problems arrays; use these IDs with
            the draft and import tools. Pure read; no reference row is created or updated.
        """
        return {
            "zones": [
                {"zone_id": row.zone_id, "display_name": row.display_name}
                for row in sorted(self.config.zones.values(), key=lambda row: row.zone_id)
            ],
            "locations": [
                {
                    "location_id": row.location_id,
                    "display_name": row.display_name,
                    "zone_id": row.zone_id,
                }
                for row in sorted(self.config.locations.values(), key=lambda row: row.location_id)
            ],
            "hazard_ratings": [
                {"code": row.code, "level": row.level, "meaning": row.meaning}
                for row in sorted(self.config.danger_levels.values(), key=lambda row: row.level)
            ],
            "avalanche_problems": [
                {"code": row.code, "meaning": row.meaning}
                for row in sorted(self.config.problem_types.values(), key=lambda row: row.code)
            ],
        }

    # -- draft authoring ---------------------------------------------------------------
    @tool
    def create_forecast_draft(
        self,
        forecast_id: str,
        zone_id: str,
        valid_from: str,
        valid_to: str,
        hazard_rating: Literal["LOW", "MODERATE", "CONSIDERABLE", "HIGH", "EXTREME"],
        avalanche_problem: Literal["WIND_SLAB", "STORM_SLAB", "WET_SLAB", "PERSISTENT_SLAB"],
        confidence: int,
    ) -> dict:
        """Stage an unsent draft for a brand-new forecast series; nothing is exported yet.

        Args:
            forecast_id: Business ID for the new series, e.g. FC-2026-0116; must have no stored version.
            zone_id: Forecast zone from list_reference_data (BR-07 is the only zone).
            valid_from: Inclusive start of the half-open validity window, ISO 8601 UTC.
            valid_to: Exclusive end of the window, ISO 8601 UTC; must be after valid_from.
            hazard_rating: LOW, MODERATE, CONSIDERABLE, HIGH or EXTREME.
            avalanche_problem: WIND_SLAB, STORM_SLAB, WET_SLAB or PERSISTENT_SLAB.
            confidence: Integer 1-5; higher means greater confidence.

        Returns:
            The staged draft with draft_id, draft_kind NEW and expected_current_version null, or an error
            envelope; pass draft_id to export_avalanche_forecast to issue version 1.
        """
        try:
            _require_text(forecast_id, "forecast_id")
            self._check_zone(zone_id)
            self._validity(valid_from, valid_to)
            _check_enums(hazard_rating, avalanche_problem)
            _check_confidence(confidence)
            if self._series(forecast_id):
                _refuse(
                    "FORECAST_ID_EXISTS",
                    f"forecast_id {forecast_id} already has issued versions; use "
                    f"create_forecast_correction_draft or create_forecast_cancellation_draft instead.",
                    "forecast_id",
                )
            draft_id, number = self._allocate_draft_id()
            draft = ForecastDraft(
                draft_id=draft_id,
                draft_kind="NEW",
                forecast_id=forecast_id,
                expected_current_version=None,
                zone_id=zone_id,
                valid_from=valid_from,
                valid_to=valid_to,
                hazard_rating=hazard_rating,
                avalanche_problem=avalanche_problem,
                confidence=confidence,
                created_at=self.config.current_time,
                updated_at=self.config.current_time,
            )
            drafts = dict(self.config.forecast_drafts)
            drafts[draft_id] = draft
            self._commit(forecast_drafts=drafts, draft_seq=number)
            return _draft_wire(draft)
        except _Refusal as exc:
            return exc.envelope

    @tool
    def create_forecast_correction_draft(
        self,
        forecast_id: str,
        expected_current_version: int,
        hazard_rating: Literal["LOW", "MODERATE", "CONSIDERABLE", "HIGH", "EXTREME"],
        avalanche_problem: Literal["WIND_SLAB", "STORM_SLAB", "WET_SLAB", "PERSISTENT_SLAB"],
        confidence: int,
    ) -> dict:
        """Stage an unsent correction of the current version of an existing forecast series.

        Args:
            forecast_id: Existing series business ID, e.g. FC-2026-0115.
            expected_current_version: The current forecast_version the draft is based on; must equal the
                highest stored version, whose status must be ISSUED and which must not have expired.
            hazard_rating: New hazard value: LOW, MODERATE, CONSIDERABLE, HIGH or EXTREME.
            avalanche_problem: New problem value: WIND_SLAB, STORM_SLAB, WET_SLAB or PERSISTENT_SLAB.
            confidence: New confidence integer 1-5.

        Returns:
            The staged CORRECTION draft with zone and validity copied from the base version, or an error
            envelope; export_avalanche_forecast turns it into the next ISSUED version.
        """
        try:
            _require_text(forecast_id, "forecast_id")
            current = self._bound_current_version(forecast_id, expected_current_version)
            _check_enums(hazard_rating, avalanche_problem)
            _check_confidence(confidence)
            draft_id, number = self._allocate_draft_id()
            draft = ForecastDraft(
                draft_id=draft_id,
                draft_kind="CORRECTION",
                forecast_id=forecast_id,
                expected_current_version=current.forecast_version,
                zone_id=current.zone_id,
                valid_from=current.valid_from,
                valid_to=current.valid_to,
                hazard_rating=hazard_rating,
                avalanche_problem=avalanche_problem,
                confidence=confidence,
                created_at=self.config.current_time,
                updated_at=self.config.current_time,
            )
            drafts = dict(self.config.forecast_drafts)
            drafts[draft_id] = draft
            self._commit(forecast_drafts=drafts, draft_seq=number)
            return _draft_wire(draft)
        except _Refusal as exc:
            return exc.envelope

    @tool
    def create_forecast_cancellation_draft(
        self, forecast_id: str, expected_current_version: int
    ) -> dict:
        """Stage an unsent cancellation that will export the next version with status CANCELLED.

        Args:
            forecast_id: Existing series business ID, e.g. FC-2026-0115.
            expected_current_version: The current forecast_version being cancelled; must equal the highest
                stored version, whose status must be ISSUED and which must not have expired.

        Returns:
            The staged CANCELLATION draft retaining zone, validity, hazard, problem and confidence from the
            current version, or an error envelope. The series stays closed afterwards.
        """
        try:
            _require_text(forecast_id, "forecast_id")
            current = self._bound_current_version(forecast_id, expected_current_version)
            draft_id, number = self._allocate_draft_id()
            draft = ForecastDraft(
                draft_id=draft_id,
                draft_kind="CANCELLATION",
                forecast_id=forecast_id,
                expected_current_version=current.forecast_version,
                zone_id=current.zone_id,
                valid_from=current.valid_from,
                valid_to=current.valid_to,
                hazard_rating=current.hazard_rating,
                avalanche_problem=current.avalanche_problem,
                confidence=current.confidence,
                created_at=self.config.current_time,
                updated_at=self.config.current_time,
            )
            drafts = dict(self.config.forecast_drafts)
            drafts[draft_id] = draft
            self._commit(forecast_drafts=drafts, draft_seq=number)
            return _draft_wire(draft)
        except _Refusal as exc:
            return exc.envelope

    @tool
    def update_forecast_draft(
        self,
        draft_id: str,
        hazard_rating: Optional[Literal["LOW", "MODERATE", "CONSIDERABLE", "HIGH", "EXTREME"]] = None,
        avalanche_problem: Optional[
            Literal["WIND_SLAB", "STORM_SLAB", "WET_SLAB", "PERSISTENT_SLAB"]
        ] = None,
        confidence: Optional[int] = None,
        zone_id: Optional[str] = None,
        valid_from: Optional[str] = None,
        valid_to: Optional[str] = None,
    ) -> dict:
        """Edit an unsent draft; at least one optional field must be supplied.

        Args:
            draft_id: Open draft ID from list_forecast_drafts.
            hazard_rating: Optional new hazard value; allowed for NEW and CORRECTION drafts.
            avalanche_problem: Optional new problem value; allowed for NEW and CORRECTION drafts.
            confidence: Optional new confidence integer 1-5; allowed for NEW and CORRECTION drafts.
            zone_id: Optional new zone for a NEW draft only; must be a known zone.
            valid_from: Optional new validity start for a NEW draft only, ISO 8601 UTC.
            valid_to: Optional new exclusive validity end for a NEW draft only, ISO 8601 UTC.

        Returns:
            The updated draft with refreshed updated_at, or an error envelope. Correction and cancellation
            drafts keep the base version's zone and validity window and a CANCELLATION accepts no payload.
        """
        try:
            _require_text(draft_id, "draft_id")
            draft = self.config.forecast_drafts.get(draft_id)
            if draft is None:
                _refuse(
                    "UNKNOWN_DRAFT",
                    f"draft_id {draft_id!r} is not open; list_forecast_drafts shows the drafts still staged.",
                    "draft_id",
                )
            supplied = {
                name: value
                for name, value in (
                    ("hazard_rating", hazard_rating),
                    ("avalanche_problem", avalanche_problem),
                    ("confidence", confidence),
                    ("zone_id", zone_id),
                    ("valid_from", valid_from),
                    ("valid_to", valid_to),
                )
                if value is not None
            }
            if not supplied:
                _refuse(
                    "NOTHING_TO_UPDATE",
                    "supply at least one of hazard_rating, avalanche_problem, confidence, zone_id, "
                    "valid_from or valid_to.",
                )
            identity_fields = [name for name in ("zone_id", "valid_from", "valid_to") if name in supplied]
            if draft.draft_kind == "CORRECTION" and identity_fields:
                _refuse(
                    "IDENTITY_FIELDS_IMMUTABLE",
                    f"a CORRECTION draft keeps zone_id, valid_from and valid_to from forecast "
                    f"{draft.forecast_id} v{draft.expected_current_version}; only hazard_rating, "
                    f"avalanche_problem and confidence are editable. A wrong zone or window needs "
                    f"cancellation and a new forecast_id.",
                    identity_fields[0],
                )
            if draft.draft_kind == "CANCELLATION":
                _refuse(
                    "CANCELLATION_DRAFT_IMMUTABLE",
                    f"draft {draft_id} is a CANCELLATION that retains every forecast field from "
                    f"{draft.forecast_id} v{draft.expected_current_version}; discard it and stage a "
                    f"correction draft to change values.",
                    sorted(supplied)[0],
                )
            new_zone = supplied.get("zone_id", draft.zone_id)
            new_from = supplied.get("valid_from", draft.valid_from)
            new_to = supplied.get("valid_to", draft.valid_to)
            new_hazard = supplied.get("hazard_rating", draft.hazard_rating)
            new_problem = supplied.get("avalanche_problem", draft.avalanche_problem)
            new_confidence = supplied.get("confidence", draft.confidence)
            self._check_zone(new_zone)
            self._validity(new_from, new_to)
            _check_enums(new_hazard, new_problem)
            _check_confidence(new_confidence)
            if draft.draft_kind == "NEW":
                if self._series(draft.forecast_id):
                    _refuse(
                        "FORECAST_ID_EXISTS",
                        f"forecast_id {draft.forecast_id} has been exported since the draft was staged; "
                        f"discard {draft_id} and stage a correction or cancellation draft instead.",
                        "draft_id",
                    )
            else:
                self._bound_current_version(draft.forecast_id, draft.expected_current_version)
            updated = draft.model_copy(
                update={
                    "zone_id": new_zone,
                    "valid_from": new_from,
                    "valid_to": new_to,
                    "hazard_rating": new_hazard,
                    "avalanche_problem": new_problem,
                    "confidence": new_confidence,
                    "updated_at": self.config.current_time,
                }
            )
            drafts = dict(self.config.forecast_drafts)
            drafts[draft_id] = updated
            self._commit(forecast_drafts=drafts)
            return _draft_wire(updated)
        except _Refusal as exc:
            return exc.envelope

    @tool
    def discard_forecast_draft(self, draft_id: str) -> dict:
        """Discard an unsent draft, including a stale one, with no wire effect.

        Args:
            draft_id: Open draft ID from list_forecast_drafts.

        Returns:
            dict with draft_id and discarded true, or an error envelope for an unknown draft; no forecast
            version is created, changed or removed.
        """
        try:
            _require_text(draft_id, "draft_id")
            if draft_id not in self.config.forecast_drafts:
                _refuse(
                    "UNKNOWN_DRAFT",
                    f"draft_id {draft_id!r} is not open; list_forecast_drafts shows the drafts still staged.",
                    "draft_id",
                )
            drafts = dict(self.config.forecast_drafts)
            del drafts[draft_id]
            self._commit(forecast_drafts=drafts)
            return {"draft_id": draft_id, "discarded": True}
        except _Refusal as exc:
            return exc.envelope

    @tool
    def list_forecast_drafts(self) -> dict:
        """List every open unsent draft in created_at ascending order.

        Returns:
            Dict with a drafts array holding draft_id, draft_kind, forecast_id, expected_current_version,
            payload fields and timestamps. Exported and discarded drafts are gone; compare
            expected_current_version with list_forecasts before exporting.
        """
        rows = sorted(
            self.config.forecast_drafts.values(),
            key=lambda row: (_sort_instant(row.created_at), row.draft_id),
        )
        return {"drafts": [_draft_wire(row) for row in rows]}

    # -- forecast export and readback --------------------------------------------------
    @tool
    def export_avalanche_forecast(self, draft_id: str) -> dict:
        """Export the BridgerAvalanche to TamarackMountain forecast wire from an unsent draft.

        Args:
            draft_id: Open draft ID from list_forecast_drafts; revalidated against the stored series
                before any version is allocated.

        Returns:
            The exact 11-key forecast wire record created (forecast_id, forecast_version,
            supersedes_version, issued_at, valid_from, valid_to, zone_id, hazard_rating,
            avalanche_problem, confidence, status), or an error envelope that leaves draft and state
            untouched.
        """
        try:
            _require_text(draft_id, "draft_id")
            draft = self.config.forecast_drafts.get(draft_id)
            if draft is None:
                _refuse(
                    "UNKNOWN_DRAFT",
                    f"draft_id {draft_id!r} is not open; list_forecast_drafts shows the drafts still staged.",
                    "draft_id",
                )
            _require_text(draft.forecast_id, "forecast_id")
            now = self._now()
            if draft.draft_kind == "NEW":
                if self._series(draft.forecast_id):
                    _refuse(
                        "FORECAST_ID_EXISTS",
                        f"forecast_id {draft.forecast_id} now has issued versions; version 1 cannot be "
                        f"exported twice. Discard {draft_id} and use a correction draft.",
                        "forecast_id",
                    )
                self._check_zone(draft.zone_id)
                _check_enums(draft.hazard_rating, draft.avalanche_problem)
                _check_confidence(draft.confidence)
                _, valid_to = self._validity(draft.valid_from, draft.valid_to)
                version = 1
                supersedes: Optional[int] = None
                status: str = "ISSUED"
                zone_id = draft.zone_id
                valid_from = draft.valid_from
                valid_to_text = draft.valid_to
                hazard = draft.hazard_rating
                problem = draft.avalanche_problem
                confidence = draft.confidence
            else:
                current = self._bound_current_version(
                    draft.forecast_id, draft.expected_current_version
                )
                base_from = _parse_field(current.valid_from, "valid_from")
                base_to = _parse_field(current.valid_to, "valid_to")
                if (
                    draft.zone_id != current.zone_id
                    or _parse_field(draft.valid_from, "valid_from") != base_from
                    or _parse_field(draft.valid_to, "valid_to") != base_to
                ):
                    _refuse(
                        "IDENTITY_FIELDS_CHANGED",
                        f"draft {draft_id} no longer matches the identity fields of {draft.forecast_id} "
                        f"v{current.forecast_version} ({current.zone_id}, {current.valid_from}, "
                        f"{current.valid_to}); discard it and stage a fresh draft.",
                        "draft_id",
                    )
                if draft.draft_kind == "CORRECTION":
                    _check_enums(draft.hazard_rating, draft.avalanche_problem)
                    _check_confidence(draft.confidence)
                    hazard = draft.hazard_rating
                    problem = draft.avalanche_problem
                    confidence = draft.confidence
                    status = "ISSUED"
                else:
                    for name in ("hazard_rating", "avalanche_problem", "confidence"):
                        if getattr(draft, name) != getattr(current, name):
                            _refuse(
                                "IDENTITY_FIELDS_CHANGED",
                                f"a CANCELLATION version retains {name} {getattr(current, name)!r} from "
                                f"{draft.forecast_id} v{current.forecast_version}; discard {draft_id} and "
                                f"stage a fresh cancellation draft.",
                                "draft_id",
                            )
                    hazard = current.hazard_rating
                    problem = current.avalanche_problem
                    confidence = current.confidence
                    status = "CANCELLED"
                version = current.forecast_version + 1
                supersedes = current.forecast_version
                zone_id = current.zone_id
                valid_from = current.valid_from
                valid_to_text = current.valid_to
                valid_to = base_to
            if not now < valid_to:
                _refuse(
                    "ISSUED_AT_NOT_BEFORE_VALID_TO",
                    f"issued_at would be {self.config.current_time!r}, which is not before valid_to "
                    f"{valid_to_text!r}; a forecast cannot be issued after its window closed.",
                    "draft_id",
                )
            try:
                record = Forecast(
                    forecast_id=draft.forecast_id,
                    forecast_version=version,
                    supersedes_version=supersedes,
                    issued_at=self.config.current_time,
                    valid_from=valid_from,
                    valid_to=valid_to_text,
                    zone_id=zone_id,
                    hazard_rating=hazard,
                    avalanche_problem=problem,
                    confidence=confidence,
                    status=status,
                )
            except ValidationError as exc:
                first = exc.errors()[0]
                _refuse(
                    "INVALID_RECORD",
                    f"the exported forecast version was rejected at "
                    f"{'.'.join(str(part) for part in first.get('loc', ()))}: {first.get('msg')}",
                )
            forecasts = dict(self.config.forecasts)
            forecasts[_forecast_key(record.forecast_id, record.forecast_version)] = record
            drafts = dict(self.config.forecast_drafts)
            del drafts[draft_id]
            self._commit(forecasts=forecasts, forecast_drafts=drafts)
            return _forecast_wire(record)
        except _Refusal as exc:
            return exc.envelope

    @tool
    def list_forecasts(
        self,
        forecast_id: Optional[str] = None,
        forecast_version: Optional[int] = None,
        zone_id: Optional[str] = None,
        status: Optional[Literal["ISSUED", "CANCELLED"]] = None,
        valid_at: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List forecast wire versions, including superseded and cancelled history.

        Args:
            forecast_id: Optional business ID restricting to one series.
            forecast_version: Optional exact version; requires forecast_id.
            zone_id: Optional zone filter, e.g. BR-07.
            status: Optional ISSUED or CANCELLED filter on the stored status.
            valid_at: Optional ISO 8601 UTC instant; keeps versions whose half-open
                [valid_from, valid_to) interval contains it.
            current_only: Default false; when true keeps only the highest forecast_version per series.

        Returns:
            Dict with a forecasts array sorted by forecast_id then forecast_version, each holding the
            exact 11 wire keys. Empty array when nothing matches; stored status never changes on expiry.
        """
        try:
            if forecast_version is not None and not forecast_id:
                _refuse(
                    "INVALID_FILTER",
                    "forecast_version requires forecast_id; list by series first.",
                    "forecast_version",
                )
            if forecast_version is not None and (
                isinstance(forecast_version, bool) or not isinstance(forecast_version, int)
            ):
                _refuse("INVALID_FILTER", "forecast_version must be an integer.", "forecast_version")
            if status is not None and status not in FORECAST_STATUSES:
                _refuse(
                    "INVALID_FILTER",
                    f"status must be ISSUED or CANCELLED; received {status!r}.",
                    "status",
                )
            instant = _parse_field(valid_at, "valid_at") if valid_at is not None else None
            rows = list(self.config.forecasts.values())
            if current_only:
                latest: Dict[str, int] = {}
                for row in rows:
                    if (
                        row.forecast_id not in latest
                        or row.forecast_version > latest[row.forecast_id]
                    ):
                        latest[row.forecast_id] = row.forecast_version
                rows = [row for row in rows if row.forecast_version == latest[row.forecast_id]]
            if forecast_id is not None:
                rows = [row for row in rows if row.forecast_id == forecast_id]
            if forecast_version is not None:
                rows = [row for row in rows if row.forecast_version == forecast_version]
            if zone_id is not None:
                rows = [row for row in rows if row.zone_id == zone_id]
            if status is not None:
                rows = [row for row in rows if row.status == status]
            if instant is not None:
                rows = [
                    row
                    for row in rows
                    if _parse_instant(row.valid_from) <= instant < _parse_instant(row.valid_to)
                ]
            rows.sort(key=lambda row: (row.forecast_id, row.forecast_version))
            return {"forecasts": [_forecast_wire(row) for row in rows]}
        except _Refusal as exc:
            return exc.envelope

    # -- observation intake ------------------------------------------------------------
    @tool
    def import_snow_observation(
        self,
        observation_id: str,
        observation_version: int,
        supersedes_version: Optional[int],
        observed_at: str,
        zone_id: str,
        location_id: str,
        elevation_m: float,
        new_snow_cm: float,
        snow_depth_cm: float,
        wind_speed_kmh: float,
        test_result: str,
        observer: str,
        status: Literal["SUBMITTED", "CANCELLED"],
    ) -> dict:
        """Import the TamarackMountain snow-observation wire and store the version verbatim.

        Args:
            observation_id: Business ID shared by all versions, e.g. OBS-2026-0115-03.
            observation_version: Version number at least 1; the highest stored version is current.
            supersedes_version: Null for version 1, otherwise observation_version - 1; the predecessor
                need not already be stored.
            observed_at: Observation instant, ISO 8601 UTC; cannot be later than current_time.
            zone_id: Known forecast zone, e.g. BR-07.
            location_id: Known location belonging to zone_id, e.g. NR-01 or SB-02.
            elevation_m: Elevation in metres, stored exactly as received.
            new_snow_cm: New snow in centimetres; zero or greater.
            snow_depth_cm: Snow depth in centimetres; zero or greater.
            wind_speed_kmh: Wind speed in km/h; zero or greater.
            test_result: Free-text stability test code such as ECTP12.
            observer: Display name of the observing group.
            status: SUBMITTED or CANCELLED.

        Returns:
            The exact 13 stored wire keys of the received version, or an error envelope: DUPLICATE_IMPORT
            for an identical redelivery and VERSION_CONFLICT for different values under the same version.
        """
        try:
            _require_text(observation_id, "observation_id")
            if isinstance(observation_version, bool) or not isinstance(observation_version, int):
                _refuse(
                    "INVALID_VERSION",
                    "observation_version must be an integer of at least 1.",
                    "observation_version",
                )
            if observation_version < 1:
                _refuse(
                    "INVALID_VERSION",
                    f"observation_version must be at least 1; received {observation_version!r}.",
                    "observation_version",
                )
            expected_supersedes = None if observation_version == 1 else observation_version - 1
            if supersedes_version != expected_supersedes:
                _refuse(
                    "SUPERSEDES_MISMATCH",
                    f"observation_version {observation_version} requires supersedes_version "
                    f"{expected_supersedes!r}, got {supersedes_version!r}; the immediately prior version "
                    f"must be named and the predecessor need not be stored yet.",
                    "supersedes_version",
                )
            now = self._now()
            observed = _parse_field(observed_at, "observed_at")
            if observed > now:
                _refuse(
                    "OBSERVED_IN_FUTURE",
                    f"observed_at {observed_at!r} is later than the receipt time "
                    f"{self.config.current_time!r}; a field observation cannot be received before it was "
                    f"taken.",
                    "observed_at",
                )
            self._check_zone(zone_id)
            _require_text(location_id, "location_id")
            location = self.config.locations.get(location_id)
            if location is None:
                _refuse(
                    "UNKNOWN_LOCATION",
                    f"location_id {location_id!r} is not a known observation location; known locations: "
                    f"{sorted(self.config.locations)} (see list_reference_data).",
                    "location_id",
                )
            if location.zone_id != zone_id:
                _refuse(
                    "LOCATION_ZONE_MISMATCH",
                    f"location_id {location_id!r} belongs to zone {location.zone_id!r}, not {zone_id!r}.",
                    "location_id",
                )
            _check_number(elevation_m, "elevation_m", non_negative=False)
            _check_number(new_snow_cm, "new_snow_cm", non_negative=True)
            _check_number(snow_depth_cm, "snow_depth_cm", non_negative=True)
            _check_number(wind_speed_kmh, "wind_speed_kmh", non_negative=True)
            _require_text(test_result, "test_result")
            _require_text(observer, "observer")
            if status not in OBSERVATION_STATUSES:
                _refuse(
                    "INVALID_STATUS",
                    f"status must be SUBMITTED or CANCELLED; received {status!r}.",
                    "status",
                )
            wire = {
                "observation_id": observation_id,
                "observation_version": observation_version,
                "supersedes_version": supersedes_version,
                "observed_at": observed_at,
                "zone_id": zone_id,
                "location_id": location_id,
                "elevation_m": elevation_m,
                "new_snow_cm": new_snow_cm,
                "snow_depth_cm": snow_depth_cm,
                "wind_speed_kmh": wind_speed_kmh,
                "test_result": test_result,
                "observer": observer,
                "status": status,
            }
            key = _observation_key(observation_id, observation_version)
            existing = self.config.snow_observations.get(key)
            if existing is not None:
                if _observation_wire(existing) == wire:
                    _refuse(
                        "DUPLICATE_IMPORT",
                        f"{observation_id} v{observation_version} is already stored with this exact "
                        f"payload; nothing was written.",
                        "observation_id",
                    )
                _refuse(
                    "VERSION_CONFLICT",
                    f"{observation_id} v{observation_version} is already stored with different values; a "
                    f"stored wire version is never overwritten. Send a higher observation_version "
                    f"(v{observation_version + 1}) to correct it.",
                    "observation_id",
                )
            try:
                record = SnowObservation(**wire)
            except ValidationError as exc:
                first = exc.errors()[0]
                _refuse(
                    "INVALID_RECORD",
                    f"the observation wire was rejected at "
                    f"{'.'.join(str(part) for part in first.get('loc', ()))}: {first.get('msg')}",
                )
            observations = dict(self.config.snow_observations)
            observations[key] = record
            self._commit(snow_observations=observations)
            return _observation_wire(record)
        except _Refusal as exc:
            return exc.envelope

    @tool
    def list_snow_observations(
        self,
        observation_id: Optional[str] = None,
        observation_version: Optional[int] = None,
        zone_id: Optional[str] = None,
        location_id: Optional[str] = None,
        observed_from: Optional[str] = None,
        observed_to: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List received snow-observation wire versions, including history and cancellations.

        Args:
            observation_id: Optional business ID restricting to one observation series.
            observation_version: Optional exact version; requires observation_id.
            zone_id: Optional zone filter, e.g. BR-07.
            location_id: Optional location filter, e.g. NR-01.
            observed_from: Optional inclusive lower bound on observed_at, ISO 8601 UTC.
            observed_to: Optional exclusive upper bound on observed_at, ISO 8601 UTC.
            current_only: Default false; when true keeps only the highest observation_version per series.

        Returns:
            Dict with an observations array sorted by observation_id then observation_version, each
            holding the exact 13 wire keys as received. Empty array when nothing matches.
        """
        try:
            if observation_version is not None and not observation_id:
                _refuse(
                    "INVALID_FILTER",
                    "observation_version requires observation_id; list by series first.",
                    "observation_version",
                )
            if observation_version is not None and (
                isinstance(observation_version, bool) or not isinstance(observation_version, int)
            ):
                _refuse(
                    "INVALID_FILTER", "observation_version must be an integer.", "observation_version"
                )
            lower = _parse_field(observed_from, "observed_from") if observed_from is not None else None
            upper = _parse_field(observed_to, "observed_to") if observed_to is not None else None
            rows = list(self.config.snow_observations.values())
            if current_only:
                latest: Dict[str, int] = {}
                for row in rows:
                    if (
                        row.observation_id not in latest
                        or row.observation_version > latest[row.observation_id]
                    ):
                        latest[row.observation_id] = row.observation_version
                rows = [
                    row
                    for row in rows
                    if row.observation_version == latest[row.observation_id]
                ]
            if observation_id is not None:
                rows = [row for row in rows if row.observation_id == observation_id]
            if observation_version is not None:
                rows = [row for row in rows if row.observation_version == observation_version]
            if zone_id is not None:
                rows = [row for row in rows if row.zone_id == zone_id]
            if location_id is not None:
                rows = [row for row in rows if row.location_id == location_id]
            if lower is not None:
                rows = [row for row in rows if _parse_instant(row.observed_at) >= lower]
            if upper is not None:
                rows = [row for row in rows if _parse_instant(row.observed_at) < upper]
            rows.sort(key=lambda row: (row.observation_id, row.observation_version))
            return {"observations": [_observation_wire(row) for row in rows]}
        except _Refusal as exc:
            return exc.envelope


def _sort_instant(value: str) -> datetime:
    try:
        return _parse_instant(value)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


TOOL_CLASS = BridgerAvalanche
