"""FamilyProfiles — read-only, member-keyed profile ledger for Marigold & Vine Personal Concierge.

The desk's sole authority on *who* a family member is: stable member keys, date-only
birth dates, household membership, name-overlap clusters and room-sharing groups.
It holds no preferences, no dated history and no itinerary, and exposes no write tool.
"""

from __future__ import annotations

import unicodedata
from datetime import date
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool


CLOSED_MATCH_STRENGTHS = (
    "EXACT_FAMILY",
    "EXACT_GIVEN",
    "EXACT_PREFERRED",
    "ALIAS",
    "PREFIX",
    "FAMILY_NAME_ONLY",
    "CLUSTER_PEER",
)

_STRENGTH_RANK = {
    "EXACT_FAMILY": 1,
    "EXACT_GIVEN": 2,
    "EXACT_PREFERRED": 3,
    "ALIAS": 4,
    "PREFIX": 5,
    "FAMILY_NAME_ONLY": 6,
    "CLUSTER_PEER": 7,
}

MINOR_AGE_THRESHOLD = 18


# ---------------------------------------------------------------------------
# Pydantic state models
# ---------------------------------------------------------------------------


class Household(BaseModel):
    """Client unit the desk serves; scopes every member search, resolution and party block."""

    household_reference: str = Field(description="Stable business reference, unique desk-wide, e.g. ELL-HH-014.")
    household_name: str = Field(description="Display name such as 'Ellison family'; not unique.")
    home_locality: str = Field(description="Home city, state and country used on desk paperwork.")
    desk_time_zone: str = Field(description="IANA zone in which this household's calendar dates are interpreted.")


class Member(BaseModel):
    """Identity record for one person; the only individually addressable record in the ledger."""

    member_key: str = Field(description="Stable opaque business reference assigned at intake, e.g. ELL-HH-014-M02.")
    household_reference: str = Field(description="Owning household; a member belongs to exactly one household.")
    given_name: str = Field(description="Legal given name (Robert, Kathleen, Katherine, Priya, Devin).")
    family_name: str = Field(description="Legal family name (Ellison, Ashcroft); display data, never an identity key.")
    suffix: Optional[str] = Field(default=None, description="'Sr.' or 'Jr.' where registered, otherwise null.")
    preferred_name: Optional[str] = Field(default=None, description="Registered preferred name such as 'Rob' or 'Kate'.")
    name_aliases: List[str] = Field(default_factory=list, description="Ordered alias list; may be empty.")
    legal_display_name: str = Field(description="Full display form used on desk documents.")
    birth_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Date-only ISO 8601 date with no time or zone; the sole permitted disambiguator.",
    )
    cluster_code: Optional[str] = Field(default=None, description="Name-overlap cluster this member belongs to, or null.")
    room_sharing_group_code: Optional[str] = Field(
        default=None,
        description="Room-sharing group this member belongs to, or null; structural only, holds no bed or room claim.",
    )


class NameOverlapCluster(BaseModel):
    """Simulator-local structure making each overlapping-name pair explicit."""

    cluster_code: str = Field(description="Cluster code such as CL-ROBERT or CL-KATH.")
    household_reference: str = Field(description="Household owning every member in the cluster.")
    member_keys: List[str] = Field(default_factory=list, description="Two or more member keys sharing a spoken name.")
    overlap_reason: Literal["SHARED_GIVEN_NAME", "SHARED_NICKNAME"] = Field(
        description="Why the members overlap: shared legal given name, or shared registered nickname."
    )
    note: str = Field(description="Short desk note explaining the overlap in plain English.")


class RoomSharingGroup(BaseModel):
    """Structural grouping of members the desk treats as a co-rooming unit."""

    group_code: str = Field(description="Group code unique within the household, e.g. RSG-1.")
    group_label: str = Field(description="Human label for the grouping, e.g. 'parent-child rooming pair'.")
    household_reference: str = Field(description="Household owning the group.")
    member_keys: List[str] = Field(default_factory=list, description="Member keys the desk groups together.")


# ---------------------------------------------------------------------------
# Opening fixtures (shared dated opening state 2026-07-20T14:00:00Z)
# ---------------------------------------------------------------------------


def _seed_households() -> Dict[str, Household]:
    rows = [
        Household(
            household_reference="ELL-HH-014",
            household_name="Ellison family",
            home_locality="Ann Arbor, Michigan, USA",
            desk_time_zone="America/Detroit",
        ),
        Household(
            household_reference="ASCH-HH-009",
            household_name="Ashcroft family",
            home_locality="Ypsilanti, Michigan, USA",
            desk_time_zone="America/Detroit",
        ),
    ]
    return {row.household_reference: row for row in rows}


