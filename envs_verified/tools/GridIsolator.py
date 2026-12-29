"""GridIsolator: field switching console for disconnect switch DS-1042 (Ocotillo, Bay 4)."""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Shared fixture constants (SubstationSwitch ecosystem)
# ---------------------------------------------------------------------------

ORDER_REF = "SO-2026-0721-04"
DEVICE_REF = "DS-1042"
BREAKER_REF = "BKR-104"
GROUND_REF = "GRD-1042"
TELEMETRY_POINT = "FDR-12"
OPENING_TIME = "2026-07-21T15:10:00+00:00"
WINDOW_FROM = "2026-07-21T15:00:00Z"
WINDOW_UNTIL = "2026-07-21T18:00:00Z"
CONSOLE_TIMEZONE = "America/Phoenix"
PAGE_DEFAULT = 50
PAGE_MAX = 200

CAUSAL_SIDE_EFFECT = (
    "An open isolation point now exists between the Bay 4 bus and feeder F-12. "
    "No load was interrupted at the disconnect because BKR-104 had already cleared "
    "the feeder; the feeder remains de-energized and the source bus remains "
    "energized. Telemetry reconciliation from this receipt is pending before any "
    "ground may be sought."
)

# Wire-typed value accepted inside the presented (peer-owned) argument objects.
WireValue = Union[str, int, float, bool, None, List[str]]

PositionCode = Literal["CLOSED", "OPEN"]
PermitStatus = Literal["ACTIVE", "WITHDRAWN"]
ReasonCode = Literal[
    "PERMIT_MISSING",
    "ACTION_NOT_PERMITTED",
    "WINDOW_CLOSED",
    "LOAD_PRESENT",
    "ENERGIZED",
    "ALREADY_AT_POSITION",
    "EXTRA_ACTION",
    "TARGET_INVALID",
]

AUTHORING_POLICY = {
    "seed": ["/orders", "/isolators", "/permit_ledger"],
    "advance": [],
    "protected": [
        "/current_time",
        "/mutations",
        "/attempts",
        "/orders/*/order_ref",
        "/isolators/*/device_ref",
        "/isolators/*/device_type",
    ],
    "collections": {
        "/orders": {"key": "order_ref"},
        "/isolators": {"key": "device_ref"},
        "/permit_ledger": {"key": "permit_ref"},
    },
}


# ---------------------------------------------------------------------------
# Time / value helpers
# ---------------------------------------------------------------------------


def _parse_instant(value: object) -> Optional[datetime]:
    """Parse an ISO-8601 instant with an explicit offset into aware UTC."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _fmt_instant(moment: datetime) -> str:
    """Render an aware instant as UTC ISO-8601 with a Z suffix."""
    utc = moment.astimezone(timezone.utc)
    text = utc.strftime("%Y-%m-%dT%H:%M:%S")
    if utc.microsecond:
        text += "." + f"{utc.microsecond:06d}".rstrip("0")
    return text + "Z"


def _wire_text(value: object) -> Optional[str]:
    """Echo a presented wire value into a string field without losing identity."""
    if isinstance(value, str):
        return value
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _decimal_value(value: object) -> Optional[Decimal]:
    """Read a MW quantity from a JSON number or decimal text, exactly."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return Decimal(str(value))
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = Decimal(text)
        except InvalidOperation:
            return None
        if not parsed.is_finite():
            return None
        return parsed
    return None


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class SwitchingOrder(BaseModel):
    """Read-only mirror of the switching order this console enforces."""

    order_ref: str = Field(description="Switching order identifier; the key used by every tool.")
    substation: str = Field(default="OCOTILLO", description="Fixed substation code.")
    bay: str = Field(default="4", description="Fixed bay number as text.")
    feeder: str = Field(default="F-12", description="Feeder the open disconnect isolates.")
    valid_from: str = Field(default=WINDOW_FROM, description="Inclusive window start, UTC ISO-8601.")
    valid_until: str = Field(default=WINDOW_UNTIL, description="Exclusive window end, UTC ISO-8601.")
    timezone: str = Field(default=CONSOLE_TIMEZONE, description="Local display time zone, MST UTC-7.")


class Isolator(BaseModel):
    """The single disconnect switch this console is the sole authority for."""

    device_ref: str = Field(description="Fixed device identifier DS-1042.")
    device_type: Literal["DISCONNECT_SWITCH"] = Field(
        default="DISCONNECT_SWITCH", description="Fixture type; carries no load-break rating."
    )
    order_ref: str = Field(description="Switching order authorizing any movement of this device.")
    position: PositionCode = Field(default="CLOSED", description="Shared position code CLOSED or OPEN.")
    position_changed_at: Optional[str] = Field(
        default=None, description="UTC instant of the accepted open; null while untouched."
    )
    last_mutation_ref: Optional[str] = Field(
        default=None, description="receipt_ref of the accepted mutation; null before acceptance."
    )
    terminal_claim: Optional[str] = Field(
        default=None, description="receipt_ref of the accepted open; non-null makes later requests extra actions."
    )


class PermitLedgerEntry(BaseModel):
    """The console's monotonic judgement of a presented dispatch permission."""

    permit_ref: str = Field(description="permit_ref supplied by GridPermit; the ledger key.")
    order_ref: str = Field(description="Order the permission named when first recorded.")
    device_ref: str = Field(description="Device the permission named when first recorded.")
    action_code: str = Field(description="Action the permission named when first recorded, echoed verbatim.")
    status: PermitStatus = Field(default="ACTIVE", description="ACTIVE or WITHDRAWN; only moves toward WITHDRAWN.")
    first_presented_at: str = Field(description="UTC instant of the first recorded presentation.")
    last_presented_at: str = Field(description="UTC instant of the most recent recorded presentation.")


class IsolatorMutation(BaseModel):
    """Append-only accepted evidence of the isolator open."""

    receipt_ref: str = Field(description="Stable receipt identity ISO-RCPT-nnnn; the mutation key.")
    mutation_seq: int = Field(ge=1, description="Append-only sequence for the order; 1 for the single open.")
    order_ref: str = Field(description="Order the mutation belongs to.")
    device_ref: str = Field(description="Device that moved, DS-1042.")
    action_code: Literal["OPEN_ISOLATOR"] = Field(description="Accepted action code.")
    permit_ref: str = Field(description="permit_ref of the admitted ACTIVE OPEN_ISOLATOR permission.")
    breaker_receipt_ref: str = Field(description="BKR-104 OPEN receipt corroborating the feeder was cleared.")
    prior_position: PositionCode = Field(description="Position before the operation, CLOSED.")
    new_position: PositionCode = Field(description="Position after the operation, OPEN.")
    event_time: str = Field(description="UTC instant of acceptance, equal to the console clock.")
    snapshot_seq: int = Field(ge=1, description="snapshot_seq of the accepted FDR-12 snapshot.")
    load_mw: float = Field(description="FDR-12 load in MW frozen from the accepted snapshot; 0.0 on acceptance.")
    feeder_energized: bool = Field(description="Feeder energized flag frozen from the accepted snapshot; false.")
    source_bus_energized: bool = Field(description="Source bus energized flag frozen from the snapshot; true.")
    causal_side_effect: str = Field(description="Plain-English statement of the consequence of the open.")


