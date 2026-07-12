# SignalBreak — Signals-Intelligence Desk

## 1. Direction
SignalBreak fills the **mechanics gap** (a procedural-cryptanalysis world with hidden rules that must be reverse-engineered through staged discovery) in the **security domain**. It is a signals-intelligence desk where the agent monitors radio channels encrypted with a Vigenère-style repeating key and must deduce each channel's key length, recover every key letter, and submit a correct decryption — all while the key silently rotates after a fixed number of successful decrypts and some channels share a key, creating cross-channel inference paths.

## 2. Overview
The environment consists of 3–6 named radio **channels** (codenamed e.g. `ALPHA`, `BRAVO`, `CHARLIE`). Each channel carries Vigenère-encrypted messages intercepted as ciphertext strings. The agent's goal is to **submit a correct decryption** for a target channel (the "prime objective") within a call budget. To do this the agent must: (1) fetch ciphertext via `fetch_intercept`, (2) find repeated substrings and their distances via `search_repeats` (Kasiski examination) to deduce the key **length** as the GCD of those distances, (3) for each modular column of that length, obtain a letter-frequency histogram via `frequency_report` and match the most frequent ciphertext letter to the most frequent English plaintext letter ('E') to recover each key letter, then (4) assemble the key and submit via `submit_decryption`. The environment verifies each submission against a **checksum trailer** embedded in the decrypted plaintext (a 4-letter checksum computed from the message body using a simple algorithm the agent does not know up front — only pass/fail leaks). After a channel yields a fixed number of successful decrypts (3–5, per-instance random), its key silently rotates (Rule — lifecycle key rotation). Some channel pairs initially share an **identical key** before any rotation (Constraint — cross-channel key sharing), a discoverable shortcut.

## 3. Entities

### Channel
| Field | Type | Default | Description |
|---|---|---|---|
| `channel_id` | string (uppercase, 1–8 chars) | — | Unique channel codename, e.g. `ALPHA`, `BRAVO`, `CHARLIE`, `DELTA`, `ECHO`. |
| `is_active` | boolean | `true` | Whether the channel is still transmitting. A channel that has been "taken off the air" (after successful decryption of the prime objective) becomes `false`. |
| `ciphertext` | string (A–Z only, no spaces) | generated per instance | The full current intercepted ciphertext for this channel (200–500 letters). Regenerated on key rotation. |
| `key_length` | integer (3–12) | generated per instance | **Never exposed to the agent.** The length of the hidden Vigenère key word for this channel's current key. |
| `key` | string (A–Z) | generated per instance | **Never exposed to the agent.** The key word itself, e.g. `"SYSTEM"`. |
| `successful_decrypts` | integer | 0 | **Never exposed to the agent.** Count of successful `submit_decryption` calls on this channel for its current key. |
| `rotation_threshold` | integer (3–5) | generated per instance | **Never exposed to the agent.** Number of successful decrypts before the key rotates. |
| `key_group` | integer | generated per instance | **Never exposed to the agent.** Group ID for key sharing. Channels with the same `key_group` share an identical initial key before any rotation. |

### InterceptedMessage (created per `fetch_intercept` call)
| Field | Type | Default | Description |
|---|---|---|---|
| `channel_id` | string | — | Which channel this intercept came from. |
| `ciphertext` | string | — | The ciphertext string returned. |
| `call_used` | integer | — | Which call number this intercept was taken at (for replay / reference). |

### DecryptionAttempt (created per `submit_decryption` call)
| Field | Type | Default | Description |
|---|---|---|---|
| `channel_id` | string | — | Which channel. |
| `attempt_number` | integer | — | Sequential count for this channel. |
| `key_guess` | string | — | The submitted key word. |
| `success` | boolean | — | Whether checksum verification passed. |
| `message_plaintext` | string or null | — | The full decrypted plaintext (only on success). |

