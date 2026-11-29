"""CommuteCheck: the regional travel-demand analyst's versioned travel-time registry.

Publishes numbered, immutable travel-time profile versions from a named Madison
neighborhood to a named workplace anchor for a named weekday departure window,
with whole minutes per shared mode code, and serves the public read an adviser cites.
"""

from __future__ import annotations

import math
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


TIMEZONE = "America/Chicago"
MODE_CODES: List[str] = ["walk", "bus", "bike", "drive"]
DAY_TYPES: List[str] = ["weekday", "saturday", "sunday"]
COVERAGE_STATES: List[str] = ["modeled", "no_service", "area_not_covered"]
WITHDRAWAL_REASON_CODES: List[str] = [
    "wrong_anchor",
    "wrong_window",
    "duplicate_publication",
    "bad_source_basis",
]
PROFILE_STATUSES: List[str] = ["published", "superseded", "withdrawn"]
MINUTE_MINIMUM = 1
MINUTE_MAXIMUM = 240
ROUNDING_RULE = "nearest whole minute; floor of 1 for a routed mode"
PROFILE_REFERENCE_FORMAT = "TTP-2026-NNNN"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"

AUTHORING_POLICY = {
    "seed": ["/neighborhoods", "/anchors", "/profile_versions"],
    "advance": [],
    "protected": ["/current_time", "/profile_seq", "/windows"],
    "collections": {
        "/neighborhoods": {"key": "neighborhood_name"},
        "/anchors": {"key": "anchor_name"},
        "/profile_versions": {
            "key": "profile_version_reference",
            "counter": "/profile_seq",
            "counter_prefix": "TTP-2026-",
            "counter_offset": 0,
        },
    },
}


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class Neighborhood(BaseModel):
    neighborhood_name: str = Field(
        description="Exact unique origin name; spelling is the shared key, never normalized."
    )
    in_service: bool = Field(
        default=True, description="True allows new publications for this origin."
    )
    transit_service_note: str = Field(
        description="Weekday bus-service basis for the neighborhood."
    )
    created_at: str = Field(description="UTC instant the neighborhood was registered.")
    updated_at: str = Field(description="UTC instant of the last note or service-flag update.")


class DestinationAnchor(BaseModel):
    anchor_name: str = Field(
        description="Exact unique workplace-anchor name; spelling is the shared key."
    )
    latitude: float = Field(description="WGS84 latitude used only for modeling.")
    longitude: float = Field(description="WGS84 longitude used only for modeling.")
    timezone: str = Field(default=TIMEZONE, description="Anchor time zone.")
    in_service: bool = Field(
        default=True, description="True allows new publications for this anchor."
    )
    created_at: str = Field(description="UTC instant the anchor was registered.")
    updated_at: str = Field(description="UTC instant of the last coordinate or service-flag update.")


class DepartureWindow(BaseModel):
    window_code: str = Field(description="Catalogue key such as WEEKDAY_0745.")
    day_type: Literal["weekday", "saturday", "sunday"] = Field(
        description="Day type the window belongs to."
    )
    start_local: str = Field(description="Local America/Chicago window start in HH:MM form.")
    end_local: str = Field(description="Local America/Chicago window end in HH:MM form.")
    timezone: str = Field(default=TIMEZONE, description="Window time zone.")
    representative_departure_local: str = Field(
        description="Local departure instant at which the typical figure is modeled."
    )
    status: Literal["active", "retired"] = Field(
        description="Active windows may receive publications."
    )


class ModeEstimate(BaseModel):
    mode_code: Literal["walk", "bus", "bike", "drive"] = Field(
        description="One of the shared mode codes."
    )
    minutes: Optional[int] = Field(
        default=None,
        description="Whole minutes 1-240 when modeled; null when not covered, never 0.",
    )
    coverage_state: Literal["modeled", "no_service", "area_not_covered"] = Field(
        description="Coverage state for this mode."
    )
    note: Optional[str] = Field(
        default=None, description="Short explanation required for a not-covered mode."
    )


class TravelTimeProfileVersion(BaseModel):
    profile_version_reference: str = Field(
        description="Opaque member-minted reference such as TTP-2026-0003."
    )
    origin_neighborhood_name: str = Field(
        description="Exact registered neighborhood spelling copied into the identity."
    )
    destination_anchor_name: str = Field(
        description="Exact registered workplace-anchor spelling copied into the identity."
    )
    departure_window_code: str = Field(description="Catalogue window code.")
    day_type: Literal["weekday", "saturday", "sunday"] = Field(
        description="Day type copied from the window's catalogue entry."
    )
    version_number: int = Field(ge=1, description="Monotonic version number per identity.")
    profile_status: Literal["published", "superseded", "withdrawn"] = Field(
        description="Publication state of this version."
    )
    published_at: str = Field(description="UTC instant of publication.")
    supersedes_version_number: Optional[int] = Field(
        default=None, description="Version number this publication replaces."
    )
    superseded_by_version_number: Optional[int] = Field(
        default=None, description="Version number that replaced this one."
    )
    correction_reason: Optional[str] = Field(
        default=None, description="Analyst's stated correction reason."
    )
    withdrawal_reason_code: Optional[
        Literal["wrong_anchor", "wrong_window", "duplicate_publication", "bad_source_basis"]
    ] = Field(default=None, description="Reason code when withdrawn.")
    withdrawn_at: Optional[str] = Field(
        default=None, description="UTC instant the version was withdrawn."
    )
    basis_note: str = Field(description="How the typical figure was modeled.")
    coverage_note: str = Field(description="Coverage statement returned with every read.")
    missing_window_note: Optional[str] = Field(
        default=None, description="Which windows or modes are not modeled."
    )
    mode_estimates: List[ModeEstimate] = Field(
        description="Exactly one estimate per shared mode code, in walk, bus, bike, drive order."
    )


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------


def _seed_neighborhoods() -> Dict[str, Neighborhood]:
    note = "Weekday Metro service modeled; no weekend or holiday service."
    rows = [
        Neighborhood(
            neighborhood_name="Marquette",
            in_service=True,
            transit_service_note=note,
            created_at=OPENING_INSTANT,
            updated_at=OPENING_INSTANT,
        ),
        Neighborhood(
            neighborhood_name="Wingra",
            in_service=True,
            transit_service_note=note,
            created_at=OPENING_INSTANT,
            updated_at=OPENING_INSTANT,
        ),
    ]
    return {row.neighborhood_name: row for row in rows}


def _seed_anchors() -> Dict[str, DestinationAnchor]:
    row = DestinationAnchor(
        anchor_name="Capitol Square, 22 E. Mifflin Street",
        latitude=43.0746,
        longitude=-89.3844,
        timezone=TIMEZONE,
        in_service=True,
        created_at=OPENING_INSTANT,
        updated_at=OPENING_INSTANT,
    )
    return {row.anchor_name: row}


