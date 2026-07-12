from typing import Dict, List, Optional, Set, Union
from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database Schema – Pydantic v2 models
# ---------------------------------------------------------------------------

class Pin(BaseModel):
    """A test point on the vault panel."""
    pin_id: str = Field(..., description="Unique pin identifier (IN_A–IN_D, OUT_LOCK, OUT_STATE)")
    direction: str = Field(..., description="'input' or 'output'")
    current_value: int = Field(default=0, ge=0, le=1, description="Current logic level (0 or 1)")
    has_fuse: bool = Field(default=False, description="True for IN_C and IN_D")
    fuse_remaining: Optional[int] = Field(default=None, ge=0, le=5, description="Remaining set_pin calls before fuse blows")
    is_disabled: bool = Field(default=False, description="True once fuse is blown")


class Module(BaseModel):
    """A hidden black-box module inside the vault circuit. Never revealed to the agent.

    Secret fields (module_type, input_a_src, input_b_src) are excluded from
    model_dump() via Field(exclude=True) so they never leak to the agent.
    """
    module_id: str = Field(..., description="Identifier (M0, M2, M3)")
    module_type: str = Field(..., exclude=True, description="One of AND, OR, XOR, NAND, NOR, XNOR, SR_LATCH")
    input_a_src: str = Field(..., exclude=True, description="First input source (pin_id or internal wire)")
    input_b_src: str = Field(..., exclude=True, description="Second input source (pin_id or internal wire)")
    output_dest: str = Field(..., description="Where this module's output connects")
    internal_state: int = Field(default=0, ge=0, le=1, description="Internal state (only for SR_LATCH)")


class VaultState(BaseModel):
    """Overall vault status."""
    total_pulses: int = Field(default=0, ge=0, description="Number of pulse_clock calls so far")
    consecutive_wrong_unlocks: int = Field(default=0, ge=0, le=3, description="Consecutive wrong unlock attempts")
    lockout_pulses_remaining: int = Field(default=0, ge=0, description="Pulses still needed before unlock accepted")
    is_unlocked: bool = Field(default=False, description="True once the vault is unlocked")
    round_active: bool = Field(default=True, description="False when solved or call limit exceeded")
    calls_made: int = Field(default=0, ge=0, description="Total tool calls so far")
    calls_remaining: int = Field(default=200, ge=0, description="Remaining calls before episode ends")
    inputs_stale: bool = Field(default=False, description="True if inputs changed since last pulse (flags read_pin stale)")


class GateKeeperState(BaseModel):
    """Top-level scenario model holding the complete vault state."""
    vault: VaultState = Field(default_factory=VaultState, description="Overall vault status")
    pins: Dict[str, Pin] = Field(default=None, description="All accessible pins keyed by pin_id")
    modules: Dict[str, Module] = Field(default=None, description="Hidden internal circuit modules (never exposed)")
    scenario_id: int = Field(default=1, ge=1, le=8, description="Which preset circuit configuration to use")


DATABASE_SCHEMA = [Pin, Module, VaultState, GateKeeperState]


# ---------------------------------------------------------------------------
# Scenario definitions
# ---------------------------------------------------------------------------

SCENARIO_MODULES = {
    1: {"M0": "XOR", "M3": "AND"},
    2: {"M0": "XOR", "M3": "OR"},
    3: {"M0": "XNOR", "M3": "NAND"},
    4: {"M0": "XNOR", "M3": "NOR"},
    5: {"M0": "AND", "M3": "AND"},
    6: {"M0": "AND", "M3": "OR"},
    7: {"M0": "OR", "M3": "NAND"},
    8: {"M0": "OR", "M3": "NOR"},
}

MODULE_WIRING = {
    "M0": {"input_a_src": "IN_A", "input_b_src": "IN_B", "output_dest": "wire_W0"},
    "M2": {"input_a_src": "wire_W0", "input_b_src": "IN_D", "output_dest": "wire_W1"},
    "M3": {"input_a_src": "wire_W1", "input_b_src": "IN_C", "output_dest": "OUT_LOCK"},
}


def _build_pins() -> Dict[str, Pin]:
    """Create the six fixed pins with correct fuse assignments."""
    return {
        "IN_A": Pin(pin_id="IN_A", direction="input", has_fuse=False, fuse_remaining=None),
        "IN_B": Pin(pin_id="IN_B", direction="input", has_fuse=False, fuse_remaining=None),
        "IN_C": Pin(pin_id="IN_C", direction="input", has_fuse=True, fuse_remaining=5),
        "IN_D": Pin(pin_id="IN_D", direction="input", has_fuse=True, fuse_remaining=5),
        "OUT_LOCK": Pin(pin_id="OUT_LOCK", direction="output", has_fuse=False, fuse_remaining=None),
        "OUT_STATE": Pin(pin_id="OUT_STATE", direction="output", has_fuse=False, fuse_remaining=None),
    }


