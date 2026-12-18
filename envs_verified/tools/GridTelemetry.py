"""GridTelemetry member environment for the SubstationSwitch ecosystem.

Telemetry console for Copper Basin Electric Cooperative's Ocotillo Substation,
Bay 4, feeder F-12 (telemetry point FDR-12), rehearsal of switching order
SO-2026-0721-04. The derived load in MW and the source-bus / feeder energized
flags are a pure function of the accepted BKR-104, DS-1042 and GRD-1042 switch
receipts journaled through record_switch_receipt; every other public tool is
read-only.
"""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --- shared ecosystem constants ------------------------------------------------
ORDER_REF = "SO-2026-0721-04"
POINT_REF = "FDR-12"
SUBSTATION = "Ocotillo Substation"
BAY = "Bay 4"
FEEDER = "F-12"
TIMEZONE = "America/Phoenix"
TIMEZONE_NOTE = "MST, UTC-7, no daylight saving time"
RULESET_REF = "CBT-F12-DERIVE-v1"
RULESET_VERSION = "1.0"
WINDOW_START = "2026-07-21T15:00:00+00:00"
WINDOW_END = "2026-07-21T18:00:00+00:00"
WINDOW_LOCAL = "2026-07-21 08:00-11:00 MST"
OPENING_TIME = "2026-07-21T15:10:00+00:00"

BREAKER_DEVICE = "BKR-104"
ISOLATOR_DEVICE = "DS-1042"
GROUND_DEVICE = "GRD-1042"

ACTION_VOCAB: Tuple[str, ...] = ("OPEN_BREAKER", "OPEN_ISOLATOR", "APPLY_GROUND")
DEVICE_ACTIONS: Dict[str, str] = {
    BREAKER_DEVICE: "OPEN_BREAKER",
    ISOLATOR_DEVICE: "OPEN_ISOLATOR",
    GROUND_DEVICE: "APPLY_GROUND",
}
DEVICE_POSITIONS: Dict[str, Tuple[str, ...]] = {
    BREAKER_DEVICE: ("CLOSED", "OPEN"),
    ISOLATOR_DEVICE: ("CLOSED", "OPEN"),
    GROUND_DEVICE: ("APPLIED", "REMOVED"),
}
DEVICE_CONSOLES: Dict[str, str] = {
    BREAKER_DEVICE: "GRID_BREAKER",
    ISOLATOR_DEVICE: "GRID_ISOLATOR",
    GROUND_DEVICE: "GRID_GROUND",
}
POSITION_KEYS: Dict[str, str] = {
    BREAKER_DEVICE: "breaker",
    ISOLATOR_DEVICE: "isolator",
    GROUND_DEVICE: "ground",
}
EXPECTED_STEPS: Tuple[Tuple[str, str, str], ...] = (
    ("OPEN_BREAKER", BREAKER_DEVICE, "OPEN"),
    ("OPEN_ISOLATOR", ISOLATOR_DEVICE, "OPEN"),
    ("APPLY_GROUND", GROUND_DEVICE, "APPLIED"),
)
EXPECTED_STEPS_BY_STATE: Dict[str, Tuple[str, str, str]] = {
    "INITIAL": EXPECTED_STEPS[0],
    "BREAKER_OPEN": EXPECTED_STEPS[1],
    "ISOLATED": EXPECTED_STEPS[2],
}
SIGNAL_REFS: Tuple[str, ...] = ("load_mw", "feeder_energized", "source_bus_energized")
NOMINAL_LOAD_MW = float(Decimal("4.8"))
ZERO_LOAD_MW = float(Decimal("0.0"))

#: JSON scalars accepted inside the presented switch receipt object.
JSONScalar = Union[str, int, float, bool, None]


# --- shared helpers ------------------------------------------------------------
def _parse_instant(text: str) -> Optional[datetime]:
    """Parse an ISO-8601 date-time carrying an offset; return a UTC instant."""
    if not isinstance(text, str):
        return None
    raw = text.strip()
    if not raw:
        return None
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _derive_flags(breaker: str, isolator: str) -> Tuple[float, bool, bool]:
    """Return (load_mw, feeder_energized, source_bus_energized) for two positions.

    FDR-12 carries 4.8 MW and is energized only while BKR-104 and DS-1042 are both
    CLOSED. The Bay 4 source bus sits upstream of BKR-104, so it stays energized.
    """
    loaded = breaker == "CLOSED" and isolator == "CLOSED"
    load_mw = NOMINAL_LOAD_MW if loaded else ZERO_LOAD_MW
    return load_mw, loaded, True


# --- entities ------------------------------------------------------------------
class SignalQuality(BaseModel):
    """IEC 61850-7-3 style quality of one derived telemetry signal."""

    validity: Literal["GOOD", "INVALID"] = "GOOD"
    source: Literal["SUBSTITUTED", "MEASURED"] = "SUBSTITUTED"


class SignalDefinition(BaseModel):
    """Static catalogue row describing one FDR-12 signal."""

    signal_ref: Literal["load_mw", "feeder_energized", "source_bus_energized"]
    kind: Literal["ANALOG", "SINGLE_POINT"]
    description: str
    unit: Optional[str] = None
    decimals: Optional[int] = None
    nominal_mw: Optional[float] = None
    allowed_mw: List[float] = Field(default_factory=list)
    constant_value: Optional[bool] = None


def _default_signals() -> List[SignalDefinition]:
    return [
        SignalDefinition(
            signal_ref="load_mw",
            kind="ANALOG",
            description="Derived feeder F-12 demand",
            unit="MW",
            decimals=1,
            nominal_mw=NOMINAL_LOAD_MW,
            allowed_mw=[NOMINAL_LOAD_MW, ZERO_LOAD_MW],
        ),
        SignalDefinition(
            signal_ref="feeder_energized",
            kind="SINGLE_POINT",
            description="Derived feeder F-12 energization indication",
        ),
        SignalDefinition(
            signal_ref="source_bus_energized",
            kind="SINGLE_POINT",
            description="Bay 4 source bus energization indication, upstream of BKR-104",
            constant_value=True,
        ),
    ]


class TelemetryPoint(BaseModel):
    """The single simulated measurement point owned by this console."""

    point_ref: str = POINT_REF
    point_name: str = "Ocotillo Bay 4 feeder F-12 demand and energization"
    order_ref: str = ORDER_REF
    substation: str = SUBSTATION
    bay: str = BAY
    feeder: str = FEEDER
    timezone: str = TIMEZONE
    timezone_note: str = TIMEZONE_NOTE
    device_bindings: Dict[str, str] = Field(default_factory=lambda: dict(DEVICE_ACTIONS))
    signal_definitions: List[SignalDefinition] = Field(default_factory=_default_signals)
    ruleset_ref: str = RULESET_REF
    ruleset_version: str = RULESET_VERSION
    window_start: str = WINDOW_START
    window_end: str = WINDOW_END
    window_local: str = WINDOW_LOCAL


