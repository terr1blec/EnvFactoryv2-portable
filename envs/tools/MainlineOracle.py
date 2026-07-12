from pydantic import BaseModel, Field
from typing import List, Dict, Optional, Tuple
import random as _random

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Card utilities (deterministic, no hash() / set iteration)
# ---------------------------------------------------------------------------

RANK_MAP = {
    "A": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6, "7": 7,
    "8": 8, "9": 9, "10": 10, "J": 11, "Q": 12, "K": 13,
}
RANK_REV = {1: "A", 2: "2", 3: "3", 4: "4", 5: "5", 6: "6",
            7: "7", 8: "8", 9: "9", 10: "10", 11: "J", 12: "Q", 13: "K"}

SUIT_MAP = {"C": "clubs", "D": "diamonds", "H": "hearts", "S": "spades"}
SUIT_REV = {"clubs": "C", "diamonds": "D", "hearts": "H", "spades": "S"}
COLOR_MAP = {"clubs": "black", "spades": "black", "diamonds": "red", "hearts": "red"}

# All 52 card dicts (immutable lookup table, sorted by rank then suit for determinism)
_ALL_CARDS: List[Dict] = []
for rank_num in range(1, 14):
    for sname in ("clubs", "diamonds", "hearts", "spades"):
        label = RANK_REV[rank_num] + SUIT_REV[sname]
        _ALL_CARDS.append({
            "rank": rank_num,
            "suit_name": sname,
            "color": COLOR_MAP[sname],
            "label": label,
        })


def _parse_card(label: str) -> Optional[Dict]:
    """Parse a card label into a dict with rank, suit_name, color, label.

    Returns None if the label does not correspond to a valid 52-card deck card.
    """
    lu = label.strip().upper()
    if len(lu) == 2:
        rank_str, suit_char = lu[0], lu[1]
    elif len(lu) == 3 and lu[:2] == "10":
        rank_str, suit_char = "10", lu[2]
    else:
        return None
    rank = RANK_MAP.get(rank_str)
    suit_name = SUIT_MAP.get(suit_char)
    if rank is None or suit_name is None:
        return None
    return {"rank": rank, "suit_name": suit_name,
            "color": COLOR_MAP[suit_name], "label": lu}


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class Card(BaseModel):
    """A single playing card value object."""
    rank: int = Field(..., ge=1, le=13, description="Numeric rank (A=1 .. K=13)")
    suit_name: str = Field(..., pattern=r"^(clubs|diamonds|hearts|spades)$",
                           description="Suit of the card")
    color: str = Field(..., pattern=r"^(red|black)$",
                       description="Derived colour from suit")
    label: str = Field(..., description="Compact display string, e.g. AH, 10S, KD")


class MainlineCard(BaseModel):
    """An accepted card with its sideline of rejections."""
    card_label: str = Field(..., description="Label of the accepted card")
    sideline: List[str] = Field(default=[], description="Labels of rejected cards at this position")


class GameState(BaseModel):
    """Top-level scenario model holding the full MainlineOracle state.

    Every field has a default so that GameState({}) yields a valid state
    (alternating-colors rule, pre-seeded starter card).
    """
    secret_rule: str = Field(
        default="color != prev_color",
        description="Hidden rule DSL expression (never exposed to agent)",
        exclude=True,
    )
    canonical_description: str = Field(
        default="Alternating colors",
        description="Human-readable rule description (never exposed to agent)",
        exclude=True,
    )
    mainline: List[MainlineCard] = Field(
        default=[],
        description="Ordered sequence of accepted cards (seeded with starter at init)"
    )
    last_play_accepted: bool = Field(
        default=False,
        description="Whether the most recent play_card was accepted"
    )
    round_active: bool = Field(
        default=True,
        description="Whether the round is still in progress"
    )
    turn_number: int = Field(
        default=0, ge=0,
        description="Total play attempts so far (accepted + rejected)"
    )
    n_accepted: int = Field(
        default=0, ge=0,
        description="Number of accepted cards (mainline length)"
    )

    model_config = {"validate_assignment": True}


