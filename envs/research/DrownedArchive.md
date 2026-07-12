# DrownedArchive — Research Report

## 1. Direction

DrownedArchive fills a gap in the **gaming** domain — none of the existing environments implement a **lock-and-key dependency DAG** where the agent must discover the topological ordering of state-dependent gating operations by trial and error across multiple tool calls. Where MainlineOracle tests inductive rule inference on a single abstract rule per round, DrownedArchive tests spatial-logical reasoning about *persistent state that evolves through irreversible actions*, requiring the agent to reconstruct a hidden dependency graph from local observations only.

## 2. Overview

The retrieval-warden descends into the **Drowned Archive** — a flooded subterranean fortress whose chambers and corridors hold the lost history of a sunken civilization. The archive's water-management systems, portcullises, pressure plates, lever mechanisms, and item-cached rooms form a **deterministic lock-and-key dependency DAG**: every locked gate, sluice valve, and sealed vault is a node in the graph, and every key, lever state, block position, and discovered cipher is an edge that must be acquired *before* its dependent node can be traversed. The agent's objective is to reach the **Inner Reliquary** and recover the **Sealing Tablet**.

The archive has five interlocking zones — the Entrance Hall, the East & West Wings, the Sluice Room, the Dials Chamber, the Sump, the Annex, and the Inner Reliquary — connected through gates, flooded passages, and one-way drops. Several operations are *irreversible* (closing a valve, passing a drop-gate, using a consumable key) and the agent cannot call any map/graph/distance tool; it reconstructs the dependency topology purely from `examine`, `pull_lever`, `push_block`, `pick_up`, `use_key`, `pass_gate`, `combine`, `read_glyph`, `move`, and `inventory`.

**Fairness guarantee**: the environment is authored as a connected DAG. No key appears behind its own gate, and every wrong-order attempt leads to extra calls (informative detours) but never an unsolvable soft-lock.

## 3. Entities

### `GameState`
Top-level singleton. Holds the win condition, call tracking, and global flags.

| Field | Type | Default | Description |
|---|---|---|---|
| `is_active` | boolean | `true` | False once the episode is won (Sealing Tablet recovered) or call limit exceeded. |
| `call_limit` | integer | 250 | Maximum tool calls before episode loss. |
| `calls_made` | integer | 0 | Total tool calls so far. |
| `objective` | string | `"Recover the Sealing Tablet from the Inner Reliquary"` | The win condition; returned by `status()`. |
| `tablet_recovered` | boolean | `false` | Set true by `pass_gate("inner_reliquary")` when all preconditions are met. |
| `sump_gate_sealed` | boolean | `false` | Set true the first time `pass_gate("sump")` succeeds. Irreversible. |

### `Room`
A named location the agent can occupy. The world has ~10 rooms.

| Field | Type | Default | Description |
|---|---|---|---|
| `room_id` | string | — | Unique ID: `entrance_hall`, `east_corridor`, `west_corridor`, `annex`, `sluice_room`, `dials_chamber`, `vault`, `east_wing_chamber`, `west_wing_chamber`, `sump`, `inner_reliquary`. |
| `name` | string | — | Human-readable title, e.g. "Sunken Entrance Hall". |
| `description` | string | — | Flavor text; changes based on `is_flooded`, `block_on_plate`, and `items_visible`. |
| `exits` | dict | `{}` | Maps direction strings (`"north"`, `"south"`, `"east"`, `"west"`, `"up"`, `"down"`) to target `room_id` or `null` if gated. Exits that are locked or blocked show as `"gated"` with a description of the obstruction. |
| `contents_visible` | list[string] | `[]` | Items the agent can see and pick up in this room (depends on water level and whether items have already been taken). |
| `is_flooded` | boolean | varies | If true, certain passages are impassable and loose items may be swept away by current. |
| `has_block` | boolean | `false` | Whether a pushable stone block exists in this room (only in `dials_chamber` for M2). |
| `block_on_plate` | boolean | `false` | True when the block has been pushed onto the pressure plate in `inner_reliquary`. Controls `reliquary_portcullis_open`. |
| `block_position` | string | `"center"` | One of `"center"`, `"plate"`, `"corner"`; tracks Sokoban state. |
| `reliquary_portcullis_open` | boolean | `false` | True iff `block_on_plate` is true. |
| `lever_states` | dict | `{}` | Maps lever_id → `"up"` or `"down"` for levers in this room. |

