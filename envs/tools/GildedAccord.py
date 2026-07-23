from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Tuple

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class Faction(BaseModel):
    """A faction seated at the Gilded Accord negotiations."""
    name: str = Field(..., description="Canonical short name for the faction (e.g. 'aurelian_merchants')")
    display_name: str = Field(..., description="Human-readable display name")

    # --- Hidden fields (excluded from serialisation) ---
    true_min: Dict[str, int] = Field(
        default={"trade_tariffs": 0, "mutual_defense": 0, "environmental_code": 0,
                 "cultural_autonomy": 0, "monetary_union": 0},
        exclude=True,
        description="Minimum acceptable value per issue (hidden)")
    true_max: Dict[str, int] = Field(
        default={"trade_tariffs": 100, "mutual_defense": 100, "environmental_code": 100,
                 "cultural_autonomy": 100, "monetary_union": 100},
        exclude=True,
        description="Maximum acceptable value per issue (hidden)")
    trust: int = Field(default=50, ge=0, le=100, exclude=True,
                       description="Trust level toward the player (hidden)")
    patience: int = Field(default=80, ge=0, le=100, exclude=True,
                          description="Patience remaining before walkout (hidden)")
    relationships: Dict[str, str] = Field(default={}, exclude=True,
                                          description="Known relationships with other factions (hidden)")

    # --- Visible fields ---
    reputation: int = Field(default=50, ge=0, le=100,
                            description="Public reputation score")
    is_present: bool = Field(default=True,
                             description="Whether the faction is still at the table")
    proposal_count: int = Field(default=0, ge=0,
                                description="How many proposals this faction has made this phase")


class Proposal(BaseModel):
    """A single proposal on the negotiation floor."""
    proposal_id: int = Field(..., ge=0, description="Unique proposal ID")
    proposer: str = Field(..., description="Name of the proposing faction")
    issue: str = Field(..., description="Issue key this proposal addresses")
    value: int = Field(..., ge=0, le=100, description="Proposed value (0-100)")
    supporting_factions: List[str] = Field(default=[], description="Factions that support this proposal")
    opposing_factions: List[str] = Field(default=[], description="Factions that oppose this proposal")
    status: str = Field(default="pending", description="Status: pending, accepted, rejected, tabled")


class TreatyTerm(BaseModel):
    """A ratified term in the treaty."""
    issue: str = Field(..., description="Issue key")
    value: int = Field(..., ge=0, le=100, description="Agreed value")
    ratified_in_phase: int = Field(..., ge=0, description="Phase when ratified")


class MeetingNote(BaseModel):
    """A single meeting outcome."""
    phase: int = Field(..., ge=0, description="Phase when meeting occurred")
    faction_name: str = Field(..., description="Faction met with")
    method: str = Field(..., description="Intelligence method used")
    finding: str = Field(..., description="Narrative finding text")


class GildedAccordState(BaseModel):
    """Top-level state for the Gilded Accord negotiation environment."""
    current_phase: int = Field(default=0, ge=0, description="Current negotiation phase (0-indexed)")
    max_phases: int = Field(default=5, ge=1, description="Maximum number of phases before deadline")
    factions: Dict[str, Faction] = Field(default={}, description="Factions at the table, keyed by name")
    proposals: List[Proposal] = Field(default=[], description="All proposals made so far")
    ratified_terms: List[TreatyTerm] = Field(default=[], description="Terms that have been ratified")
    meeting_notes: List[MeetingNote] = Field(default=[], description="Log of intelligence meetings")
    issues: List[str] = Field(
        default=["trade_tariffs", "mutual_defense", "environmental_code",
                 "cultural_autonomy", "monetary_union"],
        description="The five issues under negotiation")
    next_proposal_id: int = Field(default=1, ge=1, description="Counter for unique proposal IDs")
    meetings_this_phase: int = Field(default=0, ge=0, description="Meetings held in current phase")
    max_meetings_per_phase: int = Field(default=3, ge=1, description="Maximum meetings per phase")
    bribes_this_phase: int = Field(default=0, ge=0, description="Bribes used in current phase")
    max_bribes_per_phase: int = Field(default=2, ge=1, description="Maximum bribes per phase")
    player_reputation: int = Field(default=50, ge=0, le=100, description="Player's overall reputation")
    log: List[str] = Field(default=[], description="Game event log")


