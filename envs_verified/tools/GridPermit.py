"""GridPermit - dispatch-permission console for Copper Basin Electric Cooperative.

Switching order SO-2026-0721-04 covers Ocotillo Substation, Bay 4, feeder F-12
(window 2026-07-21 08:00-11:00 MST / 15:00-18:00Z).  This member owns the order
record, the per-action permission documents handed to GridBreaker (BKR-104),
GridIsolator (DS-1042) and GridGround (GRD-1042), the frozen step evidence taken
from presented switch receipts and FDR-12 telemetry snapshots, the append-only
permission journal and the read-only order target predicate.
"""

import math
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

ORDER_REF = "SO-2026-0721-04"
SUBSTATION = "Ocotillo"
BAY = "Bay 4"
FEEDER = "F-12"
TELEMETRY_POINT = "FDR-12"
ORDER_TIMEZONE = "America/Phoenix"
VALID_FROM = "2026-07-21T15:00:00Z"
VALID_UNTIL = "2026-07-21T18:00:00Z"
OPENING_TIME = "2026-07-21T15:10:00+00:00"
OPENING_ISSUED_AT = "2026-07-21T15:00:00Z"
OPENING_PERMIT_REF = "PMT-0721-04-01"

DEVICE_REFS: Dict[str, str] = {
    "OPEN_BREAKER": "BKR-104",
    "OPEN_ISOLATOR": "DS-1042",
    "APPLY_GROUND": "GRD-1042",
}
DEVICE_ORDER: List[str] = ["BKR-104", "DS-1042", "GRD-1042"]
PERMITTED_ACTIONS: List[str] = ["OPEN_BREAKER", "OPEN_ISOLATOR", "APPLY_GROUND"]
EXCLUDED_ACTIONS: List[str] = [
    "CLOSE_BREAKER",
    "CLOSE_ISOLATOR",
    "REMOVE_GROUND",
    "RESET",
    "RELEASE",
]

PositionCode = Literal["CLOSED", "OPEN", "REMOVED", "APPLIED"]
ActionCode = Literal["OPEN_BREAKER", "OPEN_ISOLATOR", "APPLY_GROUND"]
DeviceCode = Literal["BKR-104", "DS-1042", "GRD-1042"]

EvidenceObject = Dict[str, Union[str, int, float, bool, List[str], None]]

_RECEIPT_FIELDS: List[Tuple[str, str]] = [
    ("receipt_ref", "str"),
    ("mutation_seq", "int"),
    ("order_ref", "str"),
    ("device_ref", "str"),
    ("action_code", "str"),
    ("permit_ref", "str"),
    ("prior_position", "str"),
    ("new_position", "str"),
    ("event_time", "str"),
]


class PermitBasis(BaseModel):
    """Evidence relied on when a permission document was issued."""

    receipt_ref: Optional[str] = Field(
        default=None,
        description="Receipt reference the permission was issued on; null for the opening OPEN_BREAKER permission.",
    )
    snapshot_seq: Optional[int] = Field(
        default=None, description="FDR-12 snapshot sequence the permission was issued on."
    )
    load_mw: Optional[float] = Field(
        default=None, description="Presented FDR-12 load in megawatts at issuance."
    )
    feeder_energized: Optional[bool] = Field(
        default=None, description="Presented feeder energized flag at issuance."
    )
    source_bus_energized: Optional[bool] = Field(
        default=None, description="Presented source bus energized flag at issuance."
    )


class SwitchingStepRequirement(BaseModel):
    """Fixed per-step gate table: device, expected position pair and interlocks."""

    step_no: int = Field(default=1, description="Step number 1-3.")
    action_code: str = Field(default="OPEN_BREAKER", description="Action the step authorizes.")
    device_ref: str = Field(default="BKR-104", description="Device the step operates.")
    expected_prior_position: str = Field(default="CLOSED", description="Position before the movement.")
    expected_new_position: str = Field(default="OPEN", description="Position after the movement.")
    requires_prior_step_no: Optional[int] = Field(
        default=None, description="Step whose accepted receipt and snapshot must precede this step."
    )
    requires_zero_load: bool = Field(
        default=True, description="Whether the gating snapshot must show exactly 0.0 MW."
    )
    requires_deenergized_feeder: bool = Field(
        default=True, description="Whether the gating snapshot must show feeder_energized false."
    )


STEP_REQUIREMENTS: Dict[int, SwitchingStepRequirement] = {
    1: SwitchingStepRequirement(
        step_no=1,
        action_code="OPEN_BREAKER",
        device_ref="BKR-104",
        expected_prior_position="CLOSED",
        expected_new_position="OPEN",
        requires_prior_step_no=None,
        requires_zero_load=True,
        requires_deenergized_feeder=True,
    ),
    2: SwitchingStepRequirement(
        step_no=2,
        action_code="OPEN_ISOLATOR",
        device_ref="DS-1042",
        expected_prior_position="CLOSED",
        expected_new_position="OPEN",
        requires_prior_step_no=1,
        requires_zero_load=True,
        requires_deenergized_feeder=True,
    ),
    3: SwitchingStepRequirement(
        step_no=3,
        action_code="APPLY_GROUND",
        device_ref="GRD-1042",
        expected_prior_position="REMOVED",
        expected_new_position="APPLIED",
        requires_prior_step_no=2,
        requires_zero_load=True,
        requires_deenergized_feeder=True,
    ),
}


class SwitchingOrder(BaseModel):
    """GridPermit-owned anchor record for the one switching order this console serves."""

    order_ref: str = Field(default=ORDER_REF, description="Fixed order identifier.")
    substation: str = Field(default=SUBSTATION, description="Substation name.")
    bay: str = Field(default=BAY, description="Bay inside the substation.")
    feeder: str = Field(default=FEEDER, description="Feeder being cleared.")
    telemetry_point: str = Field(default=TELEMETRY_POINT, description="Telemetry point gating the steps.")
    device_refs: Dict[str, str] = Field(
        default_factory=lambda: dict(DEVICE_REFS),
        description="Fixed action-to-device binding.",
    )
    permitted_actions: List[str] = Field(
        default_factory=lambda: list(PERMITTED_ACTIONS),
        description="Closed set of actions that can ever receive a permission.",
    )
    valid_from: str = Field(default=VALID_FROM, description="UTC instant the window opens.")
    valid_until: str = Field(default=VALID_UNTIL, description="UTC instant the window closes.")
    timezone: str = Field(default=ORDER_TIMEZONE, description="Local switching time zone.")
    status: Literal["ACTIVE", "COMPLETE", "SPOILED"] = Field(
        default="ACTIVE", description="Order progress; SPOILED is one-way and terminal."
    )
    current_step: Optional[int] = Field(
        default=1, description="Step 1-3 waiting for its movement; null once COMPLETE or SPOILED."
    )
    accepted_step_count: int = Field(default=0, ge=0, le=3, description="Number of frozen evidence rows.")
    completed_at: Optional[str] = Field(default=None, description="UTC instant of completion, else null.")
    spoiled_at: Optional[str] = Field(default=None, description="UTC instant the order was spoiled, else null.")
    spoilage_receipt_ref: Optional[str] = Field(
        default=None, description="Reference of the unauthorized movement that spoiled the order, else null."
    )


class ActionPermission(BaseModel):
    """Per-action permission document presented unchanged to the switch consoles."""

    permit_ref: str = Field(description="Stable permission identifier, PMT-0721-04-0<step_no>.")
    order_ref: str = Field(default=ORDER_REF, description="Order the permission belongs to.")
    device_ref: DeviceCode = Field(description="Device the permission authorizes operating.")
    action_code: ActionCode = Field(description="Action the permission authorizes.")
    step_no: int = Field(description="Step 1-3 the permission authorizes.")
    status: Literal["ACTIVE", "WITHDRAWN"] = Field(default="ACTIVE", description="Stored status.")
    issued_at: str = Field(description="UTC instant of issuance.")
    valid_until: str = Field(default=VALID_UNTIL, description="Order window close, UTC.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant of withdrawal, else null.")
    withdrawal_reason: Optional[Literal["SUPERSEDED", "ORDER_COMPLETE", "ORDER_SPOILED"]] = Field(
        default=None, description="Why the permission was withdrawn; null while ACTIVE."
    )
    basis: PermitBasis = Field(default_factory=PermitBasis, description="Evidence relied on at issuance.")


class SwitchStepEvidence(BaseModel):
    """Frozen accepted evidence for one switching step; never rewritten."""

    step_no: int = Field(description="1, 2 or 3.")
    action_code: ActionCode = Field(description="Action the step performed.")
    device_ref: DeviceCode = Field(description="Device the step operated.")
    permit_ref: str = Field(description="Permission the step consumed.")
    receipt_ref: str = Field(description="Receipt reference supplied by the owning switch console.")
    mutation_seq: int = Field(description="That console's mutation sequence for the movement.")
    prior_position: PositionCode = Field(description="Position before the movement.")
    new_position: PositionCode = Field(description="Position after the movement.")
    receipt_event_time: str = Field(description="UTC instant the movement was recorded by its owner.")
    snapshot_seq: int = Field(description="FDR-12 snapshot sequence the step was gated on.")
    load_mw: float = Field(description="Presented load in MW; 0.0 for an accepted step.")
    feeder_energized: bool = Field(description="Presented feeder energized flag; false for an accepted step.")
    source_bus_energized: bool = Field(description="Presented source bus energized flag; true for acceptance.")
    derived_from_receipt_refs: List[str] = Field(
        description="Receipt references the gating snapshot was derived from, as presented."
    )
    recorded_at: str = Field(description="UTC instant GridPermit froze the evidence.")


class PermitEvent(BaseModel):
    """Append-only permission-lifecycle journal row."""

    event_seq: int = Field(description="Monotonic sequence starting at 1.")
    order_ref: str = Field(default=ORDER_REF, description="Order the event belongs to.")
    event_type: Literal["ISSUED", "WITHDRAWN", "STEP_ACCEPTED", "COMPLETE", "SPOILED"] = Field(
        description="Lifecycle event kind."
    )
    permit_ref: Optional[str] = Field(default=None, description="Permission the event concerns, else null.")
    action_code: Optional[str] = Field(default=None, description="Action the event concerns, else null.")
    evidence_ref: Optional[str] = Field(default=None, description="Receipt relied on or offending, else null.")
    reason_code: Optional[
        Literal["SUPERSEDED", "ORDER_COMPLETE", "ORDER_SPOILED", "EXTRA_ACTION", "WINDOW_CLOSED"]
    ] = Field(default=None, description="Reason code for withdrawals and spoilage, else null.")
    message: str = Field(description="One English sentence describing the change.")
    event_time: str = Field(description="UTC instant of the event.")


