# TheFabLattice — Semiconductor Wafer Fabrication Management

## 1. Direction

A semiconductor wafer fabrication (fab) management environment filling the gap in **industrial/manufacturing process control** — a domain completely unrepresented in the current set. It introduces **re-entrant flow, machine degradation affecting output quality, defect propagation across process layers, and batch-processing constraints** as hidden mechanics that span multiple tool calls, building on the well-known Intel Mini-Fab five-machine six-step benchmark model (Kempf, 1994; Tsakalis et al., 1997).

## 2. Overview

The assistant manages a semiconductor fabrication facility ("fab") that processes lots of silicon wafers through four work centers — Photolithography, Etch, Deposition, and Furnace — plus a shared Metrology/Inspection station. Each lot (25 wafers, the standard FOUP capacity) must traverse these work centers in sequence multiple times (4 layers) to build up integrated circuits, creating **re-entrant flow**: lots return to the same machine groups for each subsequent layer. Hidden mechanics include photo dedication constraints (a lot must use the same lithography machine for all layers), machine degradation (cummulative wear increases defect rates and risks failure), queue time constraints (time limits between Etch and Furnace steps, violation of which scraps the lot), batch processing (Furnace requires 2–4 lots to fire), and defect propagation (defects introduced early may go undetected for layers). The assistant must schedule lots, dispatch to machines, perform preventive maintenance, run inspections, and manage a limited metrology budget to maximize final yield (good die count) across all completed lots.

**Reference model**: Intel Mini-Fab five-machine six-step benchmark (Kempf, 1994), standard FOUP capacity of 25 wafers (I3001 guidelines), queue time constraints between etch and furnace operations (Scholl & Domaschke, 2000), and photo dedication constraints found in real wafer fabs (Choi, 2023).

## 3. Entities

### Fab
The overall facility.

| Field | Type | Default | Description |
|---|---|---|---|
| `name` | string | `"TheFabLattice"` | Fixed identifier. |
| `current_step` | integer | 0 | Cumulative time steps advanced. Max 60. |
| `work_centers` | list | — | List of 4 WorkCenter objects + 1 MetrologyStation. |
| `lots` | list | — | List of active Lot objects in the fab. |
| `layers_completed_target` | integer | 4 | Number of layers each lot must complete. |
| `total_good_die` | integer | 0 | Cumulative good die output across all completed lots. Visible via get_fab_status. |
| `total_yield_loss` | integer | 0 | Cumulative wafers scrapped (from queue time violations, fatal defects). |
| `metrology_budget` | integer | 20 | Remaining inspection operations for the entire simulation. Shared across all lots and steps. Consumed by sample_lot. When 0, run_inspection is refused. |
| `step_counter` | integer | 0 | Count of advance_step calls made so far. |

### WorkCenter
A group of identical or similar machines.

| Field | Type | Default | Description |
|---|---|---|---|
| `name` | string | — | One of: `"Photolithography"`, `"Etch"`, `"Deposition"`, `"Furnace"`. |
| `machine_count` | integer | — | Number of machines: Photo=3, Etch=2, Deposition=2, Furnace=2. Visible. |
| `machines` | list[Machine] | — | List of Machine objects in this work center. |
| `input_queue` | list[string] | `[]` | Lot IDs waiting at this work center. Displayed by inspect_workcenter as counts only (not individual lot IDs). |
| `step_index` | integer | — | Which step in the process flow this work center occupies (0–3). |

### Machine
An individual processing tool.

