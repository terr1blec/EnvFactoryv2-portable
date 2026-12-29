"""GridGround - grounding console for Ocotillo Substation, Bay 4 (Copper Basin Electric Cooperative).

Offline discrete electrical switching simulator member. This console is the sole
authority for ground switch GRD-1042 on switching order SO-2026-0721-04: it applies
protective ground under a presented APPLY_GROUND dispatch permission, a presented
accepted DS-1042 OPEN receipt and a presented FDR-12 telemetry snapshot showing
0.0 MW with the feeder de-energized, keeps append-only grounding and control-attempt
history, and exposes the exact ground target predicate.
"""

import math
from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated, Any, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

ORDER_REF = "SO-2026-0721-04"
GROUND_DEVICE_REF = "GRD-1042"
ISOLATOR_DEVICE_REF = "DS-1042"
BREAKER_DEVICE_REF = "BKR-104"
TELEMETRY_POINT_REF = "FDR-12"
OPENING_TIME = "2026-07-21T15:10:00+00:00"
WINDOW_FROM = "2026-07-21T15:00:00Z"
WINDOW_UNTIL = "2026-07-21T18:00:00Z"
WINDOW_LOCAL = "2026-07-21 08:00-11:00 America/Phoenix (MST, UTC-7)"
TIMEZONE_LABEL = "America/Phoenix (MST, UTC-7, no DST)"

ACTION_VOCABULARY = (
    "OPEN_BREAKER",
    "OPEN_ISOLATOR",
    "APPLY_GROUND",
    "REMOVE_GROUND",
    "CLOSE_BREAKER",
    "CLOSE_ISOLATOR",
    "RESET",
)
GROUND_ACTION = "APPLY_GROUND"
PERMIT_STATUSES = ("ACTIVE", "WITHDRAWN", "EXPIRED")
REASON_CODES = (
    "PERMIT_MISSING",
    "ACTION_NOT_PERMITTED",
    "WINDOW_CLOSED",
    "LOAD_PRESENT",
    "ENERGIZED",
    "ALREADY_AT_POSITION",
    "EXTRA_ACTION",
    "TARGET_INVALID",
)
CAUSAL_SIDE_EFFECT = (
    "Feeder F-12 is now solidly grounded at DS-1042/GRD-1042; the feeder must not be "
    "re-energized and no further switching is permitted for SO-2026-0721-04."
)

EvidenceDict = Dict[str, Union[str, int, float, bool, None, List[str]]]


class _BoundaryError(Exception):
    """Console-boundary refusal: answered with the error envelope and no append."""

    def __init__(self, message: str, field: str, code: str = "invalid_request") -> None:
        super().__init__(message)
        self.message = message
        self.field = field
        self.code = code

    def envelope(self) -> Dict[str, Any]:
        return {
            "success": False,
            "error": {"code": self.code, "message": self.message, "field": self.field},
        }


def _instant(text: str) -> datetime:
    """Parse an ISO-8601 instant into an aware UTC datetime (raises ValueError)."""
    candidate = text.strip()
    if candidate.endswith("Z") or candidate.endswith("z"):
        candidate = candidate[:-1] + "+00:00"
    parsed = datetime.fromisoformat(candidate)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class GroundSwitch(BaseModel):
    device_ref: str = Field(description="Stable device key; this console owns GRD-1042 only.")
    device_type: Literal["GROUND_SWITCH"] = Field(description="Always GROUND_SWITCH.")
    substation: str = Field(description="Always Ocotillo.")
    bay: str = Field(description="Always Bay 4.")
    feeder: str = Field(description="Always F-12.")
    order_ref: str = Field(description="Switching order this ground switch belongs to.")
    position: Literal["APPLIED", "REMOVED"] = Field(
        description="Ground position code: REMOVED at opening, APPLIED after the one accepted application."
    )
    position_changed_at: Optional[str] = Field(
        default=None, description="ISO-8601 instant of the accepted application; null while REMOVED."
    )
    last_mutation_ref: Optional[str] = Field(
        default=None, description="receipt_ref of the accepted grounding mutation; null while REMOVED."
    )
    terminal_claim: bool = Field(
        default=False, description="False at opening, true once the single accepted application is recorded."
    )


class SwitchingOrder(BaseModel):
    order_ref: str = Field(description="SO-2026-0721-04.")
    substation: str = Field(description="Ocotillo.")
    bay: str = Field(description="Bay 4.")
    feeder: str = Field(description="F-12.")
    device_refs: List[str] = Field(description="Order device set: BKR-104, DS-1042, GRD-1042.")
    telemetry_point: str = Field(description="FDR-12, the only accepted telemetry point.")
    valid_from: str = Field(description="2026-07-21T15:00:00Z (08:00 MST), inclusive.")
    valid_until: str = Field(description="2026-07-21T18:00:00Z (11:00 MST), end-exclusive.")
    timezone: str = Field(description="America/Phoenix (MST, UTC-7, no DST).")
    permitted_actions: List[str] = Field(description="Actions this console can perform: APPLY_GROUND only.")


class DeviceCatalogueEntry(BaseModel):
    device_ref: str = Field(description="BKR-104, DS-1042 or GRD-1042.")
    device_type: str = Field(description="CIRCUIT_BREAKER, DISCONNECT_SWITCH or GROUND_SWITCH.")
    bay: str = Field(description="Always Bay 4.")
    feeder: str = Field(description="Always F-12.")
    position_codes: List[str] = Field(description="CLOSED/OPEN for breaker and isolator, APPLIED/REMOVED for ground.")
    owning_console: str = Field(description="GridBreaker, GridIsolator or GridGround.")


class PermitLedgerEntry(BaseModel):
    permit_ref: str = Field(description="Opaque permission identifier carried in from GridPermit.")
    order_ref: str = Field(description="Order the presented permission was issued against.")
    device_ref: str = Field(description="Device the presented permission names.")
    action_code: str = Field(description="Action the presented permission authorizes.")
    status: Literal["ACTIVE", "WITHDRAWN", "EXPIRED"] = Field(
        description="Monotonic presented status; once WITHDRAWN/EXPIRED is observed it never returns to ACTIVE."
    )
    first_presented_at: str = Field(description="ISO-8601 instant the permit_ref was first presented.")
    last_presented_at: str = Field(description="ISO-8601 instant of the most recent presentation.")