DATABASE_SCHEMA = [Card, MainlineCard, GameState]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class MainlineOracle:
    """Single-agent inductive-logic card game (Eleusis Express adaptation).

    ALL mutable state lives in self.config (a GameState instance).
    """

    def __init__(self, config: dict):
        self.config = GameState(**config)

        # If no starter card was provided, seed one deterministically.
        if not self.config.mainline:
            self._seed_starter()

        # Build a deterministic RNG seed from the secret rule string.
        seed = 0
        for ch in self.config.secret_rule:
            seed = (seed * 31 + ord(ch)) & 0x7FFFFFFF
        self._rng = _random.Random(seed)

        # Pre-generate deterministic probe histories for rule equivalence checks.
        self._probe_histories: List[List[Dict]] = self._generate_probe_histories(50)

    # ------------------------------------------------------------------
    # Starter-card seeding
    # ------------------------------------------------------------------

    def _seed_starter(self) -> None:
        """Pick the first card from _ALL_CARDS that is valid under the secret rule
        with an empty mainline, and seed it as the starter."""
        for card in _ALL_CARDS:
            if self._eval_rule(self.config.secret_rule, card, [], [], []):
                self.config.mainline.append(
                    MainlineCard(card_label=card["label"], sideline=[])
                )
                self.config.n_accepted = 1
                return
        # Fallback (should never happen for any valid rule):
        self.config.mainline.append(
            MainlineCard(card_label=_ALL_CARDS[0]["label"], sideline=[])
        )
        self.config.n_accepted = 1

    # ------------------------------------------------------------------
    # Rule evaluation helpers
    # ------------------------------------------------------------------

    def _current_lists(self) -> Tuple[List[int], List[str], List[str]]:
        """Return (ranks, suits, colors) of all mainline cards."""
        ranks: List[int] = []
        suits: List[str] = []
        colors: List[str] = []
        for mlc in self.config.mainline:
            cd = _parse_card(mlc.card_label)
            if cd is not None:
                ranks.append(cd["rank"])
                suits.append(cd["suit_name"])
                colors.append(cd["color"])
        return ranks, suits, colors

    def _eval_rule(self, expr: str, card_dict: Dict,
                   ml_ranks: List[int], ml_suits: List[str],
                   ml_colors: List[str]) -> bool:
        """Evaluate a DSL expression safely.

        Returns False on any error (undefined variable, type error, etc.)
        so that rules referencing prev_* on an empty mainline degrade
        gracefully rather than crashing.
        """
        n = len(ml_ranks)
        prev_value = ml_ranks[-1] if n > 0 else None
        prev_suit = ml_suits[-1] if n > 0 else None
        prev_color = ml_colors[-1] if n > 0 else None

        namespace = {
            "value": card_dict["rank"],
            "suit": card_dict["suit_name"],
            "color": card_dict["color"],
            "prev_value": prev_value,
            "prev_suit": prev_suit,
            "prev_color": prev_color,
            "values": list(ml_ranks),
            "suits": list(ml_suits),
            "colors": list(ml_colors),
            "n": n,
            "abs": abs,
            "min": min,
            "max": max,
            "len": len,
            "sum": sum,
        }
        try:
            result = eval(expr, {"__builtins__": {}}, namespace)
            return bool(result)
        except Exception:
            return False

    def _eval_secret(self, card_dict: Dict) -> bool:
        """Evaluate the secret rule against the current mainline and a candidate card."""
        ranks, suits, colors = self._current_lists()
        return self._eval_rule(self.config.secret_rule, card_dict,
                               ranks, suits, colors)

    # ------------------------------------------------------------------
    # Probe history generation (deterministic)
    # ------------------------------------------------------------------

    def _generate_probe_histories(self, count: int) -> List[List[Dict]]:
        """Generate deterministic valid buildable sequences for rule comparison.

        Each returned history is a list of card dicts that are valid under
        the secret rule (every card accepted given the preceding ones).
        Uses self._rng which is seeded deterministically from the rule string.
        """
        histories: List[List[Dict]] = []
        cards_copy = list(_ALL_CARDS)

        for _ in range(count):
            self._rng.shuffle(cards_copy)
            history: List[Dict] = []
            # Pick first valid card (empty-history starter)
            for card in cards_copy:
                if self._eval_rule(self.config.secret_rule, card,
                                   [], [], []):
                    history.append(card)
                    break
            # Grow to length ~5
            for _ in range(4):
                placed = False
                for card in cards_copy:
                    ranks = [c["rank"] for c in history]
                    suits = [c["suit_name"] for c in history]
                    colors = [c["color"] for c in history]
                    if self._eval_rule(self.config.secret_rule, card,
                                       ranks, suits, colors):
                        history.append(card)
                        placed = True
                        break
                if not placed:
                    break
            histories.append(history)
        return histories

    # ------------------------------------------------------------------
    # Rule equivalence checking
    # ------------------------------------------------------------------

    def _check_rule_equivalence(self, guess_expr: str) -> bool:
        """Check whether guess_expr is functionally equivalent to the secret rule.

        Evaluates both on a fixed probe set covering the current mainline,
        truncated versions, and pre-generated histories.
        """
        current_ranks, current_suits, current_colors = self._current_lists()

        # Build a list of (ranks, suits, colors) histories to probe
        probe_histories: List[Tuple[List[int], List[str], List[str]]] = []

        # 1. Current mainline
        probe_histories.append((current_ranks, current_suits, current_colors))

        # 2. Truncated to length-1 (if length >= 2)
        if len(current_ranks) >= 2:
            probe_histories.append(
                (current_ranks[:-1], current_suits[:-1], current_colors[:-1])
            )

        # 3. Truncated to length-2 (if length >= 3)
        if len(current_ranks) >= 3:
            probe_histories.append(
                (current_ranks[:-2], current_suits[:-2], current_colors[:-2])
            )

        # 4. Pre-generated probe histories
        for hist in self._probe_histories:
            hist_ranks = [c["rank"] for c in hist]
            hist_suits = [c["suit_name"] for c in hist]
            hist_colors = [c["color"] for c in hist]
            probe_histories.append((hist_ranks, hist_suits, hist_colors))

        # For each history, test all 52 cards
        for ranks_h, suits_h, colors_h in probe_histories:
            for card in _ALL_CARDS:
                secret_result = self._eval_rule(
                    self.config.secret_rule, card,
                    ranks_h, suits_h, colors_h
                )
                guess_result = self._eval_rule(
                    guess_expr, card,
                    ranks_h, suits_h, colors_h
                )
                if secret_result != guess_result:
                    return False
        return True

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def play_card(self, card: str) -> dict:
        """Propose a card for the mainline.

        If the card satisfies the secret rule it is appended to the mainline
        (accepted); otherwise it is placed in the sideline of the last
        mainline card (rejected).

        Args:
            card: Card label, e.g. "AH", "10S", "KD". Case-insensitive.

        Returns:
            Dictionary with status, card, mainline_position,
            sideline_position, mainline_length, round_active.
        """
        if not self.config.round_active:
            return {
                "status": "error",
                "message": "The round is over. Start a new round.",
            }

        parsed = _parse_card(card)
        if parsed is None:
            return {
                "status": "error",
                "message": f"'{card}' is not a valid card.",
            }

        accepted = self._eval_secret(parsed)
        self.config.turn_number += 1

        if accepted:
            new_mlc = MainlineCard(card_label=parsed["label"], sideline=[])
            self.config.mainline.append(new_mlc)
            self.config.n_accepted = len(self.config.mainline)
            self.config.last_play_accepted = True
            return {
                "status": "accepted",
                "card": parsed["label"],
                "mainline_position": self.config.n_accepted - 1,
                "sideline_position": None,
                "mainline_length": self.config.n_accepted,
                "round_active": self.config.round_active,
            }
        else:
            self.config.mainline[-1].sideline.append(parsed["label"])
            self.config.last_play_accepted = False
            sideline_idx = len(self.config.mainline[-1].sideline) - 1
            return {
                "status": "rejected",
                "card": parsed["label"],
                "mainline_position": None,
                "sideline_position": sideline_idx,
                "mainline_length": self.config.n_accepted,
                "round_active": self.config.round_active,
            }

    @tool
    def view_table(self) -> dict:
        """Return a complete snapshot of the current layout.

        No side effects; state unchanged.

        Args:
            None

        Returns:
            Dictionary with mainline, sidelines, n_accepted, n_rejected,
            round_active, last_play_accepted.
        """
        mainline_labels: List[str] = []
        sidelines: List[List[str]] = []
        n_rejected = 0
        for mlc in self.config.mainline:
            mainline_labels.append(mlc.card_label)
            sidelines.append(list(mlc.sideline))
            n_rejected += len(mlc.sideline)

        return {
            "mainline": mainline_labels,
            "sidelines": sidelines,
            "n_accepted": self.config.n_accepted,
            "n_rejected": n_rejected,
            "round_active": self.config.round_active,
            "last_play_accepted": self.config.last_play_accepted,
        }

    @tool
    def declare_rule(self, guess: str) -> dict:
        """Submit a guessed rule expressed in the rule DSL.

        Precondition: the most recent play_card must have been accepted
        (last_play_accepted == True). If the precondition is not met, the
        call is refused with status 'not_allowed'.

        If the guess is syntactically invalid (cannot be evaluated), an
        error is returned. Otherwise, functional equivalence against the
        secret rule is checked on a fixed probe set.

        Args:
            guess: A Python boolean expression in the rule DSL using
                   variables: value, suit, color, prev_value, prev_suit,
                   prev_color, values, suits, colors, n.
                   Available functions: abs, min, max, len, sum.

        Returns:
            Dictionary with status, message, and round_active.
        """
        if not self.config.round_active:
            return {
                "status": "error",
                "message": "The round is over.",
                "round_active": False,
            }

        if not self.config.last_play_accepted:
            return {
                "status": "not_allowed",
                "message": "You can only declare a rule after a card you played "
                           "has been accepted. Play a correct card first.",
                "round_active": True,
            }

        # Validate syntax by compiling the expression and doing a dry-run eval
        try:
            compiled = compile(guess, "<rule>", "eval")
        except SyntaxError as exc:
            return {
                "status": "error",
                "message": f"Could not parse guess as a valid rule expression: {exc}",
                "round_active": True,
            }

        # Dry-run with a minimal namespace to catch NameError for undefined variables
        dry_ns = {
            "value": 1, "suit": "hearts", "color": "red",
            "prev_value": 1, "prev_suit": "hearts", "prev_color": "red",
            "values": [1], "suits": ["hearts"], "colors": ["red"],
            "n": 1,
            "abs": abs, "min": min, "max": max, "len": len, "sum": sum,
        }
        try:
            eval(compiled, {"__builtins__": {}}, dry_ns)
        except Exception as exc:
            return {
                "status": "error",
                "message": f"Could not parse guess as a valid rule expression: {exc}",
                "round_active": True,
            }

        # Functional equivalence check
        equivalent = self._check_rule_equivalence(guess)

        if equivalent:
            self.config.round_active = False
            return {
                "status": "correct",
                "message": "You have correctly deduced the rule! Round over.",
                "round_active": False,
            }
        else:
            self.config.last_play_accepted = False
            return {
                "status": "incorrect",
                "message": "That is not the secret rule. Play continues.",
                "round_active": True,
            }


TOOL_CLASS = MainlineOracle