| Field | Type | Default | Description |
|---|---|---|---|
| `machine_id` | string | — | Unique ID like `"Photo-1"`, `"Etch-1"`, `"Dep-1"`, `"Furn-1"`. |
| `workcenter` | string | — | Parent work center name. |
| `state` | string | `"idle"` | One of: `"idle"`, `"busy"`, `"pm"` (preventive maintenance), `"failed"`. Visible via inspect_machine. |
| `current_lot` | string or null | null | Lot ID currently being processed. Visible. |
| `remaining_time` | integer | 0 | Steps remaining until current lot finishes. Visible. |
| `wafer_count_since_pm` | integer | 0 | **Hidden.** Cumulative wafers processed since last PM. Revealed indirectly via inspect_machine as `"condition"` label. |
| `pm_interval` | integer | — | **Hidden.** Max wafer count before PM is due. Per-machine type: Photo=300, Etch=400, Dep=350, Furn=200. Never revealed. |
| `is_pm_overdue` | boolean | false | **Hidden.** True when wafer_count_since_pm > pm_interval. At 1.2x interval, 30% chance per step of `"failed"` state. |
| `degradation_level` | float | 0.0 | **Hidden.** 0.0–1.0. Increases by 0.05 per pm_interval-equivalent processed. At 0.4, starts adding +1% defect rate; at 0.7, +3%; at 0.9, +6%. Visible indirectly as `"wear"` label. |
| `dedicated_lots` | list[string] | `[]` | **Hidden.** Lot IDs that have been processed here for layer 1. For Photo machines only. A lot must return to the same Photo machine for all subsequent layers. |
| `dedication_violation_count` | integer | 0 | **Hidden.** Count of times a lot was attempted on wrong Photo machine. When >0, that lot's defect rate increases by 2% per violation (misalignment). |

### Lot
A group of 25 wafers moving through the process.

| Field | Type | Default | Description |
|---|---|---|---|
| `lot_id` | string | — | Unique ID like `"LOT-001"`. |
| `current_layer` | integer | 1 | Current layer (1–4). Advances after completing all 4 work centers. |
| `current_step_in_layer` | integer | 0 | Step within current layer (0=Photo, 1=Etch, 2=Dep, 3=Furnace). |
| `status` | string | `"active"` | One of: `"active"`, `"queued"`, `"processing"`, `"completed"`, `"scrapped"`. |
| `good_die` | integer | 2500 | Remaining good die count (starts at 25 wafers × 100 dies per wafer = 2500). Reduced by defects. |
| `defect_map` | dict | `{}` | **Hidden.** Maps layer_number → list of defect records. Each record: `{source_machine, defect_type, severity, detected_layer}`. Never returned directly; only aggregate info via inspection. |
| `cumulative_defect_rate` | float | 0.0 | **Hidden.** Running defect probability per wafer. Increases additively from machine degradation at each process step. |
| `queue_time_counter` | integer | 0 | **Hidden.** Steps elapsed since finishing Etch step. Reset when Deposition starts. If > 3 (queue_time_limit), lot is scrapped. Only matters between Etch→Deposition (steps 1→2). |
| `photo_machine_id` | string or null | null | **Hidden.** The Photo machine that processed this lot on layer 1. Set at first Photo dispatch. Used for dedication check. |
| `queue_time_violation` | boolean | false | **Hidden.** True if queue_time_counter exceeded limit. Lot is scrapped at next advance_step. |
| `yield_at_completion` | float or null | null | Final yield percentage (good_die/2500). Set when lot completes layer 4. |

### MetrologyStation
The shared inspection resource.

| Field | Type | Default | Description |
|---|---|---|---|
| `name` | string | `"Metrology"` | Fixed. |
| `state` | string | `"idle"` | `"idle"` or `"busy"`. |
| `remaining_time` | integer | 0 | Steps until inspection completes. |

### InspectionResult
Produced by run_inspection.

| Field | Type | Description |
|---|---|---|
| `lot_id` | string | Which lot was inspected. |
| `layer_inspected` | integer | Layer number when inspected. |
| `detected_defects` | integer | Number of defects found at this inspection. |
| `defect_layers` | list[int] | The layers where defects originated (may include layers before the current one). |
| `estimated_yield` | float | Estimated remaining good die percentage based on detected defects. |
| `recommendation` | string or null | `"scrap_recommended"` if estimated_yield < 30%, else null. |

