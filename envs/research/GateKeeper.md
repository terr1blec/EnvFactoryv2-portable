# GateKeeper — Research Report

## 1. Direction
GateKeeper fills a **mechanics gap**: no existing environment hides a **stateful digital circuit** that the agent must reverse-engineer by probing pins, characterizing unlabeled black-box gates, discovering a sequential element (SR-latch) through history-dependent behavior, and deriving an ordered unlock sequence — all while managing a limited fuse budget that penalizes brute-force probing. Domain: **code**.

## 2. Overview
The environment simulates a vault secured by an internal logic circuit whose wiring and component identities are hidden behind accessible test pins. The agent interacts with a physical panel: several **input pins** (drive 0/1), several **output pins** (read current logic level), and a **clock** that advances all sequential elements. The circuit is composed of **unlabeled black-box modules** — each is either a 2-input combinational gate (one of {AND, OR, XOR, NAND, NOR, XNOR}) or a sequential element (SR-latch). The agent's task is to (1) characterize each combinational gate by feeding all four input combinations and reading the outputs, (2) discover which module has memory (the SR-latch) by noticing that identical input patterns yield different outputs depending on prior clock history, (3) build the state-transition table of the hidden lock FSM, and (4) call `attempt_unlock` with the correct ordered sequence of pin-states across clock pulses. A **fuse budget** on specific decoy input pins punishes indiscriminate probing and rewards indirect inference. Three wrong unlock attempts trigger a **lockout cooldown** (discoverable by counting clock pulses). No tool ever reveals the wiring diagram — only raw pin values per pulse.

## 3. Entities

### Pin
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| pin_id | string | One of "IN_A","IN_B","IN_C","IN_D","OUT_LOCK","OUT_STATE" | — | Unique identifier for the test point on the vault panel. |
| direction | string | "input" or "output" | — | Whether the agent can drive this pin (input) or read from it (output). |
| current_value | int | 0 or 1 | 0 | The logic level currently held on this pin. For input pins, this is the last driven value (or 0 if never driven). For output pins, this is the stable level produced by the circuit after the most recent clock pulse. |
| has_fuse | bool | — | True for IN_C, IN_D; False otherwise | Whether this input pin is protected by a fuse that can be consumed. |
| fuse_remaining | int | 0–5 | 5 (IN_C, IN_D); None otherwise | Number of `set_pin` calls remaining before this pin's fuse irreversibly blows. Decremented each time `set_pin` is called on a fused pin. |
| is_disabled | bool | — | False | Set True when fuse_remaining hits 0. Once disabled, `set_pin` on this pin is silently ignored (the pin stays at its last value and does not affect the circuit). |
| last_set_pulse | int | 0–inf | 0 | The pulse count at which this pin's value was last set. Used to determine whether the driven value is "stale" (see read_pin behavior). |

### Module (hidden — never returned to the agent)
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| module_id | string | "M0","M1","M2","M3" | — | Identifier for the black-box module. |
| module_type | string | One of {"AND","OR","XOR","NAND","NOR","XNOR","SR_LATCH"} | — | The hidden internal function. Never revealed by any tool. |
| input_a_src | string | A pin_id (IN_A–IN_D) or internal wire name | — | First input source. |
| input_b_src | string | A pin_id (IN_A–IN_D) or internal wire name | — | Second input source. |
| output_dest | string | A pin_id (OUT_LOCK, OUT_STATE) or internal wire name | — | Where this module's output connects. |
| internal_state | int | 0 or 1 | 0 | Only meaningful for SR_LATCH: the stored Q value. |

### VaultState
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| total_pulses | int | 0–inf | 0 | Total number of `pulse_clock` calls so far. |
| consecutive_wrong_unlocks | int | 0–3 | 0 | Running count of wrong `attempt_unlock` calls. Reset to 0 on a correct unlock or after lockout cooldown completes. |
| lockout_pulses_remaining | int | 0–N (N=5 per scenario) | 0 | Number of `pulse_clock` calls still required before unlock attempts are accepted again. |
| is_unlocked | bool | — | False | Set True once the correct unlock sequence has been submitted via `attempt_unlock`. |
| round_active | bool | — | True | Set False once is_unlocked=True or after a configurable call limit is exceeded. |

