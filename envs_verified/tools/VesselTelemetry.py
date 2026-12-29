"""VesselTelemetry - sampling and readback desk of the ChemReactorBench bench.

One signed-in bench operator seals immutable dimensionless samples of vessel RX-2
from references it presents from the peer consoles.  This desk never reads or writes
another console and never decides the hold verdict.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

SESSION_ID = "CRB-2026-0720-RX2"
VESSEL_ID = "RX-2"
OPENING_INSTANT = "2026-07-20T14:00:00Z"
DEFAULT_CLOCK = "2026-07-20T14:00:00+00:00"
DEFAULT_OPERATOR = "Ilse Brandt"

SAMPLE_PREFIX = "SMP-CRB-2026-0720-RX2-"
ATTEMPT_PREFIX = "SATT-CRB-2026-0720-RX2-"
LINK_PREFIX = "SUP-CRB-2026-0720-RX2-"

INLET_POSITIONS = ("SHUT", "OPEN")
COOLING_STATES = ("OFF", "ENGAGED")
FLOW_HEALTH_VALUES = ("FLOW_OK", "FLOW_DEGRADED")
TEMPERATURE_BANDS = ("COOL", "TEMPERATE", "WARM")
PRESSURE_BANDS = ("NOMINAL", "ELEVATED", "HIGH")
PRESSURE_FLAGS = ("LOW", "HIGH")
RELIEF_PATHS = ("CLOSED", "OPEN")
INTERLOCK_STATES = ("CLEAR", "LATCHED")
LATCH_STATES = ("ACTIVE", "RELEASED", "STALE")

DateTimeText = Annotated[
    str,
    Field(
        description="RFC 3339 date-time with a timezone offset, for example 2026-07-20T14:02:00Z.",
        json_schema_extra={"format": "date-time"},
    ),
]


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
_INSTANT_PATTERN = re.compile(
    r"\A(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?(Z|z|[+-]\d{2}:\d{2})\Z"
)


def _parse_instant(value: str) -> datetime:
    """Parse a strict RFC 3339 date-time that must carry a timezone offset.

    The calendar fields are validated component by component so an impossible date
    (a day that does not exist in that month) is refused instead of being normalised
    into another day.
    """
    if not isinstance(value, str):
        raise ValueError("an instant must be presented as text")
    text = value.strip()
    if not text:
        raise ValueError("an instant must not be blank")
    match = _INSTANT_PATTERN.match(text)
    if match is None:
        raise ValueError(
            f"{text!r} is not an RFC 3339 date-time of the form 2026-07-20T14:02:00Z carrying a timezone offset"
        )
    year, month, day, hour, minute, second = (int(match.group(index)) for index in range(1, 7))
    if not 1 <= month <= 12:
        raise ValueError(f"month {month:02d} is not a real calendar month; months run 01 to 12.")
    last_day = calendar.monthrange(year, month)[1]
    if day < 1 or day > last_day:
        raise ValueError(
            f"day {day:02d} does not exist in month {month:02d} of {year:04d}; the last valid day is "
            f"{last_day:02d}."
        )
    fraction = match.group(7) or ""
    microsecond = int(fraction[:6].ljust(6, "0")) if fraction else 0
    offset_text = match.group(8)
    if offset_text in ("Z", "z"):
        offset = timezone.utc
    else:
        offset_hour = int(offset_text[1:3])
        offset_minute = int(offset_text[4:6])
        if offset_hour > 23 or offset_minute > 59:
            raise ValueError(f"{text!r} carries the invalid timezone offset {offset_text!r}")
        sign = 1 if offset_text[0] == "+" else -1
        offset = timezone(sign * timedelta(hours=offset_hour, minutes=offset_minute))
    try:
        moment = datetime(year, month, day, hour, minute, second, microsecond, tzinfo=offset)
    except ValueError as exc:
        raise ValueError(f"{text!r} is not a real calendar date-time: {exc}") from exc
    return moment.astimezone(timezone.utc)


def _format_instant(moment: datetime) -> str:
    utc = moment.astimezone(timezone.utc)
    if utc.microsecond:
        return utc.strftime("%Y-%m-%dT%H:%M:%S.") + f"{utc.microsecond:06d}Z"
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _canonical_json(payload) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


# --------------------------------------------------------------------------- #
# schema
# --------------------------------------------------------------------------- #
class InletEvidence(BaseModel):
    """VesselFeed readback echoed into a sealed sample."""

    position: Literal["SHUT", "OPEN"] = Field(description="Inlet position of vessel RX-2 at seal time.")
    position_event_reference: str = Field(description="Opaque reference of the accepted inlet position event.")
    position_sequence: int = Field(ge=0, description="Sequence number of that accepted inlet position event.")


class StateEvidence(BaseModel):
    """VesselState readback echoed into a sealed sample."""

    revision: str = Field(description="Opaque VesselState revision string.")
    temperature_band: Literal["COOL", "TEMPERATE", "WARM"] = Field(description="Dimensionless temperature band.")
    pressure_band: Literal["NOMINAL", "ELEVATED", "HIGH"] = Field(description="Dimensionless pressure band.")
    pressure_flag: Literal["LOW", "HIGH"] = Field(description="Pressure flag, HIGH exactly when the band is HIGH.")
    relief_path: Literal["CLOSED", "OPEN"] = Field(description="Relief path position.")


class CoolingEvidence(BaseModel):
    """VesselCooling readback echoed into a sealed sample."""

    revision: str = Field(description="Opaque VesselCooling revision string.")
    revision_number: int = Field(ge=0, description="Integer revision number published by the cooling desk.")
    state: Literal["OFF", "ENGAGED"] = Field(description="Cooling loop state.")
    flow_health: Optional[Literal["FLOW_OK", "FLOW_DEGRADED"]] = Field(
        default=None,
        description="Flow health, present exactly when the loop is ENGAGED and null when it is OFF.",
    )


class LatchEvidence(BaseModel):
    """VesselInert readback echoed into a sealed sample."""

    reference: str = Field(description="Opaque inert latch reference.")
    state: Literal["ACTIVE", "RELEASED", "STALE"] = Field(description="Inert latch state.")
    session_id: str = Field(description="Bench session scope recorded on the latch.")
    vessel_id: str = Field(description="Vessel scope recorded on the latch.")


class InterlockEvidence(BaseModel):
    """VesselTrip interlock readback echoed into a sealed sample."""

    revision: str = Field(description="Opaque interlock revision string.")
    state: Literal["CLEAR", "LATCHED"] = Field(description="Interlock state.")


class SealedSample(BaseModel):
    """One immutable sampled record of the settled bench."""

    sample_reference: str = Field(description="Stable sample reference quoted to VesselTrip.")
    sample_sequence: int = Field(ge=1, description="Per-scope seal order.")
    session: str = Field(description="Bench session of the sample.")
    vessel: str = Field(description="Vessel of the sample.")
    sealed_at: str = Field(description="Seal instant in UTC.")
    actor: str = Field(description="Signed-in operator who sealed the sample.")
    inlet: InletEvidence = Field(description="Echoed feed facts.")
    state: StateEvidence = Field(description="Echoed vessel-state facts.")
    cooling: CoolingEvidence = Field(description="Echoed cooling facts.")
    latch: LatchEvidence = Field(description="Echoed inert-latch facts.")
    interlock: InterlockEvidence = Field(description="Echoed interlock facts.")
    supersedes_sample_reference: Optional[str] = Field(
        default=None, description="Earlier sample this one corrects, if any."
    )
    correction_reason: Optional[str] = Field(default=None, description="English reason for a corrective seal.")
    seal_digest: str = Field(description="sha256 digest over the sealed field set.")


class SealAttemptHistoryEntry(BaseModel):
    """One append-only seal attempt, accepted or refused."""

    attempt_reference: str = Field(description="Stable reference of this attempt row.")
    attempt_sequence: int = Field(ge=1, description="Strict append order of seal attempts.")
    occurred_at: str = Field(description="Desk-clock instant at which the attempt was handled.")
    outcome: Literal["SEALED", "REFUSED"] = Field(description="Outcome of the attempt.")
    sample_reference: Optional[str] = Field(default=None, description="Sealed sample reference, null when refused.")
    mutated: bool = Field(description="True only when a sample was sealed.")
    refusal_codes: List[str] = Field(default_factory=list, description="Every failing refusal code.")
    refusal_message: Optional[str] = Field(default=None, description="English explanation of the refusal.")
    presented_json: str = Field(description="Canonical JSON of the evidence exactly as presented.")


class SupersessionLink(BaseModel):
    """Append-only link recording that one sample corrects another."""

    link_reference: str = Field(description="Stable reference of this supersession link.")
    link_sequence: int = Field(ge=1, description="Strict append order of supersession links.")
    occurred_at: str = Field(description="Desk-clock instant at which the link was written.")
    superseded_sample_reference: str = Field(description="The corrected, untouched sample.")
    superseding_sample_reference: str = Field(description="The corrective sample.")
    correction_reason: str = Field(description="English reason for the correction.")


class BoundEvidence(BaseModel):
    """The echoed codes a pinned peer reference was first sealed with."""

    namespace: Literal["INLET", "STATE", "COOLING", "LATCH", "INTERLOCK"] = Field(
        description="Peer reference class."
    )
    reference: str = Field(description="The pinned peer reference.")
    bound_payload: str = Field(description="Canonical JSON of the echoed codes bound to the reference.")
    sample_reference: str = Field(description="The sample that first bound this reference.")


class VesselTelemetryState(BaseModel):
    """Complete telemetry-desk state of bench session CRB-2026-0720-RX2."""

    current_time: str = Field(default=DEFAULT_CLOCK, description="Desk clock of the bench.")
    session: str = Field(default=SESSION_ID, description="Bench session served by this desk.")
    vessel: str = Field(default=VESSEL_ID, description="Vessel served by this desk.")
    operator_name: str = Field(default=DEFAULT_OPERATOR, description="Signed-in bench operator.")
    sample_seq: int = Field(default=0, ge=0, description="Last issued sample sequence number.")
    attempt_seq: int = Field(default=0, ge=0, description="Last issued seal-attempt sequence number.")
    link_seq: int = Field(default=0, ge=0, description="Last issued supersession-link sequence number.")
    sealed_samples: Dict[str, SealedSample] = Field(default_factory=dict, description="Immutable sealed samples.")
    seal_attempts: Dict[str, SealAttemptHistoryEntry] = Field(
        default_factory=dict, description="Append-only seal attempts."
    )
    supersession_links: Dict[str, SupersessionLink] = Field(
        default_factory=dict, description="Append-only supersession links."
    )
    evidence_index: Dict[str, BoundEvidence] = Field(
        default_factory=dict, description="First binding of every pinned peer reference."
    )


def _digest_source_fields(sample: SealedSample) -> str:
    return _canonical_json(
        {
            "sample_reference": sample.sample_reference,
            "sample_sequence": sample.sample_sequence,
            "session": sample.session,
            "vessel": sample.vessel,
            "sealed_at": sample.sealed_at,
            "actor": sample.actor,
            "inlet": sample.inlet.model_dump(),
            "state": sample.state.model_dump(),
            "cooling": sample.cooling.model_dump(),
            "latch": sample.latch.model_dump(),
            "interlock": sample.interlock.model_dump(),
            "supersedes_sample_reference": sample.supersedes_sample_reference,
            "correction_reason": sample.correction_reason,
        }
    )


def _digest_of(sample: SealedSample) -> str:
    return "sha256:" + hashlib.sha256(_digest_source_fields(sample).encode("utf-8")).hexdigest()


_DIFF_PATHS: Tuple[str, ...] = (
    "inlet.position",
    "inlet.position_event_reference",
    "inlet.position_sequence",
    "state.revision",
    "state.temperature_band",
    "state.pressure_band",
    "state.pressure_flag",
    "state.relief_path",
    "cooling.revision",
    "cooling.revision_number",
    "cooling.state",
    "cooling.flow_health",
    "latch.reference",
    "latch.state",
    "latch.session_id",
    "latch.vessel_id",
    "interlock.revision",
    "interlock.state",
    "supersedes_sample_reference",
    "correction_reason",
    "sealed_at",
    "seal_digest",
)


def _flat_sample(sample: SealedSample) -> Dict[str, Union[str, int, None]]:
    data = sample.model_dump()
    flat: Dict[str, Union[str, int, None]] = {}
    for path in _DIFF_PATHS:
        head, _, tail = path.partition(".")
        if tail:
            flat[path] = data[head][tail]
        else:
            flat[path] = data[head]
    return flat


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class VesselTelemetry:
    """Sampling and readback desk for bench session CRB-2026-0720-RX2 on RX-2."""

    def __init__(self, config: dict) -> None:
        self.config = VesselTelemetryState(**config)

    # ---------------- private helpers ----------------
    def _desk_clock(self) -> datetime:
        try:
            return _parse_instant(self.config.current_time)
        except ValueError:
            return _parse_instant(OPENING_INSTANT)

    def _desk_clock_text(self) -> str:
        return _format_instant(self._desk_clock())

    def _scope_error(self, session, vessel) -> Optional[dict]:
        expected = f"session {self.config.session} on vessel {self.config.vessel}"
        if not isinstance(session, str) or session != self.config.session:
            return {
                "error": {
                    "code": "SCOPE_MISMATCH",
                    "message": f"This sampling desk serves {expected} only; nothing was read or recorded.",
                    "field": "session",
                }
            }
        if not isinstance(vessel, str) or vessel != self.config.vessel:
            return {
                "error": {
                    "code": "SCOPE_MISMATCH",
                    "message": f"This sampling desk serves {expected} only; nothing was read or recorded.",
                    "field": "vessel",
                }
            }
        return None

    def _superseding_link(self, sample_reference: str) -> Optional[SupersessionLink]:
        for link in sorted(self.config.supersession_links.values(), key=lambda item: item.link_sequence):
            if link.superseded_sample_reference == sample_reference:
                return link
        return None

    def _superseding_links(self, sample_reference: str) -> List[SupersessionLink]:
        return [
            link
            for link in sorted(self.config.supersession_links.values(), key=lambda item: item.link_sequence)
            if link.superseded_sample_reference == sample_reference
        ]

    def _ordered_samples(self) -> List[SealedSample]:
        return sorted(self.config.sealed_samples.values(), key=lambda item: item.sample_sequence)

    def _latest_sample(self) -> Optional[SealedSample]:
        ordered = self._ordered_samples()
        return ordered[-1] if ordered else None

    def _find_sample(self, sample_reference) -> Optional[SealedSample]:
        if not isinstance(sample_reference, str):
            return None
        sample = self.config.sealed_samples.get(sample_reference)
        if sample is None:
            return None
        if sample.session != self.config.session or sample.vessel != self.config.vessel:
            return None
        return sample

    def _allocate_sample_ref(self) -> Tuple[str, int]:
        number = self.config.sample_seq
        while True:
            number += 1
            reference = f"{SAMPLE_PREFIX}{number:04d}"
            if reference not in self.config.sealed_samples:
                return reference, number

    def _allocate_attempt_ref(self) -> Tuple[str, int]:
        number = self.config.attempt_seq
        while True:
            number += 1
            reference = f"{ATTEMPT_PREFIX}{number:04d}"
            if reference not in self.config.seal_attempts:
                return reference, number

    def _allocate_link_ref(self) -> Tuple[str, int]:
        number = self.config.link_seq
        while True:
            number += 1
            reference = f"{LINK_PREFIX}{number:04d}"
            if reference not in self.config.supersession_links:
                return reference, number

    def _sample_view(self, sample: SealedSample) -> dict:
        return {
            "sample_reference": sample.sample_reference,
            "sample_sequence": sample.sample_sequence,
            "session": sample.session,
            "vessel": sample.vessel,
            "sealed_at": sample.sealed_at,
            "actor": sample.actor,
            "inlet": sample.inlet.model_dump(),
            "state": sample.state.model_dump(),
            "cooling": sample.cooling.model_dump(),
            "latch": sample.latch.model_dump(),
            "interlock": sample.interlock.model_dump(),
            "supersedes_sample_reference": sample.supersedes_sample_reference,
            "correction_reason": sample.correction_reason,
            "seal_digest": sample.seal_digest,
        }

    def _list_view(self, sample: SealedSample) -> dict:
        link = self._superseding_link(sample.sample_reference)
        return {
            "sample_reference": sample.sample_reference,
            "sample_sequence": sample.sample_sequence,
            "sealed_at": sample.sealed_at,
            "inlet": sample.inlet.model_dump(),
            "state": sample.state.model_dump(),
            "cooling": sample.cooling.model_dump(),
            "latch": sample.latch.model_dump(),
            "interlock": sample.interlock.model_dump(),
            "supersedes_sample_reference": sample.supersedes_sample_reference,
            "superseded_by": link.superseding_sample_reference if link is not None else None,
        }

    def _attempt_view(self, entry: SealAttemptHistoryEntry) -> dict:
        try:
            presented = json.loads(entry.presented_json)
        except ValueError:
            presented = {}
        return {
            "attempt_reference": entry.attempt_reference,
            "attempt_sequence": entry.attempt_sequence,
            "occurred_at": entry.occurred_at,
            "outcome": entry.outcome,
            "sample_reference": entry.sample_reference,
            "mutated": entry.mutated,
            "refusal_codes": list(entry.refusal_codes),
            "refusal_message": entry.refusal_message,
            "presented": presented,
        }

    # ---------------- public tools ----------------
    @tool
    def seal_sample(
        self,
        session: str,
        vessel: str,
        inlet: Dict[str, Union[str, int, None]],
        state: Dict[str, Union[str, int, None]],
        cooling: Dict[str, Union[str, int, None]],
        latch: Dict[str, Union[str, int, None]],
        interlock: Dict[str, Union[str, int, None]],
        sealed_at: Optional[DateTimeText] = None,
        supersedes_sample_reference: Optional[str] = None,
        correction_reason: Optional[str] = None,
    ) -> dict:
        """Seal one immutable, attributed sample of the settled bench from presented peer readbacks.

        The desk writes only telemetry-local records; it never touches another console. Every
        in-scope request appends exactly one seal-attempt history row: SEALED with the new
        sample, or REFUSED with every failing refusal code and mutated false, in which case no
        sample exists and every earlier sample and peer value is untouched. A refused request
        names the missing condition (UNKNOWN_CODE, PRESSURE_FLAG_BAND_MISMATCH,
        COOLING_FLOW_MISMATCH, MISSING_REFERENCE, LATCH_SCOPE_MISMATCH, INVALID_SEAL_TIME,
        SEAL_TIME_BEFORE_OPENING, SEAL_TIME_IN_FUTURE, SEAL_TIME_OUT_OF_ORDER,
        CONTRADICTORY_REFERENCE, CORRECTION_REASON_MISSING, SUPERSEDES_UNKNOWN,
        SUPERSEDES_ALREADY_SUPERSEDED). A request for another session or vessel is turned away
        with SCOPE_MISMATCH and writes nothing at all.

        Args:
            session: Bench session of the case; must be CRB-2026-0720-RX2.
            vessel: Vessel key of the sampled bench; must be RX-2.
            inlet: VesselFeed readback with keys position (SHUT/OPEN), position_event_reference
                and position_sequence.
            state: VesselState readback with keys revision, temperature_band (COOL/TEMPERATE/WARM),
                pressure_band (NOMINAL/ELEVATED/HIGH), pressure_flag (LOW/HIGH) and relief_path
                (CLOSED/OPEN). The flag is HIGH exactly when the band is HIGH.
            cooling: VesselCooling readback with keys revision, revision_number, state (OFF/ENGAGED)
                and flow_health (FLOW_OK/FLOW_DEGRADED, null when the loop is OFF).
            latch: VesselInert readback with keys reference, state (ACTIVE/RELEASED/STALE),
                session_id and vessel_id, both of which must match this bench scope.
            interlock: VesselTrip readback with keys revision and state (CLEAR/LATCHED).
            sealed_at: RFC 3339 date-time seal instant supplied by the operator; omit to seal at
                the desk clock. It is parsed strictly, so an unpadded date, a missing timezone
                offset, or a day that does not exist in that month is refused with
                INVALID_SEAL_TIME before anything is written, and it must not precede
                2026-07-20T14:00:00Z, the desk clock, or the previous sample in this scope. A value
                that cannot be parsed is not stored as a seal instant in the attempt row.
            supersedes_sample_reference: Optional reference of an earlier sample this one corrects;
                that sample stays byte-identical and can be superseded only once.
            correction_reason: English reason for a corrective seal; mandatory with
                supersedes_sample_reference.

        Returns:
            The sealed sample (sample_reference, sample_sequence, sealed_at, actor, the five echoed
            peer objects, supersedes fields and seal_digest) which VesselTrip cites as evidence, or
            the stored attempt row (attempt_sequence, outcome, mutated, refusal_codes,
            refusal_message, presented) when the request was refused.
        """
        scope_error = self._scope_error(session, vessel)
        if scope_error is not None:
            return scope_error

        codes: List[str] = []
        problems: List[str] = []
        # Only a strictly parsed real instant is ever carried into the attempt row; an
        # unparseable or impossible calendar date is refused before any write and is not
        # stored as a seal instant.
        presented_sealed_at: Optional[str] = None

        def refuse(code: str, message: str) -> None:
            if code not in codes:
                codes.append(code)
            problems.append(message)

        def evidence_dict(value, name: str) -> dict:
            if isinstance(value, dict):
                return value
            refuse(
                "MISSING_REFERENCE",
                f"{name} must be presented as an object carrying the peer readback; received {value!r}.",
            )
            return {}

        def is_int(value) -> bool:
            return isinstance(value, int) and not isinstance(value, bool)

        # --- inlet ---
        inlet_data = evidence_dict(inlet, "inlet")
        position = inlet_data.get("position")
        position_ok = isinstance(position, str) and position in INLET_POSITIONS
        if not position_ok:
            refuse("UNKNOWN_CODE", f"inlet.position must be SHUT or OPEN; received {position!r}.")
        event_reference = inlet_data.get("position_event_reference")
        event_ok = isinstance(event_reference, str) and bool(event_reference.strip())
        if not event_ok:
            refuse(
                "MISSING_REFERENCE",
                "inlet.position_event_reference must be the non-blank reference of an accepted inlet position event.",
            )
        position_sequence = inlet_data.get("position_sequence")
        sequence_ok = is_int(position_sequence) and position_sequence >= 0
        if not sequence_ok:
            refuse(
                "MISSING_REFERENCE",
                f"inlet.position_sequence must be a non-negative integer; received {position_sequence!r}.",
            )

        # --- state ---
        state_data = evidence_dict(state, "state")
        state_revision = state_data.get("revision")
        state_revision_ok = isinstance(state_revision, str) and bool(state_revision.strip())
        if not state_revision_ok:
            refuse("MISSING_REFERENCE", "state.revision must be the non-blank revision string read from VesselState.")
        temperature_band = state_data.get("temperature_band")
        temperature_ok = isinstance(temperature_band, str) and temperature_band in TEMPERATURE_BANDS
        if not temperature_ok:
            refuse(
                "UNKNOWN_CODE",
                f"state.temperature_band must be COOL, TEMPERATE or WARM; received {temperature_band!r}.",
            )
        pressure_band = state_data.get("pressure_band")
        band_ok = isinstance(pressure_band, str) and pressure_band in PRESSURE_BANDS
        if not band_ok:
            refuse("UNKNOWN_CODE", f"state.pressure_band must be NOMINAL, ELEVATED or HIGH; received {pressure_band!r}.")
        pressure_flag = state_data.get("pressure_flag")
        flag_ok = isinstance(pressure_flag, str) and pressure_flag in PRESSURE_FLAGS
        if not flag_ok:
            refuse("UNKNOWN_CODE", f"state.pressure_flag must be LOW or HIGH; received {pressure_flag!r}.")
        relief_path = state_data.get("relief_path")
        relief_ok = isinstance(relief_path, str) and relief_path in RELIEF_PATHS
        if not relief_ok:
            refuse("UNKNOWN_CODE", f"state.relief_path must be CLOSED or OPEN; received {relief_path!r}.")
        if band_ok and flag_ok:
            expected_flag = "HIGH" if pressure_band == "HIGH" else "LOW"
            if pressure_flag != expected_flag:
                refuse(
                    "PRESSURE_FLAG_BAND_MISMATCH",
                    f"pressure_flag {pressure_flag} requires pressure_band HIGH when the flag is HIGH and a "
                    f"band below HIGH when it is LOW; pressure_band {pressure_band} was presented.",
                )

        # --- cooling ---
        cooling_data = evidence_dict(cooling, "cooling")
        cooling_revision = cooling_data.get("revision")
        cooling_revision_ok = isinstance(cooling_revision, str) and bool(cooling_revision.strip())
        if not cooling_revision_ok:
            refuse("MISSING_REFERENCE", "cooling.revision must be the non-blank revision string read from VesselCooling.")
        cooling_number = cooling_data.get("revision_number")
        cooling_number_ok = is_int(cooling_number) and cooling_number >= 0
        if not cooling_number_ok:
            refuse(
                "MISSING_REFERENCE",
                f"cooling.revision_number must be a non-negative integer; received {cooling_number!r}.",
            )
        cooling_state = cooling_data.get("state")
        cooling_state_ok = isinstance(cooling_state, str) and cooling_state in COOLING_STATES
        if not cooling_state_ok:
            refuse("UNKNOWN_CODE", f"cooling.state must be OFF or ENGAGED; received {cooling_state!r}.")
        flow_ok = True
        flow_health: Optional[str] = None
        if "flow_health" not in cooling_data:
            flow_ok = False
            refuse(
                "COOLING_FLOW_MISMATCH",
                "cooling.flow_health must be present: FLOW_OK or FLOW_DEGRADED when the loop is ENGAGED and null "
                "when it is OFF.",
            )
        else:
            raw_flow = cooling_data.get("flow_health")
            if raw_flow is not None and not (isinstance(raw_flow, str) and raw_flow in FLOW_HEALTH_VALUES):
                flow_ok = False
                refuse(
                    "COOLING_FLOW_MISMATCH",
                    f"cooling.flow_health must be FLOW_OK, FLOW_DEGRADED or null; received {raw_flow!r}.",
                )
            elif cooling_state_ok and cooling_state == "ENGAGED" and raw_flow is None:
                flow_ok = False
                refuse(
                    "COOLING_FLOW_MISMATCH",
                    "cooling.state ENGAGED requires a flow_health of FLOW_OK or FLOW_DEGRADED.",
                )
            elif cooling_state_ok and cooling_state == "OFF" and raw_flow is not None:
                flow_ok = False
                refuse("COOLING_FLOW_MISMATCH", "cooling.state OFF requires flow_health to be null.")
            else:
                flow_health = raw_flow

        # --- latch ---
        latch_data = evidence_dict(latch, "latch")
        latch_reference = latch_data.get("reference")
        latch_reference_ok = isinstance(latch_reference, str) and bool(latch_reference.strip())
        if not latch_reference_ok:
            refuse("MISSING_REFERENCE", "latch.reference must be the non-blank inert latch reference.")
        latch_state = latch_data.get("state")
        latch_state_ok = isinstance(latch_state, str) and latch_state in LATCH_STATES
        if not latch_state_ok:
            refuse("UNKNOWN_CODE", f"latch.state must be ACTIVE, RELEASED or STALE; received {latch_state!r}.")
        latch_session = latch_data.get("session_id")
        latch_session_ok = isinstance(latch_session, str) and bool(latch_session.strip())
        if not latch_session_ok:
            refuse("MISSING_REFERENCE", "latch.session_id must be the bench session scope recorded on the latch.")
        latch_vessel = latch_data.get("vessel_id")
        latch_vessel_ok = isinstance(latch_vessel, str) and bool(latch_vessel.strip())
        if not latch_vessel_ok:
            refuse("MISSING_REFERENCE", "latch.vessel_id must be the vessel scope recorded on the latch.")
        if (latch_session_ok and latch_session != self.config.session) or (
            latch_vessel_ok and latch_vessel != self.config.vessel
        ):
            refuse(
                "LATCH_SCOPE_MISMATCH",
                f"latch scope {latch_session!r} / {latch_vessel!r} is not {self.config.session} / "
                f"{self.config.vessel}; the latch must be scoped to this bench session and vessel.",
            )

        # --- interlock ---
        interlock_data = evidence_dict(interlock, "interlock")
        interlock_revision = interlock_data.get("revision")
        interlock_revision_ok = isinstance(interlock_revision, str) and bool(interlock_revision.strip())
        if not interlock_revision_ok:
            refuse("MISSING_REFERENCE", "interlock.revision must be the non-blank interlock revision string.")
        interlock_state = interlock_data.get("state")
        interlock_state_ok = isinstance(interlock_state, str) and interlock_state in INTERLOCK_STATES
        if not interlock_state_ok:
            refuse("UNKNOWN_CODE", f"interlock.state must be CLEAR or LATCHED; received {interlock_state!r}.")

        # --- seal time ---
        clock = self._desk_clock()
        seal_moment: Optional[datetime] = None
        if sealed_at is None:
            seal_moment = clock
            presented_sealed_at = None
        elif not isinstance(sealed_at, str):
            refuse(
                "INVALID_SEAL_TIME",
                "sealed_at must be an RFC 3339 date-time text carrying a timezone offset, or omitted to seal "
                "at the desk clock; the value presented could not be parsed, so no seal instant was retained.",
            )
        else:
            try:
                seal_moment = _parse_instant(sealed_at)
                presented_sealed_at = sealed_at
            except ValueError:
                refuse(
                    "INVALID_SEAL_TIME",
                    "sealed_at must name a real RFC 3339 calendar instant with a timezone offset, for example "
                    "2026-07-20T14:02:00Z; the value presented was not a real instant, so no seal instant was "
                    "retained.",
                )
        latest = self._latest_sample()
        if seal_moment is not None:
            if seal_moment < _parse_instant(OPENING_INSTANT):
                refuse(
                    "SEAL_TIME_BEFORE_OPENING",
                    f"sealed_at {_format_instant(seal_moment)} precedes the opening instant {OPENING_INSTANT}.",
                )
            elif seal_moment > clock:
                refuse(
                    "SEAL_TIME_IN_FUTURE",
                    f"sealed_at {_format_instant(seal_moment)} is later than the desk clock {_format_instant(clock)}.",
                )
            elif latest is not None:
                try:
                    previous_moment = _parse_instant(latest.sealed_at)
                except ValueError:
                    previous_moment = None
                if previous_moment is not None and seal_moment < previous_moment:
                    refuse(
                        "SEAL_TIME_OUT_OF_ORDER",
                        f"sealed_at {_format_instant(seal_moment)} precedes the latest sealed sample "
                        f"{latest.sample_reference} at {latest.sealed_at}.",
                    )

        # --- contradiction guard ---
        bindings: List[Tuple[str, str, str]] = []
        if position_ok and event_ok and sequence_ok:
            bindings.append(
                (
                    "INLET",
                    event_reference,
                    _canonical_json({"position": position, "position_sequence": position_sequence}),
                )
            )
        if state_revision_ok and temperature_ok and band_ok and flag_ok and relief_ok:
            bindings.append(
                (
                    "STATE",
                    state_revision,
                    _canonical_json(
                        {
                            "temperature_band": temperature_band,
                            "pressure_band": pressure_band,
                            "pressure_flag": pressure_flag,
                            "relief_path": relief_path,
                        }
                    ),
                )
            )
        if cooling_revision_ok and cooling_state_ok and flow_ok:
            bindings.append(
                ("COOLING", cooling_revision, _canonical_json({"state": cooling_state, "flow_health": flow_health}))
            )
        if latch_reference_ok and latch_state_ok:
            bindings.append(("LATCH", latch_reference, _canonical_json({"state": latch_state})))
        if interlock_revision_ok and interlock_state_ok:
            bindings.append(("INTERLOCK", interlock_revision, _canonical_json({"state": interlock_state})))

        new_bindings: Dict[str, BoundEvidence] = {}
        for namespace, reference, payload in bindings:
            key = f"{namespace}:{reference}"
            if key in new_bindings:
                continue
            bound = self.config.evidence_index.get(key)
            if bound is not None and bound.bound_payload != payload:
                refuse(
                    "CONTRADICTORY_REFERENCE",
                    f"{namespace.lower()} reference {reference!r} was already sealed with different values by "
                    f"sample {bound.sample_reference} ({bound.bound_payload}); read the current peer revision and "
                    "present that instead of reusing this reference.",
                )
                continue
            new_bindings[key] = BoundEvidence(
                namespace=namespace,  # type: ignore[arg-type]
                reference=reference,
                bound_payload=payload,
                sample_reference="",
            )

        # --- supersession ---
        supersedes_ref: Optional[str] = None
        if supersedes_sample_reference is not None:
            if not isinstance(supersedes_sample_reference, str) or not supersedes_sample_reference.strip():
                refuse(
                    "SUPERSEDES_UNKNOWN",
                    f"supersedes_sample_reference {supersedes_sample_reference!r} is not a sealed sample reference in "
                    f"session {self.config.session} on vessel {self.config.vessel}.",
                )
            else:
                supersedes_ref = supersedes_sample_reference
                if not (isinstance(correction_reason, str) and correction_reason.strip()):
                    refuse(
                        "CORRECTION_REASON_MISSING",
                        f"superseding {supersedes_ref} requires a non-blank correction_reason explaining the correction.",
                    )
                target = self.config.sealed_samples.get(supersedes_ref)
                if target is None or target.session != self.config.session or target.vessel != self.config.vessel:
                    refuse(
                        "SUPERSEDES_UNKNOWN",
                        f"No sealed sample {supersedes_ref!r} exists in session {self.config.session} on vessel "
                        f"{self.config.vessel}; the corrected sample must be in this scope.",
                    )
                    supersedes_ref = None
                else:
                    existing_link = self._superseding_link(supersedes_ref)
                    if existing_link is not None:
                        refuse(
                            "SUPERSEDES_ALREADY_SUPERSEDED",
                            f"sample {supersedes_ref} is already superseded by "
                            f"{existing_link.superseding_sample_reference}; a sample may be superseded only once.",
                        )

        stored_reason: Optional[str] = (
            correction_reason if isinstance(correction_reason, str) and correction_reason.strip() else None
        )

        presented_payload = {
            "inlet": inlet,
            "state": state,
            "cooling": cooling,
            "latch": latch,
            "interlock": interlock,
            "sealed_at": presented_sealed_at,
            "supersedes_sample_reference": supersedes_sample_reference,
            "correction_reason": correction_reason,
        }
        try:
            presented_json = _canonical_json(presented_payload)
        except (TypeError, ValueError):
            presented_json = json.dumps(presented_payload, sort_keys=True, separators=(",", ":"), default=str)

        if codes:
            attempt_reference, attempt_number = self._allocate_attempt_ref()
            entry = SealAttemptHistoryEntry(
                attempt_reference=attempt_reference,
                attempt_sequence=attempt_number,
                occurred_at=self._desk_clock_text(),
                outcome="REFUSED",
                sample_reference=None,
                mutated=False,
                refusal_codes=list(codes),
                refusal_message=" ".join(problems),
                presented_json=presented_json,
            )
            self.config.seal_attempts[attempt_reference] = entry
            self.config.attempt_seq = attempt_number
            return self._attempt_view(entry)

        sample_reference, sample_number = self._allocate_sample_ref()
        try:
            sample = SealedSample(
                sample_reference=sample_reference,
                sample_sequence=sample_number,
                session=self.config.session,
                vessel=self.config.vessel,
                sealed_at=_format_instant(seal_moment),  # type: ignore[arg-type]
                actor=self.config.operator_name,
                inlet=InletEvidence(
                    position=position,  # type: ignore[arg-type]
                    position_event_reference=event_reference,  # type: ignore[arg-type]
                    position_sequence=position_sequence,  # type: ignore[arg-type]
                ),
                state=StateEvidence(
                    revision=state_revision,  # type: ignore[arg-type]
                    temperature_band=temperature_band,  # type: ignore[arg-type]
                    pressure_band=pressure_band,  # type: ignore[arg-type]
                    pressure_flag=pressure_flag,  # type: ignore[arg-type]
                    relief_path=relief_path,  # type: ignore[arg-type]
                ),
                cooling=CoolingEvidence(
                    revision=cooling_revision,  # type: ignore[arg-type]
                    revision_number=cooling_number,  # type: ignore[arg-type]
                    state=cooling_state,  # type: ignore[arg-type]
                    flow_health=flow_health,  # type: ignore[arg-type]
                ),
                latch=LatchEvidence(
                    reference=latch_reference,  # type: ignore[arg-type]
                    state=latch_state,  # type: ignore[arg-type]
                    session_id=latch_session,  # type: ignore[arg-type]
                    vessel_id=latch_vessel,  # type: ignore[arg-type]
                ),
                interlock=InterlockEvidence(
                    revision=interlock_revision,  # type: ignore[arg-type]
                    state=interlock_state,  # type: ignore[arg-type]
                ),
                supersedes_sample_reference=supersedes_ref,
                correction_reason=stored_reason,
                seal_digest="",
            )
        except Exception as exc:  # noqa: BLE001 - defensive, never expected
            return {
                "error": {
                    "code": "SAMPLE_NOT_SEALED",
                    "message": f"The sample could not be recorded ({exc}); no sample was sealed and no peer value changed.",
                    "field": "presented",
                }
            }
        sample.seal_digest = _digest_of(sample)

        link: Optional[SupersessionLink] = None
        link_reference: Optional[str] = None
        link_number: Optional[int] = None
        if supersedes_ref is not None:
            link_reference, link_number = self._allocate_link_ref()
            link = SupersessionLink(
                link_reference=link_reference,
                link_sequence=link_number,
                occurred_at=self._desk_clock_text(),
                superseded_sample_reference=supersedes_ref,
                superseding_sample_reference=sample_reference,
                correction_reason=stored_reason or "",
            )

        attempt_reference, attempt_number = self._allocate_attempt_ref()
        entry = SealAttemptHistoryEntry(
            attempt_reference=attempt_reference,
            attempt_sequence=attempt_number,
            occurred_at=self._desk_clock_text(),
            outcome="SEALED",
            sample_reference=sample_reference,
            mutated=True,
            refusal_codes=[],
            refusal_message=None,
            presented_json=presented_json,
        )

        # install the complete candidate state
        self.config.sealed_samples[sample_reference] = sample
        self.config.sample_seq = sample_number
        for key, bound in new_bindings.items():
            bound.sample_reference = sample_reference
            self.config.evidence_index[key] = bound
        if link is not None and link_reference is not None and link_number is not None:
            self.config.supersession_links[link_reference] = link
            self.config.link_seq = link_number
        self.config.seal_attempts[attempt_reference] = entry
        self.config.attempt_seq = attempt_number
        return self._sample_view(sample)

    @tool
    def get_sample(self, session: str, vessel: str, sample_reference: str) -> dict:
        """Retrieve one sealed sample exactly as sealed, with read-time supersession annotations.

        Read-only: nothing is written, so a citation behind a frozen verdict can be inspected
        without disturbing it or concealing a later change. Repeat calls return identical content.

        Args:
            session: Bench session; must be CRB-2026-0720-RX2.
            vessel: Vessel key; must be RX-2.
            sample_reference: Reference returned by seal_sample or listed by list_samples, for
                example SMP-CRB-2026-0720-RX2-0001.

        Returns:
            The sealed record (sample_reference, sample_sequence, sealed_at, actor, the five echoed
            peer objects, supersedes fields, seal_digest) plus superseded, superseded_by,
            superseded_at and supersession_correction_reason derived from the supersession links.
        """
        scope_error = self._scope_error(session, vessel)
        if scope_error is not None:
            return scope_error
        sample = self._find_sample(sample_reference)
        if sample is None:
            return {
                "error": {
                    "code": "SAMPLE_NOT_FOUND",
                    "message": f"No sealed sample has that reference in session {self.config.session} on vessel "
                    f"{self.config.vessel}.",
                    "field": "sample_reference",
                }
            }
        view = self._sample_view(sample)
        link = self._superseding_link(sample.sample_reference)
        view["superseded"] = link is not None
        view["superseded_by"] = link.superseding_sample_reference if link is not None else None
        view["superseded_at"] = link.occurred_at if link is not None else None
        view["supersession_correction_reason"] = link.correction_reason if link is not None else None
        return view

    @tool
    def list_samples(
        self,
        session: str,
        vessel: str,
        since_sample_sequence: Optional[int] = None,
        limit: Optional[int] = None,
    ) -> dict:
        """Page the scope's sealed samples in seal order; nothing is written.

        Use it to see whether a sample exists after a given sequence, so a change that happened
        after a frozen verdict appears as a further immutable sample rather than an edit.

        Args:
            session: Bench session; must be CRB-2026-0720-RX2.
            vessel: Vessel key; must be RX-2.
            since_sample_sequence: Return only samples with a greater sample_sequence; omit to start
                at the first sample. Pass next_since_sample_sequence back to fetch the next page.
            limit: Maximum rows, 1-200; defaults to 50.

        Returns:
            samples in ascending sequence with their echoed peer objects and superseded_by, plus
            has_more, next_since_sample_sequence and latest_sample_sequence / latest_sealed_at
            (null when the scope holds no samples yet).
        """
        scope_error = self._scope_error(session, vessel)
        if scope_error is not None:
            return scope_error
        page_limit = 50 if limit is None else limit
        since = 0 if since_sample_sequence is None else since_sample_sequence
        if isinstance(page_limit, bool) or not isinstance(page_limit, int) or page_limit < 1 or page_limit > 200:
            return {
                "error": {
                    "code": "INVALID_PAGE",
                    "message": "limit must be an integer between 1 and 200.",
                    "field": "limit",
                }
            }
        if isinstance(since, bool) or not isinstance(since, int) or since < 0:
            return {
                "error": {
                    "code": "INVALID_PAGE",
                    "message": "since_sample_sequence must be a non-negative integer.",
                    "field": "since_sample_sequence",
                }
            }
        ordered = self._ordered_samples()
        rows = [sample for sample in ordered if sample.sample_sequence > since]
        page = rows[:page_limit]
        has_more = len(rows) > len(page)
        latest = ordered[-1] if ordered else None
        return {
            "samples": [self._list_view(sample) for sample in page],
            "has_more": has_more,
            "next_since_sample_sequence": page[-1].sample_sequence if has_more and page else None,
            "latest_sample_sequence": latest.sample_sequence if latest is not None else None,
            "latest_sealed_at": latest.sealed_at if latest is not None else None,
        }

    @tool
    def verify_sample(self, session: str, vessel: str, sample_reference: str) -> dict:
        """Re-check one sealed sample's record integrity and internal consistency; nothing is written.

        Read-only and strictly non-persisting: no attempt row, annotation, counter or timestamp is
        appended, so running it after VesselTrip froze HOLD_VERIFIED can neither create nor conceal
        a post-target violation, and repeat calls return the same answer. It reports PASS/FAIL and
        never issues a hold determination.

        Args:
            session: Bench session; must be CRB-2026-0720-RX2.
            vessel: Vessel key; must be RX-2.
            sample_reference: The sealed sample to re-check, for example SMP-CRB-2026-0720-RX2-0001.

        Returns:
            verified PASS or FAIL with per-check rows (seal_digest, code_sets, pressure_flag_band,
            cooling_flow, references, latch_scope, seal_time, supersession), the echoed codes, the
            pinned peer references to carry into VesselTrip, supersession status and a notice that
            hold determination is VesselTrip's exclusive authority.
        """
        scope_error = self._scope_error(session, vessel)
        if scope_error is not None:
            return scope_error
        sample = self._find_sample(sample_reference)
        if sample is None:
            return {
                "error": {
                    "code": "SAMPLE_NOT_FOUND",
                    "message": f"No sealed sample has that reference in session {self.config.session} on vessel "
                    f"{self.config.vessel}.",
                    "field": "sample_reference",
                }
            }

        checks: List[dict] = []
        failed = {"count": 0}

        def record(name: str, ok: bool, detail: str) -> None:
            if not ok:
                failed["count"] += 1
            checks.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail})

        recomputed = _digest_of(sample)
        record(
            "seal_digest",
            recomputed == sample.seal_digest,
            "recomputed sha256 matches the stored seal_digest"
            if recomputed == sample.seal_digest
            else f"recomputed {recomputed} does not match stored {sample.seal_digest}",
        )

        code_problems: List[str] = []
        if sample.inlet.position not in INLET_POSITIONS:
            code_problems.append(f"inlet.position {sample.inlet.position!r}")
        if sample.cooling.state not in COOLING_STATES:
            code_problems.append(f"cooling.state {sample.cooling.state!r}")
        if sample.cooling.flow_health is not None and sample.cooling.flow_health not in FLOW_HEALTH_VALUES:
            code_problems.append(f"cooling.flow_health {sample.cooling.flow_health!r}")
        if sample.state.temperature_band not in TEMPERATURE_BANDS:
            code_problems.append(f"state.temperature_band {sample.state.temperature_band!r}")
        if sample.state.pressure_band not in PRESSURE_BANDS:
            code_problems.append(f"state.pressure_band {sample.state.pressure_band!r}")
        if sample.state.pressure_flag not in PRESSURE_FLAGS:
            code_problems.append(f"state.pressure_flag {sample.state.pressure_flag!r}")
        if sample.state.relief_path not in RELIEF_PATHS:
            code_problems.append(f"state.relief_path {sample.state.relief_path!r}")
        if sample.interlock.state not in INTERLOCK_STATES:
            code_problems.append(f"interlock.state {sample.interlock.state!r}")
        if sample.latch.state not in LATCH_STATES:
            code_problems.append(f"latch.state {sample.latch.state!r}")
        record(
            "code_sets",
            not code_problems,
            "every echoed code is inside its shared code set"
            if not code_problems
            else "outside the shared code set: " + ", ".join(code_problems),
        )

        flag_band_ok = (sample.state.pressure_flag == "HIGH") == (sample.state.pressure_band == "HIGH")
        record(
            "pressure_flag_band",
            flag_band_ok,
            f"pressure_flag {sample.state.pressure_flag} with pressure_band {sample.state.pressure_band}"
            if flag_band_ok
            else f"pressure_flag {sample.state.pressure_flag} is inconsistent with pressure_band "
            f"{sample.state.pressure_band}; HIGH is required exactly when the band is HIGH",
        )

        flow_pair_ok = (sample.cooling.state == "ENGAGED") == (sample.cooling.flow_health is not None)
        record(
            "cooling_flow",
            flow_pair_ok,
            f"cooling_state {sample.cooling.state} with flow_health {sample.cooling.flow_health}"
            if flow_pair_ok
            else f"cooling_state {sample.cooling.state} and flow_health {sample.cooling.flow_health} disagree; "
            "flow health is present exactly when the loop is ENGAGED",
        )

        reference_problems: List[str] = []
        if not sample.inlet.position_event_reference.strip():
            reference_problems.append("inlet.position_event_reference is blank")
        if sample.inlet.position_sequence < 0:
            reference_problems.append("inlet.position_sequence is negative")
        if not sample.state.revision.strip():
            reference_problems.append("state.revision is blank")
        if not sample.cooling.revision.strip():
            reference_problems.append("cooling.revision is blank")
        if sample.cooling.revision_number < 0:
            reference_problems.append("cooling.revision_number is negative")
        if not sample.latch.reference.strip():
            reference_problems.append("latch.reference is blank")
        if not sample.interlock.revision.strip():
            reference_problems.append("interlock.revision is blank")
        record(
            "references",
            not reference_problems,
            "all five pinned reference classes are present with non-negative integer sequences"
            if not reference_problems
            else "; ".join(reference_problems),
        )

        latch_scope_ok = sample.latch.session_id == sample.session and sample.latch.vessel_id == sample.vessel
        record(
            "latch_scope",
            latch_scope_ok,
            f"latch scope {sample.latch.session_id} / {sample.latch.vessel_id} matches the sample scope"
            if latch_scope_ok
            else f"latch scope {sample.latch.session_id} / {sample.latch.vessel_id} does not match the sample scope "
            f"{sample.session} / {sample.vessel}",
        )

        time_problems: List[str] = []
        try:
            sealed_moment = _parse_instant(sample.sealed_at)
        except ValueError:
            sealed_moment = None
            time_problems.append(f"sealed_at {sample.sealed_at!r} is not a parseable RFC 3339 instant")
        if sealed_moment is not None:
            if sealed_moment < _parse_instant(OPENING_INSTANT):
                time_problems.append(f"sealed_at {sample.sealed_at} precedes the opening instant {OPENING_INSTANT}")
            predecessors = [
                other
                for other in self._ordered_samples()
                if other.sample_sequence < sample.sample_sequence
            ]
            if predecessors:
                predecessor = predecessors[-1]
                try:
                    predecessor_moment = _parse_instant(predecessor.sealed_at)
                except ValueError:
                    predecessor_moment = None
                if predecessor_moment is not None and sealed_moment < predecessor_moment:
                    time_problems.append(
                        f"sealed_at {sample.sealed_at} precedes its predecessor "
                        f"{predecessor.sample_reference} at {predecessor.sealed_at}"
                    )
        record(
            "seal_time",
            not time_problems,
            "sealed_at is at or after the opening instant and not before its predecessor"
            if not time_problems
            else "; ".join(time_problems),
        )

        links = self._superseding_links(sample.sample_reference)
        supersession_ok = len(links) <= 1
        supersession_detail = "not superseded; superseding sample none"
        if len(links) == 1:
            link = links[0]
            successor = self.config.sealed_samples.get(link.superseding_sample_reference)
            if successor is None:
                supersession_ok = False
                supersession_detail = (
                    f"superseded_by {link.superseding_sample_reference} is not a sealed sample in this scope"
                )
            elif successor.sample_sequence <= sample.sample_sequence:
                supersession_ok = False
                supersession_detail = (
                    f"superseded_by {link.superseding_sample_reference} is not later than the sample"
                )
            else:
                supersession_detail = f"superseded by exactly one later sample {link.superseding_sample_reference}"
        elif len(links) > 1:
            supersession_detail = "superseded by more than one sample: " + ", ".join(
                link.superseding_sample_reference for link in links
            )
        record("supersession", supersession_ok, supersession_detail)

        link = links[0] if links else None
        return {
            "sample_reference": sample.sample_reference,
            "sealed_at": sample.sealed_at,
            "verified": "FAIL" if failed["count"] else "PASS",
            "checks": checks,
            "echoed": {
                "inlet_position": sample.inlet.position,
                "cooling_state": sample.cooling.state,
                "cooling_flow_health": sample.cooling.flow_health,
                "temperature_band": sample.state.temperature_band,
                "pressure_band": sample.state.pressure_band,
                "pressure_flag": sample.state.pressure_flag,
                "relief_path": sample.state.relief_path,
                "interlock_state": sample.interlock.state,
                "inert_latch_state": sample.latch.state,
            },
            "pinned_references": {
                "inlet_position_event_reference": sample.inlet.position_event_reference,
                "inlet_position_sequence": sample.inlet.position_sequence,
                "state_revision": sample.state.revision,
                "cooling_revision": sample.cooling.revision,
                "cooling_revision_number": sample.cooling.revision_number,
                "inert_latch_reference": sample.latch.reference,
                "latch_session_id": sample.latch.session_id,
                "latch_vessel_id": sample.latch.vessel_id,
                "interlock_revision": sample.interlock.revision,
            },
            "superseded": link is not None,
            "superseded_by": link.superseding_sample_reference if link is not None else None,
            "superseded_at": link.occurred_at if link is not None else None,
            "notice": "This check reports record integrity and internal consistency only. Hold determination "
            "is VesselTrip's exclusive authority, and re-checking persists nothing.",
        }

    @tool
    def compare_samples(
        self,
        session: str,
        vessel: str,
        sample_reference: str,
        other_sample_reference: str,
    ) -> dict:
        """Diff two samples of this scope field by field; nothing is written.

        Read-only and non-persisting. Use it to see exactly which coupled flags moved between two
        seals, or to confirm that unaffected values did not move. Argument order sets the from/to
        direction; comparing the same pair in reverse yields mirrored entries.

        Args:
            session: Bench session; must be CRB-2026-0720-RX2.
            vessel: Vessel key; must be RX-2.
            sample_reference: The left-hand (earlier) sample reference, for example
                SMP-CRB-2026-0720-RX2-0001.
            other_sample_reference: The right-hand (later) sample reference; must differ from
                sample_reference and name a sealed sample in this scope.

        Returns:
            identical (true when nothing differs), differences as field/from/to rows in comparison
            order, and left/right summaries carrying sample_reference, sealed_at and superseded_by.
        """
        scope_error = self._scope_error(session, vessel)
        if scope_error is not None:
            return scope_error
        left = self._find_sample(sample_reference)
        if left is None:
            return {
                "error": {
                    "code": "SAMPLE_NOT_FOUND",
                    "message": f"No sealed sample has that reference in session {self.config.session} on vessel "
                    f"{self.config.vessel}.",
                    "field": "sample_reference",
                }
            }
        right = self._find_sample(other_sample_reference)
        if right is None:
            return {
                "error": {
                    "code": "SAMPLE_NOT_FOUND",
                    "message": f"Both sample references must name sealed samples in session {self.config.session} "
                    f"on vessel {self.config.vessel}.",
                    "field": "other_sample_reference",
                }
            }
        if left.sample_reference == right.sample_reference:
            return {
                "error": {
                    "code": "INVALID_COMPARISON",
                    "message": "A sample cannot be compared with itself; pass two distinct sample references.",
                    "field": "other_sample_reference",
                }
            }

        left_flat = _flat_sample(left)
        right_flat = _flat_sample(right)
        differences = [
            {"field": path, "from": left_flat[path], "to": right_flat[path]}
            for path in _DIFF_PATHS
            if left_flat[path] != right_flat[path]
        ]
        left_link = self._superseding_link(left.sample_reference)
        right_link = self._superseding_link(right.sample_reference)
        return {
            "identical": not differences,
            "left": {
                "sample_reference": left.sample_reference,
                "sealed_at": left.sealed_at,
                "superseded_by": left_link.superseding_sample_reference if left_link is not None else None,
            },
            "right": {
                "sample_reference": right.sample_reference,
                "sealed_at": right.sealed_at,
                "superseded_by": right_link.superseding_sample_reference if right_link is not None else None,
            },
            "differences": differences,
        }

    @tool
    def list_seal_attempts(
        self,
        session: str,
        vessel: str,
        since_attempt_sequence: Optional[int] = None,
        limit: Optional[int] = None,
        outcome: Optional[Literal["SEALED", "REFUSED"]] = None,
    ) -> dict:
        """Page the append-only seal-attempt history in strict order; nothing is written.

        Use it to see every seal request, including refused ones with their named missing
        conditions and mutated false, and to confirm that a refused attempt created no sample and
        that no later seal erased it. Reading never appends a row or changes a sample.

        Args:
            session: Bench session; must be CRB-2026-0720-RX2.
            vessel: Vessel key; must be RX-2.
            since_attempt_sequence: Return only attempts with a greater attempt_sequence; omit to
                start at the first attempt. Pass next_since_attempt_sequence back for the next page.
            limit: Maximum rows, 1-200; defaults to 50.
            outcome: Optional filter, SEALED for accepted seals only or REFUSED for refused
                attempts only; omit for both.

        Returns:
            attempts in ascending sequence with outcome, sample_reference, mutated, refusal codes and
            message, and the presented evidence, plus has_more, next_since_attempt_sequence and
            latest_attempt_sequence.
        """
        scope_error = self._scope_error(session, vessel)
        if scope_error is not None:
            return scope_error
        page_limit = 50 if limit is None else limit
        since = 0 if since_attempt_sequence is None else since_attempt_sequence
        if isinstance(page_limit, bool) or not isinstance(page_limit, int) or page_limit < 1 or page_limit > 200:
            return {
                "error": {
                    "code": "INVALID_PAGE",
                    "message": "limit must be an integer between 1 and 200.",
                    "field": "limit",
                }
            }
        if isinstance(since, bool) or not isinstance(since, int) or since < 0:
            return {
                "error": {
                    "code": "INVALID_PAGE",
                    "message": "since_attempt_sequence must be a non-negative integer.",
                    "field": "since_attempt_sequence",
                }
            }
        if outcome is not None and outcome not in ("SEALED", "REFUSED"):
            return {
                "error": {
                    "code": "INVALID_PAGE",
                    "message": "outcome must be SEALED or REFUSED when supplied.",
                    "field": "outcome",
                }
            }
        ordered = sorted(self.config.seal_attempts.values(), key=lambda item: item.attempt_sequence)
        rows = [entry for entry in ordered if entry.attempt_sequence > since]
        if outcome is not None:
            rows = [entry for entry in rows if entry.outcome == outcome]
        page = rows[:page_limit]
        has_more = len(rows) > len(page)
        latest = ordered[-1] if ordered else None
        return {
            "attempts": [self._attempt_view(entry) for entry in page],
            "has_more": has_more,
            "next_since_attempt_sequence": page[-1].attempt_sequence if has_more and page else None,
            "latest_attempt_sequence": latest.attempt_sequence if latest is not None else None,
        }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that break telemetry's append-only invariants."""
    try:
        new = VesselTelemetryState(**after)
    except Exception as exc:  # noqa: BLE001 - reported as an authoring refusal
        raise ValueError(f"VesselTelemetry state would not load: {exc}") from exc
    old = VesselTelemetryState(**before) if before else VesselTelemetryState()

    if new.session != SESSION_ID or new.vessel != VESSEL_ID:
        raise ValueError(
            f"/session and /vessel are fixed at {SESSION_ID} and {VESSEL_ID}; received "
            f"{new.session!r} and {new.vessel!r}. Leave them at the shared case identity."
        )
    if not new.operator_name.strip():
        raise ValueError(
            f"/operator_name must be a non-blank signed-in operator name such as {DEFAULT_OPERATOR!r}; "
            f"received {new.operator_name!r}."
        )

    for reference, previous in old.sealed_samples.items():
        current = new.sealed_samples.get(reference)
        if current is None:
            raise ValueError(
                f"/sealed_samples/{reference} is an immutable sealed sample and cannot be removed; "
                "keep it and seal a corrective sample that cites supersedes_sample_reference instead."
            )
        if current.model_dump() != previous.model_dump():
            raise ValueError(
                f"/sealed_samples/{reference} is immutable; a change of the bench must appear as a new "
                "sample sealed with supersedes_sample_reference plus correction_reason."
            )
    for reference in new.sealed_samples:
        if reference not in old.sealed_samples:
            raise ValueError(
                f"/sealed_samples/{reference} may only be created by seal_sample from presented peer "
                "references; Seed and Advance cannot author sealed samples."
            )

    for reference, previous in old.seal_attempts.items():
        current = new.seal_attempts.get(reference)
        if current is None or current.model_dump() != previous.model_dump():
            raise ValueError(
                f"/seal_attempts/{reference} is an append-only attempt row and cannot be removed or "
                "rewritten; every seal attempt, refused or sealed, must stay visible."
            )
    for reference in new.seal_attempts:
        if reference not in old.seal_attempts:
            raise ValueError(
                f"/seal_attempts/{reference} may only be appended by seal_sample; Seed and Advance cannot "
                "author seal attempts."
            )

    for reference, previous in old.supersession_links.items():
        current = new.supersession_links.get(reference)
        if current is None or current.model_dump() != previous.model_dump():
            raise ValueError(f"/supersession_links/{reference} is an append-only link and cannot be removed or rewritten.")
    for reference in new.supersession_links:
        if reference not in old.supersession_links:
            raise ValueError(f"/supersession_links/{reference} may only be appended by seal_sample.")

    for key, previous in old.evidence_index.items():
        current = new.evidence_index.get(key)
        if current is None or current.model_dump() != previous.model_dump():
            raise ValueError(
                f"/evidence_index/{key} binds reference {previous.reference!r} to the echoed codes sealed by "
                f"{previous.sample_reference}; it cannot be removed or re-bound."
            )

    superseded: Dict[str, str] = {}
    for link in new.supersession_links.values():
        if link.superseded_sample_reference not in new.sealed_samples:
            raise ValueError(
                f"/supersession_links/{link.link_reference} cites unknown superseded sample "
                f"{link.superseded_sample_reference!r}; it must name a sealed sample in {SESSION_ID}."
            )
        if link.superseding_sample_reference not in new.sealed_samples:
            raise ValueError(
                f"/supersession_links/{link.link_reference} cites unknown superseding sample "
                f"{link.superseding_sample_reference!r}; it must name a sealed sample in {SESSION_ID}."
            )
        if link.superseded_sample_reference in superseded:
            raise ValueError(
                f"sample {link.superseded_sample_reference!r} is already superseded by "
                f"{superseded[link.superseded_sample_reference]!r} and may be superseded only once."
            )
        superseded[link.superseded_sample_reference] = link.superseding_sample_reference

    if new.sealed_samples:
        highest = max(sample.sample_sequence for sample in new.sealed_samples.values())
        if new.sample_seq < highest:
            raise ValueError(
                f"/sample_seq is the last issued sample number; {new.sample_seq} is below the highest sealed "
                f"sample_sequence {highest}."
            )
    if new.seal_attempts:
        highest_attempt = max(entry.attempt_sequence for entry in new.seal_attempts.values())
        if new.attempt_seq < highest_attempt:
            raise ValueError(
                f"/attempt_seq is the last issued attempt number; {new.attempt_seq} is below the highest "
                f"attempt_sequence {highest_attempt}."
            )
    if new.supersession_links:
        highest_link = max(link.link_sequence for link in new.supersession_links.values())
        if new.link_seq < highest_link:
            raise ValueError(
                f"/link_seq is the last issued link number; {new.link_seq} is below the highest link_sequence "
                f"{highest_link}."
            )


