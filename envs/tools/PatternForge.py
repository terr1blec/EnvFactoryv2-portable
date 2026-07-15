from pydantic import BaseModel, Field
from typing import List, Tuple, Dict, Optional
from collections import deque

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class PatternForgeState(BaseModel):
    """Global simulation state for the PatternForge environment."""
    grid: List[List[int]] = Field(
        default_factory=lambda: [[0] * 32 for _ in range(32)],
        description="32x32 grid of 0 (dead) and 1 (alive) cells. grid[row][col]."
    )
    generation: int = Field(default=0, ge=0, le=10000, description="Current generation count")
    phase: str = Field(default="discovery", description="Episode phase: 'discovery' or 'construction'")
    is_active: bool = Field(default=True, description="True while episode is running")
    total_calls: int = Field(default=0, ge=0, le=250, description="Cumulative tool call count")
    hidden_b_set: List[int] = Field(default=[3], exclude=True,
        description="Birth conditions (neighbor counts 0-8), never exposed")
    hidden_s_set: List[int] = Field(default=[2, 3], exclude=True,
        description="Survival conditions (neighbor counts 0-8), never exposed")
    rule_declared: bool = Field(default=False, description="True after a successful declare_rule call")
    target_pattern: List[Tuple[int, int]] = Field(default=[], description="Target pattern coordinates (row, col)")
    target_generation: int = Field(default=0, ge=0, le=200, description="Generation to match target pattern (0 = not yet set)")
    target_tolerance: int = Field(default=1, ge=0, le=3, description="Manhattan distance tolerance")
    experiment_log: List[dict] = Field(default=[], description="Internal log of step observations")


DATABASE_SCHEMA = [PatternForgeState]

# ---------------------------------------------------------------------------
# Target pattern pool for construction phase
# ---------------------------------------------------------------------------

_TARGET_POOL: Dict[str, List[Tuple[List[Tuple[int, int]], int, int]]] = {
    # B3/S23 – Conway's Life
    "B3/S23": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 6, 1),
        ([(10, 9), (10, 10), (10, 11)], 2, 1),
        ([(10, 11), (10, 12), (11, 10), (11, 13), (12, 11), (12, 12)], 12, 1),
        ([(10, 10), (10, 11), (10, 12), (11, 9), (11, 13), (12, 10), (12, 11), (12, 12), (13, 11)], 4, 1),
        ([(5, 5), (5, 6), (6, 5), (6, 6), (15, 15), (15, 16), (16, 15), (16, 16)], 8, 1),
    ],
    # B36/S23 – HighLife
    "B36/S23": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 4, 1),
        ([(10, 9), (10, 10), (10, 11)], 2, 1),
        ([(10, 11), (10, 12), (11, 10), (11, 13), (12, 11), (12, 12)], 10, 1),
    ],
    # B34/S34 – 34 Life
    "B34/S34": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 2, 1),
        ([(10, 10)], 4, 1),
    ],
    # B3/S125 – 2x2-like
    "B3/S125": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 4, 1),
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 8, 1),
    ],
    # B3678/S34678 – Day & Night
    "B3678/S34678": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 2, 1),
        ([(10, 10), (10, 11), (10, 12), (11, 9), (11, 13), (12, 10), (12, 11), (12, 12), (13, 11)], 4, 1),
    ],
    # B368/S245 – Morley/Move
    "B368/S245": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 3, 1),
    ],
    # B3/S12345 – Maze
    "B3/S12345": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 4, 1),
        ([(10, 9), (10, 10), (10, 11)], 2, 1),
    ],
    # B36/S125 – 2x2
    "B36/S125": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 2, 1),
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 4, 1),
    ],
    # B3/S013 – DotLife
    "B3/S013": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 6, 1),
    ],
    # B38/S238 – HoneyLife
    "B38/S238": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 4, 1),
        ([(10, 9), (10, 10), (10, 11)], 2, 1),
    ],
    # B35/S236 – unnamed
    "B35/S236": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 6, 1),
        ([(10, 10), (10, 11), (10, 12), (11, 9), (11, 13), (12, 10), (12, 11), (12, 12), (13, 11)], 4, 1),
    ],
}