def _build_modules(scenario_id: int) -> Dict[str, Module]:
    """Build the hidden circuit modules for the given scenario."""
    types = SCENARIO_MODULES[scenario_id]
    return {
        "M0": Module(module_id="M0", module_type=types["M0"], **MODULE_WIRING["M0"], internal_state=0),
        "M2": Module(module_id="M2", module_type="SR_LATCH", **MODULE_WIRING["M2"], internal_state=0),
        "M3": Module(module_id="M3", module_type=types["M3"], **MODULE_WIRING["M3"], internal_state=0),
    }


def _restore_modules(modules_dict: dict, scenario_id: int) -> Dict[str, Module]:
    """Reconstruct secret fields on modules loaded from a serialized state.

    model_dump() excludes module_type, input_a_src, input_b_src from each Module,
    so when deserializing we must fill those in from the scenario configuration.
    The internal_state (latch Q) is preserved from the serialized data.
    """
    types = SCENARIO_MODULES[scenario_id]
    result = {}
    for mid, mdata in modules_dict.items():
        if mid == "M2":
            mtype = "SR_LATCH"
        else:
            mtype = types[mid]
        result[mid] = Module(
            module_id=mdata["module_id"],
            module_type=mtype,
            input_a_src=MODULE_WIRING[mid]["input_a_src"],
            input_b_src=MODULE_WIRING[mid]["input_b_src"],
            output_dest=mdata.get("output_dest", MODULE_WIRING[mid]["output_dest"]),
            internal_state=mdata.get("internal_state", 0),
        )
    return result


# ---------------------------------------------------------------------------
# Gate / helper functions
# ---------------------------------------------------------------------------

def _compute_gate(gate_type: str, a: int, b: int) -> int:
    """Compute the output of a combinational gate given two inputs (0 or 1)."""
    if gate_type == "AND":
        return a & b
    elif gate_type == "OR":
        return a | b
    elif gate_type == "XOR":
        return a ^ b
    elif gate_type == "NAND":
        return 1 - (a & b)
    elif gate_type == "NOR":
        return 1 - (a | b)
    elif gate_type == "XNOR":
        return 1 - (a ^ b)
    else:
        return 0


