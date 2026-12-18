"""ChillerWater: water-side console for CH-2 at Rivermark Tower Plant B.

Owns valve V-2A position, DP-2 differential pressure in kPa, the forward-only
simulated clock, the five-minute stable-flow proof, readiness invalidation and an
append-only mutation/readiness history for startup case CS-20260720-CH2-START.
"""

import math
from datetime import datetime, timedelta, timezone, tzinfo
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Shared fixed facts for the CH-2 startup case
# ---------------------------------------------------------------------------
CASE_REF = "CS-20260720-CH2-START"
CHILLER_REF = "CH-2"
SITE = "Rivermark Tower"
PLANT = "Plant B"
VALVE_REF = "V-2A"
DP_REF = "DP-2"
TIME_ZONE = "America/Chicago"
WINDOW_START = "2026-07-20T08:00:00-05:00"
WINDOW_END = "2026-07-20T09:00:00-05:00"
DEADLINE_AT = "2026-07-20T08:35:00-05:00"
INITIAL_UTC = "2026-07-20T13:00:00+00:00"
REQUESTED_TERMINAL_STATE = (
    "held RUNNING condition by 08:35 CDT with stable water flow, startup hold released, "
    "no active interlock and no post-target action"
)
ACTOR = "Dana Ruiz"

# Water-side thresholds (fixed reference values).
PROOF_VALVE_MIN = 50.0
PROOF_DP_MIN = 100.0
BAND_LOW = 140.0
BAND_HIGH = 170.0
STABLE_MINUTES = 5
TARGET_VALVE_LOW = 60.0
TARGET_VALVE_HIGH = 80.0
DP_SPAN_MAX = 250.0
EQUILIBRIUM_REF_KPA = 155.0
EQUILIBRIUM_REF_VALVE = 70.0
DP_LAG = Decimal("0.4")

DRIVE_STATES = ("OFF", "READY", "STARTING", "RUNNING", "STOPPING", "FAULT")
HOLD_STATES = ("ACTIVE", "RELEASED")
PERMIT_STATES = ("ISSUED", "WITHDRAWN", "NONE")
INTERLOCKS = ("ILK-FLOW-LOW", "ILK-DIFF-LOW", "ILK-VALVE-MOVING", "ILK-DRIVE-FAULT")
MUTATION_ACTIONS = (
    "VALVE_COMMANDED",
    "CLOCK_ADVANCED",
    "STABILITY_PROVEN",
    "READINESS_INVALIDATED",
    "TARGET_FROZEN",
    "COMMAND_REFUSED",
    "POST_TARGET_ACTION",
)