_DEFAULT_TARGETS = [
    ([(10, 10), (10, 11), (11, 10), (11, 11)], 4, 1),
    ([(10, 9), (10, 10), (10, 11)], 2, 1),
]


def _rule_key(b_set: List[int], s_set: List[int]) -> str:
    return f"B{''.join(str(d) for d in sorted(b_set))}/S{''.join(str(d) for d in sorted(s_set))}"


def _select_target(b_set: List[int], s_set: List[int]) -> Tuple[List[Tuple[int, int]], int, int]:
    """Deterministically select a target pattern for the given rule."""
    key = _rule_key(b_set, s_set)
    pool = _TARGET_POOL.get(key, _DEFAULT_TARGETS)
    idx = (sum(b_set) * 7 + sum(s_set) * 13) % len(pool)
    return pool[idx]


# ---------------------------------------------------------------------------
# Helper: 8-directional connected-components count
# ---------------------------------------------------------------------------

def _count_clusters(grid: List[List[int]]) -> int:
    """Count connected components of live cells using 8-directional connectivity."""
    visited = [[False] * 32 for _ in range(32)]
    count = 0
    for r in range(32):
        for c in range(32):
            if grid[r][c] == 1 and not visited[r][c]:
                count += 1
                q = deque()
                q.append((r, c))
                visited[r][c] = True
                while q:
                    cr, cc = q.popleft()
                    for dr in (-1, 0, 1):
                        for dc in (-1, 0, 1):
                            if dr == 0 and dc == 0:
                                continue
                            nr, nc = cr + dr, cc + dc
                            if 0 <= nr < 32 and 0 <= nc < 32:
                                if grid[nr][nc] == 1 and not visited[nr][nc]:
                                    visited[nr][nc] = True
                                    q.append((nr, nc))
    return count


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class PatternForge:
    """A cellular automaton rule-discovery environment.

    The agent experiments with a hidden B/S rule on a 32×32 toroidal grid,
    discovers the birth and survival conditions, declares the rule, then
    constructs a seed that evolves into a target pattern at a specified
    generation.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = PatternForgeState(**config)
        # Ensure hidden sets are sorted
        self.config.hidden_b_set = sorted(self.config.hidden_b_set)
        self.config.hidden_s_set = sorted(self.config.hidden_s_set)

    # -----------------------------------------------------------------------
    # Internal helpers
    # -----------------------------------------------------------------------

    def _check_active(self) -> bool:
        """Return True if episode is still active; False otherwise."""
        return self.config.is_active

    def _increment_calls(self) -> None:
        """Increment total_calls and deactivate if limit exceeded."""
        self.config.total_calls += 1
        if self.config.total_calls > 250:
            self.config.is_active = False

    def _count_neighbors(self, grid: List[List[int]], row: int, col: int) -> int:
        """Count live Moore neighbors on a toroidal grid."""
        total = 0
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                if dr == 0 and dc == 0:
                    continue
                r = (row + dr) % 32
                c = (col + dc) % 32
                total += grid[r][c]
        return total

    def _bounding_box(self, grid: List[List[int]]) -> dict:
        """Return the bounding-box dict of live cells."""
        live_rows = []
        live_cols = []
        for r in range(32):
            for c in range(32):
                if grid[r][c] == 1:
                    live_rows.append(r)
                    live_cols.append(c)
        if not live_rows:
            return {"min_row": 0, "max_row": 0, "min_col": 0, "max_col": 0}
        return {
            "min_row": min(live_rows),
            "max_row": max(live_rows),
            "min_col": min(live_cols),
            "max_col": max(live_cols),
        }

    def _apply_generation(self, grid: List[List[int]]) -> Tuple[List[List[int]], List[Tuple[int, int]], List[Tuple[int, int]]]:
        """Apply one generation of the hidden B/S rule.

        Returns (new_grid, births, deaths) where births are cells that
        became alive and deaths are cells that died, all determined from the
        input grid (simultaneous update).
        """
        new_grid = [[0] * 32 for _ in range(32)]
        births: List[Tuple[int, int]] = []
        deaths: List[Tuple[int, int]] = []
        b_set = self.config.hidden_b_set
        s_set = self.config.hidden_s_set

        for r in range(32):
            for c in range(32):
                n = self._count_neighbors(grid, r, c)
                if grid[r][c] == 1:
                    if n in s_set:
                        new_grid[r][c] = 1
                    else:
                        deaths.append((r, c))
                else:
                    if n in b_set:
                        new_grid[r][c] = 1
                        births.append((r, c))
        return new_grid, births, deaths

    def _record_experiment(self, births: List[Tuple[int, int]], deaths: List[Tuple[int, int]],
                           old_grid: List[List[int]], gen: int) -> None:
        """Record changes from the first generation into the experiment log."""
        for r, c in births:
            n = self._count_neighbors(old_grid, r, c)
            self.config.experiment_log.append({
                "live_neighbor_count": n,
                "was_birth": True,
                "was_death": False,
                "cell": (r, c),
                "generation": gen,
            })
        for r, c in deaths:
            n = self._count_neighbors(old_grid, r, c)
            self.config.experiment_log.append({
                "live_neighbor_count": n,
                "was_birth": False,
                "was_death": True,
                "cell": (r, c),
                "generation": gen,
            })

    def _match_target_with_tolerance(self) -> bool:
        """Check if current grid matches target_pattern with tolerance."""
        target_set = set(self.config.target_pattern)
        if not target_set:
            return False
        live_set = {(r, c) for r in range(32) for c in range(32)
                    if self.config.grid[r][c] == 1}
        tol = self.config.target_tolerance

        for tr, tc in target_set:
            if not any(abs(tr - lr) + abs(tc - lc) <= tol for lr, lc in live_set):
                return False

        for lr, lc in live_set:
            if not any(abs(tr - lr) + abs(tc - lc) <= tol for tr, tc in target_set):
                return False

        return True

    # -----------------------------------------------------------------------
    # Agent-facing tools
    # -----------------------------------------------------------------------

    @tool
    def set_cells(self, cells: list) -> dict:
        """Set specified cells to given states.

        Args:
            cells: List of [row, col, state] triples. state is 0 (dead) or 1 (alive).
                   Row and col must be 0..31; out-of-bounds entries are silently ignored.

        Returns:
            Dictionary with cells_set, generation (0), and live_count.
        """
        if not self._check_active():
            return "Episode is no longer active."

        self._increment_calls()

        count = 0
        for entry in cells:
            if not isinstance(entry, (list, tuple)) or len(entry) < 3:
                continue
            r, c, s = entry[0], entry[1], entry[2]
            if 0 <= r < 32 and 0 <= c < 32 and s in (0, 1):
                self.config.grid[r][c] = s
                count += 1

        self.config.generation = 0
        live = sum(sum(row) for row in self.config.grid)
        return {"cells_set": count, "generation": 0, "live_count": live}

    @tool
    def clear_grid(self) -> dict:
        """Set every cell to 0 (dead). Resets generation to 0.

        Returns:
            Dictionary with generation (0) and live_count (0).
        """
        if not self._check_active():
            return "Episode is no longer active."

        self._increment_calls()

        self.config.grid = [[0] * 32 for _ in range(32)]
        self.config.generation = 0
        return {"generation": 0, "live_count": 0}

    @tool
    def step(self, generations: int) -> dict:
        """Advance the grid by the specified number of generations.

        All births and deaths occur simultaneously each generation using the
        hidden B/S rule with Moore neighbourhood on a toroidal grid. Only
        changes from the *first* generation are reported in births/deaths.

        Args:
            generations: Number of generations to advance (1–100).

        Returns:
            Dictionary with generations_advanced, new_generation, live_count,
            births, deaths, and bounding_box.
        """
        if not self._check_active():
            return "Episode is no longer active."

        if not isinstance(generations, int) or generations < 1 or generations > 100:
            return {"error": "generations must be an integer between 1 and 100."}

        self._increment_calls()

        max_step = min(generations, 10000 - self.config.generation)
        if max_step <= 0:
            return {"generations_advanced": 0, "new_generation": self.config.generation,
                    "live_count": sum(sum(row) for row in self.config.grid),
                    "births": [], "deaths": [],
                    "bounding_box": self._bounding_box(self.config.grid)}

        first_gen_births: List[Tuple[int, int]] = []
        first_gen_deaths: List[Tuple[int, int]] = []
        old_grid_snapshot = [row[:] for row in self.config.grid]

        for gen_idx in range(1, max_step + 1):
            new_grid, births, deaths = self._apply_generation(self.config.grid)
            if gen_idx == 1:
                first_gen_births = births
                first_gen_deaths = deaths
                self._record_experiment(births, deaths, old_grid_snapshot,
                                        self.config.generation + 1)
            self.config.grid = new_grid

        self.config.generation += max_step

        live = sum(sum(row) for row in self.config.grid)
        bbox = self._bounding_box(self.config.grid)

        first_gen_births.sort()
        first_gen_deaths.sort()

        return {
            "generations_advanced": max_step,
            "new_generation": self.config.generation,
            "live_count": live,
            "births": first_gen_births,
            "deaths": first_gen_deaths,
            "bounding_box": bbox,
        }

    @tool
    def read_grid(self) -> dict:
        """Return the full 32×32 grid state.

        Returns:
            Dictionary with grid, generation, and live_count.
        """
        self._increment_calls()
        grid_copy = [row[:] for row in self.config.grid]
        live = sum(sum(row) for row in grid_copy)
        return {"grid": grid_copy, "generation": self.config.generation, "live_count": live}

    @tool
    def read_region(self, top_row: int, left_col: int, bottom_row: int, right_col: int) -> dict:
        """Return a subgrid of the full grid.

        Coordinates are clamped to [0,31]. If bottom_row < top_row or
        right_col < left_col, they are swapped before reading.

        Args:
            top_row: Top row of the subgrid.
            left_col: Left column of the subgrid.
            bottom_row: Bottom row of the subgrid.
            right_col: Right column of the subgrid.

        Returns:
            Dictionary with region, and the actual coordinate bounds used.
        """
        self._increment_calls()

        t = max(0, min(31, top_row))
        l = max(0, min(31, left_col))
        b = max(0, min(31, bottom_row))
        r = max(0, min(31, right_col))

        if b < t:
            t, b = b, t
        if r < l:
            l, r = r, l

        region = [self.config.grid[row][l:r + 1] for row in range(t, b + 1)]
        return {
            "region": region,
            "top_row": t,
            "left_col": l,
            "bottom_row": b,
            "right_col": r,
        }

    @tool
    def get_statistics(self) -> dict:
        """Return aggregate grid statistics.

        Returns:
            Dictionary with live_count, bounding_box, density, and clusters.
        """
        self._increment_calls()

        live = sum(sum(row) for row in self.config.grid)
        bbox = self._bounding_box(self.config.grid)
        density = live / 1024.0
        clusters = _count_clusters(self.config.grid)

        return {
            "live_count": live,
            "bounding_box": bbox,
            "density": density,
            "clusters": clusters,
        }

    @tool
    def declare_rule(self, birth_set: list, survival_set: list) -> dict:
        """Submit a guessed birth set and survival set for the hidden rule.

        Args:
            birth_set: Sorted list of neighbor counts (0–8) that cause a dead
                       cell to become alive.
            survival_set: Sorted list of neighbor counts (0–8) that allow a
                          live cell to survive.

        Returns:
            Dictionary indicating success (phase changes to construction and
            target revealed) or failure (generic message, phase unchanged).
        """
        if not self._check_active():
            return "Episode is no longer active."

        if self.config.phase == "construction":
            return {"success": False, "phase": "construction",
                    "message": "Rule already declared."}

        # Validate inputs: must be lists of ints 0–8
        if not isinstance(birth_set, list) or not isinstance(survival_set, list):
            return {"success": False, "phase": "discovery",
                    "message": "Invalid condition set — values must be 0–8."}

        try:
            b = sorted([int(x) for x in birth_set])
            s = sorted([int(x) for x in survival_set])
        except (TypeError, ValueError):
            return {"success": False, "phase": "discovery",
                    "message": "Invalid condition set — values must be 0–8."}

        if any(x < 0 or x > 8 for x in b) or any(x < 0 or x > 8 for x in s):
            return {"success": False, "phase": "discovery",
                    "message": "Invalid condition set — values must be 0–8."}

        self._increment_calls()

        if b == self.config.hidden_b_set and s == self.config.hidden_s_set:
            self.config.phase = "construction"
            self.config.rule_declared = True

            pattern, target_gen, tol = _select_target(
                self.config.hidden_b_set, self.config.hidden_s_set
            )
            self.config.target_pattern = pattern
            self.config.target_generation = target_gen
            self.config.target_tolerance = tol

            return {
                "success": True,
                "phase": "construction",
                "target_pattern": pattern,
                "target_generation": target_gen,
                "target_tolerance": tol,
                "message": "Rule confirmed. Construct a seed that produces the target pattern at generation {}.".format(target_gen),
            }
        else:
            return {
                "success": False,
                "phase": "discovery",
                "message": "That rule does not match the observed dynamics. Keep experimenting.",
            }

    @tool
    def verify_construction(self) -> dict:
        """Check if the current grid matches the target pattern with tolerance.

        Only valid when phase is 'construction' and generation equals
        target_generation. On success the episode ends (is_active = False).

        Returns:
            Dictionary with success status and message.
        """
        if not self._check_active():
            return "Episode is no longer active."

        if self.config.phase != "construction":
            return {"success": False,
                    "message": "Cannot verify — rule not yet declared."}

        self._increment_calls()

        if self.config.generation != self.config.target_generation:
            live = sum(sum(row) for row in self.config.grid)
            return {
                "success": False,
                "message": "Target not matched. Your grid at generation {} has {} live cells; target has {}.".format(
                    self.config.generation, live, len(self.config.target_pattern)
                ),
            }

        if self._match_target_with_tolerance():
            self.config.is_active = False
            return {"success": True,
                    "message": "Construction verified! The target pattern has been achieved."}
        else:
            live = sum(sum(row) for row in self.config.grid)
            return {
                "success": False,
                "message": "Target not matched. Your grid at generation {} has {} live cells; target has {}.".format(
                    self.config.generation, live, len(self.config.target_pattern)
                ),
            }

    @tool
    def get_experiment_log(self) -> dict:
        """Return the internal log of step observations.

        Each entry captures changes from the first generation of a step call:
        neighbor count before the step, whether the cell was born or died,
        the cell coordinates, and the generation.

        Returns:
            Dictionary with entries list.
        """
        self._increment_calls()
        return {"entries": list(self.config.experiment_log)}

    @tool
    def status(self) -> dict:
        """Return a compact read-only snapshot of the environment.

        Returns:
            Dictionary with phase, generation, live_count, total_calls,
            is_active, rule_declared, call_limit, and target_generation
            (if in construction phase).
        """
        self._increment_calls()
        result = {
            "phase": self.config.phase,
            "generation": self.config.generation,
            "live_count": sum(sum(row) for row in self.config.grid),
            "total_calls": self.config.total_calls,
            "is_active": self.config.is_active,
            "rule_declared": self.config.rule_declared,
            "call_limit": 250,
        }
        if self.config.phase == "construction":
            result["target_generation"] = self.config.target_generation
        else:
            result["target_generation"] = None
        return result


TOOL_CLASS = PatternForge
