from pydantic import BaseModel, Field
from typing import List, Tuple, Dict, Optional, Any

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Helper functions (deterministic, no random/hash)
# ---------------------------------------------------------------------------

_GRID_SIZE = 32


def _toroidal(r: int, c: int) -> Tuple[int, int]:
    """Wrap coordinates to the toroidal [0,31]×[0,31] grid."""
    return r % _GRID_SIZE, c % _GRID_SIZE


def _neighbors(r: int, c: int):
    """Yield the 8 Moore-neighbor coordinates of (r,c) on the torus."""
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr == 0 and dc == 0:
                continue
            yield (r + dr) % _GRID_SIZE, (c + dc) % _GRID_SIZE


def _count_live(grid: List[List[int]], r: int, c: int) -> int:
    """Count how many of (r,c)'s 8 neighbours are alive (1)."""
    return sum(1 for nr, nc in _neighbors(r, c) if grid[nr][nc] == 1)


def _live_count(grid: List[List[int]]) -> int:
    """Return total number of live cells on the grid."""
    return sum(sum(row) for row in grid)


def _bounding_box(grid: List[List[int]]) -> Dict[str, int]:
    """Return the smallest rectangle enclosing all live cells.

    Returns a dict with keys min_row, max_row, min_col, max_col.
    If the grid is empty every key is 0.
    """
    live = [(r, c) for r in range(_GRID_SIZE) for c in range(_GRID_SIZE)
            if grid[r][c] == 1]
    if not live:
        return {"min_row": 0, "max_row": 0, "min_col": 0, "max_col": 0}
    return {
        "min_row": min(r for r, _ in live),
        "max_row": max(r for r, _ in live),
        "min_col": min(c for _, c in live),
        "max_col": max(c for _, c in live),
    }


def _count_clusters(grid: List[List[int]]) -> int:
    """Count connected components of live cells using 8-connectivity (Moore)."""
    visited = [[False] * _GRID_SIZE for _ in range(_GRID_SIZE)]
    clusters = 0
    for r in range(_GRID_SIZE):
        for c in range(_GRID_SIZE):
            if grid[r][c] == 1 and not visited[r][c]:
                clusters += 1
                stack = [(r, c)]
                visited[r][c] = True
                while stack:
                    cr, cc = stack.pop()
                    for nr, nc in _neighbors(cr, cc):
                        if grid[nr][nc] == 1 and not visited[nr][nc]:
                            visited[nr][nc] = True
                            stack.append((nr, nc))
    return clusters


def _step_grid(grid: List[List[int]], b_set: List[int],
               s_set: List[int]) -> List[List[int]]:
    """Advance the grid by exactly one generation using the B/S rule.

    Returns the new grid.  The original is not modified.
    """
    new_grid = [[0] * _GRID_SIZE for _ in range(_GRID_SIZE)]
    for r in range(_GRID_SIZE):
        for c in range(_GRID_SIZE):
            n = _count_live(grid, r, c)
            if grid[r][c] == 1:
                new_grid[r][c] = 1 if n in s_set else 0
            else:
                new_grid[r][c] = 1 if n in b_set else 0
    return new_grid


def _rule_hash(b_set: List[int], s_set: List[int]) -> int:
    """Deterministic integer derived from a B/S rule (no built-in hash)."""
    return sum(b_set) * 100 + sum(s_set)


# ---------------------------------------------------------------------------
# Reference target-pattern pools (deterministically indexed)
# ---------------------------------------------------------------------------

_TARGET_POOLS: Dict[str, List[Tuple[List[Tuple[int, int]], int]]] = {
    "B3/S23": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 5),   # 2×2 block
        ([(10, 9), (10, 10), (10, 11)], 2),                # blinker (horizontal)
    ],
    "B36/S23": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 5),
    ],
    "B34/S34": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 5),
    ],
    "B3/S125": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 3),
    ],
    "B3678/S34678": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 5),
    ],
    "B368/S245": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 5),
    ],
    "B3/S12345": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 5),
    ],
    "B36/S125": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 2),    # 2×2 block
        ([(9, 9), (9, 10), (10, 9), (10, 10)], 4),         # glider (2×2 moving)
    ],
    "B3/S013": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 5),
    ],
    "B38/S238": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 5),
    ],
    "B35/S236": [
        ([(10, 10), (10, 11), (11, 10), (11, 11)], 5),
    ],
}