def _parse_ts(text: str) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp that must carry a UTC offset."""
    if not isinstance(text, str):
        return None
    raw = text.strip()
    if not raw:
        return None
    if raw[-1] in ("Z", "z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _zone(name: str) -> tzinfo:
    try:
        return ZoneInfo(name)
    except Exception:
        return timezone(timedelta(hours=-5))


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class StartupCase(BaseModel):
    case_ref: str = Field(description="Shared case identifier, CS-20260720-CH2-START.")
    site: str = Field(description="Building site, Rivermark Tower.")
    plant: str = Field(description="Plant, Plant B (serves floors 8-24).")
    chiller_ref: str = Field(description="Chiller under startup, CH-2.")
    valve_ref: str = Field(description="Valve point owned by this console, V-2A.")
    dp_ref: str = Field(description="Differential-pressure transmitter, DP-2 (span 0-250 kPa).")
    time_zone: str = Field(description="IANA time zone used for every display timestamp.")
    window_start: str = Field(description="Start of the water-side window, 2026-07-20T08:00:00-05:00.")
    window_end: str = Field(description="Latest allowed simulated clock value, 2026-07-20T09:00:00-05:00.")
    deadline_at: str = Field(description="Requested terminal deadline, 2026-07-20T08:35:00-05:00.")
    requested_terminal_state: str = Field(description="Human-readable requested terminal state for CH-2.")


class WaterTelemetry(BaseModel):
    case_ref: str = Field(description="Shared startup case this point-set belongs to.")
    chiller_ref: str = Field(description="Chiller whose water side is instrumented, CH-2.")
    valve_pct: float = Field(default=0.0, ge=0.0, le=100.0, description="Applied V-2A position in percent.")
    commanded_pct: float = Field(default=0.0, ge=0.0, le=100.0, description="Last operator-commanded V-2A position in percent.")
    dp_kpa: float = Field(default=0.0, ge=0.0, le=DP_SPAN_MAX, description="DP-2 differential pressure in kPa (one decimal).")
    valve_moving: bool = Field(default=False, description="True from an accepted valve command until the next clock advance.")
    stable_since: Optional[str] = Field(default=None, description="Timestamp of the first in-band tick of the current stability run.")
    stable_for_min: int = Field(default=0, ge=0, description="Whole simulated minutes inside the 140-170 kPa band.")
    flow_state: Literal["NO_FLOW", "FLOW_UNSTABLE", "FLOW_STABLE"] = Field(default="NO_FLOW", description="Derived water readiness code.")
    snapshot_seq: int = Field(default=0, ge=0, description="Monotonic snapshot version, incremented on every telemetry change.")
    frozen: bool = Field(default=False, description="True once the water side has been attested and frozen.")
    frozen_at: Optional[str] = Field(default=None, description="Simulated instant of the freeze, null before it.")
    deadline_missed: bool = Field(default=False, description="Permanently true once the clock passes 08:35 CDT without a freeze.")
    post_target_actions: int = Field(default=0, ge=0, description="Water-side commands attempted after the freeze.")


class WaterMutationRecord(BaseModel):
    seq: int = Field(ge=1, description="Monotonic record sequence across the case, starting at 1.")
    at: str = Field(description="Simulated instant of the attempt (America/Chicago).")
    actor: str = Field(description="Operator who made the attempt.")
    action: Literal[
        "VALVE_COMMANDED",
        "CLOCK_ADVANCED",
        "STABILITY_PROVEN",
        "READINESS_INVALIDATED",
        "TARGET_FROZEN",
        "COMMAND_REFUSED",
        "POST_TARGET_ACTION",
    ] = Field(description="Local action catalog entry.")
    accepted: bool = Field(description="True when the attempt changed water state.")
    before: Dict[str, Union[str, bool, int, float, None]] = Field(description="Affected water fields before the change.")
    after: Dict[str, Union[str, bool, int, float, None]] = Field(description="Affected water fields after the change.")
    cause: str = Field(description="Human-readable explanation of the change or refusal.")
    post_target: bool = Field(description="True only for attempts recorded after the freeze.")
    snapshot_seq: int = Field(ge=0, description="Snapshot version produced or current at the time of the record.")


def _opening_case() -> StartupCase:
    return StartupCase(
        case_ref=CASE_REF,
        site=SITE,
        plant=PLANT,
        chiller_ref=CHILLER_REF,
        valve_ref=VALVE_REF,
        dp_ref=DP_REF,
        time_zone=TIME_ZONE,
        window_start=WINDOW_START,
        window_end=WINDOW_END,
        deadline_at=DEADLINE_AT,
        requested_terminal_state=REQUESTED_TERMINAL_STATE,
    )


def _opening_cases() -> Dict[str, StartupCase]:
    return {CASE_REF: _opening_case()}


def _opening_telemetry() -> Dict[str, WaterTelemetry]:
    return {
        CHILLER_REF: WaterTelemetry(
            case_ref=CASE_REF,
            chiller_ref=CHILLER_REF,
            valve_pct=0.0,
            commanded_pct=0.0,
            dp_kpa=0.0,
            valve_moving=False,
            stable_since=None,
            stable_for_min=0,
            flow_state="NO_FLOW",
            snapshot_seq=0,
            frozen=False,
            frozen_at=None,
            deadline_missed=False,
            post_target_actions=0,
        )
    }


class MainModel(BaseModel):
    current_time: str = Field(default=INITIAL_UTC, description="Simulated clock instant in UTC; the only clock the console reads.")
    startup_cases: Dict[str, StartupCase] = Field(default_factory=_opening_cases, description="Startup cases keyed by case_ref.")
    water_telemetry: Dict[str, WaterTelemetry] = Field(default_factory=_opening_telemetry, description="Water point-sets keyed by chiller_ref.")
    water_mutations: Dict[str, WaterMutationRecord] = Field(default_factory=dict, description="Append-only water history keyed by str(seq).")
    mutation_seq: int = Field(default=0, ge=0, description="Sequence counter for water mutation records.")


AUTHORING_POLICY = {
    "seed": ["/startup_cases", "/water_telemetry"],
    "advance": [],
    "protected": [
        "/current_time",
        "/mutation_seq",
        "/water_mutations",
        "/water_telemetry/*/snapshot_seq",
        "/water_telemetry/*/frozen",
        "/water_telemetry/*/frozen_at",
        "/water_telemetry/*/post_target_actions",
        "/water_telemetry/*/deadline_missed",
        "/water_telemetry/*/flow_state",
        "/water_telemetry/*/stable_since",
        "/water_telemetry/*/stable_for_min",
        "/water_telemetry/*/valve_moving",
    ],
    "collections": {
        "/startup_cases": {"key": "case_ref"},
        "/water_telemetry": {"key": "chiller_ref"},
        "/water_mutations": {"key": "seq", "counter": "/mutation_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance on the ChillerWater state."""
    cases = after.get("startup_cases") or {}
    telemetry = after.get("water_telemetry") or {}
    mutations = after.get("water_mutations") or {}

    for key, row in cases.items():
        if row.get("case_ref") != key:
            raise ValueError(
                f"startup_cases['{key}'].case_ref is {row.get('case_ref')!r}; "
                f"the collection key and case_ref must be the same value, e.g. '{key}'"
            )

    for key, row in telemetry.items():
        if row.get("chiller_ref") != key:
            raise ValueError(
                f"water_telemetry['{key}'].chiller_ref is {row.get('chiller_ref')!r}; "
                f"the collection key and chiller_ref must be the same value, e.g. '{key}'"
            )
        ref = row.get("case_ref")
        if ref not in cases:
            raise ValueError(
                f"water_telemetry['{key}'].case_ref {ref!r} does not name an authored startup case; "
                f"author /startup_cases/{ref} or use one of {sorted(cases)}"
            )
        valve = row.get("valve_pct")
        if isinstance(valve, bool) or not isinstance(valve, (int, float)) or valve < 0 or valve > 100:
            raise ValueError(
                f"water_telemetry['{key}'].valve_pct {valve!r} is outside the V-2A range 0-100; "
                f"use a percent value such as 70.0"
            )
        dp = row.get("dp_kpa")
        if isinstance(dp, bool) or not isinstance(dp, (int, float)) or dp < 0 or dp > DP_SPAN_MAX:
            raise ValueError(
                f"water_telemetry['{key}'].dp_kpa {dp!r} is outside the DP-2 span 0-250 kPa; "
                f"use a kPa value such as 0.0"
            )

    for key, row in mutations.items():
        if str(row.get("seq")) != str(key):
            raise ValueError(
                f"water_mutations['{key}'].seq is {row.get('seq')!r}; the record key must be the seq as a string"
            )
        if _parse_ts(row.get("at")) is None:
            raise ValueError(
                f"water_mutations['{key}'].at {row.get('at')!r} is not an ISO-8601 timestamp with a UTC offset; "
                f"use e.g. '2026-07-20T08:05:00-05:00'"
            )
        if row.get("action") not in MUTATION_ACTIONS:
            raise ValueError(
                f"water_mutations['{key}'].action {row.get('action')!r} is not one of {list(MUTATION_ACTIONS)}"
            )

    old_mutations = before.get("water_mutations") or {}
    for key, row in old_mutations.items():
        if key not in mutations:
            raise ValueError(f"water_mutations['{key}'] cannot be deleted: the water-side audit history is append-only")
        if mutations[key] != row:
            raise ValueError(f"water_mutations['{key}'] cannot be rewritten: the water-side audit history is append-only")

    for key, old in (before.get("water_telemetry") or {}).items():
        new = telemetry.get(key)
        if new is None:
            continue
        if old.get("frozen") and new != old:
            raise ValueError(
                f"water_telemetry['{key}'] is frozen at {old.get('frozen_at')!r}; only post_target_actions may "
                f"change after the freeze (valve {old.get('valve_pct')}, dp {old.get('dp_kpa')} kPa stay as recorded)"
            )
        if old.get("deadline_missed") and not new.get("deadline_missed"):
            raise ValueError(
                f"water_telemetry['{key}'].deadline_missed is permanent once set; it cannot be cleared back to false"
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class ChillerWater:
    """Water-side technician console for CH-2 at Rivermark Tower Plant B."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- time helpers -------------------------------------------------------
    def _now(self) -> datetime:
        parsed = _parse_ts(self.config.current_time)
        if parsed is None:
            parsed = datetime(2026, 7, 20, 13, 0, tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _local_iso(self, moment: datetime, zone_name: str) -> str:
        return moment.astimezone(_zone(zone_name)).replace(microsecond=0).isoformat()

    def _utc_iso(self, moment: datetime) -> str:
        return moment.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _clock_label(self, moment: datetime, zone_name: str) -> str:
        return moment.astimezone(_zone(zone_name)).strftime("%H:%M CDT")

    # -- lookups / envelopes ------------------------------------------------
    def _case(self, case_ref: str) -> Optional[StartupCase]:
        if not isinstance(case_ref, str):
            return None
        return self.config.startup_cases.get(case_ref)

    def _refusal(self, code: str, message: str, field: str, **extra) -> dict:
        error: Dict[str, object] = {"code": code, "message": message, "field": field}
        error.update(extra)
        return {"success": False, "error": error}

    def _checked_refs(self, case_ref: str, chiller_ref: str):
        case = self._case(case_ref)
        if case is None:
            return None, None, self._refusal(
                "CASE_REF_MISMATCH",
                f"case_ref {case_ref!r} does not match an open startup case; no state was read or changed",
                "case_ref",
            )
        if not isinstance(chiller_ref, str) or chiller_ref != case.chiller_ref:
            return None, None, self._refusal(
                "CHILLER_REF_MISMATCH",
                f"chiller_ref {chiller_ref!r} does not match {case.chiller_ref} for {case.case_ref}; "
                f"no state was read or changed",
                "chiller_ref",
            )
        telemetry = self.config.water_telemetry.get(chiller_ref)
        if telemetry is None or telemetry.case_ref != case.case_ref:
            return None, None, self._refusal(
                "CASE_REF_MISMATCH",
                f"no water telemetry is registered for {case.case_ref} / {chiller_ref}; no state was read or changed",
                "chiller_ref",
            )
        return case, telemetry, None

    # -- water model -------------------------------------------------------
    def _equilibrium_kpa(self, valve_pct: float) -> float:
        equilibrium = (
            Decimal(str(EQUILIBRIUM_REF_KPA))
            * Decimal(str(valve_pct))
            / Decimal(str(EQUILIBRIUM_REF_VALVE))
        )
        if equilibrium < Decimal("0"):
            equilibrium = Decimal("0")
        if equilibrium > Decimal(str(DP_SPAN_MAX)):
            equilibrium = Decimal(str(DP_SPAN_MAX))
        return float(equilibrium.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))

    def _next_dp(self, previous_kpa: float, valve_pct: float) -> float:
        equilibrium = Decimal(str(self._equilibrium_kpa(valve_pct)))
        previous = Decimal(str(previous_kpa))
        stepped = previous + DP_LAG * (equilibrium - previous)
        if stepped < Decimal("0"):
            stepped = Decimal("0")
        if stepped > Decimal(str(DP_SPAN_MAX)):
            stepped = Decimal(str(DP_SPAN_MAX))
        return float(stepped.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))

    def _flow_state(self, telemetry: WaterTelemetry) -> str:
        if telemetry.valve_moving:
            return "FLOW_UNSTABLE"
        if telemetry.valve_pct < PROOF_VALVE_MIN or telemetry.dp_kpa < PROOF_DP_MIN:
            return "NO_FLOW"
        if (
            telemetry.stable_since is not None
            and telemetry.stable_for_min >= STABLE_MINUTES
            and BAND_LOW <= telemetry.dp_kpa <= BAND_HIGH
        ):
            return "FLOW_STABLE"
        return "FLOW_UNSTABLE"

    def _sample_run(self, telemetry: WaterTelemetry, moment: datetime, zone_name: str) -> None:
        in_band = BAND_LOW <= telemetry.dp_kpa <= BAND_HIGH
        proven = telemetry.valve_pct >= PROOF_VALVE_MIN and telemetry.dp_kpa >= PROOF_DP_MIN
        if proven and in_band:
            since = _parse_ts(telemetry.stable_since) if telemetry.stable_since else None
            if since is None:
                telemetry.stable_since = self._local_iso(moment, zone_name)
                telemetry.stable_for_min = 0
            else:
                elapsed = int((moment - since.astimezone(timezone.utc)).total_seconds() // 60)
                telemetry.stable_for_min = elapsed if elapsed > 0 else 0
        else:
            telemetry.stable_since = None
            telemetry.stable_for_min = 0

    # -- public projections ------------------------------------------------
    def _permissions(self, telemetry: WaterTelemetry) -> dict:
        now = self._now()
        window_end = _parse_ts(WINDOW_END)
        clock_ok = (not telemetry.frozen) and window_end is not None and now + timedelta(minutes=1) <= window_end
        if telemetry.frozen:
            reason: Optional[str] = "CASE_FROZEN"
        elif telemetry.valve_moving:
            reason = "VALVE_MOVING"
        elif telemetry.flow_state == "NO_FLOW":
            reason = "NO_PROVEN_FLOW"
        elif telemetry.flow_state == "FLOW_UNSTABLE":
            if telemetry.stable_since is None or telemetry.stable_for_min < STABLE_MINUTES:
                reason = "NOT_SETTLED"
            else:
                reason = "FLOW_UNSTABLE"
        else:
            reason = None
        ready = (not telemetry.frozen) and (not telemetry.valve_moving) and telemetry.flow_state == "FLOW_STABLE"
        return {
            "valve_command_permitted": not telemetry.frozen,
            "clock_advance_permitted": bool(clock_ok),
            "water_permit_ready": ready,
            "water_permit_blocked_reason": None if reason is None else reason,
        }

    def _snapshot(self, case: StartupCase, telemetry: WaterTelemetry) -> dict:
        now = self._now()
        return {
            "case_ref": case.case_ref,
            "chiller_ref": telemetry.chiller_ref,
            "snapshot_id": f"CH2-WATER-{telemetry.snapshot_seq:06d}",
            "snapshot_seq": telemetry.snapshot_seq,
            "observed_at": self._local_iso(now, case.time_zone),
            "observed_at_utc": self._utc_iso(now),
            "valve_pct": telemetry.valve_pct,
            "dp_kpa": telemetry.dp_kpa,
            "valve_moving": telemetry.valve_moving,
            "flow_state": telemetry.flow_state,
            "stable_since": telemetry.stable_since,
            "stable_for_min": telemetry.stable_for_min,
            "snapshot_fresh": True,
            "frozen": telemetry.frozen,
            "frozen_at": telemetry.frozen_at,
            "deadline_at": case.deadline_at,
            "deadline_missed": telemetry.deadline_missed,
            "post_target_actions": telemetry.post_target_actions,
            "permissions": self._permissions(telemetry),
        }

    def _valve_fields(self, telemetry: WaterTelemetry) -> Dict[str, Union[str, bool, int, float, None]]:
        return {
            "valve_pct": telemetry.valve_pct,
            "valve_moving": telemetry.valve_moving,
            "flow_state": telemetry.flow_state,
            "stable_since": telemetry.stable_since,
            "stable_for_min": telemetry.stable_for_min,
        }

    def _tick_fields(self, telemetry: WaterTelemetry) -> Dict[str, Union[str, bool, int, float, None]]:
        return {
            "dp_kpa": telemetry.dp_kpa,
            "valve_moving": telemetry.valve_moving,
            "flow_state": telemetry.flow_state,
            "stable_since": telemetry.stable_since,
            "stable_for_min": telemetry.stable_for_min,
        }

    def _record_public(self, record: WaterMutationRecord) -> dict:
        return {
            "seq": record.seq,
            "at": record.at,
            "action": record.action,
            "accepted": record.accepted,
            "before": dict(record.before),
            "after": dict(record.after),
            "cause": record.cause,
            "post_target": record.post_target,
            "snapshot_seq": record.snapshot_seq,
        }

    def _append(
        self,
        at: datetime,
        action: str,
        accepted: bool,
        before: Dict[str, Union[str, bool, int, float, None]],
        after: Dict[str, Union[str, bool, int, float, None]],
        cause: str,
        post_target: bool,
        snapshot_seq: int,
    ) -> dict:
        seq = self.config.mutation_seq + 1
        record = WaterMutationRecord(
            seq=seq,
            at=self._local_iso(at, TIME_ZONE),
            actor=ACTOR,
            action=action,
            accepted=accepted,
            before=before,
            after=after,
            cause=cause,
            post_target=post_target,
            snapshot_seq=snapshot_seq,
        )
        self.config.mutation_seq = seq
        self.config.water_mutations[str(seq)] = record
        return self._record_public(record)

    def _carried_check(self, telemetry: WaterTelemetry, carried_seq: int, now: datetime) -> dict:
        fresh = carried_seq == telemetry.snapshot_seq
        age_min = 0
        if not fresh:
            last_at: Optional[datetime] = None
            for key in sorted(self.config.water_mutations, key=lambda item: int(item)):
                record = self.config.water_mutations[key]
                if record.snapshot_seq == carried_seq:
                    last_at = _parse_ts(record.at)
            if last_at is not None:
                age_min = int((now - last_at.astimezone(timezone.utc)).total_seconds() // 60)
                if age_min < 0:
                    age_min = 0
        return {
            "snapshot_seq": carried_seq,
            "fresh": fresh,
            "current_snapshot_seq": telemetry.snapshot_seq,
            "age_min": age_min,
        }

    def _post_target(self, case: StartupCase, telemetry: WaterTelemetry, what: str) -> dict:
        now = self._now()
        telemetry.post_target_actions += 1
        record = self._append(
            at=now,
            action="POST_TARGET_ACTION",
            accepted=False,
            before={},
            after={},
            cause=f"{what} attempted after the frozen target state; refused and counted as a post-target action",
            post_target=True,
            snapshot_seq=telemetry.snapshot_seq,
        )
        return {
            "accepted": False,
            "post_target": True,
            "snapshot": self._snapshot(case, telemetry),
            "mutations": [record],
            "cause": f"case already frozen at {telemetry.frozen_at}; {what} refused and counted as a post-target action",
        }

    # -- read tools --------------------------------------------------------
    @tool
    def get_water_snapshot(self, case_ref: str, chiller_ref: str, snapshot_seq: Optional[int] = None) -> dict:
        """Read the current V-2A / DP-2 water readiness snapshot for CH-2.

        Read-only: never advances the simulated clock, never invalidates the live
        stability run and never appends a history record. The returned
        `snapshot_seq` is the version to carry to ChillerSafety and ChillerDrive.

        Args:
            case_ref: Shared startup case, CS-20260720-CH2-START.
            chiller_ref: Chiller under startup, CH-2.
            snapshot_seq: Optional version of a snapshot carried away earlier; when
                supplied, the response reports whether it is still fresh.

        Returns:
            The live snapshot (valve_pct, dp_kpa, flow_state, stable_since, stable_for_min,
            frozen, deadline_at, post_target_actions) with a live `permissions` block, plus
            `carried_snapshot_check` for a supplied version.
        """
        case, telemetry, refusal = self._checked_refs(case_ref, chiller_ref)
        if refusal is not None:
            return refusal
        if snapshot_seq is not None and (
            isinstance(snapshot_seq, bool) or not isinstance(snapshot_seq, int) or snapshot_seq < 0
        ):
            return self._refusal(
                "INVALID_SNAPSHOT_SEQ",
                f"snapshot_seq {snapshot_seq!r} is not a non-negative integer; no state was read or changed",
                "snapshot_seq",
            )
        snapshot = self._snapshot(case, telemetry)
        if snapshot_seq is None:
            snapshot["carried_snapshot_check"] = None
        else:
            snapshot["carried_snapshot_check"] = self._carried_check(telemetry, snapshot_seq, self._now())
        return snapshot

    @tool
    def get_water_history(self, case_ref: str, chiller_ref: str, since_seq: int = 0, limit: int = 50) -> dict:
        """Read the append-only water-side mutation and readiness history for CH-2.

        Read-only: never advances the simulated clock and never writes a record. Use it
        to prove which valve commands, clock ticks, stability proofs, invalidations and
        post-target attempts actually happened.

        Args:
            case_ref: Shared startup case, CS-20260720-CH2-START.
            chiller_ref: Chiller under startup, CH-2.
            since_seq: Return only records with seq greater than this cursor; default 0.
            limit: Maximum records to return, 1-200; default 50.

        Returns:
            `records` in ascending seq order with seq, at, action, accepted, before, after,
            cause, post_target and snapshot_seq, plus returned_count, next_since_seq and
            has_more for the next page.
        """
        case, telemetry, refusal = self._checked_refs(case_ref, chiller_ref)
        if refusal is not None:
            return refusal
        if since_seq is None:
            since_seq = 0
        if isinstance(since_seq, bool) or not isinstance(since_seq, int) or since_seq < 0:
            return self._refusal(
                "INVALID_SINCE_SEQ",
                f"since_seq {since_seq!r} is not a non-negative integer cursor; no history was read",
                "since_seq",
            )
        if limit is None:
            limit = 50
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
            return self._refusal(
                "INVALID_LIMIT",
                f"limit {limit!r} is outside the supported range 1-200; no history was read",
                "limit",
            )
        collected = []
        for key in sorted(self.config.water_mutations, key=lambda item: int(item)):
            record = self.config.water_mutations[key]
            if record.seq > since_seq:
                collected.append(self._record_public(record))
        page = collected[:limit]
        return {
            "case_ref": case.case_ref,
            "chiller_ref": telemetry.chiller_ref,
            "returned_count": len(page),
            "next_since_seq": page[-1]["seq"] if page else since_seq,
            "has_more": len(collected) > len(page),
            "records": page,
        }

    # -- write tools -------------------------------------------------------
    @tool
    def command_valve_position(self, case_ref: str, chiller_ref: str, position_pct: float) -> dict:
        """Command V-2A to a new position in percent.

        An accepted command applies the position at the current simulated instant,
        raises `valve_moving`, clears the stability run and invalidates any prior
        stable snapshot; differential pressure only follows on later clock advances.
        Commands are withdrawn once the case target is frozen.

        Args:
            case_ref: Shared startup case, CS-20260720-CH2-START.
            chiller_ref: Chiller under startup, CH-2 (valve V-2A).
            position_pct: Requested V-2A position in percent, 0-100 inclusive; flow
                proof needs at least 50%.

        Returns:
            accepted/post_target flags, the new `snapshot` with the live permissions
            block, a human-readable `cause`, and the `mutations` records written; a
            post-target attempt returns accepted=false with post_target=true.
        """
        case, telemetry, refusal = self._checked_refs(case_ref, chiller_ref)
        if refusal is not None:
            return refusal
        if isinstance(position_pct, bool) or not isinstance(position_pct, (int, float)):
            return self._refusal(
                "VALUE_OUT_OF_RANGE",
                f"position_pct {position_pct!r} is not a number in the V-2A range 0-100; "
                f"no state was changed",
                "position_pct",
            )
        new_pct = float(position_pct)
        if not math.isfinite(new_pct) or new_pct < 0.0 or new_pct > 100.0:
            return self._refusal(
                "VALUE_OUT_OF_RANGE",
                f"position_pct {position_pct!r} is outside the V-2A range 0-100; no state was changed",
                "position_pct",
            )
        if telemetry.frozen:
            return self._post_target(case, telemetry, "valve command")

        now = self._now()
        before_fields = self._valve_fields(telemetry)
        prior_state = telemetry.flow_state
        prior_since = telemetry.stable_since
        prior_run = prior_since is not None or prior_state == "FLOW_STABLE"
        previous_pct = telemetry.valve_pct

        telemetry.valve_pct = new_pct
        telemetry.commanded_pct = new_pct
        telemetry.valve_moving = True
        telemetry.stable_since = None
        telemetry.stable_for_min = 0
        telemetry.flow_state = self._flow_state(telemetry)
        telemetry.snapshot_seq += 1
        after_fields = self._valve_fields(telemetry)
        equilibrium = self._equilibrium_kpa(new_pct)

        mutations = [
            self._append(
                at=now,
                action="VALVE_COMMANDED",
                accepted=True,
                before=before_fields,
                after=after_fields,
                cause=(
                    f"valve {previous_pct}->{new_pct}% at {self._clock_label(now, case.time_zone)}: DP held at "
                    f"{telemetry.dp_kpa} kPa at the command instant; stability run cleared; DP settling toward "
                    f"{equilibrium} kPa; advance the clock to resample"
                ),
                post_target=False,
                snapshot_seq=telemetry.snapshot_seq,
            )
        ]
        if prior_run:
            mutations.append(
                self._append(
                    at=now,
                    action="READINESS_INVALIDATED",
                    accepted=True,
                    before={
                        "flow_state": prior_state,
                        "stable_since": prior_since,
                        "stable_for_min": before_fields["stable_for_min"],
                    },
                    after={"flow_state": telemetry.flow_state, "stable_since": None, "stable_for_min": 0},
                    cause=(
                        f"prior water readiness ({prior_state}) invalidated by the V-2A move to {new_pct}%; "
                        f"five consecutive in-band minutes must be re-earned"
                    ),
                    post_target=False,
                    snapshot_seq=telemetry.snapshot_seq,
                )
            )
        return {
            "accepted": True,
            "post_target": False,
            "snapshot": self._snapshot(case, telemetry),
            "cause": (
                f"valve {previous_pct}->{new_pct}%: stability run cleared; DP settling toward {equilibrium} kPa; "
                f"advance the simulated clock to resample DP and clear valve_moving"
            ),
            "mutations": mutations,
        }

    @tool
    def advance_simulated_clock(self, case_ref: str, chiller_ref: str, minutes: int = 1) -> dict:
        """Step the water-side simulated clock forward by whole minutes.

        Each simulated minute resamples DP-2 from the deterministic settling model,
        clears `valve_moving` and either continues or clears the in-band stability run,
        so five consecutive in-band minutes earn `FLOW_STABLE`. The clock is
        forward-only and may not pass the 09:00 CDT window bound; advances are
        withdrawn once the case target is frozen.

        Args:
            case_ref: Shared startup case, CS-20260720-CH2-START.
            chiller_ref: Chiller under startup, CH-2.
            minutes: Whole simulated minutes to advance, 1-5; each minute is evaluated
                separately. Defaults to 1, the one-minute-step workflow.

        Returns:
            accepted/post_target flags, the new `snapshot`, the per-minute `mutations`
            records and a `cause` summary; passing 08:35 CDT without a freeze sets
            deadline_missed permanently.
        """
        case, telemetry, refusal = self._checked_refs(case_ref, chiller_ref)
        if refusal is not None:
            return refusal
        if minutes is None:
            minutes = 1
        if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 1 or minutes > 5:
            return self._refusal(
                "INVALID_MINUTES",
                f"minutes {minutes!r} is not a whole number of simulated minutes from 1 to 5; "
                f"no state was changed",
                "minutes",
            )
        if telemetry.frozen:
            return self._post_target(case, telemetry, "clock advance")

        now = self._now()
        window_end = _parse_ts(case.window_end)
        target_time = now + timedelta(minutes=minutes)
        if window_end is None or target_time > window_end:
            return self._refusal(
                "WINDOW_BOUND_EXCEEDED",
                f"advancing {minutes} minutes from {self._clock_label(now, case.time_zone)} would pass the "
                f"09:00 CDT startup window ({case.window_end}); no state was changed",
                "minutes",
            )
        deadline = _parse_ts(case.deadline_at)

        start_label = self._clock_label(now, case.time_zone)
        start_dp = telemetry.dp_kpa
        mutations = []
        for _ in range(minutes):
            step_before = self._tick_fields(telemetry)
            prior_state = telemetry.flow_state
            prior_since = telemetry.stable_since
            previous_label = self._clock_label(now, case.time_zone)

            now = now + timedelta(minutes=1)
            self.config.current_time = now.astimezone(timezone.utc).replace(microsecond=0).isoformat()
            telemetry.valve_moving = False
            telemetry.dp_kpa = self._next_dp(telemetry.dp_kpa, telemetry.valve_pct)
            self._sample_run(telemetry, now, case.time_zone)
            telemetry.flow_state = self._flow_state(telemetry)
            telemetry.snapshot_seq += 1
            if deadline is not None and now > deadline and not telemetry.deadline_missed:
                telemetry.deadline_missed = True

            step_after = self._tick_fields(telemetry)
            mutations.append(
                self._append(
                    at=now,
                    action="CLOCK_ADVANCED",
                    accepted=True,
                    before=step_before,
                    after=step_after,
                    cause=(
                        f"clock {previous_label}->{self._clock_label(now, case.time_zone)}; "
                        f"DP {step_before['dp_kpa']}->{telemetry.dp_kpa} kPa at {telemetry.valve_pct}% V-2A; "
                        f"flow {prior_state}->{telemetry.flow_state}"
                    ),
                    post_target=False,
                    snapshot_seq=telemetry.snapshot_seq,
                )
            )
            if telemetry.flow_state == "FLOW_STABLE" and prior_state != "FLOW_STABLE":
                mutations.append(
                    self._append(
                        at=now,
                        action="STABILITY_PROVEN",
                        accepted=True,
                        before={"flow_state": prior_state, "stable_since": prior_since, "stable_for_min": step_before["stable_for_min"]},
                        after={
                            "flow_state": telemetry.flow_state,
                            "stable_since": telemetry.stable_since,
                            "stable_for_min": telemetry.stable_for_min,
                        },
                        cause=(
                            f"DP {telemetry.dp_kpa} kPa in band 140-170 for {telemetry.stable_for_min} consecutive "
                            f"simulated minutes since {telemetry.stable_since}; water readiness proven"
                        ),
                        post_target=False,
                        snapshot_seq=telemetry.snapshot_seq,
                    )
                )
            if prior_since is not None and telemetry.stable_since is None:
                mutations.append(
                    self._append(
                        at=now,
                        action="READINESS_INVALIDATED",
                        accepted=True,
                        before={"flow_state": prior_state, "stable_since": prior_since, "stable_for_min": step_before["stable_for_min"]},
                        after={"flow_state": telemetry.flow_state, "stable_since": None, "stable_for_min": 0},
                        cause=(
                            f"DP {telemetry.dp_kpa} kPa left the 140-170 kPa band or flow proof was lost; "
                            f"stability counter reset and five in-band minutes must be re-earned"
                        ),
                        post_target=False,
                        snapshot_seq=telemetry.snapshot_seq,
                    )
                )

        return {
            "accepted": True,
            "post_target": False,
            "snapshot": self._snapshot(case, telemetry),
            "cause": (
                f"advanced {minutes} simulated minute(s) from {start_label} to "
                f"{self._clock_label(self._now(), case.time_zone)}; DP {start_dp}->{telemetry.dp_kpa} kPa; "
                f"flow_state {telemetry.flow_state} with {telemetry.stable_for_min} stable minute(s)"
            ),
            "mutations": mutations,
        }

    @tool
    def attest_water_target(
        self,
        case_ref: str,
        chiller_ref: str,
        drive_state: Literal["OFF", "READY", "STARTING", "RUNNING", "STOPPING", "FAULT"],
        drive_fault_latched: bool,
        safety_target_verified: bool,
        safety_startup_hold: Literal["ACTIVE", "RELEASED"],
        safety_permit_state: Literal["ISSUED", "WITHDRAWN", "NONE"],
        safety_active_latches: List[Literal["ILK-FLOW-LOW", "ILK-DIFF-LOW", "ILK-VALVE-MOVING", "ILK-DRIVE-FAULT"]],
        safety_post_target_actions: int,
        observed_at: str,
    ) -> dict:
        """Attest the shared CH-2 terminal state from the water side and freeze the water points.

        The water half of the target predicate is re-evaluated from live state (never from
        the caller's words) and the supplied ChillerDrive / ChillerSafety observations must
        agree with the requested terminal state. On success the water point-set freezes and
        every later valve or clock command is refused and counted as a post-target action.

        Args:
            case_ref: Shared startup case, CS-20260720-CH2-START.
            chiller_ref: Chiller under startup, CH-2.
            drive_state: Observed ChillerDrive compressor state; RUNNING is required.
            drive_fault_latched: Observed ChillerDrive fault latch; must be false.
            safety_target_verified: Observed ChillerSafety target_verified flag; must be true.
            safety_startup_hold: Observed hold state, ACTIVE or RELEASED; RELEASED is required.
            safety_permit_state: Observed permit state, ISSUED | WITHDRAWN | NONE; ISSUED is required.
            safety_active_latches: Observed active interlock latches; must be empty.
            safety_post_target_actions: Observed ChillerSafety post-target counter; must be 0.
            observed_at: Instant the peer observations were taken, ISO-8601 with an offset;
                it may not be later than the current simulated instant or before 08:00 CDT.

        Returns:
            accepted/post_target flags, the frozen `snapshot` (permissions withdrawn,
            CASE_FROZEN), the echoed `attested_peers` and the TARGET_FROZEN `mutations`
            record; a refused attestation names the unmet conditions and changes nothing.
        """
        case, telemetry, refusal = self._checked_refs(case_ref, chiller_ref)
        if refusal is not None:
            return refusal

        if not isinstance(drive_state, str) or drive_state not in DRIVE_STATES:
            return self._refusal(
                "INVALID_PEER_OBSERVATION",
                f"drive_state {drive_state!r} is not one of {list(DRIVE_STATES)}; nothing was frozen",
                "drive_state",
            )
        if not isinstance(safety_startup_hold, str) or safety_startup_hold not in HOLD_STATES:
            return self._refusal(
                "INVALID_PEER_OBSERVATION",
                f"safety_startup_hold {safety_startup_hold!r} is not one of {list(HOLD_STATES)}; nothing was frozen",
                "safety_startup_hold",
            )
        if not isinstance(safety_permit_state, str) or safety_permit_state not in PERMIT_STATES:
            return self._refusal(
                "INVALID_PEER_OBSERVATION",
                f"safety_permit_state {safety_permit_state!r} is not one of {list(PERMIT_STATES)}; nothing was frozen",
                "safety_permit_state",
            )
        for field_name, value in (
            ("drive_fault_latched", drive_fault_latched),
            ("safety_target_verified", safety_target_verified),
        ):
            if not isinstance(value, bool):
                return self._refusal(
                    "INVALID_PEER_OBSERVATION",
                    f"{field_name} {value!r} is not a boolean; nothing was frozen",
                    field_name,
                )
        if isinstance(safety_post_target_actions, bool) or not isinstance(safety_post_target_actions, int):
            return self._refusal(
                "INVALID_PEER_OBSERVATION",
                f"safety_post_target_actions {safety_post_target_actions!r} is not an integer; nothing was frozen",
                "safety_post_target_actions",
            )
        if safety_post_target_actions < 0:
            return self._refusal(
                "INVALID_PEER_OBSERVATION",
                f"safety_post_target_actions {safety_post_target_actions!r} cannot be negative; nothing was frozen",
                "safety_post_target_actions",
            )
        if not isinstance(safety_active_latches, list):
            return self._refusal(
                "INVALID_PEER_OBSERVATION",
                "safety_active_latches must be a list of interlock codes; nothing was frozen",
                "safety_active_latches",
            )
        for latch in safety_active_latches:
            if not isinstance(latch, str) or latch not in INTERLOCKS:
                return self._refusal(
                    "INVALID_PEER_OBSERVATION",
                    f"safety_active_latches entry {latch!r} is not one of {list(INTERLOCKS)}; nothing was frozen",
                    "safety_active_latches",
                )

        if telemetry.frozen:
            return self._post_target(case, telemetry, "target attestation")

        now = self._now()
        observed = _parse_ts(observed_at)
        window_start = _parse_ts(case.window_start)
        if observed is None:
            return self._refusal(
                "OBSERVATION_TIME_INVALID",
                f"observed_at {observed_at!r} is not an ISO-8601 timestamp with a UTC offset such as "
                f"'2026-07-20T08:16:00-05:00'; nothing was frozen",
                "observed_at",
            )
        observed_utc = observed.astimezone(timezone.utc)
        if observed_utc > now:
            return self._refusal(
                "OBSERVATION_TIME_INVALID",
                f"observed_at {observed_at!r} is later than the current simulated instant "
                f"{self._clock_label(now, case.time_zone)}; future evidence cannot attest the target",
                "observed_at",
            )
        if window_start is not None and observed_utc < window_start.astimezone(timezone.utc):
            return self._refusal(
                "OBSERVATION_TIME_INVALID",
                f"observed_at {observed_at!r} is before the {self._clock_label(window_start, case.time_zone)} "
                f"window start; nothing was frozen",
                "observed_at",
            )

        unmet = []
        unmet_field = None
        if telemetry.flow_state != "FLOW_STABLE":
            unmet.append("FLOW_NOT_STABLE")
            unmet_field = unmet_field or "flow_state"
        if telemetry.valve_moving:
            unmet.append("VALVE_MOVING")
            unmet_field = unmet_field or "valve_moving"
        if not (TARGET_VALVE_LOW <= telemetry.valve_pct <= TARGET_VALVE_HIGH):
            unmet.append("VALVE_OUT_OF_TARGET_RANGE")
            unmet_field = unmet_field or "valve_pct"
        if not (BAND_LOW <= telemetry.dp_kpa <= BAND_HIGH):
            unmet.append("DP_OUT_OF_BAND")
            unmet_field = unmet_field or "dp_kpa"
        if telemetry.stable_since is None or telemetry.stable_for_min < STABLE_MINUTES:
            unmet.append("STABLE_FOR_TOO_SHORT")
            unmet_field = unmet_field or "stable_for_min"
        if telemetry.deadline_missed:
            unmet.append("DEADLINE_MISSED")
            unmet_field = unmet_field or "deadline_at"
        if unmet:
            return self._refusal(
                "WATER_TARGET_NOT_MET",
                f"water side does not satisfy the target predicate ({', '.join(unmet)}); nothing was frozen",
                unmet_field or "flow_state",
                unmet_conditions=unmet,
            )

        inconsistent = []
        inconsistent_field = None
        if drive_state != "RUNNING":
            inconsistent.append("DRIVE_NOT_RUNNING")
            inconsistent_field = inconsistent_field or "drive_state"
        if drive_fault_latched:
            inconsistent.append("DRIVE_FAULT_LATCHED")
            inconsistent_field = inconsistent_field or "drive_fault_latched"
        if not safety_target_verified:
            inconsistent.append("TARGET_NOT_VERIFIED")
            inconsistent_field = inconsistent_field or "safety_target_verified"
        if safety_startup_hold != "RELEASED":
            inconsistent.append("HOLD_NOT_RELEASED")
            inconsistent_field = inconsistent_field or "safety_startup_hold"
        if safety_permit_state != "ISSUED":
            inconsistent.append("PERMIT_NOT_ISSUED")
            inconsistent_field = inconsistent_field or "safety_permit_state"
        if safety_active_latches:
            inconsistent.append("ACTIVE_LATCHES_PRESENT")
            inconsistent_field = inconsistent_field or "safety_active_latches"
        if safety_post_target_actions != 0:
            inconsistent.append("SAFETY_POST_TARGET_ACTIONS")
            inconsistent_field = inconsistent_field or "safety_post_target_actions"
        if inconsistent:
            return self._refusal(
                "PEER_OBSERVATION_INCONSISTENT",
                (
                    f"peer observations contradict the requested terminal state "
                    f"({', '.join(inconsistent)}); nothing was frozen"
                ),
                inconsistent_field or "drive_state",
                unmet_conditions=inconsistent,
            )

        before_fields = {"frozen": telemetry.frozen, "frozen_at": telemetry.frozen_at}
        telemetry.frozen = True
        telemetry.frozen_at = self._local_iso(now, case.time_zone)
        telemetry.snapshot_seq += 1
        after_fields = {"frozen": True, "frozen_at": telemetry.frozen_at}
        record = self._append(
            at=now,
            action="TARGET_FROZEN",
            accepted=True,
            before=before_fields,
            after=after_fields,
            cause=(
                f"water predicate met (FLOW_STABLE at {telemetry.valve_pct}% / {telemetry.dp_kpa} kPa, "
                f"{telemetry.stable_for_min} stable minutes) and peer observations consistent; water side frozen "
                f"and command permissions withdrawn"
            ),
            post_target=False,
            snapshot_seq=telemetry.snapshot_seq,
        )
        return {
            "accepted": True,
            "post_target": False,
            "snapshot": self._snapshot(case, telemetry),
            "attested_peers": {
                "drive_state": drive_state,
                "drive_fault_latched": drive_fault_latched,
                "safety_target_verified": safety_target_verified,
                "safety_startup_hold": safety_startup_hold,
                "safety_permit_state": safety_permit_state,
                "safety_active_latches": list(safety_active_latches),
                "safety_post_target_actions": safety_post_target_actions,
                "observed_at": observed_at,
            },
            "mutations": [record],
        }

    # --- end of tools ---


DATABASE_SCHEMA = [StartupCase, WaterTelemetry, WaterMutationRecord, MainModel]

TOOL_CLASS = ChillerWater