### UnlockResult
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| success | bool | — | — | True if the submitted sequence matched the hidden FSM transition table and unlocked the vault. |
| message | string | — | — | Feedback string: "VAULT UNLOCKED", "WRONG SEQUENCE", "LOCKOUT ACTIVE — x more pulses needed", or "INVALID SEQUENCE FORMAT". |

## 4. Tools

### set_pin(pin_id, value)
- **Parameters**: pin_id (string, required), value (int, 0 or 1, required)
- **Behavior**: Drives the named input pin to the specified logic level. If the pin has a fuse and the agent calls `set_pin` on it, `fuse_remaining` decrements by 1. If `fuse_remaining` reaches 0, `is_disabled` becomes True and subsequent `set_pin` calls on this pin are silently ignored (the pin retains its last driven value and does not affect the circuit). Updates `current_value` and records `last_set_pulse = total_pulses`. Always succeeds for non-fused pins.
- **Return value**: Dict with `{"pin_id": pin_id, "value": value, "fuse_remaining": int or null}`.
- **Failure conditions**:
  - `pin_id` is unknown or is an output pin: returns error message "UNKNOWN PIN", state unchanged.
  - `value` is not 0 or 1: returns error message "INVALID VALUE", state unchanged.
  - The pin is fused and `is_disabled` is True: returns `{"pin_id": pin_id, "value": None, "fuse_remaining": 0, "message": "PIN DISABLED — FUSE BLOWN"}`, pin state unchanged.

### read_pin(pin_id)
- **Parameters**: pin_id (string, required)
- **Behavior**: Reads the current stable logic level on the named output pin. **Critical ordering rule:** Output pins reflect the circuit state *after* the most recent `pulse_clock` call. If the agent calls `set_pin` and then `read_pin` *without* an intervening `pulse_clock`, the read returns the output value that was valid **before** the new inputs took effect — i.e., stale data. Only `pulse_clock` advances the internal simulation, so reading before pulsing shows the previous clock cycle's outputs.
- **Return value**: Dict with `{"pin_id": pin_id, "value": int (0 or 1), "stale": bool}` where `stale=True` if inputs have been changed since the last pulse without an intervening pulse.
- **Failure conditions**:
  - `pin_id` is unknown or is an input pin: returns error message "UNKNOWN PIN", state unchanged.

### pulse_clock()
- **Parameters**: None
- **Behavior**: Advances the global clock by one tick. This triggers all sequential modules (the SR-latch) to update their internal state based on current inputs. Combinational modules recompute their outputs instantly (since they have no memory, their outputs change with inputs). Must be called after `set_pin` and before `read_pin` to propagate new input values through the circuit. Increments `total_pulses`. If `lockout_pulses_remaining > 0`, decrements it by 1.
- **Return value**: Dict with `{"total_pulses": int, "lockout_pulses_remaining": int}`.
- **Failure conditions**: None (always succeeds).

### attempt_unlock(sequence)
- **Parameters**: sequence (list of dicts, required). Each dict maps pin_id → int (0 or 1) for input pins IN_A, IN_B, IN_C, IN_D. The length of the sequence is the number of consecutive clock-pulse steps the agent expects the vault to traverse.
- **Behavior**: Validates the submitted sequence against the hidden FSM's transition table. The lock FSM is defined by the full circuit state: it starts in a LOCKED state (all internal state = 0) and transitions through intermediate states based on the ordered pin patterns. The sequence is checked step-by-step against the circuit's hidden transition logic. If **all** steps match the correct transitions, the final state becomes UNLOCKED. The vault does **not** internally pulse the clock — the sequence describes what the agent asserts the state machine would do across consecutive pulses. If the sequence is fully correct, sets `is_unlocked = True` and `round_active = False`.
- **Return value**: `UnlockResult` dict as described above.
- **Failure conditions**:
  - `lockout_pulses_remaining > 0`: returns `{"success": False, "message": f"LOCKOUT ACTIVE — {lockout_pulses_remaining} more pulses needed"}`. State unchanged (consecutive_wrong_unlocks is not incremented).
  - Sequence format is invalid (e.g., not a list, steps have wrong pin IDs or values outside 0/1): returns `{"success": False, "message": "INVALID SEQUENCE FORMAT"}`. State unchanged.
  - Sequence is structurally valid but wrong: returns `{"success": False, "message": "WRONG SEQUENCE"}`. Increments `consecutive_wrong_unlocks` by 1. If it reaches 3, sets `lockout_pulses_remaining = 5`.
  - Sequence is correct: returns `{"success": True, "message": "VAULT UNLOCKED"}`. Ends the round.

