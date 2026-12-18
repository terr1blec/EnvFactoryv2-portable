"""GridBreaker - breaker console member of the SubstationSwitch ecosystem.

Copper Basin Electric Cooperative, Ocotillo Substation, Bay 4, feeder F-12.
The console owns the single simulated AC circuit breaker BKR-104, admits one
permit-checked OPEN transition under switching order SO-2026-0721-04, appends
an immutable mutation receipt and an append-only control-attempt log, and
publishes the breaker-local target predicate.
"""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


ORDER_REF = "SO-2026-0721-04"
BREAKER_REF = "BKR-104"
TELEMETRY_POINT = "FDR-12"
OPENING_INSTANT = "2026-07-21T15:10:00+00:00"
WINDOW_FROM = "2026-07-21T15:00:00Z"
WINDOW_UNTIL = "2026-07-21T18:00:00Z"
LOCAL_TZ_NAME = "America/Phoenix"
LOCAL_OFFSET = timezone(timedelta(hours=-7))

ACTION_CODES = (
    "OPEN_BREAKER",
    "OPEN_ISOLATOR",
    "APPLY_GROUND",
    "CLOSE_BREAKER",
    "REMOVE_GROUND",
    "RESET",
    "RELEASE",
)
ACCEPTABLE_ACTION = "OPEN_BREAKER"
OUTCOME_CODES = (
    "ACCEPTED",
    "PERMIT_MISSING",
    "ACTION_NOT_PERMITTED",
    "WINDOW_CLOSED",
    "ALREADY_AT_POSITION",
)
PERMISSION_KEYS = ("permit_ref", "order_ref", "device_ref", "action_code", "status")
PERMISSION_STATUSES = ("ACTIVE", "WITHDRAWN")
RECEIPT_PREFIX = "BKR-RCPT-"
CAUSAL_SIDE_EFFECT = (
    "BKR-104 opened: feeder F-12 load interrupted; "
    "%s telemetry reconciliation pending." % TELEMETRY_POINT
)
ACCEPTED_MESSAGE = (
    "BKR-104 opened under an active OPEN_BREAKER permission; feeder F-12 load "
    "interrupted, %s telemetry reconciliation pending." % TELEMETRY_POINT
)


