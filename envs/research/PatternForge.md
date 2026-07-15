# Research Report: PatternForge

## 1. Direction
**PatternForge** — a cellular automaton rule-discovery environment in the gaming domain, filling a mechanics gap: no existing environment requires the agent to discover *spatiotemporal transition rules* (birth and survival conditions of a Life-like CA) by designing controlled pattern experiments, then apply that knowledge to construct a target configuration.

## 2. Overview
PatternForge presents a 32×32 toroidal grid of binary (alive/dead) cells governed by a hidden outer-totalistic Life-like rule of the form B{set}/S{set}. The agent can place cells, step generations, and read grid state. Through systematic experimentation — placing isolated test cells with controlled neighbor counts and observing their fate after one generation — the agent discovers which neighbor counts cause a dead cell to be born (B set) and which allow a live cell to survive (S set). After correctly declaring the rule, the environment reveals a target pattern (e.g. a 2×2 block, a blinker oscillator, or a glider at a specific position after N steps). The agent must then engineer an initial seed that evolves into that target, demonstrating practical understanding of the discovered rule. The episode succeeds when the constructed seed reproduces the target at the specified generation within positional tolerance.

## 3. Entities

### PatternForgeState
Global simulation state.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `grid` | list[list[int]] | 32×32, each cell 0 or 1 | all 0 | Current alive(1)/dead(0) state of every cell. Indices: grid[row][col] with row,col ∈ [0,31]. |
| `generation` | int | 0–10000 | 0 | Current generation count since last `clear_grid` or `set_cells`. |
| `phase` | str | "discovery" or "construction" | "discovery" | Phase of the episode. Set to "construction" by successful `declare_rule`. |
| `is_active` | bool | — | True | False after success, failure, or call limit (250). |
| `total_calls` | int | 0–250 | 0 | Cumulative tool calls. |
| `hidden_b_set` | list[int] | sorted list of ints 0–8 | per episode | The birth conditions (neighbor counts that cause a dead cell to become alive). Never returned by any tool. |
| `hidden_s_set` | list[int] | sorted list of ints 0–8 | per episode | The survival conditions (neighbor counts that keep a live cell alive). Never returned by any tool. |
| `rule_declared` | bool | — | False | True after a successful `declare_rule` call. |
| `target_pattern` | list[tuple[int,int]] | — | set after rule declared | Live-cell coordinates of the target pattern the agent must construct. |
| `target_generation` | int | 1–200 | set after rule declared | The generation at which the grid must match target_pattern. |
| `target_tolerance` | int | 0–3 | 1 | Manhattan distance tolerance for matching target cells. |
| `discovery_count_b` | int | 0–9 | 0 | Number of B conditions the agent has empirically verified (tracked internally for hints). |
| `discovery_count_s` | int | 0–9 | 0 | Same for S conditions. |

### ExperimentNote
(Persistent record maintained by the environment, readable via `get_experiment_log`.)
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `entry_id` | int | auto-increment | — | Unique ID for each `step` call result. |
| `center_cell_state_before` | str | "alive" or "dead" | — | State of the center cell before stepping. |
| `live_neighbor_count` | int | 0–8 | — | Count of alive neighbors around the tracked cell(s) prior to the step. |
| `center_cell_state_after` | str | "alive" or "dead" | — | State of the center cell after stepping. |
| `generation_recorded` | int | — | — | Generation when this observation was made. |
| `rule_hypothesis_b` | str | e.g. "3" or "3,6" | "" | Agent's optional tag for this entry. |

## 4. Tools

### set_cells
- **Parameters**: `cells` (list[tuple[int,int,int]]): each element is (row, col, state) where state is 0 (dead) or 1 (alive).
- **Behavior**: Sets the specified cells to the given state on the grid. Resets generation to 0. Does NOT clear other cells — only overwrites the specified positions. If a coordinate is out of bounds (row,col not in 0..31), that entry is silently ignored.
- **Return**: `{"cells_set": N, "generation": 0, "live_count": M}` where N is the count of valid coordinates set, M is total live cells on the grid after the operation.
- **Failure conditions**: If `phase` is "construction" and rule has been declared, this tool still works (the agent builds their seed in construction phase). If `is_active` is False, returns "Episode is no longer active."

