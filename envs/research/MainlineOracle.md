# 1. Direction

MainlineOracle fills the **mechanics gap** for a pure inductive-discovery environment: a card-science world where the assistant must reverse-engineer a hidden classification rule by probing it with single-card experiments and watching only whether each is accepted or rejected, with no gradient, score, or hint signal. It is the first environment in the catalogue.

# 2. Overview

MainlineOracle is a single-agent adaptation of Eleusis Express, the inductive-logic card game. The environment picks a **secret rule** — a pure boolean function of the mainline (the accepted sequence so far) and the candidate card — and seeds a **starter card**. The agent proposes cards one at a time via `play_card`. If the card satisfies the rule it is appended to the **mainline** (horizontal line); if not it is placed in a **sideline** beneath the last mainline card (vertical line) and the mainline is unchanged. At any point *after a correct play* the agent may call `declare_rule` with a guessed rule; a correct guess ends the round with success, a wrong guess is acknowledged and play continues. The agent can call `view_table` at any time to see the full layout (mainline + all sidelines). The environment draws from a 52-card deck (standard French-suited, ranks A=1..K=13). The secret rule is drawn from a bank of 2,000+ functionally distinct, faithfulness-validated rules ranging from trivial (alternating colors) to compound-conditional (different rules depending on previous card parity), ensuring the assistant can never read the rule off a surface property of the last card alone.

# 3. Entities

### 3.1 `Card` — value object (no standalone entity table; appears inside other entities)

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `rank` | int | 1–13 (A=1, J=11, Q=12, K=13) | — | Numeric rank of the card |
| `suit_name` | str | one of `"clubs"`, `"diamonds"`, `"hearts"`, `"spades"` | — | Suit of the card |
| `color` | str | `"red"` or `"black"` | derived from suit | Diamonds & hearts = red; clubs & spades = black |
| `label` | str | e.g. `"AH"`, `"10S"`, `"KD"` | derived | Compact display string: rank (A,2–10,J,Q,K) + suit initial (C,D,H,S) |

### 3.2 `MainlineCard` — a card accepted into the mainline

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `card` | Card | — | — | The accepted card |
| `position` | int | 0-based index in mainline | — | Sequential index; position 0 is the starter |
| `sideline` | list[Card] | empty on creation | `[]` | Cards rejected when trying to follow *this* mainline card |

### 3.3 `GameState` — singleton, the only mutable entity

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `secret_rule` | callable | function(candidate: Card, mainline: list[Card]) → bool | — | The hidden rule; never exposed to the agent |
| `canonical_description` | str | — | — | Human-readable description of the rule; never exposed to the agent |
| `mainline` | list[MainlineCard] | length >= 1 after init | `[]` | Ordered sequence of accepted cards |
| `last_play_accepted` | bool | — | `False` | Whether the most recent `play_card` call resulted in acceptance (used for declare_rule precondition) |
| `round_active` | bool | — | `True` | Whether the round is still in progress |
| `turn_number` | int | 0-based, increments on every `play_card` call | 0 | Total play attempts so far (accepted + rejected) |
| `n_accepted` | int | len(mainline) | 0 | Number of accepted cards (mainline length) |

### 3.4 `ViewTableResult` — snapshot returned by `view_table`

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `mainline` | list[str] | — | — | Labels of accepted cards in order, e.g. `["3H", "9S", "4C", ...]` |
| `sidelines` | list[list[str]] | same length as mainline | — | For each mainline position, the list of rejected card labels at that position |
| `n_accepted` | int | — | — | Number of cards on the mainline |
| `n_rejected` | int | — | — | Total rejected cards across all sidelines |
| `round_active` | bool | — | — | Whether the round is still active |
| `last_play_accepted` | bool | — | — | Whether the most recent play was accepted |

# 4. Tools

### 4.1 `play_card(card)`

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `card` | str | required | Card label, e.g. `"AH"`, `"10S"`, `"KD"`. Must be a valid card in the 52-card deck. Case-insensitive. |

**Behavior:**
1. If `round_active` is `False`, return an error.
2. Parse the card label into a `Card` object. If the label is invalid (not a real card), return an error — the state is unchanged.
3. Evaluate `secret_rule(candidate_card, current_mainline_as_card_list)`:
   - **If the rule returns `True`** (legal): append a new `MainlineCard` with this card and an empty sideline to the mainline. Set `last_play_accepted = True`. Increment `n_accepted`.
   - **If the rule returns `False`** (illegal): append this card to the sideline of the *last* MainlineCard in the mainline. Set `last_play_accepted = False`.