_DEFAULT_TARGETS: List[Tuple[List[Tuple[int, int]], int]] = [
    ([(10, 10), (10, 11), (11, 10), (11, 11)], 5),
    ([(10, 9), (10, 10), (10, 11)], 2),
]


def _select_target(b_set: List[int], s_set: List[int]) -> Tuple[List[Tuple[int, int]], int]:
    """Deterministically pick a target pattern for the given rule."""
    rule_str = f"B{''.join(str(d) for d in sorted(b_set))}/S{''.join(str(d) for d in sorted(s_set))}"
    pool = _TARGET_POOLS.get(rule_str, _DEFAULT_TARGETS)
    idx = _rule_hash(b_set, s_set) % len(pool)
    pattern, gen = pool[idx]
    return (list(pattern), gen)


# ---------------------------------------------------------------------------
# Database schema – Pydantic v2 models
# ---------------------------------------------------------------------------


class ExperimentLogEntry(BaseModel):
    """A record of a cell state change during the first generation of a step call.

    Stores the neighbour count *before* the transition and whether
    the cell was born (0→1) or died (1→0).
    """
    live_neighbor_count: int = Field(
        ..., ge=0, le=8,
        description="Number of alive neighbours before the step (0–8)"
    )
    was_birth: bool = Field(
        ..., description="True if the cell changed from dead (0) to alive (1)"
    )
    was_death: bool = Field(
        ..., description="True if the cell changed from alive (1) to dead (0)"
    )
    cell: Tuple[int, int] = Field(
        ..., description="(row, col) coordinates of the cell that changed"
    )
    generation: int = Field(
        ..., ge=0,
        description="Generation number *after* the first step (e.g. 1 after step(1))"
    )


class PatternForgeState(BaseModel):
    """Top-level model holding the complete PatternForge environment state."""

    grid: List[List[int]] = Field(
        default_factory=lambda: [[0] * _GRID_SIZE for _ in range(_GRID_SIZE)],
        description="32×32 toroidal grid of binary cells (0=dead, 1=alive)"
    )
    generation: int = Field(
        default=0, ge=0, le=10000,
        description="Current generation count"
    )
    phase: str = Field(
        default="discovery",
        pattern=r"^(discovery|construction)$",
        description="Episode phase: 'discovery' or 'construction'"
    )
    is_active: bool = Field(
        default=True,
        description="True while the episode can proceed"
    )
    total_calls: int = Field(
        default=0, ge=0, le=250,
        description="Cumulative tool-call count"
    )

    # --- hidden rule (never returned by any tool) ---
    hidden_b_set: List[int] = Field(
        default=[3],
        description="Birth conditions (neighbour counts 0–8 that cause a dead cell to become alive)"
    )
    hidden_s_set: List[int] = Field(
        default=[2, 3],
        description="Survival conditions (neighbour counts 0–8 that keep a live cell alive)"
    )

    # --- rule-declaration & construction ---
    rule_declared: bool = Field(
        default=False,
        description="True after a successful declare_rule call"
    )
    target_pattern: List[Tuple[int, int]] = Field(
        default=[],
        description="Coordinates of the target pattern the agent must reproduce"
    )
    target_generation: int = Field(
        default=0, ge=0, le=200,
        description="Generation at which grid must match target_pattern"
    )
    target_tolerance: int = Field(
        default=1, ge=0, le=3,
        description="Manhattan-distance tolerance for matching target cells"
    )

    # --- internal experiment log (never returned directly, see get_experiment_log) ---
    experiment_log: List[ExperimentLogEntry] = Field(
        default=[],
        description="Cumulative log of cell changes observed during step calls"
    )

    # --- discovery tracking for potential hint use ---
    discovery_count_b: int = Field(
        default=0, ge=0, le=9,
        description="Number of B conditions empirically verified"
    )
    discovery_count_s: int = Field(
        default=0, ge=0, le=9,
        description="Number of S conditions empirically verified"
    )


DATABASE_SCHEMA = [ExperimentLogEntry, PatternForgeState]

# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class PatternForge:
    """Cellular automaton rule-discovery environment on a 32×32 toroidal grid.

    The agent must discover the hidden outer-totalistic birth/survival rule
    (B{set}/S{set}) by designing controlled pattern experiments, then correctly
    declare the rule to unlock a construction phase where a target pattern must
    be engineered from scratch.
    """

    def __init__(self, config: dict):
        """Initialise the environment; ALL state lives in self.config."""
        self.config = PatternForgeState(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _check_active(self) -> bool:
        """Return True if the episode is still active, else False."""
        return self.config.is_active

    def _enforce_call_budget(self) -> Optional[str]:
        """Increment call count; return an error message if limit reached."""
        self.config.total_calls += 1
        if self.config.total_calls >= 250:
            self.config.is_active = False
            return "Episode is no longer active."
        return None

    def _sort_sets(self, b: List[int], s: List[int]) -> Tuple[List[int], List[int]]:
        """Return sorted copies of the two sets."""
        return sorted(b), sorted(s)

    def _copy_grid(self) -> List[List[int]]:
        """Return a deep copy of the current grid."""
        return [row[:] for row in self.config.grid]

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def set_cells(self, cells: List[Tuple[int, int, int]]) -> dict:
        """Set specified cells to a given state (0=dead, 1=alive).

        Does NOT clear other cells — only overwrites the given positions.
        Out-of-bounds coordinates are silently ignored.
        Resets generation to 0.

        Args:
            cells: Each element is ``(row, col, state)``.  row and col must be
                in 0..31; if not the entry is ignored.  state is 0 or 1.

        Returns:
            Dictionary with ``cells_set`` (number of valid coordinates), ``generation`` (0),
            and ``live_count`` (total live cells after the operation).
        """
        # Call-budget check
        err = self._enforce_call_budget()
        if err is not None:
            return {"error": err}

        if not self._check_active():
            return {"error": "Episode is no longer active."}

        valid = 0
        for row, col, state in cells:
            if 0 <= row < _GRID_SIZE and 0 <= col < _GRID_SIZE:
                self.config.grid[row][col] = 1 if state else 0
                valid += 1
        if valid > 0:
            self.config.generation = 0
        lc = _live_count(self.config.grid)
        return {"cells_set": valid, "generation": self.config.generation, "live_count": lc}

    @tool
    def clear_grid(self) -> dict:
        """Set every cell to 0 (dead).  Resets generation to 0.

        Does NOT change the phase or rule-declared status.

        Returns:
            Dictionary with ``generation`` (0) and ``live_count`` (0).
        """
        err = self._enforce_call_budget()
        if err is not None:
            return {"error": err}
        if not self._check_active():
            return {"error": "Episode is no longer active."}

        for r in range(_GRID_SIZE):
            for c in range(_GRID_SIZE):
                self.config.grid[r][c] = 0
        self.config.generation = 0
        return {"generation": 0, "live_count": 0}

    @tool
    def step(self, generations: int) -> dict:
        """Advance the grid by the given number of generations.

        Uses the hidden B/S rule.  All births and deaths occur simultaneously
        at each generation using the Moore neighbourhood.  The grid is toroidal.

        The returned ``births`` and ``deaths`` lists only include cells that
        changed during the **first** generation of the step (not cumulative).

        The experiment log is also updated with first-generation changes.

        Args:
            generations: Number of generations to advance (1–100).

        Returns:
            Dictionary with ``generations_advanced``, ``new_generation``,
            ``live_count``, ``births`` (list of (r,c) tuples), ``deaths``,
            and ``bounding_box``.
        """
        err = self._enforce_call_budget()
        if err is not None:
            return {"error": err}
        if not self._check_active():
            return {"error": "Episode is no longer active."}

        if not (1 <= generations <= 100):
            return {"error": "generations must be between 1 and 100."}

        b_set = self.config.hidden_b_set
        s_set = self.config.hidden_s_set

        # Track first-generation changes
        first_births: List[Tuple[int, int]] = []
        first_deaths: List[Tuple[int, int]] = []

        for gen in range(generations):
            old_grid = self._copy_grid()
            new_grid = _step_grid(old_grid, b_set, s_set)

            if gen == 0:
                # Record first-generation changes
                for r in range(_GRID_SIZE):
                    for c in range(_GRID_SIZE):
                        old_val = old_grid[r][c]
                        new_val = new_grid[r][c]
                        if old_val != new_val:
                            n_count = _count_live(old_grid, r, c)
                            if new_val == 1:  # birth
                                first_births.append((r, c))
                                self.config.experiment_log.append(
                                    ExperimentLogEntry(
                                        live_neighbor_count=n_count,
                                        was_birth=True,
                                        was_death=False,
                                        cell=(r, c),
                                        generation=self.config.generation + 1,
                                    )
                                )
                            else:  # death
                                first_deaths.append((r, c))
                                self.config.experiment_log.append(
                                    ExperimentLogEntry(
                                        live_neighbor_count=n_count,
                                        was_birth=False,
                                        was_death=True,
                                        cell=(r, c),
                                        generation=self.config.generation + 1,
                                    )
                                )

            self.config.grid = new_grid
            self.config.generation += 1

        lc = _live_count(self.config.grid)
        bb = _bounding_box(self.config.grid)
        return {
            "generations_advanced": generations,
            "new_generation": self.config.generation,
            "live_count": lc,
            "births": first_births,
            "deaths": first_deaths,
            "bounding_box": bb,
        }

    @tool
    def read_grid(self) -> dict:
        """Return the full 32×32 grid, current generation, and live count.

        Never fails when the episode is active.

        Returns:
            Dictionary with ``grid`` (list of 32 rows, each a list of 32 ints),
            ``generation``, and ``live_count``.
        """
        err = self._enforce_call_budget()
        if err is not None:
            return {"error": err}
        # read_grid never fails when active
        return {
            "grid": self._copy_grid(),
            "generation": self.config.generation,
            "live_count": _live_count(self.config.grid),
        }

    @tool
    def read_region(self, top_row: int, left_col: int,
                    bottom_row: int, right_col: int) -> dict:
        """Return a subgrid of the full grid.

        Coordinates are clamped to [0,31].  If ``bottom_row`` < ``top_row``
        or ``right_col`` < ``left_col`` they are swapped.

        Args:
            top_row: Top row of the region (0–31).
            left_col: Left column of the region (0–31).
            bottom_row: Bottom row of the region (0–31).
            right_col: Right column of the region (0–31).

        Returns:
            Dictionary with ``region`` (list of rows), ``top_row``, ``left_col``,
            ``bottom_row``, ``right_col`` (the actual clamped/swapped values).
        """
        err = self._enforce_call_budget()
        if err is not None:
            return {"error": err}

        # Clamp
        t = max(0, min(31, top_row))
        l = max(0, min(31, left_col))
        b = max(0, min(31, bottom_row))
        r = max(0, min(31, right_col))
        # Swap if needed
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
            Dictionary with ``live_count``, ``bounding_box``, ``density``
            (live / total cells), and ``clusters`` (8-connected components).
        """
        err = self._enforce_call_budget()
        if err is not None:
            return {"error": err}

        lc = _live_count(self.config.grid)
        bb = _bounding_box(self.config.grid)
        density = lc / (_GRID_SIZE * _GRID_SIZE)
        clusters = _count_clusters(self.config.grid)
        return {
            "live_count": lc,
            "bounding_box": bb,
            "density": density,
            "clusters": clusters,
        }

    @tool
    def declare_rule(self, birth_set: List[int], survival_set: List[int]) -> dict:
        """Attempt to declare the hidden B/S rule.

        If both sets match exactly, advances the episode to the **construction**
        phase and reveals a target pattern the agent must build.

        Args:
            birth_set: Sorted list of neighbour counts (0–8) believed to cause
                births.
            survival_set: Sorted list of neighbour counts (0–8) believed to
                cause survival.

        Returns:
            On success: ``{"success": True, "phase": "construction", ...}``
            with target details.
            On failure: ``{"success": False, "phase": "discovery", ...}``
            with a generic message.  Never reveals which part was wrong.
        """
        err = self._enforce_call_budget()
        if err is not None:
            return {"error": err}
        if not self._check_active():
            return {"error": "Episode is no longer active."}

        if self.config.phase == "construction":
            return {"error": "Rule already declared."}

        # Validate ranges
        for v in birth_set:
            if v < 0 or v > 8:
                return {"success": False, "phase": "discovery",
                        "message": "Invalid condition set — values must be 0–8."}
        for v in survival_set:
            if v < 0 or v > 8:
                return {"success": False, "phase": "discovery",
                        "message": "Invalid condition set — values must be 0–8."}

        b_guess = sorted(birth_set)
        s_guess = sorted(survival_set)
        b_hidden = sorted(self.config.hidden_b_set)
        s_hidden = sorted(self.config.hidden_s_set)

        if b_guess == b_hidden and s_guess == s_hidden:
            # Success — advance phase
            self.config.phase = "construction"
            self.config.rule_declared = True
            pattern, tgen = _select_target(self.config.hidden_b_set,
                                           self.config.hidden_s_set)
            self.config.target_pattern = pattern
            self.config.target_generation = tgen
            self.config.target_tolerance = 1
            return {
                "success": True,
                "phase": "construction",
                "target_pattern": pattern,
                "target_generation": tgen,
                "target_tolerance": 1,
                "message": "Rule confirmed. Construct a seed that produces "
                           "the target pattern at generation {}.".format(tgen),
            }
        else:
            return {
                "success": False,
                "phase": "discovery",
                "message": "That rule does not match the observed dynamics. "
                           "Keep experimenting.",
            }

    @tool
    def verify_construction(self) -> dict:
        """Check whether the current grid matches the target pattern.

        Requires the episode to be in the **construction** phase and the
        current generation to equal the target generation.  Each live cell
        in the target must have a live cell within Manhattan distance
        ``target_tolerance`` (always 1) and *vice versa*.

        On success the episode ends (``is_active`` becomes False).

        Returns:
            Dictionary with ``success`` and a message.
        """
        err = self._enforce_call_budget()
        if err is not None:
            return {"error": err}
        if not self._check_active():
            return {"error": "Episode is no longer active."}

        if self.config.phase != "construction":
            return {"error": "Cannot verify — rule not yet declared."}

        if not self.config.rule_declared:
            return {"error": "Cannot verify — rule not yet declared."}

        current_gen = self.config.generation
        target_gen = self.config.target_generation
        tol = self.config.target_tolerance

        if current_gen != target_gen:
            return {
                "success": False,
                "message": f"Target not matched. Your grid at generation "
                           f"{current_gen} has {_live_count(self.config.grid)} "
                           f"live cells; target has {len(self.config.target_pattern)}.",
            }

        # Check: every target cell has a live grid cell within Manhattan distance tol
        grid_live = [(r, c) for r in range(_GRID_SIZE) for c in range(_GRID_SIZE)
                     if self.config.grid[r][c] == 1]

        # Every target cell covered
        for tr, tc in self.config.target_pattern:
            covered = False
            for gr, gc in grid_live:
                if abs(tr - gr) + abs(tc - gc) <= tol:
                    covered = True
                    break
            if not covered:
                return {
                    "success": False,
                    "message": f"Target not matched. Your grid at generation "
                               f"{current_gen} has {len(grid_live)} live cells; "
                               f"target has {len(self.config.target_pattern)}.",
                }

        # Every grid live cell is close to some target cell
        for gr, gc in grid_live:
            close = False
            for tr, tc in self.config.target_pattern:
                if abs(tr - gr) + abs(tc - gc) <= tol:
                    close = True
                    break
            if not close:
                return {
                    "success": False,
                    "message": f"Target not matched. Your grid at generation "
                               f"{current_gen} has {len(grid_live)} live cells; "
                               f"target has {len(self.config.target_pattern)}.",
                }

        # Success
        self.config.is_active = False
        return {
            "success": True,
            "message": "Construction verified! The target pattern has been achieved.",
        }

    @tool
    def get_experiment_log(self) -> dict:
        """Return the cumulative experiment log.

        Each entry records a cell that changed state during the **first**
        generation of a past ``step`` call, along with its neighbour count
        before the transition.

        Returns:
            Dictionary with key ``entries`` containing a list of dicts with
            keys ``live_neighbor_count``, ``was_birth``, ``was_death``,
            ``cell``, and ``generation``.
        """
        err = self._enforce_call_budget()
        if err is not None:
            return {"error": err}

        return {
            "entries": [
                {
                    "live_neighbor_count": e.live_neighbor_count,
                    "was_birth": e.was_birth,
                    "was_death": e.was_death,
                    "cell": e.cell,
                    "generation": e.generation,
                }
                for e in self.config.experiment_log
            ]
        }

    @tool
    def status(self) -> dict:
        """Return a compact read-only snapshot of the environment.

        Returns:
            Dictionary with ``phase``, ``generation``, ``live_count``,
            ``total_calls``, ``is_active``, ``rule_declared``,
            ``call_limit`` (250), and ``target_generation`` (None if not
            in construction phase).
        """
        err = self._enforce_call_budget()
        if err is not None:
            return {"error": err}

        return {
            "phase": self.config.phase,
            "generation": self.config.generation,
            "live_count": _live_count(self.config.grid),
            "total_calls": self.config.total_calls,
            "is_active": self.config.is_active,
            "rule_declared": self.config.rule_declared,
            "call_limit": 250,
            "target_generation": (
                self.config.target_generation
                if self.config.phase == "construction" and self.config.rule_declared
                else None
            ),
        }


TOOL_CLASS = PatternForge
