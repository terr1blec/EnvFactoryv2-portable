# TheEmergentGarden — Cellular Automaton Rule Discovery Laboratory

## 1. Direction

A 2D cellular automaton environment that fills a **mechanics gap** — no existing environment requires the assistant to discover emergent-system rules by placing cell patterns, running generations, observing outcomes, and iteratively inferring the hidden birth/survival/neighborhood logic. It complements GateKeeper (discover a hidden *circuit*) with discovering a hidden *rule* from which all behavior emerges.

## 2. Overview

The assistant enters a cellular automaton laboratory called TheEmergentGarden — a 20×20 toroidal (wrap-around) grid where each cell is alive (1) or dead (0). The rules governing state transitions are entirely hidden. The assistant places initial configurations of alive cells, runs simulations for N generations at a time, reads grid snapshots, and observes emergent patterns (still lifes, oscillators, spaceships). Through systematic experimentation — isolating neighbor counts, testing diagonal vs. orthogonal neighborhoods, probing boundary behavior — the assistant must discover the hidden **birth count(s)**, **survival count(s)**, **neighborhood type** (Moore or von Neumann), and a subtle **Echo** mechanic where dying cells leave a one-generation "ghost" that still counts toward neighbor calculations. The assistant wins by submitting the correctly deduced rule specification. A limited **observation budget** of 20 simulation runs forces strategic experimentation.

## 3. Entities

### 3.1 Garden
The top-level simulation state.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `grid` | 2D list (20×20 of int) | 0-2 per cell | All 0 | Cell states: 0=dead, 1=alive, 2=echo (hidden; lasts 1 generation). Never returned raw — read via tools. |
| `generation` | int | 0-5000 | 0 | Current generation counter. Incremented by simulate(). |
| `total_runs` | int | 0-20 | 0 | Number of simulate() calls performed this episode. Hard cap. |
| `max_runs` | int | Fixed 20 | 20 | Cannot exceed. |
| `alive_count` | int | 0-400 | 0 | Current number of alive (state 1) cells. Updated after each simulate(). |
| `echo_count` | int | 0-400 | 0 | Current number of echo (state 2) cells. Updated after each simulate(). |
| `neighborhood_type` | string | `"moore"` or `"von_neumann"` | `"moore"` | **HIDDEN**. Never returned by any tool. |
| `birth_counts` | list of int | 0-8, sorted ascending | `[3]` | **HIDDEN**. Neighbor counts that cause dead cell → alive. |
| `survival_counts` | list of int | 0-8, sorted ascending | `[2,3]` | **HIDDEN**. Neighbor counts that allow alive cell → survive. |
| `has_echo` | bool | Always true | True | **HIDDEN**. When an alive cell dies (state 1→0), it leaves state 2 for exactly 1 generation. During that generation, state 2 cells count as 1 toward neighbor calculations for adjacent cells. After 1 generation, state 2→0 always. |
| `boundary_type` | string | `"periodic"` | `"periodic"` | **HIDDEN**. Grid wraps: cell (0, y) neighbors (19, y) on the left, etc. |
| `patterns_placed` | int | 0-50 | 0 | Count of place_cell / place_pattern calls. |
| `observations` | list of dict | — | [] | Auto-logged records: { run_number, generations_run, initial_alive, final_alive, detected_patterns, notable_events }. |

### 3.2 PatternDetector
Auto-detects emergent configurations in the grid.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `known_patterns` | dict | — | {} | Maps pattern_name → { population, bounding_box, period, type }. Grows as patterns are detected across runs. |
| `detected_this_run` | list of str | — | [] | Pattern names detected in the most recent simulate() call. |
| `period_detection_active` | bool | — | False | Set true when simulate() detects a repeating pattern. |

### 3.3 ExperimentLog
Records what the assistant has tried.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `run_records` | list of dict | Max 20 | [] | Each: { run_number, generations, initial_alive_cells, final_alive_cells, patterns_found, echo_events_detected, notes }. |
| `submissions` | list of dict | Max 3 | [] | Rule submissions: { attempt_number, birth, survival, neighborhood, boundary, is_correct, score }. |
| `notes` | list of str | — | [] | Free-text notes recorded by record_note(). |