def _seed_members() -> Dict[str, Member]:
    rows = [
        Member(
            member_key="ELL-HH-014-M01",
            household_reference="ELL-HH-014",
            given_name="Robert",
            family_name="Ellison",
            suffix="Sr.",
            preferred_name=None,
            name_aliases=["Bob"],
            legal_display_name="Robert Ellison Sr.",
            birth_date="1979-05-02",
            cluster_code="CL-ROBERT",
            room_sharing_group_code="RSG-2",
        ),
        Member(
            member_key="ELL-HH-014-M02",
            household_reference="ELL-HH-014",
            given_name="Robert",
            family_name="Ellison",
            suffix="Jr.",
            preferred_name="Rob",
            name_aliases=[],
            legal_display_name="Robert 'Rob' Ellison Jr.",
            birth_date="2014-03-09",
            cluster_code="CL-ROBERT",
            room_sharing_group_code="RSG-2",
        ),
        Member(
            member_key="ELL-HH-014-M03",
            household_reference="ELL-HH-014",
            given_name="Kathleen",
            family_name="Ellison",
            suffix=None,
            preferred_name=None,
            name_aliases=["Kath"],
            legal_display_name="Kathleen Ellison",
            birth_date="1981-02-17",
            cluster_code="CL-KATH",
            room_sharing_group_code="RSG-1",
        ),
        Member(
            member_key="ELL-HH-014-M04",
            household_reference="ELL-HH-014",
            given_name="Katherine",
            family_name="Ellison",
            suffix=None,
            preferred_name="Kate",
            name_aliases=["Katie"],
            legal_display_name="Katherine 'Kate' Ellison",
            birth_date="2016-11-07",
            cluster_code="CL-KATH",
            room_sharing_group_code="RSG-1",
        ),
        Member(
            member_key="ASCH-HH-009-M01",
            household_reference="ASCH-HH-009",
            given_name="Priya",
            family_name="Ashcroft",
            suffix=None,
            preferred_name=None,
            name_aliases=[],
            legal_display_name="Priya Ashcroft",
            birth_date="1985-09-21",
            cluster_code=None,
            room_sharing_group_code=None,
        ),
        Member(
            member_key="ASCH-HH-009-M02",
            household_reference="ASCH-HH-009",
            given_name="Devin",
            family_name="Ashcroft",
            suffix=None,
            preferred_name=None,
            name_aliases=[],
            legal_display_name="Devin Ashcroft",
            birth_date="1983-12-04",
            cluster_code=None,
            room_sharing_group_code=None,
        ),
    ]
    return {row.member_key: row for row in rows}


def _seed_clusters() -> Dict[str, NameOverlapCluster]:
    rows = [
        NameOverlapCluster(
            cluster_code="CL-ROBERT",
            household_reference="ELL-HH-014",
            member_keys=["ELL-HH-014-M01", "ELL-HH-014-M02"],
            overlap_reason="SHARED_GIVEN_NAME",
            note="Two Roberts in the household; only the birth date separates father and son.",
        ),
        NameOverlapCluster(
            cluster_code="CL-KATH",
            household_reference="ELL-HH-014",
            member_keys=["ELL-HH-014-M03", "ELL-HH-014-M04"],
            overlap_reason="SHARED_NICKNAME",
            note="Kathleen and Katherine both answer to Kath/Kate at intake; only the birth date settles which one.",
        ),
    ]
    return {row.cluster_code: row for row in rows}


def _seed_groups() -> Dict[str, RoomSharingGroup]:
    rows = [
        RoomSharingGroup(
            group_code="RSG-1",
            group_label="parent-child rooming pair",
            household_reference="ELL-HH-014",
            member_keys=["ELL-HH-014-M03", "ELL-HH-014-M04"],
        ),
        RoomSharingGroup(
            group_code="RSG-2",
            group_label="parent-child rooming pair",
            household_reference="ELL-HH-014",
            member_keys=["ELL-HH-014-M01", "ELL-HH-014-M02"],
        ),
    ]
    return {row.group_code: row for row in rows}


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def _error(code: str, message: str, field: str) -> dict:
    return {"success": False, "error": {"code": code, "message": message, "field": field}}


