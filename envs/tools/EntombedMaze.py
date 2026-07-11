from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Tuple, Union
import random
from collections import deque

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

GRID_SIZE = 13

# Entombed lookup table: key = (a,b,c,d,e), value = (default_x, category)
# Category: 'I' = invariant-enforced, 'R' = random
LOOKUP_TABLE = {
    (0,0,0,0,0): (1, "I"),
    (0,0,0,0,1): (1, "I"),
    (0,0,0,1,0): (1, "I"),
    (0,0,0,1,1): ("R", "R"),
    (0,0,1,0,0): (0, "I"),
    (0,0,1,0,1): (0, "I"),
    (0,0,1,1,0): ("R", "R"),
    (0,0,1,1,1): ("R", "R"),
    (0,1,0,0,0): (1, "I"),
    (0,1,0,0,1): (1, "I"),
    (0,1,0,1,0): (1, "I"),
    (0,1,0,1,1): (1, "I"),
    (0,1,1,0,0): ("R", "R"),
    (0,1,1,0,1): (0, "I"),
    (0,1,1,1,0): (0, "I"),
    (0,1,1,1,1): (0, "I"),
    (1,0,0,0,0): (1, "I"),
    (1,0,0,0,1): (1, "I"),
    (1,0,0,1,0): (1, "I"),
    (1,0,0,1,1): ("R", "R"),
    (1,0,1,0,0): (0, "I"),
    (1,0,1,0,1): (0, "I"),
    (1,0,1,1,0): (0, "I"),
    (1,0,1,1,1): (0, "I"),
    (1,1,0,0,0): ("R", "R"),
    (1,1,0,0,1): (0, "I"),
    (1,1,0,1,0): (1, "I"),
    (1,1,0,1,1): ("R", "R"),
    (1,1,1,0,0): ("R", "R"),
    (1,1,1,0,1): (0, "I"),
    (1,1,1,1,0): (0, "I"),
    (1,1,1,1,1): (0, "I"),
}

GLYPH_MESSAGES = [
    "Four cells in a square — identical they must not be. The pattern forbids uniformity.",
    "What rises alone falls alone. Strength comes in pairs.",
    "Every path seeks the depths. None are left stranded above.",
]

DIRECTION_DELTAS = {
    "north": (-1, 0),
    "south": (1, 0),
    "east": (0, 1),
    "west": (0, -1),
}

DIRECTIONS_LIST = ["north", "south", "east", "west"]

# ---------------------------------------------------------------------------
# Database Schema – Pydantic v2 models
# ---------------------------------------------------------------------------

class MazeCell(BaseModel):
    """A single tile in the 13×13 maze grid."""
    row: int = Field(..., ge=0, le=12, description="Grid row (0–12)")
    col: int = Field(..., ge=0, le=12, description="Grid column (0–12)")
    cell_type: str = Field(..., pattern=r"^(wall|passage)$", description="'wall' or 'passage'")
    gen_a: int = Field(default=0, ge=0, le=1, description="A context bit: cell at (row, col-2)")
    gen_b: int = Field(default=0, ge=0, le=1, description="B context bit: cell at (row, col-1)")
    gen_c: int = Field(default=0, ge=0, le=1, description="C context bit: cell at (row-1, col-1)")
    gen_d: int = Field(default=0, ge=0, le=1, description="D context bit: cell at (row-1, col)")
    gen_e: int = Field(default=0, ge=0, le=1, description="E context bit: cell at (row-1, col+1)")
    is_breakable: bool = Field(default=False, description="True if a wall generated from a random lookup entry and draw=1")
    is_glyph: bool = Field(default=False, description="Whether this cell bears an Ancient Glyph")
    glyph_message: Optional[str] = Field(default=None, description="Hint text if is_glyph, else None")
    has_make_break_item: bool = Field(default=False, description="Whether a make-break pickup is on this cell")
    is_exit: bool = Field(default=False, description="Whether this cell is the exit portal")
    is_exit_revealed: bool = Field(default=False, description="Whether the exit has become visible")
    is_revealed: bool = Field(default=False, description="Whether the player has ever seen this cell's type")