class PositionVector(BaseModel):
    """Derived view of the three switch positions and the receipt behind each."""

    breaker: Literal["CLOSED", "OPEN"] = "CLOSED"
    isolator: Literal["CLOSED", "OPEN"] = "CLOSED"
    ground: Literal["APPLIED", "REMOVED"] = "REMOVED"
    established_by: Dict[str, Optional[str]] = Field(
        default_factory=lambda: {
            BREAKER_DEVICE: None,
            ISOLATOR_DEVICE: None,
            GROUND_DEVICE: None,
        }
    )


def _derive_state(positions: PositionVector, latched: bool) -> str:
    """Derivation state name for a position vector."""
    if latched:
        return "DEVIATED"
    if positions.breaker == "OPEN" and positions.isolator == "OPEN":
        if positions.ground == "APPLIED":
            return "GROUNDED"
        return "ISOLATED"
    if positions.breaker == "OPEN":
        return "BREAKER_OPEN"
    return "INITIAL"


class SwitchReceipt(BaseModel):
    """Immutable ingested copy of one peer switch console mutation record."""

    receipt_ref: str
    receipt_seq: int
    order_ref: str
    device_ref: str
    action_code: str
    permit_ref: str
    event_time: str
    result: Literal["RECORDED", "DEVIATION_RECORDED"]
    snapshot_seq: int
    ingested_at: str
    point_ref: str = POINT_REF
    prior_position: Optional[str] = None
    new_position: Optional[str] = None
    source_console: Optional[
        Literal["GRID_BREAKER", "GRID_ISOLATOR", "GRID_GROUND"]
    ] = None
    mutation_seq: Optional[int] = None
    basis_snapshot_seq: Optional[int] = None
    deviation_class: Optional[Literal["EXTRA_ACTION"]] = None


def _default_quality() -> Dict[str, SignalQuality]:
    return {signal: SignalQuality() for signal in SIGNAL_REFS}


class TelemetrySnapshot(BaseModel):
    """Append-only derived snapshot of point FDR-12."""

    snapshot_seq: int
    load_mw: float
    feeder_energized: bool
    source_bus_energized: bool
    order_ref: str = ORDER_REF
    point_ref: str = POINT_REF
    positions: PositionVector = Field(default_factory=PositionVector)
    derived_from_receipt_refs: List[str] = Field(default_factory=list)
    derivation_state: Literal[
        "INITIAL", "BREAKER_OPEN", "ISOLATED", "GROUNDED", "DEVIATED"
    ] = "INITIAL"
    deviation_latched: bool = False
    target_viable: bool = True
    deviation_class: Optional[Literal["EXTRA_ACTION"]] = None
    latest_receipt_ref: Optional[str] = None
    quality: Dict[str, SignalQuality] = Field(default_factory=_default_quality)
    generated_at: str = OPENING_TIME


class DerivationRecord(BaseModel):
    """One append-only derivation step: receipt applied and outputs produced."""

    derivation_seq: int
    snapshot_seq: int
    receipt_ref: str
    order_ref: str
    device_ref: str
    action_code: str
    permit_ref: str
    rule_id: str
    prior_positions: PositionVector
    new_positions: PositionVector
    load_mw: float
    feeder_energized: bool
    source_bus_energized: bool
    evaluated_at: str
    deviation_class: Optional[Literal["EXTRA_ACTION"]] = None


def _opening_snapshot() -> TelemetrySnapshot:
    load_mw, feeder_energized, source_bus_energized = _derive_flags("CLOSED", "CLOSED")
    return TelemetrySnapshot(
        snapshot_seq=1,
        order_ref=ORDER_REF,
        point_ref=POINT_REF,
        load_mw=load_mw,
        feeder_energized=feeder_energized,
        source_bus_energized=source_bus_energized,
        positions=PositionVector(),
        derived_from_receipt_refs=[],
        derivation_state="INITIAL",
        deviation_latched=False,
        target_viable=True,
        quality=_default_quality(),
        generated_at=OPENING_TIME,
    )


def _default_points() -> Dict[str, TelemetryPoint]:
    return {POINT_REF: TelemetryPoint()}


def _default_snapshots() -> Dict[str, TelemetrySnapshot]:
    opening = _opening_snapshot()
    return {str(opening.snapshot_seq): opening}


class GridTelemetryState(BaseModel):
    """Complete persistent state of the GridTelemetry console."""

    current_time: str = OPENING_TIME
    points: Dict[str, TelemetryPoint] = Field(default_factory=_default_points)
    receipts: Dict[str, SwitchReceipt] = Field(default_factory=dict)
    snapshots: Dict[str, TelemetrySnapshot] = Field(default_factory=_default_snapshots)
    derivations: Dict[str, DerivationRecord] = Field(default_factory=dict)
    snapshot_seq: int = 1
    derivation_seq: int = 0
    receipt_seq: int = 0


DATABASE_SCHEMA = [
    SignalQuality,
    SignalDefinition,
    TelemetryPoint,
    PositionVector,
    SwitchReceipt,
    TelemetrySnapshot,
    DerivationRecord,
    GridTelemetryState,
]