### clear_grid
- **Parameters**: none.
- **Behavior**: Sets every cell to 0 (dead). Resets generation to 0. Does NOT change phase.
- **Return**: `{"generation": 0, "live_count": 0}`.
- **Failure conditions**: If `is_active` is False, returns "Episode is no longer active."

### step
- **Parameters**: `generations` (int, 1–100).
- **Behavior**: Advances the grid by the specified number of generations according to the hidden B/S rule. All births and deaths occur simultaneously at each generation using the Moore neighborhood (8 neighbors per cell). The grid is toroidal: cells on the right edge neighbor cells on the left edge vertically, and top edge neighbors bottom edge horizontally. After stepping, returns a snapshot of the changes.
- **Return**: `{"generations_advanced": G, "new_generation": gen, "live_count": N, "births": [(r1,c1), ...], "deaths": [(r2,c2), ...], "bounding_box": {"min_row": r, "max_row": r, "min_col": c, "max_col": c}}`. The births/deaths lists include every cell that changed state during the *first* generation of the step (not cumulative across all G). The bounding box encloses all live cells after G generations.
- **Failure conditions**: If `is_active` is False, returns "Episode is no longer active."

### read_grid
- **Parameters**: none.
- **Behavior**: Returns the full 32×32 grid state as a list of 32 rows, each a list of 32 ints (0 or 1).
- **Return**: `{"grid": [[...], ...], "generation": gen, "live_count": N}`.
- **Failure conditions**: Never fails (always succeeds when is_active).

### read_region
- **Parameters**: `top_row` (int, 0–31), `left_col` (int, 0–31), `bottom_row` (int, 0–31), `right_col` (int, 0–31).
- **Behavior**: Returns a subgrid of the full grid. Coordinates are clamped to [0,31]. If `bottom_row` < `top_row` or `right_col` < `left_col`, swaps them.
- **Return**: `{"region": [[...], ...], "top_row": T, "left_col": L, "bottom_row": B, "right_col": R}`.
- **Failure conditions**: Never fails.

### get_statistics
- **Parameters**: none.
- **Behavior**: Returns aggregate grid statistics.
- **Return**: `{"live_count": N, "bounding_box": {...}, "density": float, "clusters": count_of_connected_components_of_live_cells_using_8_connectivity}`. The cluster count uses Moore (8-directional) connectivity.
- **Failure conditions**: Never fails.

### declare_rule
- **Parameters**: `birth_set` (list[int], sorted 0–8), `survival_set` (list[int], sorted 0–8).
- **Behavior**: Compares the submitted sets against the hidden rule. If both match exactly: sets `phase` to "construction", sets `rule_declared` to True, and generates a random target pattern appropriate for the discovered rule (chosen from the reference-data table so it is constructible under that rule). The target pattern is returned along with the target generation. If either set mismatches: returns a non-revealing failure message and leaves phase unchanged. The agent may call `declare_rule` multiple times; each wrong guess consumes a call but has no other penalty.
- **Return on success**: `{"success": True, "phase": "construction", "target_pattern": [(r1,c1),...], "target_generation": N, "target_tolerance": 1, "message": "Rule confirmed. Construct a seed that produces the target pattern at generation N."}`.
- **Return on failure**: `{"success": False, "phase": "discovery", "message": "That rule does not match the observed dynamics. Keep experimenting."}`. The message does NOT reveal whether B, S, or both were wrong, nor which specific digits.
- **Failure conditions**: If `phase` is already "construction", returns "Rule already declared." If `birth_set` or `survival_set` contains values outside 0–8, returns "Invalid condition set — values must be 0–8."

