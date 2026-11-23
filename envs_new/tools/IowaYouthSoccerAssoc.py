"""Iowa Youth Soccer Association - state registrar's roster verification desk."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


DivisionCode = Literal["U12B", "U12G", "U14B", "U14G", "U16B", "U16G"]
RequestStatus = Literal["SUBMITTED", "WITHDRAWN"]
VerificationStatus = Literal["VERIFIED", "VERIFIED_WITH_EXCEPTIONS", "REJECTED"]
ExceptionCode = Literal["PASS_EXPIRED", "NOT_REGISTERED", "AGE_INELIGIBLE", "ROSTER_LIMIT"]

_DIVISION_CODES = ("U12B", "U12G", "U14B", "U14G", "U16B", "U16G")
_EXCEPTION_CODES = ("PASS_EXPIRED", "NOT_REGISTERED", "AGE_INELIGIBLE", "ROSTER_LIMIT")


# --------------------------------------------------------------------------- models
class Club(BaseModel):
    club_id: str = Field(default="", description="Association club key such as CLB-0142; reference IDs are never reissued.")
    name: str = Field(default="", description="Legal club name.")
    affiliated_season_years: List[int] = Field(
        default_factory=list,
        description="Season ending years for which the club is a member in good standing.",
    )


class TeamRegistration(BaseModel):
    association_team_id: str = Field(default="", description="IYSA-T-... association team key.")
    club_id: str = Field(default="", description="Owning club key.")
    division_code: DivisionCode = Field(default="U12B", description="Registered division: U12B, U12G, U14B, U14G, U16B or U16G.")
    season_year: int = Field(default=2026, description="Season ending year of the team registration.")


class PlayerPass(BaseModel):
    player_pass_id: str = Field(default="", description="IYSA-P-... pass key.")
    player_name: str = Field(default="", description="Name printed on the pass.")
    birth_date: str = Field(
        default="2012-01-01",
        description="Local-only date of birth in YYYY-MM-DD; never transmitted on the wire.",
    )
    expires_on: str = Field(
        default="2026-12-31",
        description="America/Chicago local date through which the pass is valid; expired only when strictly before the evaluation local date.",
    )


class PlayerRegistration(BaseModel):
    player_pass_id: str = Field(default="", description="Player pass key this seasonal membership belongs to.")
    club_id: str = Field(default="", description="Club the pass is registered to for the season.")
    association_team_id: str = Field(default="", description="Team the pass is registered to for the season.")
    season_year: int = Field(default=2026, description="Season ending year of the registration.")


class DivisionPolicy(BaseModel):
    division_code: DivisionCode = Field(default="U12B", description="Division the policy applies to.")
    season_year: int = Field(default=2026, description="Season ending year; only 2026 ships in this environment.")
    age_group_number: int = Field(default=12, ge=1, description="Age group number matching the division code.")
    eligible_birth_years: List[int] = Field(
        default_factory=list,
        description="Birth years accepted for the division, base year plus permitted play-up years; playing down is never allowed.",
    )
    max_roster_size: int = Field(default=18, ge=1, description="Maximum number of roster entries accepted for the division.")


class RosterEntry(BaseModel):
    player_pass_id: str = Field(default="", description="IYSA-P-... player pass listed on the tournament roster.")
    jersey_number: int = Field(default=1, ge=1, le=99, description="Jersey number 1-99, unique within one roster.")
    player_name: str = Field(default="", description="Player name as listed by the tournament.")


class RosterVerificationRequestVersion(BaseModel):
    request_id: str = Field(default="", description="RVR-... business identity; excludes the version.")
    request_version: int = Field(default=1, ge=1, description="Version starting at 1; each correction or withdrawal is a new version.")
    event_id: str = Field(default="", description="Tournament event ID, PCC-2026 for this competition.")
    association_team_id: str = Field(default="", description="IYSA-T-... team key supplied by the tournament.")
    tournament_registration_id: str = Field(default="", description="Tournament-owned team registration ID, stored verbatim.")
    club_id: str = Field(default="", description="CLB-... club key supplied by the tournament.")
    division_code: DivisionCode = Field(default="U12B", description="Division the roster competes in.")
    season_year: int = Field(default=2026, description="Season ending year, 2026 for this event.")
    roster: List[RosterEntry] = Field(default_factory=list, description="Listed players; an empty array is allowed.")
    request_status: RequestStatus = Field(default="SUBMITTED", description="SUBMITTED or WITHDRAWN; a WITHDRAWN version ends the request.")
    submitted_at: str = Field(default="2026-07-20T14:00:00Z", description="ISO 8601 UTC submission timestamp.")


class VerificationException(BaseModel):
    player_pass_id: str = Field(default="", description="Pass that carries the exception.")
    code: ExceptionCode = Field(default="NOT_REGISTERED", description="PASS_EXPIRED, NOT_REGISTERED, AGE_INELIGIBLE or ROSTER_LIMIT; the code governs.")
    message: str = Field(default="", description="Free-text registrar message; the code governs.")


class RosterVerificationDecisionVersion(BaseModel):
    verification_id: str = Field(default="", description="RVD-... decision object identity; excludes the version.")
    verification_version: int = Field(default=1, ge=1, description="Version starting at 1; corrections add the next version.")
    request_id: str = Field(default="", description="Request identity this decision answers.")
    request_version: int = Field(default=1, ge=1, description="The exact request version this decision answers.")
    association_team_id: str = Field(default="", description="Team key copied from the named request version.")
    status: VerificationStatus = Field(default="VERIFIED", description="VERIFIED, VERIFIED_WITH_EXCEPTIONS or REJECTED; derived from association records.")
    verified_player_pass_ids: List[str] = Field(default_factory=list, description="Authorized player_pass_id values in roster order.")
    exceptions: List[VerificationException] = Field(default_factory=list, description="Per-player exception entries; empty when nothing fails.")
    decided_at: str = Field(default="2026-07-20T14:00:00Z", description="ISO 8601 UTC decision timestamp used to evaluate pass expiry.")


# --------------------------------------------------------------------------- fixtures
def _seed_clubs() -> Dict[str, Club]:
    rows = [
        Club(club_id="CLB-0142", name="Ames Rush Soccer Club", affiliated_season_years=[2026]),
        Club(club_id="CLB-0187", name="Marshalltown United", affiliated_season_years=[2026]),
        Club(club_id="CLB-0203", name="Menace Youth Academy", affiliated_season_years=[2026]),
    ]
    return {row.club_id: row for row in rows}


def _seed_team_registrations() -> Dict[str, TeamRegistration]:
    rows = [
        TeamRegistration(association_team_id="IYSA-T-31207", club_id="CLB-0142", division_code="U14G", season_year=2026),
        TeamRegistration(association_team_id="IYSA-T-31208", club_id="CLB-0142", division_code="U12G", season_year=2026),
        TeamRegistration(association_team_id="IYSA-T-31211", club_id="CLB-0142", division_code="U14B", season_year=2026),
        TeamRegistration(association_team_id="IYSA-T-31215", club_id="CLB-0187", division_code="U12B", season_year=2026),
        TeamRegistration(association_team_id="IYSA-T-31222", club_id="CLB-0203", division_code="U16G", season_year=2026),
    ]
    return {row.association_team_id: row for row in rows}


_PASS_FIRST_NAMES = [
    "Ava", "Mia", "Zoe", "Lily", "Ella", "Ruby", "Iris", "Cora", "Tessa", "Nina",
    "Grace", "Hadley", "Jordan", "Kai", "Leo", "Miles", "Noah", "Owen", "Theo", "Silas",
    "Emery", "Quinn", "Remy", "Sage", "Wren",
]
_PASS_LAST_NAMES = [
    "Bennett", "Carlisle", "Dawson", "Ellery", "Foster", "Grady", "Hollis", "Iverson", "Jensen", "Keller",
    "Lawson", "Mercer", "Novak", "Osborne", "Peters", "Quigley", "Ramsey", "Sutton", "Trent", "Underwood",
    "Vance", "Whitlock", "Yates", "Zimmer", "Ashby",
]

# (association_team_id, club_id, division birth years, generated pass ID base, generated count,
#  explicitly named passes as (player_pass_id, player_name, birth_date, expires_on))
# Each block seeds enough distinct registered passes for that team that a legitimate over-cap roster is
# representable from real player identities (23 for U14/U16, 19 for U12).
_PASS_BLOCKS = (
    (
        "IYSA-T-31207", "CLB-0142", (2012, 2013, 2014), 884401, 20,
        (
            ("IYSA-P-884201", "Nora Ellison", "2012-03-09", "2026-12-31"),
            ("IYSA-P-884214", "Camille Voss", "2013-08-22", "2026-12-31"),
            ("IYSA-P-884233", "Ada Kwan", "2013-04-18", "2026-06-30"),
        ),
    ),
    ("IYSA-T-31208", "CLB-0142", (2014, 2015, 2016), 884601, 19, ()),
    ("IYSA-T-31211", "CLB-0142", (2012, 2013, 2014), 884801, 23, ()),
    ("IYSA-T-31215", "CLB-0187", (2014, 2015, 2016), 885001, 19, ()),
    ("IYSA-T-31222", "CLB-0203", (2010, 2011, 2012), 884301, 23, ()),
)


def _identity_rows() -> List[Tuple[PlayerPass, str, str]]:
    """Distinct seeded passes with the club_id and association_team_id they are registered to."""
    rows: List[Tuple[PlayerPass, str, str]] = []
    for team_id, club_id, years, base, count, explicit in _PASS_BLOCKS:
        for pass_id, name, birth_date, expires_on in explicit:
            rows.append(
                (
                    PlayerPass(
                        player_pass_id=pass_id,
                        player_name=name,
                        birth_date=birth_date,
                        expires_on=expires_on,
                    ),
                    club_id,
                    team_id,
                )
            )
        for index in range(count):
            birth_year = years[index % len(years)]
            birth_date = f"{birth_year}-{(index % 12) + 1:02d}-{(index % 28) + 1:02d}"
            name = (
                f"{_PASS_FIRST_NAMES[index % len(_PASS_FIRST_NAMES)]} "
                f"{_PASS_LAST_NAMES[(index * 7) % len(_PASS_LAST_NAMES)]}"
            )
            rows.append(
                (
                    PlayerPass(
                        player_pass_id=f"IYSA-P-{base + index}",
                        player_name=name,
                        birth_date=birth_date,
                        expires_on="2026-12-31",
                    ),
                    club_id,
                    team_id,
                )
            )
    return rows


def _seed_player_passes() -> Dict[str, PlayerPass]:
    return {row.player_pass_id: row for row, _club_id, _team_id in _identity_rows()}


def _registration(player_pass_id: str, club_id: str, association_team_id: str) -> PlayerRegistration:
    return PlayerRegistration(
        player_pass_id=player_pass_id,
        club_id=club_id,
        association_team_id=association_team_id,
        season_year=2026,
    )


def _seed_player_registrations() -> Dict[str, PlayerRegistration]:
    rows = [
        _registration(row.player_pass_id, club_id, team_id)
        for row, club_id, team_id in _identity_rows()
    ]
    return {f"{row.player_pass_id}|{row.club_id}|{row.association_team_id}|{row.season_year}": row for row in rows}


def _seed_division_policies() -> Dict[str, DivisionPolicy]:
    rows = [
        DivisionPolicy(division_code="U12B", season_year=2026, age_group_number=12, eligible_birth_years=[2014, 2015, 2016], max_roster_size=18),
        DivisionPolicy(division_code="U12G", season_year=2026, age_group_number=12, eligible_birth_years=[2014, 2015, 2016], max_roster_size=18),
        DivisionPolicy(division_code="U14B", season_year=2026, age_group_number=14, eligible_birth_years=[2012, 2013, 2014], max_roster_size=22),
        DivisionPolicy(division_code="U14G", season_year=2026, age_group_number=14, eligible_birth_years=[2012, 2013, 2014], max_roster_size=22),
        DivisionPolicy(division_code="U16B", season_year=2026, age_group_number=16, eligible_birth_years=[2010, 2011, 2012], max_roster_size=22),
        DivisionPolicy(division_code="U16G", season_year=2026, age_group_number=16, eligible_birth_years=[2010, 2011, 2012], max_roster_size=22),
    ]
    return {f"{row.division_code}:{row.season_year}": row for row in rows}


def _seed_requests() -> Dict[str, RosterVerificationRequestVersion]:
    row = RosterVerificationRequestVersion(
        request_id="RVR-2026-0142",
        request_version=1,
        event_id="PCC-2026",
        association_team_id="IYSA-T-31207",
        tournament_registration_id="PCC26-U14G-008",
        club_id="CLB-0142",
        division_code="U14G",
        season_year=2026,
        roster=[
            RosterEntry(player_pass_id="IYSA-P-884201", jersey_number=4, player_name="Nora Ellison"),
            RosterEntry(player_pass_id="IYSA-P-884214", jersey_number=11, player_name="Camille Voss"),
            RosterEntry(player_pass_id="IYSA-P-884233", jersey_number=17, player_name="Ada Kwan"),
        ],
        request_status="SUBMITTED",
        submitted_at="2026-07-19T21:10:00Z",
    )
    return {_request_key(row.request_id, row.request_version): row}


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current instant in ISO 8601 UTC; tools read 'now' from here and the runtime advances it.",
    )
    clubs: Dict[str, Club] = Field(default_factory=_seed_clubs, description="Association club reference rows keyed by club_id.")
    team_registrations: Dict[str, TeamRegistration] = Field(
        default_factory=_seed_team_registrations,
        description="Association team registrations keyed by association_team_id.",
    )
    player_passes: Dict[str, PlayerPass] = Field(default_factory=_seed_player_passes, description="Player passes keyed by player_pass_id.")
    player_registrations: Dict[str, PlayerRegistration] = Field(
        default_factory=_seed_player_registrations,
        description="Seasonal club/team memberships keyed by player_pass_id|club_id|team_id|season_year.",
    )
    division_policies: Dict[str, DivisionPolicy] = Field(
        default_factory=_seed_division_policies,
        description="Age-eligibility and roster-limit policy rows keyed by division_code:season_year.",
    )
    requests: Dict[str, RosterVerificationRequestVersion] = Field(
        default_factory=_seed_requests,
        description="Received roster verification request versions keyed by request_id@vN; every version is immutable.",
    )
    verifications: Dict[str, RosterVerificationDecisionVersion] = Field(
        default_factory=dict,
        description="Issued roster verification decision versions keyed by verification_id@vN.",
    )


DATABASE_SCHEMA = [
    Club,
    TeamRegistration,
    PlayerPass,
    PlayerRegistration,
    DivisionPolicy,
    RosterEntry,
    RosterVerificationRequestVersion,
    VerificationException,
    RosterVerificationDecisionVersion,
    MainModel,
]


# --------------------------------------------------------------------------- authoring
AUTHORING_POLICY = {
    "seed": [
        "/clubs",
        "/team_registrations",
        "/player_passes",
        "/player_registrations",
        "/division_policies",
        "/requests",
    ],
    "advance": [],
    "protected": [
        "/clubs/*/club_id",
        "/team_registrations/*/association_team_id",
        "/player_passes/*/player_pass_id",
        "/player_registrations/*/player_pass_id",
        "/division_policies/*/division_code",
        "/requests/*/request_id",
        "/requests/*/request_version",
        "/verifications/*/verification_id",
        "/verifications/*/verification_version",
    ],
    "collections": {},
}


def _authoring_date(value: str, pointer: str) -> None:
    try:
        date.fromisoformat(str(value))
    except (TypeError, ValueError):
        raise ValueError(f"{pointer}: {value!r} is not a YYYY-MM-DD date; use e.g. 2013-04-18")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check association links and identity copies an authored state must preserve."""
    clubs = after.get("clubs") or {}
    teams = after.get("team_registrations") or {}
    passes = after.get("player_passes") or {}
    registrations = after.get("player_registrations") or {}
    policies = after.get("division_policies") or {}
    requests = after.get("requests") or {}
    verifications = after.get("verifications") or {}

    for key, club in clubs.items():
        if key != club.get("club_id"):
            raise ValueError(
                f"/clubs/{key}/club_id: row key must equal club_id; store club {club.get('club_id')!r} under that same key"
            )
        for year in club.get("affiliated_season_years") or []:
            if not isinstance(year, int) or isinstance(year, bool):
                raise ValueError(f"/clubs/{key}/affiliated_season_years: {year!r} is not an integer season ending year")

    for key, team in teams.items():
        if key != team.get("association_team_id"):
            raise ValueError(
                f"/team_registrations/{key}/association_team_id: row key must equal association_team_id; store team "
                f"{team.get('association_team_id')!r} under that same key"
            )
        if team.get("club_id") not in clubs:
            raise ValueError(
                f"/team_registrations/{key}/club_id: {team.get('club_id')!r} is not a stored club; add /clubs/{team.get('club_id')} first"
            )

    for key, player_pass in passes.items():
        if key != player_pass.get("player_pass_id"):
            raise ValueError(
                f"/player_passes/{key}/player_pass_id: row key must equal player_pass_id; store pass "
                f"{player_pass.get('player_pass_id')!r} under that same key"
            )
        _authoring_date(player_pass.get("birth_date"), f"/player_passes/{key}/birth_date")
        _authoring_date(player_pass.get("expires_on"), f"/player_passes/{key}/expires_on")

    for key, registration in registrations.items():
        pass_id = registration.get("player_pass_id")
        club_id = registration.get("club_id")
        team_id = registration.get("association_team_id")
        season = registration.get("season_year")
        if pass_id not in passes:
            raise ValueError(
                f"/player_registrations/{key}/player_pass_id: {pass_id!r} is not a stored pass; add /player_passes/{pass_id} first"
            )
        if club_id not in clubs:
            raise ValueError(
                f"/player_registrations/{key}/club_id: {club_id!r} is not a stored club; add /clubs/{club_id} first"
            )
        if team_id not in teams:
            raise ValueError(
                f"/player_registrations/{key}/association_team_id: {team_id!r} is not a stored team; add /team_registrations/{team_id} first"
            )
        if teams[team_id].get("club_id") != club_id:
            raise ValueError(
                f"/player_registrations/{key}/club_id: team {team_id} belongs to club {teams[team_id].get('club_id')!r}, "
                f"not {club_id!r}; register the pass under the team's own club"
            )
        if teams[team_id].get("season_year") != season:
            raise ValueError(
                f"/player_registrations/{key}/season_year: team {team_id} is registered for {teams[team_id].get('season_year')}, "
                f"not {season}; match the team's season ending year"
            )

    for key, policy in policies.items():
        expected = f"{policy.get('division_code')}:{policy.get('season_year')}"
        if key != expected:
            raise ValueError(
                f"/division_policies/{key}: row key must be '{expected}' (division_code:season_year)"
            )
        code = str(policy.get("division_code") or "")
        number = policy.get("age_group_number")
        digits = code[1:3]
        if not code.startswith("U") or len(digits) != 2 or not digits.isdigit() or int(digits) != number:
            raise ValueError(
                f"/division_policies/{key}/age_group_number: {number!r} must equal the division number in {code!r}; "
                f"use a division_code such as U12G with age_group_number 12"
            )
        if not policy.get("eligible_birth_years"):
            raise ValueError(
                f"/division_policies/{key}/eligible_birth_years: list at least one accepted birth year for {code} season {policy.get('season_year')}"
            )
        if not isinstance(policy.get("max_roster_size"), int) or policy.get("max_roster_size") < 1:
            raise ValueError(
                f"/division_policies/{key}/max_roster_size: use a positive integer roster cap for {code}"
            )

    request_identity: Dict[Tuple[str, int], str] = {}
    for key, request in requests.items():
        identity = (request.get("request_id"), request.get("request_version"))
        if identity in request_identity:
            raise ValueError(
                f"/requests/{key}: request {identity[0]!r} version {identity[1]!r} is already stored at "
                f"/requests/{request_identity[identity]}; one received version per request_id and request_version"
            )
        request_identity[identity] = key
        seen_passes: List[str] = []
        seen_jerseys: List[int] = []
        for position, entry in enumerate(request.get("roster") or []):
            pass_id = entry.get("player_pass_id")
            jersey = entry.get("jersey_number")
            if pass_id in seen_passes:
                raise ValueError(
                    f"/requests/{key}/roster/{position}/player_pass_id: {pass_id!r} already appears earlier in this "
                    f"roster; list each player pass once so the verified and exception sets stay disjoint"
                )
            if jersey in seen_jerseys:
                raise ValueError(
                    f"/requests/{key}/roster/{position}/jersey_number: {jersey!r} already appears earlier in this "
                    f"roster; jersey numbers must be distinct within one roster"
                )
            seen_passes.append(pass_id)
            seen_jerseys.append(jersey)

    decision_identity: Dict[Tuple[str, int], str] = {}
    for key, decision in verifications.items():
        identity = (decision.get("verification_id"), decision.get("verification_version"))
        if identity in decision_identity:
            raise ValueError(
                f"/verifications/{key}: verification {identity[0]!r} version {identity[1]!r} already exists at "
                f"/verifications/{decision_identity[identity]}"
            )
        decision_identity[identity] = key
        named = (decision.get("request_id"), decision.get("request_version"))
        if named not in request_identity:
            raise ValueError(
                f"/verifications/{key}/request_id: decision names request {named[0]!r} version {named[1]!r}, "
                f"which is not a stored received request version"
            )
        request = requests[request_identity[named]]
        if decision.get("association_team_id") != request.get("association_team_id"):
            raise ValueError(
                f"/verifications/{key}/association_team_id: must copy {request.get('association_team_id')!r} "
                f"from request {named[0]} version {named[1]}"
            )
        roster_ids = [entry.get("player_pass_id") for entry in request.get("roster") or []]
        verified = decision.get("verified_player_pass_ids") or []
        exception_ids = [item.get("player_pass_id") for item in decision.get("exceptions") or []]
        for pass_id in verified:
            if pass_id not in roster_ids:
                raise ValueError(
                    f"/verifications/{key}/verified_player_pass_ids: {pass_id!r} is not on the roster of request "
                    f"{named[0]} version {named[1]}; authorized passes must come from that roster"
                )
        for pass_id in exception_ids:
            if pass_id not in roster_ids:
                raise ValueError(
                    f"/verifications/{key}/exceptions: {pass_id!r} is not on the roster of request "
                    f"{named[0]} version {named[1]}"
                )
        overlap = [pass_id for pass_id in verified if pass_id in exception_ids]
        if overlap:
            raise ValueError(
                f"/verifications/{key}: passes {overlap} appear as both verified and excepted; a pass is authorized or excepted, never both"
            )
        status = decision.get("status")
        if status == "VERIFIED" and exception_ids:
            raise ValueError(f"/verifications/{key}/status: VERIFIED requires an empty exceptions list; move failed passes or use VERIFIED_WITH_EXCEPTIONS")
        if status == "VERIFIED_WITH_EXCEPTIONS" and not (exception_ids and verified):
            raise ValueError(
                f"/verifications/{key}/status: VERIFIED_WITH_EXCEPTIONS requires at least one verified pass and at least one exception"
            )
        if status == "REJECTED" and (verified or (roster_ids and not exception_ids)):
            raise ValueError(
                f"/verifications/{key}/status: REJECTED requires an empty verified_player_pass_ids list; a roster with "
                f"entries also needs at least one exception, while an empty roster derives REJECTED with no exceptions"
            )
        for item in decision.get("exceptions") or []:
            if item.get("code") not in _EXCEPTION_CODES:
                raise ValueError(
                    f"/verifications/{key}/exceptions: code {item.get('code')!r} must be one of {list(_EXCEPTION_CODES)}"
                )

    if mode == "advance":
        for pointer in (
            "clubs",
            "team_registrations",
            "player_passes",
            "player_registrations",
            "division_policies",
            "requests",
            "verifications",
        ):
            if (before.get(pointer) or {}) != (after.get(pointer) or {}):
                raise ValueError(
                    f"/{pointer}: advance may not change association reference data, received request versions or "
                    f"issued decisions; those travel through import_roster_verification_request and export_roster_verification"
                )