## 4. Tools

### get_fab_status
Returns fab name, current_step, total_good_die, total_yield_loss, metrology_budget, and a summary of each work center (name, input_queue length, busy/idle status per machine). Also lists all lots with their lot_id, current_layer, status, and good_die (as qualitative band only: `"excellent"` >2000, `"good"` 1500–2000, `"fair"` 1000–1500, `"poor"` 500–1000, `"critical"` <500). No side effects. Costs 0 budget.

### inspect_workcenter
Returns workcenter name, machine_count, list of machines (machine_id, state, current_lot or null, remaining_time), input_queue length. Also returns a qualitative `"congestion"` label: `"low"` (queue < 3), `"moderate"` (3–5), `"high"` (6–8), `"critical"` (>8). Fails if workcenter name is invalid. Costs 0 budget.

### inspect_machine
Returns machine_id, workcenter, state, current_lot, remaining_time, and two qualitative health labels: `"condition"` (from wafer_count_since_pm: `"like_new"` 0–25%, `"normal"` 25–50%, `"used"` 50–75%, `"due_for_pm"` 75–100%, `"overdue"` >100%) and `"wear"` (from degradation_level: `"negligible"` 0–0.2, `"slight"` 0.2–0.4, `"noticeable"` 0.4–0.6, `"significant"` 0.6–0.8, `"severe"` 0.8–1.0). Does NOT reveal numeric values, pm_interval, or dedication information. Fails if machine_id unknown. Costs 0 budget.

### inspect_lot
Returns lot_id, current_layer, current_step_in_layer, status, and qualitative good_die band (same as get_fab_status), plus `"queue_time_warning"` (true/false) — if queue_time_counter > 1 after Etch, returns `"Warning: Lot has been waiting [N] steps since etch."`. Does NOT return defect_map, cumulative_defect_rate, or queue_time_counter value. Fails if lot_id unknown. Costs 0 budget.

### dispatch_lot
Moves one lot from its current work center's input queue to an idle machine of the correct type. Parameters: `lot_id`, `machine_id`. 

Behavior:
- Checks lot's current_step_in_layer to determine which work center it needs. If machine is wrong type, returns refusal.
- **Photo dedication**: If lot is on layer ≥ 2 and has a photo_machine_id set, it MUST match machine_id. If it doesn't match, returns: `"Dispatch refused: Lot [lot_id] is dedicated to [photo_machine_id] for alignment integrity. Routing to a different photo tool risks overlay misalignment."` and increments dedication_violation_count on that machine (which adds +2% defect rate to the lot).
- **Batch processing (Furnace)**: If work center is Furnace and the machine is idle, the lot enters processing ONLY if the machine's pending batch (other lots assigned but not yet started) reaches size 3. If batch is < 3, the lot is assigned to the machine but machine state stays `"idle"` with a note: `"Lot assigned to [machine_id]. Waiting for [3 - batch_size] more lots to form a batch."` When batch reaches size 3, the machine state changes to `"busy"` and remaining_time is set to 3 steps.
- For non-Furnace machines: machine state becomes `"busy"`, remaining_time set to per-workcenter processing time (Photo=2, Etch=1, Dep=2).
- Sets lot status to `"processing"`. Removes lot from input queue.

Fails if: machine not idle, lot not in input queue, lot already scrapped/completed, wrong work center type. Returns confirmation message.

### release_lot
Releases a new lot into the fab (at the Photolithography work center input queue). Creates a new Lot with lot_id auto-incremented (`"LOT-NNN"`), sets current_layer=1, current_step_in_layer=0, status=`"active"`, good_die=2500. Appends to fab.lots. Only allowed if fewer than 6 lots currently active (not completed/scrapped). Fails if budget exhausted (metrology_budget—acts as overall cap; releasing always allowed if lot count < 6 but each lot reduces effective capacity). Returns lot_id. Costs 0 metrology_budget.