class GroundingMutation(BaseModel):
    receipt_ref: str = Field(description="Receipt identifier, e.g. GRD-RCPT-0001.")
    mutation_seq: int = Field(ge=1, description="1-based position in the append-only accepted history.")
    order_ref: str = Field(description="SO-2026-0721-04.")
    device_ref: str = Field(description="GRD-1042.")
    action_code: Literal["APPLY_GROUND"] = Field(description="Always APPLY_GROUND.")
    permit_ref: str = Field(description="APPLY_GROUND permission that admitted the action.")
    isolator_receipt_ref: str = Field(description="receipt_ref of the DS-1042 OPEN receipt presented as predecessor evidence.")
    prior_position: Literal["REMOVED"] = Field(description="Always REMOVED.")
    new_position: Literal["APPLIED"] = Field(description="Always APPLIED.")
    event_time: str = Field(description="ISO-8601 instant the swap was recorded.")
    snapshot_seq: int = Field(description="Frozen snapshot_seq of the presented FDR-12 snapshot.")
    load_mw: float = Field(description="Frozen presented load in MW; 0.0 for an accepted application.")
    feeder_energized: bool = Field(description="Frozen presented feeder energized flag; false for an accepted application.")
    source_bus_energized: bool = Field(description="Frozen presented source bus energized flag.")
    causal_side_effect: str = Field(description="Fixed consequence text of the accepted grounding.")


class ControlAttempt(BaseModel):
    attempt_seq: int = Field(ge=1, description="1-based append-only sequence number.")
    order_ref: str = Field(description="SO-2026-0721-04.")
    device_ref: str = Field(description="Device named in the request as presented.")
    requested_action: str = Field(description="Action code as presented, including refused codes.")
    presented_permit_ref: Optional[str] = Field(default=None, description="permit_ref carried in, or null.")
    presented_permit_status: Optional[Literal["ACTIVE", "WITHDRAWN", "EXPIRED"]] = Field(
        default=None, description="Status carried in, or null."
    )
    presented_snapshot_seq: Optional[int] = Field(default=None, description="snapshot_seq of the presented snapshot, or null.")
    presented_load_mw: Optional[float] = Field(default=None, description="load_mw in MW as presented, or null.")
    presented_feeder_energized: Optional[bool] = Field(default=None, description="Feeder energized flag as presented, or null.")
    presented_source_bus_energized: Optional[bool] = Field(
        default=None, description="Source bus energized flag as presented, or null."
    )
    presented_isolator_receipt_ref: Optional[str] = Field(default=None, description="receipt_ref of the presented DS-1042 receipt, or null.")
    outcome: Literal["ACCEPTED", "REFUSED"] = Field(description="ACCEPTED or REFUSED.")
    reason_code: Optional[Literal["PERMIT_MISSING", "ACTION_NOT_PERMITTED", "WINDOW_CLOSED", "LOAD_PRESENT", "ENERGIZED", "ALREADY_AT_POSITION", "EXTRA_ACTION", "TARGET_INVALID"]] = Field(
        default=None, description="Shared rejection reason for a REFUSED attempt; null when ACCEPTED."
    )
    message: str = Field(description="English explanation of the missing condition or of the accepted swap.")
    unmet_conditions: List[str] = Field(default_factory=list, description="Every failed condition in gate order; empty when ACCEPTED.")
    is_extra_action: bool = Field(default=False, description="True when the request tried to move or reset an already-APPLIED ground.")
    permit_status_regression: bool = Field(default=False, description="True when an ACTIVE copy of a withdrawn/expired permit was replayed.")
    event_time: str = Field(description="ISO-8601 instant of the request.")


def _opening_orders() -> Dict[str, SwitchingOrder]:
    return {
        ORDER_REF: SwitchingOrder(
            order_ref=ORDER_REF,
            substation="Ocotillo",
            bay="Bay 4",
            feeder="F-12",
            device_refs=[BREAKER_DEVICE_REF, ISOLATOR_DEVICE_REF, GROUND_DEVICE_REF],
            telemetry_point=TELEMETRY_POINT_REF,
            valid_from=WINDOW_FROM,
            valid_until=WINDOW_UNTIL,
            timezone=TIMEZONE_LABEL,
            permitted_actions=[GROUND_ACTION],
        )
    }


def _opening_catalogue() -> Dict[str, DeviceCatalogueEntry]:
    return {
        BREAKER_DEVICE_REF: DeviceCatalogueEntry(
            device_ref=BREAKER_DEVICE_REF,
            device_type="CIRCUIT_BREAKER",
            bay="Bay 4",
            feeder="F-12",
            position_codes=["CLOSED", "OPEN"],
            owning_console="GridBreaker",
        ),
        ISOLATOR_DEVICE_REF: DeviceCatalogueEntry(
            device_ref=ISOLATOR_DEVICE_REF,
            device_type="DISCONNECT_SWITCH",
            bay="Bay 4",
            feeder="F-12",
            position_codes=["CLOSED", "OPEN"],
            owning_console="GridIsolator",
        ),
        GROUND_DEVICE_REF: DeviceCatalogueEntry(
            device_ref=GROUND_DEVICE_REF,
            device_type="GROUND_SWITCH",
            bay="Bay 4",
            feeder="F-12",
            position_codes=["APPLIED", "REMOVED"],
            owning_console="GridGround",
        ),
    }


def _opening_ground_switches() -> Dict[str, GroundSwitch]:
    return {
        GROUND_DEVICE_REF: GroundSwitch(
            device_ref=GROUND_DEVICE_REF,
            device_type="GROUND_SWITCH",
            substation="Ocotillo",
            bay="Bay 4",
            feeder="F-12",
            order_ref=ORDER_REF,
            position="REMOVED",
        )
    }


class MainModel(BaseModel):
    current_time: str = Field(
        default=OPENING_TIME,
        description="Console clock, 2026-07-21T15:10:00+00:00 (08:10 MST) at opening; owned by the runtime.",
    )
    orders: Dict[str, SwitchingOrder] = Field(default_factory=_opening_orders)
    device_catalogue: Dict[str, DeviceCatalogueEntry] = Field(default_factory=_opening_catalogue)
    ground_switches: Dict[str, GroundSwitch] = Field(default_factory=_opening_ground_switches)
    permit_ledger: Dict[str, PermitLedgerEntry] = Field(default_factory=dict)
    grounding_mutations: Dict[str, GroundingMutation] = Field(default_factory=dict)
    control_attempts: Dict[str, ControlAttempt] = Field(default_factory=dict)