def _seed_windows() -> Dict[str, DepartureWindow]:
    rows = [
        DepartureWindow(
            window_code="WEEKDAY_0745",
            day_type="weekday",
            start_local="07:45",
            end_local="08:15",
            timezone=TIMEZONE,
            representative_departure_local="07:45",
            status="active",
        ),
        DepartureWindow(
            window_code="WEEKDAY_1200",
            day_type="weekday",
            start_local="12:00",
            end_local="12:30",
            timezone=TIMEZONE,
            representative_departure_local="12:00",
            status="active",
        ),
        DepartureWindow(
            window_code="WEEKDAY_1715",
            day_type="weekday",
            start_local="17:15",
            end_local="17:45",
            timezone=TIMEZONE,
            representative_departure_local="17:15",
            status="active",
        ),
    ]
    return {row.window_code: row for row in rows}


def _estimate(mode: str, minutes: Optional[int], state: str = "modeled",
              note: Optional[str] = None) -> ModeEstimate:
    return ModeEstimate(mode_code=mode, minutes=minutes, coverage_state=state, note=note)


def _seed_profiles() -> Dict[str, TravelTimeProfileVersion]:
    anchor = "Capitol Square, 22 E. Mifflin Street"
    coverage_note = (
        "weekday Metro service modeled at 07:45 local; no weekend or holiday service modeled"
    )
    basis_note = (
        "weekday Metro service and street network, modeled at 07:45 local; "
        "typical figure, not a promise about a single morning"
    )
    rows = [
        TravelTimeProfileVersion(
            profile_version_reference="TTP-2026-0001",
            origin_neighborhood_name="Marquette",
            destination_anchor_name=anchor,
            departure_window_code="WEEKDAY_0745",
            day_type="weekday",
            version_number=1,
            profile_status="published",
            published_at=OPENING_INSTANT,
            basis_note=basis_note,
            coverage_note=coverage_note,
            missing_window_note=None,
            mode_estimates=[
                _estimate("walk", 28),
                _estimate("bus", 12),
                _estimate("bike", 9),
                _estimate("drive", 7),
            ],
        ),
        TravelTimeProfileVersion(
            profile_version_reference="TTP-2026-0002",
            origin_neighborhood_name="Wingra",
            destination_anchor_name=anchor,
            departure_window_code="WEEKDAY_0745",
            day_type="weekday",
            version_number=1,
            profile_status="published",
            published_at=OPENING_INSTANT,
            basis_note=basis_note,
            coverage_note=coverage_note,
            missing_window_note=None,
            mode_estimates=[
                _estimate("walk", 45),
                _estimate("bus", 20),
                _estimate("bike", 14),
                _estimate("drive", 10),
            ],
        ),
    ]
    return {row.profile_version_reference: row for row in rows}


class MainModel(BaseModel):
    current_time: str = Field(
        default=OPENING_INSTANT,
        description="Current instant in ISO 8601 form; tools stamp new records with it.",
    )
    profile_seq: int = Field(
        default=2, ge=0, description="Last issued profile reference number."
    )
    neighborhoods: Dict[str, Neighborhood] = Field(
        default_factory=_seed_neighborhoods,
        description="Registered origin neighborhoods keyed by exact name.",
    )
    anchors: Dict[str, DestinationAnchor] = Field(
        default_factory=_seed_anchors,
        description="Registered workplace anchors keyed by exact name.",
    )
    windows: Dict[str, DepartureWindow] = Field(
        default_factory=_seed_windows,
        description="Closed departure-window catalogue keyed by window code.",
    )
    profile_versions: Dict[str, TravelTimeProfileVersion] = Field(
        default_factory=_seed_profiles,
        description="Immutable profile versions keyed by version reference.",
    )