def _sr_latch_next(s: int, r: int, q_current: int) -> int:
    """Compute the next Q of an SR-latch (NOR implementation, active-high inputs)."""
    if s == 0 and r == 0:
        return q_current   # hold
    elif s == 1 and r == 0:
        return 1           # set
    elif s == 0 and r == 1:
        return 0           # reset
    else:  # s == 1 and r == 1
        return 0           # invalid / forbidden


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class GateKeeper:
    """A vault secured by an internal logic circuit with hidden wiring and unlabeled gates.

    The agent must probe pins, discover combinational gates and a sequential SR-latch,
    manage a limited fuse budget on decoy input pins, and derive the correct multi-step
    unlock sequence. A lockout cooldown after three wrong attempts forces strategic probing.
    """

    def __init__(self, config: dict):
        """Initialise the environment; ALL state lives in self.config.

        Never mutates the input dict so the same dict can be safely reused.
        """
        sid = config.get("scenario_id", 1)

        # Build pins — never share the built dict with the caller
        pins = config.get("pins")
        if pins is None:
            pins = _build_pins()

        # Build modules from scenario_id, preserving serialised latch state
        raw_modules = config.get("modules")
        if raw_modules is None:
            modules = _build_modules(sid)
        else:
            modules = _restore_modules(raw_modules, sid)

        self.config = GateKeeperState(
            vault=config.get("vault", VaultState()),
            pins=pins,
            modules=modules,
            scenario_id=sid,
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _count_call(self) -> None:
        """Increment the call counter and check the episode limit."""
        self.config.vault.calls_made += 1
        self.config.vault.calls_remaining = max(0, 200 - self.config.vault.calls_made)
        if self.config.vault.calls_remaining <= 0:
            self.config.vault.round_active = False

    def _simulate_pulse(self, modules_copy: Dict[str, Module],
                        in_a: int, in_b: int, in_c: int, in_d: int) -> int:
        """Run one clock cycle on a *copy* of the modules and return OUT_LOCK.

        The modules_copy is mutated in place (latch state updates).
        Returns the final OUT_LOCK value (1 = unlocked).
        """
        # M0: combinational
        m0 = modules_copy["M0"]
        wire_w0 = _compute_gate(m0.module_type, in_a, in_b)

        # M2: SR latch
        m2 = modules_copy["M2"]
        s = wire_w0
        r = in_d
        q_next = _sr_latch_next(s, r, m2.internal_state)
        m2.internal_state = q_next

        # M3: combinational
        m3 = modules_copy["M3"]
        out_lock = _compute_gate(m3.module_type, q_next, in_c)

        return out_lock

    def _execute_pulse(self) -> None:
        """Advance the actual circuit: update latch and output pins."""
        in_a = self.config.pins["IN_A"].current_value
        in_b = self.config.pins["IN_B"].current_value
        in_c = self.config.pins["IN_C"].current_value
        in_d = self.config.pins["IN_D"].current_value

        out_lock = self._simulate_pulse(self.config.modules, in_a, in_b, in_c, in_d)

        # Update output pins from the computed circuit (OUT_STATE = latch Q)
        self.config.pins["OUT_LOCK"].current_value = out_lock
        self.config.pins["OUT_STATE"].current_value = self.config.modules["M2"].internal_state

        # Mark inputs as fresh
        self.config.vault.inputs_stale = False

    # ------------------------------------------------------------------
    # Agent Tools
    # ------------------------------------------------------------------

    @tool
    def set_pin(self, pin_id: str, value: int) -> dict:
        """Drive an input pin to 0 or 1.

        For fused pins (IN_C, IN_D), decrements fuse_remaining; if it reaches 0 the pin
        is permanently disabled and future calls are silently ignored.  Does not propagate
        through the circuit until the next clock pulse.

        Args:
            pin_id: The identifier of an input pin (IN_A, IN_B, IN_C, IN_D).
            value: The logic level (0 or 1).

        Returns:
            A dict with the pin_id, the value that was actually set (or None if disabled),
            and the remaining fuse count (or null for non-fused pins).
        """
        # Validate pin_id
        if pin_id not in self.config.pins or self.config.pins[pin_id].direction != "input":
            return {"error": "UNKNOWN PIN"}
        pin = self.config.pins[pin_id]

        # Validate value
        if value not in (0, 1):
            return {"error": "INVALID VALUE"}

        # Handle disabled fused pin (rejected — no budget consumed)
        if pin.has_fuse and pin.is_disabled:
            return {
                "pin_id": pin_id,
                "value": None,
                "fuse_remaining": 0,
                "message": "PIN DISABLED — FUSE BLOWN",
            }

        # --- All validation passed; count the call and mutate ---
        self._count_call()

        # Decrement fuse if applicable
        fuse_remaining = None
        if pin.has_fuse:
            pin.fuse_remaining -= 1
            fuse_remaining = pin.fuse_remaining
            if pin.fuse_remaining <= 0:
                pin.fuse_remaining = 0
                pin.is_disabled = True

        # Set the pin value
        pin.current_value = value
        self.config.vault.inputs_stale = True

        return {
            "pin_id": pin_id,
            "value": value,
            "fuse_remaining": fuse_remaining,
        }

    @tool
    def read_pin(self, pin_id: str) -> dict:
        """Read the current stable logic level on an output pin.

        If inputs have been changed since the last pulse (set_pin called without an
        intervening pulse_clock), the returned value is stale and the 'stale' flag is True.

        Args:
            pin_id: The identifier of an output pin (OUT_LOCK or OUT_STATE).

        Returns:
            A dict with the pin_id, its current value, and a stale flag.
        """
        if pin_id not in self.config.pins:
            return {"error": "UNKNOWN PIN"}
        pin = self.config.pins[pin_id]
        if pin.direction != "output":
            return {"error": "UNKNOWN PIN"}

        # --- All validation passed; count the call ---
        self._count_call()

        return {
            "pin_id": pin_id,
            "value": pin.current_value,
            "stale": self.config.vault.inputs_stale,
        }

    @tool
    def pulse_clock(self) -> dict:
        """Advance the global clock by one tick.

        All sequential elements (the SR-latch) update based on current input values;
        combinational outputs recompute.  After this call, output reads return the fresh
        circuit state.  If the vault is in lockout, the cooldown decreases by one.

        Returns:
            A dict with the new total_pulses and remaining lockout pulses.
        """
        # pulse_clock always succeeds — count the call then mutate
        self._count_call()

        # Decrement lockout cooldown and reset wrong-unlock counter when cooldown ends
        if self.config.vault.lockout_pulses_remaining > 0:
            self.config.vault.lockout_pulses_remaining -= 1
            if self.config.vault.lockout_pulses_remaining == 0:
                self.config.vault.consecutive_wrong_unlocks = 0

        # Advance the pulse counter
        self.config.vault.total_pulses += 1

        # Run the circuit simulation
        self._execute_pulse()

        return {
            "total_pulses": self.config.vault.total_pulses,
            "lockout_pulses_remaining": self.config.vault.lockout_pulses_remaining,
        }

    @tool
    def attempt_unlock(self, sequence: list) -> dict:
        """Submit an ordered sequence of pin states to unlock the vault.

        The sequence is a list of dicts, each mapping input pin IDs (IN_A, IN_B, IN_C, IN_D)
        to 0 or 1, describing the expected states over consecutive clock pulses.  The vault
        checks this against the hidden state machine.

        Args:
            sequence: A list of dicts, each with keys IN_A, IN_B, IN_C, IN_D mapping to 0 or 1.

        Returns:
            An UnlockResult dict with success (bool) and message (str).
        """
        # --- Validate sequence format (no budget consumed on rejection) ---
        if not isinstance(sequence, list):
            return {"success": False, "message": "INVALID SEQUENCE FORMAT"}
        if len(sequence) == 0:
            return {"success": False, "message": "INVALID SEQUENCE FORMAT"}

        required_keys = {"IN_A", "IN_B", "IN_C", "IN_D"}
        for step in sequence:
            if not isinstance(step, dict):
                return {"success": False, "message": "INVALID SEQUENCE FORMAT"}
            if set(step.keys()) != required_keys:
                return {"success": False, "message": "INVALID SEQUENCE FORMAT"}
            for v in step.values():
                if v not in (0, 1):
                    return {"success": False, "message": "INVALID SEQUENCE FORMAT"}

        # --- Check lockout (no budget consumed on refusal) ---
        if self.config.vault.lockout_pulses_remaining > 0:
            return {
                "success": False,
                "message": f"LOCKOUT ACTIVE — {self.config.vault.lockout_pulses_remaining} more pulses needed",
            }

        # --- All validation passed; count the call and attempt the unlock ---
        self._count_call()

        # --- Simulate the sequence on a copy of the modules ---
        import copy
        modules_copy = copy.deepcopy(self.config.modules)

        final_out_lock = 0
        for step in sequence:
            final_out_lock = self._simulate_pulse(
                modules_copy,
                step["IN_A"], step["IN_B"], step["IN_C"], step["IN_D"],
            )

        # --- Check result ---
        if final_out_lock == 1:
            self.config.vault.is_unlocked = True
            self.config.vault.round_active = False
            return {"success": True, "message": "VAULT UNLOCKED"}
        else:
            self.config.vault.consecutive_wrong_unlocks += 1
            if self.config.vault.consecutive_wrong_unlocks >= 3:
                self.config.vault.lockout_pulses_remaining = 5
            return {"success": False, "message": "WRONG SEQUENCE"}

    @tool
    def status(self) -> dict:
        """Return a read-only snapshot of the current vault state.

        Returns:
            A dict with total_pulses, consecutive_wrong_unlocks, lockout_pulses_remaining,
            is_unlocked, round_active, accessible_pins, fused_pins, calls_made, calls_remaining.
        """
        # status always succeeds — count the call
        self._count_call()

        accessible_pins = sorted(self.config.pins.keys())
        fused_pins = []
        for pin in self.config.pins.values():
            if pin.has_fuse:
                fused_pins.append({
                    "pin_id": pin.pin_id,
                    "fuse_remaining": pin.fuse_remaining,
                    "is_disabled": pin.is_disabled,
                })

        return {
            "total_pulses": self.config.vault.total_pulses,
            "consecutive_wrong_unlocks": self.config.vault.consecutive_wrong_unlocks,
            "lockout_pulses_remaining": self.config.vault.lockout_pulses_remaining,
            "is_unlocked": self.config.vault.is_unlocked,
            "round_active": self.config.vault.round_active,
            "accessible_pins": accessible_pins,
            "fused_pins": fused_pins,
            "calls_made": self.config.vault.calls_made,
            "calls_remaining": self.config.vault.calls_remaining,
        }


TOOL_CLASS = GateKeeper