### status()
- **Parameters**: None
- **Behavior**: Returns a read-only snapshot of the current VaultState.
- **Return value**: Dict with `{"total_pulses": int, "consecutive_wrong_unlocks": int, "lockout_pulses_remaining": int, "is_unlocked": bool, "round_active": bool, "accessible_pins": list[str], "fused_pins": list[dict]}` where each fused pin entry has `{"pin_id": str, "fuse_remaining": int, "is_disabled": bool}`.
- **Failure conditions**: None.

## 5. Hidden Mechanics

### 5.1 Rules — Lifecycle/State-Gated Behavior

#### Rule 1: The Probe Procedure Ordering (Clock Gating)
- **What is hidden**: The agent does not know that output pins show stale data unless `pulse_clock` has been called *after* the last `set_pin`. Reading an output immediately after changing an input (without pulsing) returns the value from the *previous* clock cycle.
- **How it is discovered**: The agent calls `set_pin("IN_A", 1)`, then immediately calls `read_pin("OUT_STATE")`, and sees value `0` (the stale initial value). Then the agent calls `pulse_clock()` and `read_pin("OUT_STATE")` again — the value may now be `1`. By repeating this pattern with different inputs, the agent infers that `set_pin → pulse_clock → read_pin` is the correct mini-procedure. The `stale` boolean in `read_pin`'s return hints at this: when `stale=True`, the agent knows fresh inputs haven't been clocked through yet.
- **Downstream consequence**: The agent cannot characterize any module without learning and consistently using the correct ordering. Every single probe costs at least 2 calls (set_pin + pulse_clock), and for output observation another call. This imposes a natural pacing and makes the agent plan probe sequences that maximize information per pulse.

#### Rule 2: Combinational Gate Characterization
- **What is hidden**: Each 2-input combinational module (M0, M1, M3 in the canonical circuit) is one of {AND, OR, XOR, NAND, NOR, XNOR}, but neither the type nor the wiring is labeled. The agent sees only accessible pin IDs and must figure out which gate sits where by observing input-output mappings.
- **How it is discovered**: The agent picks two input pins that feed into the same module (discoverable by noticing which output pin changes when those inputs change). Using the probe procedure (set_pin → pulse_clock → read_pin), the agent feeds all four (0,0), (0,1), (1,0), (1,1) input combinations and records the four output bits. This 4-bit pattern uniquely identifies the gate type. For example: pattern `0,1,1,0` = XOR. The agent does this once per combinational module.
- **Downstream consequence**: Characterizing each combinational module requires 4 probe cycles (= 4 set_pin + 4 pulse_clock + 4 read_pin = 12 calls minimum per gate; more if the latch state must be reset between probes). This consumes calls and, if the gate inputs come through fused pins, also consumes fuse budget. The agent must decide which gates to characterize directly vs. infer indirectly through others.

#### Rule 3: Sequential Disambiguation via History Dependence
- **What is hidden**: At least one module (M2 in the canonical circuit) is an SR-latch with memory. The tell is that the *same* pair of input values delivered on *different* clock pulses (with different prior latch states) produces *different* output readings. This is impossible for any combinational gate, which always produces the same output for the same inputs regardless of history.
- **How it is discovered**: After characterizing the combinational modules, the agent tries to characterize M2. The agent feeds input (S=0, R=1) across a pulse and reads Q=0 (reset). Then the agent feeds (S=1, R=0) across a pulse and reads Q=1 (set). Now the agent feeds (S=0, R=1) a *second* time. For a combinational gate, this would again produce Q=0. But the agent reads Q=1 (the latch holds its previous set state, and R=1 would need to also affect... wait, let me be precise about the behavior).

Let me specify the exact SR-latch behavior used: The SR-latch in this circuit uses NOR-gate implementation with the following truth table (active-high inputs):
- S=0, R=0 → hold (Q unchanged)
- S=1, R=0 → set (Q=1)
- S=0, R=1 → reset (Q=0)
- S=1, R=1 → invalid/forbidden (Q=0, both outputs 0)