### `Item`
A discrete object the agent can hold in inventory, examine, combine, or consume.

| Field | Type | Default | Description |
|---|---|---|---|
| `item_id` | string | — | Unique ID, e.g. `copper_key`, `iron_key_shard`, `silver_key`, `annex_ledger`, `sluice_cipher`, `broken_seal_fragment`. |
| `name` | string | — | Display name, e.g. "Rusted Copper Key". |
| `description` | string | — | Text returned by `examine(item_id)`. May contain hints. |
| `is_key` | boolean | `false` | True if this item can be used with `use_key` on a door/gate. |
| `opens_gate` | string | `null` | The `gate_id` this key unlocks (if `is_key`). |
| `is_consumable` | boolean | `true` | Keys are consumed on use (removed from inventory). Ledgers/ciphers are not. |
| `is_combinable` | boolean | `false` | True if this item participates in `combine()`. |
| `combines_with` | string | `null` | The `item_id` this can combine with. |
| `combine_result` | string | `null` | The `item_id` produced by `combine()`. |
| `is_inventory` | boolean | `false` | Whether the agent currently holds this item. |
| `location` | string | — | Current location: a `room_id` if on the floor, or `"inventory"`. |
| `is_swept_away` | boolean | `false` | True if the item was lost to water current (M1). If true, it relocates to `sump` room instead of original location. |

### `Gate`
A barrier between rooms. Each gate has a type and open condition.

| Field | Type | Default | Description |
|---|---|---|---|
| `gate_id` | string | — | Unique ID, e.g. `east_portcullis`, `west_portcullis`, `annex_door`, `sluice_door`, `vault_door`, `reliquary_portcullis`, `sump_gate`. |
| `type` | string | — | One of `"key_lock"`, `"lever"`, `"weight_plate"`, `"one_way_drop"`, `"dial_lock"`. |
| `is_open` | boolean | `false` | Whether the gate is currently passable. |
| `is_irreversible` | boolean | `false` | True for `one_way_drop` gates — once `is_open` becomes true and the agent passes through, `pass_gate` seals it behind them. |
| `key_required` | string | `null` | For `key_lock` gates, the `item_id` of the key needed. |
| `lever_id_required` | string | `null` | For `lever` gates, the lever that controls this gate. |
| `lever_state_required` | string | `null` | `"up"` or `"down"` — the required lever position. |
| `dial_state_required` | dict | `null` | For `dial_lock`, maps dial_id → `"up"` for the winning combination. |
| `source_room` | string | — | The room the gate connects *from*. |
| `target_room` | string | — | The room the gate connects *to*. |

### `Lever`
A toggle mechanism in a room.

| Field | Type | Default | Description |
|---|---|---|---|
| `lever_id` | string | — | Unique ID, e.g. `east_valve`, `west_valve`, `dial_alpha`, `dial_beta`, `dial_gamma`. |
| `state` | string | `"up"` | One of `"up"` or `"down"`. |
| `room_id` | string | — | Which room this lever occupies. |
| `is_dial` | boolean | `false` | True if this lever is a rotating dial (M3), not a simple toggle. |
| `neighbors` | list[string] | `[]` | For dials (M3), the list of dial_ids toggled when this one is pulled. |

### `Player`
The retrieval-warden. Implicitly tracked; not a separate entity in the state table but exposed through `inventory()` and the agent's current room.

| Field | Type | Default | Description |
|---|---|---|---|
| `current_room` | string | `"entrance_hall"` | The agent's current location. |
| `inventory` | list[string] | `[]` | Item IDs currently held. Max 6 slots. |

## 4. Tools

