"""
SignalBreak — Signals-Intelligence Desk Environment

A procedural-cryptanalysis world where the agent monitors Vigenère-encrypted radio
channels, deduces key lengths via Kasiski examination, recovers key letters via
frequency analysis, and submits decryptions — all within a call budget while keys
silently rotate and some channels share keys.

Deterministic: all randomness is seeded from state for exact replay.
"""

import math
import random
import re
from typing import Dict, List, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool

# ──────────────────────────────────────────────────────────────────────
# Reference Data (constants, never mutated)
# ──────────────────────────────────────────────────────────────────────

ENGLISH_FREQUENCIES: Dict[str, float] = {
    "A": 8.12, "B": 1.49, "C": 2.71, "D": 4.32, "E": 12.02,
    "F": 2.30, "G": 2.03, "H": 5.92, "I": 7.31, "J": 0.10,
    "K": 0.69, "L": 3.98, "M": 2.61, "N": 6.95, "O": 7.68,
    "P": 1.82, "Q": 0.11, "R": 6.02, "S": 6.28, "T": 9.10,
    "U": 2.88, "V": 1.11, "W": 2.09, "X": 0.17, "Y": 2.11,
    "Z": 0.07,
}

MESSAGE_BANK: List[str] = [
    "MEETATTHEOLDMILLATDAWNSTOPBRINGTHECODES",
    "ADVANCEONTHENORTHERNGATEATMIDNIGHT",
    "THEQUICKBROWNFOXJUMPSOVERTHELAZYDOG",
    "PACKAGESECUREDPROCEEDTOEXTRACTIONPOINT",
    "SITUATIONNOMINALALLCLEARFORLAUNCH",
    "NEGATIVECONTACTLOSTSUSPENDOPERATION",
    "CODEGREENCOMMENCEEVACUATIONIMMEDIATELY",
    "THEREARETWOWAYSOFCONSTRUCTINGASOFTWAREDESIGN",
    "ATTACKATDAWN",
    "THEMANANDTHEWOMANRETRIEVEDTHELETTER",
    "CRYPTOISSHORTFORCRYPTOGRAPHY",
    "RENDEZVOUSATTHESAFEHOUSEONELMSTREET",
    "CONVOYROUTINGCONFIRMEDALTERNATEALPHA",
    "TARGETACQUIREDCONFIRMSTRIKECOORDINATES",
    "WEATHERDELAYLAUNCHPOSTPONEDTWENTYFOURHOURS",
]

KEY_WORD_BANK: List[str] = [
    "KEY", "BOY", "ION", "GO", "CAT", "ABCD", "BEADS", "LION", "PUB",
    "SYSTEM", "AMBROISE", "OCEAN", "RIVER", "DASHER", "COMET", "PRIME",
    "CLOUD", "ALPHA", "BRAVO", "DELTA",
]

CHANNEL_NAMES_POOL: List[str] = [
    "ALPHA", "BRAVO", "CHARLIE", "DELTA", "ECHO", "FOXTROT", "GOLF", "HOTEL",
]


# ──────────────────────────────────────────────────────────────────────
# Pydantic v2 Models (Database Schema)
# ──────────────────────────────────────────────────────────────────────

class ChannelInternal(BaseModel):
    """A radio channel with its cryptographic state.

    Some fields (key, key_length, etc.) are **never exposed** to the agent
    — they are internal tracking fields hidden behind the environment tools.
    """
    channel_id: str = Field(default="", description="Unique channel codename (e.g. ALPHA, BRAVO)")
    is_active: bool = Field(default=True, description="Whether this channel is still transmitting")
    ciphertext: str = Field(default="", description="Current intercepted ciphertext (A–Z uppercase, 200–500 letters)")
    ciphertext_length: int = Field(default=0, ge=0, description="Length of the current ciphertext")
    timestamp: int = Field(default=0, ge=0, description="Call number when this ciphertext was last fetched")

    # Hidden (never exposed) fields
    key_length: int = Field(default=3, ge=3, le=12, description="Hidden: length of the Vigenère key word")
    key: str = Field(default="", description="Hidden: the key word itself (A–Z)")
    successful_decrypts: int = Field(default=0, ge=0, description="Hidden: count of successful decryptions for the current key")
    rotation_threshold: int = Field(default=3, ge=3, le=5, description="Hidden: number of successful decrypts before key rotates")
    key_group: int = Field(default=0, ge=0, description="Hidden: group ID for key sharing (0=ungenerated, 1 or 2 otherwise)")