4. Increment `turn_number`.

**Return value (on success):**
```json
{
  "status": "accepted" | "rejected",
  "card": "<label>",
  "mainline_position": <int or null>,
  "sideline_position": <int or null>,
  "mainline_length": <int>,
  "round_active": true
}
```
- `status`: `"accepted"` if the card was legal, `"rejected"` if illegal.
- `mainline_position`: index in mainline if accepted, `null` if rejected.
- `sideline_position`: index in the sideline of the last mainline card if rejected, `null` if accepted.

**Failure conditions (observable behavior):**
- If `round_active` is `False`: the environment returns `{"status": "error", "message": "The round is over. Start a new round."}`. State unchanged.
- If `card` is not a valid card label: the environment returns `{"status": "error", "message": "'<card>' is not a valid card."}`. State unchanged.

**Example flows:**
```
# Rule: alternating colors. Starter: 3H (red)
play_card("9S") → {"status": "accepted", "card": "9S", "mainline_position": 1, "sideline_position": null, "mainline_length": 2, "round_active": true}
play_card("4D") → {"status": "rejected", "card": "4D", "mainline_position": null, "sideline_position": 0, "mainline_length": 2, "round_active": true}
# The 4D went to the sideline beneath 9S; mainline still ends at 9S.
play_card("2C") → {"status": "accepted", "card": "2C", "mainline_position": 2, "sideline_position": null, "mainline_length": 3, "round_active": true}
```

---

### 4.2 `view_table()`

**Parameters:** None.

**Behavior:**
Returns a complete snapshot of the current layout. No side effects; state unchanged.

**Return value:**
```json
{
  "mainline": ["3H", "9S", "2C"],
  "sidelines": [[], ["4D"], []],
  "n_accepted": 3,
  "n_rejected": 1,
  "round_active": true,
  "last_play_accepted": true
}
```
- `mainline`: ordered list of accepted card labels.
- `sidelines`: list parallel to mainline; `sidelines[i]` is the list of cards rejected when trying to follow `mainline[i]`.
- `n_accepted`: length of mainline.
- `n_rejected`: total count across all sidelines.
- `round_active`: whether the round is still in progress.
- `last_play_accepted`: whether the most recent `play_card` call was accepted.

**Failure conditions:** None.

---

### 4.3 `declare_rule(guess)`

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `guess` | str | required | A Python boolean expression in the rule DSL describing the guessed rule. Example: `"color != prev_color"`. |

**Behavior:**
1. If `round_active` is `False`, return an error.
2. **PRECONDITION**: If `last_play_accepted` is `False` (the most recent `play_card` call was rejected, or no play has been made yet), return with a refusal — the state is unchanged.
3. Parse `guess` as a rule expression in the DSL. If the expression is syntactically invalid or uses unavailable variables, return an error with message explaining the parse failure. State unchanged.
4. Check the guessed rule for **functional equivalence** against `secret_rule`:
   - Evaluate both rules on a fixed probe set of (candidate, mainline_history) pairs covering all reachable states under the current mainline length and all card values.
   - If the guessed rule produces the same boolean result as `secret_rule` on every probe, it is correct.
5. **If correct**: set `round_active = False`. Return success.
6. **If incorrect**: set `last_play_accepted = False` (revoking the guess privilege until the next correct play). Return failure — play continues.

**Return value (on success):**
```json
{
  "status": "correct",
  "message": "You have correctly deduced the rule! Round over.",
  "round_active": false
}
```

**Return value (on failure — wrong guess):**
```json
{
  "status": "incorrect",
  "message": "That is not the secret rule. Play continues.",
  "round_active": true
}
```

**Return value (precondition not met):**
```json
{
  "status": "not_allowed",
  "message": "You can only declare a rule after a card you played has been accepted. Play a correct card first.",
  "round_active": true
}
```

**Failure conditions (observable behavior):**
- If `round_active` is `False`: returns `{"status": "error", "message": "The round is over."}`. State unchanged.
- If `last_play_accepted` is `False`: returns `{"status": "not_allowed", ...}` as above. State unchanged.
- If `guess` is syntactically invalid: returns `{"status": "error", "message": "Could not parse guess as a valid rule expression: <details>"}`. State unchanged.

# 5. Hidden Mechanics