### `move(direction)`
- **Parameters**: `direction` (string, required) — one of `"north"`, `"south"`, `"east"`, `"west"`, `"up"`, `"down"`.
- **Behavior**: Moves the agent one room in the given direction. If the exit is blocked by a gate that is open, the agent passes through. If the exit is blocked by a gate that is closed, returns a refusal message describing the obstruction (e.g. "A heavy iron portcullis bars the way east").
- **Return**: A dict with `room_id`, `name`, `description`, `contents_visible`, `exits`, `is_flooded`. If the direction leads to a gated exit, returns a message like "The way north is blocked by a locked iron gate" and state is unchanged.
- **Failure conditions**:
  - Invalid direction → "You cannot go that way." State unchanged.
  - Gate closed → descriptive refusal; state unchanged.
  - Room flooded + agent doesn't have a means to cross → "The water is too deep to pass." (This only applies to specific flooded corridors that become passable when water level drops.)

### `examine(target)`
- **Parameters**: `target` (string, required) — one of a `room_id`, `item_id`, `gate_id`, `lever_id`, or a special object name like `"glyph"`, `"pressure_plate"`, `"block"`, `"dials"`.
- **Behavior**: Returns a detailed textual description of the target based on the environment's current state. Only reveals information about objects in the agent's current room or items in inventory.
- **Return**: A text string of 2-5 sentences. For items, may hint at properties (e.g. "The copper key is warm to the touch and bears a symbol of an open book"). For gates: "The portcullis is locked. A copper-colored keyhole is visible on the right side." For dials: "Three stone dials are set into the wall, each carved with waves and spirals. DIAL_ALPHA points UP, DIAL_BETA points DOWN, DIAL_GAMMA points UP." For pressure plates: "A recessed stone plate is set into the floor. It currently bears no weight."
- **Failure conditions**: Target not in room or inventory → "You see nothing like that here." State unchanged.

### `pull_lever(lever_id)`
- **Parameters**: `lever_id` (string, required) — must be in the current room.
- **Behavior**: Toggles the lever from `"up"` to `"down"` or vice versa.
  - **M1 (sluice valves)**: If `lever_id` is `"east_valve"` or `"west_valve"`, also adjusts `is_flooded` on linked rooms and sweeps loose items. Specifically: pulling `east_valve` to `"down"` lowers water in `east_corridor` (revealing a passage to `east_wing_chamber`) but *raises* water in `west_corridor` — any Item in `west_corridor` with `is_inventory=false` and small enough to be swept (the `iron_key_shard`) is moved to the `sump` room with `is_swept_away=true`. The reverse (pulling back) does not restore the item.
  - **M3 (dials)**: If the lever is a dial (e.g. `dial_alpha`, `dial_beta`, `dial_gamma`), pulling it toggles its own state AND the state of its neighbors in the `neighbors` list, per Lights-Out coupling (see M3 in §5).
  - **Simple levers**: Controls a gate directly (e.g. a lever that raises/lowers a specific portcullis).
- **Return**: A dict with `lever_id`, `new_state`, and a flavor message. For dials, returns the new state of ALL dials so the coupling is observable.
- **Failure conditions**: Lever not in current room → "That lever is not here." State unchanged. Already in the target state? Still toggles (levers are always toggle switches).

### `push_block(block_id, direction)`
- **Parameters**: `block_id` (string, required), `direction` (string, required) — one of `"north"`, `"south"`, `"east"`, `"west"`.
- **Behavior**: Moves a pushable block one cell in the specified direction. The block cannot pass through walls or other obstacles. Only available in rooms containing a block. **M2 (Sokoban precondition)**: In the `inner_reliquary` antechamber, pushing the block onto the pressure plate (detected by `block_position` changing to `"plate"`) sets `block_on_plate=true`, which opens `reliquary_portcullis`. The block cannot be pushed off the plate once on it (the plate is recessed).
- **Return**: A dict with `block_id`, `new_position`, `block_on_plate`. If the attempted move is blocked by a wall, returns "The block doesn't budge." State unchanged.
- **Failure conditions**: No block in current room → "There is nothing to push here." No block with that ID → "You don't see that block." Direction blocked → "The block cannot move that way."