### 3.4 RuleSpec
The target the assistant must discover.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `birth` | list of int | 0-8, sorted | `[3]` | The correct birth neighbor counts. |
| `survival` | list of int | 0-8, sorted | `[2,3]` | The correct survival neighbor counts. |
| `neighborhood` | string | `"moore"` or `"von_neumann"` | `"moore"` | The correct neighborhood type. |
| `boundary` | string | `"periodic"` or `"fixed"` | `"periodic"` | The correct boundary type. |
| `has_echo` | bool | True | True | Whether the echo mechanic exists. Always true. |
| `discovered` | bool | — | False | Set to True when submit_rule receives all correct parameters. |

## 4. Tools

### 4.1 place_cell
**Parameters**: `x` (int, 0-19), `y` (int, 0-19), `state` (int, 0 or 1, default=1)

**Behavior**: Sets the cell at (x,y) to the given state (0=dead, 1=alive). Overwrites any existing state. Increments patterns_placed. Cannot set a cell to state 2 (echo) — echo is only generated by the simulation engine.

**Failures**:
- Coordinates out of bounds: `"Coordinates must be between 0 and 19."`
- State not 0 or 1: `"State must be 0 (dead) or 1 (alive)."`

**Returns**: Confirmation string showing the cell's new state.

### 4.2 clear_cell
**Parameters**: `x` (int, 0-19), `y` (int, 0-19)

**Behavior**: Sets the cell at (x,y) to 0 (dead). Equivalent to place_cell(x,y,0).

**Failures**:
- Coordinates out of bounds: `"Coordinates must be between 0 and 19."`

**Returns**: Confirmation string.

### 4.3 clear_grid
**Parameters**: None

**Behavior**: Resets every cell in the grid to 0 (dead). Sets generation to 0. Does NOT reset observation budget or run count.

**Returns**: `"Grid cleared. All cells reset to dead. Generation reset to 0."`

### 4.4 place_pattern
**Parameters**: `pattern_name` (string), `top_left_x` (int, 0-19), `top_left_y` (int, 0-19)

**Behavior**: Places a predefined pattern at the given coordinates. Overwrites any existing cells in the pattern's bounding box. Available patterns:
- `"block"`: 2×2 square (4 alive cells)
- `"blinker"`: 3 cells in a horizontal line
- `"glider"`: Classic 5-cell glider (top-left corner is the leading edge)
- `"beehive"`: 6-cell still life
- `"loaf"`: 7-cell still life
- `"tub"`: 4-cell still life (diamond shape)
- `"r_pentomino"`: 5-cell methuselah (R-pentomino shape)
- `"random_dense"`: Random fill with ~37% density (adjustable)
- `"random_sparse"`: Random fill with ~12% density
- `"line_h":` Horizontal line of 5 alive cells
- `"line_v"`: Vertical line of 5 alive cells
- `"cross"`: Plus sign pattern (center + 4 orthogonals)
- `"diag_block"`: 2×2 block placed diagonally relative to coordinate system

Coordinates are modulo 20 (wraps if pattern extends beyond grid edge, consistent with toroidal boundary). Increments patterns_placed.

**Failures**:
- Unknown pattern_name: `"Unknown pattern: [name]. Available patterns: block, blinker, glider, beehive, loaf, tub, r_pentomino, random_dense, random_sparse, line_h, line_v, cross, diag_block."`

**Returns**: Confirmation with the pattern name, placement coordinates, number of alive cells placed, and a text representation of the placed region.

### 4.5 read_cell
**Parameters**: `x` (int, 0-19), `y` (int, 0-19)

**Behavior**: Returns the state of the cell at (x,y). Possible return values: `0` (dead), `1` (alive), `2` (echo — visible only for 1 generation after a cell dies).

**Failures**:
- Coordinates out of bounds: `"Coordinates must be between 0 and 19."`

**Returns**: Integer 0, 1, or 2.

### 4.6 read_region
**Parameters**: `x1` (int, 0-19), `y1` (int, 0-19), `x2` (int, 0-19), `y2` (int, 0-19)