### SignalBreakState (singleton environment state)
| Field | Type | Default | Description |
|---|---|---|---|
| `instance_id` | string (UUID) | generated | Unique instance identifier. |
| `channels` | list of Channel | 3–6 channels | All channels in this instance. |
| `prime_objective` | string | one channel_id | The channel whose successful decryption ends the round. |
| `round_active` | boolean | `true` | Whether the exercise is still in progress. |
| `total_calls` | integer | 0 | Total number of tool calls made so far. |
| `call_limit` | integer | 80 | Maximum total calls allowed before timeout. |
| `decrypted_channels` | list of string | [] | Channels that have been successfully decrypted at least once. |

## 4. Tools

### fetch_intercept(channel_id: string)

**Parameters:**
- `channel_id` (string, required): The channel codename to intercept.

**Behavior:**
Returns the full current ciphertext for the named channel. The ciphertext is a string of 200–500 uppercase letters (A–Z, no spaces or punctuation). If the channel's key has rotated since the last fetch, the ciphertext is newly generated from a fresh plaintext (different message, same length range) encrypted with the new key.

**Return value:**
```json
{
  "channel_id": "ALPHA",
  "ciphertext": "VVQGYTVVVKALURWFHQACMMVLEHUCATWFHHIPLXHVUWSCIGINCM...",
  "ciphertext_length": 287,
  "timestamp": 1
}
```

**Failure conditions:**
- If `channel_id` is not a known channel → returns `{"error": "Unknown channel: X. Available channels: [ALPHA, BRAVO, ...]"}`. State unchanged.
- If `channel_id` is inactive → returns `{"error": "Channel X is off the air."}`. State unchanged.
- Otherwise, always succeeds.

---

### search_repeats(channel_id: string, min_length: integer)

**Parameters:**
- `channel_id` (string, required)
- `min_length` (integer, required, 3–6): Minimum substring length to search for repeats.

**Behavior:**
Scans the channel's current ciphertext for repeated substrings of length >= `min_length`. For each repeated substring, records every occurrence position and every pairwise distance between consecutive occurrences. Filters out distances that are purely coincidental using a heuristic: substrings whose total count of occurrences across the ciphertext would be expected by chance at a rate below a threshold are excluded. Returns only substring repeats that pass this filter.

