"""MentorBench - Breadboard Electronics Workbench (NTC Thermistor / Voltage-Divider / LED).

A Wokwi-compatible diagram.json breadboard environment where a STEM mentor builds an
NTC-thermistor voltage-divider LED circuit, reads component markings, measures with a
multimeter, applies a warm fingertip, and verifies that warming the thermistor makes
the LED brighten.
"""

import math
import re
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------


class LintIssue(BaseModel):
    """A single wokwi-cli style lint issue."""
    rule: str = Field(..., description="Rule id, e.g. 'unknown-part-type' or 'invalid-pin'.")
    severity: str = Field(..., description="One of 'error', 'warning', 'info'.")
    message: str = Field(..., description="Human-readable description of the issue.")
    partId: Optional[str] = Field(default=None, description="Part id the issue refers to, when applicable.")
    connectionIndex: Optional[int] = Field(default=None, ge=0, description="Index of the offending connection, when applicable.")
    context: Optional[Dict[str, str]] = Field(default=None, description="Extra structured context about the issue.")


class LintResult(BaseModel):
    """Validation result for a diagram.json document."""
    valid: bool = Field(default=False, description="True when there are no error-severity issues.")
    issues: List[LintIssue] = Field(default_factory=list, description="All lint issues found.")
    stats: Dict[str, int] = Field(
        default_factory=lambda: {"errors": 0, "warnings": 0, "infos": 0, "total": 0},
        description="Counts of issues by severity.",
    )


class WokwiPart(BaseModel):
    """A part entry from an uploaded diagram.json document."""
    id: str = Field(..., description="Unique part id.")
    type: str = Field(..., description="Wokwi part type.")
    attrs: Dict[str, str] = Field(default_factory=dict, description="Part attributes (values, colors, ...).")
    left: Optional[int] = Field(default=None, description="Optional horizontal position.")
    top: Optional[int] = Field(default=None, description="Optional vertical position.")


class WokwiConnection(BaseModel):
    """A wire entry from an uploaded diagram.json document."""
    source: str = Field(..., description="Wire endpoint 'partId:pin' or breadboard point.")
    target: str = Field(..., description="Wire endpoint 'partId:pin' or breadboard point.")
    color: str = Field(default="", description="Wire color, or '' for hidden.")
    path: List[str] = Field(default_factory=list, description="Optional routing instructions, e.g. ['$bb'].")


class BinPart(BaseModel):
    """Reference entry for the mentor's parts bin."""
    type: str = Field(..., description="Wokwi part type.")
    qty: int = Field(default=1, ge=0, description="Quantity available in the bin.")
    printed: str = Field(default="", description="Body marking visible to the mentor.")
    color_bands: List[str] = Field(default_factory=list, description="4-band resistor color code.")
    color: Optional[str] = Field(default=None, description="LED color, when applicable.")


class Part(BaseModel):
    """A component in the parts bin or placed on the breadboard."""
    part_id: str = Field(..., description="Unique id, e.g. 'th1', 'r1'.")
    type: str = Field(..., description="'wokwi-thermistor', 'wokwi-resistor', 'wokwi-led' or breadboard.")
    attrs: Dict[str, str] = Field(default_factory=dict, description="Part attributes.")
    pins: List[str] = Field(default_factory=list, description="Wokwi pin names, e.g. ['1','2'] or ['A','C'].")
    on_board: bool = Field(default=False, description="True once placed by a lint-clean upload_diagram.")
    pin_bindings: Dict[str, str] = Field(default_factory=dict, description="pin -> wire endpoint map.")
    printed: str = Field(default="", description="Body markings visible to the mentor.")
    color_bands: List[str] = Field(default_factory=list, description="Resistor 4-band color code.")


def _tie_points() -> List[str]:
    """Generate '{row}{t|b}.{col}' terminal-strip tie points for a half-size board."""
    points = []
    for row in range(1, 31):
        for section in ("t", "b"):
            for col in "abcdefghij":
                points.append(f"{row}{section}.{col}")
    return points


def _rail_pins() -> List[str]:
    """Generate 'bp.1'...'bp.30' and 'bn.1'...'bn.30' rail pin names."""
    return [f"bp.{i}" for i in range(1, 31)] + [f"bn.{i}" for i in range(1, 31)]


def _continuity() -> Dict[str, str]:
    """Map every breadboard point to its electrical node (5-hole strips, two rails)."""
    continuity = {}
    for row in range(1, 31):
        for section in ("t", "b"):
            for col in "abcdefghij":
                continuity[f"{row}{section}.{col}"] = f"{row}{section}"
    for i in range(1, 31):
        continuity[f"bp.{i}"] = "bp"
        continuity[f"bn.{i}"] = "bn"
    return continuity


class Breadboard(BaseModel):
    """The half-size solderless breadboard tie-point matrix."""
    part_id: str = Field(default="bb1", description="Part id in the diagram.")
    type: str = Field(default="wokwi-breadboard-half", description="Wokwi part type.")
    size: str = Field(default="half", description="Half-size board: 30 rows, 400 points + rails.")
    rows: int = Field(default=30, ge=1, description="Terminal strip rows 1-30.")
    sections: List[str] = Field(default_factory=lambda: ["t", "b"], description="Top and bottom strips.")
    columns: List[str] = Field(
        default_factory=lambda: ["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"],
        description="Terminal columns.",
    )
    tie_point_ids: List[str] = Field(default_factory=_tie_points, description="Terminal-strip tie points, e.g. '12t.c'.")
    rail_pins: List[str] = Field(default_factory=_rail_pins, description="Power rail pins, e.g. 'bp.1', 'bn.30'.")
    continuity: Dict[str, str] = Field(default_factory=_continuity, description="Tie point -> electrical node map.")


class MeasurementLogEntry(BaseModel):
    """One entry in the workbench measurement log."""
    mode: str = Field(..., description="'voltage', 'resistance', 'current', or 'led'.")
    reading: Optional[float] = Field(default=None, description="Scalar reading; null for refused/open readings.")
    unit: Optional[str] = Field(default=None, description="Auto-range display unit.")
    range: Optional[str] = Field(default=None, description="Auto-range display, e.g. '20 V'.")
    probes: List[str] = Field(default_factory=list, description="Probe points or target part id.")
    temperature_c: float = Field(default=24.0, description="Thermistor temperature snapshot at reading time.")
    call_index: int = Field(default=0, ge=0, description="Index of the tool call that produced the entry.")
    part_id: Optional[str] = Field(default=None, description="LED part id for observe_led entries.")
    lit: Optional[bool] = Field(default=None, description="Whether the LED is lit.")
    brightness: Optional[float] = Field(default=None, description="Normalized LED brightness (0-1).")
    level: Optional[str] = Field(default=None, description="Qualitative LED level.")
    current_ma: Optional[float] = Field(default=None, description="LED current in mA.")
    anode_voltage_v: Optional[float] = Field(default=None, description="LED anode-side voltage in V.")
    error: Optional[str] = Field(default=None, description="Error code when a reading was refused.")


class LedState(BaseModel):
    """Solved state of an LED part."""
    lit: bool = Field(default=False, description="True when the LED conducts current.")
    brightness: float = Field(default=0.0, ge=0.0, le=1.0, description="clamp(current_ma / 5.0, 0, 1).")
    current_ma: float = Field(default=0.0, ge=0.0, description="LED current in mA.")
    level: str = Field(default="off", description="Qualitative level: off/very dim/dim/moderate/bright/very bright.")
    anode_voltage_v: float = Field(default=0.0, description="LED anode-side voltage in V.")


class Multimeter(BaseModel):
    """Bench multimeter instrument state."""
    mode: str = Field(default="voltage", description="'voltage', 'resistance', or 'current'.")
    probes: List[str] = Field(default_factory=list, description="Last successful probe points / target part.")
    reading: Optional[float] = Field(default=None, description="Last successful scalar reading.")
    unit: Optional[str] = Field(default=None, description="Last successful display unit.")
    range: Optional[str] = Field(default=None, description="Last successful auto-range display.")
    error: Optional[str] = Field(default=None, description="Error code of the last refused reading, if any.")


class Simulation(BaseModel):
    """DC operating-point / Wokwi-style simulation state."""
    status: str = Field(default="stopped", description="'stopped', 'running', or 'paused'.")
    sim_time_nanos: int = Field(default=0, ge=0, description="Simulated time in nanoseconds.")
    node_voltages: Dict[str, Optional[float]] = Field(default_factory=dict, description="Solved point -> volts.")
    part_currents: Dict[str, float] = Field(default_factory=dict, description="part_id -> amperes.")
    led_states: Dict[str, LedState] = Field(default_factory=dict, description="LED part_id -> solved state.")
    thermistor_temperatures: Dict[str, float] = Field(default_factory=dict, description="Thermistor part_id -> degrees C.")


class Diagram(BaseModel):
    """The uploaded Wokwi diagram.json document plus its lint result."""
    version: int = Field(default=1, description="diagram.json version; must be 1.")
    author: str = Field(default="mentor", description="Optional author field.")
    editor: str = Field(default="wokwi", description="Optional editor field.")
    parts: List[WokwiPart] = Field(default_factory=list, description="Uploaded part objects.")
    connections: List[WokwiConnection] = Field(default_factory=list, description="Uploaded wires.")
    serialMonitor: Optional[Dict[str, str]] = Field(default=None, description="Wokwi serial config (unused by the solver).")
    lint: LintResult = Field(default_factory=LintResult, description="Computed wokwi-cli style lint result.")
    loaded: bool = Field(default=False, description="True after a lint-clean upload.")


