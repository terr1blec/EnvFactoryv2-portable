from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Tuple
import random
import string

from src.utils.decorator import tool

# =============================================================================
# Constants
# =============================================================================

KEY_WORD_BANK: List[str] = [
    "KEY", "BOY", "ION", "GO", "CAT", "ABCD", "BEADS", "LION", "PUB",
    "SYSTEM", "AMBROISE", "OCEAN", "RIVER", "DASHER", "COMET", "PRIME",
    "CLOUD", "ALPHA", "BRAVO", "DELTA",
]

MESSAGE_TEMPLATES: List[str] = [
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

CHANNEL_NAME_BANK: List[str] = [
    "ALPHA", "BRAVO", "CHARLIE", "DELTA", "ECHO", "FOXTROT", "GOLF", "HOTEL",
]

DEFAULT_INSTANCE_ID: str = "SIGNALBREAK-42"

# =============================================================================
# Cryptographic helpers (deterministic, pure functions)
# =============================================================================

def _compute_checksum(body: str) -> str:
    """Compute the 4-letter checksum trailer for a plaintext body.

    Sums (ord(c) - ord('A')) for each letter, takes the sum mod 26,
    and repeats that letter four times.
    """
    s: int = 0
    for c in body:
        s += ord(c) - ord('A')
    letter: str = chr((s % 26) + ord('A'))
    return letter * 4


def _vigenere_encrypt(plaintext: str, key: str) -> str:
    """Encrypt plaintext (A-Z only) under the Vigenère key word."""
    result: List[str] = []
    key_len: int = len(key)
    for i, c in enumerate(plaintext):
        p: int = ord(c) - ord('A')
        k: int = ord(key[i % key_len]) - ord('A')
        result.append(chr((p + k) % 26 + ord('A')))
    return ''.join(result)


def _vigenere_decrypt(ciphertext: str, key: str) -> str:
    """Decrypt ciphertext (A-Z only) under the Vigenère key word."""
    result: List[str] = []
    key_len: int = len(key)
    for i, c in enumerate(ciphertext):
        ci: int = ord(c) - ord('A')
        k: int = ord(key[i % key_len]) - ord('A')
        result.append(chr((ci - k) % 26 + ord('A')))
    return ''.join(result)


def _generate_plaintext(rng: random.Random, message_idx: int = None) -> str:
    """Generate a full plaintext (body + checksum trailer) using a message template."""
    if message_idx is None:
        message_idx = rng.randint(0, len(MESSAGE_TEMPLATES) - 1)
    body: str = MESSAGE_TEMPLATES[message_idx]
    checksum: str = _compute_checksum(body)
    return body + checksum


def _compute_index_of_coincidence(letter_counts: Dict[str, int], total: int) -> float:
    """Compute the Index of Coincidence for a frequency distribution."""
    if total <= 1:
        return 0.0
    numerator: int = 0
    for count in letter_counts.values():
        numerator += count * (count - 1)
    return numerator / (total * (total - 1))


# =============================================================================
# Database Schema — Pydantic v2 models
# =============================================================================

class Channel(BaseModel):
    """A single radio channel with its hidden cryptographic state."""
    channel_id: str = Field(..., description="Unique channel codename, e.g. ALPHA, BRAVO")
    is_active: bool = Field(default=True, description="Whether the channel is still transmitting")
    ciphertext: str = Field(default="", description="The full current intercepted ciphertext (200-500 uppercase letters)")
    key_length: int = Field(default=5, ge=3, le=12, description="Length of the hidden Vigenère key word (never exposed)")
    key: str = Field(default="", description="The key word itself (never exposed to agent)")
    successful_decrypts: int = Field(default=0, ge=0, description="Count of successful submit_decryption calls (never exposed)")
    rotation_threshold: int = Field(default=3, ge=3, le=5, description="Number of successful decrypts before key rotates (never exposed)")
    last_successful_key: str = Field(default="", description="Last key that successfully decrypted this channel (idempotency guard)")
    last_ciphertext_on_success: str = Field(default="", description="Ciphertext at time of last successful decrypt (idempotency guard)")
    key_group: int = Field(default=1, ge=1, le=2, description="Group ID for key sharing (never exposed)")
    current_message_idx: int = Field(default=0, ge=0, description="Index into MESSAGE_TEMPLATES for current plaintext")


class SignalBreakState(BaseModel):
    """Top-level state model holding the complete signals-intelligence environment."""
    instance_id: str = Field(default=DEFAULT_INSTANCE_ID, description="Unique instance identifier used as RNG seed")
    channels: Dict[str, Channel] = Field(default={}, description="Active radio channels keyed by channel_id")
    prime_objective: str = Field(default="", description="Channel whose successful decryption ends the round")
    round_active: bool = Field(default=True, description="Whether the exercise is still in progress")
    total_calls: int = Field(default=0, ge=0, description="Total number of tool calls made so far")
    call_limit: int = Field(default=80, ge=1, description="Maximum total calls allowed before timeout")
    decrypted_channels: List[str] = Field(default=[], description="Channels that have been successfully decrypted at least once")
    rng_counter: int = Field(default=0, ge=0, description="Internal counter for deterministic pseudo-randomness")


DATABASE_SCHEMA = [Channel, SignalBreakState]


# =============================================================================
# Environment Class
# =============================================================================

class SignalBreak:
    """A signals-intelligence desk environment for Vigenère cryptanalysis.

    The agent monitors radio channels, fetches encrypted intercepts, performs
    Kasiski examination and frequency analysis to recover the key, and submits
    decryptions — all while managing a call budget and coping with key rotation.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = SignalBreakState(**config)
        if not self.config.channels:
            self._generate_instance()

    # ------------------------------------------------------------------
    # RNG helpers (deterministic, reconstructable from config)
    # ------------------------------------------------------------------

    def _next_rng(self) -> random.Random:
        """Create a deterministic RNG seeded from instance_id and the internal counter, then advance the counter."""
        seed_str: str = f"{self.config.instance_id}:{self.config.rng_counter}"
        self.config.rng_counter += 1
        return random.Random(seed_str)

    # ------------------------------------------------------------------
    # Instance generation (called once at init when config is empty)
    # ------------------------------------------------------------------

    def _generate_instance(self) -> None:
        """Generate a full set of channels, keys, ciphertexts deterministically from instance_id."""
        rng: random.Random = random.Random(self.config.instance_id)

        # Determine number of channels (3-6)
        num_channels: int = rng.randint(3, 6)

        # Pick channel names from the bank (shuffle then take first num_channels)
        bank_copy: List[str] = list(CHANNEL_NAME_BANK)
        rng.shuffle(bank_copy)
        chosen_names: List[str] = bank_copy[:num_channels]
        chosen_names.sort()  # deterministic ordering

        # Determine key groups: 1 or 2
        num_groups: int = rng.randint(1, 2)

        # Assign each channel to a group
        group_assignments: List[int] = []
        for i in range(num_channels):
            if num_groups == 1:
                group_assignments.append(1)
            else:
                group_assignments.append(1 if i < (num_channels + 1) // 2 else 2)
        rng.shuffle(group_assignments)

        # Generate one key per group (same key word, same length within a group)
        group_keys: Dict[int, str] = {}
        group_key_lengths: Dict[int, int] = {}
        for g in set(group_assignments):
            # Pick a random key word from the bank
            kw: str = rng.choice(KEY_WORD_BANK)
            group_keys[g] = kw
            group_key_lengths[g] = len(kw)

        # Pick rotation thresholds for each channel
        rotation_thresholds: List[int] = [rng.randint(3, 5) for _ in range(num_channels)]

        # Pick message indices for each channel
        message_indices: List[int] = [rng.randint(0, len(MESSAGE_TEMPLATES) - 1) for _ in range(num_channels)]

        # Prime objective: pick one channel at random
        prime_idx: int = rng.randint(0, num_channels - 1)

        # Build channels
        channels_dict: Dict[str, Channel] = {}
        for i, cname in enumerate(chosen_names):
            g: int = group_assignments[i]
            key: str = group_keys[g]
            key_len: int = group_key_lengths[g]
            msg_idx: int = message_indices[i]
            plaintext: str = _generate_plaintext(rng, msg_idx)
            ciphertext: str = _vigenere_encrypt(plaintext, key)

            channel = Channel(
                channel_id=cname,
                is_active=True,
                ciphertext=ciphertext,
                key_length=key_len,
                key=key,
                successful_decrypts=0,
                rotation_threshold=rotation_thresholds[i],
                key_group=g,
                current_message_idx=msg_idx,
            )
            channels_dict[cname] = channel

        self.config.channels = channels_dict
        self.config.prime_objective = chosen_names[prime_idx]
        self.config.decrypted_channels = []
        self.config.round_active = True
        # rng_counter already set to 0 by default; generation used the instance_id directly

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_channel(self, channel_id: str) -> Optional[Channel]:
        """Return the channel object or None if unknown."""
        return self.config.channels.get(channel_id)

    def _check_round_active(self) -> Optional[dict]:
        """If round is over, return an error dict. Otherwise None.

        This is a read-only predicate — no state mutation.
        """
        if not self.config.round_active:
            return {"error": "The round is no longer active."}
        return None

    def _increment_calls(self) -> Optional[dict]:
        """Increment total_calls; if limit reached, end round and return error."""
        self.config.total_calls += 1
        if self.config.total_calls >= self.config.call_limit:
            self.config.round_active = False
            return {"error": "Call limit reached. Round over."}
        return None

    def _rotate_key_group(self, channel: Channel) -> None:
        """Silently rotate the key for ALL channels in the same key_group as
        the given channel. All channels in the group get the same new key word
        but different ciphertexts. This implements the cross-channel rotation
        side-effect (Rule G5)."""
        rng: random.Random = self._next_rng()

        group_id: int = channel.key_group

        # Pick a single new key word for the entire group
        new_key: str = rng.choice(KEY_WORD_BANK)
        new_key_len: int = len(new_key)

        # Rotate every channel in this key group
        for ch in self.config.channels.values():
            if ch.key_group != group_id:
                continue
            if not ch.is_active:
                continue

            ch.key = new_key
            ch.key_length = new_key_len

            # Reset decrypt counter and idempotency tracking for each channel
            ch.successful_decrypts = 0
            ch.last_successful_key = ""
            ch.last_ciphertext_on_success = ""

            # Pick a new message (different from the channel's current message)
            old_idx: int = ch.current_message_idx
            new_idx: int = rng.randint(0, len(MESSAGE_TEMPLATES) - 1)
            if len(MESSAGE_TEMPLATES) > 1:
                while new_idx == old_idx:
                    new_idx = rng.randint(0, len(MESSAGE_TEMPLATES) - 1)
            ch.current_message_idx = new_idx

            # Generate new ciphertext for this channel
            plaintext: str = _generate_plaintext(rng, new_idx)
            ch.ciphertext = _vigenere_encrypt(plaintext, new_key)

    # ------------------------------------------------------------------
    # Agent tools
    # ------------------------------------------------------------------

    @tool
    def fetch_intercept(self, channel_id: str) -> dict:
        """Fetch the full current ciphertext for a given channel.

        Returns the ciphertext and metadata. If the channel's key has rotated
        since the last fetch, the ciphertext reflects the new key.

        Args:
            channel_id: Channel codename to intercept.

        Returns:
            Dictionary with channel_id, ciphertext, ciphertext_length, and timestamp.
        """
        err = self._check_round_active()
        if err:
            return err

        channel: Optional[Channel] = self._get_channel(channel_id)
        if channel is None:
            available: str = ", ".join(sorted(self.config.channels.keys()))
            return {"error": f"Unknown channel: {channel_id}. Available channels: [{available}]"}

        if not channel.is_active:
            return {"error": f"Channel {channel_id} is off the air."}

        call_err = self._increment_calls()
        if call_err:
            return call_err

        return {
            "channel_id": channel.channel_id,
            "ciphertext": channel.ciphertext,
            "ciphertext_length": len(channel.ciphertext),
            "timestamp": self.config.total_calls,
        }

    @tool
    def search_repeats(self, channel_id: str, min_length: int) -> dict:
        """Scan a channel's ciphertext for repeated substrings (Kasiski examination).

        Identifies substrings of length >= min_length that appear more than once,
        and records their occurrence positions and pairwise distances between
        consecutive occurrences. Filters out statistically spurious repeats.

        Args:
            channel_id: Channel codename to search.
            min_length: Minimum substring length to consider (must be 3-6).

        Returns:
            Dictionary with channel_id, min_length, repeats list, and total_repeat_groups.
        """
        err = self._check_round_active()
        if err:
            return err

        channel: Optional[Channel] = self._get_channel(channel_id)
        if channel is None:
            available: str = ", ".join(sorted(self.config.channels.keys()))
            return {"error": f"Unknown channel: {channel_id}. Available channels: [{available}]"}

        if not channel.is_active:
            return {"error": f"Channel {channel_id} is off the air."}

        if not (3 <= min_length <= 6):
            return {"error": "min_length must be between 3 and 6."}

        call_err = self._increment_calls()
        if call_err:
            return call_err

        ciphertext: str = channel.ciphertext
        L: int = len(ciphertext)

        # Build a map of substring -> list of occurrence positions
        substring_positions: Dict[str, List[int]] = {}
        for start in range(L - min_length + 1):
            sub: str = ciphertext[start:start + min_length]
            if sub not in substring_positions:
                substring_positions[sub] = []
            substring_positions[sub].append(start)

        # Filter: keep only substrings that appear at least 2 times
        # Also apply a statistical filter: keep if actual count > expected count threshold
        repeats: List[dict] = []
        for sub, positions in substring_positions.items():
            if len(positions) < 2:
                continue

            # Statistical filter: compute expected count in random text
            # probability of specific n-gram = (1/26)^min_length
            # expected occurrences = (L - min_length + 1) * (1/26)^min_length
            expected: float = (L - min_length + 1) * (1.0 / (26 ** min_length))

            # If expected is very low (< 0.1), the repeat is almost certainly meaningful
            # If expected is higher, require actual count to be at least 2x expected
            if expected >= 0.1 and len(positions) < max(2, int(expected * 2)):
                continue

            # Compute distances between consecutive positions
            distances: List[int] = []
            for j in range(1, len(positions)):
                distances.append(positions[j] - positions[j - 1])

            repeats.append({
                "substring": sub,
                "occurrences": positions,
                "distances": distances,
            })

        # Sort repeats by first occurrence position for stable output
        repeats.sort(key=lambda r: r["occurrences"][0])

        return {
            "channel_id": channel.channel_id,
            "min_length": min_length,
            "repeats": repeats,
            "total_repeat_groups": len(repeats),
        }

    @tool
    def frequency_report(self, channel_id: str, stride: int) -> dict:
        """Compute per-column letter-frequency histograms for the ciphertext.

        Divides the ciphertext into `stride` cosets by taking every stride-th
        letter starting at offsets 0..stride-1. Returns letter counts per column
        and the average Index of Coincidence.

        When stride equals the true key length, each column shows a shifted
        English distribution (IC ≈ 0.065). Otherwise histograms are near-uniform
        (IC ≈ 0.038).

        Args:
            channel_id: Channel codename to analyze.
            stride: Assumed key length (must be 1-15).

        Returns:
            Dictionary with channel_id, stride, columns (list of column data),
            and index_of_coincidence_average.
        """
        err = self._check_round_active()
        if err:
            return err

        channel: Optional[Channel] = self._get_channel(channel_id)
        if channel is None:
            available: str = ", ".join(sorted(self.config.channels.keys()))
            return {"error": f"Unknown channel: {channel_id}. Available channels: [{available}]"}

        if not channel.is_active:
            return {"error": f"Channel {channel_id} is off the air."}

        if not (1 <= stride <= 15):
            return {"error": "stride must be between 1 and 15."}

        call_err = self._increment_calls()
        if call_err:
            return call_err

        ciphertext: str = channel.ciphertext
        L: int = len(ciphertext)

        columns_data: List[dict] = []
        total_ic: float = 0.0

        # For each column (offset 0..stride-1)
        for offset in range(stride):
            # Collect letters at this offset with the given stride
            col_letters: List[str] = []
            for pos in range(offset, L, stride):
                col_letters.append(ciphertext[pos])

            # Build frequency histogram
            letter_counts: Dict[str, int] = {}
            for letter_ord in range(26):
                letter_counts[chr(letter_ord + ord('A'))] = 0
            for c in col_letters:
                letter_counts[c] = letter_counts.get(c, 0) + 1

            total: int = len(col_letters)
            ic: float = _compute_index_of_coincidence(letter_counts, total)
            total_ic += ic

            # Build ordered letter_counts dict (sorted by key for deterministic output)
            sorted_counts: Dict[str, int] = dict(sorted(letter_counts.items()))

            columns_data.append({
                "column_index": offset,
                "letter_counts": sorted_counts,
                "total_letters": total,
            })

        avg_ic: float = total_ic / stride if stride > 0 else 0.0
        # Round to 4 decimal places
        avg_ic = round(avg_ic, 4)

        return {
            "channel_id": channel.channel_id,
            "stride": stride,
            "columns": columns_data,
            "index_of_coincidence_average": avg_ic,
        }

    @tool
    def submit_decryption(self, channel_id: str, key_guess: str) -> dict:
        """Submit a key guess to decrypt the channel's current ciphertext.

        The decrypted plaintext must have a valid 4-letter checksum trailer
        computed from the message body. On success, returns the plaintext and
        may trigger key rotation if the channel's rotation threshold is met.

        Args:
            channel_id: Channel codename to decrypt.
            key_guess: The guessed key word (1-15 uppercase letters A-Z only).

        Returns:
            Dictionary with success status, plaintext (if successful), and
            objective_complete flag.
        """
        err = self._check_round_active()
        if err:
            return err

        channel: Optional[Channel] = self._get_channel(channel_id)
        if channel is None:
            available: str = ", ".join(sorted(self.config.channels.keys()))
            return {"error": f"Unknown channel: {channel_id}. Available channels: [{available}]"}

        if not channel.is_active:
            return {"error": f"Channel {channel_id} is off the air."}

        # Validate key_guess
        if not key_guess:
            return {"error": "key_guess must contain only letters A-Z."}

        # Convert to uppercase and strip non-alpha
        cleaned_key: List[str] = []
        for c in key_guess:
            if c.isalpha():
                cleaned_key.append(c.upper())
        key_guess_clean: str = ''.join(cleaned_key)

        if not key_guess_clean:
            return {"error": "key_guess must contain only letters A-Z."}

        if len(key_guess_clean) < 1 or len(key_guess_clean) > 15:
            return {"error": "key_guess must be between 1 and 15 characters."}

        call_err = self._increment_calls()
        if call_err:
            return call_err

        # Decrypt the ciphertext
        decrypted: str = _vigenere_decrypt(channel.ciphertext, key_guess_clean)

        # The last 4 characters are the checksum trailer
        if len(decrypted) < 4:
            return {
                "channel_id": channel.channel_id,
                "success": False,
                "objective_complete": False,
                "trailer_check": "FAILED",
            }

        body: str = decrypted[:-4]
        trailer: str = decrypted[-4:]
        expected_trailer: str = _compute_checksum(body)

        if trailer != expected_trailer:
            return {
                "channel_id": channel.channel_id,
                "success": False,
                "objective_complete": False,
                "trailer_check": "FAILED",
            }

        # Idempotency guard: if this exact key+ciphertext pair was already
        # submitted successfully, return success without mutating state.
        if (key_guess_clean == channel.last_successful_key and
                channel.ciphertext == channel.last_ciphertext_on_success):
            return {
                "channel_id": channel.channel_id,
                "success": True,
                "plaintext": body,
                "key_used": key_guess_clean,
                "objective_complete": (channel_id == self.config.prime_objective
                                        and not self.config.round_active),
            }

        # Record the successful key+ciphertext pair for idempotency
        channel.last_successful_key = key_guess_clean
        channel.last_ciphertext_on_success = channel.ciphertext

        # Success!
        channel.successful_decrypts += 1

        # Add to decrypted channels if not already present
        if channel_id not in self.config.decrypted_channels:
            self.config.decrypted_channels.append(channel_id)

        # Check if this is the prime objective
        objective_complete: bool = (channel_id == self.config.prime_objective)
        if objective_complete:
            self.config.round_active = False
            channel.is_active = False

        # Check for key rotation (rotate the whole key group)
        if channel.successful_decrypts >= channel.rotation_threshold:
            self._rotate_key_group(channel)

        return {
            "channel_id": channel.channel_id,
            "success": True,
            "plaintext": body,
            "key_used": key_guess_clean,
            "objective_complete": objective_complete,
        }

    @tool
    def status(self) -> dict:
        """Return the current environment summary.

        Shows round status, calls used/remaining, active channels, decrypted
        channels, and the prime objective.

        Args:
            None.

        Returns:
            Dictionary with round status and summary statistics.
        """
        call_err = self._increment_calls()
        if call_err:
            return call_err

        active_channels: List[str] = sorted([
            cid for cid, ch in self.config.channels.items() if ch.is_active
        ])

        return {
            "round_active": self.config.round_active,
            "total_calls_used": self.config.total_calls,
            "call_limit": self.config.call_limit,
            "calls_remaining": max(0, self.config.call_limit - self.config.total_calls),
            "active_channels": active_channels,
            "decrypted_channels": sorted(self.config.decrypted_channels),
            "prime_objective": self.config.prime_objective,
            "objective_complete": not self.config.round_active and self.config.prime_objective in self.config.decrypted_channels,
        }


TOOL_CLASS = SignalBreak