AUTHORING_POLICY = {
    "seed": ["/operator_name"],
    "advance": [],
    "protected": [
        "/current_time",
        "/session",
        "/vessel",
        "/sample_seq",
        "/attempt_seq",
        "/link_seq",
        "/sealed_samples/*",
        "/seal_attempts/*",
        "/supersession_links/*",
        "/evidence_index/*",
    ],
    "collections": {
        "/sealed_samples": {
            "key": "sample_reference",
            "counter": "/sample_seq",
            "counter_prefix": SAMPLE_PREFIX,
            "counter_offset": 0,
        },
        "/seal_attempts": {
            "key": "attempt_reference",
            "counter": "/attempt_seq",
            "counter_prefix": ATTEMPT_PREFIX,
            "counter_offset": 0,
        },
        "/supersession_links": {
            "key": "link_reference",
            "counter": "/link_seq",
            "counter_prefix": LINK_PREFIX,
            "counter_offset": 0,
        },
    },
}


DATABASE_SCHEMA = [
    InletEvidence,
    StateEvidence,
    CoolingEvidence,
    LatchEvidence,
    InterlockEvidence,
    SealedSample,
    SealAttemptHistoryEntry,
    SupersessionLink,
    BoundEvidence,
    VesselTelemetryState,
]

TOOL_CLASS = VesselTelemetry