class Workbench(BaseModel):
    """Global mentor session state."""
    workbench_id: str = Field(default="wb-01", description="Session identifier.")
    demo_title: str = Field(default="Thermistor Temperature Indicator", description="Classroom demo being prepared.")
    ambient_temperature_c: float = Field(default=24.0, description="Room temperature when the thermistor is untouched.")
    fingertip_temperature_c: float = Field(default=33.0, description="Temperature of a warm fingertip.")
    supply_voltage_v: float = Field(default=5.0, description="Bench supply voltage on the positive rail.")
    stage: str = Field(default="inventory", description="inventory | build | measure | verify | complete.")
    calls_remaining: int = Field(default=80, ge=0, description="Tool-call budget; the episode ends at 0.")
    power_applied: bool = Field(default=False, description="True while the rails are energized.")
    measurement_log: List[MeasurementLogEntry] = Field(default_factory=list, description="Every successful reading/observation.")
    success: Optional[bool] = Field(default=None, description="Set by the first verify call; null before that.")
    call_count: int = Field(default=0, ge=0, description="Total number of tool calls made (internal counter).")


def _default_parts() -> Dict[str, Part]:
    """The full parts bin available to the mentor (grounded in Wokwi part defaults)."""
    return {
        "th1": Part(
            part_id="th1", type="wokwi-thermistor",
            attrs={"resistance": "1000", "beta": "3950", "temperature": "24"},
            pins=["1", "2"], printed="102",
        ),
        "r1": Part(part_id="r1", type="wokwi-resistor", attrs={"value": "220"},
                   pins=["1", "2"], printed="", color_bands=["red", "red", "brown", "gold"]),
        "r2": Part(part_id="r2", type="wokwi-resistor", attrs={"value": "1000"},
                   pins=["1", "2"], printed="", color_bands=["brown", "black", "red", "gold"]),
        "r3": Part(part_id="r3", type="wokwi-resistor", attrs={"value": "10000"},
                   pins=["1", "2"], printed="", color_bands=["brown", "black", "orange", "gold"]),
        "r4": Part(part_id="r4", type="wokwi-resistor", attrs={"value": "100000"},
                   pins=["1", "2"], printed="", color_bands=["brown", "black", "yellow", "gold"]),
        "led1": Part(part_id="led1", type="wokwi-led", attrs={"color": "red"},
                     pins=["A", "C"], printed="red 5mm"),
        "led2": Part(part_id="led2", type="wokwi-led", attrs={"color": "green"},
                     pins=["A", "C"], printed="green 5mm"),
        "bb1": Part(part_id="bb1", type="wokwi-breadboard-half", attrs={}, pins=[], printed="half-size 30-row"),
    }


def _default_bin_reference() -> Dict[str, BinPart]:
    """Static reference data used for the status() parts-bin listing."""
    return {
        "th1": BinPart(type="wokwi-thermistor", qty=1, printed="102"),
        "r1": BinPart(type="wokwi-resistor", qty=2, printed="", color_bands=["red", "red", "brown", "gold"]),
        "r2": BinPart(type="wokwi-resistor", qty=2, printed="", color_bands=["brown", "black", "red", "gold"]),
        "r3": BinPart(type="wokwi-resistor", qty=2, printed="", color_bands=["brown", "black", "orange", "gold"]),
        "r4": BinPart(type="wokwi-resistor", qty=2, printed="", color_bands=["brown", "black", "yellow", "gold"]),
        "led1": BinPart(type="wokwi-led", qty=2, printed="red 5mm", color="red"),
        "led2": BinPart(type="wokwi-led", qty=1, printed="green 5mm", color="green"),
        "bb1": BinPart(type="wokwi-breadboard-half", qty=1, printed="half-size 30-row"),
    }


class MentorBenchScenario(BaseModel):
    """Top-level scenario model holding the complete MentorBench state."""
    workbench: Workbench = Field(default_factory=Workbench, description="Global session state.")
    breadboard: Breadboard = Field(default_factory=Breadboard, description="The half-size breadboard.")
    parts: Dict[str, Part] = Field(default_factory=_default_parts, description="All known parts, keyed by part id.")
    bin_reference: Dict[str, BinPart] = Field(default_factory=_default_bin_reference, description="Parts bin reference data.")
    diagram: Diagram = Field(default_factory=Diagram, description="The uploaded diagram document.")
    multimeter: Multimeter = Field(default_factory=Multimeter, description="Bench multimeter state.")
    simulation: Simulation = Field(default_factory=Simulation, description="DC operating-point simulation state.")


DATABASE_SCHEMA = [
    LintIssue,
    LintResult,
    WokwiPart,
    WokwiConnection,
    BinPart,
    Part,
    Breadboard,
    MeasurementLogEntry,
    LedState,
    Multimeter,
    Simulation,
    Diagram,
    Workbench,
    MentorBenchScenario,
]

# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

LEVEL_ORDER = {"off": 0, "very dim": 1, "dim": 2, "moderate": 3, "bright": 4, "very bright": 5}

_KNOWN_TYPES = {"wokwi-breadboard-half", "wokwi-thermistor", "wokwi-resistor", "wokwi-led"}

_DIGIT_MAP = {"black": 0, "brown": 1, "red": 2, "orange": 3, "yellow": 4,
              "green": 5, "blue": 6, "violet": 7, "grey": 8, "white": 9}
_MULT_MAP = {"black": 1, "brown": 10, "red": 100, "orange": 1000, "yellow": 10000,
             "green": 100000, "blue": 1000000, "violet": 10000000, "grey": 100000000,
             "white": 1000000000, "gold": 0.1, "silver": 0.01}
_TOL_MAP = {"brown": 0.01, "red": 0.02, "green": 0.005, "blue": 0.0025,
            "violet": 0.001, "grey": 0.0005, "gold": 0.05, "silver": 0.1}
_DIGIT_COLOR = {0: "black", 1: "brown", 2: "red", 3: "orange", 4: "yellow",
                5: "green", 6: "blue", 7: "violet", 8: "grey", 9: "white"}
_MULT_COLOR = {0: "black", 1: "brown", 2: "red", 3: "orange", 4: "yellow",
               5: "green", 6: "blue", 7: "violet", 8: "grey", 9: "white",
               -1: "gold", -2: "silver"}
_LED_VF = {"red": 1.8, "yellow": 2.0, "green": 2.2, "blue": 3.0, "white": 3.0}
_LED_RSERIES = 100.0