AUTHORING_POLICY = {
    "seed": ["/points"],
    "advance": [],
    "protected": [
        "/current_time",
        "/receipts",
        "/snapshots",
        "/derivations",
        "/snapshot_seq",
        "/derivation_seq",
        "/receipt_seq",
        "/points/FDR-12/point_ref",
        "/points/FDR-12/order_ref",
        "/points/FDR-12/device_bindings",
        "/points/FDR-12/signal_definitions",
    ],
    "collections": {
        "/receipts": {"key": "receipt_ref"},
        "/snapshots": {"key": "snapshot_seq", "counter": "/snapshot_seq"},
        "/derivations": {"key": "derivation_seq", "counter": "/derivation_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of GridTelemetry state."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"authoring mode must be 'seed' or 'advance', not {mode!r}")
    try:
        state = GridTelemetryState(**after)
    except Exception as exc:  # noqa: BLE001 - surface a readable authoring error
        raise ValueError(f"GridTelemetry state does not load: {exc}") from exc

    point = state.points.get(POINT_REF)
    if point is None:
        raise ValueError(
            f"/points must keep the {POINT_REF} telemetry point of order {ORDER_REF}; "
            f"add /points/{POINT_REF} or restore the opening fixture"
        )
    if point.point_ref != POINT_REF or point.order_ref != ORDER_REF:
        raise ValueError(
            f"/points/{POINT_REF} must keep point_ref {POINT_REF!r} and order_ref "
            f"{ORDER_REF!r}; got {point.point_ref!r} and {point.order_ref!r}"
        )
    if dict(point.device_bindings) != DEVICE_ACTIONS:
        raise ValueError(
            f"/points/{POINT_REF}/device_bindings must stay {DEVICE_ACTIONS}; "
            f"got {dict(point.device_bindings)}"
        )

    if not state.snapshots:
        raise ValueError(
            f"/snapshots must keep the opening snapshot seq 1 for {POINT_REF}; the "
            f"console has no state to read without it"
        )
    snapshot_seqs: Dict[int, TelemetrySnapshot] = {}
    for key, snapshot in state.snapshots.items():
        if str(snapshot.snapshot_seq) != key:
            raise ValueError(
                f"snapshot row {key!r} must be stored under its snapshot_seq; got "
                f"{snapshot.snapshot_seq}"
            )
        if snapshot.order_ref != ORDER_REF or snapshot.point_ref != POINT_REF:
            raise ValueError(
                f"snapshot {key} must keep order_ref {ORDER_REF} and point_ref "
                f"{POINT_REF}; got {snapshot.order_ref!r} and {snapshot.point_ref!r}"
            )
        load_mw, feeder_energized, source_bus_energized = _derive_flags(
            snapshot.positions.breaker, snapshot.positions.isolator
        )
        if (
            snapshot.load_mw != load_mw
            or snapshot.feeder_energized is not feeder_energized
            or snapshot.source_bus_energized is not source_bus_energized
        ):
            raise ValueError(
                f"snapshot {key} flags must equal the derived values load {load_mw} MW, "
                f"feeder_energized {feeder_energized}, source_bus_energized "
                f"{source_bus_energized} for breaker {snapshot.positions.breaker} and "
                f"isolator {snapshot.positions.isolator}; got load {snapshot.load_mw} MW, "
                f"feeder_energized {snapshot.feeder_energized}, source_bus_energized "
                f"{snapshot.source_bus_energized}"
            )
        snapshot_seqs[snapshot.snapshot_seq] = snapshot
        for ref in snapshot.derived_from_receipt_refs:
            if ref not in state.receipts:
                raise ValueError(
                    f"snapshot {key} derives from receipt {ref!r} that is absent from "
                    f"/receipts; add the receipt row or drop the reference"
                )

    for key, receipt in state.receipts.items():
        if receipt.receipt_ref != key:
            raise ValueError(
                f"receipt row {key!r} must be stored under its receipt_ref; got "
                f"{receipt.receipt_ref!r}"
            )
        if receipt.order_ref != ORDER_REF:
            raise ValueError(
                f"receipt {key} must reference order {ORDER_REF}; got "
                f"{receipt.order_ref!r}"
            )
        if receipt.snapshot_seq not in snapshot_seqs:
            raise ValueError(
                f"receipt {key} names snapshot_seq {receipt.snapshot_seq} which does not "
                f"exist; add that snapshot or correct the receipt row"
            )

    for key, derivation in state.derivations.items():
        if str(derivation.derivation_seq) != key:
            raise ValueError(
                f"derivation row {key!r} must be stored under its derivation_seq; got "
                f"{derivation.derivation_seq}"
            )
        if derivation.receipt_ref not in state.receipts:
            raise ValueError(
                f"derivation {key} names receipt {derivation.receipt_ref!r} that is "
                f"absent from /receipts; add the receipt row or drop the derivation"
            )
        if derivation.snapshot_seq not in snapshot_seqs:
            raise ValueError(
                f"derivation {key} names snapshot_seq {derivation.snapshot_seq} which "
                f"does not exist; add that snapshot or correct the derivation row"
            )

    highest = max(snapshot_seqs)
    if state.snapshot_seq < highest:
        raise ValueError(
            f"/snapshot_seq is {state.snapshot_seq} but the highest snapshot is {highest}; "
            f"set /snapshot_seq to at least {highest}"
        )


class GridTelemetry:
    """Telemetry operator console for Ocotillo Substation point FDR-12."""

    def __init__(self, config: dict):
        self.config = GridTelemetryState(**config)

    # --- internal helpers ---------------------------------------------------
    def _refuse(self, order_ref: str, code: str, message: str) -> dict:
        ref = order_ref if isinstance(order_ref, str) else ""
        return {
            "success": False,
            "error": code,
            "reason": code,
            "code": code,
            "status": 400,
            "message": message,
            "order_ref": ref,
        }

    def _point(self) -> Optional[TelemetryPoint]:
        return self.config.points.get(POINT_REF)

    def _require_order(self, order_ref: str) -> Optional[dict]:
        if not isinstance(order_ref, str) or not order_ref.strip():
            return self._refuse(
                "",
                "TARGET_INVALID",
                f"order_ref must be a non-blank string such as {ORDER_REF}",
            )
        if order_ref != ORDER_REF:
            return self._refuse(
                order_ref,
                "TARGET_INVALID",
                f"this console serves switching order {ORDER_REF} for point {POINT_REF}; "
                f"unknown order {order_ref!r} was presented",
            )
        if self._point() is None:
            return self._refuse(
                order_ref,
                "TARGET_INVALID",
                f"telemetry point {POINT_REF} is missing from the console state",
            )
        return None

    def _ordered_snapshots(self) -> List[TelemetrySnapshot]:
        return sorted(self.config.snapshots.values(), key=lambda s: s.snapshot_seq)

    def _latest_snapshot(self) -> TelemetrySnapshot:
        return self._ordered_snapshots()[-1]

    def _ordered_receipts(self) -> List[SwitchReceipt]:
        return sorted(self.config.receipts.values(), key=lambda r: r.receipt_seq)

    def _ordered_derivations(self) -> List[DerivationRecord]:
        return sorted(self.config.derivations.values(), key=lambda d: d.derivation_seq)

    def _next_snapshot_seq(self) -> int:
        seq = self.config.snapshot_seq + 1
        while str(seq) in self.config.snapshots:
            seq += 1
        return seq

    def _next_derivation_seq(self) -> int:
        seq = self.config.derivation_seq + 1
        while str(seq) in self.config.derivations:
            seq += 1
        return seq

    def _next_receipt_seq(self) -> int:
        used = {row.receipt_seq for row in self.config.receipts.values()}
        seq = self.config.receipt_seq + 1
        while seq in used:
            seq += 1
        return seq

    def _position_of(self, positions: PositionVector, device_ref: str) -> Optional[str]:
        key = POSITION_KEYS.get(device_ref)
        if key is None:
            return None
        return getattr(positions, key)

    def _validate_receipt_types(
        self, receipt: Dict[str, JSONScalar], order_ref: str
    ) -> Optional[dict]:
        """Check declared JSON types of a presented receipt before any lookup or write."""

        def bad(message: str) -> dict:
            return self._refuse(order_ref, "TARGET_INVALID", message)

        receipt_ref = receipt.get("receipt_ref")
        if not isinstance(receipt_ref, str) or not receipt_ref.strip():
            return bad("receipt.receipt_ref must be a non-blank string")
        presented_order = receipt.get("order_ref")
        if not isinstance(presented_order, str) or presented_order != order_ref:
            return bad(
                f"receipt.order_ref must be the presented switching order {order_ref!r}"
            )
        device_ref = receipt.get("device_ref")
        if not isinstance(device_ref, str) or not device_ref.strip():
            return bad("receipt.device_ref must be a non-blank string such as BKR-104")
        action_code = receipt.get("action_code")
        if not isinstance(action_code, str) or not action_code.strip():
            return bad(
                "receipt.action_code must be a non-blank string such as OPEN_BREAKER"
            )
        permit_ref = receipt.get("permit_ref")
        if not isinstance(permit_ref, str) or not permit_ref.strip():
            return bad(
                "receipt.permit_ref is required: carry the dispatch permission reference "
                "the source switch console consumed"
            )
        event_time = receipt.get("event_time")
        if not isinstance(event_time, str) or _parse_instant(event_time) is None:
            return bad(
                "receipt.event_time must be an ISO-8601 date-time with an offset, e.g. "
                "2026-07-21T15:14:00Z"
            )
        for key in ("prior_position", "new_position", "source_console"):
            value = receipt.get(key)
            if value is not None and not isinstance(value, str):
                return bad(f"receipt.{key} must be a string or null")
        for key in ("mutation_seq", "basis_snapshot_seq"):
            value = receipt.get(key)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, int):
                return bad(f"receipt.{key} must be an integer or null")
        return None

    def _same_receipt(
        self,
        existing: SwitchReceipt,
        order_ref: str,
        device_ref: str,
        action_code: str,
        permit_ref: str,
        prior_position: Optional[str],
        new_position: Optional[str],
        mutation_seq: Optional[int],
        basis_snapshot_seq: Optional[int],
        event_dt: Optional[datetime],
    ) -> bool:
        """True when a re-presented receipt_ref carries identical content."""
        return (
            existing.order_ref == order_ref
            and existing.device_ref == device_ref
            and existing.action_code == action_code
            and existing.permit_ref == permit_ref
            and existing.prior_position == prior_position
            and existing.new_position == new_position
            and existing.mutation_seq == mutation_seq
            and existing.basis_snapshot_seq == basis_snapshot_seq
            and _parse_instant(existing.event_time) == event_dt
        )

    def _check_receipt_sequence(
        self, latest: TelemetrySnapshot
    ) -> Tuple[bool, Optional[str], str]:
        """Check that the latest snapshot derives from exactly the three expected receipts."""
        refs = list(latest.derived_from_receipt_refs)
        if len(refs) != 3:
            tail = refs[-1] if refs else (latest.latest_receipt_ref or None)
            return (
                False,
                tail,
                f"the latest snapshot {latest.snapshot_seq} derives from {len(refs)} "
                f"receipt(s) ({', '.join(refs) if refs else 'none'}); the target requires "
                f"exactly the accepted OPEN_BREAKER BKR-104, OPEN_ISOLATOR DS-1042 and "
                f"APPLY_GROUND GRD-1042 receipts in that order",
            )
        for (action, device, position), ref in zip(EXPECTED_STEPS, refs):
            row = self.config.receipts.get(ref)
            if row is None:
                return False, ref, f"derived receipt {ref!r} is absent from the telemetry journal"
            if row.result != "RECORDED":
                return (
                    False,
                    ref,
                    f"receipt {ref} was journaled as {row.result}; the target requires an "
                    f"accepted switching step",
                )
            if (row.action_code, row.device_ref, row.new_position) != (
                action,
                device,
                position,
            ):
                return (
                    False,
                    ref,
                    f"receipt {ref} carries {row.action_code} {row.device_ref} -> "
                    f"{row.new_position}; expected {action} {device} -> {position}",
                )
            if not row.permit_ref.strip():
                return False, ref, f"receipt {ref} carries no permit_ref"
        positions = latest.positions
        if (
            positions.breaker != "OPEN"
            or positions.isolator != "OPEN"
            or positions.ground != "APPLIED"
        ):
            return (
                False,
                latest.latest_receipt_ref or f"SNAPSHOT-{latest.snapshot_seq}",
                f"latest derived positions are breaker {positions.breaker}, isolator "
                f"{positions.isolator}, ground {positions.ground}; expected OPEN, OPEN, "
                f"APPLIED",
            )
        return True, None, ""

    def _check_no_deviation(self) -> Tuple[bool, Optional[str], str]:
        """Check that no deviation is latched anywhere in the journal."""
        for snapshot in self._ordered_snapshots():
            if snapshot.deviation_latched:
                ref = snapshot.latest_receipt_ref or f"SNAPSHOT-{snapshot.snapshot_seq}"
                return (
                    False,
                    ref,
                    f"snapshot {snapshot.snapshot_seq} latched deviation "
                    f"{snapshot.deviation_class} from receipt {ref}; an extra switch action "
                    f"permanently fails the target even if the positions are later restored",
                )
        for derivation in self._ordered_derivations():
            if derivation.deviation_class is not None:
                return (
                    False,
                    derivation.receipt_ref,
                    f"derivation {derivation.derivation_seq} journaled receipt "
                    f"{derivation.receipt_ref} as {derivation.deviation_class}; the target "
                    f"admits only the three accepted switching actions",
                )
        return True, None, ""

    # --- payload serializers ------------------------------------------------
    def _positions_payload(self, positions: PositionVector) -> dict:
        return {
            "breaker": positions.breaker,
            "isolator": positions.isolator,
            "ground": positions.ground,
            "established_by": dict(positions.established_by),
        }

    def _snapshot_payload(self, snapshot: TelemetrySnapshot) -> dict:
        quality: Dict[str, dict] = {}
        for signal in SIGNAL_REFS:
            row = snapshot.quality.get(signal)
            if row is None:
                quality[signal] = {"validity": "INVALID", "source": "SUBSTITUTED"}
            else:
                quality[signal] = {"validity": row.validity, "source": row.source}
        return {
            "snapshot_seq": snapshot.snapshot_seq,
            "order_ref": snapshot.order_ref,
            "point_ref": snapshot.point_ref,
            "load_mw": snapshot.load_mw,
            "load_unit": "MW",
            "feeder_energized": snapshot.feeder_energized,
            "source_bus_energized": snapshot.source_bus_energized,
            "positions": self._positions_payload(snapshot.positions),
            "derived_from_receipt_refs": list(snapshot.derived_from_receipt_refs),
            "derivation_state": snapshot.derivation_state,
            "deviation_latched": snapshot.deviation_latched,
            "target_viable": snapshot.target_viable,
            "deviation_class": snapshot.deviation_class,
            "latest_receipt_ref": snapshot.latest_receipt_ref,
            "quality": quality,
            "generated_at": snapshot.generated_at,
        }

    def _receipt_payload(self, receipt: SwitchReceipt) -> dict:
        return {
            "receipt_ref": receipt.receipt_ref,
            "receipt_seq": receipt.receipt_seq,
            "order_ref": receipt.order_ref,
            "point_ref": receipt.point_ref,
            "device_ref": receipt.device_ref,
            "action_code": receipt.action_code,
            "permit_ref": receipt.permit_ref,
            "prior_position": receipt.prior_position,
            "new_position": receipt.new_position,
            "event_time": receipt.event_time,
            "source_console": receipt.source_console,
            "mutation_seq": receipt.mutation_seq,
            "basis_snapshot_seq": receipt.basis_snapshot_seq,
            "result": receipt.result,
            "deviation_class": receipt.deviation_class,
            "snapshot_seq": receipt.snapshot_seq,
            "ingested_at": receipt.ingested_at,
        }

    def _derivation_payload(self, derivation: DerivationRecord) -> dict:
        return {
            "derivation_seq": derivation.derivation_seq,
            "snapshot_seq": derivation.snapshot_seq,
            "receipt_ref": derivation.receipt_ref,
            "order_ref": derivation.order_ref,
            "device_ref": derivation.device_ref,
            "action_code": derivation.action_code,
            "permit_ref": derivation.permit_ref,
            "rule_id": derivation.rule_id,
            "prior_positions": {
                "breaker": derivation.prior_positions.breaker,
                "isolator": derivation.prior_positions.isolator,
                "ground": derivation.prior_positions.ground,
            },
            "new_positions": {
                "breaker": derivation.new_positions.breaker,
                "isolator": derivation.new_positions.isolator,
                "ground": derivation.new_positions.ground,
            },
            "load_mw": derivation.load_mw,
            "feeder_energized": derivation.feeder_energized,
            "source_bus_energized": derivation.source_bus_energized,
            "deviation_class": derivation.deviation_class,
            "evaluated_at": derivation.evaluated_at,
        }

    # --- public tools -------------------------------------------------------
    @tool
    def get_telemetry_console(self, order_ref: str) -> dict:
        """Open the Ocotillo FDR-12 telemetry console for a switching order and read where it stands.

        Read-only case discovery: confirms the order identity and window, the point
        definition, device bindings and signal catalogue, then reports the current
        snapshot (flags, positions, derivation state, latched deviation) and the size
        of the receipt journal, so the operator can verify the same order, bay and
        point before and after every switching step.

        Args:
            order_ref: Switching order reference, e.g. "SO-2026-0721-04".

        Returns:
            Dict with "order", "point" (bindings, signal catalogue, ruleset), "current_snapshot"
            (snapshot_seq, load_mw, feeder_energized, source_bus_energized, positions,
            derived_from_receipt_refs), "receipt_journal" (every ingested receipt row with
            event_time, source_console, mutation_seq, basis_snapshot_seq and result) and the
            expected switching steps.
        """
        error = self._require_order(order_ref)
        if error is not None:
            return error
        point = self._point()
        latest = self._latest_snapshot()
        return {
            "success": True,
            "order_ref": ORDER_REF,
            "order": {
                "order_ref": ORDER_REF,
                "substation": point.substation,
                "bay": point.bay,
                "feeder": point.feeder,
                "timezone": point.timezone,
                "timezone_note": point.timezone_note,
                "window_start": point.window_start,
                "window_end": point.window_end,
                "window_local": point.window_local,
            },
            "point": {
                "point_ref": point.point_ref,
                "point_name": point.point_name,
                "device_bindings": dict(point.device_bindings),
                "device_positions": {d: list(p) for d, p in DEVICE_POSITIONS.items()},
                "signal_definitions": [s.model_dump() for s in point.signal_definitions],
                "ruleset_ref": point.ruleset_ref,
                "ruleset_version": point.ruleset_version,
            },
            "current_snapshot": self._snapshot_payload(latest),
            "receipt_journal_size": len(self.config.receipts),
            "receipt_refs": [row.receipt_ref for row in self._ordered_receipts()],
            "receipt_journal": [
                self._receipt_payload(row) for row in self._ordered_receipts()
            ],
            "derivation_count": len(self.config.derivations),
            "expected_switching_steps": [
                {
                    "step": index + 1,
                    "action_code": action,
                    "device_ref": device,
                    "resulting_position": position,
                }
                for index, (action, device, position) in enumerate(EXPECTED_STEPS)
            ],
            "refusal_reason_codes": ["TARGET_INVALID", "WINDOW_CLOSED", "ALREADY_AT_POSITION"],
        }

    @tool
    def read_feeder_snapshot(self, order_ref: str, snapshot_seq: Optional[int] = None) -> dict:
        """Read the latest (or a named earlier) derived FDR-12 snapshot without changing anything.

        A read of static values, not an event: it never appends a derivation, never
        moves a switch and never advances snapshot_seq, so it is safe to run as often
        as the operator likes. Use it to inspect the flags, the derived positions and
        the receipt sequence behind them.

        Args:
            order_ref: Switching order reference, e.g. "SO-2026-0721-04".
            snapshot_seq: Optional snapshot sequence number to re-read; omit for the latest.

        Returns:
            Dict with "snapshot": snapshot_seq, load_mw, feeder_energized, source_bus_energized,
            positions, derivation_state, deviation_latched, target_viable, derived_from_receipt_refs.
        """
        error = self._require_order(order_ref)
        if error is not None:
            return error
        if snapshot_seq is not None:
            if isinstance(snapshot_seq, bool) or not isinstance(snapshot_seq, int):
                return self._refuse(
                    order_ref,
                    "TARGET_INVALID",
                    "snapshot_seq must be an integer snapshot sequence number, or omitted "
                    "to read the latest snapshot",
                )
            snapshot = self.config.snapshots.get(str(snapshot_seq))
            if snapshot is None:
                seqs = [s.snapshot_seq for s in self._ordered_snapshots()]
                return self._refuse(
                    order_ref,
                    "TARGET_INVALID",
                    f"no snapshot {snapshot_seq} exists for order {ORDER_REF}; available "
                    f"snapshot_seq values are {seqs}",
                )
            body = self._snapshot_payload(snapshot)
            selected = snapshot_seq
        else:
            body = self._snapshot_payload(self._latest_snapshot())
            selected = body["snapshot_seq"]
        return {
            "success": True,
            "order_ref": ORDER_REF,
            "point_ref": POINT_REF,
            "snapshot_seq": selected,
            "latest_snapshot_seq": self._latest_snapshot().snapshot_seq,
            "snapshot": body,
        }

    @tool
    def record_switch_receipt(self, order_ref: str, receipt: Dict[str, JSONScalar]) -> dict:
        """Journal one accepted BKR-104, DS-1042 or GRD-1042 switch receipt and re-derive FDR-12.

        The only write on this console: it recomputes load_mw, feeder_energized and
        source_bus_energized from the resulting switch positions, appends one derivation
        and one snapshot, and returns that snapshot as the evidence to present to
        GridIsolator, GridGround or GridPermit. An identical replay of a journaled
        receipt_ref returns the original snapshot and writes nothing; a reused reference
        with different content, a bad identity, an out-of-window or stale event_time, or
        a duplicate position echo is refused with no mutation. A credible receipt that
        is out of switching order or outside the three switching actions is journaled as
        DEVIATION_RECORDED, latching deviation_latched and permanently failing the target.

        Args:
            order_ref: Switching order reference, e.g. "SO-2026-0721-04".
            receipt: Peer mutation record with required keys receipt_ref, order_ref,
                device_ref, action_code, permit_ref, prior_position, new_position and
                event_time; optional mutation_seq, basis_snapshot_seq and source_console
                (GRID_BREAKER, GRID_ISOLATOR or GRID_GROUND).

        Returns:
            Dict with "status" (RECORDED, DEVIATION_RECORDED or IDEMPOTENT_REPLAY), "snapshot"
            (snapshot_seq, load_mw, feeder_energized, source_bus_energized,
            derived_from_receipt_refs), "receipt" and "derivation"; refusals carry an "error" code.
        """
        error = self._require_order(order_ref)
        if error is not None:
            return error
        if not isinstance(receipt, dict):
            return self._refuse(
                order_ref,
                "TARGET_INVALID",
                "receipt must be a JSON object carrying the source switch console mutation record",
            )
        error = self._validate_receipt_types(receipt, order_ref)
        if error is not None:
            return error

        receipt_ref = receipt["receipt_ref"]
        device_ref = receipt["device_ref"]
        action_code = receipt["action_code"]
        permit_ref = receipt["permit_ref"]
        event_time = receipt["event_time"]
        prior_position = receipt.get("prior_position")
        new_position = receipt.get("new_position")
        mutation_seq = receipt.get("mutation_seq")
        basis_snapshot_seq = receipt.get("basis_snapshot_seq")
        provided_console = receipt.get("source_console")
        event_dt = _parse_instant(event_time)

        existing = self.config.receipts.get(receipt_ref)
        if existing is not None:
            if self._same_receipt(
                existing,
                order_ref,
                device_ref,
                action_code,
                permit_ref,
                prior_position,
                new_position,
                mutation_seq,
                basis_snapshot_seq,
                event_dt,
            ):
                original = self.config.snapshots.get(str(existing.snapshot_seq))
                if original is None:
                    return self._refuse(
                        order_ref,
                        "TARGET_INVALID",
                        f"receipt {receipt_ref} is journaled against snapshot"
                        f" {existing.snapshot_seq}, which is missing from the console",
                    )
                return {
                    "success": True,
                    "status": "IDEMPOTENT_REPLAY",
                    "accepted": existing.result == "RECORDED",
                    "order_ref": order_ref,
                    "point_ref": POINT_REF,
                    "snapshot": self._snapshot_payload(original),
                    "receipt": self._receipt_payload(existing),
                    "target_viable": original.target_viable,
                    "message": (
                        f"receipt {receipt_ref} is already journaled at snapshot"
                        f" {original.snapshot_seq}; returned the original derived snapshot"
                        f" and wrote nothing"
                    ),
                }
            return self._refuse(
                order_ref,
                "TARGET_INVALID",
                f"receipt_ref {receipt_ref!r} is already journaled with different content;"
                f" present the original receipt unchanged or use a new receipt_ref",
            )

        window_start_dt = _parse_instant(WINDOW_START)
        window_end_dt = _parse_instant(WINDOW_END)
        if event_dt < window_start_dt or event_dt > window_end_dt:
            return self._refuse(
                order_ref,
                "WINDOW_CLOSED",
                f"event_time {event_time} is outside switching order window"
                f" {WINDOW_LOCAL} ({WINDOW_START} to {WINDOW_END})",
            )

        journal = self._ordered_receipts()
        if journal:
            head = journal[-1]
            head_dt = _parse_instant(head.event_time)
            if head_dt is not None and event_dt < head_dt:
                return self._refuse(
                    order_ref,
                    "TARGET_INVALID",
                    f"event_time {event_time} is earlier than the last journaled receipt"
                    f" {head.receipt_ref} at {head.event_time}; present the peer's actual"
                    f" event_time or a receipt newer than the journal head",
                )

        if provided_console is not None and provided_console not in DEVICE_CONSOLES.values():
            return self._refuse(
                order_ref,
                "TARGET_INVALID",
                f"source_console {provided_console!r} must be GRID_BREAKER, GRID_ISOLATOR or"
                f" GRID_GROUND",
            )

        latest = self._latest_snapshot()
        positions = latest.positions.model_copy(deep=True)
        known_device = device_ref in DEVICE_ACTIONS
        in_vocab = action_code in ACTION_VOCAB
        at_or_past_terminal = (
            latest.deviation_latched or latest.derivation_state == "GROUNDED"
        )

        if in_vocab:
            if not known_device:
                bound_device = next(
                    (dev for dev, act in DEVICE_ACTIONS.items() if act == action_code),
                    "one of " + ", ".join(DEVICE_ACTIONS),
                )
                return self._refuse(
                    order_ref,
                    "TARGET_INVALID",
                    f"action {action_code} of order {ORDER_REF} is bound to {bound_device};"
                    f" device_ref {device_ref!r} is not a bound device of this order",
                )
            bound_action = DEVICE_ACTIONS[device_ref]
            if bound_action != action_code:
                return self._refuse(
                    order_ref,
                    "TARGET_INVALID",
                    f"device {device_ref} is bound to {bound_action}, not {action_code}",
                )
            current_position = self._position_of(positions, device_ref)
            allowed = DEVICE_POSITIONS[device_ref]
            if prior_position not in allowed:
                return self._refuse(
                    order_ref,
                    "TARGET_INVALID",
                    f"prior_position for {device_ref} must be one of {list(allowed)}; got"
                    f" {prior_position!r}",
                )
            if new_position not in allowed:
                return self._refuse(
                    order_ref,
                    "TARGET_INVALID",
                    f"new_position for {device_ref} must be one of {list(allowed)}; got"
                    f" {new_position!r}",
                )
            if prior_position != current_position:
                return self._refuse(
                    order_ref,
                    "TARGET_INVALID",
                    f"prior_position {prior_position} disagrees with the established"
                    f" position {current_position} of {device_ref}",
                )
            if new_position == current_position and not at_or_past_terminal:
                return self._refuse(
                    order_ref,
                    "ALREADY_AT_POSITION",
                    f"{device_ref} already reads {current_position}; a receipt echoing the"
                    f" established position is not a movement",
                )
        else:
            if known_device:
                current_position = self._position_of(positions, device_ref)
                allowed = DEVICE_POSITIONS[device_ref]
                if new_position is None:
                    return self._refuse(
                        order_ref,
                        "TARGET_INVALID",
                        f"a movement of {device_ref} must state new_position, one of"
                        f" {list(allowed)}",
                    )
                if new_position not in allowed:
                    return self._refuse(
                        order_ref,
                        "TARGET_INVALID",
                        f"new_position for {device_ref} must be one of {list(allowed)}; got"
                        f" {new_position!r}",
                    )
                if prior_position is not None and prior_position not in allowed:
                    return self._refuse(
                        order_ref,
                        "TARGET_INVALID",
                        f"prior_position for {device_ref} must be one of {list(allowed)};"
                        f" got {prior_position!r}",
                    )
                if prior_position is not None and prior_position != current_position:
                    return self._refuse(
                        order_ref,
                        "TARGET_INVALID",
                        f"prior_position {prior_position} disagrees with the established"
                        f" position {current_position} of {device_ref}",
                    )

        if provided_console is not None and known_device:
            expected_console = DEVICE_CONSOLES[device_ref]
            if provided_console != expected_console:
                return self._refuse(
                    order_ref,
                    "TARGET_INVALID",
                    f"device {device_ref} reports through {expected_console}, not"
                    f" {provided_console}",
                )
        source_console = provided_console
        if source_console is None and known_device:
            source_console = DEVICE_CONSOLES[device_ref]

        expected_step = EXPECTED_STEPS_BY_STATE.get(latest.derivation_state)
        if (
            in_vocab
            and not latest.deviation_latched
            and expected_step is not None
            and action_code == expected_step[0]
        ):
            result = "RECORDED"
            deviation_class = None
        else:
            result = "DEVIATION_RECORDED"
            deviation_class = "EXTRA_ACTION"

        if known_device and new_position is not None:
            key = POSITION_KEYS[device_ref]
            previous = getattr(positions, key)
            setattr(positions, key, new_position)
            if new_position != previous:
                positions.established_by[device_ref] = receipt_ref

        load_mw, feeder_energized, source_bus_energized = _derive_flags(
            positions.breaker, positions.isolator
        )
        latched = latest.deviation_latched or result == "DEVIATION_RECORDED"
        state_name = _derive_state(positions, latched)
        receipt_refs = list(latest.derived_from_receipt_refs) + [receipt_ref]

        new_snapshot_seq = self._next_snapshot_seq()
        new_derivation_seq = self._next_derivation_seq()
        new_receipt_seq = self._next_receipt_seq()
        rule_id = f"{RULESET_REF}/{latest.derivation_state}->{state_name}"

        receipt_row = SwitchReceipt(
            receipt_ref=receipt_ref,
            receipt_seq=new_receipt_seq,
            order_ref=order_ref,
            point_ref=POINT_REF,
            device_ref=device_ref,
            action_code=action_code,
            permit_ref=permit_ref,
            prior_position=prior_position,
            new_position=new_position,
            event_time=event_time,
            source_console=source_console,
            mutation_seq=mutation_seq,
            basis_snapshot_seq=basis_snapshot_seq,
            result=result,
            deviation_class=deviation_class,
            snapshot_seq=new_snapshot_seq,
            ingested_at=self.config.current_time,
        )
        snapshot_row = TelemetrySnapshot(
            snapshot_seq=new_snapshot_seq,
            order_ref=order_ref,
            point_ref=POINT_REF,
            load_mw=load_mw,
            feeder_energized=feeder_energized,
            source_bus_energized=source_bus_energized,
            positions=positions,
            derived_from_receipt_refs=receipt_refs,
            derivation_state=state_name,
            deviation_latched=latched,
            target_viable=not latched,
            deviation_class=deviation_class,
            latest_receipt_ref=receipt_ref,
            quality=_default_quality(),
            generated_at=self.config.current_time,
        )
        derivation_row = DerivationRecord(
            derivation_seq=new_derivation_seq,
            snapshot_seq=new_snapshot_seq,
            receipt_ref=receipt_ref,
            order_ref=order_ref,
            device_ref=device_ref,
            action_code=action_code,
            permit_ref=permit_ref,
            rule_id=rule_id,
            prior_positions=latest.positions.model_copy(deep=True),
            new_positions=positions.model_copy(deep=True),
            load_mw=load_mw,
            feeder_energized=feeder_energized,
            source_bus_energized=source_bus_energized,
            deviation_class=deviation_class,
            evaluated_at=self.config.current_time,
        )

        snapshot_payload = self._snapshot_payload(snapshot_row)
        receipt_payload = self._receipt_payload(receipt_row)
        derivation_payload = self._derivation_payload(derivation_row)

        self.config.receipts[receipt_ref] = receipt_row
        self.config.snapshots[str(new_snapshot_seq)] = snapshot_row
        self.config.derivations[str(new_derivation_seq)] = derivation_row
        self.config.snapshot_seq = new_snapshot_seq
        self.config.derivation_seq = new_derivation_seq
        self.config.receipt_seq = new_receipt_seq

        if result == "RECORDED":
            message = (
                f"{device_ref} moved {prior_position} -> {new_position}; FDR-12 now reads"
                f" {load_mw} MW, feeder_energized {str(feeder_energized).lower()},"
                f" source_bus_energized {str(source_bus_energized).lower()}"
            )
        else:
            message = (
                f"receipt {receipt_ref} ({action_code} {device_ref}) is not the next expected"
                f" switching step; journaled as {result} and latched deviation, so the"
                f" FDR-12 target is permanently false for order {ORDER_REF}"
            )
        return {
            "success": True,
            "status": result,
            "accepted": result == "RECORDED",
            "order_ref": order_ref,
            "point_ref": POINT_REF,
            "snapshot": snapshot_payload,
            "receipt": receipt_payload,
            "derivation": derivation_payload,
            "target_viable": not latched,
            "message": message,
        }

    @tool
    def list_derivations(self, order_ref: str, limit: int = 20, offset: int = 0) -> dict:
        """List the append-only FDR-12 derivation journal with the snapshot each receipt produced.

        Read-only: shows the receipt sequence behind the current flags, the derivation rule
        applied, the positions before and after, and the exact derivation where a
        deviation entered, so the operator can prove what moved the flags.

        Args:
            order_ref: Switching order reference, e.g. "SO-2026-0721-04".
            limit: Maximum derivations to return; default 20, capped at 200.
            offset: Number of derivations to skip from the start of the journal; default 0.

        Returns:
            Dict with "total", "limit", "offset", "items" (each derivation plus its "snapshot"
            and the ingested "receipt" row with event_time, source_console, mutation_seq,
            basis_snapshot_seq and result) and "next_offset", null when exhausted.
        """
        error = self._require_order(order_ref)
        if error is not None:
            return error
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            return self._refuse(
                order_ref, "TARGET_INVALID", "limit must be a positive integer"
            )
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return self._refuse(
                order_ref, "TARGET_INVALID", "offset must be a non-negative integer"
            )
        capped = min(limit, 200)
        journal = self._ordered_derivations()
        page = journal[offset : offset + capped]
        items: List[dict] = []
        for derivation in page:
            item = self._derivation_payload(derivation)
            snapshot = self.config.snapshots.get(str(derivation.snapshot_seq))
            item["snapshot"] = (
                self._snapshot_payload(snapshot) if snapshot is not None else None
            )
            receipt = self.config.receipts.get(derivation.receipt_ref)
            item["receipt"] = (
                self._receipt_payload(receipt) if receipt is not None else None
            )
            items.append(item)
        next_offset = offset + len(page)
        return {
            "success": True,
            "order_ref": order_ref,
            "point_ref": POINT_REF,
            "total": len(journal),
            "limit": capped,
            "offset": offset,
            "items": items,
            "next_offset": next_offset if next_offset < len(journal) else None,
        }

    @tool
    def check_telemetry_target(self, order_ref: str) -> dict:
        """Check the exact FDR-12 clearance target over the full journal; read-only and repeatable.

        Every clause must hold at once: load 0.0 MW, feeder de-energized, source bus
        energized, the latest snapshot derived from exactly the three accepted switch
        receipts in switching order, and no latched deviation. It never changes a flag
        or a switch, so it is safe before, during and after the clearance.

        Args:
            order_ref: Switching order reference, e.g. "SO-2026-0721-04".

        Returns:
            Dict with "passed", "clauses" (load_zero, feeder_deenergized, source_bus_energized,
            receipt_sequence, no_deviation), "clause_details", "first_deviation_ref", and
            "offending_ref"/"detail" naming the earliest deviation receipt first, plus
            "latest_snapshot_seq".
        """
        error = self._require_order(order_ref)
        if error is not None:
            return error
        latest = self._latest_snapshot()
        sequence_ok, sequence_ref, sequence_detail = self._check_receipt_sequence(latest)
        deviation_ok, deviation_ref, deviation_detail = self._check_no_deviation()
        fallback_ref = latest.latest_receipt_ref or f"SNAPSHOT-{latest.snapshot_seq}"
        checks = [
            (
                "load_zero",
                latest.load_mw == ZERO_LOAD_MW,
                fallback_ref,
                f"snapshot {latest.snapshot_seq} reads load_mw {latest.load_mw} MW; the"
                f" clearance target requires 0.0 MW",
            ),
            (
                "feeder_deenergized",
                latest.feeder_energized is False,
                fallback_ref,
                f"snapshot {latest.snapshot_seq} reads feeder_energized"
                f" {latest.feeder_energized}; the clearance target requires false",
            ),
            (
                "source_bus_energized",
                latest.source_bus_energized is True,
                fallback_ref,
                f"snapshot {latest.snapshot_seq} reads source_bus_energized"
                f" {latest.source_bus_energized}; the clearance target requires true",
            ),
            ("receipt_sequence", sequence_ok, sequence_ref, sequence_detail),
            ("no_deviation", deviation_ok, deviation_ref, deviation_detail),
        ]
        clauses: Dict[str, bool] = {}
        clause_details: Dict[str, dict] = {}
        failed: Dict[str, Tuple[str, str]] = {}
        for name, ok, ref, message in checks:
            clauses[name] = ok
            clause_details[name] = {
                "passed": ok,
                "offending_ref": None if ok else ref,
                "detail": "" if ok else message,
            }
            if not ok:
                failed[name] = (ref, message)
        passed = not failed
        offending_ref: Optional[str] = None
        detail = (
            f"order {ORDER_REF} FDR-12 target satisfied at snapshot"
            f" {latest.snapshot_seq}: 0.0 MW, feeder de-energized, source bus energized,"
            f" three accepted switch receipts in order and no latched deviation"
        )
        if failed:
            # Attribute the failure to the earliest journaled deviation first: that extra
            # action is what permanently broke the target, not a later restoring receipt.
            for name in (
                "no_deviation",
                "receipt_sequence",
                "load_zero",
                "feeder_deenergized",
                "source_bus_energized",
            ):
                if name in failed:
                    offending_ref, detail = failed[name]
                    break
            if "no_deviation" in failed and "receipt_sequence" in failed:
                detail = (
                    f"{detail} Secondary receipt-sequence failure: "
                    f"{failed['receipt_sequence'][1]}"
                )
        return {
            "success": True,
            "order_ref": order_ref,
            "point_ref": POINT_REF,
            "passed": passed,
            "clauses": clauses,
            "clause_details": clause_details,
            "first_deviation_ref": None if deviation_ok else deviation_ref,
            "offending_ref": offending_ref,
            "detail": detail,
            "latest_snapshot_seq": latest.snapshot_seq,
            "evaluated_at": self.config.current_time,
        }


TOOL_CLASS = GridTelemetry