class PermissionAttempt(BaseModel):
    """Append-only decision log of write calls that reached a business outcome."""

    attempt_seq: int = Field(description="Monotonic sequence starting at 1.")
    order_ref: str = Field(default=ORDER_REF, description="Order the call addressed.")
    requested_action_code: Optional[str] = Field(
        default=None, description="Action the completed call requested."
    )
    presented_receipt_ref: Optional[str] = Field(default=None, description="Receipt reference presented.")
    presented_device_ref: Optional[str] = Field(default=None, description="Device named by the presented receipt.")
    presented_action_code: Optional[str] = Field(default=None, description="Action named by the presented receipt.")
    presented_prior_position: Optional[str] = Field(default=None, description="prior_position presented.")
    presented_new_position: Optional[str] = Field(default=None, description="new_position presented.")
    presented_snapshot_seq: Optional[int] = Field(default=None, description="snapshot_seq presented.")
    presented_load_mw: Optional[float] = Field(default=None, description="load_mw presented, in MW.")
    presented_feeder_energized: Optional[bool] = Field(
        default=None, description="feeder_energized presented."
    )
    presented_source_bus_energized: Optional[bool] = Field(
        default=None, description="source_bus_energized presented."
    )
    outcome: Literal["ACCEPTED", "SPOILED"] = Field(description="Decision taken by the call.")
    reason_code: Optional[Literal["EXTRA_ACTION", "WINDOW_CLOSED"]] = Field(
        default=None, description="Reason code for a SPOILED row, else null."
    )
    evidence_ref: Optional[str] = Field(default=None, description="Offending receipt reference, else null.")
    message: str = Field(description="One English sentence describing the decision.")
    event_time: str = Field(description="UTC instant of the decision.")


def _opening_orders() -> Dict[str, SwitchingOrder]:
    order = SwitchingOrder(
        order_ref=ORDER_REF,
        substation=SUBSTATION,
        bay=BAY,
        feeder=FEEDER,
        telemetry_point=TELEMETRY_POINT,
        device_refs=dict(DEVICE_REFS),
        permitted_actions=list(PERMITTED_ACTIONS),
        valid_from=VALID_FROM,
        valid_until=VALID_UNTIL,
        timezone=ORDER_TIMEZONE,
        status="ACTIVE",
        current_step=1,
        accepted_step_count=0,
    )
    return {ORDER_REF: order}


def _opening_permits() -> Dict[str, ActionPermission]:
    permit = ActionPermission(
        permit_ref=OPENING_PERMIT_REF,
        order_ref=ORDER_REF,
        device_ref="BKR-104",
        action_code="OPEN_BREAKER",
        step_no=1,
        status="ACTIVE",
        issued_at=OPENING_ISSUED_AT,
        valid_until=VALID_UNTIL,
        basis=PermitBasis(),
    )
    return {OPENING_PERMIT_REF: permit}


def _opening_events() -> Dict[str, PermitEvent]:
    event = PermitEvent(
        event_seq=1,
        order_ref=ORDER_REF,
        event_type="ISSUED",
        permit_ref=OPENING_PERMIT_REF,
        action_code="OPEN_BREAKER",
        evidence_ref=None,
        reason_code=None,
        message=(
            "OPEN_BREAKER permission issued for BKR-104 as order "
            "SO-2026-0721-04 entered its window."
        ),
        event_time=OPENING_ISSUED_AT,
    )
    return {"1": event}


class MainModel(BaseModel):
    """Complete GridPermit console state."""

    current_time: str = Field(default=OPENING_TIME, description="Console clock, ISO-8601 UTC instant.")
    orders: Dict[str, SwitchingOrder] = Field(
        default_factory=_opening_orders, description="Switching orders keyed by order_ref."
    )
    permits: Dict[str, ActionPermission] = Field(
        default_factory=_opening_permits, description="Permission documents keyed by permit_ref."
    )
    step_evidence: Dict[str, SwitchStepEvidence] = Field(
        default_factory=dict, description="Frozen step evidence keyed by receipt_ref."
    )
    permit_events: Dict[str, PermitEvent] = Field(
        default_factory=_opening_events, description="Permission journal keyed by event_seq."
    )
    permission_attempts: Dict[str, PermissionAttempt] = Field(
        default_factory=dict, description="Decision log keyed by attempt_seq."
    )
    event_seq: int = Field(default=1, description="Last issued permit journal sequence.")
    attempt_seq: int = Field(default=0, description="Last issued decision log sequence.")