# ---------------------------------------------------------------------------
# time helpers
# ---------------------------------------------------------------------------


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _parse_instant(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("instant must be an ISO-8601 string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("%r is not a valid ISO-8601 instant" % (value,)) from exc
    if parsed.tzinfo is None:
        raise ValueError("%r must carry an explicit UTC offset" % (value,))
    return parsed.astimezone(timezone.utc)


def _to_utc_z(value: str) -> str:
    parsed = _parse_instant(value)
    if parsed.microsecond:
        return parsed.isoformat().replace("+00:00", "Z")
    return parsed.strftime("%Y-%m-%dT%H:%M:%SZ")


def _to_local(value: str) -> str:
    return _parse_instant(value).astimezone(LOCAL_OFFSET).isoformat()


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


class SwitchingOrder(BaseModel):
    """Read-only mirror of the switching order fields this console enforces."""

    order_ref: str = Field(description="Switching order identifier, always SO-2026-0721-04.")
    substation: str = Field(description="Installation name, Ocotillo.")
    bay: str = Field(description="Switching bay, Bay 4.")
    feeder: str = Field(description="Feeder being cleared, F-12.")
    valid_from: str = Field(description="Inclusive window start, 2026-07-21T15:00:00Z (08:00 MST).")
    valid_until: str = Field(description="Exclusive window end, 2026-07-21T18:00:00Z (11:00 MST).")
    timezone: str = Field(description="Local time zone, America/Phoenix (UTC-7, no daylight saving).")


class Breaker(BaseModel):
    """The single AC circuit breaker BKR-104 that this console owns."""

    device_ref: str = Field(description="Stable device tag, always BKR-104.")
    device_type: Literal["AC_CIRCUIT_BREAKER"] = Field(
        description="Equipment class, AC_CIRCUIT_BREAKER (IEEE C37.2 function 52)."
    )
    substation: str = Field(description="Installation name, Ocotillo.")
    bay: str = Field(description="Switching bay, Bay 4.")
    feeder: str = Field(description="Feeder, F-12.")
    order_ref: str = Field(description="Switching order the breaker is operated under.")
    position: Literal["CLOSED", "OPEN"] = Field(
        description="Breaker position, CLOSED at the opening instant, OPEN after the accepted open."
    )
    position_changed_at: Optional[str] = Field(
        default=None, description="Console-clock instant of the accepted position change, or null."
    )
    last_mutation_ref: Optional[str] = Field(
        default=None, description="receipt_ref of the last accepted mutation, or null."
    )
    terminal_claim: bool = Field(
        default=False,
        description="False until the first accepted mutation; true afterwards for this order.",
    )


class BreakerMutation(BaseModel):
    """Append-only accepted-switch record; the breaker evidence handed downstream."""

    receipt_ref: str = Field(description="Stable receipt identifier, BKR-RCPT-0001 for the first open.")
    mutation_seq: int = Field(ge=1, description="Monotonic per device, starting at 1.")
    order_ref: str = Field(description="SO-2026-0721-04.")
    device_ref: str = Field(description="BKR-104.")
    action_code: Literal["OPEN_BREAKER"] = Field(description="Always OPEN_BREAKER.")
    permit_ref: str = Field(description="Opaque reference of the dispatch permission presented.")
    prior_position: Literal["CLOSED"] = Field(description="Position before the accepted transition.")
    new_position: Literal["OPEN"] = Field(description="Position after the accepted transition.")
    event_time: str = Field(description="Console-clock acceptance instant, UTC ISO-8601.")
    causal_side_effect: str = Field(
        description="Plain-English consequence: feeder F-12 load interrupted, FDR-12 reconciliation pending."
    )


class ControlAttempt(BaseModel):
    """Append-only log row for every processed control request, accepted or refused."""

    attempt_seq: int = Field(ge=1, description="Monotonic over all processed control requests.")
    order_ref: str = Field(description="SO-2026-0721-04, the order the request was made under.")
    device_ref: str = Field(description="Device tag as submitted, BKR-104.")
    requested_action: Literal[
        "OPEN_BREAKER",
        "OPEN_ISOLATOR",
        "APPLY_GROUND",
        "CLOSE_BREAKER",
        "REMOVE_GROUND",
        "RESET",
        "RELEASE",
    ] = Field(description="Action code as submitted.")
    presented_permit_ref: Optional[str] = Field(
        description="permit_ref carried in the presented permission, or null when none was presented."
    )
    presented_permit_status: Optional[Literal["ACTIVE", "WITHDRAWN"]] = Field(
        description="Status as presented, or null when no permission was presented."
    )
    outcome: Literal[
        "ACCEPTED",
        "PERMIT_MISSING",
        "ACTION_NOT_PERMITTED",
        "WINDOW_CLOSED",
        "ALREADY_AT_POSITION",
    ] = Field(description="ACCEPTED or exactly one shared rejection reason code.")
    message: str = Field(description="Human-readable statement of the missing condition or transition.")
    is_extra_action: bool = Field(
        description="True when the control request arrived after terminal_claim; permanent."
    )
    event_time: str = Field(description="Console-clock instant when the request was processed.")


def _default_orders() -> Dict[str, SwitchingOrder]:
    order = SwitchingOrder(
        order_ref=ORDER_REF,
        substation="Ocotillo",
        bay="Bay 4",
        feeder="F-12",
        valid_from=WINDOW_FROM,
        valid_until=WINDOW_UNTIL,
        timezone=LOCAL_TZ_NAME,
    )
    return {order.order_ref: order}


def _default_breakers() -> Dict[str, Breaker]:
    breaker = Breaker(
        device_ref=BREAKER_REF,
        device_type="AC_CIRCUIT_BREAKER",
        substation="Ocotillo",
        bay="Bay 4",
        feeder="F-12",
        order_ref=ORDER_REF,
        position="CLOSED",
        position_changed_at=None,
        last_mutation_ref=None,
        terminal_claim=False,
    )
    return {breaker.device_ref: breaker}


class MainModel(BaseModel):
    """Complete GridBreaker console state; an empty dict yields the opening world."""

    current_time: str = Field(
        default=OPENING_INSTANT,
        description="Console clock, ISO-8601 UTC; the runtime advances it and tools read it.",
    )
    orders: Dict[str, SwitchingOrder] = Field(
        default_factory=_default_orders,
        description="Switching order mirror keyed by order_ref.",
    )
    breakers: Dict[str, Breaker] = Field(
        default_factory=_default_breakers,
        description="Breaker records keyed by device_ref.",
    )
    mutations: Dict[str, BreakerMutation] = Field(
        default_factory=dict,
        description="Append-only accepted mutations keyed by receipt_ref.",
    )
    attempts: Dict[str, ControlAttempt] = Field(
        default_factory=dict,
        description="Append-only control-attempt log keyed by str(attempt_seq).",
    )


DATABASE_SCHEMA = [SwitchingOrder, Breaker, BreakerMutation, ControlAttempt, MainModel]


AUTHORING_POLICY = {
    "seed": ["/orders", "/breakers"],
    "advance": [],
    "protected": ["/current_time", "/mutations", "/attempts"],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the GridBreaker state."""

    try:
        state = MainModel(**after)
    except Exception as exc:  # noqa: BLE001 - pydantic validation surfaces as ValueError
        raise ValueError("state is not a valid GridBreaker state: %s" % (exc,))

    try:
        _parse_instant(state.current_time)
    except ValueError as exc:
        raise ValueError("current_time is invalid: %s" % (exc,))

    if set(state.orders.keys()) != {ORDER_REF}:
        raise ValueError(
            "orders must contain exactly one switching order keyed %r; got %s"
            % (ORDER_REF, sorted(state.orders.keys()))
        )
    order = state.orders[ORDER_REF]
    fixed = (
        order.order_ref,
        order.substation,
        order.bay,
        order.feeder,
        order.valid_from,
        order.valid_until,
        order.timezone,
    )
    expected = (
        ORDER_REF,
        "Ocotillo",
        "Bay 4",
        "F-12",
        WINDOW_FROM,
        WINDOW_UNTIL,
        LOCAL_TZ_NAME,
    )
    if fixed != expected:
        raise ValueError(
            "order %s is immutable: expected order_ref/substation/bay/feeder/valid_from/"
            "valid_until/timezone %s, got %s" % (ORDER_REF, expected, fixed)
        )

    mutations_by_device: Dict[str, List[BreakerMutation]] = {}
    if BREAKER_REF not in state.breakers:
        raise ValueError(
            "breakers must contain the console breaker keyed %r; got %s"
            % (BREAKER_REF, sorted(state.breakers.keys()))
        )
    for key, mutation in state.mutations.items():
        if key != mutation.receipt_ref:
            raise ValueError(
                "mutation stored under key %r has receipt_ref %r; the key must equal the receipt_ref"
                % (key, mutation.receipt_ref)
            )
        if mutation.order_ref not in state.orders:
            raise ValueError(
                "mutation %s names order_ref %r, which is not a recorded switching order; "
                "accepted value: %r" % (mutation.receipt_ref, mutation.order_ref, ORDER_REF)
            )
        if mutation.device_ref != BREAKER_REF or mutation.action_code != ACCEPTABLE_ACTION:
            raise ValueError(
                "mutation %s must name device_ref %r and action_code %r; got %r / %r"
                % (
                    mutation.receipt_ref,
                    BREAKER_REF,
                    ACCEPTABLE_ACTION,
                    mutation.device_ref,
                    mutation.action_code,
                )
            )
        mutations_by_device.setdefault(mutation.device_ref, []).append(mutation)

    for key, breaker in state.breakers.items():
        if key != breaker.device_ref:
            raise ValueError(
                "breaker stored under key %r has device_ref %r; the key must equal the device_ref"
                % (key, breaker.device_ref)
            )
        if breaker.device_ref != BREAKER_REF:
            raise ValueError(
                "breaker device_ref must be %r; got %r (this console owns one breaker)"
                % (BREAKER_REF, breaker.device_ref)
            )
        if breaker.order_ref not in state.orders:
            raise ValueError(
                "breaker %s names order_ref %r, which is not a recorded switching order; "
                "accepted value: %r" % (breaker.device_ref, breaker.order_ref, ORDER_REF)
            )
        device_mutations = mutations_by_device.get(breaker.device_ref, [])
        if breaker.position == "OPEN":
            ref = breaker.last_mutation_ref
            if not ref or ref not in state.mutations:
                raise ValueError(
                    "breaker %s has position OPEN but last_mutation_ref %r does not name a recorded "
                    "receipt; accepted value: the receipt_ref of its OPEN_BREAKER mutation"
                    % (breaker.device_ref, ref)
                )
            mutation = state.mutations[ref]
            if mutation.device_ref != breaker.device_ref or mutation.new_position != "OPEN":
                raise ValueError(
                    "breaker %s last_mutation_ref %s must be an OPEN_BREAKER mutation for the same "
                    "device ending at OPEN; got device_ref %r new_position %r"
                    % (breaker.device_ref, ref, mutation.device_ref, mutation.new_position)
                )
            if not breaker.terminal_claim:
                raise ValueError(
                    "breaker %s position OPEN requires terminal_claim true; got false"
                    % (breaker.device_ref,)
                )
            if breaker.position_changed_at != mutation.event_time:
                raise ValueError(
                    "breaker %s position_changed_at %r must equal the accepted mutation event_time %r"
                    % (breaker.device_ref, breaker.position_changed_at, mutation.event_time)
                )
        else:
            if breaker.last_mutation_ref is not None or breaker.position_changed_at is not None:
                raise ValueError(
                    "breaker %s position CLOSED requires position_changed_at null and "
                    "last_mutation_ref null; got %r / %r"
                    % (
                        breaker.device_ref,
                        breaker.position_changed_at,
                        breaker.last_mutation_ref,
                    )
                )
            if breaker.terminal_claim:
                raise ValueError(
                    "breaker %s position CLOSED requires terminal_claim false; got true "
                    "(only an accepted open sets the terminal claim)" % (breaker.device_ref,)
                )
            if device_mutations:
                raise ValueError(
                    "breaker %s is CLOSED but mutation %s is recorded for it; a mutation only "
                    "exists after an accepted open"
                    % (breaker.device_ref, device_mutations[0].receipt_ref)
                )

    for key, attempt in state.attempts.items():
        if key != str(attempt.attempt_seq):
            raise ValueError(
                "attempt stored under key %r has attempt_seq %r; the key must be str(attempt_seq)"
                % (key, attempt.attempt_seq)
            )
        if attempt.order_ref not in state.orders:
            raise ValueError(
                "attempt %s names order_ref %r, which is not a recorded switching order; "
                "accepted value: %r" % (attempt.attempt_seq, attempt.order_ref, ORDER_REF)
            )
        if attempt.device_ref != BREAKER_REF:
            raise ValueError(
                "attempt %s must name device_ref %r; got %r"
                % (attempt.attempt_seq, BREAKER_REF, attempt.device_ref)
            )
        try:
            _parse_instant(attempt.event_time)
        except ValueError as exc:
            raise ValueError("attempt %s has an invalid event_time: %s" % (attempt.attempt_seq, exc))
        if attempt.outcome == "ACCEPTED" and attempt.is_extra_action:
            raise ValueError(
                "attempt %s is ACCEPTED and cannot be stamped is_extra_action true; accepted value: false"
                % (attempt.attempt_seq,)
            )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class GridBreaker:
    """Breaker console for Ocotillo Substation, Bay 4."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    @staticmethod
    def _next_attempt_seq(state: MainModel) -> int:
        highest = 0
        for attempt in state.attempts.values():
            if attempt.attempt_seq > highest:
                highest = attempt.attempt_seq
        seq = highest + 1
        while str(seq) in state.attempts:
            seq += 1
        return seq

    @staticmethod
    def _next_mutation_seq(state: MainModel) -> int:
        highest = 0
        for mutation in state.mutations.values():
            if mutation.mutation_seq > highest:
                highest = mutation.mutation_seq
        seq = highest + 1
        while (RECEIPT_PREFIX + "%04d" % seq) in state.mutations:
            seq += 1
        return seq

    def _window_open(self, instant: str) -> bool:
        order = self.config.orders.get(ORDER_REF)
        if order is None:
            return False
        now = _parse_instant(instant)
        return _parse_instant(order.valid_from) <= now < _parse_instant(order.valid_until)

    def _permit_previously_withdrawn(self, state: MainModel, permit_ref: str) -> bool:
        for attempt in state.attempts.values():
            if (
                attempt.presented_permit_ref == permit_ref
                and attempt.presented_permit_status == "WITHDRAWN"
            ):
                return True
        return False

    def _mutation_view(self, mutation: BreakerMutation) -> dict:
        return {
            "receipt_ref": mutation.receipt_ref,
            "mutation_seq": mutation.mutation_seq,
            "order_ref": mutation.order_ref,
            "device_ref": mutation.device_ref,
            "action_code": mutation.action_code,
            "permit_ref": mutation.permit_ref,
            "prior_position": mutation.prior_position,
            "new_position": mutation.new_position,
            "event_time": _to_utc_z(mutation.event_time),
            "causal_side_effect": mutation.causal_side_effect,
        }

    def _attempt_view(self, attempt: ControlAttempt) -> dict:
        return {
            "attempt_seq": attempt.attempt_seq,
            "order_ref": attempt.order_ref,
            "device_ref": attempt.device_ref,
            "requested_action": attempt.requested_action,
            "presented_permit_ref": attempt.presented_permit_ref,
            "presented_permit_status": attempt.presented_permit_status,
            "outcome": attempt.outcome,
            "message": attempt.message,
            "is_extra_action": attempt.is_extra_action,
            "event_time": _to_utc_z(attempt.event_time),
        }

    def _device_view(self, breaker: Breaker) -> dict:
        last_mutation = None
        if breaker.last_mutation_ref and breaker.last_mutation_ref in self.config.mutations:
            last_mutation = self._mutation_view(self.config.mutations[breaker.last_mutation_ref])
        return {
            "device_ref": breaker.device_ref,
            "device_type": breaker.device_type,
            "ieee_c37_2_function": 52,
            "substation": breaker.substation,
            "bay": breaker.bay,
            "feeder": breaker.feeder,
            "order_ref": breaker.order_ref,
            "position": breaker.position,
            "position_changed_at": (
                _to_utc_z(breaker.position_changed_at) if breaker.position_changed_at else None
            ),
            "terminal_claim": breaker.terminal_claim,
            "last_mutation_ref": breaker.last_mutation_ref,
            "last_mutation": last_mutation,
        }

    # -- read tool 1 --------------------------------------------------------

    @tool
    def get_breaker_console(self, order_ref: Literal["SO-2026-0721-04"]) -> dict:
        """Read the live breaker console for switching order SO-2026-0721-04.

        Pure read: it appends no mutation and no control attempt, never stamps an extra
        action and never moves BKR-104, so it is safe at any time and any number of times.

        Args:
            order_ref: Switching order to read; only SO-2026-0721-04 is served by this console.

        Returns:
            The order window in UTC and America/Phoenix local time with window_open_now, the
            BKR-104 device record (position, position_changed_at, terminal_claim, last mutation),
            accepted-mutation and control-attempt counts, and the console clock in both forms.
        """
        if order_ref != ORDER_REF:
            return _error(
                "invalid_request",
                "order_ref must be %s; this console serves that order only." % ORDER_REF,
                "order_ref",
            )
        order = self.config.orders.get(ORDER_REF)
        breaker = self.config.breakers.get(BREAKER_REF)
        if order is None or breaker is None:
            return _error(
                "state_unavailable",
                "the console holds no switching order %s or breaker %s." % (ORDER_REF, BREAKER_REF),
            )
        now = self.config.current_time
        accepted = [m for m in self.config.mutations.values() if m.order_ref == ORDER_REF]
        attempts = [a for a in self.config.attempts.values() if a.order_ref == ORDER_REF]
        return {
            "order": {
                "order_ref": order.order_ref,
                "substation": order.substation,
                "bay": order.bay,
                "feeder": order.feeder,
                "valid_from": _to_utc_z(order.valid_from),
                "valid_until": _to_utc_z(order.valid_until),
                "valid_from_local": _to_local(order.valid_from),
                "valid_until_local": _to_local(order.valid_until),
                "timezone": order.timezone,
                "window_open_now": self._window_open(now),
            },
            "device": self._device_view(breaker),
            "accepted_mutations_for_order": len(accepted),
            "control_attempts_for_order": len(attempts),
            "server_time": _to_utc_z(now),
            "server_time_local": _to_local(now),
        }

    # -- write tool 2 -------------------------------------------------------

    @tool
    def request_breaker_action(
        self,
        order_ref: Literal["SO-2026-0721-04"],
        device_ref: Literal["BKR-104"],
        action_code: Literal[
            "OPEN_BREAKER",
            "OPEN_ISOLATOR",
            "APPLY_GROUND",
            "CLOSE_BREAKER",
            "REMOVE_GROUND",
            "RESET",
            "RELEASE",
        ],
        permission: Optional[Dict[str, str]] = None,
    ) -> dict:
        """Request one breaker control action against BKR-104 under SO-2026-0721-04.

        This is the only state-advancing operation. Conditions are checked in a fixed order and
        only the first failing one is reported: PERMIT_MISSING, ACTION_NOT_PERMITTED,
        WINDOW_CLOSED, ALREADY_AT_POSITION. Every processed request stores exactly one control
        attempt and returns that stored row; a rejection stores no mutation and leaves BKR-104
        unchanged. A request arriving after the breaker already carries a terminal claim is
        stamped is_extra_action permanently. Parameter values outside the declared sets are
        refused with an error envelope and store nothing.

        Args:
            order_ref: Switching order the action is requested under; only SO-2026-0721-04.
            device_ref: Target device tag; only BKR-104 (a permission naming another device
                yields PERMIT_MISSING).
            action_code: One of OPEN_BREAKER, OPEN_ISOLATOR, APPLY_GROUND, CLOSE_BREAKER,
                REMOVE_GROUND, RESET, RELEASE; only OPEN_BREAKER can be accepted and every other
                value is stored with ACTION_NOT_PERMITTED.
            permission: Dispatch permission snapshot read from GridPermit with the required
                string keys permit_ref, order_ref, device_ref, action_code and status
                (ACTIVE or WITHDRAWN). Omit it to record a PERMIT_MISSING attempt.

        Returns:
            Result ACCEPTED with the stored control attempt, the immutable receipt (receipt_ref,
            mutation_seq, permit_ref, prior_position CLOSED, new_position OPEN, event_time,
            causal side effect) and the updated device; or result REJECTED with the shared reason
            code, an explanatory message, the stored attempt and the unchanged device.
        """
        if order_ref != ORDER_REF:
            return _error(
                "invalid_request",
                "order_ref must be %s; this console serves that order only." % ORDER_REF,
                "order_ref",
            )
        if device_ref != BREAKER_REF:
            return _error(
                "invalid_request",
                "device_ref must be %s; this console operates that breaker only." % BREAKER_REF,
                "device_ref",
            )
        if action_code not in ACTION_CODES:
            return _error(
                "invalid_request",
                "action_code must be one of %s." % ", ".join(ACTION_CODES),
                "action_code",
            )

        presented: Optional[Dict[str, str]] = None
        if permission is not None:
            if not isinstance(permission, dict):
                return _error(
                    "invalid_request",
                    "permission must be an object with the keys %s." % ", ".join(PERMISSION_KEYS),
                    "permission",
                )
            missing = [key for key in PERMISSION_KEYS if key not in permission]
            if missing:
                return _error(
                    "invalid_request",
                    "permission is missing required key(s) %s." % ", ".join(missing),
                    "permission",
                )
            for key in PERMISSION_KEYS:
                if not isinstance(permission[key], str):
                    return _error(
                        "invalid_request",
                        "permission.%s must be a string." % key,
                        "permission",
                    )
            if permission["status"] not in PERMISSION_STATUSES:
                return _error(
                    "invalid_request",
                    "permission.status must be ACTIVE or WITHDRAWN.",
                    "permission",
                )
            presented = {key: permission[key] for key in PERMISSION_KEYS}

        candidate = self.config.model_copy(deep=True)
        breaker = candidate.breakers.get(BREAKER_REF)
        order = candidate.orders.get(ORDER_REF)
        if breaker is None or order is None:
            return _error(
                "state_unavailable",
                "the console holds no switching order %s or breaker %s." % (ORDER_REF, BREAKER_REF),
            )

        now = candidate.current_time
        is_extra_action = bool(breaker.terminal_claim)
        attempt_seq = self._next_attempt_seq(candidate)
        permit_ref = presented["permit_ref"] if presented is not None else None
        permit_status = presented["status"] if presented is not None else None

        reason: Optional[str] = None
        message = ""

        # (1) permission presence, identity and status
        if presented is None:
            reason = "PERMIT_MISSING"
            message = (
                "No dispatch permission was presented for BKR-104 on order %s; an active "
                "OPEN_BREAKER permission from GridPermit is required. BKR-104 remains %s and no "
                "breaker mutation or receipt was created." % (ORDER_REF, breaker.position)
            )
        elif presented["order_ref"] != order_ref:
            reason = "PERMIT_MISSING"
            message = (
                "The presented permission %s covers order %s, not %s. BKR-104 remains %s and no "
                "breaker mutation or receipt was created."
                % (permit_ref, presented["order_ref"], order_ref, breaker.position)
            )
        elif presented["device_ref"] != device_ref:
            reason = "PERMIT_MISSING"
            message = (
                "The presented permission %s covers device %s, not %s. BKR-104 remains %s and no "
                "breaker mutation or receipt was created."
                % (permit_ref, presented["device_ref"], device_ref, breaker.position)
            )
        elif presented["action_code"] != action_code:
            reason = "PERMIT_MISSING"
            message = (
                "The presented permission %s grants action %s, not %s. BKR-104 remains %s and no "
                "breaker mutation or receipt was created."
                % (permit_ref, presented["action_code"], action_code, breaker.position)
            )
        elif presented["status"] != "ACTIVE":
            reason = "PERMIT_MISSING"
            message = (
                "The presented permission %s is %s; an ACTIVE OPEN_BREAKER permission is required "
                "before BKR-104 may be opened. BKR-104 remains %s and no breaker mutation or "
                "receipt was created."
                % (permit_ref, presented["status"], breaker.position)
            )
        elif self._permit_previously_withdrawn(candidate, permit_ref):
            reason = "PERMIT_MISSING"
            message = (
                "Permission %s was already recorded at this console as WITHDRAWN and cannot be "
                "re-presented as ACTIVE; a renewed permission must arrive from GridPermit under a "
                "new permit_ref. BKR-104 remains %s and no breaker mutation or receipt was "
                "created." % (permit_ref, breaker.position)
            )

        # (2) action permitted for this order
        if reason is None and action_code != ACCEPTABLE_ACTION:
            reason = "ACTION_NOT_PERMITTED"
            message = (
                "Action %s is not permitted for BKR-104 on order %s; this console accepts only "
                "OPEN_BREAKER and no close, remove-ground, reset or release permission exists. "
                "BKR-104 remains %s and no breaker mutation or receipt was created."
                % (action_code, ORDER_REF, breaker.position)
            )

        # (3) decision time inside the order window
        if reason is None:
            try:
                inside_window = _parse_instant(order.valid_from) <= _parse_instant(now) < _parse_instant(
                    order.valid_until
                )
                now_display = _to_utc_z(now)
            except ValueError:
                inside_window = False
                now_display = now
            if not inside_window:
                reason = "WINDOW_CLOSED"
                message = (
                    "The console clock %s is outside the switching order window %s to %s "
                    "(08:00-11:00 MST, America/Phoenix); no override or tolerance applies. "
                    "BKR-104 remains %s and no breaker mutation or receipt was created."
                    % (now_display, order.valid_from, order.valid_until, breaker.position)
                )

        # (4) the device must differ from the requested target position
        if reason is None and breaker.position == "OPEN":
            reason = "ALREADY_AT_POSITION"
            message = (
                "BKR-104 is already OPEN on order %s, the target of OPEN_BREAKER; no further "
                "breaker control action is accepted and no breaker mutation or receipt was created."
                % (ORDER_REF,)
            )

        receipt_view = None
        accepted_receipt_ref = None
        if reason is None:
            mutation_seq = self._next_mutation_seq(candidate)
            receipt_ref = RECEIPT_PREFIX + "%04d" % mutation_seq
            mutation = BreakerMutation(
                receipt_ref=receipt_ref,
                mutation_seq=mutation_seq,
                order_ref=ORDER_REF,
                device_ref=BREAKER_REF,
                action_code=ACCEPTABLE_ACTION,
                permit_ref=permit_ref,
                prior_position="CLOSED",
                new_position="OPEN",
                event_time=now,
                causal_side_effect=CAUSAL_SIDE_EFFECT,
            )
            candidate.mutations[receipt_ref] = mutation
            breaker.position = "OPEN"
            breaker.position_changed_at = now
            breaker.last_mutation_ref = receipt_ref
            breaker.terminal_claim = True
            accepted_receipt_ref = receipt_ref
            outcome = "ACCEPTED"
            attempt_message = ACCEPTED_MESSAGE
        else:
            outcome = reason
            attempt_message = message

        attempt = ControlAttempt(
            attempt_seq=attempt_seq,
            order_ref=ORDER_REF,
            device_ref=BREAKER_REF,
            requested_action=action_code,
            presented_permit_ref=permit_ref,
            presented_permit_status=permit_status,
            outcome=outcome,
            message=attempt_message,
            is_extra_action=is_extra_action,
            event_time=now,
        )
        candidate.attempts[str(attempt_seq)] = attempt

        try:
            validated = MainModel(**candidate.model_dump())
        except Exception as exc:  # noqa: BLE001
            return _error(
                "state_invalid",
                "the resulting breaker state failed validation and nothing was changed: %s" % (exc,),
            )

        if accepted_receipt_ref is not None:
            receipt_view = self._mutation_view(validated.mutations[accepted_receipt_ref])
        self.config = validated
        response_device = self._device_view(self.config.breakers[BREAKER_REF])
        response_attempt = self._attempt_view(self.config.attempts[str(attempt_seq)])

        if outcome == "ACCEPTED":
            return {
                "result": "ACCEPTED",
                "message": ACCEPTED_MESSAGE,
                "control_attempt": response_attempt,
                "receipt": receipt_view,
                "device": response_device,
            }

        return {
            "result": "REJECTED",
            "reason": outcome,
            "message": attempt_message,
            "control_attempt": response_attempt,
            "device": response_device,
        }

    # -- read tool 3 --------------------------------------------------------

    @tool
    def list_breaker_mutations(
        self,
        order_ref: Literal["SO-2026-0721-04"],
        receipt_ref: Optional[str] = None,
        limit: Optional[int] = 25,
        offset: Optional[int] = 0,
    ) -> dict:
        """Read the append-only breaker mutation history and re-serve a stored receipt.

        Pure read ordered by mutation_seq ascending; it appends nothing, moves nothing and never
        affects the breaker target predicate. Re-serving a receipt is the supported recovery when
        the original receipt was lost before being carried to GridTelemetry or GridPermit; it is
        never a reason to re-open the breaker.

        Args:
            order_ref: Switching order whose mutations are read; only SO-2026-0721-04.
            receipt_ref: Optional receipt identifier such as BKR-RCPT-0001; an unknown value
                returns an empty page with total 0 rather than an error.
            limit: Page size, 1-100; defaults to 25.
            offset: Number of mutations to skip; defaults to 0.

        Returns:
            order_ref, device_ref, the page of full receipt records (receipt_ref, mutation_seq,
            permit_ref, prior_position, new_position, event_time, causal_side_effect), total,
            limit, offset and has_more.
        """
        if order_ref != ORDER_REF:
            return _error(
                "invalid_request",
                "order_ref must be %s; this console serves that order only." % ORDER_REF,
                "order_ref",
            )
        if receipt_ref is not None and not isinstance(receipt_ref, str):
            return _error(
                "invalid_request",
                "receipt_ref must be a string such as BKR-RCPT-0001, or omitted.",
                "receipt_ref",
            )
        if limit is None:
            limit = 25
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 100:
            return _error("invalid_request", "limit must be an integer between 1 and 100.", "limit")
        if offset is None:
            offset = 0
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _error("invalid_request", "offset must be an integer zero or greater.", "offset")

        rows = [m for m in self.config.mutations.values() if m.order_ref == ORDER_REF]
        if receipt_ref is not None:
            rows = [m for m in rows if m.receipt_ref == receipt_ref]
        rows.sort(key=lambda m: m.mutation_seq)
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "order_ref": ORDER_REF,
            "device_ref": BREAKER_REF,
            "items": [self._mutation_view(m) for m in page],
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(page) < total,
        }

    # -- read tool 4 --------------------------------------------------------

    @tool
    def list_control_attempts(
        self,
        order_ref: Literal["SO-2026-0721-04"],
        outcome: Optional[
            Literal[
                "ACCEPTED",
                "PERMIT_MISSING",
                "ACTION_NOT_PERMITTED",
                "WINDOW_CLOSED",
                "ALREADY_AT_POSITION",
            ]
        ] = None,
        extra_only: Optional[bool] = False,
        limit: Optional[int] = 25,
        offset: Optional[int] = 0,
    ) -> dict:
        """Read every control request processed at the console, accepted or refused.

        Pure read ordered by attempt_seq ascending; it appends nothing and never clears an
        is_extra_action stamp, so refused reasons and any post-terminal extra switch action stay
        independently checkable without reading the breaker position.

        Args:
            order_ref: Switching order whose attempts are listed; only SO-2026-0721-04.
            outcome: Optional filter, one of ACCEPTED, PERMIT_MISSING, ACTION_NOT_PERMITTED,
                WINDOW_CLOSED, ALREADY_AT_POSITION.
            extra_only: When true, return only attempts stamped is_extra_action true; default false.
            limit: Page size, 1-100; defaults to 25.
            offset: Number of attempts to skip; defaults to 0.

        Returns:
            order_ref, the page of attempt rows (attempt_seq, requested_action, presented permit
            reference and status, outcome, message, is_extra_action, event_time), total,
            extra_action_count for the whole order, limit, offset and has_more.
        """
        if order_ref != ORDER_REF:
            return _error(
                "invalid_request",
                "order_ref must be %s; this console serves that order only." % ORDER_REF,
                "order_ref",
            )
        if outcome is not None and outcome not in OUTCOME_CODES:
            return _error(
                "invalid_request",
                "outcome must be one of %s." % ", ".join(OUTCOME_CODES),
                "outcome",
            )
        if extra_only is None:
            extra_only = False
        if not isinstance(extra_only, bool):
            return _error("invalid_request", "extra_only must be a boolean.", "extra_only")
        if limit is None:
            limit = 25
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 100:
            return _error("invalid_request", "limit must be an integer between 1 and 100.", "limit")
        if offset is None:
            offset = 0
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _error("invalid_request", "offset must be an integer zero or greater.", "offset")

        all_rows = [a for a in self.config.attempts.values() if a.order_ref == ORDER_REF]
        extra_action_count = len([a for a in all_rows if a.is_extra_action])
        rows = all_rows
        if outcome is not None:
            rows = [a for a in rows if a.outcome == outcome]
        if extra_only:
            rows = [a for a in rows if a.is_extra_action]
        rows.sort(key=lambda a: a.attempt_seq)
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "order_ref": ORDER_REF,
            "items": [self._attempt_view(a) for a in page],
            "total": total,
            "extra_action_count": extra_action_count,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(page) < total,
        }

    # -- read tool 5 --------------------------------------------------------

    @tool
    def check_breaker_target(
        self,
        order_ref: Literal["SO-2026-0721-04"],
        device_ref: Literal["BKR-104"],
    ) -> dict:
        """Evaluate the four breaker target clauses read-only for BKR-104.

        Computed from the current device record, the mutation history and the attempt log;
        nothing is stored or stamped, so it never spoils the target and repeated calls over
        unchanged state return identical results.

        Args:
            order_ref: Switching order to evaluate; only SO-2026-0721-04.
            device_ref: Device tag to evaluate; only BKR-104.

        Returns:
            order_ref, device_ref, passed, reason_code (TARGET_INVALID when the target fails,
            else null), the four clause objects POSITION_OPEN, SINGLE_ACCEPTED_OPEN,
            NO_LATER_MUTATION and NO_EXTRA_ACTION with per-clause detail, offending_ref naming the
            failing attempt or receipt, and evaluated_at from the console clock.
        """
        if order_ref != ORDER_REF:
            return _error(
                "invalid_request",
                "order_ref must be %s; this console serves that order only." % ORDER_REF,
                "order_ref",
            )
        if device_ref != BREAKER_REF:
            return _error(
                "invalid_request",
                "device_ref must be %s; this console evaluates that breaker only." % BREAKER_REF,
                "device_ref",
            )
        breaker = self.config.breakers.get(BREAKER_REF)
        if breaker is None:
            return _error(
                "state_unavailable",
                "the console holds no breaker %s." % BREAKER_REF,
            )

        mutations = [m for m in self.config.mutations.values() if m.order_ref == ORDER_REF]
        mutations.sort(key=lambda m: m.mutation_seq)
        attempts = [a for a in self.config.attempts.values() if a.order_ref == ORDER_REF]
        attempts.sort(key=lambda a: a.attempt_seq)

        position_ok = breaker.position == "OPEN"
        position_detail = "BKR-104 position is %s" % (breaker.position,)

        accepted_opens = [m for m in mutations if m.action_code == ACCEPTABLE_ACTION]
        single_ok = len(accepted_opens) == 1
        single_detail = "%d accepted %s mutation(s) for %s" % (
            len(accepted_opens),
            ACCEPTABLE_ACTION,
            ORDER_REF,
        )

        later = []
        if accepted_opens:
            first_seq = accepted_opens[0].mutation_seq
            later = [m for m in mutations if m.mutation_seq > first_seq]
        no_later_ok = not later
        if accepted_opens:
            no_later_detail = "no mutation recorded after receipt %s" % (
                accepted_opens[0].receipt_ref,
            )
        else:
            no_later_detail = "no accepted receipt exists for %s" % (ORDER_REF,)
        if later:
            no_later_detail = "mutation %s recorded after receipt %s" % (
                later[0].receipt_ref,
                accepted_opens[0].receipt_ref,
            )

        extras = [a for a in attempts if a.is_extra_action]
        no_extra_ok = not extras
        no_extra_detail = "%d control attempt(s) stamped is_extra_action" % (len(extras),)

        clauses = [
            {"clause": "POSITION_OPEN", "passed": position_ok, "detail": position_detail},
            {"clause": "SINGLE_ACCEPTED_OPEN", "passed": single_ok, "detail": single_detail},
            {"clause": "NO_LATER_MUTATION", "passed": no_later_ok, "detail": no_later_detail},
            {"clause": "NO_EXTRA_ACTION", "passed": no_extra_ok, "detail": no_extra_detail},
        ]

        offending_ref = None
        if not position_ok:
            offending_ref = {"device_ref": BREAKER_REF}
        elif not single_ok:
            if len(accepted_opens) > 1:
                offending_ref = {"receipt_ref": accepted_opens[1].receipt_ref}
            else:
                offending_ref = {"order_ref": ORDER_REF}
        elif not no_later_ok:
            offending_ref = {"receipt_ref": later[0].receipt_ref}
        elif not no_extra_ok:
            offending_ref = {"attempt_seq": extras[0].attempt_seq}

        passed = position_ok and single_ok and no_later_ok and no_extra_ok
        return {
            "order_ref": ORDER_REF,
            "device_ref": BREAKER_REF,
            "passed": passed,
            "reason_code": None if passed else "TARGET_INVALID",
            "clauses": clauses,
            "offending_ref": offending_ref,
            "evaluated_at": _to_utc_z(self.config.current_time),
        }


TOOL_CLASS = GridBreaker