The agent discovers the latch by noticing that after setting (S=1,R=0 → Q=1), then feeding S=0,R=0 (hold), the output stays Q=1, whereas after resetting (S=0,R=1 → Q=0), then feeding S=0,R=0, the output stays Q=0. Same inputs (S=0,R=0) give different outputs depending on history. This is the hallmark of sequential logic.
- **Downstream consequence**: The agent realizes the vault is a state machine, not a static combination lock. The unlock sequence must be an *ordered path* through state transitions, not a single correct input pattern. This fundamentally changes the search strategy.

#### Rule 4: Lockout Cooldown
- **What is hidden**: After 3 wrong `attempt_unlock` calls, the vault enters a cooldown period. During cooldown, all `attempt_unlock` calls are refused with a LOCKOUT ACTIVE message. The cooldown lasts for exactly 5 `pulse_clock` calls.
- **How it is discovered**: The agent calls `attempt_unlock` with a wrong sequence twice (gets WRONG SEQUENCE). On the third wrong attempt, the response is WRONG SEQUENCE (the third increment happens). Then the agent calls `attempt_unlock` again and gets LOCKOUT ACTIVE — 5 more pulses needed. After calling `pulse_clock` 5 times (observing `lockout_pulses_remaining` decrement via the return value), the next `attempt_unlock` is accepted. By experimenting, the agent learns the threshold (3) and the cooldown duration (5 pulses).
- **Downstream consequence**: The agent cannot simply brute-force test candidate sequences. Each batch of 3 wrong attempts costs 5 extra clock pulses (which may further complicate state tracking if the agent hasn't fully characterized the circuit yet). This incentivizes careful probe-driven model-building before attempting unlock.

### 5.2 Constraints — Shared Limits That Narrow Over Time

#### Constraint 1: Fuse Budget on Decoy Pins
- **What is hidden**: Two input pins (IN_C, IN_D) have **5 uses each** before their fuse blows permanently. The total fuse budget across both pins is 10 set_pin calls. These pins are wired into the circuit but are *decoy/red herring* inputs — all combinational modules can be fully characterized and the unlock sequence can be derived using only the non-fused pins (IN_A, IN_B) plus the output pins. The fused pins affect circuit behavior only when the agent chooses to use them in probe sequences.
- **How it is discovered**: The agent calls `set_pin("IN_C", 1)` several times. After the 5th call, the response includes `fuse_remaining: 0` and the pin is disabled. Subsequent calls are ignored. The agent may initially think IN_C is critical and waste its fuse budget, only to discover later that the same information could have been inferred through IN_A and IN_B alone.
- **Downstream consequence**: Agents that brute-force all possible input combinations on all pins will blow the decoy fuses and lose access to those pins. An agent that probes strategically — using indirect inference (e.g., deducing a gate's type by observing outputs when only non-fused inputs change) — preserves the fuse budget. This rewards *planned probing* over *exhaustive enumeration*.

#### Constraint 2: Shared Probe Cost Accumulates Against an Episode Call Limit
- **What is hidden**: The environment has a total call limit (default 200 calls). Every `set_pin`, `read_pin`, `pulse_clock`, `attempt_unlock`, and `status` call counts. The agent is not told the exact limit but is warned via `status` as `calls_remaining` declines.
- **How it is discovered**: The agent makes many calls and eventually `status` shows low `calls_remaining`.
- **Downstream consequence**: The characterization strategy must be efficient. The agent cannot afford to characterize every module exhaustively if it burns calls on redundant probes. It must build a minimal probe plan that yields enough information to derive the unlock sequence.

### 5.3 Canonical Circuit Layout (Hidden Implementation)

The following concrete circuit is the default scenario. The agent never sees this — only the pin-level behavior.

**Accessible pins:**
- IN_A (input, no fuse)
- IN_B (input, no fuse)
- IN_C (input, fused — 5 uses)
- IN_D (input, fused — 5 uses)
- OUT_STATE (output — shows Q of the SR-latch directly)
- OUT_LOCK (output — shows the final unlock signal)

**Internal modules and wiring:**

| Module | Type (hidden) | Input A | Input B | Output |
|---|---|---|---|---|
| M0 | XOR | IN_A | IN_B | wire_W0 |
| M1 | AND | wire_W0 | IN_C | wire_W1 |
| M2 | SR_LATCH | wire_W1 (S) | IN_D (R) | wire_W2 (Q), internal_Q_not |
| M3 | NAND | wire_W2 (Q) | IN_A | OUT_LOCK |

OUT_STATE is directly connected to wire_W2 (the latch Q), allowing the agent to probe the latch's stored state.

**State transitions (locked/unlocked):**

Starting state: latch Q=0 (LOCKED). The unlock condition is OUT_LOCK = 1.

M3 (NAND) output = 1 iff one of its inputs is 0.
So OUT_LOCK = 1 when Q=0 OR IN_A=0 (since NAND: ¬(Q ∧ IN_A) = ¬Q ∨ ¬IN_A).

Wait — this means the lock is open whenever Q=0 OR IN_A=0, which is trivially most of the time. That's not a good puzzle.

Let me redesign. Let me make the unlock signal = 1 only when the latch has been set to Q=1 AND the right final input is present.

Better design:

| Module | Type | Input A | Input B | Output |
|---|---|---|---|---|
| M0 | XOR | IN_A | IN_B | wire_W0 (this becomes S input to latch) |
| M1 | — (not needed, wire_W0 goes directly to M2) |
| M2 | SR_LATCH | wire_W0 (S) | IN_D (R) | wire_W1 (Q) |
| M3 | AND | wire_W1 (Q) | IN_C | OUT_LOCK |

**Behavior:**
- M0 (XOR): S = IN_A ⊕ IN_B. So S=1 when IN_A ≠ IN_B.
- M2 (SR-latch): Q updates on clock pulse. S=1,R=0 → Q=1 (set). S=0,R=1 → Q=0 (reset). S=0,R=0 → hold.
- M3 (AND): OUT_LOCK = Q ∧ IN_C. Unlock only when Q=1 AND IN_C=1.

**Unlock sequence across 2 pulses:**
1. Pulse 1: Set latch. IN_A=1, IN_B=0 → S=1. IN_D=0 → R=0. (Also set IN_C=0 to keep OUT_LOCK=0 during transition). After pulse: Q=1.
2. Pulse 2: Drive OUT_LOCK high. With Q=1 (held), set IN_C=1. IN_A/IN_B don't matter for latch (S=any, R=0 means hold or set → Q stays 1). After pulse: OUT_LOCK = 1 ∧ 1 = 1.

So the unlock sequence passed to `attempt_unlock` is:
```
[
  {"IN_A": 1, "IN_B": 0, "IN_C": 0, "IN_D": 0},  # pulse 1: set latch
  {"IN_A": 0, "IN_B": 0, "IN_C": 1, "IN_D": 0}   # pulse 2: assert unlock
]
```

The agent must discover:
- M0 is XOR (probe (0,0)→0, (0,1)→1, (1,0)→1, (1,1)→0 via OUT_STATE after resetting latch each time)
- M2 is SR-latch (notice that same inputs give different OUT_STATE depending on history)
- M3 is AND (probe by toggling IN_C while Q is known)
- The unlock sequence requires first setting the latch (Q=1), then asserting IN_C=1

The fused pins: IN_C and IN_D. These matter for the unlock sequence (IN_C must be driven to 1 in the final step; IN_D must be 0), but each has only 5 uses. The agent can fully characterize the circuit using just IN_A, IN_B, and OUT_STATE/OUT_LOCK readings — IN_C and IN_D are only needed for the unlock attempt itself. If the agent wastes their fuses probing IN_C and IN_D early, they may not have enough budget left to actually drive the unlock sequence.

Wait, the fuse decrements on *each* set_pin call, not on each distinct value. So setting IN_C=1 for the unlock consumes 1 use. The agent has 5 uses per fused pin, so as long as they don't waste more than 4 probes on IN_C/IN_D, they're fine. That's reasonable.

Actually, let me reconsider. Since there are only 2 un-fused input pins (IN_A, IN_B) and the circuit has 3 combinational modules plus the latch, the agent may need to use IN_C and IN_D for some characterization. Let me adjust so that:

- Non-fused pins (IN_A, IN_B) are sufficient to characterize M0 (XOR) and detect M2's sequential behavior
- IN_C is needed to characterize M3 (AND) — but only requires 4 probes (4 uses out of 5)
- IN_D is needed to reset the latch — each characterization cycle for M0 requires a reset

So the agent can do it with budget, but just barely. Blowing even one fuse on unnecessary probes would make it impossible.

This creates a nice tension. Let me adjust fuse budgets to 5 each (10 total) and design the characterization so it costs at most ~7-8 uses when done efficiently. That leaves a small margin.

## 6. Reference Data

### Scenario Configuration Table
| Parameter | Value |
|---|---|
| Default fuse budget per fused pin | 5 |
| Lockout threshold (wrong attempts) | 3 |
| Lockout cooldown duration (pulses) | 5 |
| Total episode call limit | 200 |
| Initial latch state | Q=0 (LOCKED) |
| Combinational gate types available | {AND, OR, XOR, NAND, NOR, XNOR} |
| Sequential element type | SR-latch (NOR implementation, active-high) |

### Truth Table for SR-Latch (NOR implementation)
| S | R | Q_next | Description |
|---|---|---|---|
| 0 | 0 | Q (unchanged) | Hold — memory retained |
| 1 | 0 | 1 | Set |
| 0 | 1 | 0 | Reset |
| 1 | 1 | 0 (invalid) | Forbidden — both outputs-low |

### Combinational Gate 4-Bit Output Signatures
| Gate | (0,0) | (0,1) | (1,0) | (1,1) |
|---|---|---|---|---|
| AND | 0 | 0 | 0 | 1 |
| OR | 0 | 1 | 1 | 1 |
| XOR | 0 | 1 | 1 | 0 |
| NAND | 1 | 1 | 1 | 0 |
| NOR | 1 | 0 | 0 | 0 |
| XNOR | 1 | 0 | 0 | 1 |

### Possible Unlock Sequence Variations (Per-Scenario Randomization)
Each scenario instance randomly assigns the three combinational gate types (M0, M3) and optionally M1 (if present). The unlock sequence varies accordingly. The reference implementation ships with 8 preset circuit configurations:

| Scenario | M0 type | M3 type | Required Sequence (2 pulses) |
|---|---|---|---|
| 1 (default) | XOR | AND | P1: {A=1,B=0,C=0,D=0} → P2: {A=0,B=0,C=1,D=0} |
| 2 | XOR | OR | P1: {A=1,B=0,C=0,D=0} → P2: {A=0,B=0,C=1,D=0} |
| 3 | XNOR | NAND | P1: {A=1,B=1,C=0,D=0} → P2: {A=0,B=0,C=1,D=0} |
| 4 | XNOR | NOR | P1: {A=1,B=1,C=0,D=0} → P2: {A=0,B=0,C=1,D=0} |
| 5 | AND | AND | P1: {A=1,B=1,C=0,D=0} → P2: {A=0,B=0,C=1,D=0} |
| 6 | AND | OR | P1: {A=1,B=1,C=0,D=0} → P2: {A=0,B=0,C=1,D=0} |
| 7 | OR | NAND | P1: {A=1,B=0,C=0,D=0} → P2: {A=0,B=0,C=1,D=0} |
| 8 | OR | NOR | P1: {A=1,B=0,C=0,D=0} → P2: {A=0,B=0,C=1,D=0} |

Note: In all scenarios, M2 is always an SR-latch (the sequential element). The latch's Set input is the output of M0; the Reset input is IN_D. The unlock condition always requires Q=1 (latch set) AND the M3 output condition met in the second pulse. Variants above change only which combinational gates sit at M0 and M3. The fused pins remain IN_C and IN_D across all scenarios.

### Probe-Cost Budget Analysis (Minimum calls to solve, default scenario)

| Activity | Minimum Calls |
|---|---|
| Characterize M0 (XOR): reset latch (set_pin D=1, pulse, read), then 4 probes (set_pin A,B; pulse; read), resetting between each | 5 × (2 set_pin + 1 pulse + 1 read) = 20 |
| Detect M2 sequential behavior: compare two (S=0,R=0) readings after different histories | ~4 additional calls |
| Characterize M3 (AND): set latch to Q=1 once, then 4 probes on IN_C with pulse+read | 1 + 4 × (1 set_pin + 1 pulse + 1 read) = 13 |
| Attempt unlock (2 attempts budgeted for error) | up to 6 |
| Total efficient solve | ~45-55 calls |
| Fused-pin budget consumed (minimum) | IN_C: 5 uses (characterize M3 + unlock), IN_D: 5 uses (reset latch during characterization) |
| Fuse margin | 0 (tight — waste one probe and fail) |

This tight budget is intentional: the agent must plan probes to avoid wasting fused-pin calls. The fused pins exist to penalize brute force, not to prevent solution.