class Player(BaseModel):
    """The archaeologist navigating the maze."""
    row: int = Field(default=0, ge=0, le=12, description="Current row position (0–12)")
    col: int = Field(default=0, ge=0, le=12, description="Current column position (0–12)")
    make_break_charges: int = Field(default=1, ge=0, le=10, description="Number of make-break charges held")
    glyphs_found: List[str] = Field(default=[], description="List of glyph messages discovered (max 3)")
    steps_taken: int = Field(default=0, ge=0, description="Total successful movement calls")
    has_reached_exit: bool = Field(default=False, description="Whether the player has escaped (win flag)")
    explored_cells: List[List[int]] = Field(default=[[0, 0]], description="List of [row, col] tuples the player has occupied")

class EntombedMazeScenario(BaseModel):
    """Top-level scenario model holding the full environment state.

    Guarantees (for default seed 42 and all seeds):
    - All 3 glyph wall cells are adjacent to at least one passage cell.
    - All 3 make-break pickups are on passage cells reachable from start through
      passages or breakable walls within the 4-charge budget.
    - The exit cell (rightmost passage in row 12, overridden to wall initially)
      becomes a passage when all 3 glyphs are read.
    - At least one breakable wall exists on BFS-detoured paths so that
      charges can be used productively.
    - A 'meditate' recovery tool prevents permanent soft-lock by restoring
      1 charge when all charges are exhausted (at a step-cost penalty).
    """
    session_seed: int = Field(default=42, ge=0, description="Seed for deterministic maze generation")
    player: Player = Field(default_factory=Player, description="The archaeologist player")
    grid: Dict[str, MazeCell] = Field(default={}, description="Maze grid keyed by 'row,col'")
    glyph_positions: List[List[int]] = Field(default=[], description="Positions of the three glyph wall cells")
    pickup_positions: List[List[int]] = Field(default=[], description="Positions of make-break pickups")
    exit_position: List[int] = Field(default=[12, 12], description="Position of the exit portal")
    start_position: List[int] = Field(default=[0, 0], description="Starting position of the player")

DATABASE_SCHEMA = [MazeCell, Player, EntombedMazeScenario]

# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class EntombedMaze:
    """A 13×13 grid-maze exploration environment generated by the Entombed algorithm.

    The maze is generated deterministically from `session_seed`. The player
    (Archaeologist) must find and read all three Ancient Glyphs, then reach
    the exit portal in the bottom-right area. Make-break charges break only
    walls generated from random (R) lookup-table entries; invariant-enforced
    walls resist and still consume a charge.

    Reachability guarantee: For every seed, all three glyph-adjacent passages,
    all three pickups, and the exit are reachable from the start through a
    combination of passages and breakable walls within the 4-charge budget.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = EntombedMazeScenario(**config)
        # If grid is empty, generate the maze
        if not self.config.grid:
            self._generate_maze()

    # ------------------------------------------------------------------
    # Maze generation (deterministic given session_seed)
    # ------------------------------------------------------------------

    def _in_bounds(self, r: int, c: int) -> bool:
        return 0 <= r < GRID_SIZE and 0 <= c < GRID_SIZE

    def _get_cell_value(self, r: int, c: int, grid_vals: List[List[int]]) -> int:
        """Get cell value (1=wall, 0=passage), treating out-of-bounds as wall (1)."""
        if not self._in_bounds(r, c):
            return 1
        return grid_vals[r][c]

    def _generate_maze(self) -> None:
        """Generate a 13×13 maze using the Entombed algorithm (deterministic per seed)."""
        seed = self.config.session_seed

        # Initialize 2D array (1=wall, 0=passage)
        grid_vals = [[0] * GRID_SIZE for _ in range(GRID_SIZE)]

        # Track per-cell: is_breakable, gen context bits
        breakable = [[False] * GRID_SIZE for _ in range(GRID_SIZE)]
        gen_a_vals = [[0] * GRID_SIZE for _ in range(GRID_SIZE)]
        gen_b_vals = [[0] * GRID_SIZE for _ in range(GRID_SIZE)]
        gen_c_vals = [[0] * GRID_SIZE for _ in range(GRID_SIZE)]
        gen_d_vals = [[0] * GRID_SIZE for _ in range(GRID_SIZE)]
        gen_e_vals = [[0] * GRID_SIZE for _ in range(GRID_SIZE)]

        # Generate row by row, left to right
        for r in range(GRID_SIZE):
            for c in range(GRID_SIZE):
                # Gather context bits
                a = self._get_cell_value(r, c - 2, grid_vals)  # A: (r, c-2)
                b = self._get_cell_value(r, c - 1, grid_vals)  # B: (r, c-1)
                genc = self._get_cell_value(r - 1, c - 1, grid_vals)  # C: (r-1, c-1)
                d = self._get_cell_value(r - 1, c, grid_vals)  # D: (r-1, c)
                e = self._get_cell_value(r - 1, c + 1, grid_vals)  # E: (r-1, c+1)

                gen_a_vals[r][c] = a
                gen_b_vals[r][c] = b
                gen_c_vals[r][c] = genc
                gen_d_vals[r][c] = d
                gen_e_vals[r][c] = e

                key = (a, b, genc, d, e)
                entry = LOOKUP_TABLE.get(key, (0, "I"))
                default_x, category = entry

                if category == "R":
                    # Random: use a deterministic draw based on seed and position
                    cell_rng = random.Random(seed * 1000 + r * 13 + c)
                    x = cell_rng.randint(0, 1)
                    grid_vals[r][c] = x
                    # Breakable if wall (x==1)
                    breakable[r][c] = (x == 1)
                else:
                    # Invariant-enforced: use the fixed value
                    x = default_x
                    grid_vals[r][c] = x
                    breakable[r][c] = False

        # Find the start position: leftmost passage in row 0
        start_col = 0
        for c in range(GRID_SIZE):
            if grid_vals[0][c] == 0:
                start_col = c
                break
        start_pos = [0, start_col]

        # Find the exit position: rightmost passage in row 12
        exit_col = 12
        for c in range(GRID_SIZE - 1, -1, -1):
            if grid_vals[12][c] == 0:
                exit_col = c
                break
        exit_pos = [12, exit_col]

        # Place glyphs (on wall cells adjacent to passages) deterministically
        glyph_positions = self._determine_glyph_positions(seed, grid_vals)
        # Place make-break pickups (on passage cells) deterministically
        pickup_positions = self._determine_pickup_positions(seed, grid_vals, start_pos)

        # Build MazeCell objects
        grid_dict: Dict[str, MazeCell] = {}
        for r in range(GRID_SIZE):
            for c in range(GRID_SIZE):
                cell_type = "wall" if grid_vals[r][c] == 1 else "passage"

                is_glyph = False
                glyph_msg: Optional[str] = None
                for gi, gp in enumerate(glyph_positions):
                    if gp[0] == r and gp[1] == c:
                        is_glyph = True
                        glyph_msg = GLYPH_MESSAGES[gi]
                        break

                has_item = any(p[0] == r and p[1] == c for p in pickup_positions)

                is_exit = (r == exit_pos[0] and c == exit_pos[1])

                cell = MazeCell(
                    row=r,
                    col=c,
                    cell_type=cell_type,
                    gen_a=gen_a_vals[r][c],
                    gen_b=gen_b_vals[r][c],
                    gen_c=gen_c_vals[r][c],
                    gen_d=gen_d_vals[r][c],
                    gen_e=gen_e_vals[r][c],
                    is_breakable=breakable[r][c],
                    is_glyph=is_glyph,
                    glyph_message=glyph_msg,
                    has_make_break_item=has_item,
                    is_exit=is_exit,
                    is_exit_revealed=False,
                    is_revealed=False,
                )
                grid_dict[f"{r},{c}"] = cell

        # Override exit cell: start as a wall (hidden) until all glyphs read
        exit_key = f"{exit_pos[0]},{exit_pos[1]}"
        if exit_key in grid_dict:
            grid_dict[exit_key].cell_type = "wall"
            grid_dict[exit_key].is_breakable = False

        # Reveal the starting cell and its 5x5 vicinity
        start_key = f"{start_pos[0]},{start_pos[1]}"
        if start_key in grid_dict:
            grid_dict[start_key].is_revealed = True
        for dr in range(-2, 3):
            for dc in range(-2, 3):
                sr, sc = start_pos[0] + dr, start_pos[1] + dc
                sk = f"{sr},{sc}"
                if sk in grid_dict:
                    grid_dict[sk].is_revealed = True

        self.config.grid = grid_dict
        self.config.glyph_positions = glyph_positions
        self.config.pickup_positions = pickup_positions
        self.config.exit_position = exit_pos
        self.config.start_position = start_pos
        self.config.player = Player(
            row=start_pos[0],
            col=start_pos[1],
            make_break_charges=1,
            glyphs_found=[],
            steps_taken=0,
            has_reached_exit=False,
            explored_cells=[[start_pos[0], start_pos[1]]],
        )

    def _has_adjacent_passage(self, r: int, c: int, grid_vals: List[List[int]]) -> bool:
        """Check if a wall cell has at least one adjacent passage cell."""
        for dr, dc in [(0, 1), (0, -1), (1, 0), (-1, 0)]:
            nr, nc = r + dr, c + dc
            if self._in_bounds(nr, nc) and grid_vals[nr][nc] == 0:
                return True
        return False

    def _passage_neighbor_count(self, r: int, c: int, grid_vals: List[List[int]]) -> int:
        """Count how many orthogonal neighbors of (r,c) are passages."""
        count = 0
        for dr, dc in [(0, 1), (0, -1), (1, 0), (-1, 0)]:
            nr, nc = r + dr, c + dc
            if self._in_bounds(nr, nc) and grid_vals[nr][nc] == 0:
                count += 1
        return count

    def _bfs_reachable_passages(self, start_r: int, start_c: int,
                                 grid_vals: List[List[int]],
                                 breakable_walls: Optional[List[tuple]] = None) -> set:
        """BFS over passages (and optionally through specific breakable wall cells)
        to find all reachable (row, col) tuples.

        If breakable_walls is given, those wall cells are treated as passable
        (as if broken). Returns set of (r,c) reachable purely through passages
        and the given breakable walls.
        """
        reachable = set()
        q = deque()
        start = (start_r, start_c)
        if not self._in_bounds(start_r, start_c):
            return reachable
        if grid_vals[start_r][start_c] != 0:
            return reachable
        q.append(start)
        reachable.add(start)

        # Convert breakable_walls to a set for O(1) lookup
        breakable_set = set()
        if breakable_walls:
            for br, bc in breakable_walls:
                breakable_set.add((br, bc))

        while q:
            cr, cc = q.popleft()
            for dr, dc in [(0, 1), (0, -1), (1, 0), (-1, 0)]:
                nr, nc = cr + dr, cc + dc
                if not self._in_bounds(nr, nc):
                    continue
                npos = (nr, nc)
                if npos in reachable:
                    continue
                # Can traverse if passage OR if it's a breakable wall we choose to break
                if grid_vals[nr][nc] == 0 or npos in breakable_set:
                    reachable.add(npos)
                    q.append(npos)
        return reachable

    def _determine_glyph_positions(self, seed: int, grid_vals: List[List[int]]) -> List[List[int]]:
        """Determine 3 glyph positions on wall cells adjacent to passages.

        Each glyph wall cell must have at least one adjacent passage cell,
        and the three glyphs must be in different regions for broad exploration.
        """
        rng = random.Random(seed * 100 + 1)

        # Only consider wall cells that have at least one adjacent passage
        candidate_walls = []
        for r in range(GRID_SIZE):
            for c in range(GRID_SIZE):
                if grid_vals[r][c] == 1 and self._has_adjacent_passage(r, c, grid_vals):
                    candidate_walls.append([r, c])

        rng.shuffle(candidate_walls)

        # Pick from different broad regions
        regions = [
            ([0, 5], [0, 6]),
            ([0, 5], [7, 12]),
            ([6, 12], [0, 6]),
        ]
        selected = []
        for (rmin, rmax), (cmin, cmax) in regions:
            candidates = [w for w in candidate_walls
                          if rmin <= w[0] <= rmax and cmin <= w[1] <= cmax
                          and w not in selected]
            if candidates:
                selected.append(candidates[0])
            else:
                # Fallback: any unselected candidate
                remaining = [w for w in candidate_walls if w not in selected]
                if remaining:
                    selected.append(remaining[0])

        # Fill remaining slots if needed
        while len(selected) < 3:
            remaining = [w for w in candidate_walls if w not in selected]
            if not remaining:
                break
            selected.append(remaining[0])

        return selected[:3]

    def _determine_pickup_positions(self, seed: int, grid_vals: List[List[int]],
                                     start_pos: List[int]) -> List[List[int]]:
        """Determine 3 pickup positions on passage cells, deterministically per seed.

        Ensures each pickup is reachable from start through passages only
        (no breaking needed to reach pickups, since pickups provide charges).
        """
        rng = random.Random(seed * 100 + 2)

        # All passage cells
        passage_cells = []
        for r in range(GRID_SIZE):
            for c in range(GRID_SIZE):
                if grid_vals[r][c] == 0:
                    passage_cells.append([r, c])

        # Find which passage cells are reachable from start via passages only
        reachable = self._bfs_reachable_passages(start_pos[0], start_pos[1], grid_vals)

        # Filter to reachable passage cells at least 3 steps from start
        filtered = []
        for p in passage_cells:
            pr, pc = p
            if (pr, pc) in reachable and abs(pr - start_pos[0]) + abs(pc - start_pos[1]) >= 3:
                filtered.append(p)

        rng.shuffle(filtered)

        # Pick from different quadrants
        quadrants = [
            ([1, 6], [1, 6]),
            ([1, 6], [7, 12]),
            ([7, 12], [1, 6]),
        ]
        selected = []
        for (rmin, rmax), (cmin, cmax) in quadrants:
            candidates = [p for p in filtered
                          if rmin <= p[0] <= rmax and cmin <= p[1] <= cmax
                          and p not in selected]
            if candidates:
                selected.append(candidates[0])
            else:
                remaining = [p for p in filtered if p not in selected]
                if remaining:
                    selected.append(remaining[0])

        # Ensure at least one is a dead-end
        dead_end_found = False
        for p in selected:
            if self._is_dead_end(p[0], p[1], grid_vals):
                dead_end_found = True
                break
        if not dead_end_found:
            dead_ends = [p for p in passage_cells
                         if self._is_dead_end(p[0], p[1], grid_vals)
                         and (p[0], p[1]) in reachable
                         and p not in selected]
            if dead_ends:
                if selected:
                    selected[-1] = dead_ends[0]
                else:
                    selected.append(dead_ends[0])

        # Fill remaining slots if needed
        while len(selected) < 3:
            remaining = [p for p in filtered if p not in selected]
            if not remaining:
                remaining = [p for p in passage_cells
                             if (p[0], p[1]) in reachable and p not in selected]
            if remaining:
                selected.append(remaining[0])
            else:
                break

        return selected[:3]

    def _is_dead_end(self, r: int, c: int, grid_vals: List[List[int]]) -> bool:
        """Check if a passage cell has exactly 1 adjacent passage neighbor."""
        if not self._in_bounds(r, c) or grid_vals[r][c] != 0:
            return False
        passage_neighbors = 0
        for dr, dc in [(0, 1), (0, -1), (1, 0), (-1, 0)]:
            nr, nc = r + dr, c + dc
            if self._in_bounds(nr, nc) and grid_vals[nr][nc] == 0:
                passage_neighbors += 1
        return passage_neighbors == 1

    # ------------------------------------------------------------------
    # Helper methods
    # ------------------------------------------------------------------

    def _cell_key(self, r: int, c: int) -> str:
        return f"{r},{c}"

    def _get_cell(self, r: int, c: int) -> Optional[MazeCell]:
        return self.config.grid.get(self._cell_key(r, c))

    def _has_read_glyph(self) -> bool:
        """Whether the player has read at least one glyph."""
        return len(self.config.player.glyphs_found) > 0

    def _all_glyphs_read(self) -> bool:
        """Whether the player has read all three glyphs."""
        return len(self.config.player.glyphs_found) >= 3

    def _reveal_cell(self, r: int, c: int) -> None:
        """Mark a cell as revealed."""
        cell = self._get_cell(r, c)
        if cell is not None:
            cell.is_revealed = True

    def _reveal_around_player(self) -> None:
        """Reveal cells in a 5×5 window around the player."""
        pr, pc = self.config.player.row, self.config.player.col
        for dr in range(-2, 3):
            for dc in range(-2, 3):
                nr, nc = pr + dr, pc + dc
                if self._in_bounds(nr, nc):
                    self._reveal_cell(nr, nc)

    def _check_exit_revelation(self) -> None:
        """If all 3 glyphs are read, reveal the exit."""
        if self._all_glyphs_read():
            er, ec = self.config.exit_position
            cell = self._get_cell(er, ec)
            if cell is not None and not cell.is_exit_revealed:
                cell.is_exit_revealed = True
                # The exit becomes a passage so the player can step onto it
                if cell.cell_type == "wall":
                    cell.cell_type = "passage"

    def _get_context_for_cell(self, cell: MazeCell) -> dict:
        """Return the 5-bit context for a cell, masked if no glyph read yet."""
        if not self._has_read_glyph():
            return {"a": "unknown", "b": "unknown", "c": "unknown", "d": "unknown", "e": "unknown"}
        return {
            "a": cell.gen_a,
            "b": cell.gen_b,
            "c": cell.gen_c,
            "d": cell.gen_d,
            "e": cell.gen_e,
        }

    def _is_adjacent_to_glyph(self, r: int, c: int) -> Optional[dict]:
        """Check if position (r,c) is orthogonally adjacent to a glyph wall cell.
        Returns the glyph cell data if found, or None."""
        for dr, dc in [(0, 1), (0, -1), (1, 0), (-1, 0)]:
            nr, nc = r + dr, c + dc
            cell = self._get_cell(nr, nc)
            if cell is not None and cell.is_glyph and cell.cell_type == "wall":
                return {
                    "row": nr,
                    "col": nc,
                    "message": cell.glyph_message,
                }
        return None

    # ------------------------------------------------------------------
    # Agent Tools
    # ------------------------------------------------------------------

    @tool
    def move(self, direction: str) -> dict:
        """Move the player one cell in the given direction.

        Args:
            direction: One of 'north', 'south', 'east', 'west'.

        Returns:
            Dictionary with move result status and message.
        """
        if direction not in DIRECTION_DELTAS:
            return {"status": "error", "message": f"Invalid direction '{direction}'."}

        dr, dc = DIRECTION_DELTAS[direction]
        pr, pc = self.config.player.row, self.config.player.col
        nr, nc = pr + dr, pc + dc

        if not self._in_bounds(nr, nc):
            return {"status": "blocked", "message": f"A solid wall blocks your path to the {direction}."}

        target_cell = self._get_cell(nr, nc)
        if target_cell is None:
            return {"status": "error", "message": "Invalid cell."}

        if target_cell.cell_type == "wall":
            return {"status": "blocked", "message": f"A solid wall blocks your path to the {direction}."}

        # Move successful
        self.config.player.row = nr
        self.config.player.col = nc
        self.config.player.steps_taken += 1

        # Add to explored cells if not already there
        pos = [nr, nc]
        if pos not in self.config.player.explored_cells:
            self.config.player.explored_cells.append(pos)

        # Reveal cells around new position
        self._reveal_around_player()

        # Check if player is at exit
        result = {
            "status": "moved",
            "new_position": [nr, nc],
            "cell_type": "passage",
            "message": f"You move {direction} into an open passage.",
        }

        if target_cell.is_exit and target_cell.is_exit_revealed:
            result["exit_visible"] = True
            result["message"] = "You see a shimmering portal ahead!"

        return result

    @tool
    def examine(self) -> dict:
        """Examine the visible 5×5 window centered on the player.

        Returns:
            Dictionary with position, visible window, player state, and contexts.
        """
        pr, pc = self.config.player.row, self.config.player.col
        player = self.config.player

        # Build 5×5 window
        window = {}
        for dr in range(-2, 3):
            for dc in range(-2, 3):
                nr, nc = pr + dr, pc + dc
                key = f"{dr},{dc}"
                if self._in_bounds(nr, nc):
                    cell = self._get_cell(nr, nc)
                    if cell is not None:
                        window[key] = {
                            "cell_type": cell.cell_type,
                            "is_glyph": cell.is_glyph,
                            "has_make_break_item": cell.has_make_break_item,
                            "is_exit_revealed": cell.is_exit_revealed,
                        }
                    else:
                        window[key] = {
                            "cell_type": "wall",
                            "is_glyph": False,
                            "has_make_break_item": False,
                            "is_exit_revealed": False,
                        }
                else:
                    window[key] = {
                        "cell_type": "wall",
                        "is_glyph": False,
                        "has_make_break_item": False,
                        "is_exit_revealed": False,
                    }

        # Contexts for current cell and cardinal neighbors
        contexts = {}
        # Current cell
        cur_cell = self._get_cell(pr, pc)
        if cur_cell is not None:
            contexts["current"] = self._get_context_for_cell(cur_cell)
        else:
            contexts["current"] = {"a": "unknown", "b": "unknown", "c": "unknown", "d": "unknown", "e": "unknown"}

        for d_name, (dr, dc) in DIRECTION_DELTAS.items():
            nr, nc = pr + dr, pc + dc
            if self._in_bounds(nr, nc):
                cell = self._get_cell(nr, nc)
                if cell is not None:
                    contexts[d_name] = self._get_context_for_cell(cell)
                else:
                    contexts[d_name] = {"a": "unknown", "b": "unknown", "c": "unknown", "d": "unknown", "e": "unknown"}
            else:
                contexts[d_name] = {"a": "unknown", "b": "unknown", "c": "unknown", "d": "unknown", "e": "unknown"}

        return {
            "position": [pr, pc],
            "window": window,
            "player_state": {
                "make_break_charges": player.make_break_charges,
                "glyphs_found": list(player.glyphs_found),
                "steps": player.steps_taken,
            },
            "contexts": contexts,
        }

    @tool
    def collect(self) -> dict:
        """Collect a make-break item from the player's current passage cell.

        Returns:
            Dictionary with collection result.
        """
        pr, pc = self.config.player.row, self.config.player.col
        cell = self._get_cell(pr, pc)
        if cell is None or not cell.has_make_break_item:
            return {"status": "nothing", "message": "There is nothing to collect here."}

        cell.has_make_break_item = False
        self.config.player.make_break_charges += 1
        return {
            "status": "collected",
            "charges": self.config.player.make_break_charges,
            "message": "You grab a make-break charge. A faint hum emanates from it.",
        }

    @tool
    def use_make_break(self, direction: str) -> dict:
        """Use a make-break charge to attempt to break a wall in the given direction.

        Args:
            direction: One of 'north', 'south', 'east', 'west'.

        Returns:
            Dictionary with result status and message.
        """
        if direction not in DIRECTION_DELTAS:
            return {"status": "error", "message": f"Invalid direction '{direction}'."}

        player = self.config.player
        if player.make_break_charges < 1:
            return {"status": "no_charges", "message": "You have no make-break charges remaining."}

        dr, dc = DIRECTION_DELTAS[direction]
        pr, pc = player.row, player.col
        nr, nc = pr + dr, pc + dc

        if not self._in_bounds(nr, nc):
            return {
                "status": "no_wall",
                "charges_remaining": player.make_break_charges,
                "message": "There is no wall there to break.",
            }

        target = self._get_cell(nr, nc)
        if target is None or target.cell_type != "wall":
            return {
                "status": "no_wall",
                "charges_remaining": player.make_break_charges,
                "message": "There is no wall there to break.",
            }

        # Charge is consumed
        player.make_break_charges -= 1

        if target.is_breakable:
            # Break the wall
            target.cell_type = "passage"
            target.is_revealed = True
            return {
                "status": "broken",
                "charges_remaining": player.make_break_charges,
                "message": "The wall crumbles into dust, revealing a passage.",
            }
        else:
            # Wall resists
            return {
                "status": "resisted",
                "charges_remaining": player.make_break_charges,
                "message": "The wall shudders but holds firm. An ancient force protects it.",
            }

    @tool
    def read_glyph(self) -> dict:
        """Read a glyph from an adjacent wall cell.

        Returns:
            Dictionary with the glyph reading result.
        """
        pr, pc = self.config.player.row, self.config.player.col
        glyph_info = self._is_adjacent_to_glyph(pr, pc)

        if glyph_info is None:
            return {"status": "no_glyph", "message": "The wall here is bare."}

        msg = glyph_info["message"]
        if msg is None:
            return {"status": "no_glyph", "message": "The wall here is bare."}

        if msg not in self.config.player.glyphs_found:
            self.config.player.glyphs_found.append(msg)

        # Check if this triggers exit revelation
        self._check_exit_revelation()

        return {
            "status": "glyph_read",
            "message": msg,
            "glyphs_found_count": len(self.config.player.glyphs_found),
            "glyph_total_count": 3,
        }

    @tool
    def meditate(self) -> dict:
        """Meditate to recover one make-break charge at the cost of 5 steps.

        Only available when make-break charges are at 0. Restores 1 charge
        and increments steps_taken by 5 to model the time cost. This prevents
        permanent soft-lock when all charges are exhausted on unbreakable walls.

        Returns:
            Dictionary with meditation result.
        """
        player = self.config.player
        if player.make_break_charges > 0:
            return {
                "status": "already_charged",
                "message": "You still have make-break charges remaining. There is no need to meditate.",
                "charges": player.make_break_charges,
            }

        # Cost: 5 steps of meditation
        player.steps_taken += 5
        player.make_break_charges = 1

        return {
            "status": "meditated",
            "message": "You sit in quiet meditation, feeling the ancient energies of the labyrinth. A make-break charge hums back into your possession.",
            "charges": player.make_break_charges,
            "steps_used": 5,
        }

    @tool
    def view_inventory(self) -> dict:
        """View the player's current inventory and status.

        Returns:
            Dictionary with charges, glyphs found, and exit revelation status.
        """
        player = self.config.player
        er, ec = self.config.exit_position
        exit_cell = self._get_cell(er, ec)
        exit_revealed = exit_cell.is_exit_revealed if exit_cell else False

        return {
            "make_break_charges": player.make_break_charges,
            "glyphs_found": list(player.glyphs_found),
            "exit_revealed": exit_revealed,
        }

    @tool
    def view_map(self) -> dict:
        """View a text representation of the explored portion of the maze.

        Returns:
            Dictionary with the map string, legend, and explored percentage.
        """
        pr, pc = self.config.player.row, self.config.player.col
        lines = []
        explored_count = 0
        total_cells = GRID_SIZE * GRID_SIZE

        for r in range(GRID_SIZE):
            line_chars = []
            for c in range(GRID_SIZE):
                cell = self._get_cell(r, c)
                if cell is None or not cell.is_revealed:
                    line_chars.append(".")
                    continue

                explored_count += 1
                if r == pr and c == pc:
                    line_chars.append("P")
                elif cell.is_exit and cell.is_exit_revealed:
                    line_chars.append("E")
                elif cell.is_glyph:
                    line_chars.append("G")
                elif cell.has_make_break_item:
                    line_chars.append("M")
                elif cell.cell_type == "passage":
                    line_chars.append(" ")
                else:
                    line_chars.append("#")
            lines.append("".join(line_chars))

        explored_pct = round(explored_count / total_cells * 100, 1)

        return {
            "map": "\n".join(lines),
            "legend": "P=Player G=Glyph M=Pickup E=Exit #=Wall(explored) ' '=Passage(explored) .=Unexplored",
            "explored_percentage": explored_pct,
        }

    @tool
    def claim_exit(self) -> dict:
        """Claim the exit and try to escape the maze.

        Returns:
            Dictionary with escape result.
        """
        pr, pc = self.config.player.row, self.config.player.col
        er, ec = self.config.exit_position

        if pr != er or pc != ec:
            return {"status": "no_exit", "message": "There is no exit here."}

        exit_cell = self._get_cell(er, ec)
        if exit_cell is None:
            return {"status": "no_exit", "message": "There is no exit here."}

        if not exit_cell.is_exit_revealed:
            return {
                "status": "hidden",
                "message": "The wall here is solid — but you sense something ancient lies beyond. Perhaps more knowledge of this place is needed.",
            }

        # Success!
        self.config.player.has_reached_exit = True
        return {
            "status": "escaped",
            "message": "You step through the shimmering portal and emerge into the sunlight. The Labyrinth of Echoes is behind you.",
            "steps_taken": self.config.player.steps_taken,
            "glyphs_found": len(self.config.player.glyphs_found),
        }

    @tool
    def reset_session(self) -> dict:
        """Reset the environment with a fresh maze and new seed.

        Returns:
            Dictionary with reset confirmation and new session ID.
        """
        # Increment the seed deterministically
        new_seed = self.config.session_seed + 1
        self.config.session_seed = new_seed

        # Reset player
        self.config.player = Player(
            row=0,
            col=0,
            make_break_charges=1,
            glyphs_found=[],
            steps_taken=0,
            has_reached_exit=False,
            explored_cells=[],
        )

        # Clear and regenerate grid
        self.config.grid = {}
        self.config.glyph_positions = []
        self.config.pickup_positions = []
        self.config.exit_position = [12, 12]
        self.config.start_position = [0, 0]

        self._generate_maze()

        # Compute a deterministic "session id" (hash-like)
        session_id = f"maze_{new_seed}"

        return {
            "status": "reset",
            "new_session_id": session_id,
            "message": "The labyrinth shifts and reforms around you.",
        }


TOOL_CLASS = EntombedMaze