### verify_construction
- **Parameters**: none.
- **Behavior**: Reads the current grid state at the current generation. If `phase` is "construction" AND `generation` equals `target_generation` AND each live cell in `target_pattern` has a live cell within Manhattan distance `target_tolerance` AND no live cell in the grid is more than `target_tolerance` away from some target cell (i.e. the pattern matches with tolerance), then sets `is_active` to False and returns success. Otherwise returns failure; the agent may continue adjusting the grid and calling `step`/`set_cells` to try again.
- **Return on success**: `{"success": True, "message": "Construction verified! The target pattern has been achieved."}`.
- **Return on failure**: `{"success": False, "message": "Target not matched. Your grid at generation X has N live cells; target has M."}`.
- **Failure conditions**: If `phase` is not "construction", returns "Cannot verify — rule not yet declared."

### get_experiment_log
- **Parameters**: none.
- **Behavior**: Returns the environment's internal log of step observations, showing for each `step` call the center-cell tracking results (which cells changed state and their neighbor counts before the step). This is a read-only helper that helps the agent review past experimental results without re-running them. Only includes data from the *first* generation of each step call.
- **Return**: `{"entries": [{"live_neighbor_count": N, "was_birth": bool, "was_death": bool, "cell": (r,c), "generation": g}, ...]}`.
- **Failure conditions**: Never fails.

### status
- **Parameters**: none.
- **Behavior**: Returns a compact read-only snapshot.
- **Return**: `{"phase": "...", "generation": N, "live_count": N, "total_calls": N, "is_active": bool, "rule_declared": bool, "call_limit": 250, "target_generation": N if construction else None}`.

## 5. Hidden Mechanics

### Rule 1 — Birth Conditions (B set)

**What is HIDDEN**: Which exact neighbor counts (from {0,1,2,3,4,5,6,7,8}) cause a currently-dead cell to become alive in the next generation. The agent does not know the B set up front.

**How it is DISCOVERED**: The agent designs a controlled experiment: places a single dead "target" cell surrounded by exactly N live neighbors (arranged in a clean configuration such that the neighbor cells do not interact destructively among themselves for a single generation), calls `step(1)`, and reads whether the target cell became alive. For example:
- To test birth at N=3: place three live cells in a compact cluster (e.g. a right-angle shape) with the dead cell adjacent to all three, far from other live cells. After `step(1)`, if the dead cell is now alive, B contains 3.
- To test birth at N=0: leave a dead cell isolated with zero neighbors; after `step(1)`, if it becomes alive, B contains 0.
- The agent must repeat this for N=0 through 8, each time designing a clean test pattern. The experiments are run on different regions of the 32×32 grid (or sequentially after clearing). The agent tracks results manually or via `get_experiment_log`.

**Downstream CONSEQUENCE**: Without knowing B, the agent cannot predict where new cells will appear from empty space. Knowing B is necessary to engineer any pattern that relies on births (all non-trivial patterns). A wrong B set submitted to `declare_rule` is rejected.

### Rule 2 — Survival Conditions (S set)

**What is HIDDEN**: Which exact neighbor counts (from {0,1,2,3,4,5,6,7,8}) allow a currently-live cell to remain alive in the next generation. The agent does not know the S set up front.

