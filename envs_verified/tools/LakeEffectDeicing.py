"""LakeEffectDeicing - contract deicing provider console at Frost Ridge Regional Airport.

Provider-owned per-aircraft Type I / Type IV fluid application records, local draft
workspace, and the versioned deicing-event export edge to FrostRidgeAirport.
"""

import math
from datetime import date, datetime, time as day_time, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError, model_validator

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata is present on the runtime image
    from zoneinfo import ZoneInfo

    _EASTERN_ZONE = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _EASTERN_ZONE = None

PROGRAM_AIRPORT_ID = "FRR-2026"
PROGRAM_TIME_ZONE = "America/New_York"
SEASON_START = "2026-11-01"
SEASON_END = "2027-03-31"
FLUID_TYPES: List[str] = ["Type I", "Type IV"]
OPENING_TIME = "2026-11-16T14:00:00+00:00"


# --------------------------------------------------------------------------- #
# time helpers (state clock only; never the wall clock)
# --------------------------------------------------------------------------- #
def _parse_instant(value) -> Optional[datetime]:
    """Parse a timezone-aware ISO 8601 instant, or return None."""
    if not isinstance(value, str):
        return None
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _positive_number(value) -> Optional[float]:
    """Return a finite decimal gallon quantity greater than zero, or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number) or number <= 0.0:
        return None
    return number


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _to_local(instant: datetime) -> datetime:
    """Convert an aware instant to America/New_York local time."""
    utc_value = instant.astimezone(timezone.utc)
    if _EASTERN_ZONE is not None:
        return utc_value.astimezone(_EASTERN_ZONE)
    year = utc_value.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), day_time(7, 0), tzinfo=timezone.utc)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), day_time(6, 0), tzinfo=timezone.utc)
    offset_hours = -4 if dst_start <= utc_value < dst_end else -5
    return utc_value + timedelta(hours=offset_hours)


def _local_date(instant: datetime) -> date:
    return _to_local(instant).date()


# --------------------------------------------------------------------------- #
# database schema
# --------------------------------------------------------------------------- #
FluidType = Literal["Type I", "Type IV"]
PadCode = Literal["PAD-A", "PAD-B"]
CarrierCode = Literal["CARRIER-NW-07"]
AirportCode = Literal["FRR-2026"]
WireStatus = Literal["SENT", "VOID"]
DraftKind = Literal["NEW", "CORRECTION", "VOID"]


class Airport(BaseModel):
    """Read-only airport reference row and program season."""

    airport_id: AirportCode = Field(default="FRR-2026", description="Fixed airport identifier.")
    name: str = Field(default="Frost Ridge Regional Airport", description="Airport name.")
    time_zone: str = Field(default="America/New_York", description="IANA time zone for local dates.")
    season_start: str = Field(default="2026-11-01", description="Inclusive local season start date.")
    season_end: str = Field(default="2027-03-31", description="Inclusive local season end date.")


class Pad(BaseModel):
    """Read-only deicing pad reference row."""

    pad_id: PadCode = Field(description="Pad code: PAD-A or PAD-B.")
    name: str = Field(description="Pad display name.")


class Carrier(BaseModel):
    """Read-only aircraft carrier reference row."""

    carrier_id: CarrierCode = Field(description="Carrier code.")
    name: str = Field(description="Carrier display name.")


class DeicingEventVersion(BaseModel):
    """Immutable exported snapshot of one fluid application (one wire version)."""

    event_id: str = Field(description="Business event identifier shared by every version.")
    event_version: int = Field(ge=1, description="Consecutive positive snapshot number.")
    airport_id: AirportCode = Field(description="Fixed FRR-2026.")
    pad_id: PadCode = Field(description="Pad where the application occurred; immutable per event_id.")
    carrier_id: CarrierCode = Field(description="Air carrier of the treated aircraft; immutable per event_id.")
    aircraft_tail: str = Field(min_length=1, description="Exact aircraft tail treated; immutable per event_id.")
    fluid_type: FluidType = Field(description="Applied fluid product: Type I or Type IV.")
    fluid_gallons: float = Field(gt=0, description="Decimal gallons of fluid applied; no rounding or conversion.")
    event_started_at: str = Field(description="Timezone-aware instant the application started.")
    event_ended_at: str = Field(description="Timezone-aware instant the application ended.")
    status: WireStatus = Field(description="Wire status of this version: SENT or VOID.")
    supersedes_event_version: Optional[int] = Field(
        default=None, ge=1, description="Immediate predecessor version; null only on version 1."
    )

    @model_validator(mode="after")
    def _check_interval(self) -> "DeicingEventVersion":
        started = _parse_instant(self.event_started_at)
        ended = _parse_instant(self.event_ended_at)
        if started is None:
            raise ValueError("event_started_at must be a timezone-aware ISO 8601 instant")
        if ended is None:
            raise ValueError("event_ended_at must be a timezone-aware ISO 8601 instant")
        if ended <= started:
            raise ValueError("event_ended_at must be later than event_started_at")
        return self


class DeicingEvent(BaseModel):
    """One provider business event with every exported version, oldest first."""

    event_id: str = Field(description="Business event identifier; the key of the event collection.")
    versions: List[DeicingEventVersion] = Field(default_factory=list, description="Exported versions in ascending order.")

    @model_validator(mode="after")
    def _check_versions(self) -> "DeicingEvent":
        if not self.versions:
            raise ValueError("an event must hold at least one exported version")
        ordered = sorted(self.versions, key=lambda item: item.event_version)
        numbers = [item.event_version for item in ordered]
        if numbers != list(range(1, len(ordered) + 1)):
            raise ValueError(
                f"event {self.event_id}: event_version values {numbers} must be consecutive integers starting at 1"
            )
        base = ordered[0]
        if base.status != "SENT":
            raise ValueError(
                f"event {self.event_id} version 1: status is {base.status}; the first wire version must be SENT"
            )
        seen_void = False
        for version in ordered:
            if version.event_id != self.event_id:
                raise ValueError(
                    f"event {self.event_id} version {version.event_version}: event_id field is "
                    f"{version.event_id} but the collection key is {self.event_id}"
                )
            expected_previous = None if version.event_version == 1 else version.event_version - 1
            if version.supersedes_event_version != expected_previous:
                raise ValueError(
                    f"event {self.event_id} version {version.event_version}: supersedes_event_version is "
                    f"{version.supersedes_event_version}; expected {expected_previous}"
                )
            for field_name in (
                "airport_id",
                "pad_id",
                "carrier_id",
                "aircraft_tail",
                "event_started_at",
                "event_ended_at",
            ):
                current_value = getattr(version, field_name)
                base_value = getattr(base, field_name)
                if current_value != base_value:
                    raise ValueError(
                        f"event {self.event_id} version {version.event_version}: {field_name} is {current_value!r} "
                        f"but version 1 has {base_value!r}; void the event_id and create a new one instead"
                    )
            if seen_void:
                raise ValueError(
                    f"event {self.event_id} version {version.event_version}: no version may follow a VOID version"
                )
            if version.status == "VOID":
                seen_void = True
        return self

    def current_version(self) -> Optional[DeicingEventVersion]:
        """Highest non-VOID version, or None when only VOID versions exist."""
        live = [item for item in self.versions if item.status != "VOID"]
        if not live:
            return None
        return max(live, key=lambda item: item.event_version)

    def latest_version(self) -> DeicingEventVersion:
        """Highest numbered version regardless of status."""
        return max(self.versions, key=lambda item: item.event_version)

    def is_terminal(self) -> bool:
        return any(item.status == "VOID" for item in self.versions)


class EventDraft(BaseModel):
    """Local unsent work-in-progress; never exported with status DRAFT."""

    draft_id: str = Field(description="Local draft identifier such as DFT-0001; never exported.")
    draft_kind: DraftKind = Field(description="NEW, CORRECTION or VOID.")
    status: Literal["DRAFT"] = Field(default="DRAFT", description="Always DRAFT locally.")
    target_event_id: Optional[str] = Field(default=None, description="Event being corrected or voided; null for NEW.")
    target_event_version: Optional[int] = Field(
        default=None, ge=1, description="Current non-VOID version at preparation; null for NEW."
    )
    airport_id: AirportCode = Field(default="FRR-2026", description="Fixed FRR-2026.")
    pad_id: Optional[PadCode] = Field(default=None, description="Pad for NEW drafts; null on CORRECTION/VOID.")
    carrier_id: Optional[CarrierCode] = Field(
        default=None, description="Carrier for NEW drafts; null on CORRECTION/VOID."
    )
    aircraft_tail: Optional[str] = Field(default=None, description="Exact tail for NEW drafts; null otherwise.")
    fluid_type: Optional[FluidType] = Field(default=None, description="Proposed fluid product, or null to inherit.")
    fluid_gallons: Optional[float] = Field(default=None, gt=0, description="Proposed gallons, or null to inherit.")
    event_started_at: Optional[str] = Field(default=None, description="Start instant for NEW drafts; null otherwise.")
    event_ended_at: Optional[str] = Field(default=None, description="End instant for NEW drafts; null otherwise.")

    @model_validator(mode="after")
    def _check_kind(self) -> "EventDraft":
        if self.draft_kind == "NEW":
            if self.target_event_id is not None or self.target_event_version is not None:
                raise ValueError("a NEW draft must not carry target_event_id or target_event_version")
            for field_name in (
                "pad_id",
                "carrier_id",
                "aircraft_tail",
                "fluid_type",
                "fluid_gallons",
                "event_started_at",
                "event_ended_at",
            ):
                if getattr(self, field_name) is None:
                    raise ValueError(f"a NEW draft requires {field_name}")
        else:
            if self.target_event_id is None or self.target_event_version is None:
                raise ValueError(f"a {self.draft_kind} draft requires target_event_id and target_event_version")
            for field_name in ("pad_id", "carrier_id", "aircraft_tail", "event_started_at", "event_ended_at"):
                if getattr(self, field_name) is not None:
                    raise ValueError(
                        f"{field_name} is inherited from the target event and must be null on a "
                        f"{self.draft_kind} draft"
                    )
            if self.draft_kind == "VOID" and (self.fluid_type is not None or self.fluid_gallons is not None):
                raise ValueError("a VOID draft must not carry fluid_type or fluid_gallons")
            if self.draft_kind == "CORRECTION" and self.fluid_type is None and self.fluid_gallons is None:
                raise ValueError("a CORRECTION draft must propose fluid_type and/or fluid_gallons")
        if self.aircraft_tail is not None and not self.aircraft_tail:
            raise ValueError("aircraft_tail must be a non-empty string")
        if self.event_started_at is not None or self.event_ended_at is not None:
            started = _parse_instant(self.event_started_at)
            ended = _parse_instant(self.event_ended_at)
            if started is None:
                raise ValueError("event_started_at must be a timezone-aware ISO 8601 instant")
            if ended is None:
                raise ValueError("event_ended_at must be a timezone-aware ISO 8601 instant")
            if ended <= started:
                raise ValueError("event_ended_at must be later than event_started_at")
        return self


def _default_airports() -> Dict[str, Airport]:
    return {PROGRAM_AIRPORT_ID: Airport()}


def _default_pads() -> Dict[str, Pad]:
    return {
        "PAD-A": Pad(pad_id="PAD-A", name="Pad A"),
        "PAD-B": Pad(pad_id="PAD-B", name="Pad B"),
    }


def _default_carriers() -> Dict[str, Carrier]:
    return {"CARRIER-NW-07": Carrier(carrier_id="CARRIER-NW-07", name="Northwind Airways")}


def _default_events() -> Dict[str, DeicingEvent]:
    version = DeicingEventVersion(
        event_id="DE-2026-0006",
        event_version=1,
        airport_id="FRR-2026",
        pad_id="PAD-B",
        carrier_id="CARRIER-NW-07",
        aircraft_tail="N742NW",
        fluid_type="Type I",
        fluid_gallons=38.5,
        event_started_at="2026-11-16T06:10:00-05:00",
        event_ended_at="2026-11-16T06:28:00-05:00",
        status="SENT",
        supersedes_event_version=None,
    )
    return {"DE-2026-0006": DeicingEvent(event_id="DE-2026-0006", versions=[version])}


class MainModel(BaseModel):
    """Complete LakeEffectDeicing state."""

    current_time: str = Field(default=OPENING_TIME, description="Current instant; runtime-owned clock.")
    airports: Dict[str, Airport] = Field(default_factory=_default_airports, description="Airport reference rows.")
    pads: Dict[str, Pad] = Field(default_factory=_default_pads, description="Pad reference rows.")
    carriers: Dict[str, Carrier] = Field(default_factory=_default_carriers, description="Carrier reference rows.")
    events: Dict[str, DeicingEvent] = Field(default_factory=_default_events, description="Provider events by event_id.")
    drafts: Dict[str, EventDraft] = Field(default_factory=dict, description="Local drafts by draft_id.")
    event_seq: int = Field(default=6, ge=0, description="Last issued DE-2026-#### sequence number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued DFT-#### sequence number.")

    @model_validator(mode="after")
    def _check_state(self) -> "MainModel":
        if _parse_instant(self.current_time) is None:
            raise ValueError("current_time must be a timezone-aware ISO 8601 instant")
        for key, event in self.events.items():
            if event.event_id != key:
                raise ValueError(f"events['{key}']: event_id field is {event.event_id!r}, expected {key!r}")
        for key, draft in self.drafts.items():
            if draft.draft_id != key:
                raise ValueError(f"drafts['{key}']: draft_id field is {draft.draft_id!r}, expected {key!r}")
        return self


# --------------------------------------------------------------------------- #
# authoring policy and hook
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": ["/events", "/drafts"],
    "advance": [],
    "protected": ["/current_time", "/airports", "/pads", "/carriers"],
    "collections": {
        "/events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "DE-2026-",
            "counter_offset": 0,
        },
        "/drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DFT-",
            "counter_offset": 0,
        },
    },
}


def _check_event_record(key: str, event: dict) -> None:
    if not isinstance(event, dict):
        raise ValueError(f"event '{key}': expected a record object")
    if event.get("event_id") != key:
        raise ValueError(
            f"event '{key}': event_id field is {event.get('event_id')!r}, expected '{key}'"
        )
    versions = event.get("versions") or []
    if not versions:
        raise ValueError(f"event '{key}': versions must hold at least one exported version")
    ordered = sorted(versions, key=lambda item: item.get("event_version"))
    numbers = [item.get("event_version") for item in ordered]
    if numbers != list(range(1, len(ordered) + 1)):
        raise ValueError(
            f"event '{key}': event_version values {numbers} must be consecutive integers starting at 1"
        )
    base = ordered[0]
    if base.get("status") != "SENT":
        raise ValueError(
            f"event '{key}' version 1: status is {base.get('status')!r}, accepted value is 'SENT'"
        )
    for index, version in enumerate(ordered):
        number = version.get("event_version")
        expected_previous = None if number == 1 else number - 1
        if version.get("supersedes_event_version") != expected_previous:
            raise ValueError(
                f"event '{key}' version {number}: supersedes_event_version is "
                f"{version.get('supersedes_event_version')!r}, expected {expected_previous!r}"
            )
        for field_name in (
            "airport_id",
            "pad_id",
            "carrier_id",
            "aircraft_tail",
            "event_started_at",
            "event_ended_at",
        ):
            if version.get(field_name) != base.get(field_name):
                raise ValueError(
                    f"event '{key}' version {number}: {field_name} is {version.get(field_name)!r} but version 1 "
                    f"holds {base.get(field_name)!r}; a same-ID version must preserve subject, location and "
                    f"original interval - void '{key}' and export a new event_id instead"
                )
        if index and ordered[index - 1].get("status") == "VOID":
            raise ValueError(
                f"event '{key}' version {number}: nothing may follow a VOID version; event_id '{key}' is terminal"
            )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring (no mutation of inputs)."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode {mode!r}")
    events_after = after.get("events") or {}
    drafts_after = after.get("drafts") or {}

    if mode == "advance":
        if events_after != (before.get("events") or {}):
            raise ValueError(
                "advance mode cannot create or change exported deicing events; export through "
                "export_deicing_event instead"
            )
        if drafts_after != (before.get("drafts") or {}):
            raise ValueError(
                "advance mode cannot create or change local drafts; use create_event_draft or "
                "prepare_event_correction/prepare_event_void instead"
            )
        return

    for key, event in events_after.items():
        _check_event_record(key, event)

    successor_count: Dict[str, int] = {}
    for key, draft in drafts_after.items():
        if not isinstance(draft, dict):
            raise ValueError(f"draft '{key}': expected a record object")
        if draft.get("draft_id") != key:
            raise ValueError(f"draft '{key}': draft_id field is {draft.get('draft_id')!r}, expected '{key}'")
        kind = draft.get("draft_kind")
        if kind not in ("NEW", "CORRECTION", "VOID"):
            raise ValueError(f"draft '{key}': draft_kind is {kind!r}, accepted values are 'NEW', 'CORRECTION', 'VOID'")
        if draft.get("status") != "DRAFT":
            raise ValueError(f"draft '{key}': status is {draft.get('status')!r}, accepted value is 'DRAFT'")
        if kind == "NEW":
            if draft.get("target_event_id") is not None:
                raise ValueError(f"draft '{key}': a NEW draft must not carry target_event_id")
            continue
        target = draft.get("target_event_id")
        if target not in events_after:
            raise ValueError(f"draft '{key}': target_event_id {target!r} does not exist in /events")
        ordered = sorted(
            events_after[target].get("versions") or [], key=lambda item: item.get("event_version")
        )
        live = [item.get("event_version") for item in ordered if item.get("status") != "VOID"]
        if any(item.get("status") == "VOID" for item in ordered):
            raise ValueError(
                f"draft '{key}': event '{target}' already has a VOID version and is terminal; no successor draft "
                f"may be created for it"
            )
        current = max(live) if live else None
        if draft.get("target_event_version") != current:
            raise ValueError(
                f"draft '{key}': target_event_version is {draft.get('target_event_version')!r}, expected the "
                f"current non-VOID version {current!r} of event '{target}'"
            )
        successor_count[target] = successor_count.get(target, 0) + 1
        if successor_count[target] > 1:
            raise ValueError(
                f"event '{target}': at most one successor draft may exist, found more than one "
                f"(latest is '{key}'); discard or export the existing draft first"
            )


# --------------------------------------------------------------------------- #
# response helpers
# --------------------------------------------------------------------------- #
def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _wire(version: DeicingEventVersion) -> dict:
    return version.model_dump()


def _state_refusal() -> dict:
    return _refusal(
        "INVALID_STATE",
        "The resulting state failed validation; nothing was written and the previous state is intact.",
    )


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class LakeEffectDeicing:
    """Deicing operations supervisor console for the contract provider at Frost Ridge."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------
    def _commit(self, candidate: MainModel) -> Optional[MainModel]:
        try:
            validated = MainModel.model_validate(candidate.model_dump())
        except ValidationError:
            return None
        self.config = validated
        return validated

    def _next_draft_id(self, candidate: MainModel) -> str:
        sequence = candidate.draft_seq
        while True:
            sequence += 1
            draft_id = f"DFT-{sequence:04d}"
            if draft_id not in candidate.drafts:
                candidate.draft_seq = sequence
                return draft_id

    def _gate_application(
        self,
        candidate: MainModel,
        pad_id: Optional[str],
        carrier_id: Optional[str],
        aircraft_tail: Optional[str],
        fluid_gallons: Optional[float],
        event_started_at: Optional[str],
        event_ended_at: Optional[str],
    ) -> Optional[dict]:
        if pad_id not in candidate.pads:
            return _refusal(
                "UNKNOWN_PAD",
                f"pad_id {pad_id!r} is not a known pad; accepted values are {sorted(candidate.pads)}.",
                "pad_id",
            )
        if carrier_id not in candidate.carriers:
            return _refusal(
                "UNKNOWN_CARRIER",
                f"carrier_id {carrier_id!r} is not a known carrier; accepted values are {sorted(candidate.carriers)}.",
                "carrier_id",
            )
        if not isinstance(aircraft_tail, str) or not aircraft_tail:
            return _refusal(
                "INVALID_AIRCRAFT_TAIL", "aircraft_tail must be a non-empty exact string.", "aircraft_tail"
            )
        gallons = _positive_number(fluid_gallons)
        if gallons is None:
            return _refusal(
                "INVALID_FLUID_GALLONS",
                "fluid_gallons must be a finite JSON number greater than 0 decimal gallons.",
                "fluid_gallons",
            )
        started = _parse_instant(event_started_at)
        if started is None:
            return _refusal(
                "INVALID_TIMESTAMP",
                "event_started_at must be a timezone-aware ISO 8601 instant.",
                "event_started_at",
            )
        ended = _parse_instant(event_ended_at)
        if ended is None:
            return _refusal(
                "INVALID_TIMESTAMP", "event_ended_at must be a timezone-aware ISO 8601 instant.", "event_ended_at"
            )
        if ended <= started:
            return _refusal(
                "INVALID_INTERVAL",
                "event_ended_at must be later than event_started_at.",
                "event_ended_at",
            )
        now = _parse_instant(candidate.current_time)
        if now is None or ended > now:
            return _refusal(
                "EXPORT_NOT_ELIGIBLE",
                f"Event has not ended at current_time ({candidate.current_time}).",
                "event_ended_at",
            )
        airport = candidate.airports.get(PROGRAM_AIRPORT_ID)
        try:
            season_start = date.fromisoformat(airport.season_start) if airport else date.fromisoformat(SEASON_START)
            season_end = date.fromisoformat(airport.season_end) if airport else date.fromisoformat(SEASON_END)
        except ValueError:
            season_start = date.fromisoformat(SEASON_START)
            season_end = date.fromisoformat(SEASON_END)
        for label, instant in (("event_started_at", started), ("event_ended_at", ended)):
            local_day = _local_date(instant)
            if local_day < season_start or local_day > season_end:
                return _refusal(
                    "EXPORT_NOT_ELIGIBLE",
                    f"{label} local date {local_day.isoformat()} is outside the inclusive "
                    f"{season_start.isoformat()}..{season_end.isoformat()} season.",
                    label,
                )
        return None

    # -- tools --------------------------------------------------------------
    @tool
    def create_event_draft(
        self,
        pad_id: Literal["PAD-A", "PAD-B"],
        carrier_id: Literal["CARRIER-NW-07"],
        aircraft_tail: str,
        fluid_type: Literal["Type I", "Type IV"],
        fluid_gallons: float,
        event_started_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        event_ended_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Create a local unsent NEW application draft for one aircraft and one fluid product.

        Captures a single Type I or Type IV application: a two-product treatment needs one
        draft and one export per product. The draft is future-dated if needed; the
        event-ended, season and reference gates are applied only by export_deicing_event.
        Nothing is exported and no event_id or event_version is assigned yet.

        Args:
            pad_id: Deicing pad code from list_reference_data: PAD-A or PAD-B.
            carrier_id: Aircraft operator code from list_reference_data: CARRIER-NW-07.
            aircraft_tail: Exact non-empty aircraft registration treated; not a reference lookup.
            fluid_type: Applied fluid product: Type I or Type IV.
            fluid_gallons: Decimal gallons applied, greater than 0; no dilution or conversion.
            event_started_at: Timezone-aware ISO 8601 instant the application started.
            event_ended_at: Timezone-aware ISO 8601 instant the application ended; later than the start.

        Returns:
            The full DRAFT record including draft_id, draft_kind NEW, status DRAFT and the captured
            application values. Pass draft_id to update_event_draft, discard_event_draft or
            export_deicing_event.
        """
        candidate = self.config.model_copy(deep=True)
        refusal = self._gate_draft_inputs(candidate, pad_id, carrier_id, aircraft_tail, fluid_type, fluid_gallons)
        if refusal is not None:
            return refusal
        started = _parse_instant(event_started_at)
        if started is None:
            return _refusal(
                "INVALID_TIMESTAMP", "event_started_at must be a timezone-aware ISO 8601 instant.", "event_started_at"
            )
        ended = _parse_instant(event_ended_at)
        if ended is None:
            return _refusal(
                "INVALID_TIMESTAMP", "event_ended_at must be a timezone-aware ISO 8601 instant.", "event_ended_at"
            )
        if ended <= started:
            return _refusal(
                "INVALID_INTERVAL", "event_ended_at must be later than event_started_at.", "event_ended_at"
            )
        draft_id = self._next_draft_id(candidate)
        try:
            draft = EventDraft(
                draft_id=draft_id,
                draft_kind="NEW",
                airport_id=PROGRAM_AIRPORT_ID,
                pad_id=pad_id,
                carrier_id=carrier_id,
                aircraft_tail=aircraft_tail,
                fluid_type=fluid_type,
                fluid_gallons=_positive_number(fluid_gallons),
                event_started_at=event_started_at,
                event_ended_at=event_ended_at,
            )
        except ValidationError as exc:
            return _refusal("INVALID_DRAFT", f"The draft cannot be created: {exc.errors()[0]['msg']}")
        candidate.drafts[draft_id] = draft
        committed = self._commit(candidate)
        if committed is None:
            return _state_refusal()
        return committed.drafts[draft_id].model_dump()

    def _gate_draft_inputs(
        self,
        candidate: MainModel,
        pad_id,
        carrier_id,
        aircraft_tail,
        fluid_type,
        fluid_gallons,
    ) -> Optional[dict]:
        if pad_id not in candidate.pads:
            return _refusal(
                "UNKNOWN_PAD",
                f"pad_id {pad_id!r} is not a known pad; accepted values are {sorted(candidate.pads)}.",
                "pad_id",
            )
        if carrier_id not in candidate.carriers:
            return _refusal(
                "UNKNOWN_CARRIER",
                f"carrier_id {carrier_id!r} is not a known carrier; accepted values are {sorted(candidate.carriers)}.",
                "carrier_id",
            )
        if not isinstance(aircraft_tail, str) or not aircraft_tail:
            return _refusal(
                "INVALID_AIRCRAFT_TAIL", "aircraft_tail must be a non-empty exact string.", "aircraft_tail"
            )
        if fluid_type not in FLUID_TYPES:
            return _refusal(
                "INVALID_FLUID_TYPE",
                f"fluid_type {fluid_type!r} is not supported; accepted values are {FLUID_TYPES}.",
                "fluid_type",
            )
        if _positive_number(fluid_gallons) is None:
            return _refusal(
                "INVALID_FLUID_GALLONS",
                "fluid_gallons must be a finite JSON number greater than 0 decimal gallons.",
                "fluid_gallons",
            )
        return None

    @tool
    def update_event_draft(
        self,
        draft_id: str,
        pad_id: Optional[Literal["PAD-A", "PAD-B"]] = None,
        carrier_id: Optional[Literal["CARRIER-NW-07"]] = None,
        aircraft_tail: Optional[str] = None,
        fluid_type: Optional[Literal["Type I", "Type IV"]] = None,
        fluid_gallons: Optional[float] = None,
        event_started_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        event_ended_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Correct an unsent draft without consuming an event version or touching any export.

        NEW drafts accept any subset of pad, carrier, tail, fluid type, gallons and interval.
        CORRECTION drafts accept only fluid_type and/or fluid_gallons; subject, pad, carrier and
        interval are inherited from the target event. VOID drafts are not editable.

        Args:
            draft_id: Local draft identifier from create_event_draft, prepare_event_correction,
                prepare_event_void or list_event_drafts.
            pad_id: Replacement pad for a NEW draft: PAD-A or PAD-B.
            carrier_id: Replacement carrier for a NEW draft: CARRIER-NW-07.
            aircraft_tail: Replacement exact aircraft tail for a NEW draft.
            fluid_type: Replacement fluid product for a NEW or CORRECTION draft: Type I or Type IV.
            fluid_gallons: Replacement decimal gallons greater than 0 for a NEW or CORRECTION draft.
            event_started_at: Replacement start instant for a NEW draft.
            event_ended_at: Replacement end instant for a NEW draft; later than the resulting start.

        Returns:
            The updated full DRAFT record with the same draft_id and status DRAFT; pass it to
            export_deicing_event to emit the wire version, or discard_event_draft to drop it.
        """
        if not isinstance(draft_id, str) or not draft_id:
            return _refusal("INVALID_ARGUMENT", "draft_id must be a non-empty string.", "draft_id")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            return _refusal(
                "DRAFT_NOT_FOUND",
                f"No unsent local draft with draft_id '{draft_id}'; exported drafts no longer exist.",
                "draft_id",
            )
        if draft.draft_kind == "VOID":
            return _refusal(
                "DRAFT_NOT_EDITABLE",
                f"Draft '{draft_id}' is a VOID draft and cannot be edited; discard it and prepare another if needed.",
                "draft_id",
            )
        inherited_fields = {
            "pad_id": pad_id,
            "carrier_id": carrier_id,
            "aircraft_tail": aircraft_tail,
            "event_started_at": event_started_at,
            "event_ended_at": event_ended_at,
        }
        if draft.draft_kind == "CORRECTION":
            refused = [name for name, value in inherited_fields.items() if value is not None]
            if refused:
                return _refusal(
                    "DRAFT_NOT_EDITABLE",
                    f"Draft '{draft_id}' is a CORRECTION draft; only fluid_type and fluid_gallons may change "
                    f"(refused: {', '.join(refused)}). A wrong tail, pad, carrier or interval requires a VOID "
                    f"version and a new event_id.",
                    refused[0],
                )
        supplied = {name: value for name, value in {**inherited_fields, "fluid_type": fluid_type, "fluid_gallons": fluid_gallons}.items() if value is not None}
        if not supplied:
            return _refusal("NO_CHANGES", "Supply at least one field to change on the draft.")

        payload = draft.model_dump()
        if pad_id is not None:
            if pad_id not in self.config.pads:
                return _refusal(
                    "UNKNOWN_PAD",
                    f"pad_id {pad_id!r} is not a known pad; accepted values are {sorted(self.config.pads)}.",
                    "pad_id",
                )
            payload["pad_id"] = pad_id
        if carrier_id is not None:
            if carrier_id not in self.config.carriers:
                return _refusal(
                    "UNKNOWN_CARRIER",
                    f"carrier_id {carrier_id!r} is not a known carrier; accepted values are "
                    f"{sorted(self.config.carriers)}.",
                    "carrier_id",
                )
            payload["carrier_id"] = carrier_id
        if aircraft_tail is not None:
            if not isinstance(aircraft_tail, str) or not aircraft_tail:
                return _refusal(
                    "INVALID_AIRCRAFT_TAIL", "aircraft_tail must be a non-empty exact string.", "aircraft_tail"
                )
            payload["aircraft_tail"] = aircraft_tail
        if fluid_type is not None:
            if fluid_type not in FLUID_TYPES:
                return _refusal(
                    "INVALID_FLUID_TYPE",
                    f"fluid_type {fluid_type!r} is not supported; accepted values are {FLUID_TYPES}.",
                    "fluid_type",
                )
            payload["fluid_type"] = fluid_type
        if fluid_gallons is not None:
            gallons = _positive_number(fluid_gallons)
            if gallons is None:
                return _refusal(
                    "INVALID_FLUID_GALLONS",
                    "fluid_gallons must be a finite JSON number greater than 0 decimal gallons.",
                    "fluid_gallons",
                )
            payload["fluid_gallons"] = gallons
        for label, value in (("event_started_at", event_started_at), ("event_ended_at", event_ended_at)):
            if value is not None:
                if _parse_instant(value) is None:
                    return _refusal(
                        "INVALID_TIMESTAMP", f"{label} must be a timezone-aware ISO 8601 instant.", label
                    )
                payload[label] = value
        try:
            updated = EventDraft.model_validate(payload)
        except ValidationError as exc:
            return _refusal("INVALID_DRAFT", f"Draft '{draft_id}' would be invalid: {exc.errors()[0]['msg']}")

        candidate = self.config.model_copy(deep=True)
        candidate.drafts[draft_id] = updated
        committed = self._commit(candidate)
        if committed is None:
            return _state_refusal()
        return committed.drafts[draft_id].model_dump()

    @tool
    def discard_event_draft(self, draft_id: str) -> dict:
        """Discard an erroneous or unneeded unsent draft; no wire version and no event change.

        Use this for a known-wrong record that was never exported. An exported draft no longer
        exists locally and cannot be discarded; a sent version is withdrawn only through a VOID
        version exported by export_deicing_event.

        Args:
            draft_id: Local draft identifier from create_event_draft, prepare_event_correction,
                prepare_event_void or list_event_drafts.

        Returns:
            The discarded draft_id and discarded true. Exported event versions are unchanged and
            no peer state is touched.
        """
        if not isinstance(draft_id, str) or not draft_id:
            return _refusal("INVALID_ARGUMENT", "draft_id must be a non-empty string.", "draft_id")
        if draft_id not in self.config.drafts:
            return _refusal(
                "DRAFT_NOT_FOUND",
                f"No unsent local draft with draft_id '{draft_id}'; exported drafts no longer exist.",
                "draft_id",
            )
        candidate = self.config.model_copy(deep=True)
        del candidate.drafts[draft_id]
        committed = self._commit(candidate)
        if committed is None:
            return _state_refusal()
        return {"draft_id": draft_id, "discarded": True}

    @tool
    def list_event_drafts(
        self,
        draft_kind: Optional[Literal["NEW", "CORRECTION", "VOID"]] = None,
        target_event_id: Optional[str] = None,
    ) -> dict:
        """List local unsent drafts so draft_ids can be inspected, updated, discarded or exported.

        Args:
            draft_kind: Optional filter: NEW, CORRECTION or VOID.
            target_event_id: Optional filter for CORRECTION/VOID drafts targeting that event_id.

        Returns:
            A drafts array sorted by draft_id, each item holding every EventDraft field with status
            always DRAFT. No sent event version is created or changed.
        """
        if draft_kind is not None and draft_kind not in ("NEW", "CORRECTION", "VOID"):
            return _refusal(
                "INVALID_DRAFT_KIND",
                f"draft_kind {draft_kind!r} is not supported; accepted values are NEW, CORRECTION, VOID.",
                "draft_kind",
            )
        drafts = []
        for draft_id in sorted(self.config.drafts):
            draft = self.config.drafts[draft_id]
            if draft_kind is not None and draft.draft_kind != draft_kind:
                continue
            if target_event_id is not None and draft.target_event_id != target_event_id:
                continue
            drafts.append(draft.model_dump())
        return {"drafts": drafts}

    @tool
    def prepare_event_correction(
        self,
        event_id: str,
        expected_current_version: int,
        fluid_type: Optional[Literal["Type I", "Type IV"]] = None,
        fluid_gallons: Optional[float] = None,
    ) -> dict:
        """Create an unsent CORRECTION draft that may change only fluid type and/or gallons.

        The draft targets the current non-VOID version the operator observed. Subject, pad,
        carrier, tail and the original interval cannot be corrected under the same event_id:
        void the event and export a new event_id instead.

        Args:
            event_id: Business event ID from get_deicing_event or list_deicing_events.
            expected_current_version: Current non-VOID event_version the operator observed; a
                different value is refused as stale.
            fluid_type: Proposed corrected product: Type I or Type IV; omitted inherits the predecessor.
            fluid_gallons: Proposed corrected decimal gallons greater than 0; omitted inherits the predecessor.

        Returns:
            The full CORRECTION DRAFT record with target_event_id, target_event_version and the proposed
            fluid values; export_deicing_event emits the next SENT version from it.
        """
        if not isinstance(event_id, str) or not event_id:
            return _refusal("INVALID_ARGUMENT", "event_id must be a non-empty string.", "event_id")
        if isinstance(expected_current_version, bool) or not isinstance(expected_current_version, int):
            return _refusal(
                "INVALID_ARGUMENT", "expected_current_version must be an integer.", "expected_current_version"
            )
        event = self.config.events.get(event_id)
        if event is None:
            return _refusal(
                "EVENT_NOT_FOUND", f"No exported event with event_id '{event_id}'.", "event_id"
            )
        if event.is_terminal():
            return _refusal(
                "TERMINAL_EVENT",
                f"Event '{event_id}' already has a VOID version and is terminal; create a new event_id instead.",
                "event_id",
            )
        current = event.current_version()
        if current is None:
            return _refusal(
                "TERMINAL_EVENT", f"Event '{event_id}' has no current non-VOID version.", "event_id"
            )
        if expected_current_version != current.event_version:
            return _refusal(
                "STALE_VERSION",
                f"expected_current_version {expected_current_version} is not the current non-VOID version "
                f"{current.event_version} of '{event_id}'; re-read the event and retry.",
                "expected_current_version",
            )
        for existing_id in sorted(self.config.drafts):
            if self.config.drafts[existing_id].target_event_id == event_id:
                return _refusal(
                    "SUCCESSOR_EXISTS",
                    f"Event '{event_id}' already has successor draft '{existing_id}'; update, export or discard it "
                    f"before preparing another.",
                    "event_id",
                )
        if fluid_type is None and fluid_gallons is None:
            return _refusal(
                "NO_CHANGES", "Supply fluid_type and/or fluid_gallons for the correction.", "fluid_type"
            )
        if fluid_type is not None and fluid_type not in FLUID_TYPES:
            return _refusal(
                "INVALID_FLUID_TYPE",
                f"fluid_type {fluid_type!r} is not supported; accepted values are {FLUID_TYPES}.",
                "fluid_type",
            )
        gallons: Optional[float] = None
        if fluid_gallons is not None:
            gallons = _positive_number(fluid_gallons)
            if gallons is None:
                return _refusal(
                    "INVALID_FLUID_GALLONS",
                    "fluid_gallons must be a finite JSON number greater than 0 decimal gallons.",
                    "fluid_gallons",
                )

        candidate = self.config.model_copy(deep=True)
        draft_id = self._next_draft_id(candidate)
        try:
            draft = EventDraft(
                draft_id=draft_id,
                draft_kind="CORRECTION",
                airport_id=PROGRAM_AIRPORT_ID,
                target_event_id=event_id,
                target_event_version=current.event_version,
                fluid_type=fluid_type,
                fluid_gallons=gallons,
            )
        except ValidationError as exc:
            return _refusal("INVALID_DRAFT", f"The correction draft cannot be created: {exc.errors()[0]['msg']}")
        candidate.drafts[draft_id] = draft
        committed = self._commit(candidate)
        if committed is None:
            return _state_refusal()
        return committed.drafts[draft_id].model_dump()

    @tool
    def prepare_event_void(self, event_id: str, expected_current_version: int) -> dict:
        """Create an unsent VOID draft that terminally withdraws an exported event_id.

        A VOID version is terminal: after export no later version or successor draft is accepted
        for that event_id, and a replacement application is recorded under a new event_id.

        Args:
            event_id: Business event ID from get_deicing_event or list_deicing_events.
            expected_current_version: Current non-VOID event_version the operator observed; a
                different value is refused as stale.

        Returns:
            The full VOID DRAFT record with target_event_id and target_event_version; export_deicing_event
            emits the terminal VOID version carrying the predecessor's application values.
        """
        if not isinstance(event_id, str) or not event_id:
            return _refusal("INVALID_ARGUMENT", "event_id must be a non-empty string.", "event_id")
        if isinstance(expected_current_version, bool) or not isinstance(expected_current_version, int):
            return _refusal(
                "INVALID_ARGUMENT", "expected_current_version must be an integer.", "expected_current_version"
            )
        event = self.config.events.get(event_id)
        if event is None:
            return _refusal("EVENT_NOT_FOUND", f"No exported event with event_id '{event_id}'.", "event_id")
        if event.is_terminal():
            return _refusal(
                "TERMINAL_EVENT",
                f"Event '{event_id}' already has a VOID version and is terminal; create a new event_id instead.",
                "event_id",
            )
        current = event.current_version()
        if current is None:
            return _refusal("TERMINAL_EVENT", f"Event '{event_id}' has no current non-VOID version.", "event_id")
        if expected_current_version != current.event_version:
            return _refusal(
                "STALE_VERSION",
                f"expected_current_version {expected_current_version} is not the current non-VOID version "
                f"{current.event_version} of '{event_id}'; re-read the event and retry.",
                "expected_current_version",
            )
        for existing_id in sorted(self.config.drafts):
            if self.config.drafts[existing_id].target_event_id == event_id:
                return _refusal(
                    "SUCCESSOR_EXISTS",
                    f"Event '{event_id}' already has successor draft '{existing_id}'; update, export or discard it "
                    f"before preparing another.",
                    "event_id",
                )
        candidate = self.config.model_copy(deep=True)
        draft_id = self._next_draft_id(candidate)
        try:
            draft = EventDraft(
                draft_id=draft_id,
                draft_kind="VOID",
                airport_id=PROGRAM_AIRPORT_ID,
                target_event_id=event_id,
                target_event_version=current.event_version,
            )
        except ValidationError as exc:
            return _refusal("INVALID_DRAFT", f"The void draft cannot be created: {exc.errors()[0]['msg']}")
        candidate.drafts[draft_id] = draft
        committed = self._commit(candidate)
        if committed is None:
            return _state_refusal()
        return committed.drafts[draft_id].model_dump()

    @tool
    def export_deicing_event(self, draft_id: str) -> dict:
        """Consume one local draft and emit exactly one deicing-event wire version to FrostRidgeAirport.

        A NEW draft becomes version 1 with status SENT and a null predecessor; it is refused
        before event_ended_at, outside the inclusive 2026-11-01..2027-03-31 America/New_York
        season, or with an unknown pad or carrier. A CORRECTION draft becomes the next consecutive
        SENT version naming the immediate predecessor and changing only fluid_type/fluid_gallons.
        A VOID draft becomes the next consecutive VOID version and is terminal. The draft is
        deleted only when the wire version is stored, so a refusal leaves state unchanged.

        Args:
            draft_id: Local draft identifier from create_event_draft, prepare_event_correction,
                prepare_event_void or list_event_drafts.

        Returns:
            The exact twelve-key wire object (event_id, event_version, airport_id, pad_id, carrier_id,
            aircraft_tail, fluid_type, fluid_gallons, event_started_at, event_ended_at, status,
            supersedes_event_version) that FrostRidgeAirport receives.
        """
        if not isinstance(draft_id, str) or not draft_id:
            return _refusal("INVALID_ARGUMENT", "draft_id must be a non-empty string.", "draft_id")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            return _refusal(
                "DRAFT_NOT_FOUND",
                f"No unsent local draft with draft_id '{draft_id}'; a draft is removed once its wire version is "
                f"exported, so an already-exported version cannot be emitted twice.",
                "draft_id",
            )

        candidate = self.config.model_copy(deep=True)
        pending = candidate.drafts[draft_id]

        if pending.draft_kind == "NEW":
            refusal = self._gate_application(
                candidate,
                pending.pad_id,
                pending.carrier_id,
                pending.aircraft_tail,
                pending.fluid_gallons,
                pending.event_started_at,
                pending.event_ended_at,
            )
            if refusal is not None:
                return refusal
            sequence = candidate.event_seq
            while True:
                sequence += 1
                new_event_id = f"DE-2026-{sequence:04d}"
                if new_event_id not in candidate.events:
                    break
            try:
                version = DeicingEventVersion(
                    event_id=new_event_id,
                    event_version=1,
                    airport_id=pending.airport_id,
                    pad_id=pending.pad_id,
                    carrier_id=pending.carrier_id,
                    aircraft_tail=pending.aircraft_tail,
                    fluid_type=pending.fluid_type,
                    fluid_gallons=pending.fluid_gallons,
                    event_started_at=pending.event_started_at,
                    event_ended_at=pending.event_ended_at,
                    status="SENT",
                    supersedes_event_version=None,
                )
                candidate.events[new_event_id] = DeicingEvent(event_id=new_event_id, versions=[version])
            except ValidationError as exc:
                return _refusal(
                    "INVALID_EVENT", f"Draft '{draft_id}' cannot be exported: {exc.errors()[0]['msg']}"
                )
            candidate.event_seq = sequence
        else:
            target_id = pending.target_event_id
            event = candidate.events.get(target_id)
            if event is None:
                return _refusal(
                    "EVENT_NOT_FOUND", f"No exported event with event_id '{target_id}'.", "target_event_id"
                )
            if event.is_terminal():
                return _refusal(
                    "TERMINAL_EVENT",
                    f"Event '{target_id}' already has a VOID version and is terminal; create a new event_id instead.",
                    "target_event_id",
                )
            current = event.current_version()
            if current is None:
                return _refusal(
                    "TERMINAL_EVENT", f"Event '{target_id}' has no current non-VOID version.", "target_event_id"
                )
            if current.event_version != pending.target_event_version:
                return _refusal(
                    "STALE_VERSION",
                    f"Draft '{draft_id}' targets event_version {pending.target_event_version} but the current "
                    f"non-VOID version of '{target_id}' is {current.event_version}; discard the draft and prepare "
                    f"a new one against the current version.",
                    "target_event_version",
                )
            next_version = current.event_version + 1
            if any(item.event_version == next_version for item in event.versions):
                return _refusal(
                    "STALE_VERSION",
                    f"Event '{target_id}' already holds event_version {next_version}; discard the draft and prepare "
                    f"a new one against the current version.",
                    "target_event_version",
                )
            if pending.draft_kind == "CORRECTION":
                fluid_type = pending.fluid_type if pending.fluid_type is not None else current.fluid_type
                fluid_gallons = (
                    pending.fluid_gallons if pending.fluid_gallons is not None else current.fluid_gallons
                )
                wire_status = "SENT"
            else:
                fluid_type = current.fluid_type
                fluid_gallons = current.fluid_gallons
                wire_status = "VOID"
            refusal = self._gate_application(
                candidate,
                current.pad_id,
                current.carrier_id,
                current.aircraft_tail,
                fluid_gallons,
                current.event_started_at,
                current.event_ended_at,
            )
            if refusal is not None:
                return refusal
            try:
                version = DeicingEventVersion(
                    event_id=target_id,
                    event_version=next_version,
                    airport_id=current.airport_id,
                    pad_id=current.pad_id,
                    carrier_id=current.carrier_id,
                    aircraft_tail=current.aircraft_tail,
                    fluid_type=fluid_type,
                    fluid_gallons=fluid_gallons,
                    event_started_at=current.event_started_at,
                    event_ended_at=current.event_ended_at,
                    status=wire_status,
                    supersedes_event_version=current.event_version,
                )
                updated_event = DeicingEvent(
                    event_id=target_id, versions=list(event.versions) + [version]
                )
            except ValidationError as exc:
                return _refusal(
                    "INVALID_EVENT", f"Draft '{draft_id}' cannot be exported: {exc.errors()[0]['msg']}"
                )
            candidate.events[target_id] = updated_event

        del candidate.drafts[draft_id]
        committed = self._commit(candidate)
        if committed is None:
            return _state_refusal()
        stored_event = committed.events[version.event_id]
        for stored in stored_event.versions:
            if stored.event_version == version.event_version:
                return _wire(stored)
        return _state_refusal()

    @tool
    def get_deicing_event(self, event_id: str, event_version: Optional[int] = None) -> dict:
        """Read one business event with every historical wire version.

        Args:
            event_id: Business event ID from export_deicing_event or list_deicing_events.
            event_version: Optional exact version to return; omitted returns every version.

        Returns:
            event_id, current_version (highest non-VOID version), terminal (true once any VOID version
            exists) and versions, each an exact twelve-key wire object in ascending version order.
        """
        if not isinstance(event_id, str) or not event_id:
            return _refusal("INVALID_ARGUMENT", "event_id must be a non-empty string.", "event_id")
        event = self.config.events.get(event_id)
        if event is None:
            return _refusal("EVENT_NOT_FOUND", f"No exported event with event_id '{event_id}'.", "event_id")
        ordered = sorted(event.versions, key=lambda item: item.event_version)
        if event_version is not None:
            if isinstance(event_version, bool) or not isinstance(event_version, int):
                return _refusal("INVALID_ARGUMENT", "event_version must be an integer.", "event_version")
            ordered = [item for item in ordered if item.event_version == event_version]
            if not ordered:
                return _refusal(
                    "VERSION_NOT_FOUND",
                    f"Event '{event_id}' has no event_version {event_version}; exported versions are "
                    f"{[item.event_version for item in event.versions]}.",
                    "event_version",
                )
        current = event.current_version()
        return {
            "event_id": event.event_id,
            "current_version": current.event_version if current is not None else None,
            "terminal": event.is_terminal(),
            "versions": [_wire(item) for item in ordered],
        }

    @tool
    def list_deicing_events(
        self,
        pad_id: Optional[Literal["PAD-A", "PAD-B"]] = None,
        carrier_id: Optional[Literal["CARRIER-NW-07"]] = None,
        aircraft_tail: Optional[str] = None,
        status: Optional[Literal["SENT", "VOID"]] = None,
        event_date_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]] = None,
        event_date_to: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]] = None,
    ) -> dict:
        """Discover event IDs and the latest snapshot of each business event by wire filters.

        Filters compare the highest event_version of each event. Dates are inclusive local
        America/New_York application dates derived from event_started_at.

        Args:
            pad_id: Optional pad filter: PAD-A or PAD-B.
            carrier_id: Optional carrier filter: CARRIER-NW-07.
            aircraft_tail: Optional exact aircraft tail filter.
            status: Optional latest-version status filter: SENT or VOID.
            event_date_from: Optional inclusive local application date YYYY-MM-DD.
            event_date_to: Optional inclusive local application date YYYY-MM-DD.

        Returns:
            An events array sorted by event_id; each item holds event_id, current_version, terminal and
            latest, the exact twelve-key wire object of the highest version. Use get_deicing_event for
            full version history.
        """
        if pad_id is not None and pad_id not in self.config.pads:
            return _refusal(
                "UNKNOWN_PAD",
                f"pad_id {pad_id!r} is not a known pad; accepted values are {sorted(self.config.pads)}.",
                "pad_id",
            )
        if carrier_id is not None and carrier_id not in self.config.carriers:
            return _refusal(
                "UNKNOWN_CARRIER",
                f"carrier_id {carrier_id!r} is not a known carrier; accepted values are "
                f"{sorted(self.config.carriers)}.",
                "carrier_id",
            )
        if status is not None and status not in ("SENT", "VOID"):
            return _refusal(
                "INVALID_STATUS", f"status {status!r} is not supported; accepted values are SENT, VOID.", "status"
            )
        date_from: Optional[date] = None
        date_to: Optional[date] = None
        if event_date_from is not None:
            if not isinstance(event_date_from, str):
                return _refusal(
                    "INVALID_DATE", "event_date_from must be a YYYY-MM-DD calendar date.", "event_date_from"
                )
            try:
                date_from = date.fromisoformat(event_date_from)
            except ValueError:
                return _refusal(
                    "INVALID_DATE", "event_date_from must be a YYYY-MM-DD calendar date.", "event_date_from"
                )
        if event_date_to is not None:
            if not isinstance(event_date_to, str):
                return _refusal(
                    "INVALID_DATE", "event_date_to must be a YYYY-MM-DD calendar date.", "event_date_to"
                )
            try:
                date_to = date.fromisoformat(event_date_to)
            except ValueError:
                return _refusal(
                    "INVALID_DATE", "event_date_to must be a YYYY-MM-DD calendar date.", "event_date_to"
                )
        if date_from is not None and date_to is not None and date_from > date_to:
            return _refusal(
                "INVALID_DATE_RANGE",
                f"event_date_from {date_from.isoformat()} is later than event_date_to {date_to.isoformat()}.",
                "event_date_from",
            )

        results = []
        for event_id in sorted(self.config.events):
            event = self.config.events[event_id]
            latest = event.latest_version()
            if pad_id is not None and latest.pad_id != pad_id:
                continue
            if carrier_id is not None and latest.carrier_id != carrier_id:
                continue
            if aircraft_tail is not None and latest.aircraft_tail != aircraft_tail:
                continue
            if status is not None and latest.status != status:
                continue
            started = _parse_instant(latest.event_started_at)
            local_day = _local_date(started) if started is not None else None
            if date_from is not None and (local_day is None or local_day < date_from):
                continue
            if date_to is not None and (local_day is None or local_day > date_to):
                continue
            current = event.current_version()
            results.append(
                {
                    "event_id": event.event_id,
                    "current_version": current.event_version if current is not None else None,
                    "terminal": event.is_terminal(),
                    "latest": _wire(latest),
                }
            )
        return {"events": results}

    @tool
    def list_reference_data(self) -> dict:
        """Read the valid airport, pad, carrier, fluid-type, time-zone and season values.

        Returns:
            airports (with time_zone and season_start/season_end), pads, carriers and fluid_types used to
            validate drafts and interpret event records. Reads only; nothing changes.
        """
        return {
            "airports": [self.config.airports[key].model_dump() for key in sorted(self.config.airports)],
            "pads": [self.config.pads[key].model_dump() for key in sorted(self.config.pads)],
            "carriers": [self.config.carriers[key].model_dump() for key in sorted(self.config.carriers)],
            "fluid_types": list(FLUID_TYPES),
        }


DATABASE_SCHEMA = [
    Airport,
    Pad,
    Carrier,
    DeicingEventVersion,
    DeicingEvent,
    EventDraft,
    MainModel,
]

TOOL_CLASS = LakeEffectDeicing