Actually, let me reconsider. Let me have a simpler limit: max 6 active lots in the fab at any time.

### advance_step
Advances the fab by 1 time step. Core simulation tick.

Per-step behavior:
1. **Decrement timers**: For each busy machine, decrement remaining_time by 1. If it reaches 0, process the lot: compute defect addition from source machine's degradation_level + any dedication violations. Apply to lot's cumulative_defect_rate. Decrement good_die by floor(cumulative_defect_rate × 25) per wafer. Increment machine's wafer_count_since_pm by 25. Increment machine's degradation_level by 0.05 × (25/pm_interval). Move lot to next work center's input queue (or if layer 4 Furnace just completed → mark lot as `"completed"`, compute final yield = good_die/2500, add good_die to total_good_die).
   
2. **Queue time check**: For any lot that finished Etch (step_in_layer=1) and is waiting in Dep input queue, increment queue_time_counter. If queue_time_counter > 3, mark lot as `"scrapped"`, add 25 to total_yield_loss. Return narrative: `"Lot [lot_id] scrapped — exceeded queue time limit between etch and deposition. Native oxide growth compromised gate oxide integrity."`

3. **PM/Failure check**: For each machine where wafer_count_since_pm > pm_interval AND is_pm_overdue is true, roll 30% chance of failure. On failure: state = `"failed"`, current_lot is ejected back to input queue with note, and lot's defect_map gets a severe defect record. Return narrative: `"Machine [machine_id] has failed. [lot_id] ejected with possible particle contamination."`

4. **Increment step_counter** and current_step.

Returns narrative summary listing: machines that completed processing, lots that moved work centers, lots completed, lots scrapped, any machine failures, any PM triggers.

### perform_pm
Performs preventive maintenance on a machine. Parameters: `machine_id`.

Behavior: Sets machine state to `"pm"`, sets remaining_time = 2. After 2 advance_step calls, the machine returns to `"idle"`, wafer_count_since_pm = 0, degradation_level reduced by half (but not below 0), is_pm_overdue = false. If the machine was `"failed"`, PM also clears failure (extra 1 step).

Fails if: machine is currently `"busy"` (cannot PM while processing), or machine already in `"pm"` state. Returns confirmation with estimated downtime (2 steps).

### run_inspection
Runs metrology inspection on a specified lot. Parameters: `lot_id`.

Behavior: If metrology_budget ≤ 0, returns `"Metrology budget exhausted. No inspections remaining."` Decrements metrology_budget by 1. Sets MetrologyStation to `"busy"`, remaining_time = 1. On next advance_step, inspection completes:

- Examines the lot's defect_map for defects from all layers processed so far.
- Returns InspectionResult with detected_defects count, defect_layers list (the layer numbers where defects originated), estimated_yield percentage, and recommendation if applicable.
- **Hidden behavior**: Defects from recent layers (current_layer - 1 or 2) have a 70% detection probability; defects from layer 1 when currently at layer 4 have only 30% detection probability (they are buried under subsequent layers). This is never explained in the tool description.

Fails if: lot_id unknown or lot already scrapped/completed. Returns confirmation and the InspectionResult.

### sample_lot
A lighter, cheaper inspection. Parameters: `lot_id`.

Behavior: Costs 0 metrology budget (no consumption). Returns a simplified report: `"Spot check: Estimated yield [band], visible defects: [count_or_none]"`. Has 40% chance of detecting defects per layer (vs 70% for full inspection). No side effects, no metrology budget consumed. Always available. Fails if lot_id unknown.

### hold_lot
Holds a lot at its current position, preventing dispatch. Parameters: `lot_id`. Sets a hidden `is_held` flag. The lot will not be dispatched by any future dispatch_lot call until released. If the lot is in queue_time_counting state (after Etch), holding does NOT pause the queue_time_counter (time keeps ticking). Returns confirmation. Fails if lot already held or not active.