**Behavior**: Returns a text representation of the rectangular region from (x1,y1) to (x2,y2) inclusive. States are shown as: `.` (dead), `O` (alive), `*` (echo). Each row on a separate line. If x1>x2 or y1>y2, swaps coordinates.

**Failures**:
- Coordinates out of bounds: `"Coordinates must be between 0 and 19."`

**Returns**: A multi-line string showing the grid region as characters.

### 4.7 read_grid
**Parameters**: None

**Behavior**: Returns the entire 20×20 grid as a text string with 20 rows of 20 characters each. `.` = dead, `O` = alive, `*` = echo. Also returns current generation, alive_count, echo_count.

**Returns**: Dict with keys: `generation` (int), `alive_count` (int), `echo_count` (int), `grid` (multi-line string), `total_runs` (int), `runs_remaining` (int).

### 4.8 simulate
**Parameters**: `generations` (int, 1-200, default=1)

**Behavior**: Advances the simulation by the given number of generations. Each generation:
1. Counts alive neighbors (state 1) + echoes (state 2) for every cell using the hidden neighborhood type (Moore: all 8 surrounding cells; von Neumann: 4 orthogonal cells only).
2. For each cell:
   - **If alive (state 1)**: Checks neighbor count against hidden `survival_counts`. If match → stays alive. If no match → becomes echo (state 2).
   - **If echo (state 2)**: Always becomes dead (state 0). Echo only lasts 1 generation.
   - **If dead (state 0)**: Checks neighbor count against hidden `birth_counts`. If match → becomes alive (state 1). If no match → stays dead (state 0).
3. After all state changes: echoes from the previous generation that became dead are fully cleared. New echoes (from cells that just died) are set.
4. Increments `generation` counter.
5. After all generations complete: runs pattern detection on final grid.
6. Increments `total_runs`. If total_runs would exceed max_runs (20), the call is refused.

**Failures**:
- generations < 1 or > 200: `"Generations must be between 1 and 200."`
- total_runs already at max_runs: `"You have exhausted your observation budget (20 runs). Use submit_rule() to submit your findings."`

**Returns**: A dict with:
- `generations_run` (int)
- `initial_alive_count` (int)
- `final_alive_count` (int)
- `echo_events` (int) — number of cells that passed through echo state
- `patterns_detected` (list of str) — names of patterns found in final grid, e.g., `["block", "blinker"]`
- `total_runs_used` (int)
- `runs_remaining` (int)
- `grid_snapshot` (multi-line str) — the final grid as text
- `observations` (str) — qualitative narrative of notable events, e.g., "A pattern appears to be oscillating with period 2 near (5,12)."

### 4.9 get_statistics
**Parameters**: None

**Behavior**: Returns summary statistics about the current state of the garden and all past runs. Includes:
- Current generation, alive_count, echo_count
- Total runs used / remaining
- Grid density (alive/total cells)
- Generation-averaged alive count across all runs
- List of pattern names detected so far across all runs, grouped by type (still_life, oscillator, spaceship, other)
- Qualitative assessment: `"The population appears to be [growing/shrinking/stable/oscillating/chaotic]"` based on recent alive_count trends.

**Failures**: None.

**Returns**: Dict with the above fields.

### 4.10 detect_patterns
**Parameters**: None

**Behavior**: Runs a thorough pattern analysis on the current grid. Returns:
- All detected patterns with their bounding boxes and classification (still_life, oscillator, spaceship, other)
- For oscillators: detected period
- For spaceships: direction of travel (if multiple grid snapshots available from this run)
- Any anomalous regions where behavior deviates from a standard totalistic CA (hints at the echo mechanic)

**Failures**: None. If no patterns found, returns `"No known patterns detected in the current configuration."`

**Returns**: Dict with `patterns` (list of pattern descriptions), and `anomalies` (list of strings describing unexpected behaviors, e.g., "A cell at (7,14) was born despite having only 2 alive neighbors when accounting for standard neighbor counting — may indicate additional factors.").