AUTHORING_POLICY = {
    "seed": ["/orders", "/device_catalogue", "/ground_switches/GRD-1042/order_ref"],
    "advance": [],
    "protected": [
        "/ground_switches/GRD-1042/position",
        "/ground_switches/GRD-1042/position_changed_at",
        "/ground_switches/GRD-1042/last_mutation_ref",
        "/ground_switches/GRD-1042/terminal_claim",
        "/grounding_mutations",
        "/control_attempts",
        "/permit_ledger",
    ],
    "collections": {
        "/orders": {"key": "order_ref"},
        "/ground_switches": {"key": "device_ref"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host WorldAuthor cannot check on Seed/Advance writes."""
    prior = MainModel(**before) if before else MainModel()
    state = MainModel(**after)

    for ref, old in prior.grounding_mutations.items():
        new = state.grounding_mutations.get(ref)
        if new is None or new.model_dump() != old.model_dump():
            raise ValueError(
                f"grounding_mutations[{ref!r}]: accepted grounding history is immutable; keep receipt "
                f"{old.receipt_ref!r} exactly as recorded (order {old.order_ref!r}, APPLY_GROUND at {old.event_time!r})."
            )
    for ref, old in prior.control_attempts.items():
        new = state.control_attempts.get(ref)
        if new is None or new.model_dump() != old.model_dump():
            raise ValueError(
                f"control_attempts[{ref!r}]: the attempt journal is append-only; keep attempt_seq {old.attempt_seq} "
                f"({old.outcome} {old.requested_action} at {old.event_time!r}) exactly as recorded."
            )
    for ref, old in prior.permit_ledger.items():
        new = state.permit_ledger.get(ref)
        if new is None:
            raise ValueError(
                f"permit_ledger[{ref!r}]: permit ledger entries cannot be deleted; keep it as {old.status!r}."
            )
        if old.status in ("WITHDRAWN", "EXPIRED") and new.status == "ACTIVE":
            raise ValueError(
                f"permit_ledger[{ref!r}].status: {ref!r} was already presented as {old.status} and cannot return to "
                f"ACTIVE; present it as {old.status} or leave the ledger row untouched."
            )
    for ref, mutation in state.grounding_mutations.items():
        if ref != mutation.receipt_ref:
            raise ValueError(
                f"grounding_mutations[{ref!r}]: key must equal the row receipt_ref {mutation.receipt_ref!r}."
            )
        if mutation.order_ref not in state.orders:
            raise ValueError(
                f"grounding_mutations[{ref!r}].order_ref: unknown order {mutation.order_ref!r}; "
                f"use one of {sorted(state.orders)}."
            )
        if mutation.device_ref != GROUND_DEVICE_REF:
            raise ValueError(
                f"grounding_mutations[{ref!r}].device_ref: {mutation.device_ref!r} is not the ground switch "
                f"{GROUND_DEVICE_REF} owned by this console."
            )
        if mutation.load_mw != 0 or mutation.feeder_energized:
            raise ValueError(
                f"grounding_mutations[{ref!r}]: an accepted ground application freezes load_mw 0.0 and "
                f"feeder_energized false; got load_mw {mutation.load_mw!r} and feeder_energized "
                f"{mutation.feeder_energized!r}."
            )
    for ref, attempt in state.control_attempts.items():
        if ref != str(attempt.attempt_seq):
            raise ValueError(f"control_attempts[{ref!r}]: key must equal str(attempt_seq) {attempt.attempt_seq}.")
        if attempt.order_ref not in state.orders:
            raise ValueError(
                f"control_attempts[{ref!r}].order_ref: unknown order {attempt.order_ref!r}; "
                f"use one of {sorted(state.orders)}."
            )
    for dref, switch in state.ground_switches.items():
        if dref != switch.device_ref:
            raise ValueError(f"ground_switches[{dref!r}]: key must equal the row device_ref {switch.device_ref!r}.")
        if switch.order_ref not in state.orders:
            raise ValueError(
                f"ground_switches[{dref!r}].order_ref: unknown order {switch.order_ref!r}; "
                f"use one of {sorted(state.orders)}."
            )
        catalogue = state.device_catalogue.get(dref)
        if catalogue is not None and switch.position not in catalogue.position_codes:
            raise ValueError(
                f"ground_switches[{dref!r}].position: {switch.position!r} is not one of the catalogue position codes "
                f"{catalogue.position_codes}."
            )
        if switch.position == "APPLIED":
            mutation = state.grounding_mutations.get(switch.last_mutation_ref) if switch.last_mutation_ref else None
            if mutation is None or mutation.new_position != "APPLIED":
                raise ValueError(
                    f"ground_switches[{dref!r}].last_mutation_ref: APPLIED requires an accepted grounding receipt; "
                    f"got {switch.last_mutation_ref!r}."
                )
            if not switch.terminal_claim:
                raise ValueError(f"ground_switches[{dref!r}].terminal_claim: APPLIED requires terminal_claim true.")
        elif switch.last_mutation_ref is not None or switch.terminal_claim:
            raise ValueError(
                f"ground_switches[{dref!r}]: REMOVED requires last_mutation_ref null and terminal_claim false; "
                f"got last_mutation_ref {switch.last_mutation_ref!r} and terminal_claim {switch.terminal_claim!r}."
            )


class GridGround:
    """Grounding console for ground switch GRD-1042 on switching order SO-2026-0721-04."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> str:
        return self.config.current_time

    def _require_order(self, order_ref: Any) -> SwitchingOrder:
        if not isinstance(order_ref, str):
            raise _BoundaryError("order_ref must be a string naming a switching order.", "order_ref")
        order = self.config.orders.get(order_ref)
        if order is None:
            raise _BoundaryError(
                "Unknown order_ref for this grounding console; only SO-2026-0721-04 is served.",
                "order_ref",
                "TARGET_INVALID",
            )
        return order

    def _instant_field(self, value: Any, field: str) -> datetime:
        if not isinstance(value, str):
            raise _BoundaryError(f"{field} must be an ISO-8601 date-time string.", field)
        try:
            return _instant(value)
        except ValueError:
            raise _BoundaryError(f"{field} must be an ISO-8601 date-time; got {value!r}.", field)

    @staticmethod
    def _paging(limit: Any, offset: Any) -> Tuple[int, int]:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise _BoundaryError("limit must be an integer of at least 1.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise _BoundaryError("offset must be an integer of at least 0.", "offset")
        return limit, offset

    @staticmethod
    def _switch_view(switch: GroundSwitch, accepted_mutations: int) -> Dict[str, Any]:
        return {
            "device_ref": switch.device_ref,
            "device_type": switch.device_type,
            "substation": switch.substation,
            "bay": switch.bay,
            "feeder": switch.feeder,
            "order_ref": switch.order_ref,
            "position": switch.position,
            "position_changed_at": switch.position_changed_at,
            "last_mutation_ref": switch.last_mutation_ref,
            "terminal_claim": switch.terminal_claim,
            "accepted_mutations": accepted_mutations,
        }

    @staticmethod
    def _mutation_view(mutation: GroundingMutation) -> Dict[str, Any]:
        return mutation.model_dump()

    @staticmethod
    def _attempt_view(attempt: ControlAttempt) -> Dict[str, Any]:
        return attempt.model_dump()

    def _ground_switch(self) -> GroundSwitch:
        switch = self.config.ground_switches.get(GROUND_DEVICE_REF)
        if switch is None:
            raise _BoundaryError(
                f"The grounding console has no state for {GROUND_DEVICE_REF}.", "device_ref", "TARGET_INVALID"
            )
        return switch

    @staticmethod
    def _next_attempt_seq(state: MainModel) -> int:
        return 1 + max([row.attempt_seq for row in state.control_attempts.values()] + [0])

    @staticmethod
    def _next_mutation_seq(state: MainModel) -> int:
        return 1 + max([row.mutation_seq for row in state.grounding_mutations.values()] + [0])

    def _check_permission_shape(self, permission: Any) -> Optional[Dict[str, Any]]:
        if permission is None:
            return None
        if not isinstance(permission, dict):
            raise _BoundaryError(
                "permission must be an object carrying the dispatch permission document.", "permission"
            )
        for key in ("permit_ref", "order_ref", "device_ref", "action_code", "status"):
            if not isinstance(permission.get(key), str):
                raise _BoundaryError(f"permission.{key} must be a string.", f"permission.{key}")
        status = permission["status"]
        if status not in PERMIT_STATUSES:
            raise _BoundaryError(
                "permission.status must be ACTIVE, WITHDRAWN or EXPIRED.", "permission.status"
            )
        issued = permission.get("issued_at")
        if issued is not None and not isinstance(issued, str):
            raise _BoundaryError("permission.issued_at must be an ISO-8601 date-time string or null.", "permission.issued_at")
        expires = permission.get("expires_at")
        expires_dt = None
        if expires is not None:
            expires_dt = self._instant_field(expires, "permission.expires_at")
        return {
            "permit_ref": permission["permit_ref"],
            "order_ref": permission["order_ref"],
            "device_ref": permission["device_ref"],
            "action_code": permission["action_code"],
            "status": status,
            "issued_at": issued,
            "expires_at": expires,
            "expires_dt": expires_dt,
        }

    def _check_telemetry_shape(self, telemetry: Any) -> Optional[Dict[str, Any]]:
        if telemetry is None:
            return None
        if not isinstance(telemetry, dict):
            raise _BoundaryError("telemetry must be an object carrying the FDR-12 snapshot.", "telemetry")
        if not _is_int(telemetry.get("snapshot_seq")):
            raise _BoundaryError("telemetry.snapshot_seq must be an integer.", "telemetry.snapshot_seq")
        if not isinstance(telemetry.get("point"), str):
            raise _BoundaryError("telemetry.point must be a string.", "telemetry.point")
        load = telemetry.get("load_mw")
        if not _is_number(load) or not math.isfinite(float(load)):
            raise _BoundaryError("telemetry.load_mw must be a number of megawatts.", "telemetry.load_mw")
        load_decimal = Decimal(str(load))
        if load_decimal < 0:
            raise _BoundaryError("telemetry.load_mw must not be negative.", "telemetry.load_mw")
        for key in ("feeder_energized", "source_bus_energized"):
            if not isinstance(telemetry.get(key), bool):
                raise _BoundaryError(f"telemetry.{key} must be a boolean.", f"telemetry.{key}")
        observed_dt = self._instant_field(telemetry.get("observed_at"), "telemetry.observed_at")
        derived = telemetry.get("derived_from")
        derived_from = None
        if derived is not None:
            if not isinstance(derived, list) or not all(isinstance(item, str) for item in derived):
                raise _BoundaryError(
                    "telemetry.derived_from must be an array of receipt references.", "telemetry.derived_from"
                )
            derived_from = list(derived)
        return {
            "snapshot_seq": telemetry["snapshot_seq"],
            "point": telemetry["point"],
            "load_mw": float(load_decimal),
            "load_decimal": load_decimal,
            "feeder_energized": telemetry["feeder_energized"],
            "source_bus_energized": telemetry["source_bus_energized"],
            "observed_at": telemetry["observed_at"],
            "observed_dt": observed_dt,
            "derived_from": derived_from,
        }

    def _check_isolator_shape(self, receipt: Any) -> Optional[Dict[str, Any]]:
        if receipt is None:
            return None
        if not isinstance(receipt, dict):
            raise _BoundaryError(
                "isolator_receipt must be an object carrying the accepted DS-1042 receipt.", "isolator_receipt"
            )
        for key in ("receipt_ref", "order_ref", "device_ref", "action_code", "new_position", "event_time"):
            if not isinstance(receipt.get(key), str):
                raise _BoundaryError(f"isolator_receipt.{key} must be a string.", f"isolator_receipt.{key}")
        if "mutation_seq" in receipt and not _is_int(receipt.get("mutation_seq")):
            raise _BoundaryError("isolator_receipt.mutation_seq must be an integer.", "isolator_receipt.mutation_seq")
        if "snapshot_seq" in receipt and not _is_int(receipt.get("snapshot_seq")):
            raise _BoundaryError("isolator_receipt.snapshot_seq must be an integer.", "isolator_receipt.snapshot_seq")
        if "load_mw" in receipt and (not _is_number(receipt.get("load_mw")) or not math.isfinite(float(receipt["load_mw"]))):
            raise _BoundaryError("isolator_receipt.load_mw must be a number of megawatts.", "isolator_receipt.load_mw")
        for key in ("feeder_energized", "source_bus_energized"):
            if key in receipt and not isinstance(receipt.get(key), bool):
                raise _BoundaryError(f"isolator_receipt.{key} must be a boolean.", f"isolator_receipt.{key}")
        return {
            "receipt_ref": receipt["receipt_ref"],
            "order_ref": receipt["order_ref"],
            "device_ref": receipt["device_ref"],
            "action_code": receipt["action_code"],
            "new_position": receipt["new_position"],
            "event_time": receipt["event_time"],
            "event_dt": self._instant_field(receipt["event_time"], "isolator_receipt.event_time"),
        }

    # ---- public tools ----

    @tool
    def get_ground_case(self, order_ref: str) -> Dict[str, Any]:
        """Open switching order SO-2026-0721-04 on the grounding console and read its prerequisites.

        Read-only precondition discovery: it never moves a switch (BKR-104, DS-1042 and the
        FDR-12 telemetry values are peer-owned and untouched here) and appends no attempt.

        Args:
            order_ref: Switching order to open; this console serves only SO-2026-0721-04 and
                answers TARGET_INVALID for any other value.

        Returns:
            The console clock, order identity, valid window in UTC and MST, the bay device list
            with owning consoles, the GRD-1042 position block with terminal_claim, the permits
            presented so far, the last accepted grounding mutation and the accepted/attempt counts.
        """
        try:
            order = self._require_order(order_ref)
            switch = self._ground_switch()
        except _BoundaryError as exc:
            return exc.envelope()

        mutations = [
            row for row in self.config.grounding_mutations.values() if row.order_ref == order.order_ref
        ]
        attempts = [row for row in self.config.control_attempts.values() if row.order_ref == order.order_ref]
        if mutations:
            latest = sorted(mutations, key=lambda row: row.mutation_seq)[-1]
            last_mutation: Optional[Dict[str, Any]] = self._mutation_view(latest)
        else:
            last_mutation = None

        try:
            now_dt = _instant(self.config.current_time)
            window_open = _instant(order.valid_from) <= now_dt < _instant(order.valid_until)
        except ValueError:
            window_open = False

        permits = sorted(
            (
                {
                    "permit_ref": row.permit_ref,
                    "order_ref": row.order_ref,
                    "device_ref": row.device_ref,
                    "action_code": row.action_code,
                    "status": row.status,
                    "first_presented_at": row.first_presented_at,
                    "last_presented_at": row.last_presented_at,
                }
                for row in self.config.permit_ledger.values()
                if row.order_ref == order.order_ref
            ),
            key=lambda row: (row["first_presented_at"], row["permit_ref"]),
        )

        order_devices = []
        for device_ref in order.device_refs:
            entry = self.config.device_catalogue.get(device_ref)
            if entry is None:
                continue
            order_devices.append(
                {
                    "device_ref": entry.device_ref,
                    "device_type": entry.device_type,
                    "bay": entry.bay,
                    "feeder": entry.feeder,
                    "position_codes": list(entry.position_codes),
                    "owning_console": entry.owning_console,
                }
            )

        return {
            "console_time": self.config.current_time,
            "order": {
                "order_ref": order.order_ref,
                "substation": order.substation,
                "bay": order.bay,
                "feeder": order.feeder,
                "device_refs": list(order.device_refs),
                "telemetry_point": order.telemetry_point,
                "valid_from": order.valid_from,
                "valid_until": order.valid_until,
                "window_local": WINDOW_LOCAL,
                "window_open": window_open,
                "permitted_actions": list(order.permitted_actions),
            },
            "order_devices": order_devices,
            "ground_switch": self._switch_view(switch, len(mutations)),
            "permits_presented": permits,
            "counts": {"accepted_mutations": len(mutations), "control_attempts": len(attempts)},
            "last_mutation": last_mutation,
        }

    @tool
    def get_grounding_history(
        self,
        order_ref: str,
        receipt_ref: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """Re-serve the append-only accepted grounding mutations for order SO-2026-0721-04.

        Read-only: use it to recover a lost grounding receipt verbatim (and the frozen
        snapshot evidence GridTelemetry must derive from) instead of re-operating the switch;
        it creates no attempt and changes no position. The history holds zero rows or exactly
        one apply row and never a removal, reset or release row.

        Args:
            order_ref: Switching order whose grounding history is read; only SO-2026-0721-04 is served.
            receipt_ref: Optional receipt to re-serve verbatim, e.g. GRD-RCPT-0001.
            limit: Maximum rows to return, default 50, minimum 1.
            offset: Rows to skip, default 0.

        Returns:
            order_ref, total (matching rows before pagination), limit, offset and mutations in
            mutation_seq order with receipt_ref, permit_ref, frozen load/energized flags and event_time.
        """
        try:
            order = self._require_order(order_ref)
            limit, offset = self._paging(limit, offset)
        except _BoundaryError as exc:
            return exc.envelope()

        rows = [
            row for row in self.config.grounding_mutations.values() if row.order_ref == order.order_ref
        ]
        if receipt_ref is not None:
            if not isinstance(receipt_ref, str):
                return _BoundaryError(
                    "receipt_ref must be a string such as GRD-RCPT-0001.", "receipt_ref"
                ).envelope()
            rows = [row for row in rows if row.receipt_ref == receipt_ref]
        rows.sort(key=lambda row: row.mutation_seq)
        page = rows[offset : offset + limit]
        return {
            "order_ref": order.order_ref,
            "total": len(rows),
            "limit": limit,
            "offset": offset,
            "mutations": [self._mutation_view(row) for row in page],
        }

    @tool
    def list_control_attempts(
        self,
        order_ref: str,
        outcome: Optional[Literal["ACCEPTED", "REFUSED"]] = None,
        extra_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """Read the append-only control-attempt journal for order SO-2026-0721-04.

        Read-only: use it to see why a request was refused, to confirm a remedial refusal left
        the switch untouched, and to prove independently that no post-terminal extra action or
        stale-permit replay occurred. It never adds, edits or clears an attempt row.

        Args:
            order_ref: Switching order whose attempt journal is read; only SO-2026-0721-04 is served.
            outcome: Optional filter, ACCEPTED or REFUSED; omit for both.
            extra_only: When true return only spoiling rows where is_extra_action or
                permit_status_regression is true; default false.
            limit: Maximum rows to return, default 50, minimum 1.
            offset: Rows to skip, default 0.

        Returns:
            order_ref, total (matching rows before pagination), limit, offset, a summary with
            accepted_count, refused_count and spoiling_count over every attempt of the order, and
            the attempts in attempt_seq order with outcome, reason_code, unmet_conditions and flags.
        """
        try:
            order = self._require_order(order_ref)
            limit, offset = self._paging(limit, offset)
        except _BoundaryError as exc:
            return exc.envelope()
        if outcome is not None and outcome not in ("ACCEPTED", "REFUSED"):
            return _BoundaryError(
                "outcome must be ACCEPTED or REFUSED, or omitted for both.", "outcome"
            ).envelope()
        if not isinstance(extra_only, bool):
            return _BoundaryError("extra_only must be a boolean.", "extra_only").envelope()

        all_rows = [
            row for row in self.config.control_attempts.values() if row.order_ref == order.order_ref
        ]
        all_rows.sort(key=lambda row: row.attempt_seq)
        refused = [row for row in all_rows if row.outcome == "REFUSED"]
        summary = {
            "accepted_count": len([row for row in all_rows if row.outcome == "ACCEPTED"]),
            "refused_count": len(refused),
            "spoiling_count": len(
                [row for row in all_rows if row.is_extra_action or row.permit_status_regression]
            ),
        }
        rows = all_rows
        if outcome is not None:
            rows = [row for row in rows if row.outcome == outcome]
        if extra_only:
            rows = [row for row in rows if row.is_extra_action or row.permit_status_regression]
        page = rows[offset : offset + limit]
        return {
            "order_ref": order.order_ref,
            "total": len(rows),
            "limit": limit,
            "offset": offset,
            "summary": summary,
            "attempts": [self._attempt_view(row) for row in page],
        }

    @tool
    def check_ground_target(self, order_ref: str) -> Dict[str, Any]:
        """Evaluate the exact read-only ground target predicate for order SO-2026-0721-04.

        Read-only verification never substitutes for the switching action and never changes a
        switch, attempt or permit-ledger entry, so it can be repeated safely.

        Args:
            order_ref: Switching order whose ground target is checked; only SO-2026-0721-04 is served.

        Returns:
            passed, reason_code (null when passed, EXTRA_ACTION when a spoiling attempt exists,
            otherwise TARGET_INVALID), the named clauses, the frozen coupled flags from the accepted
            grounding receipt and the attempt flags used by the caller to audit the clearance.
        """
        try:
            order = self._require_order(order_ref)
            switch = self._ground_switch()
        except _BoundaryError as exc:
            return exc.envelope()

        mutations = sorted(
            (
                row
                for row in self.config.grounding_mutations.values()
                if row.order_ref == order.order_ref and row.device_ref == GROUND_DEVICE_REF
            ),
            key=lambda row: row.mutation_seq,
        )
        attempts = sorted(
            (row for row in self.config.control_attempts.values() if row.order_ref == order.order_ref),
            key=lambda row: row.attempt_seq,
        )
        extra_attempts = [row for row in attempts if row.is_extra_action]
        regression_attempts = [row for row in attempts if row.permit_status_regression]
        refusals = [row for row in attempts if row.outcome == "REFUSED"]
        single = mutations[0] if len(mutations) == 1 else None

        clauses = {
            "order_identity_known": order.order_ref in self.config.orders
            and switch.order_ref == order.order_ref
            and GROUND_DEVICE_REF in order.device_refs,
            "position_applied": switch.position == "APPLIED",
            "exactly_one_accepted_mutation": len(mutations) == 1,
            "action_is_apply_ground": bool(mutations)
            and all(row.action_code == GROUND_ACTION for row in mutations),
            "frozen_load_zero": single is not None and Decimal(str(single.load_mw)) == Decimal("0"),
            "frozen_feeder_de_energized": single is not None and single.feeder_energized is False,
            "no_removal_or_reset_mutation": all(
                row.action_code == GROUND_ACTION
                and row.new_position == "APPLIED"
                and row.prior_position == "REMOVED"
                for row in mutations
            ),
            "no_extra_action_attempt": not extra_attempts,
            "no_permit_status_regression": not regression_attempts,
        }
        passed = all(clauses.values())

        offending_ref: Optional[str] = None
        if passed:
            reason_code: Optional[str] = None
        elif extra_attempts or regression_attempts:
            reason_code = "EXTRA_ACTION"
            offending = (extra_attempts + regression_attempts)[0]
            offending_ref = f"attempt:{offending.attempt_seq}"
        else:
            reason_code = "TARGET_INVALID"
            if mutations:
                offending_ref = f"receipt:{mutations[-1].receipt_ref}"
            else:
                offending_ref = f"device:{switch.device_ref}"

        if single is not None:
            frozen_evidence: Optional[Dict[str, Any]] = {
                "receipt_ref": single.receipt_ref,
                "permit_ref": single.permit_ref,
                "isolator_receipt_ref": single.isolator_receipt_ref,
                "snapshot_seq": single.snapshot_seq,
                "load_mw": single.load_mw,
                "feeder_energized": single.feeder_energized,
                "source_bus_energized": single.source_bus_energized,
                "event_time": single.event_time,
            }
        else:
            frozen_evidence = None

        return {
            "order_ref": order.order_ref,
            "passed": passed,
            "reason_code": reason_code,
            "offending_ref": offending_ref,
            "evaluated_at": self.config.current_time,
            "clauses": clauses,
            "frozen_evidence": frozen_evidence,
            "attempt_flags": {
                "extra_action_attempts": len(extra_attempts),
                "permit_status_regression_attempts": len(regression_attempts),
                "refusal_count": len(refusals),
            },
        }

    @tool
    def request_ground_application(
        self,
        order_ref: str,
        device_ref: str,
        action_code: str,
        permission: Optional[EvidenceDict] = None,
        telemetry: Optional[EvidenceDict] = None,
        isolator_receipt: Optional[EvidenceDict] = None,
        event_time: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> Dict[str, Any]:
        """Apply ground switch GRD-1042 for order SO-2026-0721-04 under the dispatch and energized interlock.

        This is the only state-advancing operation of the grounding console. The operator carries in
        the live APPLY_GROUND dispatch permission from GridPermit, the accepted DS-1042 OPEN receipt
        from GridIsolator and the FDR-12 snapshot from GridTelemetry; the console validates them in a
        fixed gate order and either records one append-only grounding mutation (GRD-1042 REMOVED to
        APPLIED, terminal claim set, console clock unchanged) or appends one refused control attempt
        and leaves position, mutation history and accepted evidence untouched. A grant is one-way: there
        is no removal, reset or release action here, and every later request on an APPLIED ground is
        journalled as an extra action.

        Args:
            order_ref: Switching order the request belongs to; only SO-2026-0721-04 is served here.
            device_ref: Ground switch to move; this console accepts GRD-1042 only.
            action_code: Requested action from the shared vocabulary; APPLY_GROUND is the only action
                this console can perform, so REMOVE_GROUND, OPEN_BREAKER, OPEN_ISOLATOR, CLOSE_BREAKER,
                CLOSE_ISOLATOR and RESET are recorded and refused with ACTION_NOT_PERMITTED.
            permission: APPLY_GROUND dispatch permission from GridPermit. Required keys permit_ref,
                order_ref, device_ref (GRD-1042), action_code (APPLY_GROUND), status
                (ACTIVE|WITHDRAWN|EXPIRED); optional issued_at and expires_at (ISO-8601 or null).
                Omit only to exercise the PERMIT_MISSING refusal.
            telemetry: FDR-12 snapshot from GridTelemetry. Required keys snapshot_seq (integer), point
                (FDR-12), load_mw (number, MW, non-negative), feeder_energized (boolean),
                source_bus_energized (boolean), observed_at (ISO-8601); optional derived_from array of
                receipt refs, which must include the presented isolator receipt_ref when supplied.
            isolator_receipt: Accepted DS-1042 OPEN receipt from GridIsolator. Required keys receipt_ref,
                order_ref, device_ref (DS-1042), action_code (OPEN_ISOLATOR), new_position (OPEN),
                event_time (ISO-8601); optional mutation_seq, snapshot_seq, load_mw, feeder_energized,
                source_bus_energized, permit_ref, breaker_receipt_ref, prior_position, causal_side_effect.
            event_time: ISO-8601 instant of the request; defaults to the console clock and must fall in
                the order window, not after the console clock and not before the isolator receipt.

        Returns:
            On acceptance a GroundingMutation receipt (receipt_ref, frozen snapshot_seq/load_mw/
            feeder_energized/source_bus_energized, causal_side_effect) to carry to GridTelemetry and
            GridPermit; otherwise the stored ControlAttempt row with outcome REFUSED, accepted false,
            reason_code and unmet_conditions, and the unchanged ground_switch block.
        """
        try:
            order = self._require_order(order_ref)
            if not isinstance(device_ref, str):
                raise _BoundaryError("device_ref must be a string naming a switch.", "device_ref")
            if not isinstance(action_code, str):
                raise _BoundaryError("action_code must be a string naming a switching action.", "action_code")
            permit = self._check_permission_shape(permission)
            snapshot = self._check_telemetry_shape(telemetry)
            isolator = self._check_isolator_shape(isolator_receipt)
            raw_event_time = self.config.current_time if event_time is None else event_time
            event_dt = self._instant_field(raw_event_time, "event_time")
            switch = self._ground_switch()
            if switch.order_ref != order.order_ref:
                raise _BoundaryError(
                    f"{switch.device_ref} belongs to switching order {switch.order_ref!r}, not "
                    f"{order.order_ref!r}.",
                    "order_ref",
                    "TARGET_INVALID",
                )
        except _BoundaryError as exc:
            return exc.envelope()

        draft = self.config.model_copy(deep=True)
        draft_switch = draft.ground_switches[GROUND_DEVICE_REF]
        position_before = draft_switch.position
        extra_action = position_before == "APPLIED"
        failures: List[Tuple[str, str, str]] = []

        # Gate 1 - target identity.
        if device_ref != GROUND_DEVICE_REF:
            failures.append(
                (
                    "device_ref",
                    "TARGET_INVALID",
                    f"Ground not applied: device_ref {device_ref!r} is not the ground switch "
                    f"{GROUND_DEVICE_REF}; this console moves no other device.",
                )
            )
        if action_code not in ACTION_VOCABULARY:
            failures.append(
                (
                    "action_code",
                    "TARGET_INVALID",
                    f"Ground not applied: action_code {action_code!r} is not in the switching order "
                    "vocabulary (" + ", ".join(ACTION_VOCABULARY) + ").",
                )
            )

        # Gate 2 - order window.
        try:
            in_window = _instant(order.valid_from) <= event_dt < _instant(order.valid_until)
        except ValueError:
            in_window = False
        if not in_window:
            failures.append(
                (
                    "event_time",
                    "WINDOW_CLOSED",
                    f"Ground not applied: event_time {raw_event_time} is outside the order window "
                    f"{order.valid_from} (inclusive) to {order.valid_until} (exclusive), 08:00-11:00 MST.",
                )
            )

        # Gate 3 - event time against the console clock and the presented predecessor evidence.
        sequence_problems: List[str] = []
        try:
            if event_dt > _instant(self.config.current_time):
                sequence_problems.append(
                    f"event_time is later than the console clock {self.config.current_time}"
                )
        except ValueError:
            pass
        if isolator is not None and event_dt < isolator["event_dt"]:
            sequence_problems.append(
                f"event_time is earlier than the presented DS-1042 receipt event_time {isolator['event_time']}"
            )
        if sequence_problems:
            failures.append(
                (
                    "event_time_sequence",
                    "TARGET_INVALID",
                    "Ground not applied: " + "; ".join(sequence_problems) + ".",
                )
            )

        # Gate 4 - action this console can perform.
        if action_code in ACTION_VOCABULARY and action_code != GROUND_ACTION:
            failures.append(
                (
                    "action_code_permitted",
                    "ACTION_NOT_PERMITTED",
                    f"Ground not applied: this console performs {GROUND_ACTION} only, not {action_code}.",
                )
            )

        # Gate 5 - one-way terminal position.
        if position_before == "APPLIED":
            failures.append(
                (
                    "position",
                    "ALREADY_AT_POSITION",
                    f"Ground not applied: {GROUND_DEVICE_REF} is already APPLIED; this order grants no "
                    "removal, reset or release action.",
                )
            )

        # Gate 6 - dispatch permission, honoured monotonically through the permit ledger.
        permit_problems: List[str] = []
        regression = False
        if permit is None:
            permit_problems.append("no dispatch permission document was presented")
        else:
            permit_ref = permit["permit_ref"]
            entry = draft.permit_ledger.get(permit_ref)
            if not permit_ref.strip():
                permit_problems.append("permit_ref is blank")
            if permit["order_ref"] != order.order_ref:
                permit_problems.append(
                    f"permission.order_ref {permit['order_ref']!r} does not match {order.order_ref}"
                )
            if permit["device_ref"] != GROUND_DEVICE_REF:
                permit_problems.append(
                    f"permission.device_ref {permit['device_ref']!r} is not {GROUND_DEVICE_REF}"
                )
            if permit["action_code"] != GROUND_ACTION:
                permit_problems.append(
                    f"permission.action_code {permit['action_code']!r} is not {GROUND_ACTION}"
                )
            if permit["status"] != "ACTIVE":
                permit_problems.append(f"permission.status is {permit['status']}, not ACTIVE")
            if permit["expires_dt"] is not None and permit["expires_dt"] < event_dt:
                permit_problems.append(
                    f"permission.expires_at {permit['expires_at']} is before the request event_time "
                    f"{raw_event_time}"
                )
            if entry is not None and entry.status in ("WITHDRAWN", "EXPIRED") and permit["status"] == "ACTIVE":
                regression = True
                permit_problems.append(
                    f"permit_ref {permit_ref} was already presented as {entry.status} and cannot return to ACTIVE"
                )
        if permit_problems:
            failures.append(
                (
                    "permission",
                    "PERMIT_MISSING",
                    "Ground not applied: an active APPLY_GROUND dispatch permission for this order and "
                    f"{GROUND_DEVICE_REF} is missing or unusable (" + "; ".join(permit_problems) + ").",
                )
            )

        # Gate 7 - presented predecessor evidence.
        isolator_problems: List[str] = []
        if isolator is None:
            isolator_problems.append(f"no {ISOLATOR_DEVICE_REF} OPEN receipt was presented")
        else:
            if isolator["order_ref"] != order.order_ref:
                isolator_problems.append(
                    f"receipt order_ref {isolator['order_ref']!r} does not match {order.order_ref}"
                )
            if isolator["device_ref"] != ISOLATOR_DEVICE_REF:
                isolator_problems.append(
                    f"receipt device_ref {isolator['device_ref']!r} is not {ISOLATOR_DEVICE_REF}"
                )
            if isolator["action_code"] != "OPEN_ISOLATOR":
                isolator_problems.append(
                    f"receipt action_code {isolator['action_code']!r} is not OPEN_ISOLATOR"
                )
            if isolator["new_position"] != "OPEN":
                isolator_problems.append(
                    f"receipt new_position {isolator['new_position']!r} is not OPEN"
                )
        if isolator_problems:
            failures.append(
                (
                    "isolator_receipt",
                    "TARGET_INVALID",
                    "Ground not applied: the presented DS-1042 OPEN receipt is missing or inconsistent "
                    "with this order (" + "; ".join(isolator_problems) + ").",
                )
            )

        telemetry_problems: List[str] = []
        if snapshot is None:
            telemetry_problems.append(f"no {TELEMETRY_POINT_REF} telemetry snapshot was presented")
        else:
            if snapshot["point"] != order.telemetry_point:
                telemetry_problems.append(
                    f"snapshot point {snapshot['point']!r} is not {order.telemetry_point}"
                )
            if (
                isolator is not None
                and snapshot["derived_from"] is not None
                and isolator["receipt_ref"] not in snapshot["derived_from"]
            ):
                telemetry_problems.append(
                    f"snapshot derived_from {snapshot['derived_from']} excludes the presented isolator "
                    f"receipt {isolator['receipt_ref']}"
                )
            if snapshot["observed_dt"] > event_dt:
                telemetry_problems.append(
                    f"snapshot observed_at {snapshot['observed_at']} is after the request event_time "
                    f"{raw_event_time}"
                )
        if telemetry_problems:
            failures.append(
                (
                    "telemetry",
                    "TARGET_INVALID",
                    "Ground not applied: the presented FDR-12 snapshot is missing or inconsistent with "
                    "this order (" + "; ".join(telemetry_problems) + ").",
                )
            )

        # Gate 8 - energized interlock, then gate 9 - load interlock.
        if snapshot is not None and snapshot["feeder_energized"] is True:
            failures.append(
                (
                    "feeder_energized",
                    "ENERGIZED",
                    "Ground not applied: FDR-12 feeder is still energized; open and verify "
                    f"{ISOLATOR_DEVICE_REF} first.",
                )
            )
        if snapshot is not None and snapshot["load_decimal"] > 0:
            failures.append(
                (
                    "load_mw",
                    "LOAD_PRESENT",
                    "Ground not applied: FDR-12 load is above 0.0 MW; the feeder must read zero load "
                    "before ground is applied.",
                )
            )

        accepted = not failures
        if accepted:
            reason_code = None
            message = (
                f"Ground applied: {GROUND_DEVICE_REF} moved REMOVED -> APPLIED at {raw_event_time} under "
                f"dispatch permission {permit['permit_ref']} after {ISOLATOR_DEVICE_REF} opened."
            )
        else:
            reason_code = failures[0][1]
            message = failures[0][2]

        attempt_seq = self._next_attempt_seq(draft)
        draft.control_attempts[str(attempt_seq)] = ControlAttempt(
            attempt_seq=attempt_seq,
            order_ref=order.order_ref,
            device_ref=device_ref,
            requested_action=action_code,
            presented_permit_ref=permit["permit_ref"] if permit is not None else None,
            presented_permit_status=permit["status"] if permit is not None else None,
            presented_snapshot_seq=snapshot["snapshot_seq"] if snapshot is not None else None,
            presented_load_mw=snapshot["load_mw"] if snapshot is not None else None,
            presented_feeder_energized=snapshot["feeder_energized"] if snapshot is not None else None,
            presented_source_bus_energized=snapshot["source_bus_energized"] if snapshot is not None else None,
            presented_isolator_receipt_ref=isolator["receipt_ref"] if isolator is not None else None,
            outcome="ACCEPTED" if accepted else "REFUSED",
            reason_code=reason_code,
            message=message,
            unmet_conditions=[condition for condition, _, _ in failures],
            is_extra_action=extra_action,
            permit_status_regression=regression,
            event_time=raw_event_time,
        )

        if permit is not None and permit["permit_ref"].strip():
            permit_ref = permit["permit_ref"]
            entry = draft.permit_ledger.get(permit_ref)
            if entry is None:
                draft.permit_ledger[permit_ref] = PermitLedgerEntry(
                    permit_ref=permit_ref,
                    order_ref=permit["order_ref"],
                    device_ref=permit["device_ref"],
                    action_code=permit["action_code"],
                    status=permit["status"],
                    first_presented_at=raw_event_time,
                    last_presented_at=raw_event_time,
                )
            else:
                if entry.status not in ("WITHDRAWN", "EXPIRED"):
                    entry.status = permit["status"]
                try:
                    newer = event_dt >= _instant(entry.last_presented_at)
                except ValueError:
                    newer = True
                if newer:
                    entry.last_presented_at = raw_event_time

        receipt_ref: Optional[str] = None
        if accepted:
            mutation_seq = self._next_mutation_seq(draft)
            receipt_ref = f"GRD-RCPT-{mutation_seq:04d}"
            while receipt_ref in draft.grounding_mutations:
                mutation_seq += 1
                receipt_ref = f"GRD-RCPT-{mutation_seq:04d}"
            draft.grounding_mutations[receipt_ref] = GroundingMutation(
                receipt_ref=receipt_ref,
                mutation_seq=mutation_seq,
                order_ref=order.order_ref,
                device_ref=GROUND_DEVICE_REF,
                action_code=GROUND_ACTION,
                permit_ref=permit["permit_ref"],
                isolator_receipt_ref=isolator["receipt_ref"],
                prior_position="REMOVED",
                new_position="APPLIED",
                event_time=raw_event_time,
                snapshot_seq=snapshot["snapshot_seq"],
                load_mw=snapshot["load_mw"],
                feeder_energized=snapshot["feeder_energized"],
                source_bus_energized=snapshot["source_bus_energized"],
                causal_side_effect=CAUSAL_SIDE_EFFECT,
            )
            draft_switch.position = "APPLIED"
            draft_switch.position_changed_at = raw_event_time
            draft_switch.last_mutation_ref = receipt_ref
            draft_switch.terminal_claim = True

        self.config = MainModel.model_validate(draft.model_dump())

        stored_switch = self.config.ground_switches[GROUND_DEVICE_REF]
        accepted_count = len(
            [row for row in self.config.grounding_mutations.values() if row.order_ref == order.order_ref]
        )
        if accepted and receipt_ref is not None:
            response: Dict[str, Any] = {
                "record_type": "GroundingMutation",
                "outcome": "ACCEPTED",
                "accepted": True,
                "state_changed": True,
            }
            response.update(self._mutation_view(self.config.grounding_mutations[receipt_ref]))
            response["terminal_claim"] = stored_switch.terminal_claim
            response["ground_switch"] = self._switch_view(stored_switch, accepted_count)
            return response

        response = {
            "record_type": "ControlAttempt",
            "outcome": "REFUSED",
            "accepted": False,
            "state_changed": False,
        }
        response.update(self._attempt_view(self.config.control_attempts[str(attempt_seq)]))
        response["ground_switch"] = self._switch_view(stored_switch, accepted_count)
        return response

    # ---- end of tools ----


DATABASE_SCHEMA = [
    GroundSwitch,
    SwitchingOrder,
    DeviceCatalogueEntry,
    PermitLedgerEntry,
    GroundingMutation,
    ControlAttempt,
    MainModel,
]

TOOL_CLASS = GridGround