DATABASE_SCHEMA = [
    Neighborhood,
    DestinationAnchor,
    DepartureWindow,
    ModeEstimate,
    TravelTimeProfileVersion,
    MainModel,
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _version_dict(version: TravelTimeProfileVersion) -> dict:
    return {
        "profile_version_reference": version.profile_version_reference,
        "origin_neighborhood_name": version.origin_neighborhood_name,
        "destination_anchor_name": version.destination_anchor_name,
        "departure_window_code": version.departure_window_code,
        "day_type": version.day_type,
        "version_number": version.version_number,
        "profile_status": version.profile_status,
        "published_at": version.published_at,
        "supersedes_version_number": version.supersedes_version_number,
        "superseded_by_version_number": version.superseded_by_version_number,
        "correction_reason": version.correction_reason,
        "withdrawal_reason_code": version.withdrawal_reason_code,
        "withdrawn_at": version.withdrawn_at,
        "basis_note": version.basis_note,
        "coverage_note": version.coverage_note,
        "missing_window_note": version.missing_window_note,
        "mode_estimates": [estimate.model_dump() for estimate in version.mode_estimates],
    }


def _place_key(name: str) -> str:
    """Punctuation- and whitespace-normalized, case-folded spelling for duplicate checks."""
    return "".join(ch for ch in name.casefold() if ch.isalnum())


def _as_number(value, field: str, low: float, high: float) -> tuple:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, _error(
            "invalid_parameter", f"{field} must be a number between {low} and {high}.", field
        )
    number = float(value)
    if not math.isfinite(number) or number < low or number > high:
        return None, _error(
            "invalid_parameter", f"{field} must be a number between {low} and {high}.", field
        )
    return number, None


class CommuteCheck:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _mint_reference(self) -> tuple:
        used = set(self.config.profile_versions.keys())
        number = self.config.profile_seq
        while True:
            number += 1
            reference = f"TTP-2026-{number:04d}"
            if reference not in used:
                return reference, number

    def _identity_versions(
        self, origin: str, anchor: str, window_code: str
    ) -> List[TravelTimeProfileVersion]:
        rows = [
            version
            for version in self.config.profile_versions.values()
            if version.origin_neighborhood_name == origin
            and version.destination_anchor_name == anchor
            and version.departure_window_code == window_code
        ]
        return sorted(rows, key=lambda v: v.version_number)

    def _published_version(
        self, origin: str, anchor: str, window_code: str
    ) -> Optional[TravelTimeProfileVersion]:
        for version in self._identity_versions(origin, anchor, window_code):
            if version.profile_status == "published":
                return version
        return None

    def _ordered_windows(self) -> List[DepartureWindow]:
        return sorted(
            self.config.windows.values(),
            key=lambda w: (w.start_local, w.window_code),
        )

    def _modeled_windows(self, origin: str, anchor: str) -> List[dict]:
        rows: List[dict] = []
        for window in self._ordered_windows():
            published = self._published_version(origin, anchor, window.window_code)
            if published is not None:
                rows.append(
                    {
                        "window_code": window.window_code,
                        "day_type": window.day_type,
                        "profile_version_reference": published.profile_version_reference,
                        "version_number": published.version_number,
                    }
                )
        return rows

    def _validate_estimates(self, raw) -> tuple:
        if not isinstance(raw, list):
            return None, _error(
                "invalid_parameter",
                "mode_estimates must be an array with one object per mode code walk, bus, bike, drive.",
                "mode_estimates",
            )
        if len(raw) != 4:
            return None, _error(
                "invalid_parameter",
                "mode_estimates must contain exactly four entries, one per mode code walk, bus, bike, drive.",
                "mode_estimates",
            )
        seen: Dict[str, ModeEstimate] = {}
        for item in raw:
            if not isinstance(item, dict):
                return None, _error(
                    "invalid_parameter", "Each mode estimate must be an object.", "mode_estimates"
                )
            code = item.get("mode_code")
            if not isinstance(code, str) or code not in MODE_CODES:
                return None, _error(
                    "unknown_mode_code",
                    "mode_code must be one of walk, bus, bike, drive.",
                    "mode_code",
                )
            if code in seen:
                return None, _error(
                    "duplicate_mode_code",
                    f"mode_code {code} appears more than once in mode_estimates.",
                    "mode_estimates",
                )
            coverage = item.get("coverage_state")
            if not isinstance(coverage, str) or coverage not in COVERAGE_STATES:
                return None, _error(
                    "invalid_coverage_state",
                    "coverage_state must be one of modeled, no_service, area_not_covered.",
                    "coverage_state",
                )
            minutes = item.get("minutes")
            note = item.get("note")
            if coverage == "modeled":
                if isinstance(minutes, bool) or not isinstance(minutes, int):
                    return None, _error(
                        "invalid_minutes",
                        f"minutes for mode {code} must be a whole number between 1 and 240 when coverage_state is modeled.",
                        "minutes",
                    )
                if minutes < MINUTE_MINIMUM or minutes > MINUTE_MAXIMUM:
                    return None, _error(
                        "invalid_minutes",
                        f"minutes for mode {code} must be between 1 and 240.",
                        "minutes",
                    )
                if note is not None and not isinstance(note, str):
                    return None, _error(
                        "invalid_parameter",
                        f"note for mode {code} must be a string or null.",
                        "note",
                    )
            else:
                if minutes is not None:
                    return None, _error(
                        "invalid_minutes",
                        f"minutes for mode {code} must be null when coverage_state is {coverage}.",
                        "minutes",
                    )
                if not isinstance(note, str) or not note.strip():
                    return None, _error(
                        "missing_mode_note",
                        f"A non-blank note is required for mode {code} when coverage_state is {coverage}.",
                        "note",
                    )
            seen[code] = ModeEstimate(
                mode_code=code, minutes=minutes, coverage_state=coverage, note=note
            )
        return [seen[code] for code in MODE_CODES], None

    def _validate_notes(self, basis_note, coverage_note, missing_window_note, estimates) -> tuple:
        if not isinstance(basis_note, str) or not basis_note.strip():
            return None, _error(
                "invalid_parameter", "basis_note must be a non-blank string.", "basis_note"
            )
        if not isinstance(coverage_note, str) or not coverage_note.strip():
            return None, _error(
                "invalid_parameter", "coverage_note must be a non-blank string.", "coverage_note"
            )
        if missing_window_note is not None and not isinstance(missing_window_note, str):
            return None, _error(
                "invalid_parameter",
                "missing_window_note must be a string or null.",
                "missing_window_note",
            )
        any_not_modeled = any(entry.coverage_state != "modeled" for entry in estimates)
        if any_not_modeled:
            if not isinstance(missing_window_note, str) or not missing_window_note.strip():
                return None, _error(
                    "missing_window_note_required",
                    "missing_window_note is required because at least one mode estimate is not modeled.",
                    "missing_window_note",
                )
        else:
            if isinstance(missing_window_note, str) and not missing_window_note.strip():
                missing_window_note = None
        return missing_window_note, None

    def _resolve_origin(self, name) -> tuple:
        if not isinstance(name, str):
            return None, _error(
                "unknown_neighborhood",
                "No neighborhood is registered under that exact name.",
                "origin_neighborhood_name",
            )
        record = self.config.neighborhoods.get(name)
        if record is None:
            return None, _error(
                "unknown_neighborhood",
                "No neighborhood is registered under that exact name.",
                "origin_neighborhood_name",
            )
        return record, None

    def _resolve_anchor(self, name) -> tuple:
        if not isinstance(name, str):
            return None, _error(
                "unknown_anchor",
                "No destination anchor is registered under that exact name.",
                "destination_anchor_name",
            )
        record = self.config.anchors.get(name)
        if record is None:
            return None, _error(
                "unknown_anchor",
                "No destination anchor is registered under that exact name.",
                "destination_anchor_name",
            )
        return record, None

    def _install(self, versions: Dict[str, TravelTimeProfileVersion], seq: int) -> None:
        """Validate the complete candidate state, then install it atomically."""
        candidate = self.config.model_copy(deep=True)
        candidate.profile_versions = versions
        candidate.profile_seq = seq
        MainModel(**candidate.model_dump())
        self.config = candidate

    # -- reference and place upkeep ----------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Returns the closed catalogues a publication or commute read must use.

        Returns:
            dict: timezone, mode_codes in the fixed shared order, day_types, coverage_states,
            withdrawal_reason_codes, departure_windows with day type, local window times,
            representative departure and status, plus minute_minimum, minute_maximum,
            rounding_rule and profile_reference_format.
        """
        return {
            "timezone": TIMEZONE,
            "mode_codes": list(MODE_CODES),
            "day_types": list(DAY_TYPES),
            "coverage_states": list(COVERAGE_STATES),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "departure_windows": [
                {
                    "window_code": window.window_code,
                    "day_type": window.day_type,
                    "start_local": window.start_local,
                    "end_local": window.end_local,
                    "representative_departure_local": window.representative_departure_local,
                    "timezone": window.timezone,
                    "status": window.status,
                }
                for window in self._ordered_windows()
            ],
            "minute_minimum": MINUTE_MINIMUM,
            "minute_maximum": MINUTE_MAXIMUM,
            "rounding_rule": ROUNDING_RULE,
            "profile_reference_format": PROFILE_REFERENCE_FORMAT,
        }

    @tool
    def list_places(
        self,
        kind: Optional[Literal["neighborhood", "anchor", "all"]] = None,
        name_query: Optional[str] = None,
    ) -> dict:
        """Lists registered origin neighborhoods and workplace anchors with exact spellings.

        Args:
            kind: Restricts results to 'neighborhood', 'anchor' or 'all'; defaults to 'all'.
            name_query: Optional case-insensitive substring used only to narrow the list;
                it never normalizes or renames a returned name.

        Returns:
            dict: total and places, each with kind, the exact stored name, in_service and
            either transit_service_note (neighborhood) or coordinates and timezone (anchor).
        """
        if kind is None:
            kind = "all"
        if not isinstance(kind, str) or kind not in ("neighborhood", "anchor", "all"):
            return _error(
                "invalid_parameter",
                "kind must be one of neighborhood, anchor, all.",
                "kind",
            )
        needle = None
        if name_query is not None:
            if not isinstance(name_query, str):
                return _error(
                    "invalid_parameter", "name_query must be a string.", "name_query"
                )
            needle = name_query.casefold()

        places: List[dict] = []
        if kind in ("neighborhood", "all"):
            for name in sorted(self.config.neighborhoods):
                record = self.config.neighborhoods[name]
                if needle is not None and needle not in record.neighborhood_name.casefold():
                    continue
                places.append(
                    {
                        "kind": "neighborhood",
                        "neighborhood_name": record.neighborhood_name,
                        "in_service": record.in_service,
                        "transit_service_note": record.transit_service_note,
                    }
                )
        if kind in ("anchor", "all"):
            for name in sorted(self.config.anchors):
                record = self.config.anchors[name]
                if needle is not None and needle not in record.anchor_name.casefold():
                    continue
                places.append(
                    {
                        "kind": "anchor",
                        "anchor_name": record.anchor_name,
                        "in_service": record.in_service,
                        "latitude": record.latitude,
                        "longitude": record.longitude,
                        "timezone": record.timezone,
                    }
                )
        return {"total": len(places), "places": places}

    @tool
    def register_neighborhood(
        self,
        neighborhood_name: str,
        transit_service_note: str,
    ) -> dict:
        """Registers a new origin neighborhood so its exact spelling can be published against.

        Args:
            neighborhood_name: Exact origin-area name, 1-80 characters of non-blank text,
                stored and returned without normalization.
            transit_service_note: Non-blank weekday bus-service basis for the neighborhood.

        Returns:
            dict: the stored neighborhood record with in_service, transit_service_note,
            created_at and updated_at, or an error object when the spelling is a near duplicate
            of a registered neighborhood.
        """
        if not isinstance(neighborhood_name, str) or not neighborhood_name.strip():
            return _error(
                "invalid_parameter",
                "neighborhood_name must be non-blank text.",
                "neighborhood_name",
            )
        if len(neighborhood_name) > 80:
            return _error(
                "invalid_parameter",
                "neighborhood_name must be at most 80 characters.",
                "neighborhood_name",
            )
        if not isinstance(transit_service_note, str) or not transit_service_note.strip():
            return _error(
                "invalid_parameter",
                "transit_service_note must be non-blank text.",
                "transit_service_note",
            )
        key = _place_key(neighborhood_name)
        for existing in self.config.neighborhoods.values():
            if _place_key(existing.neighborhood_name) == key:
                return _error(
                    "duplicate_place_name",
                    "A neighborhood with a matching spelling is already registered.",
                    "neighborhood_name",
                )
        record = Neighborhood(
            neighborhood_name=neighborhood_name,
            in_service=True,
            transit_service_note=transit_service_note,
            created_at=self.config.current_time,
            updated_at=self.config.current_time,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.neighborhoods[record.neighborhood_name] = record
        MainModel(**candidate.model_dump())
        self.config = candidate
        return record.model_dump()

    @tool
    def update_neighborhood(
        self,
        neighborhood_name: str,
        transit_service_note: Optional[str] = None,
        in_service: Optional[bool] = None,
    ) -> dict:
        """Amends a registered neighborhood's service note or service flag.

        Args:
            neighborhood_name: Exact registered origin name, as returned by list_places.
            transit_service_note: Replacement weekday bus-service note; omitted leaves the
                current note unchanged.
            in_service: False blocks new publications for the origin while existing profile
                versions stay readable; omitted leaves the current flag unchanged.

        Returns:
            dict: the amended neighborhood record with an updated updated_at, or an error object
            when the name does not resolve exactly or no amendment was supplied.
        """
        record, error = self._resolve_origin(neighborhood_name)
        if error is not None:
            return error
        if transit_service_note is None and in_service is None:
            return _error(
                "invalid_parameter",
                "Supply transit_service_note or in_service to amend the neighborhood.",
                None,
            )
        if transit_service_note is not None:
            if not isinstance(transit_service_note, str) or not transit_service_note.strip():
                return _error(
                    "invalid_parameter",
                    "transit_service_note must be non-blank text.",
                    "transit_service_note",
                )
        if in_service is not None and not isinstance(in_service, bool):
            return _error(
                "invalid_parameter", "in_service must be a boolean.", "in_service"
            )
        candidate = self.config.model_copy(deep=True)
        target = candidate.neighborhoods[record.neighborhood_name]
        if transit_service_note is not None:
            target.transit_service_note = transit_service_note
        if in_service is not None:
            target.in_service = in_service
        target.updated_at = self.config.current_time
        MainModel(**candidate.model_dump())
        self.config = candidate
        return self.config.neighborhoods[record.neighborhood_name].model_dump()

    @tool
    def register_destination_anchor(
        self,
        anchor_name: str,
        latitude: float,
        longitude: float,
        timezone: Optional[str] = None,
    ) -> dict:
        """Registers a workplace anchor with its modeling coordinates and exact spelling.

        Args:
            anchor_name: Exact workplace-anchor name, 1-120 characters of non-blank text, e.g.
                'Capitol Square, 22 E. Mifflin Street'; stored and returned unnormalized.
            latitude: WGS84 latitude in decimal degrees, -90 to 90, used only for modeling.
            longitude: WGS84 longitude in decimal degrees, -180 to 180, used only for modeling.
            timezone: Only 'America/Chicago' is accepted; omitted defaults to America/Chicago.

        Returns:
            dict: the stored anchor record with in_service, timezone, created_at and updated_at,
            or an error object for a near-duplicate spelling, bad coordinates or a wrong zone.
        """
        if not isinstance(anchor_name, str) or not anchor_name.strip():
            return _error(
                "invalid_parameter", "anchor_name must be non-blank text.", "anchor_name"
            )
        if len(anchor_name) > 120:
            return _error(
                "invalid_parameter",
                "anchor_name must be at most 120 characters.",
                "anchor_name",
            )
        lat, error = _as_number(latitude, "latitude", -90.0, 90.0)
        if error is not None:
            return error
        lon, error = _as_number(longitude, "longitude", -180.0, 180.0)
        if error is not None:
            return error
        if timezone is None:
            timezone = TIMEZONE
        if not isinstance(timezone, str) or timezone != TIMEZONE:
            return _error(
                "invalid_timezone",
                "Only America/Chicago is accepted as the anchor time zone.",
                "timezone",
            )
        key = _place_key(anchor_name)
        for existing in self.config.anchors.values():
            if _place_key(existing.anchor_name) == key:
                return _error(
                    "duplicate_place_name",
                    "An anchor with a matching spelling is already registered.",
                    "anchor_name",
                )
        record = DestinationAnchor(
            anchor_name=anchor_name,
            latitude=lat,
            longitude=lon,
            timezone=TIMEZONE,
            in_service=True,
            created_at=self.config.current_time,
            updated_at=self.config.current_time,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.anchors[record.anchor_name] = record
        MainModel(**candidate.model_dump())
        self.config = candidate
        return record.model_dump()

    @tool
    def update_destination_anchor(
        self,
        anchor_name: str,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        in_service: Optional[bool] = None,
    ) -> dict:
        """Amends an anchor's modeling coordinates or service flag without changing its spelling.

        Args:
            anchor_name: Exact registered anchor name, as returned by list_places.
            latitude: Replacement WGS84 latitude, -90 to 90; omitted leaves the current value.
            longitude: Replacement WGS84 longitude, -180 to 180; omitted leaves the current value.
            in_service: False blocks new publications for the anchor while existing profile
                versions stay readable; omitted leaves the current flag unchanged.

        Returns:
            dict: the amended anchor record with an updated updated_at, or an error object when the
            name does not resolve exactly, no amendment was supplied or a value is out of range.
        """
        record, error = self._resolve_anchor(anchor_name)
        if error is not None:
            return error
        if latitude is None and longitude is None and in_service is None:
            return _error(
                "invalid_parameter",
                "Supply latitude, longitude or in_service to amend the anchor.",
                None,
            )
        if latitude is not None:
            lat, error = _as_number(latitude, "latitude", -90.0, 90.0)
            if error is not None:
                return error
        else:
            lat = None
        if longitude is not None:
            lon, error = _as_number(longitude, "longitude", -180.0, 180.0)
            if error is not None:
                return error
        else:
            lon = None
        if in_service is not None and not isinstance(in_service, bool):
            return _error("invalid_parameter", "in_service must be a boolean.", "in_service")
        candidate = self.config.model_copy(deep=True)
        target = candidate.anchors[record.anchor_name]
        if lat is not None:
            target.latitude = lat
        if lon is not None:
            target.longitude = lon
        if in_service is not None:
            target.in_service = in_service
        target.updated_at = self.config.current_time
        MainModel(**candidate.model_dump())
        self.config = candidate
        return self.config.anchors[record.anchor_name].model_dump()

    # -- publication -------------------------------------------------------

    def _publishable_identity(
        self, origin_name, anchor_name, window_code
    ) -> tuple:
        origin, error = self._resolve_origin(origin_name)
        if error is not None:
            return None, error
        anchor, error = self._resolve_anchor(anchor_name)
        if error is not None:
            return None, error
        if not isinstance(window_code, str):
            return None, _error(
                "unknown_window_code",
                "No departure window exists under that code; see get_reference_data.",
                "departure_window_code",
            )
        window = self.config.windows.get(window_code)
        if window is None:
            return None, _error(
                "unknown_window_code",
                "No departure window exists under that code; see get_reference_data.",
                "departure_window_code",
            )
        if window.status != "active":
            return None, _error(
                "window_retired",
                "That departure window is retired and cannot receive new publications.",
                "departure_window_code",
            )
        if not origin.in_service:
            return None, _error(
                "place_not_in_service",
                "That neighborhood is not in service, so it cannot receive new publications.",
                "origin_neighborhood_name",
            )
        if not anchor.in_service:
            return None, _error(
                "place_not_in_service",
                "That destination anchor is not in service, so it cannot receive new publications.",
                "destination_anchor_name",
            )
        return (origin, anchor, window), None

    @tool
    def publish_travel_time_profile(
        self,
        origin_neighborhood_name: str,
        destination_anchor_name: str,
        departure_window_code: str,
        mode_estimates: List[Dict[str, Union[str, int, None]]],
        basis_note: str,
        coverage_note: str,
        missing_window_note: Optional[str] = None,
    ) -> dict:
        """Publishes the next travel-time profile version for a neighborhood-to-anchor window.

        Args:
            origin_neighborhood_name: Exact registered neighborhood name, matched without
                normalization, e.g. 'Marquette'.
            destination_anchor_name: Exact registered anchor name, e.g.
                'Capitol Square, 22 E. Mifflin Street'.
            departure_window_code: Active window code from get_reference_data, e.g. WEEKDAY_0745.
            mode_estimates: Four objects, one per mode code walk, bus, bike, drive, each with
                mode_code, minutes (whole integer 1-240, or null when not modeled),
                coverage_state (modeled|no_service|area_not_covered) and note (required when not
                modeled).
            basis_note: Non-blank statement of how the typical figure was modeled.
            coverage_note: Non-blank coverage statement returned with every read.
            missing_window_note: Which windows or modes are not modeled; required when any mode
                estimate is not modeled.

        Returns:
            dict: the complete new version with profile_version_reference, version_number,
            profile_status 'published', published_at and the four mode estimates; the public read
            then serves it. Refused with profile_already_published when a published version exists.
        """
        identity, error = self._publishable_identity(
            origin_neighborhood_name, destination_anchor_name, departure_window_code
        )
        if error is not None:
            return error
        origin, anchor, window = identity
        estimates, error = self._validate_estimates(mode_estimates)
        if error is not None:
            return error
        missing_window_note, error = self._validate_notes(
            basis_note, coverage_note, missing_window_note, estimates
        )
        if error is not None:
            return error
        existing = self._identity_versions(
            origin.neighborhood_name, anchor.anchor_name, window.window_code
        )
        if any(version.profile_status == "published" for version in existing):
            return _error(
                "profile_already_published",
                "This identity already has a published version; use supersede_travel_time_profile to correct its figures.",
                "departure_window_code",
            )
        version_number = max((v.version_number for v in existing), default=0) + 1
        reference, seq = self._mint_reference()
        record = TravelTimeProfileVersion(
            profile_version_reference=reference,
            origin_neighborhood_name=origin.neighborhood_name,
            destination_anchor_name=anchor.anchor_name,
            departure_window_code=window.window_code,
            day_type=window.day_type,
            version_number=version_number,
            profile_status="published",
            published_at=self.config.current_time,
            supersedes_version_number=None,
            superseded_by_version_number=None,
            correction_reason=None,
            withdrawal_reason_code=None,
            withdrawn_at=None,
            basis_note=basis_note,
            coverage_note=coverage_note,
            missing_window_note=missing_window_note,
            mode_estimates=estimates,
        )
        versions = dict(self.config.profile_versions)
        versions[reference] = record
        self._install(versions, seq)
        return _version_dict(record)

    @tool
    def supersede_travel_time_profile(
        self,
        profile_version_reference: str,
        correction_reason: str,
        mode_estimates: List[Dict[str, Union[str, int, None]]],
        basis_note: str,
        coverage_note: str,
        missing_window_note: Optional[str] = None,
    ) -> dict:
        """Corrects a published profile by publishing the next numbered version of that identity.

        Args:
            profile_version_reference: Reference of the currently published version being
                corrected, as returned by read_commute_time or list_profile_versions.
            correction_reason: Non-blank statement of why the figures or notes change.
            mode_estimates: Replacement set of four entries, one per mode code walk, bus, bike,
                drive, each with mode_code, minutes (whole integer 1-240 or null), coverage_state
                and note (required when not modeled).
            basis_note: Replacement non-blank modeling basis note.
            coverage_note: Replacement non-blank coverage statement.
            missing_window_note: Which windows or modes are not modeled; required when any mode
                estimate is not modeled.

        Returns:
            dict: the new version with the next version_number, supersedes_version_number naming
            the cited version and profile_status 'published'; the cited version keeps its figures
            as 'superseded'. Refused when the cited version is not published.
        """
        if not isinstance(profile_version_reference, str):
            return _error(
                "unknown_version",
                "No profile version exists under that reference.",
                "profile_version_reference",
            )
        cited = self.config.profile_versions.get(profile_version_reference)
        if cited is None:
            return _error(
                "unknown_version",
                "No profile version exists under that reference.",
                "profile_version_reference",
            )
        if cited.profile_status != "published":
            return _error(
                "version_not_published",
                "Only a published version can be superseded; publish a fresh version for a withdrawn identity.",
                "profile_version_reference",
            )
        identity, error = self._publishable_identity(
            cited.origin_neighborhood_name,
            cited.destination_anchor_name,
            cited.departure_window_code,
        )
        if error is not None:
            return error
        if not isinstance(correction_reason, str) or not correction_reason.strip():
            return _error(
                "invalid_parameter",
                "correction_reason must be non-blank text.",
                "correction_reason",
            )
        estimates, error = self._validate_estimates(mode_estimates)
        if error is not None:
            return error
        missing_window_note, error = self._validate_notes(
            basis_note, coverage_note, missing_window_note, estimates
        )
        if error is not None:
            return error
        siblings = self._identity_versions(
            cited.origin_neighborhood_name,
            cited.destination_anchor_name,
            cited.departure_window_code,
        )
        version_number = max((v.version_number for v in siblings), default=0) + 1
        reference, seq = self._mint_reference()
        record = TravelTimeProfileVersion(
            profile_version_reference=reference,
            origin_neighborhood_name=cited.origin_neighborhood_name,
            destination_anchor_name=cited.destination_anchor_name,
            departure_window_code=cited.departure_window_code,
            day_type=cited.day_type,
            version_number=version_number,
            profile_status="published",
            published_at=self.config.current_time,
            supersedes_version_number=cited.version_number,
            superseded_by_version_number=None,
            correction_reason=correction_reason,
            withdrawal_reason_code=None,
            withdrawn_at=None,
            basis_note=basis_note,
            coverage_note=coverage_note,
            missing_window_note=missing_window_note,
            mode_estimates=estimates,
        )
        versions = dict(self.config.profile_versions)
        versions[reference] = record
        updated_cited = cited.model_copy(
            update={
                "profile_status": "superseded",
                "superseded_by_version_number": version_number,
            }
        )
        versions[cited.profile_version_reference] = updated_cited
        self._install(versions, seq)
        return _version_dict(record)

    @tool
    def withdraw_profile_version(
        self,
        profile_version_reference: str,
        withdrawal_reason_code: str,
    ) -> dict:
        """Retires one profile version with a reason code so the public read stops serving it.

        Args:
            profile_version_reference: Reference of the version to retire, as returned by
                read_commute_time, get_profile_version or list_profile_versions.
            withdrawal_reason_code: One of wrong_anchor, wrong_window, duplicate_publication,
                bad_source_basis.

        Returns:
            dict: the withdrawn record with its figures intact, profile_status 'withdrawn' and
            withdrawn_at stamped. Withdrawing the published version leaves the identity without a
            published version until a fresh publication mints the next number.
        """
        if not isinstance(profile_version_reference, str):
            return _error(
                "unknown_version",
                "No profile version exists under that reference.",
                "profile_version_reference",
            )
        cited = self.config.profile_versions.get(profile_version_reference)
        if cited is None:
            return _error(
                "unknown_version",
                "No profile version exists under that reference.",
                "profile_version_reference",
            )
        if cited.profile_status == "withdrawn":
            return _error(
                "version_already_withdrawn",
                "This version is already withdrawn.",
                "profile_version_reference",
            )
        if (
            not isinstance(withdrawal_reason_code, str)
            or withdrawal_reason_code not in WITHDRAWAL_REASON_CODES
        ):
            return _error(
                "invalid_withdrawal_reason",
                "withdrawal_reason_code must be one of wrong_anchor, wrong_window, duplicate_publication, bad_source_basis.",
                "withdrawal_reason_code",
            )
        withdrawn = cited.model_copy(
            update={
                "profile_status": "withdrawn",
                "withdrawal_reason_code": withdrawal_reason_code,
                "withdrawn_at": self.config.current_time,
            }
        )
        versions = dict(self.config.profile_versions)
        versions[cited.profile_version_reference] = withdrawn
        self._install(versions, self.config.profile_seq)
        return _version_dict(withdrawn)

    # -- public and audit reads --------------------------------------------

    @tool
    def read_commute_time(
        self,
        origin_neighborhood_name: str,
        destination_anchor_name: str,
        departure_window_code: str,
        day_type: Optional[Literal["weekday", "saturday", "sunday"]] = None,
    ) -> dict:
        """Serves the currently published travel-time profile for one neighborhood-anchor window.

        Args:
            origin_neighborhood_name: Exact registered neighborhood name as the listing
                publisher spells it, e.g. 'Marquette'; matched without normalization.
            destination_anchor_name: Exact workplace-anchor name, e.g.
                'Capitol Square, 22 E. Mifflin Street'.
            departure_window_code: Named window code from get_reference_data, e.g. WEEKDAY_0745;
                free-text times are not accepted.
            day_type: Optional weekday, saturday or sunday check; when supplied it must match the
                window's own day type.

        Returns:
            dict: result 'published_profile' with the exact names, window local times,
            profile_version_reference, version_number, published_at, the four mode estimates and
            the coverage, missing-window and basis notes. A miss returns result
            'window_not_modeled' or 'no_published_profile' with modeled_windows and no minutes.
        """
        origin, error = self._resolve_origin(origin_neighborhood_name)
        if error is not None:
            return error
        anchor, error = self._resolve_anchor(destination_anchor_name)
        if error is not None:
            return error
        if not isinstance(departure_window_code, str):
            return _error(
                "unknown_window_code",
                "No departure window exists under that code; see get_reference_data.",
                "departure_window_code",
            )
        window = self.config.windows.get(departure_window_code)
        if window is None:
            return _error(
                "unknown_window_code",
                "No departure window exists under that code; see get_reference_data.",
                "departure_window_code",
            )
        if day_type is not None:
            if not isinstance(day_type, str) or day_type not in DAY_TYPES:
                return _error(
                    "window_day_type_mismatch",
                    "day_type must be weekday, saturday or sunday and must match the window's own day type.",
                    "day_type",
                )
            if day_type != window.day_type:
                return _error(
                    "window_day_type_mismatch",
                    f"Window {window.window_code} has day_type {window.day_type}; the supplied day_type does not match.",
                    "day_type",
                )
        published = self._published_version(
            origin.neighborhood_name, anchor.anchor_name, window.window_code
        )
        if published is None:
            siblings = self._identity_versions(
                origin.neighborhood_name, anchor.anchor_name, window.window_code
            )
            miss_result = "window_not_modeled" if not siblings else "no_published_profile"
            return {
                "result": miss_result,
                "origin_neighborhood_name": origin.neighborhood_name,
                "destination_anchor_name": anchor.anchor_name,
                "departure_window_code": window.window_code,
                "modeled_windows": self._modeled_windows(
                    origin.neighborhood_name, anchor.anchor_name
                ),
            }
        return {
            "result": "published_profile",
            "origin_neighborhood_name": published.origin_neighborhood_name,
            "destination_anchor_name": published.destination_anchor_name,
            "departure_window_code": published.departure_window_code,
            "day_type": published.day_type,
            "start_local": window.start_local,
            "end_local": window.end_local,
            "representative_departure_local": window.representative_departure_local,
            "timezone": window.timezone,
            "profile_version_reference": published.profile_version_reference,
            "version_number": published.version_number,
            "published_at": published.published_at,
            "mode_estimates": [
                estimate.model_dump() for estimate in published.mode_estimates
            ],
            "coverage_note": published.coverage_note,
            "missing_window_note": published.missing_window_note,
            "basis_note": published.basis_note,
        }

    @tool
    def get_profile_version(self, profile_version_reference: str) -> dict:
        """Reads one exact profile version by reference, including superseded and withdrawn ones.

        Args:
            profile_version_reference: Opaque version reference such as TTP-2026-0003, as cited by
                a consumer or returned by list_profile_versions.

        Returns:
            dict: the full version with its original mode_estimates, profile_status, published_at,
            supersession and withdrawal links and correction reason, plus supersession_chain
            listing the identity's versions in ascending version order.
        """
        if not isinstance(profile_version_reference, str):
            return _error(
                "unknown_version",
                "No profile version exists under that reference.",
                "profile_version_reference",
            )
        version = self.config.profile_versions.get(profile_version_reference)
        if version is None:
            return _error(
                "unknown_version",
                "No profile version exists under that reference.",
                "profile_version_reference",
            )
        payload = _version_dict(version)
        payload["supersession_chain"] = [
            {
                "profile_version_reference": sibling.profile_version_reference,
                "version_number": sibling.version_number,
                "profile_status": sibling.profile_status,
                "published_at": sibling.published_at,
            }
            for sibling in self._identity_versions(
                version.origin_neighborhood_name,
                version.destination_anchor_name,
                version.departure_window_code,
            )
        ]
        return payload

    @tool
    def list_profile_versions(
        self,
        origin_neighborhood_name: Optional[str] = None,
        destination_anchor_name: Optional[str] = None,
        departure_window_code: Optional[str] = None,
        profile_status: Optional[Literal["published", "superseded", "withdrawn"]] = None,
        current_only: Optional[bool] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Lists profile versions newest publication first, with optional exact-match filters.

        Args:
            origin_neighborhood_name: Exact neighborhood name filter; omitted means any origin.
            destination_anchor_name: Exact anchor name filter; omitted means any anchor.
            departure_window_code: Window code filter; omitted means any window.
            profile_status: One of published, superseded, withdrawn; omitted means any status.
            current_only: True restricts rows to published versions; defaults to false.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Number of rows to skip; defaults to 0.

        Returns:
            dict: total, limit, offset and versions, each row carrying the reference, identity
            fields, day_type, version_number, profile_status, published_at, supersession and
            withdrawal links and the four mode estimates.
        """
        if limit is None:
            limit = 50
        if offset is None:
            offset = 0
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
            return _error(
                "invalid_parameter", "limit must be between 1 and 200.", "limit"
            )
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _error(
                "invalid_parameter", "offset must be a whole number of 0 or more.", "offset"
            )
        if current_only is not None and not isinstance(current_only, bool):
            return _error(
                "invalid_parameter", "current_only must be a boolean.", "current_only"
            )
        if profile_status is not None:
            if not isinstance(profile_status, str) or profile_status not in PROFILE_STATUSES:
                return _error(
                    "invalid_parameter",
                    "profile_status must be one of published, superseded, withdrawn.",
                    "profile_status",
                )
        for value, field in (
            (origin_neighborhood_name, "origin_neighborhood_name"),
            (destination_anchor_name, "destination_anchor_name"),
            (departure_window_code, "departure_window_code"),
        ):
            if value is not None and not isinstance(value, str):
                return _error(
                    "invalid_parameter", f"{field} must be a string.", field
                )
        rows = list(self.config.profile_versions.values())
        if origin_neighborhood_name is not None:
            rows = [r for r in rows if r.origin_neighborhood_name == origin_neighborhood_name]
        if destination_anchor_name is not None:
            rows = [r for r in rows if r.destination_anchor_name == destination_anchor_name]
        if departure_window_code is not None:
            rows = [r for r in rows if r.departure_window_code == departure_window_code]
        if profile_status is not None:
            rows = [r for r in rows if r.profile_status == profile_status]
        if current_only:
            rows = [r for r in rows if r.profile_status == "published"]
        rows.sort(
            key=lambda r: (r.published_at, r.version_number, r.profile_version_reference),
            reverse=True,
        )
        total = len(rows)
        page = rows[offset: offset + limit]
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "versions": [_version_dedact(row) for row in page],
        }

    @tool
    def check_window_coverage(
        self,
        origin_neighborhood_name: str,
        destination_anchor_name: str,
    ) -> dict:
        """Lists which departure windows currently have a published profile for one place pair.

        Args:
            origin_neighborhood_name: Exact registered neighborhood name, e.g. 'Wingra'.
            destination_anchor_name: Exact registered anchor name, e.g.
                'Capitol Square, 22 E. Mifflin Street'.

        Returns:
            dict: the pair with coverage_state 'covered' or 'not_covered', modeled_windows each
            with window_code, day_type, local window times and the current version reference and
            number, and unmodeled_windows listing active windows with no published version.
        """
        origin, error = self._resolve_origin(origin_neighborhood_name)
        if error is not None:
            return error
        anchor, error = self._resolve_anchor(destination_anchor_name)
        if error is not None:
            return error
        modeled: List[dict] = []
        unmodeled: List[dict] = []
        for window in self._ordered_windows():
            published = self._published_version(
                origin.neighborhood_name, anchor.anchor_name, window.window_code
            )
            if published is not None:
                modeled.append(
                    {
                        "window_code": window.window_code,
                        "day_type": window.day_type,
                        "start_local": window.start_local,
                        "end_local": window.end_local,
                        "profile_version_reference": published.profile_version_reference,
                        "version_number": published.version_number,
                    }
                )
            elif window.status == "active":
                unmodeled.append(
                    {
                        "window_code": window.window_code,
                        "day_type": window.day_type,
                        "start_local": window.start_local,
                        "end_local": window.end_local,
                    }
                )
        return {
            "origin_neighborhood_name": origin.neighborhood_name,
            "destination_anchor_name": anchor.anchor_name,
            "coverage_state": "covered" if modeled else "not_covered",
            "modeled_windows": modeled,
            "unmodeled_windows": unmodeled,
        }