class InterceptedMessage(BaseModel):
    """The result of an intercept fetch call."""
    channel_id: str = Field(default="", description="Which channel the intercept came from")
    ciphertext: str = Field(default="", description="The full ciphertext string returned")
    ciphertext_length: int = Field(default=0, ge=0, description="Length of the ciphertext")
    timestamp: int = Field(default=0, ge=0, description="Call number at which this intercept was taken")


class DecryptionAttempt(BaseModel):
    """Record of a decryption submission."""
    channel_id: str = Field(default="", description="Which channel was decrypted")
    success: bool = Field(default=False, description="Whether checksum verification passed")
    plaintext: Optional[str] = Field(default=None, description="The decrypted message body (without trailer), only on success")
    key_used: Optional[str] = Field(default=None, description="The key word used for decryption, only on success")
    objective_complete: bool = Field(default=False, description="Whether this submission completed the prime objective")


class SignalBreakState(BaseModel):
    """Top-level environment state holding everything needed for replay.

    An empty dict ``{}`` yields a valid state ready for instance generation
    in ``SignalBreak.__init__``.
    """
    round_active: bool = Field(default=True, description="Whether the exercise is still in progress")
    total_calls_used: int = Field(default=0, ge=0, description="Number of tool calls made so far")
    call_limit: int = Field(default=80, ge=1, description="Maximum total calls before timeout")
    prime_objective: str = Field(default="", description="The channel whose successful decryption ends the round")
    objective_complete: bool = Field(default=False, description="Whether the prime objective has been completed")

    # Channel data keyed by channel_id; generated from scratch if empty
    channels: Dict[str, ChannelInternal] = Field(default={}, description="All radio channels, keyed by channel_id")
    decrypted_channels: List[str] = Field(default=[], description="Channel IDs that have been successfully decrypted at least once")

    # Determinism seed — used only at generation time; carried in state for replay
    seed: int = Field(default=42, ge=0, description="Internal seed for deterministic generation")


DATABASE_SCHEMA = [
    ChannelInternal,
    InterceptedMessage,
    DecryptionAttempt,
    SignalBreakState,
]


# ──────────────────────────────────────────────────────────────────────
# Environment Class
# ──────────────────────────────────────────────────────────────────────

