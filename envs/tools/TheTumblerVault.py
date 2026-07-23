"""
TheTumblerVault — A security-domain environment emulating a Sargent & Greenleaf 6730-style
three-wheel mechanical combination lock. The assistant must reverse-engineer the hidden
combination through tactile feedback, contact-point measurement, and wheel isolation.
"""

from typing import Dict, List, Optional, Union
from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Preset lock configurations (deterministic, selected by config["preset"])
# ---------------------------------------------------------------------------

LOCK_PRESETS = {
    "A": {
        "wheel1_gate": 45, "wheel2_gate": 23, "wheel3_gate": 78,
        "left_contact": 12.5, "right_contact": 6.25, "gate_width": 3,
        "drive_pin_angle": 30, "false_gates_per_wheel": 5,
        "wheel1_false": [12, 38, 52, 67, 89],
        "wheel2_false": [5, 18, 35, 50, 71],
        "wheel3_false": [8, 30, 44, 60, 82],
    },
    "B": {
        "wheel1_gate": 10, "wheel2_gate": 50, "wheel3_gate": 90,
        "left_contact": 8.0, "right_contact": 3.5, "gate_width": 3,
        "drive_pin_angle": 55, "false_gates_per_wheel": 6,
        "wheel1_false": [2, 20, 35, 42, 67, 80],
        "wheel2_false": [7, 15, 30, 45, 60, 78],
        "wheel3_false": [1, 22, 40, 55, 70, 88],
    },
    "C": {
        "wheel1_gate": 33, "wheel2_gate": 66, "wheel3_gate": 99,
        "left_contact": 15.0, "right_contact": 9.75, "gate_width": 3,
        "drive_pin_angle": 20, "false_gates_per_wheel": 4,
        "wheel1_false": [5, 25, 50, 80],
        "wheel2_false": [10, 30, 55, 75],
        "wheel3_false": [3, 18, 40, 70],
    },
    "D": {
        "wheel1_gate": 5, "wheel2_gate": 27, "wheel3_gate": 63,
        "left_contact": 10.25, "right_contact": 5.0, "gate_width": 3,
        "drive_pin_angle": 45, "false_gates_per_wheel": 7,
        "wheel1_false": [1, 8, 15, 22, 35, 48, 60],
        "wheel2_false": [3, 12, 20, 33, 45, 58, 70],
        "wheel3_false": [6, 14, 25, 38, 52, 65, 78],
    },
    "E": {
        "wheel1_gate": 82, "wheel2_gate": 17, "wheel3_gate": 44,
        "left_contact": 14.5, "right_contact": 7.75, "gate_width": 3,
        "drive_pin_angle": 10, "false_gates_per_wheel": 5,
        "wheel1_false": [3, 20, 40, 60, 78],
        "wheel2_false": [8, 30, 50, 70, 90],
        "wheel3_false": [5, 25, 45, 65, 85],
    },
    "F": {
        "wheel1_gate": 50, "wheel2_gate": 50, "wheel3_gate": 50,
        "left_contact": 11.0, "right_contact": 5.5, "gate_width": 3,
        "drive_pin_angle": 80, "false_gates_per_wheel": 6,
        "wheel1_false": [2, 15, 30, 45, 60, 75],
        "wheel2_false": [5, 20, 35, 55, 70, 85],
        "wheel3_false": [8, 25, 40, 58, 72, 88],
    },
    "G": {
        "wheel1_gate": 3, "wheel2_gate": 41, "wheel3_gate": 87,
        "left_contact": 9.5, "right_contact": 4.25, "gate_width": 3,
        "drive_pin_angle": 60, "false_gates_per_wheel": 8,
        "wheel1_false": [0, 6, 12, 18, 25, 32, 40, 48],
        "wheel2_false": [2, 10, 16, 22, 30, 38, 46, 55],
        "wheel3_false": [5, 14, 20, 28, 35, 45, 52, 60],
    },
    "H": {
        "wheel1_gate": 97, "wheel2_gate": 2, "wheel3_gate": 55,
        "left_contact": 13.0, "right_contact": 6.5, "gate_width": 3,
        "drive_pin_angle": 35, "false_gates_per_wheel": 4,
        "wheel1_false": [5, 25, 50, 75],
        "wheel2_false": [10, 30, 60, 85],
        "wheel3_false": [8, 22, 45, 70],
    },
}


# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class TumblerWheel(BaseModel):
    """A single tumbler wheel in the wheel pack."""
    wheel_number: int = Field(..., ge=1, le=3, description="Position in the stack: 1 (front, nearest dial), 2 (middle), or 3 (back, nearest lock case)")
    true_gate_position: int = Field(0, ge=0, le=100, exclude=True, description="Dial number where this wheel's true gate is cut (one of the combination numbers)")
    false_gate_positions: List[int] = Field(default_factory=list, exclude=True, description="Dial positions of shallow false gates")
    current_position: int = Field(0, ge=0, le=100, description="Current rotation position of this wheel")
    is_engaged: bool = Field(False, description="Whether the drive mechanism is currently pushing this wheel")


class DriveCam(BaseModel):
    """The disc attached to the dial spindle that drives the wheel pack."""
    gate_width: int = Field(3, ge=1, le=10, description="Angular width of the gate notch in dial-number units")
    left_contact_point: float = Field(None, description="Dial number (to nearest 0.25) where fence contacts left edge of gate")
    right_contact_point: float = Field(None, description="Dial number (to nearest 0.25) where fence contacts right edge of gate")


class FenceLever(BaseModel):
    """The spring-loaded arm that rests on the wheel pack and drops into aligned gates."""
    nose_position: str = Field("riding", description="One of: 'riding', 'partial_drop', 'full_drop'")


class ManipulationChartReading(BaseModel):
    """A single contact-point reading entry in the manipulation chart."""
    park_position: int = Field(..., ge=0, le=100, description="The dial position where wheels were parked")
    contact_reading: float = Field(..., description="The measured right contact point at this park position")
    deviation: float = Field(..., description="Deviation from the baseline right contact point")


class ManipulationChartIdentifiedGate(BaseModel):
    """A deduced gate entry recorded by the assistant."""
    wheel: Optional[int] = Field(None, description="Wheel number (1, 2, or 3)")
    position: Optional[int] = Field(None, ge=0, le=100, description="Gate position")
    confidence: Optional[str] = Field(None, description="Confidence level: 'tentative', 'likely', or 'confirmed'")


class ManipulationChart(BaseModel):
    """The assistant's accumulated measurement data."""
    left_contact_base: Optional[float] = Field(None, description="Measured left contact point")
    right_contact_base: Optional[float] = Field(None, description="Measured right contact point")
    wheel_count: Optional[int] = Field(None, ge=0, description="Number of wheels detected")
    readings: List[ManipulationChartReading] = Field(default_factory=list, description="Accumulated contact readings")
    identified_gates: List[ManipulationChartIdentifiedGate] = Field(default_factory=list, description="Deduced gate positions")


class TheTumblerVaultState(BaseModel):
    """Complete state of the TheTumblerVault environment."""
    is_locked: bool = Field(True, description="Whether the bolt is extended and the door is locked")
    relock_triggered: bool = Field(False, description="Whether the internal relock trigger has been activated (terminal loss state)")
    tension_applied: bool = Field(False, description="Whether handle tension is being applied")
    open_attempts: int = Field(0, ge=0, description="Count of failed open attempts")
    dial_position: int = Field(0, ge=0, le=100, description="Current position of the dial (0–100)")
    last_direction: str = Field("right", pattern="^(left|right)$", description="Direction of the most recent dial turn")
    tension_counter: int = Field(0, ge=0, description="Consecutive tool calls with tension applied")

    drive_cam: DriveCam = Field(default_factory=DriveCam, description="The drive cam attached to the dial spindle")
    wheel_1: TumblerWheel = Field(default_factory=lambda: TumblerWheel(wheel_number=1), description="Wheel 1 (front, nearest dial)")
    wheel_2: TumblerWheel = Field(default_factory=lambda: TumblerWheel(wheel_number=2), description="Wheel 2 (middle)")
    wheel_3: TumblerWheel = Field(default_factory=lambda: TumblerWheel(wheel_number=3), description="Wheel 3 (back, nearest lock case)")
    fence: FenceLever = Field(default_factory=FenceLever, description="The fence lever")
    chart: ManipulationChart = Field(default_factory=ManipulationChart, description="Accumulated measurement data")