DATABASE_SCHEMA = [Faction, Proposal, TreatyTerm, MeetingNote, GildedAccordState]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class GildedAccord:
    """Negotiation environment for the Gilded Accord treaty."""

    def __init__(self, config: dict):
        self.config = GildedAccordState(**config)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _get_faction(self, name: str) -> Faction:
        """Return the faction object; raises if not found."""
        if name not in self.config.factions:
            raise ValueError(f"Unknown faction '{name}'. Known: {list(self.config.factions.keys())}")
        return self.config.factions[name]

    def _log(self, msg: str) -> None:
        self.config.log.append(msg)

    def _resolve_issue_index(self, issue: str) -> int:
        """Return the index of the issue in the issues list."""
        if issue not in self.config.issues:
            raise ValueError(f"Unknown issue '{issue}'. Valid: {self.config.issues}")
        return self.config.issues.index(issue)

    def _trust_max_offset(self, trust: int, bonus: int = 0) -> int:
        """Return the maximum offset based on trust thresholds.

        Higher trust yields smaller offset (more precise hints).
        bonus adjusts the offset further (negative = tighter).
        """
        if trust < 20:
            base = 12
        elif trust < 50:
            base = 8
        elif trust < 80:
            base = 4
        elif trust < 90:
            base = 2
        else:
            base = 0
        return max(0, base + bonus)

    def _generate_scholar_findings(self, faction: Faction, issue: str) -> str:
        """Return a narrative hint with an offset determined by the faction's trust."""
        import random
        rng = random.Random(f"{self.config.current_phase}_{faction.name}_{issue}_scholar")
        max_offset = self._trust_max_offset(faction.trust, bonus=0)
        lo = faction.true_min[issue]
        hi = faction.true_max[issue]
        offset_lo = max(0, lo + rng.randint(-max_offset, max_offset))
        offset_hi = min(100, hi + rng.randint(-max_offset, max_offset))
        if offset_lo > offset_hi:
            offset_lo, offset_hi = offset_hi, offset_lo
        return (f"A scholar from the {faction.display_name} delegation lets slip that their "
                f"acceptable range on {issue} is roughly {offset_lo}-{offset_hi}.")

    def _generate_bribe_findings(self, faction: Faction, issue: str) -> str:
        """Return a narrative hint with an offset determined by trust (tighter than scholar)."""
        import random
        rng = random.Random(f"{self.config.current_phase}_{faction.name}_{issue}_bribe")
        max_offset = self._trust_max_offset(faction.trust, bonus=-1)
        lo = faction.true_min[issue]
        hi = faction.true_max[issue]
        offset_lo = max(0, lo + rng.randint(-max_offset, max_offset))
        offset_hi = min(100, hi + rng.randint(-max_offset, max_offset))
        if offset_lo > offset_hi:
            offset_lo, offset_hi = offset_hi, offset_lo
        return (f"A functionary from the {faction.display_name} camp shares documents showing their "
                f"internal range on {issue} is approximately {offset_lo}-{offset_hi}.")

    def _generate_diplomat_findings(self, faction: Faction) -> str:
        """Return a general relationship hint."""
        rel_str = "; ".join(
            f"{other}: {status}"
            for other, status in sorted(faction.relationships.items())
        )
        if not rel_str:
            rel_str = "no strong relationships with other factions"
        return (f"The {faction.display_name} diplomat offers tea and gossip. "
                f"Currently they view: {rel_str}.")

    def _check_threshold(self, faction: Faction, proposed_value: int, issue: str) -> Tuple[bool, int]:
        """Check if a proposed value falls within the faction's hidden range.

        Returns (acceptable: bool, distance_from_ideal: int).
        """
        lo = faction.true_min[issue]
        hi = faction.true_max[issue]
        if lo <= proposed_value <= hi:
            # Inside range: check how close to the middle
            mid = (lo + hi) / 2
            return True, abs(proposed_value - mid)
        # Outside range: distance to nearest edge
        if proposed_value < lo:
            return False, lo - proposed_value
        return False, proposed_value - hi

    def _apply_patience_penalty(self, faction: Faction, amount: int = 10) -> Optional[str]:
        """Reduce patience; return walkout message if patience depleted."""
        faction.patience = max(0, faction.patience - amount)
        if faction.patience <= 0:
            faction.is_present = False
            return (f"The {faction.display_name} delegation has walked out in frustration! "
                    f"They are no longer at the negotiating table.")
        if faction.patience <= 20:
            return f"The {faction.display_name} delegation is growing very impatient."
        return None

    def _apply_trust_change(self, faction: Faction, delta: int) -> None:
        """Adjust trust, clamped to 0-100."""
        faction.trust = max(0, min(100, faction.trust + delta))

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def dump_state(self) -> dict:
        """Return the entire public state, excluding hidden faction fields.

        Returns:
            Dictionary of all non-hidden state.
        """
        return self.config.model_dump()

    @tool
    def gather_intelligence(self, faction_name: str, method: str) -> dict:
        """Gather intelligence about a faction's positions or relationships.

        Args:
            faction_name: The faction to investigate (e.g. 'aurelian_merchants').
            method: One of 'scholar', 'bribe', 'diplomat'.

        Returns:
            Dictionary with a narrative 'finding' string.
        """
        faction = self._get_faction(faction_name)

        if not faction.is_present:
            raise ValueError(f"The {faction.display_name} delegation has already left the table.")

        if self.config.meetings_this_phase >= self.config.max_meetings_per_phase:
            raise ValueError(f"No meetings remaining this phase (max {self.config.max_meetings_per_phase}).")

        valid_methods = {"scholar", "bribe", "diplomat"}
        if method not in valid_methods:
            raise ValueError(f"Unknown method '{method}'. Valid: {valid_methods}")

        if method == "bribe":
            if self.config.bribes_this_phase >= self.config.max_bribes_per_phase:
                raise ValueError(f"No bribes remaining this phase (max {self.config.max_bribes_per_phase}).")
            # Cost: 5 reputation
            if self.config.player_reputation < 5:
                raise ValueError("Not enough reputation to bribe (cost: 5).")
            self.config.player_reputation -= 5
            # Pick a random issue
            import random
            rng = random.Random(f"{self.config.current_phase}_{faction_name}_bribe_issue")
            issue = rng.choice(self.config.issues)
            finding = self._generate_bribe_findings(faction, issue)
            self.config.bribes_this_phase += 1
        elif method == "scholar":
            import random
            rng = random.Random(f"{self.config.current_phase}_{faction_name}_scholar_issue")
            issue = rng.choice(self.config.issues)
            finding = self._generate_scholar_findings(faction, issue)
        else:  # diplomat
            finding = self._generate_diplomat_findings(faction)

        note = MeetingNote(
            phase=self.config.current_phase,
            faction_name=faction_name,
            method=method,
            finding=finding,
        )
        self.config.meeting_notes.append(note)
        self.config.meetings_this_phase += 1
        self._log(f"[Phase {self.config.current_phase}] {method.capitalize()} meeting with {faction.display_name}.")

        return {"finding": finding}

    @tool
    def make_proposal(self, faction_name: str, issue: str, value: int) -> dict:
        """Make a proposal on a specific issue at a specific value.

        Args:
            faction_name: The proposing faction's name.
            issue: The issue key (e.g. 'trade_tariffs').
            value: Proposed value between 0 and 100.

        Returns:
            Dictionary with proposal details and reactions.
        """
        faction = self._get_faction(faction_name)
        if not faction.is_present:
            raise ValueError(f"The {faction.display_name} delegation has already left.")

        self._resolve_issue_index(issue)

        if not (0 <= value <= 100):
            raise ValueError("Value must be between 0 and 100.")

        # Enforce per-phase proposal cap (max 2 per faction)
        if faction.proposal_count >= 2:
            raise ValueError(f"{faction.display_name} has already made the maximum proposals this phase (2).")

        # Create the proposal
        proposal = Proposal(
            proposal_id=self.config.next_proposal_id,
            proposer=faction_name,
            issue=issue,
            value=value,
        )
        self.config.next_proposal_id += 1
        self.config.proposals.append(proposal)
        faction.proposal_count += 1

        # Gather reactions from all present factions (excluding proposer)
        reactions = {}
        for fname, fobj in sorted(self.config.factions.items()):
            if fname == faction_name or not fobj.is_present:
                continue
            acceptable, distance = self._check_threshold(fobj, value, issue)
            if acceptable:
                proposal.supporting_factions.append(fname)
                # Positive outcome
                self._apply_trust_change(fobj, 2)
                reactions[fname] = "support"
            else:
                proposal.opposing_factions.append(fname)
                # Negative outcome
                self._apply_trust_change(fobj, -1)
                walkout_msg = self._apply_patience_penalty(fobj, 5)
                reactions[fname] = "oppose"
                if walkout_msg:
                    self._log(walkout_msg)

        self._log(f"[Phase {self.config.current_phase}] {faction.display_name} proposes {issue}={value}.")

        return {
            "proposal_id": proposal.proposal_id,
            "proposer": faction_name,
            "issue": issue,
            "value": value,
            "status": proposal.status,
            "reactions": reactions,
        }

    @tool
    def vote_on_proposal(self, proposal_id: int, faction_name: str, vote: str) -> dict:
        """Cast a faction's vote on a pending proposal.

        Args:
            proposal_id: The proposal's unique ID.
            faction_name: The voting faction's name.
            vote: 'support', 'oppose', or 'abstain'.

        Returns:
            Dictionary with the vote result.
        """
        faction = self._get_faction(faction_name)
        if not faction.is_present:
            raise ValueError(f"The {faction.display_name} delegation has already left.")

        # Find the proposal
        proposal = None
        for p in self.config.proposals:
            if p.proposal_id == proposal_id:
                proposal = p
                break
        if proposal is None:
            raise ValueError(f"No proposal with ID {proposal_id}.")

        if proposal.status != "pending":
            raise ValueError(f"Proposal {proposal_id} already has status '{proposal.status}'.")

        valid_votes = {"support", "oppose", "abstain"}
        if vote not in valid_votes:
            raise ValueError(f"Invalid vote '{vote}'. Valid: {valid_votes}")

        if vote == "support":
            if faction_name not in proposal.supporting_factions:
                proposal.supporting_factions.append(faction_name)
        elif vote == "oppose":
            if faction_name not in proposal.opposing_factions:
                proposal.opposing_factions.append(faction_name)
        # abstain: no change

        self._log(f"[Phase {self.config.current_phase}] {faction.display_name} votes '{vote}' on proposal {proposal_id}.")

        # Check if proposal is now resolved (if all present factions have voted)
        present_count = sum(1 for f in self.config.factions.values() if f.is_present)
        voted_count = len(proposal.supporting_factions) + len(proposal.opposing_factions)

        resolved = False
        outcome = "pending"
        if voted_count >= present_count - 1:  # -1 since proposer is typically counted
            # Count all votes (including proposer's implicit support)
            total_support = len(proposal.supporting_factions)
            total_oppose = len(proposal.opposing_factions)
            if total_support > total_oppose:
                proposal.status = "accepted"
                outcome = "accepted"
                # Ratify the term
                term = TreatyTerm(
                    issue=proposal.issue,
                    value=proposal.value,
                    ratified_in_phase=self.config.current_phase,
                )
                self.config.ratified_terms.append(term)
                self._log(f"Proposal {proposal_id} ACCEPTED! {proposal.issue}={proposal.value} ratified.")
            else:
                proposal.status = "rejected"
                outcome = "rejected"
                # Penalty: proposer loses some reputation
                proposer = self._get_faction(proposal.proposer)
                proposer.reputation = max(0, proposer.reputation - 5)
                self._log(f"Proposal {proposal_id} REJECTED.")
            resolved = True

        return {
            "proposal_id": proposal_id,
            "faction": faction_name,
            "vote": vote,
            "resolved": resolved,
            "outcome": outcome,
        }

    @tool
    def build_relationship(self, faction_name: str, gesture: str) -> dict:
        """Attempt to improve relations with a faction.

        Args:
            faction_name: The target faction.
            gesture: Type of gesture ('compliment', 'concession', 'gift').

        Returns:
            Dictionary with the result.
        """
        faction = self._get_faction(faction_name)
        if not faction.is_present:
            raise ValueError(f"The {faction.display_name} delegation has already left.")

        valid_gestures = {"compliment", "concession", "gift"}
        if gesture not in valid_gestures:
            raise ValueError(f"Invalid gesture '{gesture}'. Valid: {valid_gestures}")

        trust_gain = {"compliment": 3, "concession": 8, "gift": 5}.get(gesture, 0)
        rep_gain = {"compliment": 1, "concession": 3, "gift": 2}.get(gesture, 0)

        self._apply_trust_change(faction, trust_gain)
        faction.reputation = min(100, faction.reputation + rep_gain)
        self.config.player_reputation = min(100, self.config.player_reputation + rep_gain)

        msg = (f"The {faction.display_name} delegation appreciates the {gesture}. "
               f"Trust +{trust_gain}, Reputation +{rep_gain}.")
        self._log(f"[Phase {self.config.current_phase}] {msg}")

        return {"message": msg, "trust_change": trust_gain, "reputation_change": rep_gain}

    @tool
    def make_promise(self, faction_name: str, issue: str, value: int, target_faction: str) -> dict:
        """Make a promise to a faction to support a certain issue value.

        Args:
            faction_name: The faction making the promise.
            issue: The issue key.
            value: The value being promised.
            target_faction: The faction receiving the promise.

        Returns:
            Dictionary with the promise result.
        """
        faction = self._get_faction(faction_name)
        target = self._get_faction(target_faction)

        if not faction.is_present:
            raise ValueError(f"The {faction.display_name} delegation has already left.")
        if not target.is_present:
            raise ValueError(f"The {target.display_name} delegation has already left.")

        self._resolve_issue_index(issue)
        if not (0 <= value <= 100):
            raise ValueError("Value must be between 0 and 100.")

        # Trust gain for promising
        self._apply_trust_change(target, 3)
        target.reputation = min(100, target.reputation + 1)

        msg = (f"{faction.display_name} promises {target.display_name} to support "
               f"{issue}={value}. Trust +3.")
        self._log(f"[Phase {self.config.current_phase}] {msg}")

        return {
            "message": msg,
            "promiser": faction_name,
            "target": target_faction,
            "issue": issue,
            "value": value,
        }

    @tool
    def advance_phase(self) -> dict:
        """Advance to the next negotiation phase.

        Returns:
            Dictionary with phase info and summary.
        """
        if self.config.current_phase >= self.config.max_phases - 1:
            return {
                "message": "The Gilded Accord negotiations have concluded.",
                "phase": self.config.current_phase,
                "is_final": True,
                "ratified_terms": [t.model_dump() for t in self.config.ratified_terms],
            }

        self.config.current_phase += 1
        self.config.meetings_this_phase = 0
        self.config.bribes_this_phase = 0

        # Reset proposal counts per faction
        for f in self.config.factions.values():
            f.proposal_count = 0

        self._log(f"--- Phase {self.config.current_phase} begins ---")

        return {
            "message": f"Entering Phase {self.config.current_phase}.",
            "phase": self.config.current_phase,
            "is_final": self.config.current_phase >= self.config.max_phases - 1,
            "ratified_terms_count": len(self.config.ratified_terms),
        }


TOOL_CLASS = GildedAccord