# --------------------------------------------------------------------------- helpers
class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


@dataclass
class _PlayerEvaluation:
    player_pass_id: str
    jersey_number: int
    player_name: str
    found: bool
    registration_matches: bool
    pass_expired: bool
    birth_year: Optional[int]
    computed_age_group: Optional[str]
    age_eligible: bool
    result_code: Optional[str]
    eligible: bool


@dataclass
class _Evaluation:
    roster_limit: int
    players: List[_PlayerEvaluation]
    status: str
    verified_player_pass_ids: List[str]
    exceptions: List[Tuple[str, str]]


def _request_key(request_id: str, request_version: int) -> str:
    return f"{request_id}@v{request_version}"


def _decision_key(verification_id: str, verification_version: int) -> str:
    return f"{verification_id}@v{verification_version}"


def _policy_key(division_code: str, season_year: int) -> str:
    return f"{division_code}:{season_year}"


def _require_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("invalid_argument", f"{field} must be a non-empty string", field)
    return value


def _optional_text(value: object, field: str) -> Optional[str]:
    if value is None:
        return None
    return _require_text(value, field)


def _require_int(value: object, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be an integer, got {type(value).__name__}",
            field,
        )
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_argument", f"{field} must be at least {minimum}, got {value}", field)
    if maximum is not None and value > maximum:
        raise _Refusal("invalid_argument", f"{field} must be at most {maximum}, got {value}", field)
    return value