DATABASE_SCHEMA = [
    TumblerWheel,
    DriveCam,
    FenceLever,
    ManipulationChartReading,
    ManipulationChartIdentifiedGate,
    ManipulationChart,
    TheTumblerVaultState,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class TheTumblerVault:
    """A security-domain environment emulating a mechanical combination lock."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        preset_id = config.get("preset", "A")
        preset = LOCK_PRESETS.get(preset_id, LOCK_PRESETS["A"]).copy()

        drive_cam = DriveCam(
            gate_width=preset["gate_width"],
            left_contact_point=preset["left_contact"],
            right_contact_point=preset["right_contact"],
        )

        wheel_1 = TumblerWheel(
            wheel_number=1,
            true_gate_position=preset["wheel1_gate"],
            false_gate_positions=sorted(preset["wheel1_false"]),
            current_position=0,
            is_engaged=False,
        )

        wheel_2 = TumblerWheel(
            wheel_number=2,
            true_gate_position=preset["wheel2_gate"],
            false_gate_positions=sorted(preset["wheel2_false"]),
            current_position=0,
            is_engaged=False,
        )

        wheel_3 = TumblerWheel(
            wheel_number=3,
            true_gate_position=preset["wheel3_gate"],
            false_gate_positions=sorted(preset["wheel3_false"]),
            current_position=0,
            is_engaged=False,
        )

        self.config = TheTumblerVaultState(
            drive_cam=drive_cam,
            wheel_1=wheel_1,
            wheel_2=wheel_2,
            wheel_3=wheel_3,
        )

    # -----------------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------------

    def _check_disabled(self) -> Optional[dict]:
        """Return an error dict if relock has been triggered, else None."""
        if self.config.relock_triggered:
            return {"status": "error", "message": "The lock is disabled. The relock trigger has permanently blocked the bolt."}
        return None

    def _increment_tension(self) -> Optional[dict]:
        """Increment the tension counter if tension is applied. Returns relock dict if triggered."""
        if self.config.tension_applied:
            self.config.tension_counter += 1
            if self.config.tension_counter >= 20:
                self.config.relock_triggered = True
                return {
                    "status": "relock_triggered",
                    "message": "A spring inside the lock case snaps into place, blocking the bolt. "
                               "The relock mechanism has engaged. The lock is now permanently disabled.",
                    "relock_triggered": True,
                }
        return None

    def _wheels(self):
        """Return list of wheels in order [wheel_3, wheel_2, wheel_1] (back-to-front)."""
        return [self.config.wheel_3, self.config.wheel_2, self.config.wheel_1]

    def _set_wheels_to_position(self, num_engaged: int, position: int):
        """Set the first `num_engaged` wheels (from back to front) to `position`."""
        wheels = self._wheels()
        for i in range(min(num_engaged, len(wheels))):
            wheels[i].current_position = position
            wheels[i].is_engaged = True
        for i in range(num_engaged, len(wheels)):
            wheels[i].is_engaged = False

    def _get_engaged_count(self, direction: str, rotations: int,
                           last_direction: str) -> int:
        """
        Determine how many wheels (from the back, 3->2->1) are engaged.

        When the direction CHANGES from the previous turn, the first rotation
        is taken up by free play (the drive pin traveling through the fly gap)
        before any wheel is engaged. Subsequent rotations follow the normal
        progressive engagement.

        When direction stays the SAME, normal progressive engagement applies.

        Left turn:
            effective 1 -> Wheel 3
            effective 2 -> Wheels 3, 2
            effective 3+ -> All three (3, 2, 1)

        Right turn:
            effective 1 -> Wheel 3
            effective 2+ -> Wheels 3, 2 (NEVER engages Wheel 1)
        """
        direction_changed = (direction != last_direction)
        effective = rotations - 1 if direction_changed else rotations

        if effective <= 0:
            return 0

        if direction == "left":
            if effective >= 3:
                return 3
            elif effective >= 2:
                return 2
            elif effective >= 1:
                return 1
        else:  # right
            if effective >= 2:
                return 2
            elif effective >= 1:
                return 1

        return 0

    def _compute_fence_drop(self):
        """
        Update the fence nose position based on current wheel alignment.
        The fence fully drops only when all three true gates are aligned under it.
        """
        w1 = self.config.wheel_1
        w2 = self.config.wheel_2
        w3 = self.config.wheel_3

        aligned = 0
        if w1.current_position == w1.true_gate_position:
            aligned += 1
        if w2.current_position == w2.true_gate_position:
            aligned += 1
        if w3.current_position == w3.true_gate_position:
            aligned += 1

        if aligned >= 3:
            self.config.fence.nose_position = "full_drop"
        elif aligned >= 1:
            self.config.fence.nose_position = "partial_drop"
        else:
            self.config.fence.nose_position = "riding"

    def _generate_feedback(self, direction: str, rotations: int, num_engaged: int) -> str:
        """
        Generate descriptive feedback text based on the direction, number of
        rotations, and how many wheels were engaged.
        """
        parts = []
        if rotations == 0:
            parts.append("The dial does not complete a full rotation.")
        elif direction == "left":
            if rotations == 1:
                parts.append("The dial turns freely through one full rotation.")
                if num_engaged >= 1:
                    parts.append("You feel a light click as the drive pin picks up the deepest wheel (Wheel 3).")
                else:
                    parts.append("No wheels are engaged — only the drive cam rotates.")
            elif rotations == 2:
                parts.append("The dial completes two full rotations.")
                if num_engaged >= 2:
                    parts.append("A second click is felt — Wheel 2 is now engaged alongside Wheel 3.")
                elif num_engaged >= 1:
                    parts.append("Only Wheel 3 is engaged after two rotations.")
                else:
                    parts.append("No wheels are engaged.")
            elif rotations >= 3:
                parts.append(f"The dial completes {rotations} full rotations.")
                if num_engaged >= 3:
                    parts.append("All three wheels are now moving together. "
                                 "A firm, consistent drag is felt through the dial.")
                elif num_engaged == 2:
                    parts.append("Wheels 3 and 2 are engaged but Wheel 1 remains free.")
                elif num_engaged == 1:
                    parts.append("Only Wheel 3 is engaged despite multiple rotations.")
                else:
                    parts.append("No wheels are engaged.")
        else:  # right
            if rotations == 1:
                parts.append("The dial turns smoothly to the right.")
                if num_engaged >= 1:
                    parts.append("You detect Wheel 3 being carried along by the drive pin.")
                else:
                    parts.append("No wheels are engaged.")
            elif rotations == 2:
                parts.append("Two rightward rotations completed.")
                if num_engaged >= 2:
                    parts.append("Wheel 2 has been picked up — two wheels now turning together.")
                elif num_engaged >= 1:
                    parts.append("Only Wheel 3 is moving with the dial.")
                else:
                    parts.append("No wheels are engaged.")
            else:
                parts.append(f"{rotations} rightward rotations completed.")
                if num_engaged >= 2:
                    parts.append("Wheels 3 and 2 are turning together with the dial.")
                else:
                    parts.append("Only Wheel 3 is engaged.")

        # Check for gate proximity sensations
        w1 = self.config.wheel_1
        w2 = self.config.wheel_2
        w3 = self.config.wheel_3
        pos = self.config.dial_position

        for wheel, name in [(w3, "Wheel 3"), (w2, "Wheel 2"), (w1, "Wheel 1")]:
            if wheel.is_engaged:
                for fg in wheel.false_gate_positions:
                    if abs(pos - fg) <= 2:
                        parts.append(f"A slight flutter is felt near position {fg} — possibly a shallow irregularity on {name}.")
                        break
                if abs(pos - wheel.true_gate_position) <= 2:
                    parts.append(f"A definite dip is noticeable near {wheel.true_gate_position} — a deep gate on {name}.")
                elif abs(pos - wheel.true_gate_position) <= 5:
                    parts.append(f"Resistance lightens slightly approaching position {pos} on {name}.")

        return " ".join(parts)

    # -----------------------------------------------------------------------
    # Tools
    # -----------------------------------------------------------------------

    @tool
    def turn_dial(self, direction: str, target_position: int, rotations: int = 1) -> dict:
        """Rotate the dial in the specified direction, engaging wheels as the drive pin picks them up.

        The number of rotations determines which wheels are engaged.
        Left turns: 1 rotation engages Wheel 3, 2 engages Wheels 3+2, 3+ engages all three.
        Right turns: 1 rotation engages Wheel 3, 2+ engages Wheels 3+2 (Wheel 1 is never
        engaged on right turns). Changing direction consumes one rotation as free play.

        Args:
            direction: 'left' (counter-clockwise) or 'right' (clockwise).
            target_position: The dial number (0–100) to align at the opening index.
            rotations: Number of full revolutions to complete before stopping at the
                target (1–10).

        Returns:
            Dict with status, dial_position, direction, target, rotations_completed,
            feedback, and events.
        """
        err = self._check_disabled()
        if err:
            return err

        if direction not in ("left", "right"):
            return {"status": "error", "message": "Direction must be 'left' or 'right'."}
        if not isinstance(target_position, int) or target_position < 0 or target_position > 100:
            return {"status": "error", "message": "Dial position must be between 0 and 100."}
        if not isinstance(rotations, int) or rotations < 1 or rotations > 10:
            return {"status": "error", "message": "Rotations must be between 1 and 10."}

        tension_err = self._increment_tension()
        if tension_err:
            return tension_err

        num_engaged = self._get_engaged_count(
            direction, rotations, self.config.last_direction
        )

        self._set_wheels_to_position(num_engaged, target_position)

        self.config.dial_position = target_position
        self.config.last_direction = direction

        feedback = self._generate_feedback(direction, rotations, num_engaged)
        self._compute_fence_drop()

        events = []
        wheels = self._wheels()
        wheel_names = ["Wheel 3", "Wheel 2", "Wheel 1"]
        for i in range(num_engaged):
            events.append({
                "wheel": wheel_names[i],
                "position": wheels[i].current_position,
                "engaged": wheels[i].is_engaged,
            })

        return {
            "status": "ok",
            "dial_position": target_position,
            "direction": direction,
            "target": target_position,
            "rotations_completed": rotations,
            "feedback": feedback,
            "events": events,
        }

    @tool
    def measure_contact_points(self) -> dict:
        """Find the left and right contact points of the drive cam gate by slowly rotating the dial.

        The fence nose contacts the left (counter-clockwise) and right (clockwise) edges
        of the drive cam gate, revealing the baseline for all subsequent manipulation readings.

        Returns:
            Dict with left_contact_point, right_contact_point, gate_width_estimate, and notes.
        """
        err = self._check_disabled()
        if err:
            return err

        wheels = self._wheels()
        wheels_cleared = all(w.current_position == 0 for w in wheels) and self.config.dial_position == 0

        lcp = self.config.drive_cam.left_contact_point
        rcp = self.config.drive_cam.right_contact_point
        gw = round(abs(lcp - rcp), 2) if lcp is not None and rcp is not None else self.config.drive_cam.gate_width

        self.config.chart.left_contact_base = lcp
        self.config.chart.right_contact_base = rcp

        result = {
            "status": "ok",
            "left_contact_point": lcp,
            "right_contact_point": rcp,
            "gate_width_estimate": gw,
            "notes": f"Left contact at {lcp} — the nose drops into the cam gate smoothly. "
                     f"Right contact at {rcp} — a slightly sharper edge.",
        }

        if not wheels_cleared:
            result["status"] = "warning"
            result["message"] = (
                "Readings are inconsistent — the wheel pack may not be cleared. "
                "Try turning the dial left at least 4 full rotations before measuring."
            )

        return result

    @tool
    def count_wheels(self) -> dict:
        """Detect the number of wheels by turning the dial left under tension.

        Each wheel produces a distinct click as the drive pin engages its fly.
        Requires tension to be applied first.

        Returns:
            Dict with wheel_count, details, and wheel_engagement_order.
        """
        err = self._check_disabled()
        if err:
            return err

        if not self.config.tension_applied:
            return {
                "status": "error",
                "message": "Cannot feel wheel engagement without tension on the handle. Use apply_tension() first.",
            }

        tension_err = self._increment_tension()
        if tension_err:
            return tension_err

        self.config.chart.wheel_count = 3

        return {
            "status": "ok",
            "wheel_count": 3,
            "details": (
                "Click 1 at ~0 turn (Wheel 3 picked up). "
                "Click 2 at ~1 full turn (Wheel 2 picked up). "
                "Click 3 at ~2 full turns (Wheel 1 picked up). "
                "No further clicks at 3+ turns."
            ),
            "wheel_engagement_order": [3, 2, 1],
        }

    @tool
    def chart_contact_reading(self, park_position: int) -> dict:
        """Park the wheels at a specific position and measure the right contact point.

        Parks wheels by dialing the combination sequence (left 4x, right 3x, left 2x
        to the park position), then measures deviation from the baseline right contact point.
        Gate alignment causes the fence to drop deeper, shifting the contact point (a 'dip').

        Args:
            park_position: Dial position (0–100) to park the wheels at for measurement.

        Returns:
            Dict with contact_reading, deviation, interpretation, and chart_progress.
        """
        err = self._check_disabled()
        if err:
            return err

        if self.config.chart.right_contact_base is None:
            return {
                "status": "error",
                "message": "Establish baseline contact points first with measure_contact_points().",
            }

        if not isinstance(park_position, int) or park_position < 0 or park_position > 100:
            return {"status": "error", "message": "Park position must be between 0 and 100."}

        if not self.config.tension_applied:
            return {
                "status": "error",
                "message": "Apply handle tension before taking contact readings.",
            }

        tension_err = self._increment_tension()
        if tension_err:
            return tension_err

        # Simulate parking: dial left 4x (direction change -> effective=3 -> all three)
        self._set_wheels_to_position(3, park_position)
        self.config.last_direction = "left"

        # Right 3x (direction change -> effective=2 -> wheels 3 and 2)
        self._set_wheels_to_position(2, park_position)
        self.config.last_direction = "right"

        # Left 2x (direction change -> effective=1 -> wheel 3 only)
        self._set_wheels_to_position(1, park_position)
        self.config.last_direction = "left"

        self.config.dial_position = park_position

        baseline = self.config.chart.right_contact_base
        w1 = self.config.wheel_1
        w2 = self.config.wheel_2
        w3 = self.config.wheel_3

        deviation = 0.0
        if w1.current_position == w1.true_gate_position:
            deviation += 0.35
        if w2.current_position == w2.true_gate_position:
            deviation += 0.35
        if w3.current_position == w3.true_gate_position:
            deviation += 0.35

        for wheel in [w1, w2, w3]:
            if wheel.current_position in wheel.false_gate_positions:
                deviation += 0.15

        deviation = round(min(deviation, 0.8), 2)
        reading = round(baseline + deviation if baseline is not None else 0.0, 2)

        if deviation == 0.0:
            interpretation = "Reading matches baseline — no gate influence detected."
        elif deviation <= 0.1:
            interpretation = "Slight flutter — possible false gate."
        elif deviation <= 0.2:
            interpretation = "Clear deviation — shallow notch detected (likely false gate)."
        elif deviation <= 0.3:
            interpretation = "Strong deviation — deep gate may be aligned (likely a true gate)."
        elif deviation <= 0.5:
            interpretation = "Maximum deviation — fence dropping fully into a true gate."
        else:
            interpretation = "Very deep drop — at least two gates aligned under the fence."

        reading_entry = ManipulationChartReading(
            park_position=park_position,
            contact_reading=reading,
            deviation=deviation,
        )
        self.config.chart.readings.append(reading_entry)

        self._compute_fence_drop()

        return {
            "status": "ok",
            "park_position": park_position,
            "contact_reading": reading,
            "baseline_right_contact": baseline,
            "deviation": deviation,
            "interpretation": interpretation,
            "chart_progress": f"{len(self.config.chart.readings)}/101 readings recorded",
        }

    @tool
    def apply_tension(self, state: bool) -> dict:
        """Apply or release tension on the vault door handle.

        Tension presses the fence lever against the wheel pack, enabling sensitive
        contact-point readings. Sustained tension for more than 20 tool calls without
        release triggers the relock mechanism.

        Args:
            state: True to apply tension, False to release it.

        Returns:
            Dict with tension_applied, tension_counter, and warning.
        """
        err = self._check_disabled()
        if err:
            return err

        self.config.tension_applied = state

        if not state:
            self.config.tension_counter = 0

        warning = None
        if self.config.tension_applied:
            if self.config.tension_counter >= 18:
                warning = "Warning: prolonged tension is triggering safety mechanisms."
            elif self.config.tension_counter >= 15:
                warning = "Sustained tension may cause lock damage."
            elif self.config.tension_counter >= 10:
                warning = "You have been applying tension for a while — consider releasing."

        return {
            "status": "ok",
            "tension_applied": self.config.tension_applied,
            "tension_counter": self.config.tension_counter,
            "warning": warning,
        }

    @tool
    def feel_resistance(self) -> dict:
        """Get a qualitative description of the tactile feedback at the current dial position.

        While slowly turning the dial, this tool reports resistance, friction, clicking,
        or the 'mushy' feel of a gate passing under the fence.

        Returns:
            Dict with dial_position, resistance, feel, and gate_hint.
        """
        err = self._check_disabled()
        if err:
            return err

        tension_err = self._increment_tension()
        if tension_err:
            return tension_err

        err = self._check_disabled()
        if err:
            return err

        if not self.config.tension_applied:
            return {
                "status": "ok",
                "dial_position": self.config.dial_position,
                "resistance": "light",
                "feel": "Without tension, the dial feels loose and uninformative.",
                "gate_hint": None,
            }

        pos = self.config.dial_position
        w1 = self.config.wheel_1
        w2 = self.config.wheel_2
        w3 = self.config.wheel_3

        gate_hint = None
        resistance = "moderate"
        feel_parts = []

        if w1.current_position == w1.true_gate_position:
            gate_hint = f"Deep gate at {w1.true_gate_position} on Wheel 1"
            feel_parts.append("The fence drops firmly into a deep notch.")
            resistance = "light"
        elif abs(w1.current_position - w1.true_gate_position) <= 2:
            gate_hint = f"Possible gate near {w1.true_gate_position} on Wheel 1"
            feel_parts.append("A slight mushy spot — the dial feels briefly lighter.")

        if w2.current_position == w2.true_gate_position:
            gate_hint = f"Deep gate at {w2.true_gate_position} on Wheel 2"
            feel_parts.append("The fence drops firmly into a deep notch.")
            resistance = "light"
        elif abs(w2.current_position - w2.true_gate_position) <= 2:
            if gate_hint is None:
                gate_hint = f"Possible gate near {w2.true_gate_position} on Wheel 2"
            feel_parts.append("A slight mushy spot — the dial feels briefly lighter.")

        if w3.current_position == w3.true_gate_position:
            gate_hint = f"Deep gate at {w3.true_gate_position} on Wheel 3"
            feel_parts.append("The fence drops firmly into a deep notch.")
            resistance = "light"
        elif abs(w3.current_position - w3.true_gate_position) <= 2:
            if gate_hint is None:
                gate_hint = f"Possible gate near {w3.true_gate_position} on Wheel 3"
            feel_parts.append("A slight mushy spot — the dial feels briefly lighter.")

        for wheel, name in [(w3, "Wheel 3"), (w2, "Wheel 2"), (w1, "Wheel 1")]:
            for fg in wheel.false_gate_positions:
                if wheel.current_position == fg:
                    feel_parts.append(f"A brief flutter of reduced resistance — might be a shallow false gate on {name}.")
                    if gate_hint is None:
                        gate_hint = f"Shallow irregularity at {fg} — possibly a false gate"
                    break

        if not feel_parts:
            feel_parts.append("Smooth, even resistance. No unusual sensations.")

        return {
            "status": "ok",
            "dial_position": pos,
            "resistance": resistance,
            "feel": " ".join(feel_parts),
            "gate_hint": gate_hint,
        }

    @tool
    def try_open(self) -> dict:
        """Attempt to retract the bolt and open the vault door.

        The bolt retracts only if all three wheel gates are aligned under the fence
        (correct combination dialed in the correct sequence), the fence is in full_drop,
        and the relock trigger has not been activated.

        Returns:
            Dict with status ('unlocked' or 'locked'), message, and open_attempts.
        """
        err = self._check_disabled()
        if err:
            return err

        tension_err = self._increment_tension()
        if tension_err:
            return tension_err

        w1 = self.config.wheel_1
        w2 = self.config.wheel_2
        w3 = self.config.wheel_3

        gates_aligned = (
            w1.current_position == w1.true_gate_position
            and w2.current_position == w2.true_gate_position
            and w3.current_position == w3.true_gate_position
        )

        if gates_aligned and self.config.fence.nose_position == "full_drop":
            self.config.is_locked = False
            self.config.open_attempts = 0

            return {
                "status": "unlocked",
                "message": "The bolt retracts with a heavy metallic clunk. The vault door swings open.",
                "combination_used": [w1.true_gate_position, w2.true_gate_position, w3.true_gate_position],
            }
        else:
            self.config.open_attempts += 1
            warning = None

            if self.config.open_attempts >= 10:
                self.config.relock_triggered = True
                return {
                    "status": "relock_triggered",
                    "message": "A spring-loaded relock trigger fires, blocking the bolt permanently. "
                               "Too many incorrect attempts.",
                    "relock_triggered": True,
                }
            elif self.config.open_attempts >= 7:
                warning = "The lock feels warm — internal mechanisms are straining."

            return {
                "status": "locked",
                "message": "The bolt does not budge. The lock remains secure.",
                "open_attempts": self.config.open_attempts,
                "warning": warning,
            }

    @tool
    def get_status(self) -> dict:
        """Return the observable state of the vault without changing anything.

        Returns:
            Dict with is_locked, relock_triggered, dial_position, tension_applied,
            tension_counter, and open_attempts.
        """
        return {
            "status": "ok",
            "is_locked": self.config.is_locked,
            "relock_triggered": self.config.relock_triggered,
            "dial_position": self.config.dial_position,
            "tension_applied": self.config.tension_applied,
            "tension_counter": self.config.tension_counter,
            "open_attempts": self.config.open_attempts,
        }

    @tool
    def get_chart(self) -> dict:
        """Return the accumulated ManipulationChart data.

        Returns:
            Dict with left_contact_base, right_contact_base, wheel_count, readings,
            and identified_gates.
        """
        return {
            "status": "ok",
            "left_contact_base": self.config.chart.left_contact_base,
            "right_contact_base": self.config.chart.right_contact_base,
            "wheel_count": self.config.chart.wheel_count,
            "readings": [
                {
                    "park_position": r.park_position,
                    "contact_reading": r.contact_reading,
                    "deviation": r.deviation,
                }
                for r in self.config.chart.readings
            ],
            "identified_gates": [
                {
                    "wheel": g.wheel,
                    "position": g.position,
                    "confidence": g.confidence,
                }
                for g in self.config.chart.identified_gates
            ],
        }

    @tool
    def identify_gate(self, wheel_number: int, position: int, confidence: str) -> dict:
        """Record a deduced gate position in the manipulation chart.

        This is a meta-tool for the assistant's record-keeping. The environment does not
        validate these entries — they are purely for the assistant's reference.

        Args:
            wheel_number: 1, 2, or 3.
            position: Dial position 0–100.
            confidence: 'tentative', 'likely', or 'confirmed'.

        Returns:
            Dict confirming the recorded entry.
        """
        entry = ManipulationChartIdentifiedGate(
            wheel=wheel_number,
            position=position,
            confidence=confidence,
        )
        self.config.chart.identified_gates.append(entry)

        return {
            "status": "recorded",
            "entry": {
                "wheel": wheel_number,
                "position": position,
                "confidence": confidence,
            },
        }

    @tool
    def reset_lock(self) -> dict:
        """Clear the wheel pack back to neutral by simulating left rotations.

        Resets all wheel positions to 0, the rotation count to 0, and the dial
        position to 0. Does not clear the manipulation chart.

        Returns:
            Dict confirming the lock has been cleared.
        """
        err = self._check_disabled()
        if err:
            return err

        self.config.wheel_1.current_position = 0
        self.config.wheel_1.is_engaged = False
        self.config.wheel_2.current_position = 0
        self.config.wheel_2.is_engaged = False
        self.config.wheel_3.current_position = 0
        self.config.wheel_3.is_engaged = False

        self.config.dial_position = 0
        self.config.last_direction = "right"
        self.config.fence.nose_position = "riding"

        return {
            "status": "ok",
            "message": "Lock cleared. All wheels at neutral. Dial at position 0.",
            "dial_position": 0,
        }


TOOL_CLASS = TheTumblerVault