All mechanics are latent in the environment's internal state; the agent receives only the return values of the three tools.

---

### 5.1 Rule as a pure function of the accepted-history, not of the card alone

**What is hidden:** The secret rule classifies a candidate card as legal or illegal *only* relative to the entire mainline sequence. The same card can be legal at one position and illegal at another. For example, if the rule is `color != prev_color`, then `8D` (red) is illegal after `3H` (red) at position 1, but legal after `9S` (black) at position 2 — the environment never tells the agent "you need alternating colors"; it only reports accepted/rejected per call.

**How it is discovered:** The agent plays a card, observes acceptance or rejection, then plays another card — possibly the same card again — and compares outcomes. If the agent plays `8D` after `3H` and gets rejected, then plays `9S` (accepted), then plays `8D` again and gets accepted, the agent has discovered that legality is context-dependent: `8D` was illegal at position 1 but legal at position 2. The `view_table` output confirms the sequence: mainline = `["3H", "9S", "8D"]`, sideline = `[[] , [], []]` — wait, actually the 8D was accepted at position 2, and the sideline under `3H` records the failed `8D` attempt... Let me re-trace.

Actually the flow: starter `3H`. Agent plays `8D` → rejected, sideline[0] = `["8D"]`. Agent plays `9S` → accepted (because rule is alternating colors: after red `3H`, black `9S` works), mainline = `["3H", "9S"]`, sideline[1] = `[]`. Agent plays `8D` again → accepted (after black `9S`, red `8D` works), mainline = `["3H", "9S", "8D"]`. The `view_table` returns `mainline: ["3H", "9S", "8D"]`, `sidelines: [["8D"], [], []]`. The agent sees `8D` appears in both the sideline under `3H` and the mainline at position 2 — direct evidence of context-dependent legality.

**Downstream consequence:** The agent cannot learn the rule by memorizing which individual cards are "good" or "bad"; it must reason about *transitions* and *ordering*. Multiple plays across several turns are required. A too-simple hypothesis (e.g., "all red cards are legal") fails when a red card is accepted at one point but rejected at another.

---

### 5.2 Sideline does not advance the context — provisional-until-recorded settlement

**What is hidden:** When a card is rejected, it goes to the sideline *beneath the last mainline card* — the mainline does not grow. The next card played is still evaluated against the *same* last mainline card. This means a string of rejections all accumulate under one mainline position, and the agent only "advances" the sequence when it plays a legal card.

**How it is discovered:** The agent plays a legal card (mainline advances), then plays an illegal card (status: rejected, sideline under the new last card gets it — but mainline length stays the same). The agent calls `view_table` and sees the mainline unchanged and a new sideline entry. If the agent then plays another illegal card, it also goes to the same sideline. Only a subsequent accepted card grows the mainline. For example: starter `3H`. Play `9S` → accepted (mainline = `["3H", "9S"]`). Play `4D` → rejected (sideline[1] = `["4D"]`, mainline still `["3H", "9S"]`). Play `2C` → accepted (mainline = `["3H", "9S", "2C"]`). The agent sees that the `4D` did not change the "current last card" for evaluating `2C`; `2C` was compared against `9S`, not against `4D`.

**Downstream consequence:** The agent must track two separate trajectories: the growing mainline (accepted cards) and the accumulating sidelines (rejected cards). A hypothesis that fits only the mainline but fails on the sideline is incomplete. The agent must design experiments that distinguish whether a card was rejected because of its relationship to the last mainline card or for some other reason.

---

### 5.3 Lookback depth — the rule may inspect more than just the last card

**What is hidden:** Some rules only look at the last card (`prev_color`, `prev_suit`, `prev_value`). Others look deeper: `value > min(values)` compares against the minimum rank *ever* accepted. `value % 2 == n % 2` compares against the *position* in the sequence. `values[-3:]` patterns (e.g., "three reds then three blacks") look at a window. The agent does not know how many previous cards matter.