def _optional_int(value: object, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _require_int(value, field, minimum, maximum)


def _require_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("invalid_argument", f"{field} must be true or false", field)
    return value


def _require_division(value: object, field: str) -> str:
    if not isinstance(value, str) or value not in _DIVISION_CODES:
        raise _Refusal("invalid_argument", f"{field} must be one of {list(_DIVISION_CODES)}", field)
    return value


def _require_page(limit: object, offset: object) -> Tuple[int, int]:
    if limit is None:
        limit = 50
    if offset is None:
        offset = 0
    return (
        _require_int(limit, "limit", minimum=1, maximum=200),
        _require_int(offset, "offset", minimum=0),
    )


def _parse_instant(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("invalid_timestamp", f"{field} must be an ISO 8601 UTC timestamp string", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-07-21T18:05:00Z",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal("invalid_timestamp", f"{field} must carry a UTC offset, for example a trailing Z", field)
    if parsed.utcoffset() != timedelta(0):
        raise _Refusal("invalid_timestamp", f"{field} must be ISO 8601 UTC with a zero offset", field)
    return parsed.astimezone(timezone.utc)


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    first_sunday = first + timedelta(days=(6 - first.weekday()) % 7)
    return first_sunday + timedelta(days=7 * (n - 1))


def _chicago_local_date(instant: datetime) -> date:
    """America/Chicago local date of a UTC instant (US DST rules, no tzdata dependency)."""
    utc_naive = instant.astimezone(timezone.utc).replace(tzinfo=None)
    dst_start = datetime.combine(_nth_sunday(utc_naive.year, 3, 2), time(8, 0))
    dst_end = datetime.combine(_nth_sunday(utc_naive.year, 11, 1), time(7, 0))
    offset = timedelta(hours=-5) if dst_start <= utc_naive < dst_end else timedelta(hours=-6)
    return (utc_naive + offset).date()


def _require_roster(value: object) -> List[RosterEntry]:
    if not isinstance(value, list):
        raise _Refusal(
            "invalid_argument",
            "roster must be an array of objects with player_pass_id, jersey_number and player_name",
            "roster",
        )
    entries: List[RosterEntry] = []
    used_jerseys: List[int] = []
    used_pass_ids: List[str] = []
    for index, item in enumerate(value):
        field = f"roster[{index}]"
        if not isinstance(item, dict):
            raise _Refusal(
                "invalid_argument",
                f"{field} must be an object with player_pass_id, jersey_number and player_name",
                field,
            )
        allowed = ("player_pass_id", "jersey_number", "player_name")
        extra = sorted(key for key in item.keys() if key not in allowed)
        if extra:
            raise _Refusal(
                "invalid_argument",
                f"{field} has unexpected key(s) {extra}; the roster wire carries only player_pass_id, jersey_number and player_name",
                field,
            )
        missing = [key for key in allowed if key not in item]
        if missing:
            raise _Refusal("invalid_argument", f"{field} is missing required key(s) {missing}", field)
        pass_id = _require_text(item["player_pass_id"], f"{field}.player_pass_id")
        jersey = _require_int(item["jersey_number"], f"{field}.jersey_number", minimum=1, maximum=99)
        name = _require_text(item["player_name"], f"{field}.player_name")
        if jersey in used_jerseys:
            raise _Refusal(
                "invalid_argument",
                f"{field}.jersey_number {jersey} is not unique within the roster; jersey numbers 1-99 must be distinct",
                f"{field}.jersey_number",
            )
        if pass_id in used_pass_ids:
            raise _Refusal(
                "duplicate_roster_player",
                f"{field}.player_pass_id {pass_id} already appears earlier in this roster; each player pass may be listed once",
                f"{field}.player_pass_id",
            )
        used_jerseys.append(jersey)
        used_pass_ids.append(pass_id)
        entries.append(RosterEntry(player_pass_id=pass_id, jersey_number=jersey, player_name=name))
    return entries


def _birth_year(player_pass: PlayerPass) -> int:
    try:
        return date.fromisoformat(player_pass.birth_date).year
    except (TypeError, ValueError):
        raise _Refusal(
            "invalid_reference_data",
            f"player pass {player_pass.player_pass_id} has birth_date {player_pass.birth_date!r}; expected YYYY-MM-DD",
            "birth_date",
        )


def _pass_expired(player_pass: PlayerPass, local_date: date) -> bool:
    try:
        expires = date.fromisoformat(player_pass.expires_on)
    except (TypeError, ValueError):
        raise _Refusal(
            "invalid_reference_data",
            f"player pass {player_pass.player_pass_id} has expires_on {player_pass.expires_on!r}; expected YYYY-MM-DD",
            "expires_on",
        )
    return expires < local_date


# --------------------------------------------------------------------------- environment
class IowaYouthSoccerAssoc:
    """Iowa Youth Soccer Association state registrar's roster verification desk."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # ------------------------------------------------------------- private reads
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _sorted_requests(self) -> List[RosterVerificationRequestVersion]:
        return sorted(
            self.config.requests.values(),
            key=lambda row: (row.request_id, row.request_version),
        )

    def _versions_of(self, request_id: str) -> List[RosterVerificationRequestVersion]:
        return sorted(
            (row for row in self.config.requests.values() if row.request_id == request_id),
            key=lambda row: row.request_version,
        )

    def _sorted_decisions(self) -> List[RosterVerificationDecisionVersion]:
        return sorted(
            self.config.verifications.values(),
            key=lambda row: (row.verification_id, row.verification_version),
        )

    def _versions_of_verification(self, verification_id: str) -> List[RosterVerificationDecisionVersion]:
        return sorted(
            (row for row in self.config.verifications.values() if row.verification_id == verification_id),
            key=lambda row: row.verification_version,
        )

    def _active_verification(self, request_id: str, request_version: int) -> Optional[str]:
        """The verification_id issued last for one request version, by stored issue order."""
        active: Optional[str] = None
        seen: List[str] = []
        for row in self.config.verifications.values():
            if row.request_id != request_id or row.request_version != request_version:
                continue
            if row.verification_id in seen:
                continue
            seen.append(row.verification_id)
            active = row.verification_id
        return active

    def _registration_exists(self, player_pass_id: str, club_id: str, team_id: str, season_year: int) -> bool:
        for row in self.config.player_registrations.values():
            if (
                row.player_pass_id == player_pass_id
                and row.club_id == club_id
                and row.association_team_id == team_id
                and row.season_year == season_year
            ):
                return True
        return False

    def _registrations_of(self, player_pass_id: str) -> List[PlayerRegistration]:
        return sorted(
            (row for row in self.config.player_registrations.values() if row.player_pass_id == player_pass_id),
            key=lambda row: (row.season_year, row.club_id, row.association_team_id),
        )

    def _evaluate(self, request: RosterVerificationRequestVersion, at: datetime) -> _Evaluation:
        """Derive status, authorized passes and exception codes from association records."""
        policy = self.config.division_policies.get(_policy_key(request.division_code, request.season_year))
        if policy is None:
            raise _Refusal(
                "division_policy_missing",
                f"no DivisionPolicy row for division_code {request.division_code} and season_year {request.season_year}; restore that reference row before deciding",
                "division_code",
            )
        club = self.config.clubs.get(request.club_id)
        team = self.config.team_registrations.get(request.association_team_id)
        club_affiliated = club is not None and request.season_year in club.affiliated_season_years
        team_matches = (
            team is not None
            and team.club_id == request.club_id
            and team.season_year == request.season_year
        )
        context_ok = club_affiliated and team_matches
        local_date = _chicago_local_date(at)
        eligible_years = list(policy.eligible_birth_years)
        limit = policy.max_roster_size

        players: List[_PlayerEvaluation] = []
        codes_by_pass: Dict[str, Optional[str]] = {}
        distinct_count = 0
        for entry in request.roster:
            player_pass = self.config.player_passes.get(entry.player_pass_id)
            registration_matches = self._registration_exists(
                entry.player_pass_id, request.club_id, request.association_team_id, request.season_year
            )
            found = player_pass is not None
            birth_year: Optional[int] = None
            computed_group: Optional[str] = None
            age_eligible = False
            expired = False
            if player_pass is not None:
                birth_year = _birth_year(player_pass)
                computed_group = f"U{request.season_year - birth_year}"
                age_eligible = birth_year in eligible_years
                expired = _pass_expired(player_pass, local_date)

            repeated = entry.player_pass_id in codes_by_pass
            if not repeated:
                distinct_count += 1

            code: Optional[str] = None
            if not found or not registration_matches or not context_ok:
                code = "NOT_REGISTERED"
            elif expired:
                code = "PASS_EXPIRED"
            elif not age_eligible:
                code = "AGE_INELIGIBLE"
            elif distinct_count > limit:
                code = "ROSTER_LIMIT"
            if repeated:
                code = codes_by_pass[entry.player_pass_id]
            else:
                codes_by_pass[entry.player_pass_id] = code

            players.append(
                _PlayerEvaluation(
                    player_pass_id=entry.player_pass_id,
                    jersey_number=entry.jersey_number,
                    player_name=entry.player_name,
                    found=found,
                    registration_matches=registration_matches,
                    pass_expired=expired,
                    birth_year=birth_year,
                    computed_age_group=computed_group,
                    age_eligible=age_eligible,
                    result_code=code,
                    eligible=code is None,
                )
            )

        verified: List[str] = []
        exceptions: List[Tuple[str, str]] = []
        for row in players:
            if row.result_code is None:
                if row.player_pass_id not in verified:
                    verified.append(row.player_pass_id)
            elif row.result_code is not None:
                if all(row.player_pass_id != seen for seen, _code in exceptions):
                    exceptions.append((row.player_pass_id, row.result_code))

        if not request.roster:
            # A zero-entry roster can never authorize play: REJECTED with no verified passes
            # and no per-player exception entries.
            status = "REJECTED"
        elif not exceptions:
            status = "VERIFIED"
        elif verified:
            status = "VERIFIED_WITH_EXCEPTIONS"
        else:
            status = "REJECTED"

        return _Evaluation(
            roster_limit=limit,
            players=players,
            status=status,
            verified_player_pass_ids=verified,
            exceptions=exceptions,
        )

    # ------------------------------------------------------------- wire import
    @tool
    def import_roster_verification_request(
        self,
        request_id: str,
        request_version: int,
        event_id: str,
        association_team_id: str,
        tournament_registration_id: str,
        club_id: str,
        division_code: Literal["U12B", "U12G", "U14B", "U14G", "U16B", "U16G"],
        season_year: int,
        roster: List[dict],
        request_status: Literal["SUBMITTED", "WITHDRAWN"],
        submitted_at: str,
    ) -> dict:
        """Receive one tournament roster verification request version.

        Stores the wire verbatim; the highest received version becomes current and every earlier
        version stays readable. Refuses an already stored request_id plus request_version, a roster
        that lists the same player_pass_id twice, any version arriving after a WITHDRAWN version, a
        division without a policy row for season_year, jersey numbers that are not distinct integers
        1-99, and a submitted_at that is not ISO 8601 UTC, is later than current_time, or contradicts
        stored versions. Unknown club_id, association_team_id or player_pass_id values are accepted
        and create no reference row.

        Args:
            request_id: RVR-... business identity supplied by the tournament; excludes version.
            request_version: Version number starting at 1; higher versions supersede lower ones.
            event_id: Tournament event ID, PCC-2026 for this competition.
            association_team_id: IYSA-T-... team key supplied by the tournament.
            tournament_registration_id: Tournament-owned team registration ID, stored verbatim.
            club_id: CLB-... club key supplied by the tournament.
            division_code: One of U12B, U12G, U14B, U14G, U16B, U16G.
            season_year: Season ending year; 2026 is the shipped policy year.
            roster: Array of objects with player_pass_id (string, at most once per roster),
                jersey_number (integer 1-99, unique within the roster) and player_name (string); an
                empty array is allowed.
            request_status: SUBMITTED, or WITHDRAWN which must be the highest version and ends
                the request for that request_id.
            submitted_at: ISO 8601 UTC timestamp such as 2026-07-19T21:10:00Z, not after
                current_time and ordered consistently with stored versions.

        Returns:
            The stored request wire with every request key, or an error envelope when refused.
        """
        try:
            request_id = _require_text(request_id, "request_id")
            request_version = _require_int(request_version, "request_version", minimum=1)
            event_id = _require_text(event_id, "event_id")
            association_team_id = _require_text(association_team_id, "association_team_id")
            tournament_registration_id = _require_text(tournament_registration_id, "tournament_registration_id")
            club_id = _require_text(club_id, "club_id")
            division_code = _require_division(division_code, "division_code")
            season_year = _require_int(season_year, "season_year", minimum=2000, maximum=2100)
            if not isinstance(request_status, str) or request_status not in ("SUBMITTED", "WITHDRAWN"):
                raise _Refusal("invalid_argument", "request_status must be SUBMITTED or WITHDRAWN", "request_status")
            entries = _require_roster(roster)
            submitted = _parse_instant(submitted_at, "submitted_at")

            now = self._now()
            if submitted > now:
                raise _Refusal(
                    "invalid_timestamp",
                    f"submitted_at {submitted_at} is later than current_time {self.config.current_time}",
                    "submitted_at",
                )
            if _policy_key(division_code, season_year) not in self.config.division_policies:
                raise _Refusal(
                    "unknown_division_policy",
                    f"no DivisionPolicy row for division_code {division_code} and season_year {season_year}",
                    "division_code",
                )

            key = _request_key(request_id, request_version)
            existing = self._versions_of(request_id)
            if key in self.config.requests or any(
                row.request_version == request_version for row in existing
            ):
                raise _Refusal(
                    "duplicate_request_version",
                    f"request {request_id} version {request_version} is already stored",
                    "request_version",
                )

            withdrawn = [row for row in existing if row.request_status == "WITHDRAWN"]
            if withdrawn:
                raise _Refusal(
                    "request_withdrawn",
                    f"request {request_id} version {withdrawn[0].request_version} is WITHDRAWN and ends the request; a new object needs a new request_id",
                    "request_id",
                )

            lower = [row for row in existing if row.request_version < request_version]
            higher = [row for row in existing if row.request_version > request_version]
            if lower:
                latest_lower = max(lower, key=lambda row: row.request_version)
                if submitted < _parse_instant(latest_lower.submitted_at, "submitted_at"):
                    raise _Refusal(
                        "version_order",
                        f"submitted_at {submitted_at} for version {request_version} is earlier than version "
                        f"{latest_lower.request_version} submitted_at {latest_lower.submitted_at}",
                        "submitted_at",
                    )
            if higher:
                earliest_higher = min(higher, key=lambda row: row.request_version)
                if submitted > _parse_instant(earliest_higher.submitted_at, "submitted_at"):
                    raise _Refusal(
                        "version_order",
                        f"submitted_at {submitted_at} for version {request_version} is later than version "
                        f"{earliest_higher.request_version} submitted_at {earliest_higher.submitted_at}",
                        "submitted_at",
                    )
            if request_status == "WITHDRAWN" and higher:
                raise _Refusal(
                    "version_order",
                    f"a WITHDRAWN version must be the highest received version; versions "
                    f"{[row.request_version for row in higher]} are already stored for {request_id}",
                    "request_version",
                )

            row = RosterVerificationRequestVersion(
                request_id=request_id,
                request_version=request_version,
                event_id=event_id,
                association_team_id=association_team_id,
                tournament_registration_id=tournament_registration_id,
                club_id=club_id,
                division_code=division_code,
                season_year=season_year,
                roster=entries,
                request_status=request_status,
                submitted_at=submitted_at,
            )
            self.config.requests[key] = row
            return row.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _Refusal("invalid_request", f"request wire rejected: {exc.error_count()} validation error(s)", "roster").envelope()

    # ------------------------------------------------------------- preview
    @tool
    def preview_roster_verification(self, request_id: str, request_version: int) -> dict:
        """Compute the association's eligibility result for one received request version.

        Read-only: nothing is written. Evaluates club affiliation, team registration, seasonal
        player registration, pass expiry against the America/Chicago local date of current_time,
        birth year against the division policy, and the division roster limit, applying the code
        precedence NOT_REGISTERED, PASS_EXPIRED, AGE_INELIGIBLE, ROSTER_LIMIT. An empty roster
        derives REJECTED with no verified passes and no exceptions. Refuses when the request or
        that exact version was never received.

        Args:
            request_id: RVR-... request identity returned by list_roster_verification_requests.
            request_version: Exact received request version returned by
                list_roster_verification_requests.

        Returns:
            Request context, roster_count, roster_limit, per-player results with result_code and
            eligible, resulting_status, verified_player_pass_ids, exceptions (code only), plus
            can_decide and decision_block_reason for the next export.
        """
        try:
            request_id = _require_text(request_id, "request_id")
            request_version = _require_int(request_version, "request_version", minimum=1)
            versions = self._versions_of(request_id)
            if not versions:
                raise _Refusal(
                    "request_not_found",
                    f"no roster verification request {request_id} has been received; import it first",
                    "request_id",
                )
            matching = [row for row in versions if row.request_version == request_version]
            if not matching:
                raise _Refusal(
                    "request_version_not_found",
                    f"request {request_id} version {request_version} has not been received; received versions: "
                    f"{[row.request_version for row in versions]}",
                    "request_version",
                )
            request = matching[0]
            evaluation = self._evaluate(request, self._now())
            current_version = versions[-1].request_version

            block_reason: Optional[str] = None
            if current_version != request_version:
                block_reason = "request_version_not_current"
            elif request.request_status == "WITHDRAWN":
                block_reason = "request_withdrawn"

            players = []
            for row in evaluation.players:
                players.append(
                    {
                        "player_pass_id": row.player_pass_id,
                        "jersey_number": row.jersey_number,
                        "player_name": row.player_name,
                        "found": row.found,
                        "registration_matches": row.registration_matches,
                        "pass_expired": row.pass_expired,
                        "birth_year": row.birth_year,
                        "computed_age_group": row.computed_age_group,
                        "age_eligible": row.age_eligible,
                        "result_code": row.result_code,
                        "eligible": row.eligible,
                    }
                )
            return {
                "request_id": request.request_id,
                "request_version": request.request_version,
                "association_team_id": request.association_team_id,
                "division_code": request.division_code,
                "season_year": request.season_year,
                "request_status": request.request_status,
                "is_current": current_version == request_version,
                "roster_count": len(request.roster),
                "roster_limit": evaluation.roster_limit,
                "players": players,
                "resulting_status": evaluation.status,
                "verified_player_pass_ids": list(evaluation.verified_player_pass_ids),
                "exceptions": [
                    {"player_pass_id": pass_id, "code": code}
                    for pass_id, code in evaluation.exceptions
                ],
                "can_decide": block_reason is None,
                "decision_block_reason": block_reason,
            }
        except _Refusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------- export decision
    @tool
    def export_roster_verification(
        self,
        verification_id: str,
        request_id: str,
        request_version: int,
        decided_at: str,
        exception_messages: Dict[str, str],
    ) -> dict:
        """Issue the next versioned roster verification decision for a received request version.

        Status, verified_player_pass_ids and every exception code are derived from the
        association's club, team, pass, registration and division-policy rows at decided_at;
        exception_messages supplies free text only. An empty roster always derives REJECTED with an
        empty verified_player_pass_ids list and no exception entries. Refuses unless the named request
        version was
        received, is the current version, and is SUBMITTED: a superseded or WITHDRAWN version can
        never be decided. A new verification_id starts at version 1 and supersedes every earlier
        decision object for the same request version, which stays readable but loses authority; an
        existing non-superseded verification_id takes the next version for the same request version,
        and if its latest version is REJECTED the re-derived status must also be REJECTED. decided_at
        must be ISO 8601 UTC, at least the request's submitted_at and not after current_time; it need
        not be later than an earlier version's decided_at, so a mistaken decision time can be repaired.

        Args:
            verification_id: RVD-... decision object ID; a new ID for an initial decision or for a
                replacement of the same current request version, or an existing non-superseded ID
                returned by list_roster_verifications to correct that object.
            request_id: RVR-... request identity of a current request version.
            request_version: The exact current request version to answer.
            decided_at: ISO 8601 UTC decision timestamp such as 2026-07-21T18:05:00Z, used to
                evaluate pass expiry on the America/Chicago local date.
            exception_messages: Object mapping player_pass_id to a non-empty free-text message;
                keys must equal exactly the derived exception player_pass_ids, use {} when none.

        Returns:
            The exact decision wire (verification_id, verification_version, request_id,
            request_version, association_team_id, status, verified_player_pass_ids, exceptions with
            codes and messages, decided_at), or an error envelope when refused.
        """
        try:
            verification_id = _require_text(verification_id, "verification_id")
            request_id = _require_text(request_id, "request_id")
            request_version = _require_int(request_version, "request_version", minimum=1)
            decided = _parse_instant(decided_at, "decided_at")
            if not isinstance(exception_messages, dict):
                raise _Refusal(
                    "invalid_argument",
                    "exception_messages must be an object mapping player_pass_id to a non-empty message; use {} when there are no exceptions",
                    "exception_messages",
                )
            messages: Dict[str, str] = {}
            for message_key, message_value in exception_messages.items():
                if not isinstance(message_key, str) or not message_key.strip():
                    raise _Refusal(
                        "invalid_argument",
                        "exception_messages keys must be player_pass_id strings",
                        "exception_messages",
                    )
                if not isinstance(message_value, str) or not message_value.strip():
                    raise _Refusal(
                        "invalid_argument",
                        f"exception_messages[{message_key}] must be a non-empty free-text message",
                        "exception_messages",
                    )
                messages[message_key] = message_value

            versions = self._versions_of(request_id)
            if not versions:
                raise _Refusal(
                    "request_not_found",
                    f"no roster verification request {request_id} has been received; import it first",
                    "request_id",
                )
            matching = [row for row in versions if row.request_version == request_version]
            if not matching:
                raise _Refusal(
                    "request_version_not_found",
                    f"request {request_id} version {request_version} has not been received; received versions: "
                    f"{[row.request_version for row in versions]}",
                    "request_version",
                )
            request = matching[0]
            current_version = versions[-1].request_version
            if current_version != request_version:
                raise _Refusal(
                    "request_version_not_current",
                    f"request {request_id} version {request_version} is superseded by version {current_version}; "
                    f"a decision authorizes only the current received version, so decide version {current_version}",
                    "request_version",
                )
            if request.request_status == "WITHDRAWN":
                raise _Refusal(
                    "request_withdrawn",
                    f"request {request_id} version {request_version} is WITHDRAWN; no decision may be issued against it",
                    "request_version",
                )

            now = self._now()
            if decided > now:
                raise _Refusal(
                    "invalid_timestamp",
                    f"decided_at {decided_at} is later than current_time {self.config.current_time}",
                    "decided_at",
                )
            submitted = _parse_instant(request.submitted_at, "submitted_at")
            if decided < submitted:
                raise _Refusal(
                    "invalid_timestamp",
                    f"decided_at {decided_at} is earlier than request {request_id} version {request_version} "
                    f"submitted_at {request.submitted_at}",
                    "decided_at",
                )

            existing = self._versions_of_verification(verification_id)
            active_id = self._active_verification(request_id, request_version)
            latest: Optional[RosterVerificationDecisionVersion] = None
            if existing:
                latest = existing[-1]
                if latest.request_id != request_id or latest.request_version != request_version:
                    raise _Refusal(
                        "verification_identity_mismatch",
                        f"verification {verification_id} already answers request {latest.request_id} version "
                        f"{latest.request_version}; a newly received request version needs a new verification_id",
                        "verification_id",
                    )
                if active_id != verification_id:
                    raise _Refusal(
                        "verification_superseded",
                        f"verification {verification_id} was superseded by {active_id} for request {request_id} "
                        f"version {request_version} and cannot take further versions; version {active_id} or use a new verification_id",
                        "verification_id",
                    )
                next_version = latest.verification_version + 1
            else:
                next_version = 1

            evaluation = self._evaluate(request, decided)
            if latest is not None and latest.status == "REJECTED" and evaluation.status != "REJECTED":
                raise _Refusal(
                    "verification_outcome_locked",
                    f"verification {verification_id} version {latest.verification_version} is REJECTED, so a further "
                    f"version must re-derive REJECTED; association records now derive {evaluation.status}, "
                    f"so issue a new verification_id instead",
                    "verification_id",
                )
            derived_ids = [pass_id for pass_id, _code in evaluation.exceptions]
            missing = [pass_id for pass_id in derived_ids if pass_id not in messages]
            unexpected = [pass_id for pass_id in messages.keys() if pass_id not in derived_ids]
            if missing or unexpected:
                details = []
                if missing:
                    details.append(f"missing messages for {missing}")
                if unexpected:
                    details.append(f"messages supplied for passes with no exception {unexpected}")
                raise _Refusal(
                    "exception_messages_mismatch",
                    f"exception_messages keys must equal exactly the derived exception player_pass_ids "
                    f"{derived_ids}: " + "; ".join(details),
                    "exception_messages",
                )

            exceptions = [
                VerificationException(
                    player_pass_id=pass_id,
                    code=code,
                    message=messages[pass_id],
                )
                for pass_id, code in evaluation.exceptions
            ]
            decision = RosterVerificationDecisionVersion(
                verification_id=verification_id,
                verification_version=next_version,
                request_id=request_id,
                request_version=request_version,
                association_team_id=request.association_team_id,
                status=evaluation.status,
                verified_player_pass_ids=list(evaluation.verified_player_pass_ids),
                exceptions=exceptions,
                decided_at=decided_at,
            )
            key = _decision_key(verification_id, next_version)
            if key in self.config.verifications:
                raise _Refusal(
                    "duplicate_verification_version",
                    f"verification {verification_id} version {next_version} already exists",
                    "verification_version",
                )
            self.config.verifications[key] = decision
            return decision.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------- request readback
    @tool
    def list_roster_verification_requests(
        self,
        request_id: Optional[str] = None,
        request_version: Optional[int] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read received roster verification request versions.

        Read-only. Filters combine with AND; an unknown filter yields an empty items array. Items are
        ordered by request_id then request_version and carry every stored request wire key plus
        is_current, true only for the highest received version of that request_id.

        Args:
            request_id: Optional RVR-... filter.
            request_version: Optional exact version filter.
            current_only: When true, keep only the highest received version per request_id.
            limit: Page size from 1 to 200, default 50.
            offset: Number of matching rows to skip, 0 or greater, default 0.

        Returns:
            items (request wires plus is_current), total, limit and offset for the next page.
        """
        try:
            page_limit, page_offset = _require_page(limit, offset)
            filter_request_id = _optional_text(request_id, "request_id")
            filter_version = _optional_int(request_version, "request_version", minimum=1)
            only_current = False if current_only is None else _require_bool(current_only, "current_only")

            rows = self._sorted_requests()
            if only_current:
                latest: Dict[str, int] = {}
                for row in rows:
                    latest[row.request_id] = max(latest.get(row.request_id, 0), row.request_version)
                rows = [row for row in rows if latest[row.request_id] == row.request_version]
            if filter_request_id is not None:
                rows = [row for row in rows if row.request_id == filter_request_id]
            if filter_version is not None:
                rows = [row for row in rows if row.request_version == filter_version]

            current: Dict[str, int] = {}
            for row in self.config.requests.values():
                current[row.request_id] = max(current.get(row.request_id, 0), row.request_version)

            total = len(rows)
            page = rows[page_offset: page_offset + page_limit]
            items = []
            for row in page:
                item = row.model_dump()
                item["is_current"] = current.get(row.request_id) == row.request_version
                items.append(item)
            return {"items": items, "total": total, "limit": page_limit, "offset": page_offset}
        except _Refusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------- decision readback
    @tool
    def list_roster_verifications(
        self,
        verification_id: Optional[str] = None,
        request_id: Optional[str] = None,
        request_version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read issued roster verification decision versions.

        Read-only. Filters combine with AND; an unknown filter yields an empty items array. Items are
        ordered by verification_id then verification_version and carry every stored decision wire key
        plus is_current_authority and superseded_by_verification_id. For each request version the
        active decision object is the verification_id issued last for it; is_current_authority is true
        only for the latest version of that active object when it answers the current received
        SUBMITTED request version and its status authorizes play. REJECTED and superseded versions
        stay readable with is_current_authority false, and a superseded object's versions all name the
        replacing verification_id in superseded_by_verification_id.

        Args:
            verification_id: Optional RVD-... filter; returns every version of that decision object.
            request_id: Optional RVR-... filter.
            request_version: Optional exact request version filter.
            limit: Page size from 1 to 200, default 50.
            offset: Number of matching rows to skip, 0 or greater, default 0.

        Returns:
            items (decision wires plus is_current_authority and superseded_by_verification_id), total,
            limit and offset for the next page.
        """
        try:
            page_limit, page_offset = _require_page(limit, offset)
            filter_verification_id = _optional_text(verification_id, "verification_id")
            filter_request_id = _optional_text(request_id, "request_id")
            filter_version = _optional_int(request_version, "request_version", minimum=1)

            rows = self._sorted_decisions()
            if filter_verification_id is not None:
                rows = [row for row in rows if row.verification_id == filter_verification_id]
            if filter_request_id is not None:
                rows = [row for row in rows if row.request_id == filter_request_id]
            if filter_version is not None:
                rows = [row for row in rows if row.request_version == filter_version]

            current_versions: Dict[str, int] = {}
            for row in self.config.requests.values():
                current_versions[row.request_id] = max(
                    current_versions.get(row.request_id, 0), row.request_version
                )
            latest_decision: Dict[str, int] = {}
            for row in self.config.verifications.values():
                latest_decision[row.verification_id] = max(
                    latest_decision.get(row.verification_id, 0), row.verification_version
                )
            active: Dict[Tuple[str, int], str] = {}
            for row in self.config.verifications.values():
                active[(row.request_id, row.request_version)] = row.verification_id

            total = len(rows)
            page = rows[page_offset: page_offset + page_limit]
            items = []
            for row in page:
                item = row.model_dump()
                current_request_version = current_versions.get(row.request_id)
                current_request = (
                    self.config.requests.get(_request_key(row.request_id, current_request_version))
                    if current_request_version is not None
                    else None
                )
                active_id = active.get((row.request_id, row.request_version))
                item["is_current_authority"] = bool(
                    active_id == row.verification_id
                    and latest_decision.get(row.verification_id) == row.verification_version
                    and current_request_version is not None
                    and row.request_version == current_request_version
                    and current_request is not None
                    and current_request.request_status == "SUBMITTED"
                    and row.status in ("VERIFIED", "VERIFIED_WITH_EXCEPTIONS")
                )
                item["superseded_by_verification_id"] = (
                    active_id if active_id is not None and active_id != row.verification_id else None
                )
                items.append(item)
            return {"items": items, "total": total, "limit": page_limit, "offset": page_offset}
        except _Refusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------- reference readback
    @tool
    def list_clubs(self, club_id: Optional[str] = None, season_year: Optional[int] = None) -> dict:
        """Read association club reference rows.

        Read-only. Filters combine with AND: club_id selects one row, season_year keeps clubs whose
        affiliated_season_years contains that season. Items are ordered by club_id; an unknown filter
        yields an empty items array.

        Args:
            club_id: Optional CLB-... filter.
            season_year: Optional season ending year; returns clubs affiliated for that season.

        Returns:
            items, each with club_id, name and affiliated_season_years.
        """
        try:
            filter_club_id = _optional_text(club_id, "club_id")
            filter_season = _optional_int(season_year, "season_year", minimum=2000, maximum=2100)
            rows = sorted(self.config.clubs.values(), key=lambda row: row.club_id)
            if filter_club_id is not None:
                rows = [row for row in rows if row.club_id == filter_club_id]
            if filter_season is not None:
                rows = [row for row in rows if filter_season in row.affiliated_season_years]
            return {"items": [row.model_dump() for row in rows]}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_team_registrations(
        self,
        association_team_id: Optional[str] = None,
        club_id: Optional[str] = None,
        division_code: Optional[str] = None,
        season_year: Optional[int] = None,
    ) -> dict:
        """Read association team registrations.

        Read-only. Filters combine with AND and are matched against stored rows; an unknown filter
        yields an empty items array. Items are ordered by association_team_id.

        Args:
            association_team_id: Optional IYSA-T-... filter.
            club_id: Optional CLB-... filter.
            division_code: Optional division filter: U12B, U12G, U14B, U14G, U16B or U16G.
            season_year: Optional season ending year filter.

        Returns:
            items, each with association_team_id, club_id, division_code and season_year.
        """
        try:
            filter_team_id = _optional_text(association_team_id, "association_team_id")
            filter_club_id = _optional_text(club_id, "club_id")
            filter_division = None if division_code is None else _require_division(division_code, "division_code")
            filter_season = _optional_int(season_year, "season_year", minimum=2000, maximum=2100)

            rows = sorted(self.config.team_registrations.values(), key=lambda row: row.association_team_id)
            if filter_team_id is not None:
                rows = [row for row in rows if row.association_team_id == filter_team_id]
            if filter_club_id is not None:
                rows = [row for row in rows if row.club_id == filter_club_id]
            if filter_division is not None:
                rows = [row for row in rows if row.division_code == filter_division]
            if filter_season is not None:
                rows = [row for row in rows if row.season_year == filter_season]
            return {"items": [row.model_dump() for row in rows]}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_player_passes(
        self,
        player_pass_id: Optional[str] = None,
        club_id: Optional[str] = None,
        association_team_id: Optional[str] = None,
        season_year: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read player passes with their seasonal registrations.

        Read-only. club_id, association_team_id and season_year select passes having at least one
        matching registration for the season, and every registration of each returned pass is listed;
        an unknown filter yields an empty items array.

        Args:
            player_pass_id: Optional IYSA-P-... filter.
            club_id: Optional CLB-... registration filter.
            association_team_id: Optional IYSA-T-... registration filter.
            season_year: Optional registration season ending year filter.
            limit: Page size from 1 to 200, default 50.
            offset: Number of matching rows to skip, 0 or greater, default 0.

        Returns:
            items ordered by player_pass_id, each with player_pass_id, player_name, birth_date,
            expires_on and registrations (club_id, association_team_id, season_year), plus total,
            limit and offset for the next page.
        """
        try:
            page_limit, page_offset = _require_page(limit, offset)
            filter_pass_id = _optional_text(player_pass_id, "player_pass_id")
            filter_club_id = _optional_text(club_id, "club_id")
            filter_team_id = _optional_text(association_team_id, "association_team_id")
            filter_season = _optional_int(season_year, "season_year", minimum=2000, maximum=2100)

            rows = sorted(self.config.player_passes.values(), key=lambda row: row.player_pass_id)
            if filter_pass_id is not None:
                rows = [row for row in rows if row.player_pass_id == filter_pass_id]
            if filter_club_id is not None or filter_team_id is not None or filter_season is not None:
                matched: List[PlayerPass] = []
                for row in rows:
                    for registration in self._registrations_of(row.player_pass_id):
                        if filter_club_id is not None and registration.club_id != filter_club_id:
                            continue
                        if filter_team_id is not None and registration.association_team_id != filter_team_id:
                            continue
                        if filter_season is not None and registration.season_year != filter_season:
                            continue
                        matched.append(row)
                        break
                rows = matched

            total = len(rows)
            page = rows[page_offset: page_offset + page_limit]
            items = []
            for row in page:
                item = row.model_dump()
                item["registrations"] = [
                    {
                        "club_id": registration.club_id,
                        "association_team_id": registration.association_team_id,
                        "season_year": registration.season_year,
                    }
                    for registration in self._registrations_of(row.player_pass_id)
                ]
                items.append(item)
            return {"items": items, "total": total, "limit": page_limit, "offset": page_offset}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_division_policies(
        self,
        division_code: Optional[str] = None,
        season_year: Optional[int] = None,
    ) -> dict:
        """Read the association's age-eligibility and roster-limit policy rows.

        Read-only. Filters combine with AND; an unknown filter yields an empty items array. Items are
        ordered by division_code then season_year.

        Args:
            division_code: Optional division filter: U12B, U12G, U14B, U14G, U16B or U16G.
            season_year: Optional season ending year filter; only 2026 ships.

        Returns:
            items, each with division_code, season_year, age_group_number, eligible_birth_years and
            max_roster_size.
        """
        try:
            filter_division = None if division_code is None else _require_division(division_code, "division_code")
            filter_season = _optional_int(season_year, "season_year", minimum=2000, maximum=2100)
            rows = sorted(
                self.config.division_policies.values(),
                key=lambda row: (row.division_code, row.season_year),
            )
            if filter_division is not None:
                rows = [row for row in rows if row.division_code == filter_division]
            if filter_season is not None:
                rows = [row for row in rows if row.season_year == filter_season]
            return {"items": [row.model_dump() for row in rows]}
        except _Refusal as exc:
            return exc.envelope()


TOOL_CLASS = IowaYouthSoccerAssoc