class SignalBreak:
    """Signals-intelligence desk: intercept, analyse, decrypt radio channels."""

    def __init__(self, config: dict):
        """Initialise the environment; ALL mutable state lives in ``self.config``.

        Args:
            config: A dictionary that either contains a full ``SignalBreakState``
                    (for replay) or is empty (triggers instance generation). May
                    also include a ``"seed"`` key for deterministic generation.
        """
        self.config = SignalBreakState(**config)
        # If no channels were provided, generate a fresh instance
        if not self.config.channels:
            seed = config.get("seed", 42)
            self._generate_instance(seed)

    # ── Internal helpers ──────────────────────────────────────────────

    def _vigenere_encrypt(self, plaintext: str, key: str) -> str:
        """Encrypt plaintext (A–Z) with Vigenère using *key*."""
        result: List[str] = []
        klen = len(key)
        for i, ch in enumerate(plaintext):
            p = ord(ch) - 65
            k = ord(key[i % klen]) - 65
            result.append(chr((p + k) % 26 + 65))
        return "".join(result)

    def _vigenere_decrypt(self, ciphertext: str, key: str) -> str:
        """Decrypt ciphertext (A–Z) with Vigenère using *key*."""
        result: List[str] = []
        klen = len(key)
        for i, ch in enumerate(ciphertext):
            c = ord(ch) - 65
            k = ord(key[i % klen]) - 65
            result.append(chr((c - k) % 26 + 65))
        return "".join(result)

    def _compute_checksum(self, body: str) -> str:
        """Compute the 4-letter checksum trailer for a plaintext *body*."""
        total = sum(ord(ch) - 65 for ch in body)
        letter = chr((total % 26) + 65)
        return letter * 4

    def _generate_full_plaintext(self, body: str) -> str:
        """Append the checksum trailer to the message *body*."""
        return body + self._compute_checksum(body)

    def _generate_ciphertext(self, rng: random.Random, key: str) -> str:
        """Generate a random ciphertext by encrypting a random message under *key*."""
        body = rng.choice(MESSAGE_BANK)
        full_pt = self._generate_full_plaintext(body)
        return self._vigenere_encrypt(full_pt, key)

    def _generate_instance(self, seed: int) -> None:
        """Deterministically generate a full instance from *seed*."""
        rng = random.Random(seed)
        self.config.seed = seed

        # 1. Decide number of channels (3–6)
        num_channels = rng.randint(3, 6)

        # 2. Pick channel names without replacement
        pool = list(CHANNEL_NAMES_POOL)
        rng.shuffle(pool)
        channel_ids = pool[:num_channels]

        # 3. Decide key groups (1 or 2)
        num_groups = rng.randint(1, 2)

        # 4. Assign each channel to a group, splitting as evenly as possible
        group_assignments: List[int] = []
        for i in range(num_channels):
            if num_groups == 1:
                group_assignments.append(1)
            else:
                group_assignments.append(1 if i < (num_channels + 1) // 2 else 2)
        rng.shuffle(group_assignments)

        # 5. Generate key for each group
        group_keys: Dict[int, str] = {}
        group_key_lengths: Dict[int, int] = {}
        for g in set(group_assignments):
            kw = rng.choice(KEY_WORD_BANK)
            group_keys[g] = kw
            group_key_lengths[g] = len(kw)

        # 6. Build channels
        channels: Dict[str, ChannelInternal] = {}
        for cid, g in zip(channel_ids, group_assignments):
            key = group_keys[g]
            ct = self._generate_ciphertext(rng, key)
            channels[cid] = ChannelInternal(
                channel_id=cid,
                is_active=True,
                ciphertext=ct,
                ciphertext_length=len(ct),
                timestamp=0,
                key_length=group_key_lengths[g],
                key=key,
                successful_decrypts=0,
                rotation_threshold=rng.randint(3, 5),
                key_group=g,
            )

        # 7. Pick prime objective
        prime_obj = rng.choice(channel_ids)

        self.config.channels = channels
        self.config.prime_objective = prime_obj
        self.config.round_active = True
        self.config.total_calls_used = 0
        self.config.call_limit = 80
        self.config.decrypted_channels = []
        self.config.objective_complete = False

    def _increment_calls(self) -> None:
        """Increment call counter; mark round as failed if limit reached."""
        self.config.total_calls_used += 1
        if self.config.total_calls_used >= self.config.call_limit:
            self.config.round_active = False

    def _get_active_channel(self, channel_id: str) -> Optional[ChannelInternal]:
        """Return the channel or ``None`` if unknown / inactive."""
        ch = self.config.channels.get(channel_id)
        if ch is None:
            return None
        if not ch.is_active:
            return None
        return ch

    def _rotate_key_for_group(self, group_id: int, rng: random.Random) -> None:
        """Rotate the key for all channels in *group_id* to a new random key.

        All channels in the group share the same new key.
        """
        # Pick a new key (could be same length or different)
        new_key = rng.choice(KEY_WORD_BANK)
        new_key_length = len(new_key)

        for ch in self.config.channels.values():
            if ch.key_group == group_id:
                ch.key = new_key
                ch.key_length = new_key_length
                ch.successful_decrypts = 0
                # Regenerate ciphertext
                new_ct = self._generate_ciphertext(rng, new_key)
                ch.ciphertext = new_ct
                ch.ciphertext_length = len(new_ct)
                ch.timestamp = self.config.total_calls_used

    # ── Tools ─────────────────────────────────────────────────────────

    @tool
    def fetch_intercept(self, channel_id: str) -> dict:
        """Fetch the current intercepted ciphertext for a channel.

        Args:
            channel_id: The codename of the channel to intercept (e.g. ``"ALPHA"``).

        Returns:
            A dict with ``channel_id``, ``ciphertext``, ``ciphertext_length``,
            and ``timestamp`` (the call number of this fetch). On error returns
            an ``error`` key.
        """
        self._increment_calls()

        ch = self.config.channels.get(channel_id)
        if ch is None:
            available = sorted(self.config.channels.keys())
            return {"error": f"Unknown channel: {channel_id}. Available channels: {available}"}
        if not ch.is_active:
            return {"error": f"Channel {channel_id} is off the air."}

        ch.timestamp = self.config.total_calls_used
        return {
            "channel_id": ch.channel_id,
            "ciphertext": ch.ciphertext,
            "ciphertext_length": ch.ciphertext_length,
            "timestamp": ch.timestamp,
        }

    @tool
    def search_repeats(self, channel_id: str, min_length: int) -> dict:
        """Scan a channel's ciphertext for repeated substrings (Kasiski examination).

        Finds every substring of length >= *min_length* that appears multiple times
        in the current ciphertext and returns their occurrence positions and distances
        between consecutive occurrences. Statistically spurious repeats are filtered out.

        Args:
            channel_id: The channel to analyse.
            min_length: Minimum substring length to search for (3–6 inclusive).

        Returns:
            A dict with ``channel_id``, ``min_length``, ``repeats`` (list of
            ``{substring, occurrences, distances}``), and ``total_repeat_groups``.
        """
        self._increment_calls()

        # Validate channel
        ch = self._get_active_channel(channel_id)
        if ch is None:
            available = sorted(self.config.channels.keys())
            if channel_id in self.config.channels and not self.config.channels[channel_id].is_active:
                return {"error": f"Channel {channel_id} is off the air."}
            return {"error": f"Unknown channel: {channel_id}. Available channels: {available}"}

        if not isinstance(min_length, int) or min_length < 3 or min_length > 6:
            return {"error": "min_length must be between 3 and 6."}

        ct = ch.ciphertext
        n = len(ct)
        repeats: List[dict] = []

        # Hash table: substring -> list of positions
        pos_map: Dict[str, List[int]] = {}

        # Scan all substrings of length >= min_length (up to 12 for practicality)
        for length in range(min_length, 13):
            for start in range(n - length + 1):
                sub = ct[start:start + length]
                if sub not in pos_map:
                    pos_map[sub] = []
                pos_map[sub].append(start)

        # Filter and build result
        for sub, positions in pos_map.items():
            if len(sub) < min_length:
                continue
            if len(positions) < 2:
                continue
            # Statistical filter: expected frequency = N / 26^L
            L = len(sub)
            expected = n / (26 ** L)
            # Keep if count is very likely non-coincidental (actual >> expected)
            if len(positions) <= max(1, int(expected * 2.0)):
                # For shorter substrings, be more permissive (L=3, expected ~0.02 in 500 chars)
                # For longer ones the expected is tiny so any repeat is meaningful
                if L <= 3 and len(positions) < 2:
                    continue
                # If expected is >= 1, filter more strictly
                if expected >= 0.5 and len(positions) < math.ceil(expected * 3):
                    continue

            positions.sort()
            distances = [
                positions[i + 1] - positions[i]
                for i in range(len(positions) - 1)
            ]
            repeats.append({
                "substring": sub,
                "occurrences": positions,
                "distances": distances,
            })

        # Sort by first occurrence for deterministic output
        repeats.sort(key=lambda r: (r["occurrences"][0], r["substring"]))

        return {
            "channel_id": channel_id,
            "min_length": min_length,
            "repeats": repeats,
            "total_repeat_groups": len(repeats),
        }

    @tool
    def frequency_report(self, channel_id: str, stride: int) -> dict:
        """Compute column-wise letter-frequency histograms (coset analysis).

        Splits the ciphertext into *stride* columns (cosets) by taking every
        *stride*-th letter. Returns per-column histograms and the average
        Index of Coincidence. Histograms show a shifted English distribution
        only when *stride* matches the true key length.

        Args:
            channel_id: The channel to analyse.
            stride: Assumed key length (1–15 inclusive). Number of columns.

        Returns:
            A dict with ``channel_id``, ``stride``, ``columns`` (list of
            ``{column_index, letter_counts, total_letters}``), and
            ``index_of_coincidence_average``.
        """
        self._increment_calls()

        ch = self._get_active_channel(channel_id)
        if ch is None:
            available = sorted(self.config.channels.keys())
            if channel_id in self.config.channels and not self.config.channels[channel_id].is_active:
                return {"error": f"Channel {channel_id} is off the air."}
            return {"error": f"Unknown channel: {channel_id}. Available channels: {available}"}

        if not isinstance(stride, int) or stride < 1 or stride > 15:
            return {"error": "stride must be between 1 and 15."}

        ct = ch.ciphertext
        n = len(ct)

        # Build columns (cosets)
        columns: List[dict] = []
        total_ic = 0.0

        for col_idx in range(stride):
            # Collect letters for this column
            col_letters: List[str] = []
            for pos in range(col_idx, n, stride):
                col_letters.append(ct[pos])

            total_letters = len(col_letters)
            counts: Dict[str, int] = {chr(i + 65): 0 for i in range(26)}
            for letter in col_letters:
                counts[letter] = counts.get(letter, 0) + 1

            # Index of Coincidence for this column
            if total_letters > 1:
                ic_numer = sum(c * (c - 1) for c in counts.values())
                ic_denom = total_letters * (total_letters - 1)
                col_ic = ic_numer / ic_denom if ic_denom > 0 else 0.0
            else:
                col_ic = 0.0
            total_ic += col_ic

            columns.append({
                "column_index": col_idx,
                "letter_counts": counts,
                "total_letters": total_letters,
            })

        avg_ic = total_ic / stride if stride > 0 else 0.0

        return {
            "channel_id": channel_id,
            "stride": stride,
            "columns": columns,
            "index_of_coincidence_average": round(avg_ic, 4),
        }

    @tool
    def submit_decryption(self, channel_id: str, key_guess: str) -> dict:
        """Submit a guessed key to decrypt the channel's current ciphertext.

        Decrypts using Vigenère and validates a 4-letter checksum trailer embedded
        at the end of the plaintext. On success the full message body (minus
        trailer) is returned. If the channel is the prime objective and the
        decryption is correct, the round ends. After a successful decrypt, the
        channel's key may silently rotate if the hidden rotation threshold is met.

        Args:
            channel_id: The channel to decrypt.
            key_guess: The guessed key word (letters A–Z only, 1–15 characters).

        Returns:
            On success: ``{channel_id, success=true, plaintext, key_used,
            objective_complete}``.
            On failure: ``{channel_id, success=false, objective_complete,
            trailer_check="FAILED"}``.
            On error: ``{error: ...}``.
        """
        self._increment_calls()

        ch = self.config.channels.get(channel_id)
        if ch is None:
            available = sorted(self.config.channels.keys())
            return {"error": f"Unknown channel: {channel_id}. Available channels: {available}"}
        if not ch.is_active:
            return {"error": f"Channel {channel_id} is off the air."}

        # Validate key_guess
        if not isinstance(key_guess, str) or not key_guess.strip():
            return {"error": "key_guess must contain only letters A-Z."}

        # Clean: uppercase, strip non-alpha
        clean_key = re.sub(r"[^A-Za-z]", "", key_guess).upper()
        if len(clean_key) == 0:
            return {"error": "key_guess must contain only letters A-Z."}
        if len(clean_key) > 15:
            return {"error": "key_guess must be between 1 and 15 characters."}

        # Decrypt
        plaintext = self._vigenere_decrypt(ch.ciphertext, clean_key)

        # Validate checksum: last 4 letters are the trailer
        if len(plaintext) < 5:
            # Too short to have a body + trailer
            return {
                "channel_id": channel_id,
                "success": False,
                "objective_complete": False,
                "trailer_check": "FAILED",
            }

        body = plaintext[:-4]
        trailer = plaintext[-4:]
        expected_trailer = self._compute_checksum(body)

        if trailer != expected_trailer:
            return {
                "channel_id": channel_id,
                "success": False,
                "objective_complete": False,
                "trailer_check": "FAILED",
            }

        # ── Successful decryption ──
        ch.successful_decrypts += 1

        # Mark as decrypted
        if channel_id not in self.config.decrypted_channels:
            self.config.decrypted_channels.append(channel_id)

        # Check prime objective
        obj_complete = (channel_id == self.config.prime_objective)
        if obj_complete:
            self.config.objective_complete = True
            self.config.round_active = False
            ch.is_active = False

        result = {
            "channel_id": channel_id,
            "success": True,
            "plaintext": body,
            "key_used": clean_key,
            "objective_complete": obj_complete,
        }

        # ── Key rotation check ──
        if ch.successful_decrypts >= ch.rotation_threshold:
            # Rotate key for the entire key group
            group_id = ch.key_group
            # Seed the RNG deterministically from the current state so that
            # replay yields the same rotation outcome.
            rng = random.Random(self.config.seed + ch.successful_decrypts * 1000 + (ord(channel_id[0]) if channel_id else 0))
            self._rotate_key_for_group(group_id, rng)

        return result

    @tool
    def status(self) -> dict:
        """Return a snapshot of the current environment state.

        No side effects besides incrementing the call counter.

        Returns:
            A dict with ``round_active``, ``total_calls_used``, ``call_limit``,
            ``calls_remaining``, ``active_channels``, ``decrypted_channels``,
            ``prime_objective``, and ``objective_complete``.
        """
        self._increment_calls()

        active = sorted([cid for cid, ch in self.config.channels.items() if ch.is_active])
        decrypted = sorted(self.config.decrypted_channels)
        remaining = max(0, self.config.call_limit - self.config.total_calls_used)

        return {
            "round_active": self.config.round_active,
            "total_calls_used": self.config.total_calls_used,
            "call_limit": self.config.call_limit,
            "calls_remaining": remaining,
            "active_channels": active,
            "decrypted_channels": decrypted,
            "prime_objective": self.config.prime_objective,
            "objective_complete": self.config.objective_complete,
        }


TOOL_CLASS = SignalBreak