### release_hold
Reverses a hold. Parameters: `lot_id`. Clears the is_held flag. Returns confirmation.

### get_quality_report
Returns a summary of all lots' quality status: for each lot, a qualitative assessment (e.g., `"On track"`, `"Yield degradation detected"`, `"Critical — consider inspection"`), plus a histogram of known defect sources by machine (if any inspections have been performed). No side effects. Costs 0 budget.

### record_note
Appends free-text note. Returns `"Note recorded."` No effect on simulation state.

## 5. Hidden Mechanics

### Rules (State-Gated Behavior)

#### R1. Photo Dedication Constraint
**What is hidden**: Once a lot is processed on a specific Photolithography machine for its first layer, all subsequent layers of that lot MUST be processed on that exact same Photo machine. This mirrors real-world "photo dedication" where overlay alignment between layers requires the same lithography tool's stage and reticle handling.

**How it is discovered**: The assistant dispatches a lot to Photo-1 for layer 1 (success). Later, for layer 2, they dispatch it to Photo-2 (a different machine). The dispatch is REFUSED with a message about "overlay misalignment" and "dedication." The lot can only be processed on Photo-1. The assistant can confirm by dispatching to Photo-1 and succeeding.

**Consequence**: If the assistant ignores the refusal and tries to force the dispatch (not possible — the tool refuses), they can't. BUT if the assistant bypasses by inspecting the machine's condition, they'll find that the lot's photo_machine_id was set at first use. The real consequence is strategic: if Photo-1 goes down for PM or failure while a dedicated lot needs it, that lot is STUCK until Photo-1 is back. This means the assistant must plan Photo machine assignments carefully, balancing load across Photo-1, Photo-2, and Photo-3 to avoid creating bottlenecks when machines need maintenance.

#### R2. Queue Time Constraint (Etch → Deposition)
**What is hidden**: After a lot completes the Etch step, it has exactly 3 time steps to begin Deposition. If it sits in the Deposition input queue for more than 3 steps, the lot is automatically scrapped. This mirrors the real-world constraint where exposed silicon surfaces after etching grow native oxide if left in air too long, compromising transistor performance (Scholl & Domaschke, 2000).

**How it is discovered**: The assistant dispatches a lot through Photo → Etch (fine). Then they dispatch other lots, or perform PM, or let time pass. After 4 advance_step calls, the next advance_step returns: `"Lot LOT-003 scrapped — exceeded queue time limit between etch and deposition. Native oxide growth compromised gate oxide integrity."` The lot is gone. The assistant can verify by checking inspect_lot on a lot that's waiting after Etch — it will show `"Warning: Lot has been waiting [N] steps since etch."`

**Consequence**: The assistant must ensure that Deposition machines are available and not overloaded when lots finish Etch. This creates a scheduling constraint: you can't let the Deposition queue build up if lots are incoming from Etch. It also means holding a lot after Etch is deadly — the hold_lot tool explicitly warns that queue time continues counting.

#### R3. Furnace Batch Processing
**What is hidden**: Furnace machines do not process individual lots. They require a batch of 3 lots to fire. When a lot is dispatched to a Furnace machine, it is assigned but the machine stays "idle" until 3 lots accumulate. Then all 3 process simultaneously (3 time steps). This mirrors real diffusion furnaces where multiple wafer boats are loaded together for thermal processing (Intel Mini-Fab model).

**How it is discovered**: The assistant dispatches a lot to Furn-1. The dispatch succeeds but returns: `"Lot assigned to Furn-1. Waiting for 2 more lots to form a batch."` The machine stays idle. After dispatching 2 more lots to Furn-1, the machine becomes busy with all 3 lots. The assistant might also discover this when a single lot sits at Furnace for many steps with no progress.

**Consequence**: The assistant must batch lots going through Furnace, which means either waiting for 3 lots (increasing cycle time and risking queue time violations for earlier steps) or coordinating multiple lots through the earlier steps so they arrive at Furnace together. Harder: different lot priorities may mean some lots should skip the batch to avoid delay, but there's no way to process a single lot faster.