### `pick_up(item_id)`
- **Parameters**: `item_id` (string, required) — must be in the current room's `contents_visible` list.
- **Behavior**: Transfers the item from the room floor to the agent's inventory. If inventory is full (6 slots), returns a refusal. **M1**: If an item has `is_swept_away=true` (lost to the current), it is NOT in the room where it originally was; it is in the `sump` room instead. The agent discovers this by trying to pick up the shard from its original location and getting "The Iron Key Shard is not here — it must have been swept away by the current."
- **Return**: A dict with `item_id`, `name`, and the current inventory count.
- **Failure conditions**: Item not in current room → "You don't see that here." Inventory full → "Your inventory is full. You cannot carry more than 6 items." Item already in inventory → "You already have that." Item swept away → "The Iron Key Shard is not here — it must have been swept away by the current."

### `use_key(key_id, gate_id)`
- **Parameters**: `key_id` (string, required), `gate_id` (string, required).
- **Behavior**: If the key is in inventory and matches the gate's `key_required`, the gate opens (`is_open=true`). The key is consumed (removed from inventory). If the key does not match, returns a failure message. **M4**: Copper key opens `annex_door`; iron key (forged from shard) opens `sluice_door`. Silver key doesn't exist as pickup — it's created via `combine()`.
- **Return**: A dict with `success` (bool), `message` (string describing the gate opening or the key not fitting).
- **Failure conditions**: Key not in inventory → "You don't have that key." Gate not in current room → "That gate is not here." Gate already open → "That gate is already open." Key doesn't match → "The key doesn't fit this lock."

### `pass_gate(gate_id)`
- **Parameters**: `gate_id` (string, required) — must be a gate in the current room.
- **Behavior**: If the gate's `is_open` is true, the agent passes through it, moving to the connected room. **M5 (one-way drop-gate)**: The `sump_gate` is a one-way drop gate. When the agent calls `pass_gate("sump")`, it moves to the `sump` room AND sets `sump_gate_sealed=true` (the gate crashes down behind them, irreversible). **M2 (Sokoban)**: The `reliquary_portcullis` can only be passed if `block_on_plate=true`. Passing through does NOT consume the block (it stays on the plate).
- **Return**: A dict with `gate_id`, `target_room_id`, `room_description`. For one-way gates, also returns a warning that the gate sealed behind you.
- **Failure conditions**: Gate not in current room → "That gate is not here." Gate not open → "The gate is closed." (With a description of the obstruction.) For one-way gates that have already been used: "The passage has already sealed behind you."

### `combine(item_a, item_b)`
- **Parameters**: `item_a` (string, required), `item_b` (string, required) — both must be in inventory.
- **Behavior**: If the two items form a valid combination (`item_a.combines_with == item_b` or vice versa), consumes both items and adds the `combine_result` item to inventory. **M4**: `combine("annex_ledger", "sluice_cipher")` consumes both and produces `silver_key`. The ledger is the record from the Annex (yielded by using copper key there); the cipher is from the Sluice Room (yielded by using iron key there). So Silver strictly requires Copper > Annex > Ledger AND Iron > Sluice > Cipher first.
- **Return**: A dict with `success` (bool), `result_item_id`, `result_name`, `description`. If no valid combination, returns "Those items cannot be combined."
- **Failure conditions**: Either item not in inventory → "You don't have that item." Invalid pair → "Those items cannot be combined."

### `inventory()`
- **Parameters**: None.
- **Behavior**: Returns the agent's current inventory as a list of item objects with `item_id`, `name`, and `description`.
- **Return**: List of dicts (one per item). If inventory empty, returns "Your inventory is empty."