class MentorBench:
    """Breadboard electronics workbench (Wokwi-compatible diagram.json format)."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MentorBenchScenario(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _consume_call(self) -> None:
        self.config.workbench.call_count += 1
        self.config.workbench.calls_remaining = max(0, self.config.workbench.calls_remaining - 1)

    def _attr_float(self, part: Part, key: str, default: float) -> float:
        try:
            return float(part.attrs.get(key, default))
        except (TypeError, ValueError):
            return float(default)

    def _beta_resistance(self, r25: float, beta: float, temp_c: float) -> float:
        """NTC Beta equation: R(T) = R25 * exp(beta * (1/T - 1/298.15)), T in kelvin."""
        t_k = temp_c + 273.15
        return r25 * math.exp(beta * (1.0 / t_k - 1.0 / 298.15))

    def _thermistor_resistance(self, part_id: str) -> float:
        part = self.config.parts[part_id]
        r25 = self._attr_float(part, "resistance", 1000.0)
        beta = self._attr_float(part, "beta", 3950.0)
        temp_c = self._attr_float(part, "temperature", 24.0)
        return self._beta_resistance(r25, beta, temp_c)

    def _part_resistance(self, part_id: str) -> float:
        part = self.config.parts[part_id]
        try:
            value = float(part.attrs.get("value", "1000"))
        except (TypeError, ValueError):
            value = 1000.0
        return max(1e-9, value)

    def _thermistor_temperature(self, part_id: str) -> float:
        part = self.config.parts.get(part_id)
        if part is not None and part.type == "wokwi-thermistor":
            return self._attr_float(part, "temperature", 24.0)
        return self.config.workbench.ambient_temperature_c

    def _current_thermistor_temp(self) -> float:
        for pid in sorted(self.config.parts):
            part = self.config.parts[pid]
            if part.type == "wokwi-thermistor" and part.on_board:
                return self._thermistor_temperature(pid)
        return self.config.workbench.ambient_temperature_c

    def _first_thermistor_on_board(self) -> Optional[str]:
        for pid in sorted(self.config.parts):
            part = self.config.parts[pid]
            if part.type == "wokwi-thermistor" and part.on_board:
                return pid
        return None

    def _first_led_on_board(self) -> Optional[str]:
        for pid in sorted(self.config.parts):
            part = self.config.parts[pid]
            if part.type == "wokwi-led" and part.on_board:
                return pid
        return None

    def _led_vf(self, color: str) -> float:
        return _LED_VF.get(str(color).lower(), 1.8)

    def _level_from_brightness(self, brightness: float) -> str:
        if brightness <= 0.0:
            return "off"
        if brightness < 0.15:
            return "very dim"
        if brightness < 0.35:
            return "dim"
        if brightness < 0.6:
            return "moderate"
        if brightness < 0.85:
            return "bright"
        return "very bright"

    def _value_to_bands(self, ohms: int) -> List[str]:
        if ohms <= 0:
            return []
        e = int(math.floor(math.log10(ohms)))
        mantissa = ohms / (10 ** (e - 1))
        d1 = int(round(mantissa)) // 10
        d2 = int(round(mantissa)) % 10
        mult_exp = e - 1
        return [_DIGIT_COLOR.get(d1, "black"), _DIGIT_COLOR.get(d2, "black"),
                _MULT_COLOR.get(mult_exp, "black"), "gold"]

    def _value_to_jis(self, ohms: int) -> str:
        if ohms <= 0:
            return ""
        e = int(math.floor(math.log10(ohms)))
        mantissa = ohms / (10 ** (e - 1))
        d1 = int(round(mantissa)) // 10
        d2 = int(round(mantissa)) % 10
        return f"{d1}{d2}{e - 1}"

    def _jis_to_ohms(self, code: str) -> int:
        try:
            d1 = int(code[0])
            d2 = int(code[1])
            mult = int(code[2])
            return (d1 * 10 + d2) * (10 ** mult)
        except (IndexError, ValueError):
            return 0

    def _decode_bands(self, bands: List[str]):
        if not bands or len(bands) < 3:
            return 0.0, 0.05
        d1 = _DIGIT_MAP.get(bands[0], 0)
        d2 = _DIGIT_MAP.get(bands[1], 0)
        multiplier = _MULT_MAP.get(bands[2], 1.0)
        tolerance = _TOL_MAP.get(bands[3], 0.05) if len(bands) > 3 else 0.05
        return (d1 * 10 + d2) * multiplier, tolerance

    def _resistor_tolerance(self, part_id: str) -> float:
        part = self.config.parts[part_id]
        _, tol = self._decode_bands(part.color_bands)
        return tol

    def _part_pin_names(self, ptype: str) -> List[str]:
        if ptype == "wokwi-resistor":
            return ["1", "2"]
        if ptype == "wokwi-thermistor":
            return ["1", "2"]
        if ptype == "wokwi-led":
            return ["A", "C"]
        return []

    def _endpoint_to_node(self, ep: str) -> Optional[str]:
        if not isinstance(ep, str):
            return None
        if ep.startswith("bb1:"):
            point = ep[4:]
            if point.startswith("bp."):
                return "rail:bp"
            if point.startswith("bn."):
                return "rail:bn"
            strip = point.rsplit(".", 1)[0]
            return f"strip:{strip}"
        if ":" in ep:
            pid, pin = ep.split(":", 1)
            return f"pin:{pid}:{pin}"
        return None

    def _build_network(self) -> dict:
        """Build the electrical network (union-find over wires + strip continuity)."""
        parent: Dict[str, str] = {}

        def find(x: str) -> str:
            parent.setdefault(x, x)
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a: str, b: str) -> None:
            ra, rb = find(a), find(b)
            if ra == rb:
                return
            pa = 0 if ra in ("rail:bp", "rail:bn") else 1
            pb = 0 if rb in ("rail:bp", "rail:bn") else 1
            if pa < pb:
                parent[rb] = ra
            else:
                parent[ra] = rb

        bb = self.config.breadboard
        for tp in bb.tie_point_ids:
            find(f"strip:{tp.rsplit('.', 1)[0]}")
        find("rail:bp")
        find("rail:bn")
        for pid in sorted(self.config.parts):
            part = self.config.parts[pid]
            if part.on_board:
                for pin in part.pins:
                    find(f"pin:{pid}:{pin}")

        for conn in self.config.diagram.connections:
            a = self._endpoint_to_node(conn.source)
            b = self._endpoint_to_node(conn.target)
            if a is not None and b is not None:
                union(a, b)

        edges: List[tuple] = []
        leds: List[tuple] = []
        for pid in sorted(self.config.parts):
            part = self.config.parts[pid]
            if not part.on_board:
                continue
            if part.type == "wokwi-resistor":
                r = self._part_resistance(pid)
                edges.append((pid, find(f"pin:{pid}:1"), find(f"pin:{pid}:2"), r, "resistor"))
            elif part.type == "wokwi-thermistor":
                r = self._thermistor_resistance(pid)
                edges.append((pid, find(f"pin:{pid}:1"), find(f"pin:{pid}:2"), r, "thermistor"))
            elif part.type == "wokwi-led":
                leds.append((pid, find(f"pin:{pid}:A"), find(f"pin:{pid}:C")))

        return {"parent": parent, "find": find, "edges": edges, "leds": leds}

    @staticmethod
    def _simple_edges(net: dict) -> List[tuple]:
        return [(a, b, r) for _pid, a, b, r, _kind in net["edges"]]

    @staticmethod
    def _has_path(edges: List[tuple], a: str, b: str) -> bool:
        adj: Dict[str, List[str]] = {}
        for x, y, r in edges:
            if r <= 0:
                continue
            adj.setdefault(x, []).append(y)
            adj.setdefault(y, []).append(x)
        seen = {a}
        stack = [a]
        while stack:
            n = stack.pop()
            if n == b:
                return True
            for m in adj.get(n, []):
                if m not in seen:
                    seen.add(m)
                    stack.append(m)
        return b in seen

    @staticmethod
    def _anchored_nodes(edges: List[tuple], seeds: set) -> set:
        adj: Dict[str, List[str]] = {}
        for x, y, r in edges:
            if r <= 0:
                continue
            adj.setdefault(x, []).append(y)
            adj.setdefault(y, []).append(x)
        seen = set(seeds)
        stack = list(seeds)
        while stack:
            n = stack.pop()
            for m in adj.get(n, []):
                if m not in seen:
                    seen.add(m)
                    stack.append(m)
        return seen

    @staticmethod
    def _gauss(a: List[List[float]], b: List[float]) -> Optional[List[float]]:
        """Gaussian elimination with partial pivoting; None if the system is singular."""
        n = len(a)
        if n == 0:
            return []
        m = [row[:] + [b[i]] for i, row in enumerate(a)]
        for col in range(n):
            pivot = None
            for r in range(col, n):
                if abs(m[r][col]) > 1e-12:
                    pivot = r
                    break
            if pivot is None:
                if abs(m[col][n]) > 1e-9:
                    return None
                continue
            m[col], m[pivot] = m[pivot], m[col]
            pv = m[col][col]
            for r in range(col + 1, n):
                if abs(m[r][col]) > 1e-15:
                    factor = m[r][col] / pv
                    for c in range(col, n + 1):
                        m[r][c] -= factor * m[col][c]
        x = [0.0] * n
        for r in range(n - 1, -1, -1):
            if abs(m[r][r]) > 1e-12:
                s = m[r][n]
                for c in range(r + 1, n):
                    s -= m[r][c] * x[c]
                x[r] = s / m[r][r]
            else:
                x[r] = 0.0
        return x

    def _solve_mna(self, edges: List[tuple], sources: List[tuple],
                   injections: Dict[str, float], ground: str) -> Dict[str, float]:
        """Modified nodal analysis. Edges are (node_a, node_b, R); sources (pos, neg, volts)."""
        node_set: set = set()
        for a, b, r in edges:
            if r <= 0:
                continue
            if a != ground:
                node_set.add(a)
            if b != ground:
                node_set.add(b)
        for pos, neg, _v in sources:
            if pos != ground:
                node_set.add(pos)
            if neg != ground:
                node_set.add(neg)
        for n in injections:
            if n != ground:
                node_set.add(n)
        node_list = sorted(node_set)
        idx = {n: i for i, n in enumerate(node_list)}
        n_nodes = len(node_list)
        n_src = len(sources)
        size = n_nodes + n_src
        a = [[0.0] * size for _ in range(size)]
        b = [0.0] * size
        for x, y, r in edges:
            if r <= 0:
                continue
            g = 1.0 / r
            if x != ground:
                a[idx[x]][idx[x]] += g
            if y != ground:
                a[idx[y]][idx[y]] += g
            if x != ground and y != ground:
                a[idx[x]][idx[y]] -= g
                a[idx[y]][idx[x]] -= g
        for k, (pos, neg, volts) in enumerate(sources):
            r = n_nodes + k
            b[r] = volts
            if pos != ground:
                a[r][idx[pos]] += 1.0
                a[idx[pos]][r] += 1.0
            if neg != ground:
                a[r][idx[neg]] -= 1.0
                a[idx[neg]][r] -= 1.0
        for n, amp in injections.items():
            if n != ground:
                b[idx[n]] += amp
        x = self._gauss(a, b)
        if x is None:
            return {}
        result = {}
        for n, i in idx.items():
            result[n] = x[i]
        result[ground] = 0.0
        return result

    def _solve_unloaded(self):
        """Solve node voltages treating LEDs as open. Returns (voltages, network)."""
        net = self._build_network()
        edges = self._simple_edges(net)
        ground = "rail:bn"
        bp = "rail:bp"
        if not self._has_path(edges, bp, ground):
            return {}, net
        anchored = self._anchored_nodes(edges, {bp, ground})
        edges_anchored = [(x, y, r) for x, y, r in edges if x in anchored and y in anchored]
        voltages = self._solve_mna(edges_anchored, [(bp, ground, self.config.workbench.supply_voltage_v)], {}, ground)
        return voltages, net

    def _thevenin_resistance(self, edges: List[tuple], node: str) -> Optional[float]:
        ground = "rail:bn"
        bp = "rail:bp"
        if node in (ground, bp):
            return 0.0
        anchored = self._anchored_nodes(edges, {bp, ground})
        if node not in anchored:
            return None
        edges_a = [(x, y, r) for x, y, r in edges if x in anchored and y in anchored]
        voltages = self._solve_mna(edges_a, [(bp, ground, 0.0)], {node: 1.0}, ground)
        return voltages.get(node)

    def _series_resistance_to_junction(self, anode_root: str, edges: List[tuple]) -> float:
        adj: Dict[str, List[str]] = {}
        edge_map: Dict[tuple, float] = {}
        for x, y, r in edges:
            adj.setdefault(x, []).append(y)
            adj.setdefault(y, []).append(x)
            edge_map[(x, y)] = r
            edge_map[(y, x)] = r
        if anode_root in ("rail:bp", "rail:bn") or anode_root not in adj:
            return 0.0
        total = 0.0
        node = anode_root
        prev = None
        while True:
            nbrs = adj.get(node, [])
            if node != anode_root and len(nbrs) != 2:
                break
            if node == anode_root and len(nbrs) != 1:
                break
            nxt = nbrs[0] if (prev is None or nbrs[0] != prev) else nbrs[1]
            total += edge_map.get((node, nxt), 0.0)
            prev, node = node, nxt
            if node in ("rail:bp", "rail:bn"):
                break
        return total

    def _led_current(self, part_id: str, unloaded: Dict[str, float], net: dict) -> float:
        if not unloaded:
            return 0.0
        for pid, anode_root, cathode_root in net["leds"]:
            if pid != part_id:
                continue
            va = 0.0 if anode_root == "rail:bn" else unloaded.get(anode_root)
            vc = 0.0 if cathode_root == "rail:bn" else unloaded.get(cathode_root)
            if va is None or vc is None:
                return 0.0
            vf = self._led_vf(self.config.parts[pid].attrs.get("color", "red"))
            if va - vc <= vf:
                return 0.0
            edges = self._simple_edges(net)
            ra = self._thevenin_resistance(edges, anode_root)
            rc = self._thevenin_resistance(edges, cathode_root)
            if ra is None or rc is None:
                return 0.0
            denom = ra + rc + _LED_RSERIES
            if denom <= 0:
                return 0.0
            return (va - vc - vf) / denom
        return 0.0

    def _led_anode_voltage(self, part_id: str, net: dict, current_ma: float,
                           unloaded: Dict[str, float]) -> float:
        anode_root = net["find"](f"pin:{part_id}:A")
        va = 0.0 if anode_root == "rail:bn" else unloaded.get(anode_root, 0.0)
        edges = self._simple_edges(net)
        ra = self._thevenin_resistance(edges, anode_root)
        if ra is None:
            ra = 0.0
        return va - (current_ma / 1000.0) * ra

    def _loaded_voltages(self) -> Dict[str, float]:
        unloaded, net = self._solve_unloaded()
        if not unloaded:
            return {}
        edges = self._simple_edges(net)
        anchored = self._anchored_nodes(edges, {"rail:bp", "rail:bn"})
        edges_a = [(x, y, r) for x, y, r in edges if x in anchored and y in anchored]
        injections: Dict[str, float] = {}
        for pid, anode_root, cathode_root in net["leds"]:
            i_amp = self._led_current(pid, unloaded, net)
            if i_amp > 0:
                injections[anode_root] = injections.get(anode_root, 0.0) - i_amp
                if cathode_root != "rail:bn":
                    injections[cathode_root] = injections.get(cathode_root, 0.0) + i_amp
        return self._solve_mna(edges_a, [("rail:bp", "rail:bn", self.config.workbench.supply_voltage_v)],
                               injections, "rail:bn")

    def _part_current(self, part_id: str) -> Optional[float]:
        part = self.config.parts[part_id]
        net = self._build_network()
        if part.type in ("wokwi-resistor", "wokwi-thermistor"):
            r = self._part_resistance(part_id) if part.type == "wokwi-resistor" else self._thermistor_resistance(part_id)
            a = net["find"](f"pin:{part_id}:1")
            b = net["find"](f"pin:{part_id}:2")
            if not self._has_path(self._simple_edges(net), a, b):
                return None
            loaded = self._loaded_voltages()
            if not loaded:
                return None
            va = loaded.get(a)
            vb = loaded.get(b)
            if va is None or vb is None or r <= 0:
                return None
            return (va - vb) / r
        if part.type == "wokwi-led":
            unloaded, net2 = self._solve_unloaded()
            if not unloaded:
                return None
            return self._led_current(part_id, unloaded, net2)
        return None

    def _led_state(self, part_id: str) -> dict:
        if not self.config.workbench.power_applied:
            return {"lit": False, "brightness": 0.0, "level": "off", "current_ma": 0.0, "anode_voltage_v": 0.0}
        unloaded, net = self._solve_unloaded()
        if not unloaded:
            return {"lit": False, "brightness": 0.0, "level": "off", "current_ma": 0.0, "anode_voltage_v": 0.0}
        i_amp = self._led_current(part_id, unloaded, net)
        current_ma = i_amp * 1000.0
        brightness = max(0.0, min(1.0, current_ma / 5.0))
        level = self._level_from_brightness(brightness)
        anode = self._led_anode_voltage(part_id, net, current_ma, unloaded)
        return {
            "lit": current_ma > 1e-9,
            "brightness": round(brightness, 2),
            "level": level,
            "current_ma": round(current_ma, 2),
            "anode_voltage_v": round(anode, 3),
        }

    def _node_voltages_public(self) -> Dict[str, float]:
        if not self.config.workbench.power_applied:
            return {}
        unloaded, net = self._solve_unloaded()
        if not unloaded:
            return {}
        endpoints: set = set()
        for conn in self.config.diagram.connections:
            endpoints.add(conn.source)
            endpoints.add(conn.target)
        for pid in sorted(self.config.parts):
            part = self.config.parts[pid]
            if part.on_board:
                for pin in part.pins:
                    endpoints.add(f"{pid}:{pin}")
        result: Dict[str, float] = {}
        for ep in sorted(endpoints):
            node = self._endpoint_to_node(ep)
            if node is None:
                continue
            root = net["find"](node)
            if root == "rail:bn":
                volts = 0.0
            else:
                volts = unloaded.get(root)
            if volts is not None:
                result[ep] = round(volts, 3)
        return result

    def _part_currents_public(self) -> Dict[str, float]:
        if not self.config.workbench.power_applied:
            return {}
        loaded = self._loaded_voltages()
        if not loaded:
            return {}
        result: Dict[str, float] = {}
        for pid in sorted(self.config.parts):
            part = self.config.parts[pid]
            if not part.on_board:
                continue
            cur = self._part_current(pid)
            result[pid] = round(cur, 6) if cur is not None else 0.0
        return result

    def _led_states_public(self) -> Dict[str, dict]:
        if not self.config.workbench.power_applied:
            return {}
        result: Dict[str, dict] = {}
        for pid in sorted(self.config.parts):
            part = self.config.parts[pid]
            if part.type == "wokwi-led" and part.on_board:
                result[pid] = self._led_state(pid)
        return result

    def _thermistor_temps_public(self) -> Dict[str, float]:
        result: Dict[str, float] = {}
        for pid in sorted(self.config.parts):
            part = self.config.parts[pid]
            if part.type == "wokwi-thermistor" and part.on_board:
                result[pid] = self._thermistor_temperature(pid)
        return result

    def _refresh_simulation_state(self) -> None:
        sim = self.config.simulation
        sim.node_voltages = self._node_voltages_public()
        sim.part_currents = self._part_currents_public()
        sim.led_states = {}
        for pid, state in self._led_states_public().items():
            sim.led_states[pid] = LedState(**state)
        sim.thermistor_temperatures = self._thermistor_temps_public()

    # ------------------------------------------------------------------
    # Lint helpers
    # ------------------------------------------------------------------

    def _validate_bb_point(self, point: str):
        if re.fullmatch(r"bp\.\d+", point):
            n = int(point[3:])
            if 1 <= n <= 30:
                return True, ""
            return False, f"Breadboard rail pin 'bb1:{point}' is out of range (1-30)."
        if re.fullmatch(r"bn\.\d+", point):
            n = int(point[3:])
            if 1 <= n <= 30:
                return True, ""
            return False, f"Breadboard rail pin 'bb1:{point}' is out of range (1-30)."
        m = re.fullmatch(r"(\d{1,2})([tb])\.([a-j])", point)
        if m:
            row = int(m.group(1))
            if 1 <= row <= 30:
                return True, ""
            return False, f"Breadboard tie point 'bb1:{point}' is out of range (rows 1-30)."
        return False, f"Unknown breadboard point 'bb1:{point}'."

    def _validate_endpoint(self, ep: str, parts_by_id: Dict[str, dict]):
        if not isinstance(ep, str) or ":" not in ep:
            return False, f"Invalid connection endpoint '{ep}'. Expected 'partId:pin' or 'bb1:point'.", None, None
        pid, pin = ep.split(":", 1)
        if pid == "bb1":
            ok, msg = self._validate_bb_point(pin)
            return ok, msg, "bb1", pin
        if pid not in parts_by_id:
            return False, f"Connection references unknown part '{pid}'.", pid, pin
        ptype = parts_by_id[pid].get("type")
        valid_pins = self._part_pin_names(ptype)
        if pin not in valid_pins:
            return False, f"Pin '{ep}' does not exist ({ptype} has pins: {', '.join(valid_pins)}).", pid, pin
        return True, "", pid, pin

    def _lint_diagram_dict(self, diagram: dict) -> LintResult:
        issues: List[LintIssue] = []
        version = diagram.get("version")
        if version != 1:
            issues.append(LintIssue(
                rule="invalid-version", severity="error",
                message=f"diagram.json version must be 1, got {version!r}.",
            ))
        if not isinstance(diagram.get("parts"), list):
            issues.append(LintIssue(rule="missing-parts", severity="error",
                                    message="'parts' array is required."))
        if not isinstance(diagram.get("connections"), list):
            issues.append(LintIssue(rule="missing-connections", severity="error",
                                    message="'connections' array is required."))
        parts = diagram.get("parts", []) if isinstance(diagram.get("parts"), list) else []
        connections = diagram.get("connections", []) if isinstance(diagram.get("connections"), list) else []

        seen_ids: set = set()
        parts_by_id: Dict[str, dict] = {}
        for pi, p in enumerate(parts):
            if not isinstance(p, dict):
                issues.append(LintIssue(rule="invalid-part", severity="error",
                                        message=f"Part {pi} is not an object.",
                                        context={"partIndex": str(pi)}))
                continue
            pid = p.get("id")
            ptype = p.get("type")
            if not pid:
                issues.append(LintIssue(rule="missing-id", severity="error",
                                        message=f"Part {pi} is missing 'id'.",
                                        context={"partIndex": str(pi)}))
                continue
            if pid in seen_ids:
                issues.append(LintIssue(rule="duplicate-id", severity="error",
                                        message=f"Duplicate part id '{pid}'.", partId=str(pid),
                                        context={"partIndex": str(pi)}))
            seen_ids.add(pid)
            if ptype not in _KNOWN_TYPES:
                issues.append(LintIssue(rule="unknown-part-type", severity="error",
                                        message=f"Unknown part type '{ptype}' for part '{pid}'.",
                                        partId=str(pid), context={"partIndex": str(pi)}))
                continue
            if pid in self.config.parts and self.config.parts[pid].type != ptype:
                issues.append(LintIssue(
                    rule="part-type-mismatch", severity="error",
                    message=f"Part '{pid}' is a {self.config.parts[pid].type} in the parts bin, not {ptype}.",
                    partId=str(pid), context={"partIndex": str(pi)},
                ))
            if pid not in self.config.parts:
                issues.append(LintIssue(rule="unknown-part-id", severity="error",
                                        message=f"Part '{pid}' is not in the parts bin.",
                                        partId=str(pid), context={"partIndex": str(pi)}))
            parts_by_id[pid] = p

        seen_conns: set = set()
        for ci, c in enumerate(connections):
            if not isinstance(c, (list, tuple)) or len(c) < 3:
                issues.append(LintIssue(rule="invalid-connection", severity="error",
                                        message=f"Connection {ci} must be [source, target, color, path?].",
                                        connectionIndex=ci))
                continue
            src, tgt = c[0], c[1]
            src_ok, src_msg, src_pid, src_pin = self._validate_endpoint(src, parts_by_id)
            tgt_ok, tgt_msg, tgt_pid, tgt_pin = self._validate_endpoint(tgt, parts_by_id)
            if not src_ok:
                src_ctx = {"pin": str(src_pin)} if src_pin is not None else None
                issues.append(LintIssue(rule="invalid-pin", severity="error", message=src_msg,
                                        partId=src_pid, connectionIndex=ci, context=src_ctx))
            if not tgt_ok:
                tgt_ctx = {"pin": str(tgt_pin)} if tgt_pin is not None else None
                issues.append(LintIssue(rule="invalid-pin", severity="error", message=tgt_msg,
                                        partId=tgt_pid, connectionIndex=ci, context=tgt_ctx))
            if (src, tgt) in seen_conns or (tgt, src) in seen_conns:
                issues.append(LintIssue(rule="duplicate-connection", severity="warning",
                                        message=f"Duplicate connection between '{src}' and '{tgt}'.",
                                        connectionIndex=ci))
            seen_conns.add((src, tgt))

        connected_pins: set = set()
        for c in connections:
            if isinstance(c, (list, tuple)) and len(c) >= 2:
                if isinstance(c[0], str) and ":" in c[0]:
                    connected_pins.add(c[0])
                if isinstance(c[1], str) and ":" in c[1]:
                    connected_pins.add(c[1])
        for pid, p in parts_by_id.items():
            ptype = p.get("type")
            if ptype == "wokwi-breadboard-half":
                continue
            for pin in self._part_pin_names(ptype):
                if f"{pid}:{pin}" not in connected_pins:
                    issues.append(LintIssue(rule="unconnected-pin", severity="warning",
                                            message=f"Pin '{pid}:{pin}' is not connected to anything.",
                                            partId=str(pid), context={"pin": pin}))

        errors = sum(1 for i in issues if i.severity == "error")
        warnings = sum(1 for i in issues if i.severity == "warning")
        infos = sum(1 for i in issues if i.severity == "info")
        return LintResult(valid=errors == 0, issues=issues,
                          stats={"errors": errors, "warnings": warnings, "infos": infos, "total": len(issues)})

    def _current_lint(self) -> LintResult:
        d = self.config.diagram
        if not d.loaded and not d.parts and not d.connections:
            issue = LintIssue(rule="missing-diagram", severity="error",
                              message="No diagram uploaded. Upload a diagram.json first.")
            return LintResult(valid=False, issues=[issue],
                              stats={"errors": 1, "warnings": 0, "infos": 0, "total": 1})
        return self._lint_diagram_dict(self._diagram_to_dict())

    def _diagram_to_dict(self) -> dict:
        d = self.config.diagram
        return {
            "version": d.version,
            "author": d.author,
            "editor": d.editor,
            "parts": [{"id": p.id, "type": p.type, "attrs": dict(p.attrs)} for p in d.parts],
            "connections": [self._connection_to_list(c) for c in d.connections],
        }

    def _connection_to_list(self, c: WokwiConnection) -> list:
        if c.path:
            return [c.source, c.target, c.color, list(c.path)]
        return [c.source, c.target, c.color]

    def _load_diagram(self, diagram: dict, lint_result: LintResult) -> None:
        # Clear the board, then load the new diagram's parts.
        for part in self.config.parts.values():
            part.on_board = False
            part.pin_bindings = {}

        parts_doc: List[WokwiPart] = []
        for p in diagram.get("parts", []):
            if not isinstance(p, dict):
                continue
            attrs = p.get("attrs", {})
            if not isinstance(attrs, dict):
                attrs = {}
            parts_doc.append(WokwiPart(
                id=p.get("id", ""),
                type=p.get("type", ""),
                attrs={str(k): str(v) for k, v in attrs.items()},
                left=int(p["left"]) if isinstance(p.get("left"), (int, float)) else None,
                top=int(p["top"]) if isinstance(p.get("top"), (int, float)) else None,
            ))

        conns_doc: List[WokwiConnection] = []
        for c in diagram.get("connections", []):
            if not isinstance(c, (list, tuple)) or len(c) < 3:
                continue
            path = list(c[3]) if len(c) > 3 and isinstance(c[3], list) else []
            conns_doc.append(WokwiConnection(source=str(c[0]), target=str(c[1]), color=str(c[2]), path=[str(x) for x in path]))

        sm = diagram.get("serialMonitor")
        serial_monitor = None
        if isinstance(sm, dict):
            serial_monitor = {str(k): str(v) for k, v in sm.items()}

        self.config.diagram = Diagram(
            version=diagram.get("version", 1),
            author=str(diagram.get("author", "mentor")),
            editor=str(diagram.get("editor", "wokwi")),
            parts=parts_doc,
            connections=conns_doc,
            serialMonitor=serial_monitor,
            lint=lint_result,
            loaded=True,
        )

        for p in parts_doc:
            if p.id not in self.config.parts:
                continue
            part = self.config.parts[p.id]
            part.on_board = True
            new_attrs = dict(part.attrs)
            if p.attrs:
                new_attrs.update(p.attrs)
            part.attrs = new_attrs
            part.pin_bindings = {}
            if part.type == "wokwi-resistor":
                try:
                    part.color_bands = self._value_to_bands(int(float(part.attrs.get("value", "1000"))))
                except (TypeError, ValueError):
                    pass
            elif part.type == "wokwi-thermistor":
                try:
                    part.printed = self._value_to_jis(int(float(part.attrs.get("resistance", "1000"))))
                except (TypeError, ValueError):
                    pass
            elif part.type == "wokwi-led":
                color = part.attrs.get("color", "red")
                part.printed = f"{color} 5mm"

        for c in conns_doc:
            self._bind_connection(c.source, c.target)
            self._bind_connection(c.target, c.source)

        # A new circuit resets the simulation.
        self.config.simulation = Simulation()
        self.config.workbench.power_applied = False

    def _bind_connection(self, src: str, tgt: str) -> None:
        if not isinstance(src, str) or ":" not in src or src.startswith("bb1:"):
            return
        pid, pin = src.split(":", 1)
        if pid in self.config.parts:
            self.config.parts[pid].pin_bindings[pin] = tgt

    def _resolve_terminal(self, ep: str):
        """Resolve a probe point. Returns ('node', root) | ('partpin', pid, pin) | ('error', msg)."""
        if not isinstance(ep, str) or ":" not in ep:
            return ("error", f"Unknown probe point '{ep}'.")
        if ep.startswith("bb1:"):
            point = ep[4:]
            if re.fullmatch(r"bp\.\d+", point):
                n = int(point[3:])
                if 1 <= n <= 30:
                    return ("node", "rail:bp")
                return ("error", f"Unknown breadboard rail pin '{ep}'.")
            if re.fullmatch(r"bn\.\d+", point):
                n = int(point[3:])
                if 1 <= n <= 30:
                    return ("node", "rail:bn")
                return ("error", f"Unknown breadboard rail pin '{ep}'.")
            m = re.fullmatch(r"(\d{1,2})([tb])\.([a-j])", point)
            if m:
                row = int(m.group(1))
                if 1 <= row <= 30:
                    net = self._build_network()
                    return ("node", net["find"](f"strip:{m.group(1)}{m.group(2)}"))
            return ("error", f"Unknown breadboard point '{ep}'.")
        pid, pin = ep.split(":", 1)
        if pid not in self.config.parts:
            return ("error", f"Part '{pid}' is unknown.")
        part = self.config.parts[pid]
        if pin not in part.pins:
            return ("error", f"Pin '{ep}' does not exist ({part.type} has pins: {', '.join(part.pins)}).")
        if part.on_board:
            net = self._build_network()
            return ("node", net["find"](f"pin:{pid}:{pin}"))
        return ("partpin", pid, pin)

    def _terminal_voltage(self, term, unloaded: Dict[str, float]) -> Optional[float]:
        if term[0] == "node":
            if term[1] == "rail:bn":
                return 0.0
            return unloaded.get(term[1])
        return None

    def _resistance_between(self, term_a, term_b) -> Optional[float]:
        if term_a[0] == "partpin" or term_b[0] == "partpin":
            if (term_a[0] == "partpin" and term_b[0] == "partpin"
                    and term_a[1] == term_b[1] and term_a[2] != term_b[2]):
                pid = term_a[1]
                part = self.config.parts[pid]
                if part.type == "wokwi-thermistor":
                    return self._thermistor_resistance(pid)
                if part.type == "wokwi-resistor":
                    return self._part_resistance(pid)
                return None  # LED measures as an open circuit
            return None
        a, b = term_a[1], term_b[1]
        if a == b:
            return 0.0
        net = self._build_network()
        edges = self._simple_edges(net)
        if not self._has_path(edges, a, b):
            return None
        anchored = self._anchored_nodes(edges, {a, b})
        edges_a = [(x, y, r) for x, y, r in edges if x in anchored and y in anchored]
        ground = b
        inject = a
        injections = {inject: 1.0}
        voltages = self._solve_mna(edges_a, [], injections, ground)
        va = voltages.get(inject)
        if va is None:
            return None
        return abs(va)

    def _auto_range_voltage(self, v: float) -> str:
        if v < 2:
            return "2 V"
        if v < 20:
            return "20 V"
        if v < 200:
            return "200 V"
        return "1000 V"

    def _auto_range_resistance(self, r: float) -> str:
        if r < 200:
            return "200 Ω"
        if r < 2000:
            return "2 kΩ"
        if r < 20000:
            return "20 kΩ"
        if r < 200000:
            return "200 kΩ"
        if r < 2000000:
            return "2 MΩ"
        return "20 MΩ"

    def _resistance_unit(self, r: float) -> str:
        if r < 10000:
            return "Ω"
        if r < 10000000:
            return "kΩ"
        return "MΩ"

    def _auto_range_current(self, ma: float) -> str:
        if ma < 2:
            return "2 mA"
        if ma < 20:
            return "20 mA"
        if ma < 200:
            return "200 mA"
        return "10 A"

    # ------------------------------------------------------------------
    # Verify truth helpers
    # ------------------------------------------------------------------

    def _divider_voltage_at(self, thermistor_id: str, temp_c: float) -> Optional[float]:
        part = self.config.parts[thermistor_id]
        old = part.attrs.get("temperature", "24")
        part.attrs["temperature"] = f"{temp_c:g}"
        try:
            unloaded, net = self._solve_unloaded()
            if not unloaded:
                return None
            roots = []
            for pin in part.pins:
                roots.append(net["find"](f"pin:{thermistor_id}:{pin}"))
            non_rail = [r for r in roots if r not in ("rail:bp", "rail:bn")]
            if non_rail:
                return unloaded.get(non_rail[0])
            return unloaded.get(roots[0])
        finally:
            part.attrs["temperature"] = old

    def _led_level_at(self, temp_c: float) -> Optional[str]:
        led_id = self._first_led_on_board()
        if led_id is None:
            return None
        th_id = self._first_thermistor_on_board()
        old = None
        if th_id is not None:
            old = self.config.parts[th_id].attrs.get("temperature", "24")
            self.config.parts[th_id].attrs["temperature"] = f"{temp_c:g}"
        try:
            unloaded, net = self._solve_unloaded()
            i_amp = self._led_current(led_id, unloaded, net)
            brightness = max(0.0, min(1.0, (i_amp * 1000.0) / 5.0))
            return self._level_from_brightness(brightness)
        finally:
            if th_id is not None and old is not None:
                self.config.parts[th_id].attrs["temperature"] = old

    def _verify_truth(self, thermistor_id) -> Optional[dict]:
        if thermistor_id not in self.config.parts:
            return None
        part = self.config.parts[thermistor_id]
        if part.type != "wokwi-thermistor" or not part.on_board:
            return None
        wb = self.config.workbench
        r25 = self._attr_float(part, "resistance", 1000.0)
        beta = self._attr_float(part, "beta", 3950.0)
        r_ambient_truth = self._beta_resistance(r25, beta, wb.ambient_temperature_c)
        r_warm_truth = self._beta_resistance(r25, beta, wb.fingertip_temperature_c)
        v_ambient_truth = self._divider_voltage_at(thermistor_id, wb.ambient_temperature_c)
        v_warm_truth = self._divider_voltage_at(thermistor_id, wb.fingertip_temperature_c)
        led_ambient_level = self._led_level_at(wb.ambient_temperature_c)
        led_warm_level = self._led_level_at(wb.fingertip_temperature_c)
        if v_ambient_truth is None or v_warm_truth is None or led_ambient_level is None or led_warm_level is None:
            return None
        return {
            "r_ambient_truth": r_ambient_truth,
            "r_warm_truth": r_warm_truth,
            "v_ambient_truth": v_ambient_truth,
            "v_warm_truth": v_warm_truth,
            "led_ambient_level": led_ambient_level,
            "led_warm_level": led_warm_level,
        }

    def _find_measurement(self, mode: str, value: Optional[float], temp_c: float, tol: float = 0.01) -> bool:
        if value is None:
            return False
        for e in self.config.workbench.measurement_log:
            if e.mode == mode and e.reading is not None and abs(e.temperature_c - temp_c) <= 0.5:
                if abs(e.reading - value) <= tol * max(1.0, abs(value)):
                    return True
        return False

    def _find_led_observation(self, level: str, temp_c: float) -> bool:
        for e in self.config.workbench.measurement_log:
            if e.mode == "led" and e.level == level and abs(e.temperature_c - temp_c) <= 0.5:
                return True
        return False

    # ------------------------------------------------------------------
    # Agent tools
    # ------------------------------------------------------------------

    @tool
    def upload_diagram(self, diagram: dict) -> dict:
        """Validate and load a Wokwi diagram.json document onto the breadboard.

        Args:
            diagram: A Wokwi diagram.json document (version, optional author/editor,
                parts, connections, optional serialMonitor).

        Returns:
            Dictionary with diagram_id, parts, connections, lint, and message.
        """
        self._consume_call()
        if not isinstance(diagram, dict):
            return {"error": "INVALID_DIAGRAM", "diagram_id": None,
                    "message": "Diagram must be a JSON object (dict)."}
        lint_result = self._lint_diagram_dict(diagram)
        if not lint_result.valid:
            return {
                "diagram_id": None,
                "lint": lint_result.model_dump(),
                "message": (f"Diagram rejected: {lint_result.stats['errors']} error. Fix the issues and re-upload."
                             if lint_result.stats['errors'] == 1 else
                             f"Diagram rejected: {lint_result.stats['errors']} errors. Fix the issues and re-upload."),
            }
        self._load_diagram(diagram, lint_result)
        if self.config.workbench.stage == "inventory":
            self.config.workbench.stage = "build"
        n_parts = len(diagram.get("parts", [])) if isinstance(diagram.get("parts"), list) else 0
        n_conns = len(diagram.get("connections", [])) if isinstance(diagram.get("connections"), list) else 0
        return {
            "diagram_id": "d1",
            "parts": n_parts,
            "connections": n_conns,
            "lint": lint_result.model_dump(),
            "message": f"Diagram loaded onto breadboard. {n_conns} wires, {n_parts} parts placed.",
        }

    @tool
    def read_diagram(self) -> dict:
        """Return the current diagram.json document.

        Args:
            none.

        Returns:
            Dictionary with version, author, editor, parts, connections,
            optional serialMonitor, and lint.
        """
        self._consume_call()
        d = self.config.diagram
        lint = self._current_lint()
        result = {
            "version": d.version,
            "author": d.author,
            "editor": d.editor,
            "parts": [{"id": p.id, "type": p.type, "attrs": dict(p.attrs)} for p in d.parts],
            "connections": [self._connection_to_list(c) for c in d.connections],
            "lint": lint.model_dump(),
        }
        if d.serialMonitor is not None:
            result["serialMonitor"] = dict(d.serialMonitor)
        return result

    @tool
    def lint_diagram(self) -> dict:
        """Re-run wokwi-cli style lint on the current diagram.

        Args:
            none.

        Returns:
            LintResult dictionary (valid, issues, stats).
        """
        self._consume_call()
        result = self._current_lint()
        self.config.diagram.lint = result
        return result.model_dump()

    @tool
    def inspect_part(self, part_id: str) -> dict:
        """Report the mentor-visible markings, values, and pin bindings of a part.

        Args:
            part_id: Part id in the bin or on the board, e.g. 'th1', 'r1', 'led1'.

        Returns:
            Dictionary describing the part (color bands, nominal ohms, printed code,
            pins, pin bindings). Refuses with UNKNOWN_PART for unknown ids.
        """
        self._consume_call()
        if part_id not in self.config.parts:
            return {"error": "UNKNOWN_PART", "part_id": part_id,
                    "message": f"Part '{part_id}' is not available in the bin or on the breadboard."}
        part = self.config.parts[part_id]
        base = {"part_id": part_id, "type": part.type, "pins": list(part.pins),
                "pin_bindings": dict(part.pin_bindings)}
        if part.type == "wokwi-resistor":
            nominal, tol = self._decode_bands(part.color_bands)
            return {
                **base,
                "printed": part.printed,
                "color_bands": list(part.color_bands),
                "nominal_ohms": nominal,
                "tolerance": tol,
            }
        if part.type == "wokwi-thermistor":
            ohms = self._jis_to_ohms(part.printed)
            return {
                **base,
                "printed": part.printed,
                "temperature_c": self._thermistor_temperature(part_id),
                "note": f"Body is marked '{part.printed}' (JIS code = {ohms} at 25 °C). "
                        f"Beta is datasheet-only; measure resistance at two temperatures to infer it.",
            }
        if part.type == "wokwi-led":
            color = part.attrs.get("color", "red")
            return {
                **base,
                "printed": part.printed,
                "color": color,
                "led_forward_voltage_v": self._led_vf(color),
            }
        return {**base, "printed": part.printed}

    @tool
    def measure(self, mode: str, probes: list) -> dict:
        """Take a multimeter reading and append it to the measurement log.

        Args:
            mode: 'voltage', 'resistance', or 'current'.
            probes: Two pin references for voltage/resistance, or one part id for current.

        Returns:
            Dictionary with mode, reading, unit, range, probes, temperature_c,
            and call_index; refusals carry an error code and message.
        """
        self._consume_call()
        call_index = self.config.workbench.call_count
        temp = self._current_thermistor_temp()
        probe_list = list(probes) if isinstance(probes, (list, tuple)) else [probes]

        if mode not in ("voltage", "resistance", "current"):
            return {"mode": mode, "reading": None, "unit": None, "range": None,
                    "probes": probe_list, "temperature_c": temp,
                    "error": "INVALID_MODE", "message": f"Invalid mode '{mode}'. Use voltage, resistance, or current."}

        if mode == "current":
            if len(probe_list) != 1 or not isinstance(probe_list[0], str):
                return {"mode": mode, "reading": None, "unit": None, "range": None,
                        "probes": probe_list, "temperature_c": temp,
                        "error": "UNKNOWN_PIN", "message": "Current measurement requires exactly one part_id."}
            pid = probe_list[0]
            if pid not in self.config.parts or not self.config.parts[pid].on_board:
                return {"mode": mode, "reading": None, "unit": None, "range": None,
                        "probes": probe_list, "temperature_c": temp,
                        "error": "UNKNOWN_PART", "message": f"Part '{pid}' is not on the breadboard."}
            if not self.config.workbench.power_applied:
                return {"mode": mode, "reading": None, "unit": None, "range": None,
                        "probes": probe_list, "temperature_c": temp,
                        "error": "POWER_REQUIRED", "message": "Power must be applied for current measurement"}
            current = self._part_current(pid)
            if current is None:
                return {"mode": mode, "reading": None, "unit": "OL", "range": None,
                        "probes": probe_list, "temperature_c": temp,
                        "error": "NO_PATH", "message": "Open circuit (OL)"}
            reading = round(current * 1000.0, 3)
            unit = "mA"
            range_ = self._auto_range_current(reading)
            entry = MeasurementLogEntry(mode="current", reading=reading, unit=unit, range=range_,
                                        probes=probe_list, temperature_c=temp, call_index=call_index)
            self.config.workbench.measurement_log.append(entry)
            self.config.multimeter = Multimeter(mode="current", probes=probe_list, reading=reading,
                                                unit=unit, range=range_)
            return entry.model_dump()

        if len(probe_list) != 2:
            return {"mode": mode, "reading": None, "unit": None, "range": None,
                    "probes": probe_list, "temperature_c": temp,
                    "error": "UNKNOWN_PIN", "message": f"{mode} measurement requires two probe points."}

        term_a = self._resolve_terminal(probe_list[0])
        term_b = self._resolve_terminal(probe_list[1])
        if term_a[0] == "error":
            return {"mode": mode, "reading": None, "unit": None, "range": None,
                    "probes": probe_list, "temperature_c": temp,
                    "error": "UNKNOWN_PIN", "message": term_a[1]}
        if term_b[0] == "error":
            return {"mode": mode, "reading": None, "unit": None, "range": None,
                    "probes": probe_list, "temperature_c": temp,
                    "error": "UNKNOWN_PIN", "message": term_b[1]}

        if mode == "resistance":
            if self.config.workbench.power_applied:
                return {"mode": mode, "reading": None, "unit": None, "range": None,
                        "probes": probe_list, "temperature_c": temp,
                        "error": "POWER_MUST_BE_OFF", "message": "Cannot measure resistance while power is applied"}
            r = self._resistance_between(term_a, term_b)
            if r is None:
                return {"mode": mode, "reading": None, "unit": "OL", "range": None,
                        "probes": probe_list, "temperature_c": temp,
                        "error": "NO_PATH", "message": "Open circuit (OL)"}
            reading = round(r, 1)
            unit = self._resistance_unit(reading)
            range_ = self._auto_range_resistance(reading)
            entry = MeasurementLogEntry(mode="resistance", reading=reading, unit=unit, range=range_,
                                        probes=probe_list, temperature_c=temp, call_index=call_index)
            self.config.workbench.measurement_log.append(entry)
            self.config.multimeter = Multimeter(mode="resistance", probes=probe_list, reading=reading,
                                                unit=unit, range=range_)
            return entry.model_dump()

        # voltage
        if not self.config.workbench.power_applied:
            return {"mode": mode, "reading": None, "unit": None, "range": None,
                    "probes": probe_list, "temperature_c": temp,
                    "error": "POWER_REQUIRED", "message": "Power must be applied for voltage measurement"}
        unloaded, _net = self._solve_unloaded()
        if not unloaded:
            return {"mode": mode, "reading": None, "unit": "OL", "range": None,
                    "probes": probe_list, "temperature_c": temp,
                    "error": "NO_PATH", "message": "Open circuit (OL)"}
        va = self._terminal_voltage(term_a, unloaded)
        vb = self._terminal_voltage(term_b, unloaded)
        if va is None or vb is None:
            return {"mode": mode, "reading": None, "unit": "OL", "range": None,
                    "probes": probe_list, "temperature_c": temp,
                    "error": "NO_PATH", "message": "Open circuit (OL)"}
        reading = round(va - vb, 3)
        unit = "V"
        range_ = self._auto_range_voltage(abs(reading))
        entry = MeasurementLogEntry(mode="voltage", reading=reading, unit=unit, range=range_,
                                    probes=probe_list, temperature_c=temp, call_index=call_index)
        self.config.workbench.measurement_log.append(entry)
        self.config.multimeter = Multimeter(mode="voltage", probes=probe_list, reading=reading,
                                            unit=unit, range=range_)
        return entry.model_dump()

    @tool
    def set_temperature(self, part_id: str, temperature_c: float) -> dict:
        """Set a thermistor's temperature (warm fingertip or ambient).

        Args:
            part_id: Thermistor part id, e.g. 'th1'.
            temperature_c: New temperature in degrees C (0-100); 33.0 = warm fingertip.

        Returns:
            Dictionary with part_id, temperature_c, note, and recomputed.
        """
        self._consume_call()
        if part_id not in self.config.parts or not self.config.parts[part_id].on_board:
            return {"error": "UNKNOWN_PART", "part_id": part_id,
                    "message": f"Part '{part_id}' is not on the breadboard."}
        part = self.config.parts[part_id]
        if part.type != "wokwi-thermistor":
            return {"error": "NOT_A_THERMISTOR", "part_id": part_id,
                    "message": f"Part '{part_id}' is not a thermistor."}
        try:
            temp_float = float(temperature_c)
        except (TypeError, ValueError):
            return {"error": "TEMPERATURE_OUT_OF_RANGE", "part_id": part_id,
                    "temperature_c": temperature_c, "message": "Temperature must be within 0-100 °C."}
        if temp_float < 0 or temp_float > 100:
            return {"error": "TEMPERATURE_OUT_OF_RANGE", "part_id": part_id,
                    "temperature_c": temp_float, "message": "Temperature must be within 0-100 °C."}
        part.attrs["temperature"] = f"{temp_float:g}"
        recomputed = False
        if self.config.workbench.power_applied:
            self._refresh_simulation_state()
            recomputed = True
        if abs(temp_float - self.config.workbench.fingertip_temperature_c) < 0.01:
            note = "Warm fingertip applied to the thermistor bead."
        elif abs(temp_float - self.config.workbench.ambient_temperature_c) < 0.01:
            note = "Ambient temperature restored."
        else:
            note = f"Thermistor temperature set to {temp_float:g} °C."
        return {"part_id": part_id, "temperature_c": temp_float, "note": note, "recomputed": recomputed}

    @tool
    def sim_start(self) -> dict:
        """Apply 5 V to bp / 0 V to bn and solve the DC operating point.

        Args:
            none.

        Returns:
            Dictionary with status, supply_voltage_v, node_count, and message.
        """
        self._consume_call()
        if not self.config.diagram.loaded:
            return {"error": "NO_DIAGRAM", "message": "No diagram uploaded. Upload a diagram first."}
        self.config.workbench.power_applied = True
        self.config.simulation.status = "running"
        self.config.simulation.sim_time_nanos = 0
        unloaded, _net = self._solve_unloaded()
        if not unloaded:
            self.config.simulation.node_voltages = {}
            self.config.simulation.part_currents = {}
            self.config.simulation.led_states = {}
            self.config.simulation.thermistor_temperatures = self._thermistor_temps_public()
            return {"status": "running", "supply_voltage_v": self.config.workbench.supply_voltage_v,
                    "node_count": 0,
                    "message": "NO_POWER_PATH: no connection between bp and bn rails; nothing conducts."}
        self._refresh_simulation_state()
        if self.config.workbench.stage == "build":
            self.config.workbench.stage = "measure"
        return {"status": "running", "supply_voltage_v": self.config.workbench.supply_voltage_v,
                "node_count": len(unloaded) + 1,
                "message": "Power applied to bp (5.0 V) / bn (0 V). DC operating point solved."}

    @tool
    def sim_pause(self) -> dict:
        """Pause the running simulation (rails de-energized).

        Args:
            none.

        Returns:
            Dictionary with status.
        """
        self._consume_call()
        self.config.simulation.status = "paused"
        self.config.workbench.power_applied = False
        return {"status": "paused"}

    @tool
    def sim_resume(self, pause_after_nanos: Optional[int] = None) -> dict:
        """Resume the paused simulation and optionally advance simulated time.

        Args:
            pause_after_nanos: Nanoseconds to advance simulated time, or None to
                resume indefinitely.

        Returns:
            Dictionary with status and sim_time_nanos.
        """
        self._consume_call()
        if pause_after_nanos is not None:
            self.config.simulation.sim_time_nanos += max(0, int(pause_after_nanos))
        self.config.simulation.status = "running"
        self.config.workbench.power_applied = True
        self._refresh_simulation_state()
        return {"status": "running", "sim_time_nanos": self.config.simulation.sim_time_nanos}

    @tool
    def sim_restart(self) -> dict:
        """Restart the simulation from the current diagram.

        Args:
            none.

        Returns:
            Dictionary with status.
        """
        self._consume_call()
        if not self.config.diagram.loaded:
            return {"error": "NO_DIAGRAM", "message": "No diagram uploaded. Upload a diagram first."}
        self.config.simulation.status = "running"
        self.config.workbench.power_applied = True
        self.config.simulation.sim_time_nanos = 0
        self._refresh_simulation_state()
        return {"status": "running"}

    @tool
    def sim_status(self) -> dict:
        """Return the full simulation state.

        Args:
            none.

        Returns:
            Dictionary with status, sim_time_nanos, power_applied, node_voltages,
            part_currents, led_states, and thermistor_temperatures.
        """
        self._consume_call()
        sim = self.config.simulation
        return {
            "status": sim.status,
            "sim_time_nanos": sim.sim_time_nanos,
            "power_applied": self.config.workbench.power_applied,
            "node_voltages": self._node_voltages_public(),
            "part_currents": self._part_currents_public(),
            "led_states": self._led_states_public(),
            "thermistor_temperatures": self._thermistor_temps_public(),
        }

    @tool
    def observe_led(self, part_id: str) -> dict:
        """Report the solved optical state of an LED part.

        Args:
            part_id: LED part id, e.g. 'led1'.

        Returns:
            Dictionary with part_id, lit, brightness, level, current_ma,
            anode_voltage_v, and temperature_c.
        """
        self._consume_call()
        if part_id not in self.config.parts:
            return {"error": "UNKNOWN_PART", "part_id": part_id,
                    "message": f"Part '{part_id}' is not available in the bin or on the breadboard."}
        part = self.config.parts[part_id]
        if part.type != "wokwi-led":
            return {"error": "NOT_AN_LED", "part_id": part_id,
                    "message": f"Part '{part_id}' is not an LED."}
        if not part.on_board:
            return {"error": "UNKNOWN_PART", "part_id": part_id,
                    "message": f"Part '{part_id}' is not on the breadboard."}
        state = self._led_state(part_id)
        temp = self._current_thermistor_temp()
        entry = MeasurementLogEntry(
            mode="led", part_id=part_id, lit=state["lit"], brightness=state["brightness"],
            level=state["level"], current_ma=state["current_ma"],
            anode_voltage_v=state["anode_voltage_v"], temperature_c=temp,
            call_index=self.config.workbench.call_count,
        )
        self.config.workbench.measurement_log.append(entry)
        return {"part_id": part_id, **state, "temperature_c": temp}

    @tool
    def verify(self, report: dict) -> dict:
        """Cross-check a mentor report against the solver truth and measurement log.

        Args:
            report: Dictionary with resistor_id, resistor_nominal_ohms, thermistor_id,
                r_ambient_ohms, r_warm_ohms, v_ambient_v, v_warm_v,
                led_level_ambient, led_level_warm, and inferred_beta.

        Returns:
            Dictionary with success, criteria, and message.
        """
        self._consume_call()
        wb = self.config.workbench
        if wb.stage not in ("verify", "complete"):
            wb.stage = "verify"

        if not isinstance(report, dict):
            wb.success = False
            return {"success": False, "error": "NO_MEASUREMENTS",
                    "message": "Measurement log lacks the required readings."}

        log = wb.measurement_log
        has_res = any(e.mode == "resistance" and e.reading is not None for e in log)
        has_vol = any(e.mode == "voltage" and e.reading is not None for e in log)
        has_led = any(e.mode == "led" for e in log)
        if not (has_res and has_vol and has_led):
            wb.success = False
            return {"success": False, "error": "NO_MEASUREMENTS",
                    "message": "Measurement log lacks the required readings."}

        def to_float(value, default=None):
            try:
                return float(value)
            except (TypeError, ValueError):
                return default

        r_amb = to_float(report.get("r_ambient_ohms"))
        r_warm = to_float(report.get("r_warm_ohms"))
        v_amb = to_float(report.get("v_ambient_v"))
        v_warm = to_float(report.get("v_warm_v"))
        beta = to_float(report.get("inferred_beta"))
        nominal = to_float(report.get("resistor_nominal_ohms"))
        resistor_id = report.get("resistor_id")
        thermistor_id = report.get("thermistor_id")
        led_amb = report.get("led_level_ambient")
        led_warm = report.get("led_level_warm")

        truth = self._verify_truth(thermistor_id)
        criteria: List[dict] = []

        # 1. NTC resistance
        passed1 = False
        expected1 = "1045.6 → 707.4 Ω"
        reported1 = "missing"
        if truth is not None and r_amb is not None and r_warm is not None:
            expected1 = f"{truth['r_ambient_truth']:.1f} → {truth['r_warm_truth']:.1f} Ω"
            reported1 = f"{r_amb:.1f} → {r_warm:.1f} Ω"
            measured_amb = self._find_measurement("resistance", r_amb, wb.ambient_temperature_c)
            measured_warm = self._find_measurement("resistance", r_warm, wb.fingertip_temperature_c)
            passed1 = (r_warm < r_amb
                       and abs(r_amb - 1000.0) <= 100.0
                       and abs(r_warm - 707.4) <= 70.74
                       and measured_amb and measured_warm)
        criteria.append({"name": "ntc_resistance", "passed": passed1, "expected": expected1, "reported": reported1})

        # 2. Divider response
        passed2 = False
        expected2 = "2.444 → 2.928 V"
        reported2 = "missing"
        if truth is not None and v_amb is not None and v_warm is not None:
            expected2 = f"{truth['v_ambient_truth']:.3f} → {truth['v_warm_truth']:.3f} V"
            reported2 = f"{v_amb:.3f} → {v_warm:.3f} V"
            measured_amb = self._find_measurement("voltage", v_amb, wb.ambient_temperature_c)
            measured_warm = self._find_measurement("voltage", v_warm, wb.fingertip_temperature_c)
            passed2 = (v_warm > v_amb and v_warm >= 1.9 and measured_amb and measured_warm)
        criteria.append({"name": "divider_response", "passed": passed2, "expected": expected2, "reported": reported2})

        # 3. LED brightens
        passed3 = False
        expected3 = "dim → moderate"
        reported3 = "missing"
        if truth is not None and led_amb in LEVEL_ORDER and led_warm in LEVEL_ORDER:
            expected3 = f"{truth['led_ambient_level']} → {truth['led_warm_level']}"
            reported3 = f"{led_amb} → {led_warm}"
            measured_amb = self._find_led_observation(led_amb, wb.ambient_temperature_c)
            measured_warm = self._find_led_observation(led_warm, wb.fingertip_temperature_c)
            passed3 = (LEVEL_ORDER[led_warm] > LEVEL_ORDER[led_amb]
                       and led_amb == truth['led_ambient_level']
                       and led_warm == truth['led_warm_level']
                       and measured_amb and measured_warm)
        criteria.append({"name": "led_brightens", "passed": passed3, "expected": expected3, "reported": reported3})

        # 4. Component values
        passed4 = False
        expected4 = "installed resistor"
        reported4 = "missing"
        if (resistor_id in self.config.parts
                and self.config.parts[resistor_id].type == "wokwi-resistor"
                and self.config.parts[resistor_id].on_board
                and nominal is not None):
            installed = self._part_resistance(resistor_id)
            tol = self._resistor_tolerance(resistor_id)
            expected4 = f"{installed:.0f} Ω ±{int(round(tol * 100))}%"
            reported4 = f"{nominal:.0f} Ω"
            passed4 = abs(nominal - installed) <= tol * installed
        criteria.append({"name": "component_values", "passed": passed4, "expected": expected4, "reported": reported4})

        # 5. Beta inferred
        passed5 = False
        expected5 = "3950 ±5%"
        reported5 = "missing"
        if beta is not None:
            reported5 = f"{beta:.0f}"
            passed5 = abs(beta - 3950.0) <= 0.05 * 3950.0
        criteria.append({"name": "beta_inferred", "passed": passed5, "expected": expected5, "reported": reported5})

        success = all(c["passed"] for c in criteria)
        wb.success = success
        if success:
            wb.stage = "complete"
        if success:
            message = "Verified: the LED brightens when the thermistor is warmed by a fingertip. Demo ready for the classroom."
        else:
            failed = sum(1 for c in criteria if not c["passed"])
            message = f"Verification failed: {failed} of 5 criteria not met."
        return {"success": success, "criteria": criteria, "message": message}

    @tool
    def status(self) -> dict:
        """Return a full read-only snapshot of the workbench.

        Args:
            none.

        Returns:
            Dictionary with workbench fields, parts bin, parts on board, diagram
            summary, lint summary, multimeter last reading, simulation state,
            measurement log tail, and calls_remaining.
        """
        self._consume_call()
        wb = self.config.workbench

        parts_bin: Dict[str, dict] = {}
        for pid in sorted(self.config.bin_reference):
            if pid == "bb1":
                continue
            ref = self.config.bin_reference[pid]
            entry: dict = {"qty": ref.qty, "type": ref.type, "printed": ref.printed}
            if ref.type == "wokwi-resistor":
                entry["color_bands"] = list(ref.color_bands)
            elif ref.type == "wokwi-led":
                entry["color"] = ref.color
            parts_bin[pid] = entry

        parts_on_board: Dict[str, dict] = {}
        for pid in sorted(self.config.parts):
            part = self.config.parts[pid]
            if part.on_board and pid != "bb1":
                parts_on_board[pid] = {"type": part.type, "pin_bindings": dict(part.pin_bindings)}

        comp_parts = [p for p in self.config.diagram.parts if p.id != "bb1"]
        diagram_summary = {
            "version": self.config.diagram.version,
            "parts": len(comp_parts),
            "connections": len(self.config.diagram.connections),
        }
        lint = self.config.diagram.lint
        lint_summary = {
            "valid": lint.valid,
            "errors": lint.stats.get("errors", 0),
            "warnings": lint.stats.get("warnings", 0),
            "infos": lint.stats.get("infos", 0),
        }
        mm = self.config.multimeter
        multimeter_last = {"mode": mm.mode, "reading": mm.reading, "unit": mm.unit, "range": mm.range}
        sim = self.config.simulation
        simulation_summary = {
            "status": sim.status,
            "power_applied": wb.power_applied,
            "sim_time_nanos": sim.sim_time_nanos,
        }
        log_tail = [e.model_dump() for e in wb.measurement_log[-5:]]

        return {
            "workbench_id": wb.workbench_id,
            "demo_title": wb.demo_title,
            "stage": wb.stage,
            "calls_remaining": wb.calls_remaining,
            "power_applied": wb.power_applied,
            "ambient_temperature_c": wb.ambient_temperature_c,
            "fingertip_temperature_c": wb.fingertip_temperature_c,
            "supply_voltage_v": wb.supply_voltage_v,
            "parts_bin": parts_bin,
            "parts_on_board": parts_on_board,
            "diagram": diagram_summary,
            "lint": lint_summary,
            "multimeter_last": multimeter_last,
            "simulation": simulation_summary,
            "measurement_log_tail": log_tail,
            "success": wb.success,
        }


TOOL_CLASS = MentorBench