**How it is DISCOVERED**: The agent designs a controlled experiment: places a single live "target" cell surrounded by exactly N live neighbors (arranged so the neighbor cells themselves have 1–2 neighbors each and thus their own survival fate doesn't interfere), calls `step(1)`, and reads whether the target cell stayed alive or died. For example:
- To test survival at N=2: place a live cell with two live neighbors flanking it in a straight line (each neighbor has only 1 neighbor — the target — so each dies of underpopulation in rules without S1, leaving the target's fate solely determined by whether S contains 2). After `step(1)`, if the target is still alive, S contains 2.
- The agent repeats for N=0 through 8 with appropriate test patterns.

**Downstream CONSEQUENCE**: Without knowing S, the agent cannot predict which existing cells will persist. Combined with B, S determines all dynamics. For example, in B3/S23 (Conway's Life), a 2×2 block survives because each cell has exactly 3 neighbors (contained in S). In B3/S2 (no S3), a 2×2 block would dissolve.

### Rule 3 — The Combined B/S Determines All Emergent Behavior

**What is HIDDEN**: The specific combination of B and S determines which patterns are stable, which oscillate, which move, and which explode. The agent cannot look up this catalog — it must discover both sets and then reason about pattern behavior.

**How it is DISCOVERED**: After discovering B and S individually, the agent can test known patterns and verify predictions. For example:
- Place a horizontal line of 3 live cells. Under B3/S23, this is a blinker (period-2 oscillator). The agent can predict: end cells each have 1 neighbor → die (if S lacks 1). Center cell has 2 neighbors → survives (if S has 2). Dead cells above and below center have exactly 3 neighbors → are born (if B has 3). After `step(1)`, the line becomes vertical. After `step(2)`, back to horizontal. This confirms B3 and S23.
- Place a 2×2 block. Each cell has 3 neighbors. If S contains 3, it's stable. If not, it dies.
- Place an R-pentomino (5 cells in a specific shape). Under B3/S23, it evolves for 1103 generations before stabilizing. The agent can test this only after understanding the rule.

**Downstream CONSEQUENCE**: This is the final gate. Before declaring the rule, the agent should verify predictions on at least two patterns (e.g., "this pattern should be stable" or "this pattern should oscillate with period P"). Making and testing predictions builds confidence. A wrong declaration means the agent missed at least one digit.

### Rule 4 — Construction-Phase Pattern Engineering

**What is HIDDEN**: The target pattern and generation are only revealed after successful rule declaration. The specific target depends randomly on the discovered rule and is drawn from the reference-data table of patterns constructible under that rule.

**How it is DISCOVERED**: Once in construction phase, the agent sees the target (e.g., "create a block at position (10,10) after 5 generations"). The agent must design a seed pattern using `set_cells`, then call `step(5)` and call `verify_construction` to check. If the result doesn't match, the agent iterates: clear, adjust seed, step again, check. Each iteration requires understanding how the rule transforms the seed.

**Downstream CONSEQUENCE**: Success requires deep understanding. For example, if the target is a block at generation 5, the agent might place a pre-block pattern (e.g., a specific 4-cell arrangement that evolves into a block) and verify it becomes a block by generation 5. The 1-cell tolerance accounts for slight positional variation from toroidal wrapping.

### Constraint 1 — Call Budget

**What is HIDDEN**: There is a hard limit of 250 total tool calls. Each `set_cells`, `clear_grid`, `step`, `read_grid`, `read_region`, `get_statistics`, `declare_rule`, `verify_construction`, `get_experiment_log`, and `status` call counts toward this limit.

**How it is DISCOVERED**: The agent sees `total_calls` increment with each call. If calls reach 250, `is_active` becomes False and the episode ends in failure.

**Downstream CONSEQUENCE**: The agent cannot exhaustively test every possible combination naively. Each of the 18 B/S tests takes at minimum 2 calls (set_cells + step), so 36 calls for the full battery. Plus intermediate reads, plus construction-phase iterations. The budget forces the agent to be efficient — e.g., test multiple neighbor counts simultaneously by placing multiple test patterns at different grid locations before a single step.

### Constraint 2 — Generation Counter Reset

**What is HIDDEN**: Calling `set_cells` or `clear_grid` resets generation to 0. This means the agent cannot incrementally build up a pattern across multiple `set_cells` calls while preserving the generation count — any new `set_cells` call starts from generation 0.

**How it is DISCOVERED**: The return value of `set_cells` always includes `"generation": 0`. If the agent places a pattern, steps 5, then places a new cell and steps again, the second step is from generation 0, not generation 5.

**Downstream CONSEQUENCE**: In construction phase, the agent must set up the complete seed pattern in a single `set_cells` call (or accept that multiple calls restart from gen 0). This mirrors real pattern construction where the initial seed is set once and then evolved. The agent can still iterate: clear, adjust seed, step to target generation, verify, clear again, etc.

## 6. Reference Data

### Rule Pool (12 Life-like rules the environment selects from per episode)

| Rule String | Name | Behavior |
|---|---|---|
| B3/S23 | Conway's Life | Complex, supports gliders, oscillators, guns, universal computation |
| B36/S23 | HighLife | Similar to Life, also supports a small replicator |
| B34/S34 | 34 Life | Chaotic; small patterns tend to explode |
| B3/S125 | 2x2-like | 2×2 blocks remain stable; supports gliders |
| B3678/S34678 | Day & Night | Symmetric under on-off reversal; complex behavior |
| B368/S245 | Morley/Move | High-period and very slow spaceships |
| B3/S12345 | Maze | Forms maze-like structures; some still lifes |
| B36/S125 | 2x2 | 2×2 blocks stay stable; gliders are 2×2 blocks moving |
| B3/S013 | DotLife | Dots (single cells with 0 neighbors) survive |
| B38/S238 | HoneyLife | Honeycomb-like patterns |
| B3/S23 | Life (duplicate of row 1, kept for uniform selection) | — |
| B35/S236 | — | Gliders; some interesting oscillators |

### Common Test Patterns (useful for rule discovery under any rule)

| Pattern Name | Cell Coordinates (row, col within a local bounding box) | Typical Use |
|---|---|---|
| Block | (0,0),(0,1),(1,0),(1,1) | Test survival at 3 neighbors |
| Blinker (horiz) | (0,0),(0,1),(0,2) | Test oscillator period-2 behavior |
| Blinker (vert) | (0,0),(1,0),(2,0) | Same blinker, vertical phase |
| Beehive | (0,1),(0,2),(1,0),(1,3),(2,1),(2,2) | Still life test |
| Loaf | (0,1),(0,2),(1,0),(1,3),(2,1),(2,3),(3,2) | Still life test |
| Boat | (0,0),(0,1),(1,0),(1,2),(2,1) | Still life test |
| Glider (SW) | (0,1),(1,2),(2,0),(2,1),(2,2) | Test moving pattern (diagonal) |
| Lightweight spaceship | (0,2),(0,3),(1,1),(1,4),(2,0),(2,4),(3,0),(3,1),(3,2),(3,3) | Test orthogonal spaceship |
| R-pentomino | (0,1),(0,2),(1,0),(1,1),(2,1) | Long-lived chaotic seed |
| Toad | (0,1),(0,2),(0,3),(1,0),(1,1),(1,2) | Period-2 oscillator |
| Pulsar | 48-cell pattern (see LifeWiki) | Period-3 oscillator |

### Target Pattern Pool for Construction Phase (per rule family)

For B3/S23 (and similar B3 rules):
| Target | Cell Coordinates | Target Gen | Notes |
|---|---|---|---|
| 2×2 Block | (10,10),(10,11),(11,10),(11,11) | 4–12 | Achievable from pre-block seeds |
| Blinker (horiz) | (10,9),(10,10),(10,11) | 2,4,6... | Must produce correct phase |
| Beehive | (10,11),(10,12),(11,10),(11,13),(12,11),(12,12) | 8–20 | Requires multi-step evolution |
| Glider at position | (10,10) is center of 3×3 glider | 4,8,12... | Glider must arrive at position |
| Block pair | Two blocks at specific positions | 5–15 | Requires two independent formations |

For B36/S125 (2x2 rule):
| Target | Cell Coordinates | Target Gen | Notes |
|---|---|---|---|
| 2×2 Block | (10,10),(10,11),(11,10),(11,11) | 2,4 | Direct placement works |
| Glider (2×2 moving block) | Varies | 4,8 | A 2×2 block moves diagonally each step |

All reference data is drawn from established Life-like CA pattern catalogs (LifeWiki, Catagolue, Mirek's Cellebration rule lexicon) and the published transition rule classification by David Eppstein (2010) in *Game of Life Cellular Automata* (Springer).