### `read_glyph(object_id)`
- **Parameters**: `object_id` (string, required) — must be an object in the current room with readable writing (glyph).
- **Behavior**: Returns the text inscribed on the object. Glyphs provide lore and *clues* about the lock-and-key dependencies (e.g. "Three shall be one: the copper sun, the iron moon, and the silver star born of their union" — hinting at M4's combine). Glyph text changes depending on state (e.g., after a gate opens, a glyph may reveal new text).
- **Return**: A string of 1-3 sentences of inscribed text.
- **Failure conditions**: Object not in room or has no glyph → "There is nothing to read here."

### `status()`
- **Parameters**: None.
- **Behavior**: Returns a snapshot of the environment: current room, inventory count, calls remaining, is_active, objective, and a list of room IDs the agent has visited (so they know what they've explored, but not the map connections).
- **Return**: Dict with `current_room`, `visited_rooms`, `inventory_count`, `calls_made`, `calls_remaining`, `is_active`, `objective`.

## 5. Hidden Mechanics

### M1 — Coupled Sluice Valves (Order-Sensitive Irreversibility)

**What is hidden**: The `east_valve` and `west_valve` levers are *hydraulically coupled*: pulling one lowers water on its side but raises it on the opposite side. The Iron Key Shard in the west corridor is a small, loose object that gets swept into a drain grate if the west corridor floods while the shard is still on the floor.

**How it is discovered**:
- The agent enters the archive and examines the west corridor. `examine("west_corridor")` reports seeing "a glint of metal near the far wall — a small iron key shard, loose on the stones."
- The agent tries `move("west")` from `west_corridor` but finds the passage flooded: "The water is too deep to proceed west."
- The agent finds the `east_valve` in the Entrance Hall and pulls it. The environment returns: "The valve turns with a groan. Water surges — you hear the level drop in the east wing and rise in the west."
- If the agent *then* tries `pick_up("iron_key_shard")`, the response is: "The Iron Key Shard is not here — it must have been swept away by the current."
- The agent must examine the `sump` room (or the `west_corridor` again after pulling the valve back, which doesn't restore the shard) to discover the shard relocated to a grate in the sump, recoverable via a longer route involving the `sump_gate` (M5).

**Consequence**: If the agent pulls the east valve *before* picking up the shard, they waste ~5-10 extra calls recovering it via the sump detour. The shard is never lost permanently — it just moves to the sump — and the detour provides an informative signal about the coupling mechanic, teaching the agent that order matters.

### M2 — Sokoban Precondition (Mutual Exclusion)

**What is hidden**: The `reliquary_portcullis` in the Inner Reliquary antechamber stays open *only while the stone block rests on the pressure plate*. The agent cannot be both the weight on the plate and the person passing through the gate.

**How it is discovered**:
- The agent reaches the Inner Reliquary antechamber. `examine("reliquary_portcullis")` returns: "A heavy portcullis blocks the way to the Inner Reliquary. Beyond it you can see the glint of the Sealing Tablet. The portcullis seems connected to a pressure plate in the floor."
- `examine("pressure_plate")` returns: "A recessed stone plate, empty. It looks like something heavy needs to be placed here."
- `examine("block")` returns: "A large stone block, heavy but pushable. It sits in the corner."
- The agent pushes the block onto the plate via `push_block("stone_block", "south")` (or whatever direction). The environment returns: "The block rumbles into place on the pressure plate. You hear a mechanism click — the portcullis grinds open."
- If the agent tries `pass_gate("reliquary_portcullis")` immediately, it works — the block holds the plate. But they cannot push the block AND pass simultaneously.

**Consequence**: The agent must commit to pushing the block first, then passing through. There is no alternative path; this is a forced ordering. The block cannot be pushed off the plate once placed (recessed). The mechanic teaches the concept of "state that must be set up before use."

### M3 — Coupled Dials (Lights-Out State Machine)

**What is hidden**: The Vault door is controlled by three dials (`dial_alpha`, `dial_beta`, `dial_gamma`) in the Dials Chamber. Each dial toggles itself AND its neighbors when pulled (Lights-Out coupling over a 3-node path graph: α↔β↔γ). The vault opens only when all three read `"up"`.

**How it is discovered**:
- The agent enters the Dials Chamber. `examine("dials")` returns: "Three stone dials are embedded in the wall, each carved with wave and spiral motifs. They currently read: α=UP, β=DOWN, γ=UP. Beneath them, a sealed vault door."
- `examine("vault_door")` returns: "A massive stone vault door. It is sealed. Three slots on its face correspond to the dials above."
- The agent pulls `dial_alpha`. Response: "You turn DIAL_ALPHA. It clicks to DOWN. The neighbors shift too: α=DOWN, β=UP, γ=UP."
- The agent pulls `dial_beta`. Response: "You turn DIAL_BETA. It clicks to UP. The neighbors shift: α=UP, β=UP, γ=DOWN."
- By experimenting, the agent discovers the coupling pattern. The solution sequence is not fixed — any sequence of pulls that reaches all-UP works. But because pulling one undoes neighbors, naive sequences (e.g., pulling each once) may not work.
- After each pull, the new state of ALL dials is returned so the coupling is fully observable.

**Consequence**: The agent must solve a 3-node Lights-Out puzzle where presses commute but affect neighbors. This is not hard (3 dials = trivial solution space) but hidden until the agent starts pulling and observing the coupling pattern. A wrong-order sequence (e.g., pulling α then γ then β again) can take more calls but never locks the puzzle — the state space is small and fully reversible.

### M4 — Consumable Key DAG (Minimal Spanning Dependency)

**What is hidden**: Three gates require three keys — Copper, Iron, and Silver. Copper and Iron exist as pickups (Copper in Entrance Hall; Iron as the shard from M1, forged elsewhere or combinable from shard+something). Silver does NOT exist as a pickup anywhere in the world — it must be `combine()`d from the `annex_ledger` (found in the Annex, accessible via Copper key) and the `sluice_cipher` (found in the Sluice Room, accessible via Iron key). Each key is consumed on use.

**How it is discovered**:
1. The agent finds `copper_key` in the Entrance Hall. `examine("copper_key")` returns "A rusted copper key, warm to the touch, bearing the symbol of an open book."
2. The agent finds `annex_door` in the east corridor. `examine("annex_door")` returns "A wooden door reinforced with copper bands. A copper keyhole gleams."
3. `use_key("copper_key", "annex_door")` — the door opens, the copper key is consumed. Inside the Annex, the agent finds the `annex_ledger`. `examine("annex_ledger")` returns "A water-stained ledger filled with cryptic symbols and calculations. Something seems missing — as if it's only half of a cipher."
4. The agent obtains the iron key (via the iron key shard from M1, possibly using a forge or `combine("iron_key_shard", "binding_ring")` where binding ring is found elsewhere). Uses it on `sluice_door` — consumed. Inside the Sluice Room, finds `sluice_cipher`. `examine("sluice_cipher")` returns "A stone tablet with geometric carvings. It complements the ledger perfectly."
5. The agent tries `pick_up("silver_key")` anywhere — returns "There is no silver key here." The agent then tries `combine("annex_ledger", "sluice_cipher")`. Success: "The ledger and cipher merge into a single silver key, inscribed with the seal of the archive."
6. The silver key opens the `vault_door` (which contains the path to the Inner Reliquary).

**Consequence**: The agent must discover the dependency chain: Copper → Annex → Ledger AND Iron → Sluice → Cipher → combine → Silver. Using Copper or Iron out of order or in the wrong place wastes them. This teaches that the graph has a strict topological order: Silver depends on both Copper and Iron having been *spent* already.

### M5 — One-Way Drop Gate (Irreversible Commitment)

**What is hidden**: The `sump_gate` is a one-way drop gate. Calling `pass_gate("sump")` not only passes through but seals the gate irreversibly behind the agent. The agent must finish everything in the sump room *before* passing through, because they cannot return.

**How it is discovered**:
- The agent reaches the sump entrance. `examine("sump_gate")` returns: "A heavy iron portcullis bars the way to the sump. A lever beside it controls the mechanism. A glyph on the wall warns: 'Beyond this gate, there is no return.'"
- The agent pulls the lever and the gate opens. `pass_gate("sump")` moves them to the sump room. The environment immediately reports: "The portcullis crashes down behind you with a deafening clang. You are sealed in."
- If the agent tries to `move("north")` back to where they came from, they see: "The portcullis is down and cannot be lifted from this side."
- Any items left behind in previous rooms are now inaccessible.

**Consequence**: The agent must ensure they have everything needed (the iron key shard if swept here by M1, or anything else) before passing through. This is not a punishment — the sump always contains a valid forward path to the goal — but it forces careful inventory management and forward planning. The glyph on the wall before the gate is the hint (readable via `read_glyph("sump_gate")`), making it discoverable before commitment.

## 6. Reference Data

### Room Layout Table

| room_id | name | initial_water | items_initial | gates |
|---|---|---|---|---|
| `entrance_hall` | Sunken Entrance Hall | dry | `copper_key` | — |
| `east_corridor` | East Flooded Corridor | flooded (high) | — | `east_valve` (lever), east passage to `east_wing_chamber` (opens when east_valve=down) |
| `west_corridor` | West Dry Corridor | dry | `iron_key_shard` | `west_valve` (lever), west passage to `west_wing_chamber` (opens when west_valve=down) |
| `east_wing_chamber` | East Archives | dry | — | `annex_door` (key_lock: copper_key) |
| `annex` | The Scriptorium Annex | dry | `annex_ledger` | — |
| `west_wing_chamber` | West Reservoir Chamber | dry | `binding_ring` | `sluice_door` (key_lock: iron_key) |
| `sluice_room` | Sluice Control Room | dry | `sluice_cipher` | — |
| `dials_chamber` | Chamber of Tides | dry | — | `vault_door` (dial_lock: [α=up,β=up,γ=up]) |
| `vault` | The Sunken Vault | dry | — | passage to `inner_reliquary` (weight_plate) |
| `sump` | The Deep Sump | dry | (items swept by M1 relocate here) | `sump_gate` (one_way_drop, reversible lever on entrance side) |
| `inner_reliquary` | Inner Reliquary | dry | `sealing_tablet` (automatic win on entry) | `reliquary_portcullis` (weight_plate: block must be on plate) |

### Dial Coupling Table (M3 — Lights-Out)

| Dial | Self-toggle | Neighbor 1 | Neighbor 2 |
|---|---|---|---|
| `dial_alpha` | Yes | `dial_beta` | — |
| `dial_beta` | Yes | `dial_alpha` | `dial_gamma` |
| `dial_gamma` | Yes | `dial_beta` | — |

### Glyph Texts

| object_id | glyph text | condition |
|---|---|---|
| `sump_gate` | "Beyond this gate, there is no return. The Deep accepts all who enter, and yields none back." | Always visible when gate is in current room. |
| `vault_door` | "Three faces of the tide: when all gaze skyward, the deep surrenders its treasure." | Always visible. Hints that all three dials must point UP. |
| `annex_door` | "Copper opens the book of days. Within lies the first half of the seal." | Always visible. Hints the copper key → annex → ledger chain. |
| `sluice_door` | "Iron commands the waters. Within lies the second half of the seal." | Always visible. Hints iron → sluice → cipher. |
| `east_valve` | "To lower the east, the west must rise. Choose wisely what you leave behind." | Visible after first pull. Hints the coupling and the swept-item consequence. |
| `entrance_hall` (wall) | "Three keys bind the archive: Copper of the scribe, Iron of the flood, Silver of the union." | Always visible. Hints all three keys and the combine. |
| `dials_chamber` (wall) | "A chain of three: each turn moves two. The gate opens when all stand tall." | Always visible. Hints Lights-Out coupling (each turn affects two dials). |

### Room Descriptions (initial state)

| room_id | description |
|---|---|
| `entrance_hall` | "You stand in a vaulted stone chamber, half-sunken but dry. Water stains climb the walls. The air smells of moss and old salt. To the east and west, corridors disappear into shadow. Glyphs are carved into the entrance wall." |
| `east_corridor` | "A flooded corridor stretches east. The water is murky and deep — too deep to wade through. A massive valve wheel is set into the north wall, crusted with salt." |
| `west_corridor` | "A dry corridor leads west. The floor is littered with debris. Something glints in the far corner — a metal shard. The passage ends at a flooded area beyond." |
| `dials_chamber` | "A circular room dominated by a wall of three stone dials, each carved with wave and spiral motifs. Below them, a massive stone vault door. The dials currently read: α=UP, β=UP, γ=UP." |
| `sump` | "A deep, dark chamber. Water drips from the ceiling. The floor is a grate over black water. Debris collects here — you spot several items that must have washed down from above." |
| `inner_reliquary` | "The Inner Reliquary at last. A pedestal rises from the center of the chamber, and upon it rests the Sealing Tablet — a disc of obsidian carved with the original archive seal. Recovering it completes your mission." |

### Item Reference Data

| item_id | name | location | combinable? | combines_with | result | key_for | consumed? |
|---|---|---|---|---|---|---|---|
| `copper_key` | Rusted Copper Key | `entrance_hall` | No | — | — | `annex_door` | Yes |
| `iron_key_shard` | Iron Key Shard | `west_corridor` (or `sump` if swept) | Yes | `binding_ring` | `iron_key` | — | No (intermediate) |
| `binding_ring` | Ornate Binding Ring | `west_wing_chamber` | Yes | `iron_key_shard` | `iron_key` | — | No (intermediate) |
| `iron_key` | Iron Key | (result of combine) | No | — | — | `sluice_door` | Yes |
| `annex_ledger` | Water-Stained Ledger | `annex` | Yes | `sluice_cipher` | `silver_key` | — | No (intermediate) |
| `sluice_cipher` | Stone Sluice Cipher | `sluice_room` | Yes | `annex_ledger` | `silver_key` | — | No (intermediate) |
| `silver_key` | Silver Archive Key | (result of combine) | No | — | — | `vault_door` | Yes |
| `sealing_tablet` | Sealing Tablet | `inner_reliquary` | No | — | — | — | No (win condition) |

### Gate Reference Data

| gate_id | type | source_room | target_room | param | open_condition |
|---|---|---|---|---|---|
| `annex_door` | key_lock | `east_wing_chamber` | `annex` | `key_required="copper_key"` | use_key(copper_key, annex_door) |
| `sluice_door` | key_lock | `west_wing_chamber` | `sluice_room` | `key_required="iron_key"` | use_key(iron_key, sluice_door) |
| `vault_door` | dial_lock | `dials_chamber` | `vault` | `dial_state_required={alpha:"up",beta:"up",gamma:"up"}` | all dials = up |
| `reliquary_portcullis` | weight_plate | `vault` | `inner_reliquary` | — | `block_on_plate=true` |
| `sump_gate` | one_way_drop | various | `sump` | — | lever pulled + pass_gate (irreversible) |
| `east_passage` | lever | `east_corridor` | `east_wing_chamber` | `lever_id="east_valve"`, `state="down"` | east_valve = down |
| `west_passage` | lever | `west_corridor` | `west_wing_chamber` | `lever_id="west_valve"`, `state="down"` | west_valve = down |

### Solvability Validation Table

To ensure the environment is fair (no key behind its own gate, DAG property holds):

| Item | Acquired by | Unlocks | Dependency check |
|---|---|---|---|
| copper_key | pickup in entrance_hall (no gate needed) | annex_door | ✓ No circular dependency |
| iron_key_shard | pickup in west_corridor (no gate needed initially; if swept, requires sump_gate which is one-way but sump has forward path) | combine→iron_key→sluice_door | ✓ |
| binding_ring | pickup in west_wing_chamber (requires east_valve→down to reach west_corridor, then west_valve→down? Actually: west_corridor is dry initially, west_passage opens when west_valve=down) | combine with shard | ✓ |
| anneal_ledger | pickup in annex (requires copper_key→annex_door) | combine→silver_key | ✓ |
| sluice_cipher | pickup in sluice_room (requires iron_key→sluice_door) | combine→silver_key | ✓ |
| silver_key | combine(annex_ledger, sluice_cipher) | vault_door | ✓ |
| vault contents | vault_door (requires silver_key) | reliquary_portcullis | ✓ |

The topological order is: copper_key → annex_door → ledger; iron_key_shard+binding_ring → iron_key → sluice_door → cipher; ledger+cipher → silver_key → vault_door → (block push) → reliquary_portcullis → inner_reliquary → tablet.

No key is ever behind the gate it opens. The sump detour (M1 failure mode) doesn't create a cycle — it just adds the sump gate as an extra node that's always one-way forward.