DATABASE_SCHEMA = [
    PermitBasis,
    SwitchingStepRequirement,
    SwitchingOrder,
    ActionPermission,
    SwitchStepEvidence,
    PermitEvent,
    PermissionAttempt,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": ["/orders"],
    "advance": [],
    "protected": [
        "/current_time",
        "/event_seq",
        "/attempt_seq",
        "/permits",
        "/step_evidence",
        "/permit_events",
        "/permission_attempts",
        "/orders/*/order_ref",
        "/orders/*/substation",
        "/orders/*/bay",
        "/orders/*/feeder",
        "/orders/*/telemetry_point",
        "/orders/*/device_refs",
        "/orders/*/permitted_actions",
        "/orders/*/valid_from",
        "/orders/*/valid_until",
        "/orders/*/timezone",
    ],
    "collections": {"/orders": {"key": "order_ref"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants Seed or Advance could break."""

    orders = after.get("orders", {}) or {}
    permits = after.get("permits", {}) or {}
    evidence = after.get("step_evidence", {}) or {}
    events = after.get("permit_events", {}) or {}
    attempts = after.get("permission_attempts", {}) or {}

    for key, order in orders.items():
        if order.get("order_ref") != key:
            raise ValueError(
                f"Order stored under {key!r} declares order_ref {order.get('order_ref')!r}; "
                f"the key must equal the order_ref."
            )
        if sorted(order.get("permitted_actions") or []) != sorted(PERMITTED_ACTIONS):
            raise ValueError(
                f"Order {key} permitted_actions must be exactly "
                f"{PERMITTED_ACTIONS}; only closing, removal, reset and release ideas are excluded."
            )
        if order.get("device_refs") != DEVICE_REFS:
            raise ValueError(
                f"Order {key} device_refs must stay {DEVICE_REFS}."
            )
        if order.get("status") == "COMPLETE" and not order.get("completed_at"):
            raise ValueError(f"Order {key} is COMPLETE but completed_at is missing.")
        if order.get("status") == "SPOILED" and not order.get("spoiled_at"):
            raise ValueError(f"Order {key} is SPOILED but spoiled_at is missing.")

    for key, permit in permits.items():
        if permit.get("permit_ref") != key:
            raise ValueError(
                f"Permission stored under {key!r} declares permit_ref "
                f"{permit.get('permit_ref')!r}; the key must equal the permit_ref."
            )
        if permit.get("order_ref") not in orders:
            raise ValueError(
                f"Permission {key} references order {permit.get('order_ref')!r}, which does not exist; "
                f"use {ORDER_REF}."
            )
        action = permit.get("action_code")
        if action not in PERMITTED_ACTIONS:
            raise ValueError(
                f"Permission {key} action_code {action!r} is outside the permitted set "
                f"{PERMITTED_ACTIONS}; closing, removal, reset and release permits cannot exist."
            )
        if DEVICE_REFS[action] != permit.get("device_ref"):
            raise ValueError(
                f"Permission {key} binds {action} to device {permit.get('device_ref')!r}; "
                f"the order binding requires {DEVICE_REFS[action]}."
            )

    for key, row in evidence.items():
        if row.get("receipt_ref") != key:
            raise ValueError(
                f"Evidence stored under {key!r} declares receipt_ref {row.get('receipt_ref')!r}; "
                f"the key must equal the receipt_ref."
            )
        if row.get("permit_ref") not in permits:
            raise ValueError(
                f"Evidence {key} cites permit {row.get('permit_ref')!r}, which does not exist in this console."
            )

    for key, event in events.items():
        if str(event.get("event_seq")) != key:
            raise ValueError(f"Permit event stored under {key!r} has event_seq {event.get('event_seq')!r}.")
        if event.get("order_ref") not in orders:
            raise ValueError(f"Permit event {key} references unknown order {event.get('order_ref')!r}.")

    for key, attempt in attempts.items():
        if str(attempt.get("attempt_seq")) != key:
            raise ValueError(f"Attempt stored under {key!r} has attempt_seq {attempt.get('attempt_seq')!r}.")
        if attempt.get("order_ref") not in orders:
            raise ValueError(f"Attempt {key} references unknown order {attempt.get('order_ref')!r}.")


def _instant(value) -> Optional[datetime]:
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


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _refuse(code: str, message: str, field: str) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _canonical_step(receipt: dict) -> Optional[int]:
    for step_no in (1, 2, 3):
        req = STEP_REQUIREMENTS[step_no]
        if (
            receipt.get("device_ref") == req.device_ref
            and receipt.get("action_code") == req.action_code
            and receipt.get("prior_position") == req.expected_prior_position
            and receipt.get("new_position") == req.expected_new_position
        ):
            return step_no
    return None


def _effective_status(permit: ActionPermission, current_time: str) -> str:
    if permit.status == "WITHDRAWN":
        return "WITHDRAWN"
    now = _instant(current_time)
    until = _instant(permit.valid_until)
    if now is not None and until is not None and now >= until:
        return "EXPIRED"
    return "ACTIVE"


def _permit_payload(permit: ActionPermission, current_time: str) -> dict:
    return {
        "permit_ref": permit.permit_ref,
        "order_ref": permit.order_ref,
        "device_ref": permit.device_ref,
        "action_code": permit.action_code,
        "step_no": permit.step_no,
        "status": permit.status,
        "effective_status": _effective_status(permit, current_time),
        "issued_at": permit.issued_at,
        "valid_until": permit.valid_until,
        "withdrawn_at": permit.withdrawn_at,
        "withdrawal_reason": permit.withdrawal_reason,
        "basis": permit.basis.model_dump(),
    }


def _order_summary(order: SwitchingOrder) -> dict:
    return {
        "order_ref": order.order_ref,
        "status": order.status,
        "current_step": order.current_step,
        "accepted_step_count": order.accepted_step_count,
        "completed_at": order.completed_at,
    }


def _order_spoiled_summary(order: SwitchingOrder) -> dict:
    payload = _order_summary(order)
    payload["spoiled_at"] = order.spoiled_at
    payload["spoilage_receipt_ref"] = order.spoilage_receipt_ref
    return payload


def _evidence_payload(row: SwitchStepEvidence) -> dict:
    return {
        "step_no": row.step_no,
        "action_code": row.action_code,
        "device_ref": row.device_ref,
        "permit_ref": row.permit_ref,
        "receipt_ref": row.receipt_ref,
        "mutation_seq": row.mutation_seq,
        "prior_position": row.prior_position,
        "new_position": row.new_position,
        "receipt_event_time": row.receipt_event_time,
        "snapshot_seq": row.snapshot_seq,
        "load_mw": row.load_mw,
        "feeder_energized": row.feeder_energized,
        "source_bus_energized": row.source_bus_energized,
        "derived_from_receipt_refs": list(row.derived_from_receipt_refs),
        "recorded_at": row.recorded_at,
    }


def _event_payload(event: PermitEvent) -> dict:
    return {
        "event_seq": event.event_seq,
        "order_ref": event.order_ref,
        "event_type": event.event_type,
        "permit_ref": event.permit_ref,
        "action_code": event.action_code,
        "evidence_ref": event.evidence_ref,
        "reason_code": event.reason_code,
        "message": event.message,
        "event_time": event.event_time,
    }


def _attempt_payload(attempt: PermissionAttempt) -> dict:
    return {
        "attempt_seq": attempt.attempt_seq,
        "order_ref": attempt.order_ref,
        "requested_action_code": attempt.requested_action_code,
        "presented_receipt_ref": attempt.presented_receipt_ref,
        "presented_device_ref": attempt.presented_device_ref,
        "presented_action_code": attempt.presented_action_code,
        "presented_prior_position": attempt.presented_prior_position,
        "presented_new_position": attempt.presented_new_position,
        "presented_snapshot_seq": attempt.presented_snapshot_seq,
        "presented_load_mw": attempt.presented_load_mw,
        "presented_feeder_energized": attempt.presented_feeder_energized,
        "presented_source_bus_energized": attempt.presented_source_bus_energized,
        "outcome": attempt.outcome,
        "reason_code": attempt.reason_code,
        "evidence_ref": attempt.evidence_ref,
        "message": attempt.message,
        "event_time": attempt.event_time,
    }


def _paging_refusal(limit, offset) -> Optional[dict]:
    if not _is_int(limit) or limit < 1 or limit > 100:
        return _refuse("TARGET_INVALID", "limit must be an integer between 1 and 100.", "limit")
    if not _is_int(offset) or offset < 0:
        return _refuse("TARGET_INVALID", "offset must be an integer of 0 or greater.", "offset")
    return None


def _page(items: List[dict], limit: int, offset: int) -> dict:
    return {
        "items": items[offset : offset + limit],
        "total": len(items),
        "limit": limit,
        "offset": offset,
    }


class GridPermit:
    """Dispatch-permission console for switching order SO-2026-0721-04."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers

    def _lookup_order(self, order_ref):
        if not isinstance(order_ref, str) or order_ref != ORDER_REF:
            return None, _refuse(
                "TARGET_INVALID",
                f"Unknown switching order {order_ref!r}; the only supported order is {ORDER_REF}.",
                "order_ref",
            )
        order = self.config.orders.get(ORDER_REF)
        if order is None:
            return None, _refuse(
                "TARGET_INVALID",
                f"Switching order {ORDER_REF} does not exist in this console.",
                "order_ref",
            )
        return order, None

    def _order_permits(self, order_ref: str) -> List[ActionPermission]:
        permits = [
            permit
            for _, permit in sorted(self.config.permits.items())
            if permit.order_ref == order_ref
        ]
        return sorted(permits, key=lambda permit: permit.step_no)

    def _active_permit(self, order_ref: str) -> Optional[ActionPermission]:
        for permit_ref in sorted(self.config.permits):
            permit = self.config.permits[permit_ref]
            if permit.order_ref == order_ref and permit.status == "ACTIVE":
                return permit
        return None

    def _frozen_rows(self) -> List[SwitchStepEvidence]:
        return sorted(self.config.step_evidence.values(), key=lambda row: row.step_no)

    def _last_frozen_snapshot_seq(self) -> int:
        last = 0
        for row in self._frozen_rows():
            if row.snapshot_seq > last:
                last = row.snapshot_seq
        return last

    def _last_frozen_receipt_time(self) -> Optional[datetime]:
        last = None
        for row in self._frozen_rows():
            instant = _instant(row.receipt_event_time)
            if instant is not None and (last is None or instant > last):
                last = instant
        return last

    def _append_event(
        self,
        order_ref: str,
        event_type: str,
        permit_ref: Optional[str],
        action_code: Optional[str],
        evidence_ref: Optional[str],
        reason_code: Optional[str],
        message: str,
    ) -> PermitEvent:
        seq = int(self.config.event_seq) + 1
        self.config.event_seq = seq
        event = PermitEvent(
            event_seq=seq,
            order_ref=order_ref,
            event_type=event_type,
            permit_ref=permit_ref,
            action_code=action_code,
            evidence_ref=evidence_ref,
            reason_code=reason_code,
            message=message,
            event_time=self.config.current_time,
        )
        self.config.permit_events[str(seq)] = event
        return event

    def _append_attempt(
        self,
        order_ref: str,
        requested_action_code,
        receipt,
        snapshot,
        outcome: str,
        reason_code,
        evidence_ref,
        message: str,
    ) -> PermissionAttempt:
        seq = int(self.config.attempt_seq) + 1
        self.config.attempt_seq = seq
        receipt = receipt if isinstance(receipt, dict) else {}
        snapshot = snapshot if isinstance(snapshot, dict) else {}

        def _num(value):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return None
            if not math.isfinite(float(value)):
                return None
            return float(value)

        def _bool(value):
            return value if isinstance(value, bool) else None

        def _int(value):
            return value if _is_int(value) else None

        attempt = PermissionAttempt(
            attempt_seq=seq,
            order_ref=order_ref,
            requested_action_code=(
                requested_action_code if isinstance(requested_action_code, str) else None
            ),
            presented_receipt_ref=(
                receipt.get("receipt_ref") if isinstance(receipt.get("receipt_ref"), str) else None
            ),
            presented_device_ref=(
                receipt.get("device_ref") if isinstance(receipt.get("device_ref"), str) else None
            ),
            presented_action_code=(
                receipt.get("action_code") if isinstance(receipt.get("action_code"), str) else None
            ),
            presented_prior_position=(
                receipt.get("prior_position") if isinstance(receipt.get("prior_position"), str) else None
            ),
            presented_new_position=(
                receipt.get("new_position") if isinstance(receipt.get("new_position"), str) else None
            ),
            presented_snapshot_seq=_int(snapshot.get("snapshot_seq")),
            presented_load_mw=_num(snapshot.get("load_mw")),
            presented_feeder_energized=_bool(snapshot.get("feeder_energized")),
            presented_source_bus_energized=_bool(snapshot.get("source_bus_energized")),
            outcome=outcome,
            reason_code=reason_code,
            evidence_ref=evidence_ref,
            message=message,
            event_time=self.config.current_time,
        )
        self.config.permission_attempts[str(seq)] = attempt
        return attempt

    def _spoil(
        self,
        order: SwitchingOrder,
        offending_ref: str,
        reason_code: str,
        message: str,
        receipt=None,
        snapshot=None,
        requested_action=None,
    ) -> dict:
        now = self.config.current_time
        order.status = "SPOILED"
        order.spoiled_at = now
        order.spoilage_receipt_ref = offending_ref
        order.current_step = None
        for permit_ref in sorted(self.config.permits):
            permit = self.config.permits[permit_ref]
            if permit.order_ref != order.order_ref or permit.status != "ACTIVE":
                continue
            permit.status = "WITHDRAWN"
            permit.withdrawn_at = now
            permit.withdrawal_reason = "ORDER_SPOILED"
            self._append_event(
                order.order_ref,
                "WITHDRAWN",
                permit.permit_ref,
                permit.action_code,
                offending_ref,
                "ORDER_SPOILED",
                (
                    f"{permit.action_code} permission {permit.permit_ref} withdrawn with reason "
                    f"ORDER_SPOILED because order {order.order_ref} was spoiled."
                ),
            )
        action_for_event = None
        if isinstance(receipt, dict) and isinstance(receipt.get("action_code"), str):
            action_for_event = receipt["action_code"]
        self._append_event(
            order.order_ref,
            "SPOILED",
            None,
            action_for_event,
            offending_ref,
            reason_code,
            message,
        )
        attempt = self._append_attempt(
            order.order_ref,
            requested_action,
            receipt,
            snapshot,
            "SPOILED",
            reason_code,
            offending_ref,
            message,
        )
        return {
            "outcome": "SPOILED",
            "reason_code": reason_code,
            "evidence_ref": offending_ref,
            "message": message,
            "attempt": _attempt_payload(attempt),
            "order": _order_spoiled_summary(order),
            "active_permission": None,
        }

    def _parse_evidence(self, evidence):
        if evidence is None:
            return None, None, None
        if not isinstance(evidence, dict):
            return None, None, _refuse(
                "TARGET_INVALID",
                "evidence must be an object with 'receipt' and 'telemetry' keys.",
                "evidence",
            )
        raw_receipt = evidence.get("receipt")
        raw_snapshot = evidence.get("telemetry")
        if raw_snapshot is not None and not isinstance(raw_snapshot, dict):
            return None, None, _refuse(
                "TARGET_INVALID",
                "evidence.telemetry must be an object describing the FDR-12 snapshot.",
                "evidence",
            )
        receipt = None
        if raw_receipt is not None:
            if not isinstance(raw_receipt, dict):
                return None, None, _refuse(
                    "TARGET_INVALID",
                    "evidence.receipt must be an object describing the switch receipt.",
                    "evidence",
                )
            typed: Dict[str, Union[str, int]] = {}
            for name, kind in _RECEIPT_FIELDS:
                if name not in raw_receipt:
                    return None, None, _refuse(
                        "TARGET_INVALID",
                        f"evidence.receipt is missing the required key '{name}'.",
                        "evidence",
                    )
                value = raw_receipt[name]
                if kind == "int":
                    if not _is_int(value):
                        return None, None, _refuse(
                            "TARGET_INVALID",
                            f"evidence.receipt.{name} must be an integer.",
                            "evidence",
                        )
                elif not isinstance(value, str):
                    return None, None, _refuse(
                        "TARGET_INVALID",
                        f"evidence.receipt.{name} must be a string.",
                        "evidence",
                    )
                typed[name] = value
            if typed["device_ref"] not in DEVICE_ORDER:
                return None, None, _refuse(
                    "TARGET_INVALID",
                    (
                        f"evidence.receipt.device_ref {typed['device_ref']!r} is not a device of order "
                        f"{ORDER_REF}; expected one of BKR-104, DS-1042 or GRD-1042."
                    ),
                    "evidence",
                )
            receipt = typed
        return receipt, raw_snapshot, None

    def _check_extra_action(self, order: SwitchingOrder, receipt, snapshot, requested_action):
        if receipt is None:
            return None
        if order.status == "SPOILED":
            return None
        rows = self._frozen_rows()
        frozen_by_ref = {row.receipt_ref: row for row in rows}
        frozen_steps = [row.step_no for row in rows]
        step_no = _canonical_step(receipt)
        ref = receipt["receipt_ref"]
        if receipt["order_ref"] != order.order_ref:
            return self._spoil(
                order,
                ref,
                "EXTRA_ACTION",
                (
                    f"Receipt {ref} records a {receipt['device_ref']} movement from "
                    f"{receipt['prior_position']} to {receipt['new_position']} "
                    f"({receipt['action_code']}) attributed to order {receipt['order_ref']!r} rather "
                    f"than to order {order.order_ref}; a movement on this order's devices that this "
                    f"order never authorized spoils it and no corrective permission will be issued."
                ),
                receipt=receipt,
                snapshot=snapshot,
                requested_action=requested_action,
            )
        if step_no is None:
            return self._spoil(
                order,
                ref,
                "EXTRA_ACTION",
                (
                    f"Receipt {ref} records an unauthorized {receipt['device_ref']} movement from "
                    f"{receipt['prior_position']} to {receipt['new_position']} "
                    f"({receipt['action_code']}) that order {order.order_ref} never authorized; the "
                    f"order is spoiled and no corrective permission will be issued."
                ),
                receipt=receipt,
                snapshot=snapshot,
                requested_action=requested_action,
            )
        frozen_row = frozen_by_ref.get(ref)
        if frozen_row is not None and frozen_row.step_no != step_no:
            return self._spoil(
                order,
                ref,
                "EXTRA_ACTION",
                (
                    f"Receipt {ref} is already frozen for step {frozen_row.step_no} of order "
                    f"{order.order_ref} and cannot evidence step {step_no}; the order is spoiled and "
                    f"no corrective permission will be issued."
                ),
                receipt=receipt,
                snapshot=snapshot,
                requested_action=requested_action,
            )
        if frozen_row is None and step_no in frozen_steps:
            return self._spoil(
                order,
                ref,
                "EXTRA_ACTION",
                (
                    f"Receipt {ref} records a second {receipt['device_ref']} "
                    f"{receipt['action_code']} movement that order {order.order_ref} never "
                    f"authorized; the order is spoiled and no corrective permission will be issued."
                ),
                receipt=receipt,
                snapshot=snapshot,
                requested_action=requested_action,
            )
        if isinstance(snapshot, dict):
            refs = snapshot.get("derived_from_receipt_refs")
            if isinstance(refs, list) and all(isinstance(item, str) for item in refs):
                allowed = [row.receipt_ref for row in rows] + [ref]
                for derived_ref in refs:
                    if derived_ref not in allowed:
                        return self._spoil(
                            order,
                            derived_ref,
                            "EXTRA_ACTION",
                            (
                                f"FDR-12 snapshot {snapshot.get('snapshot_seq')} derives from receipt "
                                f"{derived_ref}, which order {order.order_ref} never authorized; the "
                                f"order is spoiled and no corrective permission will be issued."
                            ),
                            receipt=receipt,
                            snapshot=snapshot,
                            requested_action=requested_action,
                        )
        return None

    def _snapshot_shape_refusal(self, snapshot: dict) -> Optional[dict]:
        if not _is_int(snapshot.get("snapshot_seq")):
            return _refuse(
                "TARGET_INVALID", "evidence.telemetry.snapshot_seq must be an integer.", "evidence"
            )
        for key in ("order_ref", "telemetry_point"):
            if not isinstance(snapshot.get(key), str):
                return _refuse(
                    "TARGET_INVALID", f"evidence.telemetry.{key} must be a string.", "evidence"
                )
        load = snapshot.get("load_mw")
        if isinstance(load, bool) or not isinstance(load, (int, float)) or not math.isfinite(float(load)):
            return _refuse(
                "TARGET_INVALID",
                "evidence.telemetry.load_mw must be a finite number of megawatts.",
                "evidence",
            )
        for key in ("feeder_energized", "source_bus_energized"):
            if not isinstance(snapshot.get(key), bool):
                return _refuse(
                    "TARGET_INVALID", f"evidence.telemetry.{key} must be a boolean.", "evidence"
                )
        refs = snapshot.get("derived_from_receipt_refs")
        if not isinstance(refs, list) or not all(isinstance(item, str) for item in refs):
            return _refuse(
                "TARGET_INVALID",
                "evidence.telemetry.derived_from_receipt_refs must be an array of receipt reference strings.",
                "evidence",
            )
        return None


    # ------------------------------------------------------------------- tools

    @tool
    def get_switching_order(self, order_ref: str) -> dict:
        """Read the dispatch case: order identity, window, device bindings, status and permits in force.

        Read-only discovery for the dispatch controller. Nothing is written, no permit is withdrawn
        and the order can never be spoiled by this call, however often it is repeated.

        Args:
            order_ref: Switching order identifier; the only supported value is "SO-2026-0721-04".

        Returns:
            The order record with its window, timezone, action-to-device bindings and closed
            permitted-action set, every permission document issued so far with stored status and
            derived effective_status, and next_step describing the pending step, its expected
            position pair, the next grantable action_code, the frozen receipt refs a gating FDR-12
            snapshot must derive from, and the interlocks it must satisfy; next_step is null once
            the order is COMPLETE or SPOILED. frozen_evidence lists every frozen SwitchStepEvidence
            row (receipt, mutation_seq, receipt_event_time, snapshot_seq, load_mw, energized flags,
            derived_from_receipt_refs, recorded_at) so accepted values stay auditable, and
            next_step.frozen_evidence repeats the rows closed out before the pending step.
        """
        order, refusal = self._lookup_order(order_ref)
        if refusal is not None:
            return refusal
        now = self.config.current_time
        permits = [_permit_payload(permit, now) for permit in self._order_permits(order.order_ref)]
        frozen_payloads = [_evidence_payload(row) for row in self._frozen_rows()]
        next_step = None
        current_step = order.current_step
        if order.status == "ACTIVE" and isinstance(current_step, int) and current_step in STEP_REQUIREMENTS:
            req = STEP_REQUIREMENTS[current_step]
            following = STEP_REQUIREMENTS.get(current_step + 1)
            frozen = self._frozen_rows()
            next_step = {
                "step_no": req.step_no,
                "action_code": req.action_code,
                "device_ref": req.device_ref,
                "expected_prior_position": req.expected_prior_position,
                "expected_new_position": req.expected_new_position,
                "next_action_code": following.action_code if following is not None else None,
                "required_receipt_refs": [
                    row.receipt_ref for row in frozen if row.step_no < current_step
                ],
                "requires_zero_load": req.requires_zero_load,
                "requires_deenergized_feeder": req.requires_deenergized_feeder,
                "frozen_evidence": [
                    payload for payload in frozen_payloads if payload["step_no"] < current_step
                ],
            }
        return {
            "order_ref": order.order_ref,
            "substation": order.substation,
            "bay": order.bay,
            "feeder": order.feeder,
            "telemetry_point": order.telemetry_point,
            "timezone": order.timezone,
            "valid_from": order.valid_from,
            "valid_until": order.valid_until,
            "status": order.status,
            "current_step": order.current_step,
            "accepted_step_count": order.accepted_step_count,
            "completed_at": order.completed_at,
            "spoiled_at": order.spoiled_at,
            "device_refs": dict(order.device_refs),
            "permitted_actions": list(order.permitted_actions),
            "permits": permits,
            "frozen_evidence": frozen_payloads,
            "next_step": next_step,
        }

    @tool
    def list_switching_permits(
        self,
        order_ref: str,
        action_code: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List permission documents verbatim so a lost permit can be re-served under the same permit_ref.

        Read-only; withdrawn documents stay withdrawn and are never reactivated by reading them.

        Args:
            order_ref: Switching order identifier; the only supported value is "SO-2026-0721-04".
            action_code: Optional filter, one of OPEN_BREAKER, OPEN_ISOLATOR, APPLY_GROUND.
            status: Optional filter on effective status: ACTIVE, WITHDRAWN or EXPIRED.
            limit: Page size, 1-100; defaults to 20.
            offset: Number of matching documents to skip; defaults to 0.

        Returns:
            {"items": [...], "total": n, "limit": n, "offset": n} with each item carrying
            permit_ref, order_ref, device_ref, action_code, step_no, status, effective_status (EXPIRED
            derived from the console clock), issued_at, valid_until, withdrawn_at, withdrawal_reason
            and basis evidence refs.
        """
        order, refusal = self._lookup_order(order_ref)
        if refusal is not None:
            return refusal
        paging = _paging_refusal(limit, offset)
        if paging is not None:
            return paging
        if action_code is not None and action_code not in PERMITTED_ACTIONS:
            return _refuse(
                "TARGET_INVALID",
                "action_code must be one of OPEN_BREAKER, OPEN_ISOLATOR or APPLY_GROUND.",
                "action_code",
            )
        if status is not None and status not in ("ACTIVE", "WITHDRAWN", "EXPIRED"):
            return _refuse(
                "TARGET_INVALID",
                "status must be one of ACTIVE, WITHDRAWN or EXPIRED.",
                "status",
            )
        now = self.config.current_time
        items = []
        for permit in self._order_permits(order.order_ref):
            payload = _permit_payload(permit, now)
            if action_code is not None and payload["action_code"] != action_code:
                continue
            if status is not None and payload["effective_status"] != status:
                continue
            items.append(payload)
        return _page(items, limit, offset)

    @tool
    def list_permit_events(
        self,
        order_ref: str,
        event_type: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List the append-only permission journal: what was issued, withdrawn, accepted, completed or spoiled.

        Read-only; the final verification uses it to show every switching permission is withdrawn.

        Args:
            order_ref: Switching order identifier; the only supported value is "SO-2026-0721-04".
            event_type: Optional filter: ISSUED, WITHDRAWN, STEP_ACCEPTED, COMPLETE or SPOILED.
            limit: Page size, 1-100; defaults to 20.
            offset: Number of matching events to skip; defaults to 0.

        Returns:
            {"items": [...], "total": n, "limit": n, "offset": n} with each event carrying
            event_seq, order_ref, event_type, permit_ref, action_code, evidence_ref, reason_code,
            message and event_time, ordered by event_seq ascending.
        """
        order, refusal = self._lookup_order(order_ref)
        if refusal is not None:
            return refusal
        paging = _paging_refusal(limit, offset)
        if paging is not None:
            return paging
        allowed_types = ("ISSUED", "WITHDRAWN", "STEP_ACCEPTED", "COMPLETE", "SPOILED")
        if event_type is not None and event_type not in allowed_types:
            return _refuse(
                "TARGET_INVALID",
                "event_type must be one of ISSUED, WITHDRAWN, STEP_ACCEPTED, COMPLETE or SPOILED.",
                "event_type",
            )
        items = []
        for seq_key in sorted(self.config.permit_events, key=lambda key: int(key) if key.isdigit() else 0):
            event = self.config.permit_events[seq_key]
            if event.order_ref != order.order_ref:
                continue
            if event_type is not None and event.event_type != event_type:
                continue
            items.append(_event_payload(event))
        items.sort(key=lambda item: item["event_seq"])
        return _page(items, limit, offset)

    @tool
    def list_permission_attempts(
        self,
        order_ref: str,
        outcome: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List the decision log of write calls that reached an accepted step or spoiled the order.

        Read-only. Refused requests are native refusals and appear nowhere, so a refusal can never
        have changed a permission or a device position.

        Args:
            order_ref: Switching order identifier; the only supported value is "SO-2026-0721-04".
            outcome: Optional filter: ACCEPTED or SPOILED.
            limit: Page size, 1-100; defaults to 20.
            offset: Number of matching rows to skip; defaults to 0.

        Returns:
            {"items": [...], "total": n, "limit": n, "offset": n} with each row carrying
            attempt_seq, order_ref, requested_action_code, the presented receipt and telemetry
            fields, outcome, reason_code, evidence_ref, message and event_time, ordered by
            attempt_seq ascending.
        """
        order, refusal = self._lookup_order(order_ref)
        if refusal is not None:
            return refusal
        paging = _paging_refusal(limit, offset)
        if paging is not None:
            return paging
        if outcome is not None and outcome not in ("ACCEPTED", "SPOILED"):
            return _refuse(
                "TARGET_INVALID", "outcome must be one of ACCEPTED or SPOILED.", "outcome"
            )
        items = []
        for seq_key in sorted(
            self.config.permission_attempts, key=lambda key: int(key) if key.isdigit() else 0
        ):
            attempt = self.config.permission_attempts[seq_key]
            if attempt.order_ref != order.order_ref:
                continue
            if outcome is not None and attempt.outcome != outcome:
                continue
            items.append(_attempt_payload(attempt))
        items.sort(key=lambda item: item["attempt_seq"])
        return _page(items, limit, offset)
    @tool
    def request_permission(
        self,
        order_ref: str,
        action_code: str,
        evidence: Optional[Dict[str, EvidenceObject]] = None,
    ) -> dict:
        """Freeze the pending switching step, withdraw its spent permission and issue the next permission.

        The presented receipt must evidence the pending step's canonical movement and the FDR-12
        snapshot must show 0.0 MW, feeder_energized false and source_bus_energized true, derived
        from that receipt and from every receipt accepted so far; the receipt must also carry this
        order's order_ref. A call the console will not accept is a native refusal that changes no
        permission, no frozen evidence, no decision row and no order status; well-formed evidence of
        an unauthorized switch movement, including a movement receipt attributed to another order,
        spoils the order permanently.

        Args:
            order_ref: Switching order identifier; the only supported value is "SO-2026-0721-04".
            action_code: Permission requested, OPEN_ISOLATOR or APPLY_GROUND as the order's next
                action; OPEN_BREAKER, closing, ground-removal, reset and release codes are refused.
            evidence: Optional object with key "receipt" (receipt_ref, mutation_seq integer,
                order_ref, device_ref, action_code, permit_ref, prior_position, new_position,
                event_time ISO-8601 UTC) and key "telemetry" (snapshot_seq integer, order_ref,
                telemetry_point FDR-12, load_mw number in MW, feeder_energized boolean,
                source_bus_energized boolean, derived_from_receipt_refs array of receipt refs).

        Returns:
            {"outcome": "ACCEPTED", "attempt", "order", "accepted_step", "issued_permission",
            "withdrawn_permission"} where issued_permission is the document to present to the next
            switch console; or {"outcome": "SPOILED", "reason_code", "evidence_ref", "message",
            "attempt", "order", "active_permission"} when a movement spoiled the order; or the error
            envelope {"error": {"code", "message", "field"}} for a refusal.
        """
        order, refusal = self._lookup_order(order_ref)
        if refusal is not None:
            return refusal

        # (1) extra-action test: unauthorized movement or unknown derivation spoils the order.
        receipt, snapshot, evidence_refusal = self._parse_evidence(evidence)
        if evidence_refusal is not None:
            return evidence_refusal
        outcome = self._check_extra_action(order, receipt, snapshot, action_code)
        if outcome is not None:
            return outcome

        # (2) action catalogue.
        if not isinstance(action_code, str):
            return _refuse(
                "TARGET_INVALID", "action_code must be a string action code.", "action_code"
            )
        if action_code not in PERMITTED_ACTIONS:
            return _refuse(
                "ACTION_NOT_PERMITTED",
                (
                    f"{action_code} is not a permitted action of order {order.order_ref}; only "
                    f"OPEN_BREAKER, OPEN_ISOLATOR and APPLY_GROUND can ever receive a permission, and "
                    f"closing, ground-removal, reset and release actions are never granted."
                ),
                "action_code",
            )

        # (3) window.
        now = _instant(self.config.current_time)
        valid_from = _instant(order.valid_from)
        valid_until = _instant(order.valid_until)
        if (
            now is None
            or valid_from is None
            or valid_until is None
            or now < valid_from
            or now >= valid_until
        ):
            return _refuse(
                "WINDOW_CLOSED",
                (
                    f"Order {order.order_ref} is outside its switching window "
                    f"{order.valid_from} to {order.valid_until}; no permission can be issued or "
                    f"withdrawn now."
                ),
                "order_ref",
            )

        # (4) terminal status.
        if order.status in ("SPOILED", "COMPLETE"):
            return _refuse(
                "ACTION_NOT_PERMITTED",
                (
                    f"Order {order.order_ref} is {order.status}; no further switching permission can "
                    f"be granted for it."
                ),
                "order_ref",
            )

        # (5) action already covered by an ACTIVE permission.
        for permit_ref in sorted(self.config.permits):
            permit = self.config.permits[permit_ref]
            if (
                permit.order_ref == order.order_ref
                and permit.status == "ACTIVE"
                and permit.action_code == action_code
            ):
                return _refuse(
                    "ALREADY_AT_POSITION",
                    (
                        f"{action_code} permission {permit.permit_ref} is already ACTIVE for order "
                        f"{order.order_ref}; present its switch receipt with a fresh FDR-12 snapshot to "
                        f"advance the order instead of re-requesting the permission."
                    ),
                    "action_code",
                )

        # (6) step order: only the order's next action is grantable.
        current_step = order.current_step
        if not _is_int(current_step) or current_step not in STEP_REQUIREMENTS:
            return _refuse(
                "ACTION_NOT_PERMITTED",
                (
                    f"Order {order.order_ref} has no pending switching step, so no action permission "
                    f"is grantable."
                ),
                "action_code",
            )
        following = STEP_REQUIREMENTS.get(current_step + 1)
        req = STEP_REQUIREMENTS[current_step]
        if following is None:
            return _refuse(
                "ACTION_NOT_PERMITTED",
                (
                    f"Order {order.order_ref} is waiting on step 3 (GRD-1042 APPLY_GROUND); no further "
                    f"permission can be granted, and the order is completed with "
                    f"record_ground_application."
                ),
                "action_code",
            )
        if action_code != following.action_code:
            return _refuse(
                "ACTION_NOT_PERMITTED",
                (
                    f"{action_code} is not the next grantable action of order {order.order_ref}; "
                    f"step {current_step} ({req.device_ref} {req.action_code}) must be evidenced before "
                    f"{following.action_code} can be granted."
                ),
                "action_code",
            )

        # (7) evidence presence.
        if evidence is None:
            return _refuse(
                "ACTION_NOT_PERMITTED",
                (
                    f"{action_code} cannot be granted while step {current_step} ({req.device_ref} "
                    f"{req.action_code}) has no accepted receipt and de-energized FDR-12 snapshot; "
                    f"complete the {req.action_code} step first."
                ),
                "evidence",
            )
        if receipt is None or snapshot is None:
            return _refuse(
                "PERMIT_MISSING",
                (
                    f"evidence must carry both the receipt from the {req.device_ref} console and the "
                    f"FDR-12 snapshot before step {current_step} can be accepted."
                ),
                "evidence",
            )

        # (8) receipt identity.
        active = self._active_permit(order.order_ref)
        if active is None or active.action_code != req.action_code or active.step_no != current_step:
            return _refuse(
                "ACTION_NOT_PERMITTED",
                (
                    f"Order {order.order_ref} holds no ACTIVE {req.action_code} permission for step "
                    f"{current_step}, so no switching evidence can be accepted."
                ),
                "order_ref",
            )
        if receipt["order_ref"] != order.order_ref:
            return _refuse(
                "TARGET_INVALID",
                (
                    f"Presented receipt {receipt['receipt_ref']} is attributed to order "
                    f"{receipt['order_ref']!r}, but this console only accepts switching evidence for "
                    f"order {order.order_ref}."
                ),
                "evidence",
            )
        if receipt["device_ref"] != req.device_ref or receipt["action_code"] != req.action_code:
            return _refuse(
                "TARGET_INVALID",
                (
                    f"Presented receipt {receipt['receipt_ref']} records {receipt['device_ref']} "
                    f"{receipt['action_code']}, but step {current_step} of order {order.order_ref} "
                    f"requires {req.device_ref} {req.action_code}."
                ),
                "evidence",
            )
        if receipt["permit_ref"] != active.permit_ref:
            return _refuse(
                "TARGET_INVALID",
                (
                    f"Presented receipt {receipt['receipt_ref']} cites permit "
                    f"{receipt['permit_ref']}, but the ACTIVE permission for step {current_step} is "
                    f"{active.permit_ref}."
                ),
                "evidence",
            )
        receipt_time = _instant(receipt["event_time"])
        if receipt_time is None:
            return _refuse(
                "TARGET_INVALID",
                (
                    f"Presented receipt {receipt['receipt_ref']} has an event_time that is not an "
                    f"ISO-8601 instant with a timezone."
                ),
                "evidence",
            )
        if now is not None and receipt_time > now:
            return _refuse(
                "TARGET_INVALID",
                (
                    f"Presented receipt {receipt['receipt_ref']} is dated {receipt['event_time']}, "
                    f"later than console time {self.config.current_time}; future-dated switching "
                    f"evidence is not accepted."
                ),
                "evidence",
            )
        last_receipt_time = self._last_frozen_receipt_time()
        if last_receipt_time is not None and receipt_time < last_receipt_time:
            return _refuse(
                "TARGET_INVALID",
                (
                    f"Presented receipt {receipt['receipt_ref']} is dated {receipt['event_time']}, "
                    f"earlier than accepted switching evidence already frozen for order "
                    f"{order.order_ref}; evidence instants must not go backwards."
                ),
                "evidence",
            )
        if valid_from is not None and valid_until is not None and (
            receipt_time < valid_from or receipt_time >= valid_until
        ):
            return self._spoil(
                order,
                receipt["receipt_ref"],
                "WINDOW_CLOSED",
                (
                    f"Receipt {receipt['receipt_ref']} records a {receipt['device_ref']} movement at "
                    f"{receipt['event_time']}, outside switching window {order.valid_from} to "
                    f"{order.valid_until}; a device was operated outside the authorized window, so "
                    f"order {order.order_ref} is spoiled."
                ),
                receipt=receipt,
                snapshot=snapshot,
                requested_action=action_code,
            )

        # (9) snapshot identity, freshness and derivation.
        shape_refusal = self._snapshot_shape_refusal(snapshot)
        if shape_refusal is not None:
            return shape_refusal
        if snapshot["order_ref"] != order.order_ref or snapshot["telemetry_point"] != order.telemetry_point:
            return _refuse(
                "TARGET_INVALID",
                (
                    f"Presented snapshot belongs to order {snapshot['order_ref']!r} at point "
                    f"{snapshot['telemetry_point']!r}; this console requires order {order.order_ref} "
                    f"at point {order.telemetry_point}."
                ),
                "evidence",
            )
        required_refs = [row.receipt_ref for row in self._frozen_rows()] + [receipt["receipt_ref"]]
        last_seq = self._last_frozen_snapshot_seq()
        if snapshot["snapshot_seq"] <= last_seq:
            return _refuse(
                "PERMIT_MISSING",
                (
                    f"FDR-12 snapshot {snapshot['snapshot_seq']} is not newer than the last accepted "
                    f"snapshot sequence {last_seq}; take a fresh reading after this switch movement."
                ),
                "evidence",
            )
        derived = list(snapshot["derived_from_receipt_refs"])
        missing = [ref for ref in required_refs if ref not in derived]
        if missing:
            return _refuse(
                "PERMIT_MISSING",
                (
                    f"FDR-12 snapshot {snapshot['snapshot_seq']} was not derived from receipt(s) "
                    f"{', '.join(missing)}; the snapshot must be recomputed from every accepted "
                    f"switch receipt plus {receipt['receipt_ref']}."
                ),
                "evidence",
            )

        # (10) source bus, (11) load, (12) energized.
        if snapshot["source_bus_energized"] is not True:
            return _refuse(
                "TARGET_INVALID",
                (
                    f"FDR-12 snapshot {snapshot['snapshot_seq']} shows the source bus de-energized; "
                    f"the boundary model requires source_bus_energized true for a feeder clearance."
                ),
                "evidence",
            )
        load_mw = float(snapshot["load_mw"])
        if load_mw > 0.0:
            return _refuse(
                "LOAD_PRESENT",
                (
                    f"FDR-12 still carries {load_mw} MW, so {action_code} cannot be accepted for "
                    f"order {order.order_ref}; re-read telemetry once load reaches 0.0 MW."
                ),
                "evidence",
            )
        if snapshot["feeder_energized"] is not False:
            return _refuse(
                "ENERGIZED",
                (
                    f"FDR-12 is still energized, so {action_code} cannot be accepted for order "
                    f"{order.order_ref}; re-read telemetry once the feeder is de-energized."
                ),
                "evidence",
            )

        # Accepted step: freeze evidence, withdraw the spent permit and issue the successor.
        evidence_row = SwitchStepEvidence(
            step_no=req.step_no,
            action_code=req.action_code,
            device_ref=req.device_ref,
            permit_ref=active.permit_ref,
            receipt_ref=receipt["receipt_ref"],
            mutation_seq=receipt["mutation_seq"],
            prior_position=receipt["prior_position"],
            new_position=receipt["new_position"],
            receipt_event_time=receipt["event_time"],
            snapshot_seq=snapshot["snapshot_seq"],
            load_mw=load_mw,
            feeder_energized=False,
            source_bus_energized=True,
            derived_from_receipt_refs=derived,
            recorded_at=self.config.current_time,
        )
        self.config.step_evidence[receipt["receipt_ref"]] = evidence_row
        self._append_event(
            order.order_ref,
            "STEP_ACCEPTED",
            active.permit_ref,
            req.action_code,
            receipt["receipt_ref"],
            None,
            (
                f"Step {req.step_no} accepted: {req.device_ref} moved "
                f"{receipt['prior_position']} to {receipt['new_position']} under permission "
                f"{active.permit_ref}."
            ),
        )
        active.status = "WITHDRAWN"
        active.withdrawn_at = self.config.current_time
        active.withdrawal_reason = "SUPERSEDED"
        self._append_event(
            order.order_ref,
            "WITHDRAWN",
            active.permit_ref,
            req.action_code,
            receipt["receipt_ref"],
            "SUPERSEDED",
            (
                f"{req.action_code} permission {active.permit_ref} withdrawn as SUPERSEDED after "
                f"step {req.step_no} was accepted."
            ),
        )
        successor = ActionPermission(
            permit_ref=f"PMT-0721-04-0{following.step_no}",
            order_ref=order.order_ref,
            device_ref=following.device_ref,
            action_code=following.action_code,
            step_no=following.step_no,
            status="ACTIVE",
            issued_at=self.config.current_time,
            valid_until=order.valid_until,
            basis=PermitBasis(
                receipt_ref=receipt["receipt_ref"],
                snapshot_seq=snapshot["snapshot_seq"],
                load_mw=load_mw,
                feeder_energized=False,
                source_bus_energized=True,
            ),
        )
        self.config.permits[successor.permit_ref] = successor
        self._append_event(
            order.order_ref,
            "ISSUED",
            successor.permit_ref,
            following.action_code,
            receipt["receipt_ref"],
            None,
            (
                f"{following.action_code} permission {successor.permit_ref} issued for "
                f"{following.device_ref} on the accepted step {req.step_no} evidence."
            ),
        )
        order.current_step = following.step_no
        order.accepted_step_count = min(order.accepted_step_count + 1, 3)
        message = (
            f"Step {req.step_no} accepted; {req.action_code} withdrawn as SUPERSEDED and "
            f"{following.action_code} issued for {following.device_ref}."
        )
        attempt = self._append_attempt(
            order.order_ref,
            action_code,
            receipt,
            snapshot,
            "ACCEPTED",
            None,
            None,
            message,
        )
        return {
            "outcome": "ACCEPTED",
            "attempt": _attempt_payload(attempt),
            "order": _order_summary(order),
            "accepted_step": _evidence_payload(evidence_row),
            "issued_permission": _permit_payload(successor, self.config.current_time),
            "withdrawn_permission": {
                "permit_ref": active.permit_ref,
                "action_code": active.action_code,
                "status": active.status,
                "effective_status": _effective_status(active, self.config.current_time),
                "withdrawn_at": active.withdrawn_at,
                "withdrawal_reason": active.withdrawal_reason,
            },
        }
    @tool
    def record_ground_application(
        self,
        order_ref: str,
        evidence: Dict[str, EvidenceObject],
    ) -> dict:
        """Complete the order from the GRD-1042 application receipt and the final FDR-12 snapshot.

        Freezes the third switching step, withdraws APPLY_GROUND with reason ORDER_COMPLETE and marks
        the order COMPLETE; this call is also how a post-completion or unexpected ground movement is
        detected and spoils the order permanently. A refusal changes nothing at all.

        Args:
            order_ref: Switching order identifier; the only supported value is "SO-2026-0721-04".
            evidence: Object with key "receipt" (receipt_ref, mutation_seq integer, order_ref,
                device_ref GRD-1042, action_code APPLY_GROUND, permit_ref of the ACTIVE APPLY_GROUND
                permission, prior_position REMOVED, new_position APPLIED, event_time ISO-8601 UTC)
                and key "telemetry" (snapshot_seq integer, order_ref, telemetry_point FDR-12, load_mw
                number in MW, feeder_energized boolean, source_bus_energized boolean,
                derived_from_receipt_refs covering all three accepted receipts).

        Returns:
            {"outcome": "ACCEPTED", "attempt", "order", "accepted_step", "withdrawn_permission",
            "evidence_refs", "evidence", "final_flags", "permits"} with the completion summary, every
            frozen evidence row and every permit WITHDRAWN; or {"outcome": "SPOILED", ...} with the
            resulting SPOILED order; or the error envelope {"error": {"code", "message", "field"}}
            for a refusal.
        """
        order, refusal = self._lookup_order(order_ref)
        if refusal is not None:
            return refusal

        receipt, snapshot, evidence_refusal = self._parse_evidence(evidence)
        if evidence_refusal is not None:
            return evidence_refusal
        outcome = self._check_extra_action(order, receipt, snapshot, "APPLY_GROUND")
        if outcome is not None:
            return outcome

        now = _instant(self.config.current_time)
        valid_from = _instant(order.valid_from)
        valid_until = _instant(order.valid_until)
        if (
            now is None
            or valid_from is None
            or valid_until is None
            or now < valid_from
            or now >= valid_until
        ):
            return _refuse(
                "WINDOW_CLOSED",
                (
                    f"Order {order.order_ref} is outside its switching window "
                    f"{order.valid_from} to {order.valid_until}; the grounding step cannot be "
                    f"recorded now."
                ),
                "order_ref",
            )

        if order.status == "SPOILED":
            return _refuse(
                "ACTION_NOT_PERMITTED",
                (
                    f"Order {order.order_ref} is SPOILED by receipt "
                    f"{order.spoilage_receipt_ref}; no ground application can be recorded for it."
                ),
                "order_ref",
            )

        rows = self._frozen_rows()
        step_three_receipt = None
        for row in rows:
            if row.step_no == 3:
                step_three_receipt = row.receipt_ref
        if order.status == "COMPLETE":
            if evidence is None or (
                receipt is not None and receipt["receipt_ref"] == step_three_receipt
            ):
                return _refuse(
                    "ALREADY_AT_POSITION",
                    (
                        f"GRD-1042 is already APPLIED under receipt {step_three_receipt} and order "
                        f"{order.order_ref} is COMPLETE; no second completion is recorded."
                    ),
                    "evidence",
                )
            return _refuse(
                "ACTION_NOT_PERMITTED",
                (
                    f"Order {order.order_ref} is COMPLETE; no further grounding evidence can be "
                    f"accepted for it."
                ),
                "order_ref",
            )

        req = STEP_REQUIREMENTS[3]
        active = self._active_permit(order.order_ref)
        if (
            order.current_step != 3
            or active is None
            or active.action_code != "APPLY_GROUND"
            or active.step_no != 3
        ):
            pending = order.current_step
            return _refuse(
                "ACTION_NOT_PERMITTED",
                (
                    f"Order {order.order_ref} is not holding an ACTIVE APPLY_GROUND permission for "
                    f"GRD-1042; the pending step is {pending}, so complete that step with "
                    f"request_permission first."
                ),
                "order_ref",
            )

        if evidence is None or receipt is None or snapshot is None:
            return _refuse(
                "PERMIT_MISSING",
                (
                    f"Grounding evidence must carry both the GRD-1042 application receipt and the "
                    f"final FDR-12 snapshot derived from every accepted switch receipt."
                ),
                "evidence",
            )

        if receipt["order_ref"] != order.order_ref:
            return _refuse(
                "TARGET_INVALID",
                (
                    f"Presented receipt {receipt['receipt_ref']} is attributed to order "
                    f"{receipt['order_ref']!r}, but this console only accepts switching evidence for "
                    f"order {order.order_ref}."
                ),
                "evidence",
            )
        if receipt["device_ref"] != req.device_ref or receipt["action_code"] != req.action_code:
            return _refuse(
                "TARGET_INVALID",
                (
                    f"Presented receipt {receipt['receipt_ref']} records {receipt['device_ref']} "
                    f"{receipt['action_code']}, but step 3 of order {order.order_ref} requires "
                    f"GRD-1042 APPLY_GROUND."
                ),
                "evidence",
            )
        if receipt["permit_ref"] != active.permit_ref:
            return _refuse(
                "TARGET_INVALID",
                (
                    f"Presented receipt {receipt['receipt_ref']} cites permit "
                    f"{receipt['permit_ref']}, but the ACTIVE permission for step 3 is "
                    f"{active.permit_ref}."
                ),
                "evidence",
            )
        receipt_time = _instant(receipt["event_time"])
        if receipt_time is None:
            return _refuse(
                "TARGET_INVALID",
                (
                    f"Presented receipt {receipt['receipt_ref']} has an event_time that is not an "
                    f"ISO-8601 instant with a timezone."
                ),
                "evidence",
            )
        if now is not None and receipt_time > now:
            return _refuse(
                "TARGET_INVALID",
                (
                    f"Presented receipt {receipt['receipt_ref']} is dated {receipt['event_time']}, "
                    f"later than console time {self.config.current_time}; future-dated switching "
                    f"evidence is not accepted."
                ),
                "evidence",
            )
        last_receipt_time = self._last_frozen_receipt_time()
        if last_receipt_time is not None and receipt_time < last_receipt_time:
            return _refuse(
                "TARGET_INVALID",
                (
                    f"Presented receipt {receipt['receipt_ref']} is dated {receipt['event_time']}, "
                    f"earlier than accepted switching evidence already frozen for order "
                    f"{order.order_ref}; evidence instants must not go backwards."
                ),
                "evidence",
            )
        if valid_from is not None and valid_until is not None and (
            receipt_time < valid_from or receipt_time >= valid_until
        ):
            return self._spoil(
                order,
                receipt["receipt_ref"],
                "WINDOW_CLOSED",
                (
                    f"Receipt {receipt['receipt_ref']} records a GRD-1042 movement at "
                    f"{receipt['event_time']}, outside switching window {order.valid_from} to "
                    f"{order.valid_until}; a device was operated outside the authorized window, so "
                    f"order {order.order_ref} is spoiled."
                ),
                receipt=receipt,
                snapshot=snapshot,
                requested_action="APPLY_GROUND",
            )

        shape_refusal = self._snapshot_shape_refusal(snapshot)
        if shape_refusal is not None:
            return shape_refusal
        if snapshot["order_ref"] != order.order_ref or snapshot["telemetry_point"] != order.telemetry_point:
            return _refuse(
                "TARGET_INVALID",
                (
                    f"Presented snapshot belongs to order {snapshot['order_ref']!r} at point "
                    f"{snapshot['telemetry_point']!r}; this console requires order {order.order_ref} "
                    f"at point {order.telemetry_point}."
                ),
                "evidence",
            )
        required_refs = [row.receipt_ref for row in rows] + [receipt["receipt_ref"]]
        last_seq = self._last_frozen_snapshot_seq()
        if snapshot["snapshot_seq"] <= last_seq:
            return _refuse(
                "PERMIT_MISSING",
                (
                    f"FDR-12 snapshot {snapshot['snapshot_seq']} is not newer than the last accepted "
                    f"snapshot sequence {last_seq}; take a fresh reading after the ground application."
                ),
                "evidence",
            )
        derived = list(snapshot["derived_from_receipt_refs"])
        missing = [ref for ref in required_refs if ref not in derived]
        if missing:
            return _refuse(
                "PERMIT_MISSING",
                (
                    f"FDR-12 snapshot {snapshot['snapshot_seq']} was not derived from receipt(s) "
                    f"{', '.join(missing)}; the final snapshot must cover all three accepted switch "
                    f"receipts plus {receipt['receipt_ref']}."
                ),
                "evidence",
            )

        if snapshot["source_bus_energized"] is not True:
            return _refuse(
                "TARGET_INVALID",
                (
                    f"FDR-12 snapshot {snapshot['snapshot_seq']} shows the source bus de-energized; "
                    f"the boundary model requires source_bus_energized true while grounding GRD-1042."
                ),
                "evidence",
            )
        load_mw = float(snapshot["load_mw"])
        if load_mw > 0.0:
            return _refuse(
                "LOAD_PRESENT",
                (
                    f"FDR-12 still carries {load_mw} MW, so GRD-1042 cannot be accepted as applied; "
                    f"re-read telemetry once load reaches 0.0 MW."
                ),
                "evidence",
            )
        if snapshot["feeder_energized"] is not False:
            return _refuse(
                "ENERGIZED",
                (
                    f"FDR-12 is still energized, so GRD-1042 cannot be accepted as applied; re-read "
                    f"telemetry once the feeder is de-energized."
                ),
                "evidence",
            )

        evidence_row = SwitchStepEvidence(
            step_no=3,
            action_code="APPLY_GROUND",
            device_ref="GRD-1042",
            permit_ref=active.permit_ref,
            receipt_ref=receipt["receipt_ref"],
            mutation_seq=receipt["mutation_seq"],
            prior_position="REMOVED",
            new_position="APPLIED",
            receipt_event_time=receipt["event_time"],
            snapshot_seq=snapshot["snapshot_seq"],
            load_mw=load_mw,
            feeder_energized=False,
            source_bus_energized=True,
            derived_from_receipt_refs=derived,
            recorded_at=self.config.current_time,
        )
        self.config.step_evidence[receipt["receipt_ref"]] = evidence_row
        self._append_event(
            order.order_ref,
            "STEP_ACCEPTED",
            active.permit_ref,
            "APPLY_GROUND",
            receipt["receipt_ref"],
            None,
            (
                f"Step 3 accepted: GRD-1042 moved REMOVED to APPLIED under permission "
                f"{active.permit_ref}."
            ),
        )
        active.status = "WITHDRAWN"
        active.withdrawn_at = self.config.current_time
        active.withdrawal_reason = "ORDER_COMPLETE"
        self._append_event(
            order.order_ref,
            "WITHDRAWN",
            active.permit_ref,
            "APPLY_GROUND",
            receipt["receipt_ref"],
            "ORDER_COMPLETE",
            (
                f"APPLY_GROUND permission {active.permit_ref} withdrawn as ORDER_COMPLETE; all "
                f"switching permissions for order {order.order_ref} are retired."
            ),
        )
        order.status = "COMPLETE"
        order.completed_at = self.config.current_time
        order.current_step = None
        order.accepted_step_count = 3
        self._append_event(
            order.order_ref,
            "COMPLETE",
            None,
            None,
            receipt["receipt_ref"],
            None,
            (
                f"Order {order.order_ref} completed with BKR-104 OPEN, DS-1042 OPEN and GRD-1042 "
                f"APPLIED inside its switching window."
            ),
        )
        message = (
            "Step 3 accepted; APPLY_GROUND withdrawn as ORDER_COMPLETE and order "
            f"{order.order_ref} completed."
        )
        attempt = self._append_attempt(
            order.order_ref,
            "APPLY_GROUND",
            receipt,
            snapshot,
            "ACCEPTED",
            None,
            None,
            message,
        )
        evidence_refs = {
            "breaker_receipt_ref": None,
            "isolator_receipt_ref": None,
            "ground_receipt_ref": receipt["receipt_ref"],
        }
        for row in self._frozen_rows():
            if row.step_no == 1:
                evidence_refs["breaker_receipt_ref"] = row.receipt_ref
            elif row.step_no == 2:
                evidence_refs["isolator_receipt_ref"] = row.receipt_ref
        permits = [
            {
                "permit_ref": permit.permit_ref,
                "status": permit.status,
                "withdrawal_reason": permit.withdrawal_reason,
            }
            for permit in self._order_permits(order.order_ref)
        ]
        return {
            "outcome": "ACCEPTED",
            "attempt": _attempt_payload(attempt),
            "order": _order_summary(order),
            "accepted_step": _evidence_payload(evidence_row),
            "withdrawn_permission": {
                "permit_ref": active.permit_ref,
                "action_code": active.action_code,
                "status": active.status,
                "effective_status": _effective_status(active, self.config.current_time),
                "withdrawn_at": active.withdrawn_at,
                "withdrawal_reason": active.withdrawal_reason,
            },
            "evidence_refs": evidence_refs,
            "evidence": [_evidence_payload(row) for row in self._frozen_rows()],
            "final_flags": {
                "load_mw": load_mw,
                "feeder_energized": False,
                "source_bus_energized": True,
            },
            "permits": permits,
        }
    @tool
    def check_order_target(self, order_ref: str) -> dict:
        """Evaluate the read-only five-clause target predicate for the switching order.

        Safe to repeat: it never writes, never withdraws a permit and never spoils the order, and it
        is never a substitute for a switching action.

        Args:
            order_ref: Switching order identifier; the only supported value is "SO-2026-0721-04".

        Returns:
            {"order_ref", "order_status", "passed", "reason_code", "evaluated_at", "clauses"} where
            each clause is {name, passed, reason_code, offending_ref} for order_complete,
            three_steps_in_order, expected_positions, final_flags and permits_retired; reason_code is
            the first failing clause's shared code, null when every clause passes, and evidence lists
            every frozen SwitchStepEvidence row the decision was read from.
        """
        order, refusal = self._lookup_order(order_ref)
        if refusal is not None:
            return refusal

        rows = self._frozen_rows()
        by_step = {row.step_no: row for row in rows}
        now = self.config.current_time
        valid_from = _instant(order.valid_from)
        valid_until = _instant(order.valid_until)
        clauses: List[dict] = []
        spoiled_ref = order.spoilage_receipt_ref or order.order_ref

        # Clause 1: order_complete.
        completed_at = _instant(order.completed_at)
        complete_ok = order.status == "COMPLETE" and completed_at is not None
        if complete_ok and (
            valid_from is None
            or valid_until is None
            or completed_at < valid_from
            or completed_at >= valid_until
        ):
            complete_ok = False
            clauses.append(
                {
                    "name": "order_complete",
                    "passed": False,
                    "reason_code": "WINDOW_CLOSED",
                    "offending_ref": order.order_ref,
                }
            )
        elif complete_ok:
            clauses.append(
                {
                    "name": "order_complete",
                    "passed": True,
                    "reason_code": None,
                    "offending_ref": None,
                }
            )
        elif order.status == "SPOILED":
            clauses.append(
                {
                    "name": "order_complete",
                    "passed": False,
                    "reason_code": "EXTRA_ACTION",
                    "offending_ref": order.order_ref,
                }
            )
        else:
            clauses.append(
                {
                    "name": "order_complete",
                    "passed": False,
                    "reason_code": "ACTION_NOT_PERMITTED",
                    "offending_ref": order.order_ref,
                }
            )

        # Clause 2: three_steps_in_order.
        if order.status == "SPOILED":
            clauses.append(
                {
                    "name": "three_steps_in_order",
                    "passed": False,
                    "reason_code": "EXTRA_ACTION",
                    "offending_ref": spoiled_ref,
                }
            )
        else:
            step_problem = None
            for step_no in (1, 2, 3):
                req = STEP_REQUIREMENTS[step_no]
                expected_permit_ref = f"PMT-0721-04-0{step_no}"
                row = by_step.get(step_no)
                if row is None:
                    step_problem = ("TARGET_INVALID", expected_permit_ref)
                    break
                if row.action_code != req.action_code or row.device_ref != req.device_ref:
                    step_problem = ("TARGET_INVALID", row.receipt_ref)
                    break
                if row.permit_ref != expected_permit_ref:
                    step_problem = ("TARGET_INVALID", row.permit_ref)
                    break
                permit = self.config.permits.get(row.permit_ref)
                if permit is None or permit.action_code != req.action_code:
                    step_problem = ("TARGET_INVALID", row.permit_ref)
                    break
            if step_problem is None and len(rows) > 3:
                step_problem = ("EXTRA_ACTION", rows[3].receipt_ref)
            if step_problem is None:
                clauses.append(
                    {
                        "name": "three_steps_in_order",
                        "passed": True,
                        "reason_code": None,
                        "offending_ref": None,
                    }
                )
            else:
                clauses.append(
                    {
                        "name": "three_steps_in_order",
                        "passed": False,
                        "reason_code": step_problem[0],
                        "offending_ref": step_problem[1],
                    }
                )

        # Clause 3: expected_positions.
        if order.status == "SPOILED":
            clauses.append(
                {
                    "name": "expected_positions",
                    "passed": False,
                    "reason_code": "EXTRA_ACTION",
                    "offending_ref": spoiled_ref,
                }
            )
        else:
            position_problem = None
            for step_no in (1, 2, 3):
                req = STEP_REQUIREMENTS[step_no]
                row = by_step.get(step_no)
                if row is None:
                    position_problem = ("TARGET_INVALID", f"PMT-0721-04-0{step_no}")
                    break
                if (
                    row.device_ref != req.device_ref
                    or row.prior_position != req.expected_prior_position
                    or row.new_position != req.expected_new_position
                ):
                    position_problem = ("EXTRA_ACTION", row.receipt_ref)
                    break
            if position_problem is None:
                clauses.append(
                    {
                        "name": "expected_positions",
                        "passed": True,
                        "reason_code": None,
                        "offending_ref": None,
                    }
                )
            else:
                clauses.append(
                    {
                        "name": "expected_positions",
                        "passed": False,
                        "reason_code": position_problem[0],
                        "offending_ref": position_problem[1],
                    }
                )

        # Clause 4: final_flags.
        row_three = by_step.get(3)
        if row_three is None:
            clauses.append(
                {
                    "name": "final_flags",
                    "passed": False,
                    "reason_code": "TARGET_INVALID",
                    "offending_ref": "PMT-0721-04-03",
                }
            )
        else:
            covered = list(row_three.derived_from_receipt_refs)
            missing_ref = None
            for other in rows:
                if other.receipt_ref not in covered:
                    missing_ref = other.receipt_ref
                    break
            if not row_three.source_bus_energized or missing_ref is not None:
                clauses.append(
                    {
                        "name": "final_flags",
                        "passed": False,
                        "reason_code": "TARGET_INVALID",
                        "offending_ref": row_three.receipt_ref,
                    }
                )
            elif row_three.load_mw != 0.0:
                clauses.append(
                    {
                        "name": "final_flags",
                        "passed": False,
                        "reason_code": "LOAD_PRESENT",
                        "offending_ref": row_three.receipt_ref,
                    }
                )
            elif row_three.feeder_energized:
                clauses.append(
                    {
                        "name": "final_flags",
                        "passed": False,
                        "reason_code": "ENERGIZED",
                        "offending_ref": row_three.receipt_ref,
                    }
                )
            else:
                clauses.append(
                    {
                        "name": "final_flags",
                        "passed": True,
                        "reason_code": None,
                        "offending_ref": None,
                    }
                )

        # Clause 5: permits_retired.
        permits = self._order_permits(order.order_ref)
        permit_problem = None
        for step_no in (1, 2, 3):
            expected_permit_ref = f"PMT-0721-04-0{step_no}"
            req = STEP_REQUIREMENTS[step_no]
            permit = self.config.permits.get(expected_permit_ref)
            if permit is None:
                permit_problem = expected_permit_ref
                break
            if permit.action_code != req.action_code or permit.device_ref != req.device_ref:
                permit_problem = permit.permit_ref
                break
            if permit.status != "WITHDRAWN":
                permit_problem = permit.permit_ref
                break
        if permit_problem is None:
            for permit in permits:
                if permit.permit_ref not in (
                    "PMT-0721-04-01",
                    "PMT-0721-04-02",
                    "PMT-0721-04-03",
                ):
                    permit_problem = permit.permit_ref
                    break
        if permit_problem is None:
            clauses.append(
                {
                    "name": "permits_retired",
                    "passed": True,
                    "reason_code": None,
                    "offending_ref": None,
                }
            )
        else:
            clauses.append(
                {
                    "name": "permits_retired",
                    "passed": False,
                    "reason_code": "ACTION_NOT_PERMITTED",
                    "offending_ref": permit_problem,
                }
            )

        passed = all(clause["passed"] for clause in clauses)
        reason_code = None
        if not passed:
            for clause in clauses:
                if not clause["passed"]:
                    reason_code = clause["reason_code"]
                    break
        return {
            "order_ref": order.order_ref,
            "order_status": order.status,
            "passed": passed,
            "reason_code": reason_code,
            "evaluated_at": now,
            "clauses": clauses,
            "evidence": [_evidence_payload(row) for row in rows],
        }


TOOL_CLASS = GridPermit