### 4.11 submit_rule
**Parameters**: 
- `birth` (list of int, required) — e.g., `[3]`
- `survival` (list of int, required) — e.g., `[2,3]`
- `neighborhood` (string, required) — `"moore"` or `"von_neumann"`
- `boundary` (string, required) — `"periodic"` or `"fixed"`
- `echo_enabled` (bool, default=False) — whether the Echo mechanic was detected

**Behavior**: Evaluates the submission against the hidden parameters. Records in submissions list. Maximum 3 submissions; on the 4th, the environment terminates with a loss.
- If ALL parameters (birth, survival, neighborhood, boundary, echo_enabled=True) are correct: sets discovered=True, returns win message with score.
- If birth/survival/neighborhood/boundary are correct but echo_enabled is False: returns partial credit message: "Your rule specification is correct for the base cellular automaton. However, there appear to be additional dynamics at play — cells that die seem to leave a trace. Adjust your submission to account for this."
- If birth/survival are correct but neighborhood is wrong: returns "Your birth and survival counts produce plausible behavior, but the neighborhood definition does not match the observed cell interactions. Consider testing cells at diagonal offsets."
- If neighborhood and boundary are correct but birth/survival wrong: returns specific guidance based on which counts are off.

**Failures**:
- Submissions exhausted (3 already made): `"You have exhausted your submission attempts. The correct rule was [revealed parameters]."`

**Returns**: Dict with `success` (bool), `message` (str), `score` (int, 0-100), `attempt` (int).

### 4.12 record_note
**Parameters**: `text` (string)

**Behavior**: Appends free-text note to the assistant's ExperimentLog.notes. Not interpreted by any other tool.

**Returns**: `"Note recorded."`

### 4.13 get_experiment_log
**Parameters**: None

**Behavior**: Returns the full experiment log: run_records (summaries of each simulation run), submissions (all submissions with feedback), and notes.

**Returns**: Dict with `run_records`, `submissions`, `notes`.

## 5. Hidden Mechanics

### 5.1 Rules (lifecycle / state-gated behavior)

**5.1.1 Birth and Survival Thresholds**

- **What is hidden**: The specific neighbor counts that trigger birth (0→1) and allow survival (1→1). In the concrete instance: birth only on exactly 3 neighbors (B3); survival only on 2 or 3 neighbors (S23).
- **How discovered**: The assistant places a single alive cell in isolation (0 neighbors) and runs 1 generation — the cell dies (since 0 ∉ S23). The assistant places a 2×2 block (each alive cell has 3 neighbors) and runs 1 generation — all survive (3 ∈ S23) and births occur on the inner dead cells (3 ∈ B3), creating a stable block. The assistant tests each neighbor count 0-8 systematically: places a target cell (alive or dead) with exactly N alive neighbors arranged carefully, runs 1 generation, and reads the result. After testing all N values for both birth and survival, the exact counts emerge.
- **Consequence**: The assistant cannot predict long-term evolution without knowing these thresholds. A blinker (3 in a row) will oscillate under B3/S23 but die under B2/S or explode under B3/S0123.

**5.1.2 Neighborhood Type (Moore vs. von Neumann)**

- **What is hidden**: Whether diagonal cells contribute to neighbor counts. In the concrete instance: Moore (8 neighbors including diagonals).
- **How discovered**: The assistant places a target cell at (10,10) and places two alive cells ONLY at diagonal positions — e.g., (9,9) and (11,11). The target has 0 neighbors under von Neumann, 2 under Moore. If placed as a dead cell with exactly these two alive diagonals, it stays dead under von Neumann (0 ≠ B3) but stays dead under Moore too (2 ≠ B3). Better test: place a target alive cell at (10,10) with exactly 1 diagonal neighbor at (9,9) and zero other alive cells. Under von Neumann this is 0 neighbors → dies. Under Moore this is 1 neighbor → dies (1 ∉ S23 either way). The key test: place a target dead cell with exactly 3 diagonal neighbors (e.g., (9,9), (9,11), (11,9)) and zero orthogonal neighbors. Under von Neumann: 0 neighbors → stays dead. Under Moore: 3 neighbors → born! This reveals the neighborhood type definitively.
- **Consequence**: Patterns like the glider depend on Moore neighborhood for their diagonal movement. If the assistant assumes von Neumann, they will observe gliders that inexplicably "teleport" or behave differently from expectations.

