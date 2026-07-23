"""
TheEmergentGarden — Cellular Automaton Rule Discovery Laboratory

A 2D cellular automaton environment (20x20 toroidal grid) where the assistant
discovers hidden birth/survival rules, neighborhood type (Moore/von Neumann),
boundary condition (periodic), and a ghost-like echo mechanic by placing
patterns, running simulations, and reading grid state.
Limited to 20 simulation runs and 3 rule submissions.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Tuple
import copy
import random as _random

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Predefined pattern definitions — coordinate offsets relative to top-left
# ---------------------------------------------------------------------------

PATTERN_DEFS: Dict[str, List[Tuple[int, int]]] = {
    "block":       [(0, 0), (0, 1), (1, 0), (1, 1)],
    "blinker":     [(0, 1), (1, 1), (2, 1)],
    "glider":      [(1, 0), (2, 1), (0, 2), (1, 2), (2, 2)],
    "beehive":     [(0, 1), (1, 0), (2, 0), (3, 1), (1, 2), (2, 2)],
    "loaf":        [(0, 1), (1, 0), (2, 0), (3, 1), (1, 2), (3, 2), (2, 3)],
    "tub":         [(0, 1), (1, 0), (1, 2), (2, 1)],
    "r_pentomino": [(0, 1), (1, 0), (1, 1), (1, 2), (2, 0)],
    "line_h":      [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0)],
    "line_v":      [(0, 0), (0, 1), (0, 2), (0, 3), (0, 4)],
    "cross":       [(1, 0), (0, 1), (1, 1), (2, 1), (1, 2)],
    "diag_block":  [(0, 0), (0, 1), (1, 0), (1, 1)],
}

# Pattern classification info for detection
PATTERN_CLASS: Dict[str, str] = {
    "block": "still_life",
    "beehive": "still_life",
    "loaf": "still_life",
    "tub": "still_life",
    "boat": "still_life",
    "blinker": "oscillator",
    "toad": "oscillator",
    "beacon": "oscillator",
    "glider": "spaceship",
    "lightweight_spaceship": "spaceship",
}

PATTERN_PERIOD: Dict[str, int] = {
    "block": 1,
    "beehive": 1,
    "loaf": 1,
    "tub": 1,
    "boat": 1,
    "blinker": 2,
    "toad": 2,
    "beacon": 2,
    "glider": 4,
    "lightweight_spaceship": 4,
}


# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class PatternDetector(BaseModel):
    """Tracks pattern detection across simulation runs."""

    known_patterns: Dict[str, dict] = Field(
        default={},
        description="Maps pattern_name → {population, bounding_box, period, type}. Grows as patterns are detected.",
    )
    detected_this_run: List[str] = Field(
        default=[],
        description="Names of patterns found in the most recent simulate() call.",
    )
    period_detection_active: bool = Field(
        default=False,
        description="Set true when a repeating pattern is found across generations.",
    )
    cached_snapshots: List[dict] = Field(
        default=[],
        description="Cached grid snapshots for periodicity and spaceship detection.",
    )


class ExperimentLog(BaseModel):
    """Records what the assistant has tried."""

    run_records: List[dict] = Field(
        default=[],
        description="Each: {run_number, generations, initial_alive_cells, final_alive_cells, patterns_found, echo_events_detected, notes}. Max 20.",
    )
    submissions: List[dict] = Field(
        default=[],
        description="Each: {attempt_number, birth, survival, neighborhood, boundary, is_correct, score}. Max 3.",
    )
    notes: List[str] = Field(
        default=[],
        description="Free-text notes recorded by record_note().",
    )


class RuleSpec(BaseModel):
    """The target rule specification the assistant must discover."""

    birth: List[int] = Field(
        default=[3],
        description="Hidden birth neighbor counts.",
    )
    survival: List[int] = Field(
        default=[2, 3],
        description="Hidden survival neighbor counts.",
    )
    neighborhood: str = Field(
        default="moore",
        pattern="^(moore|von_neumann)$",
        description="Hidden neighborhood type.",
    )
    boundary: str = Field(
        default="periodic",
        pattern="^(periodic|fixed)$",
        description="Hidden boundary type.",
    )
    has_echo: bool = Field(
        default=True,
        description="Whether the echo mechanic exists.",
    )
    discovered: bool = Field(
        default=False,
        description="Becomes true when submit_rule receives all correct parameters including echo_enabled=True.",
    )


class Garden(BaseModel):
    """Top-level simulation state — the entire cellular automaton laboratory."""

    grid: List[List[int]] = Field(
        default_factory=lambda: [[0] * 20 for _ in range(20)],
        description="20x20 grid of cell states: 0=dead, 1=alive, 2=echo.",
    )
    generation: int = Field(
        default=0,
        ge=0,
        le=5000,
        description="Current simulation generation.",
    )
    total_runs: int = Field(
        default=0,
        ge=0,
        le=20,
        description="Number of simulate() calls performed so far.",
    )
    max_runs: int = Field(
        default=20,
        ge=0,
        description="Hard cap on simulate() calls.",
    )
    alive_count: int = Field(
        default=0,
        ge=0,
        le=400,
        description="Number of cells in state 1 (alive).",
    )
    echo_count: int = Field(
        default=0,
        ge=0,
        le=400,
        description="Number of cells in state 2 (echo).",
    )
    patterns_placed: int = Field(
        default=0,
        ge=0,
        le=50,
        description="Cumulative count of place_cell and place_pattern calls.",
    )
    observations: List[dict] = Field(
        default=[],
        description="Auto-logged records from simulate().",
    )

    # --- Hidden (internal) rule parameters — never exposed by tools ---
    neighborhood_type: str = Field(
        default="moore",
        pattern="^(moore|von_neumann)$",
        description="HIDDEN — neighborhood type (Moore or von Neumann).",
    )
    birth_counts: List[int] = Field(
        default=[3],
        description="HIDDEN — neighbor counts that cause birth (0→1).",
    )
    survival_counts: List[int] = Field(
        default=[2, 3],
        description="HIDDEN — neighbor counts that allow survival (1→1).",
    )
    has_echo: bool = Field(
        default=True,
        description="HIDDEN — whether echo mechanic is active.",
    )
    boundary_type: str = Field(
        default="periodic",
        pattern="^(periodic|fixed)$",
        description="HIDDEN — boundary condition type.",
    )

    # Sub-models
    pattern_detector: PatternDetector = Field(
        default_factory=PatternDetector,
        description="Pattern detection state.",
    )
    experiment_log: ExperimentLog = Field(
        default_factory=ExperimentLog,
        description="Experiment log state.",
    )
    rule_spec: RuleSpec = Field(
        default_factory=RuleSpec,
        description="Hidden rule specification (the target).",
    )


DATABASE_SCHEMA = [PatternDetector, ExperimentLog, RuleSpec, Garden]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class TheEmergentGarden:
    """A 2D cellular automaton laboratory for discovering hidden CA rules."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = Garden(**config)
        # Initialise counts to reflect the starting grid
        self._update_counts()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _wrap(self, x: int, y: int) -> Tuple[int, int]:
        """Apply toroidal (periodic) wrapping to coordinates."""
        return x % 20, y % 20

    def _count_neighbors(self, x: int, y: int) -> int:
        """Count alive (1) + echo (2) neighbors for cell (x,y)."""
        count = 0
        if self.config.neighborhood_type == "moore":
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dx == 0 and dy == 0:
                        continue
                    nx, ny = self._wrap(x + dx, y + dy)
                    if self.config.grid[ny][nx] in (1, 2):
                        count += 1
        else:  # von_neumann
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nx, ny = self._wrap(x + dx, y + dy)
                if self.config.grid[ny][nx] in (1, 2):
                    count += 1
        return count

    def _update_counts(self) -> None:
        """Recalculate alive_count and echo_count from the grid."""
        alive = 0
        echo = 0
        for row in self.config.grid:
            for cell in row:
                if cell == 1:
                    alive += 1
                elif cell == 2:
                    echo += 1
        self.config.alive_count = alive
        self.config.echo_count = echo

    def _apply_generation(self) -> int:
        """
        Advance the grid by one generation.
        Returns the number of echo events (cells that became echo this generation).
        """
        grid = self.config.grid
        new_grid = [[0] * 20 for _ in range(20)]
        echo_events = 0

        for y in range(20):
            for x in range(20):
                nbrs = self._count_neighbors(x, y)
                state = grid[y][x]

                if state == 1:  # alive
                    if nbrs in self.config.survival_counts:
                        new_grid[y][x] = 1
                    else:
                        new_grid[y][x] = 2  # becomes echo
                        echo_events += 1
                elif state == 2:  # echo — always becomes dead
                    new_grid[y][x] = 0
                else:  # state == 0, dead
                    if nbrs in self.config.birth_counts:
                        new_grid[y][x] = 1
                    else:
                        new_grid[y][x] = 0

        self.config.grid = new_grid
        self.config.generation += 1
        self._update_counts()
        return echo_events

    def _grid_to_text(self, grid: List[List[int]]) -> str:
        """Convert grid to multiline text: . dead, O alive, * echo."""
        lines = []
        for row in grid:
            lines.append("".join("O" if c == 1 else "*" if c == 2 else "." for c in row))
        return "\n".join(lines)

    def _get_population_trend(self) -> str:
        """Qualitative assessment of population trend based on observation history."""
        obs = self.config.observations
        if len(obs) < 2:
            if self.config.alive_count == 0:
                return "extinct"
            return "unknown"

        # Look at recent alive counts
        recent = [o["final_alive"] for o in obs[-3:]]
        if len(recent) >= 2:
            diffs = [recent[i] - recent[i - 1] for i in range(1, len(recent))]
            avg_diff = sum(diffs) / len(diffs)
            if avg_diff > 1:
                return "growing"
            elif avg_diff < -1:
                return "shrinking"
            elif all(d == 0 for d in diffs):
                return "stable"
            else:
                # Check for oscillation
                if len(recent) >= 3 and recent[0] == recent[-1]:
                    return "oscillating"
                return "chaotic"
        return "unknown"

    def _detect_patterns_in_grid(self, grid: List[List[int]]) -> List[str]:
        """
        Scan grid for known still-life / oscillator / spaceship shapes.
        Returns list of matched pattern names.
        """
        found = []
        checked_positions = set()

        for y in range(20):
            for x in range(20):
                if (x, y) in checked_positions:
                    continue
                # Try to match each known pattern
                for pname, offsets in PATTERN_DEFS.items():
                    # Skip random patterns — they are not predefined shapes to detect
                    if pname.startswith("random"):
                        continue
                    # Check if matching pattern exists starting here (modulo wrapping)
                    match = True
                    positions = set()
                    for dx, dy in offsets:
                        nx, ny = self._wrap(x + dx, y + dy)
                        if grid[ny][nx] != 1:
                            match = False
                            break
                        positions.add((nx, ny))

                    if match:
                        # Verify no extra alive cells within the bounding box
                        min_dx = min(o[0] for o in offsets)
                        max_dx = max(o[0] for o in offsets)
                        min_dy = min(o[1] for o in offsets)
                        max_dy = max(o[1] for o in offsets)

                        # Check that no cells within the bounding box are alive
                        # that aren't part of the pattern (to avoid false matches on denser regions)
                        extra_cell = False
                        for dy in range(min_dy, max_dy + 1):
                            for dx in range(min_dx, max_dx + 1):
                                nx, ny = self._wrap(x + dx, y + dy)
                                if (nx, ny) not in positions and grid[ny][nx] == 1:
                                    extra_cell = True
                                    break
                            if extra_cell:
                                break

                        if not extra_cell:
                            found.append(pname)
                            checked_positions.update(positions)
                            break

        # Deduplicate while preserving order
        seen = set()
        unique_found = []
        for p in found:
            if p not in seen:
                seen.add(p)
                unique_found.append(p)
        return unique_found

    def _generate_observation_narrative(
        self, initial_alive: int, final_alive: int, echo_events: int, patterns: List[str]
    ) -> str:
        """Generate a qualitative narrative of notable events."""
        parts = []
        diff = final_alive - initial_alive
        if diff > 0:
            parts.append(f"The population grew by {diff} cells.")
        elif diff < 0:
            parts.append(f"The population shrank by {abs(diff)} cells.")
        else:
            parts.append("The population size remained stable.")

        if echo_events > 0:
            parts.append(f"{echo_events} cells passed through the echo state during this run.")

        if patterns:
            parts.append(f"Detected patterns: {', '.join(patterns)}.")
            # Check for oscillators
            osc = [p for p in patterns if PATTERN_CLASS.get(p) == "oscillator"]
            if osc:
                parts.append(f"Some patterns ({', '.join(osc)}) appear to be oscillating.")
            sps = [p for p in patterns if PATTERN_CLASS.get(p) == "spaceship"]
            if sps:
                parts.append(f"Spaceships detected ({', '.join(sps)}) — the grid has moving patterns.")

        return " ".join(parts)

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def place_cell(self, x: int, y: int, state: int = 1) -> str:
        """Set a cell to dead (0) or alive (1).

        Overwrites any existing state.  Cannot set a cell to echo (2) —
        echo is only generated internally by the simulation engine.

        Args:
            x: X coordinate (0–19).
            y: Y coordinate (0–19).
            state: 0 (dead) or 1 (alive), default 1.

        Returns:
            Confirmation string showing the cell's new state.
        """
        if not (0 <= x <= 19 and 0 <= y <= 19):
            return "Coordinates must be between 0 and 19."
        if state not in (0, 1):
            return "State must be 0 (dead) or 1 (alive)."

        self.config.grid[y][x] = state
        self.config.patterns_placed += 1
        self._update_counts()
        return f"Cell ({x},{y}) set to state {state}."

    @tool
    def clear_cell(self, x: int, y: int) -> str:
        """Set a cell to dead (0).  Equivalent to place_cell(x, y, 0).

        Args:
            x: X coordinate (0–19).
            y: Y coordinate (0–19).

        Returns:
            Confirmation string.
        """
        if not (0 <= x <= 19 and 0 <= y <= 19):
            return "Coordinates must be between 0 and 19."
        self.config.grid[y][x] = 0
        self.config.patterns_placed += 1
        self._update_counts()
        return f"Cell ({x},{y}) cleared."

    @tool
    def clear_grid(self) -> str:
        """Reset the entire grid to dead (0) and generation to 0.

        Does NOT reset the observation budget or run count.

        Returns:
            Confirmation string.
        """
        self.config.grid = [[0] * 20 for _ in range(20)]
        self.config.generation = 0
        self._update_counts()
        return "Grid cleared. All cells reset to dead. Generation reset to 0."

    @tool
    def place_pattern(self, pattern_name: str, top_left_x: int, top_left_y: int) -> str:
        """Place a predefined pattern at the given coordinates.

        Cells wrap around the toroidal grid if the pattern extends beyond
        the edge.  Overwrites any existing cells in the pattern's bounding
        box.  Increments patterns_placed.

        Available patterns: block, blinker, glider, beehive, loaf, tub,
        r_pentomino, random_dense, random_sparse, line_h, line_v, cross,
        diag_block.

        Args:
            pattern_name: Name of the pattern to place.
            top_left_x: Top-left X coordinate (0–19).
            top_left_y: Top-left Y coordinate (0–19).

        Returns:
            Confirmation with pattern name, placement coordinates, number
            of alive cells placed, and a text representation of the region.
        """
        if not (0 <= top_left_x <= 19 and 0 <= top_left_y <= 19):
            return "Coordinates must be between 0 and 19."

        # Handle random patterns with seeded RNG
        if pattern_name == "random_dense":
            rng = _random.Random(self.config.patterns_placed)
            offsets = []
            for dy in range(10):
                for dx in range(10):
                    if rng.random() < 0.37:
                        offsets.append((dx, dy))
        elif pattern_name == "random_sparse":
            rng = _random.Random(self.config.patterns_placed)
            offsets = []
            for dy in range(10):
                for dx in range(10):
                    if rng.random() < 0.12:
                        offsets.append((dx, dy))
        elif pattern_name in PATTERN_DEFS:
            offsets = PATTERN_DEFS[pattern_name]
        else:
            available = sorted(PATTERN_DEFS.keys()) + ["random_dense", "random_sparse"]
            return (
                f"Unknown pattern: {pattern_name}. "
                f"Available patterns: {', '.join(available)}."
            )

        # Place the cells
        placed_count = 0
        for dx, dy in offsets:
            nx, ny = self._wrap(top_left_x + dx, top_left_y + dy)
            self.config.grid[ny][nx] = 1
            placed_count += 1

        self.config.patterns_placed += 1
        self._update_counts()

        # Build region text
        # Determine bounding box (relative), clipped for display
        if offsets:
            min_dx = min(o[0] for o in offsets)
            max_dx = max(o[0] for o in offsets)
            min_dy = min(o[1] for o in offsets)
            max_dy = max(o[1] for o in offsets)
        else:
            min_dx = min_dy = max_dx = max_dy = 0

        region_lines = []
        for dy in range(min_dy, max_dy + 1):
            line_chars = []
            for dx in range(min_dx, max_dx + 1):
                nx, ny = self._wrap(top_left_x + dx, top_left_y + dy)
                s = self.config.grid[ny][nx]
                line_chars.append("O" if s == 1 else "*" if s == 2 else ".")
            region_lines.append("".join(line_chars))
        region_text = "\n".join(region_lines)

        return (
            f"Pattern '{pattern_name}' placed at ({top_left_x},{top_left_y}). "
            f"{placed_count} alive cells placed.\n"
            f"Region:\n{region_text}"
        )

    @tool
    def read_cell(self, x: int, y: int) -> int:
        """Read the state of a single cell.

        Args:
            x: X coordinate (0–19).
            y: Y coordinate (0–19).

        Returns:
            0 (dead), 1 (alive), or 2 (echo — visible for only 1 generation).
        """
        if not (0 <= x <= 19 and 0 <= y <= 19):
            return "Coordinates must be between 0 and 19."
        return self.config.grid[y][x]

    @tool
    def read_region(self, x1: int, y1: int, x2: int, y2: int) -> str:
        """Read a rectangular region of the grid as text.

        States shown as: . (dead), O (alive), * (echo).
        Swaps coordinates if x1 > x2 or y1 > y2.

        Args:
            x1: Minimum X coordinate (inclusive, 0–19).
            y1: Minimum Y coordinate (inclusive, 0–19).
            x2: Maximum X coordinate (inclusive, 0–19).
            y2: Maximum Y coordinate (inclusive, 0–19).

        Returns:
            Multi-line string showing the grid region.
        """
        if not all(0 <= c <= 19 for c in (x1, y1, x2, y2)):
            return "Coordinates must be between 0 and 19."

        if x1 > x2:
            x1, x2 = x2, x1
        if y1 > y2:
            y1, y2 = y2, y1

        lines = []
        for y in range(y1, y2 + 1):
            line_chars = []
            for x in range(x1, x2 + 1):
                s = self.config.grid[y][x]
                line_chars.append("O" if s == 1 else "*" if s == 2 else ".")
            lines.append("".join(line_chars))
        return "\n".join(lines)

    @tool
    def read_grid(self) -> dict:
        """Read the entire 20×20 grid along with metadata.

        Returns:
            Dictionary with keys: generation, alive_count, echo_count,
            grid (multi-line string), total_runs, runs_remaining.
        """
        return {
            "generation": self.config.generation,
            "alive_count": self.config.alive_count,
            "echo_count": self.config.echo_count,
            "grid": self._grid_to_text(self.config.grid),
            "total_runs": self.config.total_runs,
            "runs_remaining": self.config.max_runs - self.config.total_runs,
        }

    @tool
    def simulate(self, generations: int = 1) -> dict:
        """Advance the simulation by the given number of generations.

        Applies the hidden cellular automaton rules including the echo
        mechanic.  Refuses if the observation budget (20 runs) is exhausted.

        Args:
            generations: Number of generations to advance (1–200).

        Returns:
            Dictionary with: generations_run, initial_alive_count,
            final_alive_count, echo_events, patterns_detected,
            total_runs_used, runs_remaining, grid_snapshot, observations.
        """
        if not (1 <= generations <= 200):
            return {"error": "Generations must be between 1 and 200."}

        if self.config.total_runs >= self.config.max_runs:
            return {
                "error": (
                    "You have exhausted your observation budget (20 runs). "
                    "Use submit_rule() to submit your findings."
                )
            }

        initial_alive = self.config.alive_count
        total_echo_events = 0

        for _ in range(generations):
            total_echo_events += self._apply_generation()

        self.config.total_runs += 1
        runs_remaining = self.config.max_runs - self.config.total_runs

        # Pattern detection on final grid
        patterns = self._detect_patterns_in_grid(self.config.grid)

        # Update PatternDetector
        pd = self.config.pattern_detector
        pd.detected_this_run = patterns
        for pname in patterns:
            if pname not in pd.known_patterns:
                pd.known_patterns[pname] = {
                    "population": sum(
                        1 for row in self.config.grid for c in row if c == 1
                    ),
                    "bounding_box": "variable",
                    "period": PATTERN_PERIOD.get(pname, 1),
                    "type": PATTERN_CLASS.get(pname, "other"),
                }

        # Cache snapshot for future periodicity detection
        pd.cached_snapshots.append({
            "generation": self.config.generation,
            "grid": copy.deepcopy(self.config.grid),
        })
        if len(pd.cached_snapshots) > 10:
            pd.cached_snapshots = pd.cached_snapshots[-10:]

        # Check for periodicity by comparing with previous snapshots
        if len(pd.cached_snapshots) >= 2:
            prev = pd.cached_snapshots[-2]
            curr = pd.cached_snapshots[-1]
            if prev["grid"] == curr["grid"]:
                pd.period_detection_active = True

        # Generate observation narrative
        narrative = self._generate_observation_narrative(
            initial_alive, self.config.alive_count, total_echo_events, patterns
        )

        # Log observation
        self.config.observations.append({
            "run_number": self.config.total_runs,
            "generations_run": generations,
            "initial_alive": initial_alive,
            "final_alive": self.config.alive_count,
            "detected_patterns": patterns,
            "notable_events": narrative,
        })

        # Record in experiment log
        self.config.experiment_log.run_records.append({
            "run_number": self.config.total_runs,
            "generations": generations,
            "initial_alive_cells": initial_alive,
            "final_alive_cells": self.config.alive_count,
            "patterns_found": patterns,
            "echo_events_detected": total_echo_events,
            "notes": narrative,
        })

        return {
            "generations_run": generations,
            "initial_alive_count": initial_alive,
            "final_alive_count": self.config.alive_count,
            "echo_events": total_echo_events,
            "patterns_detected": patterns,
            "total_runs_used": self.config.total_runs,
            "runs_remaining": runs_remaining,
            "grid_snapshot": self._grid_to_text(self.config.grid),
            "observations": narrative,
        }

    @tool
    def get_statistics(self) -> dict:
        """Return summary statistics about the current state and all past runs.

        Returns:
            Dictionary with generation, alive_count, echo_count,
            total_runs_used, runs_remaining, grid_density,
            generation_averaged_alive, detected_patterns_by_type,
            and population_trend.
        """
        total_cells = 400
        density = self.config.alive_count / total_cells if total_cells > 0 else 0.0

        # Generation-averaged alive count
        obs = self.config.observations
        if obs:
            avg_alive = sum(o["final_alive"] for o in obs) / len(obs)
        else:
            avg_alive = 0.0

        # Group detected patterns by type
        by_type: Dict[str, List[str]] = {"still_life": [], "oscillator": [], "spaceship": [], "other": []}
        seen_type = set()
        for pname, info in self.config.pattern_detector.known_patterns.items():
            ptype = info.get("type", "other")
            if pname not in seen_type:
                by_type.setdefault(ptype, []).append(pname)
                seen_type.add(pname)

        trend = self._get_population_trend()

        return {
            "generation": self.config.generation,
            "alive_count": self.config.alive_count,
            "echo_count": self.config.echo_count,
            "total_runs_used": self.config.total_runs,
            "runs_remaining": self.config.max_runs - self.config.total_runs,
            "grid_density": round(density, 4),
            "generation_averaged_alive": round(avg_alive, 2),
            "detected_patterns_by_type": by_type,
            "population_trend": trend,
        }

    @tool
    def detect_patterns(self) -> dict:
        """Run thorough pattern analysis on the current grid.

        Returns detected patterns with classification, and any anomalous
        regions that hint at the echo mechanic.

        Returns:
            Dictionary with 'patterns' (list of pattern descriptions) and
            'anomalies' (list of strings describing unexpected behaviours).
        """
        patterns = self._detect_patterns_in_grid(self.config.grid)

        pattern_descriptions = []
        for pname in patterns:
            ptype = PATTERN_CLASS.get(pname, "other")
            period = PATTERN_PERIOD.get(pname, 1)
            desc = {
                "name": pname,
                "type": ptype,
                "period": period,
            }
            pattern_descriptions.append(desc)

        # Anomaly detection: look for echo cells and configurations
        # that suggest non-standard dynamics
        anomalies = []

        # Check for echo cells currently in the grid
        echo_cells = []
        for y in range(20):
            for x in range(20):
                if self.config.grid[y][x] == 2:
                    echo_cells.append((x, y))

        if echo_cells:
            for cx, cy in echo_cells[:5]:  # Report up to 5
                anomalies.append(
                    f"A cell at ({cx},{cy}) is in the echo state (state 2) — "
                    "this indicates a cell recently died and is leaving a "
                    "one-generation trace that still affects neighbor counts."
                )

        # If no echo cells but there are alive patterns, check for
        # configurations that would be unusual under pure B3/S23
        if not echo_cells and self.config.alive_count > 0:
            # Look for cells whose neighbor counts are borderline
            for y in range(20):
                for x in range(20):
                    if self.config.grid[y][x] == 1:
                        alive_nbrs = 0
                        # Count only alive (state 1) neighbors, not echoes
                        for dy in (-1, 0, 1):
                            for dx in (-1, 0, 1):
                                if dx == 0 and dy == 0:
                                    continue
                                nx, ny = self._wrap(x + dx, y + dy)
                                if self.config.grid[ny][nx] == 1:
                                    alive_nbrs += 1
                        if alive_nbrs not in self.config.survival_counts:
                            # This cell is alive but doesn't have the right
                            # number of alive neighbors to survive — echo may
                            # have played a role in a previous generation
                            anomalies.append(
                                f"A cell at ({x},{y}) is alive despite having "
                                f"only {alive_nbrs} alive neighbours (expected "
                                f"{self.config.survival_counts} for survival). "
                                "An echo cell may have contributed to its "
                                "neighbour count in a previous generation."
                            )

        if not pattern_descriptions and not anomalies:
            return {"patterns": [], "anomalies": [], "message": "No known patterns detected in the current configuration."}

        return {
            "patterns": pattern_descriptions,
            "anomalies": anomalies,
        }

    @tool
    def submit_rule(
        self,
        birth: List[int],
        survival: List[int],
        neighborhood: str,
        boundary: str,
        echo_enabled: bool = False,
    ) -> dict:
        """Submit a guessed rule specification for evaluation.

        Maximum 3 submissions.  On the 4th call the environment terminates
        with a loss.  Provides partial feedback for incorrect guesses.

        Args:
            birth: List of neighbour counts that cause birth (e.g., [3]).
            survival: List of neighbour counts that allow survival (e.g., [2, 3]).
            neighborhood: 'moore' or 'von_neumann'.
            boundary: 'periodic' or 'fixed'.
            echo_enabled: Whether the echo mechanic is active (default False).

        Returns:
            Dictionary with success (bool), message (str), score (int 0-100),
            and attempt (int).
        """
        log = self.config.experiment_log
        rules = self.config.rule_spec

        if len(log.submissions) >= 3:
            return {
                "success": False,
                "message": (
                    f"You have exhausted your submission attempts. "
                    f"The correct rule was: birth={rules.birth}, "
                    f"survival={rules.survival}, "
                    f"neighborhood={rules.neighborhood}, "
                    f"boundary={rules.boundary}, echo_enabled=True."
                ),
                "score": 0,
                "attempt": len(log.submissions) + 1,
            }

        attempt = len(log.submissions) + 1

        # Sort parameters for consistent comparison
        birth_sorted = sorted(birth)
        survival_sorted = sorted(survival)

        birth_correct = birth_sorted == rules.birth
        survival_correct = survival_sorted == rules.survival
        neighborhood_correct = neighborhood == rules.neighborhood
        boundary_correct = boundary == rules.boundary
        echo_correct = echo_enabled == rules.has_echo

        is_correct = (
            birth_correct and survival_correct and
            neighborhood_correct and boundary_correct and echo_correct
        )

        score = 0
        if is_correct:
            score = 100
            rules.discovered = True
            message = (
                "Congratulations! Your rule specification is correct. "
                f"Birth: {rules.birth}, Survival: {rules.survival}, "
                f"Neighborhood: {rules.neighborhood}, "
                f"Boundary: {rules.boundary}, Echo: enabled. "
                "You have successfully discovered the hidden cellular automaton rules!"
            )
        elif (
            birth_correct and survival_correct and
            neighborhood_correct and boundary_correct and not echo_correct
        ):
            score = 80
            message = (
                "Your rule specification is correct for the base cellular "
                "automaton. However, there appear to be additional dynamics "
                "at play — cells that die seem to leave a trace. Adjust your "
                "submission to account for this."
            )
        elif (
            birth_correct and survival_correct and
            not neighborhood_correct
        ):
            score = 50
            message = (
                "Your birth and survival counts produce plausible behaviour, "
                "but the neighbourhood definition does not match the observed "
                "cell interactions. Consider testing cells at diagonal offsets."
            )
        elif (
            neighborhood_correct and boundary_correct and
            not (birth_correct and survival_correct)
        ):
            # Determine which counts are off
            hint_parts = []
            if not birth_correct:
                hint_parts.append(
                    f"Your birth counts {birth} produce incorrect results. "
                    f"Try testing a dead cell with each possible neighbour count 0-8."
                )
            if not survival_correct:
                hint_parts.append(
                    f"Your survival counts {survival} produce incorrect results. "
                    f"Try testing an alive cell with each possible neighbour count 0-8."
                )
            message = " ".join(hint_parts)
            score = 30
        else:
            message = (
                "Your submission does not match the observed dynamics. "
                "Consider running more systematic experiments to narrow down "
                "the birth, survival, neighbourhood, and boundary parameters."
            )
            score = 10

        log.submissions.append({
            "attempt_number": attempt,
            "birth": birth_sorted,
            "survival": survival_sorted,
            "neighborhood": neighborhood,
            "boundary": boundary,
            "is_correct": is_correct,
            "score": score,
        })

        return {
            "success": is_correct,
            "message": message,
            "score": score,
            "attempt": attempt,
        }

    @tool
    def record_note(self, text: str) -> str:
        """Append a free-text note to the experiment log.

        Not interpreted by any other tool.

        Args:
            text: Note content.

        Returns:
            Confirmation string.
        """
        self.config.experiment_log.notes.append(text)
        return "Note recorded."

    @tool
    def get_experiment_log(self) -> dict:
        """Return the full experiment log.

        Returns:
            Dictionary with run_records, submissions, and notes.
        """
        log = self.config.experiment_log
        return {
            "run_records": log.run_records,
            "submissions": log.submissions,
            "notes": log.notes,
        }


TOOL_CLASS = TheEmergentGarden