def _version_dedact(version: TravelTimeProfileVersion) -> dict:
    return _version_dict(version)


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock hook: profiles are day-type based, so no publication changes with time."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot check for Seed and Advance edits."""
    windows = after.get("windows") or {}
    for code, window in windows.items():
        if window.get("window_code") != code:
            raise ValueError(
                f"departure window {code}: window_code must equal its catalogue key "
                f"'{code}', not '{window.get('window_code')}'."
            )

    neighborhoods = after.get("neighborhoods") or {}
    for key, place in neighborhoods.items():
        if place.get("neighborhood_name") != key:
            raise ValueError(
                f"neighborhood {key}: neighborhood_name must equal its registry key "
                f"'{key}', not '{place.get('neighborhood_name')}'."
            )

    anchors = after.get("anchors") or {}
    for key, place in anchors.items():
        if place.get("anchor_name") != key:
            raise ValueError(
                f"anchor {key}: anchor_name must equal its registry key '{key}', "
                f"not '{place.get('anchor_name')}'."
            )

    versions = after.get("profile_versions") or {}
    published: Dict[tuple, int] = {}
    numbers: Dict[tuple, set] = {}
    for key, version in versions.items():
        if version.get("profile_version_reference") != key:
            raise ValueError(
                f"profile version {key}: profile_version_reference must equal its registry key "
                f"'{key}', not '{version.get('profile_version_reference')}'."
            )
        origin = version.get("origin_neighborhood_name")
        anchor = version.get("destination_anchor_name")
        code = version.get("departure_window_code")
        if origin not in neighborhoods:
            raise ValueError(
                f"profile version {key}: origin_neighborhood_name '{origin}' is not a registered "
                "neighborhood; register it with register_neighborhood first."
            )
        if anchor not in anchors:
            raise ValueError(
                f"profile version {key}: destination_anchor_name '{anchor}' is not a registered "
                "anchor; register it with register_destination_anchor first."
            )
        window = windows.get(code)
        if window is None:
            raise ValueError(
                f"profile version {key}: departure_window_code '{code}' is not in the window "
                "catalogue; use a window from get_reference_data."
            )
        if version.get("day_type") != window.get("day_type"):
            raise ValueError(
                f"profile version {key}: day_type '{version.get('day_type')}' must match window "
                f"{code} day_type '{window.get('day_type')}'."
            )
        identity = (origin, anchor, code)
        number = version.get("version_number")
        seen = numbers.setdefault(identity, set())
        if number in seen:
            raise ValueError(
                f"profile version {key}: version_number {number} is already used for identity "
                f"({origin}, {anchor}, {code}); version numbers must be unique per identity."
            )
        seen.add(number)
        status = version.get("profile_status")
        if status == "published":
            if identity in published:
                raise ValueError(
                    f"profile version {key}: identity ({origin}, {anchor}, {code}) already has "
                    f"published version {published[identity]}; only one version may be published."
                )
            published[identity] = number
        elif status == "withdrawn":
            if not version.get("withdrawal_reason_code"):
                raise ValueError(
                    f"profile version {key}: a withdrawn version needs withdrawal_reason_code "
                    "and withdrawn_at."
                )
            if not version.get("withdrawn_at"):
                raise ValueError(
                    f"profile version {key}: a withdrawn version needs withdrawn_at set to the "
                    "instant it was retired."
                )
        estimates = version.get("mode_estimates") or []
        codes = [entry.get("mode_code") for entry in estimates]
        if codes != MODE_CODES:
            raise ValueError(
                f"profile version {key}: mode_estimates must list walk, bus, bike, drive exactly "
                f"once each in that order, not {codes}."
            )
        for entry in estimates:
            state_code = entry.get("coverage_state")
            minutes = entry.get("minutes")
            if state_code == "modeled":
                if not isinstance(minutes, int) or isinstance(minutes, bool) or not (
                    MINUTE_MINIMUM <= minutes <= MINUTE_MAXIMUM
                ):
                    raise ValueError(
                        f"profile version {key}: mode {entry.get('mode_code')} is modeled, so "
                        f"minutes must be an integer 1-240, not {minutes}."
                    )
            else:
                if minutes is not None:
                    raise ValueError(
                        f"profile version {key}: mode {entry.get('mode_code')} has coverage_state "
                        f"'{state_code}', so minutes must be null, not {minutes}."
                    )
                if not (entry.get("note") or "").strip():
                    raise ValueError(
                        f"profile version {key}: mode {entry.get('mode_code')} is not modeled, so "
                        "it needs a short note explaining why."
                    )


TOOL_CLASS = CommuteCheck