**5.1.3 Boundary Condition (Periodic)**

- **What is hidden**: The grid wraps around toroidally — cells on the right edge neighbor cells on the left edge, etc.
- **How discovered**: The assistant places a cell at (19,10) (right edge) and a second cell at (0,10) (left edge). Under periodic boundaries, these are neighbors with distance 1. The assistant runs 1 generation and checks if the cells interact. A stronger test: place a glider near the right edge and run ~5 generations. If it reappears on the left edge, boundaries are periodic. If it disappears or hits an edge, boundaries are fixed.
- **Consequence**: Periodic boundaries mean every cell always has a full neighborhood (8 for Moore, 4 for von Neumann), which makes systematic neighbor-count testing clean and reproducible. Fixed boundaries would create edge artifacts that complicate testing.

### 5.2 Constraints (shared budgets / cumulative state)

**5.2.1 Observation Budget (Hard Cap)**

- **What is hidden**: Only 20 simulate() calls are permitted per episode. After 20 runs, no more simulations — the assistant must submit a rule guess.
- **How discovered**: `simulate()` returns `runs_remaining` after each call. On the 20th call, it refuses and directs the assistant to `submit_rule()`. The cap is visible from the first call onward.
- **Consequence**: The assistant cannot exhaustively test every neighbor count combination for both birth and survival and neighborhood and echo in isolation. They must design efficient experiments — tests that disambiguate multiple hypotheses simultaneously. For example, testing a single configuration can rule out both von Neumann AND certain B/S combinations at once.

**5.2.2 The Echo Mechanic (Cumulative State Deviation)**

- **What is hidden**: When an alive cell dies (1→0 transition), it passes through state 2 (echo) for exactly 1 generation. During that generation, the echo cell counts as 1 toward neighbor calculations for adjacent cells. Echo cells always become dead (0) the following generation. Echoes are visible as state `2` / `*` in grid read tools, but only for that single generation.
- **How discovered**: The assistant notices a specific anomaly: simulate a pattern where a cell should die AND where that death should reduce a neighboring dead cell's neighbor count below the birth threshold. Under pure B3/S23, the neighbor should NOT be born. But with echoes, the dying cell contributes 1 to neighbor count for one generation, potentially pushing a dead cell with 2 other alive neighbors to 3 → unexpected birth. Concrete test: Place a "T" of 4 alive cells — a row of 3 (positions (10,10), (11,10), (12,10)) and one extra at (11,9). Run 1 generation. In pure B3/S23, the cell at (10,10) has 2 neighbors → dies, (12,10) has 2 neighbors → dies, (11,9) has 3 neighbors → survives, (11,10) has 5 neighbors → dies. What about the dead cell at (10,9)? Normally it would have neighbors (10,10)=dying and (11,9)=alive and (11,10)=dying and (9,9)=dead and (9,10)=dead... Actually let me reconsider. A better test: place a "blinker plus one" — a horizontal line of 3 at (10,10),(11,10),(12,10) and one extra cell at (14,10). Under B3/S23 without echo, the blinker oscillates normally and the extra cell at (14,10) with 1 neighbor dies. No anomaly. 

A better detection test: Place two dying cells adjacent to a dead cell that already has 2 alive neighbors, so that with echoes it reaches 3 → unexpected birth. For example: place alive cells at (10,10), (10,11), (11,9), (11,10), (12,10). This creates a pattern where in the next generation, (11,9) has 3 neighbors → stays alive, (10,10) has 3 neighbors → stays alive, (10,11) has 2 neighbors → stays alive, (11,10) has 4 neighbors → dies (becomes echo), (12,10) has 2 neighbors → stays alive. The dead cell at (12,9) has neighbors: (11,9)=alive, (12,10)=alive, (11,10)=echo. Under pure B3/S23, the echo counts as 0, so (12,9) has 2 neighbors → stays dead. With echo, (11,10) counts as 1, so (12,9) has 3 neighbors → BIRTH! This unexpected birth is visible if the assistant reads the grid after 1 generation and sees a birth at (12,9) where they expected dead.