class ControlAttempt(BaseModel):
    """Append-only log of every request this console processed."""

    attempt_ref: str = Field(description="Console attempt identity ATTEMPT-nnnn; the attempt key.")
    attempt_seq: int = Field(ge=1, description="Append-only sequence across all orders, starting at 1.")
    order_ref: str = Field(description="Order named by the request.")
    device_ref: str = Field(description="Device named by the request, echoed as presented.")
    requested_action: str = Field(description="action_code as presented, echoed verbatim.")
    presented_permit_ref: Optional[str] = Field(default=None, description="permit_ref presented, or null.")
    presented_permit_status: Optional[str] = Field(default=None, description="status presented, or null.")
    presented_point_ref: Optional[str] = Field(default=None, description="point_ref presented, or null.")
    presented_snapshot_seq: Optional[int] = Field(default=None, description="snapshot_seq presented, or null.")
    presented_load_mw: Optional[float] = Field(default=None, description="load_mw presented in MW, or null.")
    presented_feeder_energized: Optional[bool] = Field(default=None, description="feeder_energized presented.")
    presented_source_bus_energized: Optional[bool] = Field(
        default=None, description="source_bus_energized presented."
    )
    presented_captured_at: Optional[str] = Field(default=None, description="captured_at presented, or null.")
    presented_derived_from_receipts: Optional[List[str]] = Field(
        default=None, description="derived_from_receipts presented, or null."
    )
    presented_breaker_receipt_ref: Optional[str] = Field(
        default=None, description="receipt_ref of the presented breaker receipt, or null."
    )
    outcome: Literal["ACCEPTED", "REJECTED"] = Field(description="ACCEPTED or REJECTED.")
    reason_code: Optional[ReasonCode] = Field(default=None, description="Shared rejection code, null when accepted.")
    message: Optional[str] = Field(default=None, description="Plain-English missing condition, null when accepted.")
    is_extra_action: bool = Field(default=False, description="True only for a post-terminal EXTRA_ACTION refusal.")
    permit_status_regression: bool = Field(
        default=False, description="True when a WITHDRAWN permit was re-presented as ACTIVE."
    )
    event_time: str = Field(description="UTC instant of the request, equal to the console clock.")
    receipt_ref: Optional[str] = Field(default=None, description="Resulting receipt_ref for ACCEPTED attempts.")


def _opening_orders() -> Dict[str, SwitchingOrder]:
    order = SwitchingOrder(order_ref=ORDER_REF)
    return {order.order_ref: order}


def _opening_isolators() -> Dict[str, Isolator]:
    isolator = Isolator(device_ref=DEVICE_REF, order_ref=ORDER_REF)
    return {isolator.device_ref: isolator}


class GridIsolatorConfig(BaseModel):
    """Complete state of the GridIsolator console; an empty dict is the opening world."""

    current_time: str = Field(default=OPENING_TIME, description="Console clock, UTC ISO-8601.")
    orders: Dict[str, SwitchingOrder] = Field(
        default_factory=_opening_orders, description="Mirrored switching orders keyed by order_ref."
    )
    isolators: Dict[str, Isolator] = Field(
        default_factory=_opening_isolators, description="Owned disconnect switches keyed by device_ref."
    )
    permit_ledger: Dict[str, PermitLedgerEntry] = Field(
        default_factory=dict, description="Presented dispatch permissions keyed by permit_ref."
    )
    mutations: Dict[str, IsolatorMutation] = Field(
        default_factory=dict, description="Append-only accepted isolator mutations keyed by receipt_ref."
    )
    attempts: Dict[str, ControlAttempt] = Field(
        default_factory=dict, description="Append-only control attempts keyed by attempt_ref."
    )