def _norm(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(stripped.casefold().split())


def _strict_date(value: object) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _anniversary(birth: date, year: int) -> date:
    try:
        return date(year, birth.month, birth.day)
    except ValueError:
        return date(year, 3, 1)


def _age_on(birth: date, on: date) -> int:
    years = on.year - birth.year
    if on < _anniversary(birth, on.year):
        years -= 1
    return years


def _birthday_within_window(birth: date, start: date, end: date) -> bool:
    for year in range(start.year, end.year + 1):
        if start <= _anniversary(birth, year) <= end:
            return True
    return False


def _duplicates_in_order(values: List[str]) -> List[str]:
    seen: Dict[str, int] = {}
    repeated: List[str] = []
    for value in values:
        seen[value] = seen.get(value, 0) + 1
        if seen[value] == 2:
            repeated.append(value)
    return repeated


def _note_label(member: Member) -> str:
    suffix = f" {member.suffix}" if member.suffix else ""
    return f"{member.given_name} {member.family_name}{suffix} (b. {member.birth_date})"


def _full_form(member: Member) -> str:
    suffix = f" {member.suffix}" if member.suffix else ""
    return _norm(f"{member.given_name}{suffix} {member.family_name}")


def _strength_for(member: Member, query: str) -> Optional[str]:
    given = _norm(member.given_name)
    family = _norm(member.family_name)
    preferred = _norm(member.preferred_name) if member.preferred_name else None
    aliases = [_norm(alias) for alias in member.name_aliases]
    if query == _norm(member.legal_display_name) or query == _full_form(member):
        return "EXACT_FAMILY"
    if query == given:
        return "EXACT_GIVEN"
    if preferred and query == preferred:
        return "EXACT_PREFERRED"
    if query in aliases:
        return "ALIAS"
    for candidate in [given, family, preferred or "", *aliases]:
        if candidate and candidate != query and candidate.startswith(query):
            return "PREFIX"
    if query == family:
        return "FAMILY_NAME_ONLY"
    return None


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------


class MainModel(BaseModel):
    """Complete FamilyProfiles ledger state."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Desk clock instant, ISO 8601; the ledger stores no other clock and no instants on records.",
    )
    households: Dict[str, Household] = Field(default_factory=_seed_households)
    members: Dict[str, Member] = Field(default_factory=_seed_members)
    name_overlap_clusters: Dict[str, NameOverlapCluster] = Field(default_factory=_seed_clusters)
    room_sharing_groups: Dict[str, RoomSharingGroup] = Field(default_factory=_seed_groups)

    @model_validator(mode="after")
    def _check_links(self) -> "MainModel":
        for key, member in self.members.items():
            if key != member.member_key:
                raise ValueError(f"members['{key}'] carries member_key '{member.member_key}'.")
            if member.household_reference not in self.households:
                raise ValueError(
                    f"member {member.member_key} references unknown household '{member.household_reference}'."
                )
            if _strict_date(member.birth_date) is None:
                raise ValueError(f"member {member.member_key} has invalid birth_date '{member.birth_date}'.")
        for code, cluster in self.name_overlap_clusters.items():
            if code != cluster.cluster_code:
                raise ValueError(f"name_overlap_clusters['{code}'] carries cluster_code '{cluster.cluster_code}'.")
            if cluster.household_reference not in self.households:
                raise ValueError(f"cluster {code} references unknown household '{cluster.household_reference}'.")
            if not cluster.member_keys:
                raise ValueError(f"cluster {code} lists no member_keys.")
            for member_key in cluster.member_keys:
                owner = self.members.get(member_key)
                if owner is None:
                    raise ValueError(f"cluster {code} references unknown member '{member_key}'.")
                if owner.household_reference != cluster.household_reference:
                    raise ValueError(
                        f"cluster {code} lists member {member_key} of household {owner.household_reference}."
                    )
        seen_in_group: Dict[str, str] = {}
        for code, group in self.room_sharing_groups.items():
            if code != group.group_code:
                raise ValueError(f"room_sharing_groups['{code}'] carries group_code '{group.group_code}'.")
            if group.household_reference not in self.households:
                raise ValueError(f"group {code} references unknown household '{group.household_reference}'.")
            if not group.member_keys:
                raise ValueError(f"group {code} lists no member_keys.")
            for member_key in group.member_keys:
                owner = self.members.get(member_key)
                if owner is None:
                    raise ValueError(f"group {code} references unknown member '{member_key}'.")
                if owner.household_reference != group.household_reference:
                    raise ValueError(f"group {code} lists member {member_key} of another household.")
                if member_key in seen_in_group:
                    raise ValueError(
                        f"member {member_key} appears in both {seen_in_group[member_key]} and {code}."
                    )
                seen_in_group[member_key] = code
        for key, member in self.members.items():
            if member.cluster_code is not None:
                cluster = self.name_overlap_clusters.get(member.cluster_code)
                if cluster is None:
                    raise ValueError(f"member {key} references unknown cluster '{member.cluster_code}'.")
                if key not in cluster.member_keys:
                    raise ValueError(f"member {key} names cluster {member.cluster_code} but is not listed in it.")
            if member.room_sharing_group_code is not None:
                group = self.room_sharing_groups.get(member.room_sharing_group_code)
                if group is None:
                    raise ValueError(
                        f"member {key} references unknown room-sharing group '{member.room_sharing_group_code}'."
                    )
                if key not in group.member_keys:
                    raise ValueError(
                        f"member {key} names group {member.room_sharing_group_code} but is not listed in it."
                    )
        return self


# ---------------------------------------------------------------------------
# Authoring hook
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate link, copy and immutable-identity invariants for Seed/Advance authoring."""
    try:
        candidate = MainModel(**after)
    except Exception as exc:  # pydantic ValidationError or ValueError
        raise ValueError(
            "FamilyProfiles authoring rejected: the resulting ledger would be inconsistent "
            f"({exc}). Households, members, name-overlap clusters and room-sharing groups must "
            "reference each other consistently."
        ) from exc
    try:
        previous = MainModel(**before) if before else None
    except Exception:
        previous = None
    if previous is None:
        return
    for key, old_member in previous.members.items():
        new_member = candidate.members.get(key)
        if new_member is None:
            raise ValueError(
                f"member {key} is immutable identity and cannot be deleted; only new members may be added."
            )
        if new_member.member_key != old_member.member_key:
            raise ValueError(f"member {key}: member_key cannot change (immutable identity reference).")
        if new_member.household_reference != old_member.household_reference:
            raise ValueError(
                f"member {key}: household_reference must stay '{old_member.household_reference}'; "
                "a member belongs to exactly one household."
            )
        if new_member.birth_date != old_member.birth_date:
            raise ValueError(
                f"member {key}: birth_date must stay '{old_member.birth_date}' because it is the sole "
                "permitted disambiguator; FamilyProfiles offers no birth-date correction."
            )
    for key, old_household in previous.households.items():
        new_household = candidate.households.get(key)
        if new_household is None:
            raise ValueError(f"household {key} is a stable business reference and cannot be deleted.")
        if new_household.household_reference != old_household.household_reference:
            raise ValueError(f"household {key}: household_reference cannot change.")


AUTHORING_POLICY = {
    "seed": ["/households", "/members", "/name_overlap_clusters", "/room_sharing_groups"],
    "advance": [],
    "protected": [
        "/current_time",
        "/households/*/household_reference",
        "/members/*/member_key",
        "/members/*/household_reference",
        "/members/*/birth_date",
    ],
    "collections": {
        "/households": {"key": "household_reference"},
        "/members": {"key": "member_key"},
        "/name_overlap_clusters": {"key": "cluster_code"},
        "/room_sharing_groups": {"key": "group_code"},
    },
}


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class FamilyProfiles:
    """Read-only member-keyed profile ledger for the Marigold & Vine concierge desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _household(self, reference: str) -> Optional[Household]:
        return self.config.households.get(reference)

    def _household_members(self, reference: str) -> List[Member]:
        rows = [m for m in self.config.members.values() if m.household_reference == reference]
        return sorted(rows, key=lambda m: m.member_key)

    def _member_row(self, member: Member) -> dict:
        return {
            "member_key": member.member_key,
            "legal_display_name": member.legal_display_name,
            "birth_date": member.birth_date,
            "suffix": member.suffix,
            "preferred_name": member.preferred_name,
            "cluster_code": member.cluster_code,
            "room_sharing_group_code": member.room_sharing_group_code,
        }

    # -- public tools -------------------------------------------------------

    @tool
    def get_household(
        self,
        household_reference: Optional[str] = None,
        household_name: Optional[str] = None,
    ) -> dict:
        """Open one client household, with its members, room-sharing groups and name-overlap clusters.

        Args:
            household_reference: Exact business reference, e.g. ELL-HH-014. Supply this or
                household_name, never both.
            household_name: Case-insensitive display-name text such as 'Ellison' or 'family';
                a substring matching several households returns AMBIGUOUS candidates instead of
                one household.

        Returns:
            match_status RESOLVED with the household block (derived member_count, members,
            room_sharing_groups, name_overlap_clusters), or match_status AMBIGUOUS with
            match_count and candidate summaries; the candidate household_reference is the value
            to re-supply. Nothing is written; read-only ledger.
        """
        given_reference = household_reference if isinstance(household_reference, str) else None
        given_name = household_name if isinstance(household_name, str) else None
        has_reference = given_reference is not None and given_reference.strip() != ""
        has_name = given_name is not None and given_name.strip() != ""
        if has_reference == has_name:
            return _error(
                "INVALID_SELECTOR",
                "Supply exactly one selector: household_reference or household_name.",
                "household_reference",
            )

        if has_reference:
            household = self._household(given_reference)
            if household is None:
                return _error(
                    "UNKNOWN_HOUSEHOLD",
                    f"No household matches reference {given_reference}.",
                    "household_reference",
                )
            return {"match_status": "RESOLVED", "household": self._household_view(household)}

        query = _norm(given_name)
        matches = sorted(
            (h for h in self.config.households.values() if query in _norm(h.household_name)),
            key=lambda h: h.household_reference,
        )
        if not matches:
            return _error(
                "UNKNOWN_HOUSEHOLD",
                f"No household name contains '{given_name}'.",
                "household_name",
            )
        if len(matches) == 1:
            return {"match_status": "RESOLVED", "household": self._household_view(matches[0])}
        return {
            "match_status": "AMBIGUOUS",
            "household_name_query": household_name,
            "match_count": len(matches),
            "candidates": [
                {
                    "household_reference": h.household_reference,
                    "household_name": h.household_name,
                    "home_locality": h.home_locality,
                    "member_count": len(self._household_members(h.household_reference)),
                }
                for h in matches
            ],
        }

    def _household_view(self, household: Household) -> dict:
        reference = household.household_reference
        members = self._household_members(reference)
        groups = sorted(
            (g for g in self.config.room_sharing_groups.values() if g.household_reference == reference),
            key=lambda g: g.group_code,
        )
        clusters = sorted(
            (c for c in self.config.name_overlap_clusters.values() if c.household_reference == reference),
            key=lambda c: c.cluster_code,
        )
        return {
            "household_reference": reference,
            "household_name": household.household_name,
            "home_locality": household.home_locality,
            "desk_time_zone": household.desk_time_zone,
            "member_count": len(members),
            "members": [self._member_row(m) for m in members],
            "room_sharing_groups": [
                {
                    "group_code": g.group_code,
                    "group_label": g.group_label,
                    "member_keys": list(g.member_keys),
                }
                for g in groups
            ],
            "name_overlap_clusters": [
                {
                    "cluster_code": c.cluster_code,
                    "overlap_reason": c.overlap_reason,
                    "member_keys": list(c.member_keys),
                    "note": c.note,
                }
                for c in clusters
            ],
        }

    @tool
    def search_members(self, name_query: str, household_reference: Optional[str] = None) -> dict:
        """Find every member a spoken name could mean, returned as a ranked candidate list.

        Args:
            name_query: Non-empty name text matched case- and diacritic-insensitively against
                given, family, preferred and alias names and the legal display name, e.g.
                'Robert', 'Rob', 'Kate', 'Kathleen', 'Bob', 'Ellison', 'Ashcroft'.
            household_reference: Optional household scope such as ELL-HH-014; omit to search every
                desk household.

        Returns:
            candidate_count, ambiguous and candidates ranked by match_strength then member_key;
            each candidate carries member_key, birth_date, suffix, match_strength and cluster_code.
            Cluster peers are always included, so a birth date must be resolved with resolve_member.
        """
        if not isinstance(name_query, str) or name_query.strip() == "":
            return _error(
                "INVALID_NAME_QUERY",
                "name_query must be non-empty name text.",
                "name_query",
            )
        scope: Optional[str] = None
        if household_reference is not None:
            if not isinstance(household_reference, str) or household_reference.strip() == "":
                return _error(
                    "UNKNOWN_HOUSEHOLD",
                    "household_reference must be an existing household reference such as ELL-HH-014.",
                    "household_reference",
                )
            if self._household(household_reference) is None:
                return _error(
                    "UNKNOWN_HOUSEHOLD",
                    f"No household matches reference {household_reference}.",
                    "household_reference",
                )
            scope = household_reference

        query = _norm(name_query)
        direct: Dict[str, str] = {}
        for member in self.config.members.values():
            if scope is not None and member.household_reference != scope:
                continue
            strength = _strength_for(member, query)
            if strength is not None:
                direct[member.member_key] = strength

        strengths: Dict[str, str] = dict(direct)
        for member_key in direct:
            member = self.config.members[member_key]
            if member.cluster_code is None:
                continue
            cluster = self.config.name_overlap_clusters.get(member.cluster_code)
            if cluster is None:
                continue
            for peer_key in cluster.member_keys:
                peer = self.config.members.get(peer_key)
                if peer is None or peer_key in strengths:
                    continue
                if scope is not None and peer.household_reference != scope:
                    continue
                strengths[peer_key] = "CLUSTER_PEER"

        ordered = sorted(strengths, key=lambda k: (_STRENGTH_RANK[strengths[k]], k))
        candidates = []
        for member_key in ordered:
            member = self.config.members[member_key]
            candidates.append(
                {
                    "member_key": member.member_key,
                    "household_reference": member.household_reference,
                    "legal_display_name": member.legal_display_name,
                    "birth_date": member.birth_date,
                    "suffix": member.suffix,
                    "preferred_name": member.preferred_name,
                    "match_strength": strengths[member_key],
                    "cluster_code": member.cluster_code,
                }
            )
        return {
            "name_query": name_query,
            "household_scope": scope,
            "candidate_count": len(candidates),
            "ambiguous": len(candidates) > 1,
            "candidates": candidates,
        }

    @tool
    def resolve_member(
        self,
        household_reference: str,
        birth_date: str,
        name_query: Optional[str] = None,
        suffix: Optional[str] = None,
    ) -> dict:
        """Resolve exactly one member key from a household plus a date-only birth date.

        Args:
            household_reference: Owning household business reference, e.g. ELL-HH-014.
            birth_date: Date-only YYYY-MM-DD birth date that selects the member, e.g. 2014-03-09
                for Robert 'Rob' Ellison Jr. No time or zone component; no fuzzy date matching.
            name_query: Optional name confirmation such as 'Rob'; when supplied it must match the
                resolved member's names or the call refuses NAME_MISMATCH.
            suffix: Optional 'Sr.' or 'Jr.' confirmation echoed on the result; it never overrides
                the birth date.

        Returns:
            The single member_key with legal_display_name, note_label (use it in preference prose),
            birth_date, suffix, cluster_code and resolution_basis. Refusals return no key.
        """
        if not isinstance(household_reference, str) or household_reference.strip() == "":
            return _error(
                "UNKNOWN_HOUSEHOLD",
                "household_reference must be an existing household reference such as ELL-HH-014.",
                "household_reference",
            )
        if self._household(household_reference) is None:
            return _error(
                "UNKNOWN_HOUSEHOLD",
                f"No household matches reference {household_reference}.",
                "household_reference",
            )
        parsed = _strict_date(birth_date)
        if parsed is None:
            return _error(
                "INVALID_DATE",
                "birth_date must be a calendar date written exactly as YYYY-MM-DD, e.g. 2014-03-09.",
                "birth_date",
            )

        matches = [m for m in self._household_members(household_reference) if m.birth_date == birth_date]
        if not matches:
            return _error(
                "NO_MATCH",
                f"No member of {household_reference} has birth date {birth_date}; search members by name "
                "to review candidates.",
                "birth_date",
            )

        basis = "BIRTH_DATE_UNIQUE"
        if len(matches) > 1:
            narrowed = [m for m in matches if m.suffix == suffix] if isinstance(suffix, str) else []
            if len(narrowed) == 1:
                matches = narrowed
                basis = "BIRTH_DATE_AND_SUFFIX"
            else:
                return _error(
                    "MULTIPLE_MATCH",
                    f"Birth date {birth_date} matches {len(matches)} members of {household_reference} "
                    "(" + ", ".join(m.member_key for m in matches) + "); supply suffix to settle it.",
                    "suffix",
                )

        member = matches[0]
        if isinstance(name_query, str) and name_query.strip() != "":
            tokens = set()
            for component in [
                member.given_name,
                member.family_name,
                member.suffix or "",
                member.preferred_name or "",
                member.legal_display_name,
                *member.name_aliases,
            ]:
                tokens.update(_norm(component).split())
            query_tokens = _norm(name_query).split()
            if not query_tokens or any(token not in tokens for token in query_tokens):
                return _error(
                    "NAME_MISMATCH",
                    f"name_query '{name_query}' does not match member {member.member_key} "
                    f"({member.legal_display_name}, born {member.birth_date}); check the birth date "
                    "if you expected another person.",
                    "name_query",
                )

        return {
            "member_key": member.member_key,
            "household_reference": member.household_reference,
            "legal_display_name": member.legal_display_name,
            "note_label": _note_label(member),
            "birth_date": member.birth_date,
            "suffix": member.suffix,
            "cluster_code": member.cluster_code,
            "resolution_basis": basis,
        }

    @tool
    def get_member(self, member_key: str) -> dict:
        """Read one member record by key, with no age and no preference, event or itinerary content.

        Args:
            member_key: Stable member key from get_household, search_members or resolve_member,
                e.g. ELL-HH-014-M02.

        Returns:
            The member's key, household, name components, aliases, legal display name, date-only
            birth_date, cluster_code and room_sharing_group_code, unchanged for a later-session
            readback. Ages need a date: call get_member_ages.
        """
        if not isinstance(member_key, str) or member_key.strip() == "":
            return _error(
                "UNKNOWN_KEY",
                "member_key must be a non-empty member key such as ELL-HH-014-M02.",
                "member_key",
            )
        member = self.config.members.get(member_key)
        if member is None:
            return _error(
                "UNKNOWN_KEY",
                f"No member exists with key {member_key}.",
                "member_key",
            )
        return {
            "member_key": member.member_key,
            "household_reference": member.household_reference,
            "given_name": member.given_name,
            "family_name": member.family_name,
            "suffix": member.suffix,
            "preferred_name": member.preferred_name,
            "name_aliases": list(member.name_aliases),
            "legal_display_name": member.legal_display_name,
            "birth_date": member.birth_date,
            "cluster_code": member.cluster_code,
            "room_sharing_group_code": member.room_sharing_group_code,
        }


    @tool
    def get_member_ages(
        self,
        member_keys: List[str],
        as_of_date: str,
        window_end: Optional[str] = None,
    ) -> dict:
        """Compute whole-year ages and minor flags for member keys on caller-supplied calendar dates.

        Args:
            member_keys: One or more member key strings from a single household, e.g.
                ['ELL-HH-014-M01','ELL-HH-014-M02','ELL-HH-014-M03','ELL-HH-014-M04'].
            as_of_date: Calendar date YYYY-MM-DD on which to compute ages; also the stay start
                when window_end is supplied, e.g. 2026-08-22.
            window_end: Optional stay end date such as 2026-08-29; adds age_at_start, age_at_end
                and birthday_within_window and must not precede as_of_date.

        Returns:
            as_of_date, window_end and per member member_key, birth_date, age_years, is_minor and,
            when a window is supplied, age_at_start, age_at_end and birthday_within_window. Ages
            are derived per request from birth_date; no age or policy threshold is stored.
        """
        if not isinstance(member_keys, list) or len(member_keys) == 0:
            return _error(
                "INVALID_KEY_LIST",
                "member_keys must be a non-empty list of member key strings.",
                "member_keys",
            )
        for value in member_keys:
            if not isinstance(value, str) or value.strip() == "":
                return _error(
                    "INVALID_KEY_LIST",
                    "Every entry of member_keys must be a non-empty member key string.",
                    "member_keys",
                )
        start = _strict_date(as_of_date)
        if start is None:
            return _error(
                "INVALID_DATE",
                "as_of_date must be a calendar date written exactly as YYYY-MM-DD, e.g. 2026-08-22.",
                "as_of_date",
            )
        end: Optional[date] = None
        if window_end is not None:
            end = _strict_date(window_end)
            if end is None:
                return _error(
                    "INVALID_DATE",
                    "window_end must be a calendar date written exactly as YYYY-MM-DD, e.g. 2026-08-29.",
                    "window_end",
                )
            if end < start:
                return _error(
                    "WINDOW_ORDER",
                    f"window_end {window_end} precedes as_of_date {as_of_date}.",
                    "window_end",
                )

        for value in member_keys:
            if value not in self.config.members:
                return _error(
                    "UNKNOWN_KEY",
                    f"No member exists with key {value}.",
                    "member_keys",
                )
        households = {self.config.members[value].household_reference for value in member_keys}
        if len(households) > 1:
            ordered = sorted(households)
            first = next(v for v in member_keys if self.config.members[v].household_reference == ordered[0])
            offender = next(v for v in member_keys if self.config.members[v].household_reference == ordered[1])
            return _error(
                "FOREIGN_HOUSEHOLD_KEY",
                f"Key {offender} belongs to {ordered[1]}, not to the same household as {first} "
                f"({ordered[0]}); ages are computed for one household at a time.",
                "member_keys",
            )

        rows = []
        for value in member_keys:
            member = self.config.members[value]
            birth = _strict_date(member.birth_date)
            age_years = _age_on(birth, start)
            row = {
                "member_key": member.member_key,
                "birth_date": member.birth_date,
                "age_years": age_years,
                "is_minor": age_years < MINOR_AGE_THRESHOLD,
            }
            if end is not None:
                age_at_end = _age_on(birth, end)
                row.update(
                    {
                        "age_at_start": age_years,
                        "age_at_end": age_at_end,
                        "birthday_within_window": _birthday_within_window(birth, start, end),
                    }
                )
            rows.append(row)
        return {"as_of_date": as_of_date, "window_end": window_end, "members": rows}

    @tool
    def assemble_party_block(
        self,
        household_reference: str,
        window_start: str,
        window_end: str,
        member_keys: Optional[List[str]] = None,
    ) -> dict:
        """Assemble the canonical party block for a travel window from the household ledger.

        Args:
            household_reference: Business household reference to assemble from, e.g. ELL-HH-014.
            window_start: Stay or travel start date YYYY-MM-DD, e.g. 2026-08-22.
            window_end: Stay or travel end date YYYY-MM-DD, e.g. 2026-08-29; must not precede
                window_start.
            member_keys: Optional subset of household member keys, e.g. a parent travelling alone;
                omitted returns the whole household. Keys must be unique and belong to the
                household.

        Returns:
            household_reference, window, party_size, members (with note_label, ages at both ends,
            minor flags, cluster and room-sharing codes), room_sharing_groups and
            omitted_member_keys. A block is not a verdict and certifies no trip.
        """
        if not isinstance(household_reference, str) or household_reference.strip() == "":
            return _error(
                "UNKNOWN_HOUSEHOLD",
                "household_reference must be an existing household reference such as ELL-HH-014.",
                "household_reference",
            )
        household = self._household(household_reference)
        if household is None:
            return _error(
                "UNKNOWN_HOUSEHOLD",
                f"No household matches reference {household_reference}.",
                "household_reference",
            )
        start = _strict_date(window_start)
        if start is None:
            return _error(
                "INVALID_DATE",
                "window_start must be a calendar date written exactly as YYYY-MM-DD, e.g. 2026-08-22.",
                "window_start",
            )
        end = _strict_date(window_end)
        if end is None:
            return _error(
                "INVALID_DATE",
                "window_end must be a calendar date written exactly as YYYY-MM-DD, e.g. 2026-08-29.",
                "window_end",
            )
        if end < start:
            return _error(
                "WINDOW_ORDER",
                f"window_end {window_end} precedes window_start {window_start}.",
                "window_end",
            )

        household_members = self._household_members(household_reference)
        if member_keys is None:
            selected = [m.member_key for m in household_members]
        else:
            if not isinstance(member_keys, list) or len(member_keys) == 0:
                return _error(
                    "INVALID_KEY_LIST",
                    "member_keys, when supplied, must be a non-empty list of member key strings.",
                    "member_keys",
                )
            for value in member_keys:
                if not isinstance(value, str) or value.strip() == "":
                    return _error(
                        "INVALID_KEY_LIST",
                        "Every entry of member_keys must be a non-empty member key string.",
                        "member_keys",
                    )
            duplicates = _duplicates_in_order(member_keys)
            if duplicates:
                return _error(
                    "DUPLICATE_KEY",
                    "member_keys repeats " + ", ".join(duplicates) + "; each member may appear once.",
                    "member_keys",
                )
            for value in member_keys:
                if value not in self.config.members:
                    return _error(
                        "UNKNOWN_KEY",
                        f"No member exists with key {value}.",
                        "member_keys",
                    )
            foreign = [value for value in member_keys if self.config.members[value].household_reference != household_reference]
            if foreign:
                offender = foreign[0]
                return _error(
                    "FOREIGN_HOUSEHOLD_KEY",
                    f"Key {offender} belongs to {self.config.members[offender].household_reference}, "
                    f"not to {household_reference}.",
                    "member_keys",
                )
            selected = list(member_keys)

        members = []
        for value in selected:
            member = self.config.members[value]
            birth = _strict_date(member.birth_date)
            age_at_start = _age_on(birth, start)
            age_at_end = _age_on(birth, end)
            members.append(
                {
                    "member_key": member.member_key,
                    "legal_display_name": member.legal_display_name,
                    "note_label": _note_label(member),
                    "birth_date": member.birth_date,
                    "age_at_start": age_at_start,
                    "age_at_end": age_at_end,
                    "is_minor_at_start": age_at_start < MINOR_AGE_THRESHOLD,
                    "is_minor_at_end": age_at_end < MINOR_AGE_THRESHOLD,
                    "birthday_within_window": _birthday_within_window(birth, start, end),
                    "cluster_code": member.cluster_code,
                    "room_sharing_group_code": member.room_sharing_group_code,
                }
            )

        included = set(selected)
        groups = sorted(
            (g for g in self.config.room_sharing_groups.values() if g.household_reference == household_reference),
            key=lambda g: g.group_code,
        )
        return {
            "household_reference": household_reference,
            "window": {"start": window_start, "end": window_end},
            "party_size": len(members),
            "members": members,
            "room_sharing_groups": [
                {
                    "group_code": g.group_code,
                    "group_label": g.group_label,
                    "member_keys": list(g.member_keys),
                }
                for g in groups
                if any(key in included for key in g.member_keys)
            ],
            "omitted_member_keys": sorted(m.member_key for m in household_members if m.member_key not in included),
        }

    @tool
    def validate_party_keys(self, household_reference: str, member_keys: List[str]) -> dict:
        """Check a carried key list against the household ledger before any itinerary check runs.

        Args:
            household_reference: Household the supplied keys are supposed to belong to, e.g.
                ELL-HH-014.
            member_keys: Non-empty list of member key strings to check, e.g. the party list
                carried on an itinerary draft or returned by an earlier party block; duplicates
                are allowed in the input so they can be reported.

        Returns:
            verdict ALIGNED or MISMATCH with checked_member_keys, unknown_keys,
            foreign_household_keys, duplicate_keys and household_members_not_included (an
            intentional subset still returns ALIGNED). The ledger keeps no itinerary and
            certifies no trip.
        """
        if not isinstance(household_reference, str) or household_reference.strip() == "":
            return _error(
                "UNKNOWN_HOUSEHOLD",
                "household_reference must be an existing household reference such as ELL-HH-014.",
                "household_reference",
            )
        if self._household(household_reference) is None:
            return _error(
                "UNKNOWN_HOUSEHOLD",
                f"No household matches reference {household_reference}.",
                "household_reference",
            )
        if not isinstance(member_keys, list) or len(member_keys) == 0:
            return _error(
                "INVALID_KEY_LIST",
                "member_keys must be a non-empty list of member key strings.",
                "member_keys",
            )
        for value in member_keys:
            if not isinstance(value, str) or value.strip() == "":
                return _error(
                    "INVALID_KEY_LIST",
                    "Every entry of member_keys must be a non-empty member key string.",
                    "member_keys",
                )

        unknown: List[str] = []
        foreign: List[str] = []
        for value in member_keys:
            member = self.config.members.get(value)
            if member is None:
                if value not in unknown:
                    unknown.append(value)
            elif member.household_reference != household_reference:
                if value not in foreign:
                    foreign.append(value)
        duplicates = _duplicates_in_order(member_keys)
        included = set(member_keys)
        not_included = sorted(
            m.member_key for m in self._household_members(household_reference) if m.member_key not in included
        )
        verdict = "MISMATCH" if (unknown or foreign or duplicates) else "ALIGNED"
        return {
            "household_reference": household_reference,
            "verdict": verdict,
            "checked_member_keys": list(member_keys),
            "unknown_keys": unknown,
            "foreign_household_keys": foreign,
            "duplicate_keys": duplicates,
            "household_members_not_included": not_included,
        }


DATABASE_SCHEMA = [Household, Member, NameOverlapCluster, RoomSharingGroup, MainModel]

TOOL_CLASS = FamilyProfiles