- **Consequence**: The echo mechanic means the assistant's pure B3/S23 predictions will occasionally fail in specific contexts — patterns that should be stable may produce an extra cell, or patterns that should oscillate may have slightly different periods. The assistant must notice these "impossible" events, form a hypothesis about a ghost/residue/echo state, design tests to confirm it (reading grid immediately after a death and looking for state 2), and include echo_enabled=True in their final submission.

## 6. Reference Data

### 6.1 Predefined Patterns
| Name | Description | Cells (relative to top-left) | Classification |
|------|-------------|------|---------------|
| block | 2×2 solid square | (0,0),(0,1),(1,0),(1,1) | Still life (period 1) |
| blinker | 3 cells horizontal | (0,1),(1,1),(2,1) | Oscillator (period 2) |
| glider | Classic diagonal mover | (1,0),(2,1),(0,2),(1,2),(2,2) | Spaceship (period 4, moves SE) |
| beehive | 6-cell hexagon | (0,1),(1,0),(2,0),(3,1),(1,2),(2,2) | Still life (period 1) |
| loaf | 7-cell asymmetric | (0,1),(1,0),(2,0),(3,1),(1,2),(3,2),(2,3) | Still life (period 1) |
| tub | 4-cell diamond | (0,1),(1,0),(1,2),(2,1) | Still life (period 1) |
| r_pentomino | 5-cell methuselah | (0,1),(1,0),(1,1),(1,2),(2,0) | Other (methuselah, ~1103 generations) |
| line_h | Horizontal line of 5 | (0,0),(1,0),(2,0),(3,0),(4,0) | Test pattern |
| line_v | Vertical line of 5 | (0,0),(0,1),(0,2),(0,3),(0,4) | Test pattern |
| cross | Plus sign | (1,0),(0,1),(1,1),(2,1),(1,2) | Test pattern |
| diag_block | 2×2 at 45° offset | (0,0),(0,1),(1,0),(1,1) — placed shifted NE | Test pattern |

### 6.2 Pattern Detection Signatures (used internally by detect_patterns)
| Pattern Name | Signature (cell count, neighbor topology) | Type | Period |
|-------------|------------------------------------------|------|--------|
| block | 4 cells in 2×2; each has 3 neighbors | still_life | 1 |
| beehive | 6 cells arranged as described; 2 cells have 2 neighbors, 4 have 3 neighbors | still_life | 1 |
| loaf | 7 cells; 2 cells have 2 neighbors, 3 have 3 neighbors, 2 have 4 neighbors | still_life | 1 |
| tub | 4 cells in diamond; each has 2 neighbors | still_life | 1 |
| boat | 5 cells; 2 have 2 neighbors, 2 have 3 neighbors, 1 has 4 neighbors | still_life | 1 |
| blinker | 3 cells in line → 3 cells vertical → 3 in line | oscillator | 2 |
| toad | 6 cells in 2 rows of 3, alternating | oscillator | 2 |
| beacon | Two 2×2 blocks offset, alternating | oscillator | 2 |
| glider | 5 cells, specific asymmetric shape, shifts (1,1) every 4 generations | spaceship | 4 |
| lightweight_spaceship (LWSS) | 9 cells, shape that shifts (2,0) every 4 generations | spaceship | 4 |

Pattern detection uses cached grid snapshots across simulate() calls to detect periodicity and translation.

### 6.3 Observation Budget
| Run Number Range | Available Runs | Cumulative |
|-----------------|---------------|------------|
| 1-20 | 20 | 20 |
| After 20 | 0 | — |

### 6.4 Episode Configuration (Fixed)
| Parameter | Value |
|-----------|-------|
| Birth counts | [3] |
| Survival counts | [2, 3] |
| Neighborhood | moore |
| Boundary | periodic |
| Echo enabled | True |
| Grid size | 20×20 |
| Max simulation runs | 20 |
| Max submissions | 3 |