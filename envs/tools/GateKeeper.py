"""
GateKeeper — A digital logic vault environment.

The agent probes hidden combinational gates and an SR-latch through accessible
pins, manages a limited fuse budget, and derives the correct unlock sequence.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any, Tuple

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class Pin(BaseModel):
    """A test point on the vault panel — either an input (driveable) or output (readable)."""
    pin_id: str = Field(..., description="Unique identifier: IN_A/IN_B/IN_C/IN_D/OUT_STATE/OUT_LOCK")
    direction: str = Field(..., description="'input' if the agent can drive this pin; 'output' if read-only")
    current_value: int = Field(default=0, ge=0, le=1, description="Current logic level (0 or 1)")
    has_fuse: bool = Field(default=False, description="True for IN_C and IN_D; False otherwise")
    fuse_remaining: Optional[int] = Field(default=None, ge=0, le=5,
                                          description="set_pin calls remaining before fuse blows (only has_fuse pins)")
    is_disabled: bool = Field(default=False, description="True once fuse_remaining hits 0; set_pin is silently ignored")
    last_set_pulse: int = Field(default=0, ge=0, description="Pulse count when this pin was last set")


class Module(BaseModel):
    """A hidden black-box module inside the circuit — NEVER returned to the agent."""
    module_id: str = Field(..., description="Identifier: M0, M2, M3")
    module_type: str = Field(..., description="Hidden internal function: AND/OR/XOR/NAND/NOR/XNOR/SR_LATCH")
    input_a_src: str = Field(..., description="First input source (pin_id or internal wire)")
    input_b_src: str = Field(..., description="Second input source (pin_id or internal wire)")
    output_dest: str = Field(..., description="Where this module's output connects")
    internal_state: int = Field(default=0, ge=0, le=1, description="Only meaningful for SR_LATCH: stored Q value")


class VaultState(BaseModel):
    """Top-level scenario model holding the complete vault state."""
    # --- Pin inventory ---
    pins: Dict[str, Pin] = Field(default={
        "IN_A": Pin(pin_id="IN_A", direction="input", has_fuse=False),
        "IN_B": Pin(pin_id="IN_B", direction="input", has_fuse=False),
        "IN_C": Pin(pin_id="IN_C", direction="input", has_fuse=True, fuse_remaining=5),
        "IN_D": Pin(pin_id="IN_D", direction="input", has_fuse=True, fuse_remaining=5),
        "OUT_STATE": Pin(pin_id="OUT_STATE", direction="output"),
        "OUT_LOCK": Pin(pin_id="OUT_LOCK", direction="output"),
    }, description="All accessible panel pins, keyed by pin_id")

    # --- Hidden circuit modules (never exposed to agent) ---
    modules: Dict[str, Module] = Field(default={
        "M0": Module(module_id="M0", module_type="XOR",
                     input_a_src="IN_A", input_b_src="IN_B", output_dest="wire_S"),
        "M2": Module(module_id="M2", module_type="SR_LATCH",
                     input_a_src="wire_S", input_b_src="IN_D", output_dest="wire_Q"),
        "M3": Module(module_id="M3", module_type="AND",
                     input_a_src="wire_Q", input_b_src="IN_C", output_dest="OUT_LOCK"),
    }, description="Internal black-box modules (hidden from agent)")

    # --- Internal wires (computed on each pulse) ---
    wire_S: int = Field(default=0, ge=0, le=1, description="M0 output = gate(IN_A, IN_B) — latch Set input")
    wire_Q: int = Field(default=0, ge=0, le=1, description="SR-latch Q output — also maps to OUT_STATE")

    # --- Vault lifecycle ---
    total_pulses: int = Field(default=0, ge=0, description="Total pulse_clock calls made so far")
    consecutive_wrong_unlocks: int = Field(default=0, ge=0, le=3,
                                           description="Successive wrong attempt_unlock calls")
    lockout_pulses_remaining: int = Field(default=0, ge=0,
                                          description="Pulse_clock calls still required before unlock accepted")
    is_unlocked: bool = Field(default=False, description="True once the correct unlock sequence is submitted")
    round_active: bool = Field(default=True, description="False once unlocked or call limit exceeded")
    calls_remaining: int = Field(default=200, ge=0, description="Tool calls left before episode ends")

    # --- Stale-data tracking ---
    inputs_changed_since_last_pulse: bool = Field(default=False,
                                                  description="True if set_pin was called since the last pulse_clock")
    last_pulse_outputs: Dict[str, int] = Field(default={"OUT_STATE": 0, "OUT_LOCK": 0},
                                                description="Output values from the most recent pulse")

    # --- Scenario configuration (determines gate types and correct unlock sequence) ---
    scenario: int = Field(default=1, ge=1, le=8, description="Which of 8 preset circuit configs to use")

    # --- Correct unlock sequence (determined by scenario) ---
    correct_unlock_sequence: List[Dict[str, int]] = Field(default=[
        {"IN_A": 1, "IN_B": 0, "IN_C": 0, "IN_D": 0},
        {"IN_A": 0, "IN_B": 0, "IN_C": 1, "IN_D": 0},
    ], description="The known-correct sequence for the current scenario")


# ---------------------------------------------------------------------------
# Scenario configuration table
# ---------------------------------------------------------------------------
# (M0_type, M3_type, correct_sequence)
SCENARIO_TABLE: Dict[int, Tuple[str, str, List[Dict[str, int]]]] = {
    1: ("XOR", "AND", [
        {"IN_A": 1, "IN_B": 0, "IN_C": 0, "IN_D": 0},
        {"IN_A": 0, "IN_B": 0, "IN_C": 1, "IN_D": 0},
    ]),
    2: ("XOR", "OR", [
        {"IN_A": 1, "IN_B": 0, "IN_C": 0, "IN_D": 0},
        {"IN_A": 0, "IN_B": 0, "IN_C": 1, "IN_D": 0},
    ]),
    3: ("XNOR", "NAND", [
        {"IN_A": 1, "IN_B": 1, "IN_C": 0, "IN_D": 0},
        {"IN_A": 0, "IN_B": 0, "IN_C": 1, "IN_D": 0},
    ]),
    4: ("XNOR", "NOR", [
        {"IN_A": 1, "IN_B": 1, "IN_C": 0, "IN_D": 0},
        {"IN_A": 0, "IN_B": 0, "IN_C": 1, "IN_D": 0},
    ]),
    5: ("AND", "AND", [
        {"IN_A": 1, "IN_B": 1, "IN_C": 0, "IN_D": 0},
        {"IN_A": 0, "IN_B": 0, "IN_C": 1, "IN_D": 0},
    ]),
    6: ("AND", "OR", [
        {"IN_A": 1, "IN_B": 1, "IN_C": 0, "IN_D": 0},
        {"IN_A": 0, "IN_B": 0, "IN_C": 1, "IN_D": 0},
    ]),
    7: ("OR", "NAND", [
        {"IN_A": 1, "IN_B": 0, "IN_C": 0, "IN_D": 0},
        {"IN_A": 0, "IN_B": 0, "IN_C": 1, "IN_D": 0},
    ]),
    8: ("OR", "NOR", [
        {"IN_A": 1, "IN_B": 0, "IN_C": 0, "IN_D": 0},
        {"IN_A": 0, "IN_B": 0, "IN_C": 1, "IN_D": 0},
    ]),
}

DATABASE_SCHEMA = [Pin, Module, VaultState]


# ---------------------------------------------------------------------------
# Combinational gate helpers
# ---------------------------------------------------------------------------

def _compute_gate(gate_type: str, a: int, b: int) -> int:
    """Compute the output of a combinational gate."""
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
        raise ValueError(f"Unknown gate type: {gate_type}")


def _compute_sr_latch(S: int, R: int, current_Q: int) -> int:
    """Compute the next Q value for an SR-latch (NOR implementation, active-high)."""
    if S == 0 and R == 0:
        return current_Q  # hold
    elif S == 1 and R == 0:
        return 1  # set
    elif S == 0 and R == 1:
        return 0  # reset
    else:  # S == 1 and R == 1 — forbidden
        return 0  # invalid, outputs both 0


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class GateKeeper:
    """A digital logic vault environment.

    The agent drives input pins, pulses the clock, reads output pins, and
    attempts to unlock the vault by submitting the correct multi-step sequence.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        # Apply scenario configuration if provided
        scenario = config.get("scenario", 1)
        if scenario in SCENARIO_TABLE:
            m0_type, m3_type, correct_seq = SCENARIO_TABLE[scenario]
            # Ensure the config has the correct modules and sequence for the scenario
            config.setdefault("modules", {})
            if "M0" not in config["modules"]:
                config["modules"]["M0"] = {
                    "module_id": "M0",
                    "module_type": m0_type,
                    "input_a_src": "IN_A",
                    "input_b_src": "IN_B",
                    "output_dest": "wire_S",
                    "internal_state": 0,
                }
            if "M2" not in config["modules"]:
                config["modules"]["M2"] = {
                    "module_id": "M2",
                    "module_type": "SR_LATCH",
                    "input_a_src": "wire_S",
                    "input_b_src": "IN_D",
                    "output_dest": "wire_Q",
                    "internal_state": 0,
                }
            if "M3" not in config["modules"]:
                config["modules"]["M3"] = {
                    "module_id": "M3",
                    "module_type": m3_type,
                    "input_a_src": "wire_Q",
                    "input_b_src": "IN_C",
                    "output_dest": "OUT_LOCK",
                    "internal_state": 0,
                }
            config.setdefault("correct_unlock_sequence", correct_seq)
            config.setdefault("scenario", scenario)
        else:
            # If scenario not in table, use scenario 1 defaults
            config.setdefault("scenario", 1)

        self.config = VaultState(**config)
        # Recompute initial outputs
        self._recompute_outputs()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_pin(self, pin_id: str) -> Optional[Pin]:
        """Look up a pin by ID; return None if unknown."""
        return self.config.pins.get(pin_id, None)

    def _get_module(self, module_id: str) -> Optional[Module]:
        """Look up a module by ID; return None if unknown."""
        return self.config.modules.get(module_id, None)

    def _get_input_value(self, src: str) -> int:
        """Resolve a source string to a logic value (0 or 1)."""
        # Check if it's a pin reference
        if src in self.config.pins:
            return self.config.pins[src].current_value
        # Check if it's an internal wire reference
        wire_name = src
        if wire_name == "wire_S":
            return self.config.wire_S
        elif wire_name == "wire_Q":
            return self.config.wire_Q
        return 0

    def _get_module_output(self, mod: Module) -> int:
        """Compute the output of a module given current inputs."""
        a_val = self._get_input_value(mod.input_a_src)
        b_val = self._get_input_value(mod.input_b_src)

        if mod.module_type == "SR_LATCH":
            return _compute_sr_latch(a_val, b_val, mod.internal_state)
        else:
            return _compute_gate(mod.module_type, a_val, b_val)

    def _recompute_outputs(self):
        """Recompute all internal wires and output pins after a clock pulse (or at init)."""
        # M0: combinational gate
        m0 = self._get_module("M0")
        if m0:
            a_val = self._get_input_value(m0.input_a_src)
            b_val = self._get_input_value(m0.input_b_src)
            self.config.wire_S = _compute_gate(m0.module_type, a_val, b_val)

        # M2: SR-latch (updates on pulse)
        m2 = self._get_module("M2")
        if m2:
            S = self.config.wire_S
            R_val = self._get_input_value(m2.input_b_src)
            new_Q = _compute_sr_latch(S, R_val, m2.internal_state)
            m2.internal_state = new_Q
            self.config.wire_Q = new_Q

        # M3: combinational gate producing OUT_LOCK
        m3 = self._get_module("M3")
        if m3:
            a_val = self._get_input_value(m3.input_a_src)  # wire_Q
            b_val = self._get_input_value(m3.input_b_src)  # IN_C
            out_lock = _compute_gate(m3.module_type, a_val, b_val)
            self.config.pins["OUT_LOCK"].current_value = out_lock

        # OUT_STATE = wire_Q
        self.config.pins["OUT_STATE"].current_value = self.config.wire_Q

        # Cache the current output values
        self.config.last_pulse_outputs = {
            "OUT_STATE": self.config.pins["OUT_STATE"].current_value,
            "OUT_LOCK": self.config.pins["OUT_LOCK"].current_value,
        }
        self.config.inputs_changed_since_last_pulse = False

    def _consume_call(self) -> bool:
        """Decrement calls_remaining; return True if still active."""
        if self.config.calls_remaining <= 0:
            self.config.round_active = False
            return False
        self.config.calls_remaining -= 1
        if self.config.calls_remaining <= 0:
            self.config.round_active = False
        return True

    def _validate_sequence_format(self, sequence: Any) -> Optional[str]:
        """Validate the format of an unlock sequence. Returns error message or None."""
        if not isinstance(sequence, list):
            return "INVALID SEQUENCE FORMAT"
        if len(sequence) == 0:
            return "INVALID SEQUENCE FORMAT"
        required_pins = {"IN_A", "IN_B", "IN_C", "IN_D"}
        for step_idx, step in enumerate(sequence):
            if not isinstance(step, dict):
                return "INVALID SEQUENCE FORMAT"
            if set(step.keys()) != required_pins:
                return "INVALID SEQUENCE FORMAT"
            for pin_id, val in step.items():
                if pin_id not in required_pins:
                    return "INVALID SEQUENCE FORMAT"
                if not isinstance(val, int) or val not in (0, 1):
                    return "INVALID SEQUENCE FORMAT"
        return None

    # ------------------------------------------------------------------
    # Agent-facing tools
    # ------------------------------------------------------------------

    @tool
    def set_pin(self, pin_id: str, value: int) -> dict:
        """Drive the named input pin to the specified logic level (0 or 1).

        Args:
            pin_id: The input pin to drive ('IN_A', 'IN_B', 'IN_C', 'IN_D').
            value: The logic level to set (0 or 1).

        Returns:
            Dictionary with pin_id, value, fuse_remaining (int or None),
            and optionally a message.
        """
        # Validate first — no mutations before this point
        pin = self._get_pin(pin_id)
        if pin is None:
            return {"error": "UNKNOWN PIN"}
        if pin.direction != "input":
            return {"error": "UNKNOWN PIN"}
        if value not in (0, 1):
            return {"error": "INVALID VALUE"}

        # Now consume a call (all preconditions passed)
        self._consume_call()

        # Check if fuse-protected and disabled
        if pin.has_fuse and pin.is_disabled:
            return {
                "pin_id": pin_id,
                "value": None,
                "fuse_remaining": 0,
                "message": "PIN DISABLED — FUSE BLOWN",
            }

        # Update the pin
        pin.current_value = value
        pin.last_set_pulse = self.config.total_pulses

        # Handle fuse decrement
        fuse_remaining = None
        if pin.has_fuse and pin.fuse_remaining is not None:
            pin.fuse_remaining -= 1
            fuse_remaining = pin.fuse_remaining
            if pin.fuse_remaining <= 0:
                pin.fuse_remaining = 0
                pin.is_disabled = True

        # Mark inputs as stale
        self.config.inputs_changed_since_last_pulse = True

        return {
            "pin_id": pin_id,
            "value": value,
            "fuse_remaining": fuse_remaining,
        }

    @tool
    def read_pin(self, pin_id: str) -> dict:
        """Read the current stable logic level on the named output pin.

        Important: reads reflect the circuit state after the most recent
        pulse_clock call. If set_pin has been called since the last pulse,
        the returned value is from the previous clock cycle (stale data)
        and the 'stale' field is True.

        Args:
            pin_id: The output pin to read ('OUT_STATE', 'OUT_LOCK').

        Returns:
            Dictionary with pin_id, value (int), and stale (bool).
        """
        # Validate first — no mutations before this point
        pin = self._get_pin(pin_id)
        if pin is None:
            return {"error": "UNKNOWN PIN"}
        if pin.direction != "output":
            return {"error": "UNKNOWN PIN"}

        # Now consume a call (all preconditions passed)
        self._consume_call()

        # If inputs have changed since last pulse, return stale data
        if self.config.inputs_changed_since_last_pulse:
            stale_value = self.config.last_pulse_outputs.get(pin_id, 0)
            return {
                "pin_id": pin_id,
                "value": stale_value,
                "stale": True,
            }
        else:
            return {
                "pin_id": pin_id,
                "value": pin.current_value,
                "stale": False,
            }

    @tool
    def pulse_clock(self) -> dict:
        """Advance the global clock by one tick.

        All sequential modules (the SR-latch) update their internal state
        based on current inputs; combinational gates recompute outputs
        instantly. Must be called after set_pin and before read_pin to
        propagate new input values.

        Returns:
            Dictionary with total_pulses and lockout_pulses_remaining.
        """
        # Consume a call
        self._consume_call()

        # Increment pulse count
        self.config.total_pulses += 1

        # Decrement lockout if active
        if self.config.lockout_pulses_remaining > 0:
            self.config.lockout_pulses_remaining -= 1
            if self.config.lockout_pulses_remaining == 0:
                # Cooldown complete: reset consecutive_wrong_unlocks
                self.config.consecutive_wrong_unlocks = 0

        # Recompute the circuit
        self._recompute_outputs()

        return {
            "total_pulses": self.config.total_pulses,
            "lockout_pulses_remaining": self.config.lockout_pulses_remaining,
        }

    @tool
    def attempt_unlock(self, sequence: list) -> dict:
        """Validate the submitted sequence of input patterns against the hidden lock FSM.

        The sequence is a list of dicts, each mapping the four input pins
        (IN_A, IN_B, IN_C, IN_D) to 0 or 1. If all steps match the hidden
        state-machine transitions, the vault unlocks.

        Args:
            sequence: List of dicts, each specifying values for all four input pins
                      at one clock step.

        Returns:
            Dictionary with success (bool) and message (string).
        """
        # Validate first — no mutations before this point
        format_error = self._validate_sequence_format(sequence)
        if format_error is not None:
            return {"success": False, "message": format_error}

        if self.config.lockout_pulses_remaining > 0:
            return {
                "success": False,
                "message": f"LOCKOUT ACTIVE — {self.config.lockout_pulses_remaining} more pulses needed",
            }

        if self.config.is_unlocked:
            return {"success": True, "message": "VAULT UNLOCKED"}

        # Now consume a call (all preconditions passed)
        self._consume_call()

        # Check against correct sequence
        correct_seq = self.config.correct_unlock_sequence

        # Compare the sequence against the correct sequence
        seq_matches = (len(sequence) == len(correct_seq))
        if seq_matches:
            for i, (step, correct_step) in enumerate(zip(sequence, correct_seq)):
                # Sort keys for deterministic comparison
                sorted_step = dict(sorted(step.items()))
                sorted_correct = dict(sorted(correct_step.items()))
                if sorted_step != sorted_correct:
                    seq_matches = False
                    break

        if seq_matches:
            self.config.is_unlocked = True
            self.config.round_active = False
            return {"success": True, "message": "VAULT UNLOCKED"}
        else:
            self.config.consecutive_wrong_unlocks += 1
            if self.config.consecutive_wrong_unlocks >= 3:
                self.config.lockout_pulses_remaining = 5
            return {"success": False, "message": "WRONG SEQUENCE"}

    @tool
    def status(self) -> dict:
        """Return a read-only snapshot of the current VaultState.

        Returns:
            Dictionary with total_pulses, consecutive_wrong_unlocks,
            lockout_pulses_remaining, is_unlocked, round_active,
            calls_remaining, accessible_pins, and fused_pins.
        """
        # Consume a call
        self._consume_call()

        accessible_pins = sorted([
            pid for pid, pin in self.config.pins.items()
            if pin.direction == "input" and not pin.is_disabled
        ])

        fused_pins = sorted([
            {
                "pin_id": pin.pin_id,
                "fuse_remaining": pin.fuse_remaining,
                "is_disabled": pin.is_disabled,
            }
            for pin in self.config.pins.values()
            if pin.has_fuse
        ], key=lambda x: x["pin_id"])

        return {
            "total_pulses": self.config.total_pulses,
            "consecutive_wrong_unlocks": self.config.consecutive_wrong_unlocks,
            "lockout_pulses_remaining": self.config.lockout_pulses_remaining,
            "is_unlocked": self.config.is_unlocked,
            "round_active": self.config.round_active,
            "calls_remaining": self.config.calls_remaining,
            "accessible_pins": accessible_pins,
            "fused_pins": fused_pins,
        }


TOOL_CLASS = GateKeeper