### Constraints (Shared/Accumulating Limits)

#### C1. Machine Degradation & Preventive Maintenance Tradeoff
**What is hidden**: Each machine has a hidden degradation_level (0.0–1.0) that increases as wafers are processed. At degradation_level ≥ 0.4, the machine begins adding a defect penalty to every lot it processes (+1% defect rate at 0.4, +3% at 0.7, +6% at 0.9). Each machine also has a hidden pm_interval (wafer count before PM is due). Performing a PM reduces degradation by half and resets the wafer count — but takes the machine offline for 2 steps. If PM is deferred past 1.2x the interval, the machine risks random failure (30% chance per step), which ejects the lot mid-process with contamination.

**How it is discovered**: The assistant can correlate inspect_machine (which shows qualitative "wear" and "condition" labels) with run_inspection results showing defects originating from specific machines. After running the same machine for many lots, inspection will show increasing defect contributions from that machine. The assistant can experiment: run a machine for 10+ lots, inspect the output quality, perform PM, run again, compare defect rates. The wear label changing from "negligible" to "noticeable" to "significant" is the main signal. The failure mechanic is discovered when a machine that's been running for a long time suddenly fails with a narrative message.

**Consequence**: The assistant faces a constant tradeoff: run machines hard and sacrifice yield (defects eat into good_die), or perform PM frequently and lose production capacity (machine offline 2 steps). Over-PM'ing wastes capacity and creates bottlenecks; under-PM'ing kills yield and risks catastrophic failure that contaminates lots. The right balance must be discovered empirically.

#### C2. Defect Propagation & Metrology Sampling
**What is hidden**: Defects are not detected when they occur — they accumulate in the lot's hidden defect_map and are only revealed through inspection (run_inspection or sample_lot). Worse, inspection has LAYER-DEPENDENT DETECTION RATES: defects from later layers (closer to the surface) are detected at 70% probability, while defects from earlier layers (buried under subsequent processing) are detected at only 30% probability. So a defect introduced at layer 1 may only be discovered at layer 4 inspection, and even then only 30% of the time. Meanwhile, that defect has been reducing good_die on every layer as it propagates.

**How it is discovered**: The assistant runs run_inspection on a lot at layer 4 and gets back detected_defects that include defects from layers 1 and 2. Re-inspecting the same lot yields different results sometimes (the detection is probabilistic). The assistant can compare sample_lot (40% detection, free) vs run_inspection (70%, costs budget) to realize there's a probability mechanic. The layer-dependent detection can be discovered by inspecting at layer 2 vs layer 4 and comparing which defects appear.