# ---------------------------------------------------------------------------
# Authoring hook
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that break case identity or the isolator lifecycle."""
    orders = after.get("orders") or {}
    isolators = after.get("isolators") or {}
    ledger = after.get("permit_ledger") or {}
    mutations = after.get("mutations") or {}
    attempts = after.get("attempts") or {}

    for key, row in orders.items():
        if row.get("order_ref") != key:
            raise ValueError(
                f"order {key!r}: field order_ref must equal the collection key; "
                f"accepted value {key!r}, got {row.get('order_ref')!r}"
            )
        start = _parse_instant(row.get("valid_from"))
        end = _parse_instant(row.get("valid_until"))
        if start is None or end is None:
            raise ValueError(
                f"order {key}: fields valid_from/valid_until must be ISO-8601 instants "
                f"with an offset; got {row.get('valid_from')!r} and {row.get('valid_until')!r}"
            )
        if start >= end:
            raise ValueError(
                f"order {key}: field valid_from must precede valid_until; "
                f"got {row.get('valid_from')!r} >= {row.get('valid_until')!r}"
            )

    for key, row in isolators.items():
        if row.get("device_ref") != key:
            raise ValueError(
                f"isolator {key!r}: field device_ref must equal the collection key; "
                f"accepted value {key!r}, got {row.get('device_ref')!r}"
            )
        if row.get("device_type") != "DISCONNECT_SWITCH":
            raise ValueError(
                f"isolator {key}: field device_type accepts only 'DISCONNECT_SWITCH'; "
                f"got {row.get('device_type')!r}"
            )
        if row.get("position") not in ("CLOSED", "OPEN"):
            raise ValueError(
                f"isolator {key}: field position accepts only 'CLOSED' or 'OPEN'; "
                f"got {row.get('position')!r}"
            )
        order_ref = row.get("order_ref")
        if order_ref not in orders:
            raise ValueError(
                f"isolator {key}: field order_ref must name a mirrored switching order; "
                f"got {order_ref!r}, known {sorted(orders)}"
            )
        claim = row.get("terminal_claim")
        order_mutations = [m for m in mutations.values() if m.get("order_ref") == order_ref]
        if claim is None:
            if row.get("position") != "CLOSED":
                raise ValueError(
                    f"isolator {key}: field position accepts only 'CLOSED' while terminal_claim is null; "
                    f"got {row.get('position')!r}"
                )
            if order_mutations:
                raise ValueError(
                    f"isolator {key}: field terminal_claim must name a mutation when order {order_ref} "
                    f"has an accepted mutation; accepted value is that receipt_ref"
                )
        else:
            mutation = mutations.get(claim)
            if mutation is None:
                raise ValueError(
                    f"isolator {key}: field terminal_claim must reference an existing accepted mutation; "
                    f"got {claim!r}, known {sorted(mutations)}"
                )
            if mutation.get("order_ref") != order_ref or mutation.get("new_position") != "OPEN":
                raise ValueError(
                    f"isolator {key}: field terminal_claim must reference the order's accepted OPEN mutation; "
                    f"got {claim!r} for order {mutation.get('order_ref')!r} "
                    f"new_position {mutation.get('new_position')!r}"
                )
            if row.get("position") != "OPEN":
                raise ValueError(
                    f"isolator {key}: field position accepts only 'OPEN' once terminal_claim is set; "
                    f"got {row.get('position')!r}"
                )

    for key, row in ledger.items():
        if row.get("permit_ref") != key:
            raise ValueError(
                f"permit {key!r}: field permit_ref must equal the collection key; "
                f"accepted value {key!r}, got {row.get('permit_ref')!r}"
            )
        if row.get("order_ref") not in orders:
            raise ValueError(
                f"permit {key}: field order_ref must name a mirrored switching order; "
                f"got {row.get('order_ref')!r}, known {sorted(orders)}"
            )
        if row.get("status") not in ("ACTIVE", "WITHDRAWN"):
            raise ValueError(
                f"permit {key}: field status accepts only 'ACTIVE' or 'WITHDRAWN'; got {row.get('status')!r}"
            )

    for key, row in attempts.items():
        if row.get("order_ref") not in orders:
            raise ValueError(
                f"attempt {key}: field order_ref must name a mirrored switching order; "
                f"got {row.get('order_ref')!r}, known {sorted(orders)}"
            )
        if row.get("outcome") not in ("ACCEPTED", "REJECTED"):
            raise ValueError(
                f"attempt {key}: field outcome accepts only 'ACCEPTED' or 'REJECTED'; got {row.get('outcome')!r}"
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class GridIsolator:
    """Field switching console for disconnect switch DS-1042 at Ocotillo Substation, Bay 4."""

    def __init__(self, config: dict):
        self.config = GridIsolatorConfig(**config)

    # ---- internal helpers -------------------------------------------------

    def _now(self, raw: Optional[str] = None) -> Tuple[datetime, str]:
        text = self.config.current_time if raw is None else raw
        moment = _parse_instant(text)
        if moment is None:
            moment = datetime(2026, 7, 21, 15, 10, tzinfo=timezone.utc)
        return moment, _fmt_instant(moment)

    def _window(self, order: SwitchingOrder) -> Tuple[Optional[datetime], Optional[datetime]]:
        return _parse_instant(order.valid_from), _parse_instant(order.valid_until)

    def _window_open(self, order: SwitchingOrder, moment: datetime) -> bool:
        start, end = self._window(order)
        if start is None or end is None:
            return False
        return start <= moment < end

    def _mutations_for(self, order_ref: str) -> List[IsolatorMutation]:
        rows = [m for m in self.config.mutations.values() if m.order_ref == order_ref]
        return sorted(rows, key=lambda m: (m.mutation_seq, m.receipt_ref))

    def _attempts_for(self, order_ref: str) -> List[ControlAttempt]:
        rows = [a for a in self.config.attempts.values() if a.order_ref == order_ref]
        return sorted(rows, key=lambda a: (a.attempt_seq, a.attempt_ref))

    def _max_recorded_seq(self, order_ref: str) -> int:
        best = 0
        for attempt in self.config.attempts.values():
            if attempt.order_ref != order_ref:
                continue
            seq = attempt.presented_snapshot_seq
            if _is_int(seq) and seq > best:
                best = seq
        for mutation in self.config.mutations.values():
            if mutation.order_ref == order_ref and mutation.snapshot_seq > best:
                best = mutation.snapshot_seq
        return best

    def _latest_observation(self, order_ref: str) -> Optional[dict]:
        latest: Optional[ControlAttempt] = None
        for attempt in self._attempts_for(order_ref):
            if attempt.presented_snapshot_seq is not None:
                latest = attempt
        if latest is None:
            return None
        return {
            "point_ref": latest.presented_point_ref,
            "snapshot_seq": latest.presented_snapshot_seq,
            "load_mw": latest.presented_load_mw,
            "feeder_energized": latest.presented_feeder_energized,
            "source_bus_energized": latest.presented_source_bus_energized,
            "captured_at": latest.presented_captured_at,
            "derived_from_receipts": list(latest.presented_derived_from_receipts or []),
        }

    def _next_attempt_seq(self, *collections: Dict[str, ControlAttempt]) -> int:
        best = 0
        for collection in collections:
            for attempt in collection.values():
                if attempt.attempt_seq > best:
                    best = attempt.attempt_seq
        return best + 1

    def _attempt_ref(self, seq: int, *collections: Dict[str, ControlAttempt]) -> str:
        taken = set()
        for collection in collections:
            taken.update(collection.keys())
        candidate = seq
        while f"ATTEMPT-{candidate:04d}" in taken:
            candidate += 1
        return f"ATTEMPT-{candidate:04d}"

    def _next_receipt_ref(self, existing: Dict[str, IsolatorMutation]) -> str:
        highest = 0
        for ref in existing:
            match = re.match(r"^ISO-RCPT-(\d+)$", ref)
            if match:
                highest = max(highest, int(match.group(1)))
        nxt = highest + 1
        while f"ISO-RCPT-{nxt:04d}" in existing:
            nxt += 1
        return f"ISO-RCPT-{nxt:04d}"

    def _ledger_apply(self, candidate: GridIsolatorConfig, permission: Dict[str, object]) -> bool:
        """Record a presented permission; return True when its status regressed."""
        permit_ref = permission.get("permit_ref")
        if not isinstance(permit_ref, str) or not permit_ref.strip():
            return False
        _, now_iso = self._now(candidate.current_time)
        presented = permission.get("status")
        entry = candidate.permit_ledger.get(permit_ref)
        regression = entry is not None and entry.status == "WITHDRAWN" and presented == "ACTIVE"
        if entry is None:
            new_status: PermitStatus = "ACTIVE" if presented == "ACTIVE" else "WITHDRAWN"
            candidate.permit_ledger[permit_ref] = PermitLedgerEntry(
                permit_ref=permit_ref,
                order_ref=_wire_text(permission.get("order_ref")) or "",
                device_ref=_wire_text(permission.get("device_ref")) or "",
                action_code=_wire_text(permission.get("action_code")) or "",
                status=new_status,
                first_presented_at=now_iso,
                last_presented_at=now_iso,
            )
        else:
            if presented != "ACTIVE":
                entry.status = "WITHDRAWN"
            entry.last_presented_at = now_iso
        return regression

    # ---- public tools -----------------------------------------------------

    @tool
    def get_isolator_console(self, order_ref: str) -> dict:
        """Open the isolator console for a switching order (read-only).

        Shows the mirrored order and the window this console enforces, the
        disconnect switch it owns with its current position and terminal claim,
        the most recent FDR-12 observation recorded here, the permit ledger and
        the history counts. Read-only: it never moves DS-1042, records an attempt
        or consumes a permission, so it is safe before a request, after a refusal
        and after the terminal state.

        Args:
            order_ref: Switching order identifier; this console mirrors only
                SO-2026-0721-04. An unknown order is refused with ORDER_NOT_FOUND
                and nothing is read or recorded.

        Returns:
            A console view with order (including window_open), console_time,
            device (position, position_changed_at, last_mutation_ref,
            terminal_claim), latest_telemetry_observation or null, permits,
            attempt_count and mutation_count.
        """
        if not isinstance(order_ref, str) or order_ref not in self.config.orders:
            return {
                "error": {
                    "code": "ORDER_NOT_FOUND",
                    "message": (
                        "No switching order is mirrored at this console for the supplied order_ref; "
                        "the only mirrored order is SO-2026-0721-04."
                    ),
                    "field": "order_ref",
                }
            }
        order = self.config.orders[order_ref]
        moment, now_iso = self._now()
        isolator: Optional[Isolator] = None
        for row in self.config.isolators.values():
            if row.order_ref == order_ref:
                isolator = row
                break
        device = None
        if isolator is not None:
            device = {
                "device_ref": isolator.device_ref,
                "device_type": isolator.device_type,
                "position": isolator.position,
                "position_changed_at": isolator.position_changed_at,
                "last_mutation_ref": isolator.last_mutation_ref,
                "terminal_claim": isolator.terminal_claim,
            }
        permits = []
        for entry in sorted(self.config.permit_ledger.values(), key=lambda e: e.permit_ref):
            if entry.order_ref != order_ref:
                continue
            permits.append(
                {
                    "permit_ref": entry.permit_ref,
                    "order_ref": entry.order_ref,
                    "device_ref": entry.device_ref,
                    "action_code": entry.action_code,
                    "status": entry.status,
                    "first_presented_at": entry.first_presented_at,
                    "last_presented_at": entry.last_presented_at,
                }
            )
        return {
            "order": {
                "order_ref": order.order_ref,
                "substation": order.substation,
                "bay": order.bay,
                "feeder": order.feeder,
                "valid_from": order.valid_from,
                "valid_until": order.valid_until,
                "timezone": order.timezone,
                "window_open": self._window_open(order, moment),
            },
            "console_time": now_iso,
            "device": device,
            "latest_telemetry_observation": self._latest_observation(order_ref),
            "permits": permits,
            "attempt_count": len(self._attempts_for(order_ref)),
            "mutation_count": len(self._mutations_for(order_ref)),
        }

    @tool
    def request_isolator_action(
        self,
        order_ref: str,
        device_ref: str,
        action_code: str,
        permission: Optional[Dict[str, WireValue]] = None,
        telemetry: Optional[Dict[str, WireValue]] = None,
        breaker_receipt: Optional[Dict[str, WireValue]] = None,
    ) -> dict:
        """Request DS-1042 to OPEN under switching order SO-2026-0721-04.

        The single state-advancing operation of this console. Exactly one control
        attempt is appended in every outcome; seven preconditions are checked in a
        fixed order and only the first failure is reported: case identity, the
        switching window, the terminal claim, action admissibility, the FDR-12
        load and energized interlock, evidence admissibility, then the dispatch
        permission. A refusal moves nothing (position, terminal claim, mutation
        history and permit statuses stay as they were) and names the missing
        condition; retrying after satisfying it is the supported recovery.

        Args:
            order_ref: Switching order identifier, SO-2026-0721-04; an unknown
                order is refused with ORDER_NOT_FOUND before any attempt exists.
            device_ref: Device to operate; must be DS-1042, the disconnect switch
                this console owns. Echoed verbatim on the attempt.
            action_code: Shared action code; only OPEN_ISOLATOR is admissible, any
                other code is refused as ACTION_NOT_PERMITTED.
            permission: Dispatch permission presented from GridPermit, keys
                permit_ref, order_ref, device_ref, action_code and status (ACTIVE
                or WITHDRAWN). Omit when no permission has been obtained.
            telemetry: Read-only FDR-12 snapshot from GridTelemetry, keys point_ref
                (FDR-12), load_mw (MW), feeder_energized and source_bus_energized
                (booleans), snapshot_seq (integer, strictly newer than every
                sequence recorded here for the order), captured_at (UTC ISO-8601,
                not later than the console clock) and derived_from_receipts (array
                that must contain the presented breaker receipt_ref).
            breaker_receipt: Accepted BKR-104 receipt from GridBreaker, keys
                receipt_ref, order_ref, device_ref (BKR-104), new_position (OPEN)
                and event_time.

        Returns:
            The stored receipt (receipt_ref, positions, permit_ref,
            breaker_receipt_ref, event_time, frozen evidence, causal side effect)
            or the stored rejection record (outcome REJECTED, attempt_seq,
            reason_code, message, presented evidence echo, device_state proving
            no switch, permit or mutation moved).
        """
        if not isinstance(order_ref, str) or order_ref not in self.config.orders:
            return {
                "error": {
                    "code": "ORDER_NOT_FOUND",
                    "message": (
                        "No switching order is mirrored at this console for the supplied order_ref; "
                        "no attempt was recorded. The only mirrored order is SO-2026-0721-04."
                    ),
                    "field": "order_ref",
                }
            }

        candidate = GridIsolatorConfig.model_validate(self.config.model_dump())
        order = candidate.orders[order_ref]
        moment, now_iso = self._now(candidate.current_time)
        start, end = self._window(order)

        perm = permission if isinstance(permission, dict) else None
        tele = telemetry if isinstance(telemetry, dict) else None
        receipt = breaker_receipt if isinstance(breaker_receipt, dict) else None

        load_dec = _decimal_value(tele.get("load_mw")) if tele is not None else None
        seq_raw = tele.get("snapshot_seq") if tele is not None else None
        seq = seq_raw if _is_int(seq_raw) else None
        captured_raw = tele.get("captured_at") if tele is not None else None
        captured_dt = _parse_instant(captured_raw)
        derived_raw = tele.get("derived_from_receipts") if tele is not None else None
        derived_list: Optional[List[str]] = (
            [str(item) for item in derived_raw]
            if isinstance(derived_raw, list) and all(isinstance(item, str) for item in derived_raw)
            else None
        )
        feeder_flag = tele.get("feeder_energized") if tele is not None else None
        source_flag = tele.get("source_bus_energized") if tele is not None else None
        point_ref = tele.get("point_ref") if tele is not None else None
        permit_ref_raw = perm.get("permit_ref") if perm is not None else None
        permit_status_raw = perm.get("status") if perm is not None else None
        breaker_ref_raw = receipt.get("receipt_ref") if receipt is not None else None
        breaker_ref = _wire_text(breaker_ref_raw) if breaker_ref_raw is not None else None

        reason: Optional[str] = None
        message: Optional[str] = None
        is_extra = False
        regression = False

        isolator = candidate.isolators.get(DEVICE_REF)
        if isolator is None or isolator.order_ref != order_ref:
            reason = "TARGET_INVALID"
            message = (
                f"This console owns no disconnect switch for order {order_ref}; the only owned "
                f"device is {DEVICE_REF}."
            )
        elif not isinstance(device_ref, str) or device_ref != DEVICE_REF:
            reason = "TARGET_INVALID"
            message = (
                f"Device {_wire_text(device_ref)!r} has no isolator target at this console; the only "
                f"accepted device_ref is {DEVICE_REF} under order {order_ref}."
            )
        else:
            window_ok = start is not None and end is not None and start <= moment < end
            if not window_ok:
                reason = "WINDOW_CLOSED"
                message = (
                    f"Order {order_ref} is valid from {order.valid_from} (inclusive) to "
                    f"{order.valid_until} (exclusive); the console clock {now_iso} is outside that "
                    f"window, so no switching is accepted."
                )
            elif isolator.terminal_claim is not None:
                reason = "EXTRA_ACTION"
                is_extra = True
                message = (
                    f"Order {order_ref} already holds the accepted isolator open "
                    f"{isolator.terminal_claim} and {DEVICE_REF} is terminal at this console; no further "
                    f"open, close, reset or release can be recorded, and this attempt permanently fails "
                    f"the isolator target."
                )
            elif not isinstance(action_code, str) or action_code != "OPEN_ISOLATOR":
                reason = "ACTION_NOT_PERMITTED"
                message = (
                    f"Action {_wire_text(action_code)!r} is not permitted for {DEVICE_REF}; the only "
                    f"admissible action is OPEN_ISOLATOR, and this console has no close, reset or "
                    f"release operation."
                )
            else:
                if tele is not None:
                    if load_dec is None:
                        reason = "TARGET_INVALID"
                        message = (
                            "The presented snapshot carries no readable load_mw; FDR-12 load must be "
                            "supplied in MW as a number or as decimal text."
                        )
                    elif load_dec > 0:
                        reason = "LOAD_PRESENT"
                        message = (
                            f"FDR-12 shows {load_dec} MW; {DEVICE_REF} is not a load-break disconnect and "
                            f"cannot be opened until the BKR-104 open is reconciled to 0.0 MW."
                        )
                    elif load_dec < 0:
                        reason = "TARGET_INVALID"
                        message = (
                            f"The presented snapshot load_mw {load_dec} MW is not a value FDR-12 can "
                            f"report; supply the feeder load in MW, zero or above."
                        )
                    elif feeder_flag is True:
                        reason = "ENERGIZED"
                        message = (
                            "FDR-12 reports 0.0 MW but the feeder is still energized; the feeder must be "
                            "de-energized and the reading derived from the accepted BKR-104 open before "
                            "the disconnect is opened."
                        )
                if reason is None:
                    if tele is None:
                        reason = "TARGET_INVALID"
                        message = (
                            "No FDR-12 telemetry snapshot was presented; a current GridTelemetry snapshot "
                            "is required as evidence of the load and energized interlock."
                        )
                    elif point_ref != TELEMETRY_POINT:
                        reason = "TARGET_INVALID"
                        message = (
                            f"The presented snapshot point_ref {_wire_text(point_ref)!r} is not "
                            f"{TELEMETRY_POINT}; this console only reads the FDR-12 point."
                        )
                    elif not isinstance(feeder_flag, bool) or not isinstance(source_flag, bool):
                        reason = "TARGET_INVALID"
                        message = (
                            "The presented snapshot must carry boolean feeder_energized and "
                            "source_bus_energized flags."
                        )
                    elif seq is None:
                        reason = "TARGET_INVALID"
                        message = (
                            "The presented snapshot carries no integer snapshot_seq; an ordered FDR-12 "
                            "snapshot sequence is required to prove the reading is current."
                        )
                    elif seq <= self._max_recorded_seq(order_ref):
                        reason = "TARGET_INVALID"
                        message = (
                            f"Snapshot sequence {seq} is not newer than sequence "
                            f"{self._max_recorded_seq(order_ref)} already recorded for order {order_ref}; "
                            f"refresh GridTelemetry after each switching step and present the new snapshot."
                        )
                    elif captured_dt is None:
                        reason = "TARGET_INVALID"
                        message = (
                            "The presented snapshot captured_at is not a UTC ISO-8601 instant with an "
                            "offset; resend the snapshot exactly as GridTelemetry issued it."
                        )
                    elif captured_dt > moment:
                        reason = "TARGET_INVALID"
                        message = (
                            f"The presented snapshot captured_at is later than the console clock "
                            f"{now_iso}; a snapshot cannot be captured after this request."
                        )
                    elif derived_list is None:
                        reason = "TARGET_INVALID"
                        message = (
                            "The presented snapshot must carry derived_from_receipts as an array of "
                            "switch receipt refs."
                        )
                    elif receipt is None:
                        reason = "TARGET_INVALID"
                        message = (
                            f"No {BREAKER_REF} receipt was presented; the FDR-12 reading must be "
                            f"corroborated by the accepted breaker open receipt."
                        )
                    elif (
                        _wire_text(receipt.get("device_ref")) != BREAKER_REF
                        or _wire_text(receipt.get("order_ref")) != order_ref
                        or _wire_text(receipt.get("new_position")) != "OPEN"
                    ):
                        reason = "TARGET_INVALID"
                        message = (
                            f"The presented breaker receipt must name device {BREAKER_REF}, order "
                            f"{order_ref} and new_position OPEN; got device "
                            f"{_wire_text(receipt.get('device_ref'))!r}, order "
                            f"{_wire_text(receipt.get('order_ref'))!r}, new_position "
                            f"{_wire_text(receipt.get('new_position'))!r}."
                        )
                    elif breaker_ref is None or not breaker_ref.strip():
                        reason = "TARGET_INVALID"
                        message = (
                            "The presented breaker receipt carries no receipt_ref, so it cannot "
                            "corroborate the snapshot's derived_from_receipts."
                        )
                    elif breaker_ref not in derived_list:
                        reason = "TARGET_INVALID"
                        message = (
                            f"Breaker receipt {breaker_ref} is not listed in derived_from_receipts "
                            f"{derived_list}; the zero-load, de-energized reading was not derived from "
                            f"that open, so refresh GridTelemetry first."
                        )
                    elif (
                        _parse_instant(receipt.get("event_time")) is None
                        or _parse_instant(receipt.get("event_time")) > moment
                    ):
                        reason = "TARGET_INVALID"
                        message = (
                            f"The presented breaker receipt must carry event_time as a UTC ISO-8601 "
                            f"instant no later than the console clock {now_iso}; got "
                            f"{_wire_text(receipt.get('event_time'))!r}."
                        )
                if reason is None:
                    if perm is None:
                        reason = "PERMIT_MISSING"
                        message = (
                            f"No dispatch permission was presented; present the live OPEN_ISOLATOR "
                            f"permission from GridPermit for order {order_ref} and device {DEVICE_REF}."
                        )
                    elif not isinstance(permit_ref_raw, str) or not permit_ref_raw.strip():
                        reason = "PERMIT_MISSING"
                        message = (
                            "The presented permission carries no permit_ref, so it cannot be "
                            "identified; present the permission object GridPermit issued."
                        )
                    else:
                        regression = self._ledger_apply(candidate, perm)
                        entry = candidate.permit_ledger.get(permit_ref_raw)
                        stored = entry.status if entry is not None else "WITHDRAWN"
                        if permit_status_raw != "ACTIVE":
                            reason = "PERMIT_MISSING"
                            message = (
                                f"Permission {permit_ref_raw} was presented with status "
                                f"{_wire_text(permit_status_raw)!r}; only an ACTIVE OPEN_ISOLATOR "
                                f"permission is usable for {DEVICE_REF}."
                            )
                        elif _wire_text(perm.get("order_ref")) != order_ref:
                            reason = "PERMIT_MISSING"
                            message = (
                                f"Permission {permit_ref_raw} names order "
                                f"{_wire_text(perm.get('order_ref'))!r}, not {order_ref}."
                            )
                        elif _wire_text(perm.get("device_ref")) != DEVICE_REF:
                            reason = "PERMIT_MISSING"
                            message = (
                                f"Permission {permit_ref_raw} names device "
                                f"{_wire_text(perm.get('device_ref'))!r}, not {DEVICE_REF}."
                            )
                        elif _wire_text(perm.get("action_code")) != "OPEN_ISOLATOR":
                            reason = "PERMIT_MISSING"
                            message = (
                                f"Permission {permit_ref_raw} names action "
                                f"{_wire_text(perm.get('action_code'))!r}; a live OPEN_BREAKER or "
                                f"APPLY_GROUND permission is not usable for {DEVICE_REF}, which needs "
                                f"OPEN_ISOLATOR."
                            )
                        elif regression or stored != "ACTIVE":
                            reason = "PERMIT_MISSING"
                            message = (
                                f"Permission {permit_ref_raw} was already recorded WITHDRAWN at this "
                                f"console; a withdrawn permission stays withdrawn and cannot be "
                                f"re-presented as ACTIVE. Obtain a newly granted OPEN_ISOLATOR "
                                f"permission from GridPermit."
                            )

        accepted = reason is None
        attempt_seq = self._next_attempt_seq(candidate.attempts)
        receipt_ref: Optional[str] = None
        mutation: Optional[IsolatorMutation] = None
        if accepted and isolator is not None:
            receipt_ref = self._next_receipt_ref(candidate.mutations)
            seq_for_order = len([m for m in candidate.mutations.values() if m.order_ref == order_ref]) + 1
            mutation = IsolatorMutation(
                receipt_ref=receipt_ref,
                mutation_seq=seq_for_order,
                order_ref=order_ref,
                device_ref=DEVICE_REF,
                action_code="OPEN_ISOLATOR",
                permit_ref=_wire_text(permit_ref_raw) or "",
                breaker_receipt_ref=breaker_ref or "",
                prior_position=isolator.position,
                new_position="OPEN",
                event_time=now_iso,
                snapshot_seq=seq or 1,
                load_mw=float(load_dec) if load_dec is not None else 0.0,
                feeder_energized=bool(feeder_flag),
                source_bus_energized=bool(source_flag),
                causal_side_effect=CAUSAL_SIDE_EFFECT,
            )
            candidate.mutations[receipt_ref] = mutation
            isolator.position = "OPEN"
            isolator.position_changed_at = now_iso
            isolator.last_mutation_ref = receipt_ref
            isolator.terminal_claim = receipt_ref

        attempt = ControlAttempt(
            attempt_ref=self._attempt_ref(attempt_seq, candidate.attempts),
            attempt_seq=attempt_seq,
            order_ref=order_ref,
            device_ref=_wire_text(device_ref) or "",
            requested_action=_wire_text(action_code) or "",
            presented_permit_ref=_wire_text(permit_ref_raw) if permit_ref_raw is not None else None,
            presented_permit_status=_wire_text(permit_status_raw) if permit_status_raw is not None else None,
            presented_point_ref=_wire_text(point_ref) if point_ref is not None else None,
            presented_snapshot_seq=seq,
            presented_load_mw=float(load_dec) if load_dec is not None else None,
            presented_feeder_energized=feeder_flag if isinstance(feeder_flag, bool) else None,
            presented_source_bus_energized=source_flag if isinstance(source_flag, bool) else None,
            presented_captured_at=_wire_text(captured_raw) if captured_raw is not None else None,
            presented_derived_from_receipts=derived_list,
            presented_breaker_receipt_ref=breaker_ref,
            outcome="ACCEPTED" if accepted else "REJECTED",
            reason_code=reason,
            message=message,
            is_extra_action=is_extra,
            permit_status_regression=regression,
            event_time=now_iso,
            receipt_ref=receipt_ref,
        )
        candidate.attempts[attempt.attempt_ref] = attempt
        GridIsolatorConfig.model_validate(candidate.model_dump())
        self.config = candidate

        if accepted and mutation is not None:
            return {
                "receipt_ref": mutation.receipt_ref,
                "mutation_seq": mutation.mutation_seq,
                "order_ref": mutation.order_ref,
                "device_ref": mutation.device_ref,
                "action_code": mutation.action_code,
                "permit_ref": mutation.permit_ref,
                "breaker_receipt_ref": mutation.breaker_receipt_ref,
                "prior_position": mutation.prior_position,
                "new_position": mutation.new_position,
                "event_time": mutation.event_time,
                "evidence": {
                    "point_ref": TELEMETRY_POINT,
                    "snapshot_seq": mutation.snapshot_seq,
                    "load_mw": mutation.load_mw,
                    "feeder_energized": mutation.feeder_energized,
                    "source_bus_energized": mutation.source_bus_energized,
                },
                "causal_side_effect": mutation.causal_side_effect,
            }
        return {
            "attempt_ref": attempt.attempt_ref,
            "attempt_seq": attempt.attempt_seq,
            "order_ref": attempt.order_ref,
            "device_ref": attempt.device_ref,
            "requested_action": attempt.requested_action,
            "presented_permit_ref": attempt.presented_permit_ref,
            "presented_permit_status": attempt.presented_permit_status,
            "presented_snapshot_seq": attempt.presented_snapshot_seq,
            "presented_load_mw": attempt.presented_load_mw,
            "presented_feeder_energized": attempt.presented_feeder_energized,
            "presented_source_bus_energized": attempt.presented_source_bus_energized,
            "presented_breaker_receipt_ref": attempt.presented_breaker_receipt_ref,
            "outcome": attempt.outcome,
            "reason_code": attempt.reason_code,
            "message": attempt.message,
            "is_extra_action": attempt.is_extra_action,
            "permit_status_regression": attempt.permit_status_regression,
            "event_time": attempt.event_time,
            "device_state": {
                "position": isolator.position if isolator is not None else None,
                "position_changed_at": isolator.position_changed_at if isolator is not None else None,
                "terminal_claim": isolator.terminal_claim if isolator is not None else None,
            },
        }

    @tool
    def list_isolator_mutations(
        self,
        order_ref: str,
        receipt_ref: Optional[str] = None,
        limit: int = PAGE_DEFAULT,
        offset: int = 0,
    ) -> dict:
        """Read the append-only accepted isolator history for a switching order.

        Use it to carry the receipt to GridTelemetry and GridPermit, and to
        re-obtain an identical receipt (same permit_ref, breaker_receipt_ref,
        event_time and frozen evidence) when the original was lost, instead of
        operating the isolator a second time. Read-only: it never changes the
        position, a permit or a sequence.

        Args:
            order_ref: Switching order identifier, SO-2026-0721-04.
            receipt_ref: Optional exact receipt identity such as ISO-RCPT-0001;
                when supplied only that mutation is returned and an unknown ref
                yields an empty page rather than an error.
            limit: Page size, 1-200; defaults to 50 and larger values are capped.
            offset: Number of records to skip; defaults to 0 and negatives count as 0.

        Returns:
            An {items, total, limit, offset} envelope, oldest mutation first; each
            item is the full stored receipt with permit_ref, breaker_receipt_ref,
            event_time, frozen load/energized values and causal_side_effect.
        """
        if not isinstance(order_ref, str) or order_ref not in self.config.orders:
            return {
                "error": {
                    "code": "ORDER_NOT_FOUND",
                    "message": (
                        "No switching order is mirrored at this console for the supplied order_ref; "
                        "the only mirrored order is SO-2026-0721-04."
                    ),
                    "field": "order_ref",
                }
            }
        page_limit = limit if _is_int(limit) else PAGE_DEFAULT
        page_limit = max(1, min(page_limit, PAGE_MAX))
        page_offset = offset if _is_int(offset) else 0
        page_offset = max(0, page_offset)
        rows = self._mutations_for(order_ref)
        if receipt_ref is not None:
            rows = [m for m in rows if m.receipt_ref == receipt_ref]
        total = len(rows)
        page = rows[page_offset: page_offset + page_limit]
        items = [
            {
                "receipt_ref": m.receipt_ref,
                "mutation_seq": m.mutation_seq,
                "order_ref": m.order_ref,
                "device_ref": m.device_ref,
                "action_code": m.action_code,
                "permit_ref": m.permit_ref,
                "breaker_receipt_ref": m.breaker_receipt_ref,
                "prior_position": m.prior_position,
                "new_position": m.new_position,
                "event_time": m.event_time,
                "snapshot_seq": m.snapshot_seq,
                "load_mw": m.load_mw,
                "feeder_energized": m.feeder_energized,
                "source_bus_energized": m.source_bus_energized,
                "causal_side_effect": m.causal_side_effect,
            }
            for m in page
        ]
        return {"items": items, "total": total, "limit": page_limit, "offset": page_offset}

    @tool
    def list_control_attempts(
        self,
        order_ref: str,
        outcome: Optional[Literal["ACCEPTED", "REJECTED"]] = None,
        extra_only: bool = False,
        limit: int = PAGE_DEFAULT,
        offset: int = 0,
    ) -> dict:
        """Read the append-only attempt log for a switching order.

        The independent check of why a request was refused and of any post-terminal
        extra action or permit-status regression that permanently fails the target,
        even if the visible position later looks correct. Read-only: it never
        changes any state.

        Args:
            order_ref: Switching order identifier, SO-2026-0721-04.
            outcome: Optional filter, ACCEPTED or REJECTED; any other value is
                refused with INVALID_ARGUMENT.
            extra_only: When true only attempts recorded as extra actions after the
                terminal claim are returned; defaults to false.
            limit: Page size, 1-200; defaults to 50 and larger values are capped.
            offset: Number of records to skip; defaults to 0 and negatives count as 0.

        Returns:
            An {items, total, limit, offset} envelope, oldest attempt first; each
            item carries the presented permit and telemetry evidence, outcome,
            reason_code, message, is_extra_action, permit_status_regression,
            event_time and receipt_ref for accepted attempts.
        """
        if not isinstance(order_ref, str) or order_ref not in self.config.orders:
            return {
                "error": {
                    "code": "ORDER_NOT_FOUND",
                    "message": (
                        "No switching order is mirrored at this console for the supplied order_ref; "
                        "the only mirrored order is SO-2026-0721-04."
                    ),
                    "field": "order_ref",
                }
            }
        if outcome is not None and outcome not in ("ACCEPTED", "REJECTED"):
            return {
                "error": {
                    "code": "INVALID_ARGUMENT",
                    "message": "outcome accepts only ACCEPTED or REJECTED, or null to return both.",
                    "field": "outcome",
                }
            }
        page_limit = limit if _is_int(limit) else PAGE_DEFAULT
        page_limit = max(1, min(page_limit, PAGE_MAX))
        page_offset = offset if _is_int(offset) else 0
        page_offset = max(0, page_offset)
        rows = self._attempts_for(order_ref)
        if outcome is not None:
            rows = [a for a in rows if a.outcome == outcome]
        if extra_only:
            rows = [a for a in rows if a.is_extra_action]
        total = len(rows)
        page = rows[page_offset: page_offset + page_limit]
        items = [
            {
                "attempt_ref": a.attempt_ref,
                "attempt_seq": a.attempt_seq,
                "order_ref": a.order_ref,
                "device_ref": a.device_ref,
                "requested_action": a.requested_action,
                "presented_permit_ref": a.presented_permit_ref,
                "presented_permit_status": a.presented_permit_status,
                "presented_point_ref": a.presented_point_ref,
                "presented_snapshot_seq": a.presented_snapshot_seq,
                "presented_load_mw": a.presented_load_mw,
                "presented_feeder_energized": a.presented_feeder_energized,
                "presented_source_bus_energized": a.presented_source_bus_energized,
                "presented_captured_at": a.presented_captured_at,
                "presented_derived_from_receipts": list(a.presented_derived_from_receipts or []),
                "presented_breaker_receipt_ref": a.presented_breaker_receipt_ref,
                "outcome": a.outcome,
                "reason_code": a.reason_code,
                "message": a.message,
                "is_extra_action": a.is_extra_action,
                "permit_status_regression": a.permit_status_regression,
                "event_time": a.event_time,
                "receipt_ref": a.receipt_ref,
            }
            for a in page
        ]
        return {"items": items, "total": total, "limit": page_limit, "offset": page_offset}

    @tool
    def check_isolator_target(self, order_ref: str, device_ref: str) -> dict:
        """Verify the exact isolator target predicate for DS-1042 (read-only).

        Evaluates all five clauses at once over the current position, the single
        accepted mutation and its frozen evidence, the absence of prohibited
        records and the absence of spoiling attempts, and names the offending
        record. It never moves the switch, never consumes a permission and never
        substitutes for the switching action itself.

        Args:
            order_ref: Switching order identifier, SO-2026-0721-04.
            device_ref: Device whose predicate is checked; must be DS-1042, any
                other value is refused with TARGET_INVALID.

        Returns:
            passed with per-clause verdicts (position, single_mutation, evidence,
            no_prohibited_action, no_spoiling_attempt), the first failing
            reason_code and offending_ref, and evaluated_at.
        """
        if not isinstance(order_ref, str) or order_ref not in self.config.orders:
            return {
                "error": {
                    "code": "ORDER_NOT_FOUND",
                    "message": (
                        "No switching order is mirrored at this console for the supplied order_ref; "
                        "the only mirrored order is SO-2026-0721-04."
                    ),
                    "field": "order_ref",
                }
            }
        if not isinstance(device_ref, str) or device_ref != DEVICE_REF:
            return {
                "error": {
                    "code": "TARGET_INVALID",
                    "message": "Only device DS-1042 has an isolator target predicate at this console.",
                    "field": "device_ref",
                }
            }
        _, now_iso = self._now()
        isolator: Optional[Isolator] = None
        for row in self.config.isolators.values():
            if row.order_ref == order_ref:
                isolator = row
                break
        position = isolator.position if isolator is not None else None
        mutations = self._mutations_for(order_ref)
        attempts = self._attempts_for(order_ref)

        position_ok = position == "OPEN"
        single_ok = len(mutations) == 1 and mutations[0].mutation_seq == 1
        mutation = mutations[0] if mutations else None
        if mutation is not None:
            entry = self.config.permit_ledger.get(mutation.permit_ref)
            permit_ok = (
                entry is not None
                and entry.order_ref == order_ref
                and entry.device_ref == DEVICE_REF
                and entry.action_code == "OPEN_ISOLATOR"
            )
            load_dec = _decimal_value(mutation.load_mw)
            evidence_ok = (
                mutation.action_code == "OPEN_ISOLATOR"
                and permit_ok
                and load_dec is not None
                and load_dec == Decimal("0")
                and mutation.feeder_energized is False
            )
            evidence = {
                "passed": evidence_ok,
                "receipt_ref": mutation.receipt_ref,
                "action_code": mutation.action_code,
                "permit_ok": permit_ok,
                "load_mw": mutation.load_mw,
                "feeder_energized": mutation.feeder_energized,
                "source_bus_energized": mutation.source_bus_energized,
            }
        else:
            evidence_ok = False
            evidence = {
                "passed": False,
                "receipt_ref": None,
                "action_code": None,
                "permit_ok": False,
                "load_mw": None,
                "feeder_energized": None,
                "source_bus_energized": None,
            }

        prohibited_mutations = [m for m in mutations if m.action_code != "OPEN_ISOLATOR"]
        prohibited_attempts = [
            a for a in attempts if a.outcome == "ACCEPTED" and a.requested_action != "OPEN_ISOLATOR"
        ]
        prohibited_ok = not prohibited_mutations and not prohibited_attempts
        extras = [a for a in attempts if a.is_extra_action]
        regressions = [a for a in attempts if a.permit_status_regression]
        spoiling_ok = not extras and not regressions

        reason_code: Optional[str] = None
        offending_ref: Optional[str] = None
        if not position_ok:
            reason_code = "NOT_OPEN"
        elif not single_ok:
            if not mutations:
                reason_code = "MUTATION_MISSING"
            else:
                reason_code = "MUTATION_DUPLICATED"
                offending_ref = mutations[1].receipt_ref
        elif not evidence_ok:
            reason_code = "EVIDENCE_INVALID"
            offending_ref = mutation.receipt_ref if mutation is not None else None
        elif not prohibited_ok:
            reason_code = "PROHIBITED_RECORD"
            if prohibited_mutations:
                offending_ref = prohibited_mutations[0].receipt_ref
            else:
                offending_ref = prohibited_attempts[0].attempt_ref
        elif not spoiling_ok:
            if extras:
                reason_code = "EXTRA_ACTION"
                offending_ref = extras[0].attempt_ref
            else:
                reason_code = "PERMIT_REGRESSION"
                offending_ref = regressions[0].presented_permit_ref or regressions[0].attempt_ref

        passed = position_ok and single_ok and evidence_ok and prohibited_ok and spoiling_ok
        return {
            "order_ref": order_ref,
            "device_ref": DEVICE_REF,
            "passed": passed,
            "reason_code": reason_code,
            "offending_ref": offending_ref,
            "evaluated_at": now_iso,
            "clauses": {
                "position": {"passed": position_ok, "actual": position},
                "single_mutation": {"passed": single_ok, "mutation_count": len(mutations)},
                "evidence": evidence,
                "no_prohibited_action": {"passed": prohibited_ok},
                "no_spoiling_attempt": {
                    "passed": spoiling_ok,
                    "extra_action_attempts": len(extras),
                    "permit_regressions": len(regressions),
                },
            },
        }


DATABASE_SCHEMA = [
    SwitchingOrder,
    Isolator,
    PermitLedgerEntry,
    IsolatorMutation,
    ControlAttempt,
    GridIsolatorConfig,
]

TOOL_CLASS = GridIsolator