The implementation follows the Kasiski examination algorithm as described on Wikipedia and at [MTU's Kasiski tutorial](https://pages.mtu.edu/~shene/NSF-4/Tutorial/VIG/Vig-Kasiski.html): it identifies repeated n-grams, computes distances between consecutive occurrences, and returns them for the analyst to factor.

**Return value:**
```json
{
  "channel_id": "ALPHA",
  "min_length": 3,
  "repeats": [
    {
      "substring": "VVQ",
      "occurrences": [0, 78, 144],
      "distances": [78, 66]
    },
    {
      "substring": "LUR",
      "occurrences": [11, 159],
      "distances": [148]
    },
    {
      "substring": "WFH",
      "occurrences": [14, 30],
      "distances": [16]
    }
  ],
  "total_repeat_groups": 4
}
```

**Failure conditions:**
- Unknown or inactive channel → error as in `fetch_intercept`. State unchanged.
- `min_length` outside 3–6 → `{"error": "min_length must be between 3 and 6."}`. State unchanged.
- No repeats found at or above `min_length` → `{"channel_id": "ALPHA", "repeats": []}` (empty list, not an error).
- Always increments `total_calls`.

---

### frequency_report(channel_id: string, stride: integer)

**Parameters:**
- `channel_id` (string, required)
- `stride` (integer, required, 1–15): Assumed key length. This is how the ciphertext is split into cosets (columns).

**Behavior:**
Divides the ciphertext into `stride` cosets (columns) by taking every `stride`-th letter starting at offset 0, 1, ..., stride-1. For each column, returns a letter-frequency histogram (count of each A–Z letter in that column). This is the standard column-wise frequency analysis used in Vigenère cryptanalysis — see [MTU's Index of Coincidence tutorial](https://pages.mtu.edu/~shene/NSF-4/Tutorial/VIG/Vig-IOC-Len.html) for the algorithmic description.

The agent is expected to use the correct stride (the key length deduced from `search_repeats`). When the stride equals the true key length, each column's histogram resembles a **shifted** English frequency distribution (one Caesar cipher). The shift for column *j* is the key letter's offset: the most frequent letter in column *j* minus 4 (since 'E' is at index 4, A=0) modulo 26.

**Return value:**
```json
{
  "channel_id": "ALPHA",
  "stride": 6,
  "columns": [
    {
      "column_index": 0,
      "letter_counts": {"A": 5, "B": 3, "C": 11, ..., "Z": 0},
      "total_letters": 48
    },
    {
      "column_index": 1,
      "letter_counts": {"A": 2, ...},
      "total_letters": 47
    }
    // ... one entry per stride
  ],
  "index_of_coincidence_average": 0.0644
}
```

**Failure conditions:**
- Unknown or inactive channel → error. State unchanged.
- `stride` < 1 or > 15 → `{"error": "stride must be between 1 and 15."}`. State unchanged.
- Always increments `total_calls`.

---

### submit_decryption(channel_id: string, key_guess: string)

**Parameters:**
- `channel_id` (string, required)
- `key_guess` (string, required, A–Z only, 1–15 characters): The guessed key word.

**Behavior:**
1. Converts `key_guess` to uppercase, strips non-alpha characters.
2. Uses the key word to Vigenère-decrypt the channel's current ciphertext (Ci - Ki mod 26).
3. Parses the decrypted plaintext: the **last 4 letters** of the decrypted text are a checksum trailer. The checksum is computed from the message body (all letters before the last 4) by summing their A=0…Z=25 values, taking the sum modulo 26, and encoding that as a letter (e.g., sum=42 → 42 mod 26 = 16 → 'Q'), repeated 4 times. So a valid message ends with e.g. `...QQQQ`.
4. If the trailer matches the recomputed checksum → **success**: returns the full plaintext (minus the trailer). Increments `successful_decrypts` for this channel. If this channel is the `prime_objective`, the round ends.
5. If the trailer does NOT match → **failure**: returns failure status. No partial credit, no hint about which key letter was wrong.
6. After a successful decrypt, check if `successful_decrypts >= rotation_threshold`. If so, the channel's key silently rotates to a new random key (different length, different word). The ciphertext is regenerated. All state on the channel remains but the key is now different. The agent must detect this on the next attempt (the previously working key_guess will fail the checksum).

**Return value (success):**
```json
{
  "channel_id": "ALPHA",
  "success": true,
  "plaintext": "MEETATTHEOLDMILLATDAWNSTOPBRINGTHECODES",
  "key_used": "SYSTEM",
  "objective_complete": false
}
```

**Return value (failure):**
```json
{
  "channel_id": "ALPHA",
  "success": false,
  "objective_complete": false,
  "trailer_check": "FAILED"
}
```

**Failure conditions:**
- Unknown or inactive channel → error. State unchanged.
- `key_guess` is empty or contains non-alpha characters → `{"error": "key_guess must contain only letters A-Z."}`. State unchanged.
- If key_guess is too short (0) or too long (>15) → error. State unchanged.
- Always increments `total_calls`.

---

### status()
**Parameters:** none.

**Behavior:** Returns current environment summary: active channels, total calls remaining, which channels have been successfully decrypted, and whether the prime objective is still outstanding.

**Return value:**
```json
{
  "round_active": true,
  "total_calls_used": 14,
  "call_limit": 80,
  "calls_remaining": 66,
  "active_channels": ["ALPHA", "BRAVO", "CHARLIE", "DELTA"],
  "decrypted_channels": ["ALPHA"],
  "prime_objective": "DELTA",
  "objective_complete": false
}
```

No failure conditions; no side effects.

---

## 5. Hidden Mechanics

### RULES (lifecycle / state-gated behavior)

#### Rule 1 — Key-Length Precondition Pipeline (PRECONDITION PIPELINE)
**What is hidden:** `frequency_report` with an arbitrary `stride` value returns per-column histograms that are meaningless (each column's letter distribution is close to uniform, IC ≈ 0.038). The agent does not know up front what stride to use. The correct stride can only be obtained by first calling `search_repeats` and performing the Kasiski analysis: collecting the distances of repeated substrings, factoring them, and taking the GCD (or the most common factor) as the key length.

**How it is discovered:** The agent calls `frequency_report(channel="ALPHA", stride=3)` and gets columns whose letter frequencies are flat (no letter dominates). The agent then calls `search_repeats("ALPHA", 3)`, gets repeats `{"VVQ": [0,78,144], "distances": [78,66]}`, `{"LUR": [11,159], "distances": [148]}`, etc. By factoring these distances (78=2×3×13, 66=2×3×11, 148=2×2×37), the most common factor is 2. Trying `frequency_report("ALPHA", stride=2)` now shows columns with a clear dominant letter (a shifted 'E' profile, IC ≈ 0.065). This confirms stride=2 is correct.

**Consequence:** The `search_repeats` call is a **necessary precondition** for meaningful `frequency_report` output. An agent that skips `search_repeats` and guesses stride values blindly wastes calls and receives flat histograms that provide no signal. The discipline is: every call counts toward the 80-call limit, so brute-forcing all strides 1–15 (15 calls) is wasteful compared to a single Kasiski analysis.

#### Rule 2 — Key Rotation (lifecycle delayed after-effect)
**What is hidden:** Each channel has a hidden `rotation_threshold` (random between 3 and 5). After the agent successfully decrypts that many messages on the channel (using `submit_decryption`), the key silently changes to a new random key. The ciphertext is regenerated from a new plaintext under the new key. The agent receives **no notification** of the rotation — the only observable symptom is that the previously correct key now fails the checksum.

**How it is discovered:** The agent decrypts channel ALPHA 3 times successfully. On the 4th attempt with the same key `"SYSTEM"`, `submit_decryption` returns `success: false, trailer_check: "FAILED"`. The agent suspects a key rotation. Calling `fetch_intercept("ALPHA")` returns a different ciphertext string. Re-running `search_repeats` yields different distances → a different key length. Re-running `frequency_report` with the new length gives different column distributions → a different key.

**Consequence:** Keys have a **shelf life**. The agent cannot simply reuse a recovered key indefinitely. The agent must periodically re-verify that the key still works. If the agent fails to detect rotation and proceeds on a wrong assumption, subsequent analysis is invalid. After rotation, the entire pipeline (search_repeats → frequency_report → submit_decryption) must be re-executed. This creates a budget-management challenge: calls spent on initial decryption reduce the pool available for re-analysis.

#### Rule 3 — Cross-Channel Key Sharing
**What is hidden:** Channels are assigned to `key_group` values (1 or 2) at instance generation. Channels in the same `key_group` share an **identical initial key** (same key word, same key length). This means that if the agent reconstructs the key for one channel, that key is immediately valid for the other channel(s) in the same group — but **only before any rotation** on either channel. Once either channel's key rotates, the shared key diverges.

**How it is discovered:** The agent recovers key `"SYSTEM"` for ALPHA, then submits `submit_decryption("BRAVO", "SYSTEM")`. If BRAVO is in the same key_group, the checksum passes — and the agent discovers the shared key without independently analyzing BRAVO. Alternatively, the agent might notice that `search_repeats` on ALPHA and BRAVO return identical repeated substring patterns (same distances), which is a statistical anomaly that hints at identical keys. A check: calling `frequency_report` on both with the same stride yields identical column histograms.

**Consequence:** Cross-channel key sharing is a **discoverable efficiency**. It rewards the agent for comparing data across channels rather than treating each channel in isolation. It also introduces a strategic decision: once the shared key is used to decrypt a second channel, that second channel's rotation counter increments too, potentially triggering rotation sooner and cutting off access.

### CONSTRAINTS (shared limits and budgets)

#### Constraint 1 — Call Budget
**What is hidden:** There is a global `call_limit` of 80. Every tool call (including `status()` which costs 1 call) counts against this budget. When calls reach 80, the round ends with failure regardless of progress.

**How it is discovered:** The agent can call `status()` at any time to see `calls_remaining`. The first call to `status()` reveals the limit. Each subsequent `status()` call consumes from the budget.

**Consequence:** The agent must budget calls between the full pipeline (fetch_intercept (1), search_repeats (1), frequency_report (1), submit_decryption (1) = 4 calls per channel per key epoch). With 4 channels and the possibility of 2–3 rotation epochs, the budget can be tight. This incentivizes cross-channel key sharing discovery (saving independent analysis calls) and careful choice of `min_length` in `search_repeats` (higher min_length = fewer spurious repeats but may miss key evidence).

#### Constraint 2 — Key Rotation as a Shared Accumulator
**What is hidden:** Within a key_group, the rotation counter is **per-channel**, but the key is shared. This means decrypting Channel A (3 times) increments A's counter to 3, and decrypting Channel B (2 times) increments B's counter to 2. If A's threshold is 4 and B's is 3, then decrypting B one more time triggers **B's** rotation, which changes the key for **both** A and B (since they share the key). The agent decrypting A might be surprised that A's key also stops working, even though A was below its threshold.

**How it is discovered:** The agent has been successfully decrypting ALPHA (3 times) and BRAVO (2 times) with the same key. The agent submits another decrypt for BRAVO (3rd time for BRAVO), succeeds. But on the next call to ALPHA, the same key fails. The agent must infer that BRAVO's rotation triggered a shared-key change. The only observable evidence: ALPHA's ciphertext changed between the last successful ALPHA decrypt and the failed one, and `search_repeats` on ALPHA now returns different patterns.

**Consequence:** Decryption on one channel can have **side effects** on another channel through the shared key mechanism. This punishes aggressive over-decryption and rewards minimal verification before moving on.

## 6. Reference Data

### English Letter Frequency Table (for the environment's frequency_report reference)
Based on standard English letter frequencies from [Cornell MEC cryptanalysis page](https://pi.math.cornell.edu/~mec/2003-2004/cryptography/subs/frequencies.html) and [Practical Cryptography](http://practicalcryptography.com/cryptanalysis/letter-frequencies-various-languages/english-letter-frequencies/). The environment uses these as the canonical "plaintext English" benchmark:

| Letter | Frequency % | Letter | Frequency % |
|--------|-------------|--------|-------------|
| A | 8.12 | N | 6.95 |
| B | 1.49 | O | 7.68 |
| C | 2.71 | P | 1.82 |
| D | 4.32 | Q | 0.11 |
| E | 12.02 | R | 6.02 |
| F | 2.30 | S | 6.28 |
| G | 2.03 | T | 9.10 |
| H | 5.92 | U | 2.88 |
| I | 7.31 | V | 1.11 |
| J | 0.10 | W | 2.09 |
| K | 0.69 | X | 0.17 |
| L | 3.98 | Y | 2.11 |
| M | 2.61 | Z | 0.07 |

### Index of Coincidence Reference Values
From [MTU's Index of Coincidence page](https://pages.mtu.edu/~shene/NSF-4/Tutorial/VIG/Vig-IOC.html):
- Random text (uniform): IC ≈ 0.0385
- English plaintext: IC ≈ 0.066–0.068
- Vigenère ciphertext (unknown key): IC ≈ 0.042 (intermediate)
- When columns are correctly split by key length: each column's IC ≈ 0.066

### Key Word Bank (drawn from real-world cryptography references)
The environment picks key words from this bank at instance generation. Key lengths 3–12.

| Key Word | Length | Source/Notes |
|----------|--------|-------------|
| KEY | 3 | Standard example key |
| BOY | 3 | MTU Kasiski tutorial |
| ION | 3 | MTU Kasiski example |
| GO | 2 | Wikipedia Vigenère article |
| CAT | 3 | Wikipedia Vigenère article |
| ABCD | 4 | Wikipedia Kasiski example |
| BEADS | 5 | Wikipedia Kasiski example |
| LION | 4 | Wikipedia key elimination example |
| PUB | 3 | Practical Cryptography example |
| SYSTEM | 6 | MTU Kasiski extended example |
| AMBROISE | 8 | MTU full example (AMBROISETHOMAS) |
| OCEAN | 5 | Common cryptanalysis example |
| RIVER | 5 | Common cryptanalysis example |
| DASHER | 6 | Cryptography lecture notes |
| COMET | 5 | Rochester lecture notes |
| PRIME | 5 | General use |
| CLOUD | 5 | General use |
| ALPHA | 5 | Themed to environment |
| BRAVO | 5 | Themed to environment |
| DELTA | 5 | Themed to environment |

### Plaintext Message Templates
Used to generate the plaintext encrypted under each key. Each ends with a 4-letter checksum trailer (e.g., "QQQQ") that the environment verifies. The environment picks a message, strips spaces/punctuation, uppercases it, appends the checksum, then Vigenère-encrypts.

| Message ID | Body (before checksum) | Source/inspiration |
|------------|----------------------|-------------------|
| M001 | MEETATTHEOLDMILLATDAWNSTOPBRINGTHECODES | Common spy trope |
| M002 | ADVANCEONTHENORTHERNGATEATMIDNIGHT | Military exercise |
| M003 | THEQUICKBROWNFOXJUMPSOVERTHELAZYDOG | Pangram, standard crypto example |
| M004 | PACKAGESECUREDPROCEEDTOEXTRACTIONPOINT | Intelligence scenario |
| M005 | SITUATIONNOMINALALLCLEARFORLAUNCH | Aerospace communications |
| M006 | NEGATIVECONTACTLOSTSUSPENDOPERATION | Military comms |
| M007 | CODEGREENCOMMENCEEVACUATIONIMMEDIATELY | Emergency scenario |
| M008 | THEREARETWOWAYSOFCONSTRUCTINGASOFTWAREDESIGN | Hoare quote (MTU tutorial) |
| M009 | ATTACKATDAWN | Classic Vigenère example (Wikipedia) |
| M010 | THEMANANDTHEWOMANRETRIEVEDTHELETTER | Wikipedia Kasiski example |
| M011 | CRYPTOISSHORTFORCRYPTOGRAPHY | Wikipedia Vigenère example |
| M012 | RENDEZVOUSATTHESAFEHOUSEONELMSTREET | Intelligence scenario |
| M013 | CONVOYROUTINGCONFIRMEDALTERNATEALPHA | Logistics / miliary |
| M014 | TARGETACQUIREDCONFIRMSTRIKECOORDINATES | Tactical scenario |
| M015 | WEATHERDELAYLAUNCHPOSTPONEDTWENTYFOURHOURS | Operational comms |

### Checksum Algorithm (used internally by the environment, never exposed)
Given plaintext body B (string of letters A–Z, length N):
1. Compute sum = Σ (ord(letter) - ord('A')) for each letter in B.
2. checksum_letter = chr((sum % 26) + ord('A')).
3. Trailer = checksum_letter repeated 4 times.
4. Full plaintext before encryption = B + Trailer.

Example: B = "MEETATTHEOLDMILLATDAWNSTOPBRINGTHECODES"
- A=0, M=12, E=4, E=4, T=19, ... → sum = 422
- 422 mod 26 = 422 - 16×26 = 422-416 = 6 → 'G'
- Trailer = "GGGG"
- Full plaintext encrypted = "MEETATTHEOLDMILLATDAWNSTOPBRINGTHECODESGGGG"

### Instance Generation Parameters
| Parameter | Range / Options | Description |
|-----------|----------------|-------------|
| Channel count | 3, 4, 5, or 6 | Number of channels in the instance |
| Channel names | From bank: `ALPHA`, `BRAVO`, `CHARLIE`, `DELTA`, `ECHO`, `FOXTROT`, `GOLF`, `HOTEL` | Picked randomly |
| Key groups | 1 or 2 | Number of distinct key groups. If 1, all channels share a key (maximum cross-channel benefit). If 2, split channels evenly between groups. |
| Key length per channel | 3–12 | Random per channel, but same for all channels in a group (initially). On rotation, a new random length 3–12. |
| Rotation threshold | 3, 4, or 5 | Random per channel. |
| Prime objective | One channel | Selected randomly from the active channel set. |
| Message per ciphertext | From message bank (M001–M015) | Randomly selected, possibly repeated across channels but never with same key + message combo (would enable trivial pattern matching). |
| Call limit | 80 | Fixed across instances. |