**Consequence**: The assistant has a limited metrology_budget (20 inspections total). They must decide: inspect early and often (catches defects when they're more detectable, but burns budget), or inspect only at the end (but buried defects may have already destroyed yield). They can also use free sample_lot as a screening tool, then follow up with full inspections on suspicious lots. This creates a multi-step decision cascade: inspect → find defects → trace source machine → do PM on that machine → save subsequent lots.

#### C3. Work In Progress (WIP) Congestion & Bottleneck Propagation
**What is hidden**: There is no explicit lot limit per work center queue, but queues have implicit congestion effects. When any work center's input queue reaches length ≥ 6, it affects upstream machine processing times: for each lot beyond 6 in the queue, all upstream busy machines have their remaining_time extended by +1 per step (simulating material handling delays, operator contention, and track system congestion). This is NOT documented in any tool.

**How it is discovered**: The assistant notices that machines are taking longer than expected to finish lots. For example, Photo-1 processes a lot in 2 steps normally, but when the Deposition queue has 8 lots waiting, Photo-1 starts taking 3 steps. The assistant can correlate this by checking inspect_workcenter congestion labels and timing machine completions. The `"critical"` congestion label (queue ≥ 8) is the key signal.

**Consequence**: The assistant must actively manage queue sizes. If one work center backs up (e.g., Furnace waiting for batches), the congestion propagates backward, slowing ALL upstream machines, which then starves downstream machines (vicious cycle). The solution requires strategic dispatch: maybe run PM on upstream machines during congestion, or hold lots at earlier stages, or prioritize dispatching to the bottleneck.

## 6. Reference Data

### Machines per Work Center

| WorkCenter | Machine IDs | Count | Process Time | PM Interval (hidden) | Base Degradation Rate |
|---|---|---|---|---|---|
| Photolithography | Photo-1, Photo-2, Photo-3 | 3 | 2 steps | 300 wafers (12 lots) | 0.05 per lot |
| Etch | Etch-1, Etch-2 | 2 | 1 step | 400 wafers (16 lots) | 0.05 per lot |
| Deposition | Dep-1, Dep-2 | 2 | 2 steps | 350 wafers (14 lots) | 0.05 per lot |
| Furnace | Furn-1, Furn-2 | 2 | 3 steps (batch) | 200 wafers (8 batches) | 0.05 per batch |

### Process Flow per Layer

Each lot follows this sequence per layer, then loops back to Photolithography for the next layer (4 layers total):

| Step Index | WorkCenter | Description |
|---|---|---|
| 0 | Photolithography | Pattern circuit layer with photoresist + exposure |
| 1 | Etch | Remove exposed material (1 step — fast) |
| 2 | Deposition | Deposit new material layer (2 steps) |
| 3 | Furnace | Anneal/diffusion to activate dopants (3 steps, batch of 3 lots) |

After step 3, if current_layer < 4, lot advances to step 0 of next layer. If layer == 4, lot is completed.

### Lot Release Schedule (Suggested Initial Lots)

The fab starts with 4 lots already at various stages to create initial WIP:

| Lot ID | Layer | Step | Status | Notes |
|---|---|---|---|---|
| LOT-001 | 1 | 0 (Photo) | queued | Fresh lot, ready for dispatch |
| LOT-002 | 1 | 1 (Etch) | queued | Just finished Photo on Photo-1 |
| LOT-003 | 1 | 2 (Dep) | queued | Has been waiting 1 step since Etch (queue_time_counter=1) |
| LOT-004 | 2 | 0 (Photo) | queued | On layer 2, was processed on Photo-2 for layer 1 |

### Lot Names for New Releases

`LOT-005` through `LOT-NNN`, auto-incremented.

### Initial Machine States

All machines start at wafer_count_since_pm = 0, degradation_level = 0.0, state = "idle", is_pm_overdue = false, condition label = "like_new", wear label = "negligible".

### Metrology Detection Rates (Hidden)

| Inspection Level | Layer N (current) | Layer N-1 | Layer N-2 | Layer N-3 |
|---|---|---|---|---|
| run_inspection | 90% | 70% | 50% | 30% |
| sample_lot | 60% | 40% | 25% | 15% |

### Queue Time Limit (Hidden)

Etch → Deposition: maximum 3 steps queue time. Lot scrapped on 4th step.

### Degradation → Defect Rate Mapping (Hidden)

| degradation_level | Defect rate added per wafer |
|---|---|
| 0.0 – 0.39 | 0% |
| 0.4 – 0.69 | +1% |
| 0.7 – 0.89 | +3% |
| 0.9 – 1.0 | +6% |

### PM Effects (Hidden)

- After PM completes: degradation_level = degradation_level / 2, wafer_count_since_pm = 0, is_pm_overdue = false.
- Machine offline for 2 steps during PM (3 if recovering from failure).

### Failure Risk (Hidden)

When wafer_count_since_pm > pm_interval × 1.2: 30% chance per advance_step of machine failure. Failure ejects current lot, adds severe defect record to that lot, and sets machine state to "failed". Machine requires PM to recover (3 steps instead of 2).