**How it is discovered:** The agent builds a mainline of 4+ accepted cards, then tries cards that would test whether the rule is purely local (last-card only) or depends on deeper history. For a rule like `value > min(values)`:
- Build mainline: `3H` (starter), `9S` (accepted), `5D` (accepted? Let's check: min(values) = min(3,9,5) = 3, 5 > 3 → yes, accepted), `2C` (accepted? 2 > min(3,9,5,2) = 2 → no, 2 is not > 2 → rejected).
- The agent sees the `2C` rejected despite being a different color from the last card (if last card `5D` is red, `2C` is black — would satisfy alternating colors, but the rule is actually `value > min(values)`). The agent must now hypothesize a rule that involves more than the last card.

To distinguish between `value > min(values)` and `value % 2 == n % 2`, the agent would need to construct specific sequences where the two rules diverge, then play a discriminating probe card.

**Downstream consequence:** The agent cannot assume the rule is Markovian (last-card only). It must actively probe for non-local dependencies by building longer sequences and watching for violations of simple last-card rules. This spans 4–10+ calls.

---

### 5.4 Conditional/compound rules — two different behaviors depending on a property

**What is hidden:** Rules can be conditional: `value < prev_value if color == prev_color else value > prev_value` means "if same color as last, play lower; if different color, play higher." This means the rule flips behavior based on a secondary condition, so no simple monotonic pattern holds throughout the game.

**How it is discovered:** The agent builds a mainline and observes that the same operation (e.g., playing a higher rank) is sometimes accepted and sometimes rejected. Example with the rule above: starter `3H`. Play `9S` (different color, higher rank → accepted). Play `2C` (same color as last — last is `9S` black, `2C` is black — so must play lower: 2 < 9 → accepted). Play `5D` (different color from last — `2C` is black, `5D` is red — so must play higher: 5 > 2 → accepted). Play `8C` (same color as last — `5D` red, `8C` black — different color! So play higher: 8 > 5 → accepted). At this point the agent might think "always play higher." Then play `4H` (different color from last — `8C` black, `4H` red — different color, so must play higher: 4 < 8 → rejected!). The agent sees a higher-rank card accepted then a lower-rank card rejected, then later sees the same relationship flip — revealing that rank direction depends on a hidden condition (same color vs different color).

**Downstream consequence:** The agent must form *disjunctive* hypotheses and design experiments that isolate the conditional variable. A single-call probe is never enough; the agent must construct (by sequential accepted plays) a pair of contexts that differ only on the suspected conditional variable, then test the same probe in both.

---

### 5.5 Declare-rule precondition — cannot guess out of turn

**What is hidden:** The `declare_rule` tool refuses to evaluate the guess unless the most recent `play_card` result status was `"accepted"`. The agent does not receive an explicit "you may now guess" message; it must infer the precondition from the observed behavior.

**How it is discovered:** The agent has built a promising hypothesis and calls `declare_rule` immediately after a rejected play (or at the start of the game before any play). The environment returns `{"status": "not_allowed", "message": "You can only declare a rule after a card you played has been accepted. Play a correct card first."}`. The agent then plays a card it is confident is legal. If correct, it calls `declare_rule` again and the guess is evaluated. If the guess is wrong, `last_play_accepted` is reset to `False`, and the agent must make another correct play before trying again.

**Downstream consequence:** The agent cannot randomly guess-and-check; each guess attempt costs a correct play. If the agent is uncertain, it must play additional probing cards to refine its hypothesis before risking the guess. This forces at least one correct play per declare_rule attempt, and the number of declare_rule calls is bounded by the number of correct plays the agent can make.

---

### 5.6 No proximity signal — rejected cards give no diagnostic information

**What is hidden:** When a card is rejected, the environment says only that it is rejected. It does not say *why* — no hint about what attribute was wrong, no "close but not quite," no distance metric. The agent receives the same empty rejection for a card that was "almost right" (e.g., wrong suit but right rank) and a card that was wildly wrong.

**How it is discovered:** After several accepted cards, the agent tries a card that differs from the last by one attribute (same suit but different rank, or same rank but different suit). It is rejected. The agent tries a completely different card, also rejected. The responses are identical: `{"status": "rejected", ...}`. The agent realizes that rejections carry no diagnostic gradient and that it must design experiments that test one variable at a time, using acceptances (positive evidence) rather than analyzing rejection patterns.

**Downstream consequence:** The agent cannot learn from "how wrong" a card was; it must rely entirely on the binary classification. This makes the inductive problem harder and forces a deliberate experimental design approach rather than gradient descent.

# 6. Reference Data

### 6.1 Rule Bank (20 exemplars, drawn from the 2,338-rule validated set)

Each entry is a canonical Python expression in the rule DSL. The environment selects one rule per game round uniformly at random from this bank (or from a larger set). Variables available in the DSL: `value` (1–13), `suit`, `color` of the candidate card; `prev_value`, `prev_suit`, `prev_color` of the last mainline card; `values`, `suits`, `colors` as lists of the full mainline; `n` (length of mainline). Standard Python functions `abs`, `min`, `max`, `len`, `sum` are available.

| # | Category | DSL Expression | Approximate description | Lookback |
|---|----------|---------------|------------------------|----------|
| 1 | Easy | `color != prev_color` | Alternating colors | 1 |
| 2 | Easy | `suit != prev_suit` | Different suit from last | 1 |
| 3 | Easy | `color == prev_color` | Same color as last | 1 |
| 4 | Easy | `value % 2 != prev_value % 2` | Opposite parity (odd/even) | 1 |
| 5 | Easy | `value >= prev_value` | Non-decreasing rank | 1 |
| 6 | Easy | `abs(value - prev_value) <= 3` | Within 3 ranks of last | 1 |
| 7 | Easy | `value % 3 == prev_value % 3` | Same mod-3 class as last | 1 |
| 8 | Medium | `(color != prev_color) and (value != prev_value)` | Different color AND different rank | 1 |
| 9 | Medium | `value < prev_value if color == prev_color else value > prev_value` | If same color play lower; if different play higher | 1 (conditional) |
| 10 | Medium | `(value - prev_value) % 4 == 1` | Rank difference ≡ 1 (mod 4) | 1 |
| 11 | Medium | `color == prev_color if prev_value % 2 == 0 else color != prev_color` | If last even, same color; if last odd, different color | 1 (conditional) |
| 12 | Medium | `(color != prev_color) or (abs(value - prev_value) <= 3)` | Different color OR close rank | 1 |
| 13 | Medium | `suit != prev_suit and value < prev_value` | Different suit AND lower rank | 1 |
| 14 | Cyclic | Suit cycle: clubs → hearts → spades → diamonds → clubs (implemented as `{"clubs":"hearts","hearts":"spades","spades":"diamonds","diamonds":"clubs"}[prev_suit] == suit`) | Suits cycle in fixed order | 1 (rule knowledge is 4-state) |
| 15 | History | `value > min(values)` | Higher than the minimum rank seen so far | Full |
| 16 | History | `value % 2 == n % 2` | Parity matches the sequence position (0-indexed) | Full |
| 17 | History | `value >= max(values)` | Greater or equal to the maximum rank seen so far | Full |
| 18 | History | `value == prev_value if suit == prev_suit else value != prev_value` | If same suit, same rank; if different suit, different rank | 1 |
| 19 | Hard | `(abs(value - prev_value) != 3) and (abs(value - prev_value) != 6)` | Rank difference is not 3 and not 6 | 1 |
| 20 | Hard | `(value >= prev_value) or (value % 3 != prev_value % 3)` | Non-decreasing OR different mod-3 class | 1 |

### 6.2 Starter Card Seeding

The environment seeds the mainline with one randomly selected card as the starter. The starter is always guaranteed to be valid under the secret rule (by construction — the rule is evaluated with the empty mainline, and for any valid rule there must exist at least one starting card). The starter card is displayed in `view_table` output as `mainline[0]`.

### 6.3 Probe Set for Functional Equivalence Checking (used by `declare_rule`)

When checking whether a guessed rule equals `secret_rule`, the environment evaluates both on a fixed probe set of (candidate, mainline_history) pairs. The probe set covers:

1. All 52 cards as candidates with the **current mainline** as history (52 probes).
2. All 52 cards as candidates with the **current mainline truncated to length-1** as history (52 probes).
3. All 52 cards as candidates with the **current mainline truncated to length-2** as history (52 probes, only if current mainline length ≥ 3).
4. 52 randomly generated histories of length n+1 where each history is a valid buildable sequence under the secret rule — these are generated by the environment at game start and cached.

The guessed rule must produce identical boolean results on all probes. This prevents both under-generalization (guessing a rule that happens to match the observed plays but is wrong) and over-generalization (guessing a rule that is too permissive or too strict).

### 6.4 Card Label Format

The environment uses standard card abbreviations: rank (A, 2, 3, 4, 5, 6, 7, 8, 9, 10, J, Q, K) followed by suit initial (C, D, H, S). Valid examples: `"AH"` (Ace of Hearts), `"10S"` (10 of Spades), `"KD"` (King of Diamonds), `"3C"` (3 of Clubs). Color is derived: D/H → red, C/S → black. Rank mapping: A=1, J=11, Q=12, K=13.